# Verbot 多 Agent 执行计划

| 项目 | 内容 |
|---|---|
| 版本 | **v2.1**（v2.0 的 H1-H6 待决项已全部裁决，据 D29-D39 重写第二、三章；v2.1 据 **ADR v1.7 的 D40** 把语音改为**双通道**、Gate 0 由 6 份增至 **7 份**、本机 MySQL 为唯一数据源） |
| 制定日期 | 2026-10-01 |
| 当前阶段 | P0 已交付、P1 刚起步 |
| 裁决基准 | `doc/架构决策记录.md` **v1.7**（D1-D40 / R1-R15） |
| 配套文档 | `doc/文档索引与效力等级.md`（文档分层）、`doc/安全沙箱设计.md`（L1 沙箱）、`doc/电子规划/p1/P1落地设计.md`（L2 技术设计） |
| 用途 | 交由 AI 智能体（多 Agent）执行 P1 及后续阶段的代码生产 |
| 阅读顺序 | 第零章（审查结论与裁决）→ 第一章（执行总则）→ 第二章（Gate 0）→ 第三章（P1 波次） |

> **本文与《P1 落地设计》的分工**：本文管**任务编排**（谁做、什么顺序、所有权、验收门禁、派发模板）；
> 《P1 落地设计》管**技术设计**（接口签名、数据结构、状态机、图结构、错误码、工具规格）。
> 派发任务卡时**两份都要附**。
>
> **v2.0 变更**：v1.0 提出的 H1-H6 六个待决项已于 2026-10-01 全部裁决，
> 连同本轮新增的 5 项一并写入 ADR v1.6 的 **D29-D39**。第二章 2.1 节由"待拍板"改为"已裁决决策表"，
> 第三章任务卡按新决策重写（P1 工具由 3 个扩为 **6 个**、语音定为 **HTTP 整段上传 + JWT**、
> 新增 **QQ 邮箱 SMTP 通道**、L1 沙箱新增 **SSRF 防护**）。

---

## 第零章 规划审查结论

### 0.1 总体判断

P0 的**设计文档密度和契约质量高于一般学生项目**：`contracts/ws/events.md` 做到了字段级定义与
存疑标注、`sandbox_guard.py` 用 `resolve()` + `normcase()` + `commonpath()` 正确防住了路径穿越与
Windows 大小写绕过、`schema.sql` 17 张表齐全、`java-api.yaml` 覆盖 47 个路径。这些是可用的底座。

但**存在一个体系级冲突和五项 A 级阻塞**，若不先处理，多智能体并行生产代码会产生大量返工。
核心问题不是"设计不够细"，而是**同一件事在多份文档里有互斥的说法，且没有一份文档说明谁赢**。

结论：**有不足，且不足会直接阻塞 P1**。下文按严重度分级，第二、三章给出闭合方案。

### 0.2 【A 级 · 阻塞】必须先解决

> **v2.0 状态更新（2026-10-01）**：本章 A1-A5 与 0.3 的 B1-B7 **已全部裁决**，
> 结论见 §2.1 的决策表（D29-D39 + 纠正项 C1-C5 + 新发现 N1-N2），并已写入
> `架构决策记录.md` **v1.6**。本章保留原文作为**问题证据与追溯记录**，
> 智能体阅读时应把每条 A/B 项对照 §2.1 找到对应裁决后再执行。
> 各项的闭合任务见**附录 A**。

#### A1. 阶段划分存在两套互斥体系（最严重）

`架构决策记录.md` 第九节与 `P0-P4 五份阶段规划.docx` + `分工文档.docx` 对 P2/P3/P4 的定义**完全不同**：

| 阶段 | 《架构决策记录》§9 的定义 | 五份阶段规划 docx + 分工文档的定义 |
|---|---|---|
| P0 | 收尾：文档冲突改完、契约冻结、骨架补完、三服务跑通（2 周） | 产品设计：纯文档产出（第 1-2 周） |
| P1 | 语音闭环：ASR→单 Agent→TTS + **桌面语音助手调试页** + 读写本地文件（3 周） | AI 原型：Python 最小闭环，**明确"不碰前端、不碰 Java"**（第 3-5 周） |
| P2 | **多 Agent**：LangGraph 编排、Docker 沙箱、四象限记忆、Redis 实时状态、ChromaDB（4 周） | **平台层**：SpringBoot 后端 + Vue 前端 + Agent CRUD（第 6-9 周） |
| P3 | **前端全量**：8 个页面 + 产出/通知/搜索（4 周） | **记忆系统**：短期 + 长期记忆（第 10-12 周） |
| P4 | **桌面助手与优化**：唤醒词、双模式预留、性能优化、答辩材料（3 周） | **多 Agent 编排**：LangGraph 多 Agent + **ESP32 固件与硬件组装**（第 13-16 周） |

后果：
- 智能体被告知"做 P2"时，无法判断该写 LangGraph 编排还是该写 SpringBoot CRUD。
- **ADR 的时间线里没有任何一个阶段负责 Java 13 个业务模块**（agent/task/output/notification/
  search/memory/skill/conversation）。P3 只写了"前端全量"，但前端要调的 Java 接口无人排期。
  这是排期空洞，不是措辞问题。
- ADR §9 的 P2 在 4 周内塞进了 LangGraph 编排 + Docker 沙箱 + 四象限记忆 + Redis + ChromaDB
  五项重活，负载明显超载。

裁决建议：**阶段名与日期以 ADR §9 为准**（ADR 第 11 行声明自身优先），但必须补一条
"平台层工作流"横跨 P1-P3 并行推进，把 Java/前端排期显式化。第三章已按此方案编排。

#### A2. P0 按自身 DoD 尚未关闭

`P0待办清单.html` 第 01 节定义了 5 条 P0 完成定义，实测达成情况：

| DoD 条目 | 状态 | 证据 |
|---|---|---|
| 文档一致（R1-R11 落地） | ✅ 达成 | ADR 已推进到 R1-R15、v1.5 |
| 契约冻结（4 项契约写入 `contracts/`） | ❌ **未达成** | OpenAPI 仍有 48 处 `# TODO 待确认`（java-api 40 + python-internal 8）；`tts_request` payload 仍是"占位推导"；语音接口无契约；T36 契约评审会未开 |
| 环境可跑（四人 `dev.ps1` 全绿） | ❌ **未达成** | T24-T31 全部标记"待环境"，未执行 |
| 模型可用（百炼三模型已验证） | ❌ **未达成** | T30 是清单自己标注的**唯一高风险项**，且注明"建议第 1 周就做掉"，至今未验证 |
| 骨架就位（8080/5173/8000 可启动） | ⚠️ 部分 | Python 39 个测试通过；Java **从未执行 `mvn compile`**；前端 vue-tsc 与 build 通过 |

清单第 07 节自述"已完成 28 项、待处理 13 项"，13 项为 T12、T24-T31、T36、T39-T41。
**即 P0 有 13/41 项未闭环，其中 T30（验模型）风险最高。**

今天是 2026-10-01，清单写的 P0 结束日期是 2026-10-05，剩 4 天。

#### A3. `scaffold_spec.md` 不存在，但代码把它当规范引用

Python 脚手架大量以 `scaffold_spec.md` 作为权威依据并精确到小节：

| 引用位置 | 引用的章节 |
|---|---|
| `app/safety/sandbox_guard.py` | §10「安全基线」、§10.3、§10.6、§10.7 |
| `app/tools/registry.py` | §10.6、§11 |
| `app/routers/voice.py` | §8、§9 Voice 页面、§11 |
| `app/core/orchestrator.py` | §11 |
| `app/schemas/common.py` | §11 |
| `tests/test_health.py` | §10.6 |

全仓库检索 `scaffold_spec*` **无任何匹配文件**。智能体被要求"遵循 §10.6"时无从查证，
只能猜测，这是并行生产代码时最典型的分歧来源。

处置：要么补写 `scaffold_spec.md`，要么把所有引用改指向 `架构决策记录.md` 的对应决策号
（D15/D27/D28 对应沙箱、D18/D19 对应语音）。建议后者，成本低且消除双真源。

#### A4. 语音接口既无契约、鉴权通道也是错的

P1 的全部交付物就是语音闭环，但：

1. **无契约**：`app/routers/voice.py` 已实现 `POST /api/v1/voice/asr` 与 `POST /api/v1/voice/tts`，
   但 `contracts/openapi/` 两份 yaml **完全没有 voice 路径**（python-internal.yaml 只有 5 个
   tasks/agents 入口）。代码自己在第 23 行标注了这个 TODO。
2. **鉴权通道错误**：voice 路由挂的是 `dependencies=[Depends(require_internal_key)]`，即
   `X-Internal-Key`。但按 D14，桌面语音助手是**浏览器里的 Vue 页面**——前端无法持有内部密钥，
   写进前端代码等于密钥泄漏。ADR §8 明确"用户侧全部走 JWT"，`X-Internal-Key` 只用于
   `/api/v1/callback/**`。当前设计与该铁律冲突。
3. **交互形态未定**：D18 要求 ASR 走 dashscope **实时流式 WebSocket**（边说边出字），
   但现有接口是"一次完整录音 → 文本"的 HTTP POST。浏览器麦克风音频如何送到 Python
   （HTTP 分片上传？复用 `/ws/agent_status`？新开音频 WS 端点？）——**没有任何文档决定过**。
   这直接决定前端与 Python 两侧怎么写，必须在编码前拍板。

#### A5. P1 的验收演示会被现有沙箱白名单拦死，且 L1 拦截维度只实现了 1/6

`安全沙箱架构设计.docx` §1.1.1 明确定义了 Agent 只能操作**三处**路径：
① `agent_configs.workspace_path`（创建 Agent 时由用户指定）；② 临时目录（`%TEMP%/verbot/`）；
③ 产出目录。并明令"禁止读取其他用户目录"。

而 P1 的标志性演示是"帮我看看桌面上有哪些 PDF 文件"（`P1_AI原型阶段规划.docx` 第一节），
该文档 §3.4 的 SandboxGuard 示例把 `~/Desktop`、`~/Documents`、`~/Downloads` 直接列为
`ALLOWED_PATHS` —— **与 §1.1.1 的"禁止读取其他用户目录"正面冲突**。

实测 `sandbox_guard.py` 的 `default_allowed_roots()` 只返回两个根：
`settings.sandbox_output_path` 与 `workspace_path`。即：

- **`~/Desktop` 不在白名单**，P1 演示会被 `PathNotAllowedError` 直接拒绝；
- **设计文档要求的 `%TEMP%/verbot/` 也没实现**，三处只落地了两处。

更进一步，§1.1 定义了 **6 个 L1 拦截维度**，当前实现覆盖情况：

| L1 拦截维度 | 设计规则 | `sandbox_guard.py` 现状 |
|---|---|---|
| 文件路径 | 只允许工作区内 | ✅ 已实现（且用 `resolve()`+`normcase`+`commonpath`，质量优于 P1 文档的 `startswith`） |
| 文件类型 | `.exe`/`.bat`/`.ps1` 禁读 | ❌ 未实现 |
| 文件大小 | 超 100MB 拒绝，返回 413 | ❌ 未实现 |
| Shell 命令 | `subprocess.run()` 替换为沙箱 API | ⚠️ 以"工具门禁"形式禁用 `shell_exec`，非命令白名单（P1 可接受，P2 需补） |
| 网络请求 | 域名白名单，拦内网 IP | ❌ 未实现 |
| API 调用频率 | 每 Agent 每分钟 ≤60 次，超限 429 | ❌ 未实现 |

必须拍板：P1 是否放行桌面三目录？若放行，是全局放行还是仅在 `workspace_path` 显式指向时放行？
以及 L1 的另外 4 个维度是 P1 补齐还是推迟到 P2。

（建议：白名单机制**不放宽**，把演示 Agent 的 `workspace_path` 设为 `~/Desktop`——这正是
§1.1.1 设计的用法，安全边界由数据配置而非代码硬编码决定；`%TEMP%/verbot/` 应补进
`default_allowed_roots()`；文件类型/大小/限流三项属低成本高收益，建议 P1 一并补齐，
网络域名白名单可推迟到 P2 与 Docker 沙箱一起做。）

### 0.3 【B 级 · 不一致】会引发返工

#### B1. `code_exec` 的开放阶段三处互斥

| 来源 | `code_exec` 阶段 |
|---|---|
| `database/seed.sql` 第 89 行 | **P1** |
| `app/tools/registry.py` 第 98 行 | **P2** |
| ADR D15 / §11 | **P2**（P0/P1 禁用） |

同时 `web_scrape`、`system_monitor` 在 seed.sql 里是 P1，在 registry.py 里**根本没登记**。
`registry.py` 反而多了一个 `file_write`，而 ADR §5 与 §11 的工具清单里**没有 `file_write`**。

工具清单是 LLM function-calling schema 的直接来源，三处不一致会导致 Agent 声称能用却调不到、
或反之。必须冻结成一张唯一清单。

#### B2. `pom.xml` 三个版本号是未核对占位，其中一个已确认是错的

`backend-java/pom.xml` 第 55-71 行自带 `TODO(版本核对)`：

