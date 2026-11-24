"""PET-19：任务状态 → 浮窗状态的后端发射钉桩。

覆盖
----
- 任务成功（``notify_node``）：同一条 ``agent_status`` 携带 ``metadata.pet_state="success"``；
- 任务告警（``_handle_task_error``）：``status="error"`` + ``metadata.pet_state="fail"``
  （设计口径的「告警」对应既有 ``PetState.fail``，词表没有 ``alert``）；
- Agent 就绪（``start_agent``）：``status="idle"`` + ``metadata.pet_state="idle"``；
- 未知 pet_state 在产生任何 IO 之前被拒绝（词表守卫）。

依赖说明
--------
不连 Redis / WS / Java：``set_agent_status`` 与 ``_send_ws_event`` 均替换为采集替身，
只断言本卡新增的 ``metadata.pet_state`` 与既有状态字段同源、同发、不重复。
"""

from __future__ import annotations

import asyncio
import sys
from pathlib import Path
from typing import Any

import pytest

AI_PYTHON_DIR = Path(__file__).resolve().parents[1]
if str(AI_PYTHON_DIR) not in sys.path:
    sys.path.insert(0, str(AI_PYTHON_DIR))

from app.core import orchestrator as orch  # noqa: E402
from app.schemas.internal import AgentConfig, AgentStartRequest  # noqa: E402


def run(coro):
    return asyncio.run(coro)


def _agent_config() -> AgentConfig:
    return AgentConfig(id=3, name="宠物助手")


class _FakeJavaClient:
    async def report_task_status(self, task_id: int, **kwargs: Any) -> dict[str, Any]:
        return {}


def _capture(monkeypatch: pytest.MonkeyPatch) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    """打桩 Redis 状态写入与 WS 发送；返回 (events, status_calls)。"""
    events: list[dict[str, Any]] = []
    status_calls: list[dict[str, Any]] = []

    async def fake_set_status(**kwargs: Any) -> None:
        status_calls.append(kwargs)

    async def capture_send(user_id: int, event: dict[str, Any]) -> None:
        events.append(event)

    async def noop(*args: Any, **kwargs: Any) -> None:
        return None

    monkeypatch.setattr("app.core.state.set_agent_status", fake_set_status)
    monkeypatch.setattr(orch, "_send_ws_event", capture_send)
    monkeypatch.setattr(orch, "_emit_task_progress", noop)
    monkeypatch.setattr(orch, "_emit_persistent_notify", noop)
    monkeypatch.setattr(orch, "_emit_tts_request_for", noop)
    monkeypatch.setattr(
        "app.services.java_callback.get_java_callback_client", lambda: _FakeJavaClient()
    )
    return events, status_calls


def _only_agent_status(events: list[dict[str, Any]]) -> dict[str, Any]:
    agent_events = [event for event in events if event.get("type") == "agent_status"]
    assert len(agent_events) == 1, f"应恰好一条 agent_status，实际 {len(agent_events)}"
    event = agent_events[0]
    # V2-A3：信封 additive 增加 event_id/seq/stream_id/run_id/task_id；旧三字段语义不变
    assert set(event.keys()) == {
        "type",
        "timestamp",
        "data",
        "event_id",
        "seq",
        "stream_id",
        "run_id",
        "task_id",
    }
    return event


def _notify_state() -> dict[str, Any]:
    return {
        "task_id": 77,
        "agent_id": 3,
        "user_id": 9,
        "session_id": "sess-77",
        "command_mode": "goal",
        "agent_config": _agent_config(),
        "final_output": "任务已完成",
        "budget_exceeded": False,
    }


def test_notify_node_attaches_success_pet_state(monkeypatch: pytest.MonkeyPatch) -> None:
    events, status_calls = _capture(monkeypatch)

    run(orch.notify_node(_notify_state()))  # type: ignore[arg-type]

    event = _only_agent_status(events)
    data = event["data"]
    assert data["status"] == "done"
    assert data["task_id"] == 77
    assert data["metadata"] == {"pet_state": "success"}
    assert set(data.keys()) == {"agent_id", "agent_name", "status", "task_id", "message", "metadata"}
    # 状态只写一次：helper 接管发布，不额外多发一条重复 agent_status
    assert len(status_calls) == 1
    assert status_calls[0]["status"] == "done"
    assert status_calls[0]["publish"] is False


def test_notify_node_budget_exceeded_is_alert_not_success(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """预算中止也会走到 notify_node，但 pet 侧必须按告警处理。"""
    events, _ = _capture(monkeypatch)
    state = _notify_state()
    state["budget_exceeded"] = True

    run(orch.notify_node(state))  # type: ignore[arg-type]

    data = _only_agent_status(events)["data"]
    assert data["metadata"] == {"pet_state": "fail"}
    assert "预算用尽" in data["message"]


def test_handle_task_error_attaches_fail_pet_state(monkeypatch: pytest.MonkeyPatch) -> None:
    events, status_calls = _capture(monkeypatch)
    ctx = orch.TaskRunContext(
        task_id=88,
        agent_id=3,
        user_id=9,
        command_mode="goal",
        workspace_path="ws",
        input_text="x",
        agent_config=_agent_config(),
        session_id="sess-88",
    )
    orch._running_tasks[88] = ctx

    run(orch._handle_task_error(ctx, RuntimeError("boom")))

    event = _only_agent_status(events)
    data = event["data"]
    assert data["status"] == "error"
    assert data["task_id"] == 88
    assert data["metadata"] == {"pet_state": "fail"}  # 告警 = 既有 PetState.fail
    assert len(status_calls) == 1
    assert status_calls[0]["status"] == "error"
    assert status_calls[0]["publish"] is False
    assert 88 not in orch._running_tasks


def test_start_agent_attaches_idle_pet_state(monkeypatch: pytest.MonkeyPatch) -> None:
    events, status_calls = _capture(monkeypatch)
    payload = AgentStartRequest(user_id=9, agent_config=_agent_config())

    result = run(orch.start_agent(3, payload))

    assert result["status"] == "idle"
    event = _only_agent_status(events)
    data = event["data"]
    assert data["status"] == "idle"
    assert data["task_id"] is None
    assert data["metadata"] == {"pet_state": "idle"}
    assert len(status_calls) == 1
    assert status_calls[0]["status"] == "idle"
    assert status_calls[0]["publish"] is False


def test_pet_state_vocabulary_is_the_frontend_pet_state_subset() -> None:
    """只发 PetState 真实存在的三档；「alert」不是词表成员，不臆造。"""
    assert orch.PET_STATE_VALUES == ("success", "fail", "idle")
    assert "alert" not in orch.PET_STATE_VALUES


def test_unknown_pet_state_is_rejected_before_any_io(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    events, status_calls = _capture(monkeypatch)

    with pytest.raises(ValueError):
        run(
            orch._emit_agent_status_with_pet(
                user_id=9,
                agent_id=3,
                agent_name="宠物助手",
                status="done",
                task_id=77,
                message="任务完成",
                pet_state="alert",
            )
        )

    assert events == []
    assert status_calls == []