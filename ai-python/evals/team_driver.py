"""D3-1 团队场景驱动（happy / partial / critical / stop）：纯逻辑 + 可注入编排。

用途
----
把 WB-15/WB-18 的团队真实验收固化为可重复评测。四个场景共用一条调用链：

```
POST /api/v1/tasks                         建父任务（仅自建模式）
POST /api/v1/tasks/{id}/team-plan/confirm  提交确定性 team_plan_v1（3 成员 + 依赖）
POST /api/v1/tasks/{id}/team-run           触发既有成员 run（不建 run/task/mandate）
GET  /api/v1/tasks/{id}                    父任务终态
GET  /api/v1/tasks/{id}/agent-runs         父 + 子任务 run 投影（run_state/ended_reason）
GET  /api/v1/tasks/{child}                 子任务终态/摘要/错误（blocked 证据）
GET  /api/v1/reports?task_id={id}          work_reports（done/partial/failed + open_issues）
GET  /api/v1/tasks/{id}/events             事件类型计数（不落 payload）
（可选）VERBOT_EVAL_DB_URL 只读计数        tasks / task_runs / task_mandates（父+子）
```

安全边界
--------
- 只读/只调用既有 API；不 import ``app.**`` 运行时、不改生产代码、不新增依赖；
- 证据只保留状态/计数/限定长度摘要（≤200 字），不落正文、不落任何 token/口令；
- ``TeamDriver`` 的全部外部动作经 ``client``（可注入假件做单测），零网络可测；
- ``client`` 需实现 ``request(method, path, body=None)``，与 ``run_live.EvalHttpClient`` 同形。

口径来源：WB-15 §3（非 critical→partial+blocked、critical→error、父 stop→cancelled）、
WB-18 §1.2/§4.1（取消 report=partial 不写 done）。阈值见 ``d3_gates``（未冻结）。
"""

from __future__ import annotations

import re
import time
from dataclasses import dataclass, replace
from typing import Any, Callable, Mapping, Sequence

from evals import d3_gates

TERMINAL = frozenset({"done", "error", "cancelled"})
MEMBER_COUNT_MIN = 2
MEMBER_COUNT_MAX = 4
TEAM_PLAN_VERSION = "team_plan_v1"
DEFAULT_MEMBER_BUDGET = 4000
#: 失败成员的确定性预算（WB-18 真 E2E：预算 1 必然先于 LLM 完成耗尽）。
FAILING_MEMBER_BUDGET = 1
DEFAULT_TIMEOUT_S = 900.0
DEFAULT_STOP_WINDOW_S = 60.0
REPORT_STATUSES = frozenset({"done", "partial", "failed"})

#: 子任务默认描述（评测口令；不代表产品文案）。
DEFAULT_MEMBER_DESCRIPTIONS: tuple[str, ...] = (
    "子任务 m1：回答 1+1=2 并给出结论（不要访问网络）。",
    "子任务 m2：在确认上游结论后回答 1+1=2 并给出结论（不要访问网络）。",
    "子任务 m3：独立回答 1+1=2 并给出结论（不要访问网络）。",
    "子任务 m4：独立回答 1+1=2 并给出结论（不要访问网络）。",
)

_SECRET = re.compile(
    r"(?i)\b(access_?token|refresh_?token|resume_?token|token|password|secret|jwt)"
    r"(\s*[\"']?\s*[:=]\s*[\"']?)[^\s\"',}]+"
)


def redact_secrets(text: Any) -> str:
    """团队证据/错误文本脱敏（Bearer 由调用方统一处理）。"""
    return _SECRET.sub(r"\1\2***", str(text))


def _as_int(value: Any, default: int = 0) -> int:
    try:
        return int(value)
    except (TypeError, ValueError):
        return default


def _data(payload: Any) -> Mapping[str, Any]:
    """兼容 ``{data: {...}}`` / 裸对象。"""
    if isinstance(payload, Mapping):
        nested = payload.get("data")
        if isinstance(nested, Mapping):
            return nested
        return payload
    return {}


def _prefix(value: Any, limit: int = 200) -> str:
    return redact_secrets(str(value or ""))[:limit]


