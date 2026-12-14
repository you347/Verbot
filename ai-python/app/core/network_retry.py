"""LLM/HTTP 网络重试（2026-12-13）。

目标：把「网络类失败」从任务失败里拆出来，按错误类型做有界重试，
避免固定间隔死等，也避免把权限/参数错误重试成刷屏。

口径（用户确认的策略）：
  1. 只重试传输层/上游瞬态错误：连接失败、超时、DNS、429、5xx；
     401/403/400/404/422、TLS/代理、未知异常一律不重试。
  2. 指数退避 + 抖动：2s → 4s → 8s → 16s → 30s（上限），
     429 优先尊重 ``Retry-After``。
  3. 双上限：单次操作最多 ``max_attempts`` 次，且总耗时不超过
     ``max_elapsed_seconds``；调用方还可以传 ``deadline``（monotonic）进一步收紧。
  4. 可取消：``asyncio.CancelledError`` 原样抛出，不吞掉用户停止。
  5. 可观测：每次重试通过 ``on_retry`` 回调上报（编排器用它发 task_progress）。
  6. 只包 LLM/HTTP 调用，不包工具执行；写/exec/delegate/MCP 仍不自动重试。

说明：``ChatOpenAI`` 的 SDK 级 ``max_retries`` 已设为 0，避免和本模块叠加。
"""

from __future__ import annotations

import asyncio
import errno
import logging
import random
import socket
import ssl
import time
from dataclasses import dataclass
from email.utils import parsedate_to_datetime
from typing import Any, Awaitable, Callable, Optional

from app.core.config import settings

logger = logging.getLogger(__name__)

# ---------------------------------------------------------------------------
# 错误分类
# ---------------------------------------------------------------------------

RETRY_KIND_CONNECTION = "connection"
RETRY_KIND_RATE_LIMIT = "rate_limit"
RETRY_KIND_SERVER = "server"
RETRY_KIND_NONE = "none"

#: 明确可重试的 HTTP 状态码（429 单独处理）
_RETRYABLE_STATUS = frozenset({408, 425, 500, 502, 503, 504})
#: 明确不可重试的状态码（参数/权限/资源不存在）
_PERMANENT_STATUS = frozenset({400, 401, 403, 404, 405, 409, 422})


@dataclass(frozen=True)
class RetryDecision:
    """一次异常的处置结论。"""

    retryable: bool
    kind: str
    reason: str
    retry_after: Optional[float] = None


def _status_code(exc: BaseException) -> Optional[int]:
    for attr in ("status_code", "http_status"):
        value = getattr(exc, attr, None)
        if isinstance(value, int):
            return value
    response = getattr(exc, "response", None)
    value = getattr(response, "status_code", None)
    return value if isinstance(value, int) else None


def _retry_after_seconds(exc: BaseException) -> Optional[float]:
    response = getattr(exc, "response", None)
    headers = getattr(response, "headers", None)
    if not headers:
        return None
    try:
        raw = headers.get("retry-after")
    except Exception:  # noqa: BLE001 - 非标准 headers 容器
        return None
    if not raw:
        return None
    text = str(raw).strip()
    try:
        return max(0.0, float(text))
    except ValueError:
        pass
    try:
        target = parsedate_to_datetime(text)
        if target is None:
            return None
        return max(0.0, target.timestamp() - time.time())
    except (TypeError, ValueError, OverflowError):
        return None


