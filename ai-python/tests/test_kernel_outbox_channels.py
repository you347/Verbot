"""K-01：Outbox 按 channel 分流（零真实网络；fake client / fake sender）。

口径（见 ``doc/waveb/prompts/B3-提示词.md`` §6）：

1. ``ws`` / ``daymind`` / ``inbox`` 各走自己的 sender，一个 sender 只投自己的 channel；
2. 单渠道失败不影响其它渠道（按渠道熔断，冷却期内只跳过该渠道）；
3. 永久失败/未知渠道 → ``mark-failed(retryable=false)`` → Java 置死信，死信不自动重投；
4. 同一 ``dedupe_key`` 只落一行（真实唯一键在 Java ``agent_outbox``，此处只验证接线）。
"""

from __future__ import annotations

from datetime import datetime, timedelta, timezone

import pytest

from app.services.kernel_outbox import (
    ChannelSenderRouter,
    DaymindSender,
    InboxSender,
    OutboxDispatcher,
    PermanentDeliveryError,
    TauriSender,
    WsSender,
    default_senders,
)

UTC = timezone.utc


class _Clock:
    def __init__(self, value: datetime) -> None:
        self.value = value

    def __call__(self) -> datetime:
        return self.value


class _FakeClient:
    """内存 outbox：模拟 Java 的 pending/dead 语义与 mark 回写。"""

    def __init__(self, *, max_attempts: int = 3) -> None:
        self.messages: dict[int, dict] = {}
        self.sent: list[int] = []
        self.failed: list[tuple[int, str, bool, int | None]] = []
        self.max_attempts = max_attempts
        self._seq = 0

    def add(self, *, channel: str, dedupe_key: str | None = None, status: str = "pending") -> dict:
        if dedupe_key is not None:
            for existing in self.messages.values():
                if existing.get("dedupe_key") == dedupe_key:
                    return existing
        self._seq += 1
        message = {
            "id": self._seq,
            "user_id": 1,
            "channel": channel,
            "priority": "normal",
            "title": f"消息 {self._seq}",
            "body": "正文只留 outbox",
            "status": status,
            "dedupe_key": dedupe_key or f"{self._seq:064x}",
            "attempts": 0,
        }
        self.messages[self._seq] = message
        return message

    async def list_due(self, *, status: str = "pending", limit: int = 20):
        return [dict(m) for m in self.messages.values() if m.get("status") == status][:limit]

    def _find(self, message_id: int) -> dict:
        return self.messages[int(message_id)]

    async def mark_sent(self, message_id: int, *, sent_at=None):
        message = self._find(message_id)
        if message["status"] == "dead":
            raise AssertionError("dead 不可回写 sent")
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
        message["attempts"] = int(message.get("attempts") or 0) + 1
        message["status"] = (
            "failed" if retryable and message["attempts"] < self.max_attempts else "dead"
        )
        self.failed.append(
            (int(message_id), error_message, bool(retryable), retry_after_seconds)
        )
        return dict(message)


class _Sender:
    """可配错的渠道 sender（记录调用，不触网）。"""

    def __init__(self, channel: str) -> None:
        self.channel = channel
        self.calls: list[dict] = []
        self.error: Exception | None = None

    async def send(self, message: dict) -> None:
        self.calls.append(message)
        if self.error is not None:
            raise self.error


def _run(coro):
    import asyncio

    return asyncio.run(coro)


# ---------------------------------------------------------------------------
# 路由表
# ---------------------------------------------------------------------------


def test_default_router_has_one_sender_per_channel() -> None:
    router = ChannelSenderRouter()
    assert router.channels() == ("daymind", "inbox", "tauri", "ws")
    assert type(router.resolve("daymind")) is DaymindSender
    assert type(router.resolve("ws")) is WsSender
    assert type(router.resolve("inbox")) is InboxSender
    assert type(router.resolve("tauri")) is TauriSender
    # 未知/空 channel 不猜、不回退
    assert router.resolve("pigeon") is None
    assert router.resolve(None) is None
    assert router.resolve("") is None


def test_router_rejects_duplicate_channel() -> None:
    with pytest.raises(ValueError):
        ChannelSenderRouter([_Sender("ws"), _Sender("ws")])
    with pytest.raises(ValueError):
        ChannelSenderRouter([_Sender("")])
    assert len(default_senders()) == 4


