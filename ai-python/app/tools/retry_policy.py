"""本文件用途
------------
C3-R 只读工具重试策略（纯函数；不依赖 orchestrator / registry / config）：

1. ``RetryClassification``：四类错误分类（可重试瞬态 / 不可重试 / 结果未知 / 已提交）；
2. ``ToolRetrySpec``：工具重试策略字段（与 ``registry.ToolSpec`` 解耦的纯数据快照）；
3. ``default_retry_spec``：按工具名给安全默认——只读工具 transient，
   exec / delegate / MCP / 未知工具 never；
4. ``classify_error`` / ``classify_http_status``：异常/状态码 → 分类，
   含 ``Retry-After`` 解析；
5. ``compute_backoff_delay``：full jitter 退避；``parse_retry_after`` 遵守服务端提示；
6. ``plan_retry``：重试前通过回调检查取消 / 授权 / 预算（fail-closed）。

依据
----
- ``doc/电子规划/ag/cards/C3-R-RETRY-POLICY.md``
- ``doc/电子规划/ag/design/Agent-Harness-执行面设计.md`` §7.3/§7.4/§7.5
- ``doc/电子规划/ag/design/R-Batch3C-规划.md`` §2（C2：未知结果绝不重试）

边界
----
- 本模块不 sleep、不执行工具、不读写配置或业务状态；执行循环接线由 C3-P2 完成；
- 取消 / 授权（Mandate/stop）/ 预算（token/max turns）通过回调注入；
  回调抛异常按「不可重试」处理，避免门禁故障被重试绕过；
- 只读判定是安全默认：未知工具一律 ``never``，宁可不重试也不重放副作用。
"""

from __future__ import annotations

import asyncio
import errno
import math
import random
import socket
from dataclasses import dataclass
from datetime import datetime, timezone
from email.utils import parsedate_to_datetime
from enum import Enum
from typing import Any, Callable, Mapping, Optional, Union

__all__ = [
    "DEFAULT_BASE_DELAY_MS",
    "DEFAULT_MAX_ATTEMPTS",
    "DEFAULT_MAX_DELAY_MS",
    "DEFAULT_OUTPUT_LIMIT_BYTES",
    "ErrorClassification",
    "MCP_TOOL_PREFIX",
    "READ_ONLY_TOOLS",
    "RetryClassification",
    "RetryDecision",
    "RetryGates",
    "RetryMode",
    "SideEffect",
    "ToolRetrySpec",
    "classify_error",
    "classify_http_status",
    "compute_backoff_delay",
    "default_retry_spec",
    "parse_retry_after",
    "plan_retry",
    "retry_after_from_headers",
]

#: 设计 §7.5 默认：1 秒起步、30 秒封顶、最多 3 次 attempt。
DEFAULT_MAX_ATTEMPTS = 3
DEFAULT_BASE_DELAY_MS = 1000
DEFAULT_MAX_DELAY_MS = 30000
#: 结果上限默认 1 MiB（0 = 不限）；C3-P2 可按工具覆盖。
DEFAULT_OUTPUT_LIMIT_BYTES = 1024 * 1024

MCP_TOOL_PREFIX = "mcp__"

#: 只读工具（side_effect=none）：允许瞬态错误按策略重试。
#: 清单与 ``registry._BUILTIN_TOOLS`` 中的只读项及 ``context.DEFAULT_TOOL_TIMEOUTS`` 对齐。
READ_ONLY_TOOLS: frozenset[str] = frozenset(
    {
        "file_search",
        "file_read",
        "grep",
        "code_search",
        "office_read",
        "system_monitor",
        "web_search",
        "web_scrape",  # 静态抓取（无登录/提交副作用）
        "kwey_search",
        "kwey_read",
        "daymind_query_schedule",
        "daymind_due_reminders",
    }
)

#: exec 工具：可能已执行 / 可能产生副作用，默认绝不自动重试。
_EXEC_TOOLS: frozenset[str] = frozenset({"code_exec", "shell_exec"})

#: 写工具：默认 never（仅显式幂等覆盖才允许重试）。
_WRITE_TOOLS: frozenset[str] = frozenset(
    {
        "file_write",
        "file_edit",
        "apply_patch",
        "office_docx_write",
        "office_xlsx_write",
        "kwey_write",
        "kwey_create",
        "kwey_append",
        "daymind_create_task",
        "daymind_update_task",
        "daymind_delete_task",
        "daymind_create_habit",
        "daymind_check_habit",
    }
)

