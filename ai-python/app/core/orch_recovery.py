"""检查点与恢复：thread_id、落盘 checkpointer、resume 解析与事件。

从 ``orchestrator.py`` 拆出。检查点单例仍保存在 orchestrator（``_checkpointer_singleton``），
本模块通过 facade 延迟读写，确保测试 ``monkeypatch.setattr(orch, "_checkpointer_singleton", ...)``
继续生效；``_emit_semantic_event`` 同理。
"""

from __future__ import annotations

import asyncio
import hashlib
import inspect
import logging
import os
import sqlite3
from pathlib import Path
from typing import TYPE_CHECKING, Any, Mapping, Optional

if TYPE_CHECKING:
    from app.core.orchestrator import TaskRunContext

logger = logging.getLogger("app.core.orchestrator")


def _facade() -> Any:
    """延迟取 orchestrator 模块（避免模块加载期循环导入）。"""
    from app.core import orchestrator as _orch

    return _orch


async def _emit_semantic_event_via_facade(*args: Any, **kwargs: Any) -> Any:
    return await _facade()._emit_semantic_event(*args, **kwargs)


def _parse_plan_resume(decision: Any) -> tuple[str, Optional[Mapping[str, Any]]]:
    """解析 ``interrupt`` 续跑值 → ``(decision, payload)``。

    兼容：
      - 新结构 ``{"decision": "approve|reject|edit|revise", ...}``；
      - 旧结构 ``{"confirmed": bool}``（false → reject）；
      - 旧默认：dict 无 decision/confirmed 或标量真值 → approve（保持 P1 兼容）。
    """
    if isinstance(decision, Mapping):
        raw = str(decision.get("decision") or "").strip().lower()
        if raw in _facade().PLAN_DECISION_VALUES:
            return raw, decision
        if "confirmed" in decision:
            return ("approve" if bool(decision.get("confirmed")) else "reject"), decision
        return "approve", decision
    if decision is None:
        return "approve", None
    return ("approve" if bool(decision) else "reject"), None


def _checkpoint_db_path() -> Path:
    """检查点数据库路径（默认 ``ai-python/data/checkpoints.sqlite``，可用环境变量覆盖）。"""
    raw = os.getenv("VERBOT_CHECKPOINT_DB")
    if raw:
        return Path(raw)
    return Path(__file__).resolve().parents[2] / "data" / "checkpoints.sqlite"


def _legacy_task_thread_id(
    *,
    session_id: Optional[str],
    user_id: int,
    agent_id: int,
    task_id: Optional[int],
    worker: bool = False,
) -> str:
    """**合并前的旧规则**（session 级）拼 ``thread_id``。

    只用于读取 R-07 之前写入的 checkpoint（旧面包屑没有 ``thread_id`` 字段时回退一次），
    不得用于新写：同 session 的两个任务共享 checkpoint 正是 A2-13 的根因。
    """
    if session_id:
        return f"{session_id}:{task_id}" if worker else session_id
    base = f"legacy:{user_id}:{agent_id}"
    if task_id is not None:
        base = f"{base}:{task_id}"
    return f"{base}:worker" if worker else base


def _task_thread_id(
    *,
    session_id: Optional[str],
    user_id: int,
    agent_id: int,
    task_id: Optional[int],
    worker: bool = False,
    legacy_thread_id: Optional[str] = None,
) -> str:
    """按 R-07 / Harness Phase 0 的任务级规则拼 LangGraph ``thread_id``。

    - 有任务 ID：主图 ``task:{task_id}``，worker ``task:{task_id}:worker``；
      同 session 的两个新任务不再共享 checkpoint（audit A2-13）。
    - ``task_id`` 缺失（旧调用/测试）：退回旧规则（与合并前完全一致），
      主图 ``session_id`` / ``legacy:{user_id}:{agent_id}:{task_id}``，
      worker 追加 ``:worker``。
    - ``legacy_thread_id``：**仅旧 checkpoint 恢复**时传入（面包屑里记录的挂起 thread），
      原样复用一次；续跑到终态后新任务重新按 ``task:{task_id}`` 规则，不沿用。
    """
    if legacy_thread_id:
        return legacy_thread_id
    if task_id is not None:
        return f"task:{task_id}:worker" if worker else f"task:{task_id}"
    return _legacy_task_thread_id(
        session_id=session_id, user_id=user_id, agent_id=agent_id, task_id=None, worker=worker
    )


