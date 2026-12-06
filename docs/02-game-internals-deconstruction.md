# 02 — 游戏与 BPP 文件深度解构报告

> 基于本机实测目录 `E:\steam\steamapps\common\The Bazaar`（2026-12-06）

---

## 一、目录与插件生态实况

本机游戏安装于 `E:\steam\steamapps\common\The Bazaar`，已部署：
- **BepInEx 加载器**：`BepInEx/core/`（HarmonyX + MonoMod）、`BepInEx/plugins/`（BPP 核心 DLL）、`BepInEx/config/`。
- **BazaarPlusPlus V6**：
  - 插件程序集：`BazaarPlusPlus.dll`、`BazaarPlusPlus.Core.dll`、`BazaarPlusPlus.ModApi.dll`、`BazaarPlusPlus.Storage.dll`。
  - 本地数据根目录：`BazaarPlusPlusV6/`，含 `bazaarplusplus.db`（10.6 MB）、`builds.json`（全服十胜构筑与 1,173 张卡 + 14 种附魔目录）、`CombatReplays/`（215 份 `.payload.mpack.gz` 官方战斗回放包）。
- **LookingIN**：数据位于 `LookingINData/`（`GhostPool/`、`ActualRuns/`、`Statistics/`），日志位于 `BepInEx/logs/LookingIN/`（独立外部计算进程 `compute-worker` + 官方战斗对拍目录 `official-combat/{pve,pvp}`）。

---

## 二、官方静态数据库 `GameData.db` 解构

路径：`TheBazaar_Data\StreamingAssets\GameData.db.zip`（压缩 2.44 MB → 解压 `GameData.db` 29.1 MB，Schema `Version 5.0.0`）。

**核心发现：`GameData.db` 不是纯文案表，而是完整可执行的数据驱动规则 AST（抽象语法树）。**

| 表名 | 行数 | 内容说明 |
|---|---:|---|
| `cards` | 2,709 | 全量物品、技能、商店/事件、战斗遭遇、祭坛与玩家/格子效果 |
| `monsters` | 166 | 全部 PvE 野怪模板（血量、等级、手牌物品及槽位、技能） |
| `game_modes` | 1 | 核心规则与标准价格表（10 胜通关、初始声望 20、每天 6 小时、8 经验升级、小/中/大 × 铜~传奇买卖价） |
| `level_ups` | 30 | 1~30 级升级血量与奖励配置 |
| `seasons` | 15 | 赛季元数据 |
| `tooltips` | 1 | 关键词与机制词条定义 |

### `cards` 表按 `$type` 细分
- `TCardItem`（1,146）：含完整 `Tiers`（各品质数值/技能/光环 ID）、`Enchantments`（每种附魔的精确触发器与动作 AST）、`Transform`、`Quests`、`Size`、`Heroes`、`Tags`。
- `TCardSkill`（498）：含品质数值与效果 AST。
- `TCardEncounterEvent`（405，其中 **378 个含完整 `SelectionContext`**）：定义商店/事件的抽卡规则（`SpawnContext`、`Limit`、`CanSelectMultiple`、`SelectionIsFree`、`CanExit`、`RerollRules`、`NextEncounterOnExit`）。
- `TCardEncounterStep`（447）：事件分支选项。
- `TCardEncounterCombat`（170）：野怪战斗配置（`MonsterTemplateId`、`Level`、`RewardCombatGold`、`RewardCombatXp`、`RewardVictory`）。
- `TCardEncounterPedestal`（32）：升级/附魔/转化祭坛。
- 英雄分布：`Common` (1147)、`Vanessa` (407)、`Dooley` (407)、`Pygmalien` (388)、`Mak` (380)、`Jules` (332)、`Stelle` (325)、`Karnok` (323)。

---

## 三、游戏托管程序集（`TheBazaar_Data\Managed\`）解构

