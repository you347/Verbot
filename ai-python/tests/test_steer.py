"""steer 模块（原子 drain / 步界注入 / 临界区 / maxSteer5 / replanHint / 降级）mock 单测。

对应 ``doc/电子规划/se/cards/SE-7B-STEER-BE.md`` V-1 ~ V-9 与 V-11（零 LLM / 冻结 metadata）。
全部外部副作用（Redis / WS 发射 / 运行态探测 / 时钟）经 ``steer.SteerDeps`` 注入假件，
**不需要** Redis / MySQL / 模型 / 真编排器 / 真服务：验证的是边界协议与状态机语义。
真后端 E2E（真 run 真注入真 flush）属主控 G3，本文件不冒充。
"""

from __future__ import annotations

import asyncio
from pathlib import Path
from typing import Any

import pytest

from app.core import steer
from app.schemas.common import ApiError
from app.services import semantic_events

TASK = 12
SESSION = "sess-1"


# ---------------------------------------------------------------------------
# 假件
# ---------------------------------------------------------------------------


class FakeRedis:
    """最小 Redis 假件：``set(nx/ex)`` / ``get`` / ``incr`` / ``decr`` / ``delete``。"""

    def __init__(self) -> None:
        self.store: dict[str, Any] = {}
        self.set_nx_calls = 0
        self.nx_claims = 0
        self.incr_calls = 0
        self.decr_calls = 0
        self.delete_calls = 0

    async def set(self, key: str, value: Any, nx: bool = False, ex: int | None = None) -> Any:
        if nx:
            self.set_nx_calls += 1
            if key in self.store:
                return None
            self.store[key] = value
            self.nx_claims += 1
            return True
        self.store[key] = value
        return True

    async def get(self, key: str) -> Any:
        return self.store.get(key)

    async def incr(self, key: str) -> int:
        self.incr_calls += 1
        self.store[key] = int(self.store.get(key, 0)) + 1
        return self.store[key]

    async def decr(self, key: str) -> int:
        self.decr_calls += 1
        self.store[key] = int(self.store.get(key, 0)) - 1
        return self.store[key]

    async def delete(self, key: str) -> int:
        self.delete_calls += 1
        self.store.pop(key, None)
        return 1


class Harness:
    """收集全部副作用的假依赖集合。"""

    def __init__(self, *, running: bool = True) -> None:
        self.redis = FakeRedis()
        self.emitted: list[dict[str, Any]] = []
        self.running: set[int] = {TASK} if running else set()
        self.clock = 1000.0
        self.deps = steer.SteerDeps(
            get_redis=lambda: self.redis,
            emit_message=self.emit,
            is_running=lambda task_id: int(task_id) in self.running,
            now=self.tick,
        )

    def tick(self) -> float:
        self.clock += 1.0
        return self.clock

    async def emit(
        self,
        state: dict[str, Any],
        *,
        role: str,
        content: str,
        metadata: dict[str, Any] | None = None,
    ) -> None:
        self.emitted.append(
            {
                "role": role,
                "content": content,
                "metadata": metadata,
                "state_task_id": state.get("task_id"),
            }
        )


@pytest.fixture(autouse=True)
def _clean_runs() -> Any:
    """进程态缓冲是模块级单例：每个用例前后都清空，避免串状态。"""
    steer.reset_all()
    yield
    steer.reset_all()


@pytest.fixture(autouse=True)
def _quiet_semantic_events(monkeypatch: pytest.MonkeyPatch) -> None:
    """steer 的语义事件是 best-effort 外部上报；本文件只测状态机，不碰网络/Effect 队列。

    不 mock 时 ``steer._emit_semantic`` 会走 ``java_callback`` 客户端；CI 无 Java 服务
    时可能等待重试，导致用例挂起。这里只替换语义事件发射，保留 steer 全部业务逻辑。
    """

    async def _noop(**_kwargs: Any) -> bool:
        return True

    monkeypatch.setattr(semantic_events, "emit", _noop)


def _run(coro: Any) -> Any:
    """与仓库既有测试一致：同步用例内部 asyncio.run，不引入 pytest-asyncio 依赖。"""
    return asyncio.run(coro)


async def _submit(
    harness: Harness,
    *,
    cmid: str = "cm-1",
    qid: str = "q-1",
    version: int = 1,
    text: str = "改用周报格式",
    payload: dict[str, Any] | None = None,
) -> dict[str, Any]:
    return await steer.submit_steer(
        task_id=TASK,
        client_message_id=cmid,
        queue_id=qid,
        version=version,
        payload=payload if payload is not None else {"text": text},
        session_id=SESSION,
        deps=harness.deps,
    )


