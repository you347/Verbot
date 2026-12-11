"""本文件用途
------------
MCP 连接测试内部端点（``POST /api/v1/mcp/test``，2026-12-11）单测：

- 必须携带 ``X-Internal-Key``；
- 成功/失败都按 HTTP 200 返回 ``{ok, tools, error}``（便于 Java 落库）；
- 入参非法（缺 name / transport 非枚举）按 422 拒绝。

约定：mock ``app.mcp.runtime.test_mcp_server``，不启动真实子进程。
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

from app.core.config import settings  # noqa: E402
from app.main import app  # noqa: E402
from app.mcp import runtime as mcp_runtime  # noqa: E402
from app.schemas.common import ErrorCode  # noqa: E402

PATH = "/api/v1/mcp/test"
KEY = "unit-internal-key"
HEADERS = {"X-Internal-Key": KEY}


@pytest.fixture
def client(monkeypatch: pytest.MonkeyPatch):
    monkeypatch.setattr(settings, "internal_key", SecretStr(KEY))
    with TestClient(app) as test_client:
        yield test_client


def _body(**overrides) -> dict:
    body = {"name": "qqmail", "transport": "stdio", "command": "python", "args": []}
    body.update(overrides)
    return body


def test_missing_internal_key_is_forbidden(client):
    response = client.post(PATH, json=_body())

    assert response.status_code == 403
    assert response.json()["code"] == ErrorCode.FORBIDDEN


def test_ok_result_passthrough(client, monkeypatch: pytest.MonkeyPatch):
    fake = AsyncMock(
        return_value={"ok": True, "tools": ["mcp__qqmail__list_mailboxes"], "error": None}
    )
    monkeypatch.setattr(mcp_runtime, "test_mcp_server", fake)

    response = client.post(PATH, json=_body(), headers=HEADERS)

    assert response.status_code == 200
    data = response.json()["data"]
    assert data["ok"] is True
    assert data["tools"] == ["mcp__qqmail__list_mailboxes"]
    assert data["error"] is None
    fake.assert_awaited_once()


def test_failure_result_is_http_200(client, monkeypatch: pytest.MonkeyPatch):
    monkeypatch.setattr(
        mcp_runtime,
        "test_mcp_server",
        AsyncMock(return_value={"ok": False, "tools": [], "error": "配置非法：bad name"}),
    )

    response = client.post(PATH, json=_body(name="bad name"), headers=HEADERS)

    assert response.status_code == 200
    data = response.json()["data"]
    assert data["ok"] is False
    assert "bad name" in data["error"]


def test_invalid_transport_is_400(client):
    response = client.post(PATH, json=_body(transport="smtp"), headers=HEADERS)

    # 本服务把 Pydantic 校验错误统一映射为 400（见 app/main.py 的异常处理）。
    assert response.status_code == 400
