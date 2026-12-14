"""R-02P：计划决策契约（hash/version、approve/reject/edit/revise、幂等、对账、WS）。

覆盖
----
- canonical 计划 JSON 与 SHA-256 跨语言向量（中文/缺 tool/空格/顺序）；
- ``plan_node`` 生成后 hash/version 同源 +1，revise 重规划广播 ``plan_updated``；
- ``await_confirmation_node`` 四态决策（approve/reject/edit/revise）+ revise 上限；
- 条件边：approve/edit → execute、reject → plan_rejected、revise → plan、waiting → 自挂起；
- ``/plan-decision`` 幂等（``task_id+expected_plan_hash+decision`` 10 分钟内一次）；
- ``/input`` 不再默认确认：显式确认词 approve，自由文本转 revise（最多 1 次）；
- 执行对账：tool → done/failed、未匹配 → extra、剩余 → skipped、failed 闸不得 done；
- ``plan_updated`` 事件载荷（WS 契约 §5.11）。

不调真实 LLM/Redis/Java/WS：全部使用进程内替身。
"""

from __future__ import annotations

import asyncio
from typing import Any, Optional

import pytest
from pydantic import ValidationError

from app.core import orchestrator as orch
from app.core import state as state_module
from app.schemas.internal import AgentConfig, TaskPlanDecisionRequest
from app.schemas.ws_events import build_plan_updated


def run(coro: Any) -> Any:
    return asyncio.run(coro)


# ---------------------------------------------------------------------------
# 替身
# ---------------------------------------------------------------------------


class _FakeRedis:
    """只覆盖计划决策幂等用到的 get/set(nx,ex)/delete。"""

    def __init__(self) -> None:
        self.store: dict[str, str] = {}

    async def get(self, key: str) -> Optional[str]:
        return self.store.get(key)

    async def set(
        self, key: str, value: str, *, nx: bool = False, ex: Optional[int] = None
    ) -> Any:
        if nx and key in self.store:
            return None
        self.store[key] = value
        return True

    async def delete(self, key: str) -> int:
        return 1 if self.store.pop(key, None) is not None else 0

    async def setex(self, key: str, ttl: int, value: str) -> bool:
        self.store[key] = value
        return True


class _FakeConnectionManager:
    def __init__(self) -> None:
        self.sent: list[tuple[int, dict[str, Any]]] = []

    async def send_to_user(self, user_id: int, event: Any) -> int:
        self.sent.append((user_id, event))
        return 0

    def events_of(self, message_type: str) -> list[dict[str, Any]]:
        return [event for _uid, event in self.sent if event.get("type") == message_type]


def _ctx(
    task_id: int,
    *,
    waiting: bool = True,
    plan_steps: Optional[list[dict[str, Any]]] = None,
    plan_version: int = 1,
    plan_revision: int = 0,
) -> orch.TaskRunContext:
    steps = plan_steps if plan_steps is not None else [
        {"order": 1, "description": "读取 test.txt", "tool": "file_read"},
    ]
    ctx = orch.TaskRunContext(
        task_id=task_id,
        agent_id=1,
        user_id=7,
        command_mode="plan",  # type: ignore[arg-type]
        workspace_path="ws",
        input_text="原始请求",
        agent_config=AgentConfig(id=1, name="测试Agent"),
        session_id=f"sess-{task_id}",
        run_id=f"run-{task_id}",
        waiting_confirmation=waiting,
    )
    ctx.confirmed_plan_steps = list(steps)
    ctx.plan_hash = orch.compute_plan_hash(steps) if steps else None
    ctx.plan_version = plan_version
    ctx.plan_revision = plan_revision
    return ctx


@pytest.fixture(autouse=True)
def _fake_redis(monkeypatch: pytest.MonkeyPatch) -> _FakeRedis:
    fake = _FakeRedis()
    monkeypatch.setattr(state_module, "get_redis", lambda: fake)
    orch._PLAN_DECISION_MEMORY.clear()
    return fake


@pytest.fixture(autouse=True)
def _clean_plan_state() -> None:
    yield
    orch._PLAN_DECISION_MEMORY.clear()


def _patch_resume(monkeypatch: pytest.MonkeyPatch) -> list[Any]:
    recorded: list[Any] = []

    async def _fake_resume(ctx: Any, *, decision: Any = None) -> None:
        recorded.append(decision)

    monkeypatch.setattr(orch, "_resume_task_graph", _fake_resume)
    return recorded