async def _boundary(harness: Harness, *, step: int, queue_ids: list[str] | None = None) -> list[steer.SteerItem]:
    return await steer.inject_at_boundary(
        {"task_id": TASK, "session_id": SESSION, "user_id": 1, "agent_id": 3},
        step_order=step,
        queue_ids=queue_ids,
        deps=harness.deps,
    )


# ---------------------------------------------------------------------------
# V-1 边界注入（非 mid-token）
# ---------------------------------------------------------------------------


def test_boundary_injection_only_at_step_boundary() -> None:
    async def scenario() -> None:
        h = Harness()
        await steer.ensure_run(TASK, run_id="run-1", session_id=SESSION, deps=h.deps)
        r1 = await _submit(h, cmid="cm-a", qid="q-a", text="先读 README")
        r2 = await _submit(h, cmid="cm-b", qid="q-b", text="再写周报")
        assert r1 == {"ok": True, "accepted": True, "pending": False}
        assert r2["accepted"] is True
        # 受理阶段只入缓冲：不注入上下文、不发 APPLIED（禁 mid-streaming-token）
        assert h.emitted == []
        assert [item.queue_id for item in steer.buffered(TASK)] == ["q-a", "q-b"]

        items = await _boundary(h, step=2)
        assert [item.queue_id for item in items] == ["q-a", "q-b"]
        assert [steer.context_message(item) for item in items] == ["先读 README", "再写周报"]
        assert len(h.emitted) == 2
        assert [m["metadata"]["atStep"] for m in h.emitted] == [2, 2]
        # 注入后缓冲清空、状态落到 injected（不会在后续边界重复注入）
        assert steer.buffered(TASK) == []
        assert [i.status for i in steer.buffered(TASK, statuses=(steer.STATUS_INJECTED,))] == [
            steer.STATUS_INJECTED,
            steer.STATUS_INJECTED,
        ]
        assert await _boundary(h, step=3) == []

    _run(scenario())


def test_lazy_run_registration_and_no_auto_inject_without_boundary() -> None:
    async def scenario() -> None:
        h = Harness()
        # 不调用 ensure_run：submit 在运行态探测为真时惰性建缓冲（G3 漏接也不丢插话）
        result = await _submit(h)
        assert result["accepted"] is True
        assert steer.get_run(TASK) is not None
        # 没有步骤边界就永不注入（非 mid-token）
        await asyncio.sleep(0)
        assert h.emitted == []
        assert len(steer.buffered(TASK)) == 1

    _run(scenario())


# ---------------------------------------------------------------------------
# V-2 drain 原子（并发不重复）
# ---------------------------------------------------------------------------


def test_drain_atomic_across_concurrent_callers() -> None:
    async def scenario() -> None:
        h = Harness()
        await steer.ensure_run(TASK, run_id="run-1", session_id=SESSION, deps=h.deps)
        await _submit(h, cmid="cm-1", qid="q-1")

        batches = await asyncio.gather(*(steer.drain(TASK, deps=h.deps) for _ in range(5)))
        taken = [item.queue_id for batch in batches for item in batch]
        assert taken == ["q-1"]  # 5 个并发 drain 合计只取到一次
        assert steer.buffered(TASK, statuses=(steer.STATUS_QUEUED,)) == []
        assert [i.status for i in steer.buffered(TASK, statuses=(steer.STATUS_STEERING,))] == [
            steer.STATUS_STEERING
        ]

        for index in range(11, 15):
            await _submit(h, cmid=f"cm-{index}", qid=f"q-{index}")
        batches = await asyncio.gather(*(steer.drain(TASK, deps=h.deps) for _ in range(4)))
        taken = [item.queue_id for batch in batches for item in batch]
        assert sorted(taken) == ["q-11", "q-12", "q-13", "q-14"]  # 每项恰好被取一次
        assert len(taken) == len(set(taken))

    _run(scenario())


# ---------------------------------------------------------------------------
# V-3 clientMessageId 幂等（同 id ×3 → 注入一次）
# ---------------------------------------------------------------------------


