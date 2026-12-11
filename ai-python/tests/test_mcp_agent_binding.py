"""2026-12-11 per-agent MCP 配置测试（Java 下发 trusted env/headers）。

覆盖：
1) ``parse_server_refs``：字面量 env/headers 原样接受，非法项只跳过；
2) ``load_mcp_tools(agent_servers=...)``：不受 ``AG_MCP_ENABLED`` 影响；
3) ``agent_servers=[]``：清空上一次的工具目录（防跨 Agent 泄漏）；
4) trusted env 真正注入子进程（fake server 的 ``env_keys`` 工具）；
5) ``test_mcp_server``：成功回 ok+tools，非法配置回 ok=false。

异步用例沿用仓库约定：同步 test 内 ``asyncio.run``。
"""

from __future__ import annotations

import asyncio
import sys
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest

AI_PYTHON_DIR = Path(__file__).resolve().parents[1]
if str(AI_PYTHON_DIR) not in sys.path:
    sys.path.insert(0, str(AI_PYTHON_DIR))

from app.core.config import settings  # noqa: E402
from app.mcp import runtime as mcp_runtime  # noqa: E402
from app.schemas.internal import AgentConfig, McpServerRef  # noqa: E402
from app.tools import registry as tool_registry  # noqa: E402

FAKE_SERVER = Path(__file__).resolve().with_name("ag_fake_mcp_server.py")


def _ref(**overrides: Any) -> dict[str, Any]:
    item: dict[str, Any] = {
        "name": "fake",
        "transport": "stdio",
        "command": sys.executable,
        "args": [str(FAKE_SERVER)],
    }
    item.update(overrides)
    return item


def _settings(*, enabled: bool = False) -> Any:
    return SimpleNamespace(ag_mcp_enabled=enabled, ag_mcp_servers_json="")


@pytest.fixture(autouse=True)
def _isolate_mcp_state(monkeypatch: pytest.MonkeyPatch) -> Any:
    monkeypatch.setattr(settings, "ag_mcp_enabled", False)
    monkeypatch.setattr(settings, "ag_mcp_servers_json", "")
    monkeypatch.setattr(tool_registry, "_registry", None)
    mcp_runtime.reset_mcp_runtime()
    yield
    mcp_runtime.reset_mcp_runtime()


def test_parse_server_refs_accepts_literal_secrets() -> None:
    servers = mcp_runtime.parse_server_refs(
        [
            _ref(env={"GITEE_TOKEN": "literal-token", "EMPTY": ""}),
            {
                "name": "remote",
                "transport": "http",
                "url": "https://example.com/mcp",
                "headers": {"X-Api-Key": "header-secret"},
            },
        ]
    )
    assert {server.name for server in servers} == {"fake", "remote"}
    fake = next(server for server in servers if server.name == "fake")
    assert fake.env == {"GITEE_TOKEN": "literal-token"}
    remote = next(server for server in servers if server.name == "remote")
    assert remote.headers == {"X-Api-Key": "header-secret"}
    # repr 不得泄露凭据（防误打印）。
    assert "literal-token" not in repr(fake)
    assert "header-secret" not in repr(remote)


def test_parse_server_refs_skips_invalid() -> None:
    servers = mcp_runtime.parse_server_refs(
        [
            _ref(name="bad name"),
            _ref(name="ok"),
            _ref(name="ok", command="/another"),  # 重名保留前者
        ]
    )
    assert [server.name for server in servers] == ["ok"]


def test_agent_config_accepts_mcp_servers() -> None:
    config = AgentConfig(
        id=1,
        name="测试Agent",
        mcp_servers=[McpServerRef(name="fake", env={"TOKEN": "secret"})],
    )
    assert config.mcp_servers is not None
    assert config.mcp_servers[0].env == {"TOKEN": "secret"}
    assert "secret" not in repr(config.mcp_servers[0])


def test_load_mcp_tools_per_agent_ignores_global_flag() -> None:
    async def scenario() -> list[Any]:
        return await mcp_runtime.load_mcp_tools(
            _settings(enabled=False), agent_servers=[_ref()]
        )

    specs = asyncio.run(scenario())
    names = {spec.name for spec in specs}
    assert "mcp__fake__echo" in names
    assert mcp_runtime.connected_servers() == ("fake",)


def test_empty_agent_servers_clears_previous_catalog() -> None:
    async def scenario() -> None:
        await mcp_runtime.load_mcp_tools(_settings(), agent_servers=[_ref()])
        assert mcp_runtime.cached_tools()
        await mcp_runtime.load_mcp_tools(_settings(), agent_servers=[])
        assert mcp_runtime.cached_tools() == []
        assert mcp_runtime.connected_servers() == ()

    asyncio.run(scenario())


def test_trusted_env_reaches_child_process() -> None:
    async def scenario() -> Any:
        await mcp_runtime.load_mcp_tools(
            _settings(), agent_servers=[_ref(env={"VERBOT_TEST_TOKEN": "abc123"})]
        )
        return await mcp_runtime.call_mcp_tool("mcp__fake__env_keys", {})

    result = asyncio.run(scenario())
    assert result.ok is True
    keys = result.data["structured_content"]["keys"]
    assert "VERBOT_TEST_TOKEN" in keys


def test_test_mcp_server_ok_returns_namespaced_tools() -> None:
    data = asyncio.run(mcp_runtime.test_mcp_server(_ref()))
    assert data["ok"] is True
    assert "mcp__fake__echo" in data["tools"]
    assert data["error"] is None


def test_test_mcp_server_invalid_config_returns_error() -> None:
    data = asyncio.run(mcp_runtime.test_mcp_server(_ref(name="bad name")))
    assert data["ok"] is False
    assert data["error"]
