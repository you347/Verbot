"""本文件用途
------------
安全沙箱守卫：工具调用门禁 + 文件路径白名单。

依据契约
--------
- ``doc/安全沙箱设计.md`` §二（两层隔离）/§三（L1 白名单拦截）
  - §3.4 工具门禁：**P0/P1 禁用 ``shell_exec`` / ``code_exec``，调用即返回「P2 阶段开放」**（ADR D15）
  - §3.1/§3.2 文件路径白名单：SQL/文件操作须参数化、最小权限
  - §八 安全审计日志：统一异常处理，不把堆栈/密钥回显给客户端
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
3. **P2 已闭环**：``code_exec`` / ``shell_exec`` 在 ``SANDBOX_ENABLED=true`` 时放行，
   改由 ``ai-python/sandbox/runner.py`` 的 L2 容器执行（**D44**：门禁放开与容器落地必须同批交付）；
   未登记工具一律拒绝，不再「隐式放行」。
"""

from __future__ import annotations

import logging
import os
import re
import tempfile
from functools import lru_cache
from pathlib import Path
from typing import Iterable, Optional

from app.core.config import AI_PYTHON_DIR, settings
from app.schemas.common import PHASE_GATE_MESSAGE, ApiError, ErrorCode, FileTypeBlockedError

logger = logging.getLogger(__name__)

#: P0/P1 阶段禁用、计划 P2 开放的高危工具（doc/安全沙箱设计.md §3.4，ADR D15）
PHASE_BLOCKED_TOOLS: frozenset[str] = frozenset({"shell_exec", "code_exec", "browser"})

