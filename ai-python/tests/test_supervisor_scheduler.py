"""本文件用途
------------
M1-E 单测：锁定「管理者 Agent + 轻量调度器」的行为边界（细化 T21）。

覆盖（对应 M1-E 验收）：
- **轻量调度器**（``TaskScheduler``）：纯规则 —— 任务状态 / 依赖 / 排队 / 超时 / 预算；
  静态 + 运行期双重证据：**规则调度零 LLM**；
- **管理者**（``ManagerAgent`` / ``manager_node``）：语义审批（实现 M1-D Hub 的
  ``ManagerApprover`` 协议）/ 冲突裁决 / 报告汇总（**保留来源**）；仅出现于语义分支；
- **worker = 参数化单 Agent 图**（``build_worker_graph``）：``build_task_graph`` 为其兼容封装；
- **多 Agent 并行编排**（``run_supervisor_task``）：一任务拆 ≥2 子任务并行、子任务带
  ``parent_task_id``、WS 可见多 Agent 状态；
- **运行中任务注册表**（``state.RunningTaskRegistry``）：内存权威 + Redis 镜像 best-effort。

依据
----
- ``doc/电子规划/p2/M1_最小闭环任务书.md`` M1-E
- ``doc/电子规划/p2/P2落地设计.md`` §3.1（T21：supervisor + ≤4 worker，参数化复用）

运行方式
--------
    py -3.12 -m pytest tests/test_supervisor_scheduler.py -v
"""

from __future__ import annotations

import asyncio
import inspect
import sys
from pathlib import Path
from typing import Any, Optional

import pytest

AI_PYTHON_DIR = Path(__file__).resolve().parents[1]
if str(AI_PYTHON_DIR) not in sys.path:
    sys.path.insert(0, str(AI_PYTHON_DIR))

from app.core import orchestrator as orch  # noqa: E402
from app.core import state as st  # noqa: E402
from app.schemas.common import ApiError  # noqa: E402
from app.schemas.internal import AgentConfig  # noqa: E402


def run(coro):
    return asyncio.run(coro)


# ---------------------------------------------------------------------------
# 测试替身
# ---------------------------------------------------------------------------


class _ScriptedModel:
    """脚本化 ChatModel：按序返回 ``AIMessage``（用尽后重复最后一条）。"""

    def __init__(self, contents: list[str]) -> None:
        self._contents = list(contents)
        self.calls = 0

    async def ainvoke(self, messages: list[Any]):
        from langchain_core.messages import AIMessage

        idx = min(self.calls, len(self._contents) - 1)
        self.calls += 1
        return AIMessage(content=self._contents[idx])


class _BoomModel:
    async def ainvoke(self, messages: list[Any]):
        raise RuntimeError("llm down")


class _FakeJavaClient:
    def __init__(self) -> None:
        self.status_calls: list[tuple[int, dict[str, Any]]] = []

    async def report_task_status(self, task_id: int, **kwargs: Any) -> dict[str, Any]:
        self.status_calls.append((task_id, kwargs))
        return {}


class _FakeRedis:
    """最小异步 Redis 替身（Hash/expire/delete）。"""

    def __init__(self) -> None:
        self.hashes: dict[str, dict[str, Any]] = {}
        self.hset_calls: list[str] = []
        self.expires: dict[str, int] = {}
        self.deleted: list[str] = []

    async def hset(self, key: str, mapping: dict[str, Any]) -> None:
        self.hashes[key] = dict(mapping)
        self.hset_calls.append(key)

    async def expire(self, key: str, ttl: int) -> None:
        self.expires[key] = ttl

    async def delete(self, key: str) -> int:
        self.deleted.append(key)
        self.hashes.pop(key, None)
        return 1


def _agent_config(agent_id: int, name: str = "A") -> AgentConfig:
    return AgentConfig(id=agent_id, name=name, system_prompt="你是助手")


def _subtask(
    task_id: int,
    *,
    agent_id: int,
    parent_task_id: Optional[int] = 100,
    depends_on: tuple[int, ...] = (),
    run_id: Optional[str] = None,
) -> orch.Subtask:
    return orch.Subtask(
        task_id=task_id,
        agent_id=agent_id,
        description=f"子任务{task_id}",
        parent_task_id=parent_task_id,
        depends_on=depends_on,
        run_id=run_id,
    )


# ---------------------------------------------------------------------------
# 一、轻量调度器（纯规则）
# ---------------------------------------------------------------------------


