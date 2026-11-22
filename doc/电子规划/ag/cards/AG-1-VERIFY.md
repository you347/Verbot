# AG-1 · 写后校验接线与完成门禁（Wave A · 实现）

- 依据：`doc/电子规划/se/design/SE-写后校验与产品评测.md` §3（hook 规格）、`doc/电子规划/se/G3-产品验收清单.md` P4/P7、对标报告 §4.2.7。
- 定位：把已有 `verify.py` 纯核心从“可调用”变成“**任务完成必须经过**”的硬门禁；解决“工具自报 success ≠ 副作用真的发生”。
- 前置：AG-0 基线必须包含 `ai-python/app/core/verify.py`、`tests/test_verify.py`；工作树干净。
- 本卡是 Wave A **唯一允许修改 `orchestrator.py`** 的 Lane。

## 0. 现状（只读核对）

- `verify.py`：`ToolOutcome` / `VerificationSpec(mode=read_only|write|external)` / `ProbeResult` / `verify_side_effect` / `decide_completion` / `register_policy`；已有 10 例单测（工作树）。
- `product_eval.py`：指标/门禁纯核心（本卡不接线，避免范围膨胀）。
- `orchestrator.py`：工具执行在 `_call_llm_for_reply` 的 ReAct 循环内（`result = await handler(...)` 后）；任务收口在 `execute_node` → `persist_node` → `notify_node`。定位按符号名，不按旧行号。
- G3 设计已明确：写/外部动作必须有只读探针；无探针→`unverified`，不得标记完成；失败走既有 `error_message`，不新增任务状态/WS/DB 字段。

## 1. 目标 / 非目标

### 目标

1. 为写/外部工具建立 **VerificationSpec 策略表**与**真实只读探针**（至少 file_write + Kwey 写；DayMind 有读接口就接，没有就标 unverified）。
2. 在 ReAct 每次工具结果之后执行 `verify_side_effect`，把结果记入内部 trace/state；不改变工具原有 `ToolResult`。
3. 任务收口前执行 `decide_completion`；**任一 failed/unverified → 任务不得 done、不得发 task_done、不得演 success**；走既有 error 路径 + 可操作错误文案。
4. 负例测试：工具自报成功但探针失败/缺失 → 被拦截；探针 pass → 正常 done。
5. 不改任务状态枚举、WS 事件字段、DB schema、工具 JSON schema。

### 非目标

- 不接 `product_eval.py`（评测集/看板留给 Wave B/AG-6）。
- 不做 UI 校验标记（需要 additive metadata，走 G-A2/AG-ARCH）。
- 不给 exec 工具伪造通用探针；exec 的完成口径见 §6 决策。
- 不改 `registry.py` 的工具清单/描述。

## 2. 可写白名单

| 文件 | 权限 |
|---|---|
| `ai-python/app/core/verify.py` | 可补充（保持现有 API 兼容；不得删既有函数） |
| `ai-python/app/core/verify_policies.py` | **新建**：策略表/工具分类 |
| `ai-python/app/core/verify_probes.py` | **新建**：只读探针 |
| `ai-python/app/core/orchestrator.py` | **仅** verify hook / state 字段 / 收口守卫；不重构其他逻辑 |
| `ai-python/tests/test_verify.py` | 可补充（保留原 10 例） |
| `ai-python/tests/test_verify_integration.py` | **新建**：ReAct/收口集成测试 |
| `doc/电子规划/ag/report/AG-1-报告.md` | **新建** |

## 3. 禁止

- 改 `contracts/**`、`database/**`、WS 事件、任务状态枚举、前端、`registry.py`、`config.py`、PET/SE 链。
- 用 `mock` 代替真实探针；把“探针无法确认”当成功；把 exec 默认放行。
- 读取/回显密钥/token；重启服务；起真壳；commit/push/stash/checkout/reset/clean。
- 新增第三方依赖/LLM 调用。

## 4. 动作

### 4.1 策略表（`verify_policies.py`）

按工具分类，建立不可静默覆盖的注册表（复用 `verify.register_policy` 或只读 dict + 自检）：

