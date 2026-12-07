# BazaarAdvisor

《The Bazaar》轻量级本地 AI 决策顾问插件（BepInEx 子插件，运行于 BazaarPlusPlus 生态之下），架构对标 [SpireAdvisor](https://github.com/YuuLuo/spire-advisor)。

- **本体极轻、权重解耦**：插件本体不包含任何 `.pt` 模型权重，用户将训练好的单角色/通用权重放入本地模型目录即可在游戏内热切换。
- **训练与仿真仓库分离**：数据管线、无头引擎 `BazaarSim`、模型训练与月度补丁迁移位于独立姐妹仓库 `bazaarnet`。
- **合规只读边界**：只读取屏幕已公开信息，不改写游戏数值，不自动发包。

---

## 安装指南

### 1. 前置依赖

1. **《The Bazaar》游戏本体**
2. **BepInEx 5.x** 与 **BazaarPlusPlus**（`BepInEx/plugins/BazaarPlusPlus.dll` 需已安装并可正常启动）
3. **Python 3.10+**（用于运行本地推理服务，需安装 `torch` 与 `numpy`）

### 2. 下载并安装插件

1. 前往本仓库右侧 [**Releases**](https://github.com/suisanpiaofeng/bazaar-advisor/releases) 页面，下载最新的 `BazaarAdvisor-v*.zip`。
2. 解压压缩包，将整个 `BazaarAdvisor` 文件夹放入游戏插件目录：
   ```text
   <游戏目录>\BepInEx\plugins\BazaarAdvisor\
   ├── BazaarAdvisor.dll
   ├── server\
   │   ├── advisor_server.py
   │   ├── bazaar_model.py
   │   ├── model_registry.py
   │   ├── model_v2.py
   │   └── protocol.py
   └── vocab\
       ├── catalog.json
       └── vocab.json
   ```
   > 默认 Steam 路径通常为 `E:\steam\steamapps\common\The Bazaar\BepInEx\plugins\BazaarAdvisor\`（以你本机实际安装路径为准）。

### 3. 配置 Python 推理环境

插件启动游戏后会自动拉起本地推理服务（默认监听 `127.0.0.1:47900`），按以下顺序查找 Python：

1. `%LOCALAPPDATA%\BazaarAdvisor\config.json` 中配置的 `PythonPath`
2. `%LOCALAPPDATA%\BazaarAdvisor\venv\Scripts\python.exe`（推荐专用虚拟环境）
3. 系统 `PATH` 中的 `python`

推荐直接建一个专用虚拟环境并安装依赖（CPU 版即可满足毫秒级推理，有 N 卡也可装 CUDA 版 PyTorch）：

```powershell
python -m venv "$env:LOCALAPPDATA\BazaarAdvisor\venv"
& "$env:LOCALAPPDATA\BazaarAdvisor\venv\Scripts\pip.exe" install torch numpy
```

如果已有现成 Python 环境（已装 `torch`、`numpy`），也可以直接修改 `%LOCALAPPDATA%\BazaarAdvisor\config.json` 中的 `"PythonPath"` 为你的 `python.exe` 路径。

### 4. 放入模型权重（`.pt`）

- 首次运行游戏并进入主界面后，插件会自动创建用户数据目录 `%LOCALAPPDATA%\BazaarAdvisor\models\`。
- 将获取到的 `.pt` 模型权重文件放入该目录即可（未放权重时默认使用内置启发式策略兜底）。
- 也可以在游戏内按 **`F10`** 打开设置面板，点击 **“打开模型目录”** 快速定位文件夹并切换模型。

---

## 游戏内操作

- **`F9`**：显示 / 隐藏推荐 HUD 悬浮窗
- **`F10`**：展开 / 收起设置与模型切换面板（支持热切换 `.pt` 模型，无需重启游戏）
- **配置与日志位置**：`%LOCALAPPDATA%\BazaarAdvisor\config.json`

---

## 从源码构建

需要 **.NET 9 SDK**（项目目标框架为 `netstandard2.1`）：

```powershell
# 仅构建并打包到 dist/BazaarAdvisor/
.\scripts\build_mod.ps1 -GameDir "你的游戏目录"

# 构建并直接安装到游戏 BepInEx/plugins/BazaarAdvisor/
.\scripts\build_mod.ps1 -GameDir "你的游戏目录" -Install

# 卸载插件（保留 %LOCALAPPDATA%\BazaarAdvisor 中的模型与配置）
.\scripts\build_mod.ps1 -GameDir "你的游戏目录" -Uninstall
```

---

## 目录结构

```text
bazaar-advisor/
├── mod/             # C# (netstandard2.1) BepInEx 子插件（依赖 BazaarPlusPlus）
├── server/          # 轻量本地 Python TCP 推理服务（默认 127.0.0.1:47900）
├── vocab/           # 由 bazaarnet 同步过来的 vocab.json / catalog.json
├── models/          # 本地占位目录（.pt 权重不随源码仓库分发）
├── scripts/         # 构建、安装、卸载与打包脚本
└── docs/            # 系统架构、通信协议与分阶段开发计划
```

## 文档导航

- [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md) — 插件架构、BPP 集成与双仓库契约
- [docs/PROTOCOL.md](docs/PROTOCOL.md) — 观测帧 Schema、8 类合法动作与本地 TCP 协议
- [docs/DEV_PLAN.md](docs/DEV_PLAN.md) — M0–M3 分阶段开发里程碑与验收标准
