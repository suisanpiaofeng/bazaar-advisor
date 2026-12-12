"""Model discovery, metadata inspection, and hot-switching for BazaarAdvisor."""
from __future__ import annotations

import logging
import math
import re
import threading
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any

import numpy as np

logger = logging.getLogger(__name__)

try:
    import torch
    from bazaar_model import CMD_TO_ID, BazaarNet, UnifiedEncoder
    from model_v2 import BazaarNet12M, BazaarStateEncoder, decode_neural_placement

    HAS_TORCH = True
except Exception:
    torch = None  # type: ignore[assignment]
    CMD_TO_ID = {}
    BazaarNet = None  # type: ignore[assignment,misc]
    UnifiedEncoder = None  # type: ignore[assignment,misc]
    BazaarNet12M = None  # type: ignore[assignment,misc]
    BazaarStateEncoder = None  # type: ignore[assignment,misc]
    HAS_TORCH = False

CMD_ZH = {
    "SelectItem": "选择物品",
    "SelectSkill": "选择技能",
    "SelectEncounter": "选择事件",
    "SellCard": "出售",
    "MoveItem": "移动",
    "Reroll": "刷新商店",
    "CommitToPedestal": "放入祭坛",
    "ExitCurrentState": "离开/继续",
}
TIER_ZH = {
    "Bronze": "青铜",
    "Silver": "白银",
    "Gold": "黄金",
    "Diamond": "钻石",
    "Legendary": "传奇",
}


def build_instance_meta(frame: dict[str, Any]) -> dict[str, dict[str, Any]]:
    inst_meta: dict[str, dict[str, Any]] = {}
    for section in ("board", "offerings", "stash", "skills"):
        for item in frame.get(section) or []:
            iid = item.get("instance_id")
            if iid:
                inst_meta[iid] = {
                    "template_id": item.get("template_id") or "",
                    "tier": item.get("tier") or "",
                    "section": section,
                    "socket": item.get("socket"),
                }
    return inst_meta


def resolve_action_target(
    action: dict[str, Any],
    inst_meta: dict[str, dict[str, Any]],
) -> tuple[str, str]:
    tid = action.get("target_template_id") or ""
    tier = ""
    iid = action.get("target_instance_id") or ""
    if iid and iid in inst_meta:
        tid = tid or str(inst_meta[iid].get("template_id") or "")
        tier = str(inst_meta[iid].get("tier") or "")
    return tid, tier


def format_action_label(
    action: dict[str, Any],
    inst_meta: dict[str, dict[str, Any]],
    catalog_cards: dict[str, Any],
    lang: str = "en",
) -> str:
    cmd = action.get("cmd", "")
    tid, tier = resolve_action_target(action, inst_meta)
    card = catalog_cards.get(tid) if tid else None
    is_zh = lang.lower().startswith("zh")
    title = ""
    if isinstance(card, dict):
        if is_zh:
            title = card.get("title_zh") or card.get("title") or card.get("internal_name") or ""
        else:
            title = card.get("title") or card.get("internal_name") or ""
    cmd_disp = CMD_ZH.get(cmd, cmd) if is_zh else cmd
    tier_disp = TIER_ZH.get(tier, tier) if (is_zh and tier) else tier
    slot = action.get("slot")
    tid_inst = str(action.get("target_instance_id") or "")
    if tid_inst.startswith("pvp_"):
        return "进入 PvP 战斗" if is_zh else "Start PvP Combat"

    loc_suffix = ""
    if cmd == "SellCard" and tid_inst and tid_inst in inst_meta:
        sec = str(inst_meta[tid_inst].get("section") or "")
        sock = inst_meta[tid_inst].get("socket")
        sec_disp = (
            ("场上" if is_zh else "Board")
            if sec == "board"
            else (("背包" if is_zh else "Stash") if sec == "stash" else sec)
        )
        if sec_disp:
            loc_suffix = f" [{sec_disp}:{sock}]" if sock is not None else f" [{sec_disp}]"

    if title:
        prefix = f"{cmd_disp}[{slot}]" if slot is not None else cmd_disp
        base = f"{prefix} {title} ({tier_disp})" if tier_disp else f"{prefix} {title}"
        return f"{base}{loc_suffix}"
    if is_zh:
        if cmd in ("Reroll", "ExitCurrentState"):
            return cmd_disp
        if slot is not None:
            return f"{cmd_disp}[{slot}]"
        return f"{cmd_disp}{loc_suffix}"
    return action.get("label", cmd)


