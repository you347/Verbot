"""本文件用途
------------
本地持久 Effect 队列（P5/V4，闭合 ``baseline-runtime.md`` §2 F4）：把 Python 侧的
跨进程动作（回调 Java / WS 通知 / plan 续跑）先落 SQLite，再执行；进程重启后按
``(kind, seq)`` 重放**允许重放**的部分。

依据规格
--------
- ``ds-superAgent/AGENT-EXECUTION-SPEC.md`` §4.6（``effects.sqlite`` 原 8 列）、§V4
  （``AGENT-EXECUTION-SPEC.md:392-401``）：``enqueue`` / ``drain`` / ``mark_dead``、
  SQLite WAL、单连接 + ``asyncio.to_thread``、``notify`` 不重放。
- ``ds-superAgent/dsh-superagent-拆解.md`` §4.9（M-3/M-4）：``Later``（推迟不计失败）、
  ``ordered``（``(kind, seq)`` 保序）、``quiet``（不污染健康面板）、``generation``
  （执行中被新 payload 替换时旧尝试不得覆盖新行）、Outbox（先写后发）。
- ``doc/电子规划/p5/T0-裁决记录.md`` T0-4：``effects_db_path`` 由 ``config.py`` 新增
  （``VERBOT_EFFECTS_DB``）；``effects_pending`` 真源在 Python ``/health``。

用户裁决（必须遵守）
--------------------
1. **M-3 四项真实现**：表在 SPEC 8 列之外必须有 ``seq`` / ``generation`` / ``quiet``，
   且 ``Later`` 语义必须真实生效（``state='later'``、不增 ``attempts``）。
2. **launch 不落密钥、不重放**：本库只收 ``callback`` / ``notify`` / ``resume`` 三类；
   **禁止**写入 ``TaskExecuteRequest.agent_config``（含 API Key）或任何密钥。
   启动任务（launch）的跨重启恢复交给 V2 ``task_runs`` + Java retry/run watchdog，
   本模块**不实现** launch 重放（验收记录标注偏差）。
3. **M-4**：只对回调做 outbox；WS/notify 不补发（启动时 pending notify → ``dropped``）。
4. **resume 重放推迟到 V7**：Python 当前没有可靠的幂等判定（无法在不新增 Java 状态
   查询的前提下知道任务是否已 resume），重放会重复续跑。``EffectQueue`` 保留对
   ``resume`` kind 的通用存取能力（表/claim/drain 不特判），但 V4 **不注册**
   producer/handler（``orchestrator.build_effect_handlers`` 只含 callback/notify），
   因此 V4 只保证 **callback/notify** 的持久化；resume 重放留待 V7 或后续新增
   Java 状态查询后实现。

实现状态
--------
真实实现（不 mock）：SQLite WAL + ``busy_timeout`` + 单连接 + ``asyncio.Lock`` +
``asyncio.to_thread``；所有状态迁移都做 ``generation`` 校验。

已知取舍（写入验收记录）
------------------------
- **严格保序会造成同类队头阻塞**：``drain`` 按 ``(kind, seq)`` 顺序串行执行；某条
  callback 卡在 1/3/9 退避时，同 kind 后续条目必须等它结束。跨 kind 按 ``kind``
  字典序分组，不做优先级插队。
- **notify 丢失**：进程崩溃时停在 ``pending`` 的 notify 在下次启动被直接置
  ``dropped``，用户可能收不到过期播报（M-4 的明确取舍）。
- **崩溃遗留的 ``running``**：单进程模型下不存在其他消费者，启动时统一回退成
  ``pending`` 再重放（否则 kill -9 会留下永远无法 claim 的行）。
- **resume 不重放**：V4 不产生 ``resume`` 行；正常用户续跑仍由
  ``submit_user_input → _resume_task_graph`` 直连完成，跨重启不自动续跑
  （用户可重新提交追问，V7 覆盖）。
"""

from __future__ import annotations

import asyncio
import json
import logging
import sqlite3
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Awaitable, Callable, Mapping, Optional

