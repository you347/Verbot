# PET-14 报告 · 闲聊情绪标签 + 接通 `pet://state` 生产者（AG-PET-EMOTION）

- Wave 4 · **Lane A** · 编制 2026-11-16
- 任务书：`doc/电子规划/p4/cards/PET-14-EMOTION.md`（§0 前提以卡末「主控补记 2026-11-16」的 6 条修正表为准）
- 契约最高效力：`doc/电子规划/p4/悬浮助手-升级设计.md` §5（跨卡冻结契约）
- 派发纪律：`doc/电子规划/p4/PET-Wave4-派发说明.md` §2（前提修正）§4（所有权矩阵）§7（停手条件）§8（证据纪律）
- 代码实现由上一棒智能体完成（未提交），**本报告只做复跑与验收**，未重写功能代码。
- 交付物：本文件（新建）。

## 0. 结论速览

| # | 判据 | 判定 | 证据等级（派发说明 §8 四级） |
|---|---|---|---|
| V-1 | 契约未破坏 | **通过** | 自动断言 + 静态阅读 |
| V-2 | 后端 6 档分类 | **通过** | 自动断言（`test_emotion.py` 49 例全绿） |
| V-3 | 后端只在闲聊带 emotion | **部分通过**（替身级/mock，非真链路） | 自动断言（monkeypatch 替身） |
| V-4 | 派发链路真接通 | **部分通过**；真壳 payload **待主控 G-5** | grep 静态 + 真机待跑 |
| V-5 | 6 档动作可区分 | **部分通过**（参数目标值表已核）；真机读数 **待主控 G-5** | 静态阅读 + 真机待跑 |
| V-6 | 回落与优先级 | **部分通过**（代码与时序常量已核）；时间轴与「speaking 不打断」真机 **待 G-5** | 静态阅读 + 真机待跑 |
| V-7 | 边界 | **部分通过**：后端侧有自动断言；前端侧（非法值/浏览器 no-op）只有静态阅读 | 混合 |
| V-8 | 类型检查 | **通过**（`EXIT=0`，0 error） | 自动断言（编译器） |
| V-9 | 后端测试 | **通过**（49 例全绿；全量与基线一致，唯一失败是既有 flake） | 自动断言 |
| V-10 | 工作区自查 | **通过**（相对开工快照只多出 10 个 Lane A 白名单文件；本文件是第 11 个） | 静态阅读 |

**一句话结论**：情绪标签链路（后端规则分类 → `conversation_message.metadata` → 前端 `pet.dispatch` → `emo_*` 浮窗态 → Live2D 叠加层）在**代码与单测层面完整成立**，`pet.dispatch` 历史上第一个真实生产者已落在 `frontend/src/stores/session.ts:292`；但**真壳侧（V-4/V-5/V-6 的实测部分）本环境不可跑**，一律标「待主控 G-5」，未达成项集中在 §5。另发现 **2 个实现缺陷**（§4.7、§4.8），未擅自修改。

---

## 0.1 复跑环境（含一条必须如实说明的时点变化）

| 项 | 值 |
|---|---|
| 解释器 | `py -3.14` → Python 3.14.7，pytest-9.2.0 |
| npm | `D:/Nodejs/npm.cmd`（`type-check` = `vue-tsc --noEmit`） |
| 报告开工时 HEAD | `40c2bf4 merge: P6/A1 工具结果入 append-only 账本（折叠的可回溯依据）` |
| 报告复跑期间 HEAD | **已前进到 `1dc99ec`**（主控并行提交了 5 个 commit：`e44b804` PET-15 / `c3c24bd` Wave4 卡与派发说明 / `4e31039` PET-16 / `44e9d02` PET-17 / `1dc99ec` PET-18 立卡） |
| 该 5 个 commit 是否触碰 Lane A 文件 | **否**。逐条核对：`git diff --name-only 40c2bf4..HEAD` 共 18 个文件，全部属 Lane B/C/D 与 `doc/`，**Lane A 的 10 个产出文件一个都不在里面**，故本报告贴出的 diff 在两个 HEAD 上内容一致 |
| 真壳 | **未起**（`npm run tauri dev` 属主控 G-5 独占资源，派发说明 §4 纪律 3） |
| `.env` / 密钥 | 未读取、未回显（卡 §0-9） |

现采快照（`.run/wave4-A-report.txt`，gitignore 目录，不影响 V-10）：

```
# HEAD: 1dc99ec docs(pet18): 立前端测试底座卡（vitest@3.2.4 钉 Vite5 + 情绪词表前后端一致性）
# 命令：git status --short
 M ai-python/app/core/orchestrator.py
 M contracts/ws/events.md
 M frontend/src/components/VoiceAvatar.vue
 M frontend/src/components/pet/types.ts
 M frontend/src/stores/pet.ts
 M frontend/src/stores/session.ts
 M frontend/src/views/PetWindow.vue
 M frontend/src/ws/client.ts
?? ai-python/app/core/emotion.py
?? ai-python/tests/test_emotion.py
```

（对比 §4 开工快照 `.run/wave4-A.txt` 里的 16 条：Lane B/C/D 的改动此刻已被主控提交，所以工作区**只剩 Lane A 的 10 项**——这正是 V-10 想要的干净状态。）

---

## 1. Lane A 改动清单（现采 `git diff --numstat`）

| 文件 | 插入 | 删除 | `--stat` 合计 | 关键符号 |
|---|---|---|---|---|
| `ai-python/app/core/emotion.py` | 新建 | — | 178 行 | `EMOTION_LABELS` `classify_emotion` `normalize_emotion` |
| `ai-python/tests/test_emotion.py` | 新建 | — | 266 行 / 49 例 | V-2/V-3/V-7 断言 |
| `ai-python/app/core/orchestrator.py` | 30 | 1 | 31 | `:733` assistant 发送点、`:1845` `_chitchat_metadata()` |
| `contracts/ws/events.md` | 7 | 0 | 7 | `:194-199` §5.3 metadata 扩展字段说明 |
| `frontend/src/ws/client.ts` | 6 | 0 | 6 | `ConversationMessageMetadata` 三个可选字段 |
| `frontend/src/components/pet/types.ts` | 11 | 0 | 11 | `PetState` 扩 6 个 `emo_*`、新增 `PetEmotion` |
| `frontend/src/stores/pet.ts` | 118 | 3 | 121 | `:36 EMOTION_LABELS`、`:41 EMOTION_PET_STATE`、`:55 BUSY_STATES`、`:58 is_interruptible`、`:63 to_emotion`、`:91 classify_emotion_local`、`:145 dispatch()`、`:175 dispatch_emotion()` |
| `frontend/src/stores/session.ts` | 40 | 0 | 40 | `:260`/`:273 dispatch_pet_emotion()`、**`:292` 第一个生产者** |
| `frontend/src/views/PetWindow.vue` | 126 | 5 | 131 | `:40 MAP`（15 条）、`:65 EMOTION_HOLD_MS`、`:68 EMOTION_COOLDOWN_MS`、`:71 EMOTION_BLOCKED_STATES`、`:148 provide`、`:166 fall_back_to_idle`、`:178 try_emotion`、`:368 on_pet_state` |
| `frontend/src/components/VoiceAvatar.vue` | 97 | 5 | 102 | `:287 inject`、`:293 POSTURE_PARAMS`、`:310 emotion_of()`、`:498/:579` 三层叠加合并、`:520` excited 摆动、`:597` watch |

> 与主控简报的数字核对：主控给的 per-file 数字（`+31/-1`、`+121/-4`、`+131/-6`、`+102/-6`）是 `git diff --stat` 的**合计变更行数**；拆成插入/删除后真实值是 `30/1`、`118/3`、`126/5`、`97/5`。**总量一致，无实质差异**，只是标注口径不同。

---

## 2. 逐条验收

### V-1 · 契约未破坏 → **通过**

**(a) `contracts/ws/events.md` §5.3 补行原文**（`:194-199`，7 行，全部是引用块，未动表格与字段必填性）：

```markdown
> **PET-14 扩展字段（2026-11-16，Wave 4 Lane A）**：`metadata` 另可携带三个**可选**扩展字段
> `mode`（当前仅 `"chitchat"`）、`emotion`（取值白名单固定 6 个：`neutral` / `happy` / `excited` / `sad` / `worried` / `shy`，
> 未匹配一律 `neutral`）、`emotion_source`（`"rule"` = 后端规则分类；`"frontend_fallback"` 只可能出现在前端本地记账，**不会**经本事件下发）。
> 仅 `role == "assistant"` 且意图为闲聊时携带；**非闲聊消息不带 `emotion` 字段**（不是带 `neutral`）。
> 本节只是补白名单说明：**事件总表（§4）、字段必填性与信封 `{type,timestamp,data}` 均未改动**，
> `ai-python/app/schemas/ws_events.py` 的字段结构亦零改动。依据：`doc/电子规划/p4/cards/PET-14-EMOTION.md` 动作 2。
```

**(b) 零改动自证（原始输出）**：

```
$ git diff --stat -- ai-python/app/schemas/ws_events.py
（空）
$ git diff --stat -- desktop/
（空）
```

`ws_events.py:176` 的 `metadata: Optional[dict[str, Any]]` 保持原样——三个新字段是 dict 的自由键，**不需要**动 pydantic 模型；`desktop/` 零 diff 说明「Rust 零改动」前提成立（卡 §0-5 / 派发说明 §2 第 6 行）。

**(c) 信封结构未变的实跑证据**（一次性脚本 `.run/pet14-event-dump.py`，复用 `test_emotion.py` 的替身装配）：

```
########## intent=chitchat · 全部 conversation_message 事件原文 ##########
{"type": "conversation_message", "timestamp": "2026-11-16T13:55:39.403Z", "data": {"session_id": "sess-pet14", "task_id": 4242, "agent_id": 1, "role": "user", "content": "在吗", "metadata": null}}
{"type": "conversation_message", "timestamp": "2026-11-16T13:55:39.413Z", "data": {"session_id": "sess-pet14", "task_id": 4242, "agent_id": 1, "role": "assistant", "content": "不客气，能帮上你我也很开心。", "metadata": {"mode": "chitchat", "emotion": "happy", "emotion_source": "rule"}}}

########## intent=complex_task · 全部 conversation_message 事件原文 ##########
{"type": "conversation_message", "timestamp": "2026-11-16T13:55:39.414Z", "data": {"session_id": "sess-pet14", "task_id": 4242, "agent_id": 1, "role": "user", "content": "在吗", "metadata": null}}
{"type": "conversation_message", "timestamp": "2026-11-16T13:55:39.414Z", "data": {"session_id": "sess-pet14", "task_id": 4242, "agent_id": 1, "role": "assistant", "content": "已完成三份报告的整理，正在汇总数据。", "metadata": null}}
```

