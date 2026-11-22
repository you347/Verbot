# AG Wave B2 派发说明 · 事件可观测 → Trace UI → 子 Agent 决策

> **后续**：Qoder 式触发 Stage A（WB-7A 自动拆解）见 `AG-QoderTrigger-派发说明.md`；Stage B/C 待 WB-6 签字与 G-B2。
> 定位：跨卡编排文档，**非 L1 契约、非 L2 真源**。契约真源仍是 `contracts/**` + ADR + `database/schema.sql`。
> 依据：`AG-WaveB-派发说明.md`、`WB-3-EVENTLOG-IMPL.md`、`WB-3b` 实现（HEAD `94c4155`，代码等同 `043d1ef`）、本轮 Agent 产品调研、`ag/report/G-A3-报告.md`。
> 状态：**已起草，待 W-D7/W-D8/W-D9 裁决后派发**。

## 1. 为什么是这四张卡

WB-3b 已把 canonical 事件日志写侧打通（schema/seq/幂等/Java 业务事件），但当前仍然：

- **可写不可读**：只有 `EventExportService` 的 JSONL Writer，没有在线游标查询；前端只能靠 WS 粗粒度进度和任务详情。
- **Java 有、Python 无**：`tool_call_started/blocked`、`permission_*`、`verification_result`、`completion_decided`、`checkpoint_*` 在 registry 仍是 `planned`，权限/校验/中断恢复只活在进程/WS。
- **有步骤、无 trace**：`ThinkingChain`/`ToolCallCard` 只消费步骤摘要；参数/结果在抽屉；MultiAgentPanel 靠 15s 轮询父子结构；没有子 agent 下钻。
- **子 Agent 无身份**：worker 是子任务，复用父 session；事件缺 parent 归属；worktree/唯一写者仍靠派发纪律。

这四张卡按依赖顺序补齐：**3c 让事件可查 → 3d 让 Python 事件可写 → 5 让事件可见 → 6 冻结子 Agent 运行时决策**。WB-2b（MCP 运行时）与 WB-4（Jobs）不在本批，见 §8。

| 卡 | 类型 | 解决的问题 | 关键交付 |
|---|---|---|---|
| **WB-3c** | Java 实现 | 事件日志可查询/游标/鉴权/导出 | 两个只读 GET 端点 + JSONL 对拍 |
| **WB-3d** | Python 实现 | Python 语义事件上报 | `semantic_events` helper + 既有 emit 点接线 |
| **WB-5** | 前端实现 | 事件可视化为时间线/工具卡/子 Agent 下钻 | 事件 API client + trace store + 组件接入 |
| **WB-6** | 纯设计 | 子 Agent 身份/控制/隔离/权限决策 | AgentRun 决策包（D1-D10） |

## 2. 范围（In / Out）

### In

- WB-3c：`GET /tasks/{id}/events`、`GET /sessions/{id}/events`（cursor/limit/types、归属校验、canonical only）；JSONL 导出复用。
- WB-3d：`tool_call_started/blocked`、`permission_requested/decided`、`verification_result`、`completion_decided`、`checkpoint_saved/resumed`、clarify/steer 事件；稳定 event_id；≤16KB；不存正文。
- WB-5：事件投影 reducer、ThinkingChain/ToolCallCard/权限/校验/checkpoint 卡、MultiAgentPanel 子任务下钻、cursor 刷新/去重/回退。
- WB-6：AgentRun 读模型/编排/上下文/控制面/事件归属/隔离/权限/结果协议/迁移的决策包；零代码。

### Out

- **不做** WB-2b（MCP 运行时）与 WB-4（Jobs）——保持排队，见 §8。
- **不做** 子 Agent 发消息/停止/Worktree/团队管理/自动合并——WB-6 签字后另起 WB-7+。
- **不改** WS 事件/字段、`contracts/events/**`、`database/**`（本批零 DB 改动）、PET/SE-5/6/7 语义。
- **不做** 原始 CoT 默认展示、UI 大重构、新依赖/LLM/新服务。