def rank_actions(
    legal: list[dict[str, Any]],
    scores: list[float],
    inst_meta: dict[str, dict[str, Any]],
    catalog_cards: dict[str, Any],
    lang: str,
) -> list[dict[str, Any]]:
    if legal:
        aligned_scores = [float(scores[idx]) if idx < len(scores) else -1e4 for idx in range(len(legal))]
        mx = max(aligned_scores)
        exps = [math.exp(max(min(s - mx, 20.0), -20.0)) for s in aligned_scores]
        tot = sum(exps) or 1.0
        probs = [e / tot for e in exps]
    else:
        probs = []

    base_prob = 1.0 / max(len(legal), 1)
    return sorted(
        [
            {
                "action_id": a.get("id", idx),
                "cmd": a.get("cmd", ""),
                "prob": round(probs[idx], 4),
                "delta_win": round((probs[idx] - base_prob) * 0.1, 4),
                "label": format_action_label(a, inst_meta, catalog_cards, lang=lang),
            }
            for idx, a in enumerate(legal)
        ],
        key=lambda x: x["prob"],
        reverse=True,
    )[:8]


@dataclass
class ModelInfo:
    file: str
    hero: str
    arch: str
    vocab_hash: str
    stage: str
    backend: str  # "heuristic" or "torch"

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


class HeuristicModel:
    """Zero-dependency baseline scorer used before trained .pt checkpoints are placed."""

    def __init__(self, catalog: dict[str, Any]) -> None:
        self.catalog_cards = catalog.get("cards") or {}
        self.info = ModelInfo(
            file="builtin:heuristic",
            hero="ALL",
            arch="heuristic-v0",
            vocab_hash=catalog.get("vocab_hash", ""),
            stage="baseline",
            backend="heuristic",
        )

    def infer(self, frame: dict[str, Any], lang: str = "en") -> dict[str, Any]:
        board = frame.get("board") or []
        skills = frame.get("skills") or []
        day = max(int(frame.get("day") or 1), 1)
        wins = int(frame.get("victories") or 0)
        losses = int(frame.get("losses") or 0)
        legal = frame.get("legal_actions") or []
        inst_meta = build_instance_meta(frame)

        tier_score = {"Bronze": 1.0, "Silver": 1.6, "Gold": 2.4, "Diamond": 3.4, "Legendary": 4.2}
        board_power = sum(tier_score.get(it.get("tier", "Bronze"), 1.0) for it in board) + 0.8 * len(skills)
        expected_power = 2.0 + 1.15 * day
        z = 0.35 * (board_power - expected_power) + 0.25 * (wins - losses)
        pvp_win_prob = 1.0 / (1.0 + math.exp(-max(min(z, 6.0), -6.0)))
        expected_wins = max(0.0, min(10.0, wins + (10 - wins) * pvp_win_prob * 0.7))
        win_prob = max(0.01, min(0.99, (expected_wins / 10.0) ** 1.25))

        cmd_prior = {
            "SelectSkill": 2.0,
            "CommitToPedestal": 1.8,
            "SelectItem": 1.4,
            "SelectEncounter": 1.3,
            "MoveItem": 0.9,
            "Reroll": 0.7,
            "ExitCurrentState": 0.6,
            "SellCard": 0.4,
        }
        has_pick = any(a.get("cmd") in ("SelectItem", "SelectSkill", "SelectEncounter") for a in legal)
        is_free = bool(frame.get("selection_is_free"))
        scores = []
        for a in legal:
            cmd = a.get("cmd", "")
            s = cmd_prior.get(cmd, 0.5)
            if is_free and has_pick:
                if cmd == "ExitCurrentState":
                    s -= 5.0
                elif cmd == "Reroll":
                    s -= 2.0
                elif cmd == "SellCard":
                    s -= 2.0
            scores.append(s)
        ranked = rank_actions(legal, scores, inst_meta, self.catalog_cards, lang)

        return {
            "model": self.info.file,
            "win_prob": round(win_prob, 4),
            "expected_wins": round(expected_wins, 2),
            "pvp_win_prob": round(pvp_win_prob, 4),
            "top_actions": ranked,
            "placement": [],
            "placement_changed": False,
        }


