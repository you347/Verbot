# SE（Session Experience）派发说明 —— 会话体验七项 portfolio 落地

> 主控协调文档，**非 L2 真源**。契约真源永远是 `contracts/**` + `doc/架构决策记录.md`（ADR）+ `database/schema.sql`（L1）。
> 本说明只定义：波次 / 泳道 / 文件所有权矩阵 / 门禁 / 索引登记 / 全局硬约束 / 前提核定。
> 依据：用户 2026-11-20 七项 portfolio + 三项裁决（**改造进现有 Vue3+TS+Pinia**，不另起原生 JS；**bug 优先 · 设计文档 + 实现卡分层**；**契约先行 · 前后端同波并行 · 端到端真后端**）。
> 仓库：`c:\Users\Lenovo\Desktop\Verbot`。系列代号 **SE**，目录 `doc/电子规划/se/`，与 PET（桌宠支线）/ P6（CLC）区分。

---

## 0. 前提核定（取证结论，禁止推翻；卡内引用以此为准）

用户原始规格按「原生 JS + SSE + round-as-route + eventId/version/ROUND_SUPERSEDED」描述。**Verbot 现实不同**，逐项核定如下（证据为符号定位，行号近似，开工现采）：

| # | 用户规格前提 | Verbot 实测 | 处置 |
|---|---|---|---|
| P1 | 「发起对话 API Key 解密失败」是代码 bug | 根因是**密钥管理/运维**：`scripts/verify-runtime.ps1:94-97` 在 env 无 `API_KEY_SECRET` 时注入**进程内随机 256-bit 密钥**（每次重启都变，:1156 跑完清空）；加密时（`ApiKeyServiceImpl.create`）与解密时（`AgentServiceImpl.start` → `AesUtils.decrypt:119-141`）密钥不一致 → `decryptFailed():152-153` 抛 `INTERNAL_ERROR(50001,"API Key 解密失败")`。`CryptoConfig:47-48` 允许空密钥静默启动 | SE-1：代码侧补**可诊断性 + 稳定密钥供给路径 + 启动期告警**；是否设持久 env 密钥由**用户裁决**（上报条件） |
| P2 | 输入草稿是 threadId 分桶、含元数据、跨标签同步 | `ComposerBar.vue:635` `DRAFT_KEY='verbot.composer.draft'` 是**全局单例、纯文本**（无光标/附件/模型偏好），发送后**不清** localStorage（:467-474 emit 后 `text=''` 但 watch 仍写），无多标签同步，无两态 | SE-2 设计 sessionId 分桶草稿状态模型（纯设计文档）；实现并入 SE-5/SE-7F |
| P3 | 输入框两态自适应 | ComposerBar 当前**单态**（auto_resize :624-631 MAX_HEIGHT_PX=200），无收敛/展开两态 | SE-3 纯设计文档（状态机/时序/边界/验收），实现留未来卡 |
| P4 | 对话 Minimap 侧边轴 | **不存在** | SE-4 纯设计文档，实现留未来卡 |
| P5 | round-as-route 需改连续时间线 | **会话已连续**：`router/index.ts:50` `chat/:session_id → Dashboard.vue`（单页连续流）；只有**任务详情**是整页路由 `tasks/:task_id → Tasks.vue`(:73)。`session.ts:78` messages 已是跨任务流 | SE-5 不是「改路由」，而是**在已连续会话上补**：双仓（messages append-only + cards Map）/ 可寻址任务卡 / 详情抽屉（query `?task=` 非路径级）/ 轮次锚点导航 |
| P6 | SSE 归一化层 / eventId 去重 / version 单调 / ROUND_SUPERSEDED | **WebSocket 非 SSE**（`ws/client.ts` 单连接，重连全量恢复）。`task_progress` 有 `step_order/total_steps/progress/...`（events.md:77）但**无 version/eventId**。`conversation_message` 实时 id=0 占位、落库 id>0，`session.ts:52` 已按 id>0 去重。`task.ts:185 applyProgress` 已按 step_order 单调。**无 ROUND_SUPERSEDED 事件** | SE-0 契约冻结**定义映射**：card.version=本地单调计数；幂等键=(task_id,step_order,status) 元组去重集；乱序丢弃沿用 step_order 单调；ROUND_SUPERSEDED 映射到 retry/cancelled/mandate-revoked 或**新增 additive 事件**（需 AG-ARCH 批准） |
| P7 | clarify HITL 需新建挂起/续跑 | **已有可复用基座**：`orchestrator.py:503 interrupt()` + `:1496 _resume_task_graph` / `:1529 Command(resume=)` 同 thread_id + `:1769/:1799` Redis breadcrumb（`orchestrator:ctx:{task_id}`，7 天 TTL）跨重启恢复。plan 确认（await_confirmation_node）与 tool_permission 已用此模式 | SE-6B **复用** interrupt/resume/breadcrumb，不重造挂起机制；新增 clarify 评估器（纯函数）+ clarify 节点 + 三层记忆回写（复用 global_memories/agent_memories/ChromaDB） |
| P8 | running 中可输入 → outbox 队列 + steer | 当前**运行中锁输入**：`Dashboard.vue:369-385 composer_send_blocked`（SESSION_BLOCKING planning/executing/retrying）+ 后端 `sendSessionMessage` 返回 40001（`api/task.ts:283-330`）。**无 mid-run steering 注入** | SE-7F 解锁输入→session 级 outbox；SE-7B 在 ReAct `execute_node`(:677-750) **步骤边界**注入 steer（临界区延迟 APPLIED），maxSteerPerRun=5 |
| P9 | 原生 JS+CSS ES2022 zero types no 3rd-party，新建 *.js | 用户裁决**改造进现有 Vue3** | 全部 .ts/.vue：纯函数 reducer/评估器/CAS/merge 保持**纯函数零 IO 可 vitest 单测**，外包 Pinia store / Vue 组件 / composable。**不新增第三方依赖**（Vue 3.5.13 / Pinia 2.2.6 / Element Plus 2.8.8 / vitest 3.2.4 已在）。颜色走既有 CSS 变量，跟随暗/亮 |
| P10 | 「不改 SSE 归一化层外部接口」 | 对应 `ws/client.ts` 的 `WsEventType` 联合(:26-34) 与 `TaskProgressEventData`(:70-85)/`ConversationMessageEventData`(:101-109) | 新增事件/字段是 **additive**，由 SE-0 在 contracts 冻结后经 AG-ARCH 批准；既有 12 事件字段语义不动 |

