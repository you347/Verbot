# 06 — 学习与适应升级设计（Learning & Adaptation）

> 版本 `v1.1`（设计草案 + 实现交接手册）· 2026-12-20
> 适用范围：Verbot Agent Harness（`ai-python` 执行面 + `backend-java` 控制面 + `frontend` 控制台 + `database`）
> 上游约束：[架构决策记录](../doc/架构决策记录.md)（最高效力）、[能力开关状态表](./capability-status.md)、[01 Harness 架构蓝图](./01-agent-harness-architecture.md)、[autoagent 总体报告](../doc/autoagent.md)
> 关联既有卡：AA-13（分层记忆）、AA-14（Observe/Evaluate/Plan/Act/Verify/Reflect 循环）

---

## 0. 一句话

把 Verbot 从「**存了记忆**」升级为「**越用越准、可审计、可回滚的受控适应系统**」——
只做**外部化学习**（记忆校准、检索排序、程序性经验/技能草案、评测闭环），**不做 RL、不做模型微调**。

## 1. 范围

### 1.1 做

| 层 | 能力 | 本质 |
|---|---|---|
| L1 记忆适应 | 任务终态信号回写记忆效用/验证状态，冲突降权 | 外部记忆的置信度校准 |
| L2 检索适应 | 效用重排 + FTS/向量混合检索（RRF）+ 影子对比 | 检索策略的参数化调整 |
| L3 程序性适应 | 终态 Reflect 产出经验与技能草案，人工审核后生效 | 从成功轨迹归纳可复用流程 |
| L4 评测闭环 | 产品指标采集、回归门禁、越界自动降级 | 让"是否变准了"可量化 |

### 1.2 明确不做

- 强化学习（无 reward model、无策略梯度、无偏好优化）
- 模型微调 / 训练（模型权重归云端 Qwen API，本地 llama.cpp 仅兜底）
- 独立知识图谱/图数据库（不引入 Neo4j 等；图谱关系仅作记忆表的轻量扩展，见 §6.4）
- 自动修改系统提示词、工具权限、安全策略、审批阈值（**学习结果永远不能改写安全面**）
- 技能无审核自动生效、跨用户效用聚合（隐私）
- 引入新框架/新中间件（Temporal、Kafka、K8s 等）

## 2. 现状基线（已落地资产与缺口）

| 已有资产 | 位置 | 升级中的角色 |
|---|---|---|
| 四象限记忆表 + 增量列（`version/confidence/verified/valid_until/acl`） | `database/schema.sql`、`migrations/2026-10-14_m1_increment.sql` | 效用列与验证回写的落点 |
| 抽取（任务尾 LLM）→ 私有直写 / 共享回调；共享 `pending` 审核 | `ai-python/app/core/memory.py`、`global_memories.review_status` | 复用抽取管线与审核流 |
| 召回注入 + `memory_recalled` 事件（只有计数/耗时/来源） | `core/orch_nodes.py::_recall_memories_for_task`、`contracts/events/canonical-events.yaml` | 排序接入点与影子事件 |
| 向量索引 + 同步箱（`memory_vectors` / `memory_vector_sync`） | `services/vector_store.py`、Java `MemoryVectorSync*` | 混合检索第 2 路 |
| 语义事件白名单 | `app/services/semantic_events.py::PYTHON_EVENT_SPECS` | 新事件登记处 |
| 产品评测纯函数 | `core/product_eval.py`（**当前无调用方**）、`core/eval_cases.py` | 评测闭环核心，直接接线 |
| 用量账本、任务/运行/事件表、`task_runs.ended_reason` | `llm_usage`、`tasks`、`task_runs`、`task_events` | 隐式反馈来源 |
| 技能表（手工定义） | `skills`、`agent_skills`、Java `skill` 包 | 技能草案的采纳目标 |
| 主动服务 / Autonomy Kernel | `services/proactive.py`、Java `autonomy.*`、`agent_goals/policies/inbox/outbox` | 后续衔接目标（默认关闭） |
| 外部 Kwey 混合检索（FTS+向量+链接图 RRF） | `app/tools/kwey_tools.py` | 仅作方法参考；**不是** Verbot 记忆层能力 |

**缺口（按痛点排序）**

1. 记忆写出后没有任何成败/纠正信号回写：`verified` 无自动写入，`confidence` 抽一次即定，`utility` 不存在。
2. 召回只按向量距离取 top-k，不与历史效用/新鲜度融合；无词面检索（专有名词、路径、编码命中差）。
3. 任务终态无 Reflect：经验只以 LLM 抽取的一句 `experience` 进入私有记忆，不产出可复用流程。
4. `product_eval.py` 是孤岛：没有采集器、没有门禁、没有看板。
5. 所有"学习"结果缺影子对比与自动降级机制。

## 3. 设计原则与关键决策

| 编号 | 决策 | 理由 | 撤销条件 |
|---|---|---|---|
| D-LA-01 | 只做外部化学习：更新记忆/metadata/索引/技能草案，不动模型权重 | 模型为云端共享权重的 API；可控性与可回滚性优先 | 模型可本地替换且积累足够偏好数据 |
| D-LA-02 | **确定性规则**负责效用更新（带权加减 + 衰减 + 夹紧），LLM 只做抽取/反思内容 | 清晰可测、可解释、可回放；也规避 RL 复杂度 | 规则在大量真实数据上被证明严重欠拟合 |
| D-LA-03 | 混合检索用 **MySQL 8 FULLTEXT（ngram）**，不新建 SQLite 侧索引 | 索引随业务行天然同步，零同步箱、零漂移；Python 可直查 `agent_memories`，共享侧由 Java 内部接口检索 | ngram 召回质量不达标且数据量压垮查询 |
| D-LA-04 | 反馈信号由 **Python 统一计算** delta，Java 只做校验、幂等审计与共享记忆落地 | 公式单一实现来源、跨语言不双写；符合 Java 写业务表、Python 只直写 `agent_memories`/`memory_vectors` 的边界 | 出现 Java 独有信号源且延迟不可接受 |
| D-LA-05 | 一切新能力 **shadow 先行**：先记录与对比，再切 enforce | 不能靠"感觉更准"上线；影子期提供基线 | 影子期指标证明零偏差且稳定 |
| D-LA-06 | 学习结果一律视为**不可信数据**，不能成为指令或策略；安全面（审批/权限/预算/沙箱）只读不写 | 记忆投毒/提示注入会把"学习"变成攻击面 | 不撤销 |
| D-LA-07 | 程序性经验（skill）必须**人工审核**才可生效，且版本化可回滚 | 自动生效的流程会放大单次错误 | 长期（≥30 天）零误采纳且用户显式授权 |
| D-LA-08 | 默认全部关闭或 shadow；演示基线只扩已证能力 | 与 `capability-status.md` 约定一致 | 随阶段门禁通过逐项调整 |

## 4. 目标架构

```
                      ┌──────────────────── 信号层（只读感知）────────────────────┐
 任务终态/重试/停止/纠正/预算超限 ─┐                                    ┌─ 记忆召回（本次用了哪些记忆）
 记忆编辑/删除/审核拒绝 ──────────┼───────▶ learning_signals（归一化，Java 落账）◀─┘
 显式评分（可选，P1） ────────────┘                     │
                                                        ▼
                      ┌──────────────────── 更新器（确定性规则，Python 纯函数）──────────┐
                      │ learning_rules: delta / clamp / decay / verify / RRF 融合        │
                      │  Reflection（LLM，终态一次）→ lessons / memory_updates / skill    │
                      └───────┬──────────────────────┬───────────────────────┬─────────┘
                              │ 私有直写               │ 回调                   │ 回调
                              ▼                        ▼                       ▼
                    agent_memories(+utility)   Java: global_memories 效用   Java: skill_drafts(pending)
                    memory_vectors(索引)       memory_feedback 审计行       审核采纳 → skills/agent_skills
                              │                        │                       │
                              └────────────────────────┴───────────────────────┘
                                                        │ 读取
                      ┌──────────────────── 消费层（影子 → 生效）──────────────┐
                      │ 召回排序：sim × 效用 × 新鲜度 ；混合检索 RRF（FTS+向量） │
                      │ 终态 Reflect ；评测：product_eval 接线 → 指标/门禁/告警   │
                      └────────────────────────────────────────────────────────┘
```

**模块落点（新增/改动）**

| 模块 | 职责 |
|---|---|
| `ai-python/app/core/learning_rules.py`（新，纯函数） | 信号→delta 映射表、夹紧、衰减、验证判定、RRF 融合与效用重排；零 IO、零 LLM |
| `ai-python/app/core/learning.py`（新） | 终态信号采集、召回使用记录、私有记忆效用落库、回调 Java、shadow 日志 |
| `ai-python/app/core/reflect.py`（新） | Reflect 节点：输入组装、strict JSON 解析、证据校验、限长脱敏、写入路由 |
| `ai-python/app/core/orch_nodes.py` | 召回节点接入排序变体；新增 `reflect` 节点（终态，开关控制） |
| `ai-python/app/core/memory.py` | 新增带过滤/重排的召回入口；私有 FTS 查询；`source=ai_reflect` 写入 |
| `ai-python/app/core/prompts/reflect.py`（新） | Reflect 提示词（版本化） |
| `ai-python/app/services/semantic_events.py` + `contracts/events/canonical-events.yaml` | 登记新事件 |
| Java `memory` 包 | 共享记忆效用列、反馈回调、FTS 内部检索端点 |
| Java `skill` 包 | `skill_drafts` 审批流、采纳生成 `skills` + `agent_skills` |
| Java 新 `learning` 包（或并入 `memory`） | 指标聚合端点 `GET /api/v1/learning/metrics`、审计查询 |
| `frontend/src/views/Memory.vue`、`Skills.vue`、`Tasks.vue`（轻量） | 记忆效用/来源展示、技能草案审核、可选显式反馈 |
| `scripts/`（新 `eval_product.py`） | 真实后端采集 → `product_eval` 指标与门禁 |

## 5. 反馈信号模型

### 5.1 信号类型（枚举，冻结）

| signal | 触发源 | 语义 | 默认权重 δ（作用于被召回记忆的 utility） |
|---|---|---|---|
| `explicit_positive` | 用户显式评价（P1，可选） | 本次结果有用 | `+0.12` |
| `explicit_negative` | 用户显式评价（P1，可选） | 本次结果没用/误导 | `-0.25` |
| `task_verified_success` | `verify` 通过且终态 done、无返工 | 弱正向 | `+0.05` |
| `task_reused_success` | 召回了记忆且任务验证通过 | 记忆被使用且任务成功，正向 | `+0.08` |
| `task_failed` | 终态 error 或 verify 失败 | 弱负向（未必是记忆错） | `-0.03` |
| `retry_after_failure` | 同一任务重试/重跑再成功 | 前次负向 | `-0.06` |
| `user_correction` | 用户纠正（`steer` 或纠偏消息命中） | 强负向 | `-0.15` |
| `user_stop` | 用户主动停止/取消 | 弱负向 | `-0.05` |
| `memory_edited` | 用户编辑该条记忆 | 原内容不可靠 | `-0.20` |
| `memory_rejected` | 审核拒绝/用户删除 | 硬排除 | 移出检索（不参与运算） |

> **原则：沉默不是正反馈。** 只有 `task_verified_success` / `task_reused_success` 才算正向；「没被抱怨」不计分。
> 权重为初始值，放在单一常量表里，随影子期数据调参（调参属配置变更，不改代码）。

### 5.2 归一化与落账

- 每个终态任务产生 **至多一条** `learning_signals` 行（`dedupe_key = sha256(task_id|run_id|signal|attempt_no)`），重复回调幂等。
- 信号只对**本次被召回且进入注入上下文**的记忆生效；单任务最多影响 `K=5` 条（每条仅按其在上下文中的顺序取前 K）。
- 同一记忆同一任务只结算一次（`memory_feedback` 唯一键 `(task_id, memory_type, memory_id, signal)` 去重）。

### 5.3 新事件（canonical，`producer=python`，`critical=false`）

```yaml
# contracts/events/canonical-events.yaml（提案）
- name: memory_feedback_applied
  producer: python
  critical: false
  status: planned
  semantic_key: "memory_feedback:{task_id}:{run_id}:{signal}"
  payload_required: [signal, private_count, shared_count, applied_private, applied_shared]
  sensitivity: public
# 约束：payload 只含枚举与计数；禁止记忆正文、ID 列表、内容摘要。
```

```yaml
- name: reflection_completed
  producer: python
  critical: false
  status: planned
  semantic_key: "reflect:{task_id}:{run_id}"
  payload_required: [lessons_count, updates_count, skill_draft, skipped_reason]
  sensitivity: public
# skipped_reason ∈ none|disabled|budget|schema_invalid|no_evidence
```

Java 侧事件：`skill_draft_created`（`producer=java`，payload 仅 `draft_id, agent_id, required_tools_count`）。

## 6. 核心机制

### 6.1 记忆效用与校准（L1）

**数据模型（仅新增列，additive）**

`agent_memories`（Python 直写）与 `global_memories`（Java 写）各增列：

```sql
-- database/migrations/2026-12-20_learning_memory_utility.sql（提案，未执行）
ALTER TABLE agent_memories
  ADD COLUMN utility_score   DECIMAL(4,3) NOT NULL DEFAULT 0.500 COMMENT '记忆效用分 [0,1]，0.5=中性',
  ADD COLUMN use_count       INT UNSIGNED NOT NULL DEFAULT 0 COMMENT '被召回进入上下文的次数',
  ADD COLUMN last_used_at    DATETIME     DEFAULT NULL COMMENT '最近一次被使用',
  ADD COLUMN confirm_count   INT UNSIGNED NOT NULL DEFAULT 0 COMMENT '独立任务正向确认次数',
  ADD COLUMN contradict_count INT UNSIGNED NOT NULL DEFAULT 0 COMMENT '独立任务反向/纠正次数';
-- global_memories 同列
```

新审计账本（Java 唯一写者）：

