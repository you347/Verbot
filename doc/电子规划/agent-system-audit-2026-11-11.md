# Agent 系统五维调研与缺陷清单（2026-11-11）

> 调研对象：`C:\Users\Lenovo\Desktop\Verbot` 实际代码（非设计文档）
> 维度：**便捷 / 实用 / 系统逻辑 / Agent 工具 / 记忆**
> 方法：全仓只读静态核查（三端源码 + 契约 + 种子数据 + 配置），并对 1 条高危结论做了**运行时复现验证**
> 口径：路径相对仓库根；`文件:行号` 为证据；「未见实现」= 在所列检索范围内 grep 无匹配，**不等于**、也不自动判成漏洞
> 对照文档：`agent-system-design-review.md` 是 981 行**设计建议**（第 5 行自述「不涉及具体代码改动」），上一轮评估的是「设计落地率」；本文评估的是「代码里真实存在的缺点和漏洞」，两者不是一回事

---

## 0. 结论先行

**系统骨架是完整的，问题集中在「边界校验」和「接线」两类，不是架构选型错了。**
LangGraph 状态图、interrupt 续跑、Java 归属校验、回调幂等、Docker 沙箱、出站逐跳重校验都是真实实现且设计克制。但下列 7 条属于应当尽快修的真缺陷：

| # | 缺陷 | 严重度 | 证据 |
|---|---|---|---|
| 1 | 用户可控 `workspace_path` 服务端零校验，直接成为文件白名单根与 Docker 挂载源 | 高 | `backend-java/.../task/service/TaskServiceImpl.java:314`、`ai-python/app/safety/sandbox_guard.py:134-140`、`ai-python/sandbox/runner.py:159-168` |
| 2 | 主图 `thread_id` 只用 `session_id`，同会话跨任务共享落盘 checkpoint | 高 | `ai-python/app/core/orchestrator.py:956-957, 1070-1093` |
| 3 | 工具/网页结果无 `<untrusted>` 隔离，且 `web_search` 不受域名白名单约束 | 高 | `ai-python/app/core/orchestrator.py:2370-2384`、`app/tools/web_tools.py:284-330` |
| 4 | **三个工具在 ReAct 主链路必抛 `TypeError`（已运行时复现）** | 高 | `ai-python/app/core/orchestrator.py:2175-2179` + §7 复现输出 |
| 5 | WS 断线事件全丢、无序号/重放，前端实时消息不去重 | 高 | `frontend/src/main.ts:47-49`、`app/routers/ws.py:317-321`、`frontend/src/stores/session.ts:252-257` |
| 6 | 记忆抽取无敏感过滤、shared 段无审核直落长期库（记忆注入） | 高 | `ai-python/app/core/memory.py:771-782, 930-958`、`backend-java/.../callback/service/CallbackServiceImpl.java:488-497` |
| 7 | 高风险工具许可在无任务上下文时 fail-open，且未下沉到门禁 | 高 | `ai-python/app/core/orchestrator.py:1615-1617`、`app/safety/sandbox_guard.py:93-110` |

---

## 1. 五维评估

### 1.1 便捷性 —— 偏弱

| 现状 | 证据 |
|---|---|
| 侧栏 11 项 + 头像菜单 8 项 + 命令面板，桌面端入口齐全 | `frontend/src/components/shell/AppSidebar.vue:47-72`、`CommandPalette.vue:69-70` |
| **上手引导与实际启动方式矛盾**：Help 写 `.\mvnw`（README 明说仓库没有 wrapper）、MySQL `3306`/Redis `6379`/`8001`，实际是 `mvn`、宿主 `3307/6380/8002` | `frontend/src/views/Help.vue:20,28`、`README.md:18-19,81,153`、`scripts/stack.ps1:286`（**已逐行核实**） |
| **刷新遇网络抖动被强制登出**：`restoreSession()` 的 `catch` 无差别 `clearSession()`，源码自注 TODO 未区分网络异常与 Token 失效 | `frontend/src/stores/auth.ts:216-231`（**已核实**） |
| FAQ 称「前端只请求 8082，不直接连 8000」，但 ASR/TTS 直连 8000 | `Help.vue:60-61` vs `frontend/src/api/voice.ts:78,111,117` |
| 唤醒监听依赖 Redis `verbot:wake:last` 与守护进程，README 启动四步未提；轮询失败 `catch {}` 静默 | `frontend/src/views/Voice.vue:981,1004-1006`、`ai-python/app/routers/voice.py:209-262`、`README.md:116-165` |
| 窄屏 ≤768px 顶栏右侧整体 `display:none`，`/search`、`/profile` 唯一入口（命令面板按钮）被隐藏 | `frontend/src/components/AppLayout.vue:658-660`、`:242-253` |
| `focusable(false)` 使尺寸菜单的 Esc 关闭在真壳里收不到键盘事件 | `desktop/src-tauri/src/pet.rs:153`、`frontend/src/components/pet/PetSizeMenu.vue:31-37` |
| 主题 localStorage 手改非法值无回落（宠物尺寸档位却有） | `frontend/src/stores/ui.ts:28` vs `views/PetWindow.vue:117-127` |

