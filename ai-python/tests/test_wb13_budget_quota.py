"""本文件用途
------------
WB-13 单测：delegate 子 run 预算（≤ 父剩余）与配额矩阵、预算耗尽/假完成/超时级联回归。

依据
----
- ``doc/电子规划/ag/cards/WB-13-BUDGET-EVAL.md`` §1/§3（V-1..V-5）；
- ``doc/电子规划/ag/design/AgentRun-与子智能体.md`` §7（限额）、§9（结果协议）；
- WB-6 已签口径 D8：4 children/父、4 并发、单 Agent≤1、depth≤2、600s/子、父总 1800s。

纪律
----
- 不触网、不写真实 DB/Redis：Java 客户端、WS、LLM 图全部用进程内替身；
- 旧的 ``run_supervisor_task`` 行为（普通 dict 结果 = done）保持不变；
- 每条断言都对应一张可复现的拒绝/收口路径，不按实现细节写死内部结构。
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
from app.core import state as st  # noqa: E402
from app.core.config import settings  # noqa: E402
from app.schemas.internal import AgentConfig, SkillRef  # noqa: E402
from app.tools import delegate_context  # noqa: E402
from app.tools.delegate_tool import delegate  # noqa: E402


def run(coro):
    return asyncio.run(coro)


# ---------------------------------------------------------------------------
# 测试替身
# ---------------------------------------------------------------------------


class _FakeJavaClient:
    """delegate / 状态回调替身（记录调用，返回可脚本化响应）。"""

    def __init__(self, delegate_response: Optional[dict[str, Any]] = None) -> None:
        self.delegate_response = delegate_response or {
            "accepted": True,
            "task_id": 9001,
            "agent_run_id": "run-9001",
            "status": "created",
            "parent_task_id": 8001,
            "agent_id": 7,
            "input_text": "子任务说明",
            "workspace_path": "ws",
            "effective_tools": ["file_read"],
            "budget": None,
            "agent_config": {
                "id": 7,
                "name": "子Agent",
                "skills": [{"id": 1, "skill_code": "file_read", "name": "读文件"}],
            },
        }
        self.delegate_calls: list[tuple[int, dict[str, Any]]] = []
        self.status_calls: list[tuple[int, dict[str, Any]]] = []

    async def delegate_subtask(self, parent_task_id: int, payload: dict[str, Any]):
        self.delegate_calls.append((parent_task_id, payload))
        return self.delegate_response

    async def report_task_status(self, task_id: int, **kwargs: Any) -> dict[str, Any]:
        self.status_calls.append((task_id, kwargs))
        return {}

    async def report_conversation(self, payload: Any) -> dict[str, Any]:
        return {}

    async def report_notification(self, payload: Any) -> dict[str, Any]:
        return {}

    async def report_work_report(self, payload: Any) -> dict[str, Any]:
        return {}


async def _noop_set_agent_status(**kwargs: Any) -> None:
    return None


def _patch_java(monkeypatch: pytest.MonkeyPatch, client: _FakeJavaClient) -> None:
    monkeypatch.setattr("app.services.java_callback.get_java_callback_client", lambda: client)
    # 避免触真实 Redis
    monkeypatch.setattr("app.core.state.set_agent_status", _noop_set_agent_status)


def _agent_config(agent_id: int = 7) -> AgentConfig:
    return AgentConfig(
        id=agent_id,
        name="子Agent",
        system_prompt="你是子 Agent。",
        max_turns=2,
        temperature=0.1,
        skills=[SkillRef(id=1, skill_code="file_read", name="读文件")],
    )


def _mandate(tools: Optional[list[str]] = None) -> dict[str, Any]:
    return {
        "mandate_id": 77,
        "policy_version": "pv-wb13",
        "allowed_tools": list(tools or ["file_read"]),
        "workspace_path": "ws",
    }


def _delegate_context(
    state: Optional[dict[str, Any]] = None, *, parent_task_id=None
) -> delegate_context.DelegateCallContext:
    merged: dict[str, Any] = {
        "task_id": 8001,
        "user_id": 3,
        "session_id": "sess-1",
        "workspace_path": "ws",
        "parent_task_id": parent_task_id,
        "context_isolated": False,
        "run_id": "parent-run",
        "interactive": True,
    }
    if state:
        merged.update(state)
    return delegate_context.DelegateCallContext(
        task_id=int(merged["task_id"]),
        user_id=3,
        agent_id=1,
        session_id="sess-1",
        workspace_path="ws",
        parent_task_id=parent_task_id,
        state=merged,
    )


def _d4(*, status: str = "done", summary: str = "子任务完成") -> dict[str, Any]:
    return {
        "agent_run_id": "run-9001",
        "task_id": 9001,
        "parent_task_id": 8001,
        "agent_id": 7,
        "status": status,
        "summary": summary,
        "artifacts": [],
        "diff": {"available": False},
        "checkpoint_refs": [{"unavailable": True}],
        "conflicts": [],
        "usage": {"tokens_used": 12, "duration_ms": 5, "is_estimated": True},
        "error": None if status == "done" else {"code": status},
        "open_issues": [],
        "evidence": [],
    }


def _run_delegate(
    monkeypatch: pytest.MonkeyPatch,
    client: _FakeJavaClient,
    *,
    ctx: Optional[delegate_context.DelegateCallContext] = None,
    runner=None,
    **kwargs: Any,
):
    _patch_java(monkeypatch, client)
    monkeypatch.setattr(settings, "ag_subagent_delegate_enabled", True)
    if runner is not None:
        monkeypatch.setattr(orch, "run_delegate_child", runner)
    token = delegate_context.set_delegate_context(ctx or _delegate_context())
    try:
        return run(delegate(agent_id=7, description="调研 X", **kwargs))
    finally:
        delegate_context.reset_delegate_context(token)


# ---------------------------------------------------------------------------
# V-1：请求 budget ≤ 父剩余预算（工具侧快速拒绝，不调 Java）
# ---------------------------------------------------------------------------


def test_budget_exceeds_parent_remaining_rejected_before_java(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    client = _FakeJavaClient()
    ctx = _delegate_context({"_delegate_budget_limit": 1000, "_delegate_budget_used": 900})
    result = _run_delegate(monkeypatch, client, ctx=ctx, budget=200)

    assert result.ok is False
    assert result.data["reason_code"] == "budget_exhausted"
    assert "100" in result.message
    assert client.delegate_calls == [], "超父剩余预算必须在本地拒绝，不得建子 run"


def test_parent_budget_exhausted_rejected_without_request(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    client = _FakeJavaClient()
    ctx = _delegate_context({"_delegate_budget_limit": 500, "_delegate_budget_used": 500})
    result = _run_delegate(monkeypatch, client, ctx=ctx)
    assert result.ok is False
    assert result.data["reason_code"] == "budget_exhausted"
    assert client.delegate_calls == []


def test_non_positive_budget_rejected_as_invalid(monkeypatch: pytest.MonkeyPatch) -> None:
    client = _FakeJavaClient()
    result = _run_delegate(monkeypatch, client, budget=0)
    assert result.ok is False
    assert result.data["reason_code"] == "invalid_request"
    assert client.delegate_calls == []


def test_budget_within_parent_remaining_passed_to_java(monkeypatch: pytest.MonkeyPatch) -> None:
    client = _FakeJavaClient()
    ctx = _delegate_context({"_delegate_budget_limit": 1000, "_delegate_budget_used": 200})
    _run_delegate(monkeypatch, client, ctx=ctx, budget=700, runner=_fake_runner(_d4()))
    _, payload = client.delegate_calls[0]
    assert payload["budget"] == 700


# ---------------------------------------------------------------------------
# V-4：子失败 → 父拿到 error 结果继续（partial），不抛断父任务
# ---------------------------------------------------------------------------


def test_child_failure_returns_partial_result_not_raises(monkeypatch: pytest.MonkeyPatch) -> None:
    client = _FakeJavaClient()
    result = _run_delegate(
        monkeypatch, client,
        runner=_fake_runner(_d4(status="error", summary="子任务失败：上游 500")),
    )
    assert result.ok is False
    assert result.data["status"] == "error"
    assert "error" in result.message or "子任务" in result.message


# ---------------------------------------------------------------------------
# V-1/V-2：Java 回显预算 → run_delegate_child → 子 worker state
# ---------------------------------------------------------------------------


def _fake_runner(result: dict[str, Any]):
    async def runner(**kwargs: Any) -> dict[str, Any]:
        runner.captured = kwargs
        return result

    return runner


def test_delegate_uses_java_echoed_default_budget(monkeypatch: pytest.MonkeyPatch) -> None:
    response = _FakeJavaClient().delegate_response | {"budget": 600}
    client = _FakeJavaClient(response)
    runner = _fake_runner(_d4())
    _run_delegate(monkeypatch, client, runner=runner)  # 未显式传 budget

    _, payload = client.delegate_calls[0]
    assert "budget" not in payload, "未显式分配时请求体不伪造 budget"
    assert runner.captured["token_budget"] == 600, "子 worker 必须使用 Java 封顶后的预算"


def test_delegate_prefers_java_echoed_budget(monkeypatch: pytest.MonkeyPatch) -> None:
    response = _FakeJavaClient().delegate_response | {"budget": 300}
    client = _FakeJavaClient(response)
    runner = _fake_runner(_d4())
    _run_delegate(monkeypatch, client, runner=runner, budget=900)

    assert runner.captured["token_budget"] == 300, "以 Java 回显（≤ 父剩余）为准"


def test_worker_state_carries_token_budget(monkeypatch: pytest.MonkeyPatch) -> None:
    captured: dict[str, Any] = {}

    class _FakeGraph:
        async def ainvoke(self, state: dict[str, Any], config: Any = None) -> dict[str, Any]:
            captured["state"] = state
            return {"final_output": "ok", "tokens_used": 3, "budget_exceeded": False}

    monkeypatch.setattr(orch, "build_worker_graph", lambda **kw: _FakeGraph())
    out = run(
        orch._run_worker_subtask(
            orch.Subtask(task_id=9, agent_id=5, description="x", run_id="run-9"),
            _agent_config(5),
            user_id=7,
            workspace_path="ws",
            command_mode="goal",
            token_budget=600,
        )
    )
    assert captured["state"]["token_budget"] == 600
    assert captured["state"]["tokens_used"] == 0
    assert captured["state"]["budget_exceeded"] is False
    assert out["token_budget"] == 600


def test_run_delegate_child_passes_budget_and_maps_exhaustion_to_error(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    captured: dict[str, Any] = {}

    async def fake_supervisor(**kwargs: Any) -> dict[str, Any]:
        captured.update(kwargs)
        # 调度层即便误置 done，子预算耗尽也必须按 error 返回（完成闸兜底）。
        return {
            "subtasks": [{"task_id": 9001, "status": "done", "result": "我完成了"}],
            "reports": [{
                "task_id": 9001,
                "status": "done",
                "summary": "我完成了",
                "tokens_used": 601,
                "token_budget": 600,
                "budget_exceeded": True,
            }],
        }

    monkeypatch.setattr(orch, "run_supervisor_task", fake_supervisor)
    result = run(orch.run_delegate_child(
        agent_run_id="run-9001", task_id=9001, parent_task_id=8001, agent_id=7,
        prompt="x",
        agent_config_payload={"id": 7, "name": "子Agent", "skills": []},
        workspace_path="ws", user_id=3,
        tool_allowlist=["file_read"], mandate=_mandate(),
        token_budget=600,
    ))

    assert captured["token_budget"] == 600
    assert result["status"] == "error", "预算耗尽不得返回 done"
    assert result["error"]["code"] == "budget_exceeded"
    assert result["usage"]["token_budget"] == 600
    assert result["usage"]["budget_exceeded"] is True
    assert any("error" in item for item in result["open_issues"])


# ---------------------------------------------------------------------------
# V-2/V-5：预算耗尽/假完成 → supervisor 子任务 error，且不回调 done
# ---------------------------------------------------------------------------


def test_supervisor_budget_exceeded_marks_error_not_done(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    client = _FakeJavaClient()
    _patch_java(monkeypatch, client)

    async def runner(st: orch.Subtask, cfg: AgentConfig) -> dict[str, Any]:
        return {
            "task_id": st.task_id,
            "agent_id": cfg.id,
            "output": "看起来完成了",
            "tokens_used": 999,
            "budget_exceeded": True,
            "verification_blockers": [],
        }

    result = run(orch.run_supervisor_task(
        parent_task_id=100,
        user_id=7,
        workspace_path="ws",
        subtasks=[orch.Subtask(task_id=1, agent_id=11, description="x", run_id="run-1")],
        agent_configs={11: _agent_config(11)},
        manager=None,
        worker_runner=runner,
        registry=st.RunningTaskRegistry(),
        report_status=True,
        token_budget=100,
    ))

    assert result["subtasks"][0]["status"] == "error"
    assert result["status"] == "error"
    assert result["reports"][0]["budget_exceeded"] is True
    child_statuses = [kw["status"] for tid, kw in client.status_calls if tid == 1]
    assert child_statuses[-1] == "error", "预算耗尽只允许 error 收口，不得 task_done"
    assert "done" not in child_statuses


def test_supervisor_verification_blockers_not_done(monkeypatch: pytest.MonkeyPatch) -> None:
    """fake completion：worker 自述完成但写后校验阻断 → 不得 done。"""
    client = _FakeJavaClient()
    _patch_java(monkeypatch, client)

    async def runner(st: orch.Subtask, cfg: AgentConfig) -> dict[str, Any]:
        return {
            "task_id": st.task_id,
            "agent_id": cfg.id,
            "output": "已完成（自述）",
            "verification_blockers": [{"tool": "file_write", "status": "failed"}],
        }

    result = run(orch.run_supervisor_task(
        parent_task_id=100,
        user_id=7,
        workspace_path="ws",
        subtasks=[orch.Subtask(task_id=1, agent_id=11, description="x", run_id="run-1")],
        agent_configs={11: _agent_config(11)},
        manager=None,
        worker_runner=runner,
        registry=st.RunningTaskRegistry(),
        report_status=False,
    ))
    assert result["subtasks"][0]["status"] == "error"
    assert result["status"] == "error"


def test_supervisor_partial_when_one_child_fails(monkeypatch: pytest.MonkeyPatch) -> None:
    """子失败不拖垮其他子任务：父批次整体 error，但成功子结果保留（partial）。"""
    _patch_java(monkeypatch, _FakeJavaClient())

    async def runner(st: orch.Subtask, cfg: AgentConfig) -> dict[str, Any]:
        if st.task_id == 1:
            raise RuntimeError("child boom")
        return {"task_id": st.task_id, "agent_id": cfg.id, "output": "ok-2"}

    result = run(orch.run_supervisor_task(
        parent_task_id=100,
        user_id=7,
        workspace_path="ws",
        subtasks=[
            orch.Subtask(task_id=1, agent_id=11, description="x"),
            orch.Subtask(task_id=2, agent_id=12, description="y"),
        ],
        agent_configs={11: _agent_config(11), 12: _agent_config(12)},
        manager=None,
        worker_runner=runner,
        registry=st.RunningTaskRegistry(),
        report_status=False,
    ))
    statuses = {item["task_id"]: item["status"] for item in result["subtasks"]}
    assert statuses == {1: "error", 2: "done"}
    assert result["status"] == "error"  # 父批次不整体成功，但保留 partial 结果
    assert result["reports"][1]["summary"] == "ok-2"


def test_legacy_supervisor_plain_dict_still_done(monkeypatch: pytest.MonkeyPatch) -> None:
    """旧 supervisor 回归：普通 dict 结果（无预算/校验键）仍为 done。"""
    async def runner(st: orch.Subtask, cfg: AgentConfig) -> dict[str, Any]:
        return {"task_id": st.task_id, "agent_id": cfg.id, "output": "ok"}

    result = run(orch.run_supervisor_task(
        parent_task_id=100,
        user_id=7,
        workspace_path="ws",
        subtasks=[orch.Subtask(task_id=1, agent_id=11, description="x")],
        agent_configs={11: _agent_config(11)},
        manager=None,
        worker_runner=runner,
        registry=st.RunningTaskRegistry(),
        report_status=False,
    ))
    assert result["subtasks"][0]["status"] == "done"
    assert result["status"] == "done"


# ---------------------------------------------------------------------------
# V-4：delegate 超时/取消级联（真实 supervisor + 注入短超时）
# ---------------------------------------------------------------------------


def test_run_delegate_child_timeout_cascades_to_error(monkeypatch: pytest.MonkeyPatch) -> None:
    client = _FakeJavaClient()
    _patch_java(monkeypatch, client)

    class _HungGraph:
        async def ainvoke(self, state: dict[str, Any], config: Any = None) -> dict[str, Any]:
            await asyncio.sleep(30)
            return {"final_output": "never"}

    monkeypatch.setattr(orch, "build_worker_graph", lambda **kw: _HungGraph())
    # 复用 SchedulerLimits 的同一超时规则：注入 0.05s 代替 600s，验证 600s 语义可测。
    original_scheduler = orch.TaskScheduler
    monkeypatch.setattr(
        orch,
        "TaskScheduler",
        lambda: original_scheduler(limits=orch.SchedulerLimits(task_timeout_seconds=0.05)),
    )

    result = run(orch.run_delegate_child(
        agent_run_id="run-9001", task_id=9001, parent_task_id=8001, agent_id=7,
        prompt="x",
        agent_config_payload={"id": 7, "name": "子Agent", "skills": []},
        workspace_path="ws", user_id=3,
        tool_allowlist=["file_read"], mandate=_mandate(),
        token_budget=100,
    ))

    assert result["status"] == "timeout"
    assert result["error"]["code"] == "timeout"
    child_statuses = [kw["status"] for tid, kw in client.status_calls if tid == 9001]
    assert child_statuses and "done" not in child_statuses
    assert child_statuses[-1] == "error"  # timeout 映射为契约 error（不写 done）


def test_run_delegate_child_cancel_cascades(monkeypatch: pytest.MonkeyPatch) -> None:
    client = _FakeJavaClient()
    _patch_java(monkeypatch, client)

    async def fake_supervisor(**kwargs: Any) -> dict[str, Any]:
        raise asyncio.CancelledError()

    monkeypatch.setattr(orch, "run_supervisor_task", fake_supervisor)

    with pytest.raises(asyncio.CancelledError):
        run(orch.run_delegate_child(
            agent_run_id="run-9001", task_id=9001, parent_task_id=8001, agent_id=7,
            prompt="x",
            agent_config_payload={"id": 7, "name": "子Agent", "skills": []},
            workspace_path="ws", user_id=3,
            tool_allowlist=["file_read"], mandate=_mandate(),
        ))
    statuses = [kw["status"] for tid, kw in client.status_calls if tid == 9001]
    assert statuses == ["cancelled"]
    assert "done" not in statuses


# ---------------------------------------------------------------------------
# V-3：配额矩阵与既有 SchedulerLimits 复用（不新造并发器）
# ---------------------------------------------------------------------------


def test_quota_matrix_reuses_existing_scheduler_limits() -> None:
    limits = orch.SchedulerLimits()
    assert limits.max_children_per_parent == 4
    assert limits.max_concurrent == 4
    assert limits.max_concurrent_per_agent == 1
    assert limits.task_timeout_seconds == 600.0

    scheduler = orch.TaskScheduler(limits=limits)
    # 第 5 个子任务：children_limit
    scheduler.add_many([
        orch.Subtask(task_id=i, agent_id=100 + i, description="x", parent_task_id=1)
        for i in range(1, 5)
    ])
    with pytest.raises(Exception) as excinfo:
        scheduler.add(orch.Subtask(task_id=5, agent_id=105, description="x", parent_task_id=1))
    assert "子任务数超过上限" in str(excinfo.value)

    # 4 并发上限：5 个就绪任务只取 4
    s2 = orch.TaskScheduler()
    s2.add_many([
        orch.Subtask(task_id=i, agent_id=200 + i, description="x")
        for i in range(1, 6)
    ])
    assert len(s2.next_batch()) == 4

    # 单 Agent ≤1：同 Agent 的第二个任务下一批才取
    s3 = orch.TaskScheduler()
    s3.add_many([
        orch.Subtask(task_id=1, agent_id=300, description="x"),
        orch.Subtask(task_id=2, agent_id=300, description="y"),
    ])
    first = s3.next_batch()
    assert [t.task_id for t in first] == [1]
    s3.mark_running(1)
    s3.mark_done(1)
    assert [t.task_id for t in s3.next_batch()] == [2]


def test_scheduler_timeout_600_boundary() -> None:
    """600s 是 SchedulerLimits 的唯一超时规则（不新增第二套超时）。"""
    now = {"t": 1000.0}
    scheduler = orch.TaskScheduler(
        limits=orch.SchedulerLimits(), time_source=lambda: now["t"]
    )
    scheduler.add(orch.Subtask(task_id=1, agent_id=11, description="x"))
    scheduler.mark_running(1)
    now["t"] += 599.0
    assert scheduler.tick() == []
    now["t"] += 2.0
    assert scheduler.tick() == [1]
    assert scheduler.get(1).status == "timeout"