def classify_exception(exc: BaseException) -> RetryDecision:
    """把异常归一成「是否重试 + 类型 + 原因」。

    只做保守判断：拿不准的一律不重试（避免把代码 bug 当成网络问题）。
    """
    status = _status_code(exc)
    if status == 429:
        return RetryDecision(
            True, RETRY_KIND_RATE_LIMIT, "上游限流（429）", _retry_after_seconds(exc)
        )
    if status in _RETRYABLE_STATUS:
        return RetryDecision(True, RETRY_KIND_SERVER, f"上游服务异常（HTTP {status}）")
    if status in _PERMANENT_STATUS:
        return RetryDecision(False, RETRY_KIND_NONE, f"不可重试的 HTTP 状态（{status}）")
    if status is not None and 400 <= status < 500:
        return RetryDecision(False, RETRY_KIND_NONE, f"客户端错误（HTTP {status}）")

    # TLS / 代理 / 协议不支持：修配置或换网络，重试无意义。
    try:
        import httpx  # 延迟导入：测试环境可能未安装

        if isinstance(exc, (httpx.ProxyError, httpx.UnsupportedProtocol)):
            return RetryDecision(False, RETRY_KIND_NONE, "代理/协议配置错误")
        if isinstance(exc, ssl.SSLError):
            return RetryDecision(False, RETRY_KIND_NONE, "TLS 证书错误")
        if isinstance(
            exc,
            (
                httpx.ConnectError,
                httpx.ConnectTimeout,
                httpx.ReadTimeout,
                httpx.WriteTimeout,
                httpx.PoolTimeout,
                httpx.RemoteProtocolError,
                httpx.NetworkError,
            ),
        ):
            return RetryDecision(True, RETRY_KIND_CONNECTION, f"网络连接失败（{type(exc).__name__}）")
    except ImportError:
        pass

    if isinstance(exc, socket.gaierror):
        return RetryDecision(True, RETRY_KIND_CONNECTION, "DNS 解析失败")
    if isinstance(exc, ssl.SSLError):
        return RetryDecision(False, RETRY_KIND_NONE, "TLS 证书错误")
    if isinstance(exc, (ConnectionError, TimeoutError)):
        return RetryDecision(True, RETRY_KIND_CONNECTION, f"网络连接失败（{type(exc).__name__}）")
    if isinstance(exc, OSError):
        # 其余 OSError（磁盘、参数等）默认不重试；仅明确的网络 errno 才重试。
        retry_errnos = {
            getattr(errno, name)
            for name in (
                "ECONNREFUSED",
                "ECONNRESET",
                "ETIMEDOUT",
                "EHOSTUNREACH",
                "ENETUNREACH",
                "ENETDOWN",
                "EPIPE",
            )
            if hasattr(errno, name)
        }
        if getattr(exc, "errno", None) in retry_errnos:
            return RetryDecision(True, RETRY_KIND_CONNECTION, f"网络连接失败（{exc}）")
        return RetryDecision(False, RETRY_KIND_NONE, f"非网络 OSError（{type(exc).__name__}）")

    name = type(exc).__name__
    if name in {"APIConnectionError", "APITimeoutError"}:
        return RetryDecision(True, RETRY_KIND_CONNECTION, f"上游连接失败（{name}）")
    if name == "RateLimitError":
        return RetryDecision(
            True, RETRY_KIND_RATE_LIMIT, "上游限流（RateLimitError）", _retry_after_seconds(exc)
        )
    if name in {"InternalServerError", "ServiceUnavailableError"}:
        return RetryDecision(True, RETRY_KIND_SERVER, f"上游服务异常（{name}）")

    return RetryDecision(False, RETRY_KIND_NONE, f"未知异常，不自动重试（{name}）")


# ---------------------------------------------------------------------------
# 退避与重试
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class RetryPolicy:
    """重试上限。默认值来自 settings，可在调用点覆盖（测试用）。"""

    max_attempts: int = 10
    max_elapsed_seconds: float = 300.0
    base_delay_seconds: float = 2.0
    max_delay_seconds: float = 30.0
    jitter_ratio: float = 0.3
    rate_limit_attempts: int = 5

    @classmethod
    def from_settings(cls) -> "RetryPolicy":
        return cls(
            max_attempts=max(1, int(getattr(settings, "llm_retry_max_attempts", 10))),
            max_elapsed_seconds=max(
                1.0, float(getattr(settings, "llm_retry_max_elapsed_seconds", 300.0))
            ),
            base_delay_seconds=max(
                0.0, float(getattr(settings, "llm_retry_base_delay_seconds", 2.0))
            ),
            max_delay_seconds=max(
                1.0, float(getattr(settings, "llm_retry_max_delay_seconds", 30.0))
            ),
            jitter_ratio=min(
                1.0, max(0.0, float(getattr(settings, "llm_retry_jitter_ratio", 0.3)))
            ),
            rate_limit_attempts=max(
                1, int(getattr(settings, "llm_retry_rate_limit_attempts", 5))
            ),
        )


