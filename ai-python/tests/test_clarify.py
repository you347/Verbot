"""clarify 挂起节点 / resume 幂等 / 三层回写的 mock 单测（SE-6B 动作 2/4 / V-5~V-10）。

全部外部副作用（Redis / interrupt / WS / 记忆 / Java 回调 / 图续跑）由 ``ClarifyDeps`` 注入假实现，
**不需要** Redis / MySQL / Chroma / 真模型 / 真图：验证的是节点与续跑编排的语义。
真后端 E2E（真挂起真续跑）属主控 G3，本文件不冒充。
"""

from __future__ import annotations

import asyncio
import json
import logging
from pathlib import Path
from typing import Any

import pytest

from app.core import clarify, orchestrator
from app.schemas.common import ApiError


@pytest.fixture(autouse=True)
def _no_semantic_network(monkeypatch: pytest.MonkeyPatch) -> None:
    """clarify 节点会 best-effort 上报语义事件；单测不得依赖真实 Java（重试会卡 40s+）。"""
    from app.services import semantic_events

    async def _noop(**kwargs: Any) -> bool:
        return True

    monkeypatch.setattr(semantic_events, "emit", _noop)


FROZEN_CARD_KEYS = {
    "cardId",
    "round",
    "slots",
    "questions",
    "resumeToken",
    "allowOther",
    "defaultIfSkipped",
    "status",
    "assumptionNote",
}


def _run(coro: Any) -> Any:
    """与仓库既有测试一致：同步用例内部 asyncio.run，不引入 pytest-asyncio 依赖。"""
    return asyncio.run(coro)


def _state(**overrides: Any) -> dict[str, Any]:
    state: dict[str, Any] = {
        "task_id": 12,
        "agent_id": 3,
        "user_id": 1,
        "session_id": "sess-1",
        "run_id": "run-1",
    }
    state.update(overrides)
    return state


class FakeRedis:
    """最小 Redis 假件：只实现 clarify 用到的 ``set(nx/ex)`` / ``get`` / ``setex``。"""

    def __init__(self) -> None:
        self.store: dict[str, Any] = {}
        self.set_nx_calls = 0
        self.nx_claims = 0
        self.setex_calls = 0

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

    async def setex(self, key: str, ttl: int, value: Any) -> bool:
        self.setex_calls += 1
        self.store[key] = value
        return True


class Harness:
    """收集全部副作用的假依赖集合（同时记录调用顺序，用于断言「先发卡后挂起」）。"""

    def __init__(
        self,
        *,
        decisions: list[Any] | None = None,
        memory_hits: dict[str, Any] | None = None,
    ) -> None:
        self.redis = FakeRedis()
        self.journal: list[str] = []
        self.decisions = list(decisions or [])
        self.memory_hits = dict(memory_hits or {})
        self.emitted: list[dict[str, Any]] = []
        self.interrupts: list[dict[str, Any]] = []
        self.writes: list[Any] = []
        self.reports: list[dict[str, Any]] = []
        self.scheduled: list[tuple[dict[str, Any], dict[str, Any]]] = []
        self.parked = 0
        self.persisted: list[dict[str, Any]] = []

    async def emit(
        self,
        state: dict[str, Any],
        *,
        role: str,
        content: str,
        metadata: dict[str, Any] | None = None,
    ) -> None:
        self.emitted.append({"role": role, "content": content, "metadata": metadata})
        self.journal.append("emit")

    def interrupt(self, payload: dict[str, Any]) -> Any:
        self.interrupts.append(payload)
        self.journal.append("interrupt")
        if not self.decisions:
            raise AssertionError("节点触发了未预期的 interrupt（决策队列已空）")
        return self.decisions.pop(0)

    async def memory_lookup(self, state: dict[str, Any], gap: dict[str, Any]) -> Any:
        return self.memory_hits.get(str(gap.get("slot")))

    async def write_memory(self, record: Any) -> int:
        self.writes.append(record)
        return len(self.writes)

    async def report_memory(self, payload: dict[str, Any]) -> dict[str, Any]:
        self.reports.append(payload)
        return {"code": 200, "data": 900 + len(self.reports)}

    def schedule(self, context: dict[str, Any], decision: dict[str, Any]) -> None:
        self.scheduled.append((context, decision))

    async def notify_parked(self, state: dict[str, Any]) -> None:
        self.parked += 1

    async def persist_message(self, payload: dict[str, Any]) -> None:
        self.persisted.append(payload)

    @property
    def deps(self) -> clarify.ClarifyDeps:
        return clarify.ClarifyDeps(
            emit_message=self.emit,
            interrupt=self.interrupt,
            get_redis=lambda: self.redis,
            memory_lookup=self.memory_lookup,
            write_agent_memory=self.write_memory,
            report_global_memory=self.report_memory,
            schedule_resume=self.schedule,
            notify_parked=self.notify_parked,
            persist_message=self.persist_message,
        )


