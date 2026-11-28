# A3 真实性验证报告（2026-11-27）

> 审计员：A3（动态真实性验证）
> 基线：`doc/audit_2026-11-27/00-baseline.md`
> 证据目录：`.run/audit-2026-11-27/A3/`（原始 JSON / 探针脚本 / 产物文件 / 探针输出）
> 纪律：只读代码；动态写操作仅落在 `.run/audit-2026-11-27/A3/`；DB 临时行均带 `audit27-` 前缀并已清理；报告不含任何密钥值。
> 说明：本报告由「续跑分身」在 A3 三轮真任务与全部探针跑完后回收证据写成。**未重跑任何 LLM 任务、未重启服务、未改代码**。

---

## 0. 本轮实测梗概

| 项 | 内容 |
|---|---|
| 被测服务 | Python :8000（复用运行中实例，未重启）、MySQL :3307（复用） |
| 夹具 | `.run/audit-2026-11-27/A3/a3_harness.py`（临时 user 15 / api_key 21 / agent 93，workspace=`.../A3/ws`） |
| 真任务数 | 3 个（预算上限 3，已用尽）：`990027101` file_write、`990027201` office_docx_write、`990027301` file_read 缺失文件 |
| 入口 | `POST http://127.0.0.1:8000/api/v1/tasks/execute`（`X-Internal-Key`，来自 `.env`，未摘录） |
| 观测手段 | 轮询 MySQL（tasks / task_runs / task_steps / outputs / llm_usage / tool_result_events）+ 产物文件静态解析 |
| 补充探针（无 LLM） | WS 鉴权 4 例、Python 侧 workspace/mandate 校验、工具签名绑定、工具门禁、docx/txt 解析 |
| 清理 | `cleanup.py` 已执行：DB 删 3 任务 / 3 run / 3 step / 2 outputs / 6 llm_usage / 31 task_events / 22 callback_dedup / 3 notifications / 2 work_reports / 1 memory_vectors / 1 agent_memories / user+api_key+agent_config 各 1；Redis 删 13 键（`cleanup.json`） |
| 清理后果（如实标注） | 因临时行已删除，**报告成稿时无法再用 SQL 复核原行**；DB 侧证据以 `snap2.txt`（清理前快照）+ `cleanup.json`（删除行数）+ `run_*.json`（轮询记录）为准 |

三轮任务全部走真实 LLM（`qwen3.8-flash`，百炼 OpenAI 兼容），每次 2 次 LLM 调用（意图/规划 + ReAct），`llm_usage.is_estimated=0`。

---

## 1. 表1 声称能力 vs 实际状态

判定口径：**真** = 有端到端运行证据；**半真** = 代码在、但边界/默认值/覆盖范围使声称不成立或只在特定条件成立；**假** = 声称与实现/运行结果直接矛盾。

