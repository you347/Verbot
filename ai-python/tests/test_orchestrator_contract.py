"""orchestrator 拆分契约：facade 导入面 / graph 拓扑 / 路由 / plan hash。

拆分约束
--------
``app/core/orchestrator.py`` 仍是唯一公开入口。53 个测试文件与服务层直接引用
``orch.<私有名>``，因此拆分后 facade 必须继续导出同名对象，graph 拓扑与路由
结果不得变化。本文件先钉住契约，再移动实现。

若确实需要新增/删除导出，请同步更新 ``FACADE_EXPORTS`` 并在评审中说明。
"""

from __future__ import annotations

from typing import Any

import pytest

from app.core import orchestrator as orch

# 53 个测试文件 + app/services 直接引用的名字（字母序）。
# 拆分时这些名字必须保持可从 app.core.orchestrator 导入。
FACADE_EXPORTS = (
    "_CTX_BREADCRUMB_KEY",
    "_INPUT_RESUME_MEMORY",
    "_PLAN_DECISION_MEMORY",
    "_TOOL_EVICTED_PREFIX",
    "_TOOL_PARAM_TYPES",
    "_TOOL_REQUIRED_PARAMS",
    "_assert_child_mandates_active",
    "_assert_mandate_active",
    "_build_plan_system_prompt",
    "_build_tool_schemas",
    "_build_work_report",
    "_call_llm_for_reply",
    "_call_tool_handler_with_snapshot",
    "_chitchat_metadata",
    "_delete_task_thread_checkpoints",
    "_emit_agent_status_with_pet",
    "_emit_checkpoint_resumed",
    "_emit_checkpoint_saved",
    "_emit_conversation_message",
    "_emit_persistent_notify",
    "_emit_plan_updated",
    "_evaluate_permission_policy",
    "_evict_stale_tool_messages",
    "_extract_long_term_memories",
    "_finalize_plan_progress",
    "_fold_tool_result",
    "_get_task_graph",
    "_handle_task_error",
    "_init_plan_progress",
    "_input_resume_key",
    "_is_confirmation",
    "_legacy_task_thread_id",
    "_load_short_term_context",
    "_mandate_java_cache",
    "_mark_task_cancelled",
    "_maybe_compress_context",
    "_mcp_permission_reason",
    "_mcp_tool_capabilities",
    "_needs_user_approval",
    "_notification_callback_payload",
    "_pause_requested",
    "_pending_permissions",
    "_reconcile_plan_step",
    "_remember_ctx_breadcrumb",
    "_remember_result_summary",
    "_remember_turn",
    "_report_llm_usage_from_message",
    "_report_plan_progress",
    "_report_task_step",
    "_request_tool_permission",
    "_reset_task_graph",
    "_restore_ctx_breadcrumb",
    "_resume_inflight",
    "_resume_task_graph",
    "_revoked_mandates",
    "_route_after_confirmation",
    "_route_after_execute",
    "_route_after_intent",
    "_run_heartbeat_loop",
    "_run_heartbeat_status_targets",
    "_run_heartbeat_tasks",
    "_run_task_graph",
    "_run_worker_subtask",
    "_running_tasks",
    "_select_enabled_skill_specs",
    "_should_ledger_tool_result",
    "_start_run_heartbeat_for",
    "_stop_run_heartbeat",
    "_task_handles",
    "_task_parent_links",
    "_task_thread_id",
    "_tool_message_content",
    "_tool_outcome_state",
    "_tool_result_to_content",
    "_tool_risk",
    "_tool_trust_level",
    "_validate_delegate_child_mandate",
    "_validate_mandate",
    "_validate_parent_task_link",
    "_worker_thread_id",
    "_wrap_untrusted_tool_content",
    "await_confirmation_node",
    "build_effect_handlers",
    "build_task_graph",
    "build_worker_graph",
    "canonicalize_plan_steps",
    "classify_intent_node",
    "compute_plan_hash",
    "execute_node",
    "get_run_context",
    "INPUT_RESUME_BACKEND_ENV",
    "MANDATE_JAVA_CACHE_TTL_SECONDS",
    "MEMORY_RECALL_SECTION_TITLE",
    "ManagerAgent",
    "MandateRevokedError",
    "PET_STATE_VALUES",
    "PLAN_INSTRUCTION_MAX_CHARS",
    "PauseRequested",
    "PermissionOutcome",
    "SHORT_TERM_CONTEXT_MESSAGES",
    "SchedulerLimits",
    "Subtask",
    "SupervisorTaskRequest",
    "TTS_ERROR_TEXT_MAX",
    "TaskGraphState",
    "TaskRunContext",
    "TaskScheduler",
    "manager_node",
    "notify_mandate_revoked",
    "notify_node",
    "pause_gate_node",
    "persist_node",
    "plan_node",
    "plan_rejected_node",
    "plan_steps_canonical_json",
    "register_team_supervisor",
    "request_pause_task",
    "request_resume_task",
    "resolve_tool_permission",
    "resume_task_graph_for_clarify",
    "run_delegate_child",
    "run_supervisor_request",
    "run_supervisor_task",
    "settings",
    "start_agent",
    "stop_agent",
    "stop_task",
    "submit_plan_decision",
    "submit_task",
    "submit_user_input",
    "time",
    "unregister_team_supervisor",
)

