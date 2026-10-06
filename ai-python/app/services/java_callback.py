"""本文件用途
------------
Python → Java 回调客户端：把 Agent 运行时产生的业务数据经
``/api/v1/callback/**`` 回调 Java 落库（Python 不直接写业务表）。

依据契约
--------
- ``contracts/openapi/java-api.yaml``（tag: callback，文档第十五节表 24）
  - ``PUT  /api/v1/callback/tasks/{task_id}/status``  写 tasks
  - ``POST /api/v1/callback/tasks/{task_id}/steps``   写 task_steps
  - ``POST /api/v1/callback/conversations``           写 conversation_logs
  - ``POST /api/v1/callback/outputs``                 写 outputs
  - ``POST /api/v1/callback/notifications``           写 notifications
  - ``POST /api/v1/callback/memories``                写 global_memories
  - securityScheme ``internalKey``：请求头 ``X-Internal-Key``
- ``doc/架构决策记录.md`` §5（边界铁律 1：业务表只有 Java 能写）/§8（D1 内部回调）、
  ``doc/安全沙箱设计.md`` §五（密钥只从环境变量读）与 §八（日志不打印密钥明文）

主要责任模块
------------
services 层；由 ``app/core/orchestrator.py`` 与 ``app/safety/sandbox_guard.py`` 的产出上报链路调用。

实现状态
--------
本客户端为**真实实现**（httpx 直连 Java）。但以下两点受契约限制：
- ``tasks/{task_id}/status`` 与 ``tasks/{task_id}/steps`` 的请求体字段在契约中标注为「待确认」
  （java-api.yaml 第 3125~3130 行），因此这两个方法只接受已组装的 dict 载荷，不做强类型约束；
- TODO(P1)：落库可靠性与可观测性仍需补齐 —— 失败重试/退避、失败队列持久化、指标上报。
  当前实现为「单次请求 + 失败抛出 ApiError」，调用方（orchestrator）需自行决定补偿策略。
"""

from __future__ import annotations

import logging
from typing import Any, Literal, Optional

from app.core.config import settings
from app.schemas.callback import (
    CallbackConversationRequest,
    CallbackMemoryRequest,
    CallbackNotificationRequest,
    CallbackOutputRequest,
)
from app.schemas.common import ApiError, ErrorCode

logger = logging.getLogger(__name__)

#: 回调统一前缀（与 java-api.yaml 对齐）
CALLBACK_PREFIX = "/api/v1/callback"

HttpMethod = Literal["GET", "POST", "PUT", "DELETE"]


