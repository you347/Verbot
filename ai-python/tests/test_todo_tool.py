"""todo 工具：任务级 Redis 持久状态。"""

from __future__ import annotations

import asyncio
import sys
from pathlib import Path

import pytest

AI_PYTHON_DIR = Path(__file__).resolve().parents[1]
if str(AI_PYTHON_DIR) not in sys.path:
    sys.path.insert(0, str(AI_PYTHON_DIR))

from app.jobs.context import ToolCallContext, clear_tool_call_context, set_tool_call_context  # noqa: E402
from app.tools import interaction_tools  # noqa: E402


class FakeRedis:
    def __init__(self) -> None:
        self.data = {}

    async def get(self, key):
        return self.data.get(key)

    async def set(self, key, value, ex=None):
        self.data[key] = value
        return True

    async def delete(self, key):
        self.data.pop(key, None)


def run(coro):
    return asyncio.run(coro)


@pytest.fixture()
def task_context(monkeypatch: pytest.MonkeyPatch):
    redis = FakeRedis()
    monkeypatch.setattr("app.core.state.get_redis", lambda: redis)
    token = set_tool_call_context(
        ToolCallContext(user_id=1, task_id=42, run_id="run", tool_call_id="call", agent_id=2)
    )
    yield redis
    clear_tool_call_context()


def test_todo_write_update_list(task_context) -> None:
    r = run(interaction_tools.todo(action="write", items=[
        {"id": "a", "content": "read spec"},
        {"id": "b", "content": "edit code"},
    ]))
    assert r.ok is True and r.data["total"] == 2
    r = run(interaction_tools.todo(action="update", id="a", status="done"))
    assert r.ok is True and r.data["counts"]["done"] == 1
    r = run(interaction_tools.todo(action="list"))
    assert r.data["items"][0]["status"] == "done"


def test_todo_requires_task_context(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr("app.core.state.get_redis", lambda: FakeRedis())
    clear_tool_call_context()
    r = run(interaction_tools.todo(action="list"))
    assert r.ok is False
    assert "任务上下文" in r.message
