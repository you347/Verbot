"""本文件用途
------------
K-A12（AA-12）：Java ``agent_outbox`` 内部客户端 + 投递器（dispatcher）。

proactive 任务回顾在开关 ``proactive_use_outbox=true`` 时不再直接发 DayMind/WS，
而是先写入 Java internal outbox（``POST /api/v1/internal/outbox/messages``，
``dedupe_key`` 稳定），由本模块的 dispatcher 轮询到期消息后**按 channel 路由**投递：
``daymind`` → DayMind 提醒，``ws``/``tauri`` → WebSocket 通知，``inbox`` → in-app
收件箱（无外部传输）。成功 ``mark-sent``、失败 ``mark-failed``（退避/死信由 Java），
过期消息丢弃。

K-01 硬约束：**一个 sender 只投自己声明的 channel**，不做 DayMind→WS 之类的跨渠道
回退（不同渠道实现隔离，失败按渠道熔断，见 ``ChannelHealth``）；渠道未知直接转死信。

依据契约
--------
- ``contracts/openapi/java-api.yaml``（K-C 冻结）：
  - ``POST /api/v1/internal/outbox/messages``        入队（按 dedupe_key 幂等）
  - ``GET  /api/v1/internal/outbox?status=&limit=``  到期消息查询（默认 pending）
  - ``POST /api/v1/internal/outbox/{id}/mark-sent``  成功回写（幂等）
  - ``POST /api/v1/internal/outbox/{id}/mark-failed``失败回写（attempts/退避/死信）
  - 安全方案 ``internalKey``：请求头 ``X-Internal-Key``
- ``doc/电子规划/ag/design/R-Batch4-AA-Kernel-规划.md`` §2.4/§3/§5
- ``doc/电子规划/ag/cards/K-A12-PROACTIVE-OUTBOX.md``

边界
----
- 只调用 Java internal 端点，不直连 DB、不改任务语义。
- ``title/body`` 是用户可见内容，**只**放 outbox 请求体；日志只记录 id/计数/状态，
  不打印正文、标题或密钥。
- 时间格式：契约 DTO 是 Java ``LocalDateTime``（无时区）。发往 Java 的
  ``next_attempt_at/expires_at`` 统一转为**本机时区 naive ISO**；解析 Java 返回值时
  同样把 naive 时间按本机时区解释（同机部署下与 JVM 默认时区一致）。

实现状态
--------
真实客户端 + 真实投递循环；单测使用 fake client/发送器，不依赖 Java/DayMind/WS。
"""

from __future__ import annotations

import asyncio
import hashlib
import logging
import re
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from typing import Any, Callable, Iterable, Optional, Protocol

from app.core.config import settings
from app.schemas.common import ErrorCode

logger = logging.getLogger(__name__)

#: 内部 outbox 前缀（与 java-api.yaml 对齐）
INTERNAL_OUTBOX_PREFIX = "/api/v1/internal/outbox"

#: 单次轮询上限（契约 limit 1..100）
DEFAULT_LIST_LIMIT = 20
MAX_LIST_LIMIT = 100

#: 客户端传输尝试次数（1 首发 + 1 重试；业务重试/退避/死信由 Java 负责）
DEFAULT_MAX_ATTEMPTS = 2
DEFAULT_RETRY_BASE_DELAY = 0.2
DEFAULT_TIMEOUT_SECONDS = 5.0

#: 可重试 HTTP 状态（与 java_callback 口径一致）
RETRIABLE_STATUS = frozenset({429, 500, 502, 503, 504})

#: 单渠道连续失败达到该次数后进入冷却（不影响其它渠道）
DEFAULT_FAILURE_THRESHOLD = 3

#: 渠道冷却秒数（同时作为 mark-failed 的 retry_after_seconds，避免空转重试）
DEFAULT_COOLDOWN_SECONDS = 60