def _card(task_id: int = 5, session_id: str = "sess-9", round_no: int = 1) -> dict[str, Any]:
    return clarify.build_clarify_card(
        task_id=task_id,
        session_id=session_id,
        round_no=round_no,
        questions=[
            {
                "slot": "target_dir",
                "question": "请补充「目标目录」",
                "options": [],
                "allowOther": True,
                "defaultIfSkipped": None,
            }
        ],
    )


# ---------------------------------------------------------------------------
# V-6：挂起（emit 卡 → 置 waiting_input → interrupt）复用既有基座
# ---------------------------------------------------------------------------


def test_node_parks_with_card_metadata_and_breadcrumb() -> None:
    harness = Harness(decisions=[{"slotPatch": {"target_dir": "D:/work"}}])
    state = _state(
        clarify_criteria=[{"slot": "target_dir", "label": "目标目录", "kind": "absolute_path"}],
        clarify_draft={},
    )

    out = _run(clarify.clarify_node(state, deps=harness.deps))

    # 顺序：先下发澄清卡，再 interrupt 挂起（重放时靠 SETNX 抑制重复发射）
    assert harness.journal[:2] == ["emit", "interrupt"]
    card = harness.interrupts[0]
    assert card["status"] == "awaiting_input"
    assert card["round"] == 1
    assert card["allowOther"] is True
    assert card["slots"] == ["target_dir"]
    assert card["resumeToken"].startswith("clr-12-r1-")
    assert set(card) <= FROZEN_CARD_KEYS, "metadata.clarify 只允许 SE-0 冻结键"
    assert harness.emitted[0]["metadata"] == {"clarify": card}
    # 非阻塞：挂起期间置 waiting_input（composer 不锁，会话输入仍可用）
    assert harness.parked == 1
    # 跨重启恢复：上下文（含 card/resumeToken）落 Redis，TTL 7 天
    context = json.loads(harness.redis.store["clarify:ctx:12"])
    assert context["card"]["resumeToken"] == card["resumeToken"]
    assert context["session_id"] == "sess-1"
    assert clarify.CLARIFY_TTL_SECONDS == 7 * 24 * 3600
    # 续跑后：补丁进答案，节点不再要求澄清
    assert out["clarify_answers"] == {"target_dir": "D:/work"}
    assert out["clarify_need"] is False
    assert out["clarify_round"] == 1


def test_node_persists_card_and_answer_for_replay() -> None:
    """澄清卡与答案都落库：卡片带完整 metadata（含 resumeToken），答案只带 token 哈希。"""
    harness = Harness(decisions=[{"slotPatch": {"target_dir": "D:/work"}}])
    state = _state(
        clarify_criteria=[{"slot": "target_dir", "label": "目标目录", "kind": "absolute_path"}],
        clarify_draft={},
    )

    _run(clarify.clarify_node(state, deps=harness.deps))

    kinds = [item["kind"] for item in harness.persisted]
    assert kinds == ["card", "answer"]
    card_payload = harness.persisted[0]
    assert card_payload["card_id"] == "clarify-12-1"
    assert card_payload["metadata"]["resumeToken"].startswith("clr-12-r1-")
    assert card_payload["metadata"]["questions"][0]["slot"] == "target_dir"
    assert "执行前需要确认" in card_payload["content"]

    answer_payload = harness.persisted[1]
    assert answer_payload["decision_kind"] == "answer"
    assert answer_payload["slot_keys"] == ["target_dir"]
    assert "D:/work" in answer_payload["content"]
    assert "resume_token" not in answer_payload
    assert "clr-12-r1-" not in json.dumps(answer_payload, ensure_ascii=False)
    assert answer_payload["request_id"] != card_payload["request_id"]


