"""本文件用途
------------
WB-11 单测：``UniqueWriter`` 写作用域（重叠拒绝 / 只读不占 / release 幂等 / 形态校验）。

依据
----
- ``doc/电子规划/ag/cards/WB-11-WORKTREE.md`` §3 V-3；
- ``doc/电子规划/ag/design/AgentRun-与子智能体.md`` §7.3/§7.4。

纪律
----
纯进程内单测，不触网/不写盘；每用例用独立 ``UniqueWriter``（或 conftest 清空单例）。
"""

from __future__ import annotations

import sys
from pathlib import Path

import pytest

AI_PYTHON_DIR = Path(__file__).resolve().parents[1]
if str(AI_PYTHON_DIR) not in sys.path:
    sys.path.insert(0, str(AI_PYTHON_DIR))

from app.workspace.write_scope import (  # noqa: E402
    ScopeConflictError,
    ScopeValidationError,
    UniqueWriter,
    WriteScope,
    get_unique_writer,
)


def _files(*paths: str) -> dict[str, object]:
    return {"mode": "files", "paths": list(paths)}


# ---------------------------------------------------------------------------
# 重叠矩阵
# ---------------------------------------------------------------------------


def test_same_file_conflicts() -> None:
    writer = UniqueWriter()
    writer.acquire(run_key="run-a", task_id=1, scope=_files("src/a.py"))
    with pytest.raises(ScopeConflictError) as excinfo:
        writer.acquire(run_key="run-b", task_id=2, scope=_files("src/a.py"))
    assert excinfo.value.reason_code == "workspace_conflict"
    assert excinfo.value.conflicts[0]["run_key"] == "run-a"
    assert "src/a.py" in str(excinfo.value.conflicts[0]["overlap"])


def test_directory_prefix_conflicts_with_child_file() -> None:
    writer = UniqueWriter()
    writer.acquire(run_key="run-a", task_id=1, scope=_files("src/"))
    with pytest.raises(ScopeConflictError):
        writer.acquire(run_key="run-b", task_id=2, scope=_files("src/nested/a.py"))


def test_glob_conflicts_with_matching_file() -> None:
    writer = UniqueWriter()
    writer.acquire(run_key="run-a", task_id=1, scope=_files("tests/**/*.py"))
    with pytest.raises(ScopeConflictError):
        writer.acquire(run_key="run-b", task_id=2, scope=_files("tests/unit/test_x.py"))


def test_workspace_scope_conflicts_with_everything() -> None:
    writer = UniqueWriter()
    writer.acquire(run_key="run-a", task_id=1, scope={"mode": "workspace"})
    with pytest.raises(ScopeConflictError):
        writer.acquire(run_key="run-b", task_id=2, scope=_files("docs/x.md"))


def test_disjoint_paths_allowed() -> None:
    writer = UniqueWriter()
    a = writer.acquire(run_key="run-a", task_id=1, scope=_files("src/"))
    b = writer.acquire(run_key="run-b", task_id=2, scope=_files("docs/x.md"))
    assert a.acquired is True and b.acquired is True
    assert {item["run_key"] for item in writer.active()} == {"run-a", "run-b"}


def test_peek_reports_conflict_without_registering() -> None:
    writer = UniqueWriter()
    writer.acquire(run_key="run-a", task_id=1, scope=_files("src/"))
    conflicts = writer.peek(_files("src/a.py"))
    assert conflicts and conflicts[0]["run_key"] == "run-a"
    # run-a 自己不冲突
    assert writer.peek(_files("src/a.py"), run_key="run-a") == []
    assert len(writer.active()) == 1


# ---------------------------------------------------------------------------
# 只读 / 幂等 / 同 run 重复登记
# ---------------------------------------------------------------------------


def test_readonly_does_not_occupy_scope() -> None:
    writer = UniqueWriter()
    lease = writer.acquire(run_key="readonly-run", task_id=1, scope=_files("src/"), readonly=True)
    assert lease.acquired is False
    assert writer.active() == []
    # 只读不阻塞写者
    write_lease = writer.acquire(run_key="write-run", task_id=2, scope=_files("src/"))
    assert write_lease.acquired is True


def test_release_is_idempotent() -> None:
    writer = UniqueWriter()
    lease = writer.acquire(run_key="run-a", task_id=1, scope=_files("src/"))
    assert lease.release() is True
    assert lease.release() is False
    assert writer.release("run-a") is False
    assert writer.active() == []


def test_same_run_same_scope_is_idempotent() -> None:
    writer = UniqueWriter()
    first = writer.acquire(run_key="run-a", task_id=1, scope=_files("src/"))
    second = writer.acquire(run_key="run-a", task_id=1, scope=_files("src/"))
    assert first.acquired is True and second.acquired is True
    assert len(writer.active()) == 1


def test_same_run_different_scope_conflicts() -> None:
    writer = UniqueWriter()
    writer.acquire(run_key="run-a", task_id=1, scope=_files("src/"))
    with pytest.raises(ScopeConflictError):
        writer.acquire(run_key="run-a", task_id=1, scope=_files("docs/"))


def test_clear_releases_all() -> None:
    writer = UniqueWriter()
    writer.acquire(run_key="run-a", task_id=1, scope=_files("src/"))
    writer.acquire(run_key="run-b", task_id=2, scope=_files("docs/"))
    assert writer.clear() == 2
    assert writer.active() == []


# ---------------------------------------------------------------------------
# 形态校验
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    "raw",
    [
        {"mode": "files", "paths": []},
        {"mode": "files"},
        {"mode": "workspace", "paths": ["src/"]},
        {"mode": "everything", "paths": ["src/"]},
        {"mode": "files", "paths": ["../etc/passwd"]},
        {"mode": "files", "paths": ["/abs/path"]},
        {"mode": "files", "paths": ["C:/Windows"]},
        {"mode": "files", "paths": ["\\\\server\\share"]},
        {"mode": "files", "paths": [""]},
        {"mode": "files", "paths": [123]},
        42,
    ],
)
def test_invalid_scope_rejected(raw: object) -> None:
    with pytest.raises(ScopeValidationError):
        WriteScope.from_raw(raw)


def test_scope_normalizes_backslashes_and_trailing_slash() -> None:
    scope = WriteScope.from_raw({"mode": "files", "paths": ["src\\nested\\"]})
    assert scope.paths == ("src/nested",)
    assert scope.to_dict() == {"mode": "files", "paths": ["src/nested"]}


def test_global_singleton_available() -> None:
    writer = get_unique_writer()
    assert "run-singleton" not in {item["run_key"] for item in writer.active()}
    lease = writer.acquire(run_key="run-singleton", task_id=1, scope=_files("src/"))
    try:
        assert lease.acquired is True
    finally:
        lease.release()