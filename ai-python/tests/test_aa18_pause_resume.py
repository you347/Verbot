"""AA-18：安全暂停/恢复（turn 边界快照 + pause_gate）定向测试。

覆盖：
- pause_gate 首次 interrupt、resume 后放行，execute 不在 pause_gate 重放；
- execute_node 暂停快照、resume 复用快照且不重复用户消息；
- 真实 LangGraph checkpointer 对 messages（含 tool_calls/tool_call_id）的序列化保真；
- _run_task_graph 命中 pause interrupt 时保留 ctx/心跳，不按 plan waiting_input 处理。

全部使用 fake 图/模型与内存 checkpointer，不连 Java/Redis/LLM。
"""
from __future__ import annotations

import asyncio
import sys
from pathlib import Path
from typing import Any, TypedDict

import pytest

AI_PYTHON_DIR = Path(__file__).resolve().parents[1]
if str(AI_PYTHON_DIR) not in sys.path:
    sys.path.insert(0, str(AI_PYTHON_DIR))

from app.core import orchestrator as orch  # noqa: E402
from app.schemas.internal import AgentConfig  # noqa: E402


def run(coro):
    return asyncio.run(coro)


@pytest.fixture(autouse=True)
def _isolate(monkeypatch: pytest.MonkeyPatch) -> None:
    from app.core import steer

    async def _noop(**kwargs: Any) -> bool:
        return True

    async def _ensure_run(task_id: int, **kwargs: Any) -> None:
        return None

    monkeypatch.setattr("app.core.state.set_agent_status", lambda **kw: asyncio.sleep(0))
    monkeypatch.setattr(orch, "_load_short_term_context",
                        lambda *a, **kw: asyncio.sleep(0, result=[]))
    monkeypatch.setattr(steer, "ensure_run", _ensure_run)
    from app.services import semantic_events
    monkeypatch.setattr(semantic_events, "emit", _noop)
    orch._pause_requested.clear()
    orch._resume_inflight.clear()
    orch._task_handles.clear()
    yield
    orch._pause_requested.clear()
    orch._resume_inflight.clear()
    orch._task_handles.clear()
    orch._running_tasks.clear()


def _state(task_id: int) -> dict[str, Any]:
    return {
        "task_id": task_id,
        "agent_id": 1,
        "user_id": 7,
        "session_id": "s-aa18",
        "run_id": "run-aa18",
        "command_mode": "goal",
        "input_text": "执行 AA18",
        "workspace_path": "ws",
        "agent_config": AgentConfig(id=1, name="AA18", system_prompt="x", workspace_path="ws"),
        "conversation_history": [],
    }


def _ctx(task_id: int) -> orch.TaskRunContext:
    return orch.TaskRunContext(
        task_id=task_id,
        agent_id=1,
        user_id=7,
        command_mode="goal",  # type: ignore[arg-type]
        workspace_path="ws",
        input_text="执行 AA18",
        agent_config=AgentConfig(id=1, name="AA18", system_prompt="x"),
        session_id="s-aa18",
        run_id="run-aa18",
    )


def test_pause_gate_interrupts_then_resumes_without_side_effect() -> None:
    from langgraph.checkpoint.memory import MemorySaver
    from langgraph.graph import END, START, StateGraph
    from langgraph.types import Command

    class S(TypedDict, total=False):
        paused: bool
        pause_snapshot: dict[str, Any]
        executed: int
        done: bool

    effects: list[str] = []

    async def execute(state: S) -> dict[str, Any]:
        if state.get("pause_snapshot"):
            effects.append("execute-resume")
            return {"paused": False}
        effects.append("execute")
        return {"paused": True, "pause_snapshot": {"step_order": 1}}

    async def persist(state: S) -> dict[str, Any]:
        effects.append("persist")
        return {"done": True}

    g = StateGraph(S)
    g.add_node("execute", execute)
    g.add_node("pause_gate", orch.pause_gate_node)
    g.add_node("persist", persist)
    g.add_conditional_edges("execute", lambda s: "pause_gate" if s.get("paused") else "persist",
                            {"pause_gate": "pause_gate", "persist": "persist"})
    g.add_edge("pause_gate", "execute")
    g.add_edge("persist", END)
    g.add_edge(START, "execute")
    app = g.compile(checkpointer=MemorySaver())
    config = {"configurable": {"thread_id": "aa18-mini"}}

    first = run(app.ainvoke({"paused": False}, config))
    assert "__interrupt__" in first
    assert effects == ["execute"], "pause_gate 拦截前不应进入 persist"

    second = run(app.ainvoke(Command(resume={"kind": "run_resume"}), config))
    assert second.get("done") is True
    assert effects == ["execute", "execute-resume", "persist"], "resume 重入 execute 但不重放 pause_gate 前副作用"


