"""HarnessJobClient 只读重试的真实 loopback HTTP E2E。

不 mock httpx：每个用例都由 ``ThreadingHTTPServer(("127.0.0.1", 0), ...)``
分配临时端口，通过真实 HTTP 响应或断开 TCP 连接注入故障。只调用只读
``list_jobs``（GET）；用记录型虚拟时钟替换退避 sleep，既验证既有
1s/3s/9s 策略，又让用例立即完成。

运行（仓库根目录）::

    py -3.14 scripts/gate_readonly_retry_network.py
    py -3.14 -m pytest ai-python/tests/test_harness_client_network_retry.py -q -s

边界：服务端是可编排的 loopback 测试替身，不依赖 Java/:8082、Python/:8000、
数据库或外部网络；覆盖 429、503、TCP 中断及 400/401/403/409，不冒充 Java
契约测试，也不覆盖产品声明的其它 5xx 或永久拒绝 marker。
"""

from __future__ import annotations

import asyncio
import json
import socket
import sys
import threading
from contextlib import asynccontextmanager, contextmanager
from dataclasses import dataclass
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any, Iterator
from urllib.parse import parse_qs, urlsplit

import pytest
from pydantic import SecretStr

AI_PYTHON_DIR = Path(__file__).resolve().parents[1]
if str(AI_PYTHON_DIR) not in sys.path:
    sys.path.insert(0, str(AI_PYTHON_DIR))

from app.core.config import settings  # noqa: E402
from app.jobs import client as client_module  # noqa: E402
from app.jobs.client import (  # noqa: E402
    DEFAULT_MAX_ATTEMPTS,
    DEFAULT_RETRY_BASE_DELAY,
    DEFAULT_RETRY_FACTOR,
    INTERNAL_JOBS_PREFIX,
    HarnessJobClient,
    HarnessJobClientError,
)

pytestmark = [pytest.mark.e2e, pytest.mark.integration]

TEST_INTERNAL_KEY = "readonly-network-retry-test-key"
JOB = {"job_id": "network-retry-job", "state": "queued"}
SUCCESS_BODY = {"code": 0, "message": "ok", "data": {"jobs": [JOB]}}
CONNECTION_DROP = "connection_drop"
Outcome = int | str


@dataclass(frozen=True)
class _ResponseScript:
    """故障序列；最后一项会持续复用于耗尽场景。"""

    outcomes: tuple[Outcome, ...]

    def __post_init__(self) -> None:
        if not self.outcomes:
            raise ValueError("HTTP 故障序列不能为空")
        for outcome in self.outcomes:
            if outcome != CONNECTION_DROP and not 100 <= int(outcome) <= 599:
                raise ValueError(f"非法 HTTP 状态：{outcome!r}")

    def next(self, attempt_index: int) -> Outcome:
        return self.outcomes[min(attempt_index, len(self.outcomes) - 1)]


class _ScriptedHTTPServer(ThreadingHTTPServer):
    daemon_threads = True

    def __init__(self, script: _ResponseScript) -> None:
        super().__init__(("127.0.0.1", 0), _ScriptedHandler)
        self.script = script
        self.attempts: list[dict[str, Any]] = []
        self._lock = threading.Lock()

    @property
    def base_url(self) -> str:
        host, port = self.server_address[:2]
        return f"http://{host}:{port}"

    def begin_attempt(self) -> Outcome:
        with self._lock:
            outcome = self.script.next(len(self.attempts))
            self.attempts.append({"outcome": outcome})
            return outcome

    def finish_attempt(self, **fields: Any) -> None:
        with self._lock:
            self.attempts[-1].update(fields)


