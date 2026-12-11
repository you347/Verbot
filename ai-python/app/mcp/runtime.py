"""本文件用途
------------
AG-5 MCP **运行时接线**（WB-2b）：把 ``AG_MCP_SERVERS_JSON`` 声明的 MCP server 工具
接入 ReAct 工具目录，并负责工具调用、关闭与写后校验口径的注册。

依据
----
- ``doc/电子规划/ag/cards/WB-2-RUNTIME-CLOSE.md`` §3（WB-2b）
- ``doc/电子规划/ag/cards/AG-5-MCP.md`` §4.4（Client / 命名空间 / 安全）
- MCP 生命周期：initialize → notifications/initialized → tools/list / tools/call

主要责任模块
------------
- ``app/tools/registry.py``：flag 开启时把 ``cached_tool_specs()`` 合并进工具目录；
- ``app/core/orchestrator.py``：工具循环里 ``await load_mcp_tools(settings)`` 懒连接，
  MCP 工具一律按 external 风险（权限 ask），任务结束调用 ``close_mcp_clients()``。

安全边界
--------
- ``app/mcp/{client,http,stdio,protocol}.py`` **一行未改**：本模块只调用既有 API；
- **不读 .env、不落密钥**：``env`` 的每个值只允许是**系统环境变量名**，由本模块在
  运行期从 ``os.environ`` 解析；明文值（含 ``=``/``:``/空白）一律拒绝并告警；
- 连接失败只 WARN，不阻断任务；工具调用异常/超时归一化为 ``ToolResult``；
- 工具目录按 flag + 配置指纹缓存；关闭只断开 client，不清目录（避免重复告警）。
"""

from __future__ import annotations

import asyncio
import atexit
import hashlib
import json
import logging
import os
import re
import time
from dataclasses import dataclass, field
from typing import Any, Iterable, Mapping, Optional

from app.mcp.client import (
    McpClient,
    McpServerConfig,
    NAMESPACE_PREFIX,
    split_namespaced_tool,
)
from app.mcp.protocol import (
    McpClientError,
    McpValidationError,
)
from app.tools.base import ToolResult

logger = logging.getLogger(__name__)

#: 单次 ``tools/call`` 的默认超时（秒）；超时按失败收口，不阻塞工具循环。
DEFAULT_CALL_TIMEOUT = 30.0
#: 回灌给 LLM 的文本上限（超出截断并置 ``truncated=True``，禁止静默）。
MAX_MESSAGE_CHARS = 4000
#: 错误信息里的诊断文本上限（避免把服务器原始报错整段回灌）。
_MAX_ERROR_CHARS = 300
#: ``env`` 的值只允许是系统环境变量名（形如 ``GITHUB_TOKEN``）。
_ENV_NAME_RE = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*$")
#: HTTP 请求头名允许的字符（比环境变量名宽：``X-Api-Key`` 等）。
_HEADER_NAME_RE = re.compile(r"^[A-Za-z0-9!#$%&'*+.^_`|~-]{1,128}$")


# ---------------------------------------------------------------------------
# 配置解析（不落密钥）
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class McpRuntimeServer:
    """解析后的单个 server 配置（``env`` 已是**解析后的实际值**，绝不写日志）。"""

    name: str
    transport: str = "stdio"
    command: Optional[str] = None
    args: tuple[str, ...] = ()
    #: repr=False：即使被误打印也不输出凭据。
    env: Optional[Mapping[str, str]] = field(default=None, repr=False)
    url: Optional[str] = None
    headers: Optional[Mapping[str, str]] = field(default=None, repr=False)
    allowed_tools: tuple[str, ...] = ()

    def __post_init__(self) -> None:
        object.__setattr__(self, "args", tuple(self.args))
        object.__setattr__(self, "allowed_tools", tuple(self.allowed_tools))
        object.__setattr__(self, "env", dict(self.env or {}))
        object.__setattr__(self, "headers", dict(self.headers or {}))

    def to_client_config(self, *, timeout: float = DEFAULT_CALL_TIMEOUT) -> McpServerConfig:
        """转为 ``McpClient`` 的连接配置（复用既有校验，不复制协议逻辑）。"""

        return McpServerConfig(
            name=self.name,
            transport=self.transport,
            command=self.command,
            args=self.args,
            env=self.env or None,
            url=self.url,
            headers=self.headers or None,
            timeout=timeout,
        )


