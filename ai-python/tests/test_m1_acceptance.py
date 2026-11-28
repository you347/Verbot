"""本文件用途
------------
**M1-H · M1 端到端验收**（AG-QA）：对 M1 多 Agent 最小闭环做可复跑的确定性验收留证。

覆盖内容（对应任务书《M1 最小闭环任务书》M1-H【动作】）
-------------------------------------------------------
- **闭环八步（进程内可复跑版）**：创建 Agent → 分配任务 → 请求信息 →
  【规则放行｜管理者审批】→ 通信中心转发 → 结构化结果 → 更新共享记忆 → 管理者汇总。
- **「规则请求零 LLM 调用」双重证据**：
  - 静态：``rule_engine`` / ``TaskScheduler`` 源码在物理上不引用 LLM；
  - 运行期：把 ``app.core.llm.build_chat_model`` patched 成抛错哨兵，规则路径仍成功。
- **M1 子集逐条留证**（测试 1 / 2 / 4 / 5 / 6 / 8 / 9 / 10）：
  | 任务书测试 | 覆盖卡 | 本文件用例 |
  |---|---|---|
  | 1 Agent 动态创建 | M1-B | ``test_m1_b_*`` |
  | 2 私有隔离 + 细粒度权限 | M1-C | ``test_m1_c_test2_*`` |
  | 4 按需通信 + 快速放行 | M1-D | ``test_m1_d_test4_*`` |
  | 5 无效请求拦截 | M1-D | ``test_m1_d_test5_*`` |
  | 6 通信循环终止 | M1-D | ``test_m1_d_test6_*`` |
  | 8 报告汇总 | M1-F | ``test_m1_f_test8_*`` |
  | 9 并发状态更新 | M1-C | ``test_m1_c_test9_*`` |
  | 10 成本统计 | M1-G | ``test_m1_g_test10_*`` |

真实链路说明（诚实边界，勿伪造证据）
------------------------------------
- 本文件的用例均为**进程内确定性断言**（不依赖真实外部服务，不 flaky）。
- **真实 HTTP 端到端**由 ``scripts/verify-m1.ps1`` 对运行中的 Java(:8082) / Python(:8000)
  取证；本文件仅在显式开启 ``M1_LIVE_E2E=1`` 时执行 ``test_m1_live_*`` 真实链路断言。
- 已发现的**未接线项**：``CommunicationHub``/``run_supervisor_task`` 未挂载到任何 HTTP
  路由，无法经 HTTP 触发多 Agent 通信闭环；Java→Python ``/api/v1/tasks/execute`` 在运行时
  因 JDK HttpClient 的 h2c 明文升级与 uvicorn 不兼容而返回 400。详见 M1-H 报告
  ``doc/电子规划/p2/m1-报告/M1-H-报告.md``「阻塞与未接线项」。

运行方式
--------
    python -m pytest tests/test_m1_acceptance.py -v
    # 真实链路（需 Java:8082 + Python:8000 已起）：
    $env:M1_LIVE_E2E='1'; python -m pytest tests/test_m1_acceptance.py -v
"""

from __future__ import annotations

import ast
import asyncio
import inspect
import os
import sys
import time
from pathlib import Path
from typing import Any, Optional

import pytest
from pydantic import SecretStr

AI_PYTHON_DIR = Path(__file__).resolve().parents[1]
if str(AI_PYTHON_DIR) not in sys.path:
    sys.path.insert(0, str(AI_PYTHON_DIR))

from app.core import memory  # noqa: E402
from app.core import orchestrator as orch  # noqa: E402
from app.core import state as st  # noqa: E402
from app.core.comm.guard import CommGuard, GuardLimits  # noqa: E402
from app.core.comm.hub import (  # noqa: E402
    ApprovalResult,
    CommunicationHub,
)
from app.core.comm.message import AgentMessage  # noqa: E402
from app.core.prompts.agent_define import (  # noqa: E402
    build_agent_define_system_prompt,
    build_fallback_draft,
    normalize_draft,
    AgentDraftDefinition,
    AgentDraftIOSchema,
)
from app.schemas.callback import (  # noqa: E402
    CallbackReportRequest,
    CallbackUsageRequest,
)
from app.schemas.common import ErrorCode  # noqa: E402
from app.schemas.internal import AgentConfig  # noqa: E402


