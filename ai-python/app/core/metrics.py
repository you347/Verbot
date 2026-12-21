"""本文件用途
------------
W6：Python 服务的 Prometheus 指标（真实注册，禁止编造）。

暴露指标
--------
``verbot_python_ws_connections``
    Gauge：当前活跃的 WebSocket 连接数。由
    :class:`app.routers.ws.ConnectionManager` 在连接/断开/关闭时维护；
    重复 connect/disconnect 不会重复计数（幂等），计量失败也不影响连接。

``process_*`` / ``python_*``
    由 ``prometheus_client`` 默认 registry 自带的
    ProcessCollector / PlatformCollector / GCCollector 导出
    （如 ``process_cpu_seconds_total``、``process_resident_memory_bytes``、
    ``python_info``）。本模块不重复注册。

未提供 :``verbot_python_jobs_total{state}``
    H3 Job 的权威状态机在 Java（``harness_jobs``）侧，Python 的 JobManager
    只暴露本地正在执行的任务 id（``active_job_ids``），没有可安全映射为
    ``queued/cancel_requested/unknown`` 的状态快照；硬造这些 label 会误导告警。
    因此本期只做 WS + process 指标，Job 状态以 Java 指标
    ``verbot_harness_jobs{state}`` 为准（见 deploy/monitoring/prometheus/alerts.yml）。

依据
----
- ``deploy/monitoring/README.md`` §2.2（此前 Python 无 /metrics，改用 blackbox）
- ``doc/wavec/W6-LIVE-报告.md``（实载结果）
"""

from __future__ import annotations

import logging
import os
from typing import Final, Iterable

import psutil
from prometheus_client import (
    CONTENT_TYPE_LATEST,
    PROCESS_COLLECTOR,
    REGISTRY,
    Counter,
    Gauge,
    generate_latest,
)
from prometheus_client.metrics_core import CounterMetricFamily, GaugeMetricFamily

logger = logging.getLogger(__name__)

#: WS 连接数指标名（Gauge；Gauge 名不带 ``_total`` 后缀）
WS_CONNECTIONS_METRIC_NAME: Final[str] = "verbot_python_ws_connections"

#: 当前 WS 连接数。默认注册到全局 REGISTRY，``/metrics`` 与 process_* 同源输出。
ws_connections: Final[Gauge] = Gauge(
    WS_CONNECTIONS_METRIC_NAME,
    "当前活跃的 WebSocket 连接数（/ws/agent_status）",
    registry=REGISTRY,
)

#: 崩溃上报计数（2026-12-21）：标签仅固定枚举（http/thread/startup 等），不含用户/路径等高基数信息
crash_counter: Final[Counter] = Counter(
    "verbot_python_crashes_total",
    "Python 进程记录的崩溃/未处理异常数量（本地崩溃包 + 可选远程上报）",
    labelnames=("kind",),
    registry=REGISTRY,
)


def inc_crash(kind: str = "other") -> None:
    """崩溃计数 +1；指标是旁路，失败不抛异常。"""
    try:
        normalized = str(kind or "other").strip().lower()[:32] or "other"
        crash_counter.labels(kind=normalized).inc()
    except Exception:  # noqa: BLE001 - 指标失败不影响崩溃包落盘
        logger.debug("崩溃计数自增失败（已忽略）", exc_info=True)


class _PsutilProcessCollector:
    """跨平台 ``process_*`` 指标（Windows 上 prometheus_client 自带收集器不产出）。

    prometheus_client（0.26）的 ``ProcessCollector`` 只读 ``/proc``，在 Windows
    下 ``collect()`` 返回空列表，``/metrics`` 里就没有 ``process_*``。这里用仓库
    已声明的 ``psutil`` 读取**真实**进程数据，名字与标准 process_* 保持一致；
    只在默认收集器确实没有数据时注册，避免 Linux 下重复导出。
    """

    def __init__(self) -> None:
        self._proc = psutil.Process(os.getpid())

    def collect(self) -> Iterable[object]:
        proc = self._proc
        try:
            memory = proc.memory_info()
            yield GaugeMetricFamily(
                "process_virtual_memory_bytes",
                "Virtual memory size in bytes.",
                value=float(memory.vms),
            )
            yield GaugeMetricFamily(
                "process_resident_memory_bytes",
                "Resident memory size in bytes.",
                value=float(memory.rss),
            )
            yield GaugeMetricFamily(
                "process_start_time_seconds",
                "Start time of the process since unix epoch in seconds.",
                value=float(proc.create_time()),
            )
            cpu = proc.cpu_times()
            yield CounterMetricFamily(
                "process_cpu_seconds_total",
                "Total user and system CPU time spent in seconds.",
                value=float(cpu.user + cpu.system),
            )
            yield GaugeMetricFamily(
                "process_num_threads",
                "Number of threads used by the process.",
                value=float(proc.num_threads()),
            )
        except (psutil.Error, OSError, ValueError):
            logger.debug("psutil process 指标采集失败（本轮跳过）", exc_info=True)

        handles = getattr(proc, "num_handles", None)
        if callable(handles):
            try:
                yield GaugeMetricFamily(
                    "process_open_fds",
                    "Number of open file descriptors (handles on Windows).",
                    value=float(handles()),
                )
            except (psutil.Error, OSError):
                logger.debug("process_open_fds 采集失败（本轮跳过）", exc_info=True)


def _ensure_process_metrics() -> None:
    """默认 ProcessCollector 无数据时注册 psutil 实现（只注册一次）。"""
    try:
        if any(True for _ in PROCESS_COLLECTOR.collect()):
            return
    except Exception:  # noqa: BLE001 - 平台差异：采集失败按“无数据”处理
        logger.debug("默认 process 收集器探测失败（改用 psutil）", exc_info=True)
    try:
        REGISTRY.register(_PsutilProcessCollector())
    except Exception:  # noqa: BLE001 - 已注册/名称冲突时不阻断 /metrics
        logger.debug("psutil process 收集器注册失败（已忽略）", exc_info=True)


_ensure_process_metrics()


def render_metrics() -> bytes:
    """序列化默认 registry（含 process_* / python_* 与 WS 连接数）。"""
    return generate_latest(REGISTRY)


def inc_ws_connections(count: int = 1) -> None:
    """连接数 +count；任何计量异常都只记 debug，绝不影响 WS 连接。"""
    try:
        ws_connections.inc(count)
    except Exception:  # noqa: BLE001 - 指标是旁路，不得阻断业务
        logger.debug("WS 连接数指标自增失败（已忽略）", exc_info=True)


def dec_ws_connections(count: int = 1) -> None:
    """连接数 -count，并钳制到 ≥0（避免重复断开把 Gauge 记成负数）。"""
    try:
        current = float(ws_connections._value.get())  # noqa: SLF001 - Gauge 无公开读接口
    except Exception:  # noqa: BLE001 - 读不到就直接减，仍由 try 兜底
        try:
            ws_connections.dec(count)
        except Exception:  # noqa: BLE001
            logger.debug("WS 连接数指标自减失败（已忽略）", exc_info=True)
        return
    try:
        ws_connections.set(max(0.0, current - float(count)))
    except Exception:  # noqa: BLE001
        logger.debug("WS 连接数指标自减失败（已忽略）", exc_info=True)


__all__ = [
    "CONTENT_TYPE_LATEST",
    "WS_CONNECTIONS_METRIC_NAME",
    "dec_ws_connections",
    "inc_ws_connections",
    "render_metrics",
    "ws_connections",
]