@dataclass(frozen=True)
class McpToolSpec:
    """单个 MCP 工具的运行时元数据（``name`` 已是命名空间名）。"""

    server: str
    name: str
    tool_name: str
    description: str
    input_schema: Mapping[str, Any]
    read_only: bool = False

    @property
    def display_name(self) -> str:
        """人读名 ``server.tool``（LLM 函数名仍是 ``mcp__server__tool``）。"""

        return f"{self.server}.{self.tool_name}"


def _resolve_env(
    server: str, raw: Any, environ: Mapping[str, str]
) -> dict[str, str]:
    """把 ``{"KEY": "SYSTEM_ENV_NAME"}`` 解析为实际值。

    只接受**系统环境变量名**（``_ENV_NAME_RE``）：
    - 值为空串时按「同名引用」（``{"GITHUB_TOKEN": ""}`` 等价于 ``{"GITHUB_TOKEN": "GITHUB_TOKEN"}``）；
    - 引用的变量不存在 → WARN 并跳过该键（server 仍可启动）；
    - 出现明文/非法形态 → WARN 并跳过该键（绝不把字面量塞进子进程环境）。
    """

    if raw is None:
        return {}
    if not isinstance(raw, Mapping):
        logger.warning("MCP server %s 的 env 必须是对象，已忽略", server)
        return {}
    resolved: dict[str, str] = {}
    for key, value in raw.items():
        if not isinstance(key, str) or not _ENV_NAME_RE.fullmatch(key):
            logger.warning("MCP server %s 的 env 键非法，已跳过：%r", server, key)
            continue
        ref = key if value in ("", None) else value
        if not isinstance(ref, str) or not _ENV_NAME_RE.fullmatch(ref):
            # 明文值/表达式（含 $、=、空白、冒号）一律拒绝：只允许引用环境变量名。
            logger.warning(
                "MCP server %s 的 env[%s] 不是系统环境变量名，已跳过（不允许落明文密钥）",
                server,
                key,
            )
            continue
        actual = environ.get(ref)
        if actual is None:
            logger.warning(
                "MCP server %s 引用的环境变量不存在，已跳过：env[%s] -> %s",
                server,
                key,
                ref,
            )
            continue
        resolved[key] = actual
    return resolved


def _trusted_secret_map(server: str, raw: Any, *, label: str) -> dict[str, str]:
    """**trusted 路径**：接受 Java 已解密的字面量 env/headers。

    与 ``_resolve_env``（环境变量名引用）不同：Java 从加密库读出后一次性下发，
    Python 只原样注入子进程/请求头，**不查 os.environ、不写日志**。
    空值（Java 侧「保留旧值」语义）直接跳过；非法键名 WARN 并跳过。
    """

    if raw is None:
        return {}
    if not isinstance(raw, Mapping):
        logger.warning("MCP server %s 的 %s 必须是对象，已忽略", server, label)
        return {}
    pattern = _ENV_NAME_RE if label == "env" else _HEADER_NAME_RE
    resolved: dict[str, str] = {}
    for key, value in raw.items():
        if not isinstance(key, str) or not pattern.fullmatch(key):
            logger.warning("MCP server %s 的 %s 键非法，已跳过：%r", server, label, key)
            continue
        if not isinstance(value, str) or value == "":
            continue
        resolved[key] = value
    return resolved


def _parse_one(
    index: int, item: Any, environ: Mapping[str, str]
) -> Optional[McpRuntimeServer]:
    if not isinstance(item, Mapping):
        logger.warning("AG_MCP_SERVERS_JSON[%d] 不是对象，已跳过", index)
        return None
    name = item.get("name")
    transport = item.get("transport", "stdio")
    args_raw = item.get("args") or ()
    if not isinstance(args_raw, (list, tuple)) or not all(
        isinstance(arg, str) for arg in args_raw
    ):
        logger.warning("MCP server %r 的 args 必须是字符串数组，已跳过", name)
        return None
    allowed_raw = item.get("allowed_tools")
    allowed: tuple[str, ...] = ()
    if allowed_raw is not None:
        if not isinstance(allowed_raw, (list, tuple)) or not all(
            isinstance(code, str) and code for code in allowed_raw
        ):
            logger.warning("MCP server %r 的 allowed_tools 必须是字符串数组，已忽略", name)
        else:
            allowed = tuple(allowed_raw)

    server_name = name if isinstance(name, str) else str(name or "")
    env = _resolve_env(server_name, item.get("env"), environ)
    server = McpRuntimeServer(
        name=server_name,
        transport=str(transport or "stdio"),
        command=item.get("command") if isinstance(item.get("command"), str) else None,
        args=tuple(args_raw),
        env=env,
        url=item.get("url") if isinstance(item.get("url"), str) else None,
        allowed_tools=allowed,
    )
    try:
        # 复用 client 侧校验（server 名安全字符、transport、stdio/http 互斥字段、url 形态）。
        server.to_client_config()
    except McpValidationError as exc:
        logger.warning("MCP server 配置非法，已跳过：name=%r error=%s", server_name, exc)
        return None
    return server


