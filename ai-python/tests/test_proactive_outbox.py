"""K-A12：proactive → Java Outbox 适配（fake client / fake sender，零真实依赖）。"""

from __future__ import annotations

import asyncio
import re
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest

from app.core.config import settings
from app.services import kernel_outbox
from app.services.kernel_outbox import (
    KernelOutboxClient,
    KernelOutboxError,
    OutboxDispatcher,
    build_proactive_dedupe_key,
)
from app.services.proactive import ProactiveService
from app.tools import daymind_tools

UTC = timezone.utc


class _Clock:
    def __init__(self, value: datetime) -> None:
        self.value = value

    def __call__(self) -> datetime:
        return self.value


class _FakeOutboxClient:
    """内存 outbox：模拟 Java 的 dedupe/status/mark 语义（不触网）。"""

    def __init__(self, *, fail_enqueue: bool = False) -> None:
        self.fail_enqueue = fail_enqueue
        self.messages: dict[str, dict] = {}
        self.enqueue_calls: list[dict] = []
        self.sent: list[int] = []
        self.failed: list[tuple[int, str, bool]] = []
        self._seq = 0

    async def enqueue_message(self, **kwargs):
        self.enqueue_calls.append(dict(kwargs))
        if self.fail_enqueue:
            raise KernelOutboxError("fake java unavailable")
        key = kwargs["dedupe_key"]
        if key in self.messages:
            return {"deduplicated": True, "message": dict(self.messages[key])}
        self._seq += 1
        message = {"id": self._seq, "status": "pending", **kwargs}
        self.messages[key] = message
        return {"deduplicated": False, "message": dict(message)}

    async def list_due(self, *, status: str = "pending", limit: int = 20):
        return [
            dict(message)
            for message in self.messages.values()
            if message.get("status") == status
        ][:limit]

    def _find(self, message_id: int) -> dict:
        for message in self.messages.values():
            if int(message.get("id") or 0) == int(message_id):
                return message
        raise AssertionError(f"unknown message id: {message_id}")

    async def mark_sent(self, message_id: int, *, sent_at=None):
        message = self._find(message_id)
        message["status"] = "sent"
        self.sent.append(int(message_id))
        return dict(message)

    async def mark_failed(
        self,
        message_id: int,
        *,
        error_message: str,
        retryable: bool = True,
        retry_after_seconds=None,
    ):
        message = self._find(message_id)
        message["status"] = "failed"
        self.failed.append((int(message_id), error_message, retryable))
        return dict(message)

    def only_message(self) -> dict:
        assert len(self.messages) == 1
        return next(iter(self.messages.values()))


class _FakeConnectionManager:
    def __init__(self, *, online: bool = True) -> None:
        self.online = online
        self.sent: list[tuple[int, dict]] = []

    def is_user_online(self, user_id: int) -> bool:
        return self.online

    async def send_to_user(self, user_id: int, message: dict) -> int:
        if not self.online:
            return 0
        self.sent.append((user_id, message))
        return 1


class _RecordingSender:
    """记录调用的渠道 sender（一个实例只服务一个 channel，不做跨渠道回退）。"""

    def __init__(self, channel: str, error: Exception | None = None) -> None:
        self.channel = channel
        self.error = error
        self.calls: list[dict] = []

    async def send(self, message: dict) -> None:
        self.calls.append(message)
        if self.error is not None:
            raise self.error


def _router(*senders: _RecordingSender) -> kernel_outbox.ChannelSenderRouter:
    return kernel_outbox.ChannelSenderRouter(senders)


def _run(coro):
    return asyncio.run(coro)


