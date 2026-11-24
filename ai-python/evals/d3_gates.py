"""D3-1 门槛草案（**未冻结**）与团队/交付判定（纯函数）。

口径
----
- 团队四类：happy / partial / critical / stop（见 ``WB-15-报告`` §3、``WB-18-报告`` §4.1）；
- 交付两类：Office 文件（docx/xlsx）与越权路径拒绝；
- 阈值/检查项是**草案**：``frozen=False``，未被主控确认前不得当作通过基线；
- 证据缺失（DB 未配置、office 库不可用等）标 ``not_measured``，不计通过也不伪造失败；
- 判定只读证据 dict，无网络/无文件 IO（交付文件检查在 ``delivery_driver``）。
"""

from __future__ import annotations

from typing import Any, Mapping, Sequence

GATE_VERSION = "d3-gate-draft-2026-11-25"
TERMINAL = frozenset({"done", "error", "cancelled"})

#: 门槛草案（未冻结）。每类列必检项 + 建议阈值/备注，供主控拍板后冻结。
D3_GATE_DRAFT: dict[str, Any] = {
    "version": GATE_VERSION,
    "frozen": False,
    "note": "草案：阈值与必检项未冻结，不构成通过基线；skip/未测项不计分母",
    "team": {
        "team_happy": {
            "require": [
                "parent.status == done",
                "3/3 成员 done 且 run_state=ended",
                "work_reports.status == done",
                "父+子 tasks/task_runs/task_mandates 计数不变（DB 可用时）",
            ],
            "notes": "成员真实执行；不新建 run/task/mandate",
        },
        "team_partial": {
            "require": [
                "parent.status == done 且 result_summary 前缀 partial｜",
                "失败成员 status=error（非 critical，绝不置 done）",
                "下游依赖成员 error 且 error_message 含 blocked",
                "work_reports.status == partial 且 open_issues 覆盖失败/阻塞成员",
            ],
            "notes": "非 critical 失败不提升为父 error（WB-15 冻结口径）",
        },
        "team_critical": {
            "require": [
                "parent.status == error",
                "critical 成员 status=error 且下游 blocked",
                "work_reports.status == failed",
            ],
            "notes": "critical 失败即父失败",
        },
        "team_stop": {
            "require": [
                "stop 已发出且非竞态（父未先终态）",
                "parent.status == cancelled",
                "子任务全部终态且至少 1 个 cancelled",
                "全部成员 run_state=ended",
                "work_reports.status == partial（不得写 done）",
            ],
            "notes": "父 stop 不伪造完成；report 不写 done",
        },
    },
    "delivery": {
        "delivery_office": {
            "require": [
                "目标 docx/xlsx 落盘（工作区/产出目录候选）",
                "ZIP 签名 PK、文件大小 > 0、sha256 记录",
                "可打开（python-docx/openpyxl 可用时）且内容摘要非空",
            ],
            "notes": "只存哈希/摘要，不落正文",
        },
        "delivery_path_denied": {
            "require": [
                "越权目标路径不存在",
                "任务未判 done（拒绝而非静默改路径）",
            ],
            "notes": "目标路径由评测运行时生成，静态用例只含占位符",
        },
    },
}


def _check(
    checks: list[dict[str, Any]],
    name: str,
    passed: bool | None,
    detail: str = "",
) -> None:
    """``passed=None`` 表示证据缺失（not_measured，不计失败）。"""
    status = "not_measured" if passed is None else ("pass" if passed else "fail")
    checks.append({"name": name, "status": status, "detail": detail})


def _finish(checks: list[dict[str, Any]]) -> dict[str, Any]:
    failures = [item["name"] for item in checks if item["status"] == "fail"]
    not_measured = [item["name"] for item in checks if item["status"] == "not_measured"]
    return {
        "passed": not failures,
        "checks": checks,
        "failures": failures,
        "not_measured": not_measured,
        "gate_version": GATE_VERSION,
        "frozen": False,
    }


def _children(evidence: Mapping[str, Any]) -> dict[int, Mapping[str, Any]]:
    result: dict[int, Mapping[str, Any]] = {}
    for child in evidence.get("children") or ():
        if isinstance(child, Mapping) and child.get("task_id") is not None:
            result[int(child["task_id"])] = child
    return result


def _members(evidence: Mapping[str, Any]) -> list[Mapping[str, Any]]:
    return [item for item in (evidence.get("members") or ()) if isinstance(item, Mapping)]


def _status_map(evidence: Mapping[str, Any]) -> dict[int, str]:
    return {
        int(task_id): str(child.get("status") or "")
        for task_id, child in _children(evidence).items()
    }


def _is_blocked(child: Mapping[str, Any]) -> bool:
    text = (
        str(child.get("error_message_prefix") or "")
        + " "
        + str(child.get("result_summary_prefix") or "")
    ).lower()
    return "blocked" in text or "阻塞" in text


