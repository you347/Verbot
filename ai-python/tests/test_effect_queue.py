"""P5/V4 本地 Effect 队列验收测试（闭合 F4）。

覆盖
----
- 入队 → 新实例重启 → 重放只执行一次（含 kill -9 留下的 ``running`` 行）
- ``generation``：执行中被新 payload 替换，旧完成不覆盖新行
- ``Later``：``state='later'``、不增 ``attempts``、``due_at`` 前不执行
- ``quiet``：失败不进 ``pending_count`` / 健康面板
- ``seq``：同类按 ``seq`` 顺序执行
- callback 适配：成功 ``complete``、最终失败 ``dead``、重放不重复入队且复用 request_id
- notify 启动不补发（pending notify → ``dropped``）
- notify_node 先入队再发送（task_done quiet=0 / tts quiet=1）
- payload 禁止含 ``agent_config`` / 密钥字段
- B4 多 worker 租约：未过期 running 不回退、过期回退、双 store 并发 claim 不重复、
  旧库幂等迁移（租约为空的遗留 running 可回退）、接管后旧 owner 状态迁移无效

依赖说明
--------
全部使用临时 SQLite 文件与假 HTTP 客户端，不连接 Java / Redis / LLM；
``/health`` 用 TestClient 走真实 lifespan，但数据库由 conftest 指向临时目录。
"""

from __future__ import annotations

import asyncio
import sqlite3
import sys
import time
from pathlib import Path
from typing import Any

import pytest

AI_PYTHON_DIR = Path(__file__).resolve().parents[1]
if str(AI_PYTHON_DIR) not in sys.path:
    sys.path.insert(0, str(AI_PYTHON_DIR))

from app.core import effects  # noqa: E402
from app.core import orchestrator as orch  # noqa: E402
from app.core.effects import EffectQueue  # noqa: E402
from app.schemas.common import ApiError  # noqa: E402
from app.schemas.internal import AgentConfig  # noqa: E402
from app.services import java_callback as jc  # noqa: E402

# 本文件专门覆盖 Effect 队列的 lifespan 启动/重放：显式启用真实启动路径
# （conftest 默认会禁用，以规避 Python 3.14 + TestClient 的原生 flake）。
pytestmark = pytest.mark.effects_lifespan


def run(coro):
    return asyncio.run(coro)


def _rows(db: Path) -> list[dict[str, Any]]:
    """直接读 SQLite 断言行状态（独立只读连接；WAL 下可并发）。"""
    conn = sqlite3.connect(str(db))
    conn.row_factory = sqlite3.Row
    try:
        return [dict(row) for row in conn.execute("SELECT * FROM effect ORDER BY seq")]
    finally:
        conn.close()


def _row(db: Path, kind: str, key: str) -> dict[str, Any]:
    matches = [row for row in _rows(db) if row["kind"] == kind and row["key"] == key]
    assert len(matches) == 1, matches
    return matches[0]


class _FakeResponse:
    def __init__(self, status_code: int, payload: Any) -> None:
        self.status_code = status_code
        self._payload = payload

    def json(self) -> Any:
        return self._payload


class _FakeHttpClient:
    """假 httpx.AsyncClient：按脚本返回状态码，记录每次请求体。"""

    def __init__(self, statuses: list[int]) -> None:
        self._statuses = list(statuses)
        self.calls: list[dict[str, Any]] = []

    async def request(self, method: str, path: str, json: Any = None) -> _FakeResponse:
        self.calls.append({"method": method, "path": path, "json": json})
        status = self._statuses.pop(0) if self._statuses else 200
        return _FakeResponse(status, {"code": 0, "message": "ok", "data": None})


def _client_with(
    queue: EffectQueue, *, statuses: list[int], max_attempts: int = 1
) -> tuple[jc.JavaCallbackClient, _FakeHttpClient]:
    client = jc.JavaCallbackClient(
        base_url="http://java.test",
        max_attempts=max_attempts,
        retry_base_delay=0.0,
        retry_factor=3.0,
    )
    fake = _FakeHttpClient(statuses)
    client._client = fake  # 跳过 httpx 真实创建
    client.attach_effect_queue(queue)
    return client, fake


# ---------------------------------------------------------------------------
# 一、持久化 / 重启重放
# ---------------------------------------------------------------------------


def test_enqueue_restart_replays_exactly_once(tmp_path: Path) -> None:
    db = tmp_path / "effects.sqlite"
    calls: list[dict[str, Any]] = []

    async def scenario() -> tuple[int, int]:
        q1 = EffectQueue(db)
        await q1.enqueue(
            "callback", "rid-1", {"method": "PUT", "path": "/x", "body": {"a": 1}}
        )
        await q1.close()

        async def handler(payload: dict[str, Any]) -> None:
            calls.append(payload)

        q2 = EffectQueue(db)
        first = await q2.drain({"callback": handler})
        second = await q2.drain({"callback": handler})
        await q2.close()
        return first, second

    first, second = run(scenario())

    assert first == 1
    assert second == 0
    assert calls == [{"method": "PUT", "path": "/x", "body": {"a": 1}}]
    row = _row(db, "callback", "rid-1")
    assert row["state"] == "done"
    assert row["generation"] == 1


