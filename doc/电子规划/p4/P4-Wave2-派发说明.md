# P4 Wave 2 · 派发说明（三卡收口 → 四卡并行）

| 项目 | 内容 |
|---|---|
| 编制日期 | 2026-10-31 |
| 上游 | `doc/电子规划/p4/P4落地设计.md`（v1.0 冻结）、`P4-P5-后期规划与问题清单-2026-10-31.md` |
| 本波前提 | Wave 1 三卡（P4-A / P4-B / P4-C）已交付并**通过 §一 的收口门禁** |
| 本波四卡 | P4-D / P4-E / P4-F / P4-G，文件零重叠，可四路并行 |
| 效力 | 派发说明（非 L2 真源）；任务定义以 `cards/P4-*.md` 为准 |

---

## 一、三卡做完后先做什么（G1 收口门禁，人工，约 1–2 小时）

> **不要三卡一交就直接开下一波。** Wave 1 的三张卡各自动了不同层，交叉验证只有人能拍板。

### 1.1 读报告，先处理「上报项」

三份报告在 `doc/电子规划/p4/report/`。按顺序：

| 步 | 动作 | 通过标准 |
|---|---|---|
| 1 | 逐份读 `## 上报` / `已知限制` 段落 | 每条要么已决策，要么明确「不阻塞、进 P4 欠账」 |
| 2 | 特别核对 P4-A 的**兜底路径**是否真改成 `/api/v1/internal/wake/execute` | `grep -n "internal/wake" ai-python/app/services/wake.py` 有命中，`callback/wake` 0 命中 |
| 3 | 核对 P4-C 的**端口**是否落在 8090 / 8092，CosyVoice 文档是否已改 8093 | 三处一致，无 8090 冲突 |

### 1.2 越界检查（最容易被忽略）

```bash
git status --short
```

把每个改动文件对回三卡的白名单：

| 卡 | 允许出现的目录/文件 |
|---|---|
| P4-A | `ai-python/app/services/wake.py`、`wake_cli.py`、`ai-python/tests/test_wake*`、`scripts/wake-daemon.ps1`、`doc/电子规划/p4/唤醒守护运维.md` |
| P4-B | `desktop/**`、`frontend/src/views/OrbWindow.vue`、`frontend/src/router/index.ts`、`scripts/desktop.ps1`、`doc/电子规划/p4/Tauri桌面壳-说明.md` |
| P4-C | `scripts/local-llm.ps1`、`scripts/local-asr.ps1`、`doc/电子规划/p4/本地模型部署.md`、`ai-python/.env.example`、`doc/电子规划/p3/CosyVoice-部署说明.md` |

**出现白名单外的文件 → 先查明来源再继续**，不要直接提交（上一轮就是靠这条发现越界的）。

### 1.3 三条回归

```powershell
cd ai-python; & 'C:\Users\Lenovo\.conda\envs\verbot\python.exe' -m pytest -q
cd backend-java; mvn.cmd -q test
cd frontend; npm run type-check
```

| 项 | 基线 | 期望 |
|---|---|---|
| pytest | 790 / 3 skipped（A 卡前） | **≥ 790 + A 新增**，0 failed，skipped 仍 3 |
| mvn test | 159 / 0 failed | 不变（Wave 1 不动 Java） |
| type-check | 0 error | 0 error（B 卡加了 `/orb` 路由） |

### 1.4 三个真机门禁

| 门禁 | 怎么做 | 通过标准 |
|---|---|---|
| **M2 唤醒** | `stack.ps1 start -WithAi` → 关掉所有浏览器页面 → `wake_cli enable` → 跑守护 → 说/播「你好沃博特，列出任务列表」 | 3 秒内 `tasks` 新增 1 行且 `status` 非 `created`；`wake_cli disable` 后不再监听 |
| **M3 浮窗** | 起 `desktop/`，逐条走 B-1~B-5 | 置顶 / 最小化浏览器仍可见 / `Alt+Space` / 浮窗内建任务成功 / 改 Web 端同步生效 |
| **M4 断网** | `local_llm_enabled=true` + 拔网线（或禁网卡）→ 三条用例 | 自我介绍 / 读本地文件总结 / 拒绝越界路径，三条都有合理回答 |

> **麦克风冲突提醒**：P4-A 的守护与 P4-C 的本地 ASR 都碰音频设备。**两项验收必须错开时间做**，
> 不要一边开着守护一边跑 ASR 用例——否则会得到「设备占用」的假故障。