from app.core.config import AI_PYTHON_DIR, settings

logger = logging.getLogger(__name__)

#: 三种 effect 类别（顺序即 ``drain`` 的分组顺序：callback → notify → resume）。
#: ``resume`` 为保留 kind：V4 不注册 producer/handler（见模块 docstring 第 4 条）。
KIND_CALLBACK = "callback"
KIND_NOTIFY = "notify"
KIND_RESUME = "resume"

STATE_PENDING = "pending"
STATE_RUNNING = "running"
STATE_LATER = "later"
STATE_DONE = "done"
STATE_DEAD = "dead"
STATE_DROPPED = "dropped"

#: 允许 ``pending_count`` 统计的“未完成”状态：pending / running / later
#: （``quiet`` 过滤另算，见 ``_pending_count_sync``）

#: 禁止进入 SQLite 的载荷字段名（与密钥/Agent 配置相关；值不参与判断）
_FORBIDDEN_PAYLOAD_KEYS = frozenset(
    {
        "agent_config",
        "api_key",
        "apikey",
        "access_token",
        "refresh_token",
        "authorization",
        "internal_key",
        "jwt_secret",
        "password",
        "secret",
    }
)

_SCHEMA = """
CREATE TABLE IF NOT EXISTS effect (
  kind TEXT NOT NULL,
  key TEXT NOT NULL,
  payload TEXT NOT NULL,
  state TEXT NOT NULL DEFAULT 'pending',
  attempts INTEGER NOT NULL DEFAULT 0,
  due_at INTEGER NOT NULL,
  last_error TEXT,
  created_at INTEGER NOT NULL,
  updated_at INTEGER NOT NULL,
  seq INTEGER NOT NULL,
  generation INTEGER NOT NULL DEFAULT 1,
  quiet INTEGER NOT NULL DEFAULT 0,
  dead_replays INTEGER NOT NULL DEFAULT 0,
  PRIMARY KEY (kind, key)
);
CREATE INDEX IF NOT EXISTS idx_effect_due ON effect(state, due_at);
CREATE INDEX IF NOT EXISTS idx_effect_seq ON effect(kind, seq);
"""

Handler = Callable[[dict[str, Any]], Awaitable[None]]


def _now_ms() -> int:
    """当前 epoch 毫秒（``due_at`` 口径）。"""
    return int(time.time() * 1000)


class EffectLater(Exception):
    """Handler 主动推迟（M-3 ``Later``）：不计失败，只改 ``due_at``。

    Args:
        delay_ms: 相对当前时间的推迟毫秒数（必须 >= 0）。
        reason: 写入 ``last_error`` 的可读原因（不当作错误计数）。
    """

    def __init__(self, delay_ms: int, reason: str = "") -> None:
        super().__init__(reason or f"later:{delay_ms}ms")
        self.delay_ms = max(0, int(delay_ms))
        self.reason = reason


@dataclass(frozen=True)
class ClaimedEffect:
    """``claim_due`` 返回的一条已置 ``running`` 的 effect。"""

    kind: str
    key: str
    payload: dict[str, Any]
    generation: int
    attempts: int
    seq: int


def _assert_payload_safe(payload: Any) -> None:
    """拒绝把密钥/``agent_config`` 写进 SQLite（用户裁决）。

    只检查 **dict 的键名**（递归），不读取值，避免误把业务文本当密钥扫描。
    """
    if not isinstance(payload, Mapping):
        raise TypeError("effect payload 必须是 dict（JSON object）")
    stack: list[Any] = [payload]
    while stack:
        item = stack.pop()
        if isinstance(item, Mapping):
            for key, value in item.items():
                if str(key).strip().lower() in _FORBIDDEN_PAYLOAD_KEYS:
                    raise ValueError(f"effect payload 禁止包含字段：{key}")
                stack.append(value)
        elif isinstance(item, (list, tuple)):
            stack.extend(item)