def parse_mcp_servers(
    raw: str, *, environ: Optional[Mapping[str, str]] = None
) -> list[McpRuntimeServer]:
    """解析 ``ag_mcp_servers_json``；任何非法项只告警跳过，不抛异常。"""

    text = (raw or "").strip()
    if not text:
        return []
    try:
        payload = json.loads(text)
    except json.JSONDecodeError as exc:
        logger.warning("AG_MCP_SERVERS_JSON 不是合法 JSON（MCP 不启用）：%s", exc.msg)
        return []
    if not isinstance(payload, list):
        logger.warning("AG_MCP_SERVERS_JSON 必须是 JSON 数组（MCP 不启用）")
        return []
    env_source = environ if environ is not None else os.environ
    servers: list[McpRuntimeServer] = []
    seen: set[str] = set()
    for index, item in enumerate(payload):
        server = _parse_one(index, item, env_source)
        if server is None:
            continue
        if server.name in seen:
            logger.warning("AG_MCP_SERVERS_JSON 出现重复 server=%r，已跳过后者", server.name)
            continue
        seen.add(server.name)
        servers.append(server)
    return servers


def parse_server_refs(refs: Iterable[Any]) -> list[McpRuntimeServer]:
    """解析 Java 下发的 ``agent_config.mcp_servers``（trusted 明文路径）。

    - 支持 pydantic 对象（``model_dump()``）或原始 dict；
    - ``env`` / ``headers`` 按**字面量**接受（Java 已解密），不查环境变量、不写日志；
    - 任何非法项只 WARN 跳过；server 名重复时保留前者。
    """

    servers: list[McpRuntimeServer] = []
    seen: set[str] = set()
    for index, item in enumerate(refs or ()):
        if hasattr(item, "model_dump"):
            data = item.model_dump()
        else:
            data = item
        if not isinstance(data, Mapping):
            logger.warning("agent_config.mcp_servers[%d] 不是对象，已跳过", index)
            continue
        raw_name = data.get("name")
        server_name = raw_name if isinstance(raw_name, str) else str(raw_name or "")
        args_raw = data.get("args") or ()
        allowed_raw = data.get("allowed_tools") or ()
        if not isinstance(args_raw, (list, tuple)) or not all(
            isinstance(arg, str) for arg in args_raw
        ):
            logger.warning("MCP server %r 的 args 必须是字符串数组，已跳过", server_name)
            continue
        allowed: tuple[str, ...] = ()
        if isinstance(allowed_raw, (list, tuple)) and all(
            isinstance(code, str) and code for code in allowed_raw
        ):
            allowed = tuple(allowed_raw)
        server = McpRuntimeServer(
            name=server_name,
            transport=str(data.get("transport") or "stdio"),
            command=data.get("command") if isinstance(data.get("command"), str) else None,
            args=tuple(args_raw),
            env=_trusted_secret_map(server_name, data.get("env"), label="env"),
            url=data.get("url") if isinstance(data.get("url"), str) else None,
            headers=_trusted_secret_map(server_name, data.get("headers"), label="headers"),
            allowed_tools=allowed,
        )
        try:
            server.to_client_config()
        except McpValidationError as exc:
            logger.warning(
                "MCP server 配置非法，已跳过：name=%r error=%s", server_name, exc
            )
            continue
        if server.name in seen:
            logger.warning("agent_config.mcp_servers 出现重复 server=%r，已跳过后者", server.name)
            continue
        seen.add(server.name)
        servers.append(server)
    return servers


