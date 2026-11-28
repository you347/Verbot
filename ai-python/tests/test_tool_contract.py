"""R-01 契约测试：registry handler 签名 / 注入过滤 / schema 必填与类型。

依据 ``doc/电子规划/ag/cards/R-01-TOOL-KERNEL.md`` §3.1/§3.6 与验收 V-1/V-6：

- 白名单 ``CONTEXT_FREE_TOOLS`` 内的工具：签名不含 ``workspace_path`` 是**允许**的；
- 白名单外工具：必须显式接收 ``workspace_path`` + ``agent_id``，或声明 ``**kwargs``；
- 跨过 contract 的假阳性：这里用 ``inspect.signature`` 检查 registry 里的**真实 handler**，
  不用 ``_SpyHandler(**kwargs)`` 之类的宽签名替身。

运行：``py -3.14 -m pytest tests/test_tool_contract.py -q``
"""

from __future__ import annotations

import asyncio
import inspect
import sys
from pathlib import Path
from typing import Any

import pytest

AI_PYTHON_DIR = Path(__file__).resolve().parents[1]
if str(AI_PYTHON_DIR) not in sys.path:
    sys.path.insert(0, str(AI_PYTHON_DIR))

from app.core import orchestrator as orch  # noqa: E402
from app.tools.context import (  # noqa: E402
    CONTEXT_FREE_TOOLS,
    filter_injected_kwargs,
)
from app.tools.registry import get_tool_registry  # noqa: E402


def run(coro):
    return asyncio.run(coro)


def _signature_info(handler: Any) -> tuple[bool, set[str]]:
    params = inspect.signature(handler).parameters
    accepts_kwargs = any(
        param.kind is inspect.Parameter.VAR_KEYWORD for param in params.values()
    )
    return accepts_kwargs, set(params)


# ---------------------------------------------------------------------------
# V-1：签名契约
# ---------------------------------------------------------------------------


def test_registry_handlers_accept_context_injection() -> None:
    """白名单外工具不得因注入 workspace_path/agent_id 抛 TypeError（签名不漂移）。"""
    registry = get_tool_registry()
    problems: list[str] = []
    for spec in registry.list_all():
        if spec.handler is None or spec.code in CONTEXT_FREE_TOOLS:
            continue
        accepts_kwargs, names = _signature_info(spec.handler)
        if accepts_kwargs:
            continue
        missing = [name for name in ("workspace_path", "agent_id") if name not in names]
        if missing:
            problems.append(f"{spec.code} 缺少 {missing} 且无 **kwargs")
    assert not problems, "签名漂移：" + "；".join(problems)


def test_context_free_whitelist_covers_registered_tools() -> None:
    """10 个 context-free 工具都真实登记；白名单只允许存在的工具。"""
    codes = {spec.code for spec in get_tool_registry().list_all()}
    assert len(CONTEXT_FREE_TOOLS) == 10
    assert CONTEXT_FREE_TOOLS <= codes
    for code in CONTEXT_FREE_TOOLS:
        spec = get_tool_registry().get(code)
        assert spec is not None and spec.handler is not None


def test_context_free_real_handler_runs_through_kernel() -> None:
    """web/system/daymind 类签名不含 workspace_path：经内核注入过滤后必须能执行。"""
    from app.tools.system_tools import system_monitor

    result = run(
        orch._call_tool_handler_with_snapshot(
            system_monitor,
            name="system_monitor",
            call_args={"metric": "cpu"},
            workspace_path="ws",
            agent_id=1,
            task_id=None,
            step_order=1,
        )
    )
    assert result.ok is True
    assert result.data and "cpu_percent" in result.data


def test_fake_mcp_var_kwargs_receives_injection() -> None:
    """MCP handler 常见 ``**kwargs``：注入必须放行，由 handler 自行剔除。"""
    captured: dict[str, Any] = {}

    async def mcp_handler(**kwargs: Any) -> str:
        captured.update(kwargs)
        return "ok"

    injected = filter_injected_kwargs(
        mcp_handler, {"workspace_path": "/ws", "agent_id": 7}
    )
    assert injected == {"workspace_path": "/ws", "agent_id": 7}


