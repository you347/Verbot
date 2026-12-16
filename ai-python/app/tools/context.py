"""本文件用途
------------
R-01 工具执行内核的公共设施（不承载任何具体工具实现）：

1. ``CONTEXT_FREE_TOOLS``：不需要注入 ``workspace_path`` / ``agent_id`` 的工具白名单
   （契约测试据此区分「允许无上下文参数」与「签名漂移」）；
2. ``filter_injected_kwargs``：按 handler 签名过滤注入参数（``**kwargs`` 全放行）；
3. ``run_handler_with_timeout``：每工具独立超时（``asyncio.wait``，超时主动取消等待）；
4. ``safe_args_for_log``：日志只记键名 / 长度 / hash8，正文、命令、URL 不落 INFO；
5. ``args_fingerprint``：``(tool, args)`` 连续失败熔断用的稳定指纹；
6. ``ensure_root_credential_redaction``：把 ``app/main.py`` 的 WS 凭据过滤器复用到 root
   logger（延迟导入，避免 orchestrator → main 的导入环）。

依据
----
- ``doc/电子规划/ag/cards/R-01-TOOL-KERNEL.md`` §3.1/§3.3/§3.4
- ``doc/audit_2026-11-27/99-final-audit-report.md`` TOP1/TOP2（签名漂移、异常杀任务）

边界
----
- 本模块不做 IO、不写业务状态；超时只包 handler 协程，取消语义原样上抛；
- 超时配置来自 ``settings.tool_timeout_seconds``（JSON，空 = 默认值；0 = 关闭）。
"""

from __future__ import annotations

import asyncio
import hashlib
import inspect
import json
import logging
from typing import Any, Awaitable, Callable, Mapping, Optional

from app.core.config import settings

logger = logging.getLogger(__name__)

#: 无需上下文注入的工具（签名里没有 ``workspace_path``/``agent_id`` 是**允许**的）。
#: 白名单外工具必须显式接收两个上下文参数之一（或 ``**kwargs``），否则契约测试失败。
CONTEXT_FREE_TOOLS: frozenset[str] = frozenset(
    {
        "web_search",
        "web_scrape",
        "system_monitor",
        "daymind_query_schedule",
        "daymind_create_task",
        "daymind_update_task",
        "daymind_delete_task",
        "daymind_create_habit",
        "daymind_check_habit",
        "daymind_due_reminders",
        "ask_user",  # 仅依赖 ToolCallContext（contextvar），不接收 workspace_path
        "todo",      # 同上
        # 桌宠动作只驱动前端浮窗，不读写工作区；上下文由 contextvar 提供
        "pet_emote",
        "pet_say",
        "pet_move",
    }
)

#: 默认超时（秒）：read 30 / write 60 / web 30 / office 60 / mcp 60 / exec 120。
DEFAULT_TOOL_TIMEOUTS: dict[str, float] = {
    "read": 30.0,
    "write": 60.0,
    "web": 30.0,
    "browser": 90.0,
    "office": 60.0,
    "mcp": 60.0,
    "exec": 120.0,
}

#: 未归类的工具默认不设超时（``delegate`` 会同步跑完整个子任务，不能按普通工具截断）；
#: 需要时可在 ``TOOL_TIMEOUT_SECONDS`` 里按工具名显式配置。
_TOOL_CATEGORY: dict[str, str] = {
    "file_search": "read",
    "file_read": "read",
    "grep": "read",
    "code_search": "read",
    "file_write": "write",
    "file_edit": "write",
    "apply_patch": "write",
    "kwey_search": "read",
    "kwey_read": "read",
    "kwey_write": "write",
    "kwey_create": "write",
    "kwey_append": "write",
    "system_monitor": "read",
    "web_search": "web",
    "web_scrape": "web",
    "browser": "browser",
    "office_docx_write": "office",
    "office_xlsx_write": "office",
    "office_read": "office",
    "shell_exec": "exec",
    "code_exec": "exec",
    "daymind_query_schedule": "read",
    "daymind_due_reminders": "read",
    "daymind_create_task": "write",
    "daymind_update_task": "write",
    "daymind_delete_task": "write",
    "daymind_create_habit": "write",
    "daymind_check_habit": "write",
}


