"""任务图：状态图构建、条件路由、共享图单例。

从 ``orchestrator.py`` 拆出。节点函数与 ``TaskGraphState`` 仍定义在 orchestrator，
构建时经 facade 延迟取用，保证既有 monkeypatch（`_get_task_graph` 等）不失效。
"""

from __future__ import annotations

from typing import Any, Literal, Optional, TypedDict

from app.core.clarify import clarify_node
from app.schemas.internal import AgentConfig, CommandMode
from app.core.orch_recovery import _get_durable_checkpointer, close_checkpointer_singleton


class TaskGraphState(TypedDict, total=False):
    """LangGraph 任务图共享状态。

    用 ``total=False`` 让所有字段可选，方便节点局部更新。
    """

    task_id: int
    agent_id: int
    user_id: int
    #: 会话标识（P4.5）：贯穿 ``persist`` / ``notify`` 等节点，用于 thread 与事件归属。
    session_id: str
    #: 运行 ID（P5/V2）：``persist`` 回调 task_status 时携带，绑定 Java ``task_runs``。
    run_id: str
    command_mode: CommandMode
    agent_config: AgentConfig
    input_text: str
    workspace_path: str
    #: LA-13：分组关联文件夹集合（主文件夹首位；缺省回退 [workspace_path]）。
    workspace_paths: list[str]
    intent_result: dict[str, Any]
    plan_steps: list[dict[str, Any]]
    #: plan 模式：用户对计划的确认结果（由 ``await_confirmation`` 节点的 ``interrupt`` 续跑时写入）。
    plan_confirmed: bool
    # ---- R-02 计划契约（approve/reject/edit/revise + 执行对账）----
    #: 计划规范化 SHA-256（小写 hex；口径见 contracts/ws/events.md §5.5）。
    plan_hash: Optional[str]
    #: 计划版本（每次生成/编辑 +1，与 plan_hash 同源更新）。
    plan_version: int
    #: 用户重规划次数（revise；最多 1 次）。
    plan_revision: int
    #: 最近一次重规划指令（revise 时由 ``await_confirmation`` 写入并在 ``plan`` 节点使用）；
    #: 计划编辑（edit/带修改的 approve）时也作为**执行约束**注入执行提示词。
    plan_instruction: str
    #: R-02P-Strict：用户在计划编辑中圈定的**具体工具名集合**（``tool != none``，去重排序）。
    #: ``None`` = 计划仍是指导（approve 未修改/旧 checkpoint）；``[]`` = 只允许纯回答。
    #: 非 None 时执行期拒跑计划外工具（见 ``_call_llm_for_reply`` 计划门禁）。
    plan_strict_tools: Optional[list[str]]
    #: 本次确认的决策（approve/reject/edit/revise/waiting），供条件边路由。
    plan_decision: str
    #: 拒绝重规划（超限/编辑非法）时的提示，随下一次 interrupt 载荷展示。
    plan_waiting_notice: str
    #: 执行对账：计划步骤 × 实际状态（pending/done/skipped/failed/extra）。
    plan_progress: list[dict[str, Any]]
    conversation_history: list[dict[str, str]]
    #: 私有短期记忆（``session:agent:*``，ADR **D43**）注入 LLM 的历史上下文。
    #: **只喂给 LLM，不并入 ``conversation_history``** —— 后者会被 ``persist_node``
    #: 整条回调 Java 落 ``conversation_logs``，混入历史轮次会导致重复落库。
    short_term_context: list[dict[str, str]]
    #: K2-MEMORY：任务开始时召回的长期记忆段（已去重/截断；空串 = 未召回/开关关闭）。
    #: 只注入 system prompt，**不**并入 ``conversation_history``。
    memory_recall_context: str
    #: K2-MEMORY：实际注入的记忆条数（private/shared；供测试与排查，事件 payload 另算）。
    memory_recall_counts: dict[str, int]
    #: LA-1：本次实际进入注入上下文的记忆 ID 列表（[{memory_type, memory_id}]；
    #: 必须声明在 TypedDict 里，否则 LangGraph 会丢弃，终态学习反馈拿不到）。
    memory_recall_ids: list[dict[str, Any]]
    #: LA-1：重试次数（来自 Java tasks.retry_count，用于 retry_after_failure 判定）。
    retry_count: int
    final_output: str
    #: token 预算（None = 不限制）。达 80% 提示一次，达 100% 停止执行。
    token_budget: Optional[int]
    #: 本任务已累计 token（每次 LLM 调用后累加）
    tokens_used: int
    budget_warned: bool
    budget_exceeded: bool
    #: 本次任务的真实工具轨迹（工具名/入参/结果/耗时），工作简报的证据链只从这里取。
    #: 必须声明在 TypedDict 里 —— 未声明的键会被 LangGraph 丢弃，报告就只剩摘要。
    tool_trace: list[dict[str, Any]]
    error: Optional[str]
    #: AG-1：本次任务的写后校验阻断项（失败/未确认）；非空时任务不得 done。
    verification_blockers: list[dict[str, Any]]
    #: LA-1：本次任务的**全部**写后校验结果（含 verified/blocked/skipped），
    #: 供终态信号判断 verify_passed / verify_missing（D2：无 verify 正反馈不结算）。
    verification_results: list[dict[str, Any]]
    # ---- M1-E（多 Agent）扩展字段：均为可选，不改变既有单 Agent 链路语义 ----
    parent_task_id: Optional[int]
    subtask_reports: list[dict[str, Any]]
    aggregation: dict[str, Any]
    manager_agent: Any
    manager_used_llm: bool
    # ---- WB-8 delegate（D3 上下文隔离 / D7 有效工具）----
    #: 子 run 隔离标记：True 时 persist/notify 不写父会话消息、不发通知/TTS、
    #: 不写短期/长期记忆；旧 supervisor worker 不设置（默认 False，行为不变）。
    context_isolated: bool
    #: 有效工具白名单（父 mandate ∩ 子 agent 技能 ∩ 派发 allowlist）；空列表 = 不额外收紧。
    tool_allowlist: list[str]
    # ---- WB-10 delegate 权限收紧（D7；旧 supervisor/单 Agent 不设置这些键）----
    #: delegate 子 run 标记：True 时工具集按 allowlist **严格**过滤（空 = 无工具），
    #: 权限策略层强制执行（不依赖 ag_permission_enabled），ask 走父任务许可通道。
    delegate_child: bool
    #: 子 run 的许可面板/决定归属任务（= 父任务 id；None = 无审批人 → deny(no_approver)）。
    approval_task_id: Optional[int]
    #: 是否存在交互审批人（headless 显式传 False；ask 直接 deny(no_approver)）。
    interactive: bool
    #: 子 run 生效权限模式（已 min 且 auto→workspace_write；空 = 用全局模式）。
    permission_mode: str
    #: V2-A1：Mandate 策略版本（审批与参数/策略绑定；缺失时审批 fail-closed）。
    mandate_policy_version: str
    # ---- SE-6B clarify（D58）：评估器驱动的挂起类型（未声明的键会被 LangGraph 丢弃）----
    clarify_criteria: list[dict[str, Any]]
    clarify_draft: dict[str, Any]
    clarify_context: dict[str, Any]
    clarify_round: int
    clarify_answers: dict[str, Any]
    clarify_new_intents: list[str]
    clarify_assumptions: list[str]
    clarify_degraded: bool
    clarify_questions: list[dict[str, Any]]
    clarify_routes: list[dict[str, Any]]
    clarify_memory: dict[str, Any]
    # ---- AA-18：安全暂停/恢复（turn 边界快照；空 = 未暂停）----
    #: True 时 execute 刚在安全边界停下，条件边路由到无副作用的 pause_gate。
    paused: bool
    #: 可持久化续跑快照（messages/tool_trace/plan_progress/verifications/budget/step_order）。
    #: 由 checkpoint 落盘；resume 后 execute 从该快照继续，不重放已完成的工具。
    pause_snapshot: dict[str, Any]


