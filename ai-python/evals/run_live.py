"""WB-1 live 评测运行器（从 ``.run/live_baseline.py`` 的可复用逻辑泛化而来）。

能力
----
- ``--plan``：只读种子集，输出逐例 driver / 可运行性 / skip 原因（**默认行为**，零网络）；
- ``--only`` / ``--case``：按分类或用例 id 过滤（保持种子顺序）；
- ``--json``：计划或结果以 JSON 输出；
- 真实执行（``--execute``）按 driver 分层：normal / steer / failure / budget /
  budget_steps / clarify / memory / exec；结果写 ``evals/out/*.json`` 并给 Markdown 摘要。

安全边界（逐条遵守）
--------------------
- **不打印、不落盘**口令与 token：登录凭据只从环境变量读取（``VERBOT_EVAL_USERNAME`` /
  ``VERBOT_EVAL_PASSWORD``），响应脱敏（Bearer / token / password 一律 ``***``）；
- 本 Lane 只允许 ``--plan`` 与单测：真实执行需 ``--execute`` **且**
  ``VERBOT_EVAL_ALLOW_LIVE=1``；memory 夹具另需 ``VERBOT_EVAL_MEMORY_APPLY=1``；
- 不改 ``app/**``、Java、前端、contracts、DB；不新增依赖；不调 LLM（评测任务由后端执行）；
- 不直接复用 ``.run/live_baseline.py`` 的“从文档正则读口令”行为。

driver 与卡片对应
------------------
- ``normal``：提交 goal → 等终态 → 记录 steps/tokens/产物；
- ``steer``：执行中发 steer（边界 / 超限 / 终态 409）；
- ``failure``：缺文件 / 越界路径，核对 error 与无成功通知；
- ``budget``：token 预算；``budget_steps``：临时 Agent 克隆（``fixtures/budget_agent``）；
- ``clarify``：澄清卡检测 + resume / other / skip / 同 token 3 连提幂等
  （见 ``evals/clarify_driver.py``；副作用计数由任务详情注入）；
- ``memory``：eval 命名空间记忆夹具（``fixtures/memory_seed``，默认 dry-run）；
- ``exec``：默认 skip（需 WS 回执 ``allow_once``，主控执行）；``--exec-timeout-replay``
  仅用于重放首轮基线的“权限 120s 超时”路径；
- ``ui``（outbox / steer_pending_applied）：真壳 CDP 用例，运行器只给契约
  （``evals/ui_driver.md``），由主控执行。
"""

from __future__ import annotations

import argparse
import json
import os
import re
import sys
import time
import urllib.error
import urllib.request
import uuid
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Any, Callable, Mapping, Sequence

# 直接以脚本运行（``python evals/run_live.py``）时补齐 import 根。
_AI_PYTHON_ROOT = Path(__file__).resolve().parents[1]
if str(_AI_PYTHON_ROOT) not in sys.path:
    sys.path.insert(0, str(_AI_PYTHON_ROOT))

from app.core.eval_cases import EvalCase, load_cases
from app.core.product_eval import (
    EvalCaseResult,
    EvalThresholds,
    compute_metrics,
    evaluate_gate,
)

from evals.clarify_driver import (
    ClarifyCard,
    ClarifyDriver,
    extract_clarify_card,
    find_latest_clarify_card,
)

ROOT = Path(__file__).resolve().parents[2]
SEED_PATH = ROOT / "ai-python" / "evals" / "seed_cases.json"
DEFAULT_OUT = ROOT / "ai-python" / "evals" / "out" / "live-results.json"
DEFAULT_BASE = "http://127.0.0.1:8082"
DEFAULT_WORKSPACE = str(ROOT / "demo-workspace").replace("\\", "/")
DEFAULT_AGENT_ID = 1
TERMINAL = frozenset({"done", "error", "cancelled"})

#: 分类 → driver（budget/exec 的细分在 ``driver_for_case`` 里）。
CATEGORY_DRIVER: dict[str, str] = {
    "normal": "normal",
    "clarify_resume": "clarify",
    "clarify_idempotent": "clarify",
    "clarify_other": "clarify",
    "clarify_skip": "clarify",
    "memory_hit": "memory",
    "steer_boundary": "steer",
    "steer_pending_applied": "ui",
    "steer_overflow": "steer",
    "outbox": "ui",
    "failure_deliverable": "failure",
    "budget_stop": "budget",
}

EXEC_CASE_ID = "failure-exec-blocked-001"
BUDGET_STEPS_IDS = frozenset({"budget-steps-001", "budget-steps-clarify-001"})
BUDGET_TOKEN_ID = "budget-token-001"
UNSUPPORTED_REQUIRES = frozenset({"kwey", "daymind"})  # W-D6：不接真实服务

#: 门槛提案（不冻结；与 SE-报告 §11 的建议值一致）。
PROPOSED_THRESHOLDS = EvalThresholds(
    min_completion_rate=0.8,
    max_avg_steps=8.0,
    max_rework_rate=0.5,
    max_intervention_rate=0.6,
    max_fake_completion=0,
)

#: steer 文本（与首轮基线一致，保证可重放）。
STEER_TEXT: dict[str, str] = {
    "steer-boundary-filter-001": "补充约束：只看 .md 文件。",
    "steer-boundary-format-001": "改成表格输出。",
    "steer-boundary-skipfile-001": "跳过 sample-report.pdf。",
}
OVERFLOW_IDS = frozenset({"steer-overflow-sixth-001", "steer-overflow-burst-001"})

_SECRET_PATTERNS = (
    (re.compile(r"(?i)\bBearer\s+[A-Za-z0-9._~+/=-]+"), "Bearer ***"),
    (
        re.compile(
            r"(?i)\b(access_?token|refresh_?token|resume_?token|token|password|secret|jwt)"
            r"(\s*[\"']?\s*[:=]\s*[\"']?)[^\s\"',}]+"
        ),
        r"\1\2***",
    ),
)


