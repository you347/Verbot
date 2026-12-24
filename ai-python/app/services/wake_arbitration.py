"""唤醒指令跨端路由仲裁（P0：前端在线认领 / Java 离线兜底 / 跨端 request_id 幂等）。

为什么单独成模块：
  - ``WakeDaemon``（守护进程）与 ``routers/voice.py``（FastAPI 端点）共享同一套 Redis 键与状态机，
    但守护运行在独立进程/事件循环，不能 import 路由层；
  - 全部只用 Redis 基础命令 ``GET / SET / DEL``（值为 JSON），既兼容真实 Redis，
    也兼容单测里的轻量 ``_FakeRedis``（只有 ``get/set``）。

状态机（与 ``schemas/voice.py::WakeQueueItem`` 一致）：
    pending ──claim──▶ claimed ──ack(ok=True, task_id)──▶ executed
      │                   ├──ack(ok=True, state=prefilled)──▶ prefilled（终态，不兜底）
      │                   └──ack(ok=False)──▶ pending（并立即触发 Java 兜底）
      └──超时未认领 / 认领后超时未 ack──▶ Java 兜底（同一 request_id，Java 端幂等去重）
"""

from __future__ import annotations

import json
import logging
import time
import uuid
from typing import Any, Optional

logger = logging.getLogger(__name__)

#: Redis 键前缀（与 Java ``InternalWakeServiceImpl`` 的 ``verbot:wake:task:`` 对齐）。
QUEUE_KEY_FMT = "verbot:wake:queue:{user_id}"
PRESENCE_KEY_FMT = "verbot:wake:presence:{user_id}"
TTS_PLAYING_KEY_FMT = "verbot:wake:tts_playing:{user_id}"
TASK_IDEM_KEY_FMT = "verbot:wake:task:{user_id}:{request_id}"

#: 心跳有效期（秒）：与 Redis 写入 TTL 一致；即使 FakeRedis 不实现 TTL，也按时间戳判定新鲜度。
PRESENCE_TTL_S = 12.0
QUEUE_TTL_S = 900
TASK_IDEM_TTL_S = 86400
#: 队列中保留的最大条目数（防无限增长）。
MAX_QUEUE_ITEMS = 50

#: 终态（到达后不再做兜底重试）。
TERMINAL_STATES = frozenset({"executed", "fallback", "prefilled"})
ALLOWED_ACK_STATES = frozenset({"claimed", "prefilled", "executed", "pending"})


def queue_key(user_id: int) -> str:
    return QUEUE_KEY_FMT.format(user_id=int(user_id))


def presence_key(user_id: int) -> str:
    return PRESENCE_KEY_FMT.format(user_id=int(user_id))


def tts_playing_key(user_id: int) -> str:
    return TTS_PLAYING_KEY_FMT.format(user_id=int(user_id))


def task_idem_key(user_id: int, request_id: str) -> str:
    return TASK_IDEM_KEY_FMT.format(user_id=int(user_id), request_id=request_id)


def lock_key(user_id: int, request_id: str) -> str:
    """跨进程认领锁键：守护与 FastAPI 两个进程靠 ``SET NX`` 原子裁决谁先认领。"""
    return f"verbot:wake:lock:{int(user_id)}:{request_id}"


async def _try_acquire_lock(
    redis: Any, user_id: int, request_id: str, owner: str, ttl_s: int
) -> bool:
    """尝试原子占锁（优先 ``SET NX``；测试替身不支持 ``nx`` 时退回读判）。"""
    key = lock_key(user_id, request_id)
    token = f"{owner}:{uuid.uuid4().hex[:12]}"
    try:
        res = await redis.set(key, token, nx=True, ex=ttl_s)
        # redis-py SET NX 成功返回 True 或 b"OK"，冲突返回 None
        if bool(res) or res == "OK":
            return True
        # 部分测试替身 set(**kw) 静默忽略 nx 并返回 None：读回值若是本 token 则算成功
        cur = await redis.get(key)
        if isinstance(cur, bytes):
            cur = cur.decode("utf-8", errors="ignore")
        return cur == token
    except TypeError:
        # 极简单测替身 set() 只收 (key, value, **kw 不含 nx) 或只收 (key, value)
        try:
            existing = await redis.get(key)
            if existing:
                return False
            await redis.set(key, token)
            return True
        except Exception:  # noqa: BLE001
            return True
    except Exception:  # noqa: BLE001
        # Redis 锁不可用时仍由 Java request_id 幂等兜底（绝不因此丢指令）
        logger.debug("认领锁 SET NX 不可用（退回 Java request_id 幂等兜底）", exc_info=True)
        return True