顶层键恒为 `{type, timestamp, data}`，未新增事件类型（卡 §2 禁止项 / 派发说明 §7 停手条件均未触发）。

**证据等级**：`data` 事件体由真实 `build_conversation_message`（`ws_events.py:319`）构造，但**投递用替身连接管理器**——传输层是 mock，事件结构是真代码。

---

### V-2 · 后端 6 档分类 → **通过**

#### 2.1 规则表全文（`ai-python/app/core/emotion.py` 逐字粘贴）

优先级常量与词表（`:57-94`）：

```python
#: 担心 / 紧张 / 出错 / 求助
_WORRIED: Final[tuple[str, ...]] = (
    "怎么办", "咋办", "出错了", "出问题了", "报错", "失败", "有问题", "不对劲",
    "坏了", "糟了", "完了", "担心", "紧张", "害怕", "不安", "焦虑", "急死",
    "求助", "帮帮我", "救命", "不会吧", "error", "failed", "broken",
)

#: 低落 / 致歉 / 告别
_SAD: Final[tuple[str, ...]] = (
    "难过", "伤心", "失落", "郁闷", "沮丧", "失望", "难受", "无聊", "没意思",
    "唉", "好累", "累了", "对不起", "抱歉", "遗憾", "可惜", "再见", "拜拜",
    "下次聊", "先走了", "哭了", "想哭", "惨", "sad", "upset",
)

#: 害羞 / 客套 / 含糊语气
_SHY: Final[tuple[str, ...]] = (
    "害羞", "不好意思", "羞涩", "过奖", "哪里哪里", "夸张了", "低调",
    "偷偷", "捂脸", "别夸", "唔", "呃", "emm", "嗯哼", "shy",
)

#: 惊喜词（感叹号密集与叠词另算，见 ``classify_emotion``）
_EXCITED: Final[tuple[str, ...]] = (
    "哇", "天哪", "我的天", "我去", "竟然", "居然", "太棒了", "太开心",
    "激动", "惊喜", "绝了", "冲呀", "冲啊", "万岁", "yay", "wow", "amazing",
)

#: 致谢 / 夸奖 / 好消息 / 正面语气词
_HAPPY: Final[tuple[str, ...]] = (
    "谢谢", "感谢", "多谢", "辛苦了", "真棒", "好棒", "不错", "厉害",
    "赞", "优秀", "喜欢", "开心", "高兴", "满意", "太好了", "好耶",
    "完美", "靠谱", "给力", "thanks", "great", "nice",
)

#: 感叹号密集判定阈值：同一句里出现 ≥2 个感叹号即视为兴奋
EXCLAMATION_THRESHOLD: Final[int] = 2

#: 叠词判定正则（阈值 3 = 首字符 + 连续 2 次）
REDUPLICATION_THRESHOLD: Final[int] = 3
_EXCLAMATION_CHARS: Final[frozenset[str]] = frozenset("!！")
_NON_REDUPPLICATING: Final[frozenset[str]] = frozenset(
    " \t\r\n,.!?;:、。，！？；：…—-·~～\"'“”‘’()（）[]【】*"
)
_REDUPLICATION_RE: Final[re.Pattern[str]] = re.compile(
    rf"(.)\1{{{REDUPLICATION_THRESHOLD - 1},}}"
)   # 编译结果 ==  (.)\1{2,}
```

分组条数（现采）：`_WORRIED` 24 / `_SAD` 25 / `_SHY` 15 / `_EXCITED` 17 / `_HAPPY` 22，合计 **103 条**。

判定主链原文（`:128-168`，优先级 `worried > sad > shy > excited > happy > neutral` 与「命中第一组即返回」都在这里）：

```python
def classify_emotion(text: str) -> str:
    if not isinstance(text, str) or not text.strip():
        return DEFAULT_EMOTION

    lowered = text.lower()

    # 1) 担心 / 出错 / 求助
    if any(keyword in lowered for keyword in _WORRIED):
        return "worried"
    # 2) 低落 / 致歉 / 告别
    if any(keyword in lowered for keyword in _SAD):
        return "sad"
    # 3) 害羞 / 客套 / 含糊
    if any(keyword in lowered for keyword in _SHY):
        return "shy"

    # 4) 兴奋：惊喜词 / 感叹号密集 / 叠词
    exclamation_count = 0
    for ch in lowered:
        if ch in _EXCLAMATION_CHARS:
            exclamation_count += 1
    if (
        any(keyword in lowered for keyword in _EXCITED)
        or exclamation_count >= EXCLAMATION_THRESHOLD
        or _has_reduplication(lowered)
    ):
        return "excited"

    # 5) 开心：致谢 / 夸奖 / 好消息 / 正面语气词
    if any(keyword in lowered for keyword in _HAPPY):
        return "happy"

    # 6) 未匹配 → neutral（不猜）
    return DEFAULT_EMOTION
```

排序理由（代码 `:50-54` 自带注释，照录）：worried 最先（求助被读成低落会误判）、sad 先于 shy（「对不起，搞砸了」是致歉不是害羞）、excited 先于 happy（感叹号/叠词是更强信号）、happy 兜底（正面词覆盖面最广）。

取值域封闭（`:35-45`）：`EMOTION_LABELS = ("neutral","happy","excited","sad","worried","shy")`、`DEFAULT_EMOTION = "neutral"`、`normalize_emotion()` 对域外一律回落 `neutral`——**没有第 7 个标签**，符合卡 动作 1 硬约束。

#### 2.2 12 条样本的 `classify_emotion` 输出（现采）

```
EMOTION_LABELS = ('neutral', 'happy', 'excited', 'sad', 'worried', 'shy')
expect=happy    got=happy    OK  | 不客气，能帮上你我也很开心。
expect=happy    got=happy    OK  | 这次的结果我很满意，辛苦啦。
expect=excited  got=excited  OK  | 哇，一次就跑通了，太棒了！！！
expect=excited  got=excited  OK  | 天哪，居然是第一名，哈哈哈哈
expect=sad      got=sad      OK  | 唉，这次没帮上你，心里有点失落。
expect=sad      got=sad      OK  | 对不起，让你白等这么久，我先走了。
expect=worried  got=worried  OK  | 这里又报错了，怎么办？
expect=worried  got=worried  OK  | 我有点担心这个方案会失败。
expect=shy      got=shy      OK  | 哎呀，被你这么一说我都不好意思了。
expect=shy      got=shy      OK  | 唔……过奖了，我还有点害羞。
expect=neutral  got=neutral  OK  | 工作区里共有 3 个 Markdown 文件。
expect=neutral  got=neutral  OK  |
unmatched fallback:
  'neutral' <- '今天的天气是多云，气温 12 到 18 度。'
  'neutral' <- '我已经把文件移动到 output 目录了。'
  'neutral' <- '   '
  'neutral' <- '42'
```

#### 2.3 pytest 原始输出（全绿）

```
$ cd ai-python && PYTHONIOENCODING=utf-8 py -3.14 -m pytest -q tests/test_emotion.py
.................................................                        [100%]
49 passed, 13 warnings in 1.50s
```

逐条名单（`-v`，节选关键断言，完整 49 条见 §6 复跑命令）：

```
tests/test_emotion.py::test_classify_emotion_six_labels[happy-0] PASSED  [  2%]
… （happy/excited/sad/worried/shy/neutral 各 2 条，共 12 例）
tests/test_emotion.py::test_unmatched_falls_back_to_neutral[   ] PASSED  [ 30%]
tests/test_emotion.py::test_unmatched_falls_back_to_neutral[42] PASSED   [ 32%]
tests/test_emotion.py::test_label_domain_is_closed[text0..text12] PASSED [ 34%-57%]  (13 例)
tests/test_emotion.py::test_classify_emotion_is_pure_and_io_free PASSED  [ 61%]
tests/test_emotion.py::test_non_string_input_returns_neutral PASSED      [ 63%]
tests/test_emotion.py::test_normalize_emotion_rejects_out_of_domain[joy|NEUTRAL||angst|None|3|raw6] PASSED [ 65%-77%] (7 例)
tests/test_emotion.py::test_normalize_emotion_passes_valid_labels[neutral..shy] PASSED [ 79%-89%] (6 例)
tests/test_emotion.py::test_chitchat_reply_carries_emotion_metadata PASSED [ 91%]
tests/test_emotion.py::test_complex_task_reply_carries_no_emotion_field PASSED [ 93%]
tests/test_emotion.py::test_user_message_never_carries_emotion PASSED    [ 95%]
tests/test_emotion.py::test_missing_intent_result_is_not_chitchat PASSED [ 97%]
tests/test_emotion.py::test_classifier_failure_does_not_break_reply PASSED [100%]
======================= 49 passed, 13 warnings in 1.58s =======================
```

13 条 warnings 全部来自 `langsmith/_internal/_beta_decorator.py:92` 的 `DeprecationWarning: 'asyncio.iscoroutinefunction' is deprecated`（第三方库，与本卡无关，基线同样存在）。

#### 2.4 规则分类的局限（卡 动作 1 明要求，不粉饰）

分类器是**纯词袋 + 标点计数**，因此：

1. **不看上下文**：只在 `text.lower()` 里做子串包含（`keyword in lowered`），没有句法、没有窗口、没有分词。
2. **不识别否定**：现采探针
   ```
   happy    <- 我完全不开心。            （「开心」命中，否定词「不」被忽略）
   neutral  <- 这一点都不棒，说实话很一般。  （「真棒/好棒」都没命中，反因词表缺口落 neutral）
   ```
3. **不识别反讽**：现采探针
   ```
   happy    <- 谢谢你，才怪。
   ```
4. **命中第一组即返回 → 结果由优先级表决定，不由语义强度决定**：现采探针
   ```
   shy      <- 别夸我了，你夸得我都不好意思了，谢谢你。   （shy 在 happy 之前，致谢被吞）
   worried  <- 唉，又是失败的一天……加油！               （「失败」命中 worried，「唉」的失落被吞）
   ```