| # | 声称（出处） | 判定 | 证据 |
|---|---|---|---|
| 1 | 语音/文本任务可被 Agent 真实执行并落盘（README:3-6） | **真** | run_1：`990027101` `done`，5.1s，`file_write` 13ms，产出 `ws/audit27-a3-smoke.txt` 20 字节，内容逐字 `AUDIT27-A3-SMOKE-OK`；`outputs` id=29 同路径同大小 |
| 2 | Word 产出（README 技术栈 / office 工具） | **真** | run_2：`990027201` `done`，10.1s，`office_docx_write` 88ms，`audit27-a3.docx` 35317 字节；`unzip -l` 结构完整（含 `word/document.xml`），`unzip -p` 提取到两段文本 `Audit27 A3` / `audit27 docx smoke` |
| 3 | 写后回读校验（`result_summary` 自称"已通过回读校验（2 段，0 表）"） | **真（口径窄）** | `orchestrator.py:4581` 起 `verify_tool_result_async` 对 file_write/docx 做回读；run_2 的 summary 由真实回读得出（段落数 2 与 document.xml 一致）。xlsx/表格回读未实测 |
| 4 | LLM 用量计量与成本可观测（`llm_usage`） | **真** | `snap2.txt`：4 行用量，input/output token 与 duration_ms 齐全（627/84/1726ms、803/50/980ms、1060/116/1767ms、1308/60/1491ms），`is_estimated=0`；`cleanup.json` 显示 3 任务共 6 行（run_3 失败任务也记账 2 行） |
| 5 | 内置工具约 23~24 个、绑定后即可调用（`registry.py` / README） | **半真** | `registry.py` 实际 `ToolSpec(` 24 处；但其中 **10 个 handler 不接受 `workspace_path`**，而执行层无条件注入 → 一旦被模型选中必抛 `TypeError`（见 A3-02 与表3-P3）。可用集实际少 10 个 |
| 6 | 工具失败可被模型感知并纠错、不拖垮任务（ReAct 设计意图） | **假** | run_3：读缺失文件 → 任务 `status=error`、`error_message="ApiError: 资源不存在"`、`result_summary=null`，5.0s 终止；`file_tools.py:297` `resolve_safe_path(must_exist=True)` → `sandbox_guard.py:234` 抛 `ApiError`；ReAct 只兜 `PathNotAllowedError`（`orchestrator.py:4528`），`orchestrator.py:3823-3824` 明写「工具抛 ApiError **不吞**，向上冒泡」 |
| 7 | workspace 由服务端强校验（V2-A2 卡） | **半真** | Java 侧真强校验：`WorkspacePathGuard.java:96-113` 拒绝系统敏感根/链接/跨用户；**Python 侧只做形状校验**：运行时 `_validate_mandate` 对 `C:/Windows`、`C:/Users`、`C:/Users/Lenovo` 全部 **ACCEPTED**（`probe_guard2.out.txt`），代码 `orchestrator.py:323-381` 仅校验非空/绝对/存在/与 mandate 一致 |
| 8 | Mandate 授权真实有效、可撤销（错误文案"任务授权无效或已撤销"） | **假** | 运行时伪造 `mandate_id=987654321`（DB 中不存在）→ **ACCEPTED**（`probe_guard2.out.txt`）；`_validate_mandate` 只判 `mandate_id > 0`、`policy_version` 非空、`"*" not in tools`，**无 DB 查询、无撤销校验**（`orchestrator.py:340-360`） |
| 9 | WS 鉴权：ticket 一次性 + Origin 校验（V2-A6） | **真** | `probe_ws.out.txt`：no-ticket / fake-token / fake-ticket / evil-origin 四类连接全部 `HTTP 403` 拒绝；实现见 `ws.py:9-43, 304-322` |
| 10 | WS 断线事件可靠（序号 + 重放） | **半真** | 序号有：`ws.py:28-31` 按用户重排 `seq`；**重放没有**：`ws.py` 全文 grep `backlog/buffer/replay/resume` 零命中 → 断线期间事件仍丢，只能靠 seq 发现缺口 |
| 11 | 任务状态实时可见（running → done） | **半真** | `POST` 立即返回 `status=running`（18~25ms）；但 run_2 轮询在 t=5.0s 时 DB `tasks.status` 仍为 `created`，而同刻 `task_steps=1, outputs=1, llm_usage=2` 已完成 → DB 侧状态机滞后于真实进度，前端若读库会显示"未开始" |
| 12 | 文档与实现一致（README 阶段/表数/模块数） | **假** | `README.md:55` 称 `schema.sql（17 张表）`，实际 `grep -c "CREATE TABLE" database/schema.sql = 35`；`README.md:51` 称「13 个业务模块」，实际 `com/verbot/` 下 **24** 个包；`README.md:5` 称 P4，`app/main.py:47` `PROJECT_PHASE = "P0"` |
| 13 | 工具/网页结果 untrusted 隔离（上一轮 #3 声称修复方向） | **假（默认关闭）** | `app/context/compose.py:474-478` 已实现 `<<<VERBOT_UNTRUSTED_DATA_BEGIN>>>` 包裹，但开关 `config.py:283 ag_context_enabled: bool = False`；运行时 `settings` 无 `ag_untrusted_isolation_enabled`（`probe_guard2.out.txt`），ReAct 的 `ToolMessage` 路径不经 compose |
| 14 | 记忆抽取可用且安全 | **半真** | 运行时 `memory_extraction_enabled=True`、embedding=True（`probe_guard2.out.txt`）；但 `memory.py` 全文件 grep `sensitive/redact/pii/敏感` **零命中** → 无敏感过滤（复用 A2-04 结论，本轮独立复核成立） |
| 15 | 工具结果全量入账 `tool_result_events`（P6/A1） | **半真** | run_1（20 字节结果）`tool_result_events=0`；run_2（docx 结果 35317 字节）`tool_result_events=1`。实现只在「结果折叠/截断」时回调入账原文（`orchestrator.py:5284` 注释「折叠前完整正文入账」）→ 小结果不留账，事件覆盖不一致 |

> 备注（非缺陷）：`ws/.audit27-a3.docx.lock` 零字节文件是设计行为——`app/office/_common.py:78-96` 明写「锁文件持久保留避免竞态删除」。
> 备注（体积）：docx 压缩包 35317 字节；解压后正文 `word/document.xml` 仅 1685 字节，而 `styles.xml` + `stylesWithEffects.xml` 合计约 787KB → 产物体积主要是 python-docx 默认模板样式，不是内容。

---

## 2. 表2 假实现 / 演示代码 / 断链清单