def _servers_fingerprint(servers: Iterable[McpRuntimeServer]) -> str:
    """配置指纹（含凭据），只用于判断「是否需要重连」，**不写日志**。"""

    payload = [
        {
            "name": server.name,
            "transport": server.transport,
            "command": server.command,
            "args": list(server.args),
            "url": server.url,
            "env": dict(server.env or {}),
            "headers": dict(server.headers or {}),
            "allowed_tools": list(server.allowed_tools),
        }
        for server in servers
    ]
    text = json.dumps(payload, ensure_ascii=False, sort_keys=True)
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


# ---------------------------------------------------------------------------
# 运行时状态
# ---------------------------------------------------------------------------


@dataclass
class _RuntimeState:
    clients: dict[str, McpClient]
    client_loop: Optional[asyncio.AbstractEventLoop] = None
    lock: Optional[asyncio.Lock] = None
    lock_loop: Optional[asyncio.AbstractEventLoop] = None


_STATE = _RuntimeState(clients={})
#: 工具目录缓存（**与事件循环无关**：只有元数据，不含连接）。
_CATALOG: dict[str, McpToolSpec] = {}
_REGISTRY_SPECS: list[Any] = []
#: 生成目录时的配置指纹（flag + JSON 原文）；变化时丢弃目录重新加载。
_CATALOG_KEY: Optional[tuple[bool, str]] = None
_EMPTY_WARNED = False


def _settings() -> Any:
    from app.core.config import settings  # noqa: WPS433 - 延迟导入，避免模块环

    return settings


def _lock_for_loop() -> asyncio.Lock:
    """每个事件循环一把锁（测试里 ``asyncio.run`` 会换循环，不能复用旧锁）。"""

    loop = asyncio.get_running_loop()
    if _STATE.lock is None or _STATE.lock_loop is not loop:
        _STATE.lock = asyncio.Lock()
        _STATE.lock_loop = loop
    return _STATE.lock


def _drop_stale_clients() -> None:
    """事件循环已换：旧 client 的管道/子进程绑在旧循环上，直接丢弃并尽力收尸。"""

    loop = asyncio.get_running_loop()
    if _STATE.client_loop is None or _STATE.client_loop is loop:
        return
    _terminate_clients_sync(_STATE.clients.values())
    _STATE.clients.clear()
    _STATE.client_loop = None


def _terminate_clients_sync(clients: Iterable[McpClient]) -> None:
    """进程退出/重置时的同步兜底：只 terminate 子进程，不 await（不依赖事件循环）。"""

    for client in clients:
        proc = getattr(getattr(client, "transport", None), "process", None)
        if proc is None:
            continue
        try:
            if proc.poll() is None:
                proc.terminate()
        except Exception:  # noqa: BLE001 - 收尸失败不得影响退出
            pass


# ---------------------------------------------------------------------------
# 加载 / 调用 / 关闭
# ---------------------------------------------------------------------------


async def _fetch_read_only_hints(client: McpClient) -> dict[str, bool]:
    """从原始 ``tools/list`` 读 ``annotations.readOnlyHint``。

    ``McpTool`` 只保留 name/description/inputSchema（协议库一行未改），
    因此这里经 ``client.transport.request`` 再读一次分页结果；任何失败只 WARN，
    按「非只读」处理（安全默认：未声明只读 → 走 unverified 阻断）。
    """

    hints: dict[str, bool] = {}
    cursor: Optional[str] = None
    try:
        for _ in range(client.config.max_tool_pages):
            params: dict[str, Any] = {"cursor": cursor} if cursor else {}
            result = await client.transport.request("tools/list", params)
            if not isinstance(result, Mapping):
                break
            for raw_tool in result.get("tools") or ():
                if not isinstance(raw_tool, Mapping):
                    continue
                name = raw_tool.get("name")
                annotations = raw_tool.get("annotations")
                if isinstance(name, str) and isinstance(annotations, Mapping):
                    read_only = annotations.get("readOnlyHint")
                    if isinstance(read_only, bool):
                        hints[name] = read_only
            next_cursor = result.get("nextCursor")
            if not isinstance(next_cursor, str) or not next_cursor:
                break
            cursor = next_cursor
    except Exception as exc:  # noqa: BLE001 - 注解是可选项，读不到按非只读
        logger.warning(
            "MCP tools/list 注解读取失败（按非只读处理）：server=%s error=%s",
            client.config.name,
            type(exc).__name__,
        )
    return hints