**结论**：七项 = 1 个运维修复（SE-1）+ 3 份纯设计文档（SE-2/3/4）+ 1 个前端基座（SE-5）+ 2 组前后端实现（SE-6 clarify / SE-7 outbox+steer）。所有跨卡新接口先经 **SE-0 契约冻结（L1）**，新 WS 事件需 **AG-ARCH 批准**。

---

## 1. 波次 / 泳道 / 相位

```
Wave 1（4 泳道并行，互不重叠）
  ├─ SE-1  API Key 解密修复（Java + scripts + doc）        [实现·运维向]
  ├─ SE-2  sessionId 分桶草稿状态模型（design/*.md）        [纯设计]
  ├─ SE-3  输入框两态自适应（design/*.md）                  [纯设计]
  └─ SE-4  对话 Minimap 侧边轴（design/*.md）               [纯设计]
        │
   Gate G1（主控 + AG-ARCH）：SE-0 契约冻结
        │   消费 Wave1 设计文档 + SE-5/6/7 实现需求 → 定义 L1 变更
        │   新 WS 事件报批 AG-ARCH；索引 §四 登记 SE 系列
        ▼
Wave 2（1 泳道，基座）
  └─ SE-5  时间线 / 双仓 / 任务卡 / 详情抽屉 / 轮次导航（Vue3 Pinia）
        │
   Gate G2（主控）：verify SE-5 + 真壳验收（11 轮单页 / 幂等 / 抽屉零位移 / ↑↓ 锚点）
        ▼
Wave 3（4 泳道并行，FE+BE，新模块为主，共享文件主控集成）
  ├─ SE-6F  clarify 前端（clarify-card / clarify store slice / resume 归一化）
  ├─ SE-6B  clarify 后端（评估器纯函数 / clarify 节点 / 三层记忆回写 / Java endpoint）
  ├─ SE-7F  outbox 前端（message-queue store CAS/merge / queue-bar / steer-bridge / IndexedDB）
  └─ SE-7B  steer 后端（ReAct 边界 drain / 临界区协议 / maxSteer5 / Java endpoint）
        │
   Gate G3（主控）：orchestrator.py / Dashboard.vue / ComposerBar.vue 共享文件集成
        │           + 前后端联合真壳 E2E（clarify 挂起续跑 / steer 边界注入 / outbox flush）
        ▼
   收口：索引份数同步 + 验收记录归档 + 主控统一 commit（需用户显式授权）
```

