"""任务级安全恢复：checkpoint 短视图 + waiting_input 重挂（H3-02）。

是什么
------
Java 执行层在创建 target run 后调用本模块：只允许 ``waiting_input_rehang``，
重新挂起 plan / clarify，**不** ``Command(resume)``、不执行工具、不猜用户决策。

为什么独立
----------
``orchestrator`` 已持有共享编译图、落盘 checkpointer、面包屑与心跳；本模块只做
「读 checkpoint 短视图」与「按唯一 interrupt 重发卡片并置 waiting_input」，
不复制图/检查点逻辑，也不直读 Python SQLite（Java 经内部 HTTP 调用）。

安全口径
--------
- checkpoint 视图只返回短字段（state/interrupts/boundary/unknown_tool/
  unfinished_non_idempotent_write），不含消息、工具参数、正文或密钥；
- 无法确认 §8.3 干净边界（非 plan/clarify 单中断）时一律 ``dirty/unknown``，
  ``unknown_tool``/``unfinished_non_idempotent_write`` 取 True（fail-closed）；
- 重挂失败显式抛 ``ApiError``，不伪造 succeeded；
- 成功后 best-effort 上报 ``run_recovered`` canonical 事件（producer=python，
  payload 仅 recovery_id + divergences 枚举；事件失败不回滚已重挂的卡片）；
- 不调用 ``Command(resume)``，不写业务表。
"""

from __future__ import annotations

import logging
from collections.abc import Mapping
from typing import Any, Optional

from app.schemas.common import ApiError, ErrorCode

logger = logging.getLogger(__name__)

__all__ = [
    "HANDOFF_READ_TIMEOUT_SECONDS",
    "POLICY_WAITING_INPUT_REHANG",
    "checkpoint_view",
    "read_latest_handoff",
    "rehang",
]

#: H3-02 唯一允许的恢复策略（与 Java ``RecoveryEligibilityService`` 同值）。
POLICY_WAITING_INPUT_REHANG = "waiting_input_rehang"

#: CLC-R1：latest handoff 读取超时（秒）：恢复链路只做一次快速读取，失败按缺失处理。
HANDOFF_READ_TIMEOUT_SECONDS = 3.0

_KIND_PLAN = "plan"
_KIND_CLARIFY = "clarify"
_KIND_UNSUPPORTED = "other"

_WAITING_NODES = frozenset({"await_confirmation", "clarify"})


# ---------------------------------------------------------------------------
# 公共入口
# ---------------------------------------------------------------------------


async def checkpoint_view(
    task_id: int,
    source_run_id: str,
    *,
    graph: Any = None,
    restore_ctx: Any = None,
) -> dict[str, Any]:
    """读取任务 checkpoint 的短视图（无副作用）。

    Args:
        task_id: 任务 ID。
        source_run_id: 源 run（``task_runs.run_id``）；只用于回显，不参与定位 thread。
        graph: 测试注入的编译图；缺省复用 ``orchestrator._get_task_graph()``。
        restore_ctx: 测试注入的面包屑恢复函数；缺省走 orchestrator。

    Raises:
        ApiError: 参数非法 / checkpoint 不存在或不可读（404/409）。
    """
    _validate_ids(task_id, source_run_id)
    snapshot = await _load_snapshot(task_id, graph=graph, restore_ctx=restore_ctx)
    if snapshot is None:
        raise ApiError(ErrorCode.NOT_FOUND, f"任务 {task_id} 的 checkpoint 不存在",
                       http_status=404)
    payloads, node_names = _interrupt_payloads(snapshot)
    kind = _single_kind(payloads)
    state = _infer_state(snapshot, payloads)
    boundary, unknown_tool, unfinished_write = _boundary(
        snapshot, payloads, node_names, kind
    )
    return {
        "task_id": int(task_id),
        "source_run_id": str(source_run_id),
        "state": state,
        "interrupts": len(payloads),
        "boundary": boundary,
        "unknown_tool": unknown_tool,
        "unfinished_non_idempotent_write": unfinished_write,
    }


