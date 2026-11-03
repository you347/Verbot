"""P4.5 S3：Python 会话上下文（session_id / thread_id / 短期记忆）与 TTS scene 收口。

覆盖
----
- 主图与 worker 的 ``thread_id`` 按 Session 隔离，缺省回退 legacy 规则；
- 私有短期记忆键按 Session 分桶，``session_id`` 贯穿读写调用；
- ``persist_node`` 只回传 ``assistant``（user 由 Java 写），且回调携带 ``session_id``；
- ``tts_request`` 携带真实 ``session_id`` 与 ``scene``（done / waiting_input / error）；
- ``waiting_input`` 续写复用挂起时的 ``session_id``，不因入参漂移。

运行方式
--------
    python -m pytest ai-python/tests/test_p45_session_context.py -v
"""

from __future__ import annotations

import asyncio
import sys
from pathlib import Path
from typing import Any, Optional

import pytest

AI_PYTHON_DIR = Path(__file__).resolve().parents[1]
if str(AI_PYTHON_DIR) not in sys.path:
    sys.path.insert(0, str(AI_PYTHON_DIR))

from app.core import orchestrator as orch  # noqa: E402
from app.core import state as state_module  # noqa: E402
from app.schemas.internal import AgentConfig  # noqa: E402


def run(coro):
    return asyncio.run(coro)


class _FakeConnectionManager:
    def __init__(self) -> None:
        self.sent: list[tuple[int, Any]] = []

    async def send_to_user(self, user_id: int, event: Any) -> int:
        self.sent.append((user_id, event))
        return 0

    def events_of(self, message_type: str) -> list[dict[str, Any]]:
        return [event for _uid, event in self.sent if event.get("type") == message_type]


class _FakeJavaClient:
    def __init__(self) -> None:
        self.conv_calls: list[dict[str, Any]] = []
        self.status_calls: list[tuple[int, dict[str, Any]]] = []
        self.work_report_calls: list[Any] = []

    async def report_conversation(self, payload: Any) -> dict[str, Any]:
        self.conv_calls.append(payload)
        return {}

    async def report_task_status(self, task_id: int, **kwargs: Any) -> dict[str, Any]:
        self.status_calls.append((task_id, kwargs))
        return {}

    async def report_work_report(self, payload: Any) -> dict[str, Any]:
        self.work_report_calls.append(payload)
        return {}


def _agent_config(agent_id: int = 5) -> AgentConfig:
    return AgentConfig(id=agent_id, name="测试Agent", system_prompt="你是一个助手。")


def _patch_ws(monkeypatch: pytest.MonkeyPatch) -> _FakeConnectionManager:
    manager = _FakeConnectionManager()
    monkeypatch.setattr("app.routers.ws.get_connection_manager", lambda: manager)
    return manager


def _patch_noop_status(monkeypatch: pytest.MonkeyPatch) -> None:
    async def _noop(**kwargs: Any) -> None:
        return None

    monkeypatch.setattr("app.core.state.set_agent_status", _noop)


class _FakeGraph:
    def __init__(self, result: dict[str, Any]) -> None:
        self._result = result
        self.configs: list[dict[str, Any]] = []

    async def ainvoke(self, state: Any, config: Any = None) -> dict[str, Any]:
        self.configs.append(config or {})
        return self._result


def _ctx(*, task_id: int, session_id: str = "", agent_id: int = 5) -> orch.TaskRunContext:
    return orch.TaskRunContext(
        task_id=task_id,
        agent_id=agent_id,
        user_id=7,
        command_mode="goal",
        workspace_path="ws",
        input_text="帮我看看",
        agent_config=_agent_config(agent_id),
        session_id=session_id,
    )


# ---------------------------------------------------------------------------
# 一、thread_id：按 Session 隔离 + legacy 兜底
# ---------------------------------------------------------------------------


def test_main_thread_id_isolated_by_session() -> None:
    """两个 Session 的主图 thread_id 不同；同 Session 的不同任务共享一个 thread。"""
    first = orch._task_thread_id(session_id="s1", user_id=7, agent_id=1, task_id=9)
    second = orch._task_thread_id(session_id="s2", user_id=7, agent_id=1, task_id=9)
    same_session_other_task = orch._task_thread_id(
        session_id="s1", user_id=7, agent_id=1, task_id=10
    )

    assert first == "s1"
    assert second == "s2"
    assert first != second
    assert first == same_session_other_task


def test_thread_id_legacy_fallback_without_session() -> None:
    """``session_id`` 为空时走 ``legacy:{user_id}:{agent_id}:{task_id}``（worker 加 ``:worker``）。"""
    assert orch._task_thread_id(session_id="", user_id=7, agent_id=1, task_id=9) == "legacy:7:1:9"
    assert (
        orch._task_thread_id(session_id="", user_id=7, agent_id=1, task_id=9, worker=True)
        == "legacy:7:1:9:worker"
    )
    assert (
        orch._task_thread_id(session_id="s1", user_id=7, agent_id=1, task_id=9, worker=True)
        == "s1:9"
    )