# ---------------------------------------------------------------------------
# 三渠道各投一次
# ---------------------------------------------------------------------------


def test_each_channel_is_delivered_by_its_own_sender() -> None:
    fake = _FakeClient()
    ws = _Sender("ws")
    daymind = _Sender("daymind")
    inbox = _Sender("inbox")
    ws_message = fake.add(channel="ws")
    daymind_message = fake.add(channel="daymind")
    inbox_message = fake.add(channel="inbox")

    dispatcher = OutboxDispatcher(
        client=fake,
        router=ChannelSenderRouter([ws, daymind, inbox]),
        clock=_Clock(datetime(2026, 11, 29, 12, 0, tzinfo=UTC)),
    )
    handled = _run(dispatcher.dispatch_due())

    assert handled == 3
    assert [m["id"] for m in ws.calls] == [ws_message["id"]]
    assert [m["id"] for m in daymind.calls] == [daymind_message["id"]]
    assert [m["id"] for m in inbox.calls] == [inbox_message["id"]]
    assert sorted(fake.sent) == sorted(
        [ws_message["id"], daymind_message["id"], inbox_message["id"]]
    )
    assert fake.failed == []
    assert dispatcher.stats["delivered"] == 3


# ---------------------------------------------------------------------------
# 失败隔离
# ---------------------------------------------------------------------------


def test_one_channel_failure_does_not_block_other_channels() -> None:
    fake = _FakeClient()
    ws = _Sender("ws")
    daymind = _Sender("daymind")
    daymind.error = RuntimeError("daymind down")
    inbox = _Sender("inbox")
    failed_message = fake.add(channel="daymind")
    ws_message = fake.add(channel="ws")
    inbox_message = fake.add(channel="inbox")

    dispatcher = OutboxDispatcher(
        client=fake,
        router=ChannelSenderRouter([ws, daymind, inbox]),
        clock=_Clock(datetime(2026, 11, 29, 12, 0, tzinfo=UTC)),
    )
    _run(dispatcher.dispatch_due())

    assert sorted(fake.sent) == sorted([ws_message["id"], inbox_message["id"]])
    assert len(fake.failed) == 1
    failed_id, error, retryable, retry_after = fake.failed[0]
    assert failed_id == failed_message["id"]
    assert retryable is True
    assert retry_after is None  # 未达阈值，交 Java 指数退避
    assert "daymind" in error
    assert dispatcher.stats["failed"] == 1
    assert dispatcher.stats["delivered"] == 2


def test_channel_circuit_opens_then_recovers_after_cooldown() -> None:
    clock = _Clock(datetime(2026, 11, 29, 12, 0, tzinfo=UTC))
    fake = _FakeClient(max_attempts=99)
    ws = _Sender("ws")
    daymind = _Sender("daymind")
    daymind.error = RuntimeError("daymind down")
    first = fake.add(channel="daymind")
    second = fake.add(channel="daymind")
    third = fake.add(channel="daymind")
    ws_message = fake.add(channel="ws")

    dispatcher = OutboxDispatcher(
        client=fake,
        router=ChannelSenderRouter([ws, daymind]),
        clock=clock,
        failure_threshold=2,
        cooldown_seconds=60,
    )
    _run(dispatcher.dispatch_due())

    # 前两条各失败一次 → 第二次触发冷却；第三条被跳过（不投、不回写）
    assert [m["id"] for m in daymind.calls] == [first["id"], second["id"]]
    assert third["id"] not in [mid for mid, *_ in fake.failed]
    assert dispatcher.stats["skipped"] == 1
    # 冷却只作用于 daymind：ws 照常投递
    assert fake.sent == [ws_message["id"]]
    assert dispatcher.channel_health("daymind").is_open(clock())

    # 冷却期内再跑一轮：仍跳过，不重新计入失败
    failures_before = len(fake.failed)
    _run(dispatcher.dispatch_due())
    assert len(daymind.calls) == 2
    assert len(fake.failed) == failures_before

    # 冷却结束：恢复尝试（仍失败 → 再次进入冷却），第三条不会被永久丢弃
    clock.value += timedelta(seconds=61)
    _run(dispatcher.dispatch_due())
    assert [m["id"] for m in daymind.calls] == [first["id"], second["id"], third["id"]]


