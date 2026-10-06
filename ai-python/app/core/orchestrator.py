"""本文件用途
------------
任务/Agent 编排器：Verbot Python 侧的运行中枢（LangGraph 图执行 + 状态推送 + 落库回调）。

依据契约
--------
- ``doc/架构决策记录.md``
  - §5 边界铁律：Python 管动态（Agent 运行时、推理、实时推送）；业务表只有 Java 能写；
    实时链路不绕 Java（状态由 Python 直推 WebSocket）
  - §2 技术栈：LangGraph（最新稳定）
  - §2 技术栈（D10）：LLM 默认 ``qwen3.8-flash``，推理/规划用 ``qwen3.8-max``
- ``doc/安全沙箱设计.md`` §3.4（工具门禁）：P0/P1 禁用 ``shell_exec`` / ``code_exec``（ADR D15）
- ``doc/多Agent执行计划.md`` §1.4 第 1 条 / ``doc/架构决策记录.md`` §9（验收标准）：骨架用 TODO(P1)/TODO(P2) 标注，不写假实现
- ``contracts/openapi/python-internal.yaml``：本编排器由 ``app/routers/internal.py`` 驱动
- ``contracts/ws/events.md`` §5：执行过程中推送 ``task_progress`` / ``conversation_message`` /
  ``notification`` / ``plan_review`` / ``agent_status`` / ``tts_request``
- ``contracts/openapi/java-api.yaml``：进度/对话/产出/通知经 ``/api/v1/callback/**`` 落库

阶段划分
--------
- P1（本文件实现）：单 Agent 任务执行闭环
  - 节点链：``fetch_agent_config`` → ``classify_intent`` → ``plan``（plan 模式，发 plan_review 后图终止等用户确认）/ ``execute``（goal 模式或 plan 确认后）→ ``persist`` → ``notify``
  - ``execute`` 节点 P1 仅调 LLM 生成回复，工具调用链留 TODO（P1 后期补全 ReAct 工具循环）
- TODO(P2)：沙箱化工具执行（``app/safety/sandbox_guard.py`` + Docker 沙箱）
- TODO(P4)：多 Agent 并行编排（一个任务拆给多个 Agent 并行执行）

plan 模式确认机制（P1 简化方案）
------------------------------
plan 模式下，``plan`` 节点生成计划 + 发 ``plan_review`` 后，**图直接终止**，
``TaskRunContext`` 标记为 ``waiting_confirmation``，Agent 状态置为 ``waiting_input``。
用户经 HTTP ``POST /api/v1/tasks/{task_id}/input`` 回复确认后，
``submit_user_input`` 触发 ``_run_post_confirmation`` 跑 ``execute → persist → notify`` 子链。

TODO(P2)：迁至 LangGraph ``interrupt`` 机制实现真正的暂停-恢复，避免进程内状态丢失。
"""

from __future__ import annotations

import asyncio
import logging
import uuid
from dataclasses import dataclass, field
from typing import Any, Literal, Optional, TypedDict

from app.core.config import settings
from app.schemas.common import ApiError, ErrorCode, NotImplementedYetError
from app.schemas.internal import AgentConfig, CommandMode, InputType, TaskExecuteRequest
from app.schemas.ws_events import (
    AgentStatus,
    PlanStep,
    build_agent_status,
    build_conversation_message,
    build_notification,
    build_plan_review,
    build_task_progress,
    build_tts_request,
)

logger = logging.getLogger(__name__)


# ---------------------------------------------------------------------------
# 运行时上下文与进程内任务表
# ---------------------------------------------------------------------------


@dataclass
class TaskRunContext:
    """单个任务的运行时上下文（内存态）。

    ``plan_confirmed_event`` 用于 plan 模式下用户确认计划的同步（P1 简化方案）。
    """

    task_id: int
    agent_id: int
    user_id: int
    command_mode: CommandMode
    workspace_path: str
    input_text: str
    agent_config: AgentConfig
    cancelled: bool = False
    waiting_confirmation: bool = False
    confirmed_plan_steps: list[dict[str, Any]] = field(default_factory=list)
    conversation_history: list[dict[str, str]] = field(default_factory=list)
    final_output: str = ""
    error: Optional[str] = None
    plan_confirmed_event: asyncio.Event = field(default_factory=asyncio.Event)


