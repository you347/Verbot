"""本文件用途：LLM/HTTP 网络重试（app/core/network_retry.py）单测。

覆盖：
1. 错误分类：429/5xx/连接失败/DNS 可重试；401/403/400/422、TLS、未知异常不重试；
2. 退避：指数增长、上限封顶、Retry-After 优先、抖动不越界；
3. 双上限：次数耗尽、总耗时耗尽、deadline 耗尽；
4. 取消：CancelledError 原样抛出；
5. on_retry 回调与成功路径。

全部为纯异步函数用例：零网络、零真实等待（策略中的延迟调小）。
"""

from __future__ import annotations

import asyncio
import socket
import ssl

import pytest

from app.core.config import settings
from app.core.network_retry import (
    NetworkRetryExhausted,
    RetryDecision,
    RetryPolicy,
    classify_exception,
    compute_delay,
    retry_async,
)


@pytest.fixture(autouse=True)
def _enable_network_retry(monkeypatch: pytest.MonkeyPatch) -> None:
    """本文件验证重试策略，覆盖 conftest 的「测试默认关闭」。"""
    monkeypatch.setattr(settings, "llm_network_retry_enabled", True)


class _Headers(dict):
    pass


class _Response:
    def __init__(self, status_code: int, headers: _Headers | None = None) -> None:
        self.status_code = status_code
        self.headers = headers or _Headers()


class _HttpError(Exception):
    def __init__(self, status_code: int, headers: _Headers | None = None) -> None:
        super().__init__(f"HTTP {status_code}")
        self.status_code = status_code
        self.response = _Response(status_code, headers)


def run(coro):
    return asyncio.run(coro)


def _policy(**overrides) -> RetryPolicy:
    base = dict(
        max_attempts=3,
        max_elapsed_seconds=2.0,
        base_delay_seconds=0.001,
        max_delay_seconds=0.01,
        jitter_ratio=0.0,
        rate_limit_attempts=2,
    )
    base.update(overrides)
    return RetryPolicy(**base)


# ---------------------------------------------------------------------------
# 分类
# ---------------------------------------------------------------------------


def test_classify_retryable_errors() -> None:
    assert classify_exception(_HttpError(429, _Headers({"retry-after": "7"}))).retry_after == 7.0
    assert classify_exception(_HttpError(429)).retry_after is None
    assert classify_exception(_HttpError(503)).retryable
    assert classify_exception(ConnectionError("reset")).retryable
    assert classify_exception(TimeoutError("timeout")).retryable
    assert classify_exception(socket.gaierror("dns")).retryable


def test_classify_permanent_errors() -> None:
    for status in (400, 401, 403, 404, 422):
        assert classify_exception(_HttpError(status)).retryable is False
    assert classify_exception(ssl.SSLError("cert")).retryable is False
    assert classify_exception(ValueError("bug")).retryable is False


def test_rate_limit_respects_retry_after() -> None:
    decision = classify_exception(_HttpError(429, _Headers({"retry-after": "12"})))
    assert decision.kind == "rate_limit"
    assert decision.retry_after == 12.0
    delay = compute_delay(3, decision, _policy(max_delay_seconds=30.0))
    assert delay == 12.0


def test_backoff_grows_and_caps() -> None:
    policy = _policy(base_delay_seconds=2.0, max_delay_seconds=30.0, jitter_ratio=0.0)
    decision = RetryDecision(True, "connection", "x")
    assert compute_delay(1, decision, policy) == 2.0
    assert compute_delay(2, decision, policy) == 4.0
    assert compute_delay(4, decision, policy) == 16.0
    assert compute_delay(9, decision, policy) == 30.0


def test_jitter_stays_within_bounds() -> None:
    policy = _policy(base_delay_seconds=10.0, max_delay_seconds=30.0, jitter_ratio=0.5)
    decision = RetryDecision(True, "connection", "x")
    for _ in range(50):
        delay = compute_delay(1, decision, policy)
        assert 5.0 <= delay <= 15.0


# ---------------------------------------------------------------------------
# 重试循环
# ---------------------------------------------------------------------------


def test_retries_then_succeeds_and_reports() -> None:
    calls = {"n": 0}
    reported: list[tuple[int, int, float]] = []

    async def operation():
        calls["n"] += 1
        if calls["n"] < 3:
            raise ConnectionError("reset")
        return "ok"

    async def on_retry(attempt, max_attempts, delay, decision):
        reported.append((attempt, max_attempts, delay))

    result = run(
        retry_async(
            operation,
            policy=_policy(),
            on_retry=on_retry,
        )
    )
    assert result == "ok"
    assert calls["n"] == 3
    assert [item[0] for item in reported] == [1, 2]


def test_attempt_exhaustion_raises_structured_error() -> None:
    async def operation():
        raise ConnectionError("reset")

    with pytest.raises(NetworkRetryExhausted) as info:
        run(retry_async(operation, policy=_policy(max_attempts=3)))
    assert info.value.reason_code == "network_unavailable"
    assert info.value.attempts == 3
    assert "网络不可用" in str(info.value)


def test_non_retryable_error_is_raised_directly() -> None:
    calls = {"n": 0}

    async def operation():
        calls["n"] += 1
        raise _HttpError(401)

    with pytest.raises(_HttpError):
        run(retry_async(operation, policy=_policy(max_attempts=5)))
    assert calls["n"] == 1


def test_total_elapsed_cap_stops_retry() -> None:
    calls = {"n": 0}

    async def operation():
        calls["n"] += 1
        raise ConnectionError("reset")

    with pytest.raises(NetworkRetryExhausted):
        run(
            retry_async(
                operation,
                policy=_policy(
                    max_attempts=10,
                    base_delay_seconds=0.05,
                    max_delay_seconds=0.05,
                    max_elapsed_seconds=0.08,
                ),
            )
        )
    # 第一次失败后等待 0.05s，第二次失败后剩余 0.03s < 0.05s → 停止
    assert calls["n"] == 2


def test_deadline_is_respected() -> None:
    import time

    async def operation():
        raise ConnectionError("reset")

    deadline = time.monotonic() + 0.01
    with pytest.raises(NetworkRetryExhausted):
        run(
            retry_async(
                operation,
                policy=_policy(
                    max_attempts=10,
                    base_delay_seconds=0.05,
                    max_delay_seconds=0.05,
                ),
                deadline_monotonic=deadline,
            )
        )


def test_cancellation_is_not_swallowed() -> None:
    async def operation():
        raise asyncio.CancelledError()

    with pytest.raises(asyncio.CancelledError):
        run(retry_async(operation, policy=_policy()))


def test_disabled_flag_skips_retry(monkeypatch: pytest.MonkeyPatch) -> None:
    calls = {"n": 0}

    async def operation():
        calls["n"] += 1
        raise ConnectionError("reset")

    monkeypatch.setattr(settings, "llm_network_retry_enabled", False)
    with pytest.raises(ConnectionError):
        run(retry_async(operation, policy=_policy(max_attempts=5)))
    assert calls["n"] == 1