| 依赖 | pom.xml 现值 | 核实结果 |
|---|---|---|
| `mybatis-plus-spring-boot4-starter` | 3.5.9 | ❌ **错误**，官方安装文档给的是 **3.5.17** |
| `sa-token-spring-boot4-starter` | 1.46.0 | ✅ 正确，v1.45.0 起适配 SpringBoot4，1.46.0 为最新 |
| `springdoc-openapi-starter-webmvc-ui` | 3.1.1 | ✅ 正确，3.1.1 支持 Spring Boot v4 |

`mybatis-plus` 3.5.9 早于 Boot 4 starter 的存在，`mvn compile` 大概率直接失败。
这是 Java 侧全线开工前的硬阻塞（也是 A2 中"Java 从未编译过"的根因之一）。

#### B3. ADR 自身在 Redis 键类型上自相矛盾

- ADR §6「Redis 键规范」表：`session:global:{user_id}` 类型为 **Hash**
- ADR §15 第 2 条（2026-09-28 裁决）：`session:global:{user_id}` 统一为 **List**，并注明"原本记录写 Hash"

裁决写在 §15，但 §6 的表**从未回填**。ADR 是自称的最高真源，内部打架会让智能体随机选一个。
同类问题：§15 第 1、2、4、8 条已裁决，但正文对应位置是否全部回填需逐条核。

#### B4. `java-api.yaml` 有 8 处路径违反自己定的 snake_case 规范

ADR §7 规定"API 路径段 snake_case"、R11 声称已统一。实际仍存在 kebab-case：

`/api/v1/auth/send-code`、`/reset-password`、`/bind-email`、`/check-phone`、
`/api/v1/notifications/{id}/read`、`/read-all`、`/unread-count`，
另有 `/api/v1/memories/global/{id}` 等处路径参数命名不统一（`{id}` vs `{notification_id}`）。

同时 `P0待办清单.html` 的 UI 原型接口表里还出现了 `/api/v1/password/reset` 与
`/api/v1/conversations`、`/api/v1/user/*`，与 yaml 中的 `/api/v1/auth/reset-password`、
`/api/v1/agents/{agent_id}/conversations`、`/api/v1/users/*` **均不一致**。

处置：要么承认 kebab-case 为多词路径段的例外并写进 ADR §7，要么全量改 snake_case。
不要维持现状——前端按原型写、后端按 yaml 写，必然对不上。

#### B5. 需求文档内部矛盾 + "P0/P1/P2"一词两义

- `需求文档.docx` §2 把"**四象限记忆系统**"列为 **P0（MVP 必须）**；
  但 §3.3 又说四象限的最后一个象限"全局短期记忆"排在 **P3 后期或 P4**。
  同一个功能既是 MVP 必须又被推迟，无法验收。
- 更麻烦的是：`需求文档` 里的 P0/P1/P2 是**优先级**（MVP必须/应该做/可以做），
  而其余所有文档里的 P0-P4 是**阶段**。`seed.sql` 的 `phase` 列、`registry.py` 的
  `phase` 字段用的是阶段义。同一符号两种语义，智能体极易误读。
  建议需求文档的优先级改名为 M0/M1/M2（Must/Should/Could）。

#### B6. P3 阶段规划整体停留在旧数据模型

`P3_记忆系统阶段规划.docx` 的问题密度最高：

| 位置 | 现状 | 应为（依据） |
|---|---|---|
| §3.1 建表 DDL | `user_memories` 表，含 `agent_id` | R7 已拆为 `global_memories` + `agent_memories`；R14 明确 `global_memories` **删除** `agent_id`（9 字段）、`agent_memories` 补齐 11 字段 |
| §3.1 / §3.2 | "MVP 先用 MySQL，不引入向量库"，ChromaDB 放 P3 第二阶段 | D12：ChromaDB **从 P0 引入** |
| 全文 | 只有"短期 + 长期"两类记忆 | `需求文档` §5.1 定义的是**四象限**（共享/私有 × 长期/短期）；ADR §5 也写明 `core/memory.py` 负责"四象限记忆读写与检索"。**四象限在任何阶段规划里都没有落地方案** |
| §3.3 接口 | `GET /api/memories?user_id=&agent_id=` | 缺 `/api/v1` 前缀；且把 `user_id` 当查询参数是越权风险，应从 JWT 取；D4 规定私有记忆 Java 侧**只读 + 软删** |
| §2.1 代码 | `from langgraph.checkpoint import MemorySaver` | 实际应为 `langgraph.checkpoint.memory` |
| §5 | 沙箱安全测试排在 P3 | ADR 把 Docker 沙箱验收放在 **P2**，重复且错位 |

#### B7. P2/P4 阶段规划大面积引用已废弃的设计

| 文档位置 | 过期内容 | 现行依据 |
|---|---|---|
| **`安全沙箱架构设计.docx` §1.2（L2 层）** | 把 **Pyodide WASM 隔离**列为沙箱三层防护的 L2 正式一层 | **这条最危险**——它是沙箱的**权威设计文档**，不是过期阶段规划。ADR 全文无 Pyodide；D15/D27/D28 已改为 **Docker 沙箱** + 独立"联网沙箱"跑 Playwright + 预构建固定版本镜像 + 单文件 100MB。ADR v1.5 自称"三份 docx 不再残留待确认问句"，但**没有清理 Pyodide 这个已废弃的技术方案** |
| P2 §5.1、P0 §2.6、`系统架构设计.docx` | `LangChain Sandbox (Pyodide WASM 隔离)`、`pip install langchain-sandbox` | 同上 |
| P2 §4 | `POST /ai/config/reload`、`POST /api/logs/conversation`、`POST /api/states/update` | R1 收敛到 `/api/v1/callback/**`；D2/R2 **删除**"Java 调 Python 取状态"；状态改为 Python 写 Redis、Java 直读 |
| P2 §3.3、P0 §2.5.3 | `ws://host:8000/ws/status`、事件名 `agent_status_change` | D3/R11：端点是 `/ws/agent_status`；`events.md` §4 事件名是 `agent_status`（无 `_change`） |
| P2 §2.5 | `/api/logs/actions`、`/api/states`、"实时从 `agent_states` 表读" | R7：`action_logs` 已并入 `system_logs`、`agent_states` **表已删除**；D2：状态读 Redis |
| P2 §2.4 | "17 张表全部建好"却只要"7 个 Entity 类" | 自相矛盾 |
| P2 §2.1 | 自研"JWT 工具类" | 技术栈已定 **Sa-Token**（`sa-token-spring-boot4-starter`），且 `common/config/SaTokenConfig.java` 已存在 |
| P2 §3.2 | 前端 5 个页面 | ADR §9 P3 为 **8 个页面**；`frontend/src/views/` 实际已有 **12 个** |
| P4 §3、§5 整章 | ESP32 固件开发 + 硬件组装 + 接线焊接外壳（约占 P4 两周） | **D13：硬件暂缓到 P5**，P1-P4 用桌面语音助手平替；D7：Mosquitto P0-P3 不启动 |
| P4 §2.4 | `mqtt_publish(...)`、`http_post("/api/states/update")` | 同上，MQTT 归 P5、状态归 Redis |
| P4 全文 | **完全没有"唤醒词"** | ADR §9 P4 目标第一条就是唤醒词；§9 语音节奏表定 P3-P4 用 **openWakeWord** |
| P0 §2.2 | 架构图含"**树莓派**/MQTT" | ADR 拓扑无树莓派，只有 ESP32（且 P5） |
| P0 §2.1 | "必须明确砍掉……**全局记忆**" | `global_memories` 是 17 张表之一，且 P3 就是记忆阶段 |
| P0 §2.7 | Spring Boot **3.x**、Python **3.11**、ChromaDB **P3 引入** | Boot **4.0.8** + JDK **21**、Python **3.13**、ChromaDB **P0 引入** |
| P1 §2.1 | 工程名 `verbot-ai/`，结构 `routers/agent.py`、`core/agent.py`、`tools/file_search.py` | ADR §4 与实际仓库均为 `ai-python/`，`routers/{internal,voice,ws}.py`、`core/{orchestrator,intent,llm,memory,state}.py`、`tools/registry.py`。**照 P1 文档写会和现有脚手架撞车** |
| P1 §1 | "**不碰前端、不碰 Java**" | ADR §9 P1 目标含"**桌面语音助手调试页可用**"；D14 定为 Vue 内置页 |

> 说明：ADR v1.4 的 R15 只把 14 份 docx 同步到了"百炼口径 + openWakeWord"，
> **没有同步结构性决策**（表名、路径、阶段归属、沙箱方案、硬件推迟）。
> 所以这些 docx 现在是"术语已更新、骨架仍陈旧"的半新半旧状态，比完全陈旧更危险。

### 0.4 【C 级 · 轻微】

- `environment.yml` 全部依赖**无版本锁定**（fastapi/uvicorn/langgraph/langchain 等），
  四人 + 多智能体环境下不可复现；ADR 只给了 LangGraph "conda-forge 1.2.11+" 一个下界。
  仍保留 `langchain-sandbox`（Pyodide 方案已被 ADR 废弃），且缺 `websockets`、
  `python-multipart`（FastAPI 文件上传必需）、音频采集库。
- `P0待办清单.html` 自身陈旧：页眉写"依据架构决策记录 **v1.0**"（现 v1.5）；
  T28 写"**JDK 17**"（现 JDK 21）；T38 写"seed.sql：**5 个**内置 Skill（前端设计×2……）"
  （已裁决为工具型 **6 条**）；§07 执行记录写"schema.sql（**16 表**）"（现为 **17 表**）。
- `p0-handover.html`（09-24）称"doc/ 下 11 个 .docx 未改"，已被 ADR v1.4（09-28）的
  R15 全量同步覆盖，属时间差导致的陈旧，非错误。
- handover 称契约 TODO 共 **49** 处（Java 41 + Python 8），实测为 **48** 处（Java 40 + Python 8），
  存在 1 处漂移。
- `scripts/dev.ps1` **实现完整可用**（7 个动作、Docker 守护进程断言、端口探测、健康等待、
  `reset` 带二次确认，且第 166 行已正确说明"删卷后下次 start 会重跑 `database/` 初始化脚本"），
  无问题。但 `docker-compose.yml` 自身注释里**没有**这条说明——`docker-entrypoint-initdb.d`
  仅在数据卷为空时执行一次，直接调 `docker compose` 而不经 `dev.ps1` 的人容易踩
  "改了 SQL 但库里没变"的坑，建议在 compose 注释里补一句。
- `ai-python/data/`（ChromaDB 持久化目录）当前不存在。已在 `.gitignore` 中，运行时创建即可，
  但 D12 说 ChromaDB "从 P0 引入"，实际 P0 并未初始化过该目录。
- `.gitignore`、`output/`、`ai-python/.env.example` 均已就位且正确，无问题。

### 0.5 现有代码真实完成度

| 工程 | 已做实 | 留白 | 完成度 |
|---|---|---|---|
| `ai-python`（30 个 .py，约 3900 行） | `main.py`、`config.py`、`schemas/*`（6 类 WS 事件 pydantic 模型，`extra="forbid"`）、`safety/sandbox_guard.py`（真实逻辑）、`tools/registry.py`（**仅元数据**）、`routers/ws.py`（428 行，端点与重连）、39 个测试通过 | `services/asr.py`、`services/tts.py`、`core/orchestrator.py`、`core/intent.py`、`core/memory.py` 全部抛 `NotImplementedYetError`；`tools/` 下**没有任何工具执行实现** | ~40% |
| `backend-java`（63 个 .java） | `common/`（响应体、错误码、全局异常、Jackson snake_case、CORS、Sa-Token、AES、BCrypt、内部密钥拦截器含常量时间比较、SHA-256）、`auth/`（唯一写满逻辑的模块，含验证码全流程安全约束）、`callback/` | 其余 **10 个模块**（agent/apikey/conversation/memory/notification/output/search/skill/task/user）Controller 与 Service 均为 18-35 行空壳；**从未 `mvn compile`** | ~25% |
| `frontend`（17 个 .vue / 15 个 .ts） | 路由守卫、Pinia stores、`api/request.ts`（401/40101 跳登录）、`ws/client.ts`（退避数组 + 30s 心跳 + 重连后全量恢复）、12 个视图壳；vue-tsc 与 vite build 通过 | 各页面真实数据绑定与业务交互 | ~30% |
| `database` | `schema.sql` 17 表齐全、`seed.sql` 6 条技能 | **未在真实 MySQL 导入过**；seed 的 `phase` 值与 registry/ADR 冲突 | 静态完成 |
| `contracts` | `events.md` 字段级完整、`java-api.yaml` 47 路径 / 59 操作 / 70 模型 | 48 处 TODO；无 voice 契约；`tts_request` payload 未定 | ~70% |

**关键提醒**：`tools/registry.py` 只是工具的**元数据目录**（`ToolSpec` 描述名、参数、阶段），
`file_search` / `file_read` / `file_write` 的**执行函数完全不存在**。
P1 的核心交付物之一就是这两个工具，需从零实现，不要误以为已完成。

---

## 第一章 执行总则

以下五条对**所有**智能体生效，派发任何任务时必须原文附带。

### 1.1 权威优先级（冲突时自上而下裁决）

按 D29 的文档分层治理，效力等级已由 `doc/文档索引与效力等级.md` 定死：

