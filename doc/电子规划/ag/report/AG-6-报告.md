# AG-6 报告 · 事件日志与投影（纯设计）

- 智能体：AG-6（EVENTLOG）
- 卡：`doc/电子规划/ag/cards/AG-6-EVENTLOG.md`
- 派发：`doc/电子规划/ag/AG-派发说明.md` §0/§3/§5/§10
- 工作树：`C:/Users/Lenovo/Desktop/Verbot-worktrees/ag6`
- 分支：`feat/ag6-eventlog`
- 基线：`4879f5a`（现采；**AG-0 尚未执行**，prompt 中 `<WORKTREE>/<BRANCH>/<AG_BASELINE>` 未填充；本 worktree 由本卡从当前 HEAD 自建，未触碰主工作树）
- 日期：2026-11-22
- 交付：`doc/电子规划/ag/design/AG-6-事件日志与投影.md`（890 行）
- 结论：**设计完成；零代码/CSS/契约 diff；未 commit；真后端/真壳/评测/OTel 均未实测。**

---

## 0. 结论速览

| 项 | 结果 |
|---|---|
| 设计文档 | 已交付 1 份，覆盖卡面 §4 必含 10 章 + V-1~V-6 对照 |
| 存储选型 | **唯一结论：升级 Java MySQL `task_events` 为 canonical 事件日志**；`tool_result_events` 为正文账本；Python SQLite 只做 checkpoint/传输 outbox |
| 第二真源 | 未造：业务表是当前态真源，事件日志是历史/证据真源，投影只读不回写，恢复以 checkpoint/业务表为权威 |
| 第二状态机 | 未造：不新增任务状态/不驱动任务推进；事件只记录事实 |
| WS/Java/SE-5/6/7 | 零契约改动；`contracts/ws/events.md`、`ws_events.py`、12 事件、tasks 状态枚举、SE-5 双仓、clarify/steer Redis 键均未动 |
| 代码/CSS/DB/契约 diff | **空**（见 §5） |
| 未实测 | 迁移、回填、投影重建、P1-P8、OTel、真后端/真壳全部未实测；已标注 |
| 待裁决 | D1-D9（见 §6） |
| commit | **未 commit**（按卡与派发 §5） |

---

## 1. 章节完整性（卡面 §4 必含 10 章）

| # | 卡面必含 | 设计文档章节 | 完整性 |
|---|---|---|---|
| 1 | 现状与问题 | §1（状态载体表、断链、WS-only 缺口、幂等缺口、审计/评测缺口、恢复歧义、D58 边界） | 完整 |
| 2 | 事件分类与 schema | §2（envelope、14+ 事件分类、生产者分工、payload 规则、敏感度/ACL、schema_version） | 完整 |
| 3 | 顺序与幂等 | §3（stream 模型、seq 行锁分配、event_id 语义键、重复/乱序/迟到、跨进程、时钟） | 完整 |
| 4 | 存储选型 | §4（A/B/C 比较矩阵、唯一结论、放弃理由、L1 DDL 提议、三处同改、AG-ARCH 路径、为什么不是 tool_result_events/新表） | 完整 |
| 5 | 投影 | §5（投影目录、重建算法、单调/终态规则、与 SE-5 双仓/WS 映射、缓存/失效、一致性检查） | 完整 |
| 6 | 恢复 | §6（权威顺序、场景矩阵、恢复流程、与 Command(resume)/Effect/WS 全量恢复兼容、divergence 处置） | 完整 |
| 7 | 评测证据 P1-P8 | §7（P1-P8 映射、EvalCaseResult 映射、假完成/未验证/干预/返工判定、P8 基线、保留/脱敏） | 完整 |
| 8 | 可观测 OTel | §8（trace/span/log/metrics 映射、GenAI semconv、采样/隐私、派生非真源、Wave C） | 完整（设计） |
| 9 | 迁移/回滚 | §9（P0-P10 阶段、回填规则、回滚矩阵、兼容性验证、影子写→双读→切换→回滚） | 完整 |
| 10 | 风险/未决 | §10（D1-D9、跨栈所有权、事件膨胀、隐私、写失败、恢复歧义、SE/PET 冲突检查） | 完整 |

