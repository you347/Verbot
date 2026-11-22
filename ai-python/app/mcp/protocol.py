"""本文件用途
------------
MCP 客户端协议层：JSON-RPC 2.0 消息模型、错误对象、异常分类与行帧编解码。

依据
----
- ``doc/电子规划/ag/cards/AG-5-MCP.md`` §4.1（JSON-RPC 2.0 / 版本 / 错误分类）
- MCP 规范的最小 JSON-RPC 2.0 子集：request / response / notification / error

主要责任模块
------------
``app/mcp`` 的 stdio / Streamable HTTP 传输与 ``McpClient`` 共用。

安全边界
--------
本模块只依赖标准库；错误消息只含方法名、错误码与服务器给出的 message/data，
**不包含**请求头、环境变量或调用方注入的 token；``McpTransportError.details``
仅用于调用方可控的诊断文本（HTTP 实现不填充响应正文）。
"""

from __future__ import annotations

import json
from dataclasses import dataclass
from typing import Any, Mapping, Protocol, runtime_checkable

JSONRPC_VERSION = "2.0"

#: 客户端默认请求的协议版本。服务器可在 initialize 响应中回退/协商，
#: 客户端以服务器返回值为准（见 ``McpClient.protocol_version``），不硬编码未来版本。
DEFAULT_PROTOCOL_VERSION = "2025-06-18"

#: 客户端本地已知的协议版本；仅用于暴露兼容性判断，不作为拒绝未来版本的理由。
KNOWN_PROTOCOL_VERSIONS = ("2024-11-05", "2025-03-26", "2025-06-18")

SESSION_ID_HEADER = "Mcp-Session-Id"
PROTOCOL_VERSION_HEADER = "MCP-Protocol-Version"

CLIENT_INFO = {"name": "verbot-mcp-client", "version": "0.1.0"}


class McpClientError(Exception):
    """MCP 客户端异常基类。"""


class McpProtocolError(McpClientError):
    """协议层错误：非法消息、非法响应结构、服务器返回 JSON-RPC error 等。"""

    def __init__(self, message: str, *, rpc_error: "McpError | None" = None) -> None:
        super().__init__(message)
        self.rpc_error = rpc_error


class McpTimeoutError(McpClientError):
    """单次请求在超时时间内未完成。"""

    def __init__(self, method: str, timeout: float) -> None:
        super().__init__(f"MCP 请求超时：method={method} timeout={timeout:.3f}s")
        self.method = method
        self.timeout = timeout


class McpTransportError(McpClientError):
    """传输层错误：进程退出、管道断开、HTTP 非 2xx、会话失效等。"""

    def __init__(self, message: str, *, status_code: int | None = None, details: str = "") -> None:
        super().__init__(message)
        self.status_code = status_code
        #: 可选诊断文本（例如 stderr 摘要）；不得包含密钥，不进入 ``str()``。
        self.details = details


class McpToolError(McpClientError):
    """tools/call 收到 JSON-RPC error（服务器拒绝执行该工具调用）。"""

    def __init__(self, tool: str, rpc_error: "McpError") -> None:
        super().__init__(
            f"MCP 工具调用失败：tool={tool} code={rpc_error.code} message={rpc_error.message}"
        )
        self.tool = tool
        self.rpc_error = rpc_error


class McpValidationError(McpClientError, ValueError):
    """客户端参数/命名/配置校验失败。"""


@dataclass(frozen=True)
class McpError:
    """JSON-RPC 2.0 error 对象。"""

    code: int
    message: str
    data: Any = None

    def to_dict(self) -> dict[str, Any]:
        payload: dict[str, Any] = {"code": self.code, "message": self.message}
        if self.data is not None:
            payload["data"] = self.data
        return payload

    @classmethod
    def from_dict(cls, raw: Mapping[str, Any]) -> "McpError":
        if not isinstance(raw, Mapping):
            raise McpProtocolError("JSON-RPC error 必须是对象")
        code = raw.get("code")
        message = raw.get("message")
        if isinstance(code, bool) or not isinstance(code, int):
            raise McpProtocolError("JSON-RPC error.code 必须是整数")
        if not isinstance(message, str):
            raise McpProtocolError("JSON-RPC error.message 必须是字符串")
        return cls(code=code, message=message, data=raw.get("data"))


def _validate_id(value: Any) -> int | str:
    if isinstance(value, bool) or not isinstance(value, (int, str)):
        raise McpProtocolError("JSON-RPC id 必须是整数或字符串")
    return value


