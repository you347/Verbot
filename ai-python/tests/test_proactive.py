from __future__ import annotations

import asyncio
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest

from app.core.config import settings
from app.core import orchestrator as orch
from app.schemas.internal import AgentConfig, TaskExecuteRequest
from app.services.proactive import (
    ProactiveService,
    build_reminder_text,
    build_task_note_entry,
    compute_reminder_at,
)
from app.tools import daymind_tools


class _Clock:
    def __init__(self, value: datetime) -> None:
        self.value = value

    def __call__(self) -> datetime:
        return self.value


class _FakeConnectionManager:
    def __init__(self, *, online: bool = False) -> None:
        self.online = online
        self.sent: list[tuple[int, dict]] = []

    def is_user_online(self, user_id: int) -> bool:
        return self.online

    async def send_to_user(self, user_id: int, message: dict) -> int:
        if not self.online:
            return 0
        self.sent.append((user_id, message))
        return 1


def _run(coro):
    return asyncio.run(coro)


def _task(**overrides) -> dict:
    completed = datetime(2026, 11, 27, 12, 0, tzinfo=timezone.utc)
    task = {
        "task_id": 101,
        "run_id": "run-101",
        "user_id": 1,
        "agent_id": 7,
        "agent_name": "测试 Agent",
        "session_id": "session-1",
        "title": "整理季度复盘",
        "status": "done",
        "result_summary": "已整理三条结论并生成复盘文档。",
        "started_at": (completed - timedelta(minutes=5)).isoformat(),
        "completed_at": completed.isoformat(),
    }
    task.update(overrides)
    return task


@pytest.fixture(autouse=True)
def _pin_proactive_outbox_disabled(monkeypatch: pytest.MonkeyPatch) -> None:
    """K-A12：回归用例固定旧直发路径（开关默认 false），不受部署 .env 漂移影响。"""
    monkeypatch.setattr(settings, "proactive_use_outbox", False)