补充章节：§0 摘要；§11 V-1~V-6 对照；§12 来源/未实测/停手；附录 A/B 设计示意。

---

## 2. V-1 ~ V-6 验收对照

| # | 判据 | 证据 | 状态 |
|---|---|---|---|
| V-1 | 事件分类/schema 完整，含幂等/顺序/correlation | 设计 §2.2/§2.3/§2.4、§3.2/§3.3/§3.6 | 设计完整；待 G-A1 评审 |
| V-2 | 存储选型唯一结论 + 放弃理由 + 契约影响 | 设计 §4.1-§4.6（结论：升级 `task_events`；放弃 SQLite canonical/双写/新表） | 设计完整；L1 待批 |
| V-3 | 投影/恢复/评测映射可执行、可回放、可重建 | 设计 §5（投影算法/SE-5 映射）、§6（恢复矩阵/流程）、§7（P1-P8/EvalCaseResult） | 设计完整；未实现/未实测 |
| V-4 | 迁移/回滚不破坏 WS/Java/SE-5/6/7 | 设计 §9（阶段/回填/回滚/兼容验证）、§10.7 | 设计完整；G-A2/G-A3 待验证 |
| V-5 | 零代码/CSS/契约改动；diff 只在白名单 | 本报告 §5 原始 `git status/diff` | **通过**（仅两份新 md） |
| V-6 | 未实测/待 AG-ARCH 决策项显式列出 | 本报告 §6、§7；设计 §10 | **通过** |

---

## 3. 与 SE-5/6/7、G3、D58 的对齐

### 3.1 SE-5 双仓/时间线

| SE-5 事实 | 设计对齐 |
|---|---|
| messages 仓 append-only、id>0 去重；cards 仓结构上无 messages 输入 | 事件日志是**并行只读投影**，不替换 messages/cards 仓；`message_*` 事件有 `message_id` 引用；`restoreFromSnapshot` 仍只吃 `{cards, seen}` |
| cards 仓 `version` 本地单调；幂等键 `(task_id, step_order, status)`；step_order 回退丢弃；`version<=current` 丢弃 | 投影内部用 `seq` 排序/去重，**不与前端 `version` 混用**；投影重放同样执行 step_order 回退丢弃/终态后迟到丢弃；若未来冷启动，必须重新走 `reduceEvent/patchCard` |
| `superseded` 由 `tasks.status`（cancelled/retrying/mandate-revoked）派生，不新增事件 | 事件侧由 `task_status_changed`/`mandate_revoked` 派生；**不新增 `run_superseded`** |
| `buildTurnIndex` 只 `role==='user'`；title strip/collapse/truncate 28 | `message_user_submitted` 事件可复算轮次；标题规则仍由前端纯函数负责，事件不复制业务规则 |
| `MESSAGE_APPENDED` no-op、restore 无 messages 入参 | 事件投影不产生 messages 写入路径；无新第二仓 |

### 3.2 SE-6B/6F clarify

| 事实 | 设计对齐 |
|---|---|
| `metadata.clarify` 字段：`cardId/round/slots/questions(≤3)/resumeToken/allowOther(defaultIfSkipped)/status/assumptionNote` | `clarify_requested/resumed/degraded` payload 同名语义；`resume_token_hash` 代替明文 token；不新增 WS 事件 |
| Redis 幂等：`clarify:resume:{resume_token}` SETNX 7d、`clarify:card:{task_id}:{round}`、`clarify:ctx:{task_id}` | **不改**；事件 `event_id` 是第二层日志幂等，不替代 Redis |
| `MAX_CLARIFY_ROUNDS=2`、跳过→默认+assumptionNote、其他→newIntents | `clarify_degraded`/`clarify_resumed` payload 记录 round、decision_kind、slot_keys、new_intents_count；不改语义 |
| 现采缺口：`clarify._emit` 只走 WS，未调用 Java callback；`conversation_logs` 没有澄清卡/Q&A | 设计明确披露；过渡期事件 payload 允许 **≤2KB 受限副本**（sensitivity=conversation）；建议 G-A2 补一条可持久化 assistant 消息（D7），事件改为引用 `message_id` |

