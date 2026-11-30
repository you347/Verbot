"""W6：Python ``GET /metrics`` 与 WS 连接数指标的实载测试。

覆盖：
1. ``/metrics`` 返回 200 + Prometheus 文本 Content-Type；
2. ``verbot_python_ws_connections`` 指标存在（HELP/TYPE + 样本）；
3. ``process_*`` / ``python_*`` 默认指标确实被导出（非编造）；
4. ``ConnectionManager`` 连接/断开幂等增减 Gauge，``close_all`` 归零。
"""

from __future__ import annotations

import asyncio

import pytest
from fastapi.testclient import TestClient

from app.core.metrics import (
    CONTENT_TYPE_LATEST,
    WS_CONNECTIONS_METRIC_NAME,
    ws_connections,
)
from app.main import app
from app.routers.ws import ConnectionManager

client = TestClient(app)


def _gauge_value() -> float:
    """读取 Gauge 当前值（prometheus_client Gauge 无公开读接口）。"""
    return float(ws_connections._value.get())  # noqa: SLF001


@pytest.fixture()
def zero_ws_gauge():
    """用例前后把全局 Gauge 归零，避免跨用例污染（其它测试也可能建 ConnectionManager）。"""
    ws_connections.set(0)
    yield
    ws_connections.set(0)


def test_metrics_endpoint_returns_prometheus_text() -> None:
    resp = client.get("/metrics")
    assert resp.status_code == 200
    content_type = resp.headers["content-type"]
    # 与 prometheus_client 的 CONTENT_TYPE_LATEST 完全一致（当前为 text/plain; version=1.0.0）
    assert content_type == CONTENT_TYPE_LATEST
    body = resp.text
    assert f"# HELP {WS_CONNECTIONS_METRIC_NAME} " in body
    assert f"# TYPE {WS_CONNECTIONS_METRIC_NAME} gauge" in body
    assert WS_CONNECTIONS_METRIC_NAME in body


def test_metrics_endpoint_exports_process_and_python_defaults() -> None:
    body = client.get("/metrics").text
    # process_* 由 prometheus_client 默认 ProcessCollector 导出（依赖 psutil）
    assert "process_start_time_seconds" in body
    assert "process_cpu_seconds_total" in body
    # python_* 由 PlatformCollector 导出
    assert "python_info" in body


def test_ws_connections_gauge_tracks_connect_and_disconnect(zero_ws_gauge) -> None:
    manager = ConnectionManager()
    socket = object()  # connect/disconnect 只做集合登记，不调用 socket 方法

    asyncio.run(manager.connect(1001, socket))
    assert _gauge_value() == 1.0

    # 幂等：同一 socket 重复 connect 不重复计数
    asyncio.run(manager.connect(1001, socket))
    assert _gauge_value() == 1.0

    asyncio.run(manager.disconnect(1001, socket))
    assert _gauge_value() == 0.0

    # 幂等：重复 disconnect / 不存在的 socket 不会减穿为负数
    asyncio.run(manager.disconnect(1001, socket))
    asyncio.run(manager.disconnect(9999, object()))
    assert _gauge_value() == 0.0


def test_close_all_resets_gauge(zero_ws_gauge) -> None:
    manager = ConnectionManager()

    class _FakeSocket:
        client_state = type("S", (), {"name": "CONNECTED"})()

        async def close(self, code: int = 1000) -> None:  # pragma: no cover - 关闭分支
            return None

    sockets = [_FakeSocket(), _FakeSocket()]

    async def _scenario() -> None:
        for sock in sockets:
            await manager.connect(7, sock)
        # 未 CONNECTED 时 close_all 不调用 close，但登记表必须清空
        await manager.close_all()
        assert manager.connection_count == 0

    asyncio.run(_scenario())
    assert _gauge_value() == 0.0