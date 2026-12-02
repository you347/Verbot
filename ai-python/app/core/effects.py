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
4. **resume（H3-03，默认关闭）**：``VERBOT_EFFECT_RESUME_ENABLED=true`` 时，
   恢复重挂先落 ``resume:{recovery_id}`` Effect 并同步执行；``resume_marker``
   持久化 ``graph_started``，启动 drain 只重放未开始过的行，已开始的一律置 dead。
   关闭时不注册 producer/handler（``orchestrator.build_effect_handlers`` 只含
   callback/notify），保持 H3-02 直连语义。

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
- **崩溃遗留的 ``running``（多 worker 租约）**：``claim`` 写入进程实例级 ``owner``
  与 ``lease_expires_at``；启动/每轮 drain 只把「租约已过期或为空」的 ``running``
  回退成 ``pending``。未过期租约视为其他 worker 正在执行，不回退、不重复投递；
  租约到期后仍存活的 worker 可能被接管（at-least-once），故 handler 必须幂等
  （callback 以 ``request_id`` 去重）。``_drain_lock`` 仍只保证单进程内 drain 串行。
- **resume 防重放**：H3-03 开启时，``graph_started`` 之前的崩溃可安全重放；
  之后崩溃只置 dead（outcome unknown），不自动重复发卡/续跑。默认关闭时
  不产生 ``resume`` 行，行为与 H3-02 直连一致。
