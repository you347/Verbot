"""G3 收尾修复单测：CLARIFY_CRITERIA_JSON 解析 + steered APPLIED 落库 payload。

说明：与仓库既有测试一致，同步用例内部 asyncio.run（不引入 pytest-asyncio）。
"""

from __future__ import annotations

import asyncio
import hashlib
from typing import Any

from app.core import orchestrator
from app.core.config import settings


def test_clarify_criteria_default_empty(monkeypatch) -> None:
    monkeypatch.setattr(settings, "clarify_criteria_json", "")
    assert orchestrator._load_clarify_criteria() == []


def test_clarify_criteria_parses_json_array(monkeypatch) -> None:
    monkeypatch.setattr(
        settings,
        "clarify_criteria_json",
        '[{"slot":"output_format","kind":"enum","options":["表格"]},{"slot":"x"},3]',
    )
    assert orchestrator._load_clarify_criteria() == [
        {"slot": "output_format", "kind": "enum", "options": ["表格"]},
        {"slot": "x"},
    ]


def test_clarify_criteria_invalid_or_non_list(monkeypatch) -> None:
    monkeypatch.setattr(settings, "clarify_criteria_json", "not-json")
    assert orchestrator._load_clarify_criteria() == []
    monkeypatch.setattr(settings, "clarify_criteria_json", '{"slot":"x"}')
    assert orchestrator._load_clarify_criteria() == []


class _Item:
    client_message_id = "cmid-1"
    queue_id = "q-1"
    text = "补充要求"
    at_step = 3


def test_persist_steered_messages_payload(monkeypatch) -> None:
    calls: list[dict[str, Any]] = []

    class FakeClient:
        async def report_conversation(self, payload: dict[str, Any]) -> None:
            calls.append(payload)

    import app.services.java_callback as java_callback

    monkeypatch.setattr(java_callback, "get_java_callback_client", lambda: FakeClient())
    state = {"task_id": 12, "user_id": 1, "agent_id": 3, "session_id": "sess-1"}
    asyncio.run(orchestrator._persist_steered_messages(state, [_Item()]))
    assert len(calls) == 1
    payload = calls[0]
    expected_rid = ("steer:12:" + hashlib.sha1(b"cmid-1").hexdigest()[:16])[:36]
    assert payload["request_id"] == expected_rid
    assert len(payload["request_id"]) <= 36
    assert payload["role"] == "user"
    assert payload["task_id"] == 12
    assert payload["session_id"] == "sess-1"
    assert payload["content"] == "补充要求"
    assert payload["metadata"] == {"steered": True, "queue_id": "q-1", "at_step": 3}


def test_persist_steered_messages_swallows_callback_failure(monkeypatch) -> None:
    import app.services.java_callback as java_callback

    class BrokenClient:
        async def report_conversation(self, payload: dict[str, Any]) -> None:
            raise RuntimeError("callback down")

    monkeypatch.setattr(java_callback, "get_java_callback_client", lambda: BrokenClient())
    state = {"task_id": 12, "user_id": 1, "agent_id": 3, "session_id": "sess-1"}
    # 不抛：落库失败不改「已注入」事实
    asyncio.run(orchestrator._persist_steered_messages(state, [_Item()]))