@dataclass(frozen=True)
class McpRequest:
    id: int | str
    method: str
    params: dict[str, Any] | None = None

    def to_dict(self) -> dict[str, Any]:
        payload: dict[str, Any] = {"jsonrpc": JSONRPC_VERSION, "id": self.id, "method": self.method}
        if self.params is not None:
            payload["params"] = self.params
        return payload


@dataclass(frozen=True)
class McpNotification:
    method: str
    params: dict[str, Any] | None = None

    def to_dict(self) -> dict[str, Any]:
        payload: dict[str, Any] = {"jsonrpc": JSONRPC_VERSION, "method": self.method}
        if self.params is not None:
            payload["params"] = self.params
        return payload


@dataclass(frozen=True)
class McpResponse:
    id: int | str
    result: Any = None
    error: McpError | None = None

    @classmethod
    def from_dict(cls, raw: Mapping[str, Any]) -> "McpResponse":
        if not isinstance(raw, Mapping):
            raise McpProtocolError("JSON-RPC response 必须是对象")
        if raw.get("jsonrpc") != JSONRPC_VERSION:
            raise McpProtocolError("JSON-RPC response 缺少 jsonrpc=\"2.0\"")
        request_id = _validate_id(raw.get("id"))
        has_error = "error" in raw
        has_result = "result" in raw
        if has_error and has_result:
            raise McpProtocolError("JSON-RPC response 不能同时包含 result 与 error")
        if has_error:
            return cls(id=request_id, error=McpError.from_dict(raw["error"]))
        if not has_result:
            raise McpProtocolError("JSON-RPC response 缺少 result 或 error")
        return cls(id=request_id, result=raw["result"])


def decode_message(
    raw: str | bytes | Mapping[str, Any],
) -> McpResponse | McpNotification | None:
    """把一行/一段 JSON 文本解码为消息对象。

    - 返回 ``McpResponse``：对请求的响应；
    - 返回 ``McpNotification``：服务器通知（客户端忽略）；
    - 返回 ``None``：空行，或服务器发起的请求（最小客户端未声明
      sampling/roots/elicitation 能力，按规范不应收到；收到时忽略并计数）。
    """

    if isinstance(raw, (str, bytes)):
        text = raw.decode("utf-8", "replace") if isinstance(raw, bytes) else raw
        text = text.strip()
        if not text:
            return None
        try:
            payload = json.loads(text)
        except json.JSONDecodeError as exc:
            raise McpProtocolError(f"非法 JSON：{exc.msg}") from exc
    else:
        payload = raw

    if not isinstance(payload, Mapping):
        raise McpProtocolError("JSON-RPC 消息必须是对象")
    if payload.get("jsonrpc") != JSONRPC_VERSION:
        raise McpProtocolError('JSON-RPC 消息缺少 jsonrpc="2.0"')

    has_id = "id" in payload
    if "method" in payload:
        method = payload.get("method")
        if not isinstance(method, str) or not method:
            raise McpProtocolError("JSON-RPC method 必须是非空字符串")
        params = payload.get("params")
        if params is not None and not isinstance(params, Mapping):
            raise McpProtocolError("JSON-RPC params 必须是对象")
        if not has_id:
            return McpNotification(method=method, params=dict(params) if params else None)
        return None
    if not has_id:
        raise McpProtocolError("JSON-RPC 消息缺少 id")
    return McpResponse.from_dict(payload)


def encode_message(message: McpRequest | McpNotification | Mapping[str, Any]) -> bytes:
    """编码为一行 UTF-8 JSON（stdio 帧）；字符串内的换行由 json 转义，不会破坏分帧。"""

    payload = message.to_dict() if isinstance(message, (McpRequest, McpNotification)) else dict(message)
    try:
        text = json.dumps(payload, ensure_ascii=False, separators=(",", ":"))
    except (TypeError, ValueError) as exc:
        raise McpValidationError(f"JSON-RPC 消息无法序列化：{type(exc).__name__}") from exc
    return (text + "\n").encode("utf-8")


class RequestIdGenerator:
    """单调递增的请求 id（单事件循环内使用）。"""

    def __init__(self, start: int = 1) -> None:
        self._next = start

    def next(self) -> int:
        value = self._next
        self._next += 1
        return value


@runtime_checkable
class McpTransport(Protocol):
    """传输接口；stdio 与 Streamable HTTP 均实现它。"""

    async def start(self) -> None:  # pragma: no cover - 协议声明
        ...

    async def request(
        self,
        method: str,
        params: dict[str, Any] | None = None,
        *,
        timeout: float | None = None,
    ) -> Any:  # pragma: no cover - 协议声明
        ...

    async def notify(self, method: str, params: dict[str, Any] | None = None) -> None:  # pragma: no cover
        ...

    async def close(self) -> None:  # pragma: no cover - 协议声明
        ...