#: 运行中的任务表：``task_id -> TaskRunContext``（进程内；TODO(P2) 迁至 Redis 以支持多进程）
_running_tasks: dict[int, TaskRunContext] = {}


def list_running_tasks() -> list[TaskRunContext]:
    """列出当前进程内运行中的任务（供自检/调试）。"""
    return list(_running_tasks.values())


def get_run_context(task_id: int) -> Optional[TaskRunContext]:
    """获取指定任务的运行时上下文（不存在返回 None）。"""
    return _running_tasks.get(task_id)


# ---------------------------------------------------------------------------
# LangGraph State 定义
# ---------------------------------------------------------------------------


class TaskGraphState(TypedDict, total=False):
    """LangGraph 任务图共享状态。

    用 ``total=False`` 让所有字段可选，方便节点局部更新。
    """

    task_id: int
    agent_id: int
    user_id: int
    command_mode: CommandMode
    agent_config: AgentConfig
    input_text: str
    workspace_path: str
    intent_result: dict[str, Any]
    plan_steps: list[dict[str, Any]]
    conversation_history: list[dict[str, str]]
    final_output: str
    error: Optional[str]


# ---------------------------------------------------------------------------
# 节点函数
# ---------------------------------------------------------------------------


async def fetch_agent_config_node(state: TaskGraphState) -> dict[str, Any]:
    """节点 1：取 Agent 配置（Java 已在 payload.agent_config 传入，本节点只做透传 + 状态置 running）。

    TODO(P1 联调)：契约 5.8 / 12.3 提到「启动时从 Java 拉取 Agent 配置与 API Key」，
                  当前 ``TaskExecuteRequest.agent_config`` 已含完整配置，故无需再拉。
                  若联调时 Java 只传 ``agent_id``，则需在此调 Java 取配置。
    """
    agent_config: AgentConfig = state["agent_config"]
    user_id: int = state["user_id"]
    task_id: int = state["task_id"]
    logger.info(
        "节点 fetch_agent_config：task_id=%s agent_id=%s model=%s",
        task_id, agent_config.id, agent_config.model_name,
    )

    # 置 Agent 状态为 running（写 Redis + 推 WS）
    from app.core.state import set_agent_status

    await set_agent_status(
        user_id=user_id,
        agent_id=agent_config.id,
        agent_name=agent_config.name,
        status="running",
        task_id=task_id,
        message="任务开始执行",
    )
    return {}


async def classify_intent_node(state: TaskGraphState) -> dict[str, Any]:
    """节点 2：意图识别 + 命令模式判定（plan/goal）。

    调用 ``app.core.intent.classify``。若 Java 已显式指定 ``command_mode``，则透传。
    """
    from app.core.intent import classify

    agent_config: AgentConfig = state["agent_config"]
    input_text: str = state["input_text"]
    command_mode: CommandMode = state["command_mode"]
    logger.info("节点 classify_intent：command_mode=%s input_text=%r", command_mode, input_text[:50])

    try:
        intent = await classify(
            input_text,
            agent_config=agent_config,
            explicit_command_mode=command_mode,
        )
        intent_payload: dict[str, Any] = {
            "command_mode": intent.command_mode,
            "intent": intent.intent,
            "confidence": intent.confidence,
            "suggested_skills": list(intent.suggested_skills),
            "requires_plan_review": intent.requires_plan_review,
        }
    except NotImplementedYetError:
        # intent.py 还是骨架时降级：透传 Java 指定的 command_mode，标 intent=unknown
        logger.warning("intent.classify 尚未实现，降级为透传 command_mode=%s", command_mode)
        intent_payload = {
            "command_mode": command_mode,
            "intent": "unknown",
            "confidence": 0.0,
            "suggested_skills": [],
            "requires_plan_review": command_mode == "plan",
        }

    # 推送 task_progress 让前端显示进度（仍在意图识别阶段）
    await _emit_task_progress(
        state, step_order=1, total_steps=_estimate_total_steps(command_mode),
        progress=10, step_description="意图识别完成", tool_used="intent_classify",
    )
    return {"intent_result": intent_payload}


