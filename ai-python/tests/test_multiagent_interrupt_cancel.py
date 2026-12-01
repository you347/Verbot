"""本文件用途
------------
T21 单测：**LangGraph ``interrupt`` 暂停-续跑** 与 **真正中断（取消）**。

覆盖
----
- ``orchestrator._is_confirmation``：``interrupt`` 续跑值的解析（dict / 布尔 / 标量 / 缺省）。
- ``orchestrator.await_confirmation_node``：在**真实 LangGraph 图**中挂起并续跑（确认 / 否认）。
- ``orchestrator._get_task_graph``：共享图单例语义（续跑必须复用同一 checkpointer）。
- ``orchestrator._run_task_graph``：命中 ``__interrupt__`` 时置 ``waiting_confirmation`` 并保留 ctx。
- ``orchestrator.submit_user_input``：用 ``Command(resume=...)`` 续跑；404 / 400 守卫。
- ``orchestrator.stop_task`` / ``stop_agent``：对运行中图协程 ``cancel()`` **真正中断**；
  对已挂起（协程已返回）的 plan 任务直接置状态并释放。

背景（为什么不能照卡片字面实现）
--------------------------------
T21 卡写「用 LangGraph 的 ``cancel`` 机制真正中断图执行」，但实测
**LangGraph 1.2.11 没有 ``cancel`` API**（``langgraph.types`` 只有 ``interrupt`` /
``Command`` / 各类 Policy）。故 ⑥ 落地为**等价实现**：登记 ``asyncio.Task`` 句柄并
``cancel()``，同样是「真正中断」，且不残留半执行状态。

依赖说明
--------
LLM / Java 回调 / Redis 全部 monkeypatch，**不连接任何真实服务**；仅 ``interrupt``
往返用到真实 LangGraph 运行时（内存 checkpointer）。

运行方式
--------
    python -m pytest tests/test_multiagent_interrupt_cancel.py -v
"""

from __future__ import annotations

import asyncio
import sys
from pathlib import Path
from typing import Any, Optional, TypedDict

import pytest


@pytest.fixture(autouse=True)
def _no_external_services(monkeypatch: pytest.MonkeyPatch) -> None:
    """图挂起/续跑会上报语义事件并重建插话缓冲；单测不依赖真实 Java/Redis。"""
    from app.core import steer
    from app.services import semantic_events

    async def _noop(**kwargs: Any) -> bool:
        return True

    async def _ensure_run(task_id: int, **kwargs: Any) -> None:
        return None

    monkeypatch.setattr(semantic_events, "emit", _noop)
    monkeypatch.setattr(steer, "ensure_run", _ensure_run)

AI_PYTHON_DIR = Path(__file__).resolve().parents[1]
if str(AI_PYTHON_DIR) not in sys.path:
    sys.path.insert(0, str(AI_PYTHON_DIR))

from app.core import orchestrator as orch  # noqa: E402
from app.schemas.common import ApiError  # noqa: E402
from app.schemas.internal import AgentConfig  # noqa: E402


def run(coro):
    return asyncio.run(coro)


def _agent_config() -> AgentConfig:
    return AgentConfig(id=1, name="测试Agent", system_prompt="你是一个助手。")


async def _noop_set_status(**kwargs: Any) -> None:
    return None


async def _noop_load_short_term(
    user_id: int,
    agent_id: int,
    workspace_path: str | None = None,
    session_id: str | None = None,
) -> list[dict[str, str]]:
    # 签名须与 _load_short_term_context 一致：短期记忆按 Session（缺省回退工作区）分桶
    return []


def _ctx(task_id: int, *, mode: str = "goal") -> "orch.TaskRunContext":
    return orch.TaskRunContext(
        task_id=task_id,
        agent_id=1,
        user_id=7,
        command_mode=mode,  # type: ignore[arg-type]
        workspace_path="ws",
        input_text="帮我做个计划",
        agent_config=_agent_config(),
    )


@pytest.fixture(autouse=True)
def _isolate(monkeypatch: pytest.MonkeyPatch) -> None:
    """隔离外部依赖：状态写入、短期记忆、协程句柄表。"""
    monkeypatch.setattr("app.core.state.set_agent_status", _noop_set_status)
    monkeypatch.setattr(orch, "_load_short_term_context", _noop_load_short_term)
    orch._task_handles.clear()
    yield
    orch._task_handles.clear()
    orch._running_tasks.pop(880001, None)
    orch._running_tasks.pop(880002, None)
    orch._running_tasks.pop(880003, None)


