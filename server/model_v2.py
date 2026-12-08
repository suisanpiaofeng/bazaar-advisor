"""BazaarNet-12M (v2): Relational Entity-Transformer with Pair Bias, Mechanism Embeddings,
Action Pointer Head, Placement Head, Combat Win Head, and 11-bin HL-Gauss Final Wins Head.

Zero hardcoded gameplay heuristics: all card semantics come from catalog.json (tags, actions,
triggers, auras, attributes) and spatial layout comes from explicit slot geometry + Pair Bias.
"""
from __future__ import annotations

import math
from typing import Any

import numpy as np
import torch
import torch.nn as nn
import torch.nn.functional as F

from bazaar_model import CMD_LIST, CMD_TO_ID, symlog

MAX_ENTITIES = 64
NUM_FEAT_DIM = 16
GLOBAL_NUM_DIM = 20
MAX_LEGAL_ACTIONS = 64
ACTION_FEAT_DIM = 20
PAIR_FEAT_DIM = 9
NUM_WIN_BINS = 11  # 0..10 final victories
NUM_BOARD_SLOTS = 10

SECTION_PAD = 0
SECTION_BOARD = 1
SECTION_STASH = 2
SECTION_SKILL = 3
SECTION_OFFERING = 4
SECTION_ENEMY_BOARD_0 = 5
SECTION_ENEMY_BOARD_1 = 6
SECTION_ENEMY_BOARD_2 = 7
SECTION_ENEMY_SKILL = 8
NUM_SECTIONS = 9

PHASE_LIST = [
    "Unknown",
    "StartRun",
    "EncounterSelect",
    "ShopOrEvent",
    "Pedestal",
    "LevelUp",
    "PvESelect",
    "PvPPrep",
    "Fates",
    "Done",
]
PHASE_TO_ID = {p: i for i, p in enumerate(PHASE_LIST)}
NUM_PHASES = len(PHASE_LIST)

SIZE_TO_WIDTH = {
    "Small": 1,
    "Medium": 2,
    "Large": 3,
}


def parse_socket_num(sock_raw: Any) -> int:
    if isinstance(sock_raw, (int, np.integer)):
        return int(sock_raw)
    if isinstance(sock_raw, str):
        if sock_raw.startswith("Socket_") and sock_raw[7:].isdigit():
            return int(sock_raw[7:])
        if sock_raw.isdigit():
            return int(sock_raw)
    return -1


def hl_gauss_targets(values: torch.Tensor, num_bins: int = NUM_WIN_BINS, sigma: float = 0.75) -> torch.Tensor:
    """Convert scalar values in [0, num_bins-1] into smooth HL-Gauss categorical targets."""
    bins = torch.arange(num_bins, device=values.device, dtype=torch.float32).unsqueeze(0)  # (1, K)
    v = values.float().clamp(0.0, float(num_bins - 1)).unsqueeze(1)  # (B, 1)
    logits = -0.5 * ((bins - v) / sigma) ** 2
    return F.softmax(logits, dim=-1)


