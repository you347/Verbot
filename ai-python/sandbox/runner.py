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

import json
import logging
import os
import re
import shutil
import subprocess
import threading
import time
import uuid
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Callable, Mapping, Optional, Sequence

from app.core.config import settings
from app.jobs.spool import (
    SpoolPaths,
    SpoolUnavailableError,
    ensure_spool_available,
    job_spool_paths,
)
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
#: 容器内最大进程/线程数，防 fork 炸弹耗尽宿主资源
PIDS_LIMIT = 128
TIMEOUT_SECONDS = 120
CONTAINER_USER = "1000:1000"
#: 只读根文件系统下唯一可写的临时区（§四「--read-only + 临时挂载」）
TMPFS_TMP = "/tmp:rw,size=64m"
#: 联网沙箱临时区（不挂宿主目录，故给稍大配额）
TMPFS_TMP_NET = "/tmp:rw,size=128m"

#: 单次返回给模型的输出上限（超出置 ``truncated=True``，禁止静默截断）
MAX_OUTPUT_CHARS = 20000

#: LA-13 多文件夹：关联文件夹在容器内的只读挂载前缀（主文件夹仍是 /workspace:ro）
EXTRA_RO_PREFIX = "/workspace_ro/"
#: 关联文件夹只读挂载上限（与项目分组上限一致：主文件夹 + 最多 8 个关联文件夹）
EXTRA_RO_MAX_MOUNTS = 8

# ---------------------------------------------------------------------------
# 流式 Job 输出（H3A-P1；与 R-Batch3A §5.2 配置默认值一致，不得自行放宽）
# ---------------------------------------------------------------------------

#: reader 单次从容器管道读取的字节上限（禁止把整段输出读进内存）
STREAM_READ_BYTES = 64 * 1024
#: 单条流（stdout / stderr）的硬配额
MAX_STREAM_BYTES = 10 * 1024 * 1024
#: 单个 Job 两流合计的硬配额
MAX_JOB_BYTES = 20 * 1024 * 1024
#: 后台 Job 超时硬上限（单次 spec 不得超过；同步路径仍为 120 秒）
MAX_STREAMING_TIMEOUT_SECONDS = 3600

STREAM_STDOUT = "stdout"
STREAM_STDERR = "stderr"

#: 流式 Job 容器名前缀（复用 ``verbot-`` 前缀规则）
JOB_CONTAINER_PREFIX = "verbot-job"

#: 容器 label（供运维/对账识别本执行器创建的后台 Job 容器）
LABEL_MANAGED = "verbot.managed"
LABEL_JOB_ID = "verbot.job_id"
LABEL_TASK_ID = "verbot.task_id"
LABEL_RUN_ID = "verbot.run_id"
LABEL_WORKER_ID = "verbot.worker_id"

#: label 值只允许安全字符（禁止换行/控制字符；run_id 允许为空）
_LABEL_VALUE_RE = re.compile(r"^[A-Za-z0-9_.:@/+=-]*$")
_LABEL_VALUE_MAX = 64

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


def _join_host(root: str, rel: str) -> str:
    """拼接宿主路径；Windows 盘符路径不能用 Linux 的 Path.resolve（会变成 /app/C:/…）。"""
    base = root.rstrip("/\\")
    if len(base) >= 2 and base[1] == ":":
        base = base.replace("\\", "/")
    return base + ("/" + rel if rel else "")


def extra_readonly_mounts(
    workspace_path: Optional[str],
    extra_workspaces: Optional[Sequence[str | os.PathLike[str]]],
) -> list[tuple[str, str]]:
    """计算关联文件夹的容器只读挂载对 ``[(host_path, container_path)]``。

    规则（LA-13 §18 / D65 边界扩展）：
      - 主文件夹（workspace_path）不重复挂载；空值/重复/不存在目录跳过；
      - 按入参顺序确定性编号 ``/workspace_ro/1``、``/workspace_ro/2`` …（最多 8 个）；
      - 仅返回挂载对，不读取内容；调用方始终以 ``:ro`` 挂载，不扩大容器可写面。
    """
    primary = str(workspace_path or "").strip()
    try:
        seen = {os.path.normcase(os.path.abspath(primary))} if primary else set()
    except OSError:  # pragma: no cover - 极端路径失败按原字符串
        seen = {primary} if primary else set()
    mounts: list[tuple[str, str]] = []
    for raw in extra_workspaces or ():
        try:
            text = os.fspath(raw) if isinstance(raw, (str, os.PathLike)) else ""
        except TypeError:
            continue
        text = str(text or "").strip()
        if not text:
            continue
        try:
            identity = os.path.normcase(os.path.abspath(text))
        except OSError:
            identity = text
        if identity in seen:
            continue
        seen.add(identity)
        try:
            if not Path(text).is_dir():
                continue
        except OSError:
            continue
        mounts.append((text, f"{EXTRA_RO_PREFIX}{len(mounts) + 1}"))
        if len(mounts) >= EXTRA_RO_MAX_MOUNTS:
            break
    return mounts


