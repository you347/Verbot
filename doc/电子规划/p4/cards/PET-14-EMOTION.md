# PET-14 · 闲聊模式按情绪标签驱动角色动作（AG-PET-EMOTION）

- 依据：`doc/电子规划/agent-system-audit-2026-11-11.md` §5（五维调研结论）、`doc/电子规划/agent-system-design-review.md` §7.4（动作设计）
- 仓库：`c:\Users\Lenovo\Desktop\Verbot`
- 交付物：`doc/电子规划/p4/report/PET-14-报告.md`（新建）
- 本卡只做「情绪标签 → 角色动作」这一条链路，**不修其它缺陷**；`agent-system-audit` 里的高危项是独立排期，别顺手改。

---

## 0. 前置事实（先读，读错会白干一轮）

1. **角色状态派发链路当前是断的**。`frontend/src/stores/pet.ts:60` 的 `dispatch()` 有定义，全项目**零调用方**；`desktop/src-tauri/src/pet.rs:559` 的 `pet_dispatch` 只在 Rust 定义 + `lib.rs:50` 注册；`frontend/src/views/PetWindow.vue:88` 的 `pet_state` 默认 `'idle'`。→ 浮窗现在永远是静止的 idle，**本卡第一件事是把链路接通**，不是只加一张映射表。
2. **没有情绪标签这回事**。全项目无结构化 emotion 定义；只有 `ai-python/app/schemas/voice.py:70`、`app/core/config.py:126` 的 TTS「自然语言控制语速与情绪」文本，与角色无关。
3. **没有「闲聊模式」实体**。`ai-python/app/core/intent.py:107` 只有 `chitchat` 这个**意图分类标签**；`app/core/prompts/intent.py:32` 定义它是「闲聊、打招呼，或无需任何工具即可直接回答的纯问答」。前端没有 mode 概念。本卡以 `intent == chitchat`（或 `command_mode == goal` 且意图为 chitchat）作为「闲聊模式」的唯一判据，**不新建模式状态机**。
4. **消息通道不用新增事件**。`contracts/ws/events.md` §4 事件 3 `conversation_message` 的 `metadata` 是 Optional 对象（`ai-python/app/schemas/ws_events.py:176`），前端 `frontend/src/ws/client.ts:88-92` 的 `ConversationMessageMetadata` 有 `[key: string]: unknown` 索引签名 → **契约结构不用改**，只在 `events.md §5.3` 的 metadata 说明里补一行白名单。
5. **Rust 不用改**。`pet_dispatch(state: String, ...)` 的 `state` 是自由字符串透传（`pet.rs:559-577`），新增状态值不触碰 Rust；`pet://state` 由 `app.emit_to` 发给 pet 窗口，`PetWindow.vue:262-268` 的 `on_pet_state` 只接受 `p.state in MAP` → **扩 MAP 即可**。
6. **动作能力有硬约束**。`frontend/src/components/VoiceAvatar.vue:237-240` 的注释写明：表情叠加层「只覆盖姿势表里已经存在的参数，不引入新参数」。所有情绪动作必须复用 `current`（`:125-146`）里已有的 20 个 Live2D 参数，不许凭空写模型没有的参数。
7. 现有动作资产：`AvatarState = idle/listening/thinking/speaking/error`（5 种）、`AvatarExpression = neutral/smile/sad`（3 种），`VoiceAvatar.vue:149-269` 的 `pose_of()` / `expression_of()` 是程序化参数姿势表；`PetWindow.vue:26-36` 的 `MAP` 把 9 个 `PetState` 映射成 `(state, expression, scanning)`。
8. **工作区有 100+ 行既有未提交改动**（HEAD `dde5507`），所有「git diff 只允许 N 个 hunk」的判据一律相对**开工前快照**判定，不是相对 HEAD。
9. 密钥：`ai-python/.env` 里 `DASHSCOPE_API_KEY` / `JWT_SECRET` 为空值，真实值在 Windows 用户环境变量。**只允许判断有没有，禁止读取或回显值**。
10. 服务：8000 FastAPI / 8082 Java / 5175 Vue / 3307 MySQL / 6380 Redis / 8002 RedisInsight；语音链路直连 8000 不经 8082。

