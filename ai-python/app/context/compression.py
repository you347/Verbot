"""W3.3 / W8.4 上下文压缩（确定性裁剪，默认关闭）。

为什么需要
----------
百炼每轮都会重发整条 ``messages``，长任务的成本与延迟随轮次线性放大（A1-12）。
P6/C1 已做单条折叠（``tool_context_max_chars``）与总量滑出（``react_context_max_chars``），
但滑出只处理 ``ToolMessage`` 且要求水位很高；这里补一层**模型调用前**的历史压缩：
把更早的 assistant/tool 正文换成**确定性摘要行**（角色 / 工具名 / 状态 / 原长度），
不动 system、不动用户消息、不动最近 N 条，也不需要调用 LLM。

设计约束（评审口径）
--------------------
- **稳定前缀不可改写**：system prompt（含记忆召回段、硬规则）与用户消息一律不碰；
  这也保证 provider prompt-cache 的前缀不被打散。
- **配对不可拆**：``AIMessage.tool_calls`` 与 ``ToolMessage.tool_call_id`` 必须一一对应；
  压缩只换 ``content``（用 ``model_copy(update=...)`` 保留其余字段），不删行；
  最近 N 条的边界还会向前扩展，避免把一次工具调用拆到两侧。
- **确定性**：同一输入重复调用结果一致；已压缩的行带 ``COMPRESSED_MARKER`` 前缀，二次调用跳过
  （幂等，不会重复计数）。
- **无外部依赖**：纯标准库 + duck typing（LangChain BaseMessage 或普通 Mapping 均可），
  不联网、不调 LLM、不写库。
- **不记正文**：日志/统计只含条数、字符数与策略名；事件 payload 由
  ``CompressionStats.to_event_payload()`` 固定为 4 个短字段。

开关
----
``Settings.context_compression_enabled``（默认 ``False``）。关闭时
:func:`compress_messages` 立即返回**同一个 list 对象**（stats 为 ``None``），
不遍历消息、不做任何字符统计；orchestrator 侧同样在调用前短路。
"""

from __future__ import annotations

import logging
import re
from dataclasses import dataclass, replace
from typing import Any, Mapping, Optional, Sequence

from app.context.tokenizer import count_text_tokens

logger = logging.getLogger(__name__)

__all__ = [
    "COMPRESSED_MARKER",
    "DEFAULT_KEEP_RECENT",
    "DEFAULT_TARGET_CHARS",
    "DEFAULT_TARGET_TOKENS",
    "DEFAULT_TRIGGER_CHARS",
    "DEFAULT_TRIGGER_TOKENS",
    "HEAD_CHARS",
    "MAX_KEEP_RECENT",
    "MAX_TRIGGER_TOKENS",
    "MIN_TARGET_TOKENS",
    "MIN_TRIGGER_TOKENS",
    "STRATEGY_NAME",
    "CompressionConfig",
    "CompressionResult",
    "CompressionStats",
    "compress_messages",
    "message_role",
    "messages_total_chars",
    "messages_total_tokens",
]

#: 策略名（写进事件 payload；改动策略语义时必须换名）。
STRATEGY_NAME = "deterministic_trim_v1"

#: 旧字符水位（仅作历史配置兼容回退；真实门限见 token 水位）。
DEFAULT_TRIGGER_CHARS = 120_000
DEFAULT_TARGET_CHARS = 60_000

#: 真实 token 水位（Qwen tokenizer 计量）：与旧 chars/4 口径的 120k/60k 等效意图
#: （30k/15k token），但中文/英文统一按真实 token 计数，避免 chars/4 低估中文超限。
DEFAULT_TRIGGER_TOKENS = 30_000
DEFAULT_TARGET_TOKENS = 15_000
DEFAULT_KEEP_RECENT = 8

