# AG Stage C 派发说明 · Teams（WB-14..WB-19）

> 定位：跨卡编排文档，**非 L1 契约、非 L2 真源**；本文件**不是派发令**。
> 依据：`doc/电子规划/ag/AG-StageC-决策包.md`、`doc/电子规划/ag/design/AgentRun-与子智能体.md`、Stage B 报告与只读代码核对。
> 状态：**草案；C-D1..C-D11 未签字前不建 worktree、不写代码、不派卡**。基线由主控在签字文档提交后确认（当前 `master a0db1b7`）。

## 0. 开工前提

- 用户逐项签 C-D1..C-D11；AG-ARCH 确认团队 additive 端点/可选字段清单，且确认不改既有 delegate/supervise/callback/events/WS 形状。
- Stage B 收口补丁已合：worktree 真 LLM E2E 通过（父 `10714171750` → 子 `10714171751`）；`delegate` 权限能力分类已修（EXTERNAL，ask/headless deny）。
- 主控提供 C1 真 E2E 环境（Java/Python/DB 可用、可重启由主控执行）与 3 成员任务样例。
- 每卡独立 worktree/分支/报告；不 commit/push/stash/reset/checkout/clean；不重启服务；不读/输出 `.env`/Token。
- 端点、字段、方法名不在本文件预填；由各卡在签字口径内设计，AG-ARCH 复审后再实现。

## 1. 卡号与拆分理由

采用 **WB-14..WB-19** 连续编号，C1/C2/C3 只作阶段标签。理由：Stage B 止于 WB-13，连续编号与 `cards/`、`report/` 现有检索习惯一致；C1/C2 是阶段而非单卡，若用 C1-1 命名会与阶段/卡双层编号混淆。每卡对应一个可独立验收/回滚的切片。

| 卡 | 阶段 | 目标一句话 | 依赖 |
|---|---|---|---|
| **WB-14** | C1 | 团队方案提议/预览/确认；确认前零副作用，确认后一次事务建成员子任务 | C1 决策签字、Stage A、WB-7 读模型 |
| **WB-15** | C1 | 团队 runner：DAG 调度 + 并发 Stage B 子 run + 父汇总/partial | WB-14、C-D3/5/8/9、Stage B |
| **WB-16** | C2 | 只读团队面板：角色/run/状态/预算/摘要，失败回退旧面板 | WB-15、C-D10 |
| **WB-17** | C2 | 成员 stop/send/显式改派；owner-only、预算复核、不自动重试 | WB-15/16、C-D6/7/9、WB-9 |
| **WB-18** | C2 | 团队预算/失败/假完成评测与回归 | WB-15/17、C-D3/5/9、WB-13 |
| **WB-19** | C3 | 团队模板/历史/成本/评测（可选，签字后才启动） | C1/C2 验收、C3 签字、C-D11 |

## 2. 卡片任务书

### WB-14 · 团队方案与确认

- **目标**：顶层任务新增「组建团队」；leader 提议 2~4 名成员（角色、目标、依赖、预算、工具、隔离、critical）；预览可编辑；确认后复用 Stage B 建子任务/run/mandate 路径一次事务落地；确认前不写 tasks/task_runs/mandates，不执行工具。
- **依赖**：C-D1/D2/D3/D4/D5/D8/D9/D10/D11 已签；Stage A WB-7A 已合；WB-7 AgentRun 读模型可用。
- **可写白名单**：`ai-python/app/services/team_plan.py`（新）、`app/routers/internal.py`（additive）、`app/schemas/internal.py`（additive）、对应测试；`backend-java/**/task/**`（团队计划 controller/service/DTO）、对应测试；`contracts/openapi/java-api.yaml`（仅 additive）；`frontend/src/api/task.ts`、`frontend/src/components/workbench/TaskDrawer.vue`、前端测试；`doc/电子规划/ag/report/WB-14-报告.md`。
- **验收**：真 LLM + 真后端 3 成员方案；非法 Agent/环/超 4/1/2/超预算/超 1800s 明确拒绝；确认前 DB 零新增、确认后子任务/run/mandate 正确且 `agent_run_id=run_id`；旧手工拆解/自动拆解/supervise 零回归；零 DB schema/WS/事件 diff。
- **停手**：需要新表/列、WS/事件、自动执行（无确认）、改 `supervise` 语义、新模型路由/密钥/依赖、与 WB-7A 文件冲突 → 停并贴证据。

### WB-15 · 团队执行与汇总

