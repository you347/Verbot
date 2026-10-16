"""本文件用途
------------
L2 Docker 沙箱执行器：把不可信代码 / Shell 命令放进隔离容器执行。

依据契约
--------
- ``doc/安全沙箱设计.md``
  - §二 / §2.2：两层隔离 + **联网沙箱与执行沙箱必须物理隔离**（D27）
  - §四：容器参数（内存 256m / CPU 0.5 / `--network=none` / `--read-only` /
    工作区只读 + ``output/`` 可写 / `--user=1000:1000` / **超时 120 秒**）
  - §八：审计日志（执行记录 INFO；超时 WARN；容器启动失败 ERROR）
- ``doc/架构决策记录.md`` D15 / D27 / D28（预构建镜像）/ D44（门禁与容器同批交付）

主要责任模块
------------
``ai-python/sandbox/``；由 ``app/tools/exec_tools.py`` 调用，
经 ``app/safety/sandbox_guard.py`` 门禁后进入。

设计原则
--------
1. **fail-closed**：Docker 不可用 / 沙箱未启用时**直接拒绝**，绝不退化为宿主裸跑。
2. **不得改数值**：§四 的容器参数在此集中定义，禁止在别处复制或放宽。
3. **超时**：``docker run`` **没有** ``--timeout`` 参数，必须由 ``subprocess`` 超时后
   ``docker kill <name>`` 强制终止（故每次执行都带 ``--name``）。
4. **不回显敏感信息**：容器 stderr 可能含宿主路径，仅在 ``data`` 内返回、
   日志只记摘要（长度 + 退出码），不整体打印。
"""

from __future__ import annotations

import logging
import shutil
import subprocess
import time
import uuid
from dataclasses import dataclass
from pathlib import Path
from typing import Optional, Sequence

from app.core.config import settings
from app.schemas.common import ApiError, ErrorCode

logger = logging.getLogger(__name__)

# ---------------------------------------------------------------------------
# 容器参数（doc/安全沙箱设计.md §四 —— 不得自行改数值）
# ---------------------------------------------------------------------------

#: 执行沙箱镜像（预构建固定版本，D28）
EXEC_IMAGE = "verbot-sandbox:py3.13-prebuilt"
#: 联网沙箱镜像（Playwright 渲染型抓取，D27）
NET_IMAGE = "verbot-sandbox:py3.13-net"

MEMORY_LIMIT = "256m"
CPU_LIMIT = "0.5"
TIMEOUT_SECONDS = 120
CONTAINER_USER = "1000:1000"
#: 只读根文件系统下唯一可写的临时区（§四「--read-only + 临时挂载」）
TMPFS_TMP = "/tmp:rw,size=64m"
#: 联网沙箱临时区（不挂宿主目录，故给稍大配额）
TMPFS_TMP_NET = "/tmp:rw,size=128m"

#: 单次返回给模型的输出上限（超出置 ``truncated=True``，禁止静默截断）
MAX_OUTPUT_CHARS = 20000

#: 沙箱目录（本文件所在目录）
SANDBOX_DIR = Path(__file__).resolve().parent


class SandboxUnavailableError(ApiError):
    """沙箱不可用（Docker 守护进程未运行 / 镜像缺失 / 沙箱未启用）。

    复用冻结码 ``INTERNAL_ERROR``(50001) + HTTP **503**，与「自身未实现」(501) 区分。
    **不得**把 docker 原始 stderr 回显给客户端（可能含宿主路径）。
    """

    def __init__(self, message: str = "沙箱服务不可用，请确认 Docker Desktop 已启动") -> None:
        super().__init__(code=ErrorCode.INTERNAL_ERROR, message=message, http_status=503)


@dataclass(frozen=True)
class SandboxRunResult:
    """一次沙箱执行的结果。"""

    ok: bool
    exit_code: int
    stdout: str = ""
    stderr: str = ""
    timed_out: bool = False
    truncated: bool = False
    elapsed_ms: int = 0


def _host_path(path: str | Path) -> str:
    """把宿主路径转为 Docker Desktop 可接受的绑定挂载形式。"""
    return str(Path(path).expanduser().resolve(strict=False))


def _truncate(text: str, limit: int = MAX_OUTPUT_CHARS) -> tuple[str, bool]:
    """截断超长输出；返回 ``(文本, 是否被截断)``。"""
    if len(text) <= limit:
        return text, False
    return text[:limit] + f"\n...[输出已截断，原长 {len(text)} 字符]", True


