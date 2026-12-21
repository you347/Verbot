"""本文件用途
------------
P2 沙箱工具执行层：``code_exec`` / ``shell_exec``（L2 Docker 隔离）。

依据契约
--------
- ``doc/安全沙箱设计.md`` §3.4（P2 起开放这两个工具，运行于 L2 Docker）/ §3.5（路由表）/ §四（容器参数）
- ``doc/架构决策记录.md`` **D15**（P2 上 Docker）/ **D44**（门禁放开与容器落地同一次交付）
- ``doc/电子规划/p2/P2落地设计.md`` §3.2.4（只改阶段开关，不改 L1 校验逻辑）
- Stage V2 Phase B / V2-B2：同步 runner 卸载、有界并发与取消（不新增依赖）

设计原则
--------
1. **绝不在宿主裸跑**：本模块只把代码交给 ``sandbox.runner``；Docker 不可用时
   ``runner`` 抛 ``SandboxUnavailableError``（fail-closed），不退化执行。
2. 门禁（``assert_tool_invokable``）与限流（``enforce_rate_limit``）与其他工具一致。
3. 返回结构与其他工具统一为 ``ToolResult``；容器 stderr 中的**宿主路径**做遮蔽。
4. **不阻塞事件循环**（V2-B2）：同步 Docker runner 一律经 ``asyncio.to_thread``
   在线程池执行；长命令期间 WS 心跳、审批、stop 仍可调度。
5. **有界并发**（V2-B2）：进程内 ``asyncio.Semaphore`` 限制同时运行的沙箱任务
   （``sandbox_max_concurrent``，默认 2）；超限默认排队，可配置拒绝/排队超时；
   取消与异常路径都释放信号量。
6. **取消可生效**（V2-B2）：每次执行预生成唯一容器名交给 runner 登记；本协程被
   ``CancelledError`` 取消时调用 ``executor.cancel(name)`` 实际 ``docker kill``，
   再原样上抛取消，绝不把「线程结束」冒充「容器已终止」。
"""

from __future__ import annotations

import asyncio
import logging
import os
import time
import uuid
import weakref
from pathlib import Path
from typing import Any, Callable, Optional, Sequence

from app.safety.sandbox_guard import normalize_agent_path, resolve_safe_path
from app.schemas.common import ApiError, ErrorCode
from app.tools.base import ToolResult, assert_tool_invokable, enforce_rate_limit
from app.tools.diagnostics import attach_diagnostics

logger = logging.getLogger(__name__)

#: code_exec 的 language 入口当前只支持 python；沙箱镜像另装 Node.js 18
#: （node/npm）与 git/jq/zip/unzip/file，可由 Python subprocess 或 shell_exec 调用。
_SUPPORTED_LANGUAGES = frozenset({"python"})

#: 容器内固定挂载点
_CONTAINER_WORKSPACE = "/workspace"
_CONTAINER_OUTPUT = "/output"

#: 并发上限缺省值（与 ``Settings.sandbox_max_concurrent`` 默认保持一致）
_DEFAULT_MAX_CONCURRENT = 2

#: 工具层 ``wait_for`` 相对 runner 超时的**兜底宽限**（秒）。
#: 正常超时由 runner 自己在 ``timeout_s`` 处 ``docker kill`` 并返回 timed_out；
#: 本层只在 runner 连「超时 + kill」都卡死时兜底，避免协程永久挂起。
_TOOL_TIMEOUT_GRACE_SECONDS = 5.0

#: 按事件循环缓存信号量：``asyncio.Semaphore`` 与创建它的 loop 绑定
#: （测试与部分运行时会在不同 loop 间切换），不能做进程级单例，
#: 否则会把等待者挂到已关闭/错误的 loop 上。
_semaphores: "weakref.WeakKeyDictionary[asyncio.AbstractEventLoop, tuple[int, asyncio.Semaphore]]" = (
    weakref.WeakKeyDictionary()
)


_MAX_OUTPUT_SNAPSHOT_FILES = 5000


