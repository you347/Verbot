"""Java ``agent_inbox`` 内部通道客户端（K2 DayMind 事件适配）。"""

from __future__ import annotations

import asyncio
import logging
from typing import Any, Optional

from app.core.config import settings
from app.schemas.common import ErrorCode

logger = logging.getLogger(__name__)

INTERNAL_INBOX_PREFIX = "/api/v1/internal/inbox"
RETRIABLE_STATUS = frozenset({429, 500, 502, 503, 504})


class KernelInboxError(RuntimeError):
    """Inbox 内部通道失败；message 不含正文、标题或密钥。"""


class KernelInboxClient:
    def __init__(
        self,
        base_url: Optional[str] = None,
        *,
        timeout: float = 5.0,
        max_attempts: int = 2,
        retry_base_delay: float = 0.2,
    ) -> None:
        self._base_url = (base_url or settings.java_api_base_url).rstrip("/")
        self._timeout = max(0.1, float(timeout))
        self._max_attempts = max(1, int(max_attempts))
        self._retry_base_delay = max(0.0, float(retry_base_delay))
        self._client: Any = None

    def _ensure_client(self):
        if self._client is None:
            from app.core.http import internal_async_client

            self._client = internal_async_client(
                base_url=self._base_url,
                timeout=self._timeout,
                headers={
                    "X-Internal-Key": settings.require_internal_task_key(),
                    "Content-Type": "application/json",
                    "Accept": "application/json",
                },
            )
        return self._client

    async def aclose(self) -> None:
        if self._client is not None:
            await self._client.aclose()
            self._client = None

    async def create_event(
        self,
        *,
        user_id: int,
        goal_id: int,
        event_type: str,
        source: str,
        source_id: str,
        payload: Optional[dict[str, Any]] = None,
    ) -> dict[str, Any]:
        if int(user_id) <= 0 or int(goal_id) <= 0:
            raise KernelInboxError("user_id/goal_id 必须为正整数")
        body = {
            "user_id": int(user_id),
            "goal_id": int(goal_id),
            "event_type": str(event_type),
            "source": str(source),
            "source_id": str(source_id),
        }
        if payload is not None:
            body["payload_json"] = payload
        data = await self._request("POST", f"{INTERNAL_INBOX_PREFIX}/events", body)
        return data if isinstance(data, dict) else {}

    async def _request(self, method: str, path: str, body: dict[str, Any]) -> Any:
        client = self._ensure_client()
        last_status: Optional[int] = None
        last_exc: Optional[BaseException] = None
        for attempt in range(1, self._max_attempts + 1):
            try:
                response = await client.request(method, path, json=body)
            except Exception as exc:  # noqa: BLE001 - 网络异常统一收敛
                last_exc = exc
            else:
                last_status = int(getattr(response, "status_code", 0) or 0)
                if 200 <= last_status < 300:
                    try:
                        response_body = response.json()
                    except ValueError as exc:
                        raise KernelInboxError("inbox 响应非 JSON") from exc
                    if not isinstance(response_body, dict):
                        raise KernelInboxError("inbox 响应结构非法")
                    code = response_body.get("code")
                    if code is not None and str(code) != str(ErrorCode.SUCCESS):
                        raise KernelInboxError(f"inbox 业务码 {code}")
                    return response_body.get("data")
                if last_status not in RETRIABLE_STATUS:
                    raise KernelInboxError(f"inbox HTTP {last_status}")
            if attempt < self._max_attempts:
                delay = self._retry_base_delay * (2 ** (attempt - 1))
                logger.warning(
                    "Inbox 请求失败将重试：attempt=%d/%d http_status=%s error=%s",
                    attempt,
                    self._max_attempts,
                    last_status,
                    type(last_exc).__name__ if last_exc else None,
                )
                if delay > 0:
                    await asyncio.sleep(delay)
        raise KernelInboxError("inbox 请求失败") from last_exc


_client: Optional[KernelInboxClient] = None


def get_kernel_inbox_client() -> KernelInboxClient:
    global _client
    if _client is None:
        _client = KernelInboxClient()
    return _client


def reset_kernel_inbox_client() -> None:
    global _client
    _client = None