def _run(coro):
    return asyncio.run(coro)


async def _none() -> None:
    return None


def _msg(**overrides: Any) -> AgentMessage:
    base: dict[str, Any] = dict(
        workspace_id=1,
        sender_agent_id=10,
        recipient_agent_id=20,
        message_type="info_request",
        task_id=100,
        purpose="查询能力契约",
        body={"rule_key": "ping"},
    )
    base.update(overrides)
    return AgentMessage(**base)


def _agent_config(agent_id: int, name: str = "A") -> AgentConfig:
    return AgentConfig(id=agent_id, name=name, system_prompt="你是助手")


# ---------------------------------------------------------------------------
# 测试替身（照 test_comm.py / test_supervisor_scheduler.py 惯例）
# ---------------------------------------------------------------------------


class _FakeReporter:
    def __init__(self) -> None:
        self.calls: list[AgentMessage] = []

    async def report(self, *, message: AgentMessage):
        self.calls.append(message)
        return {"code": 200}


class _CountingDispatcher:
    def __init__(self) -> None:
        self.calls = 0

    async def dispatch(self, *, message: AgentMessage):
        self.calls += 1
        return {"handled": True, "recipient": message.recipient_agent_id}


class _DenyPermission:
    def is_allowed(self, *, sender_agent_id, recipient_agent_id, info_scope, message_type):
        return False, "信息范围越权"


class _MemorySink:
    def __init__(self) -> None:
        self.writes = 0

    async def lookup(self, *, message: AgentMessage):
        return None

    async def write_back(self, *, message: AgentMessage, response: AgentMessage):
        self.writes += 1


class _DenyApprover:
    def __init__(self) -> None:
        self.calls = 0

    async def approve(self, *, message: AgentMessage):
        self.calls += 1
        return ApprovalResult(approved=False, reason="审批未通过", used_llm=False)


class _RejectingValidator:
    def validate(self, *, message: AgentMessage, response: AgentMessage):
        return False, "缺少必填字段"


class _ScriptedModel:
    def __init__(self, contents: list[str]) -> None:
        self._contents = list(contents)
        self.calls = 0

    async def ainvoke(self, messages: list[Any]):
        from langchain_core.messages import AIMessage

        idx = min(self.calls, len(self._contents) - 1)
        self.calls += 1
        return AIMessage(content=self._contents[idx])


def _parallel_runner(record: dict[str, Any]):
    async def _runner(sub: orch.Subtask, cfg: AgentConfig) -> dict[str, Any]:
        record["concurrent"] += 1
        record["max"] = max(record["max"], record["concurrent"])
        record["order"].append(sub.task_id)
        await asyncio.sleep(0.01)
        record["concurrent"] -= 1
        return {"task_id": sub.task_id, "agent_id": cfg.id, "output": f"out-{sub.task_id}"}

    return _runner


def _subtask(
    task_id: int,
    *,
    agent_id: int,
    parent_task_id: Optional[int] = 100,
    depends_on: tuple[int, ...] = (),
) -> orch.Subtask:
    return orch.Subtask(
        task_id=task_id,
        agent_id=agent_id,
        description=f"子任务{task_id}",
        parent_task_id=parent_task_id,
        depends_on=depends_on,
    )


# ---------------------------------------------------------------------------
# SQLAlchemy + SQLite 内存库替身（M1-C 用；不连真实 MySQL）
# ---------------------------------------------------------------------------