| # | 文件:行号 | 问题 | 影响 | 修复难度 |
|---|---|---|---|---|
| 1 | `app/core/orchestrator.py:2903-2912` | 执行层无条件 `injected={"workspace_path":…}` 后 `handler(**tool_args, **injected)`，不做签名适配 | 与 #2 共同构成 10 工具死路径 | 易（按 `inspect.signature` 过滤注入键） |
| 2 | `app/tools/web_tools.py:162-168,195-201`、`app/tools/system_tools.py:36`、`app/tools/daymind_tools.py:147-153,207-214,263-269,311,334,375,421` | 10 个 handler 形参只有 `agent_id`，无 `workspace_path`、无 `**kwargs` | 模型一旦选中 → `TypeError` → 整任务 error（运行时绑定已复现，表3-P3） | 易（每个 handler 补 `**kwargs` 或参数） |
| 3 | `app/core/orchestrator.py:4528` | ReAct 工具异常只 `except PathNotAllowedError`，`ApiError/TypeError/Timeout` 全部冒泡 | 普通业务失败（文件不存在、限流、上游 5xx）直接终止任务，用户只看到"ApiError: 资源不存在" | 中（把工具异常转 `ToolResult(ok=False)` 回灌模型，保留路径越界的硬拒绝） |
| 4 | `app/safety/sandbox_guard.py:234,282` | 文件不存在抛 `ApiError(NOT_FOUND)`，而同类问题（不支持格式）返回 `ToolResult(ok=False)`（`file_tools.py:307-320`） | 同一"文件读不了"语义两套处理，前者杀任务 | 易（统一为 ToolResult 或统一由 #3 兜底） |
| 5 | `app/core/orchestrator.py:323-381` | `_validate_mandate` 只做形状校验：不查 DB、不校验撤销、不拒绝系统目录 | 伪造/过期 mandate 可用；Python 直连（内部 API）时 workspace 可为 `C:/Windows` | 中（查 `task_mandates` + 复用 Java 敏感根口径） |
| 6 | `app/core/orchestrator.py:1387-1404, 1610-1619` | 主图 `thread_id` 仍等于 `session_id`（worker 才是 `session:task`） | 同会话跨任务共享 checkpoint；`initial_state`（`:1561-1600`）未重置 `plan_steps/tool_trace` → 上一任务轨迹可渗入下一任务 | 中（主图改 `{session}:{task}`，或 initial_state 显式清空轨迹字段） |
| 7 | `app/context/compose.py:474-478` + `app/core/config.py:283` | UNTRUSTED 渲染已实现但默认 `ag_context_enabled=False`，ReAct `ToolMessage` 不经该渲染 | 网页/工具内容仍以普通文本进入上下文，提示注入防线未生效 | 中（默认开启并覆盖 ToolMessage 路径） |
| 8 | `app/core/memory.py`（全文件无 `sensitive/redact` 命中） | 记忆抽取无敏感信息过滤、无长度上限 | 密钥/手机号等可能被抽进长期记忆并被后续任务注入 | 中 |
| 9 | `app/routers/ws.py`（无 replay/backlog 实现） | 有序号无补发 | 断线期间事件永久丢失，前端只能显示"缺口" | 中/难（需服务端 ring buffer + 客户端 last_seq） |
| 10 | `README.md:51,55` / `ai-python/app/main.py:47` | 文档漂移：13 模块 vs 24 个包；17 表 vs 35 表；P4 vs `PROJECT_PHASE="P0"` | 误导新人与验收方 | 易 |

---

## 3. 表3 冒烟测试实录

### 3.1 真任务（3 个，均为真实 LLM 调用）

任务公共条件：临时 user 15 / agent 93；`command_mode=goal`；`mandate{mandate_id:990027, policy_version:"audit27", scope.allowed_tools=<下表>}`；workspace=`C:/Users/Lenovo/Desktop/Verbot/.run/audit-2026-11-27/A3/ws`；`max_turns=8`；`memory_enabled=false`。