#: 只有活动态消息可投递；sent/dead 一律不重投（死信不自动重放）
DELIVERABLE_STATUS = frozenset({"pending", "failed"})

#: last_error 上限（契约 maxLength=512）
MAX_ERROR_CHARS = 512

#: 稳定 dedupe_key 必须是 64 位小写十六进制（契约 pattern）
_DEDUPE_KEY_RE = re.compile(r"^[0-9a-f]{64}$")

#: WS 通知优先级白名单
_WS_PRIORITIES = frozenset({"high", "normal", "low"})

class KernelOutboxError(RuntimeError):
    """Outbox 内部通道失败（响应/传输）；message 已脱敏，不含正文与密钥。"""


def _now_utc() -> datetime:
    return datetime.now(timezone.utc)


def _local_tz():
    """本机时区（与同机 JVM 默认时区一致；Java ``LocalDateTime`` 无时区信息）。"""
    return datetime.now().astimezone().tzinfo or timezone.utc


def _parse_datetime(value: Any) -> Optional[datetime]:
    """解析 Java/本地时间值，统一返回 UTC aware datetime。

    - aware（含 ``Z`` / ``+08:00``）：按原时区解析；
    - naive（Java ``LocalDateTime``）：按**本机时区**解释，再转 UTC；
    - 非法/空：``None``。
    """
    if isinstance(value, datetime):
        parsed = value
    elif value:
        try:
            parsed = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
        except ValueError:
            return None
    else:
        return None
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=_local_tz())
    return parsed.astimezone(timezone.utc)


def _java_local_iso(value: Any) -> Optional[str]:
    """把时间值转成 Java ``LocalDateTime`` 可接受的本机 naive ISO 字符串。"""
    if value is None:
        return None
    if isinstance(value, datetime):
        parsed = value
        if parsed.tzinfo is None:
            parsed = parsed.replace(tzinfo=_local_tz())
        return parsed.astimezone(_local_tz()).replace(tzinfo=None).isoformat(timespec="seconds")
    return str(value)


def _clean_text(value: Any, limit: int = MAX_ERROR_CHARS) -> str:
    text = " ".join(str(value or "").split())
    return text if len(text) <= limit else text[: limit - 1] + "…"


def build_proactive_dedupe_key(
    *,
    user_id: int,
    task_id: Any,
    run_id: Any = None,
    kind: str = "review",
) -> str:
    """proactive 提醒的稳定去重键（sha256，64 位小写十六进制）。

    组成：``kind | user_id | task_id | run_id``；不含时间/随机数，
    重复轮询与服务重启后保持一致，Java 侧 UNIQUE 保证同一条提醒只落一行。
    """
    material = f"proactive|{kind}|{int(user_id)}|{task_id if task_id is not None else ''}|{run_id or ''}"
    return hashlib.sha256(material.encode("utf-8")).hexdigest()


def _message_id(message: dict[str, Any]) -> Optional[int]:
    raw = message.get("id")
    try:
        value = int(raw)
    except (TypeError, ValueError):
        return None
    return value if value > 0 else None