def _build_tool_specs(
    server: McpRuntimeServer,
    tools: Iterable[Any],
    hints: Mapping[str, bool],
) -> list[McpToolSpec]:
    allowed = set(server.allowed_tools)
    specs: list[McpToolSpec] = []
    for tool in tools:
        if allowed and tool.name not in allowed:
            continue
        try:
            namespaced = tool.namespaced_name
        except McpValidationError as exc:
            logger.warning(
                "MCP 工具命名非法，已跳过：server=%s tool=%r error=%s",
                server.name,
                getattr(tool, "name", ""),
                exc,
            )
            continue
        specs.append(
            McpToolSpec(
                server=server.name,
                name=namespaced,
                tool_name=tool.name,
                description=str(tool.description or ""),
                input_schema=dict(tool.input_schema or {}),
                read_only=bool(hints.get(tool.name, False)),
            )
        )
    return specs


def to_registry_spec(tool: McpToolSpec) -> Any:
    """把 ``McpToolSpec`` 转为 ``registry.ToolSpec``（handler 只做转发，不含业务）。"""

    from app.tools.registry import ToolSpec  # noqa: WPS433 - registry 反向延迟导入本模块

    properties = tool.input_schema.get("properties")
    parameters: dict[str, str] = {}
    if isinstance(properties, Mapping):
        for key, value in properties.items():
            description = value.get("description") if isinstance(value, Mapping) else ""
            parameters[str(key)] = str(description or "")

    async def _handler(**kwargs: Any) -> ToolResult:
        # orchestrator 会注入这两个通用上下文参数；MCP 工具不接受它们。
        kwargs.pop("workspace_path", None)
        kwargs.pop("agent_id", None)
        return await call_mcp_tool(tool.name, kwargs)

    return ToolSpec(
        code=tool.name,
        name=tool.display_name,
        description=tool.description,
        category="mcp",
        phase="P1",
        parameters=parameters,
        handler=_handler,
        input_schema=dict(tool.input_schema),
    )


def register_verification_modes(tools: Iterable[McpToolSpec]) -> None:
    """把 MCP 工具登记进写后校验分类表（与 exec 口径一致）。

    - ``readOnlyHint=true`` → ``read_only``：成功调用跳过写后校验；
    - 其余 → ``external``：无注册只读探针 → ``unverified``（阻断 done）。
    被拒绝/跳过的调用同样按 ``failed`` 阻断（``verification_for_blocked_tool``）。
    """

    from app.core import verify_policies  # noqa: WPS433

    for tool in tools:
        verify_policies.TOOL_MODES[tool.name] = "read_only" if tool.read_only else "external"


def unregister_verification_modes() -> None:
    from app.core import verify_policies  # noqa: WPS433

    for name in [key for key in verify_policies.TOOL_MODES if key.startswith(NAMESPACE_PREFIX)]:
        verify_policies.TOOL_MODES.pop(name, None)


def cached_tool_specs() -> list[Any]:
    """已加载的 MCP ``registry.ToolSpec`` 列表（未加载/flag 关闭时为空）。"""

    return list(_REGISTRY_SPECS)


def cached_tools() -> list[McpToolSpec]:
    """已加载的 MCP 工具元数据（供测试/自检）。"""

    return list(_CATALOG.values())


def connected_servers() -> tuple[str, ...]:
    """当前保持连接的 server 名（有序；关闭/断开后不在此列）。"""

    return tuple(sorted(_STATE.clients))


def _reset_catalog() -> None:
    global _CATALOG_KEY
    unregister_verification_modes()
    _CATALOG.clear()
    _REGISTRY_SPECS.clear()
    _CATALOG_KEY = None


async def close_mcp_clients() -> None:
    """关闭全部 client（任务结束/进程退出钩子）；幂等，失败只 WARN。

    只断开连接，**保留工具目录**：下一轮任务按需重连，不会重复合并/重复告警。
    """

    clients = list(_STATE.clients.values())
    _STATE.clients.clear()
    _STATE.client_loop = None
    for client in clients:
        try:
            await client.close()
        except Exception as exc:  # noqa: BLE001 - 关闭失败不影响任务结果
            logger.warning(
                "MCP client 关闭失败：server=%s error=%s", client.config.name, type(exc).__name__
            )


