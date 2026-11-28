"""C3-R 只读工具重试策略单测（纯函数，无 IO / 无 orchestrator 依赖）。

覆盖卡面要求：分类表、工具默认（只读 transient；exec/delegate/MCP 写 never；
unknown 不重试）、attempt 上限、full jitter 范围、Retry-After、取消/授权/预算回调。
"""

from __future__ import annotations

import asyncio
import errno
import socket
import sys
from dataclasses import replace
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest

AI_PYTHON_DIR = Path(__file__).resolve().parents[1]
if str(AI_PYTHON_DIR) not in sys.path:
    sys.path.insert(0, str(AI_PYTHON_DIR))

from app.tools.retry_policy import (  # noqa: E402
    DEFAULT_BASE_DELAY_MS,
    DEFAULT_MAX_ATTEMPTS,
    DEFAULT_MAX_DELAY_MS,
    DEFAULT_OUTPUT_LIMIT_BYTES,
    READ_ONLY_TOOLS,
    ErrorClassification,
    RetryClassification,
    RetryDecision,
    RetryGates,
    RetryMode,
    SideEffect,
    ToolRetrySpec,
    classify_error,
    classify_http_status,
    compute_backoff_delay,
    default_retry_spec,
    parse_retry_after,
    plan_retry,
    retry_after_from_headers,
)

TRANSIENT = RetryClassification.RETRYABLE_TRANSIENT
NON_RETRYABLE = RetryClassification.NON_RETRYABLE
UNKNOWN = RetryClassification.OUTCOME_UNKNOWN
COMMITTED = RetryClassification.SIDE_EFFECT_COMMITTED


def _spec(**overrides: object) -> ToolRetrySpec:
    base = ToolRetrySpec(
        retry_mode=RetryMode.TRANSIENT,
        side_effect=SideEffect.NONE,
    )
    return replace(base, **overrides) if overrides else base


class _FakeResponse:
    def __init__(self, status_code: int, headers: dict[str, str] | None = None) -> None:
        self.status_code = status_code
        self.headers = headers or {}


class _FakeHttpError(Exception):
    def __init__(self, status_code: int, headers: dict[str, str] | None = None) -> None:
        super().__init__(f"http {status_code}")
        self.response = _FakeResponse(status_code, headers)


class ConnectError(Exception):
    """模拟 httpx.ConnectError（按类名识别，避免测试硬依赖 httpx）。"""


class ConnectTimeout(Exception):
    """模拟 httpx.ConnectTimeout（连接未建立）。"""


class ReadTimeout(Exception):
    """模拟 httpx.ReadTimeout（请求可能已到达）。"""


# ---------------------------------------------------------------------------
# 分类
# ---------------------------------------------------------------------------
@pytest.mark.parametrize("status_code", [408, 425, 429, 500, 502, 503, 504])
def test_transient_http_statuses(status_code: int) -> None:
    result = classify_http_status(status_code)
    assert result.classification is TRANSIENT
    assert result.reason == f"http_{status_code}"
    assert result.status_code == status_code


@pytest.mark.parametrize("status_code", [301, 302, 400, 401, 403, 404, 409, 422, 501, 505])
def test_non_retryable_http_statuses(status_code: int) -> None:
    result = classify_http_status(status_code)
    assert result.classification is NON_RETRYABLE
    assert result.status_code == status_code


@pytest.mark.parametrize("status_code", [200, 201, 204])
def test_success_is_side_effect_committed(status_code: int) -> None:
    assert classify_http_status(status_code).classification is COMMITTED


def test_classify_error_reads_status_and_headers_from_exception() -> None:
    result = classify_error(_FakeHttpError(503, {"Retry-After": "3"}))
    assert result.classification is TRANSIENT
    assert result.status_code == 503
    assert result.retry_after_ms == 3000


def test_classify_error_reads_http_status_attribute() -> None:
    class ApiLikeError(Exception):
        http_status = 403

    result = classify_error(ApiLikeError())
    assert result.classification is NON_RETRYABLE
    assert result.status_code == 403


def test_classify_error_explicit_status_wins() -> None:
    result = classify_error(RuntimeError("boom"), status_code=429)
    assert result.classification is TRANSIENT
    assert result.reason == "http_429"


def test_classify_error_retry_after_numeric_and_list() -> None:
    result = classify_error(status_code=429, headers={"Retry-After": "2"})
    assert result.retry_after_ms == 2000
    result = classify_error(status_code=429, headers={"retry-after": ["5"]})
    assert result.retry_after_ms == 5000


def test_classify_error_requires_input() -> None:
    with pytest.raises(ValueError):
        classify_error()


def test_classify_error_timeout_not_executed_is_transient() -> None:
    result = classify_error(TimeoutError("slow"), executed=False)
    assert result.classification is TRANSIENT
    assert result.reason == "timeout_not_executed"