async def plan_node(state: TaskGraphState) -> dict[str, Any]:
    """节点 3（plan 模式专属）：生成计划 + 发 plan_review + 置 waiting_input。

    P1 简化：用 LLM 生成步骤列表（每步含 ``description`` 与 ``tool``）。
    TODO(P1 后期)：用 ``reasoning`` 档模型 + Tool Catalog 做真实规划。
    """
    task_id: int = state["task_id"]
    agent_config: AgentConfig = state["agent_config"]
    user_id: int = state["user_id"]
    input_text: str = state["input_text"]

    logger.info("节点 plan：task_id=%s 生成执行计划", task_id)

    # P1 简化：用 LLM 生成步骤列表（若 LLM 调用失败，降级为单步 goal）
    plan_steps = await _generate_plan_steps(agent_config, input_text)

    # 发 plan_review 事件
    await _emit_plan_review(state, plan_steps)

    # 推送 task_progress（plan 阶段进度 30%）
    await _emit_task_progress(
        state, step_order=1, total_steps=_estimate_total_steps(state["command_mode"]),
        progress=30, step_description="已生成执行计划，等待用户确认", tool_used="llm_plan",
    )

    # 置 Agent 状态为 waiting_input（写 Redis + 推 WS）
    from app.core.state import set_agent_status

    await set_agent_status(
        user_id=user_id,
        agent_id=agent_config.id,
        agent_name=agent_config.name,
        status="waiting_input",
        task_id=task_id,
        message="等待用户确认执行计划",
    )

    # 标记 TaskRunContext 为等待用户确认（plan 模式 P1 简化方案核心）
    ctx = get_run_context(task_id)
    if ctx is not None:
        await _mark_waiting_confirmation(ctx, plan_steps)

    return {"plan_steps": plan_steps}


async def execute_node(state: TaskGraphState) -> dict[str, Any]:
    """节点 4：执行（调 LLM 生成回复）。

    P1 简化：单轮 LLM 调用，不接工具循环。
    TODO(P1 后期)：接入 ``app/tools/registry.py`` + LangChain ``bind_tools`` 做 ReAct 工具循环，
                  满足「本地文件读写」验收要求。
    """
    task_id: int = state["task_id"]
    agent_config: AgentConfig = state["agent_config"]
    user_id: int = state["user_id"]
    input_text: str = state["input_text"]
    conversation_history: list[dict[str, str]] = list(state.get("conversation_history", []))

    logger.info("节点 execute：task_id=%s 调 LLM 生成回复", task_id)

    # 把用户输入追加到对话历史
    conversation_history.append({"role": "user", "content": input_text})

    # 推送进度
    await _emit_task_progress(
        state, step_order=2, total_steps=_estimate_total_steps(state["command_mode"]),
        progress=50, step_description="正在生成回复", tool_used="llm_chat",
    )

    # 推送 conversation_message（user 消息，让前端实时显示）
    await _emit_conversation_message(state, role="user", content=input_text)

    # 调 LLM 生成回复
    assistant_content = await _call_llm_for_reply(agent_config, conversation_history)

    # 推送 assistant 消息
    await _emit_conversation_message(state, role="assistant", content=assistant_content)

    conversation_history.append({"role": "assistant", "content": assistant_content})

    return {"conversation_history": conversation_history, "final_output": assistant_content}


async def persist_node(state: TaskGraphState) -> dict[str, Any]:
    """节点 5：持久化（回调 Java 落 conversation_logs + task_status）。

    Python 不直接写业务表（doc/架构决策记录.md §5 边界铁律 1）。
    """
    task_id: int = state["task_id"]
    agent_config: AgentConfig = state["agent_config"]
    user_id: int = state["user_id"]
    conversation_history: list[dict[str, str]] = list(state.get("conversation_history", []))

    logger.info("节点 persist：task_id=%s 回调 Java 落库", task_id)

    try:
        from app.services.java_callback import get_java_callback_client
        from app.schemas.callback import CallbackConversationRequest

        client = get_java_callback_client()
        # 仅落 user 与 assistant 两条消息（system/tool 消息 P1 暂不落库）
        for msg in conversation_history:
            if msg["role"] in ("user", "assistant"):
                payload = CallbackConversationRequest(
                    user_id=user_id,
                    agent_id=agent_config.id,
                    role=msg["role"],
                    content=msg["content"],
                    task_id=task_id,
                )
                try:
                    await client.report_conversation(payload)
                except ApiError as exc:
                    logger.warning(
                        "回调 conversation_logs 失败（task_id=%s role=%s code=%s），"
                        "P1 单次失败不阻塞流程",
                        task_id, msg["role"], exc.code,
                    )

        # 任务状态回调（契约未定义请求体，P1 用最小 dict 标记完成）
        try:
            await client.report_task_status(
                task_id,
                {"status": "completed", "agent_id": agent_config.id, "user_id": user_id},
            )
        except ApiError as exc:
            logger.warning("回调 task_status 失败（task_id=%s code=%s）", task_id, exc.code)
    except Exception:  # noqa: BLE001 - 落库失败不阻塞主流程，仅记录
        logger.exception("persist 节点异常（task_id=%s）", task_id)

    return {}


