"""本文件用途
------------
最小 MCP Client：initialize / tools/list（分页）/ tools/call / 关闭，
工具名命名空间 ``mcp__{server}__{tool}``，以及多 server 工具索引的冲突检测。

依据
----
- ``doc/电子规划/ag/cards/AG-5-MCP.md`` §4.4（Client、命名空间、安全）
- MCP 生命周期：initialize → notifications/initialized → tools/list / tools/call

主要责任模块
------------
本模块是 MCP 能力的唯一入口；**不**接入 ``app/tools/registry.py``、
``orchestrator``、``config`` 或前端。工具权限/审批由上层（AG-3 / G-A2）接入，
本模块不做任何自动批准或自动执行返回内容。
"""

from __future__ import annotations

import asyncio
import re
from dataclasses import dataclass, field
from typing import Any, Iterable, Iterator, Mapping

from app.mcp.http import StreamableHttpTransport
from app.mcp.protocol import (
    CLIENT_INFO,
    DEFAULT_PROTOCOL_VERSION,
    KNOWN_PROTOCOL_VERSIONS,
    McpProtocolError,
    McpToolError,
    McpTransportError,
    McpValidationError,
    McpTransport,
)
from app.mcp.stdio import StdioTransport

NAMESPACE_PREFIX = "mcp__"
_SAFE_NAME_RE = re.compile(r"^[A-Za-z0-9_-]{1,64}$")
_MAX_FUNCTION_NAME = 64


def _validate_safe_name(value: Any, label: str) -> str:
    if not isinstance(value, str) or not _SAFE_NAME_RE.fullmatch(value):
        raise McpValidationError(
            f"MCP {label} 只允许 [A-Za-z0-9_-] 且长度 1-64：{value!r}"
        )
    return value


def _validate_server_name(value: Any) -> str:
    """server 名额外禁止 ``__``：它是命名空间分隔符，否则 split 非单射。"""
    validated = _validate_safe_name(value, "server 名")
    if "__" in validated:
        raise McpValidationError("MCP server 名不得包含 '__'（命名空间分隔符）")
    return validated


def namespace_tool(server: str, tool: str) -> str:
    """生成 LLM 函数名安全的命名空间工具名。"""

    _validate_server_name(server)
    _validate_safe_name(tool, "工具名")
    namespaced = f"{NAMESPACE_PREFIX}{server}__{tool}"
    if len(namespaced) > _MAX_FUNCTION_NAME:
        raise McpValidationError(
            f"MCP 命名空间工具名超过 {_MAX_FUNCTION_NAME} 字符：{namespaced}"
        )
    return namespaced


def split_namespaced_tool(name: str) -> tuple[str, str]:
    """拆分 ``mcp__{server}__{tool}``；格式非法时抛 ``McpValidationError``。"""

    if not isinstance(name, str) or not name.startswith(NAMESPACE_PREFIX):
        raise McpValidationError(f"不是 MCP 命名空间工具名：{name!r}")
    parts = name.split("__", 2)
    if len(parts) != 3 or not parts[1] or not parts[2]:
        raise McpValidationError(f"MCP 命名空间工具名格式非法：{name!r}")
    # 两段都必须是 LLM 安全名；server 不允许 __（split 后已不可能，但防止手工构造）。
    _validate_server_name(parts[1])
    _validate_safe_name(parts[2], "工具名")
    return parts[1], parts[2]


