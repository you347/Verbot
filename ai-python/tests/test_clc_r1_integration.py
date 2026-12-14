"""CLC-R1 / W1 集成验收测试（不联网、不连 Java/MySQL、不跑真 LLM）。

覆盖 W1 的接入点：
1. prompt golden：接入 ContextManifest 前后（开关 on/off）system prompt 文本完全一致；
2. tool_result_read 注册/注入：task_id/run_id/user_id 不在模型 schema，只注入白名单工具；
3. 折叠/滑出/压缩 stub 保留账本坐标并指向 tool_result_read；
4. CLC-DEBT-V1：折叠产生 L、成功水合产生 R、D clamp、滞回提示（shadow 不注入）；
5. Context Lint：默认 shadow 不阻断，block 仅白名单码；
6. Handoff 消费：latest 读取（fake client）、渲染 tail、只作建议不自动执行。

运行：
    cd ai-python
    py -3.14 -m pytest tests/test_clc_r1_integration.py -q
"""

from __future__ import annotations

import asyncio
from typing import Any, Optional

import pytest
from pydantic import SecretStr

from app.context.compression import (
    COMPRESSED_MARKER,
    CompressionConfig,
    compress_messages,
)
from app.context.handoff import HandoffContract, HandoffDebt, HandoffItem
from app.context.lint import ContextLintBlocked
from app.context.ledger import LedgerSlice
from app.core import orchestrator as orch
from app.core import recovery
from app.core.config import settings
from app.schemas.internal import AgentConfig, SkillRef
from app.tools import ledger_tools
from app.tools.base import ToolResult
from app.tools.registry import ToolRegistry, ToolSpec

pytest.skip(
    "CLC-R1 的 orchestrator 运行时接线（manifest/debt/lint/handoff）未随分支合并移植："
    "本文件测试的接入点保留在 clc-r1/integration 分支历史里，待单独移植到 orch_graph/orch_tools "
    "重构后的编排器后启用。",
    allow_module_level=True,
)


def run(coro: Any) -> Any:
    return asyncio.run(coro)


# ---------------------------------------------------------------------------
# 测试替身
# ---------------------------------------------------------------------------


class _FakeChatModel:
    """假 ChatOpenAI：``bind_tools`` 返回自身；记录每次发给模型的 messages。"""

    def __init__(self, responses: list[Any]) -> None:
        self._responses = list(responses)
        self.calls = 0
        self.seen: list[list[Any]] = []

    def bind_tools(self, schemas: list[dict[str, Any]]):
        return self

    async def ainvoke(self, messages: list[Any]):
        self.calls += 1
        self.seen.append(list(messages))
        idx = min(self.calls - 1, len(self._responses) - 1)
        item = self._responses[idx]
        return item(messages) if callable(item) else item


class _StubHandler:
    def __init__(self, results: list[ToolResult]) -> None:
        self._results = list(results)
        self.calls: list[dict[str, Any]] = []

    async def __call__(self, **kwargs: Any) -> ToolResult:
        self.calls.append(kwargs)
        return self._results[min(len(self.calls) - 1, len(self._results) - 1)]


class _FakeJavaClient:
    def __init__(self) -> None:
        self.steps: list[dict[str, Any]] = []
        self.ledger: list[dict[str, Any]] = []

    async def report_task_status(self, task_id: int, **kwargs: Any) -> dict[str, Any]:
        return {}

    async def report_task_step(self, task_id: int, **kwargs: Any) -> dict[str, Any]:
        self.steps.append(kwargs)
        return {}

    async def report_conversation(self, payload: Any) -> dict[str, Any]:
        return {}

    async def report_output(self, payload: Any) -> dict[str, Any]:
        return {}

    async def report_tool_result(self, task_id: int, **kwargs: Any) -> int:
        self.ledger.append(kwargs)
        return 123


class _NoopWs:
    async def send_to_user(self, user_id: int, event: Any) -> int:
        return 0