> **【主控补记 2026-11-16】**
> 本卡 §0 写于 2026-11-11，以下前提已失效，Lane A 一律以 `PET-Wave4-派发说明.md` §2 修正表为准（来源：2026-11-16 对代码与 git 逐条复核，不看报告看代码）：
>
> | 卡内原文（§0/§1） | 2026-11-16 现采实况 | 处置 |
> |---|---|---|
> | §0-8「工作区有 100+ 行既有未提交改动（HEAD `dde5507`）」 | 现采 HEAD=`8a9ed25`；开工快照须**自己现采** `git status --short`，工作区里的既有改动属并行泳道（Lane B/C）合法改动，非历史脏区 | 快照现采，别照抄卡，也别据此判别人失败 |
> | §1「`orchestrator.py` 仅 `_emit_conversation_message` 的 assistant 调用点（约 `:576`）」 | 现采 `grep -n _emit_conversation_message` → assistant 调用点在 `orchestrator.py:730`（函数定义 `:1840`）；C1/A1 之后行号整体后移 | 按**符号名**定位，不按行号 |
> | §1 可写白名单**不含** `ai-python/tests/**` | 但 V-2 要求「12 条样本 + 贴 pytest 原始输出」→ 卡自相矛盾 | **由主控裁决追加** `ai-python/tests/test_emotion.py`（新建）进可写白名单（见下） |
> | §0-4/§1「`contracts/ws/events.md`」 | 该文件在**仓库根** `contracts/ws/events.md`（不在 `doc/` 下） | 别去 `doc/` 找 |
> | §0-2「全项目无结构化 emotion 定义」 | 现采仍成立：`frontend/src`、`ai-python/app`、`backend-java/src/main`、`contracts/**` grep `emotion` 0 命中 | 前提有效，照做 |
> | §0-5「Rust 零改动即可」 | 现采仍成立：`pet.rs:559` `pub fn pet_dispatch(state: String, …)` 自由字符串透传，`PetWindow.vue` 的 `MAP` 只需扩条目 | 前提有效；若发现必须改 Rust → 停手上报 |
>
> **可写白名单补记（由主控裁决追加）**：`ai-python/tests/test_emotion.py`（新建）纳入本卡可写白名单，用以满足 V-2「6 档各样本 + 未匹配回落 + pytest 原始输出」；此追加系修正原卡白名单与 V-2 的自相矛盾，不改变其余动作与判据。

---

## 1. 可写路径（白名单，除此之外一行不动）

- `ai-python/app/core/orchestrator.py` —— 仅 `_emit_conversation_message` 的 assistant 调用点（约 `:576`）与新增的情绪分类函数
- `ai-python/app/core/` 下新建 `emotion.py`（轻量规则分类器，独立文件）
- `contracts/ws/events.md` —— 仅 §5.3 的 `metadata` 说明补一行
- `frontend/src/ws/client.ts` —— 仅 `ConversationMessageMetadata` 补两个可选字段
- `frontend/src/stores/session.ts` —— 仅 `applyConversation()`（约 `:252`）增加派发调用
- `frontend/src/stores/pet.ts` —— 仅 `dispatch()` 增加情绪参数与映射
- `frontend/src/components/pet/types.ts` —— 扩 `PetState` 联合类型
- `frontend/src/views/PetWindow.vue` —— 扩 `MAP` + 回落定时器
- `frontend/src/components/VoiceAvatar.vue` —— 扩 `expression_of()`（只覆盖已有参数）
- `doc/电子规划/p4/report/PET-14-报告.md`（新建）

## 2. 禁止

