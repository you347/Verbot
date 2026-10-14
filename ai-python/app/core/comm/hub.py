"""本文件用途
------------
通信中心（Hub）：编排多 Agent 通信的 **8 步流程** ——
``权限 → 共享记忆命中 → 去重/复用 → 规则放行｜转管理者 → 转发 → Schema 校验
→ 通信日志 → 按需回写共享记忆``，并在第 7 步经回调把消息审计写入 Java ``agent_messages``。

在 8 步流程**之前**设「第 0 步：工作区隔离」：不同工作区的 Agent 之间一律拒绝通信
（**代码强制**，非提示词约束；判定数据源为可注入的 ``WorkspaceResolver``）。

依据契约
--------
- ``doc/电子规划/p2/M1_最小闭环任务书.md`` M1-D
  - 【动作】③ 8 步流程；② 规则放行；④ 最小守卫。
  - 【已知陷阱】① 规则请求零 LLM；④ 管理者只审批、不逐条重写消息。
  - 【上报条件】消息落库经回调（表已在 G0 覆盖）。
- ``doc/架构决策记录.md`` §5（边界铁律：业务表只有 Java 能写，Python 经回调落库）。
- ``contracts/openapi/java-api.yaml`` ``POST /api/v1/callback/messages``。
- ``app/core/comm/{message,rule_engine,guard}.py``。

主要责任模块
------------
核心闭环节点；业务 Agent 必须经本 Hub 通信（程序强制，不得绕过直连）。

可测试性
--------
所有外部依赖（权限、共享记忆、转发、审批、Schema 校验、回调）均以**依赖注入**方式
接入，默认实现为进程内安全兜底，因此**无需 MySQL / Redis / LLM 即可单测**。
"""

from __future__ import annotations

import logging
import threading
from dataclasses import dataclass, field
from typing import Any, Literal, Optional, Protocol, Sequence

from app.core.comm.guard import CommGuard
from app.core.comm.message import (
    AgentMessage,
    MessageStatus,
    build_response,
)
from app.core.comm.rule_engine import RuleAction, RuleEngine

logger = logging.getLogger(__name__)

#: 通信结果类别
DispatchOutcome = Literal["answered", "reused", "forwarded", "blocked", "pending"]


# ---------------------------------------------------------------------------
# 依赖协议（均可注入；默认实现见文件末尾）
# ---------------------------------------------------------------------------


class PermissionProvider(Protocol):
    """第 1 步：通信权限校验（越权拦截）。"""

    def is_allowed(
        self,
        *,
        sender_agent_id: int,
        recipient_agent_id: Optional[int],
        info_scope: Optional[dict[str, Any]],
        message_type: str,
    ) -> tuple[bool, str]:
        ...


class WorkspaceResolver(Protocol):
    """第 0 步：工作区隔离 —— 解析 Agent 所属工作区（用于跨工作区拒绝判定）。"""

    def workspace_of(self, *, agent_id: int) -> Optional[int]:
        ...


class SharedMemoryProvider(Protocol):
    """第 2 / 8 步：共享记忆命中与按需回写。"""

    async def lookup(self, *, message: AgentMessage) -> Optional[dict[str, Any]]:
        ...

    async def write_back(
        self, *, message: AgentMessage, response: AgentMessage
    ) -> None:
        ...


class MessageDispatcher(Protocol):
    """第 5 步：转发至接收方并取回结构化应答正文。"""

    async def dispatch(self, *, message: AgentMessage) -> dict[str, Any]:
        ...


class ManagerApprover(Protocol):
    """第 4 步（ESCALATE 分支）：管理者语义审批（可能使用 LLM）。"""

    async def approve(self, *, message: AgentMessage) -> "ApprovalResult":
        ...


class SchemaValidator(Protocol):
    """第 6 步：按能力契约校验响应正文。"""

    def validate(
        self, *, message: AgentMessage, response: AgentMessage
    ) -> tuple[bool, str]:
        ...


class CallbackReporter(Protocol):
    """第 7 步：通信日志（回调 Java ``agent_messages``）。"""

    async def report(self, *, message: AgentMessage) -> Optional[dict[str, Any]]:
        ...


