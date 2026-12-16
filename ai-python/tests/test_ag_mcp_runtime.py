"""WB-2b AG-5 运行时接入测试：flag 开关、fake stdio server 全链路、只读注解、冲突。

覆盖卡内五类验收：
1) ``ag_mcp_enabled=false`` → 工具目录/选择结果与既有行为零变化（V-2）；
2) flag=true + fake server → tools/list 合并、命名空间、call、关闭（V-3）；
3) server 断开 → 工具失败不崩，任务可继续/可失败收口（V-3/V-4）；
4) ``readOnlyHint=true`` → 跳过写后校验；非只读 → ``unverified`` 阻断完成闸（V-4）；
5) 同名冲突 → 内置优先且告警。

异步用例沿用仓库约定：同步 test 内 ``asyncio.run``（本环境未安装 pytest-asyncio）。
单个用例的 MCP client 必须在**同一事件循环**内创建/调用/关闭，故全部包在一个
``async def scenario()`` 中；跨用例由 ``reset_mcp_runtime`` 收尸并清空目录。
"""

from __future__ import annotations

import asyncio
import json
import logging
import sys
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest

AI_PYTHON_DIR = Path(__file__).resolve().parents[1]
if str(AI_PYTHON_DIR) not in sys.path:
    sys.path.insert(0, str(AI_PYTHON_DIR))

from app.core import orchestrator as orch  # noqa: E402
from app.core import verify_policies  # noqa: E402
from app.core.config import settings  # noqa: E402
from app.core.verify import decide_completion  # noqa: E402
from app.mcp import runtime as mcp_runtime  # noqa: E402
from app.safety.permission_policy import (  # noqa: E402
    Effect,
    Mode,
    PermissionPolicy,
    PermissionRequest,
    decide,
)
from app.schemas.internal import AgentConfig, ToolRef  # noqa: E402
from app.tools import registry as tool_registry  # noqa: E402
from app.tools.registry import (  # noqa: E402
    ToolRegistry,
    ToolSpec,
    _builtin_tools,
    get_tool_registry,
)

FAKE_SERVER = Path(__file__).resolve().with_name("ag_fake_mcp_server.py")

EXPECTED_TOOLS = (
    "echo",
    "add",
    "slow",
    "boom",
    "crash",
    "is_error",
    "stderr_noise",
    "debug_state",
    "env_keys",
)
MCP_CODES = {f"mcp__fake__{name}" for name in EXPECTED_TOOLS}


def run(coro: Any) -> Any:
    return asyncio.run(coro)


def _server_config(**overrides: Any) -> dict[str, Any]:
    item: dict[str, Any] = {
        "name": "fake",
        "transport": "stdio",
        "command": sys.executable,
        "args": [str(FAKE_SERVER)],
    }
    item.update(overrides)
    return item


def _settings(*servers: dict[str, Any], enabled: bool = True) -> Any:
    return SimpleNamespace(
        ag_mcp_enabled=enabled,
        ag_mcp_servers_json=json.dumps(list(servers)),
    )


def _agent_config() -> AgentConfig:
    return AgentConfig(
        id=1,
        name="测试Agent",
        system_prompt="你是一个助手。",
        max_turns=5,
        temperature=0.2,
        tools=[ToolRef(id=1, tool_code="file_search", name="文件搜索")],
    )


@pytest.fixture(autouse=True)
def _isolate_mcp_state(monkeypatch: pytest.MonkeyPatch) -> Any:
    """每个用例独立：flag 默认关、registry 单例重建、MCP 连接/目录清零。"""

    monkeypatch.setattr(settings, "ag_mcp_enabled", False)
    monkeypatch.setattr(settings, "ag_mcp_servers_json", "")
    monkeypatch.setattr(tool_registry, "_registry", None)
    mcp_runtime.reset_mcp_runtime()
    yield
    mcp_runtime.reset_mcp_runtime()


