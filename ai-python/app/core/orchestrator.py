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
  - 节点链：``fetch_agent_config`` → ``classify_intent`` → ``plan`` → ``await_confirmation``
    （plan 模式，``interrupt`` 挂起等用户确认）/ ``execute``（goal 模式或 plan 确认后）
    → ``persist`` → ``notify``
  - ``execute`` 节点走 **ReAct 工具循环**（百炼原生 tool calling + ``app/tools/registry.py`` 门禁），
    受 ``agent_config.max_turns`` 限制
- P2（T20 已实现）：沙箱化工具执行（``app/safety/sandbox_guard.py`` + Docker 沙箱）
- P2（M1-E 已实现）：多 Agent 编排 —— ``run_supervisor_task``（调度器排程 + 参数化 worker
  子图并行 + 管理者汇总）；子任务用 ``tasks.parent_task_id`` 关联，**不建** ``agent_states`` 表。
  ``build_worker_graph`` 即既有单 Agent 图的参数化复用（``build_task_graph`` 为其兼容封装）。

plan 模式确认机制（P2/T21 起改为 LangGraph ``interrupt``）
---------------------------------------------------------
``plan`` 节点生成计划 + 发 ``plan_review`` 后，图进入 ``await_confirmation`` 节点并用
``interrupt()`` **真正挂起**（状态由 checkpointer 按 ``thread_id`` 持久化）。
用户经 HTTP ``POST /api/v1/tasks/{task_id}/input`` 回复确认后，``submit_user_input``
用 ``Command(resume=...)`` 在**同一 thread** 上续跑，直接进入 ``execute`` → ``persist``
→ ``notify``，**无需**重建状态或手工串节点。

