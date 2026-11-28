# -*- coding: utf-8 -*-
"""B25-01B R-12b：.env 写入策略 ASK 探测（安全只读；不执行写工具）。

结论边界：服务当前 ag_permission_enforce_mode=shadow，单 Agent 真实任务不会弹出
ask 面板；本脚本用生产策略函数（require=True，团队/delegate 同口径）证明 `.env`
命中 builtin:env_file ASK，并记录 shadow 下单 Agent 返回 None（不拦截）。

运行：cd ai-python && PYTHONPATH=. py -3.14 <本文件>
"""
from __future__ import annotations

from pathlib import Path

from app.core.config import settings
from app.core.orchestrator import _evaluate_permission_policy

WS = "C:/Users/Lenovo/Desktop/Verbot/demo-workspace"
ENV_PATH = str(Path(WS) / ".env")


def main() -> None:
    print("workspace=", WS)
    print("env_path=", ENV_PATH, "exists=", Path(ENV_PATH).exists())
    print("service_enforce_mode=", settings.ag_permission_enforce_mode)
    print("service_mode=", settings.ag_permission_mode)
    print("tool_permission_enabled=", settings.tool_permission_enabled)
    d1 = _evaluate_permission_policy(
        "file_write",
        {"path": ENV_PATH, "content": "B25-01B_PROBE=1"},
        WS,
        require=True,
    )
    print(
        "require_true_decision=",
        None
        if d1 is None
        else {
            "effect": d1.effect.value,
            "rule_id": d1.rule_id,
            "reason": d1.reason,
            "matched": d1.matched,
        },
    )
    d2 = _evaluate_permission_policy(
        "file_write",
        {"path": ENV_PATH, "content": "B25-01B_PROBE=1"},
        WS,
        require=False,
    )
    print("require_false_decision=", d2)
    print("env_exists_after=", Path(ENV_PATH).exists())


if __name__ == "__main__":
    main()