```
L1  1. doc/架构决策记录.md（**v1.7**，D1-D40 / R1-R15）   ← 最高，唯一裁决依据
    2. contracts/（openapi/*.yaml、ws/events.md、mqtt/topics.md）  ← 接口字段唯一真源
    3. database/schema.sql + database/seed.sql        ← 数据面唯一真源
    4. doc/安全沙箱设计.md（v2.0）                     ← 沙箱唯一真源（替代原 docx）
    5. doc/文档索引与效力等级.md                        ← 判定"谁说了算"的入口
L2  6. doc/电子规划/p1/P1落地设计.md（当前阶段）         ← 技术设计：接口签名/数据结构/工具规格
    7. doc/多Agent执行计划.md（本文）                   ← 任务编排：波次/所有权/验收门禁
L3  8. 现有代码中"已做实"的部分（common/、auth/、schemas/、sandbox_guard.py、ws/client.ts）
    9. doc/电子规划/_L3归档_md/*.md（14 份 docx 副本）   ← 无效力，仅供追溯
```

**硬性规则**：
- L3 文档**无任何效力**，智能体**禁止**引用其中的表名、API 路径、阶段归属、技术选型、代码示例。
  L3 中出现而 L1 未出现的内容一律视为已作废，**不得擅自复活**；若认为某个 L3 设计确实需要，
  必须上报由人裁决并升级为 L1 决策。
- L2 只引用 L1、不得重新定义接口字段或表结构；L2 与 L1 冲突时以 L1 为准并回改 L2。
- 同级冲突时按 ADR §14 修订历史取**更晚**的裁决。
- 遇到本文第零章未列出的新矛盾，**必须停下上报，不得自行选择**。

### 1.2 文件所有权矩阵（防并行写冲突）

同一波次内，**每个路径只允许一个智能体写入**。跨所有权需求走协调智能体转交。

| 智能体 | 独占写权限 | 只读参照 |
|---|---|---|
| `AG-ARCH` 架构守门 | `doc/架构决策记录.md`、`doc/文档索引与效力等级.md`、`doc/安全沙箱设计.md`、`contracts/**`、本文档、`doc/电子规划/p*/` | 全部 |
| `AG-INFRA` 环境与数据 | `database/**`、`scripts/**`、`.gitignore`、`README.md`、`backend-java/pom.xml`、`ai-python/environment.yml`、`ai-python/requirements.txt`、`ai-python/.env.example` | `contracts/**` |
| `AG-JAVA` Java 后端 | `backend-java/src/**`（`common/` 除外；`auth/` 仅限新增 SMTP 发信实现，见 T4） | `contracts/openapi/java-api.yaml`、`database/schema.sql` |
| `AG-PY-CORE` Python 核心 | `ai-python/app/core/**`、`ai-python/app/routers/internal.py` | `contracts/openapi/python-internal.yaml` |
| `AG-PY-TOOL` Python 工具与安全 | `ai-python/app/tools/**`、`ai-python/app/safety/**`（含新增 `net_guard.py`）、`app/schemas/common.py` 的**新增异常类**（**不得改 `ErrorCode` 类本身**） | `doc/安全沙箱设计.md`、`sandbox_guard.py` 现有实现 |
| `AG-PY-VOICE` Python 语音 | `ai-python/app/services/asr.py`、`tts.py`、`ai-python/app/routers/voice.py`（**`app/schemas/voice.py` 属禁止改动区**，只读） | `contracts/openapi/python-voice.yaml` |
| `AG-PY-STATE` Python 状态与回调 | `ai-python/app/routers/ws.py`、`app/services/java_callback.py`、`app/services/vector_store.py`、`app/core/state.py` | `contracts/ws/events.md` |
| `AG-WEB` 前端 | `frontend/src/**` | `prototype/ui-prototype.html`（L3，仅视觉参照）、`contracts/**` |
| `AG-QA` 测试与验收 | `ai-python/tests/**`、`backend-java/src/test/**`、`scripts/verify-*.ps1` | 全部 |

> `AG-PY-CORE` 与 `AG-PY-STATE` 都需要 `app/core/state.py`：按上表归 `AG-PY-STATE`，
> `AG-PY-CORE`（T6 编排）**只调用不修改**；若需改状态字段，走 `AG-ARCH` 转交。
> 同理 `AG-PY-TOOL` 与 `AG-PY-CORE` 都涉及 `tools/registry.py`：归 `AG-PY-TOOL`，
> `AG-PY-CORE` 只通过 `assert_invokable()` / `list_enabled()` 读取。
> **Wave 1 的 T0**（`AG-PY-CORE`）获一次性受限授权可写 `app/core/config.py` 与 `.env.example`
> 的**指定增量**（见 §1.3 的例外说明与 §3.1 的 T0 卡）；T0 之外任何人不得写这两个文件。
> `.env.example` 在 T5 只做**核对与补漏**，且必须在 T0 合并之后（见 §3.1）。

### 1.3 禁止改动区

以下文件已被 `p0-handover.html` 第四节标注为"受保护文件"或已验证可用，
**任何智能体不得改写，只能新增文件或在获 `AG-ARCH` 明确批准后修改**：

- `ai-python/app/core/config.py`（192 行，百炼与兜底配置已调好）
- `ai-python/app/core/llm.py`（88 行）
- `ai-python/.env.example`
- `ai-python/app/schemas/ws_events.py`（372 行，6 类事件的 pydantic 模型，`extra="forbid"`）
- `backend-java/src/main/java/com/verbot/common/**`（横切能力已完整）
- `backend-java/src/main/java/com/verbot/auth/**`（唯一写满逻辑的模块）
- `frontend/src/ws/client.ts`、`frontend/src/api/request.ts`、`frontend/vite.config.ts`
- `contracts/ws/events.md` 第 1-3、6-7 节（已冻结的端点、鉴权、通用格式、重连策略）

> **已获批准的例外（一次，限定范围）**：`ai-python/app/core/config.py` 与 `ai-python/.env.example`
> 在 **Wave 1 的 T0 卡**中获得 `AG-ARCH` 的**受限修改授权**——**只允许按 T0 卡【动作】列出的
> 增量字段与那一处默认值修正**，其他一律视为越权。T0 是唯一可动它们的卡，
> 且**必须串行执行在 T1-T5 之前**（见 §3.1）。除 T0 外的任何智能体仍不得改写这两个文件。

**密钥铁律**（D10 / ADR §13）：`DASHSCOPE_API_KEY` 只从环境变量读取，
**禁止写入仓库任何文件**，包括示例、注释、测试固件、日志。提交前 `git status` 复核。

### 1.4 通用交付规范

每个智能体的每次交付必须同时满足：

1. **不留假实现**。沿用脚手架既有约定：未实现的能力抛 `NotImplementedYetError`
   或返回 HTTP 501 + 统一响应体，**禁止用静音音频、空列表、伪造成功冒充结果**
   （`app/schemas/common.py` 第 106 行已确立此规范）。
2. **命名规范**（ADR §7 / D5）：MySQL 表列、Redis 键、JSON 字段、API 路径段全 snake_case；
   Java 类内字段保持 camelCase，由 `spring.jackson.property-naming-strategy: SNAKE_CASE` 全局映射，
   **不要为了对外格式把 Java 字段写成下划线**。
3. **统一响应体**：`{code, message, data}`；分页 `{records, total, page, size}`。
4. **边界铁律**（ADR §5）：业务表只有 Java 能写；Python 仅对 `agent_memories`、
   `memory_vectors` 两张表有直连读写权（**不允许扩展**），对 `agent_configs` 只读；
   实时链路不绕 Java；Java 不做 AI 判断，Python 不做身份认证。
5. **注释标注阶段**：新增代码若属后续阶段能力，用 `TODO(P2)` / `TODO(P3)` 明确标注，
   与现有脚手架风格一致。
6. **Spring Boot 4 陷阱**（ADR §2 风险提示）：Boot 4 换代为 Jakarta EE 11（Tomcat 11 + Hibernate 7），
   网上教程多为 Boot 3 写法，**参考代码必须逐个核对 `jakarta.*` 包名**。
7. **每次交付自证**：附上可执行的验证命令与实际输出（见各任务的"验收"栏），
   不接受"应该可以了"。

### 1.5 阶段与工作流映射（D30 已裁决，v2.0 生效）

按 1.1，阶段名与日期以 ADR §9 为准。为填补"Java 后端与前端页面无阶段归属"的排期空洞，
设**三条并行工作流**，每条流在 P1-P4 内都有明确产出。**本节已由 D30 确认生效**，
并同步写入 ADR §9.3：

| 工作流 | 驱动者 | P1（10-06→10-26） | P2（10-27→11-23） | P3（11-24→12-21） | P4（12-22→01-11） |
|---|---|---|---|---|---|
| **W1 AI 运行时**（Python） | A | 语音闭环：ASR/TTS（HTTP 整段上传）、意图识别、单 Agent LangGraph 图、**6 个工具执行层**、L1 沙箱补齐 4 维度（含 SSRF 防护） | LangGraph 多 Agent 编排、Docker 沙箱 + 联网沙箱、流式音频 WS 端点、沙箱安全测试（D34）、2 象限记忆 | 记忆检索完善、**ChromaDB 向量检索**（D38 移入）、openWakeWord 接入 | 性能优化、断网兜底演练 |
| **W2 平台层**（Java + DB） | B / C | 修 `pom.xml`、`mvn compile` 通过、**真实导入 17 表**、`task` + `agent` 模块、API Key 下发、Redis 键落地、**QQ 邮箱 SMTP 通道**（D38） | `output`/`notification`/`search`/`skill`/`conversation`/`memory` 六模块、`callback` 完整落库 | 全局搜索、ChromaDB 桥接表、**Redis Stream 队列**、**短信通道**（D38 移入）、统计与审计 | 数据归档、压测 |
| **W3 前端**（Vue） | A / D | **桌面语音助手调试页**（Voice.vue，push-to-talk）+ WS 实时状态打通 | Agents / Tasks / Dashboard 三页真实数据绑定 + 多 Agent 状态可视化 | **12 页**全量、产出 / 通知 / 搜索页 | 双模式开关预留、体验打磨、答辩材料 |

> 该映射把 `P2_平台层阶段规划.docx` 的内容归入 W2/W3 的 P1-P3 段，
> 把 `P4_多Agent编排阶段规划.docx` 的 LangGraph 部分归入 W1 的 P2 段，
> ESP32 与 MQTT 全部移出 P1-P4（D7/D13，归 P5）。
> 这 5 份 docx 与 `分工文档.docx` 已按 D29 降级为 **L3 历史归档，无效力**。

---

## 第二章 Gate 0：P1 开工前的阻塞闭合

**Gate 0 未全绿，禁止派发第三章任何任务。** 预计 3-5 天（今天 10-01，ADR 定的 P1 起点是 10-06，正好够用）。

v1.0 把 Gate 0 分为"需人拍板"与"智能体可执行"两类。**需人拍板的部分已于 2026-10-01 全部完成**（见 2.1 的 D29-D39），
因此 Gate 0 现在**全部可由智能体执行**，无需再等待人工决策。

### 2.1 已裁决决策表（原 H1-H6，2026-10-01 全部拍板）

以下决策已写入 `架构决策记录.md`（现 **v1.7**；**D40 为 v1.7 新增，见 §2.1 与 §3.1**），智能体**直接执行，不得再当作开放问题重新讨论**。

| 决策号 | 原编号 | 结论 | 影响 |
|---|---|---|---|
| **D29** | — | **文档分层治理**：L1 活文档 / L2 阶段落地设计 / L3 历史归档。14 份 docx 与 4 份规划 html 全部降级 L3 只读，md 副本落盘 `doc/电子规划/_L3归档_md/`。**智能体禁止引用 L3 内容编码** | 新增 `doc/文档索引与效力等级.md` |
| **D30** | H1 | **阶段体系以 ADR §9 为准**，五份阶段 docx 的旧划分作废；另设 **W1 AI 运行时 / W2 平台层 / W3 前端** 三条并行工作流横跨 P1-P4，填补"Java 13 模块与前端 12 页无阶段归属"的空洞 | ADR §9.3 已重排；本文 1.5 节生效 |
| **D31** | H2 | **P1 语音走 HTTP 整段上传**（push-to-talk 松键即传）；**流式音频 WS 端点推迟 P2**。`schemas/voice.py` 现有模型已是整段形态，无需改 schema | `voice.py`、`Voice.vue` |
| **D32** | H6 | **L1 沙箱四个维度在 P1 落地**：文件类型黑名单、100MB 上限→413、每 Agent 每分钟 60 次→429、**出站请求校验（SSRF 防护）**。Shell 命令维度随 L2 Docker 在 P2 | `sandbox_guard.py`、新增 `net_guard.py` |
| **D33** | H5 | **四象限记忆 P1-P2 只做 2 象限**（私有长期 + 私有短期）；第 4 象限「全局短期」排 **P3 后期**；`需求文档` §2 的"P0 必须"表述更正 | `core/memory.py`、Redis `session:global` 推迟启用 |
| **D34** | — | **沙箱安全测试从 P3 移回 P2**（与 Docker 沙箱交付同期） | ADR §9.4 |
| **D35** | — | **执行主体 = 四人各驱动智能体**：保留 A/B/C/D 分工，9 个 `AG-*` 角色映射到成员（见 ADR §10）；"D 能力受限"规则改为"**D 只驱动模板化 CRUD 类智能体**" | ADR §10 新增映射表 |
| **D36** | — | **P1 实现 6 个工具全量**：`file_search`/`file_read`/`file_write`/`system_monitor`/`web_search`/`web_scrape`。`file_write` **正式纳入清单**（ADR 原 §11 遗漏）。`code_exec`/`shell_exec` 仍属 P2 | `tools/`、`seed.sql`、`registry.py` |
| **D37** | — | `web_search` = **百炼 `enable_search: true`**（复用 `DASHSCOPE_API_KEY`，零新依赖），抽象 `SearchProvider` 接口；`web_scrape` = **P1 用 `httpx` 直抓** + D32 出站校验，**Playwright 渲染型抓取属 P2** | `tools/`、新增 `net_guard.py` |
| **D38** | — | **三项从 P2 推 P3**：ChromaDB 向量检索、Redis Stream 队列、阿里云短信通道。**但 QQ 邮箱 SMTP 通道提前到 P1**（只需授权码、零成本、无需资质审核，可支撑注册与邮箱验证码登录）。D22 据此拆为两条通道、两个阶段 | `auth` 模块、ADR §9.3 |
| **D39** | B4 | **承认 kebab-case 为多词路径段的例外**，`java-api.yaml` 现有 8 处**无需改动**；路径参数统一为带资源名形式（`{notification_id}` 而非 `{id}`）。D5 对 JSON 字段/Redis 键/表列的 snake_case 要求不变 | ADR §7 已补说明 |