**判断**：功能都在，但「第一次上手」和「异常场景」两条路径没打磨；新手照 Help 页会卡在第一步。

### 1.2 实用性 —— 中等，死功能偏多

| 现状 | 证据 |
|---|---|
| 任务/会话/听写/权限弹窗/宠物壳主链路可用 | `Dashboard.vue`、`useDictation.ts`、`ToolPermissionDialog.vue`、`desktop/src-tauri/src/pet.rs` |
| **宠物窗口 `pet://state` 无前端生产者**，9 个状态里 8 个永不可达，形象恒 `idle`、气泡恒空 | `frontend/src/stores/pet.ts:60-76`（零调用方）、`views/PetWindow.vue:26-36,88-89,319`、`pet.rs:543,559-577`（**已核实**） |
| 死代码集群：store action / 组件 / composable / API 函数 / IPC 命令均有「有定义零调用」 | `api/session.ts:119,124`、`components/VoiceOrb.vue`、`composables/useSplitPane.ts:38`、`stores/session.ts:261`、`pet.rs:670` |
| `reindex` 后端契约+实现+单测齐全，前端全目录零入口 | `contracts/openapi/java-api.yaml:2574`、`ai-python/tests/test_internal_memory_reindex.py:40`、`frontend/src` 全目录 grep 无匹配 |
| 契约与实现漂移：`python-voice.yaml:65-66` 仍写「本组接口返回 501」，实际 `/asr` `/tts` 完整可用；`events.md:85-86` 声明的 `agent_message`/`report_ready` 从未实现 | `contracts/openapi/python-voice.yaml:65-66` vs `ai-python/app/routers/voice.py:155,184`；`app/schemas/ws_events.py:65-76` |
| Help 声明 `← / →` 切换上下条，业务代码只实现 Esc 与 ↑↓ 按钮 | `Help.vue:44`、`views/Tasks.vue:303-309,420,430` |
| 一批能力默认关闭：流式识别、唤醒、语义检索（embedding）、自动记忆抽取 | `views/Voice.vue:73,1140`、`app/core/config.py:63,196` |

**判断**：不是「做不出来」，是「做完了没接最后一米」。最典型的是宠物状态机——命令、事件、映射表全齐，就是没人调。

### 1.3 系统逻辑 —— 骨架完整，边界有洞