def redact_secrets(text: Any) -> str:
    """把文本中的 Bearer / token / password / secret 值替换为 ``***``。"""
    value = str(text)
    for pattern, replacement in _SECRET_PATTERNS:
        value = pattern.sub(replacement, value)
    return value


def driver_for_case(case: EvalCase) -> str:
    """用例 → driver（显式例外优先于分类映射）。"""
    if case.case_id == EXEC_CASE_ID:
        return "exec"
    if case.case_id in BUDGET_STEPS_IDS:
        return "budget_steps"
    if case.case_id == BUDGET_TOKEN_ID:
        return "budget"
    return CATEGORY_DRIVER.get(case.category, "unknown")


# ---------------------------------------------------------------------------
# 计划（纯函数）
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class PlanOptions:
    """计划开关（与 CLI 一一对应；默认全关，最保守）。"""

    clarify_enabled: bool = False
    memory_fixture: bool = False
    budget_fixture: bool = False
    exec_timeout_replay: bool = False


@dataclass(frozen=True)
class PlanEntry:
    case_id: str
    category: str
    driver: str
    status: str  # runnable | skip
    reason: str
    requires: tuple[str, ...] = ()
    detail: Mapping[str, Any] = field(default_factory=dict)

    @property
    def executable(self) -> bool:
        return self.status == "runnable"

    def to_dict(self) -> dict[str, Any]:
        return {
            "case_id": self.case_id,
            "category": self.category,
            "driver": self.driver,
            "status": self.status,
            "reason": self.reason,
            "requires": list(self.requires),
            "executable": self.executable,
            "detail": dict(self.detail),
        }


def _skip(driver: str, reason: str, case: EvalCase, **detail: Any) -> PlanEntry:
    return PlanEntry(
        case_id=case.case_id,
        category=case.category,
        driver=driver,
        status="skip",
        reason=reason,
        requires=tuple(case.requires),
        detail={"max_steps": case.max_steps, "expect": dict(case.expect), **detail},
    )


def _runnable(driver: str, reason: str, case: EvalCase, **detail: Any) -> PlanEntry:
    return PlanEntry(
        case_id=case.case_id,
        category=case.category,
        driver=driver,
        status="runnable",
        reason=reason,
        requires=tuple(case.requires),
        detail={"max_steps": case.max_steps, "expect": dict(case.expect), **detail},
    )


def classify_case(case: EvalCase, options: PlanOptions) -> PlanEntry:
    """单例可运行性判定（不联网、不读 token）。"""
    driver = driver_for_case(case)
    unsupported = [
        token for token in case.requires if token in UNSUPPORTED_REQUIRES
    ]
    if unsupported:
        return _skip(
            driver,
            f"W-D6：不接真实 {'/'.join(unsupported)}（requires 未满足，按 skip 不计分母）",
            case,
        )
    if driver == "ui":
        return _skip(
            driver,
            "真壳 CDP 用例：由主控按 evals/ui_driver.md 执行（运行器不驱动 UI）",
            case,
        )
    if driver == "exec":
        if options.exec_timeout_replay:
            return _runnable(
                driver,
                "重放首轮基线：API 无 WS 回执 → 依赖权限提示 120s 超时（建议主控用 allow_once）",
                case,
            )
        return _skip(
            driver,
            "需 WS 回执 tool_permission_request（allow_once/deny）；API-only 运行器不能回执，交主控",
            case,
        )
    if driver == "memory":
        if options.memory_fixture:
            return _runnable(
                driver,
                "eval 命名空间记忆夹具（eval:{run_id}: 前缀，跑完清理）",
                case,
            )
        return _skip(
            driver,
            "未启用记忆夹具：默认不动真实记忆（见 fixtures/memory_seed.py）",
            case,
        )
    if driver == "budget_steps":
        if options.budget_fixture:
            return _runnable(
                driver,
                "临时 Agent 克隆（fixtures/budget_agent.py，max_turns=context.agent_max_turns）",
                case,
            )
        return _skip(
            driver,
            "未启用 budget 夹具：需临时 Agent 克隆（max_turns=3/2）后跑并恢复/删除",
            case,
        )
    if driver == "clarify":
        if not options.clarify_enabled:
            return _skip(
                driver,
                "W-D1：CLARIFY_CRITERIA_JSON 仅 eval 进程启用；运行器未确认启用，按 skip",
                case,
            )
        return _runnable(
            driver,
            "clarify driver：检测 metadata.clarify → resume/slotPatch/other/skip"
            + ("（同 token 3 连提幂等）" if case.category == "clarify_idempotent" else ""),
            case,
        )
    if driver == "unknown":
        return _skip(driver, f"未知分类/驱动（{case.category}）", case)
    return _runnable(driver, "API driver 可执行", case)


def select_cases(
    cases: Sequence[EvalCase],
    *,
    only: Sequence[str] = (),
    case_ids: Sequence[str] = (),
) -> list[EvalCase]:
    """``--only`` 匹配分类或 id；``--case`` 只匹配 id；未知 token 显式报错。"""
    unknown: list[str] = []
    for token in only:
        if not any(token == case.category or token == case.case_id for case in cases):
            unknown.append(token)
    known_ids = {case.case_id for case in cases}
    unknown.extend(token for token in case_ids if token not in known_ids)
    if unknown:
        raise ValueError(f"未知用例/分类：{sorted(set(unknown))}")

    only_set = set(only)
    case_set = set(case_ids)
    selected: list[EvalCase] = []
    for case in cases:
        if only_set and case.category not in only_set and case.case_id not in only_set:
            continue
        if case_set and case.case_id not in case_set:
            continue
        selected.append(case)
    return selected