5. **子串误伤风险**：词表里「惨」「赞」「唉」这类单字词是子串匹配，「资料很充实」不含「惨」但「凄惨」会命中；`emm`/`呃` 这类含糊语气词容易在正常陈述里出现。现采 7 条探针没有暴露误伤，但**这是词的固有属性，不是测试覆盖出来的安全性**。
6. **因此本卡的诚实结论**：这套规则**只保证 6 档「有区分度」，不保证「准」**。`emotion.py` 的模块 docstring（`:20-22`）自己也写了同一句话，代码与判据没有互相伪装。
7. **卡 §5 停手条件「规则分类准确率明显不可用 → 只记录事实，不许擅自改成 LLM 分类」**：本次**未触发停手**——上面 4 条探针证明它有系统性偏差，但偏差方向是「过度乐观」（否定/反讽判 happy），不是「全瞎猜」；12 条正例 + 4 条回落全部符合预期。是否升级为 LLM 属主控排期决策，本卡不动。

> **补充发现（不在卡里，据实上报）**：`ai-python/app/core/intent.py:140` 有 `_DEGRADED_INTENT: str = "chitchat"`——**意图分类降级/失败时的兜底标签就是 `chitchat`**。于是「意图识别挂了」的回复会被 `_chitchat_metadata` 当闲聊带上 emotion，前端也会照常演出。这与「非闲聊不派发」（动作 6）不矛盾（判据本来就是 `intent == chitchat`），但**它让「降级路径」也进入了情绪演出**，是卡未覆盖的窗口。建议主控决定是否给 `confidence` 加门槛（本卡不擅自加）。

---

### V-3 · 后端只在闲聊带 emotion → **部分通过（替身级证据，明说：不是真链路实测）**

**(a) 判据函数原文**（`orchestrator.py:1845-1868`）：

```python
def _chitchat_metadata(state: TaskGraphState, assistant_content: str) -> Optional[dict[str, Any]]:
    """PET-14：闲聊回复的 ``conversation_message.metadata``（非闲聊返回 ``None``）。
    …
    """
    from app.core.emotion import classify_emotion, normalize_emotion

    intent_result = state.get("intent_result") or {}
    if not isinstance(intent_result, dict) or intent_result.get("intent") != "chitchat":
        return None
    try:
        emotion = normalize_emotion(classify_emotion(assistant_content))
    except Exception as exc:  # noqa: BLE001 - 情绪标签是装饰，不能带崩回复
        logger.warning("情绪分类失败（回落为不带 emotion）：%s", type(exc).__name__)
        return None
    return {"mode": "chitchat", "emotion": emotion, "emotion_source": "rule"}
```

唯一入口（`orchestrator.py:730-735`，全仓 `_emit_conversation_message` 只有 2 个调用点：`:702` user、`:733` assistant）：

```python
    # 推送 assistant 消息
    # PET-14：仅**闲聊**（intent == chitchat）回复附带情绪标签；非闲聊**不带** emotion 字段
    # （不是带 neutral），避免与 agent_status / task_progress 的业务状态打架。
    await _emit_conversation_message(
        state, role="assistant", content=assistant_content, metadata=_chitchat_metadata(state, assistant_content)
    )
```

**(b) 「非闲聊返回 None」的测试断言原文**（`tests/test_emotion.py`）：

- `test_complex_task_reply_carries_no_emotion_field`（`:227-237`）

```python
    metadata = _assistant_metadata(manager)
    print("COMPLEX_TASK metadata:", json.dumps(metadata, ensure_ascii=False))
    # 非闲聊**不带** emotion 字段（不是带 neutral）
    assert not metadata
    assert "emotion" not in (metadata or {})
```

- `test_missing_intent_result_is_not_chitchat`（`:250-255`）：`state.pop("intent_result")` → `orch._chitchat_metadata(...) is None`
- `test_user_message_never_carries_emotion`（`:240-247`）：user 侧 `metadata in (None, {})`
- `test_classifier_failure_does_not_break_reply`（`:258-266`）：monkeypatch `classify_emotion` 抛 `RuntimeError` → `metadata is None`（回复照常发）

**(c) 两条 metadata 原文**（现采 `-s` 实跑）：

```
$ cd ai-python && PYTHONIOENCODING=utf-8 py -3.14 -m pytest -q -s -k "carries" tests/test_emotion.py
CHITCHAT metadata: {"mode": "chitchat", "emotion": "happy", "emotion_source": "rule"}
.COMPLEX_TASK metadata: null
..
3 passed, 46 deselected, 13 warnings in 1.47s
```

**(d) 证据等级声明（按派发说明 §8，不许冒充）**：

> **这是 mock / 替身级证据，不是真链路实测。** 测试走的是**真实的 `orchestrator.execute_node`**（真代码路径、真 `_chitchat_metadata`、真 `build_conversation_message`），但三个外部依赖被 monkeypatch 掉了：
> `app.routers.ws.get_connection_manager` → `_FakeConnectionManager`（不落 socket，只把事件收进 list）、
> `app.core.llm.build_chat_model` → `_FakeChatModel`（固定回一句话，不联网、不调 LLM）、
> `app.services.java_callback.get_java_callback_client` → `_FakeJavaClient`。
> 因此「真实 LLM 回复 + 真实 WS 投递 + 真实意图分类」这一段的 metadata **本卡没有证据**，与 V-4 一并**待主控 G-5 复跑**。
> 判据本身（闲聊带、非闲聊不带）由代码分支 + 断言钉住，逻辑上是闭合的；缺的是真环境的一次确认。

---

### V-4 · 派发链路真的接通 → **代码层通过；真壳 payload 待主控 G-5**

**(a) grep 原始输出**（主控给的命令原样复跑；注意它命中 **3 行**，不是 1 行——除调用方外还有定义与导出）：

```
$ grep -rn "dispatch_emotion" frontend/src
frontend/src/stores/pet.ts:175:  async function dispatch_emotion(
frontend/src/stores/pet.ts:229:    dispatch_emotion,
frontend/src/stores/session.ts:292:    void usePetStore().dispatch_emotion(emotion, {
```

调用方 `frontend/src/stores/session.ts:292`（`dispatch_pet_emotion()` 内，由 `applyConversation()` 在 `:260` 调用）——**这就是 `pet.dispatch` 历史上的第一个真实生产者**（卡 §0-1 描述的「零调用方」状态结束）。

调用链（现采逐跳）：

```
ws conversation_message
  → session.ts:254 applyConversation()          （仅当前会话：session_id 不等就 return，不派发）
  → session.ts:260 dispatch_pet_emotion(data)   （role/​mode 门禁在 :274-277）
  → session.ts:292 usePetStore().dispatch_emotion(emotion, {text, turn_id, busy, source})
  → pet.ts:175 dispatch_emotion()               （忙态判定 → 丢弃 or 继续）
  → pet.ts:185 dispatch(EMOTION_PET_STATE[tag], text, undefined, turn_id, tag)
  → pet.ts:162 call('pet_dispatch', {state, text?, level?, turn_id?})
  → pet.rs:559 pet_dispatch(state: String, …)   （自由字符串透传，Rust 零改动）
  → pet.rs:573 app.emit_to(…, "pet://state", payload)
  → PetWindow.vue:435 on_pet_state(payload) → try_emotion() → MAP[emo_*] → VoiceAvatar
```

**(b) `pet://state` payload 结构说明**（`悬浮助手-升级设计.md` §5.3 定案，本卡未改）：

| 字段 | 类型 | 本卡取值 |
|---|---|---|
| `state` | `PetState` | `emo_neutral \| emo_happy \| emo_excited \| emo_sad \| emo_worried \| emo_shy`（新增 6 值，类型定义在 `components/pet/types.ts`，与设计 §5.3「类型唯一落点」一致） |
| `text` | `string?` | 闲聊回复正文（气泡用） |
| `level` | `number?` | **本卡不传**（`dispatch_emotion` 显式传 `undefined`，`pet.ts:159` 的 `if (next_level !== undefined)` 因此不会把它塞进 args） |
| `turn_id` | `string?` | `String(data.task_id)`（`session.ts:294`；注意**是 task_id 的字符串化，不是新的轮次标识**） |

Rust 侧发射点原文（`desktop/src-tauri/src/pet.rs:565-573`，只读核对，未修改）：

```rust
    let payload = serde_json::json!({
        "state": state,
        "text": text,
        "level": level,
        "turn_id": turn_id,
    });
    app.emit_to(EventTarget::webview_window(PET_LABEL), "pet://state", payload)
```

**(c) 未达成部分（如实）**：

> **真壳上 `pet://state` 的事件 payload 原文我没有。** 复跑本卡不允许起真壳（派发说明 §4 纪律 3：`Alt+Space` 是单实例资源，真壳验收只由主控 G-5 跑）。
> 上面 (a) 是 grep 静态证据、(b) 是契约结构说明，**均不等于「事件真的发出去了」**。
> 按派发说明 §7：「真壳起不来 / `pet://state` 收不到 → 如实写『环境阻塞，未实测』，禁止用浏览器态冒充」——**本条判「部分通过」，真壳侧待主控 G-5**。

---

### V-5 · 6 档动作可区分 → **参数层通过；真机读数待主控 G-5**

#### 2.5.1 每档 `emotion_of()` 参数目标值表（从 `VoiceAvatar.vue:310-345` 逐字抄）

```ts
function emotion_of(emotion: PetEmotion, with_posture: boolean): Record<string, number> {
  let pose: Record<string, number>
  switch (emotion) {
    case 'happy':
      pose = { ParamAngleZ: 5, ParamMouthForm: 0.8, ParamEyeLSmile: 0.9, ParamEyeRSmile: 0.9, ParamBrowLForm: 0.3, ParamBrowRForm: 0.3, Param37: 0.3 }
      break
    case 'excited':
      pose = { ParamAngleZ: 14, ParamBodyAngleZ: 10, ParamMouthForm: 1, ParamEyeLSmile: 1, ParamEyeRSmile: 1, ParamEyeLOpen: 1, ParamEyeROpen: 1, ParamBrowLForm: 0.45, ParamBrowRForm: 0.45, Param37: 0.7, Param38: 0.5 }
      break
    case 'sad':
      pose = { ParamAngleY: -8, ParamAngleZ: -4, ParamEyeBallY: -0.35, ParamMouthForm: -0.55, ParamEyeLSmile: 0, ParamEyeRSmile: 0, ParamBrowLForm: -0.75, ParamBrowRForm: -0.75, Param37: -0.45 }
      break
    case 'worried':
      pose = { ParamAngleZ: -10, ParamEyeBallX: -0.25, ParamEyeLSmile: 0, ParamEyeRSmile: 0, ParamBrowLAngle: -0.6, ParamBrowRAngle: 0.6, ParamBrowLForm: -0.4, ParamBrowRForm: -0.4, Param37: -0.2 }
      break
    case 'shy':
      pose = { ParamAngleX: -12, ParamAngleZ: 8, ParamEyeLSmile: 1, ParamEyeRSmile: 1, ParamEyeLOpen: 0.7, ParamEyeROpen: 0.7, ParamMouthForm: 0.35, Param37: 0.1, Param38: 0.3 }
      break
    case 'neutral':
    default:
      pose = {}
  }
  if (with_posture) return pose
  const filtered: Record<string, number> = {}
  for (const [id, value] of Object.entries(pose)) {
    if (!POSTURE_PARAMS.has(id)) filtered[id] = value
  }
  return filtered
}
```

