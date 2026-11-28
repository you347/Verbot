# 总控抽查日志（2026-11-27）

> 规则：对子报告高危结论抽查 ≥20%；每条记录"原断言 → 总控复核方式 → 结论（成立/部分成立/不成立）"。

## A2（架构完整性）

### A2-01 抽查：10 个工具必抛 TypeError（致命）→ **成立（静态确认）**
- 原断言：执行层无条件注入 `workspace_path`，而 `web_search`/`web_scrape`/`system_monitor` + 7 个 `daymind_*` 不接受该参数；3 个已在 demo Agent 绑定内。
- 复核方式：总控亲自读以下位置：
  - `ai-python/app/core/orchestrator.py:2901-2912`：`tool_args = dict(call_args)` 后 `injected = {"workspace_path": workspace_path or None}`，`result = await handler(**tool_args, **injected)` —— 无条件注入，已确认。
  - `ai-python/app/core/orchestrator.py:4504-4522`：所有工具调用（有/无 task_id 两分支）都走 `_call_tool_handler_with_snapshot`。
  - `ai-python/app/tools/web_tools.py:162-168`（`web_search(query, max_results, *, provider, agent_id)`）、`195-200`（`web_scrape(url, extract_text, *, agent_id)`）——签名无 `workspace_path`。
  - `ai-python/app/tools/system_tools.py:36`（`system_monitor(metric, *, agent_id)`）——签名无 `workspace_path`。
  - `ai-python/app/tools/daymind_tools.py:147-152, 207-216, 311, 421` 等——均无 `workspace_path`。
  - `database/seed.sql:276-280`：demo Agent 绑定含 `system_monitor`、`web_search`、`web_scrape`——已确认。
- 附件证据：工具异常捕获只处理 `PathNotAllowedError`（`orchestrator.py:4528`），TypeError 会冒泡到 `_handle_task_error` 终止整任务（A2-02 同链路）。
- 结论：静态成立；A2 自述未做运行时复现（本机 `python -c` 被环境拦截），但签名与唯一调用点确定。**要求 A3 动态冒烟时优先复现此条**（已在派发时要求验证工具真实执行）。

### A2-05 抽查：团队父任务预算 1800s > Watchdog 15min → **成立（WB-15 team_run 路径）**
- 复核：`ai-python/app/services/team_run.py:50` 确认 `PARENT_TIMEOUT_SECONDS = 1800.0`；`backend-java/src/main/java/com/verbot/task/service/TaskWatchdog.java:60` 确认 `stale-minutes:15`，扫描间隔 120s；`team_run.py:446-472` 使用 `register_team_supervisor`，而该函数（`orchestrator.py:7226-7250`）docstring 明确"不新建 run/心跳/任务行"。
- 反证边界：旧 supervisor 执行路径 `_run_supervisor_task` 在 `orchestrator.py:6419-6421` 会登记 `_running_tasks` 并 `_start_run_heartbeat_for(parent_task_id, run_id)`。因此 A2-05 的全称表述需限定为"WB-15 团队 runner 路径"，旧 supervisor 路径不受影响。终审按此限定采纳。

### A2-06 抽查：无任务上下文高风险许可 fail-open → **成立**
- 复核：`ai-python/app/core/orchestrator.py:2982-2984`：`if not task_id or state is None: return "allow_once"`，注释写明"无任务上下文（单元测试/内部调用）不阻塞"。上一轮审计第 7 条未完全修复成立。

### A2-13 抽查：主图 thread_id 只用 session_id → **成立**
- 复核：`ai-python/app/core/orchestrator.py:1396-1401`：主图 `return session_id`（worker 才拼 task_id）。同 session 跨任务共享 checkpoint 成立；`initial_state` 在 `orchestrator.py:1561` 起构建，是否遗留旧可选键由 A2 引用 `tests/test_p45_session_context.py:114-127` 佐证，总控未逐键核对 → 采纳但标注"键级未复核"。

### A2-03 抽查：工具结果无 UNTRUSTED 隔离、AG-2 默认关闭 → **部分成立（需限定范围）**
- 复核：`ai-python/app/core/config.py:274-280`：`ag_context_enabled: bool = False`（AG-2 上下文工程默认关）；`ai-python/app/context/compose.py:85-86, 474-478` 确实实现了 `<<<VERBOT_UNTRUSTED_DATA_BEGIN trust="...">>>` 包裹，但该包裹服务的是"上下文组装"路径，不等于所有 ToolMessage/工具结果都被包裹。
- 结论：AG-2 上下文信任分层默认关闭成立；"所有工具/网页结果无隔离"需 A3/A4 用注入样例实测确认，终审按"默认关闭 + 主链未统一包裹"采纳。

