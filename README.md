# BazaarAdvisor

《The Bazaar》本地 AI 决策顾问插件（基于 BazaarPlusPlus / BepInEx 生态），参考 [SpireAdvisor](https://github.com/YuuLuo/spire-advisor) 与 [SpireNet](https://github.com/YuuLuo/spirenet) 的「游戏插件采集状态 + 本地 Python 推理服务 + 独立可切换模型权重」架构。

## 目录规划

- `mod/` — C# (`netstandard2.1`) BepInEx 子插件：依赖/挂接 BazaarPlusPlus，采集公开对局状态，通过本地 TCP 与推理服务通信并渲染 HUD / 推荐高亮。
- `server/` — 轻量本地 Python TCP 推理服务（加载 `models/*.pt`，输出动作推荐概率与胜率估计 `P(Win)`）。
- `trainer/` — 数据提取、特征编码、模型训练与评测脚本（离线模仿学习 / 离线 RL / 轻量本地战斗模拟器）。
- `vocab/` — 从游戏 / BPP 导出的物品、技能、野怪、附魔词表与静态属性。
- `models/` — 用户自行放入或训练得到的模型权重（不随插件本体分发）。
- `docs/` — 可行性调研、架构设计与开发路线。

详情见 [docs/01-feasibility-and-roadmap.md](docs/01-feasibility-and-roadmap.md)。
