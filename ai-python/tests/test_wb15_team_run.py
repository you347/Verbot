"""WB-15 Stage C1 · 团队执行与汇总（Python）单测。

约定
----
- 全程 fake：不连 MySQL/Redis、不调真实 Java、不发 LLM；probe/callback 全部注入。
- 覆盖：请求校验矩阵（成员数/重复/未知依赖/环/自环/worktree 不支持/预算非正）、
  flag 关闭、端点幂等、依赖顺序、同 Agent 串行、并发上限、非 critical 失败 → partial
  + 下游 blocked、critical 失败 → error、成员预算耗尽 → error（不得 done）、
  execute 4xx → error、run ended 但任务终态缺失 → error（不伪造 done）、
  父 1800s 总超时 → 剩余成员 timeout + 父 partial、父 stop → cancelled（汇总不写
  done）且不重复取消、600s 超时、Java 内部执行端点客户端（x-internal-key/path/4xx）。

运行方式
--------
    py -3.14 -m pytest tests/test_wb15_team_run.py -v
"""

from __future__ import annotations

import asyncio
import sys
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest
from fastapi.testclient import TestClient
from pydantic import SecretStr

AI_PYTHON_DIR = Path(__file__).resolve().parents[1]
if str(AI_PYTHON_DIR) not in sys.path:
    sys.path.insert(0, str(AI_PYTHON_DIR))

from app.core import orchestrator  # noqa: E402
from app.core.config import settings  # noqa: E402
from app.main import app  # noqa: E402
from app.schemas.common import ApiError, ErrorCode  # noqa: E402
from app.schemas.internal import TeamRunRequest  # noqa: E402
from app.services import team_run as team_run_mod  # noqa: E402
from app.services.team_run import (  # noqa: E402
    TeamRunJavaClient,
    TeamRunMember,
    parse_team_run_request,
    run_team_task,
    start_team_run,
    team_run_active,
)

PATH = "/api/v1/internal/tasks/7001/team-run"
KEY = "wb15-internal-key"
HEADERS = {"X-Internal-Key": KEY}


def _member(task_id: int, *, agent_id: int | None = None, run_id: str | None = None,
            depends_on: tuple[int, ...] = (), critical: bool = False) -> TeamRunMember:
    return TeamRunMember(
        task_id=task_id,
        run_id=run_id or f"run-{task_id}",
        agent_id=agent_id or (100 + task_id),
        key=f"m{task_id}",
        role="worker",
        depends_on=depends_on,
        critical=critical,
    )


def _req(members: list[dict[str, Any]], *, parent: int = 7001, user: int = 1) -> TeamRunRequest:
    return TeamRunRequest.model_validate(
        {
            "parent_task_id": parent,
            "parent_agent_id": parent,
            "user_id": user,
            "members": members,
        }
    )


class _Sink:
    """收集 runner 的回调（父/成员/工作简报）。"""

    def __init__(self) -> None:
        self.parent: list[dict[str, Any]] = []
        self.members: list[dict[str, Any]] = []
        self.reports: list[dict[str, Any]] = []
        self.cancelled: list[int] = []

    async def report_parent(self, parent_task_id: int, *, status: str,
                            result_summary: str | None, run_id: str | None = None) -> None:
        self.parent.append(
            {"task_id": parent_task_id, "status": status,
             "result_summary": result_summary, "run_id": run_id}
        )

    async def report_member(self, member: TeamRunMember, *, status: str,
                            result_summary: str | None,
                            error_message: str | None = None) -> None:
        self.members.append(
            {"task_id": member.task_id, "status": status,
             "result_summary": result_summary, "error_message": error_message}
        )

    async def report_work_report(self, **kwargs: Any) -> None:
        self.reports.append(kwargs)


def _run(coro):
    return asyncio.run(coro)


# ---------------------------------------------------------------------------
# 请求解析 / flag
# ---------------------------------------------------------------------------


def test_parse_accepts_plan_with_dependency() -> None:
    task_id, user_id, members = parse_team_run_request(
        _req([
            {"task_id": 11, "run_id": "r11", "agent_id": 1, "key": "m1"},
            {"task_id": 12, "run_id": "r12", "agent_id": 2, "key": "m2",
             "depends_on": [11]},
        ])
    )
    assert (task_id, user_id) == (7001, 1)
    assert [m.task_id for m in members] == [11, 12]
    assert members[1].depends_on == (11,)