def compute_delay(attempt: int, decision: RetryDecision, policy: RetryPolicy) -> float:
    """计算下一次重试前的等待秒数（attempt 从 1 开始，表示第 1 次失败后的等待）。"""
    if decision.retry_after is not None:
        base = min(policy.max_delay_seconds, max(0.0, decision.retry_after))
        # Retry-After 不再加抖动：上游明确要求的时间要尊重。
        return base
    base = min(
        policy.max_delay_seconds,
        policy.base_delay_seconds * (2 ** max(0, attempt - 1)),
    )
    jitter = base * policy.jitter_ratio
    return max(0.0, base - jitter + random.uniform(0.0, jitter * 2))


class NetworkRetryExhausted(RuntimeError):
    """重试次数/总时长耗尽。``reason_code`` 供上层落结构化停止原因。"""

    reason_code = "network_unavailable"

    def __init__(
        self,
        message: str,
        *,
        attempts: int,
        elapsed_seconds: float,
        last_error: Optional[BaseException] = None,
    ) -> None:
        super().__init__(message)
        self.attempts = attempts
        self.elapsed_seconds = elapsed_seconds
        self.last_error = last_error


RetryCallback = Callable[[int, int, float, RetryDecision], Awaitable[None] | None]


async def retry_async(
    operation: Callable[[], Awaitable[Any]],
    *,
    operation_name: str = "LLM 调用",
    policy: Optional[RetryPolicy] = None,
    deadline_monotonic: Optional[float] = None,
    on_retry: Optional[RetryCallback] = None,
) -> Any:
    """执行一次网络操作；按策略重试，耗尽后抛 ``NetworkRetryExhausted``。"""
    if not bool(getattr(settings, "llm_network_retry_enabled", True)):
        return await operation()

    active_policy = policy or RetryPolicy.from_settings()
    started = time.monotonic()
    attempts = 0
    while True:
        attempts += 1
        try:
            return await operation()
        except asyncio.CancelledError:
            raise
        except Exception as exc:  # noqa: BLE001 - 分类后决定是否重试
            decision = classify_exception(exc)
            if not decision.retryable:
                raise

            max_attempts = (
                active_policy.rate_limit_attempts
                if decision.kind == RETRY_KIND_RATE_LIMIT
                else active_policy.max_attempts
            )
            elapsed = time.monotonic() - started
            remaining = active_policy.max_elapsed_seconds - elapsed
            if deadline_monotonic is not None:
                remaining = min(remaining, deadline_monotonic - time.monotonic())
            if attempts >= max_attempts or remaining <= 0:
                raise NetworkRetryExhausted(
                    f"{operation_name}网络不可用：已尝试 {attempts} 次"
                    f"（约 {elapsed:.0f} 秒），最后一次错误：{decision.reason}",
                    attempts=attempts,
                    elapsed_seconds=elapsed,
                    last_error=exc,
                ) from exc

            delay = compute_delay(attempts, decision, active_policy)
            if delay >= remaining:
                raise NetworkRetryExhausted(
                    f"{operation_name}网络不可用：重试等待 {delay:.0f} 秒将超过剩余时限"
                    f"（已尝试 {attempts} 次，约 {elapsed:.0f} 秒），最后一次错误：{decision.reason}",
                    attempts=attempts,
                    elapsed_seconds=elapsed,
                    last_error=exc,
                ) from exc

            if on_retry is not None:
                # 上报失败不得影响重试主流程（进度事件是 best-effort）。
                try:
                    maybe = on_retry(attempts, max_attempts, delay, decision)
                    if asyncio.iscoroutine(maybe):
                        await maybe
                except Exception as callback_exc:  # noqa: BLE001
                    logger.warning("网络重试进度上报失败：%s", type(callback_exc).__name__)
            await asyncio.sleep(delay)


async def ainvoke_with_retry(
    runnable: Any,
    input_: Any,
    *,
    operation_name: str = "LLM 调用",
    policy: Optional[RetryPolicy] = None,
    deadline_monotonic: Optional[float] = None,
    on_retry: Optional[RetryCallback] = None,
) -> Any:
    """``runnable.ainvoke(input_)`` 的网络重试包装（LangChain 模型/结构化输出通用）。"""

    async def _call() -> Any:
        return await runnable.ainvoke(input_)

    return await retry_async(
        _call,
        operation_name=operation_name,
        policy=policy,
        deadline_monotonic=deadline_monotonic,
        on_retry=on_retry,
    )
