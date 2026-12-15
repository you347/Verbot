"""跨实例 WebSocket 事件总线：Redis 广播 + 事件日志（离线回放）+ 控制指令路由。

多实例部署时，用户 WS 连接可能落在任意 Python 实例：
- **广播**：事件发布方将信封经 Redis Pub/Sub 广播到所有实例，各实例只向本地连接投递；
- **seq 协调**：按 ``stream_id`` 用 Redis ``INCR`` 分配跨实例单调序号；
- **事件日志**：每个 stream 保留最近 N 条（TTL 可配），WS 重连携带
  ``resume=stream:last_seq,...`` 时按 ``seq > last_seq`` 补发（仅限本人事件）；
- **控制路由**：任务取消/暂停/恢复/审批等指令若命中非任务所属实例，经
  ``control`` 通道转发给持有该任务的实例并等待应答。

降级策略：任一 Redis 操作失败都会短暂熔断（默认 5 秒）并回退为进程内直推 +
进程内有限回放，绝不阻断主链路；无 Redis 的单测/本地开发行为与旧版一致。
"""

from __future__ import annotations

import asyncio
import json
import logging
import time
import uuid
from collections import deque
from typing import Any, Awaitable, Callable, Optional

from app.core.config import settings
from app.schemas.ws_events import (
    GLOBAL_STREAM_ID,
    build_event_id,
    stamp_user_stream,
    stream_id_for_data,
)

logger = logging.getLogger(__name__)

#: 本进程实例标识（广播去重 / 控制指令应答过滤）
INSTANCE_ID = uuid.uuid4().hex

#: 重连回放请求最多解析的流数量（防止超长 query 滥用）
MAX_RESUME_STREAMS = 20

#: Redis 故障熔断时长（秒）：期间直接走本地路径，避免每次发送都等连接超时
REDIS_FAILURE_BACKOFF_SECONDS = 5.0

#: 等待跨实例控制指令应答的超时（秒）
CONTROL_REPLY_TIMEOUT_SECONDS = 2.0


def parse_resume_param(raw: Optional[str]) -> list[tuple[str, int]]:
    """解析重连回放参数 ``stream_id:seq,stream_id:seq``。

    ``stream_id`` 本身可能含冒号（如 ``task:12``），故按最后一个冒号切分；
    非法项直接跳过；最多保留 ``MAX_RESUME_STREAMS`` 条，重复流以首次出现为准。
    """
    if not raw or not isinstance(raw, str):
        return []
    result: list[tuple[str, int]] = []
    seen: set[str] = set()
    for part in raw.split(","):
        item = part.strip()
        if not item or ":" not in item:
            continue
        stream_id, _, seq_text = item.rpartition(":")
        stream_id = stream_id.strip()
        if not stream_id or stream_id == GLOBAL_STREAM_ID or len(stream_id) > 128:
            continue
        try:
            last_seq = int(seq_text.strip())
        except (TypeError, ValueError):
            continue
        if last_seq < 0:
            last_seq = 0
        if stream_id in seen:
            continue
        seen.add(stream_id)
        result.append((stream_id, last_seq))
        if len(result) >= MAX_RESUME_STREAMS:
            break
    return result


