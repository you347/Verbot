"""本文件用途
------------
WB-3d 单测：Python 语义事件 helper（``app/services/semantic_events.py``）与各 emit 点。

覆盖
----
- event_id 稳定（``evt-<sha256(producer|type|semantic_key)[:32]>``）、重试/重复去重；
- payload 只放引用/长度/hash/枚举、≤16KB（超限拒绝，不静默截断）；
- fake Java callback 捕获批次（snake_case、actor=python、mode=critical）；
- orchestrator：tool_call_started 在 handler 前、blocked 替代 started（policy deny /
  approval deny / 未绑定）、permission_requested/decided（allow/timeout）、
  verification_result + completion_decided（V-3/V-4）、checkpoint_saved/resumed、
  error_raised（hash/长度，不存正文）；
- clarify_requested/resumed/degraded、steer_submitted/applied/dropped/rejected；
- 失败注入：事件端点故障不改变工具/任务结果（best-effort）。

不覆盖（主控验收）
------------------
真后端（Java 事件表/WB-3c 查询）、真实 LLM 任务、真实 LangGraph interrupt 落盘 ——
本文件全部用 fake/mock，**不冒充真后端**。
"""

from __future__ import annotations

import asyncio
import hashlib
import json
import sys
from pathlib import Path
from types import SimpleNamespace
from typing import Any, Optional

import pytest

AI_PYTHON_DIR = Path(__file__).resolve().parents[1]
if str(AI_PYTHON_DIR) not in sys.path:
    sys.path.insert(0, str(AI_PYTHON_DIR))

from app.core import clarify, orchestrator as orch, steer  # noqa: E402
from app.core.verify import VerificationResult  # noqa: E402
from app.schemas.common import ApiError, ErrorCode  # noqa: E402
from app.schemas.internal import AgentConfig, ToolRef  # noqa: E402
from app.services import semantic_events  # noqa: E402
from app.tools.base import ToolResult  # noqa: E402
from app.tools.registry import ToolRegistry, ToolSpec  # noqa: E402


def run(coro: Any) -> Any:
    return asyncio.run(coro)


@pytest.fixture(autouse=True)
def _reset_semantic_state() -> Any:
    """进程内 event_id 去重缓存 + steer 运行态缓冲逐用例重置。"""
    semantic_events.reset_for_tests()
    steer.reset_all()
    yield
    semantic_events.reset_for_tests()
    steer.reset_all()


# ---------------------------------------------------------------------------
# 测试替身
# ---------------------------------------------------------------------------


class FakeEventClient:
    """Fake Java callback：记录事件批次；可注入失败次数。"""

    def __init__(self, *, fail_times: int = 0) -> None:
        self.batches: list[dict[str, Any]] = []
        self.fail_times = fail_times
        self.status_calls: list[tuple[int, dict[str, Any]]] = []
        self.step_calls: list[tuple[int, dict[str, Any]]] = []

    async def report_events(self, events: list[dict[str, Any]], *, mode: Optional[str] = None) -> dict[str, Any]:
        self.batches.append({"mode": mode, "events": [dict(event) for event in events]})
        if self.fail_times > 0:
            self.fail_times -= 1
            raise RuntimeError("event endpoint down（失败注入）")
        return {
            "code": 200,
            "message": "成功",
            "data": {
                "mode": mode,
                "accepted": len(events),
                "duplicates": 0,
                "rejected": 0,
                "results": [{"status": "accepted"} for _ in events],
            },
        }

    async def report_task_status(self, task_id: int, **kwargs: Any) -> dict[str, Any]:
        self.status_calls.append((task_id, kwargs))
        return {}

    async def report_task_step(self, task_id: int, **kwargs: Any) -> dict[str, Any]:
        self.step_calls.append((task_id, kwargs))
        return {}

    async def report_conversation(self, payload: Any) -> dict[str, Any]:
        return {}

    async def report_output(self, payload: Any) -> dict[str, Any]:
        return {}

    async def report_usage(self, payload: Any) -> dict[str, Any]:
        return {}

    async def report_work_report(self, payload: Any) -> dict[str, Any]:
        return {}

    async def report_tool_result(self, task_id: int, **kwargs: Any) -> Optional[int]:
        return None


class FakeWS:
    def __init__(self) -> None:
        self.sent: list[tuple[int, Any]] = []

    async def send_to_user(self, user_id: int, event: Any) -> int:
        self.sent.append((user_id, event))
        return 0


class FakeChatModel:
    """按脚本返回响应的假模型（bind_tools 返回自身）。"""

    def __init__(self, responses: list[Any]) -> None:
        self._responses = list(responses)
        self.calls = 0

    def bind_tools(self, schemas: list[dict[str, Any]]) -> "FakeChatModel":
        return self

    async def ainvoke(self, messages: list[Any]) -> Any:
        self.calls += 1
        idx = min(self.calls - 1, len(self._responses) - 1)
        item = self._responses[idx]
        return item(messages) if callable(item) else item


def _patch_java(monkeypatch: pytest.MonkeyPatch, client: Any) -> Any:
    monkeypatch.setattr("app.services.java_callback.get_java_callback_client", lambda: client)
    return client


def _patch_ws(monkeypatch: pytest.MonkeyPatch) -> FakeWS:
    manager = FakeWS()
    monkeypatch.setattr("app.routers.ws.get_connection_manager", lambda: manager)
    return manager


def _patch_model(monkeypatch: pytest.MonkeyPatch, responses: list[Any]) -> FakeChatModel:
    model = FakeChatModel(responses)
    monkeypatch.setattr("app.core.llm.build_chat_model", lambda role="chat", **kw: model)
    return model