async def rehang(
    task_id: int,
    source_run_id: str,
    target_run_id: str,
    recovery_id: str,
    policy: str,
    *,
    graph: Any = None,
    restore_ctx: Any = None,
) -> dict[str, Any]:
    """恢复重挂入口（H3-03 路由）。

    ``VERBOT_EFFECT_RESUME_ENABLED=false``（默认）→ 直连 :func:`_rehang_direct`；
    开启后 → 先落 ``resume:{recovery_id}`` Effect，再同步 claim/执行/ack：
    进程在 ``graph_started`` 之前崩溃可安全重放，之后崩溃不自动重放。
    """
    from app.core import resume_effect  # noqa: WPS433 - 避免循环导入

    if resume_effect.enabled():
        return await resume_effect.run_resume_effect(
            task_id=task_id,
            source_run_id=source_run_id,
            target_run_id=target_run_id,
            recovery_id=recovery_id,
            policy=policy,
        )
    return await _rehang_direct(
        task_id, source_run_id, target_run_id, recovery_id, policy,
        graph=graph, restore_ctx=restore_ctx,
    )


async def _rehang_direct(
    task_id: int,
    source_run_id: str,
    target_run_id: str,
    recovery_id: str,
    policy: str,
    *,
    graph: Any = None,
    restore_ctx: Any = None,
) -> dict[str, Any]:
    """把 waiting_input 任务重新挂起（plan/clarify），只重发卡片，不续跑。

    执行顺序（失败显式抛错，不伪造成功）：
      1. 校验 policy 白名单与 run 对；
      2. 恢复面包屑 ctx（或进程内 ctx），把 ``ctx.run_id`` 置 target 并写回面包屑；
      3. 启动 run 心跳；
      4. 读取 checkpoint 唯一 interrupt（0/多中断一律拒绝）；
      5. plan：``_emit_plan_review`` + ``_park_for_plan_confirmation``；
         clarify：**绕过** ``_emit_card_once`` 去重直接重发澄清卡 + 置 waiting_input；
      6. 返回短结果（不返回卡片正文）。

    Raises:
        ApiError: 非法策略 / 无运行上下文 / 非唯一中断 / 不支持的挂起类型。
    """
    _validate_ids(task_id, source_run_id)
    target = _require_text(target_run_id, "target_run_id")
    recovery = _require_text(recovery_id, "recovery_id")
    if source_run_id.strip().lower() == target.lower():
        raise ApiError(ErrorCode.PARAM_INVALID, "source_run_id 与 target_run_id 不得相同",
                       http_status=400)
    if policy != POLICY_WAITING_INPUT_REHANG:
        raise ApiError(ErrorCode.PARAM_INVALID,
                       f"不支持的恢复策略（H3-02 仅 {POLICY_WAITING_INPUT_REHANG}）",
                       http_status=400)

    from app.core import orchestrator  # noqa: WPS433 - 避免模块加载期循环

    loader = restore_ctx or orchestrator._restore_ctx_breadcrumb
    ctx = orchestrator._running_tasks.get(int(task_id))
    if ctx is None:
        ctx = await loader(int(task_id))
    if ctx is None:
        raise ApiError(ErrorCode.NOT_FOUND,
                       f"任务 {task_id} 缺少可恢复的运行上下文（面包屑不存在）",
                       http_status=409)

    # 1) run_id 切到 target 后再写面包屑：后续心跳/回调都按新 attempt 记账。
    ctx.run_id = target
    orchestrator._running_tasks[int(task_id)] = ctx
    await orchestrator._remember_ctx_breadcrumb(ctx)
    orchestrator._start_run_heartbeat(ctx)

    snapshot = await _load_snapshot(task_id, graph=graph, restore_ctx=loader)
    if snapshot is None:
        raise ApiError(ErrorCode.NOT_FOUND, f"任务 {task_id} 的 checkpoint 不存在",
                       http_status=409)
    payloads, node_names = _interrupt_payloads(snapshot)
    if len(payloads) != 1:
        raise ApiError(ErrorCode.INTERNAL_ERROR,
                       f"checkpoint 中断数量不是 1（实际 {len(payloads)}），拒绝重挂",
                       http_status=409)
    payload = payloads[0]
    kind = _interrupt_kind(payload)
    if kind == _KIND_UNSUPPORTED:
        raise ApiError(ErrorCode.INTERNAL_ERROR,
                       "checkpoint 挂起类型不是 plan/clarify，拒绝重挂",
                       http_status=409)
    if kind == _KIND_PLAN and node_names and not ("await_confirmation" in node_names):
        # 计划载荷却不在确认节点：无法证明干净边界，fail-closed。
        raise ApiError(ErrorCode.INTERNAL_ERROR,
                       "plan 中断不在 await_confirmation 节点，拒绝重挂",
                       http_status=409)

    # 续跑必须记到**新 attempt**：把 checkpoint 内的 run_id 重绑到 target，
    # 否则 Command(resume) 之后的状态回调/心跳仍带旧（已 ended）run。
    # 只更新 run_id 通道，不 resume、不动其它状态；失败 fail-closed。
    compiled, config = _task_config(int(task_id), graph=graph)
    # CLC-R1/03 §4.4：恢复前读取 latest handoff，只作为背景注入（不自动执行 next_action）。
    update_values: dict[str, Any] = {"run_id": target}
    from app.core.config import settings  # noqa: WPS433 - 惰性读取开关

    if bool(getattr(settings, "context_handoff_enabled", False)):
        handoff_payload = await read_latest_handoff(
            task_id=int(task_id),
            user_id=int(getattr(ctx, "user_id", 0) or 0),
        )
        update_values["context_resumed"] = True
        update_values["handoff_missing"] = handoff_payload is None
        if handoff_payload is not None:
            update_values["handoff_contract"] = handoff_payload
        logger.info(
            "恢复读取 latest handoff：task_id=%s found=%s",
            task_id,
            handoff_payload is not None,
        )
    try:
        await compiled.aupdate_state(config, update_values)
    except Exception as exc:  # noqa: BLE001 - 无法重绑则续跑会写错 run，必须拒绝
        logger.warning("重绑 checkpoint run_id 失败：task_id=%s error=%s",
                       task_id, type(exc).__name__)
        raise ApiError(ErrorCode.INTERNAL_ERROR,
                       "更新 checkpoint run_id 失败，拒绝重挂",
                       http_status=409) from exc

    state = _state_mapping(ctx)
    if kind == _KIND_PLAN:
        ctx.waiting_clarify = False
        plan_steps = list(payload.get("plan_steps") or [])
        await orchestrator._emit_plan_review(
            state,
            plan_steps,
            plan_hash=payload.get("plan_hash"),
            plan_version=payload.get("plan_version"),
        )
        # 统一处置：置 waiting_input、状态回调 Java、通知、写回面包屑。
        await orchestrator._park_for_plan_confirmation(ctx, payload)
    else:
        await _reemit_clarify_card(state, payload)
        ctx.waiting_clarify = True
        ctx.waiting_confirmation = False
        await orchestrator._remember_ctx_breadcrumb(ctx)
        await _mark_waiting_input(ctx)

    logger.info(
        "恢复重挂完成：task_id=%s source_run_id=%s target_run_id=%s recovery_id=%s kind=%s",
        task_id, source_run_id, target, recovery, kind,
    )
    # 卡片已重发/已置 waiting_input：事件只是证据，失败不回滚重挂（best-effort）。
    await _emit_recovered(int(task_id), recovery, target, kind)
    return {
        "task_id": int(task_id),
        "source_run_id": str(source_run_id),
        "target_run_id": target,
        "recovery_id": recovery,
        "policy": policy,
        "kind": kind,
        "status": "waiting_input",
    }