# ---------------------------------------------------------------------------
# 死信
# ---------------------------------------------------------------------------


def test_permanent_failure_marks_dead_and_is_not_replayed() -> None:
    fake = _FakeClient()
    inbox = _Sender("inbox")
    inbox.error = PermanentDeliveryError("inbox_payload_invalid")
    message = fake.add(channel="inbox")

    dispatcher = OutboxDispatcher(
        client=fake,
        router=ChannelSenderRouter([inbox]),
        clock=_Clock(datetime(2026, 11, 29, 12, 0, tzinfo=UTC)),
    )
    _run(dispatcher.dispatch_due())

    assert fake.failed == [(message["id"], "inbox_payload_invalid", False, None)]
    assert message["status"] == "dead"
    assert dispatcher.stats["dead"] == 1
    assert dispatcher.stats["failed"] == 0
    assert dispatcher.channel_health("inbox").consecutive_failures == 1

    # 死信不重投：pending 查询不会再返回它；即使被强行塞回来也拒绝
    assert _run(fake.list_due(status="pending")) == []
    inbox.calls.clear()
    verdict = _run(dispatcher._dispatch_one({**message, "status": "dead"}))
    assert verdict == "status_skipped"
    assert inbox.calls == []


def test_unknown_channel_goes_dead_without_sender_call() -> None:
    fake = _FakeClient()
    ws = _Sender("ws")
    message = fake.add(channel="pigeon")

    dispatcher = OutboxDispatcher(
        client=fake,
        router=ChannelSenderRouter([ws]),
        clock=_Clock(datetime(2026, 11, 29, 12, 0, tzinfo=UTC)),
    )
    _run(dispatcher.dispatch_due())

    assert ws.calls == []
    assert fake.failed == [(message["id"], "channel_unsupported:pigeon", False, None)]
    assert message["status"] == "dead"
    assert dispatcher.stats["unsupported"] == 1


def test_dead_rows_returned_by_client_are_never_redelivered() -> None:
    fake = _FakeClient()
    ws = _Sender("ws")
    fake.add(channel="ws", status="dead")

    dispatcher = OutboxDispatcher(
        client=fake,
        router=ChannelSenderRouter([ws]),
        clock=_Clock(datetime(2026, 11, 29, 12, 0, tzinfo=UTC)),
    )
    assert _run(dispatcher.dispatch_due()) == 0  # list_due(pending) 不含 dead
    assert ws.calls == []
    assert fake.sent == []


# ---------------------------------------------------------------------------
# tauri / 去重
# ---------------------------------------------------------------------------


def test_tauri_channel_is_delivered_through_ws_transport(monkeypatch: pytest.MonkeyPatch) -> None:
    sent: list[tuple[int, dict]] = []

    class _Manager:
        async def send_to_user(self, user_id: int, event: dict) -> int:
            sent.append((user_id, event))
            return 1

    monkeypatch.setattr("app.routers.ws.get_connection_manager", lambda: _Manager())
    fake = _FakeClient()
    message = fake.add(channel="tauri")

    dispatcher = OutboxDispatcher(
        client=fake,
        clock=_Clock(datetime(2026, 11, 29, 12, 0, tzinfo=UTC)),
    )
    _run(dispatcher.dispatch_due())

    assert fake.sent == [message["id"]]
    assert len(sent) == 1
    assert sent[0][0] == 1


def test_duplicate_dedupe_key_keeps_single_message_and_single_delivery() -> None:
    fake = _FakeClient()
    ws = _Sender("ws")
    first = fake.add(channel="ws", dedupe_key="a" * 64)
    again = fake.add(channel="ws", dedupe_key="a" * 64)

    assert again["id"] == first["id"]
    assert len(fake.messages) == 1

    dispatcher = OutboxDispatcher(
        client=fake,
        router=ChannelSenderRouter([ws]),
        clock=_Clock(datetime(2026, 11, 29, 12, 0, tzinfo=UTC)),
    )
    _run(dispatcher.dispatch_due())
    _run(dispatcher.dispatch_due())

    assert len(ws.calls) == 1
    assert fake.sent == [first["id"]]