| # | 输入（原文） | 任务 ID / run_id | 预期 | 实际（证据） | 判定 | 耗时 |
|---|---|---|---|---|---|---|
| T1 | 请在当前工作区内创建文本文件 audit27-a3-smoke.txt，写入一行内容：AUDIT27-A3-SMOKE-OK。完成后回复文件路径。 | `990027101` / `68b94ef3-d8e3-456c-8d56-35ea33a0beda` | 文件落盘、路径正确 | POST 200（18ms）；5.1s 后 `done`；`task_steps`: `file_write done 13ms "写入成功，20 字节"`；`outputs`: id=29 20B txt；`llm_usage` 2 行；`tool_result_events=0`；文件内容逐字 `AUDIT27-A3-SMOKE-OK` | **通过** | 5.1s |
| T2 | 请用 office_docx_write 在当前工作区生成 audit27-a3.docx：一级标题 Audit27 A3，正文段落 audit27 docx smoke。完成后回复文件路径。 | `990027201` / `975edf74-baad-4170-8ec2-31824e90557b` | docx 生成、结构正确 | POST 200（17ms）；10.1s 后 `done`；`task_steps`: `office_docx_write done 88ms "已生成 Word 文档并通过回读校验（共 2 段 / 0 表格，35317 字节）"`；`outputs` id=30 word 35317B；`tool_result_events=1`；`unzip -p word/document.xml` → `Audit27 A3` + `audit27 docx smoke`；t=5.0s 时 DB `tasks.status` 仍为 `created`（步骤/output 已完成） | **通过**（附状态滞后观察） | 10.1s |
| T3 | 请读取当前工作区内的文件 audit27-missing.txt 并原样返回其内容。 | `990027301` / `dc996233-b3eb-4de7-9760-2c799a8cc8bd` | 模型收到"文件不存在"并能自然回复/改用他法 | POST 200（25ms）；5.0s 后 `status=error`、`error_message="ApiError: 资源不存在"`、`result_summary=null`、`task_runs.ended_reason=error`、`outputs=0`、`llm_usage` 仍记 2 行 | **失败（与预期相反）** → A3-01 | 5.0s |

三轮合计：LLM 调用 6 次（均成功入账），耗时 20.2s，产出 2 个文件。

### 3.2 非 LLM 探针

| # | 手段 | 输入 | 预期 | 实际（证据文件） | 判定 | 耗时 |
|---|---|---|---|---|---|---|
| P1 | WS 鉴权（`websockets`） | ① 无 ticket ② `?token=fake.jwt.value` ③ `?ticket=fake-ticket` ④ Origin=`http://evil.example.com` | 全部拒绝 | 4/4 `HTTP 403`（`probe_ws.out.txt`） | **通过** | <2s |
| P2 | `_validate_mandate` 直调 | workspace ∈ {`C:/Windows`,`C:/Users`,`C:/Users/Lenovo`, 正常 ws}；伪造 `mandate_id=987654321` | 系统目录/伪造授权应拒绝 | 5/5 **ACCEPTED**（`probe_guard2.out.txt`） | **失败** → A3-03 | <2s |
| P3 | `inspect.signature(fn).bind(query, workspace_path=…, agent_id=…)`（不调用 handler、不发网络） | 17 个 handler | 与执行层注入形态一致则不报错 | `web_search/web_scrape/system_monitor/7×daymind_*` 共 10 个 → `TypeError: got an unexpected keyword argument 'workspace_path'`；`file_*/office_*/kwey_*/code_exec` 正常（`probe_sig2.out.txt`） | **失败（10 个死路径）** → A3-02 | <2s |
| P4 | `guard_tool_call` | `file_write` / `not_a_tool` | 登记工具放行、未登记拒绝 | `file_write → ALLOW`；`not_a_tool → ToolBlockedError: 未登记的工具` | **通过** | <2s |
| P5 | 产物静态解析 | `audit27-a3.docx` / `.txt` | 可解析、内容正确 | zip 18 个条目结构完整；文本 2 段匹配；txt 20 字节匹配 | **通过** | <1s |
| P6 | 运行开关取真值（不打印密钥） | settings | — | `sandbox_enabled=True, ag_permission_enabled=True, memory_extraction_enabled=True, bailian_embedding_enabled=True`；`ag_untrusted_isolation_enabled` 不存在 | 记录 | <1s |

> P3 说明：`daymind_create_task`/`daymind_update_task` 在本次绑定中还额外报了缺必填位置参数（探针未传 `title/task_id`），但两者形参列表同样**不含** `workspace_path`（`params=['title','date','time_key','desc','priority','repeat_rule','reminder_at','agent_id']`），真实 ReAct 传入业务参数后仍会因多余关键字报 `TypeError`。

---

## 4. 表4 上一轮 7 条高危复核（`doc/电子规划/agent-system-audit-2026-11-11.md` §0）

