"""操作许可（高风险工具单步确认）的确定性覆盖。

背景：2026-10-24 解除 `skills.is_active` + `agent_skills` 两道登记门禁后，真实任务里
已经能发出 ``tool_permission_request``（实测任务 #15：``tool_used=shell_exec``、
``status=skipped``，即无人回执时超时按拒绝处理）。

但「允许一次之后工具真的执行」这一步依赖模型是否愿意调用工具，真实任务的采样不可控
（同一句提示词，5 次里只有 1 次真的调了 shell_exec），所以这里把回执语义用单测钉死：
    · 回执能送达等待中的调用；
    · 超时落到 deny，而不是放行；
    · 非法 decision 一律归一为 deny；
    · 找不到请求时返回 False（不静默成功）；
    · 事件里必须带命令原文与工作区，用户才能判断该不该批。
"""

import asyncio
from types import SimpleNamespace
from typing import Any

import pytest

from app.core import orchestrator

TASK_ID = 99
AGENT_ID = 1
USER_ID = 1
WORKSPACE = "C:/Users/Public/VerbotDemo"


@pytest.fixture(autouse=True)
def _mock_permission_side_effects(monkeypatch: pytest.MonkeyPatch) -> None:
    async def _register(**_kwargs: Any) -> None:
        return None

    async def _emit(*_args: Any, **_kwargs: Any) -> None:
        return None

    monkeypatch.setattr(orchestrator, "_register_tool_permission_with_java", _register)
    monkeypatch.setattr(orchestrator, "_emit_semantic_event", _emit)


def _run(coro: Any) -> Any:
    """与仓库既有测试一致：同步用例内部 asyncio.run，不引入 pytest-asyncio 依赖。"""
    return asyncio.run(coro)


def _state() -> dict[str, Any]:
    return {
        "task_id": TASK_ID,
        "agent_id": AGENT_ID,
        "user_id": USER_ID,
        "workspace_path": WORKSPACE,
        # V2-A1：审批必须绑定策略版本；缺失会按 approval_unavailable 拒绝。
        "mandate_policy_version": "pv-test",
        "run_id": "run-test-99",
    }


class _CaptureEmit:
    """替换 ``_emit_tool_permission_request``：记录参数并暴露 request_id。"""

    def __init__(self) -> None:
        self.calls: list[dict[str, Any]] = []

    async def __call__(
        self,
        state: dict[str, Any],
        *,
        request_id: str,
        tool: str,
        args: dict[str, Any],
        workspace_path: str,
        expires_in: int,
        risk: str = "exec",
        reason: Any = None,
        **extra: Any,
    ) -> None:
        self.calls.append(
            {
                "request_id": request_id,
                "tool": tool,
                "args": args,
                "workspace_path": workspace_path,
                "expires_in": expires_in,
                "risk": risk,
                "reason": reason,
                "task_id": state["task_id"],
                "agent_id": state["agent_id"],
                **extra,
            }
        )


async def _wait_for_emit(emit: _CaptureEmit) -> None:
    for _ in range(200):
        if emit.calls:
            return
        await asyncio.sleep(0.01)
    raise AssertionError("tool_permission_request 未在预期时间内发出")


def _pending_request(monkeypatch: Any) -> tuple[_CaptureEmit, Any]:
    emit = _CaptureEmit()
    monkeypatch.setattr(orchestrator, "_emit_tool_permission_request", emit)
    task = asyncio.ensure_future(
        orchestrator._request_tool_permission(
            state=_state(),
            task_id=TASK_ID,
            tool="shell_exec",
            args={"command": "echo verbot-online-ok"},
            workspace_path=WORKSPACE,
        )
    )
    return emit, task


def test_allow_once_resolves_pending_request(monkeypatch) -> None:
    async def scenario() -> tuple[bool, str, dict[str, Any]]:
        emit, task = _pending_request(monkeypatch)
        await _wait_for_emit(emit)
        call = emit.calls[0]
        ok = orchestrator.resolve_tool_permission(
            task_id=TASK_ID, request_id=call["request_id"], decision="allow_once"
        )
        return ok, await task, call

    ok, decision, call = _run(scenario())

    assert ok is True
    assert decision == "allow_once"
    # 用户要看到命令原文与工作区才可能做判断
    assert call["tool"] == "shell_exec"
    assert call["args"] == {"command": "echo verbot-online-ok"}
    assert call["workspace_path"] == WORKSPACE
    assert call["task_id"] == TASK_ID
    assert call["agent_id"] == AGENT_ID


def test_allow_task_returns_allow_task(monkeypatch) -> None:
    async def scenario() -> str:
        emit, task = _pending_request(monkeypatch)
        await _wait_for_emit(emit)
        orchestrator.resolve_tool_permission(
            task_id=TASK_ID, request_id=emit.calls[0]["request_id"], decision="allow_task"
        )
        return await task

    assert _run(scenario()) == "allow_task"


def test_deny_returns_deny(monkeypatch) -> None:
    async def scenario() -> str:
        emit, task = _pending_request(monkeypatch)
        await _wait_for_emit(emit)
        orchestrator.resolve_tool_permission(
            task_id=TASK_ID, request_id=emit.calls[0]["request_id"], decision="deny"
        )
        return await task

    assert _run(scenario()) == "deny"


def test_timeout_falls_back_to_deny(monkeypatch) -> None:
    """无人值守时必须落到「不做」，放行等于护栏失效。"""

    async def scenario() -> str:
        fake_settings = SimpleNamespace(tool_permission_timeout_seconds=0.05)
        monkeypatch.setattr(orchestrator, "settings", fake_settings)
        emit, task = _pending_request(monkeypatch)
        await _wait_for_emit(emit)
        # 不回执，等超时
        return await task

    assert _run(scenario()) == "deny"


def test_invalid_decision_is_normalized_to_deny(monkeypatch) -> None:
    async def scenario() -> tuple[bool, str]:
        emit, task = _pending_request(monkeypatch)
        await _wait_for_emit(emit)
        ok = orchestrator.resolve_tool_permission(
            task_id=TASK_ID, request_id=emit.calls[0]["request_id"], decision="maybe"
        )
        return ok, await task

    ok, decision = _run(scenario())

    assert ok is True
    assert decision == "deny"


def test_kwey_write_uses_write_risk_and_reason(monkeypatch) -> None:
    """Kwey 写入工具复用许可面板，但 risk/reason 必须是知识库写入口径，不是 exec。"""
    emit = _CaptureEmit()
    monkeypatch.setattr(orchestrator, "_emit_tool_permission_request", emit)

    async def scenario() -> dict[str, Any]:
        task = asyncio.ensure_future(
            orchestrator._request_tool_permission(
                state=_state(),
                task_id=TASK_ID,
                tool="kwey_write",
                args={"path": "notes/a.md", "content": "x"},
                workspace_path=WORKSPACE,
            )
        )
        await _wait_for_emit(emit)
        call = emit.calls[0]
        assert orchestrator.resolve_tool_permission(
            task_id=TASK_ID, request_id=call["request_id"], decision="deny"
        )
        assert await task == "deny"
        return call

    call = _run(scenario())
    assert call["risk"] == "write"
    assert "Kwey" in call["reason"]
    assert "本机执行任意命令" not in call["reason"]


def test_unknown_request_returns_false() -> None:
    assert (
        orchestrator.resolve_tool_permission(
            task_id=TASK_ID, request_id="not-a-real-request", decision="allow_once"
        )
        is False
    )