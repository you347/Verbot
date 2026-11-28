# A6 未完成项三级盘点（A6b：未完成 / 半成品 / 技术债）

> 审计日期：2026-11-27
> 范围：Verbot 主工作树 `C:\Users\Lenovo\Desktop\Verbot`（排除 node_modules/.venv/__pycache__/dist/target/.git/worktrees）
> 纪律：只读扫描（无 git 写、未进 worktree、未重启服务、未跑全量构建/测试）；本文件为本路唯一产出；临时目录 `.run/audit-2026-11-27/A6b/`
> 分工：本文只做"未完成/半成品/债务三级盘点"；企业级 7 项评估属 A6a，本文不写。

## 0. 方法与证据边界

| 手段 | 具体做法 | 覆盖 |
|---|---|---|
| 静态标记扫描 | `grep -rInE "TODO\|FIXME\|XXX\|HACK"` 分路径统计；再以 `placeholder/未接线/未实测/暂时/临时` 做二次筛，人工剔除 HTML `placeholder=` 属性与业务语义词（"临时目录/临时 Agent"） | 全仓 9 个一级目录 |
| 代码取证 | 打开命中位置上下文逐条复核（签名、异常分支、默认值、调用点） | 30 处 |
| 文档自述缺口 | `V2-E2E-2026-11-24.md §8`、`se/G3-产品验收清单.md §4`、`ag/report/V2-A1..B3` 未实测节、`p4/report/PET-*` 遗留节 | 见 §6 |
| 交叉核对 | 复用 `A2-report.md` A2-01~20 与 §5，但逐条回到源码核实；结论不一致处显式标注 | 见 §2 备注 |
| 未做 | 未起服务、未发 HTTP、未跑 pytest/mvn/vitest、未读 `.env` 值（仅凭 `config.py` 默认值） | — |

## 1. 结论速览

- **L1 共 15 条**，其中 1 条致命（出站 httpx 未隔离宿主 `NO_PROXY`，会让**全部 Java 回调＋TTS＋记忆回调**同时失效，且已有真机复现记录 G6-D3），5 条高危集中在"任务执行不可中断/不可恢复"（工具异常终止整任务、任意回复即确认、resume 不走 Effect 队列、无通用工具超时、exec 恒判 unverified）。
- **L2 共 14 条**，最重的是"长期记忆只写不读 + `memory_enabled` 是死配置"与"多 Agent 五件套（comm/team/delegate/mcp/context/snapshot）默认全关"——功能代码在，产品不可达。
- **L3 共 11 条**，企业级标配缺口集中：无 CI/CD、无监控告警、无应用容器化/多环境部署、无 SDK、无日志轮转、无备份演练、无压测、无 i18n、桌宠无自动更新。
- **代码债务密度不高**：生产代码仅 34 处 TODO/FIXME（Python 26 / Java 6 / 前端 2），测试代码 0 处；问题不在"标记多"，在"标记背后的功能缺口没被跟踪"。

## 2. L1 能跑但会翻车

> 判定口径：当前主链能跑通 happy path；边界条件（宿主环境、异常、断线、重启、并发）必挂或必错。