def _worker_thread_id(
    user_id: int,
    agent_id: int,
    task_id: Optional[int] = None,
    *,
    session_id: Optional[str] = None,
) -> str:
    """worker 子图的 ``thread_id``（多 worker 并行时按子任务隔离 checkpoint）。

    - 有任务 ID：``task:{task_id}:worker``（不再带 session，避免同会话子任务串扰）；
    - ``task_id`` 缺失：旧规则兜底（``{session_id}:{task_id}:worker`` 或 legacy）。
    """
    return _task_thread_id(
        session_id=session_id,
        user_id=user_id,
        agent_id=agent_id,
        task_id=task_id,
        worker=True,
    )


async def _delete_task_thread_checkpoints(ctx: TaskRunContext) -> None:
    """删除某任务的主图 / worker 两条 thread 的 checkpoint（终态 best-effort，幂等）。"""
    thread_ids = [
        _task_thread_id(
            session_id=ctx.session_id,
            user_id=ctx.user_id,
            agent_id=ctx.agent_id,
            task_id=ctx.task_id,
            legacy_thread_id=ctx.legacy_thread_id or None,
        ),
        _task_thread_id(
            session_id=ctx.session_id,
            user_id=ctx.user_id,
            agent_id=ctx.agent_id,
            task_id=ctx.task_id,
            worker=True,
            legacy_thread_id=ctx.legacy_thread_id or None,
        ),
    ]
    for thread_id in dict.fromkeys(thread_ids):
        await _delete_thread_checkpoint(thread_id)


async def _resolve_checkpoint_id(
    graph: Any, config: Mapping[str, Any]
) -> Optional[str]:
    """读 LangGraph checkpoint_id（AG-6 D8：可得则写，不可得按稳定 key 兜底）。

    只做只读探测；任何异常都返回 ``None``，不得影响挂起/续跑语义。
    """
    try:
        snapshot = await graph.aget_state(config)
    except Exception as exc:  # noqa: BLE001 - 探测失败按不可得处理
        logger.debug("读取 checkpoint_id 失败（按 D8 稳定 key 兜底）：%s", type(exc).__name__)
        return None
    try:
        configurable = (getattr(snapshot, "config", None) or {}).get("configurable") or {}
        checkpoint_id = configurable.get("checkpoint_id")
    except Exception:  # noqa: BLE001
        return None
    return str(checkpoint_id) if checkpoint_id else None


async def _emit_checkpoint_saved(
    *,
    ctx: TaskRunContext,
    graph: Any,
    config: Mapping[str, Any],
    thread_id: str,
    node: str,
    seq_hint: str,
) -> None:
    """``checkpoint_saved``：只在 interrupt 挂起时记（AG-6 D8，不按 super-step）。"""
    checkpoint_id = await _resolve_checkpoint_id(graph, config)
    fallback = f"task-{ctx.task_id}-{seq_hint}"
    key_part = checkpoint_id or fallback
    payload: dict[str, Any] = {
        "thread_id": thread_id,
        "node": node,
        "interrupted": True,
    }
    if checkpoint_id:
        payload["checkpoint_id"] = checkpoint_id
    else:
        payload["seq_hint"] = fallback
    await _emit_semantic_event_via_facade(
        "checkpoint_saved",
        task_id=ctx.task_id,
        run_id=ctx.run_id,
        semantic_key=f"checkpoint:{thread_id}:{key_part}:saved",
        payload=payload,
        correlation_id=ctx.run_id or None,
    )


async def _emit_checkpoint_resumed(
    *,
    ctx: TaskRunContext,
    graph: Any,
    config: Mapping[str, Any],
    thread_id: str,
    resume_kind: str,
    seq_hint: str,
) -> None:
    """``checkpoint_resumed``：只在 ``Command(resume=...)`` 中断恢复时记（D8）。"""
    checkpoint_id = await _resolve_checkpoint_id(graph, config)
    fallback = f"task-{ctx.task_id}-{seq_hint}"
    key_part = checkpoint_id or fallback
    payload: dict[str, Any] = {
        "thread_id": thread_id,
        "resume_kind": resume_kind,
    }
    if checkpoint_id:
        payload["checkpoint_id"] = checkpoint_id
    else:
        payload["seq_hint"] = fallback
    await _emit_semantic_event_via_facade(
        "checkpoint_resumed",
        task_id=ctx.task_id,
        run_id=ctx.run_id,
        semantic_key=f"checkpoint:{thread_id}:{key_part}:resumed",
        payload=payload,
        correlation_id=ctx.run_id or None,
    )


