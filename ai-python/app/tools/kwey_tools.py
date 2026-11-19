"""本文件用途
------------
Kwey 知识库工具（外部 Agent Link REST）：``kwey_search`` / ``kwey_read`` /
``kwey_write`` / ``kwey_append`` / ``kwey_create``。

依据契约
--------
- Kwey ``GET /api/agent/contract``（契约 v1，2026-11-19 实测拉取）：
  - ``kwey.search``：``query`` 必填；``limit`` 1-200；``mode`` fts/hybrid
  - ``kwey.read``：``path`` 必填；``offset`` / ``max_chars`` 可选
  - ``kwey.write``：``path`` / ``content`` 必填；``frontmatter`` / ``base_mtime`` 可选
  - ``kwey.append``：``path`` / ``text`` 必填
  - ``kwey.create``：``path`` 必填；``content`` / ``frontmatter`` 可选（已存在则冲突）
- 传输：``POST http://127.0.0.1:17630/api/agent/tool``，
  body ``{"name": "kwey.*", "arguments": {...}}``，头 ``X-Kwey-Token``。

边界
----
1. 只读/写入均发生在 Kwey vault，Verbot 不直接碰 vault 文件；写操作由 Kwey
   registry 统一落 journal，可回滚。
2. token 只从 ``settings.kwey_agent_token``（环境变量）读；不写日志、不进
   ToolResult.message，异常只报类型/HTTP 状态。
3. 外部服务失败一律 ``ok=False`` 软失败（不抛 ApiError 终止任务），把可读原因
   回灌给 LLM；未配置 token 时同样软失败并给出配置提示。
"""

from __future__ import annotations

import time
from typing import Any, Optional

import httpx

from app.core.config import settings
from app.tools.base import ToolResult, assert_tool_invokable, enforce_rate_limit

#: Verbot 工具名 → Kwey 契约工具名（HTTP body 的 name 用后者）
KWEY_TOOL_NAMES: dict[str, str] = {
    "kwey_search": "kwey.search",
    "kwey_read": "kwey.read",
    "kwey_write": "kwey.write",
    "kwey_append": "kwey.append",
    "kwey_create": "kwey.create",
}

#: 单次返回给 LLM 的错误摘要上限（避免把 Kwey 原始响应整段回灌）
_ERROR_DETAIL_MAX = 200


def _elapsed_ms(start: float) -> int:
    return int((time.perf_counter() - start) * 1000)


def _new_client(timeout: float) -> httpx.AsyncClient:
    """构造 HTTP 客户端；测试可替换本函数注入 ``MockTransport``。

    ``trust_env=False``：Kwey 是 127.0.0.1 本机服务，不应受宿主 HTTP(S)_PROXY
    环境变量影响（实测本机代理配置会让 httpx 在解析 URL 前就失败）。
    """
    return httpx.AsyncClient(timeout=timeout, trust_env=False)


def _bad_arg(tool_code: str, name: str, start: float) -> ToolResult:
    return ToolResult(
        tool=tool_code,
        ok=False,
        message=f"参数 {name} 类型非法（需要数字/整数）",
        elapsed_ms=_elapsed_ms(start),
    )


def _optional_int(
    value: Any, tool_code: str, name: str, start: float
) -> tuple[Optional[int], Optional[ToolResult]]:
    """可选整数参数：None 原样返回；非法值软失败（不回灌异常堆栈）。"""
    if value is None:
        return None, None
    try:
        return int(value), None
    except (TypeError, ValueError):
        return None, _bad_arg(tool_code, name, start)


def _optional_float(
    value: Any, tool_code: str, name: str, start: float
) -> tuple[Optional[float], Optional[ToolResult]]:
    if value is None:
        return None, None
    try:
        return float(value), None
    except (TypeError, ValueError):
        return None, _bad_arg(tool_code, name, start)


def _error_message(response: httpx.Response) -> str:
    """从 Kwey 错误响应提取可读文本，绝不回显请求头/token。"""
    try:
        body = response.json()
    except ValueError:
        return f"HTTP {response.status_code}"
    if isinstance(body, dict):
        detail = body.get("message") or body.get("detail")
        if isinstance(detail, str) and detail:
            return f"HTTP {response.status_code}：{detail[:_ERROR_DETAIL_MAX]}"
    return f"HTTP {response.status_code}"