@dataclass(frozen=True)
class ApprovalResult:
    """管理者审批结果。"""

    approved: bool
    reason: str = ""
    used_llm: bool = False


@dataclass
class DispatchResult:
    """一次通信处理的结果。"""

    outcome: DispatchOutcome
    status: MessageStatus
    request: AgentMessage
    response: Optional[AgentMessage] = None
    reason: str = ""
    used_llm: bool = False
    reported: bool = False
    steps: list[str] = field(default_factory=list)


# ---------------------------------------------------------------------------
# Hub
# ---------------------------------------------------------------------------


class CommunicationHub:
    """通信中心：8 步流程编排。"""

    def __init__(
        self,
        *,
        guard: Optional[CommGuard] = None,
        rule_engine: Optional[RuleEngine] = None,
        permission_provider: Optional[PermissionProvider] = None,
        shared_memory: Optional[SharedMemoryProvider] = None,
        dispatcher: Optional[MessageDispatcher] = None,
        approver: Optional[ManagerApprover] = None,
        schema_validator: Optional[SchemaValidator] = None,
        callback_reporter: Optional[CallbackReporter] = None,
        write_back_memory: bool = False,
        workspace_resolver: Optional[WorkspaceResolver] = None,
    ) -> None:
        self._guard = guard or CommGuard()
        self._rules = rule_engine or RuleEngine()
        self._permission = permission_provider or _AllowAllPermission()
        self._memory = shared_memory
        self._dispatcher = dispatcher or _EchoDispatcher()
        self._approver = approver
        self._validator = schema_validator or _PassThroughValidator()
        self._reporter = callback_reporter
        self._write_back = write_back_memory
        # 第 0 步：工作区隔离的数据源（默认取进程内注册表；未登记的 Agent 不参与判定）。
        self._workspace_resolver = (
            workspace_resolver if workspace_resolver is not None else get_workspace_registry()
        )

    async def send(
        self,
        request: AgentMessage,
        *,
        chain: Sequence[int] = (),
    ) -> DispatchResult:
        """按 8 步流程处理一次通信请求。

        Args:
            request: 统一消息模型请求（``dedup_key`` 缺失时自动计算）。
            chain: 当前调用链路径（含发起方；用于深度预算与循环检测）。
        """
        request = request.model_copy(deep=True)
        request.ensure_dedup_key()
        steps: list[str] = []
        chain = tuple(chain) + (request.sender_agent_id,)

        # 第 0 步：工作区隔离（代码强制：跨工作区请求一律拒绝，先于权限校验）
        block_reason = self._workspace_isolation_reason(request)
        steps.append("workspace_isolation")
        if block_reason:
            return await self._finish_blocked(request, block_reason, steps)

        # 第 1 步：权限
        allowed, reason = self._permission.is_allowed(
            sender_agent_id=request.sender_agent_id,
            recipient_agent_id=request.recipient_agent_id,
            info_scope=request.info_scope,
            message_type=request.message_type,
        )
        steps.append("permission")
        if not allowed:
            return await self._finish_blocked(
                request, f"权限校验未通过：{reason or '越权请求'}", steps
            )

        # 第 2 步：共享记忆命中
        if self._memory is not None:
            hit = await self._memory.lookup(message=request)
            steps.append("shared_memory")
            if hit and hit.get("body"):
                response = build_response(request, body=hit["body"])
                return await self._finish_answered(
                    request, response, "共享记忆命中，直接复用", steps, outcome="reused"
                )

        # 第 3 步：去重 / 复用
        reused = self._guard.find_reuse(request.dedup_key or "")
        steps.append("dedup")
        if reused is not None:
            response = build_response(request, body=reused.get("body", reused))
            return await self._finish_answered(
                request, response, "命中去重缓存，复用既有响应", steps, outcome="reused"
            )

        # 第 3.5 步：最小守卫（预算硬兜底 → 分层循环检测）
        decision = self._guard.precheck(
            task_id=request.task_id,
            chain=chain,
            sender_agent_id=request.sender_agent_id,
            recipient_agent_id=request.recipient_agent_id,
            token_budget=request.token_budget,
        )
        steps.append("guard")
        if not decision.allowed:
            return await self._finish_blocked(request, decision.reason, steps)

        # 第 4 步：规则放行｜转管理者
        verdict = self._rules.evaluate(request)
        steps.append("rule_engine")
        used_llm = False
        if verdict.action is RuleAction.REJECT:
            return await self._finish_blocked(request, verdict.reason, steps)

        if verdict.action is RuleAction.PASS:
            if verdict.rule == "protocol":
                body = self._rules.protocol_response_body(request)
            else:
                body = self._rules.handle(request, verdict.rule or "")
            response = build_response(request, body=body)
            final_status: MessageStatus = "answered"
            outcome: DispatchOutcome = "answered"
        else:  # ESCALATE —— 转管理者语义审批（可能用 LLM）
            if self._approver is None:
                request.status = "pending"
                return await self._finish_pending(
                    request, "转管理者审批：未配置审批器（由 M1-E 提供）", steps
                )
            approval = await self._approver.approve(message=request)
            used_llm = approval.used_llm
            if not approval.approved:
                request.status = "rejected"
                return await self._finish_blocked(
                    request, f"管理者审批未通过：{approval.reason}", steps
                )
            forwarded = await self._dispatcher.dispatch(message=request)
            steps.append("dispatch")
            response = build_response(request, body=forwarded, status="forwarded")
            final_status = "forwarded"
            outcome = "forwarded"

        # 第 5 步：转发登记（放行后累计预算与调用链）
        self._guard.commit(
            task_id=request.task_id,
            sender_agent_id=request.sender_agent_id,
            recipient_agent_id=request.recipient_agent_id,
        )

        # 第 6 步：Schema 校验
        ok, schema_reason = self._validator.validate(message=request, response=response)
        steps.append("schema")
        if not ok:
            request.status = "error"
            return await self._finish_blocked(
                request, f"响应不符合能力契约 Schema：{schema_reason}", steps
            )

        # 命中规则/协议 → 无需外部转发调用（已在规则引擎内应答）；ESCALATE 已在上方 dispatch
        if "dispatch" not in steps:
            steps.append("dispatch")
        return await self._finish_answered(
            request,
            response,
            verdict.reason or "规则直接放行",
            steps,
            outcome=outcome,
            status=final_status,
            used_llm=used_llm,
        )

    def _workspace_isolation_reason(self, request: AgentMessage) -> str:
        """第 0 步：工作区隔离判定（代码强制）。

        规则（仅在能解析出工作区时判定，避免误伤「未登记工作区」的 M1 单工作区场景）：
          1. 发送方已登记工作区，且与消息声明的 ``workspace_id`` 不一致 → 拒绝（防伪造/越区）；
          2. 发送方（或消息声明的）工作区与接收方所属工作区不一致 → 拒绝（跨工作区通信）。

        Returns:
            拒绝原因字符串；放行返回空串。
        """
        resolver = self._workspace_resolver
        if resolver is None:
            return ""

        sender_ws = resolver.workspace_of(agent_id=request.sender_agent_id)
        if (
            sender_ws is not None
            and request.workspace_id is not None
            and sender_ws != request.workspace_id
        ):
            return (
                "跨工作区请求已拒绝：消息 workspace_id="
                f"{request.workspace_id} 与发送方所属工作区 {sender_ws} 不一致"
            )

        recipient_id = request.recipient_agent_id
        if recipient_id is None:
            return ""
        scope = sender_ws if sender_ws is not None else request.workspace_id
        recipient_ws = resolver.workspace_of(agent_id=recipient_id)
        if recipient_ws is not None and scope is not None and recipient_ws != scope:
            return (
                f"跨工作区请求已拒绝：发送方（工作区 {scope}）与接收方"
                f"（工作区 {recipient_ws}）不属于同一工作区"
            )
        return ""

    # ---------------- 收尾：日志（第 7 步）与回写（第 8 步） ----------------

    async def _finish_answered(
        self,
        request: AgentMessage,
        response: AgentMessage,
        reason: str,
        steps: list[str],
        *,
        outcome: DispatchOutcome = "answered",
        status: MessageStatus = "answered",
        used_llm: bool = False,
    ) -> DispatchResult:
        request.status = status
        self._guard.remember(request.dedup_key or "", response.model_dump())
        reported = await self._log(request, steps)
        await self._maybe_write_back(request, response)
        return DispatchResult(
            outcome=outcome,
            status=status,
            request=request,
            response=response,
            reason=reason,
            used_llm=used_llm,
            reported=reported,
            steps=steps,
        )

    async def _finish_blocked(
        self, request: AgentMessage, reason: str, steps: list[str]
    ) -> DispatchResult:
        if request.status not in ("rejected", "error"):
            request.status = "rejected"
        reported = await self._log(request, steps)
        return DispatchResult(
            outcome="blocked",
            status=request.status,
            request=request,
            reason=reason,
            reported=reported,
            steps=steps,
        )

    async def _finish_pending(
        self, request: AgentMessage, reason: str, steps: list[str]
    ) -> DispatchResult:
        reported = await self._log(request, steps)
        return DispatchResult(
            outcome="pending",
            status="pending",
            request=request,
            reason=reason,
            reported=reported,
            steps=steps,
        )

    async def _log(self, request: AgentMessage, steps: list[str]) -> bool:
        """第 7 步：通信日志（回调 Java；失败不阻断闭环，仅记录）。"""
        steps.append("comm_log")
        if self._reporter is None:
            return False
        try:
            await self._reporter.report(message=request)
            return True
        except Exception as exc:  # noqa: BLE001 - 回调失败不应阻断闭环
            logger.warning(
                "通信日志回调失败：dedup_key=%s status=%s error=%s",
                request.dedup_key, request.status, type(exc).__name__,
            )
            return False

    async def _maybe_write_back(
        self, request: AgentMessage, response: AgentMessage
    ) -> None:
        """第 8 步：按需回写共享记忆（默认关闭；开启时失败不阻断）。"""
        if not self._write_back or self._memory is None:
            return
        try:
            await self._memory.write_back(message=request, response=response)
        except Exception as exc:  # noqa: BLE001
            logger.warning("共享记忆回写失败：error=%s", type(exc).__name__)