**另有 5 项无需决策、直接按既有文档纠正**（依据已在括号内给出，不占决策带宽）：

| # | 纠正项 | 依据 |
|---|---|---|
| C1 | 语音接口鉴权由 `X-Internal-Key` **改为 JWT** | ADR §8 既有铁律"用户侧全部走 JWT，`X-Internal-Key` 仅用于 `/api/v1/callback/**`"；D14 定语音助手是浏览器 Vue 页面，前端持不了内部密钥 |
| C2 | `~/Desktop` **不进全局白名单**；P1 演示靠把演示 Agent 的 `workspace_path` 配为桌面 | 《安全沙箱架构设计》§1.1.1 明令"禁止读取其他用户目录"；`sandbox_guard` 已支持 `workspace_path`，零代码改动 |
| C3 | `code_exec` 的 `phase` 统一为 **P2**（`seed.sql` 那处是错的） | ADR D15 |
| C4 | `session:global:{user_id}` 类型统一为 **List** | ADR §15 第 2 条（09-28 裁决，比 §6 的 Hash 更晚），v1.6 已回填 §6 |
| C5 | 前端页面数以实际 **12 个 views** 为准（ADR 原写"8 个"） | `frontend/src/views/` 实测；v1.6 已更正 §9.1 |

**新发现并已裁决的 2 项**（v1.0 未列出）：

| # | 问题 | 裁决 |
|---|---|---|
| N1 | **API Key 传递契约未定义，三份材料三种说法**：沙箱 docx §4.1 写 `GET /api/v1/api-keys/{keyId}/decrypt`（该端点在 `java-api.yaml` 47 个路径中**不存在**）；`orchestrator.py` L99 写"启动时从 Java 拉取（契约 5.8/12.3）"；`schemas/internal.py` L67 写"契约未定义"。**这是 P1 硬阻塞**——没有 Key，`core/llm.py` 无法调用百炼 | Java 在 `POST /api/v1/agents/{agent_id}/start` **请求体内**下发解密后的 Key，字段 `api_key`、类型 `SecretStr`。**不新增 decrypt 端点**（多一个端点=多一个泄漏面）。G0-3 写入契约 |
| N2 | **`web_search`/`web_scrape` 的搜索方案从未选型**：ADR 与《技术选型表》只定了 Playwright 与 psutil，**从未定过用哪家搜索 API**；而 D27 把 Playwright 放在 P2 联网沙箱，意味着这两个工具事实上无法在 P1 落地——与 D36"P1 做 6 个工具"直接冲突 | 经核实**百炼 Qwen 自带联网搜索**（`enable_search: true`，强依赖实时信息时 `forced_search: true`），复用同一 `DASHSCOPE_API_KEY`，**零新依赖、零新密钥、零选型争议**。定为 D37 |

### 2.2 G0-A：智能体可执行的 Gate 0 任务

#### G0-1 · `AG-INFRA` · 修复 Java 依赖版本并首次编译（闭合 B2 / A2）

| 项 | 内容 |
|---|---|
| 输入 | `backend-java/pom.xml` 第 55-71 行 |
| 动作 | ① `mybatis-plus.version` 3.5.9 → **3.5.17**；② 复核 `sa-token.version` 1.46.0、`springdoc.version` 3.1.1（已确认正确，去掉 `TODO(版本核对)` 注释）；③ **新增 `spring-boot-starter-mail` 依赖**（已核实原 pom 中缺失；D38 把 QQ 邮箱 SMTP 通道排在 P1，T4 需要它但被禁止改 pom，不补则形成流程死锁。版本交由 Boot BOM 管理，**不要写死**）；④ 执行 `mvn -q compile`；⑤ 若失败，逐个核对 `jakarta.*` 包名（Boot 4 陷阱） |
| 禁止 | 不得改 `spring-boot-starter-parent` 4.0.8 与 `java.version` 21（已核实）；不得动 `common/`、`auth/` 代码；除 ③ 之外不得新增任何其他依赖 |
| 验收 | `mvn compile` 退出码 0；`mvn dependency:tree` 中可见 `spring-boot-starter-mail`；`mvn spring-boot:run` 后 `curl http://localhost:8080/health` 返回统一响应体（**注意：`HealthController` 映射的是 `/health`，不带 `/api/v1` 前缀**，且已在 `SaTokenConfig` 中放行免鉴权）；`pom.xml` 内不再残留 `TODO(版本核对)`；报告含「给 T4 的移交说明」 |

#### G0-2 · `AG-INFRA` · 复验本机数据库并冻结工具清单（闭合 A2 / B1）

| 项 | 内容 |
|---|---|
| 输入 | `database/schema.sql`、`database/seed.sql`、`scripts/import-db.ps1`、`ai-python/app/tools/registry.py` |
| 动作 | ① **本机 MySQL 已是 P1 唯一数据源**（ADR v1.7 §15 第 24 条；`docker-compose.yml` 的 mysql 服务已挂 `profiles: [docker-mysql]` 不默认启动）；用 `scripts/import-db.ps1` 做一次**幂等重跑**并留存完整输出——**该脚本已于 2026-10-01 在本机 MySQL 8.0.46 实测通过**（17 表 / 28 外键 / 8 JSON 列 / 6 行 skills / 0 视图 / 0 触发器），ADR §15 末尾「未在真实 MySQL 上执行过」的风险条目**已关闭**；② 新建**只读**校验脚本 `scripts/verify-db.ps1`，覆盖 17 表、28 外键、索引/列命名、旧表名残留、字符集、JSON 列数；③ 按《P1 落地设计》**§4.8 冻结表**修 `seed.sql`：补 `file_write` 与 `shell_exec`、`code_exec` 的 `phase` 由 P1 改为 **P2**（纠正项 C3，依 D15）、`file_search`/`file_read`/`web_search` 的 `phase` 统一为 **P1**，共 **8 条**；④ 再跑一次 `import-db.ps1` 验证幂等；⑤ 在 `registry.py` 补登记 `web_search`/`web_scrape`/`system_monitor`，与 seed 逐项对齐（D36） |
| 注意 | 本机 MySQL **没有"数据卷"概念**，**不要**执行 `dev.ps1 reset`（它删的是 Redis 卷，与本库无关）；重建数据用 `import-db.ps1`（幂等），仅需清库时才加 `-Drop`。root 密码由人提供，**不得写入仓库任何文件或报告** |
| 禁止 | 不得为绕过报错而删字段/删外键；如需改 `schema.sql` 必须同步 `数据库设计.html`（handover §6"想加字段"三处同改规则）；不得修改 `app/tools/registry.py`（只列待改清单，实际改动由 T1 执行） |
| 验收 | `SHOW TABLES` 返回 17 行；**外键 28 条**；`SELECT skill_code, phase, is_active FROM skills ORDER BY skill_code` 返回 **8 行**且与 `registry.py` 的 `_BUILTIN_TOOLS` **逐项一致**；`verify-db.ps1` 可独立运行；附 `import-db.ps1` 的完整输出 |

#### G0-3 · `AG-ARCH` · 补齐语音契约、API Key 传递与 48 处 TODO（闭合 A4 / N1 / A2）

| 项 | 内容 |
|---|---|
| 输入 | `contracts/openapi/python-internal.yaml`（8 处 TODO）、`java-api.yaml`（40 处 TODO）、`contracts/ws/events.md` §5.6、《P1 落地设计》§三与 §7.2 |
| 动作 | ① **新建 `contracts/openapi/python-voice.yaml`**：`POST /api/v1/voice/asr`、`POST /api/v1/voice/tts` 的完整请求/响应体（直接采用 `app/schemas/voice.py` 现有模型，D31 已确认形态一致）、**鉴权为 JWT**（纠正项 C1）、音频格式与采样率（D26：`pcm_16bit_16khz_mono` / 16kHz）、上传上限；② **在 `python-internal.yaml` 的 `AgentStartRequest` 补 `api_key` 字段**（类型 string，描述注明 Python 侧用 `SecretStr` 承载、日志自动遮蔽）——这是 N1 的裁决，**不新增 `/decrypt` 端点**；③ 回填 `events.md` §5.6 `tts_request` 的正式 payload，删除"占位推导/存疑说明"字样；④ 清零 P1 链路上的 TODO：`/api/v1/tasks/execute`（响应体）、`/api/v1/tasks/{task_id}/stop`、`/api/v1/agents/{agent_id}/start`、`/api/v1/callback/tasks/{task_id}/status`、`/api/v1/callback/tasks/{task_id}/steps`；⑤ 按 D39 **保留** 8 处 kebab-case 不改，但把裸 `{id}` 路径参数统一为带资源名形式（如 `{notification_id}`），并把 `prototype/ui-prototype.html` 与 `P0待办清单.html` 里的 `/api/v1/password/reset`、`/api/v1/conversations`、`/api/v1/user/*` 对齐到 yaml 正式路径；⑥ 其余非 P1 的 TODO **保留但标注计划清除阶段**（P2 或 P3），不要为清零而虚构字段 |
| 禁止 | **不得虚构字段**。源文档确实没有的，保留 `# TODO 待确认` 并列出候选方案上报（`schemas/callback.py` 第 93 行已确立此纪律）；不得改 `events.md` 第 1-3、6-7 节（已冻结） |
| 验收 | 三份 yaml 能被 OpenAPI 解析器正常解析（`npx @redocly/cli lint` 或等效）；P1 链路 5 个接口 TODO 清零；`python-voice.yaml` 存在且鉴权为 JWT；`AgentStartRequest.api_key` 已定义；`tts_request` 有正式字段表 |

#### G0-4 · `AG-ARCH` · 消除双真源与文档漂移（闭合 A3 / B3 / B5 / B6 / B7）

| 项 | 内容 |
|---|---|
| 已完成部分 | ✅ **D29 文档分层治理已落地**：`doc/文档索引与效力等级.md`（L1/L2/L3 效力裁决表）已建立；14 份 docx 的 markdown 副本已落盘 `doc/电子规划/_L3归档_md/` 并带过期水印；`doc/安全沙箱设计.md` v2.0 已替代《安全沙箱架构设计.docx》并彻底移除 Pyodide；ADR 已升 **v1.6**（新增 D29-D39、回填 §6 Redis 类型、重排 §9 三工作流、§10 智能体映射、§11 沙箱两层化、§15 新增第 9-18 条）；`doc/电子规划/p1/P1落地设计.md` 已建立，填补了 p1 空目录 |
| 剩余动作 | ① **A3**：清理 6 个 Python 文件里的 `scaffold_spec.md` 引用，改指向 ADR 决策号（对照表见 `doc/文档索引与效力等级.md` **§七**）；② **B5**：`需求文档` §2 的优先级 P0/P1/P2 改名 **M0/M1/M2**（消除与阶段号的一词两义），并把"四象限记忆系统 = P0 必须"按 D33 更正；③ 在 14 份 L3 归档 md 的水印中确认已指向正确的 L1 清单；④ 同步更新 `P0待办清单.html` 的 v1.0→v1.6、JDK 17→21、5 条 Skill→8 条、16 表→17 表 |
| 说明 | **不再逐条修订 docx 正文**（D29 已定：L3 只读、不维护）。docx 是二进制、改动成本高且易引入新错，加了过期水印后智能体读到即会跳过。原 v1.0 建议的"P1/P2 两份必须逐条改"已被 D29 + 《P1 落地设计》取代——P1 的派活依据现在是 L2 的《P1 落地设计》，不再是那份 docx |
| 验收 | `grep -r "scaffold_spec" .` 无匹配；ADR §6 与 §15 对 Redis 类型表述一致（已确认）；14 份归档 md 均带水印；`需求文档` 副本的优先级已改名或有明确的改名说明 |

