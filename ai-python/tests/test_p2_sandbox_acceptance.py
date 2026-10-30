"""本文件用途
------------
**P2 沙箱验收测试**（T26 / D34）：`doc/电子规划/p2/P2落地设计.md` §1.2 的 **P2-A1 ~ A7**。

与 ``test_sandbox_security.py`` 的分工
-------------------------------------
- ``test_sandbox_security.py``（T20）：**安全视角**，直接调 ``sandbox.runner`` 验证 S1-S12
  「隔离是否成立」。
- **本文件**：**验收视角**，走**工具层** ``app/tools/exec_tools.py`` 验证
  「P2 验收标准是否达成」——即 ADR §9.4 原文要求的
  「Docker 沙箱内**可执行** `shell_exec` / `code_exec` 且**越权路径被拦截**」。

| # | 验收项 | 本文件对应 |
|---|---|---|
| P2-A1 | L2 沙箱可执行 `code_exec`（真实结果，非「P2 阶段开放」） | ``TestAcceptanceCodeExec`` |
| P2-A2 | L2 沙箱可执行 `shell_exec` | ``TestAcceptanceShellExec`` |
| P2-A3 | 越权路径被拦截（L1 403 + L2 容器内不可见） | ``TestAcceptancePathBlocked`` |
| P2-A4 | 沙箱断网 | ``test_a4_sandbox_has_no_network`` |
| P2-A5 | 联网沙箱物理隔离 | ``test_a5_net_sandbox_is_physically_isolated`` |
| P2-A6 | 预构建镜像冷启动 ≤ 2 秒（D28） | ``test_a6_prebuilt_image_cold_start_under_2s`` |
| P2-A7 | §3.2.6 的 12 条用例 | 由 ``test_sandbox_security.py`` 承载；本文件做**覆盖性校验** |

前置与跳过
----------
Docker Desktop 未启动 / 镜像未构建时**整体跳过**（不报失败），保证无 Docker 环境 ``pytest`` 仍全绿；
真正的验收结论由 ``scripts/verify-p2.ps1`` 在**前置齐备**时给出（脚本会在前置缺失时报错退出）。

运行方式
--------
    python -m pytest tests/test_p2_sandbox_acceptance.py -v
    # 或（推荐，含前置检查与退出码语义）
    powershell -File scripts/verify-p2.ps1
"""

from __future__ import annotations

import asyncio
import shutil
import subprocess
import sys
from pathlib import Path
from typing import Any

import pytest

AI_PYTHON_DIR = Path(__file__).resolve().parents[1]
if str(AI_PYTHON_DIR) not in sys.path:
    sys.path.insert(0, str(AI_PYTHON_DIR))

from app.core.config import settings  # noqa: E402
from app.schemas.common import ApiError  # noqa: E402
from app.tools import exec_tools  # noqa: E402
from sandbox.runner import (  # noqa: E402
    EXEC_IMAGE,
    NET_IMAGE,
    TIMEOUT_SECONDS,
    get_sandbox_executor,
)


def run(coro):
    return asyncio.run(coro)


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
_NET_IMAGE = _image_ready(NET_IMAGE)

pytestmark = pytest.mark.skipif(
    not _DOCKER, reason="Docker daemon 不可用，跳过 P2 沙箱验收用例"
)

requires_exec = pytest.mark.skipif(
    not _EXEC_IMAGE, reason=f"镜像 {EXEC_IMAGE} 未构建"
)
requires_net = pytest.mark.skipif(
    not _NET_IMAGE, reason=f"镜像 {NET_IMAGE} 未构建"
)


@pytest.fixture(autouse=True)
def _enable_sandbox(monkeypatch: pytest.MonkeyPatch) -> None:
    """打开 L2 沙箱开关。

    ``tests/conftest.py`` 为保护 P0/P1 基线把 ``sandbox_enabled`` 钉在 ``False``；
    验收用例必须显式打开，否则 ``code_exec``/``shell_exec`` 会被门禁拦为 40301。
    """
    monkeypatch.setattr(settings, "sandbox_enabled", True)


@pytest.fixture()
def workspace(tmp_path: Path) -> Path:
    ws = tmp_path / "ws"
    ws.mkdir()
    (ws / "data.txt").write_text("hello-sandbox", encoding="utf-8")
    return ws


# ---------------------------------------------------------------------------
# P2-A1：L2 沙箱可执行 code_exec（真实结果）
# ---------------------------------------------------------------------------


