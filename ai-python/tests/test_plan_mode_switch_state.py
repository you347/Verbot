"""运行中 Plan → Goal 模式覆盖（state.py）单测：零外部依赖，假 Redis 注入。"""

from __future__ import annotations

import asyncio
from typing import Any

import pytest

from app.core import state


class _FakeRedis:
    def __init__(self) -> None:
        self.hashes: dict[str, dict[str, str]] = {}
        self.ttl: dict[str, int] = {}

    async def hset(self, key: str, mapping: dict[str, Any]) -> int:
        self.hashes.setdefault(key, {}).update({k: str(v) for k, v in mapping.items()})
        return 1

    async def expire(self, key: str, seconds: int) -> bool:
        self.ttl[key] = seconds
        return True

    async def hget(self, key: str, field: str) -> Any:
        return self.hashes.get(key, {}).get(field)

    async def delete(self, key: str) -> int:
        self.hashes.pop(key, None)
        self.ttl.pop(key, None)
        return 1


def test_set_and_get_task_mode_override(monkeypatch: pytest.MonkeyPatch) -> None:
    fake = _FakeRedis()
    monkeypatch.setattr(state, "get_redis", lambda: fake)

    async def run() -> None:
        await state.set_task_mode_override(15, "goal")
        assert await state.get_task_mode_override(15) == "goal"
        assert fake.ttl["task:mode:15"] > 0
        await state.clear_task_mode_override(15)
        assert await state.get_task_mode_override(15) is None

    asyncio.run(run())


def test_task_mode_override_only_supports_goal(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(state, "get_redis", lambda: _FakeRedis())
    with pytest.raises(ValueError):
        asyncio.run(state.set_task_mode_override(15, "plan"))


def test_get_task_mode_override_fail_open(monkeypatch: pytest.MonkeyPatch) -> None:
    class _Broken:
        async def hget(self, key: str, field: str) -> Any:
            raise RuntimeError("redis down")

    monkeypatch.setattr(state, "get_redis", lambda: _Broken())
    assert asyncio.run(state.get_task_mode_override(15)) is None