#### G0-5 · `AG-INFRA` + 人 · 验证百炼三模型（闭合 A2 的最高风险项 T30）

| 项 | 内容 |
|---|---|
| 动作 | ① 在 `.env`（**不入库**）配置 `DASHSCOPE_API_KEY`；② 写一次性探针脚本（放临时目录，不进仓库）分别调用 `qwen3.8-flash`（OpenAI 兼容）、ASR（**DashScope 原生 WebSocket**，型号按下方"候选顺序"逐个试）、`qwen-audio-3.1-tts-flash` + 音色 `longanwen_v3.1`（同系列，跨系列会直接 `InvalidParameter`）；③ **额外验证 `enable_search: true` 与 `forced_search: true` 可用**（D37 的 `web_search` 完全依赖此项，若不可用则 D36 的"6 个工具全做"需重新裁决）；④ 记录实际模型名与延迟；⑤ 产出 **【双通道裁决表】的云端列**（首字延迟 / 准确率 / 是否额外计费 / 能否离线），供与 G0-7 的本地通道指标对比 |
| 候选顺序 | ADR 记的 `qwen-audio-3.1-asr-flash-streaming` → 官方文档当前的 `qwen3-asr-flash-realtime`（地址 `wss://{WorkspaceId}.cn-beijing.maas.aliyuncs.com/api-ws/v1/realtime`，**最可能成功，优先试**）→ 控制台里不带 filetrans 后缀的「千问3-ASR-Flash」。**明确排除** `qwen-audio-3.1-asr-flash-filetrans` 与 `-message`：两者属「非实时语音识别」分类，其中 filetrans 是**异步任务模型**且**仅接受公网音频 URL**（不支持本地文件上传），与 D31「浏览器整段上传」架构完全错配（详见 ADR §15 第 22 条） |
| 关键 | ADR §13 把此项列为第一条风险；`P0待办清单` 注明"建议第 1 周就做掉，它是全项目唯一可能推翻语音/LLM 选型的点"。**ASR/TTS 必须走 DashScope 原生 WebSocket，误用 OpenAI 兼容客户端会直接失败**；ASR 的**手动模式**（`enable_turn_detection=False` + `commit()`）必须验证通过——它正是 D31 整段上传的形态。本任务**不验证本地语音通道**（faster-whisper 已由 D40 作废，本地通道改 SenseVoice 独立服务，见 G0-7） |
| 失败预案 | 若返回 400/`InvalidParameter`，以百炼控制台"模型广场"当前模型名为准回填，并由 `AG-ARCH` 同步更新 ADR D10/D18/D19。**若 `enable_search` 不可用**，`web_search` 需改走第三方搜索 API，此时必须上报由人重新裁决 D37（会引入新密钥与新计费账号） |
| 验收 | 三个模型 + `enable_search` 各有一次成功调用日志（含返回片段，**日志中密钥必须脱敏**）；ASR 的手动模式验证通过；【双通道裁决表】的云端列已填数字；`git status` 确认 `.env` 未被跟踪 |

#### G0-6 · `AG-INFRA` · 锁定 Python 环境（闭合 C 级第 1 项）

| 项 | 内容 |
|---|---|
| 动作 | 按《P1 落地设计》**§十**执行：① `conda env create -f ai-python/environment.yml`，记录求解是否冲突（文件末尾已写好三级降级预案）；② **移除** `langchain-sandbox`（Pyodide 方案已作废，ADR §11.1 / D15）、`playwright`（D37：P1 不做渲染型抓取，P2 再随联网沙箱引入）与 **`faster-whisper`**（D40：本地 ASR 改为 SenseVoice 独立服务，**不在本环境内**，见 G0-7）；③ **新增** `websockets`（dashscope 原生 WS 通道）、`python-multipart`（FastAPI 表单/文件上传必需）、`selectolax`（`web_scrape` 的 HTML 解析）；④ 为关键依赖补**确切版本**：fastapi / uvicorn / langgraph（ADR 要求 conda-forge **1.2.11+**）/ langchain / dashscope / chromadb / redis / httpx；⑤ **不加** `silero-vad`（VAD 属 P2，ADR §9.5）、**不加**任何音频采集库（D31）、**不加** `funasr`/`torch`/`torchaudio`/`modelscope`（D40 硬约束） |
| 禁止 | 不得改 `python=3.13` 与 conda 段在 pip 段之前的顺序（文件注释已说明该约束）；不得因求解冲突擅自降级 Python；**不得**把任何本地语音推理依赖装进本环境（D40） |
| 验收 | `conda activate verbot` 成功；`python -c "import fastapi, langgraph, dashscope, chromadb, redis, httpx, psutil, selectolax"` 无报错；`pytest` 现有 **39 个用例保持全通过**；导出 `conda list --explicit` 存档以保证四人环境可复现；`environment.yml` 中已无 `langchain-sandbox`、`playwright`、**`faster-whisper`**，且 `conda list -n verbot` 中**无** `torch`/`funasr` |

#### G0-7 · `AG-INFRA` + 人 · 部署本地语音通道（SenseVoice-Small 独立服务）

| 项 | 内容 |
|---|---|
| 背景 | **ADR v1.7 新增 D40**：本地语音通道**不再是"兜底"**，而是与 D18 云端通道**地位对等的一条通道**；模型由 faster-whisper 改为 **SenseVoice-Small**；且**不以 Python 库形式装进主环境**，而是部署为**独立 HTTP 服务**（理由：① 避免 torch 把 `environment.yml` 体积翻数倍与 conda 解算冲突；② `AutoModel.generate()` 同步阻塞会卡死 FastAPI 事件循环） |
| 动作 | ① 在 **`ai-python` 主 conda 环境之外**（如 `conda create -n verbot-asr`）部署 SenseVoice-Small（**首选官方 `funasr-server`**——它自带 OpenAI 兼容端点，须用 `--port` 覆盖其默认的 8000；纯二进制备选为官方 `runtime/llama.cpp`），暴露**OpenAI 兼容**的 `POST /v1/audio/transcriptions`；② 用与 G0-5 **完全相同**的测试音频，实测首字延迟 / 整段耗时 / 准确率 / CPU 内存 / P50 / P95；③ **断网测试**并留证据；④ 确认主环境干净（`conda list -n verbot \| Select-String "torch\|funasr"` 无输出）；⑤ 产出 **【双通道裁决表】的本地列**与**主通道建议 + 理由**；⑥ 建议一个 `asr_local_base_url` 值供 T0/T5 使用 |
| 禁止 | 不得修改 `ai-python/` 下任何文件（含 `environment.yml`、`config.py`、`asr.py`、`.env.example`）；不得修改 `scripts/**`、`contracts/**`、`database/**`、`backend-java/**`、`frontend/**`；**服务端一切文件必须放仓库外**；**禁止** `trust_remote_code=True`；`device` 必须为 `cpu`（除非人确认有 CUDA）；**不得把 `funasr`/`torch` 装进 `verbot` 主环境**；不得自行修改 `asr_provider` 默认值 |
| 验收 | 服务可一键启动并返回正确文本；模型确认为 SenseVoice-Small；模型对象**启动时构建一次**并复用、推理**不阻塞**事件循环（附代码片段）；指标齐全；**断网仍可识别**；`conda list -n verbot` 无 `torch`/`funasr`；报告含【双通道裁决表】与主通道建议；`git status` 证明仓库只新增报告 |

### 2.3 Gate 0 出口标准

全部满足才可进入第三章：

- [x] ~~H1-H6 六个决策有书面答案~~ → **已完成**：D29-D39 已写入 `架构决策记录.md`（现 **v1.7**，并含 **D40** 语音双通道）的 §1 与 §14 修订历史
- [x] ~~数据库只在静态层面校验过~~ → **已完成（2026-10-01）**：`schema.sql` + `seed.sql` 已在本机 MySQL **8.0.46** 实跑通过（17 表 / 28 外键 / 8 JSON 列 / 6 行 skills / 0 视图 / 0 触发器），复现脚本 `scripts/import-db.ps1` 已落盘；ADR §15 末尾该风险条目**已关闭**。G0-2 只需**复验**并产出 `verify-db.ps1`
- [ ] `mvn compile` 通过（`mybatis-plus` 已改 3.5.17、已补 `spring-boot-starter-mail`），Java 8080 可启动并响应 `GET /health`
- [ ] `skills` 表由 6 条改为 **8 条**（补 `file_write`/`shell_exec`、`code_exec` 改 P2、三条 P0 改 P1），与 `registry.py` 的 `_BUILTIN_TOOLS` **逐项一致**（含 `phase`；核对基线：外键 28 条）
- [ ] P1 链路上 5 个接口的契约 TODO 清零；**新建 `contracts/openapi/python-voice.yaml`**；`AgentConfig.api_key` 与 `TaskExecuteRequest.user_id` 写入 `python-internal.yaml`（N1，见《P1 落地设计》§7.2）；`tts_request` payload 正式化；40402 语义统一为「Agent 不存在」
- [ ] 百炼三模型各有一次成功调用记录；**ASR 型号已从「实时语音识别」分类中实测确定**（明确排除 filetrans / message，见 ADR §15 第 22 条）；ASR 的**手动模式**（`commit()`）验证通过；**并验证 `enable_search: true` 可用**（D37 依赖此项）
- [ ] `conda env create` 成功且 39 个 pytest 用例全通过；`langchain-sandbox`、`playwright`、**`faster-whisper`** 已从 `environment.yml` 移除，且其中**无** `funasr`/`torch`；关键依赖已锁版本
- [ ] **本地语音通道（SenseVoice-Small 独立服务）已可用**（D40 / G0-7）：可一键启动、断网仍可识别、主环境未被污染
- [ ] **【双通道裁决表】已填齐**（云端列来自 G0-5、本地列来自 G0-7），主通道建议已给出（**默认值变更由人拍板后由 AG-ARCH 改 ADR 与 T0 落码**）
- [ ] 全仓库无 `scaffold_spec` 引用；`doc/文档索引与效力等级.md` 已就位；14 份 docx 的 md 副本已落盘并带过期水印
- [ ] **QQ 邮箱 SMTP 通道可用**（D38）：能真实发出验证码邮件，`verification_codes` 表落库正确

---

## 第三章 P1 语音闭环：多 Agent 执行波次

**P1 目标**（ADR §9）：按键触发 → ASR → 单 Agent → TTS 播报；桌面语音助手调试页可用；能读写本地文件。
**周期**：2026-10-06 → 10-26（3 周）。
**验收采用双重标准**（ADR §9）：语音问答闭环 **与** 本地文件读写，**两项都达标才算通过**。

三个波次串行，波次内任务并行。**波次内并行的前提是文件所有权不重叠**（见 1.2）。

### 3.1 Wave 1（第 1 周）：五个互不依赖的能力，可完全并行（**前置一张 T0，串行**）

> **T0 是前置卡，必须最先完成并合并**：T1/T2/T3 都需要 `config.py` 里目前不存在的配置项，
> 而 `config.py` 属 §1.3 的禁止改动区。若三张卡直接并行，会各自去改同一个受保护文件而冲突。
> 因此先串行做一张 **T0（受控扩展 `config.py`，`AG-PY-CORE` 执行、`AG-ARCH` 批准）**，
> 完成后 T1-T5 才可并行。T0 的完整提示词见 `doc/电子规划/p1/P1-Wave1任务提示词.md`。

#### T0 · `AG-PY-CORE` · 受控扩展 `config.py`（**前置，串行，必须先合并**）

| 项 | 内容 |
|---|---|
| 输入 | `app/core/config.py`（192 行，**本卡获受限授权修改**）、`app/.env.example`、《P1 落地设计》**§10.1/§10.2/§10.3/§10.4**（+ **D40 相关的 §10.0/§10.5**）、`doc/多Agent执行计划.md` §1.3 |
| 动作 | ① **新增** JWT 相关（`jwt_secret: SecretStr`、`jwt_algorithms` + `require_jwt_secret()`）；② **新增** L1 沙箱文件与限流（`file_read_max_mb=100`、`file_read_max_chars=20000`、`file_type_blocklist`、`tool_rate_limit_per_min=60`、`sandbox_temp_dirname`）；③ **新增** 出站校验（`web_scrape_allowed_domains`/`_ports`/`_max_response_mb`/`_timeout_*`）；④ **新增** 语音上传上限（`voice_upload_max_mb=5`、`voice_upload_max_seconds=60`）；⑤ **新增 D40 的 `asr_local_base_url: str = ""`**（本地语音通道地址，**默认留空，端口由 G0-7 回填**）；⑥ **修正** `asr_fallback_enabled` 默认值 `True` → `False`（与 D20/D40 一致，**唯一被授权的既有默认值改动**）；⑦ 为 `tts_provider` 的废弃 `edge` 分支、`asr_fallback_model_size`/`asr_fallback_device` 的 D40 新语义**只加注释、不改类型与默认值**；⑧ 补 8 个解析/判定计算属性（含 **`asr_uses_local_channel`**、**`asr_local_base_url_normalized`**）；⑨ 更新 `.env.example` 占位与单测 |
| 关键 | **只做增量**：既有字段的名称/类型/默认值一个都不许动（除第 ⑥ 项与第 ⑦ 项的注释）。**`asr_provider` 的 Literal 取值 `"bailian_streaming"` 不得改名为 `"cloud"`**——D40 文中的 "cloud" 只是叙述用语，改名会连带破坏受保护文件 `asr.py` 的分派与既有 `.env`。`asr_local_base_url` 的端口**不得猜写**（6379/8001 属 Redis Stack，3306 属本机 MySQL，8000/8080/5173 属本项目服务） |
| 禁止 | 不得改 `llm.py`、`asr.py`、`sandbox_guard.py` 等受保护文件；不得改 `environment.yml`（G0-6 范围）；不得把任何真实密钥写入默认值或 `.env.example` |
| 验收 | 既有字段全部未变（附 `git diff`）；新增 5 组 15 个字段 + 8 个计算属性；`asr_fallback_enabled` 默认 `False`；**`asr_local_base_url` 默认 `""` 且 `asr_provider` 取值未改名**；`pytest` 原 39 用例不回归；报告给出给 G0-7 的端口回填约定 |

