# BazaarAdvisor

《The Bazaar》轻量级本地 AI 决策顾问插件（BepInEx 子插件，运行于 BazaarPlusPlus 生态之下），架构对标 [SpireAdvisor](https://github.com/YuuLuo/spire-advisor)。

- **本体极轻、权重解耦**：插件本体不包含任何 `.pt` 模型权重，用户将训练好的单角色/通用权重放入 `models/` 目录即可在游戏内热切换。
- **训练与仿真仓库分离**：数据管线、无头引擎 `BazaarSim`、模型训练与月度补丁迁移位于独立姐妹仓库 [`bazaarnet`](../bazaarnet)。
- **合规只读边界**：只读取屏幕已公开信息，不改写游戏数值，不自动发包。

## 目录结构

```text
bazaar-advisor/
├── mod/             # C# (netstandard2.1) BepInEx 子插件（依赖 BazaarPlusPlus.Core）
├── server/          # 轻量本地 Python TCP 推理服务（默认 127.0.0.1:47900）
├── vocab/           # 由 bazaarnet 同步过来的 vocab.json / catalog.json
├── models/          # 放置训练产出的 .pt 权重（gitignored）
├── scripts/         # 构建、安装、卸载与打包脚本
└── docs/            # 系统架构、通信协议与分阶段开发计划
```

## 文档导航

- [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md) — 插件架构、BPP 集成与双仓库契约
- [docs/PROTOCOL.md](docs/PROTOCOL.md) — 观测帧 Schema、8 类合法动作与本地 TCP 协议
- [docs/DEV_PLAN.md](docs/DEV_PLAN.md) — M0–M3 分阶段开发里程碑与验收标准