class BazaarStateEncoder:
    """Rich encoder for live RunEngine observations, BPP PvP snapshots, builds.json, and placement data."""

    def __init__(self, vocab: dict[str, Any], catalog: dict[str, Any]) -> None:
        self.vocab = vocab
        self.catalog = catalog
        self.cards_vocab: dict[str, int] = vocab.get("cards") or {}
        self.heroes_vocab: dict[str, int] = vocab.get("heroes") or {}
        self.tiers_vocab: dict[str, int] = vocab.get("tiers") or {}
        self.sizes_vocab: dict[str, int] = vocab.get("sizes") or {}
        self.enchants_vocab: dict[str, int] = vocab.get("enchantments") or {}
        self.tags_vocab: dict[str, int] = vocab.get("tags") or {}
        self.actions_vocab: dict[str, int] = vocab.get("actions") or {}
        self.triggers_vocab: dict[str, int] = vocab.get("triggers") or {}
        self.auras_vocab: dict[str, int] = vocab.get("auras") or {}
        self.cards_cat: dict[str, Any] = catalog.get("cards") or {}

        self.num_cards = (max(self.cards_vocab.values()) + 1) if self.cards_vocab else 1
        self.num_heroes = (max(self.heroes_vocab.values()) + 1) if self.heroes_vocab else 1
        self.num_tiers = (max(self.tiers_vocab.values()) + 1) if self.tiers_vocab else 1
        self.num_sizes = (max(self.sizes_vocab.values()) + 1) if self.sizes_vocab else 1
        self.num_enchants = (max(self.enchants_vocab.values()) + 1) if self.enchants_vocab else 1
        self.num_tags = (max(self.tags_vocab.values()) + 1) if self.tags_vocab else 1
        self.num_actions = (max(self.actions_vocab.values()) + 1) if self.actions_vocab else 1
        self.num_triggers = (max(self.triggers_vocab.values()) + 1) if self.triggers_vocab else 1
        self.num_auras = (max(self.auras_vocab.values()) + 1) if self.auras_vocab else 1

        self.mech_dim = self.num_tags + self.num_actions + self.num_triggers + self.num_auras
        self.card_mech_table, self.card_tag_table = self._build_mechanism_tables()
        self._fallback_cache: dict[tuple[str, str], dict[str, Any]] = {}

    def _build_mechanism_tables(self) -> tuple[np.ndarray, np.ndarray]:
        mech = np.zeros((self.num_cards, self.mech_dim), dtype=np.float32)
        tags_only = np.zeros((self.num_cards, self.num_tags), dtype=np.float32)
        off_act = self.num_tags
        off_trig = off_act + self.num_actions
        off_aura = off_trig + self.num_triggers

        for tid, cid in self.cards_vocab.items():
            if cid <= 0 or cid >= self.num_cards:
                continue
            meta = self.cards_cat.get(tid)
            if not isinstance(meta, dict):
                continue
            for t in (meta.get("tags") or []) + (meta.get("hidden_tags") or []):
                ti = self.tags_vocab.get(t, -1)
                if 0 <= ti < self.num_tags:
                    mech[cid, ti] = 1.0
                    tags_only[cid, ti] = 1.0
            for a in meta.get("actions") or []:
                ai = self.actions_vocab.get(a, -1)
                if 0 <= ai < self.num_actions:
                    mech[cid, off_act + ai] = 1.0
            for tr in meta.get("triggers") or []:
                tri = self.triggers_vocab.get(tr, -1)
                if 0 <= tri < self.num_triggers:
                    mech[cid, off_trig + tri] = 1.0
            for au in meta.get("auras") or []:
                aui = self.auras_vocab.get(au, -1)
                if 0 <= aui < self.num_auras:
                    mech[cid, off_aura + aui] = 1.0

        return mech, tags_only

    def _fallback_attrs(self, tid: str, tier: str) -> dict[str, Any]:
        key = (tid, tier)
        cached = self._fallback_cache.get(key)
        if cached is not None:
            return cached
        meta = self.cards_cat.get(tid)
        if not isinstance(meta, dict):
            self._fallback_cache[key] = {}
            return {}
        tiers = meta.get("tiers") or {}
        merged: dict[str, Any] = {}
        for t in ("Bronze", "Silver", "Gold", "Diamond", "Legendary"):
            if t in tiers and isinstance(tiers[t], dict):
                merged.update(tiers[t])
            if t == tier:
                break
        if not merged and tiers:
            first = next(iter(tiers.values()))
            if isinstance(first, dict):
                merged.update(first)
        self._fallback_cache[key] = merged
        return merged

    def _item_width(self, size: str, tid: str) -> int:
        if size in SIZE_TO_WIDTH:
            return SIZE_TO_WIDTH[size]
        meta = self.cards_cat.get(tid)
        if isinstance(meta, dict):
            s = meta.get("size") or ""
            if s in SIZE_TO_WIDTH:
                return SIZE_TO_WIDTH[s]
        return 1

    def encode_obs(self, obs: dict[str, Any]) -> dict[str, np.ndarray]:
        """Encode a full live RunEngine observation (with strict PvP info symmetry + PvE monsters)."""
        pvp_pub = obs.get("pvp_opponent_public")
        pve_mons = obs.get("pve_monsters")

        def _int_or(key: str, default: int) -> int:
            val = obs.get(key)
            return int(val) if val is not None else default

        max_hp_raw = obs.get("max_hp")
        if max_hp_raw is None:
            max_hp_raw = obs.get("health_max")
        max_hp_val = int(max_hp_raw) if max_hp_raw is not None else 250

        return self.encode_sections(
            hero=str(obs.get("hero") or "Dooley"),
            phase=str(obs.get("phase") or "Unknown"),
            day=_int_or("day", 1),
            hour=_int_or("hour", 1),
            gold=_int_or("gold", 0),
            income=_int_or("income", 0),
            level=_int_or("level", 1),
            xp=_int_or("xp", 0),
            max_hp=max_hp_val,
            prestige=_int_or("prestige", 20),
            victories=_int_or("victories", 0),
            losses=_int_or("losses", 0),
            fates_used=bool(obs.get("fates_used") or False),
            unlocked_sockets=_int_or("unlocked_sockets", 10),
            can_reroll=bool(obs.get("can_reroll") or False),
            reroll_cost=_int_or("reroll_cost", 0),
            board=obs.get("board") or [],
            stash=obs.get("stash") or [],
            skills=obs.get("skills") or [],
            offerings=obs.get("offerings") or [],
            pvp_opponent_public=pvp_pub,
            pve_monsters=pve_mons,
            legal_actions=obs.get("legal_actions") or [],
        )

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
        phase: str = "Unknown",
        income: int = 0,
        level: int = 1,
        xp: int = 0,
        max_hp: int = 250,
        prestige: int = 20,
        fates_used: bool = False,
        unlocked_sockets: int = 10,
        can_reroll: bool = False,
        reroll_cost: int = 0,
        pvp_opponent_public: dict[str, Any] | None = None,
        pve_monsters: list[dict[str, Any]] | None = None,
        legal_actions: list[dict[str, Any]] | None = None,
    ) -> dict[str, np.ndarray]:
        stash = stash or []
        skills = skills or []
        offerings = offerings or []
        legal_actions = legal_actions or []

        card_ids = np.zeros(MAX_ENTITIES, dtype=np.int64)
        tier_ids = np.zeros(MAX_ENTITIES, dtype=np.int64)
        size_ids = np.zeros(MAX_ENTITIES, dtype=np.int64)
        enchant_ids = np.zeros(MAX_ENTITIES, dtype=np.int64)
        section_ids = np.zeros(MAX_ENTITIES, dtype=np.int64)
        slot_left = np.full(MAX_ENTITIES, -1, dtype=np.int64)
        slot_width = np.ones(MAX_ENTITIES, dtype=np.int64)
        nums = np.zeros((MAX_ENTITIES, NUM_FEAT_DIM), dtype=np.float32)
        mask = np.zeros(MAX_ENTITIES, dtype=np.bool_)

        # Track entity token positions (1-indexed in Transformer seq because 0 = CLS)
        inst_to_seq_idx: dict[str, int] = {}
        offering_to_seq_idx: dict[int, int] = {}

        idx = 0

        def _add_entity(
            sec_id: int,
            it: dict[str, Any],
            extra_f14: float = 0.0,
            extra_f15: float = 0.0,
            offering_idx: int | None = None,
        ) -> None:
            nonlocal idx
            if idx >= MAX_ENTITIES:
                return
            tid = it.get("template_id") or ""
            tier = it.get("tier") or ""
            size = it.get("size") or ""
            if not size and tid in self.cards_cat:
                size = self.cards_cat[tid].get("size") or ""
            w = self._item_width(size, tid)

            card_ids[idx] = self.cards_vocab.get(tid, 0)
            tier_ids[idx] = self.tiers_vocab.get(tier, 0)
            size_ids[idx] = self.sizes_vocab.get(size, 0)
            enchant_ids[idx] = self.enchants_vocab.get(it.get("enchant") or "", 0)
            section_ids[idx] = sec_id

            attrs = it.get("attributes") or it.get("attrs") or self._fallback_attrs(tid, tier)
            sock_raw = it.get("socket")
            if sock_raw is None:
                sock_raw = it.get("slot")
            snum = parse_socket_num(sock_raw)
            slot_left[idx] = snum
            slot_width[idx] = w

            nums[idx, 0] = snum / 10.0 if snum >= 0 else -1.0
            nums[idx, 1] = w / 3.0
            v = attrs.get("CooldownMax")
            if v is None:
                v = attrs.get("Cooldown", 0)
            if v:
                nums[idx, 2] = symlog(float(v))
            v = attrs.get("DamageAmount", 0)
            if v:
                nums[idx, 3] = symlog(float(v))
            v = attrs.get("ShieldApplyAmount", 0)
            if v:
                nums[idx, 4] = symlog(float(v))
            v = attrs.get("HealAmount", 0)
            if v:
                nums[idx, 5] = symlog(float(v))
            v = attrs.get("BurnApplyAmount", 0)
            if v:
                nums[idx, 6] = symlog(float(v))
            v = attrs.get("PoisonApplyAmount", 0)
            if v:
                nums[idx, 7] = symlog(float(v))
            v = attrs.get("CritChance", 0)
            if v:
                nums[idx, 8] = symlog(float(v))
            v = attrs.get("AmmoMax")
            if v is None:
                v = attrs.get("Ammo", 0)
            if v:
                nums[idx, 9] = symlog(float(v))
            v = attrs.get("HasteAmount", 0)
            if v:
                nums[idx, 10] = symlog(float(v))
            v = attrs.get("SlowAmount", 0)
            if v:
                nums[idx, 11] = symlog(float(v))
            v = attrs.get("FreezeAmount", 0)
            if v:
                nums[idx, 12] = symlog(float(v))
            v = attrs.get("Multicast", 0)
            if v:
                nums[idx, 13] = symlog(float(v))
            nums[idx, 14] = extra_f14
            nums[idx, 15] = extra_f15
            mask[idx] = True

            seq_pos = idx + 1  # +1 because CLS is token 0
            inst_id = it.get("instance_id")
            if inst_id:
                inst_to_seq_idx[str(inst_id)] = seq_pos
            if offering_idx is not None:
                offering_to_seq_idx[offering_idx] = seq_pos
            idx += 1

        for it in board:
            _add_entity(SECTION_BOARD, it)
        for it in stash:
            _add_entity(SECTION_STASH, it)
        for it in skills:
            _add_entity(SECTION_SKILL, it)
        for o_i, it in enumerate(offerings):
            o_idx = int(it.get("index", o_i))
            price_norm = float(it.get("price", 0)) / 20.0
            is_free = 1.0 if it.get("is_free") else 0.0
            _add_entity(SECTION_OFFERING, it, extra_f14=price_norm, extra_f15=is_free, offering_idx=o_idx)

        # Visible PvE monster boards & skills (never populated in PvPPrep — strict info symmetry)
        if pve_monsters:
            mon_secs = (SECTION_ENEMY_BOARD_0, SECTION_ENEMY_BOARD_1, SECTION_ENEMY_BOARD_2)
            for m_i, mon in enumerate(pve_monsters[:3]):
                sec_id = mon_secs[m_i]
                m_hp_norm = symlog(float(mon.get("max_hp", 300))) / 10.0
                m_lv_norm = float(mon.get("level", day)) / 20.0
                for it in (mon.get("hand") or [])[:6]:
                    _add_entity(sec_id, it, extra_f14=m_lv_norm, extra_f15=m_hp_norm)
                for sk in (mon.get("skills") or [])[:2]:
                    _add_entity(SECTION_ENEMY_SKILL, sk, extra_f14=m_lv_norm, extra_f15=m_hp_norm)

        hero_id = np.int64(self.heroes_vocab.get(hero, 0))
        phase_id = np.int64(PHASE_TO_ID.get(phase, 0))
        is_pvp_prep = 1.0 if pvp_opponent_public is not None else 0.0
        pvp_opp_hero_id = np.int64(
            self.heroes_vocab.get(str(pvp_opponent_public.get("hero") or ""), 0)
            if pvp_opponent_public is not None
            else 0
        )
        pvp_opp_level = float(pvp_opponent_public.get("level", 0)) / 20.0 if pvp_opponent_public else 0.0
        pvp_opp_victories = float(pvp_opponent_public.get("victories", 0)) / 10.0 if pvp_opponent_public else 0.0

        global_nums = np.array(
            [
                symlog(float(max(day, 1))),
                float(hour) / 6.0,
                symlog(float(max(gold, 0))),
                symlog(float(max(income, 0))),
                float(level) / 20.0,
                float(xp) / 10.0,
                symlog(float(max(max_hp, 1))) / 10.0,
                float(prestige) / 20.0,
                float(victories) / 10.0,
                float(losses) / 10.0,
                1.0 if fates_used else 0.0,
                float(unlocked_sockets) / 10.0,
                1.0 if can_reroll else 0.0,
                float(reroll_cost) / 10.0,
                float(len(board)) / 10.0,
                float(len(stash)) / 10.0,
                float(len(skills)) / 10.0,
                is_pvp_prep,
                pvp_opp_level,
                pvp_opp_victories,
            ],
            dtype=np.float32,
        )

        # Legal action features + entity pointer indices
        act_feats = np.zeros((MAX_LEGAL_ACTIONS, ACTION_FEAT_DIM), dtype=np.float32)
        act_ent_idx = np.zeros(MAX_LEGAL_ACTIONS, dtype=np.int64)
        act_mask = np.zeros(MAX_LEGAL_ACTIONS, dtype=np.bool_)

        board_by_id = {str(c.get("instance_id", "")): (1.0, c) for c in board if c.get("instance_id")}
        stash_by_id = {str(c.get("instance_id", "")): (0.0, c) for c in stash if c.get("instance_id")}
        off_by_idx = {int(o.get("index", i)): o for i, o in enumerate(offerings)}

        for i, a in enumerate(legal_actions[:MAX_LEGAL_ACTIONS]):
            cmd = a.get("command", "")
            cmd_id = CMD_TO_ID.get(cmd, 0)
            if cmd_id < 8:
                act_feats[i, cmd_id] = 1.0
            a_idx = int(a.get("index", -1))
            act_feats[i, 8] = (a_idx / 10.0) if a_idx >= 0 else -0.1

            cid = a.get("card_id")
            if a_idx >= 0 and a_idx in off_by_idx:
                off = off_by_idx[a_idx]
                act_feats[i, 9] = float(off.get("price", 0)) / 20.0
                act_feats[i, 10] = 1.0 if off.get("is_free") else 0.0
                act_feats[i, 11] = float(self.tiers_vocab.get(off.get("tier") or "", 0)) / 5.0
                act_feats[i, 12] = float(self.sizes_vocab.get(off.get("size") or "", 0)) / 3.0
                act_feats[i, 13] = 1.0 if off.get("enchant") else 0.0
                act_ent_idx[i] = offering_to_seq_idx.get(a_idx, 0)
            elif cid:
                cid_s = str(cid)
                rec = board_by_id.get(cid_s) or stash_by_id.get(cid_s)
                if rec is not None:
                    in_board, c = rec
                    act_feats[i, 9] = in_board
                    act_feats[i, 11] = float(self.tiers_vocab.get(c.get("tier") or "", 0)) / 5.0
                    act_feats[i, 12] = float(self.sizes_vocab.get(c.get("size") or "", 0)) / 3.0
                    act_feats[i, 13] = 1.0 if c.get("enchant") else 0.0
                    act_feats[i, 14] = float(a.get("target_socket", -1)) / 10.0
                    act_feats[i, 15] = 1.0 if (a.get("target_section") == "Hand") else 0.0
                act_ent_idx[i] = inst_to_seq_idx.get(cid_s, 0)

            act_feats[i, 16] = min(float(gold), 50.0) / 50.0
            act_feats[i, 17] = float(reroll_cost) / 10.0 if cmd == "Reroll" else 0.0
            act_feats[i, 18] = float(day) / 15.0
            act_feats[i, 19] = float(victories) / 10.0
            act_mask[i] = True

        if not act_mask.any():
            act_mask[0] = True

        return {
            "card_ids": card_ids,
            "tier_ids": tier_ids,
            "size_ids": size_ids,
            "enchant_ids": enchant_ids,
            "section_ids": section_ids,
            "slot_left": slot_left,
            "slot_width": slot_width,
            "nums": nums,
            "mask": mask,
            "hero_id": hero_id,
            "phase_id": phase_id,
            "pvp_opp_hero_id": pvp_opp_hero_id,
            "global_nums": global_nums,
            "act_feats": act_feats,
            "act_ent_idx": act_ent_idx,
            "act_mask": act_mask,
        }

    def encode_obs_batch(self, obs_list: list[dict[str, Any]]) -> dict[str, np.ndarray]:
        encoded = [self.encode_obs(o) for o in obs_list]
        return {k: np.stack([b[k] for b in encoded], axis=0) for k in encoded[0].keys()}