@pytest.mark.parametrize(
    "payload, reason",
    [
        ({"members": []}, "members_empty"),
        (
            {"members": [{"task_id": i, "run_id": f"r{i}", "agent_id": i} for i in range(1, 6)]},
            "members_limit",
        ),
        (
            {"members": [
                {"task_id": 11, "run_id": "r11", "agent_id": 1},
                {"task_id": 11, "run_id": "r12", "agent_id": 2},
            ]},
            "重复",
        ),
        (
            {"members": [
                {"task_id": 11, "run_id": "r11", "agent_id": 1},
                {"task_id": 12, "run_id": "r12", "agent_id": 2, "depends_on": [99]},
            ]},
            "unknown_dependency",
        ),
        (
            {"members": [{"task_id": 11, "run_id": "r11", "agent_id": 1, "depends_on": [11]}]},
            "cycle",
        ),
        (
            {"members": [
                {"task_id": 11, "run_id": "r11", "agent_id": 1, "depends_on": [13]},
                {"task_id": 12, "run_id": "r12", "agent_id": 2, "depends_on": [11]},
                {"task_id": 13, "run_id": "r13", "agent_id": 3, "depends_on": [12]},
            ]},
            "cycle",
        ),
        (
            {"members": [{"task_id": 11, "run_id": "r11", "agent_id": 1, "isolation": "worktree"}]},
            "team_isolation_unsupported",
        ),
        (
            {"members": [{"task_id": 11, "run_id": "  ", "agent_id": 1}]},
            "run_id",
        ),
    ],
)
def test_parse_rejections(payload: dict[str, Any], reason: str) -> None:
    with pytest.raises(ApiError) as info:
        parse_team_run_request(_req(payload["members"]))
    assert info.value.http_status == 400
    assert reason in info.value.message


