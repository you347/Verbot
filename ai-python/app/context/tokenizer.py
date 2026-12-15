"""真实 tokenizer 计量（Qwen BPE），替代 chars/4 近似。

口径
----
- 默认使用仓库内固定的 Qwen 词表 ``assets/qwen.tiktoken``（随代码离线分发，
  不依赖 dashscope 新版本是否仍带 ``legacy_1x`` 目录），用 ``tiktoken`` 在本进程内
  构造与 Qwen tokenizer 相同的 BPE 编码器；
- 若运行环境缺少 ``tiktoken`` 或词表资产，回退到 CJK 感知启发式
  （CJK 1 token/字 + 其它 4 字符/token），并明确标记 backend 为 ``heuristic-fallback``；
- 每条消息额外加少量结构开销（默认 4 token，覆盖角色/分隔符），工具调用参数计入。
"""

from __future__ import annotations

import base64
import json
import logging
import re
import threading
import unicodedata
from functools import lru_cache
from pathlib import Path
from typing import Any, Mapping, Sequence

logger = logging.getLogger(__name__)

TOKENIZER_BACKEND_QWEN = "qwen-tiktoken"
TOKENIZER_BACKEND_HEURISTIC = "heuristic-fallback"
MSG_OVERHEAD_TOKENS = 4

_ASSET_VOCAB = Path(__file__).resolve().parent / "assets" / "qwen.tiktoken"

# 与 Qwen(tiktoken) tokenizer 一致的分词正则与特殊 token 编号。
_PAT_STR = (
    r"""(?i:'s|'t|'re|'ve|'m|'ll|'d)|[^\r\n\p{L}\p{N}]?\p{L}+|\p{N}|"""
    r""" ?[^\s\p{L}\p{N}]+[\r\n]*|\s*[\r\n]+|\s+(?!\S)|\s+"""
)
_ENDOFTEXT = "<|endoftext|>"
_IMSTART = "<|im_start|>"
_IMEND = "<|im_end|>"
_EXTRAS = tuple(f"<|extra_{i}|>" for i in range(205))
_SPECIAL_START_ID = 151643
_SPECIAL_TOKENS = {
    token: index
    for index, token in enumerate(
        (_ENDOFTEXT, _IMSTART, _IMEND) + _EXTRAS, start=_SPECIAL_START_ID
    )
}
_CHUNK_SIZE = 100_000

_CJK_RE = re.compile(r"[\u3400-\u4dbf\u4e00-\u9fff\u3040-\u30ff\uac00-\ud7af]")
_LOCK = threading.Lock()


class _HeuristicCounter:
    backend = TOKENIZER_BACKEND_HEURISTIC

    def count(self, text: str) -> int:
        if not text:
            return 0
        cjk = len(_CJK_RE.findall(text))
        other = len(text) - cjk
        return cjk + (other + 3) // 4


class _QwenTokenCounter:
    backend = TOKENIZER_BACKEND_QWEN

    def __init__(self) -> None:
        import tiktoken

        vocab_path = _find_vocab()
        with vocab_path.open("rb") as handle:
            mergeable_ranks = {
                base64.b64decode(token): int(rank)
                for token, rank in (
                    line.split() for line in handle.read().splitlines() if line
                )
            }
        self._encoding = tiktoken.Encoding(
            "Qwen",
            pat_str=_PAT_STR,
            mergeable_ranks=mergeable_ranks,
            special_tokens=_SPECIAL_TOKENS,
        )

    def count(self, text: str) -> int:
        if not text:
            return 0
        text = unicodedata.normalize("NFC", text)
        if len(text) <= _CHUNK_SIZE:
            return len(
                self._encoding.encode(
                    text, allowed_special=set(), disallowed_special=()
                )
            )
        total = 0
        for chunk in _split_text(text, _CHUNK_SIZE):
            total += len(
                self._encoding.encode(
                    chunk, allowed_special=set(), disallowed_special=()
                )
            )
        return total


def _find_vocab() -> Path:
    """定位 Qwen 词表：优先仓库资产，其次旧版 dashscope 自带路径。"""
    candidates = [_ASSET_VOCAB]
    try:
        import dashscope

        candidates.append(
            Path(dashscope.__file__).resolve().parent
            / "legacy_1x"
            / "tokenizers"
            / "qwen.tiktoken"
        )
    except Exception:  # noqa: BLE001 - dashscope 缺失时只用仓库资产
        pass
    for path in candidates:
        if path.is_file():
            return path
    raise FileNotFoundError(f"Qwen tokenizer vocab missing: {candidates[0]}")