class ToolTimeoutError(Exception):
    """工具超过配置上限（由内核主动取消等待）。

    与「工具自身抛出的 ``TimeoutError``」区分：后者进入通用异常软失败。
    """


class ToolHandlerTimeoutError(Exception):
    """handler 内部抛出的 ``TimeoutError``（非内核超时）。

    用于把「工具自己的超时」与「``asyncio.wait_for`` 超时」区分开：两者类型相同，
    但语义不同（前者按工具失败回灌，后者是执行上界）。
    """


def tool_category(name: str) -> str:
    """工具名 → 超时类别（MCP 一律 ``mcp``；未登记返回空串）。"""
    if isinstance(name, str) and name.startswith("mcp__"):
        return "mcp"
    return _TOOL_CATEGORY.get(str(name or ""), "")


def _parse_timeout_config() -> dict[str, Any]:
    raw = str(getattr(settings, "tool_timeout_seconds", "") or "").strip()
    if not raw:
        return {}
    try:
        parsed = json.loads(raw)
    except (TypeError, ValueError):
        logger.warning("TOOL_TIMEOUT_SECONDS 不是合法 JSON（按默认超时处理）")
        return {}
    if isinstance(parsed, dict):
        return parsed
    # 允许整体写一个数字：0（或负数）= 全关；正数 = 所有类别统一上限
    return {"default": parsed}


def tool_timeout_for(name: str) -> Optional[float]:
    """解析单个工具的执行超时（秒）；``None`` = 不启用超时。

    优先级：工具名 > 类别名 > ``default`` > 内置默认；值 ``<=0`` 表示该类关闭。
    """
    overrides = _parse_timeout_config()
    category = tool_category(name)
    raw_value = overrides.get(str(name))
    if raw_value is None and category:
        raw_value = overrides.get(category)
    if raw_value is None:
        raw_value = overrides.get("default")
    if raw_value is None:
        raw_value = DEFAULT_TOOL_TIMEOUTS.get(category)
    if raw_value is None:
        return None
    try:
        seconds = float(raw_value)
    except (TypeError, ValueError):
        logger.warning("工具超时配置不是数字（忽略）：tool=%s value=%r", name, raw_value)
        seconds = DEFAULT_TOOL_TIMEOUTS.get(category, 0.0)
    if seconds <= 0:
        return None
    return seconds


def filter_injected_kwargs(
    handler: Callable[..., Any], injected: Mapping[str, Any]
) -> dict[str, Any]:
    """按 handler 签名过滤注入参数，避免 ``handler(**args, workspace_path=...)`` 抛 TypeError。

    - handler 接受 ``**kwargs``（``VAR_KEYWORD``）→ 全量注入（MCP / delegate 兼容）；
    - 否则只注入签名里真实存在的参数名（positional-only 除外）。
    """
    try:
        parameters = inspect.signature(handler).parameters.values()
    except (TypeError, ValueError):
        # 内建/不可反射的 callable：保持旧行为（全量注入），由调用方异常矩阵兜底
        return dict(injected)
    names = {
        param.name
        for param in parameters
        if param.kind
        not in (inspect.Parameter.VAR_POSITIONAL, inspect.Parameter.POSITIONAL_ONLY)
    }
    if any(param.kind is inspect.Parameter.VAR_KEYWORD for param in parameters):
        return dict(injected)
    return {key: value for key, value in injected.items() if key in names}


async def _guarded_handler_call(
    handler: Callable[..., Awaitable[Any]], kwargs: Mapping[str, Any]
) -> Any:
    """把 handler 自身的 ``TimeoutError`` 转成可区分的包装异常。"""
    try:
        return await handler(**dict(kwargs))
    except TimeoutError as exc:  # handler 内部超时（区别于 wait_for 超时）
        raise ToolHandlerTimeoutError(str(exc) or "TimeoutError") from exc