## 冲突裁定：A2-01 vs A6b-15（10 工具 TypeError）→ **A2-01 成立，A6b-15 不成立**
- 冲突：A6b 在 A6b-15 称"逐个复核 9 个 handler 签名均显式接收 workspace_path+agent_id，静态不可复现"。
- 总控第三方复核（以 registry 实际登记为起点，而非抽样）：
  - `app/tools/registry.py:193,202,211,312,329,344,353,362,375,384`：`handler=system_monitor / web_search / web_scrape / daymind_*` 均为**直接函数对象**，无装饰器/partial 适配。
  - `app/tools/web_tools.py:162-168`：`web_search(query, max_results=5, *, provider=None, agent_id=None)`，无 `workspace_path`、无 `**kwargs`。
  - `app/tools/web_tools.py:195-200`：`web_scrape(url, extract_text=True, *, agent_id=None)`，同上。
  - `app/tools/system_tools.py:36`：`system_monitor(metric="all", *, agent_id=None)`，同上。
  - `app/tools/daymind_tools.py` 全文件 `grep workspace_path` 零命中；`daymind_query_schedule/…:147-152,207-216,311,421` 均只有 `agent_id`。
  - `orchestrator.py:2907-2912` 无条件 `injected={"workspace_path": ...}` 并 `handler(**tool_args, **injected)`。
- 裁定：A6b 的 9 个 handler 清单**恰好不包含** `web_search/web_scrape/system_monitor`，且对 `daymind_*` 的判断与源码不符；A2-01 成立。A6b-15 降为"不成立（观察项失效）"，其余 A6b 条目不受影响。
- 终审采信：A2-01 为**致命**级，列为 TOP1；A3 动态冒烟若复现 TypeError 将进一步坐实（待回传）。

## A3（真实性验证）

### A3-02 抽查：10 工具 TypeError → **成立（运行时签名绑定复现）**
- 复核：`.run/audit-2026-11-27/A3/probe_sig2.out.txt` 显示 `web_search/web_scrape/system_monitor + 7×daymind_*` 共 10 个 handler `var_kwargs=False` 且注入 `workspace_path` 即 `TypeError`；与总控对 `orchestrator.py:2907-2912` 的静态复核一致。
- 注意：run_2 走 `office_docx_write`（接受 workspace_path），10.1s 正常 done，不能作为现场；A3 已如实披露。任务级后果（整任务 error）由 A3-01 的同链路证据支撑，按"致命/需修复"采纳。

### A3-01 抽查：工具业务失败终止整任务 → **成立**
- 复核：`.run/audit-2026-11-27/A3/run_3.json`：POST 200 → 5.0s 后 `task.status=error`、`error_message="ApiError: 资源不存在"`、`result_summary=null`、outputs=0；异常只兜 `PathNotAllowedError` 见 `orchestrator.py:4528`，其余异常经 `:2914-2924` re-raise。

### A3-03 抽查：Python 侧 mandate 仅形状校验 → **成立（有边界条件）**
- 复核：`orchestrator.py:323-381` `_validate_mandate` 只校验 `mandate_id>0`、`policy_version` 非空、workspace canonical 相等、allowed_tools 字符串列表；**不查 DB mandate 是否存在/撤销**。`.run/audit-2026-11-27/A3/probe_guard2.out.txt` 实测 `C:/Windows`、`C:/Users`、家目录、伪造 `mandate_id=987654321` 均 ACCEPTED。
- 边界：该入口 `/api/v1/tasks/execute` 受 `X-Internal-Key` 保护，正常攻击面需先拿到内部密钥；Java 侧 `WorkspacePathGuard` 对用户入口有强校验。终审按"纵深防御缺口（高/中）"而非"可直接越权"表述。

## A4（安全审计）

### A4-01 抽查：Redis 无认证 + 0.0.0.0:6380 → **成立**
- 复核：`scripts/docker-compose.yml:42-57`：`redis/redis-stack:latest`，ports `"6380:6379"`、`"8002:8001"`，无 `requirepass` / `--requirepass`；`netstat` 显示 `0.0.0.0:6380 LISTENING`。RedisInsight 8002 同样映射全网卡。

### A4-02 抽查：工具结果无 untrusted 边界 → **成立**
- 复核：`ai-python/app/core/orchestrator.py:4887-4905` `_tool_result_to_content()` 只做 `json.dumps(result.data)` 与截断标记，纯文本回填 `ToolMessage`，无 `VERBOT_UNTRUSTED_DATA` 包裹；`context/compose.py:85-86` 的边界仅用于上下文组装。

### A4-03 抽查：file_write 可写 .py/.env → **成立（默认配置）**
- 复核：`ai-python/app/tools/file_tools.py:360-412`：白名单根 = output + workspace，`assert_file_type_allowed` 于 `safety/sandbox_guard.py:243-256` 按 `settings.file_type_blocklist` 拦截；`core/config.py:194` 默认 `.exe,.bat,.ps1,.cmd,.com,.scr`，不含 `.py/.env`。
- 边界：工作区若被设为用户目录（`WorkspacePathGuard.java:61-94` 的 allowed-roots 默认可空），则写入范围=该目录；A4 的实测与本机配置一致。

