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
  - ``POST  /api/v1/callback/memories``                写 global_memories
  - ``POST  /api/v1/callback/messages``                写 agent_messages（M1-D 新增）
  - ``POST  /api/v1/callback/reports``                 写 work_reports（M1-F 新增）
  - ``POST  /api/v1/callback/usage``                   写 llm_usage（M1-G 新增）
  - ``POST  /api/v1/callback/events``                  批量写 task_events（WB-3b；WB-3d 复用）
  - securityScheme ``internalKey``：请求头 ``X-Internal-Key``
- ``doc/架构决策记录.md`` §5（边界铁律 1：业务表只有 Java 能写）/§8（D1 内部回调）、
  ``doc/安全沙箱设计.md`` §五（密钥只从环境变量读）与 §八（日志不打印密钥明文）

主要责任模块
------------
services 层；由 ``app/core/orchestrator.py`` 与 ``app/safety/sandbox_guard.py`` 的产出上报链路调用。

实现状态
--------
本客户端为**真实实现**（httpx 直连 Java）：
- 已定义回调均已 **强类型化**（模型见 ``app/schemas/callback.py``）；``tasks/status`` 与
  ``tasks/steps`` 的请求体已由 G0-3 在 java-api.yaml 补齐，对应
  ``CallbackTaskStatusRequest`` / ``CallbackTaskStepRequest``；
  M1-D 新增 ``messages``（``CallbackMessageRequest`` → ``agent_messages``）；
- 可靠性（P2 / **T22**）：``_request`` 内置**有限次指数退避重试** —— 1 次首发 + **3 次重试**，
  退避 **1s / 3s / 9s**（``base * factor**(n-1)``，factor=3）；失败打结构化日志
  （回调类型 / task_id / **request_id** / 状态码）；重试耗尽后落**死信文件**
  （``<settings.sandbox_output_path>/deadletter/callback-YYYY-MM-DD.jsonl``）并仍抛 ``ApiError``，
  调用方可决定是否补偿。
- 幂等（P2 / **T22**）：每次回调生成**唯一 ``request_id``** 注入请求体；
  **同一次逻辑回调的所有重试复用同一个值**，Java 侧据此去重（重复投递只落库一次）。
