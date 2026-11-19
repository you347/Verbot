"""Kwey 知识库工具（kwey_search / read / write / append / create）单测。

覆盖
----
- HTTP 契约：POST ``{base}/api/agent/tool``、``X-Kwey-Token``、body
  ``{"name": "kwey.*", "arguments": {...}}`` 与 4 个工具的入参映射；
- 结果收敛：``{code:0,data}`` → ``ToolResult.ok``；``truncated`` 透传；
- 失败面：未配置 token（不发起请求）、401/403 鉴权失败、HTTP 5xx、
  业务 code≠0；错误文本绝不包含 token；
- registry / orchestrator schema：5 个工具已登记、必填与参数类型正确。

说明
----
不连真实 Kwey：``kwey_tools._new_client`` 被替换为 ``httpx.MockTransport``；
所有断言都基于真实 ``httpx.Request`` 对象（方法/URL/头/JSON body）。
"""

from __future__ import annotations

import asyncio
import json
import sys
from pathlib import Path
from typing import Any, Optional

import httpx
import pytest
from pydantic import SecretStr

AI_PYTHON_DIR = Path(__file__).resolve().parents[1]
if str(AI_PYTHON_DIR) not in sys.path:
    sys.path.insert(0, str(AI_PYTHON_DIR))

from app.core import orchestrator as orch  # noqa: E402
from app.core.config import settings  # noqa: E402
from app.tools import kwey_tools  # noqa: E402
from app.tools.kwey_tools import (  # noqa: E402
    KWEY_TOOL_NAMES,
    kwey_append,
    kwey_create,
    kwey_read,
    kwey_search,
    kwey_write,
)
from app.tools.registry import get_tool_registry  # noqa: E402

_TOKEN = "kwey-test-token-should-never-leak"


def run(coro):
    return asyncio.run(coro)


class _Recorder:
    """记录请求并返回固定响应（真实 httpx.Request/Response，不 mock 传输语义）。"""

    def __init__(
        self,
        *,
        status_code: int = 200,
        body: Optional[dict[str, Any]] = None,
    ) -> None:
        self.requests: list[httpx.Request] = []
        self._status_code = status_code
        self._body = body if body is not None else {"code": 0, "data": {}, "message": "ok"}

    def handler(self, request: httpx.Request) -> httpx.Response:
        self.requests.append(request)
        return httpx.Response(self._status_code, json=self._body, request=request)


def _install(
    monkeypatch: pytest.MonkeyPatch,
    recorder: _Recorder,
    *,
    token: str = _TOKEN,
    base_url: str = "http://kwey.test",
) -> None:
    monkeypatch.setattr(settings, "kwey_base_url", base_url)
    monkeypatch.setattr(settings, "kwey_agent_token", SecretStr(token))
    monkeypatch.setattr(settings, "kwey_timeout_seconds", 1.0)

    def _new_client(timeout: float) -> httpx.AsyncClient:
        return httpx.AsyncClient(
            timeout=timeout,
            trust_env=False,
            transport=httpx.MockTransport(recorder.handler),
        )

    monkeypatch.setattr(kwey_tools, "_new_client", _new_client)


def _request_json(recorder: _Recorder, index: int = 0) -> dict[str, Any]:
    return json.loads(recorder.requests[index].content.decode("utf-8"))


def test_search_maps_arguments_and_envelope(monkeypatch: pytest.MonkeyPatch) -> None:
    recorder = _Recorder(body={"code": 0, "data": {"hits": [{"path": "a.md"}]}, "message": "ok"})
    _install(monkeypatch, recorder)

    result = run(
        kwey_search(
            "roadmap",
            limit=10,
            mode="hybrid",
            workspace_path="ws",
            agent_id=None,
        )
    )

    assert result.ok is True
    assert result.tool == "kwey_search"
    assert result.data == {"hits": [{"path": "a.md"}]}
    request = recorder.requests[0]
    assert request.method == "POST"
    assert str(request.url) == "http://kwey.test/api/agent/tool"
    assert request.headers["X-Kwey-Token"] == _TOKEN
    assert _request_json(recorder) == {
        "name": "kwey.search",
        "arguments": {"query": "roadmap", "limit": 10, "mode": "hybrid"},
    }