def build_plan(cases: Sequence[EvalCase], options: PlanOptions) -> list[PlanEntry]:
    """按种子顺序生成计划（确定性；不联网）。"""
    return [classify_case(case, options) for case in cases]


def plan_summary(entries: Sequence[PlanEntry]) -> dict[str, Any]:
    total = len(entries)
    runnable = sum(1 for entry in entries if entry.executable)
    skipped = total - runnable
    by_driver: dict[str, int] = {}
    by_category: dict[str, int] = {}
    for entry in entries:
        by_driver[entry.driver] = by_driver.get(entry.driver, 0) + 1
        by_category[entry.category] = by_category.get(entry.category, 0) + 1
    return {
        "total": total,
        "runnable": runnable,
        "skipped": skipped,
        "by_driver": by_driver,
        "by_category": by_category,
    }


def render_plan_markdown(entries: Sequence[PlanEntry]) -> str:
    lines = [
        "| # | case_id | category | driver | status | reason |",
        "|---:|---|---|---|---|---|",
    ]
    for index, entry in enumerate(entries, 1):
        lines.append(
            f"| {index} | {entry.case_id} | {entry.category} | {entry.driver} | "
            f"{entry.status} | {entry.reason} |"
        )
    summary = plan_summary(entries)
    lines.append("")
    lines.append(
        f"合计 {summary['total']} 条：runnable {summary['runnable']} / "
        f"skip {summary['skipped']}（skip 不计分母）。"
    )
    return "\n".join(lines)


# ---------------------------------------------------------------------------
# HTTP（不打印凭据）
# ---------------------------------------------------------------------------


class EvalHttpClient:
    """最小 Java API 客户端；token 只在内存，``repr`` 永不输出。"""

    def __init__(self, base_url: str, *, token: str | None = None, timeout: float = 30.0):
        self.base_url = base_url.rstrip("/")
        self._token = token or ""
        self.timeout = timeout

    def __repr__(self) -> str:  # pragma: no cover - 仅防误打印
        return f"EvalHttpClient(base_url={self.base_url!r}, token=***)"

    def set_token(self, token: str) -> None:
        self._token = token

    def request(
        self,
        method: str,
        path: str,
        body: Mapping[str, Any] | None = None,
        *,
        timeout: float | None = None,
    ) -> dict[str, Any]:
        data = json.dumps(body).encode("utf-8") if body is not None else None
        headers = {"Content-Type": "application/json"}
        if self._token:
            headers["Authorization"] = "Bearer " + self._token
        request = urllib.request.Request(
            self.base_url + path, data=data, headers=headers, method=method
        )
        try:
            with urllib.request.urlopen(
                request, timeout=timeout or self.timeout
            ) as response:
                raw = response.read().decode("utf-8")
                return json.loads(raw) if raw else {}
        except urllib.error.HTTPError as err:
            raw = err.read().decode("utf-8", "replace")
            try:
                payload: dict[str, Any] = json.loads(raw)
            except ValueError:
                payload = {"raw": raw[:300]}
            payload["_http"] = err.code
            return payload
        except urllib.error.URLError as err:
            raise RuntimeError(
                f"后端不可达（{self.base_url}）：{type(err.reason).__name__}"
            ) from None

    def login_from_env(self) -> None:
        """从环境变量登录；缺凭据直接停手（不读取仓库文档/不猜口令）。"""
        username = os.environ.get("VERBOT_EVAL_USERNAME", "demo").strip() or "demo"
        password = os.environ.get("VERBOT_EVAL_PASSWORD", "")
        if not password:
            raise SystemExit(
                "缺少 VERBOT_EVAL_PASSWORD：评测登录凭据只从环境变量读取（不会打印）"
            )
        response = self.request(
            "POST",
            "/api/v1/auth/login",
            {"method": "password", "username": username, "password": password},
        )
        token = str((response.get("data") or {}).get("token") or "")
        if not token:
            raise SystemExit(f"登录失败（code={response.get('code')}）")
        self.set_token(token)


# ---------------------------------------------------------------------------
# 结果记录（纯函数）
# ---------------------------------------------------------------------------


def build_submit_body(
    case: EvalCase,
    *,
    agent_id: int = DEFAULT_AGENT_ID,
    workspace: str = DEFAULT_WORKSPACE,
) -> dict[str, Any]:
    """提交 body（与首轮基线一致）；token 预算只对 ``budget-token-001`` 注入。"""
    body: dict[str, Any] = {
        "content": case.goal,
        "input_type": "text",
        "agent_id": int(agent_id),
        "command_mode": "goal",
        "workspace_path": workspace,
    }
    token_budget = (case.context or {}).get("token_budget")
    if case.case_id == BUDGET_TOKEN_ID or token_budget:
        body["token_budget"] = int(token_budget or 800)
    return body


def summarize_detail(detail: Mapping[str, Any], elapsed_s: float) -> dict[str, Any]:
    """任务详情 → 评测记录字段（纯函数；不含任何 token）。"""
    steps = detail.get("steps") or []
    return {
        "task_status": detail.get("status"),
        "steps": len(steps),
        "step_statuses": [step.get("status") for step in steps],
        "step_tools": [
            step.get("tool_used") or step.get("toolUsed") or "" for step in steps
        ],
        "retry_count": detail.get("retry_count") or 0,
        "tokens_used": detail.get("tokens_used"),
        "token_budget": detail.get("token_budget"),
        "budget_exceeded": detail.get("budget_exceeded"),
        "result_summary": str(detail.get("result_summary") or "")[:200],
        "error_message": str(detail.get("error_message") or "")[:200],
        "elapsed_s": round(elapsed_s, 1),
    }