# build_worker_graph() 的拓扑（与拆分前逐字一致）。
EXPECTED_NODES = {
    "__start__",
    "__end__",
    "fetch_agent_config",
    "classify_intent",
    "plan",
    "clarify",
    "await_confirmation",
    "plan_rejected",
    "execute",
    "pause_gate",
    "persist",
    "notify",
}
EXPECTED_STATIC_EDGES = {
    ("__start__", "fetch_agent_config"),
    ("fetch_agent_config", "classify_intent"),
    ("plan", "clarify"),
    ("plan_rejected", "__end__"),
    ("pause_gate", "execute"),
    ("persist", "notify"),
    ("notify", "__end__"),
}
EXPECTED_CONDITIONAL_EDGES = {
    # classify_intent / clarify：_route_after_intent
    ("classify_intent", "plan"),
    ("classify_intent", "clarify"),
    ("clarify", "await_confirmation"),
    ("clarify", "execute"),
    # await_confirmation：_route_after_confirmation
    ("await_confirmation", "execute"),
    ("await_confirmation", "plan_rejected"),
    ("await_confirmation", "plan"),
    ("await_confirmation", "await_confirmation"),
    # execute：_route_after_execute
    ("execute", "pause_gate"),
    ("execute", "persist"),
}


def test_facade_exports_are_importable() -> None:
    missing = sorted(name for name in FACADE_EXPORTS if not hasattr(orch, name))
    assert missing == [], f"orchestrator facade 缺少导出：{missing}"


def test_worker_graph_topology_is_frozen() -> None:
    drawable = orch.build_worker_graph().get_graph()
    assert set(drawable.nodes) == EXPECTED_NODES
    static_edges = {
        (edge.source, edge.target) for edge in drawable.edges if not edge.conditional
    }
    conditional_edges = {
        (edge.source, edge.target) for edge in drawable.edges if edge.conditional
    }
    assert static_edges == EXPECTED_STATIC_EDGES
    assert conditional_edges == EXPECTED_CONDITIONAL_EDGES


def test_task_graph_reuses_worker_graph() -> None:
    compiled = orch.build_task_graph()
    assert compiled.name == "task"


@pytest.mark.parametrize(
    ("state", "expected"),
    [
        ({"command_mode": "plan"}, "plan"),
        ({"command_mode": "goal"}, "execute"),
        ({}, "execute"),
        # intent_result 优先于 state.command_mode（分类结果才是真源）
        ({"intent_result": {"command_mode": "plan"}, "command_mode": "goal"}, "plan"),
        ({"intent_result": {"command_mode": "goal"}, "command_mode": "plan"}, "execute"),
    ],
)
def test_route_after_intent(state: dict[str, Any], expected: str) -> None:
    assert orch._route_after_intent(state) == expected


@pytest.mark.parametrize(
    ("decision", "expected"),
    [
        ("approve", "execute"),
        ("edit", "execute"),
        ("reject", "plan_rejected"),
        ("revise", "plan"),
        ("waiting", "await_confirmation"),
        ("", "await_confirmation"),
        (None, "await_confirmation"),
    ],
)
def test_route_after_confirmation(decision: object, expected: str) -> None:
    assert orch._route_after_confirmation({"plan_decision": decision}) == expected


@pytest.mark.parametrize(
    ("paused", "expected"),
    [(True, "pause_gate"), (False, "persist")],
)
def test_route_after_execute(paused: bool, expected: str) -> None:
    assert orch._route_after_execute({"paused": paused}) == expected


# Java ``PlanHashSupport`` 用 Jackson 紧凑序列化；此常量是跨语言口径的锚点。
PLAN_STEPS = [
    {"description": "  读取工作区  ", "tool": "file_search", "extra": "ignored"},
]
EXPECTED_CANONICAL_JSON = (
    '[{"order":1,"description":"读取工作区","tool":"file_search"}]'
)
EXPECTED_PLAN_HASH = "acb15959ee535f65f38b00165afdfea241f73bd6ae36e8904e732a0b4b2ded09"


def test_plan_hash_is_cross_language_stable() -> None:
    assert orch.plan_steps_canonical_json(PLAN_STEPS) == EXPECTED_CANONICAL_JSON
    assert orch.compute_plan_hash(PLAN_STEPS) == EXPECTED_PLAN_HASH
    # 键序/多余键不影响：先规整再序列化
    assert (
        orch.compute_plan_hash(
            [{"tool": "file_search", "order": 9, "description": "读取工作区"}]
        )
        == EXPECTED_PLAN_HASH
    )


def test_plan_hash_defaults_tool_to_none() -> None:
    assert (
        orch.plan_steps_canonical_json([{"description": "x"}])
        == '[{"order":1,"description":"x","tool":"none"}]'
    )


@pytest.mark.parametrize(
    "steps",
    [
        [],
        [{"description": "   "}],
        [{"description": "x" * 501}],
    ],
)
def test_plan_hash_rejects_invalid_steps(steps: list[dict[str, Any]]) -> None:
    with pytest.raises(ValueError):
        orch.compute_plan_hash(steps)
