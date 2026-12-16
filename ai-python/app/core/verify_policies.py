"""本文件用途：写后校验策略表 + 探针编排（写/外部工具覆盖与默认不完成）。

覆盖
----
- ``file_write``：本机只读回读（存在/大小；mode=w 内容哈希；mode=a 仅大小）；
- ``office_docx_write`` / ``office_xlsx_write``：python-docx/openpyxl **重新打开**校验
  （存在/可解析/段落或表数/表头），失败 failed、解析异常 unverified（R-11）；
- ``kwey_write/create/append``：经 ``kwey.read`` 只读回读（内容包含/一致）；
- ``daymind_create/update/delete_task``、``create/check_habit``：经 DayMind GET 只读回查；
- ``code_exec/shell_exec``：**模型声明 expected_path 时**只读检查该交付物（存在/大小/
  短哈希）；未声明时用产出目录前后快照区分「只读执行」与「未知写操作」：
  目录无变化 → ``skipped``，有变化/快照不可用 → ``unverified``（不自动完成）；
- 读类工具：``None``（跳过校验，调用方不改变行为）。

边界
----
- 未注册的写/外部工具由 ``TOOL_MODES`` 兜底为 unverified，不允许静默当成功；
  启动时打印一次覆盖缺口告警（写工具注册完整性自检）；exec 另有产出目录快照兜底；
- 探针只读、超时 ≤2s；异常/超时 → unverified；
- 证据只放短字段，不放正文/密钥；
- 本模块不依赖 orchestrator；单测 monkeypatch ``verify_probes``/工具客户端注入 fake。
"""

from __future__ import annotations

import logging
from typing import Any, Callable, Mapping, Optional

from app.core.verify import (
    ToolOutcome,
    VerificationResult,
    VerificationSpec,
    verify_side_effect,
    verify_side_effect_async,
)
from app.core import verify_probes

logger = logging.getLogger(__name__)

# ---------------------------------------------------------------------------
# 策略表
# ---------------------------------------------------------------------------

FILE_WRITE_SPEC = VerificationSpec(
    tool="file_write",
    mode="write",
    probe_label="file_read_back",
    note="写后只读回读：路径存在、大小一致、mode=w 时内容哈希一致",
)
FILE_EDIT_SPEC = VerificationSpec(
    tool="file_edit",
    mode="write",
    probe_label="file_sha256_read_back",
    note="写后只读回读：路径存在、大小一致、sha256 与工具回报一致",
)
APPLY_PATCH_SPEC = VerificationSpec(
    tool="apply_patch",
    mode="write",
    probe_label="file_sha256_read_back",
    note="补丁写后只读回读：路径存在、大小一致、sha256 与工具回报一致",
)
OFFICE_DOCX_WRITE_SPEC = VerificationSpec(
    tool="office_docx_write",
    mode="write",
    probe_label="office_docx_reopen",
    note="写后重新打开 .docx：存在/可解析/段落数/表数/表头",
)
OFFICE_XLSX_WRITE_SPEC = VerificationSpec(
    tool="office_xlsx_write",
    mode="write",
    probe_label="office_xlsx_reopen",
    note="写后重新打开 .xlsx：存在/可解析/工作表数/表头",
)
EXEC_DELIVERABLE_SPECS: dict[str, VerificationSpec] = {
    tool: VerificationSpec(
        tool=tool,
        mode="external",
        probe_label="deliverable_path",
        note="声明式交付物：只读检查 expected_path（存在/大小/短哈希），不执行命令",
    )
    for tool in ("code_exec", "shell_exec")
}
KWEY_WRITE_SPEC = VerificationSpec(
    tool="kwey_write", mode="external", probe_label="kwey_read"
)
KWEY_CREATE_SPEC = VerificationSpec(
    tool="kwey_create", mode="external", probe_label="kwey_read"
)
KWEY_APPEND_SPEC = VerificationSpec(
    tool="kwey_append", mode="external", probe_label="kwey_read"
)
DAYMIND_CREATE_TASK_SPEC = VerificationSpec(
    tool="daymind_create_task", mode="external", probe_label="daymind_get_tasks"
)
DAYMIND_UPDATE_TASK_SPEC = VerificationSpec(
    tool="daymind_update_task", mode="external", probe_label="daymind_get_tasks"
)
DAYMIND_DELETE_TASK_SPEC = VerificationSpec(
    tool="daymind_delete_task", mode="external", probe_label="daymind_get_tasks"
)
DAYMIND_CREATE_HABIT_SPEC = VerificationSpec(
    tool="daymind_create_habit", mode="external", probe_label="daymind_get_habits"
)
DAYMIND_CHECK_HABIT_SPEC = VerificationSpec(
    tool="daymind_check_habit", mode="external", probe_label="daymind_get_habits"
)