外加 excited 独有的**帧内减幅摆动**（`VoiceAvatar.vue:519-522`）：

```ts
    // PET-14：excited 的「幅度更大 + 短促」用现有 ParamAngleZ 做减幅摆动（不新增参数、不额外起帧循环）
    if (pet_emotion.value === 'excited' && !reduced_motion) {
      target.ParamAngleZ = 14 + Math.sin(t * 7) * 12      // 值域 2 ~ 26
    }
```

#### 2.5.2 「只用了模型已有的 20 个参数」——现采双向核对

用一次性内联脚本（`py -3.14 - <<'EOF'`，逐字解析 6 档 `pose = {...}` 后与表比对）把 6 档出现的所有 `Param*` 与 `VoiceAvatar.vue:138-157` 的 `current` 表（20 键）比对，**原始输出**：

```
current params: 20
happy     n= 7 params=['ParamAngleZ', 'ParamMouthForm', 'ParamEyeLSmile', 'ParamEyeRSmile', 'ParamBrowLForm', 'ParamBrowRForm', 'Param37']
excited   n=14 params=['ParamAngleZ', 'ParamBodyAngleZ', 'ParamAngleZ', 'ParamAngleZ', 'ParamBodyAngleZ', 'ParamMouthForm', 'ParamEyeLSmile', 'ParamEyeRSmile', 'ParamEyeLOpen', 'ParamEyeROpen', 'ParamBrowLForm', 'ParamBrowRForm', 'Param37', 'Param38']
sad       n= 9 params=['ParamAngleY', 'ParamAngleZ', 'ParamEyeBallY', 'ParamMouthForm', 'ParamEyeLSmile', 'ParamEyeRSmile', 'ParamBrowLForm', 'ParamBrowRForm', 'Param37']
worried   n= 9 params=['ParamAngleZ', 'ParamEyeBallX', 'ParamEyeLSmile', 'ParamEyeRSmile', 'ParamBrowLAngle', 'ParamBrowRAngle', 'ParamBrowLForm', 'ParamBrowRForm', 'Param37']
shy       n= 9 params=['ParamAngleX', 'ParamAngleZ', 'ParamEyeLSmile', 'ParamEyeRSmile', 'ParamEyeLOpen', 'ParamEyeROpen', 'ParamMouthForm', 'Param37', 'Param38']
neutral   n= 0 params=[]
OUT-OF-TABLE: none
POSTURE_PARAMS: ['ParamAngleX', 'ParamAngleY', 'ParamAngleZ', 'ParamEyeBallX', 'ParamEyeBallY', 'ParamBodyAngleX', 'ParamBodyAngleZ', 'ParamBreath']
posture subset of current: True
```

（`excited n=14` 里多出 3 次是因为解析器把该档代码**上方注释**提到的 `ParamAngleZ`/`ParamBodyAngleZ` 也算进来了，去重后 11 个键；结论 `OUT-OF-TABLE: none` 不受影响——6 档全部只用 `current` 里已有的参数，`neutral` 返回空表。）

再拿模型自己的 `hutao.cdi3.json` 核对这 20 个 Id **确实存在于模型**（防止 `current` 表本身有凭空写的参数）：

```
ParamMouthOpenY    Mouth Open      ParamMouthForm     Mouth Form
ParamEyeLOpen      EyeL Open       ParamEyeROpen      EyeR Open
ParamEyeLSmile     EyeL Smile      ParamEyeRSmile     EyeR Smile
ParamAngleX        Angle X         ParamAngleY        Angle Y        ParamAngleZ   Angle Z
ParamEyeBallX      Eyeball X       ParamEyeBallY      Eyeball Y
ParamBrowLForm     BrowL Form      ParamBrowRForm     BrowR Form
ParamBrowLAngle    BrowL Angle     ParamBrowRAngle    BrowR Angle
Param37            Brows Raise     Param38            PupilShrink
ParamBreath        Breath          ParamBodyAngleX    Body X         ParamBodyAngleZ Body Z
```

> **纠正主控简报里的一处口径**：简报写「含 `Param37`/`Param38` 两个瞳孔参数」。按模型 cdi3 的官方命名，**`Param37` 是 `Brows Raise`（眉毛抬起），只有 `Param38` 是 `PupilShrink`（瞳孔收缩）**。`emotion_of` 的注释「另加瞳孔收缩 + 眉毛抬起」本身是对的，但读代码的人容易按简报把 Param37 也当成瞳孔。报告按 cdi3 为准。

卡 §0-6 / §5 停手条件「20 个参数不足以区分 6 档 → 停手」→ **未触发**：6 档参数集合互不相同（见下表），且都落在 20 键内。

#### 2.5.3 哪些参数会被 `frame()` 整帧改写（这是 V-5 能不能成立的真正关键）

`frame()`（`:491-553`）在合并完 `pose_of → expression_of → emotion_of` 之后，**无条件或有条件地覆写**这些键：

| 参数 | 覆写点 | 条件 | 对情绪的影响 |
|---|---|---|---|
| `ParamBreath` | `:507` | 每帧 | 6 档都没用它，**无影响** |
| `ParamBodyAngleX` | `:508` | 每帧 | 6 档都没用它，**无影响** |
| `ParamBodyAngleZ` | `:509` `= sin(t*0.5+1.2)*1.2` | 每帧 | **`excited` 的 `ParamBodyAngleZ: 10` 被抹平**（详见 §4.7 缺陷） |
| `ParamEyeBallX` | `:513` `= 目标*0.35 + pointer.x*0.75` | `pointer.active` 时 | `worried` 的 -0.25 只剩 -0.0875 的残余，**基本被视线跟随淹没** |
| `ParamEyeBallY` | `:514` 同上 | `pointer.active` 时 | `sad` 的 -0.35 同理被大幅稀释 |
| `ParamAngleX` | `:515` `= pointer.x*10`（**整帧替换**，不保留目标值） | `pointer.active` 时 | **`shy` 的 `ParamAngleX: -12` 完全失效** |
| `ParamAngleY` | `:516` `= pointer.y*7`（**整帧替换**） | `pointer.active` 时 | **`sad` 的 `ParamAngleY: -8` 完全失效** |
| `ParamMouthOpenY` | `:531/:533/:535` | 按 state | 6 档都没设它，**无影响** |
| `ParamEyeLOpen/ROpen` | `:539-540` `min(目标, blink)` | 眨眼瞬间 | `excited`(1.0)/`shy`(0.7) 会在眨眼帧被压到 0（瞬时，非持续） |
| `ParamAngleZ` | `:521`（**仅 excited**） | excited 且非 reduced | 由 excited 自己接管，属设计内 |

所以「每档额外配了不受影响的参数」这句话的具体含义是：**`ParamAngleZ` 不受视线跟随改写**，6 档靠它拉开区分度；再加一组完全不被 `frame()` 碰的面部参数（`ParamMouthForm` / `ParamEyeLSmile` / `ParamEyeRSmile` / `ParamBrowLForm` / `ParamBrowRForm` / `ParamBrowLAngle` / `ParamBrowRAngle` / `Param37` / `Param38`）。

现采「不受视线跟随影响」的判别参数逐档取值（这是 6 档可区分性的核心证据）：

| 档 | `ParamAngleZ` | `ParamMouthForm` | `EyeLSmile/RSmile` | `EyeLOpen/ROpen` | `BrowLForm/RForm` | `BrowLAngle/RAngle` | `Param37`(眉抬) | `Param38`(瞳孔) |
|---|---|---|---|---|---|---|---|---|
| `neutral` | 0（`pose_of('idle')`） | 0.3（同上，`expression_of('neutral')` 返回空表） | 0.25 / 0.25 | 1 / 1 | 0 / 0 | 0 / 0 | 0 | 0 |
| `happy` | **5** | **0.8** | 0.9 / 0.9 | 继承 idle 1 / 1 | 0.3 / 0.3 | 继承 smile 0.1 / 0.1 | 0.3 | 继承 0 |
| `excited` | **14 + sin(7t)·12 → 2~26** | **1.0** | 1 / 1 | 1 / 1 | 0.45 / 0.45 | 继承 smile 0.1 / 0.1 | 0.7 | **0.5** |
| `sad` | **-4** | **-0.55** | 0 / 0 | 继承 expression `sad` 0.8 | **-0.75 / -0.75** | 继承 sad -0.5 / -0.5 | **-0.45** | 继承 0 |
| `worried` | **-10** | 继承 sad -0.5 | 0 / 0 | 继承 sad 0.8（注意**不是** thinking 位的 0.62，`expression_of('sad')` 在 `pose_of('thinking')` 之后合并） | -0.4 / -0.4 | **-0.6 / +0.6**（反向内收） | -0.2 | 继承 thinking 0.35 |
| `shy` | **8** | **0.35** | **1 / 1** | **0.7 / 0.7** | 继承 smile 0.15 / 0.15 | 继承 smile 0.1 / 0.1 | 0.1 | 0.3 |

（「继承」= 该档不覆写，落到 `MAP` 给的 `state`+`expression` 基线，即 `pose_of()`（`:162-248`）与 `expression_of()`（`:255-281`）的合并值；合并顺序见 `:498-503` 与 `:579-584`：`pose_of → expression_of → emotion_of`，后者覆盖同名键。）

按 `ParamAngleZ` 一列即可把 6 档两两分开：`0 / 5 / 2~26(摆动) / -4 / -10 / 8`；`excited` 另有唯一的时间维度特征（摆动）与唯一同时设 `Param38` + 瞪大眼的组合。

**reduced-motion 下的区分性**（`:293 POSTURE_PARAMS` 会把 `ParamAngleX/Y/Z`、`ParamEyeBallX/Y`、`ParamBodyAngleX/Z`、`ParamBreath` 全部过滤掉，只剩表情类参数）：此时 6 档靠 `MouthForm`（0.8 / 1.0 / -0.55 / 继承 -0.5 / 0.35）+ `EyeSmile`（0.9 / 1 / 0 / 0 / 1）+ `BrowAngle`（worried 独有的 -0.6/+0.6 反向）+ `Param37/38`（0.3 / 0.7+0.5 / -0.45 / -0.2 / 0.1+0.3）仍可分，但 `happy / excited / shy` 三档都映射到 `expression='smile'`，差距收窄为「口的紧绷度 + 眼的眯度 + 瞳孔」，肉眼分辨力下降。属设计内取舍，报告如实标注。