def _task(**overrides) -> dict:
    completed = datetime(2026, 11, 27, 12, 0, tzinfo=UTC)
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
def _outbox_flags(monkeypatch: pytest.MonkeyPatch):
    """默认开启新路径；单独用例可覆盖为关闭。"""
    monkeypatch.setattr(settings, "proactive_enabled", True)
    monkeypatch.setattr(settings, "proactive_use_outbox", True)
    monkeypatch.setattr(settings, "autonomy_enabled", True)
    monkeypatch.setattr(settings, "proactive_reminder_min_minutes", 18)
    monkeypatch.setattr(settings, "proactive_reminder_max_minutes", 48)
    monkeypatch.setattr(settings, "proactive_care_after_minutes", 60)
    monkeypatch.setattr(settings, "proactive_care_cooldown_minutes", 60)
    monkeypatch.setattr(settings, "proactive_max_note_entries", 20)
    monkeypatch.setattr(settings, "proactive_poll_seconds", 5)
    kernel_outbox.reset_kernel_outbox_for_tests()
    yield
    kernel_outbox.reset_kernel_outbox_for_tests()


def _service(tmp_path: Path, *, clock: _Clock, client) -> ProactiveService:
    return ProactiveService(
        state_path=tmp_path / "state.json",
        notes_dir=tmp_path / "notes",
        clock=clock,
        rng=lambda: 0.5,
        outbox_client=client,
    )


def _seed_message(
    fake: _FakeOutboxClient,
    *,
    expires_at: datetime,
    next_attempt_at: datetime,
    body: str = "回顾一下《整理季度复盘》：已整理三条结论并生成复盘文档。 建议：先复核。 要现在继续吗？",
) -> dict:
    _run(
        fake.enqueue_message(
            user_id=1,
            channel="daymind",
            priority="low",
            title="任务回顾：整理季度复盘",
            body=body,
            dedupe_key="a" * 64,
            next_attempt_at=next_attempt_at,
            expires_at=expires_at,
            related_task_id=101,
        )
    )
    return fake.only_message()


