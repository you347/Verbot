"""本文件用途
------------
T24 单测：**2 象限记忆**在编排链路中的接线（D33）。

覆盖
----
- ``orchestrator._load_short_term_context``：读私有短期记忆 → 映射为 LLM 上下文；
  只保留 ``user`` / ``assistant``；限长 ``SHORT_TERM_CONTEXT_MESSAGES``；fail-soft。
- ``orchestrator._remember_turn``：本轮 user/assistant 写入 ``session:agent:*``；
  空内容跳过；fail-soft。
- ``execute_node`` 集成：短期上下文**只作为 LLM 上下文**注入，
  **不得**并入 ``conversation_history``（否则 persist 会重复落库）。
- ``persist_node`` 集成：写入短期记忆；长期记忆提取**受开关控制**。
- ``orchestrator._extract_long_term_memories``：默认关闭时零成本直返；
  开启时调用 ``memory.extract_and_store_memories``；空对话/异常降级。

依赖说明
--------
Redis 用**内存假件**；LLM / Java 回调全部 monkeypatch，**不连接任何真实服务**。

运行方式
--------
    python -m pytest tests/test_memory_two_quadrant.py -v
"""

from __future__ import annotations

import asyncio
import json
import sys
from pathlib import Path
from typing import Any, Optional

import pytest

AI_PYTHON_DIR = Path(__file__).resolve().parents[1]
if str(AI_PYTHON_DIR) not in sys.path:
    sys.path.insert(0, str(AI_PYTHON_DIR))

from app.core import orchestrator as orch  # noqa: E402
from app.core import state  # noqa: E402
from app.schemas.internal import AgentConfig  # noqa: E402


def run(coro):
    return asyncio.run(coro)


# ---------------------------------------------------------------------------
# 测试替身
# ---------------------------------------------------------------------------


class _FakeRedis:
    """内存版异步 Redis 假件（List + Hash + expire + delete）。"""

    def __init__(self) -> None:
        self.lists: dict[str, list[str]] = {}
        self.hashes: dict[str, dict[str, str]] = {}
        self.ttls: dict[str, int] = {}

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
        lo, hi = max(0, lo), min(n - 1, hi)
        self.lists[key] = store[lo : hi + 1] if lo <= hi else []

    async def llen(self, key: str) -> int:
        return len(self.lists.get(key, []))

    async def lrange(self, key: str, start: int, stop: int) -> list[str]:
        store = self.lists.get(key, [])
        n = len(store)
        lo = start + n if start < 0 else start
        hi = stop + n if stop < 0 else stop
        lo, hi = max(0, lo), min(n - 1, hi)
        return store[lo : hi + 1] if lo <= hi else []

    async def expire(self, key: str, seconds: int) -> bool:
        self.ttls[key] = seconds
        return True

    async def hset(self, key: str, field: str, value: str) -> int:
        store = self.hashes.setdefault(key, {})
        is_new = field not in store
        store[field] = value
        return 1 if is_new else 0

    async def hgetall(self, key: str) -> dict[str, str]:
        return dict(self.hashes.get(key, {}))

    async def hkeys(self, key: str) -> list[str]:
        return list(self.hashes.get(key, {}).keys())

    async def hlen(self, key: str) -> int:
        return len(self.hashes.get(key, {}))

    async def hdel(self, key: str, *fields: str) -> int:
        store = self.hashes.get(key)
        if store is None:
            return 0
        removed = 0
        for field in fields:
            if store.pop(field, None) is not None:
                removed += 1
        return removed

    async def delete(self, key: str) -> int:
        self.ttls.pop(key, None)
        removed = 1 if self.lists.pop(key, None) is not None else 0
        if self.hashes.pop(key, None) is not None:
            removed = 1
        return removed


@pytest.fixture()
def fake_redis(monkeypatch: pytest.MonkeyPatch) -> _FakeRedis:
    fake = _FakeRedis()
    monkeypatch.setattr(state, "get_redis", lambda: fake)
    return fake


class _FakeJavaClient:
    def __init__(self) -> None:
        self.conv_calls: list[Any] = []
        self.status_calls: list[dict[str, Any]] = []

    async def report_conversation(self, payload: Any) -> dict[str, Any]:
        self.conv_calls.append(payload)
        return {}

    async def report_task_status(self, task_id: int, **kwargs: Any) -> dict[str, Any]:
        self.status_calls.append({"task_id": task_id, **kwargs})
        return {}