| 现状 | 证据 |
|---|---|
| 意图分类固定 7 标签 + function calling，解析失败降级 `chitchat/confidence=0.0`，**未伪造高置信度** | `ai-python/app/core/intent.py:100-109, 282-292, 335-386` |
| LangGraph 7 节点，plan 走 `interrupt()` + `Command(resume)` 同 thread 续跑；SQLite checkpoint 跨重启 | `ai-python/app/core/orchestrator.py:790-818, 867-928, 1250-1290` |
| 同 `task_id` 有在跑去重；`stop_task` 用 `Task.cancel()` 真中断；Java `TaskWatchdog` 15 分钟巡检 | `orchestrator.py:1022-1057, 1293-1326`、`TaskWatchdog.java:46,63-109` |
| 回调 1 首发 + 3 次退避 + `request_id` 幂等 + 死信 JSONL；Java 侧 `findOwnedTask` 有归属校验（**非 IDOR**） | `app/services/java_callback.py:151-227,421-483`、`TaskServiceImpl.java:824-834` |
| **但**：主图 `thread_id` 仅 `session_id`，`initial_state` 未重置 `tool_trace/plan_steps/...` | `orchestrator.py:956-957, 1070-1093` |
| **但**：任何用户输入都硬编码 `confirmed=True`，无拒绝/修改计划/澄清/多意图；意图分类结果被下游完全丢弃 | `orchestrator.py:1436-1440, 357-368, 986-992, 2302-2319` |
| **但**：`waiting_input` 不在 watchdog 状态集，stop/取消不清 checkpoint | `TaskWatchdog.java:46`、`orchestrator.py:1293-1326` |
| **但**：无统一 `finalize()`、无前端 ErrorBoundary / `unhandledrejection`、无任务级看门狗、无 `trace_id`、无 LLM 熔断 | `frontend/src/main.ts:30-57`、`app/core/orchestrator.py:1156-1247`；全仓 grep 零命中 |
| **但**：回调幂等账本「先查后写」非原子、无唯一索引 | `CallbackServiceImpl.java:711-733`（源码自认竞态窗口） |
| **但**：WS token 走 URL 查询参数，uvicorn 默认 access log 会打印完整 URL；JWT 存 localStorage；WS 一次性鉴权、无 `exp` 不校验、登出不踢连接、算法白名单配置未被引用 | `frontend/src/ws/client.ts:237`、`app/routers/ws.py:239-247,455,466-468`、`ai-python/main.py:52-61`、`app/core/config.py:92-94,264-267` |
| **但**：默认 `dev` profile 打印 MyBatis SQL 与参数、死信明文落业务正文 | `application.yml:26`、`application-dev.yml:44,49`、`java_callback.py:464-477` |
| **但**：限流按 `agent_id` 分桶、`agent_id=None` 直接放行、固定窗口、无用户级/全局 cap | `app/tools/base.py:69-75`、`app/safety/rate_limit.py:81-87,201-212` |
| **但**：Redis `agent:status` Hash 无 TTL 且无心跳写入方，Java 直读不过滤陈旧值 | `app/core/state.py:184-185`、`AgentServiceImpl.java:493-504`、`frontend/src/main.ts:47-49` |

**判断**：设计意图（fail-closed、归属校验、幂等）都是对的，但实现留了几个能被真实触发的窗口，其中 `thread_id`、WS 鉴权/日志、checkpoint 清理最值得先修。

### 1.4 Agent 工具 —— 数量够，工程化偏弱

| 现状 | 证据 |
|---|---|
| 注册 8 个、默认启用 6 个（`code_exec`/`shell_exec` 受阶段门禁拦） | `ai-python/app/tools/registry.py:76-151` |
| 文件三根白名单 + `resolve()/commonpath` 二次校验；exec 走 `--network=none --read-only --user=1000:1000` 容器；`web_scrape` 逐跳重定向重校验 + IP 钉住 | `app/safety/sandbox_guard.py:88-110,124-196`、`sandbox/runner.py:159-199`、`app/tools/web_tools.py:236-264` |
| 高风险工具有前端弹窗 → Java → Python → `resolve_tool_permission` 闭环 | `orchestrator.py:1601-1640`、`frontend/src/components/ToolPermissionDialog.vue:69-79` |
| **但**：`ToolSpec.parameters` 只是 `dict[str,str]` 说明文字；OpenAI schema 的 `required`/`type` 来自 orchestrator 两张**手工表**，只登记 5/8 工具，入参无类型/范围校验 | `registry.py:59`、`orchestrator.py:2117,2322-2336,2339-2367` |
| **但（高危）**：调用点无条件传 `workspace_path=`，而 `web_search`/`web_scrape`/`system_monitor` 签名不含该 kwarg；循环内只 `except PathNotAllowedError` | `orchestrator.py:2174-2180`、§7 运行时复现 |
| **但**：结果回填无统一上限——`system_monitor` 进程列表、`web_search.answer`、`web_scrape` 正文均无截断，`_tool_result_to_content` 整包 `json.dumps` 回灌 | `app/tools/system_tools.py:59-67`、`web_tools.py:183-192,284-288`、`orchestrator.py:2380-2384` |
| **但**：工具错误只兜 `PathNotAllowedError`，`ApiError`（限流/黑名单/出站拒绝/上游失败）冒泡终止整条任务 | `orchestrator.py:2174-2180,2224-2286` |
| **但**：扩展名黑名单只 6 个后缀且只取 `Path.suffix`，`output/` 在容器内 `:rw`，写入脚本可被后续 exec 执行 | `app/core/config.py:156`、`sandbox_guard.py:204-217`、`sandbox/runner.py:159-168,296` |
| **但**：新增一个工具要改 5~7 处（handler、registry、两张手工表、seed.sql、契约、风险集合），无插件发现、无版本/契约运行期自检 | `registry.py:57,76-151,162-164`、`database/seed.sql:63-127` |
| **但**：文档漂移已发生——`seed.sql:116` 写 `code`、实现用 `source`；`seed.sql:99` 说「链接列表」、实现 `results` 恒空 | `database/seed.sql:99,116`、`app/tools/web_tools.py:99-100` |
| **但**：出站白名单只覆盖 `web_scrape`，`web_search` 走百炼 `enable_search` 不受约束 | `app/tools/web_tools.py:71-100,244`、`app/safety/net_guard.py:135` |