def test_classify_error_timeout_unknown_or_executed_is_unknown() -> None:
    assert classify_error(TimeoutError("slow")).classification is UNKNOWN
    assert classify_error(TimeoutError("slow"), executed=True).classification is UNKNOWN
    assert classify_error(timed_out=True, executed=True).classification is UNKNOWN


def test_classify_error_connect_failures_are_transient() -> None:
    assert classify_error(ConnectionRefusedError()).classification is TRANSIENT
    assert classify_error(ConnectionError("refused")).classification is TRANSIENT
    assert classify_error(socket.gaierror("dns")).classification is TRANSIENT
    assert classify_error(ConnectError()).classification is TRANSIENT
    assert classify_error(ConnectTimeout()).classification is TRANSIENT


def test_classify_error_connection_lost_is_unknown_unless_not_executed() -> None:
    assert classify_error(ConnectionResetError()).classification is UNKNOWN
    assert classify_error(ConnectionAbortedError()).classification is UNKNOWN
    assert classify_error(ReadTimeout()).classification is UNKNOWN
    assert (
        classify_error(ConnectionResetError(), executed=False).classification is TRANSIENT
    )
    assert classify_error(ReadTimeout(), executed=False).classification is TRANSIENT


def test_classify_error_generic_oserror() -> None:
    assert classify_error(OSError("network down")).classification is UNKNOWN
    assert classify_error(OSError("network down"), executed=False).classification is TRANSIENT
    refused = OSError(errno.ECONNREFUSED, "refused")
    assert classify_error(refused).classification is TRANSIENT


@pytest.mark.parametrize(
    "error",
    [
        ValueError("bad arg"),
        TypeError("bad type"),
        PermissionError("denied"),
        FileNotFoundError("missing"),
    ],
)
def test_classify_error_non_retryable_exceptions(error: Exception) -> None:
    assert classify_error(error).classification is NON_RETRYABLE


def test_classify_error_unknown_exception_is_outcome_unknown() -> None:
    assert classify_error(RuntimeError("boom")).classification is UNKNOWN


def test_classify_error_cancelled_never_retries() -> None:
    result = classify_error(asyncio.CancelledError())
    assert result.classification is NON_RETRYABLE
    assert result.reason == "cancelled"
    assert classify_error(cancelled=True).reason == "cancelled"


def test_classify_error_side_effect_committed() -> None:
    result = classify_error(side_effect_committed=True)
    assert result.classification is COMMITTED


# ---------------------------------------------------------------------------
# Retry-After 解析
# ---------------------------------------------------------------------------
def test_parse_retry_after_numeric_values() -> None:
    assert parse_retry_after("7") == 7000
    assert parse_retry_after("1.5") == 1500
    assert parse_retry_after(3) == 3000
    assert parse_retry_after(-5) == 0
    assert parse_retry_after(" 2 ") == 2000


def test_parse_retry_after_http_date_is_deterministic_with_now() -> None:
    now = datetime(2015, 10, 21, 7, 28, 0, tzinfo=timezone.utc)
    assert parse_retry_after("Wed, 21 Oct 2015 07:28:10 GMT", now=now) == 10000
    assert parse_retry_after("Wed, 21 Oct 2015 07:27:00 GMT", now=now) == 0


def test_parse_retry_after_invalid_values() -> None:
    assert parse_retry_after(None) is None
    assert parse_retry_after(True) is None
    assert parse_retry_after("") is None
    assert parse_retry_after("soon") is None
    assert parse_retry_after("nan") is None
    assert parse_retry_after(float("inf")) is None


def test_retry_after_from_headers_case_insensitive() -> None:
    assert retry_after_from_headers({"Retry-After": "4"}) == 4000
    assert retry_after_from_headers({"retry-after": "6"}) == 6000
    assert retry_after_from_headers({"other": "1"}) is None
    assert retry_after_from_headers(None) is None


# ---------------------------------------------------------------------------
# 工具默认策略
# ---------------------------------------------------------------------------
@pytest.mark.parametrize("tool_name", sorted(READ_ONLY_TOOLS))
def test_read_only_tools_default_to_transient(tool_name: str) -> None:
    spec = default_retry_spec(tool_name)
    assert spec.retry_mode is RetryMode.TRANSIENT
    assert spec.side_effect is SideEffect.NONE
    assert spec.max_attempts == DEFAULT_MAX_ATTEMPTS == 3
    assert spec.base_delay_ms == DEFAULT_BASE_DELAY_MS == 1000
    assert spec.max_delay_ms == DEFAULT_MAX_DELAY_MS == 30000
    assert spec.output_limit_bytes == DEFAULT_OUTPUT_LIMIT_BYTES
    assert spec.supports_background is False


