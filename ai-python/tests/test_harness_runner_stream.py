"""H3A-P1 单测：流式沙箱 runner（reader / 配额 / 截断 / kill / wait）。

覆盖卡片 ``doc/电子规划/ag/cards/H3A-P1-RUNNER-SPOOL.md`` 的 runner 部分：

| 用例 | 证明 |
|---|---|
| ``TestStreamingArgv`` | 复用 §四 安全参数，新增 label，同步 argv 不被改动 |
| ``TestSpoolAndMeta`` | stdout/stderr 分文件、字节数按实际写入、meta 不含命令/宿主路径 |
| ``TestQuota`` | 单流 10MB / 单 Job 20MB 语义（测试用缩小配额）、超额 drain 并 truncated |
| ``TestCallbacks`` | on_output 偏移/长度、异常吞掉、丢弃时不回调 |
| ``TestWaitAndKill`` | wait 超时不自行 timed_out、kill 确认/未确认、wait 幂等 |
| ``TestValidationAndFailures`` | spec 校验、spool 不可用 fail-closed、Popen 失败 |
| ``TestLiveDockerStreaming`` | 真 Docker：落盘、字节数、label、kill 后容器消失（不可用则 skip） |

**不依赖 Docker 的部分**用 ``Popen`` 替身把字节写进真实 OS 管道，
reader/配额/反压逻辑与生产路径完全一致；不会在宿主裸跑不可信命令。
真容器用例标记 ``live``，Docker/镜像不可用时如实 skip（不用 fake 冒充）。

运行：
    cd ai-python
    py -3.14 -m pytest tests/test_harness_runner_stream.py -v
"""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
import threading
import time
import uuid
from pathlib import Path
from types import SimpleNamespace

import pytest

AI_PYTHON_DIR = Path(__file__).resolve().parents[1]
if str(AI_PYTHON_DIR) not in sys.path:
    sys.path.insert(0, str(AI_PYTHON_DIR))

import sandbox.runner as runner  # noqa: E402
from app.core.config import settings  # noqa: E402
from app.jobs.spool import (  # noqa: E402
    SpoolUnavailableError,
    job_spool_paths,
    read_chunk,
)
from sandbox.runner import (  # noqa: E402
    EXEC_IMAGE,
    MAX_JOB_BYTES,
    MAX_STREAM_BYTES,
    STREAM_READ_BYTES,
    StreamingJobSpec,
    get_sandbox_executor,
    start_streaming_job,
)

DOCKER = "/usr/bin/docker"
JOB_ID = "123e4567-e89b-42d3-a456-426614174000"


# ---------------------------------------------------------------------------
# 公共设施：Popen 替身（真实 OS 管道，不启动任何宿主命令）
# ---------------------------------------------------------------------------


class _FakePopen:
    """把指定字节灌进真实 OS 管道，模拟容器 stdout/stderr 与退出码。

    - 每个流一个 feeder 线程，按 ``chunk_size`` 分片写入；
    - ``poll`` 仅在两流都写完（管道关闭）后返回退出码；
    - reader 侧看到的就是普通管道 EOF 语义，配额/反压路径与生产一致。
    """

    def __init__(
        self,
        argv: list[str],
        *,
        stdout_data: bytes,
        stderr_data: bytes,
        exit_code: int,
        delay: float,
        chunk_size: int,
    ) -> None:
        self.argv = list(argv)
        self._exit_code = exit_code
        self._done = threading.Event()
        self._done_lock = threading.Lock()
        self._writers_left = 2

        r_out, w_out = os.pipe()
        r_err, w_err = os.pipe()
        self.stdout = os.fdopen(r_out, "rb", buffering=0)
        self.stderr = os.fdopen(r_err, "rb", buffering=0)

        self._feeders = [
            threading.Thread(
                target=self._feed,
                args=(w_out, stdout_data, delay, max(1, chunk_size)),
                daemon=True,
            ),
            threading.Thread(
                target=self._feed,
                args=(w_err, stderr_data, delay, max(1, chunk_size)),
                daemon=True,
            ),
        ]
        for thread in self._feeders:
            thread.start()

    def _feed(self, fd: int, data: bytes, delay: float, chunk_size: int) -> None:
        try:
            view = memoryview(data)
            while view:
                piece = view[:chunk_size]
                offset = 0
                while offset < len(piece):
                    offset += os.write(fd, piece[offset:])
                view = view[len(piece):]
                if delay:
                    time.sleep(delay)
        finally:
            try:
                os.close(fd)
            except OSError:
                pass
            with self._done_lock:
                self._writers_left -= 1
                if self._writers_left == 0:
                    self._done.set()

    def poll(self) -> int | None:
        return self._exit_code if self._done.is_set() else None

    def wait(self, timeout: float | None = None) -> int:
        if not self._done.wait(timeout):
            raise subprocess.TimeoutExpired(cmd="fake-popen", timeout=timeout)
        return self._exit_code

    def kill(self) -> None:  # pragma: no cover - 仅兜底，不模拟真实终止
        self._done.set()


