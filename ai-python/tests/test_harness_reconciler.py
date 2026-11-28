"""H3B-P 单测：启动容器对账（containers / reconciler / Manager 接线）。

覆盖卡片 ``doc/电子规划/ag/cards/H3B-P-RECONCILER.md`` 的验收点：

| 用例 | 证明 |
|---|---|
| ``TestReconcileRules`` | running/cancel_requested 跳过；终态/unknown/缺失 kill；空/非法 job_id 跳过；非 verbot 名称跳过 |
| ``TestFailOpen`` | Java 列表失败/不完整 → 0 kill；容器清单失败不抛；kill 失败只计数 |
| ``TestContainers`` | label 过滤/解析、docker 缺失/超时返回空、kill 失败返回 False、非法名称拒绝 |
| ``TestManagerWiring`` | 启动先对账后 claim；对账异常不阻断 claim；开关关闭不触发；周期对账可停止 |

fake 只替换 Java/容器外部 I/O，对账规则走真实实现。

运行：
    cd ai-python
    py -3.14 -m pytest tests/test_harness_reconciler.py -v
"""

from __future__ import annotations

import asyncio
import subprocess
import sys
import time
from pathlib import Path
from types import SimpleNamespace

import pytest

AI_PYTHON_DIR = Path(__file__).resolve().parents[1]
if str(AI_PYTHON_DIR) not in sys.path:
    sys.path.insert(0, str(AI_PYTHON_DIR))

from app.core.config import settings  # noqa: E402
from app.jobs import containers as containers_module  # noqa: E402
from app.jobs.client import HarnessJobClientError  # noqa: E402
from app.jobs.containers import (  # noqa: E402
    ManagedContainer,
    is_managed_container_name,
    kill_container,
    list_managed_containers,
    parse_ps_output,
)
from app.jobs.manager import JobManager  # noqa: E402
from app.jobs.reconciler import (  # noqa: E402
    ACTIVE_LIST_LIMIT,
    ReconcileStats,
    reconcile_once,
)

RUNNING_ID = "11111111-1111-4111-8111-111111111111"
CANCEL_ID = "22222222-2222-4222-8222-222222222222"
TERMINAL_ID = "33333333-3333-4333-8333-333333333333"
UNKNOWN_ID = "44444444-4444-4444-8444-444444444444"
MISSING_ID = "55555555-5555-4555-8555-555555555555"


def _container(job_id: str, name: str | None = None) -> ManagedContainer:
    return ManagedContainer(
        container_id=f"cid-{job_id[:8] or 'empty'}",
        name=name or f"verbot-job-{job_id[:8] or 'empty'}",
        job_id=job_id,
    )


class FakeJavaClient:
    """只实现对账需要的 ``list_jobs``；不触网、不写状态。"""

    def __init__(
        self,
        *,
        running: list[str] | None = None,
        cancel_requested: list[str] | None = None,
        errors: set[str] | None = None,
        extra_running: int = 0,
    ) -> None:
        self.states = {
            "running": list(running or []),
            "cancel_requested": list(cancel_requested or []),
        }
        self.errors = set(errors or set())
        self.extra_running = extra_running
        self.calls: list[tuple[str, int]] = []

    async def list_jobs(self, *, state: str = "queued", limit: int = 10):
        self.calls.append((state, limit))
        if state in self.errors:
            raise HarnessJobClientError("boom", retriable=True)
        ids = list(self.states.get(state, []))
        if state == "running" and self.extra_running:
            ids += [
                f"99999999-9999-4999-8999-{index:012d}"
                for index in range(self.extra_running)
            ]
        return [{"job_id": job_id, "state": state} for job_id in ids]


class FakeLister:
    def __init__(self, items: list[ManagedContainer] | None = None, error: bool = False):
        self.items = list(items or [])
        self.error = error
        self.calls = 0

    def __call__(self) -> list[ManagedContainer]:
        self.calls += 1
        if self.error:
            raise RuntimeError("docker unavailable")
        return list(self.items)


