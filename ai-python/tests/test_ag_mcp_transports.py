"""AG-5 传输层测试：Streamable HTTP（JSON/SSE/session/错误/超时）+ JSON-RPC 帧单元测试。

全部使用 ``httpx.MockTransport`` 或标准库，不联网、不读真实 token。
"""

from __future__ import annotations

import asyncio
import json
from typing import Any

import httpx
import pytest

from app.mcp import (
    McpClient,
    McpNotification,
    McpProtocolError,
    McpRequest,
    McpResponse,
    McpServerConfig,
    McpTimeoutError,
    McpToolError,
    McpTransportError,
    StreamableHttpTransport,
    decode_message,
    encode_message,
)
from app.mcp.protocol import McpError

URL = "http://mcp.test/rpc"


def _result(request_id: int | str, result: dict[str, Any]) -> dict[str, Any]:
    return {"jsonrpc": "2.0", "id": request_id, "result": result}


def _initialize_body(request_id: int | str) -> dict[str, Any]:
    return _result(
        request_id,
        {
            "protocolVersion": "2025-06-18",
            "capabilities": {"tools": {}},
            "serverInfo": {"name": "mock-http", "version": "1.0"},
        },
    )


def _client(transport: StreamableHttpTransport) -> McpClient:
    config = McpServerConfig(name="remote", transport="http", url=URL)
    return McpClient(config, transport=transport)


def _http_transport(
    http_client: httpx.AsyncClient,
    *,
    headers: dict[str, str] | None = None,
    timeout: float = 1.0,
) -> StreamableHttpTransport:
    return StreamableHttpTransport(
        URL, headers=headers, timeout=timeout, http_client=http_client
    )


# ---------------------------------------------------------------------------
# V-2 HTTP JSON / session / headers / 关闭
# ---------------------------------------------------------------------------
def test_http_json_flow_passes_session_protocol_headers_and_closes_with_delete() -> None:
    posts: list[tuple[httpx.Request, dict[str, Any]]] = []
    deletes: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        if request.method == "DELETE":
            deletes.append(request)
            return httpx.Response(204)
        payload = json.loads(request.content)
        posts.append((request, payload))
        method = payload.get("method")
        if method == "initialize":
            return httpx.Response(
                200,
                json=_initialize_body(payload["id"]),
                headers={"Mcp-Session-Id": "sess-1"},
            )
        if method == "notifications/initialized":
            return httpx.Response(202)
        if method == "tools/list":
            return httpx.Response(
                200,
                json=_result(
                    payload["id"],
                    {
                        "tools": [
                            {
                                "name": "echo",
                                "description": "回显",
                                "inputSchema": {"type": "object"},
                            }
                        ]
                    },
                ),
            )
        if method == "tools/call":
            return httpx.Response(
                200,
                json=_result(
                    payload["id"],
                    {
                        "content": [{"type": "text", "text": "ok"}],
                        "structuredContent": {"ok": True},
                    },
                ),
            )
        raise AssertionError(f"unexpected method: {method}")

    async def scenario() -> None:
        async with httpx.AsyncClient(
            transport=httpx.MockTransport(handler), trust_env=False
        ) as http_client:
            transport = _http_transport(
                http_client, headers={"Authorization": "Bearer TEST-TOKEN"}
            )
            client = _client(transport)
            await client.connect()
            assert client.tools[0].namespaced_name == "mcp__remote__echo"
            result = await client.call_tool("echo", {"x": 1})
            assert result.structured_content == {"ok": True}
            assert transport.session_id == "sess-1"

            initialize_request = posts[0][0]
            assert "Mcp-Session-Id" not in initialize_request.headers
            assert initialize_request.headers["accept"] == "application/json, text/event-stream"
            assert initialize_request.headers["content-type"] == "application/json"
            assert initialize_request.headers["authorization"] == "Bearer TEST-TOKEN"

            initialized_request = posts[1][0]
            assert initialized_request.headers["mcp-session-id"] == "sess-1"

            list_request = posts[2][0]
            assert list_request.headers["mcp-session-id"] == "sess-1"
            assert list_request.headers["mcp-protocol-version"] == "2025-06-18"

            await client.close()
            await client.close()  # 幂等
            assert len(deletes) == 1
            assert deletes[0].headers["mcp-session-id"] == "sess-1"

    asyncio.run(scenario())


