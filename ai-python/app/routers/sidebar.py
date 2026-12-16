"""本文件用途
------------
右栏「第二侧栏」与标签页所需的内部能力（仅 Java 携带 ``X-Internal-Key`` 调用）：

- ``GET  /api/v1/integrations/status``        Kwey / DayMind 连接状态探测
- ``POST /api/v1/integrations/dispatch``      从当前会话向 Kwey/DayMind 派发
- ``GET  /api/v1/integrations/daymind/tasks`` DayMind 任务快照（状态轮询用）
- ``GET  /api/v1/integrations/kwey/note``     Kwey 笔记详情（只读）
- ``POST /api/v1/terminal/exec``              工作区只读终端（Docker 沙箱内执行）

依据
----
- ``app/tools/kwey_tools.py`` / ``app/tools/daymind_tools.py``（既有工具级集成）
- ``sandbox/runner.py``（§四 容器参数；终端复用 ``run_shell``，工作区只读挂载）
- ``app/routers/internal.py``（鉴权方式与 ``InternalResponse`` 同口径）

边界
----
1. 外部服务失败软返回 ``ok=False`` + 可读原因，不把异常堆栈/密钥回给 Java；
2. 终端在工作区**只读**挂载下执行（安全设计硬约束），命令长度与超时都受限；
3. 本路由不做任务状态机，只提供数据；是否派发/记录由 Java 决定。
"""

from __future__ import annotations

import asyncio
import logging
from datetime import datetime, timedelta
from typing import Annotated, Optional

from fastapi import APIRouter, Depends, Query
from pydantic import BaseModel, Field

from app.routers.internal import require_internal_callback_key, require_internal_task_key
from app.schemas.common import InternalResponse

logger = logging.getLogger(__name__)

# 集成状态/派发属回调域；只读终端能执行命令，归任务/执行域（M-04 密钥分域）。
router = APIRouter(
    prefix="/api/v1",
    tags=["sidebar"],
    dependencies=[Depends(require_internal_callback_key)],
)

task_router = APIRouter(
    prefix="/api/v1",
    tags=["sidebar"],
    dependencies=[Depends(require_internal_task_key)],
)


# ---------------------------------------------------------------------------
# 请求体
# ---------------------------------------------------------------------------


class DispatchRequest(BaseModel):
    """向外部生态派发一条会话任务摘要。"""

    target: str = Field(pattern="^(kwey|daymind)$")
    title: str = Field(min_length=1, max_length=80)
    content: str = Field(default="", max_length=4000)
    #: DayMind 专用：缺省 = 今天 / 当前时间 +5 分钟
    date: Optional[str] = None
    time_key: Optional[str] = None


class TerminalExecRequest(BaseModel):
    """只读终端执行参数。"""

    command: str = Field(min_length=1, max_length=2000)
    workspace_path: Optional[str] = None
    timeout_s: int = Field(default=30, ge=1, le=120)


# ---------------------------------------------------------------------------
# 集成状态
# ---------------------------------------------------------------------------


@router.get("/integrations/status", response_model=InternalResponse, summary="Kwey/DayMind 连接状态")
async def integrations_status() -> InternalResponse:
    """探测两个外部生态：配置是否齐全 + 服务是否可达。"""
    from app.core.config import settings
    from app.tools.daymind_tools import _api_key, _base_url, list_daymind_tasks
    from app.tools.kwey_tools import kwey_search

    kwey_base = (settings.kwey_base_url or "").strip().rstrip("/")
    kwey_configured = bool(settings.kwey_agent_token.get_secret_value()) and bool(kwey_base)
    if not kwey_configured:
        kwey = {
            "configured": False,
            "reachable": False,
            "detail": "未配置 KWEY_AGENT_TOKEN / KWEY_BASE_URL",
        }
    else:
        try:
            result = await kwey_search(query="verbot status probe", limit=1)
            kwey = {
                "configured": True,
                "reachable": bool(result.ok),
                "detail": "连接正常" if result.ok else (result.message or "Kwey 调用失败"),
            }
        except Exception as exc:  # noqa: BLE001 - 状态探测绝不抛出
            kwey = {
                "configured": True,
                "reachable": False,
                "detail": f"探测失败：{type(exc).__name__}",
            }

    daymind_configured = bool(_api_key())
    if not daymind_configured:
        daymind = {
            "configured": False,
            "reachable": False,
            "detail": "未配置 DAYMIND_API_KEY",
        }
    else:
        try:
            tasks = await list_daymind_tasks()
            daymind = {
                "configured": True,
                "reachable": True,
                "detail": f"已连接（{len(tasks)} 条任务）",
            }
        except Exception as exc:  # noqa: BLE001
            daymind = {
                "configured": True,
                "reachable": False,
                "detail": f"连接失败：{getattr(exc, 'message', type(exc).__name__)}",
            }

    return InternalResponse(
        data={
            "kwey": kwey,
            "daymind": daymind,
            "kwey_base_url": kwey_base or None,
            "daymind_base_url": _base_url(),
            "checked_at": datetime.now().isoformat(timespec="seconds"),
        }
    )


# ---------------------------------------------------------------------------
# 派发
# ---------------------------------------------------------------------------