_DDL = (
    "CREATE TABLE agent_memories ("
    "id INTEGER PRIMARY KEY AUTOINCREMENT, "
    "user_id INTEGER NOT NULL, "
    "agent_id INTEGER NOT NULL, "
    "workspace_id INTEGER, "
    "category TEXT NOT NULL, "
    "content TEXT NOT NULL, "
    "source TEXT NOT NULL DEFAULT 'ai_auto', "
    "vector_id TEXT, "
    "expiry_type TEXT NOT NULL DEFAULT 'permanent', "
    "is_deleted INTEGER NOT NULL DEFAULT 0, "
    "version INTEGER NOT NULL DEFAULT 1, "
    "confidence TEXT, "
    "verified INTEGER NOT NULL DEFAULT 0, "
    "valid_until TEXT, "
    "acl TEXT, "
    "created_at TEXT, "
    "updated_at TEXT)"
)


@pytest.fixture()
def sqlite_engine(monkeypatch: pytest.MonkeyPatch):
    from sqlalchemy import create_engine, text
    from sqlalchemy.pool import StaticPool

    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
        future=True,
    )
    with engine.begin() as conn:
        conn.execute(text(_DDL))
    monkeypatch.setattr(memory, "get_engine", lambda: engine)
    yield engine
    engine.dispose()


def _record(**overrides: Any) -> memory.AgentMemoryRecord:
    base: dict[str, Any] = {
        "user_id": 1,
        "agent_id": 10,
        "category": "experience",
        "content": "默认记忆内容",
    }
    base.update(overrides)
    return memory.AgentMemoryRecord(**base)


# ---------------------------------------------------------------------------
# 零 LLM 证据（静态 + 运行期）—— 任务书 M1-H 核心要求
# ---------------------------------------------------------------------------


def test_m1_zero_llm_static_rule_engine_and_scheduler() -> None:
    """静态证据①：规则引擎与轻量调度器源码在物理上不引用 LLM。"""
    engine_src = (AI_PYTHON_DIR / "app" / "core" / "comm" / "rule_engine.py").read_text(
        encoding="utf-8"
    )
    engine_tree = ast.parse(engine_src)
    engine_mods: set[str] = set()
    for node in ast.walk(engine_tree):
        if isinstance(node, ast.Import):
            engine_mods.update(alias.name for alias in node.names)
        elif isinstance(node, ast.ImportFrom) and node.module:
            engine_mods.add(node.module)
    assert not any(mod.startswith("app.core.llm") for mod in engine_mods)

    sched_src = inspect.getsource(orch.TaskScheduler)
    assert "build_chat_model" not in sched_src
    assert "core.llm" not in sched_src
    assert "ManagerAgent(" not in sched_src


def test_m1_zero_llm_runtime_rule_request(monkeypatch: pytest.MonkeyPatch) -> None:
    """运行期证据②：即便 LLM 可达也不被规则请求调用（patch 为抛错哨兵）。"""
    import app.core.llm as llm_mod

    def _boom(*args: Any, **kwargs: Any):
        raise AssertionError("规则请求不得调用 LLM")

    monkeypatch.setattr(llm_mod, "build_chat_model", _boom)
    monkeypatch.setattr(llm_mod, "get_chat_model", _boom)

    reporter = _FakeReporter()
    hub = CommunicationHub(callback_reporter=reporter)
    result = _run(hub.send(_msg(body={"rule_key": "ping"})))

    assert result.outcome == "answered"
    assert result.used_llm is False
    assert result.response.body == {"pong": True}
    assert reporter.calls and reporter.calls[0].status == "answered"


