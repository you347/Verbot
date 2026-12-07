"""本文件用途
------------
H3A-P2：工具调用的**任务上下文 contextvar**。

``code_exec`` / ``shell_exec`` 的 ``background=true`` 分支必须拿到
``user_id / task_id / run_id / tool_call_id`` 才能计算幂等键
（``R-Batch3A-规划.md`` §3.6），但工具 handler 的签名只承载业务参数，
不能为了后台能力改动所有工具的调用约定。因此由 orchestrator 在
``_call_tool_handler_with_snapshot`` 调用 handler 前 set、调用后 reset。

依据契约
--------
- ``doc/电子规划/ag/design/R-Batch3A-规划.md`` §3.6（幂等键构成）
- ``doc/电子规划/ag/cards/H3A-P2-JOB-MANAGER.md`` §6（orchestrator 最小改动）
- ``contracts/openapi/java-api.yaml`` ``InternalJobCreateRequest``（run_id 可空）

设计原则
--------
1. **不猜**：context 缺失时后台提交显式失败 ``background_context_missing``，
   绝不用空值拼幂等键或退化为同步执行。
2. **最小作用域**：只在单次 handler 调用前后 set/reset（``ContextVar`` token），
   不跨工具、不跨任务泄漏。
3. **可嵌套**：``set`` 返回 token，``reset`` 用 token 恢复，兼容快照/委派等
   外层包装；线程池中的 handler 不会读取到宿主线程的上下文。
"""

from __future__ import annotations

from contextvars import ContextVar, Token
from dataclasses import dataclass
from typing import Optional


@dataclass(frozen=True)
class ToolCallContext:
    """一次工具调用所属的任务上下文（只读快照）。"""

    user_id: int
    task_id: int
    run_id: str
    tool_call_id: str
    step_order: int = 0
    session_id: str = ""
    agent_id: int = 0
    agent_name: str = ""


#: 当前工具调用上下文（默认 None = 非 Agent 工具调用路径，如测试/直调）。
_CURRENT_TOOL_CALL: ContextVar[Optional[ToolCallContext]] = ContextVar(
    "verbot_tool_call_context", default=None
)


def set_tool_call_context(context: ToolCallContext) -> Token:
    """设置当前工具调用上下文，返回 reset 用 token。"""
    if not isinstance(context, ToolCallContext):
        raise TypeError("context 必须是 ToolCallContext")
    return _CURRENT_TOOL_CALL.set(context)


def reset_tool_call_context(token: Optional[Token]) -> None:
    """恢复为 set 之前的上下文；token 为空时不做任何事（幂等容错）。"""
    if token is None:
        return
    try:
        _CURRENT_TOOL_CALL.reset(token)
    except (ValueError, RuntimeError):
        # token 已被同值 reset（异常路径重复清理）或跨 context 使用：
        # 清除而不是保留脏值，保证后续调用不会误用上一个任务的归属。
        _CURRENT_TOOL_CALL.set(None)


def get_tool_call_context() -> Optional[ToolCallContext]:
    """读取当前工具调用上下文（缺失返回 None）。"""
    return _CURRENT_TOOL_CALL.get()


def missing_context_fields(context: Optional[ToolCallContext]) -> list[str]:
    """返回后台提交缺失的上下文字段名（空列表 = 完整）。

    ``run_id`` 与 ``tool_call_id`` 在 orchestrator 的正常执行路径上必然非空；
    缺失即代表调用来自非 Agent 路径或编排器改动破坏了注入，属于**不可猜**状态。
    """
    if context is None:
        return ["user_id", "task_id", "run_id", "tool_call_id"]
    missing: list[str] = []
    if not isinstance(context.user_id, int) or isinstance(context.user_id, bool) or context.user_id <= 0:
        missing.append("user_id")
    if not isinstance(context.task_id, int) or isinstance(context.task_id, bool) or context.task_id <= 0:
        missing.append("task_id")
    if not isinstance(context.run_id, str) or not context.run_id.strip():
        missing.append("run_id")
    if not isinstance(context.tool_call_id, str) or not context.tool_call_id.strip():
        missing.append("tool_call_id")
    return missing


def clear_tool_call_context() -> None:
    """清空上下文（测试/异常兜底用；生产路径一律用 token reset）。"""
    _CURRENT_TOOL_CALL.set(None)


__all__ = [
    "ToolCallContext",
    "clear_tool_call_context",
    "get_tool_call_context",
    "missing_context_fields",
    "reset_tool_call_context",
    "set_tool_call_context",
]