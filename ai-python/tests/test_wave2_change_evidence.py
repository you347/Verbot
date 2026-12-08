"""Wave 2：AG-4 工作区快照只读证据（change_evidence）单测。

覆盖
----
- flag 关闭：列表 200 + available=false + reason=snapshot_disabled（不构造 manager）；
- 列表字段 / created_at 倒序 / limit 截断 + truncated；
- AG-4 开启且无 checkpoint → reason=no_checkpoint；
- 详情字段映射、路径过滤、二进制摘要、max_chars 截断；
- 路径越界 / 不存在 workspace / workspace mismatch(409) / checkpoint 不属于任务(404)；
- 内部路由鉴权（X-Internal-Key 有/无）。

约定
----
- 用 ``tmp_path`` 建 workspace/output，直接用 ``SnapshotManager`` 造 checkpoint；
- 不依赖真实 Redis/MySQL/LLM；TestClient 仅用于鉴权用例。
"""

from __future__ import annotations

import sys
from pathlib import Path

import pytest
from pydantic import SecretStr

AI_PYTHON_DIR = Path(__file__).resolve().parents[1]
if str(AI_PYTHON_DIR) not in sys.path:
    sys.path.insert(0, str(AI_PYTHON_DIR))

from app.core.config import settings  # noqa: E402
from app.schemas.common import ApiError, ErrorCode  # noqa: E402
from app.services import change_evidence  # noqa: E402
from app.workspace.snapshots import SnapshotManager  # noqa: E402

TASK_ID = 101


# ---------------------------------------------------------------------------
# 夹具 / 造数
# ---------------------------------------------------------------------------


def _write(path: Path, data: str | bytes) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    if isinstance(data, bytes):
        path.write_bytes(data)
    else:
        path.write_text(data, encoding="utf-8")


@pytest.fixture()
def workspace(tmp_path: Path) -> Path:
    root = tmp_path / "ws"
    root.mkdir()
    return root


@pytest.fixture()
def snapshot_root(tmp_path: Path) -> Path:
    return tmp_path / "output" / ".verbot" / "snapshots"


@pytest.fixture()
def enabled(monkeypatch: pytest.MonkeyPatch, snapshot_root: Path) -> Path:
    monkeypatch.setattr(settings, "ag_snapshot_enabled", True)
    monkeypatch.setattr(settings, "ag_snapshot_root", str(snapshot_root))
    return snapshot_root


def _make_single(
    workspace: Path,
    snapshot_root: Path,
    *,
    task_id: str = "101",
    turn_id: str = "step-1",
) -> str:
    manager = SnapshotManager(workspace, snapshot_root=snapshot_root)
    target = workspace / "notes" / "a.txt"
    _write(target, b"v1\n")
    session = manager.begin_checkpoint(task_id, turn_id=turn_id)
    session.capture_before("notes/a.txt")
    _write(target, b"v2\n")
    session.capture_after("notes/a.txt")
    return session.finish_checkpoint()


def _make_multi(
    workspace: Path,
    snapshot_root: Path,
    *,
    task_id: str = "101",
    turn_id: str = "step-multi",
) -> str:
    """modified 文本 + added 文本 + modified 二进制。"""
    manager = SnapshotManager(workspace, snapshot_root=snapshot_root)
    text = workspace / "notes" / "a.txt"
    added = workspace / "new.txt"
    binary = workspace / "bin.dat"
    _write(text, b"v1\n")
    _write(binary, b"\x00\x01old")
    session = manager.begin_checkpoint(task_id, turn_id=turn_id)
    session.capture_before("notes/a.txt")
    session.capture_before("new.txt")
    session.capture_before("bin.dat")
    _write(text, b"v2\n")
    _write(added, b"brand new\n")
    _write(binary, b"\x00\x02new")
    session.capture_after("notes/a.txt")
    session.capture_after("new.txt")
    session.capture_after("bin.dat")
    return session.finish_checkpoint()


# ---------------------------------------------------------------------------
# feature flag
# ---------------------------------------------------------------------------