async def notify_node(state: TaskGraphState) -> dict[str, Any]:
    """节点 6：通知（发 notification + tts_request）。

    - ``notification``：任务完成通知
    - ``tts_request``：触发前端播放 LLM 回复（push-to-talk 闭环）
    """
    task_id: int = state["task_id"]
    agent_config: AgentConfig = state["agent_config"]
    user_id: int = state["user_id"]
    final_output: str = state.get("final_output", "")

    logger.info("节点 notify：task_id=%s 发 notification + tts_request", task_id)

    from app.core.state import set_agent_status

    # 推送进度到 100%
    await _emit_task_progress(
        state, step_order=_estimate_total_steps(state["command_mode"]),
        total_steps=_estimate_total_steps(state["command_mode"]),
        progress=100, step_description="任务完成", tool_used="",
    )

    # 发 notification（task_done）
    await _emit_notification(
        state,
        notification_type="task_done",
        title="任务完成",
        content=final_output[:200] or "任务已执行完成",
        priority="normal",
    )

    # 发 tts_request（让前端播报 LLM 回复）
    if final_output:
        await _emit_tts_request(state, text=final_output)

    # 置 Agent 状态为 done
    await set_agent_status(
        user_id=user_id,
        agent_id=agent_config.id,
        agent_name=agent_config.name,
        status="done",
        task_id=task_id,
        message="任务完成",
    )
    return {}


# ---------------------------------------------------------------------------
# LangGraph 图构建
# ---------------------------------------------------------------------------


def build_task_graph() -> Any:
    """构建任务执行的 LangGraph 图。

    节点链：
      - ``fetch_agent_config`` → ``classify_intent`` → conditional
      - plan 模式：→ ``plan`` → END（等用户确认后由 ``submit_user_input`` 触发后续子链）
      - goal 模式：→ ``execute`` → ``persist`` → ``notify`` → END
    """
    from langgraph.graph import END, START, StateGraph

    graph = StateGraph(TaskGraphState)

    graph.add_node("fetch_agent_config", fetch_agent_config_node)
    graph.add_node("classify_intent", classify_intent_node)
    graph.add_node("plan", plan_node)
    graph.add_node("execute", execute_node)
    graph.add_node("persist", persist_node)
    graph.add_node("notify", notify_node)

    graph.add_edge(START, "fetch_agent_config")
    graph.add_edge("fetch_agent_config", "classify_intent")

    # 按命令模式分支：plan 模式走 plan 节点后终止（等用户确认）；
    # goal 模式直接走 execute → persist → notify → END
    graph.add_conditional_edges(
        "classify_intent",
        _route_after_intent,
        {
            "plan": "plan",
            "execute": "execute",
        },
    )
    graph.add_edge("plan", END)
    graph.add_edge("execute", "persist")
    graph.add_edge("persist", "notify")
    graph.add_edge("notify", END)

    return graph.compile()


def _route_after_intent(state: TaskGraphState) -> Literal["plan", "execute"]:
    """条件路由：plan 模式走 plan 节点，goal 模式直接 execute。"""
    intent = state.get("intent_result", {})
    command_mode = intent.get("command_mode") or state.get("command_mode", "goal")
    if command_mode == "plan":
        return "plan"
    return "execute"


# ---------------------------------------------------------------------------
# 任务提交与编排
# ---------------------------------------------------------------------------