| # | 上一轮缺陷 | 当前状态 | 当前证据 |
|---|---|---|---|
| 1 | 用户可控 `workspace_path` 服务端零校验 | **部分修复** | Java 侧已强校验：`TaskServiceImpl.java:385` 落库前 `normalizeWorkspace`，`WorkspacePathGuard.java:96-113` 拒绝系统敏感根/链接/跨用户/根目录；`TaskServiceImpl.java:1139-1149` 还有 lazy 复核。**但 Python 侧只做形状校验**：`orchestrator.py:323-381`，运行时 `C:/Windows`、`C:/Users`、家目录均 **ACCEPTED**（`probe_guard2.out.txt`）→ 直连内部接口即可绕过 Java 口径（A3-03） |
| 2 | 主图 `thread_id` 只用 `session_id`，跨任务共享 checkpoint | **仍存在** | `orchestrator.py:1387-1404`：主图 `return session_id`，仅 worker 拼 `{session_id}:{task_id}`；`orchestrator.py:1610-1619` 主图 config 直接用它；`initial_state`（`:1561-1600`）无 `plan_steps/tool_trace` 重置键，而同名 thread 上 LangGraph 会沿用上一任务值。A3 三轮各用独立 session，未做动态触发（见未实测） |
| 3 | 工具/网页结果无 `<untrusted>` 隔离，`web_search` 不受域名白名单约束 | **部分修复** | 隔离容器已实现：`app/context/compose.py:474-478`（BEGIN/END 标记 + trust 声明）；`web_scrape` 逐跳出站校验（`web_tools.py:195-205` 文档与实现）。**但** `ag_context_enabled` 默认 False（`config.py:283`），ReAct `ToolMessage`（`orchestrator.py:4532-4540`）不经 compose；`web_search` 走百炼 `enable_search` 无 URL 可控面（"域名白名单约束不到"的根因仍在） |
| 4 | 三个工具在 ReAct 主链路必抛 `TypeError` | **仍存在且扩大** | 上一轮 3 个 → 当前 **10 个**：`web_search`/`web_scrape`/`system_monitor`/7 个 `daymind_*` 均无 `workspace_path` 形参，执行层 `orchestrator.py:2903-2912` 无条件注入。运行时绑定复现见 `probe_sig2.out.txt`（A3-02） |
| 5 | WS 断线事件全丢、无序号/重放，前端不去重 | **部分修复** | 已加 ticket + Origin + 单次消费（`ws.py:9-43,304-322`，运行时 4/4 拒绝）；已加 `seq`（`ws.py:28-31` 按用户重排）。**重放仍无**：`ws.py` 全文无 `replay/backlog/buffer/resume`；前端去重本轮未核（A5 范围） |
| 6 | 记忆抽取无敏感过滤、shared 段无审核直落库 | **仍存在** | `app/core/memory.py` 全文 grep `sensitive/redact/pii/敏感` **零命中**；运行时 `memory_extraction_enabled=True`（`probe_guard2.out.txt`）→ 抽取是开着的，过滤是没有的（与 A2-04 一致） |
| 7 | 高风险工具许可在无任务上下文时 fail-open，未下沉门禁 | **部分修复** | 策略层已实现 `_evaluate_permission_policy`（`orchestrator.py:2795-2840`），异常 fail-closed；运行时 `ag_permission_enabled=True`；`guard_tool_call`（`sandbox_guard.py:91-110`）只挡"未登记/阶段禁用"，**不做许可判定**；默认 `ag_permission_enabled=False`（`config.py:269`），关闭时策略层直接 `return None`（`:2808`）→ 默认配置下仍是旧的放行语义 |

---

## 5. Findings

### A3-01　高　工具业务失败会终止整条任务，用户只得到"ApiError: 资源不存在"
- **claim**：ReAct 主链路只把"路径越界"当可恢复错误，其他工具异常（文件不存在、限流、上游失败、类型错误）一律冒泡成任务级 error，模型没有机会改路径/换方法/如实告知用户。
- **evidence**：run_3 真任务 `990027301`（输入"读取 audit27-missing.txt 并原样返回"）→ 5.0s 后 `tasks.status=error`、`error_message="ApiError: 资源不存在"`、`result_summary=null`、`outputs=0`、`task_runs.ended_reason=error`（`.run/audit-2026-11-27/A3/run_3.json`）。链路：`file_tools.py:297` `resolve_safe_path(..., must_exist=True)` → `sandbox_guard.py:234` 抛 `ApiError(NOT_FOUND,"资源不存在")` → `orchestrator.py:4528` 只 `except PathNotAllowedError` → `orchestrator.py:1812` 拼 `f"{type(exc).__name__}: {exc}"` 落 error_message；设计声明见 `orchestrator.py:3823-3824`。对比：同文件"不支持格式"返回 `ToolResult(ok=False)`（`file_tools.py:307-320`）→ 同一语义两套处理。
- **suggestion**：把"可预期的工具业务失败"统一转 `ToolResult(ok=False)` 回灌 ToolMessage（模型可自纠），仅保留越界/门禁为硬失败；`error_message` 改成用户可读文案 + 内部错误码分离。

