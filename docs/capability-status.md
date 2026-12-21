# 能力开关状态表

> 真源：`ai-python/app/core/config.py`（字段默认值）与 `ai-python/.env.example`（部署模板）。
> 更新时间：2026-12-21。改默认值或新增开关时请同步本表与 `tests/test_demo_baseline.py`。

## 开箱即用演示基线

本地演示配置（`ai-python/.env.example`）默认 `VERBOT_DEMO_BASELINE=true`，
一键打开下表的 4 项基线能力；单独开关若被显式配置（环境变量 / `.env` / 构造参数），
以显式值为准，可用于单项回滚。部署模板 `deploy/.env.example` 保持 `false`。

| 开关 | 默认（代码） | 演示基线 | 说明 |
|---|---|---|---|
| `memory_extraction_enabled` | off | **on** | 任务收尾抽取私有/共享长期记忆（每轮额外一次 LLM 调用；失败 fail-soft） |
| `memory_recall_enabled` | off | **on** | 任务开始时召回私有/共享长期记忆并注入 system prompt |
| `context_compression_enabled` | off | **on** | 模型调用前按 token 水位压缩更早的 assistant/tool 正文（system/user/最近 N 条不动） |
| `ag_subagent_delegate_enabled` | off | **on** | 父 Agent 可经 `delegate` 工具派发子 run（上下文隔离默认开） |

## 当前 off / shadow 能力状态