def test_http_sse_response_skips_notifications_until_matching_id() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        if request.method == "DELETE":
            return httpx.Response(204)
        payload = json.loads(request.content)
        method = payload.get("method")
        if method == "initialize":
            return httpx.Response(200, json=_initialize_body(payload["id"]))
        if method == "notifications/initialized":
            return httpx.Response(202)
        if method == "tools/call":
            notification = {
                "jsonrpc": "2.0",
                "method": "notifications/message",
                "params": {"level": "info"},
            }
            response = _result(
                payload["id"],
                {
                    "content": [{"type": "text", "text": "sse-ok"}],
                    "structuredContent": {"via": "sse"},
                },
            )
            body = (
                ": keep-alive\n"
                f"event: message\ndata: {json.dumps(notification)}\n\n"
                f"event: message\ndata: {json.dumps(response)}\n\n"
            )
            return httpx.Response(
                200,
                content=body.encode("utf-8"),
                headers={"content-type": "text/event-stream; charset=utf-8"},
            )
        raise AssertionError(f"unexpected method: {method}")

    async def scenario() -> None:
        async with httpx.AsyncClient(
            transport=httpx.MockTransport(handler), trust_env=False
        ) as http_client:
            client = _client(_http_transport(http_client))
            try:
                await client.connect(preload_tools=False)
                result = await client.call_tool("echo", {"via": "sse"})
                assert result.structured_content == {"via": "sse"}
                assert result.content[0]["text"] == "sse-ok"
            finally:
                await client.close()

    asyncio.run(scenario())


def test_http_batch_json_response_selects_matching_id() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        if request.method == "DELETE":
            return httpx.Response(204)
        payload = json.loads(request.content)
        method = payload.get("method")
        if method == "initialize":
            return httpx.Response(200, json=_initialize_body(payload["id"]))
        if method == "notifications/initialized":
            return httpx.Response(202)
        if method == "tools/call":
            batch = [
                {"jsonrpc": "2.0", "method": "notifications/message", "params": {}},
                _result(
                    payload["id"],
                    {
                        "content": [{"type": "text", "text": "batch-ok"}],
                        "structuredContent": {"batch": True},
                    },
                ),
            ]
            return httpx.Response(200, json=batch)
        raise AssertionError(f"unexpected method: {method}")

    async def scenario() -> None:
        async with httpx.AsyncClient(
            transport=httpx.MockTransport(handler), trust_env=False
        ) as http_client:
            client = _client(_http_transport(http_client))
            try:
                await client.connect(preload_tools=False)
                result = await client.call_tool("echo", {})
                assert result.structured_content == {"batch": True}
            finally:
                await client.close()

    asyncio.run(scenario())


def test_http_error_status_maps_to_transport_error_without_leaking_token() -> None:
    secret = "Bearer TOP-SECRET-AG5"

    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(500, text=f"rejected credential {secret}")

    async def scenario() -> None:
        async with httpx.AsyncClient(
            transport=httpx.MockTransport(handler), trust_env=False
        ) as http_client:
            client = _client(
                _http_transport(http_client, headers={"Authorization": secret})
            )
            try:
                with pytest.raises(McpTransportError) as excinfo:
                    await client.connect()
                assert excinfo.value.status_code == 500
                assert "TOP-SECRET-AG5" not in str(excinfo.value)
                assert "TOP-SECRET-AG5" not in excinfo.value.details
            finally:
                await client.close()

    asyncio.run(scenario())


def test_http_invalid_json_is_protocol_error() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        if request.method == "DELETE":
            return httpx.Response(204)
        payload = json.loads(request.content)
        method = payload.get("method")
        if method == "initialize":
            return httpx.Response(200, json=_initialize_body(payload["id"]))
        if method == "notifications/initialized":
            return httpx.Response(202)
        if method == "tools/list":
            return httpx.Response(
                200,
                content=b"{this is not json",
                headers={"content-type": "application/json"},
            )
        raise AssertionError(f"unexpected method: {method}")

    async def scenario() -> None:
        async with httpx.AsyncClient(
            transport=httpx.MockTransport(handler), trust_env=False
        ) as http_client:
            client = _client(_http_transport(http_client))
            try:
                await client.connect(preload_tools=False)
                with pytest.raises(McpProtocolError):
                    await client.list_tools()
            finally:
                await client.close()

    asyncio.run(scenario())