# ---------------------------------------------------------------------------
# checkpoint 读取与判定投影
# ---------------------------------------------------------------------------


def _task_config(task_id: int, *, graph: Any = None,
                 ctx: Any = None) -> tuple[Any, dict[str, Any]]:
    """返回 (编译图, LangGraph config)；使用给定/进程内 ctx 确定 thread_id。"""
    from app.core import orchestrator  # noqa: WPS433

    compiled = graph or orchestrator._get_task_graph()
    if ctx is None:
        ctx = orchestrator._running_tasks.get(int(task_id))
    legacy_thread_id = getattr(ctx, "legacy_thread_id", None) if ctx is not None else None
    config = {
        "configurable": {
            "thread_id": orchestrator._task_thread_id(
                session_id=getattr(ctx, "session_id", None) if ctx is not None else None,
                user_id=getattr(ctx, "user_id", 0) if ctx is not None else 0,
                agent_id=getattr(ctx, "agent_id", 0) if ctx is not None else 0,
                task_id=int(task_id),
                legacy_thread_id=legacy_thread_id or None,
            )
        }
    }
    return compiled, config


async def _load_snapshot(task_id: int, *, graph: Any = None,
                         restore_ctx: Any = None) -> Any:
    """读取 LangGraph 最新 StateSnapshot；无 checkpoint 返回 None。"""
    from app.core import orchestrator  # noqa: WPS433

    ctx = orchestrator._running_tasks.get(int(task_id))
    if ctx is None:
        loader = restore_ctx or orchestrator._restore_ctx_breadcrumb
        try:
            ctx = await loader(int(task_id))
        except Exception:  # noqa: BLE001 - 面包屑只用于 legacy thread，缺失不阻断 task:{id}
            ctx = None
    compiled, config = _task_config(int(task_id), graph=graph, ctx=ctx)
    try:
        snapshot = await compiled.aget_state(config)
    except Exception as exc:  # noqa: BLE001 - checkpoint 不可读必须显式失败
        logger.warning("读取 checkpoint 失败：task_id=%s error=%s", task_id, type(exc).__name__)
        raise ApiError(ErrorCode.INTERNAL_ERROR, "checkpoint 不可读", http_status=409) from exc
    if snapshot is None:
        return None
    values = getattr(snapshot, "values", None)
    created_at = getattr(snapshot, "created_at", None)
    if created_at is None and (not values) and not getattr(snapshot, "next", ()):
        return None
    return snapshot