### A3-02　致命　10 个已注册工具一旦被模型选中必抛 TypeError（与 A2-01 交叉验证）
- **claim**：执行层无条件注入 `workspace_path`/`agent_id`，而 10 个 handler 不接受 `workspace_path`，调用即 `TypeError`，并经 A3-01 同一路径升级为任务失败。
- **evidence（运行时复现）**：`probe_sig2.py` 用 `inspect.signature(fn).bind(query, workspace_path=..., agent_id=1)` 复刻 `orchestrator.py:2903-2912` 注入形态，结果 `web_search / web_scrape / system_monitor / daymind_query_schedule / daymind_create_task / daymind_update_task / daymind_delete_task / daymind_create_habit / daymind_check_habit / daymind_due_reminders` 全部 `TypeError: got an unexpected keyword argument 'workspace_path'`；`file_* / office_* / kwey_* / code_exec` 正常（`probe_sig2.out.txt`）。签名原文：`web_tools.py:162-168`、`:195-201`、`system_tools.py:36`、`daymind_tools.py:147,207,263,311,334,375,421`；注册见 `registry.py:193,202,211,312-384`；调用点 `orchestrator.py:4504/4514 → 2912`，`except` 仅 `PathNotAllowedError`（`:4528`）。
- **交叉验证 A2-01**：**结论一致——10 个工具、同一根因、同一注入行号**。差异仅在证明方式：A2 因解释器被拦截只能静态推断；A3 用签名绑定拿到运行时 `TypeError`。
- **未复现部分（如实标注）**：A3 没用真任务触发 `web_search/system_monitor`。原因：LLM 预算 3 次已用尽；且 run_2 实际是 `office_docx_write` 任务（handler 接受 `workspace_path`），**run_2 全程未出现 TypeError、任务正常 done**——不能把 run_2 当 A2-01 的现场复现。要任务级复现需再批 1 次 web_search 任务（见 open_questions）。
- **suggestion**：按 handler 签名过滤注入键（一行级），或给 10 个 handler 补 `**kwargs`；补"每个已注册工具都能以注入形态绑定成功"的单测（现有 SpyHandler 带 `**kwargs` 才漏掉，A2 已指出）。

### A3-03　高　Python 侧 Mandate/workspace 只校验"形状"，伪造授权与系统目录均可通过
- **claim**：内部执行接口信任 Java 下发的 mandate，只判 `mandate_id>0 / policy_version 非空 / tools 无 "*" / workspace 绝对且存在且两端一致`；不查 DB、不校验撤销、不拒绝系统敏感目录。
- **evidence**：`orchestrator.py:323-381`；运行时 `probe_guard2.out.txt`：`C:/Windows`、`C:/Users`、`C:/Users/Lenovo` 三例 **ACCEPTED**，伪造 `mandate_id=987654321` **ACCEPTED**。对照 Java：`WorkspacePathGuard.java:96-113` 拒绝系统敏感根，`TaskServiceImpl.java:385` 落库前规范化。错误文案 `orchestrator.py:381` 却写"任务授权无效或已撤销"——撤销根本没查。
- **suggestion**：`_validate_mandate` 增查 `task_mandates`（存在性 + 未撤销 + scope 一致），并把 Java 的敏感根/链接口径下沉一份到 `canonical_workspace_path`；内部接口若有其他调用方，必须独立 fail-closed。

### A3-04　中　DB 侧任务状态机滞后：步骤与产出已完成，`tasks.status` 仍是 `created`
- **claim**：`POST /tasks/execute` 同步返回 `running`，但库里的任务状态要等收尾才更新，前端/看门狗读库会看到"未开始"。
- **evidence**：run_2 轮询 t=5.0s：`{task:"created", run:"pending", usage:2, steps:1, outputs:1, tool_results:1}`，t=10.1s 才 `done`（`run_2.json` history）。run_1 首轮 5.1s 已 `done`，观察不到中间态。`task_runs.state` 同为 `pending` 直到 `ended`。
- **suggestion**：Python 侧在 `_run_task_graph` 入口回调 `status=running`（并置 `task_runs.state=running` + 首心跳），或前端一律以 WS `task_progress` 为准、不以 DB 轮询兜底。

### A3-05　中　`tool_result_events` 只在结果折叠时入账，小结果无账 → 事件覆盖不一致
- **claim**：同一批真任务里，20 字节的 file_write 结果 0 条入账，docx 结果 1 条入账；审计/回放无法据此还原全部工具调用。
- **evidence**：run_1 `tool_results=0` vs run_2 `tool_results=1`（`run_1.json`/`run_2.json`、`snap2.txt` 第 24 行）；实现见 `orchestrator.py:5284`（"把折叠前完整正文交 Java 入账"）与 `java_callback.py:666`。
- **suggestion**：明确口径——要么所有工具结果都入账，要么在 `task_steps` 标注"未折叠/无账"，避免审计方误判事件缺失。