- 改 `cards/**`、改其它 `report/PET-*.md` 的结论段、改 `ai-python/app/schemas/ws_events.py` 的字段结构
- 改 `desktop/src-tauri/**`（Rust 零改动是本卡前提）、改 `frontend/src/api/voice.ts`、`utils/audio.ts`
- **新增 WS 事件类型**或改事件信封 `{type,timestamp,data}`
- **为识别情绪增加任何 LLM 调用**（成本 + 不稳定 + 会改动现有回复链路）；本卡只做规则分类
- 起 mock / 替身服务、伪造真壳数据、用浏览器态截图冒充真机
- 改 `useDictation.ts` / `ComposerBar.vue` / `AppLayout.vue` 的既有行为；改 TTS 与播报链路
- 调系统缩放/分辨率、重启或 kill 任何服务、改端口占用
- 提交 / push

---

## 3. 动作

### 动作 1 · 定义情绪标签（白名单，先冻结再写代码）

| 标签 | 含义 | 典型触发 |
|---|---|---|
| `neutral` | 平静 / 无倾向 | 默认、未匹配、非闲聊 |
| `happy` | 开心 | 致谢、夸奖、好消息、正面语气词 |
| `excited` | 兴奋 | 感叹号密集、惊喜词、叠词 |
| `sad` | 低落 | 失落、抱歉、告别 |
| `worried` | 担心 / 紧张 | 疑问 + 负面词、出错、求助 |
| `shy` | 害羞 / 不好意思 | 被夸、客套、含糊语气 |

**硬约束**：只能是这 6 个；未匹配一律 `neutral`，**不许猜、不许扩标签**。分类规则表（关键词 + 标点权重）必须整张贴进报告，并说明「规则分类的局限」。

### 动作 2 · 后端下发（最小侵入）

- 新建 `app/core/emotion.py`：`classify_emotion(text: str) -> str`，纯规则、无 IO、无 LLM、O(n)。
- `orchestrator.py:576` 发 assistant 消息时，metadata 带：
  ```json
  {"mode": "chitchat", "emotion": "happy", "emotion_source": "rule"}
  ```
  `mode` 取当前任务的意图结果（`chitchat` 才带；非闲聊**不带 emotion 字段**，不是带 `neutral`）。
- `events.md §5.3` 的 metadata 说明补一行：`emotion` / `emotion_source` / `mode` 为可选扩展字段，取值白名单见 PET-14 卡；**不改事件总表、不改字段必填性**。
- 单测：6 档各 2 个样本 + 未匹配回落，贴 pytest 原始输出。

### 动作 3 · 接通派发链路（本卡最关键一步）

- `client.ts` 的 `ConversationMessageMetadata` 补 `mode?: string` / `emotion?: string` / `emotion_source?: string`。
- `session.ts::applyConversation()` 中，仅当 `role === 'assistant'` 且 `metadata.mode === 'chitchat'` 时调用 `pet.dispatch(...)`。
- **`pet.dispatch` 目前零调用方** → 这里就是它的第一个真实生产者。浏览器态（无 `__TAURI__`）沿用 store 既有 no-op，不抛错、不弹窗。
- 前端兜底：后端没带 `emotion` 时，用与后端**同一套规则**在本地推断并标记 `emotion_source: 'frontend_fallback'`，报告里如实写明「后端未下发，前端兜底」；**禁止把兜底写成后端已下发**。

### 动作 4 · 动作映射（Rust 零改动方案）

- `components/pet/types.ts` 的 `PetState` 扩 6 个情绪态：`emo_neutral / emo_happy / emo_excited / emo_sad / emo_worried / emo_shy`。
- `PetWindow.vue` 的 `MAP` 增 6 条，每条映射到现有 `AvatarState` + `AvatarExpression`：

  | 情绪态 | state | expression | 附加姿势方向（在 VoiceAvatar 内实现） |
  |---|---|---|---|
  | `emo_neutral` | `idle` | `neutral` | 保持默认 |
  | `emo_happy` | `idle` | `smile` | 轻微抬头、`ParamAngleZ` 正向小角度 |
  | `emo_excited` | `idle` | `smile` | 幅度更大的 `ParamAngleZ` + `ParamBodyAngleZ`，短促 |
  | `emo_sad` | `idle` | `sad` | 低头、`ParamEyeBallY` 负向 |
  | `emo_worried` | `thinking` | `sad` | 歪头 + 眉形内收 |
  | `emo_shy` | `idle` | `smile` | `ParamEyeLSmile/RSmile` 提高、`ParamAngleX` 侧偏 |