def _decode(raw: object) -> str:
    """把 ``TimeoutExpired`` 携带的 bytes/str 输出统一解码。"""
    if raw is None:
        return ""
    if isinstance(raw, bytes):
        return raw.decode("utf-8", errors="replace")
    return str(raw)


class SandboxExecutor:
    """按 §四 参数拼 ``docker run`` 并执行；进程内单例。"""

    def __init__(self, docker: str = "docker") -> None:
        self._docker = docker
        self._available: Optional[bool] = None

    # -- 可用性 -------------------------------------------------------------

    def docker_path(self) -> Optional[str]:
        """返回 docker 可执行文件路径；未安装则 None。"""
        return shutil.which(self._docker)

    def available(self, *, refresh: bool = False) -> bool:
        """Docker 守护进程是否可用（结果缓存；``refresh=True`` 强制重探）。"""
        if self._available is None or refresh:
            self._available = self._probe()
        return bool(self._available)

    def _probe(self) -> bool:
        exe = self.docker_path()
        if exe is None:
            logger.warning("未找到 docker 可执行文件，沙箱不可用")
            return False
        try:
            proc = subprocess.run(
                [exe, "info", "--format", "{{.ServerVersion}}"],
                capture_output=True,
                timeout=15,
                check=False,
            )
        except (OSError, subprocess.SubprocessError) as exc:
            logger.warning("Docker daemon 探测失败：%s", type(exc).__name__)
            return False
        return proc.returncode == 0

    def assert_available(self) -> None:
        """沙箱可用性断言（fail-closed）。"""
        if not self.available():
            logger.error("Docker daemon 未运行，请启动 Docker Desktop")
            raise SandboxUnavailableError()

    # -- 参数拼装 -----------------------------------------------------------

    def _mounts(self, *, workspace_path: Optional[str], writable_output: bool) -> list[str]:
        """绑定挂载：工作区**只读**、``output/`` **可写**（§四）。"""
        mounts: list[str] = []
        if workspace_path:
            mounts += ["-v", f"{_host_path(workspace_path)}:/workspace:ro"]
        if writable_output:
            output_dir = settings.sandbox_output_path
            output_dir.mkdir(parents=True, exist_ok=True)
            mounts += ["-v", f"{_host_path(output_dir)}:/output:rw"]
        return mounts

    def _base_argv(
        self,
        *,
        name: str,
        image: str,
        workspace_path: Optional[str],
        writable_output: bool,
        network: str,
        tmpfs: str,
        workdir: str = "/workspace",
    ) -> list[str]:
        exe = self.docker_path()
        if exe is None:  # pragma: no cover - 由 assert_available 先行拦截
            raise SandboxUnavailableError()
        argv = [
            exe, "run", "--rm", "--name", name,
            f"--memory={MEMORY_LIMIT}",
            f"--cpus={CPU_LIMIT}",
            f"--network={network}",
            "--read-only",
            "--tmpfs", tmpfs,
            f"--user={CONTAINER_USER}",
            "--workdir", workdir,
            # 只读根 + 无 home 目录：把 HOME 指到 tmpfs，避免库写缓存报错
            "-e", "HOME=/tmp",
            "-e", "PYTHONDONTWRITEBYTECODE=1",
            *self._mounts(workspace_path=workspace_path, writable_output=writable_output),
            image,
        ]
        return argv

    # -- 执行 ---------------------------------------------------------------

    def _execute(self, argv: Sequence[str], *, name: str, timeout_s: int) -> SandboxRunResult:
        start = time.perf_counter()
        timed_out = False
        try:
            proc = subprocess.run(
                list(argv),
                capture_output=True,
                text=True,
                encoding="utf-8",
                errors="replace",
                timeout=timeout_s,
                check=False,
            )
            exit_code = proc.returncode
            stdout = proc.stdout or ""
            stderr = proc.stderr or ""
        except subprocess.TimeoutExpired as exc:
            timed_out = True
            self._kill(name)
            exit_code = -1
            stdout = _decode(exc.stdout)
            stderr = _decode(exc.stderr)
            logger.warning("L2 沙箱执行超时(%ss)，已强制终止：container=%s", timeout_s, name)
        except OSError as exc:
            logger.error("沙箱容器启动失败：%s", type(exc).__name__)
            raise SandboxUnavailableError("沙箱容器启动失败，请确认 Docker Desktop 已启动") from exc

        elapsed_ms = int((time.perf_counter() - start) * 1000)
        stdout, cut_out = _truncate(stdout)
        stderr, cut_err = _truncate(stderr)
        ok = (not timed_out) and exit_code == 0
        logger.info(
            "L2 沙箱执行完成：container=%s exit=%s timeout=%s elapsed_ms=%s stdout_len=%s",
            name, exit_code, timed_out, elapsed_ms, len(stdout),
        )
        return SandboxRunResult(
            ok=ok,
            exit_code=exit_code,
            stdout=stdout,
            stderr=stderr,
            timed_out=timed_out,
            truncated=cut_out or cut_err,
            elapsed_ms=elapsed_ms,
        )

    def _kill(self, name: str) -> None:
        exe = self.docker_path()
        if exe is None:
            return
        try:
            subprocess.run([exe, "kill", name], capture_output=True, timeout=15, check=False)
        except (OSError, subprocess.SubprocessError):
            logger.warning("docker kill 失败：container=%s", name)

    # -- 对外入口 -----------------------------------------------------------

    def run_python(
        self,
        source: str,
        *,
        workspace_path: Optional[str] = None,
        timeout_s: int = TIMEOUT_SECONDS,
    ) -> SandboxRunResult:
        """在**执行沙箱**（断网）中运行一段 Python 源码。"""
        self.assert_available()
        name = f"verbot-sbx-{uuid.uuid4().hex[:12]}"
        argv = self._base_argv(
            name=name,
            image=EXEC_IMAGE,
            workspace_path=workspace_path,
            writable_output=True,
            network="none",
            tmpfs=TMPFS_TMP,
        ) + ["python", "-c", source]
        return self._execute(argv, name=name, timeout_s=timeout_s)

    def run_shell(
        self,
        command: str,
        *,
        workspace_path: Optional[str] = None,
        timeout_s: int = TIMEOUT_SECONDS,
    ) -> SandboxRunResult:
        """在**执行沙箱**（断网）中运行一条 Shell 命令。"""
        self.assert_available()
        name = f"verbot-sbx-{uuid.uuid4().hex[:12]}"
        argv = self._base_argv(
            name=name,
            image=EXEC_IMAGE,
            workspace_path=workspace_path,
            writable_output=True,
            network="none",
            tmpfs=TMPFS_TMP,
        ) + ["sh", "-c", command]
        return self._execute(argv, name=name, timeout_s=timeout_s)

    def run_net_python(
        self,
        source: str,
        *,
        timeout_s: int = TIMEOUT_SECONDS,
    ) -> SandboxRunResult:
        """在**联网沙箱**中运行 Python（允许出网，**不挂载任何宿主目录**，D27）。

        供 ``web_scrape`` 渲染型分支（Playwright）使用。
        """
        self.assert_available()
        name = f"verbot-net-{uuid.uuid4().hex[:12]}"
        argv = self._base_argv(
            name=name,
            image=NET_IMAGE,
            workspace_path=None,      # 【硬约束】不挂宿主目录
            writable_output=False,    # 【硬约束】不共享 output 卷
            network="bridge",         # 允许出网（端口白名单由调用侧 net_guard 控制）
            tmpfs=TMPFS_TMP_NET,
            workdir="/tmp",           # 不设 /workspace（否则 Docker 会创建同名空目录，误导隔离判断）
        ) + ["python", "-c", source]
        return self._execute(argv, name=name, timeout_s=timeout_s)

    # -- 镜像构建（供 setup 使用，非执行路径） -------------------------------

    def build_images(self, *, timeout_s: int = 1800) -> SandboxRunResult:
        """``docker compose build`` 两个沙箱镜像（首次部署用）。"""
        self.assert_available()
        exe = self.docker_path()
        assert exe is not None
        name = f"verbot-sbx-build-{uuid.uuid4().hex[:8]}"
        argv = [
            exe, "compose", "-f", str(SANDBOX_DIR / "docker-compose.yml"),
            "build",
        ]
        return self._execute(argv, name=name, timeout_s=timeout_s)


_executor: Optional[SandboxExecutor] = None


def get_sandbox_executor() -> SandboxExecutor:
    """获取进程内单例沙箱执行器。"""
    global _executor
    if _executor is None:
        _executor = SandboxExecutor()
    return _executor


__all__ = [
    "CPU_LIMIT",
    "CONTAINER_USER",
    "EXEC_IMAGE",
    "MAX_OUTPUT_CHARS",
    "MEMORY_LIMIT",
    "NET_IMAGE",
    "SANDBOX_DIR",
    "TIMEOUT_SECONDS",
    "SandboxExecutor",
    "SandboxRunResult",
    "SandboxUnavailableError",
    "get_sandbox_executor",
]