# ---------------------------------------------------------------------------
# 1) flag=false：工具目录与选择结果零变化（V-2）
# ---------------------------------------------------------------------------
def test_flag_off_catalog_and_selection_unchanged() -> None:
    baseline = [spec.code for spec in _builtin_tools()]
    assert baseline
    assert not any(code.startswith("mcp__") for code in baseline)

    loaded = run(mcp_runtime.load_mcp_tools(_settings(_server_config(), enabled=False)))
    assert loaded == []
    assert mcp_runtime.cached_tool_specs() == []
    assert mcp_runtime.connected_servers() == ()

    # 未连接、未改目录：内置清单逐字一致
    assert [spec.code for spec in _builtin_tools()] == baseline
    registry = get_tool_registry()
    assert [spec.code for spec in registry.list_all()] == baseline
    assert not [code for code in verify_policies.TOOL_MODES if code.startswith("mcp__")]


def test_flag_on_without_servers_does_not_idle() -> None:
    """flag=true 但无 server 配置 → 不连接、无工具注入（不空转）。"""

    baseline = [spec.code for spec in _builtin_tools()]
    loaded = run(mcp_runtime.load_mcp_tools(_settings()))
    assert loaded == []
    assert mcp_runtime.cached_tool_specs() == []
    assert mcp_runtime.connected_servers() == ()
    assert [spec.code for spec in _builtin_tools()] == baseline


# ---------------------------------------------------------------------------
# 2) flag=true + fake stdio server：list/call/命名空间/关闭（V-3）
# ---------------------------------------------------------------------------
def test_flag_on_lists_calls_namespaces_and_close_keeps_catalog() -> None:
    async def scenario() -> None:
        specs = await mcp_runtime.load_mcp_tools(_settings(_server_config()))
        assert [spec.name for spec in specs] == [f"mcp__fake__{name}" for name in EXPECTED_TOOLS]
        assert {spec.display_name for spec in specs} == {f"fake.{name}" for name in EXPECTED_TOOLS}
        assert mcp_runtime.connected_servers() == ("fake",)

        registry = get_tool_registry()
        added = registry.merge_external_tools(mcp_runtime.cached_tool_specs())
        assert {spec.code for spec in added} == MCP_CODES

        tool = registry.get("mcp__fake__add")
        assert tool is not None and tool.category == "mcp"
        # handler 注入的通用上下文参数不进入 MCP arguments
        result = await tool.handler(a=2, b=3, workspace_path="ws", agent_id=1)
        assert result.ok is True
        assert result.message == "5"

        # LLM schema 透传 MCP inputSchema（必填/属性不被内置元数据表裁剪）
        schema = orch._build_tool_schemas([tool])[0]["function"]
        assert schema["name"] == "mcp__fake__add"
        assert schema["parameters"]["required"] == ["a", "b"]
        assert schema["parameters"]["properties"]["a"]["type"] == "number"

        # 任务结束关闭 client：只断开连接，不删工具目录/不撤注册
        await mcp_runtime.close_mcp_clients()
        assert mcp_runtime.connected_servers() == ()
        assert len(mcp_runtime.cached_tool_specs()) == len(EXPECTED_TOOLS)
        assert registry.get("mcp__fake__add") is tool
        failed = await mcp_runtime.call_mcp_tool("mcp__fake__echo", {"x": 1})
        assert failed.ok is False
        assert "未连接" in failed.message

        # 下一轮任务按需重连，目录不重复追加
        reloaded = await mcp_runtime.load_mcp_tools(_settings(_server_config()))
        assert len(reloaded) == len(EXPECTED_TOOLS)
        assert mcp_runtime.connected_servers() == ("fake",)
        again = await mcp_runtime.call_mcp_tool("mcp__fake__echo", {"x": 1})
        assert again.ok is True
        assert json.loads(again.message) == {"x": 1}

        # 循环内显式关闭：Windows proactor 的管道必须在事件循环存活时释放
        await mcp_runtime.close_mcp_clients()

    run(scenario())