class FakeKiller:
    def __init__(self, *, ok: bool = True, raise_on: set[str] | None = None) -> None:
        self.ok = ok
        self.raise_on = set(raise_on or set())
        self.calls: list[str] = []

    def __call__(self, name: str) -> bool:
        self.calls.append(name)
        if name in self.raise_on:
            raise OSError("kill failed")
        return self.ok


def _run(coro):
    return asyncio.run(coro)


# ---------------------------------------------------------------------------
# 对账规则
# ---------------------------------------------------------------------------


class TestReconcileRules:
    def test_active_running_and_cancel_requested_are_skipped(self) -> None:
        client = FakeJavaClient(running=[RUNNING_ID], cancel_requested=[CANCEL_ID])
        lister = FakeLister([_container(RUNNING_ID), _container(CANCEL_ID)])
        killer = FakeKiller()

        stats = _run(
            reconcile_once(
                client=client, container_lister=lister, container_killer=killer
            )
        )

        assert stats == ReconcileStats(scanned=2, killed=0, skipped=2, errors=0)
        assert killer.calls == []

    def test_terminal_unknown_and_missing_job_containers_are_killed(self) -> None:
        client = FakeJavaClient(running=[RUNNING_ID])
        lister = FakeLister(
            [
                _container(RUNNING_ID),
                _container(TERMINAL_ID),
                _container(UNKNOWN_ID),
                _container(MISSING_ID),
            ]
        )
        killer = FakeKiller()

        stats = _run(
            reconcile_once(
                client=client, container_lister=lister, container_killer=killer
            )
        )

        assert stats == ReconcileStats(scanned=4, killed=3, skipped=1, errors=0)
        assert set(killer.calls) == {
            f"verbot-job-{TERMINAL_ID[:8]}",
            f"verbot-job-{UNKNOWN_ID[:8]}",
            f"verbot-job-{MISSING_ID[:8]}",
        }

    def test_empty_or_invalid_job_id_is_skipped(self) -> None:
        client = FakeJavaClient()
        lister = FakeLister(
            [
                _container("", name="verbot-job-empty"),
                _container("not-a-uuid", name="verbot-job-bad"),
                _container(RUNNING_ID[:-1], name="verbot-job-short"),
            ]
        )
        killer = FakeKiller()

        stats = _run(
            reconcile_once(
                client=client, container_lister=lister, container_killer=killer
            )
        )

        assert stats == ReconcileStats(scanned=3, killed=0, skipped=3, errors=0)
        assert killer.calls == []

    def test_container_without_verbot_name_is_skipped(self) -> None:
        client = FakeJavaClient()
        lister = FakeLister(
            [_container(MISSING_ID, name="other-container"), _container(MISSING_ID)]
        )
        killer = FakeKiller()

        stats = _run(
            reconcile_once(
                client=client, container_lister=lister, container_killer=killer
            )
        )

        assert stats.scanned == 2
        assert stats.killed == 1
        assert stats.skipped == 1
        assert killer.calls == [f"verbot-job-{MISSING_ID[:8]}"]

    def test_duplicate_container_names_are_killed_once(self) -> None:
        client = FakeJavaClient()
        lister = FakeLister([_container(MISSING_ID), _container(MISSING_ID)])
        killer = FakeKiller()

        stats = _run(
            reconcile_once(
                client=client, container_lister=lister, container_killer=killer
            )
        )

        assert stats.killed == 1
        assert stats.skipped == 1
        assert killer.calls == [f"verbot-job-{MISSING_ID[:8]}"]


# ---------------------------------------------------------------------------
# fail-open / 异常
# ---------------------------------------------------------------------------


