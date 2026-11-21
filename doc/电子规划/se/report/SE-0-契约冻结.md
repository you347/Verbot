# SE-0 契约冻结执行报告（Gate G1 · 主控 + AG-ARCH）

- 卡：`doc/电子规划/se/cards/SE-0-CONTRACT.md`
- 依据：`SE-派发说明.md` §0 P5-P10 / §4 G1 / §5；ADR **D52**（只增闸门）/ **D56**（Session 一等实体）/ **§16.6.1-d**（WS 12 事件冻结，无第二真源）；`contracts/ws/events.md` §5.3 **PET-14 先例**
- 交付物：contracts L1 冻结 diff（events.md / java-api.yaml / python-internal.yaml）+ ADR **D58**（§16.8）+ §六 Redis 键补录 + §十四 v1.14 留痕 + 索引 §四 SE 登记 + 本报告
- 执行者：主控（本会话）；AG-ARCH 独立评审（只读 subagent，批准记录见 §3）
- 状态：**L1 增量已落；零新 WS 事件、零新 DB 列；P1 回归绿；AG-ARCH APPROVE_WITH_NOTES（N1/N2 已同批落实）；未 commit（需用户授权）；未重启服务/未起真壳**
- 相位：Wave1（SE-1/2/3/4）收口后、Wave2（SE-5）开工前。SE-5/6/7 一律引用 D58 + contracts，不自行定义字段。

---

## 0. 前置取证（只读核对，禁止推翻项逐条确认）

| # | 事实 | 证据 |
|---|---|---|
| 1 | WS 事件总表 **12 条**（agent_status/task_progress/conversation_message/notification/plan_review/tts_request/asr_partial/asr_final/asr_error/agent_message/report_ready/tool_permission_request） | `contracts/ws/events.md` §4（:72-93）逐行清点=12；本次 diff 后仍 12（§2 V-2） |
| 2 | `conversation_message.metadata` 开放 Object，PET-14 additive 先例（mode/emotion/emotion_source，事件总表/信封/必填性/ws_events.py 零改动，只补 §5.3 白名单注记） | events.md :203-208（PET-14 注记原文）；`git diff ai-python/app/schemas/ws_events.py` = **空** |
| 3 | `task_progress` 字段固定（task_id/agent_id/step_order/total_steps/progress/step_description/tool_used/step_type/parent_step_id/tags），**无 version/eventId/metadata** | events.md §5.2 :157-168 |
| 4 | D56：sessions.session_id VARCHAR(64) PK；主图 thread_id=session_id；用户消息 Java 落 conversation_logs；`GET /sessions/{id}/messages` before_id 游标 | ADR D56；java-api.yaml session 组（:1750 起）既有 |
| 5 | 挂起/续跑基座：interrupt() + Command(resume=) 同 thread_id + Redis breadcrumb `orchestrator:ctx:{task_id}`（7d TTL） | orchestrator.py（SE-0 卡 §0.6 取证，符号级） |
| 6 | 既有 `/tasks/{task_id}/input`（waiting_input 续写）：java operationId taskReplyInput、python pythonTaskInput（**session_id required** 先例） | java-api.yaml :1597-1642；python-internal.yaml :246-292、TaskInputRequest :1000-1020 |
| 7 | 全局 security bearerAuth 已定义 → 新端点无需重复 security 块 | java-api.yaml :84-85 |
| 8 | Redis 键命名 snake_case（R11）；§六键表体例（键/类型/用途/写/读） | ADR §七 :230、§六 :203-212 |
| 9 | D57 为当前最大决策号（§16.7）；D24 永久作废；新号 **D58** | ADR :659-670、v1.12 留痕 |
| 10 | P1 回归子集 = `ai-python/tests/test_p1_acceptance.py`；Java 全量 `mvn -q test` | 本次实跑（§2 V-7） |

---

## 1. 改动清单（严格白名单，全部 additive）