def reset_mcp_runtime() -> None:
    """同步重置（测试/主控用）：终止子进程并清空目录缓存与校验分类。"""

    global _EMPTY_WARNED
    _terminate_clients_sync(_STATE.clients.values())
    _STATE.clients.clear()
    _STATE.client_loop = None
    _STATE.lock = None
    _STATE.lock_loop = None
    _reset_catalog()
    _EMPTY_WARNED = False


async def _connect_servers(servers: Iterable[McpRuntimeServer]) -> None:
    """逐个 server 懒连接并拉工具目录；单个失败只 WARN（不影响其它 server）。"""

    for server in servers:
        client: Optional[McpClient] = None
        try:
            client = McpClient(server.to_client_config())
            # 整个握手（initialize + initialized + tools/list）受总预算约束：
            # 每个请求还有传输层自身的超时，这里再加一道，避免 server 卡死拖住任务。
            budget = max(5.0, DEFAULT_CALL_TIMEOUT * 2)
            await asyncio.wait_for(client.connect(), timeout=budget)
            hints = await _fetch_read_only_hints(client)
        except asyncio.TimeoutError:
            logger.warning("MCP server 连接超时（跳过，不阻断任务）：server=%s", server.name)
            if client is not None:
                try:
                    await client.close()
                except Exception:  # noqa: BLE001
                    pass
            continue
        except Exception as exc:  # noqa: BLE001 - 连接失败只告警
            logger.warning(
                "MCP server 连接失败（跳过，不阻断任务）：server=%s error=%s",
                server.name,
                type(exc).__name__,
            )
            if client is not None:
                try:
                    await client.close()
                except Exception:  # noqa: BLE001
                    pass
            continue

        _STATE.clients[server.name] = client
        _STATE.client_loop = asyncio.get_running_loop()
        for spec in _build_tool_specs(server, client.tools, hints):
            # 目录只增不改：重连时保留既有 spec 对象（registry 合并按对象身份去重）。
            _CATALOG.setdefault(spec.name, spec)
        logger.info(
            "MCP server 已连接：server=%s tools=%s read_only=%s",
            server.name,
            len(client.tools),
            sorted(spec.name for spec in _CATALOG.values() if spec.read_only),
        )


async def _clear_catalog() -> None:
    """清空工具目录并断开连接（per-agent 模式切换 / 明确无 MCP 时使用）。"""

    async with _lock_for_loop():
        _drop_stale_clients()
        if _CATALOG_KEY is not None or _STATE.clients:
            await close_mcp_clients()
            _reset_catalog()


async def load_mcp_tools(
    settings_obj: Any = None, agent_servers: Optional[Iterable[Any]] = None
) -> list[McpToolSpec]:
    """按配置懒连接、``list_tools`` 并缓存工具目录。

    - ``agent_servers`` 为 **None** → 旧口径（``AG_MCP_ENABLED`` + ``AG_MCP_SERVERS_JSON``）；
    - ``agent_servers`` 非空 → per-agent 配置（Java 已解密 env/headers，trusted 路径）；
    - ``agent_servers == []`` → 该 Agent 明确无 MCP：清空目录，防止跨 Agent 工具泄漏；
    - 连接失败只 WARN：任务照常继续（只是没有对应 MCP 工具）。
    """

    global _CATALOG_KEY, _EMPTY_WARNED

    servers_ref = list(agent_servers) if agent_servers is not None else None
    explicit_empty = servers_ref is not None and len(servers_ref) == 0
    if explicit_empty:
        await _clear_catalog()
        return []

    if servers_ref is not None:
        servers = parse_server_refs(servers_ref)
        if not servers:
            logger.warning("agent_config.mcp_servers 无可用配置：本次任务不注入 MCP 工具")
            await _clear_catalog()
            return []
    else:
        cfg = settings_obj if settings_obj is not None else _settings()
        if not bool(getattr(cfg, "ag_mcp_enabled", False)):
            return []
        raw = str(getattr(cfg, "ag_mcp_servers_json", "") or "")
        servers = parse_mcp_servers(raw)
        if not servers:
            if not _EMPTY_WARNED:
                _EMPTY_WARNED = True
                logger.warning(
                    "AG_MCP_ENABLED=true 但 AG_MCP_SERVERS_JSON 为空/不可解析："
                    "MCP 不启用（不空转、无工具注入）"
                )
            return []

    key = (True, _servers_fingerprint(servers))
    async with _lock_for_loop():
        _drop_stale_clients()
        if _CATALOG_KEY != key:
            # 配置变化：先断开旧连接（不能复用不同 server 集合的工具目录）。
            await close_mcp_clients()
            _reset_catalog()
            _CATALOG_KEY = key
        missing = [server for server in servers if server.name not in _STATE.clients]
        if missing:
            # 首次加载 / 上次全部连接失败 / 任务结束已关闭 / server 断开 → 重连缺失项。
            await _connect_servers(missing)
        known = {spec.code for spec in _REGISTRY_SPECS}
        for meta in _CATALOG.values():
            if meta.name not in known:
                _REGISTRY_SPECS.append(to_registry_spec(meta))
        if _REGISTRY_SPECS:
            register_verification_modes(_CATALOG.values())
    return list(_CATALOG.values())