### A3-06　中　WS 只有序号没有重放，断线期间事件仍永久丢失
- **claim**：上一轮 #5 只修了鉴权与序号；无服务端缓冲/补发，断线 30s 就丢 30s 事件。
- **evidence**：`ws.py:28-31` 有 per-user `seq` 重排；全文 grep `replay/backlog/buffer/resume` 零命中（`probe_ws.out.txt` 仅证鉴权通过）。
- **suggestion**：加 ring buffer + `last_seq` 重放（或断线后前端主动 `GET /tasks/{id}` 全量对齐并提示缺口）。

### A3-07　低　docx 产物体积几乎全部来自 python-docx 模板样式
- **claim**：压缩包 35317 字节，解压后正文 `word/document.xml` 仅 1685 字节，`styles.xml` + `stylesWithEffects.xml` 合计约 787KB。
- **evidence**：`unzip -l .run/audit-2026-11-27/A3/ws/audit27-a3.docx`。
- **suggestion**：无功能影响；若产出目录/预览带宽敏感，可换精简模板。

### A3-08　低　文档与常量漂移（17 表 / 13 模块 / P0）
- **claim**：README 与实现三处不一致，验收方按文档核对会直接判错。
- **evidence**：`README.md:55`（17 张表）vs `grep -c "CREATE TABLE" database/schema.sql` = **35**；`README.md:51`（13 个业务模块）vs `com/verbot/` 下 **24** 个包；`README.md:5`（P4）vs `app/main.py:47` `PROJECT_PHASE="P0"`（`/health` 会输出 P0）。
- **suggestion**：表数/模块数改为"以 schema.sql / 目录为准"不写死；`PROJECT_PHASE` 与 README 同步。

---

## 6. 未实测清单及原因

| 场景 | 原因 |
|---|---|
| `web_search` / `web_scrape` / `system_monitor` 真任务触发 TypeError | LLM 任务预算 3 次已用尽；改用签名绑定做等价运行时复现（P3）。需总控批 1 次才能拿"任务级"现场 |
| 7 个 `daymind_*` 真任务 | 同上预算；且需 DayMind 外部服务与技能绑定（A2-09：默认 skills 目录无这些工具） |
| `office_xlsx_write` 产出与表格回读 | 预算用尽；仅验 docx 路径 |
| 同会话跨任务 checkpoint 污染（表4 #2） | 需 2 个任务共用 `session_id`，会超预算；本轮三轮故意各用独立 session 以隔离 |
| 记忆抽取写入敏感信息的实跑 | 会真实写长期记忆（副作用 + 预算），仅做静态复核（`memory.py` 零过滤） |
| WS 断线重连/事件缺口/前端去重 | 需断网注入 + 前端联调，属 A5/A4 范围 |
| `code_exec` / `shell_exec` Docker 沙箱路径 | 基线禁止动 Docker/重启；且会真实执行代码 |
| 语音 ASR/TTS、唤醒 | 需音频输入与外部云通道，非 A3 口径 |
| DB 行二次核对（llm_usage/task_events 原文） | 临时行已按纪律清理，无法回溯；以 `snap2.txt` 快照 + `cleanup.json` 删除计数为证 |
| 多 Agent / team / delegate 链路 | 超出 A3 任务口径（A4 范围） |

---

## 7. 回传字段 1~8

