"""AG-5 最小 MCP Client：stdio 全链路、错误/超时/取消/关闭、命名空间与配置校验。

测试只启动本仓库的假 stdio server（``tests/ag_fake_mcp_server.py``），不联网。
异步用例沿用仓库约定：同步 test 内 ``asyncio.run``（本环境未安装 pytest-asyncio）。
"""

from __future__ import annotations

import asyncio
import sys
from pathlib import Path
from typing import Any

import psutil
import pytest

from app.mcp import (
    McpCallResult,
    McpClient,
    McpServerConfig,
    McpTimeoutError,
    McpTool,
    McpToolCatalog,
    McpToolError,
    McpTransportError,
    McpValidationError,
    namespace_tool,
    split_namespaced_tool,
)

FAKE_SERVER = Path(__file__).resolve().with_name("ag_fake_mcp_server.py")


def _stdio_config(**overrides: Any) -> McpServerConfig:
    kwargs: dict[str, Any] = {
        "name": "fake",
        "transport": "stdio",
        "command": sys.executable,
        "args": (str(FAKE_SERVER),),
        "timeout": 5.0,
    }
    kwargs.update(overrides)
    return McpServerConfig(**kwargs)


def run(coro: Any) -> Any:
    return asyncio.run(coro)


async def _wait_for(predicate: Any, *, timeout: float = 3.0, interval: float = 0.05) -> Any:
    loop = asyncio.get_running_loop()
    deadline = loop.time() + timeout
    while loop.time() < deadline:
        value = predicate()
        if asyncio.iscoroutine(value):
            value = await value
        if value:
            return value
        await asyncio.sleep(interval)
    raise AssertionError("等待条件超时")


async def _cancelled_ids(client: McpClient) -> list[Any]:
    state = await client.call_tool("debug_state")
    return state.structured_content["cancelled"]


# ---------------------------------------------------------------------------
# V-1 stdio 全链路 + 分页 + 关闭无孤儿
# ---------------------------------------------------------------------------
def test_stdio_full_flow_pagination_and_no_orphan() -> None:
    async def scenario() -> None:
        client = McpClient(_stdio_config())
        try:
            await client.connect()
            assert client.connected is True
            # 假 server 固定回退到 2024-11-05：客户端必须以服务器返回值为准
            assert client.protocol_version == "2024-11-05"
            assert client.protocol_version_supported is True
            assert client.server_info == {"name": "fake-mcp", "version": "0.0.1"}
            # 假 server 共 9 个工具、每页 2 个 → 必须靠 nextCursor 翻满 5 页
            assert [tool.name for tool in client.tools] == [
                "echo",
                "add",
                "slow",
                "boom",
                "crash",
                "is_error",
                "stderr_noise",
                "debug_state",
                "env_keys",
            ]
            echo_tool = client.tools[0]
            assert echo_tool.namespaced_name == "mcp__fake__echo"
            assert echo_tool.to_llm_schema()["function"]["name"] == "mcp__fake__echo"
            assert echo_tool.to_llm_schema()["function"]["parameters"] == {
                "type": "object",
                "additionalProperties": True,
            }

            result = await client.call_tool("echo", {"text": "你好"})
            assert isinstance(result, McpCallResult)
            assert result.is_error is False
            assert result.structured_content == {"echo": {"text": "你好"}}
            assert result.content[0]["text"] == '{"text": "你好"}'

            namespaced = await client.call_tool("mcp__fake__debug_state")
            assert namespaced.structured_content["initialized"] is True
            assert namespaced.structured_content["initialized_notification"] is True

            process = client.transport.process  # type: ignore[attr-defined]
            pid = process.pid
            await client.close()
            assert process.returncode is not None
            await _wait_for(lambda: not psutil.pid_exists(pid))
            assert client.closed is True
            await client.close()  # 幂等
        finally:
            await client.close()

    run(scenario())


def test_stdio_context_manager_closes() -> None:
    async def scenario() -> None:
        client = McpClient(_stdio_config())
        async with client:
            assert client.connected is True
        assert client.closed is True
        assert client.transport.is_closed is True  # type: ignore[attr-defined]

    run(scenario())


# ---------------------------------------------------------------------------
# 错误映射 / isError / 参数与命名校验
# ---------------------------------------------------------------------------
def test_stdio_rpc_error_maps_to_tool_error() -> None:
    async def scenario() -> None:
        client = McpClient(_stdio_config())
        try:
            await client.connect(preload_tools=False)
            with pytest.raises(McpToolError) as excinfo:
                await client.call_tool("boom", {})
            assert excinfo.value.rpc_error.code == -32000
            assert "boom" in str(excinfo.value)
            assert excinfo.value.tool == "boom"
        finally:
            await client.close()

    run(scenario())


