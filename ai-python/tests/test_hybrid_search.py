"""LA-2 / LA-07 单测：混合检索（向量 + FTS RRF）与降级可观测。

不依赖真 MySQL / Chroma / Java：向量检索函数与 FTS 查询函数均用 fake 注入。
"""

from __future__ import annotations

import asyncio
from typing import Any

import pytest

from app.core import memory
from app.core.config import settings
from app.schemas.common import ApiError, ErrorCode


def run(coro: Any) -> Any:
    return asyncio.run(coro)


def _vector_hit(memory_id: int, distance: float, content: str = "") -> dict[str, Any]:
    return {
        "chroma_id": f"agent_memory:{memory_id}",
        "memory_type": "agent_memory",
        "source_id": memory_id,
        "agent_id": 3,
        "collection_name": "user_7_agent_3",
        "distance": distance,
        "content": content or f"向量正文 {memory_id}",
        "memory": {
            "id": memory_id,
            "content": content or f"向量正文 {memory_id}",
            "version": 1,
            "utility_score": 0.5,
        },
    }


def _fts_hit(memory_id: int, score: float, memory_type: str = "agent_memory") -> dict[str, Any]:
    return {
        "chroma_id": None,
        "memory_type": memory_type,
        "source_id": memory_id,
        "agent_id": 3 if memory_type == "agent_memory" else None,
        "collection_name": "",
        "distance": None,
        "content": f"词面正文 {memory_id}",
        "memory": {"id": memory_id, "content": f"词面正文 {memory_id}"}
        if memory_type == "agent_memory"
        else None,
        "fts_score": score,
        "retrieval": "fts",
    }


def _enable_hybrid(monkeypatch: pytest.MonkeyPatch, mode: str = "enforce") -> None:
    monkeypatch.setattr(settings, "memory_fts_enabled", True)
    monkeypatch.setattr(settings, "memory_hybrid_mode", mode)


@pytest.fixture(autouse=True)
def _reset_diagnostic() -> Any:
    memory._LAST_HYBRID_DIAGNOSTIC.clear()
    yield
    memory._LAST_HYBRID_DIAGNOSTIC.clear()


def test_flag_off_returns_vector_only_and_skips_fts(monkeypatch: pytest.MonkeyPatch) -> None:
    calls: list[tuple[str, Any]] = []

    async def _vector(*args: Any, **kwargs: Any):
        calls.append(("vector", kwargs))
        return [_vector_hit(1, 0.1)]

    async def _fts(*args: Any, **kwargs: Any):
        calls.append(("fts", kwargs))
        raise AssertionError("memory_fts_enabled=false 不得调用 FTS")

    monkeypatch.setattr(settings, "memory_fts_enabled", False)
    monkeypatch.setattr(memory, "search_agent_memories", _vector)
    monkeypatch.setattr(memory, "_search_agent_memories_fts", _fts)

    hits = run(memory.search_agent_memories_hybrid(7, 3, "查询", top_k=5))

    assert [h["source_id"] for h in hits] == [1]
    assert [name for name, _ in calls] == ["vector"]