def test_checkpoint_roundtrip_preserves_tool_messages() -> None:
    from langchain_core.messages import AIMessage, HumanMessage, ToolMessage
    from langgraph.checkpoint.memory import MemorySaver
    from langgraph.graph import END, START, StateGraph
    from langgraph.types import Command

    class S(TypedDict, total=False):
        paused: bool
        pause_snapshot: dict[str, Any]
        restored: list[Any]

    msgs = [
        HumanMessage(content="hi"),
        AIMessage(content="", tool_calls=[{"name": "file_read", "args": {"path": "a"}, "id": "c1"}]),
        ToolMessage(content="ok", tool_call_id="c1", name="file_read"),
    ]

    async def execute(state: S) -> dict[str, Any]:
        return {"paused": True, "pause_snapshot": {"messages": msgs, "step_order": 2}}

    async def pause_gate(state: S) -> dict[str, Any]:
        from langgraph.types import interrupt
        value = interrupt({"kind": "run_pause", "step_order": 2})
        return {"paused": False, "restored": list(state["pause_snapshot"]["messages"])}

    async def done(state: S) -> dict[str, Any]:
        return {}

    g = StateGraph(S)
    g.add_node("execute", execute)
    g.add_node("pause_gate", pause_gate)
    g.add_node("done", done)
    g.add_conditional_edges("execute", lambda s: "pause_gate" if s.get("paused") else "done",
                            {"pause_gate": "pause_gate", "done": "done"})
    g.add_edge("pause_gate", "done")
    g.add_edge("done", END)
    g.add_edge(START, "execute")
    app = g.compile(checkpointer=MemorySaver())
    config = {"configurable": {"thread_id": "aa18-roundtrip"}}

    run(app.ainvoke({"paused": False}, config))
    result = run(app.ainvoke(Command(resume={"kind": "run_resume"}), config))
    restored = result.get("restored") or []
    assert [type(m).__name__ for m in restored] == ["HumanMessage", "AIMessage", "ToolMessage"]
    assert restored[1].tool_calls[0]["id"] == "c1"
    assert restored[2].tool_call_id == "c1"


