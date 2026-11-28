"""C3-P 单测：Python 工具账本客户端（数据类/幂等键/内部 API/fail-soft/错误矩阵）。

覆盖卡片 ``doc/电子规划/ag/cards/C3-P-LEDGER-PY.md``：

| 用例 | 证明 |
|---|---|
| ``test_canonical_hash_and_idempotency_key_are_stable`` | 键稳定、字段敏感、完整 64 位 args hash |
| ``test_create_success_sends_contract_body`` | create 路径/头/体、脱敏 preview、记录解析 |
| ``test_create_duplicate_returns_same_record`` | 同参重复 create 键一致（Java 幂等） |
| ``test_4xx_not_retried`` | 401/403/404/409/429 只打一次、返回 None |
| ``test_5xx_retried_then_success`` | 5xx 重试一次后成功 |
| ``test_network_error_retried_then_fail_soft`` | 网络异常重试耗尽只 WARN、不抛 |
| ``test_switch_off_is_noop`` | 开关关闭零请求、全部 None |
| ``test_switch_defaults_false`` | 默认 false；env/配置可开 |
| ``test_attempt_and_finish_paths`` | attempt 开始/结束与 finish 路径/体 |
| ``test_finish_rejects_invalid_state_without_request`` | 非法终态/非法 id 本地 fail-soft |
| ``test_query_success_and_failure`` | 查询参数/解析；失败返回 None |
| ``test_logs_do_not_leak_args_or_internal_key`` | 日志只含 execution_id/tool/state 等安全字段 |
| ``test_permanent_marker_not_retried_even_on_503`` | 永久拒绝标识 5xx 不重试 |
| ``test_timeout_is_clamped_to_contract_range`` | 2-5s 超时口径 |

fake 只替换 httpx transport；幂等键、解析、重试、fail-soft 走真实实现，不联网。

运行：
    cd ai-python
    py -3.14 -m pytest tests/test_tool_ledger_client.py -v
"""

from __future__ import annotations

import asyncio
import json
import logging
import sys
from pathlib import Path
from types import SimpleNamespace

import httpx
import pytest
from pydantic import SecretStr

AI_PYTHON_DIR = Path(__file__).resolve().parents[1]
if str(AI_PYTHON_DIR) not in sys.path:
    sys.path.insert(0, str(AI_PYTHON_DIR))

import app.core.tool_ledger as ledger_module  # noqa: E402
from app.core.config import settings  # noqa: E402
from app.core.tool_ledger import (  # noqa: E402
    INTERNAL_TOOL_EXECUTIONS_PREFIX,
    TOOL_LEDGER_ENABLED_ENV,
    ToolLedgerClient,
    build_idempotency_key,
    canonical_args_hash,
    tool_ledger_enabled,
)

KEY = "internal-key-for-test"
EXECUTION_ID = "8b6f4f6e-5b7c-4a8d-9e2f-1a2b3c4d5e6f"
TASK_ID = 42
RUN_ID = "run-c3-p"
TOOL_CALL_ID = "call-0001"
TOOL = "file_read"
SECRET_ARG = "TOP-SECRET-COMMAND-VALUE"


def _execution_data(**overrides) -> dict:
    payload = {
        "execution_id": EXECUTION_ID,
        "idempotency_key": "k" * 64,
        "task_id": TASK_ID,
        "run_id": RUN_ID,
        "step_order": 3,
        "tool_call_id": TOOL_CALL_ID,
        "tool": TOOL,
        "args_hash": "a" * 16,
        "args_preview": '{"path":{"len":3,"type":"str"}}',
        "retry_mode": "never",
        "max_attempts": 1,
        "state": "pending",
        "attempt_count": 0,
        "created_at": "2026-11-28T10:00:00",
    }
    payload.update(overrides)
    return payload


def _attempt_data(**overrides) -> dict:
    payload = {
        "attempt_id": "attempt-1",
        "execution_id": EXECUTION_ID,
        "attempt_no": 1,
        "state": "running",
        "started_at": "2026-11-28T10:00:00",
    }
    payload.update(overrides)
    return payload


def _ok(data) -> httpx.Response:
    return httpx.Response(200, json={"code": 200, "message": "ok", "data": data})


def _error(status: int, message: str = "denied") -> httpx.Response:
    return httpx.Response(status, json={"code": status, "message": message})


