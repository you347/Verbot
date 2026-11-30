"""H3-02 真实 checkpoint（LangGraph + MemorySaver）视图与 plan 重挂 E2E。

不调真实 LLM/Java/WS：用真实 compiled graph + checkpointer 产生 interrupt，
只 monkeypatch 事件发射/面包屑/心跳等外部副作用；验证 recovery.checkpoint_view
与 recovery.rehang 对真实 StateSnapshot 的解析和重挂顺序。
"""
from __future__ import annotations

import asyncio
from types import SimpleNamespace
from typing import Any, TypedDict

from langgraph.checkpoint.memory import MemorySaver
from langgraph.graph import END, StateGraph
from langgraph.types import interrupt

from app.core import orchestrator, recovery


class _State(TypedDict, total=False):
    plan_steps: list[dict[str, Any]]
    ask: str
    result: str


def _build_graph() -> Any:
    def await_confirmation(state: _State) -> _State:
        decision = interrupt({
            "plan_steps": [{"step": 1, "description": "读 README"}],
            "plan_hash": "h" * 64,
            "plan_version": 1,
            "ask": "是否确认执行该计划？",
        })
        return {"result": str(decision)}

    graph = StateGraph(_State)
    graph.add_node("await_confirmation", await_confirmation)
    graph.set_entry_point("await_confirmation")
    graph.add_edge("await_confirmation", END)
    return graph.compile(checkpointer=MemorySaver())


def _config(task_id: int) -> dict[str, Any]:
    return {"configurable": {"thread_id": f"task:{task_id}"}}


def test_checkpoint_view_reads_real_interrupt() -> None:
    async def scenario() -> None:
        graph = _build_graph()
        await graph.ainvoke({"plan_steps": []}, config=_config(123))
        view = await recovery.checkpoint_view(
            123, "11111111-1111-4111-8111-111111111111",
            graph=graph, restore_ctx=lambda _task_id: None,
        )
        assert view["interrupts"] == 1
        assert view["state"] == "waiting_input"
        assert view["boundary"] == "waiting_input"
        assert view["unknown_tool"] is False
        assert view["unfinished_non_idempotent_write"] is False

    asyncio.run(scenario())


def test_rehang_real_checkpoint_reemits_plan_without_resume(monkeypatch: Any) -> None:
    async def scenario() -> None:
        graph = _build_graph()
        await graph.ainvoke({"plan_steps": []}, config=_config(321))
        ctx = SimpleNamespace(
            task_id=321, user_id=7, agent_id=3, session_id="sess-real",
            agent_config=SimpleNamespace(name="E2E"), run_id="source-run",
            waiting_clarify=False, waiting_confirmation=False,
        )
        orchestrator._running_tasks[321] = ctx
        emitted: dict[str, Any] = {}

        async def _emit_plan_review(state: Any, steps: Any, **kwargs: Any) -> None:
            emitted["steps"] = steps
            emitted["hash"] = kwargs.get("plan_hash")

        async def _park(ctx_arg: Any, payload: Any) -> None:
            emitted["parked"] = dict(payload)

        async def _remember(ctx_arg: Any) -> None:
            emitted["breadcrumb"] = ctx_arg.run_id

        monkeypatch.setattr(orchestrator, "_emit_plan_review", _emit_plan_review)
        monkeypatch.setattr(orchestrator, "_park_for_plan_confirmation", _park)
        monkeypatch.setattr(orchestrator, "_remember_ctx_breadcrumb", _remember)
        monkeypatch.setattr(orchestrator, "_start_run_heartbeat", lambda _ctx: None)

        result = await recovery.rehang(
            321, "11111111-1111-4111-8111-111111111111",
            "22222222-2222-4222-8222-222222222222",
            "33333333-3333-4333-8333-333333333333",
            recovery.POLICY_WAITING_INPUT_REHANG,
            graph=graph,
        )
        assert result["kind"] == "plan"
        assert result["status"] == "waiting_input"
        assert emitted["steps"][0]["description"] == "读 README"
        assert emitted["hash"] == "h" * 64
        assert emitted["breadcrumb"] == "22222222-2222-4222-8222-222222222222"
        assert ctx.run_id == "22222222-2222-4222-8222-222222222222"

    asyncio.run(scenario())