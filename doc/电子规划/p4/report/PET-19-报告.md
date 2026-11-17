# PET-19 报告：补齐宠物任务状态生产者（success / fail / idle）

## 一句话结论

后端在**任务成功、任务告警、Agent 就绪**三条状态迁移上，用既有 `agent_status` 事件携带
`data.metadata.pet_state`（`success` / `fail` / `idle`）发出一条不重复的状态事件；前端新增
`usePetTaskState.ts` 订阅该字段并调用 `pet.dispatch` / `pet.set_visible`，展示 3s 后由本地
「空闲超时」回落 `idle`。预算中止按告警处理（不演 success）。后端新测 6 例、前端全量 126 例、
`type-check` EXIT=0 全绿；
`move_to` 与 `set_visible(false)` 仍无调用方，如实列在 §5。

## 1. 缺口原文与口径修正

依据（开工前逐字读过）：

- `doc/电子规划/p4/report/PET-14-报告.md` §4.6 / §5：`dispatch()` 唯一调用方只发 `emo_*`，
  `speak/listen/think/hide` 无生产者，业务态闸门近乎空转；审计 #20 的另一半是
  「`task_progress` / `agent_status` → 业务态」。
- `doc/电子规划/p4/report/PET-Wave4-G5-真壳验收.md` §4 第 6 条：9 个原 `PetState` 在 IPC 方向
  仍是零生产者，`set_visible` / `move_to` 零调用方；store `visible=false` 而浮窗可见。

**口径修正（必须写明）**：任务卡写「success/alert/idle」，但前端 `PetState` 的真实 9 值
（`frontend/src/components/pet/types.ts:8-11`）是
`idle / listen / think / speak / success / fail / scan / dodge / hide` —— **没有 `alert`**。
设计 §8.3 的映射是 `fail → error 表情`，故「告警」一律落在既有 `fail`：

- 未扩 `PetState` 词表（`pet.ts` / `types.ts` 不在白名单，且扩词表会撞 PET-18 parity）；
- 未发 `pet_state="alert"`（前端测试显式钉住 `alert → null`）；
- 若主控确实要新增 `alert` 状态，需要改 `types.ts` + `PetWindow.vue` 的 `MAP`（两者都不是
  本卡可写文件）——未擅自做。

## 2. 设计决策

| 决策 | 选择 | 理由 |
|---|---|---|
| 事件载体 | 既有 `agent_status` | 成功/告警/就绪本来就是 agent_status 的 `done/error/idle`；不新造事件类型 |
| metadata 位置 | `data.metadata.pet_state` | 唯一既有带 metadata 的契约事件是 `conversation_message`，但往聊天流塞控制消息会污染会话；`agent_status` 语义正确且不产生气泡 |
| 发布方式 | `set_agent_status(publish=False)` + 自建同一条事件追加 metadata | 只发一条，不重复状态事件；Redis 写入仍由 `set_agent_status` 负责 |
| 空闲超时 | 前端本地计时器（`PET_TASK_STATE_HOLD_MS = 3000`） | 后端**不存在**「空闲超时」分支（全仓 grep 无空闲计时器）；不新造 orchestrator 后台定时器，避免任务结束后延迟事件覆盖新任务 |
| idle 后端生产者 | `start_agent` 的 Agent 就绪迁移 | 后端唯一真实的 idle 状态迁移；老 Java 不带 payload 时保持不发 |
| 取消语义 | 取消收口的 `agent_status=done` **不带** metadata | 前端只认 metadata，不按 `status=done` 推断，避免把「任务已取消」演成成功 |
| 预算中止 | 走 `notify_node` 但 `pet_state="fail"`，message 改「任务已中止（预算用尽）」 | persist 已按 error 收口；若按 done 演 success 是错误语义。Agent 状态枚举仍为既有 `done` |

## 3. 改动清单

| 文件 | 行数 | 改动 |
|---|---|---|
| `ai-python/app/core/orchestrator.py` | +81/−8 | §3.1 |
| `frontend/src/composables/usePetTaskState.ts` | 142（新） | §3.2 |
| `frontend/src/stores/session.ts` | +4 | §3.3 |
| `contracts/ws/events.md` | +9 | §3.4 |
| `ai-python/tests/test_orchestrator_pet.py` | 193（新） | §3.5 |
| `frontend/tests/pet-task-state.spec.ts` | 244（新） | §3.6 |

### 3.1 `orchestrator.py`