| 能力 | 配置键 | 默认 | 状态 | 影响 / 启用方式 |
|---|---|---|---|---|
| 权限策略 | `ag_permission_enabled` / `ag_permission_enforce_mode` | `true` / `enforce` | **on** | 只收紧不替代 guard；回滚 `AG_PERMISSION_ENFORCE_MODE=shadow`（只记录不拦截） |
| 真实 token 计量 | `app.context.tokenizer`（Qwen tokenizer） | 启用 | on | 压缩/预算/配方 manifest 按真实 Qwen token 计数，替代 chars/4；缺词表回退 CJK 启发式 |
| 工具账本 + 水合 | `tool_ledger_enabled` / `context_ledger_hydration_enabled` | `true` | on | 折叠/滑出/压缩产生的负债可用 `tool_result_read` 偿还 |
| 上下文配方 | `context_recipe_enabled` | `true` | on | 只记录 manifest/recipe hash，不改写 prompt |
| 补账提示 | `context_debt_hint_mode` | `shadow` | **shadow** | 只计量与记录，不注入提示；可切 `inject` |
| Context Lint | `context_lint_mode` | `shadow` | **shadow** | 只读 finding 与指标；`block` 仅对白名单码生效（默认未开） |
| 工作区上下文 AG-2 | `ag_context_enabled` | `false` | **off** | Rules/AGENTS.md + 工作区索引注入；按需开启 |
| MCP 运行时 | `ag_mcp_enabled` | `false` | **off** | 需配置 `ag_mcp_servers_json`；无 server 时不空转 |
| 工作区快照 | `ag_snapshot_enabled` | `false` | **off** | 仅 `file_write` 写 `<output>/.verbot/snapshots` |
| 写类子 run worktree | `ag_subagent_worktree_enabled` | `false` | **off** | delegate 请求 `isolation=worktree` 时启用独立 git worktree |
| 团队方案 | `ag_team_enabled` | `false` | **off** | team-plan / team-run 端点；关闭时返回 `team_disabled` |
| 上下文交接 | `context_handoff_enabled` | `false` | **off** | Handoff 契约生产/消费（≤16KB）；Gate 通过后再开 |
| 工具执行账本 | `tool_exec_ledger_enabled` | `false` | **off** | 写 Java `tool_executions`（幂等键/attempt/终态） |
| 只读瞬态重试 | `tool_readonly_retry_enabled` | `false` | **off** | 只读且 transient 错误最多 3 次；exec/delegate/MCP/写不重试 |
| Effect resume | `VERBOT_EFFECT_RESUME_ENABLED` | `false` | **off** | 恢复重挂先落 resume Effect 再执行（H3-03） |
| Autonomy Kernel | `autonomy_enabled` | `false` | **off** | 关闭时 inbox/outbox 内部端点 503，outbox 投递器不启动 |
| DayMind 到期入队 | `daymind_inbox_enabled` | `false` | **off** | 到期事件 → Autonomy Inbox |
| DayMind CRUD 变更 | `VERBOT_DAYMIND_CHANGES_ENABLED` | `false` | **off** | ChangeLog/Webhook → Autonomy Inbox |
| 主动提醒 | `proactive_enabled` | `true` | on | 任务结束小结 + 18~48 分钟后回顾 |
| 主动提醒走 outbox | `proactive_use_outbox` | `false` | **off** | true 时写 Java `agent_outbox` 由投递器发送 |
| 本地语音通道 | `asr_local_base_url` | 空 | off | 留空 = 本地通道未配置，给出明确不可用错误 |
| 本地兜底模型 | `local_llm_enabled` | `false` | **off** | llama.cpp / Gemma 本地兜底 |
| 向量化 | `bailian_embedding_enabled` | `false` | **off** | 记忆中/向量检索需要；缺 key 时显式报错 |
| 学习反馈闭环 | `learning_feedback_enabled` | `false` | **off** | LA-1：终态信号采集与记忆效用回写；关闭时零调用零事件 |
| 效用重排 | `memory_utility_rerank_mode` | `shadow` | **shadow** | LA-1：`off/shadow/enforce`；仅学习反馈开启且召回开启时有效；默认 shadow 不改注入内容 |
| 混合检索（FTS+向量） | `memory_fts_enabled` / `memory_hybrid_mode` | `false` / `shadow` | **off / shadow** | LA-2：MySQL FULLTEXT ngram + RRF；关闭时沿用纯向量基线 |
| 终态 Reflect | `reflection_enabled` | `false` | **off** | LA-2：任务终态反思，产出 lesson / memory_updates / skill_draft；每任务最多 1 次 LLM |
| 技能草案审核 | `skill_draft_enabled` | `false` | **off** | LA-3：Reflect 产出技能草案，人工审核后生效 |
| 评测指标 | `eval_metrics_enabled` | `false` | **off** | LA-2：预留 Python 侧评测上报开关（当前无运行时消费点）；`GET /api/v1/learning/metrics` 与 `scripts/eval_product.py` 为显式调用的只读指标/采集器，不依赖本开关（ADR D66） |
| 显式评价入口 | 复用 `learning_feedback_enabled` | `false` | **off** | LA-11 / D1：任务完成处「有用/没用」；Redis `task:recall:{task_id}` 映射（TTL 7 天）；关闭时返回 `disabled=true` |
| Reflect 提案 | `reflection_autonomy_proposals_enabled` | `false` | **off** | LA-14：next_actions → Autonomy Inbox 待审批提案（另需 Java `reflect-autonomy-proposals-enabled` 与 `autonomy.enabled`；受 `agent_policies` 与 24h 审批超时约束） |
| 自动降级 | Java `VERBOT_LEARNING_AUTO_DEGRADE_ENABLED` | `false` | **off** | LA-15：rework_rate 连续 3 天上升 >2pp 或 contradiction_rate 超阈值 → Redis 覆盖切回 shadow + 站内通知（运维手册见 `docs/learning-adaptation-ops.md`） |
| 效用衰减作业 | Java `VERBOT_LEARNING_DECAY_ENABLED` | `false` | **off** | LA-15：90 天半衰期；共享 Java 直写 / 私有经 Python 内部端点；以 `updated_at` 为基线 |
| 学习指标看板（前端） | 无新开关（复用 Java `learning/metrics` + `/trends`） | — | on | LA-15：`Memory.vue` 顶部 `LearningInsightsPanel.vue` 展示 7 项指标卡、每日完成率趋势与自动降级原因/时间；无样本显示「—」，不新增导航入口 |
| `memory_relations` 可选图谱 | Python `MEMORY_RELATIONS_ENABLED` + Java `MEMORY_RELATIONS_ENABLED`（`MEMORY_RELATIONS_ROUTE_WEIGHT=0.5` / `MEMORY_RELATIONS_TOP_K=20`） | `false` | **off** | LA-13：Reflect v3 可选 `relations` 经 Java 回调写 `memory_relations`；混合检索开启时经 Java expand 做 1 跳扩展作为 RRF 第 3 路；关闭时零调用零变化，失败仅降级该路（`relation_degraded=relations_unavailable`） |
| ag_context 多根收集 | 复用 `ag_context_enabled` | `false` | **off** | LA-13：多文件夹时主根优先、`extra_roots` 共享总预算并带关联文件夹标题/citation 前缀；单根输出不变 |
| 容器关联文件夹只读挂载 | 无新开关（随多文件夹 + 沙箱执行） | — | on | LA-13：关联文件夹挂到 `/workspace_ro/1..8:ro`（上限 8），路径自动映射；`code_exec`/`shell_exec` 同步与后台 Job 均支持；单文件夹 argv 逐字节不变 |
| 语音 JWT 过期 + 吊销回查（D74） | 无开关（强制） | — | on | Java JWT 写 `exp=now+7200`；Python 语音 HTTP/WS 强制 `exp` 并通过 `POST /api/v1/internal/auth/introspect` 回查会话（登出/改密/禁用→401；回查不可用→503 fail-closed）；缺失 `exp` 一律拒绝 |
| 语音流独立短票（D75） | Python `VOICE_STREAM_ALLOW_JWT_QUERY`（另 `WS_ALLOW_JWT_QUERY`） | `false` | **off（旧 token 兼容）** | 默认走 `POST /api/v1/voice-ticket`（scope=voice_stream，≤60s 一次性，Redis 原子消费）；旧 `?token=JWT` 仅迁移开关临时放行 |
| Tauri 桌面信任链（D76） | 构建配置（无运行时开关） | release fail-closed | on | `withGlobalTauri=false` + `api/tauri.ts`（`@tauri-apps/api` 模块导入）；release 独占 5175、端口被占拒绝启动窗口；debug 保留复用 Vite |
| 验证码 HMAC（D78） | Java `VERBOT_VERIFICATION_CODE_SECRET`（回退 `JWT_SECRET`） | 复用 JWT 密钥 | on | 验证码入库/校验 HMAC-SHA256；密钥缺失拒绝收发；历史 5 分钟内裸哈希验证码失效 |
| 可信代理收敛（D79） | Java `VERBOT_TRUSTED_PROXIES` | `127.0.0.1/32,::1/128` | on | 默认只信回环；容器/反代通过 env 显式声明代理网段，防伪造 XFF 绕过限流 |
| Java 默认 profile（D78） | `SPRING_PROFILES_ACTIVE` | `prod` | on | 裸跑默认 prod（127.0.0.1/无 SQL 日志/口令 fail-closed）；`stack.ps1`、`verify-runtime.ps1`、gate 脚本显式 dev |
| Java 入站内部密钥分域（D79） | `VERBOT_INTERNAL_KEY_TASK` / `VERBOT_INTERNAL_KEY_CALLBACK` | 留空回退 `VERBOT_INTERNAL_KEY` | on（回退兼容） | Java `/api/v1/internal/**` 用任务域钥、`/api/v1/callback/**` 用回调域钥；两把都配置后主钥不再万能；Python 出站按路径选钥 |
| 设备码限流与清理（D79） | 固定策略（无开关） | — | on | `/api/v1/auth/device/code` 按 IP 20 次/分限流（42901）；创建时清理超过 24h 的过期记录（单批 200） |
| PreviewWindow sandbox（D79） | 无开关 | — | on | iframe `sandbox="allow-scripts allow-forms allow-popups"`（不含 allow-same-origin）+ 仅 http/https URL 白名单 |
| HttpOnly Access Cookie（D80） | Java `VERBOT_AUTH_COOKIE_SECURE` / `VERBOT_AUTH_COOKIE_MAX_AGE_SECONDS`；Python 无新开关 | Secure=false（本地 http）；Cookie 24h | on | JWT 不再存 localStorage：登录/注册/刷新/设备码下发 `verbot_access`（HttpOnly+SameSite=Strict）；Cookie 提升为内部 Bearer；Cookie 写请求要求 `X-Verbot-CSRF: 1`（Java/Python 语音均校验）；前端启动/401 凭 Cookie 静默刷新；Authorization Bearer 兼容脚本/CLI |
| 预览票据 TTL 与自动续期（D84） | Java `VERBOT_WORKSPACE_PREVIEW_TTL_SECONDS` | `1800`（30 分钟） | on | 工作区预览票据默认 30 分钟；`WorkspaceFileView` 到期前 60 秒自动换票并刷新 iframe src |
| Chroma 多进程并发治理（D81） | Python `VERBOT_CHROMA_LOCK_TIMEOUT_SECONDS` / `VERBOT_CHROMA_RETRY_ATTEMPTS` / `VERBOT_CHROMA_RETRY_BACKOFF_SECONDS` | 30s / 3 / 0.2s | on | `vector_store.chroma_guard`（进程内 RLock + 跨进程 FileLock）+ 瞬态错误重置客户端重试；依赖 `filelock>=3.13` |
| 崩溃上报 / 远程可观测性（D83） | Java/Python `VERBOT_CRASH_REPORT_URL` / `VERBOT_CRASH_REPORT_TOKEN` / `VERBOT_CRASH_REPORT_DIR` | 留空=仅本地不上报 | on（本地）/ off（远程） | 前端未捕获错误（含 Vue errorHandler）→ `POST /api/v1/telemetry/crash`；Java/Python 未处理异常与线程未捕获异常 → 本地脱敏 JSON 崩溃包（`.run/crash`）；指标 `verbot_crash{source,kind}` / `verbot_python_crashes_total{kind}`；配置 URL 时异步上报 |
| 桌面签名与自动更新（D82） | 环境变量/CI secrets 注入（`TAURI_UPDATER_PUBKEY`、`TAURI_SIGNING_PRIVATE_KEY`、`VERBOT_WIN_CERT_THUMBPRINT` 等） | 基础构建 `createUpdaterArtifacts=false` | on（流程）/ 缺凭据 fail-closed | `tauri-plugin-updater`+`process` 已注册；`scripts/desktop-release.ps1` 注入配置、校验 Authenticode 并生成 `latest.json`；`desktop-release.yml` 流水线；文档 `docs/desktop-signing-updater.md` |
| 安装包默认账号（D84） | 打包脚本 `scripts/pack-portable.ps1`（`-SkipDefaultAccount` 可关闭） | 每次打包随机 16 位口令 | on | 移除内置 `mail-secret.dat` 与硬编码密钥；需要 SMTP 的部署用环境变量注入；便携安装包在 staging `seed.sql` 以 `INSERT IGNORE` 注入默认账号（BCrypt，重跑 seed 不覆盖已有用户），口令写入 `launcher\default-account.txt`，该账号首次成功登录/改密后由 Java 自动删除该文件；便携启动器真源为 `scripts/launcher/`（打包时同步进 staging） |
| 目录浏览边界收敛（D85） | Java `VERBOT_FILE_BROWSE_ROOTS` / `VERBOT_FILE_BROWSE_ALLOW_HOME` | 允许根留空 / `false` | on（默认不暴露） | `/api/v1/files/browse` 默认不暴露服务端 `user.home`（根列表为空且拒绝任意目录）；仅显式配置允许根或显式开启 allow-home 时可浏览；保留 realpath 越界拒绝与隐藏目录过滤 |
| `/health` 诊断裁剪（D85） | 无开关（回环判断固定） | — | on | Python `GET /health` 仅返回 `{service,status}`；版本/端点/effects 计数/`tool_binding_gaps` 移入 `GET /health/diagnostics`（仅回环可访问，非回环 404）；Java `/health` 保持最小字段 |
| `internal.py` 路由包（D85） | 无开关（路径/DTO 不变） | — | on | `app/routers/internal/` 按域拆为 `common.py`/`tasks.py`/`orchestration.py`/`memory.py`/`ops.py`，`__init__.py` 重导出公开符号；`scripts/check_contracts.py` 支持路由包递归扫描 |
| 双写同库收敛评估（D86） | 无代码开关（评估结论） | — | 已登记 | `docs/dual-write-convergence-assessment.md`：暂不做 Java 单写方大改；优先采用分表所有权 + DB 最小权限账号 + Python SQL 写表白名单门禁；Java 单写方作为多用户/公网前置再评估 |
| Python 源码保护评估（D87） | 无代码开关（评估结论） | — | 已登记 | `docs/python-source-protection.md`：默认保留 `.pyc`（明确非安全边界）；Nuitka/PyInstaller 作为后续独立 spike，验收通过前不替换默认打包 |
| pip-audit 忽略项治理（D87） | `.github/security/pip-audit-ignores.json` + `scripts/check_pip_audit_ignores.py` | 每条 `expires_at` / `next_review_by` | on | 忽略清单带到期日（当前 2027-03-31），到期或字段缺失 CI 失败；`deps` job 运行前先校验 |

## 说明与边界

- 演示基线只改「是否启用」，不改任何安全门禁（权限 enforce、工具确认、沙箱策略保持原样）。
- `shadow` 不等于 off：`context_debt_hint_mode=shadow` / `context_lint_mode=shadow` 会计量、记录与上报，
  但不改变 prompt / 不阻断任务。
- 记忆抽取开启后会额外调用 LLM；若在意用量，可单独显式 `MEMORY_EXTRACTION_ENABLED=false` 回滚。
- 修改默认值或新增开关时：同步本表、`.env.example` 与回归测试。
