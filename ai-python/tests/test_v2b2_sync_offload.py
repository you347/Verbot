"""V2-B2 单测：同步工具卸载 / 有界并发 / 取消终止。

覆盖卡片 ``doc/电子规划/ag/cards/V2-B2-SYNC-OFFLOAD.md`` 的 V-1 ~ V-4：

| 用例 | 证明 |
|---|---|
| ``TestEventLoopOffload`` | 长命令期间事件循环仍可调度（fake executor 阻塞 Event） |
| ``TestCancel`` | 取消会调用 ``cancel(name)``（实际 kill 路径）且不吞 ``CancelledError`` |
| ``TestBoundedConcurrency`` | 并发上限生效、排队/拒绝语义、取消与异常后释放信号量 |
| ``TestTimeout`` | 工具层兜底超时返回明确失败并终止容器 |
| ``TestRunnerCancelRegistry`` | runner 的 name 登记 / 启动前取消 / kill 失败如实报告 |
| ``TestToolResultRegression`` | 返回结构、stderr 宿主路径遮蔽不变 |
| ``TestRealDocker`` | 真容器短命令 + sleep 取消（Docker/镜像不可用时 skip） |

**不依赖 Docker 的部分**全部用 fake executor（``threading.Event`` 阻塞），
不会触碰宿主执行；真容器用例只在 Docker + 预构建镜像可用时运行，否则如实 skip。

运行：
    cd ai-python
    python -m pytest tests/test_v2b2_sync_offload.py -v
"""

from __future__ import annotations

import asyncio
import shutil
import subprocess
import sys
import threading
import time
from pathlib import Path

import pytest

AI_PYTHON_DIR = Path(__file__).resolve().parents[1]
if str(AI_PYTHON_DIR) not in sys.path:
    sys.path.insert(0, str(AI_PYTHON_DIR))

import sandbox.runner as runner  # noqa: E402
from app.core.config import Settings, settings  # noqa: E402
from app.tools import exec_tools  # noqa: E402
from sandbox.runner import (  # noqa: E402
    EXEC_IMAGE,
    SandboxCancelResult,
    SandboxRunResult,
    get_sandbox_executor,
)

DOCKER = "/usr/bin/docker"


# ---------------------------------------------------------------------------
# 公共设施
# ---------------------------------------------------------------------------


class _Proc:
    """假的 ``subprocess.CompletedProcess``。"""

    def __init__(self, returncode: int = 0, stdout: str = "", stderr: str = "") -> None:
        self.returncode = returncode
        self.stdout = stdout
        self.stderr = stderr


@pytest.fixture(autouse=True)
def _v2b2_defaults(monkeypatch: pytest.MonkeyPatch) -> None:
    """固定 V2-B2 相关配置，避免本机 ``.env`` 漂移影响断言。"""
    monkeypatch.setattr(settings, "sandbox_enabled", True)
    monkeypatch.setattr(settings, "sandbox_max_concurrent", 2)
    monkeypatch.setattr(settings, "sandbox_exec_timeout_seconds", 120)
    monkeypatch.setattr(settings, "sandbox_queue_policy", "wait")
    monkeypatch.setattr(settings, "sandbox_queue_timeout_seconds", 0.0)


async def _until(predicate, timeout: float = 5.0, interval: float = 0.01) -> None:
    """轮询等待条件成立（异步、不阻塞事件循环）。"""
    deadline = time.monotonic() + timeout
    while not predicate():
        if time.monotonic() > deadline:
            raise AssertionError("等待条件超时")
        await asyncio.sleep(interval)