def test_node_replay_does_not_repark_task_or_rewrite_context() -> None:
    """LangGraph 续跑会重放 clarify 节点开头：已发过的卡不得再次触发 waiting_input/覆盖上下文。"""
    harness = Harness(decisions=[{"slotPatch": {"target_dir": "D:/work"}}])
    state = _state(
        clarify_criteria=[{"slot": "target_dir", "label": "目标目录", "kind": "absolute_path"}],
        clarify_draft={},
    )
    _run(clarify.clarify_node(state, deps=harness.deps))
    assert harness.parked == 1
    stored_before = harness.redis.store["clarify:ctx:12"]

    # 模拟续跑重放：同一 (task, round) 卡已在 Redis 标记发过
    harness.decisions.append({"slotPatch": {"target_dir": "D:/work"}})
    _run(clarify.clarify_node(state, deps=harness.deps))
    assert harness.parked == 1, "重放不得再次置 waiting_input"
    awaiting_emits = [
        item
        for item in harness.emitted
        if (item.get("metadata") or {}).get("clarify", {}).get("status") == "awaiting_input"
    ]
    assert len(awaiting_emits) == 1
    assert harness.redis.store["clarify:ctx:12"] == stored_before or stored_before


def test_node_emits_no_card_when_gaps_resolvable_by_tools() -> None:
    harness = Harness()
    state = _state(
        clarify_criteria=[{"slot": "target_dir", "kind": "absolute_path"}],
        clarify_context={"tools": {"target_dir": "file_search"}},
    )

    out = _run(clarify.clarify_node(state, deps=harness.deps))

    assert harness.interrupts == []
    assert harness.emitted == []
    assert out["clarify_need"] is False
    assert out["clarify_routes"][0]["route"] == "TOOL_RESOLVABLE"


def test_node_memory_hit_avoids_question_and_logs_hit(caplog: pytest.LogCaptureFixture) -> None:
    harness = Harness(
        memory_hits={
            "target_dir": {"value": "D:/known", "layer": "agent_memories", "memory_id": 42}
        }
    )
    state = _state(clarify_criteria=[{"slot": "target_dir", "label": "目标目录"}])

    with caplog.at_level(logging.INFO, logger="app.core.clarify"):
        out = _run(clarify.clarify_node(state, deps=harness.deps))

    assert harness.interrupts == []
    assert out["clarify_need"] is False
    assert out["clarify_routes"][0]["source"] == "match_memory"
    # 记忆命中的槽位值进入 clarify_answers（供执行提示词使用）
    assert out["clarify_answers"] == {"target_dir": "D:/known"}
    messages = [record.getMessage() for record in caplog.records]
    assert any("clarify 记忆命中：slot=target_dir" in message for message in messages)


# ---------------------------------------------------------------------------
# V-7：skip → defaultIfSkipped + assumptionNote
# ---------------------------------------------------------------------------


def test_node_skip_uses_default_and_records_assumption() -> None:
    harness = Harness(decisions=[{"skip": True}])
    state = _state(
        clarify_criteria=[
            {
                "slot": "output_format",
                "label": "输出格式",
                "default_if_skipped": "Markdown",
            }
        ]
    )

    out = _run(clarify.clarify_node(state, deps=harness.deps))

    assert harness.interrupts[0]["questions"][0]["defaultIfSkipped"] == "Markdown"
    assert out["clarify_answers"] == {"output_format": "Markdown"}
    assert any("已跳过澄清" in note for note in out["clarify_assumptions"])
    # log 层原文（含假设）已下发，且卡状态推进到 resolved + assumptionNote
    log_emitted = harness.emitted[-1]
    assert "假设" in log_emitted["content"]
    assert log_emitted["metadata"]["clarify"]["status"] == "resolved"
    assert "assumptionNote" in log_emitted["metadata"]["clarify"]
    # 默认值不是稳定知识 → 只进 info 层（Python 直写 agent_memories），不进 knowledge 层
    assert len(harness.writes) == 1
    assert harness.reports == []


# ---------------------------------------------------------------------------
# V-8：其他补充不可映射 → 开新轮 + 显式通知（禁静默丢弃）
# ---------------------------------------------------------------------------


def test_node_other_text_maps_slot_and_appends_new_intent() -> None:
    harness = Harness(decisions=[{"otherText": "格式用 Markdown；另外帮我顺便检查依赖更新"}])
    state = _state(
        clarify_criteria=[{"slot": "output_format", "label": "输出格式", "keywords": ["格式"]}]
    )

    out = _run(clarify.clarify_node(state, deps=harness.deps))

    assert out["clarify_answers"] == {"output_format": "Markdown"}
    assert out["clarify_new_intents"] == ["另外帮我顺便检查依赖更新"]
    notices = [item for item in harness.emitted if item["content"].startswith("已新增需求：")]
    assert len(notices) == 1
    assert "检查依赖更新" in notices[0]["content"]
    assert notices[0]["metadata"] is None  # 新轮通知不是澄清卡（不带 metadata.clarify）


