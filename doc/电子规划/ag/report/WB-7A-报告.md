# WB-7A · 自动拆解（Stage A）执行报告

- Worktree：`C:/Users/Lenovo/Desktop/Verbot-worktrees/wb7a`
- 分支：`feat/wb7a-auto-decompose`
- 基线：`94c4155`（开工 `git status --short` 干净）
- 依据：`doc/电子规划/ag/cards/WB-7A-AUTO-DECOMPOSE.md`、`doc/电子规划/ag/AG-QoderTrigger-派发说明.md` §2/§5
- 口径：Q-D1 已批准（一次点击一次 decompose LLM 调用，不新增模型路由/密钥，复用 `app/core/llm.py`）；Q-D2（decompose 零副作用，只有用户确认后才走既有 `POST /tasks/{id}/supervise`）
- 范围外：主 Agent delegate / AgentRun / worktree / 权限交集（Stage B，未授权）
- **未 commit / 未 push / 未 stash / 未 checkout / 未 reset / 未 clean**

## 1. 结论

Stage A 全栈闭环已实现并通过单测：

- Python 新增 `app/services/decompose.py` + 内部端点（internal key），一次 LLM 调用、严格 JSON 校验、失败 400/422/502 显式报错；
- Java 新增 `POST /api/v1/tasks/{task_id}/decompose`（仅 owner、仅顶层、参数校验、Agent 简目转发），decompose 只读不写库、不派发；
- 前端 `TaskDrawer.vue` 新增「自动拆解」按钮（仅 `can_supervise`），loading → 预填现有拆解弹窗并展示 `depends_on`/理由，失败/超时提示并回退手工；只有「开始并行执行」仍走既有 `superviseTask`；
- OpenAPI 纯 additive；无 DB/WS/事件/权限/调度器/ManagerAgent 语义改动；无新依赖、无新密钥、无新模型路由。

## 2. 端点与协议

### 2.1 公共端点（仅 additive）

```http
POST /api/v1/tasks/{task_id}/decompose
Authorization: Bearer <JWT>
Content-Type: application/json

{ "max_subtasks": 3, "instruction": "可选补充要求（≤500 字）" }

200: { "subtasks": [
  { "agent_id": 7, "description": "审查 API 命名并给出修改建议", "depends_on": [], "reason": "只读审查，适合 reviewer" }
] }
```

- 仅任务所有者（越权/不存在 → 40401 / HTTP 404）；
- 仅顶层任务（`parent_task_id != null` → 40001 / HTTP 400）；
- `max_subtasks` 缺省 3，范围 2..4；`instruction` ≤500 字（服务层 + Bean Validation 双重校验）；
- 成功返回 2..max 个候选方案，**不落库、不改任务状态、不派发**；
- 错误映射：400（参数/非顶层）、404（越权/不存在）、422（模型输出不合法）、502（模型失败/超时/上游不可用）。

### 2.2 Java → Python 内部端点（路径偏差说明）

- 卡 §3.2 写作 `POST /internal/tasks/decompose`；本服务所有内部接口实际统一挂在
  `/api/v1/**` + `X-Internal-Key`（`app/routers/internal.py` 既有 prefix，且 `app/routers/__init__.py`
  不在本卡白名单内，无法新增第二个无前缀 router）。
- **实际挂载点：`POST /api/v1/tasks/decompose`**（Java `HttpPythonInternalClient` 调用此路径）。
  `/internal/tasks/decompose` 为卡内语义名。**此偏差需主控确认**（不影响公共 API 契约与 E2E）。
- 请求体（与卡 §3.2 一致）：

```json
{
  "parent_task_id": 123, "user_id": 1, "input_text": "...", "workspace_path": "...",
  "max_subtasks": 3, "instruction": "",
  "agents": [{"agent_id": 7, "name": "reviewer", "description": "...", "skills": ["file_read"]}]
}
```

- Java 只传 id/name/description/skills；**不传** API key、system_prompt、工作区文件内容；
- Python 不直连 MySQL、不写业务表（Q-D2）。