### 3.3 SE-7B/7F steer/outbox

| 事实 | 设计对齐 |
|---|---|
| `metadata.steered/queueId/atStep`；`/steer` 响应 `accepted/pending/reason/at_step`；max 5、第 6 拒绝 | `steer_submitted/applied/dropped/rejected` payload 对齐 `client_message_id/queue_id/version/at_step`、`accepted/pending/reason_code`；不新增 WS 事件 |
| 进程态缓冲 + Redis 幂等/计数；`end_run` 只回 degraded、不自动重发 | 事件 `steer_dropped` 与 `end_run` 一致；恢复时不自动重发（§6.2） |
| SE-7F outbox 纯前端 + IndexedDB；pending→APPLIED 以 `metadata.steered` 为唯一信号 | 事件投影不替代前端 outbox；`steer_applied` 只做审计/对账，`pending` 由提交响应事件记录 |

### 3.4 G3 P1-P8

| 指标 | 设计映射 |
|---|---|
| P1 完成率 | `task_status_changed(done)` + `completion_decided` + `verification_result` + 写工具检查；`EvalCaseResult.completed` |
| P2 澄清闭环 | `clarify_requested/resumed/degraded`；5 条契约项；resume token 幂等按 `event_id` 去重 |
| P3 插话闭环 | `steer_submitted/applied/dropped/rejected`；`at_step`、max 5、幂等、返工 |
| P4 假完成 | `verification_result(failed/unverified)` + `completion_decided(true)` 同 run → fake；写工具无 verification → fake/unverified |
| P5 审计 | `task_audit` + 业务行引用；3/3 可还原；缺引用标 `evidence_gap` |
| P6 成本/步长 | `llm_usage`（明细真源）+ `cost_summarized` + `task_step_*` + `budget_exceeded`；`is_estimated` 标注 |
| P7 失败可交付 | `task_status_changed(error)` + `error_raised` + 无 `task_done` 通知 + PET fail；UI 文案留 G3 真壳 |
| P8 评测回归 | `eval_case` 投影 + manifest（模型/提示词/工具版本）+ `product_eval.compute_metrics/evaluate_gate`；contract/live 分离 |

> 所有门槛仍是**建议值，未实测**；G3 首轮采基线后再冻结，本报告不声称任何指标达标。

### 3.5 D58 / D56 / D51

- **D58**：本设计不改 12 WS 事件/`metadata.clarify|steered` 语义/`tasks.status` 枚举/SE-5 双仓；事件日志的新增列/表属于**新的 L1 变更**，需 AG-ARCH 单独批准，不能冒充 D58 延伸。
- **模板“三处同改”偏离（需批准）**：卡面要求 Java 表写 `schema/java-api/python-internal` 三处。本设计的写入方向是 **Python→Java callback**，`python-internal.yaml` 没有 Java→Python 事件端点，故默认 **python-internal 零改动**；第三处落 Python callback schema（`ai-python/app/schemas/callback.py`）。此偏离已在设计 §4.5 显式标注，请 AG-ARCH 在 G-A1 确认；若要求 python-internal 也有 diff，可新增只读导出端点，但不作为默认路径。
- **D56**：`thread_id=session_id` / worker `{session_id}:{task_id}` 不变；事件 `stream_id` 用 session 聚合，不改 thread 规则。
- **D51**：`task:run:{task_id}` 多进程镜像默认关闭不变；steer 缓冲仍是进程态；事件日志不改变「同一 task 的 `/steer` 与 run 必须同进程」的现状。

---

## 4. 设计中的关键现采事实（为什么这样设计）

以下均为**静态阅读**现采，未做运行时复现；G3 真后端应以实际行为复核。