# ---------------------------------------------------------------------------
# 一、_is_confirmation：interrupt 续跑值解析
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("decision", "expected"),
    [
        (None, True),                                   # 缺省 → 确认（兼容 P1 语义）
        ({"confirmed": True}, True),
        ({"confirmed": False}, False),
        ({}, True),                                     # dict 无 confirmed → 默认确认
        ({"content": "随便说点什么"}, True),
        (True, True),
        (False, False),
        ("确认", True),
        ("", False),                                    # 空串 → 非确认
        (1, True),
        (0, False),
    ],
)
def test_is_confirmation_parsing(decision: Any, expected: bool) -> None:
    assert orch._is_confirmation(decision) is expected


# ---------------------------------------------------------------------------
# 二、await_confirmation_node：在真实图里挂起 + 续跑
# ---------------------------------------------------------------------------


class _MiniState(TypedDict, total=False):
    plan_steps: list[dict[str, Any]]
    plan_confirmed: bool
    out: str


def _build_mini_graph() -> Any:
    """最小图：produce → await_confirmation（复用生产节点）→ consume。"""
    from langgraph.checkpoint.memory import MemorySaver
    from langgraph.graph import END, START, StateGraph

    async def produce(state: _MiniState) -> dict[str, Any]:
        return {"plan_steps": [{"description": "步骤一"}, {"description": "步骤二"}]}

    async def consume(state: _MiniState) -> dict[str, Any]:
        return {"out": f"confirmed={state.get('plan_confirmed')}"}

    g = StateGraph(_MiniState)
    g.add_node("produce", produce)
    g.add_node("await_confirmation", orch.await_confirmation_node)
    g.add_node("consume", consume)
    g.add_edge(START, "produce")
    g.add_edge("produce", "await_confirmation")
    g.add_edge("await_confirmation", "consume")
    g.add_edge("consume", END)
    return g.compile(checkpointer=MemorySaver())


def test_await_confirmation_interrupts_and_resumes_confirmed() -> None:
    """图在 await_confirmation 处挂起；``Command(resume={'confirmed': True})`` 续跑通过。"""
    from langgraph.types import Command

    graph = _build_mini_graph()
    cfg = {"configurable": {"thread_id": "t-confirm"}}

    first = run(graph.ainvoke({}, config=cfg))
    assert "__interrupt__" in first, "图应挂起在 interrupt"
    payload = first["__interrupt__"][0].value
    assert payload["plan_steps"] == [{"description": "步骤一"}, {"description": "步骤二"}]
    assert "是否确认" in payload["ask"]

    resumed = run(graph.ainvoke(Command(resume={"confirmed": True}), config=cfg))
    assert resumed["plan_confirmed"] is True
    assert resumed["out"] == "confirmed=True"


def test_await_confirmation_resume_rejected() -> None:
    """``confirmed=False`` 时节点写入 plan_confirmed=False（图仍续跑，拒绝语义由上层裁决）。"""
    from langgraph.types import Command

    graph = _build_mini_graph()
    cfg = {"configurable": {"thread_id": "t-reject"}}
    run(graph.ainvoke({}, config=cfg))
    resumed = run(graph.ainvoke(Command(resume={"confirmed": False}), config=cfg))
    assert resumed["plan_confirmed"] is False


def test_await_confirmation_resume_with_scalar() -> None:
    """续跑值也可为标量（非 dict）。"""
    from langgraph.types import Command

    graph = _build_mini_graph()
    cfg = {"configurable": {"thread_id": "t-scalar"}}
    run(graph.ainvoke({}, config=cfg))
    resumed = run(graph.ainvoke(Command(resume="确认"), config=cfg))
    assert resumed["plan_confirmed"] is True


# ---------------------------------------------------------------------------
# 三、共享图单例（续跑正确性的前提）
# ---------------------------------------------------------------------------


def test_get_task_graph_is_singleton() -> None:
    """``_get_task_graph`` 复用同一实例（interrupt 续跑要求 checkpointer 一致）。"""
    g1 = orch._get_task_graph()
    g2 = orch._get_task_graph()
    assert g1 is g2


def test_reset_task_graph_rebuilds() -> None:
    """``_reset_task_graph`` 后重建为新实例（测试隔离用）。"""
    g1 = orch._get_task_graph()
    orch._reset_task_graph()
    g2 = orch._get_task_graph()
    assert g1 is not g2


def test_task_graph_has_await_confirmation_node() -> None:
    """plan 链路必须含 await_confirmation，且 plan → await_confirmation → execute 成链。"""
    nodes = set(orch._get_task_graph().get_graph().nodes)
    assert "await_confirmation" in nodes
    assert {"plan", "await_confirmation", "execute", "persist", "notify"} <= nodes