async def _call_kwey(
    tool_code: str,
    arguments: dict[str, Any],
    *,
    agent_id: Optional[int] = None,
) -> ToolResult:
    """调用 Kwey ``/api/agent/tool`` 并把结果收敛为 ``ToolResult``。"""
    start = time.perf_counter()
    tool_name = KWEY_TOOL_NAMES[tool_code]
    token = settings.kwey_agent_token.get_secret_value()
    if not token:
        return ToolResult(
            tool=tool_code,
            ok=False,
            message="Kwey 未配置访问 token（KWEY_AGENT_TOKEN）；配置后重启 Python 服务",
            elapsed_ms=_elapsed_ms(start),
        )

    base_url = (settings.kwey_base_url or "").strip().rstrip("/")
    if not base_url:
        return ToolResult(
            tool=tool_code,
            ok=False,
            message="Kwey 未配置服务地址（KWEY_BASE_URL）",
            elapsed_ms=_elapsed_ms(start),
        )

    url = f"{base_url}/api/agent/tool"
    payload = {"name": tool_name, "arguments": arguments}
    try:
        async with _new_client(max(0.5, float(settings.kwey_timeout_seconds))) as client:
            response = await client.post(
                url,
                json=payload,
                headers={"X-Kwey-Token": token},
            )
    except Exception as exc:  # noqa: BLE001 - 外部服务失败一律软失败，不拖垮任务
        return ToolResult(
            tool=tool_code,
            ok=False,
            message=f"Kwey 请求失败：{type(exc).__name__}",
            elapsed_ms=_elapsed_ms(start),
        )

    if response.status_code in (401, 403):
        return ToolResult(
            tool=tool_code,
            ok=False,
            message=f"Kwey 鉴权失败（{_error_message(response)}）",
            elapsed_ms=_elapsed_ms(start),
        )
    if response.status_code >= 400:
        return ToolResult(
            tool=tool_code,
            ok=False,
            message=f"Kwey 返回错误（{_error_message(response)}）",
            elapsed_ms=_elapsed_ms(start),
        )

    try:
        body = response.json()
    except ValueError:
        return ToolResult(
            tool=tool_code,
            ok=False,
            message="Kwey 返回了非 JSON 响应",
            elapsed_ms=_elapsed_ms(start),
        )
    if not isinstance(body, dict) or body.get("code") != 0:
        message = body.get("message") if isinstance(body, dict) else None
        return ToolResult(
            tool=tool_code,
            ok=False,
            message=f"Kwey 业务错误：{str(message or '未知原因')[:_ERROR_DETAIL_MAX]}",
            elapsed_ms=_elapsed_ms(start),
        )

    data = body.get("data")
    truncated = bool(data.get("truncated")) if isinstance(data, dict) else False
    return ToolResult(
        tool=tool_code,
        ok=True,
        data=data,
        message="ok",
        truncated=truncated,
        elapsed_ms=_elapsed_ms(start),
    )


async def kwey_search(
    query: str,
    limit: Optional[int] = None,
    mode: Optional[str] = None,
    *,
    workspace_path: Optional[str] = None,  # 兼容 orchestrator 统一注入；Kwey 路径与工作区无关
    agent_id: Optional[int] = None,
) -> ToolResult:
    """在 Kwey 知识库中搜索笔记（FTS BM25 或 hybrid 融合）。"""
    start = time.perf_counter()
    assert_tool_invokable("kwey_search")
    enforce_rate_limit(agent_id)
    limit_value, error = _optional_int(limit, "kwey_search", "limit", start)
    if error is not None:
        return error
    arguments: dict[str, Any] = {"query": query}
    if limit_value is not None:
        arguments["limit"] = limit_value
    if mode is not None:
        arguments["mode"] = str(mode)
    return await _call_kwey("kwey_search", arguments, agent_id=agent_id)


async def kwey_read(
    path: str,
    offset: Optional[int] = None,
    max_chars: Optional[int] = None,
    *,
    workspace_path: Optional[str] = None,
    agent_id: Optional[int] = None,
) -> ToolResult:
    """读取 Kwey 笔记正文（长文按 offset/max_chars 续读）。"""
    start = time.perf_counter()
    assert_tool_invokable("kwey_read")
    enforce_rate_limit(agent_id)
    offset_value, error = _optional_int(offset, "kwey_read", "offset", start)
    if error is not None:
        return error
    max_chars_value, error = _optional_int(max_chars, "kwey_read", "max_chars", start)
    if error is not None:
        return error
    arguments: dict[str, Any] = {"path": path}
    if offset_value is not None:
        arguments["offset"] = offset_value
    if max_chars_value is not None:
        arguments["max_chars"] = max_chars_value
    return await _call_kwey("kwey_read", arguments, agent_id=agent_id)


async def kwey_write(
    path: str,
    content: str,
    frontmatter: Optional[dict[str, Any]] = None,
    base_mtime: Optional[float] = None,
    *,
    workspace_path: Optional[str] = None,
    agent_id: Optional[int] = None,
) -> ToolResult:
    """覆盖写入 Kwey 笔记正文（可选 frontmatter 与 base_mtime 乐观锁）。"""
    start = time.perf_counter()
    assert_tool_invokable("kwey_write")
    enforce_rate_limit(agent_id)
    base_mtime_value, error = _optional_float(
        base_mtime, "kwey_write", "base_mtime", start
    )
    if error is not None:
        return error
    arguments: dict[str, Any] = {"path": path, "content": content}
    if frontmatter is not None:
        arguments["frontmatter"] = frontmatter
    if base_mtime_value is not None:
        arguments["base_mtime"] = base_mtime_value
    return await _call_kwey("kwey_write", arguments, agent_id=agent_id)


async def kwey_create(
    path: str,
    content: str = "",
    frontmatter: Optional[dict[str, Any]] = None,
    *,
    workspace_path: Optional[str] = None,
    agent_id: Optional[int] = None,
) -> ToolResult:
    """在 Kwey 知识库新建笔记（已存在则冲突；content 缺省由 Kwey 生成标题行）。"""
    start = time.perf_counter()
    assert_tool_invokable("kwey_create")
    enforce_rate_limit(agent_id)
    arguments: dict[str, Any] = {"path": path}
    if content:
        arguments["content"] = content
    if frontmatter is not None:
        arguments["frontmatter"] = frontmatter
    return await _call_kwey("kwey_create", arguments, agent_id=agent_id)


async def kwey_append(
    path: str,
    text: str,
    *,
    workspace_path: Optional[str] = None,
    agent_id: Optional[int] = None,
) -> ToolResult:
    """在 Kwey 笔记正文末尾追加文本（不改动原有内容）。"""
    assert_tool_invokable("kwey_append")
    enforce_rate_limit(agent_id)
    return await _call_kwey("kwey_append", {"path": path, "text": text}, agent_id=agent_id)


__all__ = [
    "KWEY_TOOL_NAMES",
    "kwey_append",
    "kwey_create",
    "kwey_read",
    "kwey_search",
    "kwey_write",
]