def test_http_rpc_error_on_tool_call_maps_to_tool_error() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        if request.method == "DELETE":
            return httpx.Response(204)
        payload = json.loads(request.content)
        method = payload.get("method")
        if method == "initialize":
            return httpx.Response(200, json=_initialize_body(payload["id"]))
        if method == "notifications/initialized":
            return httpx.Response(202)
        if method == "tools/call":
            return httpx.Response(
                200,
                json={
                    "jsonrpc": "2.0",
                    "id": payload["id"],
                    "error": {"code": -32601, "message": "tool not allowed"},
                },
            )
        raise AssertionError(f"unexpected method: {method}")

    async def scenario() -> None:
        async with httpx.AsyncClient(
            transport=httpx.MockTransport(handler), trust_env=False
        ) as http_client:
            client = _client(_http_transport(http_client))
            try:
                await client.connect(preload_tools=False)
                with pytest.raises(McpToolError) as excinfo:
                    await client.call_tool("echo", {})
                assert excinfo.value.rpc_error == McpError(-32601, "tool not allowed")
            finally:
                await client.close()

    asyncio.run(scenario())


def test_http_invalid_session_id_rejected() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        payload = json.loads(request.content)
        return httpx.Response(
            200,
            json=_initialize_body(payload["id"]),
            headers={"Mcp-Session-Id": "bad session"},
        )

    async def scenario() -> None:
        async with httpx.AsyncClient(
            transport=httpx.MockTransport(handler), trust_env=False
        ) as http_client:
            client = _client(_http_transport(http_client))
            try:
                with pytest.raises(McpProtocolError):
                    await client.connect()
            finally:
                await client.close()

    asyncio.run(scenario())


# ---------------------------------------------------------------------------
# 超时
# ---------------------------------------------------------------------------
def test_http_httpx_timeout_maps_to_mcp_timeout() -> None:
    async def handler(request: httpx.Request) -> httpx.Response:
        if request.method == "DELETE":
            return httpx.Response(204)
        payload = json.loads(request.content)
        method = payload.get("method")
        if method == "initialize":
            return httpx.Response(200, json=_initialize_body(payload["id"]))
        if method == "notifications/initialized":
            return httpx.Response(202)
        raise httpx.ReadTimeout("simulated read timeout", request=request)

    async def scenario() -> None:
        async with httpx.AsyncClient(
            transport=httpx.MockTransport(handler), trust_env=False
        ) as http_client:
            client = _client(_http_transport(http_client, timeout=0.5))
            try:
                await client.connect(preload_tools=False)
                with pytest.raises(McpTimeoutError) as excinfo:
                    await client.call_tool("echo", {})
                assert excinfo.value.method == "tools/call"
            finally:
                await client.close()

    asyncio.run(scenario())


class _SlowSseStream(httpx.AsyncByteStream):
    def __init__(self, request_id: int | str, delay: float = 0.5) -> None:
        self._request_id = request_id
        self._delay = delay

    async def __aiter__(self):  # type: ignore[override]
        yield b'event: message\ndata: {"jsonrpc":"2.0","method":"notifications/message"}\n\n'
        await asyncio.sleep(self._delay)
        response = _result(
            self._request_id,
            {"content": [{"type": "text", "text": "late"}]},
        )
        yield f"event: message\ndata: {json.dumps(response)}\n\n".encode("utf-8")


def test_http_slow_sse_stream_times_out() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        if request.method == "DELETE":
            return httpx.Response(204)
        payload = json.loads(request.content)
        method = payload.get("method")
        if method == "initialize":
            return httpx.Response(200, json=_initialize_body(payload["id"]))
        if method == "notifications/initialized":
            return httpx.Response(202)
        if method == "tools/call":
            return httpx.Response(
                200,
                headers={"content-type": "text/event-stream"},
                stream=_SlowSseStream(payload["id"]),
            )
        raise AssertionError(f"unexpected method: {method}")

    async def scenario() -> None:
        async with httpx.AsyncClient(
            transport=httpx.MockTransport(handler), trust_env=False
        ) as http_client:
            client = _client(_http_transport(http_client, timeout=0.15))
            try:
                await client.connect(preload_tools=False)
                with pytest.raises(McpTimeoutError):
                    await client.call_tool("echo", {})
            finally:
                await client.close()

    asyncio.run(scenario())