## 3. 文件所有权（唯一写者）

| 文件/目录 | 唯一写者 | 说明 |
|---|---|---|
| `backend-java/src/main/java/com/verbot/event/**`、对应测试 | **WB-3c** | 查询 service/controller/DTO；不改写侧 |
| `contracts/openapi/java-api.yaml` | **WB-3c** | **仅 additive** 两个 GET 路径/响应模型 |
| `ai-python/app/services/java_callback.py`、`semantic_events.py`（新） | **WB-3d** | 事件批量上报 helper；复用既有 client |
| `ai-python/app/core/orchestrator.py`（emit 点） | **WB-3d** | 本批唯一写者；WB-2b 必须等本卡结束 |
| `ai-python/app/core/clarify.py`、`app/core/steer.py`（emit 点） | **WB-3d** | 只加 emit，不改语义 |
| `frontend/src/api/events.ts`、`stores/eventTrace.ts`（新） | **WB-5** | 事件 client/projection |
| `frontend/src/components/workbench/{ThinkingChain,ThinkingStepItem,ToolCallCard,TaskCard,TaskDrawer,TaskTrackerPanel}.vue` | **WB-5** | trace 投影；不改 ComposerBar/ConversationPanel |
| `frontend/src/components/MultiAgentPanel.vue`、`Dashboard.vue`（仅接线） | **WB-5** | 子任务下钻；不改其它页面 |
| `doc/电子规划/ag/design/AgentRun-与子智能体.md`、`report/WB-6-决策包.md` | **WB-6** | 纯设计 |
| `database/**`、`contracts/events/**`、`contracts/ws/**` | **冻结** | 本批零改动；需要则停手交 AG-ARCH |
| `ai-python/app/core/config.py`、`app/tools/registry.py`、`app/mcp/**` | **WB-2b（排队）** | 本批不派发 |
| `backend-java/**/schedule/**`、`frontend/src/views/Schedules.vue` | **WB-4（排队）** | 本批不派发 |

**串行约束**：`orchestrator.py` 本批只允许 WB-3d 改 emit；WB-2b 不得并行。WB-3c 与 WB-3d 文件不相交，可并行。WB-5 依赖 WB-3c 端点，可在 3c 就绪后启动。WB-6 只写设计文档，可与任何 Lane 并行。

## 4. 依赖与阶段

```text
Phase 0（用户裁决 W-D7/W-D8/W-D9）
   │
   ├─ WB-3d（Python 事件，独占 orchestrator emit）──┐
   ├─ WB-3c（Java 只读查询，独立 event 包）──────────┼─> 事件可写可查
   └─ WB-6（设计决策包，只写 docs）──────────────────┘
                          │
                          ▼
                   WB-5（Trace UI，依赖 3c；用 3d 的真事件验收）
                          │
                          ▼
                   G-B2 主控验收/集成
                          │
                          ▼
              WB-6 签字后：WB-7 子 Agent 运行时（另卡）
```

- **Phase 1（并行）**：WB-3d + WB-3c + WB-6。
- **Phase 2**：WB-5（WB-3c 端点就绪后；真实事件样本由 WB-3d 提供）。
- **Phase 3**：G-B2 评审；WB-6 决策签字后，才拆 WB-7（AgentRun 实现）/WB-8（子 Agent UI/通信）/WB-9（Worktree/唯一写者）。
- WB-4 可在 WB-3c 完成后单独排队（它要读事件）；WB-2b 在 WB-3d 结束并释放 orchestrator 后再派。

## 5. 必须先裁决 / 建议口径

