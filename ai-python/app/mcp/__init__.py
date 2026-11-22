"""mcp 包：最小 MCP Client（stdio + Streamable HTTP，仅 tools/list + tools/call）。

- 依据：``doc/电子规划/ag/cards/AG-5-MCP.md``
- 边界：纯客户端库；不接 registry/orchestrator/config/UI，不自动批准工具，
  不执行工具返回内容，不新增第三方依赖（httpx 为既有依赖）。
- 传输：``StdioTransport``（子进程逐行 JSON-RPC）与
  ``StreamableHttpTransport``（POST JSON/SSE、``Mcp-Session-Id``）。
- 入口：``McpClient``（initialize/list/call/close）、``McpToolCatalog``（多 server 命名空间索引）。
"""

from __future__ import annotations

from app.mcp.client import (
    NAMESPACE_PREFIX,
    McpCallResult,
    McpClient,
    McpServerConfig,
    McpTool,
    McpToolCatalog,
    namespace_tool,
    split_namespaced_tool,
)
from app.mcp.http import StreamableHttpTransport
from app.mcp.protocol import (
    CLIENT_INFO,
    DEFAULT_PROTOCOL_VERSION,
    JSONRPC_VERSION,
    KNOWN_PROTOCOL_VERSIONS,
    McpClientError,
    McpError,
    McpNotification,
    McpProtocolError,
    McpRequest,
    McpResponse,
    McpTimeoutError,
    McpToolError,
    McpTransport,
    McpTransportError,
    McpValidationError,
    RequestIdGenerator,
    decode_message,
    encode_message,
)
from app.mcp.stdio import StdioTransport

__all__ = [
    "CLIENT_INFO",
    "DEFAULT_PROTOCOL_VERSION",
    "JSONRPC_VERSION",
    "KNOWN_PROTOCOL_VERSIONS",
    "McpCallResult",
    "McpClient",
    "McpClientError",
    "McpError",
    "McpNotification",
    "McpProtocolError",
    "McpRequest",
    "McpResponse",
    "McpServerConfig",
    "McpTimeoutError",
    "McpTool",
    "McpToolCatalog",
    "McpToolError",
    "McpTransport",
    "McpTransportError",
    "McpValidationError",
    "NAMESPACE_PREFIX",
    "RequestIdGenerator",
    "StdioTransport",
    "StreamableHttpTransport",
    "decode_message",
    "encode_message",
    "namespace_tool",
    "split_namespaced_tool",
]