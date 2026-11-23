"""本文件用途
------------
WB-11 写类子 run 的 Git worktree 隔离（D6）：在父工作区**之外**为每个写子 run 创建
独立 worktree + branch（``agent/<parent_task>-<child_task>-<run8>``），并提供列出、
diff 引用与显式清理。只使用 ``subprocess`` 调系统 git，不新增第三方依赖。

依据
----
- ``doc/电子规划/ag/design/AgentRun-与子智能体.md`` §7.1-7.5（工作区策略 / 生命周期 /
  unique-writer / 只读共享 / 合并评审清理）、D6 已签；
- ``doc/电子规划/ag/cards/WB-11-WORKTREE.md`` §1（目标）与 §3（V-1/V-2/V-5）。

边界（明确不做）
----------------
- **不自动 merge / push / checkout / reset / clean**；子 run 终态后 worktree 保留供评审；
- **不删除用户分支**：默认只删本模块创建的 ``agent/*`` 分支，且必须显式
  ``delete_branch=True``；非 ``agent/`` 前缀分支一律拒绝删除（worktree 也不动）；
- worktree 根不得位于工作区内；工作区必须是 git 仓库根（子目录/非 git 一律拒绝）；
- 所有路径先解析再判定；根路径或 worktree 路径链上存在符号链接/junction 一律拒绝；
- 失败保留现场；只有「本次调用部分创建」的 worktree/branch 会在失败时回滚。

生命周期
--------
``create`` → （子 run 在 worktree 内读写）→ ``diff`` 引用 → 保留；
显式 ``remove(delete_branch=True)`` 才清理。创建失败/校验失败不会留下半套目录或分支。
"""

from __future__ import annotations

import hashlib
import logging
import os
import re
import shutil
import subprocess
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Optional, Sequence

logger = logging.getLogger(__name__)

#: 本模块创建的分支前缀；清理分支只允许这个前缀（不删用户分支）。
BRANCH_PREFIX = "agent/"

#: worktree 列表/diff 输出的上限（避免把超大仓库的内容带进结果/内存）。
MAX_CHANGED_FILES_IN_DIFF = 50
MAX_PATCH_BYTES_FOR_HASH = 16 * 1024 * 1024

_RUN_ID_SAFE_RE = re.compile(r"[^0-9A-Za-z._-]")
_ID_RE = re.compile(r"^[1-9][0-9]{0,18}$")
_BASE_REF_FORBIDDEN = set(" \t\r\n\x00~^:?*[\\")


# ---------------------------------------------------------------------------
# 异常（reason_code 用于 delegate 拒绝/结果 error.code）
# ---------------------------------------------------------------------------


class WorktreeError(Exception):
    """worktree 操作的统一异常；``reason_code`` 是稳定枚举（不拼用户输入）。"""

    reason_code = "worktree_error"

    def __init__(self, message: str) -> None:
        super().__init__(message)
        self.message = message


class WorkspaceNotGitRepoError(WorktreeError):
    """工作区不是 git 仓库根（或 git 不可用）。"""

    reason_code = "workspace_not_git"


class WorktreeRootError(WorktreeError):
    """worktree 根非法：在工作区内、与工作区重叠、含符号链接或不可创建。"""

    reason_code = "worktree_root_invalid"


class WorktreePathError(WorktreeError):
    """worktree 路径/参数非法（id、base_ref、路径越界/链接）。"""

    reason_code = "worktree_path_invalid"


class WorktreeExistsError(WorktreeError):
    """目标 worktree 目录已存在（不覆盖现场）。"""

    reason_code = "worktree_exists"


class WorktreeBranchExistsError(WorktreeError):
    """目标分支已存在（不删除、不复用用户分支）。"""

    reason_code = "branch_exists"


class WorktreeGitError(WorktreeError):
    """git 命令失败（失败保留现场，只在部分创建时回滚本次产物）。"""

    reason_code = "worktree_git_failed"

    def __init__(self, message: str, *, stderr: str = "") -> None:
        super().__init__(message)
        self.stderr = stderr


class WorktreeNotFoundError(WorktreeError):
    """路径不是本模块管理的 worktree（拒绝操作未注册目录）。"""

    reason_code = "worktree_not_found"