- **目标**：团队 runner 用现有 `TaskScheduler` 做依赖/并发/超时；每个就绪成员并发调用 Stage B `run_delegate_child`（每成员独立预算/工具/模式/隔离）；父保留汇总；成员失败→partial、下游 blocked、critical→error；父取消级联子 run；flag 默认 false。
- **执行模型（2026-11-23 用户拍板）**：WB-14 确认已创建成员子任务/run/mandate；WB-15 **只调度并触发这些既有 run**，不再调用 `run_delegate_child` 另建子 run。`run_delegate_child` 的预算/权限/隔离校验逻辑按需复用为纯函数/参数，不重复建任务。
- **依赖**：WB-14；C-D3/D5/D8/D9；Stage B delegate/权限/隔离/预算已合。
- **可写白名单**：`ai-python/app/core/orchestrator.py`（仅团队 runner，单写者）、`ai-python/app/services/team_run.py`（如需，新）、`app/routers/internal.py`/`app/schemas/**`（仅 additive）、对应测试；`backend-java/**/task/**`（团队触发/状态 additive）、对应测试；必要时 OpenAPI additive；`doc/电子规划/ag/report/WB-15-报告.md`。
- **验收**：真 E2E 3 成员+1 依赖：依赖顺序/并发≤4/每成员预算/工具/隔离生效；父最终 done 或 partial；停父任务级联取消所有子 run；旧 supervisor 与单 delegate 零回归；零 DB/WS/事件 diff。
- **停手**：需要持久队列/团队表/新事件/新状态；需要改旧 supervisor 批处理语义；复制调度器；`orchestrator.py` 与其他 Lane 冲突；预算/取消无法在现有注册表收口 → 停。

### WB-16 · 团队面板（只读）

- **目标**：按父任务展示团队成员：角色、`agent_run_id` 短码、run_state、attempt、预算/已用（可得时）、摘要；数据来自 AgentRun 读模型+子任务+计划快照；读模型/404 回退旧 MultiAgentPanel；不新增 WS、不显示 raw CoT。
- **依赖**：WB-15；C-D10；WB-5/WB-12 组件。
- **可写白名单**：`backend-java/**/agentrun/**`（只读 additive，如需要）、`backend-java/**/task/**`（只读 DTO，如需要）、OpenAPI additive、对应测试；`frontend/src/api/agentRun.ts`、`frontend/src/components/MultiAgentPanel.vue` 或新增 `TeamPanel.vue`、前端测试；`doc/电子规划/ag/report/WB-16-报告.md`。
- **验收**：真团队任务显示 3 成员角色/run/状态/预算；父子归属正确；404/接口不可用回退旧面板且不阻塞聊天；无造 run_id/状态；type-check+vitest；零后端语义/DB/WS 改动。
- **停手**：需要新 WS/DB、后端新必填字段、视觉大重构、写操作（send/stop）→ 停（写操作归 WB-17）。

### WB-17 · 团队控制（stop/send/改派）

- **目标**：成员 stop 复用 `/agent-runs/{run_id}/stop`；send 复用 task input/steer；显式改派创建同父新子 run 并引用被替换 run，旧 run 保留；owner-only；改派预算重新校验；不自动重试/静默替换；父 stop 级联不变。
- **依赖**：WB-15/16；C-D6/D7/D9；WB-9 stop 语义。
- **可写白名单**：`backend-java/**/agentrun/**`、`backend-java/**/task/**`（控制/改派 additive）、对应测试；OpenAPI additive；`frontend/src/components/MultiAgentPanel.vue`/`TeamPanel.vue`、`frontend/src/api/agentRun.ts`（控制按钮，串行在 WB-16 后）、前端测试；`doc/电子规划/ag/report/WB-17-报告.md`。
- **验收**：真 E2E 停 1 成员不影响兄弟/父；send/steer 到达指定成员；改派生成新 run、旧 run 保留、超预算拒绝；越权 404；无新状态/WS/DB；零 Python stop/steer 改动。
- **停手**：需要新队列/异步运行时/新状态、改级联语义、改 Python stop/steer、自动改派 → 停。

### WB-18 · 团队预算/失败评测

- **目标**：团队预算=父剩余、Σ成员≤团队预算、成员预算独立、未用不回收；失败矩阵：成员耗尽/超时/失败→partial，critical→error，下游 blocked，假完成不得 done；旧 supervisor 回归。
- **依赖**：WB-15/17；C-D3/D5/D9；WB-13 预算/配额。
- **可写白名单**：`ai-python/app/services/team_plan.py`、`app/services/team_run.py`、`app/core/orchestrator.py`（仅预算/失败收口）、对应测试；`backend-java/**/task/**`（预算校验 additive）、对应测试；`doc/电子规划/ag/report/WB-18-报告.md`。
- **验收**：超预算计划/改派拒绝；成员预算耗尽 error、无 task_done；critical 失败团队 error、非 critical partial、下游 blocked；旧 supervisor 全绿；真 E2E 含 1 个失败成员；原始测试输出。
- **停手**：需要预算账本/新表/回收机制/新并发器/改假完成口径 → 停。

### WB-19 · 团队模板与运营（C3，可选）