async def submit_task(payload: TaskExecuteRequest) -> dict[str, Any]:
    """接收并启动一个任务（``POST /api/v1/tasks/execute``，文档 12.1）。

    步骤：
      1. 注册 ``TaskRunContext`` 到 ``_running_tasks``；
      2. 经 ``app/core/state.py`` 写 ``agent:status:{user_id}:{agent_id}`` 为 ``running``；
      3. 运行 ``build_task_graph()``，过程中发事件、回调落库；
      4. plan 模式下图在 ``plan`` 节点终止，等用户确认；goal 模式跑完整链路。

    注意：契约未定义本接口的响应体结构，返回 ``{task_id, status}`` 最小集，
          联调确认后回填契约 ``python-internal.yaml``。
    """
    task_id = payload.task_id
    if task_id in _running_tasks:
        raise ApiError(
            ErrorCode.PARAM_INVALID,
            f"任务 {task_id} 已在运行中",
            http_status=400,
        )

    ctx = TaskRunContext(
        task_id=task_id,
        agent_id=payload.agent_id,
        user_id=payload.user_id,
        command_mode=payload.command_mode,
        workspace_path=payload.workspace_path,
        input_text=payload.input_text,
        agent_config=payload.agent_config,
    )
    _running_tasks[task_id] = ctx

    logger.info(
        "编排器收到任务：task_id=%s agent_id=%s user_id=%s mode=%s",
        task_id, payload.agent_id, payload.user_id, payload.command_mode,
    )

    # 异步跑图（不阻塞 HTTP 响应）
    asyncio.create_task(_run_task_graph(ctx))

    return {"task_id": task_id, "status": "running", "command_mode": payload.command_mode}


async def _run_task_graph(ctx: TaskRunContext) -> None:
    """运行 LangGraph 任务图，异常时置 Agent 状态为 error 并发通知。"""
    initial_state: TaskGraphState = {
        "task_id": ctx.task_id,
        "agent_id": ctx.agent_id,
        "user_id": ctx.user_id,
        "command_mode": ctx.command_mode,
        "agent_config": ctx.agent_config,
        "input_text": ctx.input_text,
        "workspace_path": ctx.workspace_path,
        "conversation_history": [],
        "final_output": "",
        "error": None,
    }

    try:
        graph = build_task_graph()
        # plan 模式下，图在 plan 节点终止；goal 模式跑完整链路
        await graph.ainvoke(initial_state)
    except Exception as exc:  # noqa: BLE001 - 任意异常都置 Agent 状态为 error，不外抛
        ctx.error = str(exc)
        logger.exception("任务图执行异常：task_id=%s", ctx.task_id)
        await _handle_task_error(ctx, exc)


async def _handle_task_error(ctx: TaskRunContext, exc: Exception) -> None:
    """任务执行出错：置 Agent 状态为 error + 发 notification。"""
    from app.core.state import set_agent_status

    try:
        await set_agent_status(
            user_id=ctx.user_id,
            agent_id=ctx.agent_id,
            agent_name=ctx.agent_config.name,
            status="error",
            task_id=ctx.task_id,
            message=f"任务执行出错：{type(exc).__name__}",
        )
        # 发 notification（agent_error）
        from app.routers.ws import get_connection_manager
        from app.schemas.ws_events import utc_now_iso8601_ms

        event = build_notification(
            notification_type="agent_error",
            agent_id=ctx.agent_id,
            agent_name=ctx.agent_config.name,
            title="Agent 遇到错误",
            content=str(exc)[:200],
            priority="high",
        )
        await get_connection_manager().send_to_user(ctx.user_id, event)
    except Exception:  # noqa: BLE001 - 错误处理中再出错也不能让任务卡死
        logger.exception("错误处理本身失败：task_id=%s", ctx.task_id)
    finally:
        _running_tasks.pop(ctx.task_id, None)


