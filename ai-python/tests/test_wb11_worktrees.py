"""本文件用途
------------
WB-11 单测：``WorktreeManager`` 的创建/列出/清理/失败回滚/越界/symlink 拒绝，
以及「子 run 写入隔离、主工作区不变、不自动合并」的验收（V-1/V-2/V-5）。

依据
----
- ``doc/电子规划/ag/cards/WB-11-WORKTREE.md`` §3（V-1/V-2/V-5）；
- ``doc/电子规划/ag/design/AgentRun-与子智能体.md`` §7.2（生命周期）。

纪律
----
- 用 ``tmp_path`` 建真实临时 git 仓库（``git init/commit``），不触网、不写业务库；
- 仅本机 git 2.x；symlink 用例在无权限平台上 skip（不伪造通过）。
"""

from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path

import pytest

AI_PYTHON_DIR = Path(__file__).resolve().parents[1]
if str(AI_PYTHON_DIR) not in sys.path:
    sys.path.insert(0, str(AI_PYTHON_DIR))

from app.workspace.worktrees import (  # noqa: E402
    WorktreeBranchExistsError,
    WorktreeBranchProtectedError,
    WorktreeDirtyError,
    WorktreeExistsError,
    WorktreeGitError,
    WorktreeManager,
    WorktreeNotFoundError,
    WorktreePathError,
    WorktreeRootError,
    WorkspaceNotGitRepoError,
    default_worktree_root,
)


def _git(repo: Path, *args: str) -> subprocess.CompletedProcess[str]:
    env = os.environ.copy()
    env["GIT_TERMINAL_PROMPT"] = "0"
    return subprocess.run(
        ["git", "-C", str(repo), *args],
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        check=True,
        env=env,
    )


@pytest.fixture()
def repo(tmp_path: Path) -> Path:
    path = tmp_path / "repo"
    path.mkdir()
    _git(path, "init", "-b", "main")
    _git(path, "config", "user.email", "wb11@test.local")
    _git(path, "config", "user.name", "WB11 Test")
    _git(path, "config", "commit.gpgsign", "false")
    (path / "README.md").write_text("base\n", encoding="utf-8")
    _git(path, "add", "README.md")
    _git(path, "commit", "-m", "init")
    return path


def _manager(repo: Path, tmp_path: Path) -> WorktreeManager:
    return WorktreeManager(repo, root=tmp_path / "wt-root")


# ---------------------------------------------------------------------------
# V-1：创建/隔离/分支命名/主工作区不变/不自动合并
# ---------------------------------------------------------------------------


def test_create_isolates_writes_and_branch_name(repo: Path, tmp_path: Path) -> None:
    manager = _manager(repo, tmp_path)
    manager.check_ready("HEAD")

    info = manager.create(parent_task_id=101, child_task_id=202, run_id="run-abcdef123")

    assert info.branch == "agent/101-202-run-abcd"
    assert Path(info.path) == tmp_path / "wt-root" / "101" / "202"
    assert (Path(info.path) / "README.md").read_text(encoding="utf-8") == "base\n"

    # 子 run 写入只落在 worktree；主工作区文件与 HEAD 都不变（不 checkout/不 merge）。
    (Path(info.path) / "child.txt").write_text("child\n", encoding="utf-8")
    assert not (repo / "child.txt").exists()
    assert _git(repo, "rev-parse", "--abbrev-ref", "HEAD").stdout.strip() == "main"
    assert _git(repo, "status", "--porcelain").stdout.strip() == ""

    listed = manager.list()
    assert [(item.parent_task_id, item.child_task_id, item.branch) for item in listed] == [
        (101, 202, info.branch)
    ]
    assert manager.list(parent_task_id=999) == []

    diff = manager.diff(info.path, base_ref=info.base_ref)
    assert diff["available"] is True
    assert "child.txt" in diff["changed_files"]
    assert diff["files_changed"] >= 1
    assert diff["patch_sha256"] and len(diff["patch_sha256"]) == 64
    assert diff["auto_merged"] is False
    assert diff["worktree_path"] == info.path