@pytest.fixture
def proactive_settings(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(settings, "proactive_enabled", True)
    monkeypatch.setattr(settings, "proactive_reminder_min_minutes", 18)
    monkeypatch.setattr(settings, "proactive_reminder_max_minutes", 48)
    monkeypatch.setattr(settings, "proactive_care_after_minutes", 60)
    monkeypatch.setattr(settings, "proactive_care_cooldown_minutes", 60)
    monkeypatch.setattr(settings, "proactive_max_note_entries", 20)


def test_compute_reminder_at_uses_18_to_48_minutes() -> None:
    completed = datetime(2026, 11, 27, 12, 0, tzinfo=timezone.utc)
    assert compute_reminder_at(completed, rng=lambda: 0.0) == completed + timedelta(minutes=18)
    assert compute_reminder_at(completed, rng=lambda: 1.0) == completed + timedelta(minutes=48)
    assert compute_reminder_at(completed, rng=lambda: 0.5) == completed + timedelta(minutes=33)


def test_note_and_reminder_include_status_problem_and_suggestion() -> None:
    task = _task(
        status="error",
        result_summary="",
        error="文件权限不足",
        next_steps="改用工作区目录后重试。",
    )
    note = build_task_note_entry(task, datetime(2026, 11, 27, 12, 0, tzinfo=timezone.utc))
    assert "状态：失败" in note
    assert "问题：文件权限不足" in note
    assert "建议：改用工作区目录后重试。" in note
    assert "task_id=101" in note

    reminder = build_reminder_text(task)
    assert "整理季度复盘" in reminder
    assert "文件权限不足" not in reminder
    assert "改用工作区目录后重试。" in reminder


def test_task_finish_writes_note_and_is_idempotent(tmp_path: Path, proactive_settings) -> None:
    clock = _Clock(datetime(2026, 11, 27, 12, 0, tzinfo=timezone.utc))
    service = ProactiveService(
        state_path=tmp_path / "state.json",
        notes_dir=tmp_path / "notes",
        clock=clock,
        rng=lambda: 0.5,
    )
    task = _task()

    _run(service.on_task_finished(task))
    _run(service.on_task_finished(task))

    state = service._state
    assert len(state["reminders"]) == 1
    reminder = state["reminders"]["1"]
    assert reminder["due_at"] == "2026-11-27T12:33:00+00:00"
    assert reminder["status"] == "pending"
    assert state["completed"]["101:run-101"] == "2026-11-27T12:00:00+00:00"

    note = (tmp_path / "notes" / "user-1.md").read_text(encoding="utf-8")
    assert note.count("## 2026-11-27") == 1
    assert "现状：已整理三条结论并生成复盘文档。" in note
    assert "问题：未见明确阻塞。" in note
    assert "建议：先复核产出与关键结论" in note


def test_service_start_and_stop(tmp_path: Path, proactive_settings) -> None:
    service = ProactiveService(state_path=tmp_path / "state.json", notes_dir=tmp_path / "notes")

    async def scenario() -> None:
        await service.start()
        assert service._loop_task is not None
        await service.stop()
        assert service._loop_task is None

    _run(scenario())


def test_note_failure_keeps_reminder_but_allows_retry(tmp_path: Path, proactive_settings, monkeypatch) -> None:
    service = ProactiveService(state_path=tmp_path / "state.json", notes_dir=tmp_path / "notes")

    async def fail_note(*args, **kwargs):
        raise OSError("disk full")

    monkeypatch.setattr(service, "_append_note", fail_note)
    _run(service.on_task_finished(_task()))

    assert "101:run-101" not in service._state["completed"]
    assert service._state["reminders"]["1"]["status"] == "pending"


def test_newer_task_replaces_pending_review_and_notes_keep_history(
    tmp_path: Path, proactive_settings, monkeypatch
) -> None:
    monkeypatch.setattr(settings, "proactive_max_note_entries", 2)
    clock = _Clock(datetime(2026, 11, 27, 12, 0, tzinfo=timezone.utc))
    service = ProactiveService(
        state_path=tmp_path / "state.json",
        notes_dir=tmp_path / "notes",
        clock=clock,
        rng=lambda: 0.5,
    )

    _run(service.on_task_finished(_task(task_id=101, run_id="run-101", title="第一个任务")))
    clock.value += timedelta(minutes=10)
    _run(service.on_task_finished(_task(task_id=102, run_id="run-102", title="第二个任务")))
    clock.value += timedelta(minutes=10)
    _run(service.on_task_finished(_task(task_id=103, run_id="run-103", title="第三个任务")))

    reminder = service._state["reminders"]["1"]
    assert reminder["task_id"] == 103
    assert reminder["title"] == "第三个任务"
    note = (tmp_path / "notes" / "user-1.md").read_text(encoding="utf-8")
    assert note.count("## 2026-11-27") == 2
    assert "第三个任务" in note
    assert "第二个任务" in note
    assert "第一个任务" not in note


def test_dispatch_due_creates_daymind_reminder_once(tmp_path: Path, proactive_settings, monkeypatch) -> None:
    clock = _Clock(datetime(2026, 11, 27, 12, 0, tzinfo=timezone.utc))
    service = ProactiveService(
        state_path=tmp_path / "state.json",
        notes_dir=tmp_path / "notes",
        clock=clock,
        rng=lambda: 0.5,
    )
    calls = []

    async def fake_create(**kwargs):
        calls.append(kwargs)
        return {"id": "daymind-1"}

    monkeypatch.setattr(daymind_tools, "create_daymind_reminder", fake_create)
    _run(service.on_task_finished(_task()))
    clock.value = datetime(2026, 11, 27, 12, 33, tzinfo=timezone.utc)

    _run(service.dispatch_due())
    _run(service.dispatch_due())

    assert len(calls) == 1
    assert calls[0]["title"] == "任务回顾：整理季度复盘"
    assert "verbot-proactive:101:run-101" in calls[0]["description"]
    assert service._state["reminders"]["1"]["status"] == "delivered"


def test_dispatch_due_falls_back_to_ws_when_daymind_unavailable(
    tmp_path: Path, proactive_settings, monkeypatch
) -> None:
    clock = _Clock(datetime(2026, 11, 27, 12, 0, tzinfo=timezone.utc))
    service = ProactiveService(
        state_path=tmp_path / "state.json",
        notes_dir=tmp_path / "notes",
        clock=clock,
        rng=lambda: 0.5,
    )
    manager = _FakeConnectionManager(online=True)
    monkeypatch.setattr("app.routers.ws.get_connection_manager", lambda: manager)

    async def unavailable(**kwargs):
        raise RuntimeError("daymind offline")

    monkeypatch.setattr(daymind_tools, "create_daymind_reminder", unavailable)
    _run(service.on_task_finished(_task()))
    clock.value = datetime(2026, 11, 27, 12, 33, tzinfo=timezone.utc)

    _run(service.dispatch_due())

    assert len(manager.sent) == 1
    user_id, event = manager.sent[0]
    assert user_id == 1
    assert event["type"] == "notification"
    assert event["data"]["notification_type"] == "task_review"
    assert "整理季度复盘" in event["data"]["content"]
    assert service._state["reminders"]["1"]["status"] == "delivered"


def test_offline_fallback_retries_until_user_is_online(
    tmp_path: Path, proactive_settings, monkeypatch
) -> None:
    clock = _Clock(datetime(2026, 11, 27, 12, 0, tzinfo=timezone.utc))
    service = ProactiveService(
        state_path=tmp_path / "state.json",
        notes_dir=tmp_path / "notes",
        clock=clock,
        rng=lambda: 0.5,
    )
    manager = _FakeConnectionManager(online=False)
    monkeypatch.setattr("app.routers.ws.get_connection_manager", lambda: manager)

    async def unavailable(**kwargs):
        raise RuntimeError("daymind offline")

    monkeypatch.setattr(daymind_tools, "create_daymind_reminder", unavailable)
    _run(service.on_task_finished(_task()))
    clock.value = datetime(2026, 11, 27, 12, 33, tzinfo=timezone.utc)
    _run(service.dispatch_due())
    assert service._state["reminders"]["1"]["status"] == "pending"
    assert service._state["reminders"]["1"]["attempts"] == 1

    manager.online = True
    clock.value += timedelta(seconds=31)
    _run(service.dispatch_due())
    assert service._state["reminders"]["1"]["status"] == "delivered"
    assert len(manager.sent) == 1


def test_care_reminder_waits_one_hour_and_respects_cooldown(
    tmp_path: Path, proactive_settings, monkeypatch
) -> None:
    started = datetime(2026, 11, 27, 12, 0, tzinfo=timezone.utc)
    clock = _Clock(started)
    service = ProactiveService(state_path=tmp_path / "state.json", notes_dir=tmp_path / "notes", clock=clock)
    manager = _FakeConnectionManager(online=True)
    monkeypatch.setattr("app.routers.ws.get_connection_manager", lambda: manager)

    _run(service.on_task_started(_task(started_at=started.isoformat())))
    clock.value = started + timedelta(minutes=59)
    _run(service._dispatch_care_reminders())
    assert manager.sent == []

    clock.value = started + timedelta(minutes=61)
    _run(service._dispatch_care_reminders())
    assert len(manager.sent) == 1
    assert manager.sent[0][1]["type"] == "tts_request"
    assert manager.sent[0][1]["data"]["scene"] == "status_change"

    clock.value = started + timedelta(minutes=62)
    _run(service._dispatch_care_reminders())
    assert len(manager.sent) == 1


def test_care_reminder_stays_silent_when_user_offline(
    tmp_path: Path, proactive_settings, monkeypatch
) -> None:
    started = datetime(2026, 11, 27, 12, 0, tzinfo=timezone.utc)
    clock = _Clock(started + timedelta(minutes=61))
    service = ProactiveService(state_path=tmp_path / "state.json", notes_dir=tmp_path / "notes", clock=clock)
    manager = _FakeConnectionManager(online=False)
    monkeypatch.setattr("app.routers.ws.get_connection_manager", lambda: manager)

    _run(service.on_task_started(_task(started_at=started.isoformat())))
    _run(service._dispatch_care_reminders())

    assert manager.sent == []
    assert service._state["care"] == {}


def test_pending_reminder_survives_service_restart(tmp_path: Path, proactive_settings) -> None:
    clock = _Clock(datetime(2026, 11, 27, 12, 0, tzinfo=timezone.utc))
    first = ProactiveService(
        state_path=tmp_path / "state.json",
        notes_dir=tmp_path / "notes",
        clock=clock,
        rng=lambda: 0.5,
    )
    _run(first.on_task_finished(_task()))

    second = ProactiveService(state_path=tmp_path / "state.json", notes_dir=tmp_path / "notes", clock=clock)
    _run(second._load())

    assert second._state["reminders"]["1"]["status"] == "pending"
    assert second._state["reminders"]["1"]["due_at"] == "2026-11-27T12:33:00+00:00"


def test_daymind_reminder_posts_idempotent_notification(monkeypatch) -> None:
    monkeypatch.setenv("DAYMIND_API_KEY", "test-key")
    calls = []

    async def fake_request(method, path, payload=None):
        calls.append((method, path, payload))
        return {"id": "existing"}

    monkeypatch.setattr(daymind_tools, "_request", fake_request)
    result = _run(
        daymind_tools.create_daymind_reminder(
            title="任务回顾",
            description="body",
            reminder_at=datetime(2026, 11, 27, 12, 33, tzinfo=timezone.utc),
            dedupe_marker="[verbot-proactive:101:run-101]",
        )
    )

    assert result["id"] == "existing"
    assert len(calls) == 1
    method, path, payload = calls[0]
    assert (method, path) == ("POST", "/api/notifications")
    assert payload["dedupeKey"] == "verbot-proactive:101:run-101"


def test_daymind_reminder_builds_notification_payload(monkeypatch) -> None:
    monkeypatch.setenv("DAYMIND_API_KEY", "test-key")
    calls = []

    async def fake_request(method, path, payload=None):
        calls.append((method, path, payload))
        return {"id": "created"}

    monkeypatch.setattr(daymind_tools, "_request", fake_request)
    reminder_at = datetime(2026, 11, 27, 12, 33, tzinfo=timezone.utc)
    _run(
        daymind_tools.create_daymind_reminder(
            title="任务回顾：整理季度复盘",
            description="body",
            reminder_at=reminder_at,
            dedupe_marker="[verbot-proactive:101:run-101]",
        )
    )

    method, path, payload = calls[-1]
    assert (method, path) == ("POST", "/api/notifications")
    assert payload["title"] == "任务回顾：整理季度复盘"
    assert payload["body"] == "body"
    assert payload["level"] == "info"
    assert payload["expiresAt"] == "2026-11-28T12:33:00+00:00"
    assert "date" not in payload
    assert "reminderAt" not in payload


def test_disabled_service_is_noop(tmp_path: Path, monkeypatch) -> None:
    monkeypatch.setattr(settings, "proactive_enabled", False)
    service = ProactiveService(state_path=tmp_path / "state.json", notes_dir=tmp_path / "notes")

    _run(service.on_task_finished(_task()))

    assert service._state["reminders"] == {}
    assert not (tmp_path / "state.json").exists()


class _RecordingProactiveService:
    def __init__(self) -> None:
        self.started: list[dict] = []
        self.finished: list[dict] = []

    async def on_task_started(self, task: dict) -> None:
        self.started.append(task)

    async def on_task_finished(self, task: dict) -> None:
        self.finished.append(task)


class _ProactiveJavaClient:
    async def report_task_status(self, task_id: int, **kwargs) -> dict:
        return {}

    async def report_work_report(self, report) -> dict:
        return {}


@pytest.fixture
def proactive_spy(monkeypatch: pytest.MonkeyPatch) -> _RecordingProactiveService:
    service = _RecordingProactiveService()
    monkeypatch.setattr("app.services.proactive.get_proactive_service", lambda: service)
    return service


def _agent_config() -> AgentConfig:
    return AgentConfig(id=7, name="测试 Agent", workspace_id=3)


def _persist_state(**overrides) -> dict:
    state = {
        "task_id": 101,
        "run_id": "run-101",
        "agent_id": 7,
        "user_id": 1,
        "session_id": "session-1",
        "command_mode": "goal",
        "agent_config": _agent_config(),
        "input_text": "整理季度复盘",
        "conversation_history": [],
        "final_output": "已整理三条结论。",
        "tool_trace": [],
        "tokens_used": 12,
    }
    state.update(overrides)
    return state


def _patch_persist_dependencies(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(
        "app.services.java_callback.get_java_callback_client",
        lambda: _ProactiveJavaClient(),
    )

    async def noop(**kwargs):
        return None

    monkeypatch.setattr(orch, "_remember_turn", noop)
    monkeypatch.setattr(orch, "_extract_long_term_memories", noop)
    monkeypatch.setattr(orch, "_remember_result_summary", noop)


def test_persist_node_records_proactive_finish(
    monkeypatch: pytest.MonkeyPatch, proactive_spy: _RecordingProactiveService
) -> None:
    _patch_persist_dependencies(monkeypatch)

    _run(orch.persist_node(_persist_state()))

    assert len(proactive_spy.finished) == 1
    task = proactive_spy.finished[0]
    assert task["task_id"] == 101
    assert task["run_id"] == "run-101"
    assert task["status"] == "done"
    assert task["result_summary"] == "已整理三条结论。"
    assert task["work_report"]["summary"] == "已整理三条结论。"


def test_isolated_persist_does_not_record_proactive_finish(
    monkeypatch: pytest.MonkeyPatch, proactive_spy: _RecordingProactiveService
) -> None:
    _patch_persist_dependencies(monkeypatch)

    _run(orch.persist_node(_persist_state(context_isolated=True)))

    assert proactive_spy.finished == []


def test_submit_task_records_proactive_start(
    monkeypatch: pytest.MonkeyPatch, proactive_spy: _RecordingProactiveService
) -> None:
    async def noop(*args, **kwargs):
        return None

    monkeypatch.setattr(orch, "_validate_mandate", noop)
    monkeypatch.setattr(orch, "_remember_ctx_breadcrumb", noop)
    monkeypatch.setattr("app.core.steer.ensure_run", noop)
    monkeypatch.setattr(orch, "_register_agent_workspace", lambda *args, **kwargs: None)
    monkeypatch.setattr(orch, "_run_task_graph", noop)
    payload = TaskExecuteRequest(
        task_id=9101,
        agent_id=7,
        user_id=1,
        session_id="session-start",
        run_id="run-start",
        agent_config=_agent_config(),
        input_text="开始一个任务",
        command_mode="goal",
        workspace_path=str(Path(__file__).resolve().parents[1]),
    )

    try:
        _run(orch.submit_task(payload))
    finally:
        orch._running_tasks.pop(payload.task_id, None)
        orch._task_handles.pop(payload.task_id, None)

    assert len(proactive_spy.started) == 1
    task = proactive_spy.started[0]
    assert task["task_id"] == 9101
    assert task["run_id"] == "run-start"
    assert task["title"] == "开始一个任务"
    assert task["started_at"]


def test_task_error_records_proactive_finish(
    monkeypatch: pytest.MonkeyPatch, proactive_spy: _RecordingProactiveService
) -> None:
    async def noop(*args, **kwargs):
        return None

    monkeypatch.setattr(orch, "_emit_semantic_event", noop)
    monkeypatch.setattr(orch, "_emit_agent_status_with_pet", noop)
    monkeypatch.setattr(orch, "_emit_persistent_notify", noop)
    monkeypatch.setattr(orch, "_emit_tts_request_for", noop)
    monkeypatch.setattr(orch, "_stop_run_heartbeat", lambda *args, **kwargs: None)
    monkeypatch.setattr(orch, "_clear_ctx_breadcrumb", noop)
    monkeypatch.setattr("app.core.steer.end_run", noop)
    monkeypatch.setattr(
        "app.services.java_callback.get_java_callback_client",
        lambda: _ProactiveJavaClient(),
    )
    ctx = orch.TaskRunContext(
        task_id=9102,
        agent_id=7,
        user_id=1,
        command_mode="goal",
        workspace_path="ws",
        input_text="失败任务",
        agent_config=_agent_config(),
        session_id="session-error",
        run_id="run-error",
    )
    orch._running_tasks[ctx.task_id] = ctx

    _run(orch._handle_task_error(ctx, RuntimeError("boom")))

    assert len(proactive_spy.finished) == 1
    task = proactive_spy.finished[0]
    assert task["status"] == "error"
    assert "boom" in task["error"]
    assert ctx.task_id not in orch._running_tasks


def test_cancelled_task_records_proactive_finish(
    monkeypatch: pytest.MonkeyPatch, proactive_spy: _RecordingProactiveService
) -> None:
    async def noop(*args, **kwargs):
        return None

    monkeypatch.setattr("app.core.state.set_agent_status", noop)
    monkeypatch.setattr(orch, "_stop_run_heartbeat", lambda *args, **kwargs: None)
    monkeypatch.setattr(orch, "_clear_ctx_breadcrumb", noop)
    monkeypatch.setattr("app.core.steer.end_run", noop)
    ctx = orch.TaskRunContext(
        task_id=9103,
        agent_id=7,
        user_id=1,
        command_mode="goal",
        workspace_path="ws",
        input_text="取消任务",
        agent_config=_agent_config(),
        session_id="session-cancel",
        run_id="run-cancel",
    )

    _run(orch._mark_task_cancelled(ctx))

    assert len(proactive_spy.finished) == 1
    assert proactive_spy.finished[0]["status"] == "cancelled"
    assert proactive_spy.finished[0]["result_summary"] == "任务已停止。"


def test_plan_rejected_records_proactive_finish(
    monkeypatch: pytest.MonkeyPatch, proactive_spy: _RecordingProactiveService
) -> None:
    async def noop(*args, **kwargs):
        return None

    monkeypatch.setattr(orch, "_emit_conversation_message", noop)
    monkeypatch.setattr(orch, "_emit_persistent_notify", noop)
    monkeypatch.setattr("app.core.state.set_agent_status", noop)

    _run(orch.plan_rejected_node(_persist_state(task_id=9104, run_id="run-rejected")))

    assert len(proactive_spy.finished) == 1
    task = proactive_spy.finished[0]
    assert task["status"] == "cancelled"
    assert "拒绝" in task["error"]
    assert task["next_steps"] == "如需继续，请调整或重新生成计划。"