async def test_mcp_server(
    payload: Any, *, timeout: Optional[float] = None
) -> dict[str, Any]:
    """连接测试（Java「测试连接」按钮）：建连 + 拉取工具目录，**不注册任何工具**。

    返回 ``{"ok": bool, "tools": [命名空间名], "error": str|None}``；
    任何失败都归一化为 ``ok=False``（不向 Java 抛 5xx），错误文本截断且不含凭据。
    """

    data = payload.model_dump() if hasattr(payload, "model_dump") else payload
    if not isinstance(data, Mapping):
        return {"ok": False, "tools": [], "error": "请求体必须是对象"}
    raw_name = data.get("name")
    name = raw_name if isinstance(raw_name, str) else str(raw_name or "")
    args_raw = data.get("args") or ()
    if not isinstance(args_raw, (list, tuple)) or not all(
        isinstance(arg, str) for arg in args_raw
    ):
        return {"ok": False, "tools": [], "error": "args 必须是字符串数组"}

    try:
        server = McpRuntimeServer(
            name=name,
            transport=str(data.get("transport") or "stdio"),
            command=data.get("command") if isinstance(data.get("command"), str) else None,
            args=tuple(args_raw),
            env=_trusted_secret_map(name, data.get("env"), label="env"),
            url=data.get("url") if isinstance(data.get("url"), str) else None,
            headers=_trusted_secret_map(name, data.get("headers"), label="headers"),
        )
        client = McpClient(server.to_client_config())
    except McpValidationError as exc:
        return {"ok": False, "tools": [], "error": f"配置非法：{str(exc)[:200]}"}

    effective_timeout = float(timeout if timeout is not None else DEFAULT_CALL_TIMEOUT * 2)
    try:
        await asyncio.wait_for(client.connect(), timeout=effective_timeout)
        tools = [tool.namespaced_name for tool in client.tools]
        return {"ok": True, "tools": tools, "error": None}
    except asyncio.TimeoutError:
        return {"ok": False, "tools": [], "error": f"连接超时（{effective_timeout:.0f}s）"}
    except Exception as exc:  # noqa: BLE001 - 测试失败必须归一化为 ok=False
        return {
            "ok": False,
            "tools": [],
            "error": f"{type(exc).__name__}: {str(exc)[:_MAX_ERROR_CHARS]}",
        }
    finally:
        try:
            await client.close()
        except Exception:  # noqa: BLE001
            pass


def _join_content(payload: Any) -> str:
    parts: list[str] = []
    for item in getattr(payload, "content", ()) or ():
        if isinstance(item, Mapping):
            text = item.get("text")
            if isinstance(text, str):
                parts.append(text)
            elif item.get("type") == "resource":
                parts.append("[resource]")
            elif item.get("type") == "image":
                parts.append("[image]")
    return "\n".join(parts)