@dataclass(frozen=True)
class McpServerConfig:
    """单个 MCP server 的连接配置；由调用方注入，不自动读取 config/环境密钥。"""

    name: str
    transport: str = "stdio"
    command: str | None = None
    args: tuple[str, ...] = ()
    env: Mapping[str, str] | None = None
    cwd: str | None = None
    url: str | None = None
    headers: Mapping[str, str] | None = None
    timeout: float = 30.0
    close_timeout: float = 3.0
    max_tool_pages: int = 50
    stderr_limit: int = 8192

    def __post_init__(self) -> None:
        _validate_safe_name(self.name, "server 名")
        if self.transport not in ("stdio", "http"):
            raise McpValidationError(f"不支持的 MCP transport：{self.transport!r}")
        object.__setattr__(self, "args", tuple(self.args))
        if self.env is not None:
            object.__setattr__(self, "env", dict(self.env))
        if self.headers is not None:
            object.__setattr__(self, "headers", dict(self.headers))
        if self.timeout <= 0:
            raise McpValidationError("MCP timeout 必须大于 0")
        if self.max_tool_pages <= 0:
            raise McpValidationError("MCP max_tool_pages 必须大于 0")
        if self.transport == "stdio":
            if not isinstance(self.command, str) or not self.command:
                raise McpValidationError("stdio 传输必须提供 command")
            if self.url is not None or self.headers is not None:
                raise McpValidationError("stdio 传输不能同时配置 url/headers")
        else:
            if not isinstance(self.url, str) or not self.url.startswith(("http://", "https://")):
                raise McpValidationError("http 传输必须提供 http(s):// url")
            if self.command is not None or self.args or self.env is not None or self.cwd is not None:
                raise McpValidationError("http 传输不能同时配置 command/args/env/cwd")


@dataclass(frozen=True)
class McpTool:
    """归一化后的 MCP 工具元数据。"""

    server: str
    name: str
    description: str
    input_schema: Mapping[str, Any]

    @property
    def namespaced_name(self) -> str:
        return namespace_tool(self.server, self.name)

    def to_llm_schema(self) -> dict[str, Any]:
        """转为 OpenAI function 工具 schema（供 G-A2 注册到 ToolSpec/LLM）。"""

        return {
            "type": "function",
            "function": {
                "name": self.namespaced_name,
                "description": self.description,
                "parameters": dict(self.input_schema),
            },
        }


@dataclass(frozen=True)
class McpCallResult:
    """tools/call 归一化结果；``is_error`` 对应 MCP 的 ``isError``。"""

    tool: str
    content: tuple[Mapping[str, Any], ...] = ()
    structured_content: Any = None
    is_error: bool = False
    raw: Mapping[str, Any] = field(default_factory=dict)


