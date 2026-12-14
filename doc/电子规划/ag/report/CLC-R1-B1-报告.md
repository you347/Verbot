# CLC-R1 / R1-B1 工具账本读取与水合核心：执行报告

- 日期：2026-12-02
- 分支：`clc-r1/l1-ledger`
- 基线：`eb119d3`
- 工作目录：`C:\Users\Lenovo\Desktop\Verbot\.worktrees\r1b1`
- 范围：Java 账本只读 GET + Python 水合客户端 + 只读工具模块（**未注册、未接 orchestrator**）
- 纪律：未 commit / push / git add / merge / rebase；未修改 `contracts/**`、`database/**`、`orchestrator.py`、`config.py`、`registry.py`、`compression.py`。

## 1. 交付内容

### 1.1 Java 只读读取接口

| 文件 | 变更 |
|---|---|
| `backend-java/src/main/java/com/verbot/callback/controller/CallbackController.java` | 新增 `GET /api/v1/callback/tasks/{task_id}/tool-results/{result_id}`，`user_id` 必填，`offset` 默认 0，`max_chars` 默认 8000 |
| `backend-java/src/main/java/com/verbot/callback/service/CallbackService.java` | 新增 `readToolResult(...)` 契约方法 |
| `backend-java/src/main/java/com/verbot/callback/service/CallbackServiceImpl.java` | 实现归属校验、切片、`next_offset/total_chars/has_more/sha256/ledger_truncated/source_truncated`、只读日志；新增 `sliceBounds` 代理对边界处理与 `invalidParam` |
| `backend-java/src/main/java/com/verbot/callback/dto/CallbackToolResultReadData.java` | 新建响应 DTO；类级 `@JsonInclude(ALWAYS)` 保证 `next_offset` / `sha256` 显式 null |

实现要点：

- 先查 `tasks`：不存在、`is_deleted=1`、`user_id` 不匹配 → 统一 `404`（40401），不枚举；
- 再按 `tool_result_events.id = result_id AND task_id = task_id` 查行，跨任务行在 SQL 条件上即查不到 → `404`；
- `offset >= 0`、`max_chars` 1～12000；越界 → `400`（40001）；
- `content_slice` 按 UTF-16 字符边界截取，不按字节；切点落在代理对时调整边界，保证不劈开 emoji 且分页可推进；
- `total_chars` 为落库 `content` 的字符数；行本身被入账上限截断时 `ledger_truncated=true`；
- 读取路径不写 `task_events` / `tool_result_events` / `tasks`，日志只记 `task_id/result_id/offset/max_chars/长度`，不记正文。

### 1.2 Python 水合模块

| 文件 | 内容 |
|---|---|
| `ai-python/app/context/ledger.py`（新建） | `LedgerRef` / `LedgerSlice`、`parse_ledger_refs`、`read_tool_result`、`ToolLedgerInvalidRequest` / `ToolLedgerUnavailable`；Java 只读客户端放在本文件内（未新建 `app/services` 文件） |
| `ai-python/app/tools/ledger_tools.py`（新建） | `tool_result_read` handler、模型参数 schema、`MAX_READS_PER_RUN=8`、UNTRUSTED 边界与来源信任级别 |
| `ai-python/tests/test_context_ledger.py`（新建） | 22 个定向用例 |

实现要点：

- 解析复用 `tool_result_events#\d+` 语义，但**不导入 orchestrator**；按出现顺序去重，跳过非法 id（<=0）；
- 客户端仅 GET；最多 2 次尝试（1 首发 + 1 重试），退避 0.2s；只重试网络超时/异常与 5xx，400/401/404 立即失败；
- 失败抛 `ToolLedgerUnavailable`，不返回空串/空成功；响应 `result_id/task_id` 与请求不一致时也拒绝；
- handler 签名只含注入参数 `task_id/user_id/run_id` 与模型参数 `ledger_id/offset/max_chars`，无 `**kwargs`；模型 schema 不暴露任务上下文；
- 每次新请求、不缓存正文；预算按 `(task_id,user_id,run_id)` 进程内计数，每 run 最多 8 次，超限不再请求 Java；
- 成功内容加 `<<<VERBOT_UNTRUSTED_DATA_BEGIN trust="...">>>` 边界；`web_search/web_scrape/web_*` 来源按 `external`，其余按 `workspace`；正文内伪造边界被中性化；
- 未注册工具、未改折叠/压缩、未接 orchestrator。

## 2. 测试与证据

### 2.1 新增 Java 定向测试

命令（工作目录 `backend-java`）：

```powershell
mvn -B "-Dtest=CallbackToolResultReadTest,CallbackToolResultReadControllerTest" test
```

- 退出码：0
- 结果：`Tests run: 18, Failures: 0, Errors: 0, Skipped: 0`（service 11 + controller 7）
- 覆盖：
  - service：正常切片、连续分片拼回全文（中文 + emoji 无丢失/重复）、offset 越界、空 content、user 越权 404、任务缺失/软删 404、跨任务行 404、截断标记、参数边界 40001、默认 8000/上限 12000、只读无写入；
  - controller：snake_case 响应形状、`next_offset` 显式 null、404/400/401 HTTP 状态、缺少 `user_id` 400、默认参数转发、`created_at` 可序列化。
- 首次运行失败 1 例：测试夹具 `row()` 对 `content=null` 调用 `length()`（NPE），修正夹具后通过；**不是实现缺陷**。

### 2.2 Java callback 回归

```powershell
mvn -B "-Dtest=Callback*Test,ToolResult*Test,ClarifyLogServiceTest,PlanProgressCallbackServiceTest" test
```