class KernelOutboxClient:
    """Java internal outbox 客户端（``X-Internal-Key`` 内部通道）。"""

    def __init__(
        self,
        base_url: Optional[str] = None,
        *,
        timeout: float = DEFAULT_TIMEOUT_SECONDS,
        max_attempts: int = DEFAULT_MAX_ATTEMPTS,
        retry_base_delay: float = DEFAULT_RETRY_BASE_DELAY,
    ) -> None:
        self._base_url = (base_url or settings.java_api_base_url).rstrip("/")
        self._timeout = max(0.1, float(timeout))
        self._max_attempts = max(1, int(max_attempts))
        self._retry_base_delay = max(0.0, float(retry_base_delay))
        self._client: Any = None  # httpx.AsyncClient，惰性创建

    def _ensure_client(self):
        if self._client is None:
            try:
                from app.core.http import internal_async_client
            except ImportError as exc:  # pragma: no cover - 依赖缺失时的可读报错
                raise KernelOutboxError("httpx 不可用") from exc
            self._client = internal_async_client(
                base_url=self._base_url,
                timeout=self._timeout,
                headers=self._auth_headers(),
            )
        return self._client

    @staticmethod
    def _auth_headers() -> dict[str, str]:
        """构造鉴权头；密钥只从环境变量读取，绝不写入日志。"""
        try:
            internal_key = settings.require_internal_task_key()
        except RuntimeError as exc:
            raise KernelOutboxError("INTERNAL_KEY 未配置") from exc
        return {
            "X-Internal-Key": internal_key,
            "Content-Type": "application/json",
            "Accept": "application/json",
        }

    async def aclose(self) -> None:
        if self._client is not None:
            await self._client.aclose()
            self._client = None

    async def _request(
        self,
        method: str,
        path: str,
        *,
        json_body: Optional[dict[str, Any]] = None,
        op: str = "outbox",
    ) -> Any:
        """发送内部请求并返回统一响应体的 ``data``（有限次退避重试）。

        日志只含 op/HTTP 状态/异常类型，不含正文与密钥。
        """
        client = self._ensure_client()
        last_status: Optional[int] = None
        last_exc: Optional[BaseException] = None
        for attempt in range(1, self._max_attempts + 1):
            try:
                response = await client.request(method, path, json=json_body)
            except Exception as exc:  # noqa: BLE001 - 网络异常统一收敛
                last_exc, last_status = exc, None
            else:
                last_status = int(getattr(response, "status_code", 0) or 0)
                if 200 <= last_status < 300:
                    try:
                        body = response.json()
                    except ValueError as exc:
                        raise KernelOutboxError("outbox 响应非 JSON") from exc
                    if not isinstance(body, dict):
                        raise KernelOutboxError("outbox 响应结构非法")
                    code = body.get("code")
                    if code is not None and str(code) != str(ErrorCode.SUCCESS):
                        logger.warning("Outbox 业务码非成功：op=%s code=%s", op, code)
                        raise KernelOutboxError(f"outbox 业务码 {code}")
                    return body.get("data")
                if last_status not in RETRIABLE_STATUS:
                    logger.warning("Outbox 请求失败（不可重试）：op=%s HTTP %s", op, last_status)
                    raise KernelOutboxError(f"outbox HTTP {last_status}")
            if attempt < self._max_attempts:
                delay = self._retry_base_delay * (2 ** (attempt - 1))
                logger.warning(
                    "Outbox 请求失败将重试：op=%s attempt=%d/%d http_status=%s error=%s",
                    op,
                    attempt,
                    self._max_attempts,
                    last_status,
                    type(last_exc).__name__ if last_exc else None,
                )
                if delay > 0:
                    await asyncio.sleep(delay)
        logger.warning(
            "Outbox 请求失败（重试耗尽）：op=%s attempts=%d http_status=%s error=%s",
            op,
            self._max_attempts,
            last_status,
            type(last_exc).__name__ if last_exc else None,
        )
        raise KernelOutboxError("outbox 请求失败") from last_exc

    async def enqueue_message(
        self,
        *,
        user_id: int,
        channel: str,
        title: str,
        dedupe_key: str,
        body: Optional[str] = None,
        priority: Optional[str] = None,
        next_attempt_at: Any = None,
        expires_at: Any = None,
        related_task_id: Optional[int] = None,
    ) -> dict[str, Any]:
        """入队一条待投递消息；返回 ``{deduplicated, message}``。

        Raises:
            KernelOutboxError: 传输/响应失败，或 dedupe_key 非法。
        """
        key = str(dedupe_key or "").strip().lower()
        if not _DEDUPE_KEY_RE.match(key):
            raise KernelOutboxError("dedupe_key 必须是 64 位小写十六进制")
        payload: dict[str, Any] = {
            "user_id": int(user_id),
            "channel": channel,
            "title": _clean_text(title, 255) or "Verbot 提醒",
            "dedupe_key": key,
        }
        if body is not None:
            payload["body"] = str(body)
        if priority:
            payload["priority"] = priority
        next_iso = _java_local_iso(next_attempt_at)
        if next_iso:
            payload["next_attempt_at"] = next_iso
        expires_iso = _java_local_iso(expires_at)
        if expires_iso:
            payload["expires_at"] = expires_iso
        if related_task_id:
            payload["related_task_id"] = int(related_task_id)
        data = await self._request(
            "POST",
            f"{INTERNAL_OUTBOX_PREFIX}/messages",
            json_body=payload,
            op="outbox_enqueue",
        )
        return data if isinstance(data, dict) else {}

    async def list_due(
        self,
        *,
        status: str = "pending",
        limit: int = DEFAULT_LIST_LIMIT,
    ) -> list[dict[str, Any]]:
        """查询到期消息（Java 视图含 attempts/last_error，禁止透传前端）。"""
        safe_limit = max(1, min(MAX_LIST_LIMIT, int(limit)))
        data = await self._request(
            "GET",
            f"{INTERNAL_OUTBOX_PREFIX}?status={status}&limit={safe_limit}",
            op="outbox_list",
        )
        if not isinstance(data, dict):
            return []
        messages = data.get("messages")
        if not isinstance(messages, list):
            return []
        return [item for item in messages if isinstance(item, dict)]

    async def mark_sent(self, message_id: int, *, sent_at: Any = None) -> dict[str, Any]:
        """回写投递成功（幂等）。"""
        payload: dict[str, Any] = {}
        sent_iso = _java_local_iso(sent_at)
        if sent_iso:
            payload["sent_at"] = sent_iso
        data = await self._request(
            "POST",
            f"{INTERNAL_OUTBOX_PREFIX}/{int(message_id)}/mark-sent",
            json_body=payload,
            op="outbox_mark_sent",
        )
        return data if isinstance(data, dict) else {}

    async def mark_failed(
        self,
        message_id: int,
        *,
        error_message: str,
        retryable: bool = True,
        retry_after_seconds: Optional[int] = None,
    ) -> dict[str, Any]:
        """回写投递失败；Java 按 attempts/max-attempts 决定 failed/backoff 或 dead。"""
        payload: dict[str, Any] = {
            "error_message": _clean_text(error_message) or "delivery failed",
            "retryable": bool(retryable),
        }
        if retry_after_seconds is not None:
            payload["retry_after_seconds"] = max(0, int(retry_after_seconds))
        data = await self._request(
            "POST",
            f"{INTERNAL_OUTBOX_PREFIX}/{int(message_id)}/mark-failed",
            json_body=payload,
            op="outbox_mark_failed",
        )
        return data if isinstance(data, dict) else {}