### 1.5 提交固化（**这次必须做**）

按卡分 commit，别攒：

```
feat(p4): 唤醒兜底接通与守护工程化（P4-A）
feat(p4): Tauri 桌面壳与加速球浮窗（P4-B）
feat(p4): 本地 LLM 与本地 ASR 部署脚本（P4-C）
docs(p4): Wave 1 三卡报告与运维文档
```

提交前确认 `.env`、`output/`、`ai-python/data/` 未被带进去。打 tag `p4-w1`。

### 1.6 登记

在 `doc/文档索引与效力等级.md` §四 补一行：`p4/P4落地设计.md` + `p4/cards/**` + `p4/report/**` 已建立。
（这份索引已经漂移过两次，别让它第三次落后。）

---

## 二、为什么 Wave 2 是这四张（和你列的 T44/T47/T48/T49 不完全一样）

你原计划是「T44 播报下沉、T47 可观测性、T48 计划/预算、T49 性能」。核对代码后有三处必须调整：

| 调整 | 原因（实测） |
|---|---|
| **T49 挪到 Wave 3** | T49 的看门狗要改 `ai-python/app/core/orchestrator.py`，而 T47 的事件补发**也**要改同一个文件。两卡并行必然冲突。且性能基线应在功能稳定后测，否则测完 Wave 2 又作废 |
| **T47 拆成三张（E/F/G）** | 事件要发 `agent_message`（需 `message_id`）和 `report_ready`（需 `report_id`），而 `/callback/messages`、`/callback/reports` **都只返回 `ApiResponse`，没有 data**。没有 id 就发不出事件——这不是 Python 能自己解决的，必须 Java 先回传 id（照 `/callback/memories` 的先例）。所以拆成：前端 E、Python F、Java G |
| **T48 的计划确认并进 E** | 「错过 `plan_review` 就无法确认」可以**纯前端**修：`status==='waiting_input'` 且 `plan_steps` 非空 → 渲染待确认卡片，调既有 `confirm`。不需要新字段、不改契约，比原方案（`TaskDetail.plan_pending`）省一次 L1 变更 |

**结果**：Wave 2 **零契约破坏、零 DB 变更**；唯一的契约改动是 G 卡给两个回调补 `data`（只增，有先例）。

---

## 三、四卡总览与文件所有权

| 卡 | 角色 | 主题 | 独占文件 | 出口门禁 |
|---|---|---|---|---|
| **P4-D** | `AG-FE-TTS` | TTS 播报下沉全局 | `stores/tts.ts`(新)、`AppLayout.vue`、`Voice.vue`、`api/voice.ts`(仅追加) | 任务页能听到播报；`/voice` 只播一次；场景开关生效 |
| **P4-E** | `AG-FE-OBS` | 协作可观测性 + 待确认计划 | `api/message.ts`(新)、`api/workspace.ts`(新)、`Tasks.vue`、`Agents.vue`、`components/observability/**`(新) | 协作页签有真实数据；工作区可选可回显；waiting_input 可确认 |
| **P4-F** | `AG-PY-EVENTS` | 通信/简报事件通电 | `schemas/ws_events.py`、`core/comm/hub.py`、`core/orchestrator.py`、`tests/test_ws_events*` | 有 id 发一次且字段逐字对齐；无 id 不发 + warning |
| **P4-G** | `AG-JAVA-CB` | 回调回传 id + 预算核对 | `callback/**`、`tests/.../callback/**`、`java-api.yaml` 两处 | curl 返回 `data=id`；幂等同 id；预算结论有证据 |

**互斥核对**（这是能并行的唯一依据）：

- `Tasks.vue` / `Agents.vue` 只有 E 动；`AppLayout.vue` / `Voice.vue` 只有 D 动。
- `orchestrator.py` 只有 F 动；`wake.py` 是 Wave 1 A 卡的，本波**谁都不碰**。
- `contracts/**` 只有 G 动，且**只允许**两个 callback 的 200 响应。
- `router/index.ts` 本波**无人动**（B 卡已用完）。
- 四份报告路径互不相同。

**跨卡约定（必须两边一致）**：`/callback/messages` 与 `/callback/reports` 的 `data` 为 `integer(int64)`，
即新建（或幂等命中）的 `agent_messages.id` / `work_reports.id`。
G 负责产出，F 负责消费；F 拿不到就**不发事件**并记一条 warning，**不许伪造 id**。