- `PET_STATE_VALUES = ("success", "fail", "idle")`（`:1915`）—— 三档与 `PetState` 子集一致。
- `_emit_agent_status_with_pet(...)`（`:1918`）：词表校验 → `set_agent_status(publish=False)` →
  `build_agent_status` → `event["data"]["metadata"] = {"pet_state": ...}` → `_send_ws_event`。
  只发一条，信封与必填字段不变。
- `notify_node`（`:929-945`）：成功收口发 `status="done"` + `pet_state="success"`；
  `budget_exceeded` 时改发 `pet_state="fail"`、message=「任务已中止（预算用尽）」。
- `_handle_task_error`（`:1396-1412`）：告警收口发 `status="error"` + `pet_state="fail"`。
- `start_agent`（`:1626-1641`）：带 payload 时发 `status="idle"` + `pet_state="idle"`，
  best-effort（失败只 WARN，不阻断 Agent 启动）。
- `app/schemas/ws_events.py` **一行未动**（白名单外）；`metadata` 由 orchestrator 发送前追加，
  契约在 `events.md` 追加说明。

### 3.2 `usePetTaskState.ts`（新）

- `pet_state_from_metadata`（`:45`）：只认 `success/fail/idle`，缺失/非法/`alert` 一律 `null`；
- `pet_state_from_event`：读 `data.metadata.pet_state`，没有 metadata 不推断（取消不误演）；
- `apply_pet_task_event`（`:76`）：成功/告警先 `set_visible(true)` 再 `dispatch`，idle 只 dispatch；
- `schedule_pet_idle`（`:97`）：3s 后仅在浮窗仍停在 success/fail 时 `dispatch('idle')`，
  期间被情绪/其他业务态改写则不抢回；重复成功事件重排计时器；
- `bindPetTaskState`（`:124`）：幂等订阅 `agent_status`；动态 import `wsClient` 打破
  `wsClient ↔ session ↔ 本模块` 引用环；映射/IPC 异常全部吞掉，不影响实时链路。

### 3.3 `session.ts`

只在 store setup 末尾加 `void bindPetTaskState()`（`:331`）与一行 import（`:27`）；
**所有既有导出签名未改**。

### 3.4 `events.md`

§5.1 表后追加「PET-19 扩展字段」说明（`:123-130`）：可选 `metadata.pet_state`，只在
done/error/idle 三种迁移出现；信封与 5 个必填字段不变；`alert` 不在词表，告警即 `fail`。

### 3.5 / 3.6 测试

- 后端 6 例：成功/预算中止/告警/就绪四处 emission + 词表常量 + 未知值在 IO 前拒绝。
- 前端 26 例：metadata 解析白名单、`alert → null`、映射到 `dispatch/set_visible`、
  气泡/可见性纯函数、本地空闲超时的触发/重排/撤销/被改写不抢回。
- 前端用例显式断言 `alert → null`，把「词表无 alert」钉成回归。

## 4. 验收（原始输出）

### 4.1 后端定向

```text
> py -3.14 -m pytest tests/test_orchestrator_pet.py -q
......                                                                   [100%]
6 passed, 13 warnings in 3.70s
```

相关回归（预算补丁后，含既有 orchestrator / notify）：

```text
> py -3.14 -m pytest tests/test_orchestrator.py tests/test_notify_convergence.py tests/test_orchestrator_pet.py -q
29 passed, 14 warnings in 109.44s (0:01:49)
```

另：pet + notify 单独跑 `13 passed, 13 warnings in 0.30s`；
更早一轮含 `test_emotion.py` 的 77 例也为绿（预算补丁前，改动仅涉及 notify 的 pet 分支）。

### 4.2 前端全量

运行前同命令基线（4 个既有 spec）：`100 passed`。新增 26 例后：

```text
> D:/Nodejs/npm.cmd --prefix frontend run test:run
 Test Files  5 passed (5)
      Tests  126 passed (126)
   Start at  18:40:23
   Duration  786ms
```

PET-18 既有用例零回归（100 → 100，新增的是第 5 个 spec）。

### 4.3 类型检查

```text
> D:/Nodejs/npm.cmd --prefix frontend run type-check
> vue-tsc --noEmit
EXIT=0
```

### 4.4 白名单 diff

PET-19 自身的 tracked diff（仅白名单）：

```text
> git diff --stat -- ai-python/app/core/orchestrator.py contracts/ws/events.md frontend/src/stores/session.ts
 ai-python/app/core/orchestrator.py | 81 ++++++++++++++++++++++++++++++++++----
 contracts/ws/events.md             |  9 +++++
 frontend/src/stores/session.ts     |  4 ++
 3 files changed, 86 insertions(+), 8 deletions(-)
```