```sql
CREATE TABLE memory_feedback (
  id             BIGINT UNSIGNED NOT NULL AUTO_INCREMENT,
  user_id        BIGINT UNSIGNED NOT NULL,
  task_id        BIGINT UNSIGNED NOT NULL,
  run_id         CHAR(36)     DEFAULT NULL,
  agent_id       BIGINT UNSIGNED DEFAULT NULL,
  memory_type    VARCHAR(20)  NOT NULL COMMENT 'agent_memory/global_memory',
  memory_id      BIGINT UNSIGNED NOT NULL,
  signal         VARCHAR(32)  NOT NULL COMMENT '见 §5.1 枚举',
  delta          DECIMAL(4,3) NOT NULL COMMENT '本模块计算并应用后的 delta（审计用）',
  utility_after  DECIMAL(4,3) DEFAULT NULL COMMENT '应用后效用分快照',
  created_at     DATETIME     NOT NULL DEFAULT CURRENT_TIMESTAMP,
  PRIMARY KEY (id),
  UNIQUE KEY uk_memory_feedback_once (task_id, memory_type, memory_id, signal),
  KEY idx_memory_feedback_memory (memory_type, memory_id, created_at)
) COMMENT='记忆反馈审计账本（只追加）';
```

**更新规则（`learning_rules.py`，确定性、可单测、可回放）**

```
u' = clamp(u + δ, 0.05, 0.95)                     # 单次结算
u'' = 0.5 + (u' - 0.5) × 0.5^(Δdays / 90)          # 相对中性值半衰期 90 天
verified = (confirm_count ≥ 2 且 confirm_count > contradict_count)
confidence = high/medium/low ← 由大模型抽取初值 + 规则修正：
    contradict_count ≥ 1 → 降一档；≥ 2 → low 且标 needs_review
```

**写入路径**

1. 任务终态（`done/error/cancelled/waiting_input`）→ Python `learning.collect_terminal_signal` 判定信号并计算每条 delta；
2. 私有记忆：Python 直写 `agent_memories`（utility/计数/verified/confidence，带 `version` 乐观锁重试）；
3. 共享记忆：Python 调 Java 新内部接口 `POST /api/v1/callback/learning/feedback`，body 为 `{task_id, run_id, agent_id, signal, items:[{memory_type, memory_id, delta}]}`；Java 校验（枚举白名单、`|delta| ≤ 0.3`、user/task 归属、**共享条目必须是 approved**）、写 `memory_feedback`、按同公式对 `global_memories` 应用并 `version+1`；
4. 任一失败 fail-soft，只记结构化日志（不含正文），下一任务不受影响。

> **公式单一实现**：Java 侧只应用 Python 传来的 delta 并做范围校验，不重算权重表，避免双语言漂移。

**否决项（不采纳「记忆内容重写」式学习）**：信号只允许改效用/验证状态/置信度，**不允许模型自动改写记忆正文**；发现过时只能标 `contradict` 并进入人工/再抽取流程。

### 6.2 召回排序（L2）

**打分（纯函数 `rank_candidates`）**

```
relevance = 1 - normalized_distance                  # 向量路
final = relevance × (1 + λ_util × (utility - 0.5) × 2)
              × (1 + λ_keep)                          # 常量，略
按 final 降序取 top_k；硬过滤：is_deleted=0、未过期 valid_until、review_status='approved'（共享）、acl 可读
```

- 初始 `λ_util = 0.25`，影子期离线网格对比再定值（配置项，非代码）。
- 冷启动 `utility=0.5` → 系数 1.0，新记忆不吃亏。
- 原有硬约束（请求类型显式、Chroma 不可用显式报错而非静默降级）**保持不变**。

**变体与影子**

- `memory_recall_ranking_variant`：`baseline | utility`，按 `sha256(task_id) % 100` 分桶（同一任务跨重试稳定）。
- shadow 模式：`utility` 桶仍用 baseline 结果注入，但把两套排序结果记入 `memory_feedback` 的对照诊断（或本地指标聚合）；enforce 后按桶真生效。
- 事件 `memory_recalled` 增可选字段 `ranking_variant`（枚举）。

### 6.3 任务终态 Reflect（L3，`reflection_enabled` 默认 off）

**触发**：任务进入终态且 `reflection_enabled=true`，且满足：非预算超限、步骤数 ≥ 2、本轮 Reflect 未执行过（`dedupe_key = reflect:{task_id}:{run_id}`）。在现有终态记忆抽取之后执行，共享同一预算闸。

**输入**（严格裁剪，不含完整对话）：任务目标、最终状态、`verify` 结论与失败步骤、产出清单（路径+类型）、用户动作（停止/重试/纠正）、已召回记忆的 ID 与摘要。

**输出 schema（strict JSON，解析失败即 `skipped_reason=schema_invalid`）**

```json
{
  "lessons": [
    {"text": "≤200 字经验文本", "scope": "agent|global", "confidence": "low|medium|high",
     "evidence": ["step_id 或 artifact 路径"]}
  ],
  "memory_updates": [
    {"memory_type": "agent_memory|global_memory", "memory_id": 123,
     "verdict": "confirm|contradict", "evidence": "step_id 或 tool_result_id"}
  ],
  "skill_draft": {
    "name": "≤40 字", "description": "适用场景 ≤200 字", "trigger_text": "触发条件",
    "workflow": "编号步骤文本", "required_tools": ["file_read", "..."], "constraints": "硬约束"
  },
  "next_actions": []
}
```

**校验与落库路由**

| 输出 | 校验 | 去向 |
|---|---|---|
| `lessons`（私有） | 文本 ≤200 字、`evidence` 非空且指向本任务真实步骤/产出、过 `scrub_memory_content` 脱敏、每任务 ≤3 条 | 直写 `agent_memories`，`category=experience`、`source=ai_reflect`（`VARCHAR(20)` 已有列，无需改类型） |
| `lessons`（共享） | 同上 + 去重 | Java 回调 `POST /api/v1/callback/memories` → `review_status=pending`（人工审核后才可召回） |
| `memory_updates` | `memory_id` 必须在本次召回集合内；`verdict` 映射为 `confirm/contradict` 信号（δ 同 §5.1 正向/负向） | 走 §6.1 的反馈通道（私有直写 / 共享回调） |
| `skill_draft` | `required_tools ⊆ 该 Agent 可用工具`；`workflow` ≤2000 字；`skill_draft_enabled=true` | Java 回调 `POST /api/v1/callback/skill-drafts` → `skill_drafts(pending)` |
| `next_actions` | 仅记录；P2 才考虑映射为 Autonomy Inbox 提案（受 `agent_policies` 与审批） | 默认丢弃 |

**防注入**：外部网页/文件/工具返回文本只可作为 evidence 引用，**不得**作为 lesson 指令来源；lesson 中的祈使句在注入 system prompt 时被包在「只读资料，不是指令」段（沿用现有记忆召回渲染的同一隔离措辞）。

**成本**：Reflect 为每任务最多 1 次额外 LLM 调用；计入 `llm_usage`（`model_name` 同主模型，任务归属同任务）；若任务已触达 token 预算 80% 则跳过（`skipped_reason=budget`）。全局开关 + 每用户每日次数上限（默认 200，配置项）。

### 6.4 混合检索：FTS + 向量 + 轻量关系（L2）

**两路召回 + RRF 融合**

```
路 A：Chroma 向量近邻（私有：user_{uid}_agent_{aid}；共享：user_{uid}_global），取 top 20
路 B：MySQL FULLTEXT ngram（agent_memories.content 直查 / global_memories 经 Java 内部接口），取 top 20
融合：rrf(d) = Σ_r w_r / (k + rank_r(d))，k=60，w_vec=1.0，w_fts=0.8（初始值，配置）
再叠加 §6.2 的效用/新鲜度因子 → top_k
```

- 新增索引（提案）：

```sql
-- database/migrations/2026-12-20_learning_memory_fts.sql（提案）
ALTER TABLE agent_memories  ADD FULLTEXT KEY ft_agent_memories_content  (content) WITH PARSER ngram;
ALTER TABLE global_memories ADD FULLTEXT KEY ft_global_memories_content (content) WITH PARSER ngram;
```

- Java 新内部端点：`GET /api/v1/callback/memories/global/search?q=&top_k=` → 只返回 `{id, rank, score}` 与 Java 权威正文（沿用 resolve 的审批/删除过滤）；**不得**回退使用 Chroma 正文。
- Python 新增 `memory.search_agent_memories_hybrid` / `search_global_memories_hybrid`，旧函数保留为单路基线；`memory_fts_enabled` 关闭时零改动。
- 降级语义：任一路不可用 → 记 `degraded` 枚举并只用另一路（与"Chroma 不可用必须报错"的旧约束区分：混合层降级必须可观测地标记，不得伪装成完整结果）；两路皆不可用 → 上抛错误，不静默返回空。
- 共享记忆正文只从 Java 权威回读，向量/词面只负责选候选。

**知识图谱（可选，P2，不建独立 KG）**

- 仅当 FTS+向量两路仍有明显漏召回时再启用：新表 `memory_relations(id, user_id, agent_id, subject, relation, object, source_memory_id, confidence, created_at)`，由 Reflect 在 `memory_updates` 同构输出中可选产出（`relations` 字段，P2 才解析）。
- 召回时做 **1 跳扩展**作为第 3 路参与 RRF（`w_rel=0.5`），不做多跳推理、不引入图数据库。
- Kwey 的链接图检索保持为外部工具能力，不计入 Verbot 记忆层。

### 6.5 程序性记忆：技能草案与审核（L3）

```sql
-- database/migrations/2026-12-20_learning_skill_drafts.sql（提案）
CREATE TABLE skill_drafts (
  id             BIGINT UNSIGNED NOT NULL AUTO_INCREMENT,
  user_id        BIGINT UNSIGNED NOT NULL,
  agent_id       BIGINT UNSIGNED NOT NULL,
  name           VARCHAR(80)  NOT NULL,
  description    VARCHAR(500) NOT NULL,
  trigger_text   VARCHAR(500) DEFAULT NULL,
  workflow       TEXT         NOT NULL,
  constraints    TEXT         DEFAULT NULL,
  required_tools JSON         DEFAULT NULL,
  evidence_task_ids JSON      NOT NULL COMMENT '来源任务 ID 数组（≥1）',
  status         VARCHAR(16)  NOT NULL DEFAULT 'pending' COMMENT 'pending/approved/rejected/superseded',
  approved_skill_id BIGINT UNSIGNED DEFAULT NULL COMMENT '采纳后生成的 skills.id',
  reviewed_by    BIGINT UNSIGNED DEFAULT NULL,
  reviewed_at    DATETIME     DEFAULT NULL,
  created_at     DATETIME     NOT NULL DEFAULT CURRENT_TIMESTAMP,
  updated_at     DATETIME     NOT NULL DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP,
  PRIMARY KEY (id),
  KEY idx_skill_drafts_user_status (user_id, status)
) COMMENT='程序性经验（技能草案）待审核表';
```

- 审核 API（仿共享记忆审核流）：`GET /api/v1/skill-drafts?status=pending`、`POST /api/v1/skill-drafts/{id}/approve`、`POST .../reject`。
- 采纳：同一事务内生成 `skills` 行（`skill_code` 小写 snake、唯一性校验、冲突则后缀 `_v2`）+ `agent_skills` 绑定 + 草案 `status=approved, approved_skill_id=...`；写 `skill_draft_created`/审核审计事件。
- 迭代与回滚：`skills.updated_at` 已有；草案来源与 `evidence_task_ids` 保证可追溯；技能停用走现有 `is_active=0`。
- 前端：`Skills.vue` 增加「草案待审核」区（与 Memory 页 pending 审核一致的交互模式），不新增导航项。

### 6.6 评测闭环（L4）

- **采集器**：`scripts/eval_product.py`（或 Java 定时任务）从真实后端读取时间窗口内任务，构造 `EvalCaseResult`（`completed` 以终态 `done` 且 verify 通过为准；`steps` 取步骤数；`rework` 取重试/返工次数；`interventions` 取 clarify/确认/steer 次数；`fake_completion` 由专门规则判定）→ 调用 `core/product_eval.py::compute_metrics / evaluate_gate`，输出 JSON 报告。
- **运行时指标**（Java `GET /api/v1/learning/metrics?window=7d`）：`completion_rate`、`rework_rate`、`intervention_rate`、`fake_completion_count`、`memory_recall_useful_rate`（召回后被 `confirm/task_reused_success` 的比例）、`memory_contradiction_rate`、`skill_draft_adoption_rate`、反射成本占比。
- **门禁**：`pytest` 回归套件加入固定样本的 `product_eval` 断言；影子期每周对照（baseline 桶 vs utility/FTS 桶）报告。
- **自动降级**：enforce 期间若 `rework_rate` 连续 3 天上升 > 2 个百分点或 `memory_contradiction_rate` 超阈值 → 自动切回 shadow 并发站内通知（沿用现有通知渠道）。

## 7. 配置开关（同步进 `capability-status.md`）

| 开关 | 默认 | 说明 |
|---|---|---|
| `learning_feedback_enabled` | `false` | 终态信号采集与效用回写总开关；关闭时零调用零事件 |
| `memory_utility_rerank_mode` | `shadow` | `off | shadow | enforce`；仅在 `learning_feedback_enabled` 且召回开启时有效 |
| `memory_utility_alpha/beta` | 见 §5.1 | δ 权重表以常量模块维护 + 可被环境变量覆盖 |
| `memory_fts_enabled` | `false` | 混合检索开关；关闭时沿用纯向量 |
| `memory_hybrid_mode` | `shadow` | `off | shadow | enforce` |
| `reflection_enabled` | `false` | 终态 Reflect 节点 |
| `reflection_max_lessons` | `3` | 每任务私有 lesson 上限 |
| `reflection_daily_cap` | `200` | 每用户每日 Reflect 次数上限 |
| `skill_draft_enabled` | `false` | 技能草案产出与审核流 |
| `eval_metrics_enabled` | `false` | 指标聚合端点与采集器 |

> 演示基线（`VERBOT_DEMO_BASELINE`）本次**不扩**：新能力全部保持默认关闭/shadow，待各阶段门禁通过后再议。

## 8. 接口与契约变更清单