def test_client_message_id_idempotent() -> None:
    async def scenario() -> None:
        h = Harness()
        await steer.ensure_run(TASK, run_id="run-1", session_id=SESSION, deps=h.deps)
        first = await _submit(h, cmid="cm-x", qid="q-1")
        second = await _submit(h, cmid="cm-x", qid="q-1")
        third = await _submit(h, cmid="cm-x", qid="q-1")

        assert first["accepted"] is True
        assert second["accepted"] is True and second.get("duplicate") is True
        assert third["accepted"] is True and third.get("duplicate") is True
        assert h.redis.set_nx_calls == 1  # 进程内索引先命中（SETNX 不再打）
        assert h.redis.nx_claims == 1  # 只有第一次占位成功
        assert h.redis.incr_calls == 1  # 计数只 +1
        assert [item.queue_id for item in steer.buffered(TASK)] == ["q-1"]
        assert int(h.redis.store["steer:count:12"]) == 1

        # 模拟局部索引丢失（重启/换协程）：同 id 再提交必须走 Redis SETNX 去重，不重复入缓冲
        steer.get_run(TASK).by_client_id.clear()
        redis_hit = await _submit(h, cmid="cm-x", qid="q-1")
        assert redis_hit["accepted"] is True and redis_hit.get("duplicate") is True
        assert h.redis.set_nx_calls == 2 and h.redis.nx_claims == 1  # SETNX 命中已有键
        assert len(steer.buffered(TASK)) == 1
        assert h.redis.incr_calls == 1

        items = await _boundary(h, step=4)
        assert len(items) == 1
        assert len(h.emitted) == 1

        # 注入后的重复提交返回 at_step（幂等回放首次结果的终态）
        later = await _submit(h, cmid="cm-x", qid="q-1")
        assert later == {"ok": True, "accepted": True, "pending": False, "at_step": 4}

    _run(scenario())


# ---------------------------------------------------------------------------
# V-4 临界区 pending（不发 APPLIED；离开并到边界才注入 + APPLIED）
# ---------------------------------------------------------------------------


def test_critical_section_pending_then_applied_on_boundary() -> None:
    async def scenario() -> None:
        h = Harness()
        await steer.ensure_run(TASK, run_id="run-1", session_id=SESSION, deps=h.deps)
        journal: list[str] = []

        async with steer.critical_section(TASK):
            assert steer.is_critical(TASK) is True
            result = await _submit(h, cmid="cm-in", qid="q-in")
            journal.append("submitted")
            assert result == {"ok": True, "accepted": True, "pending": True}
            assert h.emitted == []  # 临界区不发 APPLIED
            assert steer.buffered(TASK)[0].status == steer.STATUS_QUEUED
            # 嵌套临界区
            async with steer.critical_section(TASK):
                nested = await _submit(h, cmid="cm-nested", qid="q-nested")
                assert nested["pending"] is True
            journal.append("nested-left")
        assert steer.is_critical(TASK) is False
        journal.append("left")

        outside = await _submit(h, cmid="cm-out", qid="q-out")
        assert outside == {"ok": True, "accepted": True, "pending": False}
        # 离开临界区但未到步骤边界：仍不注入、不发 APPLIED
        assert h.emitted == []
        assert len(steer.buffered(TASK)) == 3

        items = await _boundary(h, step=3)
        journal.append("boundary")
        assert [item.queue_id for item in items] == ["q-in", "q-nested", "q-out"]
        assert [m["metadata"]["atStep"] for m in h.emitted] == [3, 3, 3]
        assert journal == ["submitted", "nested-left", "left", "boundary"]

    _run(scenario())


# ---------------------------------------------------------------------------
# V-5 APPLIED metadata（冻结三键，role=user）
# ---------------------------------------------------------------------------


def test_applied_metadata_frozen_keys_and_emission() -> None:
    async def scenario() -> None:
        h = Harness()
        await steer.ensure_run(TASK, run_id="run-1", session_id=SESSION, deps=h.deps)
        await _submit(h, cmid="cm-5", qid="q-5", text="改成中文标题")
        await _boundary(h, step=7)

        assert len(h.emitted) == 1
        message = h.emitted[0]
        assert message["role"] == "user"
        assert message["content"] == "改成中文标题"
        assert message["state_task_id"] == TASK
        metadata = message["metadata"]
        assert set(metadata) == {"steered", "queueId", "atStep"}
        assert metadata == {"steered": True, "queueId": "q-5", "atStep": 7}

        # 契约键表（events.md §5.3 SE 扩展段）之外不夹带任何字段
        dummy = steer.SteerItem(
            task_id=TASK, client_message_id="c", queue_id="q", version=1, text="t", at_step=9
        )
        assert set(steer.applied_metadata(dummy)) == {"steered", "queueId", "atStep"}

    _run(scenario())


# ---------------------------------------------------------------------------
# V-6 replanHint
# ---------------------------------------------------------------------------