"""

from __future__ import annotations

import asyncio
import json
import logging
import sqlite3
import time
import uuid
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Awaitable, Callable, Mapping, Optional

from app.core.config import AI_PYTHON_DIR, settings

logger = logging.getLogger(__name__)

#: 三种 effect 类别（顺序即 ``drain`` 的分组顺序：callback → notify → resume）。
#: ``resume`` 由 H3-03 在 ``VERBOT_EFFECT_RESUME_ENABLED=true`` 时注册（默认关闭）。
KIND_CALLBACK = "callback"
KIND_NOTIFY = "notify"
KIND_RESUME = "resume"

STATE_PENDING = "pending"
STATE_RUNNING = "running"
STATE_LATER = "later"
STATE_DONE = "done"
STATE_DEAD = "dead"
STATE_DROPPED = "dropped"

#: 默认租约时长（毫秒）。callback handler 最坏耗时 ≈ HTTP 超时 10s × 4 次 +
#: 1/3/9s 退避 ≈ 53s，取 5 分钟留足余量；进程崩溃后最多等一个租约周期再被接管。
DEFAULT_LEASE_MS = 300_000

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
  owner TEXT,
  lease_expires_at INTEGER,
  PRIMARY KEY (kind, key)
);
CREATE INDEX IF NOT EXISTS idx_effect_due ON effect(state, due_at);
CREATE INDEX IF NOT EXISTS idx_effect_seq ON effect(kind, seq);

-- H3-03：resume effect 的 graph_started 守卫（跨重启防自动重放）。
CREATE TABLE IF NOT EXISTS resume_marker (
  resume_key      TEXT PRIMARY KEY,
  task_id         INTEGER NOT NULL,
  source_run_id   TEXT NOT NULL,
  target_run_id   TEXT NOT NULL,
  state           TEXT NOT NULL DEFAULT 'claimed',
  graph_started_at INTEGER,
  claimed_at      INTEGER NOT NULL,
  acked_at        INTEGER,
  last_error      TEXT,
  updated_at      INTEGER NOT NULL
);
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
    """``claim_due`` 返回的一条已置 ``running`` 的 effect。

    ``owner`` 是本次 claim 的租约持有者标识，完成/失败/推迟时必须原样带回，
    防止租约过期被其他 worker 接管后旧持有者覆盖新状态。
    """

    kind: str
    key: str
    payload: dict[str, Any]
    generation: int
    attempts: int
    seq: int
    owner: str


@dataclass(frozen=True)
class ResumeMarker:
    """H3-03 resume 执行标记（``resume:{recovery_id}``）。

    ``graph_started_at`` 非空即表示「图相关动作已开始」：此后崩溃**不得**自动重放，
    否则可能重复发卡/重复续跑；为空时重放是安全的（还没有任何图副作用）。
    """

    resume_key: str
    task_id: int
    source_run_id: str
    target_run_id: str
    state: str
    graph_started_at: Optional[int]
    acked_at: Optional[int]
    last_error: Optional[str]


def _lease_guard(owner: Optional[str]) -> tuple[str, tuple[Any, ...]]:
    """状态迁移的 owner 守卫：给了 ``owner`` 就不许碰其他 worker 的 running 行。

    ``owner=None`` 保持旧调用兼容（例如回调适配层对刚入队的 pending 行直接 complete）。
    """
    if owner is None:
        return "", ()
    return " AND (state<>'running' OR owner=?)", (owner,)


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
    """SQLite 持久 Effect 队列（单连接 + 异步锁 + 线程池 + 跨进程 claim 租约）。

    Args:
        path: ``effects.sqlite`` 路径；缺省取 ``settings.effects_db_path``。
        max_attempts: ``fail`` 达到该次数后置 ``dead``（默认 3）。
        retry_base_delay: 退避基准秒（默认 1，配合 factor=3 得到 1/3/9）。
        retry_factor: 退避倍数（默认 3）。
        lease_ms: claim 租约时长毫秒（默认 :data:`DEFAULT_LEASE_MS`）；同一库上的
            其他 worker 只接管租约已过期的 ``running`` 行。
    """

    def __init__(
        self,
        path: Optional[str | Path] = None,
        *,
        max_attempts: int = 3,
        retry_base_delay: float = 1.0,
        retry_factor: float = 3.0,
        lease_ms: int = DEFAULT_LEASE_MS,
    ) -> None:
        self._path = Path(path) if path is not None else _default_path()
        if not self._path.is_absolute():
            self._path = (AI_PYTHON_DIR / self._path).resolve()
        self._max_attempts = max(1, int(max_attempts))
        self._retry_base_delay = max(0.0, float(retry_base_delay))
        self._retry_factor = max(1.0, float(retry_factor))
        self._lease_ms = max(1, int(lease_ms))
        #: 本实例的租约持有者标识（每次 claim 写入，跨实例唯一）。
        self._owner = uuid.uuid4().hex
        self._conn: Optional[sqlite3.Connection] = None
        self._lock = asyncio.Lock()
        #: P5/R6：drain 互斥（启动期 drain 与人工重放接口不得并发重放同一行）。
        #: 仅在本进程内生效；跨进程互不干扰由 claim 租约保证（P5/B4）。
        self._drain_lock = asyncio.Lock()

    @property
    def path(self) -> Path:
        return self._path

    @property
    def owner(self) -> str:
        """本实例的租约标识（R-07：直发失败路径把它当 ``mark_dead`` 的 owner 守卫，
        避免把其他 worker 已 claim 的 ``running`` 行标成 dead）。"""
        return self._owner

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
        # 幂等迁移：旧库补列（新库建表时已含；可重复执行）
        columns = {row[1] for row in conn.execute("PRAGMA table_info(effect)").fetchall()}
        if "dead_replays" not in columns:
            conn.execute(
                "ALTER TABLE effect ADD COLUMN dead_replays INTEGER NOT NULL DEFAULT 0"
            )
            logger.info("Effect 队列迁移：新增 dead_replays 列")
        if "owner" not in columns:
            conn.execute("ALTER TABLE effect ADD COLUMN owner TEXT")
            logger.info("Effect 队列迁移：新增 owner 列（claim 租约）")
        if "lease_expires_at" not in columns:
            conn.execute("ALTER TABLE effect ADD COLUMN lease_expires_at INTEGER")
            logger.info("Effect 队列迁移：新增 lease_expires_at 列（claim 租约）")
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
                "last_error=NULL, updated_at=?, generation=generation+1, quiet=?, "
                "owner=NULL, lease_expires_at=NULL "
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
        lease_expires_at = now + self._lease_ms
        claimed: list[ClaimedEffect] = []
        with conn:
            rows = conn.execute(
                "SELECT kind, key, payload, generation, attempts, seq FROM effect "
                "WHERE state IN ('pending','later') AND due_at<=? "
                "ORDER BY kind, seq LIMIT ?",
                (now, limit),
            ).fetchall()
            for kind, key, payload_json, generation, attempts, seq in rows:
                # 关键 UPDATE：state/lease 双条件 + 逐行 rowcount 判定。
                # 两个 worker 同时 SELECT 到同一批行时，只有一个能命中（另一个 0 行）。
                cursor = conn.execute(
                    "UPDATE effect SET state='running', owner=?, lease_expires_at=?, "
                    "updated_at=? WHERE kind=? AND key=? AND generation=? "
                    "AND state IN ('pending','later') "
                    "AND (owner IS NULL OR lease_expires_at IS NULL OR lease_expires_at<=?)",
                    (
                        self._owner, lease_expires_at, now,
                        kind, key, generation, now,
                    ),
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
                        owner=self._owner,
                    )
                )
        return claimed

    async def complete(
        self,
        kind: str,
        key: str,
        generation: int,
        *,
        owner: Optional[str] = None,
    ) -> bool:
        """标记成功；generation 不匹配（行已被新 payload 替换）时为 no-op。

        ``owner`` 为 claim 时的租约持有者；给了 owner 时不得覆盖其他 worker 的
        ``running`` 行（租约过期被接管后，旧持有者的完成必须无效）。
        """
        return bool(
            await self._run(self._complete_sync, kind, key, int(generation), owner)
        )

    def _complete_sync(
        self, kind: str, key: str, generation: int, owner: Optional[str]
    ) -> bool:
        conn = self._connect_sync()
        guard_sql, guard_params = _lease_guard(owner)
        with conn:
            cursor = conn.execute(
                "UPDATE effect SET state='done', last_error=NULL, owner=NULL, "
                "lease_expires_at=NULL, updated_at=? "
                "WHERE kind=? AND key=? AND generation=? "
                "AND state IN ('pending','running')" + guard_sql,
                (_now_ms(), kind, key, generation) + guard_params,
            )
        return bool(cursor.rowcount)

    async def fail(
        self,
        kind: str,
        key: str,
        generation: int,
        error: str,
        *,
        owner: Optional[str] = None,
    ) -> bool:
        """记录一次失败：``attempts+1``；达到 ``max_attempts`` → ``dead``。

        未达上限时 ``due_at = now + 1/3/9 秒``，``state='pending'``（与回调客户端
        的 1/3/9 退避常量同构；回调适配层不走这里，见 ``java_callback``）。

        ``owner`` 语义同 :meth:`complete`：租约被接管后旧持有者的失败不得把
        新持有者正在执行的行打回 ``pending``（否则会被第三个 worker 再 claim 一次）。
        """
        return bool(
            await self._run(self._fail_sync, kind, key, int(generation), str(error), owner)
        )

    def _fail_sync(
        self,
        kind: str,
        key: str,
        generation: int,
        error: str,
        owner: Optional[str],
    ) -> bool:
        conn = self._connect_sync()
        now = _now_ms()
        guard_sql, guard_params = _lease_guard(owner)
        with conn:
            row = conn.execute(
                "SELECT attempts FROM effect WHERE kind=? AND key=? AND generation=?"
                + guard_sql,
                (kind, key, generation) + guard_params,
            ).fetchone()
            if row is None:
                return False
            attempts = int(row[0]) + 1
            if attempts >= self._max_attempts:
                conn.execute(
                    "UPDATE effect SET state='dead', attempts=?, last_error=?, "
                    "owner=NULL, lease_expires_at=NULL, updated_at=? "
                    "WHERE kind=? AND key=? AND generation=?" + guard_sql,
                    (attempts, error[:1000], now, kind, key, generation) + guard_params,
                )
            else:
                delay_ms = int(
                    self._retry_base_delay * 1000 * (self._retry_factor ** (attempts - 1))
                )
                conn.execute(
                    "UPDATE effect SET state='pending', attempts=?, due_at=?, last_error=?, "
                    "owner=NULL, lease_expires_at=NULL, updated_at=? "
                    "WHERE kind=? AND key=? AND generation=?" + guard_sql,
                    (attempts, now + delay_ms, error[:1000], now, kind, key, generation)
                    + guard_params,
                )
        return True

    async def defer(
        self,
        kind: str,
        key: str,
        generation: int,
        due_at: int,
        reason: str,
        *,
        owner: Optional[str] = None,
    ) -> bool:
        """``Later``：置 ``state='later'``，更新 ``due_at``，**``attempts`` 不变**。"""
        return bool(
            await self._run(
                self._defer_sync, kind, key, int(generation), int(due_at), str(reason),
                owner,
            )
        )

    def _defer_sync(
        self,
        kind: str,
        key: str,
        generation: int,
        due_at: int,
        reason: str,
        owner: Optional[str],
    ) -> bool:
        conn = self._connect_sync()
        guard_sql, guard_params = _lease_guard(owner)
        with conn:
            cursor = conn.execute(
                "UPDATE effect SET state='later', due_at=?, last_error=?, "
                "owner=NULL, lease_expires_at=NULL, updated_at=? "
                "WHERE kind=? AND key=? AND generation=? "
                "AND state IN ('pending','running')" + guard_sql,
                (due_at, reason[:1000], _now_ms(), kind, key, generation)
                + guard_params,
            )
        return bool(cursor.rowcount)

    async def mark_dead(
        self,
        kind: str,
        key: str,
        generation: int,
        error: str,
        *,
        owner: Optional[str] = None,
    ) -> bool:
        """直接置 ``dead``（回调适配层在自身 1/3/9 耗尽后调用，队列不再重复退避）。

        ``owner`` 为可选租约守卫（R-07 / Harness Phase 0）：给了 owner 时，其他 worker
        已 claim 的 ``running`` 行不会被标 dead；``owner=None`` 保持旧调用兼容
        （只按 generation 校验，与合并前一致）。
        """
        return bool(
            await self._run(
                self._mark_dead_sync, kind, key, int(generation), str(error), owner
            )
        )

    def _mark_dead_sync(
        self, kind: str, key: str, generation: int, error: str, owner: Optional[str]
    ) -> bool:
        conn = self._connect_sync()
        guard_sql, guard_params = _lease_guard(owner)
        with conn:
            cursor = conn.execute(
                "UPDATE effect SET state='dead', last_error=?, owner=NULL, "
                "lease_expires_at=NULL, updated_at=? "
                "WHERE kind=? AND key=? AND generation=? "
                "AND state IN ('pending','running','later')" + guard_sql,
                (error[:1000], _now_ms(), kind, key, generation) + guard_params,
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
                "UPDATE effect SET state='dropped', last_error=?, owner=NULL, "
                "lease_expires_at=NULL, updated_at=? "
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

    # ---------------- H3-03 resume：claim / graph_started / ack / status ----------------

    async def claim_key(self, kind: str, key: str) -> Optional[ClaimedEffect]:
        """领取**指定** ``(kind, key)`` 的 pending/later 行（H3-03 同步续跑入口）。

        与 :meth:`claim_due` 相同的租约/代际守卫；不可领取（不存在、未到期、
        已被其他 worker 领取）时返回 ``None``，由调用方决定 409/重试。
        """
        return await self._run(self._claim_key_sync, kind, key)

    def _claim_key_sync(self, kind: str, key: str) -> Optional[ClaimedEffect]:
        conn = self._connect_sync()
        now = _now_ms()
        lease_expires_at = now + self._lease_ms
        with conn:
            row = conn.execute(
                "SELECT payload, generation, attempts, seq, state, due_at "
                "FROM effect WHERE kind=? AND key=?",
                (kind, key),
            ).fetchone()
            if row is None:
                return None
            payload_json, generation, attempts, seq, state, due_at = row
            if state not in (STATE_PENDING, STATE_LATER) or int(due_at) > now:
                return None
            cursor = conn.execute(
                "UPDATE effect SET state='running', owner=?, lease_expires_at=?, "
                "updated_at=? WHERE kind=? AND key=? AND generation=? "
                "AND state IN ('pending','later') AND due_at<=? "
                "AND (owner IS NULL OR lease_expires_at IS NULL OR lease_expires_at<=?)",
                (self._owner, lease_expires_at, now, kind, key, generation, now, now),
            )
            if not cursor.rowcount:
                return None
        return ClaimedEffect(
            kind=kind,
            key=key,
            payload=json.loads(payload_json),
            generation=int(generation),
            attempts=int(attempts),
            seq=int(seq),
            owner=self._owner,
        )

    async def claim_resume(
        self,
        resume_key: str,
        *,
        task_id: int,
        source_run_id: str,
        target_run_id: str,
    ) -> ResumeMarker:
        """登记/读取 resume 标记（幂等）。

        已有 ``graph_started_at`` 或 ``acked`` 的标记保持原状态（调用方据此拒绝重放）；
        未开始过（首次/失败但未开始）则重置为 ``claimed``。
        """
        return await self._run(
            self._claim_resume_sync, resume_key, int(task_id),
            str(source_run_id), str(target_run_id),
        )

    def _claim_resume_sync(
        self,
        resume_key: str,
        task_id: int,
        source_run_id: str,
        target_run_id: str,
    ) -> ResumeMarker:
        conn = self._connect_sync()
        now = _now_ms()
        with conn:
            row = conn.execute(
                "SELECT task_id, source_run_id, target_run_id, state, graph_started_at, "
                "acked_at, last_error FROM resume_marker WHERE resume_key=?",
                (resume_key,),
            ).fetchone()
            if row is None:
                conn.execute(
                    "INSERT INTO resume_marker (resume_key, task_id, source_run_id, "
                    "target_run_id, state, graph_started_at, claimed_at, acked_at, "
                    "last_error, updated_at) VALUES (?,?,?,?,'claimed',NULL,?,NULL,NULL,?)",
                    (resume_key, task_id, source_run_id, target_run_id, now, now),
                )
            elif row[4] is None and str(row[3]) in ("claimed", "failed"):
                conn.execute(
                    "UPDATE resume_marker SET task_id=?, source_run_id=?, target_run_id=?, "
                    "state='claimed', last_error=NULL, updated_at=? WHERE resume_key=?",
                    (task_id, source_run_id, target_run_id, now, resume_key),
                )
            else:
                conn.execute(
                    "UPDATE resume_marker SET task_id=?, source_run_id=?, target_run_id=?, "
                    "updated_at=? WHERE resume_key=?",
                    (task_id, source_run_id, target_run_id, now, resume_key),
                )
            row = conn.execute(
                "SELECT task_id, source_run_id, target_run_id, state, graph_started_at, "
                "acked_at, last_error FROM resume_marker WHERE resume_key=?",
                (resume_key,),
            ).fetchone()
        return ResumeMarker(
            resume_key=resume_key,
            task_id=int(row[0]),
            source_run_id=str(row[1]),
            target_run_id=str(row[2]),
            state=str(row[3]),
            graph_started_at=None if row[4] is None else int(row[4]),
            acked_at=None if row[5] is None else int(row[5]),
            last_error=row[6],
        )

    async def mark_resume_graph_started(self, resume_key: str) -> bool:
        """持久化 ``graph_started``（必须在任何图相关动作**之前**调用并提交）。"""
        return bool(await self._run(self._mark_resume_graph_started_sync, resume_key))

    def _mark_resume_graph_started_sync(self, resume_key: str) -> bool:
        conn = self._connect_sync()
        now = _now_ms()
        with conn:
            cursor = conn.execute(
                "UPDATE resume_marker SET state='graph_started', "
                "graph_started_at=COALESCE(graph_started_at, ?), updated_at=? "
                "WHERE resume_key=?",
                (now, now, resume_key),
            )
        return bool(cursor.rowcount)

    async def ack_resume(self, resume_key: str) -> bool:
        """续跑动作成功 → ``acked``（幂等；保留 graph_started_at）。"""
        return bool(await self._run(self._ack_resume_sync, resume_key))

    def _ack_resume_sync(self, resume_key: str) -> bool:
        conn = self._connect_sync()
        now = _now_ms()
        with conn:
            cursor = conn.execute(
                "UPDATE resume_marker SET state='acked', acked_at=?, last_error=NULL, "
                "updated_at=? WHERE resume_key=?",
                (now, now, resume_key),
            )
        return bool(cursor.rowcount)

    async def fail_resume(self, resume_key: str, error: str) -> bool:
        """续跑动作失败 → ``failed``（``graph_started_at`` 保留 = 不再自动重放）。"""
        return bool(await self._run(self._fail_resume_sync, resume_key, str(error)))

    def _fail_resume_sync(self, resume_key: str, error: str) -> bool:
        conn = self._connect_sync()
        with conn:
            cursor = conn.execute(
                "UPDATE resume_marker SET state='failed', last_error=?, updated_at=? "
                "WHERE resume_key=?",
                (error[:1000], _now_ms(), resume_key),
            )
        return bool(cursor.rowcount)

    async def skip_resume(self, resume_key: str, reason: str) -> bool:
        """标记为 ``skipped``（终态）：Java 已补偿/状态不可确认，禁止重放。"""
        return bool(await self._run(self._skip_resume_sync, resume_key, str(reason)))

    def _skip_resume_sync(self, resume_key: str, reason: str) -> bool:
        conn = self._connect_sync()
        with conn:
            cursor = conn.execute(
                "UPDATE resume_marker SET state='skipped', last_error=?, updated_at=? "
                "WHERE resume_key=?",
                (reason[:1000], _now_ms(), resume_key),
            )
        return bool(cursor.rowcount)

    async def resume_status(self, resume_key: str) -> Optional[ResumeMarker]:
        """只读查询续跑标记（运维/测试/内部 status 接口）。"""
        return await self._run(self._resume_status_sync, resume_key)

    def _resume_status_sync(self, resume_key: str) -> Optional[ResumeMarker]:
        conn = self._connect_sync()
        row = conn.execute(
            "SELECT task_id, source_run_id, target_run_id, state, graph_started_at, "
            "acked_at, last_error FROM resume_marker WHERE resume_key=?",
            (resume_key,),
        ).fetchone()
        if row is None:
            return None
        return ResumeMarker(
            resume_key=resume_key,
            task_id=int(row[0]),
            source_run_id=str(row[1]),
            target_run_id=str(row[2]),
            state=str(row[3]),
            graph_started_at=None if row[4] is None else int(row[4]),
            acked_at=None if row[5] is None else int(row[5]),
            last_error=row[6],
        )

    async def mark_dead_by_key(self, kind: str, key: str, error: str) -> bool:
        """按 key 直接置 ``dead``（H3-03：已 graph_started 的 resume 禁止重放）。"""
        return bool(await self._run(self._mark_dead_by_key_sync, kind, key, str(error)))

    def _mark_dead_by_key_sync(self, kind: str, key: str, error: str) -> bool:
        conn = self._connect_sync()
        with conn:
            cursor = conn.execute(
                "UPDATE effect SET state='dead', last_error=?, owner=NULL, "
                "lease_expires_at=NULL, updated_at=? "
                "WHERE kind=? AND key=? AND state IN ('pending','running','later')",
                (error[:1000], _now_ms(), kind, key),
            )
        return bool(cursor.rowcount)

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
                    "last_error=NULL, owner=NULL, lease_expires_at=NULL, updated_at=? "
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

        顺序：先把租约已过期的 ``running`` 回退为 ``pending``；``replay_notify=False``
        时把所有 ``pending/later`` 的 notify 置 ``dropped``（WS 离线不补发，M-4）；
        然后按 ``(kind, seq)`` 串行 claim + 执行。

        Handler 契约：
        - 正常返回 → ``complete``；
        - 抛 :class:`EffectLater` → ``defer``（不计失败）；
        - 其他异常 → ``fail``（1/3/9 退避，3 次后 ``dead``）。

        严格保序意味着同类队头阻塞（见模块 docstring）。

        P5/R6：与启动期 drain、人工重放接口共用 ``_drain_lock``，同一进程内
        同一时刻只有一轮 drain，避免并发重复 claim。

        P5/B4：跨进程由 claim 租约保证——回退只处理租约已过期的 ``running``，
        未过期租约（其他 worker 正在执行）不会被本进程重放。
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
                        owner=item.owner,
                    )
                    continue
                try:
                    await handler(item.payload)
                except EffectLater as later:
                    await self.defer(
                        item.kind, item.key, item.generation,
                        _now_ms() + later.delay_ms, later.reason or "later",
                        owner=item.owner,
                    )
                except Exception as exc:  # noqa: BLE001 - 单条失败不影响后续条目
                    logger.warning(
                        "Effect 重放失败：kind=%s key=%s attempt=%s error=%s",
                        item.kind, item.key, item.attempts + 1, type(exc).__name__,
                    )
                    await self.fail(
                        item.kind, item.key, item.generation,
                        f"{type(exc).__name__}: {exc}",
                        owner=item.owner,
                    )
                else:
                    await self.complete(
                        item.kind, item.key, item.generation, owner=item.owner
                    )
        return handled

    def _recover_running_sync(self) -> int:
        """把租约已过期（或为空）的 ``running`` 回退为 ``pending``。

        P5/B4：未过期租约说明其他 worker 正在执行，**不得**回退（否则重复副作用）；
        租约为空兼容旧库/迁移前遗留行。回退后清空 owner/lease，等待重新 claim。
        """
        conn = self._connect_sync()
        now = _now_ms()
        with conn:
            cursor = conn.execute(
                "UPDATE effect SET state='pending', owner=NULL, lease_expires_at=NULL, "
                "updated_at=? WHERE state='running' "
                "AND (lease_expires_at IS NULL OR lease_expires_at<=?)",
                (now, now),
            )
        if cursor.rowcount:
            logger.info("Effect 队列回退租约过期的 running 行：%s 条", cursor.rowcount)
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
    "ResumeMarker",
    "close_effect_queue",
    "get_effect_queue",
    "get_effect_queue_if_ready",
    "reset_effect_queue",
    "set_effect_queue",
]