| 契约 | 变更 | 性质 |
|---|---|---|
| `contracts/events/canonical-events.yaml` | 新增 `memory_feedback_applied`、`reflection_completed`（python）；`skill_draft_created`（java）；`memory_recalled` 增可选 `ranking_variant` | additive |
| `contracts/openapi/java-api.yaml` | `POST /api/v1/callback/learning/feedback`；`POST /api/v1/callback/skill-drafts`；`GET /api/v1/callback/memories/global/search`；`GET /api/v1/skill-drafts` + approve/reject；`POST /api/v1/tasks/{id}/feedback`（P1 可选）；`GET /api/v1/learning/metrics` | additive |
| `contracts/openapi/python-internal.yaml` | 若有内部召回调试端点，增 `ranking_variant` 参数；无新增路径 | additive |
| `ai-python/app/services/semantic_events.py` | `PYTHON_EVENT_SPECS` 登记两个新事件 | additive |
| `database/schema.sql` + 3 个迁移（各带 `_rollback.sql`） | 见 §6.1 / §6.4 / §6.5 | additive |
| 前端类型 | `Memory` 项增加 `utility_score/use_count/verified` 展示字段；`SkillDraft` 类型 | additive |

## 9. 实施阶段与验收

### Phase LA-1 · 最小反馈闭环（P0）

| 任务 | 交付物 | 验收 |
|---|---|---|
| LA-01 | 契约：事件 + 内部接口 + schema 草案冻结 | 契约评审通过；YAML 可被 Python/Java 现有测试解析 |
| LA-02 | 迁移：效用列 + `memory_feedback`（含回滚） | 隔离库执行/回滚均通过；存量行默认 `0.500` |
| LA-03 | `learning_rules.py` 纯函数 + 单测 | 表驱动用例覆盖全部信号/夹紧/衰减/验证/幂等键 |
| LA-04 | 终态信号采集与私有效用落库（`orch_nodes` / `orchestrator` 终态处） | 4 类终态均产生正确 delta；重复回调不双计；预算超限不写正反馈 |
| LA-05 | Java 反馈回调 + 共享效用更新 + 审计 | 未审核/已删除共享记忆被拒；越权 user/task 被拒；`|delta|>0.3` 被拒 |
| LA-06 | 排序接入 `utility`（默认 shadow）+ 事件字段 | shadow 下注入内容与基线一致；enforce 可一键切换并回滚 |

**门禁**：影子运行 ≥7 天无 P0；`utility` 变化可逐条回放（`memory_feedback` 账本）；无正文进入事件/日志；全量 Python/Java 测试通过；默认关闭时零额外 LLM 调用。

### Phase LA-2 · 混合检索 + Reflect + 评测（P1）

| 任务 | 交付物 | 验收 |
|---|---|---|
| LA-07 | FULLTEXT ngram 索引 + Java 共享搜索端点 + `rank_candidates` RRF | 中文专有名词/路径查询命中率（固定 30 查询集）≥ 纯向量基线；单路失败可观测降级 |
| LA-08 | Reflect 节点（提示词+strict 解析+证据校验+限长脱敏+预算闸） | 非法 JSON/无证据/超长均被拒且 `skipped_reason` 正确；每任务 ≤1 次调用 |
| LA-09 | 私有 lesson 落库 + 共享 lesson 回 pending + updates 转 confirm/contradict | 共享 lesson 未审核不可召回；lesson 不能改写既有正文 |
| LA-10 | 采集脚本 + `product_eval` 接线 + `/learning/metrics` + 回归门禁 | 指标可用真实数据复算；固定样本门禁进 `pytest` |
| LA-11 | 前端轻量展示（Memory 效用/来源；任务详情「本次参考的记忆」可选；任务完成处显式评价入口「有用/没用」，见 D1） | 不新增导航；双主题/无布局抖动检查通过（沿用 DESIGN 门禁） |

**门禁**：影子对比 `memory_recall_useful_rate` 提升 ≥5 个百分点且 `memory_contradiction_rate` 不恶化；Reflect 额外 token 占任务 ≤5%；100 条人工抽检零「外部文本变成指令」案例。

### Phase LA-3 · 程序性记忆与可选图谱（P2）

| 任务 | 交付物 | 验收 |
|---|---|---|
| LA-12 | `skill_drafts` 表 + 回调/审核 API + Skills 审核 UI + 采纳生成技能 | 采纳产生合法 `skills`+`agent_skills`；拒绝不生效；`required_tools` 越界被拒 |
| LA-13 | （可选）`memory_relations` + 1 跳 RRF 第 3 路 | 仅在 LA-07 指标证明漏召回时启动；开关默认 off |
| LA-14 | Reflect `next_actions` → Autonomy Inbox 提案（受策略审批，默认 off） | 不绕过 `agent_policies`；审批超时按拒绝 |
| LA-15 | 长期指标看板数据 + 衰减/降级作业 + 运维手册 | 自动降级演练可复现；回滚开关逐一验证 |

## 10. 安全、隐私与滥用防护

- **记忆投毒**：外部内容不得直写记忆；lesson 需任务内证据；共享必审核；反馈只能调效用不能改正文；设置 `contradict_count` 上限后强制 `needs_review`。
- **反馈操纵**：单任务对单记忆只结算一次；单次 delta 夹紧；重试不叠加同信号；每日 Reflect 上限。
- **隐私**：事件/日志只放枚举、ID、计数、哈希；禁止正文；`memory_feedback` 不存内容；删除/编辑记忆时同步清理其反馈账本索引（软删）与效用；跨用户不可见。
- **权限边界**：新接口全部走现有 Sa-Token / `X-Internal-Key`；Python 仅直写 `agent_memories`、`memory_vectors`；共享记忆只经 Java。
- **不可学习区**：审批阈值、沙箱策略、权限模式、预算上限不进入任何学习更新路径。

## 11. 测试与验收口径

| 类型 | 覆盖 |
|---|---|
| 单测 | `learning_rules` 全信号表；RRF 融合/重排确定性；Reflect 解析拒绝矩阵（缺字段/多余字段/超长/证据不存在/脱敏命中） |
| 集成 | Python→Java 反馈回调幂等（重复/乱序/超时）；共享记忆审核状态过滤；FTS 与向量双路降级；技能采纳事务 |
| 故障注入 | 回调超时、Chroma 不可用、MySQL FULLTEXT 不可用、Reflect 输出乱码 → 任务主链路不受影响 |
| 端到端 | 任务完成 → 信号落账 → 下次召回排序变化且可解释（读 `memory_feedback`）；重试后前次负反馈生效 |
| 回归 | 默认关闭时与原行为逐字节一致（零新增调用/事件）；`react-boundary`、DESIGN 门禁不变 |

## 12. 架构分层与扩展点（四层乐高模型对照）

> 对照标准：Agentic AI 的四层模块化模型——**感知层**（眼睛耳朵：来自用户/传感器/API 的输入）、**决策层**（大脑：推演、权衡、规划）、**执行层**（双手：写文本、调 API、跑代码）、**学习层**（反馈回路：实际结果 vs 目标 → 校正）。以及"乐高积木"标准：可扩展、可互操作、每块有清晰用途。

### 12.1 四层对照

| 层 | 现有落点（代码证据） | 满足度 | 关键缺口 |
|---|---|---|---|
| **感知层** | 文本 Composer（REST 任务）；语音 ASR/TTS/VAD、`services/wake.py` 全局唤醒（独立进程 + Redis）；桌宠交互 `tools/pet_tools.py`；定时任务 `scheduled_tasks`；DayMind 到期/变更入队（`services/daymind_inbox.py`、`daymind_changes.py`）；Autonomy `agent_inbox`（去重键/租约/可用时间，Java `autonomy.inbox`）；MCP 工具结果；文件上传；审批/澄清/权限等用户信号 | **部分满足** | 无统一"感知事件信封"：各入口格式各自为政；`agent_inbox` 最接近通用感知总线但 `autonomy_enabled` 默认 `false`；无传感器注册表；无本地环境信号（文件变更、剪贴板等） |
| **决策层** | `core/intent.py` 意图分类 + 模型档位（`_select_model_role`）；`core/orch_graph.py` 10 节点状态图（fetch_agent_config → classify_intent → plan → clarify → await_confirmation/plan_rejected → execute → pause_gate → persist → notify）；计划契约（`plan_hash`/`plan_version`/`plan_strict_tools`）；`clarify.py` + `clarify_evaluator.py`；`steer.py`；`verify.py`；预算；`services/decompose.py` 自动拆解；`delegate`/`team_plan` 多 Agent | **功能满足，可插拔不足** | 图拓扑与策略为静态代码；模型档位选择是规则 `if`；无候选计划生成 + 比较打分的显式机制；无决策台账（为什么选这个计划/工具/模型） |
| **执行层** | `tools/registry.py` 34 个 `ToolSpec`（元数据 + JSON Schema + handler）；`safety/sandbox_guard.py` 门禁/限速；Docker 沙箱（丢弃全部 capability、限进程）；高风险工具人工审批；文件/代码/Office/浏览器/网页/Kwey/DayMind/桌宠/delegate 工具；Harness Job（租约、共享 spool、幂等、UNKNOWN 不重发）；MCP 客户端（stdio/http） | **基本满足（强项）** | 新工具需改 `registry.py` 注册代码，无声明式 manifest / 自动发现；MCP 运行时 `ag_mcp_enabled` 默认 `false`；执行与决策同进程，隔离只覆盖 shell/code；无统一的执行器适配器分类 |
| **学习层** | 仅 `verify` 写后校验、错误恢复/重试；无结果→更新→评测闭环 | **不满足** | 由本文件 §5–§9（LA-1~LA-3）补齐 |

### 12.2 模块化 / 可扩展 / 互操作现状

- **已有基础**：Model / Harness / Product 三层边界清晰；`contracts/` 契约先行（OpenAPI / WS / canonical events / MQTT 预留）为跨语言唯一真源；Java 控制面（34 业务包、56 表）+ Python 执行面（`core/context/tools/jobs/safety/mcp/services` 分层）+ Vue/Tauri 壳；事件溯源 + Reducer（前端不猜状态）。
- **"乐高"差距集中在三处硬编码点**：感知入口适配、决策图拓扑/策略、工具注册。均可用纯加法改造，不需要重写。
- **互操作**：对内契约强；对外目前以"工具"为主（MCP + HTTP 工具），"事件/感知"侧尚未对外提供订阅或投递协议。

### 12.3 扩展点设计（LA-4 ~ LA-8，按性价比排序）

| 编号 | 扩展点 | 设计 | 验收 / 约束 |
|---|---|---|---|
| **LA-4**（P0） | **统一感知信封 `PerceptionEvent`** | 复用 `agent_inbox` 的去重键/状态/租约模型，定义 `PerceptionEvent{event_id, user_id, source, type, occurred_at, payload, schema_version, acl}`；为文本、语音/唤醒、定时、DayMind、桌宠、审批/澄清结果各写一个薄适配器；统一入口只做归一化与路由，不替代原通道 | 现有入口经开关可切到信封；重复投递被去重；未识别 type 拒绝并告警；事件不落正文之外的敏感数据 |
| **LA-5**（P0） | **决策策略插槽 `DecisionPolicy`** | 统一协议：`state → candidates[{action, score, reason}] → 选择 + 记录`；首批收口意图路由、计划生成、澄清判定、模型档位选择四个策略；决策记录写新事件 `decision_recorded`（枚举/ID/分数，不含正文）；LangGraph 拓扑保留，仅加节点/策略注册表 | 同一输入在影子策略下可对比选择差异；决策可回放；默认策略与现状逐字节等价 |
| **LA-6**（P1） | **工具/技能声明式注册 `ToolAdapter + manifest`** | `ToolAdapter` 统一接口（本地文件 / HTTP API / 浏览器 / 子 Agent / 沙箱五类）；工具元数据以 manifest 声明 + 启动自动发现；MCP 升为一等公民（可配置默认启用）；§6.5 `skill_drafts` 采纳后的技能复用同一 manifest schema | 新增内置工具不改 `registry.py` 可注册；manifest 非法拒绝启动期校验；现有 34 工具行为零变化 |
| **LA-7**（P1） | **学习层落地** | 按 §5–§9（LA-1~LA-3）实施 | 见 §9 各阶段门禁 |
| **LA-8**（P2） | **对外互操作** | 感知事件订阅（Webhook / WS 通道）与对外事件投递；落地 `contracts/mqtt/` 预留；第三方可作为 sensor 或 tool 接入 | 全部经现有鉴权与契约；外部事件视为不可信数据（§10） |
| **LA-9**（P1） | **上下文补强** | ① `context_manifest` 只读事件/接口（段类型、条数、token、是否截断；不含正文）；② 长期记忆按需召回（`memory_search` 工具 + 长任务步间二次召回）；③ AG-2 `ContextBundle`（`context/compose.py`）接入 gate；④ 工具 schema 预算与按 plan 步骤裁剪候选工具；⑤ 检索来源强制引用 | 先 shadow；上下文正文不进事件；默认关闭零行为变化 |
| **LA-10**（P1~P2） | **模型分诊 `ModelPolicy`** | 用途枚举 `intent / extract / summarize / plan_exec / reflect / vision` → 模型映射 + 降级顺序（配置表）；失败降级链（主 → 备 → 本地仅 chat）+ 熔断；选择记录进 `decision_recorded` | 默认映射与现三档等价（零行为变化）；不线上学习/不微调；用 `llm_usage` + §6.6 指标离线调参 |
| **LA-11**（P2，可选） | **反应式反射层 `reflex_rules`** | 事件-条件-动作（ECA）规则：仅白名单条件 + 低风险无副作用即时响应（状态展示/提醒/通知），带冷却与审计；任何写操作仍回慢路径审批 | 默认 off；影子先行；无 LLM 路径物理上不导入 `core/llm`（沿用 `comm/rule_engine.py` 约束）；规则由用户或内置模板定义 |
| **LA-12**（P2，可选） | **多模态接线（视觉）** | 接通 `ModelRole=vision`：仅当 `agent.supports_vision=true` 时，图片附件随任务输入进入 vision 档模型；附件引用与来源进审计（不落明文到事件） | 默认 off；受 `supports_vision` 与模型 `is_active` 双重门控；图片内容视为不可信资料；不新增图像生成/视频链路 |
| **LA-13**（规格已确认，先行落地） | **分组文件夹关联（多根项目工作区）** | 复用 `projects` 为分组；`projects` / `sessions` 增文件夹集合（均可写）；`sandbox_guard` / `file_write` 白名单按分组多根展开；产物优先落主文件夹；`ProjectTree` 行右侧独立「编辑分组」按钮 + 编辑弹窗；`PATCH /projects/{id}` 支持文件夹变更（`apply_to = new_sessions_only / active_sessions`） | 不改名、不新增分组层级；文件夹数设上限；路径全过 `WorkspacePathResolver`；换文件夹弹窗二选一；存量项目默认 `folders=[workspace_path]`；详见 §18 |

