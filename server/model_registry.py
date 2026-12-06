"""Model discovery, metadata inspection, and hot-switching for BazaarAdvisor."""
from __future__ import annotations

import math
from dataclasses import dataclass, asdict
from pathlib import Path
from typing import Any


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

    def infer(self, frame: dict[str, Any]) -> dict[str, Any]:
        board = frame.get("board") or []
        skills = frame.get("skills") or []
        day = max(int(frame.get("day") or 1), 1)
        wins = int(frame.get("victories") or 0)
        losses = int(frame.get("losses") or 0)
        legal = frame.get("legal_actions") or []

        # Simple sanity win-rate estimate from current board count, tier quality, and run record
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
        scores = [cmd_prior.get(a.get("cmd", ""), 0.5) for a in legal]
        if scores:
            mx = max(scores)
            exps = [math.exp(s - mx) for s in scores]
            tot = sum(exps)
            probs = [e / tot for e in exps]
        else:
            probs = []

        ranked = sorted(
            [
                {
                    "action_id": a.get("id", idx),
                    "cmd": a.get("cmd", ""),
                    "prob": round(probs[idx], 4),
                    "delta_win": round((probs[idx] - (1.0 / max(len(legal), 1))) * 0.1, 4),
                    "label": a.get("label", a.get("cmd", "")),
                }
                for idx, a in enumerate(legal)
            ],
            key=lambda x: x["prob"],
            reverse=True,
        )[:8]

        return {
            "model": self.info.file,
            "win_prob": round(win_prob, 4),
            "expected_wins": round(expected_wins, 2),
            "pvp_win_prob": round(pvp_win_prob, 4),
            "top_actions": ranked,
        }


class ModelRegistry:
    """Manages hot-swappable checkpoints under models/ with heuristic fallback."""

    def __init__(self, models_dir: Path, catalog: dict[str, Any]) -> None:
        self.models_dir = models_dir
        self.catalog = catalog
        self.heuristic = HeuristicModel(catalog)
        self.available: dict[str, ModelInfo] = {self.heuristic.info.file: self.heuristic.info}
        self.active_key: str = self.heuristic.info.file
        self.pinned: str = "auto"
        self.refresh()

    def refresh(self) -> list[dict[str, Any]]:
        self.available = {self.heuristic.info.file: self.heuristic.info}
        if self.models_dir.exists():
            for pt in sorted(self.models_dir.glob("*.pt")):
                hero = self._guess_hero_from_name(pt.stem)
                self.available[pt.name] = ModelInfo(
                    file=pt.name,
                    hero=hero,
                    arch="bazaarnet",
                    vocab_hash="",
                    stage="checkpoint",
                    backend="torch",
                )
        return [m.to_dict() for m in self.available.values()]

    @staticmethod
    def _guess_hero_from_name(stem: str) -> str:
        low = stem.lower()
        for h in ("Dooley", "Vanessa", "Pygmalien", "Mak", "Jules", "Stelle", "Karnok"):
            if h.lower() in low:
                return h
        return "ALL"

    def select(self, model_spec: str = "auto", hero: str = "") -> str:
        self.refresh()
        self.pinned = model_spec or "auto"
        if self.pinned != "auto" and self.pinned in self.available:
            self.active_key = self.pinned
            return self.active_key

        # Auto-match hero-specific checkpoint if present
        if hero:
            for key, info in self.available.items():
                if info.backend == "torch" and info.hero.lower() == hero.lower():
                    self.active_key = key
                    return self.active_key
        # Fallback to any torch checkpoint, else builtin heuristic
        for key, info in self.available.items():
            if info.backend == "torch":
                self.active_key = key
                return self.active_key
        self.active_key = self.heuristic.info.file
        return self.active_key

    def infer(self, frame: dict[str, Any]) -> dict[str, Any]:
        if self.pinned == "auto":
            hero = str(frame.get("hero") or "")
            if hero:
                self.select("auto", hero)
        # Stage 0/1: until torch checkpoints are loaded, serve heuristic baseline cleanly
        res = self.heuristic.infer(frame)
        res["model"] = self.active_key
        return res