class _GateExecutor:
    """run_* 阻塞在 ``threading.Event`` 上，模拟长 Docker 命令。

    ``cancel`` 记录调用并按真实语义放行线程（模拟 docker kill 让 docker run 返回），
    但**不**在 fake 内冒充 Docker 隔离——真容器行为由 ``TestRealDocker`` 单独验证。
    """

    def __init__(self) -> None:
        self.started = threading.Event()
        self.gate = threading.Event()
        self.run_calls: list[dict] = []
        self.cancel_calls: list[str] = []

    def _run(self, kind, arg, *, workspace_path=None, timeout_s=None, name=None):  # noqa: ANN001
        self.run_calls.append(
            {
                "kind": kind,
                "arg": arg,
                "workspace_path": workspace_path,
                "timeout_s": timeout_s,
                "name": name,
            }
        )
        self.started.set()
        self.gate.wait(10)
        return SandboxRunResult(
            ok=True, exit_code=0, stdout=f"{kind}-ok\n", elapsed_ms=5, timeout_s=timeout_s or 120
        )

    def run_python(self, source, *, workspace_path=None, timeout_s=None, name=None):  # noqa: ANN001
        return self._run("python", source, workspace_path=workspace_path, timeout_s=timeout_s, name=name)

    def run_shell(self, command, *, workspace_path=None, timeout_s=None, name=None):  # noqa: ANN001
        return self._run("shell", command, workspace_path=workspace_path, timeout_s=timeout_s, name=name)

    def cancel(self, name: str) -> SandboxCancelResult:
        self.cancel_calls.append(name)
        self.gate.set()
        return SandboxCancelResult(name=name, found=True, killed=True)


class _StaticExecutor:
    def __init__(self, result: SandboxRunResult) -> None:
        self.result = result

    def run_python(self, source, *, workspace_path=None, timeout_s=None, name=None):  # noqa: ANN001
        return self.result

    def run_shell(self, command, *, workspace_path=None, timeout_s=None, name=None):  # noqa: ANN001
        return self.result

    def cancel(self, name: str) -> SandboxCancelResult:
        return SandboxCancelResult(name=name, found=True, killed=True)


class _BoomExecutor:
    def __init__(self) -> None:
        self.calls = 0

    def run_python(self, source, *, workspace_path=None, timeout_s=None, name=None):  # noqa: ANN001
        self.calls += 1
        raise RuntimeError("boom")

    def run_shell(self, command, *, workspace_path=None, timeout_s=None, name=None):  # noqa: ANN001
        self.calls += 1
        raise RuntimeError("boom")

    def cancel(self, name: str) -> SandboxCancelResult:
        return SandboxCancelResult(name=name, found=True, killed=True)


# ---------------------------------------------------------------------------
# V-1：长命令期间事件循环可调度
# ---------------------------------------------------------------------------