def _decode_str(raw: Any) -> Optional[str]:
    if raw is None:
        return None
    if isinstance(raw, bytes):
        return raw.decode("utf-8", errors="ignore")
    return str(raw)


def _loads_dict(raw: Any) -> Optional[dict[str, Any]]:
    text = _decode_str(raw)
    if not text:
        return None
    try:
        data = json.loads(text)
    except (ValueError, TypeError):
        return None
    return data if isinstance(data, dict) else None


def _loads_list(raw: Any) -> list[dict[str, Any]]:
    text = _decode_str(raw)
    if not text:
        return []
    try:
        data = json.loads(text)
    except (ValueError, TypeError):
        return []
    if not isinstance(data, list):
        return []
    return [x for x in data if isinstance(x, dict)]


async def _redis_set_json(redis: Any, key: str, value: Any, ttl_s: int) -> None:
    payload = json.dumps(value, ensure_ascii=False)
    try:
        await redis.set(key, payload, ex=ttl_s)
    except TypeError:
        # 部分测试替身 set() 不接受 ex 参数
        await redis.set(key, payload)


# ---------------------------------------------------------------------------
# 前端在线状态（presence）
# ---------------------------------------------------------------------------


async def write_presence(redis: Any, user_id: int, data: dict[str, Any]) -> dict[str, Any]:
    payload = dict(data)
    payload["user_id"] = int(user_id)
    payload["at"] = time.time()
    await _redis_set_json(redis, presence_key(user_id), payload, int(PRESENCE_TTL_S))
    return payload


async def read_presence(redis: Any, user_id: int) -> Optional[dict[str, Any]]:
    try:
        raw = await redis.get(presence_key(user_id))
    except Exception:  # noqa: BLE001 - 状态读取失败视为不在线
        return None
    payload = _loads_dict(raw)
    if not payload:
        return None
    at = payload.get("at")
    try:
        ts = float(at)
    except (TypeError, ValueError):
        return None
    if time.time() - ts > PRESENCE_TTL_S + 0.5:
        return None
    return payload


def is_ui_ready_for_command(presence: Optional[dict[str, Any]]) -> bool:
    """只有「语音页开着 + 唤醒监听开启 + 页面可见 + 未处于按压说话/识别中」才投递给前端。

    用户决策（m00267）：`/voice` 页在线且处于监听可见状态时投递给前端按 `wake_autosubmit`
    处理；页面没开/不可见/未监听时由 Java 直接建任务。
    """
    if not presence:
        return False
    return bool(
        presence.get("listening")
        and presence.get("visible", True)
        and presence.get("voice_page_open")
        and not presence.get("busy", False)
    )


# ---------------------------------------------------------------------------
# 指令队列（pending / claimed / prefilled / executed / fallback）
# ---------------------------------------------------------------------------


async def read_queue(redis: Any, user_id: int) -> list[dict[str, Any]]:
    try:
        return _loads_list(await redis.get(queue_key(user_id)))
    except Exception:  # noqa: BLE001
        return []


async def _write_queue(redis: Any, user_id: int, items: list[dict[str, Any]]) -> None:
    trimmed = items[-MAX_QUEUE_ITEMS:]
    await _redis_set_json(redis, queue_key(user_id), trimmed, QUEUE_TTL_S)


async def enqueue_command(
    redis: Any,
    user_id: int,
    text: str,
    *,
    matched: str = "wake",
    request_id: Optional[str] = None,
    extra: Optional[dict[str, Any]] = None,
) -> dict[str, Any]:
    item: dict[str, Any] = {
        "request_id": request_id or uuid.uuid4().hex,
        "text": text,
        "matched": matched,
        "at": time.time(),
        "user_id": int(user_id),
        "state": "pending",
        "task_id": None,
    }
    if extra:
        for k, v in extra.items():
            if k not in ("request_id", "state", "task_id"):
                item[k] = v
    items = await read_queue(redis, user_id)
    items.append(item)
    await _write_queue(redis, user_id, items)
    return item


