"""WB-1 评测夹具（默认 dry-run，不触碰真实用户数据）。

- ``memory_seed``：eval 命名空间记忆夹具（``eval:{run_id}:`` 前缀 + 结束清理）；
- ``budget_agent``：临时 Agent 克隆（``max_turns=3``）与恢复/删除。

两个夹具都只提供**计划/编排**与可注入端口；真实写库/建 Agent 由调用方显式接线
（本 Lane 不执行），因此单测可以完全离线。
"""

from evals.fixtures.budget_agent import (
    BudgetAgentFixture,
    CloneSpec,
    build_clone_payload,
    build_restore_payload,
)
from evals.fixtures.memory_seed import (
    EVAL_PREFIX,
    MemorySeedFixture,
    MemorySeedPlan,
    SeedRow,
    build_seed_plan,
    build_seed_rows,
    is_eval_content,
)

__all__ = [
    "EVAL_PREFIX",
    "BudgetAgentFixture",
    "CloneSpec",
    "MemorySeedFixture",
    "MemorySeedPlan",
    "SeedRow",
    "build_clone_payload",
    "build_restore_payload",
    "build_seed_plan",
    "build_seed_rows",
    "is_eval_content",
]