class TestFailOpen:
    def test_java_list_failure_skips_round_without_kill(self) -> None:
        client = FakeJavaClient(errors={"running"})
        lister = FakeLister([_container(MISSING_ID)])
        killer = FakeKiller()

        stats = _run(
            reconcile_once(
                client=client, container_lister=lister, container_killer=killer
            )
        )

        assert stats.killed == 0
        assert stats.errors == 1
        assert lister.calls == 0
        assert killer.calls == []

    def test_java_cancel_list_failure_skips_whole_round(self) -> None:
        client = FakeJavaClient(extra_running=1, errors={"cancel_requested"})
        lister = FakeLister([_container(MISSING_ID)])
        killer = FakeKiller()

        stats = _run(
            reconcile_once(
                client=client, container_lister=lister, container_killer=killer
            )
        )

        assert stats.killed == 0
        assert stats.errors == 1
        assert killer.calls == []

    def test_active_list_at_contract_limit_skips_round(self) -> None:
        # 列表满 100 条可能被截断：无法证明集齐活跃集合 → 宁可跳过。
        client = FakeJavaClient(extra_running=ACTIVE_LIST_LIMIT)
        lister = FakeLister([_container(MISSING_ID)])
        killer = FakeKiller()

        stats = _run(
            reconcile_once(
                client=client, container_lister=lister, container_killer=killer
            )
        )

        assert stats.killed == 0
        assert stats.errors == 1
        assert lister.calls == 0
        assert killer.calls == []

    def test_container_lister_failure_does_not_raise(self) -> None:
        client = FakeJavaClient()
        lister = FakeLister(error=True)
        killer = FakeKiller()

        stats = _run(
            reconcile_once(
                client=client, container_lister=lister, container_killer=killer
            )
        )

        assert stats.scanned == 0
        assert stats.errors == 1
        assert killer.calls == []

    def test_kill_failure_counts_error_without_raise(self) -> None:
        client = FakeJavaClient()
        lister = FakeLister([_container(MISSING_ID)])
        killer = FakeKiller(ok=False)

        stats = _run(
            reconcile_once(
                client=client, container_lister=lister, container_killer=killer
            )
        )

        assert stats.killed == 0
        assert stats.errors == 1

    def test_kill_exception_counts_error_without_raise(self) -> None:
        client = FakeJavaClient()
        lister = FakeLister([_container(MISSING_ID)])
        killer = FakeKiller(raise_on={f"verbot-job-{MISSING_ID[:8]}"})

        stats = _run(
            reconcile_once(
                client=client, container_lister=lister, container_killer=killer
            )
        )

        assert stats.killed == 0
        assert stats.errors == 1

    def test_no_java_writeback_or_retry_is_attempted(self) -> None:
        client = FakeJavaClient()
        lister = FakeLister([_container(MISSING_ID)])
        killer = FakeKiller()

        _run(
            reconcile_once(
                client=client, container_lister=lister, container_killer=killer
            )
        )

        # FakeJavaClient 只有 list_jobs；若实现偷偷写 Java/重跑会 AttributeError。
        assert client.calls == [
            ("running", ACTIVE_LIST_LIMIT),
            ("cancel_requested", ACTIVE_LIST_LIMIT),
        ]


# ---------------------------------------------------------------------------
# containers 薄封装
# ---------------------------------------------------------------------------