def test_run_task_graph_uses_session_id_as_thread(monkeypatch: pytest.MonkeyPatch) -> None:
    """``_run_task_graph`` 真正把 session_id 交给 checkpointer，两个会话互不覆盖。"""
    graph = _FakeGraph({"final_output": "ok"})

    async def _empty_context(*args: Any, **kwargs: Any) -> list[dict[str, str]]:
        return []

    monkeypatch.setattr(orch, "_get_task_graph", lambda: graph)
    monkeypatch.setattr(orch, "_load_short_term_context", _empty_context)
    _patch_ws(monkeypatch)

    run(orch._run_task_graph(_ctx(task_id=9001, session_id="s1")))
    run(orch._run_task_graph(_ctx(task_id=9002, session_id="s2")))

    thread_ids = [cfg["configurable"]["thread_id"] for cfg in graph.configs]
    assert thread_ids == ["s1", "s2"]
    assert thread_ids[0] != thread_ids[1]


# ---------------------------------------------------------------------------
# 二、私有短期记忆：按 Session 分桶
# ---------------------------------------------------------------------------


def test_short_term_key_differs_per_session() -> None:
    key_s1 = state_module.agent_short_term_key(7, 1, "ws", session_id="s1")
    key_s2 = state_module.agent_short_term_key(7, 1, "ws", session_id="s2")
    legacy = state_module.agent_short_term_key(7, 1, "ws", session_id=None)

    assert key_s1 == "session:agent:7:1:s:s1"
    assert key_s2 == "session:agent:7:1:s:s2"
    assert key_s1 != key_s2
    assert legacy.startswith("session:agent:7:1:ws:")


def test_load_short_term_context_passes_session_id(monkeypatch: pytest.MonkeyPatch) -> None:
    captured: dict[str, Any] = {}

    async def _fake_list(**kwargs: Any) -> list[dict[str, Any]]:
        captured.update(kwargs)
        return [{"role": "user", "content": "hi"}]

    monkeypatch.setattr(state_module, "list_short_term_memories", _fake_list)

    items = run(orch._load_short_term_context(7, 1, "ws", session_id="s1"))

    assert captured["session_id"] == "s1"
    assert items == [{"role": "user", "content": "hi"}]


def test_remember_turn_writes_session_bucket(monkeypatch: pytest.MonkeyPatch) -> None:
    calls: list[dict[str, Any]] = []

    async def _fake_append(**kwargs: Any) -> int:
        calls.append(kwargs)
        return 1

    monkeypatch.setattr(state_module, "append_short_term_memory", _fake_append)

    run(
        orch._remember_turn(
            user_id=7,
            agent_id=1,
            input_text="问题",
            output_text="答案",
            workspace_path="ws",
            session_id="s1",
        )
    )

    assert [c["role"] for c in calls] == ["user", "assistant"]
    assert all(c["session_id"] == "s1" for c in calls)


# ---------------------------------------------------------------------------
# 三、消息写入：只回传 assistant，且带 session_id
# ---------------------------------------------------------------------------


def test_persist_skips_user_message_and_sends_session(monkeypatch: pytest.MonkeyPatch) -> None:
    fake_java = _FakeJavaClient()
    monkeypatch.setattr("app.services.java_callback.get_java_callback_client", lambda: fake_java)

    state: dict[str, Any] = {
        "task_id": 9003,
        "agent_id": 5,
        "user_id": 7,
        "session_id": "sess-42",
        "command_mode": "goal",
        "agent_config": _agent_config(),
        "workspace_path": "ws",
        "input_text": "你好",
        "conversation_history": [
            {"role": "user", "content": "你好"},
            {"role": "assistant", "content": "你好，有什么可以帮你"},
        ],
        "final_output": "你好，有什么可以帮你",
    }

    run(orch.persist_node(state))

    assert len(fake_java.conv_calls) == 1
    payload = fake_java.conv_calls[0]
    assert payload["role"] == "assistant"
    assert payload["session_id"] == "sess-42"


# ---------------------------------------------------------------------------
# 四、TTS scene：done / waiting_input / error 均带真实 session_id
# ---------------------------------------------------------------------------