def _agent_config(*, workspace_id: Optional[int] = None) -> AgentConfig:
    return AgentConfig(
        id=1,
        name="测试Agent",
        system_prompt="你是一个助手。",
        workspace_id=workspace_id,
    )


def _execute_state(short_term: Optional[list[dict[str, str]]] = None) -> dict[str, Any]:
    return {
        "task_id": 1001,
        "agent_id": 1,
        "user_id": 7,
        "command_mode": "goal",
        "agent_config": _agent_config(),
        "input_text": "我喜欢用 Python 写脚本",
        "workspace_path": "ws",
        "conversation_history": [],
        "short_term_context": short_term or [],
        "final_output": "",
    }


def _persist_state(*, final_output: str = "好的，记住了") -> dict[str, Any]:
    return {
        "task_id": 1001,
        "agent_id": 1,
        "user_id": 7,
        "command_mode": "goal",
        "agent_config": _agent_config(workspace_id=9),
        "input_text": "我喜欢用 Python 写脚本",
        "workspace_path": "ws",
        "conversation_history": [
            {"role": "user", "content": "我喜欢用 Python 写脚本"},
            {"role": "assistant", "content": final_output},
        ],
        "short_term_context": [],
        "final_output": final_output,
    }


def _patch_java(monkeypatch: pytest.MonkeyPatch) -> _FakeJavaClient:
    fake = _FakeJavaClient()
    monkeypatch.setattr(
        "app.services.java_callback.get_java_callback_client", lambda: fake
    )
    return fake


# ---------------------------------------------------------------------------
# 读：_load_short_term_context
# ---------------------------------------------------------------------------


def test_load_short_term_context_maps_user_assistant(
    fake_redis: _FakeRedis, monkeypatch: pytest.MonkeyPatch
) -> None:
    """短期记忆 → LLM 上下文：只保留 user/assistant，顺序为时间升序。"""
    run(
        state.append_short_term_memory(user_id=7, agent_id=1, role="user", content="上一轮提问")
    )
    run(
        state.append_short_term_memory(
            user_id=7, agent_id=1, role="assistant", content="上一轮回答"
        )
    )

    ctx = run(orch._load_short_term_context(7, 1))

    assert ctx == [
        {"role": "user", "content": "上一轮提问"},
        {"role": "assistant", "content": "上一轮回答"},
    ]


def test_load_short_term_context_filters_illegal_roles(
    fake_redis: _FakeRedis,
) -> None:
    """system / tool 等角色不得进入 LLM 上下文（契约只允许 user/assistant）。"""
    run(state.append_short_term_memory(user_id=7, agent_id=1, role="system", content="系统提示"))
    run(state.append_short_term_memory(user_id=7, agent_id=1, role="tool", content="工具结果"))
    run(state.append_short_term_memory(user_id=7, agent_id=1, role="user", content="保留我"))

    ctx = run(orch._load_short_term_context(7, 1))

    assert ctx == [{"role": "user", "content": "保留我"}]


def test_load_short_term_context_limits_to_recent_n(fake_redis: _FakeRedis) -> None:
    """只取最近 ``SHORT_TERM_CONTEXT_MESSAGES`` 条，避免上下文无界增长。"""
    limit = orch.SHORT_TERM_CONTEXT_MESSAGES
    for i in range(limit + 5):
        run(
            state.append_short_term_memory(
                user_id=7, agent_id=1, role="user", content=f"m{i}", max_items=0
            )
        )

    ctx = run(orch._load_short_term_context(7, 1))

    assert len(ctx) == limit
    assert ctx[-1]["content"] == f"m{limit + 4}"  # 最新一条保留
    assert ctx[0]["content"] == f"m{5}"           # 最早的被截掉


def test_load_short_term_context_is_fail_soft(monkeypatch: pytest.MonkeyPatch) -> None:
    """Redis 异常时返回空列表，绝不向上抛（记忆不可用不得阻塞任务）。"""

    def _boom(*args: Any, **kwargs: Any) -> Any:
        raise RuntimeError("redis down")

    monkeypatch.setattr(state, "get_redis", _boom)

    assert run(orch._load_short_term_context(7, 1)) == []


def test_load_short_term_context_empty_when_absent(fake_redis: _FakeRedis) -> None:
    """无历史（会话首轮）时返回空列表。"""
    assert run(orch._load_short_term_context(7, 1)) == []


# ---------------------------------------------------------------------------
# 写：_remember_turn
# ---------------------------------------------------------------------------