def test_replan_hint_set_after_injection_and_consumable() -> None:
    async def scenario() -> None:
        h = Harness()
        await steer.ensure_run(TASK, run_id="run-1", session_id=SESSION, deps=h.deps)
        await _submit(h)
        assert steer.replan_hint(TASK) is False
        await _boundary(h, step=1)
        assert steer.replan_hint(TASK) is True
        assert steer.consume_replan_hint(TASK) is True
        assert steer.replan_hint(TASK) is False
        assert steer.consume_replan_hint(TASK) is False
        # 再次注入重新置位
        await _submit(h, cmid="cm-2", qid="q-2")
        await _boundary(h, step=2)
        assert steer.replan_hint(TASK) is True

    _run(scenario())


# ---------------------------------------------------------------------------
# V-7 maxSteerPerRun=5（第 6 拒绝 + reason 冻结）
# ---------------------------------------------------------------------------


def test_max_steer_five_accepted_sixth_rejected() -> None:
    async def scenario() -> None:
        h = Harness()
        await steer.ensure_run(TASK, run_id="run-1", session_id=SESSION, deps=h.deps)
        results = [await _submit(h, cmid=f"cm-{i}", qid=f"q-{i}") for i in range(1, 6)]
        assert all(result["accepted"] is True for result in results)
        assert len(steer.buffered(TASK)) == steer.MAX_STEER_PER_RUN
        assert int(h.redis.store["steer:count:12"]) == steer.MAX_STEER_PER_RUN

        sixth = await _submit(h, cmid="cm-6", qid="q-6")
        assert sixth == {"ok": True, "accepted": False, "reason": steer.REJECT_REASON_NEW_TASK}
        assert sixth["reason"] == "建议新建任务"
        assert len(steer.buffered(TASK)) == 5  # 第 6 项不入缓冲
        assert int(h.redis.store["steer:count:12"]) == 5  # 计数回退保持 5
        assert h.redis.decr_calls == 1

        # 同 id 重试返回同一拒绝结果（不再 INCR）
        incr_calls = h.redis.incr_calls
        again = await _submit(h, cmid="cm-6", qid="q-6")
        assert again == sixth
        assert h.redis.incr_calls == incr_calls

        # 第 7 个新 id 也被拒绝
        seventh = await _submit(h, cmid="cm-7", qid="q-7")
        assert seventh["accepted"] is False
        assert seventh["reason"] == "建议新建任务"

    _run(scenario())


# ---------------------------------------------------------------------------
# V-8 run 结束降级（发结束信号；不自动重发）
# ---------------------------------------------------------------------------


def test_run_end_degrades_pending_and_never_resends() -> None:
    async def scenario() -> None:
        h = Harness()
        await steer.ensure_run(TASK, run_id="run-1", session_id=SESSION, deps=h.deps)
        signals: list[int] = []

        async def emit_run_end(task_id: int) -> None:
            signals.append(task_id)

        await _submit(h, cmid="cm-a", qid="q-a")
        await _boundary(h, step=1)  # A 已生效
        await _submit(h, cmid="cm-b", qid="q-b")  # B 仍在缓冲
        assert len(h.emitted) == 1

        result = await steer.end_run(TASK, emit_run_end=emit_run_end, deps=h.deps)
        assert result["degraded"] == ["q-b"]  # 前端把 steering→queued 正常 flush
        assert result["signal_required"] is True
        assert result["signal"] == "existing_agent_status_done"  # 沿用既有信号，无新 WS 事件
        assert result["auto_resend"] is False
        assert result["count"] == 2
        assert signals == [TASK]
        # 后端不自动重发：run 结束后缓冲为空、drain 取不到、也没有新消息
        assert steer.buffered(TASK) == []
        assert await steer.drain(TASK, deps=h.deps) == []
        assert len(h.emitted) == 1
        # 计数键 DEL
        assert "steer:count:12" not in h.redis.store
        # 幂等再结束：不重复发信号
        again = await steer.end_run(TASK, emit_run_end=emit_run_end, deps=h.deps)
        assert again["degraded"] == [] and again["signal_required"] is False
        assert signals == [TASK]

    _run(scenario())


def test_run_end_without_pending_sends_no_signal() -> None:
    async def scenario() -> None:
        h = Harness()
        await steer.ensure_run(TASK, run_id="run-1", session_id=SESSION, deps=h.deps)
        signals: list[int] = []

        async def emit_run_end(task_id: int) -> None:
            signals.append(task_id)

        await _submit(h, cmid="cm-a", qid="q-a")
        await _boundary(h, step=1)
        result = await steer.end_run(TASK, emit_run_end=emit_run_end, deps=h.deps)
        assert result["degraded"] == []
        assert result["signal_required"] is False
        assert signals == []

    _run(scenario())


