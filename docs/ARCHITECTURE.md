# BazaarAdvisor 架构设计

> 定位：只负责「游戏内采集 → 本地推理通信 → HUD/高亮展示 → 轨迹录制」，绝不混入训练与仿真代码。

---

## 一、双仓库边界与共享契约

本工程采用与 `spire-advisor` / `spirenet` 一致的双仓库拆分：

| 仓库 | 职责 | 交付物 |
|---|---|---|
| **`bazaar-advisor`**（本仓库） | BepInEx 子插件 + 本地 Python TCP 推理服务 + HUD/高亮 + 实机轨迹录制 | 轻量插件包（< 500 KB，不含权重） |
| **`bazaarnet`**（姐妹仓库） | `GameData.db` 词表导出、BPP 数据提取、`.NET 9` 无头引擎 `BazaarSim`、本机 RTX 4060 模型训练与月度补丁迁移 | 独立 `.pt` 权重文件 + `vocab.json` / `catalog.json` |

### 跨仓库三大契约
1. **词表与目录契约 (`vocab.json` + `catalog.json`)**：由 `bazaarnet` 从游戏 `GameData.db.zip` 导出并附带 `vocab_hash` / `catalog_hash`，同步至 `bazaar-advisor/vocab/`。词表采用**只追加（append-only）**策略，确保每月版本更新不破坏旧 ID。
2. **权重自声明契约 (`*.pt`)**：每个权重文件头部包含 `meta` 字段（`arch`、`hero`、`vocab_hash`、`catalog_hash`、`game_version`、`train_stage`、`ema_weights`），推理服务无需硬编码配置即可自动加载并按英雄匹配。
3. **观测与动作契约 (`ObsFrame v1`)**：详见 [PROTOCOL.md](PROTOCOL.md)，严格对齐 `BazaarGameShared.Infra.Commands` 的 8 类局内命令。

---

## 二、运行拓扑

```text
The Bazaar (Unity / Mono / BepInEx)                     本地独立进程 (Python)
───────────────────────────────────────────────────     ─────────────────────────────
BazaarPlusPlus (已安装于 BepInEx/plugins/)
       │ (IBppServices: EventBus / RunContext / Probes)
       ▼
BazaarAdvisor.dll  (BepInEx/plugins/BazaarAdvisor/)
  ├─ StateCollector      (Hook GameSimHandler + BPP Probes)
  ├─ ActionSpaceBuilder  (枚举当前界面全部合法动作)
  ├─ TrajectoryRecorder  (可选: 录制真实操作到本机 JSONL.gz)
  ├─ AdvisorTcpClient    (后台线程非阻塞 I/O, 自动重连) ──► advisor_server.py (127.0.0.1:47900)
  ├─ ServerProcessHost   (随游戏自启, JobObject 退出即杀)     ├─ vocab / catalog 加载
  └─ Hud & Highlighter   (F6 高亮 / F8 面板 / F11 选模)  ◄── Top-K 动作 + P(Win) + 预计胜场
```

---

## 三、部署形态（类 LookingIN 子插件）

- **安装位置**：`<游戏目录>\BepInEx\plugins\BazaarAdvisor\`（与 `BazaarPlusPlus.dll` 同属 BepInEx 插件生态，不改动 BPP 任何文件）。
- **用户数据目录**：`%LOCALAPPDATA%\BazaarAdvisor\`
  - `models\` — 放 `.pt` 权重文件（支持按英雄如 `dooley-4m-ema.pt` 自动匹配，或在 `F11` 手动切换）。
  - `recordings\` — 本机录制的真实对局轨迹（用于回流 `bazaarnet` 微调）。
  - `config.json` — 插件配置（快捷键、端口、选模策略、HUD 坐标、录制开关）。
- **版本容错**：启动时比对当前 `GameData.db` 与所选权重的 `vocab_hash`；若游戏刚月更、出现未知新卡，插件通过 `catalog.json` 静态特征平滑降级推理并在 HUD 温和提示“建议微调更新权重”，绝不崩溃。
