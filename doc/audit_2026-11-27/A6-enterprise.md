# A6a 企业级 7 项评估（Verbot · 2026-11-27）

> 分身：A6a（原 A6 拆分之一，只负责"企业级 7 项评估"；L1/L2/L3 清单由 A6b 负责，本文不写）
> 纪律：只读代码；只写本文件；临时文件在 `.run/audit-2026-11-27/A6a/`。
> 复用资产：`.run/audit-2026-11-27/A6/pytest-collect.txt`（1853 用例，1855 行）。
> 方法：静态代码取证 + 复用 pytest 收集结果 + 轻量 ls/grep/wc；**未做任何动态压测、未重启服务、未跑全量构建**。

## 0. 结论速览（雷达）

| # | 维度 | 结论 | 参考分 | 一句话 |
|---|---|---|---|---|
| 1 | 可观测性 | 部分具备 | 5 | 事件/token 账本扎实，但无 metrics、无告警、无 span 级 trace、日志是纯文本 |
| 2 | 稳定性 | 部分具备 | 6 | 限流/并发/超时/退避/Effect 死信齐全，降级只覆盖 ASR 与 chat 档 LLM，TTS 裸奔 |
| 3 | 可测试性 | 具备 | 7 | 1853+99+41 用例有量，但无 CI/覆盖率门槛、pytest 无分层标记 |
| 4 | 可部署性 | 部分具备 | 4 | 数据面有 compose，三件应用无镜像、无 CI/CD、脚本全 Windows |
| 5 | 可扩展性 | 部分具备 | 6 | 换模型集中在 llm.py，MCP 半插件化；加工具无指南、需多点同步 |
| 6 | 数据治理 | 部分具备 | 4 | 迁移有 up/down 与记录表、账本有 TTL；无备份、无日志轮转、记忆无敏感过滤 |
| 7 | 文档完备度 | 部分具备 | 5 | L1 索引+ADR 齐全，但索引自身漂移、无工具开发指南、P1 旧 README 未作废 |

## 1. 可观测性（部分具备，5/10）

**具备的证据**

- 任务审计事件表 `task_events` 字段完整：`event_id`（幂等）、`stream_id/stream_seq`（单调序）、`correlation_id`、`actor`、`occurred_at`，注释明确"只追加，不修改"（`database/schema.sql:902-927`）。
- Java 侧有完整事件管线：`backend-java/src/main/java/com/verbot/event/service/{EventIngestService,EventStore,EventQueryService,EventExportService}.java`；读接口 `GET /api/v1/tasks/{task_id}/events`、`GET /api/v1/sessions/{session_id}/events`（`EventReadController.java:50-51,67-68`）；JSONL 离线导出（`EventExportService.java:17-30`）。
- 语义事件有幂等 ID 与批量上报（`ai-python/app/services/semantic_events.py:175,191,332`）。
- 成本统计落到 `llm_usage` 表（token/耗时/is_estimated，`schema.sql:631-651`），Python 回调写入（`app/services/java_callback.py:504-515`），前端有 `Usage.vue` 视图。
- 运行态收口：`TaskRunWatchdog`（心跳超时→run_ended，`task/service/TaskRunWatchdog.java:8-11`）。

**差距**

- **无指标系统**：全仓 grep `prometheus|micrometer|actuator` 无命中；Java 无 actuator 依赖（`pom.xml:69-152`）；Python 仅 `GET /health`（`app/main.py:297`）。无 QPS/延迟/错误率/队列深度指标。
- **无告警通道**：无 Alertmanager/邮件告警规则；watchdog 只做状态收口（`TaskRunWatchdog` 全文无 notify）。
- **无 span 级 trace**：grep `opentelemetry|langsmith|langfuse|phoenix` 无命中；Python 侧 grep `trace_id` 无命中。跨 Java↔Python 只能靠 `correlation_id` 串事件，看不到单次 LLM/工具调用的耗时瀑布。
- **日志非结构化**：`app/main.py:66-69` 是 `basicConfig` 文本格式（`%(asctime)s %(levelname)s [%(name)s] %(message)s`），无 structlog/json logger；无 logback 配置文件（`backend-java/src/main/resources/` 仅 4 项，无 logback-spring.xml）。