def test_shadow_computes_hybrid_but_injects_vector_baseline(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _enable_hybrid(monkeypatch, "shadow")

    async def _vector(*args: Any, **kwargs: Any):
        return [_vector_hit(1, 0.1), _vector_hit(2, 0.2)]

    async def _fts(*args: Any, **kwargs: Any):
        return [_fts_hit(2, 5.0), _fts_hit(3, 1.0)]

    monkeypatch.setattr(memory, "search_agent_memories", _vector)
    monkeypatch.setattr(memory, "_search_agent_memories_fts", _fts)
    monkeypatch.setattr(memory, "_attach_agent_utility_scores", _noop_attach)

    hits = run(memory.search_agent_memories_hybrid(7, 3, "查询", top_k=5))
    diagnostic = memory.get_last_hybrid_diagnostic()

    # 注入必须仍是向量基线（顺序 1,2），不包含仅 FTS 命中的 3
    assert [h["source_id"] for h in hits] == [1, 2]
    assert diagnostic["mode"] == "shadow"
    assert diagnostic["injected"] == "vector_baseline"
    assert diagnostic["degraded"] is None
    assert diagnostic["vector_count"] == 2
    assert diagnostic["fts_count"] == 2


async def _noop_attach(user_id: int, agent_id: int, hits: list[dict[str, Any]]) -> None:
    return None


def test_enforce_fuses_rrf_and_includes_fused_ordering(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _enable_hybrid(monkeypatch, "enforce")

    async def _vector(*args: Any, **kwargs: Any):
        # 向量排序：1 第1，2 第2
        return [_vector_hit(1, 0.1), _vector_hit(2, 0.2)]

    async def _fts(*args: Any, **kwargs: Any):
        # 词面排序：2 第1，3 第2（2 两路均命中 → RRF 第一）
        return [_fts_hit(2, 9.0), _fts_hit(3, 4.0)]

    monkeypatch.setattr(memory, "search_agent_memories", _vector)
    monkeypatch.setattr(memory, "_search_agent_memories_fts", _fts)
    monkeypatch.setattr(memory, "_attach_agent_utility_scores", _noop_attach)

    hits = run(memory.search_agent_memories_hybrid(7, 3, "查询", top_k=5))
    diagnostic = memory.get_last_hybrid_diagnostic()

    assert [h["source_id"] for h in hits][0] == 2
    assert {h["source_id"] for h in hits} == {1, 2, 3}
    assert all(h["retrieval"] == "hybrid" for h in hits)
    assert hits[0]["rrf_score"] == pytest.approx(1.0 / 62 + 0.8 / 61)
    assert diagnostic["mode"] == "enforce"
    assert diagnostic["degraded"] is None


def test_fts_failure_degrades_to_vector_with_enum(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _enable_hybrid(monkeypatch, "enforce")

    async def _vector(*args: Any, **kwargs: Any):
        return [_vector_hit(1, 0.1)]

    async def _fts(*args: Any, **kwargs: Any):
        raise RuntimeError("FULLTEXT index missing")

    monkeypatch.setattr(memory, "search_agent_memories", _vector)
    monkeypatch.setattr(memory, "_search_agent_memories_fts", _fts)
    monkeypatch.setattr(memory, "_attach_agent_utility_scores", _noop_attach)

    hits = run(memory.search_agent_memories_hybrid(7, 3, "查询", top_k=5))
    diagnostic = memory.get_last_hybrid_diagnostic()

    assert [h["source_id"] for h in hits] == [1]
    assert diagnostic["degraded"] == "fts_unavailable"
    assert diagnostic["vector_count"] == 1
    assert diagnostic["fts_count"] == 0


def test_vector_failure_degrades_to_fts_with_enum(monkeypatch: pytest.MonkeyPatch) -> None:
    _enable_hybrid(monkeypatch, "enforce")

    async def _vector(*args: Any, **kwargs: Any):
        raise ApiError(ErrorCode.INTERNAL_ERROR, "chroma down", http_status=500)

    async def _fts(*args: Any, **kwargs: Any):
        return [_fts_hit(5, 2.0)]

    monkeypatch.setattr(memory, "search_agent_memories", _vector)
    monkeypatch.setattr(memory, "_search_agent_memories_fts", _fts)
    monkeypatch.setattr(memory, "_attach_agent_utility_scores", _noop_attach)

    hits = run(memory.search_agent_memories_hybrid(7, 3, "查询", top_k=5))
    diagnostic = memory.get_last_hybrid_diagnostic()

    assert [h["source_id"] for h in hits] == [5]
    assert diagnostic["degraded"] == "vector_unavailable"
    assert diagnostic["vector_count"] == 0
    assert diagnostic["fts_count"] == 1


def test_both_paths_fail_raises_not_silent_empty(monkeypatch: pytest.MonkeyPatch) -> None:
    _enable_hybrid(monkeypatch, "enforce")

    async def _vector(*args: Any, **kwargs: Any):
        raise ApiError(ErrorCode.INTERNAL_ERROR, "chroma down", http_status=500)

    async def _fts(*args: Any, **kwargs: Any):
        raise RuntimeError("mysql down")

    monkeypatch.setattr(memory, "search_agent_memories", _vector)
    monkeypatch.setattr(memory, "_search_agent_memories_fts", _fts)

    with pytest.raises(ApiError) as exc:
        run(memory.search_agent_memories_hybrid(7, 3, "查询", top_k=5))
    assert exc.value.code == ErrorCode.INTERNAL_ERROR


def test_global_hybrid_shadow_and_degrade(monkeypatch: pytest.MonkeyPatch) -> None:
    _enable_hybrid(monkeypatch, "shadow")

    async def _vector(*args: Any, **kwargs: Any):
        return [
            {
                "chroma_id": "global_memory:1",
                "memory_type": "global_memory",
                "source_id": 1,
                "agent_id": None,
                "collection_name": "user_7_global",
                "distance": 0.1,
                "content": "共享正文 1",
                "memory": None,
            }
        ]

    async def _fts(*args: Any, **kwargs: Any):
        return [_fts_hit(2, 3.0, "global_memory")]

    monkeypatch.setattr(memory, "search_global_memories", _vector)
    monkeypatch.setattr(memory, "_search_global_memories_fts", _fts)

    hits = run(memory.search_global_memories_hybrid(7, "查询", top_k=5))
    diagnostic = memory.get_last_hybrid_diagnostic()
    assert [h["source_id"] for h in hits] == [1]
    assert diagnostic["scope"] == "global"
    assert diagnostic["mode"] == "shadow"

    _enable_hybrid(monkeypatch, "enforce")

    async def _fts_fail(*args: Any, **kwargs: Any):
        raise RuntimeError("fts down")

    monkeypatch.setattr(memory, "_search_global_memories_fts", _fts_fail)
    hits_enforce = run(memory.search_global_memories_hybrid(7, "查询", top_k=5))
    diagnostic = memory.get_last_hybrid_diagnostic()
    assert [h["source_id"] for h in hits_enforce] == [1]
    assert diagnostic["degraded"] == "fts_unavailable"


# ---------------------------------------------------------------------------
# LA-13 可选图谱：第 3 路（默认 off / 开启参与 RRF / 失败降级）
# ---------------------------------------------------------------------------


def _relation_hit(memory_id: int, score: float = 0.9, memory_type: str = "agent_memory") -> dict[str, Any]:
    return {
        "chroma_id": None,
        "memory_type": memory_type,
        "source_id": memory_id,
        "agent_id": 3 if memory_type == "agent_memory" else None,
        "collection_name": "",
        "distance": None,
        "content": f"关系正文 {memory_id}",
        "memory": {"id": memory_id, "content": f"关系正文 {memory_id}", "version": 1}
        if memory_type == "agent_memory"
        else None,
        "retrieval": "relations",
        "relation_score": score,
    }


def test_relations_route_off_by_default_zero_calls(monkeypatch: pytest.MonkeyPatch) -> None:
    _enable_hybrid(monkeypatch, "enforce")
    monkeypatch.setattr(settings, "memory_relations_enabled", False)

    async def _vector(*args: Any, **kwargs: Any):
        return [_vector_hit(1, 0.1)]

    async def _fts(*args: Any, **kwargs: Any):
        return [_fts_hit(2, 2.0)]

    async def _expand(**kwargs: Any):
        raise AssertionError("memory_relations_enabled=false 不得调用关系扩展")

    monkeypatch.setattr(memory, "search_agent_memories", _vector)
    monkeypatch.setattr(memory, "_search_agent_memories_fts", _fts)
    monkeypatch.setattr(memory, "_attach_agent_utility_scores", _noop_attach)
    monkeypatch.setattr(memory, "_expand_relation_hits", _expand)

    hits = run(memory.search_agent_memories_hybrid(7, 3, "查询", top_k=5))
    diagnostic = memory.get_last_hybrid_diagnostic()

    assert {h["source_id"] for h in hits} == {1, 2}
    assert diagnostic["relations_count"] == 0
    assert diagnostic["relation_degraded"] is None


def test_relations_route_enabled_fuses_as_third_rrf_path(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _enable_hybrid(monkeypatch, "enforce")
    monkeypatch.setattr(settings, "memory_relations_enabled", True)
    monkeypatch.setattr(settings, "memory_relations_route_weight", 0.5)
    calls: list[dict[str, Any]] = []

    async def _vector(*args: Any, **kwargs: Any):
        return [_vector_hit(1, 0.1)]

    async def _fts(*args: Any, **kwargs: Any):
        return [_fts_hit(2, 5.0)]

    async def _expand(**kwargs: Any):
        calls.append(kwargs)
        return [_relation_hit(4, 0.9)]

    monkeypatch.setattr(memory, "search_agent_memories", _vector)
    monkeypatch.setattr(memory, "_search_agent_memories_fts", _fts)
    monkeypatch.setattr(memory, "_attach_agent_utility_scores", _noop_attach)
    monkeypatch.setattr(memory, "_expand_relation_hits", _expand)

    hits = run(memory.search_agent_memories_hybrid(7, 3, "查询", top_k=5))
    diagnostic = memory.get_last_hybrid_diagnostic()

    assert len(calls) == 1
    assert calls[0]["scope"] == "agent"
    assert calls[0]["agent_id"] == 3
    assert sorted(h["source_id"] for h in hits) == [1, 2, 4]
    by_id = {h["source_id"]: h for h in hits}
    assert by_id[4]["sources"] == ["relations"]
    assert by_id[4]["retrieval"] == "hybrid"
    # 第 3 路权重 0.5：rank=1 → 0.5/(60+1)
    assert by_id[4]["rrf_score"] == pytest.approx(0.5 / 61)
    assert diagnostic["relations_count"] == 1
    assert diagnostic["relation_degraded"] is None


def test_relations_route_failure_degrades_without_breaking_two_paths(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _enable_hybrid(monkeypatch, "enforce")
    monkeypatch.setattr(settings, "memory_relations_enabled", True)

    async def _vector(*args: Any, **kwargs: Any):
        return [_vector_hit(1, 0.1)]

    async def _fts(*args: Any, **kwargs: Any):
        return [_fts_hit(2, 5.0)]

    async def _expand(**kwargs: Any):
        raise RuntimeError("relations table missing")

    monkeypatch.setattr(memory, "search_agent_memories", _vector)
    monkeypatch.setattr(memory, "_search_agent_memories_fts", _fts)
    monkeypatch.setattr(memory, "_attach_agent_utility_scores", _noop_attach)
    monkeypatch.setattr(memory, "_expand_relation_hits", _expand)

    hits = run(memory.search_agent_memories_hybrid(7, 3, "查询", top_k=5))
    diagnostic = memory.get_last_hybrid_diagnostic()

    assert {h["source_id"] for h in hits} == {1, 2}
    assert diagnostic["degraded"] is None
    assert diagnostic["relations_count"] == 0
    assert diagnostic["relation_degraded"] == "relations_unavailable"


def test_global_relations_route_receives_agent_id(monkeypatch: pytest.MonkeyPatch) -> None:
    _enable_hybrid(monkeypatch, "enforce")
    monkeypatch.setattr(settings, "memory_relations_enabled", True)
    calls: list[dict[str, Any]] = []

    async def _vector(*args: Any, **kwargs: Any):
        return [
            {
                "chroma_id": "global_memory:1",
                "memory_type": "global_memory",
                "source_id": 1,
                "agent_id": None,
                "collection_name": "user_7_global",
                "distance": 0.1,
                "content": "共享正文 1",
                "memory": None,
            }
        ]

    async def _fts(*args: Any, **kwargs: Any):
        return [_fts_hit(2, 3.0, "global_memory")]

    async def _expand(**kwargs: Any):
        calls.append(kwargs)
        return [_relation_hit(6, 0.9, "global_memory")]

    monkeypatch.setattr(memory, "search_global_memories", _vector)
    monkeypatch.setattr(memory, "_search_global_memories_fts", _fts)
    monkeypatch.setattr(memory, "_expand_relation_hits", _expand)

    hits = run(memory.search_global_memories_hybrid(7, "查询", top_k=5, agent_id=3))
    diagnostic = memory.get_last_hybrid_diagnostic()

    assert len(calls) == 1
    assert calls[0]["scope"] == "global"
    assert calls[0]["agent_id"] == 3
    assert {h["source_id"] for h in hits} == {1, 2, 6}
    assert diagnostic["scope"] == "global"
    assert diagnostic["relations_count"] == 1


def test_expand_relation_hits_builds_agent_and_global_hits(monkeypatch: pytest.MonkeyPatch) -> None:
    class _FakeJava:
        def __init__(self) -> None:
            self.calls: list[dict[str, Any]] = []

        async def expand_memory_relations(self, payload: dict[str, Any]) -> dict[str, Any]:
            self.calls.append(payload)
            return {
                "code": 200,
                "data": {
                    "candidates": [
                        {"memory_type": "agent_memory", "memory_id": 21, "score": 1.2},
                        {"memory_type": "agent_memory", "memory_id": 11, "score": 0.9},
                    ],
                    "disabled": False,
                },
            }

    fake = _FakeJava()
    monkeypatch.setattr("app.services.java_callback.get_java_callback_client", lambda: fake)

    async def _fetch(sql: str, params: dict[str, Any]):
        assert "FROM agent_memories" in sql
        return [
            {
                "id": 21,
                "user_id": 7,
                "agent_id": 3,
                "content": "关系正文 21",
                "vector_id": None,
                "acl": None,
            }
        ]

    monkeypatch.setattr(memory, "_afetch_all", _fetch)
    hits = run(
        memory._expand_relation_hits(
            user_id=7,
            agent_id=3,
            scope="agent",
            seed_hits=[_vector_hit(11, 0.1)],
            top_k=5,
        )
    )
    assert [h["source_id"] for h in hits] == [21]
    assert hits[0]["retrieval"] == "relations"
    assert hits[0]["relation_score"] == 1.2
    assert fake.calls[0]["seeds"] == [{"memory_type": "agent_memory", "memory_id": 11}]
    assert fake.calls[0]["memory_type_filter"] == "agent_memory"

    class _FakeGlobalJava:
        async def expand_memory_relations(self, payload: dict[str, Any]) -> dict[str, Any]:
            assert payload["memory_type_filter"] == "global_memory"
            return {
                "code": 200,
                "data": {
                    "candidates": [
                        {"memory_type": "global_memory", "memory_id": 55, "score": 0.7},
                    ],
                    "disabled": False,
                },
            }

    monkeypatch.setattr(
        "app.services.java_callback.get_java_callback_client", lambda: _FakeGlobalJava()
    )

    async def _resolve(user_id: int, ids: Any):
        return {
            55: {
                "memory_id": 55,
                "category": "preference",
                "content": "共享正文 55",
                "version": 2,
                "valid_until": None,
            }
        }

    monkeypatch.setattr(memory, "_resolve_global_memories_authority", _resolve)
    global_hits = run(
        memory._expand_relation_hits(
            user_id=7,
            agent_id=3,
            scope="global",
            seed_hits=[_fts_hit(12, 1.0, "global_memory")],
            top_k=5,
        )
    )
    assert [h["source_id"] for h in global_hits] == [55]
    assert global_hits[0]["authority"] == "java"
    assert global_hits[0]["content"] == "共享正文 55"
    assert global_hits[0]["retrieval"] == "relations"