def test_scheduler_rejects_over_child_budget() -> None:
    """单父任务子任务数 > 4 → 拒绝（P2落地设计 §3.1.2 约束 2）。"""
    sched = orch.TaskScheduler()
    for i in range(4):
        sched.add(_subtask(1000 + i, agent_id=i + 1))
    with pytest.raises(ApiError):
        sched.add(_subtask(2000, agent_id=9))


def test_scheduler_rejects_duplicate_task_id() -> None:
    sched = orch.TaskScheduler()
    sched.add(_subtask(1, agent_id=1))
    with pytest.raises(ApiError):
        sched.add(_subtask(1, agent_id=2))


def test_scheduler_dependency_ordering() -> None:
    """B 依赖 A：A 未完成前 B 不就绪。"""
    sched = orch.TaskScheduler()
    sched.add(_subtask(1, agent_id=1))
    sched.add(_subtask(2, agent_id=2, depends_on=(1,)))

    assert [t.task_id for t in sched.ready()] == [1]
    assert [t.task_id for t in sched.waiting_subtasks()] == [2]

    sched.mark_running(1)
    sched.mark_done(1, result="ok")
    assert [t.task_id for t in sched.ready()] == [2]


def test_scheduler_next_batch_respects_max_concurrent() -> None:
    sched = orch.TaskScheduler(limits=orch.SchedulerLimits(max_concurrent=2))
    sched.add_many([_subtask(i, agent_id=i) for i in (1, 2, 3)])
    assert len(sched.next_batch()) == 2


def test_scheduler_single_agent_concurrency() -> None:
    """同一 Agent 同时运行 ≤1：同 Agent 的第二个子任务不得同批调度。"""
    sched = orch.TaskScheduler()
    sched.add(_subtask(1, agent_id=7))
    sched.add(_subtask(2, agent_id=7))
    sched.add(_subtask(3, agent_id=8))
    batch = sched.next_batch()
    agent_ids = [t.agent_id for t in batch]
    assert agent_ids.count(7) == 1
    assert 8 in agent_ids


def test_scheduler_timeout_via_injected_clock() -> None:
    """超时巡检：超过 task_timeout_seconds 的运行中任务转 timeout（纯规则）。"""
    clock = {"t": 0.0}
    sched = orch.TaskScheduler(
        limits=orch.SchedulerLimits(task_timeout_seconds=10.0),
        time_source=lambda: clock["t"],
    )
    sched.add(_subtask(1, agent_id=1))
    sched.mark_running(1)
    clock["t"] = 11.0
    assert sched.tick() == [1]
    assert sched.get(1).status == "timeout"


def test_scheduler_propagates_block_to_dependents() -> None:
    """上游失败 → 下游 pending 任务被阻塞为 error，整体进入终态。"""
    sched = orch.TaskScheduler()
    sched.add(_subtask(1, agent_id=1))
    sched.add(_subtask(2, agent_id=2, depends_on=(1,)))
    sched.mark_error(1, "boom")
    assert sched.is_finished() is True
    assert sched.get(2).status == "error"
    assert sched.has_failure() is True


def test_scheduler_snapshot_exposes_parent_linkage() -> None:
    sched = orch.TaskScheduler()
    sched.add(_subtask(1, agent_id=1, parent_task_id=100))
    snap = sched.snapshot()
    assert snap[0]["parent_task_id"] == 100
    assert snap[0]["status"] == "pending"


def test_scheduler_source_has_no_llm_reference() -> None:
    """静态证据：调度器类源码不含任何 LLM 调用/依赖（物理上零 LLM）。"""
    src = inspect.getsource(orch.TaskScheduler)
    assert "build_chat_model" not in src
    assert "core.llm" not in src
    assert "ManagerAgent(" not in src


def test_scheduler_runtime_never_calls_llm(monkeypatch: pytest.MonkeyPatch) -> None:
    """运行期证据：即便 LLM 可达也不被调度路径调用（patch 为抛错哨兵）。"""
    import app.core.llm as llm_mod

    def _boom(*args: Any, **kwargs: Any):
        raise AssertionError("规则调度不得调用 LLM")

    monkeypatch.setattr(llm_mod, "build_chat_model", _boom)

    sched = orch.TaskScheduler()
    sched.add_many([_subtask(1, agent_id=1), _subtask(2, agent_id=2, depends_on=(1,))])
    sched.next_batch()
    sched.tick()
    sched.is_finished()


# ---------------------------------------------------------------------------
# 二、管理者 Agent（语义分支）
# ---------------------------------------------------------------------------


