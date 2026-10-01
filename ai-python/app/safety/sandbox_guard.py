"""本文件用途
------------
安全沙箱守卫：工具调用门禁 + 文件路径白名单。

依据契约
--------
- ``doc/安全沙箱设计.md``（L1 活文档）
  - §2 两层隔离：**P0/P1 禁用 ``shell_exec`` / ``code_exec``，调用即返回「P2 阶段开放」**
  - §3 L1 白名单拦截：SQL/文件操作须参数化、最小权限
  - §3.4 工具门禁：统一异常处理，不把堆栈/密钥回显给客户端
- ``doc/架构决策记录.md`` D15（P0/P1 禁用 exec 类工具，P2 上 Docker 沙箱）、
  D32（L1 六个拦截维度的阶段归属）
- ``ai-python/app/core/config.py``（已存在，禁止改写）：
  ``settings.sandbox_enabled``（P2 启用）、``settings.sandbox_output_path``（产出落盘目录，白名单必填项）
- ``database/schema.sql`` 表 4 ``agent_configs.workspace_path``：工作区路径（文件操作白名单）

主要责任模块
------------
safety 层；由 ``app/tools/registry.py`` 与 ``app/core/orchestrator.py`` 在真正执行工具前调用。

设计原则
--------
1. **失败关闭（fail-closed）**：无法判定是否安全时一律拒绝，不做「默认放行」。
2. 门禁与路径校验都是**真实逻辑**，不含占位返回；未启用的能力以明确的
   「P2 阶段开放」拒绝，而不是静默假装成功。
3. TODO(P2)：接入 Docker 沙箱执行器（``ai-python/sandbox/``），
   把被门禁拦截的工具迁到隔离容器中执行。
"""

from __future__ import annotations

import logging
import os
from pathlib import Path
from typing import Iterable, Optional

from app.core.config import settings
from app.schemas.common import PHASE_GATE_MESSAGE, ApiError, ErrorCode

logger = logging.getLogger(__name__)

#: P0/P1 阶段禁用、计划 P2 开放的高危工具（doc/安全沙箱设计.md §3.4 / ADR D15）
PHASE_BLOCKED_TOOLS: frozenset[str] = frozenset({"shell_exec", "code_exec"})

#: 各被禁工具的开放阶段说明
PHASE_BLOCKED_REASON: dict[str, str] = {
    "shell_exec": PHASE_GATE_MESSAGE,
    "code_exec": PHASE_GATE_MESSAGE,
}


class ToolBlockedError(ApiError):
    """工具在当前阶段被禁用。"""

    def __init__(self, tool_name: str, reason: str) -> None:
        super().__init__(code=ErrorCode.FORBIDDEN, message=reason, http_status=403)
        self.tool_name = tool_name
        self.reason = reason


class PathNotAllowedError(ApiError):
    """目标路径不在白名单内（含路径穿越尝试）。"""

    def __init__(self, path: str) -> None:
        super().__init__(code=ErrorCode.FORBIDDEN, message="无权限访问", http_status=403)
        self.path = path


# ---------------------------------------------------------------------------
# 工具门禁
# ---------------------------------------------------------------------------


def is_tool_blocked(tool_name: str) -> bool:
    """判断工具是否在当前阶段被门禁拦截。"""
    return tool_name in PHASE_BLOCKED_TOOLS


def guard_tool_call(tool_name: str) -> None:
    """工具调用前门禁：P0/P1 命中 ``shell_exec`` / ``code_exec`` 即拒绝。

    Raises:
        ToolBlockedError: 工具在当前阶段被禁用（message 为「P2 阶段开放」）。
    """
    if is_tool_blocked(tool_name):
        logger.warning("拦截被门禁的工具调用：%s", tool_name)
        raise ToolBlockedError(tool_name, PHASE_BLOCKED_REASON.get(tool_name, PHASE_GATE_MESSAGE))

    # TODO(P2)：沙箱未启用前的兜底策略 —— 未登记的工具也应拒绝，避免「隐式放行」。
    #           当前仅在 tools/registry.py 中存在显式清单，故此处不额外拦截。


def guard_tools(tool_names: Iterable[str]) -> None:
    """批量门禁：任一工具被禁用即抛出，用于计划（plan_review）生成后的整体校验。"""
    for name in tool_names:
        guard_tool_call(name)


# ---------------------------------------------------------------------------
# 路径白名单
# ---------------------------------------------------------------------------


def default_allowed_roots(workspace_path: Optional[str] = None) -> list[Path]:
    """返回默认允许读写的根目录列表。

    - 产出落盘目录：``settings.sandbox_output_path``（doc/安全沙箱设计.md §3.1 / .env.example）
    - Agent 工作区：``workspace_path``（``agent_configs.workspace_path``）
    """
    roots: list[Path] = [settings.sandbox_output_path]
    if workspace_path:
        roots.append(Path(workspace_path))
    return roots


def _is_within(child: Path, root: Path) -> bool:
    """判断 child 是否位于 root 目录之内（Windows 下大小写不敏感）。"""
    try:
        child_n = os.path.normcase(str(child))
        root_n = os.path.normcase(str(root))
        return os.path.commonpath([child_n, root_n]) == root_n
    except ValueError:
        # 不同盘符时 commonpath 抛 ValueError，视为不在白名单内
        return False


def is_path_allowed(path: str | Path, allowed_roots: Iterable[Path]) -> bool:
    """校验路径是否落在任一白名单根目录内（先解析 ``..`` 等符号，防路径穿越）。"""
    target = Path(path).expanduser()
    try:
        resolved = target.resolve(strict=False)
    except OSError:
        return False
    return any(_is_within(resolved, Path(root).expanduser().resolve(strict=False)) for root in allowed_roots)


def resolve_safe_path(
    path: str | Path,
    *,
    workspace_path: Optional[str] = None,
    extra_roots: Optional[Iterable[Path]] = None,
    must_exist: bool = False,
) -> Path:
    """把用户/Agent 给定的路径解析为白名单内的绝对路径。

    Args:
        path: 待校验路径（可含相对段）。
        workspace_path: 该 Agent 的工作区路径，作为额外白名单根。
        extra_roots: 额外的白名单根目录。
        must_exist: 为真时要求路径已存在。

    Returns:
        Path: 已解析、且在白名单内的绝对路径。

    Raises:
        PathNotAllowedError: 路径不在白名单内（含越界与路径穿越）。
    """
    roots = default_allowed_roots(workspace_path)
    if extra_roots:
        roots.extend(Path(r) for r in extra_roots)

    if not is_path_allowed(path, roots):
        logger.warning("拦截越界路径访问：%s", path)
        raise PathNotAllowedError(str(path))

    resolved = Path(path).expanduser().resolve(strict=False)
    if must_exist and not resolved.exists():
        raise ApiError(ErrorCode.NOT_FOUND, "资源不存在", http_status=404)
    return resolved


def sandbox_config_snapshot() -> dict:
    """导出沙箱相关配置快照（不含密钥），用于日志与自检。"""
    return {
        "sandbox_enabled": settings.sandbox_enabled,
        "sandbox_output_dir": str(settings.sandbox_output_path),
        "blocked_tools": sorted(PHASE_BLOCKED_TOOLS),
    }


__all__ = [
    "PHASE_BLOCKED_REASON",
    "PHASE_BLOCKED_TOOLS",
    "PathNotAllowedError",
    "ToolBlockedError",
    "default_allowed_roots",
    "guard_tool_call",
    "guard_tools",
    "is_path_allowed",
    "is_tool_blocked",
    "resolve_safe_path",
    "sandbox_config_snapshot",
]