POLICIES: dict[str, VerificationSpec] = {
    spec.tool: spec
    for spec in (
        FILE_WRITE_SPEC,
        FILE_EDIT_SPEC,
        APPLY_PATCH_SPEC,
        OFFICE_DOCX_WRITE_SPEC,
        OFFICE_XLSX_WRITE_SPEC,
        KWEY_WRITE_SPEC,
        KWEY_CREATE_SPEC,
        KWEY_APPEND_SPEC,
        DAYMIND_CREATE_TASK_SPEC,
        DAYMIND_UPDATE_TASK_SPEC,
        DAYMIND_DELETE_TASK_SPEC,
        DAYMIND_CREATE_HABIT_SPEC,
        DAYMIND_CHECK_HABIT_SPEC,
    )
}

#: 工具分类（与 registry 内置工具一一对应）：read_only 跳过；write/external 必须有探针
TOOL_MODES: dict[str, str] = {
    # 读类
    "file_search": "read_only",
    "file_read": "read_only",
    "grep": "read_only",
    "code_search": "read_only",
    "ask_user": "read_only",
    "todo": "read_only",
    "system_monitor": "read_only",
    "web_search": "read_only",
    "web_scrape": "read_only",
    "browser": "read_only",
    "kwey_search": "read_only",
    "kwey_read": "read_only",
    "daymind_query_schedule": "read_only",
    "daymind_due_reminders": "read_only",
    "office_read": "read_only",
    # 写/外部
    "file_write": "write",
    "file_edit": "write",
    "apply_patch": "write",
    "office_docx_write": "write",
    "office_xlsx_write": "write",
    "kwey_write": "external",
    "kwey_create": "external",
    "kwey_append": "external",
    "code_exec": "external",
    "shell_exec": "external",
    "daymind_create_task": "external",
    "daymind_update_task": "external",
    "daymind_delete_task": "external",
    "daymind_create_habit": "external",
    "daymind_check_habit": "external",
}

_MISSING_POLICIES = sorted(
    tool for tool, mode in TOOL_MODES.items() if mode != "read_only" and tool not in POLICIES
)
if _MISSING_POLICIES:
    # 写工具注册完整性自检：缺口显式告警（未声明交付物时默认 unverified，不静默当成功）
    logger.warning(
        "写后校验策略缺口：以下写/外部工具未注册固定只读探针；未声明交付物时按产出目录快照判定：%s",
        _MISSING_POLICIES,
    )


def missing_policies() -> list[str]:
    """返回未注册固定探针的写/外部工具（exec 两枚；未声明时按产出目录快照判定）。"""
    return list(_MISSING_POLICIES)


def verification_for_blocked_tool(tool: str, reason: str) -> Optional[VerificationResult]:
    """被拒绝/跳过的工具调用：写/外部 → blocked（不阻断完成）；读类 → None。

    2026-12-16（P1-4）：原先记 ``failed``，导致「用户点一次拒绝」直接把整个任务置 error。
    语义拆分后：``blocked`` = 副作用确定未发生（用户拒绝 / 审批超时 / 策略拒绝 / 面板关闭），
    任务可以正常收尾；``failed`` 只保留给「工具真的执行了但失败」。
    """
    if TOOL_MODES.get(tool) in ("write", "external"):
        return VerificationResult(tool, "blocked", reason)
    return None


# ---------------------------------------------------------------------------
# 工具结果 → 探针
# ---------------------------------------------------------------------------


def _data_map(data: Any) -> Mapping[str, Any]:
    return data if isinstance(data, Mapping) else {}