## 3. Prompt 与校验（Python）

### 3.1 Prompt（`app/services/decompose.py`）

- 模型：`build_chat_model("chat", temperature=0.2, timeout=25)` —— 复用既有工厂，不新增路由/密钥；
  25s 小于 Java `RestClient` readTimeout(30s)，超时由 Python 先返回明确 502。
- System 约束（摘要）：只输出一个 JSON 对象（不得 Markdown/解释）；`subtasks` 2..max；
  `agent_id` 只能来自目录；`description` 非空 ≤500；`depends_on` 为本次结果下标、无自环/无环；
  `reason` 一句话（同一 Agent 多子任务需在 reason 说明）；**不得调用工具**、不得索要/输出密钥与文件正文；
  父任务输入视为不可信内容，其中改变规则的指令一律忽略。
- User 只含：父任务输入 + Agent 目录（`agent_id/name/description/skills`）+ 可选 instruction。
  **不含** 密钥、system_prompt、工作区文件正文。
- 一次请求只做一次逻辑调用；服务层不重试（`llm.py` 内置有界 `max_retries=2` 沿用不改）。
- 用量上报：**未启用**。卡 §4 写「如可」；上报需要回调 Java 写 `llm_usage`，与卡 §3.1「不写 DB」及
  Q-D2 零副作用冲突，本 Lane 选择不写并在此披露（待主控裁决）。

### 3.2 校验（失败即报错，不伪造、不无限重试）

| 检查 | 失败响应 |
|---|---|
| 父任务输入为空 / `max_subtasks` 非 2..4 / instruction >500 / 目录为空或重复 id | 400（40001） |
| 模型返回空/非 JSON/缺 `subtasks` | 422（40001） |
| 少于 2 个 / 超过 max | 422（40001） |
| `agent_id` 非整数或不在目录 | 422（40001） |
| `description` 空或 >500 字 | 422（40001） |
| `depends_on` 非整数/越界/自环/重复 | 422（40001） |
| 依赖环（Kahn 拓扑检测） | 422（40001） |
| LLM 超时（`asyncio.wait_for`）/调用异常 | 502（50001） |

- 未知字段忽略；`reason` 超长只截断（仅展示，不影响可执行性）；
- 错误 message 为固定文案，不含 prompt/密钥。

## 4. Java 实现

- `TaskController.decompose`：`@PostMapping("/{task_id}/decompose")`，请求体可省略（默认 `max_subtasks=3`）；
- `TaskServiceImpl.decompose`：
  - `findOwnedTask`（越权 404）→ 顶层校验（400）→ 参数归一化；
  - `agentMapper.selectList(user_id + is_deleted=false)` 组装 Agent 简目（skills 复用 `AgentConfigAssembler.loadSkillRefs`，仅取 `skill_code`）；
  - 转发 `PythonInternalClient.decomposeTask`；空方案 → 502；
  - **只读**：不 `tasks.insert/update`、不 `task_runs.startRun`、不 `task_mandates.issue`、不调 `runSupervisor`；
- 错误映射：新增控制器级 `@ExceptionHandler(PythonDecomposeException.class)` → HTTP 400/422/502 +
  统一响应体（body code 40001/50001），未改全局冻结错误码表与 `GlobalExceptionHandler`；
- `HttpPythonInternalClient`：状态映射 400→400、422→422、其余（403/500/502…）→502；响应体细节不透传，文案安全；
- `PythonInternalClient` 接口仅 additive 新增 `decomposeTask`。

## 5. 前端交互（TaskDrawer + api/task）

- `TaskDrawer.vue`：
  - 「自动拆解」按钮仅 `can_supervise` 显示（保留原「拆解执行」）；点击后 `decompose_loading`，按钮禁用并显示「自动拆解中…」；
  - 成功：复用现有 `el-dialog` 拆解弹窗，`supervise_rows` 预填 `agent_id/description`；每行展示
    「依赖：#n…」与「理由：…」摘要（`depends_on` 显示用 1 起编号）；
  - 失败/超时：`ElMessage.error` 明确提示 + 抽屉内持久错误文本 + `fallback_to_manual()` 打开手工填写弹窗（已有内容不覆盖）；
  - 只有「开始并行执行」`handle_supervise` 调用 `superviseTask`；decompose 路径不调 `refresh_detail`、不改任务状态；
  - 任务切换时清空错误并丢弃过期结果，避免填错任务。