## 2. 稳定性（部分具备，6/10）

**具备的证据**

- 限流：`app/safety/rate_limit.py` 全文 251 行，按 agent 分桶、固定 60s 窗口、Redis Lua 原子计数（`:59-78`）、Redis 故障 fail-soft 回退进程内计数且不放宽阈值（`:26-28,207-212`）、0.2s 超时 + 5s 冷却（`:52,55,169-175`）；统一入口 `tools/base.py:73-75`。
- 并发：沙箱执行 `asyncio.Semaphore`（`exec_tools.py:59-91`，默认 2，可配排队/拒绝）；团队执行 `max_concurrent=4`、同 Agent 并行度 1（`orchestrator.py:5553-5557,5683-5692`）。
- 超时与重试：LLM `timeout=60, max_retries=2`（`core/llm.py:71-72`）；Java 回调 `timeout=10` + 指数退避（`services/java_callback.py:103-112,286-294`）；Effect 队列 `max_attempts=3`、1/3/9s 退避、达上限置 `dead` 并支持 `retry_dead`（`core/effects.py:221-223,451-498,606-627`）；子任务硬超时 600s（`orchestrator.py:5555`）；权限等待 120s 超时即 deny（`:3000,3123-3135`）。
- 降级：ASR 双通道，主通道可判定失败才切本地 SenseVoice（`services/asr.py:23-24`）；本地 LLM 兜底开关（`core/llm.py:54-62`）。
- 崩溃恢复：Effect 队列 SQLite WAL 跨重启重放（`effects.py:36`）；Java run watchdog 修正 running 悬空。

**差距**

- **TTS 无降级**：`services/tts.py` 仅 150 行，流式三处 `raise NotImplementedYetError`（`:88-96`），无本地/备用通道，云端 TTS 挂掉语音播报即断。
- **LLM 降级需人工开关且只覆盖 chat 档**：`local_llm_enabled` 默认 False，运行时失败不会自动切换；reasoning/vision 无兜底（`llm.py:24-28,54-62`）。
- **LLM 调用本身无全局限流/并发闸**（仅工具调用限流，`rate_limit.py` 只被 `tools/base.py` 调用）；多 Agent 并发下对上游的瞬时压力无保护。
- 限流键 `user_id` 恒为 0 占位（`rate_limit.py:84-87`），跨用户隔离只靠 agent 归属间接成立。

## 3. 可测试性（具备，7/10）

**具备的证据**

- Python：`pytest-collect.txt` 尾部 `1853 tests collected in 3.64s`；`ai-python/tests/` 下 93 个 `test_*.py`；收集无 error（grep 仅命中用例名中的 "error"）。含 MCP 真 fake server、WS 鉴权、限流等（如 `tests/test_ws_auth.py`）。
- 核心编排有专项测试：`tests/test_orchestrator.py` 987 行（25 个 test），`test_orchestrator_pet.py` 203 行；用 Fake 模型/Java 客户端（`test_orchestrator.py:49-119`）。
- Java：`backend-java/src/test` 99 个 `*Test*.java`。
- 前端：`frontend/tests` 41 个 vitest spec，`package.json:13-14` 有 `test/test:run`，`vitest.config.ts` 存在。
- 回归入口：`scripts/verify-{db,redis,runtime,m1,p1,p1-env,p2}.ps1` 共 7 个；`ai-python/evals/` 有 clarify/delivery/team driver 与 seed cases。

**差距**

- 无 CI 自动执行（见第 4 节），回归全靠人工跑 ps1/pytest。
- 无 pytest 分层配置：无 `pytest.ini/pyproject.toml` markers（grep 无 `[pytest]`/`[tool.pytest`），1853 用例单池，无法按 unit/integration/e2e 分级门禁。
- 无覆盖率门槛（无 `.coveragerc`/`--cov` 配置）；`orchestrator.py` 7296 行仅 ~1190 行专项测试，且以 Fake 为主，真链路覆盖存疑（建议 A6b/A3 交叉）。