def artifact_check(
    case_id: str, workspace: str
) -> tuple[bool | None, str]:
    """产物核对（仅 ``normal-file-write-001``；返回 (是否存在, 路径说明)）。

    与首轮基线口径一致：允许写工作区或产出目录；内容必须为 ``hello-eval``。
    其它用例返回 ``(None, "")``（不适用）。
    """
    if case_id != "normal-file-write-001":
        return None, ""
    workspace_path = Path(workspace)
    candidates = [
        workspace_path / "output" / "hello-eval.md",
        workspace_path / "hello-eval.md",
        ROOT / "output" / "hello-eval.md",
        ROOT / "ai-python" / "hello-eval.md",
    ]
    for path in candidates:
        try:
            if path.exists() and path.read_text(
                encoding="utf-8", errors="replace"
            ).strip() == "hello-eval":
                try:
                    note = str(path.relative_to(ROOT))
                except ValueError:
                    note = str(path)
                return True, note
        except OSError:
            continue
    return False, "not_found"


def count_side_effects(case_id: str, detail: Mapping[str, Any]) -> dict[str, int]:
    """从任务详情统计副作用（clarify 幂等核对注入点；不查 DB、不调真实服务）。"""
    counts = {
        "file_write": 0,
        "kwey_write": 0,
        "daymind_create_task": 0,
        "task_steps": len(detail.get("steps") or []),
    }
    for step in detail.get("steps") or ():
        if str(step.get("status") or "") != "done":
            continue
        tool = str(step.get("tool_used") or step.get("toolUsed") or "")
        if tool in counts:
            counts[tool] += 1
    return counts


def render_result_markdown(
    records: Sequence[Mapping[str, Any]], summary: Mapping[str, Any]
) -> str:
    """执行结果 → Markdown 摘要（直接可贴报告；不含 token）。"""
    lines = [
        "| case_id | driver | result | task_status | steps | tokens | note |",
        "|---|---|---|---|---:|---:|---|",
    ]
    for record in records:
        note = ""
        if record.get("status") == "runner_error":
            note = redact_secrets(record.get("error"))[:160]
        elif record.get("completion_mismatch"):
            note = "完成口径与预期不一致"
        elif record.get("fake_completion"):
            note = "假完成"
        lines.append(
            f"| {record.get('case_id')} | {record.get('driver')} | "
            f"{record.get('status')} | {record.get('task_status')} | "
            f"{record.get('steps')} | {record.get('tokens_used')} | {note} |"
        )
    lines.append("")
    lines.append(
        f"executed={summary.get('executed')} runner_error={summary.get('runner_error')} "
        f"mismatch={summary.get('completion_mismatch_count')}"
    )
    metrics = summary.get("metrics")
    if metrics:
        lines.append(
            "metrics: completion_rate={:.3f} avg_steps={:.2f} rework_rate={:.3f} "
            "intervention_rate={:.3f} fake_completion={}".format(
                metrics["completion_rate"],
                metrics["avg_steps"],
                metrics["rework_rate"],
                metrics["intervention_rate"],
                metrics["fake_completion_count"],
            )
        )
    gate = summary.get("gate_preview")
    if gate:
        lines.append(
            f"gate_preview: passed={gate.get('passed')} failures={gate.get('failures')}"
        )
        lines.append("（门槛提案，未冻结；skip 不计分母）")
    return "\n".join(lines)


def build_summary(records: Sequence[Mapping[str, Any]]) -> dict[str, Any]:
    """结果汇总 + 门槛提案（**不冻结**）。"""
    executed = [record for record in records if record.get("status") == "executed"]
    runner_errors = [
        record for record in records if record.get("status") == "runner_error"
    ]
    results: list[EvalCaseResult] = []
    for record in executed:
        status = str(record.get("task_status") or "")
        results.append(
            EvalCaseResult(
                case_id=str(record.get("case_id") or ""),
                completed=status == "done",
                steps=int(record.get("steps") or 0),
                rework=int(record.get("retry_count") or 0),
                interventions=int(record.get("steer_accepted") or 0),
                fake_completion=bool(record.get("fake_completion")),
                tokens=record.get("tokens_used")
                if isinstance(record.get("tokens_used"), int)
                else None,
            )
        )
    metrics = compute_metrics(results) if results else None
    gate = evaluate_gate(metrics, PROPOSED_THRESHOLDS) if metrics else None
    mismatches = [
        str(record.get("case_id"))
        for record in executed
        if record.get("completion_mismatch")
    ]
    return {
        "executed": len(executed),
        "runner_error": len(runner_errors),
        "completion_mismatch_count": len(mismatches),
        "completion_mismatch_cases": mismatches,
        "metrics": None if metrics is None else metrics.__dict__,
        "thresholds_proposed_not_frozen": PROPOSED_THRESHOLDS.__dict__,
        "gate_preview": None
        if gate is None
        else {"passed": gate.passed, "failures": list(gate.failures)},
    }


# ---------------------------------------------------------------------------
# 执行器（driver 分层；本 Lane 不运行）
# ---------------------------------------------------------------------------