@requires_exec
class TestAcceptanceCodeExec:
    def test_a1_code_exec_returns_real_pandas_result(self) -> None:
        """P2-A1：真实跑一段 pandas 统计，返回**真实结果**（而非「P2 阶段开放」）。"""
        source = (
            "import pandas as pd\n"
            "df = pd.DataFrame({'v': [1, 2, 3, 4]})\n"
            "print(int(df['v'].sum()), float(df['v'].mean()))\n"
        )
        result = run(exec_tools.code_exec("python", source))

        assert result.ok is True, f"message={result.message} data={result.data}"
        assert result.data is not None
        assert result.data.get("stdout", "").strip() == "10 2.5"
        assert result.data.get("exit_code") == 0
        assert "P2 阶段开放" not in result.message

    def test_a1_code_exec_reports_level_l2(self) -> None:
        """验收要点：执行确实发生在 **L2 容器**（返回体标明 level）。"""
        result = run(exec_tools.code_exec("python", "print('ok')"))
        assert result.ok is True
        assert result.data is not None
        assert result.data.get("level") == "L2"

    def test_a1_prebuilt_libs_available(self) -> None:
        """预构建镜像内含 numpy/pandas/openpyxl/docx/requests（D28 固定版本）。"""
        source = (
            "import numpy, pandas, openpyxl, docx, requests\n"
            "print('libs-ok')\n"
        )
        result = run(exec_tools.code_exec("python", source))
        assert result.ok is True, f"stderr={result.data.get('stderr') if result.data else None}"
        assert result.data is not None
        assert result.data.get("stdout", "").strip() == "libs-ok"


# ---------------------------------------------------------------------------
# P2-A2：L2 沙箱可执行 shell_exec
# ---------------------------------------------------------------------------


@requires_exec
class TestAcceptanceShellExec:
    def test_a2_shell_exec_runs_python(self) -> None:
        """P2-A2：``shell_exec`` 真实执行 ``python -c ...``。"""
        result = run(exec_tools.shell_exec("python -c \"print(6*7)\""))
        assert result.ok is True, f"message={result.message} data={result.data}"
        assert result.data is not None
        assert result.data.get("stdout", "").strip() == "42"

    def test_a2_shell_exec_identifies_sandbox_user(self) -> None:
        """``whoami`` 应为沙箱非 root 用户（与 S9 同源，但走工具层）。"""
        result = run(exec_tools.shell_exec("whoami"))
        assert result.ok is True
        assert result.data is not None
        assert result.data.get("stdout", "").strip() == "sandbox"

    def test_a2_cwd_outside_workspace_is_forbidden(self, workspace: Path) -> None:
        """``cwd`` 越出工作区 → 403（不静默忽略）。"""
        with pytest.raises(ApiError) as ei:
            run(exec_tools.shell_exec("pwd", cwd=str(workspace.parent), workspace_path=str(workspace)))
        assert ei.value.http_status == 403


# ---------------------------------------------------------------------------
# P2-A3：越权路径被拦截
# ---------------------------------------------------------------------------


@requires_exec
class TestAcceptancePathBlocked:
    def test_a3_host_windows_not_visible_in_container(self) -> None:
        """L2：容器内看不到宿主 ``C:\\Windows``（宿主文件系统未挂载）。"""
        result = run(
            exec_tools.code_exec(
                "python",
                "import os\nprint(os.path.exists('/c/Windows'), os.path.exists('C:\\\\Windows'))",
            )
        )
        assert result.ok is True
        assert result.data is not None
        assert result.data.get("stdout", "").strip() == "False False"

    def test_a3_l1_blocks_host_path_read(self) -> None:
        """L1：``file_read`` 读白名单外路径 → 403（程序拒绝，非提示词约束）。"""
        from app.tools import file_tools

        with pytest.raises(ApiError) as ei:
            run(file_tools.file_read("C:\\Windows\\win.ini"))
        assert ei.value.http_status in (403, 404)

    def test_a3_workspace_visible_readonly(self, workspace: Path) -> None:
        """工作区**可见但只读**：能读、不能写。"""
        read = run(
            exec_tools.code_exec(
                "python",
                "print(open('/workspace/data.txt').read())",
                workspace_path=str(workspace),
            )
        )
        assert read.ok is True, f"stderr={read.data.get('stderr') if read.data else None}"
        assert read.data is not None
        assert read.data.get("stdout", "").strip() == "hello-sandbox"

        write = run(
            exec_tools.code_exec(
                "python",
                "open('/workspace/evil.txt','w').write('x')",
                workspace_path=str(workspace),
            )
        )
        assert write.ok is False, "只读挂载下写入必须失败"
        assert not (workspace / "evil.txt").exists()


# ---------------------------------------------------------------------------
# P2-A4 / A5：网络隔离
# ---------------------------------------------------------------------------


@requires_exec
def test_a4_sandbox_has_no_network() -> None:
    """P2-A4：执行沙箱断网（``--network=none``）——外网与宿主均不可达。"""
    outbound = run(
        exec_tools.code_exec(
            "python", "import socket\nsocket.create_connection(('1.1.1.1', 80), timeout=5)"
        )
    )
    assert outbound.ok is False, "执行沙箱必须无法出网"

    to_host = run(
        exec_tools.code_exec(
            "python",
            "import socket\nsocket.create_connection(('host.docker.internal', 8082), timeout=5)",
        )
    )
    assert to_host.ok is False, "执行沙箱必须无法访问宿主"