#: 各被禁工具的开放阶段说明
PHASE_BLOCKED_REASON: dict[str, str] = {
    "shell_exec": PHASE_GATE_MESSAGE,
    "code_exec": PHASE_GATE_MESSAGE,
    "browser": PHASE_GATE_MESSAGE,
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


def sandbox_exec_enabled() -> bool:
    """L2 执行沙箱是否已启用（``SANDBOX_ENABLED``，默认 False）。

    - ``False``：P0/P1 形态 —— ``shell_exec`` / ``code_exec`` 一律拦截；
    - ``True`` ：P2 形态 —— 放行，改由 L2 Docker 容器执行（D15 / D44）。
    """
    return bool(settings.sandbox_enabled)


def is_tool_blocked(tool_name: str) -> bool:
    """判断工具是否在当前阶段被门禁拦截。

    ``PHASE_BLOCKED_TOOLS`` 内的工具仅在**沙箱未启用**时被拦截；
    沙箱启用后放行（执行隔离交给 L2 容器，见 ``sandbox/runner.py``）。
    """
    if tool_name in PHASE_BLOCKED_TOOLS:
        return not sandbox_exec_enabled()
    return False


def guard_tool_call(tool_name: str) -> None:
    """工具调用前门禁：阶段禁用 + 未登记工具兜底（fail-closed）。

    Raises:
        ToolBlockedError: 工具在当前阶段被禁用（message 为「P2 阶段开放」），
            或工具**未登记**在 ``tools/registry.py``（避免「隐式放行」）。
    """
    if is_tool_blocked(tool_name):
        logger.warning("拦截被门禁的工具调用：%s", tool_name)
        raise ToolBlockedError(tool_name, PHASE_BLOCKED_REASON.get(tool_name, PHASE_GATE_MESSAGE))

    # TODO(P2) 已闭环：未登记的工具一律拒绝，避免「隐式放行」。
    # 延迟导入 registry，避免 registry ←→ sandbox_guard 的模块级循环依赖。
    from app.tools.registry import get_tool_registry  # noqa: WPS433

    if get_tool_registry().get(tool_name) is None:
        logger.warning("拦截未登记的工具调用：%s", tool_name)
        raise ToolBlockedError(tool_name, f"未登记的工具：{tool_name}")


def guard_tools(tool_names: Iterable[str]) -> None:
    """批量门禁：任一工具被禁用即抛出，用于计划（plan_review）生成后的整体校验。"""
    for name in tool_names:
        guard_tool_call(name)


# ---------------------------------------------------------------------------
# 路径白名单
# ---------------------------------------------------------------------------


def normalize_agent_path(path: str | Path, workspace_path: Optional[str] = None) -> str:
    """把模型常用的沙箱路径映射回宿主可校验路径。

    - ``/workspace`` / ``/workspace/...`` → 当前任务工作区；
    - ``/output`` / ``/output/...`` → 产出目录（settings.sandbox_output_path）；
    - 其它绝对/相对路径原样返回，交由 ``resolve_safe_path`` 校验。
    """
    raw = str(path or "").strip()
    if not raw:
        return raw
    normalized = raw.replace("\\", "/")
    if normalized == "/workspace" or normalized.startswith("/workspace/"):
        if not workspace_path:
            return raw
        suffix = normalized[len("/workspace"):].lstrip("/")
        root = Path(workspace_path).expanduser()
        return str(root / suffix) if suffix else str(root)
    if normalized == "/output" or normalized.startswith("/output/"):
        suffix = normalized[len("/output"):].lstrip("/")
        root = settings.sandbox_output_path
        return str(root / suffix) if suffix else str(root)
    # LA-13：相对路径优先落到主文件夹（未显式指定路径的产物默认根 = 主文件夹）；
    # Windows 盘符/UNC/Unix 绝对路径保持原样，由 resolve_safe_path 校验多根白名单。
    if workspace_path:
        is_abs = (
            os.path.isabs(raw)
            or normalized.startswith("/")
            or bool(re.match(r"^[A-Za-z]:[\\/]", raw))
            or raw.startswith("\\\\")
        )
        if not is_abs:
            return str(Path(workspace_path).expanduser() / raw)
    return raw


def current_task_temp_root(base_temp_root: Path) -> Path:
    """返回当前任务隔离的临时目录根（无任务上下文时回落到基础临时根）。

    每个任务只能读写 ``<temp>/tasks/<task_id>``，避免共享整个临时根导致跨任务
    读取/覆盖其他任务的临时文件。
    """
    try:
        from app.jobs.context import get_tool_call_context  # noqa: WPS433

        context = get_tool_call_context()
    except Exception:  # noqa: BLE001 - 上下文不可用时保守回落
        context = None
    task_id = getattr(context, "task_id", 0) if context is not None else 0
    if isinstance(task_id, int) and not isinstance(task_id, bool) and task_id > 0:
        return (base_temp_root / "tasks" / str(task_id)).resolve(strict=False)
    return base_temp_root


@lru_cache(maxsize=64)
def _cached_roots(
    output_dir: str,
    temp_dirname: str,
    temp_base: str,
    workspace: str,
    temp_scope: str,
    extra_workspaces: str = "",
) -> tuple[Path, ...]:
    """按配置值缓存已解析的白名单根。

    键使用**原始配置字符串**，测试 monkeypatch ``settings.*`` 时会自然失效；
    避免每次工具调用都 ``Path.resolve``（Windows bind mount 上单次可达 1-3ms）。
    """
    output = Path(output_dir)
    if not output.is_absolute():
        output = (AI_PYTHON_DIR / output).resolve()
    roots: list[Path] = [output]
    if workspace:
        primary = Path(workspace).expanduser().resolve(strict=False)
        if primary not in roots:
            roots.append(primary)
    # LA-13：分组关联文件夹（多根白名单，均允许读写）
    for raw_extra in extra_workspaces.split("\n") if extra_workspaces else []:
        if not raw_extra.strip():
            continue
        extra = Path(raw_extra).expanduser().resolve(strict=False)
        if extra not in roots:
            roots.append(extra)
    base_temp_root = (Path(temp_base) / temp_dirname).resolve()
    if temp_scope:
        temp_root = (base_temp_root / temp_scope).resolve(strict=False)
    else:
        temp_root = base_temp_root
    if temp_root not in roots:
        roots.append(temp_root)
    return tuple(roots)


def default_allowed_roots(
    workspace_path: Optional[str] = None,
    workspace_paths: Optional[Iterable[str]] = None,
) -> list[Path]:
    """返回默认允许读写的根目录列表（doc/安全沙箱设计.md §3.1「三处根，不多不少」）。

    - 根 #3 产出落盘目录：``settings.sandbox_output_path``
    - 根 #1 Agent 工作区：``workspace_path``（``agent_configs.workspace_path``）
    - 根 #2 临时目录：``settings.sandbox_temp_path``（``%TEMP%/verbot/``，P1 补齐）
    - LA-13：``workspace_paths`` 中的附加文件夹（主文件夹之外的关联文件夹，均允许读写）

    说明：本函数【只返回路径】，不创建目录（安全策略：创建时机由实际写入方决定，
    且只允许创建 ``sandbox_temp_path`` 自身及其子目录，见 file_write）。
    已解析根按配置值缓存，避免检索类工具逐文件重复 resolve。
    """
    raw_extras: list[str] = []
    seen: set[str] = set()
    if workspace_path:
        seen.add(os.path.normcase(str(Path(workspace_path).expanduser().resolve(strict=False))))
    for raw in workspace_paths or ():
        if not isinstance(raw, str) or not raw.strip():
            continue
        resolved = str(Path(raw).expanduser().resolve(strict=False))
        key = os.path.normcase(resolved)
        if key in seen:
            continue
        seen.add(key)
        raw_extras.append(resolved)
    base_temp_root = (Path(tempfile.gettempdir()) / str(settings.sandbox_temp_dirname)).resolve()
    scoped_temp_root = current_task_temp_root(base_temp_root)
    try:
        temp_scope = scoped_temp_root.relative_to(base_temp_root).as_posix()
    except ValueError:
        temp_scope = ""
    if temp_scope == ".":
        temp_scope = ""
    return list(
        _cached_roots(
            str(settings.sandbox_output_dir),
            str(settings.sandbox_temp_dirname),
            tempfile.gettempdir(),
            str(workspace_path or ""),
            temp_scope,
            "\n".join(raw_extras),
        )
    )


def canonical_workspace_path(raw: Optional[str]) -> Optional[str]:
    """把工作区路径规范化为真实绝对路径（V2-A2）。

    - 空白 / 非字符串 / 非绝对路径 → ``None``；
    - 存在但不是目录 → ``None``（执行前 fail-closed）；
    - 返回 ``os.path.realpath``（symlink/junction 已解析，保留磁盘大小写）。

    该值只用于「执行上下文」；比较是否同一个工作区请用 :func:`workspace_compare_key`
    （Windows 下 ``normcase`` 大小写不敏感）。
    """
    if not isinstance(raw, str) or not raw.strip():
        return None
    text = raw.strip()
    if not os.path.isabs(text):
        return None
    try:
        canonical = os.path.realpath(text)
    except OSError:
        return None
    if not os.path.isdir(canonical):
        return None
    return canonical


def workspace_compare_key(raw: Optional[str]) -> Optional[str]:
    """工作区比较键：``realpath`` + ``normcase``（Windows 大小写不敏感）。"""
    canonical = canonical_workspace_path(raw)
    if canonical is None:
        return None
    return os.path.normcase(canonical)


def same_workspace(left: Optional[str], right: Optional[str]) -> bool:
    """两个工作区是否指向同一真实目录（不允许仅字符串相等）。"""
    left_key = workspace_compare_key(left)
    right_key = workspace_compare_key(right)
    return left_key is not None and left_key == right_key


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
    workspace_paths: Optional[Iterable[str]] = None,
    extra_roots: Optional[Iterable[Path]] = None,
    must_exist: bool = False,
) -> Path:
    """把用户/Agent 给定的路径解析为白名单内的绝对路径。

    Args:
        path: 待校验路径（可含相对段）。
        workspace_path: 该 Agent 的主工作区路径，作为额外白名单根。
        workspace_paths: LA-13 分组关联文件夹集合（多根白名单）。
        extra_roots: 额外的白名单根目录。
        must_exist: 为真时要求路径已存在。

    Returns:
        Path: 已解析、且在白名单内的绝对路径。

    Raises:
        PathNotAllowedError: 路径不在白名单内（含越界与路径穿越）。
    """
    roots = default_allowed_roots(workspace_path, workspace_paths=workspace_paths)
    if extra_roots:
        roots.extend(Path(r).expanduser().resolve(strict=False) for r in extra_roots)

    resolved = Path(path).expanduser().resolve(strict=False)
    # 根已解析（default_allowed_roots 缓存了 resolve 结果），只需要解析目标一次；
    # 不再调用 is_path_allowed（它会对每个根重复 resolve）。
    if not any(_is_within(resolved, root) for root in roots):
        logger.warning("拦截越界路径访问：%s", path)
        raise PathNotAllowedError(str(path))

    if must_exist and not resolved.exists():
        raise ApiError(ErrorCode.NOT_FOUND, "资源不存在", http_status=404)
    return resolved


