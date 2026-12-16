"""桌宠动作工具（AI 自主控制）。

用途
----
让模型在回复过程中主动驱动桌面浮窗：换表情、播动作、说一句话、移动到屏幕坐标。
通道不走 Java 回环：Python 进程本身就是唯一 WS 服务端（``/ws/agent_status``），
工具直接经 :class:`ConnectionManager` 把 ``pet_action`` 事件推给该用户的在线连接，
前端 ``ws/client.ts`` 收到后转成 Tauri ``pet_action`` / ``pet_move_to``。

安全与打扰约束
--------------
1. 只允许契约内的 11 个表情（未知值直接拒绝，不猜）；动作已下线（模型无手臂骨骼，动作会变形）；
2. 同一用户 800ms 内只接受一次宠物动作（防止模型在工具循环里连刷）；
3. 沿用工具层限速 ``enforce_rate_limit(agent_id)``；
4. 桌面壳对坐标做工作区钳制与禁区回退（见 ``pet_move_to``），本层只做数值范围校验；
5. 用户不在线 / 浮窗隐藏时不报错，只在 message 里说明未播放（旁路能力，不阻断任务）。
"""

from __future__ import annotations

import logging
import time
from datetime import datetime, timezone
from typing import Any, Optional

from app.schemas.common import ApiError, ErrorCode
from app.tools.base import ToolResult, assert_tool_invokable, enforce_rate_limit

logger = logging.getLogger(__name__)

#: 情绪标签白名单（与 ai-python/app/core/emotion.py、前端 PetEmotion 逐字对齐；11 档）
EMOTION_LABELS: tuple[str, ...] = (
    "neutral", "happy", "excited", "sad", "worried", "shy",
    "surprised", "angry", "confused", "sleepy", "proud",
)
#: 气泡文案上限：浮窗只有 360px 宽，再长会被裁切
MAX_SAY_CHARS = 80
#: 同一用户、同一类动作两次之间的最小间隔（秒）。
#: 按「动作类」而不是全局计时：模型常在同一轮里先 emote 再 say，全局冷却会把后者误判成刷屏。
MIN_ACTION_INTERVAL_SECONDS = 0.8
#: 坐标合理范围（物理像素）：防止模型给出离谱数值把窗口顶到屏幕外
MAX_COORDINATE = 100_000

_last_action_at: dict[tuple[int, str], float] = {}


def _now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def _check_cooldown(user_id: int, kind: str) -> None:
    now = time.monotonic()
    key = (user_id, kind)
    last = _last_action_at.get(key, 0.0)
    if now - last < MIN_ACTION_INTERVAL_SECONDS:
        raise ApiError(
            ErrorCode.PARAM_INVALID,
            f"同类宠物动作太频繁（{kind} 每 800ms 只允许一次），请合并成一次表达",
            http_status=429,
        )
    _last_action_at[key] = now


async def _emit(user_id: Optional[int], data: dict[str, Any]) -> int:
    """推送 ``pet_action`` 事件，返回本实例送达的 WS 连接数（0 = 用户不在线）。"""
    if not user_id:
        return 0
    from app.routers.ws import get_connection_manager  # noqa: WPS433 - 延迟导入避免循环

    message = {
        "type": "pet_action",
        "timestamp": _now_iso(),
        "data": data,
    }
    try:
        return await get_connection_manager().send_to_user(int(user_id), message)
    except Exception as exc:  # noqa: BLE001 - 浮窗是旁路能力，推送失败不影响任务
        logger.warning("宠物动作推送失败（不影响任务）：%s", type(exc).__name__)
        return 0


def _offline_note(delivered: int) -> str:
    return "已在浮窗播放" if delivered > 0 else "用户当前不在线，动作已丢弃"


