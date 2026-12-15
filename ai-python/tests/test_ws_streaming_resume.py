"""LLM 流式事件（assistant_delta）与 WS 重连回放（resume / 跨实例事件日志）单测。"""

from __future__ import annotations

import json

import pytest

from app.core import ws_bus as ws_bus_module
from app.core.config import settings
from app.core.ws_bus import MAX_RESUME_STREAMS, WsEventBus, parse_resume_param
from app.schemas.ws_events import (
    WsMessageType,
    build_assistant_delta,
)
from app.schemas.ws_events import AssistantDeltaData


def test_build_assistant_delta_envelope_and_fields() -> None:
    message = build_assistant_delta(
        task_id=42,
        agent_id=3,
        session_id="sess-1",
        message_id="d-abc",
        delta="你好",
        done=False,
        discard=False,
    )
    assert message["type"] == WsMessageType.ASSISTANT_DELTA.value == "assistant_delta"
    assert "timestamp" in message
    data = message["data"]
    assert data == {
        "task_id": 42,
        "agent_id": 3,
        "session_id": "sess-1",
        "message_id": "d-abc",
        "delta": "你好",
        "done": False,
        "discard": False,
    }
    # 严格模型校验：未知字段应被拒绝
    with pytest.raises(Exception):
        AssistantDeltaData(
            task_id=1, agent_id=1, session_id="s", message_id="m", delta="x", extra=1
        )


def test_build_assistant_delta_done_discard() -> None:
    message = build_assistant_delta(
        task_id=7, agent_id=2, session_id="s", message_id="m", delta="", done=True, discard=True
    )
    assert message["data"]["done"] is True
    assert message["data"]["discard"] is True
    assert message["data"]["delta"] == ""


def test_parse_resume_param_rules() -> None:
    assert parse_resume_param(None) == []
    assert parse_resume_param("") == []
    # stream_id 含冒号时按最后一个冒号切分；global 流忽略
    assert parse_resume_param("task:12:5,global:9") == [("task:12", 5)]
    # 非法项跳过、空白容忍、负数归一为 0、重复流保留首次
    assert parse_resume_param(
        " task:1:3 , ,bad, :4, stream:-2 ,task:1:99"
    ) == [("task:1", 3), ("stream", 0)]
    # 超长 stream_id 忽略
    assert parse_resume_param("x" * 129 + ":1") == []
    # 上限截断
    raw = ",".join(f"s{i}:{i}" for i in range(MAX_RESUME_STREAMS + 5))
    parsed = parse_resume_param(raw)
    assert len(parsed) == MAX_RESUME_STREAMS
    assert parsed[0] == ("s0", 0)
    assert parsed[-1] == (f"s{MAX_RESUME_STREAMS - 1}", MAX_RESUME_STREAMS - 1)


class _FakeRedis:
    """最小异步假 Redis：覆盖事件总线用到的方法。"""

    def __init__(self) -> None:
        self.counters: dict[str, int] = {}
        self.lists: dict[str, list[str]] = {}
        self.published: list[tuple[str, str]] = []

    async def incr(self, key: str) -> int:
        self.counters[key] = self.counters.get(key, 0) + 1
        return self.counters[key]

    async def expire(self, key: str, ttl: int) -> bool:
        return True

    async def rpush(self, key: str, value: str) -> int:
        self.lists.setdefault(key, []).append(value)
        return len(self.lists[key])

    async def ltrim(self, key: str, start: int, end: int) -> bool:
        items = self.lists.get(key, [])
        self.lists[key] = items[start:] if end == -1 else items[start : end + 1]
        return True

    async def lrange(self, key: str, start: int, end: int) -> list[str]:
        return list(self.lists.get(key, []))

    async def publish(self, channel: str, payload: str) -> int:
        self.published.append((channel, payload))
        return 1