def test_manager_approve_via_llm() -> None:
    manager = orch.ManagerAgent(model=_ScriptedModel(['{"approved": true, "reason": "目的明确"}']))
    from app.core.comm.message import AgentMessage

    result = run(
        manager.approve(
            message=AgentMessage(
                sender_agent_id=1, recipient_agent_id=2,
                message_type="info_request", purpose="查询能力", body={"query": "x"},
            )
        )
    )
    assert result.approved is True
    assert result.used_llm is True


def test_manager_approve_failure_conservative_reject() -> None:
    """LLM 失败时**保守拒绝**，绝不默认放行。"""
    manager = orch.ManagerAgent(model=_BoomModel())
    from app.core.comm.message import AgentMessage

    result = run(
        manager.approve(
            message=AgentMessage(
                sender_agent_id=1, recipient_agent_id=2,
                message_type="info_request", purpose="查询能力", body={"query": "x"},
            )
        )
    )
    assert result.approved is False
    assert "保守拒绝" in result.reason


def test_manager_approve_plugs_into_hub_escalate() -> None:
    """管理者实现 M1-D Hub 的 ManagerApprover 协议：ESCALATE 分支经其审批后转发。"""
    from app.core.comm.hub import CommunicationHub
    from app.core.comm.message import AgentMessage

    class _Reporter:
        async def report(self, *, message: Any):
            return {"ok": True}

    class _Dispatcher:
        def __init__(self) -> None:
            self.calls = 0

        async def dispatch(self, *, message: AgentMessage):
            self.calls += 1
            return {"handled": True}

    dispatcher = _Dispatcher()
    hub = CommunicationHub(
        approver=orch.ManagerAgent(model=_ScriptedModel(['{"approved": true, "reason": "ok"}'])),
        dispatcher=dispatcher,
        callback_reporter=_Reporter(),
    )
    msg = AgentMessage(
        sender_agent_id=10, recipient_agent_id=20,
        message_type="info_request", task_id=1, purpose="模糊请求", body={"query": "给我想法"},
    )
    result = run(hub.send(msg))
    assert result.outcome == "forwarded"
    assert result.used_llm is True
    assert dispatcher.calls == 1


def test_manager_aggregate_fallback_preserves_sources_and_conflicts() -> None:
    """LLM 不可用时降级：仍**保留来源**并做确定性冲突检测（同一 topic 不同 value）。"""
    reports = [
        {"task_id": 1, "agent_id": 11, "status": "done", "summary": "方案A",
         "conclusions": [{"topic": "预算", "value": "10万"}], "open_issues": []},
        {"task_id": 2, "agent_id": 12, "status": "done", "summary": "方案B",
         "conclusions": [{"topic": "预算", "value": "20万"}], "open_issues": ["待确认"]},
    ]
    manager = orch.ManagerAgent(model=_BoomModel())
    agg = run(manager.aggregate(reports=reports, parent_task_id=100))

    assert agg["parent_task_id"] == 100
    assert len(agg["sources"]) == 2
    assert {s["task_id"] for s in agg["sources"]} == {1, 2}
    assert agg["conflicts"] and agg["conflicts"][0]["topic"] == "预算"
    assert "任务1" in agg["summary"] and "任务2" in agg["summary"]
    assert agg["used_llm"] is False


def test_manager_aggregate_with_llm() -> None:
    reports = [{"task_id": 1, "agent_id": 11, "status": "done", "summary": "s1", "conclusions": []}]
    manager = orch.ManagerAgent(
        model=_ScriptedModel(
            [
                '{"conflicts": []}',
                '{"summary": "汇总结论", "conclusions": [{"claim": "c1", "sources": [1]}], "open_issues": []}',
            ]
        )
    )
    agg = run(manager.aggregate(reports=reports, parent_task_id=100))
    assert agg["summary"] == "汇总结论"
    assert agg["used_llm"] is True
    assert agg["conclusions"][0]["sources"] == [1]


def test_manager_node_aggregates_reports() -> None:
    manager = orch.ManagerAgent(
        model=_ScriptedModel(
            ['{"conflicts": []}', '{"summary": "父任务汇总", "conclusions": [], "open_issues": []}']
        )
    )
    state: dict[str, Any] = {
        "task_id": 100,
        "parent_task_id": 100,
        "subtask_reports": [{"task_id": 1, "agent_id": 11, "status": "done", "summary": "s1"}],
        "manager_agent": manager,
    }
    out = run(orch.manager_node(state))
    assert out["final_output"] == "父任务汇总"
    assert out["manager_used_llm"] is True