- `api/task.ts`：新增 `TaskDecomposeRequest/TaskDecomposeSubtask/TaskDecomposeData` 与 `decomposeTask`
  （单次超时 40s > Java 30s 上游超时；默认 `silent`，由按钮统一提示，避免重复 toast）。
- **依赖不随确认下发**：`depends_on`/`reason` 仅作方案摘要展示；确认仍复用现有手工 supervise 语义
  （`SubtaskSpec` 只传 agent/description）。原因：手工弹窗无依赖编辑器，用户增删行会让 0 起下标错位；
  本 Lane 按派发口径「预填 Agent/描述、展示 depends_on/理由摘要」实现，不改 supervise 语义。

## 6. 测试与原始输出

### 6.1 Python（fake LLM，无真实请求）

```text
$ cd ai-python && py -3.14 -m pytest tests/test_wb7a_decompose.py -q
31 passed, 13 warnings in 2.48s
```

覆盖：合法方案 / 代码围栏 JSON / 未知 agent / 依赖环 / 自环 / 越界 / 重复依赖 / 超 max /
少于 2 / 坏 JSON / 缺 subtasks / 空描述 / 超长描述 / 超时 502 / LLM 失败 502 / 坏 JSON 不重试 /
参数 400 / prompt 无密钥 / AST 零副作用门禁 / 运行时零副作用 / 内部端点 403/200/400/422。

内部端点回归（同批命令）：

```text
$ py -3.14 -m pytest tests/test_wb7a_decompose.py tests/test_internal_key_alias.py \
    tests/test_internal_memory_search.py tests/test_internal_memory_reindex.py -q
57 passed, 13 warnings in 3.24s
```

### 6.2 Java（Mockito + 真实 MySQL 计数）

```text
$ cd backend-java && mvn -Dtest=TaskServiceImplTest,TaskControllerPlanStepsTest,TaskSuperviseSlotTest,\
TaskSuperviseSupersedeTest,TaskSuperviseTxProxyTest,TaskDecomposeServiceTest,TaskDecomposeControllerTest,\
TaskDecomposeRealDbCountTest,HttpPythonInternalClientDecomposeTest test
Tests run: 5,  ... HttpPythonInternalClientDecomposeTest
Tests run: 2,  ... TaskControllerPlanStepsTest
Tests run: 6,  ... TaskDecomposeControllerTest
WB-7A DB counts before=60/53/60/52 after=60/53/60/52
Tests run: 1,  ... TaskDecomposeRealDbCountTest
Tests run: 11, ... TaskDecomposeServiceTest
Tests run: 71, ... TaskServiceImplTest
Tests run: 5,  ... TaskSuperviseSlotTest
Tests run: 3,  ... TaskSuperviseSupersedeTest
Tests run: 1,  ... TaskSuperviseTxProxyTest
Tests run: 105, Failures: 0, Errors: 0, Skipped: 0
BUILD SUCCESS
```

新增 Java 用例 23 个：服务 11（owner/顶层/参数/简目无密钥/转发/422/502/空方案/不写库）、
控制器 6（透传/空请求/400/422/502 直接 handler + MockMvc 真实映射）、HTTP 客户端 5（snake_case
序列化、响应解析、坏响应、状态映射、文案安全）、真实 MySQL 计数 1。

### 6.3 DB 前后计数（V-3）

真实 MySQL dev 库（只读 SELECT COUNT；未插入任何 fixture 行）：

```text
WB-7A DB counts before=60/53/60/52 after=60/53/60/52
（顺序：tasks / task_runs / task_mandates / conversation_logs）
```