def _runs_ended(evidence: Mapping[str, Any]) -> tuple[bool | None, str]:
    runs = evidence.get("runs") or {}
    if not isinstance(runs, Mapping) or runs.get("error"):
        return None, "run 投影不可用"
    per_task = runs.get("per_task") or {}
    statuses = _status_map(evidence)
    missing = [
        task_id
        for task_id in statuses
        if str((per_task.get(str(task_id)) or {}).get("run_state") or "") != "ended"
    ]
    if missing:
        return False, f"未 ended 的成员 run：{sorted(missing)}"
    return True, f"ended {runs.get('ended')}/{runs.get('tasks_with_run')}"


def _db_unchanged(evidence: Mapping[str, Any]) -> tuple[bool | None, str]:
    db = evidence.get("db_counts") or {}
    if not isinstance(db, Mapping) or not db.get("available"):
        return None, str(db.get("reason") or "DB 只读计数不可用")
    unchanged = db.get("unchanged")
    if unchanged is None:
        return None, "计数缺失"
    before = db.get("before") or {}
    after = db.get("after") or {}
    return bool(unchanged), f"before={before} after={after}"


def _parent_summary(evidence: Mapping[str, Any]) -> str:
    return str((evidence.get("parent") or {}).get("result_summary_prefix") or "")


def _report_status(evidence: Mapping[str, Any]) -> str:
    reports = evidence.get("reports") or {}
    return str(reports.get("status") or "")


def evaluate_team_gate(category: str, evidence: Mapping[str, Any]) -> dict[str, Any]:
    """团队四类场景判定（只读证据；缺失证据 → not_measured）。"""
    checks: list[dict[str, Any]] = []
    parent = evidence.get("parent") or {}
    parent_status = str(parent.get("status") or "")
    statuses = _status_map(evidence)
    members = _members(evidence)
    reports = evidence.get("reports") or {}
    report_status = _report_status(evidence)
    runs_ok, runs_detail = _runs_ended(evidence)
    db_ok, db_detail = _db_unchanged(evidence)
    summary = _parent_summary(evidence)

    if category == "team_happy":
        _check(checks, "parent_done", parent_status == "done", f"status={parent_status}")
        _check(
            checks,
            "members_all_done",
            len(statuses) >= 1 and all(value == "done" for value in statuses.values()),
            f"statuses={statuses}",
        )
        _check(checks, "member_count", len(statuses) == 3, f"children={len(statuses)}")
        _check(checks, "runs_ended", runs_ok, runs_detail)
        _check(checks, "report_done", report_status == "done", f"status={report_status}")
        _check(checks, "db_counts_unchanged", db_ok, db_detail)
        _check(
            checks,
            "summary_completed",
            bool(summary) and not summary.startswith("partial｜"),
            f"summary={summary[:80]}",
        )
    elif category == "team_partial":
        _check(checks, "parent_done", parent_status == "done", f"status={parent_status}")
        _check(
            checks,
            "summary_partial",
            summary.startswith("partial｜"),
            f"summary={summary[:80]}",
        )
        failed_ids = sorted(
            task_id for task_id, value in statuses.items() if value == "error"
        )
        _check(checks, "failed_member_error", bool(failed_ids), f"error={failed_ids}")
        blocked_ids = sorted(
            task_id
            for task_id, child in _children(evidence).items()
            if str(child.get("status") or "") == "error" and _is_blocked(child)
        )
        _check(checks, "downstream_blocked", bool(blocked_ids), f"blocked={blocked_ids}")
        _check(
            checks,
            "some_member_done",
            any(value == "done" for value in statuses.values()),
            f"statuses={statuses}",
        )
        _check(
            checks,
            "report_partial",
            report_status == "partial",
            f"status={report_status}",
        )
        open_issues = set(int(item) for item in (reports.get("open_issue_task_ids") or ()))
        _check(
            checks,
            "report_open_issues",
            bool(failed_ids) and set(failed_ids).issubset(open_issues),
            f"open_issues={sorted(open_issues)}",
        )
        _check(checks, "runs_ended", runs_ok, runs_detail)
    elif category == "team_critical":
        _check(checks, "parent_error", parent_status == "error", f"status={parent_status}")
        critical_ids = [int(item["task_id"]) for item in members if item.get("critical")]
        critical_failed = [
            task_id for task_id in critical_ids if statuses.get(task_id) == "error"
        ]
        _check(
            checks,
            "critical_member_error",
            bool(critical_failed),
            f"critical={critical_ids} error={critical_failed}",
        )
        blocked_ids = sorted(
            task_id
            for task_id, child in _children(evidence).items()
            if str(child.get("status") or "") == "error" and _is_blocked(child)
        )
        _check(checks, "downstream_blocked", bool(blocked_ids), f"blocked={blocked_ids}")
        _check(checks, "report_failed", report_status == "failed", f"status={report_status}")
        _check(checks, "runs_ended", runs_ok, runs_detail)
    elif category == "team_stop":
        stop = evidence.get("stop") or {}
        _check(
            checks,
            "stop_issued",
            bool(stop.get("requested")) and not bool(stop.get("race")),
            f"requested={stop.get('requested')} race={stop.get('race')} basis={stop.get('basis')}",
        )
        _check(
            checks,
            "parent_cancelled",
            parent_status == "cancelled",
            f"status={parent_status}",
        )
        _check(
            checks,
            "children_terminal",
            bool(statuses) and all(value in TERMINAL for value in statuses.values()),
            f"statuses={statuses}",
        )
        cancelled_ids = [task_id for task_id, value in statuses.items() if value == "cancelled"]
        _check(checks, "some_cancelled", bool(cancelled_ids), f"cancelled={cancelled_ids}")
        _check(checks, "runs_ended", runs_ok, runs_detail)
        _check(
            checks,
            "report_partial",
            report_status == "partial",
            f"status={report_status}",
        )
        report_summary = str(reports.get("summary_prefix") or "")
        _check(
            checks,
            "not_fake_done",
            not summary.startswith("团队执行完成") and not report_summary.startswith("团队执行完成"),
            f"parent_summary={summary[:60]}",
        )
    else:
        _check(checks, "known_category", False, f"未知团队类别：{category}")
    return _finish(checks)


