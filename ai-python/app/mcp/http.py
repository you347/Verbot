"""本文件用途
------------
MCP Streamable HTTP 传输：POST JSON-RPC、JSON/SSE 响应、``Mcp-Session-Id`` 透传、超时/关闭。

依据
----
- ``doc/电子规划/ag/cards/AG-5-MCP.md`` §4.3（Streamable HTTP）
- MCP Streamable HTTP 传输约定：请求头 ``Accept: application/json, text/event-stream``；
  响应可为单条/批量 JSON 或 SSE；服务器可通过 ``Mcp-Session-Id`` 建立会话，
  后续请求携带该头；客户端关闭时 DELETE 终止会话（最小实现，尽力而为）。

主要责任模块
------------
``McpClient`` 通过本模块连接 HTTP 型 MCP server；不读 ``config.py``，
URL/headers（含 Authorization）由调用方注入，错误与日志不包含 header 值。

安全边界
--------
- 非 2xx 只报状态码，**不保留响应正文**（避免服务器回显 token 造成二次泄露）。
- 重试策略：本传输不做自动重试；有副作用的 ``tools/call`` 由调用方决定。
- 注入 ``http_client`` 时所有权归调用方（本传输不关闭它）。
"""

from __future__ import annotations

import asyncio
import json
from typing import Any, Mapping

import httpx

from app.mcp.protocol import (
    McpClientError,
    McpProtocolError,
    McpResponse,
    McpTimeoutError,
    McpTransportError,
    McpValidationError,
    PROTOCOL_VERSION_HEADER,
    RequestIdGenerator,
    SESSION_ID_HEADER,
)


def _decode_jsonrpc_response(raw: bytes, request_id: int | str, method: str) -> Any:
    try:
        payload = json.loads(raw)
    except (json.JSONDecodeError, UnicodeDecodeError) as exc:
        raise McpProtocolError(f"HTTP 响应不是合法 JSON：method={method}") from exc

    candidates = payload if isinstance(payload, list) else [payload]
    for item in candidates:
        if not isinstance(item, Mapping):
            continue
        if item.get("id") != request_id or "method" in item:
            continue
        response = McpResponse.from_dict(dict(item))
        if response.error is not None:
            raise McpProtocolError(
                "MCP 服务器返回错误："
                f"method={method} code={response.error.code} message={response.error.message}",
                rpc_error=response.error,
            )
        return response.result
    raise McpProtocolError(f"HTTP 响应缺少 id={request_id} 的 JSON-RPC 响应：method={method}")