#### T1 · `AG-PY-TOOL` · 六个工具执行层 + L1 沙箱补齐

> **本卡是 P1 最大的单卡**（D36 把工具从 3 个扩到 6 个，D32 又加了 4 个 L1 维度）。
> 内部按下列顺序推进，**不要一次性全铺开**：①②③ → ④⑤ → ⑥⑦⑧。
> 详细技术规格见 `doc/电子规划/p1/P1落地设计.md` **§四**（含每个工具的参数、返回结构、安全约束）
> 与 `doc/安全沙箱设计.md` **§3**（L1 六维度与三处白名单根）。

| 项 | 内容 |
|---|---|
| 现状 | `tools/registry.py` 只有 `ToolSpec` **元数据**，6 个工具的执行函数**全部不存在**；`sandbox_guard.py` 的 6 个 L1 维度**只实现了 1 个**（文件路径），且三处白名单根**缺临时目录 `%TEMP%/verbot/`** |
| 输入 | `app/tools/registry.py`、`app/safety/sandbox_guard.py`（`resolve_safe_path` 已可用且质量良好）、`environment.yml`（`pypdf`/`python-docx`/`openpyxl`/`psutil`/`httpx` 已就位）、G0-5 的 `enable_search` 验证结论 |
| 动作 ①②③ | **file 三件**：新建 `app/tools/file_tools.py` 实现 `file_search`/`file_read`/`file_write`。每次文件访问前必须调 `resolve_safe_path()`；`file_read` 支持 PDF/Word/Excel/TXT/MD/CSV/JSON；**`file_write` 只允许写 `output/`**，写完经 `java_callback` 登记到 `outputs` 表；在 `registry.py` 的 `ToolSpec` 增 `handler` 字段绑定执行体，并定义统一的 `ToolResult` 返回结构 |
| 动作 ④⑤ | **L1 沙箱补齐**（D32）：在 `default_allowed_roots()` 补第三处根 `%TEMP%/verbot/`；实现文件类型黑名单（`.exe`/`.bat`/`.ps1`/`.cmd`/`.com`/`.scr`）、100MB 上限（**413**，D28）、每 Agent 每分钟 60 次限流（**429**）；**错误码一律复用既有冻结码值，不得新增**（ADR §15 第 19 条）：文件类型拦截与 SSRF 拦截用 `FORBIDDEN`(40301)，100MB 超限用 `PARAM_INVALID`(40001) + `http_status=413`，限流用 `RATE_LIMITED`(42901)；另新增 4 个继承 `ApiError` 的**异常类**（`FileTypeBlockedError` / `OutboundBlockedError` / `RateLimitedError` / `UpstreamError`）承载，风格与既有 `ToolBlockedError` 一致，详见《P1 落地设计》§9.1-§9.2 |
| 动作 ⑥⑦⑧ | **web 两件 + 监控**（D36/D37）：新建 `app/safety/net_guard.py` 实现 `assert_outbound_allowed()`——协议限 http(s)、端口限 80/443、域名白名单从 `.env` 的 `WEB_SCRAPE_ALLOWED_DOMAINS` 读（**不硬编码**）、**DNS 解析后逐个校验全部 A/AAAA 记录**拒绝内网/环回/链路本地（含 `169.254.169.254`）/组播/保留段；`web_scrape` 用 `httpx` 直抓且 `follow_redirects` **每跳重新校验**；`web_search` 走百炼 `enable_search: true` 并抽象 `SearchProvider` 协议；`system_monitor` 用 `psutil`，进程明细**不得含其他用户的命令行** |
| 禁止 | 不得实现 `shell_exec`/`code_exec`（P0/P1 禁用，D15）；**不得放宽 `sandbox_guard` 的任何现有校验，只能新增维度**；不得改现有函数签名；**不得把 `resolve()`+`normcase`+`commonpath` 退化为 `startswith`**（P1 阶段规划 §3.4 的示例写法是错的，可被大小写与前缀绕过）；不得引入 Pyodide / `langchain-sandbox` / Playwright（前两者已废弃，后者属 P2）；**不得为绕过 SSRF 校验而只校验域名字符串不解析 IP** |
| 验收 | 覆盖《P1 落地设计》§1.2 的 **S1-S10 全部安全用例**；6 个工具各有一个真实调用用例（`file_read` 需覆盖 PDF/DOCX/XLSX/TXT 四种）；`registry.py` 的工具清单与 `seed.sql` 的 8 条 `skills` **逐项一致**；`pytest` 全绿且原 39 用例不回归 |

#### T2 · `AG-PY-VOICE` · ASR + TTS 真实实现

| 项 | 内容 |
|---|---|
| 现状 | `asr.py`(155 行)/`tts.py`(112 行) 全是骨架，所有方法抛 `NotImplementedYetError`。`schemas/voice.py` 的模型**已经是整段上传形态**（`audio_base64` 一次性提交），与 D31 一致，**无需改 schema** |
| 输入 | G0-3 新建的 `contracts/openapi/python-voice.yaml`、G0-5 的**云端**模型验证结论、**G0-7 的本地通道实测结论（端口/接口形态/断网可用性）**、T0 扩展后的 `app/core/config.py`（受保护，只读）、《P1 落地设计》**§三 + §10.0/§10.2/§10.5** |
| 动作 | ① `asr.py`：**按 D40 实现双通道**。**云通道**（`asr_provider="bailian_streaming"`）接 dashscope **原生 WebSocket**（型号与端点**以 G0-5 实测为准**），实现握手/鉴权/音频帧封装/结果拼接；**本地通道**（`asr_provider="local"`）用 **httpx** 调 G0-7 部署的 **SenseVoice-Small 独立 HTTP 服务**（OpenAI 兼容 `POST {asr_local_base_url}/v1/audio/transcriptions`，multipart），返回 `provider="sensevoice_local"`；`ASR_FALLBACK_ENABLED=true` 时才做主通道失败切换（**默认关闭**，D20/D40 精神）；② `tts.py`：接 dashscope 实时合成（`qwen-audio-3.1-tts-flash` + 音色 `longanwen_v3.1`），P1 拼接全部分片后一次性返回 `audio_base64`，P2 再改边合成边播；③ **`voice.py` 鉴权由 `require_internal_key` 改为 JWT**（纠正项 C1，依 ADR §8 铁律），新建**真实校验签名**的依赖（**不要**复用 `ws.py` 那个只验结构不验签名的旧逻辑）；④ 音频格式对齐 D26：`pcm_16bit_16khz_mono`、16kHz；本地服务若要求 WAV 容器则由 `asr.py` 封装；⑤ 加上传上限（≤5MB / ≤60 秒，超限 413） |
| 关键 | **云通道** ASR/TTS 必须走 DashScope 原生 WebSocket，不能复用 OpenAI 兼容客户端（ADR §13）；**本地通道恰恰是 OpenAI 兼容接口**，但用 `httpx` 直连、**不引入 `openai` 包**、两条通道**不共用**客户端配置。TTS 的 `model` 与 `voice` **必须同系列**，跨系列直接 `InvalidParameter`（D19）。注意 D31 的区分：**传输形态是整段上传，但云通道模型仍用实时版本**，两者不矛盾。**本地通道未配置（`asr_local_base_url` 为空）或服务不可用时必须给明确报错，不得静默返回空文本** |
| 禁止 | **不得用静音音频或占位音频冒充合成结果**（`tts.py` 第 103 行已明令）；不得返回空字符串冒充识别结果，失败必须抛错由 `main.py` 转 501/502；不得改 `config.py`；**不得保留 `X-Internal-Key` 作为 voice 接口的鉴权**（前端持不了内部密钥，写进前端等于泄漏）；**不得在 `asr.py` 里导入或加载 `faster-whisper`/`funasr`/`torch`/`torchaudio`**（D40），也不得把本地服务起在本进程内 |
| 验收 | 录音文件 → 正确中文文本；文本 → 可播放音频（附实际时长与采样率）；**双通道对照表**（同一录音下云/本地两条通道的文本、耗时、成功率）；本地服务停止时得到**明确报错**而非空文本；`ASR_FALLBACK_ENABLED=true` 时按可判定失败切到另一条且 `is_fallback=True`；无 JWT / 过期 JWT 访问 voice 接口返回 401；密钥只从环境变量读取，日志无泄漏 |

#### T3 · `AG-PY-CORE` · 意图识别实现

| 项 | 内容 |
|---|---|
| 现状 | `core/intent.py`(94 行) 第 86 行抛 `NotImplementedYetError`，第 75 行已写好实现要点 |
| 动作 | ① 按文件内既有的 `TODO(P1)` 要点，用 LLM 实现意图识别与路由（P1 用 LLM，P4 才换 BERT，ADR §5）；② 非推理类节点**显式关闭思考模式**以控成本与延迟（ADR §2）；③ 轻量节点用 `qwen3.8-flash`，复杂推理才用 `qwen3.8-max`（D10）；④ 输出必须是结构化 JSON（百炼支持 JSON Output），并做解析失败兜底 |
| 禁止 | 不得改 `core/llm.py`（受保护）；不得在意图层做工具执行 |
| 验收 | "帮我看看桌面上有哪些 PDF 文件" → 正确识别为 `file_search` 意图并抽出路径与模式参数；无意图/闲聊 → 走直接问答分支；单测覆盖两类分支与 JSON 解析失败兜底 |

#### T4 · `AG-JAVA` · task + agent 模块与 Redis 直读

| 项 | 内容 |
|---|---|
| 现状 | `task/`、`agent/` 的 Controller 与 Service 均为 20-35 行空壳；`common/`、`auth/` 已完整可复用 |
| 输入 | `contracts/openapi/java-api.yaml`（`/api/v1/tasks*`、`/api/v1/agents*`）、`database/schema.sql`（`tasks`/`task_steps`/`task_snapshots`/`agent_configs`）、`common/config/RedisConfig.java`（已存在） |
| 动作 | ① `agent` 模块：Agent 配置 CRUD、启停、软删除与回收站、**实时状态查询直连 Redis**（D2/R3，键 `agent:status:{user_id}:{agent_id}`，**不要**建 `agent_states` 表——R7 已删除该表）；② `task` 模块：任务 CRUD、`execute`、`confirm`、`stop`、`retry`、`input`，转调 Python `/api/v1/tasks/*`；③ **`agents/{agent_id}/start` 的请求体必须下发解密后的 `api_key`**（N1 裁决，`SecretStr` 承载，日志自动遮蔽；**不新增 `/decrypt` 端点**）；④ Entity + Mapper 用 MyBatis-Plus，字段 camelCase 靠 Jackson 全局映射（1.4 第 2 条）；⑤ 复用 `common/` 现成的 `ApiResponse`/`PageResult`/`ResultCode`/`GlobalExceptionHandler`/`InternalKeyInterceptor`，**不要重复造** |
| 附加（D38） | ⑥ **`auth` 模块补 QQ 邮箱 SMTP 通道**：`auth/` 的验证码全流程安全约束已实现（SHA-256 摘要、5 分钟过期、5 次失败作废、按 scene 各 5 次/天），**只差真实发信通道**。邮箱通道只需授权码、零成本、无需资质审核，故提前到 P1，以支撑注册与邮箱验证码登录。**阿里云短信通道推 P3**（需企业资质与签名审核，周期长）。授权码从环境变量读，**不得入库** |
| 禁止 | 不得改 `common/`；`auth/` 仅新增 SMTP 发信实现，**不得改动已有的验证码安全约束**；不得新增 Java 侧 WebSocket 端点（D3/R5）；不得让 Java 调 Python 取状态（R2 已删除该接口）；**不得实现"回显验证码的调试接口"**（D22 明令禁止，邮箱通道提前不等于放开这条） |
| 验收 | `mvn compile` 通过；Postman 走通"创建 Agent → 建任务 → execute → 查状态"；`GET /api/v1/agents/status` 从 Redis 读到 Python 写入的值；`agents/{id}/start` 请求体含 `api_key` 且日志中被遮蔽；**真实收到一封验证码邮件**且 `verification_codes` 表落库为 SHA-256 摘要（非明文）；无 Token 访问返回 401 |