| # | 事实 | 证据 | 对设计的影响 |
|---|---|---|---|
| 1 | `task_events` 已是只追加审计表，且是排队真源 | `database/schema.sql:889-901`；`TaskDispatchQueueScanner` 查询 `event_type='queued'/'dispatched'` | 选择升级它而非新表；保留原 event_type；保留期不得早删运营事件 |
| 2 | 现有 `task_events` 无 `event_id/stream/seq/session_id/correlation/schema_version` | `database/schema.sql:891-901` | §4.4 增列提议；回填 `schema_version=0` |
| 3 | 普通 user 消息默认不落库 | `backend-java/src/main/resources/application.yml:187` `write-user-message=false`；`SessionMessageServiceImpl` 开关关闭时不 insert | P5 审计缺口 D6；事件只存引用/受限副本 |
| 4 | clarify 卡/Q&A 只发 WS，未调用 Java callback | `ai-python/app/core/clarify.py:_emit` → `orchestrator._emit_conversation_message`；无 `report_conversation` | 事件成为澄清审计唯一载体；D7 建议补持久化消息 |
| 5 | 权限决定只在进程内 future | `orchestrator._request_tool_permission` / `resolve_tool_permission` | `permission_requested/decided` 事件补齐审计；重启不自动 allow |
| 6 | `java_callback` 每次逻辑回调生成随机 UUID `request_id` | `ai-python/app/services/java_callback.py:_request_impl` | persist 重跑可能重复落 assistant 消息；G-A2 前置：改为确定性 request_id 后事件才能可靠幂等 |
| 7 | `task_steps` 回调不带 `run_id` | `CallbackTaskStepRequest` 无 run_id；`task_steps` 无 run_id 列 | 步骤事件 `run_id` 由 Java 从 `tasks.current_run_id` 反查；或在 G-A2 加可选字段（未决） |
| 8 | `tool_result_events` 已有正文账本与唯一键 | `database/schema.sql:984-1004` | 事件用 `ledger_id` 引用，不复制正文 |
| 9 | 全仓无 OTel 依赖 | `pyproject/requirements/pom/package.json` 无 `opentelemetry/otel` 命中 | OTel 只做映射设计，Wave C；零依赖 |
| 10 | SE-5/6/7 已落地，本轮不得回退 | `SE-5/6B/6F/7B/7F 报告`；git HEAD | 事件投影并行只读；不改双仓/clarify/steer 语义 |

---

## 5. 零代码证据（原始输出）

### 5.1 收尾现采（本报告落盘后）

```text
$ cd C:/Users/Lenovo/Desktop/Verbot-worktrees/ag6
$ git rev-parse --short HEAD
4879f5a

$ git status --short --untracked-files=all
?? doc/电子规划/ag/design/AG-6-事件日志与投影.md
?? doc/电子规划/ag/report/AG-6-报告.md

$ git diff --stat
（空）

$ git diff --name-only
（空）

$ git ls-files -m
（空）
```

### 5.2 结论

- `git diff` 为空：**没有任何已跟踪文件的代码/CSS/契约/DB/WS/前端改动**。
- 未跟踪项只有白名单两份 md：`design/AG-6-事件日志与投影.md`、`report/AG-6-报告.md`。
- 未 commit、未 push、未 stash、未 checkout/reset/clean、未 git add。
- 主工作树未触碰；本 worktree 从 `4879f5a` 自建（AG-0 未执行，基线未冻结；此偏离已在报告开头披露）。
- 未读取/回显任何密钥；未重启/kill 服务；未起真壳；未跑 `npm run tauri dev`。

---

## 6. 待裁决项（交 SE-0/AG-ARCH/G-A1）

