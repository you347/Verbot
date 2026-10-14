# 多 Agent 工作区系统 · 架构对比与实施规划

> 输入：用户《架构改进与开发执行任务书》（工作区级多 Agent 协作系统）
> 方法：按要求「**先分析现有项目 → 对比 → 出方案与分阶段计划 → 再动代码**」
> 依据效力：`doc/架构决策记录.md`（L1，唯一裁决）> `doc/多Agent执行计划.md §2.1` > `doc/电子规划/p2/P2落地设计.md`（L2）。**本文件为规划产物，不具裁决效力；落地前须回填 ADR。**
> 调研方式：三路只读源码/文档核查，结论均有 `文件:行` 证据；未修改任何代码。

---

## 一、现有架构分析（P1 已交付的真实底座）

### 1.1 Python AI 运行时（`ai-python`）

| 领域 | 状态 | 关键证据 |
|---|---|---|
| Agent 运行与任务编排 | **已实现（单 Agent）** | `app/core/orchestrator.py`：LangGraph 图 `fetch_agent_config → classify_intent → (plan\|execute) → persist → notify`；进程内 `_running_tasks`；含 **5 处 TODO(P2)** |
| 运行时状态 | 已实现 | `app/core/state.py`：Redis Hash `agent:status:{user_id}:{agent_id}`（无 TTL，强制 RESP2） |
| 内部 API | 已实现 | `app/routers/internal.py`：execute / stop / agent start·stop / input，`X-Internal-Key`（常量时间比较） |
| 角色/任务提示词 | **仅意图提示词** | `app/core/prompts/intent.py` 是唯一提示词文件；**无**角色/任务提示词的集中管理、版本化、分离 |
| 记忆系统 | **空壳** | `app/core/memory.py` 全部 `NotImplementedYetError`（标注 TODO(P3)，与 D33 冲突）；`services/vector_store.py` 部分实现（Chroma 读写有、嵌入 TODO） |
| Agent 间通信 | **未实现** | 全仓无实现，仅 `TODO(P4)`；`contracts/mqtt/topics.md` 只是契约 |
| 事件驱动 | 已实现 | `app/schemas/ws_events.py`（6 类事件，**字段已冻结**）、`app/routers/ws.py`（单端点 + JWT + Origin + 心跳） |
| LLM 调用 | 已实现 | `app/core/llm.py`（模型工厂，角色 chat/reasoning/vision）；ReAct 工具回路在 `orchestrator._call_llm_for_reply` |
| **Token 统计** | **未实现** | 仅 `schemas/callback.py` 有 `token_count` 占位字段；无 usage 采集/累计/上报 |
| 工具与安全 | 已实现（L1） | `tools/registry.py`（6 个 P1 工具 + `assert_invokable`）、`safety/{sandbox_guard,net_guard,rate_limit}.py` |

### 1.2 Java 平台层（`backend-java`）

- **13 个业务模块 + common 全部「已实现」**（controller/service/entity/mapper/dto/config 齐全，含真实读写与鉴权）。**不再有"空骨架 Controller"**（P1 收口已补齐 output/notification/search/skill/conversation/memory 共 22 端点）。
- ⚠️ **文档过时**：`backend-java/README.md`、`AuthService.java` javadoc 仍写"骨架/TODO(P1)"，与源码不符 → 应更正（写操作，需授权）。
- **Java 侧无 WebSocket**：唯一 WS 入口在 Python `:8000`（`application.yml` 注释明示）。
- 回调通道：`POST /api/v1/callback/**` + `X-Internal-Key`，6 端点落 6 表（`CallbackServiceImpl` 已实现）。
- 反向通道：`PythonInternalClient`（RestClient，5 方法）。

### 1.3 数据库（`database/schema.sql`，17 张表）

- 与多 Agent 相关的既有表：`agent_configs`、`agent_skills`、`skills`、`tasks`（**已有 `parent_task_id`**）、`task_steps`、`conversation_logs`（**已有 `token_count` 字段，未使用**）、`outputs`、`notifications`、`global_memories`、`agent_memories`、`memory_vectors`。
- 数据边界铁律（ADR §5）：Java 直连**除 `agent_memories`/`memory_vectors` 外**的全部表；后两者为 **Python 专属**；`global_memories` 只能由 Java 写（Python 经回调）。
- Redis 键（Python 写 / Java 读）：`agent:status:*`、`task:progress:*`、`session:global:*`、`agent:heartbeat:*`。

### 1.4 阶段与规划边界（任务书 vs 现有路线图）