def test_resume_on_fresh_graph_silently_restarts() -> None:
    """**固化认知**：用新建图（新 checkpointer）resume 不会报错，而是**静默重跑到 interrupt**。

    这正是必须共享图单例的原因；若哪天 LangGraph 改成报错，本用例会失败并提醒更新文档。
    """
    from langgraph.types import Command

    g_a = _build_mini_graph()
    cfg = {"configurable": {"thread_id": "t-fresh"}}
    run(g_a.ainvoke({}, config=cfg))          # g_a 上挂起

    g_b = _build_mini_graph()                  # 全新 checkpointer，无该 thread 的 checkpoint
    again = run(g_b.ainvoke(Command(resume={"confirmed": True}), config=cfg))
    assert "__interrupt__" in again, "新图上 resume 应再次命中 interrupt（而非完成）"
    assert "out" not in again, "新图不应产生 consume 结果"


# ---------------------------------------------------------------------------
# 四、_run_task_graph：命中 interrupt 的挂起语义
# ---------------------------------------------------------------------------


def test_run_task_graph_marks_waiting_on_interrupt(monkeypatch: pytest.MonkeyPatch) -> None:
    """图返回 ``__interrupt__`` → 置 waiting_confirmation + 带回计划 + **保留 ctx**。"""

    class _InterruptGraph:
        async def ainvoke(self, state: dict[str, Any], config: Any = None) -> dict[str, Any]:
            return {"__interrupt__": [object()], "plan_steps": [{"description": "p1"}]}

    monkeypatch.setattr(orch, "_get_task_graph", lambda: _InterruptGraph())
    ctx = _ctx(880001, mode="plan")
    orch._running_tasks[880001] = ctx

    run(orch._run_task_graph(ctx))

    assert ctx.waiting_confirmation is True
    assert ctx.confirmed_plan_steps == [{"description": "p1"}]
    assert orch.get_run_context(880001) is ctx, "挂起期间必须保留 ctx 供续跑"
    assert 880001 not in orch._task_handles


# ---------------------------------------------------------------------------
# 五、submit_user_input：Command(resume=...) 续跑
# ---------------------------------------------------------------------------


def test_submit_user_input_resumes_graph(monkeypatch: pytest.MonkeyPatch) -> None:
    """确认后调度续跑：以 ``Command(resume=...)`` 为输入，续跑完成后释放 ctx 并回写输出。"""
    from langgraph.types import Command

    captured: dict[str, Any] = {}

    class _ResumeGraph:
        async def ainvoke(self, state: Any, config: Any = None) -> dict[str, Any]:
            captured["input"] = state
            captured["config"] = config
            return {"final_output": "续跑完成"}

    monkeypatch.setattr(orch, "_get_task_graph", lambda: _ResumeGraph())
    ctx = _ctx(880001, mode="plan")
    ctx.waiting_confirmation = True
    orch._running_tasks[880001] = ctx

    async def _main() -> dict[str, Any]:
        out = await orch.submit_user_input(task_id=880001, content="确认", input_type="text")
        handle = orch._task_handles.get(880001)
        if handle is not None:
            await handle
        return out

    out = run(_main())

    assert out == {"task_id": 880001, "status": "confirmed", "next": "execute"}
    assert isinstance(captured["input"], Command), "续跑输入必须是 Command(resume=...)"
    assert captured["config"]["configurable"]["thread_id"] == "task:880001"  # R-07 任务级 thread
    assert ctx.final_output == "续跑完成"
    assert ctx.waiting_confirmation is False
    assert orch.get_run_context(880001) is None, "续跑结束必须释放 ctx"


def test_submit_user_input_404_when_unknown_task() -> None:
    with pytest.raises(ApiError) as ei:
        run(orch.submit_user_input(task_id=999999, content="确认", input_type="text"))
    assert ei.value.http_status == 404


def test_submit_user_input_400_when_not_waiting() -> None:
    """不在 waiting_confirmation 的任务不接受用户输入（避免误续跑）。"""
    ctx = _ctx(880002, mode="plan")
    ctx.waiting_confirmation = False
    orch._running_tasks[880002] = ctx

    with pytest.raises(ApiError) as ei:
        run(orch.submit_user_input(task_id=880002, content="确认", input_type="text"))
    assert ei.value.http_status == 400


# ---------------------------------------------------------------------------
# 六、stop_task / stop_agent：真正中断
# ---------------------------------------------------------------------------


