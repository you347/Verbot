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
4. **取消**（V2-B2 additive）：调用方可预生成唯一容器名传入 ``run_python`` /
   ``run_shell`` / ``run_net_python``，再用 ``cancel(name)`` 从其它线程终止；
   ``cancel`` 只接管 ``verbot-`` 前缀的名称，kill 失败会如实返回，不伪称已终止。
5. **不回显敏感信息**：容器 stderr 可能含宿主路径，仅在 ``data`` 内返回、
   日志只记摘要（长度 + 退出码），不整体打印。
"""

from __future__ import annotations

import logging
import re
import shutil
import subprocess
import threading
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

#: 本执行器创建/接管的容器名格式（V2-B2）：只允许本前缀 + 安全字符，
#: 保证 ``cancel(name)`` 只能杀本模块登记的容器，不能误伤其它 Docker 容器。
_CONTAINER_NAME_RE = re.compile(r"^verbot-[a-z0-9][a-z0-9_.-]{0,55}$")
#: 启动前取消登记的容量上限（防极端情况下无限增长）
_MAX_PENDING_CANCELS = 64
#: 取消重试窗口：``cancel`` 可能早于容器真正创建（docker run 仍在启动），
#: 首次 ``docker kill`` 会“找不到容器”；在仍登记为执行中的前提下短暂重试。
_CANCEL_RETRY_SECONDS = 5.0
_CANCEL_RETRY_INTERVAL = 0.1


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
    #: 本次执行生效的超时（秒）；默认即 §四 的 120 秒契约值（V2-B2 additive）。
    timeout_s: int = TIMEOUT_SECONDS
    #: 是否在容器启动前就被取消（V2-B2 additive）。
    cancelled: bool = False


@dataclass(frozen=True)
class SandboxCancelResult:
    """一次 ``cancel(name)`` 的结果（V2-B2 additive）。

    只如实描述事实，不把「取消请求已登记」伪称为「容器已终止」：

    - ``found``: 该容器名是否处于**正在执行**的登记中；
    - ``killed``: ``docker kill`` 是否返回成功（``found=False`` 时恒为 False；
      ``found=True`` 但 kill 失败时也为 False）。
    """

    name: str
    found: bool
    killed: bool
    detail: str = ""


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
        # V2-B2：运行中容器登记（name -> 启动时间）与启动前取消登记。
        # 执行线程（worker）与取消调用（事件循环线程）会并发访问，故加锁。
        self._inflight: dict[str, float] = {}
        self._pending_cancel: dict[str, None] = {}
        self._registry_lock = threading.Lock()

    # -- 名称登记 / 取消（V2-B2 additive） ----------------------------------

    @staticmethod
    def new_container_name(prefix: str = "verbot-sbx") -> str:
        """生成唯一容器名（与既有 ``--name`` 规则一致，供调用方预先生成并登记）。"""
        return f"{prefix}-{uuid.uuid4().hex[:12]}"

    @staticmethod
    def is_valid_container_name(name: str) -> bool:
        """容器名是否为本执行器可接管的格式（只允许 ``verbot-`` 前缀）。"""
        return bool(_CONTAINER_NAME_RE.fullmatch((name or "").strip()))

    def _validate_name(self, name: str) -> str:
        candidate = (name or "").strip()
        if not self.is_valid_container_name(candidate):
            raise ValueError(f"非法沙箱容器名：{candidate!r}")
        return candidate

    def active_names(self) -> tuple[str, ...]:
        """当前正在执行的容器名快照（诊断/测试用；不含启动前取消登记）。"""
        with self._registry_lock:
            return tuple(self._inflight)

    def _begin_run(self, name: str) -> bool:
        """登记一次执行；若该名称已被请求在启动前取消，返回 ``False``（不得启动）。"""
        with self._registry_lock:
            if name in self._pending_cancel:
                self._pending_cancel.pop(name, None)
                return False
            if name in self._inflight:
                raise ValueError(f"容器名重复使用：{name!r}（每次执行必须唯一）")
            self._inflight[name] = time.monotonic()
            return True

    def _end_run(self, name: str) -> None:
        with self._registry_lock:
            self._inflight.pop(name, None)

    def cancel(self, name: str) -> SandboxCancelResult:
        """终止一个正在执行的沙箱容器（公开 ``docker kill`` 包装，V2-B2 additive）。

        - 容器**正在执行**时：执行 ``docker kill``（容器可能仍在创建中，最多重试
          ``_CANCEL_RETRY_SECONDS`` 秒），``killed`` 如实反映是否成功；
        - 容器**尚未启动**时：只登记「启动前取消」，执行线程会在启动容器前拦截
          （``SandboxRunResult.cancelled=True``），不会被误导为已终止；
        - 名称不属于 ``verbot-`` 前缀：拒绝（避免误杀其它容器）。

        本方法是**同步**调用（``docker kill`` 单次最多 15 秒；启动瞬间的
        “找不到容器”最多重试 ``_CANCEL_RETRY_SECONDS`` 秒），异步调用方应放进
        线程（``asyncio.to_thread``）执行，避免阻塞事件循环。
        """
        candidate = (name or "").strip()
        if not self.is_valid_container_name(candidate):
            logger.warning("拒绝取消非本执行器容器名：%s", candidate[:64])
            return SandboxCancelResult(
                name=candidate, found=False, killed=False, detail="非法容器名，已拒绝"
            )

        with self._registry_lock:
            found = candidate in self._inflight
            if not found:
                self._pending_cancel[candidate] = None
                while len(self._pending_cancel) > _MAX_PENDING_CANCELS:
                    self._pending_cancel.pop(next(iter(self._pending_cancel)))

        if not found:
            logger.info("沙箱取消已登记（容器尚未启动）：container=%s", candidate)
            return SandboxCancelResult(
                name=candidate, found=False, killed=False, detail="尚未启动，已登记启动前取消"
            )

        killed = self._docker_kill(candidate)
        if not killed:
            # docker run 可能尚未把容器创建出来（首杀“找不到容器”）：在仍处于
            # 执行登记期间短暂重试，避免取消在启动瞬间漏杀、留下跑到超时的容器。
            deadline = time.monotonic() + _CANCEL_RETRY_SECONDS
            while not killed and time.monotonic() < deadline:
                with self._registry_lock:
                    still_running = candidate in self._inflight
                if not still_running:
                    break
                time.sleep(_CANCEL_RETRY_INTERVAL)
                killed = self._docker_kill(candidate)

        if killed:
            logger.info("沙箱容器已终止（docker kill）：container=%s", candidate)
            detail = ""
        else:
            logger.warning("沙箱容器终止失败（docker kill 未成功）：container=%s", candidate)
            detail = "docker kill 失败，终止未确认"
        return SandboxCancelResult(
            name=candidate, found=True, killed=killed, detail=detail
        )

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
        if not self._begin_run(name):
            logger.info("L2 沙箱执行在启动前被取消，未创建容器：container=%s", name)
            return SandboxRunResult(
                ok=False,
                exit_code=-1,
                stderr="执行在启动前被取消，未创建容器",
                cancelled=True,
                timeout_s=timeout_s,
            )

        start = time.perf_counter()
        timed_out = False
        try:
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
                timeout_s=timeout_s,
            )
        finally:
            self._end_run(name)

    def _docker_kill(self, name: str) -> bool:
        """公开语义的 ``docker kill`` 包装：返回是否**确认**成功（V2-B2）。"""
        exe = self.docker_path()
        if exe is None:
            logger.warning("docker kill 不可用（未找到 docker 可执行文件）：container=%s", name)
            return False
        try:
            proc = subprocess.run(
                [exe, "kill", name], capture_output=True, timeout=15, check=False
            )
        except (OSError, subprocess.SubprocessError) as exc:
            logger.warning("docker kill 异常：container=%s error=%s", name, type(exc).__name__)
            return False
        if proc.returncode != 0:
            logger.warning("docker kill 返回非零：container=%s code=%s", name, proc.returncode)
            return False
        return True

    def _kill(self, name: str) -> None:
        """超时路径的内部终止（保留既有 void 语义；失败只记日志、不伪称成功）。"""
        self._docker_kill(name)

    # -- 对外入口 -----------------------------------------------------------

    def run_python(
        self,
        source: str,
        *,
        workspace_path: Optional[str] = None,
        timeout_s: int = TIMEOUT_SECONDS,
        name: Optional[str] = None,
    ) -> SandboxRunResult:
        """在**执行沙箱**（断网）中运行一段 Python 源码。

        ``name`` 允许调用方预先生成唯一容器名（V2-B2 取消需要提前获知名称）；
        缺省由本执行器生成。
        """
        self.assert_available()
        name = self._validate_name(name) if name else self.new_container_name()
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
        name: Optional[str] = None,
    ) -> SandboxRunResult:
        """在**执行沙箱**（断网）中运行一条 Shell 命令（``name`` 语义同 ``run_python``）。"""
        self.assert_available()
        name = self._validate_name(name) if name else self.new_container_name()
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
        name: Optional[str] = None,
    ) -> SandboxRunResult:
        """在**联网沙箱**中运行 Python（允许出网，**不挂载任何宿主目录**，D27）。

        供 ``web_scrape`` 渲染型分支（Playwright）使用。
        """
        self.assert_available()
        name = self._validate_name(name) if name else self.new_container_name("verbot-net")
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
    "SandboxCancelResult",
    "SandboxExecutor",
    "SandboxRunResult",
    "SandboxUnavailableError",
    "get_sandbox_executor",
]