def test_read_omits_defaults_and_propagates_truncated(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    recorder = _Recorder(
        body={
            "code": 0,
            "data": {"path": "a.md", "content": "x" * 20, "truncated": True},
            "message": "ok",
        }
    )
    _install(monkeypatch, recorder)

    result = run(kwey_read("a.md", workspace_path=None, agent_id=None))

    assert result.ok is True
    assert result.truncated is True
    assert _request_json(recorder) == {
        "name": "kwey.read",
        "arguments": {"path": "a.md"},
    }


def test_read_maps_offset_and_max_chars(monkeypatch: pytest.MonkeyPatch) -> None:
    recorder = _Recorder()
    _install(monkeypatch, recorder)

    run(kwey_read("a.md", offset=8000, max_chars=4000))

    assert _request_json(recorder)["arguments"] == {
        "path": "a.md",
        "offset": 8000,
        "max_chars": 4000,
    }


def test_write_maps_frontmatter_and_optimistic_lock(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    recorder = _Recorder(body={"code": 0, "data": {"path": "a.md"}, "message": "ok"})
    _install(monkeypatch, recorder)

    result = run(
        kwey_write(
            "a.md",
            "new body",
            frontmatter={"tags": ["x"]},
            base_mtime=1700000000.5,
        )
    )

    assert result.ok is True
    assert _request_json(recorder) == {
        "name": "kwey.write",
        "arguments": {
            "path": "a.md",
            "content": "new body",
            "frontmatter": {"tags": ["x"]},
            "base_mtime": 1700000000.5,
        },
    }


def test_create_maps_path_content_and_frontmatter(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    recorder = _Recorder(body={"code": 0, "data": {"path": "new.md"}, "message": "ok"})
    _install(monkeypatch, recorder)

    result = run(kwey_create("new.md", "# New", frontmatter={"tags": ["kwey"]}))

    assert result.ok is True
    assert _request_json(recorder) == {
        "name": "kwey.create",
        "arguments": {
            "path": "new.md",
            "content": "# New",
            "frontmatter": {"tags": ["kwey"]},
        },
    }


def test_create_omits_empty_content_for_kwey_default(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    recorder = _Recorder(body={"code": 0, "data": {"path": "new.md"}, "message": "ok"})
    _install(monkeypatch, recorder)

    run(kwey_create("new.md"))

    assert _request_json(recorder)["arguments"] == {"path": "new.md"}


def test_append_maps_path_and_text(monkeypatch: pytest.MonkeyPatch) -> None:
    recorder = _Recorder(body={"code": 0, "data": {"appended": 5}, "message": "ok"})
    _install(monkeypatch, recorder)

    result = run(kwey_append("a.md", "\n- todo"))

    assert result.ok is True
    assert _request_json(recorder) == {
        "name": "kwey.append",
        "arguments": {"path": "a.md", "text": "\n- todo"},
    }


def test_invalid_numeric_args_soft_fail_without_http(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    recorder = _Recorder()
    _install(monkeypatch, recorder)

    search = run(kwey_search("q", limit="not-a-number"))
    read = run(kwey_read("a.md", offset="NaN"))
    write = run(kwey_write("a.md", "x", base_mtime="yesterday"))

    assert search.ok is False and "limit" in search.message
    assert read.ok is False and "offset" in read.message
    assert write.ok is False and "base_mtime" in write.message
    assert recorder.requests == []


def test_missing_token_fails_without_http(monkeypatch: pytest.MonkeyPatch) -> None:
    recorder = _Recorder()
    _install(monkeypatch, recorder, token="")

    result = run(kwey_search("q"))

    assert result.ok is False
    assert "KWEY_AGENT_TOKEN" in result.message
    assert recorder.requests == []


@pytest.mark.parametrize(
    ("status_code", "body", "expected"),
    [
        (401, {"code": 401, "data": None, "message": "缺少访问 token"}, "鉴权失败"),
        (403, {"code": 403, "data": None, "message": "需要 write 权限"}, "鉴权失败"),
        (500, {"code": 500, "data": None, "message": "internal"}, "HTTP 500"),
        (200, {"code": 400, "data": None, "message": "路径不存在"}, "路径不存在"),
    ],
)
def test_error_paths_do_not_leak_token(
    monkeypatch: pytest.MonkeyPatch,
    status_code: int,
    body: dict[str, Any],
    expected: str,
) -> None:
    recorder = _Recorder(status_code=status_code, body=body)
    _install(monkeypatch, recorder)

    result = run(kwey_read("missing.md"))

    assert result.ok is False
    assert expected in result.message
    assert _TOKEN not in result.message
    assert len(recorder.requests) == 1


def test_registry_and_orchestrator_schema_match_contract() -> None:
    registry = get_tool_registry()
    specs = [registry.get(code) for code in KWEY_TOOL_NAMES]
    assert all(spec is not None and spec.enabled for spec in specs)
    assert KWEY_TOOL_NAMES == {
        "kwey_search": "kwey.search",
        "kwey_read": "kwey.read",
        "kwey_write": "kwey.write",
        "kwey_append": "kwey.append",
        "kwey_create": "kwey.create",
    }

    schemas = {s["function"]["name"]: s["function"]["parameters"] for s in orch._build_tool_schemas(specs)}
    assert schemas["kwey_search"]["required"] == ["query"]
    assert schemas["kwey_search"]["properties"]["limit"]["type"] == "integer"
    assert schemas["kwey_read"]["required"] == ["path"]
    assert schemas["kwey_read"]["properties"]["offset"]["type"] == "integer"
    assert schemas["kwey_write"]["required"] == ["path", "content"]
    assert schemas["kwey_write"]["properties"]["frontmatter"]["type"] == "object"
    assert schemas["kwey_write"]["properties"]["base_mtime"]["type"] == "number"
    assert schemas["kwey_append"]["required"] == ["path", "text"]
    assert schemas["kwey_create"]["required"] == ["path"]
    assert schemas["kwey_create"]["properties"]["frontmatter"]["type"] == "object"