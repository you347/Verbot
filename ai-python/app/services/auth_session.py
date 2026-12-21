"""用户 JWT 登录态回查（安全修复 #1：吊销状态回查）。

Python 语音通道本地校验 JWT 签名与 ``exp`` 之外，还需确认 Java 侧会话未被
登出 / 改密 / 重置 / 踢出 / 禁用。本模块通过内部通道调用
``POST /api/v1/internal/auth/introspect``（X-Internal-Key，任务域密钥优先），
只传 ``{user_id, token}`` 并读取 ``{active}``；任何传输/协议异常均抛
``SessionCheckError``，调用方必须 fail-closed，不得把异常当成「仍有效」。
"""

from __future__ import annotations

import logging
from typing import Any

from app.core.config import settings

logger = logging.getLogger(__name__)

#: Java 内部登录态回查端点（仅 X-Internal-Key 通道）。
INTROSPECT_PATH = "/api/v1/internal/auth/introspect"

#: 回查超时（秒）：语音请求必须快速失败，不沿用回调的 10s 长超时。
INTROSPECT_TIMEOUT_SECONDS = 2.0


class SessionCheckError(RuntimeError):
    """登录态回查不可用或响应非法（调用方必须按拒绝处理）。"""


def _internal_task_key() -> str:
    """取任务域内部密钥（未配置域密钥时回退主密钥，兼容旧部署）。"""
    task_key = settings.internal_task_key.get_secret_value().strip()
    if task_key:
        return task_key
    return settings.require_internal_key()


async def verify_active_session(user_id: int, token: str) -> bool:
    """回查指定用户 + 令牌的登录态是否仍活跃。

    Returns:
        True = Java 侧会话存在且用户可用；False = 已登出/改密/过期/禁用/不匹配。

    Raises:
        SessionCheckError: 内部密钥缺失、网络异常、非 200、协议/业务码异常。
    """
    uid = int(user_id or 0)
    raw_token = str(token or "").strip()
    if uid <= 0 or not raw_token:
        return False
    try:
        internal_key = _internal_task_key()
    except RuntimeError as exc:
        raise SessionCheckError("内部密钥未配置") from exc

    from app.core.http import internal_async_client  # noqa: WPS433

    headers = {
        "X-Internal-Key": internal_key,
        "Content-Type": "application/json",
        "Accept": "application/json",
    }
    try:
        async with internal_async_client(
            base_url=settings.java_api_base_url.rstrip("/"),
            timeout=INTROSPECT_TIMEOUT_SECONDS,
            headers=headers,
        ) as client:
            response = await client.post(
                INTROSPECT_PATH,
                json={"user_id": uid, "token": raw_token},
            )
    except Exception as exc:  # noqa: BLE001 - 只记异常类型，绝不打印 token
        logger.warning("登录态回查请求失败：%s", type(exc).__name__)
        raise SessionCheckError("登录态回查不可用") from exc

    if response.status_code != 200:
        logger.warning("登录态回查非 200：http=%s", response.status_code)
        raise SessionCheckError("登录态回查失败")
    try:
        body: Any = response.json()
    except ValueError as exc:
        raise SessionCheckError("登录态回查响应非 JSON") from exc
    if not isinstance(body, dict) or body.get("code") != 200:
        raise SessionCheckError("登录态回查业务码非成功")
    data = body.get("data")
    if not isinstance(data, dict) or "active" not in data:
        raise SessionCheckError("登录态回查响应缺少 active")
    return bool(data.get("active"))


__all__ = [
    "INTROSPECT_PATH",
    "INTROSPECT_TIMEOUT_SECONDS",
    "SessionCheckError",
    "verify_active_session",
]