> 与 P1 的差异：P1 是「图止于 plan + 进程内 ``asyncio.Event`` + 手工跑子链」。
> 迁到 ``interrupt`` 后，挂起点与恢复点由 LangGraph 统一管理，进程内不再需要
> 手工同步事件（``plan_confirmed_event`` 保留仅为 ``stop_task`` 唤醒用途）。
>
> 【实现约束】续跑**必须**复用共享图单例（``_get_task_graph``）：spike 实测若用新建的
> compiled graph 去 resume，**不报错但会静默从 START 重跑并再次 interrupt**。
"""

from __future__ import annotations

import asyncio
import copy
import hashlib
import inspect
import json
import logging
import os
import re
import shutil
import socket
import sqlite3
import time
import uuid
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from enum import Enum
from pathlib import Path
from typing import Any, Awaitable, Callable, Literal, Mapping, NoReturn, Optional, Sequence, TypedDict

from app.core.clarify import clarify_node
from app.core.config import settings
from app.core.prompts.plan import render_plan_system_prompt
from app.core.prompts.react import render_react_system_prompt
from app.core.prompts.supervisor import (
    AGGREGATE_SYSTEM_PROMPT,
    APPROVAL_SYSTEM_PROMPT,
    ARBITRATE_SYSTEM_PROMPT,
    render_approval_user_prompt,
)
from app.core.verify import (
    VerificationResult,
    decide_completion,
    resolve_completion_gate,
    supersede_retried_failures,
)
from app.core.network_retry import NetworkRetryExhausted, ainvoke_with_retry, retry_async
from app.core.verify_policies import (
    TOOL_MODES,
    verification_for_blocked_tool,
    verify_tool_result_async,
)
from app.schemas.common import ApiError, ErrorCode, FileTypeBlockedError, NotImplementedYetError
from app.safety.sandbox_guard import PathNotAllowedError, ToolBlockedError
from app.tools.base import ToolResult
from app.tools.context import (
    ToolHandlerTimeoutError,
    ToolTimeoutError,
    args_fingerprint,
    ensure_root_credential_redaction,
    filter_injected_kwargs,
    run_handler_with_timeout,
    safe_args_for_log,
    tool_timeout_for,
)
from app.schemas.internal import (
    AgentConfig,
    AgentStartRequest,
    CommandMode,
    InputType,
    SupervisorTaskRequest,
    TaskExecuteRequest,
)
from app.schemas.ws_events import (
    AgentStatus,
    PlanStep,
    StepTagData,
    TtsScene,
    build_agent_status,
    build_assistant_delta,
    build_conversation_message,
    build_notification,
    build_plan_review,
    build_plan_updated,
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
    #: LA-13：分组关联文件夹集合（主文件夹首位；缺省回退 [workspace_path]）。
    workspace_paths: list[str] = field(default_factory=list)
    #: 会话标识（P4.5）：私有短期记忆分桶、下行事件以它为准。
    #: Java 未下发时为空串，走 legacy 兜底（thread_id / 旧短期记忆键）。
    session_id: str = ""
    #: R-07：合并前的旧 thread（session 级 / legacy 规则）。**只由面包屑恢复写入**，
    #: 续跑时原样复用一次以找回旧 checkpoint；新任务恒为空，按 ``task:{task_id}`` 新写。
    legacy_thread_id: str = ""
    #: Java ``task_runs.run_id``（P5/V2）：状态回调与 30s 心跳均携带；空串由 submit 拒绝。
    run_id: str = ""
    token_budget: Optional[int] = None
    #: WB-15 C1：团队成员权限模式（None = 沿用父/全局模式；策略层取 min，只收紧）。
    permission_mode: Optional[str] = None
    #: WB-15 C1：审批归属任务（团队成员=父任务 id；None = 本任务）。
    approval_task_id: Optional[int] = None
    #: R-10P：父任务 id（delegate/团队子任务才允许；None = 顶层任务，旧行为）。
    parent_task_id: Optional[int] = None
    #: V2-A1：本次执行的 Mandate 策略版本（审批绑定依据；缺失时审批 fail-closed）。
    mandate_policy_version: str = ""
    #: B25-02：R-12 resume 实时复核所需的 mandate 快照（``submit_task`` 写入，随面包屑存活）。
    #: ``mandate_id<=0`` 且无策略版本 = 无 mandate 任务（supervisor/旧面包屑/测试 ctx），
    #: 续跑保持旧行为（只查内存撤销标记，不访问 Java）。
    mandate_id: int = 0
    #: B25-02：``mandate.scope.allowed_tools`` 快照——resume 复核时要求 Java 授权覆盖该集合。
    mandate_allowed_tools: list[str] = field(default_factory=list)
    cancelled: bool = False
    waiting_confirmation: bool = False
    #: AA-18：已安全暂停（checkpoint 停在 ``pause_gate``），等待 resume。
    paused: bool = False
    #: SE-6B：澄清挂起（与 plan 确认并列，用于 ctx 保留判定与续跑路由）。
    waiting_clarify: bool = False
    confirmed_plan_steps: list[dict[str, Any]] = field(default_factory=list)
    #: R-02：最近一次挂起在 ``await_confirmation`` 的计划快照 hash/版本/重规划次数。
    #: 用于 ``/plan-decision`` 幂等响应的 version 推导与「revise 最多 1 次」守卫；
    #: 图内真源仍是 LangGraph state（每次挂起由 ``_park_for_plan_confirmation`` 回写）。
    plan_hash: Optional[str] = None
    plan_version: int = 0
    plan_revision: int = 0
    plan_instruction: str = ""
    conversation_history: list[dict[str, str]] = field(default_factory=list)
    final_output: str = ""
    error: Optional[str] = None
    plan_confirmed_event: asyncio.Event = field(default_factory=asyncio.Event)
    #: P5/R3：supervisor 父任务标记（无单一 Agent 配置，停止路径不写 ``agent_status``）。
    is_supervisor: bool = False
    #: P5/R3：supervisor 父任务名下的子任务 ID（``stop_task`` 据此级联取消句柄/心跳）。
    child_task_ids: set[int] = field(default_factory=set)
    #: 任务附件（已暂存到任务隔离临时目录的元数据）。
    attachments: list[dict[str, Any]] = field(default_factory=list)
    #: LA-1：任务重试次数（来自 Java tasks.retry_count；用于 retry_after_failure 信号）。
    retry_count: int = 0


#: 运行中的任务表：``task_id -> TaskRunContext``（**本进程已加载上下文缓存**）。
#: P2（M1-E）：多 Agent 运行中任务的**多进程可见性**改由 ``state.RunningTaskRegistry``
#: 承载（默认内存、可选 Redis 镜像）；本表保留以兼容既有单 Agent 语义。
#: P5/V2：判重/恢复的**真源是 Java ``task_runs``**，本表只缓存本进程已加载的上下文，
#: 不得据它跨进程推断 run 是否仍在运行。
_running_tasks: dict[int, TaskRunContext] = {}

#: AA-18：暂停请求旗标（turn 边界消费）。只对本进程运行中的任务生效；
#: 跨进程 pause 由 Java 状态机 + 重启后的 breadcrumb/checkpoint 恢复兜底。
_pause_requested: set[int] = set()

#: AA-18：resume 防重（同一 task 只允许一个后台续跑协程）。
_resume_inflight: set[int] = set()


class PauseRequested(Exception):
    """AA-18：ReAct turn 边界收到暂停请求，携带可持久化快照。"""

    def __init__(self, snapshot: dict[str, Any]) -> None:
        super().__init__("run pause requested")
        self.snapshot = snapshot

#: R-10P：本进程观察到的 ``task_id -> parent_task_id``（delegate/团队子任务）。
#: 仅用于 ``TaskExecuteRequest.parent_task_id`` 的深度（≤2）与关系校验，
#: 不作为业务真源（Java ``tasks.parent_task_id`` 才是）；随任务终态清理。
_task_parent_links: dict[int, int] = {}

#: R-10P：团队 runner 登记的父任务 ctx（``parent_task_id -> ctx``）。
#: 只有登记方能注销/停心跳，避免与旧 supervisor 的 ctx/心跳重复或双停。
_team_supervisor_contexts: dict[int, TaskRunContext] = {}

#: 需要用户事前许可的工具：能在真机执行任意命令，没有确认等于把 rm -rf 交给模型。
#: Kwey 写入类工具：写用户知识库，复用同一套「允许一次/本任务内允许/拒绝」许可面板
#: （Kwey 侧 journal + 回收站可回滚；读类 kwey_search/kwey_read 不弹窗）。
_KWEY_WRITE_TOOLS: frozenset[str] = frozenset({"kwey_write", "kwey_append", "kwey_create"})

_HIGH_RISK_TOOLS: set[str] = {"shell_exec", "code_exec", "browser"} | set(_KWEY_WRITE_TOOLS)

# 工具层纯函数已拆到 app/core/orch_tools.py；此处重导出，导入面不变。
from app.core.orch_tools import (
    _MCP_TOOL_PREFIX,
    _is_mcp_tool,
    _normalize_tool_args,
    _TOOL_REQUIRED_PARAMS,
    _TOOL_PARAM_TYPES,
    _TOOL_PARAM_ITEMS,
    _DECLARATIVE_TOOL_PARAMS,
    _build_tool_schemas,
    TOOL_TRUST_WEB,
    TOOL_TRUST_WORKSPACE,
    TOOL_TRUST_EXTERNAL,
    _WEB_TOOL_CODES,
    _TOOL_BOUNDARY_TOKEN_RE,
    _TOOL_ANGLE_RUN_RE,
    _tool_trust_level,
    _neutralize_tool_boundaries,
    _wrap_untrusted_tool_content,
    _tool_result_to_content,
    _TOOL_BULK_KEYS,
    _TOOL_META_KEYS,
    _TOOL_EVICTED_PREFIX,
    _TOOL_LEDGER_REF_PATTERN,
    LEDGER_MIN_CHARS_FALLBACK,
    _should_ledger_tool_result,
    _fold_tool_result,
    _tool_message_content,
    _evict_stale_tool_messages,
)




def _needs_user_approval(
    name: str,
    *,
    policy_ask: bool,
    danger_full_access: bool,
) -> bool:
    """高风险工具是否需要审批。

    任务级 ``danger_full_access`` 是用户新建任务时显式二次确认的授权，策略层已
    返回 allow；此时原生高风险工具不再重复弹窗。受保护路径触发的 ``policy_ask``
    仍必须确认，MCP 外部工具仍保持一律确认（数据会离开本机）。
    """
    high_risk_native = name in _HIGH_RISK_TOOLS and not danger_full_access
    return high_risk_native or policy_ask or _is_mcp_tool(name)


def _tool_risk(name: str) -> str:
    """许可面板/审计的 risk 枚举：MCP 一律 ``external``，Kwey 写 ``write``，其余 ``exec``。"""

    if _is_mcp_tool(name):
        return "external"
    return "write" if name in _KWEY_WRITE_TOOLS else "exec"


def _mcp_permission_reason(name: str) -> str:
    return f"MCP 外部工具 {name} 会把参数发送给外部 MCP server，执行前需要你确认"


class PermissionResolution(str, Enum):
    """V2-A1：审批回执的解析结果（区分幂等与冲突，路由据此返回 200/404/409）。"""

    RESOLVED = "resolved"
    IDEMPOTENT = "idempotent"
    CONFLICT = "conflict"
    NOT_FOUND = "not_found"


@dataclass
class PendingToolPermission:
    """V2-A1：等待中的审批请求（future + 绑定元数据 + 已决状态）。

    - ``future`` 只由本模块 resolve 设置一次；
    - ``decision`` 非空表示已决（重复同决定幂等、不同决定 conflict）；
    - ``expired`` 为 True 时一律 404，不重新创建 Future、不假装批准。
    """

    future: "asyncio.Future[str]"
    tool: str
    args_hash: str
    policy_version: str
    run_id: str
    expires_at: float
    agent_id: int = 0
    decision: Optional[str] = None
    expired: bool = False


#: 等待中的许可请求：``(panel_task_id, request_id) -> PendingToolPermission``。
#: V2-A1：decision 不再在结束时立即删除 —— 保留已决状态以支持同决定幂等/异决定冲突；
#: 任务上下文释放时由 ``_purge_pending_permissions`` 统一清理。
_pending_permissions: dict[tuple[int, str], PendingToolPermission] = {}


class PermissionOutcome(str):
    """R-03：审批结果（``str`` 子类，主决策语义保持不变）。

    ``str`` 值仍是 ``allow_once`` / ``allow_task`` / ``deny``（既有调用方/测试的
    比较行为不变）；``reason_code`` 区分 deny 的来源，供回灌文案、审计事件与
    trace/step 描述使用：

    - ``user`` / ``timeout`` / ``unavailable`` / ``no_approver`` / ``policy`` / ``no_context``；
    - 允许（allow_once/allow_task）时为 ``None``。
    """

    reason_code: Optional[str]

    def __new__(cls, decision: str, reason_code: Optional[str] = None) -> "PermissionOutcome":
        obj = super().__new__(cls, decision)
        obj.reason_code = reason_code
        return obj


@dataclass(frozen=True)
class _ApprovalDeniedView:
    """一次审批未通过时，回灌模型/进度/审计所需的文案（按 reason_code 区分）。"""

    event_reason_code: str
    tool_message: str
    trace_message: str
    step_description: str
    output_result: str
    verification_reason: str


def _approval_denied_view(tool: str, reason_code: str) -> _ApprovalDeniedView:
    """按审批未通过原因生成可读文案（R-03：超时/不可用不得写成「用户拒绝」）。"""
    if reason_code == "timeout":
        return _ApprovalDeniedView(
            event_reason_code="approval_timeout",
            tool_message=(
                f"[{tool} 的人工审批在等待期内未收到回执，已按安全默认拒绝执行（timeout）。"
                "不要重试同一命令；需要用户在场确认后再试。]"
            ),
            trace_message="审批超时（未收到用户回执，按拒绝处理）",
            step_description=f"{tool} 审批超时已拒绝",
            output_result="审批超时，按拒绝处理",
            verification_reason="审批超时未收到用户回执，工具未执行",
        )
    if reason_code == "unavailable":
        return _ApprovalDeniedView(
            event_reason_code="approval_unavailable",
            tool_message=(
                f"[{tool} 的人工审批通道不可用（unavailable），已按安全默认拒绝执行。"
                "请提示用户检查审批服务后再决定是否重试。]"
            ),
            trace_message="审批通道不可用（按拒绝处理）",
            step_description=f"{tool} 审批通道不可用已拒绝",
            output_result="审批通道不可用，按拒绝处理",
            verification_reason="审批通道不可用，工具未执行",
        )
    if reason_code == "no_context":
        return _ApprovalDeniedView(
            event_reason_code="no_context",
            tool_message=(
                f"[当前没有任务上下文，无法为 {tool} 发起人工审批，"
                "已按安全默认拒绝执行（no_context）。请改用不需要审批的方式。]"
            ),
            trace_message="无任务上下文，按安全默认拒绝",
            step_description=f"{tool} 无任务上下文已拒绝",
            output_result="无任务上下文（no_context），工具未执行",
            verification_reason="无任务上下文，工具未执行",
        )
    if reason_code == "no_approver":
        return _ApprovalDeniedView(
            event_reason_code="no_approver",
            tool_message=(
                f"[{tool} 需要人工确认，但当前没有可用的审批人（no_approver），"
                "已按拒绝处理。请改用其他不需要审批的方式。]"
            ),
            trace_message="无可用审批人，按拒绝处理",
            step_description=f"{tool} 无审批人已拒绝",
            output_result="无可用审批人（no_approver），工具未执行",
            verification_reason="无可用审批人，工具未执行",
        )
    if reason_code == "policy":
        return _ApprovalDeniedView(
            event_reason_code="policy_deny",
            tool_message=(
                f"[权限策略拒绝了 {tool} 的执行请求，该操作已跳过。]"
            ),
            trace_message="权限策略拒绝执行",
            step_description=f"{tool} 被权限策略拒绝",
            output_result="权限策略拒绝执行",
            verification_reason="权限策略拒绝执行，工具未执行",
        )
    if reason_code == "user":
        return _ApprovalDeniedView(
            event_reason_code="approval_denied",
            tool_message=(
                f"[用户拒绝了 {tool} 的执行请求，该操作已跳过。"
                "不要重试同一命令；先用一句话说明你需要它做什么。]"
            ),
            trace_message="用户拒绝执行（操作许可）",
            step_description=f"{tool} 被用户拒绝",
            output_result="用户拒绝执行",
            verification_reason="用户拒绝执行（操作许可），工具未执行",
        )
    # 未知原因码：不冒充「用户拒绝」，按通用未通过拒绝处理。
    return _ApprovalDeniedView(
        event_reason_code="approval_denied",
        tool_message=f"[{tool} 的审批未通过（{reason_code}），该操作已跳过。]",
        trace_message=f"审批未通过（{reason_code}）",
        step_description=f"{tool} 审批未通过已拒绝",
        output_result=f"审批未通过（{reason_code}），工具未执行",
        verification_reason=f"审批未通过（{reason_code}），工具未执行",
    )




def _tool_args_hash(args: Optional[Mapping[str, Any]]) -> str:
    """工具参数 SHA-256（64 位小写十六进制），Java 落库/回执复核同一口径。"""
    return hashlib.sha256(_normalize_tool_args(args).encode("utf-8")).hexdigest()


#: P1：同轮可批量的只读工具。写/执行/审批动作永远串行，避免并行副作用。
READONLY_BATCH_TOOLS = frozenset(
    {"file_read", "file_search", "grep", "code_search", "web_search"}
)


def _split_tool_batch(
    tool_calls: list[dict[str, Any]],
) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    """同轮多工具只允许全为只读；混合批次只执行第一个，其余回灌跳过说明。

    返回 ``(allowed, skipped)``。纯函数，供门禁测试；不执行任何工具。
    """
    if len(tool_calls) <= 1:
        return list(tool_calls), []
    names = [str(call.get("name") or "") for call in tool_calls]
    if all(name in READONLY_BATCH_TOOLS for name in names):
        return list(tool_calls), []
    return [tool_calls[0]], list(tool_calls[1:])


def _purge_pending_permissions(task_id: Optional[int]) -> None:
    """清掉某个审批归属任务的挂起/已决记录（上下文释放时调用，防进程内泄漏）。"""
    if task_id is None:
        return
    key_task = int(task_id)
    for key in [key for key in _pending_permissions if key[0] == key_task]:
        _pending_permissions.pop(key, None)


def _iso_expires_at(seconds: int) -> str:
    """生成与 WS ``timestamp`` 同格式的过期时间（UTC，毫秒精度）。"""
    expires = datetime.now(timezone.utc) + timedelta(seconds=max(0, int(seconds)))
    return expires.strftime("%Y-%m-%dT%H:%M:%S.") + f"{expires.microsecond // 1000:03d}Z"

#: 任务级"本任务内允许此类操作"的授权集合：``task_id -> {tool}``。
_task_permission_grants: dict[int, set[str]] = {}

#: 运行中**任务图协程句柄**：``task_id -> asyncio.Task``（P2/T21）。
#: 用途：``stop_task`` / ``stop_agent`` 调 ``Task.cancel()`` **真正中断图执行**
#: （LangGraph 1.2.11 **无** ``cancel`` API，已实测；取消由 asyncio 层完成，
#:  比 P1 的「置标志位等节点自查」更可靠，也不会残留半执行状态）。
_task_handles: dict[int, "asyncio.Task[None]"] = {}

#: 运行心跳协程句柄：``task_id -> asyncio.Task``（P5/V2）。
#: 每 ``RUN_HEARTBEAT_INTERVAL_SECONDS`` 调一次 Java run 心跳端点；
#: plan 模式挂起等待用户确认期间**保留**，由 ctx 释放路径负责取消。
_run_heartbeat_tasks: dict[int, "asyncio.Task[None]"] = {}

#: 任务级并发闸门（2026-12-16，P1-3）。延迟创建：Semaphore 绑定事件循环，
#: 不能在模块导入期创建；首次任务执行时按 settings 初始化。
_task_semaphore: Optional["asyncio.Semaphore"] = None


def _get_task_semaphore() -> "asyncio.Semaphore":
    """取任务级信号量（并发上限 = settings.agent_max_concurrent_tasks，最小 1）。"""
    global _task_semaphore
    if _task_semaphore is None:
        limit = max(1, int(getattr(settings, "agent_max_concurrent_tasks", 4) or 4))
        _task_semaphore = asyncio.Semaphore(limit)
    return _task_semaphore

#: run 心跳间隔（秒）：Java 侧默认 90s 无心跳判 restarted，30s 提供 3 倍余量。
RUN_HEARTBEAT_INTERVAL_SECONDS = 30

#: R-10P：run 心跳同时续期的 ``agent:status`` 目标：``task_id -> (user_id, agent_id)``。
#: 仅普通任务/worker 子 run 登记（supervisor 父任务 agent_id=0，无状态键）。
_run_heartbeat_status_targets: dict[int, tuple[int, int]] = {}

#: 通知去重时间桶（秒）：同任务同类型通知在桶内只发一次（P5/V6）。
#: 通过在 effect key 追加 ``epoch // 600`` 实现，下一桶自然可再次提醒。
NOTIFY_DEDUP_BUCKET_SECONDS = 600

#: 运行中任务的撤销标记：``task_id -> 原因``（P5/V3-P）。
#: Java 推送撤销通知后置位；安全点重校验命中即收尾，不做硬停（T0-3b）。
#: 仅对本进程 ``_running_tasks`` 中存在的任务生效（未运行 → no-op）；
#: ctx 释放路径负责清理，避免标记泄漏到后续同 id 任务。
_revoked_mandates: dict[int, str] = {}


class MandateRevokedError(RuntimeError):
    """任务授权已撤销/复核未通过：在安全点抛出，交由 ``_handle_task_error`` 收尾。"""


def notify_mandate_revoked(task_id: int, reason: Optional[str] = None) -> bool:
    """记录 Mandate 撤销标记（``POST /tasks/{task_id}/mandate/revoked``，V3-P）。

    只在任务仍在本进程运行时置位；未运行返回 ``False``（端点仍 200，幂等 no-op）。
    """
    if task_id not in _running_tasks:
        logger.info("收到 Mandate 撤销通知，但任务未在本进程运行（no-op）：task_id=%s", task_id)
        return False
    text = (reason or "").strip() or "授权已撤销"
    _revoked_mandates[task_id] = text
    logger.warning("任务 Mandate 已撤销，等待安全点收尾：task_id=%s reason=%s", task_id, text)
    return True


def _assert_mandate_active(task_id: Optional[int]) -> None:
    """安全点校验：任务授权若已撤销则抛 :class:`MandateRevokedError`。"""
    if task_id is None:
        return
    reason = _revoked_mandates.get(int(task_id))
    if reason is not None:
        raise MandateRevokedError(f"任务授权已撤销：{reason}")


def _assert_child_mandates_active(
    state: Optional[Mapping[str, Any]], task_id: Optional[int]
) -> None:
    """delegate 子 run 的安全点：本任务 + 父任务授权都必须有效（设计 §8.1）。

    父 mandate 撤销时 Java 会推送 ``mandate/revoked``（父任务在 ``_running_tasks`` 中），
    子 run 在安全点据此停止，不继续消耗父授权。
    """
    _assert_mandate_active(task_id)
    if state is None:
        return
    if bool(state.get("delegate_child") or state.get("context_isolated")):
        parent_id = state.get("approval_task_id")
        if parent_id:
            _assert_mandate_active(int(parent_id))


#: R-12P：Java mandate 复核结果缓存 TTL（秒）。撤销在 ≤10s 内生效可接受；
#: 安全点（resume/续跑）必须 ``use_cache=False`` 实时重校验。
MANDATE_JAVA_CACHE_TTL_SECONDS = 10.0

#: ``(task_id, mandate_id) -> (monotonic 写入时刻, Java data)``。
#: 只缓存「HTTP 成功 + active=true + 与本次 payload 一致」的响应；
#: 404/401/5xx/超时/网络错误/active=false/scope 不匹配一律**不缓存**。
_mandate_java_cache: dict[tuple[int, int], tuple[float, Mapping[str, Any]]] = {}


def _prune_mandate_cache(now: float) -> None:
    """清掉过期缓存项（机会式清理，避免长进程积累历史 task 条目）。"""
    expired = [
        key
        for key, (stored_at, _) in _mandate_java_cache.items()
        if now - stored_at > MANDATE_JAVA_CACHE_TTL_SECONDS
    ]
    for key in expired:
        _mandate_java_cache.pop(key, None)


def _cached_mandate_response(
    key: tuple[int, int], now: float
) -> Optional[Mapping[str, Any]]:
    """取未过期的 Java mandate 响应；过期/不存在返回 ``None``。"""
    entry = _mandate_java_cache.get(key)
    if entry is None:
        return None
    stored_at, data = entry
    if now - stored_at > MANDATE_JAVA_CACHE_TTL_SECONDS:
        _mandate_java_cache.pop(key, None)
        return None
    return data


def _cache_mandate_response(
    key: tuple[int, int], data: Mapping[str, Any], now: float
) -> None:
    """缓存已通过校验的 Java mandate 响应（失败结果绝不调用本函数）。"""
    _prune_mandate_cache(now)
    _mandate_java_cache[key] = (now, dict(data))


def _mandate_java_mismatch_reason(
    data: Mapping[str, Any],
    *,
    payload_workspace: str,
    payload_policy_version: str,
    payload_tools: Sequence[str],
    canonical_workspace_path: Callable[[Optional[str]], Optional[str]],
    workspace_compare_key: Callable[[Optional[str]], Optional[str]],
) -> Optional[str]:
    """比对 Java mandate 响应与 payload；返回拒绝原因，``None`` = 一致。

    R-12J 冻结响应：``active/revoked/policy_version/scope{workspace_path,allowed_tools}``。
    - ``active`` 必须严格为 ``true``（字符串/1 等不明真值一律 fail-closed）；
    - ``scope.workspace_path`` 必须可规范化且与 payload 工作区同键（realpath+normcase）；
    - ``policy_version`` 仅当 Java 返回非空时比对；
    - ``scope.allowed_tools`` 仅当 Java 返回时比对，payload 不得超出 Java 授权的工具集。
    """
    if data.get("active") is not True:
        return "mandate 未激活或已撤销"
    if data.get("revoked") is True:
        return "mandate 已撤销"
    scope = data.get("scope")
    if not isinstance(scope, Mapping):
        return "mandate scope 缺失"
    java_workspace = canonical_workspace_path(scope.get("workspace_path"))
    if java_workspace is None:
        return "mandate scope.workspace_path 非法"
    if workspace_compare_key(java_workspace) != workspace_compare_key(payload_workspace):
        return "mandate scope 与 payload 工作区不一致"
    java_policy_version = str(data.get("policy_version") or "").strip()
    if java_policy_version and java_policy_version != payload_policy_version:
        return "mandate policy_version 与 payload 不一致"
    java_tools = scope.get("allowed_tools")
    if java_tools is not None:
        if not isinstance(java_tools, (list, tuple)) or not all(
            isinstance(item, str) for item in java_tools
        ):
            return "mandate scope.allowed_tools 非法"
        allowed = set(java_tools)
        if any(tool not in allowed for tool in payload_tools):
            return "mandate scope.allowed_tools 未覆盖 payload"
    return None


async def _fail_mandate_validation(payload: TaskExecuteRequest, detail: str) -> NoReturn:
    """mandate 校验失败：best-effort ``task_status(error)`` 后抛 403（fail-closed）。

    与 V3-P 现状一致：回调失败只 WARN，不改变「拒绝执行」事实；
    日志只带原因摘要，不回显 mandate 内容或密钥。
    """
    message = "任务授权无效或缺失"
    try:
        from app.services.java_callback import get_java_callback_client

        await get_java_callback_client().report_task_status(
            payload.task_id,
            status="error",
            error_message=message,
            run_id=payload.run_id,
        )
    except Exception as exc:  # noqa: BLE001 - 回调失败不改变「拒绝执行」事实
        logger.warning(
            "回调 task_status(error) 失败（mandate 校验，task_id=%s）：%s",
            payload.task_id, type(exc).__name__,
        )
    logger.warning(
        "拒绝执行：task_id=%s 的 Mandate 校验失败（%s）", payload.task_id, detail
    )
    raise ApiError(ErrorCode.FORBIDDEN, "任务授权无效或已撤销", http_status=403)


def _mandate_scope_tools(payload: TaskExecuteRequest) -> list[str]:
    """取 ``payload.mandate.scope.allowed_tools`` 的字符串快照（缺失/非法返回空列表）。"""
    mandate = getattr(payload, "mandate", None)
    scope = getattr(mandate, "scope", None)
    tools = scope.get("allowed_tools") if isinstance(scope, Mapping) else None
    if not isinstance(tools, (list, tuple)):
        return []
    return [item for item in tools if isinstance(item, str)]


async def _validate_mandate(
    payload: TaskExecuteRequest, *, use_cache: bool = True
) -> str:
    """执行前校验 Java 下发的 Mandate（V3-P / V2-A2 / R-12P）。

    流程（fail-closed）：
      1. 形状快速失败：mandate 非空、``mandate_id>0``、``policy_version`` 非空、
         scope 存在、payload/scope 工作区均绝对且 canonical 同键、``allowed_tools``
         为非空字符串列表且不含 ``*``；
      2. 调 Java 内部只读端点 ``GET .../tasks/{task_id}/mandates/{mandate_id}``
         （X-Internal-Key，2s 超时）确认 ``active``/``revoked``/scope；
      3. Java 返回 404/401/5xx/超时/网络错误、``active != true``、workspace 不一致、
         ``policy_version``（若返回）不一致、``allowed_tools``（若返回）未覆盖 payload
         → 一律 403，且失败结果不缓存；
      4. 成功响应按 ``(task_id, mandate_id)`` 缓存 ≤10s；``use_cache=False`` 时
         强制实时重查（**安全点/resume 必须传 False**）。

    工作区比较使用 ``realpath`` + Windows ``normcase``，不允许仅字符串相等：
    payload 与 mandate scope 的 workspace 必须非空白、绝对、存在且指向同一目录。

    失败时先 best-effort 回调 ``task_status(error)``（失败只 WARN），再抛
    ``ApiError(FORBIDDEN, 403)`` —— 拒绝执行，不创建运行上下文。

    Returns:
        任务工作区的 canonical 路径（``realpath``）；``TaskRunContext`` 只用该值。
    """
    from app.safety.sandbox_guard import canonical_workspace_path, workspace_compare_key

    mandate = payload.mandate
    valid = mandate is not None
    canonical_workspace: Optional[str] = None
    payload_tools: list[str] = []
    if valid:
        scope = mandate.scope if isinstance(mandate.scope, dict) else None
        tools = scope.get("allowed_tools") if scope is not None else None
        payload_workspace = canonical_workspace_path(payload.workspace_path)
        scope_workspace = (
            canonical_workspace_path(scope.get("workspace_path"))
            if scope is not None
            else None
        )
        valid = (
            int(mandate.mandate_id or 0) > 0
            and bool((mandate.policy_version or "").strip())
            and scope is not None
            and payload_workspace is not None
            and scope_workspace is not None
            and workspace_compare_key(payload_workspace) == workspace_compare_key(scope_workspace)
            and isinstance(tools, list)
            and all(isinstance(item, str) for item in tools)
            and "*" not in tools
        )
        if valid:
            canonical_workspace = payload_workspace
            payload_tools = list(tools)
    if not valid or mandate is None or canonical_workspace is None:
        await _fail_mandate_validation(payload, "形状校验未通过")

    task_id = int(payload.task_id)
    mandate_id = int(mandate.mandate_id)
    payload_policy_version = str(mandate.policy_version or "").strip()
    cache_key = (task_id, mandate_id)
    now = time.monotonic()

    java_data = _cached_mandate_response(cache_key, now) if use_cache else None
    from_cache = java_data is not None
    if java_data is None:
        try:
            from app.services.java_callback import get_java_callback_client

            fetched = await get_java_callback_client().get_task_mandate(
                task_id, mandate_id
            )
        except Exception as exc:  # noqa: BLE001 - 失败一律 fail-closed，不退回形状放行
            logger.warning(
                "任务授权复核失败（Java 查询异常）：task_id=%s mandate_id=%s error=%s",
                task_id, mandate_id, type(exc).__name__,
            )
            await _fail_mandate_validation(payload, "Java mandate 查询失败")
        if not isinstance(fetched, Mapping):
            await _fail_mandate_validation(payload, "Java mandate 响应非法")
        java_data = dict(fetched)

    mismatch = _mandate_java_mismatch_reason(
        java_data,
        payload_workspace=canonical_workspace,
        payload_policy_version=payload_policy_version,
        payload_tools=payload_tools,
        canonical_workspace_path=canonical_workspace_path,
        workspace_compare_key=workspace_compare_key,
    )
    if mismatch is not None:
        # 失败不缓存：清掉可能存在的旧条目，下一次必须重新问 Java。
        _mandate_java_cache.pop(cache_key, None)
        await _fail_mandate_validation(payload, mismatch)
    if not from_cache:
        _cache_mandate_response(cache_key, java_data, now)
    return canonical_workspace


async def _revalidate_resume_mandate(ctx: TaskRunContext) -> None:
    """R-12 / B25-02：恢复后续跑前向 Java **实时**复核 mandate（绕过 10s 缓存）。

    ``_resume_task_graph`` 在 ``graph.ainvoke(Command(resume=...))`` 之前调用；
    此处之后即进入 execute 节点、可能调用工具/产生副作用，故必须 fail-closed。

    规则：
      - 无 mandate 任务（``mandate_id<=0`` 且无策略版本）：保持原行为，不访问 Java；
      - 有策略版本但缺 ``mandate_id`` 快照（升级前写入的旧面包屑）：无法复核 → 不执行；
      - Java 超时/网络/5xx/非法响应：抛 ``ApiError``（走既有任务错误收口）；
      - revoked/未激活/scope·策略版本·工具集不一致：抛 :class:`MandateRevokedError`。

    恢复点**不读也不写** ``_mandate_java_cache``：正常循环（``_validate_mandate`` 默认
    ``use_cache=True``）仍按 ≤10s 缓存，恢复/续跑安全点永远实时重查。
    日志只带 task_id/run_id/结果类别，不打印 mandate 内容或密钥。
    """
    task_id = int(ctx.task_id)
    mandate_id = int(getattr(ctx, "mandate_id", 0) or 0)
    policy_version = str(getattr(ctx, "mandate_policy_version", "") or "").strip()
    if mandate_id <= 0:
        if policy_version:
            logger.warning(
                "resume mandate 复核失败：task_id=%s run_id=%s category=snapshot_missing",
                task_id, ctx.run_id,
            )
            raise ApiError(
                ErrorCode.INTERNAL_ERROR,
                "任务授权快照缺失，无法复核，已停止执行",
                http_status=502,
            )
        logger.debug("resume 跳过 mandate 复核（无 mandate 任务）：task_id=%s", task_id)
        return

    from app.safety.sandbox_guard import canonical_workspace_path, workspace_compare_key

    payload_workspace = canonical_workspace_path(ctx.workspace_path)
    if payload_workspace is None:
        logger.warning(
            "resume mandate 复核拒绝：task_id=%s run_id=%s category=workspace_invalid",
            task_id, ctx.run_id,
        )
        raise MandateRevokedError("任务授权复核未通过：工作区无效")

    try:
        from app.services.java_callback import get_java_callback_client

        fetched = await get_java_callback_client().get_task_mandate(task_id, mandate_id)
    except Exception as exc:  # noqa: BLE001 - 复核不可用一律 fail-closed，不吞异常续跑
        logger.warning(
            "resume mandate 复核不可用：task_id=%s run_id=%s category=%s",
            task_id, ctx.run_id, type(exc).__name__,
        )
        raise ApiError(
            ErrorCode.INTERNAL_ERROR,
            "任务授权复核不可用，已停止执行",
            http_status=502,
        ) from exc
    if not isinstance(fetched, Mapping):
        logger.warning(
            "resume mandate 复核响应非法：task_id=%s run_id=%s category=bad_response",
            task_id, ctx.run_id,
        )
        raise ApiError(
            ErrorCode.INTERNAL_ERROR,
            "任务授权复核响应非法，已停止执行",
            http_status=502,
        )

    mismatch = _mandate_java_mismatch_reason(
        dict(fetched),
        payload_workspace=payload_workspace,
        payload_policy_version=policy_version,
        payload_tools=[
            item
            for item in (getattr(ctx, "mandate_allowed_tools", None) or [])
            if isinstance(item, str)
        ],
        canonical_workspace_path=canonical_workspace_path,
        workspace_compare_key=workspace_compare_key,
    )
    if mismatch is not None:
        logger.warning(
            "resume mandate 复核拒绝：task_id=%s run_id=%s category=rejected",
            task_id, ctx.run_id,
        )
        raise MandateRevokedError(f"任务授权复核未通过：{mismatch}")
    logger.info(
        "resume mandate 复核通过：task_id=%s run_id=%s",
        task_id, ctx.run_id,
    )


def list_running_tasks() -> list[TaskRunContext]:
    """列出当前进程内运行中的任务（供自检/调试）。"""
    return list(_running_tasks.values())


def get_run_context(task_id: int) -> Optional[TaskRunContext]:
    """获取指定任务的运行时上下文（不存在返回 None）。"""
    return _running_tasks.get(task_id)


async def _run_heartbeat_loop_for(task_id: int, run_id: str) -> None:
    """每 30 秒上报一次 ``(task_id, run_id)`` 的 run 心跳；异常只 WARN，不打断任务。

    P5/D4：抽成按 ``(task_id, run_id)`` 的入口，单 Agent / supervisor 父任务 /
    worker 子任务共用同一实现（各自 ``run_id`` 不同，避免互相串号）。
    """
    while True:
        await asyncio.sleep(RUN_HEARTBEAT_INTERVAL_SECONDS)
        try:
            from app.services.java_callback import get_java_callback_client

            await get_java_callback_client().report_run_heartbeat(
                task_id, run_id, host=socket.gethostname()
            )
        except asyncio.CancelledError:
            raise
        except Exception as exc:  # noqa: BLE001 - 心跳失败不打断任务
            logger.warning(
                "run 心跳回调失败（task_id=%s run_id=%s）：%s",
                task_id, run_id, type(exc).__name__,
            )
        # R-10P：run 心跳同时给 agent:status 续期（TTL + updated_at），
        # 避免长任务执行中 90s TTL 到期被 Java 误判 idle。
        target = _run_heartbeat_status_targets.get(task_id)
        if target is not None:
            try:
                from app.core.state import touch_agent_status

                await touch_agent_status(target[0], target[1])
            except asyncio.CancelledError:
                raise
            except Exception as exc:  # noqa: BLE001 - 状态续期失败不影响 run 心跳
                logger.debug(
                    "agent 状态心跳续期失败（task_id=%s）：%s", task_id, type(exc).__name__
                )


async def _run_heartbeat_loop(ctx: TaskRunContext) -> None:
    """单 Agent 入口：委托到按 ``(task_id, run_id)`` 的心跳循环。"""
    await _run_heartbeat_loop_for(ctx.task_id, ctx.run_id)


def _start_run_heartbeat_for(
    task_id: int,
    run_id: Optional[str],
    *,
    user_id: Optional[int] = None,
    agent_id: Optional[int] = None,
) -> None:
    """为指定 ``(task_id, run_id)`` 启动心跳协程（幂等：同一 task_id 已在跑则跳过）。

    R-10P：传入 ``user_id/agent_id`` 时，心跳还会续期该 Agent 的
    ``agent:status`` Hash（TTL 90s + updated_at）；``0``/None（supervisor 父任务）不续期。
    """
    if user_id is not None and agent_id is not None and int(agent_id) > 0:
        _run_heartbeat_status_targets[task_id] = (int(user_id), int(agent_id))
    if not run_id:
        logger.warning("任务缺少 run_id，跳过 run 心跳：task_id=%s", task_id)
        return
    existing = _run_heartbeat_tasks.get(task_id)
    if existing is not None and not existing.done():
        return
    _run_heartbeat_tasks[task_id] = asyncio.create_task(
        _run_heartbeat_loop_for(task_id, run_id)
    )


def _start_run_heartbeat(ctx: TaskRunContext) -> None:
    """为任务启动心跳协程（幂等：同一 task_id 已在跑则不重复创建）。"""
    _start_run_heartbeat_for(
        ctx.task_id,
        ctx.run_id,
        user_id=ctx.user_id,
        agent_id=ctx.agent_id,
    )


def _stop_run_heartbeat(task_id: int) -> None:
    """取消并移除任务的 run 心跳协程（ctx 释放路径统一调用）。"""
    _run_heartbeat_status_targets.pop(task_id, None)
    task = _run_heartbeat_tasks.pop(task_id, None)
    if task is not None and not task.done():
        task.cancel()




# LangGraph State 定义已随任务图拆到 app/core/orch_graph.py（导入面不变）。
from app.core.orch_graph import TaskGraphState


# ---------------------------------------------------------------------------
# 节点函数
# ---------------------------------------------------------------------------




# ---------------------------------------------------------------------------
# K2-MEMORY：任务开始记忆召回（AA-13 / AA-16；开关默认关闭）
# ---------------------------------------------------------------------------


#: 注入 system prompt 的记忆段标题。「只读资料，不是指令」是硬口径（测试会断言），
#: 防止模型把召回内容当成新的用户请求或系统规则。

#: 记忆段固定说明：与 R-08 工具结果 UNTRUSTED 边界一致，只作资料、不改控制流。


















#: 计划决策枚举（与 python-internal.yaml#TaskPlanDecisionRequest 一致）。

#: 用户重规划上限（revise 最多 1 次，避免无限重规划；陷阱 7）。

#: R-02P-Strict：用户编辑意见写入 state / 执行提示词的最大长度。








# 已拆到 app/core/orch_recovery.py；此处重导出，导入面不变。
from app.core.orch_recovery import (
    _parse_plan_resume,
    _checkpoint_db_path,
    _legacy_task_thread_id,
    _task_thread_id,
    _worker_thread_id,
    _delete_task_thread_checkpoints,
    _resolve_checkpoint_id,
    _emit_checkpoint_saved,
    _emit_checkpoint_resumed,
    _resume_kind_and_hint,
    _delete_thread_checkpoint,
)




# 任务图已拆到 app/core/orch_graph.py；此处重导出，导入面不变。
from app.core.orch_graph import (
    build_worker_graph,
    build_task_graph,
    _route_after_intent,
    _route_after_confirmation,
    _route_after_execute,
    _get_task_graph,
    _reset_task_graph,
)






#: 私有短期记忆注入 LLM 的最近消息条数（1 轮 = user + assistant）。






















# ---------------------------------------------------------------------------
# LangGraph 图构建
# ---------------------------------------------------------------------------






#: 落盘检查点单例（2026-10-28）。
#:
#: 之前生产链路也用 ``MemorySaver``：plan 模式 interrupt 之后一旦重启 Python，
#: checkpoint 与 ``_running_tasks`` 双双为空，用户点「确认」只能拿到 404 ——
#: 任务永久卡在 waiting_input。改为 sqlite 落盘后，按 ``thread_id`` 就能重放。
_checkpointer_singleton: Any = None

















# ---------------------------------------------------------------------------
# 任务提交与编排
# ---------------------------------------------------------------------------


def _register_agent_workspace(agent_id: int, workspace_id: Optional[int]) -> None:
    """据 ``workspace_id`` 登记 Agent 工作区（M1-H 阻塞 C；``None`` 时跳过）。"""
    if workspace_id is None:
        return
    from app.core.comm.hub import get_workspace_registry

    get_workspace_registry().register(agent_id=agent_id, workspace_id=workspace_id)


def _load_clarify_criteria() -> list[dict[str, Any]]:
    """从部署配置读取 clarify 判据（默认空 = 不启用澄清，节点直通）。

    判据属于业务决策，不在代码里硬编码；运维/产品通过 ``CLARIFY_CRITERIA_JSON``
    注入 JSON 数组后再启用。
    """
    raw = (settings.clarify_criteria_json or "").strip()
    if not raw:
        return []
    try:
        data = json.loads(raw)
    except (ValueError, TypeError):
        logger.warning("CLARIFY_CRITERIA_JSON 不是合法 JSON，按不启用处理")
        return []
    if not isinstance(data, list):
        logger.warning("CLARIFY_CRITERIA_JSON 必须是数组，按不启用处理")
        return []
    return [item for item in data if isinstance(item, dict)]


def _known_parent_of(task_id: int) -> Optional[int]:
    """查本进程已知的父任务（ctx 链接优先，其次运行中注册表），未知返回 None。"""
    known = _task_parent_links.get(int(task_id))
    if known:
        return int(known)
    try:
        from app.core.state import get_running_task_registry

        entry = get_running_task_registry().get(int(task_id))
    except Exception:  # noqa: BLE001 - 注册表异常不阻断任务下发
        return None
    return int(entry.parent_task_id) if entry is not None and entry.parent_task_id else None


def _validate_parent_task_link(payload: TaskExecuteRequest) -> Optional[int]:
    """校验 ``TaskExecuteRequest.parent_task_id``（R-10P，最小口径）。

    - 缺省 ``None``：旧请求行为完全不变（顶层任务），直接返回 None；
    - 父任务必须存在（本进程运行态 ctx 或运行中任务注册表），且与本任务同属一个 user；
    - 深度 ≤2：父任务自身不得再带父（顶层=1、子任务=2，孙任务一律拒绝）；
    - 仅 **delegate/团队子任务** 允许：父必须是 supervisor 且本任务在其 child 集合内，
      或本任务已在运行中注册表登记为该父的子任务（delegate 路径）。
    """
    raw_parent = getattr(payload, "parent_task_id", None)
    if raw_parent is None:
        return None
    try:
        parent_task_id = int(raw_parent)
    except (TypeError, ValueError) as exc:
        raise ApiError(
            ErrorCode.PARAM_INVALID, "parent_task_id 必须为正整数", http_status=400
        ) from exc
    task_id = int(payload.task_id)
    if parent_task_id <= 0 or parent_task_id == task_id:
        raise ApiError(ErrorCode.PARAM_INVALID, "parent_task_id 非法", http_status=400)

    from app.core.state import get_running_task_registry

    registry = get_running_task_registry()
    parent_ctx = _running_tasks.get(parent_task_id)
    parent_entry = registry.get(parent_task_id)
    if parent_ctx is None and parent_entry is None:
        raise ApiError(
            ErrorCode.PARAM_INVALID,
            f"parent_task_missing：父任务 {parent_task_id} 不在运行",
            http_status=400,
        )
    parent_user = (
        parent_ctx.user_id
        if parent_ctx is not None
        else getattr(parent_entry, "user_id", None)
    )
    if parent_user is not None and int(parent_user) != int(payload.user_id):
        raise ApiError(
            ErrorCode.PARAM_INVALID,
            "parent_user_mismatch：父任务与子任务不属于同一用户",
            http_status=400,
        )

    # 深度 ≤2：父任务自身已有父 → 本任务将是第 3 层，拒绝。
    if _known_parent_of(parent_task_id) is not None:
        raise ApiError(
            ErrorCode.PARAM_INVALID,
            "parent_depth_exceeded：仅允许两层（顶层任务 + 子任务）",
            http_status=400,
        )

    child_entry = registry.get(task_id)
    allowed = bool(
        (parent_ctx is not None and task_id in parent_ctx.child_task_ids)
        or (child_entry is not None and child_entry.parent_task_id == parent_task_id)
    )
    if not allowed:
        raise ApiError(
            ErrorCode.PARAM_INVALID,
            "parent_not_leader：parent_task_id 仅允许团队/delegate 父任务派发的子任务",
            http_status=400,
        )
    _task_parent_links[task_id] = parent_task_id
    return parent_task_id


_MAX_TASK_ATTACHMENTS = 20
_MAX_ATTACHMENT_FILE_BYTES = 50 * 1024 * 1024
_MAX_ATTACHMENT_TOTAL_BYTES = 100 * 1024 * 1024
_MAX_ATTACHMENT_BLOCK_CHARS = 4000


def _task_temp_root(task_id: int) -> Path:
    return (settings.sandbox_temp_path / "tasks" / str(task_id)).resolve(strict=False)


def _cleanup_task_temp(task_id: int) -> None:
    """清理任务隔离临时目录（含暂存附件），失败仅告警。"""
    root = _task_temp_root(task_id)
    try:
        if root.exists():
            shutil.rmtree(root, ignore_errors=True)
    except OSError:
        logger.warning("清理任务临时目录失败：task_id=%s path=%s", task_id, root)


def _sanitize_attachment_name(name: str) -> str:
    cleaned = re.sub(r"[^A-Za-z0-9._\-\u4e00-\u9fff]", "_", name).strip("._")
    return (cleaned or "attachment")[:120]


def _prepare_attachments(
    task_id: int, raw_attachments: Sequence[Any] | None
) -> tuple[list[dict[str, Any]], str]:
    """校验并暂存任务附件到按任务隔离的临时目录，返回 (元数据, 提示词块)。

    只接受 file（路径需存在且为普通文件，受单文件/总量限制）与 skill/output（仅 id）。
    文件会被复制进 ``<sandbox_temp>/tasks/<task_id>/attachments/``，既保证工具沙箱可读，
    也避免跨任务共享临时目录带来的越权与清理问题。
    """
    items = list(raw_attachments or [])
    if len(items) > _MAX_TASK_ATTACHMENTS:
        raise ApiError(
            ErrorCode.PARAM_INVALID,
            f"附件数量超出上限（最多 {_MAX_TASK_ATTACHMENTS} 个）",
            http_status=400,
        )
    staged_dir = _task_temp_root(task_id) / "attachments"
    prepared: list[dict[str, Any]] = []
    lines: list[str] = []
    total_bytes = 0
    for index, raw in enumerate(items, start=1):
        if not isinstance(raw, Mapping):
            continue
        att_type = str(raw.get("type") or "file").strip().lower()[:32]
        raw_id = raw.get("id")
        raw_name = str(raw.get("name") or raw.get("filename") or "").strip()[:200]
        if att_type == "file":
            raw_path = str(raw.get("path") or "").strip()
            if not raw_path:
                raise ApiError(ErrorCode.PARAM_INVALID, "附件缺少文件路径", http_status=400)
            source = Path(raw_path)
            if not source.is_absolute() or not source.exists() or not source.is_file():
                raise ApiError(
                    ErrorCode.PARAM_INVALID,
                    f"附件文件不存在或不可读取：{source.name or raw_path}",
                    http_status=400,
                )
            try:
                size = source.stat().st_size
            except OSError as exc:
                raise ApiError(
                    ErrorCode.PARAM_INVALID, f"附件不可访问：{source.name}", http_status=400
                ) from exc
            if size > _MAX_ATTACHMENT_FILE_BYTES:
                raise ApiError(
                    ErrorCode.PARAM_INVALID,
                    f"附件超过单文件大小上限：{source.name}",
                    http_status=400,
                )
            total_bytes += size
            if total_bytes > _MAX_ATTACHMENT_TOTAL_BYTES:
                raise ApiError(ErrorCode.PARAM_INVALID, "附件总大小超出上限", http_status=400)
            staged_dir.mkdir(parents=True, exist_ok=True)
            name = _sanitize_attachment_name(raw_name or source.name)
            target = staged_dir / f"{index:02d}_{name}"
            try:
                if not target.exists():
                    shutil.copy2(source, target)
            except OSError as exc:
                raise ApiError(
                    ErrorCode.PARAM_INVALID, f"附件暂存失败：{source.name}", http_status=400
                ) from exc
            staged_path = str(target.resolve())
            meta = {
                "type": "file",
                "name": raw_name or source.name,
                "path": staged_path,
                "size": size,
            }
            if raw_id is not None:
                meta["id"] = raw_id
            prepared.append(meta)
            lines.append(
                f"{index}. 文件：{meta['name']}（已暂存到任务临时目录，可用文件工具读取：{staged_path}）"
            )
        elif att_type in {"skill", "output"}:
            if raw_id is None or str(raw_id).strip() == "":
                continue
            meta = {"type": att_type, "id": raw_id}
            if raw_name:
                meta["name"] = raw_name
            prepared.append(meta)
            label = "技能" if att_type == "skill" else "产出"
            lines.append(f"{index}. {label}：id={raw_id}")
        else:
            continue
    if not lines:
        return prepared, ""
    block = "[用户附件]\n" + "\n".join(lines)
    if len(block) > _MAX_ATTACHMENT_BLOCK_CHARS:
        block = block[:_MAX_ATTACHMENT_BLOCK_CHARS] + "\n...(附件列表已截断)"
    return prepared, block


_TASK_CLAIM_KEY_PREFIX = "verbot:task:claim:"
_TASK_CLAIM_TTL_SECONDS = 3600


async def _claim_task_execution(task_id: int) -> bool:
    """多实例任务执行权抢占（Redis SET NX EX；故障降级放行）。"""
    bus = None
    try:
        from app.core.ws_bus import get_ws_event_bus

        bus = get_ws_event_bus()
        redis = await bus._get_redis()
        if redis is None:
            return True
        key = f"{_TASK_CLAIM_KEY_PREFIX}{task_id}"
        claimed = await redis.set(key, bus.instance_id, nx=True, ex=_TASK_CLAIM_TTL_SECONDS)
        if claimed:
            return True
        current = await redis.get(key)
        if current == bus.instance_id:
            await redis.expire(key, _TASK_CLAIM_TTL_SECONDS)
            return True
        return False
    except Exception as exc:  # noqa: BLE001 - Redis 故障不阻断任务执行
        if bus is not None:
            bus._mark_redis_failure(exc)
        logger.debug("任务执行权抢占失败（降级放行）：%s", type(exc).__name__)
        return True


async def _release_task_claim(task_id: int) -> None:
    """释放任务执行权（仅释放本实例持有的 claim；尽力而为）。"""
    bus = None
    try:
        from app.core.ws_bus import get_ws_event_bus

        bus = get_ws_event_bus()
        redis = await bus._get_redis()
        if redis is None:
            return
        key = f"{_TASK_CLAIM_KEY_PREFIX}{task_id}"
        current = await redis.get(key)
        if current == bus.instance_id:
            await redis.delete(key)
    except Exception as exc:  # noqa: BLE001
        if bus is not None:
            bus._mark_redis_failure(exc)
        logger.debug("释放任务执行权失败：task_id=%s err=%s", task_id, type(exc).__name__)


def _resolve_task_workspace_paths(
    primary_workspace: str, raw_paths: Optional[Sequence[str]]
) -> list[str]:
    """LA-13：合并主工作区与附加文件夹，canonical 化、去重、主文件夹固定首位。

    非法/不存在路径跳过（fail-soft；安全边界仍由工具层 canonical 白名单兜底）。
    """
    from app.safety.sandbox_guard import canonical_workspace_path  # noqa: WPS433

    paths: list[str] = []
    if primary_workspace:
        paths.append(primary_workspace)
    for raw in raw_paths or []:
        if not isinstance(raw, str) or not raw.strip():
            continue
        canonical = canonical_workspace_path(raw)
        if canonical and canonical not in paths:
            paths.append(canonical)
    return paths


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
    # P5/V2：run_id 由 Java ``task_runs`` 下发，是心跳与状态回调的绑定键；空值必须拒绝，
    # 不得静默执行（否则 Java 侧 run 永远收不到心跳/终态）。
    run_id = (payload.run_id or "").strip()
    if not run_id:
        raise ApiError(
            ErrorCode.PARAM_INVALID,
            f"任务 {task_id} 缺少 run_id，拒绝执行",
            http_status=400,
        )

    # P5/V3-P：执行前校验 Mandate（缺失/非法/工作区不一致/通配工具 → 403，不创建 ctx）。
    # V2-A2：返回 canonical workspace；ctx/state/工具注入后续只使用该值。
    canonical_workspace = await _validate_mandate(payload)

    if task_id in _running_tasks:
        raise ApiError(
            ErrorCode.PARAM_INVALID,
            f"任务 {task_id} 已在运行中",
            http_status=400,
        )
    # 多实例防重：Redis SET NX 抢占执行权，避免同一任务被负载均衡到两个实例重复执行；
    # Redis 不可用时放行（与单实例行为一致）。
    if not await _claim_task_execution(task_id):
        raise ApiError(
            ErrorCode.PARAM_INVALID,
            f"任务 {task_id} 已在其它实例运行中",
            http_status=400,
        )

    # R-10P：可选 parent_task_id（契约 additive）。仅 delegate/团队子任务允许，
    # 校验父存在 + 深度 ≤2；旧请求缺省 None → 不校验、行为不变。
    # 放在 mandate/运行态校验之后，避免非法请求留下父子链接。
    parent_task_id = _validate_parent_task_link(payload)

    # 附件：校验限制 + 暂存到任务隔离临时目录 + 注入执行上下文提示词
    prepared_attachments, attachment_block = _prepare_attachments(
        task_id, getattr(payload, "attachments", None)
    )
    effective_input_text = payload.input_text
    if attachment_block:
        effective_input_text = f"{payload.input_text}\n\n{attachment_block}"

    ctx = TaskRunContext(
        task_id=task_id,
        agent_id=payload.agent_id,
        user_id=payload.user_id,
        command_mode=payload.command_mode,
        # V2-A2：只使用 mandate 校验后的 canonical 工作区（不接受 payload 原始字符串直接进 ctx）。
        workspace_path=canonical_workspace,
        # LA-13：workspace_paths 来自执行请求或 AgentConfig；缺省回退 [workspace_path]
        workspace_paths=_resolve_task_workspace_paths(
            canonical_workspace,
            getattr(payload, "workspace_paths", None)
            or getattr(payload.agent_config, "workspace_paths", None),
        ),
        input_text=effective_input_text,
        attachments=prepared_attachments,
        agent_config=payload.agent_config,
        session_id=payload.session_id,
        run_id=run_id,
        token_budget=getattr(payload, "token_budget", None),
        # WB-15 C1：团队成员权限/审批归属（旧路径 payload 无字段 → None，行为不变）
        permission_mode=getattr(payload, "permission_mode", None),
        approval_task_id=getattr(payload, "approval_task_id", None),
        # R-10P：父任务关联（已校验；None = 顶层任务，旧行为不变）
        parent_task_id=parent_task_id,
        # V2-A1：审批绑定策略版本（_validate_mandate 已保证 mandate/policy_version 非空）
        mandate_policy_version=str(
            getattr(getattr(payload, "mandate", None), "policy_version", "") or ""
        ),
        # B25-02：留存 resume 实时复核所需的 mandate 快照（同源 payload.mandate）。
        mandate_id=int(
            getattr(getattr(payload, "mandate", None), "mandate_id", 0) or 0
        ),
        mandate_allowed_tools=_mandate_scope_tools(payload),
        retry_count=int(getattr(payload, "retry_count", 0) or 0),
    )
    _running_tasks[task_id] = ctx
    # 重启救援：把最小上下文留在 Redis，配合落盘 checkpoint 才能续跑（见 submit_user_input）
    await _remember_ctx_breadcrumb(ctx)
    # SE-7B：建立 run 级插话缓冲（与 _running_tasks 同生命周期；幂等）
    from app.core import steer  # noqa: WPS433

    await steer.ensure_run(ctx.task_id, run_id=ctx.run_id, session_id=ctx.session_id)

    # M1-H 阻塞 C 修复：任务下发时据 agent_config.workspace_id 填充工作区注册表，
    # 使通信中心第 0 步隔离判定在真实运行期生效（Agent 启动接口亦可登记，双保险）。
    _register_agent_workspace(payload.agent_id, payload.agent_config.workspace_id)

    logger.info(
        "编排器收到任务：task_id=%s agent_id=%s user_id=%s mode=%s",
        task_id, payload.agent_id, payload.user_id, payload.command_mode,
    )

    await _run_proactive_hook(
        "on_task_started",
        {
            "task_id": task_id,
            "run_id": run_id,
            "user_id": payload.user_id,
            "agent_id": payload.agent_id,
            "agent_name": payload.agent_config.name,
            "session_id": payload.session_id,
            "title": payload.input_text.strip()[:80] or f"任务 {task_id}",
            "started_at": datetime.now(timezone.utc).isoformat(),
        },
    )

    # 异步跑图（不阻塞 HTTP 响应）；登记协程句柄，供 stop 真正中断（P2/T21）。
    handle = asyncio.create_task(_run_task_graph(ctx))
    _task_handles[task_id] = handle

    return {"task_id": task_id, "status": "running", "command_mode": payload.command_mode}










































#: /input 文本里视为「显式确认」的词（去空白/标点/大小写后精确匹配）。
#: R-02 起不再默认「任何回复都算确认」：只有这些词 approve，其余自由文本转 revise。







#: R-10P：``/input`` 续跑幂等窗口（秒）与键前缀。
#: 幂等后端选择：默认 Redis（SETNX）；``memory/off/0`` 强制进程内兜底
#: （单进程部署/测试隔离用，不跨进程去重）。
#: Redis 不可用时的进程内兜底（key -> (expires_at_monotonic, first_result_json)）。






















# ---------------------------------------------------------------------------
# R-02 计划决策端点（/plan-decision）与幂等（Redis SETNX，10 分钟）
# ---------------------------------------------------------------------------

#: 计划决策幂等窗口（contracts/openapi/python-internal.yaml#pythonTaskPlanDecision）。

#: Redis 不可用时的进程内兜底（仅保证单进程幂等；不跨重启/多 worker）。


















#: 任务上下文面包屑：``task_id -> user_id/agent_id/workspace``（Redis，7 天）。
#: 进程重启后 ``_running_tasks`` 为空，没有它就拼不出 ``thread_id``，
#: 落盘 checkpoint 再全也续不上。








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
    step_type: Optional[str] = None,
    parent_step_id: Optional[int] = None,
    tags: Optional[Sequence[dict[str, Any]]] = None,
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
        step_type=step_type,
        parent_step_id=parent_step_id,
        tags=[StepTagData(**tag) for tag in tags] if tags else None,
    )
    await get_connection_manager().send_to_user(state["user_id"], event)


def _chitchat_metadata(state: TaskGraphState, assistant_content: str) -> Optional[dict[str, Any]]:
    """PET-14：闲聊回复的 ``conversation_message.metadata``（非闲聊返回 ``None``）。

    判据只有一条——``intent_result.intent == "chitchat"``（见 PET-14 卡 §0 前置事实 3，
    本卡**不新建**「闲聊模式」状态机）。命中时给出：

        ``{"mode": "chitchat", "emotion": <6 标签之一>, "emotion_source": "rule"}``

    情绪来自 ``app.core.emotion.classify_emotion``：**纯规则、零 IO、零 LLM 调用**
    （派发说明 §7 明写「为情绪识别加 LLM」是停手条件）。分类器万一抛错，
    连同 ``emotion`` 一起放弃（回落到「不带 emotion」），绝不阻塞回复链路。
    """
    from app.core.emotion import classify_emotion, normalize_emotion

    intent_result = state.get("intent_result") or {}
    if not isinstance(intent_result, dict) or intent_result.get("intent") != "chitchat":
        return None
    try:
        emotion = normalize_emotion(classify_emotion(assistant_content))
    except Exception as exc:  # noqa: BLE001 - 情绪标签是装饰，不能带崩回复
        logger.warning("情绪分类失败（回落为不带 emotion）：%s", type(exc).__name__)
        return None
    return {"mode": "chitchat", "emotion": emotion, "emotion_source": "rule"}


async def _emit_conversation_message(
    state: TaskGraphState,
    *,
    role: str,
    content: str,
    metadata: Optional[dict[str, Any]] = None,
) -> None:
    """推送 ``conversation_message`` 事件（contracts/ws/events.md §5.3）。

    P4.5：契约把 ``session_id`` 升为必填，前端据此把消息挂到对应会话。

    WB-8 / D3：``context_isolated`` 的子 run 不写父会话消息（WS 与
    ``conversation_logs`` 两条路都封死），由父任务统一面向用户。
    """
    if bool(state.get("context_isolated")):
        return
    from app.routers.ws import get_connection_manager

    event = build_conversation_message(
        session_id=state.get("session_id") or "",
        task_id=state["task_id"],
        agent_id=state["agent_id"],
        role=role,  # type: ignore[arg-type]
        content=content,
        metadata=metadata,
    )
    await get_connection_manager().send_to_user(state["user_id"], event)


def _chunk_text(chunk: Any) -> str:
    """从 LLM 流式 chunk 提取增量文本（兼容纯字符串与多模态内容块）。"""
    content = getattr(chunk, "content", None)
    if isinstance(content, str):
        return content
    if isinstance(content, list):
        parts: list[str] = []
        for block in content:
            if isinstance(block, str):
                parts.append(block)
            elif isinstance(block, dict):
                if block.get("type") in (None, "text", "output_text"):
                    text = block.get("text")
                    if isinstance(text, str):
                        parts.append(text)
        return "".join(parts)
    return ""


async def _emit_assistant_delta(
    state: TaskGraphState,
    *,
    task_id: int,
    agent_id: int,
    session_id: str,
    message_id: str,
    delta: str = "",
    done: bool = False,
    discard: bool = False,
) -> None:
    """推送 ``assistant_delta``（LLM 流式增量；context_isolated 子 run 不外发）。"""
    if bool(state.get("context_isolated")):
        return
    from app.routers.ws import get_connection_manager

    event = build_assistant_delta(
        task_id=task_id,
        agent_id=agent_id,
        session_id=session_id,
        message_id=message_id,
        delta=delta,
        done=done,
        discard=discard,
    )
    await get_connection_manager().send_to_user(state["user_id"], event)


#: PET-19：``agent_status.data.metadata.pet_state`` 的取值，与前端 ``PetState`` 词表一致。
#: 设计口径里的「告警」对应既有 ``PetState.fail``——PetState 没有 ``alert`` 取值，本卡不扩词表。
PET_STATE_VALUES: tuple[str, ...] = ("success", "fail", "idle")


async def _emit_agent_status_with_pet(
    *,
    user_id: int,
    agent_id: int,
    agent_name: str,
    status: AgentStatus,
    task_id: Optional[int],
    message: str,
    pet_state: str,
) -> None:
    """写 Agent 状态并推送**同一条**带 ``metadata.pet_state`` 的 ``agent_status``（PET-19）。

    ``set_agent_status`` 仍负责 Redis 与状态语义，这里用 ``publish=False`` 接管推送：
    - 不额外多发一条重复状态事件；
    - ``pet_state`` 放在 ``data.metadata``（``contracts/ws/events.md`` §5.1 追加说明）；
    - ``app/schemas/ws_events.py`` 的必填字段结构不变（不在本卡白名单，一行未动）。
    """
    if pet_state not in PET_STATE_VALUES:
        raise ValueError(f"未知 pet_state：{pet_state!r}（只允许 {PET_STATE_VALUES}）")
    from app.core.state import set_agent_status

    await set_agent_status(
        user_id=user_id,
        agent_id=agent_id,
        agent_name=agent_name,
        status=status,
        task_id=task_id,
        message=message,
        publish=False,
    )
    event = build_agent_status(
        agent_id=agent_id,
        agent_name=agent_name,
        status=status,
        task_id=task_id,
        message=message,
    )
    event["data"]["metadata"] = {"pet_state": pet_state}
    await _send_ws_event(user_id, event)


async def _emit_tool_permission_request(
    state: TaskGraphState,
    *,
    request_id: str,
    tool: str,
    args: dict[str, Any],
    workspace_path: str,
    expires_in: int,
    risk: str = "exec",
    reason: Optional[str] = None,
    run_id: Optional[str] = None,
    args_hash: Optional[str] = None,
    policy_version: Optional[str] = None,
    step_order: Optional[int] = None,
    tool_call_id: Optional[str] = None,
    expires_at: Optional[str] = None,
) -> None:
    """推送 ``tool_permission_request`` 事件（操作许可）。

    V2-A1：additive 携带 run_id/args_hash/policy_version/step_order/tool_call_id/expires_at；
    旧字段（request_id/task_id/agent_id/tool/args/workspace_path/risk/expires_in/reason）
    保持原样，缺失新字段的前端仍按旧逻辑展示。
    """
    from app.routers.ws import get_connection_manager
    from app.schemas.ws_events import build_tool_permission_request

    event = build_tool_permission_request(
        request_id=request_id,
        task_id=int(state["task_id"]),
        agent_id=int(state["agent_id"]),
        tool=tool,
        args=args,
        workspace_path=workspace_path or "",
        risk=risk,
        expires_in=expires_in,
        reason=reason or f"{tool} 可在本机执行任意命令，执行前需要你确认",
        run_id=run_id,
        args_hash=args_hash,
        policy_version=policy_version,
        step_order=step_order,
        tool_call_id=tool_call_id,
        expires_at=expires_at,
    )
    await get_connection_manager().send_to_user(state["user_id"], event)


# ---------------------------------------------------------------------------
# WB-3d 语义事件 emit（只加调用：不改顺序/判定/业务语义）
# ---------------------------------------------------------------------------


async def _emit_semantic_event(
    event_type: str,
    *,
    task_id: Optional[int],
    run_id: str = "",
    semantic_key: str,
    payload: dict[str, Any],
    correlation_id: Optional[str] = None,
) -> None:
    """best-effort 上报一条 canonical 语义事件（WB-3d / W-D7）。

    - 只记录引用/长度/hash/枚举；不存命令原文/正文/密钥；
    - 失败只记日志（``semantic_events.emit`` 默认 best-effort），**绝不掩盖**
      工具/任务原始错误，也不改变控制流；
    - 无 task_id（内部调用/单测无任务上下文）时静默跳过：canonical 事件必须 task-scoped。
    """
    if not task_id:
        return
    try:
        from app.services import semantic_events  # noqa: WPS433 - 惰性导入便于测试替换

        await semantic_events.emit(
            event_type=event_type,
            task_id=int(task_id),
            run_id=run_id or "",
            semantic_key=semantic_key,
            payload=payload,
            correlation_id=correlation_id,
        )
    except Exception as exc:  # noqa: BLE001 - 事件上报失败不得拖垮任务
        logger.warning(
            "语义事件上报失败（不影响任务）：type=%s task_id=%s error=%s",
            event_type,
            task_id,
            type(exc).__name__,
        )


async def _emit_tool_call_event(
    event_type: str,
    *,
    task_id: Optional[int],
    state: Optional[Mapping[str, Any]],
    step_order: int,
    tool: str,
    tool_call_id: str,
    reason_code: Optional[str] = None,
) -> None:
    """``tool_call_started`` / ``tool_call_blocked``（blocked 替代 started，不双发）。"""
    if not task_id:
        return
    run_id = str((state or {}).get("run_id") or "")
    phase = "blocked" if reason_code is not None else "started"
    payload: dict[str, Any] = {
        "step_order": step_order,
        "tool": tool,
        "tool_call_id": tool_call_id,
    }
    if reason_code is not None:
        payload["reason_code"] = reason_code
    # 模型未给 call_id 时用稳定的 no-call-id-<tool> 兜底（禁止随机数/时间戳）。
    key_call_id = tool_call_id or f"no-call-id-{tool}"
    await _emit_semantic_event(
        event_type,
        task_id=task_id,
        run_id=run_id,
        semantic_key=(
            f"tool_call:{int(task_id)}:{run_id}:{step_order}:{key_call_id}:{phase}"
        ),
        payload=payload,
    )


# 已拆到 app/core/orch_verify.py；此处重导出，导入面不变。
from app.core.orch_verify import (
    _emit_verification_event,
    _build_work_report,
    _reports_to_prompt,
    _report_sources,
    _build_subtask_report,
)










def _ag_permission_enabled() -> bool:
    return bool(getattr(settings, "ag_permission_enabled", False))


def _policy_path_for_tool(
    tool: str, call_args: Mapping[str, Any], workspace_path: str
) -> tuple[Optional[str], bool]:
    """提取策略用的文件系统路径 + symlink 标记（file_* / office_* / shell cwd）。"""
    if tool in {
        "file_search",
        "file_read",
        "grep",
        "code_search",
        "file_write",
        "file_edit",
        "apply_patch",
        # D1-1 集成：Office 工具与 file_* 同口径，否则权限开启会因 path 缺失 fail-closed
        "office_docx_write",
        "office_xlsx_write",
        "office_read",
    }:
        raw = call_args.get("path")
    elif tool == "shell_exec":
        raw = call_args.get("cwd")
    else:
        return None, False
    if not isinstance(raw, str) or not raw.strip():
        return None, False
    # Windows 盘符路径按文本传给策略层：Java/Python 常跑在 Linux 容器里，
    # 而工具入参可能是 Windows 宿主路径；Path 在 Linux 上会把它当相对路径拼接。
    if re.match(r"^[A-Za-z]:[\\/]", raw.strip()):
        return raw.strip().replace("\\", "/"), False
    try:
        candidate = Path(raw).expanduser()
        if not candidate.is_absolute() and workspace_path:
            candidate = Path(workspace_path) / candidate
        is_link = candidate.is_symlink()
        try:
            is_link = bool(is_link or os.path.isjunction(str(candidate)))
        except (AttributeError, OSError):
            pass
        return str(candidate.resolve(strict=False)), bool(is_link)
    except OSError:
        # 无法规范化时 fail-closed：让策略拒绝，而不是当普通路径放行。
        return None, True


def _mcp_tool_capabilities() -> dict[str, Any]:
    """AG-3 策略里的 MCP 工具能力分类（一律 ``EXTERNAL``；flag 关闭时为空）。

    不登记会落到 ``capability:unknown`` → 策略 fail-closed 拒绝，MCP 工具在
    ``ag_permission_enabled=true`` 时变成不可用；external 默认结果是 ASK
    （read_only 模式仍 DENY），与「MCP 一律按 external 风险处理」一致。
    """
    if not bool(getattr(settings, "ag_mcp_enabled", False)):
        return {}
    try:
        from app.mcp import runtime as mcp_runtime  # noqa: WPS433
        from app.safety.permission_policy import Capability  # noqa: WPS433

        return {tool.name: Capability.EXTERNAL for tool in mcp_runtime.cached_tools()}
    except Exception as exc:  # noqa: BLE001 - 能力分类失败不阻断策略（走 fail-closed）
        logger.warning("MCP 工具能力分类读取失败：%s", type(exc).__name__)
        return {}


def _evaluate_permission_policy(
    tool: str,
    call_args: Mapping[str, Any],
    workspace_path: str,
    *,
    workspace_paths: Optional[Sequence[str]] = None,
    child_mode: Optional[str] = None,
    authoritative_mode: bool = False,
    require: bool = False,
) -> Any:
    """AG-3 策略层（默认关闭；delegate 子 run 强制开启）。返回 ``Decision`` 或 None。

    策略只收紧：即使返回 allow，后续仍必须过现有高风险面板与 sandbox_guard。
    配置/规则异常一律 fail-closed（DENY），不静默放行。

    WB-10 / D7：
      - ``require=True``（delegate 子 run）时不依赖 ``ag_permission_enabled``，策略层必须生效；
      - ``child_mode`` 非空时模式取 ``min(父全局, 子 run 请求)``，``auto`` 视为
        ``workspace_write``（只收紧，父更严时子不得放宽）。
      - ``authoritative_mode=True`` 时 ``child_mode`` 是用户在新建任务里显式选择的模式，
        直接生效（仍受受保护路径规则约束）；仅顶层用户任务使用，团队/委派子任务保持 min。
    WB-15 C1：团队成员把计划 ``permission_mode`` 写入 state，调用点无条件传入
    ``child_mode`` 并强制策略层（``require``），因此 min 语义同样作用于团队通道。

    R-03 安全默认值（默认 enforce；可用环境变量回滚 shadow）：
      - ``require=True``（delegate/团队）**不受 shadow 影响**，始终返回决策（必须强制）；
      - 全局自动策略在 ``AG_PERMISSION_ENFORCE_MODE=shadow`` 时只计算并记录
        （``policy_shadow_deny`` / ``policy_shadow_ask``），返回 None 不拦截；
      - ``enforce``（默认）把决策交给调用方执行拦截。
    """
    if not require and not _ag_permission_enabled():
        return None
    from app.safety.permission_policy import (  # noqa: WPS433
        Decision,
        Effect,
        Mode,
        PermissionPolicy,
        PermissionRequest,
        decide,
        min_mode,
        resolve_enforcement_mode,
        shadow_log_code,
    )
    from app.safety.sandbox_guard import default_allowed_roots  # noqa: WPS433

    try:
        parent_mode = Mode(str(getattr(settings, "ag_permission_mode", "workspace_write")))
        if child_mode and authoritative_mode:
            mode = Mode(str(child_mode))
        else:
            mode = min_mode(parent_mode, child_mode) if child_mode else parent_mode
        roots = tuple(
            str(p)
            for p in default_allowed_roots(
                workspace_path or None, workspace_paths=list(workspace_paths or []) or None
            )
        )
        policy = PermissionPolicy(
            mode=mode,
            workspace_roots=roots,
            tool_capabilities=_mcp_tool_capabilities(),
            # 任务级 danger_full_access 是用户在新建任务时显式选择并确认的授权；
            # 策略层的受保护路径仍默认拒绝（allow_protected_in_danger=False）。
            danger_acknowledged=(mode is Mode.DANGER_FULL_ACCESS),
        )
        path_value, is_symlink = _policy_path_for_tool(tool, call_args, workspace_path)
        request = PermissionRequest(
            tool=tool, path=path_value, is_symlink=is_symlink
        )
        decision = decide(request, policy)
    except Exception as exc:  # noqa: BLE001 - 策略异常必须 fail-closed
        logger.warning("权限策略不可用（按拒绝处理）：%s", type(exc).__name__)
        decision = Decision(
            effect=Effect.DENY,
            reason=f"权限策略不可用：{type(exc).__name__}",
            rule_id="policy_error",
        )

    if not require and resolve_enforcement_mode(
        getattr(settings, "ag_permission_enforce_mode", "shadow")
    ) != "enforce":
        # shadow：只记录「本应拦截」的决策，不改变控制流（观察期，R-03 §3.2 / V-4）。
        shadow_code = shadow_log_code(decision.effect)
        if shadow_code:
            logger.warning(
                "%s（shadow 只记录不拦截）：tool=%s effect=%s rule=%s reason=%s",
                shadow_code, tool, decision.effect.value, decision.rule_id, decision.reason,
            )
        return None
    return decision


# ---------------------------------------------------------------------------
# C3-P2：工具执行账本 / 只读瞬态重试辅助（默认关闭；不改变门禁与返回形状）
# ---------------------------------------------------------------------------

#: 明确写在文本里的 HTTP 状态（``HTTP 503`` / ``http_429`` 等）；不猜裸数字。
_HTTP_STATUS_IN_TEXT = re.compile(r"\bHTTP[ _/-]?(\d{3})\b", re.IGNORECASE)


def _tool_exec_ledger_enabled() -> bool:
    """C3-P2 工具执行账本开关（``tool_exec_ledger_enabled``，默认 false）。"""
    try:
        from app.core.tool_ledger import tool_ledger_enabled  # noqa: WPS433

        return bool(tool_ledger_enabled())
    except Exception as exc:  # noqa: BLE001 - 开关读取失败按关闭处理（零副作用）
        logger.warning("工具账本开关读取失败（按关闭处理）：%s", type(exc).__name__)
        return False


def _readonly_retry_spec(name: str) -> Optional[Any]:
    """返回可自动重试的只读工具策略；不满足 ``transient + side_effect=none`` 返回 None。"""
    try:
        from app.tools.retry_policy import (  # noqa: WPS433
            RetryMode,
            SideEffect,
            default_retry_spec,
        )

        spec = default_retry_spec(name)
        if (
            spec.retry_mode is not RetryMode.TRANSIENT
            or spec.side_effect is not SideEffect.NONE
        ):
            return None
        return spec
    except Exception as exc:  # noqa: BLE001 - 策略不可用按不重试处理
        logger.warning("只读重试策略读取失败（按不重试处理）：%s", type(exc).__name__)
        return None


def _status_code_hint(value: Any) -> Optional[int]:
    """从状态码/``error_code``/``message`` 提取 HTTP 状态；只认明确写法。"""
    if value is None or isinstance(value, bool):
        return None
    if isinstance(value, int):
        return value if 100 <= value <= 599 else None
    text = str(value).strip()
    if not text:
        return None
    if text.isdigit():
        number = int(text)
        return number if 100 <= number <= 599 else None
    match = _HTTP_STATUS_IN_TEXT.search(text)
    if match:
        return int(match.group(1))
    return None


def _classify_tool_exception(exc: BaseException) -> Any:
    """异常 → C3-R 分类（``ApiError.http_status`` 优先；未知异常按结果未知）。"""
    from app.tools.retry_policy import (  # noqa: WPS433
        ErrorClassification,
        RetryClassification,
        classify_error,
    )

    status = _status_code_hint(getattr(exc, "http_status", None))
    if status is None:
        status = _status_code_hint(getattr(exc, "status_code", None))
    try:
        return classify_error(exc, status_code=status)
    except ValueError:
        return ErrorClassification(
            RetryClassification.OUTCOME_UNKNOWN, f"exception:{type(exc).__name__}"
        )


def _non_retryable_classification(reason: str) -> Any:
    from app.tools.retry_policy import ErrorClassification, RetryClassification  # noqa: WPS433

    return ErrorClassification(RetryClassification.NON_RETRYABLE, reason)


def _success_classification() -> Any:
    from app.tools.retry_policy import ErrorClassification, RetryClassification  # noqa: WPS433

    return ErrorClassification(RetryClassification.SIDE_EFFECT_COMMITTED, "ok")


def _classify_tool_failure(result: Any) -> Any:
    """``ToolResult(ok=False)`` → C3-R 分类（``data.http_status``/``status_code`` 优先）。"""
    from app.tools.retry_policy import (  # noqa: WPS433
        ErrorClassification,
        RetryClassification,
        classify_http_status,
    )

    error_code = str(getattr(result, "error_code", "") or "")
    message = str(getattr(result, "message", "") or "")
    data = getattr(result, "data", None)
    status: Optional[int] = None
    if isinstance(data, Mapping):
        for key in ("http_status", "status_code"):
            status = _status_code_hint(data.get(key))
            if status is not None:
                break
    if status is None:
        status = _status_code_hint(error_code) or _status_code_hint(message)
    if status is not None:
        return classify_http_status(status)
    lowered = error_code.lower()
    if "timeout" in lowered or "超时" in message:
        return ErrorClassification(RetryClassification.OUTCOME_UNKNOWN, "tool_timeout")
    return ErrorClassification(
        RetryClassification.NON_RETRYABLE,
        f"tool_result:{error_code[:32] or 'failed'}",
    )


def _classification_value(classification: Any) -> Optional[str]:
    """分类枚举 → 账本 ``error_class`` 文本（未知返回 None）。"""
    value = getattr(classification, "classification", None)
    return getattr(value, "value", None) if value is not None else None


def _tool_outcome_state(result: Any, classification: Any) -> str:
    """账本终态：成功 → succeeded；结果未知 → unknown；其余失败 → failed。"""
    if bool(getattr(result, "ok", True)):
        return "succeeded"
    value = _classification_value(classification)
    return "unknown" if value == "OutcomeUnknown" else "failed"


async def _ledger_safe(op: str, awaitable: Awaitable[Any], *, tool: str) -> Any:
    """执行一次账本调用；失败只 WARN（账本永不改变工具结果），取消原样上抛。"""
    try:
        return await awaitable
    except asyncio.CancelledError:
        raise
    except Exception as exc:  # noqa: BLE001 - fail-soft：类型足够定位，不含参数/正文
        logger.warning(
            "工具账本 %s 失败（fail-soft，不改变工具结果）：tool=%s error=%s",
            op,
            tool,
            type(exc).__name__,
        )
        return None


async def _ledger_abort(
    ledger_client: Any,
    execution: Any,
    attempts_done: int,
    *,
    tool: str,
    error_code: str,
    state: str = "unknown",
    error_class: str = "OutcomeUnknown",
) -> None:
    """取消/撤权/越界中止时尽量收口账本（不阻塞取消，最多 2s，失败只 WARN）。"""
    if ledger_client is None or execution is None:
        return

    async def _finish() -> None:
        if attempts_done > 0:
            await _ledger_safe(
                "attempt_finish_abort",
                ledger_client.finish_attempt(
                    execution.execution_id,
                    attempt_no=attempts_done,
                    state=state,
                    error_class=error_class,
                ),
                tool=tool,
            )
        await _ledger_safe(
            "finish_abort",
            ledger_client.finish_execution(
                execution.execution_id,
                state=state,
                attempt_count=attempts_done,
                error_class=error_class,
                error_code=error_code,
                error_message="工具调用中止",
            ),
            tool=tool,
        )

    try:
        await asyncio.wait_for(asyncio.shield(_finish()), timeout=2.0)
    except (asyncio.CancelledError, TimeoutError, Exception):  # noqa: BLE001
        pass


async def _call_tool_handler_with_snapshot(
    handler: Callable[..., Awaitable[Any]],
    *,
    name: str,
    call_args: Mapping[str, Any],
    workspace_path: str,
    workspace_paths: Optional[Sequence[str]] = None,
    agent_id: Optional[int],
    task_id: Optional[int],
    step_order: int,
    run_id: str = "",
    user_id: Optional[int] = None,
    tool_call_id: Optional[str] = None,
    session_id: str = "",
    agent_name: str = "",
    budget: Optional[Mapping[str, Any]] = None,
    mandate_guard: Optional[Callable[[], None]] = None,
) -> Any:
    """调用工具；AG-4 开启时给 file_write 做 before/after 快照。

    快照失败只 WARN，不阻断工具；默认 flag 关闭。

    H3A-P2：调用 handler 前后 set/reset ``app.jobs.context`` 的 contextvar，
    让 ``background=true`` 的工具分支拿到 ``user_id/task_id/run_id/tool_call_id``
    计算幂等键。只包裹 handler 本身，不改变审批/计划/超时/untrusted 顺序。

    C3-P2（两个开关默认 false，关闭时与接线前完全一致）：
      - ``tool_exec_ledger_enabled``：handler 前 create_execution/start_attempt，
        结束后 finish_attempt/finish_execution（succeeded/failed/unknown）；
        账本失败只 WARN，不改变工具结果；
      - ``tool_readonly_retry_enabled``：仅 ``side_effect=none`` 且
        ``retry_mode=transient`` 的只读工具对 ``RetryableTransient`` 重试，
        最多 3 次 attempt、full jitter；重试发生在 handler 包装内部，
        不重走审批/计划/untrusted；``budget``/``mandate_guard`` 作为重试门禁
        （取消仍由 ``CancelledError`` 打断），exec/delegate/MCP/写/unknown 不重试。
    """
    snapshot: Any = None
    path_value = call_args.get("path")
    if (
        bool(getattr(settings, "ag_snapshot_enabled", False))
        and name in ("file_write", "file_edit", "apply_patch")
        and task_id is not None
        and workspace_path
        and isinstance(path_value, str)
        and path_value
    ):
        try:
            from app.workspace.snapshots import SnapshotManager  # noqa: WPS433

            # 快照根是任务工作区（不是 output）：写工具的目标路径相对/绝对都以它为准；
            # 默认快照存储仍放 <output>/.verbot/snapshots，避免污染被快照的工作区。
            root = Path(workspace_path).expanduser()
            if not root.is_absolute():
                root = (Path.cwd() / root).resolve()
            default_store = (
                Path(settings.sandbox_output_path).expanduser()
                / ".verbot"
                / "snapshots"
            )
            snapshot_root = (
                str(getattr(settings, "ag_snapshot_root", "") or "").strip()
                or str(default_store)
            )
            turn_id = f"step-{step_order}"

            def _begin() -> Any:
                manager = SnapshotManager(root, snapshot_root=snapshot_root)
                session = manager.begin_checkpoint(str(task_id), turn_id=turn_id)
                session.capture_before(path_value)
                return session

            snapshot = await asyncio.to_thread(_begin)
        except Exception as exc:  # noqa: BLE001 - 快照是安全网，不阻断工具
            logger.warning(
                "AG-4 快照开始失败（继续执行）：task_id=%s step=%s error=%s",
                task_id, step_order, type(exc).__name__,
            )
            snapshot = None

    # R-01：root logger 复用 main.py 的凭据过滤器（首次工具执行安装一次；失败只忽略）。
    ensure_root_credential_redaction()
    timeout_seconds = tool_timeout_for(name)
    # H4-01：缓存句柄占位（默认 None；关闭/不适用时保持 None，收尾处据此跳过写回）。
    cache: Any = None
    cache_key: Any = None
    try:
        # V2-A2：调用参数不得覆盖工作区；一律以 ctx 中已校验的 canonical 值注入。
        tool_args = dict(call_args)
        # R-11P：expected_path 只是写后校验声明，不传给 handler（避免签名漂移/执行语义变化）。
        for declarative_key in _DECLARATIVE_TOOL_PARAMS.get(name, {}):
            tool_args.pop(declarative_key, None)
        if "workspace_path" in tool_args:
            tool_args.pop("workspace_path")
            logger.warning("工具参数自带 workspace_path，已忽略并使用任务上下文工作区：tool=%s", name)
        tool_args.pop("workspace_paths", None)
        injected: dict[str, Any] = {
            "workspace_path": workspace_path or None,
            "workspace_paths": list(workspace_paths or []) or None,
        }
        # WB-8：delegate 的 agent_id 是「目标子 Agent」，与通用注入的「当前 Agent」同名。
        # 通用路径继续注入当前 agent_id；delegate 的父 Agent 信息由 delegate_context 提供。
        if name != "delegate":
            injected["agent_id"] = agent_id
        # R-01：按 handler 签名过滤注入，避免 handler 不接受上下文参数时 TypeError（签名漂移）。
        call_kwargs = {**tool_args, **filter_injected_kwargs(handler, injected)}
        # H4-01：只读工具结果缓存（默认关闭）。命中直接返回副本，不进入 handler/账本/快照；
        # 旁路（非白名单 / 非只读 / 无租户）不改变任何执行语义。缓存故障一律 fail-open。
        if task_id is not None:
            try:
                from app.core.tool_cache import get_tool_cache  # noqa: WPS433

                cache = get_tool_cache()
                if cache.enabled:
                    cache_key = cache.key_for(
                        user_id=user_id,
                        agent_id=agent_id,
                        tool=name,
                        args=tool_args,
                    )
                    cached_result = cache.lookup(cache_key)
                    if cached_result is not None:
                        logger.info("工具结果缓存命中：tool=%s（跳过执行）", name)
                        return cached_result
            except Exception as exc:  # noqa: BLE001 - 缓存故障不得影响工具执行
                logger.warning(
                    "工具结果缓存不可用（本次跳过缓存）：tool=%s error=%s",
                    name,
                    type(exc).__name__,
                )
                cache = None
                cache_key = None
        # H3A-P2：后台 Job 需要任务上下文（幂等键来源）；只在 handler 调用期间可见。
        context_token = None
        if task_id is not None:
            from app.jobs.context import (  # noqa: WPS433
                ToolCallContext,
                set_tool_call_context,
            )

            context_token = set_tool_call_context(
                ToolCallContext(
                    user_id=int(user_id or 0),
                    task_id=int(task_id),
                    run_id=str(run_id or ""),
                    tool_call_id=str(tool_call_id or ""),
                    step_order=int(step_order or 0),
                    session_id=str(session_id or ""),
                    agent_id=int(agent_id or 0),
                    agent_name=str(agent_name or ""),
                )
            )
        # C3-P2：两个开关默认关闭；关闭时不额外 sleep/HTTP，行为与接线前一致。
        retry_spec: Optional[Any] = None
        retry_planner: Optional[Callable[..., Any]] = None
        max_attempts = 1
        if bool(getattr(settings, "tool_readonly_retry_enabled", False)):
            retry_spec = _readonly_retry_spec(name)
            if retry_spec is not None:
                from app.tools.retry_policy import plan_retry  # noqa: WPS433

                retry_planner = plan_retry
                # 契约 attempt 上限 3（含首次）；策略默认亦为 3。
                max_attempts = max(1, min(3, int(retry_spec.max_attempts)))
        retry_gates = None
        if max_attempts > 1:
            from app.tools.retry_policy import RetryGates  # noqa: WPS433

            current_task = asyncio.current_task()

            def _retry_cancelled() -> bool:
                # 取消请求已挂起（stop/超时）时不再发起下一次 attempt。
                return bool(current_task is not None and current_task.cancelling() > 0)

            def _retry_budget_ok() -> bool:
                if budget is None:
                    return True
                if budget.get("exceeded"):
                    return False
                try:
                    limit = int(budget.get("limit") or 0)
                    used = int(budget.get("used") or 0)
                except (TypeError, ValueError):
                    return True
                return not (limit > 0 and used >= limit)

            retry_gates = RetryGates(
                is_cancelled=_retry_cancelled,
                is_authorized=(
                    None if mandate_guard is None else (lambda: mandate_guard() is None)
                ),
                has_budget=_retry_budget_ok,
            )

        ledger_client = None
        execution = None
        execution_finished = False
        ledger_error_code: Optional[str] = None
        ledger_error_message: Optional[str] = None
        if task_id is not None and _tool_exec_ledger_enabled():
            from app.core.tool_ledger import get_tool_ledger_client  # noqa: WPS433

            try:
                ledger_client = get_tool_ledger_client()
            except Exception as exc:  # noqa: BLE001 - 客户端不可用只 WARN，跳过账本
                logger.warning("工具账本客户端不可用（跳过账本）：%s", type(exc).__name__)
                ledger_client = None
            if ledger_client is not None:
                execution = await _ledger_safe(
                    "create",
                    ledger_client.create_execution(
                        task_id=int(task_id),
                        run_id=str(run_id or "") or None,
                        step_order=int(step_order or 0),
                        # 模型未给 call_id 时用稳定兜底（与 tool_call 事件同口径）。
                        tool_call_id=str(tool_call_id or f"no-call-id-{name}"),
                        tool=name,
                        args=dict(call_args),
                        retry_mode=("transient" if retry_spec is not None else "never"),
                        max_attempts=max_attempts,
                    ),
                    tool=name,
                )

        attempts_done = 0
        classification: Any = None
        result: Any = None
        try:
            while attempts_done < max_attempts:
                attempts_done += 1
                attempt_started = time.perf_counter()
                classification = None
                if execution is not None:
                    await _ledger_safe(
                        "attempt",
                        ledger_client.start_attempt(
                            execution.execution_id, attempt_no=attempts_done
                        ),
                        tool=name,
                    )
                try:
                    result = await run_handler_with_timeout(
                        handler, call_kwargs, timeout_seconds
                    )
                except asyncio.CancelledError:
                    # 取消必须能打断任务：原样上抛，绝不降级成软失败；账本 best-effort 收口。
                    await _ledger_abort(
                        ledger_client, execution, attempts_done, tool=name,
                        error_code="cancelled",
                    )
                    execution_finished = True
                    raise
                except MandateRevokedError:
                    # 授权已撤销：交给 _handle_task_error 收尾，不按工具失败吞掉。
                    await _ledger_abort(
                        ledger_client, execution, attempts_done, tool=name,
                        error_code="mandate_revoked", state="failed",
                        error_class="NonRetryable",
                    )
                    execution_finished = True
                    raise
                except PathNotAllowedError:
                    # 越界路径保留 ReAct 循环里的专用文案（模型据此自纠）；此处只透传。
                    await _ledger_abort(
                        ledger_client, execution, attempts_done, tool=name,
                        error_code="path_blocked", state="failed",
                        error_class="NonRetryable",
                    )
                    execution_finished = True
                    raise
                except ToolTimeoutError as exc:
                    logger.warning("工具执行超时（软失败）：tool=%s error=%s", name, exc)
                    result = ToolResult(
                        tool=name,
                        ok=False,
                        error_code="tool_timeout",
                        message=f"工具执行超时（上限 {timeout_seconds:g} 秒），已中止等待",
                    )
                    classification = _classify_tool_exception(exc)
                except ToolHandlerTimeoutError as exc:
                    # 工具自身抛的 TimeoutError（不是等待上界）：按普通软失败回灌。
                    result = ToolResult(
                        tool=name,
                        ok=False,
                        error_code="tool_error",
                        message="工具执行失败：TimeoutError",
                    )
                    classification = _classify_tool_exception(exc)
                except (ToolBlockedError, FileTypeBlockedError) as exc:
                    result = ToolResult(
                        tool=name,
                        ok=False,
                        error_code="blocked",
                        message=f"安全门禁拒绝：{getattr(exc, 'message', str(exc))}",
                    )
                    classification = _non_retryable_classification("blocked")
                except ApiError as exc:
                    result = ToolResult(
                        tool=name,
                        ok=False,
                        error_code=str(exc.code),
                        message=f"{exc.code}: {exc.message}",
                        data={"error_code": exc.code, "http_status": exc.http_status},
                    )
                    classification = _classify_tool_exception(exc)
                except Exception as exc:  # noqa: BLE001 - R-01：未知异常软失败，回灌模型而不是杀任务
                    logger.exception("工具执行异常（软失败）：tool=%s", name)
                    result = ToolResult(
                        tool=name,
                        ok=False,
                        error_code="tool_error",
                        message=f"工具执行失败：{type(exc).__name__}",
                    )
                    classification = _classify_tool_exception(exc)

                succeeded = bool(getattr(result, "ok", True))
                if succeeded:
                    classification = _success_classification()
                elif classification is None:
                    classification = _classify_tool_failure(result)
                duration_ms = int((time.perf_counter() - attempt_started) * 1000)
                if execution is not None:
                    attempt_state = _tool_outcome_state(result, classification)
                    await _ledger_safe(
                        "attempt_finish",
                        ledger_client.finish_attempt(
                            execution.execution_id,
                            attempt_no=attempts_done,
                            state=attempt_state,
                            duration_ms=duration_ms,
                            error_class=(
                                None
                                if attempt_state == "succeeded"
                                else _classification_value(classification)
                            ),
                        ),
                        tool=name,
                    )
                    if attempt_state != "succeeded":
                        ledger_error_code = (
                            str(getattr(result, "error_code", "") or "")[:64] or None
                        )
                        ledger_error_message = (
                            str(getattr(result, "message", "") or "")[:512] or None
                        )
                if succeeded or retry_spec is None or retry_planner is None:
                    break
                decision = retry_planner(
                    retry_spec, attempts_done, classification, gates=retry_gates
                )
                if not decision.should_retry:
                    logger.info(
                        "工具失败不重试：tool=%s attempt=%d/%d class=%s reason=%s",
                        name,
                        attempts_done,
                        max_attempts,
                        _classification_value(classification),
                        decision.reason,
                    )
                    break
                logger.info(
                    "只读工具瞬态失败，按 C3-R 重试：tool=%s attempt=%d/%d "
                    "class=%s delay_ms=%s source=%s",
                    name,
                    attempts_done,
                    max_attempts,
                    _classification_value(classification),
                    decision.delay_ms,
                    decision.delay_source,
                )
                if decision.delay_ms:
                    await asyncio.sleep(decision.delay_ms / 1000.0)
        finally:
            if context_token is not None:
                from app.jobs.context import reset_tool_call_context  # noqa: WPS433

                reset_tool_call_context(context_token)

        if execution is not None:
            final_state = _tool_outcome_state(result, classification)
            await _ledger_safe(
                "finish",
                ledger_client.finish_execution(
                    execution.execution_id,
                    state=final_state,
                    attempt_count=attempts_done,
                    error_class=(
                        None
                        if final_state == "succeeded"
                        else _classification_value(classification)
                    ),
                    error_code=None if final_state == "succeeded" else ledger_error_code,
                    error_message=(
                        None if final_state == "succeeded" else ledger_error_message
                    ),
                ),
                tool=name,
            )
            execution_finished = True
    except BaseException:
        if execution is not None and not execution_finished:
            await _ledger_abort(
                ledger_client, execution, attempts_done, tool=name,
                error_code="aborted",
            )
        if snapshot is not None:
            try:
                await asyncio.to_thread(
                    lambda: (
                        snapshot.capture_after(path_value),
                        snapshot.finish_checkpoint(status="partial"),
                    )
                )
            except Exception as exc:  # noqa: BLE001
                logger.warning("AG-4 快照失败：task_id=%s error=%s", task_id, type(exc).__name__)
        raise

    if snapshot is not None:
        try:
            await asyncio.to_thread(
                lambda: (
                    snapshot.capture_after(path_value),
                    snapshot.finish_checkpoint(),
                )
            )
        except Exception as exc:  # noqa: BLE001
            logger.warning("AG-4 快照失败：task_id=%s error=%s", task_id, type(exc).__name__)
    # H4-01：只写成功结果；失败/超大/不可拷贝一律不写（由缓存内部计数 bypass）。
    if cache is not None and cache_key is not None:
        try:
            cache.store(cache_key, result)
        except Exception as exc:  # noqa: BLE001 - 写缓存失败不影响工具结果
            logger.warning("工具结果写缓存失败（忽略）：tool=%s error=%s", name, type(exc).__name__)
    return result


async def _register_tool_permission_with_java(**payload: Any) -> None:
    """V2-A1：把审批请求注册到 Java（必须在发 WS 面板之前）。

    单独抽成模块级函数便于单测替换；生产路径走 ``JavaCallbackClient`` 的
    ``/api/v1/internal/tool-permissions``（X-Internal-Key，按 request_id 幂等）。
    失败由调用方 fail-closed，绝不把未经持久化的审批暴露成“可批准”。
    """
    from app.services.java_callback import get_java_callback_client

    await get_java_callback_client().register_tool_permission(**payload)


async def _request_tool_permission(
    *,
    state: Optional[TaskGraphState],
    task_id: Optional[int],
    tool: str,
    args: dict[str, Any],
    workspace_path: str,
    risk: Optional[str] = None,
    reason: Optional[str] = None,
    approval_task_id: Optional[int] = None,
    step_order: Optional[int] = None,
    tool_call_id: Optional[str] = None,
    reason_code: Optional[str] = None,
) -> PermissionOutcome:
    """挂起等待用户/leader 对高风险工具的决定。

    返回 ``PermissionOutcome``（``str`` 值仍是 ``allow_once`` / ``allow_task`` / ``deny``），
    deny 时 ``reason_code`` 区分 ``user`` / ``timeout`` / ``unavailable`` / ``no_context``。
    **超时按拒绝处理** —— 无人值守时默认"不做"才是安全的，
    默认放行等于护栏失效。

    WB-10 / D7（审批集中 leader）：delegate 子 run 传 ``approval_task_id=父任务 id``，
    许可面板与回执都归属父任务（leader 会话），子任务 id 不作为审批中心；
    子 run 自身无法 resolve（``resolve_tool_permission`` 只有用户回执入口）。

    V2-A1：
      - 审批绑定 ``tool + args_hash + policy_version + run_id``；参数 hash 为规范化
        JSON（键排序/UTF-8/SHA-256）；
      - **先注册 Java 再发 WS**；缺 policy_version 或注册失败 → 不弹面板，
        按 deny（``approval_unavailable``）审计收口；
      - ``_pending_permissions`` 保留已决状态（同决定幂等/异决定 conflict），
        由任务上下文释放路径统一清理。

    R-03：
      - 无任务上下文不再默认放行，一律 ``deny(no_context)``（fail-closed）；
      - ``reason_code`` 为注册时已能确定的原因（如策略触发的 ``policy``），随注册载荷
        上报 Java；Java 用 COALESCE 保留更具体原因；
      - 超时/不可用/无上下文与用户拒绝在返回值、审计事件与回灌文案上可区分。
    """
    if not task_id or state is None:
        # R-03 fail-closed：无任务上下文（单元测试/内部调用）不得默认放行高风险工具。
        logger.warning(
            "无任务上下文，审批无法发起，按安全默认拒绝：tool=%s reason=no_context", tool
        )
        return PermissionOutcome("deny", reason_code="no_context")

    # V3-P 安全点：高风险工具等待许可前重校验授权（已撤销则不再发起许可请求）。
    _assert_mandate_active(task_id)
    delegate_child = bool(state.get("delegate_child") or state.get("context_isolated"))
    if delegate_child:
        # 设计 §8.1：父 mandate 撤销 → 子 run 在安全点停止，不再向上申请豁免。
        _assert_mandate_active(int(approval_task_id) if approval_task_id else None)
    panel_task_id = int(approval_task_id or task_id)

    # V2-A1：绑定字段从执行上下文带入；缺失时 fail-closed，不伪造版本。
    policy_version = str(state.get("mandate_policy_version") or "").strip()
    run_id = str(state.get("run_id") or "")
    args_hash = _tool_args_hash(args)

    request_id = uuid.uuid4().hex[:12]
    timeout = int(getattr(settings, "tool_permission_timeout_seconds", 120) or 120)
    if reason is None:
        if _is_mcp_tool(tool):
            reason = _mcp_permission_reason(tool)
        elif tool in _KWEY_WRITE_TOOLS:
            reason = f"{tool} 将写入 Kwey 知识库（Kwey 侧可回滚），执行前需要你确认"
        else:
            reason = f"{tool} 可在本机执行任意命令，执行前需要你确认"
    if risk is None:
        risk = _tool_risk(tool)

    def _audit_payload(**extra: Any) -> dict[str, Any]:
        payload: dict[str, Any] = {
            "request_id": request_id,
            "tool": tool,
            "agent_id": int(state.get("agent_id") or 0),
            "approval_task_id": panel_task_id,
            "args_hash": args_hash,
        }
        if policy_version:
            payload["policy_version"] = policy_version
        if run_id:
            payload["run_id"] = run_id
        mode = str(state.get("permission_mode") or "")
        if mode:
            payload["mode"] = mode
        payload.update({key: value for key, value in extra.items() if value is not None})
        return payload

    async def _deny_without_panel(code: str, *, event_reason: Optional[str] = None) -> PermissionOutcome:
        """注册不可用/缺策略版本：不弹可批准面板，按 deny 审计收口。

        R-03：``code`` 是 Java reason_code 白名单值（unavailable/no_context/...），
        ``event_reason`` 保留既有事件 reason 文案（如 ``approval_unavailable``）。
        """
        reason_text = event_reason or code
        logger.error(
            "审批不可用，按拒绝处理：task_id=%s tool=%s request_id=%s reason=%s",
            task_id, tool, request_id, reason_text,
        )
        await _emit_semantic_event(
            "permission_decided",
            task_id=task_id,
            run_id=run_id,
            semantic_key=f"permission:{int(task_id)}:{request_id}:decided",
            payload=_audit_payload(decision="deny", reason=reason_text, reason_code=code),
            correlation_id=request_id,
        )
        return PermissionOutcome("deny", reason_code=code)

    if not policy_version:
        # 不使用伪造版本：缺失意味着无法证明审批绑定的是哪一版策略。
        return await _deny_without_panel("unavailable", event_reason="approval_unavailable")

    register_payload: dict[str, Any] = {
        "task_id": int(task_id),
        "approval_task_id": panel_task_id,
        "request_id": request_id,
        "user_id": int(state.get("user_id") or 0),
        "agent_id": int(state.get("agent_id") or 0),
        "run_id": run_id,
        "tool": tool,
        "risk": risk,
        "args": args,
        "args_hash": args_hash,
        "policy_version": policy_version,
        "workspace_path": workspace_path or "",
        "reason": reason,
        "expires_in": timeout,
        "step_order": step_order,
        "tool_call_id": tool_call_id,
    }
    if reason_code:
        # R-03：注册时已能确定的原因（如策略触发的 policy）随注册载荷写入 Java；
        # 不传/空 → NULL（用户拒绝/超时由 Java 自行补 user/timeout，COALESCE 不覆盖）。
        register_payload["reason_code"] = reason_code
    try:
        await _register_tool_permission_with_java(**register_payload)
    except Exception as exc:  # noqa: BLE001 - 注册失败必须 fail-closed，不弹面板
        logger.warning(
            "审批注册失败，按拒绝处理：task_id=%s tool=%s request_id=%s error=%s",
            task_id, tool, request_id, type(exc).__name__,
        )
        return await _deny_without_panel("unavailable", event_reason="approval_unavailable")

    loop = asyncio.get_running_loop()
    future: "asyncio.Future[str]" = loop.create_future()
    expires_at_iso = _iso_expires_at(timeout)
    # 回执按 leader 任务 id 归档：前端只能以父任务 id 回执（子任务 id 不弹出/不可批）。
    _pending_permissions[(panel_task_id, request_id)] = PendingToolPermission(
        future=future,
        tool=tool,
        args_hash=args_hash,
        policy_version=policy_version,
        run_id=run_id,
        expires_at=time.monotonic() + timeout,
        agent_id=int(state.get("agent_id") or 0),
    )

    try:
        # WB-3d：permission_requested 在面板发出前（只加上报，不改许可语义）。
        # WB-10：payload 只放引用/枚举（task/agent/run/request/approval/risk/mode），不存命令原文。
        await _emit_semantic_event(
            "permission_requested",
            task_id=task_id,
            run_id=run_id,
            semantic_key=f"permission:{int(task_id)}:{request_id}:requested",
            payload=_audit_payload(
                risk=risk, reason="approval_required", reason_code=reason_code
            ),
            correlation_id=request_id,
        )
        # 面板归属 leader（父任务）：子任务 id 只用于审计事件。
        panel_state = dict(state)
        panel_state["task_id"] = panel_task_id
        await _emit_tool_permission_request(
            panel_state,
            request_id=request_id,
            tool=tool,
            args=args,
            workspace_path=workspace_path,
            expires_in=timeout,
            risk=risk,
            reason=reason,
            run_id=run_id,
            args_hash=args_hash,
            policy_version=policy_version,
            step_order=step_order,
            tool_call_id=tool_call_id,
            expires_at=expires_at_iso,
        )
        logger.info(
            "等待用户许可：task_id=%s panel_task_id=%s tool=%s request_id=%s",
            task_id, panel_task_id, tool, request_id,
        )
        decision = await asyncio.wait_for(future, timeout=timeout)
    except asyncio.TimeoutError:
        entry = _pending_permissions.get((panel_task_id, request_id))
        if entry is not None:
            entry.expired = True
        logger.warning("操作许可超时，按拒绝处理：task_id=%s tool=%s", task_id, tool)
        # 超时也是「已决定」：事件写 timeout（返回值仍是 deny，语义不变）。
        await _emit_semantic_event(
            "permission_decided",
            task_id=task_id,
            run_id=run_id,
            semantic_key=f"permission:{int(task_id)}:{request_id}:decided",
            payload=_audit_payload(
                decision="timeout", reason="timeout", reason_code="timeout"
            ),
            correlation_id=request_id,
        )
        return PermissionOutcome("deny", reason_code="timeout")
    else:
        decision_reason = {
            "allow_once": "approved_once",
            "allow_task": "approved_task",
            "deny": "user_denied",
        }.get(str(decision), "user_denied")
        # R-03：只有用户拒绝才写 user；批准不写原因（与 Java 侧一致）。
        outcome_reason_code = "user" if str(decision) == "deny" else None
        await _emit_semantic_event(
            "permission_decided",
            task_id=task_id,
            run_id=run_id,
            semantic_key=f"permission:{int(task_id)}:{request_id}:decided",
            payload=_audit_payload(
                decision=decision, reason=decision_reason, reason_code=outcome_reason_code
            ),
            correlation_id=request_id,
        )
        return PermissionOutcome(str(decision), reason_code=outcome_reason_code)


def _permission_binding_mismatch(
    entry: PendingToolPermission,
    *,
    tool: Optional[str],
    args_hash: Optional[str],
    policy_version: Optional[str],
    run_id: Optional[str],
    require_all: bool,
) -> Optional[str]:
    """返回首个不一致字段名（None = 一致）。

    ``require_all=True`` 时缺失绑定字段也视为不一致（回执接口 fail-closed）；
    ``require_all=False`` 仅校验显式传入的字段（兼容旧单测/内部调用）。
    """
    if require_all:
        if not tool or not args_hash or not policy_version or not run_id:
            return "missing_binding"
    if tool is not None and tool != entry.tool:
        return "tool_mismatch"
    if args_hash is not None and args_hash != entry.args_hash:
        return "args_hash_mismatch"
    if policy_version is not None and policy_version != entry.policy_version:
        return "policy_version_mismatch"
    if run_id is not None and run_id != entry.run_id:
        return "run_id_mismatch"
    return None


def _resolve_tool_permission_impl(
    *,
    task_id: int,
    request_id: str,
    decision: str,
    tool: Optional[str],
    args_hash: Optional[str],
    policy_version: Optional[str],
    run_id: Optional[str],
    require_all: bool,
) -> tuple[PermissionResolution, Optional[PendingToolPermission], Optional[str]]:
    normalized = decision if decision in ("allow_once", "allow_task", "deny") else "deny"
    entry = _pending_permissions.get((int(task_id), request_id))
    if entry is None:
        return PermissionResolution.NOT_FOUND, None, "not_found"
    if entry.expired or time.monotonic() > entry.expires_at or entry.future.cancelled():
        entry.expired = True
        return PermissionResolution.NOT_FOUND, entry, "expired"
    mismatch = _permission_binding_mismatch(
        entry,
        tool=tool,
        args_hash=args_hash,
        policy_version=policy_version,
        run_id=run_id,
        require_all=require_all,
    )
    if mismatch is not None:
        # 篡改 tool/args_hash/policy_version/run_id：拒绝执行，且不改动已挂起请求。
        return PermissionResolution.CONFLICT, entry, mismatch
    if entry.decision is not None:
        if entry.decision == normalized:
            return PermissionResolution.IDEMPOTENT, entry, "duplicate_same_decision"
        return PermissionResolution.CONFLICT, entry, "decision_conflict"
    if entry.future.done():
        try:
            existing = str(entry.future.result())
        except Exception:  # noqa: BLE001 - 已取消/异常都视为无可复用决定
            existing = ""
        if existing == normalized:
            return PermissionResolution.IDEMPOTENT, entry, "duplicate_same_decision"
        return PermissionResolution.CONFLICT, entry, "decision_conflict"
    entry.decision = normalized
    entry.future.set_result(normalized)
    return PermissionResolution.RESOLVED, entry, None


async def _audit_permission_rejection(
    *,
    task_id: int,
    request_id: str,
    entry: PendingToolPermission,
    reason: str,
) -> None:
    """审计一次被拒绝的审批回执（绑定不符/重复异决定），不改变挂起状态。"""
    await _emit_semantic_event(
        "permission_decided",
        task_id=task_id,
        run_id=entry.run_id,
        semantic_key=f"permission:{int(task_id)}:{request_id}:rejected:{reason}",
        payload={
            "request_id": request_id,
            "tool": entry.tool,
            "agent_id": entry.agent_id,
            "args_hash": entry.args_hash,
            "policy_version": entry.policy_version,
            "run_id": entry.run_id,
            "decision": "rejected",
            "reason": reason,
        },
        correlation_id=request_id,
    )


async def resolve_tool_permission_checked(
    *,
    task_id: int,
    request_id: str,
    decision: str,
    tool: Optional[str],
    args_hash: Optional[str],
    policy_version: Optional[str],
    run_id: Optional[str],
) -> PermissionResolution:
    """V2-A1：回执校验入口（内部路由使用，绑定字段缺失/不符一律 conflict）。

    过期/不存在 → 404；绑定不符或异决定 → conflict；已决同决定 → 幂等成功。
    不重新创建 Future，不把超时请求“复活”成可批准。
    """
    status, entry, reason = _resolve_tool_permission_impl(
        task_id=task_id,
        request_id=request_id,
        decision=decision,
        tool=tool,
        args_hash=args_hash,
        policy_version=policy_version,
        run_id=run_id,
        require_all=True,
    )
    # 多实例：本实例无该任务/挂起记录时，转发给持有任务的实例处理（审批态跨进程）。
    if status == PermissionResolution.NOT_FOUND and task_id not in _running_tasks:
        forwarded = await _forward_control_command(
            "permission",
            task_id,
            {
                "request_id": request_id,
                "decision": decision,
                "tool": tool,
                "args_hash": args_hash,
                "policy_version": policy_version,
                "run_id": run_id,
            },
        )
        if forwarded is not None:
            try:
                status = PermissionResolution(str(forwarded.get("status") or ""))
            except ValueError:
                status = PermissionResolution.NOT_FOUND
    if status == PermissionResolution.CONFLICT and entry is not None and reason:
        await _audit_permission_rejection(
            task_id=task_id, request_id=request_id, entry=entry, reason=reason
        )
    return status


def resolve_tool_permission(
    *,
    task_id: int,
    request_id: str,
    decision: str,
    tool: Optional[str] = None,
    args_hash: Optional[str] = None,
    policy_version: Optional[str] = None,
    run_id: Optional[str] = None,
) -> bool:
    """把用户决定交给等待中的工具调用。

    兼容旧调用签名（只传 task/request/decision）；显式传入绑定字段时会一并复核。
    返回 True 表示已生效或重复同决定幂等成功；找不到/过期/冲突返回 False。
    """
    status, _entry, _reason = _resolve_tool_permission_impl(
        task_id=task_id,
        request_id=request_id,
        decision=decision,
        tool=tool,
        args_hash=args_hash,
        policy_version=policy_version,
        run_id=run_id,
        require_all=False,
    )
    return status in (PermissionResolution.RESOLVED, PermissionResolution.IDEMPOTENT)


async def _emit_plan_review(
    state: TaskGraphState,
    plan_steps: list[dict[str, Any]],
    *,
    plan_hash: Optional[str] = None,
    plan_version: Optional[int] = None,
    readonly: bool = False,
) -> None:
    """推送 ``plan_review`` 事件（contracts/ws/events.md §5.5）。

    R-02：事件 data 增加 ``plan_hash`` / ``plan_version``（additive）。事件里的
    steps 走 canonical 形状，保证前端展示与 hash 输入完全同源。
    ``readonly``：Plan 模式的只读计划（前端不渲染确认/修改按钮）。
    """
    from app.routers.ws import get_connection_manager

    try:
        steps = canonicalize_plan_steps(plan_steps)
    except (ValueError, TypeError):
        steps = plan_steps  # 空计划/非法计划：保留原样，由前端按旧行为处理
    event = build_plan_review(
        task_id=state["task_id"],
        agent_id=state["agent_id"],
        steps=[PlanStep(**step) if isinstance(step, dict) else step for step in steps],
        plan_hash=plan_hash,
        plan_version=plan_version,
        readonly=readonly,
    )
    await get_connection_manager().send_to_user(state["user_id"], event)


async def _emit_plan_updated(
    state: TaskGraphState,
    plan_steps: list[dict[str, Any]],
    *,
    plan_hash: Optional[str] = None,
    plan_version: Optional[int] = None,
    instruction: Optional[str] = None,
) -> None:
    """推送 ``plan_updated`` 事件（contracts/ws/events.md §5.11，R-02 新增）。

    best-effort：广播失败只 WARN —— 计划的权威副本已由 Java 落库，
    前端可通过任务详情/重连恢复，不因 WS 抖动阻塞决策链路。
    """
    from app.routers.ws import get_connection_manager

    try:
        steps = canonicalize_plan_steps(plan_steps)
    except (ValueError, TypeError):
        steps = plan_steps
    try:
        event = build_plan_updated(
            task_id=state["task_id"],
            agent_id=state["agent_id"],
            steps=[PlanStep(**step) if isinstance(step, dict) else step for step in steps],
            plan_hash=plan_hash,
            plan_version=plan_version,
            instruction=instruction,
        )
        await get_connection_manager().send_to_user(state["user_id"], event)
    except Exception:  # noqa: BLE001 - 广播失败不阻断决策/重规划
        logger.warning("plan_updated 广播失败：task_id=%s", state.get("task_id"))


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


#: ``tts_request(scene=error)`` 的文案上限：控制在「一句能听懂」的长度，前端也更好播。
TTS_ERROR_TEXT_MAX = 120


def _tts_error_text(exc: Exception) -> str:
    """把异常转成可朗读的失败原因（只取首行并截断，不暴露 traceback）。"""
    raw = str(exc).strip()
    detail = raw.splitlines()[0].strip() if raw else ""
    text = f"任务执行失败：{detail}" if detail else "任务执行失败，请稍后重试"
    return text[:TTS_ERROR_TEXT_MAX]


async def _emit_tts_request(
    state: TaskGraphState, *, text: str, scene: TtsScene
) -> None:
    """推送 ``tts_request`` 事件（contracts/ws/events.md §5.6）。

    P4.5：``session_id`` 取图状态里的真实会话 ID（不再随机 ``uuid4``），
    ``scene`` 供前端按用户设置过滤播报场景。
    """
    await _emit_tts_request_for(
        user_id=state["user_id"],
        agent_id=state["agent_id"],
        session_id=state.get("session_id") or "",
        text=text,
        scene=scene,
    )


async def _emit_tts_request_for(
    *,
    user_id: int,
    agent_id: int,
    session_id: str,
    text: str,
    scene: TtsScene,
) -> None:
    """按显式参数推送 ``tts_request``（图外的挂起/异常分支用，此时没有图状态）。"""
    from app.routers.ws import get_connection_manager

    event = build_tts_request(
        agent_id=agent_id,
        text=text,
        session_id=session_id,
        scene=scene,
    )
    await get_connection_manager().send_to_user(user_id, event)


# ---------------------------------------------------------------------------
# P5/V4 本地 Effect 队列：notify / resume 适配
# ---------------------------------------------------------------------------


async def _send_ws_event(user_id: int, event: dict[str, Any]) -> None:
    """发送一条已构造好的 WS 事件（Effect handler 与运行期共用）。"""
    from app.routers.ws import get_connection_manager

    await get_connection_manager().send_to_user(user_id, event)


async def _emit_persistent_notify(
    state: TaskGraphState,
    *,
    key_suffix: str,
    event: dict[str, Any],
    quiet: bool,
) -> None:
    """把 WS 通知/TTS 先写 effect 队列，再立即尝试进程内发送（P5/V4，M-4）。

    - 队列未初始化：保持旧行为，直接发送；
    - 入队失败：只 WARN，不阻断通知；
    - 发送失败：队列行保留（重启时 notify 一律 ``dropped``，不补发过期播报）；
    - **10 分钟同类型去重（P5/V6）**：key 追加 10 分钟时间桶，``enqueue`` 返回的
      ``generation > 1`` 说明本桶内已发过同类通知，跳过 WS 发送（只记 debug）。
      下一桶是新 key、generation=1，可再次提醒。不新增/修改 ``effects.py``。
    """
    task_id = int(state["task_id"])
    user_id = int(state["user_id"])
    bucket = int(time.time()) // NOTIFY_DEDUP_BUCKET_SECONDS
    key = f"{task_id}:{key_suffix}:{bucket}"

    from app.core.effects import get_effect_queue_if_ready

    queue = get_effect_queue_if_ready()
    generation: Optional[int] = None
    if queue is not None:
        try:
            _, generation = await queue.enqueue(
                "notify",
                key,
                {"user_id": user_id, "event": event},
                quiet=quiet,
            )
        except Exception:  # noqa: BLE001 - 入队失败不阻断通知
            logger.warning(
                "notify effect 入队失败（继续直发）：task_id=%s key=%s",
                task_id, key, exc_info=True,
            )
            queue, generation = None, None

    if generation is not None and generation > 1:
        # 本 10 分钟桶内同任务同类型已发送过：不重复打扰（行标记完成，避免 pending 噪音）
        logger.debug(
            "10 分钟桶内已发送过同类通知，跳过：task_id=%s key=%s generation=%s",
            task_id, key, generation,
        )
        try:
            await queue.complete("notify", key, generation)
        except Exception:  # noqa: BLE001 - 标记失败不影响「已去重」事实
            logger.debug("notify 去重行标记完成失败：key=%s", key, exc_info=True)
        return

    try:
        await _send_ws_event(user_id, event)
    except Exception:  # noqa: BLE001 - 发送失败保留 effect 行供排查
        logger.warning("WS 通知发送失败：task_id=%s key=%s", task_id, key, exc_info=True)
        if queue is not None and generation is not None:
            try:
                await queue.fail("notify", key, generation, error="ws_send_failed")
            except Exception:  # noqa: BLE001
                logger.debug("记录 notify 失败时出错：key=%s", key, exc_info=True)
        return

    if queue is not None and generation is not None:
        try:
            await queue.complete("notify", key, generation)
        except Exception:  # noqa: BLE001 - 完成标记失败不影响已发送事实
            logger.debug("notify effect 完成标记失败：key=%s", key, exc_info=True)

    # 落库（P4 契约 10.5 / callback /notifications）：WS 之外必须持久化，
    # 否则消息中心打开时 REST 空列表会把 WS 临时项覆盖成「暂无通知」。
    try:
        from app.services.java_callback import get_java_callback_client

        payload = _notification_callback_payload(
            event, task_id=task_id, user_id=user_id, key=key
        )
        if payload is None:
            # TTS 等非 notification 事件只走 WS：它们没有 title/content，
            # 落 notifications 会被 Java @NotBlank 拒绝并制造“通知落库失败”假告警。
            return
        await get_java_callback_client().report_notification(payload)
    except Exception as exc:  # noqa: BLE001 - 落库失败不回滚已送达的 WS 通知
        logger.warning(
            "通知落库失败（WS 已送达，消息中心可能缺失该条）：task_id=%s err=%s",
            task_id,
            type(exc).__name__,
        )


def _notification_callback_payload(
    event: Mapping[str, Any],
    *,
    task_id: int,
    user_id: int,
    key: str,
) -> Optional[dict[str, Any]]:
    """把 WS 通知信封转成 Java ``/callback/notifications`` 载荷；非通知返回 None。

    ``build_notification`` 返回 ``{type, data:{notification_type,title,content,...}}``；
    ``build_tts_request`` 的 data 没有 ``notification_type``，不能落 notifications 表。
    """
    data = event.get("data") if isinstance(event.get("data"), dict) else event
    event_type = str(data.get("notification_type") or "").strip()
    if not event_type:
        return None
    digest = hashlib.sha1(key.encode("utf-8")).hexdigest()[:16]
    return {
        # callback_dedup.request_id 为 CHAR(36)：同 10 分钟桶重放只落一行
        "request_id": f"notify:{task_id}:{digest}"[:36],
        "user_id": user_id,
        "type": event_type,
        "title": str(data.get("title") or "")[:200],
        "content": str(data.get("content") or ""),
        "agent_id": data.get("agent_id"),
        "task_id": task_id,
    }


async def handle_notify_effect(payload: dict[str, Any]) -> None:
    """Effect 队列 ``notify`` handler（仅当显式 ``replay_notify=True`` 时会被调用）。"""
    await _send_ws_event(int(payload["user_id"]), payload["event"])


def build_effect_handlers() -> dict[str, Callable[[dict[str, Any]], Awaitable[None]]]:
    """构造 Effect 队列启动重放所需的 handler 表（main.py 启动钩子使用）。

    ``resume``（H3-03）只在 ``VERBOT_EFFECT_RESUME_ENABLED=true`` 时注册：
    handler 以 ``resume_marker.graph_started_at`` 判定可否重放（已开始一律置 dead，
    不重复发卡/续跑）。关闭时不注册，保持 H3-02 直连语义且不产生 resume 行。
    """
    from app.core import resume_effect
    from app.services.java_callback import build_callback_effect_handler

    handlers: dict[str, Callable[[dict[str, Any]], Awaitable[None]]] = {
        "callback": build_callback_effect_handler(),
        "notify": handle_notify_effect,
    }
    if resume_effect.enabled():
        handlers["resume"] = resume_effect.handle_resume_effect
    return handlers


def _estimate_total_steps(command_mode: CommandMode) -> int:
    """估算总步骤数（用于 task_progress.total_steps）。"""
    return 3 if command_mode == "plan" else 2


#: 规划失败时的降级步骤描述。刻意写成"没生成出来"而不是"直接执行用户请求" ——
#: 后者看起来像一份合法计划，会把规划故障伪装成正常流程。
PLAN_FALLBACK_DESC = "（未能生成分步计划，将直接执行）"


def _build_plan_system_prompt(
    agent_config: AgentConfig,
    workspace_path: str,
    tools: list[Any],
    memory_context: str = "",
    workspace_paths: Optional[Sequence[str]] = None,
) -> str:
    """规划用系统提示词（模板与版本见 app/core/prompts/plan.py）。"""
    return render_plan_system_prompt(
        agent_config,
        workspace_path,
        tools,
        memory_context=memory_context,
        workspace_paths=workspace_paths,
    )


def _extract_plan_json(content: str) -> list[Any]:
    """从模型输出里取出步骤数组。

    <p>兼容三种常见形态：纯 JSON 数组、```json 围栏、以及 ``{"steps": [...]}`` 包装。
    解析不出来时抛 ValueError，由调用方决定重试还是降级 —— 不在解析层做静默兜底。</p>
    """
    import json
    import re

    text = content.strip()

    # 去掉 Markdown 代码围栏
    fence = re.search(r"```(?:json)?\s*(.+?)```", text, re.DOTALL)
    if fence:
        text = fence.group(1).strip()

    # 先按整体解析（可能是数组，也可能是 {"steps": [...]}）
    try:
        data = json.loads(text)
        if isinstance(data, list):
            return data
        if isinstance(data, dict):
            for key in ("steps", "plan", "plan_steps"):
                value = data.get(key)
                if isinstance(value, list):
                    return value
    except json.JSONDecodeError:
        pass

    # 退回"截取第一个数组"
    match = re.search(r"\[.*\]", text, re.DOTALL)
    if not match:
        raise ValueError("模型输出中没有 JSON 数组")
    return json.loads(match.group(0))


# ---------------------------------------------------------------------------
# R-02 计划 hash 规范化（与 Java PlanHashSupport 同口径，陷阱 13）
# ---------------------------------------------------------------------------
# 已拆到 app/core/orch_plan.py（纯标准库）；此处导入，facade 导入面不变。
from app.core.orch_plan import (
    PLAN_STEP_DESCRIPTION_MAX,
    canonicalize_plan_steps,
    compute_plan_hash,
    plan_steps_canonical_json,
)


def _normalize_plan_steps(
    raw: list[Any],
    allowed_tools: set[str],
) -> list[dict[str, Any]]:
    """把模型给的步骤规整成契约形状，并修正不合法的 tool。

    <p>模型常把 tool 写成中文名或大写；这里统一小写匹配，匹配不上就退回 none ——
    宁可少一个工具标注，也不要让前端显示一个实际不存在的工具。</p>

    R-02：description 截断到 500 字，保证后续 canonical hash 永远不会因模型超长而失败。
    """
    steps: list[dict[str, Any]] = []
    for i, item in enumerate(raw, 1):
        if not isinstance(item, dict):
            continue
        description = str(item.get("description") or "").strip()[:PLAN_STEP_DESCRIPTION_MAX]
        if not description:
            continue
        tool = str(item.get("tool") or "none").strip().lower()
        if tool and tool != "none" and tool not in allowed_tools:
            tool = "none"
        steps.append({
            "order": i,
            "description": description,
            "tool": tool or "none",
        })
    return steps


def _agent_llm_override(agent_config: AgentConfig, role: str) -> dict[str, Any]:
    """构造 ``build_chat_model`` 的 Agent 模型覆盖参数（2026-12-10 多模型切换）。

    <p>口径：</p>
    <ul>
      <li>{@code model_name} 为空 = 旧口径（全局默认模型），返回空覆盖；</li>
      <li>{@code model_base_url} 为空 = 不覆盖（llm.py 回落 API Key/全局设置）；</li>
      <li>{@code api_key}（SecretStr）解包为明文传入，仅驻留内存；</li>
      <li>vision 档：模型未声明 {@code supports_vision=True} 时整体不覆盖，
          回落全局 vision 模型（宁可看不到图，也不把图发给不支持视觉的模型）；</li>
      <li>{@code enable_thinking} 对 reasoning/chat 档透传（Agent 模型设置里显式开启时），
          None 时让 llm.py 回落全局/关闭。</li>
    </ul>
    """
    model_name = getattr(agent_config, "model_name", None)
    if not model_name:
        return {}
    if role == "vision" and not bool(getattr(agent_config, "supports_vision", False)):
        return {}
    overrides: dict[str, Any] = {"model_name": str(model_name)}
    base_url = getattr(agent_config, "model_base_url", None)
    if base_url:
        overrides["base_url"] = str(base_url)
    secret = getattr(agent_config, "api_key", None)
    if secret is not None:
        overrides["api_key"] = (
            secret.get_secret_value()
            if hasattr(secret, "get_secret_value")
            else str(secret)
        )
    if role in ("reasoning", "chat"):
        # 2026-12-11 思考档位：Agent 覆盖 > 模型档位中间值；模型声明了 thinking_mode 时
        # 由 llm.py 按厂商形态映射（enable_thinking / thinking_budget / reasoning_effort）。
        mode = str(getattr(agent_config, "model_thinking_mode", None) or "").strip().lower()
        levels = [
            item.strip().lower()
            for item in str(getattr(agent_config, "model_thinking_levels", None) or "").split(",")
            if item.strip()
        ]
        level = str(getattr(agent_config, "thinking_level", None) or "").strip().lower()
        if mode and mode != "none":
            if not level or (levels and level not in levels):
                level = levels[len(levels) // 2] if levels else "medium"
            overrides["thinking_mode"] = mode
            overrides["thinking_level"] = level
            budget_max = getattr(agent_config, "model_thinking_budget_max", None)
            if budget_max is not None and int(budget_max) > 0:
                overrides["thinking_budget_max"] = int(budget_max)
            overrides["enable_thinking"] = level != "off"
        else:
            thinking = getattr(agent_config, "enable_thinking", None)
            if thinking is not None:
                overrides["enable_thinking"] = bool(thinking)
    return overrides


async def _generate_plan_steps(
    agent_config: AgentConfig,
    input_text: str,
    workspace_path: str = "",
    task_id: Optional[int] = None,
    user_id: Optional[int] = None,
    run_id: Optional[str] = None,
    instruction: Optional[str] = None,
    memory_context: str = "",
    workspace_paths: Optional[Sequence[str]] = None,
) -> list[dict[str, Any]]:
    """用 LLM 生成执行计划步骤列表。

    <p>流程：组装提示词 → 调用 reasoning 档模型 → 解析 JSON → 规整。
    解析失败时**重试一次**（追加"只返回 JSON"的强约束）；仍失败才降级，
    且降级步骤的文案明确说明"未生成分步计划"，不伪装成正常计划。</p>

    <p>R-02：``instruction`` 是用户对上一版计划的修改意见（revise），
    只影响本轮规划提示词，不进入 hash/落库字段。</p>

    <p>K2-MEMORY：``memory_context`` 是任务开始时召回并已去重/截断的记忆段，
    作为**只读资料**拼进规划 system prompt（不参与 hash/落库）。</p>
    """
    import logging

    logger_ = logging.getLogger(__name__)

    try:
        from app.core.llm import build_chat_model
        from app.tools.registry import get_tool_registry
        from langchain_core.messages import HumanMessage, SystemMessage
    except Exception as exc:  # noqa: BLE001 - 依赖缺失时降级
        logger_.warning("规划依赖不可用，降级：%s", type(exc).__name__)
        return [{"order": 1, "description": PLAN_FALLBACK_DESC, "tool": "none"}]

    # 只把 Agent 真正绑定的、当前阶段可用的工具交给规划器
    try:
        registry = get_tool_registry()
        specs = _select_enabled_skill_specs(
            agent_config,
            registry,
            include_delegate=bool(
                getattr(settings, "ag_subagent_delegate_enabled", False)
            ),
        )
    except Exception:  # noqa: BLE001 - 工具目录异常不应阻断规划
        specs = []
    allowed_tools = {spec.code for spec in specs}

    system_prompt = _build_plan_system_prompt(
        agent_config,
        workspace_path,
        specs,
        memory_context=memory_context,
        workspace_paths=workspace_paths,
    )
    user_prompt = f"用户输入：{input_text}"
    if instruction:
        user_prompt += (
            "\n\n用户对上一版计划提出了修改意见（必须据此重新规划）：\n"
            f"{instruction}"
        )

    try:
        model = build_chat_model(
            "reasoning",
            temperature=0.2,
            **_agent_llm_override(agent_config, "reasoning"),
        )
    except Exception as exc:  # noqa: BLE001
        logger_.warning("规划模型不可用，降级：%s", type(exc).__name__)
        return [{"order": 1, "description": PLAN_FALLBACK_DESC, "tool": "none"}]

    attempts = [
        [SystemMessage(content=system_prompt), HumanMessage(content=user_prompt)],
        [
            SystemMessage(content=system_prompt),
            HumanMessage(content=user_prompt),
            HumanMessage(
                content="上一次输出不是合法 JSON。现在只输出 JSON 数组本身，"
                        "不要解释、不要 Markdown 围栏、不要前后缀文字。"
            ),
        ],
    ]

    last_error: Optional[Exception] = None
    for attempt, messages in enumerate(attempts, 1):
        try:
            plan_started = time.perf_counter()
            # 传输层网络重试：只重试连接/超时/429/5xx，不重试参数/权限错误。
            result = await ainvoke_with_retry(
                model, messages, operation_name="任务规划"
            )
            # 规划本身也是一次计费调用，同样计入用量（否则看板只看到执行、看不到计划）
            await _report_llm_usage_from_message(
                result,
                fallback_model=agent_config.model_name,
                task_id=task_id,
                agent_id=agent_config.id,
                user_id=user_id,
                duration_ms=int((time.perf_counter() - plan_started) * 1000),
                run_id=run_id,
                prefix_hash=_compute_prefix_hash(system_prompt, []),
            )
            content = result.content if hasattr(result, "content") else str(result)
            if not isinstance(content, str):
                # 部分模型把内容拆成 [{type:text,text:...}] 片段
                content = "".join(
                    part.get("text", "") if isinstance(part, dict) else str(part)
                    for part in content
                )
            raw = _extract_plan_json(content)
            steps = _normalize_plan_steps(raw, allowed_tools)
            if steps:
                logger_.info("计划生成成功：%s 步（第 %s 次尝试）", len(steps), attempt)
                return steps
            last_error = ValueError("解析出的步骤为空")
        except Exception as exc:  # noqa: BLE001 - 逐次尝试，最后一次仍失败才降级
            last_error = exc
            logger_.warning("计划生成第 %s 次尝试失败：%s", attempt, type(exc).__name__)

    logger_.warning("生成计划失败，降级为单步：%s", last_error)
    return [{"order": 1, "description": PLAN_FALLBACK_DESC, "tool": "none"}]


async def _persist_steered_messages(state: Mapping[str, Any], items: Sequence[Any]) -> None:
    """SE-7B：APPLIED 插话同步落 ``conversation_logs``（刷新后仍可回放 badge）。

    幂等：``request_id`` 由 (task_id, client_message_id) 决定，Java 侧 claim 去重。
    失败只告警：插话已进上下文，不回滚、不重复注入。
    """
    task_id = state.get("task_id")
    if not task_id:
        return
    try:
        from app.services.java_callback import get_java_callback_client

        client = get_java_callback_client()
        for item in items:
            digest = hashlib.sha1(item.client_message_id.encode("utf-8")).hexdigest()[:16]
            await client.report_conversation(
                {
                    # callback_dedup.request_id 为 CHAR(36)：确定性且不超长（同一条插话重放只落一次）
                    "request_id": f"steer:{int(task_id)}:{digest}"[:36],
                    "user_id": int(state.get("user_id") or 0),
                    "agent_id": int(state.get("agent_id") or 0),
                    "task_id": int(task_id),
                    "session_id": str(state.get("session_id") or ""),
                    "role": "user",
                    "content": item.text,
                    "metadata": {
                        "steered": True,
                        "queue_id": item.queue_id,
                        "at_step": int(item.at_step or 0),
                    },
                }
            )
    except Exception as exc:  # noqa: BLE001 - 落库失败不改「已注入」事实
        logger.warning(
            "steer APPLIED 落库失败（插话已注入，刷新后可能缺失该消息）：task_id=%s err=%s",
            task_id,
            type(exc).__name__,
        )












#: 每个工具向 LLM 暴露的必填参数（OpenAI function schema 的 required）

#: 参数类型覆盖（默认 string）；仅登记非字符串参数

#: 数组参数的 items 类型（默认 string）

#: R-11P：exec 的声明式交付物参数 —— 只用于写后校验（只读检查），不参与执行。
#: registry 的 ToolSpec 不声明它；orchestrator 负责暴露给模型、保留进 call_args，
#: 并在调用 handler 前剥离（handler 无签名变化，执行语义不变）。




#: R-08 工具结果信任级别（仅用于模型上下文的 UNTRUSTED 边界，不影响审批/执行）。

#: 联网工具 → trust=web（其余内置工具默认 workspace；MCP/delegate 为 external）。

#: 正文中伪造的边界标记/长尖括号串 → 中性化，防止工具结果提前闭合数据段。










#: 工具结果里可能带大块正文的字段：折叠时按头尾保留、中段省略（P6/C1，CLC-006）。

#: 折叠后仍原样保留的元数据：体积有界，且模型要靠它们判断要不要重取原文。

#: 滑出上下文窗口后的行首标记；同时用于识别「已滑出」的行，避免二次滑出。

#: 折叠脚注里的入账坐标（P6/A1）。滑出时要把这一段抄进占位文本，
#: 否则「已滑出」会把唯一的回溯线索一起丢掉——负债就变成永久未偿（CLC-010）。

#: 滑出/折叠的最小正文长度：短于它的既不会被折叠（阈值见 ``tool_context_max_chars``）
#: 也不会被滑出（``_evict_stale_tool_messages`` 跳过），因此也不必入账。






















async def _report_task_plan(
    *,
    task_id: int,
    plan_steps: list[dict[str, Any]],
    plan_hash: Optional[str] = None,
) -> None:
    """回调 ``PUT /callback/tasks/{id}/plan`` 落计划（best-effort）。

    R-02：请求体在 ``steps`` 之外 additive 携带 ``plan_hash``（Java 仅交叉核对，
    以落库 JSON 重算的 hash 为准）。走回调客户端已有的 ``_request``（重试/Outbox/
    死信一致），避免为单一 additive 字段改动 ``java_callback.py``（本卡白名单外）。
    """
    try:
        from app.services.java_callback import get_java_callback_client

        body: dict[str, Any] = {"steps": plan_steps}
        if plan_hash:
            body["plan_hash"] = plan_hash
        await get_java_callback_client()._request(  # noqa: SLF001 - 见 docstring 白名单说明
            "PUT",
            f"/api/v1/callback/tasks/{int(task_id)}/plan",
            json_body=body,
            op="task_plan",
            task_id=task_id,
        )
    except Exception as exc:  # noqa: BLE001 - 落库失败不阻断确认流程
        logger.warning("计划落库失败（不阻断确认流程）：task_id=%s err=%s", task_id, type(exc).__name__)


#: 计划步状态枚举（与 R-02J2 task_plan_steps.status 一致）。
PLAN_PROGRESS_STATUSES: tuple[str, ...] = ("pending", "done", "skipped", "failed", "extra")


def _init_plan_progress(plan_steps: Sequence[Any]) -> list[dict[str, Any]]:
    """按 canonical 计划初始化对账列表（全部 pending）。"""
    try:
        canonical = canonicalize_plan_steps(plan_steps)
    except (ValueError, TypeError):
        return []
    return [
        {
            "order": step["order"],
            "description": step["description"],
            "tool": step["tool"],
            "status": "pending",
            "evidence_step_order": None,
        }
        for step in canonical
    ]


def _reconcile_plan_step(
    plan_progress: list[dict[str, Any]],
    *,
    tool: str,
    ok: bool,
    evidence_step_order: Optional[int] = None,
) -> Optional[dict[str, Any]]:
    """按 tool 匹配下一个 pending 计划步 → done/failed；未匹配 → 追加 extra。

    尽力匹配（陷阱 9）：模型可能跳过/合并步骤，**不伪造状态**——匹配不上就是 extra，
    循环结束后仍 pending 的步骤由 ``_finalize_plan_progress`` 如实标记 skipped。
    """
    tool_name = (tool or "").strip() or "none"
    for step in plan_progress:
        if step.get("status") != "pending":
            continue
        if (step.get("tool") or "none") == tool_name:
            step["status"] = "done" if ok else "failed"
            step["evidence_step_order"] = evidence_step_order
            return step
    extra = {
        "order": max((int(item.get("order") or 0) for item in plan_progress), default=0) + 1,
        "description": f"计划外步骤（工具：{tool_name}）",
        "tool": tool_name,
        "status": "extra",
        "evidence_step_order": evidence_step_order,
    }
    plan_progress.append(extra)
    return extra


def _finalize_plan_progress(plan_progress: Sequence[dict[str, Any]]) -> list[dict[str, Any]]:
    """执行结束：剩余 pending → skipped（如实反映未执行，不为了 100% 对账伪造 done）。"""
    for step in plan_progress:
        if step.get("status") == "pending":
            step["status"] = "skipped"
    return list(plan_progress)


def _retry_recovered_plan_failures(
    plan_progress: Sequence[Mapping[str, Any]],
) -> list[Mapping[str, Any]]:
    """允许重试覆盖：同一工具的下一次执行 done 时，之前的 failed 计划步不再阻断完成。

    判定只看 ``evidence_step_order`` 之后、同 tool 的**下一次**执行：
      - done → 视为重试成功，从阻断列表移除；
      - failed / extra / skipped → 保留原失败。
    计划步状态本身不改写（task_plan_steps / 时间线仍保留 failed 审计记录）。
    """
    def evidence(step: Mapping[str, Any]) -> int:
        return int(step.get("evidence_step_order") or 0)

    def tool(step: Mapping[str, Any]) -> str:
        return str(step.get("tool") or "none")

    ordered = sorted(plan_progress, key=evidence)
    blockers: list[Mapping[str, Any]] = []
    for step in plan_progress:
        if step.get("status") != "failed":
            continue
        failed_order = evidence(step)
        next_same_tool = next(
            (
                row
                for row in ordered
                if evidence(row) > failed_order and tool(row) == tool(step)
            ),
            None,
        )
        if next_same_tool is not None and next_same_tool.get("status") == "done":
            continue
        blockers.append(step)
    return blockers


async def _report_plan_progress(
    task_id: Optional[int],
    run_id: Optional[str],
    plan_progress: Sequence[Mapping[str, Any]],
) -> None:
    """回调 R-02J2 ``POST /callback/tasks/{id}/plan-progress``（best-effort）。

    body 形状（契约冻结）：``{run_id, steps:[{order, description?, tool?,
    status, evidence_step_order?}]}``；按 ``(task_id, run_id, step_order)`` 幂等 upsert，
    因此每次上报整份快照即可。失败只 WARN，不阻断任务；run_id 缺失（旧任务）时
    跳过上报（不伪造 run，避免 Java 生成重复行）。
    """
    if not task_id or not plan_progress:
        return
    if not run_id:
        logger.warning(
            "plan-progress 缺少 run_id（task_id=%s）：跳过对账上报，不伪造 run", task_id
        )
        return
    steps: list[dict[str, Any]] = []
    for item in plan_progress:
        payload: dict[str, Any] = {
            "order": int(item.get("order") or 0),
            "status": str(item.get("status") or "pending"),
        }
        if item.get("description"):
            payload["description"] = str(item["description"])
        if item.get("tool"):
            payload["tool"] = str(item["tool"])
        if item.get("evidence_step_order") is not None:
            payload["evidence_step_order"] = int(item["evidence_step_order"])
        steps.append(payload)
    try:
        from app.services.java_callback import get_java_callback_client

        # R-02P：走公开方法（body 冻结为 {run_id, steps}，不注入 request_id）。
        await get_java_callback_client().report_task_plan_progress(
            int(task_id), run_id=run_id, steps=steps
        )
    except Exception as exc:  # noqa: BLE001 - 对账是 best-effort，失败不阻断任务
        logger.warning(
            "plan-progress 回调失败（不阻断任务）：task_id=%s err=%s",
            task_id,
            type(exc).__name__,
        )


async def _report_task_step(
    *,
    task_id: int,
    run_id: Optional[str] = None,
    step_order: int,
    description: str,
    status: str,
    parent_step_id: Optional[int] = None,
    step_type: Optional[str] = None,
    tool_used: str = "",
    tags: Optional[Sequence[dict[str, Any]]] = None,
    input_params: Optional[dict[str, Any]] = None,
    output_result: str = "",
    duration_ms: Optional[int] = None,
) -> None:
    """回调 Java 落 ``task_steps``（best-effort：失败仅记日志，不阻塞工具循环）。

    调用采用【关键字参数，参数名与 T7 强类型化的 ``CallbackTaskStepRequest`` 字段同名】，
    与 T7 的签名对齐约定见 P1-Wave2任务提示词.md 附录 B #2。

    P2.7：``parent_step_id`` / ``step_type`` / ``tags`` 用于思考链可视化（分层/类型/标签）。

    R-07：``run_id`` 必须原样透传（Java 按 ``(task_id, run_id, step_order)`` 隔离重试历史）；
    缺失（旧面包屑/无 run 的历史任务）只 WARN，**不伪造** run。
    """
    if not run_id:
        logger.warning(
            "task_step 缺少 run_id（task_id=%s step_order=%s）：Java 落 NULL，不伪造",
            task_id,
            step_order,
        )
    try:
        from app.services.java_callback import get_java_callback_client

        client = get_java_callback_client()
        await client.report_task_step(
            task_id,
            run_id=run_id,
            step_order=step_order,
            parent_step_id=parent_step_id,
            description=description,
            step_type=step_type,
            status=status,
            tool_used=tool_used or None,
            tags=tags,
            input_params=input_params,
            output_result=output_result or None,
            duration_ms=duration_ms,
        )
    except Exception:  # noqa: BLE001 - 步骤回调为 best-effort，失败不得中断工具循环
        logger.warning("回调 task_step 失败（task_id=%s step_order=%s）", task_id, step_order)


async def _report_tool_result(
    *,
    task_id: int,
    run_id: Optional[str],
    step_order: int,
    tool: str,
    tool_call_id: str,
    status: str,
    content: str,
    message: Optional[str],
    source_truncated: Optional[bool],
    duration_ms: Optional[int],
) -> Optional[int]:
    """把【折叠前完整正文】交 Java 入账 ``tool_result_events``（P6/A1，best-effort）。

    返回账本行 id 供折叠脚注引用；任何失败都只 WARN 并返回 ``None``——入账是回溯手段，
    不得反过来打断工具循环，也不得在没入账时把脚注写成「已入账」。

    失败不等于永久丢失：``java_callback`` 走的是先入本地 Effect 队列再发的 Outbox 路径，
    Java 恢复后仍会重放补齐。但重放成功前本条确实无副本，所以脚注按 ``None`` 如实降级。
    """
    try:
        from app.services.java_callback import get_java_callback_client

        client = get_java_callback_client()
        return await client.report_tool_result(
            task_id,
            step_order=step_order,
            tool=tool,
            tool_call_id=tool_call_id,
            status=status,
            content=content,
            message=message,
            char_count=len(content),
            source_truncated=source_truncated,
            run_id=run_id,
            duration_ms=duration_ms,
        )
    except Exception:  # noqa: BLE001 - 入账失败不得中断工具循环（折叠降级为「未入账」）
        logger.warning(
            "回调 tool_result 入账失败（本条折叠将标注未入账）：task_id=%s step_order=%s tool=%s",
            task_id,
            step_order,
            tool,
        )
        return None


#: 工具名 → 思考链步骤类型（thinking-chain-spec §12.2）。search 类工具视为「检索」，
#: 其余（读/写/执行）视为「动作」。
_STEP_TYPE_BY_TOOL: dict[str, str] = {
    "web_search": "search",
    "web_scrape": "search",
    "browser": "search",
    "file_search": "search",
    "grep": "search",
    "code_search": "search",
    "file_read": "action",
    "file_write": "action",
    "file_edit": "action",
    "apply_patch": "action",
    "shell_exec": "action",
    "ask_user": "action",
    "todo": "action",
}

#: 文件扩展名 → 标签图标编码（thinking-chain-spec §4.2）。
_TAG_ICON_BY_EXT: dict[str, str] = {
    ".ts": "ts",
    ".tsx": "ts",
    ".js": "js",
    ".jsx": "js",
    ".vue": "vue",
    ".py": "py",
    ".java": "java",
    ".go": "go",
    ".rs": "rs",
    ".md": "md",
    ".json": "json",
    ".html": "html",
    ".css": "css",
    ".sql": "sql",
    ".yaml": "yaml",
    ".yml": "yaml",
}


def _derive_step_type(tool_name: str) -> str:
    """按工具名推导步骤类型；未知工具回落到 ``action``。"""
    return _STEP_TYPE_BY_TOOL.get(tool_name, "action")


def _tag_icon_for_name(name: str) -> str:
    """按文件名后缀推导标签图标编码；未知后缀回落 ``file``。"""
    lower = name.lower()
    for ext, icon in _TAG_ICON_BY_EXT.items():
        if lower.endswith(ext):
            return icon
    return "file"


def _derive_step_tags(tool_name: str, args: Mapping[str, Any]) -> list[dict[str, Any]]:
    """按工具与入参推导步骤标签（文件/来源）；无可用信息时返回空列表。"""
    tags: list[dict[str, Any]] = []
    if tool_name in ("file_read", "file_write", "file_edit", "apply_patch", "file_search"):
        raw = args.get("path") or args.get("pattern")
        if isinstance(raw, str) and raw.strip():
            name = raw.strip().replace("\\", "/").rsplit("/", 1)[-1]
            tags.append({"icon": _tag_icon_for_name(name), "label": name})
    elif tool_name in ("grep", "code_search"):
        raw = args.get("pattern") or args.get("query") or args.get("glob")
        if isinstance(raw, str) and raw.strip():
            tags.append({"icon": "code", "label": raw.strip()[:80]})
    elif tool_name == "web_search":
        query = args.get("query")
        if isinstance(query, str) and query.strip():
            tags.append({"icon": "web", "label": query.strip()})
    elif tool_name in ("web_scrape",):
        url = args.get("url")
        if isinstance(url, str) and url.strip():
            tags.append({"icon": "web", "label": url.strip()})
    elif tool_name == "browser":
        actions = args.get("actions")
        if isinstance(actions, list):
            for action in actions:
                if isinstance(action, dict) and action.get("type") == "open":
                    url = action.get("url")
                    if isinstance(url, str) and url.strip():
                        tags.append({"icon": "web", "label": url.strip()[:200]})
    return tags


_OUTPUT_FILE_TYPES: dict[str, str] = {
    ".pdf": "pdf",
    ".doc": "word",
    ".docx": "word",
    ".xls": "excel",
    ".xlsx": "excel",
    ".txt": "txt",
    ".md": "md",
    ".csv": "csv",
    ".json": "json",
    ".png": "image",
    ".jpg": "image",
    ".jpeg": "image",
    ".gif": "image",
    ".webp": "image",
}


async def _report_output(
    *,
    user_id: int,
    agent_id: Optional[int],
    file_path: str,
    file_size: Optional[int] = None,
    task_id: Optional[int] = None,
    run_id: Optional[str] = None,
    step_order: Optional[int] = None,
    source_tool: Optional[str] = None,
) -> None:
    """回调 Java 落 ``outputs``（``file_write`` / office 写成功后；best-effort，失败仅记日志）。

    补齐 **写文件工具 → ``outputs``** 落库链路（P1落地设计 §4.3）：
    ``file_tools.file_write`` / ``office_tools.*`` 只返回落库所需信息（其 docstring 明示
    不在本层调用回调），落库由本层经 ``app/services/java_callback.py`` 的
    ``report_output`` 完成。D1-2 起透传 lineage（``run_id`` / ``step_order`` /
    ``source_tool``，均可空；不传即 NULL，不伪造）。
    """
    try:
        from pathlib import Path

        from app.schemas.callback import CallbackOutputRequest
        from app.services.java_callback import get_java_callback_client

        file_name = Path(file_path).name
        file_type = _OUTPUT_FILE_TYPES.get(Path(file_path).suffix.lower(), "txt")
        payload = CallbackOutputRequest(
            user_id=user_id,
            agent_id=int(agent_id),
            file_name=file_name,
            file_type=file_type,
            file_path=file_path,
            task_id=task_id,
            file_size=file_size,
            run_id=run_id,
            step_order=step_order,
            source_tool=source_tool,
        )
        client = get_java_callback_client()
        await client.report_output(payload)
    except Exception:  # noqa: BLE001 - 产出回调为 best-effort，失败不得中断工具循环
        logger.warning("回调 output 失败（file_path=%s）", file_path)


# ---------------------------------------------------------------------------
# plan 模式确认机制（节点函数内调用）
# ---------------------------------------------------------------------------


async def _mark_waiting_confirmation(ctx: TaskRunContext, plan_steps: list[dict[str, Any]]) -> None:
    """标记任务为等待用户确认（plan 节点结束时调用）。"""
    ctx.waiting_confirmation = True
    ctx.confirmed_plan_steps = plan_steps


# ===========================================================================
# M1-E · 管理者 Agent + 轻量调度器（多 Agent 最小闭环）
# ---------------------------------------------------------------------------
# 职责拆分（M1-E 已知陷阱②，严格边界）：
#   - 管理者（``ManagerAgent`` / ``manager_node``）：**唯一使用 LLM 的角色**，
#     只做「语义审批 / 冲突裁决 / 报告汇总」，不逐条重写消息、不做调度。
#   - 调度器（``TaskScheduler``）：**纯规则、零 LLM、零 IO**，只管
#     任务状态 / 依赖 / 排队 / 超时 / 预算。
#   - worker：既有单 Agent 图的**参数化实例**（见 ``build_worker_graph``），
#     一个子任务 = 一个 worker，子任务用 ``tasks.parent_task_id`` 关联父任务。
#
# 依据：``doc/电子规划/p2/M1_最小闭环任务书.md`` M1-E；``doc/电子规划/p2/P2落地设计.md``
#       §3.1（T21：supervisor + ≤4 worker，参数化复用，子任务落 ``parent_task_id``）。
# 上报项：子任务行由 Java 依 ``Subtask.to_descriptor()`` 落库（Python 只回调状态）；
#        Redis 镜像键 ``task:run:*`` 须 ADR §6 补录后方可启用（默认关闭）。
# ===========================================================================

#: 调度器内部任务状态（含调度专用态；回调时映射到契约 tasks.status 枚举）

#: 终止态（到达即不再被调度）

#: 失败态（依赖方据此感知阻塞）

#: 调度器状态 → 契约 ``tasks.status`` 枚举（planning/executing/waiting_input/done/error/retrying/cancelled）








# ---------------------------------------------------------------------------
# 管理者 Agent（唯一使用 LLM 的角色）
# ---------------------------------------------------------------------------




















# ---------------------------------------------------------------------------
# worker 执行（既有单 Agent 图的参数化实例）
# ---------------------------------------------------------------------------

#: worker 运行器签名：``(subtask, agent_config) -> 结构化结果``
































# ---------------------------------------------------------------------------
# WB-15：团队 runner 接线（不改变旧 supervisor / delegate 语义）
# ---------------------------------------------------------------------------








# ---- 拆分后的边界模块（facade 导入面不变） ----
from app.core.orch_nodes import (
    fetch_agent_config_node,
    MEMORY_RECALL_SECTION_TITLE,
    MEMORY_RECALL_NOTE,
    _memory_hit_content,
    _memory_hit_id,
    _memory_hit_distance,
    _memory_dedupe_key,
    _render_memory_recall_context,
    _recall_memories_for_task,
    classify_intent_node,
    plan_node,
    PLAN_DECISION_VALUES,
    PLAN_MAX_REVISIONS,
    PLAN_INSTRUCTION_MAX_CHARS,
    _safe_plan_hash,
    _plan_signature,
    _extract_plan_tools,
    await_confirmation_node,
    plan_rejected_node,
    _is_confirmation,
    SHORT_TERM_CONTEXT_MESSAGES,
    _load_short_term_context,
    _remember_turn,
    _remember_result_summary,
    _extract_long_term_memories,
    execute_node,
    pause_gate_node,
    _run_proactive_hook,
    persist_node,
    notify_node,
)
from app.core.orch_loop import (
    _maybe_compress_context,
    _effective_context_tokens,
    _maybe_enforce_context_budget,
    _call_llm_for_reply,
    _select_enabled_skill_specs,
    _message_text,
    _reasoning_text_from_ai,
    _reasoning_summary,
    _compute_prefix_hash,
    _report_llm_usage_from_message,
)
from app.core.orch_recovery import (
    _run_task_graph,
    _park_for_plan_confirmation,
    _report_task_paused,
    _handle_task_error,
    _mark_task_cancelled,
    _resume_task_graph,
    _first_interrupt_value,
    _is_clarify_interrupt,
    _is_pause_interrupt,
    resume_task_graph_for_clarify,
    schedule_clarify_resume,
    _stop_supervisor_task,
    _forward_control_command,
    handle_remote_control_command,
    notify_mandate_revoked_routed,
    request_pause_task,
    request_resume_task,
    stop_task,
    start_agent,
    stop_agent,
    _PLAN_APPROVE_TEXTS,
    _PLAN_TEXT_PUNCT_RE,
    _is_explicit_approval_text,
    _notify_plan_revise_limit,
    INPUT_RESUME_TTL_SECONDS,
    INPUT_RESUME_BACKEND_ENV,
    _INPUT_RESUME_KEY_TEMPLATE,
    _INPUT_RESUME_MEMORY,
    _input_resume_redis,
    _input_content_hash,
    _input_resume_key,
    _peek_input_resume_memory,
    _remember_input_resume_memory,
    _claim_input_resume,
    _store_input_resume_result,
    _release_input_resume,
    submit_user_input,
    _submit_user_input_unlocked,
    PLAN_DECISION_TTL_SECONDS,
    _PLAN_DECISION_MEMORY,
    _plan_decision_key,
    _decode_redis_value,
    _remember_plan_decision_memory,
    _peek_plan_decision_memory,
    _claim_plan_decision,
    _store_plan_decision_result,
    _release_plan_decision,
    submit_plan_decision,
    _CTX_BREADCRUMB_KEY,
    _CTX_BREADCRUMB_TTL,
    _remember_ctx_breadcrumb,
    _clear_ctx_breadcrumb,
    _restore_ctx_breadcrumb,
)
from app.core.orch_supervisor import (
    TaskState,
    TERMINAL_TASK_STATES,
    FAILED_TASK_STATES,
    _CONTRACT_TASK_STATUS,
    Subtask,
    SchedulerLimits,
    TaskScheduler,
    _parse_json_object,
    ManagerAgent,
    _collect_open_issues,
    _fallback_conclusions,
    _detect_conflicts,
    _fallback_summary,
    manager_node,
    WorkerRunner,
    _run_worker_subtask,
    _persist_subtask_status,
    _emit_worker_status,
    _best_effort_await,
    _finalize_supervisor_cancelled,
    _batch_timeout_seconds,
    run_supervisor_task,
    run_supervisor_request,
    _validate_delegate_child_mandate,
    _delegate_preflight_failure,
    run_delegate_child,
    _finalize_delegate_terminal,
    _run_single,
    _report_parent_status,
    register_team_supervisor,
    unregister_team_supervisor,
)

__all__ = [
    "ManagerAgent",
    "SchedulerLimits",
    "Subtask",
    "TaskGraphState",
    "TaskRunContext",
    "TaskScheduler",
    "TaskState",
    "build_task_graph",
    "build_worker_graph",
    "get_run_context",
    "list_running_tasks",
    "manager_node",
    "register_team_supervisor",
    "run_delegate_child",
    "run_supervisor_request",
    "run_supervisor_task",
    "start_agent",
    "stop_agent",
    "stop_task",
    "submit_task",
    "submit_user_input",
    "unregister_team_supervisor",
]