# ---------------------------------------------------------------------------
# 用例 → 团队规格（纯函数）
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class TeamSpec:
    """单个团队用例的确定性规格（来自 case.context.team）。"""

    member_count: int = 3
    member_budgets: tuple[int, ...] = (DEFAULT_MEMBER_BUDGET,) * 3
    critical: tuple[bool, ...] = (False, False, False)
    dependency: str = "m2_on_m1"  # m2_on_m1 | chain | none
    descriptions: tuple[str, ...] = ()
    timeout_s: float = DEFAULT_TIMEOUT_S
    stop_window_s: float = DEFAULT_STOP_WINDOW_S
    parent_budget: int = 0

    def budget_for(self, index: int) -> int:
        return int(self.member_budgets[index])

    def critical_for(self, index: int) -> bool:
        return bool(self.critical[index])

    def description_for(self, index: int) -> str:
        if index < len(self.descriptions) and self.descriptions[index].strip():
            return self.descriptions[index].strip()
        return DEFAULT_MEMBER_DESCRIPTIONS[min(index, len(DEFAULT_MEMBER_DESCRIPTIONS) - 1)]

    def public(self) -> dict[str, Any]:
        return {
            "member_count": self.member_count,
            "member_budgets": list(self.member_budgets),
            "critical": list(self.critical),
            "dependency": self.dependency,
            "timeout_s": self.timeout_s,
            "stop_window_s": self.stop_window_s,
            "parent_budget": self.parent_budget,
        }


def build_team_spec(case: Any) -> TeamSpec:
    """从 ``EvalCase.context['team']`` 解析规格；非法即抛 ValueError（不静默）。"""
    context = getattr(case, "context", None) or {}
    raw = context.get("team") or {}
    if not isinstance(raw, Mapping):
        raise ValueError("team 规格需为对象（context.team）")

    count = _as_int(raw.get("member_count"), 3)
    if not MEMBER_COUNT_MIN <= count <= MEMBER_COUNT_MAX:
        raise ValueError(f"team.member_count 需在 {MEMBER_COUNT_MIN}..{MEMBER_COUNT_MAX}")

    budgets_raw = raw.get("member_budgets") or [DEFAULT_MEMBER_BUDGET] * count
    budgets = tuple(_as_int(item, 0) for item in budgets_raw)
    if len(budgets) != count or any(value <= 0 for value in budgets):
        raise ValueError("team.member_budgets 需为与成员数一致的正整数数组")

    critical_raw = raw.get("critical") or [False] * count
    if len(critical_raw) != count:
        raise ValueError("team.critical 需为与成员数一致的布尔数组")
    critical = tuple(bool(item) for item in critical_raw)

    dependency = str(raw.get("dependency") or "m2_on_m1")
    if dependency not in ("m2_on_m1", "chain", "none"):
        raise ValueError(f"team.dependency 非法（{dependency}）")

    descriptions = tuple(str(item) for item in (raw.get("descriptions") or []))
    if len(descriptions) > count:
        raise ValueError("team.descriptions 不能多于成员数")

    timeout_s = float(raw.get("timeout_s") or DEFAULT_TIMEOUT_S)
    stop_window_s = float(raw.get("stop_window_s") or DEFAULT_STOP_WINDOW_S)
    if timeout_s <= 0 or stop_window_s <= 0:
        raise ValueError("team.timeout_s / stop_window_s 需为正数")
    parent_budget = _as_int(raw.get("parent_budget") or 0)
    if parent_budget <= 0:
        # 父预算必须覆盖 Σ成员预算（避免用户默认预算过小导致 budget_exhausted）；
        # 这是评测任务自身的真实预算字段，不是绕过产品预算护栏。
        parent_budget = max(20000, sum(budgets) * 2)
    elif parent_budget < sum(budgets):
        raise ValueError("team.parent_budget 需 >= Σ member_budgets")
    return TeamSpec(
        member_count=count,
        member_budgets=budgets,
        critical=critical,
        dependency=dependency,
        descriptions=descriptions,
        timeout_s=timeout_s,
        stop_window_s=stop_window_s,
        parent_budget=parent_budget,
    )


# ---------------------------------------------------------------------------
# 计划构造（纯函数；确定性 team_plan_v1）
# ---------------------------------------------------------------------------


