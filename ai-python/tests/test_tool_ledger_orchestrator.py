"""C3-P2 单测：orchestrator 工具执行账本接线 + 只读瞬态重试（默认关闭）。

覆盖卡片 ``doc/电子规划/ag/cards/C3-P2-ORCHESTRATOR.md``：

| 用例 | 证明 |
|---|---|
| ``test_switch_off_zero_ledger_calls`` | 两个开关关闭时账本零调用、重试不触发 |
| ``test_ledger_success_flow`` | create→start→finish_attempt→finish（succeeded），坐标/参数正确 |
| ``test_ledger_failed_state`` | ToolResult 失败 → attempt/execution failed + error_class/code |
| ``test_ledger_unknown_state`` | 异常结果未知 → attempt/execution unknown（不重试） |
| ``test_ledger_fail_soft_create`` / ``..._finish`` | 账本异常只 WARN，不改变工具结果 |
| ``test_readonly_429_retried_then_success`` | 只读 429 重试成功，返回形状不变 |
| ``test_readonly_503_result_retried`` | ToolResult(status_code=503) 重试成功 |
| ``test_readonly_connect_error_retried`` | 连接未建立（ConnectError）重试成功 |
| ``test_readonly_success_not_retried`` | 成功不重试 |
| ``test_exec_timeout_not_retried`` | exec 超时不重试 |
| ``test_readonly_timeout_unknown_not_retried`` | 只读超时按 OutcomeUnknown 不重试 |
| ``test_connection_reset_unknown_not_retried`` | 连接中断结果未知不重试 |
| ``test_cancel_interrupts_retry`` | 取消原样上抛、不重试 |
| ``test_retry_stops_on_budget_or_mandate`` | 重试门禁：预算耗尽 / 授权撤销即停止 |
| ``test_retry_does_not_reenter_approval`` | 重试不重走审批（不调用审批注册/请求） |
| ``test_retry_with_ledger_records_attempts`` | 重试 attempt_no/状态与 execution 终态 |
| ``test_switch_off_returns_same_result_object`` | 关闭时返回同一对象，行为不变 |

fake ledger client + fake handler；不联网、不写 DB、不重启 8000。

运行：
    cd ai-python
    py -3.14 -m pytest tests/test_tool_ledger_orchestrator.py -v
"""

from __future__ import annotations

import asyncio
import sys
from pathlib import Path
from typing import Any, Optional

import pytest

AI_PYTHON_DIR = Path(__file__).resolve().parents[1]
if str(AI_PYTHON_DIR) not in sys.path:
    sys.path.insert(0, str(AI_PYTHON_DIR))

import app.core.orchestrator as orch  # noqa: E402
import app.core.tool_ledger as tool_ledger  # noqa: E402
import app.tools.retry_policy as retry_policy  # noqa: E402
from app.core.config import settings  # noqa: E402
from app.core.tool_ledger import (  # noqa: E402
    ToolAttemptRecord,
    ToolExecutionRecord,
)
from app.schemas.common import ApiError, ErrorCode, RateLimitedError  # noqa: E402
from app.tools.base import ToolResult  # noqa: E402

EXECUTION_ID = "8b6f4f6e-5b7c-4a8d-9e2f-1a2b3c4d5e6f"
TASK_ID = 42
RUN_ID = "run-c3-p2"
TOOL_CALL_ID = "call-0001"


def run(coro):
    return asyncio.run(coro)


class ConnectError(Exception):
    """名字与 httpx.ConnectError 对齐：C3-R 判定「连接未建立 = 明确未执行」。"""