| ID | 严重度 | 位置 | 当前状态 | 翻车条件 | 工作量 | 优先级 |
|---|---|---|---|---|---|---|
| A6b-01 | 致命 | `ai-python/app/services/java_callback.py:142-146`；`ai-python/app/services/tts_providers.py:346`；对照 `app/tools/kwey_tools.py:60`（已正确 `trust_env=False`） | `httpx.AsyncClient(base_url=..., timeout=..., headers=...)` **未传 `trust_env=False`**，httpx 默认读取宿主 `HTTP(S)_PROXY/NO_PROXY` | 宿主 `NO_PROXY` 含 IPv6 字面量（如 `[::1]`）时，构造即抛 `InvalidURL: Invalid port: ':1]'` → run 起始/心跳/conversation/completion/memory 回调 **全断**，`task_runs` 恒 pending，90s 后被看门狗收口为 error；表现为「WS 说 done、DB 是 error」（`doc/电子规划/p4/report/PET-Wave5-G6-真壳验收.md` G6-D3 真机记录） | 1~3h | P0 |
| A6b-02 | 高 | `ai-python/app/core/orchestrator.py:2912`（`result = await handler(**tool_args, **injected)`）、`:2914-2924`（`except BaseException: ... raise`）、`:4528`（**只**捕 `PathNotAllowedError`） | 工具抛出的非路径类异常原样冒泡；仅"路径越界"会把纠错提示回灌给模型 | 任一工具 5xx/超时/参数错/上游断 → 整条任务终止为 error，已执行的 3 步白做；模型没有自我纠正机会 | 6~10h | P1 |
| A6b-03 | 高 | `ai-python/app/core/orchestrator.py:2195`、`:2256-2260` | `decision = {"confirmed": True, ...}` 恒为真 | 用户在计划确认卡里回「不行，改成只读」「换一个目录」，系统**照原计划执行**（会真实写文件/发外部请求） | 4~8h | P1 |
| A6b-04 | 高 | `ai-python/app/core/orchestrator.py:2261-2266`（代码注释自述） | resume 直连、**不落 Effect 队列**；注释原文"无幂等判定，重放会重复续跑；推迟到 V7" | Python 在 resume 过程中崩溃/重启 → 启动重放 Effect 时重复续跑同一任务（重复写文件/重复调用外部 API） | 8~16h | P1 |
| A6b-05 | 高 | 全仓仅 3 处超时：`orchestrator.py:3123`（审批 future）、`:6484`（team 批次）；`app/office/*`、`app/tools/file_tools.py` 为同步 IO 直接跑在事件循环线程 | 无"每工具超时"通用机制；Office/文件读写阻塞 event loop | 大 xlsx/网络盘上 `office_read` 卡 30s → 整个 Python 进程 WS 心跳停摆，前端判失联；team 之外的单工具无超时保护 | 6~12h | P1 |
| A6b-06 | 高 | `ai-python/app/core/verify_policies.py:8`、`:13`、`:103-104`、`:151` | `code_exec/shell_exec` 无只读探针 → 恒 `unverified` → `blocks_completion=True` | 凡使用 exec 的任务**永远不会被判 done**，只会 error；`sandbox_enabled` 又是默认 False，等于该工具链两头堵 | 4~8h | P1 |
| A6b-07 | 中 | `ai-python/app/core/orchestrator.py:2981-2983`（`if not task_id or state is None: return "allow_once"`） | 无任务上下文时高风险工具直接放行 | 内部接口/直调/单测路径（不受主链 task_id 保护）调用高风险工具 → 无审批即执行（A2-06 同源，已核实代码仍在） | 2~4h | P1 |
| A6b-08 | 中 | `frontend/src/stores/auth.ts:214`（TODO(P1) 原文） | 无 `expires_in` 自动 refresh；`restoreSession` 失败一律清会话 | 长会话/夜间挂机后 token 过期 → 用户被踢回登录页，进行中的 WS 任务视图丢失（Python 侧任务仍在跑） | 4~6h | P2 |
| A6b-09 | 中 | `backend-java/src/main/java/com/verbot/auth/service/WsTicketService.java:55`（注释自述"轻量进程内限流，多实例不共享"） | 单实例内存计数 | 扩到 2 个 Java 实例后限流形同虚设（A2/A3 报告均标"未实测多 worker"） | 6~10h | P2 |
| A6b-10 | 中 | `backend-java/src/main/java/com/verbot/auth/controller/AuthController.java:150`（TODO(P1) 原文） | 直接取 `request.getRemoteAddr()` | 部署在 Nginx/反代后：所有用户同 IP → 登录限流误伤、审计日志 IP 全为 127.0.0.1 | 1~2h | P2 |
| A6b-11 | 中 | `ai-python/app/services/team_run.py:50`（`PARENT_TIMEOUT_SECONDS = 1800.0`）、`:9`（单成员 600s）；`backend-java/.../TaskRunWatchdog.java:30`（`stale-seconds:90`） | 父任务 30 分钟预算；团队父任务不建 run/不发心跳（A2-05，已核实预算与看门狗阈值） | 团队跑 >90s 且父任务无心跳 → 被失联看门狗收口为 error，前端团队面板状态与 Python 实际执行分叉 | 6~10h | P2 |
| A6b-12 | 中 | `doc/电子规划/ag/report/V2-E2E-2026-11-24.md §8.6` | `POST /callback/notifications` 稳定 400，**至今未定位** | Effect 重放与任务 notify 静默失败 → 前端无通知、失败无感知（只落 Python 日志） | 3~6h | P2 |
| A6b-13 | 中 | `V2-E2E-2026-11-24.md §8.7`；`ai-python/app/workspace/manifest.py:7`（manifest 只记路径） | 快照未绑定 output hash/归属 | 输出文件被覆盖后，快照成为孤儿；回滚可能把 A 任务的产物还原进 B 任务目录 | 6~10h | P3 |
| A6b-14 | 中 | `V2-A2-报告.md §7`、`V2-E2E §8.3`（3 个 skip：`WorkspacePathGuardTest`/`CallbackOutputBoundaryTest`/`OutputServiceImplBoundaryTest`） | Windows 本机无法建 symlink/junction，逃逸用例**从未在真环境跑过** | Linux/macOS/网络盘部署时 symlink 逃逸防护是否生效 = 未知（安全边界只做了 lexical + toRealPath 静态推理） | 4~6h | P3 |
| A6b-15 | 低 | `ai-python/app/tools/registry.py:144-190` 及各 handler 签名 | **观察项**：A2-01 称"10 个工具一旦调用必抛 TypeError"；我逐个复核 `file_search/file_read/file_write/office_docx_write/office_xlsx_write/office_read/kwey_search/code_exec/shell_exec/daymind_*` 签名，**均显式接收 `workspace_path` + `agent_id`**，注入点 `orchestrator.py:2912` 不会因这两个键报错 → 静态无法复现 | 残留风险改为"参数名漂移"：只有 office 3 个工具定义了 `input_schema`，其余靠 `parameters` 字典生成，LLM 传 `file_path`/`description` 等别名时才会 TypeError | 2~4h（补一条"registry vs handler 签名一致性"单测即可封口） | P3 |