def test_kill9_stale_running_row_is_replayed_after_lease_expires(tmp_path: Path) -> None:
    """进程被 kill -9：claim 后停在 running，租约到期后重启必须回退并送达一次。"""
    db = tmp_path / "effects.sqlite"
    calls: list[str] = []

    async def scenario() -> None:
        q1 = EffectQueue(db, lease_ms=1)
        await q1.enqueue("callback", "rid-crash", {"method": "POST", "path": "/y", "body": None})
        claimed = await q1.claim_due(10)
        assert [item.key for item in claimed] == ["rid-crash"]  # 模拟 HTTP 前被杀
        await q1.close()
        await asyncio.sleep(0.05)  # 模拟进程死亡后 1ms 租约到期（跨过时钟粒度）

        async def handler(payload: dict[str, Any]) -> None:
            calls.append(payload["path"])

        q2 = EffectQueue(db)
        handled = await q2.drain({"callback": handler})
        await q2.close()
        assert handled == 1

    run(scenario())
    assert calls == ["/y"]
    assert _row(db, "callback", "rid-crash")["state"] == "done"


# ---------------------------------------------------------------------------
# 二、M-3：generation / Later / quiet / seq
# ---------------------------------------------------------------------------


def test_generation_old_completion_does_not_overwrite_new_row(tmp_path: Path) -> None:
    db = tmp_path / "effects.sqlite"

    async def scenario() -> tuple[bool, list[str]]:
        q = EffectQueue(db)
        seq1, gen1 = await q.enqueue("callback", "same-key", {"v": "old"})
        claimed = await q.claim_due(10)
        assert claimed[0].generation == gen1

        # 执行中（running）被新 payload 替换：generation+1、state=pending
        seq2, gen2 = await q.enqueue("callback", "same-key", {"v": "new"})
        assert (seq2, gen2) == (seq1, gen1 + 1)

        # 旧 worker 完成必须 no-op，不得删除/覆盖新行
        old_completed = await q.complete("callback", "same-key", gen1)

        seen: list[str] = []

        async def handler(payload: dict[str, Any]) -> None:
            seen.append(payload["v"])

        await q.drain({"callback": handler})
        await q.close()
        return old_completed, seen

    old_completed, seen = run(scenario())

    assert old_completed is False
    assert seen == ["new"]
    row = _row(db, "callback", "same-key")
    assert row["state"] == "done"
    assert row["generation"] == 2
    assert '"new"' in row["payload"]


def test_later_defers_without_incrementing_attempts(tmp_path: Path) -> None:
    db = tmp_path / "effects.sqlite"

    async def scenario() -> tuple[int, int, bool]:
        q = EffectQueue(db)
        _, generation = await q.enqueue("callback", "later-key", {"v": 1})
        claimed = await q.claim_due(10)
        assert claimed[0].generation == generation
        deferred = await q.defer(
            "callback", "later-key", generation, due_at=effects._now_ms() + 60_000,
            reason="slot_full", owner=claimed[0].owner,
        )
        calls: list[Any] = []

        async def handler(payload: dict[str, Any]) -> None:
            calls.append(payload)

        handled = await q.drain({"callback": handler})
        count = await q.pending_count()
        await q.close()
        return handled, count, deferred

    handled, count, deferred = run(scenario())

    assert deferred is True
    assert handled == 0  # due_at 未到，不执行
    assert count == 1
    row = _row(db, "callback", "later-key")
    assert row["state"] == "later"
    assert row["attempts"] == 0  # Later 不计失败
    assert row["last_error"] == "slot_full"


def test_quiet_failures_are_hidden_from_pending_count(tmp_path: Path) -> None:
    db = tmp_path / "effects.sqlite"

    async def scenario() -> tuple[int, int, int, str]:
        q = EffectQueue(db, retry_base_delay=0.0)
        _, quiet_gen = await q.enqueue("callback", "quiet-key", {"v": 1}, quiet=True)
        await q.fail("callback", "quiet-key", quiet_gen, "boom")
        visible = await q.pending_count()
        all_count = await q.pending_count(include_quiet=True)

        # 连续失败到 max_attempts → dead
        await q.fail("callback", "quiet-key", quiet_gen, "boom")
        await q.fail("callback", "quiet-key", quiet_gen, "boom")
        dead_state = _row(db, "callback", "quiet-key")["state"]

        _, loud_gen = await q.enqueue("callback", "loud-key", {"v": 2}, quiet=False)
        await q.fail("callback", "loud-key", loud_gen, "boom")
        after_loud = await q.pending_count()
        await q.close()
        return visible, all_count, after_loud, dead_state

    visible, all_count, after_loud, dead_state = run(scenario())

    assert visible == 0  # quiet=1 不进健康面板
    assert all_count == 1
    assert dead_state == "dead"
    assert after_loud == 1  # 非 quiet 的失败仍可见


def test_same_kind_runs_in_seq_order(tmp_path: Path) -> None:
    db = tmp_path / "effects.sqlite"

    async def scenario() -> list[str]:
        q = EffectQueue(db)
        for key in ("k1", "k2", "k3"):
            await q.enqueue("callback", key, {"key": key})
        order: list[str] = []

        async def handler(payload: dict[str, Any]) -> None:
            order.append(payload["key"])

        await q.drain({"callback": handler})
        await q.close()
        return order

    assert run(scenario()) == ["k1", "k2", "k3"]
    assert [row["seq"] for row in _rows(db)] == [1, 2, 3]


# ---------------------------------------------------------------------------
# 三、notify 不补发 / payload 安全
# ---------------------------------------------------------------------------