| 文件 | 类型 | 改动摘要 |
|---|---|---|
| `contracts/ws/events.md` | M（纯增 +12 行） | §5.3 PET-14 注记后追加 **SE 扩展字段注记**（:210-221）：metadata.clarify / steered+queueId+atStep / steer_pending+reason / supersededBy；体例仿 PET-14（只补白名单说明，总表/必填性/信封/ws_events.py 零改动） |
| `contracts/openapi/java-api.yaml` | M（纯增 +216 行） | 新端点 `POST /api/v1/tasks/{task_id}/clarify`（taskClarifyResume，:1762）、`POST /api/v1/tasks/{task_id}/steer`（taskSteer）；新 schema TaskClarifyRequest（:6015）/TaskClarifyData/TaskSteerRequest（:6052）/TaskSteerData；插在 task 组末尾（mandate/revoke 后、session 组前）与 TaskInputRequest 后；既有端点/schema 零改动 |
| `contracts/openapi/python-internal.yaml` | M（纯增 +209 行） | 对应内部端点 pythonTaskClarify（:302）/pythonTaskSteer（:340）+ 同名 schema（:1111/:1152）；**python 侧 request 多 required `session_id`**（仿 /input 先例，Java 从 tasks 行回填）；既有零改动 |
| `doc/架构决策记录.md` | M（+31/-3） | §六 Redis 键表补 3 行（:213-215，写读均 Python）；§16.8 **D58** 决策表（:677 起，含 AG-ARCH 批准追记 + 主控落实注记）；§十四 **v1.14** 留痕（:410）；头部版本 v1.11→v1.14 + 状态行追加；评审后 N1 wire 行 R11 边界补注、N2「同批 T0 裁决」段移回 §16.7 末（**删除行 = 头部 2 行 + T0 位移 1 行，历史条目原文零改动**） |
| `doc/文档索引与效力等级.md` | M | §四追加 SE 系列登记 4 行（份数现采，见 §2 V-8） |
| `doc/电子规划/se/report/SE-0-契约冻结.md` | N | 本报告 |

**未碰**：`database/schema.sql`（git diff = 空，零新列）；`ai-python/app/schemas/ws_events.py`（git diff = 空）；任何源码（.vue/.ts/.py/.java）；既有 12 事件字段/信封/必填性；agent_status 枚举（无 cancelled）；tasks.status 既有枚举语义；既有端点路径/字段；PET 链/物理参数/capabilities.json；L3 归档。

**G1 精化裁决（相对卡面的 grounding 修正，均 additive）**：
1. **wire snake_case**：卡面动作 3 payload 写 `slashCommand`（camelCase）；按 ADR §七 R11（JSON 字段 snake_case）冻结 wire 为 `slash_command`，客户端 TS 草稿 camelCase 由 SE-5/7F **边界映射**（D58「wire 格式裁决」行）。
2. **python 侧 session_id required**：卡面未明写；按既有 pythonTaskInput/TaskInputRequest 先例（续跑必须携带 session_id 复用 thread_id）补 required，Java 从 tasks 行回填（D58「新端点」行）。
3. **Redis 键 snake_case 占位符**：卡面 `{resumeToken}` → 冻结 `{resume_token}`（R11）；steer 幂等键补兜底 TTL 7d（防孤儿，对齐 breadcrumb）；count 键 run 结束 DEL + 兜底 TTL 7d。
4. **Redis 写读归属 = Python**：与 SE-6B（clarify.py SETNX）/SE-7B（steer.py INCR）卡一致，Java 只转发 HTTP。
5. **错误码族**：新端点 404→40401、409→40901，沿用既有族（mandate/revoke 先例）。

---

## 2. 验收（V-1 ~ V-9，逐条贴原始输出）

### V-1 只增不改