#### 2.5.4 未达成部分（如实）

> **真机 Live2D 参数读数 / 截图我没有**（需真壳 + DevTools 注入读取 `coreModel.getParameterValueById`，属 G-5）。
> 卡 §2 明令「禁止用浏览器态截图冒充真机」，且 `VoiceAvatar` 的 12MB 模型在浏览器 `/voice` 页跑出来的读数**不能**代表 `/pet` 浮窗（zoom、容器尺寸、穿透策略都不同）。
> 故本条 **参数层判通过、真机层判「待主控 G-5」**，不用代码推断冒充读数。

---

### V-6 · 回落与优先级 → **代码层通过；时间轴与真机打断待 G-5**

**(a) 四个时间/优先级常量原文**（`PetWindow.vue:64-71`）：

```ts
/** 动作 5：情绪动作 1.2s~2.0s 后自动回落 idle，取区间中位 1.6s */
const EMOTION_HOLD_MS = 1600

/** 动作 5：同一情绪 10s 内最多触发 1 次，避免连续消息抖动 */
const EMOTION_COOLDOWN_MS = 10_000

/** 忙态（优先级 speaking > listening > thinking > 情绪 > idle）：情绪不得打断它们 */
const EMOTION_BLOCKED_STATES: readonly PetState[] = ['speak', 'listen', 'think', 'hide']
```

store 侧的同一条优先级（`pet.ts:50-60`）：

```ts
/**
 * 忙态：优先级 speaking > listening > thinking > 情绪 > idle（动作 5）。
 * 这些状态进行中一律不派发情绪动作。
 * `hide` 也列进来：浮窗已淡出卸载，一条闲聊回复不该把它叫醒（动作 6「不打扰既有业务态」）。
 */
const BUSY_STATES: readonly PetState[] = ['speak', 'listen', 'think', 'hide']

/** 当前状态是否允许被情绪动作打断 */
export function is_interruptible(current: PetState): boolean {
  return !BUSY_STATES.includes(current)
}
```

**(b) `fall_back_to_idle()` 原文（含「只演完仍在本情绪时才回落」的护栏，`:165-171`）**：

```ts
/** 到点回落：只在「还在演情绪」时才回落，别把中途进来的业务态拉回 idle */
function fall_back_to_idle(): void {
  emotion_timer = 0
  if (!is_emotion_state(pet_state.value)) return
  pet_emotion.value = 'neutral'
  apply_state('idle')
  schedule_emit()
}
```

配套（`:157-163`）业务态到达时先清情绪叠加与定时器，`is_emotion_state` 定义在 `:73-75`（`value.startsWith('emo_')`）：

```ts
function clear_emotion(): void {
  if (emotion_timer) {
    window.clearTimeout(emotion_timer)
    emotion_timer = 0
  }
  pet_emotion.value = 'neutral'
}
```

**(c) 触发与冷却主逻辑**（`:173-196`）：

```ts
function try_emotion(next: PetState): boolean {
  const tag = emotion_of_state(next)
  if (EMOTION_BLOCKED_STATES.includes(pet_state.value)) {
    console.warn(`[pet] ${pet_state.value} 进行中，情绪 ${tag} 丢弃（不排队）`)
    return false
  }
  const now = Date.now()
  if (now - emotion_last_at[tag] < EMOTION_COOLDOWN_MS) {
    // 冷却：不重置正在演的定时器，也不重演（连续消息抖动比慢半拍更难看）
    if (pet_state.value !== next) console.warn(`[pet] 情绪 ${tag} 10s 内已触发过，丢弃`)
    return false
  }
  emotion_last_at[tag] = now
  pet_emotion.value = tag
  apply_state(next)
  if (emotion_timer) window.clearTimeout(emotion_timer)
  emotion_timer = window.setTimeout(fall_back_to_idle, EMOTION_HOLD_MS)
  return true
}
```

**(d) 卸载清定时器**（`onBeforeUnmount`，`:457-467`）：

```ts
  if (hide_timer) window.clearTimeout(hide_timer)
  // PET-14：卸载必须清掉情绪回落定时器，不留孤儿 timeout（动作 5）
  if (emotion_timer) {
    window.clearTimeout(emotion_timer)
    emotion_timer = 0
  }
```

**(e) 打断策略二选一：选了「丢弃」**（`pet.ts:165-187` 的 `dispatch_emotion`，注释即理由）：

```ts
  /**
   * 打断策略选**丢弃**（不排队）：情绪只是 1.2~2.0s 的装饰性演出，绑定的是「这一条回复」；
   * 排队会让它在播报结束、用户已经看下一条时才演出，语义错位，还可能积压成一串抖动。
   */
    if (options.busy || !is_interruptible(state.value)) {
      last_emotion_dropped_at.value = Date.now()
      return false
    }
```

**(f) 时间轴（静态推导，非实测）**：

| t | 事件（假设 t=0 派发 `emo_happy`） | 依据 |
|---|---|---|
| 0 | `pet_emotion='happy'`，`pet_state='emo_happy'`，args `{state:'emo_happy', text, turn_id}` 发 `pet_dispatch` | `try_emotion` `:190-195` |
| 0 ~ 1.6s | 演出中；`ParamAngleZ` 缓动到 5（`current[id] += (to-current)*0.14` 每帧，`:544`） | `frame()` `:542-547` |
| **1.6s** | `fall_back_to_idle()` → `pet_emotion='neutral'` + `apply_state('idle')` + `schedule_emit()` | `EMOTION_HOLD_MS` |
| 0 ~ 10s 内同情绪再来 | 冷却命中 → 不演、**不重置定时器** | `:184-188` |
| 10s 后同情绪再来 | 正常重演，定时器重新计时 1.6s | `:190-195` |

> 卡 V-6 的字面判据写「t+1.5s 回落 idle」，动作 5 给的区间是 `1.2s~2.0s`；实现取 **1.6s**（区间中位），**在允许区间内**，与 V-6 举例的 1.5s 差 0.1s。此处不做统一，报告如实标注。

**(g) 未达成部分（如实）**：

> - **真机时间轴**（触发→回落的实际毫秒、缓动曲线、`schedule_emit` 后的命中区变化）**没有**，**待主控 G-5**。上表是从代码常量推导的，属**静态阅读**，不得当成实测。
> - **「speaking 期间新情绪不打断」的真机验证没有**，而且本卡存在一个**结构性空转**（详见 §4.6）：`EMOTION_BLOCKED_STATES` / `BUSY_STATES` 里的 `speak/listen/think/hide` **目前没有任何生产者会派发**（`dispatch()` 的唯一调用方 `dispatch_emotion()` 只发 `emo_*`）。也就是说浮窗侧这道「优先级」闸门**在现网几乎不会被触发**，真正拦住播报期情绪的是 `session.ts:295` 的 `busy: useTtsStore().playing`（`tts.ts:66` 的 `playing` ref）。
>   例外：`PetWindow.vue:436` 的 `pet://dodge` 与 `:310` 的尺寸回滚会把 `pet_state` 置为 `dodge` / `fail`，但**这两个值都不在 `EMOTION_BLOCKED_STATES` 里**，所以「忙态闸门」对它们也不生效。

---

### V-7 · 边界 → **后端侧自动断言通过；前端侧仅静态阅读**

| 边界 | 代码原文（位置） | 测试/原始输出 | 证据等级 |
|---|---|---|---|
| **非闲聊不派发** | `session.ts:274-277`：`if (data.role !== 'assistant') return` / `if (!metadata \|\| metadata.mode !== 'chitchat') return` | 后端：`test_complex_task_reply_carries_no_emotion_field`（metadata 为 `null` → 前端门禁拿不到 `mode`，天然不派发）；前端：`test_emotion.py` 未覆盖，**无 vitest** | 后端 = 替身级断言；前端 = **静态阅读** |
| 前端兜底不越权 | `session.ts:281-291`：只有 `metadata.mode === 'chitchat'` 才可能走兜底，任务模式即便缺 metadata 也不会被本地分类 | 同上 | 静态阅读 |
| **非法值回落 neutral + warn**（三层） | ① 后端 `emotion.py:115-119 normalize_emotion()`；② store `pet.ts:63-66 to_emotion()`；③ 浮窗 `PetWindow.vue:78-85 emotion_of_state()` | ① `test_normalize_emotion_rejects_out_of_domain[joy/NEUTRAL/空串/angst/None/3/dict]` **7 例 PASSED**（见 §2.3）；③ 现采：`console.warn('[pet] 未知情绪态 …, 回落 neutral')`；②③ 前端**无自动断言** | ① = 自动断言；②③ = 静态阅读 |
| 分类器抛错不阻塞回复 | `orchestrator.py:1862-1866` 的 `try/except Exception` + `logger.warning` | `test_classifier_failure_does_not_break_reply` **PASSED** | 自动断言（替身级） |
| **浏览器态（无 `__TAURI__`）no-op** | `pet.ts:127-139`：`const t = (window as any).__TAURI__; if (!t?.core?.invoke) return false`，`dispatch()` 忽略返回值，`available` 保持 false | `test_w01_w04_*` 之类的前端用例**不存在**（`frontend/package.json` 无 `test` 脚本、全仓无 `*.spec.ts`） | **仅静态阅读** |
| 浏览器态页面照常渲染 | 未实测（不起真壳也不跑 dev server 目测） | — | **未实测** |

**(a) 非闲聊 → 原始输出**（`-s`）：

```
COMPLEX_TASK metadata: null
```

**(b) 非法值回落 → 原始输出**（`pytest -v` 片段）：

```
tests/test_emotion.py::test_normalize_emotion_rejects_out_of_domain[joy] PASSED [ 65%]
tests/test_emotion.py::test_normalize_emotion_rejects_out_of_domain[NEUTRAL] PASSED [ 67%]
tests/test_emotion.py::test_normalize_emotion_rejects_out_of_domain[] PASSED [ 69%]
tests/test_emotion.py::test_normalize_emotion_rejects_out_of_domain[angst] PASSED [ 71%]
tests/test_emotion.py::test_normalize_emotion_rejects_out_of_domain[None] PASSED [ 73%]
tests/test_emotion.py::test_normalize_emotion_rejects_out_of_domain[3] PASSED [ 75%]
tests/test_emotion.py::test_normalize_emotion_rejects_out_of_domain[raw6] PASSED [ 77%]
```