**L1 汇总工作量**：约 59~105 人时（≈ 8~13 人日）。

## 3. L2 半成品

> 判定口径：有壳无芯、有芯无口（未接线）、或写了默认关闭导致产品不可达。

| ID | 位置 | 当前状态 | 缺什么 | 工作量 | 优先级 |
|---|---|---|---|---|---|
| A6b-16 | `ai-python/app/core/memory.py`（1656 行，四象限全有）；`orchestrator.py:802,1093` 仅"抽取"；`schemas/internal.py:109` `memory_enabled` 全仓**唯一出现处** | 长期记忆**只写不读**；记忆开关是死配置 | ① 任务开始时按 query 召回长期记忆注入 system prompt；② 让 `memory_enabled` 真正参与读写；③ 上下文 token 级压缩（当前无） | 24~40h | P1 |
| A6b-17 | `ai-python/app/services/tts.py:70-100`（`StreamingTtsSession` 四个方法全 `raise NotImplementedYetError`） | 流式 TTS 是空壳；当前整段合成后一次性返回 | 按 ADR D31 打通"边合成边播"（WS 分片 + 前端流式播放） | 24~40h | P2 |
| A6b-18 | `ai-python/app/core/comm/hub.py:433-462`（`_AllowAllPermission` 恒 True / `_EchoDispatcher` 回显 / `_PassThroughValidator` 恒 True） | Agent 通信中心是"默认放行+回显"的演示壳，未接主链、无 Java 调用方 | 真实 `comm_permissions` 策略、真实 capability 契约校验、真实分发器 | 24~40h | P2 |
| A6b-19 | `ai-python/app/core/config.py:271-305`：`ag_snapshot_enabled=False`、`ag_mcp_enabled=False`、`ag_context_enabled=False`、`ag_subagent_delegate_enabled=False`、`ag_team_enabled=False`；`:176` `sandbox_enabled=False` | 多 Agent 五件套 + 沙箱**默认全关**；代码真实存在、测试通过，但开箱不可用 | 产品化默认值决策 + 首次启动引导 + 关闭态 UI 明确提示（现在用户看不到"团队"为何不可用） | 8~16h | P1 |
| A6b-20 | `ai-python/app/tools/registry.py:26`、`:102`（`TODO(P1)：与 database/seed.sql 的 skills 种子及 Skills 页面清单对齐后冻结完整列表`） | 工具清单未冻结；Office 3 个 + DayMind 7 个已注册但不在 skills 种子（A2-09） | 启动自检"已注册工具 vs skills 表"差集告警 + seed 补齐 | 4~8h | P2 |
| A6b-21 | `backend-java/.../auth/service/VerificationCodeSender.java:10`、`VerificationCodeServiceImpl.java:69`、`SmtpVerificationCodeSender.java:23` | 仅邮箱通道；短信（PHONE）分支显式抛"P3 未实现" | 短信服务商接入 + 频控 + 模板审核 | 16~24h | P3 |
| A6b-22 | `ai-python/app/schemas/voice.py:17-21`（TODO 称"`contracts/openapi/` 目前未定义语音接口"）vs `contracts/openapi/python-voice.yaml:93,129,168` | **过期 TODO**：契约已有 ASR/TTS/wake 三路径，注释仍在说没有 | 删漂移注释 + 补齐鉴权通道说明 | 1~2h | P3 |
| A6b-23 | `ai-python/app/schemas/callback.py:85`（`TODO(P1)：契约中 metadata 引用 ConversationMetadata，其字段明细未逐字给出`） | 回调 metadata 用宽松 dict 兜底 | 契约补字段明细 + pydantic 严格模型（现在上游加字段/改名不会报错） | 3~6h | P3 |
| A6b-24 | `doc/电子规划/se/G3-产品验收清单.md:123-128` | 纯核心已落（verify.py/product_eval.py），**P1~P8 八项数值门槛全部未实测**；缺"谎报成功"负例、缺真实 Kwey/DayMind 回读、缺真实评测集 | ① 采基线；② 造"模型声称写完但文件没变"的负例；③ 评测集 + 数据采集管线 | 40~80h | P1 |
| A6b-25 | `frontend/src/composables/useDictation.ts:15`、`:116`（注释自述"真正的临时转写要等后端流式 ASR"） | 听写只有"整段非流式"，`partial` 无内容 | 后端流式 ASR 分片下发 + 前端增量渲染 | 16~24h（依赖 A6b-17 同类流式改造） | P2 |
| A6b-26 | `doc/电子规划/p4/report/PET-Wave5-G6-真壳验收.md` G6-D1；`frontend/src/stores/pet.ts:200`（`move_to` 仅被导出，`PetWindow.vue:337` 走的是直接 `pet_move_to`） | ① hit-test 冷启动停 55%/90% 保守矩形、待机 10s 不刷新 → "下摆点不到/空气可点"；② `move_to`（400ms 平滑吸附）**无运行时调用者** | ① PetWindow 加 500ms~1s 低频几何上报；② 把 `move_to` 接进吸附/回弹路径或删除（避免误判"有动画能力"） | 8~16h | P2 |
| A6b-27 | `V2-E2E-2026-11-24.md §8.4/§8.5` | 真下载 `<a download>` 未点；Chrome/WebView2 内建 PDF 查看器未确认渲染 | 真机点一次 + 截图留证即可 | 2~4h | P3 |
| A6b-28 | `doc/电子规划/ag/report/G-B2-StageB-报告.md:40` | 团队异步 `send/wait` 未实现，`send` 复用 input/steer、`wait` 靠客户端轮询 | 补 wait 的服务端长轮询/订阅 | 16~24h | P3 |
| A6b-29 | `ai-python/app/main.py:47`（`PROJECT_PHASE = "P0"`）；`ai-python/app/routers/internal.py:23`（"P0 为工程准备阶段，编排能力属 TODO(P1)…占位方法抛 NotImplementedYetError"） | 阶段文案与实际能力（AG V2 Phase B / P4）差 2~4 个阶段；`/health` 对外自报 P0 | 统一阶段常量 + 清理 12 处过期 TODO 文档块（Python 26 处 TODO 中约一半属此类） | 2~4h | P3 |