def _ai_tool_call(name: str, args: dict[str, Any], call_id: str = "call_1") -> Any:
    from langchain_core.messages import AIMessage

    return AIMessage(
        content="",
        tool_calls=[{"name": name, "args": args, "id": call_id, "type": "tool_call"}],
    )


def _ai_text(text: str) -> Any:
    from langchain_core.messages import AIMessage

    return AIMessage(content=text)


def _events(client: FakeEventClient, event_type: Optional[str] = None) -> list[dict[str, Any]]:
    result: list[dict[str, Any]] = []
    for batch in client.batches:
        for event in batch["events"]:
            if event_type is None or event["event_type"] == event_type:
                result.append(event)
    return result


def _file_search_spec(handler: Any) -> ToolSpec:
    return ToolSpec(
        code="file_search",
        name="文件搜索",
        description="在工作区内检索文件",
        category="file",
        phase="P1",
        parameters={"path": "根目录", "pattern": "模式"},
        handler=handler,
    )


def _file_write_spec(handler: Any) -> ToolSpec:
    return ToolSpec(
        code="file_write",
        name="写文件",
        description="写文件",
        category="file",
        phase="P1",
        parameters={"path": "路径", "content": "内容", "mode": "模式"},
        handler=handler,
    )


def _kwey_write_spec(handler: Any) -> ToolSpec:
    return ToolSpec(
        code="kwey_write",
        name="写知识库",
        description="写 Kwey 知识库",
        category="kwey",
        phase="P1",
        parameters={"path": "路径", "content": "内容"},
        handler=handler,
    )


def _agent_config(skill_code: str = "file_search") -> AgentConfig:
    return AgentConfig(
        id=1,
        name="测试Agent",
        system_prompt="你是一个助手。",
        max_turns=5,
        temperature=0.2,
        tools=[ToolRef(id=1, tool_code=skill_code, name=skill_code)],
    )


def _execute_state(*, task_id: int = 1001, run_id: str = "run-1", tool_code: str = "file_search") -> dict[str, Any]:
    return {
        "task_id": task_id,
        "agent_id": 1,
        "user_id": 7,
        "session_id": "sess-1",
        "run_id": run_id,
        "command_mode": "goal",
        "agent_config": _agent_config(tool_code),
        "input_text": "帮我处理一下",
        "workspace_path": "ws",
        "conversation_history": [],
        "final_output": "",
        # V2-A1：审批绑定策略版本；缺失会按 approval_unavailable 拒绝。
        "mandate_policy_version": "pv-test",
        "approval_task_id": None,
    }


def _ctx(*, task_id: int = 1001, session_id: str = "sess-1", run_id: str = "run-1") -> "orch.TaskRunContext":
    return orch.TaskRunContext(
        task_id=task_id,
        agent_id=1,
        user_id=7,
        command_mode="goal",
        workspace_path="ws",
        input_text="帮我处理一下",
        agent_config=_agent_config(),
        session_id=session_id,
        run_id=run_id,
    )


class _SpyHandler:
    def __init__(self, result: Optional[ToolResult] = None) -> None:
        self.calls: list[dict[str, Any]] = []
        self._result = result

    async def __call__(self, **kwargs: Any) -> ToolResult:
        self.calls.append(kwargs)
        assert self._result is not None
        return self._result


# ---------------------------------------------------------------------------
# 1) helper：event_id / payload / 16KB / 批次
# ---------------------------------------------------------------------------


def test_event_id_is_stable_and_matches_contract() -> None:
    key = "tool_call:1001:run-1:1:call-1:started"
    first = semantic_events.compute_event_id("tool_call_started", key)
    second = semantic_events.compute_event_id("tool_call_started", key)
    expected = "evt-" + hashlib.sha256(
        b"python|tool_call_started|tool_call:1001:run-1:1:call-1:started"
    ).hexdigest()[:32]

    assert first == second == expected
    assert semantic_events.compute_event_id("tool_call_blocked", key) != first
    assert first.startswith("evt-") and len(first) == 4 + 32


def test_build_event_rejects_payload_over_16kb_without_truncation() -> None:
    oversize = "x" * 17_000
    with pytest.raises(semantic_events.PayloadTooLarge) as excinfo:
        semantic_events.build_event(
            event_type="tool_call_started",
            task_id=1001,
            semantic_key="tool_call:1001:run-1:1:call-1:started",
            payload={"step_order": 1, "tool": oversize, "tool_call_id": "call-1"},
        )

    assert "16384" in str(excinfo.value)
    assert oversize not in str(excinfo.value)  # 拒绝信息不回显正文


def test_build_event_rejects_unregistered_type_missing_key_and_unstable_key() -> None:
    with pytest.raises(semantic_events.UnknownEventType):
        semantic_events.build_event(
            event_type="tool_call_finished",  # 不在 Python 白名单
            task_id=1,
            semantic_key="x:1",
            payload={},
        )

    with pytest.raises(semantic_events.MissingPayloadKey):
        semantic_events.build_event(
            event_type="tool_call_started",
            task_id=1,
            semantic_key="tool_call:1:r:1:c:started",
            payload={"step_order": 1, "tool": "file_search"},
        )

    with pytest.raises(semantic_events.SemanticEventError):
        semantic_events.build_event(
            event_type="tool_call_started",
            task_id=1,
            semantic_key="has space:1",
            payload={"step_order": 1, "tool": "file_search", "tool_call_id": "c"},
        )