**(c) 浏览器态 → 代码原文**（`pet.ts:127-139`）：

```ts
  async function call(command: string, args?: Record<string, unknown>): Promise<boolean> {
    const t = (window as any).__TAURI__
    if (!t?.core?.invoke) return false
    try {
      await t.core.invoke(command, args)
      available.value = true
      return true
    } catch (err) {
      available.value = false
      console.warn(`[pet] ${command} 调用失败：`, err)
      return false
    }
  }
```

> 需要点明的语义：浏览器态下 `dispatch_emotion()` **仍返回 `true`**（它不看 `call()` 的布尔返回），并会把 `state/emotion/emotion_source/text` 全部记账更新——**「no-op」只发生在 IPC 层，不发生在 store 记账层**。见 §4.5。

---

### V-8 · 类型检查 → **通过**

```
$ cd frontend && D:/Nodejs/npm.cmd run type-check
> verbot-frontend@0.1.0 type-check
> vue-tsc --noEmit

TYPE_CHECK_EXIT=0
```

0 error、0 warning，退出码 0。与主控给的结论一致。

---

### V-9 · 后端测试 → **通过（与主控数字一致）**

**(a) 本卡定向**：

```
$ cd ai-python && PYTHONIOENCODING=utf-8 py -3.14 -m pytest -q tests/test_emotion.py
.................................................                        [100%]
49 passed, 13 warnings in 1.50s
```

（主控报 1.48s，本次 1.50s / 逐条 `-v` 那次 1.58s——**用例数与结论一致，仅耗时抖动**。）

**(b) 全量回归（第 1、2 次，均复现主控结论）**：

```
===== FULL RUN attempt 1 =====
EXIT=1
1 failed, 983 passed, 33 skipped, 21 warnings in 33.44s
===== FULL RUN attempt 2 =====
EXIT=1
1 failed, 983 passed, 33 skipped, 21 warnings in 32.79s

=========================== short test summary info ===========================
FAILED tests/test_wake.py::test_streaming_loop_can_wake_twice_in_one_asr_session
```

唯一失败与主控所述**完全一致**：`tests/test_wake.py::test_streaming_loop_can_wake_twice_in_one_asr_session`。

**(c) 隔离复跑该文件（证明是时间敏感 flake，非本卡回归）**：

```
$ cd ai-python && PYTHONIOENCODING=utf-8 py -3.14 -m pytest -q tests/test_wake.py
31 passed, 13 warnings in 6.63s
```

**未修改 `test_wake.py`**（卡 §2 / 主控明令禁止；仓库既有欠账，见 `doc/电子规划/p5/P5-欠账攻坚-验收记录.md:308`、`:428`）。

**(d) 数量对账（现采 `--collect-only`，不用 stash 就能核）**：

```
$ py -3.14 -m pytest -q --collect-only                        → 1017 tests collected
$ py -3.14 -m pytest -q --collect-only --ignore=tests/test_emotion.py → 968 tests collected
1017 - 968 = 49   →   全部新增用例来自 test_emotion.py
968 = 935 passed + 33 skipped  →   与主控给的基线（master，无 Lane A：935 passed / 33 skipped）逐项吻合
全量实跑 983 passed + 1 failed + 33 skipped = 1017
```

**skipped 维持 33，未上升**（派发说明 §6.3「数量变了就是回归」）。

**(e) 复跑期间发现的环境不稳（新增事实，如实记录，不改）**：

第 1 次全量运行**没有跑完**，进程段错误退出（不是用例失败）：

```
$ PYTHONIOENCODING=utf-8 py -3.14 -m pytest -q > … 2>&1
Segmentation fault      PYTHONIOENCODING=utf-8 py -3.14 -m pytest -q
PYTEST_EXIT=139
…
Windows fatal exception: access violation
  File "…\starlette\testclient.py", line 584 in __exit__
  File "C:\Users\Lenovo\Desktop\Verbot\ai-python\tests\test_ws_auth.py", line 156 in _expect_rejected
  File "C:\Users\Lenovo\Desktop\Verbot\ai-python\tests\test_ws_auth.py", line 186 in test_endpoint_rejects_when_jwt_secret_missing
```

- 崩点在 `tests/test_ws_auth.py`（starlette `TestClient` 退出时访问违例），**与 PET-14 无关**：Lane A 只改了 `orchestrator.py` 的 assistant metadata，未触碰 JWT/WS 鉴权路径。
- 前棒智能体在 `.run/v4-full-run-2.txt` 里留下过**同一条** `Windows fatal exception: access violation`，其 run-1/run-3 则是 `984 passed, 33 skipped`。即：**这是 python 3.14 + starlette TestClient 在本机的既有间歇性崩溃，不是本卡引入的回归**。
- 我随后连跑两次均得到干净的 `1 failed, 983 passed, 33 skipped`。**主控给的数字可复现；但我建议把「全量偶发 segfault（test_ws_auth 段）」记为一条独立欠账**——本卡无权也无手段修（要动 `tests/test_ws_auth.py` 或依赖版本，均越界）。

---

### V-10 · 工作区自查（相对**开工快照**）→ **通过**

开工快照 `.run/wave4-A.txt`（16 行，Lane A 一件未动）与现采 `.run/wave4-A-now.txt`（26 行）**内容完整**，故无需另采；为可追溯，另把报告撰写时点的 `git status --short` 存了 `.run/wave4-A-report.txt`（见 §0.1，`.run/` 被 `.gitignore:10` 忽略，不污染 V-10）。

两快照逐行 diff（原始输出）：

```
$ diff .run/wave4-A.txt .run/wave4-A-now.txt | grep '^>'
>  M ai-python/app/core/orchestrator.py
>  M contracts/ws/events.md
>  M frontend/src/components/VoiceAvatar.vue
>  M frontend/src/components/pet/types.ts
>  M frontend/src/stores/pet.ts
>  M frontend/src/stores/session.ts
>  M frontend/src/views/PetWindow.vue
>  M frontend/src/ws/client.ts
> ?? ai-python/app/core/emotion.py
> ?? ai-python/tests/test_emotion.py
$ diff .run/wave4-A.txt .run/wave4-A-now.txt | grep '^<'
（空：开工快照里的 16 条一件没丢、也没被 Lane A 动过）
```

逐文件白名单判定（依据派发说明 §4 所有权矩阵 + 卡 §1 + 主控补记追加项）：

| 多出的文件 | 是否在 Lane A 白名单 | 出处 |
|---|---|---|
| `ai-python/app/core/orchestrator.py` | ✅ 独占 | 卡 §1 / 派发说明 §4 |
| `ai-python/app/core/emotion.py` | ✅ 独占（新建） | 卡 §1 |
| `ai-python/tests/test_emotion.py` | ✅ **主控裁决追加** | 卡末补记「可写白名单补记」/ 派发说明 §4 `:41` |
| `contracts/ws/events.md` | ✅ 独占（仅 §5.3 补说明） | 卡 §1 |
| `frontend/src/ws/client.ts` | ✅ 独占（仅 3 个可选字段） | 卡 §1 |
| `frontend/src/stores/session.ts` | ✅ 独占（仅 `applyConversation` + 新私有函数） | 卡 §1 |
| `frontend/src/stores/pet.ts` | ✅ 独占（`dispatch()` + 映射与兜底） | 卡 §1 |
| `frontend/src/components/pet/types.ts` | ✅ 独占（扩 `PetState`） | 卡 §1 |
| `frontend/src/views/PetWindow.vue` | ✅ 独占（扩 `MAP` + 定时器） | 卡 §1 |
| `frontend/src/components/VoiceAvatar.vue` | ✅ 独占（扩表情/姿势叠加层） | 卡 §1 |
| 本报告 `doc/电子规划/p4/report/PET-14-报告.md` | ✅ 新建（白名单第 11 项，本次落盘） | 卡 §1 / 派发说明 §4 `:93` |

越界检查：

- `desktop/src-tauri/**` **零 diff**（禁止项，原始输出见 V-1(b)）。
- `frontend/src/utils/audio.ts`、`views/Voice.vue`、`components/pet/PetSizeMenu.vue`、`doc/**` 有改动，但**全部属并行泳道 Lane B/C/D**，且现已由主控提交到 `1dc99ec`；Lane A 未修改它们一行。
- 未 `commit` / `push` / `stash` / `checkout` / `reset` / `clean`（只用了 `git status` / `git diff` / `git log` 只读命令）。

---

## 3. 本卡修掉的历史缺陷

**出处**：`doc/电子规划/agent-system-audit-2026-11-11.md`

- §1.2 实用性：「**宠物窗口 `pet://state` 无前端生产者**，9 个状态里 8 个永不可达，形象恒 `idle`、气泡恒空」，证据列 `frontend/src/stores/pet.ts:60-76`（零调用方）、`views/PetWindow.vue:26-36,88-89,319`、`pet.rs:543,559-577`（**已核实**）。
- §2 缺陷表 20 号（中危）：「宠物 `pet://state` 无生产者；reindex 前端零入口；主题无回落；唤醒前置未写 | 见 PET-14 任务卡」。
- §2 判断段：「**不是『做不出来』，是『做完了没接最后一米』**。最典型的是宠物状态机——命令、事件、映射表全齐，就是没人调。」
- §5（卡依据）：「① 当前 `pet.dispatch()` 零调用方，必须先接通派发链路」。

**修没修上？**——按现采 grep 逐条判定：

| 审计断言 | PET-14 后现状 | 证据 |
|---|---|---|
| `stores/pet.ts dispatch()` **零调用方** | **已修**：唯一调用方 `dispatch_emotion()`（`pet.ts:185`），其调用方是 `session.ts:292`（`pet.dispatch` 历史上的**第一个真实生产者**） | V-4 的 grep 原文 |
| 「做完了没接最后一米」 | **本卡接通的就是这一米**，且链路端到端可追到 Rust 发射点（`pet.rs:573`）与浮窗接收点（`PetWindow.vue:435`） | §1 调用链 |
| 「9 个状态里 8 个永不可达」 | **⚠️ 未如预期改善，必须如实说明**（见下） | — |

**必须如实说明的那一条**：审计说的「8 of 9 不可达」**并没有因为本卡变成「9 of 9 可达」**。本卡只接通了 `conversation_message` **这一条生产者链路**，而它只产出 `emo_*` 六个状态：