**为什么 SE-0 在 Wave1 之后**：契约冻结需要 SE-2 的草稿分桶 schema、SE-3 的两态事件、SE-4 的 minimap 字段、以及 SE-5/6/7 的双仓/clarify/steer 接口需求作为输入。设计文档先行 → 契约一次冻结到位 → 实现波并行不返工（契约先行裁决）。SE-1 与契约无耦合，可最先落地。

---

## 2. 文件所有权矩阵（同波白名单互不重叠；共享文件主控集成）

| 卡 | 波次 | 独占可写（新建 N） | 共享/主控集成 | 交付物 |
|---|---|---|---|---|
| SE-1 | 1 | `backend-java/.../common/util/AesUtils.java`、`common/config/CryptoConfig.java`、`agent/service/AgentServiceImpl.java`（仅诊断/告警分支）、`scripts/verify-runtime.ps1`（仅密钥供给段）、`doc/电子规划/se/report/SE-1-报告.md`(N) | 无 | 修复 + 诊断 + 稳定密钥供给文档 |
| SE-2 | 1 | `doc/电子规划/se/design/SE-2-草稿状态模型.md`(N) | 只读 `ComposerBar.vue`/`session.ts`/`ui.ts` | 设计文档（TS 类型 + store/持久化伪码 + 切换时序 + 可测验收） |
| SE-3 | 1 | `doc/电子规划/se/design/SE-3-输入框两态.md`(N) | 只读 `ComposerBar.vue` | 设计文档（一句话哲学→状态机→两态信息架构→时序/防抖/优先级→边界→逐项可测标准） |
| SE-4 | 1 | `doc/电子规划/se/design/SE-4-Minimap.md`(N) | 只读 `Dashboard.vue`/`session.ts` | 设计文档（状态机/时序→映射策略与权衡→字段与缓存时机→边界→逐项可测验收） |
| SE-0 | G1 | `contracts/ws/events.md`、`contracts/openapi/java-api.yaml`、`contracts/openapi/python-internal.yaml`、`database/schema.sql`（如需）、`doc/架构决策记录.md`（新决策号 D40+）、`doc/文档索引与效力等级.md` §四 | **主控 + AG-ARCH** | L1 冻结 diff + AG-ARCH 批准记录 + 索引登记 |
| SE-5 | 2 | `frontend/src/stores/sessionCards.ts`(N)、`components/workbench/TaskCard.vue`(N)、`TaskDrawer.vue`(N)、`composables/useTurnNav.ts`(N)、`styles/session.css`(N)、`frontend/tests/se5-*.spec.ts`(N)；`Dashboard.vue`/`session.ts`/`router/index.ts`（仅基座接线 + 扩展点） | 无（基座独占） | 4+ 新模块 + import diff + 10 项实测表 + 纯函数单测 |
| SE-6F | 3 | `frontend/src/components/workbench/ClarifyCard.vue`(N)、`stores/clarify.ts`(N)、`utils/clarifyResume.ts`(N)、`frontend/tests/se6f-*.spec.ts`(N) | `Dashboard.vue`/`sessionCards.ts` 接线 = **主控 G3**（SE-5 预留插槽/inject 扩展点） | 新模块 + 源码门禁 + 10 项实测表（前端可测部分） |
| SE-6B | 3 | `ai-python/app/core/clarify_evaluator.py`(N)、`clarify.py`(N)、`ai-python/tests/test_clarify*.py`(N)、`backend-java/.../clarify/**`(N) | `orchestrator.py` 图接线 = **主控 G3**（交 hook 规格：函数名/插入点） | 评估器纯函数 + 节点 + 记忆回写 + Java endpoint + 单测 + hook 规格 |
| SE-7F | 3 | `frontend/src/stores/messageQueue.ts`(N)、`components/workbench/QueueBar.vue`(N)、`utils/steerBridge.ts`(N)、`styles/queue.css`(N)、`frontend/tests/se7f-*.spec.ts`(N) | `Dashboard.vue`/`ComposerBar.vue` 接线 = **主控 G3** | 新模块 + CAS/merge 纯函数单测 + 15 项实测表（前端可测部分） |
| SE-7B | 3 | `ai-python/app/core/steer.py`(N)、`ai-python/tests/test_steer*.py`(N)、`backend-java/.../steer/**`(N) | `orchestrator.py execute_node` 边界 hook = **主控 G3**（交 hook 规格） | drain 原子取 + 临界区协议 + maxSteer5 + Java endpoint + 单测 + hook 规格 |