def test_worktree_result_dict_exposes_reference(repo: Path, tmp_path: Path) -> None:
    info = _manager(repo, tmp_path).create(
        parent_task_id=11, child_task_id=22, run_id="run-12345678"
    )
    payload = info.to_dict()
    assert payload["path"] == info.path
    assert payload["branch"] == "agent/11-22-run-1234"
    assert payload["parent_task_id"] == 11
    assert payload["child_task_id"] == 22
    assert payload["auto_merged"] is False


# ---------------------------------------------------------------------------
# V-2：清理/失败回滚/越界/symlink/非 git 拒绝
# ---------------------------------------------------------------------------


def test_remove_dirty_requires_force_and_release_idempotent(
    repo: Path, tmp_path: Path
) -> None:
    manager = _manager(repo, tmp_path)
    info = manager.create(parent_task_id=1, child_task_id=2, run_id="run-cleanup1")
    (Path(info.path) / "draft.txt").write_text("uncommitted\n", encoding="utf-8")

    with pytest.raises(WorktreeDirtyError):
        manager.remove(info.path)
    assert Path(info.path).exists(), "未 force 不得删除有未提交改动的现场"

    cleanup = manager.remove(info.path, force=True, delete_branch=True)
    assert cleanup.removed is True
    assert cleanup.branch_deleted is True
    assert not Path(info.path).exists()
    assert _git(repo, "branch", "--list", info.branch).stdout.strip() == ""

    again = manager.remove(info.path, force=True, delete_branch=True)
    assert again.removed is False
    assert again.reason == "not_found", "清理应幂等：已不存在时返回 removed=False"


def test_remove_never_deletes_user_branch(repo: Path, tmp_path: Path) -> None:
    wt_path = tmp_path / "wt-root" / "9" / "9"
    wt_path.parent.mkdir(parents=True)
    _git(repo, "worktree", "add", "-b", "feature/user", str(wt_path), "HEAD")
    manager = _manager(repo, tmp_path)

    with pytest.raises(WorktreeBranchProtectedError):
        manager.remove(wt_path, force=True, delete_branch=True)
    assert wt_path.exists(), "拒绝删用户分支时 worktree 也不能被动"
    assert _git(repo, "branch", "--list", "feature/user").stdout.strip()

    cleanup = manager.remove(wt_path, force=True)
    assert cleanup.removed is True
    assert cleanup.branch_deleted is False
    assert _git(repo, "branch", "--list", "feature/user").stdout.strip(), (
        "delete_branch=False 时必须保留分支（不自动删用户分支）"
    )


def test_branch_exists_rejected_without_touching_branch(
    repo: Path, tmp_path: Path
) -> None:
    manager = _manager(repo, tmp_path)
    info = manager.create(parent_task_id=3, child_task_id=4, run_id="run-branch1")
    manager.remove(info.path, force=True)  # 保留分支
    assert _git(repo, "branch", "--list", info.branch).stdout.strip()

    with pytest.raises(WorktreeBranchExistsError):
        manager.create(parent_task_id=3, child_task_id=4, run_id="run-branch1")
    assert not manager.path_for(3, 4).exists()
    assert _git(repo, "branch", "--list", info.branch).stdout.strip(), (
        "分支冲突不得删除既有分支"
    )