#### T5 · `AG-INFRA` · 演示数据与 Redis 键落地

| 项 | 内容 |
|---|---|
| 动作 | ① 按纠正项 C2 在 `seed.sql` 增加一个**演示 Agent**，其 `workspace_path` 指向可演示目录（建议 `~/Desktop`），使 P1 的"找桌面 PDF"演示能通过白名单——**不放宽白名单机制本身**；② 按《P1 落地设计》**§4.8 的冻结表**统一 `skills` 为 **8 条**（6 个 P1 可用 + `code_exec`/`shell_exec` 两条 P2 门禁），`phase` 与 `registry.py` 逐项一致，P2 的两条 `is_active` 置 **0**；③ 确认 Redis 四键规范（ADR §6，`session:global` 类型为 **List**）在 `scripts/` 有可读的验证脚本；④ 心跳 TTL **30 秒**；⑤ 在 `.env.example` 补 `JWT_SECRET`、`WEB_SCRAPE_ALLOWED_DOMAINS`、`TOOL_RATE_LIMIT_PER_MIN`、`VOICE_UPLOAD_MAX_MB` 四个占位（**不写真实值**） |
| 验收 | `seed.sql` 可重复执行（幂等）；`SELECT skill_code, phase, is_active FROM skills ORDER BY skill_code` 返回 **8 行**且与 `registry.py` 一致；演示 Agent 的 `workspace_path` 经 `resolve_safe_path()` 校验通过；RedisInsight(8001) 能看到键结构 |

### 3.2 Wave 2（第 2 周）：串起闭环，依赖 Wave 1

#### T6 · `AG-PY-CORE` · LangGraph 单 Agent 编排 + 状态机

| 项 | 内容 |
|---|---|
| 现状 | `orchestrator.py`(124 行) 五个方法全抛 `NotImplementedYetError`；`state.py`(169 行) 第 110 行有 `TODO(P1)`：需与 Java 核对 Redis 值结构 |
| 依赖 | T1（工具可执行）、T2（语音可用）、T3（意图可识别）、T4（Java 侧接口可调）、G0-2（Redis 值类型已定） |
| 动作 | ① 搭 LangGraph 单 Agent 图：意图识别 → 计划 → 工具执行 → 汇总 → 播报；② 短期上下文用 LangGraph checkpointer，`thread_id` 用 **user_id + agent_id 组合**（不是 P3 文档示例里的 `user_001`）；③ `state.py` 把 idle/running/waiting_input/error/done 五态写入 Redis Hash，字段与 `events.md` §5.1 的 `agent_status` 一一对应；④ 工具执行前调 `registry.assert_invokable()` + `resolve_safe_path()`；⑤ 启动时从 Java 拉 Agent 配置与 API Key（契约 5.8 / 12.3） |
| 注意 | `from langgraph.checkpoint.memory import MemorySaver`（**不是** P3 文档写的 `from langgraph.checkpoint import MemorySaver`） |
| 禁止 | 不做多 Agent 并行（P2/W1）；不做 Docker 沙箱（P2）；不做记忆检索（P2-P3） |
| 验收 | 控制台跑通"文本 → 意图 → file_search → 结果"；状态在 Redis 中随执行推进变化；异常时状态转 `error` 且不吞异常 |

#### T7 · `AG-PY-STATE` · 回调落库 + WS 鉴权补全

| 项 | 内容 |
|---|---|
| 现状 | `java_callback.py`(213 行) 主体可用但缺重试与可观测性（第 28 行 TODO）；`ws.py`(428 行) 第 31 行 `TODO(P1)`：**JWT 签名未校验，当前只验三段结构与 exp** |
| 动作 | ① **补 JWT 签名校验**——这是安全缺口，不补则任何人可伪造 token 订阅他人 Agent 状态；与 Java 约定签名算法与共享密钥后在 `config.py` 增 `JWT_SECRET`（需 `AG-ARCH` 批准改受保护文件）；② `java_callback.py` 补失败重试/退避与失败队列持久化（对齐 D21 Redis Stream 的思路，P2 才正式上队列）；③ 六个回调全部打到 `/api/v1/callback/**` 并带 `X-Internal-Key`（R1）；④ 按 G0-3 冻结后的契约把 `callback.py` 第 93 行标注的两个未定义请求体改为强类型模型 |
| 验收 | 伪造/过期/无签名 token 均被拒（401）；回调失败能重试且不丢；`contracts/ws/events.md` 六类事件都能被前端收到 |

#### T8 · `AG-WEB` · 桌面语音助手调试页

| 项 | 内容 |
|---|---|
| 现状 | `frontend/src/views/Voice.vue` 是壳；`ws/client.ts` 已实现退避重连与全量恢复（受保护，可直接用） |
| 依赖 | T2（语音接口可用）、G0-3（契约成文）、H2/H3 决策 |
| 动作 | ① 按键说话（**push-to-talk，P1 不做唤醒词**，ADR §9 语音节奏表）；② 麦克风采集 → 按 H2 决策送 Python；③ 波形可视化、识别文本实时显示；④ 播报开关、音量（对齐 `user_settings`）；⑤ **模式切换开关（电脑监听/机器监听）只做 UI 预留，机器监听标 P5**（ADR §12）；⑥ 复用 `ws/client.ts` 接收 `agent_status`/`task_progress`/`tts_request` |
| 参照 | `prototype/ui-prototype.html` 的语音助手页与 `:root` 设计令牌（与 `src/styles/variables.css` 同口径，可整体搬） |
| 禁止 | 不得改 `ws/client.ts`、`api/request.ts`、`vite.config.ts`；不得把任何密钥写进前端代码 |
| 验收 | 浏览器按住说话 → 页面出识别文本 → Agent 执行 → 页面播报；`npm run build` 与 `vue-tsc` 通过 |

#### T9 · `AG-JAVA` · callback 模块实现

| 项 | 内容 |
|---|---|
| 现状 | `callback/` 的 DTO 已定义（`CallbackConversationRequest` 101 行等），`CallbackServiceImpl` 仅 78 行 |
| 动作 | 实现六个回调入口的落库：任务状态、任务步骤、对话日志、产出文件、通知、全局记忆（R1 路径对照表）；`X-Internal-Key` 由现成的 `InternalKeyInterceptor` 校验（含常量时间比较） |
| 禁止 | 私有记忆（`agent_memories`）Java 侧**只读 + 软删**，写入归 Python（D4/R4），不得实现写接口 |
| 验收 | Python 回调后 MySQL 对应表有数据；错误 Internal-Key 返回 401/403；日志保留 30 天（D23） |

### 3.3 Wave 3（第 3 周）：端到端验收

#### T10 · `AG-QA` · 双重验收标准测试

| 项 | 内容 |
|---|---|
| 动作 | 按 ADR §9 的**双重标准**分别建两套端到端用例：<br>**标准一 语音问答闭环**：按键 → ASR → 单 Agent → TTS 播报<br>**标准二 本地文件读写**：`file_search` 搜到真实文件、`file_read` 读出 PDF/DOCX/XLSX/TXT、`file_write` 写入 `output/` 并经回调登记到 `outputs` 表<br>**安全用例**：访问系统目录被拦、`../` 穿越被拦、Windows 大小写变体被拦、调用 `code_exec`/`shell_exec` 返回"P2 阶段开放"（40301）、伪造 JWT 被拒 |
| 验收 | 两套标准**全部**通过才算 P1 达标；输出可复跑的 `scripts/verify-p1.ps1` |

#### T11 · `AG-WEB`（可选，属 W3 的 P1 段）

`Agents.vue` / `Tasks.vue` / `Dashboard.vue` 接真实数据（依赖 T4）。若 P1 时间紧张可顺延到 P2，
但 ADR §10 已警示"A 的负载是唯一的关键路径"，**建议做掉以给 P3 前端全量减压**。

### 3.4 P1 波次依赖图

```
Gate 0 (G0-1..G0-7 + H1..H5)   ← G0-7 = 本地语音通道（SenseVoice-Small 独立服务，D40）
   │
   ├─ T0 受控扩展 config.py（**串行，必须先合并**）
   │      │
   │      └─ Wave 1（并行，均在 T0 之后）
   │           T1 工具执行层 ──┐
   │           T2 ASR/TTS ─────┤   ← T2 另需 G0-5（云端）+ G0-7（本地）
   │           T3 意图识别 ────┼──→ Wave 2（并行）
   │           T4 Java task/agent ┤    T6 LangGraph 编排（依赖 T1+T2+T3+T4）
   │           T5 演示数据/Redis ─┘    T7 回调+WS鉴权（依赖 T4+G0-3）
   │                                  T8 Voice.vue（依赖 T2+G0-3）
   │                                  T9 callback 模块（依赖 T4）
   │                                       │
   └───────────────────────────────────────┴──→ Wave 3
                                              T10 双重验收（依赖 T6+T7+T8+T9）
                                              T11 三页数据绑定（可选，依赖 T4）
```

**关键路径**：`G0-5 验云端模型 + G0-7 部署本地通道 → T0 扩展配置 → T2 ASR/TTS → T6 编排 → T10 验收`。
G0-5/G0-7 若失败会推翻语音选型，**必须最先做**（`P0待办清单` 第 92 行也是这么提示的）。
**T2 有一个跨卡依赖链**：`G0-7 实测端口 → T0 的 asr_local_base_url → T2 的 httpx 调用`；
T2 若发现 `asr_local_base_url` 为空，应**停止并上报**，不要自己猜端口。

---

## 第四章 P2-P4 展望（P1 验收后再细化）

此处只锁**范围与顺序**，不展开任务卡。P1 收尾时按同一格式细化。

### 4.1 P2 多 Agent（10-27 → 11-23，4 周）

按 **D38** 已把 ChromaDB、Redis Stream、短信通道三项移出，P2 负载回归可行。

| 工作流 | 范围 | 必须纠正的过期设计 |
|---|---|---|
| W1 | LangGraph 多 Agent 编排（supervisor + 并行 worker 子图）；**Docker 沙箱（L2）+ 联网沙箱**放开 `shell_exec`/`code_exec`；**沙箱安全测试**（D34 从 P3 移入）；2 象限记忆（D33）；**流式音频 WS 端点**（D31 从 P1 移入）+ silero-VAD 自动断句 | **不要做 Pyodide / `langchain-sandbox`**（ADR §11.1 已废除，`安全沙箱设计.md` §2.1 有完整理由）。按 D27 另起"联网沙箱"容器跑 Playwright（仅放行 80/443），与 `network_mode: none` 的执行沙箱**物理隔离**，不共享卷、不挂宿主目录。按 D28 预构建固定版本镜像（numpy/pandas/openpyxl/python-docx/requests），单文件上限 100MB、不支持视频。`web_scrape` 的渲染型分支在本阶段接入 Playwright |
| W2 | `output` / `notification` / `search` / `skill` / `conversation` / `memory` 六模块；`callback` 完整落库与失败重试 | 不要建 `agent_states` 表（R7 已删）；`action_logs` 已并入 `system_logs`；**Redis Stream 队列不在本阶段**（D38 推 P3），P2 的回调重试用简单退避即可 |
| W3 | Agents / Tasks / Dashboard 三页真实数据绑定 + 多 Agent 状态可视化 | 端点是 `/ws/agent_status`，事件名是 `agent_status`（不是 `/ws/status`、不是 `agent_status_change`） |

### 4.2 P3 前端全量（11-24 → 12-21，4 周）

| 工作流 | 范围 |
|---|---|
| W1 | **ChromaDB 向量检索**（D38 从 P2 移入）、记忆检索完善、**第 4 象限「全局短期记忆」**（D33，Redis `session:global:{user_id}`，类型 **List**）、openWakeWord 接入（替代已停维护的 Snowboy，R10） |
| W2 | 全局搜索（产出/进行中任务/历史对话/Skill）、**Redis Stream 消息队列**（D38 移入；D21 的"重试 N 次 → 死信流"需自行实现）、**阿里云短信真实通道**（D38 移入；需企业资质与签名审核，**应提前在 P2 期间启动申请**）、统计与审计 |
| W3 | **12 页**全量、产出 / 通知 / 搜索页 |

> **不要照 `P3_记忆系统阶段规划.docx` 写代码**——该文档已降级 L3，其表名（`user_memories`）、
> 向量库引入时机、接口路径、`MemorySaver` 导入路径均已过期，详见第零章 B6。
> 记忆表以 `schema.sql` 的 `global_memories`(9 字段) / `agent_memories`(11 字段) / `memory_vectors` 为准；
> `MemorySaver` 的正确导入路径是 `from langgraph.checkpoint.memory import MemorySaver`。
> **P3 开工前必须先写出 `doc/电子规划/p3/P3落地设计.md`**（D29 约定）。

### 4.3 P4 桌面助手与优化（12-22 → 2027-01-11，3 周）

唤醒词打磨、电脑/机器双模式预留（仅字段与开关，**不实现机器监听音频采集**）、
性能优化、断网演练（本地 Gemma 4 E4B Q4 + **SenseVoice-Small 独立服务**，D40）、答辩材料。

