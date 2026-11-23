"""本文件用途
------------
``delegate`` 工具（WB-8）：父 Agent（manager）把一个**有界子任务**派发给指定子 Agent，
同步等待子 run 结束并返回 D4 摘要/引用；父保留最终回答/汇总（manager-as-tools，D2）。

WB-11（additive）：派发参数新增 ``isolation=shared|worktree``（默认 shared）、
``write_scope``、``base_ref``。写类子 run 在独立 git worktree/branch 中执行（需
``ag_subagent_worktree_enabled=true``）；写作用域重叠默认拒绝（``workspace_conflict``）；
worktree 失败默认拒绝，**不静默降级**为共享工作区；不自动 merge。

WB-13（additive）：``budget`` 请求先按父**剩余预算**快速校验（超父剩余 →
``budget_exhausted``，不调 Java）；子预算经 Java 回显后随 ``run_delegate_child``
进入子 worker state，耗尽走既有 error 收口（不伪造 done）。未使用预算首版不回收。

依据
----
- ``doc/电子规划/ag/design/AgentRun-与子智能体.md`` §3.2/§3.3（delegate 输入/输出）、
  §4（上下文协议：只传 prompt+约束+引用，不传父历史/CoT）、§7（隔离与写冲突）、§9（结果协议）；
- ``doc/电子规划/ag/cards/WB-8-DELEGATE.md`` §1：默认 flag 关闭；开启后进入父 agent
  工具目录；调用 Java internal delegate（``X-Internal-Key``，不直写 DB）→ 用现有单子任务
  worker 执行 → 返回 D4 摘要/引用。首版**同步**；异步/控制面留 WB-9；
- ``doc/电子规划/ag/cards/WB-11-WORKTREE.md`` §1/§3（D6 已签）。

边界
----
- Python **不写** ``tasks`` 表：子任务/run/mandate 由 Java internal 端点在同一事务内创建；
- 子 run 的上下文隔离开关与执行由 ``app/core/orchestrator.py`` 统一收口
  （``run_delegate_child``），本文件只做参数校验、worktree/作用域预检、Java 调用与
  ToolResult 包装；
- 传输/协议异常**不掩盖**（``ApiError`` 上抛，走既有任务错误收口）；Java 的业务拒绝
  （``accepted=false + reason_code``）以 ``ok=False`` 的 `ToolResult` 回灌给父 Agent。
"""

from __future__ import annotations

import hashlib
import logging
import os
import time
from typing import Any, Optional

from app.core.config import settings
from app.schemas.common import ApiError
from app.tools.base import ToolResult
from app.tools.delegate_context import get_delegate_context
from app.tools.registry import ToolSpec

logger = logging.getLogger(__name__)

DELEGATE_TOOL_CODE = "delegate"