# ---------------------------------------------------------------------------
# 默认（安全兜底）依赖实现
# ---------------------------------------------------------------------------


class _AllowAllPermission:
    """默认权限：放行（真实通信权限策略来自 ``agent_configs.comm_permissions``，M1-A 提供）。"""

    def is_allowed(
        self,
        *,
        sender_agent_id: int,
        recipient_agent_id: Optional[int],
        info_scope: Optional[dict[str, Any]],
        message_type: str,
    ) -> tuple[bool, str]:
        return True, ""


class _EchoDispatcher:
    """默认转发：确定性回显（零外部依赖、零 LLM）。"""

    async def dispatch(self, *, message: AgentMessage) -> dict[str, Any]:
        return {"echo": message.body or {}, "handled_by": message.recipient_agent_id}


class _PassThroughValidator:
    """默认 Schema 校验：真实能力契约校验需 ``agent_configs.capability_contract``（M1-A 提供）。"""

    def validate(
        self, *, message: AgentMessage, response: AgentMessage
    ) -> tuple[bool, str]:
        if response.body is None:
            return False, "响应正文为空"
        return True, ""


class JavaCallbackReporter:
    """默认回调上报：经 ``java_callback.report_message`` 写 ``agent_messages``。"""

    def __init__(self, client: Any = None) -> None:
        self._client = client

    async def report(self, *, message: AgentMessage) -> Optional[dict[str, Any]]:
        client = self._client
        if client is None:
            from app.services.java_callback import get_java_callback_client

            client = get_java_callback_client()
        return await client.report_message(message.to_callback_payload())