def _interrupt_payloads(snapshot: Any) -> tuple[list[Any], set[str]]:
    """取所有待处理 interrupt 的 value，并收集当前活跃节点名。"""
    payloads: list[Any] = []
    interrupts = getattr(snapshot, "interrupts", None)
    if interrupts:
        for item in interrupts:
            payloads.append(getattr(item, "value", item))
    else:
        for task in getattr(snapshot, "tasks", ()) or ():
            for item in getattr(task, "interrupts", ()) or ():
                payloads.append(getattr(item, "value", item))
    nodes: set[str] = set()
    for task in getattr(snapshot, "tasks", ()) or ():
        name = getattr(task, "name", None)
        if name:
            nodes.add(str(name))
    for name in getattr(snapshot, "next", ()) or ():
        nodes.add(str(name))
    return payloads, nodes


def _interrupt_kind(payload: Any) -> str:
    """按冻结键集识别挂起类型（clarify 卡 / plan 确认 / 其它）。"""
    if not isinstance(payload, Mapping):
        return _KIND_UNSUPPORTED
    if "resumeToken" in payload and "status" in payload:
        return _KIND_CLARIFY
    if "plan_steps" in payload or "ask" in payload:
        return _KIND_PLAN
    return _KIND_UNSUPPORTED


def _single_kind(payloads: list[Any]) -> str:
    return _interrupt_kind(payloads[0]) if len(payloads) == 1 else _KIND_UNSUPPORTED


def _infer_state(snapshot: Any, payloads: list[Any]) -> str:
    if payloads:
        return "waiting_input"
    values = getattr(snapshot, "values", None) or {}
    if values.get("error"):
        return "error"
    if getattr(snapshot, "next", ()):
        return "executing"
    if values:
        return "done"
    return "idle"