def test_remember_turn_writes_user_then_assistant(fake_redis: _FakeRedis) -> None:
    """本轮对话按 user → assistant 顺序写入，并刷新 TTL 30 分钟。"""
    run(
        orch._remember_turn(
            user_id=7, agent_id=1, input_text="你好", output_text="你好，有什么可以帮你"
        )
    )

    items = fake_redis.lists[state.agent_short_term_key(7, 1)]
    assert len(items) == 2
    assert '"role": "user"' in items[0] and "你好" in items[0]
    assert '"role": "assistant"' in items[1]
    assert fake_redis.ttls[state.agent_short_term_key(7, 1)] == 1800


def test_remember_turn_skips_empty_text(fake_redis: _FakeRedis) -> None:
    """空输入/空输出不写入（避免污染上下文）。"""
    run(orch._remember_turn(user_id=7, agent_id=1, input_text="", output_text=""))
    assert state.agent_short_term_key(7, 1) not in fake_redis.lists

    run(orch._remember_turn(user_id=7, agent_id=1, input_text="只有输入", output_text=""))
    items = fake_redis.lists[state.agent_short_term_key(7, 1)]
    assert len(items) == 1
    assert '"role": "user"' in items[0]


def test_remember_turn_is_fail_soft(monkeypatch: pytest.MonkeyPatch) -> None:
    """写入异常不得向上抛。"""

    def _boom(*args: Any, **kwargs: Any) -> Any:
        raise RuntimeError("redis down")

    monkeypatch.setattr(state, "get_redis", _boom)

    assert run(orch._remember_turn(user_id=7, agent_id=1, input_text="a", output_text="b")) is None


# ---------------------------------------------------------------------------
# execute_node 集成：短期上下文只喂 LLM，不进 conversation_history
# ---------------------------------------------------------------------------


