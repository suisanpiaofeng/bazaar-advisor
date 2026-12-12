# BazaarAdvisor ↔ BazaarSim 对接全链路对齐审计 — 2026-12-12

对照：bazaarnet main d3e3406（非战斗 1:1 + Lki 喂法修好）。advisor 修复 commit：**1c4a15a**（已推 origin/main）。
证据源：sim/RunEngine.cs（BuildObservation/GetLegalActionsTagged）、RunEngine.Inject.cs、RecordingGate.MapHumanCommand、
LegalOracle.cs、官方 DLL 反编译缓存（ExitButton/RerollButton/AllowedOps/CanBuyCard/CanFuse/CountEmptySockets/Run.Update）、
真人录屏 10 段 542 帧（%LOCALAPPDATA%\BazaarAdvisor\recordings）。

## 1. 逐字段审计（ObsFrame ↔ BuildObservation）

| 字段 | 结论 | 说明 |
|---|---|---|
| hero/day/gold/income/level/xp/prestige/victories/losses/fates_used | ✅ 一致 | 直读客户端属性，与 sim 同源 |
| **hour** | ❌→✅ 已修 | 旧采集 `run.Hour+1` 双重推进。T1 后官方 Hour 1-based、顶层选择时消耗（录屏实证：EncounterSelect h1→Shop h2、PvE h3、PvP h6，与 sim 完全同基）。改为 verbatim `Clamp(run.Hour,1,6)`；server 侧仅旧 RunState 帧保留 +1 pre-ack 补偿 |
| **unlocked_sockets/board_left_socket** | ⚠️→✅ 已修 | 旧公式 min(10,4+2(L-1)) 与录屏 100% 吻合，但 sim 优先注入位图；改为优先读服务端 Hand.Container.UnlockedSockets 位图（PlayerSnapshotDTO.UnlockedSlots），公式兜底 |
| max_hp/health_max | ✅ | 双写兼容，encoder 侧 max_hp→health_max 回退链一致 |
| phase | ⚠️→✅ 已修 | 新增 StateName 优先（LevelUp/Pedestal/Done 是独立官方 state，旧名字嗅探在 Entities 缺卡时漏判）；PvESelect 改 ALL-combat（混合 deal=ShopOrEvent，与 LegalOracle.InferPhase 一致） |
| **can_exit** | ✅（d138377 已修） | `rules?.CanExit ?? true` + ExitButton 就绪双重闸门，与官方 [R:56644] 一致；LevelUp 官方 AllowedOps 含 ExitState 但服务端快照 CanExit=false（10/10 录屏），advisor 读 observed 值天然对齐 |
| **selection_is_free** | ❌→✅ 已修 | 旧 `?? false`；sim/官方事件屏 rules-null 默认 **true**（EnterEventEncounter/OpenPendingDealtSelection），顶层选择屏 false（T2）。按 phase 区分默认 |
| **can_reroll/reroll_cost** | ❌→✅ 已修 | 旧 `RerollsRemaining ?? 0` 把 null=无限（R-RR-3/6，Pearl's Dig Site）判成不可刷；改 `?? uint.MaxValue` + RerollCost null=不可用（官方 RerollButton 语义）。reroll_cost 无 rules 时 -1 与 sim GetCurrentRerollCost 一致 |
| board/stash/skills（instance/template/tier/size/enchant/socket/tags/attrs） | ✅ | GetCardsAndSockets 按 socket 升序= sim OrderBy；skills 不带 socket（adapter 剥离，nums[0]=-1 对齐）；Unsellable HiddenTag 收集一致 |
| offerings（slot/kind/tier/size/enchant/price/tags/attrs） | ✅ | kind 词汇 Item/SkillCard/*EncounterCard 与 sim snapshot 形状一致；owned 过滤（3773a83）保持 |
| pvp_opponent_public / pve_monsters | ✅ | 严格信息对称（PvP 只公开 hero/level/victories）；PvE reward_gold/xp 含 RewardVictory 增量与 sim 相同 |
| **combat_draw/combat_backend/lki_fights/lki_fallbacks** | ✅ 无需采集 | 这些是 sim StepOutcome/训练记账字段（BridgeServer step 响应），不是客户端可观测状态；实机战斗由游戏服务端判定，advisor 不跑战斗内核。obs 不含它们与 BuildObservation 的 obs 主体不冲突（BuildObservation 里它们是 sim 内部计数器）。HUD 的 victories/losses 直读客户端已覆盖 draw=双方都赢的结果（胜利计数++） |
| done/run_won | ✅ 等价 | advisor 以 Phase=Done（EndRun* state）表达；run_won=victories>=10 可由 HUD 推出，encoder 不消费该字段 |

## 2. Bridge / legal-action 一致性

- **实机模式**：advisor 采集≈sim `GetLegalActions(includeMoves:false)` 紧凑 RL 模式 minus MoveItem（摆盘由 placement head 承担，ACTION_PARITY 已记录在案的非缺陷差异）。训练三个 PPO 脚本全部 `include_moves=False`——口径一致。fullMoves 官方全枚举仅门禁使用，advisor 不需要。
- **SelectEncounter→SelectItem 桥接**：❌→✅ 已修。旧 adapter 在 event-step 阶段无条件重映射；MapHumanCommand 只对 **非 Item/SkillCard** offering 重映射。已按 slot 查 kind 精确化（server+mod 两侧）。
- **R-ENC-1**：❌→✅ 已修。SelectEncounterCommand 只查 CanBuyCard，无 SelectionIsFree 逃逸；旧采集对 encounter 也给了 free 逃逸。
- **买卡空间**：✅（d138377）总空位>=size + 融合短路 Tier<Diamond，与官方 CountEmptySockets/CanFuse 及 sim CanAcceptItem 一致；本轮把空间检查限定 Kind==Item（encounter-step 编码为 SelectItem 但无空间检查，R-ENC-1）。
- **owned offerings 过滤 / PvPPrep dangling 清理**：✅ P1-13 保持，legal_v2 与 offerings_in 同步过滤、PvPPrep 归一 index-0 规范战斗动作，与 sim PvPPrep 单动作一致。
- **SellCard**：⚠️→✅ 已修。D1 后官方 ChoiceState（含 StartRun）允许 SellItem；旧采集排除 StartRun 比 sim 更严。SellPrice<0 拦截保留（U6 PROVISIONAL，sim 同款伪规则，双侧一致）。
- **Pedestal**：❌→✅ 已修。R-PED-3：null SelectionCriteria **不接受任何卡**（旧采集 null=全放行）；criteria AST 先于 behavior 判定；enchant 查 GetEnchantments null 安全；异常改拒绝（sim catch→false）。Diamond 上限保留为 D8 SIM-GUARD（与 sim 同）。
- **Exit/Reroll 按钮就绪**：✅ 实机以 UI 按钮 interactable 为准（官方 ExitButton.CanInteract = AllowedOps && rules?.CanExit??true），与 sim 语义等价。

## 3. placement head / model registry / TCP / HUD

- **model_v2.py**：与 bazaarnet/py/bazaarnet/model_v2.py 逐行 diff，仅 3 处已知有意差异（import 路径、max_hp 回退、decode_neural_placement 的 catalog 宽度解析+hidden_tags Unstashable 增强——advisor 版是超集，行为兼容）。编码器特征/维度/PHASE_LIST/CMD_LIST 完全一致。✅
- **placement decode**：贪心 keep+期望槽排序+左对齐 contiguous 打包，unlocked/left_socket 边界与 sim PlacementSearch 输出约束一致；centered-board 误报抑制逻辑有单测。✅
- **TCP protocol**：4 字节大端长度前缀+UTF-8 JSON，8MiB 上限双侧一致；framing 错误关连接、EOF 重连、in-flight 帧回队、单连接串行——有单测覆盖。✅
- **HUD/Highlighter**：FrameSeq 失效机制防陈旧高亮；phase 本地化含全部新相位；无与 sim 新状态机冲突。✅
- **ModelRegistry**：v2 checkpoint 识别（model_config/is_v2）、mtime 热重载、删除驱逐、hero 匹配——单测覆盖。✅

## 4. 验证数字

- server/tests：**20 passed**（基线 17 + 新增 3 条对齐断言：hour 不双重平移 / 混合 deal 相位 / 桥接词汇保留 Item/Skill）。
- mod 构建：**0 警告 0 错误**（build_mod.ps1 Release，顺带消除了基线的 CS8602 警告）。
- 未启动训练、未连 SCNet、未动 checkpoints、未改 bazaarnet（只读对照）。

## 5. 需实机清单（离线无法验证，如实列出）

1. **StateCollector 实机采集**：hour verbatim、UnlockedSockets 位图读取、StateName 相位推断、SelectionIsFree/RerollsRemaining null 分支——需在真实对局中确认（尤其 LevelUp/Pedestal/Fates 屏，录屏 0 帧，U14）。
2. **RerollButton/ExitButton 就绪判定**：FindAnyObjectByType 在新版本 UI 下的行为。
3. **HUD/高亮**：F9/F10、推荐框位置、摆盘箭头在新相位下的渲染。
4. **TCP 实机链路**：插件自动拉起 server、断线重连、模型热切换在游戏进程中的表现。
5. **PvP draw 实机口径**：draw=双方都赢后客户端 Victories/Losses 的实际推送（sim 侧已验，客户端侧待实机确认）。
6. **Lki 相关字段**：advisor 不采集（见 §1），若未来 HUD 要显示战斗后端信息需另行接线。

## 6. 残留（如实）

- 移动物理（夹紧/挤压/多卡交换）advisor 不枚举 MoveItem（宏微观解耦既有设计）；摆盘推荐由 placement head 保证 contiguous 合法布局，不依赖 sim 移动枚举。
- 旧 RunState 录屏帧的 +1 hour 补偿保留在 adapter（历史数据回放需要）；新帧不再平移。
- U6（SellPrice<0）双侧同款伪规则保持一致，等官方确证后同步改。
- pedestal Diamond 上限为 D8 SIM-GUARD，DB 无实际分歧，双侧一致保留。
- 本次未跑 sim 侧门禁（约束：bazaarnet 只读；其 351/351、187/0 等数字引自 d3e3406 交付报告）。