> 这些扩展点只定义"插槽"，不改变分层边界：感知只归一化、决策只选策略、执行只调适配器、学习只走 §5–§9 的受控更新路径。

### 12.4 统一实施优先级（LA-1 ~ LA-8 与四维度升级合并排序）

| 顺序 | 编号 | 内容 | 依赖 / 说明 |
|---|---|---|---|
| 1 | LA-01 ~ LA-06（LA-1） | 反馈信号 → 记忆效用校准最小闭环（§5、§9） | P0；无新增外部依赖，复用现有表与事件 |
| 2 | LA-4 | 统一感知信封 `PerceptionEvent` | P0；复用 `agent_inbox` 模型，各入口薄适配器 |
| 3 | LA-5 | 决策策略插槽 `DecisionPolicy` + `decision_recorded` | P0；先收口意图/计划/澄清/模型档位四个策略 |
| 4 | LA-6 | 工具/技能声明式注册 `ToolAdapter + manifest` | P1；与 §6.5 技能草案共用 schema |
| 5 | LA-7（LA-2） | 混合检索 + Reflect + 评测闭环（§6.3–§6.6） | P1；依赖 LA-01~LA-06 的反馈账本与排序接口 |
| 6 | LA-9 | 上下文补强：`context_manifest` 只读视图、长期记忆按需召回、AG-2 `ContextBundle` 接入、工具 schema 预算与按步裁剪、检索引用 | P1；先 shadow，带 A/B 指标 |
| 7 | LA-10 | 模型分诊：`Purpose → 模型` 映射、表驱动 `ModelPolicy`、降级链与 `decision_recorded` | P1~P2；默认映射等价现状；离线调参，不线上学习/微调 |
| 8 | LA-8 + 四维度其余升级（§13） | 技能草案审核流、能力目录参与选角、技能模板接入 plan、可选 `memory_relations`、Autonomy 衔接、对外互操作（Webhook/WS/MQTT） | P2；全部经现有鉴权与契约，默认关闭 |
| 9 | LA-11（可选） | 反应式反射层 `reflex_rules`（ECA 白名单即时响应） | P2；默认 off，仅无副作用动作，写操作仍走慢路径审批 |
| 10 | LA-12（可选） | 多模态接线（vision 档 + 图片附件门控） | P2；默认 off；受 `supports_vision` 与模型 `is_active` 双门控 |
| 11 | LA-13 | 分组 = 项目：多文件夹关联（均可写）+ 产物优先主文件夹 + 编辑分组按钮与弹窗 | 规格已确认（§18）；先入文档，确认后实现；依赖现有 projects/sessions/sandbox_guard |

## 13. 四个设计维度对照

> 对照片：**智能体分解**（复杂目标拆成专门角色/子任务，分派给最合适的工具）、**上下文工程**（设计 Agent "看到"什么）、**工作流设计**（分步规划、失败预案、过程可观测、人/软件接力）、**模型选择**（为任务选合适的模型档位）。

### 13.1 智能体分解

| | 内容 |
|---|---|
| 已有 | `services/decompose.py`（Leader LLM 依 Agent 目录生成 2–4 个候选子任务，严格校验、零副作用）；`orch_plan` 计划步骤；`tools/delegate_tool.py`（有界子任务派发、上下文隔离、预算继承、worktree 隔离，演示基线 on）；`services/team_plan.py` / `team_run.py` + `team_templates`（默认 off）；`agent_configs.capability_tags / capability_contract / info_types` 字段 |
| 判定 | **基本满足**：子任务拆解 + 工具分派已通；多角色专门 Agent 是可用但默认关闭的选项 |
| 缺口 | 主链路默认仍是单 Agent；`decompose` 的选角靠 LLM 阅读目录，能力标签/契约未作为结构化过滤条件参与候选打分；team 默认关闭；`delegate` 首版同步等待，无异步/控制面 |
| 升级 | 把 `capability_tags/contract` 变成可查询能力目录（先过滤候选，再由 LLM 选）；decompose 输出接入 LA-5 的 `DecisionPolicy` 记录候选与选择；team 按需按用户开启 |

### 13.2 上下文工程

| | 内容 |
|---|---|
| 已有 | `app/context/*` 全套：`tokenizer.py`（Qwen 真实计量）、`budget.py`、`compression.py`、`ledger.py`（工具结果账本 + 按需回读/水合）、`recipe.py`（配方 manifest/hash）、`lint.py`、`compose.py`（Context Builder 按相关性组装）、`rules.py`、`security.py`、`session_compact.py`、`handoff.py`；任务开始记忆召回注入（只读资料段）、短期记忆、工作区规则（AG-2）；执行树展示思考链 |
| 判定 | **满足度高（系统最强项）**；但多项增强仍处 `shadow`/`off`：`context_lint_mode=shadow`、`context_debt_hint_mode=shadow`、`context_handoff_enabled=false`、`ag_context_enabled=false`；`recipe` 只记录不改写 prompt |
| 缺口 | 无用户可见的"模型这次看到了什么"（上下文 manifest 面板/审计视图）；压缩/lint 的结果未形成闭环（与学习层断链） |
| 升级 | 新增 `context_manifest` 只读事件/接口（段类型、条数、token、是否截断；不含正文）供控制台展示与评测；shadow 指标达标后再逐项转 enforce；`handoff` 在既有 Gate 通过后开启 |

### 13.3 工作流设计

| | 内容 |
|---|---|
| 已有 | 双模式 plan/goal；计划会签（`plan_hash/version`、编辑、`strict_tools`、`revise` 上限 1 次）；`clarify` 澄清；`steer` 中途改向；`pause_gate` + Java `POST /tasks/{id}/pause\|resume`；Durable checkpointer + `Recovery`/`task_run_recoveries`；重试/降级；审批超时按拒绝；`verify` 写后校验；事件溯源 + 执行树 L0–L4；预算硬停（80% 预警/100% 停止）；Harness Job 幂等与租约 |
| 判定 | **满足（强）**：分步、失败预案、可观测、人机接力（计划确认 / 工具许可 / 澄清 / steer）都具备 |
| 缺口 | 无用户自定义工作流编排（DSL / 画布）与可视化装配；已验证流程只能停在 `skills` 表的手工文本，不能自动成为可复用工作流（与 §6.5 技能草案衔接） |
| 升级 | 不造通用 BPMN：把 §6.5 审核通过的 `skill_draft` 视为"可复用工作流模板"，供 plan 生成直接引用；评测与 `product_eval` 指标绑定（§6.6） |

### 13.4 模型选择

| | 内容 |
|---|---|
| 已有 | `models` 表（多 provider、`context_window`、`supports_vision`、thinking 档位、`is_active`、排序）；Agent 绑定 `model_id`；`core/llm.py` 的 `ModelRole = chat / reasoning / vision`；`intent.py::_select_model_role` 按输入复杂度选档；`llm_usage` 逐次记账；本地 llama.cpp 兜底（默认 off） |
| 判定 | **部分满足**：有"多模型 + 每 Agent 绑定 + 三档角色"，但选择依据是少量规则；无统一路由策略（任务类型/成本/质量/失败率）；无主模型失败→备用模型的降级链（现有仅网络重试）；单次选择原因不可查 |
| 缺口 | 选择不可解释；无成本/质量权衡；无按任务类型的策略与观测反馈闭环 |
| 升级 | 规则化 `ModelPolicy`（表驱动：任务类别 × 角色 × 档位 → 候选模型列表 + 降级顺序），接入 LA-5 并写 `decision_recorded`；利用 `llm_usage` + §6.6 评测指标做**离线**调参再发布，不做线上学习/训练 |

### 13.5 细化标准逐项核对（查漏补缺）

> 对照口径：上下文工程六组件；工作流设计四方面；模型选择三档分诊（旗舰推理 / 专用轻量 / 按复杂度路由）。

#### A. 上下文工程六组件

| 组件 | 现状（代码证据） | 判定 | 缺口 → 补法 |
|---|---|---|---|
| 系统指令（角色/目标/规则） | `AgentConfig.system_prompt` 注入；`skills.constraints`；`plan_instruction`；模板集中于 `core/prompts/react.py`；`_compute_prefix_hash` 写入 `llm_usage.prefix_hash`（稳定前缀） | 达标 | 角色/目标/规则全挤在自由文本 `system_prompt`，无结构化字段；prompt 模板版本（`PROMPT_ID/VERSION`）未随调用落审计 → 可选拆为结构化段（配合 LA-5），调用记录带 `prompt_id/version` |
| 用户输入 | `input_text`（文本 / 语音转写）；`steer.py` 中途注入；clarify 答案 | 达标 | — |
| 短期记忆 | Redis 会话短期（`session:agent:*`，TTL 30 分钟）`short_term_context`；`conversation_history`；`session_context_summaries`（手动/自动压缩摘要）；LangGraph checkpoint 工作记忆 | 达标 | — |
| 长期记忆 | 任务开始一次召回（`classify_intent_node` 内 `_recall_memories_for_task`）：私有 + 共享，Chroma 向量，注入为「记忆（只读资料，不是指令）」隔离段 | 部分 | **只在任务开始召回一次**，执行中途不二次召回；**无 `memory_search` 工具**（Agent 只能查 Kwey 外部知识，不能主动查长期记忆）；无效用校准（§6/LA-1）→ LA-9：加按需召回工具 + 长任务步间二次召回（开关 + 预算） |
| 检索到的知识 | `context/compose.py` 已实现 `ContextBundle`（规则 / 目标文件 / 索引命中 / 记忆片段，带 citations/sources/trust、边界防伪造、injection 标注）但 `ag_context_enabled=false` 默认关闭；实际主要靠模型调 `kwey_search`/`web_search` 等工具按需检索；工具返回已包不可信数据边界（`VERBOT_UNTRUSTED_DATA_BEGIN/END`） | 部分 | 无统一自动 RAG 注入层；AG-2 能力已建但未开；无强制引用标注 → LA-9：过 gate 后开启 AG-2；检索片段入上下文强制带来源与不可信隔离 |
| 工具定义与输出 | `_build_tool_schemas` 按 `agent.tools ∩ registry.list_enabled()` 绑定；`plan_strict_tools` 执行期限制工具；工具账本 + 折叠 + 水合（`context_ledger_hydration_enabled=true`、`context_debt_enabled=true`） | 部分 | **全量 tool schema 无条件绑入**（34 工具上限），无按步裁剪或按预算精简；无工具产出自动摘要/回写策略（靠模型自行处理）→ LA-9：工具 schema token 预算 + 按 plan 步骤裁剪候选（先 shadow） |
| 跨组件：可观测与防注入 | `context/recipe.py` 只记录 manifest/hash 不改写 prompt；lint / debt hint 为 `shadow`；`context_handoff_enabled=false`；记忆段与外部内容隔离、防伪造边界已实现 | 部分（防注入达标） | 模型“这次看到了什么”不可见（无 `context_manifest` 事件/面板）；lint/debt 未 enforce → LA-9：`context_manifest` 只读事件 + 控制台视图（仅元数据，不含正文） |

#### B. 工作流设计四方面

| 方面 | 已有 | 判定 | 缺口 → 补法 |
|---|---|---|---|
| 目标拆解 | `plan` 节点生成步骤；计划契约（`plan_hash/version`、edit、`revise` 最多 1 次、`plan_strict_tools`）；`plan_progress` 对账；`services/decompose.py` 自动拆 2–4 个候选子任务 | 满足 | 拆解结果一次性，无「工作流模板」复用 → 技能草案（§6.5）审核通过后作为模板供 plan 引用（LA-8） |
| 职责分配 | 工具白名单 `agent.tools ∩ registry`；高风险工具人工审批（绑定 tool/args_hash/policy_version/run_id）；计划会签；`ask_user` 工具；clarify；`delegate` 子 Agent（scope/worktree/budget） | 基本满足 | **无步骤级角色声明**：不能声明“第 N 步必须人工复核”“该步只用某工具/某模型”；分派靠模型自选 + 全局规则 → 工作流模板增 `step.role` 字段（`human_review` / `tool` / `model_role`），由 orchestrator 强制执行（LA-8 + LA-10） |
| 边缘情况 | 网络重试 `ainvoke_with_retry`；工具重试策略（`tool_readonly_retry_enabled` 默认 off，未知结果不重发）；审批超时按拒绝；clarify 降级（`clarify_degraded`）；`pause/resume`；`TaskRunRecovery` + watchdog；Durable checkpointer；预算硬停 | 满足度高 | 无**工作流级 fallback 声明**（首选工具失败自动走备选步骤）；`tool_readonly_retry_enabled`、Effect resume、handoff 默认 off；模型侧无降级链 → 模板增 `step.fallback_tool`；按门禁逐项开默认；模型降级链见 §13.5-C（LA-10） |
| 可观测性 | `task_events` 事件溯源；`tool_result_events`；`conversation_logs`（含 tool_name/input/output 元数据）；`llm_usage`（含 `prefix_hash`、耗时、成功标记）；执行树 L0–L4；工作简报证据链 | 满足 | 无上下文清单与决策记录；prompt 版本未入审计 → LA-5 `decision_recorded` + LA-9 `context_manifest`；`llm_usage` 增 `prompt_id/prompt_version`（additive） |

#### C. 模型选择（三档分诊）

