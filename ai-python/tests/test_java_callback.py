"""本文件用途
------------
T7（P1 Wave 2）Python → Java 回调客户端单测：锁定
``app/services/java_callback.py`` 的**有限次指数退避重试**与**强类型入参**，
以及 ``app/schemas/callback.py`` 新增/修正的契约模型。

覆盖：
- ``report_task_status`` / ``report_task_step`` 使用强类型模型序列化（并兼容 dict 载荷）；
- 5xx / 网络异常 → 重试；4xx → 立即失败不重试；重试耗尽 → 抛 ``ApiError``(502)；
- 指数退避延迟序列（``base * 2**(n-1)``），**零真实等待**；
- ``CallbackMemoryRequest``：``user_id`` 必填、``source`` 默认 ``ai_extracted``；
- 未引入重量级队列/并发依赖（静态导入检查）。

依据
----
- ``contracts/openapi/java-api.yaml``（callback 六入口 + 六个 Request schema）
- ``doc/电子规划/p1/P1落地设计.md`` §4.1 / ADR D38（P1 不做失败队列，P2 才上）
- ``ai-python/app/schemas/callback.py``、``ai-python/app/services/java_callback.py``

运行方式
--------
    & "<micromamba>" run -p "<env>" python -m pytest tests/test_java_callback.py -v
"""

from __future__ import annotations

import ast
import json
import sys
from pathlib import Path

import pytest
from pydantic import SecretStr, ValidationError

AI_PYTHON_DIR = Path(__file__).resolve().parents[1]
if str(AI_PYTHON_DIR) not in sys.path:
    sys.path.insert(0, str(AI_PYTHON_DIR))

import httpx  # noqa: E402

from app.core.config import settings  # noqa: E402
from app.schemas.callback import (  # noqa: E402
    CallbackMemoryRequest,
    CallbackTaskStatusRequest,
    CallbackTaskStepRequest,
    CallbackUsageRequest,
)
from app.schemas.common import ApiError, ErrorCode  # noqa: E402
from app.services import java_callback as jc  # noqa: E402

_HTTP: dict[str, object] = {}


class _FakeResponse:
    def __init__(self, status_code: int, payload: object) -> None:
        self.status_code = status_code
        self._payload = payload

    def json(self) -> object:
        if isinstance(self._payload, Exception):
            raise self._payload
        return self._payload


class _FakeAsyncClient:
    def __init__(self, **kwargs: object) -> None:
        _HTTP["client_kwargs"] = kwargs

    async def __aenter__(self) -> "_FakeAsyncClient":
        return self

    async def __aexit__(self, *args: object) -> bool:
        return False

    async def aclose(self) -> None:
        return None

    async def request(self, method: str, path: str, json: object = None) -> _FakeResponse:
        calls = _HTTP.setdefault("calls", [])
        assert isinstance(calls, list)
        calls.append({"method": method, "path": path, "json": json})

        queue = _HTTP["queue"]
        assert isinstance(queue, list)
        if queue:
            action = queue.pop(0)
        else:
            action = {"status_code": 200, "payload": {"code": 0, "message": "ok", "data": None}}

        if isinstance(action, BaseException):
            raise action
        return _FakeResponse(action["status_code"], action["payload"])


@pytest.fixture()
def callback_env(monkeypatch: pytest.MonkeyPatch):
    _HTTP.clear()
    _HTTP["queue"] = []
    monkeypatch.setattr(httpx, "AsyncClient", _FakeAsyncClient)
    monkeypatch.setattr(settings, "internal_key", SecretStr("unit-internal-key"))

    def _build(
        *,
        max_attempts: int = 4,
        retry_base_delay: float = 0.0,
        retry_factor: float = jc.DEFAULT_RETRY_FACTOR,
    ) -> jc.JavaCallbackClient:
        return jc.JavaCallbackClient(
            base_url="http://java.test",
            max_attempts=max_attempts,
            retry_base_delay=retry_base_delay,
            retry_factor=retry_factor,
        )

    yield _build
    _HTTP.clear()


def _body_without_request_id(call: dict) -> dict:
    """剔除幂等键后的请求体（T22 起每次回调都会注入 ``request_id``）。"""
    body = dict(call["json"])
    body.pop("request_id", None)
    return body


