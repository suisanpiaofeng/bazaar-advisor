# BazaarAdvisor 观测帧与本地 TCP 通信协议（v1）

---

## 一、传输层 framing

- 传输：TCP `127.0.0.1:47900`（可在配置修改端口）。
- 帧格式：`[4 字节大端无符号整数 length][length 字节 UTF-8 JSON]`。
- 单连接串行请求-响应，支持空闲重连与外部手动启动的推理服务（若端口已被占用则直接复用，不重复拉起）。

---

## 二、请求与响应消息

### 1. `hello`（握手与能力协商）
```json
{
  "op": "hello",
  "protocol_version": 1,
  "plugin_version": "0.1.0",
  "game_version": "5.0.0",
  "hero": "Dooley"
}
```
响应：
```json
{
  "ok": true,
  "protocol_version": 1,
  "vocab_hash": "a1b2c3d4",
  "catalog_hash": "e5f6a7b8",
  "active_model": "dooley-ppo-3.58m.pt",
  "available_models": [
    {"file": "dooley-ppo-3.58m.pt", "hero": "Dooley", "arch": "BazaarNet12M-v2", "vocab_hash": "a1b2c3d4", "stage": "stage_a_bootstrap@3,580,000", "backend": "torch"}
  ]
}
```

### 2. `select_model`（热切换模型）
```json
{
  "op": "select_model",
  "model": "auto",
  "hero": "Dooley"
}
```
`model` 为 `"auto"` 时按 `hero` 自动匹配专精模型（无专精则回退通用/启发式模型）；传入具体文件名则强制锁定该权重。

### 3. `infer`（实时决策推理）
```json
{
  "op": "infer",
  "frame": {
    "hero": "Dooley",
    "day": 4,
    "hour": 2,
    "gold": 18,
    "income": 6,
    "level": 5,
    "xp": 3,
    "health_max": 1200,
    "prestige": 16,
    "victories": 3,
    "losses": 1,
    "phase": "Shop",
    "board": [
      {"instance_id": "itm_1", "template_id": "...", "tier": "Silver", "size": "Medium", "socket": 0, "enchant": "", "attrs": {"CooldownMax": 4000, "DamageAmount": 45}}
    ],
    "stash": [],
    "skills": [],
    "offerings": [
      {"slot": 0, "kind": "Item", "template_id": "...", "tier": "Bronze", "size": "Small", "price": 2}
    ],
    "legal_actions": [
      {"id": 0, "cmd": "SelectItem", "slot": 0, "label": "Buy ..."},
      {"id": 1, "cmd": "Reroll", "cost": 2, "label": "Reroll"},
      {"id": 2, "cmd": "ExitCurrentState", "label": "Leave"}
    ]
  }
}
```
响应：
```json
{
  "ok": true,
  "model": "dooley-4m-ema.pt",
  "win_prob": 0.684,
  "expected_wins": 8.2,
  "pvp_win_prob": 0.71,
  "top_actions": [
    {"action_id": 0, "cmd": "SelectItem", "prob": 0.62, "delta_win": 0.045, "label": "Buy ..."},
    {"action_id": 2, "cmd": "ExitCurrentState", "prob": 0.25, "delta_win": -0.012, "label": "Leave"}
  ],
  "placement": [],
  "placement_changed": false,
  "latency_ms": 4.2
}
```

---

## 三、标准化动作空间（对齐 `BazaarGameShared.Infra.Commands`）

| `cmd` | 对应原版命令 | 说明 |
|---|---|---|
| `SelectEncounter` | `SelectEncounterCommand` | 选小时商店/事件/野怪 |
| `SelectItem` | `SelectItemCommand` | 购买商店物品或拾取奖励物品 |
| `SelectSkill` | `SelectSkillCommand` | 购买/选择技能 |
| `SellCard` | `SellCardCommand` | 出售棋盘或背包中某件物品 |
| `MoveItem` | `MoveItemCommand` | 在棋盘/背包间移动或调整棋盘格子 |
| `Reroll` | `RerollCommand` | 刷新当前商店 |
| `CommitToPedestal` | `CommitToPedestalCommand` | 提交指定物品到升级/附魔/转化祭坛 |
| `ExitCurrentState` | `ExitCurrentStateCommand` | 离开当前商店/事件进入下一小时 |