- **P1 已完成**：单 Agent + 6 工具 + 记忆占位 + 事件驱动 + 六回调 + L1 安全。
- **P2 已规划（`P2落地设计.md`，T20–T26）**：T20 Docker 沙箱(L2)、**T21 LangGraph 多 Agent 编排（supervisor + ≤4 worker，参数化复用现有单 Agent 图，子任务用 `parent_task_id`，不建新表）**、T22 回调幂等、T23 流式语音、**T24 2 象限记忆**、T25 L1 收口、T26 沙箱安全测试。
- 权属/阶段铁律：D33（P1–P2 只做 2 象限）、D38（Chroma/Redis Stream 推 P3）、D42（WS 单服务多端点）、D44（沙箱门禁与容器**同一次交付**）、D15/D27/D28/D32/D34（沙箱分层）。

---

## 二、任务书 ↔ 现状 逐条对比

> 图例：✅ 已有可复用 ｜ 🟡 部分/需增强 ｜ ❌ 缺失（新增）

| # | 任务书改进项 | 现状 | 结论 | 是否需改契约/DB |
|---|---|---|---|---|
| **改进一** | Agent 角色定义：自然语言创建、手动编辑、**角色/任务提示词分离**、**程序化权限** | `agent_configs` 有 `role_description/system_prompt`；`createAgent` 为手动全量入参；权限已由 `registry.assert_invokable` + `sandbox_guard` **程序化**执行 | 🟡 前端/后端均需加"NL→结构化定义"；提示词需分离 | **是**（能力契约为新字段） |
| **改进二** | 记忆：4 象限、私有隔离、**共享记忆**、管理者记忆、**元数据**、**并发控制**、检索策略 | 仅结构定义；`memory.py` 空壳；`global_memories` 仅 Java 写；无元数据/版本/ACL；四象限 P1–P2 只做 2（D33） | ❌ 需落地（对齐 T24 + 扩展） | **是**（版本/可信度/有效期/ACL） |
| **改进三** | **Agent 注册表**：能力标签、可提供信息类型、**输入输出能力契约(JSON Schema)**、工具、记忆/通信权限、运行状态 | `agent_configs`（名称/角色/模型/技能）已有；**无能力契约/信息类型/通信权限** | 🟡 扩展现有表即可，**不新建注册表服务** | **是**（新增列/JSON） |
| **改进四** | **通信中心 + 快速放行规则引擎**：统一消息模型、8 步流程、管理者审批（语义）、规则直接放行 | **完全没有**（Python 无跨 Agent 通信） | ❌ 全新模块 | **是**（消息模型/落库表或 Redis 键） |
| **改进五** | **通信守卫**：去重、预算、分层循环检测、终止条件 | 无（`rate_limit.py` 可借鉴） | ❌ 全新 | 否（可用 Redis） |
| **改进六** | **事件驱动完善**：规则/语义事件分类、订阅路由、预算绑定、去重抑制 | 已有 6 类 WS 事件（**字段冻结**）+ Redis 键；无"内部事件总线/订阅/预算" | 🟡 在现有事件之上加"内部分发层" | 否（复用 events.md，**不得改字段**） |
| **改进七** | **统一工作报告 + 管理者汇总** | 已有 `report_task_status/task_step` 回调；无结构化报告与汇总 | 🟡 扩展回调 + 新增报告结构 | **是**（报告结构/表） |
| **改进八** | **Token 成本统计 + 对照实验(A/B)** | `conversation_logs.token_count` 字段**已存在但未使用**；无统计/实验 | ❌ 需落地 | 否（可用现有字段 + 聚合） |

### 2.1 可直接复用的强项（**禁止重写**）

1. **单 Agent LangGraph 图** → 作为 worker **参数化实例**（T21 已明确）；
2. `tasks.parent_task_id` → 子任务落库，**无需新表**；
3. 六回调 + `X-Internal-Key` + `java_callback.report_*` → 通信/报告的落库通道；
4. Redis 实时键规范 + `state.py`（含 RESP2 修复）→ 新增键沿用；
5. `registry.assert_invokable` + `sandbox_guard` → **任务书要求的"程序化权限"已具雏形**，扩展即可；
6. `llm.py` 模型工厂 → 管理者/注册表/NL 创建共用；
7. 已冻结的 `events.md` 6 类事件 → 事件驱动**扩展而非重写**。

---

## 三、关键冲突与需你拍板的决策