**判断**：安全边界（沙箱、白名单、门禁）是真做了，但「工具层工程化」缺统一 schema / 统一截断 / 统一错误 / 统一契约校验，导致新增工具易错、现有工具在部分路径必崩。

### 1.5 记忆 —— 四层齐全，治理缺失

| 现状 | 证据 |
|---|---|
| 四象限齐：私有短期 Redis List（TTL 30min/50 条）、共享短期 Hash（30min/20 条）、私有长期 `agent_memories`、共享长期 `global_memories` + 工作区向量层 | `app/core/state.py:62-77,241-311`、`app/core/memory.py:467-520,842-866,930-958` |
| 所有 SQL 强制带 `user_id`；私有长期有条目级 + 字段级 ACL 与 `version` 乐观锁 CAS | `app/core/memory.py:143,319-417,528-559` |
| 记忆管理 UI 有列表 / 搜索 / 编辑 / 删除 / 追加 / 语义检索（失败显式报错） | `frontend/src/views/Memory.vue:336-391,446-474,539-565` |
| **但**：抽取层默认关（`memory_extraction_enabled=False`），语义检索默认废（`bailian_embedding_enabled=False` 时 `embed_texts` 直接抛 500），向量索引失败被 fail-soft 吞掉 | `app/core/config.py:63,196`、`app/services/embedding.py:91-96`、`app/services/vector_store.py:159,190,225` |
| **但（高危）**：敏感内容零过滤、无脱敏、无长度上限；用户对话原文进抽取提示词，shared 段无审核直落长期库，对该用户所有 Agent 长期可见 → **记忆注入** | `app/core/memory.py:771-782,854-856,877-897,930-958`、`CallbackServiceImpl.java:488-497` |
| **但**：去重接了一半——Java 侧有 `request_id` 幂等，Python 的 `CallbackMemoryRequest` 无该字段也不生成；私有长期无条件 INSERT | `app/schemas/callback.py:108-120`、`app/core/memory.py:486-512,976-984` |
| **但**：Java 私有短期只 SCAN `:ws:*`，漏掉 Python 新写入主路径 `:s:{session_id}`，列表看不到也清不掉 | `app/core/state.py:241-257`、`ShortTermMemoryServiceImpl.java:196,241-258,329` |
| **但**：抽取失败只静默 warning，无重试 / 补偿队列 / 用户可见提示（向量侧却有 `reindex_*` 补偿，不对称） | `app/core/memory.py:842-866`、`orchestrator.py:489-518` |
| **但**：导出 / 回滚（version 历史）/ 审计 UI 均未见实现；Java 列表不认 `valid_until`，会显示 Python 侧视作已过期的条目 | `Memory.vue` 全文、`contracts/openapi/java-api.yaml:2574-2604`、`MemoryServiceImpl.java:168-171` |
| **但**：死配置成堆（`asr_fallback_model_size`、`tts_voice`、`run_net_python`、`requires_sandbox` 仅展示不校验） | `app/core/config.py:112,115,129`、`app/services/asr.py:124`、`sandbox/runner.py:299-320` |

