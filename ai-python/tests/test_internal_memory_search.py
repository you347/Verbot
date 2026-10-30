"""本文件用途
------------
T38（P3 补口）Python 内部语义检索端点单测：

- ``POST /api/v1/memories/search`` 必须带 ``X-Internal-Key``；
- ``scope=global`` 委托 ``search_global_memories``，``scope=agent`` 委托
  ``search_agent_memories``，换范围不改路由层结构；
- 空查询 / top_k 越界 / agent 范围缺 agent_id 一律 400；
- Chroma 不可用时按 500 上报，**绝不降级为关键词匹配**。

约定：全程 mock 记忆层的检索函数，不发真实嵌入请求、不读 Chroma。

运行方式
--------
    & 'C:\\Users\\Lenovo\\.conda\\envs\\verbot\\python.exe' -m pytest tests/test_internal_memory_search.py -v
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
from app.schemas.common import ApiError, ErrorCode  # noqa: E402

PATH = "/api/v1/memories/search"
KEY = "unit-internal-key"
HEADERS = {"X-Internal-Key": KEY}


@pytest.fixture
def client(monkeypatch: pytest.MonkeyPatch):
    monkeypatch.setattr(settings, "internal_key", SecretStr(KEY))
    with TestClient(app) as test_client:
        yield test_client


def _hit(memory_id: int, content: str, *, agent_id: int | None = None) -> dict:
    return {
        "chroma_id": f"chroma-{memory_id}",
        "memory_type": "agent_memory" if agent_id else "global_memory",
        "source_id": memory_id,
        "agent_id": agent_id,
        "connection_name": "",
        "distance": 0.12,
        "content": content,
        "memory": None,
    }


# ---------------------------------------------------------------------------
# 鉴权
# ---------------------------------------------------------------------------


def test_missing_internal_key_is_forbidden(client):
    response = client.post(PATH, json={"user_id": 1, "query": "偏好"})
    assert response.status_code == 403
    assert response.json()["code"] == ErrorCode.FORBIDDEN


# ---------------------------------------------------------------------------
# 范围选择
# ---------------------------------------------------------------------------


def test_global_scope_delegates_to_global_search(client, monkeypatch):
    fake = AsyncMock(return_value=[_hit(7, "用户偏好中文回答")])
    monkeypatch.setattr(memory, "search_global_memories", fake)

    response = client.post(
        PATH,
        headers=HEADERS,
        json={"user_id": 3, "scope": "global", "query": "喜欢什么语言", "top_k": 4},
    )

    assert response.status_code == 200
    body = response.json()
    assert body["code"] == ErrorCode.SUCCESS
    assert body["data"]["items"] == [
        {
            "memory_id": 7,
            "memory_type": "global_memory",
            "agent_id": None,
            "content": "用户偏好中文回答",
            "distance": 0.12,
        }
    ]
    fake.assert_awaited_once_with(user_id=3, query="喜欢什么语言", top_k=4)


def test_agent_scope_delegates_to_agent_search(client, monkeypatch):
    fake = AsyncMock(return_value=[_hit(9, "该 Agent 擅长整理文件", agent_id=2)])
    monkeypatch.setattr(memory, "search_agent_memories", fake)

    response = client.post(
        PATH,
        headers=HEADERS,
        json={"user_id": 3, "scope": "agent", "agent_id": 2, "query": "文件整理", "top_k": 3},
    )

    assert response.status_code == 200
    items = response.json()["data"]["items"]
    assert items[0]["memory_id"] == 9
    assert items[0]["agent_id"] == 2
    assert items[0]["memory_type"] == "agent_memory"
    fake.assert_awaited_once_with(user_id=3, agent_id=2, query="文件整理", top_k=3)


# ---------------------------------------------------------------------------
# 参数校验
# ---------------------------------------------------------------------------


def test_agent_scope_without_agent_id_is_400(client):
    response = client.post(
        PATH,
        headers=HEADERS,
        json={"user_id": 3, "scope": "agent", "query": "x"},
    )
    assert response.status_code == 400
    assert response.json()["code"] == ErrorCode.PARAM_INVALID


def test_blank_query_is_400(client):
    response = client.post(PATH, headers=HEADERS, json={"user_id": 3, "query": "   "})
    assert response.status_code == 400
    assert response.json()["code"] == ErrorCode.PARAM_INVALID


@pytest.mark.parametrize("top_k", [0, -1, 21])
def test_top_k_out_of_range_is_400(client, top_k):
    response = client.post(
        PATH, headers=HEADERS, json={"user_id": 3, "query": "x", "top_k": top_k}
    )
    assert response.status_code == 400
    assert response.json()["code"] == ErrorCode.PARAM_INVALID


# ---------------------------------------------------------------------------
# 上游不可用：显式失败，不降级
# ---------------------------------------------------------------------------


def test_chroma_unavailable_returns_500_not_keyword_fallback(client, monkeypatch):
    fake = AsyncMock(
        side_effect=ApiError(ErrorCode.INTERNAL_ERROR, "语义检索不可用（Chroma）：X", http_status=500)
    )
    monkeypatch.setattr(memory, "search_global_memories", fake)

    response = client.post(PATH, headers=HEADERS, json={"user_id": 3, "query": "x"})

    assert response.status_code == 500
    assert response.json()["code"] == ErrorCode.INTERNAL_ERROR
    assert "Chroma" in response.json()["message"]