@pytest.mark.parametrize(
    "tool_name",
    [
        "code_exec",
        "shell_exec",
        "delegate",
        "file_write",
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
        "mcp__filesystem__write_file",
        "mcp__github__create_issue",
    ],
)
def test_exec_delegate_write_and_mcp_default_to_never(tool_name: str) -> None:
    spec = default_retry_spec(tool_name)
    assert spec.retry_mode is RetryMode.NEVER
    assert spec.side_effect is SideEffect.UNKNOWN


def test_unknown_tool_defaults_to_never() -> None:
    for name in ("", "  ", "brand_new_tool"):
        spec = default_retry_spec(name)
        assert spec.retry_mode is RetryMode.NEVER
        assert spec.side_effect is SideEffect.UNKNOWN


def test_exec_supports_background_and_read_does_not() -> None:
    assert default_retry_spec("code_exec").supports_background is True
    assert default_retry_spec("shell_exec").supports_background is True
    assert default_retry_spec("file_read").supports_background is False


def test_tool_retry_spec_validates_fields() -> None:
    with pytest.raises(ValueError):
        ToolRetrySpec(retry_mode="bogus")
    with pytest.raises(ValueError):
        ToolRetrySpec(side_effect="bogus")
    with pytest.raises(ValueError):
        ToolRetrySpec(max_attempts=0)
    with pytest.raises(ValueError):
        ToolRetrySpec(max_attempts=True)  # bool 不是合法整数
    with pytest.raises(ValueError):
        ToolRetrySpec(base_delay_ms=2000, max_delay_ms=1000)
    with pytest.raises(ValueError):
        ToolRetrySpec(output_limit_bytes=-1)
    with pytest.raises(ValueError):
        ToolRetrySpec(supports_background=1)  # type: ignore[arg-type]


def test_tool_retry_spec_accepts_strings_and_zero_output_limit() -> None:
    spec = ToolRetrySpec(retry_mode="idempotent", side_effect="idempotent", output_limit_bytes=0)
    assert spec.retry_mode is RetryMode.IDEMPOTENT
    assert spec.side_effect is SideEffect.IDEMPOTENT
    assert spec.output_limit_bytes == 0


# ---------------------------------------------------------------------------
# 退避
# ---------------------------------------------------------------------------
@pytest.mark.parametrize(
    ("attempt", "sample", "expected"),
    [
        (1, 0.0, 0),
        (1, 0.5, 500),
        (1, 0.999, 999),
        (2, 0.5, 1000),
        (3, 0.5, 2000),
    ],
)
def test_full_jitter_with_deterministic_rng(attempt: int, sample: float, expected: int) -> None:
    assert compute_backoff_delay(attempt, rng=lambda: sample) == expected


def test_full_jitter_respects_max_delay() -> None:
    assert compute_backoff_delay(10, rng=lambda: 1.0) == DEFAULT_MAX_DELAY_MS
    assert compute_backoff_delay(4, base_delay_ms=2000, max_delay_ms=30000, rng=lambda: 0.5) == 8000


def test_full_jitter_clamps_out_of_range_rng() -> None:
    assert compute_backoff_delay(1, rng=lambda: -1.0) == 0
    assert compute_backoff_delay(1, rng=lambda: 2.0) == 1000


def test_compute_backoff_delay_rejects_invalid_attempt() -> None:
    with pytest.raises(ValueError):
        compute_backoff_delay(0)
    with pytest.raises(ValueError):
        compute_backoff_delay(True)  # type: ignore[arg-type]


# ---------------------------------------------------------------------------
# plan_retry：上限 / 分类 / 策略
# ---------------------------------------------------------------------------
def test_plan_retry_transient_read_only_retries() -> None:
    decision = plan_retry(_spec(), 1, TRANSIENT, rng=lambda: 0.5)
    assert decision.should_retry is True
    assert decision.next_attempt == 2
    assert decision.delay_ms == 500
    assert decision.delay_source == "full_jitter"
    assert decision.reason == "retry"


def test_plan_retry_stops_at_max_attempts() -> None:
    assert plan_retry(_spec(), 2, TRANSIENT).should_retry is True
    decision = plan_retry(_spec(), 3, TRANSIENT)
    assert decision.should_retry is False
    assert decision.reason == "max_attempts_exhausted"
    assert decision.next_attempt is None
    assert decision.delay_ms is None


@pytest.mark.parametrize("error_class", [NON_RETRYABLE, UNKNOWN, COMMITTED])
def test_plan_retry_only_for_transient_classification(
    error_class: RetryClassification,
) -> None:
    decision = plan_retry(_spec(), 1, error_class)
    assert decision.should_retry is False
    assert decision.reason == f"classification:{error_class.value}"