class DbSharedMemoryProvider:
    """共享记忆提供者（第 2/8 步）—— 直连 ``agent_memories``（ADR §5 允许 Python 直写）。

    M1-H 阻塞 A 修复：为通信中心第 8 步「按需回写共享记忆」提供真实落库实现，
    使 8 步流程可经真实 HTTP 端到端触发。第 2 步 ``lookup`` 保持确定性返回 ``None``
    （语义检索属 P3，不在 M1 范围）；``write_back`` 失败由 Hub 兜底，不阻断闭环。
    """

    def __init__(self, *, user_id: int) -> None:
        self._user_id = int(user_id)

    async def lookup(self, *, message: AgentMessage) -> Optional[dict[str, Any]]:
        return None

    async def write_back(self, *, message: AgentMessage, response: AgentMessage) -> None:
        import json

        from app.core.memory import AgentMemoryRecord, write_agent_memory

        agent_id = message.recipient_agent_id or message.sender_agent_id
        content = json.dumps(
            {"request": message.body or {}, "response": response.body or {}},
            ensure_ascii=False,
        )
        record = AgentMemoryRecord(
            user_id=self._user_id,
            agent_id=agent_id,
            workspace_id=message.workspace_id,
            category="experience",
            content=content,
            source="ai_auto",
        )
        await write_agent_memory(record)