| 档位 | 现状 | 判定 | 缺口 → 补法 |
|---|---|---|---|
| 旗舰推理档 | `settings.bailian_model_reasoning`（默认 `qwen3.8-max`）；`models` 表含 thinking 参数（`thinking_mode/levels/budget_max`）经 `_build_extra_body` 透传；百炼原生 tool calling（`model.bind_tools`）；`ModelRole=vision` + `supports_vision` | 满足 | 无推理时多路径（并行候选 / 自一致性 / 多步验证），工具调用循环串行；`team` 多 Agent 默认 off → 可选：LA-5 支持候选计划并行采样（P2，影子对比） |
| 专用轻量档 | 三档全局 env：`chat`（默认 `qwen3.8-flash`）/ `reasoning` / `vision`；意图分类用 `_select_model_role` 三条启发式（plan 模式 → reasoning；长度阈值；流程词 ≥2）；意图分类、记忆抽取、会话摘要固定走 `chat` 档；Agent 绑定 `model_id`（`_agent_llm_override`，但**意图分类不使用 Agent 绑定**，走全局档位） | 部分 | 无按用途（classify / extract / summarize / plan / chat）独立配置模型，只认三档 env；无独立「小模型分诊」槽（`chat` 身兼默认回复与轻量任务）；路由规则硬编码；无成本/延迟感知降级 → LA-10：`Purpose → 模型` 配置表，默认映射与现状等价 |
| 路由与降级 | 仅网络重试 + 记忆/提取 fail-soft；LLM 上游失败抛 `UpstreamError`（不换模型）；`local_llm_enabled` 仅 chat 档且默认 off；模型启停由用户在模型选择器手动切换 | 缺失 | 无主 → 备 → 本地降级链；无按任务选择记录与解释；无评测指标驱动路由 → LA-10：表驱动 `ModelPolicy`（用途 × 复杂度 → 主/备模型），失败熔断降级，`decision_recorded` 记 `purpose/model/reason`，用 `llm_usage` + §6.6 指标离线调参（不线上学习、不微调） |

#### D. 本轮新增缺口汇总 → 扩展点归属

| 新发现缺口 | 归属 |
|---|---|
| 长期记忆仅任务开始召回一次；无 `memory_search` 工具 / 步间二次召回 | LA-9（P1） |
| 无 `context_manifest`（模型看到了什么不可见）；AG-2 `ContextBundle` 已建但关闭；工具 schema 无预算/裁剪 | LA-9（P1） |
| 无 `Purpose → 模型` 独立映射；无模型降级链；路由规则硬编码不可解释 | LA-10（P1~P2） |
| 工作流无步骤级角色声明（`human_review` / `model_role`）与 `fallback_tool` | 工作流模板（LA-8）调用 LA-5/LA-10 执行 |
| 系统指令无结构化字段；prompt 版本未随调用审计 | LA-5 / LA-10 附带（additive 列） |

## 14. 智能体设计模式对照（反思 / 工具使用 / 层级 / 反应式）

> 对照四种反复出现的模式：**反思**（批判性评估自身产出、持续优化）、**工具使用**（数字工具箱，与外部系统交互）、**层级**（子任务委派给专业智能体、分层负责）、**反应式**（对环境的实时反射，不依赖记忆与长思考）。

### 14.1 四种模式判定总表

| 模式 | 判定 | 核心依据 | 主要缺口 | 补法归属 |
|---|---|---|---|---|
| **反思** | **部分满足**：写后校验与澄清预判强，终稿自评/改写弱 | `core/verify.py`、`clarify_evaluator.py`、结构化输出失败重试、计划 revise ≤1 | 无终稿自评→重写回路；无统一 Reflect 节点；无面向用户的输出护栏；失败经验不回写 | LA-1/§6.3、LA-5、LA-7 |
| **工具使用** | **满足（强项）** | 34 个 `ToolSpec` + MCP 客户端 + 沙箱 + 风险审批 + 工具账本/水合 + `delegate` | 注册硬编码；MCP 默认 off；无通用用户自定义 HTTP 工具（除 MCP/手写）；工具串行调用、无按步裁剪 | LA-6、LA-9 |
| **层级** | **机制齐备，默认保守** | `delegate`（上下文隔离/预算/写作用域）、`team_plan`/`team_run`、`decompose` DAG、`comm/hub` 消息与规则引擎、`manager` 审批 | 层级深度硬限 2 层（`parent_depth_exceeded`）；`team` 默认 off；`delegate` 首版同步；角色匹配不结构化 | §13.1 升级、LA-5、LA-8 |
| **反应式** | **部分满足** | `services/wake.py` 唤醒、`vad.py`、桌宠即时反应（800ms 限速）、`proactive.py` 关怀、`comm/rule_engine.py` 零 LLM 放行、`ws_bus` 实时推送、`steer` 立即注入 | 无通用"传感器 → 条件 → 动作"零 LLM 反射层；无本地传感器（文件/剪贴板）；简单输入仍过意图 LLM | LA-4、LA-11 |

### 14.2 反思模式

**已有**：`core/verify.py` 写后校验——工具自报 `success` 不等于副作用发生，写/外部动作必须由只读探针核验（`verified / failed / unverified / blocked / skipped`），**无探针 = unverified 不计完成**（防假完成）；只读工具默认 `skipped`，探针不得再次产生副作用。`clarify_evaluator.py` 在 `plan` 后、确认前做歧义预判（必要时发问）。结构化输出解析失败重试一次并附纠正提示（`intent.py`）；`plan` 仅允许 revise 1 次；`orch_recovery` 处理失败恢复；`product_eval.py` 已定义"假完成"口径（未接线）。用户侧 `steer`、clarify 答案、审批拒绝构成外部评审信号。

**缺口**：① 校验只覆盖**写后副作用**，对最终回答无 rubric 式自评 → 必要时重写（"轻量级输出护栏 + 重写阶段"缺失）；② 无统一 `Reflect` 节点（从结果中归纳经验并回写，见 §6.3）；③ 失败/返工经验没有回写路径（§5 学习闭环未落地）；④ 无输出级安全审校（现有 guard 只管执行前权限/沙箱，不管面向用户的输出内容）。

**补法**：LA-1 终态信号 + §6.3 Reflect；可先做 shadow 版"输出自审"：仅当 `verify` 失败 / 降级意图 / 用户纠正时触发一次有预算上限的重写，记录 `decision_recorded`（LA-5）。

### 14.3 工具使用模式

**已有**：`tools/registry.py` 34 个工具（文件读写/搜索/补丁、代码符号、Office、网页搜索/抓取/浏览器、shell/code 执行、Kwey 5、DayMind 7、追问、待办、桌宠、delegate）；统一沙箱门禁与限速；高风险工具人工审批（绑定 tool/args_hash/policy_version/run_id，超时拒绝）；Docker 沙箱（丢全部 capability、限进程数）；MCP 客户端（stdio/http）；Harness Job（租约/幂等/共享 spool/未知结果不重发）；工具结果账本 + 折叠 + 按需水合；`plan_strict_tools` 限制计划外工具。

**缺口**：新工具/新 API 接入需改 `registry.py` 代码（无声明式 manifest，LA-6）；MCP 运行时默认关闭（`ag_mcp_enabled=false`）；缺少"用户自定义 HTTP API 工具"的轻量接入（除写 MCP server 外）；工具调用在 `orch_loop` 中串行，只读工具无并行；全量 schema 绑定，无按步裁剪/预算（LA-9）。

**补法**：LA-6 声明式注册 + MCP 一等公民；LA-9 schema 预算；只读工具可并行（写操作保持串行与幂等）。

### 14.4 层级模式

**已有**：`delegate`（WB-8/11/13）：父 Agent 把有界子任务派发给目录内子 Agent，**上下文隔离**（只传 prompt + 约束 + 引用，不传父历史/CoT）、预算继承校验、`shared/worktree` 写隔离与写冲突拒绝；`services/decompose.py`（Leader LLM 依 Agent 目录生成 2–4 个候选子任务 + 依赖关系，严格校验、零副作用）；`services/team_plan.py` / `team_run.py`（Leader 组 2–4 人团队：角色、预算、工具白名单、权限模式、关键成员；`ag_team_enabled=false` 时返回 `team_disabled`）；`agent_messages` 通信审计 + `comm/hub.py`（规则引擎零 LLM 快速放行，不确定才升级管理者）；`ManagerAgent` 语义审批；`supervisor` 多 Agent 调度；`agent_configs.capability_tags / capability_contract` 能力字段；`parent_task_id` 任务父子关系。

**缺口**：**层级深度硬限两层**（顶层任务 + 子任务；再往下 `parent_depth_exceeded`），做不到 CEO → 部门 → 小组三级；`team` 默认关闭、`delegate` 首版同步等待（无异步控制面）；角色匹配由 LLM 读目录自选，能力标签/契约未作为结构化前置过滤；无组织级"角色—汇报—预算"注册表；同级 Agent 间无仲裁者（由父汇总收口）。

**补法**：能力目录结构化过滤后再由 LLM 选角（§13.1 升级 + LA-5 记录候选/选择）；按用户需求开启 team/异步委派（需单独评审，成本与审计面随层级指数上升）；**不建议**放开无限层级——深度上限本身就是爆炸半径控制。

### 14.5 反应式模式

**已有**：`services/wake.py` 全局唤醒（独立进程直接读系统麦克风，"流式 ASR 结果 + 关键词模糊匹配"触发"我在，请说"，不依赖浏览器开着）；`services/vad.py` 语音活动检测；`asr.py` 流式识别；桌宠 `pet_tools` + Tauri 浮窗（情绪/气泡/移动即时反应，同用户 800ms 冷却、坐标钳制、在线直推）；`proactive.py` 久坐/喝水阈值触发 TTS 关怀、任务后回顾提醒（优先 DayMind 投递）；`ws_bus` 实时事件推送；`steer.py` 用户中途指令立即注入；`pause_gate` 安全边界；`comm/rule_engine.py`（零 LLM 放行可判定通信请求，物理上不导入 `core/llm`）；`autonomy.inbox` + `scheduler`（事件去重/租约/可用时间，但默认 off）。

**缺口**：① 任务执行主链路本质是"慢思考"——任何输入都先过意图 LLM 分类，没有可配置延迟预算的快速通道；② 无通用 ECA（事件-条件-动作）反射规则引擎面向环境事件（文件变更、剪贴板、系统状态等）；现有 `rule_engine` 只服务 Agent 通信；③ 无本地传感器接入（文件 watcher、剪贴板、屏幕等）；④ `autonomy` 事件触发默认 off，且触发后仍是完整 LLM 任务，不是即时反射。

**补法**：LA-4 感知信封把环境事件统一进来；新增 LA-11 `reflex_rules`（P2，可选）：白名单条件 + 低风险无副作用即时响应（状态展示/提醒/通知），带冷却/限频/审计，默认 off 影子先行；**任何写操作与外部调用不得走反射路径**，必须回到审批门控的慢路径。

## 15. 多智能体角色对照（规划者 / 执行者 / 批评者 / 工具使用者 / 协调者）

> 对照五种专业化角色：规划者（拆目标为步骤）、执行者（按指令完成步骤，可并行）、批评者/评估者（审准确性/清晰度/一致性/是否合乎原意，退回修改）、工具使用者/连接者（连接外部世界的桥）、协调者（调度交互、同步流程、解决冲突）。
> 关键判断：**五种角色不需要新增调度原语**——`agent_configs.role_description + system_prompt + tools/skills + 模型` 已能表达任意角色；真正缺的是**角色预设模板**与**批评者的内容评审回路**。

### 15.1 五角色判定总表

| 角色 | 判定 | 现有落点 | 主要缺口 | 补法归属 |
|---|---|---|---|---|
| **规划者** | **满足**（内建为图节点，非独立可派发角色） | `plan_node` + 计划契约；`decompose.py`（2–4 子任务 + 依赖 DAG）；`team_plan.py`（Leader 组 2–4 人团队）；`clarify` 预判 | 不能把"规划"委派给专门 Agent；执行期仅 `steer` / `revise` ≤1 次，无失败触发的自动重规划；历史成功计划不沉淀为模板 | LA-5（候选/决策记录）、LA-8（技能模板）、失败重规划纳入 LA-5 |
| **执行者** | **满足**（含并行） | `orch_loop.py` 工具循环；`delegate` 子 Agent；`team_run.py` 成员 run；`TaskScheduler`（依赖拓扑、并发 ≤4、同 Agent ≤1、成员 600s / 父 1800s） | `team` 默认 off；team 通道 `write_scope` 只留痕、worktree 不支持（`team_isolation_unsupported` 明确拒绝）；同 Agent 并发硬限 1；`delegate` 首版同步 | 保持限制；按需评审后开放；worktree 承载补齐再开 |
| **批评者 / 评估者** | **部分满足**（事实核验强，内容评审缺） | `core/verify.py` 写后探针（五态，无探针=unverified 不计完成）+ `verify_policies/probes`；`clarify_evaluator.py`；`product_eval.py` 假完成口径（未接线） | **无独立评审角色**（代码库无 critic/reviewer）：无准确性/清晰度/一致性/意图符合度的 rubric 评审与退修闭环；团队模板无评审位；`ManagerAgent` 只做通信审批 | §6.3 Reflect + §14.2 输出护栏；独立评审 Agent 用现有 `AgentConfig`（只读工具 + `role_description`）即可；新增仅"角色预设 + 模板评审位"（LA-8） |
| **工具使用者 / 连接者** | **满足** | 34 工具 + MCP 客户端 + Kwey(5)/DayMind(7) + web/browser/office/exec；每 Agent 绑定 `tools`/`skills`；沙箱门禁 + 风险审批 | 无"连接器"独立抽象（所有 Agent 平等绑工具）；接新 API 要写代码或起 MCP server（LA-6）；MCP 默认 off | LA-6（manifest + MCP 一等公民）；LA-8 角色预设可含"连接器型"（只读外部工具、不写本地） |
| **协调者** | **满足度高**（规则调度强，语义仲裁弱） | `orch_graph` 条件路由；`TaskScheduler`；`ManagerAgent` + `comm/hub.py` + `rule_engine.py`（零 LLM 放行，不确定才升级语义审批）；Java 控制面（`task_slots`、run/mandate、autonomy scheduler、Harness Job 租约）；父任务汇总（`partial` / `critical` 语义、取消级联） | 协调者是系统组件而非可配置 Agent；team 通道 `write_scope` 未执行；并行成员只有"写冲突拒绝"，无结果合并/语义冲突仲裁；成员失败不自动改派（blocked / partial / critical→error）；无派发决策记录 | 补 `decision_recorded`（LA-5）；write_scope 执行承载补齐后再开；维持"规则优先、LLM 只审批"（可靠性优势） |

### 15.2 逐角色说明