def _facade() -> Any:
    """延迟取 orchestrator 模块（避免模块加载期循环导入）。"""
    from app.core import orchestrator as _orch

    return _orch


def _route_after_confirmation(
    state: TaskGraphState,
) -> Literal["execute", "plan_rejected", "plan", "await_confirmation"]:
    """R-02 条件边：confirmed→execute；rejected→plan_rejected；revise→plan。

    ``waiting``（重规划超限/编辑非法）回到 ``await_confirmation`` 自身再次挂起，
    保持任务 waiting_input 并通过 ``notice`` 提示用户重新决策。
    """
    decision = str(state.get("plan_decision") or "").strip().lower()
    if decision in ("approve", "edit"):
        return "execute"
    if decision == "reject":
        return "plan_rejected"
    if decision == "revise":
        return "plan"
    return "await_confirmation"


def _route_after_execute(state: TaskGraphState) -> str:
    """AA-18：在安全边界暂停时先过 pause_gate，否则正常持久化。"""
    return "pause_gate" if bool(state.get("paused")) else "persist"


def build_worker_graph(*, thread_namespace: str = "task", checkpointer: Any = None) -> Any:
    """构建**单 Agent 任务图**（M1-E：本图即「worker 子图」，按参数化复用）。

    该图是既有单 Agent 图的**唯一实现**：``build_task_graph()``（单 Agent 链路）
    与多 Agent 的每个 worker 都复用本函数产出的图，**不复制第二份图代码**
    （P2落地设计 §3.1.2 约束 4：worker 子图 = 现有单 Agent 图的参数化实例）。

    Args:
        thread_namespace: 线程命名空间；worker 传各自 ``worker:{task_id}`` 以隔离
            LangGraph checkpoint（多 worker 并行时互不串状态）。
        checkpointer: 检查点后端；缺省为进程内 ``MemorySaver``（每次构建都是干净的，
            测试依赖这一点）。生产链路由 ``_get_task_graph`` 传入落盘的检查点。

    节点链：
      - ``fetch_agent_config`` → ``classify_intent`` → conditional
      - plan 模式：→ ``plan`` → ``await_confirmation``（``interrupt`` 暂停）→ ``execute``
        → ``persist`` → ``notify`` → END
      - goal 模式：→ ``execute`` → ``persist`` → ``notify`` → END

    P2/T21：plan 模式改为**同一条图内**用 ``interrupt`` 暂停、``Command(resume=...)`` 续跑，
    取代 P1 的「图止于 plan + 手工串 execute/persist/notify」方案。
    """
    from langgraph.graph import END, START, StateGraph

    graph = StateGraph(TaskGraphState)

    graph.add_node("fetch_agent_config", _facade().fetch_agent_config_node)
    graph.add_node("classify_intent", _facade().classify_intent_node)
    graph.add_node("plan", _facade().plan_node)
    graph.add_node("clarify", clarify_node)
    graph.add_node("await_confirmation", _facade().await_confirmation_node)
    graph.add_node("plan_rejected", _facade().plan_rejected_node)
    graph.add_node("execute", _facade().execute_node)
    graph.add_node("pause_gate", _facade().pause_gate_node)
    graph.add_node("persist", _facade().persist_node)
    graph.add_node("notify", _facade().notify_node)

    graph.add_edge(START, "fetch_agent_config")
    graph.add_edge("fetch_agent_config", "classify_intent")

    # 按命令模式分支：plan 模式走 plan 节点后终止（等用户确认）；
    # goal 模式直接走 execute → persist → notify → END
    graph.add_conditional_edges(
        "classify_intent",
        _route_after_intent,
        {
            "plan": "plan",
            "execute": "clarify",
        },
    )
    # SE-6B：计划生成后、确认之前过澄清评估（判据为空 → 节点直通，零副作用）。
    graph.add_edge("plan", "clarify")
    graph.add_conditional_edges(
        "clarify",
        _route_after_intent,
        {
            "plan": "await_confirmation",
            "execute": "execute",
        },
    )
    # R-02：用户决策后按 approve/edit → execute、reject → plan_rejected（收口）、
    # revise → plan（重规划，最多 1 次）；waiting（超限/编辑非法）回到确认节点再次挂起。
    graph.add_conditional_edges(
        "await_confirmation",
        _route_after_confirmation,
        {
            "execute": "execute",
            "plan_rejected": "plan_rejected",
            "plan": "plan",
            "await_confirmation": "await_confirmation",
        },
    )
    graph.add_edge("plan_rejected", END)
    graph.add_conditional_edges(
        "execute",
        _route_after_execute,
        {"pause_gate": "pause_gate", "persist": "persist"},
    )
    graph.add_edge("pause_gate", "execute")
    graph.add_edge("persist", "notify")
    graph.add_edge("notify", END)

    # 缺省内存检查点：进程重启即丢（只影响「一次跑完」的调用方与单测）。
    # 需要跨重启续跑的场景走 _get_task_graph 注入的落盘检查点。
    if checkpointer is None:
        # 导入路径必须是 langgraph.checkpoint.memory（P3 文档写的 langgraph.checkpoint 是错的）。
        from langgraph.checkpoint.memory import MemorySaver

        checkpointer = MemorySaver()

    compiled = graph.compile(checkpointer=checkpointer)
    # 命名空间仅用于可观测性/调试（checkpoint 隔离另有 thread_id，见 _worker_thread_id）。
    compiled.name = thread_namespace  # type: ignore[attr-defined]
    return compiled