class WorktreeDirtyError(WorktreeError):
    """worktree 有未提交改动，未显式 force 时拒绝删除（保留现场）。"""

    reason_code = "worktree_dirty"


class WorktreeBranchProtectedError(WorktreeError):
    """尝试删除非 ``agent/`` 前缀分支（用户分支），拒绝。"""

    reason_code = "branch_protected"


# ---------------------------------------------------------------------------
# 数据模型
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class WorktreeInfo:
    """一个 worktree 的引用视图（不落库；结果里只放引用/路径）。"""

    path: str
    branch: str
    base_ref: str
    parent_task_id: int
    child_task_id: int
    run_id: str
    root: str
    head: str = ""

    def to_dict(self) -> dict[str, Any]:
        return {
            "path": self.path,
            "branch": self.branch,
            "base_ref": self.base_ref,
            "parent_task_id": self.parent_task_id,
            "child_task_id": self.child_task_id,
            "run_id": self.run_id,
            "root": self.root,
            "head": self.head,
            # D6：合并/清理必须显式，本模块从不自动合并。
            "auto_merged": False,
        }


@dataclass(frozen=True)
class WorktreeCleanup:
    """一次显式清理的结果（``removed=False`` 表示幂等/未找到）。"""

    path: str
    branch: str = ""
    removed: bool = False
    branch_deleted: bool = False
    reason: str = ""

    def to_dict(self) -> dict[str, Any]:
        return {
            "path": self.path,
            "branch": self.branch,
            "removed": self.removed,
            "branch_deleted": self.branch_deleted,
            "reason": self.reason,
        }


# ---------------------------------------------------------------------------
# 路径工具（不跟随链接）
# ---------------------------------------------------------------------------


def _normcase(value: str | Path) -> str:
    return os.path.normcase(str(value))


def _is_within(child: str | Path, root: str | Path) -> bool:
    """按规范化后的公共前缀判断包含关系；跨盘返回 False。"""
    try:
        return os.path.commonpath([_normcase(child), _normcase(root)]) == _normcase(root)
    except ValueError:
        return False


def _is_link(path: Path) -> bool:
    try:
        if path.is_symlink():
            return True
        is_junction = getattr(path, "is_junction", None)
        return bool(is_junction is not None and is_junction())
    except OSError:
        return True  # 无法判定 → 按链接处理（fail-closed）


def _lexical(path: Path) -> Path:
    """不做链接展开的规范化绝对路径。"""
    return Path(os.path.abspath(os.path.normpath(str(path))))


def _resolved(path: Path) -> Path:
    try:
        return path.resolve(strict=False)
    except OSError as exc:
        raise WorktreePathError(f"路径无法解析：{path}") from exc


def _assert_no_link_chain(path: Path, *, what: str) -> None:
    """lexical 与 resolve 结果不一致即视为路径链上存在链接（fail-closed）。"""
    if _normcase(_lexical(path)) != _normcase(_resolved(path)):
        raise WorktreePathError(f"{what} 含符号链接/junction 或非规范路径：{path}")


def default_worktree_root() -> Path:
    """默认 worktree 根：``%LOCALAPPDATA%/Verbot/worktrees``（非 Windows 用用户目录）。

    允许 ``VERBOT_WORKTREE_ROOT`` 环境变量覆盖（运维/测试用）；默认值**不在**任何
    工作区内。调用方仍必须用 :class:`WorktreeManager` 校验与工作区不相交。
    """
    override = os.environ.get("VERBOT_WORKTREE_ROOT", "").strip()
    if override:
        return Path(override).expanduser()
    local_appdata = os.environ.get("LOCALAPPDATA", "").strip()
    if os.name == "nt" and local_appdata:
        return Path(local_appdata) / "Verbot" / "worktrees"
    xdg_state = os.environ.get("XDG_STATE_HOME", "").strip()
    if xdg_state:
        return Path(xdg_state) / "verbot" / "worktrees"
    return Path.home() / ".verbot" / "worktrees"