class _ScriptedHandler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"

    def log_message(self, format: str, *args: Any) -> None:
        # 避免把测试请求与测试密钥写入 stderr。
        return

    def do_GET(self) -> None:  # noqa: N802 - BaseHTTPRequestHandler 约定
        server: _ScriptedHTTPServer = self.server  # type: ignore[assignment]
        outcome = server.begin_attempt()
        parsed = urlsplit(self.path)
        body_length = int(self.headers.get("Content-Length", "0"))
        request_body = self.rfile.read(body_length) if body_length else b""
        server.finish_attempt(
            method=self.command,
            path=parsed.path,
            query=parse_qs(parsed.query, keep_blank_values=True),
            body=request_body.decode("utf-8", errors="replace"),
            internal_key=self.headers.get("X-Internal-Key"),
        )

        if outcome == CONNECTION_DROP:
            # 不发送任何 HTTP 状态行/响应头，直接中断已建立的 TCP 连接。
            self.close_connection = True
            try:
                self.connection.shutdown(socket.SHUT_RDWR)
            except OSError:
                pass
            self.connection.close()
            return

        status = int(outcome)
        payload = SUCCESS_BODY if status < 400 else {
            "code": status,
            "message": f"injected HTTP {status}",
        }
        encoded = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(encoded)))
        self.end_headers()
        self.wfile.write(encoded)


@contextmanager
def _serve(outcomes: tuple[Outcome, ...]) -> Iterator[_ScriptedHTTPServer]:
    server = _ScriptedHTTPServer(_ResponseScript(outcomes))
    thread = threading.Thread(
        target=server.serve_forever,
        kwargs={"poll_interval": 0.01},
        name="harness-readonly-retry-http",
        daemon=True,
    )
    thread.start()
    try:
        yield server
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=2.0)
        if thread.is_alive():
            raise AssertionError("loopback HTTP 服务线程未退出")


class _RecordingClock:
    """记录请求的退避值，但只让出事件循环，不进行真实等待。"""

    def __init__(self) -> None:
        self.delays: list[float] = []
        self._yield_once = asyncio.sleep

    async def sleep(self, seconds: float) -> None:
        self.delays.append(seconds)
        await self._yield_once(0)


@pytest.fixture
def retry_clock(monkeypatch: pytest.MonkeyPatch) -> _RecordingClock:
    clock = _RecordingClock()
    # client.py 直接调用 asyncio.sleep；保留原函数供虚拟时钟让出事件循环。
    monkeypatch.setattr(client_module.asyncio, "sleep", clock.sleep)
    return clock


