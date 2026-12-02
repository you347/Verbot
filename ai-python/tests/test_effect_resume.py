"""H3-03 Effect resume：claim / graph_started 守卫 / ack / 启动重放。

全部使用临时 ``effects.sqlite`` + fake ``_rehang_direct``；不连 Java/Redis/真图。
"""

from __future__ import annotations

import asyncio
import sqlite3
from pathlib import Path
from typing import Any

import pytest

from app.core import effects, recovery, resume_effect
from app.schemas.common import ApiError

TASK_ID = 42
SOURCE_RUN = "11111111-1111-4111-8111-111111111111"
TARGET_RUN = "22222222-2222-4222-8222-222222222222"
RECOVERY_ID = "44444444-4444-4444-8444-444444444444"
KEY = f"resume:{RECOVERY_ID}"


def _run(coro: Any) -> Any:
    return asyncio.run(coro)


def _queue(tmp_path: Path) -> effects.EffectQueue:
    return effects.EffectQueue(tmp_path / "effects.sqlite")


def _payload() -> dict[str, Any]:
    return resume_effect.build_payload(
        task_id=TASK_ID,
        source_run_id=SOURCE_RUN,
        target_run_id=TARGET_RUN,
        recovery_id=RECOVERY_ID,
    )


def _effect_state(queue: effects.EffectQueue, key: str = KEY) -> list[str]:
    with sqlite3.connect(str(queue.path)) as conn:
        rows = conn.execute(
            "SELECT state FROM effect WHERE kind='resume' AND key=? ORDER BY generation",
            (key,),
        ).fetchall()
    return [str(row[0]) for row in rows]


def _fake_rehang(monkeypatch: pytest.MonkeyPatch, calls: list[dict[str, Any]],
                 exc: Exception | None = None) -> None:
    async def _direct(task_id: int, source_run_id: str, target_run_id: str,
                      recovery_id: str, policy: str, **kwargs: Any) -> dict[str, Any]:
        calls.append({
            "task_id": task_id, "source_run_id": source_run_id,
            "target_run_id": target_run_id, "recovery_id": recovery_id,
            "policy": policy,
        })
        if exc is not None:
            raise exc
        return {"status": "waiting_input", "kind": "plan"}

    monkeypatch.setattr(recovery, "_rehang_direct", _direct)


# ---------------------------------------------------------------------------
# 队列标记：claim / status / ack
# ---------------------------------------------------------------------------


def test_resume_marker_claim_start_ack(tmp_path: Path) -> None:
    queue = _queue(tmp_path)
    marker = _run(queue.claim_resume(
        KEY, task_id=TASK_ID, source_run_id=SOURCE_RUN, target_run_id=TARGET_RUN))
    assert marker.state == "claimed"
    assert marker.graph_started_at is None

    assert _run(queue.mark_resume_graph_started(KEY)) is True
    marker = _run(queue.resume_status(KEY))
    assert marker is not None and marker.state == "graph_started"
    assert marker.graph_started_at is not None

    assert _run(queue.ack_resume(KEY)) is True
    marker = _run(queue.resume_status(KEY))
    assert marker is not None and marker.state == "acked"
    assert marker.acked_at is not None
    # ack 后再次 claim 不得把状态重置成 claimed（否则会重放）
    again = _run(queue.claim_resume(
        KEY, task_id=TASK_ID, source_run_id=SOURCE_RUN, target_run_id=TARGET_RUN))
    assert again.state == "acked"
    assert again.graph_started_at is not None


def test_claim_key_is_exclusive(tmp_path: Path) -> None:
    queue = _queue(tmp_path)
    _run(queue.enqueue(effects.KIND_RESUME, KEY, _payload()))
    first = _run(queue.claim_key(effects.KIND_RESUME, KEY))
    assert first is not None
    assert _run(queue.claim_key(effects.KIND_RESUME, KEY)) is None
    assert _run(queue.complete(
        first.kind, first.key, first.generation, owner=first.owner)) is True
    assert _run(queue.claim_key(effects.KIND_RESUME, KEY)) is None


def test_mark_dead_by_key(tmp_path: Path) -> None:
    queue = _queue(tmp_path)
    _run(queue.enqueue(effects.KIND_RESUME, KEY, _payload()))
    assert _run(queue.mark_dead_by_key(
        effects.KIND_RESUME, KEY, "resume_already_started")) is True
    assert _effect_state(queue) == ["dead"]


# ---------------------------------------------------------------------------
# run_resume_effect：成功 / 重复 / 失败后不重放
# ---------------------------------------------------------------------------


