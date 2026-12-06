# 03 — BazaarAdvisor 插件详尽开发方案

> 目标：打造一个**极轻量、易安装、模型与本体完全解耦**的 BepInEx 子插件（类似 `LookingIN` 安装在 BPP 生态下，交互与服务架构对标 `SpireAdvisor`）。

---

## 一、总体架构（对标 SpireAdvisor）

```text
The Bazaar (Unity / Mono / BepInEx)                     本地独立进程 (Python / Torch)
───────────────────────────────────────────────────     ──────────────────────────────────
[BazaarPlusPlus (已安装)]
        │ (依赖/共享数据路径与状态探针)
        ▼
[BazaarAdvisor.dll]  (BepInEx/plugins/BazaarAdvisor/)
  ├─ StateCollector (Harmony Hook GameSimHandler + BPP Probes)
  ├─ ActionSpaceBuilder (枚举当前合法的 8 类 INetCommand)
  ├─ TrajectoryRecorder (可选: 录制真实对局决策到 SQLite/JSONL)
  ├─ AdvisorTcpClient (后台线程, 非阻塞 TCP 127.0.0.1:47900) ──► advisor_server.py
  ├─ ServerProcessManager (随游戏自启/退出即杀, JobObject 保护)     ├─ vocab / GameData.db 加载
  ├─ ModelSelector (读取 models/*.pt, 支持热切换/按英雄匹配)        ├─ ModelRegistry (多权重热切换)
  └─ AdvisorHud & Highlighter (F6 高亮 / F8 面板 / F11 设置)  ◄── JSON (Top-K 动作 + P(Win) + 摆位建议)
```

### 关键设计原则
1. **插件本体极小（< 500 KB）**：仅包含 C# 插件 DLL、轻量 `server/` 脚本与配置文件，**严禁打包任何 `.pt` 模型权重**。
2. **合规与安全边界**：
   - 默认**纯只读顾问模式**（只读取屏幕已公开状态，绝不读取隐藏信息、绝不修改任何数值或发包）。
   - 任何「自动操作」功能不在 MVP 范围，避免触碰官方联机风控红线。
   - **主线程零阻塞**：所有 TCP 通信、序列化和磁盘写日志都在后台线程完成，推理服务崩溃或未启动绝不影响游戏帧率。
