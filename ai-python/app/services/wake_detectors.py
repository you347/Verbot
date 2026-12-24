"""唤醒检测器抽象与实现（P0 解耦：唤醒算法与 ``WakeDaemon`` 生命周期分离）。

两条实现：
  - ``LocalKwsWakeDetector``：sherpa-onnx 本地中文 KWS（离线、低延迟、不依赖云端 ASR）；
  - ``AsrKeywordWakeDetector``：兼容保留的「流式 ASR + 关键词匹配」方案。

模块导入本身**不**要求安装 sherpa-onnx（懒加载 + ``.run/kws-vendor`` 独立目录），
这样 ``VERBOT_WAKE_MODE=asr_fallback`` 的现有环境不受新依赖影响。
"""

from __future__ import annotations

import logging
import os
import re
import sys
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Awaitable, Callable, Optional, Protocol, Sequence, runtime_checkable

logger = logging.getLogger(__name__)

#: 支持的唤醒模式。
WAKE_MODES: tuple[str, ...] = ("local_kws", "asr_fallback", "disabled")

#: KWS 默认只放主唤醒词（报告建议：主唤醒词先收敛为「你好沃博特」，变体越多误唤醒越高）。
DEFAULT_KWS_KEYWORDS: tuple[str, ...] = ("你好沃博特",)

#: 常见中文关键词的兜底拼音（tokens_type=ppinyin，无声调拼写仅作不可用时兜底；优先用 pypinyin + text2token）。
_TONE_VOWELS = set("āáǎàēéěèīíǐìōóǒòūúǔùǖǘǚǜ")


@dataclass(frozen=True)
class WakeEvent:
    """一次唤醒命中事件。"""

    keyword: str
    matched_variant: str
    score: float = 1.0
    timestamp: float = field(default_factory=time.time)
    latency_ms: float = 0.0
    source: str = "local_kws"  # local_kws | asr_fallback


@runtime_checkable
class WakeDetector(Protocol):
    """统一唤醒检测器接口：守护只关心音频输入与 ``WakeEvent`` 输出。"""

    async def start(self) -> None: ...

    async def push_audio(self, pcm: bytes) -> list[WakeEvent]: ...

    async def close(self) -> None: ...


def _repo_root() -> Path:
    # ai-python/app/services/wake_detectors.py -> parents[3] = 仓库根
    return Path(__file__).resolve().parents[3]


def _find_model_files(model_dir: Path) -> Optional[dict[str, str]]:
    """在 ``model_dir`` 或其子目录里定位 sherpa-onnx KWS 四件套 + tokens.txt。

    同一 triplet 的 encoder/decoder/joiner 必须来自同一个 chunk 规格（不能把 chunk-8
    encoder 与 chunk-16 decoder 混用）。CPU 实时场景优先 ``chunk-8``（官方延迟更低），
    找不到再退 ``chunk-16`` 或其余规格；每个规格内优先 int8 encoder/joiner。
    """

    def _scan(d: Path) -> Optional[dict[str, str]]:
        tokens = d / "tokens.txt"
        if not tokens.is_file():
            return None
        onnx_files = sorted(d.glob("*.onnx"))
        all_enc = [p for p in onnx_files if "encoder" in p.name.lower()]
        all_dec = [p for p in onnx_files if "decoder" in p.name.lower()]
        all_join = [p for p in onnx_files if "joiner" in p.name.lower()]
        if not (all_enc and all_dec and all_join):
            return None

        def _chunk_tag(p: Path) -> str:
            m = re.search(r"(chunk-\d+)", p.name, flags=re.IGNORECASE)
            return m.group(1).lower() if m else "default"

        groups: dict[str, dict[str, list[Path]]] = {}
        for kind, items in (("encoder", all_enc), ("decoder", all_dec), ("joiner", all_join)):
            for p in items:
                g = groups.setdefault(_chunk_tag(p), {"encoder": [], "decoder": [], "joiner": []})
                g[kind].append(p)
        complete = [k for k, g in groups.items() if g["encoder"] and g["decoder"] and g["joiner"]]
        if not complete:
            return None
        ordered = sorted(
            complete,
            key=lambda k: (
                0 if k == "chunk-8" else (1 if k == "chunk-16" else 2),
                k,
            ),
        )
        g = groups[ordered[0]]
        enc_int8 = [p for p in g["encoder"] if "int8" in p.name.lower()]
        join_int8 = [p for p in g["joiner"] if "int8" in p.name.lower()]
        dec_fp = [p for p in g["decoder"] if "int8" not in p.name.lower()] or g["decoder"]
        return {
            "dir": str(d),
            "tokens": str(tokens),
            "chunk": ordered[0],
            "encoder": str(enc_int8[0] if enc_int8 else g["encoder"][0]),
            "decoder": str(dec_fp[0]),
            "joiner": str(join_int8[0] if join_int8 else g["joiner"][0]),
        }

    direct = _scan(model_dir)
    if direct:
        return direct
    if model_dir.is_dir():
        for child in sorted(model_dir.iterdir()):
            if child.is_dir():
                found = _scan(child)
                if found:
                    return found
    return None