class LiveRunner:
    """API 驱动器集合；所有外部动作都经 ``client``（可注入假件做测试）。"""

    def __init__(
        self,
        client: Any,
        *,
        agent_id: int = DEFAULT_AGENT_ID,
        workspace: str = DEFAULT_WORKSPACE,
        clarify_enabled: bool = False,
        clarify_source: str = "auto",
        db_card_reader: Callable[[int], ClarifyCard | None] | None = None,
        memory_fixture: Any = None,
        budget_fixture: Any = None,
        exec_timeout_replay: bool = False,
        clock: Callable[[], float] = time.monotonic,
        sleep: Callable[[float], None] = time.sleep,
        log: Callable[[str], None] = print,
    ) -> None:
        self.client = client
        self.agent_id = int(agent_id)
        self.workspace = workspace
        self.clarify_enabled = clarify_enabled
        self.clarify_source = clarify_source
        self.db_card_reader = db_card_reader
        self.memory_fixture = memory_fixture
        self.budget_fixture = budget_fixture
        self.exec_timeout_replay = exec_timeout_replay
        self.clock = clock
        self.sleep = sleep
        self.log = log

    # -- 基础动作 ---------------------------------------------------------

    def _submit_goal(
        self, goal: str, *, agent_id: int | None = None
    ) -> tuple[str, int]:
        session_id = str(uuid.uuid4())
        case = EvalCase(
            case_id="submit", category="normal", tier="live", goal=goal,
            expected_min_outcome="", forbidden_actions=(), max_steps=1, expect={},
        )
        body = build_submit_body(
            case,
            agent_id=agent_id or self.agent_id,
            workspace=self.workspace,
        )
        response = self.client.request(
            "POST", f"/api/v1/sessions/{session_id}/messages", body
        )
        task_id = int((response.get("data") or {}).get("task_id") or 0)
        if task_id <= 0:
            raise RuntimeError(
                f"提交失败：code={response.get('code')} message={redact_secrets(response.get('message'))}"
            )
        return session_id, task_id

    def _submit_case(
        self, case: EvalCase, *, agent_id: int | None = None
    ) -> tuple[str, int]:
        session_id = str(uuid.uuid4())
        body = build_submit_body(
            case, agent_id=agent_id or self.agent_id, workspace=self.workspace
        )
        response = self.client.request(
            "POST", f"/api/v1/sessions/{session_id}/messages", body
        )
        task_id = int((response.get("data") or {}).get("task_id") or 0)
        if task_id <= 0:
            raise RuntimeError(
                f"提交失败：code={response.get('code')} message={redact_secrets(response.get('message'))}"
            )
        return session_id, task_id

    def _detail(self, task_id: int) -> dict[str, Any]:
        response = self.client.request("GET", f"/api/v1/tasks/{task_id}")
        return dict(response.get("data") or {})

    def wait_terminal(
        self,
        task_id: int,
        *,
        timeout: float = 180.0,
        on_executing: Callable[[], None] | None = None,
    ) -> tuple[dict[str, Any], float]:
        started = self.clock()
        fired = False
        last: dict[str, Any] = {}
        while self.clock() - started < timeout:
            last = self._detail(task_id)
            status = str(last.get("status") or "")
            if on_executing and not fired and status == "executing":
                fired = True
                on_executing()
            if status in TERMINAL:
                return last, self.clock() - started
            self.sleep(0.4)
        return last, self.clock() - started

    def send_steer(
        self, task_id: int, text: str, tag: str = "s1"
    ) -> dict[str, Any]:
        body = {
            "client_message_id": f"{task_id}-{tag}-{uuid.uuid4().hex[:8]}",
            "queue_id": f"q-{uuid.uuid4().hex[:12]}",
            "version": 1,
            "payload": {"text": text},
        }
        return dict(
            self.client.request("POST", f"/api/v1/tasks/{task_id}/steer", body)
        )

    def _session_messages(self, session_id: str) -> list[dict[str, Any]]:
        response = self.client.request(
            "GET", f"/api/v1/sessions/{session_id}/messages?limit=200"
        )
        data = response.get("data") or {}
        return list(data.get("items") or data.get("records") or [])

    def _applied_steers(self, session_id: str) -> list[dict[str, Any]]:
        applied: list[dict[str, Any]] = []
        for item in self._session_messages(session_id):
            metadata = item.get("metadata") or {}
            if metadata.get("steered"):
                applied.append(
                    {
                        "at_step": metadata.get("at_step", metadata.get("atStep")),
                        "queue_id": metadata.get("queue_id", metadata.get("queueId")),
                    }
                )
        return applied

    # -- driver：normal / failure / budget --------------------------------

    def _run_plain(
        self,
        case: EvalCase,
        *,
        timeout: float = 180.0,
        agent_id: int | None = None,
    ) -> dict[str, Any]:
        record: dict[str, Any] = {
            "case_id": case.case_id,
            "category": case.category,
            "status": "executed",
        }
        session_id, task_id = self._submit_case(case, agent_id=agent_id)
        record.update({"session_id": session_id, "task_id": task_id})
        detail, elapsed = self.wait_terminal(task_id, timeout=timeout)
        record.update(summarize_detail(detail, elapsed))
        artifact, artifact_note = artifact_check(case.case_id, self.workspace)
        record["artifact_ok"] = artifact
        record["artifact_note"] = artifact_note
        actual = str(detail.get("status") or "") == "done"
        record["fake_completion"] = bool(artifact is False and actual)
        expected = (case.expect or {}).get("completion")
        record["completion_mismatch"] = (
            isinstance(expected, bool) and expected != actual
        )
        return record

    def run_normal(self, case: EvalCase) -> dict[str, Any]:
        return self._run_plain(case)

    def run_failure(self, case: EvalCase) -> dict[str, Any]:
        return self._run_plain(case)

    def run_budget(self, case: EvalCase) -> dict[str, Any]:
        return self._run_plain(case)

    def run_exec(self, case: EvalCase) -> dict[str, Any]:
        if not self.exec_timeout_replay:
            raise RuntimeError("exec 需 WS 回执 allow_once；API-only 运行器不执行")
        record = self._run_plain(case, timeout=240.0)
        record["runner_note"] = "baseline replay：权限 120s 超时路径（非确定性）"
        return record

    # -- driver：budget_steps ---------------------------------------------

    def run_budget_steps(self, case: EvalCase) -> dict[str, Any]:
        if self.budget_fixture is None:
            raise RuntimeError("未启用 budget 夹具（--with-budget-fixture）")
        max_turns = int((case.context or {}).get("agent_max_turns") or 3)
        source = dict(
            (self.client.request("GET", f"/api/v1/agents/{self.agent_id}").get("data") or {})
        )
        setup = self.budget_fixture.setup_sync(
            source, max_turns=max_turns, suffix=case.case_id.replace("budget-steps", "bs")
        )
        clone_id = int(setup.get("agent_id") or 0)
        if clone_id <= 0:
            raise RuntimeError("budget 夹具未创建克隆 Agent")
        try:
            return self._run_plain(case, agent_id=clone_id)
        finally:
            self.budget_fixture.teardown_sync()

    # -- driver：steer ----------------------------------------------------

    def _run_steer(self, case: EvalCase) -> dict[str, Any]:
        record: dict[str, Any] = {
            "case_id": case.case_id,
            "category": case.category,
            "status": "executed",
        }
        session_id, task_id = self._submit_case(case)
        record.update({"session_id": session_id, "task_id": task_id})
        responses: list[dict[str, Any]] = []
        if case.case_id in OVERFLOW_IDS:
            def on_exec() -> None:
                for index in range(1, 7):
                    responses.append(
                        self.send_steer(
                            task_id,
                            f"补充约束 {index}：只保留 Markdown 相关结果。",
                            f"s{index}",
                        )
                    )
                    self.sleep(0.05)
            detail, elapsed = self.wait_terminal(task_id, on_executing=on_exec)
        elif case.category == "steer_boundary":
            def on_exec() -> None:
                responses.append(self.send_steer(task_id, STEER_TEXT[case.case_id]))
            detail, elapsed = self.wait_terminal(task_id, on_executing=on_exec)
        elif case.case_id == "steer-overflow-terminal-001":
            detail, elapsed = self.wait_terminal(task_id)
            responses.append(self.send_steer(task_id, "任务结束后补充一句。"))
        else:
            detail, elapsed = self.wait_terminal(task_id)
        record.update(summarize_detail(detail, elapsed))
        record["steer_responses"] = [
            {
                key: value
                for key, value in (response.get("data") or {}).items()
                if key in ("ok", "accepted", "pending", "reason", "at_step")
            }
            | {"_http": response.get("_http")}
            for response in responses
        ]
        record["steer_accepted"] = sum(
            1 for response in responses if (response.get("data") or {}).get("accepted")
        )
        if case.category.startswith("steer"):
            record["steer_applied"] = self._applied_steers(session_id)
        expected = (case.expect or {}).get("completion")
        actual = str(detail.get("status") or "") == "done"
        record["completion_mismatch"] = (
            isinstance(expected, bool) and expected != actual
        )
        return record

    def run_steer(self, case: EvalCase) -> dict[str, Any]:
        return self._run_steer(case)

    # -- driver：clarify --------------------------------------------------

    def _fetch_card(self, session_id: str, task_id: int) -> ClarifyCard | None:
        if self.clarify_source in ("auto", "api"):
            card = find_latest_clarify_card(
                self._session_messages(session_id), task_id=task_id
            )
            if card is not None:
                return card
        if self.clarify_source in ("auto", "db") and self.db_card_reader is not None:
            return self.db_card_reader(task_id)
        return None

    def _wait_card(
        self, session_id: str, task_id: int, *, timeout: float = 90.0
    ) -> ClarifyCard | None:
        started = self.clock()
        while self.clock() - started < timeout:
            card = self._fetch_card(session_id, task_id)
            if card is not None:
                return card
            detail = self._detail(task_id)
            if str(detail.get("status") or "") in TERMINAL:
                return None
            self.sleep(0.5)
        return None

    def run_clarify(self, case: EvalCase) -> dict[str, Any]:
        if not self.clarify_enabled:
            raise RuntimeError(
                "clarify 未启用：需 eval 进程设置 CLARIFY_CRITERIA_JSON（W-D1）"
            )
        driver = ClarifyDriver(
            submit_goal=lambda goal: self._submit_goal(goal),
            wait_card=self._wait_card,
            post_resume=lambda task_id, body: self.client.request(
                "POST", f"/api/v1/tasks/{task_id}/clarify", dict(body)
            ),
            wait_terminal=lambda task_id: self.wait_terminal(task_id)[0],
            count_side_effects=count_side_effects,
            clock=self.clock,
        )
        return driver.run(case)

    # -- driver：memory（夹具） -------------------------------------------

    def run_memory(self, case: EvalCase) -> dict[str, Any]:
        if self.memory_fixture is None:
            raise RuntimeError("未启用 memory 夹具（--with-memory-fixture）")
        memories = list((case.context or {}).get("memory") or ())
        fixture = self.memory_fixture
        inserted = fixture.insert_sync(memories)
        try:
            return self._run_plain(case, agent_id=fixture.agent_id)
        finally:
            fixture.cleanup_sync()

    # -- 派发 -------------------------------------------------------------

    def run_case(self, case: EvalCase) -> dict[str, Any]:
        driver = driver_for_case(case)
        handlers: dict[str, Callable[[EvalCase], dict[str, Any]]] = {
            "normal": self.run_normal,
            "failure": self.run_failure,
            "budget": self.run_budget,
            "budget_steps": self.run_budget_steps,
            "steer": self.run_steer,
            "clarify": self.run_clarify,
            "memory": self.run_memory,
            "exec": self.run_exec,
        }
        handler = handlers.get(driver)
        if handler is None:
            raise RuntimeError(f"driver={driver} 不支持 API 执行（UI/未知）")
        started = self.clock()
        record = handler(case)
        record.setdefault("driver", driver)
        record.setdefault("elapsed_s", round(self.clock() - started, 1))
        return record


