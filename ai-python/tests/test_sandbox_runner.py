"""本文件用途
------------
L2 沙箱执行器（``ai-python/sandbox/runner.py``）与沙箱工具（``app/tools/exec_tools.py``）
的**单元测试**：参数拼装 / 超时终止 / 输出截断 / fail-closed 门禁。

**本文件不依赖 Docker**（``subprocess.run`` 全部被替换），
真实容器行为见 ``tests/test_sandbox_security.py``（S1-S12）。

依据
----
- ``doc/安全沙箱设计.md`` §四（容器参数）/ §3.4（门禁）
- ``doc/电子规划/p2/P2落地设计.md`` §3.2.4（只改阶段开关，不改 L1 校验逻辑）
- ADR D15 / D27 / D28 / D44
"""

from __future__ import annotations

import subprocess
import sys
from pathlib import Path

import pytest

AI_PYTHON_DIR = Path(__file__).resolve().parents[1]
if str(AI_PYTHON_DIR) not in sys.path:
    sys.path.insert(0, str(AI_PYTHON_DIR))

import sandbox.runner as runner  # noqa: E402
from app.core.config import settings  # noqa: E402
from app.safety.sandbox_guard import (  # noqa: E402
    ToolBlockedError,
    is_tool_blocked,
    sandbox_config_snapshot,
    sandbox_exec_enabled,
)
from app.schemas.common import ApiError  # noqa: E402
from app.tools import exec_tools  # noqa: E402

DOCKER = "/usr/bin/docker"


class _Proc:
    """假的 ``subprocess.CompletedProcess``。"""

    def __init__(self, returncode: int = 0, stdout: str = "", stderr: str = "") -> None:
        self.returncode = returncode
        self.stdout = stdout
        self.stderr = stderr


@pytest.fixture()
def fake_docker(monkeypatch: pytest.MonkeyPatch) -> list[list[str]]:
    """把 ``docker_path`` 与 ``subprocess.run`` 全部替换，返回调用记录。"""
    monkeypatch.setattr(runner.SandboxExecutor, "docker_path", lambda self: DOCKER)
    calls: list[list[str]] = []

    def fake_run(argv, **kwargs):  # noqa: ANN001, ANN003
        argv = list(argv)
        calls.append(argv)
        if argv[1:2] == ["info"]:
            return _Proc(0, "29.6.2", "")
        if argv[1:2] == ["kill"]:
            return _Proc(0, "", "")
        return _Proc(0, "ok-output", "")

    monkeypatch.setattr(runner.subprocess, "run", fake_run)
    return calls


class TestTruncate:
    def test_short_text_untouched(self) -> None:
        text, cut = runner._truncate("abc", limit=10)
        assert text == "abc"
        assert cut is False

    def test_long_text_marked(self) -> None:
        text, cut = runner._truncate("x" * 100, limit=10)
        assert cut is True
        assert text.startswith("x" * 10)
        assert "输出已截断" in text


class TestAvailability:
    def test_no_docker_binary_is_unavailable(self, monkeypatch: pytest.MonkeyPatch) -> None:
        monkeypatch.setattr(runner.SandboxExecutor, "docker_path", lambda self: None)
        assert runner.SandboxExecutor().available() is False

    def test_assert_available_raises_when_down(self, monkeypatch: pytest.MonkeyPatch) -> None:
        monkeypatch.setattr(runner.SandboxExecutor, "docker_path", lambda self: None)
        with pytest.raises(runner.SandboxUnavailableError) as exc:
            runner.SandboxExecutor().assert_available()
        assert exc.value.http_status == 503

    def test_daemon_error_is_unavailable(self, monkeypatch: pytest.MonkeyPatch) -> None:
        monkeypatch.setattr(runner.SandboxExecutor, "docker_path", lambda self: DOCKER)
        monkeypatch.setattr(
            runner.subprocess, "run", lambda argv, **kw: _Proc(1, "", "cannot connect")
        )
        assert runner.SandboxExecutor().available() is False