def _default_path() -> Path:
    """解析 ``settings.effects_db_path``（相对路径基于 ``ai-python/``）。"""
    raw = Path(settings.effects_db_path)
    return raw if raw.is_absolute() else (AI_PYTHON_DIR / raw).resolve()


class EffectQueue:
    """SQLite 持久 Effect 队列（单连接 + 异步锁 + 线程池）。

    Args:
        path: ``effects.sqlite`` 路径；缺省取 ``settings.effects_db_path``。
        max_attempts: ``fail`` 达到该次数后置 ``dead``（默认 3）。
        retry_base_delay: 退避基准秒（默认 1，配合 factor=3 得到 1/3/9）。
        retry_factor: 退避倍数（默认 3）。
    """

    def __init__(
        self,
        path: Optional[str | Path] = None,
        *,
        max_attempts: int = 3,
        retry_base_delay: float = 1.0,
        retry_factor: float = 3.0,
    ) -> None:
        self._path = Path(path) if path is not None else _default_path()
        if not self._path.is_absolute():
            self._path = (AI_PYTHON_DIR / self._path).resolve()
        self._max_attempts = max(1, int(max_attempts))
        self._retry_base_delay = max(0.0, float(retry_base_delay))
        self._retry_factor = max(1.0, float(retry_factor))
        self._conn: Optional[sqlite3.Connection] = None
        self._lock = asyncio.Lock()
        #: P5/R6：drain 互斥（启动期 drain 与人工重放接口不得并发重放同一行）。
        self._drain_lock = asyncio.Lock()

    @property
    def path(self) -> Path:
        return self._path

    # ---------------- 连接管理 ----------------

    def _connect_sync(self) -> sqlite3.Connection:
        """建立连接并建表（幂等；只在第一次真正打开文件）。"""
        if self._conn is not None:
            return self._conn
        self._path.parent.mkdir(parents=True, exist_ok=True)
        conn = sqlite3.connect(str(self._path), check_same_thread=False)
        conn.execute("PRAGMA journal_mode=WAL")
        conn.execute("PRAGMA busy_timeout=5000")
        conn.execute("PRAGMA synchronous=NORMAL")
        conn.executescript(_SCHEMA)
        # D1 幂等迁移：旧库补 dead_replays 列（新库建表时已含）
        columns = {row[1] for row in conn.execute("PRAGMA table_info(effect)").fetchall()}
        if "dead_replays" not in columns:
            conn.execute(
                "ALTER TABLE effect ADD COLUMN dead_replays INTEGER NOT NULL DEFAULT 0"
            )
            logger.info("Effect 队列迁移：新增 dead_replays 列")
        conn.commit()
        self._conn = conn
        logger.info("Effect 队列已就绪：%s", self._path)
        return conn

    async def ensure_ready(self) -> None:
        """显式打开数据库（启动钩子调用，便于尽早暴露路径/权限问题）。"""
        await self._run(self._connect_sync)

    async def close(self) -> None:
        """关闭连接（应用关闭时调用）。"""
        async with self._lock:
            self._close_sync()

    def close_sync(self) -> None:
        """同步关闭（测试/进程退出兜底；正常路径用 ``close``）。"""
        self._close_sync()

    def _close_sync(self) -> None:
        if self._conn is not None:
            try:
                self._conn.close()
            except Exception:  # noqa: BLE001 - 关闭失败不影响退出
                logger.debug("关闭 Effect 队列连接失败", exc_info=True)
            self._conn = None

    async def _run(self, fn: Callable[..., Any], *args: Any) -> Any:
        async with self._lock:
            return await asyncio.to_thread(fn, *args)

    # ---------------- 入队 ----------------

    async def enqueue(
        self,
        kind: str,
        key: str,
        payload: Mapping[str, Any],
        *,
        due_at: Optional[int] = None,
        quiet: bool = False,
    ) -> tuple[int, int]:
        """写入/替换一条 effect，返回 ``(seq, generation)``。

        - 新行：``seq = MAX(seq)+1``（全局单调），``generation = 1``；
        - 已存在（任意状态）：替换 payload/quiet/due_at，``generation + 1``、
          ``state='pending'``、``attempts=0``；旧 worker 之后的
          ``complete/fail/defer`` 因 generation 不匹配而 **no-op**，不会删除新行；
        - payload 必须是业务 JSON dict，且不得含密钥/``agent_config``。
        """
        _assert_payload_safe(payload)
        payload_json = json.dumps(dict(payload), ensure_ascii=False, sort_keys=True)
        return await self._run(self._enqueue_sync, kind, key, payload_json, due_at, bool(quiet))

    def _enqueue_sync(
        self,
        kind: str,
        key: str,
        payload_json: str,
        due_at: Optional[int],
        quiet: bool,
    ) -> tuple[int, int]:
        conn = self._connect_sync()
        now = _now_ms()
        due = now if due_at is None else int(due_at)
        with conn:
            row = conn.execute(
                "SELECT seq FROM effect WHERE kind=? AND key=?", (kind, key)
            ).fetchone()
            if row is None:
                seq = int(
                    conn.execute("SELECT COALESCE(MAX(seq), 0) FROM effect").fetchone()[0]
                ) + 1
                conn.execute(
                    "INSERT INTO effect (kind, key, payload, state, attempts, due_at, "
                    "last_error, created_at, updated_at, seq, generation, quiet) "
                    "VALUES (?, ?, ?, 'pending', 0, ?, NULL, ?, ?, ?, 1, ?)",
                    (kind, key, payload_json, due, now, now, seq, 1 if quiet else 0),
                )
                return seq, 1
            seq = int(row[0])
            conn.execute(
                "UPDATE effect SET payload=?, state='pending', attempts=0, due_at=?, "
                "last_error=NULL, updated_at=?, generation=generation+1, quiet=? "
                "WHERE kind=? AND key=?",
                (payload_json, due, now, 1 if quiet else 0, kind, key),
            )
            generation = int(
                conn.execute(
                    "SELECT generation FROM effect WHERE kind=? AND key=?", (kind, key)
                ).fetchone()[0]
            )
        return seq, generation

    # ---------------- 领取与状态迁移 ----------------

    async def claim_due(self, limit: int = 50) -> list[ClaimedEffect]:
        """领取 ``due_at <= now`` 的 ``pending``/``later``，按 ``(kind, seq)`` 保序。"""
        return await self._run(self._claim_due_sync, max(1, int(limit)))

    def _claim_due_sync(self, limit: int) -> list[ClaimedEffect]:
        conn = self._connect_sync()
        now = _now_ms()
        claimed: list[ClaimedEffect] = []
        with conn:
            rows = conn.execute(
                "SELECT kind, key, payload, generation, attempts, seq FROM effect "
                "WHERE state IN ('pending','later') AND due_at<=? "
                "ORDER BY kind, seq LIMIT ?",
                (now, limit),
            ).fetchall()
            for kind, key, payload_json, generation, attempts, seq in rows:
                cursor = conn.execute(
                    "UPDATE effect SET state='running', updated_at=? "
                    "WHERE kind=? AND key=? AND generation=? AND state IN ('pending','later')",
                    (now, kind, key, generation),
                )
                if not cursor.rowcount:
                    continue
                claimed.append(
                    ClaimedEffect(
                        kind=str(kind),
                        key=str(key),
                        payload=json.loads(payload_json),
                        generation=int(generation),
                        attempts=int(attempts),
                        seq=int(seq),
                    )
                )
        return claimed

    async def complete(self, kind: str, key: str, generation: int) -> bool:
        """标记成功；generation 不匹配（行已被新 payload 替换）时为 no-op。"""
        return bool(await self._run(self._complete_sync, kind, key, int(generation)))

    def _complete_sync(self, kind: str, key: str, generation: int) -> bool:
        conn = self._connect_sync()
        with conn:
            cursor = conn.execute(
                "UPDATE effect SET state='done', last_error=NULL, updated_at=? "
                "WHERE kind=? AND key=? AND generation=? AND state IN ('pending','running')",
                (_now_ms(), kind, key, generation),
            )
        return bool(cursor.rowcount)

    async def fail(self, kind: str, key: str, generation: int, error: str) -> bool:
        """记录一次失败：``attempts+1``；达到 ``max_attempts`` → ``dead``。

        未达上限时 ``due_at = now + 1/3/9 秒``，``state='pending'``（与回调客户端
        的 1/3/9 退避常量同构；回调适配层不走这里，见 ``java_callback``）。
        """
        return bool(await self._run(self._fail_sync, kind, key, int(generation), str(error)))

    def _fail_sync(self, kind: str, key: str, generation: int, error: str) -> bool:
        conn = self._connect_sync()
        now = _now_ms()
        with conn:
            row = conn.execute(
                "SELECT attempts FROM effect WHERE kind=? AND key=? AND generation=?",
                (kind, key, generation),
            ).fetchone()
            if row is None:
                return False
            attempts = int(row[0]) + 1
            if attempts >= self._max_attempts:
                conn.execute(
                    "UPDATE effect SET state='dead', attempts=?, last_error=?, updated_at=? "
                    "WHERE kind=? AND key=? AND generation=?",
                    (attempts, error[:1000], now, kind, key, generation),
                )
            else:
                delay_ms = int(
                    self._retry_base_delay * 1000 * (self._retry_factor ** (attempts - 1))
                )
                conn.execute(
                    "UPDATE effect SET state='pending', attempts=?, due_at=?, last_error=?, "
                    "updated_at=? WHERE kind=? AND key=? AND generation=?",
                    (attempts, now + delay_ms, error[:1000], now, kind, key, generation),
                )
        return True

    async def defer(
        self, kind: str, key: str, generation: int, due_at: int, reason: str
    ) -> bool:
        """``Later``：置 ``state='later'``，更新 ``due_at``，**``attempts`` 不变**。"""
        return bool(
            await self._run(
                self._defer_sync, kind, key, int(generation), int(due_at), str(reason)
            )
        )

    def _defer_sync(
        self, kind: str, key: str, generation: int, due_at: int, reason: str
    ) -> bool:
        conn = self._connect_sync()
        with conn:
            cursor = conn.execute(
                "UPDATE effect SET state='later', due_at=?, last_error=?, updated_at=? "
                "WHERE kind=? AND key=? AND generation=? AND state IN ('pending','running')",
                (due_at, reason[:1000], _now_ms(), kind, key, generation),
            )
        return bool(cursor.rowcount)

    async def mark_dead(self, kind: str, key: str, generation: int, error: str) -> bool:
        """直接置 ``dead``（回调适配层在自身 1/3/9 耗尽后调用，队列不再重复退避）。"""
        return bool(
            await self._run(self._mark_dead_sync, kind, key, int(generation), str(error))
        )

    def _mark_dead_sync(self, kind: str, key: str, generation: int, error: str) -> bool:
        conn = self._connect_sync()
        with conn:
            cursor = conn.execute(
                "UPDATE effect SET state='dead', last_error=?, updated_at=? "
                "WHERE kind=? AND key=? AND generation=? "
                "AND state IN ('pending','running','later')",
                (error[:1000], _now_ms(), kind, key, generation),
            )
        return bool(cursor.rowcount)

    async def mark_dropped(
        self, kind: str, key: str, reason: Optional[str] = None
    ) -> bool:
        """置 ``dropped``（不重放：启动时 notify / 无法恢复 ctx 的 resume）。"""
        return bool(await self._run(self._mark_dropped_sync, kind, key, reason))

    def _mark_dropped_sync(self, kind: str, key: str, reason: Optional[str]) -> bool:
        conn = self._connect_sync()
        with conn:
            cursor = conn.execute(
                "UPDATE effect SET state='dropped', last_error=?, updated_at=? "
                "WHERE kind=? AND key=? AND state IN ('pending','running','later')",
                (reason[:1000] if reason else None, _now_ms(), kind, key),
            )
        return bool(cursor.rowcount)

    # ---------------- 健康面板 ----------------

    async def pending_count(self, include_quiet: bool = False) -> int:
        """未完成条数（``pending/running/later``）；默认排除 ``quiet=1``。"""
        return int(await self._run(self._pending_count_sync, bool(include_quiet)))

    def _pending_count_sync(self, include_quiet: bool) -> int:
        conn = self._connect_sync()
        sql = (
            "SELECT COUNT(*) FROM effect WHERE state IN ('pending','running','later')"
        )
        params: tuple[Any, ...] = ()
        if not include_quiet:
            sql += " AND quiet=0"
        return int(conn.execute(sql, params).fetchone()[0])

    async def dead_count(self) -> int:
        """``dead`` 条数（只读；供 ``/health`` 暴露）。"""
        return int(await self._run(self._dead_count_sync))

    def _dead_count_sync(self) -> int:
        conn = self._connect_sync()
        return int(
            conn.execute("SELECT COUNT(*) FROM effect WHERE state='dead'").fetchone()[0]
        )

    # ---------------- 启动重放 ----------------

    async def retry_dead(self, limit: int = 50, force: bool = False) -> int:
        """把 ``dead`` 行改回 ``pending``，返回本次重放条数（D1 自动补偿）。

        - 自动模式（``force=False``）：只取 ``dead_replays=0`` 的行，每行只自动补一次；
        - 人工模式（``force=True``）：跳过 ``dead_replays`` 限制，可反复显式重放；
        - 两种模式都**排除 ``notify``**（M-4：WS 离线不补发，不得自动重放）。
        """
        return int(await self._run(self._retry_dead_sync, max(1, int(limit)), bool(force)))

    def _retry_dead_sync(self, limit: int, force: bool) -> int:
        conn = self._connect_sync()
        now = _now_ms()
        sql = "SELECT kind, key FROM effect WHERE state='dead' AND kind<>'notify'"
        if not force:
            sql += " AND dead_replays=0"
        sql += " ORDER BY kind, seq LIMIT ?"
        replayed = 0
        with conn:
            rows = conn.execute(sql, (limit,)).fetchall()
            for kind, key in rows:
                cursor = conn.execute(
                    "UPDATE effect SET state='pending', attempts=0, due_at=?, "
                    "generation=generation+1, dead_replays=dead_replays+1, "
                    "last_error=NULL, updated_at=? "
                    "WHERE kind=? AND key=? AND state='dead'",
                    (now, now, kind, key),
                )
                replayed += int(cursor.rowcount)
        return replayed

    async def drain(
        self,
        handlers: Mapping[str, Handler],
        *,
        replay_notify: bool = False,
        limit: int = 100,
        max_batches: int = 20,
    ) -> int:
        """重放未完成 effect，返回本轮实际处理条数。

        顺序：先把崩溃遗留的 ``running`` 回退为 ``pending``；``replay_notify=False``
        时把所有 ``pending/later`` 的 notify 置 ``dropped``（WS 离线不补发，M-4）；
        然后按 ``(kind, seq)`` 串行 claim + 执行。

        Handler 契约：
        - 正常返回 → ``complete``；
        - 抛 :class:`EffectLater` → ``defer``（不计失败）；
        - 其他异常 → ``fail``（1/3/9 退避，3 次后 ``dead``）。

        严格保序意味着同类队头阻塞（见模块 docstring）。

        P5/R6：与启动期 drain、人工重放接口共用 ``_drain_lock``，同一进程内
        同一时刻只有一轮 drain，避免并发重复 claim。
        """
        async with self._drain_lock:
            return await self._drain_locked(
                handlers,
                replay_notify=replay_notify,
                limit=limit,
                max_batches=max_batches,
            )

    async def _drain_locked(
        self,
        handlers: Mapping[str, Handler],
        *,
        replay_notify: bool,
        limit: int,
        max_batches: int,
    ) -> int:
        """``drain`` 的实际执行体（调用方必须已持有 ``_drain_lock``）。"""
        await self._run(self._recover_running_sync)
        if not replay_notify:
            dropped = await self._run(self._drop_pending_notify_sync)
            if dropped:
                logger.info("启动丢弃未发送的 notify effect：%s 条（M-4 不补发）", dropped)

        handled = 0
        for _ in range(max(1, int(max_batches))):
            claimed = await self.claim_due(limit)
            if not claimed:
                break
            for item in claimed:
                handled += 1
                handler = handlers.get(item.kind)
                if handler is None:
                    logger.error(
                        "Effect 重放缺少 handler：kind=%s key=%s（按失败退避）",
                        item.kind, item.key,
                    )
                    await self.fail(
                        item.kind, item.key, item.generation,
                        f"no handler for kind={item.kind}",
                    )
                    continue
                try:
                    await handler(item.payload)
                except EffectLater as later:
                    await self.defer(
                        item.kind, item.key, item.generation,
                        _now_ms() + later.delay_ms, later.reason or "later",
                    )
                except Exception as exc:  # noqa: BLE001 - 单条失败不影响后续条目
                    logger.warning(
                        "Effect 重放失败：kind=%s key=%s attempt=%s error=%s",
                        item.kind, item.key, item.attempts + 1, type(exc).__name__,
                    )
                    await self.fail(
                        item.kind, item.key, item.generation,
                        f"{type(exc).__name__}: {exc}",
                    )
                else:
                    await self.complete(item.kind, item.key, item.generation)
        return handled

    def _recover_running_sync(self) -> int:
        """崩溃遗留的 ``running`` 回退为 ``pending``（单进程模型，无其他消费者）。"""
        conn = self._connect_sync()
        with conn:
            cursor = conn.execute(
                "UPDATE effect SET state='pending', updated_at=? WHERE state='running'",
                (_now_ms(),),
            )
        if cursor.rowcount:
            logger.info("Effect 队列回退崩溃遗留的 running 行：%s 条", cursor.rowcount)
        return int(cursor.rowcount)

    def _drop_pending_notify_sync(self) -> int:
        conn = self._connect_sync()
        with conn:
            cursor = conn.execute(
                "UPDATE effect SET state='dropped', last_error='notify_not_replayed', "
                "updated_at=? WHERE kind='notify' AND state IN ('pending','later')",
                (_now_ms(),),
            )
        return int(cursor.rowcount)