def _resume_kind_and_hint(decision: Any) -> tuple[str, str]:
    """resume 类型 + 稳定 seq_hint（clarify token 只取哈希，不存可重放 token）。"""
    if isinstance(decision, Mapping) and decision.get("kind") == "run_resume":
        return "run_resume", "pause"
    if isinstance(decision, Mapping) and decision.get("resumeToken"):
        token = str(decision.get("resumeToken") or "")
        digest = hashlib.sha256(token.encode("utf-8")).hexdigest()[:16]
        return "clarify", f"clarify-{digest}"
    return "plan_confirmation", "plan"


def _get_durable_checkpointer() -> Any:
    """取落盘检查点后端（懒加载单例，单例存放于 orchestrator facade）。"""
    orch = _facade()
    if orch._checkpointer_singleton is None:
        from langgraph.checkpoint.sqlite import SqliteSaver

        class _ThreadedSqliteSaverImpl(SqliteSaver):
            """同步 SqliteSaver 的异步外壳（见原 _get_durable_checkpointer 注释）。"""

            async def aget_tuple(self, config: Any) -> Any:
                return await asyncio.to_thread(self.get_tuple, config)

            async def alist(self, config: Any, **kwargs: Any) -> Any:
                rows = await asyncio.to_thread(lambda: list(self.list(config, **kwargs)))
                for row in rows:
                    yield row

            async def aput(self, config: Any, checkpoint: Any, metadata: Any, new_versions: Any) -> Any:
                return await asyncio.to_thread(
                    self.put, config, checkpoint, metadata, new_versions
                )

            async def aput_writes(
                self, config: Any, writes: Any, task_id: str, task_path: str = ""
            ) -> None:
                await asyncio.to_thread(self.put_writes, config, writes, task_id, task_path)

            async def adelete_thread(self, thread_id: str) -> None:
                await asyncio.to_thread(self.delete_thread, thread_id)

        path = _checkpoint_db_path()
        path.parent.mkdir(parents=True, exist_ok=True)
        conn = sqlite3.connect(str(path), check_same_thread=False)
        orch._checkpointer_singleton = _ThreadedSqliteSaverImpl(conn)
        logger.info("检查点已落盘：%s（Python 重启后可续跑 plan 任务）", path)
    return orch._checkpointer_singleton


async def _delete_thread_checkpoint(thread_id: str) -> None:
    """best-effort 删除单个 ``thread_id`` 的 LangGraph checkpoint（R-10P）。

    只在任务**终态**（done/error/cancelled）调用；挂起（waiting_input/clarify）不删，
    否则续跑会丢挂起点。检查点后端未初始化时直接跳过（不为了删除而创建 sqlite）。
    """
    if not thread_id:
        return
    checkpointer = _facade()._checkpointer_singleton
    if checkpointer is None:
        return
    try:
        deleter = getattr(checkpointer, "adelete_thread", None) or getattr(
            checkpointer, "delete_thread", None
        )
        if deleter is None:
            return
        result = deleter(thread_id)
        if inspect.isawaitable(result):
            await result
    except Exception as exc:  # noqa: BLE001 - 清理失败不改变任务终态
        logger.debug(
            "删除任务 checkpoint 失败（thread_id=%s）：%s", thread_id, type(exc).__name__
        )


def close_checkpointer_singleton() -> None:
    """关闭并清空落盘检查点单例（供 ``_reset_task_graph`` 调用）。"""
    orch = _facade()
    checkpointer = orch._checkpointer_singleton
    if checkpointer is None:
        return
    try:
        checkpointer.conn.close()
    except Exception:  # noqa: BLE001 - 关闭失败不影响重置
        logger.debug("关闭检查点连接失败", exc_info=True)
    orch._checkpointer_singleton = None