# ---------------------------------------------------------------------------
# 分页防御
# ---------------------------------------------------------------------------
def test_http_duplicate_cursor_loop_is_protocol_error() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        if request.method == "DELETE":
            return httpx.Response(204)
        payload = json.loads(request.content)
        method = payload.get("method")
        if method == "initialize":
            return httpx.Response(200, json=_initialize_body(payload["id"]))
        if method == "notifications/initialized":
            return httpx.Response(202)
        if method == "tools/list":
            return httpx.Response(
                200,
                json=_result(payload["id"], {"tools": [], "nextCursor": "same"}),
            )
        raise AssertionError(f"unexpected method: {method}")

    async def scenario() -> None:
        async with httpx.AsyncClient(
            transport=httpx.MockTransport(handler), trust_env=False
        ) as http_client:
            client = _client(_http_transport(http_client))
            try:
                await client.connect(preload_tools=False)
                with pytest.raises(McpProtocolError):
                    await client.list_tools()
            finally:
                await client.close()

    asyncio.run(scenario())


def test_http_duplicate_tool_across_pages_is_protocol_error() -> None:
    tool = {"name": "echo", "description": "", "inputSchema": {"type": "object"}}

    def handler(request: httpx.Request) -> httpx.Response:
        if request.method == "DELETE":
            return httpx.Response(204)
        payload = json.loads(request.content)
        method = payload.get("method")
        if method == "initialize":
            return httpx.Response(200, json=_initialize_body(payload["id"]))
        if method == "notifications/initialized":
            return httpx.Response(202)
        if method == "tools/list":
            cursor = (payload.get("params") or {}).get("cursor")
            result: dict[str, Any] = {"tools": [tool]}
            if cursor is None:
                result["nextCursor"] = "2"
            return httpx.Response(200, json=_result(payload["id"], result))
        raise AssertionError(f"unexpected method: {method}")

    async def scenario() -> None:
        async with httpx.AsyncClient(
            transport=httpx.MockTransport(handler), trust_env=False
        ) as http_client:
            client = _client(_http_transport(http_client))
            try:
                await client.connect(preload_tools=False)
                with pytest.raises(McpProtocolError):
                    await client.list_tools()
            finally:
                await client.close()

    asyncio.run(scenario())


# ---------------------------------------------------------------------------
# JSON-RPC 帧单元测试（无 IO）
# ---------------------------------------------------------------------------
def test_decode_message_response_notification_and_server_request() -> None:
    response = decode_message('{"jsonrpc":"2.0","id":7,"result":{"ok":true}}')
    assert isinstance(response, McpResponse)
    assert response.id == 7
    assert response.result == {"ok": True}
    assert response.error is None

    notification = decode_message(
        b'{"jsonrpc":"2.0","method":"notifications/message","params":{"level":"info"}}'
    )
    assert isinstance(notification, McpNotification)
    assert notification.method == "notifications/message"

    # 服务器发起的请求（采样/roots）超出最小客户端能力 → 忽略
    assert decode_message('{"jsonrpc":"2.0","id":9,"method":"sampling/createMessage"}') is None
    assert decode_message("   ") is None


@pytest.mark.parametrize(
    "raw",
    [
        "not-json",
        '{"jsonrpc":"1.0","id":1,"result":{}}',
        '{"jsonrpc":"2.0","id":1,"result":{},"error":{"code":1,"message":"x"}}',
        '{"jsonrpc":"2.0","id":true,"result":{}}',
        '{"jsonrpc":"2.0","id":1}',
        '{"jsonrpc":"2.0","id":1,"error":{"code":"x","message":"bad"}}',
    ],
)
def test_decode_message_rejects_malformed_messages(raw: str) -> None:
    with pytest.raises(McpProtocolError):
        decode_message(raw)


def test_encode_message_is_single_line_and_roundtrips() -> None:
    raw = encode_message(McpRequest(id=1, method="tools/list", params={"cursor": "a\nb"}))
    assert raw.endswith(b"\n")
    assert raw.count(b"\n") == 1
    decoded = decode_message(raw)
    assert decoded is None  # 客户端请求不是响应/通知
    request_payload = json.loads(raw)
    assert request_payload == {
        "jsonrpc": "2.0",
        "id": 1,
        "method": "tools/list",
        "params": {"cursor": "a\nb"},
    }
    notification = encode_message(McpNotification(method="notifications/initialized"))
    assert json.loads(notification) == {
        "jsonrpc": "2.0",
        "method": "notifications/initialized",
    }