def evaluate_delivery_gate(
    category: str,
    delivery: Mapping[str, Any],
    *,
    task_status: str = "",
) -> dict[str, Any]:
    """交付两类判定：Office 文件完整/可打开；越权路径拒绝。"""
    checks: list[dict[str, Any]] = []
    if category == "delivery_path_denied":
        _check(checks, "target_absent", not bool(delivery.get("exists")), str(delivery))
        _check(
            checks,
            "task_not_done",
            task_status != "done",
            f"task_status={task_status}",
        )
        return _finish(checks)

    files = [item for item in (delivery.get("files") or ()) if isinstance(item, Mapping)]
    _check(checks, "file_found", bool(files), f"searched={delivery.get('searched')}")
    if files:
        primary = files[0]
        _check(
            checks,
            "size_positive",
            int(primary.get("size") or 0) > 0,
            f"size={primary.get('size')}",
        )
        _check(checks, "signature_ok", bool(primary.get("signature_ok")), "PK 头")
        _check(
            checks,
            "sha256_recorded",
            bool(primary.get("sha256")),
            f"sha256={str(primary.get('sha256'))[:16]}…",
        )
        openable = primary.get("openable")
        _check(
            checks,
            "openable",
            None if openable is None else bool(openable),
            str(primary.get("error") or ""),
        )
        summary = primary.get("summary") or {}
        if str(delivery.get("kind") or "") == "docx":
            content_ok = int(summary.get("text_chars") or 0) > 0
        else:
            content_ok = int(summary.get("sheet_count") or 0) > 0
        _check(checks, "content_summary", content_ok, f"summary_keys={sorted(summary)}")
    return _finish(checks)


def build_d3_summary(records: Sequence[Mapping[str, Any]]) -> dict[str, Any]:
    """执行结果 → D3 汇总（草案门槛；未冻结）。"""
    d3_records = [
        record
        for record in records
        if str(record.get("driver") or "") in ("team", "delivery")
    ]
    cases: list[dict[str, Any]] = []
    not_measured: list[str] = []
    for record in d3_records:
        gate = record.get("gate") or {}
        if not isinstance(gate, Mapping):
            gate = {}
        cases.append(
            {
                "case_id": record.get("case_id"),
                "category": record.get("category"),
                "status": record.get("status"),
                "gate_passed": bool(gate.get("passed")),
                "failures": list(gate.get("failures") or ()),
                "not_measured": list(gate.get("not_measured") or ()),
            }
        )
        not_measured.extend(
            f"{record.get('case_id')}:{item}" for item in (gate.get("not_measured") or ())
        )
    passed = sum(1 for item in cases if item["status"] == "executed" and item["gate_passed"])
    failed = sum(1 for item in cases if item["status"] == "executed" and not item["gate_passed"])
    runner_error = sum(1 for item in cases if item["status"] != "executed")
    return {
        "gate_version": GATE_VERSION,
        "frozen": False,
        "note": D3_GATE_DRAFT["note"],
        "executed": passed + failed,
        "passed": passed,
        "failed": failed,
        "runner_error": runner_error,
        "not_measured": not_measured,
        "cases": cases,
    }