# ---------------------------------------------------------------------------
# L1 维度 2：文件类型黑名单（D32 / 安全沙箱设计 §三 维度 2）
# ---------------------------------------------------------------------------


def assert_file_type_allowed(path: str | Path, *, mode: str = "read") -> None:
    """按扩展名做文件类型黑名单校验（大小写不敏感，Windows 下 ``.EXE`` 等价 ``.exe``）。

    Args:
        path: 目标文件路径。
        mode: ``"read"`` 或 ``"write"``，仅用于生成不同的提示语。

    Raises:
        FileTypeBlockedError: 扩展名命中 ``settings.file_type_blocklist_set``（40301 / 403）。
    """
    extension = Path(path).suffix.lower()
    if extension and extension in settings.file_type_blocklist_set:
        logger.warning("拦截黑名单文件类型：%s（mode=%s）", extension, mode)
        raise FileTypeBlockedError(extension, mode=mode)


# ---------------------------------------------------------------------------
# L1 维度 3：文件大小上限（D28：单文件 100MB，不按类型放宽）
# ---------------------------------------------------------------------------


def assert_file_size_allowed(path: str | Path, *, max_mb: Optional[int] = None) -> None:
    """在读取【之前】用 ``os.path.getsize()`` 校验单文件大小，超限即拒绝。

    必须先判大小再读内容：读一个 2GB 文件会直接把进程内存打爆（卡内已知陷阱第 8 条）。

    Args:
        path: 目标文件路径（应已存在）。
        max_mb: 覆盖默认上限（MB）；默认取 ``settings.file_read_max_mb``。

    Raises:
        ApiError: 超限，``PARAM_INVALID``(40001) + HTTP 413，message 说明具体上限。
    """
    limit_mb = settings.file_read_max_mb if max_mb is None else max_mb
    limit_bytes = limit_mb * 1024 * 1024
    try:
        size = os.path.getsize(path)
    except OSError as exc:
        logger.warning("无法获取文件大小：%s", exc)
        raise ApiError(ErrorCode.NOT_FOUND, "资源不存在", http_status=404) from exc
    if size > limit_bytes:
        raise ApiError(
            ErrorCode.PARAM_INVALID,
            f"文件大小超过上限 {limit_mb}MB",
            http_status=413,
        )