async def call_mcp_tool(
    name: str,
    arguments: Optional[Mapping[str, Any]] = None,
    *,
    timeout: Optional[float] = None,
) -> ToolResult:
    """调用 MCP 工具并归一化为 ``ToolResult``（不抛业务异常）。

    - 未连接/命名非法/传输错误/服务器 isError/超时 → ``ok=False``（任务可继续，
      写后校验再把「非只读」判为 unverified）；
    - ``asyncio.CancelledError`` **原样上抛**（吞掉会让任务无法中止），
      但先把该 server 的 client 关闭，避免复用半死连接。
    """

    started = time.perf_counter()
    try:
        server, tool_name = split_namespaced_tool(name)
    except McpValidationError:
        return ToolResult(
            tool=str(name),
            ok=False,
            message="不是 MCP 命名空间工具名（期望 mcp__server__tool）",
            elapsed_ms=0,
        )

    client = _STATE.clients.get(server)
    if client is None or client.closed or not client.connected:
        return ToolResult(
            tool=name,
            ok=False,
            message=f"MCP server {server} 未连接（工具未加载或连接已断开）",
            elapsed_ms=int((time.perf_counter() - started) * 1000),
        )

    effective_timeout = float(timeout if timeout is not None else DEFAULT_CALL_TIMEOUT)
    try:
        payload = await asyncio.wait_for(
            client.call_tool(tool_name, dict(arguments or {})),
            timeout=effective_timeout,
        )
    except asyncio.TimeoutError:
        await _close_one(server)
        return ToolResult(
            tool=name,
            ok=False,
            message=f"MCP 工具 {name} 调用超时（{effective_timeout:.1f}s），连接已关闭",
            elapsed_ms=int((time.perf_counter() - started) * 1000),
        )
    except asyncio.CancelledError:
        await _close_one(server)
        raise
    except McpClientError as exc:
        # 传输/协议/工具级错误：连接可能已断，关闭后走「未连接」快速失败。
        await _close_one(server)
        return ToolResult(
            tool=name,
            ok=False,
            message=f"MCP 工具 {name} 调用失败：{str(exc)[:_MAX_ERROR_CHARS]}",
            elapsed_ms=int((time.perf_counter() - started) * 1000),
        )
    except Exception as exc:  # noqa: BLE001 - 任何异常都不得拖垮工具循环
        return ToolResult(
            tool=name,
            ok=False,
            message=f"MCP 工具 {name} 调用异常：{type(exc).__name__}",
            elapsed_ms=int((time.perf_counter() - started) * 1000),
        )

    elapsed_ms = int((time.perf_counter() - started) * 1000)
    text = _join_content(payload)
    if not text:
        try:
            text = json.dumps(
                payload.structured_content if payload.structured_content is not None else {},
                ensure_ascii=False,
                default=str,
            )
        except (TypeError, ValueError):
            text = ""
    truncated = len(text) > MAX_MESSAGE_CHARS
    message = text[:MAX_MESSAGE_CHARS] if truncated else text
    if payload.is_error:
        return ToolResult(
            tool=name,
            ok=False,
            data={
                "server": server,
                "tool": tool_name,
                "content": [dict(item) for item in payload.content],
                "structured_content": payload.structured_content,
                "is_error": True,
            },
            message=message or "MCP 工具返回 isError=true",
            truncated=truncated,
            elapsed_ms=elapsed_ms,
        )
    return ToolResult(
        tool=name,
        ok=True,
        data={
            "server": server,
            "tool": tool_name,
            "content": [dict(item) for item in payload.content],
            "structured_content": payload.structured_content,
            "is_error": False,
        },
        message=message or "MCP 工具已执行",
        truncated=truncated,
        elapsed_ms=elapsed_ms,
    )


async def _close_one(server: str) -> None:
    client = _STATE.clients.pop(server, None)
    if client is None:
        return
    try:
        await client.close()
    except Exception as exc:  # noqa: BLE001
        logger.warning("MCP client 关闭失败：server=%s error=%s", server, type(exc).__name__)


@atexit.register
def _close_at_exit() -> None:
    """进程退出兜底：子进程只 terminate（事件循环可能已关闭，不 await）。"""

    _terminate_clients_sync(_STATE.clients.values())


__all__ = [
    "DEFAULT_CALL_TIMEOUT",
    "McpRuntimeServer",
    "McpToolSpec",
    "call_mcp_tool",
    "cached_tool_specs",
    "cached_tools",
    "close_mcp_clients",
    "connected_servers",
    "load_mcp_tools",
    "parse_mcp_servers",
    "parse_server_refs",
    "register_verification_modes",
    "reset_mcp_runtime",
    "test_mcp_server",
    "to_registry_spec",
]