def _ws_priority(value: Any) -> str:
    priority = str(value or "").strip().lower()
    return priority if priority in _WS_PRIORITIES else "low"


class DeliveryError(RuntimeError):
    """渠道投递失败（已脱敏）。

    ``retryable=False`` 表示永久失败（配置/渠道不支持/消息非法），投递器回写
    ``retryable=false``，Java 一侧直接置死信，不再重试。
    """

    def __init__(self, message: str, *, retryable: bool = True) -> None:
        super().__init__(message)
        self.retryable = retryable


class RetriableDeliveryError(DeliveryError):
    """可重试失败（离线/超时/上游 5xx）。"""

    def __init__(self, message: str) -> None:
        super().__init__(message, retryable=True)


class PermanentDeliveryError(DeliveryError):
    """永久失败（渠道不支持/消息结构非法）。"""

    def __init__(self, message: str) -> None:
        super().__init__(message, retryable=False)


class OutboxSender(Protocol):
    """单一渠道的投递实现。

    约束：**一个 sender 只投自己声明的 channel**，内部不做跨渠道回退/回退混投；
    跨渠道语义由生产者选择 channel 决定。
    """

    channel: str

    async def send(self, message: dict[str, Any]) -> None:
        """投递一条消息；失败抛 :class:`DeliveryError`。"""