class JavaCallbackClient:
    """Java 内部回调客户端（X-Internal-Key 鉴权，与用户侧 JWT 通道分离）。"""

    def __init__(self, base_url: Optional[str] = None, *, timeout: float = 10.0) -> None:
        self._base_url = (base_url or settings.java_api_base_url).rstrip("/")
        self._timeout = timeout
        self._client: Any = None  # httpx.AsyncClient，惰性创建

    # ---------------- 连接管理 ----------------

    def _ensure_client(self):
        """惰性创建 httpx.AsyncClient（避免在未安装 httpx 时导入即失败）。"""
        if self._client is None:
            try:
                import httpx
            except ImportError as exc:  # pragma: no cover - 依赖缺失时的可读报错
                raise ApiError(
                    ErrorCode.INTERNAL_ERROR,
                    "服务器内部错误",
                    http_status=500,
                ) from exc
            self._client = httpx.AsyncClient(
                base_url=self._base_url,
                timeout=self._timeout,
                headers=self._auth_headers(),
            )
        return self._client

    def _auth_headers(self) -> dict[str, str]:
        """构造鉴权头；密钥只从环境变量读取，且绝不写入日志。"""
        try:
            internal_key = settings.require_internal_key()
        except RuntimeError as exc:
            logger.error("回调 Java 失败：INTERNAL_KEY 未配置（与 Java 侧必须一致）")
            raise ApiError(ErrorCode.INTERNAL_ERROR, "服务器内部错误", http_status=500) from exc
        return {
            "X-Internal-Key": internal_key,
            "Content-Type": "application/json",
            "Accept": "application/json",
        }

    async def aclose(self) -> None:
        """关闭底层连接池（应用关闭时调用）。"""
        if self._client is not None:
            await self._client.aclose()
            self._client = None

    # ---------------- 通用请求 ----------------

    async def _request(
        self,
        method: HttpMethod,
        path: str,
        *,
        json_body: Optional[dict[str, Any]] = None,
    ) -> dict[str, Any]:
        """发送一次回调请求并返回 Java 的统一响应体。

        失败时抛出 ``ApiError``；异常信息中不包含密钥与请求头细节（doc/安全沙箱设计.md §八）。
        """
        client = self._ensure_client()
        try:
            response = await client.request(method, path, json=json_body)
        except Exception as exc:  # noqa: BLE001 - 网络异常统一转为 ApiError，不回显堆栈
            logger.error("回调 Java 失败：%s %s（网络异常）", method, path)
            raise ApiError(ErrorCode.INTERNAL_ERROR, "服务器内部错误", http_status=502) from exc

        if response.status_code >= 400:
            logger.error("回调 Java 失败：%s %s → HTTP %s", method, path, response.status_code)
            raise ApiError(ErrorCode.INTERNAL_ERROR, "服务器内部错误", http_status=502)

        try:
            return response.json()
        except ValueError:
            # Java 侧返回了非 JSON，按统一响应体降级处理
            return {"code": ErrorCode.SUCCESS, "message": "成功", "data": None}

    # ---------------- 契约已定义请求体的回调 ----------------

    async def report_conversation(
        self,
        payload: CallbackConversationRequest | dict[str, Any],
    ) -> dict[str, Any]:
        """回调对话日志 → conversation_logs（文档 8.2）。"""
        body = _dump(payload)
        return await self._request("POST", f"{CALLBACK_PREFIX}/conversations", json_body=body)

    async def report_output(
        self,
        payload: CallbackOutputRequest | dict[str, Any],
    ) -> dict[str, Any]:
        """回调产出文件 → outputs（文档 9.3）。"""
        body = _dump(payload)
        return await self._request("POST", f"{CALLBACK_PREFIX}/outputs", json_body=body)

    async def report_notification(
        self,
        payload: CallbackNotificationRequest | dict[str, Any],
    ) -> dict[str, Any]:
        """回调系统通知 → notifications（文档 10.5）。"""
        body = _dump(payload)
        return await self._request("POST", f"{CALLBACK_PREFIX}/notifications", json_body=body)

    async def report_memory(
        self,
        payload: CallbackMemoryRequest | dict[str, Any],
    ) -> dict[str, Any]:
        """回调全局记忆 → global_memories（文档 11.7）。"""
        body = _dump(payload)
        return await self._request("POST", f"{CALLBACK_PREFIX}/memories", json_body=body)

    # ---------------- 契约未定义请求体的回调 ----------------

    async def report_task_status(self, task_id: int, body: dict[str, Any]) -> dict[str, Any]:
        """回调任务状态 → tasks（文档第十五节表 24）。

        TODO(P1)：契约未定义请求体字段（java-api.yaml L3125），联调补齐后改为强类型模型。
        """
        return await self._request("PUT", f"{CALLBACK_PREFIX}/tasks/{task_id}/status", json_body=body)

    async def report_task_step(self, task_id: int, body: dict[str, Any]) -> dict[str, Any]:
        """回调任务步骤 → task_steps（文档第十五节表 24）。

        TODO(P1)：契约未定义请求体字段（java-api.yaml L3128），联调补齐后改为强类型模型。
        """
        return await self._request("POST", f"{CALLBACK_PREFIX}/tasks/{task_id}/steps", json_body=body)


def _dump(payload: Any) -> dict[str, Any]:
    """把 pydantic 模型或 dict 统一转为可序列化 dict。"""
    if hasattr(payload, "model_dump"):
        return payload.model_dump(exclude_none=True)
    return dict(payload)


_client: Optional[JavaCallbackClient] = None


def get_java_callback_client() -> JavaCallbackClient:
    """获取进程内单例回调客户端。"""
    global _client
    if _client is None:
        _client = JavaCallbackClient()
    return _client


async def close_java_callback_client() -> None:
    """关闭单例回调客户端（应用关闭时调用）。"""
    global _client
    if _client is not None:
        await _client.aclose()
        _client = None


__all__ = [
    "CALLBACK_PREFIX",
    "JavaCallbackClient",
    "close_java_callback_client",
    "get_java_callback_client",
]