```text
$ git diff --stat -- contracts/ws/events.md contracts/openapi/java-api.yaml contracts/openapi/python-internal.yaml doc/架构决策记录.md
 contracts/openapi/java-api.yaml        | 216 +++++++++++++++++++++++++++++++++
 contracts/openapi/python-internal.yaml | 209 +++++++++++++++++++++++++++++++
 contracts/ws/events.md                 |  12 ++
 doc/架构决策记录.md                    |  34 +++++-
 4 files changed, 468 insertions(+), 3 deletions(-)
# 评审时点快照（AG-ARCH 返回前）：463 insertions / 2 deletions；增量 = 评审后 N1/N2 落实 + 批准追记

$ git diff -- doc/架构决策记录.md | grep "^-" | grep -v "^---"
-| 版本 | v1.11 |
-| 状态 | 已确认，作为 P1 收尾与 P2 开发依据（v1.9 已回填 D21-D40、新增 D45-D52；v1.10 统一三处残留措辞；v1.11 记录 D52 一次性例外） |
-**同批 T0 裁决**（不占新决策号）：D-1 心跳端点归 `/api/v1/callback/**`；D-3 维持 D56；M-2 采用「通知 + 恢复时重校验」；V4 受保护文件按最小豁免执行。明细见 `doc/电子规划/p5/T0-裁决记录.md`。

$ git diff -- contracts/ws/events.md | grep "^-" | grep -v "^---"
（空 = 纯增）
$ git diff -- contracts/openapi/java-api.yaml contracts/openapi/python-internal.yaml | grep "^-" | grep -v "^---"
（空 = 纯增）
```

⇒ 删除行 = ADR 头部元数据 2 行（v1.11→v1.14 留痕 hygiene）+ N2「同批 T0 裁决」段**位置复原** 1 行（从 §16.8 之后移回 §16.7 末，diff 中 `-`/`+` 行逐字节相同，原文零改动，见 §6.8）；**历史决策条目内容、既有事件字段/信封/必填性、既有端点路径/字段零改动**。

### V-2 零新事件（默认）

events.md §4 事件总表逐行清点（diff 后现采）：

```text
1 agent_status / 2 task_progress / 3 conversation_message / 4 notification / 5 plan_review
6 tts_request / 7 asr_partial / 8 asr_final / 9 asr_error / 10 agent_message / 11 report_ready
12 tool_permission_request
COUNT=12
```

SE 语义承载：clarify→metadata.clarify；steer 生效→role=user metadata{steered,queueId,atStep}；临界区→前端派生 pending（可选 metadata.steer_pending）；superseded→tasks.status 派生 + 可选 metadata.supersededBy；outbox→纯前端。**零新事件，无需 AG-ARCH 逐条事件批准**（§16.6.1-d 无第二真源铁律遵守）。

### V-3 metadata 扩展仿 PET-14

events.md :210-221 SE 注记原文（节选）：

> **SE 扩展字段（2026-11-20，SE-0 契约冻结 / ADR D58）**：`metadata` 另可携带以下**可选**扩展字段，仅特定 role/场景携带；**非 clarify / 非 steer / 非作废消息不带这些字段**（不是带默认值）：
> - `clarify`（Object，仅 `role == "assistant"` 且 evaluator 判定需澄清时）：`{cardId:String, round:Int, slots:Array, questions:Array(≤3), resumeToken:String, allowOther:Bool(恒 true), defaultIfSkipped:Object, status:String("awaiting_input"|"resolved"|"superseded"|"expired"), assumptionNote:String?}`；`questions` 元素结构 `{slot, question, options[], allowOther:true, defaultIfSkipped}`。
> - `steered`(Bool) / `queueId`(String) / `atStep`(Int)（仅 `role == "user"` 且运行中插话注入时）。
> - `steer_pending`(Bool) / `reason`(String)（可选，临界区延迟；首选前端派生）。
> - `supersededBy`(Object `{newTaskId, newRound}`)（可选；主判据 tasks.status 派生，**不新增 run_superseded 事件**）。
>
> 本节只是补白名单说明：**事件总表（§4）、字段必填性与信封 `{type,timestamp,data}` 均未改动**，`ai-python/app/schemas/ws_events.py` 的字段结构亦零改动。

```text
$ git diff --stat -- ai-python/app/schemas/ws_events.py
（空 = 零改动）
```

体例与 PET-14 :203-208 逐句对齐（可选字段 + role/场景限定 + 不带默认值 + 零改动声明 + 依据指针）。

### V-4 新端点 additive

java-api.yaml（:1762 起）：`POST /api/v1/tasks/{task_id}/clarify` body `{resume_token(required), slot_patch?, other_text?, skip(default false)}` → 200 ApiResponse+`{ok, card_version, new_intents?}`，404/409；`POST /api/v1/tasks/{task_id}/steer` body `{client_message_id, queue_id, version, payload(text required/attachments/mentions/slash_command/workspace/model/mode/permission)}` → 200 `{ok, accepted, pending?, reason?, at_step?}`，404/409。
python-internal.yaml（:302/:340）：对应 `/api/v1/tasks/{task_id}/clarify|steer`，request 多 required `session_id`（maxLength 64，仿 TaskInputRequest :1017-1020 先例），InternalResponse 包裹。
既有 `/input`：`git diff` 中 taskReplyInput/pythonTaskInput 块**零改动**（V-1 纯增已证）。

YAML 合法性（修复一处后，见 §6 披露）：

```text
$ py -3.14 -c "import yaml; yaml.safe_load(open('contracts/openapi/java-api.yaml',encoding='utf-8')); yaml.safe_load(open('contracts/openapi/python-internal.yaml',encoding='utf-8')); print('YAML_OK both')"
YAML_OK both
```

### V-5 幂等存储（Redis，零新 DB 列）

ADR §六 :213-215 原文：

```text
| `clarify:resume:{resume_token}` | String + TTL(7d) | clarify 续跑幂等（SETNX；同 token 返回首次结果不重复续跑；TTL 对齐 breadcrumb，**D58**） | Python | Python |
| `steer:{task_id}:{client_message_id}` | String + TTL(7d) | steer 插话幂等（SETNX；防孤儿兜底 TTL，**D58**） | Python | Python |
| `steer:count:{task_id}` | String + INCR | 单 run 插话计数（上限 5，run 结束 DEL；兜底 TTL 7d，**D58**） | Python | Python |
```

```text
$ git diff --stat -- database/schema.sql
（空 = 零新列）
```

挂起态复用 breadcrumb `orchestrator:ctx:{task_id}`（D58 幂等存储行），不重造。

### V-6 双仓映射冻结

D58「双仓映射」行（ADR :685 附近）完整定义：messages 仓 append-only（id>0 去重沿用 session.ts；任务消息只 `{role:'task',cardId,round}` 引用不内联）；cards 仓 `Map<cardId,{version,status,round,title,progress,steps,supersededBy,traceId}>`；**version=本地单调计数**（每接受 patch +1）；**幂等键=(task_id,step_order,status) 元组去重集**；**乱序丢弃 version<=current** + step_order 单调沿用 task.ts applyProgress；reduceEvent 纯函数分工；restoreFromSnapshot 按仓重建**禁反推**；buildTurnIndex 只 role==='user'→{turnId,round,title,ts}，title strip Markdown→collapse→truncate 28→empty="第 N 轮"。SE-5 卡 §3 动作已引用同一定义（卡面先于冻结起草，字段名一致，G1 复核无冲突）。

### V-7 D52 回归（P1 全绿）

Java 全量（本会话独立复跑，SE-1 代码变更后 / G1 纯文档契约变更前；G1 零 Java 源码改动，结果对 G1 仍有效）：

```text
$ "D:/apache-maven-3.9.16/bin/mvn.cmd" -q test
MVN_EXIT=0
classes=47 tests=403 failures=0 errors=0 skipped=0
AesUtilsTest: Tests run: 6, Failures: 0, Errors: 0, Skipped: 0
```

Python P1 子集（G1 变更后实跑）：

```text
$ py -3.14 -m pytest tests/test_p1_acceptance.py -q
PYTEST_EXIT=0
19 passed, 2 skipped, 13 warnings in 25.69s

$ py -3.14 -m pytest tests/test_p1_acceptance.py -q -rs
SKIPPED [1] tests\test_p1_acceptance.py:354: 真实链路用例需 P1_LIVE_E2E=1 且服务已启动
SKIPPED [1] tests\test_p1_acceptance.py:370: 真实链路用例需 P1_LIVE_E2E=1 且服务已启动
19 passed, 2 skipped, 13 warnings in 1.78s
```

**skip 披露**：2 个 skip 均为 live-E2E 门控用例（需 `P1_LIVE_E2E=1` + 服务启动），属基线预期跳过，非本次变更导致的回归；按纪律未起服务跑 live 链路。warnings 为 langsmith/Python 3.14 DeprecationWarning（第三方库，非本项目代码）。

### V-8 ADR + 索引

- D58 落 §16.8（ADR :677 起，决策表 10 行：决策/承载通道/新端点/幂等存储/双仓映射/草稿键形/wire 格式裁决/SE-2 提议复核/兼容/依据 + AG-ARCH 行）。
- §十四 v1.14 留痕（:410）；头部版本 v1.14（:5）+ 状态行追加（:7）。历史条目原文零改动（V-1 diff 已证）。
- 索引 §四 SE 登记 4 行（份数现采）：

```text
$ ls doc/电子规划/se/cards/ | wc -l      → 10
$ ls doc/电子规划/se/design/ | wc -l     → 3
$ ls doc/电子规划/se/report/ | wc -l     → 5（SE-0/1/2/3/4，含本报告）
$ ls doc/电子规划/se/*.md | wc -l        → 2（派发说明 + Wave1 提示词）
```

登记行原文见 `doc/文档索引与效力等级.md` §四末尾（SE 系列 4 行，按派发说明 §5 模板）。

### V-9 AG-ARCH 批准

独立评审（只读 subagent，角色 AG-ARCH，范围 = 上述 4 个 L1 文件 diff + D52/D56/§16.6.1-d/PET-14 依据核对 + yaml 合法性 + 零新列/零新事件/命名规范/错误码族/密钥形态扫描）。**verdict = APPROVE_WITH_NOTES**（V-1~V-6/V-8 全 PASS + 专项核对 ①~⑤ 全 PASS；无必须修改项；N1/N2 非阻塞，已由主控同批落实，见 §3）。批准记录追记于 ADR §16.8 末与本报告 §3。

---

## 3. AG-ARCH 批准记录

**verdict：APPROVE_WITH_NOTES**（2026-11-20 返回；无必须修改项；N1/N2 为非阻塞建议，主控同批落实，未推迟到下次修订）。

**批准记录文本（评审返回原文，已同步落 ADR §16.8「AG-ARCH 批准追记」）**：

> 2026-11-20，AG-ARCH 只读独立评审 SE-0 契约冻结（范围 4 文件：contracts/ws/events.md、contracts/openapi/java-api.yaml、contracts/openapi/python-internal.yaml、doc/架构决策记录.md），结论 APPROVE_WITH_NOTES：批准 D58 决策号及全部 L1 增量——零新 WS 事件（总表 12 条不动）、零新 DB 列、ws_events.py 零改动；/clarify、/steer 双仓端点与四 schema 只增不改且 YAML 校验通过；Redis 三幂等键落 §六 符合 R11；双仓映射与草稿键形冻结完整；错误码族、session_id 先例、D52/D56/§16.6.1-d 一致性及密钥扫描全过。Notes N1（metadata 命名边界补注）、N2（T0 段落归属）非阻塞，建议下次 ADR 修订落实；SE-5/6/7 可引用 D58 开工，P1 回归（V-7）仍由主控执行且须全绿。

**逐项结论（评审返回摘录）**：V-1 PASS（contracts 三文件零删除行；ADR 仅头部 2 行；tasks.status/agent_status 零改动）/ V-2 PASS（总表仍 12 条；明确不新增 run_superseded）/ V-3 PASS（SE 注记仿 PET-14 体例；ws_events.py diff 空）/ V-4 PASS（端点纯新增、/input 不动；两 yaml safe_load 通过）/ V-5 PASS（3 键 snake_case、写读均 Python；schema.sql diff 空）/ V-6 PASS（双仓映射六项齐全）/ V-8 PASS（D58 §16.8 + v1.14 留痕，历史行仅上下文无修改）；专项 ① wire slash_command 与边界映射自洽 ② python session_id required 仿先例 ③ D52/D56/§16.6.1-d 一致 ④ 错误码族 40401/40901 一致 ⑤ 新增行无密钥形态串 —— 全 PASS。

**N1/N2 落实取证（主控，2026-11-20 同批）**：
- **N1**：D58「wire 格式裁决」行追加 R11 边界补注——R11 约束 HTTP 请求/响应体、Redis 键与 URL 路径；`metadata` 子字段按 SE-0 动作 2 冻结命名（`cardId`/`queueId`/`atStep` camelCase 与 `steer_pending` snake_case 并存），不受 R11 线格式约束，实现卡不得自行改名。
- **N2**：「同批 T0 裁决」段移回 §16.7 末（D57 表后、§16.8 分隔线前）；`git diff` 中该段 `-`/`+` 行逐字节相同（**原文零改动，仅位置复原**）；ADR diff 由评审时点 463+/2- 变为终态 468+/3-（增量 = N1 补注 + 批准追记 + 主控落实注记 + T0 位移行）。
- **V-7（P1 回归）**：已由主控于评审前实跑（mvn 403/0/0/0；pytest 19 passed / 2 skipped live-E2E 门控，§2 V-7 原始输出），满足批准文本「仍由主控执行且须全绿」要求。

---

## 4. SE-2 六项客户端提议 G1 复核（全部采纳为客户端设计，不进 L1）

| # | 提议 | 复核结论 | 理由 / 边界 |
|---|---|---|---|
| 1 | 持久层 localStorage v1（IndexedDB 仅未来大对象迁移） | **采纳** | 附件是服务端引用非 blob（ComposerBar.vue:12 POST /files/upload 实证）；单桶 JSON 远小于配额；storage event 原生满足多标签。不做双写 |
| 2 | `__pending__` 暂存桶（新聊天未分配 session_id 时） | **采纳** | 现状提交时才生成 sid（Dashboard.new_session_id）；纯客户端 id，**永不发送到后端/永不当会话 id**；推荐 SE-5 预生成 sid，pending 仅降级/迁移 |
| 3 | `verbot.composer.prefs` 信封键（跨会话最近偏好） | **采纳** | SE-0 只冻结草稿键形；prefs 键为客户端 additive，不与 L1 冲突 |
| 4 | `model='agent:{id}'` 编码（执行 Agent 桥接「模型偏好」） | **采纳** | 现状无独立模型下拉（defineModel agent_id 实证）；wire payload.model 字符串原样透传，**不改后端契约**；若未来扩显式 agent_id 走 additive 流程 |
| 5 | `permission` 占位（'default'\|'auto'\|'ask'） | **采纳** | 现状无 composer 级权限（只有工具级 tool_permission_request）；默认 'default'，后端可忽略，**不伪造契约**（D58 wire 裁决行已注） |
| 6 | mentions 发送时并入 attachments（type+id/path 去重） | **采纳** | 既有发送契约只认 attachments（at_pool→add_attachment 实证）；mentions 是草稿语义分组，发送合并不改后端契约（SE-2 §7.2 铁律 3） |

键形与元数据字段名以 D58 动作 6 冻结为准：`verbot.composer.draft.{session_id}` → `{text,cursor,attachments[],mentions[],slashCommand?,workspace,model,mode,permission,updatedAt}`（客户端 camelCase；wire snake_case 边界映射见 D58）。

---

## 5. G1 出口裁决与放行

- **出口条件核对**：contracts diff 冻结 ✓（V-1~V-5）；AG-ARCH 批准 ✓ APPROVE_WITH_NOTES、追记已落（V-9/§3）；索引登记 ✓（V-8）；P1 回归绿 ✓（V-7）；双仓映射 + 草稿键形冻结 ✓（V-6）。
- **裁决**：**G1 通过**（AG-ARCH 批准追记已落，N1/N2 同批落实），**放行 Wave2（SE-5 基座）**。SE-5/6/7 实现一律引用 D58 + contracts L1，不自行定义字段；新 WS 事件需求（如有）必须回 AG-ARCH 报批，默认零。
- **待用户事项**：
  1. **commit 授权**：Wave1 交付（SE-1 代码 5 改 2 新 + 三份设计 + 四份报告 + 卡集 10 张 + 派发说明/提示词）+ G1 交付（本报告 + 4 个 L1 文件 + 索引）均**未 commit**，需用户显式授权后由主控统一提交。
  2. **SE-1 密钥策略 A 已落地**：稳定密钥已生成并设为 Windows 用户环境变量 `API_KEY_SECRET`（值全程不经过 stdout；`USER_ENV_MATCHES_FILE=True`，长度 44=Base64(32B)）。**生效条件 = 下次 Java 重启**（运行中 :8082 仍是旧密钥；重启需用户授权，主控不自行重启）。生成文件 `scripts/.api-key-secret.local` 保留为 gitignored 本地备份（env 优先级最高，verify-runtime 不会读它；如需删除请明示）。
     **追记（2026-11-20 22:19，用户授权后主控执行）**：Java 已重启（`.run/relaunch-java-envkey.ps1`，kill mvn 子树 38112 → 注入用户 env 密钥 len=44 → mvn pid=67700 拉起），启动日志 `CryptoConfig: API Key 加密密钥已配置 keyFp=f75aa599`（INFO 非 WARN，SE-1 新代码生效），`Started VerbotApplication in 4.829 seconds`，:8082 HTTP 401（鉴权门正常），java.err.log 0 字节。**f75aa599 即持久密钥的稳定指纹，后续每次重启应相同**；旧日志备份 `.run/logs/java.out.log.pre-se1.bak`。
  3. **既有 2 条 api_keys 行**（2026-11-07/11-15 创建）：固定新密钥后若启动 Agent 仍报 50001「API Key 解密失败」，需在 UI **重新录入 Key（重建行）**；其原加密密钥无法在不解密前提下判定，子卡与主控均未动库。

---

## 6. 披露与残余事项

1. **YAML 保留字符修复**：java-api.yaml TaskSteerRequest.payload.mentions 的 description 初稿以 `@` 开头未加引号（YAML 保留字符），`yaml.safe_load` 报 ScannerError（line 6088 col 28）；已加双引号修复，复parse `YAML_OK both`。python-internal.yaml 无此问题（mentions 无 description）。
2. **ADR 头部版本更新**：头部原停留 v1.11（v1.12/v1.13 波次未同步头部），本次更新为 v1.14 并在状态行追加；头部 2 行删除为元数据 hygiene。评审后 N2 落实另增 1 行删除（T0 段位置复原，原文零改动），合计 3 行删除，**历史决策条目内容零改动**。
3. **mvn 时点**：403 全绿复跑发生在 SE-1 代码变更后、G1 文档/契约变更前；G1 零 Java 源码改动（纯 yaml/md），该结果对 G1 回归仍有效，未重复跑（如需 G1 后再跑一次可执行，预期不变）。
4. **pytest skip**：2 个 live-E2E 门控 skip（P1_LIVE_E2E=1 + 服务启动），基线预期；未起服务。warnings 为第三方库 DeprecationWarning。
5. **卡面精化**：§1 列出的 5 项 G1 精化裁决（wire snake_case / python session_id / Redis 键命名与 TTL / 写读归属 / 错误码族）均为 grounding 修正，additive，已落 D58 对应行；SE-6B/6F/7B/7F 实现卡引用 contracts 为准（卡面与冻结不一致处以 D58 为准）。
6. **未做**：任何源码实现（SE-5/6/7 属 Wave2/3）；重启/kill 服务；起真壳；读取/回显密钥值；引用 L3；碰 PET 链。
7. **AG-ARCH 评审方法**：只读 subagent 独立核对 4 文件 diff + 依据文档 + yaml parse + 命名/错误码/密钥扫描；批准文本由评审返回后主控追记（不自行批准）。
8. **评审后变更（N1/N2 落实）**：AG-ARCH 返回后主控对 ADR 追加三处编辑——wire 行 R11 边界补注（N1）、T0 段移回 §16.7 末（N2，原文零改动）、占位符替换为批准追记 + 主控落实注记。评审时点快照 463+/2-，终态 468+/3-；contracts 三文件与索引评审后未再触碰。批准文本中「建议下次 ADR 修订落实」由主控改为同批落实，已在 ADR 主控落实注记与本节留痕。