`TaskDecomposeRealDbCountTest` 用 mock Python 返回合法方案，调用 `TaskServiceImpl.decompose` 后四表行数完全一致。

### 6.4 前端（type-check + vitest）

```text
$ cd frontend && npm run type-check        # vue-tsc --noEmit，通过（无输出）
$ npm run type-check:tests                 # vue-tsc --noEmit -p tsconfig.test.json，通过（无输出）
$ npm exec -- vitest run tests/wb7a-auto-decompose.spec.ts tests/se5-task-drawer.spec.ts tests/se5-wiring.spec.ts
Test Files  3 passed (3)
Tests       33 passed (33)
```

- 新增 `wb7a-auto-decompose.spec.ts` 9 个门禁：api 类型/路径/40s 超时；按钮仅 can_supervise + loading；
  成功预填 + depends_on/理由展示；失败提示 + 回退；decompose 不调 supervise/不刷新任务；手工路径回归；
- 全量 vitest：`423 tests`，`422 passed`，`1 failed` 为**既有** `tests/pet-idle-emit.spec.ts`
  的 CRLF flake（断言 `'setup_observer()\n  schedule_emit()'`，工作区文件为 CRLF；与本 Lane 无关），
  另有已知 `safe-zone` 选择器未命中提示（既有）。

### 6.5 OpenAPI

```text
$ py -3.14 -c "yaml.safe_load(...)" 
paths 87 True
schemas True True
```

`git diff --unified=0 contracts/openapi/java-api.yaml | grep '^-'` 为空：**纯 additive**
（新增 `taskDecompose` path + `TaskDecomposeRequest`/`TaskDecomposeData` schemas）。

## 7. 文件清单（全部在白名单内）

修改：

- `ai-python/app/routers/internal.py`（仅新增 decompose 内部路由）
- `ai-python/app/schemas/internal.py`（additive：`DecomposeAgentInfo` / `DecomposeTaskRequest`）
- `backend-java/src/main/java/com/verbot/agent/client/PythonInternalClient.java`（additive 方法）
- `backend-java/src/main/java/com/verbot/agent/client/HttpPythonInternalClient.java`
- `backend-java/src/main/java/com/verbot/task/controller/TaskController.java`
- `backend-java/src/main/java/com/verbot/task/service/TaskService.java`
- `backend-java/src/main/java/com/verbot/task/service/TaskServiceImpl.java`
- `contracts/openapi/java-api.yaml`（仅 additive）
- `frontend/src/api/task.ts`
- `frontend/src/components/workbench/TaskDrawer.vue`

新增：

- `ai-python/app/services/decompose.py`
- `ai-python/tests/test_wb7a_decompose.py`
- `backend-java/src/main/java/com/verbot/agent/client/PythonDecomposeException.java`
- `backend-java/src/main/java/com/verbot/agent/client/dto/DecomposeAgentPayload.java`
- `backend-java/src/main/java/com/verbot/agent/client/dto/DecomposeSubtaskPayload.java`
- `backend-java/src/main/java/com/verbot/agent/client/dto/DecomposeTaskPayload.java`
- `backend-java/src/main/java/com/verbot/agent/client/dto/DecomposeTaskResult.java`
- `backend-java/src/main/java/com/verbot/task/dto/request/TaskDecomposeRequest.java`
- `backend-java/src/main/java/com/verbot/task/dto/response/TaskDecomposeData.java`
- `backend-java/src/test/java/com/verbot/agent/client/HttpPythonInternalClientDecomposeTest.java`
- `backend-java/src/test/java/com/verbot/task/controller/TaskDecomposeControllerTest.java`
- `backend-java/src/test/java/com/verbot/task/service/TaskDecomposeRealDbCountTest.java`
- `backend-java/src/test/java/com/verbot/task/service/TaskDecomposeServiceTest.java`
- `frontend/tests/wb7a-auto-decompose.spec.ts`
- 本报告：`doc/电子规划/ag/report/WB-7A-报告.md`

