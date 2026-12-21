#!/usr/bin/env python3
"""LA-2 / LA-10 产品评测采集器（真实后端数据 → product_eval 指标与门禁）。

用途
----
从真实 MySQL 后端按时间窗口采集任务结果，构造 ``EvalCaseResult``，调用
``app.core.product_eval.compute_metrics / evaluate_gate`` 输出 JSON 报告。
零 LLM、不造数：只统计真实表（tasks / task_steps / task_events / llm_usage）。

口径（docs/06-learning-adaptation-design.md §6.6）
--------------------------------------------------
- ``completed``：终态 ``done`` 且无 failed/unverified 写后校验事件（verify 失败不算完成）；
- ``steps``：task_steps 行数；
- ``rework``：tasks.retry_count；
- ``interventions``：clarify_requested / steer_applied / plan_confirmed 事件数；
- ``fake_completion``：终态 done 但结果摘要含未通过写后校验/假完成标记（专门规则）；
- ``tokens``：llm_usage 输入+输出 token 合计（无记账为 None，不伪造 0）。

运行示例
--------
    py -3.14 scripts/eval_product.py --window 7d --output output/eval-product.json
    py -3.14 scripts/eval_product.py --window 24h --user-id 1 --min-completion-rate 0.8
"""

from __future__ import annotations

import argparse
import json
import sys
from dataclasses import asdict
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Iterable, Mapping, Sequence

REPO_ROOT = Path(__file__).resolve().parents[1]
AI_PYTHON_DIR = REPO_ROOT / "ai-python"
if str(AI_PYTHON_DIR) not in sys.path:
    sys.path.insert(0, str(AI_PYTHON_DIR))

from app.core.product_eval import (  # noqa: E402
    EvalCaseResult,
    EvalThresholds,
    compute_metrics,
    evaluate_gate,
)

_FAKE_COMPLETION_MARKERS = ("⚠️", "未通过写后校验", "写后校验未通过", "假完成")


def parse_window(window: str, *, now: datetime | None = None) -> datetime:
    """解析时间窗口（如 7d / 24h / 60m）为 UTC 起点。"""
    import re

    text = str(window or "").strip().lower()
    match = re.match(r"^(\d{1,4})([dhm])$", text)
    if not match:
        raise ValueError("window 格式非法（示例：7d/24h/60m）")
    amount = int(match.group(1))
    if amount <= 0:
        raise ValueError("window 必须大于 0")
    unit = match.group(2)
    current = now or datetime.now(timezone.utc)
    if unit == "d":
        delta = timedelta(days=amount)
    elif unit == "h":
        delta = timedelta(hours=amount)
    else:
        delta = timedelta(minutes=amount)
    return current - delta


def build_case_results(rows: Iterable[Mapping[str, Any]]) -> list[EvalCaseResult]:
    """把真实 SQL 行转换为 ``EvalCaseResult``（纯转换，便于单测）。"""
    results: list[EvalCaseResult] = []
    for row in rows:
        task_id = row.get("id")
        status = str(row.get("status") or "").strip().lower()
        verify_failed = bool(row.get("verify_failed"))
        summary = str(row.get("result_summary") or "")
        completed = status == "done" and not verify_failed
        fake_completion = bool(
            completed and any(marker in summary for marker in _FAKE_COMPLETION_MARKERS)
        )
        steps = max(0, int(row.get("steps") or 0))
        rework = max(0, int(row.get("retry_count") or 0))
        interventions = max(0, int(row.get("interventions") or 0))
        tokens_raw = row.get("tokens")
        tokens = int(tokens_raw) if tokens_raw is not None and int(tokens_raw) > 0 else None
        results.append(
            EvalCaseResult(
                case_id=f"task-{task_id}",
                completed=completed,
                steps=steps,
                rework=rework,
                interventions=interventions,
                fake_completion=fake_completion,
                tokens=tokens,
            )
        )
    return results


_TASK_QUERY = """
SELECT
  t.id,
  t.status,
  t.retry_count,
  t.result_summary,
  (SELECT COUNT(*) FROM task_steps s WHERE s.task_id = t.id) AS steps,
  (SELECT COUNT(*) FROM task_events e
     WHERE e.task_id = t.id
       AND e.event_type IN ('clarify_requested', 'steer_applied', 'plan_confirmed')
  ) AS interventions,
  EXISTS(
    SELECT 1 FROM task_events e
    WHERE e.task_id = t.id AND (
      (e.event_type = 'verification_result'
        AND JSON_UNQUOTE(JSON_EXTRACT(e.payload, '$.status')) IN ('failed', 'unverified'))
      OR (e.event_type = 'completion_decided'
        AND JSON_UNQUOTE(JSON_EXTRACT(e.payload, '$.completed')) = 'false')
    )
  ) AS verify_failed,
  (SELECT COALESCE(SUM(COALESCE(u.input_tokens, 0) + COALESCE(u.output_tokens, 0)), 0)
     FROM llm_usage u WHERE u.task_id = t.id) AS tokens
FROM tasks t
WHERE t.is_deleted = 0 AND t.created_at >= :since
  {user_filter}
  {agent_filter}
ORDER BY t.id ASC
"""


