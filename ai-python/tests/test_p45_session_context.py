"""P4.5 S3：Python 会话上下文（session_id / thread_id / 短期记忆）与 TTS scene 收口。

覆盖
----
- 主图与 worker 的 ``thread_id`` **按任务隔离**（R-07 / Harness Phase 0）：
  ``task:{task_id}`` / ``task:{task_id}:worker``；``task_id`` 缺失才回退旧 session/legacy 规则；
- 旧 checkpoint 兼容：旧面包屑没有 ``thread_id`` 时按旧规则回退一次，新面包屑直接复用记录值；
- 终态（done/error/cancelled）删除 Redis 面包屑，挂起（interrupt）时保留；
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
import json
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


class _FakeRedis:
    """最小异步 Redis 替身：只覆盖面包屑用到的 ``setex`` / ``get`` / ``delete``。"""

    def __init__(self) -> None:
        self.store: dict[str, str] = {}

    async def setex(self, key: str, ttl: int, value: str) -> None:
        self.store[key] = value

    async def get(self, key: str) -> Optional[str]:
        return self.store.get(key)

    async def delete(self, key: str) -> int:
        return 1 if self.store.pop(key, None) is not None else 0


@pytest.fixture(autouse=True)
def _fake_redis(monkeypatch: pytest.MonkeyPatch) -> _FakeRedis:
    """所有用例都不连真实 Redis（R-07 终态清面包屑会走 get_redis）。"""
    fake = _FakeRedis()
    monkeypatch.setattr(state_module, "get_redis", lambda: fake)
    return fake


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
        self.step_calls: list[dict[str, Any]] = []

    async def report_conversation(self, payload: Any) -> dict[str, Any]:
        self.conv_calls.append(payload)
        return {}

    async def report_task_status(self, task_id: int, **kwargs: Any) -> dict[str, Any]:
        self.status_calls.append((task_id, kwargs))
        return {}

    async def report_work_report(self, payload: Any) -> dict[str, Any]:
        self.work_report_calls.append(payload)
        return {}

    async def report_task_step(self, task_id: int, **kwargs: Any) -> dict[str, Any]:
        self.step_calls.append({"task_id": task_id, **kwargs})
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
# 一、thread_id：任务级隔离（R-07 / Harness Phase 0）
# ---------------------------------------------------------------------------


def test_main_thread_id_is_task_scoped() -> None:
    """新任务主图 thread_id = ``task:{task_id}``：同 session 两个任务不共享 checkpoint。"""
    first = orch._task_thread_id(session_id="s1", user_id=7, agent_id=1, task_id=9)
    second = orch._task_thread_id(session_id="s1", user_id=7, agent_id=1, task_id=10)
    other_session = orch._task_thread_id(session_id="s2", user_id=7, agent_id=1, task_id=9)

    assert first == "task:9"
    assert second == "task:10"
    assert first != second
    # 任务级：同一 task_id 与 session 解耦（session 只影响短期记忆分桶）
    assert first == other_session


def test_worker_thread_id_is_task_scoped() -> None:
    """worker 子图 = ``task:{task_id}:worker``（多 worker 并行按子任务隔离）。"""
    assert (
        orch._task_thread_id(session_id="s1", user_id=7, agent_id=1, task_id=9, worker=True)
        == "task:9:worker"
    )
    assert orch._worker_thread_id(7, 1, 9, session_id="s1") == "task:9:worker"


def test_thread_id_legacy_fallback_only_without_task_id() -> None:
    """``task_id`` 缺失才走旧规则（旧调用/测试）；有 task_id 一律任务级。"""
    assert orch._task_thread_id(session_id="", user_id=7, agent_id=1, task_id=9) == "task:9"
    assert (
        orch._task_thread_id(session_id="s1", user_id=7, agent_id=1, task_id=None) == "s1"
    )
    assert (
        orch._task_thread_id(session_id="", user_id=7, agent_id=1, task_id=None)
        == "legacy:7:1"
    )
    assert (
        orch._task_thread_id(
            session_id="", user_id=7, agent_id=1, task_id=None, worker=True
        )
        == "legacy:7:1:worker"
    )


def test_legacy_thread_override_reuses_old_checkpoint_thread() -> None:
    """面包屑里的旧 thread 优先复用一次（读取合并前 checkpoint），不按新规则重拼。"""
    assert (
        orch._task_thread_id(
            session_id="s1", user_id=7, agent_id=1, task_id=9, legacy_thread_id="s1"
        )
        == "s1"
    )
    assert (
        orch._task_thread_id(
            session_id="", user_id=7, agent_id=1, task_id=9, legacy_thread_id="legacy:7:1:9"
        )
        == "legacy:7:1:9"
    )
    # 旧规则 helper 本身（只读回退用）
    assert (
        orch._legacy_task_thread_id(session_id="s1", user_id=7, agent_id=1, task_id=9) == "s1"
    )
    assert (
        orch._legacy_task_thread_id(session_id="", user_id=7, agent_id=1, task_id=9)
        == "legacy:7:1:9"
    )


def test_run_task_graph_uses_task_thread(monkeypatch: pytest.MonkeyPatch) -> None:
    """``_run_task_graph`` 把任务级 thread 交给 checkpointer：同会话两任务互不覆盖。"""
    graph = _FakeGraph({"final_output": "ok"})

    async def _empty_context(*args: Any, **kwargs: Any) -> list[dict[str, str]]:
        return []

    monkeypatch.setattr(orch, "_get_task_graph", lambda: graph)
    monkeypatch.setattr(orch, "_load_short_term_context", _empty_context)
    _patch_ws(monkeypatch)

    run(orch._run_task_graph(_ctx(task_id=9001, session_id="s1")))
    run(orch._run_task_graph(_ctx(task_id=9002, session_id="s1")))

    thread_ids = [cfg["configurable"]["thread_id"] for cfg in graph.configs]
    assert thread_ids == ["task:9001", "task:9002"]
    assert thread_ids[0] != thread_ids[1]


def test_breadcrumb_records_task_thread_for_new_task(
    monkeypatch: pytest.MonkeyPatch, _fake_redis: _FakeRedis
) -> None:
    """新面包屑记录 ``thread_id=task:{id}``；恢复后 resume 复用同一 thread。"""
    ctx = _ctx(task_id=9011, session_id="sess-new")
    run(orch._remember_ctx_breadcrumb(ctx))

    key = orch._CTX_BREADCRUMB_KEY.format(task_id=9011)
    assert json.loads(_fake_redis.store[key])["thread_id"] == "task:9011"

    restored = run(orch._restore_ctx_breadcrumb(9011))
    assert restored is not None
    assert restored.legacy_thread_id == "task:9011"

    graph = _FakeGraph({"final_output": "ok"})
    monkeypatch.setattr(orch, "_get_task_graph", lambda: graph)
    run(orch._resume_task_graph(restored, decision={"confirmed": True}))

    assert graph.configs[0]["configurable"]["thread_id"] == "task:9011"


def test_resume_uses_legacy_thread_from_old_breadcrumb(
    monkeypatch: pytest.MonkeyPatch, _fake_redis: _FakeRedis
) -> None:
    """合并前写入的旧面包屑（无 thread_id）：按旧 session 规则回退一次，续跑不丢 checkpoint。"""
    task_id = 9012
    _fake_redis.store[orch._CTX_BREADCRUMB_KEY.format(task_id=task_id)] = json.dumps(
        {
            "user_id": 7,
            "agent_id": 5,
            "session_id": "sess-old",
            "workspace_path": "ws",
            "input_text": "旧任务",
            "command_mode": "plan",
            "run_id": "run-old",
        },
        ensure_ascii=False,
    )

    restored = run(orch._restore_ctx_breadcrumb(task_id))
    assert restored is not None
    assert restored.legacy_thread_id == "sess-old"

    graph = _FakeGraph({"final_output": "ok"})
    monkeypatch.setattr(orch, "_get_task_graph", lambda: graph)
    # 兔子洞：旧面包屑带 run_id 会补启心跳协程（会真回调），单测按 no-op 处理。
    monkeypatch.setattr(orch, "_start_run_heartbeat_for", lambda *a, **k: None)
    run(orch._resume_task_graph(restored, decision={"confirmed": True}))

    assert graph.configs[0]["configurable"]["thread_id"] == "sess-old"


# ---------------------------------------------------------------------------
# 一之二、终态清理面包屑（R-07 V-2）+ task_step run_id 透传
# ---------------------------------------------------------------------------


def _breadcrumb_key(task_id: int) -> str:
    return orch._CTX_BREADCRUMB_KEY.format(task_id=task_id)


async def _empty_context(*args: Any, **kwargs: Any) -> list[dict[str, str]]:
    return []


def test_terminal_done_clears_ctx_breadcrumb(
    monkeypatch: pytest.MonkeyPatch, _fake_redis: _FakeRedis
) -> None:
    """done 终态：面包屑删除，重启后不会被当可续跑任务。"""
    task_id = 9021
    ctx = _ctx(task_id=task_id, session_id="s1")
    run(orch._remember_ctx_breadcrumb(ctx))
    assert _breadcrumb_key(task_id) in _fake_redis.store

    monkeypatch.setattr(orch, "_get_task_graph", lambda: _FakeGraph({"final_output": "ok"}))
    monkeypatch.setattr(orch, "_load_short_term_context", _empty_context)
    _patch_ws(monkeypatch)

    run(orch._run_task_graph(ctx))
    assert _breadcrumb_key(task_id) not in _fake_redis.store


def test_parked_task_keeps_ctx_breadcrumb(
    monkeypatch: pytest.MonkeyPatch, _fake_redis: _FakeRedis
) -> None:
    """挂起（plan interrupt）不是终态：面包屑必须保留，否则重启后续不上。"""
    task_id = 9022
    ctx = _ctx(task_id=task_id, session_id="s1")
    run(orch._remember_ctx_breadcrumb(ctx))

    monkeypatch.setattr(orch, "_get_task_graph", lambda: _FakeGraph({"__interrupt__": True}))
    monkeypatch.setattr(orch, "_load_short_term_context", _empty_context)
    _patch_ws(monkeypatch)
    monkeypatch.setattr(
        "app.services.java_callback.get_java_callback_client", lambda: _FakeJavaClient()
    )

    try:
        run(orch._run_task_graph(ctx))
        assert ctx.waiting_confirmation is True
        assert _breadcrumb_key(task_id) in _fake_redis.store
    finally:
        orch._running_tasks.pop(task_id, None)
        orch._task_handles.pop(task_id, None)


def test_terminal_error_clears_ctx_breadcrumb(
    monkeypatch: pytest.MonkeyPatch, _fake_redis: _FakeRedis
) -> None:
    """error 终态：面包屑删除。"""
    task_id = 9023
    ctx = _ctx(task_id=task_id, session_id="s1")
    run(orch._remember_ctx_breadcrumb(ctx))
    assert _breadcrumb_key(task_id) in _fake_redis.store

    async def _noop(*args: Any, **kwargs: Any) -> None:
        return None

    _patch_ws(monkeypatch)
    _patch_noop_status(monkeypatch)
    monkeypatch.setattr(orch, "_emit_semantic_event", _noop)
    monkeypatch.setattr(orch, "_emit_persistent_notify", _noop)
    monkeypatch.setattr(orch, "_emit_tts_request_for", _noop)
    monkeypatch.setattr(
        "app.services.java_callback.get_java_callback_client", lambda: _FakeJavaClient()
    )

    run(orch._handle_task_error(ctx, RuntimeError("boom")))
    assert _breadcrumb_key(task_id) not in _fake_redis.store


def test_terminal_cancelled_clears_ctx_breadcrumb(
    monkeypatch: pytest.MonkeyPatch, _fake_redis: _FakeRedis
) -> None:
    """cancelled 终态：面包屑删除。"""
    task_id = 9024
    ctx = _ctx(task_id=task_id, session_id="s1")
    run(orch._remember_ctx_breadcrumb(ctx))
    assert _breadcrumb_key(task_id) in _fake_redis.store

    _patch_noop_status(monkeypatch)
    run(orch._mark_task_cancelled(ctx))
    assert _breadcrumb_key(task_id) not in _fake_redis.store


def test_report_task_step_passes_run_id_to_callback(monkeypatch: pytest.MonkeyPatch) -> None:
    """R-07：``_report_task_step`` 的 run_id 原样透传（Java 按 run 隔离重试历史）。"""
    fake_java = _FakeJavaClient()
    monkeypatch.setattr(
        "app.services.java_callback.get_java_callback_client", lambda: fake_java
    )

    run(
        orch._report_task_step(
            task_id=9031,
            run_id="run-step-1",
            step_order=1,
            description="执行工具 file_read",
            status="done",
        )
    )

    assert fake_java.step_calls[0]["run_id"] == "run-step-1"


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
        # R-07：线程按任务隔离；挂起时的 session 只保留在 ctx（短期记忆/事件归属）。
        assert thread_ids == ["task:9007"]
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