def detect_tokens_type(tokens_path: str) -> str:
    """根据 ``tokens.txt`` 判断建模单元类型（``ppinyin`` / ``fpinyin`` / ``cjkchar``）。"""
    toks: list[str] = []
    with open(tokens_path, "r", encoding="utf-8") as fh:
        for line in fh:
            line = line.strip()
            if not line:
                continue
            sym = line.split()[0]
            toks.append(sym)
    tone_hits = sum(1 for t in toks if any(ch in _TONE_VOWELS for ch in t))
    if tone_hits >= 20:
        initials = sum(1 for t in toks if re.fullmatch(r"[bcdfghjklmnpqrstwxyz]{1,2}", t))
        return "ppinyin" if initials >= 10 else "fpinyin"
    # ppinyin 的无调号声母/带调韵母混合：若单字母声母很多且有带调字符即视为 ppinyin
    initials_only = sum(1 for t in toks if t in ("zh", "ch", "sh") or (len(t) == 1 and t in "bpmfdtnlgkhjqxzcsryw"))
    if initials_only >= 15 and tone_hits >= 5:
        return "ppinyin"
    cjk_single = sum(1 for t in toks if len(t) == 1 and "一" <= t <= "鿿")
    if cjk_single >= 50:
        return "cjkchar"
    # 中英混合 BPE+拼音 模型（zh-en 3M 常见为 ppinyin 或 cjkchar+bpe）
    return "cjkchar+bpe" if cjk_single >= 10 else "ppinyin"


