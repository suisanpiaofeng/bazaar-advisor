# BazaarAdvisor 可行性调研与开发路线

> 调研时间：2026-12-06  
> 参考仓库：`YuuLuo/spire-advisor`、`YuuLuo/spirenet`、`BazaarPlusPlus/BazaarPlusPlus`、`LookingIN97/LookingIN-Distribution`

---

## 一、核心结论

1. **插件形态与架构完全可行**：可以做成类似 `LookingIN` 的 **BepInEx 独立子插件**（装在游戏 `BepInEx/plugins/BazaarAdvisor/` 下，依赖 BPP），插件本体很小，**不包含模型权重**，通过本地 TCP (`127.0.0.1`) 连接 Python 推理服务，支持用户在游戏内/配置文件切换不同的 `.pt` 权重。
2. **数据获取可行且有现成基础**：`BazaarPlusPlus` 本身已用 BepInEx + Harmony 接入游戏（`netstandard2.1`），并且自带 `BazaarPlusPlus.Core`（事件总线、`IEncounterStateProbe`、`IRunSnapshotProbe`）以及完整的本地 SQLite 对局/决策记录（`RunLoggingModule`、`packages/runs/decisions.ts`）。
3. **训练方式必须和《杀戮尖塔 2》不同**：
   - `SpireNet` 是把单机 `sts2.dll` 改造成无头宿主 `SpireHost`，在 **4× RTX 5090 + ~180 CPU 核** 上以 **每秒 2.5万~7万步** 跑纯游戏内强化学习（几十亿样本）。
   - 《The Bazaar》是**联网服务器权威**游戏，不能也不应该开几十个无头客户端去刷官方服务器；同时本机只有一张 **RTX 4060 Laptop (8GB)**，Ubuntu 节点是 **2012 Mac mini (i5-3210M / 11GB RAM / 无独显)**。
   - 因此正确路线是：**「BPP 对局日志离线模仿学习 + 轻量本地战斗/商店模拟器微调」**，完全不需要靠长期挂游戏客户端来刷训练数据。

---

## 二、对标参考项目拆解

### 1. SpireAdvisor + SpireNet 是怎么做的
- **插件端 (`spire-advisor/mod/`)**：C# Mod 读取游戏公开状态（`ObsEncoder`），每到一个决策点发一帧结构化观测到 `127.0.0.1:47800`，拿到 Top-K 动作概率和胜率 `P(Win)` 后渲染 HUD 和高亮框。不把模型打包进 Mod，权重放到 `%LOCALAPPDATA%\SpireAdvisor\models\` 即可热切换。
- **推理端 (`spire-advisor/server/`)**：纯 Python TCP 服务（`torch` + `numpy`），支持自动引导嵌入式 Python 环境、多镜像测速安装依赖、热加载不同 `.pt` 权重。
- **训练端 (`spirenet/`)**：实体 Transformer（`4M` d=224 4层 / `19M` d=384 8层），把每张牌/遗物/敌人/状态转成 token，用指针头给合法动作打分，用价值/胜率辅助头预测 `P(Win)`。

### 2. BazaarPlusPlus + LookingIN 是怎么做的
- **插件部署形态**：`BazaarPlusPlus` 是基于 BepInEx 的 C# 12 (`netstandard2.1`) 模块化插件。`LookingIN` 作为独立子插件，要求先装好 BPP，再把完整的子插件目录放进 BepInEx 插件目录，不破坏 BPP 本体。
- **现成的数据与决策流**：BPP 已经记录了每局的 `visit`（商店/事件/野怪）、`reroll`、购买、出售、移动摆位（`moved`）、升级/附魔与 PvE/PvP 胜负（见 `packages/runs/decisions.ts` 与 `RunLoggingModule`）。

---

## 三、数据与训练方案（针对零基础）

### 问题：训练一定要一直跑游戏吗？
**不需要。**
- 在线开着《The Bazaar》硬挂机训练既慢（一局十几分钟，一天最多几十局）又容易受服务器限流/更新影响。
- 真正高效的训练方式分三步走：
  1. **阶段 A — 离线模仿学习（Behavior Cloning）+ 胜率预测（最快落地）**
     - 直接导出自己和社区通过 BPP 记录的 SQLite 对局日志（`history-database-v6`）。
     - 每一步决策（买哪件物品、卖哪件、选哪个野怪、怎么摆位）都有当时场上状态和最终 10 胜/战绩标签。
     - 用类似 SpireNet 的小型 **实体 Transformer（2M~4M 参数）** 训练「策略头（推荐买/摆什么）」+「价值头（当前构筑预期胜率）」。
     - **硬件需求**：Windows 上的 **RTX 4060 (8GB)** 完全够用，几万步对局数据几十分钟就能出第一版可用权重。
  2. **阶段 B — 本地轻量无头模拟器 + 离线/自博弈强化学习（进阶提升）**
     - 根据游戏导出的静态表（`vocab/`：物品数值、冷却、触发词条、野怪阵容），用 Python/C# 写一个**纯本地无头战斗与商店模拟器**（不启动 Unity，不连官方服务器）。
     - 结合 BPP 采集到的真实玩家 Ghost 阵容作为对手池，在本地跑 PPO 或蒙特卡洛模拟，突破人类样本上限。
  3. **阶段 C — 实机边玩边攒数据（飞轮闭环）**
     - 插件在 Windows 玩游戏时顺手把「当前状态 + 实际操作 + 战斗结果」落盘，定期回流重训新版本权重。

---

## 四、双机分工建议（Windows + Ubuntu）

| 机器 | 硬件条件 | 承担角色 |
|---|---|---|
| **Windows 本机（主工作区）** | RTX 4060 Laptop GPU + 已安装《The Bazaar》 | 主仓库存放、BepInEx 插件编译与实机游戏联调、GPU 模型训练、实机推理测试 |
| **Ubuntu (`macmini`)** | i5-3210M (4核) / 11GB RAM / 无独显 / 24h 在线 | 夜间跑数据清洗脚本、静态词表抽取、轻量无头战斗模拟、单元测试（通过 Git 同步代码） |

> 注：本机目前尚未安装 .NET SDK（仅检测到 Python 3.14.4 和 Git 2.56.1），后续进入插件编码阶段需安装 .NET 8/9 SDK。

---

## 五、分阶段开发路线

- **P0 — 词表与 BPP 日志探针（1~2 周）**
  - 检查本机《The Bazaar》与 BPP 安装目录及 SQLite 日志结构。
  - 从游戏/BPP 导出静态物品/技能/野怪词表到 `vocab/`，编写 Python 解析脚本把 BPP 对局日志转成训练样本。
- **P1 — 最小插件骨架 + 本地 TCP 推理服务**
  - 在 `mod/` 创建 `BazaarAdvisor` BepInEx 项目（`netstandard2.1`），挂接 BPP 的运行状态与当前商店/棋盘状态。
  - 在 `server/` 实现类似 `spire-advisor` 的 TCP 推理服务，支持加载 `models/*.pt` 并在游戏内 HUD 展示占位推荐与 `P(Win)`。
- **P2 — 第一版模型训练（模仿学习 + 胜率头）**
  - 在 `trainer/` 实现实体 Transformer Tokenizer 与训练管线，在 Windows RTX 4060 上训练出 `v0.1` 权重，完成「插件选权重 → 本地推理 → 游戏内显示推荐」闭环。
- **P3 — 轻量本地模拟器 + 强化学习优化 + 交互打磨**
  - 补全游戏内高亮框、一键切换模型、决策日志录制开关；视效果引入轻量本地战斗/商店模拟器做 PPO/搜索增强。