3. **部署形式（类 LookingIN 子插件）**：
   - 前置要求：已通过 BPP 官方安装器装好 `BazaarPlusPlus`。
   - 安装方式：将 `BazaarAdvisor/` 完整文件夹复制到 `<游戏目录>\BepInEx\plugins\BazaarAdvisor\`。
   - 权重目录：`%LOCALAPPDATA%\BazaarAdvisor\models\`（不随插件覆盖更新丢失），游戏内点按钮即可打开该目录并热刷新可选模型列表。

---

## 二、模块详细设计

### 模块 1：状态采集与观测编码 (`mod/src/Observation/`)
通过 `[BepInDependency("...BazaarPlusPlus...")]` 声明依赖，并采用 per-class Harmony Patch（借鉴 BPP 最佳实践，单个补丁失效不影响整体加载）：
- **采集来源**：
  1. `BazaarPlusPlus.Core` 的 `IRunSnapshotProbe` / `IEncounterStateProbe`（获取当前英雄、Day、Hour、Gold、Income、Prestige、HealthMax、Level、Victories、Losses）。
  2. Harmony Hook `TheBazaar.GameSimHandler.HandleRunSync` 与 `HandleMessage(NetMessageGameSim)`，实时维护本地镜像状态：
     - 己方棋盘（10 格，含每件物品的 `template_id`、`tier`、`size`、`socket`、`enchant`、动态 `attributes`、相邻关系）。
     - 己方背包（Stash 物品列表）。
     - 己方技能（Skills 列表与品质）。
     - 当前商店/事件/野怪/祭坛界面（当前展示的候选槽位、价格、刷新费、是否免费选择、能否退出）。
- **合法动作枚举 (`ActionSpaceBuilder`)**：
  严格对齐 `BazaarGameShared.Infra.Commands`，把当前界面所有合法操作标准化为统一动作列表：
  - `SELECT_ENCOUNTER(slot)` — 选事件/商店/野怪
  - `BUY_ITEM(slot)` / `PICK_SKILL(slot)` — 买物品/选技能（自动过滤金币不足与空间不足项）
  - `SELL_ITEM(instance_id)` — 出售棋盘或背包物品
  - `MOVE_ITEM(instance_id, target_section, target_socket)` — 调整摆位或出入背包
  - `REROLL` — 刷新商店
  - `COMMIT_PEDESTAL(instance_id)` — 对指定物品使用升级/附魔/转化祭坛
  - `EXIT_STATE` — 离开当前界面进入下一小时

### 模块 2：真实对局轨迹录制 (`mod/src/Recording/`)
这是后续持续喂养和校准模型的核心燃料：
- Hook 玩家发出的 `INetCommand`（购买/出售/移动/选怪/刷新/祭坛/退出）以及 `CombatSimHandler.HandleMessage`（收到官方 `NetMessageCombatSim` 回放包）。
- 按 `run_id` 写入 `%LOCALAPPDATA%\BazaarAdvisor\recordings\<season>\<run_id>.jsonl.gz`：
  - 每条记录含：`pre_state`（动作前完整观测）+ `legal_actions` + `chosen_action` + `post_delta`；
  - 每次 PvE/PvP 战斗结束追加战果（胜/负、剩余血量、战斗时长），整局结束回填最终 `victories`（0~10 胜）。
- 默认可开关（`record_trajectories: true`），只存本机，不上传任何第三方服务器。

### 模块 3：本地 Python TCP 推理服务 (`server/`)
直接沿用 `spire-advisor/server/` 经受实战验证的方案：
- **通信协议 (`protocol.py`)**：4 字节大端长度前缀 + UTF-8 JSON（本地回环延迟 < 1 ms）。
  - 请求类型：`hello`（握手、返回可用模型列表与游戏版本哈希）、`infer`（传入当前状态帧与合法动作）、`select_model`（实时切换权重文件）、`ping`。
  - 响应内容：`top_actions`（按概率排序的 Top-8 动作 + 置信度 + 预期胜率差 `ΔP(Win)`）、`win_prob`（当前构筑预计本局 10 胜概率 / 当前天 PvP 预计胜率）、`expected_wins`（预计最终胜场 0~10）、`latency_ms`。
- **多模型热切换 (`model_registry.py`)**：
  - 扫描 `models/` 下的 `.pt` 文件，读取 checkpoint 头部自声明元数据（`model_arch`、`hero`、`game_version`、`vocab_hash`、`train_type` 如 `bc`/`ppo`/`value`）。
  - 支持两种模式：
    - `auto`：根据当前英雄自动加载对应专精模型（无专精则回退通用模型）。
    - 手动指定：用户在游戏内 `F11` 设置里点选任意 `.pt` 文件，无需重启游戏立即生效。
- **零门槛自动引导 (`start_server.ps1`)**：
  - 自动检测/创建 `~/.bazaaradvisor/venv`（或内置便携 Python 3.11），国内镜像测速安装 `torch` + `numpy`，由插件托管进程生命周期（Windows JobObject 保证游戏一关、Python 进程必退）。

### 模块 4：游戏内 HUD 与高亮叠层 (`mod/src/UI/`)
- **快捷键**：
  - `F8`：显示 / 隐藏顾问面板（默认显示，支持鼠标左键拖拽并记忆位置）。
  - `F6`：开关画面 Top-3 推荐高亮框（给推荐购买的商店卡、推荐野怪、推荐卖出的物品画金/蓝边框与百分比角标，完全鼠标穿透）。
  - `F11`：打开设置与模型选择面板（切换模型、一键打开 `models/` 目录、开关录制、调整 HUD 缩放、显示推理服务状态与日志入口）。
- **版本护栏**：启动时校验 `GameData.db` 哈希；游戏更新大补丁导致词表变化时，HUD 温和提示“当前权重基于旧版词表，未知新卡将按通用特征降级推理”，不崩溃。

---

## 三、分阶段开发里程碑与验收标准

> 前置环境：Windows 安装 **.NET 9 SDK**（用于编译 `netstandard2.1` 插件与后续 `.NET 9` 无头宿主）。

### 阶段 M0：数据导出与基线工具（预计 3~5 天）
- **交付**：
  1. `trainer/export_vocab.py`：从 `GameData.db.zip` 自动导出标准化 `vocab/vocab.json` 与 `vocab/catalog.json`（含哈希校验）。
  2. `trainer/extract_bpp_db.py`：读取 `BazaarPlusPlusV6/bazaarplusplus.db` 与 `builds.json`，生成首批战前快照训练/验证集。
- **验收**：脚本 10 秒内无报错跑完，导出 1,146 物品 / 498 技能 / 166 野怪 / 378 商店事件，且本地 711 场 PvP 快照全部能映射到合法 `vocab_id`。

### 阶段 M1：最小可用 BepInEx 子插件 + 本地推理闭环（预计 1~2 周）
- **交付**：
  1. `mod/BazaarAdvisor.csproj`（`netstandard2.1`，引用 `BazaarPlusPlus.Core.dll`、`BazaarGameShared.dll`、`TheBazaarRuntime.dll`）。
  2. 实现 `StateCollector` + `TrajectoryRecorder` + `AdvisorTcpClient` + 最小 HUD（显示当前状态摘要、连接状态、占位模型推荐与选模下拉框）。
  3. `server/advisor_server.py` + `models/dummy_heuristic.pt`（基线规则/占位权重）+ 自动化协议测试。
- **验收**：
  - 插件放入 `BepInEx/plugins/BazaarAdvisor/` 后启动《The Bazaar》，游戏正常进入不报错、与 BPP 和 LookingIN 共存无冲突。
  - 完整打 1 局游戏，能在 `recordings/` 看到完整的逐决策 JSONL 轨迹，且 HUD 能在 50ms 内刷新推理结果并支持热切模型文件。

### 阶段 M2：接入真实模型与 Top-K 画面高亮（预计 1~2 周）
- **交付**：
  1. 接入阶段一训练好的 `BazaarNet` 权重，HUD 显示实时 `P(Win)`、`预计胜场`、Top-8 推荐动作与 `ΔWin%`。
  2. 实现 `Highlighter`（定位商店槽位、野怪卡片、棋盘格子的屏幕坐标并绘制鼠标穿透高亮框）。
  3. 实现 `start_server.ps1` 自动托管拉起与退出清理。
- **验收**：开启游戏即可自动连上本地推理服务，商店/选怪/升级界面正确出现 Top-3 高亮，关闭游戏后无残留 Python 进程。

### 阶段 M3：摆位优化建议与正式打包（预计 1 周）
- **交付**：
  1. 结合后续的 `BazaarSim` / 策略头，增加“当前棋盘推荐摆位”提示（高亮建议交换的物品）。
  2. 提供一键构建/安装脚本 `scripts/build_mod.ps1`（类似 `spire-advisor` 的 `-Install` / `-Uninstall`）。
- **验收**：干净安装测试通过，升级插件不覆盖用户 `models/` 与配置文件。