async def pet_emote(
    emotion: str,
    *,
    agent_id: int | None = None,
    user_id: int | None = None,
) -> ToolResult:
    """给桌面宠物换一个表情（11 档），约 2.4 秒后自动回落。"""
    start = time.perf_counter()
    assert_tool_invokable("pet_emote")
    enforce_rate_limit(agent_id)
    tag = str(emotion or "").strip().lower()
    if tag not in EMOTION_LABELS:
        raise ApiError(
            ErrorCode.PARAM_INVALID,
            f"未知情绪：{emotion}；只允许 {', '.join(EMOTION_LABELS)}",
            http_status=400,
        )
    _check_cooldown(int(user_id or 0), "emote")
    delivered = await _emit(user_id, {"emotion": tag})
    return ToolResult(
        tool="pet_emote",
        ok=True,
        data={"emotion": tag, "delivered": delivered},
        message=_offline_note(delivered),
        elapsed_ms=int((time.perf_counter() - start) * 1000),
    )


async def pet_say(
    text: str,
    emotion: str | None = None,
    *,
    agent_id: int | None = None,
    user_id: int | None = None,
) -> ToolResult:
    """让宠物在气泡里说一句短话（≤80 字），可同时换表情。"""
    start = time.perf_counter()
    assert_tool_invokable("pet_say")
    enforce_rate_limit(agent_id)
    say = str(text or "").strip()
    if not say:
        raise ApiError(ErrorCode.PARAM_INVALID, "text 不能为空", http_status=400)
    if len(say) > MAX_SAY_CHARS:
        raise ApiError(
            ErrorCode.PARAM_INVALID,
            f"气泡文案最多 {MAX_SAY_CHARS} 字（当前 {len(say)}）",
            http_status=400,
        )
    tag: Optional[str] = None
    if emotion is not None and str(emotion).strip():
        candidate = str(emotion).strip().lower()
        if candidate not in EMOTION_LABELS:
            raise ApiError(
                ErrorCode.PARAM_INVALID,
                f"未知情绪：{emotion}；只允许 {', '.join(EMOTION_LABELS)}",
                http_status=400,
            )
        tag = candidate
    _check_cooldown(int(user_id or 0), "say")
    payload: dict[str, Any] = {"text": say}
    if tag:
        payload["emotion"] = tag
    delivered = await _emit(user_id, payload)
    return ToolResult(
        tool="pet_say",
        ok=True,
        data={"text": say, "emotion": tag, "delivered": delivered},
        message=_offline_note(delivered),
        elapsed_ms=int((time.perf_counter() - start) * 1000),
    )


async def pet_move(
    x: int,
    y: int,
    duration_ms: int = 400,
    *,
    agent_id: int | None = None,
    user_id: int | None = None,
) -> ToolResult:
    """把浮窗移到屏幕坐标（物理像素）。越界由桌面壳钳制到显示器工作区，撞禁区自动找最近合法点。"""
    start = time.perf_counter()
    assert_tool_invokable("pet_move")
    enforce_rate_limit(agent_id)
    try:
        px = int(x)
        py = int(y)
    except (TypeError, ValueError) as exc:
        raise ApiError(ErrorCode.PARAM_INVALID, "x / y 必须是整数像素坐标", http_status=400) from exc
    if abs(px) > MAX_COORDINATE or abs(py) > MAX_COORDINATE:
        raise ApiError(
            ErrorCode.PARAM_INVALID,
            f"坐标超出允许范围（|x|,|y| ≤ {MAX_COORDINATE}）",
            http_status=400,
        )
    duration = max(0, min(2000, int(duration_ms)))
    _check_cooldown(int(user_id or 0), "move")
    delivered = await _emit(user_id, {"move": {"x": px, "y": py, "duration_ms": duration}})
    return ToolResult(
        tool="pet_move",
        ok=True,
        data={"x": px, "y": py, "duration_ms": duration, "delivered": delivered},
        message=_offline_note(delivered),
        elapsed_ms=int((time.perf_counter() - start) * 1000),
    )


__all__ = [
    "EMOTION_LABELS",
    "MAX_SAY_CHARS",
    "pet_emote",
    "pet_move",
    "pet_say",
]