def build_task_graph() -> Any:
    """构建任务执行的 LangGraph 图（单 Agent 链路；对 ``build_worker_graph`` 的向后兼容封装）。

    保留原签名与行为：返回挂了 MemorySaver checkpointer 的编译图
    （既有测试 ``test_build_task_graph_has_checkpointer`` 依赖此契约）。
    """
    return build_worker_graph(thread_namespace="task")


def _route_after_intent(state: TaskGraphState) -> Literal["plan", "execute"]:
    """条件路由：plan 模式走 plan 节点，goal 模式直接 execute。"""
    intent = state.get("intent_result", {})
    command_mode = intent.get("command_mode") or state.get("command_mode", "goal")
    if command_mode == "plan":
        return "plan"
    return "execute"


#: 单 Agent 任务链路的**共享编译图**（P2/T21）。
#:
#: 为什么必须共享：``interrupt`` 的续跑依赖 **checkpointer 中该 ``thread_id`` 的已存状态**。
#: spike 实测（2026-10-16）：若换一个新建的 compiled graph（= 新的 ``MemorySaver``）去
#: ``Command(resume=...)``，**不会报错**，而是因无 checkpoint 而**静默从 START 重跑并再次
#: 命中 interrupt** —— 表现为「确认后毫无进展」。故 task 链路必须复用同一实例。
_task_graph_singleton: Any = None


def _get_task_graph() -> Any:
    """取单 Agent 任务链路的**共享**编译图（懒加载单例，供 ``interrupt`` 续跑复用）。

    与 ``build_task_graph()`` 的区别：后者每次返回**全新**图（既有测试依赖该契约），
    仅适合「一次跑完」的场景；需要 ``interrupt`` 暂停-续跑时必须用本函数。

    本函数额外挂**落盘**检查点：共享单例只解决「同一进程内换图」的问题，
    跨进程重启要靠 sqlite 里的 checkpoint 才能按 ``thread_id`` 重放。
    """
    global _task_graph_singleton
    if _task_graph_singleton is None:
        _task_graph_singleton = build_worker_graph(
            thread_namespace="task", checkpointer=_get_durable_checkpointer()
        )
    return _task_graph_singleton


def _reset_task_graph() -> None:
    """丢弃共享图单例并关闭检查点连接（测试用；亦可在需要清空全部 checkpoint 时调用）。"""
    global _task_graph_singleton
    _task_graph_singleton = None
    close_checkpointer_singleton()