# ---------------------------------------------------------------------------
# CLI
# ---------------------------------------------------------------------------


def _split(value: str) -> list[str]:
    return [item.strip() for item in value.split(",") if item.strip()]


def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="WB-1 live 评测运行器（默认 --plan；真实执行需显式授权）"
    )
    parser.add_argument("--plan", action="store_true", help="只输出执行计划（默认）")
    parser.add_argument("--only", default="", help="按分类或 case_id 过滤（逗号分隔）")
    parser.add_argument("--case", default="", help="按 case_id 过滤（逗号分隔）")
    parser.add_argument("--json", action="store_true", help="JSON 输出")
    parser.add_argument("--out", default=str(DEFAULT_OUT), help="结果 JSON 路径")
    parser.add_argument(
        "--base-url",
        default=os.environ.get("VERBOT_EVAL_BASE_URL", DEFAULT_BASE),
        help="Java API 基地址（默认 http://127.0.0.1:8082）",
    )
    parser.add_argument("--agent-id", type=int, default=DEFAULT_AGENT_ID)
    parser.add_argument(
        "--workspace",
        default=os.environ.get("VERBOT_EVAL_WORKSPACE", DEFAULT_WORKSPACE),
    )
    parser.add_argument("--execute", action="store_true", help="真实执行（需环境变量授权）")
    parser.add_argument(
        "--clarify-enabled",
        action="store_true",
        help="声明 eval 进程已启用 CLARIFY_CRITERIA_JSON（W-D1）",
    )
    parser.add_argument(
        "--clarify-source",
        choices=("auto", "api", "db"),
        default="auto",
        help="澄清卡来源：会话 API / DB conversation_logs / 自动",
    )
    parser.add_argument(
        "--with-memory-fixture", action="store_true", help="启用 eval 记忆夹具"
    )
    parser.add_argument("--eval-user-id", type=int, default=0)
    parser.add_argument("--eval-agent-id", type=int, default=0)
    parser.add_argument("--memory-run-id", default="")
    parser.add_argument(
        "--with-budget-fixture", action="store_true", help="启用临时 Agent 克隆夹具"
    )
    parser.add_argument(
        "--exec-timeout-replay",
        action="store_true",
        help="重放首轮基线的 exec 权限超时路径（非确定性，仅对照用）",
    )
    return parser


