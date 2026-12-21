"""Chroma 多进程并发治理单测：跨进程锁 + 瞬态错误重试 + 客户端重建。

背景：Chroma PersistentClient 不能多进程同时打开同一持久化目录；烟测曾在服务进程
持有客户端时由外部进程写入，服务端检索偶发 ``InternalError``。vector_store 现在用
``chroma_guard``（进程内 RLock + FileLock）+ 有限重试/客户端重建兜底。
"""

from __future__ import annotations

import threading
import time
from pathlib import Path

import pytest

from app.services import vector_store


class _FlakyCollection:
    def __init__(self, failures: int) -> None:
        self.failures = failures
        self.calls = 0
        self.upserts: list[dict] = []

    def query(self, **kwargs):
        self.calls += 1
        if self.calls <= self.failures:
            raise RuntimeError("InternalError")
        return {"ids": [["id-1"]], "documents": [["doc"]], "distances": [[0.1]]}

    def upsert(self, **kwargs):
        self.calls += 1
        if self.calls <= self.failures:
            raise RuntimeError("InternalError")
        self.upserts.append(kwargs)


class _FakeClient:
    def __init__(self, collection: _FlakyCollection) -> None:
        self.collection = collection

    def get_or_create_collection(self, name: str, embedding_function=None):
        return self.collection


def test_query_similar_retries_transient_chroma_error(monkeypatch, tmp_path):
    collection = _FlakyCollection(failures=1)
    created = {"n": 0}

    def _fake_client():
        created["n"] += 1
        return _FakeClient(collection)

    monkeypatch.setattr(vector_store.settings, "chroma_persist_dir", str(tmp_path / "chroma"))
    monkeypatch.setattr(vector_store, "get_chroma_client", _fake_client)
    monkeypatch.setattr(vector_store, "_RETRY_BACKOFF_SECONDS", 0.0)

    raw = vector_store.query_similar(
        collection_name="user_1_agent_1",
        memory_types=("agent_memory",),
        query_embedding=[0.1, 0.2],
        n_results=3,
    )

    assert raw["ids"] == [["id-1"]]
    # 第一次失败后重置客户端并重建，第二次成功
    assert collection.calls == 2
    assert created["n"] == 2


def test_query_similar_gives_up_after_max_attempts(monkeypatch, tmp_path):
    collection = _FlakyCollection(failures=99)
    monkeypatch.setattr(vector_store.settings, "chroma_persist_dir", str(tmp_path / "chroma"))
    monkeypatch.setattr(vector_store, "get_chroma_client", lambda: _FakeClient(collection))
    monkeypatch.setattr(vector_store, "_RETRY_BACKOFF_SECONDS", 0.0)
    monkeypatch.setattr(vector_store, "_RETRY_ATTEMPTS", 3)

    with pytest.raises(RuntimeError):
        vector_store.query_similar(
            collection_name="user_1_agent_1",
            memory_types=("agent_memory",),
            query_embedding=[0.1, 0.2],
            n_results=3,
        )
    assert collection.calls == 3


def test_upsert_memory_uses_lock_and_retries(monkeypatch, tmp_path):
    collection = _FlakyCollection(failures=1)
    monkeypatch.setattr(vector_store.settings, "chroma_persist_dir", str(tmp_path / "chroma"))
    monkeypatch.setattr(vector_store, "get_chroma_client", lambda: _FakeClient(collection))
    monkeypatch.setattr(vector_store, "_RETRY_BACKOFF_SECONDS", 0.0)

    vector_store.upsert_memory(
        collection_name="user_1_agent_1",
        vector_id="agent_memory:1",
        document="hello",
        memory_type="agent_memory",
        embedding=[0.1, 0.2],
    )
    assert len(collection.upserts) == 1


def test_chroma_guard_serializes_cross_thread_access(monkeypatch, tmp_path):
    monkeypatch.setattr(vector_store.settings, "chroma_persist_dir", str(tmp_path / "chroma"))
    active = {"now": 0, "max": 0}
    guard = threading.Lock()

    def _worker() -> None:
        with vector_store.chroma_guard():
            with guard:
                active["now"] += 1
                active["max"] = max(active["max"], active["now"])
            time.sleep(0.03)
            with guard:
                active["now"] -= 1

    threads = [threading.Thread(target=_worker) for _ in range(4)]
    for t in threads:
        t.start()
    for t in threads:
        t.join(timeout=5)
        assert not t.is_alive()

    assert active["max"] == 1
    # 持久化目录会在首次加锁时自动创建（锁文件 release 后可能被清理）
    assert Path(tmp_path / "chroma").exists()
