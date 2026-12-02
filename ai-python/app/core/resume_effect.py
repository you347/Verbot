"""H3-03 Effect resume：恢复重挂的持久化与防重放。

是什么
------
``VERBOT_EFFECT_RESUME_ENABLED=true`` 时，``recovery.rehang`` 不再直连执行，而是：

1. 先落 ``resume:{recovery_id}`` 的 Effect（payload 只允许
   ``task_id/source_run_id/target_run_id/resume_token``，``resume_token`` = recovery_id）；
2. 同步 claim → **持久化 ``graph_started``** → 执行重挂 → ack；
3. 进程在 ``graph_started`` 之前崩溃：行仍是 pending/running，启动 drain 可安全重放；
   之后崩溃：标记已开始，启动 drain 只把 Effect 置 dead，**绝不自动重放**
   （避免重复发卡 / 重复续跑）。

为什么默认关闭
--------------
重放判定依赖本地 ``effects.sqlite`` 的 ``resume_marker`` 表；关闭时保持 H3-02
直连语义，零新增行、零行为变化。

安全口径
--------
- payload/DB 不写 ``agent_config``、API key、token 正文或工具参数；
- 每次 claim 都写租约 owner，旧 worker 的 complete/fail 不会覆盖新行；
- 失败显式抛错（H3-02 执行层据此补偿），不伪造 succeeded。
"""

from __future__ import annotations

import logging
from typing import Any, Mapping, Optional

from app.core import effects
from app.core.config import settings
from app.core.effects import ClaimedEffect, EffectQueue, ResumeMarker, get_effect_queue
from app.schemas.common import ApiError, ErrorCode

logger = logging.getLogger(__name__)

__all__ = [
    "ResumeAlreadyStarted",
    "ResumeSkipped",
    "build_payload",
    "enabled",
    "handle_resume_effect",
    "resume_key",
    "run_resume_effect",
]

_MAX_TEXT = 64
_MAX_ERROR = 200


class ResumeAlreadyStarted(RuntimeError):
    """该 ``resume:{recovery_id}`` 已 graph_started/acked/skipped：拒绝重放。"""

    def __init__(self, marker: ResumeMarker) -> None:
        super().__init__(f"resume already {marker.state}")
        self.marker = marker


class ResumeSkipped(RuntimeError):
    """pre-start 重放前 Java 状态不允许（已补偿/不可达）：跳过且不再重放。"""

    def __init__(self, reason: str) -> None:
        super().__init__(reason)
        self.reason = reason


def enabled() -> bool:
    """H3-03 总开关（默认关闭）。"""
    return bool(getattr(settings, "effect_resume_enabled", False))


def resume_key(recovery_id: str) -> str:
    """Effect key：``resume:{recovery_id}``（H3-03 冻结口径）。"""
    token = _require_text(recovery_id, "recovery_id")
    return f"resume:{token}"


def build_payload(
    *,
    task_id: int,
    source_run_id: str,
    target_run_id: str,
    recovery_id: str,
) -> dict[str, Any]:
    """构造冻结 payload（只 4 个短字段；``resume_token`` = recovery_id）。"""
    if isinstance(task_id, bool) or not isinstance(task_id, int) or task_id <= 0:
        raise ApiError(ErrorCode.PARAM_INVALID, "task_id 必须为正整数", http_status=400)
    payload = {
        "task_id": int(task_id),
        "source_run_id": _require_text(source_run_id, "source_run_id"),
        "target_run_id": _require_text(target_run_id, "target_run_id"),
        "resume_token": _require_text(recovery_id, "recovery_id"),
    }
    effects._assert_payload_safe(payload)  # noqa: SLF001 - 复用队列同一脱敏白名单
    return payload


async def run_resume_effect(
    *,
    task_id: int,
    source_run_id: str,
    target_run_id: str,
    recovery_id: str,
    policy: str,
    queue: Optional[EffectQueue] = None,
) -> dict[str, Any]:
    """落 Effect 并同步执行一次恢复重挂；失败显式抛出（由 H3-02 补偿）。"""
    from app.core import recovery  # noqa: WPS433 - 避免循环导入

    if policy != recovery.POLICY_WAITING_INPUT_REHANG:
        raise ApiError(ErrorCode.PARAM_INVALID,
                       f"不支持的恢复策略（H3-03 仅 {recovery.POLICY_WAITING_INPUT_REHANG}）",
                       http_status=400)
    key = resume_key(recovery_id)
    target_queue = queue or get_effect_queue()
    await target_queue.ensure_ready()
    await target_queue.enqueue(
        effects.KIND_RESUME,
        key,
        build_payload(task_id=task_id, source_run_id=source_run_id,
                      target_run_id=target_run_id, recovery_id=recovery_id),
    )
    claimed = await target_queue.claim_key(effects.KIND_RESUME, key)
    if claimed is None:
        raise ApiError(ErrorCode.INTERNAL_ERROR,
                       "恢复续跑正被其他执行者处理或尚未到期，请稍后重试",
                       http_status=409)
    try:
        result = await _execute(claimed.key, claimed.payload, queue=target_queue)
    except ResumeAlreadyStarted:
        await target_queue.mark_dead_by_key(
            effects.KIND_RESUME, key, "resume_already_started")
        raise ApiError(ErrorCode.ACCOUNT_EXISTS,
                       "该恢复已开始或已完成，拒绝重复续跑", http_status=409)
    except ApiError:
        await target_queue.fail(
            effects.KIND_RESUME, key, claimed.generation,
            "resume_failed", owner=claimed.owner,
        )
        raise
    except Exception as exc:  # noqa: BLE001 - 统一收口为 502，保留主失败
        await target_queue.fail(
            effects.KIND_RESUME, key, claimed.generation,
            _safe_error(exc), owner=claimed.owner,
        )
        raise ApiError(ErrorCode.INTERNAL_ERROR,
                       f"恢复续跑失败：{_safe_error(exc)}", http_status=502) from exc
    else:
        await target_queue.complete(
            effects.KIND_RESUME, key, claimed.generation, owner=claimed.owner)
        return result


