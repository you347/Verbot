"""H3A-P2 单测：Job Manager（提交 / claim / 心跳 / 取消 / 超时 / 收口 / WS）。

覆盖卡片 ``doc/电子规划/ag/cards/H3A-P2-JOB-MANAGER.md`` 的 Manager 部分：

| 用例 | 证明 |
|---|---|
| ``TestSubmit`` | 开关关显式失败、上下文缺失、幂等键稳定、request.json 落盘/写失败回滚取消 |
| ``TestRunLifecycle`` | claim→running→succeeded；exit!=0→failed；request 缺失→failed/JOB_REQUEST_MISSING |
| ``TestRetryReplay`` | 人工重试复制原 payload；缺失/归属/run/timeout/hash 不一致均 fail-closed |
| ``TestCancel`` | cancel_requested→kill 确认→cancelled；kill 未确认→cancel_failed |
| ``TestTimeout`` | 超时 kill 确认→timed_out；未确认→unknown/KILL_UNCONFIRMED（不写 Java） |
| ``TestOutputEvents`` | seq 每 job/stream 单调、字段白名单、final 收口 |
| ``TestLoopResilience`` | claim 循环单次异常不杀死 loop（退避后继续） |
| ``TestWsFailure`` | send_to_user 异常只 WARN，不影响收口 |

fake 只替换客户端/runner/WS 外部 I/O；request.json 与 spool 路径走真实实现。

运行：
    cd ai-python
    py -3.14 -m pytest tests/test_harness_job_manager.py -v
"""

from __future__ import annotations

import asyncio
import sys
import threading
import time
from pathlib import Path
from types import SimpleNamespace

import pytest

AI_PYTHON_DIR = Path(__file__).resolve().parents[1]
if str(AI_PYTHON_DIR) not in sys.path:
    sys.path.insert(0, str(AI_PYTHON_DIR))

from app.core.config import settings  # noqa: E402
from app.jobs import manager as job_manager_module  # noqa: E402
from app.jobs.client import (  # noqa: E402
    HarnessJobClient,
    HarnessJobClientError,
    canonical_args_hash,
)
from app.jobs.context import ToolCallContext, clear_tool_call_context  # noqa: E402
from app.jobs.manager import (  # noqa: E402
    BackgroundSubmission,
    JobManager,
    build_request_document,
    read_request_document,
    submit_background_job,
    write_request_document,
)
from app.jobs.spool import job_spool_paths  # noqa: E402

JOB_ID = "3f2b8c1e-9d4a-4c6e-8b7a-1f0e2d3c4b5a"
ORIGINAL_JOB_ID = "7a1c9e2b-4d3f-4a8e-9c6b-2f1e0d3c4b5a"
RETRY_JOB_ID = "8b2d0f3c-5e4a-4b9f-8d7c-3a2f1e0d4c6b"
USER_ID = 7
TASK_ID = 42
RUN_ID = "run-h3a-p2"
TOOL_CALL_ID = "call-0001"
WORKER_ID = "worker-test-1"


# ---------------------------------------------------------------------------
# fake Java client / fake handle
# ---------------------------------------------------------------------------


def _claim_payload(**overrides) -> dict:
    # 账本里的 args_hash 默认与 _write_request 的默认 payload 对齐：
    # 普通执行路径也会拿它校验 request.json 完整性，占位 hash 会制造假的“参数不一致”。
    default_payload = overrides.pop("args_payload", {"source": "print(1)"})
    payload = {
        "job_id": JOB_ID,
        "state": "running",
        "worker_id": WORKER_ID,
        "fencing_token": "fence-1",
        "lease_expires_at": "2099-01-01T00:00:00.000Z",
        "attempt_no": 1,
        "task_id": TASK_ID,
        "user_id": USER_ID,
        "run_id": RUN_ID,
        "retry_of_job_id": None,
        "retry_depth": 0,
        "tool": "code_exec",
        "args_hash": canonical_args_hash(default_payload),
        "args_preview": "code_exec",
        "timeout_seconds": 5,
        "spool_ref": f"{USER_ID}/{TASK_ID}/{JOB_ID}",
    }
    payload.update(overrides)
    return payload


class FakeClient:
    """记录调用并按需返回；不触网。"""

    def __init__(
        self,
        *,
        create_state: str = "queued",
        queued: list[dict] | None = None,
        claim_payload: dict | None = None,
        heartbeat_states: list[str] | None = None,
        list_errors: int = 0,
        claim_error: HarnessJobClientError | None = None,
    ) -> None:
        self.create_state = create_state
        self.queued = list(queued or [])
        self.claim_payload_data = claim_payload or _claim_payload()
        self.heartbeat_states = list(heartbeat_states or [])
        self.list_errors = list_errors
        self.claim_error = claim_error
        self.created: list[dict] = []
        self.claims: list[dict] = []
        self.heartbeats: list[dict] = []
        self.results: list[dict] = []
        self.cancels: list[dict] = []

    async def create_job(self, **kwargs):
        self.created.append(dict(kwargs))
        return {
            "job_id": JOB_ID,
            "state": self.create_state,
            "user_id": USER_ID,
            "task_id": TASK_ID,
            "run_id": RUN_ID,
            "timeout_seconds": kwargs.get("timeout_seconds"),
        }

    async def list_jobs(self, *, state="queued", limit=10):
        self.list_calls = getattr(self, "list_calls", 0) + 1
        if self.list_errors > 0:
            self.list_errors -= 1
            raise HarnessJobClientError("boom", retriable=True)
        return [dict(job) for job in self.queued]

    async def claim_job(self, job_id, *, worker_id, max_attempts=None):
        self.claims.append(
            {"job_id": job_id, "worker_id": worker_id, "max_attempts": max_attempts}
        )
        if self.claim_error is not None:
            raise self.claim_error
        # 模拟 Java 状态迁移：claim 成功后该 Job 不再出现在 queued 列表。
        self.queued = [job for job in self.queued if job.get("job_id") != job_id]
        return dict(self.claim_payload_data)

    async def heartbeat(self, job_id, **kwargs):
        self.heartbeats.append({"job_id": job_id, **kwargs})
        state = self.heartbeat_states.pop(0) if self.heartbeat_states else "running"
        return {"state": state, "lease_expires_at": "2099-01-01T00:00:00.000Z"}

    async def report_result(self, job_id, **kwargs):
        self.results.append({"job_id": job_id, **kwargs})
        return {
            "job_id": job_id,
            "state": kwargs.get("state"),
            "exit_code": kwargs.get("exit_code"),
        }

    async def confirm_cancel(self, job_id, **kwargs):
        self.cancels.append({"job_id": job_id, **kwargs})
        return {
            "job_id": job_id,
            "state": "cancelled" if kwargs.get("confirmed") else "cancel_failed",
            "confirmed": bool(kwargs.get("confirmed")),
        }


