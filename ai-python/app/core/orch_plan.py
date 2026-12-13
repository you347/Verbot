"""计划 hash 规范化的纯核心（R-02，与 Java ``PlanHashSupport`` 同口径）。

本模块从 ``orchestrator.py`` 拆出，只依赖标准库：
- 不读配置、不做 I/O、不调用模型；
- 键序固定为 ``order/description/tool``，紧凑序列化、不转义非 ASCII；
- Java 侧 Jackson 紧凑序列化必须得到同一字节串，否则计划确认的 hash 校验会跨语言漂移。

``app/core/orchestrator.py`` 继续重导出这些名字，外部导入面保持不变。
"""

from __future__ import annotations

import hashlib
import json
from typing import Any, Mapping, Sequence

#: 计划步骤描述上限（与 contracts/ws/events.md §5.5 / Java canonicalSteps 一致）。
PLAN_STEP_DESCRIPTION_MAX = 500


def canonicalize_plan_steps(steps: Sequence[Any]) -> list[dict[str, Any]]:
    """把计划步骤规整为 hash 唯一口径：``order`` 1..N、description trim/≤500、tool 缺省 none。

    跨语言最大陷阱（R-02 陷阱 13）：Java 用 Jackson 紧凑序列化，键序
    order/description/tool、无空白、不转义非 ASCII。Python 侧必须重建**同形 dict**
    后再 ``json.dumps(..., ensure_ascii=False, separators=(",", ":"))``，
    不得直接把模型输出（可能带额外键/顺序）拿去 dump。

    Raises:
        ValueError: 空列表、空项、description 为空或超过 500 字。
    """
    if not steps:
        raise ValueError("计划步骤不能为空")
    normalized: list[dict[str, Any]] = []
    for i, step in enumerate(steps, 1):
        if hasattr(step, "model_dump"):
            step = step.model_dump()
        if not isinstance(step, Mapping):
            raise ValueError("计划步骤必须是对象")
        description = str(step.get("description") or "").strip()
        if not description:
            raise ValueError("步骤描述不能为空")
        if len(description) > PLAN_STEP_DESCRIPTION_MAX:
            raise ValueError(f"步骤描述不能超过 {PLAN_STEP_DESCRIPTION_MAX} 字")
        tool = str(step.get("tool") or "").strip() or "none"
        normalized.append({"order": i, "description": description, "tool": tool})
    return normalized


def plan_steps_canonical_json(steps: Sequence[Any]) -> str:
    """canonical JSON：键序 order/description/tool、无多余空白、不转义非 ASCII。"""
    return json.dumps(
        canonicalize_plan_steps(steps), ensure_ascii=False, separators=(",", ":")
    )


def compute_plan_hash(steps: Sequence[Any]) -> str:
    """``sha256(UTF-8(canonical JSON))`` → 小写 hex（与 Java PlanHashSupport 一致）。"""
    return hashlib.sha256(plan_steps_canonical_json(steps).encode("utf-8")).hexdigest()