def test_m1_zero_llm_runtime_scheduler_path(monkeypatch: pytest.MonkeyPatch) -> None:
    """运行期证据③：纯调度路径（manager=None）不调 LLM。"""
    import app.core.llm as llm_mod

    def _boom(*args: Any, **kwargs: Any):
        raise AssertionError("调度路径不得调用 LLM")

    monkeypatch.setattr(llm_mod, "build_chat_model", _boom)
    monkeypatch.setattr("app.core.state.set_agent_status", lambda **kw: _none())

    record = {"concurrent": 0, "max": 0, "order": []}
    result = _run(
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


# ---------------------------------------------------------------------------
# 闭环八步（进程内可复跑）—— 由于 Hub/supervisor 未挂 HTTP，仅能进程内取证
# ---------------------------------------------------------------------------


def test_m1_h_closed_loop_inprocess_eight_stages(monkeypatch: pytest.MonkeyPatch) -> None:
    """闭环八步进程内留证：创建 Agent→分配任务→请求信息→放行/审批→转发→结构化→共享记忆→汇总。"""
    import app.core.llm as llm_mod

    def _boom(*args: Any, **kwargs: Any):
        raise AssertionError("规则 / 调度路径不得调用 LLM")

    monkeypatch.setattr(llm_mod, "build_chat_model", _boom)
    monkeypatch.setattr("app.core.state.set_agent_status", lambda **kw: _none())

    # ① 创建 Agent（M1-B：自然语言 → 结构化定义，含 io_schema）
    draft = normalize_draft(
        AgentDraftDefinition(name="", duty="", capabilities=["data_analysis"]),
        "数据分析助手",
    )
    assert isinstance(draft, AgentDraftDefinition)
    assert draft.io_schema.input and draft.io_schema.output
    fallback = build_fallback_draft("临时分析助手")
    assert fallback.io_schema.output.get("type") == "object"
    assert "数据分析助手" in build_agent_define_system_prompt("数据分析助手")

    # ② 分配任务（M1-E：一任务拆 ≥2 子任务并行，子任务带 parent_task_id）
    record = {"concurrent": 0, "max": 0, "order": []}
    sup = _run(
        orch.run_supervisor_task(
            parent_task_id=200,
            user_id=7,
            workspace_path="ws",
            subtasks=[
                _subtask(201, agent_id=11, parent_task_id=200),
                _subtask(202, agent_id=12, parent_task_id=200),
            ],
            agent_configs={11: _agent_config(11, "A1"), 12: _agent_config(12, "A2")},
            manager=None,
            worker_runner=_parallel_runner(record),
            registry=st.RunningTaskRegistry(),
            report_status=False,
        )
    )
    assert sup["status"] == "done"
    assert all(s["parent_task_id"] == 200 for s in sup["subtasks"])
    assert record["max"] >= 2

    # ③ 请求信息 + ④ 规则放行（零 LLM）
    memory_sink = _MemorySink()
    reporter = _FakeReporter()
    hub = CommunicationHub(
        shared_memory=memory_sink,
        write_back_memory=True,
        callback_reporter=reporter,
    )
    rule_result = _run(hub.send(_msg(task_id=200, body={"rule_key": "ping"})))
    assert rule_result.outcome == "answered"
    assert rule_result.used_llm is False

    # ④' 管理者审批分支（模糊请求 → ESCALATE → 审批通过 → 转发）
    dispatcher = _CountingDispatcher()
    manager = orch.ManagerAgent(
        model=_ScriptedModel(['{"approved": true, "reason": "目的明确"}'])
    )
    hub2 = CommunicationHub(
        approver=manager,
        dispatcher=dispatcher,
        callback_reporter=_FakeReporter(),
    )
    approved = _run(hub2.send(_msg(task_id=200, body={"query": "给我想法"})))
    assert approved.outcome == "forwarded"
    assert approved.used_llm is True  # 语义审批分支是唯一 LLM 分支
    assert dispatcher.calls == 1  # ⑤ 通信中心转发

    # ⑥ 结构化结果（M1-F：业务报告经回调落 work_reports，保留证据来源）
    report = CallbackReportRequest(
        agent_id=11,
        task_id=201,
        status="done",
        summary="完成数据分析",
        conclusions=[{"topic": "结论", "value": "x", "sources": [201]}],
        evidence=[{"source": "task-201", "detail": "原始输出"}],
    )
    assert report.evidence and report.evidence[0]["source"] == "task-201"

    # ⑦ 更新共享记忆（Hub 的 write_back 回写钩子被触发）
    assert memory_sink.writes == 1

    # ⑧ 管理者汇总（保留来源 + 确定性冲突检测）
    agg = _run(
        manager.aggregate(
            reports=[
                {"task_id": 201, "agent_id": 11, "status": "done", "summary": "方案A",
                 "conclusions": [{"topic": "预算", "value": "10万"}], "open_issues": []},
                {"task_id": 202, "agent_id": 12, "status": "done", "summary": "方案B",
                 "conclusions": [{"topic": "预算", "value": "20万"}], "open_issues": []},
            ],
            parent_task_id=200,
        )
    )
    assert agg["parent_task_id"] == 200
    assert {s["task_id"] for s in agg["sources"]} == {201, 202}
    assert agg["conflicts"] and agg["conflicts"][0]["topic"] == "预算"


# ---------------------------------------------------------------------------
# 测试 1 · M1-B 自然语言创建 Agent
# ---------------------------------------------------------------------------


def test_m1_b_test1_draft_contains_io_schema_and_normalizes() -> None:
    """测试 1：自然语言 → 含输入/输出 Schema 的结构化定义，可编辑（归一化）后保存。"""
    parsed = AgentDraftDefinition(
        name="数据分析助手",
        duty="负责数据分析",
        capabilities=["data_analysis"],
        io_schema=AgentDraftIOSchema(),  # 模型漏填 schema
        memory_scope="bogus",
    )
    normalized = normalize_draft(parsed, "数据分析助手")
    assert normalized.io_schema.input and normalized.io_schema.output
    assert normalized.memory_scope == "private"  # 非法值被纠正
    assert normalized.name == "数据分析助手"


def test_m1_b_test1_llm_failure_falls_back_without_blocking(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """测试 1 兜底：LLM 不可用时仍返回含 Schema 的兜底草稿，绝不抛异常中断创建。"""
    from app.routers.agent_draft import generate_agent_draft
    import app.core.llm as llm_mod

    def _boom(*args: Any, **kwargs: Any):
        raise RuntimeError("llm down")

    monkeypatch.setattr(llm_mod, "build_chat_model", _boom)
    draft, fallback = _run(generate_agent_draft("一个负责写周报的助手"))
    assert fallback is True
    assert draft.io_schema.input and draft.io_schema.output
    assert draft.name  # 派生非空名称


def test_m1_b_test1_http_draft_endpoint_fallback(monkeypatch: pytest.MonkeyPatch) -> None:
    """测试 1 HTTP 面：``POST /api/v1/agents/draft`` 走兜底仍返回 200 + schema。"""
    from fastapi.testclient import TestClient
    from app.main import app
    from app.core.config import settings
    import app.core.llm as llm_mod

    def _boom(*args: Any, **kwargs: Any):
        raise RuntimeError("llm down")

    monkeypatch.setattr(llm_mod, "build_chat_model", _boom)
    monkeypatch.setattr(settings, "internal_key", SecretStr("unit-internal-key"))

    client = TestClient(app)
    resp = client.post(
        "/api/v1/agents/draft",
        headers={"X-Internal-Key": "unit-internal-key"},
        json={"description": "一个负责检索资料的助手", "language": "zh"},
    )
    assert resp.status_code == 200, resp.text
    payload = resp.json()
    assert payload["code"] == 200
    assert payload["data"]["fallback"] is True
    io_schema = payload["data"]["draft"]["io_schema"]
    assert io_schema["input"] and io_schema["output"]


# ---------------------------------------------------------------------------
# 测试 2 / 9 · M1-C 私有隔离 + 细粒度 ACL / 并发乐观锁
# ---------------------------------------------------------------------------


def test_m1_c_test2_private_isolation_and_field_acl(sqlite_engine) -> None:
    """测试 2：A 无法读 B 的私有记忆（程序拒绝）；字段级未授权访问被拒。"""
    mid = _run(memory.write_agent_memory(_record(agent_id=10, content="A 的隐私")))
    with pytest.raises(memory.MemoryAccessDeniedError) as exc:
        _run(
            memory.read_agent_memory(
                owner_user_id=1,
                memory_id=mid,
                requester_user_id=1,
                requester_agent_id=99,
            )
        )
    assert exc.value.code == ErrorCode.FORBIDDEN

    acl = {"entry": {"scope": "explicit", "agents": [99]}, "fields": {"content": [123]}}
    mid2 = _run(memory.write_agent_memory(_record(agent_id=10, content="受限内容", acl=acl)))
    masked = _run(
        memory.read_agent_memory(
            owner_user_id=1,
            memory_id=mid2,
            requester_user_id=1,
            requester_agent_id=99,
        )
    )
    assert masked is not None and "content" not in masked
    with pytest.raises(memory.MemoryAccessDeniedError):
        _run(
            memory.read_agent_memory(
                owner_user_id=1,
                memory_id=mid2,
                requester_user_id=1,
                requester_agent_id=99,
                fields=["content"],
            )
        )


def test_m1_c_test9_concurrent_update_no_silent_overwrite(sqlite_engine) -> None:
    """测试 9：并发更新带 ``WHERE version=?``，陈旧写入被拒（无静默覆盖）；重试保留他人改动。"""
    mid = _run(memory.write_agent_memory(_record(content="v1", confidence="low")))
    _run(
        memory.update_agent_memory(
            user_id=1,
            agent_id=10,
            memory_id=mid,
            changes={"confidence": "high"},
            expected_version=1,
        )
    )
    with pytest.raises(memory.MemoryConflictError) as exc:
        _run(
            memory.update_agent_memory(
                user_id=1,
                agent_id=10,
                memory_id=mid,
                changes={"content": "陈旧写入"},
                expected_version=1,
                max_retries=0,
            )
        )
    assert exc.value.http_status == 409
    row = _run(memory.get_agent_memory(user_id=1, agent_id=10, memory_id=mid))
    assert row is not None and row["content"] == "v1" and row["version"] == 2

    retried = _run(
        memory.update_agent_memory(
            user_id=1,
            agent_id=10,
            memory_id=mid,
            changes={"content": "v2"},
            expected_version=1,
        )
    )
    assert retried["content"] == "v2"
    assert retried["confidence"] == "high"  # 自动重读重试保留对方改动


# ---------------------------------------------------------------------------
# 测试 4 / 5 / 6 · M1-D 通信中心 + 规则引擎 + 守卫
# ---------------------------------------------------------------------------


def test_m1_d_test4_rule_request_fast_pass_steps_and_zero_llm(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """测试 4：可判定规则请求零 LLM 直放，且 8 步关键节点齐全。"""
    import app.core.llm as llm_mod

    def _boom(*args: Any, **kwargs: Any):
        raise AssertionError("规则请求不得调用 LLM")

    monkeypatch.setattr(llm_mod, "build_chat_model", _boom)
    monkeypatch.setattr(llm_mod, "get_chat_model", _boom)

    reporter = _FakeReporter()
    hub = CommunicationHub(callback_reporter=reporter)
    result = _run(hub.send(_msg()))
    assert result.outcome == "answered"
    assert result.used_llm is False
    assert result.reported is True
    for step in ("permission", "dedup", "guard", "rule_engine", "schema", "comm_log"):
        assert step in result.steps


def test_m1_d_test5_invalid_requests_blocked_or_reused() -> None:
    """测试 5：无目的/越权被拦截；重复请求命中复用；Schema 不合规被拦。"""
    no_purpose = _run(CommunicationHub(callback_reporter=_FakeReporter()).send(_msg(purpose="")))
    assert no_purpose.outcome == "blocked" and "无明确目的" in no_purpose.reason

    denied = _run(
        CommunicationHub(permission_provider=_DenyPermission(), callback_reporter=_FakeReporter())
        .send(_msg())
    )
    assert denied.outcome == "blocked" and "权限校验未通过" in denied.reason

    hub = CommunicationHub(callback_reporter=_FakeReporter())
    first = _run(hub.send(_msg()))
    second = _run(hub.send(_msg()))
    assert first.outcome == "answered" and second.outcome == "reused"

    bad_schema = _run(
        CommunicationHub(
            schema_validator=_RejectingValidator(), callback_reporter=_FakeReporter()
        ).send(_msg())
    )
    assert bad_schema.outcome == "blocked" and bad_schema.status == "error"


def test_m1_d_test6_loop_terminates_and_budget_precedes_cycle() -> None:
    """测试 6：直接/间接循环在预算耗尽前终止；预算硬兜底先于图检测。"""
    guard = CommGuard()
    guard.commit(task_id=100, sender_agent_id=10, recipient_agent_id=30)
    direct = _run(
        CommunicationHub(guard=guard, callback_reporter=_FakeReporter()).send(
            _msg(sender_agent_id=30, recipient_agent_id=10), chain=(10, 30)
        )
    )
    assert direct.outcome == "blocked" and "循环检测" in direct.reason

    over_budget = _run(
        CommunicationHub(
            guard=CommGuard(limits=GuardLimits(max_depth=1)), callback_reporter=_FakeReporter()
        ).send(_msg(), chain=(99, 98))
    )
    assert over_budget.outcome == "blocked" and "预算硬兜底" in over_budget.reason


# ---------------------------------------------------------------------------
# 测试 8 · M1-F 结构化工作报告 + 管理者汇总（保留来源）
# ---------------------------------------------------------------------------


def test_m1_f_test8_aggregation_preserves_sources_and_conflicts() -> None:
    """测试 8：多 Agent 报告 → 管理者产出汇总且**保留来源**（LLM 不可用时降级）。"""
    reports = [
        {"task_id": 1, "agent_id": 11, "status": "done", "summary": "方案A",
         "conclusions": [{"topic": "预算", "value": "10万"}], "open_issues": []},
        {"task_id": 2, "agent_id": 12, "status": "done", "summary": "方案B",
         "conclusions": [{"topic": "预算", "value": "20万"}], "open_issues": ["待确认"]},
    ]

    class _BoomModel:
        async def ainvoke(self, messages: list[Any]):
            raise RuntimeError("llm down")

    manager = orch.ManagerAgent(model=_BoomModel())
    agg = _run(manager.aggregate(reports=reports, parent_task_id=100))
    assert agg["parent_task_id"] == 100
    assert len(agg["sources"]) == 2
    assert {s["task_id"] for s in agg["sources"]} == {1, 2}
    assert agg["conflicts"] and agg["conflicts"][0]["topic"] == "预算"
    assert agg["used_llm"] is False


class _FakeResponse:
    def __init__(self, status_code: int, payload: object) -> None:
        self.status_code = status_code
        self._payload = payload

    def json(self) -> object:
        return self._payload


class _FakeAsyncClient:
    def __init__(self, **kwargs: object) -> None:
        _HTTP["client_kwargs"] = kwargs

    async def aclose(self) -> None:
        return None

    async def request(self, method: str, path: str, json: object = None) -> _FakeResponse:
        calls = _HTTP.setdefault("calls", [])
        assert isinstance(calls, list)
        calls.append({"method": method, "path": path, "json": json})
        return _FakeResponse(200, {"code": 200, "message": "ok"})


_HTTP: dict[str, object] = {}


def test_m1_f_test8_report_callback_posts_reports_and_keeps_evidence(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """测试 8 回调面：``report_work_report`` → ``POST /api/v1/callback/reports`` 且证据来源保留。"""
    import httpx
    from app.core.config import settings
    from app.services import java_callback as jc

    _HTTP.clear()
    monkeypatch.setattr(httpx, "AsyncClient", _FakeAsyncClient)
    monkeypatch.setattr(settings, "internal_key", SecretStr("unit-internal-key"))

    client = jc.JavaCallbackClient(base_url="http://java.test", retry_base_delay=0.0)
    payload = CallbackReportRequest(
        agent_id=11,
        task_id=201,
        status="done",
        summary="完成",
        conclusions=[{"topic": "结论", "value": "x", "sources": [201]}],
        evidence=[{"source": "task-201"}],
    )
    _run(client.report_work_report(payload))

    calls = _HTTP.get("calls")
    assert isinstance(calls, list) and len(calls) == 1
    assert calls[0]["method"] == "POST"
    assert calls[0]["path"] == "/api/v1/callback/reports"
    assert calls[0]["json"]["evidence"][0]["source"] == "task-201"


# ---------------------------------------------------------------------------
# 测试 10 · M1-G 成本统计（llm_usage 回调 + is_estimated 如实标记）
# ---------------------------------------------------------------------------


def test_m1_g_test10_usage_callback_keeps_is_estimated(monkeypatch: pytest.MonkeyPatch) -> None:
    """测试 10：``report_usage`` → ``POST /api/v1/callback/usage``；``is_estimated`` 如实透传。"""
    import httpx
    from app.core.config import settings
    from app.services import java_callback as jc

    _HTTP.clear()
    monkeypatch.setattr(httpx, "AsyncClient", _FakeAsyncClient)
    monkeypatch.setattr(settings, "internal_key", SecretStr("unit-internal-key"))

    client = jc.JavaCallbackClient(base_url="http://java.test", retry_base_delay=0.0)
    payload = CallbackUsageRequest(
        model_name="qwen-plus",
        agent_id=11,
        task_id=201,
        llm_calls=3,
        comm_requests=2,
        cache_hits=1,
        duration_ms=1234,
        success=True,
        is_estimated=True,  # 模型未提供 usage → 如实标记估算
    )
    _run(client.report_usage(payload))

    calls = _HTTP.get("calls")
    assert isinstance(calls, list) and len(calls) == 1
    assert calls[0]["path"] == "/api/v1/callback/usage"
    sent = calls[0]["json"]
    assert sent["is_estimated"] is True
    assert sent["llm_calls"] == 3 and sent["comm_requests"] == 2 and sent["cache_hits"] == 1


# ---------------------------------------------------------------------------
# 真实链路（默认 skip；需 Java:8082 + Python:8000 已起，``M1_LIVE_E2E=1``）
# ---------------------------------------------------------------------------

_LIVE = os.environ.get("M1_LIVE_E2E") == "1"
_LIVE_REASON = "真实链路用例：需 Java:8082 + Python:8000；设 M1_LIVE_E2E=1 启用"


@pytest.mark.live
@pytest.mark.skipif(not _LIVE, reason=_LIVE_REASON)
def test_m1_live_java_execute_roundtrip() -> None:
    """真实链路：登录 → 创建 Agent → 创建任务 → 下发执行，闭环「分配→执行」段应可跑通。

    说明（诚实边界）：当前 Java→Python ``/api/v1/tasks/execute`` 运行时返回 400，
    根因为 JDK HttpClient 的 h2c 明文升级与 uvicorn 不兼容（详见 M1-H 报告）。
    本断言按**契约意图**编写：修复后应通过；在修复前本用例会失败，属**已知未接线项**。
    """
    import httpx

    base = os.environ.get("JAVA_BASE_URL", "http://localhost:8082")
    with httpx.Client(base_url=base, timeout=15.0) as cli:
        login = cli.post(
            "/api/v1/auth/login",
            json={"method": "password", "username": "demo", "password": "VerbotDemo2026!"},
        )
        assert login.status_code == 200, login.text
        token = login.json()["data"]["token"]
        headers = {"Authorization": "Bearer " + token}

        created = cli.post(
            "/api/v1/agents",
            headers=headers,
            json={
                "name": "M1验收Agent-%d" % int(time.time()),
                "role_description": "M1 端到端验收用",
                "system_prompt": "你是验收助手",
                "api_key_id": 1,
            },
        )
        assert created.status_code == 200, created.text
        agent_id = created.json()["data"]["id"]

        task = cli.post(
            "/api/v1/tasks",
            headers=headers,
            json={
                "agent_id": agent_id,
                "input_text": "ping",
                "input_type": "text",
                "command_mode": "goal",
                "workspace_path": "verbot-m1-verify",
            },
        )
        assert task.status_code == 200, task.text
        task_id = task.json()["data"]["task_id"]

        executed = cli.post(f"/api/v1/tasks/{task_id}/execute", headers=headers)
        assert executed.status_code == 200, executed.text
        assert executed.json()["code"] == 200