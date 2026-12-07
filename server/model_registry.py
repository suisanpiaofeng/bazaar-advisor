"""Model discovery, metadata inspection, and hot-switching for BazaarAdvisor."""
from __future__ import annotations

import math
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any

import numpy as np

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


def build_instance_meta(frame: dict[str, Any]) -> dict[str, dict[str, str]]:
    inst_meta: dict[str, dict[str, str]] = {}
    for section in ("board", "offerings", "stash", "skills"):
        for item in frame.get(section) or []:
            iid = item.get("instance_id")
            if iid:
                inst_meta[iid] = {
                    "template_id": item.get("template_id") or "",
                    "tier": item.get("tier") or "",
                }
    return inst_meta


def resolve_action_target(
    action: dict[str, Any],
    inst_meta: dict[str, dict[str, str]],
) -> tuple[str, str]:
    tid = action.get("target_template_id") or ""
    tier = ""
    iid = action.get("target_instance_id") or ""
    if iid and iid in inst_meta:
        tid = tid or inst_meta[iid]["template_id"]
        tier = inst_meta[iid]["tier"]
    return tid, tier


def format_action_label(
    action: dict[str, Any],
    inst_meta: dict[str, dict[str, str]],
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

    if title:
        prefix = f"{cmd_disp}[{slot}]" if slot is not None else cmd_disp
        return f"{prefix} {title} ({tier_disp})" if tier_disp else f"{prefix} {title}"
    if is_zh:
        if cmd in ("Reroll", "ExitCurrentState"):
            return cmd_disp
        if slot is not None:
            return f"{cmd_disp}[{slot}]"
        return cmd_disp
    return action.get("label", cmd)


def rank_actions(
    legal: list[dict[str, Any]],
    scores: list[float],
    inst_meta: dict[str, dict[str, str]],
    catalog_cards: dict[str, Any],
    lang: str,
) -> list[dict[str, Any]]:
    if scores:
        mx = max(scores)
        exps = [math.exp(max(min(s - mx, 20.0), -20.0)) for s in scores]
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

        self.info = ModelInfo(
            file=ckpt_path.name,
            hero=str(meta.get("hero") or "ALL"),
            arch=str(meta.get("arch") or "bazaarnet"),
            vocab_hash=str(meta.get("vocab_hash") or ""),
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
        losses = int(frame.get("losses") or 0)
        expected_wins = max(float(wins), min(10.0, exp_wins_raw))
        if wins >= 10:
            win_prob = 1.0
        elif losses >= 5 and wins < 10:
            win_prob = max(0.01, min(0.99, win10_raw * 0.5))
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
    offerings_in = frame.get("offerings") or []
    sel_free = bool(frame.get("selection_is_free"))
    raw_phase = str(frame.get("phase") or "")
    is_live_runstate = raw_phase == "RunState"
    is_pvp = any(str(o.get("instance_id") or "").startswith("pvp_") for o in offerings_in)

    if is_live_runstate or raw_phase in ("", "Unknown"):
        if is_pvp:
            phase = "PvPPrep"
        elif any(o.get("kind") == "CombatEncounterCard" for o in offerings_in):
            phase = "PvESelect"
        elif offerings_in and all(o.get("kind") == "EventEncounterCard" for o in offerings_in):
            phase = "EncounterSelect"
        elif offerings_in:
            phase = "ShopOrEvent"
        elif int(frame.get("day") or 1) <= 1 and int(frame.get("hour") or 0) == 0:
            phase = "StartRun"
        else:
            phase = "ShopOrEvent"
    else:
        phase = raw_phase

    offerings_v2 = []
    if phase != "PvPPrep":
        for i, o in enumerate(offerings_in):
            oo = dict(o)
            if "index" not in oo:
                oo["index"] = int(oo.get("slot") if oo.get("slot") is not None else i)
            if "is_free" not in oo:
                oo["is_free"] = sel_free
            offerings_v2.append(oo)

    legal_in = frame.get("legal_actions") or []
    legal_v2 = []
    can_reroll = False
    for a in legal_in:
        cmd = a.get("command") or a.get("cmd") or ""
        if cmd == "Reroll":
            can_reroll = True
        idx = a.get("index")
        if idx is None:
            idx = a.get("slot") if a.get("slot") is not None else -1
        cid = a.get("card_id") or a.get("target_instance_id")
        legal_v2.append(
            {
                "command": cmd,
                "index": int(idx),
                "card_id": cid,
                "target_section": a.get("target_section"),
                "target_socket": a.get("target_socket", -1),
            }
        )

    lv = int(frame.get("level") or 1)
    unlocked = min(10, 4 + 2 * max(0, lv - 1))
    obs = dict(frame)
    obs["phase"] = phase
    if is_live_runstate:
        obs["hour"] = min(6, int(frame.get("hour") or 0) + 1)
    if phase == "PvPPrep" and not obs.get("pvp_opponent_public"):
        obs["pvp_opponent_public"] = {
            "hero": "",
            "level": lv,
            "victories": 0,
        }
    obs["offerings"] = offerings_v2
    obs["legal_actions"] = legal_v2
    obs.setdefault("xp", 0)
    obs.setdefault("health_max", 300)
    obs.setdefault("prestige", 20)
    obs.setdefault("fates_used", False)
    obs.setdefault("unlocked_sockets", unlocked)
    obs.setdefault("can_reroll", can_reroll)
    obs.setdefault("reroll_cost", 2)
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
        self.info = ModelInfo(
            file=ckpt_path.name,
            hero=ModelRegistry._guess_hero_from_name(ckpt_path.stem),
            arch=str(cfg.get("arch") or "BazaarNet12M-v2"),
            vocab_hash=str(payload.get("vocab_hash") or ""),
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
        do_place = (len(board_items) + len(stash_items)) >= 2
        with torch.inference_mode():
            out = self.model(batch, compute_policy=True, compute_placement=do_place, compute_affinity=False)
            pvp_win_prob = float(torch.sigmoid(out["pvp_logit"][0]).item())
            win10_raw = float(torch.sigmoid(out["win10_logit"][0]).item())
            exp_wins_raw = float(out["exp_wins"][0].item())
            act_logits = out["action_logits"][0, : len(legal)].detach().float().cpu().tolist()
            keep_logits_np = out["place_keep_logit"][0].detach().float().cpu().numpy() if do_place else None
            slot_logits_np = out["place_slot_logits"][0].detach().float().cpu().numpy() if do_place else None

        placement_list: list[dict[str, Any]] = []
        placement_changed = False
        if do_place and keep_logits_np is not None and slot_logits_np is not None:
            unlocked = int(obs.get("unlocked_sockets") or 10)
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
            )
            is_zh = lang.lower().startswith("zh")
            for it, to_sock in arranged:
                iid = str(it.get("instance_id") or "")
                tid = str(it.get("template_id") or "")
                from_sec = "Board" if iid in board_ids else "Stash"
                raw_sock = it.get("socket")
                try:
                    from_sock = int(str(raw_sock).replace("Socket_", "")) if raw_sock is not None and str(raw_sock) != "" else -1
                except ValueError:
                    from_sock = -1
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
        losses = int(frame.get("losses") or 0)
        expected_wins = max(float(wins), min(10.0, exp_wins_raw))
        if wins >= 10:
            win_prob = 1.0
        elif losses >= 5 and wins < 10:
            win_prob = max(0.01, min(0.99, win10_raw * 0.5))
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
        self.heuristic = HeuristicModel(catalog)
        self.available: dict[str, ModelInfo] = {self.heuristic.info.file: self.heuristic.info}
        self._loaded_torch: dict[str, Any] = {}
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
                        meta = payload["meta"]
                    elif isinstance(payload.get("model_config"), dict):
                        steps = int(payload.get("total_steps") or 0)
                        stage = str(payload.get("stage") or "v2")
                        meta = {
                            "arch": payload["model_config"].get("arch") or "BazaarNet12M-v2",
                            "vocab_hash": payload.get("vocab_hash") or "",
                            "stage": f"{stage}@{steps:,}" if steps > 0 else stage,
                            "is_v2": True,
                        }
            except Exception:
                meta = {}
        self._meta_cache[pt] = (st.st_mtime_ns, st.st_size, meta)
        return meta

    def refresh(self) -> list[dict[str, Any]]:
        self.available = {self.heuristic.info.file: self.heuristic.info}
        if self.models_dir.exists():
            try:
                self._last_dir_mtime_ns = self.models_dir.stat().st_mtime_ns
            except OSError:
                pass
            for pt in sorted(self.models_dir.glob("*.pt")):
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
        return [m.to_dict() for m in self.available.values()]

    @staticmethod
    def _guess_hero_from_name(stem: str) -> str:
        low = stem.lower()
        for h in ("Dooley", "Vanessa", "Pygmalien", "Mak", "Jules", "Stelle", "Karnok", "TheDragons"):
            if h.lower() in low:
                return h
        return "ALL"

    def _resolve_active(self, model_spec: str, hero: str) -> str:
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
        self.refresh()
        self.pinned = model_spec or "auto"
        return self._resolve_active(self.pinned, hero)

    def _get_torch_model(self, key: str) -> Any:
        if not HAS_TORCH or not self.vocab:
            return None
        cached = self._loaded_torch.get(key)
        if cached is not None:
            return cached
        pt_path = self.models_dir / key
        if not pt_path.exists():
            return None
        try:
            device = "cuda" if torch.cuda.is_available() else "cpu"
            meta = self._inspect_pt_meta(pt_path)
            if meta.get("is_v2"):
                loaded: Any = TorchBazaarModelV2(pt_path, self.vocab, self.catalog, device=device)
            else:
                loaded = TorchBazaarModel(pt_path, self.vocab, self.catalog, device=device)
            self._loaded_torch[key] = loaded
            return loaded
        except Exception:
            return None

    def infer(self, frame: dict[str, Any], lang: str = "en") -> dict[str, Any]:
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
        if info is not None and info.backend == "torch":
            torch_model = self._get_torch_model(self.active_key)
            if torch_model is not None:
                return torch_model.infer(frame, lang=lang)
        res = self.heuristic.infer(frame, lang=lang)
        res["model"] = self.heuristic.info.file
        return res