# ---------------------------------------------------------------------------
# 3) server 断开：不崩、可继续、失败可按 AG-1/AG-7 闸收口（V-3/V-4）
# ---------------------------------------------------------------------------
def test_server_disconnect_fails_closed_and_task_can_continue() -> None:
    async def scenario() -> None:
        await mcp_runtime.load_mcp_tools(_settings(_server_config()))
        crashed = await mcp_runtime.call_mcp_tool("mcp__fake__crash")
        assert crashed.ok is False

        # 连接已关闭 → 后续调用快速失败（不抛异常、不拖垮工具循环）
        after = await mcp_runtime.call_mcp_tool("mcp__fake__echo", {"x": 1})
        assert after.ok is False
        assert "未连接" in after.message
        assert mcp_runtime.connected_servers() == ()

        # 可失败收口：非只读 MCP 工具无注册探针 → unverified，完成闸不得 done
        verification = await verify_policies.verify_tool_result_async(
            "mcp__fake__add", False, crashed.message, None, {}
        )
        assert verification is not None
        assert verification.status == "unverified"
        assert verification.blocks_completion is True
        assert decide_completion([verification]).completed is False

        # 被拒绝/跳过的调用 → blocked（副作用确定未发生，不阻断完成，与 P1-4 口径一致）
        blocked = verify_policies.verification_for_blocked_tool("mcp__fake__add", "server 断开")
        assert blocked is not None
        assert blocked.status == "blocked"
        assert decide_completion([blocked]).completed is True

        # 可继续：重连后目录仍在、工具恢复可用
        reloaded = await mcp_runtime.load_mcp_tools(_settings(_server_config()))
        assert len(reloaded) == len(EXPECTED_TOOLS)
        assert mcp_runtime.connected_servers() == ("fake",)
        assert (await mcp_runtime.call_mcp_tool("mcp__fake__echo", {"ok": True})).ok is True
        await mcp_runtime.close_mcp_clients()

    run(scenario())