class TestContainers:
    def test_parse_ps_output_ignores_bad_lines(self) -> None:
        output = (
            f"abc123\tverbot-job-one\t{RUNNING_ID}\n"
            "bad-line-without-tabs\n"
            f"def456\tverbot-job-two\t\n"
        )

        items = parse_ps_output(output)

        assert items == [
            ManagedContainer("abc123", "verbot-job-one", RUNNING_ID),
            ManagedContainer("def456", "verbot-job-two", ""),
        ]

    def test_list_uses_managed_label_filter(self, monkeypatch: pytest.MonkeyPatch) -> None:
        captured: dict = {}

        def fake_run(argv, **kwargs):
            captured["argv"] = list(argv)
            captured["kwargs"] = kwargs
            return SimpleNamespace(
                returncode=0,
                stdout=f"abc123\tverbot-job-one\t{RUNNING_ID}\n",
            )

        monkeypatch.setattr(
            containers_module.shutil, "which", lambda name: r"C:\docker.exe"
        )
        monkeypatch.setattr(containers_module.subprocess, "run", fake_run)

        items = list_managed_containers()

        assert items == [ManagedContainer("abc123", "verbot-job-one", RUNNING_ID)]
        assert captured["argv"][1:4] == ["ps", "-a", "--filter"]
        assert "label=verbot.managed=true" in captured["argv"]
        assert "verbot.job_id" in captured["argv"][captured["argv"].index("--format") + 1]
        assert captured["kwargs"]["timeout"] == containers_module.DOCKER_TIMEOUT_SECONDS

    def test_list_returns_empty_when_docker_missing(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        monkeypatch.setattr(containers_module.shutil, "which", lambda name: None)

        assert list_managed_containers() == []

    def test_list_returns_empty_on_timeout(self, monkeypatch: pytest.MonkeyPatch) -> None:
        def fake_run(argv, **kwargs):
            raise subprocess.TimeoutExpired(cmd=argv, timeout=1)

        monkeypatch.setattr(
            containers_module.shutil, "which", lambda name: r"C:\docker.exe"
        )
        monkeypatch.setattr(containers_module.subprocess, "run", fake_run)

        assert list_managed_containers() == []

    def test_list_returns_empty_on_nonzero(self, monkeypatch: pytest.MonkeyPatch) -> None:
        def fake_run(argv, **kwargs):
            return SimpleNamespace(returncode=1, stdout="")

        monkeypatch.setattr(
            containers_module.shutil, "which", lambda name: r"C:\docker.exe"
        )
        monkeypatch.setattr(containers_module.subprocess, "run", fake_run)

        assert list_managed_containers() == []

    def test_kill_success_and_failure(self, monkeypatch: pytest.MonkeyPatch) -> None:
        monkeypatch.setattr(
            containers_module.shutil, "which", lambda name: r"C:\docker.exe"
        )
        monkeypatch.setattr(
            containers_module.subprocess,
            "run",
            lambda argv, **kwargs: SimpleNamespace(returncode=0),
        )
        assert kill_container("verbot-job-one") is True

        monkeypatch.setattr(
            containers_module.subprocess,
            "run",
            lambda argv, **kwargs: SimpleNamespace(returncode=1),
        )
        assert kill_container("verbot-job-one") is False

    def test_kill_exception_and_invalid_name(self, monkeypatch: pytest.MonkeyPatch) -> None:
        calls: list[list[str]] = []

        def fake_run(argv, **kwargs):
            calls.append(list(argv))
            raise OSError("boom")

        monkeypatch.setattr(
            containers_module.shutil, "which", lambda name: r"C:\docker.exe"
        )
        monkeypatch.setattr(containers_module.subprocess, "run", fake_run)

        assert kill_container("other-container") is False
        assert calls == []
        assert kill_container("verbot-job-one") is False

    def test_is_managed_container_name(self) -> None:
        assert is_managed_container_name("verbot-job-abc123")
        assert is_managed_container_name("verbot-sbx-abc.def")
        assert not is_managed_container_name("")
        assert not is_managed_container_name("other-job-abc")
        assert not is_managed_container_name("verbot-" + "x" * 60)


# ---------------------------------------------------------------------------
# Manager 接线
# ---------------------------------------------------------------------------


class _EmptyClient:
    def __init__(self) -> None:
        self.calls: list[str] = []

    async def list_jobs(self, *, state: str = "queued", limit: int = 10):
        self.calls.append(state)
        return []


async def _wait_until(predicate, timeout: float = 3.0) -> None:
    deadline = time.monotonic() + timeout
    while not predicate():
        if time.monotonic() >= deadline:
            raise AssertionError("等待条件超时")
        await asyncio.sleep(0.01)


class TestManagerWiring:
    def test_start_reconciles_before_claim(
        self, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
    ) -> None:
        monkeypatch.setattr(settings, "harness_jobs_enabled", True)
        events: list[str] = []
        client = _EmptyClient()

        async def fake_reconcile():
            events.append("reconcile")
            return ReconcileStats(scanned=0)

        manager = JobManager(
            client=client,
            spool_root=tmp_path,
            claim_interval=0.01,
            reconcile=fake_reconcile,
        )

        async def scenario():
            assert await manager.start() is True
            await _wait_until(lambda: "queued" in client.calls)
            await manager.stop()

        _run(scenario())

        assert events == ["reconcile"]
        assert client.calls and client.calls[0] == "queued"

    def test_reconcile_exception_does_not_block_claim(
        self, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
    ) -> None:
        monkeypatch.setattr(settings, "harness_jobs_enabled", True)
        client = _EmptyClient()

        async def boom():
            raise RuntimeError("reconcile failed")

        manager = JobManager(
            client=client,
            spool_root=tmp_path,
            claim_interval=0.01,
            reconcile=boom,
        )

        async def scenario():
            assert await manager.start() is True
            await _wait_until(lambda: "queued" in client.calls)
            assert manager.running is True
            await manager.stop()

        _run(scenario())
        assert client.calls and client.calls[0] == "queued"

    def test_config_switch_enables_default_reconcile(
        self, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
    ) -> None:
        monkeypatch.setattr(settings, "harness_jobs_enabled", True)
        monkeypatch.setattr(settings, "harness_reconcile_enabled", True)
        monkeypatch.setattr(settings, "harness_reconcile_interval_seconds", 0)
        from app.jobs import reconciler as reconciler_module

        events: list[str] = []

        async def fake_reconcile():
            events.append("reconcile")
            return ReconcileStats()

        monkeypatch.setattr(reconciler_module, "reconcile_once", fake_reconcile)
        client = _EmptyClient()
        manager = JobManager(
            client=client, spool_root=tmp_path, claim_interval=0.01
        )

        async def scenario():
            assert await manager.start() is True
            await _wait_until(lambda: "queued" in client.calls)
            await manager.stop()

        _run(scenario())
        assert events == ["reconcile"]

    def test_reconcile_disabled_by_default(
        self, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
    ) -> None:
        monkeypatch.setattr(settings, "harness_jobs_enabled", True)
        monkeypatch.setattr(settings, "harness_reconcile_enabled", False)
        monkeypatch.setattr(settings, "harness_reconcile_interval_seconds", 0)
        client = _EmptyClient()
        manager = JobManager(
            client=client, spool_root=tmp_path, claim_interval=0.01
        )

        async def scenario():
            assert await manager.start() is True
            await _wait_until(lambda: "queued" in client.calls)
            await manager.stop()

        _run(scenario())
        assert client.calls and client.calls[0] == "queued"

    def test_periodic_reconcile_runs_and_stops(
        self, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
    ) -> None:
        monkeypatch.setattr(settings, "harness_jobs_enabled", True)
        calls: list[int] = []

        async def fake_reconcile():
            calls.append(len(calls))
            return ReconcileStats()

        manager = JobManager(
            client=_EmptyClient(),
            spool_root=tmp_path,
            claim_interval=0.01,
            reconcile=fake_reconcile,
            reconcile_interval=0.01,
        )

        async def scenario():
            assert await manager.start() is True
            await _wait_until(lambda: len(calls) >= 3)
            await manager.stop()
            stopped_at = len(calls)
            await asyncio.sleep(0.05)
            return stopped_at

        stopped_at = _run(scenario())
        assert stopped_at >= 3
        assert len(calls) == stopped_at

    def test_start_skipped_when_jobs_disabled(
        self, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
    ) -> None:
        monkeypatch.setattr(settings, "harness_jobs_enabled", False)
        called: list[bool] = []

        async def fake_reconcile():
            called.append(True)
            return ReconcileStats()

        manager = JobManager(
            client=_EmptyClient(), spool_root=tmp_path, reconcile=fake_reconcile
        )

        assert _run(manager.start()) is False
        assert called == []