def normalize_agent_ids(
    agent_ids: Sequence[int], member_count: int, *, default_agent_id: int
) -> list[int]:
    """补齐/裁剪成员 agent_id；缺省全部用 default（同 Agent 时计划改链式串行）。"""
    ids = [_as_int(item) for item in agent_ids if _as_int(item) > 0]
    if not ids:
        ids = [int(default_agent_id)] * member_count
    while len(ids) < member_count:
        ids.append(ids[-1])
    normalized = ids[:member_count]
    if any(value <= 0 for value in normalized):
        raise ValueError("成员 agent_id 必须为正整数")
    return normalized


def build_team_plan(
    spec: TeamSpec,
    *,
    agent_ids: Sequence[int],
    default_agent_id: int,
    brief: str = "",
) -> dict[str, Any]:
    """构造确定性 ``team_plan_v1``（确认端点客户端权威校验）。

    依赖口径：
    - 3 个不同 Agent + ``m2_on_m1`` → m2 依赖 m1、m3 独立（卡面「3 成员 + 1 依赖」）；
    - 成员 Agent 有重复 → 全部链式（m2→m1、m3→m2），满足同 Agent 串行校验；
    - ``chain`` → 全链；``none`` → 无依赖（仅在不同 Agent 时合法）。
    """
    count = spec.member_count
    ids = normalize_agent_ids(agent_ids, count, default_agent_id=default_agent_id)
    distinct = len(set(ids)) == count
    keys = [f"m{index + 1}" for index in range(count)]

    # 同 Agent 必须串行：把「会成功」的成员排在链首，失败/被阻塞成员排在其后，
    # 使 partial/critical 在单 Agent 下仍有「先成功 → 后失败 → 下游 blocked」的可观测形态。
    order = list(range(count))
    if not distinct and count >= 3:
        failing = [
            index
            for index, budget in enumerate(spec.member_budgets)
            if budget < DEFAULT_MEMBER_BUDGET
        ]
        healthy = [index for index in order if index not in failing]
        if failing and healthy:
            order = [healthy[0]] + failing + [
                index for index in order if index != healthy[0] and index not in failing
            ]

    members: list[dict[str, Any]] = []
    for position, key in enumerate(keys):
        source = order[position]
        if position == 0:
            depends_on: list[str] = []
        elif not distinct or spec.dependency == "chain":
            depends_on = [keys[position - 1]]
        elif spec.dependency == "m2_on_m1" and position == 1:
            depends_on = [keys[0]]
        else:
            depends_on = []
        members.append(
            {
                "key": key,
                "role": f"成员{position + 1}",
                "agent_id": ids[source],
                "description": spec.description_for(source),
                "depends_on": depends_on,
                "budget": spec.budget_for(source),
                "isolation": "shared",
                "critical": spec.critical_for(source),
                # 评测确定性：团队用例只做文本回答，禁止成员自行调用工具
                # （否则真实 LLM 可能触发 code_exec 写后校验 → 失败，掩盖 happy 路径）
                "permission_mode": "read_only",
                "tool_allowlist": [],
                "write_scope": None,
            }
        )
    return {
        "version": TEAM_PLAN_VERSION,
        "brief": _prefix(brief, 1000),
        "members": members,
    }


def plan_edges(plan: Mapping[str, Any]) -> list[str]:
    """依赖边（``dep -> key``，排序后稳定；用于报告/断言）。"""
    edges: list[str] = []
    for member in plan.get("members") or ():
        key = str(member.get("key") or "")
        for dep in member.get("depends_on") or ():
            edges.append(f"{dep}->{key}")
    return sorted(edges)


def public_plan(plan: Mapping[str, Any]) -> dict[str, Any]:
    """计划的可落盘视图：不含成员描述正文，只留结构/预算/关键性。"""
    members = list(plan.get("members") or ())
    return {
        "version": plan.get("version"),
        "member_count": len(members),
        "edges": plan_edges(plan),
        "agent_ids": [member.get("agent_id") for member in members],
        "budgets": [member.get("budget") for member in members],
        "critical": [bool(member.get("critical")) for member in members],
        "isolation": sorted({str(member.get("isolation")) for member in members}),
    }


# ---------------------------------------------------------------------------
# 响应投影（纯函数）
# ---------------------------------------------------------------------------