def test_stdio_tool_level_is_error_is_a_result() -> None:
    async def scenario() -> None:
        client = McpClient(_stdio_config())
        try:
            await client.connect(preload_tools=False)
            result = await client.call_tool("is_error", {})
            assert result.is_error is True
            assert result.structured_content == {"ok": False}
            assert result.content[0]["text"] == "tool level failure"
        finally:
            await client.close()

    run(scenario())


def test_stdio_rejects_bad_arguments_and_tool_names() -> None:
    async def scenario() -> None:
        client = McpClient(_stdio_config())
        try:
            await client.connect(preload_tools=False)
            with pytest.raises((McpValidationError, ValueError)):
                await client.call_tool("echo", ["not", "a", "dict"])  # type: ignore[arg-type]
            with pytest.raises(McpValidationError):
                await client.call_tool("mcp__other__echo")
            with pytest.raises(McpValidationError):
                await client.call_tool("bad name!")
            with pytest.raises(McpValidationError):
                await client.call_tool("")
        finally:
            await client.close()

    run(scenario())


# ---------------------------------------------------------------------------
# V-3 超时 / 取消 / 进程退出 / 关闭
# ---------------------------------------------------------------------------
def test_stdio_timeout_sends_cancelled_and_transport_stays_usable() -> None:
    async def scenario() -> None:
        client = McpClient(_stdio_config(timeout=0.5))
        try:
            await client.connect(preload_tools=False)
            with pytest.raises(McpTimeoutError) as excinfo:
                await client.call_tool("slow", {"seconds": 3})
            assert excinfo.value.method == "tools/call"

            cancelled = await _wait_for(lambda: _cancelled_ids(client))
            assert len(cancelled) == 1
            assert isinstance(cancelled[0], int)

            echo = await client.call_tool("echo", {"after": "timeout"})
            assert echo.structured_content == {"echo": {"after": "timeout"}}
        finally:
            await client.close()

    run(scenario())


def test_stdio_caller_cancellation_sends_cancelled() -> None:
    async def scenario() -> None:
        client = McpClient(_stdio_config(timeout=10.0))
        try:
            await client.connect(preload_tools=False)
            task = asyncio.create_task(client.call_tool("slow", {"seconds": 5}))
            await asyncio.sleep(0.3)
            task.cancel()
            with pytest.raises(asyncio.CancelledError):
                await task

            cancelled = await _wait_for(lambda: _cancelled_ids(client))
            assert len(cancelled) == 1
            echo = await client.call_tool("echo", {"still": "alive"})
            assert echo.structured_content == {"echo": {"still": "alive"}}
        finally:
            await client.close()

    run(scenario())


def test_stdio_process_exit_fails_pending_and_future_requests() -> None:
    async def scenario() -> None:
        client = McpClient(_stdio_config())
        try:
            await client.connect(preload_tools=False)
            with pytest.raises(McpTransportError):
                await client.call_tool("crash", {})
            with pytest.raises(McpTransportError):
                await client.call_tool("echo", {"after": "crash"})
            assert client.transport.process is not None  # type: ignore[attr-defined]
            assert client.transport.process.returncode is not None  # type: ignore[attr-defined]
        finally:
            await client.close()

    run(scenario())


def test_stdio_close_fails_pending_request_and_is_idempotent() -> None:
    async def scenario() -> None:
        client = McpClient(_stdio_config(timeout=10.0))
        await client.connect(preload_tools=False)
        task = asyncio.create_task(client.call_tool("slow", {"seconds": 5}))
        await asyncio.sleep(0.3)
        await client.close()
        with pytest.raises(McpTransportError):
            await task
        await client.close()
        assert client.transport.process.returncode is not None  # type: ignore[attr-defined]

    run(scenario())


def test_stdio_requires_connect_and_rejects_use_after_close() -> None:
    async def scenario() -> None:
        client = McpClient(_stdio_config())
        with pytest.raises(McpTransportError):
            await client.call_tool("echo", {})
        with pytest.raises(McpTransportError):
            await client.list_tools()
        await client.close()
        with pytest.raises(McpTransportError):
            await client.connect()

    run(scenario())


def test_stdio_spawn_failure_is_transport_error() -> None:
    async def scenario() -> None:
        client = McpClient(
            _stdio_config(command=str(FAKE_SERVER.with_name("no-such-mcp-binary")))
        )
        try:
            with pytest.raises(McpTransportError):
                await client.connect()
        finally:
            await client.close()

    run(scenario())