def test_plan_retry_never_mode_blocks_transient() -> None:
    decision = plan_retry(default_retry_spec("code_exec"), 1, TRANSIENT)
    assert decision.should_retry is False
    assert decision.reason == "retry_mode_never"
    decision = plan_retry(default_retry_spec("unknown_tool"), 1, TRANSIENT)
    assert decision.should_retry is False


def test_plan_retry_unknown_side_effect_blocks_even_idempotent() -> None:
    spec = ToolRetrySpec(retry_mode=RetryMode.IDEMPOTENT, side_effect=SideEffect.UNKNOWN)
    decision = plan_retry(spec, 1, TRANSIENT)
    assert decision.should_retry is False
    assert decision.reason == "side_effect_unknown"


def test_plan_retry_transient_mode_requires_no_side_effect() -> None:
    spec = ToolRetrySpec(retry_mode=RetryMode.TRANSIENT, side_effect=SideEffect.IDEMPOTENT)
    decision = plan_retry(spec, 1, TRANSIENT)
    assert decision.should_retry is False
    assert decision.reason == "side_effect_not_none"


def test_plan_retry_explicit_idempotent_tool_can_retry() -> None:
    spec = replace(
        default_retry_spec("file_write"),
        retry_mode=RetryMode.IDEMPOTENT,
        side_effect=SideEffect.IDEMPOTENT,
    )
    decision = plan_retry(spec, 1, TRANSIENT)
    assert decision.should_retry is True
    assert decision.next_attempt == 2


def test_plan_retry_accepts_string_and_error_classification() -> None:
    assert plan_retry(_spec(), 1, "retryable_transient").should_retry is True
    assert plan_retry(_spec(), 1, "RetryableTransient").should_retry is True
    classified = ErrorClassification(TRANSIENT, "http_503", 503, 2500)
    decision = plan_retry(_spec(), 1, classified)
    assert decision.should_retry is True
    assert decision.delay_ms == 2500
    assert decision.delay_source == "retry_after"


# ---------------------------------------------------------------------------
# plan_retry：Retry-After / 取消 / 授权 / 预算
# ---------------------------------------------------------------------------
def test_plan_retry_respects_retry_after() -> None:
    decision = plan_retry(_spec(), 1, TRANSIENT, retry_after_ms=5000, rng=lambda: 1.0)
    assert decision.delay_ms == 5000
    assert decision.delay_source == "retry_after"


def test_plan_retry_caps_retry_after_and_negative() -> None:
    assert plan_retry(_spec(), 1, TRANSIENT, retry_after_ms=999999).delay_ms == 30000
    assert plan_retry(_spec(), 1, TRANSIENT, retry_after_ms=-100).delay_ms == 0


def test_plan_retry_gates_all_allow() -> None:
    gates = RetryGates(
        is_cancelled=lambda: False,
        is_authorized=lambda: True,
        has_budget=lambda: True,
    )
    assert plan_retry(_spec(), 1, TRANSIENT, gates=gates).should_retry is True


def test_plan_retry_gate_cancelled_blocks() -> None:
    decision = plan_retry(
        _spec(), 1, TRANSIENT, gates=RetryGates(is_cancelled=lambda: True)
    )
    assert decision.should_retry is False
    assert decision.reason == "cancelled"


def test_plan_retry_gate_not_authorized_blocks() -> None:
    decision = plan_retry(
        _spec(), 1, TRANSIENT, gates=RetryGates(is_authorized=lambda: False)
    )
    assert decision.should_retry is False
    assert decision.reason == "not_authorized"


def test_plan_retry_gate_budget_exhausted_blocks() -> None:
    decision = plan_retry(
        _spec(), 1, TRANSIENT, gates=RetryGates(has_budget=lambda: False)
    )
    assert decision.should_retry is False
    assert decision.reason == "budget_exhausted"


def test_plan_retry_gate_exception_fails_closed() -> None:
    def _boom() -> bool:
        raise RuntimeError("gate broken")

    decision = plan_retry(
        _spec(), 1, TRANSIENT, gates=RetryGates(is_cancelled=_boom)
    )
    assert decision.should_retry is False
    assert decision.reason == "gate_error:cancelled"


def test_plan_retry_gates_not_checked_when_attempts_exhausted() -> None:
    called: list[int] = []

    def _mark() -> bool:
        called.append(1)
        return True

    decision = plan_retry(_spec(), 3, TRANSIENT, gates=RetryGates(is_cancelled=_mark))
    assert decision.should_retry is False
    assert called == []


def test_plan_retry_integration_with_default_read_only_spec() -> None:
    decision = plan_retry(default_retry_spec("file_read"), 1, TRANSIENT, rng=lambda: 0.5)
    assert decision.should_retry is True
    assert decision.delay_ms == 500
    assert decision.next_attempt == 2
    assert isinstance(decision, RetryDecision)