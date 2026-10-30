"""嵌入入口单测：批量切分、维度校验、开关与入参校验。

为什么这些值得单独锁住：

1. **静默钳制**：``qwen3.7-text-embedding-flash`` 请求 ``dimensions=2048/1536`` 时会
   返回 1024 且**不报错**（2026-10-24 实测）。这种"不报错的错"只能靠断言挡住，
   否则错误维度的向量会被写进索引，等检索变差才被发现。
2. **批量切分**：切错了不是功能错，是账单翻倍——而且不会有任何报错。
"""

from __future__ import annotations

import pytest

from app.core.config import settings
from app.schemas.common import ApiError, ErrorCode
from app.services import embedding


class _StubResponse:
    def __init__(self, vectors: list[list[float]]) -> None:
        self.data = [type("_Item", (), {"embedding": vector})() for vector in vectors]


class _StubEmbeddings:
    """替代 ``client.embeddings``，记录每次调用的批量大小。"""

    def __init__(self, dim: int, calls: list[int]) -> None:
        self._dim = dim
        self._calls = calls

    def create(self, *, model: str, input: list[str], dimensions: int) -> _StubResponse:
        self._calls.append(len(input))
        return _StubResponse([[0.01] * self._dim for _ in input])


class _StubClient:
    def __init__(self, dim: int, calls: list[int]) -> None:
        self.embeddings = _StubEmbeddings(dim, calls)


@pytest.fixture()
def enabled(monkeypatch):
    monkeypatch.setattr(settings, "bailian_embedding_enabled", True)
    monkeypatch.setattr(settings, "bailian_embedding_dim", 1024)
    monkeypatch.setattr(settings, "bailian_embedding_batch", 25)
    monkeypatch.setattr(settings, "bailian_embedding_model", "stub-embedding")
    return settings


def _use_stub(monkeypatch, dim: int) -> list[int]:
    calls: list[int] = []
    monkeypatch.setattr(embedding, "get_embedding_client", lambda: _StubClient(dim, calls))
    return calls


def test_embed_texts_splits_by_batch(enabled, monkeypatch):
    calls = _use_stub(monkeypatch, 1024)
    vectors = embedding.embed_texts([f"记忆{i}" for i in range(60)])
    assert calls == [25, 25, 10]
    assert len(vectors) == 60
    assert all(len(vector) == 1024 for vector in vectors)


def test_embed_texts_rejects_dimension_drift(enabled, monkeypatch):
    # 模型给了 1024，但配置期望 2048：必须报错，不能把 1024 维向量塞进索引
    monkeypatch.setattr(settings, "bailian_embedding_dim", 2048)
    _use_stub(monkeypatch, 1024)
    with pytest.raises(ApiError) as excinfo:
        embedding.embed_texts(["一条记忆"])
    assert excinfo.value.code == ErrorCode.INTERNAL_ERROR
    assert "维度" in str(excinfo.value.message)


def test_embed_texts_requires_enabled(monkeypatch):
    monkeypatch.setattr(settings, "bailian_embedding_enabled", False)
    calls = _use_stub(monkeypatch, 1024)
    with pytest.raises(ApiError) as excinfo:
        embedding.embed_texts(["一条记忆"])
    assert excinfo.value.code == ErrorCode.INTERNAL_ERROR
    assert calls == []


def test_embed_texts_rejects_blank_text(enabled, monkeypatch):
    _use_stub(monkeypatch, 1024)
    with pytest.raises(ApiError) as excinfo:
        embedding.embed_texts(["正常", "   "])
    assert excinfo.value.code == ErrorCode.PARAM_INVALID


def test_embed_texts_empty_input_returns_empty(enabled):
    assert embedding.embed_texts([]) == []


def test_embed_one_reuses_batch_path(enabled, monkeypatch):
    calls = _use_stub(monkeypatch, 1024)
    vector = embedding.embed_one("单条")
    assert calls == [1]
    assert len(vector) == 1024


def test_embedding_config_snapshot_hides_key(enabled, monkeypatch):
    _use_stub(monkeypatch, 1024)
    snapshot = embedding.embedding_config_snapshot()
    assert snapshot == {"enabled": True, "model": "stub-embedding", "dim": 1024, "batch": 25}
    assert "key" not in str(snapshot).lower()