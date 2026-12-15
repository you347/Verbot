"""Agent 级上下文预算（Deterministic token budget v1）。

与 ``compression.py`` 的分工
----------------------------
``compression.py`` 是全局字符水位压缩（默认关闭）；本模块是 **Agent 级 token 预算**：
当 ``agent_configs.max_context_tokens`` 有值时，每轮 LLM 调用前把上下文压到预算内。

策略（确定性；token 由本地 Qwen tokenizer 计量，缺词表回退 CJK 启发式）
--------------------------
1. 估算：真实 Qwen tokenizer（``app.context.tokenizer``）；每条消息加 4 token 开销。
2. 触发：``estimated_tokens > 0.85 * max_tokens``；目标：``<= 0.65 * max_tokens``。
3. 第一步：把最近窗口之前的 assistant/tool 纯文本换成确定性摘要行（保留 tool_calls 配对）。
4. 第二步：仍超目标时，按最旧优先整组删除 assistant(tool_calls)+tool 组。
5. 永不改写/删除：system、所有 user、最近 N 条（边界向前扩展到完整工具组）。
6. 压不到目标就原样返回（fail-open），不发事件；异常也 fail-open。

幂等：摘要行带 ``BUDGET_MARKER`` / ``COMPRESSED_MARKER`` 前缀，二次运行跳过；
删除是单调的。事件 payload 只含计数与策略名，不含正文。
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Any, Mapping, Optional, Sequence

from app.context.compression import COMPRESSED_MARKER, message_role

__all__ = [
    "BUDGET_MARKER",
    "BUDGET_STRATEGY",
    "BudgetConfig",
    "BudgetResult",
    "BudgetStats",
    "enforce_budget",
    "estimate_messages_tokens",
    "estimate_text_tokens",
]

BUDGET_STRATEGY = "token_budget_v1"
BUDGET_MARKER = "〔上下文预算〕"
MSG_OVERHEAD_TOKENS = 4
DEFAULT_KEEP_RECENT = 8
DEFAULT_TRIGGER_RATIO = 0.85
DEFAULT_TARGET_RATIO = 0.65
SUMMARY_HEAD_CHARS = 120
_TOOL_FAILURE_MARKERS = ("未成功", "失败", "error", "Error", "ERROR", "timed out", "超时")

_CJK_RE = re.compile(r"[\u3400-\u4dbf\u4e00-\u9fff\u3040-\u30ff\uac00-\ud7af]")


@dataclass(frozen=True)
class BudgetConfig:
    """已钳制的预算配置。"""

    max_tokens: int
    keep_recent: int = DEFAULT_KEEP_RECENT
    trigger_ratio: float = DEFAULT_TRIGGER_RATIO
    target_ratio: float = DEFAULT_TARGET_RATIO

    def __post_init__(self) -> None:
        object.__setattr__(self, "max_tokens", max(4_000, int(self.max_tokens)))
        object.__setattr__(self, "keep_recent", max(0, min(500, int(self.keep_recent))))
        trigger = min(0.99, max(0.5, float(self.trigger_ratio)))
        target = min(trigger - 0.01, max(0.1, float(self.target_ratio)))
        object.__setattr__(self, "trigger_ratio", trigger)
        object.__setattr__(self, "target_ratio", target)

    @property
    def trigger_tokens(self) -> int:
        return int(self.max_tokens * self.trigger_ratio)

    @property
    def target_tokens(self) -> int:
        return int(self.max_tokens * self.target_ratio)


@dataclass(frozen=True)
class BudgetStats:
    before_tokens: int
    after_tokens: int
    max_context_tokens: int
    summarized_messages: int
    dropped_messages: int
    strategy: str = BUDGET_STRATEGY

    def to_event_payload(self) -> dict[str, Any]:
        return {
            "before_tokens": int(self.before_tokens),
            "after_tokens": int(self.after_tokens),
            "max_context_tokens": int(self.max_context_tokens),
            "summarized_messages": int(self.summarized_messages),
            "dropped_messages": int(self.dropped_messages),
            "strategy": str(self.strategy),
        }


@dataclass(frozen=True)
class BudgetResult:
    messages: list[Any]
    stats: Optional[BudgetStats] = None

    @property
    def applied(self) -> bool:
        return self.stats is not None


def estimate_text_tokens(text: str) -> int:
    """真实 token 数（Qwen tokenizer；缺词表时回退 CJK 启发式）。"""
    from app.context.tokenizer import count_text_tokens

    return count_text_tokens(text)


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
    """把 assistant.tool_calls 的名称与参数序列化，避免估算漏掉工具参数体积。"""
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
                import json

                arguments = json.dumps(arguments, ensure_ascii=False, default=str)
            except Exception:  # noqa: BLE001 - 序列化失败退化为 str
                arguments = str(arguments)
        parts.append(f"{call_id}:{name}:{arguments or ''}")
    return "\n".join(parts)


def _message_tokens(message: Any) -> int:
    content_tokens = estimate_text_tokens(_content_text(message))
    tool_tokens = estimate_text_tokens(_tool_calls_text(message))
    return content_tokens + tool_tokens + MSG_OVERHEAD_TOKENS


def estimate_messages_tokens(messages: Sequence[Any]) -> int:
    """整条上下文的真实 token 数（content + tool_calls + 每条消息结构开销）。"""
    from app.context.tokenizer import count_messages_tokens

    return count_messages_tokens(messages, message_overhead=MSG_OVERHEAD_TOKENS)


def _tool_call_ids(message: Any) -> tuple[str, ...]:
    calls = _field(message, "tool_calls") or []
    ids: list[str] = []
    for call in calls:
        call_id = call.get("id") if isinstance(call, Mapping) else getattr(call, "id", None)
        if call_id:
            ids.append(str(call_id))
    return tuple(ids)


def _tool_call_id(message: Any) -> str:
    return str(_field(message, "tool_call_id") or "")


def _with_content(message: Any, content: str) -> Any:
    if isinstance(message, Mapping):
        clone = dict(message)
        clone["content"] = content
        return clone
    copier = getattr(message, "model_copy", None)
    if callable(copier):
        try:
            return copier(update={"content": content})
        except Exception:  # noqa: BLE001 - 复制失败按“不改这一条”处理
            return None
    return None


def _collapse(text: str, limit: int) -> str:
    collapsed = re.sub(r"\s+", " ", text).strip()
    if len(collapsed) > limit:
        return collapsed[:limit] + "…"
    return collapsed


def _tool_status(text: str) -> str:
    head = text[:300]
    for marker in _TOOL_FAILURE_MARKERS:
        if marker in head:
            return "failed"
    return "ok"


def _build_stub(message: Any, role: str, text: str) -> str:
    if role == "tool":
        name = str(_field(message, "name") or "unknown")
        return (
            f"{BUDGET_MARKER}工具结果已移出上下文 tool={name} status={_tool_status(text)} "
            f"原 {len(text):,} 字符。需要时请重新调用该工具获取，不要凭摘要复述。"
        )
    call_ids = _tool_call_ids(message)
    call_note = f"，含 {len(call_ids)} 个工具调用（记录保留）" if call_ids else ""
    return (
        f"{BUDGET_MARKER}assistant 历史回复已压缩（原 {len(text):,} 字符{call_note}）："
        f"{_collapse(text, SUMMARY_HEAD_CHARS)}"
    )


def _groups(messages: Sequence[Any]) -> list[tuple[int, int]]:
    """把消息切成完整组：assistant(tool_calls) 与其 ToolMessage 同组。"""
    groups: list[tuple[int, int]] = []
    total = len(messages)
    index = 0
    while index < total:
        message = messages[index]
        call_ids = _tool_call_ids(message)
        if call_ids:
            end = index + 1
            pending = set(call_ids)
            while end < total:
                tool_id = _tool_call_id(messages[end])
                if not tool_id or tool_id not in pending:
                    break
                pending.discard(tool_id)
                end += 1
            groups.append((index, end))
            index = end
            continue
        groups.append((index, index + 1))
        index += 1
    return groups


def _group_roles(messages: Sequence[Any], start: int, end: int) -> set[str]:
    return {message_role(messages[index]) for index in range(start, end)}


def _recent_group_start(groups: Sequence[tuple[int, int]], total: int, keep_recent: int) -> int:
    """返回受保护窗口起点；窗口边界落在组中间时向前扩到组起点。"""
    if keep_recent <= 0 or total <= keep_recent:
        return 0
    boundary = total - keep_recent
    for start, end in groups:
        if start <= boundary < end:
            return start
    return boundary


def enforce_budget(
    messages: Sequence[Any],
    config: BudgetConfig,
) -> BudgetResult:
    """按 token 预算确定性压缩/删除更早上下文。

    返回的 ``messages`` 在未超触发水位/未成功压到目标时是**原对象**；
    成功时是新 list。调用方只在对象不同时回写。
    """
    original = messages if isinstance(messages, list) else list(messages)
    before = estimate_messages_tokens(original)
    if before <= config.trigger_tokens:
        return BudgetResult(original, None)

    working: list[Any] = list(original)
    summarized = 0
    dropped = 0

    # 第一步：摘要更早的 assistant/tool 纯文本（不动 system/user/最近窗口）。
    groups = _groups(working)
    protected_start = _recent_group_start(groups, len(working), config.keep_recent)
    current = before
    for index in range(protected_start):
        if current <= config.target_tokens:
            break
        message = working[index]
        role = message_role(message)
        if role not in ("assistant", "tool"):
            continue
        text = _content_text(message)
        if not text or text.startswith(BUDGET_MARKER) or text.startswith(COMPRESSED_MARKER):
            continue
        stub = _build_stub(message, role, text)
        if len(stub) >= len(text):
            continue
        replacement = _with_content(message, stub)
        if replacement is None:
            continue
        working[index] = replacement
        current += _message_tokens(replacement) - _message_tokens(message)
        summarized += 1

    # 第二步：仍超目标时，按最旧优先整组删除 assistant/tool 组。
    if current > config.target_tokens:
        # 删除会改变下标：每轮重新计算组与保护边界，只删最旧的一组。
        while current > config.target_tokens:
            groups = _groups(working)
            protected_start = _recent_group_start(groups, len(working), config.keep_recent)
            candidate: Optional[tuple[int, int]] = None
            for start, end in groups:
                if end > protected_start:
                    break
                if _group_roles(working, start, end) <= {"assistant", "tool"}:
                    candidate = (start, end)
                    break
            if candidate is None:
                break
            start, end = candidate
            removed_tokens = sum(_message_tokens(working[index]) for index in range(start, end))
            del working[start:end]
            current -= removed_tokens
            dropped += end - start

    after = estimate_messages_tokens(working)
    if after > config.target_tokens:
        # 压不到目标：fail-open，返回原对象，不发事件。
        return BudgetResult(original, None)

    if summarized == 0 and dropped == 0:
        return BudgetResult(original, None)

    stats = BudgetStats(
        before_tokens=before,
        after_tokens=after,
        max_context_tokens=config.max_tokens,
        summarized_messages=summarized,
        dropped_messages=dropped,
    )
    return BudgetResult(working, stats)