async def _run_post_confirmation(ctx: TaskRunContext) -> None:
    """plan 模式用户确认后，跑 execute → persist → notify 子链。

    P1 简化方案：复用节点函数，按顺序手动调用。
    TODO(P2)：迁至 LangGraph ``interrupt`` 机制以支持进程内状态恢复。
    """
    state: TaskGraphState = {
        "task_id": ctx.task_id,
        "agent_id": ctx.agent_id,
        "user_id": ctx.user_id,
        "command_mode": ctx.command_mode,
        "agent_config": ctx.agent_config,
        "input_text": ctx.input_text,
        "workspace_path": ctx.workspace_path,
        "plan_steps": ctx.confirmed_plan_steps,
        "conversation_history": ctx.conversation_history,
        "final_output": ctx.final_output,
        "error": None,
    }

    try:
        # 置回 running
        from app.core.state import set_agent_status
        await set_agent_status(
            user_id=ctx.user_id,
            agent_id=ctx.agent_id,
            agent_name=ctx.agent_config.name,
            status="running",
            task_id=ctx.task_id,
            message="用户已确认计划，开始执行",
        )
        state.update(await execute_node(state))
        state.update(await persist_node(state))
        state.update(await notify_node(state))
    except Exception as exc:  # noqa: BLE001
        ctx.error = str(exc)
        logger.exception("plan 确认后执行异常：task_id=%s", ctx.task_id)
        await _handle_task_error(ctx, exc)
    finally:
        _running_tasks.pop(ctx.task_id, None)


async def stop_task(task_id: int) -> dict[str, Any]:
    """停止指定任务（``POST /api/v1/tasks/{task_id}/stop``，文档 12.2）。

    P1 简化：置 ``cancelled=True``，正在运行的节点会在下次检查点退出。
    TODO(P2)：用 LangGraph 的 ``cancel`` 机制真正中断图执行。
    """
    ctx = _running_tasks.get(task_id)
    if ctx is None:
        raise ApiError(ErrorCode.NOT_FOUND, f"任务 {task_id} 不存在或已结束", http_status=404)

    ctx.cancelled = True
    # 触发 plan 等待中的 Event，避免任务卡在 waiting_input
    if not ctx.plan_confirmed_event.is_set():
        ctx.plan_confirmed_event.set()

    from app.core.state import set_agent_status
    await set_agent_status(
        user_id=ctx.user_id,
        agent_id=ctx.agent_id,
        agent_name=ctx.agent_config.name,
        status="done",
        task_id=task_id,
        message="任务已停止",
    )

    _running_tasks.pop(task_id, None)
    logger.info("任务已停止：task_id=%s", task_id)
    return {"task_id": task_id, "status": "stopped"}


async def start_agent(agent_id: int) -> dict[str, Any]:
    """启动 Agent（``POST /api/v1/agents/{agent_id}/start``，文档 12.3）。

    P1 简化：Agent 启动只置 Redis 状态为 ``idle``；真实拉取 Agent 配置（含 API Key）
    由 Java 在 ``TaskExecuteRequest.agent_config`` 中带过来，本接口不主动拉。

    TODO(P1 联调)：若 Java 期望本接口返回 Agent 配置快照，需在此调 Java 取配置后回传。
    """
    logger.info("启动 Agent：agent_id=%s", agent_id)
    # Agent 配置在 P1 由 Java 经 TaskExecuteRequest 传入，本接口暂不知 user_id
    # 故仅记录日志，状态置 idle 由首次任务时设置
    return {"agent_id": agent_id, "status": "idle", "message": "Agent 已就绪，等待任务下发"}


async def stop_agent(agent_id: int) -> dict[str, Any]:
    """停止 Agent（``POST /api/v1/agents/{agent_id}/stop``，文档 12.4）。

    P1 简化：清除该 Agent 的所有运行中任务 + 清 Redis 状态。
    TODO(P2)：用 LangGraph 的 ``cancel`` 真正中断图执行。
    """
    logger.info("停止 Agent：agent_id=%s", agent_id)
    from app.core.state import clear_agent_status

    # 收集该 Agent 的所有运行中任务
    related = [ctx for ctx in _running_tasks.values() if ctx.agent_id == agent_id]
    for ctx in related:
        ctx.cancelled = True
        if not ctx.plan_confirmed_event.is_set():
            ctx.plan_confirmed_event.set()
        _running_tasks.pop(ctx.task_id, None)

    # 清 Redis 状态（按 user_id 维度逐个清；P1 简化：遍历相关任务上下文）
    for ctx in related:
        try:
            await clear_agent_status(ctx.user_id, agent_id)
        except Exception:  # noqa: BLE001
            logger.debug("清 Redis 状态失败：agent_id=%s user_id=%s", agent_id, ctx.user_id)

    return {"agent_id": agent_id, "status": "stopped", "stopped_tasks": len(related)}


