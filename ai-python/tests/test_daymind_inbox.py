"""DayMind 到期提醒 → Autonomy Inbox 单测。"""

from __future__ import annotations

import asyncio
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import pytest

from app.core.config import settings
from app.services.daymind_inbox import DayMindInboxService

NOW = datetime(2026, 11, 29, 2, 0, tzinfo=timezone.utc)


class _Client:
    def __init__(self) -> None:
        self.calls: list[dict[str, Any]] = []
        self.fail_next = False

    async def create_event(self, **kwargs: Any) -> dict[str, Any]:
        self.calls.append(kwargs)
        if self.fail_next:
            self.fail_next = False
            raise RuntimeError("java down")
        return {"deduplicated": False}


def _configure(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    monkeypatch.setattr(settings, "autonomy_enabled", True)
    monkeypatch.setattr(settings, "daymind_inbox_enabled", True)
    monkeypatch.setattr(settings, "daymind_inbox_user_id", 7)
    monkeypatch.setattr(settings, "daymind_inbox_goal_id", 10)
    monkeypatch.setattr(settings, "daymind_inbox_agent_id", 3)
    monkeypatch.setattr(settings, "daymind_inbox_lookback_minutes", 10)
    monkeypatch.setattr(settings, "daymind_inbox_window_minutes", 5)
    monkeypatch.setattr(settings, "daymind_inbox_grace_minutes", 10)


def _service(tmp_path: Path, tasks: list[dict[str, Any]], client: _Client) -> DayMindInboxService:
    async def _fetch() -> list[dict[str, Any]]:
        return tasks

    return DayMindInboxService(
        state_path=tmp_path / "daymind-inbox.json",
        clock=lambda: NOW,
        fetcher=_fetch,
        inbox_client=client,
    )


def test_disabled_without_binding_does_not_fetch(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    _configure(monkeypatch, tmp_path)
    monkeypatch.setattr(settings, "daymind_inbox_goal_id", 0)
    called = False

    async def _fetch():
        nonlocal called
        called = True
        return []

    service = DayMindInboxService(state_path=tmp_path / "state.json", fetcher=_fetch, inbox_client=_Client())
    result = asyncio.run(service.poll_due())
    assert result["enabled"] is False
    assert called is False


def test_due_task_enqueues_and_second_poll_dedupes(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    _configure(monkeypatch, tmp_path)
    tasks = [{"id": "dm-1", "title": "提醒", "reminderAt": "2026-11-29T02:00:00+00:00", "completed": False}]
    client = _Client()
    service = _service(tmp_path, tasks, client)

    first = asyncio.run(service.poll_due())
    second = asyncio.run(service.poll_due())

    assert first["created"] == 1
    assert second["deduplicated"] == 1
    assert len(client.calls) == 1
    call = client.calls[0]
    assert call["event_type"] == "daymind_reminder_due"
    assert call["source"] == "daymind"
    assert call["source_id"] == "task:dm-1:reminder:2026-11-29T02:00:00+00:00"
    assert call["payload"]["goal_id"] == 10
    assert call["payload"]["agent_id"] == 3
    assert call["payload"]["risk"] == "low"


def test_completed_and_outside_window_are_skipped(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    _configure(monkeypatch, tmp_path)
    tasks = [
        {"id": "done", "reminderAt": "2026-11-29T02:00:00+00:00", "completed": True},
        {"id": "future", "reminderAt": "2026-11-29T03:00:00+00:00", "completed": False},
        {"id": "old", "reminderAt": "2026-11-29T01:00:00+00:00", "completed": False},
    ]
    client = _Client()
    result = asyncio.run(_service(tmp_path, tasks, client).poll_due())
    assert result["created"] == 0
    assert result["skipped"] == 3
    assert client.calls == []


def test_rescheduled_reminder_creates_new_event(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    _configure(monkeypatch, tmp_path)
    tasks = [{"id": "dm-1", "title": "提醒", "reminderAt": "2026-11-29T02:00:00+00:00", "completed": False}]
    client = _Client()
    service = _service(tmp_path, tasks, client)
    asyncio.run(service.poll_due())
    tasks[0]["reminderAt"] = "2026-11-29T02:03:00+00:00"

    result = asyncio.run(service.poll_due())

    assert result["created"] == 1
    assert len(client.calls) == 2
    assert client.calls[1]["source_id"] != client.calls[0]["source_id"]


def test_failed_enqueue_is_not_marked_seen(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    _configure(monkeypatch, tmp_path)
    tasks = [{"id": "dm-1", "title": "提醒", "reminderAt": "2026-11-29T02:00:00+00:00", "completed": False}]
    client = _Client()
    client.fail_next = True
    service = _service(tmp_path, tasks, client)

    first = asyncio.run(service.poll_due())
    second = asyncio.run(service.poll_due())

    assert first["failed"] == 1
    assert second["created"] == 1
    assert len(client.calls) == 2


def test_concurrent_poll_due_is_serialized(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    """同进程并发扫描必须串行：同一提醒只入队一次，不因临时文件撞名失败。"""
    _configure(monkeypatch, tmp_path)
    tasks = [{"id": "dm-c", "title": "并发提醒", "reminderAt": "2026-11-29T02:00:00+00:00", "completed": False}]
    client = _Client()
    service = _service(tmp_path, tasks, client)

    async def _run() -> list[dict[str, Any]]:
        return await asyncio.gather(service.poll_due(), service.poll_due())

    results = asyncio.run(_run())
    assert len(client.calls) == 1, "并发扫描不得重复入队"
    assert sum(int(r.get("created") or 0) for r in results) == 1
    assert sum(int(r.get("deduplicated") or 0) for r in results) == 1