def collect_rows(
    engine: Any,
    *,
    since: datetime,
    user_id: int | None = None,
    agent_id: int | None = None,
) -> list[dict[str, Any]]:
    """从真实 MySQL 读取窗口内任务行（只读 SELECT；参数全参数化）。"""
    from sqlalchemy import text

    filters: list[str] = []
    params: dict[str, Any] = {"since": since.replace(tzinfo=None).strftime("%Y-%m-%d %H:%M:%S")}
    if user_id is not None:
        filters.append("AND t.user_id = :user_id")
        params["user_id"] = int(user_id)
    if agent_id is not None:
        filters.append("AND t.agent_id = :agent_id")
        params["agent_id"] = int(agent_id)
    sql = _TASK_QUERY.format(user_filter="\n  ".join(filters[:1]), agent_filter="\n  ".join(filters[1:]))
    with engine.connect() as conn:
        rows = conn.execute(text(sql), params).mappings().all()
    return [dict(row) for row in rows]


def build_thresholds(args: argparse.Namespace) -> EvalThresholds:
    return EvalThresholds(
        min_completion_rate=float(args.min_completion_rate),
        max_avg_steps=args.max_avg_steps,
        max_rework_rate=args.max_rework_rate,
        max_intervention_rate=args.max_intervention_rate,
        max_fake_completion=int(args.max_fake_completion),
    )


def evaluate_rows(
    rows: Sequence[Mapping[str, Any]],
    thresholds: EvalThresholds,
) -> dict[str, Any]:
    """纯函数：行 → 用例 → 指标 → 门禁（便于 pytest 固定样本断言）。"""
    cases = build_case_results(rows)
    metrics = compute_metrics(cases)
    decision = evaluate_gate(metrics, thresholds)
    return {
        "cases": [asdict(case) for case in cases],
        "metrics": asdict(metrics),
        "gate": {
            "passed": decision.passed,
            "failures": list(decision.failures),
            "thresholds": asdict(thresholds),
        },
    }


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Verbot 产品评测采集器（LA-2 / LA-10）")
    parser.add_argument("--window", default="7d", help="时间窗口（如 7d/24h/60m）")
    parser.add_argument("--user-id", type=int, default=None, help="仅统计指定用户")
    parser.add_argument("--agent-id", type=int, default=None, help="仅统计指定 Agent")
    parser.add_argument("--output", default="", help="JSON 报告输出路径（缺省 stdout）")
    parser.add_argument("--include-cases", action="store_true", help="报告中附逐用例结果")
    parser.add_argument("--min-completion-rate", type=float, default=0.0)
    parser.add_argument("--max-avg-steps", type=float, default=None)
    parser.add_argument("--max-rework-rate", type=float, default=None)
    parser.add_argument("--max-intervention-rate", type=float, default=None)
    parser.add_argument("--max-fake-completion", type=int, default=0)
    parser.add_argument("--dry-run", action="store_true", help="不连库，仅输出空样本指标与门禁")
    args = parser.parse_args(argv)

    now = datetime.now(timezone.utc)
    try:
        since = parse_window(args.window, now=now)
    except ValueError as exc:
        print(f"[eval_product] {exc}", file=sys.stderr)
        return 2

    if args.dry_run:
        rows: list[dict[str, Any]] = []
    else:
        from app.core.memory import get_engine

        rows = collect_rows(
            get_engine(),
            since=since,
            user_id=args.user_id,
            agent_id=args.agent_id,
        )

    thresholds = build_thresholds(args)
    evaluated = evaluate_rows(rows, thresholds)
    report: dict[str, Any] = {
        "window": args.window,
        "since": since.isoformat(),
        "collected_at": now.isoformat(),
        "total_cases": len(rows),
        "metrics": evaluated["metrics"],
        "gate": evaluated["gate"],
    }
    if args.include_cases:
        report["cases"] = evaluated["cases"]

    payload = json.dumps(report, ensure_ascii=False, indent=2)
    if args.output:
        output_path = Path(args.output)
        if not output_path.is_absolute():
            output_path = REPO_ROOT / output_path
        output_path.parent.mkdir(parents=True, exist_ok=True)
        output_path.write_text(payload + "\n", encoding="utf-8")
        print(f"[eval_product] 报告已写入：{output_path}")
    else:
        print(payload)

    if not evaluated["gate"]["passed"]:
        for failure in evaluated["gate"]["failures"]:
            print(f"[eval_product] 门禁失败：{failure}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