def _host_path(path: str | Path) -> str:
    """把路径转为 Docker Desktop 可接受的宿主绑定挂载形式。

    容器部署时 Python 进程只看到 ``/workspaces`` 与其下的 ``output``，
    但 ``docker run -v`` 的源路径由**宿主 daemon** 解析；必须用
    ``SANDBOX_HOST_WORKSPACE_ROOT`` / ``SANDBOX_HOST_OUTPUT_DIR``
    映射回宿主绝对路径，否则会创建空目录或挂载失败。
    """
    raw = str(path)

    def _rel(root: str) -> str | None:
        # 容器路径一律按正斜杠比较；Windows 下 Path 可能把 /workspaces 转成反斜杠。
        raw_norm = raw.replace("\\", "/").rstrip("/")
        root_norm = root.replace("\\", "/").rstrip("/")
        # Windows 下 Path("/workspaces") 会带盘符（C:/workspaces）；容器侧路径不带，去掉后比较。
        if len(root_norm) > 1 and root_norm[1] == ":" and not (
                len(raw_norm) > 1 and raw_norm[1] == ":"):
            root_norm = root_norm[2:]
        if raw_norm == root_norm:
            return ""
        if raw_norm.startswith(root_norm + "/"):
            return raw_norm[len(root_norm) + 1:]
        return None

    # 产出目录可能嵌在工作区挂载点内（/workspaces/output），必须先匹配更具体的产出根，
    # 否则会被上面的工作区映射抢走，挂到宿主工作区而不是独立 output 目录。
    host_out = os.getenv("SANDBOX_HOST_OUTPUT_DIR", "").strip()
    if host_out:
        rel = _rel(str(settings.sandbox_output_path))
        if rel is not None:
            return _join_host(host_out, rel)

    # 整盘挂载（2026-12-11 additive）：/host/c/... → C:/...
    # 仅映射 SANDBOX_HOST_DRIVES 声明的盘符；未声明的路径继续走工作区映射。
    drive_letters = {
        item.strip().upper()
        for item in os.getenv("SANDBOX_HOST_DRIVES", "").split(",")
        if item.strip()
    }
    container_drive_root = os.getenv("SANDBOX_CONTAINER_DRIVE_ROOT", "/host").rstrip("/")
    raw_norm = raw.replace("\\", "/").rstrip("/")
    if drive_letters and raw_norm.startswith(container_drive_root + "/"):
        rest = raw_norm[len(container_drive_root) + 1:]
        letter, _, rel = rest.partition("/")
        if len(letter) == 1 and letter.isalpha() and letter.upper() in drive_letters:
            return letter.upper() + ":/" + rel

    host_ws = os.getenv("SANDBOX_HOST_WORKSPACE_ROOT", "").strip()
    container_ws = os.getenv("SANDBOX_CONTAINER_WORKSPACE_ROOT", "/workspaces")
    if host_ws:
        rel = _rel(container_ws)
        if rel is not None:
            return _join_host(host_ws, rel)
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

    def _mounts(
        self,
        *,
        workspace_path: Optional[str],
        writable_output: bool,
        extra_mounts: Sequence[tuple[str, str]] = (),
    ) -> list[str]:
        """绑定挂载：工作区**只读**、关联文件夹**只读**、``output/`` **可写**（§四 / LA-13）。"""
        mounts: list[str] = []
        if workspace_path:
            mounts += ["-v", f"{_host_path(workspace_path)}:/workspace:ro"]
        for host, container in extra_mounts or ():
            if not host or not container.startswith(EXTRA_RO_PREFIX):
                continue
            mounts += ["-v", f"{_host_path(host)}:{container}:ro"]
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
        labels: Optional[Mapping[str, str]] = None,
        extra_mounts: Sequence[tuple[str, str]] = (),
    ) -> list[str]:
        exe = self.docker_path()
        if exe is None:  # pragma: no cover - 由 assert_available 先行拦截
            raise SandboxUnavailableError()
        # H3A-P1：label 为 additive 参数；缺省 None 时 argv 与既有同步路径逐字节一致。
        label_args: list[str] = []
        for key, value in (labels or {}).items():
            label_args += ["--label", f"{key}={value}"]
        argv = [
            exe, "run", "--rm", "--name", name,
            f"--memory={MEMORY_LIMIT}",
            f"--cpus={CPU_LIMIT}",
            f"--network={network}",
            "--read-only",
            "--tmpfs", tmpfs,
            f"--user={CONTAINER_USER}",
            # 最小权限：丢弃全部 Linux capabilities、禁止提权、限制进程数
            "--cap-drop=ALL",
            "--security-opt=no-new-privileges",
            f"--pids-limit={PIDS_LIMIT}",
            "--workdir", workdir,
            # 只读根 + 无 home 目录：把 HOME 指到 tmpfs，避免库写缓存报错
            "-e", "HOME=/tmp",
            "-e", "PYTHONDONTWRITEBYTECODE=1",
            *self._mounts(
                workspace_path=workspace_path,
                writable_output=writable_output,
                extra_mounts=extra_mounts,
            ),
            *label_args,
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
        extra_mounts: Sequence[tuple[str, str]] = (),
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
            extra_mounts=extra_mounts,
        ) + ["python", "-c", source]
        return self._execute(argv, name=name, timeout_s=timeout_s)

    def run_shell(
        self,
        command: str,
        *,
        workspace_path: Optional[str] = None,
        extra_mounts: Sequence[tuple[str, str]] = (),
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
            extra_mounts=extra_mounts,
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


# ---------------------------------------------------------------------------
# H3A-P1：流式 Job（执行期有界，不走同步 capture_output）
# ---------------------------------------------------------------------------


def _label_value(name: str, value: object, *, allow_empty: bool) -> str:
    """校验 Docker label 值（禁止换行/控制字符/超长，防止日志与对账被污染）。"""
    if not isinstance(value, str):
        raise ValueError(f"{name} 必须是字符串")
    if not value:
        if allow_empty:
            return ""
        raise ValueError(f"{name} 不能为空")
    if len(value) > _LABEL_VALUE_MAX or not _LABEL_VALUE_RE.fullmatch(value):
        raise ValueError(f"{name} 含非法字符或超过 {_LABEL_VALUE_MAX} 字符")
    return value


@dataclass
class StreamingJobSpec:
    """一个后台流式 Job 的执行参数（H3A-P2 从 ``request.json`` 构造）。"""

    tool: str                 # code_exec | shell_exec
    payload: dict             # source/command/workspace_path
    job_id: str
    task_id: int
    run_id: Optional[str]
    user_id: int
    worker_id: str
    spool_root: str
    timeout_s: int
    #: ``stream``: "stdout"|"stderr"；``offset``: 写入后的新 offset；
    #: ``length``: 本次写入字节数。只在成功写入后触发；异常必须吞掉，不影响 drain。
    on_output: Optional[Callable[[str, int, int], None]] = None


@dataclass
class StreamingJobResult:
    """流式 Job 的终态结果。

    ``timed_out`` 只由调用方（H3A-P2）在**确认 kill 后**决定；runner 自身
    （包括 ``wait`` 超时）绝不把等待超时伪称为执行超时。
    """

    exit_code: int
    stdout_bytes: int = 0
    stderr_bytes: int = 0
    truncated: bool = False
    timed_out: bool = False
    killed: bool = False
    container_name: str = ""
    error_message: Optional[str] = None


def _validate_streaming_spec(spec: StreamingJobSpec) -> None:
    """在创建任何容器/文件前校验 spec（fail-fast，不消费配额）。"""
    if not isinstance(spec, StreamingJobSpec):
        raise TypeError("spec 必须是 StreamingJobSpec")

    if spec.tool not in ("code_exec", "shell_exec"):
        raise ValueError("tool 只支持 code_exec / shell_exec")
    if not isinstance(spec.payload, dict):
        raise ValueError("payload 必须是 dict")

    content_key = "source" if spec.tool == "code_exec" else "command"
    content = spec.payload.get(content_key)
    if not isinstance(content, str) or not content.strip():
        raise ValueError(f"payload.{content_key} 不能为空")

    workspace = spec.payload.get("workspace_path")
    if workspace is not None:
        try:
            workspace_fs = os.fspath(workspace)
        except TypeError as exc:
            raise ValueError("payload.workspace_path 必须是字符串路径") from exc
        if not isinstance(workspace_fs, str):
            raise ValueError("payload.workspace_path 必须是字符串路径")
    extra_workspaces = spec.payload.get("extra_workspace_paths")
    if extra_workspaces is not None:
        if not isinstance(extra_workspaces, (list, tuple)) or len(extra_workspaces) > EXTRA_RO_MAX_MOUNTS:
            raise ValueError(
                f"payload.extra_workspace_paths 必须是 ≤{EXTRA_RO_MAX_MOUNTS} 项路径数组"
            )
        for entry in extra_workspaces:
            try:
                entry_fs = os.fspath(entry)
            except TypeError as exc:
                raise ValueError("payload.extra_workspace_paths 项必须是字符串路径") from exc
            if not isinstance(entry_fs, str) or not entry_fs.strip():
                raise ValueError("payload.extra_workspace_paths 项必须是非空字符串路径")

    if spec.run_id is not None:
        _label_value("run_id", spec.run_id, allow_empty=True)
    _label_value("worker_id", spec.worker_id, allow_empty=False)

    if isinstance(spec.timeout_s, bool) or not isinstance(spec.timeout_s, int):
        raise ValueError("timeout_s 必须是整数")
    if not 1 <= spec.timeout_s <= MAX_STREAMING_TIMEOUT_SECONDS:
        raise ValueError(f"timeout_s 必须在 1..{MAX_STREAMING_TIMEOUT_SECONDS} 秒之间")

    if not isinstance(spec.spool_root, (str, os.PathLike)):
        raise ValueError("spool_root 必须是路径")
    try:
        spool_root_fs = os.fspath(spec.spool_root)
    except TypeError as exc:
        raise ValueError("spool_root 必须是路径") from exc
    if not isinstance(spool_root_fs, str):
        raise ValueError("spool_root 必须是字符串路径")
    if spec.on_output is not None and not callable(spec.on_output):
        raise ValueError("on_output 必须是可调用对象或 None")


def _job_labels(spec: StreamingJobSpec) -> dict[str, str]:
    """后台 Job 容器 label（不含命令、宿主路径等敏感信息）。"""
    return {
        LABEL_MANAGED: "true",
        LABEL_JOB_ID: spec.job_id.strip().lower(),
        LABEL_TASK_ID: str(spec.task_id),
        LABEL_RUN_ID: "" if spec.run_id is None else spec.run_id,
        LABEL_WORKER_ID: spec.worker_id,
    }


def _streaming_argv(
    executor: SandboxExecutor,
    spec: StreamingJobSpec,
    container_name: str,
    labels: Mapping[str, str],
) -> list[str]:
    """复用 ``_base_argv`` 的 §四 安全参数，只追加 label 与内层命令。"""
    if spec.tool == "code_exec":
        inner = ["python", "-c", str(spec.payload["source"])]
    else:
        inner = ["sh", "-c", str(spec.payload["command"])]

    workspace = spec.payload.get("workspace_path")
    workspace_path = os.fspath(workspace) if workspace is not None else None
    extra_mounts = extra_readonly_mounts(
        workspace_path, spec.payload.get("extra_workspace_paths")
    )
    return executor._base_argv(
        name=container_name,
        image=EXEC_IMAGE,
        workspace_path=workspace_path,
        writable_output=True,
        network="none",
        tmpfs=TMPFS_TMP,
        labels=labels,
        extra_mounts=extra_mounts,
    ) + inner


def _meta_payload(spec: StreamingJobSpec, container_name: str) -> dict[str, object]:
    """meta.json 内容：**不含命令原文与宿主路径**。"""
    created_at = (
        datetime.now(timezone.utc)
        .isoformat(timespec="milliseconds")
        .replace("+00:00", "Z")
    )
    return {
        "job_id": spec.job_id.strip().lower(),
        "task_id": spec.task_id,
        "run_id": spec.run_id,
        "tool": spec.tool,
        "container_name": container_name,
        "created_at": created_at,
    }


def _write_meta_atomic(path: Path, payload: dict[str, object]) -> None:
    """原子写 meta.json（临时文件 + ``os.replace``），避免 Java 读到半截 JSON。"""
    tmp = path.with_name(f".{path.name}.{uuid.uuid4().hex[:8]}.tmp")
    try:
        with open(tmp, "w", encoding="utf-8", newline="\n") as handle:
            json.dump(payload, handle, ensure_ascii=False, separators=(",", ":"), sort_keys=True)
            handle.write("\n")
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(tmp, path)
    except OSError:
        try:
            tmp.unlink()
        except OSError:
            pass
        raise


def _chmod_best_effort(path: Path, mode: int) -> None:
    """尽力收紧 spool 权限（Windows 语义有限，失败不阻断 Job）。"""
    try:
        os.chmod(path, mode)
    except OSError:
        pass


def _write_all(handle: object, data: bytes) -> int:
    """把 ``data`` 全部阻塞写入文件；返回实际写入字节数。

    文件以 ``buffering=0`` 打开，直接落到 OS 页缓存：磁盘慢时阻塞 reader 线程，
    从而反压容器管道；不在 Python 侧堆积无界内存。
    """
    view = memoryview(data)
    written = 0
    while view:
        count = handle.write(view)  # type: ignore[attr-defined]
        if not count or count <= 0:  # pragma: no cover - 常规文件不会短写
            raise OSError("spool 短写")
        written += count
        view = view[count:]
    return written


class StreamingJobHandle:
    """一个正在运行的后台流式 Job。

    - 两个 reader 线程分别 drain stdout/stderr，直接阻塞写 spool 文件；
    - 单流 10MB / 单 Job 20MB 硬配额，超出后继续 drain 并丢弃，``truncated=True``；
    - ``kill()`` 执行真实 ``docker kill`` 并等待 CLI 退出，未确认返回 ``False``；
    - ``wait()`` 只 join reader 线程并返回事实，不自行决定 ``timed_out``。
    """

    def __init__(
        self,
        *,
        spec: StreamingJobSpec,
        container_name: str,
        paths: SpoolPaths,
        proc: subprocess.Popen,
        executor: SandboxExecutor,
        stdout_file: object,
        stderr_file: object,
        max_stream_bytes: int,
        max_job_bytes: int,
    ) -> None:
        self.spec = spec
        self.container_name = container_name
        self._paths = paths
        self._proc = proc
        self._executor = executor
        self._stdout_file = stdout_file
        self._stderr_file = stderr_file
        self._on_output = spec.on_output
        self._job_id = spec.job_id
        self._tool = spec.tool
        self._started_at = time.monotonic()

        self._quota_lock = threading.Lock()
        self._stats_lock = threading.Lock()
        self._state_lock = threading.Lock()
        self._finish_lock = threading.Lock()

        self._stream_remaining = {
            STREAM_STDOUT: max(0, int(max_stream_bytes)),
            STREAM_STDERR: max(0, int(max_stream_bytes)),
        }
        self._job_remaining = max(0, int(max_job_bytes))

        self._stdout_bytes = 0
        self._stderr_bytes = 0
        self._truncated = False
        self._killed = False
        self._error: Optional[str] = None
        self._result: Optional[StreamingJobResult] = None
        self._callback_error_logged = False
        self._write_failed = False

        self._threads = [
            threading.Thread(
                target=self._reader,
                args=(STREAM_STDOUT, proc.stdout, stdout_file),
                name=f"{container_name}-stdout",
                daemon=True,
            ),
            threading.Thread(
                target=self._reader,
                args=(STREAM_STDERR, proc.stderr, stderr_file),
                name=f"{container_name}-stderr",
                daemon=True,
            ),
        ]
        for thread in self._threads:
            thread.start()

    # -- 对外属性 -----------------------------------------------------------

    @property
    def stdout_bytes(self) -> int:
        """stdout 实际写入 spool 的字节数（不含被配额丢弃的部分）。"""
        with self._stats_lock:
            return self._stdout_bytes

    @property
    def stderr_bytes(self) -> int:
        """stderr 实际写入 spool 的字节数（不含被配额丢弃的部分）。"""
        with self._stats_lock:
            return self._stderr_bytes

    @property
    def truncated(self) -> bool:
        """任一输出流是否因配额/写入失败而被截断（禁止静默截断）。"""
        with self._state_lock:
            return self._truncated

    # -- reader / 配额 ------------------------------------------------------

    def _reserve(self, stream_name: str, length: int) -> int:
        """在同一把锁内预留两流共享的 Job 配额，返回可写字节数。"""
        with self._quota_lock:
            allowed = min(
                length,
                self._stream_remaining.get(stream_name, 0),
                self._job_remaining,
            )
            if allowed > 0:
                self._stream_remaining[stream_name] -= allowed
                self._job_remaining -= allowed
            return max(0, allowed)

    def _mark_truncated(self, reason: str) -> None:
        with self._state_lock:
            first = not self._truncated
            self._truncated = True
        if first:
            logger.warning(
                "流式沙箱输出被截断（%s）：job_id=%s tool=%s",
                reason,
                self._job_id,
                self._tool,
            )

    def _record_error(self, message: str) -> None:
        """记录首个错误（不含宿主路径）；重复错误只打日志，不覆盖首因。"""
        text = message[:500]
        with self._state_lock:
            if self._error is None:
                self._error = text
        logger.warning("流式沙箱异常：job_id=%s detail=%s", self._job_id, text)

    def _emit(self, stream_name: str, offset: int, length: int) -> None:
        callback = self._on_output
        if callback is None or length <= 0:
            return
        try:
            callback(stream_name, offset, length)
        except Exception as exc:  # noqa: BLE001 - 回调失败不得影响 drain
            if not self._callback_error_logged:
                self._callback_error_logged = True
                logger.warning(
                    "on_output 回调异常（已吞掉，不影响 drain）：job_id=%s error=%s",
                    self._job_id,
                    type(exc).__name__,
                )

    def _consume(self, stream_name: str, handle: object, data: bytes) -> None:
        with self._state_lock:
            write_failed = self._write_failed
        if write_failed:
            self._mark_truncated("spool 写入已失败，后续内容丢弃并继续 drain")
            return

        allowed = self._reserve(stream_name, len(data))
        if allowed <= 0:
            self._mark_truncated("输出超过配额，后续内容丢弃并继续 drain")
            return

        try:
            written = _write_all(handle, data[:allowed])
        except OSError as exc:
            # 写入失败意味着 spool 内容不完整：同样置 truncated，禁止静默。
            with self._state_lock:
                self._write_failed = True
            self._mark_truncated("spool 写入失败，输出不完整")
            self._record_error(
                f"{stream_name} spool 写入失败（{type(exc).__name__} errno={getattr(exc, 'errno', None)}）"
            )
            return

        with self._stats_lock:
            if stream_name == STREAM_STDOUT:
                self._stdout_bytes += written
                offset = self._stdout_bytes
            else:
                self._stderr_bytes += written
                offset = self._stderr_bytes

        self._emit(stream_name, offset, written)

        if allowed < len(data):
            self._mark_truncated("输出超过配额，后续内容丢弃并继续 drain")

    def _reader(self, stream_name: str, stream: object, handle: object) -> None:
        """持续读管道（单次 ≤64KB），直写 spool；EOF 或读错误时结束。"""
        try:
            while True:
                try:
                    data = os.read(stream.fileno(), STREAM_READ_BYTES)  # type: ignore[attr-defined]
                except (OSError, ValueError) as exc:
                    if self._proc.poll() is None:
                        self._record_error(
                            f"{stream_name} 读取失败（{type(exc).__name__}）"
                        )
                    break
                if not data:
                    break
                self._consume(stream_name, handle, data)
        finally:
            try:
                stream.close()  # type: ignore[attr-defined]
            except OSError:
                pass
            try:
                handle.close()  # type: ignore[attr-defined]
            except OSError as exc:
                self._record_error(
                    f"{stream_name} spool 关闭失败（{type(exc).__name__}）"
                )

    # -- 等待 / 终止 --------------------------------------------------------

    def _join_readers(self, timeout_s: float | None) -> bool:
        deadline = None if timeout_s is None else time.monotonic() + max(0.0, timeout_s)
        for thread in self._threads:
            if deadline is None:
                thread.join()
            else:
                thread.join(max(0.0, deadline - time.monotonic()))
            if thread.is_alive():
                return False
        return True

    def _snapshot(
        self, exit_code: int, error_message: Optional[str] = None
    ) -> StreamingJobResult:
        with self._stats_lock:
            stdout_bytes = self._stdout_bytes
            stderr_bytes = self._stderr_bytes
        with self._state_lock:
            truncated = self._truncated
            killed = self._killed
            stored_error = self._error
        return StreamingJobResult(
            exit_code=exit_code,
            stdout_bytes=stdout_bytes,
            stderr_bytes=stderr_bytes,
            truncated=truncated,
            timed_out=False,
            killed=killed,
            container_name=self.container_name,
            error_message=error_message if error_message is not None else stored_error,
        )

    def wait(self, timeout_s: float | None = None) -> StreamingJobResult:
        """join reader 线程并返回结果（幂等）。

        ``timeout_s`` 只限制**等待 reader 结束**的时间；到时返回一个未缓存的
        事实快照（``timed_out`` 仍为 False），调用方应先 ``kill()`` 再重新
        ``wait()`` 拿终态。``timed_out`` 永远由调用方决定。
        """
        if timeout_s is not None:
            if isinstance(timeout_s, bool) or not isinstance(timeout_s, (int, float)):
                raise ValueError("timeout_s 必须是数字或 None")
            timeout_s = max(0.0, float(timeout_s))

        with self._finish_lock:
            if self._result is not None:
                return self._result

            joined = self._join_readers(timeout_s)
            exit_code = self._proc.poll()

            if not joined:
                logger.warning(
                    "流式沙箱等待超时，reader 仍在运行：job_id=%s container=%s",
                    self._job_id,
                    self.container_name,
                )
                return self._snapshot(
                    exit_code if exit_code is not None else -1,
                    error_message="等待超时，输出 reader 仍在运行",
                )

            if exit_code is None:
                try:
                    exit_code = self._proc.wait(timeout=5)
                except subprocess.TimeoutExpired:
                    self._record_error("docker CLI 未在等待窗口内退出")
                    exit_code = -1
                except OSError as exc:
                    self._record_error(
                        f"docker CLI 等待失败（{type(exc).__name__}）"
                    )
                    exit_code = -1

            result = self._snapshot(exit_code)
            self._result = result
            logger.info(
                "流式沙箱执行完成：job_id=%s tool=%s container=%s exit=%s "
                "stdout=%s stderr=%s truncated=%s killed=%s elapsed_ms=%s",
                self._job_id,
                self._tool,
                self.container_name,
                result.exit_code,
                result.stdout_bytes,
                result.stderr_bytes,
                result.truncated,
                result.killed,
                int((time.monotonic() - self._started_at) * 1000),
            )
            return result

    def kill(self) -> bool:
        """真实 ``docker kill`` 并等待 CLI 退出；只有确认成功才返回 True。"""
        logger.info(
            "流式沙箱终止请求：job_id=%s container=%s",
            self._job_id,
            self.container_name,
        )
        try:
            confirmed = bool(self._executor._docker_kill(self.container_name))
        except Exception as exc:  # noqa: BLE001 - 终止失败如实返回 False
            logger.warning(
                "流式沙箱终止调用异常：job_id=%s error=%s",
                self._job_id,
                type(exc).__name__,
            )
            confirmed = False

        if confirmed:
            with self._state_lock:
                self._killed = True
            logger.info(
                "流式沙箱容器已终止：job_id=%s container=%s",
                self._job_id,
                self.container_name,
            )
        else:
            logger.warning(
                "流式沙箱终止未确认：job_id=%s container=%s",
                self._job_id,
                self.container_name,
            )
        return confirmed


def start_streaming_job(spec: StreamingJobSpec) -> StreamingJobHandle:
    """启动一个后台流式 Job（H3A-P1 冻结入口）。

    - 先校验 spec 与 spool 可用性（不可用抛 ``SpoolUnavailableError``）；
    - Docker 不可用抛 ``SandboxUnavailableError``（fail-closed，不退化为宿主裸跑）；
    - 复用 ``_base_argv`` 的 §四 参数与 ``_docker_kill``；
    - 返回的 handle 由调用方负责 ``wait()``；超时由调用方先 ``kill()`` 再 ``wait()``。
    """
    _validate_streaming_spec(spec)
    paths = job_spool_paths(
        spec.spool_root,
        user_id=spec.user_id,
        task_id=spec.task_id,
        job_id=spec.job_id,
    )
    ensure_spool_available(paths.root)

    executor = get_sandbox_executor()
    executor.assert_available()

    container_name = executor.new_container_name(JOB_CONTAINER_PREFIX)
    labels = _job_labels(spec)
    argv = _streaming_argv(executor, spec, container_name, labels)

    stdout_file = None
    stderr_file = None
    try:
        paths.job_dir.mkdir(parents=True, exist_ok=True)
        # mkdir 后再解析一次：防止 user/task 段被替换为指向 root 外的符号链接。
        paths.job_dir.resolve(strict=True).relative_to(paths.root)
        _chmod_best_effort(paths.job_dir, 0o700)
        stdout_file = open(paths.stdout, "wb", buffering=0)
        stderr_file = open(paths.stderr, "wb", buffering=0)
        _chmod_best_effort(paths.stdout, 0o600)
        _chmod_best_effort(paths.stderr, 0o600)
        _write_meta_atomic(paths.meta, _meta_payload(spec, container_name))
    except (OSError, ValueError) as exc:
        for handle in (stdout_file, stderr_file):
            if handle is not None:
                try:
                    handle.close()
                except OSError:
                    pass
        raise SpoolUnavailableError("spool 写入不可用") from exc

    try:
        proc = subprocess.Popen(
            argv,
            stdin=subprocess.DEVNULL,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            bufsize=0,
        )
    except OSError as exc:
        for handle in (stdout_file, stderr_file):
            try:
                handle.close()
            except OSError:
                pass
        raise SandboxUnavailableError(
            "沙箱容器启动失败，请确认 Docker Desktop 已启动"
        ) from exc

    try:
        handle = StreamingJobHandle(
            spec=spec,
            container_name=container_name,
            paths=paths,
            proc=proc,
            executor=executor,
            stdout_file=stdout_file,
            stderr_file=stderr_file,
            max_stream_bytes=MAX_STREAM_BYTES,
            max_job_bytes=MAX_JOB_BYTES,
        )
    except Exception:
        # reader 线程未能启动：先尽力终止容器，绝不留孤儿。
        try:
            executor._docker_kill(container_name)
        except Exception:  # noqa: BLE001
            pass
        try:
            proc.kill()
        except OSError:
            pass
        for file_handle in (stdout_file, stderr_file):
            try:
                file_handle.close()
            except OSError:
                pass
        raise

    logger.info(
        "流式沙箱已启动：job_id=%s tool=%s container=%s",
        spec.job_id,
        spec.tool,
        container_name,
    )
    return handle


__all__ = [
    "CPU_LIMIT",
    "CONTAINER_USER",
    "EXEC_IMAGE",
    "JOB_CONTAINER_PREFIX",
    "LABEL_JOB_ID",
    "LABEL_MANAGED",
    "LABEL_RUN_ID",
    "LABEL_TASK_ID",
    "LABEL_WORKER_ID",
    "MAX_JOB_BYTES",
    "MAX_OUTPUT_CHARS",
    "MAX_STREAMING_TIMEOUT_SECONDS",
    "MAX_STREAM_BYTES",
    "MEMORY_LIMIT",
    "NET_IMAGE",
    "SANDBOX_DIR",
    "STREAM_READ_BYTES",
    "STREAM_STDERR",
    "STREAM_STDOUT",
    "TIMEOUT_SECONDS",
    "SandboxCancelResult",
    "SandboxExecutor",
    "SandboxRunResult",
    "SandboxUnavailableError",
    "StreamingJobHandle",
    "StreamingJobResult",
    "StreamingJobSpec",
    "get_sandbox_executor",
    "start_streaming_job",
]
