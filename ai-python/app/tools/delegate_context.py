"""本文件用途
------------
``delegate`` 工具的执行上下文（WB-8）：让工具实现拿到「当前父任务」信息，而不改变
通用工具调用签名（``_call_tool_handler_with_snapshot`` 只注入 ``workspace_path``/``agent_id``）。

依据
----
- ``doc/电子规划/ag/design/AgentRun-与子智能体.md`` §3.2/§4（delegate 输入、上下文隔离）；
- ``doc/电子规划/ag/cards/WB-8-DELEGATE.md`` §1（父 Agent 的 delegate 工具 → Java internal 端点）。

约定
----
- 只有 ``app/core/orchestrator.py`` 在调用 ``delegate`` handler 前 set，调用后 reset；
- 其他路径读到 ``None``，handler 直接拒绝（不猜测父任务）。
"""

from __future__ import annotations

from contextvars import ContextVar, Token
from dataclasses import dataclass
from typing import Any, Mapping, Optional


@dataclass(frozen=True)
class DelegateCallContext:
    """一次 delegate 工具调用的父任务快照（内存态，不落库）。"""

    task_id: int
    user_id: int
    agent_id: int
    session_id: str
    workspace_path: str
    #: 父任务自身的 parent_task_id；非空表示当前 run 已是子任务（不得再派发）。
    parent_task_id: Optional[int]
    #: 当前任务图 state 的只读视图（读取 context_isolated 等隔离标记）。
    state: Mapping[str, Any]


_CTX: ContextVar[Optional[DelegateCallContext]] = ContextVar("verbot_delegate_context", default=None)


def set_delegate_context(context: DelegateCallContext) -> Token[Optional[DelegateCallContext]]:
    """设置当前协程的 delegate 上下文；返回用于 reset 的 token。"""
    return _CTX.set(context)


def reset_delegate_context(token: Token[Optional[DelegateCallContext]]) -> None:
    """恢复上一个上下文（必须在 finally 中调用）。"""
    _CTX.reset(token)


def get_delegate_context() -> Optional[DelegateCallContext]:
    """取当前 delegate 上下文；不在 delegate 工具调用中时为 ``None``。"""
    return _CTX.get()


__all__ = [
    "DelegateCallContext",
    "get_delegate_context",
    "reset_delegate_context",
    "set_delegate_context",
]