def _snapshot_output_state() -> Optional[dict[str, tuple[int, int]]]:
    """记录产出目录的 (mtime_ns,size)；超过上限或读取失败返回 None（按未知处理）。"""
    from app.core.config import settings

    root = Path(settings.sandbox_output_path)
    if not root.exists():
        return {}
    state: dict[str, tuple[int, int]] = {}
    try:
        for current, _dirs, files in os.walk(root):
            for name in files:
                if len(state) >= _MAX_OUTPUT_SNAPSHOT_FILES:
                    return None
                path = Path(current) / name
                try:
                    stat = path.stat()
                except OSError:
                    continue
                state[str(path)] = (stat.st_mtime_ns, stat.st_size)
    except OSError:
        return None
    return state


def _output_changed(
    before: Optional[dict[str, tuple[int, int]]],
    after: Optional[dict[str, tuple[int, int]]],
) -> Optional[bool]:
    if before is None or after is None:
        return None
    return before != after


def _extra_mount_pairs(
    workspace_path: Optional[str], workspace_paths: Optional[Sequence[str]]
) -> list[tuple[str, str]]:
    """LA-13：关联文件夹（不含主文件夹）→ 容器只读挂载对；失败 fail-soft 返回空。"""
    extras = [
        str(path)
        for path in (workspace_paths or ())
        if str(path or "").strip() and str(path) != str(workspace_path or "")
    ]
    if not extras:
        return []
    try:
        from sandbox.runner import extra_readonly_mounts  # noqa: WPS433

        return extra_readonly_mounts(workspace_path, extras)
    except Exception:  # noqa: BLE001 - 挂载规划失败不扩大权限，仅不挂载
        return []


def _map_host_paths_for_container(
    text: str,
    workspace_path: Optional[str],
    extra_mounts: Sequence[tuple[str, str]] = (),
) -> str:
    """把宿主任务路径/产出路径/关联文件夹路径替换成沙箱内挂载点。

    模型经常把 file_read 用的宿主路径原样带进 code_exec/shell_exec；容器里并不存在
    ``/workspaces/...``，只会导致 FileNotFoundError。这里只做已知挂载点的字符串映射：
    任务工作区 → ``/workspace``，关联文件夹 → ``/workspace_ro/N``，产出目录 → ``/output``。
    """
    if not text:
        return text
    from app.core.config import settings

    pairs: list[tuple[str, str]] = []
    if workspace_path:
        pairs.append((str(workspace_path), _CONTAINER_WORKSPACE))
        try:
            resolved = str(Path(workspace_path).resolve(strict=False))
            if resolved and resolved != str(workspace_path):
                pairs.append((resolved, _CONTAINER_WORKSPACE))
        except OSError:
            pass
    for host, container in extra_mounts or ():
        if not host:
            continue
        pairs.append((str(host), container))
        try:
            resolved = str(Path(host).resolve(strict=False))
            if resolved and resolved != str(host):
                pairs.append((resolved, container))
        except OSError:
            pass
    pairs.append((str(settings.sandbox_output_path), _CONTAINER_OUTPUT))
    for host, container in sorted(pairs, key=lambda item: len(item[0]), reverse=True):
        if not host:
            continue
        text = text.replace(host, container)
        text = text.replace(host.replace("\\", "/"), container)
    return text


def _elapsed_ms(start: float) -> int:
    return int((time.perf_counter() - start) * 1000)


def _new_container_name() -> str:
    """预生成唯一容器名（runner 校验 ``verbot-`` 前缀后登记，取消时按名 kill）。"""
    return f"verbot-sbx-{uuid.uuid4().hex[:12]}"


def _max_concurrent() -> int:
    from app.core.config import settings

    return max(
        1,
        int(
            getattr(settings, "sandbox_max_concurrent", _DEFAULT_MAX_CONCURRENT)
            or _DEFAULT_MAX_CONCURRENT
        ),
    )


def _get_semaphore() -> asyncio.Semaphore:
    """取当前事件循环的并发信号量（懒加载，按 loop 隔离）。"""
    loop = asyncio.get_running_loop()
    limit = _max_concurrent()
    entry = _semaphores.get(loop)
    if entry is None or entry[0] != limit:
        sem = asyncio.Semaphore(limit)
        _semaphores[loop] = (limit, sem)
        return sem
    return entry[1]