def test_emit_posts_snake_case_event_via_java_callback_batch(monkeypatch: pytest.MonkeyPatch) -> None:
    client = _patch_java(monkeypatch, FakeEventClient())

    ok = run(
        semantic_events.emit(
            event_type="tool_call_started",
            task_id=1001,
            run_id="run-1",
            semantic_key="tool_call:1001:run-1:1:call-1:started",
            payload={"step_order": 1, "tool": "file_search", "tool_call_id": "call-1"},
            correlation_id="call-1",
        )
    )

    assert ok is True
    assert len(client.batches) == 1
    batch = client.batches[0]
    assert batch["mode"] == "critical"  # WB-3d 全部为关键事件
    event = batch["events"][0]
    assert set(event) >= {
        "event_id",
        "semantic_key",
        "event_type",
        "schema_version",
        "task_id",
        "actor",
        "occurred_at",
        "payload",
    }
    assert event["event_type"] == "tool_call_started"
    assert event["actor"] == "python"
    assert event["schema_version"] == 1
    assert event["event_id"].startswith("evt-")
    assert event["payload"] == {
        "step_order": 1,
        "tool": "file_search",
        "tool_call_id": "call-1",
    }
    assert "content" not in event["payload"]


def test_emit_dedupes_successful_event_id_and_retries_after_failure(monkeypatch: pytest.MonkeyPatch) -> None:
    client = _patch_java(monkeypatch, FakeEventClient())
    kwargs = dict(
        event_type="permission_decided",
        task_id=1001,
        run_id="run-1",
        semantic_key="permission:1001:req-1:decided",
        payload={"request_id": "req-1", "decision": "deny"},
    )

    assert run(semantic_events.emit(**kwargs)) is True
    assert run(semantic_events.emit(**kwargs)) is True
    assert len(client.batches) == 1  # 成功过的同 event_id 不再重复 HTTP

    client.fail_times = 1
    retry_kwargs = dict(kwargs, semantic_key="permission:1001:req-2:decided", payload={"request_id": "req-2", "decision": "deny"})
    assert run(semantic_events.emit(**retry_kwargs)) is False  # 失败只返回 False
    assert run(semantic_events.emit(**retry_kwargs)) is True  # 失败后允许重试
    assert len(client.batches) == 3


def test_emit_fail_closed_switch_raises(monkeypatch: pytest.MonkeyPatch) -> None:
    _patch_java(monkeypatch, FakeEventClient(fail_times=1))

    with pytest.raises(RuntimeError):
        run(
            semantic_events.emit(
                event_type="completion_decided",
                task_id=1,
                run_id="r1",
                semantic_key="completion:1:r1",
                payload={"completed": True, "blockers_count": 0},
                fail_closed=True,
            )
        )