async def handle_resume_effect(
    payload: Mapping[str, Any],
    *,
    queue: Optional[EffectQueue] = None,
) -> None:
    """启动 drain 的 ``resume`` handler（只由 EffectQueue 调用）。

    - 未 graph_started：claim → 置 graph_started → 重挂 → ack；
    - 已 graph_started/acked：把 Effect 置 dead，**不执行**（防重复副作用）。
    """
    key = resume_key(str(payload.get("resume_token") or ""))
    target_queue = queue or get_effect_queue()
    try:
        await _execute(key, dict(payload), queue=target_queue, verify_java=True)
    except ResumeAlreadyStarted:
        await target_queue.mark_dead_by_key(
            effects.KIND_RESUME, key, "resume_already_started")
        logger.warning(
            "Effect resume 已开始过，拒绝自动重放：key=%s", key)
    except ResumeSkipped as skipped:
        await target_queue.mark_dead_by_key(
            effects.KIND_RESUME, key, f"resume_skipped:{skipped.reason}"[:1000])
        logger.warning(
            "Effect resume Java 状态不允许重放，已跳过：key=%s reason=%s",
            key, skipped.reason)


async def _execute(
    key: str,
    payload: Mapping[str, Any],
    *,
    queue: EffectQueue,
    verify_java: bool = False,
) -> dict[str, Any]:
    """claim marker → (可选)Java 复核 → graph_started → 重挂 → ack。"""
    from app.core import recovery  # noqa: WPS433

    task_id = int(payload.get("task_id") or 0)
    source_run_id = str(payload.get("source_run_id") or "")
    target_run_id = str(payload.get("target_run_id") or "")
    recovery_id = str(payload.get("resume_token") or "")
    if task_id <= 0:
        raise ApiError(ErrorCode.PARAM_INVALID, "task_id 必须为正整数", http_status=400)
    marker = await queue.claim_resume(
        key, task_id=task_id, source_run_id=source_run_id,
        target_run_id=target_run_id,
    )
    if marker.graph_started_at is not None or marker.state in ("acked", "skipped"):
        raise ResumeAlreadyStarted(marker)
    if verify_java:
        status = await _java_recovery_status(recovery_id)
        if not _java_allows_replay(status):
            reason = "java_status_unavailable" if status is None else (
                f"java_state:{status.get('status')}/"
                f"{status.get('target_run_state')}/{status.get('task_status')}")
            await queue.skip_resume(key, reason)
            raise ResumeSkipped(reason)
    if not await queue.mark_resume_graph_started(key):
        raise ApiError(ErrorCode.INTERNAL_ERROR,
                       "恢复续跑标记写入失败", http_status=409)
    try:
        result = await recovery._rehang_direct(  # noqa: SLF001 - 同包内部实现
            task_id, source_run_id, target_run_id, recovery_id,
            recovery.POLICY_WAITING_INPUT_REHANG,
        )
    except Exception as exc:  # noqa: BLE001 - 保留 started，禁止自动重放
        await queue.fail_resume(key, _safe_error(exc))
        raise
    await queue.ack_resume(key)
    return result


async def _java_recovery_status(recovery_id: str) -> Optional[dict[str, Any]]:
    """查询 Java 恢复状态；不可用返回 None（调用方 fail-closed）。"""
    try:
        from app.services.java_callback import get_java_callback_client

        return await get_java_callback_client().get_recovery_status(recovery_id)
    except Exception as exc:  # noqa: BLE001 - 状态未知按不可用处理
        logger.warning(
            "恢复状态查询异常：recovery_id=%s error=%s",
            recovery_id, type(exc).__name__,
        )
        return None


def _java_allows_replay(status: Optional[Mapping[str, Any]]) -> bool:
    """仅 dispatching + target 未结束 + 任务 waiting_input 允许 pre-start 重放。"""
    if not isinstance(status, Mapping):
        return False
    return (
        str(status.get("status") or "") == "dispatching"
        and str(status.get("target_run_state") or "") in ("pending", "running")
        and str(status.get("task_status") or "") == "waiting_input"
    )


def _require_text(value: Any, field: str) -> str:
    text = str(value or "").strip()
    if not text:
        raise ApiError(ErrorCode.PARAM_INVALID, f"{field} 不能为空", http_status=400)
    if len(text) > _MAX_TEXT:
        raise ApiError(ErrorCode.PARAM_INVALID, f"{field} 过长", http_status=400)
    return text


def _safe_error(exc: BaseException) -> str:
    message = str(exc or "").replace("\n", " ").strip()
    text = f"{type(exc).__name__}: {message}" if message else type(exc).__name__
    return text[:_MAX_ERROR]