class TorchBazaarModel:
    """Loaded PyTorch BazaarNet checkpoint for real-time local inference."""

    def __init__(
        self,
        ckpt_path: Path,
        vocab: dict[str, Any],
        catalog: dict[str, Any],
        device: str = "cpu",
    ) -> None:
        self.ckpt_path = ckpt_path
        self.catalog_cards = catalog.get("cards") or {}
        self.encoder = UnifiedEncoder(vocab, catalog)
        self.device = torch.device(device)

        payload = torch.load(str(ckpt_path), map_location=self.device, weights_only=False)
        meta = payload.get("meta") or {}
        cfg = meta.get("config") or {}
        self.model = BazaarNet(**cfg).to(self.device)
        self.model.load_state_dict(payload["state_dict"], strict=True)
        self.model.eval()

        ckpt_vh = str(meta.get("vocab_hash") or "")
        local_vh = str(vocab.get("vocab_hash") or "")
        if ckpt_vh and local_vh and ckpt_vh != local_vh:
            logger.warning(
                "vocab_hash mismatch for %s: checkpoint=%s, local=%s",
                ckpt_path.name,
                ckpt_vh,
                local_vh,
            )

        self.info = ModelInfo(
            file=ckpt_path.name,
            hero=str(meta.get("hero") or "ALL"),
            arch=str(meta.get("arch") or "bazaarnet"),
            vocab_hash=ckpt_vh,
            stage=str(meta.get("stage") or "stage1"),
            backend="torch",
        )

    def infer(self, frame: dict[str, Any], lang: str = "en") -> dict[str, Any]:
        enc = self.encoder.encode_frame(frame)
        with torch.inference_mode():
            out = self.model(
                torch.from_numpy(enc["card_ids"]).unsqueeze(0).to(self.device),
                torch.from_numpy(enc["tier_ids"]).unsqueeze(0).to(self.device),
                torch.from_numpy(enc["size_ids"]).unsqueeze(0).to(self.device),
                torch.from_numpy(enc["enchant_ids"]).unsqueeze(0).to(self.device),
                torch.from_numpy(enc["section_ids"]).unsqueeze(0).to(self.device),
                torch.from_numpy(enc["nums"]).unsqueeze(0).to(self.device),
                torch.from_numpy(enc["mask"]).unsqueeze(0).to(self.device),
                torch.tensor([int(enc["hero_id"])], dtype=torch.long, device=self.device),
                torch.from_numpy(enc["global_nums"]).unsqueeze(0).to(self.device),
            )
            pvp_win_prob = float(torch.sigmoid(out["pvp_logit"][0]).item())
            win10_raw = float(torch.sigmoid(out["win10_logit"][0]).item())
            exp_wins_raw = float(out["exp_wins"][0].item())
            cmd_logits = out["cmd_logits"][0].detach().cpu().numpy()
            affinity = out["affinity_logits"][0].detach().cpu().numpy()

        # Blend model expected wins with already-secured run victories floor
        wins = int(frame.get("victories") or 0)
        expected_wins = max(float(wins), min(10.0, exp_wins_raw))
        if wins >= 10:
            win_prob = 1.0
        else:
            win_prob = max(0.01, min(0.99, 0.55 * win10_raw + 0.45 * ((expected_wins / 10.0) ** 1.25)))

        legal = frame.get("legal_actions") or []
        inst_meta = build_instance_meta(frame)
        cards_vocab = self.encoder.cards_vocab

        # Center affinity over non-zero card tokens so differences between candidates stand out clearly
        aff_mean = float(affinity[1:].mean()) if len(affinity) > 1 else 0.0
        aff_std = float(affinity[1:].std()) if len(affinity) > 1 else 1.0
        aff_scale = max(aff_std, 1e-3)

        scores: list[float] = []
        for a in legal:
            cmd = a.get("cmd", "")
            base = float(cmd_logits[CMD_TO_ID[cmd]]) if cmd in CMD_TO_ID else 0.0
            tid, _ = resolve_action_target(a, inst_meta)
            cid = cards_vocab.get(tid, 0) if tid else 0
            z_aff = (float(affinity[cid]) - aff_mean) / aff_scale if cid > 0 else 0.0
            if cmd in ("SelectItem", "SelectSkill", "SelectEncounter", "CommitToPedestal"):
                scores.append(base + 0.75 * z_aff)
            elif cmd == "SellCard":
                scores.append(base - 0.55 * z_aff)
            else:
                scores.append(base)

        ranked = rank_actions(legal, scores, inst_meta, self.catalog_cards, lang)
        return {
            "model": self.info.file,
            "win_prob": round(win_prob, 4),
            "expected_wins": round(expected_wins, 2),
            "pvp_win_prob": round(pvp_win_prob, 4),
            "top_actions": ranked,
            "placement": [],
            "placement_changed": False,
        }


