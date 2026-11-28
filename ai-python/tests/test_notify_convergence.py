"""P5/V6 通知收敛测试（低打扰，闭合 F5）。

覆盖
----
- done 且有 ``final_output`` → 1 条 ``task_done`` 通知；
- done 无 ``final_output`` → 0 条；
- ``budget_exceeded`` → 0 条 ``task_done``（错误/预算路径已有自己的通知）；
- ``waiting_input`` 挂起 → 1 条 ``waiting_input`` 通知；
- ``error`` → 1 条 ``agent_error`` 通知（保留）；
- 同一任务同一类型 10 分钟桶内只发 1 条，下一桶可再次发送。

全部使用临时 effects.sqlite（conftest 已隔离）与假 WS/Java 客户端，不连 Java/Redis/LLM。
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

from app.core import effects  # noqa: E402
from app.core import orchestrator as orch  # noqa: E402
from app.core.effects import EffectQueue  # noqa: E402
from app.schemas.internal import AgentConfig  # noqa: E402


def run(coro):
    return asyncio.run(coro)


def _agent_config(agent_id: int = 5) -> AgentConfig:
    return AgentConfig(id=agent_id, name="测试Agent", system_prompt="你是一个助手。")


def _notifications(sent: list[dict[str, Any]]) -> list[dict[str, Any]]:
    return [event for event in sent if event.get("type") == "notification"]


class _FakeJavaClient:
    async def report_task_status(self, task_id: int, **kwargs: Any) -> dict[str, Any]:
        return {}


class _FakeGraph:
    def __init__(self, result: dict[str, Any]) -> None:
        self._result = result

    async def ainvoke(self, *args: Any, **kwargs: Any) -> dict[str, Any]:
        return self._result


def _patch_common(monkeypatch: pytest.MonkeyPatch) -> list[dict[str, Any]]:
    """统一打桩：进度 noop、WS 发送改采集、TTS noop、Agent 状态 noop。"""
    sent: list[dict[str, Any]] = []

    async def _noop(*args: Any, **kwargs: Any) -> None:
        return None

    async def _capture_send(user_id: int, event: dict[str, Any]) -> None:
        sent.append(event)

    async def _noop_set_agent_status(**kwargs: Any) -> None:
        return None

    monkeypatch.setattr(orch, "_emit_task_progress", _noop)
    monkeypatch.setattr(orch, "_send_ws_event", _capture_send)
    monkeypatch.setattr(orch, "_emit_tts_request_for", _noop)
    monkeypatch.setattr("app.core.state.set_agent_status", _noop_set_agent_status)
    monkeypatch.setattr(
        "app.services.java_callback.get_java_callback_client", lambda: _FakeJavaClient()
    )
    return sent


def _notify_state(task_id: int = 101, **overrides: Any) -> dict[str, Any]:
    state: dict[str, Any] = {
        "task_id": task_id,
        "agent_id": 5,
        "user_id": 7,
        "session_id": "sess-101",
        "command_mode": "goal",
        "agent_config": _agent_config(),
        "final_output": "",
    }
    state.update(overrides)
    return state


class _QueueHarness:
    """在临时库上创建/注入 effect 队列，退出时恢复单例。"""

    def __init__(self, db: Path) -> None:
        self.db = db
        self.queue = EffectQueue(db)

    def __enter__(self) -> EffectQueue:
        effects.set_effect_queue(self.queue)
        return self.queue

    def __exit__(self, *exc: Any) -> None:
        effects.set_effect_queue(None)
        self.queue.close_sync()


# ---------------------------------------------------------------------------
# 一、notify_node：完成通知收敛
# ---------------------------------------------------------------------------


def test_done_with_final_output_sends_one_notification(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    sent = _patch_common(monkeypatch)
    with _QueueHarness(tmp_path / "effects.sqlite"):
        run(orch.notify_node(_notify_state(final_output="整理完成，共 3 个文件")))

    notifications = _notifications(sent)
    assert len(notifications) == 1
    assert notifications[0]["data"]["notification_type"] == "task_done"
    assert notifications[0]["data"]["content"] == "整理完成，共 3 个文件"


def test_done_without_final_output_sends_no_notification(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    sent = _patch_common(monkeypatch)
    with _QueueHarness(tmp_path / "effects.sqlite"):
        run(orch.notify_node(_notify_state(final_output="")))

    assert _notifications(sent) == []


def test_budget_exceeded_sends_no_task_done(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    sent = _patch_common(monkeypatch)
    with _QueueHarness(tmp_path / "effects.sqlite"):
        run(orch.notify_node(
            _notify_state(final_output="预算用完前的部分输出", budget_exceeded=True)
        ))

    types = [event["data"]["notification_type"] for event in _notifications(sent)]
    assert "task_done" not in types


# ---------------------------------------------------------------------------
# 二、waiting_input / error
# ---------------------------------------------------------------------------


def test_waiting_input_emits_one_notification(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    sent = _patch_common(monkeypatch)
    monkeypatch.setattr(orch, "_get_task_graph", lambda: _FakeGraph({"__interrupt__": True}))

    async def _empty_context(*args: Any, **kwargs: Any) -> list[dict[str, str]]:
        return []

    monkeypatch.setattr(orch, "_load_short_term_context", _empty_context)

    ctx = orch.TaskRunContext(
        task_id=202,
        agent_id=5,
        user_id=7,
        command_mode="plan",
        workspace_path="ws",
        input_text="做个计划",
        agent_config=_agent_config(),
        session_id="sess-202",
        run_id="run-202",
    )
    orch._running_tasks[202] = ctx
    try:
        with _QueueHarness(tmp_path / "effects.sqlite"):
            run(orch._run_task_graph(ctx))
    finally:
        orch._stop_run_heartbeat(202)
        orch._running_tasks.pop(202, None)
        orch._task_handles.pop(202, None)

    notifications = _notifications(sent)
    assert len(notifications) == 1
    assert notifications[0]["data"]["notification_type"] == "waiting_input"


def test_task_error_emits_one_notification(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    sent = _patch_common(monkeypatch)
    ctx = orch.TaskRunContext(
        task_id=303,
        agent_id=5,
        user_id=7,
        command_mode="goal",
        workspace_path="ws",
        input_text="x",
        agent_config=_agent_config(),
        session_id="sess-303",
        run_id="run-303",
    )
    orch._running_tasks[303] = ctx
    try:
        with _QueueHarness(tmp_path / "effects.sqlite"):
            run(orch._handle_task_error(ctx, RuntimeError("boom")))
    finally:
        orch._running_tasks.pop(303, None)

    notifications = _notifications(sent)
    assert len(notifications) == 1
    assert notifications[0]["data"]["notification_type"] == "agent_error"


# ---------------------------------------------------------------------------
# 三、同任务同类型 10 分钟去重
# ---------------------------------------------------------------------------


def test_same_task_retried_three_times_sends_one_notification(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """同一任务连续重试 3 次（同类型）仍只发 1 条通知（V7 ⑥）。"""
    sent = _patch_common(monkeypatch)
    state = _notify_state(task_id=405, final_output="完成")

    with _QueueHarness(tmp_path / "effects.sqlite"):
        run(orch.notify_node(state))
        run(orch.notify_node(state))
        run(orch.notify_node(state))

    notifications = _notifications(sent)
    assert len(notifications) == 1, "同任务同类型 3 次只允许 1 条通知"
    assert notifications[0]["data"]["notification_type"] == "task_done"


def test_same_type_deduped_within_bucket_and_resent_next_bucket(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    sent = _patch_common(monkeypatch)
    state = _notify_state(task_id=404, final_output="完成")

    with _QueueHarness(tmp_path / "effects.sqlite"):
        run(orch.notify_node(state))
        run(orch.notify_node(state))
        assert len(_notifications(sent)) == 1, "同一 10 分钟桶内 only 1 条"

        base = int(orch.time.time())
        # 跨到下一个桶（>600s）
        monkeypatch.setattr(orch.time, "time", lambda: base + 601)
        run(orch.notify_node(state))

    notifications = _notifications(sent)
    assert len(notifications) == 2, "下一桶可再次提醒"
    assert all(
        event["data"]["notification_type"] == "task_done" for event in notifications
    )


def test_notification_callback_payload_skips_tts_events() -> None:
    """TTS 事件没有 notification_type/title/content，不得落 notifications（否则 Java 400）。"""
    tts_event = {
        "type": "tts_request",
        "data": {"text": "任务完成", "agent_id": 1, "session_id": "s"},
    }
    assert (
        orch._notification_callback_payload(
            tts_event, task_id=11, user_id=22, key="11:tts_done:0"
        )
        is None
    )

    note_event = {
        "type": "notification",
        "data": {
            "notification_type": "task_done",
            "title": "任务完成",
            "content": "结果摘要",
            "agent_id": 1,
        },
    }
    payload = orch._notification_callback_payload(
        note_event, task_id=11, user_id=22, key="11:task_done:0"
    )
    assert payload is not None
    assert payload["type"] == "task_done"
    assert payload["title"] == "任务完成"
    assert payload["content"] == "结果摘要"
    assert payload["task_id"] == 11
    assert len(payload["request_id"]) <= 36