def _split_text(text: str, chunk_size: int) -> list[str]:
    """长文本按行聚合到 ≤chunk_size，避免 tiktoken 对超长输入的栈溢出。"""
    parts: list[str] = []
    for i, line in enumerate(text.split("\n")):
        piece = line if i == 0 else "\n" + line
        if len(piece) <= chunk_size:
            parts.append(piece)
        else:
            for j in range(0, len(piece), chunk_size):
                parts.append(piece[j : j + chunk_size])
    chunks: list[str] = []
    current: list[str] = []
    current_len = 0
    for part in parts:
        if current_len + len(part) <= chunk_size:
            current.append(part)
            current_len += len(part)
        else:
            if current:
                chunks.append("".join(current))
            current = [part]
            current_len = len(part)
    if current:
        chunks.append("".join(current))
    return chunks


_counter_singleton: Any = None


def get_token_counter() -> Any:
    """返回进程级 token counter（首次调用加载词表约 1s，之后复用）。"""
    global _counter_singleton
    if _counter_singleton is not None:
        return _counter_singleton
    with _LOCK:
        if _counter_singleton is None:
            try:
                _counter_singleton = _QwenTokenCounter()
            except Exception as exc:  # noqa: BLE001 - 缺依赖/词表时降级不阻断
                logger.warning(
                    "Qwen tokenizer 不可用，回退 CJK 启发式估算：%s", type(exc).__name__
                )
                _counter_singleton = _HeuristicCounter()
    return _counter_singleton


def tokenizer_backend() -> str:
    """当前生效的 tokenizer 后端名。"""
    return str(get_token_counter().backend)


def is_real_tokenizer() -> bool:
    return tokenizer_backend() == TOKENIZER_BACKEND_QWEN


@lru_cache(maxsize=4096)
def _count_text_cached(text: str) -> int:
    return int(get_token_counter().count(text))


def count_text_tokens(text: Any) -> int:
    """文本 token 数（空串 0；非 str 先转 str；结果带缓存）。"""
    if not text:
        return 0
    if not isinstance(text, str):
        text = str(text)
    return _count_text_cached(text)


def _field(message: Any, key: str, default: Any = None) -> Any:
    if isinstance(message, Mapping):
        return message.get(key, default)
    return getattr(message, key, default)


def _content_text(message: Any) -> str:
    content = _field(message, "content")
    if content is None:
        return ""
    if isinstance(content, str):
        return content
    if isinstance(content, (list, tuple)):
        parts: list[str] = []
        for part in content:
            if isinstance(part, str):
                parts.append(part)
            elif isinstance(part, Mapping):
                parts.append(str(part.get("text") or ""))
            else:
                parts.append(str(part))
        return " ".join(parts)
    return str(content)


def _tool_calls_text(message: Any) -> str:
    calls = _field(message, "tool_calls") or []
    if not isinstance(calls, (list, tuple)):
        return ""
    parts: list[str] = []
    for call in calls:
        if isinstance(call, Mapping):
            function = call.get("function")
            if isinstance(function, Mapping):
                name = function.get("name") or ""
                arguments = function.get("arguments")
            else:
                name = call.get("name") or ""
                arguments = call.get("args") if "args" in call else call.get("arguments")
            call_id = call.get("id") or ""
        else:
            function = getattr(call, "function", None)
            if function is not None:
                name = getattr(function, "name", "") or ""
                arguments = getattr(function, "arguments", None)
            else:
                name = getattr(call, "name", "") or ""
                arguments = getattr(call, "args", None)
            call_id = getattr(call, "id", "") or ""
        if not isinstance(arguments, str):
            try:
                arguments = json.dumps(arguments, ensure_ascii=False, default=str)
            except Exception:  # noqa: BLE001 - 序列化失败退化为 str
                arguments = str(arguments)
        parts.append(f"{call_id}:{name}:{arguments or ''}")
    return "\n".join(parts)


def count_messages_tokens(
    messages: Sequence[Any], *, message_overhead: int = MSG_OVERHEAD_TOKENS
) -> int:
    """整条上下文的 token 数（content + tool_calls + 每条消息结构开销）。"""
    total = 0
    for message in messages:
        total += count_text_tokens(_content_text(message))
        total += count_text_tokens(_tool_calls_text(message))
        total += int(message_overhead)
    return total


def reset_tokenizer_cache() -> None:
    """清空 counter 与文本缓存（测试用；生产无需调用）。"""
    global _counter_singleton
    with _LOCK:
        _counter_singleton = None
    _count_text_cached.cache_clear()


__all__ = [
    "MSG_OVERHEAD_TOKENS",
    "TOKENIZER_BACKEND_HEURISTIC",
    "TOKENIZER_BACKEND_QWEN",
    "count_messages_tokens",
    "count_text_tokens",
    "get_token_counter",
    "is_real_tokenizer",
    "reset_tokenizer_cache",
    "tokenizer_backend",
]