| # | 议题 | 说明 | 建议 |
|---|---|---|---|
| **Q1（最重要）** | **范围扩容 or 分期** | 任务书远大于现有 P2（T20–T26）。T21 只做 supervisor+worker；任务书还要 Hub/Guard/注册表/ACL/报告/成本统计 | **不另起架构**：把任务书作为 **P2 的"加厚" + P3 的延伸**，先做**最小闭环**（见 §五），其余分批 |
| **Q2** | **契约 / DB 先行** | 注册表能力契约、消息模型、记忆元数据/ACL、报告结构都**要改 `contracts/**` 与 `schema.sql`**；本项目铁律是"契约唯一真源、先改契约再改实现"，且 `database/**` 在 P2 卡里是**禁止改动区** | 需**你授权**开"契约 + DB 增量"闸门（向后兼容、只增列/新表），并回填 ADR |
| **Q3** | **Agent 消息的传输载体** | 任务书要"统一通信中心"；D38 把 Redis Stream 推 P3 | 建议：**Redis（在途/去重/超时） + Java 落库 `agent_messages`（审计，走回调）**；Stream 仍留 P3 |
| **Q4** | **管理者与调度器的拆分** | 任务书要求"管理者只做语义审批；调度独立"；现有 T21 的 supervisor 是"规划节点" | **细化 T21**：supervisor 拆成「管理者(语义审批/冲突/汇总)」+「轻量调度器(规则：状态/依赖/排队/超时)」 |
| **Q5** | **ADR 缺载 D21–D40** | 正文未回填（已知缺口） | 本方案落地前**先回填/补录 D45+**，否则"无据可依" |
| **Q6** | **文档过时** | `backend-java/README.md` 谎称"骨架" | 建议一并更正（避免后续再接错） |

---

## 四、分阶段实施规划（含涉及模块 / 门禁）

> 原则：**契约先行 → 后端 → Python → 前端**；每阶段"可运行、可测试、可回退"；**不得**一次性重构。

### 阶段 0 · 治理先决（不做则后续无据）
- 回填 ADR（D21–D40）+ 补录本方案决策（D45+：通信中心/注册表/ACL/预算/报告/成本统计）；
- 契约增量：`contracts/openapi/java-api.yaml` 新增 Agent 注册/能力契约/消息/报告/记忆元数据；`contracts/ws/events.md` **只增不改**已有 6 类；
- `database/schema.sql` 增量（**只增列/新表**，向后兼容）；
- 更正过时 README/javadoc。
- **门禁**：契约评审通过 + 向后兼容自测（P1 用例全绿）。

### 阶段 1 · 注册表 + 能力契约 + NL 创建（改进一/三）
- **涉及**：`agent_configs`（+ `capability_contract` JSON、`capability_tags`、`info_types`、`comm_permissions`）、`AgentConfigAssembler`、新增 `/agents/draft`（NL→结构化，预览/编辑/保存）、`app/core/prompts/agent_define.py`（新）、前端"新建 Agent"改为**预览确认**流程。
- **复用**：`createAgent/updateAgent`、`llm.py`、`AgentCard`。
- **门禁（对应测试 1）**：NL 输入 → 生成含输入输出 Schema 的结构化定义 → 用户可改 → 创建成功。

### 阶段 2 · 记忆落地 + 元数据 + ACL + 并发（改进二 + T24）
- **涉及**：`app/core/memory.py`（私有长期写/读/软删 + Redis 私有短期）、`global_memories`/`agent_memories` **增量列**（`version`/`confidence`/`valid_until`/`verified`）、`memory_permissions`（新表或 JSON 策略）、乐观并发 CAS。
- **复用**：回调 `report_memory`、`memory_vectors`（Chroma 仍按 D38 留 P3）。
- **门禁（测试 2、3、9）**：私有隔离、字段级可见、有效信息复用、并发无静默覆盖。

### 阶段 3 · 通信中心 + 快速放行规则引擎（改进四）—— **最小闭环核心**
- **涉及**：`ai-python/app/core/comm/{hub.py, rule_engine.py, message.py, router.py}`（新）、Redis 键（`comm:req:*` 去重/在途/TTL）、Java `agent_messages` 表 + `callback` 新增落库、`ws/events.md` **新增**消息事件（保留原 6 类）。
- **流程**：权限 → 共享记忆命中 → 去重/复用 → **规则放行｜管理者语义审批** → 转发 → Schema 校验 → 通信日志 → 按需回写共享记忆。
- **复用**：`assert_invokable`（权限）、`llm.py`（审批）、六回调（落库）。
- **门禁（测试 4、5）**：规则请求**不调 LLM** 直放；模糊请求经审批且响应符合 Schema；无目的/重复/越权/超预算被拦截。