@router.post("/integrations/dispatch", response_model=InternalResponse, summary="向 Kwey/DayMind 派发")
async def integrations_dispatch(payload: DispatchRequest) -> InternalResponse:
    """把一条会话任务摘要写入 Kwey 笔记或创建 DayMind 任务。

    失败不抛 500：返回 ``{ok: false, status: failed, detail}``，由 Java 落库并展示原因。
    """
    title = payload.title.strip()
    content = payload.content.strip()

    if payload.target == "kwey":
        from app.tools.kwey_tools import kwey_create

        stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
        slug = "".join(
            ch if ch.isalnum() or ch in "-_" else "-" for ch in title
        ).strip("-")[:40] or "dispatch"
        path = f"Verbot/派发/{stamp}-{slug}.md"
        body = (
            f"# {title}\n\n"
            f"{content}\n\n"
            f"---\n来源：Verbot 会话派发 · {datetime.now().strftime('%Y-%m-%d %H:%M:%S')}\n"
        )
        result = await kwey_create(path=path, content=body)
        if not result.ok:
            return InternalResponse(
                data={
                    "ok": False,
                    "target": "kwey",
                    "status": "failed",
                    "external_ref": None,
                    "detail": result.message or "Kwey 写入失败",
                }
            )
        return InternalResponse(
            data={
                "ok": True,
                "target": "kwey",
                "status": "created",
                "external_ref": path,
                "detail": f"已创建 Kwey 笔记：{path}",
            }
        )

    # DayMind
    from app.tools.daymind_tools import daymind_create_task

    moment = datetime.now() + timedelta(minutes=5)
    date_value = payload.date or moment.strftime("%Y-%m-%d")
    time_value = payload.time_key or moment.strftime("%H:%M")
    result = await daymind_create_task(
        title=title,
        date=date_value,
        time_key=time_value,
        desc=content[:500],
        priority="medium",
    )
    if not result.ok:
        return InternalResponse(
            data={
                "ok": False,
                "target": "daymind",
                "status": "failed",
                "external_ref": None,
                "detail": result.message or "DayMind 创建失败",
            }
        )
    tasks = (result.data or {}).get("tasks") or []
    ids = [str(task.get("id")) for task in tasks if task.get("id") is not None]
    return InternalResponse(
        data={
            "ok": True,
            "target": "daymind",
            "status": "pending",
            "external_ref": ",".join(ids) or None,
            "detail": f"已创建 {len(tasks)} 条日程（{date_value} {time_value}）",
            "tasks": tasks,
        }
    )


# ---------------------------------------------------------------------------
# DayMind 任务快照 / Kwey 笔记详情
# ---------------------------------------------------------------------------


@router.get("/integrations/daymind/tasks", response_model=InternalResponse, summary="DayMind 任务快照")
async def daymind_tasks() -> InternalResponse:
    """供 Java 轮询派发状态：返回全部任务（未配置时 configured=false）。"""
    from app.tools.daymind_tools import _api_key, list_daymind_tasks

    if not _api_key():
        return InternalResponse(data={"configured": False, "tasks": []})
    try:
        tasks = await list_daymind_tasks()
    except Exception as exc:  # noqa: BLE001
        logger.warning("DayMind 任务快照失败：%s", type(exc).__name__)
        return InternalResponse(
            data={"configured": True, "tasks": [], "error": "DayMind 暂时不可用"}
        )
    trimmed = [
        {
            "id": task.get("id"),
            "title": task.get("title"),
            "date": task.get("date"),
            "time": task.get("time"),
            "completed": bool(task.get("completed")),
        }
        for task in tasks
        if isinstance(task, dict)
    ]
    return InternalResponse(data={"configured": True, "tasks": trimmed})


@router.get("/integrations/kwey/note", response_model=InternalResponse, summary="Kwey 笔记详情")
async def kwey_note(path: Annotated[str, Query(min_length=1, max_length=500)]) -> InternalResponse:
    """读取 Kwey 笔记正文（只读；失败软返回）。"""
    from app.tools.kwey_tools import kwey_read

    result = await kwey_read(path=path, max_chars=4000)
    if not result.ok:
        return InternalResponse(data={"ok": False, "detail": result.message, "path": path})
    data = result.data if isinstance(result.data, dict) else {"content": result.data}
    return InternalResponse(data={"ok": True, "path": path, "note": data})


# ---------------------------------------------------------------------------
# 只读终端
# ---------------------------------------------------------------------------


@task_router.post("/terminal/exec", response_model=InternalResponse, summary="工作区只读终端")
async def terminal_exec(payload: TerminalExecRequest) -> InternalResponse:
    """在 Docker 执行沙箱中运行 shell 命令（工作区只读挂载）。"""
    from sandbox.runner import get_sandbox_executor

    executor = get_sandbox_executor()

    def _run():
        return executor.run_shell(
            payload.command,
            workspace_path=payload.workspace_path,
            timeout_s=payload.timeout_s,
        )

    result = await asyncio.to_thread(_run)
    return InternalResponse(
        data={
            "ok": result.ok,
            "exit_code": result.exit_code,
            "stdout": result.stdout,
            "stderr": result.stderr,
            "timed_out": result.timed_out,
            "truncated": result.truncated,
            "elapsed_ms": result.elapsed_ms,
            "timeout_s": result.timeout_s,
            "cancelled": result.cancelled,
            # 终端是「能执行命令」而不是「能改工作区」：UI 必须如实标注只读
            "read_only": True,
        }
    )