**冲突规避铁律**：
- Wave3 四条 FE/BE 泳道**只新建模块 + 单测/源码门禁**，不直接改 `Dashboard.vue`/`ComposerBar.vue`/`orchestrator.py`/`sessionCards.ts`。这些共享文件的接线由**主控在 G3 统一集成**（参照 PET Wave7 phase2 D 集成模式）。
- SE-5 在基座里**预留扩展点**（任务卡内联插槽 / clarify 卡挂载点 / queue-bar 挂载点 / store patch 通道），使 Wave3 新模块即插即用，主控集成只加 import 行 + 挂载，不重写。
- 每条 BE 卡交付**hook 规格**（精确到函数名/插入点/调用签名），主控据此接线，避免子智能体互相改 orchestrator。

---

## 3. 全局硬约束（所有 SE 卡遵守，逐字）

1. **密钥**：`ai-python/.env` 的 `DASHSCOPE_API_KEY`/`JWT_SECRET` 空值，真实值在 Windows 用户环境变量；Java `API_KEY_SECRET` 同理。**只允许判断有没有，禁止读取或回显值**。**不得把任何 token/密钥写进 `.run/`、报告、卡面、commit**。（含 wincred 探针曾见的 gitee 凭据口令——禁止复现。）
2. **git**：子智能体**禁止 commit/push/stash/checkout/reset/clean**；提交由主控统一做，且**需用户显式授权**（"授权提交"仅覆盖既往波次，未来 commit/push 需新授权）。开工前现采 `git status --short` 作快照，白名单判定相对快照，不照抄卡内 HEAD。
3. **服务**：8000 FastAPI / 8082 Java / 5175 Vite / 3307 MySQL / 6380 Redis / Tauri 真壳。子智能体**禁止重启/kill 任何服务、禁止起真壳**（`npm run tauri dev` 与 Alt+Space 是单实例资源，真壳验收只由主控跑）。改 Python/Java 后 live 服务不热更，验收以 in-process pytest / vitest / 源码门禁为准；真壳 E2E 由主控在门禁跑。
4. **禁止 mock 冒充**：不起 mock 服务伪造真后端、不用浏览器态截图冒充真机、不伪造真壳数据。设计文档（SE-2/3/4）可含示意，但须标注「设计示意，非实测」。
5. **定位按符号名不按行号**；卡内行号为近似锚点，开工现采。
6. **测试不得 import `.vue`**（vitest 配置禁令）→ 组件卡用**源码门禁**（readFileSync + regex，参照 `pet-idle-emit.spec.ts`/`pet-login-recover.spec.ts`）；纯函数（reducer/评估器/CAS/merge/采样器）用**纯函数单测**。
7. **不新增第三方依赖**；不新增 LLM 调用（clarify 评估器是**纯规则/纯函数**，steer 是边界注入，均不得为判定额外调 LLM——参照 PET-14 情绪零 LLM 铁律）；颜色走既有 CSS 变量跟随暗/亮。
8. **D29**：禁止引用 `_L3归档_md/**` 编码。
9. **契约纪律**：改接口先改 `contracts/**`(L1) 再改代码；加字段三处同改 `schema.sql` + `java-api.yaml`（+ entity/mapper 如需）；新 WS 事件需 **AG-ARCH 批准**（events.md §1-3,6-7 冻结，新增是 additive）；改架构决策走 **ADR 新决策号（D40+）**；阶段开工先写 L2 冻结。
10. **不修 `test_wake.py` flake**（已知 timing-sensitive，披露不修）。
11. **不重建 `gen/schemas/capabilities.json`**（已是 `["main","pet"]`，禁止为对齐文档跑 cargo build 重写）；不碰 PET 物理输出参数白名单（SE 与 PET 无交集，但真壳集成时不得回归 PET-14 情绪链 / EMOTION_KEYS 归还 / gaze 门控 / greet）。
12. **遮罩禁令**：`.menu-scrim` z-index 只有 79；SE 抽屉/queue-bar/clarify 卡不得盖过 PET 浮窗与既有 scrim 层级。

---

## 4. 门禁（主控独占）