# ---------------------------------------------------------------------------
# 进程内单例
# ---------------------------------------------------------------------------

_effect_queue: Optional[EffectQueue] = None


def get_effect_queue() -> EffectQueue:
    """获取进程内单例（首次调用按 ``settings.effects_db_path`` 构造，不立即建表）。"""
    global _effect_queue
    if _effect_queue is None:
        _effect_queue = EffectQueue()
    return _effect_queue


def get_effect_queue_if_ready() -> Optional[EffectQueue]:
    """获取**已初始化**的队列；未初始化返回 ``None``（保持旧行为，测试不写盘）。"""
    return _effect_queue


def set_effect_queue(queue: Optional[EffectQueue]) -> None:
    """显式注入队列（应用启动/测试）。"""
    global _effect_queue
    _effect_queue = queue


async def close_effect_queue() -> None:
    """关闭并丢弃单例（应用关闭时调用）。"""
    global _effect_queue
    if _effect_queue is not None:
        await _effect_queue.close()
        _effect_queue = None


def reset_effect_queue() -> None:
    """同步关闭并丢弃单例（仅测试隔离用；正常生命周期用 ``close_effect_queue``）。"""
    global _effect_queue
    if _effect_queue is not None:
        _effect_queue.close_sync()
        _effect_queue = None


__all__ = [
    "ClaimedEffect",
    "EffectLater",
    "EffectQueue",
    "KIND_CALLBACK",
    "KIND_NOTIFY",
    "KIND_RESUME",
    "close_effect_queue",
    "get_effect_queue",
    "get_effect_queue_if_ready",
    "reset_effect_queue",
    "set_effect_queue",
]