def _effective_timeout_seconds() -> int:
    """工具层生效超时：与 runner 内部 120 秒契约取**更严者**。

    - 配置为 0 或负数：只用 runner 的 120 秒；
    - 配置 > 120：仍按 120 秒（§四 契约不允许放宽）；
    - 配置 < 120：收紧到配置值（runner 与该层都按更严值执行）。
    """
    from app.core.config import settings
    from sandbox.runner import TIMEOUT_SECONDS

    configured = int(
        getattr(settings, "sandbox_exec_timeout_seconds", TIMEOUT_SECONDS) or 0
    )
    if configured <= 0:
        return TIMEOUT_SECONDS
    return min(configured, TIMEOUT_SECONDS)


def _busy_result(tool: str, start: float, reason: str) -> ToolResult:
    return ToolResult(
        tool=tool,
        ok=False,
        message=reason,
        elapsed_ms=_elapsed_ms(start),
    )


async def _acquire_slot(
    tool: str, start: float
) -> tuple[Optional[asyncio.Semaphore], Optional[ToolResult]]:
    """获取并发槽位。

    返回 ``(sem, None)`` 表示已获取（调用方必须在 ``finally`` 里 ``sem.release()``）；
    返回 ``(None, busy)`` 表示按配置拒绝/排队超时，**未获取**任何槽位。
    排队等待使用 ``await``，不阻塞事件循环；等待期间被取消会直接向上抛。
    """
    from app.core.config import settings

    sem = _get_semaphore()
    limit = _max_concurrent()
    policy = str(getattr(settings, "sandbox_queue_policy", "wait") or "wait").strip().lower()

    if policy == "reject" and sem.locked():
        logger.warning("沙箱并发已满，按 reject 策略拒绝：tool=%s limit=%s", tool, limit)
        return None, _busy_result(
            tool, start, f"沙箱并发已达上限（{limit}），任务未执行，请稍后重试"
        )

    wait_s = float(getattr(settings, "sandbox_queue_timeout_seconds", 0.0) or 0.0)
    if wait_s > 0:
        if sem.locked():
            logger.info("沙箱并发已满，排队等待（上限 %s 秒）：tool=%s", wait_s, tool)
        try:
            await asyncio.wait_for(sem.acquire(), timeout=wait_s)
        except TimeoutError:
            logger.warning("沙箱排队超时：tool=%s wait_s=%s limit=%s", tool, wait_s, limit)
            return None, _busy_result(
                tool,
                start,
                f"沙箱繁忙（并发上限 {limit}），排队 {wait_s:g} 秒未获执行，请稍后重试",
            )
        return sem, None

    if sem.locked():
        logger.info("沙箱并发已满，排队等待（不限时，可被 stop 取消）：tool=%s limit=%s", tool, limit)
    await sem.acquire()
    return sem, None


async def _terminate_container(tool: str, executor: object, name: str) -> tuple[bool, str]:
    """终止容器并如实报告；返回 ``(是否已确认无残留运行, 失败说明)``。

    ``cancel`` 本身是同步阻塞调用（最多等 ``docker kill`` 15 秒），放进线程执行，
    避免在取消处理路径上反过来阻塞事件循环。
    """
    cancel = getattr(executor, "cancel", None)
    if not callable(cancel):
        logger.warning(
            "沙箱执行器不支持 cancel，无法确认容器已终止：tool=%s container=%s", tool, name
        )
        return False, "执行器不支持取消，终止未确认"

    try:
        outcome = await asyncio.shield(asyncio.to_thread(cancel, name))
    except asyncio.CancelledError:
        raise
    except Exception as exc:  # noqa: BLE001 - 终止失败只记录，不掩盖原始取消/超时
        logger.warning(
            "沙箱终止调用失败：tool=%s container=%s error=%s", tool, name, type(exc).__name__
        )
        return False, f"终止调用失败（{type(exc).__name__}），终止未确认"

    found = bool(getattr(outcome, "found", False))
    killed = bool(getattr(outcome, "killed", False))
    detail = str(getattr(outcome, "detail", "") or "")
    if killed:
        logger.info("沙箱容器已终止：tool=%s container=%s", tool, name)
        return True, ""
    if not found:
        # 尚未启动（runner 会在启动前拦截）或已自然结束：没有可残留的运行容器。
        logger.info(
            "沙箱取消已登记或容器已结束：tool=%s container=%s detail=%s", tool, name, detail
        )
        return True, ""
    logger.warning("沙箱容器终止未确认：tool=%s container=%s detail=%s", tool, name, detail)
    return False, detail or "docker kill 失败，终止未确认"


