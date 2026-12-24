"""全局语音唤醒守护（2026-10-28）。

用途：在浏览器关闭时也能监听麦克风，听到「你好，沃博特」后回一句「我在，请说」，
再把紧接着说的那句话转成文本发布出去。

为什么是独立进程：浏览器标签页一关，Web Audio 就停了（D31 把采集放在浏览器侧，
但那只覆盖「应用开着」的场景）。本模块通过 sounddevice 直接拿系统麦克风。

边界（别在这里做）：
  - 不建任务、不碰 Java 鉴权：识别文本先写 Redis，前端轮询决定干什么；
    页面全关时只额外发一次契约 B（``POST /api/v1/internal/wake/execute``）让 Java
    以 X-Internal-Key 通道建任务，失败只记日志、绝不中断监听。
  - 不做唤醒词模型训练：中文唤醒词走「流式 ASR 结果 + 关键词匹配」，
    因为 openWakeWord 没有中文预训练模型（见 doc/电子规划/p4）。
"""

from __future__ import annotations

import array
import asyncio
import difflib
import json
import logging
import os
import queue
import re
import threading
import time
import unicodedata
from collections import deque
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable, Optional, Sequence

from app.core.config import settings
from app.services import wake_arbitration as arb
from app.services.wake_detectors import (
    DEFAULT_KWS_KEYWORDS,
    WakeEvent,
    build_local_kws_detector,
)

logger = logging.getLogger(__name__)

#: 唤醒词变体（ASR 常吞掉「你好」，也常把「沃博特」听成同音字）。
DEFAULT_VARIANTS: tuple[str, ...] = (
    "你好沃博特",
    "您好沃博特",
    "嘿沃博特",
    "沃博特",
)

#: 控制开关与最近一次唤醒结果的 Redis 键。
ENABLED_KEY = "verbot:wake:enabled"
MODE_KEY = "verbot:wake:mode"
LAST_KEY = "verbot:wake:last"

#: 契约 B：页面没打开时把指令交给 Java 建任务的内部端点（X-Internal-Key 通道）。
#: 路径以 ``contracts/openapi/java-api.yaml`` 的 ``internalWakeExecute`` 为准，
#: 由 ``tests/test_wake_contract.py`` 跨层断言；改这里不同步契约会直接红。
WAKE_FALLBACK_PATH = "/api/v1/internal/wake/execute"

#: Java 统一响应体 ``{code, message, data}``：``ResultCode.SUCCESS`` 的取值是 **200**
#: 而不是 0。旧实现只认 0，会把成功当失败（真机日志打「code=200」）。
WAKE_SUCCESS_CODES: tuple[int, ...] = (0, 200)

#: 唤醒词核心（同音容忍只针对这 3 个字）。
CORE_KEYWORD = "沃博特"
#: 核心词逐字同音类：实测 DashScope 把「沃博特」识别成「霍伯特」，
#: 「霍」「伯」都在同音类里，但位置必须对齐，所以不会把正常句子误判成唤醒。
CORE_HOMOPHONES: tuple[frozenset[str], ...] = (
    frozenset("沃霍我卧握"),
    frozenset("博伯波勃搏薄驳泊"),
    frozenset("特得德忒"),
)
#: 允许「问候语 + 核心词」组合；问候语之后的核心词按同音类容忍。
GREETINGS: tuple[str, ...] = ("你好", "您好", "嘿", "嗨", "喂")

#: 从指令里剪掉唤醒词后要顺手去掉的行首标点。
_LEAD_PUNCT = "，,。.、！!？?：:；; \t\r\n"