### Gate G1 · SE-0 契约冻结（Wave1 后）
> **结果（2026-11-20，已收口）**：**零新 WS 事件、零新 DB 列**；clarify/steer/superseded 走 metadata additive + 前端派生 + `/clarify` `/steer` 双仓端点 + Redis 三幂等键。冻结真源 = **ADR D58（§16.8）** + `report/SE-0-契约冻结.md`（AG-ARCH APPROVE_WITH_NOTES，N1/N2 已落实）。下列新事件候选为**冻结前规划语言**，与 D58 不一致处以 D58 为准。
- 消费 SE-2/3/4 设计文档 + SE-5/6/7 接口需求，产出 L1 冻结 diff：
  - **新 WS 事件**（additive，报 AG-ARCH）：`clarify_request`（Python→Vue，挂起澄清）、`run_steer_applied` / `run_steer_pending`（Python→Vue，插话生效/延迟）、`run_superseded`（可选，或映射既有终态——SE-0 裁决）。
  - **新 Java endpoint**：`POST /tasks/{id}/clarify`（resume）、`POST /tasks/{id}/steer`；**新 python-internal endpoint**：`POST /tasks/{id}/clarify`、`POST /tasks/{id}/steer`。
  - **conversation_message metadata 扩展**（additive，PET-14 已开 metadata 扩展先例）：`steered/queueId/atStep`、clarify `cardId/resumeToken/allowOther/defaultIfSkipped/assumptionNote`、`supersededBy`。
  - **双仓映射契约**：card.version 单调语义、task_progress 幂等键 (task_id,step_order,status)、乱序丢弃规则、ROUND_SUPERSEDED 映射。
  - **草稿分桶 schema**：sessionId 键形、元数据字段（text/cursor/attachments/mentions/slashCommand/workspace/model/mode/permission）、持久化层（localStorage vs IndexedDB）、多标签同步通道（storage event / BroadcastChannel）。
  - **resumeToken 幂等存储**：Redis breadcrumb 扩展 vs 新列（如新列 → schema.sql + java-api.yaml 三处同改）。
- AG-ARCH 批准记录落 `doc/架构决策记录.md` 新决策号；索引 §四 登记 SE 系列（见 §5）。
- **出口**：contracts diff 冻结、AG-ARCH 批准、索引登记完成 → 放行 Wave2。

### Gate G2 · SE-5 基座 verify + 真壳（Wave2 后）
- 10 项实测（见 SE-5 卡 §4）：11 轮单页可见可滚无翻页 / 同 TASK_PROGRESS×3 messages 长度不变 card.version+1 / 乱序 version 回退丢弃 / 抽屉开关 L1 clientWidth & scrollTop delta=0 / ↑↓ 落点误差≤8px 无中间轮闪烁 / 30s 流式非当前卡 re-render=0 / ROUND_SUPERSEDED 旧卡灰按钮禁内容可展 / 刷新快照一致 / 500 轮压测三实测值 / console errors=0 暗+亮截图。
- 真壳由主控跑（CDP 9222 WebView2）；子智能体只交 vitest + 源码门禁 + 浏览器态自测（标注非真壳）。
- **出口**：基座绿 + 扩展点就绪 → 放行 Wave3。

### Gate G3 · Wave3 集成 + 联合真壳 E2E
- 主控按 BE 卡 hook 规格接线 `orchestrator.py`（clarify 节点入图 / execute_node steer 边界）；按 FE 扩展点接线 `Dashboard.vue`/`ComposerBar.vue`/`sessionCards.ts`（只加 import + 挂载）。
- 联合真壳 E2E：clarify 全工具可解→无卡 / 记忆命中→不重复问 / 卡≤3 问 allowOther / 仅其他输入→newIntents 新轮 / 同 resumeToken×3 幂等 / 挂起期间会话仍可发 / worker 退出→token 续跑 / 跳过→默认+assumptionNote / 2 轮强制降级；outbox 运行中连发 5→queue5 按 seq flush / 第 3 条 steer→下一步边界生效 badge / 临界区 steer→pending 延迟 APPLIED / flush+recall CAS 竞态 100×无既 sent 又 recalled / 同 clientMessageId×3 幂等 / 附件+@ref+workspace 撤回全元数据 / 非空草稿 append 不覆盖 / 删除 5s undo / run fail 队列保留 / 刷新恢复 steering→queued / 拖拽暂停 flush / 5 steer 后第 6 拒绝 / queue 增删 chat scrollTop delta=0 / 200 项压测三实测。
- **出口**：前后端端到端真后端绿 + console errors=0 + 暗/亮截图 → 收口。

---

## 5. 索引登记（G1 出口必做，主控）