---

## 四、四份投递包裹（复制对应那段，一次投一张）

### 4.1 【AG-FE-TTS】P4-D · 播报下沉

```
你是【AG-FE-TTS】，执行 P4 Wave 2 的 D 卡。

仓库：c:\Users\Lenovo\Desktop\Verbot
环境已就绪，不要自己起服务：Web 5175 / Java 8082 / Python 8000 / MySQL 3307 / Redis 6380
登录：demo / VerbotDemo2026!
查状态：.\scripts\stack.ps1 status

先读（全文）：doc/电子规划/p4/P4落地设计.md、doc/电子规划/p4/cards/P4-D-TTS.md
基线：npm run type-check = 0 error，不得回退。

【可写】frontend/src/stores/tts.ts（新增）、frontend/src/components/AppLayout.vue、
frontend/src/views/Voice.vue、frontend/src/api/voice.ts（仅追加导出/类型，不改既有签名）、
doc/电子规划/p4/report/P4-D-报告.md

【禁止】styles/**、theme.css、views/{Tasks,Dashboard}.vue、router/index.ts、api/auth.ts（只读）、
package.json、backend-java/**、ai-python/**、contracts/**

【任务】
1. 新建 stores/tts.ts：单一 WS 订阅 + 单一音频队列，暴露 init()/speak()/stop()/状态。
2. 开关读 getSettings()：tts_enabled、tts_volume、tts_scenes 的 error/waiting_input/done/status_change。
   场景关 → 不播且不进队列。
3. AppLayout 登录后 init()、卸载释放；未登录不订阅。
4. Voice.vue 改为复用 store，删掉本地 tts_request 订阅与重复的播放实现；「朗读这段」行为不变。
5. 队列：同时只播一条；上限 5 条，超出丢最旧并 console.warn（不静默丢）。
6. 首个用户手势前到达的播报进队列挂起，手势后放行；不得伪造播放成功。

【验收（贴原始输出）】
- type-check 0 error。
- /tasks 触发短任务到 done → 听到播报；同时开 /voice → 只播一次（Audio 元素计数证明）。
- tts_scenes.done=false → 不播；tts_enabled=0 → 四类全不播。
- tts_volume 0 与 100 时 audio.volume 读数不同。
- 控制台 0 error；package.json diff 为空。

【交付】doc/电子规划/p4/report/P4-D-报告.md
【上报】无手势时被完全拦截且队列解决不了、tts_request 的 session_id 无法定位目标、
Voice.vue 播报逻辑被其它页面依赖 → 停，上报，不自行扩展契约。
```

### 4.2 【AG-FE-OBS】P4-E · 协作可观测性 + 待确认计划

```
你是【AG-FE-OBS】，执行 P4 Wave 2 的 E 卡。

仓库：c:\Users\Lenovo\Desktop\Verbot
环境已就绪，不要自己起服务：Web 5175 / Java 8082 / Python 8000 / MySQL 3307 / Redis 6380
登录：demo / VerbotDemo2026!
查状态：.\scripts\stack.ps1 status

先读（全文）：doc/电子规划/p4/P4落地设计.md、doc/电子规划/p4/cards/P4-E-OBS.md
基线：npm run type-check = 0 error，不得回退。

【可写】frontend/src/api/message.ts（新增）、frontend/src/api/workspace.ts（新增）、
frontend/src/views/Tasks.vue、frontend/src/views/Agents.vue、
frontend/src/components/observability/**（新增）、doc/电子规划/p4/report/P4-E-报告.md

【禁止】router/index.ts、AppLayout.vue、Voice.vue、styles/**、theme.css、
api/task.ts（只读，类型不够就在本地声明）、package.json、backend-java/**、ai-python/**、contracts/**

【任务】
1. api/message.ts：listMessages(task_id?, workspace_id?, agent_id?, message_type?, status?, page, size)，
   类型严格对齐契约 MessageItem 的 15 个字段。
2. api/workspace.ts：listWorkspaces()。
3. Tasks.vue 详情加「协作」页签：按 task_id 查询、分页 20；卡片显示 from→to（agents 映射名字，
   查不到显示 #id）、message_type、status、purpose、时间、body 可展开。
4. 两种空态必须区分：① 该任务无通信；② 当前是父任务，子任务通信在各自任务下。不要伪造分组。
5. Agents.vue 表单加「工作区」下拉（提交 workspace_id），与既有 workspace_path 两个字段并存，
   界面写清区别。禁止把 workspaces 当路径选择器。
6. Tasks.vue 详情加「待确认计划」卡片：status==='waiting_input' 且 plan_steps 非空时渲染，
   可确认/驳回，调既有 POST /tasks/{id}/confirm（带 confirmed），成功后刷新。不改契约、不加后端字段。
7. 若 agent_message 事件已通电，订阅后只做增量提示；收不到就手动刷新，不伪造实时。

【验收（贴原始输出）】
- type-check 0 error。
- 跑一次 POST /tasks/{id}/supervise（两个子任务）→ 协作页签有真实记录。
  若库里只有一个 Agent，可在 demo 账号下真实新建第二个 Agent 用于联调，并在报告说明用了哪种方式。
- 两种空态各验一次。
- Agent 表单：选工作区 → 保存 → 刷新回显正确；workspace_path 未被覆盖。
- 关页面 → 用 plan 模式建任务 → 重开页面 → 详情出现「待确认计划」→ 确认后任务继续到终态。
- 控制台 0 error；git diff --stat 证明 api/task.ts 未改。

【交付】doc/电子规划/p4/report/P4-E-报告.md
【上报】/messages 字段不足以区分请求/响应/广播、父任务拿不到子任务 id 列表、confirm 返回 409 无业务码
→ 停，上报，不要自己拼假分组。
```