def _chunk_rms(chunk: bytes) -> float:
    """一块 16bit PCM 的均方根（只用于心跳观测，不做信号处理）。"""
    if not chunk:
        return 0.0
    samples = array.array("h")
    samples.frombytes(chunk[: len(chunk) // 2 * 2])
    if not samples:
        return 0.0
    return (sum(s * s for s in samples) / len(samples)) ** 0.5 / 32768.0


def normalize_text(text: str) -> str:
    """去掉空白、标点、全角符号，只留中日韩文字与字母数字（用于关键词比对）。"""
    if not text:
        return ""
    folded = unicodedata.normalize("NFKC", text).lower()
    return re.sub(r"[^0-9a-z\u4e00-\u9fff]", "", folded)


def _message_of(payload: Any) -> str:
    """从 Java 统一响应体里取可读文案（取不到就空串，日志不抛异常）。"""
    if isinstance(payload, dict):
        message = payload.get("message")
        if isinstance(message, str):
            return message
    return ""


def _describe_exception(exc: BaseException, *, limit: int = 6) -> str:
    """把异常链上的可读原因串起来（用于兜底失败的运维日志）。

    ``httpx.ConnectError`` 自己只会说 ``All connection attempts failed``，
    真正的原因（如 ``[WinError 10061] 由于目标计算机积极拒绝，无法连接。``）
    挂在更深的 ``__cause__`` / ``__context__`` 上，也可能被包在
    ``ExceptionGroup`` 里。只打顶层消息等于「静默失败」，运维无法判断
    是 Java 没起、端口写错还是防火墙。
    """
    parts: list[str] = []
    seen: set[int] = set()
    pending: list[BaseException] = [exc]
    while pending and len(parts) < limit:
        current = pending.pop(0)
        if id(current) in seen:
            continue
        seen.add(id(current))
        text = str(current).strip()
        if text and text not in parts:
            parts.append(text)
        for sub in getattr(current, "exceptions", None) or ():
            pending.append(sub)
        for nxt in (current.__cause__, current.__context__):
            if nxt is not None:
                pending.append(nxt)
    return " / ".join(parts)


#: PortAudio 表示「设备被独占/不可用」的关键词（不同驱动文案不同，只能按关键字判）。
_DEVICE_BUSY_HINTS: tuple[str, ...] = (
    "busy",
    "unavailable",
    "unanticipated host error",
    "device or resource busy",
    "exclusive",
    "已被占用",
    "不可用",
)


def _is_device_busy(exc: BaseException) -> bool:
    """打开麦克风失败是否属于「被别的程序占用」，用于 status 区分三态。"""
    text = f"{type(exc).__name__}: {exc}".lower()
    return any(hint in text for hint in _DEVICE_BUSY_HINTS)


def _common_prefix_len(left: str, right: str) -> int:
    """两段文本的公共前缀长度。

    用来区分「上游改写同一句（前缀基本一致）」和「用户换了新一句（前缀无关）」：
    只有前者才允许把已经见过的长文本当成水位保留下来。
    """
    limit = min(len(left), len(right))
    index = 0
    while index < limit and left[index] == right[index]:
        index += 1
    return index


def _covered_ratio(needle: str, haystack: str) -> float:
    """``needle`` 有多少比例按顺序出现在 ``haystack`` 里（0~1）。

    只比前缀不够用：上游重新定稿时会插标点、换同音字，前缀第 2 个字就可能
    对不上，但整段内容其实还在。这里按「匹配块总量 / needle 长度」判断
    「已消费的文本是否仍原样留在新全文里」，用来区分「同一段话被重新定稿」
    和「用户换了新一句」。
    """
    if not needle:
        return 0.0
    matcher = difflib.SequenceMatcher(None, needle, haystack, autojunk=False)
    matched = sum(block.size for block in matcher.get_matching_blocks())
    return matched / len(needle)


def _core_like(window: str) -> bool:
    """逐位判断是否落在核心词的同音类里（「霍伯特」「沃博得」都算）。"""
    if len(window) != len(CORE_HOMOPHONES):
        return False
    return all(char in cluster for char, cluster in zip(window, CORE_HOMOPHONES))


def find_wake_span(
    text: str, variants: Sequence[str] = DEFAULT_VARIANTS
) -> tuple[Optional[str], int]:
    """返回 ``(命中的变体, 归一化文本里需要剪掉的前缀长度)``；未命中返回 ``(None, 0)``。

    三级判定，从严到松：
      1. 变体整串出现（含流式 partial 只到一半的前缀形态）；
      2. 「问候语 + 核心词」，核心词允许 1 个同音错字——实测 ASR 把「沃博特」
         识别成「霍伯特」，只做精确匹配会**永远唤不醒**；
      3. 单独的核心词，仅对短句（<=8 字）放开同音容忍：长句里「个博特」这种
         片段和核心词也只差一个字，不设门槛会把正常说话误判成唤醒。
    """
    normalized = normalize_text(text)
    if not normalized:
        return None, 0

    for variant in variants:
        key = normalize_text(variant)
        if not key:
            continue
        index = normalized.find(key)
        if index >= 0:
            return variant, index + len(key)
    # 流式 partial 常常只到「你好沃博」还没出「特」：整串是某变体的前缀也算唤醒。
    # 门槛 3 个字，避免「沃」「博」误触。
    if len(normalized) >= 3:
        for variant in variants:
            key = normalize_text(variant)
            if key and key.startswith(normalized):
                return variant, len(normalized)

    core = normalize_text(CORE_KEYWORD)
    for greeting in GREETINGS:
        head = normalize_text(greeting)
        index = normalized.find(head)
        if index < 0:
            continue
        start = index + len(head)
        if _core_like(normalized[start : start + len(core)]):
            return f"{greeting}{CORE_KEYWORD}", start + len(core)

    if len(normalized) <= 8:
        for index in range(len(normalized) - len(core) + 1):
            if _core_like(normalized[index : index + len(core)]):
                return CORE_KEYWORD, index + len(core)
    return None, 0


def match_wake(text: str, variants: Sequence[str] = DEFAULT_VARIANTS) -> Optional[str]:
    """命中唤醒词返回命中的变体，否则 None。"""
    return find_wake_span(text, variants)[0]


def _cut_index(text: str, normalized_count: int) -> int:
    """把「归一化文本里的第 N 个字」映射回原文下标。"""
    seen = 0
    for index, char in enumerate(text):
        if normalize_text(char):
            seen += 1
            if seen >= normalized_count:
                return index + 1
    return len(text)


def _removed_repeat(previous: str, current: str, shared: int) -> bool:
    """仅当 ASR 新稿恰好删去紧邻的重复片段，才接受这种缩短。"""
    size = len(previous) - len(current)
    return (
        2 <= size <= shared
        and previous[shared - size : shared] == previous[shared : shared + size]
        and previous[shared + size :] == current[shared:]
    )


def strip_wake(text: str, variants: Sequence[str] = DEFAULT_VARIANTS) -> str:
    """剪掉唤醒词，返回真正的指令文本。

    必要的理由：唤醒词和指令常常落在同一句里，按「含唤醒词就丢弃」处理会把
    用户的指令整句吞掉。
    """
    matched, cut = find_wake_span(text, variants)
    if not matched or cut <= 0:
        return text
    return text[_cut_index(text, cut) :].lstrip(_LEAD_PUNCT)


_WAKE_FILLER_CHARS = frozenset("嗯啊呃哦唉呢吧呀那个这")


def _locate_wake_normalized(normalized: str, variants: Sequence[str]) -> Optional[tuple[str, int, int]]:
    """在归一化文本里定位唤醒词 ``(变体, start_idx, end_idx)``（规则与 ``find_wake_span`` 一致）。"""
    if not normalized:
        return None
    for variant in variants:
        key = normalize_text(variant)
        if not key:
            continue
        index = normalized.find(key)
        if index >= 0:
            return variant, index, index + len(key)
    if len(normalized) >= 3:
        for variant in variants:
            key = normalize_text(variant)
            if key and key.startswith(normalized):
                return variant, 0, len(normalized)
    core = normalize_text(CORE_KEYWORD)
    for greeting in GREETINGS:
        head = normalize_text(greeting)
        index = normalized.find(head)
        if index < 0:
            continue
        start = index + len(head)
        if _core_like(normalized[start : start + len(core)]):
            return f"{greeting}{CORE_KEYWORD}", index, start + len(core)
    if len(normalized) <= 8:
        for index in range(len(normalized) - len(core) + 1):
            if _core_like(normalized[index : index + len(core)]):
                return CORE_KEYWORD, index, index + len(core)
    return None


def _match_passive_wake(
    seg: str, variants: Sequence[str]
) -> tuple[Optional[str], int, int]:
    """收口守卫期内的保守唤醒匹配：要求唤醒词出现在增量开头（前面只允许少量语气词）。

    用来挡住「已消费句子上游重定稿后残留的尾巴」（如 ``列表，沃博特。``）再次触发唤醒。
    返回 ``(变体, 归一化起点, 原文切点下标)``。
    """
    norm = normalize_text(seg)
    hit = _locate_wake_normalized(norm, variants)
    if hit is None:
        return None, 0, 0
    matched, start_idx, end_idx = hit
    prefix = norm[:start_idx]
    if len(prefix) > 3 or any(ch not in _WAKE_FILLER_CHARS for ch in prefix):
        return None, 0, 0
    return matched, start_idx, _cut_index(seg, end_idx)


def _slice_after_prefix(full_text: str, prefix: str) -> str:
    """从全文 ``full_text`` 中切掉 ``prefix``（支持标点差异的归一化对齐）之后的原文。"""
    if not prefix:
        return full_text
    if full_text.startswith(prefix):
        return full_text[len(prefix) :]
    np = normalize_text(prefix)
    nf = normalize_text(full_text)
    if np and nf.startswith(np):
        return full_text[_cut_index(full_text, len(np)) :]
    return full_text


def _strip_leading_wake_words(text: str, variants: Sequence[str]) -> str:
    """连续剪掉开头残留的唤醒词（覆盖 ASR 重发把唤醒词拼进同一句的情况）。"""
    out = (text or "").strip()
    for _ in range(4):
        if not out:
            return ""
        nxt = strip_wake(out, variants).strip()
        if nxt == out:
            return out
        out = nxt
    return out


def _merge_fragment(prev_raw: str, frag: str) -> str:
    """纯增量（``current_text()`` 为空）模式下合并相邻片段。

    与上一段高度同源（上游重发/演进同一句话）时替换，否则拼接；定稿回缩造成的长度
    缩短由外层 ``collected`` 高水位保护，不会丢指令。
    """
    if not prev_raw:
        return frag
    if not frag:
        return prev_raw
    np, nf = normalize_text(prev_raw), normalize_text(frag)
    if not nf:
        return prev_raw
    shared = _common_prefix_len(np, nf)
    if np and nf.startswith(np):
        return frag
    if shared >= 2 and shared >= max(len(np), len(nf)) // 2:
        return frag
    return prev_raw + frag


#: 回声片段与应答文本的最低相似度。低于它宁可不剪（宁可多留几个字，
#: 也不要把用户真正的指令误删）。
_ECHO_MIN_RATIO = 0.6


def _normalized_with_map(text: str) -> tuple[str, list[int]]:
    """归一化文本，并记下每个字在原文里的下标（便于剪回声时定位）。"""
    chars: list[str] = []
    index_map: list[int] = []
    for index, char in enumerate(text):
        norm = normalize_text(char)
        if not norm:
            continue
        chars.append(norm)
        index_map.append(index)
    return "".join(chars), index_map


def strip_reply_echo(text: str, reply: str) -> str:
    """把「播报被麦克风收回、又被 ASR 转写出来」的片段从指令里剥掉。

    同一个声卡上播报与收音无法自然隔离：应答从扬声器出去、再经麦克风回来
    （实测「我在，请说」被识别成「我在行」/「我在请说」）。而唤醒后**不能**
    为了防自听丢帧（那会把用户跟着唤醒词说的指令一起丢掉，实测只剩「表」），
    所以只能在收口时把这段回声从文本里剪掉。

    做法：在归一化文本上滑窗（窗口宽度取应答字数 ±2），与应答做相似度比对，
    相似度最高且 >= ``_ECHO_MIN_RATIO`` 的窗口视为回声并删除；最多删 3 段。
    """
    if not text or not reply:
        return text
    reply_norm = normalize_text(reply)
    if not reply_norm:
        return text

    result = text
    for _ in range(3):
        norm, index_map = _normalized_with_map(result)
        lowest = max(2, len(reply_norm) - 2)
        if len(norm) < lowest:
            break
        best_ratio, best_start, best_size = 0.0, -1, 0
        highest = min(len(norm), len(reply_norm) + 2)
        for size in range(lowest, highest + 1):
            for start in range(0, len(norm) - size + 1):
                ratio = difflib.SequenceMatcher(
                    None, norm[start : start + size], reply_norm
                ).ratio()
                if ratio > best_ratio:
                    best_ratio, best_start, best_size = ratio, start, size
        if best_start < 0 or best_ratio < _ECHO_MIN_RATIO:
            break
        cut_start = index_map[best_start]
        cut_end = index_map[best_start + best_size - 1] + 1
        head = result[:cut_start].rstrip(_LEAD_PUNCT)
        tail = result[cut_end:].lstrip(_LEAD_PUNCT)
        result = f"{head} {tail}".strip()
    return result


@dataclass
class WakeConfig:
    """运行参数（都可用环境变量覆盖，见 ``from_env``）。"""

    sample_rate: int = 16000
    block_ms: int = 20
    #: 最小触发间隔（两次唤醒之间的硬间隔），防止同一句话触发多次
    cooldown_s: float = 4.0
    #: 连续命中几次才真正唤醒：流式 partial 会重复出同一句，连续 2 次能挡掉
    #: 「只闪过一帧近似音」的误唤醒；设为 1 等于关闭确认。
    confirm_hits: int = 2
    #: 唤醒后等待用户说话的静音阈值（超过就结束这句）
    utterance_silence_s: float = 0.9
    #: 单句上限，防止一直有环境噪声时录不停
    utterance_max_s: float = 12.0
    #: 唤醒后等这么久再播报应答。用户说完唤醒词就停（正常交互）才播；
    #: 唤醒词后面直接接着说指令时会跳过——否则应答与用户语音重叠，回声会把
    #: 指令盖掉（真机实测「列出任务列表」只剩「表」）。
    ack_delay_s: float = 0.6
    reply_text: str = "我在，请说"
    variants: tuple[str, ...] = DEFAULT_VARIANTS
    #: 唤醒模式：``asr_fallback``（流式 ASR + 关键词，兼容回退）/ ``local_kws``（本地 KWS）/ ``disabled``
    wake_mode: str = "asr_fallback"
    #: 本地 KWS 模型目录（或父目录自动下钻）；空则用仓库 ``.run/kws-models``
    local_model: str = ""
    #: 本地 KWS 关键词（逗号分隔配置）；默认收敛为主唤醒词「你好沃博特」
    kws_keywords: tuple[str, ...] = ("你好沃博特",)
    keywords_score: float = 1.5
    keywords_threshold: float = 0.25
    kws_vendor: str = ""
    #: S0 全局入口本地 VAD 门控（local_kws 模式下静音不送检测器）
    require_vad: bool = True
    preroll_ms: int = 250
    postroll_ms: int = 320
    #: 前端指令认领超时（超时未认领或认领后迟迟未 ack 则回 Java 兜底）
    ui_claim_timeout_s: float = 5.0
    ui_ack_timeout_s: float = 20.0
    #: 归属用户 ID（用于无 presence 时的 tts_playing 回声键查询与 Java 兜底）
    user_id: int = 0

    @classmethod
    def from_env(cls) -> "WakeConfig":
        import os

        def _f(name: str, default: float) -> float:
            raw = os.getenv(name)
            return float(raw) if raw else default

        def _i(name: str, default: int) -> int:
            raw = os.getenv(name)
            return int(raw) if raw else default

        return cls(
            cooldown_s=_f("VERBOT_WAKE_COOLDOWN", 4.0),
            confirm_hits=max(1, _i("VERBOT_WAKE_CONFIRM", 2)),
            utterance_silence_s=_f("VERBOT_WAKE_SILENCE", 0.9),
            utterance_max_s=_f("VERBOT_WAKE_MAX_UTTERANCE", 12.0),
            ack_delay_s=_f("VERBOT_WAKE_ACK_DELAY", 0.6),
            reply_text=os.getenv("VERBOT_WAKE_REPLY", "我在，请说"),
            wake_mode=(os.getenv("VERBOT_WAKE_MODE") or getattr(settings, "verbot_wake_mode", "asr_fallback") or "asr_fallback").strip().lower(),
            local_model=(os.getenv("VERBOT_WAKE_LOCAL_MODEL") or getattr(settings, "verbot_wake_local_model", "") or "").strip(),
            kws_keywords=tuple(
                k.strip()
                for k in os.getenv("VERBOT_WAKE_KWS_KEYWORDS", "你好沃博特").split(",")
                if k.strip()
            )
            or ("你好沃博特",),
            keywords_score=_f("VERBOT_WAKE_KWS_SCORE", 1.5),
            keywords_threshold=_f("VERBOT_WAKE_KWS_THRESHOLD", 0.25),
            kws_vendor=(os.getenv("VERBOT_WAKE_KWS_VENDOR") or getattr(settings, "verbot_wake_kws_vendor", "") or "").strip(),
            require_vad=(os.getenv("VERBOT_WAKE_REQUIRE_VAD", "true").strip().lower() not in ("0", "false", "no", "off")),
            preroll_ms=_i("VERBOT_WAKE_PREROLL_MS", 250),
            postroll_ms=_i("VERBOT_WAKE_POSTROLL_MS", 320),
            ui_claim_timeout_s=_f("VERBOT_WAKE_UI_CLAIM_TIMEOUT", 5.0),
            ui_ack_timeout_s=_f("VERBOT_WAKE_UI_ACK_TIMEOUT", 20.0),
            user_id=int(
                os.getenv("VERBOT_WAKE_USER_ID")
                or getattr(settings, "verbot_wake_user_id", 0)
                or 0
            ),
        )


class WakeController:
    """开关与状态：标志存 Redis（``verbot:wake:enabled`` / ``verbot:wake:last``）。"""

    def __init__(self, redis_client: Any = None) -> None:
        self._injected = redis_client
        self._owned: Any = None
        self._loop: Any = None

    def _client(self) -> Any:
        """按「当前事件循环」取客户端。

        不能用 ``state.get_redis()`` 的进程级单例：守护进程跑在线程里、用的是独立
        事件循环，复用主循环的客户端会抛 ``Future attached to a different loop``
        （2026-10-28 真机实测：唤醒成功后写 Redis 时整线程崩掉）。
        """
        if self._injected is not None:
            return self._injected
        loop = asyncio.get_running_loop()
        if self._owned is None or self._loop is not loop:
            from app.core.state import create_redis

            self._owned = create_redis()
            self._loop = loop
        return self._owned

    async def aclose(self) -> None:
        """释放自建客户端（注入的客户端由调用方负责）。"""
        owned, self._owned, self._loop = self._owned, None, None
        if owned is None:
            return
        try:
            await owned.aclose()
        except Exception:  # noqa: BLE001 - 关连接失败不影响退出
            logger.debug("关闭唤醒 Redis 客户端失败", exc_info=True)

    async def is_enabled(self) -> bool:
        raw = await self._client().get(ENABLED_KEY)
        return raw in (b"1", "1", 1, True)

    async def set_enabled(self, enabled: bool) -> None:
        await self._client().set(ENABLED_KEY, "1" if enabled else "0")

    async def get_mode_override(self) -> Optional[str]:
        """读取 Redis 运行时模式覆盖（未设置 / 空串 → None，用环境变量配置）。"""
        try:
            raw = await self._client().get(MODE_KEY)
        except Exception:  # noqa: BLE001 - 覆盖键读取失败退回 env 模式
            return None
        if isinstance(raw, bytes):
            raw = raw.decode("utf-8", errors="ignore")
        val = str(raw or "").strip().lower()
        return val if val in ("local_kws", "asr_fallback", "disabled") else None

    async def set_mode_override(self, mode: Optional[str]) -> None:
        val = (mode or "").strip().lower()
        client = self._client()
        if not val:
            if hasattr(client, "delete"):
                await client.delete(MODE_KEY)
            else:
                await client.set(MODE_KEY, "")
            return
        if val not in ("local_kws", "asr_fallback", "disabled"):
            raise ValueError(f"非法唤醒模式：{mode!r}")
        await client.set(MODE_KEY, val)

    async def publish_utterance(self, text: str, *, matched: str, user_id: Optional[int] = None) -> None:
        owner = int(user_id if user_id is not None else (getattr(settings, "verbot_wake_user_id", 0) or 0))
        payload = json.dumps(
            {
                "text": text,
                "matched": matched,
                "at": int(time.time()),
                # 安全修复 #5：携带归属用户，/voice/wake/last 只允许该用户取走
                "user_id": owner,
            },
            ensure_ascii=False,
        )
        await self._client().set(LAST_KEY, payload, ex=600)

    async def last_utterance(self) -> Optional[dict[str, Any]]:
        raw = await self._client().get(LAST_KEY)
        if not raw:
            return None
        if isinstance(raw, bytes):
            raw = raw.decode("utf-8")
        return json.loads(raw)


def _speak_blocking(text: str) -> None:
    """真正把一句话读完（阻塞）；只在后台线程里调用。"""
    try:
        import subprocess

        escaped = text.replace("'", "''")
        subprocess.run(
            [
                "powershell",
                "-NoProfile",
                "-Command",
                "Add-Type -AssemblyName System.Speech; "
                f"(New-Object System.Speech.Synthesis.SpeechSynthesizer).Speak('{escaped}')",
            ],
            check=False,
            timeout=10,
            capture_output=True,
        )
    except Exception:  # noqa: BLE001 - 播报失败不影响继续听
        logger.debug("唤醒播报失败", exc_info=True)


def speak_reply(text: str) -> None:
    """用 Windows 自带 SAPI 朗读一句（零额外依赖；失败不阻塞监听）。

    不用 ``services/tts.py``：那条链路返回 mp3，还要解码 + 播放设备，
    对「我在，请说」这种固定短句不值得。

    **必须异步**：同步播一句要 1~4 秒，这段时间主循环不消费麦克风，用户跟着
    唤醒词说出的指令会被整段丢掉（真机实测「列出任务列表」只剩「表」）。
    这里只负责起一个后台线程，立即返回；回声由 ``strip_reply_echo`` 收口时剪掉。
    """
    if not text:
        return
    try:
        threading.Thread(
            target=_speak_blocking, args=(text,), name="wake-ack", daemon=True
        ).start()
    except Exception:  # noqa: BLE001 - 起线程失败也不影响监听
        logger.debug("唤醒播报线程启动失败", exc_info=True)


class WakeFallbackClient:
    """把唤醒指令交给 Java 建任务（契约 B，best-effort）。

    请求体字段与 ``contracts/openapi/java-api.yaml#WakeExecuteRequest`` 一一对应
    （``user_id`` / ``agent_id`` / ``input_text`` / ``workspace_path``），
    不要自己发明字段名——Java 侧 ``input_text`` 是 ``@NotBlank``，字段名错了必 400。

    为什么不复用 ``java_callback.JavaCallbackClient``：
      后者按 ``settings.java_api_base_url`` 建连、带 1+3 次指数退避（最长 13 秒）并写死信。
      它跑在唤醒监听线程里会把麦克风音频堆到丢帧，而兜底只是「发一次，失败就记日志」。
      这里沿用它的客户端风格：惰性创建 ``httpx.AsyncClient`` 单例，不每次新建连接。
    """

    def __init__(
        self,
        base_url: str,
        *,
        user_id: int,
        agent_id: int,
        workspace_path: Optional[str] = None,
        timeout: float = 3.0,
    ) -> None:
        self._base_url = base_url.rstrip("/")
        self._user_id = user_id
        self._agent_id = agent_id
        self._workspace_path = (workspace_path or "").strip() or None
        self._timeout = timeout
        self._client: Any = None
        self._loop: Any = None

    def _ensure_client(self) -> Any:
        """按「当前事件循环」取客户端（与 ``WakeController._client`` 同样的理由）。

        ``asyncio.run`` 每次都会新建事件循环，旧的连接池不能跨循环复用，
        所以循环变了就换一个客户端；旧池随旧循环一起废弃，不做跨循环 ``aclose``。
        """
        # R-04：Java 内部端点走内部工厂（trust_env=False），
        # 不读取宿主 HTTP(S)_PROXY/NO_PROXY（异常 NO_PROXY 会让 httpx 构造阶段抛 InvalidURL）。
        from app.core.http import internal_async_client

        loop = asyncio.get_running_loop()
        if self._client is None or self._loop is not loop:
            self._client = internal_async_client(
                base_url=self._base_url, timeout=self._timeout
            )
            self._loop = loop
        return self._client

    def build_body(self, text: str) -> dict[str, Any]:
        """构造请求体：字段名必须与契约 ``WakeExecuteRequest`` 完全一致。

        抽成独立方法是为了让 ``tests/test_wake_contract.py`` 能直接拿它跟
        ``java-api.yaml`` 的 ``required`` / ``properties`` 对拍（字段名漂移即红）。
        """
        body: dict[str, Any] = {
            "user_id": self._user_id,
            "agent_id": self._agent_id,
            "input_text": text,
        }
        if self._workspace_path:
            body["workspace_path"] = self._workspace_path
        return body

    async def deliver(
        self,
        text: str,
        *,
        at: Optional[int] = None,
        request_id: Optional[str] = None,
        workspace_path: Optional[str] = None,
        agent_id: Optional[int] = None,
    ) -> bool:
        """发一次契约 B 请求；成功返回 ``True``，任何失败返回 ``False``（不抛异常）。

        只发契约里声明的字段：Java 侧 ``fail-on-unknown-properties`` 虽然关着，
        但多发的字段没人消费，留着只会让人误以为契约里有 ``at``。
        """
        sent_at = int(at if at is not None else time.time())
        body = self.build_body(text)
        if workspace_path and workspace_path.strip():
            body["workspace_path"] = workspace_path.strip()
        if agent_id is not None and int(agent_id) > 0:
            body["agent_id"] = int(agent_id)
        if request_id and request_id.strip():
            body["request_id"] = request_id.strip()

        try:
            internal_key = settings.require_internal_task_key()
        except RuntimeError:
            logger.warning("唤醒兜底失败：INTERNAL_KEY 未配置（与 Java 侧必须一致）")
            return False

        try:
            response = await self._ensure_client().post(
                WAKE_FALLBACK_PATH,
                json=body,
                headers={"X-Internal-Key": internal_key, "Accept": "application/json"},
            )
        except Exception as exc:  # noqa: BLE001 - 兜底失败绝不中断监听
            logger.warning(
                "唤醒兜底失败（%s：%s）path=%s，继续监听",
                type(exc).__name__,
                _describe_exception(exc),
                WAKE_FALLBACK_PATH,
            )
            return False

        if response.status_code >= 400:
            logger.warning(
                "唤醒兜底失败（HTTP %s）path=%s，继续监听",
                response.status_code,
                WAKE_FALLBACK_PATH,
            )
            return False

        # Java 统一响应体 {code, message, data}：HTTP 200 也可能带业务错误码。
        # 成功码是 200（ResultCode.SUCCESS），不是 0；两者都认，其余一律记失败。
        code: Any = None
        try:
            payload = response.json()
            if isinstance(payload, dict):
                code = payload.get("code")
        except ValueError:
            payload = None
        if code is not None and code not in WAKE_SUCCESS_CODES:
            logger.warning("唤醒兜底失败（继续监听）：code=%s message=%s", code, _message_of(payload))
            return False

        logger.info("唤醒兜底成功：at=%s len=%d", sent_at, len(text))
        return True


def fallback_status() -> dict[str, Any]:
    """兜底路由是否启用及原因（``wake_cli status`` 直接输出这段）。"""
    missing = settings.wake_fallback_missing
    enabled = not missing
    return {
        "enabled": enabled,
        "endpoint": (
            f"{settings.verbot_wake_fallback_url.rstrip('/')}{WAKE_FALLBACK_PATH}"
            if enabled
            else None
        ),
        "reason": None if enabled else "缺少 " + " / ".join(missing),
        "user_id": settings.verbot_wake_user_id,
        "agent_id": settings.verbot_wake_agent_id,
        "workspace_configured": bool(settings.verbot_wake_workspace.strip()),
    }


def build_wake_fallback() -> tuple[Optional[WakeFallbackClient], str]:
    """按三要件装配兜底客户端；返回 ``(客户端, 未启用原因)``。

    三要件（URL + USER_ID + AGENT_ID）缺一即视为未启用，**不伪造成功**。
    """
    status = fallback_status()
    if not status["enabled"]:
        return None, str(status["reason"])
    return (
        WakeFallbackClient(
            settings.verbot_wake_fallback_url,
            user_id=settings.verbot_wake_user_id,
            agent_id=settings.verbot_wake_agent_id,
            workspace_path=settings.verbot_wake_workspace,
        ),
        "",
    )


async def enqueue_command(
    redis_client: Any,
    user_id: int,
    text: str,
    *,
    context: Optional[dict[str, Any]] = None,
    matched: str = "wake",
    request_id: Optional[str] = None,
) -> dict[str, Any]:
    """模块级入口：写入 ``verbot:wake:queue:{user_id}``（方便路由与测试统一调用/替换）。"""
    return await arb.enqueue_command(
        redis_client, user_id, text, matched=matched, request_id=request_id, extra=context
    )


async def resolve_wake_user_id(redis_client: Any, preferred: int = 0) -> int:
    """解析当前监听用户 ID：显式值 / 配置 ``VERBOT_WAKE_USER_ID`` 优先，否则找在线前端 presence。"""
    uid = int(preferred or getattr(settings, "verbot_wake_user_id", 0) or 0)
    if uid > 0 or redis_client is None:
        return uid
    try:
        keys = await redis_client.keys("verbot:wake:presence:*")
    except Exception:  # noqa: BLE001 - FakeRedis 可能没有 keys
        return 0
    for raw_key in keys or []:
        key = raw_key.decode("utf-8") if isinstance(raw_key, bytes) else str(raw_key)
        suffix = key.rsplit(":", 1)[-1]
        if suffix.isdigit():
            p = await arb.read_presence(redis_client, int(suffix))
            if p is not None:
                return int(suffix)
    return 0


@dataclass
class WakeDaemon:
    """后台监听进程的主体。

    可测性：``audio_source`` 与 ``transcriber`` 都可注入，单测不需要真麦克风；
    生产环境由 ``build_default_daemon`` 装配 sounddevice + 现有 ASR 服务。
    """

    config: WakeConfig = field(default_factory=WakeConfig.from_env)
    controller: Optional[WakeController] = None
    speak: Callable[[str], None] = speak_reply
    audio_source: Optional[Callable[[], queue.Queue]] = None
    transcriber: Optional[Callable[[bytes], str]] = None
    #: 生产链路：返回一个已实现 ``open/push_audio_chunk/commit/close`` 的流式会话
    #: （``app.services.asr.StreamingAsrSession``）；提供它就优先于 ``transcriber``。
    asr_session_factory: Optional[Callable[[], Any]] = None
    #: 供单测观察：每次唤醒/收回文本都会记一条
    events: list[dict[str, Any]] = field(default_factory=list)
    #: 生产环境由 ``build_default_daemon`` 挂上的 sounddevice 流（必须持有引用，
    #: 否则对象被回收时会关流并让回调线程崩在原生层）
    audio_stream: Any = None
    #: 契约 B 兜底客户端（POST /api/v1/internal/wake/execute；未配置时为 None，
    #: 首次唤醒时按三要件惰性解析）
    fallback: Optional[WakeFallbackClient] = None
    _fallback_resolved: bool = False
    _fallback_reason: str = ""

    _stop: threading.Event = field(default_factory=threading.Event)
    _thread: Optional[threading.Thread] = None
    _last_wake_at: float = 0.0
    #: 连续命中计数（达到 ``config.confirm_hits`` 才真正唤醒）
    _confirm_count: int = 0
    #: 收音/唤醒窗口实时遥测（落盘到 wake.state.json，供前端动画与倒计时）
    capture_info: dict[str, Any] = field(default_factory=dict)
    #: 麦克风状态：unknown / listening / busy / error / stopped（status 三态用）
    mic_state: str = "unknown"
    mic_error: str = ""
    #: 状态落盘路径（``wake_cli run --state-file`` 传入；为空则只记在内存）
    state_file: Optional[str] = None
    #: 可注入本地 KWS 检测器（单测桩）；为空且 wake_mode=local_kws 时按配置构造
    kws_detector: Any = None
    #: 可注入本地 VAD 流（单测桩）；``None`` 时按 ``require_vad`` 自动装配
    vad_stream: Any = None
    #: S0~S3 阶段：passive_listening / wake_confirmed / command_capture / execute
    stage: str = "passive_listening"
    #: 唤醒链路可观测指标（计数器 + 延迟样本）
    metrics: dict[str, Any] = field(
        default_factory=lambda: {
            "vad_started": 0,
            "vad_ended": 0,
            "kws_detected": 0,
            "asr_fallback_used": 0,
            "false_wake": 0,
            "missed_wake": 0,
            "echo_filtered": 0,
            "utterance_truncated": 0,
            "wake_latency_ms_samples": 0,
            "command_latency_ms_samples": 0,
            "ui_queue_dispatched": 0,
            "java_fallback_delivered": 0,
        }
    )
    _wake_latencies_ms: list[float] = field(default_factory=list, repr=False)
    _cmd_latencies_ms: list[float] = field(default_factory=list, repr=False)
    _wake_started_monotonic: float = 0.0
    _last_state_persist: float = 0.0
    _ui_fallback_tasks: set[Any] = field(default_factory=set, repr=False)

    # -- 状态落盘 ------------------------------------------------------------

    def _set_mic_state(self, state: str, error: str = "") -> None:
        """更新麦克风状态；状态变化立即写盘。"""
        changed = self.mic_state != state or self.mic_error != error
        self.mic_state = state
        self.mic_error = error
        if changed:
            self._persist_state(force=True)

    def _update_capture(
        self,
        stage: str,
        *,
        partial_text: str = "",
        started_mono: Optional[float] = None,
        last_change_mono: Optional[float] = None,
        in_speech: bool = False,
    ) -> None:
        """更新 S0~S3 阶段与收音遥测（阶段切换立即落盘，文本刷新走 0.5s 节流）。"""
        now_wall = time.time()
        now_mono = time.monotonic()
        stage_changed = self.stage != stage or bool(self.capture_info.get("active")) != (
            stage != "passive_listening"
        )
        self.stage = stage
        if stage == "passive_listening":
            self.capture_info = {
                "active": False,
                "stage": stage,
                "partial_text": "",
                "in_speech": False,
                "updated_at": now_wall,
            }
            self._persist_state(force=True)
            return
        started_at = (
            now_wall
            if started_mono is not None or not self.capture_info.get("started_at")
            else float(self.capture_info["started_at"])
        )
        last_change_at = (
            now_wall - max(0.0, now_mono - last_change_mono)
            if last_change_mono is not None
            else float(self.capture_info.get("last_change_at") or started_at)
        )
        self.capture_info = {
            "active": True,
            "stage": stage,
            "started_at": started_at,
            "max_s": float(self.config.utterance_max_s),
            "silence_s": float(self.config.utterance_silence_s),
            "last_change_at": last_change_at,
            "partial_text": partial_text,
            "in_speech": bool(in_speech),
            "updated_at": now_wall,
        }
        self._persist_state(force=stage_changed or started_mono is not None)

    def _persist_state(
        self,
        *,
        force: bool = False,
        state: Optional[str] = None,
        error: Optional[str] = None,
    ) -> None:
        """把运行态（含 wake_mode / stage / 指标）落盘，供 ``wake_cli status`` 与 ``/wake/health`` 读取。

        节流：非强制写入最多每 0.5 秒一次，保证前端收音动画跟手又避免音频帧级高频 IO。
        """
        if not self.state_file:
            return
        now = time.time()
        if not force and now - self._last_state_persist < 0.5:
            return
        self._last_state_persist = now
        cur_state = state if state is not None else self.mic_state
        cur_error = error if error is not None else self.mic_error
        try:
            path = Path(self.state_file)
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(
                json.dumps(
                    {
                        "state": cur_state,
                        "error": cur_error,
                        "pid": os.getpid(),
                        "at": int(time.time()),
                        # 兜底配置只有本进程真实知道（环境变量是 start 时注入的），
                        # 落盘后 `wake_cli status` 才不会因为另开一个 shell 就误报 disabled。
                        "fallback": fallback_status(),
                        "wake_mode": self.config.wake_mode,
                        "stage": self.stage,
                        "capture": self.capture_info or {"active": False, "stage": self.stage},
                        "require_vad": self.config.require_vad,
                        "metrics": self.metrics_snapshot(),
                    },
                    ensure_ascii=False,
                ),
                encoding="utf-8",
            )
        except OSError:
            logger.debug("写唤醒状态文件失败", exc_info=True)

    @staticmethod
    def _percentile(values: list[float], pct: float) -> Optional[float]:
        if not values:
            return None
        ordered = sorted(values)
        idx = min(len(ordered) - 1, max(0, int(round((pct / 100.0) * (len(ordered) - 1)))))
        return round(ordered[idx], 1)

    def metrics_snapshot(self) -> dict[str, Any]:
        out = dict(self.metrics)
        out["wake_latency_p50_ms"] = self._percentile(self._wake_latencies_ms, 50)
        out["wake_latency_p95_ms"] = self._percentile(self._wake_latencies_ms, 95)
        out["command_latency_p50_ms"] = self._percentile(self._cmd_latencies_ms, 50)
        out["stage"] = self.stage
        out["wake_mode"] = self.config.wake_mode
        return out

    def _metric(self, key: str, delta: int = 1) -> None:
        self.metrics[key] = int(self.metrics.get(key, 0)) + delta
        logger.info("wake_metric %s=%s", key, self.metrics[key])
        self._persist_state(force=False)

    async def _browser_tts_playing(self) -> bool:
        """查询前端浏览器 TTS 播报状态（0.25s 缓存；异常时返回 False 不阻塞唤醒）。

        由 ``POST /api/v1/voice/wake/tts-playing`` 写入 Redis ``verbot:wake:tts_playing:{user_id}``。
        同时缓存最近播报文本到 ``self._last_tts_text``，供指令收口时剪除回声尾部。
        """
        now = time.monotonic()
        cache_until = getattr(self, "_tts_cache_until", 0.0)
        if now < cache_until:
            return bool(getattr(self, "_tts_cache_playing", False))
        self._tts_cache_until = now + 0.25
        playing = False
        text = ""
        try:
            controller = self.controller or WakeController()
            redis_client = controller._client()
            uid = await resolve_wake_user_id(redis_client, int(self.config.user_id or 0))
            if uid > 0 and redis_client is not None:
                info = await arb.read_tts_playing(redis_client, uid)
                playing = bool(info.get("playing"))
                text = str(info.get("text") or "") if playing else ""
        except Exception:  # noqa: BLE001
            playing = False
        self._tts_cache_playing = playing
        self._last_tts_text = text
        return playing

    # -- 生命周期 ------------------------------------------------------------

    def _ack(self) -> None:
        """播报一句应答（异步；不阻塞主循环，也不等它播完）。

        两条链路（流式 / 单块）共用，保证事件顺序一致。
        """
        reply = self.config.reply_text
        self.speak(reply)
        self.events.append({"type": "reply", "text": reply})

    def start(self) -> None:
        if self._thread and self._thread.is_alive():
            return
        self._stop.clear()
        self._thread = threading.Thread(target=self._run, name="wake-daemon", daemon=True)
        self._thread.start()

    def stop(self, *, timeout: float = 3.0) -> None:
        self._stop.set()
        if self._thread:
            self._thread.join(timeout=timeout)
            self._thread = None
        stream = self.audio_stream
        if stream is not None:
            self.audio_stream = None
            try:
                stream.stop()
                stream.close()
            except Exception:  # noqa: BLE001 - 关流失败不影响退出
                logger.debug("关闭麦克风流失败", exc_info=True)
        self._set_mic_state("stopped")

    @property
    def running(self) -> bool:
        return bool(self._thread and self._thread.is_alive())

    # -- 主循环 --------------------------------------------------------------

    def _run(self) -> None:
        if self.audio_source is None:
            self._set_mic_state("error", "未注入音频来源（sounddevice 不可用？）")
            logger.error("唤醒守护缺少麦克风来源（sounddevice 不可用？）")
            return
        try:
            audio = self.audio_source()
        except Exception as exc:  # noqa: BLE001 - 打不开设备要报状态，不能静默
            state = "busy" if _is_device_busy(exc) else "error"
            error = f"{type(exc).__name__}: {exc}"
            self._set_mic_state(state, error)
            logger.error("打开麦克风失败（%s）：%s", state, error)
            return
        if audio is None:
            self._set_mic_state("error", "音频来源返回空")
            return
        mode = (self.config.wake_mode or "asr_fallback").strip().lower()
        if mode not in ("local_kws", "asr_fallback", "disabled"):
            logger.warning("未知 VERBOT_WAKE_MODE=%r，回退到 asr_fallback", mode)
            mode = "asr_fallback"
            self.config.wake_mode = mode
        if mode == "disabled":
            logger.warning("唤醒模式为 disabled，不监听麦克风")
            self._set_mic_state("stopped", "wake_mode=disabled")
            return
        self._set_mic_state("listening")
        self.stage = "passive_listening"
        self._persist_state(force=True)
        logger.info("唤醒守护已启动（唤醒词：%s）", " / ".join(self.config.variants))
        if mode == "local_kws":
            asyncio.run(self._listen_local_kws(audio))
            return
        if self.asr_session_factory is not None:
            asyncio.run(self._listen_streaming(audio))
            return
        while not self._stop.is_set():
            try:
                chunk = audio.get(timeout=0.5)
            except queue.Empty:
                continue
            self.handle_chunk(chunk)

    async def _listen_streaming(self, audio: queue.Queue) -> None:
        """ASR 关键词唤醒（兼容通道）：常听增量判唤醒 → 收一句指令 → 消费锚点推进。

        相比旧版的关键修正（真机「第一次能唤醒、第二次唤不醒」根因修复）：
          1. 锚点用「归一化前缀对齐」推进：上游重定稿插标点/换同音字后仍能切出增量，
             但「同一短前缀再次命中（covered_ratio>=0.8）」不再把用户新说的唤醒词
             整段当成旧句重定稿吞掉（新句与已消费前缀的公共前缀占比不足 0.8 即视为新句）；
          2. 确认计数带 1.2s 衰减窗：流式 partial 抖动（同音错字来回跳）不再一帧清零，
             首帧命中后若文本稳定最多 0.65s 也会完成确认；
          3. 已消费锚点之后只把「增量 seg」送判唤醒，刚收口后 2.5s 守卫期内要求唤醒词
             在增量开头（防止重定稿残留尾巴里的「沃博特」把整段旧话重放成新任务）；
          4. 非唤醒的环境闲聊在静默 1.5s 后并入已消费基线，避免前缀越来越长挡住唤醒词；
          5. 全程输出 ``capture`` 收音遥测（开始时刻 / 最长秒数 / 静音阈值 / 实时 partial），
             供前端显示「什么时候开始录制、还要录多久」的动画与倒计时。
        """
        controller = self.controller or WakeController()
        session = self.asr_session_factory()
        await session.open()

        awaiting_until = 0.0
        last_change_at = 0.0
        collected = ""
        #: 累积全文坐标系下「已被消费的前缀原文」
        committed_text = ""
        #: 窗口内基于「唤醒前历史前缀」切出的原始片段（增量模式用 win_raw 累积）
        win_base = ""
        win_raw = ""
        last_seen_full = ""
        last_passive_change = 0.0
        #: 确认计数与衰减（1.2s 内没有任何命中才清零）
        first_hit_at = 0.0
        last_hit_at = 0.0
        last_hit_seg = ""
        pending_ack_at = 0.0
        ack_sent = False
        recent_close_until = 0.0

        heard_chunks = 0
        heard_peak = 0.0
        next_report = time.monotonic() + 10.0
        last_capture_push = 0.0
        full_mode = False

        def _slice_seg(full_text: str, comm: str) -> tuple[str, str]:
            """返回 ``(未消费增量 seg, 新基线 comm)``。"""
            if not comm:
                return full_text, ""
            if full_text.startswith(comm):
                return full_text[len(comm) :], comm
            n_full = normalize_text(full_text)
            n_comm = normalize_text(comm)
            if n_comm and n_full.startswith(n_comm):
                return full_text[_cut_index(full_text, len(n_comm)) :], comm
            if n_full and n_comm.startswith(n_full):
                # 上游定稿回缩成已消费句子的前缀：仍属已消费内容，不重放
                return "", full_text
            shared = _common_prefix_len(n_full, n_comm)
            # 只有「极短前缀巧合 + 新内容」不能算旧句重定稿：公共前缀至少覆盖旧串 80%
            # 且覆盖长度 >= 6 字才认为是同一句的重新定稿，否则一律视为用户换了新的一句。
            if (
                _covered_ratio(n_comm, n_full) >= 0.85
                and len(n_full) >= int(len(n_comm) * 0.6)
                and shared >= max(6, int(len(n_comm) * 0.8))
            ):
                return "", full_text
            return full_text, ""

        self._update_capture("passive_listening")
        try:
            while not self._stop.is_set():
                try:
                    chunk = audio.get_nowait()
                except queue.Empty:
                    await asyncio.sleep(0.02)
                    chunk = None
                now = time.monotonic()
                if now >= next_report:
                    logger.info(
                        "唤醒守护心跳：近 10s 收到 %d 块音频，峰值 rms=%.4f",
                        heard_chunks,
                        heard_peak,
                    )
                    heard_chunks = 0
                    heard_peak = 0.0
                    next_report = now + 10.0

                new_text_arrived = False
                cur_full_mode = full_mode
                seg = ""
                frag = ""
                if chunk is not None:
                    heard_chunks += 1
                    heard_peak = max(heard_peak, _chunk_rms(chunk))
                    partial = await session.push_audio_chunk(chunk)
                    cur_text = (session.current_text() or "").strip()
                    if cur_text:
                        full_mode = True
                        cur_full_mode = True
                        full = cur_text
                        if full != last_seen_full:
                            new_text_arrived = True
                            last_seen_full = full
                        if not awaiting_until:
                            seg, committed_text = _slice_seg(full, committed_text)
                        else:
                            seg = full
                    else:
                        frag = (partial or "").strip()
                        if frag:
                            new_text_arrived = True
                            seg = frag

                if not awaiting_until:
                    # S0 被动常听
                    if seg:
                        if now - last_passive_change < 999 and new_text_arrived:
                            last_passive_change = now
                        elif not new_text_arrived and not last_passive_change:
                            last_passive_change = now

                        if now - last_hit_at > 1.2:
                            self._confirm_count = 0

                        in_close_guard = now < recent_close_until
                        if cur_full_mode:
                            if in_close_guard:
                                matched, _, _ = _match_passive_wake(seg, self.config.variants)
                            else:
                                matched = match_wake(seg, self.config.variants)
                        else:
                            matched = match_wake(seg, self.config.variants)

                        tts_blocked = False
                        if matched:
                            tts_blocked = await self._browser_tts_playing()
                            if tts_blocked:
                                if now - getattr(self, "_last_echo_metric_at", 0.0) >= 1.0:
                                    self._last_echo_metric_at = now
                                    self._metric("echo_filtered")
                                matched = None

                        if matched:
                            need_confirm = max(1, int(self.config.confirm_hits))
                            if self._confirm_count == 0:
                                first_hit_at = now
                            # 同一文本重复出 partial 不算新命中，除非稳定等待超时兜底
                            if seg != last_hit_seg or now - last_hit_at >= 0.45:
                                self._confirm_count += 1
                                last_hit_seg = seg
                                last_hit_at = now
                            confirmed = (
                                self._confirm_count >= need_confirm
                                or (now - first_hit_at >= 0.65 and now - last_hit_at >= 0.45)
                            )
                            if confirmed and now - self._last_wake_at >= self.config.cooldown_s:
                                self._confirm_count = 0
                                self._last_wake_at = now
                                self._wake_started_monotonic = now
                                self._wake_latencies_ms.append(max(0.0, (now - first_hit_at) * 1000.0))
                                self._metric("asr_fallback_used")
                                display_full = last_seen_full if cur_full_mode else seg
                                self.events.append({"type": "wake", "matched": matched, "text": display_full})
                                logger.info("唤醒命中：%s（原文 %r）", matched, display_full)

                                win_base = ""
                                if cur_full_mode:
                                    # seg 是 full 的后缀增量：win_base 为 seg 之前的已消费基线
                                    idx_raw = last_seen_full.rfind(seg) if seg else -1
                                    win_base = (
                                        last_seen_full[:idx_raw]
                                        if idx_raw >= 0
                                        else last_seen_full[: max(0, len(last_seen_full) - len(seg))]
                                    )
                                    win_raw = last_seen_full[len(win_base) :]
                                else:
                                    win_raw = seg

                                collected = _strip_leading_wake_words(seg, self.config.variants)
                                last_change_at = now
                                awaiting_until = now + self.config.utterance_max_s
                                pending_ack_at = now + max(0.0, self.config.ack_delay_s)
                                ack_sent = False
                                if self.config.ack_delay_s <= 0:
                                    pending_ack_at = 0.0
                                    self._ack()
                                    ack_sent = True
                                self._update_capture(
                                    "wake_confirmed",
                                    partial_text=collected,
                                    started_mono=now,
                                    last_change_mono=last_change_at,
                        in_speech=bool(collected),
                                )
                        else:
                            # 未命中：非唤醒的环境话在静默 1.5s 后并入已消费基线，避免污染后续增量
                            if full_mode and last_seen_full and committed_text != last_seen_full:
                                if last_passive_change and now - last_passive_change >= 1.5:
                                    committed_text = last_seen_full
                                    self._confirm_count = 0
                                    last_passive_change = now
                else:
                    # S1/S2 唤醒后收话窗口（唤醒当帧已完成初始化，这里只处理后续新增文本）
                    if new_text_arrived:
                        if cur_full_mode:
                            win_raw = _slice_after_prefix(last_seen_full, win_base)
                        elif frag:
                            win_raw = _merge_fragment(win_raw, frag)
                        command_now = _strip_leading_wake_words(win_raw, self.config.variants)
                        if command_now and command_now != collected:
                            collected = command_now
                            last_change_at = now
                            self._update_capture(
                                "command_capture",
                                partial_text=collected,
                                last_change_mono=last_change_at,
                                in_speech=True,
                            )

                if pending_ack_at and now >= pending_ack_at:
                    if not collected and now < awaiting_until:
                        self._ack()
                        ack_sent = True
                    elif collected:
                        logger.info("唤醒后用户继续在说，跳过应答播报（避免回声盖住指令）")
                    pending_ack_at = 0.0

                if awaiting_until:
                    quiet = bool(collected) and now - last_change_at >= self.config.utterance_silence_s
                    expired = now >= awaiting_until
                    if not (quiet or expired):
                        if now - last_capture_push >= 0.4:
                            last_capture_push = now
                            speaking_now = bool(collected) and now - last_change_at < 0.45
                            self._update_capture(
                                "command_capture" if collected else "wake_confirmed",
                                partial_text=collected,
                                last_change_mono=last_change_at,
                                in_speech=speaking_now,
                            )
                        continue
                    command = collected.strip()
                    if ack_sent:
                        command = strip_reply_echo(command, self.config.reply_text).strip()
                        if not command and not expired:
                            last_change_at = now
                            self._update_capture(
                                "wake_confirmed",
                                partial_text="",
                                last_change_mono=last_change_at,
                                in_speech=False,
                            )
                            continue
                    if command:
                        self.events.append({"type": "utterance", "text": command})
                        logger.info("唤醒后收到一句话：%r", command)
                        self.stage = "execute"
                        if self._wake_started_monotonic:
                            self._cmd_latencies_ms.append((now - self._wake_started_monotonic) * 1000.0)
                        self._metric("command_latency_ms_samples")
                        await self._dispatch_command(command, controller=controller)
                    else:
                        self._metric("missed_wake")
                        if expired:
                            self._metric("utterance_truncated")
                    # 推进消费游标：把已收话的全文整体标记为已消费，防止旧唤醒词重放
                    if full_mode and last_seen_full:
                        committed_text = last_seen_full
                    awaiting_until = 0.0
                    last_change_at = 0.0
                    last_passive_change = now
                    collected = ""
                    win_raw = ""
                    win_base = ""
                    pending_ack_at = 0.0
                    ack_sent = False
                    self._confirm_count = 0
                    recent_close_until = now + max(2.5, self.config.cooldown_s)
                    self._update_capture("passive_listening")
        finally:
            try:
                await session.close()
            except Exception:  # noqa: BLE001
                logger.debug("关闭流式 ASR 会话失败", exc_info=True)
            self._update_capture("passive_listening")
            await controller.aclose()

    async def _dispatch_command(
        self,
        command: str,
        *,
        controller: Optional[WakeController] = None,
        redis: Any = None,
        user_id: Optional[int] = None,
        context: Optional[dict[str, Any]] = None,
    ) -> dict[str, Any]:
        """S3 统一分发：页面就绪走共享 Redis 指令队列（前端轮询认领执行），否则走原发布 + Java 兜底。

        两条路径互斥（同一 ``request_id`` 语义）：
          - 有页面监听（``verbot:wake:ui:ready``）：入 ``verbot:wake:queue:{user_id}``，
            不再写 ``LAST_KEY``、也不立即打 Java 兜底，避免页面建一次、兜底又建一次；
            另起一个超时看门狗：若前端迟迟不认领（或认领后不回 ack），再由守护补 Java 兜底
            （携带同一个 ``request_id``，Java 侧幂等去重）。
          - 无页面监听：保持历史行为 ``publish_utterance`` + ``_deliver_fallback``。
        """
        controller = controller or self.controller or WakeController()
        redis_client = redis
        if redis_client is None:
            try:
                redis_client = controller._client()
            except Exception:  # noqa: BLE001
                redis_client = None
        tts_text = getattr(self, "_last_tts_text", "") or ""
        if tts_text:
            cleaned = strip_reply_echo(command, tts_text)
            if cleaned != command:
                self._metric("echo_filtered")
                logger.info("从唤醒指令中剪掉浏览器 TTS 回声：%r → %r", command, cleaned)
                command = cleaned
        if not command.strip():
            return {"state": "empty_after_echo_strip", "text": ""}
        uid = await resolve_wake_user_id(redis_client, int(user_id or 0))
        presence: Optional[dict[str, Any]] = None
        try:
            if uid > 0 and redis_client is not None:
                presence = await arb.read_presence(redis_client, uid)
            ready = arb.is_ui_ready_for_command(presence)
        except Exception as exc:  # noqa: BLE001 - Redis 异常时按「无页面」保守处理
            logger.warning("读取前端唤醒就绪状态失败（转无页面路径）：%s", exc)
            ready = False
        request_id: Optional[str] = None
        if ready:
            try:
                ctx = dict(context or {})
                for k in ("active_agent_id", "workspace_path"):
                    if ctx.get(k) is None and presence and presence.get(k) is not None:
                        ctx[k] = presence.get(k)
                item = await enqueue_command(redis_client, uid, command, context=ctx)
                request_id = str(item.get("request_id") or "") or None
                self._metric("ui_queue_dispatched")
                self.events.append({"type": "queued", "request_id": request_id, "text": command})
                logger.info("唤醒指令已进入前端队列（request_id=%s）：%r", request_id, command)
                if request_id:
                    self._spawn_ui_fallback_watch(redis_client, uid, request_id, command, ctx)
                return item
            except Exception as exc:  # noqa: BLE001 - 入队失败退回传统路径，不丢指令
                logger.warning("前端唤醒队列入队失败，回退 publish_utterance+兜底：%s", exc)
        await controller.publish_utterance(command, matched="wake", user_id=uid if uid > 0 else None)
        await self._deliver_fallback(command, request_id=request_id, context=presence or context)
        return {"state": "legacy_fallback", "text": command, "request_id": request_id}

    def _spawn_ui_fallback_watch(
        self,
        redis_client: Any,
        user_id: int,
        request_id: str,
        command: str,
        context: dict[str, Any],
    ) -> None:
        try:
            loop = asyncio.get_running_loop()
        except RuntimeError:
            return
        task = loop.create_task(self._ui_fallback_watch(redis_client, user_id, request_id, command, context))
        self._ui_fallback_tasks.add(task)
        task.add_done_callback(self._ui_fallback_tasks.discard)

    async def _ui_fallback_watch(
        self,
        redis_client: Any,
        user_id: int,
        request_id: str,
        command: str,
        context: dict[str, Any],
    ) -> None:
        """前端认领超时兜底：只在条目仍 pending / 超时未 ack 时才接管，正常执行绝不重复建单。"""
        claim_timeout = max(0.5, float(self.config.ui_claim_timeout_s or 5.0))
        ack_timeout = max(claim_timeout + 0.5, float(self.config.ui_ack_timeout_s or 20.0))
        try:
            deadline = time.monotonic() + ack_timeout
            await asyncio.sleep(claim_timeout)
            while True:
                item = await arb.find_item(redis_client, user_id, request_id)
                if item is None or str(item.get("state")) in arb.TERMINAL_STATES:
                    return
                state = str(item.get("state"))
                now_ts = time.time()
                if state == "claimed" and item.get("claimed_by") == "fallback":
                    return
                should_takeover = state == "pending" and (now_ts - float(item.get("at") or 0.0)) >= claim_timeout
                if state == "claimed" and item.get("claimed_by") == "ui":
                    claimed_at = float(item.get("claimed_at") or now_ts)
                    if time.monotonic() >= deadline or now_ts - claimed_at >= ack_timeout:
                        should_takeover = True
                if should_takeover:
                    allow_ui = state == "claimed" and item.get("claimed_by") == "ui"
                    taken = await arb.mark_claim_for_fallback(
                        redis_client, user_id, request_id, allow_ui_takeover=allow_ui
                    )
                    if taken is None:
                        return
                    fb = self._resolve_fallback()
                    if fb is not None:
                        kw: dict[str, Any] = {"request_id": request_id}
                        ws = context.get("workspace_path")
                        if isinstance(ws, str) and ws.strip():
                            kw["workspace_path"] = ws.strip()
                        aid = context.get("active_agent_id")
                        if isinstance(aid, int) and aid > 0:
                            kw["agent_id"] = aid
                        try:
                            ok = await self._call_fallback(fb, command, kw)
                        except Exception as exc:  # noqa: BLE001
                            logger.warning("唤醒超时兜底投递异常：%s", exc)
                            ok = False
                        await arb.mark_fallback_done(
                            redis_client, user_id, request_id, ok=bool(ok)
                        )
                        if ok:
                            self._metric("java_fallback_delivered")
                    return
                await asyncio.sleep(0.5)
        except asyncio.CancelledError:
            raise
        except Exception as exc:  # noqa: BLE001 - 看门狗异常绝不冒泡打断事件循环
            logger.debug("前端唤醒超时看门狗结束（%s）：%s", request_id, exc)

    def _resolve_fallback(self) -> Optional[WakeFallbackClient]:
        if not self._fallback_resolved:
            self._fallback_resolved = True
            if self.fallback is None:
                self.fallback, self._fallback_reason = build_wake_fallback()
                if self.fallback is None:
                    logger.warning("唤醒兜底未启用：%s", self._fallback_reason)
        return self.fallback

    @staticmethod
    async def _call_fallback(fb: Any, command: str, kwargs: dict[str, Any]) -> bool:
        try:
            return bool(await fb.deliver(command, **kwargs))
        except TypeError:
            # 兼容旧测试桩 / 旧实现（签名只有 ``deliver(text)``）
            return bool(await fb.deliver(command))

    async def _deliver_fallback(
        self,
        command: str,
        *,
        request_id: Optional[str] = None,
        context: Optional[dict[str, Any]] = None,
    ) -> None:
        """把刚发布的指令交给 Java 建任务（契约 B，best-effort）。

        调用的是 ``WAKE_FALLBACK_PATH``（``/api/v1/internal/wake/execute``）。

        红线：本方法只在 ``publish_utterance`` 之后追加，任何异常都不得冒泡——
        这个循环（``_listen_streaming``）崩掉会丢整个唤醒守护。
        未配置三要件时只记一次 warning，不伪造成功。
        """
        try:
            fb = self._resolve_fallback()
            if fb is None:
                return
            kw: dict[str, Any] = {}
            if request_id:
                kw["request_id"] = request_id
            ctx = context or {}
            ws = ctx.get("workspace_path")
            if isinstance(ws, str) and ws.strip():
                kw["workspace_path"] = ws.strip()
            aid = ctx.get("active_agent_id")
            if isinstance(aid, int) and aid > 0:
                kw["agent_id"] = aid
            ok = await self._call_fallback(fb, command, kw)
            self.events.append({"type": "fallback", "ok": ok, "text": command})
            if ok:
                self._metric("java_fallback_delivered")
        except Exception as exc:  # noqa: BLE001 - 兜底失败绝不中断监听
            logger.warning("唤醒兜底异常（继续监听）：%s %s", type(exc).__name__, exc)
            self.events.append({"type": "fallback", "ok": False, "error": type(exc).__name__})

    async def _listen_local_kws(self, audio: queue.Queue) -> None:
        """本地 VAD → 本地 KWS（S0）→ 唤醒窗口（S1）→ 独立流式 ASR 收指令（S2）→ 分发（S3）。

        与 ``_listen_streaming`` 的关键差异：唤醒判定不再依赖 ASR 全文锚点；KWS 只负责唤醒，
        指令由每次唤醒新开的独立流式 ASR 会话识别，收口后关闭会话、``detector.reset()`` 回 S0。
        本地 KWS 模型或依赖不可用时，自动降级回 ``_listen_streaming``（保留回退通道）。
        """
        import inspect

        import numpy as np

        controller = self.controller or WakeController()
        detector = self.kws_detector
        if detector is None:
            detector = build_local_kws_detector(
                model_path=self.config.local_model or "",
                keywords=self.config.kws_keywords or DEFAULT_KWS_KEYWORDS,
                vendor_dir=self.config.kws_vendor or "",
                score=self.config.keywords_score,
                threshold=self.config.keywords_threshold,
            )
            self.kws_detector = detector
        try:
            check_fn = getattr(detector, "check_available", None)
            if callable(check_fn):
                ok, why = check_fn()
                if not ok:
                    raise RuntimeError(why or "本地 KWS 自检未通过")
            await detector.start()
        except Exception as exc:  # noqa: BLE001
            logger.warning("本地 KWS 启动失败（%s：%s），降级回 ASR 关键词唤醒", type(exc).__name__, exc)
            self._metric("kws_unavailable_fallback_asr")
            try:
                close_res = detector.close()
                if inspect.isawaitable(close_res):
                    await close_res
            except Exception:  # noqa: BLE001
                pass
            # 兼容回退：无论是否注入测试 session factory，都退回现有流式 ASR 唤醒链路
            await self._listen_streaming(audio)
            return

        def _new_cmd_session() -> Any:
            if self.asr_session_factory is not None:
                return self.asr_session_factory()
            from app.services.asr import StreamingAsrSession

            return StreamingAsrSession()

        vad_stream = self.vad_stream
        if vad_stream is None and self.config.require_vad:
            try:
                from app.services.vad import get_vad

                cand = get_vad().new_stream()
                if cand.available():
                    vad_stream = cand
                else:
                    logger.warning("Silero VAD 模型不可用，S0 退化为全量音频送本地 KWS")
            except Exception as exc:  # noqa: BLE001
                logger.warning("Silero VAD 初始化失败（%s），S0 退化为全量送本地 KWS", exc)
                vad_stream = None

        redis_client = getattr(controller, "redis", None)
        if redis_client is None:
            try:
                redis_client = controller._client()
            except Exception:  # noqa: BLE001
                redis_client = None
        uid = await resolve_wake_user_id(redis_client, int(self.config.user_id or 0))
        frame_bytes = 1024  # 512 samples * 2 bytes = 32ms @ 16kHz
        preroll: deque[bytes] = deque(maxlen=max(1, int(self.config.preroll_ms) // 32))
        postroll_s = max(0.05, float(self.config.postroll_ms) / 1000.0)
        byte_buf = bytearray()
        in_voice = False
        last_voice_at = 0.0
        last_tts_check = 0.0
        tts_playing = False
        cmd_session: Any = None
        cmd_collected = ""
        cmd_last_change = 0.0
        cmd_deadline = 0.0
        pending_ack_at = 0.0
        ack_sent = False

        async def _close_cmd_session() -> None:
            nonlocal cmd_session
            sess = cmd_session
            cmd_session = None
            if sess is not None:
                try:
                    await sess.close()
                except Exception:  # noqa: BLE001
                    logger.debug("关闭唤醒后指令 ASR 会话失败", exc_info=True)

        async def _reset_kws() -> None:
            fn = getattr(detector, "reset", None)
            if callable(fn):
                res = fn()
                if inspect.isawaitable(res):
                    await res

        self.stage = "passive_listening"
        try:
            while not self._stop.is_set():
                try:
                    chunk = audio.get_nowait()
                except queue.Empty:
                    if self.stage == "passive_listening" or cmd_session is None:
                        await asyncio.sleep(0.02)
                        continue
                    # S1/S2 收话阶段队列短暂抽空（麦克风卡顿或测试音频已喂完）：不能 continue 跳过超时检查，
                    # 否则静音阈值/ACK 延时要等下一帧到达才触发。补 20ms 静音喂给指令 ASR 并继续走收口判定。
                    await asyncio.sleep(0.02)
                    chunk = b"\x00" * 640
                if not chunk:
                    continue
                now = time.monotonic()

                if self.stage == "passive_listening":
                    # 扬声器播报期间不送 KWS，防止 TTS 回声误唤醒（``tts:playing`` 由前端/播放端维护）
                    if now - last_tts_check >= 0.5:
                        last_tts_check = now
                        try:
                            info = await arb.read_tts_playing(redis_client, uid)
                            tts_playing = bool(info.get("playing"))
                            self._last_tts_text = str(info.get("text") or "") if tts_playing else ""
                        except Exception:  # noqa: BLE001
                            tts_playing = False
                    if tts_playing:
                        if now - getattr(self, "_last_echo_metric_at", 0.0) >= 1.0:
                            self._last_echo_metric_at = now
                            self._metric("echo_filtered")
                        preroll.clear()
                        byte_buf.clear()
                        continue

                    byte_buf.extend(chunk)
                    frames: list[bytes] = []
                    while len(byte_buf) >= frame_bytes:
                        frames.append(bytes(byte_buf[:frame_bytes]))
                        del byte_buf[:frame_bytes]
                    if not frames:
                        continue
                    push_parts: list[bytes] = []
                    vad_gating = vad_stream is not None and self.config.require_vad
                    for frame in frames:
                        if vad_gating:
                            try:
                                vev = vad_stream.process(np.frombuffer(frame, dtype=np.int16))
                                speaking = bool(getattr(vev, "is_speech", False))
                            except Exception:  # noqa: BLE001
                                speaking = True
                            if speaking and not in_voice:
                                self._metric("vad_started")
                                push_parts.append(b"".join(preroll))  # 补回 pre-roll 防切首字
                                in_voice = True
                            if speaking:
                                last_voice_at = now
                            elif in_voice and now - last_voice_at > postroll_s:
                                self._metric("vad_ended")
                                in_voice = False
                            if speaking or in_voice:
                                push_parts.append(frame)
                            elif now - last_voice_at <= postroll_s:
                                push_parts.append(frame)
                        else:
                            push_parts.append(frame)
                        preroll.append(frame)
                    payload = b"".join(push_parts)
                    if not payload:
                        continue
                    try:
                        wevents: list[WakeEvent] = await detector.push_audio(payload)
                    except Exception as exc:  # noqa: BLE001
                        self._metric("kws_error")
                        logger.warning("本地 KWS 推理异常：%s", exc)
                        continue
                    for wev in wevents:
                        if now - self._last_wake_at < self.config.cooldown_s:
                            continue
                        self._last_wake_at = now
                        self._wake_started_monotonic = now
                        self.stage = "wake_confirmed"
                        self._metric("kws_detected")
                        lat_ms = float(getattr(wev, "latency_ms", 0.0) or 0.0)
                        if lat_ms > 0:
                            self._wake_latencies_ms.append(lat_ms)
                        kw = getattr(wev, "keyword", "") or "local_kws"
                        matched_v = getattr(wev, "matched_variant", "") or ""
                        self.events.append(
                            {"type": "wake", "matched": matched_v or kw, "text": kw, "source": "local_kws"}
                        )
                        logger.info(
                            "本地 KWS 唤醒命中：keyword=%s variant=%s score=%.3f",
                            kw, matched_v, float(getattr(wev, "score", 0.0) or 0.0),
                        )
                        # S1 → S2：新开独立 ASR 会话，绝不复用 S0 的任何全文状态
                        # 注意：不再把 preroll（唤醒词本身尾部音频）推给指令 ASR，避免「特」字混入指令；
                        # 唤醒词之后紧跟的指令音频已在 audio 队列积压或随后到达，由 S2 循环逐帧消费。
                        try:
                            cmd_session = _new_cmd_session()
                            await cmd_session.open()
                        except Exception as exc:  # noqa: BLE001 - 断网/ASR 异常不能把本地 KWS 拖死
                            self._metric("command_asr_error")
                            logger.warning("唤醒后指令 ASR 会话打开失败（%s），回到本地 KWS 监听", exc)
                            await _close_cmd_session()
                            try:
                                await _reset_kws()
                            except Exception:  # noqa: BLE001
                                pass
                            preroll.clear()
                            byte_buf.clear()
                            in_voice = False
                            self._update_capture("passive_listening")
                            break
                        preroll.clear()
                        byte_buf.clear()
                        cmd_collected = ""
                        cmd_last_change = now
                        self._update_capture("wake_confirmed", partial_text="", started_mono=now, last_change_mono=now)
                        cmd_deadline = now + self.config.utterance_max_s
                        ack_sent = False
                        if self.config.ack_delay_s <= 0:
                            pending_ack_at = 0.0
                            self._ack()
                            ack_sent = True
                        else:
                            pending_ack_at = now + self.config.ack_delay_s
                        break
                    continue

                # S2：唤醒窗口 + 指令采集（此阶段音频不送 KWS）
                if cmd_session is None:
                    self._update_capture("passive_listening")
                    continue
                try:
                    partial = await cmd_session.push_audio_chunk(chunk)
                except Exception as exc:  # noqa: BLE001 - ASR 断流时丢弃本轮指令并回到本地监听
                    self._metric("command_asr_error")
                    logger.warning("指令 ASR 收流异常（%s），关闭本轮会话并回到本地 KWS 监听", exc)
                    await _close_cmd_session()
                    try:
                        await _reset_kws()
                    except Exception:  # noqa: BLE001
                        pass
                    if vad_stream is not None:
                        try:
                            vad_stream.reset()
                        except Exception:  # noqa: BLE001
                            pass
                    preroll.clear()
                    byte_buf.clear()
                    in_voice = False
                    cmd_collected = ""
                    pending_ack_at = 0.0
                    ack_sent = False
                    self._update_capture("passive_listening")
                    continue
                full = (cmd_session.current_text() or partial or "").strip()
                command = strip_wake(full, self.config.variants)
                if command != cmd_collected:
                    cmd_collected = command
                    cmd_last_change = now
                    self._update_capture(
                        "command_capture" if command else "wake_confirmed",
                        partial_text=command,
                        last_change_mono=cmd_last_change,
                        in_speech=bool(command),
                    )
                if pending_ack_at and now >= pending_ack_at:
                    if not cmd_collected and now < cmd_deadline:
                        self._ack()
                        ack_sent = True
                    pending_ack_at = 0.0
                quiet = bool(cmd_collected) and now - cmd_last_change >= self.config.utterance_silence_s
                expired = now >= cmd_deadline
                if not (quiet or expired):
                    if now - float(self.capture_info.get("updated_at", 0.0)) >= 0.4:
                        self._update_capture(
                            "command_capture" if cmd_collected else "wake_confirmed",
                            partial_text=cmd_collected,
                            last_change_mono=cmd_last_change,
                            in_speech=bool(cmd_collected) and now - cmd_last_change < 0.45,
                        )
                    continue
                final_cmd = cmd_collected.strip()
                if ack_sent:
                    final_cmd = strip_reply_echo(final_cmd, self.config.reply_text).strip()
                    if not final_cmd and not expired:
                        cmd_last_change = now
                        continue
                self.stage = "execute"
                if final_cmd:
                    self.events.append({"type": "utterance", "text": final_cmd})
                    logger.info("本地 KWS 唤醒后收到指令：%r", final_cmd)
                    if self._wake_started_monotonic:
                        self._cmd_latencies_ms.append((now - self._wake_started_monotonic) * 1000.0)
                    self._metric("command_latency_ms_samples")
                    await self._dispatch_command(final_cmd, controller=controller)
                else:
                    self._metric("missed_wake")
                    if expired:
                        self._metric("utterance_truncated")
                await _close_cmd_session()
                try:
                    await _reset_kws()
                except Exception:  # noqa: BLE001
                    logger.debug("重置本地 KWS 流失败", exc_info=True)
                if vad_stream is not None:
                    try:
                        vad_stream.reset()
                    except Exception:  # noqa: BLE001
                        pass
                preroll.clear()
                byte_buf.clear()
                in_voice = False
                pending_ack_at = 0.0
                ack_sent = False
                cmd_collected = ""
                self._update_capture("passive_listening")
        finally:
            await _close_cmd_session()
            try:
                res = detector.close()
                if inspect.isawaitable(res):
                    await res
            except Exception:  # noqa: BLE001
                logger.debug("关闭本地 KWS 检测器失败", exc_info=True)
            await controller.aclose()

    def handle_chunk(self, chunk: bytes) -> None:
        """处理一个音频块：识别 → 判断唤醒。抽出来是为了单测能直接喂数据。

        与流式链路共用 ``confirm_hits``：连续命中达到阈值才播报，
        间或一句话识别成普通内容就把计数清零。
        """
        if not chunk or self.transcriber is None:
            return
        if time.monotonic() - self._last_wake_at < self.config.cooldown_s:
            return
        try:
            text = self.transcriber(chunk) or ""
        except Exception:  # noqa: BLE001 - 单块失败不该终止守护
            logger.debug("唤醒识别失败", exc_info=True)
            return
        matched = match_wake(text, self.config.variants)
        if not matched:
            self._confirm_count = 0
            return
        self._confirm_count += 1
        if self._confirm_count < max(1, int(self.config.confirm_hits)):
            return
        self._confirm_count = 0
        self._last_wake_at = time.monotonic()
        self.events.append({"type": "wake", "matched": matched, "text": text})
        logger.info("唤醒命中：%s（原文 %r）", matched, text)
        self._ack()

    def asyncio_run(self) -> None:
        """给 CLI 用：跑一个事件循环，把 ``enabled`` 开关同步到守护的启停。"""
        asyncio.run(self._supervise())

    async def _supervise(self) -> None:
        controller = self.controller or WakeController()
        self._supervised_mode = (self.config.wake_mode or "asr_fallback").strip().lower()
        while not self._stop.is_set():
            enabled = await controller.is_enabled()
            mode_override = await controller.get_mode_override()
            effective_mode = (mode_override or self.config.wake_mode or "asr_fallback").strip().lower()
            if effective_mode not in ("local_kws", "asr_fallback", "disabled"):
                effective_mode = "asr_fallback"
            if self.running and self._supervised_mode != effective_mode:
                logger.info("唤醒模式热切换：%s → %s", self._supervised_mode, effective_mode)
                self.stop()
            self.config.wake_mode = effective_mode
            self._supervised_mode = effective_mode
            if enabled and effective_mode != "disabled" and not self.running:
                self.start()
            elif (not enabled or effective_mode == "disabled") and self.running:
                self.stop()
            elif enabled and effective_mode == "disabled" and not self.running:
                self.mic_state = "stopped"
                self.mic_error = "wake_mode=disabled"
            await asyncio.sleep(2)


def build_default_daemon() -> tuple[WakeDaemon, Optional[str]]:
    """装配生产版守护；返回 (daemon, 不可用原因)。

    麦克风或 ASR 任一缺失时返回原因，调用方据此把状态报给用户，
    而不是启动一个假装在听的进程。
    """
    try:
        import sounddevice  # noqa: F401
    except Exception as exc:  # noqa: BLE001
        return WakeDaemon(), f"sounddevice 不可用：{exc}"

    def _audio_source() -> queue.Queue:
        import sounddevice as sd

        config = WakeConfig.from_env()
        blocksize = int(config.sample_rate * config.block_ms / 1000)
        audio_queue: queue.Queue = queue.Queue(maxsize=200)

        def _callback(indata, frames, time_info, status) -> None:  # noqa: ANN001
            try:
                audio_queue.put_nowait(bytes(indata))
            except queue.Full:
                pass

        stream = sd.RawInputStream(
            samplerate=config.sample_rate,
            channels=1,
            dtype="int16",
            blocksize=blocksize,
            callback=_callback,
        )
        stream.start()
        # 必须把流挂到守护上：局部变量在函数返回时就被回收，PortAudio 会在回调
        # 线程还在跑的时候关流，实测直接 0xC0000005（访问违例）整进程崩溃。
        daemon.audio_stream = stream
        return audio_queue

    def _session() -> Any:
        from app.services.asr import StreamingAsrSession

        return StreamingAsrSession()

    # 始终注入 ``asr_session_factory``：local_kws 模式下它既用于 S2 指令识别，也在 KWS 不可用时回退。
    daemon = WakeDaemon(
        config=WakeConfig.from_env(), audio_source=_audio_source, asr_session_factory=_session
    )
    return daemon, None