**L2 汇总工作量**：约 189~324 人时（≈ 24~41 人日）。

## 4. L3 完全没做

> 判定口径：企业级 Agent 系统标配，本仓**零代码/零配置**（不是"关着"，是"不存在"）。已用文件系统与依赖清单双重确认。

| ID | 能力 | 现状证据 | 缺什么 | 工作量 | 优先级 |
|---|---|---|---|---|---|
| A6b-30 | CI/CD | 无 `.github/`（`ls -a .github` 空）；无 `.gitlab-ci.yml`/`Jenkinsfile`；唯一"流水线"是 7 个手工 `scripts/verify-*.ps1` + `dev.ps1` | PR 门禁（pytest 93 文件 / mvn 98 测试类 / vitest 41 个 spec + vue-tsc）、构建产物、自动部署 | 24~40h | P0 |
| A6b-31 | 监控告警 | `pom.xml` 无 actuator/micrometer/prometheus；`ai-python` 依赖无 opentelemetry/sentry；仅 `GET /health`（`main.py:297-320`、`HealthController.java:36`） | 指标端点（任务成功率/时延/队列深度/LLM token/工具失败率）、告警规则、看板 | 40~80h | P1 |
| A6b-32 | 多环境部署/容器化 | `scripts/docker-compose.yml` **只有 mysql + redis**（`:15,:42`），无 ai-python/java/frontend 服务、无 Dockerfile、无 k8s manifest、无 staging/prod 配置分层 | 三服务镜像 + compose/k8s + 环境变量分级（dev/test/prod）+ 回滚 | 60~120h | P1 |
| A6b-33 | 开放 API / SDK | `contracts/openapi/*.yaml` 契约齐全（java-api/python-internal/python-voice），springdoc 仅生成 `/swagger-ui.html`（pom.xml:142-146）；无任何 SDK/客户端生成 | Python/TS SDK、版本化与弃用策略、第三方接入示例 | 32~56h | P2 |
| A6b-34 | 日志治理 | 无 `logback-spring.xml`/`logback.xml`；无轮转、无结构化 JSON、无 traceId 贯穿（有 `run_id` 但只进 DB，不进日志字段） | 轮转+归档、JSON 结构化、trace_id/run_id 注入 MDC、采集（Loki/ELK） | 16~32h | P1 |
| A6b-35 | 备份/容灾 | `database/backup/` 仅 1 个手工 `tasks-backup-2026-10-17.json`；无定时 mysqldump、无恢复演练脚本 | 定时全量+增量备份、恢复演练、RPO/RTO 定义 | 16~24h | P2 |
| A6b-36 | 压测/容量基线 | 全仓无 locust/k6/JMeter（`find` 命中均为 `.playwright-cli` 截图）；无并发任务数/WS 连接数基线 | 压测脚本 + 容量报告（N 并发任务的 P95 时延、内存曲线） | 24~40h | P2 |
| A6b-37 | 国际化 | `frontend/package.json` 无 `vue-i18n`；`frontend/src/locales`/`i18n` 不存在；中文硬编码遍布视图与 Java 错误消息 | i18n 框架 + 文案抽取 + 后端错误码化（当前错误消息直接中文串） | 40~80h | P3 |
| A6b-38 | 桌面自动更新/签名分发 | `desktop/src-tauri/tauri.conf.json` 无 `updater` 配置；无签名/公证脚本 | 更新通道 + 签名 + 灰度 | 24~40h | P2 |
| A6b-39 | 崩溃/前端错误上报 | 无 Sentry/Rollbar；`console.warn` 即终点（如 PET-20 的"连续 5 次拒绝打一条 warn"） | 前后端异常采集 + sourcemap + 告警聚合 | 16~24h | P2 |
| A6b-40 | MQTT 硬件链路 | `contracts/mqtt/topics.md` 有契约；`scripts/docker-compose.yml:61-62` broker **被注释**；`grep mqtt` 在 `ai-python/app`、`backend-java/src/main`、`frontend/src` **仅 2 处注释引用，零实现** | P5 阶段能力，当前 only 契约 | 明确延后（P5，不计入本轮债务） | P4 |