class TestEventLoopOffload:
    def test_long_command_keeps_loop_schedulable(self, monkeypatch: pytest.MonkeyPatch) -> None:
        fake = _GateExecutor()
        monkeypatch.setattr(runner, "get_sandbox_executor", lambda: fake)

        # 看门狗：若事件循环被同步 runner 卡住，5 秒后放行线程并让断言失败。
        watchdog = threading.Timer(5.0, fake.gate.set)
        watchdog.start()

        async def scenario():
            task = asyncio.create_task(exec_tools.code_exec("python", "print(1)"))
            await _until(fake.started.is_set)
            ticks = 0
            for _ in range(30):
                await asyncio.sleep(0.01)
                ticks += 1
                assert watchdog.is_alive(), "事件循环被同步 runner 阻塞（看门狗已触发）"
                assert task.done() is False
            fake.gate.set()
            return ticks, await asyncio.wait_for(task, 5)

        try:
            ticks, result = asyncio.run(asyncio.wait_for(scenario(), 15))
        finally:
            watchdog.cancel()
            fake.gate.set()

        assert ticks == 30
        assert result.ok is True
        assert result.data["stdout"] == "python-ok\n"
        assert fake.run_calls[0]["name"].startswith("verbot-sbx-")
        # 工具级超时与 runner 120 秒契约取更严者：默认即 120。
        assert fake.run_calls[0]["timeout_s"] == 120

    def test_effective_timeout_takes_stricter(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        assert exec_tools._effective_timeout_seconds() == 120

        monkeypatch.setattr(settings, "sandbox_exec_timeout_seconds", 30)
        assert exec_tools._effective_timeout_seconds() == 30

        monkeypatch.setattr(settings, "sandbox_exec_timeout_seconds", 300)
        assert exec_tools._effective_timeout_seconds() == 120

        monkeypatch.setattr(settings, "sandbox_exec_timeout_seconds", 0)
        assert exec_tools._effective_timeout_seconds() == 120


# ---------------------------------------------------------------------------
# V-2：取消会终止容器且不吞 CancelledError
# ---------------------------------------------------------------------------


class TestCancel:
    def test_cancel_kills_container_and_propagates(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        fake = _GateExecutor()
        monkeypatch.setattr(runner, "get_sandbox_executor", lambda: fake)

        async def scenario():
            task = asyncio.create_task(exec_tools.shell_exec("sleep 30"))
            await _until(fake.started.is_set)
            name = fake.run_calls[0]["name"]
            task.cancel()
            with pytest.raises(asyncio.CancelledError):
                await task
            return name, task.cancelled(), exec_tools._get_semaphore().locked()

        name, cancelled, locked = asyncio.run(asyncio.wait_for(scenario(), 10))
        assert cancelled is True, "不得吞掉 CancelledError"
        assert fake.cancel_calls == [name], "取消必须实际调用 cancel(容器名)"
        assert locked is False, "取消后必须释放信号量"

    def test_cancel_while_waiting_for_slot_does_not_kill(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        monkeypatch.setattr(settings, "sandbox_max_concurrent", 1)
        fake = _GateExecutor()
        monkeypatch.setattr(runner, "get_sandbox_executor", lambda: fake)

        async def scenario():
            first = asyncio.create_task(exec_tools.code_exec("python", "print(1)"))
            await _until(fake.started.is_set)
            second = asyncio.create_task(exec_tools.code_exec("python", "print(2)"))
            await asyncio.sleep(0.05)
            assert len(fake.run_calls) == 1, "第二个任务应排队，不得启动容器"
            second.cancel()
            with pytest.raises(asyncio.CancelledError):
                await second

            fake.gate.set()
            await asyncio.wait_for(first, 5)
            # 名额释放后，新任务可以正常执行（信号量未被排队取消吞掉）。
            result = await asyncio.wait_for(exec_tools.code_exec("python", "print(3)"), 5)
            return result

        result = asyncio.run(asyncio.wait_for(scenario(), 15))
        assert result.ok is True
        assert fake.cancel_calls == [], "排队中的任务没有容器，不应调用 kill"


# ---------------------------------------------------------------------------
# V-3：有界并发 / 背压
# ---------------------------------------------------------------------------


class _ConcurrencyExecutor:
    def __init__(self) -> None:
        self.gate = threading.Event()
        self._lock = threading.Lock()
        self.active = 0
        self.max_active = 0
        self.started = 0

    def _run(self, *args, workspace_path=None, timeout_s=None, name=None):  # noqa: ANN001
        with self._lock:
            self.active += 1
            self.started += 1
            self.max_active = max(self.max_active, self.active)
        self.gate.wait(10)
        with self._lock:
            self.active -= 1
        return SandboxRunResult(ok=True, exit_code=0, stdout="ok\n", timeout_s=timeout_s or 120)

    def run_python(self, source, **kwargs):  # noqa: ANN001
        return self._run("python", source, **kwargs)

    def run_shell(self, command, **kwargs):  # noqa: ANN001
        return self._run("shell", command, **kwargs)

    def cancel(self, name: str) -> SandboxCancelResult:
        return SandboxCancelResult(name=name, found=True, killed=True)


class TestBoundedConcurrency:
    def test_limit_enforced(self, monkeypatch: pytest.MonkeyPatch) -> None:
        monkeypatch.setattr(settings, "sandbox_max_concurrent", 2)
        fake = _ConcurrencyExecutor()
        monkeypatch.setattr(runner, "get_sandbox_executor", lambda: fake)

        async def scenario():
            tasks = [
                asyncio.create_task(exec_tools.code_exec("python", f"print({i})"))
                for i in range(4)
            ]
            await _until(lambda: fake.started >= 2)
            await asyncio.sleep(0.15)
            assert fake.started == 2, "超出并发上限的任务必须排队"
            fake.gate.set()
            return await asyncio.wait_for(asyncio.gather(*tasks), 10)

        results = asyncio.run(asyncio.wait_for(scenario(), 20))
        assert all(r.ok for r in results)
        assert fake.started == 4
        assert fake.max_active == 2

    def test_reject_policy_returns_busy(self, monkeypatch: pytest.MonkeyPatch) -> None:
        monkeypatch.setattr(settings, "sandbox_max_concurrent", 1)
        monkeypatch.setattr(settings, "sandbox_queue_policy", "reject")
        fake = _GateExecutor()
        monkeypatch.setattr(runner, "get_sandbox_executor", lambda: fake)

        async def scenario():
            first = asyncio.create_task(exec_tools.code_exec("python", "print(1)"))
            await _until(fake.started.is_set)
            busy = await exec_tools.shell_exec("echo hi")
            fake.gate.set()
            first_result = await asyncio.wait_for(first, 5)
            return busy, first_result

        busy, first_result = asyncio.run(asyncio.wait_for(scenario(), 10))
        assert first_result.ok is True
        assert busy.ok is False
        assert "上限" in busy.message
        assert len(fake.run_calls) == 1, "被拒绝的任务不得启动容器"

    def test_queue_timeout_returns_busy(self, monkeypatch: pytest.MonkeyPatch) -> None:
        monkeypatch.setattr(settings, "sandbox_max_concurrent", 1)
        monkeypatch.setattr(settings, "sandbox_queue_timeout_seconds", 0.1)
        fake = _GateExecutor()
        monkeypatch.setattr(runner, "get_sandbox_executor", lambda: fake)

        async def scenario():
            first = asyncio.create_task(exec_tools.code_exec("python", "print(1)"))
            await _until(fake.started.is_set)
            started_at = time.monotonic()
            busy = await exec_tools.code_exec("python", "print(2)")
            waited = time.monotonic() - started_at
            fake.gate.set()
            await asyncio.wait_for(first, 5)
            return busy, waited

        busy, waited = asyncio.run(asyncio.wait_for(scenario(), 10))
        assert busy.ok is False
        assert "繁忙" in busy.message
        assert 0.05 <= waited < 3.0
        assert len(fake.run_calls) == 1

    def test_slot_released_after_exception(self, monkeypatch: pytest.MonkeyPatch) -> None:
        monkeypatch.setattr(settings, "sandbox_max_concurrent", 1)
        boom = _BoomExecutor()
        monkeypatch.setattr(runner, "get_sandbox_executor", lambda: boom)

        async def scenario():
            with pytest.raises(RuntimeError):
                await exec_tools.code_exec("python", "print(1)")
            assert exec_tools._get_semaphore().locked() is False, "异常后必须释放信号量"

            ok_exec = _StaticExecutor(
                SandboxRunResult(ok=True, exit_code=0, stdout="after-error\n")
            )
            monkeypatch.setattr(runner, "get_sandbox_executor", lambda: ok_exec)
            return await asyncio.wait_for(exec_tools.code_exec("python", "print(2)"), 5)

        result = asyncio.run(asyncio.wait_for(scenario(), 10))
        assert result.ok is True
        assert result.data["stdout"] == "after-error\n"


# ---------------------------------------------------------------------------
# 超时：工具层兜底
# ---------------------------------------------------------------------------


class TestTimeout:
    def test_tool_timeout_terminates_and_reports(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        monkeypatch.setattr(settings, "sandbox_exec_timeout_seconds", 1)
        monkeypatch.setattr(exec_tools, "_TOOL_TIMEOUT_GRACE_SECONDS", 0.3)
        fake = _GateExecutor()
        monkeypatch.setattr(runner, "get_sandbox_executor", lambda: fake)

        async def scenario():
            result = await exec_tools.code_exec("python", "while True: pass")
            return result

        try:
            result = asyncio.run(asyncio.wait_for(scenario(), 10))
        finally:
            fake.gate.set()

        assert result.ok is False
        assert result.data["timed_out"] is True
        assert "超时" in result.message and "1 秒" in result.message
        assert fake.run_calls[0]["timeout_s"] == 1
        assert fake.cancel_calls == [fake.run_calls[0]["name"]]


# ---------------------------------------------------------------------------
# runner 的 name 登记 / cancel（fake docker，不依赖真容器）
# ---------------------------------------------------------------------------


class TestRunnerCancelRegistry:
    def _install_fake_docker(
        self,
        monkeypatch: pytest.MonkeyPatch,
        *,
        kill_rc: int = 0,
    ) -> list[list[str]]:
        monkeypatch.setattr(runner.SandboxExecutor, "docker_path", lambda self: DOCKER)
        calls: list[list[str]] = []
        kill_done = threading.Event()

        def fake_run(argv, **kwargs):  # noqa: ANN001, ANN003
            argv = list(argv)
            calls.append(argv)
            if argv[1:2] == ["info"]:
                return _Proc(0, "29.9.2", "")
            if argv[1:2] == ["kill"]:
                kill_done.set()
                return _Proc(kill_rc, "", "")
            if argv[1:2] == ["run"]:
                kill_done.wait(5)
                return _Proc(137, "", "")
            return _Proc(0, "", "")

        monkeypatch.setattr(runner.subprocess, "run", fake_run)
        return calls

    def test_cancel_inflight_kills_container(self, monkeypatch: pytest.MonkeyPatch) -> None:
        calls = self._install_fake_docker(monkeypatch)

        async def scenario():
            ex = runner.SandboxExecutor()
            name = ex.new_container_name()
            task = asyncio.create_task(
                asyncio.to_thread(ex.run_python, "print(1)", name=name, timeout_s=30)
            )
            await _until(lambda: name in ex.active_names())
            outcome = await asyncio.to_thread(ex.cancel, name)
            result = await asyncio.wait_for(task, 10)
            return ex, name, outcome, result

        ex, name, outcome, result = asyncio.run(asyncio.wait_for(scenario(), 15))
        assert outcome.found is True
        assert outcome.killed is True
        kill_argv = next(a for a in calls if a[1:2] == ["kill"])
        assert kill_argv[2] == name
        assert result.exit_code == 137
        assert result.ok is False
        assert ex.active_names() == ()

    def test_cancel_before_start_blocks_container(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        calls = self._install_fake_docker(monkeypatch)
        ex = runner.SandboxExecutor()
        name = ex.new_container_name()

        outcome = ex.cancel(name)
        assert outcome.found is False
        assert "尚未启动" in outcome.detail

        result = ex.run_python("print(1)", name=name)
        assert result.cancelled is True
        assert result.ok is False
        assert not any(argv[1:2] == ["run"] for argv in calls)

    def test_cancel_rejects_foreign_container_name(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        calls = self._install_fake_docker(monkeypatch)
        outcome = runner.SandboxExecutor().cancel("postgres-prod")
        assert outcome.found is False
        assert outcome.killed is False
        assert "非法" in outcome.detail
        assert calls == []

    def test_kill_failure_is_reported_not_faked(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        # kill 返回非零；run 在收到 kill 后返回，保证 cancel 时仍在执行登记中。
        calls = self._install_fake_docker(monkeypatch, kill_rc=1)

        async def scenario():
            ex = runner.SandboxExecutor()
            name = ex.new_container_name()
            task = asyncio.create_task(
                asyncio.to_thread(ex.run_python, "print(1)", name=name, timeout_s=30)
            )
            await _until(lambda: name in ex.active_names())
            outcome = await asyncio.to_thread(ex.cancel, name)
            await asyncio.wait_for(task, 10)
            return outcome

        outcome = asyncio.run(asyncio.wait_for(scenario(), 15))
        assert outcome.found is True
        assert outcome.killed is False, "docker kill 失败不得伪称已终止"
        assert "失败" in outcome.detail
        assert any(argv[1:2] == ["kill"] for argv in calls)


# ---------------------------------------------------------------------------
# V-4：返回结构 / stderr 遮蔽回归（新路径）
# ---------------------------------------------------------------------------


class TestToolResultRegression:
    def test_stderr_host_path_masked_through_async_path(
        self, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
    ) -> None:
        ws = tmp_path / "ws"
        ws.mkdir()
        fake = _StaticExecutor(
            SandboxRunResult(
                ok=False,
                exit_code=1,
                stdout=f"{ws}/out.txt\n",
                stderr=f"FileNotFoundError: {ws}/missing.txt\n",
                elapsed_ms=9,
            )
        )
        monkeypatch.setattr(runner, "get_sandbox_executor", lambda: fake)

        result = asyncio.run(exec_tools.code_exec("python", "open('x')", workspace_path=str(ws)))
        assert result.ok is False
        assert str(ws) not in result.data["stdout"]
        assert str(ws) not in result.data["stderr"]
        assert "/workspace/out.txt" in result.data["stdout"]
        assert "/workspace/missing.txt" in result.data["stderr"]
        assert result.data["level"] == "L2"
        assert result.data["exit_code"] == 1
        assert result.data["timed_out"] is False
        assert result.data["sandbox_elapsed_ms"] == 9

    def test_config_defaults_and_validation(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        for name in (
            "SANDBOX_MAX_CONCURRENT",
            "SANDBOX_EXEC_TIMEOUT_SECONDS",
            "SANDBOX_QUEUE_POLICY",
            "SANDBOX_QUEUE_TIMEOUT_SECONDS",
        ):
            monkeypatch.delenv(name, raising=False)

        s = Settings(_env_file=None)
        assert s.sandbox_max_concurrent == 2
        assert s.sandbox_exec_timeout_seconds == 120
        assert s.sandbox_queue_policy == "wait"
        assert s.sandbox_queue_timeout_seconds == 0.0

        with pytest.raises(ValueError):
            Settings(_env_file=None, sandbox_max_concurrent=0)
        with pytest.raises(ValueError):
            Settings(_env_file=None, sandbox_exec_timeout_seconds=-1)
        with pytest.raises(ValueError):
            Settings(_env_file=None, sandbox_queue_policy="drop")


# ---------------------------------------------------------------------------
# 真 Docker：短命令 + sleep 取消（不可用时如实 skip）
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
        proc = subprocess.run([exe, "image", "inspect", image], capture_output=True, timeout=30)
    except (OSError, subprocess.SubprocessError):
        return False
    return proc.returncode == 0


_DOCKER = _docker_ready()
_EXEC_IMAGE = _image_ready(EXEC_IMAGE)
requires_real_sandbox = pytest.mark.skipif(
    not (_DOCKER and _EXEC_IMAGE),
    reason="Docker daemon 或预构建镜像不可用，跳过真容器取消验证（不用 fake 冒充）",
)


@requires_real_sandbox
class TestRealDocker:
    """真容器验证：短命令往返 + sleep 期间取消并确认容器被清理。"""

    def test_short_command_via_offloaded_tool(self) -> None:
        result = asyncio.run(
            asyncio.wait_for(exec_tools.code_exec("python", "print(6 * 7)"), 90)
        )
        assert result.ok is True, result.message
        assert "42" in result.data["stdout"]

    def test_cancel_sleep_kills_real_container(self) -> None:
        executor = get_sandbox_executor()
        container_name: str | None = None

        async def scenario():
            task = asyncio.create_task(
                exec_tools.code_exec("python", "import time; time.sleep(30)")
            )
            deadline = time.monotonic() + 60
            name = None
            while time.monotonic() < deadline:
                names = executor.active_names()
                if names:
                    name = names[0]
                    break
                await asyncio.sleep(0.05)
            assert name, "容器未在 60 秒内启动"
            started_at = time.monotonic()
            task.cancel()
            with pytest.raises(asyncio.CancelledError):
                await task
            elapsed = time.monotonic() - started_at
            return name, task.cancelled(), elapsed

        try:
            container_name, cancelled, elapsed = asyncio.run(
                asyncio.wait_for(scenario(), 120)
            )
            assert cancelled is True
            assert elapsed < 15, f"取消后 docker run 未及时返回（{elapsed:.1f}s）"

            # 确认容器已被清理（--rm 移除后 inspect 返回非零）。
            gone = False
            deadline = time.monotonic() + 10
            while time.monotonic() < deadline:
                proc = subprocess.run(
                    ["docker", "inspect", container_name], capture_output=True, timeout=30
                )
                if proc.returncode != 0:
                    gone = True
                    break
                time.sleep(0.2)
            assert gone, f"取消后容器仍残留：{container_name}"
        finally:
            if container_name:
                subprocess.run(["docker", "kill", container_name], capture_output=True, timeout=30)
                subprocess.run(
                    ["docker", "rm", "-f", container_name], capture_output=True, timeout=30
                )