class _CreatedFlagClient(FakeClient):
    """在 create 响应里带 ``created`` 标记（模拟升级后的 Java 内部接口）。"""

    def __init__(self, *, created_flag: bool, state: str = "queued") -> None:
        super().__init__(create_state=state)
        self.created_flag = created_flag

    async def create_job(self, **kwargs):
        data = await super().create_job(**kwargs)
        data["created"] = self.created_flag
        return data


class FakeHandle:
    """runner ``StreamingJobHandle`` 的最小替身（wait/kill/字节计数）。"""

    def __init__(
        self,
        *,
        exit_code: int = 0,
        kill_ok: bool = True,
        wait_timeout_first: bool = False,
        stdout_bytes: int = 5,
        stderr_bytes: int = 0,
        truncated: bool = False,
    ) -> None:
        self.container_name = "verbot-job-deadbeef0001"
        self.exit_code = exit_code
        self.kill_ok = kill_ok
        self.wait_timeout_first = wait_timeout_first
        self._returned_timeout = False
        self.stdout_bytes = stdout_bytes
        self.stderr_bytes = stderr_bytes
        self.truncated = truncated
        self.wait_calls: list[float | None] = []
        self.kill_calls = 0

    def _result(self, *, exit_code, error_message=None):
        return SimpleNamespace(
            exit_code=exit_code,
            error_message=error_message,
            truncated=self.truncated,
            stdout_bytes=self.stdout_bytes,
            stderr_bytes=self.stderr_bytes,
        )

    def wait(self, timeout=None):
        self.wait_calls.append(timeout)
        if self.wait_timeout_first and not self._returned_timeout:
            self._returned_timeout = True
            return self._result(
                exit_code=None, error_message=job_manager_module.WAIT_TIMEOUT_MARKER
            )
        return self._result(exit_code=self.exit_code)

    def kill(self):
        self.kill_calls += 1
        return self.kill_ok


class BlockingHandle(FakeHandle):
    """wait 阻塞到 kill 释放：用于验证心跳取消与主 wait 的竞态收口。"""

    def __init__(self, **kwargs) -> None:
        super().__init__(**kwargs)
        self._released = threading.Event()

    def wait(self, timeout=None):
        self.wait_calls.append(timeout)
        self._released.wait(timeout if timeout is not None else None)
        return self._result(exit_code=self.exit_code)

    def kill(self):
        self.kill_calls += 1
        if self.kill_ok:
            self._released.set()
        return self.kill_ok


def _context(**overrides) -> ToolCallContext:
    values = {
        "user_id": USER_ID,
        "task_id": TASK_ID,
        "run_id": RUN_ID,
        "tool_call_id": TOOL_CALL_ID,
        "step_order": 1,
    }
    values.update(overrides)
    return ToolCallContext(**values)


def _enable(monkeypatch: pytest.MonkeyPatch, spool: Path) -> None:
    spool.mkdir(parents=True, exist_ok=True)
    monkeypatch.setattr(settings, "harness_jobs_enabled", True)
    monkeypatch.setattr(settings, "harness_spool_dir", str(spool))
    monkeypatch.setattr(settings, "harness_background_default_timeout_seconds", 900)
    monkeypatch.setattr(settings, "harness_background_max_timeout_seconds", 3600)


def _write_request(
    spool: Path,
    *,
    job_id: str = JOB_ID,
    tool: str = "code_exec",
    payload: dict | None = None,
    timeout_s: int = 5,
    user_id: int = USER_ID,
    task_id: int = TASK_ID,
    run_id: str | None = RUN_ID,
) -> dict:
    paths = job_spool_paths(spool, user_id=user_id, task_id=task_id, job_id=job_id)
    document = build_request_document(
        job_id=job_id,
        tool=tool,
        payload=payload or {"source": "print(1)"},
        timeout_s=timeout_s,
        user_id=user_id,
        task_id=task_id,
        run_id=run_id,
    )
    write_request_document(paths.request, document)
    return document


def _statuses(events: list[tuple[int, dict]]) -> list[str]:
    return [
        str(message.get("data", {}).get("state"))
        for _uid, message in events
        if message.get("type") == "job_status"
    ]


def _manager(
    client: FakeClient,
    start_job,
    collector: list[tuple[int, dict]],
    spool: Path,
    **kwargs,
):
    async def _sender(user_id, message):
        collector.append((user_id, message))
        return 1

    return JobManager(
        client=client,
        start_job=start_job,
        ws_sender=_sender,
        spool_root=spool,
        worker_id=WORKER_ID,
        heartbeat_seconds=kwargs.pop("heartbeat_seconds", 0.01),
        claim_interval=kwargs.pop("claim_interval", 0.01),
        **kwargs,
    )


async def _claim_and_wait(manager: JobManager) -> None:
    manager._loop = asyncio.get_running_loop()
    await manager._claim_once()
    await manager.wait_idle()


# ---------------------------------------------------------------------------
# 提交
# ---------------------------------------------------------------------------