**L3 汇总工作量（不含 A6b-40）**：约 292~512 人时（≈ 37~64 人日）。

## 5. TODO/FIXME 扫描统计

### 5.1 原始命中（含 `placeholder`/`未接线`/`未实测`/`暂时`/`临时` 等泛词）

| 路径 | 命中行数 | 说明 |
|---|---|---|
| `ai-python/**` | 56 | 其中约 30 条是"临时文件/临时 Agent/临时目录"等**业务语义正向用法**，非债务 |
| `backend-java/**` | 92 | 其中 6 条是 SQL `placeholders` 变量名，非债务 |
| `frontend/**` | 88 | 其中 **86 条是 HTML `placeholder=` 属性**（表单提示），非债务 |
| `scripts/` | 11 | 多为"临时目录/暂时不可用"业务文案 |
| `desktop/` | 3 | 均为业务文案 |
| `contracts/`、`database/` | 0 | — |

> 结论：泛词扫描噪声率 ≈ 80%，**不能**用原始命中数评估债务。

### 5.2 精确统计（仅 `TODO|FIXME|XXX|HACK`）

| 路径 | 命中 | 代表位置 |
|---|---|---|
| `ai-python/app` | 26 | `core/orchestrator.py:537,611,2195,2256`；`services/tts.py:73,87,91,95,99`；`tools/registry.py:26,102`；`routers/internal.py:23`；`routers/ws.py:425`；`schemas/voice.py:17`；`schemas/callback.py:85`；`schemas/internal.py:93`；`safety/sandbox_guard.py:104`（已闭环标 TODO） |
| `backend-java/src/main` | 6 | `auth/controller/AuthController.java:38,55,150`；`auth/service/AuthService.java:23`；`auth/dto/request/LoginRequest.java:15`；`common/config/JacksonConfig.java:32` |
| `frontend/src` | 2 | `stores/auth.ts:214`；`ws/client.ts:1073` |
| `ai-python/tests`、`backend-java/src/test`、`desktop/src-tauri/src`、`scripts`、`database`、`contracts` | **0** | 测试与基础设施零 TODO（正向信号） |
| **合计（生产代码）** | **34** | — |