# ---------------------------------------------------------------------------
# 三、worker = 参数化单 Agent 图
# ---------------------------------------------------------------------------


def test_build_task_graph_delegates_to_worker_graph() -> None:
    """``build_task_graph`` 仍是挂 checkpointer 的图（向后兼容）。"""
    graph = orch.build_task_graph()
    assert graph.checkpointer is not None


def test_build_worker_graph_is_parameterized() -> None:
    graph = orch.build_worker_graph(thread_namespace="worker:9")
    assert graph.checkpointer is not None
    assert getattr(graph, "name", None) == "worker:9"


def test_worker_thread_id_is_task_scoped() -> None:
    """R-07：有 task_id → ``task:{id}:worker``；缺 task_id 才回退 legacy。"""
    assert orch._worker_thread_id(7, 1) == "legacy:7:1:worker"
    assert orch._worker_thread_id(7, 1, 9) == "task:9:worker"
    assert orch._worker_thread_id(7, 1, 9, session_id="s1") == "task:9:worker"


def test_default_worker_runner_runs_parameterized_graph(monkeypatch: pytest.MonkeyPatch) -> None:
    captured: dict[str, Any] = {}

    class _FakeGraph:
        async def ainvoke(self, state: dict[str, Any], config: Any = None) -> dict[str, Any]:
            captured["state"] = state
            captured["config"] = config
            return {"final_output": "子任务产出"}

    monkeypatch.setattr(orch, "build_worker_graph", lambda **kw: _FakeGraph())

    out = run(
        orch._run_worker_subtask(
            _subtask(9, agent_id=5, parent_task_id=100),
            _agent_config(5),
            user_id=7,
            workspace_path="ws",
            command_mode="goal",
        )
    )
    assert out["output"] == "子任务产出"
    assert captured["state"]["task_id"] == 9
    assert captured["state"]["parent_task_id"] == 100
    assert captured["config"]["configurable"]["thread_id"] == "task:9:worker"


# ---------------------------------------------------------------------------
# 四、多 Agent 并行编排（run_supervisor_task）
# ---------------------------------------------------------------------------


def _parallel_runner(record: dict[str, Any]):
    async def _runner(st: orch.Subtask, cfg: AgentConfig) -> dict[str, Any]:
        record["concurrent"] += 1
        record["max"] = max(record["max"], record["concurrent"])
        record["order"].append(st.task_id)
        await asyncio.sleep(0.01)
        record["concurrent"] -= 1
        return {"task_id": st.task_id, "agent_id": cfg.id, "output": f"out-{st.task_id}"}

    return _runner


def test_run_supervisor_parallel_workers_subtasks_and_ws(monkeypatch: pytest.MonkeyPatch) -> None:
    """一任务拆 2 子任务并行、子任务带 parent_task_id、WS 可见多 Agent 状态、管理者汇总。"""
    record = {"concurrent": 0, "max": 0, "order": []}
    statuses: list[dict[str, Any]] = []

    async def _fake_set_status(**kwargs: Any) -> None:
        statuses.append(kwargs)

    monkeypatch.setattr("app.core.state.set_agent_status", _fake_set_status)

    manager = orch.ManagerAgent(
        model=_ScriptedModel(
            ['{"conflicts": []}', '{"summary": "汇总", "conclusions": [], "open_issues": []}']
        )
    )
    subtasks = [_subtask(1, agent_id=11), _subtask(2, agent_id=12)]
    configs = {11: _agent_config(11, "A1"), 12: _agent_config(12, "A2")}

    result = run(
        orch.run_supervisor_task(
            parent_task_id=100,
            user_id=7,
            workspace_path="ws",
            subtasks=subtasks,
            agent_configs=configs,
            manager=manager,
            worker_runner=_parallel_runner(record),
            registry=st.RunningTaskRegistry(),
            report_status=False,
        )
    )

    assert result["status"] == "done"
    assert all(s["parent_task_id"] == 100 for s in result["subtasks"])
    assert record["max"] >= 2  # 真的并行
    # WS 可见多 Agent 状态（两个不同 Agent 均被推送）
    assert {s["agent_id"] for s in statuses} == {11, 12}
    assert result["aggregation"]["summary"] == "汇总"