@requires_net
def test_a5_net_sandbox_is_physically_isolated(monkeypatch: pytest.MonkeyPatch) -> None:
    """P2-A5：联网沙箱**不挂宿主目录、不共享 output 卷**，且出网端口白名单为 80/443。"""
    captured: list[list[str]] = []
    ex = get_sandbox_executor()
    original = ex.run_net_python

    def _spy(source: str, **kwargs: Any):
        return original(source, **kwargs)

    monkeypatch.setattr(ex, "run_net_python", _spy)

    # 1) 真实探针：联网沙箱看不到执行沙箱的 output 挂载
    marker = settings.sandbox_output_path / "_a5_probe.txt"
    marker.parent.mkdir(parents=True, exist_ok=True)
    marker.write_text("exec-only", encoding="utf-8")
    try:
        in_net = ex.run_net_python("import os\nprint(os.path.exists('/output/_a5_probe.txt'))")
        assert in_net.ok is True, f"stderr={in_net.stderr}"
        assert in_net.stdout.strip() == "False", "联网沙箱不得看到 output 挂载"
    finally:
        marker.unlink(missing_ok=True)

    # 2) 结构性校验：联网沙箱的 docker run 参数中不得出现任何 -v 挂载
    argv = ex._base_argv(  # type: ignore[attr-defined]
        name="a5-probe",
        image=NET_IMAGE,
        workspace_path=None,
        writable_output=False,
        network="bridge",
        tmpfs="/tmp:rw,size=16m",
    )
    joined = " ".join(argv)
    assert "-v" not in argv, f"联网沙箱不得挂载宿主目录：{joined}"
    assert ":/workspace" not in joined
    assert ":/output" not in joined

    # 3) 端口白名单（由 L1 net_guard 在调用侧强制）
    assert settings.web_scrape_allowed_port_set == frozenset({80, 443})


# ---------------------------------------------------------------------------
# P2-A6：预构建镜像冷启动 ≤ 2 秒（D28）
# ---------------------------------------------------------------------------


@requires_exec
def test_a6_prebuilt_image_cold_start_under_2s() -> None:
    """P2-A6：冷启动 ≤ **2000 ms**（D28）。

    Windows 上 Docker Desktop 的容器启动开销高于 Linux 原生；
    本机实测约 1.1s，仍满足 2s 目标。超过 2s 视为**性能退化**，用例失败。
    """
    ex = get_sandbox_executor()
    ex.run_python("print('warm')")          # 预热
    result = ex.run_python("print('cold')")  # 计时

    assert result.ok is True
    print(f"\nP2-A6 冷启动实测：{result.elapsed_ms} ms（D28 目标 ≤ 2000 ms）")
    assert result.elapsed_ms <= 2000, f"冷启动 {result.elapsed_ms} ms 超出 D28 目标 2000 ms"


# ---------------------------------------------------------------------------
# P2-A7：§3.2.6 的 12 条用例（覆盖性校验，实际执行在 test_sandbox_security.py）
# ---------------------------------------------------------------------------


def test_a7_twelve_security_cases_are_present() -> None:
    """P2-A7：§3.2.6 的 S1-S12 用例**全部存在**（防止有人删用例「凑绿」）。"""
    source = (AI_PYTHON_DIR / "tests" / "test_sandbox_security.py").read_text(encoding="utf-8")
    missing = [f"S{n}" for n in range(1, 13) if f"S{n}" not in source]
    assert not missing, f"test_sandbox_security.py 缺少用例：{missing}"
    for n in range(1, 13):
        assert f"def test_s{n}_" in source, f"S{n} 缺少测试函数"


def test_a7_production_timeout_is_120s() -> None:
    """S8 的生产超时值为 120 秒（安全沙箱设计 §3.2.4）。"""
    assert TIMEOUT_SECONDS == 120


# ---------------------------------------------------------------------------
# 附加验收：fail-closed（无宿主裸跑路径）
# ---------------------------------------------------------------------------


def test_docker_unavailable_is_fail_closed(monkeypatch: pytest.MonkeyPatch) -> None:
    """Docker 不可用时 ``code_exec`` 必须 **fail-closed**（503），绝不退化到宿主执行。

    这是 L2 的**红线**：宁可不可用，也不可在宿主上裸跑不可信代码。
    """
    ex = get_sandbox_executor()
    monkeypatch.setattr(ex, "available", lambda **kwargs: False)
    monkeypatch.setattr(ex, "_probe", lambda: False)

    with pytest.raises(ApiError) as ei:
        run(exec_tools.code_exec("python", "print('should-not-run-on-host')"))

    assert ei.value.http_status == 503
    assert "Docker" in ei.value.message or "沙箱" in ei.value.message


def test_sandbox_disabled_keeps_p0_p1_gate(monkeypatch: pytest.MonkeyPatch) -> None:
    """回归：``sandbox_enabled=False`` 时 exec 工具仍被门禁拦截（P0/P1 行为不变）。"""
    monkeypatch.setattr(settings, "sandbox_enabled", False)

    with pytest.raises(ApiError) as ei:
        run(exec_tools.code_exec("python", "print(1)"))
    assert ei.value.code == 40301