class RelationalTransformerBlock(nn.Module):
    """Pre-LN Transformer block with additive relational pair bias in multi-head self-attention."""

    def __init__(self, d_model: int, n_heads: int, dim_feedforward: int, dropout: float = 0.0) -> None:
        super().__init__()
        assert d_model % n_heads == 0
        self.d_model = d_model
        self.n_heads = n_heads
        self.head_dim = d_model // n_heads
        self.dropout = dropout

        self.norm1 = nn.LayerNorm(d_model)
        self.qkv = nn.Linear(d_model, 3 * d_model)
        self.out_proj = nn.Linear(d_model, d_model)

        self.norm2 = nn.LayerNorm(d_model)
        self.ffn = nn.Sequential(
            nn.Linear(d_model, dim_feedforward),
            nn.GELU(),
            nn.Dropout(dropout),
            nn.Linear(dim_feedforward, d_model),
            nn.Dropout(dropout),
        )

    def forward(self, x: torch.Tensor, attn_bias: torch.Tensor) -> torch.Tensor:
        # x: (B, S, D), attn_bias: (B, H, S, S) float additive mask (includes -inf for padded keys)
        B, S, D = x.shape
        h = self.norm1(x)
        qkv = self.qkv(h).view(B, S, 3, self.n_heads, self.head_dim)
        q, k, v = qkv[:, :, 0].transpose(1, 2), qkv[:, :, 1].transpose(1, 2), qkv[:, :, 2].transpose(1, 2)
        attn_out = F.scaled_dot_product_attention(
            q,
            k,
            v,
            attn_mask=attn_bias if attn_bias.dtype == q.dtype else attn_bias.to(q.dtype),
            dropout_p=self.dropout if self.training else 0.0,
        )
        attn_out = attn_out.transpose(1, 2).contiguous().view(B, S, D)
        x = x + self.out_proj(attn_out)
        x = x + self.ffn(self.norm2(x))
        return x