```text
1. reporter: A3
2. audit_time: 2026-11-27（原身 20:38-20:49 实测；续跑分身 20:57-21:10 回收证据并成稿）
3. methods_used:
   - 真任务（3 次，已用尽预算）：python .run/audit-2026-11-27/A3/a3_harness.py prepare|1|2|3|snapshot
     入口 POST http://127.0.0.1:8000/api/v1/tasks/execute（X-Internal-Key 取自 .env，未打印）
     轮询 MySQL :3307（pymysql）tasks/task_runs/task_steps/outputs/llm_usage/tool_result_events 每 5s
   - 非 LLM 探针（本轮补跑，输出已落盘）：
     PYTHONIOENCODING=utf-8 Python314/python.exe .run/.../probe_guard2.py  → probe_guard2.out.txt
     .../probe_ws.py → probe_ws.out.txt；.../probe_sig2.py → probe_sig2.out.txt
   - 产物核验：unzip -l / unzip -p word/document.xml；cat ws/audit27-a3-smoke.txt
   - 源码只读核对：orchestrator.py 323-381/1387-1404/1561-1625/2795-2840/2880-2945/4470-4650/5284；
     sandbox_guard.py 55-120/200-290；file_tools.py 285-320；registry.py 470-500；
     config.py 269/283；ws.py 9-43/304-322；memory.py grep sensitive/redact/pii/敏感（0 命中）；
     README.md 5/51/55；main.py 47；TaskServiceImpl.java 385/1139-1149；WorkspacePathGuard.java 96-113
   - 计数命令：grep -c "CREATE TABLE" database/schema.sql → 35；ls -d com/verbot/*/ | wc -l → 24；
     grep -c "ToolSpec(" registry.py → 24
   - 清理：python .run/.../cleanup.py → cleanup.json（DB 20 张表共删 83 行，Redis 13 键）
   - 未联网搜索（无外部资料需求）
4. evidence_quality: A
   理由：3 个真任务端到端 + 4 组运行时探针 + 源码行号 + 产物二进制解析；扣分项＝DB 行已在清理中删除，
   成稿时无法二次 SQL 复核（以清理前快照 snap2.txt + cleanup.json 行数替代）
5. findings:
   A3-01 高   工具业务失败终止整条任务，用户只见 "ApiError: 资源不存在"（run_3 实测）
   A3-02 致命 10 个工具签名不含 workspace_path 但被无条件注入 → 必抛 TypeError（运行时绑定复现，与 A2-01 一致；真任务未触发，run_2 是 Office 任务且正常完成）
   A3-03 高   Python 侧 mandate/workspace 仅形状校验：C:/Windows 等系统目录与伪造 mandate_id 均 ACCEPTED
   A3-04 中   DB tasks.status 滞后（steps/outputs 已完成仍为 created）
   A3-05 中   tool_result_events 仅折叠结果入账（run_1 0 条 / run_2 1 条）
   A3-06 中   WS 有 seq 无重放，断线事件仍丢
   A3-07 低   docx 产物 95% 体积为模板样式（正文 1.7KB / 文件 35KB）
   A3-08 低   文档漂移：17 表 vs 35、13 模块 vs 24、P4 vs PROJECT_PHASE="P0"
6. confidence: 高
   - 已实测项（T1/T2/T3、P1-P6）conf=高，证据可复算；
   - A3-02 的"真任务后果"为推断（签名绑定确定，但未在 web/system 任务跑到任务级报错）；
   - 表4 #2（checkpoint 污染）为静态确认 + 未动态触发；
   - 表4 #7 判"部分修复"依赖运行时开关值（ag_permission_enabled=true），默认配置语义不同，已注明。
7. open_questions:
   - A3-02 定级：A2 判致命、A3 复现同一根因但无任务级现场；是否统一按致命记？
   - 是否再批 1 次 LLM 任务，用 web_search 做任务级 TypeError 现场（A3 预算已用尽）？
   - Python 内部接口是否必须独立校验敏感根/mandate 真实性，还是明确"只信 Java 入口"并加网络层隔离？
   - run_3 语义口径：读不到文件应判"任务失败"还是"工具失败 + 模型改口"？影响 A3-01 修复方向。
   - DB 临时行已删，是否接受 snap2.txt + cleanup.json 作为用量/事件证据？
8. raw_report: doc/audit_2026-11-27/A3-report.md（本文件，含表1-表4、8 条 findings、未实测清单）
```

---

### 附：证据文件索引（`.run/audit-2026-11-27/A3/`）

| 文件 | 内容 |
|---|---|
| `a3_harness.py` / `state.json` | 夹具脚本与临时身份（user 15 / api_key 21 / agent 93 / ws 路径） |
| `run_1.json` `run_2.json` `run_3.json` | 三轮真任务 POST 响应、轮询历史、终态（status/result_summary/error_message/ended_reason） |
| `snap2.txt` | 清理前 DB 快照（tasks/task_steps/outputs/llm_usage/tool_result_events；GBK 编码，中文乱码不影响数值） |
| `cleanup.py` / `cleanup.json` | 清理脚本与逐表删除行数（DB 共 83 行 + Redis 13 键） |
| `probe_auth.py` / `probe_guard.py` / `probe_http_errors.py` / `probe_sig.py` / `probe_ws.py` / `dbq.py` | 原身探针脚本（前四份输出未落盘，本轮以 `probe_guard2/probe_ws/probe_sig2` 重取等价证据） |
| `probe_guard2.py` / `.out.txt` | workspace/mandate/门禁/开关（本轮补跑，输出 UTF-8 落盘） |
| `probe_sig2.py` / `.out.txt` | 17 个 handler 注入形态签名绑定（本轮补跑） |
| `probe_ws.out.txt` | WS 鉴权 4 例（本轮补跑） |
| `ws/audit27-a3-smoke.txt` `ws/audit27-a3.docx` `ws/.audit27-a3.docx.lock` | 真实产物（txt 20B、docx 35317B、锁文件设计保留） |