## 4. 可部署性（部分具备，4/10）

**具备的证据**

- 依赖声明齐全：`ai-python/environment.yml`、`requirements.txt`、`backend-java/pom.xml`、`frontend/package-lock.json`、`desktop/package-lock.json`。
- 数据面容器化：`scripts/docker-compose.yml:14-53` 提供 MySQL 8.0 + Redis Stack，均带 healthcheck。
- 一键脚本丰富：`scripts/` 下 22 个 ps1，含 `dev.ps1`（起栈+应用迁移）、`stack.ps1`、`setup-new-machine.ps1`、`finalize-fresh-db.ps1`。
- 运维手册：`doc/环境恢复-重装系统.md` 542 行（实测结论、WSL2、镜像加速、启动验证、故障速查）。

**差距**

- **应用三件套无容器化**：全仓仅 `ai-python/sandbox/Dockerfile.{net,prebuilt}`（沙箱执行器），Python/Java/前端均无 Dockerfile；compose 只覆盖数据面。
- **无 CI/CD**：无 `.github/workflows`、无 Jenkinsfile/GitLab CI/Azure Pipeline（逐一 ls 均空）。
- **依赖不可复现**：`environment.yml` 除 `python=3.13` 与 `redis>=5.0` 外不 pin（`:15,48`）；`requirements.txt` 71 行仅 2 处 `==`，文件头自述"不写死版本、联调后回填"（`requirements.txt:10-13`）。
- 部署脚本全为 Windows PowerShell，无 Linux/服务器路径；`import-db.ps1:9` 明说 schema.sql 无 IF NOT EXISTS、重复导入报错。

## 5. 可扩展性（部分具备，6/10）

**具备的证据**

- 换模型集中在 `core/llm.py`（87 行）：角色→模型映射 `_ROLE_TO_MODEL`（`:24-28`），模型名全部走 settings，业务代码无硬编码（grep `qwen-` 仅命中 docstring）。
- 工具注册有单一目录：`app/tools/registry.py` 24 个 `ToolSpec`（`:106-379`）+ 独立实现模块 + `base.py` 统一门禁。
- MCP 半插件化：`app/mcp/runtime.py`（`McpRuntimeServer:69`、`McpToolSpec:100`、`register_verification_modes:404`）；`ag_mcp_enabled` 开启后把已加载 MCP 工具以 `mcp__server__tool` 合并进目录（`registry.py:396-416`）。

**差距**

- 加一个内置工具要同步：实现模块 → `registry.py` 导入+ToolSpec → 沙箱/权限白名单 → `database/seed.sql` skills → `contracts`（registry docstring 自述需与 seed.sql/Skills 页/契约对齐）→ 前端 Skills 展示，至少 5 处；且 **没有工具开发指南文档**（doc/ 下 grep "工具开发/新增工具" 无专门文档）。
- 换云厂商的成本不对称：LLM 只 1 处；但 ASR/TTS 走 dashscope 原生 WebSocket（README 明确"不能复用 OpenAI 兼容客户端"），换供应商须改 `services/asr.py`/`tts.py`。
- 模型档位是硬编码枚举 `Literal["chat","reasoning","vision"]`（`llm.py:22`），加档位要改代码。

## 6. 数据治理（部分具备，4/10）

**具备的证据**

- 迁移策略：`database/migrations/` 25 个文件、up/down 成对（如 `2026-11-26_tool_permission_requests{,_rollback}.sql`）；`dev.ps1:166` 建 `schema_migrations` 记录表，`:183-231` 按文件名去重应用。
- 保留策略：工具结果账本 `retention-days: 30` 可配、分批清理（`application.yml:218-230`、`callback/service/ToolResultLedgerRetitioner.java:39,90`）；账号软注销保留 30 天后物理清除（`auth/service/AuthService.java:92`）。
- 敏感处理：WS 握手 ticket/token 日志脱敏过滤器（`app/main.py:70-95`）；上下文索引片段 `scrub_secrets`（`app/context/security.py:92,262`）；`.env` 由 SecretStr 管理（baseline 已核）。