class _FakeLedgerClient:
    """记录所有账本调用；``fail_ops`` 内的操作抛异常用于验证 fail-soft。"""

    def __init__(self, fail_ops: Optional[set[str]] = None) -> None:
        self.fail_ops = set(fail_ops or ())
        self.calls: list[tuple[str, dict[str, Any]]] = []

    def _record(self, op: str, **payload: Any) -> None:
        self.calls.append((op, payload))
        if op in self.fail_ops:
            raise RuntimeError("ledger unavailable")

    def ops(self) -> list[str]:
        return [op for op, _ in self.calls]

    async def create_execution(self, **kwargs: Any) -> ToolExecutionRecord:
        self._record("create", **kwargs)
        return ToolExecutionRecord(
            execution_id=EXECUTION_ID,
            idempotency_key="k" * 64,
            task_id=int(kwargs["task_id"]),
            run_id=kwargs.get("run_id"),
            step_order=int(kwargs["step_order"]),
            tool_call_id=str(kwargs["tool_call_id"]),
            tool=str(kwargs["tool"]),
            retry_mode=str(kwargs.get("retry_mode") or "never"),
            max_attempts=int(kwargs.get("max_attempts") or 1),
            state="pending",
        )

    async def start_attempt(
        self, execution_id: str, *, attempt_no: int = 1, **_: Any
    ) -> ToolAttemptRecord:
        self._record("start_attempt", execution_id=execution_id, attempt_no=attempt_no)
        return ToolAttemptRecord(
            execution_id=execution_id, attempt_no=attempt_no, state="running"
        )

    async def finish_attempt(
        self, execution_id: str, *, attempt_no: int, state: str, **kwargs: Any
    ) -> ToolAttemptRecord:
        self._record(
            "finish_attempt",
            execution_id=execution_id,
            attempt_no=attempt_no,
            state=state,
            **kwargs,
        )
        return ToolAttemptRecord(
            execution_id=execution_id, attempt_no=attempt_no, state=state
        )

    async def finish_execution(
        self, execution_id: str, *, state: str, **kwargs: Any
    ) -> ToolExecutionRecord:
        self._record("finish_execution", execution_id=execution_id, state=state, **kwargs)
        return ToolExecutionRecord(execution_id=execution_id, state=state)


@pytest.fixture(autouse=True)
def _no_jitter_sleep(monkeypatch: pytest.MonkeyPatch) -> None:
    """full jitter 固定为 0：单测不真实等待，策略仍走 C3-R ``plan_retry``。"""
    monkeypatch.setattr(retry_policy, "compute_backoff_delay", lambda *a, **k: 0)


@pytest.fixture
def ledger(monkeypatch: pytest.MonkeyPatch) -> _FakeLedgerClient:
    fake = _FakeLedgerClient()
    monkeypatch.setattr(settings, "tool_exec_ledger_enabled", True)
    monkeypatch.setattr(settings, "tool_readonly_retry_enabled", False)
    monkeypatch.setattr(tool_ledger, "get_tool_ledger_client", lambda: fake)
    return fake


def _call(handler, *, name: str = "file_read", **overrides: Any) -> Any:
    params: dict[str, Any] = {
        "name": name,
        "call_args": {"path": "a.txt"},
        "workspace_path": "ws",
        "agent_id": 1,
        "task_id": TASK_ID,
        "step_order": 2,
        "run_id": RUN_ID,
        "tool_call_id": TOOL_CALL_ID,
    }
    params.update(overrides)
    return run(orch._call_tool_handler_with_snapshot(handler, **params))


# ---------------------------------------------------------------------------
# 开关关闭：零账本调用、零重试、返回形状不变
# ---------------------------------------------------------------------------