class DaymindSender:
    """``channel=daymind``：写入 DayMind 提醒（灵动岛）。"""

    channel = "daymind"

    async def send(self, message: dict[str, Any]) -> None:
        title = _clean_text(message.get("title"), 255) or "Verbot 提醒"
        body = _clean_text(message.get("body"), 2000) or title
        dedupe_key = str(message.get("dedupe_key") or "").strip()
        marker = f"[verbot-outbox:{dedupe_key[:64] or message.get('id')}]"
        try:
            from app.tools.daymind_tools import create_daymind_reminder

            await create_daymind_reminder(
                title=title,
                description=body,
                reminder_at=_parse_datetime(message.get("next_attempt_at")) or _now_utc(),
                dedupe_marker=marker,
            )
        except asyncio.CancelledError:
            raise
        except Exception as exc:  # noqa: BLE001 - 失败分类后交给投递器回写
            raise RetriableDeliveryError(f"daymind_unavailable:{type(exc).__name__}") from exc


class WsSender:
    """``channel=ws``：走 Verbot WebSocket 通知；用户离线按可重试失败处理。"""

    channel = "ws"

    async def send(self, message: dict[str, Any]) -> None:
        title = _clean_text(message.get("title"), 255) or "Verbot 提醒"
        body = _clean_text(message.get("body"), 2000) or title
        try:
            from app.routers.ws import get_connection_manager
            from app.schemas.ws_events import build_notification

            event = build_notification(
                notification_type="task_review",
                agent_id=0,
                agent_name="Verbot",
                title=title,
                content=body,
                priority=_ws_priority(message.get("priority")),
            )
            user_id = int(message.get("user_id") or 0)
            sent = await get_connection_manager().send_to_user(user_id, event)
        except asyncio.CancelledError:
            raise
        except Exception as exc:  # noqa: BLE001 - 失败分类后交给投递器回写
            raise RetriableDeliveryError(f"ws_error:{type(exc).__name__}") from exc
        if not sent:
            raise RetriableDeliveryError("ws_user_offline")


class TauriSender(WsSender):
    """``channel=tauri``：桌面窗口同样连接 Python WS，因此复用 WS 传输。

    单独成类（而不是复用 ``ws`` 注册项）是为了保持「一渠道一实现」的路由表：
    tauri 的送达判据、错误码与 ws 独立演进，不回退到其它渠道。
    """

    channel = "tauri"


class InboxSender:
    """``channel=inbox``：in-app 收件箱。

    ``agent_outbox`` 行本身就是用户在 Autonomy Center 看到的消息，不需要外部传输；
    投递器只需确认消息可读（有合法 id）并回写 sent。
    """

    channel = "inbox"

    async def send(self, message: dict[str, Any]) -> None:
        if _message_id(message) is None:
            raise PermanentDeliveryError("inbox_message_invalid")


class ChannelSenderRouter:
    """channel → sender 路由表；未知 channel 返回 ``None``（由投递器判永久失败）。"""

    def __init__(self, senders: Optional[Iterable[OutboxSender]] = None) -> None:
        registry: dict[str, OutboxSender] = {}
        for sender in senders if senders is not None else default_senders():
            channel = str(getattr(sender, "channel", "") or "").strip().lower()
            if not channel:
                raise ValueError("sender 缺少 channel")
            if channel in registry:
                raise ValueError(f"channel 重复注册：{channel}")
            registry[channel] = sender
        self._senders = registry

    def resolve(self, channel: Any) -> Optional[OutboxSender]:
        return self._senders.get(str(channel or "").strip().lower())

    def channels(self) -> tuple[str, ...]:
        return tuple(sorted(self._senders))