class TestArgvConstruction:
    """§四 的容器参数必须逐项出现在 docker run 命令里（不得自行改数值）。"""

    def test_run_python_flags(self, fake_docker: list[list[str]]) -> None:
        result = runner.SandboxExecutor().run_python("print(1)", workspace_path=str(AI_PYTHON_DIR))
        assert result.ok is True

        argv = fake_docker[-1]
        assert argv[0] == DOCKER
        assert argv[1] == "run"
        for flag in (
            "--rm",
            f"--memory={runner.MEMORY_LIMIT}",
            f"--cpus={runner.CPU_LIMIT}",
            "--network=none",
            "--read-only",
            f"--user={runner.CONTAINER_USER}",
            "--cap-drop=ALL",
            "--security-opt=no-new-privileges",
            f"--pids-limit={runner.PIDS_LIMIT}",
        ):
            assert flag in argv, f"缺少容器参数 {flag}"
        assert runner.TMPFS_TMP in argv
        assert runner.EXEC_IMAGE in argv
        assert argv[-3:] == ["python", "-c", "print(1)"]

        joined = " ".join(argv)
        assert ":/workspace:ro" in joined      # 工作区只读
        assert ":/output:rw" in joined          # output 可写
        assert "--timeout" not in joined        # docker run 没有 --timeout（陷阱①）

    def test_run_python_without_workspace_omits_mount(self, fake_docker: list[list[str]]) -> None:
        runner.SandboxExecutor().run_python("print(1)")
        joined = " ".join(fake_docker[-1])
        assert ":/workspace:ro" not in joined
        assert ":/output:rw" in joined

    def test_run_shell_uses_sh_c(self, fake_docker: list[list[str]]) -> None:
        runner.SandboxExecutor().run_shell("echo hi")
        assert fake_docker[-1][-3:] == ["sh", "-c", "echo hi"]

    def test_net_sandbox_has_no_host_mounts(self, fake_docker: list[list[str]]) -> None:
        """D27：联网沙箱不得挂载任何宿主目录。"""
        runner.SandboxExecutor().run_net_python("print(1)")
        argv = fake_docker[-1]
        assert "--network=bridge" in argv
        assert runner.NET_IMAGE in argv
        joined = " ".join(argv)
        assert ":/workspace" not in joined
        assert ":/output" not in joined
        assert "-v" not in argv
        # 不设 /workspace 工作目录（否则 Docker 会创建同名空目录，误导隔离判断）
        assert argv[argv.index("--workdir") + 1] == "/tmp"

    def test_uses_unique_container_name(self, fake_docker: list[list[str]]) -> None:
        ex = runner.SandboxExecutor()
        ex.run_python("print(1)")
        ex.run_python("print(2)")
        names = [argv[argv.index("--name") + 1] for argv in fake_docker if "--name" in argv]
        assert len(set(names)) == len(names) >= 2


class TestTimeout:
    def test_timeout_kills_container(self, monkeypatch: pytest.MonkeyPatch) -> None:
        monkeypatch.setattr(runner.SandboxExecutor, "docker_path", lambda self: DOCKER)
        calls: list[list[str]] = []

        def fake_run(argv, **kwargs):  # noqa: ANN001, ANN003
            argv = list(argv)
            calls.append(argv)
            if argv[1:2] == ["info"]:
                return _Proc(0, "29.6.2", "")
            if argv[1:2] == ["kill"]:
                return _Proc(0, "", "")
            raise subprocess.TimeoutExpired(cmd=argv, timeout=120, output=b"partial")

        monkeypatch.setattr(runner.subprocess, "run", fake_run)

        result = runner.SandboxExecutor().run_python("while True: pass")
        assert result.timed_out is True
        assert result.ok is False
        assert result.exit_code == -1
        assert "partial" in result.stdout
        # 必须发出 docker kill，且 kill 的容器名与 run 的 --name 一致
        run_argv = next(a for a in calls if a[1:2] == ["run"])
        kill_argv = next(a for a in calls if a[1:2] == ["kill"])
        assert kill_argv[2] == run_argv[run_argv.index("--name") + 1]

    def test_nonzero_exit_is_not_ok(self, monkeypatch: pytest.MonkeyPatch) -> None:
        monkeypatch.setattr(runner.SandboxExecutor, "docker_path", lambda self: DOCKER)

        def fake_run(argv, **kwargs):  # noqa: ANN001, ANN003
            argv = list(argv)
            if argv[1:2] == ["info"]:
                return _Proc(0, "29.6.2", "")
            return _Proc(1, "", "Traceback: boom")

        monkeypatch.setattr(runner.subprocess, "run", fake_run)
        result = runner.SandboxExecutor().run_python("raise SystemExit(1)")
        assert result.ok is False
        assert result.exit_code == 1
        assert "boom" in result.stderr


