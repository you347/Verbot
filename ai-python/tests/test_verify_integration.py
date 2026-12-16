"""AG-1 写后校验任务级完成闸（execute/persist/notify）集成测试。

不调真实 LLM/网络/服务：伪造 ``_call_llm_for_reply`` 返回与 Java 回调客户端；
证明「工具自报成功但校验失败 → 任务 error、无 task_done、PET fail」。
"""

from __future__ import annotations

import asyncio
from typing import Any

import pytest

from app.core import orchestrator as orch
from app.core.verify import VerificationResult
from test_orchestrator import _FakeJavaClient, _agent_config, _execute_state


def run(coro: Any) -> Any:
    return asyncio.run(coro)


class _PersistJava(_FakeJavaClient):
    def __init__(self) -> None:
        super().__init__()
        self.work_reports: list[Any] = []

    async def report_work_report(self, payload: Any) -> dict[str, Any]:
        self.work_reports.append(payload)
        return {}


def _patch_async(monkeypatch: pytest.MonkeyPatch, name: str, sink: list[Any] | None = None):
    async def noop(*args: Any, **kwargs: Any) -> None:
        if sink is not None:
            sink.append({"args": args, "kwargs": kwargs})

    monkeypatch.setattr(orch, name, noop)


def test_execute_blocks_completion_when_verification_fails(monkeypatch: pytest.MonkeyPatch) -> None:
    state = _execute_state(_agent_config(tools=[]))

    async def fake_llm(*args: Any, **kwargs: Any) -> str:
        kwargs["verifications"].append(
            VerificationResult("file_write", "failed", "回读内容不一致")
        )
        return "都写好了，任务完成"

    monkeypatch.setattr(orch, "_call_llm_for_reply", fake_llm)
    _patch_async(monkeypatch, "_emit_task_progress")
    _patch_async(monkeypatch, "_emit_conversation_message")

    out = run(orch.execute_node(state))
    assert out["verification_blockers"] == [
        {
            "tool": "file_write",
            "status": "failed",
            "reason": "回读内容不一致",
            # R-11P：to_dict() 拍平；evidence 是 additive 字段（旧字段不变）
            "evidence": None,
        }
    ]
    assert out["final_output"].startswith("⚠️")
    assert "写后校验" in out["final_output"]
    # 模型自述「任务完成」不得进入最终输出（防假完成文案）
    assert "任务完成" not in out["final_output"]


def test_execute_without_verification_keeps_reply(monkeypatch: pytest.MonkeyPatch) -> None:
    state = _execute_state(_agent_config(tools=[]))

    async def fake_llm(*args: Any, **kwargs: Any) -> str:
        return "你好，很高兴见到你"

    monkeypatch.setattr(orch, "_call_llm_for_reply", fake_llm)
    _patch_async(monkeypatch, "_emit_task_progress")
    _patch_async(monkeypatch, "_emit_conversation_message")

    out = run(orch.execute_node(state))
    assert out["verification_blockers"] == []
    assert out["final_output"] == "你好，很高兴见到你"


def test_persist_reports_error_when_verification_blocked(monkeypatch: pytest.MonkeyPatch) -> None:
    state = _execute_state(_agent_config(tools=[]))
    state.update(
        {
            "final_output": "⚠️ 存在未闭环的写后校验：file_write:failed",
            "verification_blockers": [
                {"tool": "file_write", "status": "failed", "reason": "回读内容不一致"}
            ],
            "session_id": "s1",
            "run_id": "r1",
        }
    )
    java = _PersistJava()
    monkeypatch.setattr("app.services.java_callback.get_java_callback_client", lambda: java)
    _patch_async(monkeypatch, "_remember_turn")
    _patch_async(monkeypatch, "_extract_long_term_memories")
    _patch_async(monkeypatch, "_remember_result_summary")

    run(orch.persist_node(state))
    assert java.status_calls, "必须回调 task_status"
    payload = java.status_calls[0][1]
    assert payload["status"] == "error"
    assert "写后校验" in payload["result_summary"]
    assert java.work_reports, "必须回调 work_report"
    report = java.work_reports[0]
    report_status = report.get("status") if isinstance(report, dict) else getattr(report, "status", None)
    assert report_status == "partial"