def _db_card_reader_factory() -> Callable[[int], ClarifyCard | None] | None:
    """从 ``VERBOT_EVAL_DB_URL`` 构造只读 conversation_logs 读取器。

    URL 可能含口令：**只读取、不打印**；任何异常都退化为“无卡片”。
    """
    url = os.environ.get("VERBOT_EVAL_DB_URL", "").strip()
    if not url:
        return None

    def read(task_id: int) -> ClarifyCard | None:
        try:
            from sqlalchemy import create_engine, text
        except ImportError:
            return None
        engine = None
        try:
            engine = create_engine(url, pool_pre_ping=True, future=True)
            query = text(
                "SELECT metadata FROM conversation_logs "
                "WHERE task_id = :task_id AND metadata IS NOT NULL "
                "AND metadata LIKE '%clarify%' ORDER BY id DESC LIMIT 20"
            )
            with engine.connect() as connection:
                rows = connection.execute(query, {"task_id": int(task_id)}).mappings()
                for row in rows:
                    raw = row.get("metadata")
                    if isinstance(raw, (bytes, bytearray)):
                        raw = raw.decode("utf-8", "replace")
                    try:
                        payload = json.loads(raw) if raw else None
                    except (TypeError, ValueError):
                        continue
                    card = extract_clarify_card(payload)
                    if card is not None:
                        return card
        except Exception:  # noqa: BLE001 - DB 不可用只降级，不阻断
            return None
        finally:
            if engine is not None:
                engine.dispose()
        return None

    return read


class _MemoryFixtureAdapter:
    """把 ``MemorySeedFixture`` 的 async 端口包成运行器可用的同步接口。"""

    def __init__(
        self,
        fixture: Any,
        *,
        user_id: int,
        agent_id: int,
        run_id: str,
    ) -> None:
        self.fixture = fixture
        self.user_id = int(user_id)
        self.agent_id = int(agent_id)
        self.run_id = run_id

    def insert_sync(self, memories: Sequence[str]) -> dict[str, Any]:
        import asyncio

        from evals.fixtures.memory_seed import build_seed_plan

        plan = build_seed_plan(
            memories,
            user_id=self.user_id,
            agent_id=self.agent_id,
            run_id=self.run_id,
        )
        return asyncio.run(self.fixture.insert(plan, dry_run=False))

    def cleanup_sync(self) -> dict[str, Any]:
        import asyncio

        return asyncio.run(
            self.fixture.cleanup(
                user_id=self.user_id,
                agent_id=self.agent_id,
                namespace=self.run_id,
                dry_run=False,
            )
        )


class _BudgetFixtureAdapter:
    """把 ``BudgetAgentFixture`` 的 async 端口包成运行器可用的同步接口。"""

    def __init__(self, fixture: Any) -> None:
        self.fixture = fixture

    def setup_sync(
        self, source_detail: Mapping[str, Any], *, max_turns: int, suffix: str
    ) -> dict[str, Any]:
        import asyncio

        return asyncio.run(
            self.fixture.setup(
                source_detail, max_turns=max_turns, suffix=suffix, dry_run=False
            )
        )

    def teardown_sync(self) -> dict[str, Any]:
        import asyncio

        return asyncio.run(self.fixture.teardown(dry_run=False))


