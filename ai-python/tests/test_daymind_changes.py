"""P2-02 DayMind ChangeLog/Webhook：去重、无损 payload、失败不写 seen。"""

from __future__ import annotations

import asyncio
import json
from pathlib import Path
from typing import Any

import pytest

from app.services import daymind_changes


def _run(coro: Any) -> Any:
    return asyncio.run(coro)


class FakeInbox:
    def __init__(self) -> None:
        self.calls: list[dict[str, Any]] = []
        self.fail_ids: set[str] = set()
        self.dedup = False

    async def create_event(self, **kwargs: Any) -> dict[str, Any]:
        self.calls.append(kwargs)
        source_id = str(kwargs.get("source_id") or "")
        if source_id.rsplit(":", 1)[-1] in self.fail_ids:
            raise RuntimeError("inbox down")
        return {"deduplicated": self.dedup}


def _change(event_id: str, operation: str = "create", **overrides: Any) -> dict[str, Any]:
    item = {
        "event_id": event_id,
        "operation": operation,
        "task_id": "dm-1",
        "title": "买牛奶",
        "reminder_at": "2026-12-03T09:00:00+08:00",
        "completed": False,
        "changed_at": "2026-12-02T10:00:00+08:00",
    }
    item.update(overrides)
    return item


def _service(tmp_path: Path, client: FakeInbox, *, enabled: bool = True) -> Any:
    return daymind_changes.DayMindChangeLogService(
        state_path=tmp_path / "changes.json",
        inbox_client=client,
        enabled=enabled,
        user_id=7,
        goal_id=9,
        clock=lambda: "2026-12-02T10:00:00+00:00",
    )


def test_all_operations_preserved(tmp_path: Path) -> None:
    client = FakeInbox()
    service = _service(tmp_path, client)

    summary = _run(service.apply_changes([
        _change("e1", "create"),
        _change("e2", "update"),
        _change("e3", "delete"),
        _change("e4", "reschedule", reminder_at="2026-12-05T08:00:00+08:00"),
    ]))

    assert summary["created"] == 4 and summary["failed"] == 0
    assert [c["payload"]["operation"] for c in client.calls] == [
        "create", "update", "delete", "reschedule"]
    assert client.calls[3]["payload"]["reminder_at"] == "2026-12-05T08:00:00+08:00"
    assert all(c["event_type"] == "daymind_task_changed" for c in client.calls)
    assert all(c["source"] == "daymind" for c in client.calls)


def test_duplicate_event_id_only_delivered_once(tmp_path: Path) -> None:
    client = FakeInbox()
    service = _service(tmp_path, client)

    first = _run(service.apply_changes([_change("e1")]))
    second = _run(service.apply_changes([_change("e1")]))

    assert first["created"] == 1
    assert second["deduplicated"] == 1
    assert len(client.calls) == 1


def test_java_dedup_result_is_deduplicated(tmp_path: Path) -> None:
    client = FakeInbox()
    client.dedup = True
    service = _service(tmp_path, client)

    summary = _run(service.apply_changes([_change("e1")]))
    assert summary["deduplicated"] == 1 and summary["created"] == 0


def test_failure_not_marked_seen_and_can_retry(tmp_path: Path) -> None:
    client = FakeInbox()
    client.fail_ids.add("e1")
    service = _service(tmp_path, client)

    first = _run(service.apply_changes([_change("e1")]))
    assert first["failed"] == 1
    state = json.loads((tmp_path / "changes.json").read_text(encoding="utf-8"))
    assert "e1" not in state["seen"]

    client.fail_ids.clear()
    second = _run(service.apply_changes([_change("e1")]))
    assert second["created"] == 1
    assert len(client.calls) == 2


def test_disabled_is_zero_side_effect(tmp_path: Path) -> None:
    client = FakeInbox()
    service = _service(tmp_path, client, enabled=False)

    summary = _run(service.apply_changes([_change("e1")]))
    assert summary["enabled"] is False and summary["skipped"] == 1
    assert client.calls == []
    assert not (tmp_path / "changes.json").exists()


def test_invalid_items_skipped(tmp_path: Path) -> None:
    client = FakeInbox()
    service = _service(tmp_path, client)

    summary = _run(service.apply_changes([
        _change(""),
        _change("e2", "rename"),
        _change("e3", task_id=""),
        {"event_id": "e4", "operation": "create", "task_id": "ok"},
    ]))
    assert summary["created"] == 1 and summary["skipped"] == 3
    assert len(client.calls) == 1


def test_state_survives_new_instance(tmp_path: Path) -> None:
    client = FakeInbox()
    first = _service(tmp_path, client)
    _run(first.apply_changes([_change("e1")]))

    second = _service(tmp_path, client)
    summary = _run(second.apply_changes([_change("e1")]))
    assert summary["deduplicated"] == 1
    assert len(client.calls) == 1


def test_payload_has_no_extra_or_secret_fields(tmp_path: Path) -> None:
    client = FakeInbox()
    service = _service(tmp_path, client)

    _run(service.apply_changes([
        _change("e1", note="SECRET_BODY", api_key="sk-xxx"),
    ]))
    payload = client.calls[0]["payload"]
    assert set(payload) <= {
        "operation", "task_id", "title", "completed", "reminder_at", "changed_at"}
    assert "SECRET_BODY" not in json.dumps(payload, ensure_ascii=False)