#: 触发水位的合法区间；越界视为配置非法 → 回落到默认值。
MIN_TRIGGER_TOKENS = 1_000
MAX_TRIGGER_TOKENS = 2_000_000
#: 目标水位的下界；目标必须严格小于触发水位。
MIN_TARGET_TOKENS = 200
#: 最近 N 条的合法区间。
MAX_KEEP_RECENT = 500

#: 压缩行前缀：用于日志识别与幂等跳过（二次压缩不再处理）。
COMPRESSED_MARKER = "〔上下文已压缩〕"

#: assistant 摘要里保留的开头字数（仅作“这条说过什么”的线索，不是正文）。
HEAD_CHARS = 120

#: 工具结果失败标记（只看段首，避免把正文中的字样当状态）。
_TOOL_FAILURE_MARKERS = ("未成功", "失败", "error", "Error", "ERROR", "timed out", "超时")

#: CLC-R1：压缩 stub 必须保留的账本坐标（最多 3 个，避免 stub 膨胀）。
_LEDGER_REF_RE = re.compile(r"tool_result_events#(\d+)")
_MAX_LEDGER_REFS_IN_STUB = 3

#: 角色归一：LangChain message.type → canonical role。
_ROLE_ALIASES = {
    "system": "system",
    "human": "user",
    "user": "user",
    "ai": "assistant",
    "assistant": "assistant",
    "tool": "tool",
    "function": "tool",
}

#: 只有这两类历史正文允许被压缩（system/user 属于稳定前缀）。
_COMPRESSIBLE_ROLES = frozenset({"assistant", "tool"})