def build_delegate_tool_spec() -> ToolSpec:
    """构造 delegate 工具元数据（仅当 ``ag_subagent_delegate_enabled`` 开启时注册）。"""
    return ToolSpec(
        code=DELEGATE_TOOL_CODE,
        name="派发子任务",
        description=(
            "把一个有界子任务派发给指定 Agent（子 run）同步执行，返回摘要与引用。"
            "只传任务说明/约束/引用，不传对话历史；父保留最终回答与汇总，不做 handoff。"
            "仅父（leader）任务可调用；子任务不得再派发。"
        ),
        category="orchestration",
        phase="P1",
        parameters={
            "agent_id": "子任务执行 Agent 的 id（必填；必须属于当前用户）",
            "description": "子任务说明（必填；唯一任务入口，不传父历史/CoT）",
            "role": "角色标签（可选，如 researcher/reviewer）",
            "depends_on": "依赖的既有子任务 id 数组（可选；WB-8 同步执行仅校验）",
            "command_mode": "命令模式：仅 goal（可选，默认 goal）",
            "tool_allowlist": "工具白名单数组（可选；只能是父授权的子集，超出即拒绝）",
            "permission_mode": (
                "子 run 权限模式（可选）：read_only/workspace_write/auto/danger_full_access；"
                "只收紧，最终取 min(父, 请求)，auto 对子 run 视为 workspace_write"
            ),
            "budget": "子任务 token 预算（可选整数；不得超过父剩余预算）",
            "context_policy": "上下文策略：仅 isolated（可选，默认 isolated）",
            "constraints": "硬约束数组（可选，最多 10 条，每条 ≤500 字）",
            "references": "引用数组（可选，如 message:901 / step:42:3 / artifact:77 / path:docs/x.md）",
            "isolation": (
                "工作区隔离（可选，WB-11）：shared（默认，共享父工作区）/ worktree"
                "（独立 git worktree+branch，需 ag_subagent_worktree_enabled=true；失败即拒绝）"
            ),
            "write_scope": (
                "写作用域（可选，WB-11）：{mode: files|workspace, paths: [...]}；"
                "paths 必须相对父工作区（如 notes/a.txt）；工作区内绝对路径会自动归一为相对，"
                "越界/UNC 拒绝；与运行中的其他子 run 重叠即拒绝（workspace_conflict），"
                "只读子 run 不占作用域"
            ),
            "base_ref": "worktree 基线 revision（可选，默认 HEAD；仅 isolation=worktree）",
        },
        handler=delegate,
    )


def _failed(reason_code: str, message: str, *, data: Optional[dict[str, Any]] = None,
            elapsed_ms: int = 0) -> ToolResult:
    payload = {"accepted": False, "reason_code": reason_code, "reason": message}
    if data:
        payload.update(data)
    return ToolResult(
        tool=DELEGATE_TOOL_CODE,
        ok=False,
        data=payload,
        message=f"delegate 被拒绝：{reason_code}（{message}）",
        elapsed_ms=elapsed_ms,
    )


def _as_int(value: Any) -> Optional[int]:
    try:
        if isinstance(value, bool):
            return None
        return int(value)
    except (TypeError, ValueError):
        return None


#: 权限模式枚举（与 AG-3 ``permission_policy.Mode`` / Java 侧一致；WB-10 / D7）。
_PERMISSION_MODES = frozenset(
    {"read_only", "workspace_write", "auto", "danger_full_access"}
)


def _normalize_permission_mode(value: Any) -> Optional[str]:
    """校验并归一化请求模式：空 → None；非法 → None（调用方需区分「未传」）。"""
    if value is None:
        return None
    if not isinstance(value, str) or not value.strip():
        return None
    mode = value.strip().lower()
    return mode if mode in _PERMISSION_MODES else None


#: 工作区隔离模式（WB-11 / D6）；默认 shared，关闭 worktree 开关时请求 worktree 一律拒绝。
_ISOLATION_MODES = frozenset({"shared", "worktree"})


def _normalize_isolation(value: Any) -> Optional[str]:
    """归一 isolation：空 → ``shared``；非法 → None（调用方 fail-closed）。"""
    if value is None:
        return "shared"
    if not isinstance(value, str):
        return None
    mode = value.strip().lower()
    if not mode:
        return "shared"
    return mode if mode in _ISOLATION_MODES else None


def _relativize_write_scope_paths(raw: Any, workspace_root: Optional[str]) -> Any:
    """把**工作区内**的绝对路径 write_scope.paths 归一为相对路径。

    真 LLM 常把 ``write_scope.paths`` 写成 ``C:/ws/notes/a.txt``；WB-11 契约只接受
    相对父工作区路径。这里仅对「确实位于父工作区内」的绝对路径做字符串级归一；
    工作区外/UNC 保持原样，交给 ``WriteScope`` fail-closed 拒绝（不扩大写范围）。
    """
    if not raw or not isinstance(workspace_root, str) or not workspace_root.strip():
        return raw
    root = os.path.abspath(os.path.expanduser(workspace_root.strip()))

    def fix_one(value: Any) -> Any:
        if not isinstance(value, str):
            return value
        text = value.strip().replace("\\", "/")
        drive, _ = os.path.splitdrive(text)
        if not (drive or text.startswith(("/", "//"))):
            return value
        absolute = os.path.abspath(text)
        try:
            common = os.path.commonpath([root, absolute])
        except ValueError:
            return value
        if os.path.normcase(common) != os.path.normcase(root):
            return value
        relative = os.path.relpath(absolute, root).replace("\\", "/")
        return relative if relative not in (".", "") else value

    if isinstance(raw, dict):
        paths = raw.get("paths")
        if isinstance(paths, str):
            return {**raw, "paths": fix_one(paths)}
        if isinstance(paths, (list, tuple)):
            return {**raw, "paths": [fix_one(item) for item in paths]}
        return raw
    if isinstance(raw, (list, tuple)):
        return [fix_one(item) for item in raw]
    if isinstance(raw, str):
        return fix_one(raw)
    return raw