#: 这些 HTTP 状态按「请求未被处理」视为瞬态（4xx 其余一律不可重试）。
_TRANSIENT_HTTP_STATUSES: frozenset[int] = frozenset({408, 425, 429, 500, 502, 503, 504})

#: 明确「连接未建立 → 未执行」的异常类名（httpx/httpcore/aiohttp 兼容，避免硬依赖）。
_TRANSIENT_CONNECTION_NAMES: frozenset[str] = frozenset(
    {
        "ConnectError",
        "ConnectTimeout",
        "NewConnectionError",
        "ClientConnectorError",
        "ClientConnectorDNSError",
    }
)

#: 连接已建立后中断：可能已执行，按结果未知处理。
_UNKNOWN_CONNECTION_NAMES: frozenset[str] = frozenset(
    {
        "ReadTimeout",
        "WriteTimeout",
        "PoolTimeout",
        "ReadError",
        "WriteError",
        "RemoteProtocolError",
        "ProtocolError",
    }
)

#: 明确「没连上」的 errno（常见于 ConnectionRefusedError 之外的 OSError）。
_TRANSIENT_ERRNOS: frozenset[int] = frozenset(
    value
    for value in (
        getattr(errno, "ECONNREFUSED", None),
        getattr(errno, "EHOSTUNREACH", None),
        getattr(errno, "ENETUNREACH", None),
        getattr(errno, "ENETDOWN", None),
    )
    if isinstance(value, int)
)

#: 参数 / 权限 / 路径 / 用户拒绝类异常：立即失败并回灌模型（设计 §7.4）。
_NON_RETRYABLE_EXCEPTIONS: tuple[type[BaseException], ...] = (
    ValueError,
    TypeError,
    KeyError,
    IndexError,
    PermissionError,
    FileNotFoundError,
    FileExistsError,
    IsADirectoryError,
    NotADirectoryError,
    UnicodeError,
    AssertionError,
    NotImplementedError,
)


class RetryClassification(str, Enum):
    """错误分类（值对齐设计 §7.4 的账本 ``error_class`` 命名）。"""

    RETRYABLE_TRANSIENT = "RetryableTransient"
    NON_RETRYABLE = "NonRetryable"
    OUTCOME_UNKNOWN = "OutcomeUnknown"
    SIDE_EFFECT_COMMITTED = "SideEffectCommitted"


class RetryMode(str, Enum):
    """工具重试模式（设计 §7.3）。"""

    NEVER = "never"
    TRANSIENT = "transient"
    IDEMPOTENT = "idempotent"


class SideEffect(str, Enum):
    """工具副作用等级（设计 §7.3）。"""

    NONE = "none"
    IDEMPOTENT = "idempotent"
    UNKNOWN = "unknown"


def _coerce_enum(enum_type: Any, value: Any, field_name: str) -> Any:
    if isinstance(value, enum_type):
        return value
    try:
        return enum_type(str(value))
    except ValueError as exc:
        raise ValueError(f"{field_name} 非法：{value!r}") from exc


def _require_int(name: str, value: Any, minimum: int) -> int:
    if isinstance(value, bool) or not isinstance(value, int):
        raise ValueError(f"{name} 必须是整数：{value!r}")
    if value < minimum:
        raise ValueError(f"{name} 不能小于 {minimum}：{value!r}")
    return value


@dataclass(frozen=True)
class ToolRetrySpec:
    """单个工具的重试策略快照（纯数据，可测试、可序列化）。

    Args:
        retry_mode: ``never`` / ``transient`` / ``idempotent``。
        max_attempts: 总 attempt 上限（含首次），默认 3。
        base_delay_ms: full jitter 基准延迟（毫秒），默认 1000。
        max_delay_ms: 单次退避上限（毫秒），默认 30000；``Retry-After`` 也受此封顶。
        side_effect: ``none`` / ``idempotent`` / ``unknown``。
        supports_background: 工具是否支持后台执行（exec 为 True）。
        output_limit_bytes: 结果上限（字节，0 = 不限），默认 1 MiB。
    """

    retry_mode: Union[RetryMode, str] = RetryMode.NEVER
    max_attempts: int = DEFAULT_MAX_ATTEMPTS
    base_delay_ms: int = DEFAULT_BASE_DELAY_MS
    max_delay_ms: int = DEFAULT_MAX_DELAY_MS
    side_effect: Union[SideEffect, str] = SideEffect.UNKNOWN
    supports_background: bool = False
    output_limit_bytes: int = DEFAULT_OUTPUT_LIMIT_BYTES

    def __post_init__(self) -> None:
        object.__setattr__(
            self, "retry_mode", _coerce_enum(RetryMode, self.retry_mode, "retry_mode")
        )
        object.__setattr__(
            self, "side_effect", _coerce_enum(SideEffect, self.side_effect, "side_effect")
        )
        _require_int("max_attempts", self.max_attempts, 1)
        _require_int("base_delay_ms", self.base_delay_ms, 0)
        _require_int("max_delay_ms", self.max_delay_ms, 0)
        _require_int("output_limit_bytes", self.output_limit_bytes, 0)
        if self.max_delay_ms < self.base_delay_ms:
            raise ValueError(
                f"max_delay_ms({self.max_delay_ms}) 不能小于 base_delay_ms({self.base_delay_ms})"
            )
        if not isinstance(self.supports_background, bool):
            raise ValueError(f"supports_background 必须是布尔值：{self.supports_background!r}")