def encode_keywords_for_tokens(keywords: Sequence[str], tokens_path: str) -> list[str]:
    """把中文/英文关键词编码成 ``text2token`` 后的 token 序列列表。

    纯 Python 实现（只依赖 ``pypinyin``，不需要 ``sentencepiece``）：
      - ``ppinyin``：``to_initials(strict=False)`` + ``to_finals_tone(strict=False)``，
        与 sherpa-onnx 官方 ``utils.py`` 完全一致（如 ``你好沃博特`` → ``n ǐ h ǎo w ò b ó t è``）；
      - 英文字母若带空格或混在中文里，优先查 ``en.phone``（CMU 词典）映射为音素 token；
      - 编码后逐 token 对照 ``tokens.txt`` 校验，发现词表外 token 立即抛 ``ValueError``（fail-fast）。
    """
    tokens_type = detect_tokens_type(tokens_path)
    token_set: set[str] = set()
    with open(tokens_path, "r", encoding="utf-8") as fh:
        for line in fh:
            parts = line.strip().split()
            if parts:
                token_set.add(parts[0])

    phone_table: dict[str, list[str]] = {}
    model_dir = Path(tokens_path).parent
    for lex_name in ("en.phone", "lexicon.txt"):
        lex_path = model_dir / lex_name
        if lex_path.is_file():
            with open(lex_path, "r", encoding="utf-8") as fh:
                for line in fh:
                    parts = line.strip().split()
                    if len(parts) >= 2:
                        phone_table[parts[0].upper()] = parts[1:]
            break

    def _to_pinyin_tokens(word: str, mode: str) -> list[str]:
        from pypinyin import pinyin
        from pypinyin.contrib.tone_convert import to_finals_tone, to_initials

        res: list[str] = []
        for row in pinyin(word):
            x = row[0]
            if mode == "fpinyin":
                res.append(x)
                continue
            initial = to_initials(x, strict=False)
            final = to_finals_tone(x, strict=False)
            if initial == "" and final == "":
                res.append(x)
            else:
                if initial:
                    res.append(initial)
                if final:
                    res.append(final)
        return res

    cleaned = [k.strip() for k in keywords if k and k.strip()]
    out: list[str] = []
    for phrase in cleaned:
        if tokens_type in ("ppinyin", "fpinyin"):
            toks: list[str] = []
            # 按中英片段切分，英文单词查词典或逐字母映射
            for seg in re.findall(r"[\u4e00-\u9fff]+|[A-Za-z']+", phrase):
                if re.fullmatch(r"[A-Za-z']+", seg):
                    key = seg.upper().rstrip("'")
                    if key in phone_table and all(p in token_set for p in phone_table[key]):
                        toks.extend(phone_table[key])
                    else:
                        # 词表里没有的专名（如 Verbot）：按最长子词贪心切词典（ver→V ER1, bot→B AO1 T），
                        # 切不动的辅音字母回退到 ARPAbet 大写单字母（V/B/T/R 等本身在 tokens.txt），
                        # 绝不退化成大小写混杂的逐字母拼接。
                        sub_toks: list[str] = []
                        pos = 0
                        while pos < len(key):
                            matched_sub = False
                            for end in range(len(key), pos + 1, -1):
                                cand = key[pos:end]
                                if end - pos < 2 and cand not in ("A", "I"):
                                    continue
                                phones = phone_table.get(cand)
                                if phones and all(p in token_set for p in phones):
                                    sub_toks.extend(phones)
                                    pos = end
                                    matched_sub = True
                                    break
                            if not matched_sub:
                                ch = key[pos]
                                sub_toks.append(ch if ch in token_set else ch.upper())
                                pos += 1
                        toks.extend(sub_toks)
                else:
                    toks.extend(_to_pinyin_tokens(seg, tokens_type))
        elif tokens_type == "cjkchar":
            toks = list("".join(phrase.split()))
        else:
            raise ValueError(f"暂不支持无 sentencepiece 的 tokens_type={tokens_type}，请使用 ppinyin/cjkchar 模型")
        # 英文单字母 token 大小写兼容：如 tokens.txt 只有大写 V 或只有小写 e
        adjusted: list[str] = []
        for t in toks:
            if t not in token_set and t.isalpha() and len(t) == 1:
                alt = t.lower() if t.isupper() else t.upper()
                if alt in token_set:
                    adjusted.append(alt)
                    continue
            adjusted.append(t)
        toks = adjusted
        missing = [t for t in toks if t not in token_set]
        if missing:
            raise ValueError(f"关键词 {phrase!r} 含 tokens.txt 之外的 token：{missing}（编码结果 {toks}）")
        tok_str = " ".join(str(t) for t in toks).strip()
        if not tok_str:
            raise ValueError(f"关键词无法编码为 token：{phrase!r}")
        out.append(tok_str)
    return out