def _attach_failure_path(
    result: Optional[VerificationResult],
    call_args: Mapping[str, Any],
    data: Any,
) -> Optional[VerificationResult]:
    """工具自报失败时补充目标路径证据。

    用途：完成闸允许「同一路径被后续成功写工具修复」覆盖旧失败（如 apply_patch
    失败后改用 file_edit 修复同一文件）；没有路径证据时保守不覆盖。
    """
    if result is None or result.status != "failed":
        return result
    if not str(result.reason or "").startswith("工具自报失败"):
        return result
    payload = _data_map(data)
    path = payload.get("path") or call_args.get("path")
    if not isinstance(path, str) or not path.strip():
        return result
    evidence = dict(result.evidence or {})
    evidence.setdefault("path", path.strip())
    return VerificationResult(result.tool, result.status, result.reason, evidence)


def _unregistered_write(tool: str) -> VerificationResult:
    return VerificationResult(
        tool,
        "unverified",
        "写/外部工具未注册只读探针（默认不判完成）",
    )


def _file_write_probe(data: Any, call_args: Mapping[str, Any]) -> Optional[Callable[[], Any]]:
    payload = _data_map(data)
    path_value = payload.get("path")
    if not isinstance(path_value, str) or not path_value.strip():
        return None
    size = payload.get("size")
    expected_size = size if isinstance(size, int) and size >= 0 else None
    content = str(call_args.get("content") or "")
    mode = str(call_args.get("mode") or "w")
    return lambda: verify_probes.probe_file_write(path_value, content, mode, expected_size)


def _kwey_probe(tool: str, data: Any, call_args: Mapping[str, Any]) -> Callable[[], Any]:
    payload = _data_map(data)
    path = str(call_args.get("path") or payload.get("path") or "")
    if tool == "kwey_append":
        expected = str(call_args.get("text") or "")
        mode = "append"
    elif tool == "kwey_create":
        expected = str(call_args.get("content") or "")
        mode = "create"
    else:
        expected = str(call_args.get("content") or "")
        mode = "write"
    return lambda: verify_probes.probe_kwey_note(path, expected, mode=mode)


def _daymind_probe(tool: str, data: Any, call_args: Mapping[str, Any]) -> Optional[Callable[[], Any]]:
    payload = _data_map(data)
    if tool == "daymind_create_task":
        tasks = payload.get("tasks") if isinstance(payload.get("tasks"), list) else []
        ids = [task.get("id") for task in tasks if isinstance(task, Mapping) and task.get("id") is not None]
        if not ids:
            return None
        return lambda: verify_probes.probe_daymind_tasks_created(ids)
    if tool == "daymind_update_task":
        task_obj = payload.get("task") if isinstance(payload.get("task"), Mapping) else {}
        task_id = str(task_obj.get("id") or call_args.get("task_id") or "")
        if not task_id:
            return None
        expected: dict[str, Any] = {}
        if call_args.get("title") is not None:
            expected["title"] = call_args.get("title")
        if call_args.get("date") is not None:
            expected["date"] = call_args.get("date")
        if call_args.get("time_key") is not None:
            expected["time"] = call_args.get("time_key")
        if call_args.get("completed") is not None:
            expected["completed"] = bool(call_args.get("completed"))
        return lambda: verify_probes.probe_daymind_task_fields(task_id, expected)
    if tool == "daymind_delete_task":
        task_id = str(payload.get("id") or call_args.get("task_id") or "")
        if not task_id:
            return None
        return lambda: verify_probes.probe_daymind_task_deleted(task_id)
    if tool == "daymind_create_habit":
        habit_id = payload.get("id")
        name = str(payload.get("name") or call_args.get("name") or "")
        return lambda: verify_probes.probe_daymind_habit_created(habit_id, name)
    if tool == "daymind_check_habit":
        habit = str(payload.get("habit") or call_args.get("habit") or "")
        date = str(payload.get("date") or call_args.get("date") or "")
        checked = bool(payload.get("checked"))
        if not habit or not date:
            return None
        return lambda: verify_probes.probe_daymind_habit_checked(habit, date, checked)
    return None