def _denied_tool_state(monkeypatch: pytest.MonkeyPatch, tmp_path: Any):
    from app.core.config import settings
    from app.schemas.internal import ToolRef
    from app.tools.base import ToolResult
    from app.tools.registry import ToolRegistry
    from test_orchestrator import _FakeChatModel, _SpyHandler, _ai_text, _ai_tool_call, _file_write_spec

    (tmp_path / "output").mkdir(parents=True, exist_ok=True)
    (tmp_path / "ws").mkdir(parents=True, exist_ok=True)
    target = tmp_path / "outside" / "a.txt"
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text("hi", encoding="utf-8")

    monkeypatch.setattr(settings, "sandbox_output_dir", str(tmp_path / "output"))
    monkeypatch.setattr(settings, "ag_permission_enabled", True)
    # R-03：默认 shadow 只记录；本文件验证策略 ask/deny 的拦截语义 → 显式 enforce。
    monkeypatch.setattr(settings, "ag_permission_enforce_mode", "enforce")
    monkeypatch.setattr(settings, "ag_permission_mode", "workspace_write")

    spy = _SpyHandler(
        result=ToolResult(
            tool="file_write",
            ok=True,
            data={"path": str(target), "size": 2, "bytes_written": 2, "mode": "w"},
            message="已写入",
            elapsed_ms=1,
        )
    )
    registry = ToolRegistry((_file_write_spec(spy),))
    state = _execute_state(_agent_config(tools=[ToolRef(id=2, tool_code="file_write", name="写文件")]))
    state["workspace_path"] = str(tmp_path / "ws")
    model = _FakeChatModel([
        _ai_tool_call("file_write", {"path": str(target), "content": "hi", "mode": "w"}),
        _ai_text("已写入"),
    ])
    return state, spy, registry, model


def test_execute_blocks_when_user_denies_high_risk_tool(
    monkeypatch: pytest.MonkeyPatch, tmp_path
) -> None:
    """AG-7：用户拒绝写/外部工具 → blocker → 任务不 done、自述被替换。"""
    state, spy, registry, model = _denied_tool_state(monkeypatch, tmp_path)

    async def fake_permission(**kwargs: Any) -> str:
        return "deny"

    monkeypatch.setattr(orch, "_request_tool_permission", fake_permission)
    monkeypatch.setattr("app.tools.registry.get_tool_registry", lambda: registry)
    monkeypatch.setattr("app.core.llm.build_chat_model", lambda role="chat", **kw: model)
    from test_orchestrator import _patch_ws

    _patch_ws(monkeypatch)
    monkeypatch.setattr("app.services.java_callback.get_java_callback_client", lambda: _FakeJavaClient())

    out = run(orch.execute_node(state))
    assert spy.calls == [], "拒绝后不得执行 handler"
    assert [item["tool"] for item in out["verification_blockers"]] == ["file_write"]
    # P1-4：用户拒绝 = blocked（未执行），不再把整个任务置 error
    assert out["verification_blockers"][0]["status"] == "blocked"
    assert "用户拒绝执行" in out["verification_blockers"][0]["reason"]
    assert not out["final_output"].startswith("⚠️")


def test_execute_blocks_when_permission_panel_closed(
    monkeypatch: pytest.MonkeyPatch, tmp_path
) -> None:
    """AG-7：策略 ask 但许可面板关闭 → 工具未执行 → blocker。"""
    from app.core.config import settings

    state, spy, registry, model = _denied_tool_state(monkeypatch, tmp_path)
    monkeypatch.setattr(settings, "tool_permission_enabled", False)
    monkeypatch.setattr("app.tools.registry.get_tool_registry", lambda: registry)
    monkeypatch.setattr("app.core.llm.build_chat_model", lambda role="chat", **kw: model)
    from test_orchestrator import _patch_ws

    _patch_ws(monkeypatch)
    monkeypatch.setattr("app.services.java_callback.get_java_callback_client", lambda: _FakeJavaClient())

    out = run(orch.execute_node(state))
    assert spy.calls == []
    assert [item["tool"] for item in out["verification_blockers"]] == ["file_write"]
    # P1-4：面板关闭导致未执行 = blocked，不阻断任务收尾
    assert out["verification_blockers"][0]["status"] == "blocked"
    assert not out["final_output"].startswith("⚠️")


def test_notify_with_blockers_suppresses_task_done_and_success(monkeypatch: pytest.MonkeyPatch) -> None:
    state = _execute_state(_agent_config(tools=[]))
    state.update(
        {
            "final_output": "⚠️ 存在未闭环的写后校验：file_write:failed",
            "verification_blockers": [
                {"tool": "file_write", "status": "failed", "reason": "回读内容不一致"}
            ],
            "session_id": "s1",
        }
    )
    progress: list[Any] = []
    notified: list[Any] = []
    agent_status: list[Any] = []
    _patch_async(monkeypatch, "_emit_task_progress", progress)
    _patch_async(monkeypatch, "_emit_persistent_notify", notified)
    _patch_async(monkeypatch, "_emit_agent_status_with_pet", agent_status)

    run(orch.notify_node(state))

    suffixes = [call["kwargs"].get("key_suffix") for call in notified]
    assert "task_done" not in suffixes
    assert "tts_done" in suffixes
    tts_event = next(
        call["kwargs"]["event"] for call in notified if call["kwargs"].get("key_suffix") == "tts_done"
    )
    assert tts_event["data"]["scene"] == "error"
    assert agent_status[0]["kwargs"]["pet_state"] == "fail"
    assert progress[0]["kwargs"]["step_description"] == "任务未通过写后校验"