def branch_name(parent_task_id: int, child_task_id: int, run_id: str) -> str:
    """稳定分支名：``agent/<parent>-<child>-<run8>``（run8 = run_id 前 8 个安全字符）。"""
    parent = _as_task_id(parent_task_id, "parent_task_id")
    child = _as_task_id(child_task_id, "child_task_id")
    run8 = _RUN_ID_SAFE_RE.sub("", str(run_id or ""))[:8]
    if not run8:
        raise WorktreePathError("run_id 为空，无法生成稳定的 worktree 分支名")
    return f"{BRANCH_PREFIX}{parent}-{child}-{run8}"


def _as_task_id(value: Any, name: str) -> int:
    if isinstance(value, bool):
        raise WorktreePathError(f"{name} 必须是正整数")
    if isinstance(value, int):
        parsed = value
    elif isinstance(value, str) and _ID_RE.match(value.strip()):
        parsed = int(value.strip())
    else:
        raise WorktreePathError(f"{name} 必须是正整数")
    if parsed <= 0:
        raise WorktreePathError(f"{name} 必须是正整数")
    return parsed


def _validate_base_ref(base_ref: Optional[str]) -> Optional[str]:
    """base_ref 只接受单个 revision 字符串（拒绝空串与 git 选项注入形态）。"""
    if base_ref is None:
        return None
    if not isinstance(base_ref, str):
        raise WorktreePathError("base_ref 必须是字符串")
    ref = base_ref.strip()
    if not ref:
        raise WorktreePathError("base_ref 不能为空")
    if len(ref) > 200:
        raise WorktreePathError("base_ref 不能超过 200 字符")
    if ref.startswith("-") or ".." in ref or any(ch in _BASE_REF_FORBIDDEN for ch in ref):
        raise WorktreePathError(f"base_ref 非法：{ref}")
    return ref


# ---------------------------------------------------------------------------
# WorktreeManager
# ---------------------------------------------------------------------------