def test_notify_is_dropped_on_startup_not_replayed(tmp_path: Path) -> None:
    db = tmp_path / "effects.sqlite"
    calls: list[Any] = []

    async def scenario() -> int:
        q = EffectQueue(db)
        await q.enqueue("notify", "1:task_done", {"user_id": 1, "event": {"type": "x"}})

        async def handler(payload: dict[str, Any]) -> None:
            calls.append(payload)

        handled = await q.drain({"notify": handler}, replay_notify=False)
        await q.close()
        return handled

    handled = run(scenario())

    assert handled == 0
    assert calls == []
    row = _row(db, "notify", "1:task_done")
    assert row["state"] == "dropped"
    assert row["last_error"] == "notify_not_replayed"


@pytest.mark.parametrize(
    "payload",
    [
        {"agent_config": {"id": 1}},
        {"body": {"api_key": "sk-test"}},
        {"nested": [{"password": "x"}]},
    ],
)
def test_payload_with_secrets_or_agent_config_rejected(
    tmp_path: Path, payload: dict[str, Any]
) -> None:
    db = tmp_path / "effects.sqlite"
    q = EffectQueue(db)
    with pytest.raises(ValueError):
        run(q.enqueue("callback", "secret-key", payload))
    # 校验在落盘之前：数据库文件不应被创建
    assert not db.exists()


# ---------------------------------------------------------------------------
# 四、callback 适配层
# ---------------------------------------------------------------------------


def test_callback_success_marks_effect_done(tmp_path: Path) -> None:
    db = tmp_path / "effects.sqlite"

    async def scenario() -> _FakeHttpClient:
        q = EffectQueue(db)
        client, fake = _client_with(q, statuses=[200])
        await client.report_task_status(42, status="done", run_id="run-1")
        await q.close()
        return fake

    fake = run(scenario())
    rows = _rows(db)

    assert len(rows) == 1
    assert rows[0]["kind"] == "callback"
    assert rows[0]["state"] == "done"
    assert rows[0]["attempts"] == 0
    # key 与请求体里的 request_id 一致（Java 侧幂等键）
    assert fake.calls[0]["json"]["request_id"] == rows[0]["key"]
    assert "/api/v1/callback/tasks/42/status" in fake.calls[0]["path"]