@pytest.fixture(autouse=True)
def _dead_letter_to_tmp(monkeypatch: pytest.MonkeyPatch, tmp_path) -> None:
    """把死信目录指向临时目录（``sandbox_output_path`` 由 ``sandbox_output_dir`` 派生）。

    否则重试耗尽的用例会把死信写进仓库 ``output/deadletter/``，污染工作区。
    """
    monkeypatch.setattr(settings, "sandbox_output_dir", str(tmp_path))


def _calls() -> list[dict]:
    calls = _HTTP.get("calls", [])
    assert isinstance(calls, list)
    return calls


def _run(coro):
    import asyncio

    return asyncio.run(coro)


# ---------------------------------------------------------------------------
# 一、强类型序列化
# ---------------------------------------------------------------------------


def test_report_task_status_serializes_contract_fields(callback_env) -> None:
    client = callback_env()
    _run(client.report_task_status(7, status="done", result_summary="完成"))

    calls = _calls()
    assert len(calls) == 1
    assert calls[0]["method"] == "PUT"
    assert calls[0]["path"] == "/api/v1/callback/tasks/7/status"
    assert _body_without_request_id(calls[0]) == {"status": "done", "result_summary": "完成"}


def test_report_task_status_rejects_invalid_status(callback_env) -> None:
    """强类型：契约枚举外的取值（如 "completed"）在构造模型时即被拒。"""
    client = callback_env()
    with pytest.raises(ValidationError):
        _run(client.report_task_status(1, status="completed"))
    assert _calls() == []


def test_report_task_step_serializes_contract_fields(callback_env) -> None:
    client = callback_env()
    _run(
        client.report_task_step(
            9, step_order=1, description="搜索文件", status="done", tool_used="file_search"
        )
    )

    call = _calls()[0]
    assert call["method"] == "POST"
    assert call["path"] == "/api/v1/callback/tasks/9/steps"
    assert _body_without_request_id(call) == {
        "step_order": 1,
        "description": "搜索文件",
        "status": "done",
        "tool_used": "file_search",
    }


def test_report_task_step_includes_run_id_for_event_attribution(callback_env) -> None:
    """WB-4 收口：步骤事件带 run_id 供 AgentRun/Trace 归属；缺省时不写该键。"""
    client = callback_env()
    _run(
        client.report_task_step(
            9,
            step_order=1,
            description="搜索文件",
            status="done",
            tool_used="file_search",
            run_id="run-abc",
        )
    )

    body = _body_without_request_id(_calls()[0])
    assert body["run_id"] == "run-abc"
    assert body["step_order"] == 1


def test_report_task_step_accepts_t6_keyword_shape(callback_env) -> None:
    """锁定与 orchestrator（T6）关键字节点的兼容性（全字段 kwargs）。"""
    client = callback_env()
    _run(
        client.report_task_step(
            42,
            step_order=2,
            description="执行工具 file_search",
            status="done",
            tool_used="file_search",
            input_params={"query": "*.pdf"},
            output_result="找到 3 个文件",
            duration_ms=128,
        )
    )

    call = _calls()[0]
    assert call["path"] == "/api/v1/callback/tasks/42/steps"
    assert _body_without_request_id(call) == {
        "step_order": 2,
        "description": "执行工具 file_search",
        "status": "done",
        "tool_used": "file_search",
        "input_params": {"query": "*.pdf"},
        "output_result": "找到 3 个文件",
        "duration_ms": 128,
    }


def test_task_status_enum_rejects_unknown_value() -> None:
    with pytest.raises(ValidationError):
        CallbackTaskStatusRequest(status="completed")  # 契约枚举无 "completed"


def test_task_step_requires_contract_fields() -> None:
    with pytest.raises(ValidationError):
        CallbackTaskStepRequest(description="d", status="done")  # 缺 step_order


# ---------------------------------------------------------------------------
# 一之二、usage cache 字段（R-07 / Harness §9.1：未知不得写 0）
# ---------------------------------------------------------------------------


def test_report_usage_marks_missing_cache_not_reported(callback_env) -> None:
    """缺失 cache 读数：cached 字段为 null（不是 0），status=not_reported，tool_cache_hits 恒 null。"""
    client = callback_env()
    _run(
        client.report_usage(
            CallbackUsageRequest(model_name="qwen-plus", task_id=201, is_estimated=True)
        )
    )

    call = _calls()[0]
    assert call["path"] == "/api/v1/callback/usage"
    sent = _body_without_request_id(call)
    assert sent["cached_input_tokens"] is None
    assert sent["cache_creation_input_tokens"] is None
    assert sent["cache_report_status"] == "not_reported"
    assert sent["tool_cache_hits"] is None
    assert "run_id" in sent and sent["run_id"] is None


