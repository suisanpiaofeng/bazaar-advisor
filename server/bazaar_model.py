"""Entity-Transformer BazaarNet model & unified feature encoder (shared with BazaarAdvisor)."""
from __future__ import annotations

import math
from typing import Any

import numpy as np
import torch
import torch.nn as nn

MAX_ENTITIES = 40
NUM_FEAT_DIM = 12
GLOBAL_NUM_DIM = 7

SECTION_PAD = 0
SECTION_BOARD = 1
SECTION_STASH = 2
SECTION_SKILL = 3
SECTION_OFFERING = 4
NUM_SECTIONS = 5

CMD_LIST = [
    "SelectEncounter",
    "SelectItem",
    "SelectSkill",
    "SellCard",
    "MoveItem",
    "Reroll",
    "CommitToPedestal",
    "ExitCurrentState",
]
CMD_TO_ID = {c: i for i, c in enumerate(CMD_LIST)}


def symlog(x: float) -> float:
    return math.copysign(math.log1p(abs(x)), x)


class UnifiedEncoder:
    """Encodes live ObsFrames, PvP snapshots, and builds.json layouts into BazaarNet tensors."""

    def __init__(self, vocab: dict[str, Any], catalog: dict[str, Any]) -> None:
        self.vocab = vocab
        self.catalog = catalog
        self.cards_vocab: dict[str, int] = vocab.get("cards") or {}
        self.heroes_vocab: dict[str, int] = vocab.get("heroes") or {}
        self.tiers_vocab: dict[str, int] = vocab.get("tiers") or {}
        self.sizes_vocab: dict[str, int] = vocab.get("sizes") or {}
        self.enchants_vocab: dict[str, int] = vocab.get("enchantments") or {}
        self.cards_cat: dict[str, Any] = catalog.get("cards") or {}

        self.num_cards = (max(self.cards_vocab.values()) + 1) if self.cards_vocab else 1
        self.num_heroes = (max(self.heroes_vocab.values()) + 1) if self.heroes_vocab else 1
        self.num_tiers = (max(self.tiers_vocab.values()) + 1) if self.tiers_vocab else 1
        self.num_sizes = (max(self.sizes_vocab.values()) + 1) if self.sizes_vocab else 1
        self.num_enchants = (max(self.enchants_vocab.values()) + 1) if self.enchants_vocab else 1

    def _fallback_attrs(self, tid: str, tier: str) -> dict[str, Any]:
        meta = self.cards_cat.get(tid)
        if not isinstance(meta, dict):
            return {}
        tiers = meta.get("tiers") or {}
        merged: dict[str, Any] = {}
        order = ("Bronze", "Silver", "Gold", "Diamond", "Legendary")
        for t in order:
            if t in tiers and isinstance(tiers[t], dict):
                merged.update(tiers[t])
            if t == tier:
                break
        if not merged and tiers:
            first = next(iter(tiers.values()))
            if isinstance(first, dict):
                merged.update(first)
        return merged

    def encode_sections(
        self,
        *,
        hero: str,
        day: int,
        hour: int,
        gold: int,
        victories: int,
        losses: int,
        board: list[dict[str, Any]],
        stash: list[dict[str, Any]] | None = None,
        skills: list[dict[str, Any]] | None = None,
        offerings: list[dict[str, Any]] | None = None,
    ) -> dict[str, np.ndarray]:
        stash = stash or []
        skills = skills or []
        offerings = offerings or []

        card_ids = np.zeros(MAX_ENTITIES, dtype=np.int64)
        tier_ids = np.zeros(MAX_ENTITIES, dtype=np.int64)
        size_ids = np.zeros(MAX_ENTITIES, dtype=np.int64)
        enchant_ids = np.zeros(MAX_ENTITIES, dtype=np.int64)
        section_ids = np.zeros(MAX_ENTITIES, dtype=np.int64)
        nums = np.zeros((MAX_ENTITIES, NUM_FEAT_DIM), dtype=np.float32)
        mask = np.zeros(MAX_ENTITIES, dtype=np.bool_)

        idx = 0
        for sec_id, items in (
            (SECTION_BOARD, board),
            (SECTION_SKILL, skills),
            (SECTION_OFFERING, offerings),
            (SECTION_STASH, stash),
        ):
            for it in items:
                if idx >= MAX_ENTITIES:
                    break
                tid = it.get("template_id") or ""
                tier = it.get("tier") or ""
                size = it.get("size") or ""
                if not size and tid in self.cards_cat:
                    size = self.cards_cat[tid].get("size") or ""

                card_ids[idx] = self.cards_vocab.get(tid, 0)
                tier_ids[idx] = self.tiers_vocab.get(tier, 0)
                size_ids[idx] = self.sizes_vocab.get(size, 0)
                enchant_ids[idx] = self.enchants_vocab.get(it.get("enchant") or "", 0)
                section_ids[idx] = sec_id

                attrs = it.get("attrs") or it.get("attributes") or self._fallback_attrs(tid, tier)
                sock_raw = it.get("socket")
                if sock_raw is None:
                    sock_raw = it.get("slot")
                socket_num = -1
                if isinstance(sock_raw, int):
                    socket_num = sock_raw
                elif isinstance(sock_raw, str):
                    if sock_raw.startswith("Socket_") and sock_raw[7:].isdigit():
                        socket_num = int(sock_raw[7:])
                    elif sock_raw.isdigit():
                        socket_num = int(sock_raw)

                nums[idx, 0] = socket_num / 10.0 if socket_num >= 0 else -1.0
                nums[idx, 1] = symlog(float(attrs.get("CooldownMax", attrs.get("Cooldown", 0))))
                nums[idx, 2] = symlog(float(attrs.get("DamageAmount", 0)))
                nums[idx, 3] = symlog(float(attrs.get("ShieldApplyAmount", 0)))
                nums[idx, 4] = symlog(float(attrs.get("HealAmount", 0)))
                nums[idx, 5] = symlog(float(attrs.get("BurnApplyAmount", 0)))
                nums[idx, 6] = symlog(float(attrs.get("PoisonApplyAmount", 0)))
                nums[idx, 7] = symlog(float(attrs.get("CritChance", 0)))
                nums[idx, 8] = symlog(float(attrs.get("AmmoMax", attrs.get("Ammo", 0))))
                nums[idx, 9] = symlog(float(attrs.get("HasteAmount", 0)))
                nums[idx, 10] = symlog(float(attrs.get("SlowAmount", 0)))
                nums[idx, 11] = symlog(float(attrs.get("FreezeAmount", 0)))
                mask[idx] = True
                idx += 1

        hero_id = np.int64(self.heroes_vocab.get(hero, 0))
        global_nums = np.array(
            [
                symlog(float(max(day, 1))),
                float(hour) / 6.0,
                symlog(float(max(gold, 0))),
                float(victories) / 10.0,
                float(losses) / 6.0,
                float(len(board)) / 10.0,
                float(len(skills)) / 10.0,
            ],
            dtype=np.float32,
        )
        return {
            "card_ids": card_ids,
            "tier_ids": tier_ids,
            "size_ids": size_ids,
            "enchant_ids": enchant_ids,
            "section_ids": section_ids,
            "nums": nums,
            "mask": mask,
            "hero_id": hero_id,
            "global_nums": global_nums,
        }

    def encode_frame(self, frame: dict[str, Any]) -> dict[str, np.ndarray]:
        return self.encode_sections(
            hero=str(frame.get("hero") or "Unknown"),
            day=int(frame.get("day") or 1),
            hour=int(frame.get("hour") or 1),
            gold=int(frame.get("gold") or 0),
            victories=int(frame.get("victories") or 0),
            losses=int(frame.get("losses") or 0),
            board=frame.get("board") or [],
            stash=frame.get("stash") or [],
            skills=frame.get("skills") or [],
            offerings=frame.get("offerings") or [],
        )