### 阶段 4 · 管理者 + 独立调度器（改进四/五 的编排层，细化 T21）
- **涉及**：`orchestrator.py`（参数化现有图做 worker）、supervisor 拆为**管理者**（语义审批/冲突/汇总）+**调度器**（规则：状态/依赖/排队/超时/预算）、`_running_tasks` 迁 Redis、`interrupt` 暂停恢复、`cancel` 停止。
- **复用**：`parent_task_id`（子任务）、现有 5 处 TODO(P2)。
- **门禁（测试 7 部分 + P2-A8）**：一任务拆 ≥2 子任务并行、WS 可见多 Agent 状态。

### 阶段 5 · 通信守卫（改进五）
- **涉及**：去重键（`workspace_id+task_id+requester+recipient+type+参数摘要`）、预算（次数/深度/超时/响应 token/LLM 预算）、**分层循环检测**（预算硬兜底 + 调用链图）、终止条件。
- **复用**：`rate_limit.py` 模式 + Redis。
- **门禁（测试 5、6）**：预算/深度先兜底；直接与间接循环均在预算耗尽前停止。

### 阶段 6 · 事件驱动完善（改进六）
- **涉及**：规则事件 vs 语义事件分类、订阅关系、事件去重/合并/抑制/延迟、**预算绑定**；复用现有 Redis 键与 events.md（**不改既有字段**）。
- **门禁（测试 7）**：规则事件不盲调 LLM、不无限派生子任务；语义事件才转管理者。

### 阶段 7 · 报告汇总 + 成本统计 + 对照实验（改进七/八）
- **涉及**：结构化报告（扩展 `report_*`）+ 管理者汇总（保留来源）；启用 `conversation_logs.token_count`（LangChain `usage_metadata` 采集）+ 统计聚合（可复用 `system_logs` 或新轻量表）；A/B（模式 A 全上下文 vs 模式 B 共享记忆+按需通信）。
- **门禁（测试 8、10）**：汇总保留来源、可出统计、可跑对照实验。**成本结论必须实测**。

---

## 五、最小闭环（**优先交付**，任务书第十三节）

```
创建 Agent → 分配任务 → 请求信息
   → 【规则放行 | 管理者审批】 → 通信中心转发
   → 返回结构化结果 → 更新共享记忆 → 管理者汇总报告
```

- 它是**阶段 1(min) + 2(min) + 3 + 4(min) + 7(min) 的细纵切片**，覆盖任务书核心价值；
- 打通后再依次加厚：事件驱动 → 通信预算 → 复杂协调 → 性能优化。

**建议的首个可运行里程碑（M1）**：单工作区、2 个业务 Agent + 1 管理者，跑通上述八步，且**规则请求零 LLM 调用**（可用日志证明）。

---

## 六、风险与"不要做"清单

**风险**
1. **范围失控**：任务书 > 现有 P2，若一次性铺开必破坏现有功能（任务书自身也警告）；
2. **契约/DB 改动**是本项目最敏感的闸门，须先评审 + 回填 ADR，否则违反 L1；
3. **管理者成为瓶颈**：若不坚持"规则优先放行、管理者只管语义"，每次通信都调 LLM → 成本反升（任务书第十节已预警）；
4. **共享记忆写入爆炸**：若自动写全部对话 → 存储/隐私/噪声失控；
5. **"省 Token"结论**：不实测不得宣称（任务书明确）。

**不要做**
- ❌ 不推翻重写 `orchestrator.py`（1235 行单 Agent 图）；
- ❌ 不引入 Redis Stream / ChromaDB / `faster-whisper`（D38/D40 已定阶段）；
- ❌ 不新增 `agent_states` 表；子任务一律用 `parent_task_id`；
- ❌ 不改 `ws/events.md` 既有 6 类事件字段；
- ❌ 不让 Python 直连业务表（除 `agent_memories`/`memory_vectors`）；
- ❌ 不把"提示词"当唯一权限手段（任务书 §3.4）——沿用 `assert_invokable` 程序化校验。

---

## 七、结论与下一步

1. **现有系统比任务书假设的更完整**：Java 13 模块全实现、事件驱动/回调/安全已就绪；缺的是**多 Agent 协作、记忆读写、通信中心、成本统计**；
2. **正确做法是"增量加厚"，不是"另起架构"**：任务书 8 项改进可**映射到现有 T20–T26 之上**，复用面很大；
3. **前置于一切的三件事**：① 回填 ADR + 补录新决策；② 契约/DB 增量闸门授权；③ 最小闭环里程碑 M1；
4. **需你拍板**：§三 的 Q1–Q6（尤其 Q1 范围、Q2 契约/DB 授权）。