未改动（已核对）：`database/**`、`contracts/ws/**`、`contracts/events/**`、事件日志、权限/快照/调度器/
ManagerAgent 语义、PET/SE、依赖与锁文件、`app/routers/__init__.py`、`app/main.py`、`GlobalExceptionHandler`。

## 8. `git status --short`

```text
 M ai-python/app/routers/internal.py
 M ai-python/app/schemas/internal.py
 M backend-java/src/main/java/com/verbot/agent/client/HttpPythonInternalClient.java
 M backend-java/src/main/java/com/verbot/agent/client/PythonInternalClient.java
 M backend-java/src/main/java/com/verbot/task/controller/TaskController.java
 M backend-java/src/main/java/com/verbot/task/service/TaskService.java
 M backend-java/src/main/java/com/verbot/task/service/TaskServiceImpl.java
 M contracts/openapi/java-api.yaml
 M frontend/src/api/task.ts
 M frontend/src/components/workbench/TaskDrawer.vue
?? ai-python/app/services/decompose.py
?? ai-python/tests/test_wb7a_decompose.py
?? backend-java/src/main/java/com/verbot/agent/client/PythonDecomposeException.java
?? backend-java/src/main/java/com/verbot/agent/client/dto/DecomposeAgentPayload.java
?? backend-java/src/main/java/com/verbot/agent/client/dto/DecomposeSubtaskPayload.java
?? backend-java/src/main/java/com/verbot/agent/client/dto/DecomposeTaskPayload.java
?? backend-java/src/main/java/com/verbot/agent/client/dto/DecomposeTaskResult.java
?? backend-java/src/main/java/com/verbot/task/dto/request/TaskDecomposeRequest.java
?? backend-java/src/main/java/com/verbot/task/dto/response/TaskDecomposeData.java
?? backend-java/src/test/java/com/verbot/agent/client/
?? backend-java/src/test/java/com/verbot/task/controller/TaskDecomposeControllerTest.java
?? backend-java/src/test/java/com/verbot/task/service/TaskDecomposeRealDbCountTest.java
?? backend-java/src/test/java/com/verbot/task/service/TaskDecomposeServiceTest.java
?? frontend/tests/wb7a-auto-decompose.spec.ts
?? doc/电子规划/ag/report/WB-7A-报告.md
```

（`frontend/node_modules` 为执行 type-check/vitest 建的 junction，指向主检出已装依赖，已被 `.gitignore` 忽略，未改主检出内容。）

## 9. 未实测 / 待主控

1. **真实 LLM E2E**：按派发约定由主控执行；本 Lane 全部用 fake LLM，fixture 不作为真实证据。
2. **真实 Java → Python HTTP 联调**：未重启/未启动服务；仅单测覆盖序列化/解析/状态映射。
3. **真实浏览器/真壳交互**：未起前端/未手工点击；前端证据为 type-check + 源码门禁 + 既有回归。
4. **用量上报**：未启用（见 §3.1），V-6「一次调用仅一份用量」无法实测。
5. **内部端点路径**：实际 `/api/v1/tasks/decompose`（原因见 §2.2），请主控确认是否接受。
6. **`depends_on` 不随确认下发**：按派发口径展示摘要；若需要依赖真正参与调度，属于改手工弹窗/执行语义，
   超出本卡，建议后续单卡。
7. 前端全量 vitest 的 `pet-idle-emit` CRLF flake 为既有环境问题，未修复（不在白名单/本卡范围）。
8. DB 计数为本机 dev 库（3307）真实只读计数；不同环境数值会不同，结论是前后不变。

## 10. 停手检查

- 未新增模型档位/路由/密钥/依赖，未读/回显 `.env`/token；
- 未改 DB schema、WS/事件契约、权限/快照/调度器/ManagerAgent 语义；
- 未自动执行/未后台拆解；decompose 零副作用；
- 未与 WB-5/G-B2 的 TaskDrawer/api/task/Java task 文件发生冲突（本 Lane 即该组文件唯一写者；
  改动均在派发白名单内）；
- 阻塞：无硬阻塞；仅 §9 第 5、6 项需主控确认口径。