- **目标**：可复用团队模板、历史/成本视图、评测集；仅在 C1/C2 验收且 C-D11 选 B 后启动；additive 表/迁移，不 drop 用户数据。
- **依赖**：C1/C2 验收；C3 签字；C-D11 明确选择。
- **可写白名单**：`database/migrations/**`、`database/schema.sql`、`backend-java/**/task/**` 或新 team 包、OpenAPI additive、`frontend/src/views/**`/团队模板组件、对应测试；`doc/电子规划/ag/report/WB-19-报告.md`。
- **验收**：模板 CRUD owner-only；迁移 up/down 演练；从模板发起团队；C1/C2 零回归；真 E2E；无市场/OAuth。
- **停手**：未签字、无迁移回滚、远程/OAuth/市场/跨租户共享 → 停。

## 3. 共享文件所有权矩阵

| 文件/目录 | 唯一写者 | 约束 |
|---|---|---|
| `ai-python/app/core/orchestrator.py` | WB-15；WB-18 仅在签字范围内 | 团队 runner 单写者；旧 supervisor 语义不改；其他 Lane 禁写 |
| `ai-python/app/tools/delegate_tool.py` | **C1/C2 冻结** | 保持 Stage B 行为；需要改 → 停 |
| `ai-python/app/routers/internal.py`、`app/schemas/internal.py` | WB-14 → WB-15 | 串行 additive；不并行 |
| `ai-python/app/services/team_plan.py` | WB-14 | 新建；WB-18 只做预算/失败增量 |
| `ai-python/app/services/team_run.py` | WB-15 | 新建；WB-18 只做预算/失败增量 |
| `backend-java/**/task/**` | WB-14 → WB-15 → WB-17 → WB-18 | 严格串行；一个时刻一个写者 |
| `backend-java/**/agentrun/**` | WB-16 → WB-17 | 串行；WB-16 只读，WB-17 控制 |
| `contracts/openapi/java-api.yaml` | 当前卡唯一写者（WB-14/15/16/17 轮转） | 只 additive；每卡冻结后下一卡才改 |
| `frontend/src/api/task.ts`、`TaskDrawer.vue` | WB-14 | 仅计划预览/确认 |
| `frontend/src/api/agentRun.ts`、`MultiAgentPanel.vue`/`TeamPanel.vue` | WB-16 → WB-17 | 串行；控制按钮在只读面板后 |
| `database/**` | C1/C2 冻结；WB-19 仅 C3 签字后 | 迁移 up/down；不 drop 用户数据 |
| `contracts/events/**`、`contracts/ws/**` | **全阶段冻结** | 零改动 |
| `doc/电子规划/ag/report/WB-1x-报告.md` | 各卡自己 | 一卡一份；不合并报告 |

## 4. 并行/串行建议

- **默认串行**：WB-14 → WB-15 → WB-16 → WB-17 → WB-18；WB-19 签字后才启动。
- **允许的并行**（最多 2 Lane，文件不相交）：WB-15 契约/读形状冻结后，WB-16（纯前端只读）可与 WB-18（后端/测试）并行；WB-17 后端控制可在 WB-16 读形状冻结后启动，但前端控制按钮必须等 WB-16 完成。
- **一个时刻一个写者**：`orchestrator.py`、`task/**`、`agentrun/**`、OpenAPI、`MultiAgentPanel/TeamPanel` 任一文件不得两卡同时写；冲突即停并贴冲突点。
- 不与其它 workstream 在 `orchestrator.py`、`TaskDrawer.vue`、`MultiAgentPanel.vue`、OpenAPI、Java `task/**`/`agentrun/**` 并行。
- 每卡结束先冻结契约/读形状，再释放下一卡；禁止“边改契约边等前端”。

## 5. 证据与门禁

- 每卡：原始 pytest/Maven/vitest/type-check 输出（passed/skipped/失败清单）、`git status --short`、白名单 diff、未实测项；**禁止只写“全绿”不贴数字**。
- 必须真 E2E：C1 团队计划/执行、C2 面板/stop/send/改派/partial；fixture/mock 只能做单测，不能冒充真后端。
- 必须证明：零 DB schema diff、零 WS diff、零事件类型 diff、零既有 delegate/supervise/callback 形状 diff；additive 端点/字段有 AG-ARCH 记录。
- 每卡不 commit；主控 verify 后统一提交。需要重启/真实密钥/改 DB → 停，交主控。

## 6. 签字清单

- [ ] C-D1..C-D11 已签（含替代口径与回滚）。
- [ ] AG-ARCH 已确认 additive 端点/字段，且确认不改既有协议。
- [ ] 主控已准备 C1 真 E2E 环境与 3 成员样例。
- [ ] 以上完成后，只先派 **WB-14**；WB-14 验收通过才派 WB-15，禁止整批预派。