- `dispatch()` 的唯一入口 `dispatch_emotion()` 硬编码只发 `EMOTION_PET_STATE[tag]`（6 个 `emo_*` 之一），`pet.ts:185`；
- `EMOTION_PET_STATE` 全仓只有这一处被读（现采：`grep -rn "EMOTION_PET_STATE" frontend/src` → 定义 `pet.ts:41` + 使用 `pet.ts:185`）；
- 所以 **9 个原 `PetState`（`idle/listen/think/speak/success/fail/scan/dodge/hide`）经 IPC 主窗口→浮窗的方向上，仍然是零生产者**。`success/fail/scan/dodge` **依旧无人派发**。
- 两个看起来「可达」的原状态其实来自**浮窗自己的内部路径**，不经过 `pet_dispatch`：`PetWindow.vue:310 apply_state('fail')`（尺寸档位回滚，本地置态）、`PetWindow.vue:436 ['pet://dodge', () => apply_state('dodge')]`（Rust 避让事件）；`idle` 则由 `fall_back_to_idle()` 在 1.6s 后本地回落。
- store 的另两个动作 `set_visible` / `move_to` 也仍是零调用方（`DragHandle.vue:60` 是直接 `invoke('pet_move_to')`，**不走 store**）；第四个动作 `report_safe_zones` 有调用方（`useSafeZoneReporter.ts:58`）。

**净结论**：本卡的贡献是**把状态机从「无人调用」变成「有一条真实生产者、并且状态取值域从 9 扩到 15」**，同时新增的 6 个 `emo_*` **全部可达**；但审计条目 #20 的完整闭合需要**业务态生产者**（`speak/listen/think/success/fail` 由 `task_progress` / `agent_status` 驱动）另行接线，**不在本卡范围**（卡 §0-1 与派发说明 §1 欠账 #1 也都只把「情绪 + 接线」列为 Lane A 动作）。**不要把 #20 整体报成已修**。

---

## 4. 未闭合项 / 与卡的偏差（按主控要求逐条呈现，不粉饰）

### 4.1 `dispatch()` 被扩了第 5 个可选入参 `next_emotion`（实现选择）

`pet.ts:145-151`：

```ts
  async function dispatch(
    next_state: PetState,
    next_text?: string,
    next_level?: number,
    turn_id?: string,
    next_emotion?: PetEmotion
  ): Promise<void> {
```

- **卡 §1 白名单只写「仅 `dispatch()` 增加情绪参数与映射」**，未明说可以扩签名；扩参属**实现选择**，不是卡面授权。
- 影响面：`next_emotion` **只进本地记账**（`:155 if (next_emotion !== undefined) emotion.value = next_emotion`），**不进 Tauri 命令 args**（`:157-160` 只塞 `state/text/level/turn_id`）→ 设计 §5.2 的 `pet_dispatch` 入参表与 §5.3 的 payload 结构均未变，其余 3 个调用形态（`useSafeZoneReporter.ts` 只调 `report_safe_zones`）零影响。
- 为什么不用别的方案：
  1. 「从 `emo_happy` 反推情绪」这条路**浮窗侧已经在用**（`emotion_of_state()`），store 侧本来可以不存这个字段；但 `emotion` ref 是给诊断/排障用的「最近派发标签」，若靠 `state.value.replace('emo_','')` 反推，则非情绪态时 `emotion` 会失真（例如业务态 `speak` 反推出无意义串）。
  2. 用**新增独立函数**（如 `set_emotion()`）替代第 5 参：会多一个「记账与派发不同步」的窗口（先 dispatch 后 set 之间可读脏值），反而更差。
  3. 用**对象参数重写整个签名**：改动面更大，会波及其它潜在调用方，违反「最小侵入」。
- **残留风险**：`dispatch()` 语义从「纯转发」变成「转发 + 记账」，后来者若直接调 `dispatch('emo_happy')` 而漏传第 5 参，`emotion` ref 会停在旧值（浮窗侧不受影响，因为它自己反推）。建议后续立卡把「情绪态派发」收敛为唯一入口 `dispatch_emotion()`。

### 4.2 前后端两套情绪词表是**手工字面移植**，无测试钉住一致性（漂移风险）

- 后端 `emotion.py:58-88`（5 组 tuple）↔ 前端 `pet.ts:73-77`（5 组 array literal），是两份**独立书写的字面量**；优先级链、感叹号阈值、叠词正则、排除字符集也各写一遍。
- 现采一次性核对（**不是回归测试，是脚本比对**，`.run/pet14-charset-check.py`）：

```
_WORRIED   vs WORRIED_WORDS  n_back=24 n_front=24 identical_order=True
_SAD       vs SAD_WORDS      n_back=25 n_front=25 identical_order=True
_SHY       vs SHY_WORDS      n_back=15 n_front=15 identical_order=True
_EXCITED   vs EXCITED_WORDS  n_back=17 n_front=17 identical_order=True
_HAPPY     vs HAPPY_WORDS    n_back=22 n_front=22 identical_order=True
non-reduplicating: backend n=38 frontend n=38 identical=True
  only backend: []   only frontend: []
backend regex: '(.)\\1{2,}'   frontend regex: '/(.)\\1{2,}/'
backend excl chars: '!！'      frontend excl check: True
thresholds: EXCLAMATION=2 REDUPLICATION=3 (frontend EXCLAMATION_THRESHOLD=2)
```

- **此刻一致**，但**没有任何自动断言保证下次仍一致**：谁改了后端词表忘了改前端，兜底分类就会静默漂移，且**漂移只发生在「后端没带 emotion」这条少见的分支上**，日常很难察觉。
- 后续建议：
  1. **短期（已有归属）**：主控已据此立 **`doc/电子规划/p4/cards/PET-18-TESTBASE.md`**，其 动作 3 `frontend/tests/emotion-wordlist-parity.spec.ts` 用 `node:fs` 读两侧源文件做机械比对，并要求 V-4 做「改坏→变红→改回」的反向证明。**本报告该条建议已被吸收，措辞核对一致。**
  2. **长期**：把 5 组词表抽成**单一 JSON 资产**（前后端各自加载），彻底消除双写；但这是重构，须另立卡（PET-18 卡 §「不改任何被测源码」已把这条路划到范围外）。

### 4.3 忙态判定分散在**两处独立判定**，二者可能不同步

| 判定 | 位置 | 依据的数据源 | 现状 |
|---|---|---|---|
| 主窗口侧 | `pet.ts:180` `if (options.busy \|\| !is_interruptible(state.value))` | `busy` = `session.ts:295` 传入的 `useTtsStore().playing`（`tts.ts:66`）；`state.value` = **store 自己记的**上一次派发态 | 靠 `busy` 拦住播报期；store 的 `state` 初始为 `idle`，且**只会被 `emo_*` 改写**（§3） |
| 浮窗侧 | `PetWindow.vue:180` `if (EMOTION_BLOCKED_STATES.includes(pet_state.value))` | `pet_state` = 浮窗实际渲染态 | 见 §4.6：`speak/listen/think/hide` 目前无人派发，**这道闸门近乎空转** |

- 现有防线：播报/听写期间的情绪抑制**实质上只有 `busy` 这一道**。用户正在听写（`useDictation`）但 TTS 未播报时，`playing=false`、store `state` 又不是 `listen`（无生产者），**此时闲聊回复到达会照常演出**——这是设计想避免而实现拦不住的场景。
- 残留窗口 2：store 的 `state` 与浮窗的 `pet_state` 会**永久漂移**——浮窗 1.6s 后本地回落 `idle`，store 的 `state` 仍停在 `emo_happy`（`fall_back_to_idle()` 不回调主窗口，`pet_dispatch` 也没被再调一次）。目前不影响功能（`emo_happy` 属可打断态），但**任何以 store.state 判断「浮窗现在是什么」的代码都会读到脏值**（诊断面板类需求要留意）。
- 建议（不改设计，仅记录）：把回落也回写主窗口（`speak/listen/think` 的生产者接上之后一并解决），或在 PET-18 的测试底座上钉住「回落 = `idle`」双端一致。

### 4.4 冷却窗口内**文案仍会更新气泡**，只是不演姿势（卡未定义，按实现写清）

`PetWindow.vue:368-380`：

```ts
function on_pet_state(payload: unknown): void {
  const p = (payload ?? {}) as PetStatePayload
  if (p.state && p.state in MAP) {
    if (is_emotion_state(p.state)) {
      // 情绪态：文案照更新（气泡跟的是这一条回复），演出则受优先级与冷却约束
      try_emotion(p.state)
    } else {
      clear_emotion()
      apply_state(p.state)
    }
  }
  text.value = typeof p.text === 'string' ? p.text : ''   // ← 与 try_emotion 的结果无关，恒执行
  level.value = typeof p.level === 'number' ? p.level : 0
  if (p.turn_id !== undefined) turn_id.value = String(p.turn_id)
  schedule_emit()
}
```

- 卡 动作 5 的措辞是「**同一情绪** 10s 内最多触发 1 次」，**跨情绪未定义**。实现按「冷却按标签分桶」（`emotion_last_at: Record<PetEmotion, number>`，`:152-155`）处理：`happy` 刚演过 → 10s 内 `happy` 丢弃，但 `sad/excited/shy/worried` **照常演**（各自有独立的 10s 桶）。
- 因此实际行为是：**被冷却拦下的那条消息，气泡文字换了、脸没换**（脸仍是上一条的情绪，或已回落成 idle）。这属于「文字与演出可以不一致」的状态，卡没禁，但读者容易以为冷却连气泡一起拦。
- 另一条相关未定义项：卡说「连续新消息刷新定时器，不叠加」。实现里**只有越过冷却的那次才刷新定时器**；1.6s 内同情绪再来 → 走冷却分支，**不重置**（代码注释给的理由是「连续消息抖动比慢半拍更难看」）。即「不叠加」= 全局单定时器（`emotion_timer` 只有一个，先 clear 再 set），成立；「刷新」= 仅在新一次真正被采纳时刷新，**与卡面字面「连续新消息刷新」略有出入**。

### 4.5 浏览器态（无 `__TAURI__`）的情绪演出**只有 store 记账，没有任何可见效果**（设计使然，需讲清）