def test_callback_final_failure_marks_effect_dead(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    db = tmp_path / "effects.sqlite"
    monkeypatch.setattr(jc, "_write_dead_letter", lambda **kwargs: None)

    async def scenario() -> None:
        q = EffectQueue(db)
        client, fake = _client_with(q, statuses=[500], max_attempts=1)
        with pytest.raises(ApiError):
            await client.report_task_status(42, status="error")
        await q.close()
        assert len(fake.calls) == 1  # 1/3/9 由客户端负责，队列不重复退避

    run(scenario())
    row = _rows(db)[0]
    assert row["state"] == "dead"
    assert "http_status=500" in row["last_error"]


def test_callback_replay_does_not_enqueue_again_and_reuses_request_id(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    db = tmp_path / "effects.sqlite"
    monkeypatch.setattr(jc, "_write_dead_letter", lambda **kwargs: None)

    async def scenario() -> _FakeHttpClient:
        q = EffectQueue(db)
        # 模拟「入队后进程被杀」：请求体里已有原始 request_id
        await q.enqueue(
            "callback",
            "rid-replay",
            {
                "method": "PUT",
                "path": "/api/v1/callback/tasks/7/status",
                "body": {"request_id": "rid-replay", "status": "done"},
            },
        )
        client, fake = _client_with(q, statuses=[200])
        handler = jc.build_callback_effect_handler(client)
        await q.drain({"callback": handler})
        await q.close()
        return fake

    fake = run(scenario())
    rows = _rows(db)

    assert len(rows) == 1  # 重放没有新增行
    assert rows[0]["state"] == "done"
    assert fake.calls[0]["json"]["request_id"] == "rid-replay"


# ---------------------------------------------------------------------------
# 五、orchestrator：notify 先入队再发送；/health 暴露 effects_pending
# ---------------------------------------------------------------------------


def test_notify_node_enqueues_before_sending(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    db = tmp_path / "effects.sqlite"
    sent: list[dict[str, Any]] = []

    async def _noop_progress(*args: Any, **kwargs: Any) -> None:
        return None

    async def _capture_send(user_id: int, event: dict[str, Any]) -> None:
        sent.append(event)

    async def _noop_set_agent_status(**kwargs: Any) -> None:
        return None

    monkeypatch.setattr(orch, "_emit_task_progress", _noop_progress)
    monkeypatch.setattr(orch, "_send_ws_event", _capture_send)
    monkeypatch.setattr("app.core.state.set_agent_status", _noop_set_agent_status)

    state: dict[str, Any] = {
        "task_id": 55,
        "agent_id": 1,
        "user_id": 9,
        "session_id": "sess-55",
        "command_mode": "goal",
        "agent_config": AgentConfig(id=1, name="测试Agent"),
        "final_output": "完成内容",
    }

    async def scenario() -> None:
        q = EffectQueue(db)
        effects.set_effect_queue(q)
        await orch.notify_node(state)  # type: ignore[arg-type]
        effects.set_effect_queue(None)
        await q.close()

    run(scenario())
    rows = _rows(db)
    done = [row for row in rows if row["key"].startswith("55:task_done:")]
    tts = [row for row in rows if row["key"].startswith("55:tts_done:")]

    assert sent, "notify_node 仍应立即尝试发送"
    assert len(done) == 1, "P5/V6：key 追加 10 分钟时间桶"
    assert done[0]["state"] == "done"
    assert done[0]["quiet"] == 0
    assert len(tts) == 1
    assert tts[0]["quiet"] == 1


def test_effect_handlers_do_not_register_resume() -> None:
    """V4 不注册 resume 重放：缺幂等判定，重放会重复续跑（推迟到 V7）。"""
    handlers = orch.build_effect_handlers()
    assert set(handlers) == {"callback", "notify"}
    assert "resume" not in handlers


def test_submit_user_input_does_not_enqueue_resume(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    db = tmp_path / "effects.sqlite"
    resumed: list[Any] = []

    monkeypatch.setattr(orch, "_assert_mandate_active", lambda task_id: None)

    async def _fake_resume(ctx: Any, *, decision: Any = None) -> None:
        resumed.append(decision)

    monkeypatch.setattr(orch, "_resume_task_graph", _fake_resume)

    ctx = orch.TaskRunContext(
        task_id=901,
        agent_id=1,
        user_id=7,
        command_mode="plan",  # type: ignore[arg-type]
        workspace_path="ws",
        input_text="原始请求",
        agent_config=AgentConfig(id=1, name="测试Agent"),
        session_id="sess-901",
        run_id="run-901",
        waiting_confirmation=True,
    )

    async def scenario() -> None:
        q = EffectQueue(db)
        effects.set_effect_queue(q)
        orch._running_tasks[ctx.task_id] = ctx
        try:
            result = await orch.submit_user_input(
                task_id=ctx.task_id, content="确认", input_type="text"
            )
            assert result["status"] == "confirmed"
            handle = orch._task_handles.pop(ctx.task_id, None)
            if handle is not None:
                await handle
        finally:
            orch._running_tasks.pop(ctx.task_id, None)
            effects.set_effect_queue(None)
            await q.close()

    run(scenario())

    assert resumed == [{"confirmed": True, "content": "确认", "input_type": "text"}]
    # 正常续跑保持直连，不产生 resume effect 行
    assert not db.exists()


def test_health_exposes_effects_pending() -> None:
    from fastapi.testclient import TestClient

    from app.main import app

    with TestClient(app) as client:
        body = client.get("/health/diagnostics").json()

    assert body["code"] == 200
    assert isinstance(body["data"]["effects_pending"], int)


# ---------------------------------------------------------------------------
# 六、D1：dead 自动补偿 / 人工重放
# ---------------------------------------------------------------------------


async def _make_dead(q: EffectQueue, kind: str, key: str) -> None:
    """入队 → claim → fail 到 ``dead``（``max_attempts=1`` 时一次失败即 dead）。"""
    await q.enqueue(kind, key, {"method": "POST", "path": "/dead", "body": None})
    claimed = await q.claim_due(10)
    assert [item.key for item in claimed] == [key]
    await q.fail(kind, key, claimed[0].generation, "boom", owner=claimed[0].owner)


def test_dead_is_auto_replayed_once_on_next_start(tmp_path: Path) -> None:
    db = tmp_path / "effects.sqlite"
    calls: list[str] = []

    async def scenario() -> int:
        q1 = EffectQueue(db, max_attempts=1)
        await _make_dead(q1, "callback", "dead-auto")
        assert _row(db, "callback", "dead-auto")["state"] == "dead"
        await q1.close()

        async def handler(payload: dict[str, Any]) -> None:
            calls.append(payload["path"])

        q2 = EffectQueue(db, max_attempts=1)
        retried = await q2.retry_dead()  # 模拟下一次启动的自动补偿
        await q2.drain({"callback": handler})
        await q2.close()
        return retried

    retried = run(scenario())

    assert retried == 1
    assert calls == ["/dead"]
    row = _row(db, "callback", "dead-auto")
    assert row["state"] == "done"
    assert row["dead_replays"] == 1  # 0 → 1


def test_startup_drain_auto_compensates_dead_once(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """真实启动入口：装配后后台重放，首轮 drain 后自动补偿一次（P5/B9）。"""
    from app import main as main_module

    db = tmp_path / "effects.sqlite"

    async def seed() -> None:
        q = EffectQueue(db, max_attempts=1)
        await _make_dead(q, "callback", "dead-boot")
        await q.close()

    run(seed())
    monkeypatch.setattr(effects, "_effect_queue", EffectQueue(db, max_attempts=1))
    monkeypatch.setattr(main_module, "_dead_replay_attempted", False)
    monkeypatch.setattr(orch, "build_effect_handlers", lambda: {})

    async def boot_once() -> None:
        handlers = await main_module._start_effect_queue()
        await main_module._startup_effect_replay(handlers)

    run(boot_once())

    row = _row(db, "callback", "dead-boot")
    assert row["dead_replays"] == 1  # 自动补偿过一轮
    # 进程内只补一次：再走一遍启动重放不会继续累加
    run(boot_once())
    assert _row(db, "callback", "dead-boot")["dead_replays"] == 1


def test_startup_drain_failure_still_compensates_dead(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """P5/B9：首轮 drain 抛错不得阻断 dead 补偿。"""
    from app import main as main_module

    db = tmp_path / "effects.sqlite"

    async def seed() -> None:
        q = EffectQueue(db, max_attempts=1)
        await _make_dead(q, "callback", "dead-after-fail")
        await q.close()

    run(seed())
    queue = EffectQueue(db, max_attempts=1)
    monkeypatch.setattr(effects, "_effect_queue", queue)
    monkeypatch.setattr(main_module, "_dead_replay_attempted", False)
    monkeypatch.setattr(orch, "build_effect_handlers", lambda: {})

    drains: list[int] = []

    async def flaky_drain(handlers, **kwargs):
        drains.append(1)
        if len(drains) == 1:
            raise RuntimeError("first drain boom")
        return 0

    monkeypatch.setattr(queue, "drain", flaky_drain)

    async def boot_once() -> None:
        handlers = await main_module._start_effect_queue()
        await main_module._startup_effect_replay(handlers)  # 不得抛出
        await queue.close()

    run(boot_once())

    assert len(drains) == 2, "首轮失败后仍应执行 dead 补偿后的第二次 drain"
    assert _row(db, "callback", "dead-after-fail")["dead_replays"] == 1


def test_startup_dead_compensation_failure_is_warning_only(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    """P5/B9：dead 补偿失败只 warning，不向上抛。"""
    from app import main as main_module

    queue = EffectQueue(tmp_path / "effects.sqlite", max_attempts=1)
    monkeypatch.setattr(effects, "_effect_queue", queue)
    monkeypatch.setattr(main_module, "_dead_replay_attempted", False)
    monkeypatch.setattr(orch, "build_effect_handlers", lambda: {})

    async def ok_drain(handlers, **kwargs):
        return 0

    async def boom_retry_dead():
        raise RuntimeError("retry_dead boom")

    monkeypatch.setattr(queue, "drain", ok_drain)
    monkeypatch.setattr(queue, "retry_dead", boom_retry_dead)

    async def boot_once() -> None:
        handlers = await main_module._start_effect_queue()
        await main_module._startup_effect_replay(handlers)  # 不得抛出
        await queue.close()

    with caplog.at_level("WARNING"):
        run(boot_once())

    assert main_module._dead_replay_attempted is True
    assert any("dead 自动补偿失败" in record.message for record in caplog.records)


def test_startup_replay_swallows_unexpected_errors(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """P5/B9：后台任务兜底——队列获取异常也只记日志，不产生未处理异常。"""
    from app import main as main_module

    def boom_get_queue():
        raise RuntimeError("queue unavailable")

    monkeypatch.setattr(effects, "get_effect_queue", boom_get_queue)

    run(main_module._startup_effect_replay({}))


def test_startup_drain_does_not_block_health(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """P5/B9：长队列 drain 在后台执行，/health 与 handler 表先就绪。"""
    from fastapi.testclient import TestClient

    from app.main import app

    async def stub(payload: dict[str, Any]) -> None:
        return None

    monkeypatch.setattr(orch, "build_effect_handlers", lambda: {"callback": stub})

    async def slow_drain(self, handlers, **kwargs):
        await asyncio.sleep(5)
        return 0

    monkeypatch.setattr(EffectQueue, "drain", slow_drain)

    started = time.perf_counter()
    with TestClient(app) as client:
        handlers = client.app.state.effect_handlers
        task = client.app.state.effect_startup_task
        assert handlers == {"callback": stub}, "handler 表必须在启动期装配并挂到 app.state"
        assert task is not None and not task.done(), "drain 应在后台任务中运行"

        response = client.get("/health/diagnostics")
        elapsed = time.perf_counter() - started
        assert response.status_code == 200
        assert response.json()["data"]["effects_dead"] is not None
        assert elapsed < 2.0, "长 drain 不得阻塞 /health 就绪"

    # 退出 with 时 _shutdown_resources 取消后台任务；若未收口会在这里报错/挂起
    assert task.done()


def test_dead_replayed_once_is_not_auto_replayed_again(tmp_path: Path) -> None:
    db = tmp_path / "effects.sqlite"

    async def scenario() -> tuple[int, int]:
        q = EffectQueue(db, max_attempts=1)
        await _make_dead(q, "callback", "dead-twice")
        first = await q.retry_dead()  # 自动补偿一次（dead_replays 0→1，回到 pending）
        # 再次失败 → 重新进入 dead
        claimed = await q.claim_due(10)
        await q.fail("callback", "dead-twice", claimed[0].generation, "boom again")
        second = await q.retry_dead()  # dead_replays>=1：不得再次自动重放
        await q.close()
        return first, second

    first, second = run(scenario())

    assert first == 1
    assert second == 0
    row = _row(db, "callback", "dead-twice")
    assert row["state"] == "dead"
    assert row["dead_replays"] == 1


def test_dead_replay_endpoint_drains_immediately(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from fastapi.testclient import TestClient
    from pydantic import SecretStr

    from app.core.config import settings
    from app.main import app

    db = tmp_path / "effects.sqlite"
    key = "r6-internal-key"
    monkeypatch.setattr(settings, "internal_key", SecretStr(key))
    calls: list[dict[str, Any]] = []

    async def stub(payload: dict[str, Any]) -> None:
        calls.append(payload)

    # 启动期装配的 handler 表被路由复用（P5/R6：不在路由内重复构造）
    monkeypatch.setattr(orch, "build_effect_handlers", lambda: {"callback": stub})

    async def seed() -> None:
        q = EffectQueue(db, max_attempts=1)
        await _make_dead(q, "callback", "dead-api")
        assert await q.retry_dead() == 1  # 先自动补一次（dead_replays=1）
        claimed = await q.claim_due(10)
        await q.fail("callback", "dead-api", claimed[0].generation, "boom again")
        await q.close()

    run(seed())
    assert _row(db, "callback", "dead-api")["dead_replays"] == 1

    with TestClient(app) as client:
        # P5/B9：启动 drain 已改为后台任务；先等它结束，避免与人工重放争抢同一行
        startup_task = getattr(client.app.state, "effect_startup_task", None)
        deadline = time.time() + 5
        while (
            startup_task is not None
            and not startup_task.done()
            and time.time() < deadline
        ):
            time.sleep(0.01)
        assert startup_task is None or startup_task.done()

        response = client.post(
            "/api/v1/effects/dead/replay",
            json={"force": True},
            headers={"X-Internal-Key": key},
        )

    assert response.status_code == 200
    data = response.json()["data"]
    assert data["replayed"] == 1
    assert data["attempted"] == 1
    # 立即 drain：stub handler 被调用一次，行变 done（不再等重启）
    assert len(calls) == 1
    row = _row(db, "callback", "dead-api")
    assert row["state"] == "done"
    assert row["dead_replays"] == 2


def test_dead_replay_endpoint_never_retries_notify(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from fastapi.testclient import TestClient
    from pydantic import SecretStr

    from app.core.config import settings
    from app.main import app

    db = tmp_path / "effects.sqlite"
    key = "r6-internal-key"
    monkeypatch.setattr(settings, "internal_key", SecretStr(key))
    calls: list[dict[str, Any]] = []

    async def stub(payload: dict[str, Any]) -> None:
        calls.append(payload)

    monkeypatch.setattr(
        orch, "build_effect_handlers", lambda: {"callback": stub, "notify": stub}
    )

    async def seed() -> None:
        q = EffectQueue(db, max_attempts=1)
        await _make_dead(q, "notify", "1:task_done")
        await q.close()

    run(seed())

    with TestClient(app) as client:
        response = client.post(
            "/api/v1/effects/dead/replay",
            json={"force": True},
            headers={"X-Internal-Key": key},
        )

    assert response.status_code == 200
    assert response.json()["data"] == {"replayed": 0, "attempted": 0}
    assert calls == []
    assert _row(db, "notify", "1:task_done")["state"] == "dead"


def test_dead_replay_endpoint_without_dead_rows(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from fastapi.testclient import TestClient
    from pydantic import SecretStr

    from app.core.config import settings
    from app.main import app

    key = "r6-internal-key"
    monkeypatch.setattr(settings, "internal_key", SecretStr(key))

    with TestClient(app) as client:
        response = client.post(
            "/api/v1/effects/dead/replay",
            json={"force": True},
            headers={"X-Internal-Key": key},
        )

    assert response.status_code == 200
    assert response.json()["data"] == {"replayed": 0, "attempted": 0}


def test_drain_is_serialized_by_lock(tmp_path: Path) -> None:
    """P5/R6：并发 drain 不得互相把对方的 running 行回退重放。"""

    async def scenario() -> tuple[int, int, int]:
        q = EffectQueue(tmp_path / "effects.sqlite", max_attempts=3)
        await q.enqueue("callback", "a", {"n": 1})
        await q.enqueue("callback", "b", {"n": 2})
        running = 0
        max_running = 0
        started = asyncio.Event()
        release = asyncio.Event()

        async def handler(payload: dict[str, Any]) -> None:
            nonlocal running, max_running
            running += 1
            max_running = max(max_running, running)
            started.set()
            await release.wait()
            running -= 1

        first = asyncio.create_task(q.drain({"callback": handler}, limit=10))
        await started.wait()
        second = asyncio.create_task(q.drain({"callback": handler}, limit=10))
        await asyncio.sleep(0.05)  # 让第二轮尝试进入（若无可重入锁则并发 claim）
        peak = max_running
        release.set()
        first_handled, second_handled = await asyncio.gather(first, second)
        await q.close()
        return first_handled, second_handled, peak

    first_handled, second_handled, peak = run(scenario())

    assert peak == 1, "drain 必须串行，不得并发执行同一批行"
    assert first_handled == 2
    assert second_handled == 0


def test_notify_dead_is_not_replayed_even_with_force(tmp_path: Path) -> None:
    db = tmp_path / "effects.sqlite"

    async def scenario() -> tuple[int, int, int]:
        q = EffectQueue(db, max_attempts=1)
        await _make_dead(q, "notify", "1:task_done")
        auto = await q.retry_dead()
        forced = await q.retry_dead(force=True)
        count = await q.dead_count()
        await q.close()
        return auto, forced, count

    auto, forced, count = run(scenario())

    assert auto == 0
    assert forced == 0
    assert count == 1
    row = _row(db, "notify", "1:task_done")
    assert row["state"] == "dead"
    assert row["dead_replays"] == 0


def test_health_exposes_effects_dead() -> None:
    from fastapi.testclient import TestClient

    from app.main import app

    with TestClient(app) as client:
        body = client.get("/health/diagnostics").json()

    assert body["code"] == 200
    assert isinstance(body["data"]["effects_dead"], int)


# ---------------------------------------------------------------------------
# 七、多 worker claim 租约（P5/B4）
# ---------------------------------------------------------------------------


def _exec_sql(db: Path, sql: str, params: tuple[Any, ...] = ()) -> None:
    """在独立连接上执行一条写语句（测试内模拟时间流逝/旧库形态）。"""
    conn = sqlite3.connect(str(db))
    try:
        conn.execute(sql, params)
        conn.commit()
    finally:
        conn.close()


def test_unexpired_running_lease_is_not_recovered(tmp_path: Path) -> None:
    """其他 worker 的租约未过期：本进程不得回退，也不得重放。"""
    db = tmp_path / "effects.sqlite"
    calls: list[dict[str, Any]] = []

    async def scenario() -> tuple[int, str, dict[str, Any], bool]:
        q1 = EffectQueue(db)  # 默认 5 分钟租约
        await q1.enqueue(
            "callback", "live-lease",
            {"method": "POST", "path": "/live", "body": None},
        )
        claimed = await q1.claim_due(10)
        assert [item.key for item in claimed] == ["live-lease"]

        async def handler(payload: dict[str, Any]) -> None:
            calls.append(payload)

        q2 = EffectQueue(db)
        handled = await q2.drain({"callback": handler})
        row = _row(db, "callback", "live-lease")
        completed = await q1.complete(
            "callback", "live-lease", claimed[0].generation, owner=claimed[0].owner
        )
        await q1.close()
        await q2.close()
        return handled, claimed[0].owner, row, completed

    handled, owner, row, completed = run(scenario())

    assert handled == 0
    assert calls == []
    assert row["state"] == "running"  # 未被 q2 回退
    assert row["owner"] == owner
    assert int(row["lease_expires_at"]) > effects._now_ms()  # 租约仍有效
    assert completed is True  # 真正的租约持有者仍可收口


def test_expired_running_lease_is_recovered(tmp_path: Path) -> None:
    """租约已过期的 running 行：重启/下一轮 drain 必须回退并送达一次。"""
    db = tmp_path / "effects.sqlite"
    calls: list[str] = []

    async def scenario() -> int:
        q1 = EffectQueue(db)
        await q1.enqueue(
            "callback", "expired-lease",
            {"method": "POST", "path": "/expired", "body": None},
        )
        claimed = await q1.claim_due(10)
        assert [item.key for item in claimed] == ["expired-lease"]
        await q1.close()
        _exec_sql(
            db,
            "UPDATE effect SET lease_expires_at=? WHERE kind='callback' AND key='expired-lease'",
            (effects._now_ms() - 1,),
        )

        async def handler(payload: dict[str, Any]) -> None:
            calls.append(payload["path"])

        q2 = EffectQueue(db)
        handled = await q2.drain({"callback": handler})
        await q2.close()
        return handled

    handled = run(scenario())

    assert handled == 1
    assert calls == ["/expired"]
    row = _row(db, "callback", "expired-lease")
    assert row["state"] == "done"
    assert row["owner"] is None
    assert row["lease_expires_at"] is None


def test_two_stores_claim_same_batch_without_duplicates(tmp_path: Path) -> None:
    """两个 store 并发 claim 同一批行：并集等于全部行，且无重复领取。"""
    db = tmp_path / "effects.sqlite"

    async def scenario() -> tuple[list[str], list[str], list[dict[str, Any]]]:
        q1 = EffectQueue(db)
        q2 = EffectQueue(db)
        for idx in range(6):
            await q1.enqueue("callback", f"c{idx}", {"idx": idx})
        first, second = await asyncio.gather(q1.claim_due(10), q2.claim_due(10))
        rows = _rows(db)
        await q1.close()
        await q2.close()
        return (
            [item.key for item in first],
            [item.key for item in second],
            rows,
        )

    first, second, rows = run(scenario())

    assert sorted(first + second) == [f"c{i}" for i in range(6)]
    assert not (set(first) & set(second)), "同一行不得被两个 store 同时 claim"
    assert all(row["state"] == "running" and row["owner"] for row in rows)


def test_legacy_db_migration_is_idempotent_and_recovers_null_lease(
    tmp_path: Path,
) -> None:
    """旧库（无 dead_replays/owner/lease）可重复迁移；租约为空的 running 可回退。"""
    db = tmp_path / "legacy.sqlite"
    now = effects._now_ms()
    conn = sqlite3.connect(str(db))
    try:
        conn.executescript(
            """
            CREATE TABLE effect (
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
              PRIMARY KEY (kind, key)
            );
            CREATE INDEX IF NOT EXISTS idx_effect_due ON effect(state, due_at);
            CREATE INDEX IF NOT EXISTS idx_effect_seq ON effect(kind, seq);
            """
        )
        conn.execute(
            "INSERT INTO effect (kind, key, payload, state, attempts, due_at, "
            "last_error, created_at, updated_at, seq, generation, quiet) "
            "VALUES ('callback', 'legacy-running', ?, 'running', 0, 0, NULL, ?, ?, 1, 1, 0)",
            ('{"method": "POST", "path": "/legacy", "body": null}', now, now),
        )
        conn.commit()
    finally:
        conn.close()

    async def migrate_twice() -> None:
        for _ in range(2):  # 幂等：重复打开不得因列已存在而失败
            q = EffectQueue(db)
            await q.ensure_ready()
            await q.close()

    run(migrate_twice())
    conn = sqlite3.connect(str(db))
    try:
        columns = {row[1] for row in conn.execute("PRAGMA table_info(effect)")}
    finally:
        conn.close()
    assert {"dead_replays", "owner", "lease_expires_at"} <= columns

    calls: list[str] = []

    async def replay() -> int:
        async def handler(payload: dict[str, Any]) -> None:
            calls.append(payload["path"])

        q = EffectQueue(db)
        handled = await q.drain({"callback": handler})
        await q.close()
        return handled

    handled = run(replay())

    assert handled == 1  # 迁移前遗留的 running（lease 为空）按崩溃遗留处理
    assert calls == ["/legacy"]
    assert _row(db, "callback", "legacy-running")["state"] == "done"


def test_taken_over_row_rejects_stale_owner_transitions(tmp_path: Path) -> None:
    """租约过期被接管后：旧 owner 的 complete/fail 必须无效，不能覆盖新持有者。"""
    db = tmp_path / "effects.sqlite"

    async def scenario() -> tuple[bool, bool, int, dict[str, Any]]:
        q1 = EffectQueue(db)
        await q1.enqueue(
            "callback", "takeover",
            {"method": "POST", "path": "/takeover", "body": None},
        )
        claimed1 = await q1.claim_due(10)
        old_owner = claimed1[0].owner
        _exec_sql(
            db,
            "UPDATE effect SET lease_expires_at=? WHERE kind='callback' AND key='takeover'",
            (effects._now_ms() - 1,),
        )

        started = asyncio.Event()
        release = asyncio.Event()

        async def handler(payload: dict[str, Any]) -> None:
            started.set()
            await release.wait()

        q2 = EffectQueue(db)
        drain_task = asyncio.create_task(q2.drain({"callback": handler}))
        await asyncio.wait_for(started.wait(), timeout=2)

        old_completed = await q1.complete(
            "callback", "takeover", claimed1[0].generation, owner=old_owner
        )
        old_failed = await q1.fail(
            "callback", "takeover", claimed1[0].generation, "stale", owner=old_owner
        )

        release.set()
        handled = await drain_task
        row = _row(db, "callback", "takeover")
        await q1.close()
        await q2.close()
        return old_completed, old_failed, handled, row

    old_completed, old_failed, handled, row = run(scenario())

    assert old_completed is False
    assert old_failed is False
    assert handled == 1
    assert row["state"] == "done"
    assert row["owner"] is None
    assert row["lease_expires_at"] is None


def test_mark_dead_rejects_stale_owner_and_accepts_lease_holder(tmp_path: Path) -> None:
    """R-07：``mark_dead`` 补 owner 守卫——旧 owner 标 dead 被拒，当前租约持有者成功。"""
    db = tmp_path / "effects.sqlite"

    async def scenario() -> tuple[bool, dict[str, Any], bool, dict[str, Any]]:
        q = EffectQueue(db)
        await q.enqueue(
            "callback", "dead-fence", {"method": "POST", "path": "/dead", "body": None}
        )
        claimed = await q.claim_due(10)
        old_owner = claimed[0].owner
        generation = claimed[0].generation
        # 模拟租约过期后另一个 worker 接管（owner 换成新持有者，状态仍是 running）
        _exec_sql(
            db,
            "UPDATE effect SET owner=? WHERE kind='callback' AND key='dead-fence'",
            ("new-worker",),
        )

        stale = await q.mark_dead(
            "callback", "dead-fence", generation, "stale", owner=old_owner
        )
        row_after_stale = _row(db, "callback", "dead-fence")
        accepted = await q.mark_dead(
            "callback", "dead-fence", generation, "exhausted", owner="new-worker"
        )
        row_after_accepted = _row(db, "callback", "dead-fence")
        await q.close()
        return stale, row_after_stale, accepted, row_after_accepted

    stale, row_after_stale, accepted, row_after_accepted = run(scenario())

    assert stale is False
    assert row_after_stale["state"] == "running"
    assert row_after_stale["owner"] == "new-worker"
    assert accepted is True
    assert row_after_accepted["state"] == "dead"
    assert row_after_accepted["owner"] is None


def test_mark_dead_without_owner_keeps_legacy_behavior(tmp_path: Path) -> None:
    """旧调用不传 owner：行为与合并前一致（仅 generation 守卫），pending 行可标 dead。"""
    db = tmp_path / "effects.sqlite"

    async def scenario() -> tuple[bool, dict[str, Any]]:
        q = EffectQueue(db)
        _, generation = await q.enqueue(
            "callback", "dead-legacy", {"method": "POST", "path": "/legacy", "body": None}
        )
        ok = await q.mark_dead("callback", "dead-legacy", generation, "boom")
        row = _row(db, "callback", "dead-legacy")
        await q.close()
        return ok, row

    ok, row = run(scenario())

    assert ok is True
    assert row["state"] == "dead"


def test_direct_callback_dead_mark_does_not_clobber_other_owner(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """R-07：直发失败时若该行已被其他 worker claim，``mark_dead`` 必须被 owner 守卫拒绝。"""
    db = tmp_path / "effects.sqlite"
    monkeypatch.setattr(jc, "_write_dead_letter", lambda **kwargs: None)
    other_owner = "other-worker"
    lease = effects._now_ms() + 60_000

    class _RacingHttpClient(_FakeHttpClient):
        """模拟：直发期间另一 worker claim 了同一行，随后直发收到 500。"""

        async def request(self, method: str, path: str, json: Any = None) -> _FakeResponse:
            _exec_sql(
                db,
                "UPDATE effect SET state='running', owner=?, lease_expires_at=? "
                "WHERE kind='callback'",
                (other_owner, lease),
            )
            return await super().request(method, path, json=json)

    async def scenario() -> dict[str, Any]:
        q = EffectQueue(db)
        client = jc.JavaCallbackClient(
            base_url="http://java.test", max_attempts=1, retry_base_delay=0.0
        )
        client._client = _RacingHttpClient([500])
        client.attach_effect_queue(q)
        with pytest.raises(ApiError):
            await client.report_task_status(42, status="error")
        row = _row(db, "callback", _rows(db)[0]["key"])
        await q.close()
        return row

    row = run(scenario())

    assert row["state"] == "running"
    assert row["owner"] == other_owner