class LocalKwsWakeDetector:
    """sherpa-onnx 本地 KWS 检测器。

    输入：16kHz、单声道、16-bit PCM（可任意块长，内部按字节直接转 float32）。
    模型目录：``.run/kws-models/<model-name>``（也可指向 ``.run/kws-models`` 自动下钻一层）。
    """

    def __init__(
        self,
        model_dir: str | os.PathLike[str],
        *,
        keywords: Sequence[str] = DEFAULT_KWS_KEYWORDS,
        keywords_file: Optional[str | os.PathLike[str]] = None,
        vendor_dir: Optional[str | os.PathLike[str]] = None,
        sample_rate: int = 16000,
        keywords_score: float = 1.5,
        keywords_threshold: float = 0.25,
        num_trailing_blanks: int = 2,
        num_threads: int = 2,
        provider: str = "cpu",
    ) -> None:
        self.model_dir = Path(model_dir)
        self.keywords = tuple(k for k in keywords if k and k.strip()) or DEFAULT_KWS_KEYWORDS
        self.keywords_file_arg = Path(keywords_file) if keywords_file else None
        self.vendor_dir = Path(vendor_dir) if vendor_dir else _repo_root() / ".run" / "kws-vendor"
        self.sample_rate = sample_rate
        self.keywords_score = keywords_score
        self.keywords_threshold = keywords_threshold
        self.num_trailing_blanks = num_trailing_blanks
        self.num_threads = num_threads
        self.provider = provider
        self._kws: Any = None
        self._stream: Any = None
        self._started = False
        self._closed = False
        self._files: Optional[dict[str, str]] = None
        self.generated_keywords_path: Optional[Path] = None

    @property
    def source(self) -> str:
        return "local_kws"

    def resolve_files(self) -> Optional[dict[str, str]]:
        if self._files is None:
            self._files = _find_model_files(self.model_dir)
        return self._files

    def check_available(self) -> tuple[bool, str]:
        """启动前自检（不加载模型权重）：模型文件、vendor 目录、Python 依赖。"""
        files = self.resolve_files()
        if not files:
            return False, f"KWS 模型文件未就绪（未在 {self.model_dir} 找到 encoder/decoder/joiner/tokens.txt）"
        if self.keywords_file_arg is None and not self.keywords:
            return False, "未配置本地 KWS 关键词"
        if str(self.vendor_dir) not in sys.path and (self.vendor_dir / "sherpa_onnx").is_dir():
            sys.path.insert(0, str(self.vendor_dir))
        try:
            import sherpa_onnx  # noqa: F401
        except Exception as exc:  # noqa: BLE001
            return False, f"sherpa_onnx 不可导入（vendor={self.vendor_dir}）：{type(exc).__name__}: {exc}"
        return True, ""

    def _write_keywords_file(self, tokens_path: str) -> Path:
        if self.keywords_file_arg is not None:
            self.keywords_file_arg.parent.mkdir(parents=True, exist_ok=True)
            if not self.keywords_file_arg.exists():
                tok_lines = encode_keywords_for_tokens(self.keywords, tokens_path)
                self.keywords_file_arg.write_text(
                    "".join(f"{t} @{k}\n" for t, k in zip(tok_lines, self.keywords)),
                    encoding="utf-8",
                )
            return self.keywords_file_arg

        tok_lines = encode_keywords_for_tokens(self.keywords, tokens_path)
        # 生成缓存文件放在模型目录下（与官方 keywords.txt 格式一致：`tokens @原文`，阈值在构造参数里传）
        out = Path(tokens_path).parent / "keywords_verbot.txt"
        content = "".join(
            f"{t} @{k}\n" for t, k in zip(tok_lines, self.keywords)
        )
        if not out.exists() or out.read_text(encoding="utf-8") != content:
            out.write_text(content, encoding="utf-8")
        self.generated_keywords_path = out
        return out

    async def start(self) -> None:
        if self._started and not self._closed:
            return
        if self.vendor_dir.is_dir() and str(self.vendor_dir) not in sys.path:
            sys.path.insert(0, str(self.vendor_dir))
        import sherpa_onnx  # type: ignore

        files = self.resolve_files()
        if not files:
            raise FileNotFoundError(f"本地 KWS 模型文件缺失：{self.model_dir}")
        kw_path = self._write_keywords_file(files["tokens"])
        t0 = time.monotonic()
        self._kws = sherpa_onnx.KeywordSpotter(
            tokens=files["tokens"],
            encoder=files["encoder"],
            decoder=files["decoder"],
            joiner=files["joiner"],
            keywords_file=str(kw_path),
            num_threads=self.num_threads,
            sample_rate=int(self.sample_rate),
            keywords_score=self.keywords_score,
            keywords_threshold=self.keywords_threshold,
            num_trailing_blanks=self.num_trailing_blanks,
            provider=self.provider,
        )
        self._stream = self._kws.create_stream()
        self._closed = False
        self._started = True
        logger.info(
            "本地 KWS 已加载：dir=%s keywords=%s 耗时=%.0fms",
            files["dir"],
            "/".join(self.keywords),
            (time.monotonic() - t0) * 1000,
        )

    def _make_stream(self) -> Any:
        """创建独立 stream（优先使用生成的 keywords 文件，不依赖 create_stream 字符串格式）。"""
        return self._kws.create_stream()

    async def push_audio(self, pcm: bytes) -> list[WakeEvent]:
        if not self._started or self._stream is None or self._closed:
            return []
        if not pcm:
            return []
        import numpy as np

        t0 = time.monotonic()
        samples = np.frombuffer(pcm, dtype=np.int16).astype(np.float32) / 32768.0
        if samples.size == 0:
            return []
        self._stream.accept_waveform(self.sample_rate, samples)
        events: list[WakeEvent] = []
        while self._kws.is_ready(self._stream):
            self._kws.decode_stream(self._stream)
            r = self._kws.get_result(self._stream)
            if r:
                # 真机语义：命中后立即 reset，避免同一关键词尾音连续触发
                self._kws.reset_stream(self._stream)
                events.append(
                    WakeEvent(
                        keyword=r,
                        matched_variant=r,
                        score=1.0,
                        timestamp=time.time(),
                        latency_ms=(time.monotonic() - t0) * 1000.0,
                        source="local_kws",
                    )
                )
                # 一次调用只报一个唤醒事件，剩余尾音交由下一轮指令窗口处理
                break
        return events

    async def close(self) -> None:
        self._closed = True
        self._started = False
        self._stream = None
        self._kws = None

    async def reset(self) -> None:
        """新建一条干净的识别流（S2 指令结束后回 S0 前调用，避免残留声学状态）。"""
        if self._kws is not None and not self._closed:
            self._stream = self._kws.create_stream()