def _adapt_frame_to_v2_obs(frame: dict[str, Any]) -> dict[str, Any]:
    """Adapt live BazaarAdvisor ObsFrame dict into BazaarStateEncoder observation format."""
    board_in = frame.get("board") or []
    stash_in = frame.get("stash") or []
    skills_in = frame.get("skills") or []
    owned_ids = {
        str(c.get("instance_id") or "")
        for c in (*board_in, *stash_in, *skills_in)
        if c.get("instance_id")
    }
    raw_offerings = frame.get("offerings") or []
    dropped_offering_ids: set[str] = set()
    dropped_offering_slots: set[int] = set()
    offerings_in: list[dict[str, Any]] = []
    for o in raw_offerings:
        oid = str(o.get("instance_id") or "")
        if oid and oid in owned_ids:
            dropped_offering_ids.add(oid)
            _sl = o.get("slot")
            if _sl is None:
                _sl = o.get("index")
            if _sl is not None:
                dropped_offering_slots.add(int(_sl))
            continue
        offerings_in.append(o)
    sel_free = bool(frame.get("selection_is_free"))
    raw_phase = str(frame.get("phase") or "")
    is_live_runstate = raw_phase == "RunState"
    is_pvp = any(str(o.get("instance_id") or "").startswith("pvp_") for o in offerings_in)

    if raw_phase == "StartRun":
        phase = "StartRun"
    elif is_live_runstate or raw_phase in ("", "Unknown"):
        if is_pvp:
            phase = "PvPPrep"
        elif offerings_in and all(o.get("kind") == "CombatEncounterCard" for o in offerings_in):
            # ALL-combat (not any): a mixed event+combat deal inside an event screen stays
            # ShopOrEvent, matching RunEngine / LegalOracle.InferPhase.
            phase = "PvESelect"
        elif offerings_in and all(
            o.get("kind") in ("EventEncounterCard", "PedestalEncounterCard") for o in offerings_in
        ):
            phase = "EncounterSelect"
        elif int(frame.get("day") or 1) <= 1 and int(frame.get("hour") or 0) <= 1 and not board_in and not skills_in:
            phase = "StartRun"
        elif offerings_in:
            phase = "ShopOrEvent"
        else:
            phase = "ShopOrEvent"
    else:
        phase = raw_phase

    # Strip socket/slot from skills so model_v2 encodes slot_left=-1, nums[0]=-1.0 (matching RunEngine)
    skills_v2 = []
    for sk in skills_in:
        sk_copy = dict(sk)
        sk_copy.pop("socket", None)
        sk_copy.pop("slot", None)
        skills_v2.append(sk_copy)

    offerings_v2 = []
    if phase != "PvPPrep":
        free_phase = phase in ("EncounterSelect", "PvESelect", "StartRun", "LevelUp", "Fates")
        for i, o in enumerate(offerings_in):
            oo = dict(o)
            if "index" not in oo:
                oo["index"] = int(oo.get("slot") if oo.get("slot") is not None else i)
            # Strip slot/socket so model_v2 encodes slot_left=-1, nums[0]=-1.0 (matching RunEngine.SerializeOffering)
            oo.pop("slot", None)
            oo.pop("socket", None)
            price = int(oo.get("price") or 0)
            if "is_free" not in oo:
                oo["is_free"] = bool(sel_free or free_phase or price == 0)
            if oo["is_free"]:
                oo["price"] = 0
            offerings_v2.append(oo)

    legal_in = frame.get("legal_actions") or []
    legal_v2 = []
    can_reroll = False
    is_event_step_phase = phase in ("StartRun", "ShopOrEvent", "LevelUp", "Fates")
    for a in legal_in:
        cmd = a.get("command") or a.get("cmd") or ""
        if cmd == "Reroll":
            can_reroll = True
        if is_event_step_phase and cmd == "SelectEncounter":
            # RecordingGate.MapHumanCommand bridge: only NON-item/skill offerings remap to
            # SelectItem in event-step phases. A genuine Item/SkillCard offering keeps its own
            # command (the old blanket remap turned priced items into space-check-free picks).
            _slot = a.get("slot") if a.get("slot") is not None else a.get("index")
            _off = None
            if _slot is not None:
                _off = next(
                    (
                        o for o in offerings_in
                        if int(o["slot"] if o.get("slot") is not None else o.get("index", -1)) == int(_slot)
                    ),
                    None,
                )
            if _off is None or _off.get("kind") not in ("Item", "SkillCard"):
                cmd = "SelectItem"
        idx = a.get("index")
        if idx is None:
            idx = a.get("slot") if a.get("slot") is not None else -1
        cid = a.get("card_id") or a.get("target_instance_id")
        # P1-13: keep legal_v2 in sync with offerings_in — drop pick actions whose target
        # offering was removed because the player already owns that card instance.
        if cmd in ("SelectItem", "SelectSkill", "SelectEncounter"):
            _raw_slot = a.get("slot")
            if _raw_slot is None:
                _raw_slot = a.get("index")
            if (cid and str(cid) in dropped_offering_ids) or (
                _raw_slot is not None and int(_raw_slot) in dropped_offering_slots
            ):
                continue
        if phase == "PvPPrep" and cmd == "SelectEncounter":
            cid = None
        legal_v2.append(
            {
                "command": cmd,
                "index": int(idx),
                "card_id": cid,
                "target_section": a.get("target_section"),
                "target_socket": a.get("target_socket", -1),
            }
        )

    # P1-13: in PvPPrep the v2 observation carries no offerings (matching RunEngine).
    # Clear SelectEncounter actions that point into that empty offering set, keeping only
    # the canonical index-0 "start fight" action when a PvP fight offering actually exists.
    if phase == "PvPPrep":
        _has_fight_offering = any(
            str(o.get("instance_id") or "").startswith("pvp_") for o in offerings_in
        )
        _non_pick = [a for a in legal_v2 if a["command"] != "SelectEncounter"]
        if _has_fight_offering:
            legal_v2 = [
                {
                    "command": "SelectEncounter",
                    "index": 0,
                    "card_id": None,
                    "target_section": None,
                    "target_socket": -1,
                }
            ] + _non_pick
        else:
            legal_v2 = _non_pick

    lv = int(frame.get("level") or 1)
    unlocked = min(10, 4 + 2 * max(0, lv - 1))
    obs = dict(frame)
    obs["phase"] = phase
    if is_live_runstate:
        # Old-collector "RunState" frames read the hour counter with pre-ack timing (lag 1);
        # keep the historical +1 repair for them only. New-collector frames (StateCollector since
        # the T1 alignment fix) already report the raw 1-based official hour — do NOT shift again.
        obs["hour"] = min(6, int(frame.get("hour") or 0) + 1)
    if phase == "PvPPrep" and not obs.get("pvp_opponent_public"):
        obs["pvp_opponent_public"] = {
            "hero": "",
            "level": lv,
            "victories": 0,
        }
    obs["skills"] = skills_v2
    obs["offerings"] = offerings_v2
    obs["legal_actions"] = legal_v2
    if obs.get("xp") is None:
        obs["xp"] = 0
    if obs.get("max_hp") is None:
        obs["max_hp"] = obs.get("health_max") if obs.get("health_max") is not None else 300
    if obs.get("health_max") is None:
        obs["health_max"] = obs["max_hp"]
    if obs.get("prestige") is None:
        obs["prestige"] = 20
    if obs.get("fates_used") is None:
        obs["fates_used"] = False
    if obs.get("unlocked_sockets") is None:
        obs["unlocked_sockets"] = unlocked

    obs["can_reroll"] = bool(can_reroll)
    raw_rc = frame.get("reroll_cost")
    has_shop_offerings = bool(offerings_in) and all(
        o.get("kind") in ("Item", "SkillCard") for o in offerings_in
    )
    if obs["can_reroll"]:
        obs["reroll_cost"] = int(raw_rc) if (raw_rc is not None and int(raw_rc) >= 0) else 2
    elif phase == "ShopOrEvent" and has_shop_offerings and raw_rc is not None and int(raw_rc) >= 0:
        obs["reroll_cost"] = int(raw_rc)
    else:
        obs["reroll_cost"] = -1
    return obs