### 5.3 标记质量：约 12/26 条 Python TODO 属"过期未删"

- `schemas/voice.py:17` 说"契约未定义语音接口"，实际 `contracts/openapi/python-voice.yaml` 已有 3 条路径（`:93,:129,:168`）。
- `routers/internal.py:23` 说"编排能力属 TODO(P1)、占位抛 501"，实际 orchestrator 7296 行已全量实现。
- `routers/ws.py:425` 说"`WS_ALLOWED_ORIGINS` 应迁入 Settings，但该文件已存在且禁止改写，故暂以环境变量承载"——`config.py` 现为可扩展的 pydantic-settings（`:115` 已有同类开关 `ws_allow_jwt_query`），"禁止改写"的理由已过期。
- `safety/sandbox_guard.py:104` "TODO(P2) 已闭环"——语法上仍是 TODO，语义已关闭。
> 影响：读者/新人按 TODO 判断进度会系统性低估完成度，也掩盖真正的 12 条未完成项（A6b-05/16/17/20/22/23 等）。

## 6. 文档自述缺口清单（原文取证）

| # | 来源 | 原话/要点 | 映射 |
|---|---|---|---|
| 1 | `V2-E2E-2026-11-24.md §8.1` | "A3 活动任务断线：无活动消息/步骤/pending 审批时的全量合并一致性未验证" | A6b-09 关联，L1 未实测 |
| 2 | `§8.2` | "A1 断线/刷新补拉：未做审批等待中断网/刷新后从 pending API 恢复弹窗的真 DOM 验证" | L1 未实测（审批链路） |
| 3 | `§8.3` | "A2 symlink/junction：本机无法创建链接，沿用 3 个 skip；未在 Linux/macOS/网络盘复测" | **A6b-14** |
| 4 | `§8.4` | "B3 真下载：受 in-app browser hidden 限制未执行 `<a download>` 点击" | **A6b-27** |
| 5 | `§8.5` | "PDF 查看器：iframe blob 已挂载，未人工确认 Chrome/WebView2 内建查看器渲染" | **A6b-27** |
| 6 | `§8.6` | "通知回调 400：启动 Effect 重放与任务 notify 有 400 日志（既有），未定位" | **A6b-12** |
| 7 | `§8.7` | "孤儿快照风险：未修产品语义，建议后续卡把快照绑定 output hash/归属" | **A6b-13** |
| 8 | `se/G3-产品验收清单.md:123-128` | "未落：真实后端「谎报成功」负例、真实 Kwey/DayMind 服务回读、真实评测集与数据采集；P1-P8 数值门槛仍未实测，P4 不宣称整体通过" | **A6b-24** |
| 9 | `se/G3...:22` | "建议门槛 ≥80%（未实测，待 G3 基线校准后冻结）" | A6b-24 |
| 10 | `V2-A1-报告.md:97,155` | "Python 重启后审批行为未实测；审批 Future 丢失仅能标 expired，不做 run 自动 resume" | A6b-04 同源 |
| 11 | `V2-A3-报告.md:210,245` | "cursor 仅内存（localStorage 方案未实现）；真实断线/多 worker/极端乱序仍未实测" | A6b-09 |
| 12 | `V2-A6-报告.md:227-228` | "时钟偏差对 ≤60s ticket 的影响未实测；Redis 故障的真实 fail-closed/恢复未实测（单测用桩）" | L1 未实测 |
| 13 | `G-B2-StageB-报告.md:40` | "异步 send/wait 未实现；send 复用现有 input/steer，wait 客户端轮询" | **A6b-28** |
| 14 | `G-B2-报告.md:44,114` | "agent_event_log 迁移半应用（`skipped_object_errors=2`），task_events 仍旧 7 列、task_event_streams 不存在 → 建任务 500" | **已修复**：现 `schema.sql:902-925` 已有 `task_event_streams` 与扩展列；遗留"迁移记录与实际 schema 一致性无校验"（归 A6b-35） |
| 15 | `G-A3-报告.md:261` | "AG-6 只到设计（890 行）；task_events 的 L1 DDL/契约/投影未落" | **部分已落**（DDL/表已在），投影与契约部分见 A6b-24 |
| 16 | `p4/report/PET-Wave5-G6-真壳验收.md` G6-D1/D3 | D1："待机 10s+ 不刷新，5 帧 IPC 偏差 11.0~16.7px 全 >8px，用户可见下摆点不到/空气可点"；D3：见 A6b-01 | **A6b-26 / A6b-01** |
| 17 | `p4/report/PET-11-报告.md:7-8` | "V-1（100% 缩放）未实测 → 用户裁决：本项不做，判环境不可达/豁免；V-5 双屏 `monitor_count=1` 未实测" | 豁免/未实测，不计债务 |
| 18 | `p4/report/PET-12-报告.md:352` | "AS-1 的 C-1~C-5 固定脚本未实测（无音频注入手段）" | 后由 `PET-12-AS1-补测报告.md` 用合成语音补齐，**不覆盖真人发声** |
| 19 | `p4/report/PET-4-报告.md:266-273` | "真实 ASR 中文识别准确率/60s 自动停/IME 组合期插入/空识别 四项未实测（仅代码级）" | A6b-25 关联 |
| 20 | `p4/report/PET-17-报告.md:109,167` | "`Voice.vue` 收敛到 `utils/audio.ts` 保持未勾 = 待补" | 待核（本轮未复验） |
| 21 | `p4/report/PET-5-报告.md:13` | "`report/P4-B-报告.md` 至今仍未落库" | **仍然缺失**（`ls doc/电子规划/p4/report/` 只有 P4-A/P4-C），属交付文档缺口 |
| 22 | `p4/report/P4-C-报告.md:19,332` | "本地 LLM 可用（断网三用例）未实测：本机无 llama-server.exe、全盘无 *.gguf" | 未实测（环境缺件），非代码债 |