class TestExecToolsGate:
    """门禁：``SANDBOX_ENABLED=false``（P0/P1 形态）时两个工具必须被拦。"""

    def test_blocked_when_sandbox_disabled(self, monkeypatch: pytest.MonkeyPatch) -> None:
        monkeypatch.setattr(settings, "sandbox_enabled", False)
        assert sandbox_exec_enabled() is False
        assert is_tool_blocked("code_exec") is True
        assert is_tool_blocked("shell_exec") is True
        with pytest.raises(ToolBlockedError):
            import asyncio

            asyncio.run(exec_tools.code_exec("python", "print(1)"))

    def test_opened_when_sandbox_enabled(self, monkeypatch: pytest.MonkeyPatch) -> None:
        monkeypatch.setattr(settings, "sandbox_enabled", True)
        assert sandbox_exec_enabled() is True
        assert is_tool_blocked("code_exec") is False
        assert is_tool_blocked("shell_exec") is False
        assert is_tool_blocked("file_read") is False  # 只读工具不受影响

    def test_snapshot_exposes_exec_switch(self, monkeypatch: pytest.MonkeyPatch) -> None:
        monkeypatch.setattr(settings, "sandbox_enabled", True)
        assert sandbox_config_snapshot()["exec_tools_open"] is True


class TestExecToolsValidation:
    """参数校验发生在门禁之后、容器启动之前（不需要 Docker）。"""

    @pytest.fixture(autouse=True)
    def _open_gate(self, monkeypatch: pytest.MonkeyPatch) -> None:
        monkeypatch.setattr(settings, "sandbox_enabled", True)

    def test_unsupported_language_returns_not_ok(self) -> None:
        import asyncio

        result = asyncio.run(exec_tools.code_exec("bash", "echo hi"))
        assert result.ok is False
        assert "不支持" in result.message

    def test_empty_source_rejected(self) -> None:
        import asyncio

        with pytest.raises(ApiError):
            asyncio.run(exec_tools.code_exec("python", "   "))

    def test_empty_command_rejected(self) -> None:
        import asyncio

        with pytest.raises(ApiError):
            asyncio.run(exec_tools.shell_exec("  "))

    def test_cwd_outside_workspace_rejected(self, tmp_path: Path) -> None:
        import asyncio

        ws = tmp_path / "ws"
        ws.mkdir()
        outside = tmp_path / "other"
        outside.mkdir()
        with pytest.raises(ApiError):
            asyncio.run(
                exec_tools.shell_exec("ls", str(outside), workspace_path=str(ws))
            )

    def test_sanitize_masks_host_paths(self) -> None:
        text = exec_tools._sanitize(
            f"{settings.sandbox_output_path}/a.txt", workspace_path=None
        )
        assert str(settings.sandbox_output_path) not in text
        assert text.startswith("/output")