**差距**

- **无数据库备份/恢复方案**：scripts 与 doc 中 grep `mysqldump/备份` 无备份实现（仅 local-asr/stack 的环境变量备份逻辑）。
- **记忆无敏感过滤**：`app/core/memory.py`（1656 行）grep `敏感|sensitive|password|token|sk-` 全无命中；上一轮审计"记忆无敏感过滤"条目静态看仍成立（动态复核交 A3）。
- **日志保留失控**：无 RotatingFileHandler/logback 轮转；本地 `.run/` 已 112MB、仓库根残留 4 个 `.run-*.log`（每个约 176-180KB）。虽被 `.gitignore:10 (.run/)` 与 `:84 (*.log)` 挡住不入库，但无清理策略。
- `task_events` 只追加、无 TTL/归档（`schema.sql:902` 注释"只追加"），长期单表膨胀；`schema.sql` 与 `database/migrations` 双轨，schema.sql 是快照且不能重复导入（`import-db.ps1:9`）。

## 7. 文档完备度（部分具备，5/10）

**具备的证据**

- `README.md` 241 行：技术栈/版本/端口/关键约束/启动方式齐全。
- L1 治理成型：`doc/文档索引与效力等级.md` 240 行，定义 L1/L2/L3 效力与"禁止引用 L3"硬规则；`doc/架构决策记录.md` 698 行（D1-D40）；`doc/安全沙箱设计.md` 363 行；`doc/环境恢复-重装系统.md` 542 行运维手册；`doc/多Agent执行计划.md`。

**差距**

- **无工具开发指南**（上文第 5 节）；`ai-python/README.md` 仍停留 P1 骨架口径（baseline §六.1）。
- **索引自身漂移**：`doc/文档索引与效力等级.md` L1 清单写 "`database/schema.sql` | 17 张表的 DDL"，实际 `schema.sql` 35 个 CREATE TABLE（baseline §六.4 已核）。效力等级要求"新增/降级必须同步本表"，执行未落实。
- 版本口径冲突：README 自称 P4，`app/main.py:47` 仍 `PROJECT_PHASE = "P0"`，健康检查输出会对运维撒谎。

## 8. Findings（A6a-01 起）