def test_report_usage_parses_cached_tokens_from_usage_metadata(callback_env) -> None:
    """``usage_metadata.input_token_details`` → cached/cache_creation + run_id 透传。"""
    client = callback_env()
    _run(
        client.report_usage(
            {"model_name": "claude-x", "task_id": 202, "is_estimated": False},
            run_id="run-usage-1",
            usage_metadata={
                "input_tokens": 100,
                "output_tokens": 20,
                "input_token_details": {
                    "cached_tokens": 64,
                    "cache_creation_input_tokens": 8,
                },
            },
        )
    )

    sent = _body_without_request_id(_calls()[0])
    assert sent["run_id"] == "run-usage-1"
    assert sent["cached_input_tokens"] == 64
    assert sent["cache_creation_input_tokens"] == 8
    assert sent["cache_report_status"] == "reported"
    assert sent["tool_cache_hits"] is None
    # usage_metadata 只是解析来源，不原样发给 Java
    assert "usage_metadata" not in sent


def test_report_usage_parses_cache_read_from_input_token_details(callback_env) -> None:
    """LangChain 的 ``input_token_details.cache_read`` 也要落 cached_input_tokens。"""
    client = callback_env()
    _run(
        client.report_usage(
            {
                "model_name": "qwen3.8-flash",
                "task_id": 203,
                "prefix_hash": "a" * 64,
                "is_estimated": False,
            },
            run_id="run-cache-read",
            usage_metadata={
                "input_tokens": 1000,
                "output_tokens": 50,
                "input_token_details": {
                    "cache_read": 640,
                    "service_tier_cache_read": 640,
                },
            },
        )
    )

    sent = _body_without_request_id(_calls()[0])
    assert sent["cached_input_tokens"] == 640
    assert sent["cache_report_status"] == "reported"
    assert sent["prefix_hash"] == "a" * 64


def test_report_usage_keeps_reported_zero_and_explicit_status(callback_env) -> None:
    """显式上报的 0 是实测值（保留），与「缺失」区分；显式 unsupported 不被改写。"""
    client = callback_env()
    _run(
        client.report_usage(
            {
                "model_name": "qwen-plus",
                "cached_input_tokens": 0,
                "cache_report_status": "unsupported",
            }
        )
    )

    sent = _body_without_request_id(_calls()[0])
    assert sent["cached_input_tokens"] == 0
    assert sent["cache_report_status"] == "unsupported"


def test_report_usage_serializes_contract_fields(callback_env) -> None:
    """既有字段不受 cache 扩展影响（is_estimated 仍如实透传）。"""
    client = callback_env()
    _run(
        client.report_usage(
            CallbackUsageRequest(
                model_name="qwen-plus",
                agent_id=11,
                task_id=201,
                llm_calls=3,
                comm_requests=2,
                cache_hits=1,
                duration_ms=1234,
                success=True,
                is_estimated=True,
            )
        )
    )

    sent = _body_without_request_id(_calls()[0])
    assert sent["is_estimated"] is True
    assert sent["llm_calls"] == 3
    assert sent["comm_requests"] == 2
    # 旧 cache_hits 口径保留，不被 cache_* 新字段改写
    assert sent["cache_hits"] == 1


# ---------------------------------------------------------------------------
# 二、重试与退避
# ---------------------------------------------------------------------------


def test_retry_on_5xx_then_success(callback_env) -> None:
    _HTTP["queue"] = [
        {"status_code": 503, "payload": None},
        {"status_code": 502, "payload": None},
        {"status_code": 200, "payload": {"code": 0, "message": "ok", "data": {"received": True}}},
    ]
    client = callback_env()
    result = _run(client.report_task_status(1, status="executing"))

    assert result["code"] == 0
    assert len(_calls()) == 3


def test_retry_on_network_exception_then_success(callback_env) -> None:
    _HTTP["queue"] = [
        ConnectionError("boom"),
        {"status_code": 200, "payload": {"code": 0, "message": "ok", "data": None}},
    ]
    client = callback_env()
    _run(client.report_task_step(1, step_order=1, description="d", status="executing"))

    assert len(_calls()) == 2