- 按 D38 / P1落地设计 §4.1，**不**引入 Redis Stream 或重量级并发/重试依赖（celery/arq 等）。
"""

from __future__ import annotations

import asyncio
import json
import logging
import uuid
from collections.abc import Mapping
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Awaitable, Callable, Literal, Optional

from app.core.config import settings
from app.schemas.callback import (
    CallbackConversationRequest,
    CallbackMemoryRequest,
    CallbackMessageRequest,
    CallbackNotificationRequest,
    CallbackOutputRequest,
    CallbackReportRequest,
    CallbackTaskStatusRequest,
    CallbackTaskStepRequest,
    CallbackToolResultRequest,
    CallbackUsageRequest,
    StepTag,
)
from app.schemas.common import ApiError, ErrorCode

logger = logging.getLogger(__name__)

#: 回调统一前缀（与 java-api.yaml 对齐）
CALLBACK_PREFIX = "/api/v1/callback"

#: 内部命令通道前缀（WB-8 delegate；X-Internal-Key 同一通道）
INTERNAL_PREFIX = "/api/v1/internal"

#: 回调最大尝试次数（含首次）：1 次首发 + **3 次重试**（T22 要求「退避重试 3 次」）
DEFAULT_MAX_ATTEMPTS = 4

#: 退避基准（秒）：第 n 次重试前等待 ``base * factor**(n-1)`` → 默认 **1s / 3s / 9s**
DEFAULT_RETRY_BASE_DELAY = 1.0

#: 退避倍数（T22 明确要求 1s / 3s / 9s，故倍数取 3 而非 2）
DEFAULT_RETRY_FACTOR = 3.0

#: 可重试的 HTTP 状态码（服务端错误 / 限流）；其余 4xx 为客户端错误，立即失败不重试
RETRIABLE_STATUS = frozenset({429, 500, 502, 503, 504})

#: 死信目录名（位于 ``settings.sandbox_output_path`` 之下；最终失败时落 JSONL）
DEAD_LETTER_DIRNAME = "deadletter"

#: R-12P：执行前 mandate 只读复核的超时（秒）。
#: 安全查询必须快速失败（fail-closed），不沿用回调的 10s 超时与 1/3/9 退避重试。
MANDATE_LOOKUP_TIMEOUT = 2.0

HttpMethod = Literal["GET", "POST", "PUT", "DELETE"]


class JavaCallbackClient:
    """Java 内部回调客户端（X-Internal-Key 鉴权，与用户侧 JWT 通道分离）。"""

    def __init__(
        self,
        base_url: Optional[str] = None,
        *,
        timeout: float = 10.0,
        max_attempts: int = DEFAULT_MAX_ATTEMPTS,
        retry_base_delay: float = DEFAULT_RETRY_BASE_DELAY,
        retry_factor: float = DEFAULT_RETRY_FACTOR,
    ) -> None:
        self._base_url = (base_url or settings.java_api_base_url).rstrip("/")
        self._timeout = timeout
        self._max_attempts = max(1, int(max_attempts))
        self._retry_base_delay = max(0.0, float(retry_base_delay))
        self._retry_factor = max(1.0, float(retry_factor))
        self._client: Any = None  # httpx.AsyncClient，惰性创建
        #: P5/V4：外部注入的本地 Effect 队列；未注入时保持旧行为（测试/旧环境不写盘）。
        self._effect_queue: Any = None

    def attach_effect_queue(self, queue: Any) -> None:
        """注入本地 Effect 队列（应用启动时调用；不注入则不落库）。"""
        self._effect_queue = queue

    def _resolve_effect_queue(self) -> Any:
        """取注入的队列；否则取**已初始化**的进程单例（未初始化返回 None）。"""
        if self._effect_queue is not None:
            return self._effect_queue
        from app.core.effects import get_effect_queue_if_ready

        return get_effect_queue_if_ready()

    # ---------------- 连接管理 ----------------

    def _ensure_client(self):
        """惰性创建 httpx.AsyncClient（避免在未安装 httpx 时导入即失败）。"""
        if self._client is None:
            try:
                # R-04：Java 内部端点走内部工厂（trust_env=False），
                # 不读取宿主 HTTP(S)_PROXY/NO_PROXY（异常 NO_PROXY 会让 httpx 构造阶段抛 InvalidURL）。
                from app.core.http import internal_async_client
            except ImportError as exc:  # pragma: no cover - 依赖缺失时的可读报错
                raise ApiError(
                    ErrorCode.INTERNAL_ERROR,
                    "服务器内部错误",
                    http_status=500,
                ) from exc
            self._client = internal_async_client(
                base_url=self._base_url,
                timeout=self._timeout,
                headers=self._auth_headers(),  # 首次调用占位；实际请求按路径选钥（见 _request）
            )
        return self._client

    def _domain_keys_configured(self) -> bool:
        """是否配置了任务/回调域密钥（安全加固 12.3；未配置时保持旧请求形状不增加 headers 参数）。"""
        def _secret(raw: Any) -> str:
            if raw is None:
                return ""
            getter = getattr(raw, "get_secret_value", None)
            if callable(getter):
                try:
                    return str(getter() or "").strip()
                except Exception:  # noqa: BLE001
                    return ""
            return str(raw).strip()

        return bool(
            _secret(getattr(settings, "internal_task_key", None))
            or _secret(getattr(settings, "internal_callback_key", None))
        )

    def _domain_request_headers(self, path: str) -> Optional[dict[str, str]]:
        """仅当配置域密钥时按路径返回覆盖头；兼容测试/旧部署的旧请求签名。"""
        if not self._domain_keys_configured():
            return None
        return self._auth_headers(path)

    def _auth_headers(self, path: str = "") -> dict[str, str]:
        """构造鉴权头；按目标路径选域密钥（Java 入站分域：callback / internal 任务域）。

        密钥只从环境变量读取，且绝不写入日志；域密钥未配置时回退主密钥。
        """
        try:
            domain = "task" if str(path or "").startswith(INTERNAL_PREFIX) else "callback"
            internal_key = settings.internal_key_for(domain)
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
        op: str = "callback",
        task_id: Optional[int] = None,
        inject_request_id: bool = True,
    ) -> dict[str, Any]:
        """发送回调请求并返回 Java 的统一响应体（带有限次指数退避重试 + 幂等键）。

        重试策略（T22）：网络异常与 HTTP ``RETRIABLE_STATUS``（429/5xx）视为可重试，最多
        ``self._max_attempts`` 次（默认 4 = 1 首发 + 3 重试），第 n 次重试前等待
        ``base * factor**(n-1)`` 秒（默认 **1s / 3s / 9s**）；其余 4xx 为客户端错误，
        立即失败不重试。失败日志为结构化字段（op / task_id / HTTP 状态或异常类型），
        **不含**密钥与请求头明文（doc/安全沙箱设计.md §八）。

        幂等（T22）：每次调用生成**唯一 ``request_id``** 并注入请求体（已存在则不覆盖），
        **同一次逻辑回调的所有重试共用同一个 request_id** —— Java 侧据此去重，
        重复投递只落库一次。

        死信（T22）：重试耗尽后，把该次回调写入 ``<output>/deadletter/callback-YYYY-MM-DD.jsonl``
        （best-effort，写失败只记日志、不影响抛错）。

        P5/V4（F4）：首发 HTTP **之前**先把 ``(method, path, body)`` 写入本地 Effect
        队列（key = 同一个 ``request_id``）；成功后 ``complete``，最终失败 ``mark_dead``。
        队列未注入/未初始化时保持旧行为。队列自身不做二次退避（1/3/9 已在本方法内完成）。

        Raises:
            ApiError: 重试耗尽或不可重试的失败；``http_status=502``，message 不泄露细节。
        """
        return await self._request_impl(
            method,
            path,
            json_body=json_body,
            op=op,
            task_id=task_id,
            record_effect=True,
            inject_request_id=inject_request_id,
        )

    async def _request_impl(
        self,
        method: HttpMethod,
        path: str,
        *,
        json_body: Optional[dict[str, Any]] = None,
        op: str = "callback",
        task_id: Optional[int] = None,
        record_effect: bool = True,
        inject_request_id: bool = True,
    ) -> dict[str, Any]:
        """``_request`` 的实现体；``record_effect=False`` 供 Effect 重放复用。

        重放时 ``json_body`` 里已带原始 ``request_id``（``_with_request_id`` 不覆盖），
        因此 Java 侧仍按同一幂等键去重；且不会再次 ``enqueue``（避免重放放大队列）。

        ``inject_request_id=False``：请求体**保持原样**（不注入 ``request_id``），
        用于契约 DTO 未声明该字段的端点（如 ``/callback/events``，其幂等键是
        每条的 ``event_id``）；Effect 队列的 key 仍是本次生成的 ``request_id``。
        """
        client = self._ensure_client()
        # 幂等键：同一次逻辑回调的重试必须复用同一个值，故在循环外生成一次。
        request_id = str(uuid.uuid4())
        body = _with_request_id(json_body, request_id) if inject_request_id else json_body

        # P5/V4：先入队再发（Outbox）。失败只 WARN，不阻断回调主链路。
        queue = self._resolve_effect_queue() if record_effect else None
        effect_key = request_id
        effect_generation: Optional[int] = None
        if queue is not None:
            try:
                _, effect_generation = await queue.enqueue(
                    "callback",
                    effect_key,
                    {"method": method, "path": path, "body": body},
                    quiet=False,
                )
            except Exception as exc:  # noqa: BLE001 - 队列不可用不拖垮回调
                logger.warning(
                    "Effect 回调入队失败（继续直发，不做持久化重放）："
                    "op=%s task_id=%s error=%s",
                    op, task_id, type(exc).__name__,
                )
                queue, effect_generation = None, None

        # R-07：直发路径不 claim（入队即发），用本队列实例的 owner 作为 dead 标记的
        # 租约守卫：期间若其他 worker 已 claim 成 running，mark_dead 会被拒绝。
        effect_owner = getattr(queue, "owner", None) if queue is not None else None

        last_status: Optional[int] = None
        last_exc: Optional[BaseException] = None

        for attempt in range(1, self._max_attempts + 1):
            request_kwargs: dict[str, Any] = {"json": body}
            domain_headers = self._domain_request_headers(path)
            if domain_headers is not None:
                request_kwargs["headers"] = domain_headers
            try:
                response = await client.request(method, path, **request_kwargs)
            except Exception as exc:  # noqa: BLE001 - 网络异常统一收敛，不回显堆栈
                last_exc, last_status = exc, None
            else:
                last_status = response.status_code
                if response.status_code < 400:
                    try:
                        result = response.json()
                    except ValueError as exc:
                        # 2xx 但非 JSON（网关/代理错误页等）不能当成功，按失败重试并最终进死信。
                        last_exc = exc
                    else:
                        code = result.get("code") if isinstance(result, dict) else None
                        if code in (0, ErrorCode.SUCCESS):
                            await self._complete_effect(queue, effect_key, effect_generation)
                            return result
                        if code is not None:
                            # HTTP 200 但统一响应体业务失败：不可静默吞掉，也不能判成功。
                            logger.error(
                                "回调 Java 业务失败：op=%s task_id=%s %s %s → code=%s message=%s",
                                op, task_id, method, path, code,
                                result.get("message") if isinstance(result, dict) else None,
                            )
                            await self._mark_dead_effect(
                                queue, effect_key, effect_generation,
                                f"business code={code}",
                                owner=effect_owner,
                            )
                            raise ApiError(
                                ErrorCode.INTERNAL_ERROR, "服务器内部错误", http_status=502
                            )
                        last_exc = ValueError("回调响应缺少统一响应码")
                elif response.status_code not in RETRIABLE_STATUS:
                    logger.error(
                        "回调 Java 失败（不可重试）：op=%s task_id=%s %s %s → HTTP %s",
                        op, task_id, method, path, response.status_code,
                    )
                    await self._mark_dead_effect(
                        queue, effect_key, effect_generation, f"HTTP {response.status_code}",
                        owner=effect_owner,
                    )
                    raise ApiError(ErrorCode.INTERNAL_ERROR, "服务器内部错误", http_status=502)

            if attempt < self._max_attempts:
                delay = self._retry_base_delay * (self._retry_factor ** (attempt - 1))
                logger.warning(
                    "回调 Java 失败，将重试：op=%s task_id=%s request_id=%s %s %s "
                    "attempt=%d/%d http_status=%s error=%s delay=%.2fs",
                    op, task_id, request_id, method, path, attempt, self._max_attempts,
                    last_status, type(last_exc).__name__ if last_exc else None, delay,
                )
                if delay > 0:
                    await asyncio.sleep(delay)

        logger.error(
            "回调 Java 失败（重试耗尽）：op=%s task_id=%s request_id=%s %s %s attempts=%d http_status=%s error=%s",
            op, task_id, request_id, method, path, self._max_attempts, last_status,
            type(last_exc).__name__ if last_exc else None,
        )
        _write_dead_letter(
            op=op, method=method, path=path, task_id=task_id, request_id=request_id,
            attempts=self._max_attempts, last_status=last_status,
            error=type(last_exc).__name__ if last_exc else None, body=body,
        )
        await self._mark_dead_effect(
            queue,
            effect_key,
            effect_generation,
            f"attempts={self._max_attempts} http_status={last_status} "
            f"error={type(last_exc).__name__ if last_exc else None}",
            owner=effect_owner,
        )
        raise ApiError(ErrorCode.INTERNAL_ERROR, "服务器内部错误", http_status=502) from last_exc

    @staticmethod
    async def _complete_effect(queue: Any, key: str, generation: Optional[int]) -> None:
        """成功回调后标记 effect 完成（best-effort，不改变回调结果）。"""
        if queue is None or generation is None:
            return
        try:
            await queue.complete("callback", key, generation)
        except Exception:  # noqa: BLE001 - 队列异常不得影响回调结果
            logger.warning("Effect 完成标记失败：key=%s", key, exc_info=True)

    @staticmethod
    async def _mark_dead_effect(
        queue: Any,
        key: str,
        generation: Optional[int],
        error: str,
        *,
        owner: Optional[str] = None,
    ) -> None:
        """最终失败后标记 effect 为 dead（best-effort）。

        R-07：``owner`` 是本队列实例的租约标识。直发路径没有 claim 该行（入队即发），
        但若期间其他 worker 已 claim 成 ``running``，``mark_dead`` 必须被 owner 守卫拒绝，
        不能把别人正在重放的行标死（否则迟到写入覆盖新持有者，§11.7）。
        """
        if queue is None or generation is None:
            return
        try:
            await queue.mark_dead("callback", key, generation, error, owner=owner)
        except Exception:  # noqa: BLE001 - 队列异常不得影响回调结果
            logger.warning("Effect 死信标记失败：key=%s", key, exc_info=True)

    # ---------------- 契约已定义请求体的回调 ----------------

    async def report_conversation(
        self,
        payload: CallbackConversationRequest | dict[str, Any],
    ) -> dict[str, Any]:
        """回调对话日志 → conversation_logs（文档 8.2）。"""
        body = _dump(payload)
        return await self._request(
            "POST", f"{CALLBACK_PREFIX}/conversations", json_body=body, op="conversations"
        )

    async def report_clarify_message(self, payload: dict[str, Any]) -> dict[str, Any]:
        """回调 clarify 卡/答案落库 → conversation_logs（WB-3b D7 / WB-3d 接线）。

        入参键集与契约 ``CallbackClarifyMessageRequest`` 一致：
        ``task_id / request_id / kind(card|answer) / card_id / round / content /
        decision_kind / resume_token_hash / slot_keys / assumption_note / metadata``。
        """
        body = _dump(payload)
        return await self._request(
            "POST",
            f"{CALLBACK_PREFIX}/clarify/messages",
            json_body=body,
            op="clarify_messages",
            task_id=payload.get("task_id"),
        )

    async def report_output(
        self,
        payload: CallbackOutputRequest | dict[str, Any],
    ) -> dict[str, Any]:
        """回调产出文件 → outputs（文档 9.3）。"""
        body = _dump(payload)
        return await self._request(
            "POST", f"{CALLBACK_PREFIX}/outputs", json_body=body, op="outputs"
        )

    async def report_notification(
        self,
        payload: CallbackNotificationRequest | dict[str, Any],
    ) -> dict[str, Any]:
        """回调系统通知 → notifications（文档 10.5）。"""
        body = _dump(payload)
        return await self._request(
            "POST", f"{CALLBACK_PREFIX}/notifications", json_body=body, op="notifications"
        )

    async def report_memory(
        self,
        payload: CallbackMemoryRequest | dict[str, Any],
    ) -> dict[str, Any]:
        """回调全局记忆 → global_memories（文档 11.7）。"""
        body = _dump(payload)
        return await self._request(
            "POST", f"{CALLBACK_PREFIX}/memories", json_body=body, op="memories"
        )

    async def report_learning_feedback(
        self,
        payload: dict[str, Any],
    ) -> dict[str, Any]:
        """回调记忆学习反馈 → memory_feedback / global_memories 效用（LA-1）。

        端点：``POST /api/v1/callback/learning/feedback``（X-Internal-Key）。
        body：``{task_id, run_id, agent_id, signal, items:[{memory_type, memory_id, delta}]}``；
        响应 ``data``：``{applied, rejected:[{memory_id, reason_code}]}``。
        """
        body = _dump(payload)
        return await self._request(
            "POST",
            f"{CALLBACK_PREFIX}/learning/feedback",
            json_body=body,
            op="learning_feedback",
            task_id=payload.get("task_id"),
        )

    async def report_memory_relations(
        self,
        payload: dict[str, Any],
    ) -> dict[str, Any]:
        """回调 Reflect relations → Java memory_relations（LA-13 可选图谱）。

        端点：``POST /api/v1/callback/learning/memory-relations``（X-Internal-Key）。
        body：``{task_id, run_id, user_id, agent_id, relations:[{subject, relation, object,
        source_memory_type, source_memory_id, confidence}]}``；
        响应 ``data``：``{applied, skipped, disabled}``。
        """
        body = _dump(payload)
        return await self._request(
            "POST",
            f"{CALLBACK_PREFIX}/learning/memory-relations",
            json_body=body,
            op="memory_relations",
            task_id=payload.get("task_id"),
        )

    async def expand_memory_relations(
        self,
        payload: dict[str, Any],
    ) -> dict[str, Any]:
        """查询 memory_relations 1 跳扩展候选（经 Java 读取，Python 不直连关系表）。

        端点：``POST /api/v1/callback/learning/memory-relations/expand``（X-Internal-Key）。
        body：``{user_id, agent_id, seeds:[{memory_type, memory_id}], memory_type_filter,
        top_k}``；响应 ``data``：``{candidates:[{memory_type, memory_id, score}], disabled}``。
        """
        body = _dump(payload)
        return await self._request(
            "POST",
            f"{CALLBACK_PREFIX}/learning/memory-relations/expand",
            json_body=body,
            op="memory_relations_expand",
        )

    async def report_reflect_proposals(
        self,
        payload: dict[str, Any],
    ) -> dict[str, Any]:
        """回调 Reflect next_actions 提案 → Autonomy Inbox（LA-14）。

        端点：``POST /api/v1/callback/learning/autonomy-proposals``（X-Internal-Key）。
        body：``{task_id, run_id, user_id, agent_id, actions:[{title, description}]}``；
        响应 ``data``：``{created, skipped, disabled, reason}``。
        """
        body = _dump(payload)
        return await self._request(
            "POST",
            f"{CALLBACK_PREFIX}/learning/autonomy-proposals",
            json_body=body,
            op="reflect_autonomy_proposals",
            task_id=payload.get("task_id"),
        )

    async def report_skill_draft(self, payload: dict[str, Any]) -> dict[str, Any]:
        """回调技能草案 → skill_drafts(pending)（LA-3 / LA-12）。

        端点：``POST /api/v1/callback/skill-drafts``（X-Internal-Key）。
        body：``{task_id, run_id, user_id, agent_id, name, description, trigger_text,
        workflow, constraints, required_tools, evidence_task_ids}``；
        响应 ``data`` 为新建草案 id（或 ``{id, status}``）。
        """
        body = _dump(payload)
        return await self._request(
            "POST",
            f"{CALLBACK_PREFIX}/skill-drafts",
            json_body=body,
            op="skill_draft",
            task_id=payload.get("task_id"),
        )

    async def report_message(
        self,
        payload: CallbackMessageRequest | dict[str, Any],
    ) -> dict[str, Any]:
        """回调通信审计消息 → agent_messages（M1-D，java-api.yaml#CallbackMessageRequest）。

        入参按契约 ``CallbackMessageRequest``（``message_type`` 必填）；
        也可直接传入 ``AgentMessage.to_callback_payload()`` 的结果（dict）。
        """
        body = _dump(payload)
        return await self._request(
            "POST", f"{CALLBACK_PREFIX}/messages", json_body=body, op="messages"
        )

    async def report_work_report(
        self,
        payload: CallbackReportRequest | dict[str, Any],
    ) -> dict[str, Any]:
        """回调结构化工作报告 → work_reports（M1-F，java-api.yaml#CallbackReportRequest）。

        业务 Agent 完成并提交结构化报告时调用；报告含交付物/结论/证据/未决问题等，
        由 Java 落 ``work_reports``（业务表只有 Java 能写）。**证据来源必须保留**。
        """
        body = _dump(payload)
        return await self._request(
            "POST", f"{CALLBACK_PREFIX}/reports", json_body=body, op="reports"
        )

    async def register_tool_permission(
        self,
        *,
        task_id: int,
        approval_task_id: int,
        request_id: str,
        user_id: int,
        agent_id: int,
        run_id: str,
        tool: str,
        risk: str,
        args: dict[str, Any],
        args_hash: str,
        policy_version: str,
        workspace_path: str = "",
        reason: Optional[str] = None,
        expires_in: int = 120,
        step_order: Optional[int] = None,
        tool_call_id: Optional[str] = None,
        reason_code: Optional[str] = None,
    ) -> dict[str, Any]:
        """V2-A1：在发 WS ``tool_permission_request`` **之前**把审批请求注册到 Java。

        端点：``POST /api/v1/internal/tool-permissions``（X-Internal-Key）。
        Java 校验 task/approval_task/run/user/agent 归属后按
        ``(approval_task_id, request_id)`` 幂等写入 ``requested``；重复注册返回首次结果，
        不覆盖 args_hash/policy_version。

        Python 侧要求「注册成功才弹可批准面板」：任何失败都由调用方按 deny
        （``approval_unavailable``）处理，不把未经持久化的审批暴露给用户。
        传输重试沿用 ``_request`` 的既有退避与死信策略；注册本身按 request_id 幂等，
        重试安全。
        """
        body: dict[str, Any] = {
            "request_id": request_id,
            "task_id": task_id,
            "approval_task_id": approval_task_id,
            "user_id": user_id,
            "agent_id": agent_id,
            "run_id": run_id,
            "tool": tool,
            "risk": risk,
            "args": args,
            "args_hash": args_hash,
            "policy_version": policy_version,
            "workspace_path": workspace_path,
            "expires_in": expires_in,
        }
        if reason is not None:
            body["reason"] = reason
        if step_order is not None:
            body["step_order"] = step_order
        if tool_call_id is not None:
            body["tool_call_id"] = tool_call_id
        if reason_code is not None:
            # R-03P：注册时已能确定的原因码（user/timeout/no_approver/unavailable/policy/
            # no_context）；不传 → Java 落 NULL，用户拒绝/超时由 Java 自行补写（COALESCE）。
            body["reason_code"] = reason_code
        return await self._request(
            "POST",
            f"{INTERNAL_PREFIX}/tool-permissions",
            json_body=body,
            op="permission_register",
            task_id=approval_task_id,
            # request_id 已是 Python 的审批主键，保持原样，不注入随机幂等键。
            inject_request_id=False,
        )

    async def delegate_subtask(
        self,
        parent_task_id: int,
        payload: dict[str, Any],
    ) -> dict[str, Any]:
        """内部 delegate：父 Agent 请求 Java 建**一个**子 run（WB-8 / L1-C3）。

        走 ``POST /api/v1/internal/tasks/{task_id}/delegate``（与回调同一
        ``X-Internal-Key`` 通道，头部由 ``_auth_headers`` 统一注入）。Python **不直写**
        ``tasks`` 表（ADR §5）；Java 在同一事务内建 child task + run + 收窄 Mandate，
        返回 ``accepted/task_id/agent_run_id/status/reason_code/agent_config`` 等。

        返回值是 Java 统一响应体里的 ``data`` 字段（已解包）；``accepted=false`` 是
        **正常业务拒绝**（HTTP 200），不抛异常，由调用方决定如何回灌给父 Agent。
        传输/协议错误仍按 ``_request`` 的既有重试与死信策略抛 ``ApiError``（不掩盖）。

        Raises:
            ApiError: 重试耗尽/不可重试失败，或 Java 响应缺少 ``data`` 对象。
        """
        body = _dump(payload)
        result = await self._request(
            "POST",
            f"{INTERNAL_PREFIX}/tasks/{parent_task_id}/delegate",
            json_body=body,
            op="delegate",
            task_id=parent_task_id,
        )
        data = result.get("data") if isinstance(result, dict) else None
        if not isinstance(data, dict):
            # 契约要求拒绝也返回 accepted=false 对象；缺 data 视为协议破例，不回显响应体
            logger.error("delegate 响应缺少 data 对象：parent_task_id=%s", parent_task_id)
            raise ApiError(ErrorCode.INTERNAL_ERROR, "服务器内部错误", http_status=502)
        return data

    async def get_task_mandate(self, task_id: int, mandate_id: int) -> dict[str, Any]:
        """R-12P：只读查询 Java 侧 mandate 状态（内部通道 + ``X-Internal-Key``）。

        端点：``GET /api/v1/internal/tasks/{task_id}/mandates/{mandate_id}``
        （R-12J 冻结；响应 ``data`` 含 ``active/revoked/policy_version/scope/revoked_at``）。

        与业务回调的区别（刻意不复用 ``_request``）：
        - **不重试**：执行前安全校验必须快速失败，5xx/网络错误直接交给调用方
          fail-closed，不做 1/3/9 退避；
        - **不写 Effect 队列/死信**：只读查询没有补偿价值，也不应放大本地队列；
        - **单请求超时 2s**（:data:`MANDATE_LOOKUP_TIMEOUT`），不沿用回调的 10s。
        复用同一 ``httpx.AsyncClient``（``base_url`` + 鉴权头）与内部通道前缀。

        Returns:
            Java 统一响应体的 ``data`` 字段（dict）。

        Raises:
            ApiError: 任一非 2xx（404/401/5xx）、超时、网络错误、响应缺 ``data``
                或 ``code != 200``。调用方必须按无效授权 fail-closed。
        """
        try:
            tid = int(task_id)
            mid = int(mandate_id)
        except (TypeError, ValueError) as exc:
            raise ApiError(ErrorCode.PARAM_INVALID, "任务或授权 ID 非法", http_status=400) from exc
        if tid <= 0 or mid <= 0:
            raise ApiError(ErrorCode.PARAM_INVALID, "任务或授权 ID 非法", http_status=400)

        client = self._ensure_client()
        path = f"{INTERNAL_PREFIX}/tasks/{tid}/mandates/{mid}"
        mandate_headers = self._domain_request_headers(path)
        try:
            if mandate_headers is None:
                response = await client.request("GET", path, timeout=MANDATE_LOOKUP_TIMEOUT)
            else:
                response = await client.request(
                    "GET", path, headers=mandate_headers, timeout=MANDATE_LOOKUP_TIMEOUT
                )
        except Exception as exc:  # noqa: BLE001 - 网络/超时统一收敛为 fail-closed
            logger.warning(
                "mandate 查询失败（网络/超时）：task_id=%s mandate_id=%s error=%s",
                tid, mid, type(exc).__name__,
            )
            raise ApiError(ErrorCode.INTERNAL_ERROR, "服务器内部错误", http_status=502) from exc

        status = int(getattr(response, "status_code", 0) or 0)
        if status < 200 or status >= 300:
            # 401（key 错/缺失）、404（不存在/跨任务/伪造）、5xx 一律失败；
            # 不按状态码区分对外语义，避免被用来枚举 mandate。
            logger.warning(
                "mandate 查询失败：task_id=%s mandate_id=%s HTTP %s", tid, mid, status
            )
            raise ApiError(ErrorCode.INTERNAL_ERROR, "服务器内部错误", http_status=502)

        try:
            body = response.json()
        except ValueError as exc:
            logger.warning(
                "mandate 查询响应非 JSON：task_id=%s mandate_id=%s", tid, mid
            )
            raise ApiError(ErrorCode.INTERNAL_ERROR, "服务器内部错误", http_status=502) from exc

        if not isinstance(body, dict):
            raise ApiError(ErrorCode.INTERNAL_ERROR, "服务器内部错误", http_status=502)
        code = body.get("code")
        if code is not None and str(code) != str(ErrorCode.SUCCESS):
            logger.warning(
                "mandate 查询业务码非成功：task_id=%s mandate_id=%s code=%s",
                tid, mid, code,
            )
            raise ApiError(ErrorCode.INTERNAL_ERROR, "服务器内部错误", http_status=502)
        data = body.get("data")
        if not isinstance(data, dict):
            logger.warning(
                "mandate 查询响应缺少 data 对象：task_id=%s mandate_id=%s", tid, mid
            )
            raise ApiError(ErrorCode.INTERNAL_ERROR, "服务器内部错误", http_status=502)
        return data

    async def get_recovery_status(self, recovery_id: str) -> Optional[dict[str, Any]]:
        """只读查询恢复状态（H3-04 pre-start 重放前复核）。

        端点：``GET /api/v1/internal/recovery/{recovery_id}``。与 mandate 查询同口径：
        **不重试/不写 Effect**、单请求 3s 超时；任何失败返回 ``None``（调用方跳过重放，
        fail-closed，绝不因状态未知而重复发卡）。
        """
        token = str(recovery_id or "").strip()
        if not token or len(token) > 64:
            return None
        client = self._ensure_client()
        path = f"{INTERNAL_PREFIX}/recovery/{token}"
        probe_headers = self._domain_request_headers(path)
        try:
            if probe_headers is None:
                response = await client.request("GET", path, timeout=3.0)
            else:
                response = await client.request(
                    "GET", path, headers=probe_headers, timeout=3.0
                )
        except Exception as exc:  # noqa: BLE001 - 状态未知按 fail-closed 处理
            logger.warning(
                "恢复状态查询失败（网络/超时）：recovery_id=%s error=%s",
                token, type(exc).__name__,
            )
            return None
        if int(getattr(response, "status_code", 0) or 0) < 200 or \
                int(getattr(response, "status_code", 0) or 0) >= 300:
            logger.warning(
                "恢复状态查询非成功：recovery_id=%s HTTP %s",
                token, getattr(response, "status_code", None),
            )
            return None
        try:
            body = response.json()
        except ValueError:
            return None
        if not isinstance(body, dict):
            return None
        data = body.get("data")
        return data if isinstance(data, dict) else None

    async def report_usage(
        self,
        payload: CallbackUsageRequest | dict[str, Any],
        *,
        run_id: Optional[str] = None,
        usage_metadata: Any = None,
    ) -> dict[str, Any]:
        """回调成本统计 → llm_usage（M1-G，java-api.yaml#CallbackUsageRequest）。

        采集 LLM / 通信 / 缓存用量后回调落库。**模型未提供 usage 时 ``is_estimated`` 必须
        为 ``True``，不得伪装为实测**（M1-G 已知陷阱①）——由调用方在载荷中如实设置。

        R-07（Harness §9.1）在既有载荷上补齐 run 维度与 cache 字段：
        - ``run_id``：显式入参优先，其次取载荷里的值；都没有则 null。
        - ``cached_input_tokens`` / ``cache_creation_input_tokens``：从
          ``usage_metadata.input_token_details`` 解析（也可由载荷显式给出）；
          缺失 → **null，绝不写 0**（0 会污染成本报表）。
        - ``cache_report_status``：reported / not_reported / unsupported；
          有任一 cache 读数 → reported，否则 not_reported（未知不等于 0）。
        - ``tool_cache_hits``：工具结果缓存统计（H4），本卡恒 null；
          与旧 ``cache_hits``（NOT NULL DEFAULT 0）口径不混用。
        """
        body = _enrich_usage_payload(
            _dump(payload), run_id=run_id, usage_metadata=usage_metadata
        )
        return await self._request(
            "POST", f"{CALLBACK_PREFIX}/usage", json_body=body, op="usage"
        )

    # ---------------- 任务状态 / 步骤回调（强类型，G0-3 契约已补齐） ----------------

    async def report_task_status(
        self,
        task_id: int,
        *,
        status: str,
        result_summary: Optional[str] = None,
        error_message: Optional[str] = None,
        retry_count: Optional[int] = None,
        started_at: Optional[str] = None,
        completed_at: Optional[str] = None,
        budget_exceeded: Optional[bool] = None,
        run_id: Optional[str] = None,
    ) -> dict[str, Any]:
        """回调任务状态 → tasks（文档第十五节表 24）。

        入参**按契约 ``CallbackTaskStatusRequest`` 字段命名**（强类型模型在方法内构造
        并校验枚举），与 ``orchestrator``（T6）的关键字调用形式一致。

        P5/V2：``run_id`` 随状态回调下发，Java 据此定位 ``task_runs`` 对应 run。
        """
        payload = CallbackTaskStatusRequest(
            status=status,
            run_id=run_id,
            result_summary=result_summary,
            error_message=error_message,
            retry_count=retry_count,
            started_at=started_at,
            completed_at=completed_at,
            budget_exceeded=budget_exceeded,
        )
        return await self._request(
            "PUT",
            f"{CALLBACK_PREFIX}/tasks/{task_id}/status",
            json_body=_dump(payload),
            op="task_status",
            task_id=task_id,
        )

    async def report_run_heartbeat(
        self,
        task_id: int,
        run_id: str,
        *,
        host: Optional[str] = None,
    ) -> dict[str, Any]:
        """回调运行心跳 → ``task_runs.heartbeat_at``（P5/V2，T0-2a）。

        端点：``PUT /api/v1/callback/tasks/{task_id}/runs/{run_id}/heartbeat``；
        请求体可选 ``{heartbeat_at?, host?}``（本方法只带 ``host``，缺省省略）。
        复用 ``_request`` 的有限次指数退避重试与死信，不另写重试逻辑。
        """
        body: dict[str, Any] = {}
        if host is not None:
            body["host"] = host
        return await self._request(
            "PUT",
            f"{CALLBACK_PREFIX}/tasks/{task_id}/runs/{run_id}/heartbeat",
            json_body=body,
            op="run_heartbeat",
            task_id=task_id,
        )

    async def report_task_plan(
        self,
        task_id: int,
        steps: list[dict[str, Any]],
    ) -> dict[str, Any]:
        """回调已生成的计划步骤 → tasks.plan_steps（plan 模式）。

        为什么单独一个回调：计划此前只出现在 WebSocket ``plan_review`` 事件里，
        刷新页面就没了 —— 任务详情只剩"执行工具 file_read"这类日志，
        看不到"原本打算做什么"。落库后计划才是可回看的。

        空列表表示"生成失败/无计划"，Java 侧存 null。
        """
        return await self._request(
            "PUT",
            f"{CALLBACK_PREFIX}/tasks/{task_id}/plan",
            json_body={"steps": steps},
            op="task_plan",
            task_id=task_id,
        )

    async def report_task_plan_progress(
        self,
        task_id: int,
        *,
        run_id: Optional[str],
        steps: list[dict[str, Any]],
    ) -> dict[str, Any]:
        """回调「计划 vs 实际」对账快照 → ``task_plan_steps``（R-02J2 补口）。

        端点：``POST /api/v1/callback/tasks/{task_id}/plan-progress``（X-Internal-Key）；
        请求体冻结为 ``{run_id, steps:[{order, description?, tool?, status,
        evidence_step_order?}]}``（``inject_request_id=False``，不塞额外键）。
        Java 按 ``(task_id, run_id, step_order)`` 幂等 upsert，因此调用方可整份快照重报；
        ``run_id`` 为 None 表示 legacy（唯一键对 NULL 不判重），调用方应跳过而不是伪造。

        失败语义与其它回调一致（重试/死信后抛 ``ApiError``）；是否吞掉由调用方按
        best-effort 决定（``orchestrator._report_plan_progress`` 只 WARN）。
        """
        return await self._request(
            "POST",
            f"{CALLBACK_PREFIX}/tasks/{task_id}/plan-progress",
            json_body={"run_id": run_id, "steps": steps},
            op="task_plan_progress",
            task_id=task_id,
            inject_request_id=False,
        )

    async def report_task_step(
        self,
        task_id: int,
        *,
        step_order: int,
        description: str,
        status: str,
        run_id: Optional[str] = None,
        parent_step_id: Optional[int] = None,
        step_type: Optional[str] = None,
        tool_used: Optional[str] = None,
        tags: Optional[list[StepTag]] = None,
        input_params: Optional[dict[str, Any]] = None,
        output_result: Optional[str] = None,
        duration_ms: Optional[int] = None,
    ) -> dict[str, Any]:
        """回调任务步骤 → task_steps（文档第十五节表 24）。

        入参**按契约 ``CallbackTaskStepRequest`` 字段命名**（强类型模型在方法内构造
        并校验枚举），与 ``orchestrator``（T6）的关键字调用形式一致。

        P2.7 起支持分层与可视化：``parent_step_id``（嵌套父步骤）、``step_type``
        （search/action/subaction/deadend/running/finish）、``tags``（文件/来源标签）。

        ``run_id``（WB-4 收口补口）：步骤事件写入 ``task_events.run_id``，缺失时 Java
        保持 NULL（legacy 兼容）；该字段不影响 ``task_steps`` 行本身。
        """
        payload = CallbackTaskStepRequest(
            step_order=step_order,
            run_id=run_id,
            parent_step_id=parent_step_id,
            description=description,
            step_type=step_type,
            status=status,
            tool_used=tool_used,
            tags=tags,
            input_params=input_params,
            output_result=output_result,
            duration_ms=duration_ms,
        )
        return await self._request(
            "POST",
            f"{CALLBACK_PREFIX}/tasks/{task_id}/steps",
            json_body=_dump(payload),
            op="task_step",
            task_id=task_id,
        )

    async def report_tool_result(
        self,
        task_id: int,
        *,
        step_order: int,
        tool: str,
        tool_call_id: str,
        status: str,
        content: Optional[str] = None,
        message: Optional[str] = None,
        char_count: Optional[int] = None,
        source_truncated: Optional[bool] = None,
        run_id: Optional[str] = None,
        duration_ms: Optional[int] = None,
    ) -> Optional[int]:
        """回调工具结果原文 → tool_result_events（P6/A1，只追加）。

        返回 Java 给的账本行 ``id``（折叠脚注据此引用原文）；Java 未回 ``data`` 时返回 ``None``。

        幂等与重试语义与其它回调一致：``_request`` 生成一次 ``request_id`` 并让所有重试共用，
        先入本地 Effect 队列再发（Outbox），因此「Java 暂时不可达」不会丢原文——
        回调会随 Effect 重放补齐；但重放成功前调用方拿到的是 ``None``，
        折叠脚注据此如实写「未入账」，不冒充已经可查。
        """
        payload = CallbackToolResultRequest(
            run_id=run_id,
            step_order=step_order,
            tool=tool,
            tool_call_id=tool_call_id,
            status=status,  # 非法取值由 pydantic 在构造处拒掉（不写脏值）
            message=message,
            content=content,
            char_count=char_count,
            source_truncated=source_truncated,
            duration_ms=duration_ms,
        )
        response = await self._request(
            "POST",
            f"{CALLBACK_PREFIX}/tasks/{task_id}/tool-results",
            json_body=_dump(payload),
            op="tool_result",
            task_id=task_id,
        )
        data = (response or {}).get("data")
        return int(data) if isinstance(data, (int, str)) and str(data).isdigit() else None

    # ---------------- canonical 语义事件（WB-3b 端点；WB-3d 复用） ----------------

    async def report_events(
        self,
        events: list[dict[str, Any]],
        *,
        mode: Optional[str] = None,
    ) -> dict[str, Any]:
        """批量上报 canonical 事件 → task_events（WB-3b / AG-6）。

        端点：``POST /api/v1/callback/events``；请求体 ``{mode?, events:[...]}``
        （字段名 snake_case，与全局 Jackson 策略一致）。批量约束由 Java 校验：
        ≤64 条、单条 payload ≤16KB、整批 ≤256KB；超限拒绝，不静默截断。

        - ``mode="critical"``（Java 缺省）：单批单事务、全有或全无；
        - ``mode="best_effort"``：逐事件独立事务，仅允许非关键事件。

        幂等：每条事件带稳定的 ``event_id``（``evt-<32hex>``），重复投递返回
        duplicate，不重复落库。请求体保持契约 DTO 原形（**不注入** ``request_id``，
        ``CallbackEventBatchRequest`` 未声明该字段）；Effect 队列仍以内部
        ``request_id`` 为 key，重放时按 ``event_id`` 幂等。

        Raises:
            ApiError: 重试耗尽或不可重试失败（与其它回调同一失败语义，含死信）。
        """
        if not events:
            raise ValueError("events 不能为空")
        body: dict[str, Any] = {"events": [dict(event) for event in events]}
        if mode:
            body["mode"] = str(mode)
        return await self._request(
            "POST",
            f"{CALLBACK_PREFIX}/events",
            json_body=body,
            op="events",
            inject_request_id=False,
        )


def _dump(payload: Any) -> dict[str, Any]:
    """把 pydantic 模型或 dict 统一转为可序列化 dict。"""
    if hasattr(payload, "model_dump"):
        return payload.model_dump(exclude_none=True)
    return dict(payload)


#: ``cache_report_status`` 契约取值（R-07 / Harness §9.1；java-api.yaml additive）
CACHE_REPORT_STATUS_VALUES = frozenset({"reported", "not_reported", "unsupported"})


def _first_not_none(*values: Any) -> Any:
    """返回第一个非 None 值（用于多字段名的供应商差异兼容）。"""
    for value in values:
        if value is not None:
            return value
    return None


def _as_optional_int(value: Any) -> Optional[int]:
    """宽松转 int；``None``/不可转 → ``None``（**不得把未知当 0**）。"""
    if value is None or isinstance(value, bool):
        return None
    try:
        return int(value)
    except (TypeError, ValueError):
        return None


def _cache_read_value(payload: Mapping[str, Any]) -> Any:
    """从 usage 明细/元数据里找 cache_read（兼容 tier 前缀键）；缺失返回 None。"""
    for key, value in payload.items():
        if not isinstance(key, str):
            continue
        lowered = key.lower()
        if lowered in {"cache_read", "cache_read_input_tokens"} or lowered.endswith(
            "_cache_read"
        ):
            return value
    return None


def _cache_creation_value(payload: Mapping[str, Any]) -> Any:
    """从 usage 明细/元数据里找 cache_creation（兼容 tier 前缀键）；缺失返回 None。"""
    for key, value in payload.items():
        if not isinstance(key, str):
            continue
        lowered = key.lower()
        if lowered in {"cache_creation", "cache_creation_input_tokens"} or lowered.endswith(
            "_cache_creation"
        ):
            return value
    return None


def _enrich_usage_payload(
    body: dict[str, Any],
    *,
    run_id: Optional[str] = None,
    usage_metadata: Any = None,
) -> dict[str, Any]:
    """补齐 ``llm_usage`` 的 run 维度与 cache 字段（R-07 / Harness §9.1）。

    - ``cached_input_tokens`` / ``cache_creation_input_tokens`` 缺失 → ``None``
      （JSON null；**绝不写 0**，0 是实测值，未知不能伪装成 0）；
    - 供应商差异经 ``usage_metadata.input_token_details.cached_tokens`` 解析，
      兼容 ``cache_creation`` / 顶层 ``cache_creation_input_tokens``；
    - ``cache_report_status``：有读数 → reported，否则 not_reported（显式 unsupported 保留）；
    - ``tool_cache_hits`` 属 H4 工具结果缓存，本卡恒 NULL，与旧 ``cache_hits`` 不混用。
    """
    merged = dict(body)
    # ``usage_metadata`` 只是解析来源，不论是否另传 kwarg 都不原样发给 Java。
    body_meta = merged.pop("usage_metadata", None)
    meta = usage_metadata if usage_metadata is not None else body_meta
    cached = merged.get("cached_input_tokens")
    creation = merged.get("cache_creation_input_tokens")
    if isinstance(meta, Mapping):
        raw_details = meta.get("input_token_details")
        details = raw_details if isinstance(raw_details, Mapping) else {}
        if cached is None:
            # LangChain/供应商差异：既有 cached_tokens，也有 input_token_details.cache_read，
            # 以及带 service-tier 前缀的 *cache_read；全部按同一语义读取。
            cached = _first_not_none(
                _cache_read_value(details),
                _cache_read_value(meta),
                details.get("cached_tokens"),
                meta.get("cached_input_tokens"),
            )
        if creation is None:
            creation = _first_not_none(
                details.get("cache_creation_input_tokens"),
                details.get("cache_creation"),
                _cache_creation_value(details),
                meta.get("cache_creation_input_tokens"),
                _cache_creation_value(meta),
            )
    merged["cached_input_tokens"] = _as_optional_int(cached)
    merged["cache_creation_input_tokens"] = _as_optional_int(creation)
    if merged.get("run_id") is None and run_id is not None:
        merged["run_id"] = run_id
    merged.setdefault("run_id", None)
    status = str(merged.get("cache_report_status") or "").strip()
    if status not in CACHE_REPORT_STATUS_VALUES:
        status = (
            "reported"
            if (
                merged["cached_input_tokens"] is not None
                or merged["cache_creation_input_tokens"] is not None
            )
            else "not_reported"
        )
    merged["cache_report_status"] = status
    merged.setdefault("tool_cache_hits", None)
    return merged


def _with_request_id(
    body: Optional[dict[str, Any]], request_id: str
) -> Optional[dict[str, Any]]:
    """把幂等键注入请求体（**已存在则不覆盖**；``None`` 体原样返回）。

    注入到 dict 而非逐个 pydantic 模型，可覆盖全部 9 个回调入口，
    且不要求每个模型都声明该字段（契约里它是可选字段）。
    """
    if body is None:
        return None
    if body.get("request_id"):
        return body
    merged = dict(body)
    merged["request_id"] = request_id
    return merged


def _dead_letter_dir() -> Path:
    """死信目录：``<settings.sandbox_output_path>/deadletter``。"""
    return Path(settings.sandbox_output_path) / DEAD_LETTER_DIRNAME


def _write_dead_letter(
    *,
    op: str,
    method: str,
    path: str,
    task_id: Optional[int],
    request_id: str,
    attempts: int,
    last_status: Optional[int],
    error: Optional[str],
    body: Optional[dict[str, Any]],
) -> None:
    """重试耗尽后落死信（JSONL，按天分文件）。

    best-effort：任何异常只记日志，**不影响**向上抛 ``ApiError``（死信是补充手段，
    不是主链路）。载荷为业务回调体，**不含** ``X-Internal-Key`` 等鉴权信息。
    """
    try:
        directory = _dead_letter_dir()
        directory.mkdir(parents=True, exist_ok=True)
        stamp = datetime.now(timezone.utc).strftime("%Y-%m-%d")
        record = {
            "at": datetime.now(timezone.utc).isoformat(),
            "op": op,
            "method": method,
            "path": path,
            "task_id": task_id,
            "request_id": request_id,
            "attempts": attempts,
            "last_status": last_status,
            "error": error,
            "body": body,
        }
        with (directory / f"callback-{stamp}.jsonl").open("a", encoding="utf-8") as fh:
            fh.write(json.dumps(record, ensure_ascii=False) + "\n")
        logger.warning(
            "回调失败已落死信：op=%s request_id=%s file=%s",
            op, request_id, directory / f"callback-{stamp}.jsonl",
        )
    except Exception as exc:  # noqa: BLE001 - 死信写入失败不得影响主流程
        logger.error("死信写入失败（不影响回调结果）：op=%s error=%s", op, type(exc).__name__)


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


def build_callback_effect_handler(
    client: Optional[JavaCallbackClient] = None,
) -> Callable[[dict[str, Any]], Awaitable[None]]:
    """构造 Effect 队列的 ``callback`` 重放 handler（P5/V4）。

    重放走 ``_request_impl(record_effect=False)``：复用入队时已写入的 ``request_id``
    与原始 ``(method, path, body)``，仍执行同一 1/3/9 循环与死信，但**不会再次入队**。
    """
    async def _handle(payload: dict[str, Any]) -> None:
        target = client or get_java_callback_client()
        method = payload["method"]
        path = str(payload["path"])
        body = payload.get("body")
        if body is not None and not isinstance(body, dict):
            raise TypeError("callback effect payload.body 必须是 dict 或 null")
        await target._request_impl(
            method,  # type: ignore[arg-type] - 入队时已限定为 HttpMethod
            path,
            json_body=body,
            op="callback_replay",
            record_effect=False,
        )

    return _handle


__all__ = [
    "CALLBACK_PREFIX",
    "JavaCallbackClient",
    "build_callback_effect_handler",
    "close_java_callback_client",
    "get_java_callback_client",
]