class StreamableHttpTransport:
    """Streamable HTTP 传输（单端点，POST JSON-RPC）。"""

    def __init__(
        self,
        url: str,
        *,
        headers: Mapping[str, str] | None = None,
        timeout: float = 30.0,
        close_timeout: float = 5.0,
        http_client: httpx.AsyncClient | None = None,
    ) -> None:
        if not isinstance(url, str) or not url.startswith(("http://", "https://")):
            raise McpValidationError("MCP HTTP url 必须是 http(s):// 地址")
        if timeout <= 0:
            raise McpValidationError("MCP HTTP timeout 必须大于 0")
        if headers is not None and not all(
            isinstance(key, str) and isinstance(value, str) for key, value in headers.items()
        ):
            raise McpValidationError("MCP HTTP headers 的键和值都必须是字符串")
        self._url = url
        self._headers = dict(headers or {})
        self._timeout = float(timeout)
        self._close_timeout = float(close_timeout)
        self._owns_client = http_client is None
        self._client = http_client or httpx.AsyncClient(timeout=self._timeout, trust_env=False)
        self._ids = RequestIdGenerator()
        self._session_id: str | None = None
        self._protocol_version: str | None = None
        self._started = False
        self._closed = False

    # ------------------------------------------------------------------ 状态
    @property
    def session_id(self) -> str | None:
        return self._session_id

    @property
    def protocol_version(self) -> str | None:
        return self._protocol_version

    @property
    def owns_client(self) -> bool:
        return self._owns_client

    @property
    def is_closed(self) -> bool:
        return self._closed

    def set_protocol_version(self, version: str) -> None:
        if not isinstance(version, str) or not version:
            raise McpValidationError("MCP 协议版本必须是非空字符串")
        self._protocol_version = version

    async def start(self) -> None:
        if self._closed:
            raise McpTransportError("MCP HTTP 传输已关闭")
        self._started = True

    async def close(self) -> None:
        if self._closed:
            return
        self._closed = True
        try:
            if self._session_id:
                headers = {
                    key: value
                    for key, value in self._request_headers().items()
                    if key.lower() != "content-type"
                }
                async with asyncio.timeout(min(self._timeout, self._close_timeout)):
                    response = await self._client.request("DELETE", self._url, headers=headers)
                    await response.aread()
        except (McpClientError, TimeoutError, httpx.HTTPError):
            # 关闭为尽力而为：会话可能已过期/服务器不支持 DELETE
            pass
        finally:
            if self._owns_client:
                try:
                    await self._client.aclose()
                except Exception:
                    pass

    # ------------------------------------------------------------------ 收发
    async def request(
        self,
        method: str,
        params: dict[str, Any] | None = None,
        *,
        timeout: float | None = None,
    ) -> Any:
        if self._closed:
            raise McpTransportError("MCP HTTP 传输已关闭")
        if not self._started:
            raise McpTransportError("MCP HTTP 传输尚未启动")
        request_id = self._ids.next()
        payload: dict[str, Any] = {"jsonrpc": "2.0", "id": request_id, "method": method}
        if params is not None:
            payload["params"] = params
        return await self._exchange(payload, request_id=request_id, method=method, timeout=timeout)

    async def notify(self, method: str, params: dict[str, Any] | None = None) -> None:
        if self._closed:
            raise McpTransportError("MCP HTTP 传输已关闭")
        if not self._started:
            raise McpTransportError("MCP HTTP 传输尚未启动")
        payload: dict[str, Any] = {"jsonrpc": "2.0", "method": method}
        if params is not None:
            payload["params"] = params
        await self._exchange(payload, request_id=None, method=method, timeout=None)

    # ------------------------------------------------------------------ 内部
    def _request_headers(self) -> dict[str, str]:
        headers = {
            "Content-Type": "application/json",
            "Accept": "application/json, text/event-stream",
        }
        headers.update(self._headers)
        if self._session_id is not None:
            headers[SESSION_ID_HEADER] = self._session_id
        if self._protocol_version is not None:
            headers[PROTOCOL_VERSION_HEADER] = self._protocol_version
        return headers

    def _capture_session(self, response: httpx.Response) -> None:
        session_id = response.headers.get(SESSION_ID_HEADER)
        if session_id is None:
            return
        if not session_id or any(
            ord(char) < 0x21 or ord(char) > 0x7E for char in session_id
        ):
            raise McpProtocolError("Mcp-Session-Id 含非法字符")
        if self._session_id is None:
            self._session_id = session_id
        elif session_id != self._session_id:
            raise McpProtocolError("Mcp-Session-Id 在会话中途发生变化")

    async def _exchange(
        self,
        payload: Mapping[str, Any],
        *,
        request_id: int | str | None,
        method: str,
        timeout: float | None,
    ) -> Any:
        limit = self._timeout if timeout is None else float(timeout)
        try:
            async with asyncio.timeout(limit):
                async with self._client.stream(
                    "POST", self._url, json=dict(payload), headers=self._request_headers()
                ) as response:
                    self._capture_session(response)
                    status = response.status_code
                    if status == 202:
                        await response.aread()
                        if request_id is None:
                            return None
                        raise McpProtocolError(
                            f"HTTP 202 但请求需要响应：method={method}"
                        )
                    if not 200 <= status < 300:
                        await response.aread()
                        raise McpTransportError(
                            f"MCP HTTP 请求失败：status={status} method={method}",
                            status_code=status,
                        )
                    content_type = (
                        response.headers.get("content-type", "")
                        .split(";", 1)[0]
                        .strip()
                        .lower()
                    )
                    if content_type == "text/event-stream":
                        if request_id is None:
                            await response.aread()
                            return None
                        return await self._read_sse_response(response, request_id, method)
                    raw = await response.aread()
                    if request_id is None:
                        return None
                    return _decode_jsonrpc_response(raw, request_id, method)
        except McpClientError:
            raise
        except (TimeoutError, httpx.TimeoutException) as exc:
            raise McpTimeoutError(method, limit) from exc
        except httpx.HTTPError as exc:
            raise McpTransportError(f"MCP HTTP 传输失败：{type(exc).__name__}") from exc

    async def _read_sse_response(
        self, response: httpx.Response, request_id: int | str, method: str
    ) -> Any:
        data_lines: list[str] = []
        missing = object()

        def dispatch() -> Any:
            if not data_lines:
                return missing
            text = "\n".join(data_lines)
            data_lines.clear()
            try:
                payload = json.loads(text)
            except json.JSONDecodeError as exc:
                raise McpProtocolError(f"SSE data 不是合法 JSON：method={method}") from exc
            candidates = payload if isinstance(payload, list) else [payload]
            for item in candidates:
                if not isinstance(item, Mapping):
                    continue
                if item.get("id") != request_id or "method" in item:
                    continue
                message = McpResponse.from_dict(dict(item))
                if message.error is not None:
                    raise McpProtocolError(
                        "MCP 服务器返回错误："
                        f"method={method} code={message.error.code} message={message.error.message}",
                        rpc_error=message.error,
                    )
                return message.result
            return missing

        async for line in response.aiter_lines():
            if line == "":
                result = dispatch()
                if result is not missing:
                    return result
                continue
            if line.startswith(":"):
                continue
            field, _, value = line.partition(":")
            if field != "data":
                continue
            if value.startswith(" "):
                value = value[1:]
            data_lines.append(value)

        result = dispatch()
        if result is not missing:
            return result
        raise McpProtocolError(f"SSE 流结束但未收到 id={request_id} 的响应：method={method}")


__all__ = ["StreamableHttpTransport"]