class WorktreeManager:
    """基于 ``git worktree`` 的隔离目录管理（进程内、无持久化元数据）。

    Args:
        workspace_path: 父工作区（必须是 git 仓库根）。
        root: worktree 根；``None`` → :func:`default_worktree_root`。
            根必须与工作区**不相交**（根不在工作区内、工作区也不在根内）。
        git_executable: git 可执行文件（测试/运维覆盖用）。
        timeout: 单条 git 命令超时秒数（worktree add 可能复制较多文件）。
    """

    def __init__(
        self,
        workspace_path: str | Path,
        *,
        root: str | Path | None = None,
        git_executable: str = "git",
        timeout: float = 120.0,
    ) -> None:
        raw_workspace = str(workspace_path or "").strip()
        if not raw_workspace:
            raise WorktreePathError("workspace_path 不能为空")
        workspace = Path(raw_workspace).expanduser()
        if not workspace.exists() or not workspace.is_dir():
            raise WorkspaceNotGitRepoError(f"工作区不存在或不是目录：{workspace}")
        self.workspace = workspace.resolve(strict=True)
        root_path = Path(root).expanduser() if root is not None else default_worktree_root()
        if not root_path.is_absolute():
            # 相对根固定到调用时的工作目录，避免后续 cwd 变化导致路径含义漂移。
            root_path = Path.cwd() / root_path
        self.root = root_path
        self._git = str(git_executable or "git")
        self._timeout = max(1.0, float(timeout))
        self._toplevel_checked = False

    # -- 公开 API ----------------------------------------------------------

    def check_ready(self, base_ref: Optional[str] = None) -> "WorktreeManager":
        """预检（不创建目录）：工作区是 git 仓库根 + 根路径安全 + base_ref 可解析。"""
        self._ensure_git_repo()
        self._validate_root(create=False)
        if base_ref is not None:
            self._resolve_base_ref(_validate_base_ref(base_ref))
        return self

    def path_for(self, parent_task_id: int, child_task_id: int) -> Path:
        """``<root>/<parent_task_id>/<child_task_id>``（纯计算，不落盘）。"""
        parent = _as_task_id(parent_task_id, "parent_task_id")
        child = _as_task_id(child_task_id, "child_task_id")
        return self.root / str(parent) / str(child)

    def create(
        self,
        *,
        parent_task_id: int,
        child_task_id: int,
        run_id: str,
        base_ref: Optional[str] = None,
    ) -> WorktreeInfo:
        """创建独立 worktree + branch；失败/部分创建时回滚本次产物。

        不覆盖既有目录、不复用既有分支；不自动 merge/push。
        """
        branch = branch_name(parent_task_id, child_task_id, run_id)
        base = _validate_base_ref(base_ref)
        self._ensure_git_repo()
        self._validate_root(create=True)

        path = self.path_for(parent_task_id, child_task_id)
        _assert_no_link_chain(path.parent, what="worktree 父目录")
        if path.exists() or path.is_symlink():
            raise WorktreeExistsError(f"worktree 目录已存在，拒绝覆盖：{path}")
        if self._branch_exists(branch):
            raise WorktreeBranchExistsError(f"分支已存在，拒绝复用/覆盖：{branch}")
        resolved_base = self._resolve_base_ref(base) if base else "HEAD"

        path.parent.mkdir(parents=True, exist_ok=True)
        # 目录刚创建，再确认一次没有链接（防并发替换）。
        _assert_no_link_chain(path.parent, what="worktree 父目录")

        branch_created = False
        try:
            self._run_git(
                "-C",
                str(self.workspace),
                "worktree",
                "add",
                "-b",
                branch,
                str(path),
                resolved_base,
            )
            branch_created = True
            self._verify_created(path)
        except Exception as exc:  # noqa: BLE001 - 统一回滚本次部分创建后重抛
            self._rollback(path, branch, branch_created=branch_created)
            if isinstance(exc, WorktreeError):
                raise
            if isinstance(exc, subprocess.SubprocessError):
                raise WorktreeGitError("git worktree add 执行失败", stderr=str(exc)) from exc
            raise

        head = self._head(path)
        info = WorktreeInfo(
            path=str(path),
            branch=branch,
            base_ref=base or "HEAD",
            parent_task_id=_as_task_id(parent_task_id, "parent_task_id"),
            child_task_id=_as_task_id(child_task_id, "child_task_id"),
            run_id=str(run_id),
            root=str(self.root),
            head=head,
        )
        logger.info(
            "worktree 已创建：parent=%s child=%s branch=%s head=%s",
            info.parent_task_id, info.child_task_id, info.branch, info.head,
        )
        return info

    def list(self, parent_task_id: Optional[int] = None) -> list[WorktreeInfo]:
        """列出本根下已注册的 worktree（``git worktree list --porcelain``）。"""
        self._ensure_git_repo()
        root_resolved = _resolved(self.root)
        parent_filter = (
            _as_task_id(parent_task_id, "parent_task_id") if parent_task_id is not None else None
        )
        output = self._run_git(
            "-C", str(self.workspace), "worktree", "list", "--porcelain"
        ).stdout
        infos: list[WorktreeInfo] = []
        for block in self._parse_porcelain(output):
            path_text = block.get("worktree")
            if not path_text:
                continue
            path = Path(path_text)
            resolved = _resolved(path)
            if not _is_within(resolved, root_resolved):
                continue
            ids = self._ids_from_path(resolved)
            if ids is None:
                continue
            parent_id, child_id = ids
            if parent_filter is not None and parent_id != parent_filter:
                continue
            branch_ref = block.get("branch") or ""
            branch = branch_ref[len("refs/heads/"):] if branch_ref.startswith("refs/heads/") else ""
            infos.append(
                WorktreeInfo(
                    path=str(path),
                    branch=branch,
                    base_ref="",
                    parent_task_id=parent_id,
                    child_task_id=child_id,
                    run_id=branch.rsplit("-", 1)[-1] if branch else "",
                    root=str(self.root),
                    head=block.get("HEAD") or "",
                )
            )
        infos.sort(key=lambda item: item.path)
        return infos

    def diff(
        self,
        path: str | Path,
        *,
        base_ref: Optional[str] = None,
        max_files: int = MAX_CHANGED_FILES_IN_DIFF,
    ) -> dict[str, Any]:
        """生成子 run 的 diff 引用（文件清单/行数/补丁哈希），不返回补丁正文。

        以 ``base_ref``（默认 ``HEAD``）为基线比较**工作区**（含未提交改动）；
        untracked 文件单独列出（``git diff`` 不含它们）。
        """
        target = Path(path)
        base = _validate_base_ref(base_ref) or "HEAD"
        try:
            target = _resolved(target)
            if not target.is_dir():
                raise WorktreePathError(f"worktree 不存在：{target}")
            status = self._run_git(
                "-C", str(target), "status", "--porcelain=v1"
            ).stdout.splitlines()
            numstat = self._run_git(
                "-C", str(target), "diff", "--numstat", base
            ).stdout.splitlines()
            head = self._head(target)
            patch_proc = self._run_git("-C", str(target), "diff", base, check=False)
            if patch_proc.returncode != 0:
                raise WorktreeGitError("git diff 失败", stderr=(patch_proc.stderr or "")[:800])
            patch = patch_proc.stdout
        except WorktreeError as exc:
            logger.warning("worktree diff 失败：path=%s reason=%s", path, exc.reason_code)
            return {
                "available": False,
                "reason": exc.reason_code,
                "worktree_path": str(path),
            }
        except subprocess.SubprocessError as exc:
            logger.warning("worktree diff 失败：path=%s error=%s", path, type(exc).__name__)
            return {"available": False, "reason": "diff_failed", "worktree_path": str(path)}

        changed: set[str] = set()
        insertions = 0
        deletions = 0
        for line in numstat:
            parts = line.split("\t")
            if len(parts) < 3:
                continue
            changed.add(parts[2])
            if parts[0].isdigit():
                insertions += int(parts[0])
            if parts[1].isdigit():
                deletions += int(parts[1])
        untracked: list[str] = []
        for line in status:
            if len(line) < 4:
                continue
            code, file_path = line[:2], line[3:]
            if "->" in file_path:  # rename: "old -> new"
                file_path = file_path.split("->", 1)[1].strip()
            file_path = file_path.strip().strip('"')
            if code == "??":
                untracked.append(file_path)
            changed.add(file_path)
        patch_bytes = patch.encode("utf-8", errors="replace")
        patch_sha256: Optional[str] = None
        if len(patch_bytes) <= MAX_PATCH_BYTES_FOR_HASH:
            patch_sha256 = hashlib.sha256(patch_bytes).hexdigest()
        ordered = sorted(item for item in changed if item)
        return {
            "available": True,
            "base_ref": base,
            "head": head,
            "files_changed": len(ordered),
            "insertions": insertions,
            "deletions": deletions,
            "changed_files": ordered[: max(1, int(max_files))],
            "changed_files_truncated": len(ordered) > max(1, int(max_files)),
            "untracked": sorted(untracked)[: max(1, int(max_files))],
            "patch_sha256": patch_sha256,
            "patch_too_large": patch_sha256 is None,
            "worktree_path": str(target),
            "auto_merged": False,
        }

    def remove(
        self,
        path: str | Path,
        *,
        force: bool = False,
        delete_branch: bool = False,
    ) -> WorktreeCleanup:
        """显式删除一个**本根下已注册**的 worktree（幂等）。

        - 未注册且目录不存在 → ``removed=False``（幂等，不报错）；
        - 目录存在但未注册 → 拒绝（不删未知目录）；
        - 有未提交改动且 ``force=False`` → :class:`WorktreeDirtyError`（保留现场）；
        - ``delete_branch=True`` 只允许删 ``agent/`` 前缀分支（本次创建的），否则先拒绝。
        """
        target = Path(path)
        root_resolved = _resolved(self.root)
        target_resolved = _resolved(target)
        if not _is_within(target_resolved, root_resolved):
            raise WorktreePathError(f"worktree 路径不在根内，拒绝清理：{target}")
        _assert_no_link_chain(target_resolved, what="worktree 路径")
        entry = next(
            (item for item in self.list() if _normcase(_resolved(Path(item.path))) == _normcase(target_resolved)),
            None,
        )
        if entry is None:
            if target_resolved.exists():
                raise WorktreeNotFoundError(f"目录存在但不是已注册 worktree，拒绝清理：{target}")
            return WorktreeCleanup(path=str(target), removed=False, reason="not_found")

        branch = entry.branch
        if delete_branch and branch and not branch.startswith(BRANCH_PREFIX):
            raise WorktreeBranchProtectedError(
                f"拒绝删除非 {BRANCH_PREFIX} 前缀分支：{branch}"
            )
        if not force:
            status = self._run_git(
                "-C", str(target_resolved), "status", "--porcelain=v1", check=False
            ).stdout.strip()
            if status:
                raise WorktreeDirtyError(f"worktree 有未提交改动，保留现场：{target}")

        args = ["-C", str(self.workspace), "worktree", "remove"]
        if force:
            args.append("--force")
        args.append(str(target_resolved))
        self._run_git(*args)

        branch_deleted = False
        if delete_branch and branch.startswith(BRANCH_PREFIX):
            proc = self._run_git(
                "-C", str(self.workspace), "branch", "-D", branch, check=False
            )
            branch_deleted = proc.returncode == 0
            if not branch_deleted:
                logger.warning("worktree 已删除但分支删除失败：branch=%s", branch)
        logger.info(
            "worktree 已清理：path=%s branch=%s delete_branch=%s",
            target_resolved, branch, delete_branch,
        )
        return WorktreeCleanup(
            path=str(target_resolved),
            branch=branch,
            removed=True,
            branch_deleted=branch_deleted,
        )

    # -- git/路径内部实现 --------------------------------------------------

    def _run_git(
        self,
        *args: str,
        check: bool = True,
    ) -> subprocess.CompletedProcess[str]:
        env = os.environ.copy()
        env["GIT_TERMINAL_PROMPT"] = "0"
        command = [
            self._git,
            "--no-pager",
            "-c",
            "color.ui=false",
            "-c",
            "core.quotepath=false",
            *args,
        ]
        try:
            proc = subprocess.run(  # noqa: S603 - 固定 git 可执行文件 + 列表参数，无 shell
                command,
                capture_output=True,
                text=True,
                encoding="utf-8",
                errors="replace",
                timeout=self._timeout,
                env=env,
                check=False,
            )
        except (OSError, subprocess.SubprocessError) as exc:
            raise WorktreeGitError("git 命令无法执行", stderr=str(exc)) from exc
        if check and proc.returncode != 0:
            stderr = (proc.stderr or "").strip()[:800]
            raise WorktreeGitError(
                f"git 命令失败（returncode={proc.returncode}）", stderr=stderr
            )
        return proc

    def _ensure_git_repo(self) -> None:
        if self._toplevel_checked:
            return
        proc = self._run_git(
            "-C", str(self.workspace), "rev-parse", "--show-toplevel", check=False
        )
        top = (proc.stdout or "").strip()
        if proc.returncode != 0 or not top:
            raise WorkspaceNotGitRepoError(
                "工作区不是 git 仓库（或 git 不可用），拒绝 worktree 隔离"
            )
        try:
            top_path = Path(top).resolve(strict=True)
        except OSError as exc:
            raise WorkspaceNotGitRepoError("无法解析 git 仓库根") from exc
        if _normcase(top_path) != _normcase(self.workspace):
            raise WorkspaceNotGitRepoError(
                "工作区必须是 git 仓库根（不能是仓库子目录），拒绝 worktree 隔离"
            )
        self._toplevel_checked = True

    def _validate_root(self, *, create: bool) -> Path:
        raw = str(self.root)
        if not raw.strip():
            raise WorktreeRootError("worktree 根不能为空")
        lexical = _lexical(self.root)
        resolved = _resolved(self.root)
        if _normcase(lexical) != _normcase(resolved):
            raise WorktreeRootError("worktree 根路径含符号链接/junction，拒绝使用")
        workspace = self.workspace
        if _normcase(resolved) == _normcase(workspace):
            raise WorktreeRootError("worktree 根不能等于工作区")
        if _is_within(resolved, workspace):
            raise WorktreeRootError("worktree 根不得位于工作区内")
        if _is_within(workspace, resolved):
            raise WorktreeRootError("worktree 根不能包含工作区")
        if resolved.exists():
            if not resolved.is_dir():
                raise WorktreeRootError(f"worktree 根不是目录：{resolved}")
            if _is_link(resolved):
                raise WorktreeRootError("worktree 根是符号链接/junction，拒绝使用")
        elif create:
            try:
                resolved.mkdir(parents=True, exist_ok=True)
            except OSError as exc:
                raise WorktreeRootError(f"worktree 根无法创建：{resolved}") from exc
            if _is_link(resolved):
                raise WorktreeRootError("worktree 根是符号链接/junction，拒绝使用")
        return resolved

    def _resolve_base_ref(self, base_ref: Optional[str]) -> str:
        ref = _validate_base_ref(base_ref) or "HEAD"
        proc = self._run_git(
            "-C", str(self.workspace), "rev-parse", "--verify", "--quiet", f"{ref}^{{commit}}",
            check=False,
        )
        if proc.returncode != 0 or not (proc.stdout or "").strip():
            raise WorktreeGitError(f"base_ref 不是可解析的 commit：{ref}")
        return ref

    def _branch_exists(self, branch: str) -> bool:
        proc = self._run_git(
            "-C", str(self.workspace), "show-ref", "--verify", "--quiet",
            f"refs/heads/{branch}", check=False,
        )
        return proc.returncode == 0

    def _verify_created(self, path: Path) -> None:
        """校验 git 真的创建了一个可用 worktree（测试可 monkeypatch 以模拟部分创建）。"""
        if not path.is_dir() or not (path / ".git").exists():
            raise WorktreeGitError("git worktree add 后目录/元数据缺失")
        proc = self._run_git("-C", str(path), "rev-parse", "--show-toplevel", check=False)
        top = (proc.stdout or "").strip()
        if proc.returncode != 0 or not top:
            raise WorktreeGitError("git worktree add 后无法解析 worktree 根")
        if _normcase(_resolved(Path(top))) != _normcase(_resolved(path)):
            raise WorktreeGitError("git worktree add 创建的目录与目标路径不一致")

    def _rollback(self, path: Path, branch: str, *, branch_created: bool) -> None:
        """只回滚本次调用创建的部分产物；失败保留现场并记录日志。"""
        try:
            registered = any(
                _normcase(_resolved(Path(item.path))) == _normcase(_resolved(path))
                for item in self.list()
            )
            if registered:
                self._run_git(
                    "-C", str(self.workspace), "worktree", "remove", "--force", str(path),
                    check=False,
                )
            if path.exists() and _is_within(_resolved(path), _resolved(self.root)):
                shutil.rmtree(path, ignore_errors=True)
            if branch_created and self._branch_exists(branch):
                self._run_git(
                    "-C", str(self.workspace), "branch", "-D", branch, check=False
                )
        except Exception as exc:  # noqa: BLE001 - 回滚失败不掩盖原始异常，但保留现场
            logger.warning(
                "worktree 部分创建回滚失败（保留现场）：path=%s branch=%s error=%s",
                path, branch, type(exc).__name__,
            )

    def _head(self, path: Path) -> str:
        proc = self._run_git("-C", str(path), "rev-parse", "HEAD", check=False)
        return (proc.stdout or "").strip()

    def _ids_from_path(self, path: Path) -> Optional[tuple[int, int]]:
        try:
            rel = path.resolve(strict=False).relative_to(_resolved(self.root))
        except (ValueError, OSError):
            return None
        parts = rel.parts
        if len(parts) < 2:
            return None
        try:
            parent = int(parts[-2])
            child = int(parts[-1])
        except (TypeError, ValueError):
            return None
        if parent <= 0 or child <= 0:
            return None
        return parent, child

    @staticmethod
    def _parse_porcelain(output: str) -> list[dict[str, str]]:
        blocks: list[dict[str, str]] = []
        current: dict[str, str] = {}
        for line in (output or "").splitlines():
            if not line.strip():
                if current:
                    blocks.append(current)
                    current = {}
                continue
            key, _, value = line.partition(" ")
            current[key] = value
        if current:
            blocks.append(current)
        return blocks


__all__ = [
    "BRANCH_PREFIX",
    "MAX_CHANGED_FILES_IN_DIFF",
    "WorktreeBranchExistsError",
    "WorktreeBranchProtectedError",
    "WorktreeCleanup",
    "WorktreeDirtyError",
    "WorktreeError",
    "WorktreeExistsError",
    "WorktreeGitError",
    "WorktreeInfo",
    "WorktreeManager",
    "WorktreeNotFoundError",
    "WorktreePathError",
    "WorktreeRootError",
    "WorkspaceNotGitRepoError",
    "branch_name",
    "default_worktree_root",
]