### 4.3 【AG-PY-EVENTS】P4-F · 事件通电

```
你是【AG-PY-EVENTS】，执行 P4 Wave 2 的 F 卡。

仓库：c:\Users\Lenovo\Desktop\Verbot
解释器：C:\Users\Lenovo\.conda\envs\verbot\python.exe
基线：pytest -q 以 P4-A 合并后实测值为准，不得低于 790，skipped 仍 3。

先读（全文）：doc/电子规划/p4/P4落地设计.md、doc/电子规划/p4/cards/P4-F-EVENTS.md、
contracts/ws/events.md §5.8 与 §5.9（字段已冻结，逐字对齐）

【可写】ai-python/app/schemas/ws_events.py、ai-python/app/core/comm/hub.py、
ai-python/app/core/orchestrator.py、ai-python/tests/test_ws_events*.py、doc/电子规划/p4/report/P4-F-报告.md

【禁止】contracts/**、frontend/**、backend-java/**、database/**、
ai-python/app/services/wake.py（P4-A 的范围）、app/routers/**

【任务】
1. WsMessageType 增加 AGENT_MESSAGE、REPORT_READY；修正枚举注释里「6 个取值」的过期说法。
2. 新增 build_agent_message / build_report_ready，字段逐字对齐契约：
   agent_message 的键名是 from / to（不是 from_agent_id）。
3. hub.py：JavaCallbackReporter 增加 user_id（build_communication_hub 已有，直接透传）；
   report() 成功后 send_to_user(user_id, event)。
4. orchestrator.py：persist_node 里 report_work_report 成功后 emit report_ready，沿用既有 _emit_* 写法。
5. id 只来自 Java 回调响应的 data。当前两个回调都不返回 data，P4-G 正在并行补。
   拿不到 id → 不发事件 + 一条 logger.warning（只打一次），报告里如实写「待 G 合并后联调」。
   严禁用 0 / -1 / 时间戳伪造 id。
6. fail-soft：emit 异常不得影响任务完成、不得改变事件顺序。

【验收（贴原始输出）】
- pytest 全量 ≥ 基线，0 failed，skipped 3；定向用例全绿。
- 单测：有 id → 恰好发一次且字段逐字一致；无 id → 不发且只有一条 warning；
  send_to_user 抛错 → 任务流程不中断。
- 若 P4-G 已合并：真机跑双 Agent 拆解收到 agent_message、跑完任务收到 report_ready；
  未合并则写「待联调」，不伪造。
- 既有 agent_status / task_progress / notification / tts_request 字段与顺序无变化。

【交付】doc/电子规划/p4/report/P4-F-报告.md
【上报】拿不到 user_id、单任务事件 >100 条、契约字段与实现模型冲突 → 停，上报。
```

### 4.4 【AG-JAVA-CB】P4-G · 回调回传 id + 预算核对