async def _emit_delegate_permission_audit(
    *,
    task_id: int,
    run_id: str,
    target_agent_id: int,
    reason_code: str,
    description: str,
) -> None:
    """delegate 被拒的 ``permission_*`` 审计（WB-10）：只存引用/枚举，不存命令原文。

    request_id 由「父任务/子 Agent/原因码/说明」哈希得到（重试稳定，不含原文）。
    """
    from app.core import orchestrator as orch  # noqa: WPS433 - 延迟导入避免工具环

    digest = hashlib.sha256(
        f"delegate|{task_id}|{target_agent_id}|{reason_code}|{description}".encode("utf-8")
    ).hexdigest()[:12]
    base_payload: dict[str, Any] = {
        "request_id": digest,
        "tool": DELEGATE_TOOL_CODE,
        "risk": "write",
        "agent_id": target_agent_id,
        "approval_task_id": task_id,
    }
    await orch._emit_semantic_event(
        "permission_requested",
        task_id=task_id,
        run_id=run_id,
        semantic_key=f"permission:{task_id}:{digest}:requested",
        payload={**base_payload, "reason": "delegate"},
        correlation_id=digest,
    )
    await orch._emit_semantic_event(
        "permission_decided",
        task_id=task_id,
        run_id=run_id,
        semantic_key=f"permission:{task_id}:{digest}:decided",
        payload={**base_payload, "decision": "deny", "reason": reason_code},
        correlation_id=digest,
    )


def _as_str_list(value: Any) -> Optional[list[str]]:
    if value is None:
        return None
    if isinstance(value, str):
        return [value] if value.strip() else []
    if isinstance(value, (list, tuple)):
        out = [str(item).strip() for item in value if str(item).strip()]
        return out
    return None


