"""本文件用途：产品级评测指标纯核心（目标驱动 Agent 的“任务是否办成”口径）。

为什么不是看功能测试
--------------------
现有 pytest / vitest / 真壳门禁证明的是“契约与交互正确”；产品要回答的是另一组问题：
目标说清后有多少比例真正完成、平均几步、返工几次、用户需要介入几次、有没有“假完成”。
本模块只做**纯统计与门禁判定**：输入一组 EvalCaseResult，输出指标与阈值判定，零 IO、
零 LLM、零第三方依赖。真实评测数据由实现卡/主控 G3 采集（真实后端或真壳），本模块不造数。

指标口径（冻结在 SE 设计文档里，避免多口径）
------------------------------------------
- completion_rate：completed=True 的用例占比（**唯一完成口径**，不看模型自述）；
- avg_steps：平均执行步数（含工具步；按 EvalCaseResult.steps 统计）；
- rework_rate：发生返工（rework>0）的用例占比；
- intervention_rate：需要用户介入（clarify/确认/steer 等 interventions>0）的用例占比；
- fake_completion_count：被标记为假完成的用例数（completed=True 但实际未交付）；
- avg_tokens：有 token 记账的用例均值（None 表示本轮未采集）。
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Sequence


@dataclass(frozen=True)
class EvalCaseResult:
    """一条产品评测用例的执行结果（真实采集值，不由本模块生成）。"""

    case_id: str
    completed: bool
    steps: int
    rework: int = 0
    interventions: int = 0
    fake_completion: bool = False
    tokens: int | None = None


@dataclass(frozen=True)
class EvalMetrics:
    total: int
    completed: int
    completion_rate: float
    avg_steps: float
    rework_rate: float
    intervention_rate: float
    fake_completion_count: int
    avg_tokens: float | None


@dataclass(frozen=True)
class EvalThresholds:
    """G3 产品门槛（建议值由主控与用户校准；未实测前不要写成“已达标”）。"""

    min_completion_rate: float = 0.0
    max_avg_steps: float | None = None
    max_rework_rate: float | None = None
    max_intervention_rate: float | None = None
    max_fake_completion: int = 0


@dataclass(frozen=True)
class EvalGateDecision:
    passed: bool
    failures: tuple[str, ...]


def validate_case_result(case: EvalCaseResult) -> list[str]:
    """返回字段错误列表；空列表=合法。"""
    errors: list[str] = []
    if not str(case.case_id or "").strip():
        errors.append("case_id 不能为空")
    if not isinstance(case.steps, int) or case.steps < 0:
        errors.append("steps 必须是非负整数")
    if not isinstance(case.rework, int) or case.rework < 0:
        errors.append("rework 必须是非负整数")
    if not isinstance(case.interventions, int) or case.interventions < 0:
        errors.append("interventions 必须是非负整数")
    if case.tokens is not None and (not isinstance(case.tokens, int) or case.tokens < 0):
        errors.append("tokens 必须是 None 或非负整数")
    if case.fake_completion and not case.completed:
        # 口径冻结：假完成 = 宣称完成但未交付；未完成用例不允许再标假完成
        errors.append("fake_completion 仅适用于 completed=true 的用例")
    return errors


def compute_metrics(results: Sequence[EvalCaseResult]) -> EvalMetrics:
    """计算产品指标；任何非法用例直接报错（不静默剔除，避免分母被做小）。"""
    if not results:
        return EvalMetrics(0, 0, 0.0, 0.0, 0.0, 0.0, 0, None)

    problems: list[str] = []
    for case in results:
        for error in validate_case_result(case):
            problems.append(f"{case.case_id or '<empty>'}: {error}")
    if problems:
        raise ValueError("评测用例非法：" + "；".join(problems))

    total = len(results)
    completed = sum(1 for c in results if c.completed)
    steps = sum(c.steps for c in results)
    reworked = sum(1 for c in results if c.rework > 0)
    intervened = sum(1 for c in results if c.interventions > 0)
    fake = sum(1 for c in results if c.fake_completion)
    token_values = [c.tokens for c in results if c.tokens is not None]
    avg_tokens = (sum(token_values) / len(token_values)) if token_values else None

    return EvalMetrics(
        total=total,
        completed=completed,
        completion_rate=completed / total,
        avg_steps=steps / total,
        rework_rate=reworked / total,
        intervention_rate=intervened / total,
        fake_completion_count=fake,
        avg_tokens=avg_tokens,
    )


def evaluate_gate(metrics: EvalMetrics, thresholds: EvalThresholds) -> EvalGateDecision:
    """按阈值判定 G3 产品门禁；每个失败项给可读原因（便于报告直接引用）。"""
    failures: list[str] = []
    if metrics.completion_rate < thresholds.min_completion_rate:
        failures.append(
            f"completion_rate={metrics.completion_rate:.3f} < 门槛 {thresholds.min_completion_rate:.3f}"
        )
    if thresholds.max_avg_steps is not None and metrics.avg_steps > thresholds.max_avg_steps:
        failures.append(f"avg_steps={metrics.avg_steps:.2f} > 上限 {thresholds.max_avg_steps:.2f}")
    if thresholds.max_rework_rate is not None and metrics.rework_rate > thresholds.max_rework_rate:
        failures.append(
            f"rework_rate={metrics.rework_rate:.3f} > 上限 {thresholds.max_rework_rate:.3f}"
        )
    if (
        thresholds.max_intervention_rate is not None
        and metrics.intervention_rate > thresholds.max_intervention_rate
    ):
        failures.append(
            f"intervention_rate={metrics.intervention_rate:.3f} > 上限 {thresholds.max_intervention_rate:.3f}"
        )
    if metrics.fake_completion_count > thresholds.max_fake_completion:
        failures.append(
            f"fake_completion_count={metrics.fake_completion_count} > 上限 {thresholds.max_fake_completion}"
        )
    return EvalGateDecision(passed=not failures, failures=tuple(failures))