### 1. `BazaarGameShared.dll`（1.10 MB，1,039 TypeDefs，**0 Unity 依赖**）
- 仅依赖 `netstandard 2.1`、`MessagePack`、`Newtonsoft.Json`、`Nanoid`。
- **完整定义了游戏动作空间（`BazaarGameShared.Infra.Commands`，11 个核心命令）**：
  - 局内决策 8 个：`SelectEncounterCommand`、`SelectItemCommand`、`SelectSkillCommand`、`SellCardCommand`、`MoveItemCommand`、`RerollCommand`、`CommitToPedestalCommand`、`ExitCurrentStateCommand`
  - 生命周期 2 个：`InitializeRunCommand`、`AbandonRunCommand`（另含开发命令 `CheatCommand`）
- **完整定义了服务端下发的事件流**：
  - `NetMessageGameSim`（42 种 `GameSimEvent*`：发牌、生成、购买、出售、移动、升级、融合、附魔、变形、销毁、光环执行等）
  - `NetMessageCombatSim`（25 种 `CombatSimEvent*`：帧推进、触发、效果结算、属性变化、血量变化、沙尘暴、死亡等）
- **完整定义了 V5 规则原语集合（有限且封闭）**：
  - `82` 种 Trigger、`63` 种 Action、`10` 种 AuraAction、`48` 种 Prerequisite、`25` 种 Targeting、`17` 种 SpawnBehavior、`12` 种 SpawnFilter、`14` 种 ReferenceValue。

### 2. `TheBazaarRuntime.dll`（4.03 MB，3,866 TypeDefs）
- 客户端运行时主体，含 `TheBazaar.GameSimHandler`（处理 `NetMessageGameSim`）和 `TheBazaar.CombatSimHandler`（处理并回放 `NetMessageCombatSim`）。
- **关键澄清**：线上实战的战斗结果是在 **Tempo 服务器端**算出 `NetMessageCombatSim` 事件流后发给客户端回放的，`CombatSimHandler.Simulate` 是**回放驱动器**，不是离线计算引擎。

### 3. `BazaarBattleService.dll`（539 KB，368 TypeDefs，**0 Unity 依赖**）
- 内含早期/旧版离线引擎（`BazaarCardDealer`、`BazaarCardEffectCombat`、`BazaarCardMovementManager`、`TestManager.RunAutomatedTestAsync`），其数据结构（`BazaarCard`）早于当前 `BazaarGameShared` V5 AST，**不能直接拿来跑现网 V5 `GameData.db`**。
- **结论**：要做 100% 贴合现网的高速无头仿真器，正确路径是直接引用 `BazaarGameShared.dll`（反序列化 `GameData.db` 的 V5 AST 零成本），围绕那套有限的 V5 原语（63 Actions / 82 Triggers / 10 Auras）实现无头执行器 `BazaarSim`，并用本地 215 份官方 `NetMessageCombatSim` 回放逐帧对拍验收！

---

## 四、BPP 数据库与挂接接口解构

### 1. `BazaarPlusPlusV6\bazaarplusplus.db` 现状
- `runs`：63 局（其中 Dooley 46 局完成均胜 7.74、Vanessa 7 局、Pygmalien 6 局、Mak/Jules 各 1 局）。
- `battles` & `battle_snapshots`：711 场 PvP 对战与完整双方棋盘/技能/附魔/属性 JSON 快照。
- `run_events`：780 条（当前仅含 `run_started` 63、`run_resumed` 6、`pvp_combat_recorded` 711）。
- **重要发现**：BPP 本地 SQLite 已有极高质量的**战前双方快照 + 胜负结果**，但**未落盘每一步的商店买/卖/刷新/移动指令**。因此我们的子插件需要额外 Hook `GameSimHandler` 与出站 `INetCommand` 来记录完整的「状态 → 合法动作 → 玩家选择 → 结果」决策轨迹。

### 2. `BazaarPlusPlus.Core.dll` 公共服务接口
`IBppServices` 已暴露：`EventBus`、`Config`、`Paths`、`RunContext`、`GameStateProbe`、`EncounterState`、`RunSnapshot`、`GameBuild`。这让 `BazaarAdvisor` 作为 BepInEx 子插件能直接复用 BPP 的局内状态探测、构建渠道隔离（Online/PTR）与数据路径管理。
