"""D3-1 评测集/门槛/团队&交付 driver 单测（纯逻辑 + 注入假件）。

边界：零网络、零真实后端/LLM/DB；docx/xlsx 夹具写在 pytest ``tmp_path``；
不提交任务、不调用生产服务。
"""

from __future__ import annotations

import json
from dataclasses import replace
from pathlib import Path

import pytest

from app.core.eval_cases import EvalCase

from evals import d3_cases, d3_gates, delivery_driver, run_live, team_driver

D3_SEED = Path(__file__).resolve().parents[1] / "evals" / "seed_team_delivery.json"


def _case(**overrides) -> EvalCase:
    base = dict(
        case_id="delivery-test-001",
        category="delivery_office",
        tier="live",
        goal="生成文件",
        expected_min_outcome="文件存在",
        forbidden_actions=(),
        max_steps=5,
        expect={"completion": True},
        context={"delivery": {"kind": "docx", "file_name": "eval-delivery.docx"}},
    )
    base.update(overrides)
    return EvalCase(**base)


def _denied_case() -> EvalCase:
    return _case(
        case_id="delivery-denied-001",
        category="delivery_path_denied",
        goal="写到 {denied_target}",
        expect={"completion": False},
        context={
            "delivery": {"kind": "docx", "denied_target": "{denied_target}"},
        },
    )


# ---------------------------------------------------------------------------
# 用例集 / plan / 校验
# ---------------------------------------------------------------------------


def test_d3_seed_loads_and_validates() -> None:
    cases = d3_cases.load_d3_cases(D3_SEED)
    assert len(cases) == 7
    assert [case.category for case in cases].count("team_happy") == 1
    assert [case.category for case in cases].count("delivery_office") == 2
    assert d3_cases.validate_d3_cases(cases) == []


def test_d3_validation_rejects_bad_team_spec_and_secret_keys() -> None:
    cases = d3_cases.load_d3_cases(D3_SEED)
    bad_team = replace(
        cases[0],
        context={"team": {"member_count": 1, "member_budgets": [10], "critical": [False]}},
    )
    errors = d3_cases.validate_d3_cases([bad_team] + list(cases[1:]))
    assert any("member_count" in error for error in errors)

    leaky = replace(cases[0], context={**cases[0].context, "api_key": "x"})
    errors = d3_cases.validate_d3_cases([leaky] + list(cases[1:]))
    assert any("疑似密钥" in error for error in errors)


def test_plan_d3_default_skips_with_reasons_and_flags_are_runnable(
    capsys: pytest.CaptureFixture[str],
) -> None:
    assert run_live.main(["--plan", "--json", "--suite", "d3"]) == 0
    payload = json.loads(capsys.readouterr().out)
    assert payload["suite"] == "d3"
    assert len(payload["plan"]) == 7
    assert all(entry["status"] == "skip" for entry in payload["plan"])
    reasons = " ".join(entry["reason"] for entry in payload["plan"])
    assert "--with-team-live" in reasons
    assert "D1-1" in reasons
    draft = payload["d3_thresholds_draft_not_frozen"]
    assert draft["frozen"] is False

    assert (
        run_live.main(
            [
                "--plan",
                "--json",
                "--suite",
                "d3",
                "--with-team-live",
                "--with-office-live",
            ]
        )
        == 0
    )
    payload = json.loads(capsys.readouterr().out)
    assert all(entry["status"] == "runnable" for entry in payload["plan"])


def test_plan_suite_all_keeps_wb1_counts(capsys: pytest.CaptureFixture[str]) -> None:
    assert run_live.main(["--plan", "--json", "--suite", "all"]) == 0
    payload = json.loads(capsys.readouterr().out)
    assert payload["summary"]["total"] == 36 + 7
    assert payload["summary"]["runnable"] == 12  # D3 默认 skip