def default_retry_spec(tool_name: str) -> ToolRetrySpec:
    """按工具名返回安全默认策略（纯函数）。

    - 只读工具：``transient`` + ``side_effect=none``，最多 3 次 attempt；
    - exec / delegate / 写工具 / MCP（``mcp__*``）/ 未登记工具：``never`` +
      ``side_effect=unknown``（未知结果绝不自动重试）；
    - 写工具如需重试，必须由调用方显式构造 ``retry_mode=idempotent`` 且
      ``side_effect=idempotent`` 的 spec（见卡面「除显式幂等」）。
    """
    name = str(tool_name or "").strip()
    if name in READ_ONLY_TOOLS:
        return ToolRetrySpec(retry_mode=RetryMode.TRANSIENT, side_effect=SideEffect.NONE)
    if name in _EXEC_TOOLS:
        return ToolRetrySpec(
            retry_mode=RetryMode.NEVER,
            side_effect=SideEffect.UNKNOWN,
            supports_background=True,
        )
    if name == "delegate":
        return ToolRetrySpec(retry_mode=RetryMode.NEVER, side_effect=SideEffect.UNKNOWN)
    if name.startswith(MCP_TOOL_PREFIX):
        # MCP 工具无法从名字判断读写；安全默认全部 never（写操作必 never）。
        return ToolRetrySpec(retry_mode=RetryMode.NEVER, side_effect=SideEffect.UNKNOWN)
    if name in _WRITE_TOOLS:
        return ToolRetrySpec(retry_mode=RetryMode.NEVER, side_effect=SideEffect.UNKNOWN)
    # 未登记工具：不重试。
    return ToolRetrySpec(retry_mode=RetryMode.NEVER, side_effect=SideEffect.UNKNOWN)


@dataclass(frozen=True)
class ErrorClassification:
    """一次错误的分类结果（可直接写入账本 ``error_class`` 字段）。"""

    classification: RetryClassification
    reason: str
    status_code: Optional[int] = None
    retry_after_ms: Optional[int] = None


def parse_retry_after(
    value: Any, *, now: Optional[datetime] = None
) -> Optional[int]:
    """解析 ``Retry-After``（秒数或 HTTP-date）→ 毫秒；非法返回 ``None``。

    - 秒数允许小数（兼容部分网关），负数按 0 处理；
    - HTTP-date 按 ``now``（默认当前 UTC 时间）换算，过期按 0 处理；
    - 纯函数：``now`` 可注入，测试不依赖真实时钟。
    """
    if value is None or isinstance(value, bool):
        return None
    if isinstance(value, (int, float)):
        seconds = float(value)
        if not math.isfinite(seconds):
            return None
        return max(0, int(seconds * 1000))

    text = str(value).strip()
    if not text:
        return None
    try:
        seconds = float(text)
    except ValueError:
        pass
    else:
        if not math.isfinite(seconds):
            return None
        return max(0, int(seconds * 1000))

    try:
        parsed = parsedate_to_datetime(text)
    except (TypeError, ValueError, OverflowError):
        return None
    if parsed is None:
        return None
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=timezone.utc)
    reference = now or datetime.now(timezone.utc)
    if reference.tzinfo is None:
        reference = reference.replace(tzinfo=timezone.utc)
    return max(0, int((parsed - reference).total_seconds() * 1000))