def _install_fake_popen(
    monkeypatch: pytest.MonkeyPatch,
    *,
    stdout_data: bytes = b"",
    stderr_data: bytes = b"",
    exit_code: int = 0,
    delay: float = 0.0,
    chunk_size: int = 8192,
) -> list[list[str]]:
    calls: list[list[str]] = []

    class FakePopen(_FakePopen):
        def __init__(self, argv, **kwargs):  # noqa: ANN001, ANN003
            calls.append(list(argv))
            super().__init__(
                argv,
                stdout_data=stdout_data,
                stderr_data=stderr_data,
                exit_code=exit_code,
                delay=delay,
                chunk_size=chunk_size,
            )

    monkeypatch.setattr(runner.subprocess, "Popen", FakePopen)
    return calls


class _Proc:
    """假的 ``subprocess.CompletedProcess``（同步路径回归用）。"""

    def __init__(self, returncode: int = 0, stdout: str = "", stderr: str = "") -> None:
        self.returncode = returncode
        self.stdout = stdout
        self.stderr = stderr


@pytest.fixture()
def stream_env(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> SimpleNamespace:
    """固定输出目录到 tmp_path，并安装假执行器（可用、kill 可配置）。"""
    output = tmp_path / "sandbox-output"
    output.mkdir()
    monkeypatch.setattr(settings, "sandbox_output_dir", str(output))

    root = tmp_path / "spool"
    root.mkdir()

    executor = runner.SandboxExecutor()
    kills: list[str] = []
    state = {"kill_result": True}

    monkeypatch.setattr(executor, "docker_path", lambda: DOCKER)
    monkeypatch.setattr(executor, "available", lambda refresh=False: True)

    def fake_kill(name: str) -> bool:
        kills.append(name)
        return bool(state["kill_result"])

    monkeypatch.setattr(executor, "_docker_kill", fake_kill)
    monkeypatch.setattr(runner, "get_sandbox_executor", lambda: executor)

    return SimpleNamespace(
        executor=executor,
        root=root,
        tmp=tmp_path,
        output=output,
        kills=kills,
        state=state,
    )


def _make_spec(env: SimpleNamespace, **overrides: object) -> StreamingJobSpec:
    values: dict[str, object] = {
        "tool": "shell_exec",
        "payload": {"command": "echo hi"},
        "job_id": JOB_ID,
        "task_id": 7,
        "run_id": "run-abc123",
        "user_id": 42,
        "worker_id": "worker-1",
        "spool_root": str(env.root),
        "timeout_s": 30,
        "on_output": None,
    }
    values.update(overrides)
    return StreamingJobSpec(**values)  # type: ignore[arg-type]


def _paths(env: SimpleNamespace, spec: StreamingJobSpec):
    return job_spool_paths(
        spec.spool_root, user_id=spec.user_id, task_id=spec.task_id, job_id=spec.job_id
    )


def _label_map(argv: list[str]) -> dict[str, str]:
    labels: dict[str, str] = {}
    for index, item in enumerate(argv):
        if item == "--label":
            key, _, value = argv[index + 1].partition("=")
            labels[key] = value
    return labels


# ---------------------------------------------------------------------------
# argv：安全参数 + label；同步路径不变
# ---------------------------------------------------------------------------


class TestStreamingArgv:
    def test_secure_flags_and_job_labels(
        self, stream_env: SimpleNamespace, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        calls = _install_fake_popen(monkeypatch, stdout_data=b"ok")
        workspace = stream_env.tmp / "workspace"
        spec = _make_spec(
            stream_env,
            payload={"command": "echo hi", "workspace_path": str(workspace)},
        )

        handle = start_streaming_job(spec)
        handle.wait(10)

        argv = calls[0]
        assert argv[0] == DOCKER
        assert argv[1] == "run"
        for flag in (
            "--rm",
            f"--memory={runner.MEMORY_LIMIT}",
            f"--cpus={runner.CPU_LIMIT}",
            "--network=none",
            "--read-only",
            f"--user={runner.CONTAINER_USER}",
        ):
            assert flag in argv, f"缺少容器参数 {flag}"
        assert runner.TMPFS_TMP in argv
        assert EXEC_IMAGE in argv
        assert argv[-3:] == ["sh", "-c", "echo hi"]

        joined = " ".join(argv)
        assert ":/workspace:ro" in joined
        assert ":/output:rw" in joined

        labels = _label_map(argv)
        assert labels[runner.LABEL_MANAGED] == "true"
        assert labels[runner.LABEL_JOB_ID] == JOB_ID
        assert labels[runner.LABEL_TASK_ID] == "7"
        assert labels[runner.LABEL_RUN_ID] == "run-abc123"
        assert labels[runner.LABEL_WORKER_ID] == "worker-1"

        assert handle.container_name.startswith("verbot-job-")
        assert handle.container_name != spec.job_id

    def test_code_exec_uses_python_c(
        self, stream_env: SimpleNamespace, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        calls = _install_fake_popen(monkeypatch, stdout_data=b"1\n")
        spec = _make_spec(
            stream_env, tool="code_exec", payload={"source": "print(1)"}
        )
        handle = start_streaming_job(spec)
        handle.wait(10)
        assert calls[0][-3:] == ["python", "-c", "print(1)"]

    def test_sync_path_has_no_labels(
        self, stream_env: SimpleNamespace, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        calls: list[list[str]] = []

        def fake_run(argv, **kwargs):  # noqa: ANN001, ANN003
            argv = list(argv)
            calls.append(argv)
            if argv[1:2] == ["info"]:
                return _Proc(0, "29.9.2", "")
            if argv[1:2] == ["kill"]:
                return _Proc(0, "", "")
            return _Proc(0, "ok", "")

        monkeypatch.setattr(runner.subprocess, "run", fake_run)
        executor = runner.SandboxExecutor()
        monkeypatch.setattr(executor, "docker_path", lambda: DOCKER)

        result = executor.run_python("print(1)")
        assert result.ok is True
        assert "--label" not in calls[-1], "同步路径 argv 不得因流式 label 改变"


# ---------------------------------------------------------------------------
# 落盘 / meta
# ---------------------------------------------------------------------------


class TestSpoolAndMeta:
    def test_stdout_stderr_are_separate_files(
        self, stream_env: SimpleNamespace, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        _install_fake_popen(
            monkeypatch,
            stdout_data=b"out-1\nout-2\n",
            stderr_data=b"err-1\n",
        )
        spec = _make_spec(stream_env)
        handle = start_streaming_job(spec)
        result = handle.wait(10)

        paths = _paths(stream_env, spec)
        assert paths.stdout.read_bytes() == b"out-1\nout-2\n"
        assert paths.stderr.read_bytes() == b"err-1\n"
        assert result.exit_code == 0
        assert result.stdout_bytes == 12
        assert result.stderr_bytes == 6
        assert result.truncated is False
        assert result.timed_out is False
        assert result.killed is False
        assert result.error_message is None
        assert result.container_name == handle.container_name

    def test_empty_output(self, stream_env: SimpleNamespace, monkeypatch: pytest.MonkeyPatch) -> None:
        _install_fake_popen(monkeypatch)
        spec = _make_spec(stream_env)
        handle = start_streaming_job(spec)
        result = handle.wait(10)
        paths = _paths(stream_env, spec)
        assert result.stdout_bytes == 0
        assert result.stderr_bytes == 0
        assert paths.stdout.read_bytes() == b""
        assert paths.stderr.read_bytes() == b""

    def test_binary_bytes_written_verbatim(
        self, stream_env: SimpleNamespace, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        payload = b"\x00\xff\xe4\xb8\xad"
        _install_fake_popen(monkeypatch, stdout_data=payload)
        spec = _make_spec(stream_env)
        handle = start_streaming_job(spec)
        result = handle.wait(10)
        assert _paths(stream_env, spec).stdout.read_bytes() == payload
        assert result.stdout_bytes == len(payload)

    def test_meta_has_no_command_or_host_path(
        self, stream_env: SimpleNamespace, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        _install_fake_popen(monkeypatch)
        workspace = stream_env.tmp / "secret-workspace"
        secret = "TOP-SECRET-COMMAND-TOKEN"
        spec = _make_spec(
            stream_env,
            payload={"command": f"echo {secret}", "workspace_path": str(workspace)},
        )
        handle = start_streaming_job(spec)
        handle.wait(10)

        meta_text = _paths(stream_env, spec).meta.read_text(encoding="utf-8")
        meta = json.loads(meta_text)
        assert meta == {
            "job_id": JOB_ID,
            "task_id": 7,
            "run_id": "run-abc123",
            "tool": "shell_exec",
            "container_name": handle.container_name,
            "created_at": meta["created_at"],
        }
        assert meta["created_at"].endswith("Z")
        assert secret not in meta_text
        assert str(stream_env.tmp) not in meta_text
        assert "secret-workspace" not in meta_text
        assert "workspace_path" not in meta_text
        assert "command" not in meta_text


# ---------------------------------------------------------------------------
# 配额 / 截断 / 反压
# ---------------------------------------------------------------------------


class TestQuota:
    def test_per_stream_quota(
        self, stream_env: SimpleNamespace, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        monkeypatch.setattr(runner, "MAX_STREAM_BYTES", 100)
        monkeypatch.setattr(runner, "MAX_JOB_BYTES", 1000)
        _install_fake_popen(
            monkeypatch, stdout_data=b"x" * 250, stderr_data=b"y" * 50
        )
        spec = _make_spec(stream_env)
        handle = start_streaming_job(spec)
        result = handle.wait(10)

        paths = _paths(stream_env, spec)
        assert result.stdout_bytes == 100
        assert result.stderr_bytes == 50
        assert result.truncated is True
        assert len(paths.stdout.read_bytes()) == 100
        assert len(paths.stderr.read_bytes()) == 50
        assert handle.truncated is True

    def test_job_quota_shared_by_both_streams(
        self, stream_env: SimpleNamespace, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        monkeypatch.setattr(runner, "MAX_STREAM_BYTES", 1000)
        monkeypatch.setattr(runner, "MAX_JOB_BYTES", 120)
        _install_fake_popen(
            monkeypatch, stdout_data=b"x" * 100, stderr_data=b"y" * 100
        )
        spec = _make_spec(stream_env)
        handle = start_streaming_job(spec)
        result = handle.wait(10)

        paths = _paths(stream_env, spec)
        assert result.stdout_bytes + result.stderr_bytes == 120
        assert result.stdout_bytes <= 100
        assert result.stderr_bytes <= 100
        assert result.truncated is True
        assert len(paths.stdout.read_bytes()) == result.stdout_bytes
        assert len(paths.stderr.read_bytes()) == result.stderr_bytes

    def test_exact_quota_is_not_truncated(
        self, stream_env: SimpleNamespace, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        monkeypatch.setattr(runner, "MAX_STREAM_BYTES", 100)
        monkeypatch.setattr(runner, "MAX_JOB_BYTES", 200)
        _install_fake_popen(
            monkeypatch, stdout_data=b"x" * 100, stderr_data=b"y" * 100
        )
        spec = _make_spec(stream_env)
        handle = start_streaming_job(spec)
        result = handle.wait(10)
        assert (result.stdout_bytes, result.stderr_bytes) == (100, 100)
        assert result.truncated is False

    def test_excess_is_drained_not_blocking_container(
        self, stream_env: SimpleNamespace, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        monkeypatch.setattr(runner, "MAX_STREAM_BYTES", 100)
        monkeypatch.setattr(runner, "MAX_JOB_BYTES", 1000)
        # 200KB 远大于管道容量：若达到配额后停止读取，feeder 会阻塞、wait 超时。
        _install_fake_popen(monkeypatch, stdout_data=b"z" * 200_000)
        spec = _make_spec(stream_env)
        handle = start_streaming_job(spec)
        result = handle.wait(10)
        assert result.error_message is None, "reader 必须在配额后继续 drain 到 EOF"
        assert result.stdout_bytes == 100
        assert result.truncated is True

    def test_default_quota_constants(self) -> None:
        assert STREAM_READ_BYTES == 64 * 1024
        assert MAX_STREAM_BYTES == 10 * 1024 * 1024
        assert MAX_JOB_BYTES == 20 * 1024 * 1024


# ---------------------------------------------------------------------------
# on_output 回调
# ---------------------------------------------------------------------------


class TestCallbacks:
    def test_offsets_and_lengths_are_monotonic(
        self, stream_env: SimpleNamespace, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        _install_fake_popen(
            monkeypatch,
            stdout_data=b"a" * 10,
            stderr_data=b"b" * 5,
            delay=0.01,
            chunk_size=3,
        )
        events: list[tuple[str, int, int]] = []
        spec = _make_spec(stream_env, on_output=lambda s, o, n: events.append((s, o, n)))
        handle = start_streaming_job(spec)
        result = handle.wait(10)

        for stream_name, written in (
            ("stdout", result.stdout_bytes),
            ("stderr", result.stderr_bytes),
        ):
            stream_events = [event for event in events if event[0] == stream_name]
            assert stream_events, f"{stream_name} 未触发 on_output"
            offsets = [event[1] for event in stream_events]
            lengths = [event[2] for event in stream_events]
            assert offsets == sorted(offsets)
            assert len(set(offsets)) == len(offsets)
            assert offsets[-1] == written
            assert sum(lengths) == written
            assert all(length > 0 for length in lengths)

    def test_callback_exception_is_swallowed(
        self, stream_env: SimpleNamespace, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        _install_fake_popen(monkeypatch, stdout_data=b"hello", stderr_data=b"world")
        calls: list[tuple[str, int, int]] = []

        def boom(stream: str, offset: int, length: int) -> None:
            calls.append((stream, offset, length))
            raise RuntimeError("callback boom")

        spec = _make_spec(stream_env, on_output=boom)
        handle = start_streaming_job(spec)
        result = handle.wait(10)

        assert result.stdout_bytes == 5
        assert result.stderr_bytes == 5
        assert result.error_message is None, "回调异常不得污染 Job 结果"
        assert calls, "回调应先被调用再抛异常"

    def test_no_callback_for_discarded_bytes(
        self, stream_env: SimpleNamespace, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        monkeypatch.setattr(runner, "MAX_STREAM_BYTES", 5)
        monkeypatch.setattr(runner, "MAX_JOB_BYTES", 1000)
        _install_fake_popen(monkeypatch, stdout_data=b"x" * 20)
        calls: list[tuple[str, int, int]] = []
        spec = _make_spec(stream_env, on_output=lambda s, o, n: calls.append((s, o, n)))
        handle = start_streaming_job(spec)
        result = handle.wait(10)

        assert result.stdout_bytes == 5
        assert result.truncated is True
        assert sum(length for _, _, length in calls) == 5
        assert all(length > 0 for _, _, length in calls)


# ---------------------------------------------------------------------------
# wait / kill
# ---------------------------------------------------------------------------


class TestWaitAndKill:
    def test_wait_timeout_does_not_decide_timed_out(
        self, stream_env: SimpleNamespace, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        _install_fake_popen(
            monkeypatch, stdout_data=b"abcdef", delay=0.05, chunk_size=1
        )
        spec = _make_spec(stream_env)
        handle = start_streaming_job(spec)

        provisional = handle.wait(0.02)
        assert provisional.timed_out is False, "runner 不得自行决定 timed_out"
        assert provisional.exit_code == -1
        assert provisional.error_message and "等待超时" in provisional.error_message

        final = handle.wait(10)
        assert final.exit_code == 0
        assert final.stdout_bytes == 6
        assert final.timed_out is False
        assert final.error_message is None

    def test_kill_confirmed_sets_killed(
        self, stream_env: SimpleNamespace, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        _install_fake_popen(monkeypatch, stdout_data=b"abc", delay=0.05)
        spec = _make_spec(stream_env)
        handle = start_streaming_job(spec)

        assert handle.kill() is True
        assert stream_env.kills == [handle.container_name]

        result = handle.wait(10)
        assert result.killed is True
        assert result.timed_out is False

    def test_kill_unconfirmed_is_not_faked(
        self, stream_env: SimpleNamespace, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        stream_env.state["kill_result"] = False
        _install_fake_popen(monkeypatch, stdout_data=b"abc")
        spec = _make_spec(stream_env)
        handle = start_streaming_job(spec)

        assert handle.kill() is False, "docker kill 未成功不得伪称已终止"
        assert stream_env.kills == [handle.container_name]
        result = handle.wait(10)
        assert result.killed is False

    def test_wait_is_idempotent(
        self, stream_env: SimpleNamespace, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        _install_fake_popen(monkeypatch, stdout_data=b"abc")
        spec = _make_spec(stream_env)
        handle = start_streaming_job(spec)
        first = handle.wait(10)
        second = handle.wait(10)
        assert first is second
        assert second.stdout_bytes == 3


# ---------------------------------------------------------------------------
# 校验与 fail-closed
# ---------------------------------------------------------------------------


class TestValidationAndFailures:
    @pytest.mark.parametrize(
        "overrides",
        [
            {"tool": "other"},
            {"payload": {}},
            {"payload": {"command": "   "}},
            {"payload": {"command": 123}},
            {"timeout_s": 0},
            {"timeout_s": 3601},
            {"timeout_s": True},
            {"timeout_s": 1.5},
            {"worker_id": ""},
            {"worker_id": "bad\nworker"},
            {"run_id": "bad\nrun"},
            {"job_id": "../evil"},
            {"job_id": "not-a-uuid"},
            {"spool_root": 123},
            {"on_output": "not-callable"},
        ],
    )
    def test_invalid_spec_rejected_before_spawn(
        self,
        stream_env: SimpleNamespace,
        monkeypatch: pytest.MonkeyPatch,
        overrides: dict[str, object],
    ) -> None:
        calls = _install_fake_popen(monkeypatch)
        spec = _make_spec(stream_env, **overrides)
        with pytest.raises((ValueError, TypeError)):
            start_streaming_job(spec)
        assert calls == [], "spec 非法时不得创建容器"

    def test_spool_missing_fails_closed(
        self, stream_env: SimpleNamespace, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        calls = _install_fake_popen(monkeypatch)
        spec = _make_spec(stream_env, spool_root=str(stream_env.tmp / "missing"))
        with pytest.raises(SpoolUnavailableError):
            start_streaming_job(spec)
        assert calls == []

    def test_docker_unavailable_fails_closed(
        self, stream_env: SimpleNamespace, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        calls = _install_fake_popen(monkeypatch)
        monkeypatch.setattr(stream_env.executor, "available", lambda refresh=False: False)
        spec = _make_spec(stream_env)
        with pytest.raises(runner.SandboxUnavailableError):
            start_streaming_job(spec)
        assert calls == []

    def test_meta_write_failure_raises_spool_unavailable(
        self, stream_env: SimpleNamespace, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        _install_fake_popen(monkeypatch)

        def boom(*args, **kwargs):  # noqa: ANN001, ANN003
            raise OSError("disk full")

        monkeypatch.setattr(runner, "_write_meta_atomic", boom)
        spec = _make_spec(stream_env)
        with pytest.raises(SpoolUnavailableError):
            start_streaming_job(spec)

        # 已打开的日志文件必须被关闭（Windows 上仍被占用时 unlink 会失败）。
        paths = _paths(stream_env, spec)
        paths.stdout.unlink()
        paths.stderr.unlink()

    def test_popen_failure_raises_sandbox_unavailable(
        self, stream_env: SimpleNamespace, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        class BoomPopen:
            def __init__(self, *args, **kwargs):  # noqa: ANN002, ANN003
                raise OSError("no docker binary")

        monkeypatch.setattr(runner.subprocess, "Popen", BoomPopen)
        spec = _make_spec(stream_env)
        with pytest.raises(runner.SandboxUnavailableError):
            start_streaming_job(spec)

        paths = _paths(stream_env, spec)
        paths.stdout.unlink()
        paths.stderr.unlink()


# ---------------------------------------------------------------------------
# 真 Docker（不可用时如实 skip，不用 fake 冒充）
# ---------------------------------------------------------------------------


def _docker_ready() -> bool:
    try:
        return get_sandbox_executor().available()
    except Exception:  # noqa: BLE001
        return False


def _image_ready(image: str) -> bool:
    exe = shutil.which("docker")
    if exe is None:
        return False
    try:
        proc = subprocess.run(
            [exe, "image", "inspect", image], capture_output=True, timeout=30
        )
    except (OSError, subprocess.SubprocessError):
        return False
    return proc.returncode == 0


_DOCKER_READY = _docker_ready()
_EXEC_IMAGE_READY = _image_ready(EXEC_IMAGE)
requires_real_sandbox = pytest.mark.skipif(
    not (_DOCKER_READY and _EXEC_IMAGE_READY),
    reason=(
        "Docker daemon 或预构建镜像 verbot-sandbox:py3.13-prebuilt 不可用，"
        "跳过真实流式沙箱验证（不用 fake 冒充）"
    ),
)


def _docker(*args: str, timeout: int = 30) -> subprocess.CompletedProcess:
    return subprocess.run(
        ["docker", *args], capture_output=True, timeout=timeout, check=False
    )


def _wait_labels(name: str, timeout: float = 20.0) -> dict[str, str]:
    deadline = time.monotonic() + timeout
    last = ""
    while time.monotonic() < deadline:
        proc = _docker("inspect", "--format", "{{json .Config.Labels}}", name)
        if proc.returncode == 0:
            last = proc.stdout.decode("utf-8", "replace").strip()
            if last:
                try:
                    return dict(json.loads(last))
                except ValueError:
                    pass
        time.sleep(0.1)
    raise AssertionError(f"未在 {timeout:.0f}s 内读到容器 label（last={last!r}）")


def _wait_running(name: str, timeout: float = 20.0) -> None:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        proc = _docker("inspect", "--format", "{{.State.Running}}", name)
        if proc.returncode == 0 and proc.stdout.decode().strip().lower() == "true":
            return
        time.sleep(0.1)
    raise AssertionError(f"容器未在 {timeout:.0f}s 内进入 running：{name}")


def _wait_gone(name: str, timeout: float = 15.0) -> bool:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if _docker("inspect", name).returncode != 0:
            return True
        time.sleep(0.2)
    return False


def _cleanup_container(name: str) -> None:
    _docker("kill", name)
    _docker("rm", "-f", name)


@pytest.mark.live
@requires_real_sandbox
class TestLiveDockerStreaming:
    """真容器：增量落盘、label、kill 后容器消失。"""

    def test_shell_streams_to_spool_and_labels(self, tmp_path: Path) -> None:
        root = tmp_path / "live-spool"
        root.mkdir()
        spec = StreamingJobSpec(
            tool="shell_exec",
            payload={"command": "printf 'a\\nb\\n'; sleep 1"},
            job_id=str(uuid.uuid4()),
            task_id=77,
            run_id="run-live",
            user_id=88,
            worker_id="worker-live",
            spool_root=str(root),
            timeout_s=30,
        )
        handle = start_streaming_job(spec)
        try:
            labels = _wait_labels(handle.container_name)
            assert labels.get(runner.LABEL_MANAGED) == "true"
            assert labels.get(runner.LABEL_JOB_ID) == spec.job_id
            assert labels.get(runner.LABEL_TASK_ID) == "77"
            assert labels.get(runner.LABEL_RUN_ID) == "run-live"
            assert labels.get(runner.LABEL_WORKER_ID) == "worker-live"

            result = handle.wait(60)
        finally:
            _cleanup_container(handle.container_name)

        assert result.exit_code == 0
        assert result.timed_out is False
        assert result.killed is False
        assert result.truncated is False
        assert result.stdout_bytes == 4
        assert result.stderr_bytes == 0

        paths = job_spool_paths(
            spec.spool_root,
            user_id=spec.user_id,
            task_id=spec.task_id,
            job_id=spec.job_id,
        )
        assert paths.stdout.read_bytes() == b"a\nb\n"
        assert paths.stderr.read_bytes() == b""
        assert read_chunk(paths.stdout, cursor=0, max_bytes=64) == (
            "a\nb\n",
            4,
            4,
            False,
        )
        assert _wait_gone(handle.container_name), "wait 后容器应被 --rm 清理"

    def test_code_exec_streams_python_stdout(self, tmp_path: Path) -> None:
        root = tmp_path / "live-spool"
        root.mkdir()
        spec = StreamingJobSpec(
            tool="code_exec",
            payload={"source": "print('hi')"},
            job_id=str(uuid.uuid4()),
            task_id=1,
            run_id=None,
            user_id=2,
            worker_id="worker-live",
            spool_root=str(root),
            timeout_s=30,
        )
        handle = start_streaming_job(spec)
        try:
            result = handle.wait(60)
        finally:
            _cleanup_container(handle.container_name)

        assert result.exit_code == 0
        assert result.stdout_bytes == 3
        paths = job_spool_paths(
            spec.spool_root,
            user_id=spec.user_id,
            task_id=spec.task_id,
            job_id=spec.job_id,
        )
        assert paths.stdout.read_bytes() == b"hi\n"

    def test_kill_sleep_container_and_confirm_gone(self, tmp_path: Path) -> None:
        root = tmp_path / "live-spool"
        root.mkdir()
        spec = StreamingJobSpec(
            tool="shell_exec",
            payload={"command": "sleep 30"},
            job_id=str(uuid.uuid4()),
            task_id=3,
            run_id="run-kill",
            user_id=4,
            worker_id="worker-live",
            spool_root=str(root),
            timeout_s=3600,
        )
        handle = start_streaming_job(spec)
        try:
            _wait_running(handle.container_name)
            assert handle.kill() is True, "docker kill 未确认"
            result = handle.wait(60)
            assert result.killed is True
            assert result.timed_out is False, "kill 由调用方决定，runner 不得自判超时"
            assert result.exit_code in (137, 143), f"意外退出码：{result.exit_code}"
        finally:
            _cleanup_container(handle.container_name)

        assert _wait_gone(handle.container_name), "kill 后容器应消失"