def _office_probe(
    tool: str, data: Any, call_args: Mapping[str, Any]
) -> Optional[Callable[[], Any]]:
    payload = _data_map(data)
    path_value = payload.get("path") or call_args.get("path")
    if not isinstance(path_value, str) or not path_value.strip():
        return None
    if tool == "office_docx_write":
        blocks = call_args.get("blocks")
        return lambda: verify_probes.probe_office_docx(
            path_value, expected=payload, blocks=blocks
        )
    sheets = call_args.get("sheets")
    return lambda: verify_probes.probe_office_xlsx(
        path_value, expected=payload, sheets=sheets
    )


def _build_probe(tool: str, data: Any, call_args: Mapping[str, Any]) -> Optional[Callable[[], Any]]:
    if tool == "file_write":
        return _file_write_probe(data, call_args)
    if tool in ("file_edit", "apply_patch"):
        payload = _data_map(data)
        path_value = payload.get("path")
        sha256 = payload.get("sha256")
        size = payload.get("size")
        if not isinstance(path_value, str) or not isinstance(sha256, str):
            return None
        expected_size = size if isinstance(size, int) and size >= 0 else None
        return lambda: verify_probes.probe_file_sha256(
            path_value, sha256, expected_size=expected_size
        )
    if tool in ("office_docx_write", "office_xlsx_write"):
        return _office_probe(tool, data, call_args)
    if tool in ("kwey_write", "kwey_create", "kwey_append"):
        return _kwey_probe(tool, data, call_args)
    if tool.startswith("daymind_"):
        return _daymind_probe(tool, data, call_args)
    return None


def _expected_path_declared(
    data: Any, call_args: Mapping[str, Any]
) -> tuple[bool, Any]:
    """exec 的声明式交付物：返回 (是否声明, 原始值)。"""
    payload = _data_map(data)
    if "expected_path" in call_args:
        value = call_args.get("expected_path")
        return value not in (None, ""), value
    if "expected_path" in payload:
        value = payload.get("expected_path")
        return value not in (None, ""), value
    return False, None


def _exec_without_expected_path(
    tool: str,
    exit_code: Any,
    output_changed: Any,
) -> VerificationResult:
    """未声明 expected_path：用产出目录快照区分只读执行与未知写操作。"""
    if output_changed is False:
        return VerificationResult(
            tool,
            "skipped",
            "exec 只读执行：产出目录无变化，不要求 expected_path",
            {"exit_code": exit_code, "output_changed": False}
            if isinstance(exit_code, int) and not isinstance(exit_code, bool)
            else {"output_changed": False},
        )
    if output_changed is True:
        return VerificationResult(
            tool,
            "unverified",
            "exec 修改了产出目录但未声明 expected_path：无法确认交付物（默认不判完成）",
            {"output_changed": True},
        )
    evidence = (
        {"exit_code": exit_code}
        if isinstance(exit_code, int) and not isinstance(exit_code, bool)
        else None
    )
    return VerificationResult(
        tool,
        "unverified",
        "exec 未声明 expected_path：无可复核的只读探针（默认不判完成）",
        evidence,
    )


def _verify_exec_result(
    tool: str,
    ok: bool,
    message: str,
    data: Any,
    call_args: Mapping[str, Any],
    workspace_path: Optional[str],
) -> VerificationResult:
    """exec：声明 expected_path 时回读交付物；未声明时按产出目录是否变化判定。"""
    spec = EXEC_DELIVERABLE_SPECS[tool]
    outcome = ToolOutcome(ok=ok, error=None if ok else (message or None), data=data)
    payload = _data_map(data)
    exit_code = payload.get("exit_code")
    if not ok:
        return verify_side_effect(spec, outcome, probe=None)
    declared, expected_path = _expected_path_declared(data, call_args)
    if not declared:
        return _exec_without_expected_path(tool, exit_code, payload.get("output_changed"))
    if not isinstance(expected_path, str) or not expected_path.strip():
        return VerificationResult(
            tool,
            "failed",
            "expected_path 声明非法（必须是非空字符串）",
            {"declared": False},
        )
    probe = lambda: verify_probes.probe_exec_deliverable(  # noqa: E731
        expected_path, workspace_path=workspace_path, exit_code=exit_code
    )
    return verify_side_effect(spec, outcome, probe)