def test_stop_task_cancels_running_graph(monkeypatch: pytest.MonkeyPatch) -> None:
    """运行中的图协程被 ``cancel()`` 真正中断：ctx.cancelled=True、上下文释放、协程结束。"""
    started = asyncio.Event()

    class _SlowGraph:
        async def ainvoke(self, state: dict[str, Any], config: Any = None) -> dict[str, Any]:
            started.set()
            await asyncio.sleep(60)      # 永不自然完成
            return {}

    monkeypatch.setattr(orch, "_get_task_graph", lambda: _SlowGraph())
    ctx = _ctx(880001)

    async def _main() -> bool:
        orch._running_tasks[880001] = ctx
        handle = asyncio.create_task(orch._run_task_graph(ctx))
        orch._task_handles[880001] = handle
        await started.wait()

        res = await orch.stop_task(880001)
        assert res == {"task_id": 880001, "status": "stopped"}

        cancelled = False
        try:
            await handle
        except asyncio.CancelledError:
            cancelled = True
        return cancelled

    assert run(_main()) is True, "图协程应被真正取消"
    assert ctx.cancelled is True
    assert orch.get_run_context(880001) is None
    assert 880001 not in orch._task_handles


def test_stop_task_releases_interrupted_plan_task(monkeypatch: pytest.MonkeyPatch) -> None:
    """plan 任务挂起在 interrupt 时**协程早已返回**（无句柄可取消）→ 直接置状态并释放。"""

    class _InterruptGraph:
        async def ainvoke(self, state: dict[str, Any], config: Any = None) -> dict[str, Any]:
            return {"__interrupt__": [object()], "plan_steps": []}

    monkeypatch.setattr(orch, "_get_task_graph", lambda: _InterruptGraph())
    ctx = _ctx(880002, mode="plan")
    orch._running_tasks[880002] = ctx
    run(orch._run_task_graph(ctx))
    assert ctx.waiting_confirmation is True
    assert 880002 not in orch._task_handles, "挂起后不应残留协程句柄"

    res = run(orch.stop_task(880002))

    assert res == {"task_id": 880002, "status": "stopped"}
    assert orch.get_run_context(880002) is None


def test_stop_task_404_when_unknown() -> None:
    with pytest.raises(ApiError) as ei:
        run(orch.stop_task(999999))
    assert ei.value.http_status == 404


def test_stop_agent_cancels_all_running_tasks(monkeypatch: pytest.MonkeyPatch) -> None:
    """停止 Agent：其名下所有运行中任务都被中断并释放。"""
    started = asyncio.Event()

    class _SlowGraph:
        async def ainvoke(self, state: dict[str, Any], config: Any = None) -> dict[str, Any]:
            started.set()
            await asyncio.sleep(60)
            return {}

    monkeypatch.setattr(orch, "_get_task_graph", lambda: _SlowGraph())
    monkeypatch.setattr("app.core.comm.hub.get_workspace_registry", _FakeWorkspaceRegistry)
    monkeypatch.setattr("app.core.state.clear_agent_status", _noop_clear_status)

    ctx_a = _ctx(880001)
    ctx_b = _ctx(880002)

    async def _main() -> tuple[bool, bool]:
        orch._running_tasks[880001] = ctx_a
        orch._running_tasks[880002] = ctx_b
        h_a = asyncio.create_task(orch._run_task_graph(ctx_a))
        orch._task_handles[880001] = h_a
        await started.wait()
        h_b = asyncio.create_task(orch._run_task_graph(ctx_b))
        orch._task_handles[880002] = h_b
        await asyncio.sleep(0)

        res = await orch.stop_agent(1)
        assert res["stopped_tasks"] == 2

        out = []
        for h in (h_a, h_b):
            try:
                await h
                out.append(False)
            except asyncio.CancelledError:
                out.append(True)
        return out[0], out[1]

    a_ok, b_ok = run(_main())
    assert a_ok and b_ok
    assert ctx_a.cancelled is True and ctx_b.cancelled is True
    assert orch.get_run_context(880001) is None and orch.get_run_context(880002) is None


async def _noop_clear_status(user_id: int, agent_id: int) -> None:
    return None


class _FakeWorkspaceRegistry:
    """替身：仅需 register/unregister（停止 Agent 时移除工作区登记）。"""

    def unregister(self, *, agent_id: int) -> None:
        return None

    def register(self, *, agent_id: int, workspace_id: Optional[int]) -> None:
        return None


# ---------------------------------------------------------------------------
# 七、回归守卫：_running_tasks 语义未被破坏
# ---------------------------------------------------------------------------