@dataclass(frozen=True)
class CompressionConfig:
    """压缩配置（已钳制；非法值由 :meth:`clamped` 回落到安全默认）。

    水位单位为真实 token（Qwen tokenizer，``app.context.tokenizer``）。
    """

    enabled: bool = False
    trigger_tokens: int = DEFAULT_TRIGGER_TOKENS
    target_tokens: int = DEFAULT_TARGET_TOKENS
    keep_recent: int = DEFAULT_KEEP_RECENT
    #: CLC-R1：脚注是否指引 ``tool_result_read``（关闭时保留坐标但回到「重新调用」文案）。
    hydration_enabled: bool = True

    @classmethod
    def from_settings(cls, settings: Any) -> "CompressionConfig":
        """从 ``app.core.config.Settings``（或任意同名属性对象）读取并钳制。

        任一字段缺失/类型非法（``None``/字符串/负数）都回落默认值，绝不抛异常：
        压缩是旁路优化，配置错误不应让任务失败。

        兼容旧 ``context_compression_trigger_chars/target_chars``：仅当 token 字段
        保持默认且旧字符字段被显式改成非默认时，按 chars//4 换算为 token 水位。
        """

        def _read_int(name: str, default: int) -> int:
            try:
                return int(getattr(settings, name, default))
            except (TypeError, ValueError):
                return default

        trigger_tokens = _read_int(
            "context_compression_trigger_tokens", DEFAULT_TRIGGER_TOKENS
        )
        target_tokens = _read_int(
            "context_compression_target_tokens", DEFAULT_TARGET_TOKENS
        )
        legacy_trigger_chars = _read_int(
            "context_compression_trigger_chars", DEFAULT_TRIGGER_CHARS
        )
        legacy_target_chars = _read_int(
            "context_compression_target_chars", DEFAULT_TARGET_CHARS
        )
        if (
            trigger_tokens == DEFAULT_TRIGGER_TOKENS
            and legacy_trigger_chars != DEFAULT_TRIGGER_CHARS
        ):
            trigger_tokens = max(MIN_TRIGGER_TOKENS, legacy_trigger_chars // 4)
        if (
            target_tokens == DEFAULT_TARGET_TOKENS
            and legacy_target_chars != DEFAULT_TARGET_CHARS
        ):
            target_tokens = max(MIN_TARGET_TOKENS, legacy_target_chars // 4)

        return cls(
            enabled=bool(getattr(settings, "context_compression_enabled", False)),
            trigger_tokens=trigger_tokens,
            target_tokens=target_tokens,
            keep_recent=_read_int("context_compression_keep_recent", DEFAULT_KEEP_RECENT),
            hydration_enabled=bool(
                getattr(settings, "context_ledger_hydration_enabled", True)
            ),
        ).clamped()

    def clamped(self) -> "CompressionConfig":
        """钳制到合法区间（幂等）。"""
        trigger = self.trigger_tokens
        if not (MIN_TRIGGER_TOKENS <= trigger <= MAX_TRIGGER_TOKENS):
            trigger = DEFAULT_TRIGGER_TOKENS

        target = self.target_tokens
        if target < MIN_TARGET_TOKENS or target >= trigger:
            # 目标至少比触发低 1 token；不能用默认值直接压过 trigger 时按 trigger 收敛。
            target = max(MIN_TARGET_TOKENS, min(trigger - 1, DEFAULT_TARGET_TOKENS))

        keep = self.keep_recent
        if keep < 0 or keep > MAX_KEEP_RECENT:
            keep = DEFAULT_KEEP_RECENT

        return replace(self, trigger_tokens=trigger, target_tokens=target, keep_recent=keep)


@dataclass(frozen=True)
class CompressionStats:
    """压缩统计（只含条数/字符数/策略名；**不得**扩展出任何正文/参数/密钥字段）。"""

    before_chars: int
    after_chars: int
    dropped_messages: int
    strategy: str = STRATEGY_NAME
    #: CLC-R1：逐条省略计量（kind/tool/ledger_ref/omitted_chars/retained_chars）。
    #: 只含计数与引用；不进入 ``to_event_payload``（事件口径保持 4 键）。
    omissions: tuple[dict[str, Any], ...] = ()
    #: 真实 tokenizer 计量的压缩前后 token 数（用于日志/诊断；事件口径保持 4 键）。
    before_tokens: int = 0
    after_tokens: int = 0

    def to_event_payload(self) -> dict[str, Any]:
        """``context_compacted`` 的 canonical payload（固定 4 个短字段）。"""
        return {
            "before_chars": int(self.before_chars),
            "after_chars": int(self.after_chars),
            "dropped_messages": int(self.dropped_messages),
            "strategy": str(self.strategy),
        }


@dataclass(frozen=True)
class CompressionResult:
    """压缩结果；``stats is None`` 表示未压缩（``messages`` 仍是原对象）。"""

    messages: list[Any]
    stats: Optional[CompressionStats] = None

    @property
    def applied(self) -> bool:
        return self.stats is not None


# ---------------------------------------------------------------------------
# 消息访问（duck typing：LangChain BaseMessage 或 Mapping）
# ---------------------------------------------------------------------------


def _field(message: Any, key: str, default: Any = None) -> Any:
    if isinstance(message, Mapping):
        return message.get(key, default)
    return getattr(message, key, default)


def _plain_text(message: Any) -> Optional[str]:
    """纯字符串正文才参与压缩；结构化 content（多模态块）一律跳过。"""
    content = _field(message, "content")
    return content if isinstance(content, str) else None


def _text_size(content: Any) -> int:
    """字符数：字符串直接用 len；块列表按文本块求和；其它按 str()。"""
    if content is None:
        return 0
    if isinstance(content, str):
        return len(content)
    if isinstance(content, (list, tuple)):
        total = 0
        for part in content:
            if isinstance(part, str):
                total += len(part)
            elif isinstance(part, Mapping):
                total += len(str(part.get("text") or ""))
            else:
                total += len(str(part))
        return total
    return len(str(content))


def messages_total_chars(messages: Sequence[Any]) -> int:
    """整条上下文的字符总数（与压缩口径一致：只算 content）。"""
    return sum(_text_size(_field(message, "content")) for message in messages)


def messages_total_tokens(messages: Sequence[Any]) -> int:
    """整条上下文的真实 token 数（content + tool_calls + 每条消息结构开销）。"""
    from app.context.tokenizer import count_messages_tokens

    return count_messages_tokens(messages)


def message_role(message: Any) -> str:
    """归一角色：``system`` / ``user`` / ``assistant`` / ``tool``（未知原样返回）。"""
    raw = str(_field(message, "type") or _field(message, "role") or "").strip().lower()
    if raw in _ROLE_ALIASES:
        return _ROLE_ALIASES[raw]
    class_name = type(message).__name__.lower()
    for token, role in (
        ("system", "system"),
        ("tool", "tool"),
        ("human", "user"),
        ("user", "user"),
        ("assistant", "assistant"),
    ):
        if token in class_name:
            return role
    return raw or "unknown"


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
    """只替换 content 的副本；无法安全复制时返回 ``None``（调用方跳过该条）。"""
    if isinstance(message, Mapping):
        clone = dict(message)
        clone["content"] = content
        return clone
    copier = getattr(message, "model_copy", None)
    if callable(copier):
        try:
            return copier(update={"content": content})
        except Exception:  # noqa: BLE001 - 复制失败按“不压缩这一条”处理
            return None
    return None


# ---------------------------------------------------------------------------
# 边界与摘要
# ---------------------------------------------------------------------------


def _recent_boundary(messages: Sequence[Any], keep_recent: int) -> int:
    """返回最近窗口的起点；窗口内**出现**的工具调用会把它向前扩展到 owning AI 消息。

    这样即使 ``keep_recent`` 恰好落在一次工具调用的中间，``AIMessage(tool_calls)`` 与它的
    ``ToolMessage`` 也一起留在窗口内（配对不拆散）。
    """
    total = len(messages)
    if keep_recent <= 0:
        return total
    if total <= keep_recent:
        return 0
    start = total - keep_recent

    owners: dict[str, int] = {}
    for index, message in enumerate(messages):
        for call_id in _tool_call_ids(message):
            owners.setdefault(call_id, index)

    while start > 0:
        moved = start
        for index in range(start, total):
            message = messages[index]
            candidates = list(_tool_call_ids(message))
            call_id = _tool_call_id(message)
            if call_id:
                candidates.append(call_id)
            for item in candidates:
                owner = owners.get(item)
                if owner is not None and owner < moved:
                    moved = owner
        if moved == start:
            break
        start = moved
    return start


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


def _ledger_refs(text: str, limit: int = _MAX_LEDGER_REFS_IN_STUB) -> list[int]:
    """按出现顺序提取账本行 id（去重、最多 ``limit`` 个）。"""
    refs: list[int] = []
    for match in _LEDGER_REF_RE.finditer(text or ""):
        result_id = int(match.group(1))
        if result_id > 0 and result_id not in refs:
            refs.append(result_id)
        if len(refs) >= limit:
            break
    return refs


def _build_stub(message: Any, role: str, text: str, *, hydration: bool = True) -> str:
    """确定性摘要行：角色 / 工具名 / 状态 / 原长度；工具结果**不保留正文**。

    CLC-R1/02 §5.3：工具结果被压缩时必须保留 ``tool_result_events#id`` 坐标（最多 3 个），
    并指引 ``tool_result_read``；没有坐标时明说「未入账、不可回溯」。
    """
    if role == "tool":
        name = str(_field(message, "name") or "unknown")
        call_id = _tool_call_id(message)
        parts = [
            f"{COMPRESSED_MARKER}工具结果 tool={name} status={_tool_status(text)}",
            f"原 {len(text):,} 字符",
        ]
        if call_id:
            parts.append(f"tool_call_id={call_id}")
        refs = _ledger_refs(text)
        if refs:
            coords = "、".join(f"tool_result_events#{ref}" for ref in refs)
            if hydration:
                parts.append(
                    f"{coords} 可用 tool_result_read 按片段读取；不要凭摘要复述。"
                )
            else:
                parts.append(f"{coords} 可按 id 查回原文；不要凭摘要复述。")
        else:
            parts.append(
                "原文未入账，不可回溯；只能重新调用该工具，且结果可能已漂移，"
                "不要凭摘要复述。"
            )
        return " ".join(parts)
    # assistant
    call_ids = _tool_call_ids(message)
    call_note = f"，含 {len(call_ids)} 个工具调用（调用记录保留）" if call_ids else ""
    return (
        f"{COMPRESSED_MARKER}assistant 历史回复（原 {len(text):,} 字符{call_note}）："
        f"{_collapse(text, HEAD_CHARS)}"
    )


# ---------------------------------------------------------------------------
# 主入口
# ---------------------------------------------------------------------------


def compress_messages(
    messages: list[Any],
    config: Optional[CompressionConfig] = None,
) -> CompressionResult:
    """模型调用前压缩更早的历史（原地替换元素，返回同一 list 对象）。

    行为：
      1. 关闭 / 空列表 / 未超 ``trigger_tokens`` → **原对象返回**，``stats=None``；
      2. 计算最近窗口起点（含工具配对扩展），只处理窗口之前的 assistant/tool 纯文本；
      3. 从最旧往最新替换，累计降到 ``target_tokens`` 以下即停（尽量少丢信息）；
      4. 一条都没替换成功（全是短行/结构化 content/system/user）→ 视为未压缩。

    绝不动：system（含记忆召回段与硬规则）、user（当前任务目标/约束）、最近 N 条。
    """
    cfg = (config or CompressionConfig()).clamped()
    if not cfg.enabled:
        # 关闭路径：零遍历、零统计，返回同一对象（调用方可直接做身份比较）。
        return CompressionResult(messages, None)
    if not messages:
        return CompressionResult(messages, None)

    before = messages_total_chars(messages)
    from app.context.tokenizer import count_messages_tokens

    before_tokens = count_messages_tokens(messages)
    if before_tokens <= cfg.trigger_tokens:
        return CompressionResult(messages, None)

    boundary = _recent_boundary(messages, cfg.keep_recent)
    total_tokens = before_tokens
    dropped = 0
    omissions: list[dict[str, Any]] = []
    for index in range(boundary):
        if total_tokens <= cfg.target_tokens:
            break
        message = messages[index]
        role = message_role(message)
        if role not in _COMPRESSIBLE_ROLES:
            continue
        text = _plain_text(message)
        if not text or text.startswith(COMPRESSED_MARKER):
            continue
        stub = _build_stub(message, role, text, hydration=cfg.hydration_enabled)
        # 按真实 token 判断是否真的变小：token 变少才替换（chars 仅作诊断统计）。
        text_tokens = count_text_tokens(text)
        stub_tokens = count_text_tokens(stub)
        if stub_tokens >= text_tokens:
            continue
        replacement = _with_content(message, stub)
        if replacement is None:
            continue
        messages[index] = replacement
        total_tokens += stub_tokens - text_tokens
        dropped += 1
        refs = _ledger_refs(text) if role == "tool" else []
        omissions.append(
            {
                "kind": "compress",
                "tool": str(_field(message, "name") or "") if role == "tool" else "",
                "ledger_ref": refs[0] if refs else None,
                "ledger_refs": refs,
                "omitted_chars": max(0, len(text) - len(stub)),
                "retained_chars": len(stub),
            }
        )

    if not dropped:
        return CompressionResult(messages, None)

    after = messages_total_chars(messages)
    stats = CompressionStats(
        before_chars=before,
        after_chars=after,
        dropped_messages=dropped,
        strategy=STRATEGY_NAME,
        omissions=tuple(omissions),
        before_tokens=before_tokens,
        after_tokens=count_messages_tokens(messages),
    )
    return CompressionResult(messages, stats)