| # | 决策 | 建议 | 影响 |
|---|---|---|---|
| W-D7 | Python 事件上报失败策略 | 沿用 `java_callback` 现有失败语义：非关键 best-effort；关键事件在 WB-3c/3d 验收后切 fail-closed；**本批不新增 config flag**（若要默认关，需批准 additive flag） | 任务是否会被事件端点故障阻断 |
| W-D8 | 事件查询鉴权/游标 | 仅当前用户自己的 task/session；`after`+`limit`(≤500)+`types`；canonical only；task 端点按 `task_id` 过滤（正常落 session 流、legacy 落 task 流）、session 端点按 `session_id` 过滤；cursor 含 `(stream_id, seq)`；不承诺跨 stream 全序；OpenAPI additive | WB-3c 接口与 WB-5 消费方式 |
| W-D9 | Trace UI 首版范围 | 纯前端；事件 API 消费；子 Agent 只做状态+子 trace 下钻，不做发消息/停止/Worktree；API 不可用回退旧行为 | WB-5 工作量与验收 |
| W-D10 | WB-6 决策包 | 不阻塞设计；产出后由用户/AG-ARCH 签字，签字前不实现子 Agent 运行时 | WB-7+ 启动条件 |

> 未裁决项不得擅自改契约/DB/WS；派生实现口径以本表建议为 provisional，用户改口径以新指令为准。

### 5.1 裁决记录（2026-11-22）

- **W-D7 已裁决（按建议）**：沿用 `java_callback` 现有失败语义；非关键事件 best-effort；关键事件在 WB-3c/3d 验收后切 fail-closed；本批不新增 config flag。
- **W-D8 已裁决（按建议）**：仅当前用户自己的 task/session；`after`+`limit`(≤500)+`types`；canonical only；task 端点按 `task_id` 过滤、session 端点按 `session_id` 过滤；cursor 含 `(stream_id, seq)`；不承诺跨 stream 全序；OpenAPI additive。
- **W-D9 已裁决（按建议）**：WB-5 纯前端；事件 API 消费；子 Agent 只做状态+子 trace 下钻，不做发消息/停止/Worktree；API 不可用回退旧行为。
- **Phase 1 已派发（2026-11-22）**：worktree `wb3c`（复用，`feat/wb3c-events-read`）、`wb3d`（`feat/wb3d-semantic-events`）、`wb6`（`feat/wb6-agentrun-design`），基线 `94c4155`；WB-5 等 WB-3c 就绪后派发。

### 5.2 Phase 1 结果（2026-11-22，均未 commit）

| Lane | 交付 | 主控复核 | 未闭合/风险 |
|---|---|---|---|
| **WB-3c** | 两个 GET 端点 + cursor/limit/types + 归属校验 + JSONL 对拍；OpenAPI **+231/−0** | 文件仅白名单；主控复跑 `EventQueryServiceTest` 19 + `EventReadControllerTest` 5 + `EventExportServiceTest` 2 全过；Lane 证据：34 run/0 fail（含真库 8/0 skip）、全量 491/0/73 | 同 worktree 曾出现另一份旧口径实现（`after_seq`、limit≤200、无 types），最终已被 W-D8 覆盖；G-B2 前需再冻结检查 |
| **WB-3d** | 16 类 Python canonical 事件 + `semantic_events` helper + 27 新测；未改 config/WS/DB/contracts | 主控复跑新测 27 passed；受影响 8 套件 301 passed；Lane 证据：全量 1481/14，另一次已知 wake 计时 flake（单跑 31 passed） | **真后端/真任务未测**；`session:{id}` 归属/Java 去重待 E2E；clarify `message_id` 为空串；关键事件 fail-closed 未启用；worker 事件缺 run_id（WB-6 已记为 WB-7 前置） |
| **WB-6** | 设计 903 行 + 决策包 285 行；D1-D10、12 未决项、WB-7+ 拆分 | **零代码 diff**：仅两份白名单文档未跟踪；`git diff --stat`/`--cached` 为空 | 9 条阻塞决策待用户/AG-ARCH 签字；D9 可分期 |
| **WB-5** | 事件 API client + `eventTrace` store/投影；右栏事件 Trace + MultiAgentPanel worker 下钻；43 新测 | 文件仅白名单（未改 WS/ConversationPanel/ComposerBar/session/backend/contracts）；主控复跑 `type-check` 通过 + 43 新测通过；Lane 全量 456/1（唯一失败为既有 `pet-idle-emit` CRLF 环境问题，PetWindow 未改） | **真实事件 E2E/截图未测**（3c/3d 未合并、Java 未重启），全部基于契约+fixture；中栏 ThinkingChain 未改，事件 Trace 在右栏+worker 内嵌；若要在中栏展示需扩 ConversationPanel 白名单 |

