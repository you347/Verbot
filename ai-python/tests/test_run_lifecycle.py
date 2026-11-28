"""V2-P（P5/V2 后半）单测：run_id 贯通、状态回调、30s 心跳与 ctx 生命周期。

覆盖
----
- ``submit_task`` 缺少 ``run_id`` → ``ApiError``(PARAM_INVALID, HTTP 400)，不静默执行；
- 有 ``run_id`` → 写入 ``ctx.run_id`` 与图 ``initial_state``；
- ``report_task_status`` 序列化后的 JSON 携带 ``run_id``；
- ``report_run_heartbeat`` 使用 T0-2a 裁决的端点
  ``PUT /api/v1/callback/tasks/{task_id}/runs/{run_id}/heartbeat``；
- 心跳循环按间隔调用回调（monkeypatch 缩短间隔，不真实 sleep 30s）；
- ``waiting_input`` 挂起时 ctx 与心跳任务均保留（否则 Java 90s 后误判 restarted）。

依赖说明
--------
Java / Redis / LLM 全部 monkeypatch，**不连接任何真实服务**；仅用假回调记录调用。
真实 Java 心跳联调见验收记录，不在本文件内伪造。
"""

from __future__ import annotations

import asyncio
import contextlib
import json
from pathlib import Path
import sys
from typing import Any

import pytest

AI_PYTHON_DIR = Path(__file__).resolve().parents[1]
if str(AI_PYTHON_DIR) not in sys.path:
    sys.path.insert(0, str(AI_PYTHON_DIR))

from app.core import orchestrator as orch  # noqa: E402
from app.schemas.common import ApiError, ErrorCode  # noqa: E402
from app.schemas.internal import AgentConfig, TaskExecuteRequest, TaskMandate  # noqa: E402
from app.services import java_callback as jc  # noqa: E402

_TASK_ID = 990101
_RUN_ID = "run-v2p-test"


def run(coro):
    return asyncio.run(coro)


def _payload(*, run_id: str | None = None) -> TaskExecuteRequest:
    return TaskExecuteRequest(
        task_id=_TASK_ID,
        agent_id=1,
        user_id=7,
        session_id="session-v2p",
        run_id=run_id,
        agent_config=AgentConfig(id=1, name="测试Agent", system_prompt="你是一个助手。"),
        input_text="帮我看看目录",
        command_mode="goal",
        # V2-A2：workspace 必须是真实存在的绝对目录
        workspace_path=str(AI_PYTHON_DIR),
        # V3-P：执行前必须带合法 Mandate（见 tests/test_mandate_enforcement.py）
        mandate=TaskMandate(
            mandate_id=1,
            scope={"workspace_path": str(AI_PYTHON_DIR), "allowed_tools": ["file_read"]},
            policy_version="pv-test",
        ),
    )


def _ctx(*, run_id: str = _RUN_ID) -> "orch.TaskRunContext":
    return orch.TaskRunContext(
        task_id=_TASK_ID,
        agent_id=1,
        user_id=7,
        command_mode="goal",  # type: ignore[arg-type]
        workspace_path="ws",
        input_text="帮我看看目录",
        agent_config=AgentConfig(id=1, name="测试Agent"),
        session_id="session-v2p",
        run_id=run_id,
    )


@pytest.fixture(autouse=True)
def _cleanup() -> None:
    yield
    orch._stop_run_heartbeat(_TASK_ID)
    orch._running_tasks.pop(_TASK_ID, None)
    orch._task_handles.pop(_TASK_ID, None)


# ---------------------------------------------------------------------------
# 一、submit_task：run_id 必填
# ---------------------------------------------------------------------------


def test_submit_task_without_run_id_rejected() -> None:
    with pytest.raises(ApiError) as excinfo:
        run(orch.submit_task(_payload(run_id=None)))

    assert excinfo.value.code == ErrorCode.PARAM_INVALID
    assert excinfo.value.http_status == 400
    assert _TASK_ID not in orch._running_tasks