def _boundary(snapshot: Any, payloads: list[Any], nodes: set[str],
              kind: str) -> tuple[str, bool, bool]:
    """返回 (boundary, unknown_tool, unfinished_non_idempotent_write)。

    只有「唯一 plan/clarify 中断且活跃节点属于等待节点」才认为是干净
    waiting_input 边界；其余一律 dirty/unknown，并在无法枚举工具账本时
    把 unknown_tool/unfinished_write 置 True（fail-closed）。
    """
    if len(payloads) == 1 and kind in (_KIND_PLAN, _KIND_CLARIFY) and (
        not nodes or bool(nodes & _WAITING_NODES)
    ):
        if kind == _KIND_CLARIFY and "clarify" not in nodes and nodes:
            return "dirty", True, True
        if kind == _KIND_PLAN and "await_confirmation" not in nodes and nodes:
            return "dirty", True, True
        # plan 在执行前、clarify 在执行前：checkpoint 中没有工具执行。
        return "waiting_input", False, False
    if len(payloads) == 0:
        values = getattr(snapshot, "values", None) or {}
        if values and not getattr(snapshot, "next", ()):
            return "clean", False, False
        return "unknown", True, True
    if len(payloads) > 1:
        return "dirty", True, True
    return "unknown", True, True


# ---------------------------------------------------------------------------
# 重挂辅助
# ---------------------------------------------------------------------------


def _state_mapping(ctx: Any) -> dict[str, Any]:
    """把运行上下文投影成 orchestrator 事件函数所需的最小 state（不落库）。"""
    return {
        "task_id": int(getattr(ctx, "task_id")),
        "agent_id": int(getattr(ctx, "agent_id", 0) or 0),
        "user_id": int(getattr(ctx, "user_id", 0) or 0),
        "session_id": str(getattr(ctx, "session_id", "") or ""),
        "agent_config": getattr(ctx, "agent_config", None),
        "context_isolated": False,
    }


async def _reemit_clarify_card(state: Mapping[str, Any], card: Mapping[str, Any]) -> None:
    """绕过 ``_emit_card_once`` 去重，原样重发澄清卡（metadata.clarify）。"""
    from app.core import clarify as clarify_module  # noqa: WPS433
    from app.core import orchestrator  # noqa: WPS433

    content = clarify_module._card_content(card)
    await orchestrator._emit_conversation_message(
        state,  # type: ignore[arg-type]
        role="assistant",
        content=content,
        metadata={"clarify": dict(card)},
    )


async def _mark_waiting_input(ctx: Any) -> None:
    """clarify 重挂后置 waiting_input（Agent 状态 + Java 任务状态 + 通知，均 best-effort）。"""
    state = _state_mapping(ctx)
    task_id = state["task_id"]
    try:
        from app.core.state import set_agent_status  # noqa: WPS433

        agent_config = getattr(ctx, "agent_config", None)
        await set_agent_status(
            user_id=state["user_id"],
            agent_id=state["agent_id"],
            agent_name=str(getattr(agent_config, "name", "") or "agent"),
            status="waiting_input",
            task_id=task_id,
            message="等待你补充澄清信息",
        )
    except Exception as exc:  # noqa: BLE001 - 状态置位失败不改变「卡已重发」事实
        logger.warning("重挂 clarify 置 Agent 状态失败：task_id=%s error=%s",
                       task_id, type(exc).__name__)
    try:
        from app.services.java_callback import get_java_callback_client  # noqa: WPS433

        await get_java_callback_client().report_task_status(
            task_id=task_id,
            status="waiting_input",
            run_id=str(getattr(ctx, "run_id", "") or ""),
        )
    except Exception as exc:  # noqa: BLE001
        logger.warning("重挂 clarify 回调 Java 状态失败：task_id=%s error=%s",
                       task_id, type(exc).__name__)


async def _emit_recovered(
    task_id: int, recovery_id: str, target_run_id: str, kind: str
) -> bool:
    """上报 ``run_recovered``（critical 批模式，best-effort 不阻断已完成的重挂）。

    semantic_key 按契约 ``task:{task_id}:run:{run_id}:recovered:{recovery_id}``
    （run_id=target），同一恢复重试时 event_id 稳定、Java 侧幂等去重。
    """
    from app.services import semantic_events  # noqa: WPS433 - 惰性导入避免循环

    semantic_key = f"task:{task_id}:run:{target_run_id}:recovered:{recovery_id}"
    try:
        return await semantic_events.emit(
            event_type="run_recovered",
            task_id=task_id,
            semantic_key=semantic_key,
            payload={"recovery_id": recovery_id, "divergences": []},
            run_id=target_run_id,
        )
    except Exception as exc:  # noqa: BLE001 - 事件不得掩盖「重挂已完成」事实
        logger.warning(
            "run_recovered 上报异常（不影响重挂）：task_id=%s recovery_id=%s kind=%s error=%s",
            task_id, recovery_id, kind, type(exc).__name__,
        )
        return False