async def delegate(
    agent_id: Any,
    description: Any,
    role: Optional[str] = None,
    depends_on: Any = None,
    command_mode: Optional[str] = None,
    tool_allowlist: Any = None,
    budget: Any = None,
    context_policy: Optional[str] = None,
    constraints: Any = None,
    references: Any = None,
    permission_mode: Optional[str] = None,
    workspace_path: Optional[str] = None,
    isolation: Optional[str] = None,
    write_scope: Any = None,
    base_ref: Optional[str] = None,
) -> ToolResult:
    """delegate 工具执行体：校验 → Java internal 端点建子 run → 同步执行 → D4 结果。"""
    started = time.perf_counter()
    ctx = get_delegate_context()
    if ctx is None:
        return _failed("no_parent_context", "delegate 只能在父任务的工具循环中调用")

    # flag 双重防御：工具本应只在 flag 开启时注册；关闭时拒绝而不是悄悄执行。
    if not bool(getattr(settings, "ag_subagent_delegate_enabled", False)):
        return _failed("delegate_disabled", "delegate 开关未开启（ag_subagent_delegate_enabled=false）")

    # 嵌套 ≤2：当前 run 已是子任务（parent_task_id 非空 / 隔离上下文）→ 不得再派发。
    if ctx.parent_task_id is not None or bool(ctx.state.get("context_isolated")):
        return _failed("depth_limit", "嵌套深度超过上限（子任务不得再派发）")

    target_agent_id = _as_int(agent_id)
    if target_agent_id is None or target_agent_id <= 0:
        return _failed("invalid_request", "agent_id 必须是正整数")
    text = description.strip() if isinstance(description, str) else ""
    if not text:
        return _failed("invalid_request", "description 不能为空")
    if len(text) > 4000:
        return _failed("invalid_request", "description 不能超过 4000 字符")

    requested_mode = _normalize_permission_mode(permission_mode)
    if permission_mode is not None:
        if not isinstance(permission_mode, str):
            return _failed(
                "invalid_request",
                "permission_mode 非法（仅 read_only/workspace_write/auto/danger_full_access）",
            )
        # 空白串视为未指定；非空但不在枚举内 → 拒绝（fail-closed）
        if permission_mode.strip() and requested_mode is None:
            return _failed(
                "invalid_request",
                "permission_mode 非法（仅 read_only/workspace_write/auto/danger_full_access）",
            )

    # ---- WB-11（D6）：isolation / write_scope / base_ref（additive；默认 shared 零差异） ----
    isolation_mode = _normalize_isolation(isolation)
    if isolation_mode is None:
        return _failed("invalid_request", "isolation 非法（仅 shared/worktree）")

    scope = None
    if write_scope is not None:
        from app.workspace.write_scope import ScopeValidationError, WriteScope

        # 真 LLM 可能传工作区内绝对路径：先安全归一为相对；越界仍由 WriteScope 拒绝。
        write_scope = _relativize_write_scope_paths(
            write_scope, ctx.workspace_path or workspace_path
        )
        try:
            scope = WriteScope.from_raw(write_scope)
        except ScopeValidationError as exc:
            return _failed("invalid_write_scope", exc.message)

    if base_ref is not None:
        if not isinstance(base_ref, str) or not base_ref.strip():
            return _failed("invalid_request", "base_ref 必须是非空字符串")
        if isolation_mode != "worktree":
            return _failed("invalid_request", "base_ref 仅 isolation=worktree 可用")

    # 只读子 run 不占写作用域（§7.4）；worktree 只用于写类子 run，只读一律共享。
    from app.safety.permission_policy import PolicyError, min_mode

    try:
        effective_requested_mode = min_mode(
            getattr(settings, "ag_permission_mode", "workspace_write"), requested_mode
        ).value
    except PolicyError:
        return _failed("invalid_request", "权限模式配置非法（ag_permission_mode）")
    readonly_child = effective_requested_mode == "read_only"

    worktree_manager = None
    if isolation_mode == "worktree":
        if not bool(getattr(settings, "ag_subagent_worktree_enabled", False)):
            return _failed(
                "worktree_disabled",
                "worktree 隔离开关未开启（ag_subagent_worktree_enabled=false），拒绝派发",
            )
        if readonly_child:
            return _failed(
                "invalid_request",
                "只读子 run 不使用 worktree（应共享父工作区只读），拒绝派发",
            )
        from app.workspace.worktrees import WorktreeError, WorktreeManager

        root_setting = str(getattr(settings, "ag_worktree_root", "") or "").strip() or None
        try:
            worktree_manager = WorktreeManager(
                ctx.workspace_path or workspace_path or "", root=root_setting
            )
            # 预检：父工作区是 git 仓库根 + 根路径安全 + base_ref 可解析（不创建任何目录）。
            worktree_manager.check_ready(base_ref)
        except WorktreeError as exc:
            return _failed(exc.reason_code, exc.message)

    if scope is not None and not readonly_child:
        # 建子 run 前先快速拒绝重叠作用域（避免 Java 落一个注定 blocked 的子任务）。
        from app.workspace.write_scope import get_unique_writer

        conflicts = get_unique_writer().peek(scope)
        if conflicts:
            return _failed(
                "workspace_conflict",
                "写作用域与运行中的子 run 重叠（默认拒绝，不排队/不自动合并）",
                data={"conflicts": conflicts},
            )

    # ---- WB-13：子预算 ≤ 父剩余预算（请求侧快速拒绝；Java 事务侧再做权威校验）----
    # 父剩余 = 父 token_budget − 本 run 已用 token。``_delegate_budget_*`` 由编排器在
    # 工具调用点用「实时预算对象」注入（state 里的 tokens_used 只在 execute 收尾时更新）；
    # 无实时值时回退 state 快照，二者都没有则不在此处限制（Java 以 tasks.token_budget 为准）。
    budget_value = _as_int(budget) if budget is not None else None
    if budget is not None and budget_value is None:
        return _failed("invalid_request", "budget 必须是整数")
    if budget_value is not None and budget_value <= 0:
        return _failed("invalid_request", "budget 必须为正整数")
    parent_limit = _as_int(ctx.state.get("_delegate_budget_limit"))
    if parent_limit is None:
        parent_limit = _as_int(ctx.state.get("token_budget"))
    parent_used = _as_int(ctx.state.get("_delegate_budget_used"))
    if parent_used is None:
        parent_used = _as_int(ctx.state.get("tokens_used")) or 0
    if parent_limit is not None and parent_limit > 0:
        remaining = max(0, parent_limit - max(0, parent_used))
        if remaining <= 0:
            return _failed(
                "budget_exhausted",
                f"父任务剩余预算不足（已用 {parent_used} / 上限 {parent_limit}）",
            )
        if budget_value is not None and budget_value > remaining:
            return _failed(
                "budget_exhausted",
                f"子预算 {budget_value} 超过父剩余预算 {remaining}（上限 {parent_limit}）",
            )
    depends = _as_int_list(depends_on)
    if depends is None:
        return _failed("invalid_request", "depends_on 必须是整数数组")
    allowlist = _as_str_list(tool_allowlist)
    if tool_allowlist is not None and allowlist is None:
        return _failed("invalid_request", "tool_allowlist 必须是字符串数组")
    constraints_list = _as_str_list(constraints)
    if constraints is not None and constraints_list is None:
        return _failed("invalid_request", "constraints 必须是字符串数组")
    references_list = _as_str_list(references)
    if references is not None and references_list is None:
        return _failed("invalid_request", "references 必须是字符串数组")

    payload: dict[str, Any] = {
        "agent_id": target_agent_id,
        "description": text,
        "command_mode": (command_mode or "goal"),
        "context_policy": (context_policy or "isolated"),
    }
    if role:
        payload["role"] = str(role)[:64]
    if depends:
        payload["depends_on"] = depends
    if allowlist:
        payload["tool_allowlist"] = allowlist
    if requested_mode:
        # Java 侧再次校验并归一（auto→workspace_write）；无法解析的枚举在本工具已拒绝。
        payload["permission_mode"] = requested_mode
    if budget_value is not None:
        payload["budget"] = budget_value
    if constraints_list:
        payload["constraints"] = constraints_list
    if references_list:
        payload["references"] = references_list
    # WB-11：仅在非默认时追加，shared 且未声明作用域时请求体与 WB-8 完全一致。
    if isolation_mode != "shared":
        payload["isolation"] = isolation_mode
    if scope is not None:
        payload["write_scope"] = scope.to_dict()
    if base_ref is not None:
        payload["base_ref"] = str(base_ref).strip()

    from app.services.java_callback import get_java_callback_client

    # 传输异常不吞：ApiError 上抛，由 _run_task_graph 统一收口为任务 error。
    data = await get_java_callback_client().delegate_subtask(ctx.task_id, payload)
    if not bool(data.get("accepted")):
        reason_code = str(data.get("reason_code") or "rejected")
        reason = str(data.get("reason") or "delegate 被拒绝")
        elapsed = int((time.perf_counter() - started) * 1000)
        logger.warning(
            "delegate 拒绝：parent_task_id=%s agent_id=%s reason=%s",
            ctx.task_id, target_agent_id, reason_code,
        )
        # WB-10 / D7：越权/拒绝落 permission_* 审计（只放引用/枚举，不存命令原文）。
        await _emit_delegate_permission_audit(
            task_id=int(ctx.task_id),
            run_id=str(ctx.state.get("run_id") or ""),
            target_agent_id=target_agent_id,
            reason_code=reason_code,
            description=text,
        )
        result = _failed(reason_code, reason, data=data, elapsed_ms=elapsed)
        result.message = f"delegate 被拒绝：{reason_code}（{reason}）"
        return result

    child_task_id = _as_int(data.get("task_id"))
    agent_run_id = data.get("agent_run_id")
    if child_task_id is None or not isinstance(agent_run_id, str) or not agent_run_id:
        raise ApiError(50001, "服务器内部错误", http_status=502)

    # WB-13：子预算以 Java 回显为准（未传 budget 时 Java 会按父剩余预算封顶下发）；
    # 兼容旧响应/测试替身未回显 budget 的情况，回退到请求值。
    child_budget = _as_int(data.get("budget"))
    if child_budget is None:
        child_budget = budget_value

    from app.core import orchestrator as orch

    # 同步执行一个子 run：现有单子任务 worker/scheduler；D3 隔离；D4 摘要/引用。
    # WB-11：worktree/作用域只在本工具**预检**，实际创建/占用/释放在 run_delegate_child
    # 内收口（异常/取消都能幂等释放；worktree 失败按 error 结果拒绝，不静默降级）。
    child_kwargs: dict[str, Any] = {
        "agent_run_id": agent_run_id,
        "task_id": child_task_id,
        "parent_task_id": ctx.task_id,
        "agent_id": target_agent_id,
        "role": (str(role)[:64] if role else ""),
        "prompt": str(data.get("input_text") or text),
        "agent_config_payload": data.get("agent_config"),
        "workspace_path": str(data.get("workspace_path") or workspace_path or ctx.workspace_path or ""),
        "user_id": ctx.user_id,
        "tool_allowlist": data.get("effective_tools"),
        "context_isolated": bool(getattr(settings, "ag_subagent_context_isolation", True)),
        # WB-10 / D7：子 Mandate 执行前复核 + 生效模式 min + leader 审批归属/headless 判定。
        "mandate": data.get("mandate"),
        "permission_mode": data.get("permission_mode") or requested_mode,
        "interactive": bool(ctx.state.get("interactive", True)),
        # WB-13：子 run 预算（None = 不限制；来自 Java 回显/请求值）
        "token_budget": child_budget,
    }
    if isolation_mode != "shared":
        child_kwargs["isolation"] = isolation_mode
        child_kwargs["worktree_root"] = str(worktree_manager.root) if worktree_manager else None
        if base_ref is not None:
            child_kwargs["base_ref"] = str(base_ref).strip()
    if scope is not None:
        child_kwargs["write_scope"] = scope.to_dict()
    result = await orch.run_delegate_child(**child_kwargs)
    elapsed = int((time.perf_counter() - started) * 1000)
    status = str(result.get("status") or "error")
    summary = str(result.get("summary") or "")
    ok = status == "done"
    message = (
        f"子任务 {status}（agent_run_id={agent_run_id}）：{summary[:300]}"
        if summary
        else f"子任务 {status}（agent_run_id={agent_run_id}）"
    )
    worktree_ref = result.get("worktree")
    if isinstance(worktree_ref, dict) and worktree_ref.get("branch"):
        message += f"；worktree={worktree_ref.get('branch')}（未自动合并）"
    return ToolResult(
        tool=DELEGATE_TOOL_CODE,
        ok=ok,
        data=result,
        message=message,
        elapsed_ms=elapsed,
    )


def _as_int_list(value: Any) -> Optional[list[int]]:
    if value is None:
        return []
    if isinstance(value, (list, tuple)):
        out: list[int] = []
        for item in value:
            parsed = _as_int(item)
            if parsed is None:
                return None
            out.append(parsed)
        return out
    parsed = _as_int(value)
    return None if parsed is None else [parsed]


__all__ = ["DELEGATE_TOOL_CODE", "build_delegate_tool_spec", "delegate"]