- **下一步门禁**：G-B2 接口/安全评审 + 真实任务 E2E（WB-3c 查事件、WB-3d 写事件、WB-5 消费）；WB-6 签字前不启动 WB-7+。
- **Phase 2 已派发（2026-11-22）**：WB-5 在 `wb5`（`feat/wb5-trace-ui`，基线 `94c4155`）后台执行。因 WB-3c/3d 尚未合并、Java 未重启，WB-5 按**已签契约 + fixture** 实现；真实任务/真实事件/截图留 G-B2，报告中必须标未实测。本批未 commit。

## 6. 门禁与证据（所有 Lane）

- 每卡：原始 pytest/vitest/`vue-tsc`/源码门禁输出（passed/skipped/失败清单）、文件清单、`git status --short`、白名单 diff、未实测项。
- WB-3c：cursor 无重复/漏页、canonical only、鉴权、types/limit 边界、JSONL 对拍。
- WB-3d：真实任务 allow/deny/verify/checkpoint 事件；event_id 重试稳定；≤16KB；无正文/密钥；emit 失败不掩盖原错误。
- WB-5：真实任务 task_id + 事件条数 + 截图/DOM；cursor 去重；失败展开/完成折叠；回退路径。
- WB-6：章节完整、D1-D10 推荐/备选/影响/回滚/签字人、零代码 diff、可拆 WB-7+ 清单。
- **禁止**只写“全绿”不贴数字；用 fixture/mock 冒充真后端；把设计示意写成实测。

## 7. 停手 / 上报

- 需要改 `database/**`、`contracts/events/**`、`contracts/ws/**`、WS 字段 → 停，交 AG-ARCH/G-A2。
- 需要新增依赖/新服务/LLM → 停。
- 需要重启/kill 8000/8082/5175/3307/6380、起真壳、Docker build/run → 停，交主控。
- 读取/回显 `.env`/token/密钥；正文/命令原文入库 → 停。
- 需要第二状态源、事件回写业务表、跨 stream 全序 → 停。
- `orchestrator.py` 与 WB-2b/其他 Lane 冲突 → 停，贴冲突点；本批 WB-3d 独占 emit。
- 与 SE-5/6/7、G3、PET 语义冲突 → 停，贴证据。

## 8. 与排队卡的关系

- **WB-2b**：MCP 运行时需要改 `orchestrator.py`/`config.py`/`registry.py`；本批 WB-3d 占用 orchestrator emit，**不得并行**。WB-3d 交付后再派 WB-2b。
- **WB-4**：Jobs 增强依赖 WB-3c 读事件；本批不派，WB-3c 完成且 W-D3/W-D5 仍有效后可单独排队。它改 `database/**`/`schedule/**`/`Schedules.vue`，与 WB-5 文件不相交。
- **WB-7+（子 Agent 运行时）**：必须等 WB-6 签字；不要在本批偷跑 spawn/worktree/消息协议。

## 9. 派发检查清单（主控）

- [ ] 工作树干净：HEAD = `94c4155`；非本 Lane 改动（当前 G-A3/WB-2b 残留）已提交或明确隔离。
- [ ] 登记 W-D7/W-D8/W-D9 口径；W-D10 不阻塞。
- [ ] 建 worktree：`wb3c` / `wb3d` / `wb5` / `wb6`，分支 `feat/wb3c-*` 等，基线 `94c4155`。
- [ ] 只把对应 Lane 的 prompt 投给对应智能体；WB-3c/3d/6 可并行，WB-5 等 3c。
- [ ] 提醒：共享文件零改动、不 commit、不重启服务、不读密钥、不新增依赖。
- [ ] 收报告 → 主控 verify → G-B2 → 用户授权后统一 commit；WB-6 决策由用户签字后再拆 WB-7+。