class BazaarNet(nn.Module):
    """Lightweight Entity-Transformer (~2.5M params) for value + synergy + policy scoring."""

    def __init__(
        self,
        *,
        num_cards: int,
        num_heroes: int,
        num_tiers: int,
        num_sizes: int,
        num_enchants: int,
        num_sections: int = NUM_SECTIONS,
        num_cmds: int = len(CMD_LIST),
        d_model: int = 192,
        n_heads: int = 4,
        n_layers: int = 4,
        dim_feedforward: int = 512,
        dropout: float = 0.1,
    ) -> None:
        super().__init__()
        self.config = {
            "num_cards": num_cards,
            "num_heroes": num_heroes,
            "num_tiers": num_tiers,
            "num_sizes": num_sizes,
            "num_enchants": num_enchants,
            "num_sections": num_sections,
            "num_cmds": num_cmds,
            "d_model": d_model,
            "n_heads": n_heads,
            "n_layers": n_layers,
            "dim_feedforward": dim_feedforward,
            "dropout": dropout,
        }
        self.d_model = d_model

        self.card_emb = nn.Embedding(num_cards, d_model, padding_idx=0)
        self.tier_emb = nn.Embedding(num_tiers, d_model)
        self.size_emb = nn.Embedding(num_sizes, d_model)
        self.enchant_emb = nn.Embedding(num_enchants, d_model)
        self.section_emb = nn.Embedding(num_sections, d_model, padding_idx=0)
        self.num_proj = nn.Sequential(
            nn.Linear(NUM_FEAT_DIM, d_model),
            nn.SiLU(),
            nn.Linear(d_model, d_model),
        )

        self.hero_emb = nn.Embedding(num_heroes, d_model)
        self.global_proj = nn.Sequential(
            nn.Linear(GLOBAL_NUM_DIM, d_model),
            nn.SiLU(),
            nn.Linear(d_model, d_model),
        )
        self.cls_token = nn.Parameter(torch.zeros(1, 1, d_model))
        nn.init.normal_(self.cls_token, std=0.02)

        self.ent_norm = nn.LayerNorm(d_model)
        enc_layer = nn.TransformerEncoderLayer(
            d_model=d_model,
            nhead=n_heads,
            dim_feedforward=dim_feedforward,
            dropout=dropout,
            activation="gelu",
            batch_first=True,
            norm_first=True,
        )
        self.trunk = nn.TransformerEncoder(enc_layer, num_layers=n_layers, enable_nested_tensor=False)
        self.out_norm = nn.LayerNorm(d_model)

        self.pvp_head = nn.Sequential(
            nn.Linear(d_model, d_model // 2),
            nn.SiLU(),
            nn.Linear(d_model // 2, 1),
        )
        self.win10_head = nn.Sequential(
            nn.Linear(d_model, d_model // 2),
            nn.SiLU(),
            nn.Linear(d_model // 2, 1),
        )
        self.exp_wins_head = nn.Sequential(
            nn.Linear(d_model, d_model // 2),
            nn.SiLU(),
            nn.Linear(d_model // 2, 1),
        )
        self.affinity_proj = nn.Sequential(
            nn.Linear(d_model, d_model),
            nn.SiLU(),
            nn.Linear(d_model, d_model),
        )
        self.cmd_head = nn.Linear(d_model, num_cmds)

    def forward(
        self,
        card_ids: torch.Tensor,
        tier_ids: torch.Tensor,
        size_ids: torch.Tensor,
        enchant_ids: torch.Tensor,
        section_ids: torch.Tensor,
        nums: torch.Tensor,
        mask: torch.Tensor,
        hero_id: torch.Tensor,
        global_nums: torch.Tensor,
    ) -> dict[str, torch.Tensor]:
        bsz = card_ids.shape[0]
        ent = (
            self.card_emb(card_ids)
            + self.tier_emb(tier_ids)
            + self.size_emb(size_ids)
            + self.enchant_emb(enchant_ids)
            + self.section_emb(section_ids)
            + self.num_proj(nums)
        )
        ent = self.ent_norm(ent)

        cls_tok = self.cls_token.expand(bsz, -1, -1) + (
            self.hero_emb(hero_id) + self.global_proj(global_nums)
        ).unsqueeze(1)
        seq = torch.cat([cls_tok, ent], dim=1)

        cls_valid = torch.ones((bsz, 1), dtype=torch.bool, device=mask.device)
        full_mask = torch.cat([cls_valid, mask], dim=1)
        pad_mask = ~full_mask

        h = self.trunk(seq, src_key_padding_mask=pad_mask)
        cls_out = self.out_norm(h[:, 0, :])

        pvp_logit = self.pvp_head(cls_out).squeeze(-1)
        win10_logit = self.win10_head(cls_out).squeeze(-1)
        exp_wins = 10.0 * torch.sigmoid(self.exp_wins_head(cls_out).squeeze(-1))
        cmd_logits = self.cmd_head(cls_out)

        aff_q = self.affinity_proj(cls_out)
        affinity_logits = (aff_q @ self.card_emb.weight.t()) / math.sqrt(self.d_model)

        return {
            "pvp_logit": pvp_logit,
            "win10_logit": win10_logit,
            "exp_wins": exp_wins,
            "cmd_logits": cmd_logits,
            "affinity_logits": affinity_logits,
        }