def summarize_runs(
    runs: Sequence[Mapping[str, Any]], *, member_ids: Sequence[int]
) -> dict[str, Any]:
    """``/agent-runs`` 投影 → 按成员任务聚合（LAST attempt 生效）。"""
    wanted = {int(item) for item in member_ids}
    per_task: dict[int, dict[str, Any]] = {}
    state_counts: dict[str, int] = {}
    reason_counts: dict[str, int] = {}
    total = 0
    for row in runs:
        task_id = _as_int(row.get("task_id"))
        if task_id not in wanted:
            continue
        total += 1
        run_state = str(row.get("run_state") or "")
        ended_reason = str(row.get("ended_reason") or "")
        state_counts[run_state] = state_counts.get(run_state, 0) + 1
        if ended_reason:
            reason_counts[ended_reason] = reason_counts.get(ended_reason, 0) + 1
        per_task[task_id] = {
            "run_state": run_state,
            "ended_reason": ended_reason,
            "attempt_no": _as_int(row.get("attempt_no"), 1),
        }
    ended = sum(1 for item in per_task.values() if item["run_state"] == "ended")
    return {
        "total": total,
        "tasks_with_run": len(per_task),
        "ended": ended,
        "state_counts": state_counts,
        "ended_reason_counts": reason_counts,
        "per_task": {str(key): value for key, value in sorted(per_task.items())},
    }


def event_type_counts(events: Sequence[Mapping[str, Any]]) -> dict[str, int]:
    """事件只统计类型（payload 一律不落盘）。"""
    counts: dict[str, int] = {}
    for event in events:
        event_type = str(event.get("type") or "unknown")
        counts[event_type] = counts.get(event_type, 0) + 1
    return counts


def select_team_report(records: Sequence[Mapping[str, Any]]) -> Mapping[str, Any] | None:
    """从 work_reports 列表挑团队汇总行（排除 status=team_plan 快照）。"""
    rows = [
        row
        for row in records
        if str(row.get("status") or "") in REPORT_STATUSES
    ]
    if not rows:
        return None
    rows.sort(
        key=lambda row: (
            str(row.get("updated_at") or row.get("updatedAt") or row.get("created_at") or ""),
            _as_int(row.get("id")),
        )
    )
    return rows[-1]


def summarize_report(row: Mapping[str, Any] | None) -> dict[str, Any]:
    """报告只留状态/摘要前缀/open_issues 任务号/成员状态映射。"""
    if row is None:
        return {"available": False, "status": None, "reason": "work_reports 未出现团队汇总行"}
    issues = row.get("open_issues")
    if issues is None:
        issues = row.get("openIssues")
    open_issue_task_ids: list[int] = []
    if isinstance(issues, Sequence) and not isinstance(issues, (str, bytes)):
        for issue in issues:
            if isinstance(issue, Mapping) and issue.get("task_id") is not None:
                open_issue_task_ids.append(_as_int(issue.get("task_id")))
    evidence = row.get("evidence") or ()
    member_statuses: dict[str, str] = {}
    if isinstance(evidence, Sequence) and not isinstance(evidence, (str, bytes)):
        for item in evidence:
            if isinstance(item, Mapping) and item.get("task_id") is not None:
                member_statuses[str(_as_int(item.get("task_id")))] = str(
                    item.get("status") or ""
                )
    conclusions = row.get("conclusions") or ()
    return {
        "available": True,
        "report_id": _as_int(row.get("id")),
        "status": row.get("status"),
        "summary_prefix": _prefix(row.get("summary"), 200),
        "open_issue_task_ids": sorted(set(open_issue_task_ids)),
        "member_statuses": member_statuses,
        "conclusions_count": len(conclusions)
        if isinstance(conclusions, Sequence) and not isinstance(conclusions, (str, bytes))
        else 0,
    }


# ---------------------------------------------------------------------------
# 驱动（外部动作全部注入；单测用假 client）
# ---------------------------------------------------------------------------


@dataclass
class _StopEvidence:
    requested: bool = False
    http: int | None = None
    race: bool = False
    basis: str = ""
    waited_s: float = 0.0

    def public(self) -> dict[str, Any]:
        return {
            "requested": self.requested,
            "http": self.http,
            "race": self.race,
            "basis": self.basis,
            "waited_s": round(self.waited_s, 1),
        }