```
你是【AG-JAVA-CB】，执行 P4 Wave 2 的 G 卡。

仓库：c:\Users\Lenovo\Desktop\Verbot
环境已就绪，不要自己起服务：Java 8082 / Python 8000 / MySQL 3307 / Redis 6380
基线：mvn test = 159 tests / 0 failed，不得回退。
内部密钥从环境变量 X-Internal-Key 取，不要写进报告或代码。

先读（全文）：doc/电子规划/p4/P4落地设计.md、doc/电子规划/p4/cards/P4-G-CALLBACK.md，
以及 contracts/openapi/java-api.yaml 里 /callback/memories 的 200 响应（这是写法先例）

【可写】backend-java/src/main/java/com/verbot/callback/**、
backend-java/src/test/java/com/verbot/callback/**、
contracts/openapi/java-api.yaml（仅 callback/messages 与 callback/reports 两处 200 响应）、
doc/电子规划/p4/report/P4-G-报告.md

【禁止】task/**（只读核对）、ai-python/**、frontend/**、database/**、
contracts/** 的其它段落、common/**

【任务】
1. /callback/messages 返回 agent_messages.id；/callback/reports 返回 work_reports.id。
   Service 返回值 void → Long，Controller 包 ApiResponse<Long>，照 callbackMemory 的写法。
2. 契约两处 200 响应用 allOf: [ApiResponse, {data: integer(int64)}]，description 写明幂等分支返回首次 id。
3. 幂等分支必须返回首次落库的 id（不是 null、不是第二次的 id）。
4. 预算口径核对（先诊断后改）：比较 GET /tasks/{id}.tokens_used 与
   SELECT SUM(total_tokens) FROM llm_usage WHERE task_id=?；复现「done + 助手称已达预算上限」；
   能复现→给根因并只修明确 bug；不能复现→判定历史数据/已修复，不改代码，写证据。
5. mvn test 全绿，新增用例覆盖：正常返回 id、幂等重复投递同 id、id 为空时容错。

【验收（贴原始输出）】
- mvn test 全绿（159 + 新增），0 failures / 0 errors。
- curl（带 X-Internal-Key）：两个回调返回 data=id；同一 request_id 再投返回同一个 id。
- java-api.yaml 无悬空 $ref、无重复 operationId。
- 预算结论附 SQL 与任务 id，只写实测，不写"应该"。

【交付】doc/电子规划/p4/report/P4-G-报告.md
【上报】需要改表结构、request_id 幂等未生效、预算结论与前端重构 02 报告 §六-3 冲突 → 停，上报。
```

---

## 五、四卡合并后的联合验收（G2，人工）

| 步 | 动作 | 通过标准 |
|---|---|---|
| 1 | 四份报告的上报项逐条处理 | 无遗留未决策项 |
| 2 | 越界检查 + `git status` | 与 §三 白名单一致 |
| 3 | 回归三连 | pytest ≥ 基线、mvn 全绿、type-check 0 |
| 4 | **事件链真机验证**（D/E/F/G 的交叉点，只有合并后才成立） | 跑一次双 Agent 拆解：WS 收到 `agent_message`；任务结束收到 `report_ready`；`/tasks` 详情「协作」页签**自动增量**出现记录 |
| 5 | 播报只播一次（D + E 同开页面） | 任务页与 `/voice` 同时在线，终态只播一次 |
| 6 | 计划确认闭环（E） | 关页面 → 建 plan 任务 → 重开 → 确认 → 跑到终态 |
| 7 | 提交 + tag | `p4-w2` |

> 第 4 步是本波的**唯一交叉验证点**：D/E/F/G 单独看都能自证，只有四条链路同时在线时才能证明
> 「通信 → 事件 → 页面增量」真的通了。**别跳过它。**

---

## 六、Wave 3 预告（不派发，只登记）

| 卡 | 主题 | 为什么排在 Wave 3 |
|---|---|---|
| P4-H | 性能基线 + `executing` 看门狗（T49） | 要改 `orchestrator.py`，与 F 冲突；且基线应在功能稳定后测 |
| P4-I | 一键部署 + 演示数据（T50） | 依赖 Wave 1/2 全部落地后的真实启动链路 |
| P4-J | 答辩材料与演示脚本（T51） | 数字必须来自最终代码 |
| P4-K | P1 尾巴：产出二进制下载、API Key 模型编辑 | 后者其实**后端已支持**（`updateApiKey` 已存在），是纯前端缺口；二进制下载需新增契约端点，单独排 |

Wave 3 建议只排 **3 张并行 + 1 张收口**，把答辩缓冲留出来。