def sandbox_config_snapshot() -> dict:
    """导出沙箱相关配置快照（不含密钥），用于日志与自检。

    只增字段、不删既有字段（``tests/test_health.py`` 可能断言既有键）。
    """
    return {
        "sandbox_enabled": settings.sandbox_enabled,
        "sandbox_output_dir": str(settings.sandbox_output_path),
        "sandbox_temp_dir": str(settings.sandbox_temp_path),
        "blocked_tools": sorted(PHASE_BLOCKED_TOOLS),
        # L2 执行沙箱开关（P2 新增，只增不删）
        "exec_tools_open": sandbox_exec_enabled(),
        # L1 新增维度（只增不删）
        "file_type_blocklist": sorted(settings.file_type_blocklist_set),
        "file_read_max_mb": settings.file_read_max_mb,
        "file_read_max_chars": settings.file_read_max_chars,
        "tool_rate_limit_per_min": settings.tool_rate_limit_per_min,
        "web_scrape_allowed_domain_count": len(settings.web_scrape_allowed_domain_list),
        "web_scrape_allowed_ports": sorted(settings.web_scrape_allowed_port_set),
    }


__all__ = [
    "PHASE_BLOCKED_REASON",
    "PHASE_BLOCKED_TOOLS",
    "PathNotAllowedError",
    "ToolBlockedError",
    "assert_file_size_allowed",
    "assert_file_type_allowed",
    "canonical_workspace_path",
    "current_task_temp_root",
    "default_allowed_roots",
    "guard_tool_call",
    "guard_tools",
    "is_path_allowed",
    "is_tool_blocked",
    "normalize_agent_path",
    "resolve_safe_path",
    "same_workspace",
    "sandbox_config_snapshot",
    "sandbox_exec_enabled",
    "workspace_compare_key",
]