def test_submit_task_with_run_id_sets_ctx(monkeypatch: pytest.MonkeyPatch) -> None:
    async def _noop_breadcrumb(ctx: Any) -> None:
        return None

    async def _noop_run_graph(ctx: Any) -> None:
        return None

    async def _noop_mandate(payload: Any) -> str:
        # R-12P：submit_task 会再调 Java 复核 mandate；本用例只关心 run_id 贯通，
        # Java 侧由 test_mandate_enforcement.py 覆盖，这里直接给出 canonical 工作区。
        return str(AI_PYTHON_DIR)

    monkeypatch.setattr(orch, "_validate_mandate", _noop_mandate)
    monkeypatch.setattr(orch, "_remember_ctx_breadcrumb", _noop_breadcrumb)
    monkeypatch.setattr(orch, "_register_agent_workspace", lambda *a, **k: None)
    monkeypatch.setattr(orch, "_run_task_graph", _noop_run_graph)

    result = run(orch.submit_task(_payload(run_id=_RUN_ID)))

    ctx = orch._running_tasks[_TASK_ID]
    assert result["task_id"] == _TASK_ID
    assert ctx.run_id == _RUN_ID


def test_initial_state_carries_run_id(monkeypatch: pytest.MonkeyPatch) -> None:
    captured: dict[str, Any] = {}

    class _CapturingGraph:
        async def ainvoke(self, state: dict[str, Any], config: Any = None) -> dict[str, Any]:
            captured.update(state)
            return {}

    async def _noop_short_term(*args: Any, **kwargs: Any) -> list[dict[str, str]]:
        return []

    monkeypatch.setattr(orch, "_get_task_graph", lambda: _CapturingGraph())
    monkeypatch.setattr(orch, "_load_short_term_context", _noop_short_term)

    ctx = _ctx()
    orch._running_tasks[_TASK_ID] = ctx
    run(orch._run_task_graph(ctx))

    assert captured["run_id"] == _RUN_ID
    assert orch.get_run_context(_TASK_ID) is None


# ---------------------------------------------------------------------------
# 二、状态回调携带 run_id
# ---------------------------------------------------------------------------


def test_report_task_status_serializes_run_id(monkeypatch: pytest.MonkeyPatch) -> None:
    captured: dict[str, Any] = {}

    async def _fake_request(
        method: str,
        path: str,
        *,
        json_body: dict[str, Any] | None = None,
        op: str = "callback",
        task_id: int | None = None,
    ) -> dict[str, Any]:
        captured.update(method=method, path=path, json_body=json_body, op=op)
        return {"code": 200, "message": "成功", "data": None}

    client = jc.JavaCallbackClient(base_url="http://127.0.0.1:1")
    monkeypatch.setattr(client, "_request", _fake_request)

    run(client.report_task_status(_TASK_ID, status="done", run_id=_RUN_ID))

    assert captured["method"] == "PUT"
    assert captured["path"] == f"/api/v1/callback/tasks/{_TASK_ID}/status"
    assert captured["json_body"]["run_id"] == _RUN_ID


# ---------------------------------------------------------------------------
# 三、心跳端点与循环
# ---------------------------------------------------------------------------


def test_report_run_heartbeat_uses_contract_endpoint(monkeypatch: pytest.MonkeyPatch) -> None:
    captured: dict[str, Any] = {}

    async def _fake_request(
        method: str,
        path: str,
        *,
        json_body: dict[str, Any] | None = None,
        op: str = "callback",
        task_id: int | None = None,
    ) -> dict[str, Any]:
        captured.update(method=method, path=path, json_body=json_body, op=op)
        return {"code": 200, "message": "成功", "data": None}

    client = jc.JavaCallbackClient(base_url="http://127.0.0.1:1")
    monkeypatch.setattr(client, "_request", _fake_request)

    run(client.report_run_heartbeat(_TASK_ID, _RUN_ID, host="devbox"))

    assert captured["method"] == "PUT"
    assert captured["path"] == (
        f"/api/v1/callback/tasks/{_TASK_ID}/runs/{_RUN_ID}/heartbeat"
    )
    assert captured["json_body"] == {"host": "devbox"}
    assert captured["op"] == "run_heartbeat"