def test_running_tasks_released_for_goal_mode(monkeypatch: pytest.MonkeyPatch) -> None:
    """goal 模式正常跑完：ctx 必须释放（不得因引入 interrupt 而滞留）。"""

    class _OkGraph:
        async def ainvoke(self, state: dict[str, Any], config: Any = None) -> dict[str, Any]:
            return {"final_output": "done"}

    monkeypatch.setattr(orch, "_get_task_graph", lambda: _OkGraph())
    ctx = _ctx(880003)
    orch._running_tasks[880003] = ctx

    run(orch._run_task_graph(ctx))

    assert ctx.final_output == "done"
    assert ctx.waiting_confirmation is False
    assert orch.get_run_context(880003) is None


# ---------------------------------------------------------------------------
# 八、端到端：**真实图**（真 interrupt + 真 checkpointer）走完 plan 确认全流程
# ---------------------------------------------------------------------------


class _FakeIntent:
    command_mode = "plan"
    intent = "file_operation"
    confidence = 0.9
    suggested_skills: tuple[str, ...] = ()
    requires_plan_review = True


class _FakeJava:
    async def report_conversation(self, payload: Any) -> dict[str, Any]:
        return {}

    async def report_task_status(self, task_id: int, **kwargs: Any) -> dict[str, Any]:
        return {}

    async def report_task_step(self, task_id: int, **kwargs: Any) -> dict[str, Any]:
        return {}

    async def report_output(self, payload: Any) -> dict[str, Any]:
        return {}


def _patch_graph_io(monkeypatch: pytest.MonkeyPatch) -> None:
    """把真实图链路里的 LLM / WS / Java 依赖替换掉，但**保留真实 LangGraph 运行时**。"""

    async def _fake_classify(text: str, *, agent_config: Any, explicit_command_mode: Any):
        return _FakeIntent()

    async def _fake_plan(
        agent_config: Any,
        input_text: str,
        workspace_path: str = "",
        **kwargs: Any,
    ) -> list[dict[str, Any]]:
        # 签名须与 app.core.orchestrator._generate_plan_steps 保持一致：
        # workspace_path 之外还新增了 task_id / user_id（用于用量回调），用 **kwargs 兜住
        return [{"description": "读取文件", "tool": "file_read"}]

    async def _fake_reply(agent_config: Any, history: Any, **kwargs: Any) -> str:
        return "已按计划完成"

    monkeypatch.setattr("app.core.intent.classify", _fake_classify)
    monkeypatch.setattr(orch, "_generate_plan_steps", _fake_plan)
    monkeypatch.setattr(orch, "_call_llm_for_reply", _fake_reply)
    monkeypatch.setattr(
        "app.services.java_callback.get_java_callback_client", lambda: _FakeJava()
    )
    for name in (
        "_emit_task_progress",
        "_emit_conversation_message",
        "_emit_plan_review",
        "_emit_notification",
        "_emit_tts_request",
    ):
        monkeypatch.setattr(orch, name, _noop_emit)


async def _noop_emit(*args: Any, **kwargs: Any) -> None:
    return None


def test_plan_flow_end_to_end_on_real_graph(monkeypatch: pytest.MonkeyPatch) -> None:
    """plan 模式全链路（**真实图**）：

    ``_run_task_graph`` 跑到 ``await_confirmation`` 挂起 → 返回 ``__interrupt__`` 且保留 ctx
    → ``submit_user_input`` 用 ``Command(resume=...)`` 在同一 thread 续跑 → 走完
    ``execute → persist → notify`` → 回写 final_output 并释放 ctx。
    """
    _patch_graph_io(monkeypatch)
    tid = 880003
    ctx = _ctx(tid, mode="plan")
    orch._running_tasks[tid] = ctx

    async def _main() -> None:
        # 第一阶段：跑到 interrupt 挂起
        await orch._run_task_graph(ctx)
        assert ctx.waiting_confirmation is True, "应在 await_confirmation 处挂起"
        assert orch.get_run_context(tid) is ctx, "挂起期间必须保留 ctx"
        assert ctx.confirmed_plan_steps == [{"description": "读取文件", "tool": "file_read"}]

        # 第二阶段：用户确认 → 续跑
        out = await orch.submit_user_input(task_id=tid, content="确认", input_type="text")
        assert out["status"] == "confirmed"
        handle = orch._task_handles.get(tid)
        if handle is not None:
            await handle

    run(_main())

    # R-02：fake 回复未调用任何工具 → 计划步如实标记 skipped，并在最终回复说明。
    assert ctx.final_output.startswith("已按计划完成"), "续跑应走完 execute 并回写输出"
    assert "未执行（计划中跳过 1 步" in ctx.final_output
    assert ctx.waiting_confirmation is False
    assert orch.get_run_context(tid) is None, "续跑结束必须释放 ctx"
    assert tid not in orch._task_handles