| # | 决策 | 本文建议 | 不裁决的后果 |
|---|---|---|---|
| D1 | 升级 `task_events` vs 新 `agent_events` | 升级 `task_events`（单日志/事务一致/无反桥接） | 若选新表，需把 `task_events` 降为 legacy 投影并定义迁移，否则第二真源 |
| D2 | `task_id NOT NULL` 的边界 | 保持 NOT NULL，只记任务域；session 管理/eval/system 不进本表 | 若要 session 级事件，需改 NULL 并重审扫描器/索引 |
| D3 | 评测 harness 归属 | Java 导出 JSONL → Python `product_eval`；不新增 Python 直读业务库 | P8 无法落地或出现越权读库 |
| D4 | 保留/分区 | 180 天 + 按月分区（未实测）；运营事件不早删 | `task_events` 膨胀；误删 queued/dispatched 会破坏派发 |
| D5 | 关键事件写失败语义 | 同事务 fail-closed；非关键 best-effort | 业务成功但证据缺失，或事件表故障阻塞任务 |
| D6 | 用户消息未落库 | 优先打开 `write-user-message`/补业务写入；事件只存引用/受限副本 | P5 无法还原 user 原文；事件被迫承载正文 |
| D7 | clarify Q&A 未落库 | G-A2 补一条可持久化 assistant 消息；过渡期事件受限副本 | P2/P5 审计缺口；事件成为唯一正文存储 |
| D8 | checkpoint 事件粒度/id | 仅 interrupt/resume + run 起止；checkpoint_id 不可得不写 | 事件量过大或 checkpoint 关联不可用 |
| D9 | 事件类型 registry 位置 | 新增 `contracts/events/`（待批）；批准前本文为 L2 源 | 实现卡各自扩展事件类型，契约漂移 |

另需主控确认：
- **AG-0 基线**：本 worktree 直接从 `4879f5a` 创建，而派发说明 §0 记录 HEAD `6622065`；`verify.py`/`product_eval.py`/G3/SE-写后校验文档仍在主工作树未跟踪。请主控在 G-A1 前补 AG-0，或确认以 `4879f5a` 为基线。
- **`G3-产品验收清单.md` / `SE-写后校验与产品评测.md`**：本设计只读引用主工作树中未跟踪版本；若它们后续进入基线，请核对内容一致。

---

## 7. 未实测/未闭合清单（不得当通过）

| # | 项 | 状态 | 说明 |
|---|---|---|---|
| 1 | DDL/迁移/回填 | **未执行** | 设计提议，需 AG-ARCH 批准 + G-A2 |
| 2 | Java `EventLogService` / callback `/events` / read endpoint | **未实现** | 设计规格，无代码 |
| 3 | Python 事件生产者（permission/clarify/steer/verification/checkpoint） | **未实现** | 设计规格，无代码 |
| 4 | 投影重建/对账脚本 | **未实现** | 设计算法，未跑真实数据 |
| 5 | P1-P8 指标 | **未实测** | 无真后端/真壳/评测集；门槛建议值 |
| 6 | 假完成负例真后端 | **未跑** | 只有 SE-写后校验纯核心/节点级证据；G3 待跑 |
| 7 | OTel 导出 | **未实现** | 仅映射设计；Wave C；全仓无 OTel 依赖 |
| 8 | 事件容量/行锁吞吐/回填耗时 | **未实测** | 文中估算均为设计建议 |
| 9 | 恢复流程真崩溃注入 | **未跑** | 场景矩阵是设计，不是实测 |
| 10 | `checkpoint_id` 可得性 | **未核对** | 需实现时验证 LangGraph API；不可得不写 |
| 11 | 用户消息/clarify Q&A/权限决定的持久化补法 | **未裁决** | D6/D7；设计给过渡方案 |
| 12 | AG-0 基线 | **未执行** | 本 worktree 自建，报告已披露 |
| 13 | 事件 registry L1 契约文件 | **未创建** | D9 待批 |

---

## 8. 停手/交接

- 本卡只交设计与报告，**不 commit**；请主控从 `Verbot-worktrees/ag6` 收集两份 md，按 G-A1 评审。
- 未改共享文件（`orchestrator.py`/`config.py`/`registry.py`/`contracts/**`/`database/**`/前端）；未碰 PET/SE-3/4；未修 `test_wake.py` flake；未引用 L3。
- 建议 G-A1 顺序：
  1. 先裁 D1/D2/D5/D6/D7（决定 L1 形态与审计缺口补法）；
  2. 再批 §4.4 DDL 与 §4.5 契约；
  3. 最后定 D3/D4/D8/D9（评测/保留/checkpoint/registry）。
- G-A2 实施前必须先补 AG-0 基线，避免把主工作树未跟踪的 verify/eval 与 orchestrator 改动混入。