def test_new_run_replaces_buffer_without_auto_resend() -> None:
    async def scenario() -> None:
        h = Harness()
        await steer.ensure_run(TASK, run_id="run-1", session_id=SESSION, deps=h.deps)
        await _submit(h, cmid="cm-old", qid="q-old")
        # 重试产生新 run：旧缓冲丢弃（前端已按 run 结束降级 flush），计数清零
        run = await steer.ensure_run(TASK, run_id="run-2", session_id=SESSION, deps=h.deps)
        assert run.run_id == "run-2"
        assert steer.buffered(TASK) == []
        assert await steer.drain(TASK, deps=h.deps) == []
        assert len(h.emitted) == 0  # 未自动重发旧插话
        assert "steer:count:12" not in h.redis.store

    _run(scenario())


# ---------------------------------------------------------------------------
# V-9 seq 与 injectedAt 分离（乱序取记实际步）
# ---------------------------------------------------------------------------


def test_injected_at_separated_from_arrival_seq() -> None:
    async def scenario() -> None:
        h = Harness()
        await steer.ensure_run(TASK, run_id="run-1", session_id=SESSION, deps=h.deps)
        await _submit(h, cmid="cm-a", qid="q-a")
        await _submit(h, cmid="cm-b", qid="q-b")
        await _submit(h, cmid="cm-c", qid="q-c")
        assert [item.seq for item in steer.buffered(TASK)] == [1, 2, 3]

        # 乱序取：先注入 seq=2 的项（第 2 步），后注入 seq=1/3（第 5 步）
        first = await _boundary(h, step=2, queue_ids=["q-b"])
        assert [item.queue_id for item in first] == ["q-b"]
        assert first[0].seq == 2 and first[0].at_step == 2

        rest = await _boundary(h, step=5)
        assert [item.queue_id for item in rest] == ["q-a", "q-c"]
        assert [(item.seq, item.at_step) for item in rest] == [(1, 5), (3, 5)]

        injected = steer.buffered(TASK, statuses=(steer.STATUS_INJECTED,))
        by_qid = {item.queue_id: item for item in injected}
        assert by_qid["q-a"].seq == 1 and by_qid["q-a"].at_step == 5  # 先到却后注入
        assert by_qid["q-b"].seq == 2 and by_qid["q-b"].at_step == 2
        assert by_qid["q-b"].injected_at is not None
        assert by_qid["q-a"].injected_at > by_qid["q-b"].injected_at

    _run(scenario())


# ---------------------------------------------------------------------------
# 运行态 / 参数校验
# ---------------------------------------------------------------------------


def test_submit_rejected_when_task_not_running() -> None:
    async def scenario() -> None:
        h = Harness(running=False)
        result = await _submit(h)
        assert result == {"ok": True, "accepted": False, "reason": "任务未在运行中，无法插话"}
        assert steer.buffered(TASK) == []
        assert h.redis.incr_calls == 0 and h.redis.nx_claims == 0
        assert h.emitted == []

    _run(scenario())


def test_invalid_payload_rejected_40001() -> None:
    async def scenario() -> None:
        h = Harness()
        await steer.ensure_run(TASK, run_id="run-1", session_id=SESSION, deps=h.deps)
        with pytest.raises(ApiError) as empty_text:
            await _submit(h, payload={"text": "   "})
        assert empty_text.value.code == 40001
        with pytest.raises(ApiError) as no_text:
            await _submit(h, payload={})
        assert no_text.value.code == 40001
        with pytest.raises(ApiError) as no_cmid:
            await _submit(h, cmid="  ")
        assert no_cmid.value.code == 40001
        assert steer.buffered(TASK) == []

    _run(scenario())


# ---------------------------------------------------------------------------
# V-11 零 LLM / 冻结语义（源码门禁）
# ---------------------------------------------------------------------------


def test_steer_module_has_no_llm_call_and_no_new_ws_event() -> None:
    source = Path(steer.__file__).read_text(encoding="utf-8")
    forbidden = (
        "build_chat_model",
        "langchain",
        "from app.core.llm",
        "from app.schemas.ws_events",
        "build_conversation_message",
    )
    for token in forbidden:
        assert token not in source, f"steer.py 不得引入：{token}"

    # 注入的是上下文拼接，不是额外 LLM 判定：模块只有既有 conversation_message 发射路径
    assert "_emit_conversation_message" in source
    assert steer.MAX_STEER_PER_RUN == 5
    assert steer.STEER_IDEM_KEY == "steer:{task_id}:{client_message_id}"
    assert steer.STEER_COUNT_KEY == "steer:count:{task_id}"
    assert steer.STEER_TTL_SECONDS == 7 * 24 * 3600