class McpClient:
    """单个 MCP server 的最小客户端。"""

    def __init__(self, config: McpServerConfig, *, transport: McpTransport | None = None) -> None:
        self.config = config
        self._transport: McpTransport = transport or self._build_transport()
        self._connect_lock = asyncio.Lock()
        self._connected = False
        self._closed = False
        self.protocol_version: str | None = None
        self.server_info: dict[str, Any] = {}
        self.server_capabilities: dict[str, Any] = {}
        self._tools: list[McpTool] | None = None

    def _build_transport(self) -> McpTransport:
        if self.config.transport == "stdio":
            return StdioTransport(
                self.config.command,
                self.config.args,
                env=self.config.env,
                cwd=self.config.cwd,
                timeout=self.config.timeout,
                close_timeout=self.config.close_timeout,
                stderr_limit=self.config.stderr_limit,
            )
        return StreamableHttpTransport(
            self.config.url,
            headers=self.config.headers,
            timeout=self.config.timeout,
            close_timeout=self.config.close_timeout,
        )

    # ------------------------------------------------------------------ 状态
    @property
    def transport(self) -> McpTransport:
        return self._transport

    @property
    def connected(self) -> bool:
        return self._connected

    @property
    def closed(self) -> bool:
        return self._closed

    @property
    def tools(self) -> tuple[McpTool, ...]:
        """最近一次 ``tools/list`` 的缓存（未拉取时为空）。"""

        return tuple(self._tools or ())

    @property
    def protocol_version_supported(self) -> bool:
        return self.protocol_version in KNOWN_PROTOCOL_VERSIONS

    async def __aenter__(self) -> "McpClient":
        return await self.connect()

    async def __aexit__(self, exc_type: Any, exc: Any, tb: Any) -> None:
        await self.close()

    # ------------------------------------------------------------------ 生命周期
    async def connect(self, *, preload_tools: bool = True) -> "McpClient":
        if self._closed:
            raise McpTransportError("McpClient 已关闭")
        if self._connected:
            return self
        async with self._connect_lock:
            if self._connected:
                return self
            await self._transport.start()
            try:
                result = await self._transport.request(
                    "initialize",
                    {
                        "protocolVersion": DEFAULT_PROTOCOL_VERSION,
                        "capabilities": {},
                        "clientInfo": dict(CLIENT_INFO),
                    },
                )
                self._apply_initialize(result)
                set_version = getattr(self._transport, "set_protocol_version", None)
                if callable(set_version):
                    set_version(self.protocol_version)
                await self._transport.notify("notifications/initialized")
                self._connected = True
                if preload_tools:
                    self._tools = await self.list_tools()
            except BaseException:
                self._connected = False
                try:
                    await self._transport.close()
                except BaseException:
                    pass
                self._closed = True
                raise
        return self

    async def close(self) -> None:
        if self._closed:
            return
        self._closed = True
        self._connected = False
        await self._transport.close()

    # ------------------------------------------------------------------ 工具
    async def list_tools(self) -> list[McpTool]:
        self._ensure_connected()
        tools: list[McpTool] = []
        seen_tools: set[str] = set()
        seen_cursors: set[str] = set()
        cursor: str | None = None

        for _ in range(self.config.max_tool_pages):
            params: dict[str, Any] = {"cursor": cursor} if cursor is not None else {}
            result = await self._transport.request("tools/list", params)
            if not isinstance(result, Mapping):
                raise McpProtocolError("tools/list result 必须是对象")
            raw_tools = result.get("tools")
            if not isinstance(raw_tools, list):
                raise McpProtocolError("tools/list result.tools 必须是数组")
            for raw_tool in raw_tools:
                tool = self._parse_tool(raw_tool)
                if tool.name in seen_tools:
                    raise McpProtocolError(f"tools/list 出现重复工具：{tool.name}")
                seen_tools.add(tool.name)
                tools.append(tool)

            next_cursor = result.get("nextCursor")
            if next_cursor is None or next_cursor == "":
                self._tools = tools
                return tools
            if not isinstance(next_cursor, str):
                raise McpProtocolError("tools/list nextCursor 必须是字符串")
            if next_cursor in seen_cursors:
                raise McpProtocolError("tools/list 分页游标循环")
            seen_cursors.add(next_cursor)
            cursor = next_cursor

        raise McpProtocolError(
            f"tools/list 超过最大分页数 {self.config.max_tool_pages}（疑似游标循环）"
        )

    async def call_tool(
        self, name: str, arguments: Mapping[str, Any] | None = None
    ) -> McpCallResult:
        self._ensure_connected()
        tool_name = self._resolve_tool_name(name)
        if arguments is None:
            tool_arguments: dict[str, Any] = {}
        elif isinstance(arguments, Mapping):
            tool_arguments = dict(arguments)
        else:
            raise McpValidationError("tools/call arguments 必须是 JSON 对象（dict）")

        try:
            result = await self._transport.request(
                "tools/call", {"name": tool_name, "arguments": tool_arguments}
            )
        except McpProtocolError as exc:
            if exc.rpc_error is not None:
                raise McpToolError(tool_name, exc.rpc_error) from exc
            raise
        if not isinstance(result, Mapping):
            raise McpProtocolError("tools/call result 必须是对象")

        raw_content = result.get("content", [])
        if raw_content is None:
            raw_content = []
        if not isinstance(raw_content, list) or not all(
            isinstance(item, Mapping) for item in raw_content
        ):
            raise McpProtocolError("tools/call result.content 必须是对象数组")
        is_error = result.get("isError", False)
        if not isinstance(is_error, bool):
            raise McpProtocolError("tools/call result.isError 必须是布尔值")

        return McpCallResult(
            tool=tool_name,
            content=tuple(dict(item) for item in raw_content),
            structured_content=result.get("structuredContent"),
            is_error=is_error,
            raw=dict(result),
        )

    # ------------------------------------------------------------------ 内部
    def _ensure_connected(self) -> None:
        if self._closed:
            raise McpTransportError("McpClient 已关闭")
        if not self._connected:
            raise McpTransportError("McpClient 未连接（先 await connect()）")

    def _apply_initialize(self, result: Any) -> None:
        if not isinstance(result, Mapping):
            raise McpProtocolError("initialize result 必须是对象")
        version = result.get("protocolVersion")
        if not isinstance(version, str) or not version:
            raise McpProtocolError("initialize 缺少 protocolVersion")
        capabilities = result.get("capabilities", {})
        if not isinstance(capabilities, Mapping):
            raise McpProtocolError("initialize capabilities 必须是对象")
        server_info = result.get("serverInfo", {})
        if not isinstance(server_info, Mapping):
            raise McpProtocolError("initialize serverInfo 必须是对象")
        self.protocol_version = version
        self.server_capabilities = dict(capabilities)
        self.server_info = dict(server_info)

    def _parse_tool(self, raw: Any) -> McpTool:
        if not isinstance(raw, Mapping):
            raise McpProtocolError("tools/list 的每个工具必须是对象")
        name = _validate_safe_name(raw.get("name"), "工具名")
        description = raw.get("description", "")
        if description is None:
            description = ""
        if not isinstance(description, str):
            raise McpProtocolError(f"工具 {name} 的 description 必须是字符串")
        input_schema = raw.get("inputSchema")
        if not isinstance(input_schema, Mapping):
            raise McpProtocolError(f"工具 {name} 缺少 inputSchema 对象")
        tool = McpTool(
            server=self.config.name,
            name=name,
            description=description,
            input_schema=dict(input_schema),
        )
        namespace_tool(self.config.name, name)  # 校验命名空间总长度
        return tool

    def _resolve_tool_name(self, name: str) -> str:
        if not isinstance(name, str) or not name:
            raise McpValidationError("工具名必须是非空字符串")
        if name.startswith(NAMESPACE_PREFIX):
            server, raw_name = split_namespaced_tool(name)
            if server != self.config.name:
                raise McpValidationError(
                    f"工具命名空间 server={server} 与当前 client={self.config.name} 不一致"
                )
            name = raw_name
        return _validate_safe_name(name, "工具名")