## 7. 最小补完路线（一周内先修 5 个，按 ROI 排序）

| 序 | 事项 | 对应 | 工时 | ROI 理由（一句话） |
|---|---|---|---|---|
| 1 | `httpx.AsyncClient(..., trust_env=False)` 三处补齐（java_callback / tts_providers / 任何内网 client），并把构造失败改成结构化告警 | A6b-01 | 2h | 1 行改动消除"整个回调面全断 + WS 与 DB 状态矛盾"的致命故障，已有真机复现，投入产出比全项目最高 |
| 2 | 工具执行兜底：`except PathNotAllowedError` 扩为"路径类可回灌 + 其余异常转 ToolMessage 让模型自我纠正"，并给每工具加 120s `wait_for` | A6b-02 + A6b-05 | 10h | 一次改动同时消灭"整任务白做"和"单工具拖死事件循环"两类高发翻车 |
| 3 | 计划确认分支真正解析"确认/拒绝/改计划"，拒绝走 cancel、改计划回 plan 节点 | A6b-03 | 6h | 当前任何回复都会触发真实写文件/外部请求，是唯一"会造成不可逆副作用"的语义缺陷 |
| 4 | 建最小 CI（Python pytest 子集 + Java 定向 + 前端 vue-tsc/vitest + 一键脚本），PR 必过 | A6b-30 | 16h | 没有门禁时上面 3 项的修复随时被下一次合并打回；它是所有后续修复的复利底座 |
| 5 | 记忆召回接线 + `memory_enabled` 生效（先只做"任务开始注入 top-k 长期记忆"） | A6b-16 | 24h | 产品宣称的"记忆"目前对回答零影响，补最小闭环即可让四象限记忆从"数据表"变成"能力" |

> 一周总量 ≈ 58h（≈ 7.5 人日），可覆盖 1 致命 + 3 高危 + 1 战略底座。
> 若只能做 1 件：**做第 1 项**（2 小时）。

## 8. 回传字段 1~8

