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
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable, Optional, Sequence

from app.core.config import settings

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


def strip_wake(text: str, variants: Sequence[str] = DEFAULT_VARIANTS) -> str:
    """剪掉唤醒词，返回真正的指令文本。

    必要的理由：唤醒词和指令常常落在同一句里，按「含唤醒词就丢弃」处理会把
    用户的指令整句吞掉。
    """
    matched, cut = find_wake_span(text, variants)
    if not matched or cut <= 0:
        return text
    return text[_cut_index(text, cut) :].lstrip(_LEAD_PUNCT)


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

    async def publish_utterance(self, text: str, *, matched: str) -> None:
        payload = json.dumps(
            {
                "text": text,
                "matched": matched,
                "at": int(time.time()),
                # 安全修复 #5：携带归属用户，/voice/wake/last 只允许该用户取走
                "user_id": int(getattr(settings, "verbot_wake_user_id", 0) or 0),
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

    async def deliver(self, text: str, *, at: Optional[int] = None) -> bool:
        """发一次契约 B 请求；成功返回 ``True``，任何失败返回 ``False``（不抛异常）。

        只发契约里声明的字段：Java 侧 ``fail-on-unknown-properties`` 虽然关着，
        但多发的字段没人消费，留着只会让人误以为契约里有 ``at``。
        """
        sent_at = int(at if at is not None else time.time())
        body = self.build_body(text)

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
    #: 麦克风状态：unknown / listening / busy / error / stopped（status 三态用）
    mic_state: str = "unknown"
    mic_error: str = ""
    #: 状态落盘路径（``wake_cli run --state-file`` 传入；为空则只记在内存）
    state_file: Optional[str] = None

    # -- 状态落盘 ------------------------------------------------------------

    def _set_mic_state(self, state: str, error: str = "") -> None:
        """更新麦克风状态；有变化才写盘，避免 ``_supervise`` 每 2 秒刷一次。"""
        if self.mic_state == state and self.mic_error == error:
            return
        self.mic_state = state
        self.mic_error = error
        if not self.state_file:
            return
        try:
            path = Path(self.state_file)
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(
                json.dumps(
                    {
                        "state": state,
                        "error": error,
                        "pid": os.getpid(),
                        "at": int(time.time()),
                        # 兜底配置只有本进程真实知道（环境变量是 start 时注入的），
                        # 落盘后 `wake_cli status` 才不会因为另开一个 shell 就误报 disabled。
                        "fallback": fallback_status(),
                    },
                    ensure_ascii=False,
                ),
                encoding="utf-8",
            )
        except OSError:
            logger.debug("写唤醒状态文件失败", exc_info=True)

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
        self._set_mic_state("listening")
        logger.info("唤醒守护已启动（唤醒词：%s）", " / ".join(self.config.variants))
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
        """生产链路：流式 ASR 边收边判唤醒，唤醒后收一句用户话并发布。

        状态机（只用真实读数，不猜）：
          1. 常听：每个 partial 过 ``match_wake``；
          2. 命中 → 播报 → 记住此刻的全文当基线 → 进入收话窗口；
          3. 窗口内文本停止增长 ``utterance_silence_s`` 或超 ``utterance_max_s`` → 收口；
          4. 收口后把「全文 − 基线」写进 Redis（``verbot:wake:last``），回到常听。

        三条实测约束（2026-10-28 用合成语音 + 真麦克风跑出来的，别改回去）：
          - 唤醒时**不要** ``commit()``：commit 会让上游把同一句从头重发，
            ``current_text()`` 于是拼出「你好沃博特你好沃博特列出…」这种重复文本；
            用基线相减就不需要打断上游；
          - 必须读 ``current_text()`` 而不是只看 ``push_audio_chunk`` 的返回值：
            上游定稿后返回值只有 ``_partial``（为空），终稿文本只存在于全文里；
          - 同一句在 ``cooldown_s`` 之后仍继续出字（上游延迟出字），只靠 cooldown
            会二次唤醒，所以用 ``woken_prefix`` 记住「已经为哪一句唤醒过」；
            ``woken_prefix`` 必须比**增量**（``anchor`` 之后的部分）而不是全文——
            同一个 ASR 会话的全文只累加不清空，拿全文比较等于永不放行；
            收口时还要清零，否则「一个会话只能唤醒一次」（真机实测：连续唤醒第二句
            之后整份日志只剩心跳）；
          - ``current_text()`` 会**回缩**：上游定稿时会用改写后的短句替换 partial
            （实测 ``'你好，沃伯特列出任'`` → 定稿 ``'你好，沃伯特。'``，指令尾部
            「任务列表」整段消失）。直接拿当前文本当指令就会「命中唤醒但 0 次建任务」，
            所以增量文本必须取「见过的最高水位」而不能被短终稿覆盖；
          - 唤醒后**不能丢帧**：应答播报必须异步（``speak_reply`` 起线程），主循环
            继续消费麦克风。此前同步播报 4 秒 + ``_drain()`` 把用户紧跟唤醒词说的
            指令整段丢掉（实测只剩「表」）。代价是应答回声会进 ASR，收口时用
            ``strip_reply_echo`` 剪掉。
        """
        controller = self.controller or WakeController()
        session = self.asr_session_factory()
        await session.open()
        awaiting_until = 0.0
        last_change_at = 0.0
        collected = ""
        #: 已被消费的全文前缀（唤醒前的内容 + 已发布的指令）。必须用它把「新增文本」
        #: 切出来：同一个 ASR 会话里 ``current_text()`` 会一直累加，不切的话旧话
        #: 会被当成新指令重新处理（实测会攒出「列出列出任务列表。…你好，沃伯特」）。
        anchor = ""
        full_text = ""
        #: 当前锚点之后「见过的最高水位」原文。上游定稿会用更短的改写句覆盖
        #: partial（实测丢掉了整段「任务列表」），只用当前文本会把指令吃掉。
        fresh_best = ""
        #: 已经为哪一句唤醒过（归一化文本）。同一句继续增长时不再重复唤醒。
        woken_prefix = ""
        #: 待播报的应答时刻与「唤醒时的全文」。用户在这段时间里继续说 → 跳过播报。
        pending_ack_at = 0.0
        pending_ack_basis = ""

        #: 心跳：没有它就无法区分「麦克风没数据」和「识别没出字」
        heard_chunks = 0
        heard_peak = 0.0
        next_report = time.monotonic() + 10.0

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
                if chunk is not None:
                    heard_chunks += 1
                    heard_peak = max(heard_peak, _chunk_rms(chunk))
                    partial = await session.push_audio_chunk(chunk)
                    # 上游定稿后 ``push_audio_chunk`` 只返回 ``_partial``，终稿文本只在
                    # ``current_text()`` 里，所以这里必须读全文，否则会漏掉整句。
                    full = (session.current_text() or partial or "").strip()
                    if full:
                        full_text = full
                        # 上游改写导致锚点不再是前缀
                        if anchor and not full.startswith(anchor):
                            if awaiting_until:
                                # 收话中：旧的切分失效，但不能吞掉用户正在说的内容
                                anchor = ""
                            elif (
                                _covered_ratio(
                                    normalize_text(anchor), normalize_text(full)
                                )
                                >= 0.8
                            ):
                                # 已收口：上游把同一段已消费文本重新定稿（插标点、换同音
                                # 字），整段仍在 → 把当前全文整体视为已消费。退回全量会把
                                # 已经消费过的唤醒词和指令再放一遍——真机实测在一次
                                # 成功建单后 3 秒内又建了一条 115 字的垃圾任务。
                                anchor = full
                            else:
                                # 与已消费内容基本无关 → 用户换了新的一句，锚点清零放行
                                anchor = ""
                            fresh_best = ""
                        # 增量原文（未剪唤醒词）：判唤醒必须用它，剪过就匹配不到了
                        fresh = (
                            full[len(anchor) :].lstrip(_LEAD_PUNCT) if anchor else full
                        )
                        # 上游换了新句（增量不再以已唤醒的那一句开头）→ 允许再次唤醒。
                        # 必须比「增量」而不是「全量」：流式 ASR 的全文只累加不清空，
                        # 拿全量比较永远以历史唤醒词开头，等于永不放行。
                        fresh_norm = normalize_text(fresh)
                        if woken_prefix and not fresh_norm.startswith(woken_prefix):
                            woken_prefix = ""
                        # 水位只升不降：定稿变短说明上游改写了同一句，但已经说出口的
                        # 指令不能因此消失（见 docstring 最后一条约束）。前缀无关则是
                        # 用户换了新一句，水位必须重新起算，否则旧指令会盖掉新指令。
                        shared = _common_prefix_len(fresh, fresh_best)
                        if shared >= max(3, len(fresh) // 2):
                            if len(fresh) > len(fresh_best):
                                fresh_best = fresh
                            else:
                                fresh = fresh_best
                        else:
                            fresh_best = fresh
                        command = strip_wake(fresh, self.config.variants)
                        if awaiting_until:
                            if command != collected:
                                collected = command
                                last_change_at = now
                        elif not woken_prefix and now - self._last_wake_at >= self.config.cooldown_s:
                            matched = match_wake(fresh, self.config.variants)
                            if not matched:
                                # 必须「连续」命中：中间夹一句无关话就清零，
                                # 否则一句话里零散的同音片段会被攒成一次唤醒。
                                self._confirm_count = 0
                            elif self._confirm_count + 1 >= max(1, int(self.config.confirm_hits)):
                                self._confirm_count = 0
                                self._last_wake_at = now
                                woken_prefix = fresh_norm
                                self.events.append({"type": "wake", "matched": matched, "text": full})
                                logger.info("唤醒命中：%s（原文 %r）", matched, full)
                                # 应答不能阻塞主循环（同步播报 4 秒会把用户紧跟唤醒词
                                # 说的指令整段丢掉，真机实测只剩「表」），也不能在用户
                                # 还在说的时候插进去（回声会把指令盖掉）。所以只登记
                                # 「该在哪个时刻播」，等用户停下来再播。
                                pending_ack_at = now + max(0.0, self.config.ack_delay_s)
                                pending_ack_basis = full
                                if self.config.ack_delay_s <= 0:
                                    pending_ack_at = 0.0
                                    self._ack()
                                awaiting_until = now + self.config.utterance_max_s
                                last_change_at = now
                                # 同句里唤醒词后面已经说出的话不能丢
                                collected = command
                            else:
                                self._confirm_count += 1
                if pending_ack_at and now >= pending_ack_at:
                    if full_text == pending_ack_basis:
                        # 用户停在唤醒词后（正常交互）→ 播报应答，提示可以说了
                        self._ack()
                    else:
                        logger.info("唤醒后用户继续在说，跳过应答播报（避免回声盖住指令）")
                    pending_ack_at = 0.0
                    pending_ack_basis = ""
                if not awaiting_until:
                    continue
                # 一个字都没收到时不能按静音收口：实测 ASR 的 partial 延迟常超过
                # ``utterance_silence_s``，提前关窗会把用户随后说的指令整句丢掉。
                quiet = bool(collected) and now - last_change_at >= self.config.utterance_silence_s
                expired = now >= awaiting_until
                if not (quiet or expired):
                    continue
                command = strip_reply_echo(collected, self.config.reply_text).strip()
                if command:
                    self.events.append({"type": "utterance", "text": command})
                    logger.info("唤醒后收到一句话：%r", command)
                    await controller.publish_utterance(command, matched="wake")
                    # 已消费的文本并入锚点，下一次唤醒只看之后新增的部分
                    anchor = full_text
                    # 契约 B 兜底：页面没打开时让 Java 直接建任务
                    # （POST /api/v1/internal/wake/execute，best-effort，绝不中断监听）
                    await self._deliver_fallback(command)
                awaiting_until = 0.0
                last_change_at = 0.0
                collected = ""
                fresh_best = ""
                pending_ack_at = 0.0
                pending_ack_basis = ""
                # 一句已收口：必须放行下一次唤醒。``woken_prefix`` 存的是「全量文本」，
                # 而流式 ASR 的 ``current_text()`` 在同一个会话里只累加不清空，
                # 旧文本永远以唤醒词开头 → 不清零就等于「一个 ASR 会话只能唤醒一次」
                # （真机实测：21:16 之后整份日志只剩心跳）。这里与 ``anchor`` 配合：
                # ``anchor`` 吃掉已消费文本，``woken_prefix`` 放行新的一句。
                woken_prefix = ""
        finally:
            try:
                await session.close()
            except Exception:  # noqa: BLE001
                logger.debug("关闭流式 ASR 会话失败", exc_info=True)
            await controller.aclose()

    async def _deliver_fallback(self, command: str) -> None:
        """把刚发布的指令交给 Java 建任务（契约 B，best-effort）。

        调用的是 ``WAKE_FALLBACK_PATH``（``/api/v1/internal/wake/execute``）。

        红线：本方法只在 ``publish_utterance`` 之后追加，任何异常都不得冒泡——
        这个循环（``_listen_streaming``）崩掉会丢整个唤醒守护。
        未配置三要件时只记一次 warning，不伪造成功。
        """
        try:
            if not self._fallback_resolved:
                self._fallback_resolved = True
                if self.fallback is None:
                    self.fallback, self._fallback_reason = build_wake_fallback()
                    if self.fallback is None:
                        logger.warning("唤醒兜底未启用：%s", self._fallback_reason)
            if self.fallback is None:
                return
            ok = await self.fallback.deliver(command)
            self.events.append({"type": "fallback", "ok": ok, "text": command})
        except Exception as exc:  # noqa: BLE001 - 兜底失败绝不中断监听
            logger.warning("唤醒兜底异常（继续监听）：%s %s", type(exc).__name__, exc)
            self.events.append({"type": "fallback", "ok": False, "error": type(exc).__name__})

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
        while not self._stop.is_set():
            enabled = await controller.is_enabled()
            if enabled and not self.running:
                self.start()
            elif not enabled and self.running:
                self.stop()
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

    daemon = WakeDaemon(audio_source=_audio_source, asr_session_factory=_session)
    return daemon, None