> **`P4_多Agent编排阶段规划.docx` 的 §3（ESP32 固件）与 §5（硬件组装）整章作废**——
> D13 已把硬件推迟到 P5，D7 规定 Mosquitto P0-P3 不启动。
> 该文档也**完全没提唤醒词**，而唤醒词是 ADR §9 给 P4 的第一目标。
> 保留 `hardware-esp32/` 目录与 `contracts/mqtt/topics.md` 作为 P5 占位，答辩时可作
> "架构已预留硬件扩展位"的加分项（ADR §12 明确不删除）。

---

## 第五章 派发模板、验收与回滚

### 5.1 任务派发模板

给智能体派活时，**每个任务卡必须包含以下 7 段**，缺一段就容易被自行假设：

```markdown
【任务编号】T?
【智能体角色】AG-???
【权威依据】doc/架构决策记录.md 的 D?/R? ；contracts/??? 的第 ? 节
              （附《多Agent执行计划》1.1 权威优先级与 1.4 通用交付规范原文）
【可写路径】仅以下路径，越界即停：???
【禁止改动】受保护文件清单（1.3）+ 本任务特有的禁止项
【已知陷阱】该任务涉及的过期文档表述（第零章 B? 条），明确"不要照抄"
【动作】① ② ③（可执行、可验证的步骤，不写"完善""优化"这类模糊词）
【验收】可执行的验证命令 + 期望输出（不接受"应该可以了"）
【上报条件】遇到下列情况立即停止并上报，不得自行决定：
            - 契约与代码冲突 / 契约缺字段
            - 需要改受保护文件
            - 需要放宽任何安全校验
            - 文档之间出现本文第零章未列出的新矛盾
```

### 5.2 并行冲突防护

1. **一路径一主人**：同一波次内每个文件路径只属于一个智能体（1.2 矩阵）。
2. **分支隔离**：沿用 `P0待办清单` T23 的四路分支策略（`feat/ai-*` 等），
   一个任务卡一个分支，由 `AG-ARCH` 串行合并。
3. **合并前必跑**：`pytest`（Python）、`mvn compile`（Java）、`vue-tsc && npm run build`（前端）。
   任一失败即打回，不进主干。
4. **契约变更单点**：只有 `AG-ARCH` 能改 `contracts/**`。其他智能体需要改契约时上报，
   不得在自己分支里私改（否则会出现"前端按 A 版契约、后端按 B 版契约"）。

### 5.3 验收门禁

| 门禁 | 位置 | 通过条件 |
|---|---|---|
| G0 出口 | 第二章 2.3 | 7 项全绿 |
| Wave 1 出口 | 第 1 周末 | **T0 已合并**；T1-T5 各自验收通过（含 **T2 的双通道对照表**）；三工程编译/构建全绿；39 个原有用例不回归。**逐条核对 `doc/电子规划/p1/P1-Wave1任务提示词.md` 附录 A 的 26 项** |
| Wave 2 出口 | 第 2 周末 | T6-T9 验收通过；控制台能跑通完整单 Agent 链路 |
| **P1 出口** | 第 3 周末 | **ADR §9 双重标准全部通过**（语音问答闭环 + 本地文件读写）；安全用例全绿；`scripts/verify-p1.ps1` 可复跑 |

P1 出口不达标**不得进入 P2**（`分工文档` §2"阶段验收：不达标不进入下一阶段"）。

### 5.4 回滚策略

- 每个任务卡一个分支、一次合并，`git revert` 单点回滚即可，不做多任务混合提交。
- 数据库变更**只允许加列/加表，不允许在 P1 内删列改类型**；确需破坏性变更时，
  由 `AG-INFRA` 出迁移脚本并同步 `数据库设计.html` + `schema.sql` + `java-api.yaml`
  **三处**（handover §6 的三处同改规则），缺一不算完成。
- `schema.sql` 改动后必须 `docker compose down -v` 重建卷才生效（初始化脚本只跑一次）。
- 密钥一旦疑似入库，立即轮换 `DASHSCOPE_API_KEY` 并清 git 历史，不要只删文件。

### 5.5 仍需人持续关注的四件事

1. **G0-5 的模型验证结果是全项目最大的单点风险**。若百炼模型名或音色已变，D10/D18/D19 需回填，
   连带影响 T2/T3/T6 的全部实现细节。**特别是 `enable_search` 是否可用**——D37 的 `web_search`
   完全依赖它，若不可用则 D36"P1 做 6 个工具"需重新裁决（改走第三方搜索 API 会引入新密钥、
   新计费账号与新选型争议）。这一项**必须在 P1 编码开始前验证**。
2. **A 驱动 5 个智能体，是并发瓶颈也是审查瓶颈**（ADR §10 / D35）。风险形态已从"A 写不完"
   变成"A 审不完"。P3 中期必须强制把前端页面移交 D，否则 P4 会被吃掉。
   **11 月中旬做一次砍范围检查**，这是 ADR §10 自己定的检查点。
   建议 A 的 5 个 `AG-PY-*` 智能体不要同时开，按 §3 的波次串行推进。
3. **短信通道的资质审核要提前启动**（D38）。阿里云短信需企业资质与签名审核，周期不可控。
   虽然真实通道排在 P3，但**申请应在 P2 期间就提交**，否则 P3 会卡在审核上。
   P1-P2 期间靠 QQ 邮箱 SMTP 通道支撑注册与登录。
4. **给能力受限成员/智能体的派活规则**（ADR §10，按 D35 调整）：必须同时满足"接口已冻结 +
   有现成模板可照抄 + 可独立验收"。**D 只驱动模板化 CRUD 类智能体**，不要派 Redis、
   LangGraph 编排、Docker 沙箱、SSRF 防护、跨模块架构决策，以及 agents/tasks/messages
   三个核心前端页。这条规则同样适用于派发给能力较弱的智能体。

---

## 附录 A：问题 → 裁决 → 闭合任务对照（v2.0 全量更新）

| 问题 | 级别 | 裁决 | 闭合于 | 状态 |
|---|---|---|---|---|
| A1 阶段划分两套互斥体系 | A | **D30** | ADR §9.3 三工作流 + 本文 1.5 | ✅ 已裁决 |
| A2 P0 按自身 DoD 未关闭 | A | — | G0-1 / G0-2 / G0-3 / G0-5 / G0-6 + ADR §9.2 备案 | ⬜ Gate 0 执行 |
| A3 `scaffold_spec.md` 不存在 | A | **D29** | G0-4 ①（对照表见《文档索引与效力等级》§七） | ⬜ Gate 0 执行 |
| A4 语音接口无契约 + 鉴权通道错 | A | **D31** + 纠正项 **C1** | G0-3 ①（新建 `python-voice.yaml`）+ T2 ③ | ⬜ Gate 0 执行 |
| A5 白名单拦死 P1 演示 + L1 只实现 1/6 + 缺临时目录根 | A | **D32** + 纠正项 **C2** | T1 动作 ④⑤ + T5 ①（演示 Agent 的 `workspace_path`） | ⬜ P1 Wave 1 |
| B1 `code_exec` 阶段三处互斥 | B | **D36** + 纠正项 **C3** | G0-2 ④⑤ + T5 ②（冻结为 8 条，见《P1 落地设计》§4.8） | ⬜ Gate 0 执行 |
| B2 `pom.xml` 版本号（MyBatis-Plus 3.5.9 错） | B | — | G0-1（改 3.5.17） | ⬜ Gate 0 执行 |
| B3 ADR 自身 Redis 键类型矛盾 | B | 定为 **List** | ✅ ADR v1.6 §6 已回填 | ✅ **已完成** |
| B4 `java-api.yaml` 8 处 kebab-case | B | **D39**（承认为例外，不改） | ADR §7 已补说明；G0-3 ⑤ 只统一裸 `{id}` 参数 | ✅ 已裁决 |
| B5 需求文档矛盾 + P0/P1/P2 一词两义 | B | **D33** | G0-4 ②（优先级改名 M0/M1/M2） | ⬜ Gate 0 执行 |
| B6 P3 规划停留在旧数据模型 | B | **D29**（降级 L3） | 已落盘归档副本 + 水印；本文 4.2 提示 | ✅ **已完成** |
| B7 P2/P4 大面积引用已废弃设计 | B | **D29**（降级 L3） | 已落盘归档副本 + 水印；本文 4.1/4.3 提示 | ✅ **已完成** |
| B7+ 《安全沙箱架构设计.docx》§1.2 仍把 Pyodide 列为正式 L2 | B | **D29** | ✅ 新建 `doc/安全沙箱设计.md` v2.0 替代，彻底移除 Pyodide；原 docx 降级 L3 | ✅ **已完成** |
| N1 API Key 传递契约未定义（三份材料三种说法） | **A** | 随 `agents/{id}/start` 请求体下发 `api_key`（SecretStr），**不新增 decrypt 端点** | G0-3 ② + T4 ③ + 《P1 落地设计》§7.2 | ⬜ Gate 0 执行 |
| N2 `web_search`/`web_scrape` 从未选型 | **A** | **D37**（百炼 `enable_search` + `httpx` 直抓） | G0-5 ③（验证 `enable_search`）+ T1 动作 ⑥⑦⑧ | ⬜ Gate 0 执行 |
| C 级：`environment.yml` 无版本锁定 + 残留废弃依赖 | C | **D37** | G0-6 | ⬜ Gate 0 执行 |
| C 级：`P0待办清单.html` 自身陈旧（v1.0 / JDK 17 / 5 Skill / 16 表） | C | **D29**（降级 L3） | G0-4 ④ | ⬜ Gate 0 执行 |
| C 级：`docker-compose.yml` 未说明初始化脚本只跑一次 | C | — | G0-2「注意」栏已记录；建议补 compose 注释 | ⬜ Gate 0 执行 |
| C 级：`ai-python/data/`（ChromaDB 目录）不存在 | C | **D38**（ChromaDB 推 P3） | P3 首次运行时创建即可，已在 `.gitignore` | ✅ 无需处理 |
| C 级：handover 称 49 处 TODO，实测 48 处 | C | — | ADR §15 第 5 条已更正为 40 + 8 | ✅ **已完成** |

**统计**：20 项中 **7 项已闭合**（含 3 项本次文档变更直接完成）、**13 项待 Gate 0 或 P1 Wave 1 执行**。

## 附录 B：本次审查覆盖范围与深度

| 类别 | 文件 | 审查深度 |
|---|---|---|
| 决策真源 | `架构决策记录.md`（v1.5，D1-D28 / R1-R15） | 全文逐条 |
| 阶段规划 docx（5） | `P0_产品设计`、`P1_AI原型`、`P2_平台层`、`P3_记忆系统`、`P4_多Agent编排` | 全文逐条 |
| 其他 docx（2） | `分工文档`、`项目先导文档` | `分工文档` 全文；`项目先导文档` 结构与表名核对 |
| P0 设计 docx（7） | `需求文档`、`API接口文档`、`系统架构设计`、`通信协议设计`、`安全沙箱架构设计`、`技术选型表`、`agent配置数据模型` | `需求文档` 优先级/范围/记忆章节；`安全沙箱架构设计` §1.1-§1.2 白名单与三层防护；`系统架构设计` 职责边界与四象限；其余三份按 ADR 修订项交叉核对 |
| 规划 HTML（4） | `P0待办清单.html`、`p0-handover.html`、`数据库设计.html`、`系统架构三图.html` | 前两份全文提取；后两份按 17 表口径与百炼口径核对 |
| 契约（5） | `ws/events.md`、`openapi/java-api.yaml`、`openapi/python-internal.yaml`、`mqtt/topics.md`、`ui-prototype.html` | `events.md` 全文；两份 yaml 的路径清单与 TODO 分布（40 + 8 处）；`topics.md` 按 D25/D26 核对 |
| 数据与脚本（4） | `schema.sql`、`seed.sql`、`docker-compose.yml`、`dev.ps1` | `seed.sql`/`docker-compose.yml`/`dev.ps1` 全文；`schema.sql` 表清单与命名规范核对 |
| 配置 | `.gitignore`、`backend-java/pom.xml`、`ai-python/environment.yml` | 全文 |
| 代码（三工程） | `ai-python` 30 个 .py、`backend-java` 63 个 .java、`frontend` 17 .vue + 15 .ts | Python：全量 TODO/占位扫描 + `sandbox_guard.py`/`registry.py`/`voice.py` 全文逐行；Java：全量文件规模盘点 + `pom.xml`；Vue：文件清单与 `ws/client.ts`、`api/request.ts` 能力核对（依 handover §4） |

> **未覆盖**：`doc/手写规划/` 下 4 张手写照片（图像未解析，若其中有未电子化的决策需人工补充）；
> `doc/电子规划/p1/`、`p2/`、`p3/`、`p4/` **四个子目录全为空**（仅 `.gitkeep`）。
>
> 后者本身就是一个发现：**P1 之后没有任何细化设计文档**。这正是 A1 的阶段体系冲突
> 长期没被暴露的直接原因——没人写过 P1+ 的落地设计，只有 5 份停在旧口径的阶段规划，
> 以及一份把它们全部推翻却没重排任务清单的 ADR §9。建议在 P1 收尾时把 `p1/` 目录填上，
> 形成"每阶段一份落地设计"的惯例。

---

*Verbot 项目组 · 2026-10-01 · 本计划以《架构决策记录》v1.5 为基准，若 ADR 升级需同步复核本文*