class TestSubmit:
    def test_disabled_switch_returns_explicit_failure(
        self, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
    ) -> None:
        monkeypatch.setattr(settings, "harness_jobs_enabled", False)
        client = FakeClient()

        result = asyncio.run(
            submit_background_job(
                tool="code_exec",
                payload={"source": "print(1)"},
                client=client,
                context=_context(),
                spool_root=tmp_path / "spool",
            )
        )

        assert result.ok is False
        assert result.error_code == "harness_jobs_disabled"
        assert client.created == []
        assert "同步" in result.message

    def test_context_missing_fails_without_create(
        self, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
    ) -> None:
        _enable(monkeypatch, tmp_path / "spool")
        client = FakeClient()

        result = asyncio.run(
            submit_background_job(
                tool="code_exec",
                payload={"source": "print(1)"},
                client=client,
                context=_context(tool_call_id=""),
            )
        )

        assert result.ok is False
        assert result.error_code == "background_context_missing"
        assert client.created == []

    def test_idempotency_key_is_stable(
        self, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
    ) -> None:
        spool = tmp_path / "spool"
        _enable(monkeypatch, spool)
        client = FakeClient()
        context = _context()

        first = asyncio.run(
            submit_background_job(
                tool="code_exec",
                payload={"source": "print(1)", "workspace_path": None},
                client=client,
                context=context,
            )
        )
        second = asyncio.run(
            submit_background_job(
                tool="code_exec",
                payload={"source": "print(1)", "workspace_path": None},
                client=client,
                context=context,
            )
        )

        assert first.ok and second.ok
        key_a = client.created[0]["idempotency_key"]
        key_b = client.created[1]["idempotency_key"]
        assert key_a == key_b
        assert len(key_a) == 64 and key_a == key_a.lower()
        assert client.created[0]["args_hash"] == client.created[1]["args_hash"]
        paths = job_spool_paths(spool, user_id=USER_ID, task_id=TASK_ID, job_id=JOB_ID)
        document = read_request_document(paths.request)
        assert document is not None
        assert document["payload"]["source"] == "print(1)"
        assert document["tool"] == "code_exec"

    def test_created_flag_distinguishes_new_job_from_idempotent_hit(
        self, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
    ) -> None:
        """H2-03 / L2：Java 返回 created=false 时文案不得声称「命令已提交」。"""
        spool = tmp_path / "spool"
        _enable(monkeypatch, spool)

        fresh = asyncio.run(
            submit_background_job(
                tool="code_exec",
                payload={"source": "print(1)"},
                client=_CreatedFlagClient(created_flag=True),
                context=_context(),
            )
        )
        dedup = asyncio.run(
            submit_background_job(
                tool="code_exec",
                payload={"source": "print(1)"},
                client=_CreatedFlagClient(created_flag=False, state="succeeded"),
                context=_context(),
            )
        )

        assert fresh.ok and dedup.ok
        assert fresh.message == "命令已提交后台执行"
        assert "此前已提交" in dedup.message
        assert "命令已提交" not in dedup.message
        assert dedup.state == "succeeded"

    def test_timeout_is_clamped_to_max(
        self, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
    ) -> None:
        spool = tmp_path / "spool"
        _enable(monkeypatch, spool)
        client = FakeClient()

        result = asyncio.run(
            submit_background_job(
                tool="shell_exec",
                payload={"command": "sleep 1", "workspace_path": None},
                timeout_s=99999,
                client=client,
                context=_context(),
            )
        )

        assert result.ok is True
        assert client.created[0]["timeout_seconds"] == 3600
        paths = job_spool_paths(spool, user_id=USER_ID, task_id=TASK_ID, job_id=JOB_ID)
        document = read_request_document(paths.request)
        assert document is not None and document["timeout_s"] == 3600

    def test_request_write_failure_rolls_back_job(
        self, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
    ) -> None:
        spool = tmp_path / "spool"
        _enable(monkeypatch, spool)
        client = FakeClient()

        def _boom(path, document):
            raise OSError("disk full")

        monkeypatch.setattr(job_manager_module, "write_request_document", _boom)

        result = asyncio.run(
            submit_background_job(
                tool="code_exec",
                payload={"source": "print(1)"},
                client=client,
                context=_context(),
            )
        )

        assert result.ok is False
        assert result.error_code == "job_request_write_failed"
        assert len(client.claims) == 1
        assert client.results and client.results[0]["state"] == "cancelled"
        assert client.results[0]["error_code"] == "JOB_REQUEST_WRITE_FAILED"

    def test_spool_unavailable_fails_closed(
        self, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
    ) -> None:
        monkeypatch.setattr(settings, "harness_jobs_enabled", True)
        monkeypatch.setattr(settings, "harness_spool_dir", str(tmp_path / "missing"))
        client = FakeClient()

        result = asyncio.run(
            submit_background_job(
                tool="code_exec",
                payload={"source": "print(1)"},
                client=client,
                context=_context(),
            )
        )

        assert result.ok is False
        assert result.error_code == "harness_spool_unavailable"
        assert client.created == []