def _default_approver() -> Optional[ManagerApprover]:
    """默认管理者审批器（ESCALATE 分支，唯一 LLM 语义角色）；导入失败则降级为 None。"""
    try:
        from app.core.orchestrator import ManagerAgent

        return ManagerAgent()
    except Exception as exc:  # noqa: BLE001 - 审批器不可用不阻断规则放行路径
        logger.warning("管理者审批器初始化失败：%s", type(exc).__name__)
        return None


class WorkspaceRegistry:
    """进程内 Agent→工作区注册表（工作区隔离判定数据源，线程安全）。

    Agent 启动/加载时（``AgentConfig.workspace_id`` 到达）调用 :meth:`register`
    登记归属；通信中心据此判定「不同工作区的 Agent 不能互相通信」。
    未登记的 Agent 返回 ``None``（不参与隔离判定，兼容 M1 单工作区）。
    """

    def __init__(self) -> None:
        self._map: dict[int, int] = {}
        self._lock = threading.Lock()

    def register(self, *, agent_id: int, workspace_id: int) -> None:
        """登记（或更新）某 Agent 所属工作区。"""
        with self._lock:
            self._map[int(agent_id)] = int(workspace_id)

    def unregister(self, *, agent_id: int) -> None:
        """移除某 Agent 的工作区登记（Agent 停止/销毁时调用）。"""
        with self._lock:
            self._map.pop(int(agent_id), None)

    def workspace_of(self, *, agent_id: int) -> Optional[int]:
        """返回某 Agent 的工作区 ID；未登记返回 ``None``。"""
        with self._lock:
            return self._map.get(int(agent_id))

    def clear(self) -> None:
        """清空登记（测试/重置用）。"""
        with self._lock:
            self._map.clear()


_workspace_registry: Optional[WorkspaceRegistry] = None


def get_workspace_registry() -> WorkspaceRegistry:
    """进程内单例工作区注册表（通信中心第 0 步隔离判定的默认数据源）。"""
    global _workspace_registry
    if _workspace_registry is None:
        _workspace_registry = WorkspaceRegistry()
    return _workspace_registry


_hub: Optional[CommunicationHub] = None


def build_communication_hub(
    *,
    write_back: bool = False,
    user_id: Optional[int] = None,
) -> CommunicationHub:
    """构建通信中心（默认注入 Java 回调上报器、工作区注册表、管理者审批器）。

    Args:
        write_back: 是否开启第 8 步「按需回写共享记忆」（需 ``user_id``）。
        user_id: 回写记忆的归属用户（``write_back=True`` 时必填）。
    """
    memory: Optional[SharedMemoryProvider] = None
    if write_back and user_id is not None:
        memory = DbSharedMemoryProvider(user_id=user_id)
    return CommunicationHub(
        callback_reporter=JavaCallbackReporter(),
        workspace_resolver=get_workspace_registry(),
        approver=_default_approver(),
        shared_memory=memory,
        write_back_memory=memory is not None,
    )


def get_communication_hub() -> CommunicationHub:
    """进程内单例通信中心（默认注入 Java 回调上报器与工作区注册表）。"""
    global _hub
    if _hub is None:
        _hub = build_communication_hub()
    return _hub


__all__ = [
    "ApprovalResult",
    "CommunicationHub",
    "DbSharedMemoryProvider",
    "DispatchOutcome",
    "DispatchResult",
    "JavaCallbackReporter",
    "WorkspaceRegistry",
    "WorkspaceResolver",
    "build_communication_hub",
    "get_communication_hub",
    "get_workspace_registry",
]