**判断**：分层与 ACL 设计是对的，但「写入治理」几乎空白（敏感、去重、补偿、审计），一旦打开自动抽取就会放大风险。

---

## 2. 缺点与漏洞总表（按严重度）

> 合并三路调研去重后的高信号条目；「设计取舍」单列在 §3，不混进来。

| # | 级别 | 问题 | 关键证据 | 一句修法 |
|---|---|---|---|---|
| 1 | 高 | `workspace_path` 用户可控、服务端零校验，成为文件白名单根 + Docker 挂载源 | `TaskServiceImpl.java:314`、`sandbox_guard.py:134-140`、`runner.py:159-168` | Java 规范化并锁进按 user 的分配根，Python 侧独立 `resolve()+startswith` 复核 |
| 2 | 高 | 主图 `thread_id` 仅 `session_id`，跨任务状态泄漏 / 并发互踩 / plan 残留挂起 | `orchestrator.py:956-957,1070-1093` | 改为 `{session_id}:{task_id}`，每次 `ainvoke` 前显式重置全部可选状态 |
| 3 | 高 | 无 `<untrusted>` 隔离，`web_search` 绕过域名白名单成为更宽的注入入口 | `orchestrator.py:2370-2384,2284-2286`、`web_tools.py:284-330` | 工具结果统一包裹 + system prompt 声明「仅数据非指令」 |
| 4 | 高 | 三工具 `workspace_path` 签名不匹配 → TypeError 终止任务（**运行时已复现**） | `orchestrator.py:2175-2179`、§7 | 给三个 handler 补形参，或按 spec 声明再传 |
| 5 | 高 | WS 断线事件全丢、无 `event_id/seq`/重放；前端实时消息 `id:0` 不去重 | `main.ts:47-49`、`ws.py:317-321`、`session.ts:48-57,252-257` | 信封加 seq + 服务端短时离线队列 + 前端按 event_id 去重 |
| 6 | 高 | 记忆注入 + 敏感内容零过滤 | `memory.py:771-782,930-958`、`CallbackServiceImpl.java:488-497` | 抽取提示词禁抽凭据 + 写入前脱敏/长度上限 + shared 落库门槛 |
| 7 | 高 | 高风险工具许可无上下文 fail-open、未下沉到 `guard_tool_call` | `orchestrator.py:1615-1617,2120-2131`、`sandbox_guard.py:93-110` | 许可校验下沉门禁，无上下文一律 deny |
| 8 | 中 | 刷新把网络错误当 Token 失效登出 | `stores/auth.ts:216-231` | 仅 401/40101 清理，网络错误保留 token 并重试 |
| 9 | 中 | Help 上手引导 `mvnw`/端口/直连 8000 三处与实现矛盾 | `Help.vue:20,28,60-61` vs `README.md:81,153` | 以 README + stack.ps1 为准重写 steps/FAQ |
| 10 | 中 | WS token 走 URL 查询参数 + 默认 access log → JWT 明文进日志；JWT 存 localStorage | `ws/client.ts:237`、`ai-python/main.py:52-61`、`api/request.ts:86-93` | 改 `Sec-WebSocket-Protocol`/首帧鉴权，或至少关 access log + 过滤 query |
| 11 | 中 | WS 一次性鉴权：无 `exp` 放行、登出不踢连接、算法白名单配置 0 调用点 | `ws.py:239-247,466-468`、`config.py:92-94,264-267` | 强制校验 exp/nbf，WS 定期复验会话，用 `jwt_algorithm_list` 过滤 header.alg |
| 12 | 中 | `waiting_input` 不在 watchdog、stop 不清 checkpoint → 任务永久挂起 + 孤儿状态 | `TaskWatchdog.java:46`、`orchestrator.py:1293-1326` | watchdog 加该状态；stop/终局 `adelete_thread` |
| 13 | 中 | Router 任何回复恒 `confirmed=True`；意图分类结果被下游丢弃 | `orchestrator.py:1436-1440,986-992,2302-2319` | 解析拒绝/修改/澄清，或删掉无效分类节点 |
| 14 | 中 | 回调幂等账本非原子（先查后写、无唯一索引/事务） | `CallbackServiceImpl.java:711-733` | 唯一索引 + 业务写与账本写同事务 |
| 15 | 中 | 限流可绕过（`agent_id=None` 放行、无用户/全局 cap、固定窗口）、无 LLM 熔断 | `tools/base.py:69-75`、`rate_limit.py:81-87,201-212` | 滑动窗口 + 全局桶 + 熔断器 |
| 16 | 中 | Redis `agent:status` Hash 无 TTL 且无心跳写入方 → 永久陈旧「执行中」 | `state.py:184-185`、`AgentServiceImpl.java:493-504` | 设 TTL 由心跳续期，Java 按 `updated_at` 回落 idle |
| 17 | 中 | 默认 `dev` profile 打印 SQL 参数；死信文件明文落业务正文 | `application.yml:26`、`application-dev.yml:44,49`、`java_callback.py:464-477` | 默认 prod；死信脱敏或只存 request_id |
| 18 | 中 | 工具结果无统一上限、错误只兜一种异常、扩展名黑名单可绕过 | `orchestrator.py:2380-2384,2174-2180`、`sandbox_guard.py:204-217` | 统一截断 `truncated=True`；循环内 `except ApiError` 回灌；改扩展名白名单 |
| 19 | 中 | 记忆去重接一半、Java 短期 SCAN 漏 `:s:*`、抽取失败静默 | `memory.py:486-512,842-866`、`ShortTermMemoryServiceImpl.java:196` | Python 生成 request_id；SCAN 两段并集；失败进补偿队列 |
| 20 | 中 | 宠物 `pet://state` 无生产者；reindex 前端零入口；主题无回落；唤醒前置未写 | `stores/pet.ts:60`、`Memory.vue`、`stores/ui.ts:28`、`README.md:116-165` | 见 PET-14 任务卡；补按钮/校验/文档 |
| 21 | 低 | 契约漂移：`agent_message`/`report_ready` 声明未实现、`python-voice.yaml` 仍写 501、`seed.sql` 参数名不一致 | `events.md:85-86`、`ws_events.py:65-76`、`seed.sql:99,116` | 补实现或从契约删除并标注；schema 收敛到单一数据源 |
| 22 | 低 | 死代码 / 死配置集群；窄屏两个入口不可达；`focusable(false)` 使 Esc 不可达 | `api/session.ts:119`、`useSplitPane.ts:38`、`AppLayout.vue:658-660`、`pet.rs:153` | 删死代码或补接线；侧栏补入口；菜单加显式关闭按钮 |