def test_java_callback_report_events_sends_contract_body_without_request_id(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from app.services.java_callback import JavaCallbackClient

    client = JavaCallbackClient(base_url="http://java.test")
    captured: dict[str, Any] = {}

    async def _fake_request(
        method: str,
        path: str,
        *,
        json_body: Any = None,
        op: str = "",
        task_id: Any = None,
        inject_request_id: bool = True,
    ) -> dict[str, Any]:
        captured.update(
            {
                "method": method,
                "path": path,
                "json_body": json_body,
                "op": op,
                "inject_request_id": inject_request_id,
            }
        )
        return {"code": 200, "message": "成功", "data": {"accepted": 1}}

    monkeypatch.setattr(client, "_request", _fake_request)
    event = {"event_id": "evt-" + "a" * 32, "event_type": "tool_call_started"}

    run(client.report_events([event], mode="critical"))

    assert captured["method"] == "POST"
    assert captured["path"] == "/api/v1/callback/events"
    assert captured["json_body"] == {"events": [event], "mode": "critical"}
    assert captured["inject_request_id"] is False  # DTO 未声明 request_id：保持契约原形


# ---------------------------------------------------------------------------
# 2) orchestrator：tool_call_started / blocked
# ---------------------------------------------------------------------------


def test_tool_call_started_is_emitted_before_handler(monkeypatch: pytest.MonkeyPatch) -> None:
    client = _patch_java(monkeypatch, FakeEventClient())
    _patch_ws(monkeypatch)
    probe: dict[str, Any] = {}

    class _ProbeHandler:
        async def __call__(self, **kwargs: Any) -> ToolResult:
            probe["events_at_handler"] = [event["event_type"] for event in _events(client)]
            return ToolResult(tool="file_search", ok=True, data=[], message="ok", elapsed_ms=1)

    registry = ToolRegistry((_file_search_spec(_ProbeHandler()),))
    monkeypatch.setattr("app.tools.registry.get_tool_registry", lambda: registry)
    _patch_model(monkeypatch, [_ai_tool_call("file_search", {"path": "ws", "pattern": "*.txt"}), _ai_text("完成")])

    out = run(orch.execute_node(_execute_state()))

    assert probe["events_at_handler"] == ["tool_call_started"]
    started = _events(client, "tool_call_started")
    assert len(started) == 1
    assert started[0]["semantic_key"] == "tool_call:1001:run-1:1:call_1:started"
    assert started[0]["payload"] == {
        "step_order": 1,
        "tool": "file_search",
        "tool_call_id": "call_1",
    }
    assert _events(client, "tool_call_blocked") == []
    assert out["final_output"] == "完成"


def test_policy_deny_emits_blocked_without_started(monkeypatch: pytest.MonkeyPatch) -> None:
    from app.safety.permission_policy import Decision, Effect

    client = _patch_java(monkeypatch, FakeEventClient())
    _patch_ws(monkeypatch)
    handler = _SpyHandler(ToolResult(tool="file_search", ok=True, data=[], message="ok", elapsed_ms=1))
    registry = ToolRegistry((_file_search_spec(handler),))
    monkeypatch.setattr("app.tools.registry.get_tool_registry", lambda: registry)
    monkeypatch.setattr(
        orch,
        "_evaluate_permission_policy",
        lambda *args, **kwargs: Decision(effect=Effect.DENY, reason="outside workspace", rule_id="outside"),
    )
    _patch_model(monkeypatch, [_ai_tool_call("file_search", {"path": "../etc", "pattern": "*"}), _ai_text("已跳过")])

    run(orch.execute_node(_execute_state()))

    assert handler.calls == []
    assert _events(client, "tool_call_started") == []
    blocked = _events(client, "tool_call_blocked")
    assert len(blocked) == 1
    assert blocked[0]["payload"]["reason_code"] == "policy_deny"
    assert blocked[0]["payload"]["step_order"] == 1


def test_approval_deny_emits_blocked_verification_without_blocking(monkeypatch: pytest.MonkeyPatch) -> None:
    client = _patch_java(monkeypatch, FakeEventClient())
    _patch_ws(monkeypatch)
    handler = _SpyHandler(ToolResult(tool="kwey_write", ok=True, data={}, message="ok", elapsed_ms=1))
    registry = ToolRegistry((_kwey_write_spec(handler),))
    monkeypatch.setattr("app.tools.registry.get_tool_registry", lambda: registry)

    async def _deny(**kwargs: Any) -> str:
        return "deny"

    monkeypatch.setattr(orch, "_request_tool_permission", _deny)
    _patch_model(
        monkeypatch,
        [_ai_tool_call("kwey_write", {"path": "a.md", "content": "x"}), _ai_text("用户拒绝了")],
    )

    out = run(orch.execute_node(_execute_state(tool_code="kwey_write")))

    assert handler.calls == []
    assert _events(client, "tool_call_started") == []
    blocked = _events(client, "tool_call_blocked")
    assert len(blocked) == 1
    assert blocked[0]["payload"]["reason_code"] == "approval_denied"
    verification = _events(client, "verification_result")
    assert len(verification) == 1
    # P1-4：用户拒绝 = 副作用确定未发生，记 blocked；不进入完成闸 blockers
    assert verification[0]["payload"]["status"] == "blocked"
    assert verification[0]["payload"]["mode"] == "external"
    completion = _events(client, "completion_decided")
    # completed=True（blocked 不阻断完成）；blockers_count 统计「未闭环/被拒」展示项，故仍为 1
    assert completion[-1]["payload"] == {"completed": True, "blockers_count": 1}
    assert [item.get("status") for item in out["verification_blockers"]] == ["blocked"]


def test_unbound_tool_emits_blocked_without_started(monkeypatch: pytest.MonkeyPatch) -> None:
    client = _patch_java(monkeypatch, FakeEventClient())
    _patch_ws(monkeypatch)
    registry = ToolRegistry((_file_search_spec(_SpyHandler(ToolResult(tool="file_search", ok=True, data=[], message="ok", elapsed_ms=1))),))
    monkeypatch.setattr("app.tools.registry.get_tool_registry", lambda: registry)
    _patch_model(monkeypatch, [_ai_tool_call("web_search", {"query": "x"}), _ai_text("已忽略")])

    run(orch.execute_node(_execute_state()))

    blocked = _events(client, "tool_call_blocked")
    assert len(blocked) == 1
    assert blocked[0]["payload"]["reason_code"] == "tool_unbound"
    assert _events(client, "tool_call_started") == []


def test_permission_requested_then_allow_once_decided(monkeypatch: pytest.MonkeyPatch) -> None:
    client = _patch_java(monkeypatch, FakeEventClient())
    captured: dict[str, str] = {}

    async def _fake_panel(state: Any, *, request_id: str, **kwargs: Any) -> None:
        captured["request_id"] = request_id
        orch.resolve_tool_permission(task_id=1001, request_id=request_id, decision="allow_once")

    monkeypatch.setattr(orch, "_emit_tool_permission_request", _fake_panel)

    decision = run(
        orch._request_tool_permission(
            state=_execute_state(),
            task_id=1001,
            tool="kwey_write",
            args={"path": "a.md"},
            workspace_path="ws",
        )
    )

    assert decision == "allow_once"
    assert captured["request_id"]
    requested = _events(client, "permission_requested")
    decided = _events(client, "permission_decided")
    assert len(requested) == 1 and len(decided) == 1
    assert requested[0]["payload"]["tool"] == "kwey_write"
    assert requested[0]["payload"]["risk"] == "write"
    assert decided[0]["payload"]["decision"] == "allow_once"
    assert requested[0]["semantic_key"].startswith("permission:1001:")
    assert requested[0]["semantic_key"].endswith(":requested")


def test_permission_timeout_emits_decided_timeout_and_returns_deny(monkeypatch: pytest.MonkeyPatch) -> None:
    client = _patch_java(monkeypatch, FakeEventClient())
    _patch_ws(monkeypatch)

    async def _noop_panel(state: Any, **kwargs: Any) -> None:
        return None

    monkeypatch.setattr(orch, "_emit_tool_permission_request", _noop_panel)
    monkeypatch.setattr(orch.settings, "tool_permission_timeout_seconds", 0.01)

    decision = run(
        orch._request_tool_permission(
            state=_execute_state(),
            task_id=1001,
            tool="kwey_write",
            args={"path": "a.md"},
            workspace_path="ws",
        )
    )

    assert decision == "deny"  # 返回语义不变
    decided = _events(client, "permission_decided")
    assert len(decided) == 1
    assert decided[0]["payload"]["decision"] == "timeout"


# ---------------------------------------------------------------------------
# 3) orchestrator：verification_result / completion_decided
# ---------------------------------------------------------------------------


def test_write_verification_failure_emits_result_and_blocks_completion(monkeypatch: pytest.MonkeyPatch) -> None:
    client = _patch_java(monkeypatch, FakeEventClient())
    _patch_ws(monkeypatch)
    handler = _SpyHandler(
        ToolResult(tool="file_write", ok=True, data={"path": "ws/a.txt", "size": 3}, message="ok", elapsed_ms=2)
    )
    registry = ToolRegistry((_file_write_spec(handler),))
    monkeypatch.setattr("app.tools.registry.get_tool_registry", lambda: registry)

    async def _fake_verify(*args: Any, **kwargs: Any) -> VerificationResult:
        return VerificationResult("file_write", "failed", "read_back 内容不一致")

    monkeypatch.setattr(orch, "verify_tool_result_async", _fake_verify)
    _patch_model(
        monkeypatch,
        [_ai_tool_call("file_write", {"path": "a.txt", "content": "abc"}), _ai_text("已完成")],
    )

    out = run(orch.execute_node(_execute_state(tool_code="file_write")))

    verification = _events(client, "verification_result")
    assert len(verification) == 1
    assert verification[0]["payload"] == {
        "step_order": 1,
        "tool": "file_write",
        "tool_call_id": "call_1",
        "mode": "write",
        "status": "failed",
        "blocks_completion": True,
        # R-11P：证据卡消费的 additive 字段（旧字段保持不变）
        "reason": "read_back 内容不一致",
        "evidence": None,
    }
    completion = _events(client, "completion_decided")
    assert len(completion) == 1
    assert completion[0]["payload"] == {"completed": False, "blockers_count": 1}
    assert "未闭环的写后校验" in out["final_output"]
    assert out["verification_blockers"][0]["tool"] == "file_write"


def test_verified_write_emits_completion_true(monkeypatch: pytest.MonkeyPatch) -> None:
    client = _patch_java(monkeypatch, FakeEventClient())
    _patch_ws(monkeypatch)
    handler = _SpyHandler(
        ToolResult(tool="file_write", ok=True, data={"path": "ws/a.txt", "size": 3}, message="ok", elapsed_ms=2)
    )
    monkeypatch.setattr("app.tools.registry.get_tool_registry", lambda: ToolRegistry((_file_write_spec(handler),)))

    async def _fake_verify(*args: Any, **kwargs: Any) -> VerificationResult:
        return VerificationResult("file_write", "verified", "复核通过")

    monkeypatch.setattr(orch, "verify_tool_result_async", _fake_verify)
    _patch_model(
        monkeypatch,
        [_ai_tool_call("file_write", {"path": "a.txt", "content": "abc"}), _ai_text("已完成")],
    )

    run(orch.execute_node(_execute_state(tool_code="file_write")))

    completion = _events(client, "completion_decided")
    assert completion[-1]["payload"] == {"completed": True, "blockers_count": 0}
    assert _events(client, "verification_result")[0]["payload"]["status"] == "verified"


def test_no_tool_task_emits_completion_true(monkeypatch: pytest.MonkeyPatch) -> None:
    client = _patch_java(monkeypatch, FakeEventClient())
    _patch_ws(monkeypatch)
    monkeypatch.setattr("app.tools.registry.get_tool_registry", lambda: ToolRegistry(()))
    _patch_model(monkeypatch, [_ai_text("直接回答")])

    run(orch.execute_node(_execute_state()))

    completion = _events(client, "completion_decided")
    assert len(completion) == 1
    assert completion[0]["payload"] == {"completed": True, "blockers_count": 0}
    assert completion[0]["semantic_key"] == "completion:1001:run-1"


# ---------------------------------------------------------------------------
# 4) orchestrator：checkpoint_saved / checkpoint_resumed / error_raised
# ---------------------------------------------------------------------------


class _SnapshotGraph:
    """Fake graph：aget_state 返回带 checkpoint_id 的快照；可配置抛出。"""

    def __init__(self, *, checkpoint_ids: Optional[list[Optional[str]]] = None, raise_state: bool = False) -> None:
        self._checkpoint_ids = list(checkpoint_ids or [])
        self.raise_state = raise_state
        self.state_calls = 0

    async def aget_state(self, config: Any) -> Any:
        self.state_calls += 1
        if self.raise_state:
            raise RuntimeError("no checkpoint")
        checkpoint_id = self._checkpoint_ids.pop(0) if self._checkpoint_ids else None
        return SimpleNamespace(
            config={"configurable": {"thread_id": "sess-1", "checkpoint_id": checkpoint_id}}
        )


def test_checkpoint_saved_uses_checkpoint_id_or_stable_fallback(monkeypatch: pytest.MonkeyPatch) -> None:
    client = _patch_java(monkeypatch, FakeEventClient())
    ctx = _ctx()
    config = {"configurable": {"thread_id": "sess-1"}}

    run(
        orch._emit_checkpoint_saved(
            ctx=ctx,
            graph=_SnapshotGraph(checkpoint_ids=["ckpt-1"]),
            config=config,
            thread_id="sess-1",
            node="await_confirmation",
            seq_hint="plan",
        )
    )
    run(
        orch._emit_checkpoint_saved(
            ctx=ctx,
            graph=_SnapshotGraph(raise_state=True),
            config=config,
            thread_id="sess-1",
            node="await_confirmation",
            seq_hint="plan",
        )
    )

    saved = _events(client, "checkpoint_saved")
    assert len(saved) == 2
    assert saved[0]["semantic_key"] == "checkpoint:sess-1:ckpt-1:saved"
    assert saved[0]["payload"] == {
        "thread_id": "sess-1",
        "node": "await_confirmation",
        "interrupted": True,
        "checkpoint_id": "ckpt-1",
    }
    # D8：checkpoint_id 不可得 → thread_id + node + seq_hint 的稳定 key（含 task 防跨任务碰撞）
    assert saved[1]["semantic_key"] == "checkpoint:sess-1:task-1001-plan:saved"
    assert saved[1]["payload"]["seq_hint"] == "task-1001-plan"
    assert "checkpoint_id" not in saved[1]["payload"]


def test_checkpoint_resumed_kind_and_stable_key(monkeypatch: pytest.MonkeyPatch) -> None:
    client = _patch_java(monkeypatch, FakeEventClient())
    ctx = _ctx()
    config = {"configurable": {"thread_id": "sess-1"}}

    run(
        orch._emit_checkpoint_resumed(
            ctx=ctx,
            graph=_SnapshotGraph(raise_state=True),
            config=config,
            thread_id="sess-1",
            resume_kind="clarify",
            seq_hint="clarify-abc123",
        )
    )
    run(
        orch._emit_checkpoint_resumed(
            ctx=ctx,
            graph=_SnapshotGraph(checkpoint_ids=["ckpt-2"]),
            config=config,
            thread_id="sess-1",
            resume_kind="plan_confirmation",
            seq_hint="plan",
        )
    )

    resumed = _events(client, "checkpoint_resumed")
    assert len(resumed) == 2
    assert resumed[0]["semantic_key"] == "checkpoint:sess-1:task-1001-clarify-abc123:resumed"
    assert resumed[0]["payload"] == {
        "thread_id": "sess-1",
        "resume_kind": "clarify",
        "seq_hint": "task-1001-clarify-abc123",
    }
    assert resumed[1]["semantic_key"] == "checkpoint:sess-1:ckpt-2:resumed"
    assert resumed[1]["payload"]["resume_kind"] == "plan_confirmation"


def test_run_task_graph_emits_checkpoint_saved_on_plan_interrupt(monkeypatch: pytest.MonkeyPatch) -> None:
    client = _patch_java(monkeypatch, FakeEventClient())

    class _Graph:
        async def ainvoke(self, initial_state: Any, config: Any = None, **kwargs: Any) -> dict[str, Any]:
            return {"__interrupt__": [{"ask": "confirm"}], "plan_steps": []}

        async def aget_state(self, config: Any) -> Any:
            return SimpleNamespace(config={"configurable": {"thread_id": "sess-1", "checkpoint_id": "ckpt-7"}})

    monkeypatch.setattr(orch, "_get_task_graph", lambda: _Graph())

    async def _empty_context(*args: Any, **kwargs: Any) -> list[Any]:
        return []

    async def _noop(*args: Any, **kwargs: Any) -> None:
        return None

    monkeypatch.setattr(orch, "_load_short_term_context", _empty_context)
    monkeypatch.setattr(orch, "_remember_ctx_breadcrumb", _noop)

    async def _park(ctx: Any, result: Any) -> None:
        ctx.waiting_confirmation = True

    monkeypatch.setattr(orch, "_park_for_plan_confirmation", _park)
    monkeypatch.setattr(orch, "_start_run_heartbeat", lambda ctx: None)

    run(orch._run_task_graph(_ctx()))

    saved = _events(client, "checkpoint_saved")
    assert len(saved) == 1
    assert saved[0]["semantic_key"] == "checkpoint:task:1001:ckpt-7:saved"
    assert saved[0]["payload"]["node"] == "await_confirmation"


def test_resume_task_graph_emits_resumed_then_saved_on_reinterrupt(monkeypatch: pytest.MonkeyPatch) -> None:
    client = _patch_java(monkeypatch, FakeEventClient())
    card = {
        "cardId": "clarify-1001-1",
        "round": 1,
        "resumeToken": "clr-1001-r1-abc",
        "status": "awaiting_input",
    }

    class _Graph:
        def __init__(self) -> None:
            self.events_at_resume: list[str] = []
            self.state_calls = 0

        async def ainvoke(self, command: Any, config: Any = None, **kwargs: Any) -> dict[str, Any]:
            self.events_at_resume = [event["event_type"] for event in _events(client)]
            return {"__interrupt__": [{"value": card}]}

        async def aget_state(self, config: Any) -> Any:
            self.state_calls += 1
            checkpoint_id = "ckpt-before" if self.state_calls == 1 else "ckpt-after"
            return SimpleNamespace(config={"configurable": {"thread_id": "sess-1", "checkpoint_id": checkpoint_id}})

    graph = _Graph()
    monkeypatch.setattr(orch, "_get_task_graph", lambda: graph)
    monkeypatch.setattr(orch, "_assert_mandate_active", lambda task_id: None)
    # R-10P 心跳签名新增 user_id/agent_id：桩必须接受关键字，否则恢复链提前异常。
    monkeypatch.setattr(orch, "_start_run_heartbeat_for", lambda *args, **kwargs: None)

    async def _ensure_run(*args: Any, **kwargs: Any) -> None:
        return None

    async def _end_run(*args: Any, **kwargs: Any) -> None:
        return None

    monkeypatch.setattr(steer, "ensure_run", _ensure_run)
    monkeypatch.setattr(steer, "end_run", _end_run)

    run(orch._resume_task_graph(_ctx(), decision={"resumeToken": "clr-1001-r1-abc", "slotPatch": {}}))

    assert graph.events_at_resume == ["checkpoint_resumed"]
    resumed = _events(client, "checkpoint_resumed")
    saved = _events(client, "checkpoint_saved")
    assert len(resumed) == 1 and len(saved) == 1
    assert resumed[0]["payload"]["resume_kind"] == "clarify"
    assert resumed[0]["semantic_key"] == "checkpoint:task:1001:ckpt-before:resumed"
    assert saved[0]["payload"]["node"] == "clarify"
    assert saved[0]["semantic_key"] == "checkpoint:task:1001:ckpt-after:saved"


def test_error_raised_stores_hash_and_length_not_message(monkeypatch: pytest.MonkeyPatch) -> None:
    client = _patch_java(monkeypatch, FakeEventClient())
    _patch_ws(monkeypatch)

    async def _noop(*args: Any, **kwargs: Any) -> None:
        return None

    monkeypatch.setattr(orch, "_emit_agent_status_with_pet", _noop)
    monkeypatch.setattr(orch, "_emit_persistent_notify", _noop)
    monkeypatch.setattr(orch, "_emit_tts_request_for", _noop)

    exc = ApiError(ErrorCode.INTERNAL_ERROR, "secret-body-绝不应入库", http_status=500)
    run(orch._handle_task_error(_ctx(), exc))

    errors = _events(client, "error_raised")
    assert len(errors) == 1
    payload = errors[0]["payload"]
    assert payload["phase"] == "execute"
    assert payload["error_class"] == "ApiError"
    assert payload["error_code"] == ErrorCode.INTERNAL_ERROR
    assert payload["message_chars"] == len(str(exc))
    assert payload["message_sha256"] == hashlib.sha256(str(exc).encode("utf-8")).hexdigest()
    assert "secret-body-绝不应入库" not in json.dumps(errors[0], ensure_ascii=False)


# ---------------------------------------------------------------------------
# 5) clarify：requested / resumed / degraded
# ---------------------------------------------------------------------------


class _FakeRedis:
    def __init__(self) -> None:
        self.store: dict[str, Any] = {}

    async def set(self, key: str, value: Any, nx: bool = False, ex: Optional[int] = None) -> Any:
        if nx and key in self.store:
            return None
        self.store[key] = value
        return True

    async def get(self, key: str) -> Any:
        return self.store.get(key)

    async def setex(self, key: str, ttl: int, value: Any) -> bool:
        self.store[key] = value
        return True

    async def incr(self, key: str) -> int:
        self.store[key] = int(self.store.get(key) or 0) + 1
        return int(self.store[key])

    async def decr(self, key: str) -> int:
        self.store[key] = int(self.store.get(key) or 0) - 1
        return int(self.store[key])

    async def delete(self, key: str) -> int:
        self.store.pop(key, None)
        return 1


class _ClarifyHarness:
    def __init__(self, decisions: list[Any]) -> None:
        self.redis = _FakeRedis()
        self.decisions = list(decisions)
        self.interrupts: list[dict[str, Any]] = []
        self.emitted: list[dict[str, Any]] = []
        self.parked = 0
        self.persisted: list[dict[str, Any]] = []

    async def emit_message(self, state: Any, *, role: str, content: str, metadata: Any = None) -> None:
        self.emitted.append({"role": role, "content": content, "metadata": metadata})

    def interrupt(self, payload: dict[str, Any]) -> Any:
        self.interrupts.append(payload)
        if not self.decisions:
            raise AssertionError("未预期的 interrupt")
        return self.decisions.pop(0)

    async def memory_lookup(self, state: Any, gap: Any) -> None:
        return None

    async def write_memory(self, record: Any) -> int:
        return 1

    async def report_memory(self, payload: dict[str, Any]) -> dict[str, Any]:
        return {"code": 200, "data": 1}

    def schedule(self, context: Any, decision: Any) -> None:
        return None

    async def notify_parked(self, state: Any) -> None:
        self.parked += 1

    async def persist_message(self, payload: dict[str, Any]) -> None:
        self.persisted.append(payload)

    @property
    def deps(self) -> "clarify.ClarifyDeps":
        return clarify.ClarifyDeps(
            emit_message=self.emit_message,
            interrupt=self.interrupt,
            get_redis=lambda: self.redis,
            memory_lookup=self.memory_lookup,
            write_agent_memory=self.write_memory,
            report_global_memory=self.report_memory,
            schedule_resume=self.schedule,
            notify_parked=self.notify_parked,
            persist_message=self.persist_message,
        )


def _clarify_state() -> dict[str, Any]:
    return {
        "task_id": 1001,
        "agent_id": 1,
        "user_id": 7,
        "session_id": "sess-1",
        "run_id": "run-1",
        "clarify_criteria": [{"slot": "target_dir", "label": "目标目录", "kind": "absolute_path"}],
        "clarify_draft": {},
    }


def test_clarify_emits_requested_and_resumed(monkeypatch: pytest.MonkeyPatch) -> None:
    client = _patch_java(monkeypatch, FakeEventClient())
    harness = _ClarifyHarness(decisions=[{"slotPatch": {"target_dir": "D:/work"}}])

    out = run(clarify.clarify_node(_clarify_state(), deps=harness.deps))

    assert out["clarify_need"] is False
    requested = _events(client, "clarify_requested")
    resumed = _events(client, "clarify_resumed")
    assert len(requested) == 1 and len(resumed) == 1
    assert requested[0]["payload"]["card_id"] == "clarify-1001-1"
    assert requested[0]["payload"]["round"] == 1
    assert requested[0]["payload"]["message_id"] == ""  # D7 落库未接线：不伪造 message_id
    assert resumed[0]["payload"]["decision_kind"] == "answer"
    assert resumed[0]["payload"]["message_id"] == ""
    assert resumed[0]["payload"]["resume_token_hash"]
    assert "D:/work" not in json.dumps(resumed[0], ensure_ascii=False)  # 不存回答正文
    assert _events(client, "clarify_degraded") == []


def test_clarify_degrades_after_max_rounds_and_emits_degraded(monkeypatch: pytest.MonkeyPatch) -> None:
    client = _patch_java(monkeypatch, FakeEventClient())
    harness = _ClarifyHarness(
        decisions=[{"slotPatch": {"target_dir": ""}}, {"slotPatch": {"target_dir": ""}}]
    )

    out = run(clarify.clarify_node(_clarify_state(), deps=harness.deps))

    assert out["clarify_degraded"] is True
    assert len(_events(client, "clarify_requested")) == 2
    assert len(_events(client, "clarify_resumed")) == 2
    degraded = _events(client, "clarify_degraded")
    assert len(degraded) == 1
    assert degraded[0]["payload"] == {
        "card_id": "clarify-1001-2",
        "round": 2,
        "reason_code": "max_rounds",
    }


# ---------------------------------------------------------------------------
# 6) steer：submitted / applied / dropped / rejected
# ---------------------------------------------------------------------------


def _steer_deps(running: bool = True) -> Any:
    redis = _FakeRedis()
    return steer.SteerDeps(
        get_redis=lambda: redis,
        emit_message=_noop_emit,
        is_running=lambda task_id: running,
        now=lambda: 100.0,
    )


async def _noop_emit(state: Any, *, role: str, content: str, metadata: Any) -> None:
    return None


def test_steer_submitted_applied_dropped(monkeypatch: pytest.MonkeyPatch) -> None:
    client = _patch_java(monkeypatch, FakeEventClient())
    deps = _steer_deps()

    run(steer.ensure_run(1001, run_id="run-1", session_id="sess-1", deps=deps))
    result = run(
        steer.submit_steer(
            task_id=1001,
            client_message_id="cm-1",
            queue_id="q-1",
            version=1,
            payload={"text": "补充：先做 A"},
            session_id="sess-1",
            deps=deps,
        )
    )
    assert result["accepted"] is True

    items = run(steer.inject_at_boundary({"task_id": 1001}, task_id=1001, step_order=2, deps=deps))
    assert len(items) == 1
    run(steer.end_run(1001, deps=deps))

    submitted = _events(client, "steer_submitted")
    applied = _events(client, "steer_applied")
    assert len(submitted) == 1 and len(applied) == 1
    assert submitted[0]["payload"] == {
        "client_message_id": "cm-1",
        "queue_id": "q-1",
        "accepted": True,
    }
    assert applied[0]["payload"] == {
        "queue_id": "q-1",
        "client_message_id": "cm-1",
        "at_step": 2,
    }
    assert applied[0]["semantic_key"] == "steer:1001:q-1:applied:2"
    assert _events(client, "steer_dropped") == []  # 已注入，不产生 dropped


def test_steer_rejected_when_not_running_and_limit(monkeypatch: pytest.MonkeyPatch) -> None:
    client = _patch_java(monkeypatch, FakeEventClient())

    result = run(
        steer.submit_steer(
            task_id=1001,
            client_message_id="cm-x",
            queue_id="q-x",
            version=1,
            payload={"text": "hi"},
            deps=_steer_deps(running=False),
        )
    )
    assert result["accepted"] is False
    rejected = _events(client, "steer_rejected")
    assert len(rejected) == 1
    assert rejected[0]["payload"]["reason_code"] == "run_not_active"

    deps = _steer_deps()
    run(steer.ensure_run(1001, run_id="run-1", deps=deps))
    for index in range(1, 7):
        run(
            steer.submit_steer(
                task_id=1001,
                client_message_id=f"cm-{index}",
                queue_id=f"q-{index}",
                version=1,
                payload={"text": f"hi-{index}"},
                deps=deps,
            )
        )
    rejected = _events(client, "steer_rejected")
    assert len(rejected) == 2
    assert rejected[-1]["payload"]["reason_code"] == "max_steer_per_run"
    assert len(_events(client, "steer_submitted")) == 5


def test_steer_end_run_drops_uninjected_and_emits_dropped(monkeypatch: pytest.MonkeyPatch) -> None:
    client = _patch_java(monkeypatch, FakeEventClient())
    deps = _steer_deps()

    run(steer.ensure_run(1001, run_id="run-1", deps=deps))
    run(
        steer.submit_steer(
            task_id=1001,
            client_message_id="cm-1",
            queue_id="q-1",
            version=1,
            payload={"text": "hi"},
            deps=deps,
        )
    )
    outcome = run(steer.end_run(1001, deps=deps))

    assert outcome["degraded"] == ["q-1"]
    dropped = _events(client, "steer_dropped")
    assert len(dropped) == 1
    assert dropped[0]["payload"] == {"queue_id": "q-1", "reason_code": "run_ended"}


# ---------------------------------------------------------------------------
# 7) 失败注入：事件端点故障不改变工具/任务结果
# ---------------------------------------------------------------------------


def test_event_endpoint_failure_does_not_break_tool_loop(monkeypatch: pytest.MonkeyPatch) -> None:
    client = _patch_java(monkeypatch, FakeEventClient(fail_times=100))
    _patch_ws(monkeypatch)
    handler = _SpyHandler(ToolResult(tool="file_search", ok=True, data=[], message="ok", elapsed_ms=1))
    monkeypatch.setattr("app.tools.registry.get_tool_registry", lambda: ToolRegistry((_file_search_spec(handler),)))
    _patch_model(monkeypatch, [_ai_tool_call("file_search", {"path": "ws", "pattern": "*"}), _ai_text("任务完成")])

    out = run(orch.execute_node(_execute_state()))

    assert len(handler.calls) == 1
    assert out["final_output"] == "任务完成"
    assert out["verification_blockers"] == []
    # 事件批次确实被尝试发送过（失败被吞掉，不改变任务结果）
    assert len(client.batches) >= 2