async def list_pending_items(redis: Any, user_id: int) -> list[dict[str, Any]]:
    """返回尚未进入终态的条目（pending / claimed）。"""
    items = await read_queue(redis, user_id)
    return [i for i in items if str(i.get("state")) not in TERMINAL_STATES]


async def find_item(redis: Any, user_id: int, request_id: str) -> Optional[dict[str, Any]]:
    for item in await read_queue(redis, user_id):
        if str(item.get("request_id")) == request_id:
            return item
    return None


async def _update_item(
    redis: Any, user_id: int, request_id: str, mutate
) -> Optional[dict[str, Any]]:
    items = await read_queue(redis, user_id)
    found: Optional[dict[str, Any]] = None
    changed = False
    for item in items:
        if str(item.get("request_id")) == request_id:
            if mutate(item):
                changed = True
            found = item
            break
    if changed:
        await _write_queue(redis, user_id, items)
    return found


async def claim_item(redis: Any, user_id: int, request_id: str) -> tuple[bool, Optional[dict[str, Any]]]:
    """跨进程原子认领（先抢 ``SET NX`` 锁，再改队列状态；仅 ``pending`` 可认领）。"""
    item = await find_item(redis, user_id, request_id)
    if item is None or item.get("state") != "pending":
        return False, item
    if not await _try_acquire_lock(redis, user_id, request_id, "ui", 120):
        return False, item
    item_now = await find_item(redis, user_id, request_id)
    if item_now is None or item_now.get("state") in TERMINAL_STATES:
        return False, item_now
    claimed_at = time.time()

    def _do(row: dict[str, Any]) -> bool:
        row["state"] = "claimed"
        row["claimed_by"] = "ui"
        row["claimed_at"] = claimed_at
        return True

    updated = await _update_item(redis, user_id, request_id, _do)
    return True, updated


async def ack_item(
    redis: Any,
    user_id: int,
    request_id: str,
    *,
    ok: bool = True,
    task_id: Optional[int] = None,
    state: Optional[str] = None,
) -> tuple[bool, Optional[dict[str, Any]]]:
    """前端处理结果回执。

    - ``ok=True``：写入 ``executed``（有 task_id）或 ``prefilled``（默认）或显式 ``state``；
      若带 ``task_id`` 同时写 ``verbot:wake:task:{user_id}:{request_id} = task_id``，
      与 Java ``InternalWakeServiceImpl`` 的幂等键互认，任何迟到的 Java 兜底都会直接返回原 task_id。
    - ``ok=False``：释放回 ``pending``（供立即兜底），返回时 ``item["state"] == "pending"``。
    """

    def _mutate(item: dict[str, Any]) -> bool:
        if ok:
            target = state if state in ALLOWED_ACK_STATES else ("executed" if task_id is not None else "prefilled")
            item["state"] = target
            if task_id is not None:
                item["task_id"] = int(task_id)
            item["acked_at"] = time.time()
        else:
            item["state"] = "pending"
            item.pop("claimed_at", None)
        return True

    updated = await _update_item(redis, user_id, request_id, _mutate)
    if updated is None:
        return False, None
    if not ok or updated.get("state") in TERMINAL_STATES:
        try:
            await redis.delete(lock_key(user_id, request_id))
        except Exception:  # noqa: BLE001
            pass
    if ok and task_id is not None:
        try:
            await redis.set(task_idem_key(user_id, request_id), str(int(task_id)), ex=TASK_IDEM_TTL_S)
        except TypeError:
            await redis.set(task_idem_key(user_id, request_id), str(int(task_id)))
        except Exception:  # noqa: BLE001 - 幂等缓存写失败不影响本次 ack 回执
            logger.debug("写 Java 幂等 task_id 映射失败", exc_info=True)
    return True, updated