### A4 动态残留登记
- `output/deadletter/callback-2026-11-27.jsonl`（19 行，20:47 生成）为本次 A3/A4/A5 动态测试产生的死信，含会话正文；历史日期文件不应删除。终审后由总控删除**仅今日**文件。

## A6b（未完成项）

### A6b-01 抽查：出站 httpx 未 trust_env=False → **成立**
- 复核：`ai-python/app/services/java_callback.py:142-146` 的 `httpx.AsyncClient(base_url, timeout, headers)` 未设 `trust_env=False`；`services/tts_providers.py:346` 的 `AsyncClient(timeout=timeout)` 同样未设；对照 `tools/kwey_tools.py:59-61` 已正确设置并注释"本机代理配置会让 httpx 在解析 URL 前失败"。
- 边界：故障触发依赖宿主 `NO_PROXY/HTTP(S)_PROXY` 取值（本机已知需 clean NO_PROXY）；A6b 引自 G6-D3 真机记录，总控未复现故障，但代码差异确凿，按"致命/环境条件"采纳。

## A5（实用性与流畅性）

### A5-01 抽查：Office 工具已注册但未绑定任何 Agent → **成立**
- 复核：`database/seed.sql:66-190` 的 skills 种子与 `:276-280` 的 demo Agent 绑定均无 `office_docx_write/office_xlsx_write/office_read`；`grep` 全 seed 文件零命中。DayMind 7 工具有独立 `database/seed-daymind-skills.sql`（含 `:82` 绑定语句），Office 3 个没有对应 seed。工具集=agent skills ∩ registry，故模型看不到 Word/Excel 工具；A5 复杂任务被迫走 `code_exec` 与此一致。

### A5-02 抽查：许可超时被写成"用户拒绝" → **成立**
- 复核：`orchestrator.py:3000` 许可等待默认 120s；`:3128` 超时日志为"操作许可超时，按拒绝处理"；但回灌给模型的文本在 `:4409-4447` 固定为"用户拒绝了 {name} 的执行请求 / 用户拒绝执行（操作许可）"，未区分"超时/不可用/用户拒绝"。前端步骤文案同为"被用户拒绝"（`:4431-4443`）。

## A6a（企业级 7 项）

### A6a-01 抽查：无 metrics/告警 → **成立**
- 复核：`grep -n "actuator\|micrometer\|prometheus" backend-java/pom.xml` 无命中；仓库根无监控配置文件；health 仅 `ai-python/app/main.py:297-328` 与 Java `/health`。

### A6a-02 抽查：无 CI/CD → **成立**
- 复核：`ls -d .github .gitlab-ci.yml Jenkinsfile` 无结果；`find -maxdepth 2` 无 Jenkinsfile/azure-pipelines/gitlab 配置。测试与 verify-*.ps1 均需人工触发。

### A6a-10 数据点抽查：pytest 规模 1853 → **成立**
- 复核：`.run/audit-2026-11-27/A6/pytest-collect.txt` 尾部 `1853 tests collected in 3.64s`，无收集错误。

## A1（竞品调研）

### A1-03 抽查：Verbot 无调度器 → **不成立（事实错误，终审须更正）**
- 原断言：WorkBuddy/ZCode/DSH 有定时任务，"Verbot 只有 daymind_due_reminders 工具"。
- 复核：
  - `backend-java/src/main/java/com/verbot/schedule/service/ScheduledTaskRunner.java:30-40`：存在 `@Scheduled(fixedDelayString = "${verbot.schedule.poll-interval-ms:60000}")` 的 `dispatchDue()` 扫描器；
  - `database/schema.sql:807-810`：存在 `scheduled_tasks` 表（2026-10-24 迁移、11-03 回写、11-23 追加 last_status）；
  - `frontend/src/views/Schedules.vue` 与 `ScheduleController.java`（list/create/update/runNow）均存在。
- 判定：A1 只查了 Python registry，漏查 Java schedule 模块与前端页面 → 结论错误。终审按"Verbot 已有定时任务（间隔/每日/每周等，具体能力以 A6 核实为准）"处理，A1-03 降为不成立并保留为"证据范围不足"案例。
- 影响：A1 对 Verbot 侧的"无 X"类断言可信度下调为 B，外部产品断言不受影响。

### A1-01 / A1-07 抽查：Verbot 无浏览器/电脑工具、无 hooks → **成立（静态）**
- 复核：`grep -rniE "browser|playwright|computer_use|cdp" ai-python/app/tools ai-python/app/mcp` 无命中；`grep -rniE "\bhook\b|pre_tool|post_tool" ai-python/app` 仅注释/文档字样，无 hook 调度框架。
- 结论：两条"缺失"断言成立（非能力评价，仅存在性）。