| 工具 | mode | 探针 |
|---|---|---|
| `file_write` | write | 回读目标文件：存在、字节数、sha256 前缀；路径必须在产出目录/允许根内 |
| `kwey_write` / `kwey_append` / `kwey_create` | external | 调用 Kwey `kwey.read` 回读 path；比对 content/hash/长度；只读、不重试写 |
| `daymind_create_task` / `daymind_update_task` / `daymind_delete_task` / `daymind_check_habit` | external | 若 DayMind 有只读查询接口则回读 id/状态；没有则标 `unverified` 并在报告披露 |
| `code_exec` / `shell_exec` | external | **无通用探针**；见 §6 决策；默认 `unverified`，禁止自动 done |
| 读类（file_read/file_search/web_search/web_scrape/system_monitor/kwey_search/kwey_read/daymind_query_schedule/daymind_due_reminders） | read_only | 跳过 |

要求：

- 启动/首次使用时做一次**写工具注册完整性自检**：写类工具未注册 → 明确 `unverified` 并告警；不得静默当成功。
- 探针返回 `ProbeResult(ok, evidence, reason)`；evidence 只放短字段（路径、bytes、sha256 前 12 位、状态），不放正文/token。
- 探针超时 ≤2s、只读、幂等；异常→`unverified`。

### 4.2 探针（`verify_probes.py`）

- `probe_file_write(path, expected_bytes/hash, allowed_roots)`：安全解析路径、只读回读、比对；拒绝越界/符号链接。
- `probe_kwey_note(path, expected_content/hash)`：调用现有 Kwey 读工具/客户端；只读；不得调用 write/append；失败→ProbeResult(false/unverified with reason)。
- `probe_daymind_*`：仅在存在只读查询接口时实现；否则显式返回 unverified 并记入报告。
- 所有探针不得读取 `.env`、token、密钥文件。

### 4.3 Orchestrator hook

1. 在 ReAct 工具结果处（`result = await handler(...)` 之后、步骤标记 done 之前）：
   - 归一化 `ToolOutcome`（`outcome_from_mapping` 或从 `ToolResult` 映射）；
   - 查策略；命中则构造探针并调用 `verify_side_effect`；
   - 把 `VerificationResult` 追加到本次任务的 `verifications` 列表；
   - 若 `blocks_completion`，本步 trace 标记校验失败/未确认（不改变工具原始返回），并记录 blocker 摘要；
   - 不在此处做第二次写操作。
2. 把 `verifications`/`verification_blockers` 从工具循环带回任务状态：
   - 在 `TaskGraphState` 增加内部键（TypedDict 字段；不是 WS/DB 契约）；
   - `execute_node` 返回该键；`persist_node`/`notify_node` 读取。
3. 收口守卫：
   - `persist_node`：若 `decide_completion(verifications).completed == false`，`final_status="error"`，`result_summary/error_message` 写 blockers + 可操作建议（重试/改计划/新建任务）；**不写成功摘要**。
   - `notify_node`：若 blockers 存在，**不发 task_done**、不播报“任务完成”；置 Agent 状态 error（或沿用失败路径）；PET 不演 success。
   - 现有 `budget_exceeded` 路径保持；两者同时存在时 error 优先，文案合并。
4. 若工具循环没有发生（如 chitchat），`verifications=[]`，`decide_completion` 应返回 completed（无写操作）；确认不误伤。

### 4.4 测试

- 单元：策略表覆盖所有写类工具；读类 skipped；缺探针 unverified；探针异常 unverified；文件/Kwey 探针真读写（临时文件/假 Kwey 客户端）。
- 集成（不调真实 LLM）：
  - 构造工具返回成功 + 探针失败 → 任务收口 error、无 task_done；
  - 探针成功 → done；
  - 探针缺失 → unverified、error；
  - 读类工具 → skipped、done；
  - exec 默认 unverified（按 §6 决策断言）；
  - 无写工具 → 不误伤。
- 保留 `test_verify.py` 原 10 例；新增测试不得依赖真实网络/服务。

## 5. 交付物