def test_retry_exhausted_raises_api_error(callback_env) -> None:
    _HTTP["queue"] = [
        {"status_code": 500, "payload": None},
        {"status_code": 500, "payload": None},
        {"status_code": 500, "payload": None},
        {"status_code": 500, "payload": None},
    ]
    client = callback_env(max_attempts=4)
    with pytest.raises(ApiError) as excinfo:
        _run(client.report_task_status(1, status="error"))

    assert excinfo.value.code == ErrorCode.INTERNAL_ERROR
    assert excinfo.value.http_status == 502
    assert len(_calls()) == 4  # 1 首发 + 3 重试


def test_http_200_business_failure_is_not_swallowed(callback_env) -> None:
    """HTTP 200 但统一响应体业务失败（code != 0/200）必须判失败且不重试。"""
    _HTTP["queue"] = [
        {"status_code": 200, "payload": {"code": 50001, "message": "state conflict", "data": None}},
    ]
    client = callback_env(max_attempts=4)
    with pytest.raises(ApiError) as excinfo:
        _run(client.report_task_status(1, status="error"))

    assert excinfo.value.code == ErrorCode.INTERNAL_ERROR
    assert excinfo.value.http_status == 502
    assert len(_calls()) == 1


def test_http_200_non_json_or_missing_code_is_retried_then_fails(callback_env) -> None:
    """2xx 非 JSON / 缺统一响应码不能当成功（防网关错误页/代理响应被吞）。"""
    _HTTP["queue"] = [
        {"status_code": 200, "payload": ValueError("not json")},
        {"status_code": 200, "payload": {"received": True}},
    ]
    client = callback_env(max_attempts=2)
    with pytest.raises(ApiError) as excinfo:
        _run(client.report_task_status(1, status="done"))

    assert excinfo.value.http_status == 502
    assert len(_calls()) == 2


def test_client_error_is_not_retried(callback_env) -> None:
    _HTTP["queue"] = [{"status_code": 400, "payload": None}]
    client = callback_env(max_attempts=4)
    with pytest.raises(ApiError):
        _run(client.report_task_status(1, status="done"))

    assert len(_calls()) == 1


def test_exponential_backoff_delays(callback_env, monkeypatch: pytest.MonkeyPatch) -> None:
    """T22：退避为 **1s / 3s / 9s**（base * 3**(n-1)）。"""
    delays: list[float] = []

    async def _fake_sleep(seconds: float) -> None:
        delays.append(seconds)

    monkeypatch.setattr(jc.asyncio, "sleep", _fake_sleep)
    _HTTP["queue"] = [
        {"status_code": 500, "payload": None},
        {"status_code": 500, "payload": None},
        {"status_code": 500, "payload": None},
        {"status_code": 500, "payload": None},
    ]
    client = callback_env(max_attempts=4, retry_base_delay=1.0)
    with pytest.raises(ApiError):
        _run(client.report_task_status(1, status="done"))

    assert delays == [1.0, 3.0, 9.0]


def test_default_attempts_is_four() -> None:
    """1 次首发 + **3 次重试**（T22）。"""
    assert jc.DEFAULT_MAX_ATTEMPTS == 4
    assert jc.DEFAULT_RETRY_BASE_DELAY == 1.0
    assert jc.DEFAULT_RETRY_FACTOR == 3.0


# ---------------------------------------------------------------------------
# 二之二、幂等键 request_id 与死信（T22）
# ---------------------------------------------------------------------------


def test_request_id_injected_into_every_callback(callback_env) -> None:
    """每次回调都注入非空 ``request_id``（Java 侧据此去重）。"""
    client = callback_env()
    _run(client.report_task_status(7, status="done"))
    _run(client.report_conversation({"user_id": 1, "agent_id": 5, "role": "user", "content": "hi"}))

    ids = [call["json"]["request_id"] for call in _calls()]
    assert len(ids) == 2
    assert all(isinstance(i, str) and len(i) == 36 for i in ids), "应为 uuid4 字符串"
    assert ids[0] != ids[1], "不同回调的 request_id 必须不同"