def test_heartbeat_loop_reports_periodically(monkeypatch: pytest.MonkeyPatch) -> None:
    calls: list[tuple[int, str, str | None]] = []

    class _FakeClient:
        async def report_run_heartbeat(
            self, task_id: int, run_id: str, *, host: str | None = None
        ) -> dict[str, Any]:
            calls.append((task_id, run_id, host))
            return {}

    monkeypatch.setattr(orch, "RUN_HEARTBEAT_INTERVAL_SECONDS", 0.01)
    monkeypatch.setattr(
        "app.services.java_callback.get_java_callback_client", lambda: _FakeClient()
    )

    ctx = _ctx()

    async def _drive() -> None:
        task = asyncio.create_task(orch._run_heartbeat_loop(ctx))
        await asyncio.sleep(0.05)
        task.cancel()
        with contextlib.suppress(asyncio.CancelledError):
            await task

    run(_drive())

    assert calls, "心跳循环应至少上报一次"
    assert calls[0][0] == _TASK_ID
    assert calls[0][1] == _RUN_ID
    assert isinstance(calls[0][2], str) and calls[0][2]


def test_heartbeat_survives_waiting_confirmation(monkeypatch: pytest.MonkeyPatch) -> None:
    """挂起等用户确认时 ctx 与心跳必须保留，否则 Java 90s 后误判 restarted。"""

    class _InterruptGraph:
        async def ainvoke(self, state: dict[str, Any], config: Any = None) -> dict[str, Any]:
            return {"__interrupt__": [object()]}

    class _FakeClient:
        async def report_task_status(self, task_id: int, **kwargs: Any) -> dict[str, Any]:
            return {}

    async def _noop_short_term(*args: Any, **kwargs: Any) -> list[dict[str, str]]:
        return []

    async def _noop_tts(**kwargs: Any) -> None:
        return None

    monkeypatch.setattr(orch, "_get_task_graph", lambda: _InterruptGraph())
    monkeypatch.setattr(orch, "_load_short_term_context", _noop_short_term)
    monkeypatch.setattr(orch, "_emit_tts_request_for", _noop_tts)
    monkeypatch.setattr(
        "app.services.java_callback.get_java_callback_client", lambda: _FakeClient()
    )

    ctx = _ctx()
    orch._running_tasks[_TASK_ID] = ctx

    async def _drive() -> None:
        await orch._run_task_graph(ctx)
        assert ctx.waiting_confirmation is True
        assert orch.get_run_context(_TASK_ID) is ctx
        heartbeat = orch._run_heartbeat_tasks.get(_TASK_ID)
        assert heartbeat is not None and not heartbeat.done()

    run(_drive())


# ---------------------------------------------------------------------------
# 四、重启后续跑补心跳（P5/R5）
# ---------------------------------------------------------------------------


class _FakeBreadcrumbRedis:
    """最小异步 Redis 替身：只覆盖面包屑用到的 ``setex`` / ``get`` / ``delete``。"""

    def __init__(self) -> None:
        self.store: dict[str, str] = {}

    async def setex(self, key: str, ttl: int, value: str) -> None:
        self.store[key] = value

    async def get(self, key: str) -> str | None:
        return self.store.get(key)

    async def delete(self, key: str) -> int:
        return 1 if self.store.pop(key, None) is not None else 0


def _legacy_breadcrumb() -> str:
    """旧版本写入的面包屑：没有 ``run_id`` 字段。"""
    return json.dumps(
        {
            "user_id": 7,
            "agent_id": 1,
            "session_id": "session-v2p",
            "workspace_path": "ws",
            "input_text": "帮我看看目录",
            "command_mode": "plan",
        },
        ensure_ascii=False,
    )