def test_injection_filter_drops_unknown_params_for_free_function() -> None:
    """显式签名且不含上下文参数的函数：多余注入必须被过滤掉。"""
    from app.tools.web_tools import web_search

    injected = filter_injected_kwargs(
        web_search, {"workspace_path": "/ws", "agent_id": 7}
    )
    # web_search 只接受 agent_id（限流归属）；workspace_path 必须被丢弃
    assert injected == {"agent_id": 7}


def test_delegate_agent_id_keeps_target_agent_semantics() -> None:
    """delegate 的 agent_id 是目标子 Agent：通用注入不得覆盖模型传参。"""
    captured: dict[str, Any] = {}

    async def fake_delegate(
        agent_id: int, description: str, workspace_path: str | None = None
    ) -> str:
        captured["agent_id"] = agent_id
        captured["description"] = description
        captured["workspace_path"] = workspace_path
        return "ok"

    run(
        orch._call_tool_handler_with_snapshot(
            fake_delegate,
            name="delegate",
            call_args={"agent_id": 42, "description": "子任务"},
            workspace_path="/ws",
            agent_id=1,  # 当前 Agent（父），不得覆盖目标 42
            task_id=None,
            step_order=1,
        )
    )
    assert captured["agent_id"] == 42
    assert captured["workspace_path"] == "/ws"


# ---------------------------------------------------------------------------
# V-6：DayMind / system_monitor 的 required 与类型
# ---------------------------------------------------------------------------


def _schema_map() -> dict[str, dict[str, Any]]:
    registry = get_tool_registry()
    specs = [
        registry.get(code)
        for code in (
            "system_monitor",
            "daymind_query_schedule",
            "daymind_create_task",
            "daymind_update_task",
            "daymind_delete_task",
            "daymind_create_habit",
            "daymind_check_habit",
            "daymind_due_reminders",
        )
    ]
    assert all(spec is not None for spec in specs)
    schemas = orch._build_tool_schemas(specs)  # type: ignore[arg-type]
    return {item["function"]["name"]: item["function"]["parameters"] for item in schemas}


def test_daymind_required_params_exposed_to_llm() -> None:
    params = _schema_map()
    assert set(params["daymind_create_task"]["required"]) == {"title", "date", "time_key"}
    assert params["daymind_update_task"]["required"] == ["task_id"]
    assert params["daymind_delete_task"]["required"] == ["task_id"]
    assert params["daymind_create_habit"]["required"] == ["name"]
    assert params["daymind_check_habit"]["required"] == ["habit"]
    assert params["daymind_query_schedule"]["required"] == []
    assert params["daymind_due_reminders"]["required"] == []
    assert params["system_monitor"]["required"] == []


def test_daymind_param_types_exposed_to_llm() -> None:
    params = _schema_map()
    assert params["daymind_query_schedule"]["properties"]["days"]["type"] == "integer"
    assert params["daymind_due_reminders"]["properties"]["window_minutes"]["type"] == "integer"
    assert params["daymind_check_habit"]["properties"]["checked"]["type"] == "boolean"
    assert params["daymind_update_task"]["properties"]["completed"]["type"] == "boolean"
    assert params["daymind_create_task"]["properties"]["priority"]["type"] == "string"
    assert params["daymind_create_task"]["properties"]["repeat_rule"]["type"] == "string"


def test_required_params_are_declared_in_spec_parameters() -> None:
    """orchestrator 会按 spec.parameters 裁剪模型入参：required 键必须出现在里面。"""
    registry = get_tool_registry()
    for code, required in orch._TOOL_REQUIRED_PARAMS.items():
        spec = registry.get(code)
        if spec is None:
            continue
        missing = [key for key in required if key not in spec.parameters]
        assert not missing, f"{code} 的 required 参数未登记在 spec.parameters：{missing}"


def test_registry_contains_all_declared_required_entries() -> None:
    """反向校验：登记了 required 的 code 必须对应真实工具（防拼写错误静默失效）。"""
    codes = {spec.code for spec in get_tool_registry().list_all()}
    # delegate 仅在 ag_subagent_delegate_enabled 开启时登记；默认目录里没有它
    dynamic_only = {"delegate"}
    assert set(orch._TOOL_REQUIRED_PARAMS) - dynamic_only <= codes
    assert set(orch._TOOL_PARAM_TYPES) - dynamic_only <= codes