class TestExecToolsWiring:
    """``exec_tools`` → ``sandbox.runner`` 的接线（用假执行器，不需要 Docker）。"""

    @pytest.fixture(autouse=True)
    def _open_gate(self, monkeypatch: pytest.MonkeyPatch) -> None:
        monkeypatch.setattr(settings, "sandbox_enabled", True)

    def _fake_executor(self, monkeypatch: pytest.MonkeyPatch, captured: dict) -> None:
        class _Fake:
            def run_python(self, source, *, workspace_path=None, timeout_s=None, name=None):  # noqa: ANN001
                captured.update(kind="python", source=source, workspace_path=workspace_path)
                return runner.SandboxRunResult(ok=True, exit_code=0, stdout="42\n", elapsed_ms=3)

            def run_shell(self, command, *, workspace_path=None, timeout_s=None, name=None):  # noqa: ANN001
                captured.update(kind="shell", command=command, workspace_path=workspace_path)
                return runner.SandboxRunResult(ok=True, exit_code=0, stdout="sandbox\n", elapsed_ms=4)

        monkeypatch.setattr(runner, "get_sandbox_executor", lambda: _Fake())

    def test_code_exec_routes_to_runner(self, monkeypatch: pytest.MonkeyPatch) -> None:
        import asyncio

        captured: dict = {}
        self._fake_executor(monkeypatch, captured)

        result = asyncio.run(
            exec_tools.code_exec("python", "print(42)", workspace_path="/ws", agent_id=1)
        )
        assert captured["kind"] == "python"
        assert captured["source"] == "print(42)"
        assert captured["workspace_path"] == "/ws"
        assert result.ok is True
        assert result.data["level"] == "L2"
        assert result.data["stdout"] == "42\n"

    def test_shell_exec_routes_to_runner(self, monkeypatch: pytest.MonkeyPatch) -> None:
        import asyncio

        captured: dict = {}
        self._fake_executor(monkeypatch, captured)

        result = asyncio.run(
            exec_tools.shell_exec("whoami", workspace_path="/ws", agent_id=1)
        )
        assert captured["kind"] == "shell"
        assert captured["command"].endswith("whoami")
        assert captured["command"].startswith("cd /workspace")
        assert result.ok is True
        assert result.data["cwd"] == "/workspace"

    def test_timeout_surfaces_in_message(self, monkeypatch: pytest.MonkeyPatch) -> None:
        import asyncio

        class _Timeout:
            def run_python(self, source, *, workspace_path=None, timeout_s=None, name=None):  # noqa: ANN001
                return runner.SandboxRunResult(
                    ok=False, exit_code=-1, timed_out=True, elapsed_ms=120000
                )

        monkeypatch.setattr(runner, "get_sandbox_executor", lambda: _Timeout())
        result = asyncio.run(exec_tools.code_exec("python", "while True: pass"))
        assert result.ok is False
        assert "超时" in result.message
        assert result.data["timed_out"] is True


def _posix(path: object) -> str:
    return str(path).replace("\\", "/")


def test_host_path_maps_container_workspace_and_output(tmp_path, monkeypatch) -> None:
    host_ws = tmp_path / "host-ws"
    host_out = tmp_path / "host-out"
    monkeypatch.setenv("SANDBOX_HOST_WORKSPACE_ROOT", str(host_ws))
    monkeypatch.setenv("SANDBOX_CONTAINER_WORKSPACE_ROOT", "/workspaces")
    monkeypatch.setenv("SANDBOX_HOST_OUTPUT_DIR", str(host_out))
    container_out = tmp_path / "container-out"
    monkeypatch.setattr(settings, "sandbox_output_dir", str(container_out), raising=False)

    mapped_ws = runner._host_path("/workspaces/demo/sub")
    mapped_out = runner._host_path(str(container_out / "file.txt"))
    passthrough = runner._host_path("/tmp/other")

    assert mapped_ws == _posix((host_ws / "demo" / "sub"))
    assert mapped_out == _posix((host_out / "file.txt"))
    assert passthrough == str(Path("/tmp/other").expanduser().resolve(strict=False))


def test_host_path_prefers_output_root_inside_workspace(monkeypatch) -> None:
    """产出根嵌在工作区挂载点内时（/workspaces/output），必须映射到独立宿主 output。"""
    monkeypatch.setenv("SANDBOX_HOST_WORKSPACE_ROOT", "/host/ws")
    monkeypatch.setenv("SANDBOX_CONTAINER_WORKSPACE_ROOT", "/workspaces")
    monkeypatch.setenv("SANDBOX_HOST_OUTPUT_DIR", "/host/out")
    monkeypatch.setattr(settings, "sandbox_output_dir", "/workspaces/output", raising=False)

    assert runner._host_path("/workspaces/output/report.xlsx") == "/host/out/report.xlsx"
    assert runner._host_path("/workspaces/demo/note.txt") == "/host/ws/demo/note.txt"