# ---------------------------------------------------------------------------
# 4) readOnlyHint：只读跳过写后校验，非只读 unverified 阻断（V-4）
# ---------------------------------------------------------------------------
def test_read_only_hint_skips_verification_and_non_readonly_blocks(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("FAKE_MCP_ANNOTATIONS", "1")
    server = _server_config(env={"FAKE_MCP_ANNOTATIONS": "FAKE_MCP_ANNOTATIONS"})

    async def scenario() -> None:
        specs = await mcp_runtime.load_mcp_tools(_settings(server))
        by_name = {spec.name: spec for spec in specs}
        assert {name for name, spec in by_name.items() if spec.read_only} == {
            "mcp__fake__echo",
            "mcp__fake__debug_state",
            "mcp__fake__env_keys",
        }
        assert by_name["mcp__fake__add"].read_only is False

        # 验证模式与 AG-7 blocked-tool 闸口径一致
        assert verify_policies.TOOL_MODES["mcp__fake__echo"] == "read_only"
        assert verify_policies.TOOL_MODES["mcp__fake__add"] == "external"

        # 只读：成功调用跳过写后校验
        assert (
            await verify_policies.verify_tool_result_async(
                "mcp__fake__echo", True, "ok", {"content": []}, {}
            )
            is None
        )

        # 非只读：成功调用同样 unverified → 完成闸阻断
        verification = await verify_policies.verify_tool_result_async(
            "mcp__fake__add", True, "5", None, {}
        )
        assert verification is not None
        assert verification.status == "unverified"
        assert verification.blocks_completion is True
        assert decide_completion([verification]).completed is False

        # 被拒绝：非只读 → blocked（不阻断完成）；只读 → 不产生校验
        blocked = verify_policies.verification_for_blocked_tool("mcp__fake__add", "user denied")
        assert blocked is not None and blocked.status == "blocked" and not blocked.blocks_completion
        assert verify_policies.verification_for_blocked_tool("mcp__fake__echo", "user denied") is None

        # 注销：目录重置后 TOOL_MODES 不残留 mcp__ 分类
        mcp_runtime.unregister_verification_modes()
        assert not [code for code in verify_policies.TOOL_MODES if code.startswith("mcp__")]
        await mcp_runtime.close_mcp_clients()

    run(scenario())


# ---------------------------------------------------------------------------
# 4b) orchestrator 接线：工具集/风险/能力分类（ask）
# ---------------------------------------------------------------------------
def test_orchestrator_selects_mcp_only_when_included_and_treats_external(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(settings, "ag_mcp_enabled", True)

    async def scenario() -> None:
        await mcp_runtime.load_mcp_tools(_settings(_server_config()))
        registry = get_tool_registry()
        registry.merge_external_tools(mcp_runtime.cached_tool_specs())
        agent = _agent_config()

        # 默认（include_mcp=False）不追加 MCP 工具：Stage B 行为不变
        without = {spec.code for spec in orch._select_enabled_skill_specs(agent, registry)}
        assert "file_search" in without
        assert not (without & MCP_CODES)

        with_mcp = {
            spec.code
            for spec in orch._select_enabled_skill_specs(agent, registry, include_mcp=True)
        }
        assert with_mcp == without | MCP_CODES

        # allowlist 只收紧：未列入的 MCP 工具不得出现
        narrowed = {
            spec.code
            for spec in orch._select_enabled_skill_specs(
                agent, registry, ["file_search", "mcp__fake__echo"], include_mcp=True
            )
        }
        assert narrowed == {"file_search", "mcp__fake__echo"}

        # delegate 子 run（strict）空 allowlist → fail-closed，无任何工具
        assert (
            orch._select_enabled_skill_specs(
                agent, registry, [], strict=True, include_mcp=True
            )
            == []
        )

        # 风险/能力分类：MCP 一律 external（许可面板按 ask 处理）
        assert orch._tool_risk("mcp__fake__echo") == "external"
        assert "MCP" in orch._mcp_permission_reason("mcp__fake__echo")
        capabilities = orch._mcp_tool_capabilities()
        assert set(capabilities) == MCP_CODES

        policy = PermissionPolicy(tool_capabilities=capabilities)
        decision = decide(PermissionRequest(tool="mcp__fake__echo"), policy)
        assert decision.effect is Effect.ASK

        # 只读模式仍 DENY（external 不因注解放宽策略）
        read_only_policy = PermissionPolicy(
            mode=Mode.READ_ONLY, tool_capabilities=capabilities
        )
        assert (
            decide(PermissionRequest(tool="mcp__fake__echo"), read_only_policy).effect
            is Effect.DENY
        )

        # flag 关闭时能力分类为空（策略不会误放/误伤）
        monkeypatch.setattr(settings, "ag_mcp_enabled", False)
        assert orch._mcp_tool_capabilities() == {}
        await mcp_runtime.close_mcp_clients()

    run(scenario())


# ---------------------------------------------------------------------------
# 5) 同名冲突：内置优先且告警
# ---------------------------------------------------------------------------
def test_conflicting_mcp_tool_skipped_builtin_wins(
    monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    builtin = ToolSpec(
        code="mcp__fake__add",
        name="内置占位",
        description="builtin",
        category="file",
        phase="P0",
    )
    registry = ToolRegistry([builtin])
    mcp_spec = mcp_runtime.to_registry_spec(
        mcp_runtime.McpToolSpec(
            server="fake",
            name="mcp__fake__add",
            tool_name="add",
            description="mcp",
            input_schema={"type": "object"},
        )
    )
    with caplog.at_level(logging.WARNING):
        added = registry.merge_external_tools([mcp_spec])
    assert added == []
    assert registry.get("mcp__fake__add") is builtin
    assert "内置优先" in caplog.text

    # 幂等重放：同一对象不重复追加、不刷告警
    idem = ToolRegistry([])
    extra = mcp_runtime.to_registry_spec(
        mcp_runtime.McpToolSpec(
            server="fake",
            name="mcp__fake__echo",
            tool_name="echo",
            description="mcp",
            input_schema={"type": "object"},
        )
    )
    assert idem.merge_external_tools([extra]) == [extra]
    assert idem.merge_external_tools([extra]) == []

    # flag=true 的目录构建路径同样内置优先：同名内置工具不重复、MCP 新增项保留
    conflict_with_builtin = mcp_runtime.to_registry_spec(
        mcp_runtime.McpToolSpec(
            server="fake",
            name="file_read",
            tool_name="file_read",
            description="mcp",
            input_schema={"type": "object"},
        )
    )
    monkeypatch.setattr(settings, "ag_mcp_enabled", True)
    monkeypatch.setattr(
        mcp_runtime, "cached_tool_specs", lambda: [conflict_with_builtin, extra]
    )
    caplog.clear()
    with caplog.at_level(logging.WARNING):
        tools = _builtin_tools()
    codes = [spec.code for spec in tools]
    assert codes.count("file_read") == 1
    assert "mcp__fake__echo" in codes
    assert "内置优先" in caplog.text