class TestClaimRetryFields:
    def test_claim_preserves_retry_fields(self, monkeypatch: pytest.MonkeyPatch) -> None:
        client = HarnessJobClient(base_url="http://java.invalid")
        payload = _claim_payload(retry_of_job_id=ORIGINAL_JOB_ID, retry_depth=2)

        async def _request(*args, **kwargs):
            return payload

        monkeypatch.setattr(client, "_request", _request)

        result = asyncio.run(client.claim_job(RETRY_JOB_ID, worker_id=WORKER_ID))

        assert result["retry_of_job_id"] == ORIGINAL_JOB_ID
        assert result["retry_depth"] == 2

    def test_claim_accepts_legacy_payload_without_retry_fields(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        client = HarnessJobClient(base_url="http://java.invalid")
        payload = _claim_payload()
        payload.pop("retry_of_job_id")
        payload.pop("retry_depth")

        async def _request(*args, **kwargs):
            return payload

        monkeypatch.setattr(client, "_request", _request)

        result = asyncio.run(client.claim_job(JOB_ID, worker_id=WORKER_ID))

        assert result["job_id"] == JOB_ID

    @pytest.mark.parametrize(
        ("overrides", "marker"),
        [
            ({"retry_of_job_id": "../escape"}, "retry_of_job_id"),
            ({"retry_of_job_id": 123}, "retry_of_job_id"),
            ({"retry_depth": -1}, "retry_depth"),
            ({"retry_depth": 4}, "retry_depth"),
            ({"retry_depth": True}, "retry_depth"),
        ],
    )
    def test_claim_rejects_invalid_retry_fields(
        self,
        monkeypatch: pytest.MonkeyPatch,
        overrides: dict,
        marker: str,
    ) -> None:
        client = HarnessJobClient(base_url="http://java.invalid")
        payload = _claim_payload(**overrides)

        async def _request(*args, **kwargs):
            return payload

        monkeypatch.setattr(client, "_request", _request)

        with pytest.raises(HarnessJobClientError, match=marker):
            asyncio.run(client.claim_job(JOB_ID, worker_id=WORKER_ID))


# ---------------------------------------------------------------------------
# claim → running → 终态
# ---------------------------------------------------------------------------


class TestJobStatusRetryMetadata:
    """H2-03 / L3：job_status 必须把 claim 里的重试链原样带出去。"""

    def test_job_status_includes_retry_chain(
        self, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
    ) -> None:
        spool = tmp_path / "spool"
        _enable(monkeypatch, spool)
        events: list[tuple[int, dict]] = []
        manager = _manager(FakeClient(), lambda spec: FakeHandle(), events, spool)
        active = SimpleNamespace(
            job_id=RETRY_JOB_ID,
            task_id=TASK_ID,
            user_id=USER_ID,
            handle=None,
            claim=_claim_payload(retry_of_job_id=ORIGINAL_JOB_ID, retry_depth=2),
        )

        asyncio.run(manager._send_status(active, "running"))

        data = events[-1][1]["data"]
        assert data["job_id"] == RETRY_JOB_ID
        assert data["retry_of_job_id"] == ORIGINAL_JOB_ID
        assert data["retry_depth"] == 2

    def test_job_status_without_retry_fields_falls_back_to_first_run(
        self, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
    ) -> None:
        """旧 Java 响应缺 retry 字段时：按首跑处理，不抛异常、不瞎编来源。"""
        spool = tmp_path / "spool"
        _enable(monkeypatch, spool)
        events: list[tuple[int, dict]] = []
        manager = _manager(FakeClient(), lambda spec: FakeHandle(), events, spool)
        claim = _claim_payload()
        claim.pop("retry_of_job_id", None)
        claim.pop("retry_depth", None)
        claim["retry_depth"] = "bad"  # 脏值也必须兜底成 0
        active = SimpleNamespace(
            job_id=JOB_ID, task_id=TASK_ID, user_id=USER_ID, handle=None, claim=claim
        )

        asyncio.run(manager._send_status(active, "running"))

        data = events[-1][1]["data"]
        assert data["retry_of_job_id"] is None
        assert data["retry_depth"] == 0


class TestRunLifecycle:
    def test_claim_running_succeeded(
        self, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
    ) -> None:
        spool = tmp_path / "spool"
        _enable(monkeypatch, spool)
        _write_request(spool, timeout_s=5)
        client = FakeClient(queued=[{"job_id": JOB_ID, "state": "queued"}])
        handle = FakeHandle(exit_code=0, stdout_bytes=5)
        events: list[tuple[int, dict]] = []
        started: list[object] = []

        manager = _manager(
            client, lambda spec: (started.append(spec), handle)[1], events, spool
        )

        async def _scenario():
            manager._loop = asyncio.get_running_loop()
            claimed = await manager._claim_once()
            await manager.wait_idle()
            return claimed

        claimed = asyncio.run(_scenario())

        assert claimed == 1
        assert len(started) == 1
        spec = started[0]
        assert spec.job_id == JOB_ID and spec.task_id == TASK_ID and spec.user_id == USER_ID
        assert spec.timeout_s == 5
        assert _statuses(events) == ["running", "succeeded"]
        assert client.results[-1]["state"] == "succeeded"
        assert client.results[-1]["exit_code"] == 0
        assert client.results[-1]["spool_ref"] == f"{USER_ID}/{TASK_ID}/{JOB_ID}"
        status_data = events[-1][1]["data"]
        assert status_data["job_id"] == JOB_ID
        assert status_data["task_id"] == TASK_ID
        assert status_data["stdout_bytes"] == 5
        # H2-03 / L3：首跑不带重试来源，但字段必须存在（前端类型稳定）
        assert status_data["retry_of_job_id"] is None
        assert status_data["retry_depth"] == 0
        assert events[-1][0] == USER_ID

    def test_nonzero_exit_reports_failed(
        self, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
    ) -> None:
        spool = tmp_path / "spool"
        _enable(monkeypatch, spool)
        _write_request(spool, timeout_s=5)
        client = FakeClient(queued=[{"job_id": JOB_ID}])
        handle = FakeHandle(exit_code=3, stdout_bytes=2, stderr_bytes=4)
        events: list[tuple[int, dict]] = []
        manager = _manager(client, lambda spec: handle, events, spool)

        async def _scenario():
            manager._loop = asyncio.get_running_loop()
            await manager._claim_once()
            await manager.wait_idle()

        asyncio.run(_scenario())

        assert _statuses(events) == ["running", "failed"]
        assert client.results[-1]["state"] == "failed"
        assert client.results[-1]["exit_code"] == 3
        assert client.results[-1]["error_message"] == "进程退出码 3"
        assert client.results[-1]["stderr_bytes"] == 4

    def test_missing_request_reports_failed_without_start(
        self, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
    ) -> None:
        spool = tmp_path / "spool"
        _enable(monkeypatch, spool)
        client = FakeClient(queued=[{"job_id": JOB_ID}])
        handle = FakeHandle()
        events: list[tuple[int, dict]] = []
        started: list[object] = []
        manager = _manager(
            client, lambda spec: (started.append(spec), handle)[1], events, spool
        )

        async def _scenario():
            manager._loop = asyncio.get_running_loop()
            await manager._claim_once()
            await manager.wait_idle()

        asyncio.run(_scenario())

        assert started == []
        assert client.results[-1]["state"] == "failed"
        assert client.results[-1]["error_code"] == "JOB_REQUEST_MISSING"
        assert _statuses(events) == ["failed"]
        assert events[-1][1]["data"]["error_code"] == "JOB_REQUEST_MISSING"

    def test_start_failure_reports_failed(
        self, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
    ) -> None:
        spool = tmp_path / "spool"
        _enable(monkeypatch, spool)
        _write_request(spool, timeout_s=5)
        client = FakeClient(queued=[{"job_id": JOB_ID}])

        def _fail(_spec):
            raise RuntimeError("docker down")

        events: list[tuple[int, dict]] = []
        manager = _manager(client, _fail, events, spool)

        async def _scenario():
            manager._loop = asyncio.get_running_loop()
            await manager._claim_once()
            await manager.wait_idle()

        asyncio.run(_scenario())

        assert client.results[-1]["state"] == "failed"
        assert client.results[-1]["error_code"] == "JOB_START_FAILED"
        assert "docker down" not in (client.results[-1]["error_message"] or "")


# ---------------------------------------------------------------------------
# 人工重试：复制原 request.json，绝不猜参数
# ---------------------------------------------------------------------------


class TestRetryReplay:
    @staticmethod
    def _client(payload: dict, **claim_overrides) -> FakeClient:
        claim = _claim_payload(
            job_id=RETRY_JOB_ID,
            retry_of_job_id=ORIGINAL_JOB_ID,
            retry_depth=1,
            args_hash=canonical_args_hash(payload),
            spool_ref=f"{USER_ID}/{TASK_ID}/{RETRY_JOB_ID}",
        )
        claim.update(claim_overrides)
        return FakeClient(
            queued=[{"job_id": RETRY_JOB_ID, "state": "queued"}],
            claim_payload=claim,
        )

    @staticmethod
    def _assert_failed(
        client: FakeClient,
        started: list[object],
        events: list[tuple[int, dict]],
        error_code: str,
    ) -> None:
        assert started == []
        assert len(client.claims) == 1  # 不自动重试
        assert len(client.results) == 1
        assert client.results[0]["state"] == "failed"
        assert client.results[0]["error_code"] == error_code
        assert _statuses(events) == ["failed"]
        assert events[-1][1]["data"]["error_code"] == error_code

    def test_success_copies_payload_and_updates_request_identity(
        self, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
    ) -> None:
        spool = tmp_path / "spool"
        _enable(monkeypatch, spool)
        payload = {
            "source": "print('original')",
            "workspace_path": None,
            "env": {"GREETING": "你好"},
            "options": [1, {"enabled": True}],
        }
        original_paths = job_spool_paths(
            spool, user_id=USER_ID, task_id=TASK_ID, job_id=ORIGINAL_JOB_ID
        )
        original = _write_request(
            spool, job_id=ORIGINAL_JOB_ID, payload=payload, timeout_s=5
        )
        original["created_at"] = "2000-01-01T00:00:00.000Z"
        write_request_document(original_paths.request, original)
        client = self._client(payload)
        handle = FakeHandle(exit_code=0)
        events: list[tuple[int, dict]] = []
        started: list[object] = []
        manager = _manager(
            client, lambda spec: (started.append(spec), handle)[1], events, spool
        )

        asyncio.run(_claim_and_wait(manager))

        assert len(started) == 1
        spec = started[0]
        assert spec.job_id == RETRY_JOB_ID
        assert spec.payload == payload
        assert spec.timeout_s == 5
        replayed = read_request_document(
            job_spool_paths(
                spool, user_id=USER_ID, task_id=TASK_ID, job_id=RETRY_JOB_ID
            ).request
        )
        assert replayed is not None
        assert replayed["job_id"] == RETRY_JOB_ID
        assert replayed["payload"] == payload
        assert replayed["created_at"] != original["created_at"]
        assert read_request_document(original_paths.request) == original
        assert client.results[-1]["state"] == "succeeded"
        assert client.results[-1]["spool_ref"] == f"{USER_ID}/{TASK_ID}/{RETRY_JOB_ID}"
        assert _statuses(events) == ["running", "succeeded"]
        assert len(client.claims) == 1

    def test_missing_original_request_fails_without_start(
        self, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
    ) -> None:
        spool = tmp_path / "spool"
        _enable(monkeypatch, spool)
        client = self._client({"source": "print(1)"})
        events: list[tuple[int, dict]] = []
        started: list[object] = []
        manager = _manager(
            client, lambda spec: (started.append(spec), FakeHandle())[1], events, spool
        )

        asyncio.run(_claim_and_wait(manager))

        self._assert_failed(client, started, events, "JOB_RETRY_REQUEST_MISSING")
        retry_paths = job_spool_paths(
            spool, user_id=USER_ID, task_id=TASK_ID, job_id=RETRY_JOB_ID
        )
        assert not retry_paths.request.exists()

    def test_args_hash_mismatch_fails_without_start(
        self, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
    ) -> None:
        spool = tmp_path / "spool"
        _enable(monkeypatch, spool)
        _write_request(spool, job_id=ORIGINAL_JOB_ID, payload={"source": "print(1)"})
        client = self._client({"source": "print(1)"}, args_hash="f" * 64)
        events: list[tuple[int, dict]] = []
        started: list[object] = []
        manager = _manager(
            client, lambda spec: (started.append(spec), FakeHandle())[1], events, spool
        )

        asyncio.run(_claim_and_wait(manager))

        self._assert_failed(client, started, events, "JOB_RETRY_MISMATCH")

    def test_timeout_config_divergence_replays_with_claim_effective_timeout(
        self, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
    ) -> None:
        """M3 核心用例：Java 上限(1800) 小于 Python 上限(3600) 时必须仍可重放。

        原 request.json 保留提交时的 Python effective 值 3600，claim 返回 Java
        钳制后的 1800。精确相等比较会 100% 失败；修复后应成功重放，并把新
        request.json 写成 claim 的 1800（权威口径，不再二次钳制）。
        """
        spool = tmp_path / "spool"
        _enable(monkeypatch, spool)  # Python 上限仍为 3600，与 Java 侧分叉
        payload = {"source": "print('slow')"}
        original = _write_request(
            spool, job_id=ORIGINAL_JOB_ID, payload=payload, timeout_s=3600
        )
        client = self._client(payload, timeout_seconds=1800)
        # 显式证明这就是「旧代码必败」的分叉组合：原文档 3600 != claim 1800。
        assert original["timeout_s"] == 3600
        assert client.claim_payload_data["timeout_seconds"] == 1800
        events: list[tuple[int, dict]] = []
        started: list[object] = []
        manager = _manager(
            client, lambda spec: (started.append(spec), FakeHandle())[1], events, spool
        )

        asyncio.run(_claim_and_wait(manager))

        assert len(started) == 1
        spec = started[0]
        assert spec.timeout_s == 1800
        assert client.results[-1]["state"] == "succeeded"
        retry_paths = job_spool_paths(
            spool, user_id=USER_ID, task_id=TASK_ID, job_id=RETRY_JOB_ID
        )
        replayed = read_request_document(retry_paths.request)
        assert replayed is not None
        assert replayed["timeout_s"] == 1800

    @pytest.mark.parametrize(
        "document_timeout",
        [999999, 3601, 0, -5, None, "1800", True],
        ids=["far-above-cap", "above-cap", "zero", "negative", "none", "string", "bool"],
    )
    def test_tampered_timeout_fails_closed(
        self,
        monkeypatch: pytest.MonkeyPatch,
        tmp_path: Path,
        document_timeout: object,
    ) -> None:
        """超出 Python 上限、非正整数或类型非法 → 不可调和，仍 fail-closed。"""
        spool = tmp_path / "spool"
        _enable(monkeypatch, spool)
        payload = {"source": "print(1)"}
        paths = job_spool_paths(
            spool, user_id=USER_ID, task_id=TASK_ID, job_id=ORIGINAL_JOB_ID
        )
        document = build_request_document(
            job_id=ORIGINAL_JOB_ID,
            tool="code_exec",
            payload=payload,
            timeout_s=5,
            user_id=USER_ID,
            task_id=TASK_ID,
            run_id=RUN_ID,
        )
        document["timeout_s"] = document_timeout
        write_request_document(paths.request, document)
        client = self._client(payload, timeout_seconds=1800)
        events: list[tuple[int, dict]] = []
        started: list[object] = []
        manager = _manager(
            client, lambda spec: (started.append(spec), FakeHandle())[1], events, spool
        )

        asyncio.run(_claim_and_wait(manager))

        self._assert_failed(client, started, events, "JOB_RETRY_MISMATCH")

    def test_timeout_below_claim_fails_closed(
        self, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
    ) -> None:
        """文档 timeout 小于 claim：Java 从不放大超时，只可能是篡改。"""
        spool = tmp_path / "spool"
        _enable(monkeypatch, spool)
        payload = {"source": "print(1)"}
        _write_request(
            spool, job_id=ORIGINAL_JOB_ID, payload=payload, timeout_s=4
        )
        client = self._client(payload, timeout_seconds=5)
        events: list[tuple[int, dict]] = []
        started: list[object] = []
        manager = _manager(
            client, lambda spec: (started.append(spec), FakeHandle())[1], events, spool
        )

        asyncio.run(_claim_and_wait(manager))

        self._assert_failed(client, started, events, "JOB_RETRY_MISMATCH")

    @pytest.mark.parametrize(
        "overrides",
        [
            {"job_id": JOB_ID},
            {"task_id": TASK_ID + 1},
            {"user_id": USER_ID + 1},
            {"run_id": "another-run"},
            # 4 < claim 的 5：Java 只向下钳制，比 claim 更小的文档值不可能来自钳制，
            # 属于真实篡改。向上钳制（如 6 → 5）的配置分叉由上方专用用例覆盖。
            {"timeout_s": 4},
        ],
        ids=["job-id", "task-id", "user-id", "run-id", "timeout"],
    )
    def test_document_metadata_mismatch_fails_without_start(
        self,
        monkeypatch: pytest.MonkeyPatch,
        tmp_path: Path,
        overrides: dict,
    ) -> None:
        spool = tmp_path / "spool"
        _enable(monkeypatch, spool)
        payload = {"source": "print(1)"}
        paths = job_spool_paths(
            spool, user_id=USER_ID, task_id=TASK_ID, job_id=ORIGINAL_JOB_ID
        )
        document = build_request_document(
            job_id=ORIGINAL_JOB_ID,
            tool="code_exec",
            payload=payload,
            timeout_s=5,
            user_id=USER_ID,
            task_id=TASK_ID,
            run_id=RUN_ID,
        )
        document.update(overrides)
        write_request_document(paths.request, document)
        client = self._client(payload)
        events: list[tuple[int, dict]] = []
        started: list[object] = []
        manager = _manager(
            client, lambda spec: (started.append(spec), FakeHandle())[1], events, spool
        )

        asyncio.run(_claim_and_wait(manager))

        self._assert_failed(client, started, events, "JOB_RETRY_MISMATCH")

    def test_tool_mismatch_fails_without_start(
        self, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
    ) -> None:
        spool = tmp_path / "spool"
        _enable(monkeypatch, spool)
        payload = {"command": "echo original"}
        _write_request(
            spool,
            job_id=ORIGINAL_JOB_ID,
            tool="shell_exec",
            payload=payload,
            timeout_s=5,
        )
        client = self._client(payload, tool="code_exec")
        events: list[tuple[int, dict]] = []
        started: list[object] = []
        manager = _manager(
            client, lambda spec: (started.append(spec), FakeHandle())[1], events, spool
        )

        asyncio.run(_claim_and_wait(manager))

        self._assert_failed(client, started, events, "JOB_RETRY_MISMATCH")

    def test_ordinary_job_keeps_existing_request_and_hash_behavior(
        self, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
    ) -> None:
        spool = tmp_path / "spool"
        _enable(monkeypatch, spool)
        original = _write_request(spool, timeout_s=5)
        client = FakeClient(queued=[{"job_id": JOB_ID}])  # 普通 claim：无重试指向
        events: list[tuple[int, dict]] = []
        started: list[object] = []
        manager = _manager(
            client, lambda spec: (started.append(spec), FakeHandle())[1], events, spool
        )

        asyncio.run(_claim_and_wait(manager))

        assert len(started) == 1
        assert client.results[-1]["state"] == "succeeded"
        paths = job_spool_paths(spool, user_id=USER_ID, task_id=TASK_ID, job_id=JOB_ID)
        assert read_request_document(paths.request) == original


class TestTimeoutReconcile:
    """M3：timeout 校验以 claim 的 effective timeout 为权威，只容忍钳制差异。"""

    @pytest.mark.parametrize(
        ("document_timeout", "claim_timeout", "expected"),
        [
            (5, 5, True),
            (3600, 1800, True),  # 两侧上限分叉：Python 3600 / Java 1800
            (3600, 3599, True),
            (4, 5, False),  # Java 只向下钳制，文档更小必为篡改
            (999999, 1800, False),
            (999999, 3600, False),  # 合法文档绝不会超过 Python 上限
            (0, 1800, False),
            (-5, 1800, False),
            (None, 1800, False),
            (1800, None, False),
            (True, 1800, False),  # bool 不是合法整数
            ("1800", 1800, False),
        ],
        ids=[
            "equal",
            "config-divergence",
            "small-divergence",
            "below-claim",
            "far-above-cap",
            "above-cap-at-claim-cap",
            "zero",
            "negative",
            "document-none",
            "claim-none",
            "bool",
            "string",
        ],
    )
    def test_reconcilable(
        self, document_timeout: object, claim_timeout: object, expected: bool
    ) -> None:
        assert (
            job_manager_module._timeouts_reconcilable(document_timeout, claim_timeout)
            is expected
        )


# ---------------------------------------------------------------------------
# 取消
# ---------------------------------------------------------------------------


class TestCancel:
    def _prepare(self, monkeypatch, tmp_path, *, kill_ok: bool):
        spool = tmp_path / "spool"
        _enable(monkeypatch, spool)
        _write_request(spool, timeout_s=5)
        client = FakeClient(heartbeat_states=["cancel_requested"])
        handle = FakeHandle(exit_code=137, kill_ok=kill_ok)
        events: list[tuple[int, dict]] = []
        manager = _manager(client, lambda spec: handle, events, spool)
        return spool, client, handle, events, manager

    def test_cancel_requested_kills_and_confirms(
        self, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
    ) -> None:
        spool, client, handle, events, manager = self._prepare(
            monkeypatch, tmp_path, kill_ok=True
        )

        async def _scenario():
            manager._loop = asyncio.get_running_loop()
            active = manager._build_active(_claim_payload())
            active.handle = handle
            task = asyncio.create_task(manager._heartbeat_loop(active))
            for _ in range(200):
                if active.terminal_state is not None:
                    break
                await asyncio.sleep(0.005)
            task.cancel()
            try:
                await task
            except asyncio.CancelledError:
                pass
            return active

        active = asyncio.run(_scenario())

        assert handle.kill_calls == 1
        assert client.cancels and client.cancels[0]["confirmed"] is True
        assert active.terminal_state == "cancelled"
        assert _statuses(events) == ["cancelled"]
        assert client.results == []  # 取消走 cancel 端点，不再回写 result

    def test_heartbeat_cancel_wins_over_normal_finish(
        self, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
    ) -> None:
        """心跳先观察到 cancel_requested 时，主 wait 不得抢先上报 succeeded/failed。"""
        spool = tmp_path / "spool"
        _enable(monkeypatch, spool)
        _write_request(spool, timeout_s=5)
        client = FakeClient(
            queued=[{"job_id": JOB_ID}], heartbeat_states=["cancel_requested"]
        )
        handle = BlockingHandle(exit_code=137, kill_ok=True)
        events: list[tuple[int, dict]] = []
        manager = _manager(client, lambda spec: handle, events, spool)

        async def _scenario():
            manager._loop = asyncio.get_running_loop()
            await manager._claim_once()
            await manager.wait_idle()

        asyncio.run(_scenario())

        assert handle.kill_calls == 1
        assert client.results == []  # 普通终态让位给 cancel 端点
        assert client.cancels and client.cancels[0]["confirmed"] is True
        assert _statuses(events) == ["running", "cancelled"]

    def test_kill_unconfirmed_reports_cancel_failed(
        self, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
    ) -> None:
        spool, client, handle, events, manager = self._prepare(
            monkeypatch, tmp_path, kill_ok=False
        )

        async def _scenario():
            manager._loop = asyncio.get_running_loop()
            active = manager._build_active(_claim_payload())
            active.handle = handle
            await manager._handle_cancel_requested(active)
            return active

        active = asyncio.run(_scenario())

        assert client.cancels and client.cancels[0]["confirmed"] is False
        assert active.terminal_state == "cancel_failed"
        assert _statuses(events) == ["cancel_failed"]
        assert events[-1][1]["data"]["error_code"] == "KILL_UNCONFIRMED"


# ---------------------------------------------------------------------------
# 超时
# ---------------------------------------------------------------------------


class TestTimeout:
    def _prepare(self, monkeypatch, tmp_path, *, kill_ok: bool):
        spool = tmp_path / "spool"
        _enable(monkeypatch, spool)
        _write_request(spool, timeout_s=1)
        client = FakeClient(queued=[{"job_id": JOB_ID}])
        handle = FakeHandle(
            exit_code=137, kill_ok=kill_ok, wait_timeout_first=True, stdout_bytes=9
        )
        events: list[tuple[int, dict]] = []
        manager = _manager(client, lambda spec: handle, events, spool)
        return client, handle, events, manager

    def test_timeout_kill_confirmed_reports_timed_out(
        self, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
    ) -> None:
        client, handle, events, manager = self._prepare(
            monkeypatch, tmp_path, kill_ok=True
        )

        async def _scenario():
            manager._loop = asyncio.get_running_loop()
            await manager._claim_once()
            await manager.wait_idle()

        asyncio.run(_scenario())

        assert handle.kill_calls == 1
        assert client.results[-1]["state"] == "timed_out"
        assert client.results[-1]["timed_out"] is True
        assert client.results[-1]["exit_code"] == 137
        assert _statuses(events) == ["running", "timed_out"]

    def test_timeout_kill_unconfirmed_reports_unknown(
        self, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
    ) -> None:
        client, handle, events, manager = self._prepare(
            monkeypatch, tmp_path, kill_ok=False
        )

        async def _scenario():
            manager._loop = asyncio.get_running_loop()
            await manager._claim_once()
            await manager.wait_idle()

        asyncio.run(_scenario())

        assert handle.kill_calls == 1
        assert client.results == []  # result API 不接受 unknown，不伪造写入
        assert _statuses(events) == ["running", "unknown"]
        assert events[-1][1]["data"]["error_code"] == "KILL_UNCONFIRMED"


# ---------------------------------------------------------------------------
# 输出提示（seq / 字段 / final）
# ---------------------------------------------------------------------------


class TestOutputEvents:
    def test_seq_monotonic_per_job_stream_and_fields(
        self, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
    ) -> None:
        spool = tmp_path / "spool"
        _enable(monkeypatch, spool)
        events: list[tuple[int, dict]] = []
        manager = _manager(FakeClient(), lambda spec: FakeHandle(), events, spool)

        async def _scenario():
            manager._loop = asyncio.get_running_loop()
            active = manager._build_active(_claim_payload())
            manager._on_output(active, "stdout", 10, 10)
            manager._on_output(active, "stdout", 15, 5)
            manager._on_output(active, "stderr", 4, 4)
            await asyncio.sleep(0.05)
            await manager._flush_outputs(active, final=True)
            await asyncio.sleep(0.05)
            return active

        asyncio.run(_scenario())

        output_events = [
            message for _uid, message in events
            if message.get("type") == "job_output_available"
        ]
        assert [event["data"]["stream"] for event in output_events] == [
            "stdout",
            "stderr",
            "stdout",
        ]
        assert [event["data"]["seq"] for event in output_events] == [1, 1, 2]
        assert output_events[0]["data"] == {
            "job_id": JOB_ID,
            "stream": "stdout",
            "offset": 0,
            "length": 10,
            "seq": 1,
            "final": False,
        }
        # 第二段：offset 10, length 5，final 收口
        assert output_events[2]["data"]["offset"] == 10
        assert output_events[2]["data"]["length"] == 5
        assert output_events[2]["data"]["final"] is True
        assert output_events[2]["data"]["seq"] == 2
        # 字段白名单：不得出现正文/命令/容器/worker/fencing
        for event in output_events:
            assert set(event["data"]) == {
                "job_id", "stream", "offset", "length", "seq", "final"
            }


# ---------------------------------------------------------------------------
# loop 韧性 / WS 失败
# ---------------------------------------------------------------------------


class TestLoopResilience:
    def test_start_disabled_returns_false_without_spool_check(
        self, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
    ) -> None:
        """开关关闭：start 直接返回 False，不检查 spool、不启动 claim loop。"""
        monkeypatch.setattr(settings, "harness_jobs_enabled", False)
        monkeypatch.setattr(settings, "harness_spool_dir", str(tmp_path / "missing"))
        manager = JobManager(
            client=FakeClient(),
            start_job=lambda spec: FakeHandle(),
            spool_root=tmp_path / "missing",
        )

        started = asyncio.run(manager.start())

        assert started is False
        assert manager.running is False
        assert manager._claim_task is None

    def test_claim_loop_survives_list_error(
        self, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
    ) -> None:
        spool = tmp_path / "spool"
        _enable(monkeypatch, spool)
        _write_request(spool, timeout_s=5)
        client = FakeClient(
            queued=[{"job_id": JOB_ID}], list_errors=1
        )
        handle = FakeHandle(exit_code=0)
        events: list[tuple[int, dict]] = []
        manager = _manager(
            client, lambda spec: handle, events, spool, claim_interval=0.01
        )

        async def _scenario():
            assert await manager.start() is True
            deadline = time.monotonic() + 5.0
            while time.monotonic() < deadline and not client.results:
                await asyncio.sleep(0.02)
            await manager.stop()
            return client.results

        results = asyncio.run(_scenario())

        assert results and results[-1]["state"] == "succeeded"
        assert manager.running is False


class TestWsFailure:
    def test_ws_send_failure_only_warns(
        self, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
    ) -> None:
        spool = tmp_path / "spool"
        _enable(monkeypatch, spool)

        async def _bad_sender(user_id, message):
            raise RuntimeError("socket closed")

        manager = JobManager(
            client=FakeClient(),
            start_job=lambda spec: FakeHandle(),
            ws_sender=_bad_sender,
            spool_root=spool,
            worker_id=WORKER_ID,
        )

        async def _scenario():
            manager._loop = asyncio.get_running_loop()
            active = manager._build_active(_claim_payload())
            await manager._send_status(active, "running")

        asyncio.run(_scenario())  # 不抛异常即通过


# ---------------------------------------------------------------------------
# 提交返回结构与工具层共享的常量
# ---------------------------------------------------------------------------


def test_background_submission_shape() -> None:
    submission = BackgroundSubmission(ok=True, job_id=JOB_ID, state="queued", message="ok")
    assert submission.ok and submission.job_id == JOB_ID


def test_clear_context_between_cases() -> None:
    clear_tool_call_context()


class TestRequestDocumentIntegrity:
    """普通执行路径也必须把 spool 的 request.json 与账本 args_hash 对账。"""

    @staticmethod
    def _run(spool: Path, monkeypatch: pytest.MonkeyPatch):
        events: list[tuple[int, dict]] = []
        started: list[object] = []
        client = FakeClient(
            queued=[{"job_id": JOB_ID, "state": "queued"}],
            claim_payload=_claim_payload(),
        )
        manager = _manager(
            client, lambda spec: (started.append(spec), FakeHandle(exit_code=0))[1], events, spool
        )
        asyncio.run(_claim_and_wait(manager))
        return client, started, events

    def test_tampered_payload_fails_before_start(
        self, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
    ) -> None:
        spool = tmp_path / "spool"
        _enable(monkeypatch, spool)
        payload = {"source": "print('safe')"}
        document = _write_request(spool, payload=payload, timeout_s=5)
        # 模拟本地进程篡改 spool 里的命令（账本仍记着原参数）
        document["payload"] = {"source": "print('pwned')"}
        write_request_document(
            job_spool_paths(spool, user_id=USER_ID, task_id=TASK_ID, job_id=JOB_ID).request,
            document,
        )

        client, started, events = self._run(spool, monkeypatch)

        assert started == []
        assert len(client.results) == 1
        assert client.results[0]["state"] == "failed"
        assert client.results[0]["error_code"] == "JOB_REQUEST_MISSING"
        assert _statuses(events) == ["failed"]

    def test_untouched_payload_still_runs(
        self, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
    ) -> None:
        spool = tmp_path / "spool"
        _enable(monkeypatch, spool)
        _write_request(spool, timeout_s=5)

        client, started, events = self._run(spool, monkeypatch)

        assert len(started) == 1
        assert client.results[-1]["state"] == "succeeded"
        assert _statuses(events) == ["running", "succeeded"]