- 退出码：0
- 结果：`Tests run: 141, Failures: 0, Errors: 0, Skipped: 23`，`BUILD SUCCESS`
- 23 个 SKIP 主要来自 `ToolResultLedgerRealDbTest`（13）与依赖真实 MySQL 的既有 Assumption 用例；本环境未提供 dev MySQL。

### 2.3 新增 Python 定向测试

命令（工作目录 `ai-python`）：

```powershell
py -3.14 -m pytest tests/test_context_ledger.py -v
```

- 退出码：0
- 结果：`22 passed`
- 覆盖：解析多 ref/重复/无 ref/非法 id；成功读取与请求参数/密钥头；日志不含正文；本地参数非法不发请求；5xx 重试后成功；5xx 耗尽抛错；网络异常耗尽抛错；404/400 不重试且不吞；跨任务响应拒绝；非 JSON/缺 data 拒绝；handler 签名与注入过滤；缺上下文 fail-closed；成功 workspace 边界；web 来源 external；伪造边界中性化；500/404 返回失败而非空成功；非法模型参数不发请求；每 run 8 次预算；跨任务不缓存内容。

说明：指定的 `C:\Users\Lenovo\Desktop\Verbot\.venv\Scripts\python.exe` 未安装 pytest（`No module named pytest`），改用任务允许的 `py -3.14`（pytest 9.2.0）执行。

### 2.4 Python 相邻回归

```powershell
py -3.14 -m pytest tests/test_tool_result_ledger.py tests/test_context_compression.py -q
```

- 退出码：0
- 结果：`31 passed`

## 3. 验收对照

| 验收项 | 结论 | 证据 |
|---|---|---|
| 分片读取内容与账本一致，无字符丢失/重复 | 通过（单元层面） | `read_twoSlicesCoverWholeContentWithoutLossOrDuplication` 拼回原文；Python 偏移/切片解析用例 |
| 越权 task/user 均 404 | 通过 | service 两个越权用例 + controller 404 用例；Java 查询条件含 `task_id`，任务归属先校验 |
| Python 失败不返回空成功 | 通过 | 500/网络/404/非 JSON 用例均 `ok=False` 或抛异常 |
| 工具不读取其他任务、不缓存跨任务内容 | 通过 | 注入参数签名测试、Java 归属校验、Python 双任务请求用例 |
| 定向 Java/Python 测试全绿 | 通过 | 18 passed；22 passed |
| 不注册工具 / 不改折叠压缩 / 不接 orchestrator | 通过 | 仅新增两个模块与对应测试，未改禁用文件 |

## 4. 未验证项与限制

1. **真实 MySQL 未执行**：读取 SQL 通过 MyBatis-Plus 条件与 Mockito 验证，未在隔离 MySQL 上执行；`ToolResultLedgerRealDbTest` 13 例在本次环境中 SKIP。真实库分页一致性留给 R1-D 隔离 E2E 或后续 Gate。
2. **真实 Python→Java HTTP 未联调**：Python 侧用 `httpx.MockTransport`，Java 侧用 standalone MockMvc，未启动 8082 做端到端请求。
3. **跨进程预算未共享**：`MAX_READS_PER_RUN=8` 是进程内计数；多 worker 下每个 worker 各有一份预算。W1 在工具包装层的外层计数应作为权威，本模块只做兜底。
4. **账本行截断的原始总长不可见**：`total_chars` 是落库 `content` 长度；`ledger_truncated=true` 能如实表达“已截断”，但契约未暴露原始 `char_count`，调用方无法得知截断前总长。未私改 W0 契约，作为契约缺口上报。
5. **`user_id` 不是经认证身份**：内部通道的信任锚仍是 `X-Internal-Key`；`user_id` 只用于绑定并校验 `tasks.user_id`，符合冻结设计。未改现有鉴权。
6. **端到端补账闭环未验证**：工具未注册、折叠/滑出/压缩文案未改、orchestrator 未接；这些由 W1 接线后验证。W1 接线时需确认外层工具包装不会用 `tool_result_read` 自身的 workspace 级别覆盖内层来源边界（本模块已在 `data.content` 内按来源工具加 `external/workspace` 边界）。

## 5. 上报条件核对

- 现有 callback 鉴权无法校验 `user_id`：未构成阻塞。冻结契约明确 `user_id` 由内部调用方传入并由 Java 校验任务归属，通道信任锚为 `X-Internal-Key`；本实现按此执行。
- 账本行 `content` 本身截断时无法如实表达：已用 `ledger_truncated=true` 表达“不是全文”；但原始 `char_count` 未进入契约（见未验证项 4），仅上报，不私改契约。
- 需要在 orchestrator 之外新增全局依赖：无。Python 客户端复用现有 `settings` 与 `app.core.http.internal_async_client`。
- 发现写入路径会静默丢行：未发现。既有写路径对重复投递回查已有行 id，超限截断有 `ledger_truncated` 与 `char_count` 留痕。

## 6. 关键文件清单

- `backend-java/src/main/java/com/verbot/callback/controller/CallbackController.java`
- `backend-java/src/main/java/com/verbot/callback/service/CallbackService.java`
- `backend-java/src/main/java/com/verbot/callback/service/CallbackServiceImpl.java`
- `backend-java/src/main/java/com/verbot/callback/dto/CallbackToolResultReadData.java`（新建）
- `backend-java/src/test/java/com/verbot/callback/service/CallbackToolResultReadTest.java`（新建）
- `backend-java/src/test/java/com/verbot/callback/controller/CallbackToolResultReadControllerTest.java`（新建）
- `ai-python/app/context/ledger.py`（新建）
- `ai-python/app/tools/ledger_tools.py`（新建）
- `ai-python/tests/test_context_ledger.py`（新建）
