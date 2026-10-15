"""本文件用途
------------
P2 沙箱工具执行层：``code_exec`` / ``shell_exec``（L2 Docker 隔离）。

依据契约
--------
- ``doc/安全沙箱设计.md`` §3.4（P2 起开放这两个工具，运行于 L2 Docker）/ §3.5（路由表）/ §四（容器参数）
- ``doc/架构决策记录.md`` **D15**（P2 上 Docker）/ **D44**（门禁放开与容器落地同一次交付）
- ``doc/电子规划/p2/P2落地设计.md`` §3.2.4（只改阶段开关，不改 L1 校验逻辑）

设计原则
--------
1. **绝不在宿主裸跑**：本模块只把代码交给 ``sandbox.runner``；Docker 不可用时
   ``runner`` 抛 ``SandboxUnavailableError``（fail-closed），不退化执行。
2. 门禁（``assert_tool_invokable``）与限流（``enforce_rate_limit``）与其他工具一致。
3. 返回结构与其他工具统一为 ``ToolResult``；容器 stderr 中的**宿主路径**做遮蔽。
"""

from __future__ import annotations

import logging
import time
from pathlib import Path
from typing import Optional

from app.safety.sandbox_guard import resolve_safe_path
from app.schemas.common import ApiError, ErrorCode
from app.tools.base import ToolResult, assert_tool_invokable, enforce_rate_limit

logger = logging.getLogger(__name__)

#: 预构建镜像（D28）当前只装 Python 运行时
_SUPPORTED_LANGUAGES = frozenset({"python"})

#: 容器内固定挂载点
_CONTAINER_WORKSPACE = "/workspace"
_CONTAINER_OUTPUT = "/output"


def _elapsed_ms(start: float) -> int:
    return int((time.perf_counter() - start) * 1000)


def _sanitize(text: str, *, workspace_path: Optional[str]) -> str:
    """遮蔽容器输出里可能出现的**宿主路径**（§八：不回显宿主目录结构）。"""
    if not text:
        return text

    replacements: list[tuple[str, str]] = []
    if workspace_path:
        replacements.append((workspace_path, _CONTAINER_WORKSPACE))
        replacements.append(
            (str(Path(workspace_path).resolve(strict=False)), _CONTAINER_WORKSPACE)
        )
    try:
        from app.core.config import settings

        replacements.append((str(settings.sandbox_output_path), _CONTAINER_OUTPUT))
    except Exception:  # noqa: BLE001 - 遮蔽失败不影响主流程
        pass

    for host, container in replacements:
        if host:
            text = text.replace(host, container)
    return text


def _to_tool_result(tool: str, result: object, start: float) -> ToolResult:
    """把 ``SandboxRunResult`` 转为统一 ``ToolResult``。"""
    exit_code = getattr(result, "exit_code", -1)
    timed_out = bool(getattr(result, "timed_out", False))
    ok = bool(getattr(result, "ok", False))

    if timed_out:
        message = "沙箱执行超时（120 秒），已强制终止"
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


async def code_exec(
    language: str = "python",
    source: str = "",
    *,
    workspace_path: Optional[str] = None,
    agent_id: Optional[int] = None,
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

    from sandbox.runner import get_sandbox_executor  # 延迟导入，避免加载期副作用

    result = get_sandbox_executor().run_python(source, workspace_path=workspace_path)
    tool_result = _to_tool_result("code_exec", result, start)
    if tool_result.data:
        tool_result.data["stdout"] = _sanitize(
            str(tool_result.data.get("stdout") or ""), workspace_path=workspace_path
        )
        tool_result.data["stderr"] = _sanitize(
            str(tool_result.data.get("stderr") or ""), workspace_path=workspace_path
        )
    return tool_result


async def shell_exec(
    command: str = "",
    cwd: Optional[str] = None,
    *,
    workspace_path: Optional[str] = None,
    agent_id: Optional[int] = None,
) -> ToolResult:
    """在**执行沙箱**（断网容器）中执行一条 Shell 命令。"""
    start = time.perf_counter()
    assert_tool_invokable("shell_exec")
    enforce_rate_limit(agent_id)

    if not (command or "").strip():
        raise ApiError(ErrorCode.PARAM_INVALID, "command 不能为空", http_status=400)

    workdir = _CONTAINER_WORKSPACE
    if cwd:
        # cwd 必须在白名单内，且能映射进容器挂载点（否则 403，不静默忽略）
        resolved = resolve_safe_path(cwd, workspace_path=workspace_path, must_exist=False)
        if not workspace_path:
            raise ApiError(ErrorCode.FORBIDDEN, "未配置工作区，无法指定 cwd", http_status=403)
        ws = Path(workspace_path).resolve(strict=False)
        try:
            rel = resolved.relative_to(ws)
        except ValueError as exc:
            raise ApiError(ErrorCode.FORBIDDEN, "工作目录不在工作区内", http_status=403) from exc
        workdir = f"{_CONTAINER_WORKSPACE}/{rel.as_posix()}" if str(rel) != "." else _CONTAINER_WORKSPACE

    wrapped = f"cd {workdir} 2>/dev/null || true; {command}"

    from sandbox.runner import get_sandbox_executor

    result = get_sandbox_executor().run_shell(wrapped, workspace_path=workspace_path)
    tool_result = _to_tool_result("shell_exec", result, start)
    if tool_result.data:
        tool_result.data["cwd"] = workdir
        tool_result.data["stdout"] = _sanitize(
            str(tool_result.data.get("stdout") or ""), workspace_path=workspace_path
        )
        tool_result.data["stderr"] = _sanitize(
            str(tool_result.data.get("stderr") or ""), workspace_path=workspace_path
        )
    return tool_result


__all__ = ["code_exec", "shell_exec"]
