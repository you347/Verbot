"""写后校验与报告组装（从 orchestrator.py 拆出）。

- 只做纯组装/事件载荷构造，不持有任务状态；
- `_emit_semantic_event` 通过 orchestrator facade 延迟取用，保证测试
  ``monkeypatch.setattr(orch, "_emit_semantic_event", ...)`` 仍然生效；
- ``logger`` 名字保持 ``app.core.orchestrator``，既有 caplog 断言不变。
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Any, Optional, Sequence

from app.core.verify import VerificationResult
from app.core.verify_policies import TOOL_MODES

if TYPE_CHECKING:
    from app.core.orchestrator import Subtask, TaskGraphState


async def _emit_semantic_event_via_facade(*args: Any, **kwargs: Any) -> Any:
    """经 facade 调用 semantic event，保持 monkeypatch 接缝（延迟导入避免环）。"""
    from app.core import orchestrator as _orch

    return await _orch._emit_semantic_event(*args, **kwargs)


async def _emit_verification_event(
    *,
    task_id: Optional[int],
    state: Optional[Mapping[str, Any]],
    step_order: int,
    tool: str,
    tool_call_id: str,
    verification: VerificationResult,
) -> None:
    """``verification_result``：写后校验结果（含被阻断工具的 failed 校验）。"""
    if not task_id:
        return
    run_id = str((state or {}).get("run_id") or "")
    mode = str(TOOL_MODES.get(tool) or "unknown")
    key_call_id = tool_call_id or f"no-call-id-{tool}"
    # R-11P：追加 reason/evidence 短字段（构造期已脱敏），旧字段保持原样（additive）。
    detail = verification.to_dict()
    await _emit_semantic_event_via_facade(
        "verification_result",
        task_id=task_id,
        run_id=run_id,
        semantic_key=(
            f"verify:{int(task_id)}:{run_id}:{step_order}:{key_call_id}:{mode}"
        ),
        payload={
            "step_order": step_order,
            "tool": tool,
            "tool_call_id": tool_call_id,
            "mode": mode,
            "status": verification.status,
            "blocks_completion": bool(verification.blocks_completion),
            "reason": detail["reason"],
            "evidence": detail["evidence"],
        },
    )


def _build_work_report(state: TaskGraphState, status: str = "done") -> Any:
    """把一次任务的真实执行轨迹整理成结构化工作简报（``work_reports``）。

    <p><b>只写事实</b>：摘要取最终回复原文，交付物只收 ``file_write`` 成功的那几次，
    证据逐条来自工具轨迹。``conclusions`` 留空 —— 让模型"总结几条结论"很容易产出
    听起来对、实际无来源的话；宁可空着，也不给交接的人假依据。</p>
    """
    from app.schemas.callback import CallbackReportRequest

    trace: list[dict[str, Any]] = list(state.get("tool_trace") or [])
    final_output = (state.get("final_output") or "").strip()
    agent_config = state["agent_config"]

    deliverables: list[dict[str, Any]] = []
    evidence: list[dict[str, Any]] = []
    for item in trace[:40]:
        tool = str(item.get("tool") or "")
        evidence.append({
            "tool": tool,
            "ok": bool(item.get("ok")),
            "elapsed_ms": item.get("elapsed_ms"),
            "args": item.get("args") or {},
            "result": item.get("message") or "",
        })
        if tool == "file_write" and item.get("ok"):
            data = item.get("data") or {}
            path = str(data.get("path") or "")
            name = str(data.get("file_name") or path.replace("\\", "/").split("/")[-1] or "")
            deliverables.append({
                "type": "file",
                "name": name,
                "path": path,
                "size_bytes": data.get("size"),
                "source_tool": "file_write",
            })

    # WB-8 / D4：delegate 子 run 的 work_reports 里追加一段约定键（JSON，不新建表），
    # 让「子 run 结果协议」可在既有 work_reports.evidence 中追溯；不存正文/堆栈/密钥。
    if bool(state.get("context_isolated")):
        evidence.append(
            {
                "kind": "agent_run_result_v1",
                "agent_run_id": state.get("run_id") or None,
                "task_id": state.get("task_id"),
                "parent_task_id": state.get("parent_task_id"),
                "agent_id": state.get("agent_id"),
                "status": status,
                "summary_chars": len(final_output),
                "usage": {
                    "tokens_used": int(state.get("tokens_used") or 0),
                    "is_estimated": True,
                },
                "checkpoint_refs": [],
                "checkpoint_status": "unavailable",
                "diff": {"available": False, "reason": "wb8_no_worktree"},
            }
        )

    return CallbackReportRequest(
        # 幂等键按任务固定：同一任务重复回调不会堆出多份简报
        request_id=f"report-{state['task_id']}",
        workspace_id=agent_config.workspace_id,
        agent_id=state["agent_id"],
        task_id=state["task_id"],
        status=status,
        summary=final_output[:1000] or "任务已完成（模型未给出文字摘要）",
        deliverables=deliverables or None,
        conclusions=None,
        evidence=evidence or None,
        open_issues=None,
    )


def _reports_to_prompt(reports: Sequence[dict[str, Any]]) -> str:
    """把结构化报告序列化为给管理者的紧凑提示文本（含来源标注）。"""
    import json

    lines: list[str] = []
    for r in reports:
        lines.append(
            json.dumps(
                {
                    "task_id": r.get("task_id"),
                    "agent_id": r.get("agent_id"),
                    "status": r.get("status"),
                    "summary": r.get("summary"),
                    "conclusions": r.get("conclusions") or [],
                    "open_issues": r.get("open_issues") or [],
                },
                ensure_ascii=False,
            )
        )
    return "\n".join(lines)


def _report_sources(reports: Sequence[dict[str, Any]]) -> list[dict[str, Any]]:
    """逐条报告来源（**保留来源**，不得因雷同即认定正确）。"""
    return [
        {
            "task_id": r.get("task_id"),
            "agent_id": r.get("agent_id"),
            "status": r.get("status"),
        }
        for r in reports
    ]


def _build_subtask_report(
    subtask: Subtask,
    *,
    runner_result: Optional[dict[str, Any]] = None,
) -> dict[str, Any]:
    """把子任务终态组装为**结构化工作报告**（字段对齐 M1-F ``work_reports``）。

    WB-8：``runner_result`` 额外携带的 ``tool_trace/tokens_used`` 以 additive 键透传，
    供 delegate 收集 D4 的 artifacts/usage/evidence；旧 supervisor 汇总忽略这些键。
    """
    status = subtask.status
    output = (runner_result or {}).get("output") if runner_result else subtask.result
    report = {
        "task_id": subtask.task_id,
        "parent_task_id": subtask.parent_task_id,
        "agent_id": subtask.agent_id,
        "status": "done" if status == "done" else status,
        "summary": (output or subtask.result or subtask.error or subtask.description or "")[:500],
        "deliverables": [],
        "conclusions": [],
        "evidence": [{"source": "worker", "task_id": subtask.task_id, "agent_id": subtask.agent_id}],
        "open_issues": [] if status == "done" else [subtask.error or status],
    }
    if runner_result:
        report["tool_trace"] = list(runner_result.get("tool_trace") or [])
        report["tokens_used"] = int(runner_result.get("tokens_used") or 0)
        # WB-13：预算/完成闸结果随报告透传（delegate D4 与父汇总用；旧路径无这些键）
        report["budget_exceeded"] = bool(runner_result.get("budget_exceeded"))
        if runner_result.get("token_budget") is not None:
            report["token_budget"] = int(runner_result.get("token_budget"))
        if runner_result.get("verification_blockers"):
            report["verification_blockers"] = list(runner_result.get("verification_blockers"))
    return report