```text
1. reporter: A6b（A6 拆分分身，仅负责"未完成/半成品/债务三级盘点"）
2. audit_time: 2026-11-27（本机时区）
3. methods_used:
   - 静态标记扫描：grep -rInE "TODO|FIXME|XXX|HACK" 分 9 个路径统计（含测试/非测试区分）；
     二次筛 placeholder/未接线/未实测/暂时/临时 并人工剔除 HTML placeholder 属性与业务语义词
   - 代码取证：逐条打开命中处上下文（签名/异常分支/默认值/调用点），共 30 处；
     关键复核 orchestrator.py:2912/4528/2195/2256/2981、java_callback.py:142、tts_providers.py:346、
     tts.py:70-100、comm/hub.py:433-462、config.py:271-305、verify_policies.py:8-151、
     memory 相关 orchestrator.py:802,1093 + schemas/internal.py:109、team_run.py:50、TaskRunWatchdog.java:30
   - 设施存在性核验：ls/find .github、Dockerfile/k8s、pom.xml(actuator/springdoc)、requirements(opentelemetry/sentry)、
     frontend/package.json(vue-i18n)、tauri.conf.json(updater)、database/schema.sql(task_events/task_event_streams)、
     docker-compose.yml 服务清单
   - 文档自述缺口：V2-E2E-2026-11-24.md §8、se/G3-产品验收清单.md §4、ag/report/V2-A1/A2/A3/A6、G-B2、G-A3、
     p4/report/PET-1..24 与 Wave4/5 真壳验收；交叉核对 A2-report.md A2-01~20 与 §5
   - 未做：未起服务、未发 HTTP、未跑 pytest/mvn/vitest、未读 .env 值（契约/默认值判据）
4. evidence_quality: B
   （B 的理由：全部结论有文件:行号；但 A6b-01 的"必挂"依赖宿主 NO_PROXY 特定取值，我本人未在真机复现（引用 G6-D3 已复现记录）；
     A6b-15 明确写了"A2-01 静态不可复现"的保留；p4 桌面类缺口多为"未实测"而非代码缺陷，需现场复测确认）
5. findings: 见 §2/§3/§4 共 40 条（L1 15 / L2 14 / L3 11），编号 A6b-01 ~ A6b-40；
   每条含 位置 / 当前状态 / 翻车条件或缺什么 / 工时粗估 / 优先级。摘最高 5 条：
   - A6b-01 致命 出站 httpx 未 trust_env=False（java_callback.py:142-146、tts_providers.py:346）→ NO_PROXY 含 IPv6 时全部 Java 回调/TTS 断，1~3h，P0
   - A6b-02 高 工具异常仅捕路径越界（orchestrator.py:4528 vs :2912/2914-2924）→ 任一工具异常整任务终止，6~10h，P1
   - A6b-03 高 计划确认恒 confirmed=True（orchestrator.py:2195,2256）→ 用户说"改一下"仍按原计划真实写盘，4~8h，P1
   - A6b-04 高 resume 不落 Effect 队列（orchestrator.py:2261-2266 注释自述）→ 重启后重复续跑，8~16h，P1
   - A6b-16 高 长期记忆只写不读 + memory_enabled 死配置（orchestrator.py:802,1093；schemas/internal.py:109 全仓唯一出现）24~40h，P1
6. confidence: 中高
   - 高：L1 中 A6b-02/03/04/05/06/07、L2 中 A6b-16/17/18/19/20/22/29、L3 全部（均为文件系统/依赖清单直接证据）
   - 中：A6b-01（依赖宿主环境变量，代码可证"未设 trust_env"，真机复现引自 G6 报告）
   - 低/待复现：A6b-15（A2-01 的"10 工具必 TypeError"在签名层不可复现，已改为参数名漂移观察项）
   - 不确定：p4 桌面类"未实测"是否已由后续卡补测（本轮未复验 PET 全链）；G3 P1-P8 是否已有未落库的实测数据
7. open_questions（需总控裁定）:
   (1) A2-01 与我复核结论冲突（10 工具必 TypeError vs 9 个签名均兼容注入）——是否需要 A2 作者复现一次调用栈？若 A2 正确，则应升回 L1 致命并排在补完路线第 1 位。
   (2) 多 Agent 五件套默认全关（A6b-19）是"产品决策待开"还是"没收口"？若是后者，L2 工作量需翻倍（含 UI 与文档）。
   (3) L3 中 A6b-30 CI/CD 是否本轮审计后的第一优先投入？我按 ROI 排在第 4，若总控认为"无 CI 则一切修复不可持续"，建议提到第 1~2 位。
   (4) A6b-40 MQTT（P5 占位）是否计入债务？我按"按设计延后"处理，未计入 L3 总量。
8. raw_report: doc/audit_2026-11-27/A6-inventory.md（本文件，含 L1/L2/L3 三张表 + TODO 统计 + 文档缺口 22 条 + 最小补完路线）
```