---

## 3. 这些是设计取舍，不是漏洞（别误修）

- `memory_extraction_enabled=False`、`bailian_embedding_enabled=False`、`sandbox_enabled=False`：阶段门禁 / 成本取舍，`config.py:190-196` 有明写理由；**但**默认关闭下语义检索应返回明确 501 而不是 500（属 §2 #19 的可用性问题）。
- `web_scrape_allowed_domains=""` 空白名单 = 拒绝全部出站，`net_guard.py:132-137` 是刻意 fail-closed；`web_tools.py:236-264` 逐跳重校验 + IP 钉住**未找到绕过**。`web_search` 走百炼 `enable_search` 是 D37 选型，问题在内容隔离（#3）而非白名单。
- `intent.py:282-292,383-386` 降级为 `confidence=0.0` 明确不伪造高置信度；`ws.py:147-192` 是真实 HMAC 校验。
- `sandbox/runner.py:170-199` 的 `--network=none --read-only --memory=256m --cpus=0.5` 是真容器隔离；`focusable(false)` + 点击穿透 + 只 hide 不 close 是「不抢焦点」的刻意设计。
- Java `findOwnedTask`（`TaskServiceImpl.java:824-834`）有归属校验，**不是 IDOR**；`submit_task` 对同 `task_id` 有在跑去重。
- `tts_request` 在 `ws/client.ts:408-411` 空 switch 是有意「不默认播放」，由 `AppLayout.vue:172` 单点订阅避免双播。
- `StreamingTtsSession` 的 501 是 ADR D31 推迟到 P2 的占位，HTTP `/tts` 完整可用。
- `.env` 已被 `.gitignore:13-15` 排除，`git ls-files ai-python/.env` 为空 → **「密钥入库」不成立**；但本地 `.env` 内有 64 字符 `INTERNAL_KEY` 明文，`JWT_SECRET`/`DASHSCOPE_API_KEY` 为空值（真实值在用户环境变量），属部署注入问题。
- WS Origin 白名单默认仅 `localhost:5175`，Tauri 生产壳 Origin 为 `tauri://localhost` 会被 1008 拒绝 → 部署时显式覆盖 `WS_ALLOWED_ORIGINS`，不是代码逻辑漏洞。