async def submit_user_input(
    *,
    task_id: int,
    content: str,
    input_type: InputType,
) -> dict[str, Any]:
    """把用户回复转给 waiting_input 状态的任务（``POST /api/v1/tasks/{task_id}/input``，文档 12.5）。

    P1 用例：plan 模式下用户确认计划后，Java 转发确认消息到本接口。
    本接口解析用户回复：
      - 文本为「确认/同意/yes/ok」等 → 触发 ``_run_post_confirmation``
      - 其他文本 → 暂按确认处理（TODO(P1 后期)：支持计划修改）
    """
    ctx = _running_tasks.get(task_id)
    if ctx is None:
        raise ApiError(ErrorCode.NOT_FOUND, f"任务 {task_id} 不存在或已结束", http_status=404)

    if not ctx.waiting_confirmation:
        raise ApiError(
            ErrorCode.PARAM_INVALID,
            f"任务 {task_id} 当前不在等待用户确认状态",
            http_status=400,
        )

    logger.info("用户输入回复：task_id=%s input_type=%s content=%r", task_id, input_type, content[:50])

    # P1 简化：任何回复都视为确认计划，触发后续执行
    # TODO(P1 后期)：解析 content 判断是「确认」还是「修改计划」
    ctx.waiting_confirmation = False
    asyncio.create_task(_run_post_confirmation(ctx))

    return {"task_id": task_id, "status": "confirmed", "next": "execute"}


# ---------------------------------------------------------------------------
# 节点辅助：事件推送 + LLM 调用
# ---------------------------------------------------------------------------


async def _emit_task_progress(
    state: TaskGraphState,
    *,
    step_order: int,
    total_steps: int,
    progress: int,
    step_description: str,
    tool_used: str,
) -> None:
    """推送 ``task_progress`` 事件（contracts/ws/events.md §5.2）。"""
    from app.routers.ws import get_connection_manager

    event = build_task_progress(
        task_id=state["task_id"],
        agent_id=state["agent_id"],
        step_order=step_order,
        total_steps=total_steps,
        progress=progress,
        step_description=step_description,
        tool_used=tool_used,
    )
    await get_connection_manager().send_to_user(state["user_id"], event)


async def _emit_conversation_message(
    state: TaskGraphState,
    *,
    role: str,
    content: str,
    metadata: Optional[dict[str, Any]] = None,
) -> None:
    """推送 ``conversation_message`` 事件（contracts/ws/events.md §5.3）。"""
    from app.routers.ws import get_connection_manager

    event = build_conversation_message(
        task_id=state["task_id"],
        agent_id=state["agent_id"],
        role=role,  # type: ignore[arg-type]
        content=content,
        metadata=metadata,
    )
    await get_connection_manager().send_to_user(state["user_id"], event)


async def _emit_plan_review(
    state: TaskGraphState,
    plan_steps: list[dict[str, Any]],
) -> None:
    """推送 ``plan_review`` 事件（contracts/ws/events.md §5.5）。"""
    from app.routers.ws import get_connection_manager

    event = build_plan_review(
        task_id=state["task_id"],
        agent_id=state["agent_id"],
        steps=[PlanStep(**step) if isinstance(step, dict) else step for step in plan_steps],
    )
    await get_connection_manager().send_to_user(state["user_id"], event)


async def _emit_notification(
    state: TaskGraphState,
    *,
    notification_type: str,
    title: str,
    content: str,
    priority: str = "normal",
) -> None:
    """推送 ``notification`` 事件（contracts/ws/events.md §5.4）。"""
    from app.routers.ws import get_connection_manager

    event = build_notification(
        notification_type=notification_type,
        agent_id=state["agent_id"],
        agent_name=state["agent_config"].name,
        title=title,
        content=content,
        priority=priority,  # type: ignore[arg-type]
    )
    await get_connection_manager().send_to_user(state["user_id"], event)


async def _emit_tts_request(state: TaskGraphState, *, text: str) -> None:
    """推送 ``tts_request`` 事件（contracts/ws/events.md §5.6，字段已冻结）。"""
    from app.routers.ws import get_connection_manager

    event = build_tts_request(
        agent_id=state["agent_id"],
        text=text,
        session_id=str(uuid.uuid4()),
    )
    await get_connection_manager().send_to_user(state["user_id"], event)