class AsrKeywordWakeDetector:
    """兼容方案：流式 ASR + 关键词匹配。

    它负责在 ``start`` 时打开一个 ASR 会话，把音频推给会话并做 ``match_wake``；
    对守护主循环暴露 ``push_audio -> list[WakeEvent]``。
    由于 ASR 全文是累积的，本检测器只维护「用于判唤醒的增量游标」，指令识别仍由
    ``WakeDaemon`` 的收话阶段（或独立指令会话）负责，避免与 ``anchor`` 语义冲突。
    """

    def __init__(
        self,
        *,
        variants: Sequence[str] = ("你好沃博特", "沃博特"),
        asr_session_factory: Optional[Callable[[], Any]] = None,
        asr_session: Any = None,
        confirm_hits: int = 2,
    ) -> None:
        self.variants = tuple(variants)
        self._factory = asr_session_factory
        self._session = asr_session
        self._confirm_hits = max(1, int(confirm_hits))
        self._confirm_count = 0
        self._consumed_chars = 0
        self._started = False
        self._closed = False

    @property
    def source(self) -> str:
        return "asr_fallback"

    def check_available(self) -> tuple[bool, str]:
        if self._session is not None or self._factory is not None:
            return True, ""
        try:
            from app.services.asr import StreamingAsrSession  # noqa: F401
        except Exception as exc:  # noqa: BLE001
            return False, f"流式 ASR 不可用：{exc}"
        return True, ""

    async def start(self) -> None:
        if self._started and not self._closed:
            return
        if self._session is None:
            if self._factory is not None:
                self._session = self._factory()
            else:
                from app.services.asr import StreamingAsrSession

                self._session = StreamingAsrSession()
        if hasattr(self._session, "opened") and not self._session.opened:
            await self._session.open()
        elif not hasattr(self._session, "opened"):
            await self._session.open()
        self._closed = False
        self._started = True

    def _delta_text(self, full: str) -> str:
        if len(full) < self._consumed_chars:
            # 上游重定稿回缩：不能把旧全文重放，游标收敛到当前长度
            self._consumed_chars = len(full)
        delta = full[self._consumed_chars :]
        self._consumed_chars = len(full)
        return delta

    async def push_audio(self, pcm: bytes) -> list[WakeEvent]:
        if not self._started or self._session is None or self._closed:
            return []
        from app.services.wake import match_wake

        t0 = time.monotonic()
        partial = await self._session.push_audio_chunk(pcm)
        full = (self._session.current_text() or partial or "").strip()
        if not full:
            return []
        # 跨 partial 边界匹配：未命中时不推进消费游标（只保留末尾最多 24 字窗口），
        # 这样「你好」→「你好沃博特」下一帧仍是完整增量，不会因为边界切碎漏唤醒；
        # 命中后游标直接推到当前 full 末尾，下一帧残留的单字尾音（如「特」）不会二次触发。
        if self._consumed_chars > len(full):
            self._consumed_chars = 0  # 上游全文重定稿回缩
        window = full[max(self._consumed_chars, len(full) - 24) :]
        if len(window.strip()) < 2:
            return []
        matched = match_wake(window, self.variants)
        if not matched:
            self._confirm_count = 0
            return []
        self._confirm_count += 1
        if self._confirm_count < self._confirm_hits:
            return []
        self._confirm_count = 0
        self._consumed_chars = len(full)
        return [
            WakeEvent(
                keyword=matched,
                matched_variant=matched,
                score=1.0,
                timestamp=time.time(),
                latency_ms=(time.monotonic() - t0) * 1000.0,
                source="asr_fallback",
            )
        ]

    async def close(self) -> None:
        self._closed = True
        self._started = False
        if self._session is not None:
            try:
                await self._session.close()
            except Exception:  # noqa: BLE001
                logger.debug("关闭 AsrKeywordWakeDetector 会话失败", exc_info=True)


def build_local_kws_detector(
    *,
    model_path: str = "",
    keywords: Sequence[str] = DEFAULT_KWS_KEYWORDS,
    vendor_dir: str = "",
    score: float = 1.5,
    threshold: float = 0.25,
) -> LocalKwsWakeDetector:
    """按配置构造 ``LocalKwsWakeDetector``（默认路径取仓库 ``.run`` 目录）。"""
    root = _repo_root()
    mdir = Path(model_path) if model_path else root / ".run" / "kws-models"
    vdir = Path(vendor_dir) if vendor_dir else root / ".run" / "kws-vendor"
    return LocalKwsWakeDetector(
        mdir,
        keywords=keywords,
        vendor_dir=vdir,
        keywords_score=score,
        keywords_threshold=threshold,
    )


__all__ = [
    "WAKE_MODES",
    "DEFAULT_KWS_KEYWORDS",
    "WakeEvent",
    "WakeDetector",
    "LocalKwsWakeDetector",
    "AsrKeywordWakeDetector",
    "build_local_kws_detector",
    "detect_tokens_type",
    "encode_keywords_for_tokens",
]