async def _await_resume(task_id: int) -> None:
    handle = orch._task_handles.pop(task_id, None)
    if handle is not None:
        await handle


async def _submit_and_wait(task_id: int, **kwargs: Any) -> dict[str, Any]:
    """在同一事件循环里提交决策并等待后台续跑（create_task 不能跨 loop 再 await）。"""
    result = await orch.submit_plan_decision(task_id=task_id, **kwargs)
    await _await_resume(task_id)
    return result


async def _input_and_wait(task_id: int, *, content: str, input_type: str = "text") -> dict[str, Any]:
    result = await orch.submit_user_input(
        task_id=task_id, content=content, input_type=input_type  # type: ignore[arg-type]
    )
    await _await_resume(task_id)
    return result


# ---------------------------------------------------------------------------
# 一、canonical hash 向量（与 Java PlanHashSupport 复核）
# ---------------------------------------------------------------------------


def test_hash_vector_chinese_trim_and_missing_tool() -> None:
    steps = [
        {"order": 99, "description": "  读取 报告.pdf  ", "tool": " file_read "},
        {"description": "汇总要点", "tool": None},
    ]
    canonical = orch.canonicalize_plan_steps(steps)
    assert canonical == [
        {"order": 1, "description": "读取 报告.pdf", "tool": "file_read"},
        {"order": 2, "description": "汇总要点", "tool": "none"},
    ]
    assert orch.plan_steps_canonical_json(steps) == (
        '[{"order":1,"description":"读取 报告.pdf","tool":"file_read"},'
        '{"order":2,"description":"汇总要点","tool":"none"}]'
    )
    # 与 Java Jackson 紧凑序列化（不转义非 ASCII）逐字节一致的向量。
    assert (
        orch.compute_plan_hash(steps)
        == "5fb7f5368ee3897f436908c1e7ec6f1060f140753bde7b45e97eaa727dc95195"
    )


def test_hash_vector_reorders_steps() -> None:
    steps = [
        {"order": 2, "description": "B", "tool": "none"},
        {"description": "A"},
    ]
    assert orch.plan_steps_canonical_json(steps) == (
        '[{"order":1,"description":"B","tool":"none"},'
        '{"order":2,"description":"A","tool":"none"}]'
    )
    assert (
        orch.compute_plan_hash(steps)
        == "8ce7ad8c077146fd40bf2600f010c99aed1aa0d01cb1c26141d580f8ca5af520"
    )


def test_hash_vector_contract_example() -> None:
    steps = [
        {"order": 1, "description": "只读搜索 Desktop 目录下的 PDF", "tool": "file_search"},
        {"order": 2, "description": "读取每个 PDF 的内容", "tool": "file_read"},
    ]
    assert (
        orch.compute_plan_hash(steps)
        == "70137d6d11f8b967ce54bf7d9065d66d8a05cf41f66c36eeeb0046d9b2b2e193"
    )


def test_canonical_rejects_empty_and_overlong_description() -> None:
    with pytest.raises(ValueError):
        orch.canonicalize_plan_steps([])
    with pytest.raises(ValueError):
        orch.canonicalize_plan_steps([{"description": "   "}])
    with pytest.raises(ValueError):
        orch.canonicalize_plan_steps([{"description": "x" * 501}])


# ---------------------------------------------------------------------------
# 二、plan_node：hash/version 同源 +1；revise 广播 plan_updated
# ---------------------------------------------------------------------------


def _plan_state(**overrides: Any) -> dict[str, Any]:
    state: dict[str, Any] = {
        "task_id": 5001,
        "agent_id": 1,
        "user_id": 7,
        "command_mode": "plan",
        "agent_config": AgentConfig(id=1, name="测试Agent"),
        "input_text": "读取 test.txt",
        "workspace_path": "ws",
        "plan_steps": [],
    }
    state.update(overrides)
    return state


def _patch_plan_io(monkeypatch: pytest.MonkeyPatch) -> dict[str, list[Any]]:
    calls: dict[str, list[Any]] = {"review": [], "updated": [], "report": [], "status": []}

    async def _fake_progress(*args: Any, **kwargs: Any) -> None:
        return None

    async def _noop_status(*args: Any, **kwargs: Any) -> None:
        calls["status"].append(kwargs)

    async def _fake_review(state: Any, steps: Any, **kwargs: Any) -> None:
        calls["review"].append({"steps": steps, **kwargs})

    async def _fake_updated(state: Any, steps: Any, **kwargs: Any) -> None:
        calls["updated"].append({"steps": steps, **kwargs})

    async def _fake_report(*, task_id: int, plan_steps: Any, plan_hash: Any = None) -> None:
        calls["report"].append({"task_id": task_id, "steps": plan_steps, "hash": plan_hash})

    monkeypatch.setattr(orch, "_emit_task_progress", _fake_progress)
    monkeypatch.setattr(orch, "_emit_plan_review", _fake_review)
    monkeypatch.setattr(orch, "_emit_plan_updated", _fake_updated)
    monkeypatch.setattr(orch, "_report_task_plan", _fake_report)
    monkeypatch.setattr("app.core.state.set_agent_status", _noop_status)
    return calls