def retry_after_from_headers(
    headers: Optional[Mapping[str, Any]], *, now: Optional[datetime] = None
) -> Optional[int]:
    """从响应头（大小写不敏感）提取 ``Retry-After`` 毫秒数。"""
    if headers is None:
        return None
    try:
        items = headers.items()
    except AttributeError:
        return None
    value: Any = None
    for key, item in items:
        if str(key).lower() == "retry-after":
            value = item
            break
    if isinstance(value, (list, tuple)):
        value = value[0] if value else None
    return parse_retry_after(value, now=now)


def _status_from_error(error: BaseException) -> Optional[int]:
    for attr in ("status_code", "http_status"):
        value = getattr(error, attr, None)
        if isinstance(value, int) and not isinstance(value, bool):
            return value
    response = getattr(error, "response", None)
    value = getattr(response, "status_code", None)
    if isinstance(value, int) and not isinstance(value, bool):
        return value
    return None


def _headers_from_error(error: BaseException) -> Optional[Mapping[str, Any]]:
    headers = getattr(error, "headers", None)
    if headers is not None:
        return headers
    response = getattr(error, "response", None)
    headers = getattr(response, "headers", None)
    return headers


def classify_http_status(
    status_code: int, *, retry_after_ms: Optional[int] = None
) -> ErrorClassification:
    """HTTP 状态码 → 分类。

    - 2xx：``SideEffectCommitted``（把「已成功」也纳入统一分类，便于账本复用）；
    - 408/425/429/5xx（除 501/505）：``RetryableTransient``；
    - 其余 3xx/4xx/5xx：``NonRetryable``。
    """
    try:
        code = int(status_code)
    except (TypeError, ValueError) as exc:
        raise ValueError(f"status_code 非法：{status_code!r}") from exc
    if 200 <= code < 300:
        return ErrorClassification(
            RetryClassification.SIDE_EFFECT_COMMITTED,
            f"http_{code}",
            status_code=code,
            retry_after_ms=retry_after_ms,
        )
    if code in _TRANSIENT_HTTP_STATUSES:
        return ErrorClassification(
            RetryClassification.RETRYABLE_TRANSIENT,
            f"http_{code}",
            status_code=code,
            retry_after_ms=retry_after_ms,
        )
    return ErrorClassification(
        RetryClassification.NON_RETRYABLE,
        f"http_{code}",
        status_code=code,
        retry_after_ms=retry_after_ms,
    )