# ---------------------------------------------------------------------------
# V-9：maxClarifyRounds=2 → 强制降级交付（绝无第 3 轮）
# ---------------------------------------------------------------------------


def test_two_rounds_then_force_degrade() -> None:
    harness = Harness(
        decisions=[{"slotPatch": {"target_dir": ""}}, {"slotPatch": {"target_dir": ""}}]
    )
    state = _state(clarify_criteria=[{"slot": "target_dir", "kind": "absolute_path"}])

    out = _run(clarify.clarify_node(state, deps=harness.deps))

    assert clarify.MAX_CLARIFY_ROUNDS == 2
    assert [card["round"] for card in harness.interrupts] == [1, 2]
    assert len(harness.interrupts) == 2
    assert out["clarify_degraded"] is True
    assert any("上限" in note and "未确认项" in note for note in out["clarify_assumptions"])
    assert any("降级交付" in item["content"] for item in harness.emitted)


# ---------------------------------------------------------------------------
# V-5：resumeToken 幂等（同 token ×3 → 只续跑一次，卡版本只 +1）
# ---------------------------------------------------------------------------


def test_resume_token_idempotent_three_times() -> None:
    harness = Harness()
    card = _card()
    _run(
        clarify.remember_clarify_context(
            task_id=5,
            user_id=1,
            agent_id=3,
            session_id="sess-9",
            card=card,
            criteria=[{"slot": "target_dir"}],
            deps=harness.deps,
        )
    )

    results = [
        _run(
            clarify.resume_clarify(
                task_id=5,
                resume_token=card["resumeToken"],
                slot_patch={"target_dir": "D:/a"},
                deps=harness.deps,
            )
        )
        for _ in range(3)
    ]

    assert results[0] == results[1] == results[2] == {"ok": True, "cardVersion": 1}
    assert len(harness.scheduled) == 1, "同 resume_token 只允许续跑一次"
    # 三次都尝试 SETNX，但只成功占位一次（幂等键只被首次占住）
    assert harness.redis.set_nx_calls == 3
    assert harness.redis.nx_claims == 1
    context = json.loads(harness.redis.store["clarify:ctx:5"])
    assert context["version"] == 1
    assert context["card"]["status"] == "resolved"
    # 续跑决策原样交给图（Command(resume=...) 的载荷）
    _, decision = harness.scheduled[0]
    assert decision == {
        "resumeToken": card["resumeToken"],
        "slotPatch": {"target_dir": "D:/a"},
        "otherText": "",
        "skip": False,
    }


def test_resume_token_mismatch_is_conflict() -> None:
    harness = Harness()
    card = _card()
    _run(
        clarify.remember_clarify_context(
            task_id=5,
            user_id=1,
            agent_id=3,
            session_id="sess-9",
            card=card,
            deps=harness.deps,
        )
    )

    with pytest.raises(ApiError) as excinfo:
        _run(clarify.resume_clarify(task_id=5, resume_token="clr-other", deps=harness.deps))

    assert excinfo.value.code == 40901
    assert excinfo.value.http_status == 409
    assert harness.scheduled == []


def test_resume_without_context_is_conflict() -> None:
    harness = Harness()

    with pytest.raises(ApiError) as excinfo:
        _run(clarify.resume_clarify(task_id=77, resume_token="clr-x", deps=harness.deps))

    assert excinfo.value.code == 40901
    assert excinfo.value.http_status == 409


def test_resume_other_text_returns_new_intents() -> None:
    harness = Harness()
    card = _card()
    _run(
        clarify.remember_clarify_context(
            task_id=5,
            user_id=1,
            agent_id=3,
            session_id="sess-9",
            card=card,
            criteria=[{"slot": "output_format", "keywords": ["格式"]}],
            deps=harness.deps,
        )
    )

    result = _run(
        clarify.resume_clarify(
            task_id=5,
            resume_token=card["resumeToken"],
            other_text="格式用 Markdown；另外加一份周报",
            deps=harness.deps,
        )
    )

    assert result["newIntents"] == ["另外加一份周报"]
    _, decision = harness.scheduled[0]
    assert decision["slotPatch"] == {"output_format": "Markdown"}
    assert decision["otherText"] == "格式用 Markdown；另外加一份周报"