def test_plan_node_computes_hash_and_version(monkeypatch: pytest.MonkeyPatch) -> None:
    calls = _patch_plan_io(monkeypatch)

    async def _fake_plan(*args: Any, **kwargs: Any) -> list[dict[str, Any]]:
        return [{"description": "读取 test.txt", "tool": "file_read"}]

    monkeypatch.setattr(orch, "_generate_plan_steps", _fake_plan)

    out = run(orch.plan_node(_plan_state(command_mode="goal", plan_version=0)))
    expected_hash = orch.compute_plan_hash(
        [{"description": "读取 test.txt", "tool": "file_read"}]
    )
    assert out["plan_version"] == 1
    assert out["plan_hash"] == expected_hash
    assert calls["report"][0]["hash"] == expected_hash, "report_task_plan 必须带同一 hash"
    assert calls["review"][0]["plan_hash"] == expected_hash
    assert calls["review"][0]["plan_version"] == 1
    assert not calls["updated"]


def test_plan_node_revise_bumps_version_and_emits_plan_updated(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    calls = _patch_plan_io(monkeypatch)
    captured: dict[str, Any] = {}

    async def _fake_plan(*args: Any, **kwargs: Any) -> list[dict[str, Any]]:
        captured["instruction"] = kwargs.get("instruction")
        return [{"description": "只读读取 test.txt", "tool": "file_read"}]

    monkeypatch.setattr(orch, "_generate_plan_steps", _fake_plan)

    out = run(
        orch.plan_node(
            _plan_state(
                command_mode="goal",
                plan_version=1,
                plan_revision=1,
                plan_instruction="改成只读",
            )
        )
    )
    assert captured["instruction"] == "改成只读", "revise 指令必须进入规划提示词"
    assert out["plan_version"] == 2, "version 必须同源 +1"
    assert calls["updated"], "revise 重规划后应广播 plan_updated"
    assert calls["updated"][0]["plan_version"] == 2
    assert calls["updated"][0]["instruction"] == "改成只读"
    assert not calls["review"]


def test_plan_node_plan_mode_skips_plan_card(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Plan 模式：不展示计划卡（用户不需要），但计划仍落库，且不进入等待确认。"""
    calls = _patch_plan_io(monkeypatch)

    async def _fake_plan(*args: Any, **kwargs: Any) -> list[dict[str, Any]]:
        return [{"description": "向用户提问其年龄", "tool": "ask_user"}]

    monkeypatch.setattr(orch, "_generate_plan_steps", _fake_plan)

    out = run(orch.plan_node(_plan_state(plan_version=0, command_mode="plan")))

    assert calls["report"], "计划仍要落库（刷新后可追溯）"
    assert not calls["review"], "Plan 模式不应展示计划卡"
    assert not calls["updated"]
    assert not calls["status"], "Plan 模式不进入 waiting_input（不做计划确认）"
    assert out["plan_version"] == 1


def test_plan_node_plan_mode_never_shows_plan_card(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """计划里出现写步骤也只是计划内容；不展示计划卡，写操作由执行期门禁拦截。"""
    calls = _patch_plan_io(monkeypatch)

    async def _fake_plan(*args: Any, **kwargs: Any) -> list[dict[str, Any]]:
        return [
            {"description": "向用户提问其年龄", "tool": "ask_user"},
            {"description": "写入结果", "tool": "file_write"},
        ]

    monkeypatch.setattr(orch, "_generate_plan_steps", _fake_plan)

    run(orch.plan_node(_plan_state(plan_version=0, command_mode="plan")))

    assert not calls["review"]
    assert not calls["status"]


# ---------------------------------------------------------------------------
# 三、await_confirmation_node：approve / reject / edit / revise
# ---------------------------------------------------------------------------


def _patch_interrupt(
    monkeypatch: pytest.MonkeyPatch, decision: Any
) -> dict[str, Any]:
    captured: dict[str, Any] = {}

    def _fake_interrupt(payload: dict[str, Any]) -> Any:
        captured["payload"] = payload
        return decision

    monkeypatch.setattr("langgraph.types.interrupt", _fake_interrupt)
    return captured


def _confirm_state(**overrides: Any) -> dict[str, Any]:
    steps = [
        {"order": 1, "description": "读取 test.txt", "tool": "file_read"},
        {"order": 2, "description": "汇总内容", "tool": "none"},
    ]
    state: dict[str, Any] = {
        "task_id": 5002,
        "agent_id": 1,
        "user_id": 7,
        "plan_steps": steps,
        "plan_hash": orch.compute_plan_hash(steps),
        "plan_version": 1,
        "plan_revision": 0,
    }
    state.update(overrides)
    return state


def test_await_confirmation_payload_carries_hash(monkeypatch: pytest.MonkeyPatch) -> None:
    captured = _patch_interrupt(monkeypatch, {"decision": "approve"})
    out = run(orch.await_confirmation_node(_confirm_state()))
    assert captured["payload"]["plan_hash"] == orch.compute_plan_hash(
        captured["payload"]["plan_steps"]
    )
    assert captured["payload"]["plan_version"] == 1
    assert captured["payload"]["plan_revision"] == 0
    assert out["plan_decision"] == "approve"
    assert out["plan_confirmed"] is True


def test_await_confirmation_plan_mode_skips_interrupt(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Plan 模式：确认节点直接 approve，不进入 interrupt（没有计划确认）。"""
    import langgraph.types as ltypes

    def _boom(payload: Any) -> Any:
        raise AssertionError("Plan 模式不应触发计划确认 interrupt")

    monkeypatch.setattr(ltypes, "interrupt", _boom)
    out = run(
        orch.await_confirmation_node(
            _confirm_state(
                command_mode="plan",
                plan_steps=[
                    {"order": 1, "description": "向用户提问其年龄", "tool": "ask_user"}
                ],
            )
        )
    )
    assert out["plan_decision"] == "approve"
    assert out["plan_confirmed"] is True
    assert orch._route_after_confirmation(out) == "execute"


def test_await_confirmation_reject(monkeypatch: pytest.MonkeyPatch) -> None:
    _patch_interrupt(monkeypatch, {"decision": "reject", "instruction": "不想执行"})
    out = run(orch.await_confirmation_node(_confirm_state()))
    assert out["plan_decision"] == "reject"
    assert out["plan_confirmed"] is False
    assert out["plan_instruction"] == "不想执行"
    assert orch._route_after_confirmation(out) == "plan_rejected"


def test_await_confirmation_edit_updates_state_and_emits_updated(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    calls: list[dict[str, Any]] = []

    async def _fake_updated(state: Any, steps: Any, **kwargs: Any) -> None:
        calls.append({"steps": steps, **kwargs})

    monkeypatch.setattr(orch, "_emit_plan_updated", _fake_updated)
    _patch_interrupt(
        monkeypatch,
        {
            "decision": "edit",
            "plan_steps": [{"description": "只读读取 test.txt", "tool": "file_read"}],
            "instruction": "改成只读",
        },
    )
    out = run(orch.await_confirmation_node(_confirm_state()))
    assert out["plan_decision"] == "edit"
    assert out["plan_confirmed"] is True, "edit 等价先改后批，继续执行"
    assert out["plan_steps"] == [
        {"order": 1, "description": "只读读取 test.txt", "tool": "file_read"}
    ]
    assert out["plan_version"] == 2
    assert out["plan_hash"] == orch.compute_plan_hash(out["plan_steps"])
    assert calls and calls[0]["plan_version"] == 2
    assert orch._route_after_confirmation(out) == "execute"


def test_await_confirmation_revise_then_limit(monkeypatch: pytest.MonkeyPatch) -> None:
    _patch_interrupt(monkeypatch, {"decision": "revise", "instruction": "改成只读"})
    out = run(orch.await_confirmation_node(_confirm_state()))
    assert out["plan_decision"] == "revise"
    assert out["plan_revision"] == 1
    assert out["plan_instruction"] == "改成只读"
    assert orch._route_after_confirmation(out) == "plan"

    # 第二次 revise：超限 → 保持 waiting（自挂起），不回到 plan。
    _patch_interrupt(monkeypatch, {"decision": "revise", "instruction": "再改一次"})
    second = run(orch.await_confirmation_node(_confirm_state(plan_revision=1)))
    assert second["plan_decision"] == "waiting"
    assert "上限" in second["plan_waiting_notice"]
    assert orch._route_after_confirmation(second) == "await_confirmation"


def test_await_confirmation_edit_without_steps_stays_waiting(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _patch_interrupt(monkeypatch, {"decision": "edit"})
    out = run(orch.await_confirmation_node(_confirm_state()))
    assert out["plan_decision"] == "waiting"
    assert "未提供修改后的计划步骤" in out["plan_waiting_notice"]


def test_route_matrix() -> None:
    assert orch._route_after_confirmation({"plan_decision": "approve"}) == "execute"
    assert orch._route_after_confirmation({"plan_decision": "edit"}) == "execute"
    assert orch._route_after_confirmation({"plan_decision": "reject"}) == "plan_rejected"
    assert orch._route_after_confirmation({"plan_decision": "revise"}) == "plan"
    assert orch._route_after_confirmation({"plan_decision": "waiting"}) == "await_confirmation"


def test_worker_graph_has_plan_decision_edges() -> None:
    graph = orch.build_worker_graph(thread_namespace="t")
    view = graph.get_graph()
    assert "plan_rejected" in set(view.nodes)
    edges = {(edge.source, edge.target) for edge in view.edges}
    assert ("await_confirmation", "execute") in edges
    assert ("await_confirmation", "plan_rejected") in edges
    assert ("await_confirmation", "plan") in edges
    assert ("await_confirmation", "await_confirmation") in edges
    assert ("plan_rejected", "__end__") in edges


# 2026-12-13：Plan 模式不再有「计划确认/拒绝」链路（只读计划 + 提问），
# 原 reject e2e 用例删除；plan_rejected_node / 条件边仍保留给历史 checkpoint。


# ---------------------------------------------------------------------------
# 四、/plan-decision：approve / edit / reject / revise + 幂等
# ---------------------------------------------------------------------------


def _submit(task_id: int, **kwargs: Any) -> dict[str, Any]:
    return run(orch.submit_plan_decision(task_id=task_id, **kwargs))


def test_plan_decision_approve_resumes_once(monkeypatch: pytest.MonkeyPatch) -> None:
    recorded = _patch_resume(monkeypatch)
    ctx = _ctx(6001)
    orch._running_tasks[6001] = ctx
    try:
        result = run(
            _submit_and_wait(
                6001,
                decision="approve",
                expected_plan_hash=ctx.plan_hash,
                session_id=ctx.session_id,
            )
        )
    finally:
        orch._running_tasks.pop(6001, None)

    assert result["status"] == "executing"
    assert result["plan_version"] == 1
    assert result["plan_hash"] == ctx.plan_hash
    assert recorded == [
        {
            "decision": "approve",
            "content": "",
            "input_type": "text",
            "expected_plan_hash": ctx.plan_hash,
        }
    ]


def test_plan_decision_edit_bumps_version(monkeypatch: pytest.MonkeyPatch) -> None:
    recorded = _patch_resume(monkeypatch)
    ctx = _ctx(6002)
    orch._running_tasks[6002] = ctx
    new_steps = [{"description": "只读读取", "tool": "file_read"}]
    try:
        result = run(
            _submit_and_wait(
                6002,
                decision="edit",
                plan_steps=new_steps,
                expected_plan_hash=ctx.plan_hash,
                session_id=ctx.session_id,
            )
        )
    finally:
        orch._running_tasks.pop(6002, None)

    assert result["status"] == "executing"
    assert result["plan_version"] == 2
    assert result["plan_hash"] == orch.compute_plan_hash(new_steps)
    assert recorded[0]["decision"] == "edit"
    assert recorded[0]["plan_steps"] == new_steps


def test_plan_decision_reject_does_not_stop(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    recorded = _patch_resume(monkeypatch)

    async def _stop_forbidden(*args: Any, **kwargs: Any) -> None:
        raise AssertionError("reject 不得调用 stop_task")

    monkeypatch.setattr(orch, "stop_task", _stop_forbidden)
    ctx = _ctx(6003)
    orch._running_tasks[6003] = ctx
    try:
        result = run(
            _submit_and_wait(
                6003,
                decision="reject",
                instruction="不想执行",
                expected_plan_hash=ctx.plan_hash,
                session_id=ctx.session_id,
            )
        )
    finally:
        orch._running_tasks.pop(6003, None)

    assert result["status"] == "cancelled"
    assert recorded[0]["decision"] == "reject"
    assert recorded[0]["instruction"] == "不想执行"


def test_plan_decision_revise_limit_keeps_waiting(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    recorded = _patch_resume(monkeypatch)
    notices: list[Any] = []

    async def _fake_notify(*args: Any, **kwargs: Any) -> None:
        notices.append(kwargs)

    monkeypatch.setattr(orch, "_emit_persistent_notify", _fake_notify)
    ctx = _ctx(6004, plan_revision=1)
    orch._running_tasks[6004] = ctx
    try:
        result = _submit(6004, decision="revise", instruction="再改", session_id=ctx.session_id)
    finally:
        orch._running_tasks.pop(6004, None)

    assert result["status"] == "waiting_input"
    assert "最多重规划" in result["message"]
    assert recorded == [], "超限不得推进图"
    assert notices, "必须提示用户"
    assert ctx.waiting_confirmation is True


def test_plan_decision_idempotent_same_key(monkeypatch: pytest.MonkeyPatch) -> None:
    recorded = _patch_resume(monkeypatch)
    ctx = _ctx(6005)
    orch._running_tasks[6005] = ctx
    try:
        first = run(
            _submit_and_wait(
                6005,
                decision="approve",
                expected_plan_hash=ctx.plan_hash,
                session_id=ctx.session_id,
            )
        )
        second = run(
            _submit_and_wait(
                6005,
                decision="approve",
                expected_plan_hash=ctx.plan_hash,
                session_id=ctx.session_id,
            )
        )
    finally:
        orch._running_tasks.pop(6005, None)

    assert first == second, "重复决策必须返回首次结果"
    assert len(recorded) == 1, "重复决策不得重复推进图"


def test_plan_decision_edit_requires_steps(monkeypatch: pytest.MonkeyPatch) -> None:
    _patch_resume(monkeypatch)
    ctx = _ctx(6006)
    orch._running_tasks[6006] = ctx
    try:
        with pytest.raises(Exception) as ei:
            _submit(6006, decision="edit", session_id=ctx.session_id)
        assert getattr(ei.value, "http_status", None) == 400
    finally:
        orch._running_tasks.pop(6006, None)


def test_plan_decision_schema_validation() -> None:
    req = TaskPlanDecisionRequest(
        decision="edit",
        plan_steps=[{"description": "读取", "tool": "file_read"}],
        session_id="s1",
    )
    assert req.plan_steps is not None and req.plan_steps[0].order is None
    with pytest.raises(ValidationError):
        TaskPlanDecisionRequest(decision="bogus", session_id="s1")
    with pytest.raises(ValidationError):
        TaskPlanDecisionRequest(
            decision="edit",
            plan_steps=[{"description": "x" * 501}],
            session_id="s1",
        )


# ---------------------------------------------------------------------------
# 五、/input：不再默认确认
# ---------------------------------------------------------------------------


def test_input_explicit_confirm_approves(monkeypatch: pytest.MonkeyPatch) -> None:
    recorded = _patch_resume(monkeypatch)
    ctx = _ctx(6101)
    orch._running_tasks[6101] = ctx
    try:
        out = run(
            _input_and_wait(6101, content="确认执行计划")
        )
    finally:
        orch._running_tasks.pop(6101, None)

    assert out["status"] == "confirmed"
    assert recorded == [{"confirmed": True, "content": "确认执行计划", "input_type": "text"}]


def test_input_free_text_becomes_revise(monkeypatch: pytest.MonkeyPatch) -> None:
    recorded = _patch_resume(monkeypatch)
    ctx = _ctx(6102)
    orch._running_tasks[6102] = ctx
    try:
        out = run(_input_and_wait(6102, content="改成只读"))
    finally:
        orch._running_tasks.pop(6102, None)

    assert out == {"task_id": 6102, "status": "revised", "next": "plan"}
    assert recorded[0]["decision"] == "revise"
    assert recorded[0]["instruction"] == "改成只读"
    assert ctx.plan_revision == 1


def test_input_free_text_over_limit_keeps_waiting(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    recorded = _patch_resume(monkeypatch)
    notices: list[Any] = []

    async def _fake_notify(*args: Any, **kwargs: Any) -> None:
        notices.append(kwargs)

    monkeypatch.setattr(orch, "_emit_persistent_notify", _fake_notify)
    ctx = _ctx(6103, plan_revision=1)
    orch._running_tasks[6103] = ctx
    try:
        out = run(orch.submit_user_input(task_id=6103, content="再改一下", input_type="text"))
    finally:
        orch._running_tasks.pop(6103, None)

    assert out["status"] == "waiting_input"
    assert recorded == []
    assert notices
    assert ctx.waiting_confirmation is True


# ---------------------------------------------------------------------------
# 六、执行对账（plan_progress）与完成闸
# ---------------------------------------------------------------------------


def test_plan_progress_mapping_done_failed_extra_skipped() -> None:
    progress = orch._init_plan_progress(
        [
            {"description": "读取文件", "tool": "file_read"},
            {"description": "写入结果", "tool": "file_write"},
            {"description": "额外总结", "tool": "none"},
        ]
    )
    assert [step["status"] for step in progress] == ["pending", "pending", "pending"]

    done = orch._reconcile_plan_step(
        progress, tool="file_read", ok=True, evidence_step_order=2
    )
    assert done is not None
    assert done["status"] == "done"
    assert done["evidence_step_order"] == 2

    failed = orch._reconcile_plan_step(
        progress, tool="file_write", ok=False, evidence_step_order=3
    )
    assert failed is not None and failed["status"] == "failed"

    extra = orch._reconcile_plan_step(
        progress, tool="web_search", ok=True, evidence_step_order=4
    )
    assert extra is not None
    assert extra["status"] == "extra"
    assert extra["order"] == 4, "extra 序号不能与计划 1..N 冲突"

    finalized = orch._finalize_plan_progress(progress)
    assert finalized[2]["status"] == "skipped", "循环结束剩余 pending 必须如实 skipped"
    assert [step["status"] for step in finalized] == ["done", "failed", "skipped", "extra"]


def _patch_execute_io(monkeypatch: pytest.MonkeyPatch) -> list[list[dict[str, Any]]]:
    reports: list[list[dict[str, Any]]] = []

    async def _fake_progress(*args: Any, **kwargs: Any) -> None:
        return None

    async def _fake_message(*args: Any, **kwargs: Any) -> None:
        return None

    async def _fake_semantic(*args: Any, **kwargs: Any) -> None:
        return None

    async def _fake_report(
        task_id: Optional[int], run_id: Optional[str], plan_progress: Any
    ) -> None:
        reports.append([dict(step) for step in plan_progress])

    monkeypatch.setattr(orch, "_emit_task_progress", _fake_progress)
    monkeypatch.setattr(orch, "_emit_conversation_message", _fake_message)
    monkeypatch.setattr(orch, "_emit_semantic_event", _fake_semantic)
    monkeypatch.setattr(orch, "_report_plan_progress", _fake_report)
    return reports


def _execute_state(monkeypatch: pytest.MonkeyPatch) -> dict[str, Any]:
    from test_orchestrator import _agent_config, _execute_state as _base

    state = _base(_agent_config(tools=[]))
    state.update(
        {
            "run_id": "run-1",
            "session_id": "sess-1",
            "plan_version": 1,
            "plan_steps": [
                {"order": 1, "description": "读取文件", "tool": "file_read"},
            ],
        }
    )
    state["plan_hash"] = orch.compute_plan_hash(state["plan_steps"])
    return state


def test_execute_failed_plan_step_blocks_done(monkeypatch: pytest.MonkeyPatch) -> None:
    reports = _patch_execute_io(monkeypatch)
    state = _execute_state(monkeypatch)

    async def _fake_reply(*args: Any, **kwargs: Any) -> str:
        progress = kwargs["plan_progress"]
        progress[0]["status"] = "failed"
        progress[0]["evidence_step_order"] = 1
        return "全部完成了"

    monkeypatch.setattr(orch, "_call_llm_for_reply", _fake_reply)

    out = run(orch.execute_node(state))
    assert out["plan_progress"][0]["status"] == "failed"
    assert out["verification_blockers"], "failed 计划步必须进入完成闸"
    assert out["verification_blockers"][0]["status"] == "failed"
    assert out["final_output"].startswith("⚠️")
    assert "计划有 1 步执行失败" in out["final_output"]
    assert reports, "必须上报对账快照"


def test_execute_skipped_steps_explained_in_reply(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _patch_execute_io(monkeypatch)
    state = _execute_state(monkeypatch)

    async def _fake_reply(*args: Any, **kwargs: Any) -> str:
        return "按计划完成"

    monkeypatch.setattr(orch, "_call_llm_for_reply", _fake_reply)

    out = run(orch.execute_node(state))
    assert out["plan_progress"][0]["status"] == "skipped"
    assert not out["verification_blockers"], "skipped 不进入 failed 闸"
    assert "未执行（计划中跳过 1 步" in out["final_output"]


def test_report_plan_progress_skips_without_run_id(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    called: list[Any] = []

    async def _fake_report(task_id: int, *, run_id: Any, steps: Any) -> None:
        called.append({"task_id": task_id, "run_id": run_id, "steps": steps})

    class _Java:
        report_task_plan_progress = staticmethod(_fake_report)

    monkeypatch.setattr(
        "app.services.java_callback.get_java_callback_client", lambda: _Java()
    )
    progress = orch._init_plan_progress([{"description": "读", "tool": "file_read"}])
    run(orch._report_plan_progress(7001, None, progress))
    assert called == [], "缺 run_id 时不得伪造 run 上报"


def test_report_plan_progress_delegates_to_public_client_method(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """R-02P：对账必须走公开 ``report_task_plan_progress``（不再私有 ``_request``）。"""
    called: list[dict[str, Any]] = []

    async def _fake_report(task_id: int, *, run_id: Any, steps: Any) -> None:
        called.append({"task_id": task_id, "run_id": run_id, "steps": steps})

    class _Java:
        report_task_plan_progress = staticmethod(_fake_report)

        async def _request(self, *args: Any, **kwargs: Any) -> None:  # pragma: no cover
            raise AssertionError("不得再走私有 _request")

    monkeypatch.setattr(
        "app.services.java_callback.get_java_callback_client", lambda: _Java()
    )
    progress = orch._init_plan_progress(
        [
            {"description": "读取文件", "tool": "file_read"},
            {"description": "写入结果", "tool": "file_write"},
        ]
    )
    done = orch._reconcile_plan_step(
        progress, tool="file_read", ok=True, evidence_step_order=3
    )
    assert done is not None and done["status"] == "done"
    skipped = orch._finalize_plan_progress(progress)
    assert skipped[1]["status"] == "skipped"

    run(orch._report_plan_progress(7002, "run-7002", skipped))
    assert called == [
        {
            "task_id": 7002,
            "run_id": "run-7002",
            "steps": [
                {
                    "order": 1,
                    "status": "done",
                    "description": "读取文件",
                    "tool": "file_read",
                    "evidence_step_order": 3,
                },
                {
                    "order": 2,
                    "status": "skipped",
                    "description": "写入结果",
                    "tool": "file_write",
                },
            ],
        }
    ], "body 形状必须与 R-02J2 契约一致"


def test_report_plan_progress_swallows_client_failure(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """best-effort：client 抛错只 WARN，不影响任务主链路。"""

    async def _boom(task_id: int, *, run_id: Any, steps: Any) -> None:
        raise RuntimeError("java down")

    class _Java:
        report_task_plan_progress = staticmethod(_boom)

    monkeypatch.setattr(
        "app.services.java_callback.get_java_callback_client", lambda: _Java()
    )
    progress = orch._init_plan_progress([{"description": "读", "tool": "file_read"}])
    run(orch._report_plan_progress(7003, "run-7003", progress))  # 不抛异常即通过


# ---------------------------------------------------------------------------
# 七、plan_updated 事件（契约 §5.11）
# ---------------------------------------------------------------------------


def test_build_plan_updated_payload() -> None:
    msg = build_plan_updated(
        task_id=42,
        agent_id=1,
        steps=[{"order": 1, "description": "只读搜索", "tool": "file_search"}],
        plan_hash="c" * 64,
        plan_version=2,
        instruction="改成只读",
    )
    assert msg["type"] == "plan_updated"
    data = msg["data"]
    assert data["task_id"] == 42
    assert data["agent_id"] == 1
    assert data["plan_hash"] == "c" * 64
    assert data["plan_version"] == 2
    assert data["instruction"] == "改成只读"
    assert data["steps"] == [
        {"order": 1, "description": "只读搜索", "tool": "file_search"}
    ]


def test_emit_plan_updated_broadcasts(monkeypatch: pytest.MonkeyPatch) -> None:
    manager = _FakeConnectionManager()
    monkeypatch.setattr("app.routers.ws.get_connection_manager", lambda: manager)

    state = {"task_id": 42, "agent_id": 1, "user_id": 7}
    run(
        orch._emit_plan_updated(
            state,
            [{"description": "只读搜索", "tool": "file_search"}],
            plan_hash="d" * 64,
            plan_version=3,
            instruction="revise",
        )
    )
    events = manager.events_of("plan_updated")
    assert len(events) == 1
    assert events[0]["data"]["plan_version"] == 3
    assert events[0]["data"]["plan_hash"] == "d" * 64