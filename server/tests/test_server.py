"""Self-contained automated tests for BazaarAdvisor local TCP inference server."""
from __future__ import annotations

import socket
import sys
import tempfile
import threading
import unittest
from pathlib import Path

SERVER_DIR = Path(__file__).resolve().parent.parent
ROOT_DIR = SERVER_DIR.parent
sys.path.insert(0, str(SERVER_DIR))

from advisor_server import AdvisorServer
from model_registry import _adapt_frame_to_v2_obs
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


if __name__ == "__main__":
    unittest.main(verbosity=2)