async def _run_sandbox(
    tool: str,
    executor: object,
    name: str,
    run: Callable[..., object],
    run_kwargs: dict[str, Any],
    *,
    timeout_s: int,
) -> tuple[object, str]:
    """在线程池执行同步 runner，并处理取消与工具层兜底超时。

    返回 ``(SandboxRunResult, 终止失败说明)``；调用方取消时**原样上抛**
    ``CancelledError``（先尝试 ``docker kill``），绝不吞掉取消。
    """
    from sandbox.runner import SandboxRunResult

    started = time.perf_counter()
    try:
        result = await asyncio.wait_for(
            asyncio.to_thread(run, **run_kwargs, name=name, timeout_s=timeout_s),
            timeout=timeout_s + _TOOL_TIMEOUT_GRACE_SECONDS,
        )
        return result, ""
    except TimeoutError:
        logger.warning(
            "沙箱工具层兜底超时（runner %ss + 宽限 %ss），终止容器：tool=%s container=%s",
            timeout_s,
            _TOOL_TIMEOUT_GRACE_SECONDS,
            tool,
            name,
        )
        confirmed, detail = await _terminate_container(tool, executor, name)
        result = SandboxRunResult(
            ok=False,
            exit_code=-1,
            stderr="工具层兜底超时：runner 未在宽限内返回",
            timed_out=True,
            elapsed_ms=int((time.perf_counter() - started) * 1000),
            timeout_s=timeout_s,
        )
        return result, ("" if confirmed else detail)
    except asyncio.CancelledError:
        logger.warning("沙箱工具被取消，正在终止容器：tool=%s container=%s", tool, name)
        await _terminate_container(tool, executor, name)
        raise


def _sanitize(
    text: str,
    *,
    workspace_path: Optional[str],
    extra_mounts: Sequence[tuple[str, str]] = (),
) -> str:
    """遮蔽容器输出里可能出现的**宿主路径**（§八：不回显宿主目录结构）。"""
    if not text:
        return text

    replacements: list[tuple[str, str]] = []
    if workspace_path:
        replacements.append((workspace_path, _CONTAINER_WORKSPACE))
        try:
            replacements.append(
                (str(Path(workspace_path).resolve(strict=False)), _CONTAINER_WORKSPACE)
            )
        except OSError:
            pass
    for host, container in extra_mounts or ():
        if not host:
            continue
        replacements.append((str(host), container))
        try:
            resolved = str(Path(host).resolve(strict=False))
            if resolved != str(host):
                replacements.append((resolved, container))
        except OSError:
            pass
    try:
        from app.core.config import settings

        replacements.append((str(settings.sandbox_output_path), _CONTAINER_OUTPUT))
    except Exception:  # noqa: BLE001 - 遮蔽失败不影响主流程
        pass

    for host, container in sorted(replacements, key=lambda item: len(item[0]), reverse=True):
        if host:
            text = text.replace(host, container)
    return text


def _to_tool_result(tool: str, result: object, start: float) -> ToolResult:
    """把 ``SandboxRunResult`` 转为统一 ``ToolResult``。"""
    exit_code = getattr(result, "exit_code", -1)
    timed_out = bool(getattr(result, "timed_out", False))
    cancelled = bool(getattr(result, "cancelled", False))
    ok = bool(getattr(result, "ok", False))
    timeout_s = int(getattr(result, "timeout_s", 120) or 120)

    if timed_out:
        message = f"沙箱执行超时（{timeout_s} 秒），已强制终止"
    elif cancelled:
        message = "沙箱执行已取消（容器未启动）"
    elif ok:
        message = "沙箱执行完成"
    else:
        message = f"沙箱执行失败（退出码 {exit_code}）"

    return ToolResult(
        tool=tool,
        ok=ok,
        data={
            "level": "L2",
            "exit_code": exit_code,
            "stdout": getattr(result, "stdout", ""),
            "stderr": getattr(result, "stderr", ""),
            "timed_out": timed_out,
            "sandbox_elapsed_ms": getattr(result, "elapsed_ms", 0),
        },
        message=message,
        truncated=bool(getattr(result, "truncated", False)),
        elapsed_ms=_elapsed_ms(start),
    )