`git status --short` 原始输出（工作区还有**其他泳道并行改动**，PET-19 未触碰）：

```text
 M ai-python/app/core/orchestrator.py
 M contracts/ws/events.md
 M frontend/src/components/pet/PetStage.vue      ← 并行泳道（PET-20 silhouette），非本卡
 M frontend/src/stores/session.ts
 M frontend/src/views/PetWindow.vue              ← 并行泳道（PET-21 D-4），非本卡
?? ai-python/tests/test_orchestrator_pet.py
?? doc/电子规划/p4/report/PET-20-报告.md          ← 并行泳道，非本卡
?? doc/电子规划/p4/report/PET-21-报告.md          ← 并行泳道，非本卡
?? frontend/src/components/pet/silhouette.ts      ← 并行泳道，非本卡
?? frontend/src/composables/usePetTaskState.ts
?? frontend/tests/pet-task-state.spec.ts
?? frontend/tests/silhouette.spec.ts              ← 并行泳道，非本卡
```

> 说明：本卡执行期间，其他泳道在同一检出里并行写入了上述文件（文件 mtime 18:17–18:20，
> 内容分别是 `PetStage.vue` 的 silhouette 实测、`PetWindow.vue` 的 D-4 工作区夹紧、
> PET-20/21 报告）。PET-19 只读取过这些文件做上下文核对，一行未改；无法也不应把它们
> 清成零 diff。PET-19 的新增/修改全部落在 6 文件白名单内（上表三项 + 三个新文件）。

## 5. 未闭合项

1. **仍无业务态生产者的 PetState**：`speak / listen / think / scan / dodge / hide`。本卡只补了
   `success / fail / idle`（设计里的 `scan` 属 Rust/后续卡）；`think/speak/listen` 需要
   `task_progress` 相位或 TTS 状态接入，属审计 #20 剩余部分。
2. **多 Agent 父任务未接**：supervisor 的 `_emit_worker_status` 只针对子任务，
   父任务终态走 Java 回调（`_report_parent_status`），没有直属 `agent_status`。
   本卡未给父任务合成 agent_id/agent_name（会污染 Redis 状态表），故多 Agent 整单
   成功/告警不会触发浮窗；子任务 error 也不带 metadata（避免单个子任务失败被演成整单告警）。
   需要时由后续卡定义父任务的状态载体。
3. **`set_visible(false)` 仍无调用方**：本卡只在成功/告警时 `set_visible(true)` 叫醒浮窗。
   空闲后隐藏是一个产品决策：`store.visible` 不是窗口真实可见性的可靠真源（G-5 J-2 实测
   `visible=false` 而浮窗可见），自动隐藏会与用户手动显隐打架；需主控定口径。
4. **`move_to` 仍无调用方**：`pet_move_to` 需要屏幕物理像素坐标；主窗口侧没有可信的
   「宠物当前位置/安全落点」来源（安全区上报的是 CSS 逻辑像素的禁区矩形，G-5 D-4 还证明
   Rust 侧可能把窗口推到工作区外）。凭空算坐标会引入越界风险，故未接线；需 Rust 提供
   park/home 查询或产品定义落点。
5. **「空闲超时」不是后端分支**：orchestrator 全仓无空闲计时器（grep 无命中）。本卡的 idle
   生产者 = ① `start_agent` 的 Agent 就绪迁移（后端）；② composable 展示结束后的本地 3s
   超时（前端）。若主控要求后端侧空闲超时事件，需要先定义超时口径（另立卡）。
6. **未跑真后端 E2E**：按卡要求留给主控 G-6（真实 JSON 事件原文、真壳 `pet://state` 预览、
   成功/告警两路径的端到端时序均未实测）。
7. **后端全量 pytest 未在本轮完成**（非本卡验收项）：`pytest tests -q` 在后台跑了 15+
   分钟仍无输出（该仓库部分用例依赖真实网络/LLM，单文件已见 100s 级耗时），已停止；
   本卡验收 `tests/test_orchestrator_pet.py`（6 例）与相关 3 文件 29 例回归。
8. `alert` 与任务卡字面不符（见 §1），本卡按真实 `PetState` 词表取 `fail`；若要字面
   `alert` 需扩词表，属停手条件。

## 6. 停手触发

**无**。三项停手条件均未触发：

- 未改 `pet.ts` 词表 / `PetWindow.vue`；`alert` 用 `fail` 承载；
- orchestrator 现有事件结构可承载 metadata（`agent_status` 发送前追加 `data.metadata`）；
- 未新增 Rust IPC。