- 真链路只在**真壳**里闭合：情绪经 `pet_dispatch` → Rust `emit_to("pet")` → `/pet` 窗口的 `on_pet_state` → `VoiceAvatar`。`/pet` 窗口是**真壳专属**（浏览器里不存在第二个窗口）。
- 浏览器直开时：`call()` 在 `pet.ts:129` 直接 `return false`（`available` 恒 false，不抛错、不弹窗，符合卡 动作 6），主窗口里的 `usePetStore().state/emotion/emotion_source/text` **照样被写**，但**没有任何 UI 消费这些字段**——浏览器里看不到表情、看不到气泡、看不到角色动。
- 前端兜底分类器 `classify_emotion_local()` 在浏览器里也照常运行并打 `console.info('[pet] 后端未下发 emotion，前端兜底为 …（emotion_source=frontend_fallback）')`，**但它兜出来的结果同样无处显示**。
- **务必别把「兜底分类」读成「浏览器里也能看到表情」**：兜底解决的是「后端没带 emotion 时标签从哪来」，不解决「有没有第二个窗口去演」。
- 语义小刺：`dispatch_emotion()` 在这种情况返回 `true`（不看 `call()` 的 false），所以它的 JSDoc「true = 已派发」在浏览器态下应读作「**已记账，未 IPC**」。

### 4.6 浮窗侧「忙态闸门」当前近乎空转（本卡新发现，属结构性缺陷，未擅自改）

见 V-6(g)。`EMOTION_BLOCKED_STATES = ['speak','listen','think','hide']` 与 `BUSY_STATES` 同理，**其中的值都没有生产者**（§3 已证）。后果：

- 「speaking > listening > thinking > 情绪 > idle」这条优先级**目前只靠 `busy: useTtsStore().playing` 一个信号支撑**，`listen/think/hide` 三项**事实上不设防**。
- 这不是「情绪功能坏了」，而是「**打断保护比卡面看起来薄**」。要真正立起这道闸门，需要业务态生产者接线（`task_progress`/`agent_status` → `dispatch('think'/'speak'/…)`），那是审计 #20 的另一半，**本卡范围之外**。

### 4.7 本卡新发现缺陷 · `excited` 的 `ParamBodyAngleZ: 10` 在动效路径上被整帧抹平（未改）

- `emotion_of('excited')` 给了 `ParamBodyAngleZ: 10`（卡 动作 4 明写 excited = 「幅度更大的 `ParamAngleZ` + `ParamBodyAngleZ`」）。
- 但 `frame():509` **无条件**执行 `target.ParamBodyAngleZ = Math.sin(t * 0.5 + 1.2) * 1.2`，写在 pose 合并之后 → 情绪值被身体微摆（±1.2）覆盖。
- 生效路径分析：`apply_pose()`（`:576-591`，只在 `props.paused`/reduced-motion 时走）里 `ParamBodyAngleZ` 能生效；但 reduced-motion 下 `POSTURE_PARAMS` 又把它过滤掉。**唯一能看见 `ParamBodyAngleZ=10` 的组合是 `paused=true 且 reduced_motion=false`**，而 PetWindow 的 `paused = computed(() => reduced.value)`（`:208`）——**两者互斥**。
- **结论：卡 动作 4 给 excited 的「大幅 `ParamBodyAngleZ`」在实际浮窗动效里等于 0 效果**；excited 的「大幅 + 短促」只剩 `ParamAngleZ` 的 `14 + sin(7t)·12`。区分性尚未被破坏（`ParamAngleZ` 独一份），但**与卡面表意不符**。
- 建议（属设计裁决，不在本卡动）：要么把 `frame()` 的身体微摆改成「基线 + 情绪偏移」（`target.ParamBodyAngleZ = pose.ParamBodyAngleZ ?? 0 + sin(...)*1.2`），要么在卡/报告里把这条降级为「仅 AngleZ 摆动」。**本卡不擅自改**（改了要重测 V-5 全档）。

### 4.8 本卡新发现缺陷 · `dodge` / 本地 `fail` 路径不清情绪叠加（未改）

- 业务态经 `on_pet_state()` 到达时会 `clear_emotion()`（`:376`），这是对的。
- 但**绕过 `on_pet_state` 的两条内部路径**——`:436 ['pet://dodge', () => apply_state('dodge')]` 与 `:310 apply_state('fail')`（尺寸回滚）——**不清 `pet_emotion`**。此时 `emotion_timer` 到点执行 `fall_back_to_idle()`，因 `is_emotion_state('dodge'/'fail')` 为假而**早退，且不重置 `pet_emotion`**（`:166-171` 的 `return` 在赋值之前）：

```ts
function fall_back_to_idle(): void {
  emotion_timer = 0
  if (!is_emotion_state(pet_state.value)) return   // ← 早退：pet_emotion 保持原情绪值
  pet_emotion.value = 'neutral'
  …
```

- 后果：角色会在 `dodge`/`fail` 态下**长期带着上一条情绪的姿势叠加**（`emotion_of` 排在合并最后），直到下一次经 `on_pet_state` 的业务/情绪派发才被清掉。窄、可自愈、不崩，但**违反「情绪动作 1.6s 后回落」的表意**。
- 修法（留给主控裁决，本卡不动）：`fall_back_to_idle()` 早退分支里也置 `pet_emotion.value = 'neutral'`；或让那两条路径改走一个统一的 `apply_business_state()` 包装。

### 4.9 V-3/V-4/V-5/V-6 的真壳部分一律「待主控 G-5」

见 §5 汇总表。**本报告未起真壳、未用浏览器态冒充真机**（派发说明 §7 / 卡 §2）。

---

## 5. 未实测项集中表（阻塞原因逐条注明）

| 项 | 判据出处 | 阻塞原因 | 谁能跑 |
|---|---|---|---|
| 真壳 `pet://state` 事件 payload 原文（`state`/`text`/`turn_id`） | V-4 | 真壳未起；`Alt+Space` 单实例资源归主控 | 主控 G-5 |
| 真链路 conversation_message metadata（真 LLM + 真 WS + 真意图分类） | V-3 | 单测把 `get_connection_manager`/`build_chat_model`/`java_callback` 三个依赖换成替身 | 主控 G-5 |
| 6 档真机 Live2D 参数读数 / 截图 | V-5 | 同上（需真壳 `/pet` 窗口 + `coreModel.getParameterValueById` 注入读取） | 主控 G-5 |
| 情绪触发→回落时间轴（t+0 → t+1.6s） | V-6 | 需真壳目测/录帧 | 主控 G-5 |
| 「speaking 期间新情绪不打断」真机验证 | V-6 | 真壳 + 真实播报；且本卡存在 §4.6 的结构性空转，先要确认业务态是否有生产者 | 主控 G-5 |
| `prefers-reduced-motion` 下「只切表情不做位移」实测 | 动作 5 | 需真壳 + 系统缩放/动效开关（卡 §2 禁止子代理调系统缩放） | 主控 G-5 |
| 浏览器态「页面照常渲染、不抛错不弹窗」目测 | V-7 | 未起 dev server 目测；代码层证据是 `call()` 的早退分支 | 子代理可补，但本卡未跑 |
| 连续多条闲聊消息的冷却表现（气泡换、脸不换） | 动作 5 / §4.4 | 需真壳 | 主控 G-5 |
| `pet://state` 丢失 / pet 窗口未就绪时的主窗口无影响 | 动作 6 | 需真壳构造异常窗口时序 | 主控 G-5 |
| 全量 `pytest` 偶发 segfault（`test_ws_auth.py` 段） | 环境 | 非本卡范围；要动 `tests/test_ws_auth.py` 或依赖版本即越界 | 主控排期（建议记独立欠账） |

---

## 6. 复跑命令清单（本报告所有数字都出自这几条）

```bash
# V-2 / V-9（定向）
cd ai-python && PYTHONIOENCODING=utf-8 py -3.14 -m pytest -q tests/test_emotion.py
cd ai-python && PYTHONIOENCODING=utf-8 py -3.14 -m pytest -v tests/test_emotion.py
cd ai-python && PYTHONIOENCODING=utf-8 py -3.14 -m pytest -q -s -k "carries" tests/test_emotion.py   # V-3 metadata 原文

# V-9（全量 + 数量对账 + flake 隔离）
cd ai-python && PYTHONIOENCODING=utf-8 py -3.14 -m pytest -q
cd ai-python && PYTHONIOENCODING=utf-8 py -3.14 -m pytest -q --collect-only
cd ai-python && PYTHONIOENCODING=utf-8 py -3.14 -m pytest -q --collect-only --ignore=tests/test_emotion.py
cd ai-python && PYTHONIOENCODING=utf-8 py -3.14 -m pytest -q tests/test_wake.py

# V-8
cd frontend && D:/Nodejs/npm.cmd run type-check

# V-1 / V-10（零改动与越界自证）
git diff --stat -- desktop/
git diff --stat -- ai-python/app/schemas/ws_events.py
git status --short
diff .run/wave4-A.txt .run/wave4-A-now.txt
git diff --numstat -- <Lane A 8 个已跟踪文件>

# V-4
grep -rn "dispatch_emotion" frontend/src

# 一次性核对脚本（不是回归测试；.run/ 已被 .gitignore:10 忽略）
py -3.14 .run/pet14-event-dump.py       # conversation_message 全信封原文（V-1/V-3）
py -3.14 .run/pet14-charset-check.py    # 前后端词表/阈值/正则比对（§4.2）
```

---

## 7. 停手条件核对（卡 §5 / 派发说明 §7）

| 停手条件 | 是否触发 | 现采依据 |
|---|---|---|
| 必须改 Rust 才能成立 | **未触发** | `git diff --stat -- desktop/` 为空；`pet_dispatch(state: String)` 自由字符串透传（`pet.rs:559-577`） |
| 需改 `capabilities/**` 或新增 IPC 命令 | **未触发** | 未新增命令，`lib.rs:50` 注册表未动 |
| 需新增 WS 事件类型 / 改信封 | **未触发** | `grep '"conversation_message"'` 仍只有 `ws_events.py:70` 一处；信封见 V-1(c) |
| 需为情绪识别加 LLM 调用 | **未触发** | `emotion.py` 只 `import re`，零 IO（`test_classify_emotion_is_pure_and_io_free` 钉住） |
| 现有 20 个 Live2D 参数不足以区分 6 档 | **未触发** | V-5.2 双向核对 `OUT-OF-TABLE: none`；20 个 Id 全部存在于 `hutao.cdi3.json` |
| 真壳起不来 / `pet://state` 收不到 | **不适用**（子代理未起真壳）→ 相关判据标「待 G-5」 | §5 |
| 卡的前提被证伪 | **未证伪**（主控补记 6 条中「无结构化 emotion 定义」「Rust 零改动」两条前提仍成立；其余是行号/路径类修正，已按符号名落实） | §0.1、V-1 |
| 规则分类准确率明显不可用 | **未触发**，但已把系统性偏差列成 V-2.4 局限 6 条 | V-2.4 |

**未提交、未 push**：本报告与 Lane A 的 10 个产出文件全部留在工作区，等主控统一提交（派发说明 §4 纪律 1、§6.4）。