def test_disabled_list_short_circuits_without_manager(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    monkeypatch.setattr(settings, "ag_snapshot_enabled", False)

    def _boom(*_args, **_kwargs):
        raise AssertionError("flag 关闭时不得构造 SnapshotManager")

    monkeypatch.setattr(change_evidence, "SnapshotManager", _boom)

    data = change_evidence.list_task_snapshots(
        task_id=TASK_ID,
        workspace_path=str(tmp_path / "not-exist"),
        limit=20,
    )
    assert data == {
        "task_id": TASK_ID,
        "available": False,
        "snapshot_enabled": False,
        "reason_code": "snapshot_disabled",
        "checkpoints": [],
        "truncated": False,
    }


def test_disabled_detail_returns_404(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    monkeypatch.setattr(settings, "ag_snapshot_enabled", False)
    with pytest.raises(ApiError) as excinfo:
        change_evidence.get_task_snapshot(
            task_id=TASK_ID,
            checkpoint_id="cp_20260101T000000Z_abcdef01",
            workspace_path=str(tmp_path),
        )
    assert excinfo.value.http_status == 404
    assert excinfo.value.code == ErrorCode.NOT_FOUND


# ---------------------------------------------------------------------------
# 列表
# ---------------------------------------------------------------------------


def test_list_fields_and_desc_order(workspace: Path, enabled: Path) -> None:
    first = _make_single(workspace, enabled, turn_id="step-1")
    second = _make_single(workspace, enabled, turn_id="step-2")

    data = change_evidence.list_task_snapshots(
        task_id=TASK_ID, workspace_path=str(workspace), limit=20
    )
    assert data["task_id"] == TASK_ID
    assert data["available"] is True
    assert data["snapshot_enabled"] is True
    assert data["reason_code"] is None
    assert data["truncated"] is False
    ids = [item["checkpoint_id"] for item in data["checkpoints"]]
    assert set(ids) == {first, second}
    assert ids == sorted(ids, reverse=True)

    item = data["checkpoints"][0]
    assert set(item) == {
        "checkpoint_id",
        "turn_id",
        "created_at",
        "status",
        "file_count",
        "change_counts",
        "reverted_at",
    }
    assert item["status"] == "completed"
    assert item["file_count"] == 1
    assert item["change_counts"] == {
        "added": 0,
        "modified": 1,
        "deleted": 0,
        "unchanged": 0,
    }
    assert item["reverted_at"] is None
    assert item["turn_id"] in {"step-1", "step-2"}


def test_list_limit_and_truncated(workspace: Path, enabled: Path) -> None:
    for _ in range(3):
        _make_single(workspace, enabled)

    capped = change_evidence.list_task_snapshots(
        task_id=TASK_ID, workspace_path=str(workspace), limit=2
    )
    assert len(capped["checkpoints"]) == 2
    assert capped["truncated"] is True

    full = change_evidence.list_task_snapshots(
        task_id=TASK_ID, workspace_path=str(workspace), limit=50
    )
    assert len(full["checkpoints"]) == 3
    assert full["truncated"] is False

    clamped = change_evidence.list_task_snapshots(
        task_id=TASK_ID, workspace_path=str(workspace), limit=0
    )
    assert len(clamped["checkpoints"]) == 1
    assert clamped["truncated"] is True


def test_list_enabled_without_checkpoint(workspace: Path, enabled: Path) -> None:
    data = change_evidence.list_task_snapshots(
        task_id=999, workspace_path=str(workspace), limit=20
    )
    assert data["available"] is False
    assert data["snapshot_enabled"] is True
    assert data["reason_code"] == "no_checkpoint"
    assert data["checkpoints"] == []
    assert data["truncated"] is False


# ---------------------------------------------------------------------------
# 详情
# ---------------------------------------------------------------------------


def test_detail_fields_and_diff(workspace: Path, enabled: Path) -> None:
    checkpoint_id = _make_multi(workspace, enabled)
    data = change_evidence.get_task_snapshot(
        task_id=TASK_ID,
        checkpoint_id=checkpoint_id,
        workspace_path=str(workspace),
    )
    assert data["task_id"] == TASK_ID
    assert data["checkpoint_id"] == checkpoint_id
    assert data["turn_id"] == "step-multi"
    assert data["created_at"]
    assert data["truncated"] is False
    assert data["diff"]

    by_path = {item["path"]: item for item in data["files"]}
    assert set(by_path) == {"notes/a.txt", "new.txt", "bin.dat"}

    modified = by_path["notes/a.txt"]
    assert modified["change_type"] == "modified"
    assert modified["binary"] is False
    assert modified["before_size"] == len("v1\n")
    assert modified["after_size"] == len("v2\n")
    assert modified["before_hash"] and modified["after_hash"]
    assert modified["additions"] == 1
    assert modified["deletions"] == 1
    assert "-v1" in modified["diff"] and "+v2" in modified["diff"]
    assert modified["diff_truncated"] is False

    added = by_path["new.txt"]
    assert added["change_type"] == "added"
    assert added["before_hash"] is None
    assert added["additions"] == 1


def test_detail_binary_only_summary(workspace: Path, enabled: Path) -> None:
    checkpoint_id = _make_multi(workspace, enabled)
    data = change_evidence.get_task_snapshot(
        task_id=TASK_ID,
        checkpoint_id=checkpoint_id,
        workspace_path=str(workspace),
    )
    binary = next(item for item in data["files"] if item["path"] == "bin.dat")
    assert binary["binary"] is True
    assert binary["additions"] == 0
    assert binary["deletions"] == 0
    assert binary["diff"].startswith("Binary files ")
    assert "---" not in binary["diff"] and "+++" not in binary["diff"]


def test_detail_path_filter(workspace: Path, enabled: Path) -> None:
    checkpoint_id = _make_multi(workspace, enabled)
    data = change_evidence.get_task_snapshot(
        task_id=TASK_ID,
        checkpoint_id=checkpoint_id,
        workspace_path=str(workspace),
        path="notes/a.txt",
    )
    assert [item["path"] for item in data["files"]] == ["notes/a.txt"]
    assert data["diff"] == data["files"][0]["diff"]
    assert "-v1" in data["diff"]
    assert data["truncated"] is False


def test_detail_max_chars_truncates(workspace: Path, enabled: Path) -> None:
    checkpoint_id = _make_multi(workspace, enabled)
    data = change_evidence.get_task_snapshot(
        task_id=TASK_ID,
        checkpoint_id=checkpoint_id,
        workspace_path=str(workspace),
        max_chars=10,
    )
    for item in data["files"]:
        assert len(item["diff"]) <= 10
    text_file = next(item for item in data["files"] if item["path"] == "notes/a.txt")
    assert text_file["diff_truncated"] is True
    assert data["truncated"] is True


def test_detail_path_not_found(workspace: Path, enabled: Path) -> None:
    checkpoint_id = _make_multi(workspace, enabled)
    with pytest.raises(ApiError) as excinfo:
        change_evidence.get_task_snapshot(
            task_id=TASK_ID,
            checkpoint_id=checkpoint_id,
            workspace_path=str(workspace),
            path="missing.txt",
        )
    assert excinfo.value.http_status == 404
    assert excinfo.value.code == ErrorCode.NOT_FOUND


# ---------------------------------------------------------------------------
# 边界：非法路径 / workspace / 归属
# ---------------------------------------------------------------------------


def test_invalid_relative_paths_rejected(workspace: Path, enabled: Path) -> None:
    checkpoint_id = _make_multi(workspace, enabled)
    for bad in ("../x.txt", "/abs.txt", "C:/x.txt", "a\\b.txt", "   "):
        with pytest.raises(ApiError) as excinfo:
            change_evidence.get_task_snapshot(
                task_id=TASK_ID,
                checkpoint_id=checkpoint_id,
                workspace_path=str(workspace),
                path=bad,
            )
        assert excinfo.value.http_status == 400
        assert excinfo.value.code == ErrorCode.PARAM_INVALID


def test_workspace_missing_or_file_is_400(
    workspace: Path, enabled: Path, tmp_path: Path
) -> None:
    missing = tmp_path / "no-such-ws"
    with pytest.raises(ApiError) as excinfo:
        change_evidence.list_task_snapshots(
            task_id=TASK_ID, workspace_path=str(missing)
        )
    assert excinfo.value.http_status == 400

    afile = tmp_path / "plain.txt"
    afile.write_text("x", encoding="utf-8")
    with pytest.raises(ApiError) as excinfo:
        change_evidence.list_task_snapshots(
            task_id=TASK_ID, workspace_path=str(afile)
        )
    assert excinfo.value.http_status == 400

    with pytest.raises(ApiError) as excinfo:
        change_evidence.list_task_snapshots(task_id=TASK_ID, workspace_path="relative/ws")
    assert excinfo.value.http_status == 400


def test_list_workspace_mismatch_returns_409(
    workspace: Path, enabled: Path, tmp_path: Path
) -> None:
    _make_single(workspace, enabled)
    other = tmp_path / "other-ws"
    other.mkdir()

    with pytest.raises(ApiError) as excinfo:
        change_evidence.list_task_snapshots(
            task_id=TASK_ID, workspace_path=str(other)
        )
    assert excinfo.value.http_status == 409
    assert excinfo.value.message.startswith("workspace_mismatch")


def test_detail_workspace_mismatch_returns_409(
    workspace: Path, enabled: Path, tmp_path: Path
) -> None:
    checkpoint_id = _make_single(workspace, enabled)
    other = tmp_path / "other-ws"
    other.mkdir()

    with pytest.raises(ApiError) as excinfo:
        change_evidence.get_task_snapshot(
            task_id=TASK_ID,
            checkpoint_id=checkpoint_id,
            workspace_path=str(other),
        )
    assert excinfo.value.http_status == 409
    assert excinfo.value.message.startswith("workspace_mismatch")


def test_detail_checkpoint_of_other_task_is_404(workspace: Path, enabled: Path) -> None:
    checkpoint_id = _make_single(workspace, enabled)
    with pytest.raises(ApiError) as excinfo:
        change_evidence.get_task_snapshot(
            task_id=202,
            checkpoint_id=checkpoint_id,
            workspace_path=str(workspace),
        )
    assert excinfo.value.http_status == 404


# ---------------------------------------------------------------------------
# 内部路由鉴权
# ---------------------------------------------------------------------------


@pytest.fixture()
def client(monkeypatch: pytest.MonkeyPatch):
    from fastapi.testclient import TestClient

    from app.main import app

    monkeypatch.setattr(settings, "ag_snapshot_enabled", False)
    monkeypatch.setattr(settings, "internal_key", SecretStr("wave2-internal-key"))
    with TestClient(app) as test_client:
        yield test_client


def test_router_requires_internal_key(client, workspace: Path) -> None:
    url = f"/api/v1/tasks/{TASK_ID}/snapshots"
    params = {"workspace_path": str(workspace)}

    missing = client.get(url, params=params)
    assert missing.status_code == 403
    assert missing.json()["code"] == ErrorCode.FORBIDDEN

    wrong = client.get(url, params=params, headers={"X-Internal-Key": "nope"})
    assert wrong.status_code == 403

    ok = client.get(
        url,
        params=params,
        headers={"X-Internal-Key": "wave2-internal-key"},
    )
    assert ok.status_code == 200
    body = ok.json()
    assert body["code"] == ErrorCode.SUCCESS
    assert body["data"]["available"] is False
    assert body["data"]["reason_code"] == "snapshot_disabled"


def test_router_detail_disabled_and_auth(client, workspace: Path) -> None:
    url = f"/api/v1/tasks/{TASK_ID}/snapshots/cp_20260101T000000Z_abcdef01"
    params = {"workspace_path": str(workspace)}

    missing = client.get(url, params=params)
    assert missing.status_code == 403

    ok = client.get(
        url,
        params=params,
        headers={"X-Internal-Key": "wave2-internal-key"},
    )
    assert ok.status_code == 404
    assert ok.json()["code"] == ErrorCode.NOT_FOUND