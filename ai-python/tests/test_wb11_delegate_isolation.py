"""本文件用途
------------
WB-11 delegate 接线单测：默认 shared 零差异、worktree flag、独立 workspace_path、
写作用域冲突（workspace_conflict）、worktree 失败不静默降级、结果含 worktree/branch/diff 引用。

依据
----
- ``doc/电子规划/ag/cards/WB-11-WORKTREE.md`` §3（V-1/V-3/V-4/V-5）；
- ``doc/电子规划/ag/design/AgentRun-与子智能体.md`` §7 / D6。

纪律
----
- 不触网/不写业务库：Java 客户端用进程内替身；``run_supervisor_task`` 可脚本化；
- worktree 用例使用 ``tmp_path`` 真实临时 git 仓库；不重启任何服务。
"""

from __future__ import annotations

import asyncio
import os
import subprocess
import sys
from pathlib import Path
from typing import Any, Optional

import pytest

AI_PYTHON_DIR = Path(__file__).resolve().parents[1]
if str(AI_PYTHON_DIR) not in sys.path:
    sys.path.insert(0, str(AI_PYTHON_DIR))

from app.core import orchestrator as orch  # noqa: E402
from app.core.config import settings  # noqa: E402
from app.tools import delegate_context  # noqa: E402
from app.tools.delegate_tool import delegate  # noqa: E402
from app.workspace.write_scope import (  # noqa: E402
    WriteScope,
    get_unique_writer,
)


def run(coro):
    return asyncio.run(coro)


# ---------------------------------------------------------------------------
# 测试替身（与 test_delegate_tool.py 同形，避免跨文件依赖）
# ---------------------------------------------------------------------------


class _FakeJavaClient:
    def __init__(self, delegate_response: Optional[dict[str, Any]] = None) -> None:
        self.delegate_response = delegate_response or _accepted_response()
        self.delegate_calls: list[tuple[int, dict[str, Any]]] = []
        self.status_calls: list[tuple[int, dict[str, Any]]] = []

    async def delegate_subtask(self, parent_task_id: int, payload: dict[str, Any]):
        self.delegate_calls.append((parent_task_id, payload))
        return self.delegate_response

    async def report_task_status(self, task_id: int, **kwargs: Any) -> dict[str, Any]:
        self.status_calls.append((task_id, kwargs))
        return {}


def _accepted_response(*, workspace: str = "ws") -> dict[str, Any]:
    return {
        "accepted": True,
        "task_id": 9001,
        "agent_run_id": "run-9001",
        "status": "created",
        "parent_task_id": 8001,
        "agent_id": 7,
        "input_text": "子任务说明",
        "workspace_path": workspace,
        "effective_tools": ["file_read", "file_write"],
        "permission_mode": "workspace_write",
        "mandate": {
            "mandate_id": 77,
            "policy_version": "pv-wb11",
            "allowed_tools": ["file_read", "file_write"],
            "workspace_path": workspace,
        },
        "agent_config": {
            "id": 7,
            "name": "子Agent",
            "skills": [
                {"id": 1, "skill_code": "file_read", "name": "读文件"},
                {"id": 2, "skill_code": "file_write", "name": "写文件"},
            ],
        },
    }


def _ctx(workspace: str, *, parent_task_id=None) -> delegate_context.DelegateCallContext:
    state = {
        "task_id": 8001,
        "user_id": 3,
        "session_id": "sess-1",
        "workspace_path": workspace,
        "parent_task_id": parent_task_id,
        "context_isolated": False,
        "run_id": "parent-run",
        "interactive": True,
    }
    return delegate_context.DelegateCallContext(
        task_id=8001,
        user_id=3,
        agent_id=1,
        session_id="sess-1",
        workspace_path=workspace,
        parent_task_id=parent_task_id,
        state=state,
    )


def _patch_java(monkeypatch: pytest.MonkeyPatch, client: _FakeJavaClient) -> None:
    monkeypatch.setattr("app.services.java_callback.get_java_callback_client", lambda: client)