class TorchBazaarModelV2:
    """Loaded BazaarNet-12M (v2) checkpoint (PPO/EMA/BC) for real-time local inference."""

    def __init__(
        self,
        ckpt_path: Path,
        vocab: dict[str, Any],
        catalog: dict[str, Any],
        device: str = "cpu",
    ) -> None:
        self.ckpt_path = ckpt_path
        self.catalog_cards = catalog.get("cards") or {}
        self.encoder = BazaarStateEncoder(vocab, catalog)
        self.device = torch.device(device)

        payload = torch.load(str(ckpt_path), map_location="cpu", weights_only=False)
        cfg = payload.get("model_config") or {}
        self.model = BazaarNet12M.from_encoder(
            self.encoder,
            d_model=int(cfg.get("d_model", 384)),
            n_heads=int(cfg.get("n_heads", 8)),
            n_layers=int(cfg.get("n_layers", 6)),
            dim_feedforward=int(cfg.get("dim_feedforward", 1536)),
            dropout=0.0,
        ).to(self.device)
        state = payload.get("ema_state") or payload.get("model_state") or payload.get("model_state_dict")
        self.model.load_state_dict(state, strict=True)
        self.model.eval()

        steps = int(payload.get("total_steps") or 0)
        stage = str(payload.get("stage") or "v2")
        ckpt_vh = str(payload.get("vocab_hash") or "")
        local_vh = str(vocab.get("vocab_hash") or "")
        if ckpt_vh and local_vh and ckpt_vh != local_vh:
            logger.warning(
                "vocab_hash mismatch for %s: checkpoint=%s, local=%s",
                ckpt_path.name,
                ckpt_vh,
                local_vh,
            )
        hero = str(payload.get("hero") or ModelRegistry._guess_hero_from_name(ckpt_path.stem))
        self.info = ModelInfo(
            file=ckpt_path.name,
            hero=hero,
            arch=str(cfg.get("arch") or "BazaarNet12M-v2"),
            vocab_hash=ckpt_vh,
            stage=f"{stage}@{steps:,}" if steps > 0 else stage,
            backend="torch",
        )

    def infer(self, frame: dict[str, Any], lang: str = "en") -> dict[str, Any]:
        legal = frame.get("legal_actions") or []
        obs = _adapt_frame_to_v2_obs(frame)
        enc = self.encoder.encode_obs(obs)
        batch = {
            k: torch.from_numpy(v).unsqueeze(0).to(self.device)
            if isinstance(v, np.ndarray)
            else torch.tensor([int(v)], dtype=torch.long, device=self.device)
            for k, v in enc.items()
        }
        board_items = obs.get("board") or []
        stash_items = obs.get("stash") or []
        phase = str(obs.get("phase") or "")
        do_place = (
            phase not in ("Combat", "Done", "StartRun")
            and (len(board_items) + len(stash_items)) >= 2
        )
        with torch.inference_mode():
            out = self.model(batch, compute_policy=True, compute_placement=do_place, compute_affinity=False)
            pvp_win_prob = float(torch.sigmoid(out["pvp_logit"][0]).item())
            win10_raw = float(torch.sigmoid(out["win10_logit"][0]).item())
            exp_wins_raw = float(out["exp_wins"][0].item())
            n_logits = min(len(legal), int(out["action_logits"].shape[1]))
            act_logits = out["action_logits"][0, :n_logits].detach().float().cpu().tolist()
            if len(legal) > n_logits:
                act_logits.extend([-1e4] * (len(legal) - n_logits))
            keep_logits_np = out["place_keep_logit"][0].detach().float().cpu().numpy() if do_place else None
            slot_logits_np = out["place_slot_logits"][0].detach().float().cpu().numpy() if do_place else None

        placement_list: list[dict[str, Any]] = []
        placement_changed = False
        if do_place and keep_logits_np is not None and slot_logits_np is not None:
            unlocked = int(obs.get("unlocked_sockets") if obs.get("unlocked_sockets") is not None else 10)
            raw_left = obs.get("board_left_socket")
            left_sock = int(raw_left) if raw_left is not None else ((10 - unlocked) // 2)
            board_ids = {str(it.get("instance_id") or "") for it in board_items}
            arranged = decode_neural_placement(
                board_items,
                stash_items,
                keep_logits_np,
                slot_logits_np,
                unlocked_sockets=unlocked,
                left_socket=left_sock,
                catalog_cards=self.catalog_cards,
            )

            def _parse_sock(it: dict[str, Any]) -> int:
                raw_sock = it.get("socket")
                try:
                    return (
                        int(str(raw_sock).replace("Socket_", ""))
                        if raw_sock is not None and str(raw_sock) != ""
                        else -1
                    )
                except ValueError:
                    return -1

            # Avoid false-positive placement_changed when current board already has the exact same
            # items in the exact same left-to-right contiguous order (e.g. centered instead of left-packed).
            if arranged and len(arranged) == len(board_items):
                cur_sorted = sorted(board_items, key=_parse_sock)
                cur_order = [str(it.get("instance_id") or "") for it in cur_sorted]
                rec_order = [str(it.get("instance_id") or "") for it, _ in arranged]
                if cur_order == rec_order:
                    cur_socks = [_parse_sock(it) for it in cur_sorted]
                    cur_widths = [
                        self.encoder._item_width(str(it.get("size") or ""), str(it.get("template_id") or ""))
                        for it in cur_sorted
                    ]
                    is_contiguous = all(
                        cur_socks[i] >= 0 and (i == 0 or cur_socks[i] == cur_socks[i - 1] + cur_widths[i - 1])
                        for i in range(len(cur_sorted))
                    )
                    total_w = sum(cur_widths)
                    if (
                        is_contiguous
                        and cur_socks[0] >= left_sock
                        and cur_socks[0] + total_w <= left_sock + unlocked
                    ):
                        shift = cur_socks[0] - left_sock
                        arranged = [(it, to_sock + shift) for it, to_sock in arranged]

            is_zh = lang.lower().startswith("zh")
            for it, to_sock in arranged:
                iid = str(it.get("instance_id") or "")
                tid = str(it.get("template_id") or "")
                from_sec = "Board" if iid in board_ids else "Stash"
                from_sock = _parse_sock(it)
                changed = (from_sec != "Board") or (from_sock != to_sock)
                if changed:
                    placement_changed = True
                card_meta = self.catalog_cards.get(tid) or {}
                if is_zh:
                    name = card_meta.get("title_zh") or card_meta.get("title") or card_meta.get("internal_name") or tid[:8]
                else:
                    name = card_meta.get("title") or card_meta.get("internal_name") or tid[:8]
                placement_list.append({
                    "instance_id": iid,
                    "template_id": tid,
                    "name": name,
                    "from_section": from_sec,
                    "from_socket": from_sock,
                    "to_socket": int(to_sock),
                    "changed": changed,
                })

        wins = int(frame.get("victories") or 0)
        expected_wins = max(float(wins), min(10.0, exp_wins_raw))
        if wins >= 10:
            win_prob = 1.0
        else:
            win_prob = max(0.01, min(0.99, 0.55 * win10_raw + 0.45 * ((expected_wins / 10.0) ** 1.25)))

        inst_meta = build_instance_meta(frame)
        ranked = rank_actions(legal, act_logits, inst_meta, self.catalog_cards, lang)
        return {
            "model": self.info.file,
            "win_prob": round(win_prob, 4),
            "expected_wins": round(expected_wins, 2),
            "pvp_win_prob": round(pvp_win_prob, 4),
            "top_actions": ranked,
            "placement": placement_list,
            "placement_changed": placement_changed,
        }


class ModelRegistry:
    """Manages hot-swappable checkpoints under models/ with heuristic fallback."""

    def __init__(
        self,
        models_dir: Path,
        catalog: dict[str, Any],
        vocab: dict[str, Any] | None = None,
    ) -> None:
        self.models_dir = models_dir
        self.catalog = catalog
        self.vocab = vocab or {}
        self._lock = threading.RLock()
        self.heuristic = HeuristicModel(catalog)
        self.available: dict[str, ModelInfo] = {self.heuristic.info.file: self.heuristic.info}
        self._loaded_torch: dict[str, tuple[int, int, Any]] = {}
        self._meta_cache: dict[Path, tuple[int, int, dict[str, Any]]] = {}
        self._last_dir_mtime_ns: int = -1
        self.active_key: str = self.heuristic.info.file
        self.pinned: str = "auto"
        self.refresh()

    def _inspect_pt_meta(self, pt: Path) -> dict[str, Any]:
        try:
            st = pt.stat()
            cached = self._meta_cache.get(pt)
            if cached is not None and cached[0] == st.st_mtime_ns and cached[1] == st.st_size:
                return cached[2]
        except OSError:
            return {}

        meta: dict[str, Any] = {}
        if HAS_TORCH:
            try:
                payload = torch.load(str(pt), map_location="cpu", weights_only=False)
                if isinstance(payload, dict):
                    if isinstance(payload.get("meta"), dict):
                        meta = dict(payload["meta"])
                    elif isinstance(payload.get("model_config"), dict):
                        steps = int(payload.get("total_steps") or 0)
                        stage = str(payload.get("stage") or "v2")
                        meta = {
                            "arch": payload["model_config"].get("arch") or "BazaarNet12M-v2",
                            "vocab_hash": payload.get("vocab_hash") or "",
                            "stage": f"{stage}@{steps:,}" if steps > 0 else stage,
                            "is_v2": True,
                        }
                        if payload.get("hero"):
                            meta["hero"] = str(payload["hero"])
            except Exception as exc:
                logger.warning("Failed to inspect checkpoint %s: %s", pt.name, exc)
                meta = {}
        self._meta_cache[pt] = (st.st_mtime_ns, st.st_size, meta)
        return meta

    def refresh(self) -> list[dict[str, Any]]:
        with self._lock:
            self.available = {self.heuristic.info.file: self.heuristic.info}
            existing_pts: set[Path] = set()
            if self.models_dir.exists():
                try:
                    self._last_dir_mtime_ns = self.models_dir.stat().st_mtime_ns
                except OSError:
                    pass
                for pt in sorted(self.models_dir.glob("*.pt")):
                    existing_pts.add(pt)
                    meta = self._inspect_pt_meta(pt)
                    hero = str(meta.get("hero") or self._guess_hero_from_name(pt.stem))
                    self.available[pt.name] = ModelInfo(
                        file=pt.name,
                        hero=hero,
                        arch=str(meta.get("arch") or "bazaarnet"),
                        vocab_hash=str(meta.get("vocab_hash") or ""),
                        stage=str(meta.get("stage") or "checkpoint"),
                        backend="torch",
                    )
            # Evict deleted checkpoints from caches to prevent VRAM/memory leaks
            for key in list(self._loaded_torch.keys()):
                if key not in self.available:
                    self._loaded_torch.pop(key, None)
            for pt_key in list(self._meta_cache.keys()):
                if pt_key not in existing_pts:
                    self._meta_cache.pop(pt_key, None)
            return [m.to_dict() for m in self.available.values()]

    @staticmethod
    def _guess_hero_from_name(stem: str) -> str:
        tokens = set(re.split(r"[^a-z0-9]+", stem.lower()))
        for h in ("Dooley", "Vanessa", "Pygmalien", "Mak", "Jules", "Stelle", "Karnok", "TheDragons"):
            if h.lower() in tokens:
                return h
        return "ALL"

    def _resolve_active(self, model_spec: str, hero: str) -> str:
        with self._lock:
            if model_spec != "auto" and model_spec in self.available:
                self.active_key = model_spec
                return self.active_key

            if hero:
                for key, info in self.available.items():
                    if info.backend == "torch" and info.hero.lower() == hero.lower():
                        self.active_key = key
                        return self.active_key
            for key, info in self.available.items():
                if info.backend == "torch" and info.hero.upper() == "ALL":
                    self.active_key = key
                    return self.active_key
            for key, info in self.available.items():
                if info.backend == "torch":
                    self.active_key = key
                    return self.active_key
            self.active_key = self.heuristic.info.file
            return self.active_key

    def select(self, model_spec: str = "auto", hero: str = "") -> str:
        with self._lock:
            self.refresh()
            self.pinned = model_spec or "auto"
            return self._resolve_active(self.pinned, hero)

    def _get_torch_model(self, key: str) -> Any:
        with self._lock:
            if not HAS_TORCH or not self.vocab:
                return None
            pt_path = self.models_dir / key
            try:
                st = pt_path.stat()
            except OSError:
                self._loaded_torch.pop(key, None)
                return None
            cached = self._loaded_torch.get(key)
            if cached is not None and cached[0] == st.st_mtime_ns and cached[1] == st.st_size:
                return cached[2]
            try:
                device = "cuda" if torch.cuda.is_available() else "cpu"
                meta = self._inspect_pt_meta(pt_path)
                if meta.get("is_v2"):
                    loaded: Any = TorchBazaarModelV2(pt_path, self.vocab, self.catalog, device=device)
                else:
                    loaded = TorchBazaarModel(pt_path, self.vocab, self.catalog, device=device)
                self._loaded_torch[key] = (st.st_mtime_ns, st.st_size, loaded)
                return loaded
            except Exception as exc:
                logger.exception("Failed to load torch checkpoint %s: %s", key, exc)
                self._loaded_torch.pop(key, None)
                return None

    def infer(self, frame: dict[str, Any], lang: str = "en") -> dict[str, Any]:
        with self._lock:
            if self.pinned == "auto":
                if self.models_dir.exists():
                    try:
                        if self.models_dir.stat().st_mtime_ns != self._last_dir_mtime_ns:
                            self.refresh()
                    except OSError:
                        pass
                hero = str(frame.get("hero") or "")
                self._resolve_active("auto", hero)
            info = self.available.get(self.active_key)
            torch_model = (
                self._get_torch_model(self.active_key)
                if (info is not None and info.backend == "torch")
                else None
            )
        if torch_model is not None:
            return torch_model.infer(frame, lang=lang)
        res = self.heuristic.infer(frame, lang=lang)
        res["model"] = self.heuristic.info.file
        return res