def default_senders() -> list[OutboxSender]:
    """内置四渠道实现（ws / daymind / inbox / tauri）。"""
    return [DaymindSender(), WsSender(), InboxSender(), TauriSender()]


def get_default_router() -> ChannelSenderRouter:
    return ChannelSenderRouter()


@dataclass
class ChannelHealth:
    """单渠道熔断状态：只影响本渠道，不阻塞其它渠道。"""

    consecutive_failures: int = 0

    open_until: Optional[datetime] = None

    def is_open(self, now: datetime) -> bool:
        return self.open_until is not None and now < self.open_until

    def record_success(self) -> None:
        self.consecutive_failures = 0
        self.open_until = None

    def record_failure(self, now: datetime, threshold: int, cooldown_seconds: int) -> bool:
        """记一次失败；返回是否本次触发冷却。"""
        self.consecutive_failures += 1
        if self.consecutive_failures < max(1, threshold):
            return False
        self.open_until = now + timedelta(seconds=max(1, cooldown_seconds))
        return True


class OutboxDispatcher:
    """轮询 Java outbox 到期消息，按 ``channel`` 路由到对应 sender 投递。

    - 每条消息只走自己 channel 的 sender，不做跨渠道回退；
    - channel 未知 → ``mark-failed(retryable=false)``，Java 置死信（可查、不重投）；
    - 单渠道连续失败达阈值后进入冷却（:class:`ChannelHealth`），冷却期内跳过该渠道
      消息（保持 pending 由 Java 下次到期再取），其它渠道照常投递；
    - 全局 ``proactive_use_outbox`` 仍默认 false：开关不开时投递器不启动。
    """

    def __init__(
        self,
        *,
        client: Optional[KernelOutboxClient] = None,
        router: Optional[ChannelSenderRouter] = None,
        clock: Callable[[], datetime] = _now_utc,
        poll_seconds: Optional[int] = None,
        limit: int = DEFAULT_LIST_LIMIT,
        failure_threshold: int = DEFAULT_FAILURE_THRESHOLD,
        cooldown_seconds: int = DEFAULT_COOLDOWN_SECONDS,
    ) -> None:
        self._client = client
        self._router = router or get_default_router()
        self._clock = clock
        self._poll_seconds = max(5, int(poll_seconds or settings.proactive_poll_seconds))
        self._limit = max(1, min(MAX_LIST_LIMIT, int(limit)))
        self._failure_threshold = max(1, int(failure_threshold))
        self._cooldown_seconds = max(1, int(cooldown_seconds))
        self._health: dict[str, ChannelHealth] = {}
        #: 观测计数（单测断言渠道隔离；不含正文/标题）
        self.stats: dict[str, int] = {
            "delivered": 0,
            "failed": 0,
            "dead": 0,
            "skipped": 0,
            "unsupported": 0,
        }
        self._loop_task: Optional[asyncio.Task[None]] = None
        self._expired_ids: set[int] = set()
        #: 过期丢弃计数（仅本地观测；Java 侧到期后不再投递）
        self.dropped_expired = 0

    @property
    def enabled(self) -> bool:
        """投递器双开关：proactive 走 outbox 且 autonomy 总开关开启。"""
        return bool(settings.proactive_use_outbox and settings.autonomy_enabled)

    def _get_client(self) -> KernelOutboxClient:
        if self._client is None:
            self._client = get_kernel_outbox_client()
        return self._client

    async def start(self) -> bool:
        """按双开关启动轮询循环；返回是否已运行。"""
        if not self.enabled:
            return False
        if self._loop_task is not None:
            return True
        self._loop_task = asyncio.create_task(
            self._run(), name="kernel-outbox-dispatcher"
        )
        logger.info("Outbox 投递器已启动：轮询=%ss", self._poll_seconds)
        return True

    async def stop(self) -> None:
        task = self._loop_task
        self._loop_task = None
        if task is None:
            return
        task.cancel()
        try:
            await task
        except asyncio.CancelledError:
            pass
        except Exception:  # noqa: BLE001 - 关闭阶段不影响其他资源
            logger.warning("Outbox 投递器异常退出", exc_info=True)

    async def _run(self) -> None:
        while True:
            await asyncio.sleep(self._poll_seconds)
            try:
                await self.dispatch_due()
            except asyncio.CancelledError:
                raise
            except Exception:  # noqa: BLE001 - 后台循环必须自愈
                logger.warning("Outbox 投递轮询异常", exc_info=True)

    async def dispatch_due(self) -> int:
        """投递一轮到期消息，返回处理条数（含跳过/过期）。

        失败不向上抛（除取消外）：单条消息的发送/回写异常只记日志，不打断本轮。
        """
        messages = await self._get_client().list_due(status="pending", limit=self._limit)
        handled = 0
        for message in messages:
            await self._dispatch_one(message)
            handled += 1
        return handled

    async def _dispatch_one(self, message: dict[str, Any]) -> str:
        """按 channel 投递一条消息，返回本轮判定（delivered/failed/dead/…）。

        单条失败不向外抛（除取消外）：发送/回写异常只记日志并计数，不打断本轮。
        """
        message_id = _message_id(message)
        if message_id is None:
            logger.warning("Outbox 消息缺少合法 id，跳过")
            self.stats["skipped"] += 1
            return "invalid"

        status = str(message.get("status") or "pending").strip().lower()
        if status not in DELIVERABLE_STATUS:
            # 死信/已发送永不自动重投；Java 侧也不会再返回，这里防御性拒绝
            self.stats["skipped"] += 1
            return "status_skipped"

        now = self._clock()
        expires_at = _parse_datetime(message.get("expires_at"))
        if expires_at is not None and expires_at <= now:
            if message_id not in self._expired_ids:
                self._expired_ids.add(message_id)
                if len(self._expired_ids) > 1000:
                    self._expired_ids.clear()
                self.dropped_expired += 1
                logger.info("Outbox 消息已过期，丢弃：id=%s", message_id)
            self.stats["skipped"] += 1
            return "expired"
        next_attempt_at = _parse_datetime(message.get("next_attempt_at"))
        if next_attempt_at is not None and next_attempt_at > now:
            self.stats["skipped"] += 1
            return "not_due"

        channel = str(message.get("channel") or "").strip().lower()
        sender = self._router.resolve(channel)
        if sender is None:
            self.stats["unsupported"] += 1
            self.stats["dead"] += 1
            await self._mark_failed(
                message_id,
                f"channel_unsupported:{channel or 'missing'}",
                retryable=False,
            )
            logger.warning("Outbox 渠道不支持，转死信：id=%s channel=%s",
                           message_id, channel or "-")
            return "unsupported"

        health = self.channel_health(channel)
        if health.is_open(now):
            self.stats["skipped"] += 1
            logger.info("Outbox 渠道冷却中，本轮跳过：id=%s channel=%s", message_id, channel)
            return "cooldown"

        try:
            await sender.send(message)
        except asyncio.CancelledError:
            raise
        except PermanentDeliveryError as exc:
            health.record_failure(now, self._failure_threshold, self._cooldown_seconds)
            self.stats["dead"] += 1
            await self._mark_failed(message_id, str(exc) or "permanent_failure",
                                    retryable=False)
            return "dead"
        except Exception as exc:  # noqa: BLE001 - 含可重试失败与未分类异常
            opened = health.record_failure(
                now, self._failure_threshold, self._cooldown_seconds
            )
            self.stats["failed"] += 1
            await self._mark_failed(
                message_id,
                str(exc) or type(exc).__name__,
                retryable=True,
                retry_after_seconds=self._cooldown_seconds if opened else None,
            )
            if opened:
                logger.warning(
                    "Outbox 渠道连续失败进入冷却：channel=%s cooldown=%ss",
                    channel, self._cooldown_seconds,
                )
            return "failed"

        health.record_success()
        self.stats["delivered"] += 1
        try:
            await self._get_client().mark_sent(message_id)
        except asyncio.CancelledError:
            raise
        except Exception:  # noqa: BLE001 - 下轮 Java 仍 pending 时由下游幂等兜底
            logger.warning("Outbox mark-sent 失败：id=%s", message_id)
        return "delivered"

    def channel_health(self, channel: str) -> ChannelHealth:
        """渠道熔断状态（观测/测试用；同一进程内单实例）。"""
        key = str(channel or "").strip().lower()
        return self._health.setdefault(key, ChannelHealth())

    async def _mark_failed(
        self,
        message_id: int,
        error: str,
        *,
        retryable: bool,
        retry_after_seconds: Optional[int] = None,
    ) -> None:
        try:
            await self._get_client().mark_failed(
                message_id,
                error_message=_clean_text(error) or "delivery failed",
                retryable=retryable,
                retry_after_seconds=retry_after_seconds,
            )
        except asyncio.CancelledError:
            raise
        except Exception:  # noqa: BLE001 - 失败回写失败只记录，下轮重试
            logger.warning("Outbox mark-failed 失败：id=%s", message_id)