def _estimate_total_steps(command_mode: CommandMode) -> int:
    """估算总步骤数（用于 task_progress.total_steps）。"""
    return 3 if command_mode == "plan" else 2


async def _generate_plan_steps(
    agent_config: AgentConfig,
    input_text: str,
) -> list[dict[str, Any]]:
    """用 LLM 生成执行计划步骤列表。

    P1 简化：单次 LLM 调用，要求返回 JSON 数组。
    失败时降级为单步 goal（直接 execute）。
    TODO(P1 后期)：用 ``reasoning`` 档模型 + Tool Catalog 做真实规划。
    """
    try:
        from app.core.llm import build_chat_model
        from langchain_core.messages import HumanMessage, SystemMessage

        model = build_chat_model("reasoning", temperature=0.2)
        system_prompt = (
            agent_config.system_prompt
            or "你是一个任务规划助手。根据用户输入，生成 1-5 个执行步骤。"
            "每步含 description（步骤描述）和 tool（工具名，从 file_search/file_read/file_write/web_search/web_scrape/system_monitor 中选，无工具用 none）。"
            '返回 JSON 数组，如 [{"order":1,"description":"搜索文件","tool":"file_search"}]。'
            "只返回 JSON 数组，不要其他文本。"
        )
        messages = [
            SystemMessage(content=system_prompt),
            HumanMessage(content=f"用户输入：{input_text}"),
        ]
        result = await model.ainvoke(messages)
        content = result.content if hasattr(result, "content") else str(result)
        # 解析 JSON 数组
        import json
        import re
        # 兼容 LLM 输出可能包裹 ```json ... ``` 的情况
        match = re.search(r"\[.*\]", content, re.DOTALL)
        if not match:
            raise ValueError("LLM 输出未找到 JSON 数组")
        steps = json.loads(match.group(0))
        # 校验字段
        normalized = []
        for i, step in enumerate(steps, 1):
            normalized.append({
                "order": int(step.get("order", i)),
                "description": str(step.get("description", "")),
                "tool": str(step.get("tool", "none")),
            })
        return normalized or [{"order": 1, "description": "直接执行用户请求", "tool": "none"}]
    except Exception as exc:  # noqa: BLE001 - 规划失败降级为单步
        logger.warning("生成计划失败，降级为单步 goal：%s", type(exc).__name__)
        return [{"order": 1, "description": "直接执行用户请求", "tool": "none"}]


async def _call_llm_for_reply(
    agent_config: AgentConfig,
    conversation_history: list[dict[str, str]],
) -> str:
    """调用 LLM 生成回复（P1 单轮，无工具循环）。

    TODO(P1 后期)：接入 ``app/tools/registry.py`` + LangChain ``bind_tools`` 做 ReAct 工具循环。
    """
    from app.core.llm import build_chat_model
    from langchain_core.messages import AIMessage, HumanMessage, SystemMessage

    model = build_chat_model("chat", temperature=agent_config.temperature)
    messages: list[Any] = []
    if agent_config.system_prompt:
        messages.append(SystemMessage(content=agent_config.system_prompt))
    for msg in conversation_history:
        if msg["role"] == "user":
            messages.append(HumanMessage(content=msg["content"]))
        elif msg["role"] == "assistant":
            messages.append(AIMessage(content=msg["content"]))
    result = await model.ainvoke(messages)
    return result.content if hasattr(result, "content") else str(result)


# ---------------------------------------------------------------------------
# plan 模式确认机制（节点函数内调用）
# ---------------------------------------------------------------------------


async def _mark_waiting_confirmation(ctx: TaskRunContext, plan_steps: list[dict[str, Any]]) -> None:
    """标记任务为等待用户确认（plan 节点结束时调用）。"""
    ctx.waiting_confirmation = True
    ctx.confirmed_plan_steps = plan_steps


__all__ = [
    "TaskGraphState",
    "TaskRunContext",
    "build_task_graph",
    "get_run_context",
    "list_running_tasks",
    "start_agent",
    "stop_agent",
    "stop_task",
    "submit_task",
    "submit_user_input",
]