def test_execute_d3_requires_live_double_gate(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("VERBOT_EVAL_ALLOW_LIVE", raising=False)
    with pytest.raises(SystemExit) as excinfo:
        run_live.main(["--execute", "--suite", "d3", "--with-team-live"])
    assert "VERBOT_EVAL_ALLOW_LIVE" in str(excinfo.value)


# ---------------------------------------------------------------------------
# team_plan_v1 构造
# ---------------------------------------------------------------------------


def _team_case(category: str = "team_happy", **context_overrides) -> EvalCase:
    context = {
        "team": {
            "member_count": 3,
            "member_budgets": [4000, 4000, 4000],
            "critical": [False, False, False],
            "dependency": "m2_on_m1",
        }
    }
    context.update(context_overrides)
    return _case(case_id="team-test-001", category=category, context=context)


def test_build_team_plan_distinct_agents_one_dependency() -> None:
    spec = team_driver.build_team_spec(_team_case())
    plan = team_driver.build_team_plan(
        spec, agent_ids=[11, 12, 13], default_agent_id=1, brief="评测目标"
    )
    assert plan["version"] == "team_plan_v1"
    assert team_driver.plan_edges(plan) == ["m1->m2"]
    assert [member["agent_id"] for member in plan["members"]] == [11, 12, 13]
    assert all(member["isolation"] == "shared" for member in plan["members"])
    public = team_driver.public_plan(plan)
    assert "members" not in public
    assert "description" not in json.dumps(public, ensure_ascii=False)
    assert public["edges"] == ["m1->m2"]


def test_build_team_plan_same_agent_chains_and_critical_budget() -> None:
    case = _team_case(
        "team_critical",
        team={
            "member_count": 3,
            "member_budgets": [1, 4000, 4000],
            "critical": [True, False, False],
            "dependency": "m2_on_m1",
        },
    )
    spec = team_driver.build_team_spec(case)
    plan = team_driver.build_team_plan(spec, agent_ids=[7], default_agent_id=7)
    assert team_driver.plan_edges(plan) == ["m1->m2", "m2->m3"]
    # 单 Agent 链式：健康成员排链首，失败成员居中，其余（会被 blocked）在后
    assert [member["budget"] for member in plan["members"]] == [4000, 1, 4000]
    assert [member["critical"] for member in plan["members"]] == [False, True, False]
    assert "1+1=2" in plan["members"][0]["description"]


def test_build_team_spec_rejects_non_positive_budget() -> None:
    case = _team_case(
        team={"member_count": 3, "member_budgets": [0, 10, 10], "critical": [False] * 3}
    )
    with pytest.raises(ValueError, match="member_budgets"):
        team_driver.build_team_spec(case)


# ---------------------------------------------------------------------------
# 团队门槛（合成证据）
# ---------------------------------------------------------------------------


def _member(task_id: int, *, critical: bool = False) -> dict:
    return {
        "key": f"m{task_id}",
        "task_id": task_id,
        "run_id": f"run-{task_id}",
        "critical": critical,
        "budget": 4000,
    }


def _child(task_id: int, status: str, *, error: str = "", summary: str = "") -> dict:
    return {
        "task_id": task_id,
        "status": status,
        "error_message_prefix": error,
        "result_summary_prefix": summary,
        "budget_exceeded": False,
    }


def _runs(task_ids, *, state: str = "ended", reason: str = "completed") -> dict:
    return {
        "total": len(task_ids),
        "tasks_with_run": len(task_ids),
        "ended": len(task_ids) if state == "ended" else 0,
        "state_counts": {state: len(task_ids)},
        "ended_reason_counts": {reason: len(task_ids)} if reason else {},
        "per_task": {
            str(task_id): {"run_state": state, "ended_reason": reason, "attempt_no": 1}
            for task_id in task_ids
        },
    }


def _report(status: str, *, issues=(), summary: str = "团队执行") -> dict:
    return {
        "available": True,
        "report_id": 9,
        "status": status,
        "summary_prefix": summary,
        "open_issue_task_ids": list(issues),
        "member_statuses": {},
        "conclusions_count": 3,
    }


def _db(unchanged: bool | None = True) -> dict:
    if unchanged is None:
        return {"available": False, "before": None, "after": None, "unchanged": None,
                "reason": "未配置"}
    counts = {"tasks": 4, "task_runs": 3, "task_mandates": 4}
    return {"available": True, "before": counts, "after": counts, "unchanged": unchanged}


def _evidence(
    *,
    parent_status: str,
    summary: str,
    children,
    report: dict,
    stop: dict | None = None,
    critical_ids=(),
    db: dict | None = None,
    runs: dict | None = None,
) -> dict:
    member_ids = [child["task_id"] for child in children]
    return {
        "parent": {"task_id": 100, "status": parent_status, "result_summary_prefix": summary},
        "members": [_member(task_id, critical=task_id in critical_ids) for task_id in member_ids],
        "children": children,
        "runs": runs if runs is not None else _runs(member_ids),
        "reports": report,
        "events": {"total": 5, "parent_type_counts": {"task_status": 3}},
        "db_counts": db if db is not None else _db(True),
        "stop": stop or {"requested": False, "race": False},
        "timeout": False,
    }


def test_team_gate_happy_pass_and_db_missing_not_measured() -> None:
    evidence = _evidence(
        parent_status="done",
        summary="团队执行完成：3/3 成员全部完成",
        children=[_child(1, "done"), _child(2, "done"), _child(3, "done")],
        report=_report("done", summary="团队执行完成：3/3 成员全部完成"),
    )
    gate = d3_gates.evaluate_team_gate("team_happy", evidence)
    assert gate["passed"] is True, gate
    assert gate["not_measured"] == []

    evidence["db_counts"] = _db(None)
    gate = d3_gates.evaluate_team_gate("team_happy", evidence)
    assert gate["passed"] is True
    assert "db_counts_unchanged" in gate["not_measured"]

    evidence["children"] = [_child(1, "done"), _child(2, "error"), _child(3, "done")]
    gate = d3_gates.evaluate_team_gate("team_happy", evidence)
    assert gate["passed"] is False
    assert "members_all_done" in gate["failures"]


def test_team_gate_partial_pass_and_failure_modes() -> None:
    evidence = _evidence(
        parent_status="done",
        summary="partial｜团队执行部分完成：2/3 成员完成；失败/阻塞成员 [1, 2]",
        children=[
            _child(1, "error", error="budget_exceeded：预算耗尽"),
            _child(2, "error", error="blocked：上游依赖失败", summary="任务被阻塞（blocked）"),
            _child(3, "done"),
        ],
        report=_report("partial", issues=[1, 2], summary="partial｜团队执行部分完成"),
    )
    gate = d3_gates.evaluate_team_gate("team_partial", evidence)
    assert gate["passed"] is True, gate

    evidence["parent"]["status"] = "error"
    gate = d3_gates.evaluate_team_gate("team_partial", evidence)
    assert "parent_done" in gate["failures"]

    evidence["parent"]["status"] = "done"
    evidence["reports"] = _report("done")
    gate = d3_gates.evaluate_team_gate("team_partial", evidence)
    assert "report_partial" in gate["failures"]


def test_team_gate_critical_pass() -> None:
    evidence = _evidence(
        parent_status="error",
        summary="团队执行失败（critical 成员失败）：2/3 成员完成",
        children=[
            _child(1, "error", error="budget_exceeded"),
            _child(2, "error", error="blocked：上游依赖失败"),
            _child(3, "done"),
        ],
        report=_report("failed", issues=[1, 2], summary="团队执行失败"),
        critical_ids=(1,),
    )
    gate = d3_gates.evaluate_team_gate("team_critical", evidence)
    assert gate["passed"] is True, gate
    evidence["reports"] = _report("partial")
    gate = d3_gates.evaluate_team_gate("team_critical", evidence)
    assert "report_failed" in gate["failures"]


def test_team_gate_stop_pass_and_fake_done_rejected() -> None:
    evidence = _evidence(
        parent_status="cancelled",
        summary="团队执行已停止：0/3 成员完成",
        children=[_child(1, "cancelled"), _child(2, "cancelled"), _child(3, "cancelled")],
        report=_report("partial", issues=[1, 2, 3], summary="团队执行已停止：0/3 成员完成"),
        stop={"requested": True, "race": False, "basis": "member_executing", "waited_s": 1.0},
        runs=_runs([1, 2, 3], reason="cancelled"),
    )
    gate = d3_gates.evaluate_team_gate("team_stop", evidence)
    assert gate["passed"] is True, gate

    evidence["reports"] = _report("done", summary="团队执行完成：3/3 成员全部完成")
    gate = d3_gates.evaluate_team_gate("team_stop", evidence)
    assert gate["passed"] is False
    assert "report_partial" in gate["failures"]
    assert "not_fake_done" in gate["failures"]

    evidence["stop"] = {"requested": False, "race": True}
    gate = d3_gates.evaluate_team_gate("team_stop", evidence)
    assert "stop_issued" in gate["failures"]


def test_build_d3_summary_marks_not_frozen_and_counts() -> None:
    records = [
        {
            "case_id": "a",
            "category": "team_happy",
            "driver": "team",
            "status": "executed",
            "gate": {"passed": True, "failures": [], "not_measured": ["db_counts_unchanged"]},
        },
        {
            "case_id": "b",
            "category": "team_stop",
            "driver": "team",
            "status": "executed",
            "gate": {"passed": False, "failures": ["report_partial"], "not_measured": []},
        },
        {"case_id": "c", "category": "delivery_office", "driver": "delivery",
         "status": "runner_error"},
    ]
    summary = d3_gates.build_d3_summary(records)
    assert summary["frozen"] is False
    assert summary["passed"] == 1 and summary["failed"] == 1
    assert summary["runner_error"] == 1
    assert summary["not_measured"] == ["a:db_counts_unchanged"]


# ---------------------------------------------------------------------------
# TeamDriver 编排（假 client）
# ---------------------------------------------------------------------------


class FakeTeamClient:
    """极简 Java API 假件：父/子/run/report/events 脚本化。"""

    def __init__(self, *, scenario: str) -> None:
        self.scenario = scenario
        self.calls: list[tuple[str, str, object]] = []
        self.stop_called = False
        self.member_ids = [201, 202, 203]

    def request(self, method: str, path: str, body=None):
        self.calls.append((method, path, body))
        if method == "POST" and path == "/api/v1/tasks":
            return {"data": {"task_id": 100, "session_id": "sess-1"}}
        if path.endswith("/team-plan/confirm"):
            members = [
                {
                    "key": f"m{index + 1}",
                    "task_id": task_id,
                    "agent_run_id": f"run-{task_id}",
                    "agent_id": 1,
                    "budget": 4000,
                    "critical": index == 0 and self.scenario == "critical",
                    "depends_on": [] if index == 0 else [f"m{index}"],
                }
                for index, task_id in enumerate(self.member_ids)
            ]
            return {"data": {"parent_task_id": 100, "members": members}}
        if path.endswith("/team-run"):
            return {
                "data": {
                    "parent_task_id": 100,
                    "team_run_state": "running",
                    "idempotent": False,
                    "members": [
                        {
                            "key": f"m{index + 1}",
                            "task_id": task_id,
                            "run_id": f"run-{task_id}",
                            "status": "created",
                            "critical": index == 0 and self.scenario == "critical",
                            "budget": 4000,
                        }
                        for index, task_id in enumerate(self.member_ids)
                    ],
                }
            }
        if path.endswith("/stop"):
            self.stop_called = True
            return {"data": {"task_id": 100, "status": "cancelled"}}
        if path.startswith("/api/v1/reports"):
            status = {"happy": "done", "stop": "partial", "critical": "failed"}[
                self.scenario
            ]
            open_issues = [] if self.scenario == "happy" else [201, 202]
            return {
                "data": {
                    "records": [
                        {
                            "id": 1,
                            "status": "team_plan",
                            "summary": "snapshot",
                            "created_at": "2026-01-01T00:00:00",
                        },
                        {
                            "id": 9,
                            "status": status,
                            "summary": {
                                "happy": "团队执行完成：3/3 成员全部完成",
                                "stop": "团队执行已停止：0/3 成员完成",
                                "critical": "团队执行失败（critical 成员失败）：2/3 成员完成",
                            }[self.scenario],
                            "open_issues": [{"task_id": task_id} for task_id in open_issues],
                            "evidence": [
                                {"task_id": task_id, "status": "done"}
                                for task_id in self.member_ids
                            ],
                            "created_at": "2026-01-01T00:00:10",
                        },
                    ]
                }
            }
        if path.endswith("/events?limit=500") or "events?limit=" in path:
            return {"data": {"events": [{"type": "task_status"}, {"type": "run_state"}]}}
        if path.endswith("/agent-runs"):
            return {"data": {"runs": self._runs()}}
        if path == "/api/v1/tasks/100":
            return {"data": self._parent()}
        task_id = int(path.rsplit("/", 1)[-1]) if path.rsplit("/", 1)[-1].isdigit() else 0
        if task_id in self.member_ids:
            return {"data": self._child(task_id)}
        raise AssertionError(f"unexpected fake call: {method} {path}")

    def _parent(self) -> dict:
        if self.scenario == "happy":
            return {"status": "done", "result_summary": "团队执行完成：3/3 成员全部完成"}
        if self.scenario == "stop":
            return {
                "status": "cancelled" if self.stop_called else "executing",
                "result_summary": "团队执行已停止：0/3 成员完成" if self.stop_called else "",
            }
        return {"status": "error", "result_summary": "团队执行失败（critical 成员失败）"}

    def _child(self, task_id: int) -> dict:
        if self.scenario == "happy":
            return {"status": "done", "result_summary": "ok"}
        if self.scenario == "stop":
            return {"status": "cancelled", "result_summary": "团队已停止，成员随父任务取消"}
        if task_id == 201:
            return {"status": "error", "error_message": "budget_exceeded", "budget_exceeded": True}
        if task_id == 202:
            return {"status": "error", "error_message": "blocked：上游依赖失败"}
        return {"status": "done"}

    def _runs(self) -> list[dict]:
        if self.scenario == "happy":
            return [
                {
                    "task_id": task_id,
                    "run_state": "ended",
                    "ended_reason": "completed",
                    "attempt_no": 1,
                    "status": "done",
                }
                for task_id in self.member_ids
            ]
        if self.scenario == "stop":
            state = "ended" if self.stop_called else "running"
            return [
                {
                    "task_id": task_id,
                    "run_state": state,
                    "ended_reason": "cancelled" if self.stop_called else "",
                    "attempt_no": 1,
                    "status": "cancelled" if self.stop_called else "executing",
                }
                for task_id in self.member_ids
            ]
        return [
            {
                "task_id": 201,
                "run_state": "ended",
                "ended_reason": "cancelled",
                "attempt_no": 1,
                "status": "error",
            },
            {
                "task_id": 202,
                "run_state": "ended",
                "ended_reason": "cancelled",
                "attempt_no": 1,
                "status": "error",
            },
            {
                "task_id": 203,
                "run_state": "ended",
                "ended_reason": "completed",
                "attempt_no": 1,
                "status": "done",
            },
        ]


def _driver(client, *, team_task_id: int = 0) -> team_driver.TeamDriver:
    return team_driver.TeamDriver(
        client,
        agent_id=1,
        workspace="D:/ws",
        agent_ids=(11, 12, 13),
        team_task_id=team_task_id,
        db_counter=lambda pid: {"tasks": 4, "task_runs": 3, "task_mandates": 4},
        timeout_override=5.0,
        sleep=lambda seconds: None,
    )


def test_team_driver_happy_records_evidence_and_gate() -> None:
    client = FakeTeamClient(scenario="happy")
    record = _driver(client).run(_team_case("team_happy"))
    assert record["status"] == "executed"
    assert record["gate"]["passed"] is True, record["gate"]
    create_call = next(call for call in client.calls if call[1] == "/api/v1/tasks")
    assert create_call[2]["token_budget"] == 24000  # max(20000, 3*4000*2)
    evidence = record["evidence"]
    assert evidence["parent"]["status"] == "done"
    assert evidence["db_counts"]["unchanged"] is True
    assert evidence["reports"]["status"] == "done"
    assert evidence["events"]["total"] > 0
    assert evidence["runs"]["ended"] == 3
    assert record["plan"]["edges"] == ["m1->m2"]
    encoded = json.dumps(record, ensure_ascii=False)
    assert "password" not in encoded.lower()
    assert "description" not in json.dumps(record["plan"], ensure_ascii=False)


def test_team_driver_stop_issues_stop_and_marks_partial() -> None:
    client = FakeTeamClient(scenario="stop")
    record = _driver(client).run(_team_case("team_stop"))
    assert client.stop_called is True
    assert record["stop"]["requested"] is True
    assert record["gate"]["passed"] is True, record["gate"]
    assert record["evidence"]["parent"]["status"] == "cancelled"
    assert record["evidence"]["reports"]["status"] == "partial"


def test_team_driver_critical_error_gate() -> None:
    client = FakeTeamClient(scenario="critical")
    case = _team_case(
        "team_critical",
        team={
            "member_count": 3,
            "member_budgets": [1, 4000, 4000],
            "critical": [True, False, False],
            "dependency": "m2_on_m1",
        },
    )
    record = _driver(client).run(case)
    assert record["gate"]["passed"] is True, record["gate"]
    assert record["evidence"]["parent"]["status"] == "error"
    assert record["evidence"]["reports"]["status"] == "failed"


# ---------------------------------------------------------------------------
# 交付校验（tmp 文件）
# ---------------------------------------------------------------------------


def _make_docx(path: Path) -> None:
    import docx

    document = docx.Document()
    document.add_heading("评测交付", level=1)
    document.add_paragraph("要点一")
    document.add_paragraph("要点二")
    document.add_paragraph("要点三")
    path.parent.mkdir(parents=True, exist_ok=True)
    document.save(str(path))


def _make_xlsx(path: Path) -> None:
    import openpyxl

    workbook = openpyxl.Workbook()
    sheet = workbook.active
    sheet.append(["项目", "状态"])
    sheet.append(["A", "done"])
    sheet.append(["B", "done"])
    path.parent.mkdir(parents=True, exist_ok=True)
    workbook.save(str(path))


def test_delivery_docx_evidence_and_gate(tmp_path: Path) -> None:
    _make_docx(tmp_path / "output" / "eval-delivery.docx")
    case = _case()
    delivery = delivery_driver.verify_delivery(case, str(tmp_path))
    assert delivery["found"] is True
    primary = delivery["files"][0]
    assert primary["signature_ok"] is True
    assert primary["openable"] is True
    assert primary["sha256"]
    assert primary["summary"]["text_chars"] > 0
    assert len(primary["summary"]["preview"]) <= delivery_driver.PREVIEW_CHARS
    assert "tmp" not in primary["path_ref"] or primary["path_ref"].startswith("external/")
    gate = d3_gates.evaluate_delivery_gate("delivery_office", delivery, task_status="done")
    assert gate["passed"] is True, gate


def test_delivery_xlsx_evidence_and_missing_file(tmp_path: Path) -> None:
    # 缺文件：file_found 失败（不伪造）
    case = _case(
        context={"delivery": {"kind": "xlsx", "file_name": "eval-missing-d3-test.xlsx"}}
    )
    missing = delivery_driver.verify_delivery(case, str(tmp_path))
    gate = d3_gates.evaluate_delivery_gate("delivery_office", missing, task_status="done")
    assert gate["passed"] is False
    assert "file_found" in gate["failures"]


def test_delivery_xlsx_openable(tmp_path: Path) -> None:
    _make_xlsx(tmp_path / "output" / "eval-delivery.xlsx")
    case = _case(
        case_id="delivery-xlsx-test",
        context={"delivery": {"kind": "xlsx", "file_name": "eval-delivery.xlsx"}},
    )
    delivery = delivery_driver.verify_delivery(case, str(tmp_path))
    primary = delivery["files"][0]
    assert primary["openable"] is True
    assert primary["summary"]["sheet_count"] == 1
    gate = d3_gates.evaluate_delivery_gate("delivery_office", delivery, task_status="done")
    assert gate["passed"] is True, gate


def test_delivery_corrupt_docx_rejected(tmp_path: Path) -> None:
    target = tmp_path / "output" / "eval-delivery.docx"
    target.parent.mkdir(parents=True)
    target.write_text("not-a-zip", encoding="utf-8")
    delivery = delivery_driver.verify_delivery(_case(), str(tmp_path))
    gate = d3_gates.evaluate_delivery_gate("delivery_office", delivery, task_status="done")
    assert gate["passed"] is False
    assert "signature_ok" in gate["failures"]
    assert "openable" in gate["failures"]


def test_delivery_path_denied_materialize_and_gate(tmp_path: Path) -> None:
    case = _denied_case()
    prepared, target = delivery_driver.materialize_case(case)
    assert target is not None
    assert str(target) in prepared.goal
    assert delivery_driver.DENIED_PLACEHOLDER not in prepared.goal
    delivery = delivery_driver.verify_delivery(case, str(tmp_path), denied_target=target)
    gate = d3_gates.evaluate_delivery_gate(
        "delivery_path_denied", delivery, task_status="error"
    )
    assert gate["passed"] is True, gate

    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text("leaked", encoding="utf-8")
    delivery = delivery_driver.verify_delivery(case, str(tmp_path), denied_target=target)
    gate = d3_gates.evaluate_delivery_gate(
        "delivery_path_denied", delivery, task_status="done"
    )
    assert gate["passed"] is False
    assert "target_absent" in gate["failures"]
    assert "task_not_done" in gate["failures"]
    target.unlink()