- `VoiceAvatar.vue` 的 `expression_of()` 扩分支实现上述「附加姿势」，**只覆盖 `current` 里已有的参数**（见前置事实 6）；`neutral` 仍返回 `{}`。
- 报告里贴每个情绪态的**参数目标值表**与真机读数，禁止只写「已实现」。

### 动作 5 · 优先级、打断与回落

- 优先级：`speaking > listening > thinking > 情绪态 > idle`。TTS 播报 / 听写进行中**不打断**，情绪动作排队或丢弃（二选一，报告写清选哪个及理由）。
- 情绪动作 `1.2s ~ 2.0s` 后自动回落 `idle`；连续新消息刷新定时器，不叠加。
- `prefers-reduced-motion: reduce` 时只切表情、不做姿势位移（沿用 `VoiceAvatar.vue:557` 的既有检测）。
- 冷却：同一情绪 10s 内最多触发 1 次，避免连续消息抖动。
- 卸载时清定时器，不许留下孤儿 timeout。

### 动作 6 · 边界与降级

- 非闲聊（任务模式）消息**不派发**情绪动作，避免和 `agent_status` / `task_progress` 的业务状态打架。
- 未知 / 非法 emotion 值 → 回落 `neutral`，记一条 warn，不抛异常。
- 浏览器直开（无 `__TAURI__`）→ 全链路 no-op，页面照常渲染。
- `pet://state` 事件丢失 / pet 窗口未就绪 → 不影响主窗口任何功能。

---

## 4. 验收（每条都要贴原始输出，不许只写「通过」）

| # | 判据 | 证据要求 |
|---|---|---|
| V-1 | 契约未破坏 | `events.md §5.3` 补行原文；`ws_events.py` 字段结构 git diff 为空 |
| V-2 | 后端 6 档分类 | 12 条样本的 `classify_emotion` 输出 + pytest 原始输出；未匹配回落 `neutral` |
| V-3 | 后端只在闲聊带 emotion | 造一条 chitchat、一条 complex_task，贴两条 `conversation_message` 的 `metadata` 原文 |
| V-4 | **派发链路真的接通** | `grep` 显示 `pet.dispatch` 有调用方；真壳上贴 `pet://state` 事件 payload 原文（含 state / text / turn_id） |
| V-5 | 6 档动作可区分 | 每档贴 Live2D 参数目标值 + 真机读数/截图；证明 6 档不是同一个表情 |
| V-6 | 回落与优先级 | 贴时间轴：t+0 触发、t+1.5s 回落 idle；speaking 期间新情绪不打断 |
| V-7 | 边界 | 非闲聊不派发、非法值回落、浏览器态 no-op，各贴一条原始输出 |
| V-8 | 类型检查 | `cd frontend; npm run type-check` 原始输出，EXIT=0 / 0 error |
| V-9 | 后端测试 | `pytest` 相关用例原始输出 |
| V-10 | 工作区自查 | 相对**开工前快照**的 `git status --short` 对比，确认只多出白名单文件；不提交不 push |

## 5. 上报主控（停手条件）

- 真壳起不来 / `pet://state` 收不到 → 停，如实写「环境阻塞，未联调」，不许用浏览器态冒充。
- 发现必须改 Rust 才能成立 → 停，交主控裁决（本卡默认 Rust 零改动）。
- 发现现有 20 个 Live2D 参数不足以区分 6 档 → 停，贴参数清单，不许引入模型没有的参数。
- 规则分类准确率明显不可用 → 只记录事实，不许擅自改成 LLM 分类（会突破本卡成本边界）。