# ---------------------------------------------------------------------------
# stderr 隔离 / 白名单环境
# ---------------------------------------------------------------------------
def test_stdio_stdout_noise_tolerated_and_stderr_drained() -> None:
    async def scenario() -> None:
        client = McpClient(_stdio_config(env={"FAKE_MCP_STDOUT_NOISE": "1"}))
        transport = client.transport
        try:
            await client.connect(preload_tools=False)
            assert transport.stdout_diagnostics >= 1  # type: ignore[attr-defined]

            noise = await client.call_tool("stderr_noise", {})
            assert noise.content[0]["text"] == "noise-written"
            await _wait_for(lambda: "stderr noise" in transport.stderr_tail)  # type: ignore[attr-defined]

            echo = await client.call_tool("echo", {"protocol": "intact"})
            assert echo.structured_content == {"echo": {"protocol": "intact"}}
        finally:
            await client.close()

    run(scenario())


def test_stdio_child_env_uses_whitelist_not_parent_secrets(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("AG5_PARENT_SECRET", "super-secret-value")

    async def scenario() -> None:
        client = McpClient(_stdio_config(env={"FAKE_MCP_EXTRA_FLAG": "1"}))
        try:
            await client.connect(preload_tools=False)
            result = await client.call_tool("env_keys", {})
            keys = result.structured_content["keys"]
            assert "FAKE_MCP_EXTRA_FLAG" in keys
            assert "AG5_PARENT_SECRET" not in keys
        finally:
            await client.close()

    run(scenario())


# ---------------------------------------------------------------------------
# V-4 命名空间 / 目录冲突 / 配置校验
# ---------------------------------------------------------------------------
def test_namespace_helpers() -> None:
    assert namespace_tool("fake", "echo") == "mcp__fake__echo"
    assert split_namespaced_tool("mcp__fake__echo") == ("fake", "echo")
    assert split_namespaced_tool("mcp__fake__a__b") == ("fake", "a__b")
    with pytest.raises(McpValidationError):
        namespace_tool("bad name", "echo")
    with pytest.raises(McpValidationError):
        namespace_tool("fake", "echo.text")
    with pytest.raises(McpValidationError):
        namespace_tool("s" * 60, "t" * 10)
    with pytest.raises(McpValidationError):
        split_namespaced_tool("echo")
    with pytest.raises(McpValidationError):
        split_namespaced_tool("mcp____echo")


def test_tool_catalog_conflicts() -> None:
    def tool(server: str, name: str = "echo") -> McpTool:
        return McpTool(server=server, name=name, description="", input_schema={})

    catalog = McpToolCatalog()
    catalog.register_server("alpha", [tool("alpha"), tool("alpha", "add")])
    catalog.register_server("beta", [tool("beta")])
    assert catalog.namespaced_names == ("mcp__alpha__echo", "mcp__alpha__add", "mcp__beta__echo")
    assert len(catalog) == 3
    assert catalog.get("mcp__beta__echo").server == "beta"
    assert "mcp__alpha__echo" in catalog
    assert [item.name for item in catalog] == ["echo", "add", "echo"]

    with pytest.raises(McpValidationError):
        catalog.register_server("alpha", [])
    with pytest.raises(McpValidationError):
        catalog.register_server("gamma", [tool("alpha")])
    with pytest.raises(McpValidationError):
        McpToolCatalog().register_server("delta", [tool("delta"), tool("delta")])


@pytest.mark.parametrize(
    "overrides",
    [
        {"name": "bad name"},
        {"name": "x", "transport": "stdio", "command": None},
        {"name": "x", "transport": "stdio", "command": "py", "url": "http://mcp.test"},
        {"name": "x", "transport": "http"},
        {"name": "x", "transport": "http", "url": "ftp://mcp.test"},
        {"name": "x", "transport": "sse", "command": "py"},
        {"name": "x", "transport": "stdio", "command": "py", "timeout": 0},
        {"name": "x", "transport": "stdio", "command": "py", "max_tool_pages": 0},
    ],
)
def test_server_config_rejects_invalid_combinations(overrides: dict[str, Any]) -> None:
    with pytest.raises(McpValidationError):
        McpServerConfig(**overrides)


def test_server_config_accepts_valid_stdio_and_http() -> None:
    stdio = McpServerConfig(name="local-1", command="py", args=["server.py"])
    assert stdio.args == ("server.py",)
    http = McpServerConfig(name="remote_1", transport="http", url="https://mcp.example/rpc")
    assert http.url == "https://mcp.example/rpc"