---

## 4. 建议修复顺序

**P0（先修，都能被真实触发）**：#1 `workspace_path` 校验 → #4 三工具 TypeError（一行级修复，收益最大）→ #2 `thread_id` 唯一化 → #3 untrusted 隔离 → #7 许可 fail-closed → #6 记忆敏感过滤 → #5 WS 事件可靠性。

**P1（体验与可靠性）**：#8 误登出 → #9/#10/#11 上手文档与鉴权细节 → #12 watchdog → #13 Router 确认语义 → #14 幂等原子化 → #16 Redis 陈旧状态 → #18 工具统一截断/错误兜底。

**P2（治理与清理）**：#19 记忆补偿 → #20 死功能接线（宠物部分由 **PET-14** 承接）→ #21 契约漂移 → #22 死代码清理。

> 原则：**先修「会被触发的边界」，再修「看起来有但用不了」，最后做治理**。不要把 §3 的设计取舍当欠账排进去。

---

## 5. 新需求任务卡

「闲聊模式中角色按当前情绪标签动态做出动作」已写成可执行任务卡：
`doc/电子规划/p4/cards/PET-14-EMOTION.md`（交付物 `report/PET-14-报告.md`）。

卡的三个关键判定：**① 当前 `pet.dispatch()` 零调用方，必须先接通派发链路；② 情绪标签走 `conversation_message.metadata` 不新增事件、不改契约结构；③ Rust 零改动（`pet_dispatch.state` 是自由字符串透传，扩 `PetState` + `MAP` 即可）**。情绪 6 档白名单、动作映射表、优先级/回落/冷却、验收判据与停手条件都已在卡里冻结。

---

## 6. 本次调研的边界

- 全程**只读**，未改任何业务代码；新增文件仅本调研报告与 PET-14 任务卡。
- 结论以静态核查为主；除 §7 的签名复现外，**未跑全量测试、未做真机联调、未验证所有运行时路径**。凡「运行时行为」类结论（如 §1.4 的工具崩溃对整条任务的影响范围）建议在 P0 修复时补一条端到端用例。
- 「未见实现」判定范围：`ai-python/app/**`、`backend-java/**`、`frontend/src/**`、`desktop/src-tauri/src/**`、`contracts/**`、`database/seed.sql`、`scripts/**`、`README.md`。仓库外或未列目录未做推断。

## 7. 附：高危结论的运行时复现证据

对 §2 #4（三工具签名不匹配）做了真实运行时验证，不是静态猜测：

```text
$ E:\Anaconda\envs\verbot\python.exe -c "<读取四个工具真实签名>"
web_search   (query, max_results=5, *, provider=None, agent_id=None)
web_scrape   (url, extract_text=True, *, agent_id=None)
system_mon   (metric='all', *, agent_id=None)
file_search  (path, pattern, recursive=True, *, workspace_path=None, agent_id=None)

$ E:\Anaconda\envs\verbot\python.exe -c "<以主链路的调用形态调用 web_search>"
call with workspace_path=None:
CONFIRMED TypeError: web_search() got an unexpected keyword argument 'workspace_path'
```

调用点 `ai-python/app/core/orchestrator.py:2175-2179` 无条件传 `workspace_path=` 与 `agent_id=`，`handler = spec.handler`（`:2109`）是原始函数无包装，且 `except` 只有 `PathNotAllowedError`（`:2180`）→ `web_search` / `web_scrape` / `system_monitor` 一旦被模型选中，TypeError 会冒泡终止任务。`file_search` 等含该形参的工具不受影响。