def test_restart_resume_restarts_heartbeat_and_cleans_up(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """重启后面包屑恢复的 ctx 带原 run_id；续跑期间心跳在跑，结束后统一清理。"""
    redis = _FakeBreadcrumbRedis()
    monkeypatch.setattr("app.core.state.get_redis", lambda: redis)
    monkeypatch.setattr(orch, "_run_heartbeat_tasks", {})
    monkeypatch.setattr(orch, "_running_tasks", {})

    observed: dict[str, Any] = {}

    class _ResumeGraph:
        async def ainvoke(self, command: Any, config: Any = None) -> dict[str, Any]:
            heartbeat = orch._run_heartbeat_tasks.get(_TASK_ID)
            observed["heartbeat_running"] = heartbeat is not None and not heartbeat.done()
            await asyncio.sleep(0)
            return {"final_output": "续跑完成"}

    monkeypatch.setattr(orch, "_get_task_graph", lambda: _ResumeGraph())

    async def _scenario() -> dict[str, Any]:
        # 模拟旧进程留下的面包屑，然后清空内存 ctx（等价于进程重启）
        await orch._remember_ctx_breadcrumb(_ctx())
        orch._running_tasks.clear()
        result = await orch.submit_user_input(task_id=_TASK_ID, content="确认", input_type="text")
        handle = orch._task_handles.get(_TASK_ID)
        assert handle is not None
        await handle
        return result

    result = run(_scenario())

    assert result["status"] == "confirmed"
    assert observed["heartbeat_running"] is True
    assert _TASK_ID not in orch._run_heartbeat_tasks
    assert _TASK_ID not in orch._running_tasks
    assert _TASK_ID not in orch._task_handles
    # R-07：resume 到终态后面包屑删除，重启后不再残留。
    assert orch._CTX_BREADCRUMB_KEY.format(task_id=_TASK_ID) not in redis.store


def test_restart_resume_error_callback_carries_original_run_id(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """续跑异常时 ``task_status(error)`` 必须带面包屑里的原 run_id。"""
    redis = _FakeBreadcrumbRedis()
    monkeypatch.setattr("app.core.state.get_redis", lambda: redis)
    monkeypatch.setattr(orch, "_run_heartbeat_tasks", {})
    monkeypatch.setattr(orch, "_running_tasks", {})

    async def _noop_agent_status(**kwargs: Any) -> None:
        return None

    async def _noop_notify(*args: Any, **kwargs: Any) -> None:
        return None

    async def _noop_tts(**kwargs: Any) -> None:
        return None

    monkeypatch.setattr("app.core.state.set_agent_status", _noop_agent_status)
    monkeypatch.setattr(orch, "_emit_persistent_notify", _noop_notify)
    monkeypatch.setattr(orch, "_emit_tts_request_for", _noop_tts)

    status_calls: list[tuple[int, dict[str, Any]]] = []

    class _FakeJavaClient:
        async def report_task_status(self, task_id: int, **kwargs: Any) -> dict[str, Any]:
            status_calls.append((task_id, kwargs))
            return {}

    monkeypatch.setattr(
        "app.services.java_callback.get_java_callback_client", lambda: _FakeJavaClient()
    )

    class _BoomGraph:
        async def ainvoke(self, command: Any, config: Any = None) -> dict[str, Any]:
            raise RuntimeError("resume boom")

    monkeypatch.setattr(orch, "_get_task_graph", lambda: _BoomGraph())

    async def _scenario() -> None:
        await orch._remember_ctx_breadcrumb(_ctx())
        orch._running_tasks.clear()
        await orch.submit_user_input(task_id=_TASK_ID, content="确认", input_type="text")
        handle = orch._task_handles.get(_TASK_ID)
        assert handle is not None
        await handle

    run(_scenario())

    assert status_calls, "续跑异常必须回调 Java，否则任务停在 executing"
    assert status_calls[0][0] == _TASK_ID
    assert status_calls[0][1]["status"] == "error"
    assert status_calls[0][1]["run_id"] == _RUN_ID
    assert _TASK_ID not in orch._run_heartbeat_tasks
    # R-07：error 终态同样清面包屑。
    assert orch._CTX_BREADCRUMB_KEY.format(task_id=_TASK_ID) not in redis.store


def test_restart_resume_revalidates_mandate_snapshot(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """B25-02：重启后面包屑带回 mandate 快照，续跑前必须经 Java 实时复核。"""
    redis = _FakeBreadcrumbRedis()
    monkeypatch.setattr("app.core.state.get_redis", lambda: redis)
    monkeypatch.setattr(orch, "_run_heartbeat_tasks", {})
    monkeypatch.setattr(orch, "_running_tasks", {})

    calls: list[tuple[int, int]] = []

    class _FakeJavaClient:
        async def get_task_mandate(self, task_id: int, mandate_id: int) -> dict[str, Any]:
            calls.append((task_id, mandate_id))
            return {
                "active": True,
                "revoked": False,
                "policy_version": "pv-test",
                "scope": {
                    "workspace_path": str(AI_PYTHON_DIR),
                    "allowed_tools": ["file_read"],
                },
            }

        async def report_task_status(self, task_id: int, **kwargs: Any) -> dict[str, Any]:
            return {}

    monkeypatch.setattr(
        "app.services.java_callback.get_java_callback_client", lambda: _FakeJavaClient()
    )

    observed: dict[str, Any] = {}

    class _ResumeGraph:
        async def ainvoke(self, command: Any, config: Any = None) -> dict[str, Any]:
            observed["resumed"] = True
            return {"final_output": "续跑完成"}

    monkeypatch.setattr(orch, "_get_task_graph", lambda: _ResumeGraph())

    ctx = _ctx()
    ctx.workspace_path = str(AI_PYTHON_DIR)
    ctx.mandate_policy_version = "pv-test"
    ctx.mandate_id = 9
    ctx.mandate_allowed_tools = ["file_read"]

    async def _scenario() -> None:
        await orch._remember_ctx_breadcrumb(ctx)
        orch._running_tasks.clear()
        await orch.submit_user_input(task_id=_TASK_ID, content="确认", input_type="text")
        handle = orch._task_handles.get(_TASK_ID)
        assert handle is not None
        await handle

    run(_scenario())

    assert calls == [(_TASK_ID, 9)], "resume 前必须向 Java 实时复核 mandate"
    assert observed.get("resumed") is True
    assert _TASK_ID not in orch._running_tasks


def test_breadcrumb_roundtrips_mandate_snapshot(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """B25-02：mandate_id/工具集随面包屑持久化；旧面包屑缺字段时按 0/[] 兼容。"""
    redis = _FakeBreadcrumbRedis()
    monkeypatch.setattr("app.core.state.get_redis", lambda: redis)

    ctx = _ctx()
    ctx.mandate_policy_version = "pv-test"
    ctx.mandate_id = 42
    ctx.mandate_allowed_tools = ["file_read", "file_write"]

    async def _scenario() -> Any:
        await orch._remember_ctx_breadcrumb(ctx)
        return await orch._restore_ctx_breadcrumb(_TASK_ID)

    restored = run(_scenario())

    assert restored is not None
    assert restored.mandate_id == 42
    assert restored.mandate_allowed_tools == ["file_read", "file_write"]
    assert restored.mandate_policy_version == "pv-test"

    # 旧面包屑（无 mandate 字段）→ 0/[]，续跑按无 mandate 任务保持旧行为。
    redis.store[orch._CTX_BREADCRUMB_KEY.format(task_id=_TASK_ID)] = _legacy_breadcrumb()
    legacy = run(orch._restore_ctx_breadcrumb(_TASK_ID))
    assert legacy is not None
    assert legacy.mandate_id == 0
    assert legacy.mandate_allowed_tools == []


def test_legacy_breadcrumb_without_run_id_skips_heartbeat(
    monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    """旧面包屑无 run_id：续跑照常，但心跳 WARN 跳过（不伪造 run）。"""
    redis = _FakeBreadcrumbRedis()
    redis.store[orch._CTX_BREADCRUMB_KEY.format(task_id=_TASK_ID)] = _legacy_breadcrumb()
    monkeypatch.setattr("app.core.state.get_redis", lambda: redis)
    monkeypatch.setattr(orch, "_run_heartbeat_tasks", {})
    monkeypatch.setattr(orch, "_running_tasks", {})

    observed: dict[str, Any] = {}

    class _ResumeGraph:
        async def ainvoke(self, command: Any, config: Any = None) -> dict[str, Any]:
            observed["heartbeat"] = orch._run_heartbeat_tasks.get(_TASK_ID)
            observed["thread_id"] = ((config or {}).get("configurable") or {}).get("thread_id")
            return {"final_output": "ok"}

    monkeypatch.setattr(orch, "_get_task_graph", lambda: _ResumeGraph())

    async def _scenario() -> None:
        await orch.submit_user_input(task_id=_TASK_ID, content="确认", input_type="text")
        handle = orch._task_handles.get(_TASK_ID)
        assert handle is not None
        await handle

    run(_scenario())

    assert observed["heartbeat"] is None
    # R-07：旧面包屑无 thread_id → 按合并前 session 规则回退一次，否则找不到旧 checkpoint。
    assert observed["thread_id"] == "session-v2p"
    assert orch._CTX_BREADCRUMB_KEY.format(task_id=_TASK_ID) not in redis.store
    assert _TASK_ID not in orch._run_heartbeat_tasks
    assert any("缺少 run_id" in record.message for record in caplog.records)