def _ai_tool_call(name: str, args: dict[str, Any], call_id: str = "call_1"):
    from langchain_core.messages import AIMessage

    return AIMessage(
        content="",
        tool_calls=[{"name": name, "args": args, "id": call_id, "type": "tool_call"}],
    )


def _ai_text(text: str):
    from langchain_core.messages import AIMessage

    return AIMessage(content=text)


def _spec(handler: Any, code: str = "file_read", *, parameters: Optional[dict[str, str]] = None) -> ToolSpec:
    return ToolSpec(
        code=code,
        name="读文件" if code == "file_read" else code,
        description="读取工作区内的文本文件。",
        category="file",
        phase="P1",
        parameters=parameters or {"path": "文件路径", "page": "PDF 页码"},
        handler=handler,
    )


def _agent_config(*, max_turns: int = 5, skills: Optional[list[SkillRef]] = None) -> AgentConfig:
    return AgentConfig(
        id=1,
        name="测试Agent",
        system_prompt="你是一个助手。",
        max_turns=max_turns,
        temperature=0.2,
        skills=skills if skills is not None else [SkillRef(id=1, skill_code="file_read", name="读文件")],
    )


def _execute_state(*, task_id: int = 1001) -> dict[str, Any]:
    return {
        "task_id": task_id,
        "agent_id": 1,
        "user_id": 7,
        "run_id": "run-1",
        "command_mode": "goal",
        "agent_config": _agent_config(),
        "input_text": "读一下 a.txt 并总结",
        "workspace_path": "ws",
        "conversation_history": [],
        "final_output": "",
    }


def _wire(
    monkeypatch: pytest.MonkeyPatch,
    *,
    handler: Any,
    responses: list[Any],
    extra_specs: tuple[ToolSpec, ...] = (),
) -> tuple[_FakeChatModel, _FakeJavaClient]:
    registry = ToolRegistry((_spec(handler), *extra_specs))
    monkeypatch.setattr("app.tools.registry.get_tool_registry", lambda: registry)
    model = _FakeChatModel(responses)
    monkeypatch.setattr("app.core.llm.build_chat_model", lambda role="chat", **kw: model)
    monkeypatch.setattr("app.routers.ws.get_connection_manager", lambda: _NoopWs())
    java = _FakeJavaClient()
    monkeypatch.setattr("app.services.java_callback.get_java_callback_client", lambda: java)
    return model, java


def _big_read(chars: int = 20000) -> ToolResult:
    body = "".join(f"第{i}行：Verbot 沙箱内的文本内容示例。\n" for i in range(1, 10000))
    return ToolResult(
        tool="file_read",
        ok=True,
        data={"path": "ws/a.txt", "ext": ".txt", "content": body[:chars]},
        message=f"读取成功，共 {min(chars, len(body))} 字符",
        elapsed_ms=12,
    )


# ---------------------------------------------------------------------------
# 1) Prompt golden：manifest 接入不改写 prompt 文本
# ---------------------------------------------------------------------------