在 `doc/文档索引与效力等级.md` §四「L2 阶段落地设计清单」表追加（份数现采 `ls`，不抄旧数字）：

```
| `doc/电子规划/se/SE-派发说明.md` | SE 会话体验（2026-11-20） | **派发说明，非 L2**（七项 portfolio：1 运维修复 SE-1 + 3 纯设计 SE-2/3/4 + 1 前端基座 SE-5 + 2 组前后端 SE-6/7；波次/泳道/所有权矩阵/门禁 G1-G3/前提核定 P1-P10） |
| `doc/电子规划/se/cards/SE-*.md` | SE 任务卡（SE-0~SE-7，共 N 张；SE-0 契约冻结 / SE-1 APIKEY / SE-2 DRAFT / SE-3 COMPOSER / SE-4 MINIMAP / SE-5 TIMELINE / SE-6F/6B CLARIFY / SE-7F/7B OUTBOX-STEER） | **L2 附件**（七段式任务书；设计卡只产 design/*.md，实现卡改造进 Vue3+TS+Pinia，新接口先经 SE-0 L1 冻结 + AG-ARCH） |
| `doc/电子规划/se/design/SE-2/3/4-*.md` | SE 设计基线（Wave1 产出） | **L2 附件 · 派生设计，非真源**（跨卡契约只引用 contracts/**，不重新定义字段；含「设计示意非实测」标注） |
| `doc/电子规划/se/report/**` | SE 执行报告（现采 N 份） | **执行报告，非 L2**（取证原文与结论；冲突以 contracts/** 与 cards/** 为准；git 是 commit 真源） |
```

SE-0 若新增 ADR 决策号（D40+），同步在 ADR §十四 修订历史留痕。

---

## 6. 停手与回报（所有卡通用）

任一卡触发以下条件 → **立即停、保留现场、回报主控**，不自行扩白名单 / 改冻结契约 / 起服务 / commit：
- 白名单越界、需改 SE-0 冻结契约、需碰共享文件（Dashboard/ComposerBar/orchestrator/sessionCards）而本卡非基座/集成相位。
- 需新增第三方依赖、需新增 LLM 调用、需改既有 12 WS 事件字段语义、需改 PET 链。
- 需读取/回显密钥值、需重启/kill 服务、需起真壳。
- 前提被实测推翻（如 interrupt 基座不可复用、step_order 非单调、metadata 不可扩展）→ 贴证据交主控裁决，不蒙混。
- SE-1 若需设持久 env 密钥 / 改密钥供给策略 → 上报用户裁决（不自行写死密钥）。

---

## 7. 交付约定（主控 vs 子智能体）

- **主控（本会话）**：起草卡面 + 派发提示词；G1 契约冻结（+AG-ARCH 报批）；G2/G3 共享文件集成 + 真壳验收；收口索引同步 + 统一 commit（**需用户显式授权**）。
- **子智能体**：只改白名单内文件；交执行报告（取证原文，每条验收贴原始输出不许只写「通过」）；不 commit/不重启/不起真壳；停手回报。
- **用户**：派发卡（复制 §8 投递包裹）或说「执行派发提示词」让主控亲自实施；裁决 SE-1 密钥策略 / AG-ARCH 新事件批准；显式授权 commit/push。

---

## 8. Wave1 投递包裹（可直接复制给子智能体；详见各卡）

> 四泳道并行，白名单互不重叠。子智能体先读 `doc/电子规划/se/SE-派发说明.md` §0/§3/§6 + 本卡，再开工。

- **Lane SE-1**（实现·运维向）：投 `cards/SE-1-APIKEY.md`。修复 API Key 解密失败的可诊断性 + 稳定密钥供给 + 启动告警；密钥策略上报用户。
- **Lane SE-2**（纯设计）：投 `cards/SE-2-DRAFT-MODEL.md`。产 `design/SE-2-草稿状态模型.md`，零源码改动。
- **Lane SE-3**（纯设计）：投 `cards/SE-3-COMPOSER-2STATE.md`。产 `design/SE-3-输入框两态.md`，零源码改动。
- **Lane SE-4**（纯设计）：投 `cards/SE-4-MINIMAP.md`。产 `design/SE-4-Minimap.md`，零源码改动。

Wave1 收口 → 主控跑 G1（SE-0 契约冻结）→ 放行 Wave2（SE-5）→ G2 → Wave3（SE-6F/6B/7F/7B）→ G3 → 收口。