def _is_background(value: Any) -> bool:
    """严格解析 ``background``：只有显式真值才进后台分支。

    模型偶尔把布尔参数写成字符串；``"false"`` 绝不能被当成真值
    （否则会静默改变同步执行语义）。
    """
    if value is True:
        return True
    if isinstance(value, str):
        return value.strip().lower() in {"true", "1", "yes", "on"}
    return False


async def _background_tool_result(
    tool: str,
    payload: dict[str, Any],
    start: float,
) -> ToolResult:
    """H3A-P2：后台提交分支（不占沙箱信号量、不执行同步 runner）。

    提交失败一律显式 ``ok=False`` + ``error_code``（不静默改同步）；
    成功后只返回 ``{job_id, status, message}``，正文走 Job 输出 API。
    """
    from app.jobs.manager import submit_background_job  # 延迟导入，避免加载期副作用

    submission = await submit_background_job(tool=tool, payload=payload)
    if not submission.ok:
        return ToolResult(
            tool=tool,
            ok=False,
            error_code=submission.error_code,
            message=submission.message,
            elapsed_ms=_elapsed_ms(start),
        )
    return ToolResult(
        tool=tool,
        ok=True,
        data={
            "job_id": submission.job_id,
            "status": submission.state,
            "message": submission.message,
        },
        message=submission.message,
        elapsed_ms=_elapsed_ms(start),
    )


async def code_exec(
    language: str = "python",
    source: str = "",
    *,
    workspace_path: Optional[str] = None,
    workspace_paths: Optional[Sequence[str]] = None,
    agent_id: Optional[int] = None,
    background: bool = False,
) -> ToolResult:
    """在**执行沙箱**（断网容器）中执行一段代码。"""
    start = time.perf_counter()
    assert_tool_invokable("code_exec")
    enforce_rate_limit(agent_id)

    lang = (language or "python").strip().lower()
    if lang not in _SUPPORTED_LANGUAGES:
        return ToolResult(
            tool="code_exec",
            ok=False,
            message=f"沙箱暂不支持该语言：{lang}（当前仅支持 python）",
            elapsed_ms=_elapsed_ms(start),
        )
    if not (source or "").strip():
        raise ApiError(ErrorCode.PARAM_INVALID, "source 不能为空", http_status=400)
    extra_mounts = _extra_mount_pairs(workspace_path, workspace_paths)
    extra_paths = [host for host, _container in extra_mounts]
    source = _map_host_paths_for_container(source, workspace_path, extra_mounts)

    # H3A-P2：background=true 走 Job Manager 提交；同步路径（默认）完全不变。
    if _is_background(background):
        payload: dict[str, Any] = {"source": source, "workspace_path": workspace_path}
        if extra_paths:
            payload["extra_workspace_paths"] = extra_paths
        return await _background_tool_result("code_exec", payload, start)

    from sandbox.runner import get_sandbox_executor  # 延迟导入，避免加载期副作用

    sem, busy = await _acquire_slot("code_exec", start)
    if busy is not None:
        return busy
    assert sem is not None

    executor = get_sandbox_executor()
    name = _new_container_name()
    output_before = _snapshot_output_state()
    run_kwargs: dict[str, Any] = {"source": source, "workspace_path": workspace_path}
    if extra_mounts:
        run_kwargs["extra_mounts"] = extra_mounts
    try:
        result, kill_detail = await _run_sandbox(
            "code_exec",
            executor,
            name,
            executor.run_python,
            run_kwargs,
            timeout_s=_effective_timeout_seconds(),
        )
    finally:
        sem.release()

    tool_result = _to_tool_result("code_exec", result, start)
    if tool_result.data:
        tool_result.data["output_changed"] = _output_changed(
            output_before, _snapshot_output_state()
        )
    if kill_detail:
        tool_result.message = f"{tool_result.message}；{kill_detail}"
    if tool_result.data:
        tool_result.data["stdout"] = _sanitize(
            str(tool_result.data.get("stdout") or ""),
            workspace_path=workspace_path,
            extra_mounts=extra_mounts,
        )
        tool_result.data["stderr"] = _sanitize(
            str(tool_result.data.get("stderr") or ""),
            workspace_path=workspace_path,
            extra_mounts=extra_mounts,
        )
        tool_result.data = attach_diagnostics(
            tool_result.data,
            command=source,
            exit_code=tool_result.data.get("exit_code"),
        )
    return tool_result