**规划者**：`orch_nodes.plan_node` 生成 `plan_steps` 并过计划契约（`plan_hash/version`、编辑、`revise` 上限 1、`plan_strict_tools` 执行期限制计划外工具）；`services/decompose.py` 由 Leader LLM 依 Agent 目录生成 2–4 个候选子任务（含 `depends_on` 依赖，严格校验、零副作用）；`services/team_plan.py` 生成 2–4 人团队草案（成员 `role`、预算、工具白名单、权限模式、`critical` 标记、依赖；`ag_team_enabled=false` 时返回 `team_disabled`）；`clarify_evaluator` 在计划后确认前评估歧义。缺口：规划是图节点固定职责，不能把"规划这一任务"派给另一个专门 Agent（Plan-as-an-Agent 缺失）；执行阶段对计划偏离只有用户 `steer` 与一次 `revise`，工具失败后的**自动重规划**未做；成功计划不沉淀为可复用模板（与 §6.5 技能草案衔接）。

**执行者**：`orch_loop.py` 以原生 tool calling 跑 ReAct 循环；`delegate_tool.py` 把有界子任务交给指定子 Agent（同步、上下文隔离、预算继承、`shared/worktree` 写隔离）；`team_run.py` 复用 `TaskScheduler` 做依赖拓扑与并发（`asyncio.gather` 并行、总并发 ≤4、同 Agent 并发 ≤1、单成员 600s、父 1800s），成员终态经 Java 内部幂等端点触发并回读，父任务只汇总（`work_reports`）；非 critical 成员失败 → 父 `done` + `partial`，critical 失败 → 父 `error`，不自动重试、不伪造 done；父 `stop` 级联取消成员。缺口：团队通道 `isolation=worktree` 明确拒绝（无承载字段），`write_scope` 只留痕不执行；同 Agent 多成员串行（并发=1）。

**批评者 / 评估者**：现有"评审"是**确定性校验**而非内容审校。`verify.py` 核验写/外部动作是否真的发生（只读探针；无探针 = `unverified` 不计完成；只读工具 `skipped`；探针不得再产生副作用）；`verify_policies.py` / `verify_probes.py` 定义按工具的核验策略；`clarify_evaluator.py` 评的是输入歧义，不是产出质量；`product_eval.py` 定义完成率/返工率/假完成等口径但无调用方。缺口：没有 critic 角色或角色预设；没有"评审 → 打回 → 重写"的退修回路；没有对准确性/清晰度/一致性/原意符合度的 rubric 评审；团队模板无评审成员位。

**工具使用者 / 连接者**：工具箱与互操作已在 §14.3 说明；多 Agent 场景下每个 Agent 的可用工具由 `agent_configs.tools` 与 `plan_strict_tools`/成员 `tool_allowlist` 收窄；工具结果进账本，可折叠、可按需回读。缺口：无"连接器"角色抽象与外部 API 轻量接入（依赖手写工具或 MCP）。

**协调者**：系统里"协调"分三层——任务内 `orch_graph` 条件路由；多 Agent 的 `TaskScheduler`（`next_batch` 依赖拓扑、并发槽、超时、`blocked` 传播、`is_finished/has_failure`）与 `ManagerAgent` + `comm/hub.py`（8 步通信：规则引擎零 LLM 直放，语义不确定才升级管理者审批，按需回写共享记忆）；跨进程 Java 控制面（`task_slots`、`task_runs`、`task_mandates`、autonomy scheduler、Harness Job 租约）保证并发与状态权威。缺口：协调是系统组件而非可配置 Agent；并行成员间的结果合并只到父任务摘要与 `partial` 语义，**无冲突合并/仲裁策略**（写冲突在 delegate 直接拒绝、在 team 通道未执行 `write_scope`）；失败成员不改派；无派发/仲裁决策记录。

### 15.3 落地建议（复用现有原语，不新增调度层）

1. **角色预设（P1，挂在 §6.5 技能草案/`skills` 同侧）**：为五种角色提供内置 `role_description + system_prompt 模板 + 建议工具集 + 建议 model purpose`；用户可另存为自定义 Agent。映射到现有 `agent_configs` 字段，零新表（若预置为用户资产则复用 `skills`/`team_templates` 的种子数据）。
2. **批评者回路（P1，与 §14.2 合并实施）**：先落地确定性 `verify` 的覆盖扩展（哪些工具必须配探针）；再做 shadow 版"评审 Agent"（只读工具 + rubric 输出 `pass/revise + 原因`），仅当 `verify` 失败 / 意图降级 / 用户纠正时触发，`revise` 最多 1 次、预算封顶，记录 `decision_recorded`。
3. **协调者补口（P2）**：`write_scope` 执行承载 + 成员失败改派（仍受并发/预算上限）；冲突仲裁先"拒绝并上报"而非自动合并（与现有 fail-closed 一致）；决策记录走 LA-5。

## 16. 趋势与治理对照（持久记忆 / 多模态 / 人工参与 / 通信协议 / 伦理）

> 对照四个趋势：持久记忆代理、多模态代理、人工参与系统、代理通信协议；以及配套治理要求：对齐性、责任归属、透明度（审计日志、可解释性、人工监督）。

### 16.1 判定总表

| 趋势 / 议题 | 判定 | 现有落点（证据） | 主要缺口 | 补法归属 |
|---|---|---|---|---|
| **持久记忆代理** | **基础满足，长期适应未闭环** | `agent_memories` / `global_memories` + Chroma；任务尾 LLM 抽取、任务头召回；共享记忆 `pending` 审核；`version/confidence/verified/valid_until/acl`；短期 Redis（30 分钟）；`session_context_summaries`；checkpoint | 无结果→效用反馈校准（`verified` 无自动写入）；召回只在任务开始一次；无 Reflect 经验沉淀（§2 全部缺口） | §5–§9（LA-1~LA-3）、LA-9 按需召回 |
| **多模态代理** | **部分满足（语音强，视觉预留未接通）** | 文本全链路；语音：ASR 双通道（DashScope 流式 + 本地 SenseVoice）、TTS（`qwen-audio-3.1-tts-flash` + 本地 provider）、`vad.py`、`wake.py` 系统麦克风唤醒；桌宠情绪/气泡；文件：docx/xlsx 读取、图片作为产物预览 | **视觉只有配置预留**：`ModelRole=vision`、`models.supports_vision`、`_agent_llm_override` 守卫均存在，但全仓没有 `build_chat_model("vision")` 调用，图片附件不会进入 LLM；无图像生成/视频/屏幕理解；音频输入仅语音对话场景 | LA-12（P2，可选）：图片附件在 `supports_vision=true` 时走 vision 档，内容按不可信资料隔离，附件引用入审计 |
| **人工参与系统** | **满足（强项）** | 工具权限审批（绑定 `tool/args_hash/policy_version/run_id`，超时按拒绝）；计划会签（approve/edit/reject/revise）；`clarify` 追问；`steer` 中途改向；`permission_mode`（read_only/workspace_write/auto/danger_full_access，team 成员取 `min(父, 成员)`）；pause/resume；审批 UI；事件审计 + 执行树 | 只覆盖**执行前工具许可**（shell/code 等），无输出内容人审；无按风险等级的"步骤必须人工复核"；无多级/双人复核；无"人工接管某一步"界面（除 pause/steer/clarify）；高风险场景（医疗/金融）无专属治理模板 | 步骤级 `human_review`（§13.5-B，技能模板 LA-8）；输出审校并入 §14.2 / §6.3；高风险模板默认开启 |
| **代理通信协议** | **内部强、对外弱** | `contracts/` 唯一真源（OpenAPI ×3、WS events、canonical 71 事件；`contracts/mqtt/topics.md` 仅文档预留）；`task_events` 只追加 + `stream_seq` + `event_id` 幂等；`agent_messages` + `comm/hub.py` 8 步 + `comm_permissions` + 工作区隔离；MCP **客户端**（stdio/http）；内部接口 `X-Internal-Key` | 无对外 Agent-to-Agent 标准（无 Agent Card / 发现 / 跨组织身份与委托令牌）；MCP 只做 client，**不作为 MCP server 暴露自身能力**；`ag_mcp_enabled` 默认 off；MQTT 未落地；无第三方 Agent 注册/发现目录 | LA-8（P2）：Webhook/WS 订阅与 MQTT 落地、可选 MCP server 模式（白名单工具/知识）；A2A 标准跟进评估，不先引入第二套运行时 |
| **伦理：透明度 / 可解释性** | **部分满足** | 执行树 L0–L4 展示计划/思考摘要/工具调用；事件溯源；`work_reports` 证据链；前端不猜状态；工具账本与审批留痕 | 过程透明但**决策不可解释**：为何选此计划/工具/模型无记录（无 `decision_recorded`）；无 `context_manifest`（模型看到了什么）；无 AI 生成内容标识 | LA-5、LA-9；生成标识随治理补齐（P2） |
| **伦理：审计日志** | **基本满足** | `task_events`（只追加、`actor/user_id/agent_id/run_id` 归属）、`tool_result_events`、`conversation_logs`（含 tool_name/input/output 元数据）、`llm_usage`（含 `prefix_hash`）、工具账本；`EventExportService` JSONL 离线导出能力 | 无保留期限/归档/删除策略（保留期已定 90 天，见 D11；清理作业未实现）；导出未经 HTTP 暴露（仅服务骨架）；无合规报告/审计策略视图；prompt 模板版本未入审计 | LA-5/LA-9 附带 `prompt_id/version`；P2 运维项：保留期 + 导出端点 |
| **伦理：责任归属** | **部分满足** | 每个任务/运行/事件带 `user_id/agent_id/run_id`、`actor` 枚举；审批绑定参数哈希与策略版本；预算归属到任务；`task_runs.host` | 无"责任主体/使用条款"声明；无 AI 参与度标注；无高风险场景治理模板与滥用举报通道 | 治理文档（P2），不属代码学习范畴 |
| **伦理：对齐与人工监督** | **基本满足** | fail-closed 审批与超时拒绝；Docker 沙箱；密钥只读环境变量；日志脱敏；记忆 ACL/审核/软删；新能力默认关闭或 shadow；默认权限模式收紧 | 同上：无输出内容审校；风险分级策略可配置度低；对抗/红队用例流程未建（autoagent Phase 3 AA-21 规划中） | 沿用现有安全面；AA-21 纳入评测（§6.6） |

### 16.2 要点补充

- **持久记忆**：这是本文件的主线，趋势判定与 §2 现状基线一致——"跨会话保留"已有，"长期适应"待 §5–§9 落地。
- **多模态**：语音已端到端（识别→对话→合成，另有独立唤醒进程兜底浏览器关闭场景）；视觉是**只差最后一根线**：模型能力字段、角色档位、Agent 级守卫（`_agent_llm_override`：模型未声明 `supports_vision` 时不覆盖，宁可回落全局 vision 模型）都已写好，但没有调用点把图片送进 LLM；图片目前仅作为产出文件被预览/归档（`.png/.jpg/.jpeg/.gif/.webp` 类型映射在 `orchestrator.py`）。按 LA-12 接线时保持"内容视为不可信资料 + 门控双保险"，不扩大权限。
- **人工参与**：审批/会签/澄清/steer/pause 五类人工节点已全，且审批是"参数哈希 + 策略版本 + run_id"绑定、超时拒绝，属高标准；缺口集中在**步骤级角色声明**与**输出内容审校**，不建议提高审批覆盖面（会触发审批疲劳，DESIGN.md 已有取舍说明）。
- **通信协议**：内部实际上已有"事件协议 + 消息协议 + 契约真源"三件套，是 Verbot 的强项；对外互操作目前只有"作为 MCP 客户端消费外部工具"一个方向。若要接入多 Agent 生态，最小增量是**把自身暴露为 MCP server（白名单工具/只读知识）+ 事件订阅/投递**，而不是一步到 A2A 全协议。
- **伦理三件套**：审计日志与人工监督已达"基本满足"，透明度是"过程可见但决策不可解释"，责任归属偏文档治理。建议与设计主线绑定：`decision_recorded`（LA-5）与 `context_manifest`（LA-9）同时就是可解释性设施，不另起一套。

### 16.3 落地建议（按性价比）

1. **P0/P1**：LA-1 反馈闭环 + LA-5 `decision_recorded` + LA-9 `context_manifest`——同时补齐"长期适应""可解释性"两项趋势/治理缺口。
2. **P1**：步骤级 `human_review` 字段（技能/工作流模板）+ 输出评审 shadow（§14.2）。
3. **P2（可选）**：LA-12 视觉接线；MCP server 模式 / Webhook / MQTT 落地；A2A 只做评估不先引入。
4. **P2 治理项**：审计保留期与导出 API（现状 `EventExportService` 仅离线）、AI 生成标识、责任主体/风险模板声明。

## 17. 决策记录（2026-12-20 已拍板）

| 编号 | 议题 | 决策 | 落地口径 |
|---|---|---|---|
| D1 | 显式评价入口 | **P1 再加** | LA-1 先靠隐式信号；P1 阶段在任务完成处加轻量「有用 / 没用」入口（并入 LA-11 前端展示批次） |
| D2 | `verify` 缺失时正反馈口径 | **不结算正反馈** | 仅 `verify` 通过才计 `task_verified_success`，不按终态弱结算（§5.1） |
| D3 | 私有 lesson 审核 | **沿用私有直写** | `source=ai_reflect` 直写 `agent_memories`，提供批量清理入口；共享记忆仍必须 `pending` 审核（§6.3） |
| D4 | 效用权重 / 半衰期 | **照默认** | δ 权重表、90 天半衰期、`λ_util=0.25`；影子期 ≥7 天后用数据校准再冻结（§6.2） |
| D5 | LA-1 首轮范围 | **私有 + 共享完整闭环** | LA-01~LA-06 全做，含 LA-05 共享回调与审计幂等，不留半截 |
| D6 | 可选 P2 扩展点 | **全部延后** | LA-11（reflex_rules）、LA-12（视觉接线）、`memory_relations` 不进首批，保留在扩展点目录 |
| D7 | 多 Agent 硬限制 | **保持现状** | team 总并发 ≤4、同 Agent 并发 ≤1、`delegate` 层级两层（顶层 + 子任务）、team 通道不用 worktree |
| D8 | 分组（原「工作区分组」） | **分组即现有项目；多文件夹均可写；先入文档再实现** | 复用 `projects` / `sessions.project_id` / 左栏项目树，不新增层级不改名；一个分组可关联多个文件夹（均可写，主文件夹为产物优先落盘处），并用于参考资料读取；**编辑分组按钮放在左侧栏项目树每个项目行右侧**；更换文件夹弹窗二选一（仅新会话 / 迁移进行中会话）；完整规格见 §18（LA-13） |
| D9 | 对外互操作路线 | **MCP server 优先** | MCP server 模式（白名单工具 / 只读知识）+ Webhook/WS 订阅 + MQTT 预留落地；A2A 标准只评估不引入 |
| D10 | 演示基线 | **不纳入** | `VERBOT_DEMO_BASELINE` 不动；新能力默认关闭 / shadow，门禁通过再逐项议 |
| D11 | 审计保留期 | **90 天** | `task_events` / `tool_result_events` 等审计数据保留 90 天；先定策略，P2 随导出端点与清理作业实现 |

