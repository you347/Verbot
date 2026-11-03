"""本文件用途
------------
P3 / W3-C Python 内部共享长期记忆**重建索引**端点单测：

- ``POST /api/v1/memories/reindex`` 必须带 ``X-Internal-Key``；
- 成功时按契约返回 ``indexed`` / ``skipped`` / ``collection_name`` / ``degraded``，
  且 ``degraded`` 恒为 ``false``（全文重建通道不降级）；
- 空 items / 超过 100 条 / 非法项一律 400，不静默截断；
- 上游（Chroma / 嵌入）异常按 500 上报，**不得降级为关键词**、**不得伪造 indexed**。

约定：全程 mock ``app.core.memory.reindex_global_memories``，不连真实
ChromaDB / MySQL，也不发真实嵌入请求。幂等语义（一存一新、重复调用）由
``tests/test_memory_vector_index.py`` 针对核心函数验证。

运行方式
--------
    & 'C:\\Users\\Lenovo\\.conda\\envs\\verbot\\python.exe' -m pytest tests/test_internal_memory_reindex.py -v
"""

from __future__ import annotations

import sys
from pathlib import Path
from unittest.mock import AsyncMock

import pytest
from fastapi.testclient import TestClient
from pydantic import SecretStr

AI_PYTHON_DIR = Path(__file__).resolve().parents[1]
if str(AI_PYTHON_DIR) not in sys.path:
    sys.path.insert(0, str(AI_PYTHON_DIR))

from app.core import memory  # noqa: E402
from app.core.config import settings  # noqa: E402
from app.main import app  # noqa: E402
from app.schemas.common import ErrorCode  # noqa: E402
from app.schemas.internal import MEMORY_REINDEX_MAX_ITEMS  # noqa: E402

PATH = "/api/v1/memories/reindex"
KEY = "unit-internal-key"
HEADERS = {"X-Internal-Key": KEY}


@pytest.fixture
def client(monkeypatch: pytest.MonkeyPatch):
    monkeypatch.setattr(settings, "internal_key", SecretStr(KEY))
    with TestClient(app) as test_client:
        yield test_client


def _item(memory_id: int, content: str = "用户偏好中文回答", **extra) -> dict:
    return {"memory_id": memory_id, "content": content, **extra}


def _body(items: list[dict], user_id: int = 1) -> dict:
    return {"user_id": user_id, "items": items}


# ---------------------------------------------------------------------------
# 鉴权
# ---------------------------------------------------------------------------


def test_missing_internal_key_is_forbidden(client):
    response = client.post(PATH, json=_body([_item(7)]))

    assert response.status_code == 403
    assert response.json()["code"] == ErrorCode.FORBIDDEN


# ---------------------------------------------------------------------------
# 成功：委托核心函数并原样返回计数
# ---------------------------------------------------------------------------


def test_reindex_returns_counts(client, monkeypatch):
    fake = AsyncMock(
        return_value={
            "indexed": 2,
            "skipped": 1,
            "collection_name": "user_3_global",
            "degraded": False,
        }
    )
    monkeypatch.setattr(memory, "reindex_global_memories", fake)

    response = client.post(
        PATH,
        headers=HEADERS,
        json=_body(
            [
                _item(7, "  用户偏好中文回答  ", category="preference"),
                _item(8, "用户住在东京"),
            ],
            user_id=3,
        ),
    )

    assert response.status_code == 200
    body = response.json()
    assert body["code"] == ErrorCode.SUCCESS
    assert body["data"] == {
        "indexed": 2,
        "skipped": 1,
        "collection_name": "user_3_global",
        "degraded": False,
    }

    fake.assert_awaited_once()
    args, kwargs = fake.await_args
    assert args == (3,)
    assert kwargs["items"] == [
        {"memory_id": 7, "content": "用户偏好中文回答", "category": "preference"},
        {"memory_id": 8, "content": "用户住在东京", "category": None},
    ]


def test_reindex_never_reports_degraded(client, monkeypatch):
    monkeypatch.setattr(
        memory,
        "reindex_global_memories",
        AsyncMock(
            return_value={
                "indexed": 0,
                "skipped": 1,
                "collection_name": "user_1_global",
                "degraded": False,
            }
        ),
    )

    response = client.post(PATH, headers=HEADERS, json=_body([_item(7)]))

    assert response.status_code == 200
    assert response.json()["data"]["degraded"] is False
    assert response.json()["data"]["indexed"] == 0


# ---------------------------------------------------------------------------
# 参数校验：一律 400
# ---------------------------------------------------------------------------


def test_empty_items_is_rejected(client, monkeypatch):
    fake = AsyncMock()
    monkeypatch.setattr(memory, "reindex_global_memories", fake)

    response = client.post(PATH, headers=HEADERS, json=_body([]))

    assert response.status_code == 400
    assert response.json()["code"] == ErrorCode.PARAM_INVALID
    assert fake.await_count == 0


def test_too_many_items_is_rejected(client, monkeypatch):
    fake = AsyncMock()
    monkeypatch.setattr(memory, "reindex_global_memories", fake)

    items = [_item(index) for index in range(1, MEMORY_REINDEX_MAX_ITEMS + 2)]
    response = client.post(PATH, headers=HEADERS, json=_body(items))

    assert response.status_code == 400
    assert response.json()["code"] == ErrorCode.PARAM_INVALID
    assert fake.await_count == 0


def test_max_items_is_accepted(client, monkeypatch):
    fake = AsyncMock(
        return_value={
            "indexed": MEMORY_REINDEX_MAX_ITEMS,
            "skipped": 0,
            "collection_name": "user_1_global",
            "degraded": False,
        }
    )
    monkeypatch.setattr(memory, "reindex_global_memories", fake)

    items = [_item(index) for index in range(1, MEMORY_REINDEX_MAX_ITEMS + 1)]
    response = client.post(PATH, headers=HEADERS, json=_body(items))

    assert response.status_code == 200
    assert len(fake.await_args.kwargs["items"]) == MEMORY_REINDEX_MAX_ITEMS


@pytest.mark.parametrize(
    "item",
    [
        {"memory_id": 0, "content": "id 非法"},
        {"memory_id": -1, "content": "id 非法"},
        {"memory_id": 7, "content": ""},
        {"memory_id": 7, "content": "   "},
        {"memory_id": 7},
    ],
)
def test_illegal_item_is_rejected(client, monkeypatch, item):
    fake = AsyncMock()
    monkeypatch.setattr(memory, "reindex_global_memories", fake)

    response = client.post(PATH, headers=HEADERS, json=_body([item]))

    assert response.status_code == 400
    assert response.json()["code"] == ErrorCode.PARAM_INVALID
    assert fake.await_count == 0


def test_missing_body_field_is_rejected(client):
    response = client.post(PATH, headers=HEADERS, json={"user_id": 1})

    assert response.status_code == 400
    assert response.json()["code"] == ErrorCode.PARAM_INVALID


# ---------------------------------------------------------------------------
# 上游异常：500 上报，不降级、不伪造 indexed
# ---------------------------------------------------------------------------


def test_upstream_failure_is_reported(client, monkeypatch):
    monkeypatch.setattr(
        memory,
        "reindex_global_memories",
        AsyncMock(side_effect=RuntimeError("chroma down")),
    )

    response = client.post(PATH, headers=HEADERS, json=_body([_item(7)]))

    assert response.status_code == 500
    body = response.json()
    assert body["code"] == ErrorCode.INTERNAL_ERROR
    assert "Chroma" in body["message"]
    assert body.get("data") is None