def test_switch_off_keeps_legacy_direct_delivery(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(settings, "proactive_use_outbox", False)
    clock = _Clock(datetime(2026, 11, 27, 12, 0, tzinfo=UTC))
    fake = _FakeOutboxClient()
    service = _service(tmp_path, clock=clock, client=fake)
    calls: list[dict] = []

    async def fake_create(**kwargs):
        calls.append(kwargs)
        return {"id": "daymind-1"}

    monkeypatch.setattr(daymind_tools, "create_daymind_reminder", fake_create)

    _run(service.on_task_finished(_task()))
    clock.value = datetime(2026, 11, 27, 12, 33, tzinfo=UTC)
    _run(service.dispatch_due())

    assert fake.enqueue_calls == []
    assert len(calls) == 1
    assert service._state["reminders"]["1"]["status"] == "delivered"


def test_switch_on_enqueues_once_instead_of_sending(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    clock = _Clock(datetime(2026, 11, 27, 12, 0, tzinfo=UTC))
    fake = _FakeOutboxClient()
    service = _service(tmp_path, clock=clock, client=fake)
    daymind_calls: list[dict] = []

    async def should_not_send(**kwargs):
        daymind_calls.append(kwargs)
        return {"id": "unexpected"}

    monkeypatch.setattr(daymind_tools, "create_daymind_reminder", should_not_send)

    _run(service.on_task_finished(_task()))
    # 任务收口即入队（next_attempt_at=due_at，由 Java 持有到到期）
    assert len(fake.enqueue_calls) == 1
    assert fake.only_message()["status"] == "pending"
    clock.value = datetime(2026, 11, 27, 12, 33, tzinfo=UTC)
    _run(service.dispatch_due())
    _run(service.dispatch_due())  # 已 queued，不重复入队

    assert daymind_calls == []
    assert len(fake.enqueue_calls) == 1
    kwargs = fake.enqueue_calls[0]
    assert kwargs["user_id"] == 1
    assert kwargs["channel"] == "daymind"
    assert kwargs["priority"] == "low"
    assert kwargs["title"] == "任务回顾：整理季度复盘"
    assert "整理季度复盘" in kwargs["body"]
    assert "建议：" in kwargs["body"]
    assert re.fullmatch(r"[0-9a-f]{64}", kwargs["dedupe_key"])
    assert kwargs["related_task_id"] == 101
    assert kwargs["next_attempt_at"] == datetime(2026, 11, 27, 12, 33, tzinfo=UTC)
    assert kwargs["expires_at"] == datetime(2026, 11, 28, 12, 33, tzinfo=UTC)

    reminder = service._state["reminders"]["1"]
    assert reminder["status"] == "queued"
    assert reminder["outbox_id"] == 1
    assert reminder["dedupe_key"] == kwargs["dedupe_key"]
    assert len(fake.messages) == 1


def test_dedupe_key_is_stable_and_compositional() -> None:
    first = build_proactive_dedupe_key(user_id=1, task_id=101, run_id="run-101", kind="review")
    second = build_proactive_dedupe_key(user_id=1, task_id=101, run_id="run-101", kind="review")
    other_run = build_proactive_dedupe_key(user_id=1, task_id=101, run_id="run-102", kind="review")
    other_kind = build_proactive_dedupe_key(user_id=1, task_id=101, run_id="run-101", kind="care")
    assert first == second
    assert re.fullmatch(r"[0-9a-f]{64}", first)
    assert first != other_run
    assert first != other_kind


def test_enqueue_failure_keeps_pending_then_retries(tmp_path: Path) -> None:
    clock = _Clock(datetime(2026, 11, 27, 12, 0, tzinfo=UTC))
    fake = _FakeOutboxClient(fail_enqueue=True)
    service = _service(tmp_path, clock=clock, client=fake)

    _run(service.on_task_finished(_task()))
    reminder = service._state["reminders"]["1"]
    assert reminder["status"] == "pending"
    assert reminder["attempts"] == 1
    assert reminder["last_error"] == "KernelOutboxError"
    assert reminder["next_attempt_at"] == "2026-11-27T12:00:30+00:00"

    fake.fail_enqueue = False
    clock.value += timedelta(seconds=31)
    _run(service.dispatch_due())
    assert service._state["reminders"]["1"]["status"] == "queued"
    assert len(fake.messages) == 1
    # 提前入队时仍由 next_attempt_at 把投递固定到原定 due_at
    assert fake.only_message()["next_attempt_at"] == datetime(2026, 11, 27, 12, 33, tzinfo=UTC)
    assert fake.only_message()["status"] == "pending"


def test_dispatcher_sends_then_marks_sent_once() -> None:
    fake = _FakeOutboxClient()
    message = _seed_message(
        fake,
        next_attempt_at=datetime(2026, 11, 27, 12, 33, tzinfo=UTC),
        expires_at=datetime(2026, 11, 28, 12, 33, tzinfo=UTC),
    )
    clock = _Clock(datetime(2026, 11, 27, 12, 34, tzinfo=UTC))
    sender = _RecordingSender("daymind")
    dispatcher = OutboxDispatcher(client=fake, router=_router(sender), clock=clock)

    _run(dispatcher.dispatch_due())
    _run(dispatcher.dispatch_due())

    assert len(sender.calls) == 1
    assert sender.calls[0]["id"] == message["id"]
    assert fake.sent == [message["id"]]
    assert fake.failed == []
    assert fake.only_message()["status"] == "sent"


def test_dispatcher_routes_daymind_channel_only(monkeypatch: pytest.MonkeyPatch) -> None:
    fake = _FakeOutboxClient()
    message = _seed_message(
        fake,
        next_attempt_at=datetime(2026, 11, 27, 12, 33, tzinfo=UTC),
        expires_at=datetime(2026, 11, 28, 12, 33, tzinfo=UTC),
    )
    clock = _Clock(datetime(2026, 11, 27, 12, 34, tzinfo=UTC))
    manager = _FakeConnectionManager(online=True)
    calls: list[dict] = []

    async def fake_create(**kwargs):
        calls.append(kwargs)
        return {"id": "daymind-1"}

    monkeypatch.setattr(daymind_tools, "create_daymind_reminder", fake_create)
    monkeypatch.setattr("app.routers.ws.get_connection_manager", lambda: manager)

    dispatcher = OutboxDispatcher(client=fake, clock=clock)
    _run(dispatcher.dispatch_due())

    assert len(calls) == 1
    assert calls[0]["title"] == "任务回顾：整理季度复盘"
    assert "整理季度复盘" in calls[0]["description"]
    assert calls[0]["dedupe_marker"] == f"[verbot-outbox:{'a' * 64}]"
    # K-01：channel=daymind 只走 DayMind，不再回退 WS
    assert manager.sent == []
    assert fake.sent == [message["id"]]


def test_dispatcher_daymind_failure_does_not_fall_back_to_ws(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    fake = _FakeOutboxClient()
    message = _seed_message(
        fake,
        next_attempt_at=datetime(2026, 11, 27, 12, 33, tzinfo=UTC),
        expires_at=datetime(2026, 11, 28, 12, 33, tzinfo=UTC),
    )
    clock = _Clock(datetime(2026, 11, 27, 12, 34, tzinfo=UTC))
    manager = _FakeConnectionManager(online=True)

    async def unavailable(**kwargs):
        raise RuntimeError("daymind offline")

    monkeypatch.setattr(daymind_tools, "create_daymind_reminder", unavailable)
    monkeypatch.setattr("app.routers.ws.get_connection_manager", lambda: manager)

    dispatcher = OutboxDispatcher(client=fake, clock=clock)
    _run(dispatcher.dispatch_due())

    assert manager.sent == []
    assert fake.sent == []
    assert len(fake.failed) == 1
    message_id, error, retryable = fake.failed[0]
    assert message_id == message["id"]
    assert retryable is True
    assert "daymind_unavailable:RuntimeError" in error
    assert fake.only_message()["status"] == "failed"


def test_dispatcher_marks_failed_with_sanitized_error(monkeypatch: pytest.MonkeyPatch) -> None:
    fake = _FakeOutboxClient()
    message = _seed_message(
        fake,
        next_attempt_at=datetime(2026, 11, 27, 12, 33, tzinfo=UTC),
        expires_at=datetime(2026, 11, 28, 12, 33, tzinfo=UTC),
    )
    clock = _Clock(datetime(2026, 11, 27, 12, 34, tzinfo=UTC))

    async def unavailable(**kwargs):
        raise RuntimeError("daymind offline")

    monkeypatch.setattr(daymind_tools, "create_daymind_reminder", unavailable)

    dispatcher = OutboxDispatcher(client=fake, clock=clock)
    _run(dispatcher.dispatch_due())

    assert fake.sent == []
    assert len(fake.failed) == 1
    message_id, error, retryable = fake.failed[0]
    assert message_id == message["id"]
    assert retryable is True
    assert "整理季度复盘" not in error
    assert "回顾一下" not in error
    assert len(error) <= 512
    assert fake.only_message()["status"] == "failed"


def test_dispatcher_discards_expired_message() -> None:
    fake = _FakeOutboxClient()
    _seed_message(
        fake,
        next_attempt_at=datetime(2026, 11, 27, 12, 33, tzinfo=UTC),
        expires_at=datetime(2026, 11, 27, 12, 30, tzinfo=UTC),
    )
    clock = _Clock(datetime(2026, 11, 27, 12, 34, tzinfo=UTC))
    sender = _RecordingSender("daymind")
    dispatcher = OutboxDispatcher(client=fake, router=_router(sender), clock=clock)

    _run(dispatcher.dispatch_due())
    _run(dispatcher.dispatch_due())

    assert sender.calls == []
    assert fake.sent == []
    assert fake.failed == []
    assert dispatcher.dropped_expired == 1
    assert fake.only_message()["status"] == "pending"


def test_dispatcher_skips_not_yet_due_message() -> None:
    fake = _FakeOutboxClient()
    _seed_message(
        fake,
        next_attempt_at=datetime(2026, 11, 27, 13, 0, tzinfo=UTC),
        expires_at=datetime(2026, 11, 28, 13, 0, tzinfo=UTC),
    )
    clock = _Clock(datetime(2026, 11, 27, 12, 34, tzinfo=UTC))
    sender = _RecordingSender("daymind")
    dispatcher = OutboxDispatcher(client=fake, router=_router(sender), clock=clock)

    _run(dispatcher.dispatch_due())

    assert sender.calls == []
    assert fake.sent == []
    assert fake.failed == []


def test_dispatcher_start_requires_switch_and_autonomy(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    fake = _FakeOutboxClient()
    dispatcher = OutboxDispatcher(client=fake, poll_seconds=5)

    async def scenario() -> None:
        monkeypatch.setattr(settings, "autonomy_enabled", False)
        assert await dispatcher.start() is False
        assert dispatcher._loop_task is None

        monkeypatch.setattr(settings, "autonomy_enabled", True)
        assert await dispatcher.start() is True
        assert dispatcher._loop_task is not None
        await dispatcher.stop()
        assert dispatcher._loop_task is None

    _run(scenario())


def test_start_outbox_dispatcher_noop_when_flags_off(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(settings, "proactive_use_outbox", False)

    assert _run(kernel_outbox.start_outbox_dispatcher()) is None
    assert kernel_outbox._client is None
    assert kernel_outbox._dispatcher is None


def test_start_outbox_dispatcher_lifecycle_when_flags_on() -> None:
    async def scenario() -> None:
        dispatcher = await kernel_outbox.start_outbox_dispatcher()
        assert dispatcher is not None
        assert dispatcher._loop_task is not None
        await kernel_outbox.stop_outbox_dispatcher()
        assert kernel_outbox._dispatcher is None
        assert kernel_outbox._client is None

    _run(scenario())


def test_client_calls_contract_endpoints(monkeypatch: pytest.MonkeyPatch) -> None:
    client = KernelOutboxClient(base_url="http://127.0.0.1:8082")
    calls: list[tuple[str, str, dict | None, str]] = []
    responses = [
        {"deduplicated": False, "message": {"id": 7}},
        {"messages": [{"id": 7, "status": "pending"}]},
        {"id": 7, "status": "sent"},
        {"id": 7, "status": "failed"},
    ]

    async def fake_request(method, path, *, json_body=None, op="outbox"):
        calls.append((method, path, json_body, op))
        return responses[len(calls) - 1]

    monkeypatch.setattr(client, "_request", fake_request)
    due = datetime(2026, 11, 27, 12, 33, tzinfo=UTC)

    enqueued = _run(
        client.enqueue_message(
            user_id=1,
            channel="daymind",
            priority="low",
            title="任务回顾：整理季度复盘",
            body="正文",
            dedupe_key="b" * 64,
            next_attempt_at=due,
            expires_at=due + timedelta(hours=24),
            related_task_id=101,
        )
    )
    messages = _run(client.list_due(status="pending", limit=20))
    _run(client.mark_sent(7))
    _run(client.mark_failed(7, error_message="x" * 800, retryable=False))

    assert enqueued["message"]["id"] == 7
    assert messages[0]["id"] == 7
    assert calls[0][0] == "POST"
    assert calls[0][1] == "/api/v1/internal/outbox/messages"
    payload = calls[0][2]
    assert payload["user_id"] == 1
    assert payload["channel"] == "daymind"
    assert payload["priority"] == "low"
    assert payload["dedupe_key"] == "b" * 64
    assert payload["related_task_id"] == 101
    assert "+" not in str(payload["next_attempt_at"])  # Java LocalDateTime：无时区偏移
    assert "+" not in str(payload["expires_at"])
    assert calls[1][1] == "/api/v1/internal/outbox?status=pending&limit=20"
    assert calls[2][1] == "/api/v1/internal/outbox/7/mark-sent"
    assert calls[3][1] == "/api/v1/internal/outbox/7/mark-failed"
    assert calls[3][2]["retryable"] is False
    assert len(calls[3][2]["error_message"]) == 512


def test_client_rejects_invalid_dedupe_key() -> None:
    client = KernelOutboxClient(base_url="http://127.0.0.1:8082")
    with pytest.raises(KernelOutboxError):
        _run(
            client.enqueue_message(
                user_id=1,
                channel="daymind",
                title="t",
                dedupe_key="not-a-sha256",
            )
        )