def classify_error(
    error: Optional[BaseException] = None,
    *,
    status_code: Optional[int] = None,
    headers: Optional[Mapping[str, Any]] = None,
    executed: Optional[bool] = None,
    timed_out: bool = False,
    cancelled: bool = False,
    side_effect_committed: bool = False,
    now: Optional[datetime] = None,
) -> ErrorClassification:
    """异常 / 状态码 → 分类（设计 §7.4 的纯函数实现）。

    Args:
        error: 捕获到的异常（可为空，此时需提供 ``status_code`` 或其它标志）。
        status_code: 显式 HTTP 状态码（优先于异常自带属性）。
        headers: 响应头（用于 ``Retry-After``）；缺省尝试从异常读取。
        executed: 工具是否可能已开始执行。``False`` = 明确未执行（超时/连接失败
            才可按瞬态处理）；``True`` = 可能已产生副作用 → ``OutcomeUnknown``；
            ``None`` = 未知，超时/连接中断按 ``OutcomeUnknown``（安全默认）。
        timed_out: 调用方已知超时（即使异常类型不是 ``TimeoutError``）。
        cancelled: 调用方已知取消（取消永不重试）。
        side_effect_committed: 已知成功/副作用已提交。
        now: 解析 HTTP-date 型 ``Retry-After`` 的参考时间（测试注入）。

    Returns:
        :class:`ErrorClassification`；无法判定时异常一律 ``OutcomeUnknown``。
    """
    error_name = type(error).__name__ if error is not None else ""
    if cancelled or isinstance(error, asyncio.CancelledError):
        return ErrorClassification(RetryClassification.NON_RETRYABLE, "cancelled")
    if side_effect_committed:
        return ErrorClassification(
            RetryClassification.SIDE_EFFECT_COMMITTED, "side_effect_committed"
        )

    if status_code is None and error is not None:
        status_code = _status_from_error(error)
    retry_after_ms = retry_after_from_headers(headers, now=now) if headers is not None else None
    if retry_after_ms is None and error is not None:
        retry_after_ms = retry_after_from_headers(_headers_from_error(error), now=now)
    if status_code is not None:
        return classify_http_status(status_code, retry_after_ms=retry_after_ms)

    # 连接未建立：即使表现为超时，也明确未执行，可按瞬态重试。
    if error is not None and (
        isinstance(error, (ConnectionRefusedError, socket.gaierror))
        or error_name in _TRANSIENT_CONNECTION_NAMES
    ):
        return ErrorClassification(
            RetryClassification.RETRYABLE_TRANSIENT,
            "connection_failed_not_executed",
            retry_after_ms=retry_after_ms,
        )

    is_timeout = timed_out or (
        error is not None and (isinstance(error, TimeoutError) or "Timeout" in error_name)
    )
    if is_timeout:
        if executed is False:
            return ErrorClassification(
                RetryClassification.RETRYABLE_TRANSIENT,
                "timeout_not_executed",
                retry_after_ms=retry_after_ms,
            )
        return ErrorClassification(
            RetryClassification.OUTCOME_UNKNOWN,
            "timeout_outcome_unknown",
            retry_after_ms=retry_after_ms,
        )

    if error is None:
        raise ValueError("classify_error 需要 error、status_code 或可判定标志之一")

    if isinstance(error, _NON_RETRYABLE_EXCEPTIONS):
        return ErrorClassification(
            RetryClassification.NON_RETRYABLE, f"exception:{error_name}"
        )

    if executed is True:
        return ErrorClassification(
            RetryClassification.OUTCOME_UNKNOWN, f"executed:{error_name}"
        )

    if isinstance(error, (ConnectionResetError, BrokenPipeError)) or (
        error_name in _UNKNOWN_CONNECTION_NAMES
    ):
        if executed is False:
            return ErrorClassification(
                RetryClassification.RETRYABLE_TRANSIENT,
                "connection_failed_not_executed",
            )
        return ErrorClassification(
            RetryClassification.OUTCOME_UNKNOWN, f"connection_lost:{error_name}"
        )

    if isinstance(error, ConnectionError) and not isinstance(
        error, (ConnectionResetError, ConnectionAbortedError, BrokenPipeError)
    ):
        # 普通 ConnectionError（连接未建立/拒绝）按未执行处理；reset/abort 仍走未知。
        return ErrorClassification(
            RetryClassification.RETRYABLE_TRANSIENT,
            "connection_failed_not_executed",
        )

    if isinstance(error, OSError):
        error_no = getattr(error, "errno", None)
        if executed is False or error_no in _TRANSIENT_ERRNOS:
            return ErrorClassification(
                RetryClassification.RETRYABLE_TRANSIENT,
                "connection_failed_not_executed",
            )
        return ErrorClassification(
            RetryClassification.OUTCOME_UNKNOWN, f"exception:{error_name}"
        )

    # 未知异常：结果未知，绝不自动重试。
    return ErrorClassification(
        RetryClassification.OUTCOME_UNKNOWN, f"exception:{error_name}"
    )


def compute_backoff_delay(
    attempt: int,
    *,
    base_delay_ms: int = DEFAULT_BASE_DELAY_MS,
    max_delay_ms: int = DEFAULT_MAX_DELAY_MS,
    rng: Optional[Callable[[], float]] = None,
) -> int:
    """full jitter 退避：``uniform(0, min(max_delay, base * 2^(attempt-1)))``。

    Args:
        attempt: 已失败的 attempt 序号（1 起）；第 1 次失败后上限 = base。
        base_delay_ms / max_delay_ms: 基准与封顶（毫秒）。
        rng: 返回 ``[0, 1)`` 的随机源；测试可注入确定性函数。

    Returns:
        延迟毫秒（下限 0，上限受 ``max_delay_ms`` 约束）。
    """
    attempt = _require_int("attempt", attempt, 1)
    base_delay_ms = _require_int("base_delay_ms", base_delay_ms, 0)
    max_delay_ms = _require_int("max_delay_ms", max_delay_ms, 0)
    # 指数封顶，避免超大 attempt 构造巨型整数。
    exponent = min(attempt - 1, 32)
    cap = min(max_delay_ms, base_delay_ms * (2**exponent))
    source = rng or random.random
    sample = float(source())
    if not math.isfinite(sample):
        sample = 0.0
    sample = min(1.0, max(0.0, sample))
    return max(0, min(cap, int(sample * cap)))


