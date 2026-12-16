"""本文件用途：PET-14「闲聊情绪标签」的**纯规则**分类器。

依据：
  - ``doc/电子规划/p4/cards/PET-14-EMOTION.md`` 动作 1 / 动作 2
  - ``doc/电子规划/p4/PET-Wave4-派发说明.md`` §2 前提修正表、§7 停手条件

主要责任：
  1. 冻结情绪标签白名单（2026-12-16 用户裁决扩到 11 档：原 6 档 +
     surprised/angry/confused/sleepy/proud），取值域之外一律 ``neutral``；
     新增 5 档只由显式表情通道（手动面板 / pet_emote 工具）触发，不进入闲聊词袋；
  2. 用「关键词表 + 标点/叠词权重」给出确定性的情绪判定。

硬边界（写在代码里，防止后来者越线）：
  - **纯规则、零 IO、零网络、零 LLM 调用**：本文件只允许 ``re``/内置类型，
    禁止 import 任何 service、llm、http、db 模块（新增 LLM 调用是派发说明 §7 的停手条件）。
  - 复杂度：对输入单次线性扫描（关键词表是编译期常量，规模固定），
    即 ``O(n)``（n = 文本长度，常数 = 关键词条数）。
  - 只服务「闲聊（intent == chitchat）的 assistant 回复」这一条链路；
    非闲聊消息**不带** emotion 字段——那件事由调用方（orchestrator）负责，不在这里判定。

已知局限（详见 ``doc/电子规划/p4/report/PET-14-报告.md``）：
  词袋规则不看上下文、不识别否定与反讽（「这一点都不棒」会判成 happy），
  命中第一个优先组就返回，因此**只能保证「有区分度」，不能保证「准」**。
"""

from __future__ import annotations

import re
from typing import Final

# ---------------------------------------------------------------------------
# 取值域（动作 1 冻结表，逐字对齐）
# ---------------------------------------------------------------------------

#: 情绪标签白名单（2026-12-16 用户裁决：由 6 档扩到 11 档）。
#: 新增的 surprised / angry / confused / sleepy / proud 只由「手动面板 / pet_emote 工具」
#: 显式触发，**不进入下面的词袋规则**——关键词误判把普通句子演成生气/惊讶，比少演更糟。
EMOTION_LABELS: Final[tuple[str, ...]] = (
    "neutral",
    "happy",
    "excited",
    "sad",
    "worried",
    "shy",
    "surprised",
    "angry",
    "confused",
    "sleepy",
    "proud",
)

#: 缺省标签（未匹配 / 空文本 / 非法取值都回落到它）
DEFAULT_EMOTION: Final[str] = "neutral"

# ---------------------------------------------------------------------------
# 关键词表（全部小写比对；中文词不受大小写影响）
# 优先级 = WORRIED > SAD > SHY > EXCITED > HAPPY > NEUTRAL，命中第一组即返回。
# 排序理由：
#   - worried 最先：求助/出错被读成「低落」会让人误判，需要立刻看到的是「有问题」；
#   - sad 先于 shy：「对不起，搞砸了」是致歉而非害羞，害羞词表里的「不好意思」偏客套语气；
#   - excited 先于 happy：感叹号密集/叠词是更强的信号，「谢谢！太棒了！」该报 excited；
#   - happy 兜在最后：正面词覆盖面最广，最容易与更具体的情绪重叠。
# ---------------------------------------------------------------------------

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

#: 叠词判定阈值：同一字符连续出现 ≥3 次（哈哈哈 / 冲冲冲 / 好好好）
REDUPLICATION_THRESHOLD: Final[int] = 3

#: 感叹号字符集（半角 + 全角）
_EXCLAMATION_CHARS: Final[frozenset[str]] = frozenset("!！")

#: 参与叠词判定的字符（排除标点与空白，避免「……」「!!!」被当成叠词）
_NON_REDUPPLICATING: Final[frozenset[str]] = frozenset(
    " \t\r\n,.!?;:、。，！？；：…—-·~～\"'“”‘’()（）[]【】*"
)

#: 连续同字符（阈值由 ``REDUPLICATION_THRESHOLD`` 推出：连续 3 个 = 首字符 + 重复 2 次；
#: 模块导入时编译一次，运行期无 IO）
_REDUPLICATION_RE: Final[re.Pattern[str]] = re.compile(
    rf"(.)\1{{{REDUPLICATION_THRESHOLD - 1},}}"
)

# ---------------------------------------------------------------------------
# 对外接口
# ---------------------------------------------------------------------------


def normalize_emotion(value: object) -> str:
    """把任意取值收敛到 6 个合法标签内，非法一律 ``neutral``（动作 1 硬约束）。"""
    if isinstance(value, str) and value in EMOTION_LABELS:
        return value
    return DEFAULT_EMOTION


def _has_reduplication(text: str) -> bool:
    """叠词检测：同一**非标点**字符连续出现 ≥3 次。"""
    match = _REDUPLICATION_RE.search(text)
    return bool(match and match.group(1) not in _NON_REDUPLICATING)


def classify_emotion(text: str) -> str:
    """按规则表给出情绪标签（纯规则、无 IO、无 LLM、对文本线性）。

    参数：
        text: 待判定的**回复正文**（闲聊模式下 assistant 的回复文本）。
    返回：
        ``EMOTION_LABELS`` 六值之一；空文本 / 非字符串 / 未命中一律 ``neutral``。
    """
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


__all__ = [
    "DEFAULT_EMOTION",
    "EMOTION_LABELS",
    "EXCLAMATION_THRESHOLD",
    "REDUPLICATION_THRESHOLD",
    "classify_emotion",
    "normalize_emotion",
]