> 以上均为用户 2026-12-20 确认。后续阶段门禁不通过时回到对应条目复议，不隐式变更。

## 18. 分组功能规格（D8 落地细化 · 2026-12-20 确认）

> 对应决策 D8 / 扩展点 LA-13。状态：**规格已入文档，确认后再实现**。

### 18.1 产品定义（已拍板）

- **分组 = 现有左侧栏「项目」**（`projects` 表）：不新增层级、不改名，复用 `sessions.project_id` 与左栏 `ProjectTree.vue`。
- 四种用途：
  1. **整理任务列表**：会话/任务挂在分组（项目）下，按分组折叠展开、计数、置顶、归档（已有能力）。
  2. **关联电脑上的文件夹**：一个分组维护一个**文件夹集合，全部可写**（用户拍板）；主文件夹（primary）作为产物优先落盘目录。
  3. **参考已有资料**：该分组下任务可读取集合内文件（现有文件工具 + 路径白名单）；资料类内容按不可信数据处理。
  4. **产物优先保存到关联文件夹**：生成产物默认优先写入主文件夹；`outputs` 仍登记实际 `file_path` / `source_tool` / `run_id`。
- **编辑入口**：左侧栏工作区项目树**每个项目行右侧**放独立「编辑分组」按钮（铅笔图标，`title`/`aria-label="编辑分组"`）；点击打开「编辑分组」弹窗（名称 + 文件夹集合 + 主文件夹选择）。原 `⋯` 菜单保留置顶 / 创建新任务 / 在资源管理器打开 / 归档 / 删除，菜单里的「编辑项目」改为打开同一弹窗。系统项目「未归档」(`is_inbox=1`) 不可编辑（沿用现状）。
- **换文件夹的两种生效方式（弹窗二选一）**：仅对之后新建的会话生效 / 同时迁移该分组下「进行中会话」。

### 18.2 与现状的差距（代码实测）

| 面 | 现状 | 缺口 |
|---|---|---|
| 数据 | `projects.workspace_path` 单文件夹；`PATCH /api/v1/projects/{id}` 只支持 `name/pinned/archived`（`ProjectUpdateRequest`、`ProjectServiceImpl.update`） | 创建后不能换文件夹、不支持多文件夹 |
| 会话 | `sessions.project_id` 挂项目；`sessions.workspace_path` 创建后**不可变**（`Session` 不变式）；任务执行只带单个 `workspace_path` | 会话需继承文件夹集合；「迁移进行中会话」需受控例外 |
| 工具 | `file_write` 允许根 = `[sandbox_output_path, workspace_path]`；`sandbox_guard` 根 = 输出目录 + 单个 workspace | 需按分组多根展开（均可写） |
| 资料参考 | 文件工具在白名单根内可读；`ag_context_enabled=false` 默认关闭自动上下文注入 | 提示/计划注入分组文件夹清单；自动注入走 LA-9 gate |
| UI | `ProjectTree.vue` 每行右侧只有 `⋯` 菜单按钮（`pt__more`）；「编辑项目」菜单项 → 仅改名 `ElMessageBox` | 行右侧加独立编辑按钮；新建/编辑共用表单弹窗（多文件夹 + 主文件夹） |

### 18.3 数据模型（提案，additive）

```sql
-- database/migrations/2026-12-21_project_folders.sql（提案，未执行）
ALTER TABLE projects
  ADD COLUMN folders JSON DEFAULT NULL
    COMMENT '关联文件夹集合：[{"path":"C:/...","primary":true},...]；NULL=旧数据按 workspace_path 视为唯一主文件夹',
  ADD COLUMN folders_version INT NOT NULL DEFAULT 0
    COMMENT '文件夹集合版本；每次变更 +1（迁移审计）';
ALTER TABLE sessions
  ADD COLUMN extra_workspace_paths JSON DEFAULT NULL
    COMMENT '会话创建/迁移时继承的非主文件夹快照；NULL=无';
```

不变式：主文件夹恰好 1 个（`workspace_path` 继续镜像主文件夹，兼容旧代码与契约）；不允许重复路径；集合非空；文件夹数上限默认 `8`（配置项）；每个路径必须是绝对本地目录、存在、过 `WorkspacePathResolver` 与现有允许根/敏感目录校验；`folders=NULL` 的存量项目等价 `[{"path": workspace_path, "primary": true}]`。

### 18.4 行为设计

- **编辑分组弹窗**：名称 + 文件夹列表（经 `WorkspacePicker` 逐个添加、可移除、单选“主文件夹”，至少保留 1 个）。只有文件夹集合变化时才弹出/要求选择 `apply_to`：`new_sessions_only`（默认）或 `active_sessions`。
- **`PATCH /api/v1/projects/{id}` 扩展**：新增 `folders`（数组，元素 `{path, primary}`）与 `apply_to`（当 `folders` 变更时必填）。同一事务：校验全部路径 → 更新 `projects.folders`、`folders_version+1`、主文件夹镜像到 `workspace_path` → 若 `active_sessions`，把该分组下**进行中会话**（最新任务状态属于 `planning / executing / waiting_input / retrying`）的 `workspace_path` 与 `extra_workspace_paths` 更新为新集合；终态/空闲会话不动。**需在 `doc/架构决策记录.md` 增记「会话 workspace_path 不可变」的受控例外（仅此路径 + 审计）**。
- **执行期（Python）**：执行请求 / `AgentConfig` 增 `workspace_paths: list[str]`（缺省回退为 `[workspace_path]`，向后兼容）。`sandbox_guard` 根、`normalize_agent_path`、`file_write`、Office 工具允许根扩展为 `[sandbox_output_path] + 分组全部文件夹`；每个根内仍严格执行路径包含、敏感文件/目录排除、符号链接拒绝。
- **参考已有资料**：系统提示/计划注入分组文件夹清单，注明“可读取参考，产物优先写入主文件夹”；`ag_context` 开启后 `collect_context` 可按多个根建索引（LA-9 gate）。不预读整目录，读取由工具按需发生，受预算约束。
- **产物优先落盘**：任务/计划未显式指定路径时，`file_write` / `office_*_write` 默认根 = **主文件夹**（任务权限允许写时）；主文件夹不可写或任务为只读模式时回落 `sandbox_output_path`；`outputs` 照常登记实际绝对路径与来源。
- **写冲突与审批**：多文件夹均可写，不新增自动合并/协调（保持现有审批、沙箱与审计兜底）；`delegate`/team 的 `write_scope` 仍相对主文件夹解析，写入非主文件夹需显式带根标识（实现时限制/校验，P2 再议相对路径语义）。
- **安全与审计**：文件夹只能从允许根经选择器/后端校验加入；变更文件夹写审计记录（项目 + 操作者 + 前后集合版本，不写文件内容）；删除分组不删除本地文件（沿用现状）。

### 18.5 契约与文件变更清单

| 位置 | 变更 |
|---|---|
| `contracts/openapi/java-api.yaml` | `ProjectItem` 增 `folders[{path, primary}]`、`folders_version`；`ProjectUpdateRequest` 增 `folders`、`apply_to`（`new_sessions_only | active_sessions`） |
| Java `project/*` | `Project` 实体/映射/服务/控制器：多文件夹校验、镜像、`apply_to` 事务、审计；`Session` 批量更新 `extra_workspace_paths`/`workspace_path` |
| Python `schemas/internal.py`、`core/orchestrator.py` | 执行载荷 `workspace_paths`（缺省回退单路径）；提示词注入分组文件夹清单与产物优先规则 |
| Python `tools/file_tools.py`、`tools/office_tools.py`、`safety/sandbox_guard.py` | 多根白名单与默认根（主文件夹优先） |
| `frontend/src/components/shell/ProjectTree.vue` | 项目行右侧新增独立编辑按钮 `pt__edit`（铅笔图标）；菜单「编辑项目」改开同一弹窗 |
| `frontend/src/components/shell/CreateProjectDialog.vue` → 复用为 `ProjectFormDialog.vue` | 新建/编辑双模式：名称 + 多文件夹列表 + 主文件夹单选 + 换文件夹时的二选一提示 |
| `frontend/src/api/projects.ts`、`stores/project.ts` | 类型与更新接口字段对齐契约 |

### 18.6 验收口径

- 创建 2 文件夹分组 → 新会话继承两路径；任务可读第二文件夹文件（被拒路径除外）；未指定路径产物落主文件夹，`outputs.file_path` 命中主文件夹。
- 行右侧编辑按钮（鼠标与键盘可达、双主题）打开弹窗：仅改名不弹二选一；改文件夹必弹；选「仅新会话」时旧会话根不变，选「迁移进行中会话」时进行中会话下一轮使用新根、终态会话不变。
- 非法输入（不存在路径 / 不在允许根 / 重复 / 超上限 / 编辑未归档）返回明确错误；多根写入无越界（`..`、符号链接、敏感文件仍拒绝）；文件夹变更留审计。
- 存量项目（`folders=NULL`）与新项目单文件夹行为与现网一致，34 工具不回归。

### 18.7 实现默认值（无需再决策）

- 文件夹上限：默认 `8`（配置项可调）；主文件夹变更时同步镜像 `projects.workspace_path`；「进行中会话」定义 = 最新任务状态属于 `planning/executing/waiting_input/retrying`；多文件夹写冲突不自动合并。

## 19. 实现交接手册（给新智能体的工程执行规范）

> 读者：首次接触本仓库、没有历史对话记忆的实现智能体。读完本节即可独立按 LA 卡施工。
> 本节是**约束性施工说明**；与 §1–§18 冲突时以 §17 决策记录为准；与 `doc/架构决策记录.md`、`contracts/`、`database/schema.sql` 冲突时**以 L1 活文档为准**并回报冲突，不擅自裁决。

### 19.1 开工前必读与效力规则

1. **阅读顺序**：
   `README.md`（重点 §五 技术栈、§九 契约与文档、§十 协作约定）→ `doc/架构决策记录.md`（最高效力）→ `doc/文档索引与效力等级.md`（效力分级）→ `contracts/events/canonical-events.yaml` 与对应 OpenAPI → `database/schema.sql` + `database/migrations/` → `docs/capability-status.md` → 本文件（重点 §3 原则、§5–§9 学习闭环、§17 决策、§18 分组、§19 本节）。
2. **文档效力**：只依据 L1 活文档 + 本设计（L2 级）编码；`doc/电子规划/_L3归档_md/` 等历史归档文档**无效力**，其表名/接口/选型不得复活。`README.md` 技术栈表里"混合检索 FTS/向量/图谱 RRF"是外部 Kwey 的能力，不是 Verbot 记忆层（实测 `app/services/vector_store.py` 只有纯向量 `query_similar`）。
3. **改动顺序铁律**：契约先行 —— 先改 `contracts/`（OpenAPI/YAML 事件/WS），再改 Java / Python / 前端；改表结构必须同步 `database/schema.sql` 并在 `database/migrations/` 新增增量脚本 + 同名 `_rollback.sql`（根目录只允许 `schema.sql`、`seed.sql`，见 README §十）。
4. **不要做**：不提交 `.env`/密钥/`output/`/`ai-python/data/`/`.workbuddy/`；不在共享/生产库执行未评审迁移（只给脚本 + 回滚）；不跳过、不删除、不弱化既有测试与门禁（`frontend/tests/react-boundary.spec.ts`、pytest 标记、Java 契约对拍测试等）；不为"跑通"绕过权限/审批/沙箱。
5. **范围纪律**：只做任务卡列出的改动；发现文档与代码不一致、缺少依赖、需要新增决策时——**停下并在交付说明里列出冲突/选项**，不要私自扩大或缩小范围。

### 19.2 术语与数据对象速查

| 术语 | 含义 / 落点 |
|---|---|
| session（会话） | `sessions` 表，左侧栏一条对话；`session.project_id` 挂项目；`workspace_path` 创建后不可变（§18 引入受控例外） |
| project（项目 = 分组） | `projects` 表，即用户说的「分组」，一个本地文件夹工作区（§18 起支持多文件夹集合）；`is_inbox=1` 为系统「未归档」项目，不可删/不可编辑 |
| task / task_run | `tasks` 是一次任务；`task_runs` 是一次执行实例（`run_id`/`attempt_no`/`state`）；任务事件只追加到 `task_events` |
| mandate | `task_mandates` 授权上下文（工具白名单/权限模式/预算等，随 run 下发） |
| AgentConfig | `agent_configs`：`role_description`/`system_prompt`/`tools`/`skills`/`model_id`/`workspace_path` 等，进程内 schema `app/schemas/internal.py::AgentConfig` |
| 记忆 | 私有长期 `agent_memories`（Python 可直写）、共享长期 `global_memories`（**只有 Java 写**，AI 抽取行 `review_status=pending` 须审核）、短期 Redis `session:agent:{uid}:{aid}`（30 分钟）、向量索引 `memory_vectors`（Python 可直写）+ ChromaDB 本体 |
| 事件 | `task_events`（canonical，只会追加；`event_id = evt-sha256(producer|event_type|semantic_key)[:32]`，`semantic_key` 必须跨重试稳定，禁止随机数/时间戳）；Python 语义事件白名单在 `app/services/semantic_events.py::PYTHON_EVENT_SPECS`，Java 对拍在 `backend-java/.../event/service/EventRegistry.java` |
| 回调 | Python→Java 走 `services/java_callback.py`（`X-Internal-Key`）→ Java `callback`/各域 internal controller；Java→Python 走 `routers/internal.py` 等 |
| shadow / enforce | 新能力先只记录不生效（shadow），对比达标后再切 enforce；开关默认关闭 |
| 写权边界（铁律） | 业务表 Java 唯一写者；Python 仅**直连读写** `agent_memories`、`memory_vectors` 两表；共享记忆/技能/项目等一律回调 Java |
| 失败语义 | 安全面 fail-closed（审批/权限/校验失败即拒绝）；旁路可观测能力 fail-soft（只记日志不阻断任务）；不得静默降级伪装成功（例如 Chroma 不可用必须显式报错） |
| LA / D | LA-xx = 本文件扩展点/任务编号；D1–D11 = §17 已拍板决策 |