class BazaarNet12M(nn.Module):
    """Formal BazaarNet-12M (~14.4M params) for Stage 3 BC/ExIt warm-start and Stage 4 PPO+ExIt."""

    def __init__(
        self,
        *,
        num_cards: int,
        num_heroes: int,
        num_tiers: int,
        num_sizes: int,
        num_enchants: int,
        mech_dim: int,
        num_tags: int,
        card_mech_table: np.ndarray | torch.Tensor | None = None,
        card_tag_table: np.ndarray | torch.Tensor | None = None,
        d_model: int = 384,
        n_heads: int = 8,
        n_layers: int = 6,
        dim_feedforward: int = 1536,
        dropout: float = 0.05,
    ) -> None:
        super().__init__()
        self.config = {
            "arch": "BazaarNet12M-v2",
            "num_cards": num_cards,
            "num_heroes": num_heroes,
            "num_tiers": num_tiers,
            "num_sizes": num_sizes,
            "num_enchants": num_enchants,
            "mech_dim": mech_dim,
            "num_tags": num_tags,
            "d_model": d_model,
            "n_heads": n_heads,
            "n_layers": n_layers,
            "dim_feedforward": dim_feedforward,
            "dropout": dropout,
        }
        self.d_model = d_model
        self.n_heads = n_heads

        # Static catalog mechanism buffers (zero CPU->GPU transfer per step!)
        if card_mech_table is None:
            mech_t = torch.zeros((num_cards, mech_dim), dtype=torch.float32)
        else:
            mech_t = torch.as_tensor(card_mech_table, dtype=torch.float32)
        if card_tag_table is None:
            tag_t = torch.zeros((num_cards, num_tags), dtype=torch.float32)
        else:
            tag_t = torch.as_tensor(card_tag_table, dtype=torch.float32)
        self.register_buffer("card_mech_table", mech_t, persistent=True)
        self.register_buffer("card_tag_table", tag_t, persistent=True)

        # Entity embeddings + mechanism projection
        self.card_emb = nn.Embedding(num_cards, d_model, padding_idx=0)
        self.tier_emb = nn.Embedding(num_tiers, d_model)
        self.size_emb = nn.Embedding(num_sizes, d_model)
        self.enchant_emb = nn.Embedding(num_enchants, d_model)
        self.section_emb = nn.Embedding(NUM_SECTIONS, d_model, padding_idx=0)
        self.mech_proj = nn.Sequential(
            nn.Linear(mech_dim, d_model),
            nn.SiLU(),
            nn.Linear(d_model, d_model),
        )
        self.num_proj = nn.Sequential(
            nn.Linear(NUM_FEAT_DIM, d_model),
            nn.SiLU(),
            nn.Linear(d_model, d_model),
        )
        self.ent_norm = nn.LayerNorm(d_model)

        # Global CLS token embeddings
        self.hero_emb = nn.Embedding(num_heroes, d_model)
        self.phase_emb = nn.Embedding(NUM_PHASES, d_model)
        self.pvp_opp_hero_emb = nn.Embedding(num_heroes, d_model)
        self.global_proj = nn.Sequential(
            nn.Linear(GLOBAL_NUM_DIM, d_model),
            nn.SiLU(),
            nn.Linear(d_model, d_model),
        )
        self.cls_token = nn.Parameter(torch.zeros(1, 1, d_model))
        nn.init.normal_(self.cls_token, std=0.02)

        # Explicit Relational Pair Bias generator: (B, S, S, 9) -> (B, H, S, S)
        self.pair_bias_net = nn.Sequential(
            nn.Linear(PAIR_FEAT_DIM, 32),
            nn.SiLU(),
            nn.Linear(32, n_heads),
        )

        # Relational Transformer trunk
        self.blocks = nn.ModuleList(
            [RelationalTransformerBlock(d_model, n_heads, dim_feedforward, dropout=dropout) for _ in range(n_layers)]
        )
        self.out_norm = nn.LayerNorm(d_model)

        # 1. Macro Action Pointer Head (combines state_h + gathered entity hidden + action features)
        self.act_feat_proj = nn.Sequential(
            nn.Linear(ACTION_FEAT_DIM, d_model),
            nn.GELU(),
            nn.Linear(d_model, d_model),
        )
        self.act_score_mlp = nn.Sequential(
            nn.Linear(d_model * 3, d_model),
            nn.GELU(),
            nn.Linear(d_model, 1),
        )

        # 2. Micro Placement Head (internalizes board composition & slot ordering intuition)
        self.place_keep_head = nn.Sequential(
            nn.Linear(d_model * 2, d_model // 2),
            nn.GELU(),
            nn.Linear(d_model // 2, 1),
        )
        self.place_slot_head = nn.Sequential(
            nn.Linear(d_model * 2, d_model // 2),
            nn.GELU(),
            nn.Linear(d_model // 2, NUM_BOARD_SLOTS),
        )

        # 3. Value & Multi-Task Auxiliary Heads
        self.value_head = nn.Sequential(
            nn.Linear(d_model, d_model // 2),
            nn.GELU(),
            nn.Linear(d_model // 2, 1),
        )
        self.win_dist_head = nn.Sequential(
            nn.Linear(d_model, d_model // 2),
            nn.GELU(),
            nn.Linear(d_model // 2, NUM_WIN_BINS),
        )
        self.pvp_head = nn.Sequential(
            nn.Linear(d_model, d_model // 2),
            nn.GELU(),
            nn.Linear(d_model // 2, 1),
        )
        self.win10_head = nn.Sequential(
            nn.Linear(d_model, d_model // 2),
            nn.GELU(),
            nn.Linear(d_model // 2, 1),
        )
        self.affinity_proj = nn.Sequential(
            nn.Linear(d_model, d_model),
            nn.GELU(),
            nn.Linear(d_model, d_model),
        )
        self.register_buffer("win_bins", torch.arange(NUM_WIN_BINS, dtype=torch.float32), persistent=False)

    @classmethod
    def from_encoder(
        cls,
        encoder: BazaarStateEncoder,
        *,
        d_model: int = 384,
        n_heads: int = 8,
        n_layers: int = 6,
        dim_feedforward: int = 1536,
        dropout: float = 0.05,
    ) -> BazaarNet12M:
        return cls(
            num_cards=encoder.num_cards,
            num_heroes=encoder.num_heroes,
            num_tiers=encoder.num_tiers,
            num_sizes=encoder.num_sizes,
            num_enchants=encoder.num_enchants,
            mech_dim=encoder.mech_dim,
            num_tags=encoder.num_tags,
            card_mech_table=encoder.card_mech_table,
            card_tag_table=encoder.card_tag_table,
            d_model=d_model,
            n_heads=n_heads,
            n_layers=n_layers,
            dim_feedforward=dim_feedforward,
            dropout=dropout,
        )

    def _build_pair_bias(
        self,
        card_ids: torch.Tensor,
        section_ids: torch.Tensor,
        slot_left: torch.Tensor,
        slot_width: torch.Tensor,
        mask: torch.Tensor,
    ) -> torch.Tensor:
        """Compute (B, H, S, S) additive attention bias with exact adjacency, section & shared-tag geometry."""
        B, E = card_ids.shape
        S = E + 1
        device = card_ids.device

        # Pad CLS token at position 0
        sec = F.pad(section_ids, (1, 0), value=0)  # (B, S)
        left = F.pad(slot_left, (1, 0), value=-100)  # (B, S)
        width = F.pad(slot_width, (1, 0), value=1)  # (B, S)
        right = left + width  # exclusive right socket

        sec_i = sec.unsqueeze(2)  # (B, S, 1)
        sec_j = sec.unsqueeze(1)  # (B, 1, S)
        valid_slot_i = left.unsqueeze(2) >= 0
        valid_slot_j = left.unsqueeze(1) >= 0
        same_sec = (sec_i == sec_j) & (sec_i > 0)

        # Adjacency only applies within board, stash, or enemy_board sections
        spatial_sec = (
            (sec_i == SECTION_BOARD)
            | (sec_i == SECTION_STASH)
            | (sec_i == SECTION_ENEMY_BOARD_0)
            | (sec_i == SECTION_ENEMY_BOARD_1)
            | (sec_i == SECTION_ENEMY_BOARD_2)
        )
        same_spatial = same_sec & spatial_sec & valid_slot_i & valid_slot_j

        is_adj_left = (same_spatial & (right.unsqueeze(2) == left.unsqueeze(1))).float()
        is_adj_right = (same_spatial & (left.unsqueeze(2) == right.unsqueeze(1))).float()
        same_board = ((sec_i == SECTION_BOARD) & (sec_j == SECTION_BOARD)).float()
        same_stash = ((sec_i == SECTION_STASH) & (sec_j == SECTION_STASH)).float()
        board_to_stash = (
            ((sec_i == SECTION_BOARD) & (sec_j == SECTION_STASH))
            | ((sec_i == SECTION_STASH) & (sec_j == SECTION_BOARD))
        ).float()

        is_player_i = (sec_i == SECTION_BOARD) | (sec_i == SECTION_STASH) | (sec_i == SECTION_SKILL)
        is_player_j = (sec_j == SECTION_BOARD) | (sec_j == SECTION_STASH) | (sec_j == SECTION_SKILL)
        is_enemy_i = sec_i >= SECTION_ENEMY_BOARD_0
        is_enemy_j = sec_j >= SECTION_ENEMY_BOARD_0
        player_to_enemy = ((is_player_i & is_enemy_j) | (is_enemy_i & is_player_j)).float()
        offering_to_player = (
            ((sec_i == SECTION_OFFERING) & is_player_j) | (is_player_i & (sec_j == SECTION_OFFERING))
        ).float()

        # Shared tags via tiny GPU matmul: (B, E, T) @ (B, T, E) -> (B, E, E)
        ent_tags = self.card_tag_table[card_ids]  # (B, E, num_tags)
        shared_ee = torch.bmm(ent_tags, ent_tags.transpose(1, 2))  # (B, E, E)
        shared_tags = torch.zeros((B, S, S), device=device, dtype=torch.float32)
        shared_tags[:, 1:, 1:] = (shared_ee / 3.0).clamp(0.0, 1.5)

        center = left.float() + 0.5 * width.float()
        dist = (center.unsqueeze(2) - center.unsqueeze(1)).abs()
        slot_prox = torch.where(same_spatial, torch.exp(-dist / 3.0), torch.zeros_like(dist))

        pair_feats = torch.stack(
            [
                is_adj_left,
                is_adj_right,
                same_board,
                same_stash,
                board_to_stash,
                player_to_enemy,
                offering_to_player,
                shared_tags,
                slot_prox,
            ],
            dim=-1,
        )  # (B, S, S, 9)

        pair_bias = self.pair_bias_net(pair_feats).permute(0, 3, 1, 2).contiguous()  # (B, H, S, S)

        # Mask padded key positions with -1e4 (safe in bf16/fp32)
        cls_valid = torch.ones((B, 1), dtype=torch.bool, device=device)
        full_valid = torch.cat([cls_valid, mask], dim=1)  # (B, S)
        key_pad = ~full_valid[:, None, None, :]  # (B, 1, 1, S)
        pair_bias = pair_bias.masked_fill(key_pad, -1e4)
        return pair_bias

    def forward(
        self,
        batch: dict[str, torch.Tensor],
        *,
        compute_policy: bool = True,
        compute_placement: bool = True,
        compute_affinity: bool = False,
    ) -> dict[str, torch.Tensor]:
        card_ids = batch["card_ids"]
        tier_ids = batch["tier_ids"]
        size_ids = batch["size_ids"]
        enchant_ids = batch["enchant_ids"]
        section_ids = batch["section_ids"]
        slot_left = batch["slot_left"]
        slot_width = batch["slot_width"]
        nums = batch["nums"]
        mask = batch["mask"]
        hero_id = batch["hero_id"]
        phase_id = batch["phase_id"]
        pvp_opp_hero_id = batch["pvp_opp_hero_id"]
        global_nums = batch["global_nums"]

        B, E = card_ids.shape

        mech_vec = self.card_mech_table[card_ids]
        ent = (
            self.card_emb(card_ids)
            + self.tier_emb(tier_ids)
            + self.size_emb(size_ids)
            + self.enchant_emb(enchant_ids)
            + self.section_emb(section_ids)
            + self.mech_proj(mech_vec)
            + self.num_proj(nums)
        )
        ent = self.ent_norm(ent)

        cls_tok = self.cls_token.expand(B, -1, -1) + (
            self.hero_emb(hero_id)
            + self.phase_emb(phase_id)
            + self.pvp_opp_hero_emb(pvp_opp_hero_id)
            + self.global_proj(global_nums)
        ).unsqueeze(1)

        seq = torch.cat([cls_tok, ent], dim=1)  # (B, 1+E, D)
        attn_bias = self._build_pair_bias(card_ids, section_ids, slot_left, slot_width, mask).to(seq.dtype)

        for blk in self.blocks:
            seq = blk(seq, attn_bias)

        seq = self.out_norm(seq)
        cls_out = seq[:, 0, :]  # (B, D)
        ent_out = seq[:, 1:, :]  # (B, E, D)

        value = self.value_head(cls_out).squeeze(-1)
        win_dist_logits = self.win_dist_head(cls_out)
        win_probs = F.softmax(win_dist_logits.float(), dim=-1)
        exp_wins = (win_probs * self.win_bins.to(win_probs.device)).sum(dim=-1)
        pvp_logit = self.pvp_head(cls_out).squeeze(-1)
        win10_logit = self.win10_head(cls_out).squeeze(-1)

        out: dict[str, torch.Tensor] = {
            "value": value,
            "win_dist_logits": win_dist_logits,
            "exp_wins": exp_wins,
            "pvp_logit": pvp_logit,
            "win10_logit": win10_logit,
        }

        if compute_policy and "act_feats" in batch and "act_mask" in batch:
            act_feats = batch["act_feats"]
            act_ent_idx = batch["act_ent_idx"].clamp(0, E)
            act_mask = batch["act_mask"]
            A = act_feats.shape[1]

            # Gather contextualized Transformer hidden state for each legal action's target entity
            gather_idx = act_ent_idx.unsqueeze(-1).expand(-1, -1, self.d_model)  # (B, A, D)
            ent_ctx = torch.gather(seq, dim=1, index=gather_idx)  # (B, A, D)
            act_h = self.act_feat_proj(act_feats)  # (B, A, D)
            state_exp = cls_out.unsqueeze(1).expand(-1, A, -1)  # (B, A, D)
            act_logits = self.act_score_mlp(torch.cat([state_exp, ent_ctx, act_h], dim=-1)).squeeze(-1)
            act_logits = act_logits.masked_fill(~act_mask, -1e4)
            out["action_logits"] = act_logits

        if compute_placement:
            cls_exp = cls_out.unsqueeze(1).expand(-1, E, -1)
            place_in = torch.cat([ent_out, cls_exp], dim=-1)
            out["place_keep_logit"] = self.place_keep_head(place_in).squeeze(-1)  # (B, E)
            out["place_slot_logits"] = self.place_slot_head(place_in)  # (B, E, 10)

        if compute_affinity:
            aff_q = self.affinity_proj(cls_out)
            out["affinity_logits"] = (aff_q @ self.card_emb.weight.t()) / math.sqrt(self.d_model)

        return out


def decode_neural_placement(
    board: list[dict[str, Any]],
    stash: list[dict[str, Any]],
    keep_logits: np.ndarray,
    slot_logits: np.ndarray,
    unlocked_sockets: int = 10,
    left_socket: int = 0,
    catalog_cards: dict[str, Any] | None = None,
) -> list[tuple[dict[str, Any], int]]:
    """Decode Placement Head outputs into a legal non-overlapping board arrangement [(item, socket), ...].

    Items are indexed in the same order BazaarStateEncoder places them: board[0..nb-1], stash[0..ns-1].
    """
    cards_cat = catalog_cards or {}

    def _resolve_width(it: dict[str, Any]) -> int:
        sz = str(it.get("size") or "")
        if sz in SIZE_TO_WIDTH:
            return SIZE_TO_WIDTH[sz]
        tid = str(it.get("template_id") or "")
        meta = cards_cat.get(tid)
        if isinstance(meta, dict):
            cat_sz = str(meta.get("size") or "")
            if cat_sz in SIZE_TO_WIDTH:
                return SIZE_TO_WIDTH[cat_sz]
        return 1

    def _is_unstashable(it: dict[str, Any]) -> bool:
        tags = it.get("tags") or []
        if "Unstashable" in tags:
            return True
        tid = str(it.get("template_id") or "")
        meta = cards_cat.get(tid)
        if isinstance(meta, dict):
            if "Unstashable" in (meta.get("tags") or []) or "Unstashable" in (meta.get("hidden_tags") or []):
                return True
        return False

    num_board = len(board)
    all_items = list(board) + list(stash)
    selected: list[tuple[int, dict[str, Any], np.ndarray]] = []
    candidates: list[tuple[float, int, dict[str, Any], np.ndarray]] = []
    used_w = 0

    for idx, it in enumerate(all_items):
        if idx >= len(keep_logits):
            break
        w = _resolve_width(it)
        slog = slot_logits[idx]
        if idx < num_board and _is_unstashable(it):
            if used_w + w <= unlocked_sockets:
                selected.append((w, it, slog))
                used_w += w
            continue
        score = float(keep_logits[idx])
        candidates.append((score, w, it, slog))

    # Greedily select highest-keep-score items that fit within remaining unlocked_sockets
    candidates.sort(key=lambda x: x[0], reverse=True)
    for score, w, it, slog in candidates:
        if used_w + w <= unlocked_sockets:
            selected.append((w, it, slog))
            used_w += w

    # Order selected items left-to-right by their predicted expected slot position
    def _expected_slot(entry: tuple[int, dict[str, Any], np.ndarray]) -> float:
        slog = entry[2]
        probs = np.exp(slog - np.max(slog))
        probs = probs / (probs.sum() + 1e-8)
        return float(np.dot(probs, np.arange(len(probs), dtype=np.float32)))

    selected.sort(key=_expected_slot)

    # Pack left-to-right starting at left_socket (always contiguous & legal)
    arranged: list[tuple[dict[str, Any], int]] = []
    cur = left_socket
    for w, it, _ in selected:
        arranged.append((it, cur))
        cur += w
    return arranged