def _run_tool(
    monkeypatch: pytest.MonkeyPatch,
    client: _FakeJavaClient,
    *,
    workspace: str,
    worktree_enabled: bool = False,
    worktree_root: Optional[Path] = None,
    **kwargs: Any,
):
    _patch_java(monkeypatch, client)
    monkeypatch.setattr(settings, "ag_subagent_delegate_enabled", True)
    monkeypatch.setattr(settings, "ag_subagent_worktree_enabled", worktree_enabled)
    monkeypatch.setattr(settings, "ag_worktree_root", str(worktree_root) if worktree_root else "")
    monkeypatch.setattr(settings, "ag_permission_mode", "workspace_write")
    token = delegate_context.set_delegate_context(_ctx(workspace))
    try:
        return run(delegate(agent_id=7, description="子任务说明", **kwargs))
    finally:
        delegate_context.reset_delegate_context(token)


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


# ---------------------------------------------------------------------------
# 工具 schema：WB-11 参数 additive 暴露
# ---------------------------------------------------------------------------


def test_tool_schema_exposes_wb11_parameters(monkeypatch: pytest.MonkeyPatch) -> None:
    from app.tools.registry import ToolRegistry

    monkeypatch.setattr(settings, "ag_subagent_delegate_enabled", True)
    spec = ToolRegistry().get("delegate")
    assert spec is not None
    schema = orch._build_tool_schemas([spec])[0]["function"]
    props = schema["parameters"]["properties"]
    assert props["isolation"]["type"] == "string"
    assert props["write_scope"]["type"] == "object"
    assert props["base_ref"]["type"] == "string"
    assert schema["parameters"]["required"] == ["agent_id", "description"]


# ---------------------------------------------------------------------------
# V-4：默认 shared 零差异
# ---------------------------------------------------------------------------