def test_execute_injects_short_term_context_into_llm(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """短期记忆必须出现在传给 LLM 的消息列表**前面**（先历史后本轮）。"""
    captured: dict[str, Any] = {}

    async def _fake_reply(agent_config: Any, history: list[dict[str, str]], **kwargs: Any) -> str:
        captured["history"] = list(history)
        return "回复"

    monkeypatch.setattr(orch, "_call_llm_for_reply", _fake_reply)
    monkeypatch.setattr(orch, "_emit_task_progress", _noop)
    monkeypatch.setattr(orch, "_emit_conversation_message", _noop)

    short_term = [
        {"role": "user", "content": "历史提问"},
        {"role": "assistant", "content": "历史回答"},
    ]
    run(orch.execute_node(_execute_state(short_term)))

    history = captured["history"]
    assert history[:2] == short_term
    assert history[2] == {"role": "user", "content": "我喜欢用 Python 写脚本"}


def test_execute_keeps_short_term_out_of_conversation_history(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """**回归守卫**：短期上下文不得并入 ``conversation_history``。

    ``conversation_history`` 会被 persist_node 整条回调 Java 落 conversation_logs；
    若把历史轮次混进去，会导致历史对话被**重复落库**。
    """
    monkeypatch.setattr(orch, "_call_llm_for_reply", _fake_reply_ok)
    monkeypatch.setattr(orch, "_emit_task_progress", _noop)
    monkeypatch.setattr(orch, "_emit_conversation_message", _noop)

    short_term = [{"role": "user", "content": "历史提问"}]
    out = run(orch.execute_node(_execute_state(short_term)))

    assert out["conversation_history"] == [
        {"role": "user", "content": "我喜欢用 Python 写脚本"},
        {"role": "assistant", "content": "回复"},
    ]
    assert all("历史提问" not in m["content"] for m in out["conversation_history"])


async def _noop(*args: Any, **kwargs: Any) -> None:
    return None


async def _fake_reply_ok(agent_config: Any, history: list[dict[str, str]], **kwargs: Any) -> str:
    return "回复"


# ---------------------------------------------------------------------------
# persist_node 集成
# ---------------------------------------------------------------------------


def test_persist_writes_short_term_memory(
    fake_redis: _FakeRedis, monkeypatch: pytest.MonkeyPatch
) -> None:
    """任务收尾把本轮对话写入私有短期记忆。"""
    _patch_java(monkeypatch)

    run(orch.persist_node(_persist_state()))

    # 键必须带工作区：persist 用 state["workspace_path"]（此处为 "ws"）分桶
    items = fake_redis.lists[state.agent_short_term_key(7, 1, "ws")]
    assert len(items) == 2
    assert "我喜欢用 Python 写脚本" in items[0]
    assert "好的，记住了" in items[1]

    # 换一个工作区读不到这轮上下文（跨工作区污染回归）
    assert state.agent_short_term_key(7, 1, "ws-other") not in fake_redis.lists


def test_persist_budget_exceeded_reports_error_not_waiting_input(
    fake_redis: _FakeRedis, monkeypatch: pytest.MonkeyPatch
) -> None:
    """预算用尽必须回 error，不能回 waiting_input。

    回归的是「僵尸 waiting_input」：这条路径的图已经跑完、运行上下文会被
    _run_task_graph 的 finally 释放，报 waiting_input 会让前端出现一个
    submit_user_input 必然 404 的输入框（见 orchestrator.persist_node 注释）。
    """
    fake = _patch_java(monkeypatch)
    state = _persist_state(final_output="")
    state["budget_exceeded"] = True
    state["tokens_used"] = 2600
    state["token_budget"] = 2500

    run(orch.persist_node(state))

    assert len(fake.status_calls) == 1
    call = fake.status_calls[0]
    assert call["status"] == "error"
    assert call["budget_exceeded"] is True
    # 没有最终输出时，摘要也要说明中止原因，不能留空
    assert "预算" in call["result_summary"]
    assert "2600" in call["result_summary"]


def test_persist_normal_run_reports_done(
    fake_redis: _FakeRedis, monkeypatch: pytest.MonkeyPatch
) -> None:
    """未超预算的正常收尾仍然回 done（别把 error 分支写成默认分支）。"""
    fake = _patch_java(monkeypatch)

    run(orch.persist_node(_persist_state()))

    call = fake.status_calls[0]
    assert call["status"] == "done"
    assert call["budget_exceeded"] is False
    assert call["result_summary"] == "好的，记住了"


# ---------------------------------------------------------------------------
# 写：共享短期记忆（第 2 象限 / T30）
# ---------------------------------------------------------------------------


def _disable_extraction(monkeypatch: pytest.MonkeyPatch) -> None:
    from app.core.config import settings

    monkeypatch.setattr(settings, "memory_extraction_enabled", False, raising=False)


def test_persist_writes_global_short_term_summary(
    fake_redis: _FakeRedis, monkeypatch: pytest.MonkeyPatch
) -> None:
    """任务成功收尾时，向 ``session:global:{user_id}`` 写一条结论摘要。"""
    _patch_java(monkeypatch)
    _disable_extraction(monkeypatch)

    run(orch.persist_node(_persist_state(final_output="已生成周报并归档")))

    key = state.global_short_term_key(7)
    store = fake_redis.hashes[key]
    assert len(store) == 1
    entry = json.loads(next(iter(store.values())))
    assert entry["content"] == "已生成周报并归档"
    assert entry["source"] == "auto_summary"
    assert entry["at"].endswith("Z")
    assert fake_redis.ttls[key] == 1800


def test_persist_skips_global_summary_when_budget_exceeded(
    fake_redis: _FakeRedis, monkeypatch: pytest.MonkeyPatch
) -> None:
    """预算中止不是成功收尾，不写共享短期结论。"""
    _patch_java(monkeypatch)
    _disable_extraction(monkeypatch)
    state_dict = _persist_state(final_output="")
    state_dict["budget_exceeded"] = True

    run(orch.persist_node(state_dict))

    assert state.global_short_term_key(7) not in fake_redis.hashes


def test_persist_truncates_global_summary(
    fake_redis: _FakeRedis, monkeypatch: pytest.MonkeyPatch
) -> None:
    """结论摘要上限 500 字，避免把长文塞进共享短期。"""
    _patch_java(monkeypatch)
    _disable_extraction(monkeypatch)

    run(orch.persist_node(_persist_state(final_output="结" * 800)))

    entry = json.loads(next(iter(fake_redis.hashes[state.global_short_term_key(7)].values())))
    assert len(entry["content"]) == 500


def test_remember_result_summary_is_fail_soft(monkeypatch: pytest.MonkeyPatch) -> None:
    """共享短期写入异常不得影响收尾（只记 warning）。"""

    def _boom(*args: Any, **kwargs: Any) -> Any:
        raise RuntimeError("redis down")

    monkeypatch.setattr(state, "get_redis", _boom)

    assert run(orch._remember_result_summary(user_id=7, summary="结论")) is None


def test_persist_skips_extraction_when_disabled(
    fake_redis: _FakeRedis, monkeypatch: pytest.MonkeyPatch
) -> None:
    """默认关闭时，**不得**发生任何 LLM 提取调用（成本护栏）。"""
    _patch_java(monkeypatch)
    called: list[Any] = []

    async def _spy(**kwargs: Any) -> list[int]:
        called.append(kwargs)
        return [1]

    monkeypatch.setattr("app.core.memory.extract_and_store_memories", _spy)

    from app.core.config import settings

    monkeypatch.setattr(settings, "memory_extraction_enabled", False, raising=False)

    run(orch.persist_node(_persist_state()))

    assert called == []


def test_persist_runs_extraction_when_enabled(
    fake_redis: _FakeRedis, monkeypatch: pytest.MonkeyPatch
) -> None:
    """开关打开时，用本轮对话 + workspace_id 调用提取。"""
    _patch_java(monkeypatch)
    called: list[dict[str, Any]] = []

    async def _spy(**kwargs: Any) -> list[int]:
        called.append(kwargs)
        return [11, 12]

    monkeypatch.setattr("app.core.memory.extract_and_store_memories", _spy)

    from app.core.config import settings

    monkeypatch.setattr(settings, "memory_extraction_enabled", True, raising=False)

    run(orch.persist_node(_persist_state()))

    assert len(called) == 1
    assert called[0]["user_id"] == 7
    assert called[0]["agent_id"] == 1
    assert called[0]["workspace_id"] == 9
    assert called[0]["conversation"] == [
        {"role": "user", "content": "我喜欢用 Python 写脚本"},
        {"role": "assistant", "content": "好的，记住了"},
    ]


# ---------------------------------------------------------------------------
# _extract_long_term_memories
# ---------------------------------------------------------------------------


def test_extract_disabled_returns_empty(monkeypatch: pytest.MonkeyPatch) -> None:
    from app.core.config import settings

    monkeypatch.setattr(settings, "memory_extraction_enabled", False, raising=False)
    assert (
        run(
            orch._extract_long_term_memories(
                user_id=7, agent_id=1, input_text="a", output_text="b"
            )
        )
        == []
    )


def test_extract_empty_conversation_returns_empty(monkeypatch: pytest.MonkeyPatch) -> None:
    from app.core.config import settings

    monkeypatch.setattr(settings, "memory_extraction_enabled", True, raising=False)
    assert (
        run(
            orch._extract_long_term_memories(
                user_id=7, agent_id=1, input_text="", output_text=""
            )
        )
        == []
    )


def test_extract_returns_ids_when_enabled(monkeypatch: pytest.MonkeyPatch) -> None:
    from app.core.config import settings

    monkeypatch.setattr(settings, "memory_extraction_enabled", True, raising=False)

    async def _spy(**kwargs: Any) -> list[int]:
        return [1, 2, 3]

    monkeypatch.setattr("app.core.memory.extract_and_store_memories", _spy)

    ids = run(
        orch._extract_long_term_memories(
            user_id=7, agent_id=1, input_text="我偏好中文", output_text="好的"
        )
    )
    assert ids == [1, 2, 3]


def test_extract_is_fail_soft(monkeypatch: pytest.MonkeyPatch) -> None:
    """提取失败（LLM / 落库异常）返回空列表，不向上抛。"""
    from app.core.config import settings

    monkeypatch.setattr(settings, "memory_extraction_enabled", True, raising=False)

    async def _boom(**kwargs: Any) -> list[int]:
        raise RuntimeError("llm down")

    monkeypatch.setattr("app.core.memory.extract_and_store_memories", _boom)

    assert (
        run(
            orch._extract_long_term_memories(
                user_id=7, agent_id=1, input_text="a", output_text="b"
            )
        )
        == []
    )


def test_extract_drops_empty_message_from_conversation(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """只有一侧有内容时，对话里不出现空消息。"""
    from app.core.config import settings

    monkeypatch.setattr(settings, "memory_extraction_enabled", True, raising=False)
    captured: dict[str, Any] = {}

    async def _spy(**kwargs: Any) -> list[int]:
        captured.update(kwargs)
        return []

    monkeypatch.setattr("app.core.memory.extract_and_store_memories", _spy)

    run(orch._extract_long_term_memories(user_id=7, agent_id=1, input_text="", output_text="回答"))

    assert captured["conversation"] == [{"role": "assistant", "content": "回答"}]