def test_bus_publish_assigns_seq_and_journals(monkeypatch: pytest.MonkeyPatch) -> None:
    import asyncio

    async def scenario() -> None:
        fake = _FakeRedis()
        bus = WsEventBus(instance_id="inst-a")
        monkeypatch.setattr(settings, "ws_cross_instance_enabled", True)
        bus._redis = fake

        first = await bus.publish(
            1,
            build_assistant_delta(task_id=11, agent_id=1, session_id="s", message_id="m", delta="a"),
        )
        second = await bus.publish(
            1,
            build_assistant_delta(
                task_id=11, agent_id=1, session_id="s", message_id="m", delta="b", done=True
            ),
        )
        assert first["seq"] == 1
        assert second["seq"] == 2
        assert first["event_id"]
        assert first["stream_id"] == second["stream_id"]
        # 事件日志落库并广播
        stream_id = first["stream_id"]
        journal = fake.lists[f"{settings.ws_event_journal_key_prefix}{stream_id}"]
        assert len(journal) == 2
        assert any(channel == settings.ws_broadcast_channel for channel, _ in fake.published)

    asyncio.run(scenario())


def test_bus_replay_filters_owner_and_dedupes(monkeypatch: pytest.MonkeyPatch) -> None:
    import asyncio

    async def scenario() -> None:
        fake = _FakeRedis()
        bus = WsEventBus(instance_id="inst-a")
        monkeypatch.setattr(settings, "ws_cross_instance_enabled", True)
        bus._redis = fake

        mine = await bus.publish(
            1,
            build_assistant_delta(task_id=22, agent_id=1, session_id="s", message_id="m", delta="1"),
        )
        other = await bus.publish(
            2,
            build_assistant_delta(task_id=22, agent_id=1, session_id="s", message_id="m", delta="2"),
        )
        later = await bus.publish(
            1,
            build_assistant_delta(
                task_id=22, agent_id=1, session_id="s", message_id="m", delta="3", done=True
            ),
        )
        stream_id = mine["stream_id"]

        replayed = await bus.replay(1, stream_id, 0)
        assert [m["seq"] for m in replayed] == [1, 3]
        assert all(m["data"]["delta"] in {"1", "3"} for m in replayed)

        # 增量游标：只回放 seq > 1 且归属本人
        tail = await bus.replay(1, stream_id, 1)
        assert [m["seq"] for m in tail] == [3]

        # 另一用户只看到自己的事件
        other_replay = await bus.replay(2, stream_id, 0)
        assert [m["seq"] for m in other_replay] == [2]

        # replay_many 对重复流/重复 event_id 去重
        combined = await bus.replay_many(1, [(stream_id, 0), (stream_id, 0), (stream_id, 1)])
        assert [m["seq"] for m in combined] == [1, 3]
        assert {m["event_id"] for m in combined} == {mine["event_id"], later["event_id"]}
        assert other["seq"] == 2

    asyncio.run(scenario())


def test_bus_redis_failure_degrades_to_memory(monkeypatch: pytest.MonkeyPatch) -> None:
    import asyncio

    class _BrokenRedis:
        async def incr(self, key: str) -> int:
            raise ConnectionError("redis down")

        async def expire(self, key: str, ttl: int) -> bool:
            return True

    async def scenario() -> None:
        bus = WsEventBus(instance_id="inst-a")
        monkeypatch.setattr(settings, "ws_cross_instance_enabled", True)
        bus._redis = _BrokenRedis()

        msg = await bus.publish(
            1,
            build_assistant_delta(task_id=33, agent_id=1, session_id="s", message_id="m", delta="x"),
        )
        # Redis 失败后仍返回消息并写入进程内日志；进入短暂熔断
        assert msg["type"] == "assistant_delta"
        assert bus._redis_down_until > 0
        replayed = await bus.replay(1, msg["stream_id"], 0)
        assert len(replayed) == 1
        assert replayed[0]["data"]["delta"] == "x"

    asyncio.run(scenario())


def test_resume_param_matches_frontend_encoding() -> None:
    # 前端 encodeURIComponent("task:11:3,session:5:9") 后服务端 FastAPI 自动解码
    encoded = "task%3A11%3A3%2Csession%3A5%3A9"
    from urllib.parse import unquote

    assert parse_resume_param(unquote(encoded)) == [("task:11", 3), ("session:5", 9)]


def test_ws_bus_module_imports_cleanly() -> None:
    assert ws_bus_module.MAX_RESUME_STREAMS == 20
    assert json.dumps({"ok": True})