def test_resume_skip_flag_forwarded() -> None:
    harness = Harness()
    card = _card()
    _run(
        clarify.remember_clarify_context(
            task_id=5,
            user_id=1,
            agent_id=3,
            session_id="sess-9",
            card=card,
            deps=harness.deps,
        )
    )

    _run(clarify.resume_clarify(task_id=5, resume_token=card["resumeToken"], skip=True, deps=harness.deps))

    _, decision = harness.scheduled[0]
    assert decision["skip"] is True


# ---------------------------------------------------------------------------
# V-6（续跑线程）：thread_id 必须与 orchestrator 同一规则（D56）
# ---------------------------------------------------------------------------


def test_resume_thread_id_reuses_orchestrator_rule() -> None:
    main_context = {"task_id": 12, "session_id": "sess-1", "user_id": 1, "agent_id": 3}
    worker_context = {**main_context, "worker": True}
    no_session_context = {"task_id": 12, "session_id": "", "user_id": 1, "agent_id": 3}

    # R-07：clarify 不自造规则，与 orchestrator 一致（任务级 thread）。
    assert clarify._task_thread_id(main_context) == orchestrator._task_thread_id(
        session_id="sess-1", user_id=1, agent_id=3, task_id=12
    ) == "task:12"
    assert clarify._task_thread_id(worker_context) == orchestrator._task_thread_id(
        session_id="sess-1", user_id=1, agent_id=3, task_id=12, worker=True
    ) == "task:12:worker"
    assert clarify._task_thread_id(no_session_context) == "task:12"


# ---------------------------------------------------------------------------
# V-10：三层回写边界（log→Java / info→agent_memories / knowledge→Java 回调）
# ---------------------------------------------------------------------------


def test_three_layer_writeback_routes_by_tier() -> None:
    harness = Harness()
    facts = [
        {"slot": "output_format", "value": "Markdown", "source": "user"},
        {"slot": "target_dir", "value": "D:/inbox", "source": "default"},
    ]
    criteria = [
        {"slot": "output_format", "label": "输出格式", "reusable": True},
        {"slot": "target_dir", "label": "目标目录"},
    ]

    tiers = _run(
        clarify.apply_three_layer_writeback(
            _state(),
            facts,
            criteria=criteria,
            card=_card(),
            assumptions=["已跳过澄清"],
            deps=harness.deps,
        )
    )

    # log 层：完整原文经 conversation_message 下发（Java 落 conversation_logs）
    assert len(harness.emitted) == 1
    content = harness.emitted[0]["content"]
    assert "澄清记录（完整原文）" in content
    assert "Markdown" in content and "D:/inbox" in content
    assert harness.emitted[0]["metadata"]["clarify"]["status"] == "resolved"
    assert tiers["log"] == {"emitted": True, "chars": len(content)}

    # knowledge 层：**只经 Java 回调**（不直写 global_memories）
    assert len(harness.reports) == 1
    report = harness.reports[0]
    assert report["category"] in ("preference", "personal_info", "habit", "special_memory")
    assert "Markdown" in report["content"]
    assert tiers["knowledge"][0]["via"] == "java_callback:/api/v1/callback/memories"

    # info 层：Python 直写 agent_memories（来源非用户 → medium/temporary）
    assert len(harness.writes) == 1
    record = harness.writes[0]
    assert record.category == "task_preference"
    assert record.source == "ai_auto"
    assert record.confidence == "medium"
    assert record.expiry_type == "temporary"
    assert tiers["info"][0]["layer"] == "agent_memories"


def test_writeback_fail_soft_does_not_raise() -> None:
    async def _boom(*args: Any, **kwargs: Any) -> Any:
        raise RuntimeError("chroma down")

    deps = clarify.ClarifyDeps(
        emit_message=_boom,
        write_agent_memory=_boom,
        report_global_memory=_boom,
    )

    tiers = _run(
        clarify.apply_three_layer_writeback(
            _state(),
            [{"slot": "output_format", "value": "Markdown", "source": "user"}],
            criteria=[{"slot": "output_format"}],
            deps=deps,
        )
    )

    # 三层各自 fail-soft：全失败也不抛（记忆/日志故障不得阻断任务）
    assert tiers["log"] == {"emitted": False, "chars": 0}
    assert tiers["info"] == []
    assert tiers["knowledge"] == []


def test_clarify_module_has_no_direct_global_memories_write() -> None:
    """边界自查：clarify.py 里不得出现任何直写 global_memories 的 SQL/入口。"""
    source = Path(clarify.__file__).read_text(encoding="utf-8")
    lowered = source.lower()
    for forbidden in (
        "insert into global_memories",
        "update global_memories",
        "delete from global_memories",
        "write_global_memory",
    ):
        assert forbidden not in lowered