def test_partial_creation_rolls_back(
    repo: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    manager = _manager(repo, tmp_path)

    def boom(path: Path) -> None:
        raise WorktreeGitError("simulated partial failure")

    monkeypatch.setattr(manager, "_verify_created", boom)

    with pytest.raises(WorktreeGitError):
        manager.create(parent_task_id=5, child_task_id=6, run_id="run-rollback")
    assert not manager.path_for(5, 6).exists(), "部分创建必须回滚目录"
    assert _git(repo, "branch", "--list", "agent/5-6-run-roll").stdout.strip() == ""
    assert manager.list() == []


def test_existing_path_not_overwritten(repo: Path, tmp_path: Path) -> None:
    manager = _manager(repo, tmp_path)
    target = tmp_path / "wt-root" / "7" / "8"
    target.mkdir(parents=True)
    sentinel = target / "sentinel.txt"
    sentinel.write_text("keep\n", encoding="utf-8")

    with pytest.raises(WorktreeExistsError):
        manager.create(parent_task_id=7, child_task_id=8, run_id="run-exists")
    assert sentinel.read_text(encoding="utf-8") == "keep\n"


def test_remove_outside_root_or_unregistered_rejected(repo: Path, tmp_path: Path) -> None:
    manager = _manager(repo, tmp_path)
    outside = tmp_path / "outside"
    outside.mkdir()
    with pytest.raises(WorktreePathError):
        manager.remove(outside, force=True)

    stray = tmp_path / "wt-root" / "1" / "2"
    stray.mkdir(parents=True)
    with pytest.raises(WorktreeNotFoundError):
        manager.remove(stray, force=True)
    assert stray.exists(), "未注册目录不得被清理"


def test_non_git_workspace_rejected(tmp_path: Path) -> None:
    plain = tmp_path / "plain"
    plain.mkdir()
    with pytest.raises(WorkspaceNotGitRepoError):
        WorktreeManager(plain, root=tmp_path / "wt").check_ready()


def test_git_repo_subdirectory_rejected(repo: Path, tmp_path: Path) -> None:
    sub = repo / "sub"
    sub.mkdir()
    with pytest.raises(WorkspaceNotGitRepoError):
        WorktreeManager(sub, root=tmp_path / "wt").check_ready()


def test_root_inside_workspace_rejected(repo: Path) -> None:
    with pytest.raises(WorktreeRootError):
        WorktreeManager(repo, root=repo / ".worktrees").check_ready()
    with pytest.raises(WorktreeRootError):
        WorktreeManager(repo, root=repo).check_ready()


def _make_dir_link(link: Path, target: Path) -> None:
    """创建目录链接：优先 symlink；Windows 无权限时回退 junction（mklink /J）。"""
    try:
        os.symlink(target, link, target_is_directory=True)
        return
    except (OSError, NotImplementedError):
        if os.name != "nt":
            raise
    subprocess.run(
        ["cmd", "/c", "mklink", "/J", str(link), str(target)],
        capture_output=True,
        text=True,
        # Windows cmd 输出可能是 GBK；强制 UTF-8 解码会抛 UnicodeDecodeError（0xb4）
        encoding="utf-8",
        errors="replace",
        check=True,
    )


def test_root_symlink_rejected(repo: Path, tmp_path: Path) -> None:
    link = tmp_path / "linked-root"
    try:
        _make_dir_link(link, repo)
    except (OSError, NotImplementedError, subprocess.CalledProcessError) as exc:
        pytest.skip(f"平台不支持 symlink/junction：{type(exc).__name__}")

    with pytest.raises(WorktreeRootError):
        WorktreeManager(repo, root=link / "wt").check_ready()


def test_invalid_ids_and_base_ref(repo: Path, tmp_path: Path) -> None:
    manager = _manager(repo, tmp_path)
    for parent, child in ((0, 1), (1, 0), (-1, 2), (True, 2)):
        with pytest.raises(WorktreePathError):
            manager.create(parent_task_id=parent, child_task_id=child, run_id="run-x")
    with pytest.raises(WorktreePathError):
        manager.create(parent_task_id=1, child_task_id=2, run_id="")
    with pytest.raises(WorktreePathError):
        manager.create(
            parent_task_id=1, child_task_id=2, run_id="run-x", base_ref="--upload-pack=evil"
        )
    with pytest.raises(WorktreeGitError):
        manager.create(
            parent_task_id=1, child_task_id=2, run_id="run-x", base_ref="does-not-exist"
        )


# ---------------------------------------------------------------------------
# 默认根：不在工作区内
# ---------------------------------------------------------------------------


def test_default_worktree_root_is_absolute_and_outside(repo: Path) -> None:
    root = default_worktree_root()
    assert root.is_absolute()
    assert not str(root.resolve(strict=False)).lower().startswith(
        str(repo.resolve()).lower() + os.sep
    )