def test_execute_node_pauses_with_snapshot_and_resume_skips_user_echo(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    calls: list[dict[str, Any]] = []

    async def fake_reply(*args: Any, **kwargs: Any) -> str:
        calls.append(kwargs)
        if kwargs.get("seed") is None:
            raise orch.PauseRequested({"messages": [], "step_order": 3})
        return "done"

    emitted: list[str] = []

    async def no_emit(*args: Any, **kwargs: Any) -> None:
        emitted.append(str(kwargs.get("role") or kwargs.get("step_description") or "x"))

    async def no_progress(*args: Any, **kwargs: Any) -> None:
        emitted.append("progress")

    monkeypatch.setattr(orch, "_call_llm_for_reply", fake_reply)
    monkeypatch.setattr(orch, "_emit_conversation_message", no_emit)
    monkeypatch.setattr(orch, "_emit_task_progress", no_progress)
    monkeypatch.setattr(orch, "_report_plan_progress", no_progress)

    state = _state(990001)
    paused = run(orch.execute_node(state))  # type: ignore[arg-type]
    assert paused["paused"] is True
    assert paused["pause_snapshot"]["step_order"] == 3
    assert emitted.count("user") == 1

    # resume：把暂停态写回 state，execute 必须复用 snapshot 且不再发一次 user 消息
    state.update({"paused": False, "pause_snapshot": paused["pause_snapshot"]})
    final = run(orch.execute_node(state))  # type: ignore[arg-type]
    assert final["paused"] is False
    assert calls[-1]["seed"] is not None
    assert emitted.count("user") == 1, "resume 不得重复发送 user 消息"


def test_run_task_graph_pause_interrupt_keeps_ctx(monkeypatch: pytest.MonkeyPatch) -> None:
    class _PauseGraph:
        async def ainvoke(self, state: dict[str, Any], config: Any = None) -> dict[str, Any]:
            return {"__interrupt__": [{"value": {"kind": "run_pause", "step_order": 4}}]}

    async def noop(*args: Any, **kwargs: Any) -> None:
        return None

    monkeypatch.setattr(orch, "_get_task_graph", lambda: _PauseGraph())
    monkeypatch.setattr(orch, "_emit_checkpoint_saved", noop)
    monkeypatch.setattr(orch, "_remember_ctx_breadcrumb", noop)
    monkeypatch.setattr(orch, "_report_task_paused", noop)
    monkeypatch.setattr(orch, "_start_run_heartbeat", lambda ctx: None)
    monkeypatch.setattr(orch, "_stop_run_heartbeat", lambda task_id: None)
    ctx = _ctx(990002)
    orch._running_tasks[ctx.task_id] = ctx

    run(orch._run_task_graph(ctx))

    assert ctx.paused is True
    assert ctx.waiting_confirmation is False
    assert orch.get_run_context(ctx.task_id) is ctx
    assert ctx.task_id not in orch._task_handles

def test_request_pause_rejects_waiting_input() -> None:
    from app.schemas.common import ApiError

    ctx = _ctx(990003)
    ctx.waiting_confirmation = True
    orch._running_tasks[ctx.task_id] = ctx

    with pytest.raises(ApiError) as ei:
        run(orch.request_pause_task(ctx.task_id))
    assert ei.value.http_status == 409
    assert ctx.task_id not in orch._pause_requested


def test_request_pause_then_cancel_resume_before_boundary() -> None:
    ctx = _ctx(990004)
    orch._running_tasks[ctx.task_id] = ctx

    out = run(orch.request_pause_task(ctx.task_id))
    assert out["applied"] is True and ctx.task_id in orch._pause_requested
    # 尚未到安全边界时用户直接恢复：撤销暂停请求，不启动续跑协程
    out2 = run(orch.request_resume_task(ctx.task_id))
    assert out2["applied"] is False and out2["reason"] == "pause_cancelled"
    assert ctx.task_id not in orch._pause_requested
    assert ctx.task_id not in orch._task_handles


def test_request_resume_schedules_resume_graph(monkeypatch: pytest.MonkeyPatch) -> None:
    ctx = _ctx(990005)
    ctx.paused = True
    orch._running_tasks[ctx.task_id] = ctx
    seen: dict[str, Any] = {}

    async def fake_resume(c: Any, *, decision: Any = None) -> None:
        seen["task_id"] = c.task_id
        seen["decision"] = decision

    monkeypatch.setattr(orch, "_resume_task_graph", fake_resume)

    async def _main() -> dict[str, Any]:
        out = await orch.request_resume_task(ctx.task_id)
        handle = orch._task_handles.get(ctx.task_id)
        if handle is not None:
            await handle
        return out

    out = run(_main())
    assert out["applied"] is True
    assert seen == {"task_id": ctx.task_id, "decision": {"kind": "run_resume"}}
    assert ctx.task_id not in orch._resume_inflight
    assert ctx.task_id not in orch._task_handles


def test_request_resume_restores_ctx_after_process_restart(monkeypatch: pytest.MonkeyPatch) -> None:
    ctx = _ctx(990006)
    ctx.paused = True
    seen: dict[str, Any] = {}

    async def fake_restore(task_id: int) -> Any:
        return ctx if task_id == ctx.task_id else None

    async def fake_resume(c: Any, *, decision: Any = None) -> None:
        seen["decision"] = decision

    monkeypatch.setattr(orch, "_restore_ctx_breadcrumb", fake_restore)
    monkeypatch.setattr(orch, "_resume_task_graph", fake_resume)

    async def _main() -> dict[str, Any]:
        out = await orch.request_resume_task(ctx.task_id)
        handle = orch._task_handles.get(ctx.task_id)
        if handle is not None:
            await handle
        return out

    out = run(_main())
    assert out["applied"] is True
    assert seen["decision"] == {"kind": "run_resume"}
    assert orch.get_run_context(ctx.task_id) is ctx


def test_sqlite_checkpointer_preserves_pause_snapshot(tmp_path) -> None:
    """真实 SqliteSaver（与生产同一序列化器）往返：暂停快照与 tool 消息保真。"""
    import sqlite3

    from langchain_core.messages import AIMessage, HumanMessage, ToolMessage
    from langgraph.checkpoint.sqlite import SqliteSaver
    from langgraph.graph import END, START, StateGraph
    from langgraph.types import Command, interrupt

    class S(TypedDict, total=False):
        paused: bool
        pause_snapshot: dict[str, Any]
        restored: list[Any]

    msgs = [
        HumanMessage(content="hi"),
        AIMessage(content="", tool_calls=[{"name": "file_read", "args": {"path": "a"}, "id": "c1"}]),
        ToolMessage(content="ok", tool_call_id="c1", name="file_read"),
    ]

    def execute(state: S) -> dict[str, Any]:
        return {"paused": True, "pause_snapshot": {"messages": msgs, "step_order": 5}}

    def gate(state: S) -> dict[str, Any]:
        interrupt({"kind": "run_pause", "step_order": 5})
        return {"paused": False, "restored": list(state["pause_snapshot"]["messages"])}

    def finish(state: S) -> dict[str, Any]:
        return {}

    g = StateGraph(S)
    g.add_node("execute", execute)
    g.add_node("gate", gate)
    g.add_node("finish", finish)
    g.add_conditional_edges("execute", lambda s: "gate" if s.get("paused") else "finish",
                            {"gate": "gate", "finish": "finish"})
    g.add_edge("gate", "finish")
    g.add_edge("finish", END)
    g.add_edge(START, "execute")

    conn = sqlite3.connect(str(tmp_path / "cp.sqlite"), check_same_thread=False)
    try:
        app = g.compile(checkpointer=SqliteSaver(conn))
        cfg = {"configurable": {"thread_id": "aa18-sqlite"}}
        app.invoke({"paused": False}, cfg)
        out = app.invoke(Command(resume={"kind": "run_resume"}), cfg)
        restored = out.get("restored") or []
        assert [type(m).__name__ for m in restored] == ["HumanMessage", "AIMessage", "ToolMessage"]
        assert restored[1].tool_calls[0]["args"] == {"path": "a"}
        assert restored[2].tool_call_id == "c1"
    finally:
        conn.close()
