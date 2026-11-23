"""本文件用途
------------
WB-8 delegate 结果协议（D4 ``agent_run_result_v1``）的 additive Pydantic 模型与工具函数。

依据
----
- ``doc/电子规划/ag/design/AgentRun-与子智能体.md`` §9（结果协议）：
  ``agent_run_id/task_id/parent_task_id/agent_id/status/summary/artifacts/diff/
  checkpoint_refs/conflicts/usage/error/open_issues/evidence``；
- ``doc/电子规划/ag/cards/WB-8-DELEGATE.md`` §1：摘要 ≤2KB + 引用；落 ``work_reports``
  JSON，不新建表。

约定
----
- ``agent_run_id`` 恒等于 Java ``task_runs.run_id``（D1），Python 不新造 ID；
- ``summary`` 按 **UTF-8 字节** 截断到 ``SUMMARY_MAX_BYTES``（中文 1 字 3 字节，
  按字符截断会超出 2KB 口径）；
- ``error`` 只存 code/长度/哈希，不存完整堆栈；``diff/checkpoint_refs/usage`` 只存引用。
"""

from __future__ import annotations

from typing import Any, Literal, Optional

from pydantic import BaseModel, ConfigDict, Field

#: D4 摘要上限（2KB，按 UTF-8 字节计）
SUMMARY_MAX_BYTES = 2048

#: 结果 payload 上限（与事件同限，设计 §9.4）
RESULT_MAX_BYTES = 16 * 1024

AgentRunStatus = Literal["done", "error", "cancelled", "timeout", "blocked"]


def truncate_utf8(text: str, max_bytes: int = SUMMARY_MAX_BYTES) -> str:
    """按 UTF-8 字节截断文本，保证不截断半个字符、总字节数 ≤ ``max_bytes``。"""
    if not text:
        return ""
    raw = text.encode("utf-8")
    if len(raw) <= max_bytes:
        return text
    return raw[:max_bytes].decode("utf-8", errors="ignore")


class AgentRunResult(BaseModel):
    """D4 结果（``agent_run_result_v1``）。字段均为引用/摘要，不含正文与密钥。"""

    model_config = ConfigDict(extra="ignore")

    agent_run_id: str = Field(description="= task_runs.run_id（D1）")
    task_id: int = Field(description="子任务 id（tasks.id）")
    parent_task_id: Optional[int] = Field(default=None, description="父任务 id")
    agent_id: int = Field(description="子 Agent id")
    status: AgentRunStatus = Field(description="done/error/cancelled/timeout/blocked")
    summary: str = Field(description=f"摘要（≤{SUMMARY_MAX_BYTES} 字节）")
    artifacts: list[dict[str, Any]] = Field(default_factory=list, description="产物引用")
    diff: dict[str, Any] = Field(default_factory=dict, description="diff 引用（WB-8 无 worktree）")
    checkpoint_refs: list[dict[str, Any]] = Field(
        default_factory=list, description="checkpoint 引用；不可得时为空并在 evidence 标注"
    )
    conflicts: list[dict[str, Any]] = Field(default_factory=list, description="冲突（父汇总用）")
    usage: dict[str, Any] = Field(default_factory=dict, description="用量引用（估算必须如实标注）")
    error: Optional[dict[str, Any]] = Field(default=None, description="错误引用（code/长度/哈希）")
    open_issues: list[Any] = Field(default_factory=list, description="未决/需人工关注项")
    evidence: list[dict[str, Any]] = Field(default_factory=list, description="step/tool_call/run 引用")
    # WB-11 / D6（additive）：隔离模式与 worktree 引用；shared 时为 shared 且无 worktree。
    isolation: str = Field(default="shared", description="shared/worktree（WB-11）")
    worktree: dict[str, Any] = Field(
        default_factory=dict, description="worktree 引用（路径/分支/base/未自动合并；additive）"
    )


__all__ = [
    "AgentRunResult",
    "AgentRunStatus",
    "RESULT_MAX_BYTES",
    "SUMMARY_MAX_BYTES",
    "truncate_utf8",
]