def test_default_shared_payload_and_runner_kwargs_zero_diff(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    client = _FakeJavaClient()
    captured: dict[str, Any] = {}

    async def fake_runner(**kwargs):
        captured.update(kwargs)
        return {"status": "done", "summary": "ok", "agent_run_id": "run-9001"}

    monkeypatch.setattr(orch, "run_delegate_child", fake_runner)
    result = _run_tool(monkeypatch, client, workspace="ws")

    assert result.ok is True
    _, payload = client.delegate_calls[0]
    assert "isolation" not in payload
    assert "write_scope" not in payload
    assert "base_ref" not in payload
    assert "isolation" not in captured
    assert "write_scope" not in captured
    assert "worktree_root" not in captured
    assert "base_ref" not in captured
    assert captured["workspace_path"] == "ws"


# ---------------------------------------------------------------------------
# V-4：flag 关闭 / worktree 失败 → 拒绝，不静默降级
# ---------------------------------------------------------------------------


def test_worktree_requires_flag(monkeypatch: pytest.MonkeyPatch) -> None:
    client = _FakeJavaClient()
    result = _run_tool(
        monkeypatch, client, workspace="ws", worktree_enabled=False, isolation="worktree"
    )
    assert result.ok is False
    assert result.data["reason_code"] == "worktree_disabled"
    assert client.delegate_calls == [], "flag 关闭时不得创建子 run"


def test_worktree_non_git_workspace_rejected(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    plain = tmp_path / "plain"
    plain.mkdir()
    client = _FakeJavaClient()
    result = _run_tool(
        monkeypatch, client, workspace=str(plain), worktree_enabled=True,
        worktree_root=tmp_path / "wt", isolation="worktree",
    )
    assert result.ok is False
    assert result.data["reason_code"] == "workspace_not_git"
    assert client.delegate_calls == []


def test_worktree_readonly_rejected(monkeypatch: pytest.MonkeyPatch, repo: Path, tmp_path: Path) -> None:
    client = _FakeJavaClient()
    result = _run_tool(
        monkeypatch, client, workspace=str(repo), worktree_enabled=True,
        worktree_root=tmp_path / "wt", isolation="worktree", permission_mode="read_only",
    )
    assert result.ok is False
    assert result.data["reason_code"] == "invalid_request"
    assert client.delegate_calls == []


def test_base_ref_requires_worktree(monkeypatch: pytest.MonkeyPatch) -> None:
    client = _FakeJavaClient()
    result = _run_tool(monkeypatch, client, workspace="ws", base_ref="HEAD")
    assert result.ok is False
    assert result.data["reason_code"] == "invalid_request"
    assert client.delegate_calls == []


def test_worktree_create_failure_rejected_not_downgraded(
    monkeypatch: pytest.MonkeyPatch, repo: Path, tmp_path: Path
) -> None:
    from app.workspace.worktrees import WorktreeGitError, WorktreeManager

    client = _FakeJavaClient(_accepted_response(workspace=str(repo)))

    def boom(self, **kwargs):
        raise WorktreeGitError("simulated create failure")

    monkeypatch.setattr(WorktreeManager, "create", boom)
    calls: list[Any] = []

    async def fake_supervisor(**kwargs):
        calls.append(kwargs)
        return {"subtasks": [{"task_id": 9001, "status": "done"}], "reports": [{}]}

    monkeypatch.setattr(orch, "run_supervisor_task", fake_supervisor)
    result = _run_tool(
        monkeypatch, client, workspace=str(repo), worktree_enabled=True,
        worktree_root=tmp_path / "wt", isolation="worktree", base_ref="HEAD",
    )

    assert result.ok is False
    assert result.data["status"] == "error"
    assert result.data["error"]["code"] == "worktree_git_failed"
    assert result.data["worktree"]["created"] is False
    assert calls == [], "worktree 创建失败时不得退化为共享工作区执行"
    assert client.status_calls and client.status_calls[0][0] == 9001
    assert client.status_calls[0][1]["status"] == "error"


# ---------------------------------------------------------------------------
# V-1/V-5：worktree 成功路径（独立 workspace + 结果引用 + 不自动合并）
# ---------------------------------------------------------------------------


def test_worktree_success_uses_isolated_workspace(
    monkeypatch: pytest.MonkeyPatch, repo: Path, tmp_path: Path
) -> None:
    client = _FakeJavaClient(_accepted_response(workspace=str(repo)))
    captured: dict[str, Any] = {}

    async def fake_supervisor(**kwargs):
        captured.update(kwargs)
        workdir = Path(kwargs["workspace_path"])
        (workdir / "out.txt").write_text("child output\n", encoding="utf-8")
        return {
            "subtasks": [{"task_id": 9001, "status": "done", "result": "子任务完成"}],
            "reports": [{"task_id": 9001, "status": "done", "summary": "子任务完成", "tokens_used": 9}],
        }

    monkeypatch.setattr(orch, "run_supervisor_task", fake_supervisor)
    result = _run_tool(
        monkeypatch, client, workspace=str(repo), worktree_enabled=True,
        worktree_root=tmp_path / "wt", isolation="worktree", base_ref="HEAD",
        write_scope={"mode": "files", "paths": ["out.txt"]},
    )

    assert result.ok is True
    data = result.data
    assert data["isolation"] == "worktree"
    worktree = data["worktree"]
    assert worktree["branch"] == "agent/8001-9001-run-9001"
    assert worktree["auto_merged"] is False
    assert worktree["parent_task_id"] == 8001
    assert worktree["child_task_id"] == 9001
    assert Path(worktree["path"]) == tmp_path / "wt" / "8001" / "9001"
    assert captured["workspace_path"] == worktree["path"]
    assert (Path(worktree["path"]) / "out.txt").exists()
    assert not (repo / "out.txt").exists(), "子 run 写入不得落到主工作区"

    diff = data["diff"]
    assert diff["available"] is True
    assert "out.txt" in diff["changed_files"]
    assert diff["patch_sha256"] and len(diff["patch_sha256"]) == 64
    assert diff["auto_merged"] is False
    assert "worktree_pending_review（未自动合并）" in data["open_issues"]

    # Java internal 请求带 additive 字段；子 run 结束后写作用域已释放。
    _, payload = client.delegate_calls[0]
    assert payload["isolation"] == "worktree"
    assert payload["base_ref"] == "HEAD"
    assert payload["write_scope"] == {"mode": "files", "paths": ["out.txt"]}
    assert get_unique_writer().active() == []


# ---------------------------------------------------------------------------
# V-3：写作用域冲突（建子 run 前拒绝）/ 只读不占 / 释放
# ---------------------------------------------------------------------------


def test_write_scope_absolute_inside_workspace_normalized(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """真 LLM 传工作区内绝对路径：归一为相对路径后再建子 run（不扩大作用域）。"""
    workspace = tmp_path / "ws"
    workspace.mkdir()
    target = workspace / "notes" / "a.txt"
    client = _FakeJavaClient(_accepted_response(workspace=str(workspace)))
    captured: dict[str, Any] = {}

    async def fake_runner(**kwargs):
        captured.update(kwargs)
        return {"status": "done", "summary": "ok", "agent_run_id": "run-9001"}

    monkeypatch.setattr(orch, "run_delegate_child", fake_runner)
    result = _run_tool(
        monkeypatch,
        client,
        workspace=str(workspace),
        write_scope={"mode": "files", "paths": [str(target)]},
    )

    assert result.ok is True
    _, payload = client.delegate_calls[0]
    expected = {"mode": "files", "paths": ["notes/a.txt"]}
    assert payload["write_scope"] == expected
    assert captured["write_scope"] == expected


def test_write_scope_absolute_outside_workspace_rejected(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """工作区外绝对路径不得被归一/放行，仍 fail-closed。"""
    workspace = tmp_path / "ws"
    workspace.mkdir()
    outside = tmp_path / "outside.txt"
    client = _FakeJavaClient()
    result = _run_tool(
        monkeypatch,
        client,
        workspace=str(workspace),
        write_scope={"mode": "files", "paths": [str(outside)]},
    )

    assert result.ok is False
    assert result.data["reason_code"] == "invalid_write_scope"
    assert client.delegate_calls == [], "越界路径必须在建子 run 前拒绝"


def test_write_scope_conflict_rejected_before_java(monkeypatch: pytest.MonkeyPatch) -> None:
    get_unique_writer().acquire(
        run_key="other-run",
        task_id=123,
        scope=WriteScope.from_raw({"mode": "files", "paths": ["src/"]}),
    )
    client = _FakeJavaClient()
    result = _run_tool(
        monkeypatch, client, workspace="ws",
        write_scope={"mode": "files", "paths": ["src/a.py"]},
    )
    assert result.ok is False
    assert result.data["reason_code"] == "workspace_conflict"
    assert result.data["conflicts"][0]["run_key"] == "other-run"
    assert client.delegate_calls == [], "冲突必须在创建子 run 前拒绝"


def test_write_scope_registered_during_run_and_released(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    workspace = tmp_path / "ws"
    workspace.mkdir()
    client = _FakeJavaClient(_accepted_response(workspace=str(workspace)))
    active_during: list[list[dict[str, Any]]] = []

    async def fake_supervisor(**kwargs):
        active_during.append(get_unique_writer().active())
        return {
            "subtasks": [{"task_id": 9001, "status": "done", "result": "ok"}],
            "reports": [{"task_id": 9001, "status": "done", "summary": "ok"}],
        }

    monkeypatch.setattr(orch, "run_supervisor_task", fake_supervisor)
    result = _run_tool(
        monkeypatch, client, workspace=str(workspace),
        write_scope={"mode": "files", "paths": ["src/"]},
    )

    assert result.ok is True
    assert result.data["write_scope"] == {"mode": "files", "paths": ["src"]}
    assert active_during and active_during[0][0]["task_id"] == 9001
    assert get_unique_writer().active() == [], "终态后必须释放写作用域"


def test_readonly_write_scope_not_occupied(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    workspace = tmp_path / "ws"
    workspace.mkdir()
    client = _FakeJavaClient(_accepted_response(workspace=str(workspace)))
    client.delegate_response["permission_mode"] = "read_only"
    active_during: list[list[dict[str, Any]]] = []

    async def fake_supervisor(**kwargs):
        active_during.append(get_unique_writer().active())
        return {
            "subtasks": [{"task_id": 9001, "status": "done", "result": "ok"}],
            "reports": [{"task_id": 9001, "status": "done", "summary": "ok"}],
        }

    monkeypatch.setattr(orch, "run_supervisor_task", fake_supervisor)
    result = _run_tool(
        monkeypatch, client, workspace=str(workspace), permission_mode="read_only",
        write_scope={"mode": "files", "paths": ["src/"]},
    )

    assert result.ok is True
    assert active_during == [[]], "只读子 run 不占写作用域"
    assert result.data["write_scope"] == {"ignored": True, "reason": "read_only"}