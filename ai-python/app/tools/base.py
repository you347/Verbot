"""本文件用途
------------
工具执行层的公共设施：统一返回结构 ``ToolResult``、执行函数签名协议 ``ToolHandler``，
以及所有工具 handler 复用的两个前置动作（门禁 + 限流）的封装。

依据契约
--------
- ``doc/电子规划/p1/P1落地设计.md`` §四（六个工具规格）
  - 统一返回结构：``ToolResult{tool, ok, data, message, truncated, elapsed_ms}``
  - 每个工具调用前须先 ``registry.assert_invokable(code)`` 过门禁
- ``doc/安全沙箱设计.md`` §3.4（工具门禁）与 §三 维度 6（每 Agent 每分钟 ≤60 次）
- ``doc/电子规划/p1/P1落地设计.md`` §4.5（``truncated`` 禁止静默截断）

主要责任模块
------------
tools 层公共模块；被 ``file_tools`` / ``web_tools`` / ``system_tools`` 引用，
由 ``app/tools/registry.py`` 绑定为 ``ToolSpec.handler``。
"""

from __future__ import annotations

from typing import Any, Awaitable, Callable, Optional, Protocol, runtime_checkable

from pydantic import BaseModel


class ToolResult(BaseModel):
    """工具执行的统一返回结构（字段 snake_case，供 LLM 与回调共用）。

    Args:
        tool: 工具 code。
        ok: 是否成功。软性业务结果（如"不支持的格式"）用 ``ok=False`` + ``message`` 表达，
            安全类违规仍以 ``ApiError`` 子类抛出。
        data: 成功时的结构化结果。
        message: 失败原因或摘要（可直接进 TTS 播报；不得包含堆栈/密钥/被拦的具体 IP）。
        truncated: 结果被截断时为 True（禁止静默截断）。
        elapsed_ms: 执行耗时（毫秒）。
        error_code: R-01 软失败错误码（如 ``tool_error`` / ``tool_timeout`` / 业务码字符串）；
            成功时为空。additive 字段，旧构造调用不受影响。
    """

    tool: str
    ok: bool
    data: Any = None
    message: str = ""
    truncated: bool = False
    elapsed_ms: int = 0
    error_code: Optional[str] = None


@runtime_checkable
class ToolHandler(Protocol):
    """工具执行函数的统一签名协议。

    具体实现均为 ``async`` 函数，返回 ``ToolResult``。
    """

    def __call__(self, **kwargs: Any) -> Awaitable[ToolResult]:  # pragma: no cover - 协议声明
        ...


def assert_tool_invokable(code: str) -> None:
    """工具调用前必须过的门禁（P0/P1 拦截 ``shell_exec`` / ``code_exec``）。

    延迟导入 ``registry``，避免 ``registry`` 与本模块之间的循环导入。
    """
    from app.tools.registry import get_tool_registry

    get_tool_registry().assert_invokable(code)


def enforce_rate_limit(agent_id: Optional[int]) -> None:
    """按 agent_id 分桶的每分钟限流；``agent_id`` 为空时不做限流（无归属的直调场景）。"""
    if agent_id is None:
        return
    from app.safety.rate_limit import check_rate_limit

    check_rate_limit(agent_id)


__all__ = ["ToolHandler", "ToolResult", "assert_tool_invokable", "enforce_rate_limit"]