def test_start_rejects_when_flag_off(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(settings, "ag_team_enabled", False)
    with pytest.raises(ApiError) as info:
        start_team_run(_req([{"task_id": 11, "run_id": "r11", "agent_id": 1}]))
    assert info.value.message.startswith("team_disabled")


def test_endpoint_mismatched_parent_and_flag(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(settings, "internal_key", SecretStr(KEY))
    monkeypatch.setattr(settings, "ag_team_enabled", False)
    with TestClient(app) as client:
        body = {
            "parent_task_id": 7002,
            "user_id": 1,
            "members": [{"task_id": 11, "run_id": "r11", "agent_id": 1}],
        }
        mismatch = client.post(PATH, headers=HEADERS, json=body)
        assert mismatch.status_code == 400
        assert "parent_task_id" in mismatch.json()["message"]

        body["parent_task_id"] = 7001
        disabled = client.post(PATH, headers=HEADERS, json=body)
        assert disabled.status_code == 400
        assert "team_disabled" in disabled.json()["message"]


def test_endpoint_second_call_is_idempotent(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(settings, "internal_key", SecretStr(KEY))
    monkeypatch.setattr(settings, "ag_team_enabled", True)
    gate = asyncio.Event()
    started: list[dict[str, Any]] = []

    async def fake_runner(**kwargs: Any) -> dict[str, Any]:
        started.append(kwargs)
        await gate.wait()
        return {"status": "done"}

    monkeypatch.setattr(team_run_mod, "_runner_factory", fake_runner)
    body = {
        "parent_task_id": 7001,
        "user_id": 1,
        "members": [{"task_id": 11, "run_id": "r11", "agent_id": 1}],
    }
    with TestClient(app) as client:
        first = client.post(PATH, headers=HEADERS, json=body)
        assert first.status_code == 200
        assert first.json()["data"]["already_running"] is False
        assert team_run_active(7001) is True

        second = client.post(PATH, headers=HEADERS, json=body)
        assert second.status_code == 200
        assert second.json()["data"]["already_running"] is True
        assert len(started) == 1
        gate.set()


# ---------------------------------------------------------------------------
# 调度语义
# ---------------------------------------------------------------------------


def test_dependency_order_same_agent_serial_and_concurrency_cap() -> None:
    order: list[int] = []
    active: list[int] = []
    peak = {"value": 0}

    async def probe(member: TeamRunMember) -> dict[str, Any]:
        order.append(member.task_id)
        active.append(member.task_id)
        peak["value"] = max(peak["value"], len(active))
        await asyncio.sleep(0)
        active.remove(member.task_id)
        return {"run_state": "ended", "task_status": "done", "result_summary": "ok"}

    limits = orchestrator.SchedulerLimits(max_concurrent=2, max_concurrent_per_agent=1)
    members = [
        _member(11, agent_id=1),
        _member(12, agent_id=1),  # 同 Agent → 串行
        _member(13, agent_id=3, depends_on=(11,)),
        _member(14, agent_id=4),
    ]
    sink = _Sink()
    result = _run(
        run_team_task(
            parent_task_id=7101,
            user_id=1,
            members=members,
            limits=limits,
            probe=probe,
            report_member=sink.report_member,
            report_parent=sink.report_parent,
            report_work_report=sink.report_work_report,
            sleep=asyncio.sleep,
        )
    )
    assert result["status"] == "done"
    assert peak["value"] <= 2
    assert order.index(11) < order.index(13)  # 依赖顺序
    assert order.index(11) < order.index(12)  # 同 Agent 串行
    assert sink.parent[-1]["status"] == "done"
    assert sink.reports[-1]["status"] == "done"


def test_non_critical_failure_partial_and_downstream_blocked() -> None:
    async def probe(member: TeamRunMember) -> dict[str, Any]:
        if member.task_id == 11:
            return {"run_state": "ended", "task_status": "error",
                    "error_message": "boom"}
        return {"run_state": "ended", "task_status": "done", "result_summary": "ok"}

    members = [
        _member(11, agent_id=1),
        _member(12, agent_id=2, depends_on=(11,)),
        _member(13, agent_id=3),
    ]
    sink = _Sink()
    result = _run(
        run_team_task(
            parent_task_id=7102,
            user_id=1,
            members=members,
            probe=probe,
            report_member=sink.report_member,
            report_parent=sink.report_parent,
            report_work_report=sink.report_work_report,
            sleep=asyncio.sleep,
        )
    )
    assert result["status"] == "done"
    assert result["partial"] is True
    assert 12 in result["blocked"]
    assert sink.parent[-1]["status"] == "done"
    assert "partial" in (sink.parent[-1]["result_summary"] or "")
    assert sink.reports[-1]["status"] == "partial"
    blocked_report = [m for m in sink.members if m["task_id"] == 12]
    assert blocked_report and blocked_report[0]["status"] == "error"
    assert "blocked" in (blocked_report[0]["error_message"] or "")


def test_critical_failure_sets_parent_error() -> None:
    async def probe(member: TeamRunMember) -> dict[str, Any]:
        if member.task_id == 12:
            return {"run_state": "ended", "task_status": "error",
                    "error_message": "critical boom"}
        return {"run_state": "ended", "task_status": "done", "result_summary": "ok"}

    sink = _Sink()
    result = _run(
        run_team_task(
            parent_task_id=7103,
            user_id=1,
            members=[_member(11, agent_id=1), _member(12, agent_id=2, critical=True)],
            probe=probe,
            report_member=sink.report_member,
            report_parent=sink.report_parent,
            report_work_report=sink.report_work_report,
            sleep=asyncio.sleep,
        )
    )
    assert result["status"] == "error"
    assert sink.parent[-1]["status"] == "error"
    assert sink.reports[-1]["status"] == "failed"
    assert "critical" in sink.parent[-1]["result_summary"]


def test_member_budget_parse_passthrough_and_positive() -> None:
    """成员 budget 原样保留（回显，不重复分配）；非正预算明确拒绝。"""
    _, _, members = parse_team_run_request(
        _req([
            {"task_id": 11, "run_id": "r11", "agent_id": 1, "budget": 100},
            {"task_id": 12, "run_id": "r12", "agent_id": 2, "budget": 200},
        ])
    )
    assert [member.budget for member in members] == [100, 200]
    for bad in (0, -5):
        with pytest.raises(ApiError) as info:
            parse_team_run_request(
                _req([{"task_id": 11, "run_id": "r11", "agent_id": 1, "budget": bad}])
            )
        assert info.value.http_status == 400
        assert "budget" in info.value.message


def test_member_budget_exhausted_error_partial_and_downstream_blocked() -> None:
    """成员预算耗尽（task error）→ 成员不得 done；非 critical → 父 partial + 下游 blocked。"""

    async def probe(member: TeamRunMember) -> dict[str, Any]:
        if member.task_id == 11:
            return {
                "run_state": "ended",
                "task_status": "error",
                "error_message": "子 run token 预算已用尽（budget_exceeded）",
            }
        return {"run_state": "ended", "task_status": "done", "result_summary": "ok"}

    member11 = _member(11, agent_id=1)
    member11.budget = 100
    member12 = _member(12, agent_id=2, depends_on=(11,))
    member12.budget = 200
    sink = _Sink()
    result = _run(
        run_team_task(
            parent_task_id=7107,
            user_id=1,
            members=[member11, member12],
            probe=probe,
            report_member=sink.report_member,
            report_parent=sink.report_parent,
            report_work_report=sink.report_work_report,
            sleep=asyncio.sleep,
        )
    )
    statuses = {item["task_id"]: item["status"] for item in result["members"]}
    assert statuses == {11: "error", 12: "error"}
    assert result["status"] == "done"
    assert result["partial"] is True
    assert 12 in result["blocked"]
    assert any(
        "budget_exceeded" in (issue.get("reason") or "")
        for issue in result["open_issues"]
    )
    assert sink.reports[-1]["status"] == "partial"
    assert "partial" in (sink.parent[-1]["result_summary"] or "")


def test_probe_4xx_marks_member_error_not_done() -> None:
    """Java execute 4xx（授权缺失/被拒）按成员失败收口，不得记 done。"""

    async def probe(member: TeamRunMember) -> dict[str, Any]:
        if member.task_id == 11:
            raise ApiError(
                ErrorCode.PARAM_INVALID, "mandate_missing：授权已撤销", http_status=400
            )
        return {"run_state": "ended", "task_status": "done", "result_summary": "ok"}

    sink = _Sink()
    result = _run(
        run_team_task(
            parent_task_id=7108,
            user_id=1,
            members=[_member(11, agent_id=1), _member(12, agent_id=2, depends_on=(11,))],
            probe=probe,
            report_member=sink.report_member,
            report_parent=sink.report_parent,
            report_work_report=sink.report_work_report,
            sleep=asyncio.sleep,
        )
    )
    statuses = {item["task_id"]: item["status"] for item in result["members"]}
    assert statuses[11] == "error"
    assert statuses[12] == "error"
    assert "done" not in statuses.values()
    assert result["partial"] is True
    assert sink.reports[-1]["status"] == "partial"


def test_run_ended_without_terminal_task_status_not_done() -> None:
    """run 已 ended 但任务终态缺失/非终态 → 不得伪造 done（按 error 收口）。"""

    async def probe(member: TeamRunMember) -> dict[str, Any]:
        return {"run_state": "ended", "task_status": "executing"}

    sink = _Sink()
    result = _run(
        run_team_task(
            parent_task_id=7109,
            user_id=1,
            members=[_member(11, agent_id=1)],
            probe=probe,
            report_member=sink.report_member,
            report_parent=sink.report_parent,
            report_work_report=sink.report_work_report,
            sleep=asyncio.sleep,
        )
    )
    assert result["members"][0]["status"] == "error"
    assert result["status"] == "done"
    assert result["partial"] is True
    assert sink.reports[-1]["status"] == "partial"


def test_parent_timeout_marks_remaining_members_timeout() -> None:
    """父 1800s 总预算耗尽：剩余成员 timeout，父 partial（C-D9 非 critical），不伪造 done。"""
    clock = {"now": 1000.0}
    cancelled: list[int] = []

    def time_source() -> float:
        return clock["now"]

    async def probe(member: TeamRunMember) -> dict[str, Any]:
        clock["now"] += 1900.0
        return {"run_state": "ended", "task_status": "done", "result_summary": "ok"}

    async def cancel_member(member: TeamRunMember) -> None:
        cancelled.append(member.task_id)

    sink = _Sink()
    result = _run(
        run_team_task(
            parent_task_id=7110,
            user_id=1,
            members=[_member(11, agent_id=1), _member(12, agent_id=2)],
            limits=orchestrator.SchedulerLimits(
                max_concurrent=1, task_timeout_seconds=10000
            ),
            probe=probe,
            cancel_member=cancel_member,
            report_member=sink.report_member,
            report_parent=sink.report_parent,
            report_work_report=sink.report_work_report,
            sleep=lambda _s: asyncio.sleep(0),
            time_source=time_source,
        )
    )
    statuses = {item["task_id"]: item["status"] for item in result["members"]}
    assert statuses[11] == "done"
    assert statuses[12] == "timeout"
    assert result["status"] == "done"
    assert result["partial"] is True
    assert cancelled == [12]
    assert sink.reports[-1]["status"] == "partial"


def test_parent_run_id_and_heartbeat_survive_summary(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """R-10J：父 run 心跳覆盖汇总/上报阶段（成员全终态后仍存活），结束后才注销。"""
    monkeypatch.setattr(orchestrator, "_run_heartbeat_tasks", {})
    started: list[tuple[int, str]] = []

    async def fake_loop(task_id: int, run_id: str) -> None:
        started.append((task_id, run_id))
        await asyncio.Event().wait()

    monkeypatch.setattr(orchestrator, "_run_heartbeat_loop_for", fake_loop)

    alive_at_report: list[bool] = []

    async def probe(member: TeamRunMember) -> dict[str, Any]:
        return {"run_state": "ended", "task_status": "done", "result_summary": "ok"}

    sink = _Sink()

    async def report_parent(parent_task_id: int, *, status: str,
                            result_summary: str | None, run_id: str | None = None) -> None:
        # 汇总上报时父 ctx（含心跳）必须还在，否则 Java 会按 run 心跳判失联
        alive_at_report.append(orchestrator.get_run_context(parent_task_id) is not None)
        await sink.report_parent(parent_task_id, status=status,
                                 result_summary=result_summary, run_id=run_id)

    result = _run(
        run_team_task(
            parent_task_id=7105,
            user_id=1,
            members=[_member(11, agent_id=1)],
            parent_run_id="run-parent-7105",
            probe=probe,
            report_parent=report_parent,
            report_work_report=sink.report_work_report,
            sleep=asyncio.sleep,
        )
    )
    assert result["status"] == "done"
    assert started == [(7105, "run-parent-7105")]
    assert alive_at_report == [True]
    assert sink.parent[-1]["run_id"] == "run-parent-7105"
    assert orchestrator.get_run_context(7105) is None


def test_parent_stop_cancels_without_duplicate_cancel() -> None:
    cancelled_calls: list[int] = []

    async def probe(member: TeamRunMember) -> dict[str, Any]:
        ctx = orchestrator.get_run_context(7104)
        assert ctx is not None
        ctx.cancelled = True  # 模拟用户 stop 父任务
        return {"run_state": "running", "task_status": "executing"}

    async def cancel_member(member: TeamRunMember) -> None:
        cancelled_calls.append(member.task_id)

    sink = _Sink()
    result = _run(
        run_team_task(
            parent_task_id=7104,
            user_id=1,
            members=[_member(11, agent_id=1), _member(12, agent_id=2)],
            probe=probe,
            cancel_member=cancel_member,
            report_member=sink.report_member,
            report_parent=sink.report_parent,
            report_work_report=sink.report_work_report,
            sleep=asyncio.sleep,
        )
    )
    assert result["status"] == "cancelled"
    assert sink.parent[-1]["status"] == "cancelled"
    # 取消不是完成，团队工作简报不得写成 done（未伪造完成）
    assert sink.reports[-1]["status"] == "partial"
    # 父取消后成员必须回调 Java 收口（否则子任务停在 executing/pending）
    assert any(m["status"] == "cancelled" for m in sink.members)
    # 既有级联负责取消；runner 不重复取消
    assert cancelled_calls == []
    assert orchestrator.get_run_context(7104) is None


def test_member_timeout_marks_timeout_and_cancels_once() -> None:
    cancelled_calls: list[int] = []

    async def probe(member: TeamRunMember) -> dict[str, Any]:
        return {"run_state": "running", "task_status": "executing"}

    async def cancel_member(member: TeamRunMember) -> None:
        cancelled_calls.append(member.task_id)

    sink = _Sink()
    result = _run(
        run_team_task(
            parent_task_id=7105,
            user_id=1,
            members=[_member(11, agent_id=1, critical=True)],
            limits=orchestrator.SchedulerLimits(task_timeout_seconds=0.05),
            probe=probe,
            cancel_member=cancel_member,
            report_member=sink.report_member,
            report_parent=sink.report_parent,
            report_work_report=sink.report_work_report,
            sleep=lambda _s: asyncio.sleep(0.01),
        )
    )
    assert result["status"] == "error"
    assert result["members"][0]["status"] == "timeout"
    assert cancelled_calls == [11]
    assert sink.parent[-1]["status"] == "error"


def test_timeout_enforced_by_scheduler_tick_path() -> None:
    """tick 路径：Probe 立即返回但时间已耗尽 → timeout（不重复回调成员终态）。"""

    async def probe(member: TeamRunMember) -> dict[str, Any]:
        await asyncio.sleep(0.06)
        return {"run_state": "running", "task_status": "executing"}

    sink = _Sink()
    result = _run(
        run_team_task(
            parent_task_id=7106,
            user_id=1,
            members=[_member(11, agent_id=1), _member(12, agent_id=2)],
            limits=orchestrator.SchedulerLimits(task_timeout_seconds=0.05),
            probe=probe,
            report_member=sink.report_member,
            report_parent=sink.report_parent,
            report_work_report=sink.report_work_report,
            sleep=lambda _s: asyncio.sleep(0.005),
        )
    )
    statuses = {item["task_id"]: item["status"] for item in result["members"]}
    assert set(statuses.values()) == {"timeout"}


# ---------------------------------------------------------------------------
# Java 内部执行端点客户端
# ---------------------------------------------------------------------------


def test_java_execute_client_request_shape(monkeypatch: pytest.MonkeyPatch) -> None:
    import json

    import httpx

    monkeypatch.setattr(settings, "internal_key", SecretStr(KEY))
    captured: dict[str, Any] = {}

    def handler(request: httpx.Request) -> httpx.Response:
        captured["path"] = request.url.path
        captured["key"] = request.headers.get("X-Internal-Key")
        captured["body"] = json.loads(request.content)
        return httpx.Response(
            200,
            json={"code": 200, "message": "ok",
                  "data": {"run_state": "running", "task_status": "executing"}},
        )

    client = httpx.AsyncClient(
        base_url="http://java.test", transport=httpx.MockTransport(handler)
    )
    result = _run(
        TeamRunJavaClient(base_url="http://java.test", client=client)
        .execute_run(
            11,
            "run-11",
            permission_mode="read_only",
            approval_task_id=7001,
        )
    )
    assert captured == {
        "path": "/api/v1/internal/tasks/11/runs/run-11/execute",
        "key": KEY,
        "body": {"permission_mode": "read_only", "approval_task_id": 7001},
    }
    assert result["run_state"] == "running"


def test_java_execute_client_maps_4xx_to_api_error(monkeypatch: pytest.MonkeyPatch) -> None:
    import httpx

    monkeypatch.setattr(settings, "internal_key", SecretStr(KEY))

    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            403,
            json={"code": 403, "message": "mandate_missing",
                  "data": {"reason_code": "mandate_missing"}},
        )

    client = httpx.AsyncClient(
        base_url="http://java.test", transport=httpx.MockTransport(handler)
    )
    with pytest.raises(ApiError) as info:
        _run(
            TeamRunJavaClient(base_url="http://java.test", client=client)
            .execute_run(11, "run-11")
        )
    assert info.value.http_status == 400
    assert "mandate_missing" in info.value.message


def test_default_probe_passes_member_permission_and_parent_approval(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """默认 probe 调 Java execute 时带成员 permission_mode + 父任务审批归属。"""
    calls: list[dict[str, Any]] = []

    class FakeJavaClient:
        def __init__(self, *args: Any, **kwargs: Any) -> None:
            pass

        async def execute_run(self, task_id: int, run_id: str, *,
                              permission_mode: Any = None,
                              approval_task_id: Any = None) -> dict[str, Any]:
            calls.append({
                "task_id": task_id,
                "run_id": run_id,
                "permission_mode": permission_mode,
                "approval_task_id": approval_task_id,
            })
            return {"run_state": "ended", "task_status": "done",
                    "result_summary": "ok"}

    monkeypatch.setattr(team_run_mod, "TeamRunJavaClient", FakeJavaClient)
    member = _member(11)
    member.permission_mode = "read_only"
    sink = _Sink()
    result = _run(
        run_team_task(
            parent_task_id=7001,
            user_id=1,
            members=[member],
            report_member=sink.report_member,
            report_parent=sink.report_parent,
            report_work_report=sink.report_work_report,
            sleep=asyncio.sleep,
        )
    )
    assert result["status"] == "done"
    assert calls == [{
        "task_id": 11,
        "run_id": "run-11",
        "permission_mode": "read_only",
        "approval_task_id": 7001,
    }]