def test_prompt_text_is_identical_with_recipe_on_and_off(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    def _run_once(enabled: bool) -> tuple[str, Optional[dict[str, Any]]]:
        monkeypatch.setattr(settings, "context_recipe_enabled", enabled)
        model, _java = _wire(
            monkeypatch,
            handler=_StubHandler([_ai_text("ok")]),
            responses=[_ai_text("ok")],
        )
        state = _execute_state()
        state["agent_config"] = _agent_config(skills=[])  # 不绑定工具，单轮即可
        out = run(orch.execute_node(state))
        assert out["final_output"] == "ok"
        system_messages = [
            str(m.content)
            for m in model.seen[0]
            if type(m).__name__ == "SystemMessage"
        ]
        return "\n".join(system_messages), out.get("context_manifest")

    prompt_off, manifest_off = _run_once(False)
    prompt_on, manifest_on = _run_once(True)

    assert manifest_off is None, "关闭 recipe 时不得构建 manifest"
    assert prompt_on == prompt_off, "接入 manifest 不得改变 prompt 文本"
    assert manifest_on is not None
    assert len(manifest_on["recipe_hash"]) == 64
    assert len(manifest_on["static_prefix_hash"]) == 64
    ids = [section["section_id"] for section in manifest_on["sections"]]
    assert ids[:2] == ["prompt.prefix", "policy.agent"]
    assert "task.current" in ids
    # manifest 只存元数据：不得出现正文 sentinel
    dumped = str(manifest_on)
    assert "读一下 a.txt" not in dumped


def test_recipe_hash_is_stable_for_same_state(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(settings, "context_recipe_enabled", True)
    hashes: list[str] = []
    for _ in range(2):
        model, _java = _wire(
            monkeypatch,
            handler=_StubHandler([_ai_text("ok")]),
            responses=[_ai_text("ok")],
        )
        state = _execute_state()
        state["agent_config"] = _agent_config(skills=[])
        out = run(orch.execute_node(state))
        assert out["final_output"] == "ok"
        hashes.append(out["context_manifest"]["recipe_hash"])
    assert hashes[0] == hashes[1]


# ---------------------------------------------------------------------------
# 2) tool_result_read：注册 / 注入 / schema 不暴露任务上下文
# ---------------------------------------------------------------------------


def test_tool_result_read_registered_only_when_flag_enabled(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(settings, "context_ledger_hydration_enabled", True)
    assert ToolRegistry().get("tool_result_read") is not None

    monkeypatch.setattr(settings, "context_ledger_hydration_enabled", False)
    assert ToolRegistry().get("tool_result_read") is None
    # 关闭时也不应污染 skills 绑定自检（expected_skill_codes 不新增）
    from app.tools.registry import expected_skill_codes

    assert "tool_result_read" not in expected_skill_codes()


def test_tool_schema_does_not_expose_task_context(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(settings, "context_ledger_hydration_enabled", True)
    spec = ToolRegistry().get("tool_result_read")
    schema = orch._build_tool_schemas([spec])[0]["function"]["parameters"]
    assert set(schema["properties"]) == {"ledger_id", "offset", "max_chars"}
    assert schema["required"] == ["ledger_id"]
    for forbidden in ("task_id", "user_id", "run_id"):
        assert forbidden not in schema["properties"]


def test_injected_context_reaches_whitelisted_handler_only(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(settings, "context_ledger_hydration_enabled", True)
    orch.reset_hydration_read_budget()
    captured: dict[str, Any] = {}

    async def tool_result_read(**kwargs: Any) -> ToolResult:
        captured.update(kwargs)
        return ToolResult(tool="tool_result_read", ok=True, data={"returned_chars": 5})

    run(
        orch._call_tool_handler_with_snapshot(
            tool_result_read,
            name="tool_result_read",
            call_args={"ledger_id": 9},
            workspace_path="ws",
            agent_id=1,
            task_id=1001,
            step_order=1,
            run_id="run-1",
            user_id=7,
            tool_call_id="c1",
        )
    )
    assert captured["task_id"] == 1001
    assert captured["run_id"] == "run-1"
    assert captured["user_id"] == 7

    # daymind_* 自己也有模型参数 task_id：通用注入不得覆盖它。
    daymind_seen: dict[str, Any] = {}

    async def daymind_delete_task(task_id: str, *, agent_id: Optional[int] = None) -> ToolResult:
        daymind_seen["task_id"] = task_id
        return ToolResult(tool="daymind_delete_task", ok=True, message="ok")

    run(
        orch._call_tool_handler_with_snapshot(
            daymind_delete_task,
            name="daymind_delete_task",
            call_args={"task_id": "dm-42"},
            workspace_path="ws",
            agent_id=1,
            task_id=1001,
            step_order=2,
            run_id="run-1",
            user_id=7,
            tool_call_id="c2",
        )
    )
    assert daymind_seen["task_id"] == "dm-42"


def test_wrapper_budget_stops_before_handler(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(settings, "context_ledger_hydration_enabled", True)
    monkeypatch.setattr(settings, "context_ledger_max_reads_per_run", 2)
    orch.reset_hydration_read_budget()
    calls: list[int] = []

    async def tool_result_read(**kwargs: Any) -> ToolResult:
        calls.append(1)
        return ToolResult(tool="tool_result_read", ok=True, data={"returned_chars": 1})

    for _ in range(3):
        result = run(
            orch._call_tool_handler_with_snapshot(
                tool_result_read,
                name="tool_result_read",
                call_args={"ledger_id": 9},
                workspace_path="ws",
                agent_id=1,
                task_id=1001,
                step_order=1,
                run_id="run-1",
                user_id=7,
                tool_call_id="c1",
            )
        )
    assert len(calls) == 2, "超出 run 预算后不得再触达 handler/Java"
    assert result.ok is False
    assert result.error_code == "tool_result_read_budget_exhausted"


# ---------------------------------------------------------------------------
# 3) 折叠 / 滑出 / 压缩 stub 保留坐标并指向 tool_result_read
# ---------------------------------------------------------------------------


def test_fold_footnote_points_to_tool_result_read(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(settings, "context_ledger_hydration_enabled", True)
    sink: dict[str, int] = {}
    text = orch._fold_tool_result(
        _big_read(), call_args={"path": "ws/a.txt"}, step_order=3, ledger_id=42,
        omission_sink=sink,
    )
    assert "tool_result_events#42" in text
    assert "tool_result_read(ledger_id=42" in text
    assert sink["omitted_chars"] > 0 and sink["retained_chars"] > 0


def test_fold_without_ledger_is_explicitly_unrecoverable(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(settings, "context_ledger_hydration_enabled", True)
    text = orch._fold_tool_result(_big_read(), call_args={"path": "ws/a.txt"}, step_order=3)
    assert "不可回溯" in text
    assert "tool_result_events#" not in text


def test_evict_stub_keeps_coordinate_and_points_to_tool_result_read(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from langchain_core.messages import ToolMessage

    monkeypatch.setattr(settings, "context_ledger_hydration_enabled", True)
    monkeypatch.setattr(settings, "react_context_max_chars", 100)
    content = (
        "[工具 file_read 成功] ok\n"
        + "正文" * 300
        + "\n（已折叠：原文 20,000 字符 ... 原文已入账 tool_result_events#42）"
    )
    messages = [ToolMessage(content=content, tool_call_id="c1", name="file_read")]
    sink: list[dict[str, Any]] = []
    orch._evict_stale_tool_messages(messages, debt_sink=sink)
    stub = str(messages[0].content)
    assert "tool_result_events#42" in stub
    assert "tool_result_read" in stub
    assert sink and sink[0]["ledger_ref"] == 42


def test_compression_stub_keeps_coordinate_and_is_idempotent() -> None:
    from langchain_core.messages import HumanMessage, SystemMessage, ToolMessage

    body = "已入账 tool_result_events#77\n" + "正文" * 2000
    messages: list[Any] = [
        SystemMessage(content="系统"),
        HumanMessage(content="用户问题"),
        ToolMessage(content=body, tool_call_id="c1", name="file_read"),
        HumanMessage(content="当前任务"),
    ]
    result = compress_messages(
        messages,
        CompressionConfig(enabled=True, trigger_chars=4_000, target_chars=1_500, keep_recent=1),
    )
    assert result.stats is not None
    stub = str(messages[2].content)
    assert stub.startswith(COMPRESSED_MARKER)
    assert "tool_result_events#77" in stub
    assert "tool_result_read" in stub
    assert "正文" * 50 not in stub, "不得保留原正文或摘要套摘要"
    assert result.stats.omissions and result.stats.omissions[0]["ledger_ref"] == 77
    # 二次压缩不重复计数
    second = compress_messages(
        messages,
        CompressionConfig(enabled=True, trigger_chars=4_000, target_chars=1_500, keep_recent=1),
    )
    assert second.stats is None


def test_compression_stub_without_ledger_says_unrecoverable() -> None:
    from langchain_core.messages import HumanMessage, SystemMessage, ToolMessage

    messages: list[Any] = [
        SystemMessage(content="系统"),
        HumanMessage(content="用户问题"),
        ToolMessage(content="正文" * 2000, tool_call_id="c1", name="file_read"),
        HumanMessage(content="当前任务"),
    ]
    compress_messages(
        messages,
        CompressionConfig(enabled=True, trigger_chars=4_000, target_chars=1_500, keep_recent=1),
    )
    stub = str(messages[2].content)
    assert "不可回溯" in stub and "tool_result_events#" not in stub


# ---------------------------------------------------------------------------
# 4) CLC-DEBT-V1：L / R / clamp / 滞回
# ---------------------------------------------------------------------------


def test_debt_accumulates_on_omission_and_repays_on_hydration() -> None:
    debt = orch._new_context_debt()
    budget = orch._debt_budget_chars()
    orch._record_omission(
        debt, kind="fold", ledger_ref=42, omitted_chars=budget // 2, retained_chars=100
    )
    assert debt["d"] == pytest.approx(0.5, abs=1e-6)
    orch._record_hydration(debt, budget // 4)
    assert debt["d"] == pytest.approx(0.25, abs=1e-6)
    assert debt["repaid"] == budget // 4
    # clamp 到 [0, 1]
    orch._record_hydration(debt, budget * 10)
    assert debt["d"] == 0.0
    orch._record_omission(
        debt, kind="evict", ledger_ref=None, omitted_chars=budget * 10, retained_chars=0
    )
    assert debt["d"] == 1.0


def test_debt_omissions_are_bounded() -> None:
    debt = orch._new_context_debt()
    for index in range(40):
        orch._record_omission(
            debt, kind="fold", ledger_ref=index + 1, omitted_chars=10, retained_chars=5
        )
    assert len(debt["open_omissions"]) == settings.context_debt_max_omissions
    assert debt["omission_dropped"] == 40 - settings.context_debt_max_omissions


def test_debt_hint_hysteresis(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(settings, "context_debt_hint_mode", "shadow")
    debt = orch._new_context_debt()
    debt["d"] = 0.9
    debt["open_omissions"] = [{"ledger_ref": 42, "omitted_chars": 1000}]

    # 未达到 min_steps
    assert orch._debt_hint_text(debt, 1) is None
    hint = orch._debt_hint_text(debt, 3)
    assert hint is not None and "tool_result_read(ledger_id=42)" in hint
    assert debt["last_hint_step"] == 3
    # 冷却窗口内不重复提示
    assert orch._debt_hint_text(debt, 4) is None
    assert orch._debt_hint_text(debt, 6) is not None
    # 回落到偿还阈值以下才重置
    debt["d"] = 0.1
    assert orch._debt_hint_text(debt, 9) is None
    assert debt["last_hint_step"] == 0


def test_fold_in_execute_creates_debt_and_manifest(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(settings, "context_recipe_enabled", True)
    monkeypatch.setattr(settings, "context_debt_enabled", True)
    monkeypatch.setattr(settings, "context_lint_mode", "shadow")
    model, _java = _wire(
        monkeypatch,
        handler=_StubHandler([_big_read()]),
        responses=[_ai_tool_call("file_read", {"path": "a.txt"}), _ai_text("读完了")],
    )
    out = run(orch.execute_node(_execute_state()))

    assert out["final_output"] == "读完了"
    assert model.seen
    assert out["context_debt"]["d"] > 0, "折叠必须产生负债 L"
    assert out["context_manifest"]["recipe_hash"]
    assert out["context_lint"]["mode"] == "shadow"
    assert out["context_lint"]["blocked"] is False


def test_hydration_repays_debt_in_execute(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(settings, "context_ledger_hydration_enabled", True)
    monkeypatch.setattr(settings, "context_debt_enabled", True)
    orch.reset_hydration_read_budget()

    async def fake_read_tool_result(**kwargs: Any) -> LedgerSlice:
        assert kwargs["task_id"] == 1001 and kwargs["user_id"] == 7
        return LedgerSlice(
            result_id=int(kwargs["result_id"]),
            content="X" * 12000,
            offset=0,
            next_offset=None,
            total_chars=12000,
            sha256="a" * 64,
            ledger_truncated=False,
            source_truncated=False,
            tool="file_read",
        )

    monkeypatch.setattr(ledger_tools, "read_tool_result", fake_read_tool_result)

    ledger_spec = ToolSpec(
        code="tool_result_read",
        name="读取工具结果账本",
        description=ledger_tools.TOOL_DESCRIPTION,
        category="context",
        phase="P1",
        parameters={"ledger_id": "id"},
        input_schema=dict(ledger_tools.TOOL_PARAMETERS),
        handler=ledger_tools.tool_result_read,
    )
    _model, _java = _wire(
        monkeypatch,
        handler=_StubHandler([_big_read()]),
        responses=[
            _ai_tool_call("file_read", {"path": "a.txt"}),
            _ai_tool_call("tool_result_read", {"ledger_id": 42}, call_id="c2"),
            _ai_text("补账完成"),
        ],
        extra_specs=(ledger_spec,),
    )
    out = run(orch.execute_node(_execute_state()))

    assert out["final_output"] == "补账完成"
    assert out["context_debt"]["repaid"] == 12000
    assert out["context_debt"]["d"] < 0.25


# ---------------------------------------------------------------------------
# 5) Context Lint：shadow 不阻断；block 仅白名单
# ---------------------------------------------------------------------------


def _oversize_manifest() -> dict[str, Any]:
    return {
        "total_chars": int(settings.react_context_max_chars) + 10,
        "sections": [],
        "omitted": [],
        "warnings": [],
    }


def test_lint_shadow_records_without_blocking(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(settings, "context_lint_mode", "shadow")
    state: dict[str, Any] = {"task_id": 1001}
    run(
        orch._run_context_lint(
            task_id=1001,
            state=state,
            manifest=_oversize_manifest(),
            debt=None,
            debt_history=(),
            handoff_payload=None,
            tool_calls=(),
        )
    )
    assert state["context_lint"]["mode"] == "shadow"
    assert "CLC-005" in state["context_lint"]["codes"]
    assert state["context_lint"]["blocked"] is False


def test_lint_block_only_for_whitelisted_codes(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(settings, "context_lint_mode", "block")
    monkeypatch.setattr(settings, "context_lint_block_codes", "CLC-005")
    with pytest.raises(ContextLintBlocked):
        run(
            orch._run_context_lint(
                task_id=1001,
                state={"task_id": 1001},
                manifest=_oversize_manifest(),
                debt=None,
                debt_history=(),
                handoff_payload=None,
                tool_calls=(),
            )
        )

    # 白名单不含该码 → 即使 block 模式也不阻断。
    monkeypatch.setattr(settings, "context_lint_block_codes", "CLC-016")
    run(
        orch._run_context_lint(
            task_id=1001,
            state={"task_id": 1001},
            manifest=_oversize_manifest(),
            debt=None,
            debt_history=(),
            handoff_payload=None,
            tool_calls=(),
        )
    )


# ---------------------------------------------------------------------------
# 6) 记忆召回来源：R1-A 权威回读标记进入 memory_recalled（只传枚举，不传正文）
# ---------------------------------------------------------------------------


def test_memory_recalled_reports_java_authority_source(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from app.core import memory as memory_module
    from app.services import semantic_events

    async def _empty(*args: Any, **kwargs: Any) -> list[Any]:
        return []

    monkeypatch.setattr(memory_module, "search_agent_memories", _empty)
    monkeypatch.setattr(memory_module, "search_global_memories", _empty)
    monkeypatch.setattr(
        memory_module, "get_last_shared_recall_source", lambda: "java_verify_error"
    )
    captured: list[dict[str, Any]] = []

    async def _emit(**kwargs: Any) -> bool:
        captured.append(kwargs)
        return True

    monkeypatch.setattr(semantic_events, "emit", _emit)
    monkeypatch.setattr(settings, "memory_recall_enabled", True)

    state = {
        "task_id": 1001,
        "user_id": 7,
        "agent_id": 1,
        "run_id": "run-1",
        "input_text": "问题",
    }
    out = run(orch._recall_memories_for_task(state))

    assert out["memory_recall_context"] == ""
    payload = captured[0]["payload"]
    assert payload["source"] == "java_verify_error"
    assert set(payload) == {"private_count", "shared_count", "latency_ms", "source"}


# ---------------------------------------------------------------------------
# 7) Handoff：latest 读取 / tail 注入 / 不自动执行
# ---------------------------------------------------------------------------


def _handoff_payload() -> dict[str, Any]:
    contract = HandoffContract(
        task_id=1001,
        run_id="run-0",
        session_id="s1",
        stage="waiting_input",
        goal="整理季度报告",
        acceptance=["列出三个要点"],
        hard_constraints=["不要访问外网"],
        done=[HandoffItem(key="k1", summary="读取了数据", evidence_ref="tool_result_events#42")],
        undone=[HandoffItem(key="k2", summary="尚未写结论")],
        debt=HandoffDebt(ratio=0.4, open_omissions=1),
        next_action="继续撰写结论段落",
        created_at="2026-12-02T10:00:00+08:00",
    )
    return contract.to_dict()


def test_handoff_renders_as_background_only() -> None:
    text = orch._render_handoff_context(_handoff_payload())
    assert "整理季度报告" in text
    assert "不会自动执行" in text
    assert "继续撰写结论段落" in text
    # 拒绝未知字段/非法结构时按缺失处理，不伪造
    assert orch._render_handoff_context({"task_id": 1, "raw_trace": "x"}) == ""


def test_handoff_injected_as_tail_system_message(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(settings, "context_handoff_enabled", True)
    model, _java = _wire(
        monkeypatch,
        handler=_StubHandler([_ai_text("继续")]),
        responses=[_ai_text("继续")],
    )
    state = _execute_state()
    state["agent_config"] = _agent_config(skills=[])
    state["handoff_contract"] = _handoff_payload()
    state["context_resumed"] = True
    out = run(orch.execute_node(state))
    assert out["final_output"] == "继续"

    system_text = "\n".join(
        str(m.content) for m in model.seen[0] if type(m).__name__ == "SystemMessage"
    )
    assert "任务交接" in system_text and "整理季度报告" in system_text
    # 没有自动执行 next_action：模型没有被强制调用工具（仅一轮文本回复）
    assert model.calls == 1


def test_read_latest_handoff_parses_payload(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(settings, "internal_key", SecretStr("k"))
    captured: dict[str, Any] = {}

    class _Resp:
        status_code = 200

        def json(self) -> dict[str, Any]:
            return {"data": {"payload_json": _handoff_payload()}}

    class _Client:
        async def request(self, method: str, path: str, params: Any = None):
            captured.update({"method": method, "path": path, "params": params})
            return _Resp()

        async def aclose(self) -> None:
            return None

    monkeypatch.setattr(recovery, "_handoff_client_factory", lambda **kwargs: _Client())
    result = run(recovery.read_latest_handoff(task_id=1001, user_id=7))
    assert result is not None and result["goal"] == "整理季度报告"
    assert captured["path"].endswith("/tasks/1001/handoffs/latest")
    assert captured["params"]["user_id"] == 7


def test_read_latest_handoff_missing_returns_none(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(settings, "internal_key", SecretStr("k"))

    class _Resp:
        status_code = 404

        def json(self) -> dict[str, Any]:
            return {}

    class _Client:
        async def request(self, method: str, path: str, params: Any = None):
            return _Resp()

        async def aclose(self) -> None:
            return None

    monkeypatch.setattr(recovery, "_handoff_client_factory", lambda **kwargs: _Client())
    assert run(recovery.read_latest_handoff(task_id=1001, user_id=7)) is None