def test_run_resume_effect_happy_path(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
    calls: list[dict[str, Any]] = []
    _fake_rehang(monkeypatch, calls)
    queue = _queue(tmp_path)

    result = _run(resume_effect.run_resume_effect(
        task_id=TASK_ID, source_run_id=SOURCE_RUN, target_run_id=TARGET_RUN,
        recovery_id=RECOVERY_ID,
        policy=recovery.POLICY_WAITING_INPUT_REHANG, queue=queue,
    ))

    assert result["status"] == "waiting_input"
    assert calls == [{
        "task_id": TASK_ID, "source_run_id": SOURCE_RUN,
        "target_run_id": TARGET_RUN, "recovery_id": RECOVERY_ID,
        "policy": recovery.POLICY_WAITING_INPUT_REHANG,
    }]
    marker = _run(queue.resume_status(KEY))
    assert marker is not None and marker.state == "acked"
    assert _effect_state(queue) == ["done"]


def test_run_resume_effect_rejects_duplicate_after_ack(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
    calls: list[dict[str, Any]] = []
    _fake_rehang(monkeypatch, calls)
    queue = _queue(tmp_path)
    _run(resume_effect.run_resume_effect(
        task_id=TASK_ID, source_run_id=SOURCE_RUN, target_run_id=TARGET_RUN,
        recovery_id=RECOVERY_ID,
        policy=recovery.POLICY_WAITING_INPUT_REHANG, queue=queue,
    ))

    with pytest.raises(ApiError) as exc:
        _run(resume_effect.run_resume_effect(
            task_id=TASK_ID, source_run_id=SOURCE_RUN, target_run_id=TARGET_RUN,
            recovery_id=RECOVERY_ID,
            policy=recovery.POLICY_WAITING_INPUT_REHANG, queue=queue,
        ))
    assert exc.value.http_status == 409
    assert len(calls) == 1, "重复调用不得再次重挂"
    assert _effect_state(queue)[-1] == "dead"


def test_run_resume_effect_failure_keeps_started_and_never_replays(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
    calls: list[dict[str, Any]] = []
    _fake_rehang(monkeypatch, calls, exc=RuntimeError("graph broken"))
    queue = _queue(tmp_path)

    with pytest.raises(ApiError) as exc:
        _run(resume_effect.run_resume_effect(
            task_id=TASK_ID, source_run_id=SOURCE_RUN, target_run_id=TARGET_RUN,
            recovery_id=RECOVERY_ID,
            policy=recovery.POLICY_WAITING_INPUT_REHANG, queue=queue,
        ))
    assert exc.value.http_status == 502
    marker = _run(queue.resume_status(KEY))
    assert marker is not None
    assert marker.state == "failed"
    assert marker.graph_started_at is not None, "已开始必须留痕"

    calls_before = len(calls)
    with pytest.raises(ApiError) as again:
        _run(resume_effect.run_resume_effect(
            task_id=TASK_ID, source_run_id=SOURCE_RUN, target_run_id=TARGET_RUN,
            recovery_id=RECOVERY_ID,
            policy=recovery.POLICY_WAITING_INPUT_REHANG, queue=queue,
        ))
    assert again.value.http_status == 409
    assert len(calls) == calls_before, "graph_started 之后绝不自动重放"


# ---------------------------------------------------------------------------
# 启动 drain：before/after graph_started
# ---------------------------------------------------------------------------


def _stub_java_status(monkeypatch: pytest.MonkeyPatch,
                      status: dict[str, Any] | None) -> None:
    async def _status(_recovery_id: str) -> dict[str, Any] | None:
        return status

    monkeypatch.setattr(resume_effect, "_java_recovery_status", _status)


def test_startup_replay_before_started_is_safe(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
    calls: list[dict[str, Any]] = []
    _fake_rehang(monkeypatch, calls)
    _stub_java_status(monkeypatch, {
        "status": "dispatching", "target_run_state": "pending",
        "task_status": "waiting_input",
    })
    queue = _queue(tmp_path)
    _run(queue.claim_resume(
        KEY, task_id=TASK_ID, source_run_id=SOURCE_RUN, target_run_id=TARGET_RUN))
    _run(queue.enqueue(effects.KIND_RESUME, KEY, _payload()))

    handled = _run(queue.drain({"resume": resume_effect.handle_resume_effect}))

    assert handled == 1
    assert len(calls) == 1
    marker = _run(queue.resume_status(KEY))
    assert marker is not None and marker.state == "acked"


def test_startup_replay_after_started_marks_dead_without_rerun(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
    calls: list[dict[str, Any]] = []
    _fake_rehang(monkeypatch, calls)
    queue = _queue(tmp_path)
    _run(queue.claim_resume(
        KEY, task_id=TASK_ID, source_run_id=SOURCE_RUN, target_run_id=TARGET_RUN))
    _run(queue.mark_resume_graph_started(KEY))
    _run(queue.enqueue(effects.KIND_RESUME, KEY, _payload()))

    handled = _run(queue.drain({"resume": resume_effect.handle_resume_effect}))

    assert handled == 1
    assert calls == [], "graph_started 之后的 resume 不得自动重放"
    assert _effect_state(queue) == ["dead"]
    marker = _run(queue.resume_status(KEY))
    assert marker is not None and marker.state == "graph_started"


@pytest.mark.parametrize("java_status", [
    {"status": "failed", "target_run_state": "ended", "task_status": "waiting_input"},
    {"status": "succeeded", "target_run_state": "running", "task_status": "done"},
    None,
])
def test_startup_replay_skipped_when_java_not_dispatching(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, java_status: Any,
) -> None:
    calls: list[dict[str, Any]] = []
    _fake_rehang(monkeypatch, calls)
    _stub_java_status(monkeypatch, java_status)
    queue = _queue(tmp_path)
    _run(queue.claim_resume(
        KEY, task_id=TASK_ID, source_run_id=SOURCE_RUN, target_run_id=TARGET_RUN))
    _run(queue.enqueue(effects.KIND_RESUME, KEY, _payload()))

    handled = _run(queue.drain({"resume": resume_effect.handle_resume_effect}))

    assert handled == 1
    assert calls == [], "Java 已补偿/状态不可确认时不得重放"
    assert _effect_state(queue) == ["dead"]
    marker = _run(queue.resume_status(KEY))
    assert marker is not None and marker.state == "skipped"
    assert marker.graph_started_at is None


def test_skip_resume_is_terminal(tmp_path: Path) -> None:
    queue = _queue(tmp_path)
    _run(queue.claim_resume(
        KEY, task_id=TASK_ID, source_run_id=SOURCE_RUN, target_run_id=TARGET_RUN))
    assert _run(queue.skip_resume(KEY, "java_state:failed")) is True
    again = _run(queue.claim_resume(
        KEY, task_id=TASK_ID, source_run_id=SOURCE_RUN, target_run_id=TARGET_RUN))
    assert again.state == "skipped", "skipped 不得被 claim_resume 重置为 claimed"


# ---------------------------------------------------------------------------
# rehang 路由与 payload 约束
# ---------------------------------------------------------------------------


def test_rehang_routes_to_effect_when_enabled(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    routed: dict[str, Any] = {}

    async def _fake_run(**kwargs: Any) -> dict[str, Any]:
        routed.update(kwargs)
        return {"status": "waiting_input"}

    async def _direct_should_not_run(*args: Any, **kwargs: Any) -> dict[str, Any]:
        raise AssertionError("enabled 时必须走 Effect")

    monkeypatch.setattr(resume_effect, "enabled", lambda: True)
    monkeypatch.setattr(resume_effect, "run_resume_effect", _fake_run)
    monkeypatch.setattr(recovery, "_rehang_direct", _direct_should_not_run)

    result = _run(recovery.rehang(
        TASK_ID, SOURCE_RUN, TARGET_RUN, RECOVERY_ID,
        recovery.POLICY_WAITING_INPUT_REHANG,
    ))
    assert result["status"] == "waiting_input"
    assert routed["recovery_id"] == RECOVERY_ID
    assert routed["target_run_id"] == TARGET_RUN


def test_rehang_direct_when_disabled(monkeypatch: pytest.MonkeyPatch) -> None:
    called: list[str] = []

    async def _direct(*args: Any, **kwargs: Any) -> dict[str, Any]:
        called.append("direct")
        return {"status": "waiting_input"}

    monkeypatch.setattr(resume_effect, "enabled", lambda: False)
    monkeypatch.setattr(recovery, "_rehang_direct", _direct)

    _run(recovery.rehang(
        TASK_ID, SOURCE_RUN, TARGET_RUN, RECOVERY_ID,
        recovery.POLICY_WAITING_INPUT_REHANG,
    ))
    assert called == ["direct"]


def test_build_payload_is_frozen_and_short() -> None:
    payload = _payload()
    assert set(payload) == {"task_id", "source_run_id", "target_run_id", "resume_token"}
    assert payload["resume_token"] == RECOVERY_ID
    assert resume_effect.resume_key(RECOVERY_ID) == KEY

    with pytest.raises(ApiError):
        resume_effect.build_payload(task_id=0, source_run_id=SOURCE_RUN,
                                    target_run_id=TARGET_RUN, recovery_id=RECOVERY_ID)
    with pytest.raises(ApiError):
        resume_effect.resume_key("x" * 65)


def test_run_resume_effect_rejects_wrong_policy(tmp_path: Path) -> None:
    queue = _queue(tmp_path)
    with pytest.raises(ApiError) as exc:
        _run(resume_effect.run_resume_effect(
            task_id=TASK_ID, source_run_id=SOURCE_RUN, target_run_id=TARGET_RUN,
            recovery_id=RECOVERY_ID, policy="effect_resume", queue=queue,
        ))
    assert exc.value.http_status == 400
    assert not queue.path.exists(), "非法策略不得创建/写入 Effect 库"