@pytest.fixture(autouse=True)
def _test_internal_key(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(settings, "internal_key", SecretStr(TEST_INTERNAL_KEY))


@asynccontextmanager
async def _readonly_client(server: _ScriptedHTTPServer):
    # 不覆盖 max_attempts/base/factor：验证的正是产品既有默认策略。
    client = HarnessJobClient(base_url=server.base_url)
    try:
        yield client
    finally:
        await client.aclose()


async def _exercise(outcomes: tuple[Outcome, ...]) -> dict[str, Any]:
    with _serve(outcomes) as server:
        port = int(server.server_address[1])
        error: dict[str, Any] | None = None
        jobs: list[dict[str, Any]] | None = None
        async with _readonly_client(server) as client:
            try:
                jobs = await client.list_jobs(state="queued", limit=7)
            except HarnessJobClientError as exc:
                error = {
                    "type": type(exc).__name__,
                    "status_code": exc.status_code,
                    "retriable": exc.retriable,
                }
        return {
            "port": port,
            "attempts": [dict(attempt) for attempt in server.attempts],
            "jobs": jobs,
            "error": error,
        }


def _assert_readonly_requests(evidence: dict[str, Any]) -> None:
    assert evidence["port"] not in {8000, 8082}
    assert evidence["attempts"]
    for attempt in evidence["attempts"]:
        assert attempt["method"] == "GET"
        assert attempt["path"] == INTERNAL_JOBS_PREFIX
        assert attempt["query"] == {"state": ["queued"], "limit": ["7"]}
        assert attempt["body"] == ""
        assert attempt["internal_key"] == TEST_INTERNAL_KEY


def _outcomes(evidence: dict[str, Any]) -> list[Outcome]:
    return [attempt["outcome"] for attempt in evidence["attempts"]]


def _report(name: str, evidence: dict[str, Any], clock: _RecordingClock) -> None:
    # gate 脚本用 -s 输出该原始证据；不包含内部密钥或请求正文。
    print(
        "NETWORK_RETRY_EVIDENCE "
        + json.dumps(
            {
                "scenario": name,
                "port": evidence["port"],
                "attempts": len(evidence["attempts"]),
                "outcomes": _outcomes(evidence),
                "backoff_seconds": clock.delays,
                "jobs": evidence["jobs"],
                "error": evidence["error"],
            },
            ensure_ascii=False,
            sort_keys=True,
        )
    )


def test_existing_default_retry_policy_is_used(retry_clock: _RecordingClock) -> None:
    assert DEFAULT_MAX_ATTEMPTS == 4
    assert DEFAULT_RETRY_BASE_DELAY == 1.0
    assert DEFAULT_RETRY_FACTOR == 3.0


def test_429_then_503_then_success(retry_clock: _RecordingClock) -> None:
    evidence = asyncio.run(_exercise((429, 503, 200)))
    _report("429_503_then_success", evidence, retry_clock)

    _assert_readonly_requests(evidence)
    assert evidence["jobs"] == [JOB]
    assert evidence["error"] is None
    assert _outcomes(evidence) == [429, 503, 200]
    assert retry_clock.delays == [1.0, 3.0]


@pytest.mark.parametrize("status", [429, 503])
def test_persistent_retryable_http_exhausts_four_attempts(
    status: int, retry_clock: _RecordingClock
) -> None:
    evidence = asyncio.run(_exercise((status,)))
    _report(f"persistent_http_{status}_exhausted", evidence, retry_clock)

    _assert_readonly_requests(evidence)
    assert evidence["jobs"] is None
    assert evidence["error"] is not None
    assert evidence["error"]["status_code"] == status
    assert evidence["error"]["retriable"] is True
    assert _outcomes(evidence) == [status, status, status, status]
    assert retry_clock.delays == [1.0, 3.0, 9.0]


def test_connection_drop_then_success(retry_clock: _RecordingClock) -> None:
    evidence = asyncio.run(_exercise((CONNECTION_DROP, 200)))
    _report("connection_drop_then_success", evidence, retry_clock)

    _assert_readonly_requests(evidence)
    assert evidence["jobs"] == [JOB]
    assert evidence["error"] is None
    assert _outcomes(evidence) == [CONNECTION_DROP, 200]
    assert retry_clock.delays == [1.0]


def test_persistent_connection_drop_exhausts_four_attempts(
    retry_clock: _RecordingClock,
) -> None:
    evidence = asyncio.run(_exercise((CONNECTION_DROP,)))
    _report("persistent_connection_drop_exhausted", evidence, retry_clock)

    _assert_readonly_requests(evidence)
    assert evidence["jobs"] is None
    assert evidence["error"] is not None
    assert evidence["error"]["status_code"] is None
    assert evidence["error"]["retriable"] is True
    assert _outcomes(evidence) == [CONNECTION_DROP] * 4
    assert retry_clock.delays == [1.0, 3.0, 9.0]


@pytest.mark.parametrize("status", [400, 401, 403, 409])
def test_client_errors_are_not_retried(
    status: int, retry_clock: _RecordingClock
) -> None:
    evidence = asyncio.run(_exercise((status,)))
    _report(f"http_{status}_not_retried", evidence, retry_clock)

    _assert_readonly_requests(evidence)
    assert evidence["jobs"] is None
    assert evidence["error"] is not None
    assert evidence["error"]["status_code"] == status
    assert evidence["error"]["retriable"] is False
    assert _outcomes(evidence) == [status]
    assert retry_clock.delays == []