async def mark_fallback_done(
    redis: Any, user_id: int, request_id: str, *, ok: bool
) -> Optional[dict[str, Any]]:
    """守护侧兜底执行后更新队列状态（成功 → ``fallback``；失败 → 回 ``pending`` 等下轮重试）。"""

    def _mutate(item: dict[str, Any]) -> bool:
        item["state"] = "fallback" if ok else "pending"
        item["fallback_at"] = time.time()
        item["fallback_ok"] = bool(ok)
        return True

    return await _update_item(redis, user_id, request_id, _mutate)


async def mark_claim_for_fallback(
    redis: Any,
    user_id: int,
    request_id: str,
    *,
    allow_ui_takeover: bool = False,
) -> Optional[dict[str, Any]]:
    """兜底触发时原子抢占 ``claimed_by="fallback"``。

    - 正常 ``pending`` 路径用 ``SET NX`` 与前端 ``claim_item`` 互斥，前端先抢到则放弃；
    - ``claimed_by="ui"`` 默认**不抢**（保护用户正在页面上预填/执行的指令），只有调用方
      明确判断已超 ``ack_timeout`` 并传 ``allow_ui_takeover=True`` 时才接管；
      即便极端并发同时建单，Java ``request_id`` Redis 幂等键仍保证只产生一个任务。
    """

    def _mutate(item: dict[str, Any]) -> bool:
        if item.get("state") in TERMINAL_STATES:
            return False
        if item.get("state") == "claimed" and item.get("claimed_by") == "fallback":
            return False
        item["prev_state"] = item.get("state")
        item["state"] = "claimed"
        item["claimed_by"] = "fallback"
        item["claimed_at"] = time.time()
        return True

    item = await find_item(redis, user_id, request_id)
    if item is None or item.get("state") in TERMINAL_STATES:
        return None
    if item.get("claimed_by") == "fallback":
        return None
    if not allow_ui_takeover:
        if item.get("state") == "claimed" and item.get("claimed_by") == "ui":
            return None
        if not await _try_acquire_lock(redis, user_id, request_id, "fallback", 120):
            return None
    else:
        try:
            await redis.set(lock_key(user_id, request_id), f"fallback:{uuid.uuid4().hex[:12]}")
        except Exception:  # noqa: BLE001
            pass
    # 抢锁后复核一次状态，避免刚被前端 ack 成终态又覆盖
    check = await find_item(redis, user_id, request_id)
    if check is None or check.get("state") in TERMINAL_STATES or check.get("claimed_by") == "fallback":
        return None
    updated = await _update_item(redis, user_id, request_id, _mutate)
    if updated is not None and updated.get("claimed_by") == "fallback":
        return updated
    return None


# ---------------------------------------------------------------------------
# TTS 播报状态（回声抑制）
# ---------------------------------------------------------------------------


async def write_tts_playing(
    redis: Any,
    user_id: int,
    *,
    playing: bool,
    text: str = "",
    duration_ms: Optional[int] = None,
) -> None:
    now = time.time()
    if playing:
        est = min(120.0, max(5.0, (duration_ms or 15000) / 1000.0 + 5.0))
        until = now + est
    else:
        until = 0.0
    payload = {"playing": bool(playing), "text": text or "", "until": until, "at": now}
    await _redis_set_json(redis, tts_playing_key(user_id), payload, 150)


async def read_tts_playing(redis: Any, user_id: int) -> dict[str, Any]:
    try:
        raw = await redis.get(tts_playing_key(user_id))
    except Exception:  # noqa: BLE001
        return {"playing": False, "text": ""}
    payload = _loads_dict(raw)
    if not payload or not payload.get("playing"):
        return {"playing": False, "text": ""}
    try:
        until = float(payload.get("until") or 0.0)
    except (TypeError, ValueError):
        until = 0.0
    if until and time.time() > until:
        return {"playing": False, "text": ""}
    return {"playing": True, "text": str(payload.get("text") or "")}


__all__ = [
    "PRESENCE_TTL_S",
    "TERMINAL_STATES",
    "queue_key",
    "presence_key",
    "tts_playing_key",
    "task_idem_key",
    "lock_key",
    "write_presence",
    "read_presence",
    "is_ui_ready_for_command",
    "read_queue",
    "enqueue_command",
    "list_pending_items",
    "find_item",
    "claim_item",
    "ack_item",
    "mark_fallback_done",
    "mark_claim_for_fallback",
    "write_tts_playing",
    "read_tts_playing",
]
