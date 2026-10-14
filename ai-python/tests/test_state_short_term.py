"""本文件用途
------------
M1-C 私有**短期**记忆单测（第 3 象限），锁定 ``app/core/state.py`` 新增的
``session:agent:{user_id}:{agent_id}``（**List**，**TTL 30 分钟**，ADR D43）读写。

覆盖
----
- 键模板冻结为 ``session:agent:{user_id}:{agent_id}``；TTL 常量 = 1800 秒；
- ``append_short_term_memory``：``rpush`` 追加 + ``ltrim`` 限长 + ``expire`` 刷新 TTL；
- 写入后返回列表长度；内容以 JSON 编码（含 role/content/at）；
- ``list_short_term_memories``：时间升序，``limit`` 取最近 N 条；
- ``clear_short_term_memories``：删除键；
- 非法 List 元素降级不抛异常。

Redis 依赖说明
--------------
使用**内存版假 Redis**（仅覆盖 List/String 所需命令），**不连接真实 Redis**。

运行方式
--------
    & "<micromamba/conda>" run -p verbot python -m pytest tests/test_state_short_term.py -v
"""

from __future__ import annotations

import asyncio
import json
import sys
from pathlib import Path
from typing import Any

import pytest

AI_PYTHON_DIR = Path(__file__).resolve().parents[1]
if str(AI_PYTHON_DIR) not in sys.path:
    sys.path.insert(0, str(AI_PYTHON_DIR))

from app.core import state  # noqa: E402

_KEY = "session:agent:1:5"


class _FakeRedis:
    """内存版异步 Redis 假件（仅 List + expire + delete）。"""

    def __init__(self) -> None:
        self.lists: dict[str, list[str]] = {}
        self.ttls: dict[str, int] = {}
        self.deleted: list[str] = []

    async def rpush(self, key: str, *values: str) -> int:
        store = self.lists.setdefault(key, [])
        store.extend(values)
        return len(store)

    async def ltrim(self, key: str, start: int, stop: int) -> None:
        store = self.lists.get(key)
        if store is None:
            return
        n = len(store)
        lo = start + n if start < 0 else start
        hi = stop + n if stop < 0 else stop
        lo = max(0, lo)
        hi = min(n - 1, hi)
        self.lists[key] = store[lo : hi + 1] if lo <= hi else []

    async def llen(self, key: str) -> int:
        return len(self.lists.get(key, []))

    async def lrange(self, key: str, start: int, stop: int) -> list[str]:
        store = self.lists.get(key, [])
        n = len(store)
        lo = start + n if start < 0 else start
        hi = stop + n if stop < 0 else stop
        lo = max(0, lo)
        hi = min(n - 1, hi)
        return store[lo : hi + 1] if lo <= hi else []

    async def expire(self, key: str, seconds: int) -> bool:
        self.ttls[key] = seconds
        return True

    async def delete(self, key: str) -> int:
        self.deleted.append(key)
        self.ttls.pop(key, None)
        return 1 if self.lists.pop(key, None) is not None else 0


@pytest.fixture()
def fake_redis(monkeypatch: pytest.MonkeyPatch) -> _FakeRedis:
    fake = _FakeRedis()
    monkeypatch.setattr(state, "get_redis", lambda: fake)
    return fake


def _run(coro):
    return asyncio.run(coro)


def test_key_template_and_ttl_constants() -> None:
    assert state.AGENT_SHORT_TERM_KEY_TEMPLATE == "session:agent:{user_id}:{agent_id}"
    assert state.agent_short_term_key(1, 5) == _KEY
    assert state.AGENT_SHORT_TERM_TTL_SECONDS == 30 * 60


def test_append_sets_ttl_and_returns_length(fake_redis: _FakeRedis) -> None:
    length = _run(
        state.append_short_term_memory(user_id=1, agent_id=5, content="你好", role="user")
    )
    assert length == 1
    assert fake_redis.ttls[_KEY] == state.AGENT_SHORT_TERM_TTL_SECONDS

    _run(state.append_short_term_memory(user_id=1, agent_id=5, content="在", role="assistant"))
    assert fake_redis.ttls[_KEY] == 1800


def test_append_encodes_json_entry(fake_redis: _FakeRedis) -> None:
    _run(
        state.append_short_term_memory(
            user_id=1, agent_id=5, content="任务上下文", role="system", extra={"task_id": 7}
        )
    )
    raw = fake_redis.lists[_KEY][0]
    payload = json.loads(raw)
    assert payload["role"] == "system"
    assert payload["content"] == "任务上下文"
    assert payload["task_id"] == 7
    assert payload["at"].endswith("Z")


def test_list_returns_ascending_order(fake_redis: _FakeRedis) -> None:
    for text in ("一", "二", "三"):
        _run(state.append_short_term_memory(user_id=1, agent_id=5, content=text))
    items = _run(state.list_short_term_memories(user_id=1, agent_id=5))
    assert [i["content"] for i in items] == ["一", "二", "三"]


def test_list_limit_returns_recent(fake_redis: _FakeRedis) -> None:
    for text in ("一", "二", "三"):
        _run(state.append_short_term_memory(user_id=1, agent_id=5, content=text))
    items = _run(state.list_short_term_memories(user_id=1, agent_id=5, limit=2))
    assert [i["content"] for i in items] == ["二", "三"]


def test_trim_keeps_max_items(fake_redis: _FakeRedis) -> None:
    for i in range(5):
        _run(
            state.append_short_term_memory(
                user_id=1, agent_id=5, content=f"m{i}", max_items=3
            )
        )
    items = _run(state.list_short_term_memories(user_id=1, agent_id=5))
    assert [i["content"] for i in items] == ["m2", "m3", "m4"]


def test_clear_deletes_key(fake_redis: _FakeRedis) -> None:
    _run(state.append_short_term_memory(user_id=1, agent_id=5, content="x"))
    deleted = _run(state.clear_short_term_memories(user_id=1, agent_id=5))
    assert deleted == 1
    assert fake_redis.deleted == [_KEY]
    assert _run(state.list_short_term_memories(user_id=1, agent_id=5)) == []


def test_decode_tolerates_non_json(fake_redis: _FakeRedis) -> None:
    fake_redis.lists.setdefault(_KEY, []).append("裸文本")  # 非 JSON 项
    items = _run(state.list_short_term_memories(user_id=1, agent_id=5))
    assert items == [{"content": "裸文本"}]


def test_append_rejects_empty_content(fake_redis: _FakeRedis) -> None:
    from app.schemas.common import ApiError, ErrorCode

    with pytest.raises(ApiError) as exc:
        _run(state.append_short_term_memory(user_id=1, agent_id=5, content=""))
    assert exc.value.code == ErrorCode.PARAM_INVALID