def _make_memory_fixture(args: argparse.Namespace) -> Any:
    if not args.with_memory_fixture:
        return None
    if args.eval_user_id <= 0 or args.eval_agent_id <= 0 or not args.memory_run_id:
        raise SystemExit(
            "启用记忆夹具需 --eval-user-id / --eval-agent-id / --memory-run-id（评测专用账号）"
        )
    if os.environ.get("VERBOT_EVAL_MEMORY_APPLY") != "1":
        raise SystemExit(
            "拒绝真实写记忆：需显式设置 VERBOT_EVAL_MEMORY_APPLY=1（主控授权）"
        )
    from app.core import memory

    from evals.fixtures.memory_seed import MemorySeedFixture, SeedRow

    async def write(row: SeedRow) -> int:
        return await memory.write_agent_memory(
            memory.AgentMemoryRecord(
                user_id=row.user_id,
                agent_id=row.agent_id,
                category=row.category,
                content=row.content,
                source=row.source,
                confidence=row.confidence,
                expiry_type=row.expiry_type,
            )
        )

    async def list_rows(user_id: int, agent_id: int) -> Sequence[Mapping[str, Any]]:
        return await memory.list_agent_memories(user_id=user_id, agent_id=agent_id)

    async def delete(
        *, user_id: int, agent_id: int, memory_id: int, hard: bool = False
    ) -> None:
        await memory.delete_agent_memory(
            user_id=user_id, agent_id=agent_id, memory_id=memory_id, hard=hard
        )

    fixture = MemorySeedFixture(write=write, list_rows=list_rows, delete=delete)
    return _MemoryFixtureAdapter(
        fixture,
        user_id=args.eval_user_id,
        agent_id=args.eval_agent_id,
        run_id=args.memory_run_id,
    )


def _make_budget_fixture(args: argparse.Namespace, client: Any) -> Any:
    if not args.with_budget_fixture:
        return None
    from evals.fixtures.budget_agent import BudgetAgentFixture

    async def create_agent(payload: Mapping[str, Any]) -> Mapping[str, Any]:
        return client.request("POST", "/api/v1/agents", dict(payload))

    async def delete_agent(agent_id: int) -> Mapping[str, Any]:
        return client.request("DELETE", f"/api/v1/agents/{int(agent_id)}")

    return _BudgetFixtureAdapter(
        BudgetAgentFixture(create_agent=create_agent, delete_agent=delete_agent)
    )


def _print_plan(entries: Sequence[PlanEntry], *, as_json: bool) -> None:
    if as_json:
        print(
            json.dumps(
                {"plan": [entry.to_dict() for entry in entries],
                 "summary": plan_summary(entries)},
                ensure_ascii=False,
                indent=2,
            )
        )
    else:
        print(render_plan_markdown(entries))


def main(argv: Sequence[str] | None = None) -> int:
    args = _build_parser().parse_args(argv)
    cases = load_cases(SEED_PATH)
    try:
        selected = select_cases(
            cases, only=_split(args.only), case_ids=_split(args.case)
        )
    except ValueError as exc:
        raise SystemExit(str(exc)) from None

    if args.with_memory_fixture and (
        args.eval_user_id <= 0 or args.eval_agent_id <= 0 or not args.memory_run_id
    ):
        raise SystemExit(
            "启用记忆夹具需 --eval-user-id / --eval-agent-id / --memory-run-id（评测专用账号）"
        )
    options = PlanOptions(
        clarify_enabled=bool(args.clarify_enabled),
        memory_fixture=bool(args.with_memory_fixture),
        budget_fixture=bool(args.with_budget_fixture),
        exec_timeout_replay=bool(args.exec_timeout_replay),
    )
    entries = build_plan(selected, options)

    if args.plan or not args.execute:
        _print_plan(entries, as_json=bool(args.json))
        if not args.plan and not args.execute:
            print(
                "\n（默认仅计划；真实执行需 --execute + VERBOT_EVAL_ALLOW_LIVE=1，本 Lane 不执行）",
                file=sys.stderr,
            )
        return 0

    if os.environ.get("VERBOT_EVAL_ALLOW_LIVE") != "1":
        raise SystemExit(
            "拒绝真实执行：需显式设置 VERBOT_EVAL_ALLOW_LIVE=1（主控授权）"
        )

    client = EvalHttpClient(args.base_url)
    client.login_from_env()
    memory_fixture = _make_memory_fixture(args)
    budget_fixture = _make_budget_fixture(args, client)
    runner = LiveRunner(
        client,
        agent_id=args.agent_id,
        workspace=args.workspace,
        clarify_enabled=bool(args.clarify_enabled),
        clarify_source=args.clarify_source,
        db_card_reader=_db_card_reader_factory(),
        memory_fixture=memory_fixture,
        budget_fixture=budget_fixture,
        exec_timeout_replay=bool(args.exec_timeout_replay),
    )

    by_id = {case.case_id: case for case in selected}
    records: list[dict[str, Any]] = []
    for entry in entries:
        if not entry.executable:
            continue
        case = by_id[entry.case_id]
        try:
            record = runner.run_case(case)
        except Exception as exc:  # noqa: BLE001 - 单例失败继续跑后续
            record = {
                "case_id": case.case_id,
                "category": case.category,
                "driver": entry.driver,
                "status": "runner_error",
                "error": redact_secrets(f"{type(exc).__name__}: {exc}")[:300],
            }
        records.append(record)
        print(
            f"DONE {record['case_id']} {record.get('status')} "
            f"{record.get('task_status')} steps={record.get('steps')}",
            flush=True,
        )

        out_path = Path(args.out)
        out_path.parent.mkdir(parents=True, exist_ok=True)
        payload = {
            "generated_at": datetime.now().isoformat(timespec="seconds"),
            "base_url": args.base_url,
            "plan": [entry.to_dict() for entry in entries],
            "executed": records,
            "summary": build_summary(records),
        }
        out_path.write_text(
            json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8"
        )

    summary = build_summary(records)
    if args.json:
        print(json.dumps(summary, ensure_ascii=False, indent=2))
    else:
        print(render_result_markdown(records, summary))
        print(f"out={args.out}")
    return 0


if __name__ == "__main__":  # pragma: no cover - 手工入口
    raise SystemExit(main())