async def shell_exec(
    command: str = "",
    cwd: Optional[str] = None,
    *,
    workspace_path: Optional[str] = None,
    workspace_paths: Optional[Sequence[str]] = None,
    agent_id: Optional[int] = None,
    background: bool = False,
) -> ToolResult:
    """在**执行沙箱**（断网容器）中执行一条 Shell 命令。"""
    start = time.perf_counter()
    assert_tool_invokable("shell_exec")
    enforce_rate_limit(agent_id)

    if not (command or "").strip():
        raise ApiError(ErrorCode.PARAM_INVALID, "command 不能为空", http_status=400)
    extra_mounts = _extra_mount_pairs(workspace_path, workspace_paths)
    extra_paths = [host for host, _container in extra_mounts]
    command = _map_host_paths_for_container(command, workspace_path, extra_mounts)

    workdir = _CONTAINER_WORKSPACE
    if cwd:
        # cwd 必须在白名单内（主文件夹或关联文件夹），且能映射进容器只读挂载点（否则 403）
        resolved = resolve_safe_path(
            normalize_agent_path(cwd, workspace_path),
            workspace_path=workspace_path,
            workspace_paths=workspace_paths,
            must_exist=False,
        )
        if not workspace_path:
            raise ApiError(ErrorCode.FORBIDDEN, "未配置工作区，无法指定 cwd", http_status=403)
        ws = Path(workspace_path).resolve(strict=False)
        workdir = ""
        try:
            rel = resolved.relative_to(ws)
            workdir = (
                f"{_CONTAINER_WORKSPACE}/{rel.as_posix()}"
                if str(rel) != "." else _CONTAINER_WORKSPACE
            )
        except ValueError:
            for host, container in extra_mounts:
                try:
                    extra_root = Path(host).resolve(strict=False)
                    rel_extra = resolved.relative_to(extra_root)
                except (OSError, ValueError):
                    continue
                workdir = (
                    f"{container}/{rel_extra.as_posix()}"
                    if str(rel_extra) != "." else container
                )
                break
        if not workdir:
            raise ApiError(ErrorCode.FORBIDDEN, "工作目录不在工作区内", http_status=403)

    wrapped = f"cd {workdir} 2>/dev/null || true; {command}"

    # H3A-P2：background=true 走 Job Manager 提交（payload 与同步路径同一 wrapped 命令）；
    # 同步路径（默认）完全不变，仍受信号量与 120s 超时约束。
    if _is_background(background):
        payload: dict[str, Any] = {"command": wrapped, "workspace_path": workspace_path}
        if extra_paths:
            payload["extra_workspace_paths"] = extra_paths
        return await _background_tool_result("shell_exec", payload, start)

    from sandbox.runner import get_sandbox_executor

    sem, busy = await _acquire_slot("shell_exec", start)
    if busy is not None:
        return busy
    assert sem is not None

    executor = get_sandbox_executor()
    name = _new_container_name()
    output_before = _snapshot_output_state()
    run_kwargs: dict[str, Any] = {"command": wrapped, "workspace_path": workspace_path}
    if extra_mounts:
        run_kwargs["extra_mounts"] = extra_mounts
    try:
        result, kill_detail = await _run_sandbox(
            "shell_exec",
            executor,
            name,
            executor.run_shell,
            run_kwargs,
            timeout_s=_effective_timeout_seconds(),
        )
    finally:
        sem.release()

    tool_result = _to_tool_result("shell_exec", result, start)
    if tool_result.data:
        tool_result.data["output_changed"] = _output_changed(
            output_before, _snapshot_output_state()
        )
    if kill_detail:
        tool_result.message = f"{tool_result.message}；{kill_detail}"
    if tool_result.data:
        tool_result.data["cwd"] = workdir
        tool_result.data["stdout"] = _sanitize(
            str(tool_result.data.get("stdout") or ""),
            workspace_path=workspace_path,
            extra_mounts=extra_mounts,
        )
        tool_result.data["stderr"] = _sanitize(
            str(tool_result.data.get("stderr") or ""),
            workspace_path=workspace_path,
            extra_mounts=extra_mounts,
        )
        tool_result.data = attach_diagnostics(
            tool_result.data,
            command=command,
            exit_code=tool_result.data.get("exit_code"),
        )
    return tool_result


__all__ = ["code_exec", "shell_exec"]