async def _verify_exec_result_async(
    tool: str,
    ok: bool,
    message: str,
    data: Any,
    call_args: Mapping[str, Any],
    workspace_path: Optional[str],
) -> VerificationResult:
    spec = EXEC_DELIVERABLE_SPECS[tool]
    outcome = ToolOutcome(ok=ok, error=None if ok else (message or None), data=data)
    payload = _data_map(data)
    exit_code = payload.get("exit_code")
    if not ok:
        return await verify_side_effect_async(spec, outcome, probe=None)
    declared, expected_path = _expected_path_declared(data, call_args)
    if not declared:
        return _exec_without_expected_path(tool, exit_code, payload.get("output_changed"))
    if not isinstance(expected_path, str) or not expected_path.strip():
        return VerificationResult(
            tool,
            "failed",
            "expected_path 声明非法（必须是非空字符串）",
            {"declared": False},
        )
    probe = lambda: verify_probes.probe_exec_deliverable(  # noqa: E731
        expected_path, workspace_path=workspace_path, exit_code=exit_code
    )
    return await verify_side_effect_async(spec, outcome, probe)


# ---------------------------------------------------------------------------
# 对外校验入口
# ---------------------------------------------------------------------------


def verify_tool_result(
    tool: str,
    ok: bool,
    message: str,
    data: Any,
    call_args: Mapping[str, Any],
    *,
    workspace_path: Optional[str] = None,
) -> Optional[VerificationResult]:
    """同步入口：file_write / office_docx_write / office_xlsx_write 的探针是同步的。

    exec 仅在声明 expected_path 时做同步只读交付物检查；其余注册工具请用 async 入口。
    未注册的写/外部工具 → unverified；读类/未知工具 → None（行为不变）。
    """
    spec = POLICIES.get(tool)
    if spec is None:
        if tool in EXEC_DELIVERABLE_SPECS:
            return _verify_exec_result(tool, ok, message, data, call_args, workspace_path)
        if TOOL_MODES.get(tool) in ("write", "external"):
            return _unregistered_write(tool)
        return None

    if tool not in ("file_write", "file_edit", "apply_patch", "office_docx_write", "office_xlsx_write"):
        return VerificationResult(tool, "unverified", "该工具的探针为异步，请使用 verify_tool_result_async")

    outcome = ToolOutcome(ok=ok, error=None if ok else (message or None), data=data)
    if not ok:
        return _attach_failure_path(
            verify_side_effect(spec, outcome, probe=None), call_args, data
        )
    probe = _build_probe(tool, data, call_args)
    if probe is None:
        return VerificationResult(
            tool, "unverified", f"{spec.probe_label} 缺少回读所需字段，无法确认副作用"
        )
    return verify_side_effect(spec, outcome, probe)


async def verify_tool_result_async(
    tool: str,
    ok: bool,
    message: str,
    data: Any,
    call_args: Mapping[str, Any],
    *,
    workspace_path: Optional[str] = None,
) -> Optional[VerificationResult]:
    """异步入口（orchestrator 使用）：支持本机文件/Office/HTTP 只读探针。

    exec 未声明 expected_path：产出目录无变化 → skipped；有变化/未知 → unverified。
    声明后只读检查交付物（不执行命令）。
    ``workspace_path`` 供 exec 声明路径收窄到工作区（缺省时退回默认白名单根）。
    """
    spec = POLICIES.get(tool)
    if spec is None:
        if tool in EXEC_DELIVERABLE_SPECS:
            return await _verify_exec_result_async(
                tool, ok, message, data, call_args, workspace_path
            )
        if TOOL_MODES.get(tool) in ("write", "external"):
            return _unregistered_write(tool)
        return None

    outcome = ToolOutcome(ok=ok, error=None if ok else (message or None), data=data)
    if not ok:
        return _attach_failure_path(
            await verify_side_effect_async(spec, outcome, probe=None), call_args, data
        )

    probe = _build_probe(tool, data, call_args)
    if probe is None:
        return VerificationResult(
            tool, "unverified", f"{spec.probe_label} 缺少回读所需字段，无法确认副作用"
        )
    return await verify_side_effect_async(spec, outcome, probe)