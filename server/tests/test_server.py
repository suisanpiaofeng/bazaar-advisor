"""Self-contained automated tests for BazaarAdvisor local TCP inference server."""
from __future__ import annotations

import json
import os
import socket
import struct
import sys
import tempfile
import threading
import time
import unittest
from pathlib import Path

import numpy as np
import torch

SERVER_DIR = Path(__file__).resolve().parent.parent
ROOT_DIR = SERVER_DIR.parent
sys.path.insert(0, str(SERVER_DIR))

from advisor_server import AdvisorServer
from model_registry import (
    ModelRegistry,
    TorchBazaarModelV2,
    _adapt_frame_to_v2_obs,
    build_instance_meta,
    format_action_label,
    rank_actions,
)
from model_v2 import (
    BazaarNet12M,
    BazaarStateEncoder,
    SECTION_OFFERING,
    SECTION_SKILL,
    decode_neural_placement,
)
from protocol import PROTOCOL_VERSION, recv_msg, send_msg


class AdvisorServerTests(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp_models = tempfile.TemporaryDirectory()
        self.server = AdvisorServer(
            host="127.0.0.1",
            port=0,
            vocab_dir=ROOT_DIR / "vocab",
            models_dir=Path(self._tmp_models.name),
        )
        self.port = self.server.start()
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        self.thread.start()

    def tearDown(self) -> None:
        self.server.stop()
        self.thread.join(timeout=2.0)
        self._tmp_models.cleanup()

    def _connect(self) -> socket.socket:
        s = socket.create_connection(("127.0.0.1", self.port), timeout=3.0)
        return s

    def test_hello_ping_select_and_infer(self) -> None:
        with self._connect() as s:
            send_msg(s, {"op": "ping"})
            self.assertEqual(recv_msg(s), {"ok": True, "op": "ping"})

            send_msg(s, {"op": "hello", "protocol_version": PROTOCOL_VERSION, "hero": "Dooley"})
            hello = recv_msg(s)
            self.assertTrue(hello["ok"])
            self.assertEqual(hello["protocol_version"], PROTOCOL_VERSION)
            self.assertTrue(len(hello["vocab_hash"]) == 12)
            self.assertEqual(hello["active_model"], "builtin:heuristic")

            send_msg(s, {"op": "select_model", "model": "builtin:heuristic", "hero": "Dooley"})
            sel = recv_msg(s)
            self.assertTrue(sel["ok"])
            self.assertEqual(sel["active_model"], "builtin:heuristic")

            send_msg(
                s,
                {
                    "op": "infer",
                    "frame": {
                        "hero": "Dooley",
                        "day": 4,
                        "hour": 2,
                        "gold": 12,
                        "victories": 3,
                        "losses": 1,
                        "board": [
                            {"template_id": "f80077ce-aeaf-44ae-9d41-644774682081", "tier": "Gold", "size": "Medium"}
                        ],
                        "skills": [{"template_id": "ed7379d4-38ee-48b0-9ef0-61ed3c57ec22", "tier": "Silver"}],
                        "legal_actions": [
                            {"id": 0, "cmd": "SelectItem", "slot": 0, "label": "Buy Core"},
                            {"id": 1, "cmd": "Reroll", "label": "Reroll"},
                            {"id": 2, "cmd": "ExitCurrentState", "label": "Leave"},
                        ],
                    },
                },
            )
            inf = recv_msg(s)
            self.assertTrue(inf["ok"])
            self.assertEqual(len(inf["top_actions"]), 3)
            self.assertAlmostEqual(sum(a["prob"] for a in inf["top_actions"]), 1.0, places=3)
            self.assertGreater(inf["win_prob"], 0.0)
            self.assertLess(inf["win_prob"], 1.0)

    def test_error_recovery_on_unknown_op(self) -> None:
        with self._connect() as s:
            send_msg(s, {"op": "bogus_op"})
            err = recv_msg(s)
            self.assertFalse(err["ok"])
            # Connection remains usable after error
            send_msg(s, {"op": "ping"})
            self.assertEqual(recv_msg(s), {"ok": True, "op": "ping"})

    def test_adapt_frame_to_v2_obs_live_runstate(self) -> None:
        obs = _adapt_frame_to_v2_obs(
            {
                "hero": "Dooley",
                "day": 3,
                "hour": 1,
                "phase": "RunState",
                "level": 3,
                "offerings": [{"slot": 0, "kind": "Item", "template_id": "abc"}],
                "legal_actions": [
                    {"id": 0, "cmd": "SelectItem", "slot": 0},
                    {"id": 1, "cmd": "Reroll"},
                ],
            }
        )
        self.assertEqual(obs["phase"], "ShopOrEvent")
        self.assertEqual(obs["hour"], 2)
        self.assertTrue(obs["can_reroll"])
        self.assertEqual(obs["unlocked_sockets"], 8)
        self.assertEqual(obs["legal_actions"][0]["command"], "SelectItem")

    def test_adapt_frame_to_v2_obs_encounter_select_and_step_alignment(self) -> None:
        enc_obs = _adapt_frame_to_v2_obs(
            {
                "hero": "Dooley",
                "day": 6,
                "hour": 1,
                "phase": "EncounterSelect",
                "selection_is_free": False,
                "can_reroll": False,
                "reroll_cost": 2,
                "offerings": [{"slot": 0, "kind": "EventEncounterCard", "price": 0}],
                "legal_actions": [{"id": 0, "cmd": "SelectEncounter", "slot": 0}],
            }
        )
        self.assertTrue(enc_obs["offerings"][0]["is_free"])
        self.assertEqual(enc_obs["offerings"][0]["price"], 0)
        self.assertEqual(enc_obs["reroll_cost"], -1)
        self.assertEqual(enc_obs["legal_actions"][0]["command"], "SelectEncounter")

        step_obs = _adapt_frame_to_v2_obs(
            {
                "hero": "Dooley",
                "day": 6,
                "hour": 2,
                "phase": "ShopOrEvent",
                "selection_is_free": False,
                "can_reroll": False,
                "reroll_cost": 2,
                "offerings": [{"slot": 0, "kind": "EncounterStepCard", "price": 0}],
                "legal_actions": [{"id": 0, "cmd": "SelectEncounter", "slot": 0}],
            }
        )
        self.assertTrue(step_obs["offerings"][0]["is_free"])
        self.assertEqual(step_obs["legal_actions"][0]["command"], "SelectItem")
        self.assertEqual(step_obs["reroll_cost"], -1)

    def test_offerings_and_skills_strip_slot_socket(self) -> None:
        vocab = json.loads((ROOT_DIR / "vocab" / "vocab.json").read_text(encoding="utf-8"))
        catalog = json.loads((ROOT_DIR / "vocab" / "catalog.json").read_text(encoding="utf-8"))
        enc = BazaarStateEncoder(vocab, catalog)

        obs = _adapt_frame_to_v2_obs(
            {
                "hero": "Dooley",
                "day": 3,
                "hour": 2,
                "phase": "ShopOrEvent",
                "skills": [
                    {"instance_id": "sk1", "template_id": "ed7379d4-38ee-48b0-9ef0-61ed3c57ec22", "tier": "Silver", "socket": 3}
                ],
                "offerings": [
                    {"slot": 2, "instance_id": "off1", "kind": "Item", "template_id": "f80077ce-aeaf-44ae-9d41-644774682081", "price": 6}
                ],
                "legal_actions": [{"id": 0, "cmd": "SelectItem", "slot": 2}],
            }
        )
        self.assertNotIn("socket", obs["skills"][0])
        self.assertNotIn("slot", obs["offerings"][0])
        self.assertEqual(obs["offerings"][0]["index"], 2)

        encoded = enc.encode_obs(obs)
        skill_indices = np.where(encoded["section_ids"] == SECTION_SKILL)[0]
        off_indices = np.where(encoded["section_ids"] == SECTION_OFFERING)[0]
        self.assertEqual(len(skill_indices), 1)
        self.assertEqual(len(off_indices), 1)
        self.assertEqual(int(encoded["slot_left"][skill_indices[0]]), -1)
        self.assertAlmostEqual(float(encoded["nums"][skill_indices[0], 0]), -1.0)
        self.assertEqual(int(encoded["slot_left"][off_indices[0]]), -1)
        self.assertAlmostEqual(float(encoded["nums"][off_indices[0], 0]), -1.0)

    def test_mixed_encounter_select_and_start_run_phase(self) -> None:
        mixed = _adapt_frame_to_v2_obs(
            {
                "hero": "Dooley",
                "day": 4,
                "hour": 1,
                "phase": "RunState",
                "offerings": [
                    {"slot": 0, "kind": "EventEncounterCard", "template_id": "e1"},
                    {"slot": 1, "kind": "PedestalEncounterCard", "template_id": "p1"},
                ],
                "legal_actions": [
                    {"id": 0, "cmd": "SelectEncounter", "slot": 0},
                    {"id": 1, "cmd": "SelectEncounter", "slot": 1},
                ],
            }
        )
        self.assertEqual(mixed["phase"], "EncounterSelect")
        self.assertEqual(mixed["legal_actions"][0]["command"], "SelectEncounter")
        self.assertEqual(mixed["legal_actions"][1]["command"], "SelectEncounter")

        start_run = _adapt_frame_to_v2_obs(
            {
                "hero": "Dooley",
                "day": 1,
                "hour": 1,
                "phase": "StartRun",
                "offerings": [{"slot": 0, "kind": "EncounterStepCard", "template_id": "s1"}],
                "legal_actions": [{"id": 0, "cmd": "SelectEncounter", "slot": 0}],
            }
        )
        self.assertEqual(start_run["phase"], "StartRun")

    def test_duplicate_owned_offering_id_filtered(self) -> None:
        obs = _adapt_frame_to_v2_obs(
            {
                "hero": "Dooley",
                "day": 4,
                "hour": 2,
                "phase": "ShopOrEvent",
                "board": [{"instance_id": "itm_1", "size": "Small", "tier": "Bronze"}],
                "stash": [{"instance_id": "itm_2", "size": "Medium", "tier": "Silver"}],
                "skills": [],
                "offerings": [
                    {"slot": 0, "instance_id": "itm_2", "size": "Medium", "tier": "Silver", "price": 4},
                    {"slot": 1, "instance_id": "itm_3", "size": "Small", "tier": "Bronze", "price": 2},
                ],
                "legal_actions": [],
            }
        )
        self.assertEqual([o["instance_id"] for o in obs["offerings"]], ["itm_3"])

    def test_legal_v2_sync_filters_owned_offering(self) -> None:
        # P1-13: a pick action targeting an already-owned offering must be dropped from legal_v2
        obs = _adapt_frame_to_v2_obs(
            {
                "hero": "Dooley",
                "day": 4,
                "hour": 2,
                "phase": "ShopOrEvent",
                "board": [{"instance_id": "itm_1", "size": "Small", "tier": "Bronze"}],
                "stash": [],
                "skills": [],
                "offerings": [
                    {"slot": 0, "instance_id": "itm_1", "kind": "Item", "size": "Small", "tier": "Bronze", "price": 2},
                    {"slot": 1, "instance_id": "itm_3", "kind": "Item", "size": "Small", "tier": "Bronze", "price": 2},
                ],
                "legal_actions": [
                    {"id": 0, "cmd": "SelectItem", "slot": 0, "target_instance_id": "itm_1"},
                    {"id": 1, "cmd": "SelectItem", "slot": 1, "target_instance_id": "itm_3"},
                ],
            }
        )
        self.assertEqual([o["instance_id"] for o in obs["offerings"]], ["itm_3"])
        picks = [a for a in obs["legal_actions"] if a["command"] == "SelectItem"]
        self.assertEqual(len(picks), 1)
        self.assertEqual(picks[0]["card_id"], "itm_3")

    def test_pvp_prep_keeps_canonical_fight_action(self) -> None:
        # P1-13: PvPPrep with a pvp_ fight offering -> exactly one canonical SelectEncounter index 0
        obs = _adapt_frame_to_v2_obs(
            {
                "hero": "Dooley",
                "day": 3,
                "hour": 6,
                "phase": "PvPPrep",
                "board": [],
                "stash": [],
                "skills": [],
                "offerings": [
                    {"slot": 2, "instance_id": "pvp_abc", "kind": "EventEncounterCard", "price": 0},
                ],
                "legal_actions": [
                    {"id": 0, "cmd": "SelectEncounter", "slot": 2, "target_instance_id": "pvp_abc"},
                ],
            }
        )
        self.assertEqual(obs["offerings"], [])
        picks = [a for a in obs["legal_actions"] if a["command"] == "SelectEncounter"]
        self.assertEqual(len(picks), 1)
        self.assertEqual(picks[0]["index"], 0)
        self.assertIsNone(picks[0]["card_id"])

    def test_pvp_prep_empty_offerings_clears_dangling_select(self) -> None:
        # P1-13: PvPPrep with no fight offering -> dangling SelectEncounter removed
        obs = _adapt_frame_to_v2_obs(
            {
                "hero": "Dooley",
                "day": 3,
                "hour": 6,
                "phase": "PvPPrep",
                "board": [],
                "stash": [],
                "skills": [],
                "offerings": [],
                "legal_actions": [
                    {"id": 0, "cmd": "SelectEncounter", "slot": 0},
                    {"id": 1, "cmd": "SellCard", "target_instance_id": "itm_x"},
                ],
            }
        )
        self.assertEqual(obs["offerings"], [])
        self.assertFalse(any(a["command"] == "SelectEncounter" for a in obs["legal_actions"]))
        self.assertTrue(any(a["command"] == "SellCard" for a in obs["legal_actions"]))

    def test_prestige_zero_not_overwritten(self) -> None:
        vocab = json.loads((ROOT_DIR / "vocab" / "vocab.json").read_text(encoding="utf-8"))
        catalog = json.loads((ROOT_DIR / "vocab" / "catalog.json").read_text(encoding="utf-8"))
        enc = BazaarStateEncoder(vocab, catalog)

        obs = _adapt_frame_to_v2_obs(
            {
                "hero": "Dooley",
                "day": 8,
                "hour": 4,
                "phase": "ShopOrEvent",
                "prestige": 0,
                "max_hp": 1000,
                "legal_actions": [{"id": 0, "cmd": "ExitCurrentState"}],
            }
        )
        self.assertEqual(obs["prestige"], 0)
        encoded = enc.encode_obs(obs)
        # global_nums[7] is prestige / 20.0
        self.assertAlmostEqual(float(encoded["global_nums"][7]), 0.0, places=5)

    def test_can_reroll_and_shop_reroll_cost_alignment(self) -> None:
        # Legal actions include Reroll even if frame had can_reroll=False -> must become True
        obs1 = _adapt_frame_to_v2_obs(
            {
                "hero": "Dooley",
                "phase": "ShopOrEvent",
                "can_reroll": False,
                "reroll_cost": 4,
                "offerings": [{"slot": 0, "kind": "Item", "price": 6}],
                "legal_actions": [{"id": 0, "cmd": "Reroll"}],
            }
        )
        self.assertTrue(obs1["can_reroll"])
        self.assertEqual(obs1["reroll_cost"], 4)

        # Shop with Item offerings where player is out of gold (no Reroll action) preserves positive reroll_cost
        obs2 = _adapt_frame_to_v2_obs(
            {
                "hero": "Dooley",
                "phase": "ShopOrEvent",
                "can_reroll": False,
                "reroll_cost": 2,
                "offerings": [{"slot": 0, "kind": "Item", "price": 6}],
                "legal_actions": [{"id": 0, "cmd": "ExitCurrentState"}],
            }
        )
        self.assertFalse(obs2["can_reroll"])
        self.assertEqual(obs2["reroll_cost"], 2)

    def test_decode_neural_placement_unstashable_and_catalog_size(self) -> None:
        board = [
            {"instance_id": "core", "template_id": "t_core", "tags": ["Unstashable"], "socket": 2},
            {"instance_id": "item_a", "template_id": "t_a", "size": "Large", "socket": 4},
        ]
        stash = [
            {"instance_id": "item_b", "template_id": "t_b", "size": "Large", "socket": 0},
        ]
        catalog_cards = {"t_core": {"size": "Medium"}}
        # Give core a very low keep_logit; it must STILL be selected because it is Unstashable!
        keep_logits = np.array([-10.0, 1.0, 5.0], dtype=np.float32)
        slot_logits = np.zeros((3, 10), dtype=np.float32)
        slot_logits[0, 2] = 5.0
        slot_logits[2, 5] = 5.0

        # unlocked_sockets = 5 -> core (width 2, locked) + item_b (width 3, highest score) = 5
        arranged = decode_neural_placement(
            board,
            stash,
            keep_logits,
            slot_logits,
            unlocked_sockets=5,
            left_socket=2,
            catalog_cards=catalog_cards,
        )
        ids = [it["instance_id"] for it, _ in arranged]
        self.assertIn("core", ids)
        self.assertIn("item_b", ids)
        self.assertNotIn("item_a", ids)

    def test_v2_model_centered_placement_gt64_actions_losses_and_reload(self) -> None:
        vocab = json.loads((ROOT_DIR / "vocab" / "vocab.json").read_text(encoding="utf-8"))
        catalog = json.loads((ROOT_DIR / "vocab" / "catalog.json").read_text(encoding="utf-8"))
        enc = BazaarStateEncoder(vocab, catalog)

        # Build a tiny v2 model for fast CPU unit tests
        tiny_cfg = {
            "arch": "BazaarNet12M-v2",
            "d_model": 32,
            "n_heads": 4,
            "n_layers": 1,
            "dim_feedforward": 64,
        }
        model = BazaarNet12M.from_encoder(
            enc,
            d_model=32,
            n_heads=4,
            n_layers=1,
            dim_feedforward=64,
            dropout=0.0,
        )
        # Force deterministic slot preferences: item 0 -> slot 3, item 1 -> slot 5, both keep > 0
        with torch.no_grad():
            model.place_keep_head[-1].weight.zero_()
            model.place_keep_head[-1].bias.fill_(5.0)

        with tempfile.TemporaryDirectory() as tmpdir:
            pt_path = Path(tmpdir) / "dooley-test.pt"
            payload = {
                "model_config": tiny_cfg,
                "model_state": model.state_dict(),
                "vocab_hash": vocab.get("vocab_hash", ""),
                "stage": "test",
                "total_steps": 100,
                "hero": "Dooley",
            }
            torch.save(payload, str(pt_path))

            reg = ModelRegistry(Path(tmpdir), catalog, vocab)
            reg.select("dooley-test.pt", "Dooley")
            m1 = reg._get_torch_model("dooley-test.pt")
            self.assertIsNotNone(m1)

            # 1) Test > 64 legal actions does not crash
            many_actions = [{"id": i, "cmd": "SellCard", "label": f"Sell {i}"} for i in range(70)]
            frame_many = {
                "hero": "Dooley",
                "day": 5,
                "hour": 2,
                "phase": "ShopOrEvent",
                "victories": 4,
                "losses": 6,
                "board": [
                    {"instance_id": "b1", "template_id": "f80077ce-aeaf-44ae-9d41-644774682081", "size": "Medium", "socket": 3},
                    {"instance_id": "b2", "template_id": "f80077ce-aeaf-44ae-9d41-644774682081", "size": "Medium", "socket": 5},
                ],
                "legal_actions": many_actions,
            }
            res_many = reg.infer(frame_many, lang="en")
            self.assertEqual(len(res_many["top_actions"]), 8)

            # 2) Test losses >= 5 does NOT halve win_prob compared to losses == 0 (with identical logits)
            frame_l0 = dict(frame_many, losses=0, legal_actions=many_actions[:3])
            frame_l6 = dict(frame_many, losses=6, legal_actions=many_actions[:3])
            # Zero out weights so win10_raw and exp_wins are identical regardless of losses input
            with torch.no_grad():
                for p in m1.model.parameters():
                    p.zero_()
            r0 = m1.infer(frame_l0, lang="en")
            r6 = m1.infer(frame_l6, lang="en")
            self.assertAlmostEqual(r0["win_prob"], r6["win_prob"], places=4)

            # 3) Test centered contiguous board [socket 3 (w=2), socket 5 (w=2)] in unlocked=6 (left_socket=2)
            # has placement_changed == False when order matches
            frame_centered = {
                "hero": "Dooley",
                "day": 3,
                "hour": 2,
                "level": 2,
                "unlocked_sockets": 6,
                "board_left_socket": 2,
                "phase": "ShopOrEvent",
                "board": [
                    {"instance_id": "b1", "template_id": "f80077ce-aeaf-44ae-9d41-644774682081", "size": "Medium", "socket": 3},
                    {"instance_id": "b2", "template_id": "f80077ce-aeaf-44ae-9d41-644774682081", "size": "Medium", "socket": 5},
                ],
                "legal_actions": [{"id": 0, "cmd": "ExitCurrentState"}],
            }
            rc = m1.infer(frame_centered, lang="en")
            self.assertFalse(rc["placement_changed"])

            # 4) Test Combat phase gates placement off
            frame_combat = dict(frame_centered, phase="Combat")
            r_combat = m1.infer(frame_combat, lang="en")
            self.assertEqual(r_combat["placement"], [])
            self.assertFalse(r_combat["placement_changed"])

            # 5) Test ModelRegistry reloads overwritten .pt file
            payload["total_steps"] = 200
            torch.save(payload, str(pt_path))
            # Bump mtime explicitly to guarantee filesystem mtime change
            st = pt_path.stat()
            os.utime(pt_path, ns=(st.st_atime_ns, st.st_mtime_ns + 1_000_000_000))
            m2 = reg._get_torch_model("dooley-test.pt")
            self.assertIsNot(m1, m2)
            self.assertIn("200", m2.info.stage)

    def test_guess_hero_from_name_token_boundaries(self) -> None:
        self.assertEqual(ModelRegistry._guess_hero_from_name("remake-all"), "ALL")
        self.assertEqual(ModelRegistry._guess_hero_from_name("maker_v2"), "ALL")
        self.assertEqual(ModelRegistry._guess_hero_from_name("mak-ppo-80m"), "Mak")
        self.assertEqual(ModelRegistry._guess_hero_from_name("dooley_v2"), "Dooley")

    def test_sell_card_label_includes_location(self) -> None:
        catalog = json.loads((ROOT_DIR / "vocab" / "catalog.json").read_text(encoding="utf-8"))
        frame = {
            "board": [
                {"instance_id": "i1", "template_id": "f80077ce-aeaf-44ae-9d41-644774682081", "tier": "Gold", "socket": 4}
            ],
            "stash": [
                {"instance_id": "i2", "template_id": "f80077ce-aeaf-44ae-9d41-644774682081", "tier": "Gold", "socket": 1}
            ],
        }
        inst_meta = build_instance_meta(frame)
        lbl_board = format_action_label(
            {"cmd": "SellCard", "target_instance_id": "i1"}, inst_meta, catalog["cards"], lang="en"
        )
        lbl_stash = format_action_label(
            {"cmd": "SellCard", "target_instance_id": "i2"}, inst_meta, catalog["cards"], lang="en"
        )
        self.assertIn("[Board:4]", lbl_board)
        self.assertIn("[Stash:1]", lbl_stash)

    def test_new_collector_hour_not_double_shifted(self) -> None:
        # T1 alignment: new-collector frames report the raw 1-based official hour (select h1 ->
        # shop h2). Only old "RunState" frames get the historical +1 pre-ack repair.
        obs = _adapt_frame_to_v2_obs(
            {
                "hero": "Dooley",
                "day": 8,
                "hour": 2,
                "phase": "ShopOrEvent",
                "offerings": [{"slot": 0, "kind": "Item", "price": 4}],
                "legal_actions": [{"id": 0, "cmd": "SelectItem", "slot": 0}],
            }
        )
        self.assertEqual(obs["hour"], 2)
        old = _adapt_frame_to_v2_obs(
            {
                "hero": "Dooley",
                "day": 8,
                "hour": 1,
                "phase": "RunState",
                "offerings": [{"slot": 0, "kind": "Item", "price": 4}],
                "legal_actions": [{"id": 0, "cmd": "SelectItem", "slot": 0}],
            }
        )
        self.assertEqual(old["hour"], 2)

    def test_mixed_event_combat_deal_stays_shop_or_event(self) -> None:
        # PvESelect requires ALL offerings to be CombatEncounterCard (LegalOracle.InferPhase);
        # a mixed event+combat deal inside an event screen is ShopOrEvent.
        obs = _adapt_frame_to_v2_obs(
            {
                "hero": "Dooley",
                "day": 4,
                "hour": 3,
                "phase": "RunState",
                "offerings": [
                    {"slot": 0, "kind": "EventEncounterCard", "template_id": "e1"},
                    {"slot": 1, "kind": "CombatEncounterCard", "template_id": "c1"},
                ],
                "legal_actions": [
                    {"id": 0, "cmd": "SelectEncounter", "slot": 0},
                    {"id": 1, "cmd": "SelectEncounter", "slot": 1},
                ],
            }
        )
        self.assertEqual(obs["phase"], "ShopOrEvent")
        pure = _adapt_frame_to_v2_obs(
            {
                "hero": "Dooley",
                "day": 4,
                "hour": 3,
                "phase": "RunState",
                "offerings": [
                    {"slot": 0, "kind": "CombatEncounterCard", "template_id": "c1"},
                    {"slot": 1, "kind": "CombatEncounterCard", "template_id": "c2"},
                ],
                "legal_actions": [{"id": 0, "cmd": "SelectEncounter", "slot": 0}],
            }
        )
        self.assertEqual(pure["phase"], "PvESelect")

    def test_event_step_remap_keeps_item_and_skill_commands(self) -> None:
        # MapHumanCommand parity: in event-step phases only NON-item/skill offerings remap
        # SelectEncounter -> SelectItem; genuine Item/SkillCard picks keep their command.
        obs = _adapt_frame_to_v2_obs(
            {
                "hero": "Dooley",
                "day": 3,
                "hour": 2,
                "phase": "ShopOrEvent",
                "offerings": [
                    {"slot": 0, "kind": "Item", "template_id": "i1", "price": 2},
                    {"slot": 1, "kind": "SkillCard", "template_id": "s1", "price": 2},
                    {"slot": 2, "kind": "EncounterStepCard", "template_id": "st1", "price": 0},
                ],
                "legal_actions": [
                    {"id": 0, "cmd": "SelectEncounter", "slot": 0},
                    {"id": 1, "cmd": "SelectEncounter", "slot": 1},
                    {"id": 2, "cmd": "SelectEncounter", "slot": 2},
                ],
            }
        )
        cmds = [a["command"] for a in obs["legal_actions"]]
        self.assertEqual(cmds, ["SelectEncounter", "SelectEncounter", "SelectItem"])

    def test_framing_error_closes_connection(self) -> None:
        with self._connect() as s:
            # Send invalid frame length (0) to trigger ValueError in recv_msg
            s.sendall(struct.pack(">I", 0))
            err = recv_msg(s)
            self.assertIsNotNone(err)
            self.assertFalse(err["ok"])
            # Server should close connection after framing error
            self.assertIsNone(recv_msg(s))


if __name__ == "__main__":
    unittest.main(verbosity=2)