async def run_handler_with_timeout(
    handler: Callable[..., Awaitable[Any]],
    kwargs: Mapping[str, Any],
    timeout_seconds: Optional[float],
) -> Any:
    """执行 handler 协程；配置超时时用 ``asyncio.wait_for`` 施加执行上界。

    - ``timeout_seconds`` 为空/0 → 直接 await（不改变旧语义）；
    - ``wait_for`` 到点会取消 handler 并抛 :class:`ToolTimeoutError`；
    - 外层取消（``CancelledError``）原样上抛（``wait_for`` 会先取消内层任务）。
    """
    if not timeout_seconds:
        return await handler(**dict(kwargs))
    try:
        return await asyncio.wait_for(
            _guarded_handler_call(handler, kwargs), timeout=float(timeout_seconds)
        )
    except TimeoutError as exc:
        raise ToolTimeoutError(f"工具执行超过 {float(timeout_seconds):g} 秒") from exc


def _hash8(value: str) -> str:
    return hashlib.sha256(value.encode("utf-8", errors="replace")).hexdigest()[:8]


def safe_args_for_log(args: Mapping[str, Any]) -> dict[str, Any]:
    """把工具入参压缩为可安全写 INFO 日志的形状：``{key: {type, len, hash8?}}``。

    任何原始值（正文、命令、URL、密钥）都不进日志；审计原文仍走
    ``tool_result_events`` 账本（既有链路，不在此复制）。
    """
    rendered: dict[str, Any] = {}
    for key, value in (args or {}).items():
        name = str(key)
        entry: dict[str, Any] = {"type": type(value).__name__}
        if isinstance(value, str):
            entry["len"] = len(value)
            entry["hash8"] = _hash8(value)
        elif isinstance(value, (bytes, bytearray)):
            entry["len"] = len(value)
            entry["hash8"] = hashlib.sha256(bytes(value)).hexdigest()[:8]
        elif isinstance(value, (list, tuple, set, frozenset, dict)):
            entry["len"] = len(value)
        rendered[name] = entry
    return rendered


def args_fingerprint(args: Mapping[str, Any]) -> str:
    """``(tool, args)`` 熔断指纹：稳定排序后 sha256 取 16 位（不打印原文）。"""
    try:
        payload = json.dumps(dict(args or {}), ensure_ascii=False, sort_keys=True, default=str)
    except (TypeError, ValueError):
        payload = repr(args)
    return hashlib.sha256(payload.encode("utf-8", errors="replace")).hexdigest()[:16]


_redaction_filter_installed = False


def ensure_root_credential_redaction() -> None:
    """把 ``app/main.py`` 的 ``_WsCredentialRedactionFilter`` 复用到 root logger。

    为什么要延迟导入：``app.main`` 的应用装配链会反向导入 orchestrator，模块导入期
    导入会形成环；本函数只在首次工具执行时调用一次。root logger 的过滤器只作用于
    直接写 root 的记录，因此同时挂到 root 现有 handler 上，让子 logger 的传播记录
    也得到 ticket/token 脱敏（生产由 ``basicConfig`` 提供 handler）。
    """
    global _redaction_filter_installed
    if _redaction_filter_installed:
        return
    _redaction_filter_installed = True
    try:
        from app.main import _WsCredentialRedactionFilter  # noqa: WPS433

        root = logging.getLogger()
        if not any(isinstance(item, _WsCredentialRedactionFilter) for item in root.filters):
            root.addFilter(_WsCredentialRedactionFilter())
        for handler in root.handlers:
            if not any(
                isinstance(item, _WsCredentialRedactionFilter) for item in handler.filters
            ):
                handler.addFilter(_WsCredentialRedactionFilter())
    except Exception as exc:  # noqa: BLE001 - 脱敏安装失败不影响业务
        logger.debug("root logger 凭据脱敏过滤器安装失败（忽略）：%s", type(exc).__name__)


__all__ = [
    "CONTEXT_FREE_TOOLS",
    "DEFAULT_TOOL_TIMEOUTS",
    "ToolHandlerTimeoutError",
    "ToolTimeoutError",
    "args_fingerprint",
    "ensure_root_credential_redaction",
    "filter_injected_kwargs",
    "run_handler_with_timeout",
    "safe_args_for_log",
    "tool_category",
    "tool_timeout_for",
]