class McpToolCatalog:
    """多 server 的命名空间工具索引（仅内存；不注册到 ``app/tools/registry.py``）。"""

    def __init__(self) -> None:
        self._servers: set[str] = set()
        self._tools: dict[str, McpTool] = {}

    def register_server(self, server: str, tools: Iterable[McpTool]) -> None:
        _validate_safe_name(server, "server 名")
        if server in self._servers:
            raise McpValidationError(f"重复注册 MCP server：{server}")
        pending: dict[str, McpTool] = {}
        for tool in tools:
            if tool.server != server:
                raise McpValidationError(
                    f"MCP 工具 {tool.name} 的 server={tool.server} 与注册参数 {server} 不一致"
                )
            namespaced = tool.namespaced_name
            if namespaced in self._tools or namespaced in pending:
                raise McpValidationError(f"MCP 工具命名冲突：{namespaced}")
            pending[namespaced] = tool
        self._servers.add(server)
        self._tools.update(pending)

    def get(self, namespaced_name: str) -> McpTool:
        return self._tools[namespaced_name]

    def __contains__(self, namespaced_name: object) -> bool:
        return namespaced_name in self._tools

    def __len__(self) -> int:
        return len(self._tools)

    def __iter__(self) -> Iterator[McpTool]:
        return iter(self._tools.values())

    @property
    def namespaced_names(self) -> tuple[str, ...]:
        return tuple(self._tools)


__all__ = [
    "McpCallResult",
    "McpClient",
    "McpServerConfig",
    "McpTool",
    "McpToolCatalog",
    "NAMESPACE_PREFIX",
    "namespace_tool",
    "split_namespaced_tool",
]