class TeamDriver:
    """团队评测驱动；``client`` 只要求 ``request(method, path, body=None)``。"""

    def __init__(
        self,
        client: Any,
        *,
        agent_id: int = 1,
        workspace: str = "",
        agent_ids: Sequence[int] = (),
        team_task_id: int = 0,
        db_counter: Callable[[int], Mapping[str, int]] | None = None,
        timeout_override: float | None = None,
        clock: Callable[[], float] = time.monotonic,
        sleep: Callable[[float], None] = time.sleep,
        log: Callable[[str], None] = print,
    ) -> None:
        self.client = client
        self.agent_id = int(agent_id)
        self.workspace = workspace
        self.agent_ids = tuple(int(item) for item in agent_ids)
        self.team_task_id = int(team_task_id)
        self.db_counter = db_counter
        self.timeout_override = timeout_override
        self.clock = clock
        self.sleep = sleep
        self.log = log

    # -- HTTP -------------------------------------------------------------

    def _request(
        self, method: str, path: str, body: Mapping[str, Any] | None = None
    ) -> Mapping[str, Any]:
        response = self.client.request(method, path, body)
        http = _as_int(response.get("_http")) if isinstance(response, Mapping) else 0
        if http >= 400:
            message = redact_secrets(response.get("message") or response.get("code") or "")
            raise RuntimeError(redact_secrets(f"{path} -> HTTP {http}: {message}")[:300])
        return response

    def _get(self, path: str) -> Mapping[str, Any]:
        return _data(self._request("GET", path))

    # -- 动作 -------------------------------------------------------------

    def _create_parent(self, case: Any, spec: TeamSpec) -> tuple[int, str]:
        body = {
            "agent_id": int(self.agent_id),
            "input_text": getattr(case, "goal", ""),
            "input_type": "text",
            "command_mode": "goal",
            "workspace_path": self.workspace,
            "token_budget": int(spec.parent_budget),
        }
        data = _data(self._request("POST", "/api/v1/tasks", body))
        task_id = _as_int(data.get("task_id") or data.get("id"))
        if task_id <= 0:
            raise RuntimeError("建父任务失败：响应缺少 task_id")
        return task_id, str(data.get("session_id") or "")

    def _confirm(self, parent_id: int, plan: Mapping[str, Any]) -> list[Mapping[str, Any]]:
        data = _data(
            self._request(
                "POST",
                f"/api/v1/tasks/{parent_id}/team-plan/confirm",
                {"team_plan": dict(plan)},
            )
        )
        members = data.get("members") or []
        if not isinstance(members, Sequence) or not members:
            raise RuntimeError("团队确认失败：响应缺少 members")
        return [item for item in members if isinstance(item, Mapping)]

    def _start_team(self, parent_id: int) -> dict[str, Any]:
        data = _data(self._request("POST", f"/api/v1/tasks/{parent_id}/team-run"))
        members = [item for item in (data.get("members") or []) if isinstance(item, Mapping)]
        if not members:
            raise RuntimeError("team-run 响应缺少 members（未启动？）")
        return {
            "team_run_state": data.get("team_run_state"),
            "idempotent": bool(data.get("idempotent")),
            "member_count": len(members),
            "members": [
                {
                    "key": item.get("key"),
                    "task_id": _as_int(item.get("task_id")),
                    "run_id": item.get("run_id") or item.get("agent_run_id"),
                    "status": item.get("status"),
                    "critical": bool(item.get("critical")),
                    "budget": item.get("budget"),
                }
                for item in members
            ],
        }

    def _stop(self, parent_id: int, evidence: _StopEvidence) -> None:
        response = self.client.request("POST", f"/api/v1/tasks/{parent_id}/stop")
        evidence.requested = True
        evidence.http = _as_int(response.get("_http")) or 200

    def _stop_when_running(
        self, parent_id: int, member_ids: Sequence[int], window_s: float
    ) -> _StopEvidence:
        """等到父/成员进入 executing 再停；全部已终态则记 race（不伪造）。"""
        evidence = _StopEvidence()
        started = self.clock()
        basis = ""
        while self.clock() - started < window_s:
            detail = self._get(f"/api/v1/tasks/{parent_id}")
            if str(detail.get("status") or "") in TERMINAL:
                evidence.race = True
                evidence.basis = "parent_terminal_before_stop"
                evidence.waited_s = self.clock() - started
                return evidence
            if str(detail.get("status") or "") == "executing":
                # 父 executing 时给 runner 2s 注册/派发窗口；成员 executing 则立即停。
                if self.clock() - started >= 2.0:
                    basis = "parent_executing"
            try:
                runs = self._agent_runs(parent_id).get("runs") or []
            except RuntimeError:
                runs = []
            statuses = {
                _as_int(row.get("task_id")): str(row.get("status") or "") for row in runs
            }
            if any(statuses.get(int(member)) == "executing" for member in member_ids):
                basis = "member_executing"
            if basis:
                evidence.basis = basis
                evidence.waited_s = self.clock() - started
                self._stop(parent_id, evidence)
                return evidence
            self.sleep(0.5)
        evidence.basis = "window_elapsed"
        evidence.waited_s = self.clock() - started
        self._stop(parent_id, evidence)
        return evidence

    def _wait_parent(self, parent_id: int, timeout_s: float) -> tuple[dict[str, Any], float]:
        started = self.clock()
        last: Mapping[str, Any] = {}
        while self.clock() - started < timeout_s:
            last = self._get(f"/api/v1/tasks/{parent_id}")
            if str(last.get("status") or "") in TERMINAL:
                return dict(last), self.clock() - started
            self.sleep(0.5)
        return dict(last), self.clock() - started

    def _agent_runs(self, parent_id: int) -> dict[str, Any]:
        return _data(self._get(f"/api/v1/tasks/{parent_id}/agent-runs"))

    def _reports(self, parent_id: int) -> list[Mapping[str, Any]]:
        body = self._get(f"/api/v1/reports?task_id={parent_id}&size=50")
        records = body.get("records") or body.get("items") or []
        return [item for item in records if isinstance(item, Mapping)]

    def _wait_report(self, parent_id: int, *, timeout: float = 20.0) -> Mapping[str, Any] | None:
        started = self.clock()
        while self.clock() - started < timeout:
            try:
                row = select_team_report(self._reports(parent_id))
            except RuntimeError:
                row = None
            if row is not None:
                return row
            self.sleep(0.5)
        return None

    def _events(self, task_id: int, limit: int) -> list[Mapping[str, Any]]:
        data = self._get(f"/api/v1/tasks/{task_id}/events?limit={limit}")
        events = data.get("events") or []
        return [item for item in events if isinstance(item, Mapping)]

    def _db_counts(self, parent_id: int) -> dict[str, Any]:
        if self.db_counter is None:
            return {"available": False, "reason": "未配置 VERBOT_EVAL_DB_URL（只读计数不可用）"}
        try:
            counts = dict(self.db_counter(parent_id))
        except Exception as exc:  # noqa: BLE001 - DB 不可用只降级，不阻断
            return {"available": False, "reason": f"DB 只读计数失败：{type(exc).__name__}"}
        return {"available": True, "counts": counts}

    # -- 证据 -------------------------------------------------------------

    def _collect_children(
        self, member_ids: Sequence[int], fallback: Mapping[int, Mapping[str, Any]]
    ) -> list[dict[str, Any]]:
        children: list[dict[str, Any]] = []
        for task_id in member_ids:
            detail: Mapping[str, Any] = {}
            try:
                detail = self._get(f"/api/v1/tasks/{task_id}")
            except RuntimeError:
                detail = {}
            if not detail:
                detail = {
                    "status": (fallback.get(task_id) or {}).get("status"),
                    "result_summary": "",
                    "error_message": "task_detail_unavailable",
                }
            children.append(
                {
                    "task_id": int(task_id),
                    "status": detail.get("status"),
                    "result_summary_prefix": _prefix(detail.get("result_summary"), 200),
                    "error_message_prefix": _prefix(detail.get("error_message"), 200),
                    "budget_exceeded": bool(detail.get("budget_exceeded")),
                }
            )
        return children

    def _collect_events(self, parent_id: int, member_ids: Sequence[int]) -> dict[str, Any]:
        parent_counts: dict[str, int] = {}
        child_counts: dict[str, int] = {}
        try:
            parent_counts = event_type_counts(self._events(parent_id, 500))
        except RuntimeError:
            pass
        for task_id in member_ids:
            try:
                for key, value in event_type_counts(self._events(task_id, 100)).items():
                    child_counts[key] = child_counts.get(key, 0) + value
            except RuntimeError:
                continue
        total = sum(parent_counts.values()) + sum(child_counts.values())
        return {
            "parent_type_counts": parent_counts,
            "children_type_counts": child_counts,
            "total": total,
        }

    # -- 主流程 -----------------------------------------------------------

    def run(self, case: Any) -> dict[str, Any]:
        spec = build_team_spec(case)
        if self.timeout_override:
            spec = replace(spec, timeout_s=float(self.timeout_override))
        record: dict[str, Any] = {
            "case_id": getattr(case, "case_id", ""),
            "category": getattr(case, "category", ""),
            "driver": "team",
            "status": "executed",
            "spec": spec.public(),
        }
        parent_id = int(self.team_task_id or 0)
        plan: Mapping[str, Any] | None = None
        if parent_id <= 0:
            parent_id, session_id = self._create_parent(case, spec)
            record["parent_created"] = True
            record["session_id"] = session_id
            plan = build_team_plan(
                spec,
                agent_ids=self.agent_ids,
                default_agent_id=self.agent_id,
                brief=getattr(case, "goal", ""),
            )
            confirmed = self._confirm(parent_id, plan)
            record["plan"] = public_plan(plan)
            record["confirmed_members"] = len(confirmed)
        else:
            record["parent_created"] = False
            record["preset_task"] = parent_id
        record["parent_task_id"] = parent_id

        before = self._db_counts(parent_id)
        started = self._start_team(parent_id)
        record["team_run"] = {
            key: started[key]
            for key in ("team_run_state", "idempotent", "member_count")
        }
        member_ids = [int(item["task_id"]) for item in started["members"] if item["task_id"]]
        if len(member_ids) != spec.member_count:
            record["member_count_note"] = (
                f"team-run 成员数 {len(member_ids)} 与规格 {spec.member_count} 不一致"
            )
        fallback = {int(item["task_id"]): item for item in started["members"]}

        stop = _StopEvidence()
        if getattr(case, "category", "") == "team_stop":
            stop = self._stop_when_running(parent_id, member_ids, spec.stop_window_s)
        record["stop"] = stop.public()

        parent, elapsed = self._wait_parent(parent_id, spec.timeout_s)
        record["timeout"] = str(parent.get("status") or "") not in TERMINAL
        record["elapsed_wait_s"] = round(elapsed, 1)
        report_row = self._wait_report(parent_id)

        runs = {}
        try:
            runs = summarize_runs(self._agent_runs(parent_id).get("runs") or [], member_ids=member_ids)
        except RuntimeError as exc:
            runs = {"error": redact_secrets(str(exc))[:200]}
        after = self._db_counts(parent_id)

        evidence = {
            "parent": {
                "task_id": parent_id,
                "status": parent.get("status"),
                "result_summary_prefix": _prefix(parent.get("result_summary"), 200),
                "error_message_prefix": _prefix(parent.get("error_message"), 200),
                "budget_exceeded": bool(parent.get("budget_exceeded")),
                "retry_count": _as_int(parent.get("retry_count")),
                "tokens_used": parent.get("tokens_used"),
            },
            "members": [
                {
                    "key": item.get("key"),
                    "task_id": int(item["task_id"]),
                    "run_id": item.get("run_id"),
                    "critical": bool(item.get("critical")),
                    "budget": item.get("budget"),
                }
                for item in started["members"]
                if item.get("task_id")
            ],
            "children": self._collect_children(member_ids, fallback),
            "runs": runs,
            "reports": summarize_report(report_row),
            "events": self._collect_events(parent_id, member_ids),
            "db_counts": {
                "available": bool(before.get("available") and after.get("available")),
                "before": before.get("counts") if before.get("available") else None,
                "after": after.get("counts") if after.get("available") else None,
                "unchanged": (
                    before["counts"] == after["counts"]
                    if before.get("available") and after.get("available")
                    else None
                ),
                "reason": before.get("reason") or after.get("reason"),
            },
            "stop": stop.public(),
            "timeout": record["timeout"],
        }
        record["evidence"] = evidence
        record["task_status"] = evidence["parent"]["status"]
        record["gate"] = d3_gates.evaluate_team_gate(str(record["category"]), evidence)
        return record