- 代码：`verify_policies.py`、`verify_probes.py`、`orchestrator.py` hook、测试。
- 报告：`doc/电子规划/ag/report/AG-1-报告.md`，含：
  - 策略表（工具→mode→探针）；
  - hook 位置（函数名/插入点/签名）；
  - 完成口径与失败文案；
  - 原始 pytest 输出（passed/skipped/失败）；
  - `git status --short` 与 whitelist diff；
  - 未实测/风险（尤其 exec、DayMind 探针）。

## 6. 必须先裁决的语义：exec 工具

`code_exec`/`shell_exec` 可以产生任意副作用，**没有通用只读探针**。本卡默认：

- 将 exec 标为 external，**无探针 → unverified → 不自动完成**；
- 若任务需要 exec，必须由主控/产品裁决：①要求任务显式提供验证命令；②exec 结果只作为中间步骤、任务最终仍有可验证交付；③暂时允许 exec 跳过（会削弱假完成防线，不推荐）。

**到此决策未定 → AG-1 停手，贴策略表与影响面给主控；不得自行把 exec 默认放行。**

> **裁决（2026-11-22，用户）**：选择「**默认阻断（最安全）**」→ exec 不注册探针、任务不判完成；若未来放开，需先给“任务显式验证命令/可验证交付”的产品方案。

## 7. 验收（V-1 ~ V-7）

| # | 判据 | 证据 |
|---|---|---|
| V-1 | 原 verify 纯核心测试全绿（≥10 例） | pytest 原始输出 |
| V-2 | 策略表覆盖所有写/外部工具，读类 skipped | 单测矩阵输出 |
| V-3 | 工具成功+探针失败/缺失 → 任务不 done、无 task_done、error 文案含 blocker | 集成测试断言 + 原始输出 |
| V-4 | 探针成功 → done；无写工具不误伤 | 集成测试 |
| V-5 | 负例：工具谎报成功被拦截（至少 file_write + Kwey + exec 三例） | 测试用例清单 + 输出 |
| V-6 | 零契约/状态/WS/DB/工具 schema 改动；diff 只在白名单 | `git diff --stat` + `git status --short` |
| V-7 | 未实测/风险披露：DayMind 探针、exec 口径、真实 Kwey/DayMind 未在单测中调用 | 报告 §未实测 |

## 8. 停手/上报

- AG-0 未完成/verify.py 不在基线 → 停。
- 写类工具缺只读探针且无法给出 unverified 语义 → 停。
- exec 完成口径未裁决 → 停（§6）。
- 需要改状态枚举/WS/DB/契约/registry/config → 停，交 G-A2。
- 需要真实 Kwey/DayMind token/服务才能跑测试 → 停止真实调用，改用 fake；不得读 token。
- 验收不可测/章节缺失 → 补齐。
---

## 9. 主控接管记录（2026-11-22）

- 用户裁决：**接管并补完**（在本工作区直接接管，不按 AG-0 的 worktree 路径）。
- **已交付（第一批）**：`verify_policies.py`（file_write 回读）+ orchestrator 工具结果校验降级 + **任务级完成闸**（execute 汇总 blockers → persist error → notify 抑制 task_done / PET fail / TTS error）+ 集成测试 4 例 + 旧夹具修复；全量 pytest 1098 passed / 33 skipped。
- **第二批（同日补完）**：
  - exec 口径**已裁决**：用户选择「默认阻断（最安全）」→ `code_exec`/`shell_exec` 未注册 → `unverified` → 不判完成；
  - 已交付 `verify_probes.py`（file_write/Kwey/DayMind 只读回查）、`verify_policies.py` 9 策略 + `TOOL_MODES` 20 工具分类 + 未注册写/外部兜底 + 缺口自检、`verify.py` 异步探针（2s 超时）、orchestrator hook 改 async；
  - 测试：定向 **40 passed**；全量 **1149 passed / 34 skipped**；真后端 file_write 正例任务 **10714171280 done**，文件 16 字节回读一致；
  - **仍未交付**：真实后端「工具谎报成功」负例（生产工具无构造面；集成测试 fake 覆盖）、真实 Kwey/DayMind 服务回读、评测集/live 指标。
- 详见 `doc/电子规划/ag/report/AG-1-报告.md` 与 `doc/电子规划/se/report/SE-VERIFY-EVAL-报告.md` §8/§9。