def test_run_supervisor_scheduler_path_has_no_llm(monkeypatch: pytest.MonkeyPatch) -> None:
    """纯调度（manager=None）：即便 LLM 可达也不被调用。"""
    import app.core.llm as llm_mod

    def _boom(*args: Any, **kwargs: Any):
        raise AssertionError("调度路径不得调用 LLM")

    monkeypatch.setattr(llm_mod, "build_chat_model", _boom)
    monkeypatch.setattr("app.core.state.set_agent_status", lambda **kw: _none())

    record = {"concurrent": 0, "max": 0, "order": []}
    result = run(
        orch.run_supervisor_task(
            parent_task_id=100,
            user_id=7,
            workspace_path="ws",
            subtasks=[_subtask(1, agent_id=11), _subtask(2, agent_id=12)],
            agent_configs={11: _agent_config(11), 12: _agent_config(12)},
            manager=None,
            worker_runner=_parallel_runner(record),
            registry=st.RunningTaskRegistry(),
            report_status=False,
        )
    )
    assert result["used_llm"] is False
    assert result["aggregation"] == {}


async def _none() -> None:
    return None


def test_run_supervisor_dependency_serializes(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr("app.core.state.set_agent_status", lambda **kw: _none())
    record = {"concurrent": 0, "max": 0, "order": []}
    result = run(
        orch.run_supervisor_task(
            parent_task_id=100,
            user_id=7,
            workspace_path="ws",
            subtasks=[_subtask(1, agent_id=11), _subtask(2, agent_id=12, depends_on=(1,))],
            agent_configs={11: _agent_config(11), 12: _agent_config(12)},
            manager=None,
            worker_runner=_parallel_runner(record),
            registry=st.RunningTaskRegistry(),
            report_status=False,
        )
    )
    assert record["order"] == [1, 2]  # B 依赖 A：串行且有序
    assert result["status"] == "done"


def test_run_supervisor_reports_subtask_status(monkeypatch: pytest.MonkeyPatch) -> None:
    """report_status=True 时，子任务与父任务状态经既有回调落库（best-effort）。"""
    monkeypatch.setattr("app.core.state.set_agent_status", lambda **kw: _none())
    fake_java = _FakeJavaClient()
    monkeypatch.setattr("app.services.java_callback.get_java_callback_client", lambda: fake_java)
    record = {"concurrent": 0, "max": 0, "order": []}

    run(
        orch.run_supervisor_task(
            parent_task_id=100,
            user_id=7,
            workspace_path="ws",
            subtasks=[_subtask(1, agent_id=11), _subtask(2, agent_id=12)],
            agent_configs={11: _agent_config(11), 12: _agent_config(12)},
            manager=None,
            worker_runner=_parallel_runner(record),
            registry=st.RunningTaskRegistry(),
            report_status=True,
        )
    )
    reported_ids = {tid for tid, _ in fake_java.status_calls}
    assert {1, 2, 100}.issubset(reported_ids)  # 子任务 + 父任务
    # 子任务终态映射到契约枚举 done
    sub_statuses = [kw["status"] for tid, kw in fake_java.status_calls if tid in (1, 2)]
    assert "done" in sub_statuses


def test_run_supervisor_missing_agent_config_marks_error(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr("app.core.state.set_agent_status", lambda **kw: _none())
    record = {"concurrent": 0, "max": 0, "order": []}
    result = run(
        orch.run_supervisor_task(
            parent_task_id=100,
            user_id=7,
            workspace_path="ws",
            subtasks=[_subtask(1, agent_id=99)],  # 未提供配置
            agent_configs={},
            manager=None,
            worker_runner=_parallel_runner(record),
            registry=st.RunningTaskRegistry(),
            report_status=False,
        )
    )
    assert result["status"] == "error"
    assert result["subtasks"][0]["status"] == "error"


def test_run_supervisor_callbacks_carry_run_ids(monkeypatch: pytest.MonkeyPatch) -> None:
    """D4：子任务终态回调与父任务终态回调都携带各自 run_id；父心跳结束后被移除。"""
    monkeypatch.setattr("app.core.state.set_agent_status", lambda **kw: _none())
    monkeypatch.setattr(orch, "_run_heartbeat_tasks", {})
    fake_java = _FakeJavaClient()
    monkeypatch.setattr("app.services.java_callback.get_java_callback_client", lambda: fake_java)
    record = {"concurrent": 0, "max": 0, "order": []}

    run(
        orch.run_supervisor_task(
            parent_task_id=100,
            user_id=7,
            workspace_path="ws",
            subtasks=[
                _subtask(1, agent_id=11, run_id="run-child-1"),
                _subtask(2, agent_id=12, run_id="run-child-2"),
            ],
            agent_configs={11: _agent_config(11), 12: _agent_config(12)},
            manager=None,
            worker_runner=_parallel_runner(record),
            registry=st.RunningTaskRegistry(),
            report_status=True,
            run_id="run-parent-100",
        )
    )

    child_calls = {tid: kw for tid, kw in fake_java.status_calls if tid in (1, 2)}
    assert child_calls[1]["run_id"] == "run-child-1"
    assert child_calls[2]["run_id"] == "run-child-2"
    parent_calls = [kw for tid, kw in fake_java.status_calls if tid == 100]
    assert parent_calls and parent_calls[-1]["run_id"] == "run-parent-100"
    # 父 run 心跳在编排结束后（finally）移除
    assert 100 not in orch._run_heartbeat_tasks


def test_worker_subtask_heartbeat_registered_and_removed(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """D4：worker 运行期间该 task_id 的心跳协程已注册，结束后移除（不需真 sleep 30s）。"""
    observed: dict[str, Any] = {}
    monkeypatch.setattr(orch, "_run_heartbeat_tasks", {})

    class _FakeGraph:
        async def ainvoke(self, state: dict[str, Any], config: Any = None) -> dict[str, Any]:
            observed["during"] = 9 in orch._run_heartbeat_tasks
            return {"final_output": "ok"}

    monkeypatch.setattr(orch, "build_worker_graph", lambda **kw: _FakeGraph())

    async def _scenario() -> dict[Any, Any]:
        await orch._run_worker_subtask(
            _subtask(9, agent_id=5, run_id="run-child-9"),
            _agent_config(5),
            user_id=7,
            workspace_path="ws",
            command_mode="goal",
        )
        return dict(orch._run_heartbeat_tasks)

    remaining = run(_scenario())
    assert observed["during"] is True
    assert 9 not in remaining


def test_run_supervisor_without_run_id_backward_compatible(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """向后兼容：旧请求（无父/子 run_id）仍正常编排，回调 run_id 为 None。"""
    monkeypatch.setattr("app.core.state.set_agent_status", lambda **kw: _none())
    fake_java = _FakeJavaClient()
    monkeypatch.setattr("app.services.java_callback.get_java_callback_client", lambda: fake_java)
    record = {"concurrent": 0, "max": 0, "order": []}

    result = run(
        orch.run_supervisor_task(
            parent_task_id=100,
            user_id=7,
            workspace_path="ws",
            subtasks=[_subtask(1, agent_id=11), _subtask(2, agent_id=12)],
            agent_configs={11: _agent_config(11), 12: _agent_config(12)},
            manager=None,
            worker_runner=_parallel_runner(record),
            registry=st.RunningTaskRegistry(),
            report_status=True,
        )
    )

    assert result["status"] == "done"
    assert all(kw.get("run_id") is None for _, kw in fake_java.status_calls)


def test_supervisor_request_passes_run_ids_to_subtasks() -> None:
    """``run_supervisor_request`` 把父 run_id 与每个 descriptor.run_id 传进编排。"""
    from app.schemas.internal import SubtaskDescriptor, SupervisorTaskRequest

    captured: dict[str, Any] = {}

    async def _fake_run_supervisor_task(**kwargs: Any) -> dict[str, Any]:
        captured.update(kwargs)
        return {}

    import app.core.orchestrator as orch_mod

    original = orch_mod.run_supervisor_task
    orch_mod.run_supervisor_task = _fake_run_supervisor_task  # type: ignore[assignment]
    try:
        request = SupervisorTaskRequest(
            parent_task_id=100,
            user_id=7,
            run_id="run-parent-100",
            workspace_path="ws",
            subtasks=[
                SubtaskDescriptor(task_id=1, agent_id=11, run_id="run-child-1"),
            ],
            agent_configs=[_agent_config(11)],
        )
        run(orch.run_supervisor_request(request))
    finally:
        orch_mod.run_supervisor_task = original  # type: ignore[assignment]

    assert captured["run_id"] == "run-parent-100"
    assert captured["subtasks"][0].run_id == "run-child-1"


def test_run_supervisor_rejects_over_child_budget() -> None:
    with pytest.raises(ApiError):
        run(
            orch.run_supervisor_task(
                parent_task_id=100,
                user_id=7,
                workspace_path="ws",
                subtasks=[_subtask(i, agent_id=i) for i in range(5)],
                agent_configs={i: _agent_config(i) for i in range(5)},
                manager=None,
                report_status=False,
            )
        )


# ---------------------------------------------------------------------------
# 五、运行中任务注册表（多进程可见性）
# ---------------------------------------------------------------------------


def test_running_registry_register_list_unregister() -> None:
    reg = st.RunningTaskRegistry()
    reg.register(task_id=1, parent_task_id=100, agent_id=11, user_id=7)
    reg.register(task_id=2, parent_task_id=100, agent_id=12, user_id=7)
    assert reg.is_running(1) is True
    assert len(reg.list()) == 2
    assert {e.task_id for e in reg.by_parent(100)} == {1, 2}
    assert reg.running_agent_ids() == {11, 12}
    reg.unregister(1)
    assert reg.is_running(1) is False


def test_running_task_key_and_entry_roundtrip() -> None:
    assert st.running_task_key(1001) == "task:run:1001"
    entry = st.RunningTaskEntry(task_id=1001, parent_task_id=100, agent_id=11, user_id=7, status="running")
    restored = st.RunningTaskEntry.from_redis_hash(1001, entry.to_redis_hash())
    assert restored.parent_task_id == 100
    assert restored.agent_id == 11
    assert restored.to_redis_hash()["status"] == "running"


def test_running_registry_redis_mirror_best_effort() -> None:
    """开启镜像时 best-effort 写入 Redis；镜像失败不影响内存权威源。"""
    fake = _FakeRedis()
    reg = st.RunningTaskRegistry(mirror_to_redis=True, redis_client=fake, ttl_seconds=60)

    async def _scenario() -> None:
        reg.register(task_id=1, parent_task_id=100, agent_id=11)
        await asyncio.sleep(0)  # 让镜像 task 执行
        reg.unregister(1)
        await asyncio.sleep(0)

    run(_scenario())
    assert fake.hset_calls == ["task:run:1"]  # 注册时镜像写入
    assert fake.expires.get("task:run:1") == 60  # 带 TTL
    assert "task:run:1" in fake.deleted  # 注销时镜像删除


def test_running_registry_mirror_swallows_redis_errors() -> None:
    class _BadRedis:
        async def hset(self, *a: Any, **k: Any) -> None:
            raise RuntimeError("redis down")

        async def expire(self, *a: Any, **k: Any) -> None:
            raise RuntimeError("redis down")

        async def delete(self, *a: Any, **k: Any) -> int:
            raise RuntimeError("redis down")

    reg = st.RunningTaskRegistry(mirror_to_redis=True, redis_client=_BadRedis())

    async def _scenario() -> None:
        reg.register(task_id=1, agent_id=11)
        await asyncio.sleep(0)

    run(_scenario())  # 不抛异常
    assert reg.is_running(1) is True


# ---------------------------------------------------------------------------
# 六、supervisor 可 stop 与子任务超时（P5/R3）
# ---------------------------------------------------------------------------


def test_stop_supervisor_cascades_handles_heartbeats_and_callbacks(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """stop 命中 supervisor 父任务：不再 404，父子句柄/心跳全清并写终态回调。"""
    monkeypatch.setattr("app.core.state.set_agent_status", lambda **kw: _none())
    monkeypatch.setattr(orch, "_run_heartbeat_tasks", {})
    monkeypatch.setattr(orch, "_running_tasks", {})
    monkeypatch.setattr(orch, "_task_handles", {})
    fake_java = _FakeJavaClient()
    monkeypatch.setattr("app.services.java_callback.get_java_callback_client", lambda: fake_java)

    async def _scenario() -> dict[str, Any]:
        started = asyncio.Event()

        class _HangingGraph:
            async def ainvoke(self, state: dict[str, Any], config: Any = None) -> dict[str, Any]:
                started.set()
                await asyncio.sleep(60)  # 模拟 worker 挂死
                return {"final_output": "never"}

        monkeypatch.setattr(orch, "build_worker_graph", lambda **kw: _HangingGraph())

        registry = st.RunningTaskRegistry()
        supervisor = asyncio.create_task(
            orch.run_supervisor_task(
                parent_task_id=100,
                user_id=7,
                workspace_path="ws",
                subtasks=[
                    _subtask(1, agent_id=11, run_id="run-child-1"),
                    _subtask(2, agent_id=12, run_id="run-child-2"),
                ],
                agent_configs={11: _agent_config(11), 12: _agent_config(12)},
                manager=None,
                registry=registry,
                report_status=True,
                run_id="run-parent-100",
            )
        )

        await asyncio.wait_for(started.wait(), timeout=5)
        # 编排期间父任务与子任务都已登记运行态、句柄与 run 心跳
        parent_ctx = orch.get_run_context(100)
        assert parent_ctx is not None and parent_ctx.is_supervisor is True
        assert {100, 1, 2} <= set(orch._task_handles)
        assert {100, 1, 2} <= set(orch._run_heartbeat_tasks)

        # P5/R3 验收：supervisor 父任务可被 stop（此前一律 404）
        stopped = await orch.stop_task(100)
        assert stopped == {"task_id": 100, "status": "stopped"}

        result = await asyncio.wait_for(supervisor, timeout=5)
        return {
            "result": result,
            "handles": dict(orch._task_handles),
            "heartbeats": dict(orch._run_heartbeat_tasks),
            "contexts": dict(orch._running_tasks),
            "registry": registry,
        }

    snapshot = run(_scenario())
    assert snapshot["result"]["status"] == "cancelled"
    assert snapshot["handles"] == {}
    assert snapshot["heartbeats"] == {}
    assert 100 not in snapshot["contexts"]
    assert snapshot["registry"].list() == []

    child_calls = {tid: kw for tid, kw in fake_java.status_calls if tid in (1, 2)}
    assert child_calls[1]["status"] == "cancelled"
    assert child_calls[1]["run_id"] == "run-child-1"
    assert child_calls[2]["status"] == "cancelled"
    assert child_calls[2]["run_id"] == "run-child-2"
    parent_calls = [kw for tid, kw in fake_java.status_calls if tid == 100]
    assert parent_calls and parent_calls[-1]["status"] == "cancelled"
    assert parent_calls[-1]["run_id"] == "run-parent-100"


def test_supervisor_batch_timeout_cancels_hung_worker(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """批次超时：挂死 worker 被取消并回调 error（带 run_id），快兄弟结果照常汇总。"""
    monkeypatch.setattr("app.core.state.set_agent_status", lambda **kw: _none())
    monkeypatch.setattr(orch, "_run_heartbeat_tasks", {})
    monkeypatch.setattr(orch, "_running_tasks", {})
    monkeypatch.setattr(orch, "_task_handles", {})
    fake_java = _FakeJavaClient()
    monkeypatch.setattr("app.services.java_callback.get_java_callback_client", lambda: fake_java)

    class _PerTaskGraph:
        def __init__(self, task_id: int) -> None:
            self.task_id = task_id

        async def ainvoke(self, state: dict[str, Any], config: Any = None) -> dict[str, Any]:
            if self.task_id == 1:
                await asyncio.sleep(60)  # 子任务 1 挂死
            return {"final_output": f"ok-{self.task_id}"}

    def _build_worker_graph(*, thread_namespace: str) -> _PerTaskGraph:
        return _PerTaskGraph(int(thread_namespace.rsplit(":", 1)[-1]))

    monkeypatch.setattr(orch, "build_worker_graph", _build_worker_graph)

    scheduler = orch.TaskScheduler(limits=orch.SchedulerLimits(task_timeout_seconds=0.1))
    result = run(
        orch.run_supervisor_task(
            parent_task_id=100,
            user_id=7,
            workspace_path="ws",
            subtasks=[
                _subtask(1, agent_id=11, run_id="run-child-1"),
                _subtask(2, agent_id=12, run_id="run-child-2"),
            ],
            agent_configs={11: _agent_config(11), 12: _agent_config(12)},
            manager=None,
            scheduler=scheduler,
            registry=st.RunningTaskRegistry(),
            report_status=True,
            run_id="run-parent-100",
        )
    )

    statuses = {item["task_id"]: item["status"] for item in result["subtasks"]}
    assert statuses == {1: "timeout", 2: "done"}  # 挂死转 timeout，兄弟结果保留
    assert result["status"] == "error"  # 有子任务失败 → 父任务 error

    child_calls = {tid: kw for tid, kw in fake_java.status_calls if tid in (1, 2)}
    assert child_calls[1]["status"] == "error"  # timeout 映射契约 error
    assert child_calls[1]["run_id"] == "run-child-1"
    assert child_calls[2]["status"] == "done"
    assert child_calls[2]["run_id"] == "run-child-2"
    parent_calls = [kw for tid, kw in fake_java.status_calls if tid == 100]
    assert parent_calls and parent_calls[-1]["status"] == "error"
    assert parent_calls[-1]["run_id"] == "run-parent-100"

    # 超时路径同样收口：父子句柄、run 心跳、运行态注册表全部清理
    assert orch._task_handles == {}
    assert not ({100, 1, 2} & set(orch._run_heartbeat_tasks))
    assert 100 not in orch._running_tasks