class WsEventBus:
    """进程内单例事件总线（Redis 可用时自动跨实例，故障时静默降级）。"""

    def __init__(self, *, instance_id: Optional[str] = None) -> None:
        self.instance_id = instance_id or INSTANCE_ID
        self._memory_journal: dict[str, deque[dict[str, Any]]] = {}
        self._redis: Any = None
        self._redis_down_until = 0.0
        self._subscriber_task: Optional[asyncio.Task[Any]] = None
        self._closed = False
        self._on_remote_event: Optional[Callable[[int, dict[str, Any]], Awaitable[None]]] = None
        self._control_handler: Optional[
            Callable[[str, int, dict[str, Any]], Awaitable[Optional[dict[str, Any]]]]
        ] = None
        self._pending_replies: dict[str, asyncio.Future[dict[str, Any]]] = {}

    # ------------------------------------------------------------------
    # 生命周期
    # ------------------------------------------------------------------

    async def start(
        self,
        *,
        on_remote_event: Callable[[int, dict[str, Any]], Awaitable[None]],
        control_handler: Optional[
            Callable[[str, int, dict[str, Any]], Awaitable[Optional[dict[str, Any]]]]
        ] = None,
    ) -> None:
        """启动订阅循环（幂等）。Redis 未启用/不可用时循环内自动重试。"""
        self._on_remote_event = on_remote_event
        if control_handler is not None:
            self._control_handler = control_handler
        if not getattr(settings, "ws_cross_instance_enabled", True):
            return
        if self._subscriber_task is None or self._subscriber_task.done():
            self._closed = False
            self._subscriber_task = asyncio.create_task(self._subscriber_loop())

    async def stop(self) -> None:
        """停止订阅并清理挂起应答。"""
        self._closed = True
        task = self._subscriber_task
        self._subscriber_task = None
        if task is not None and not task.done():
            task.cancel()
            try:
                await task
            except asyncio.CancelledError:
                pass
            except Exception:  # noqa: BLE001 - 关闭阶段尽力而为
                logger.debug("WS 事件总线订阅停止异常", exc_info=True)
        for future in list(self._pending_replies.values()):
            if not future.done():
                future.cancel()
        self._pending_replies.clear()

    def set_control_handler(
        self,
        handler: Callable[[str, int, dict[str, Any]], Awaitable[Optional[dict[str, Any]]]],
    ) -> None:
        self._control_handler = handler

    @property
    def redis_enabled(self) -> bool:
        return bool(getattr(settings, "ws_cross_instance_enabled", True))

    # ------------------------------------------------------------------
    # Redis 获取与熔断
    # ------------------------------------------------------------------

    async def _get_redis(self) -> Any:
        if not self.redis_enabled or time.monotonic() < self._redis_down_until:
            return None
        if self._redis is None:
            try:
                from app.core.state import get_redis

                self._redis = get_redis()
            except Exception as exc:  # noqa: BLE001 - Redis 不可用降级本地
                self._mark_redis_failure(exc)
                return None
        return self._redis

    def _mark_redis_failure(self, exc: BaseException) -> None:
        self._redis_down_until = time.monotonic() + REDIS_FAILURE_BACKOFF_SECONDS
        logger.debug("WS 事件总线 Redis 暂不可用，降级本地：%s", type(exc).__name__)

    # ------------------------------------------------------------------
    # 发布（本地投递由调用方完成；本方法负责 stamp/seq/日志/跨实例广播）
    # ------------------------------------------------------------------

    async def publish(self, user_id: int, message: dict[str, Any]) -> dict[str, Any]:
        """规范化信封、分配跨实例 seq、落事件日志并广播到其它实例。"""
        if not isinstance(message, dict) or "type" not in message:
            return message
        stamped = stamp_user_stream(dict(message), user_id)
        data = stamped.get("data")
        data_dict = data if isinstance(data, dict) else {}
        stream_id = stamped.get("stream_id")
        if not stream_id or not isinstance(stream_id, str):
            stream_id = stream_id_for_data(data_dict)
            stamped["stream_id"] = stream_id
        if not stamped.get("event_id"):
            stamped["event_id"] = build_event_id()

        redis = await self._get_redis()
        if redis is not None:
            try:
                seq_key = f"{settings.ws_stream_seq_key_prefix}{stream_id}"
                journal_key = f"{settings.ws_event_journal_key_prefix}{stream_id}"
                ttl = int(getattr(settings, "ws_event_journal_ttl_seconds", 1800))
                max_events = int(getattr(settings, "ws_event_journal_max_events", 500))
                seq = int(await redis.incr(seq_key))
                await redis.expire(seq_key, ttl)
                stamped["seq"] = seq
                entry = {
                    "seq": seq,
                    "user_id": int(user_id),
                    "message": stamped,
                }
                await redis.rpush(journal_key, json.dumps(entry, ensure_ascii=False))
                await redis.ltrim(journal_key, -max_events, -1)
                await redis.expire(journal_key, ttl)
                await redis.publish(
                    settings.ws_broadcast_channel,
                    json.dumps(
                        {
                            "origin": self.instance_id,
                            "user_id": int(user_id),
                            "message": stamped,
                        },
                        ensure_ascii=False,
                    ),
                )
            except Exception as exc:  # noqa: BLE001 - 失败必须降级本地
                self._mark_redis_failure(exc)

        self._memory_append(user_id, stream_id, stamped)
        return stamped

    def _memory_append(self, user_id: int, stream_id: str, message: dict[str, Any]) -> None:
        max_events = max(1, int(getattr(settings, "ws_event_journal_max_events", 500)))
        bucket = self._memory_journal.get(stream_id)
        if bucket is None:
            bucket = deque(maxlen=max_events)
            self._memory_journal[stream_id] = bucket
        seq = message.get("seq")
        bucket.append(
            {
                "seq": int(seq) if isinstance(seq, int) else 0,
                "user_id": int(user_id),
                "message": message,
            }
        )

    # ------------------------------------------------------------------
    # 回放
    # ------------------------------------------------------------------

    async def replay(
        self, user_id: int, stream_id: str, last_seq: int, *, limit: Optional[int] = None
    ) -> list[dict[str, Any]]:
        """返回某流中 ``seq > last_seq`` 且归属该用户的事件（按 seq 升序）。"""
        max_events = int(getattr(settings, "ws_event_journal_max_events", 500))
        fetch_limit = int(limit) if limit and limit > 0 else max_events
        entries: list[dict[str, Any]] = []
        redis = await self._get_redis()
        if redis is not None:
            try:
                journal_key = f"{settings.ws_event_journal_key_prefix}{stream_id}"
                raw_items = await redis.lrange(journal_key, 0, -1)
                for raw in raw_items or ():
                    if isinstance(raw, (bytes, bytearray)):
                        raw = raw.decode("utf-8", errors="ignore")
                    try:
                        item = json.loads(raw)
                    except (TypeError, ValueError):
                        continue
                    if isinstance(item, dict):
                        entries.append(item)
            except Exception as exc:  # noqa: BLE001 - 回放失败降级内存
                self._mark_redis_failure(exc)
                entries = []
        if not entries:
            entries = list(self._memory_journal.get(stream_id, ()))

        filtered: list[tuple[int, dict[str, Any]]] = []
        for item in entries:
            if not isinstance(item, dict):
                continue
            try:
                owner = int(item.get("user_id"))
            except (TypeError, ValueError):
                continue
            if owner != int(user_id):
                continue
            seq = item.get("seq")
            if not isinstance(seq, int) or seq <= int(last_seq):
                continue
            message = item.get("message")
            if not isinstance(message, dict):
                continue
            filtered.append((seq, message))
        filtered.sort(key=lambda pair: pair[0])
        return [message for _seq, message in filtered[:fetch_limit]]

    async def replay_many(
        self, user_id: int, cursors: list[tuple[str, int]]
    ) -> list[dict[str, Any]]:
        """按多个流游标回放并去重（保持各流内 seq 顺序）。"""
        seen: set[str] = set()
        result: list[dict[str, Any]] = []
        for stream_id, last_seq in cursors:
            for message in await self.replay(user_id, stream_id, last_seq):
                event_id = str(message.get("event_id") or "")
                if event_id and event_id in seen:
                    continue
                if event_id:
                    seen.add(event_id)
                result.append(message)
        return result

    # ------------------------------------------------------------------
    # 订阅循环（广播 + 控制指令 + 控制应答）
    # ------------------------------------------------------------------

    async def _subscriber_loop(self) -> None:
        channels = (
            settings.ws_broadcast_channel,
            settings.ws_control_channel,
            settings.ws_control_reply_channel,
        )
        while not self._closed:
            redis = None
            pubsub = None
            try:
                from app.core.state import create_redis

                redis = create_redis()
                pubsub = redis.pubsub()
                await pubsub.subscribe(*channels)
                async for item in pubsub.listen():
                    if self._closed:
                        break
                    if item.get("type") != "message":
                        continue
                    await self._handle_bus_message(item.get("channel"), item.get("data"))
            except asyncio.CancelledError:
                raise
            except Exception as exc:  # noqa: BLE001 - 断线重连，不阻塞进程
                if self._closed:
                    break
                logger.debug("WS 跨实例订阅中断，稍后重连：%s", type(exc).__name__)
                await asyncio.sleep(1.0)
            finally:
                if pubsub is not None:
                    try:
                        await pubsub.aclose()
                    except Exception:  # noqa: BLE001
                        pass
                if redis is not None:
                    try:
                        await redis.aclose()
                    except Exception:  # noqa: BLE001
                        pass

    async def _handle_bus_message(self, channel: Any, raw: Any) -> None:
        if isinstance(raw, (bytes, bytearray)):
            raw = raw.decode("utf-8", errors="ignore")
        try:
            payload = json.loads(raw)
        except (TypeError, ValueError):
            return
        if not isinstance(payload, dict):
            return
        if channel == settings.ws_broadcast_channel:
            if payload.get("origin") == self.instance_id:
                return
            try:
                user_id = int(payload.get("user_id"))
            except (TypeError, ValueError):
                return
            message = payload.get("message")
            if not isinstance(message, dict) or self._on_remote_event is None:
                return
            try:
                await self._on_remote_event(user_id, message)
            except Exception:  # noqa: BLE001 - 单条远端投递失败不影响订阅循环
                logger.debug("远端 WS 事件本地投递失败", exc_info=True)
            return
        if channel == settings.ws_control_channel:
            await self._handle_control_command(payload)
            return
        if channel == settings.ws_control_reply_channel:
            self._handle_control_reply(payload)

    async def _handle_control_command(self, payload: dict[str, Any]) -> None:
        origin = payload.get("origin")
        if origin == self.instance_id:
            return
        request_id = payload.get("id")
        command = payload.get("command")
        handler = self._control_handler
        if not isinstance(request_id, str) or not isinstance(command, str) or handler is None:
            return
        try:
            task_id = int(payload.get("task_id"))
        except (TypeError, ValueError):
            return
        command_payload = payload.get("payload")
        if not isinstance(command_payload, dict):
            command_payload = {}
        reply: dict[str, Any] = {"id": request_id, "origin": origin, "ok": True, "result": None}
        try:
            result = await handler(command, task_id, command_payload)
            if result is None:
                # 本实例并未持有该任务：不回应答，由持有者应答（或请求方超时）
                return
            reply["result"] = result
        except Exception as exc:  # noqa: BLE001 - 业务异常序列化回请求方
            reply["ok"] = False
            reply["error"] = {
                "code": getattr(exc, "code", None),
                "message": str(getattr(exc, "message", "") or str(exc)),
                "http_status": getattr(exc, "http_status", 500),
            }
        redis = await self._get_redis()
        if redis is None:
            return
        try:
            await redis.publish(
                settings.ws_control_reply_channel,
                json.dumps(reply, ensure_ascii=False),
            )
        except Exception as exc:  # noqa: BLE001
            self._mark_redis_failure(exc)

    def _handle_control_reply(self, payload: dict[str, Any]) -> None:
        request_id = payload.get("id")
        if not isinstance(request_id, str):
            return
        future = self._pending_replies.get(request_id)
        if future is None or future.done():
            return
        future.set_result(payload)

    # ------------------------------------------------------------------
    # 控制指令转发（请求/应答）
    # ------------------------------------------------------------------

    async def request_control(
        self,
        command: str,
        task_id: int,
        payload: Optional[dict[str, Any]] = None,
        *,
        timeout: float = CONTROL_REPLY_TIMEOUT_SECONDS,
    ) -> Optional[dict[str, Any]]:
        """向持有任务的实例转发控制指令并等待应答。

        Returns:
            应答字典 ``{ok, result, error}``；无持有者应答或 Redis 不可用返回 ``None``。
        """
        redis = await self._get_redis()
        if redis is None:
            return None
        request_id = uuid.uuid4().hex
        loop = asyncio.get_running_loop()
        future: asyncio.Future[dict[str, Any]] = loop.create_future()
        self._pending_replies[request_id] = future
        try:
            await redis.publish(
                settings.ws_control_channel,
                json.dumps(
                    {
                        "id": request_id,
                        "origin": self.instance_id,
                        "command": command,
                        "task_id": int(task_id),
                        "payload": payload or {},
                    },
                    ensure_ascii=False,
                ),
            )
            return await asyncio.wait_for(future, timeout=timeout)
        except asyncio.TimeoutError:
            return None
        except Exception as exc:  # noqa: BLE001 - 转发失败等价于无持有者
            self._mark_redis_failure(exc)
            return None
        finally:
            self._pending_replies.pop(request_id, None)


_bus: Optional[WsEventBus] = None


def get_ws_event_bus() -> WsEventBus:
    """获取进程内事件总线单例。"""
    global _bus
    if _bus is None:
        _bus = WsEventBus()
    return _bus


__all__ = [
    "INSTANCE_ID",
    "MAX_RESUME_STREAMS",
    "WsEventBus",
    "get_ws_event_bus",
    "parse_resume_param",
]