def test_switch_off_zero_ledger_calls(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(settings, "tool_exec_ledger_enabled", False)
    monkeypatch.setattr(settings, "tool_readonly_retry_enabled", False)

    def _must_not_touch() -> Any:
        raise AssertionError("开关关闭时不得获取账本客户端")

    monkeypatch.setattr(tool_ledger, "get_tool_ledger_client", _must_not_touch)
    calls: list[int] = []

    async def handler(path: str = "", **_: Any) -> ToolResult:
        calls.append(1)
        raise RateLimitedError()

    result = _call(handler)

    assert calls == [1]
    assert result.ok is False
    assert result.error_code == str(ErrorCode.TOO_MANY_REQUESTS)


def test_switch_off_returns_same_result_object(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(settings, "tool_exec_ledger_enabled", False)
    monkeypatch.setattr(settings, "tool_readonly_retry_enabled", False)
    expected = ToolResult(tool="file_read", ok=True, message="ok")

    async def handler(path: str = "", **_: Any) -> ToolResult:
        return expected

    result = _call(handler)

    assert result is expected


# ---------------------------------------------------------------------------
# 账本状态映射
# ---------------------------------------------------------------------------


def test_ledger_success_flow(ledger: _FakeLedgerClient) -> None:
    async def handler(path: str = "", **_: Any) -> ToolResult:
        return ToolResult(tool="file_read", ok=True, message="ok")

    result = _call(handler)

    assert result.ok is True
    assert ledger.ops() == [
        "create",
        "start_attempt",
        "finish_attempt",
        "finish_execution",
    ]
    create = ledger.calls[0][1]
    assert create["task_id"] == TASK_ID
    assert create["run_id"] == RUN_ID
    assert create["step_order"] == 2
    assert create["tool_call_id"] == TOOL_CALL_ID
    assert create["tool"] == "file_read"
    assert create["args"] == {"path": "a.txt"}
    assert create["retry_mode"] == "never"
    assert create["max_attempts"] == 1
    assert ledger.calls[1][1]["attempt_no"] == 1
    assert ledger.calls[2][1]["state"] == "succeeded"
    assert ledger.calls[2][1]["error_class"] is None
    finish = ledger.calls[3][1]
    assert finish["state"] == "succeeded"
    assert finish["attempt_count"] == 1
    assert finish["error_code"] is None


def test_ledger_failed_state(ledger: _FakeLedgerClient) -> None:
    async def handler(path: str = "", **_: Any) -> ToolResult:
        return ToolResult(
            tool="file_read", ok=False, error_code="tool_error", message="读取失败"
        )

    result = _call(handler)

    assert result.ok is False
    assert ledger.calls[2][1]["state"] == "failed"
    assert ledger.calls[2][1]["error_class"] == "NonRetryable"
    finish = ledger.calls[3][1]
    assert finish["state"] == "failed"
    assert finish["error_code"] == "tool_error"
    assert finish["error_message"] == "读取失败"
    assert finish["attempt_count"] == 1


def test_ledger_unknown_state(ledger: _FakeLedgerClient) -> None:
    async def handler(path: str = "", **_: Any) -> ToolResult:
        raise ConnectionResetError("peer reset")

    result = _call(handler)

    assert result.ok is False
    assert ledger.calls[2][1]["state"] == "unknown"
    assert ledger.calls[2][1]["error_class"] == "OutcomeUnknown"
    assert ledger.calls[3][1]["state"] == "unknown"
    assert ledger.calls[2][1]["attempt_no"] == 1
    # unknown 绝不重试：账本只有一次 attempt。
    assert ledger.ops().count("start_attempt") == 1


def test_ledger_fail_soft_create(monkeypatch: pytest.MonkeyPatch) -> None:
    fake = _FakeLedgerClient(fail_ops={"create"})
    monkeypatch.setattr(settings, "tool_exec_ledger_enabled", True)
    monkeypatch.setattr(settings, "tool_readonly_retry_enabled", False)
    monkeypatch.setattr(tool_ledger, "get_tool_ledger_client", lambda: fake)
    expected = ToolResult(tool="file_read", ok=True, message="ok")

    async def handler(path: str = "", **_: Any) -> ToolResult:
        return expected

    result = _call(handler)

    assert result is expected
    assert fake.ops() == ["create"]


def test_ledger_fail_soft_finish(monkeypatch: pytest.MonkeyPatch) -> None:
    fake = _FakeLedgerClient(fail_ops={"finish_execution"})
    monkeypatch.setattr(settings, "tool_exec_ledger_enabled", True)
    monkeypatch.setattr(settings, "tool_readonly_retry_enabled", False)
    monkeypatch.setattr(tool_ledger, "get_tool_ledger_client", lambda: fake)
    expected = ToolResult(tool="file_read", ok=True, message="ok")

    async def handler(path: str = "", **_: Any) -> ToolResult:
        return expected

    result = _call(handler)

    assert result is expected
    assert fake.ops()[-1] == "finish_execution"


# ---------------------------------------------------------------------------
# 只读瞬态重试
# ---------------------------------------------------------------------------


def _enable_retry(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(settings, "tool_exec_ledger_enabled", False)
    monkeypatch.setattr(settings, "tool_readonly_retry_enabled", True)


def test_readonly_429_retried_then_success(monkeypatch: pytest.MonkeyPatch) -> None:
    _enable_retry(monkeypatch)
    calls: list[int] = []

    async def handler(path: str = "", **_: Any) -> ToolResult:
        calls.append(1)
        if len(calls) == 1:
            raise RateLimitedError()
        return ToolResult(tool="file_read", ok=True, message="ok")

    result = _call(handler)

    assert result.ok is True
    assert len(calls) == 2


def test_readonly_503_result_retried(monkeypatch: pytest.MonkeyPatch) -> None:
    _enable_retry(monkeypatch)
    calls: list[int] = []

    async def handler(url: str = "", **_: Any) -> ToolResult:
        calls.append(1)
        if len(calls) == 1:
            return ToolResult(
                tool="web_scrape",
                ok=False,
                message="抓取完成，HTTP 503",
                data={"status_code": 503},
            )
        return ToolResult(tool="web_scrape", ok=True, message="ok")

    result = _call(handler, name="web_scrape", call_args={"url": "https://example.com"})

    assert result.ok is True
    assert len(calls) == 2


def test_readonly_connect_error_retried(monkeypatch: pytest.MonkeyPatch) -> None:
    _enable_retry(monkeypatch)
    calls: list[int] = []

    async def handler(path: str = "", **_: Any) -> ToolResult:
        calls.append(1)
        if len(calls) == 1:
            raise ConnectError("connection refused")
        return ToolResult(tool="file_read", ok=True, message="ok")

    result = _call(handler)

    assert result.ok is True
    assert len(calls) == 2


def test_readonly_success_not_retried(monkeypatch: pytest.MonkeyPatch) -> None:
    _enable_retry(monkeypatch)
    calls: list[int] = []

    async def handler(path: str = "", **_: Any) -> ToolResult:
        calls.append(1)
        return ToolResult(tool="file_read", ok=True, message="ok")

    result = _call(handler)

    assert result.ok is True
    assert len(calls) == 1


def test_exec_timeout_not_retried(monkeypatch: pytest.MonkeyPatch) -> None:
    _enable_retry(monkeypatch)
    calls: list[int] = []

    async def handler(command: str = "", **_: Any) -> ToolResult:
        calls.append(1)
        raise TimeoutError("exec timed out")

    result = _call(handler, name="shell_exec", call_args={"command": "sleep 1"})

    assert result.ok is False
    assert result.error_code == "tool_error"
    assert len(calls) == 1


def test_readonly_timeout_unknown_not_retried(monkeypatch: pytest.MonkeyPatch) -> None:
    _enable_retry(monkeypatch)
    calls: list[int] = []

    async def handler(path: str = "", **_: Any) -> ToolResult:
        calls.append(1)
        raise TimeoutError("read timed out")

    result = _call(handler)

    assert result.ok is False
    assert len(calls) == 1


def test_connection_reset_unknown_not_retried(monkeypatch: pytest.MonkeyPatch) -> None:
    _enable_retry(monkeypatch)
    calls: list[int] = []

    async def handler(path: str = "", **_: Any) -> ToolResult:
        calls.append(1)
        raise ConnectionResetError("peer reset")

    result = _call(handler)

    assert result.ok is False
    assert len(calls) == 1


def test_readonly_429_exhausted_returns_last_result(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _enable_retry(monkeypatch)
    calls: list[int] = []

    async def handler(path: str = "", **_: Any) -> ToolResult:
        calls.append(1)
        raise RateLimitedError()

    result = _call(handler)

    assert result.ok is False
    assert result.error_code == str(ErrorCode.TOO_MANY_REQUESTS)
    # max_attempts=3（含首次）
    assert len(calls) == 3


def test_cancel_finalizes_ledger(ledger: _FakeLedgerClient) -> None:
    async def handler(path: str = "", **_: Any) -> ToolResult:
        raise asyncio.CancelledError()

    with pytest.raises(asyncio.CancelledError):
        _call(handler)

    assert ledger.calls[-2][1]["state"] == "unknown"
    assert ledger.calls[-1][1]["state"] == "unknown"
    assert ledger.calls[-1][1]["error_code"] == "cancelled"


def test_cancel_interrupts_retry(monkeypatch: pytest.MonkeyPatch) -> None:
    _enable_retry(monkeypatch)
    calls: list[int] = []

    async def handler(path: str = "", **_: Any) -> ToolResult:
        calls.append(1)
        raise asyncio.CancelledError()

    with pytest.raises(asyncio.CancelledError):
        _call(handler)

    assert len(calls) == 1


def test_retry_stops_on_budget_or_mandate(monkeypatch: pytest.MonkeyPatch) -> None:
    _enable_retry(monkeypatch)
    calls: list[int] = []

    async def handler(path: str = "", **_: Any) -> ToolResult:
        calls.append(1)
        raise RateLimitedError()

    budget_result = _call(handler, budget={"limit": 100, "used": 100})
    assert budget_result.ok is False
    assert len(calls) == 1

    calls.clear()

    def _revoked() -> None:
        raise orch.MandateRevokedError("任务授权已撤销")

    mandate_result = _call(handler, mandate_guard=_revoked)
    assert mandate_result.ok is False
    assert len(calls) == 1


def test_retry_does_not_reenter_approval(monkeypatch: pytest.MonkeyPatch) -> None:
    _enable_retry(monkeypatch)

    def _must_not_call(**_: Any) -> Any:
        raise AssertionError("重试不得重走审批/计划门禁")

    monkeypatch.setattr(orch, "_request_tool_permission", _must_not_call)
    monkeypatch.setattr(orch, "_register_tool_permission_with_java", _must_not_call)
    calls: list[int] = []

    async def handler(path: str = "", **_: Any) -> ToolResult:
        calls.append(1)
        if len(calls) == 1:
            raise RateLimitedError()
        return ToolResult(tool="file_read", ok=True, message="ok")

    result = _call(handler)

    assert result.ok is True
    assert len(calls) == 2


def test_retry_with_ledger_records_attempts(monkeypatch: pytest.MonkeyPatch) -> None:
    fake = _FakeLedgerClient()
    monkeypatch.setattr(settings, "tool_exec_ledger_enabled", True)
    monkeypatch.setattr(settings, "tool_readonly_retry_enabled", True)
    monkeypatch.setattr(tool_ledger, "get_tool_ledger_client", lambda: fake)
    calls: list[int] = []

    async def handler(path: str = "", **_: Any) -> ToolResult:
        calls.append(1)
        if len(calls) == 1:
            raise RateLimitedError()
        return ToolResult(tool="file_read", ok=True, message="ok")

    result = _call(handler)

    assert result.ok is True
    assert len(calls) == 2
    create = fake.calls[0][1]
    assert create["retry_mode"] == "transient"
    assert create["max_attempts"] == 3
    starts = [payload for op, payload in fake.calls if op == "start_attempt"]
    assert [item["attempt_no"] for item in starts] == [1, 2]
    finishes = [payload for op, payload in fake.calls if op == "finish_attempt"]
    assert [item["state"] for item in finishes] == ["failed", "succeeded"]
    assert finishes[0]["error_class"] == "RetryableTransient"
    final = [payload for op, payload in fake.calls if op == "finish_execution"]
    assert final and final[-1]["state"] == "succeeded"
    assert final[-1]["attempt_count"] == 2


def test_api_error_503_from_handler_retried(monkeypatch: pytest.MonkeyPatch) -> None:
    """ApiError(http_status=503) 走 C3-R 分类：只读工具重试一次后成功。"""
    _enable_retry(monkeypatch)
    calls: list[int] = []

    async def handler(path: str = "", **_: Any) -> ToolResult:
        calls.append(1)
        if len(calls) == 1:
            raise ApiError(ErrorCode.INTERNAL_ERROR, "上游暂不可用", http_status=503)
        return ToolResult(tool="file_read", ok=True, message="ok")

    result = _call(handler)

    assert result.ok is True
    assert len(calls) == 2