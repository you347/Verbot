"""LA-2 / LA-10 单测：scripts/eval_product.py 采集转换与固定样本门禁。

不连真 MySQL：用固定样本行验证 EvalCaseResult 转换、product_eval 指标与门禁。
"""

from __future__ import annotations

import importlib.util
from datetime import datetime, timezone
from pathlib import Path

import pytest

from app.core.product_eval import EvalThresholds

_REPO = Path(__file__).resolve().parents[2]
_SCRIPT = _REPO / "scripts" / "eval_product.py"


def _load_module():
    spec = importlib.util.spec_from_file_location("eval_product_script", _SCRIPT)
    module = importlib.util.module_from_spec(spec)
    assert spec and spec.loader
    spec.loader.exec_module(module)
    return module


eval_product = _load_module()


FIXED_ROWS = [
    {
        "id": 1,
        "status": "done",
        "retry_count": 0,
        "result_summary": "周报已生成",
        "steps": 3,
        "interventions": 0,
        "verify_failed": 0,
        "tokens": 1200,
    },
    {
        "id": 2,
        "status": "done",
        "retry_count": 1,
        "result_summary": "重试后完成",
        "steps": 4,
        "interventions": 1,
        "verify_failed": 0,
        "tokens": 800,
    },
    {
        "id": 3,
        "status": "done",
        "retry_count": 0,
        "result_summary": "写后校验未通过，请重试",
        "steps": 2,
        "interventions": 2,
        "verify_failed": 0,
        "tokens": 0,
    },
    {
        "id": 4,
        "status": "error",
        "retry_count": 2,
        "result_summary": "失败",
        "steps": 5,
        "interventions": 0,
        "verify_failed": 1,
        "tokens": None,
    },
]


def test_parse_window_accepts_units_and_rejects_bad() -> None:
    now = datetime(2026, 12, 20, 12, 0, tzinfo=timezone.utc)
    assert eval_product.parse_window("7d", now=now) == datetime(2026, 12, 13, 12, 0, tzinfo=timezone.utc)
    assert eval_product.parse_window("24h", now=now) == datetime(2026, 12, 19, 12, 0, tzinfo=timezone.utc)
    assert eval_product.parse_window("60m", now=now) == datetime(2026, 12, 20, 11, 0, tzinfo=timezone.utc)
    for bad in ("", "7", "0d", "1w", "abc"):
        with pytest.raises(ValueError):
            eval_product.parse_window(bad, now=now)


def test_build_case_results_follows_product_eval_contract() -> None:
    cases = eval_product.build_case_results(FIXED_ROWS)
    assert len(cases) == 4
    assert cases[0].case_id == "task-1"
    assert cases[0].completed is True
    assert cases[0].steps == 3
    assert cases[0].tokens == 1200
    # verify_failed 的 done 任务不算完成
    assert cases[3].completed is False
    assert cases[3].tokens is None
    # 假完成规则：done 且摘要含未通过写后校验标记
    assert cases[2].fake_completion is True
    assert cases[2].tokens is None  # 0 token 记为未采集，不伪造 0
    # 重试与介入
    assert cases[1].rework == 1
    assert cases[1].interventions == 1
    # 全部通过 product_eval 合法性校验（compute_metrics 内部会校验）
    metrics = eval_product.compute_metrics(cases)
    assert metrics.total == 4
    assert metrics.completed == 3
    assert metrics.completion_rate == pytest.approx(0.75)
    assert metrics.rework_rate == pytest.approx(0.5)
    assert metrics.fake_completion_count == 1


def test_evaluate_rows_gate_passes_and_fails_with_fixed_sample() -> None:
    passed = eval_product.evaluate_rows(
        FIXED_ROWS,
        EvalThresholds(
            min_completion_rate=0.75,
            max_avg_steps=4.0,
            max_rework_rate=0.5,
            max_intervention_rate=0.5,
            max_fake_completion=1,
        ),
    )
    assert passed["gate"]["passed"] is True
    assert passed["gate"]["failures"] == []
    assert passed["metrics"]["completion_rate"] == pytest.approx(0.75)

    failed = eval_product.evaluate_rows(
        FIXED_ROWS,
        EvalThresholds(min_completion_rate=0.8, max_fake_completion=0),
    )
    assert failed["gate"]["passed"] is False
    joined = "\n".join(failed["gate"]["failures"])
    assert "completion_rate" in joined
    assert "fake_completion_count=1" in joined


def test_cli_dry_run_outputs_json_report(capsys: pytest.CaptureFixture[str]) -> None:
    code = eval_product.main(["--dry-run", "--window", "7d"])
    assert code == 0
    out = capsys.readouterr().out
    assert '"metrics"' in out
    assert '"gate"' in out
    assert '"total_cases": 0' in out


def test_cli_dry_run_gate_failure_returns_nonzero() -> None:
    code = eval_product.main(["--dry-run", "--min-completion-rate", "0.9"])
    assert code == 1