| id | severity | claim | evidence | suggestion |
|---|---|---|---|---|
| A6a-01 | 高 | 无指标与告警体系，故障只能靠用户感知/看日志 | grep `prometheus|micrometer|actuator` 全仓无命中；`pom.xml:69-152` 无 actuator；仅 `main.py:297` `/health` | 最小集：Java actuator+micrometer、Python prometheus_client 暴露 /metrics；对 run 失败率、LLM 错误率、Effect dead 数、队列积压设阈值告警 |
| A6a-02 | 高 | 无 CI/CD，1853+99+41 用例与 7 个 verify 脚本无自动门禁 | 无 `.github/workflows`/Jenkinsfile/GitLab CI；回归入口仅 `scripts/verify-*.ps1` 人工执行 | 建最小 CI：pytest + mvn test + vitest + vue-tsc，PR 必须绿 |
| A6a-03 | 中 | 依赖未锁定，环境不可复现 | `environment.yml:15,48` 仅 python/redis 有约束；`requirements.txt` 71 行仅 2 处 `==`，文件头自述不 pin（`:10-13`） | 产出 lock（pip freeze / conda list --explicit / mvn versions:lock-snapshots），CI 用 lock 安装 |
| A6a-04 | 中 | 应用服务无容器化/无生产部署路径，脚本绑定 Windows | 仅 `ai-python/sandbox/Dockerfile.*`；`docker-compose.yml:14-53` 仅 MySQL/Redis；22 个 ps1 无 Linux 等价物 | 为 ai-python/java/frontend 补 Dockerfile 或提供 Linux 启动脚本；文档补生产部署一节 |
| A6a-05 | 中 | 语音/LLM 降级不完整：TTS 无回退、LLM 本地兜底需手动且仅 chat 档 | `tts.py:88-96` 三处 NotImplemented、全文 150 行无 fallback；`llm.py:54-62` 仅 `local_llm_enabled and role=="chat"` | TTS 增加备用通道或明确"不可用即静默+前端提示"；LLM 失败自动切换本地档并上报事件 |
| A6a-06 | 中 | 记忆系统无敏感信息过滤 | `app/core/memory.py` grep `敏感|sensitive|password|token|sk-` 无命中；`scrub_secrets` 仅用于 `context/index.py:327` 片段 | 写入/抽取前过 secrets+PII 检测，命中打标或拒绝入库，并补单测 |
| A6a-07 | 中 | 日志无轮转/保留策略，本地磁盘持续膨胀 | 无 RotatingFileHandler/logback 配置；`.run/` 112MB；根目录 4 个 `.run-*.log`（约 180KB/个）；`.gitignore:10,84` 仅防入库 | 统一结构化日志 + 轮转（按天/大小），清理 .run 历史，保留期写进运维手册 |
| A6a-08 | 中 | 无数据库备份与恢复演练 | scripts/doc grep `mysqldump|备份` 无备份实现；仅有迁移 up/down | 每日 mysqldump/快照 + 每季度恢复演练；把 `*_rollback.sql` 接入自动回滚流程 |
| A6a-09 | 低 | 扩展工具/模型需多点同步，且无开发指南 | `registry.py` 24 ToolSpec 与 seed.sql/契约/前端 Skills 需人工对齐（docstring 自述）；doc/ 无工具开发指南；`llm.py:22` 档位为硬编码 Literal | 写《工具开发指南》，把注册/门禁/契约/前端展示做成 checklist 或脚本校验 |
| A6a-10 | 低 | 测试无分层与覆盖率门槛，核心编排测试偏 Fake | 无 `pytest.ini/pyproject` markers；无覆盖率配置；`test_orchestrator.py` 987 行 vs `orchestrator.py` 7296 行，依赖 `_FakeChatModel/_FakeJavaClient`（`:49-119`） | 加 pytest markers（unit/integration/e2e）与 `--cov` 门槛；对 orchestrator 补真 HTTP 集成用例 |
| A6a-11 | 低 | 文档效力等级自身未执行，版本口径互相矛盾 | `doc/文档索引与效力等级.md` 称 schema.sql "17 张表"（实际 35 个 CREATE TABLE）；README P4 vs `main.py:47 PROJECT_PHASE="P0"` | 每次发版跑文档一致性检查（表数/阶段/端口），冲突以 L1 为准回改并留痕 |

## 9. 一周 ROI：只修 5 个（企业级视角）

> 排序原则：先建立"能发现故障、能自动拦截回归"的底座，再补可复现与部署，最后治理数据。

1. **CI 门禁（A6a-02）— 0.5~1 天，收益最大**：GitHub Actions/GitLab CI 跑 pytest(+1853)、mvn test(+99 类)、vitest(+41)、vue-tsc；一条流水线把现有测试资产变成资产而不是摆设。
2. **最小指标+告警（A6a-01）— 1~1.5 天**：actuator/prometheus_client 暴露 /metrics；4 条告警：run 失败率、LLM 错误率、Effect dead 数、watchdog 触发数。没有它，后面所有稳定性改进都不可验证。
3. **依赖锁定 + 可复现安装（A6a-03）— 0.5 天**：pip/conda lock + CI 用 lock 安装，消除"我这能跑"。
4. **日志治理（A6a-07，顺带 trace 关联）— 0.5 天**：JSON 结构化 + 轮转 + 清理 112MB `.run`；同时把 `correlation_id`/request_id 注入日志，补齐"能追一次调用"的最低要求。
5. **生产部署最小路径（A6a-04）— 1~1.5 天**：三件套 Dockerfile 或 Linux 启动脚本 + compose 一键起 + 文档一页；否则"企业级"只停留在开发机。

**备选（若权重偏数据面）**：用 A6a-08（备份+恢复演练，0.5 天）替换第 5 项；**不建议**一周内动记忆敏感过滤（A6a-06）——它需要产品口径（哪些算敏感、命中后拒绝还是脱敏），先出规则再改代码。