@pytest.fixture(autouse=True)
def _pin_internal_key(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(settings, "internal_key", SecretStr(KEY))


def _client(handler, **kwargs) -> ToolLedgerClient:
    kwargs.setdefault("enabled", True)
    kwargs.setdefault("retry_base_delay", 0.0)
    return ToolLedgerClient(
        base_url="http://java.test",
        transport=httpx.MockTransport(handler),
        **kwargs,
    )


def _run(client: ToolLedgerClient, coro):
    """跑一个协程并关闭客户端，避免跨用例泄漏连接。"""

    async def _main():
        try:
            return await coro
        finally:
            await client.aclose()

    return asyncio.run(_main())


def _run_sequence(client: ToolLedgerClient, *coros):
    async def _main():
        try:
            return [await coro for coro in coros]
        finally:
            await client.aclose()

    return asyncio.run(_main())


CREATE_KWARGS = {
    "task_id": TASK_ID,
    "run_id": RUN_ID,
    "step_order": 3,
    "tool_call_id": TOOL_CALL_ID,
    "tool": TOOL,
    "args": {"path": SECRET_ARG},
}


# ---------------------------------------------------------------------------
# 幂等键 / hash
# ---------------------------------------------------------------------------


def test_canonical_hash_and_idempotency_key_are_stable() -> None:
    assert canonical_args_hash({"b": 2, "a": 1}) == canonical_args_hash(
        {"a": 1, "b": 2}
    )
    assert len(canonical_args_hash({"a": 1, "b": 2})) == 64

    key = build_idempotency_key(
        task_id=TASK_ID,
        run_id=RUN_ID,
        step_order=3,
        tool_call_id=TOOL_CALL_ID,
        tool=TOOL,
        args_hash="h" * 16,
    )
    assert len(key) == 64
    assert key == build_idempotency_key(
        task_id=TASK_ID,
        run_id=RUN_ID,
        step_order=3,
        tool_call_id=TOOL_CALL_ID,
        tool=TOOL,
        args_hash="h" * 16,
    )
    # 坐标/工具/参数任一变化 → 新键（同一次逻辑调用只落一行）
    assert key != build_idempotency_key(
        task_id=TASK_ID,
        run_id=RUN_ID,
        step_order=4,
        tool_call_id=TOOL_CALL_ID,
        tool=TOOL,
        args_hash="h" * 16,
    )
    assert key != build_idempotency_key(
        task_id=TASK_ID,
        run_id=RUN_ID,
        step_order=3,
        tool_call_id="call-0002",
        tool=TOOL,
        args_hash="h" * 16,
    )
    assert key != build_idempotency_key(
        task_id=TASK_ID,
        run_id=RUN_ID,
        step_order=3,
        tool_call_id=TOOL_CALL_ID,
        tool=TOOL,
        args_hash="i" * 16,
    )
    # run_id 为空与 None 等价
    assert build_idempotency_key(
        task_id=TASK_ID,
        run_id=None,
        step_order=3,
        tool_call_id=TOOL_CALL_ID,
        tool=TOOL,
        args_hash="h" * 16,
    ) == build_idempotency_key(
        task_id=TASK_ID,
        run_id="",
        step_order=3,
        tool_call_id=TOOL_CALL_ID,
        tool=TOOL,
        args_hash="h" * 16,
    )


# ---------------------------------------------------------------------------
# create
# ---------------------------------------------------------------------------


def test_create_success_sends_contract_body() -> None:
    captured: dict = {}

    def handler(request: httpx.Request) -> httpx.Response:
        captured["method"] = request.method
        captured["path"] = request.url.path
        captured["key"] = request.headers.get("X-Internal-Key")
        captured["body"] = json.loads(request.content)
        captured["raw"] = request.content.decode("utf-8")
        return _ok(_execution_data())

    client = _client(handler)
    record = _run(client, client.create_execution(**CREATE_KWARGS))

    assert captured["method"] == "POST"
    assert captured["path"] == INTERNAL_TOOL_EXECUTIONS_PREFIX
    assert captured["key"] == KEY

    body = captured["body"]
    expected_hash = canonical_args_hash({"path": SECRET_ARG})
    assert body["task_id"] == TASK_ID
    assert body["run_id"] == RUN_ID
    assert body["step_order"] == 3
    assert body["tool_call_id"] == TOOL_CALL_ID
    assert body["tool"] == TOOL
    assert body["args_hash"] == expected_hash
    assert body["idempotency_key"] == build_idempotency_key(
        task_id=TASK_ID,
        run_id=RUN_ID,
        step_order=3,
        tool_call_id=TOOL_CALL_ID,
        tool=TOOL,
        args_hash=expected_hash,
    )
    assert body["retry_mode"] == "never"
    assert body["max_attempts"] == 1
    # 脱敏 preview 只有键名/类型/长度/hash8，不含原始命令
    assert "path" in body["args_preview"]
    assert "hash8" in body["args_preview"]
    assert SECRET_ARG not in captured["raw"]
    assert SECRET_ARG not in body["args_preview"]

    assert record is not None
    assert record.execution_id == EXECUTION_ID
    assert record.state == "pending"
    assert record.tool == TOOL


def test_create_duplicate_returns_same_record() -> None:
    bodies: list[dict] = []

    def handler(request: httpx.Request) -> httpx.Response:
        bodies.append(json.loads(request.content))
        return _ok(_execution_data())

    client = _client(handler)
    first, second = _run_sequence(
        client,
        client.create_execution(
            **{
                **CREATE_KWARGS,
                "args": {"path": SECRET_ARG, "limit": 5},
            }
        ),
        client.create_execution(
            **{
                **CREATE_KWARGS,
                # 字典插入顺序不同，规范化 hash 必须一致
                "args": {"limit": 5, "path": SECRET_ARG},
            }
        ),
    )
    assert first is not None and second is not None
    assert first.execution_id == second.execution_id == EXECUTION_ID
    assert len(bodies) == 2
    assert bodies[0]["idempotency_key"] == bodies[1]["idempotency_key"]
    assert bodies[0]["args_hash"] == bodies[1]["args_hash"]


def test_create_requires_args_or_hash_fail_soft(caplog: pytest.LogCaptureFixture) -> None:
    calls = 0

    def handler(request: httpx.Request) -> httpx.Response:
        nonlocal calls
        calls += 1
        return _ok(_execution_data())

    client = _client(handler)
    with caplog.at_level(logging.WARNING):
        result = _run(
            client,
            client.create_execution(
                task_id=TASK_ID,
                run_id=RUN_ID,
                step_order=3,
                tool_call_id=TOOL_CALL_ID,
                tool=TOOL,
            ),
        )
    assert result is None
    assert calls == 0
    assert "fail-soft" in caplog.text


def test_create_malformed_response_fail_soft() -> None:
    calls = 0

    def handler(request: httpx.Request) -> httpx.Response:
        nonlocal calls
        calls += 1
        return _ok({"state": "pending"})

    client = _client(handler)
    assert _run(client, client.create_execution(**CREATE_KWARGS)) is None
    assert calls == 1  # 解析失败不可重试


# ---------------------------------------------------------------------------
# 错误矩阵
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("status", [401, 403, 404, 409, 429])
def test_4xx_not_retried(status: int, caplog: pytest.LogCaptureFixture) -> None:
    calls = 0

    def handler(request: httpx.Request) -> httpx.Response:
        nonlocal calls
        calls += 1
        return _error(status)

    client = _client(handler, max_attempts=3)
    with caplog.at_level(logging.WARNING):
        result = _run(client, client.create_execution(**CREATE_KWARGS))
    assert result is None
    assert calls == 1
    assert "fail-soft" in caplog.text
    assert "不重试" in caplog.text


def test_5xx_retried_then_success() -> None:
    calls = 0

    def handler(request: httpx.Request) -> httpx.Response:
        nonlocal calls
        calls += 1
        if calls == 1:
            return _error(503)
        return _ok(_execution_data())

    client = _client(handler, max_attempts=2)
    record = _run(client, client.create_execution(**CREATE_KWARGS))
    assert calls == 2
    assert record is not None
    assert record.execution_id == EXECUTION_ID


def test_network_error_retried_then_fail_soft(caplog: pytest.LogCaptureFixture) -> None:
    calls = 0

    def handler(request: httpx.Request) -> httpx.Response:
        nonlocal calls
        calls += 1
        raise RuntimeError("connection refused")

    client = _client(handler, max_attempts=2)
    with caplog.at_level(logging.WARNING):
        result = _run(client, client.create_execution(**CREATE_KWARGS))
    assert result is None
    assert calls == 2
    assert "重试耗尽" in caplog.text
    assert "fail-soft" in caplog.text


def test_permanent_marker_not_retried_even_on_503() -> None:
    calls = 0

    def handler(request: httpx.Request) -> httpx.Response:
        nonlocal calls
        calls += 1
        return _error(503, "TOOL_LEDGER_DISABLED")

    client = _client(handler, max_attempts=3)
    assert _run(client, client.create_execution(**CREATE_KWARGS)) is None
    assert calls == 1


# ---------------------------------------------------------------------------
# 开关
# ---------------------------------------------------------------------------


def test_switch_defaults_false(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv(TOOL_LEDGER_ENABLED_ENV, raising=False)
    monkeypatch.setattr(ledger_module, "settings", SimpleNamespace())
    assert tool_ledger_enabled() is False

    monkeypatch.setenv(TOOL_LEDGER_ENABLED_ENV, "true")
    assert tool_ledger_enabled() is True
    monkeypatch.setenv(TOOL_LEDGER_ENABLED_ENV, "1")
    assert tool_ledger_enabled() is True
    monkeypatch.setenv(TOOL_LEDGER_ENABLED_ENV, "0")
    assert tool_ledger_enabled() is False

    # 若 C3-P2 把字段加入 Settings，则配置值优先于环境变量
    monkeypatch.setenv(TOOL_LEDGER_ENABLED_ENV, "false")
    monkeypatch.setattr(
        ledger_module,
        "settings",
        SimpleNamespace(tool_exec_ledger_enabled=True),
    )
    assert tool_ledger_enabled() is True


def test_switch_off_is_noop() -> None:
    calls = 0

    def handler(request: httpx.Request) -> httpx.Response:
        nonlocal calls
        calls += 1
        return _ok(_execution_data())

    client = _client(handler, enabled=False)
    results = _run_sequence(
        client,
        client.create_execution(**CREATE_KWARGS),
        client.start_attempt(EXECUTION_ID),
        client.finish_attempt(EXECUTION_ID, attempt_no=1, state="succeeded"),
        client.finish_execution(EXECUTION_ID, state="succeeded"),
        client.query_executions(task_id=TASK_ID),
    )
    assert results == [None, None, None, None, None]
    assert calls == 0


def test_switch_off_default_client_is_noop(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.delenv(TOOL_LEDGER_ENABLED_ENV, raising=False)
    monkeypatch.setattr(
        ledger_module,
        "settings",
        SimpleNamespace(java_api_base_url="http://java.test"),
    )
    calls = 0

    def handler(request: httpx.Request) -> httpx.Response:
        nonlocal calls
        calls += 1
        return _ok(_execution_data())

    client = ToolLedgerClient(transport=httpx.MockTransport(handler))
    assert client.enabled is False
    assert _run(client, client.create_execution(**CREATE_KWARGS)) is None
    assert calls == 0


# ---------------------------------------------------------------------------
# attempt / finish
# ---------------------------------------------------------------------------


def test_attempt_and_finish_paths() -> None:
    captured: list[dict] = []

    def handler(request: httpx.Request) -> httpx.Response:
        current = {
            "method": request.method,
            "path": request.url.path,
            "body": json.loads(request.content or b"{}"),
        }
        captured.append(current)
        if current["path"].endswith("/attempts"):
            return _ok(_attempt_data())
        if "/attempts/" in current["path"]:
            return _ok({})  # 允许 Java 只返回状态；客户端用请求回填
        return _ok({})

    client = _client(handler)
    started, finished_attempt, finished_execution = _run_sequence(
        client,
        client.start_attempt(
            EXECUTION_ID, attempt_no=1, worker_id="worker-1"
        ),
        client.finish_attempt(
            EXECUTION_ID,
            attempt_no=2,
            state="failed",
            duration_ms=42,
            error_class="NonRetryable",
            result_ref="job-1",
        ),
        client.finish_execution(
            EXECUTION_ID,
            state="failed",
            attempt_count=2,
            result_ref="job-1",
            error_class="NonRetryable",
            error_code="TOOL_FAILED",
            error_message="x" * 600,
        ),
    )

    assert started is not None
    assert started.execution_id == EXECUTION_ID
    assert started.attempt_no == 1
    assert started.state == "running"

    assert finished_attempt is not None
    assert finished_attempt.attempt_no == 2
    assert finished_attempt.state == "failed"

    assert finished_execution is not None
    assert finished_execution.execution_id == EXECUTION_ID
    assert finished_execution.state == "failed"

    assert captured[0]["method"] == "POST"
    assert captured[0]["path"] == (
        f"{INTERNAL_TOOL_EXECUTIONS_PREFIX}/{EXECUTION_ID}/attempts"
    )
    assert captured[0]["body"] == {"attempt_no": 1, "worker_id": "worker-1"}

    assert captured[1]["method"] == "PUT"
    assert captured[1]["path"].endswith(
        f"/{EXECUTION_ID}/attempts/2"
    )
    assert captured[1]["body"] == {
        "state": "failed",
        "duration_ms": 42,
        "error_class": "NonRetryable",
        "result_ref": "job-1",
    }

    assert captured[2]["method"] == "PUT"
    assert captured[2]["path"].endswith(f"/{EXECUTION_ID}/finish")
    assert captured[2]["body"]["state"] == "failed"
    assert captured[2]["body"]["attempt_count"] == 2
    assert len(captured[2]["body"]["error_message"]) == 512


def test_finish_rejects_invalid_state_without_request() -> None:
    calls = 0

    def handler(request: httpx.Request) -> httpx.Response:
        nonlocal calls
        calls += 1
        return _ok({})

    client = _client(handler)
    results = _run_sequence(
        client,
        client.finish_execution(EXECUTION_ID, state="running"),
        client.finish_attempt(EXECUTION_ID, attempt_no=1, state="retry_wait"),
        client.finish_execution("../etc/passwd", state="failed"),
        client.start_attempt("bad/id"),
    )
    assert results == [None, None, None, None]
    assert calls == 0


# ---------------------------------------------------------------------------
# query
# ---------------------------------------------------------------------------


def test_query_success_and_failure() -> None:
    seen: dict = {}

    def success_handler(request: httpx.Request) -> httpx.Response:
        seen["method"] = request.method
        seen["path"] = request.url.path
        seen["params"] = dict(request.url.params)
        return _ok({"executions": [_execution_data(), _execution_data(execution_id="x" * 8)]})

    client = _client(success_handler)
    records = _run(
        client, client.query_executions(task_id=TASK_ID, state="failed")
    )
    assert seen["method"] == "GET"
    assert seen["path"] == INTERNAL_TOOL_EXECUTIONS_PREFIX
    assert seen["params"] == {"task_id": str(TASK_ID), "state": "failed"}
    assert records is not None
    assert [item.execution_id for item in records] == [EXECUTION_ID, "x" * 8]

    def failure_handler(request: httpx.Request) -> httpx.Response:
        return _error(500)

    failing = _client(failure_handler, max_attempts=1)
    assert _run(failing, failing.query_executions(task_id=TASK_ID)) is None


def test_query_invalid_state_no_request() -> None:
    calls = 0

    def handler(request: httpx.Request) -> httpx.Response:
        nonlocal calls
        calls += 1
        return _ok({"executions": []})

    client = _client(handler)
    assert _run(client, client.query_executions(task_id=TASK_ID, state="bogus")) is None
    assert calls == 0


# ---------------------------------------------------------------------------
# 隐私 / 超时
# ---------------------------------------------------------------------------


def test_logs_do_not_leak_args_or_internal_key(
    caplog: pytest.LogCaptureFixture,
) -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path.endswith("/attempts"):
            return _error(409)
        return _error(400)

    client = _client(handler)
    with caplog.at_level(logging.WARNING):
        result = _run_sequence(
            client,
            client.create_execution(**CREATE_KWARGS),
            client.start_attempt(EXECUTION_ID, attempt_no=1),
        )
    assert result == [None, None]
    text = caplog.text
    assert SECRET_ARG not in text
    assert KEY not in text
    assert "args_preview" not in text
    # 允许记录的安全字段
    assert TOOL in text
    assert "pending" in text
    assert EXECUTION_ID in text
    assert "fail-soft" in text


def test_timeout_is_clamped_to_contract_range() -> None:
    assert ToolLedgerClient(enabled=False, timeout=0.1)._timeout == 2.0
    assert ToolLedgerClient(enabled=False, timeout=9.0)._timeout == 5.0
    assert ToolLedgerClient(enabled=False, timeout=3.0)._timeout == 3.0