def test_request_id_stable_across_retries(callback_env) -> None:
    """**关键**：同一次逻辑回调的所有重试必须复用同一个 request_id，否则去重失效。"""
    _HTTP["queue"] = [
        {"status_code": 503, "payload": None},
        {"status_code": 503, "payload": None},
        {"status_code": 200, "payload": {"code": 0, "message": "ok", "data": None}},
    ]
    client = callback_env()
    _run(client.report_task_status(1, status="executing"))

    calls = _calls()
    assert len(calls) == 3
    ids = {call["json"]["request_id"] for call in calls}
    assert len(ids) == 1, "重试之间 request_id 必须保持一致"


def test_existing_request_id_is_not_overwritten(callback_env) -> None:
    """调用方已显式给出 request_id 时不得覆盖（支持外部指定幂等键）。"""
    client = callback_env()
    _run(
        client.report_conversation(
            {
                "user_id": 1,
                "agent_id": 5,
                "role": "user",
                "content": "hi",
                "request_id": "caller-supplied-id",
            }
        )
    )
    assert _calls()[0]["json"]["request_id"] == "caller-supplied-id"


def test_dead_letter_written_when_retries_exhausted(callback_env) -> None:
    """重试耗尽 → 落死信 JSONL，且仍抛 ApiError。"""
    _HTTP["queue"] = [{"status_code": 500, "payload": None}] * 4
    client = callback_env(max_attempts=4)

    with pytest.raises(ApiError):
        _run(client.report_task_status(42, status="error"))

    files = list((settings.sandbox_output_path / jc.DEAD_LETTER_DIRNAME).glob("callback-*.jsonl"))
    assert len(files) == 1, "应落且只落一个死信文件"
    lines = [ln for ln in files[0].read_text(encoding="utf-8").splitlines() if ln.strip()]
    assert len(lines) == 1
    record = json.loads(lines[0])
    assert record["op"] == "task_status"
    assert record["task_id"] == 42
    assert record["attempts"] == 4
    assert record["last_status"] == 500
    assert record["request_id"], "死信需记录 request_id 以便人工补投"
    assert record["body"]["status"] == "error"


def test_no_dead_letter_on_success(callback_env) -> None:
    """成功回调不写死信。"""
    client = callback_env()
    _run(client.report_task_status(1, status="done"))
    assert not (settings.sandbox_output_path / jc.DEAD_LETTER_DIRNAME).exists()


def test_dead_letter_failure_does_not_mask_api_error(callback_env, monkeypatch) -> None:
    """死信**写入失败**不得改变对外行为（仍抛 ApiError）——校验 helper 内部的兜底。"""
    def _boom() -> None:
        raise OSError("disk full")

    monkeypatch.setattr(jc, "_dead_letter_dir", _boom)
    _HTTP["queue"] = [{"status_code": 500, "payload": None}] * 4
    client = callback_env(max_attempts=4)

    with pytest.raises(ApiError) as excinfo:
        _run(client.report_task_status(1, status="error"))
    assert excinfo.value.http_status == 502


# ---------------------------------------------------------------------------
# 三、CallbackMemoryRequest 契约修正
# ---------------------------------------------------------------------------


def test_memory_requires_user_and_agent() -> None:
    with pytest.raises(ValidationError):
        CallbackMemoryRequest(category="preference", content="喜欢深色主题")
    with pytest.raises(ValidationError):
        CallbackMemoryRequest(user_id=3, category="preference", content="喜欢深色主题")


def test_memory_source_defaults_to_ai_extracted(callback_env) -> None:
    client = callback_env()
    payload = CallbackMemoryRequest(user_id=3, agent_id=9, category="habit", content="每天跑步")
    assert payload.source == "ai_extracted"
    _run(client.report_memory(payload))

    call = _calls()[0]
    assert call["path"] == "/api/v1/callback/memories"
    assert _body_without_request_id(call) == {
        "user_id": 3,
        "agent_id": 9,
        "category": "habit",
        "content": "每天跑步",
        "source": "ai_extracted",
    }


# ---------------------------------------------------------------------------
# 四、无重量级队列/并发依赖（静态导入检查）
# ---------------------------------------------------------------------------


def test_no_heavy_queue_imports() -> None:
    source = (AI_PYTHON_DIR / "app" / "services" / "java_callback.py").read_text(encoding="utf-8")
    tree = ast.parse(source)
    imported: set[str] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            imported.update(alias.name.split(".")[0] for alias in node.names)
        elif isinstance(node, ast.ImportFrom) and node.module:
            imported.add(node.module.split(".")[0])

    forbidden = {"celery", "arq", "rq", "dramatiq", "kombu"}
    assert not (imported & forbidden)