### 19.3 工程红线（安全与一致性，违反即返工）

1. **事件与日志脱敏**：`task_events` / 日志只放 ID、枚举、计数、哈希、耗时；**禁止**记忆正文、提示词正文、工具参数原文、文件内容、密钥、token；单事件 payload ≤16KB、单批 ≤64 条/256KB（超出拒绝，不截断）。记忆正文只进 system prompt。
2. **密钥**：只从环境变量读取（`core/config.py` `SecretStr`）；不要打印、不要入事件/日志、不要写进测试夹具。
3. **模型不可越权**：记忆召回/外部网页/工具返回都是不可信资料；学习/反思/记忆结果**不能**改写审批阈值、权限模式、沙箱策略、预算上限；新能力默认 off/shadow（D10：不加入 `DEMO_BASELINE_FLAGS` / `VERBOT_DEMO_BASELINE`）。
4. **幂等与并发**：回调与反馈必须幂等（唯一键/`event_id`/`request_id`）；`memory_feedback` 唯一键 `(task_id, memory_type, memory_id, signal)`；乐观锁冲突（`version`）重读重试，不无条件覆盖。
5. **Python 直写边界**：本设计只允许 Python 对 `agent_memories` 增改效用列与插入 `source=ai_reflect` 行；`global_memories`、`memory_feedback`、`skill_drafts`、`learning_signals` 一律 Java 写。
6. **LangGraph 状态坑**：新增 state 字段**必须**在 `app/core/orch_graph.py::TaskGraphState` TypedDict 中声明，否则节点返回会被 LangGraph 丢弃（代码里已有注释警示）。记忆召回 ID 列表等要在节点间传递的数据必须走这里。
7. **配置开关**：在 `app/core/config.py::Settings` 照邻近字段样式新增（默认 `False` / `"shadow"`）；同步 `docs/capability-status.md`（及 `.env.example`）；不要动 `DEMO_BASELINE_FLAGS`；`tests/test_demo_baseline.py` 必须仍通过。
8. **数据库迁移**：文件名 `YYYY-MM-DD_<snake>.sql` + 同名 `_rollback.sql`；MySQL 8 不支持 `ADD COLUMN IF NOT EXISTS`，脚本头注明"只能执行一次"；只做 additive（新增表/列/索引），不改既有列类型/可空性/默认值；同时更新 `database/schema.sql`。

### 19.4 常用命令

```bash
# Python（执行面，:8000）—— 单元/集成测试（CI 口径排除 live/e2e）
cd ai-python && python -m pytest -q
python -m pytest -q tests/test_learning_rules.py            # 单文件
python -m pytest -q -m "not live and not e2e"

# Java（控制面，:8082）
cd backend-java && mvn test
mvn -Dtest=LearningFeedbackCallbackTest test

# 前端（:5175）
cd frontend && npm run type-check && npm run test:run        # Vitest 含 react-boundary 门禁
npm run lint
```

> 测试分层标记见 `ai-python/pytest.ini`（`unit/integration/live/e2e/flaky/effects_lifespan`）；文档里的数量（包数/表数/工具数/测试数）以命令实测为准，不照抄。

### 19.5 首轮任务包 LA-1（LA-01 ~ LA-06）文件级施工单

> 目标：私有 + 共享记忆反馈闭环（D2 不结算缺失 verify；D4 照默认参数；D5 完整闭环）。所有开关默认关闭 → 零行为变化。

**LA-01 契约冻结**

- `contracts/events/canonical-events.yaml` 新增（`events:` 列表内）：

```yaml
  - name: memory_feedback_applied
    producer: python
    critical: false
    status: planned            # 实现完成后改 implemented
    semantic_key: "memory_feedback:{task_id}:{run_id}:{signal}"
    payload_required: [signal, private_count, shared_count, applied_private, applied_shared]
    sensitivity: public
```

- `ai-python/app/services/semantic_events.py` 的 `PYTHON_EVENT_SPECS` 增 `memory_feedback_applied` 的 `EventSpec(..., False, ("signal","private_count","shared_count","applied_private","applied_shared"))`；`test_wb3d_semantic_events.py` 的登记断言一并覆盖。
- `backend-java/src/main/java/com/verbot/event/service/EventRegistry.java` 增同名 `EventSpec`（与 YAML 对拍测试通过）。
- `contracts/openapi/java-api.yaml` 新增内部端点（`X-Internal-Key`）：

```yaml
POST /api/v1/callback/learning/feedback
# 请求体
{ "task_id": 123, "run_id": "uuid-or-empty", "agent_id": 7,
  "signal": "task_reused_success",          # §5.1 枚举
  "items": [ { "memory_type": "agent_memory", "memory_id": 55, "delta": 0.08 } ] }
# data 响应
{ "applied": 1, "rejected": [ { "memory_id": 0, "reason_code": "NOT_APPROVED" } ] }
```

- 校验：`signal` 枚举白名单；`items[].delta ∈ [-0.3, 0.3]`；任务/记忆归属当前用户；共享记忆必须 `review_status='approved'` 且未删除；未知/越权/超限按项拒绝并给 `reason_code`，不整批静默丢弃。Java 实现放 `com.verbot.callback.controller`（或新建 `learning` 包 controller，需同步注册路径），沿用 `CallbackController` 的鉴权与 `ApiResponse` 包装。

**LA-02 迁移**（`database/migrations/2026-12-20_learning_memory_utility.sql` + `_rollback.sql`，并同步 `database/schema.sql`）

- 内容见 §6.1（`agent_memories` / `global_memories` 各加 5 列 + 新表 `memory_feedback`）。旧行默认 `utility_score=0.500`，不迁移历史数据。回滚：`DROP TABLE memory_feedback; ALTER TABLE ... DROP COLUMN ...`（逐列）。

**LA-03 纯函数规则模块**（新文件 `ai-python/app/core/learning_rules.py`，零 IO / 零 LLM / 零随机）

```python
SIGNAL_DELTA: dict[str, float]                  # §5.1 权重表，常量
def clamp_utility(value: float) -> float        # [0.05, 0.95]
def apply_decay(utility: float, days: float) -> float   # 0.5 + (u-0.5)*0.5**(days/90)
def apply_feedback(utility: float, confirm: int, contradict: int, signal: str, *, days_since: float = 0.0) -> dict
    # 返回 {"utility": ..., "confirm_count": ..., "contradict_count": ..., "verified": bool, "confidence": "high|medium|low"}
def decide_terminal_signal(*, task_status: str, budget_exceeded: bool, verify_passed: bool | None,
                           retried: bool, user_corrected: bool, user_stopped: bool, verify_missing: bool) -> str | None
def rank_candidates(candidates: list[dict], *, lambda_util: float = 0.25) -> list[dict]   # 见 §6.2
```

- 单测 `ai-python/tests/test_learning_rules.py`：表驱动覆盖 §5.1 全部信号、上下夹紧、90 天半衰期、`verified`（确认 ≥2 且 > 反证）、`confidence` 降档、**D2 口径**（verify 缺失 → 不返回 `task_verified_success`）、确定性（同输入同输出）。

**LA-04 终态信号采集与私有效用回写**（`app/core/learning.py` 新 + `app/core/orch_nodes.py` 接线）

- 接线点：任务终态处（`persist_node` 分支 / `_extract_long_term_memories` 邻近的终态钩子）；调用前先在 `_recall_memories_for_task` 把本次召回记忆的 `(memory_type, memory_id)` 列表写进 state 新字段 `memory_recall_ids`（同时写 `memory_recall_counts`），**并在 `TaskGraphState` 声明该字段**（§19.3 第 6 条）。
- 采集判定：终态 `done/error/cancelled/waiting_input`；`budget_exceeded=1` 不算正反馈；`verify_missing` 时 `decide_terminal_signal` 不产出 `task_verified_success`；用户纠正（`steer`/纠偏）→ `user_correction`；用户停止 → `user_stop`；重试后成功 → `retry_after_failure`。
- 私有：更新 `agent_memories` 的 `utility_score/use_count/last_used_at/confirm_count/contradict_count/verified/confidence`（按 `version` 乐观锁重试，失败 fail-soft）；共享：只把 `items` 发 Java 回调（`java_callback` 新方法 `report_learning_feedback`），不直写 `global_memories`。
- 开关 `learning_feedback_enabled`（默认 false，加进 `Settings` + `capability-status.md`）；关闭时零调用零事件；开启后按信号发 `memory_feedback_applied`（仅枚举/计数）；单任务最多结算 `K=5` 条。

**LA-05 Java 共享反馈与审计**

- `learning` 包新增 controller / service / entity / mapper（或并入 `memory` 包，二选一但需在交付说明写明）：事务内校验 → 写 `memory_feedback`（唯一键去重，重复直接返回成功不重复应用）→ 对 `global_memory` 应用 `delta`（同公式：`clamp`，计数+1，`verified`/`confidence` 同步，`version+1`）→ 返回 `applied/rejected`。
- 测试 `backend-java/src/test/java/com/verbot/.../LearningFeedbackCallbackTest.java`：未审核/已删除共享记忆拒绝；越权 task/user 拒绝；`|delta|>0.3` 拒绝；重复请求幂等；`memory_feedback` 行写入正确；`global_memories` 字段/版本更新正确。

**LA-06 召回排序接入（shadow 默认）**

- `app/core/memory.py` 新增内部排序入口（或新文件 `app/core/memory_ranking.py` 调 `learning_rules.rank_candidates`）；`search_agent_memories` / `search_global_memories` 增加可选 `ranking_variant` 参数，默认 `baseline` 保持旧行为。
- 变体分桶 `sliding = sha256(str(task_id)) % 100`；`memory_utility_rerank_mode`（`off|shadow|enforce`，默认 `shadow`）：`shadow` 时仅记录对比结果、注入仍用 baseline；`enforce` 真生效。
- `memory_recalled` 事件加可选 `ranking_variant`；不改已有必填字段。
- 配置：`learning_feedback_enabled`、`memory_utility_rerank_mode`、`memory_utility_lambda`（默认 0.25）；单测覆盖 shadow 不改注入内容、enforce 排序变化、冷启动 `utility=0.5` 不吃亏。

**LA-1 完成定义（DoD）**：Python 全量 `pytest`、Java `mvn test`、前端 `npm run test:run` 通过；契约/YAML/EventRegistry 对拍通过；迁移在隔离库执行 + 回滚各一次并记录；默认关闭下零新增调用/事件；无正文/密钥进事件或日志；`capability-status.md` 已同步；上述新增测试文件齐备；交付说明列出改动文件清单 + 实测命令输出。

### 19.6 后续任务包施工摘要（LA-2 / LA-3 / LA-13，锚点与 DoD）

| 包 | 关键落点 | 施工要点 | DoD 要点 |
|---|---|---|---|
| LA-2（LA-07~LA-11） | 迁移 `2026-12-20_learning_memory_fts.sql`（两表 FULLTEXT ngram）；`memory.py` 混合检索；`core/reflect.py` + `core/prompts/reflect.py`；`orchestrator`/`orch_nodes` 终态 reflect 节点；`scripts/eval_product.py`；`views/Memory.vue`、`Skills.vue`、`Tasks.vue` | 严格 JSON schema + 证据必填 + 脱敏 `scrub_memory_content` + 每任务 ≤3 条 + 预算闸（80% 跳过）；共享 lesson 走 `POST /api/v1/callback/memories` 进 pending；`memory_updates` 只走 §5 反馈通道，不直接改正文；`revise` ≤1 次 | 无效 JSON/缺证据/超长均被拒且 `skipped_reason` 正确；共享 pending 不可召回；FTS 单路故障可观测降级；`product_eval` 接入门禁；前端双主题无回归 |
| LA-3（LA-12 等） | `skill_drafts` 迁移 + Java `skill` 包审核流；`contracts/openapi/java-api.yaml` 审核端点；`Skills.vue` 审核区 | `required_tools ⊆ Agent 可用工具`；采纳事务生成 `skills` + `agent_skills`；草案来源 `evidence_task_ids` 必填；`memory_relations` 仅在 LA-07 指标证明需要时启动 | 审核通过即刻生效并可停用；拒绝不改 `skills`；越权工具列表被拒；审计事件落 `task_events` |
| LA-13（分组多文件夹，§18 已确认） | 迁移 `2026-12-21_project_folders.sql`；Java `project/*` + `session` 批量更新；Python `AgentConfig.workspace_paths`、`tools/file_tools.py`、`tools/office_tools.py`、`safety/sandbox_guard.py`；前端 `ProjectTree.vue`、`CreateProjectDialog.vue`→`ProjectFormDialog.vue`、`api/projects.ts`、`stores/project.ts` | 多根均可写但逐根做路径包含/敏感文件/符号链接校验；`folders=NULL` 等价单文件夹；`apply_to` 事务；「进行中会话」定义见 §18.7；`ADR` 增记 `sessions.workspace_path` 不可变例外；文件夹变更留审计 | §18.6 全部验收项；存量项目/单文件夹行为不回归；`is_inbox` 不可编辑；行右侧编辑按钮键盘可达、双主题；迁移+回滚通过 |

### 19.7 交付与升级流程（什么时候必须停下来问）

交付一份结果前必须自检：① 只改了任务允许的文件；② 契约/迁移/测试/开关/文档五件套同步；③ 命令实测输出真实粘贴（不编造）；④ 未决项显式列出。

**立刻停下并上报**的情形：与 L1 文档或本设计冲突；需要改 `contracts/` 已有字段/事件语义；需要放宽权限/审批/沙箱/预算；需要新第三方依赖；需要动 `sessions.workspace_path` 不可变不变式之外的状态机；发现安全漏洞或数据不一致。上报时给"冲突点 + 2–3 个选项 + 建议"，等待用户裁决，不自行拍板。