def test_notify_node_emits_done_scene_with_session(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    manager = _patch_ws(monkeypatch)
    _patch_noop_status(monkeypatch)

    state: dict[str, Any] = {
        "task_id": 9004,
        "agent_id": 5,
        "user_id": 7,
        "session_id": "sess-42",
        "command_mode": "goal",
        "agent_config": _agent_config(),
        "final_output": "已经帮你整理好了",
    }

    run(orch.notify_node(state))

    tts = manager.events_of("tts_request")
    assert len(tts) == 1
    assert tts[0]["data"]["session_id"] == "sess-42"
    assert tts[0]["data"]["scene"] == "done"
    assert tts[0]["data"]["text"] == "已经帮你整理好了"


def test_interrupt_emits_waiting_input_scene(monkeypatch: pytest.MonkeyPatch) -> None:
    manager = _patch_ws(monkeypatch)
    fake_java = _FakeJavaClient()
    monkeypatch.setattr("app.services.java_callback.get_java_callback_client", lambda: fake_java)
    monkeypatch.setattr(orch, "_get_task_graph", lambda: _FakeGraph({"__interrupt__": True}))

    async def _empty_context(*args: Any, **kwargs: Any) -> list[dict[str, str]]:
        return []

    monkeypatch.setattr(orch, "_load_short_term_context", _empty_context)

    ctx = _ctx(task_id=9005, session_id="sess-42")
    try:
        run(orch._run_task_graph(ctx))
        assert ctx.waiting_confirmation is True
        tts = manager.events_of("tts_request")
        assert len(tts) == 1
        assert tts[0]["data"]["scene"] == "waiting_input"
        assert tts[0]["data"]["session_id"] == "sess-42"
        assert tts[0]["data"]["text"]
    finally:
        orch._running_tasks.pop(9005, None)
        orch._task_handles.pop(9005, None)


def test_task_error_emits_error_scene_with_truncated_text(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    manager = _patch_ws(monkeypatch)
    _patch_noop_status(monkeypatch)
    fake_java = _FakeJavaClient()
    monkeypatch.setattr("app.services.java_callback.get_java_callback_client", lambda: fake_java)

    ctx = _ctx(task_id=9006, session_id="sess-42")
    orch._running_tasks[9006] = ctx
    long_detail = "工具调用失败：" + "x" * 300

    try:
        run(orch._handle_task_error(ctx, RuntimeError(f"{long_detail}\n第二行不该被播报")))
        tts = manager.events_of("tts_request")
        assert len(tts) == 1
        data = tts[0]["data"]
        assert data["scene"] == "error"
        assert data["session_id"] == "sess-42"
        assert data["text"].startswith("任务执行失败：")
        assert "\n" not in data["text"]
        assert len(data["text"]) <= orch.TTS_ERROR_TEXT_MAX
    finally:
        orch._running_tasks.pop(9006, None)


# ---------------------------------------------------------------------------
# 五、waiting_input 续写：复用挂起时的 session_id
# ---------------------------------------------------------------------------


def test_submit_user_input_keeps_suspended_session(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    graph = _FakeGraph({})
    monkeypatch.setattr(orch, "_get_task_graph", lambda: graph)

    async def _scenario() -> dict[str, Any]:
        result = await orch.submit_user_input(
            task_id=9007,
            content="确认",
            input_type="text",
            session_id="attacker-session",
        )
        handle: Optional[asyncio.Task[Any]] = orch._task_handles.get(9007)
        assert handle is not None
        await handle
        return result

    ctx = _ctx(task_id=9007, session_id="sess-42")
    ctx.waiting_confirmation = True
    orch._running_tasks[9007] = ctx

    try:
        result = run(_scenario())
        assert result["status"] == "confirmed"
        assert ctx.session_id == "sess-42"
        thread_ids = [cfg["configurable"]["thread_id"] for cfg in graph.configs]
        assert thread_ids == ["sess-42"]
    finally:
        orch._running_tasks.pop(9007, None)
        orch._task_handles.pop(9007, None)


# ---------------------------------------------------------------------------
# 六、SupervisorTaskRequest 承接 session_id（R2 契约扩展）
# ---------------------------------------------------------------------------


def test_supervisor_request_passes_session_id(monkeypatch: pytest.MonkeyPatch) -> None:
    captured: dict[str, Any] = {}

    async def _fake_supervisor_task(**kwargs: Any) -> dict[str, Any]:
        captured.update(kwargs)
        return {"status": "accepted"}

    monkeypatch.setattr(orch, "run_supervisor_task", _fake_supervisor_task)

    payload = orch.SupervisorTaskRequest(
        parent_task_id=9101,
        user_id=7,
        session_id="sess-42",
    )
    result = run(orch.run_supervisor_request(payload))

    assert result == {"status": "accepted"}
    assert captured["session_id"] == "sess-42"


def test_supervisor_request_session_id_defaults_to_empty() -> None:
    # extra="ignore" 下若模型漏加字段，Java 传来的 session_id 会被静默丢弃，
    # 故这里直接断言字段存在且默认空（worker 回落 legacy thread_id）。
    payload = orch.SupervisorTaskRequest(parent_task_id=9102, user_id=7)

    assert payload.session_id == ""