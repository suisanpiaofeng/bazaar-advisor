# BazaarAdvisor 动作对账说明 — 2026-12-10

配套主审计：`bazaarnet/docs/ACTION_PARITY_AUDIT_2026-12-10.md`（逐阶段三方对照表 + 录屏门禁 + verify 数字）。

## 本轮 advisor 侧修复
- **StateCollector.HasSpaceForItem 连续 socket 校验**：原 width-sum（boardUsed+w≤unlocked）在碎片化棋盘上高估可用空间，会推荐实际放不下的买卡。改为与 RunEngine.FindFreeSocket 一致的**连续空 socket** 校验（board 解锁区间 [left,right) / stash [0,10)）。mod 编译通过（0 错误）。
  - 合并升级（同 template+tier，非 Diamond/Legendary）仍直接放行（auto-upgrade 不占新位）。

## 桥接一致性复核（P1-13 已修，本轮确认无回归）
- `_adapt_frame_to_v2_obs`：legal_v2 与 offerings_in 按 instance_id+slot 同步过滤已持有候选；PvPPrep 空 offerings 清悬空 SelectEncounter，有 pvp_ offering 时归一 index-0 规范战斗动作。
- event-step 阶段 SelectEncounter→SelectItem 重映射与仿真 GetLegalActions 编码一致。
- server/tests **17 passed**。

## 记录在案的实机/仿真差异（非缺陷）
- StateCollector 不枚举 MoveItem：advisor 策略头不推荐移动；摆盘由 BazaarNet placement head + 开战前 PlacementSearch 优化承担（宏微观解耦，详见主审计 §4）。仿真 include_moves=True 完整支持，录屏 94 个真人移动全部物理合法。
- Reroll/Exit 可用性：实机由 RerollsRemaining/RerollCost/按钮就绪、CanExit&&按钮就绪判定，与仿真 RerollRules/CanExit 语义等价。

## 合规
- 未启动训练、未连接 SCNet、未改 checkpoints/*.pt。mod 仅编译校验，未强制重装到游戏目录。