# ---------------------------------------------------------------------------
# CLC-R1：latest handoff 只读消费（测试可注入 client factory）
# ---------------------------------------------------------------------------

#: 可替换的内部客户端工厂（测试用 MockTransport 注入；生产用 app.core.http）。
_handoff_client_factory: Optional[Any] = None


def _new_handoff_client(**kwargs: Any) -> Any:
    factory = _handoff_client_factory
    if factory is None:
        from app.core.http import internal_async_client  # noqa: WPS433

        factory = internal_async_client
    return factory(**kwargs)


async def read_latest_handoff(
    *,
    task_id: int,
    user_id: int,
    run_id: Optional[str] = None,
) -> Optional[dict[str, Any]]:
    """读取该用户该任务最新一条 handoff 契约；缺失/失败返回 ``None``（不伪造）。

    - 404 / 非 2xx / 网络异常 / 响应非法 → ``None``（恢复继续，标记 ``handoff_missing``）；
    - 只读 GET；不写表、不推进任务状态、不缓存正文；
    - 日志只记 ``task_id/status``，不记 payload 正文/密钥。
    """
    if int(task_id) <= 0 or int(user_id) <= 0:
        return None
    from app.core.config import settings  # noqa: WPS433

    try:
        internal_key = settings.require_internal_callback_key()
    except RuntimeError:
        logger.warning("latest handoff 读取不可用：INTERNAL_KEY 未配置")
        return None
    path = f"/api/v1/callback/tasks/{int(task_id)}/handoffs/latest"
    params: dict[str, Any] = {"user_id": int(user_id)}
    if run_id:
        params["run_id"] = str(run_id)
    client = _new_handoff_client(
        base_url=str(settings.java_api_base_url).rstrip("/"),
        timeout=HANDOFF_READ_TIMEOUT_SECONDS,
        headers={"X-Internal-Key": internal_key, "Accept": "application/json"},
    )
    try:
        response = await client.request("GET", path, params=params)
        status = int(getattr(response, "status_code", 0) or 0)
        if status == 404:
            return None
        if not 200 <= status < 300:
            logger.warning("latest handoff 读取失败（按缺失处理）：task_id=%s http=%s", task_id, status)
            return None
        body = response.json()
    except Exception as exc:  # noqa: BLE001 - 恢复链路的旁路信息，失败不阻断
        logger.warning(
            "latest handoff 读取异常（按缺失处理）：task_id=%s error=%s",
            task_id,
            type(exc).__name__,
        )
        return None
    finally:
        try:
            await client.aclose()
        except Exception:  # noqa: BLE001
            pass

    data = body.get("data") if isinstance(body, Mapping) else None
    payload = data.get("payload_json") if isinstance(data, Mapping) else None
    if isinstance(payload, str):
        import json  # noqa: WPS433

        try:
            payload = json.loads(payload)
        except ValueError:
            logger.warning("latest handoff payload_json 非法 JSON：task_id=%s", task_id)
            return None
    if not isinstance(payload, Mapping):
        return None
    return dict(payload)


# ---------------------------------------------------------------------------
# 参数校验
# ---------------------------------------------------------------------------


def _validate_ids(task_id: int, source_run_id: str) -> None:
    if not isinstance(task_id, int) or task_id <= 0:
        raise ApiError(ErrorCode.PARAM_INVALID, "task_id 必须为正整数", http_status=400)
    _require_text(source_run_id, "source_run_id")


def _require_text(value: Optional[str], field: str) -> str:
    text = str(value or "").strip()
    if not text:
        raise ApiError(ErrorCode.PARAM_INVALID, f"{field} 不能为空", http_status=400)
    if len(text) > 64:
        raise ApiError(ErrorCode.PARAM_INVALID, f"{field} 过长", http_status=400)
    return text