_client: Optional[KernelOutboxClient] = None
_dispatcher: Optional[OutboxDispatcher] = None


def get_kernel_outbox_client() -> KernelOutboxClient:
    """进程内单例 outbox 客户端。"""
    global _client
    if _client is None:
        _client = KernelOutboxClient()
    return _client


async def close_kernel_outbox_client() -> None:
    global _client
    client = _client
    _client = None
    if client is not None:
        await client.aclose()


async def start_outbox_dispatcher() -> Optional[OutboxDispatcher]:
    """按 ``proactive_use_outbox`` + ``autonomy_enabled`` 启动单例投递器。

    开关未开时**不创建客户端、不发任何请求**，返回 ``None``。
    """
    global _dispatcher
    if not (settings.proactive_use_outbox and settings.autonomy_enabled):
        return None
    if _dispatcher is None:
        _dispatcher = OutboxDispatcher(client=get_kernel_outbox_client())
    started = await _dispatcher.start()
    return _dispatcher if started else None


async def stop_outbox_dispatcher() -> None:
    """停止单例投递器并释放客户端（应用关闭时调用）。"""
    global _dispatcher
    dispatcher = _dispatcher
    _dispatcher = None
    if dispatcher is not None:
        await dispatcher.stop()
    await close_kernel_outbox_client()


def reset_kernel_outbox_for_tests() -> None:
    """测试辅助：丢弃进程内单例（不执行网络关闭）。"""
    global _client, _dispatcher
    _client = None
    _dispatcher = None


__all__ = [
    "DEFAULT_COOLDOWN_SECONDS",
    "DEFAULT_FAILURE_THRESHOLD",
    "DEFAULT_LIST_LIMIT",
    "INTERNAL_OUTBOX_PREFIX",
    "ChannelHealth",
    "ChannelSenderRouter",
    "DaymindSender",
    "DeliveryError",
    "InboxSender",
    "KernelOutboxClient",
    "KernelOutboxError",
    "OutboxDispatcher",
    "OutboxSender",
    "PermanentDeliveryError",
    "RetriableDeliveryError",
    "TauriSender",
    "WsSender",
    "build_proactive_dedupe_key",
    "close_kernel_outbox_client",
    "default_senders",
    "get_default_router",
    "get_kernel_outbox_client",
    "reset_kernel_outbox_for_tests",
    "start_outbox_dispatcher",
    "stop_outbox_dispatcher",
]