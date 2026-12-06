# BazaarAdvisor 分阶段开发计划

> 本仓库仅负责插件与推理服务；词表生成、仿真引擎与模型训练见 `bazaarnet/docs/TRAINING_PLAN.md`。

---

## M0：词表同步与本地 TCP 推理骨架（当前阶段）
- **任务**：
  1. 从 `bazaarnet` 同步首版 `vocab/vocab.json` 与 `vocab/catalog.json`。
  2. 实现 `server/protocol.py`、`server/model_registry.py`、`server/advisor_server.py`（内置轻量启发式兜底 + `.pt` 权重自动发现与热切换接口）。
  3. 编写 `server/tests/test_server.py`（覆盖握手、推理、热切模型、断线重连与非法帧容错）。
- **验收标准**：`python -B server/tests/test_server.py` 全部通过；不装 PyTorch 也能以规则兜底模式跑通完整 TCP 协议，装好 PyTorch 后自动加载 `.pt` 权重。

## M1：BepInEx 子插件最小闭环（前置：本机安装 .NET 9 SDK）
- **任务**：
  1. 建立 `mod/BazaarAdvisor.csproj`（`netstandard2.1`，引用 `BazaarPlusPlus.Core.dll`、`BazaarGameShared.dll`、`TheBazaarRuntime.dll`）。
  2. 实现 `StateCollector`（Hook `GameSimHandler` + 读取 BPP `IRunSnapshotProbe` / `IEncounterStateProbe`）与 `ActionSpaceBuilder`。
  3. 实现 `TrajectoryRecorder`（录制真实游戏 `(pre_state, legal_actions, chosen_action, combat_result)` 到 `%LOCALAPPDATA%\BazaarAdvisor\recordings\`）。
  4. 实现非阻塞 `AdvisorTcpClient` 与最小 HUD（`F8` 开关、显示当前状态与 Top-K 推荐、支持选模）。
- **验收标准**：复制到 `BepInEx/plugins/BazaarAdvisor/` 启动《The Bazaar》，与 BPP / LookingIN 无冲突；打完 1 局多利能稳定录出完整决策流且 HUD 实时刷新推荐。

## M2：接入 BazaarNet 权重 + 画面 Top-K 高亮 + 自动进程托管
- **任务**：
  1. 接入 `bazaarnet` 训出的 `dooley-v0.1.pt` 及后续强化学习权重。
  2. 实现 `Highlighter`（`F6` 开关，给推荐商店卡/野怪/卖出物品绘制鼠标穿透金/蓝高亮框与角标）。
  3. 实现 `F11` 设置面板（热切模型、一键打开 `models/` 目录、录制开关）与 `start_server.ps1` 自动托管（Windows JobObject 退出即杀）。
- **验收标准**：开游戏自动拉起推理服务，商店/野怪界面出现正确高亮，关游戏后零残留 Python 进程。

## M3：摆位优化提示与一键发布脚本
- **任务**：
  1. 展示棋盘摆位建议（基于策略头或轻量局部搜索）。
  2. 编写 `scripts/build_mod.ps1`（支持 `-Install` / `-Uninstall`，升级不覆盖 `models/` 与配置）。
- **验收标准**：干净重装测试通过，个人日常游玩零痛点。