@dataclass(frozen=True)
class RetryGates:
    """重试前的门禁回调（全部可选）。

    - ``is_cancelled``：返回 True 表示已取消（拒绝重试）；
    - ``is_authorized`` / ``has_budget``：返回 True 表示允许（False 拒绝）。

    回调由 C3-P2 注入（``CancelledError`` / stop / Mandate / token budget / max turns），
    本模块不依赖 orchestrator。回调抛异常按不可重试处理（fail-closed）。
    """

    is_cancelled: Optional[Callable[[], bool]] = None
    is_authorized: Optional[Callable[[], bool]] = None
    has_budget: Optional[Callable[[], bool]] = None

    def check(self) -> tuple[bool, str]:
        # is_cancelled: True = 已取消（拒绝）；is_authorized/has_budget: True = 允许。
        checks = (
            ("cancelled", self.is_cancelled, True),
            ("not_authorized", self.is_authorized, False),
            ("budget_exhausted", self.has_budget, False),
        )
        for reason, callback, deny_when_true in checks:
            if callback is None:
                continue
            try:
                value = bool(callback())
            except Exception:  # noqa: BLE001 - 门禁故障必须 fail-closed
                return False, f"gate_error:{reason}"
            if value == deny_when_true:
                return False, reason
        return True, "ok"


@dataclass(frozen=True)
class RetryDecision:
    """``plan_retry`` 的输出：是否重试、下一次 attempt 号与退避毫秒数。"""

    should_retry: bool
    reason: str
    classification: RetryClassification
    attempt: int
    next_attempt: Optional[int] = None
    delay_ms: Optional[int] = None
    #: ``full_jitter`` 或 ``retry_after``（真实延迟来源）。
    delay_source: Optional[str] = None


def _coerce_classification(value: Any) -> RetryClassification:
    if isinstance(value, RetryClassification):
        return value
    if isinstance(value, ErrorClassification):
        return value.classification
    aliases = {
        "retryable_transient": RetryClassification.RETRYABLE_TRANSIENT,
        "non_retryable": RetryClassification.NON_RETRYABLE,
        "outcome_unknown": RetryClassification.OUTCOME_UNKNOWN,
        "side_effect_committed": RetryClassification.SIDE_EFFECT_COMMITTED,
    }
    text = str(value)
    if text in aliases:
        return aliases[text]
    return _coerce_enum(RetryClassification, value, "classification")


def plan_retry(
    spec: ToolRetrySpec,
    attempt: int,
    classification: Union[RetryClassification, ErrorClassification, str],
    *,
    retry_after_ms: Optional[int] = None,
    gates: Optional[RetryGates] = None,
    rng: Optional[Callable[[], float]] = None,
) -> RetryDecision:
    """决定一次失败后是否重试，并计算退避（纯函数，不 sleep）。

    顺序：分类 → 模式/副作用 → attempt 上限 → 取消/授权/预算门 → 延迟。
    只有 ``RetryableTransient`` 且策略允许时才可能返回 ``should_retry=True``。
    """
    attempt = _require_int("attempt", attempt, 1)
    error_class = _coerce_classification(classification)
    if isinstance(classification, ErrorClassification) and retry_after_ms is None:
        retry_after_ms = classification.retry_after_ms

    def _deny(reason: str) -> RetryDecision:
        return RetryDecision(
            should_retry=False,
            reason=reason,
            classification=error_class,
            attempt=attempt,
        )

    if error_class is not RetryClassification.RETRYABLE_TRANSIENT:
        return _deny(f"classification:{error_class.value}")
    if spec.retry_mode is RetryMode.NEVER:
        return _deny("retry_mode_never")
    if spec.side_effect is SideEffect.UNKNOWN:
        return _deny("side_effect_unknown")
    if spec.retry_mode is RetryMode.TRANSIENT and spec.side_effect is not SideEffect.NONE:
        # C2：transient 只对纯只读工具开启；幂等工具应显式使用 idempotent 模式。
        return _deny("side_effect_not_none")
    if attempt >= spec.max_attempts:
        return _deny("max_attempts_exhausted")
    if gates is not None:
        allowed, reason = gates.check()
        if not allowed:
            return _deny(reason)

    if retry_after_ms is not None:
        delay_ms = min(max(int(retry_after_ms), 0), spec.max_delay_ms)
        delay_source = "retry_after"
    else:
        delay_ms = compute_backoff_delay(
            attempt,
            base_delay_ms=spec.base_delay_ms,
            max_delay_ms=spec.max_delay_ms,
            rng=rng,
        )
        delay_source = "full_jitter"
    return RetryDecision(
        should_retry=True,
        reason="retry",
        classification=error_class,
        attempt=attempt,
        next_attempt=attempt + 1,
        delay_ms=delay_ms,
        delay_source=delay_source,
    )