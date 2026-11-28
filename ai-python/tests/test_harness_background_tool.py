"""H3A-P2 单测：``code_exec`` / ``shell_exec`` 的 ``background=true`` 分支。

覆盖卡片 ``doc/电子规划/ag/cards/H3A-P2-JOB-MANAGER.md`` 的工具层要求：

| 用例 | 证明 |
|---|---|
| ``test_background_disabled_by_switch`` | 开关关闭 → ``harness_jobs_disabled``（不静默改同步、不占信号量） |
| ``test_background_context_missing`` | 上下文缺失 → ``background_context_missing``，不创建 Job |
| ``test_background_submit_skips_semaphore`` | 提交成功不触达沙箱信号量/同步 runner；返回 ``{job_id,status,message}`` |
| ``test_shell_background_uses_wrapped_command`` | 后台 payload 与同步路径同一 wrapped 命令（cwd 语义一致） |
| ``test_background_spool_unavailable`` | spool 不可用 fail-closed |
| ``test_sync_path_unchanged`` | ``background=false`` 仍走信号量 + 同步 runner，返回形状不变 |
| ``test_schema_exposes_background_boolean`` | 两个工具 schema 均暴露 ``background: boolean`` 且非必填 |

运行：
    cd ai-python
    py -3.14 -m pytest tests/test_harness_background_tool.py -v
"""

from __future__ import annotations

import asyncio
import sys
from pathlib import Path

import pytest

AI_PYTHON_DIR = Path(__file__).resolve().parents[1]
if str(AI_PYTHON_DIR) not in sys.path:
    sys.path.insert(0, str(AI_PYTHON_DIR))

from app.core import orchestrator  # noqa: E402
from app.core.config import settings  # noqa: E402
from app.jobs import manager as job_manager_module  # noqa: E402
from app.jobs.context import (  # noqa: E402
    ToolCallContext,
    clear_tool_call_context,
    reset_tool_call_context,
    set_tool_call_context,
)
from app.jobs.manager import read_request_document  # noqa: E402
from app.jobs.spool import job_spool_paths  # noqa: E402
from app.tools import exec_tools  # noqa: E402
from app.tools.registry import get_tool_registry  # noqa: E402
from sandbox.runner import SandboxRunResult  # noqa: E402

JOB_ID = "3f2b8c1e-9d4a-4c6e-8b7a-1f0e2d3c4b5a"
USER_ID = 7
TASK_ID = 42
RUN_ID = "run-tool"
TOOL_CALL_ID = "call-tool-1"


class FakeCreateClient:
    def __init__(self) -> None:
        self.created: list[dict] = []

    async def create_job(self, **kwargs):
        self.created.append(dict(kwargs))
        return {
            "job_id": JOB_ID,
            "state": "queued",
            "user_id": USER_ID,
            "task_id": TASK_ID,
            "run_id": RUN_ID,
            "timeout_seconds": kwargs.get("timeout_seconds"),
        }


class _FakeSemaphore:
    def __init__(self) -> None:
        self.released = 0

    def release(self) -> None:
        self.released += 1


@pytest.fixture
def sandbox_on(monkeypatch: pytest.MonkeyPatch) -> None:
    """门禁只要求沙箱启用；后台分支本身不应触达 runner。"""
    monkeypatch.setattr(settings, "sandbox_enabled", True)


@pytest.fixture
def harness_env(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> Path:
    spool = tmp_path / "spool"
    spool.mkdir(parents=True, exist_ok=True)
    monkeypatch.setattr(settings, "harness_jobs_enabled", True)
    monkeypatch.setattr(settings, "harness_spool_dir", str(spool))
    monkeypatch.setattr(settings, "harness_background_default_timeout_seconds", 900)
    monkeypatch.setattr(settings, "harness_background_max_timeout_seconds", 3600)
    return spool


@pytest.fixture(autouse=True)
def _clear_context() -> None:
    clear_tool_call_context()
    yield
    clear_tool_call_context()


def _with_context() -> None:
    set_tool_call_context(
        ToolCallContext(
            user_id=USER_ID,
            task_id=TASK_ID,
            run_id=RUN_ID,
            tool_call_id=TOOL_CALL_ID,
            step_order=1,
        )
    )


def _forbid_semaphore(monkeypatch: pytest.MonkeyPatch) -> None:
    async def _boom(*args, **kwargs):
        raise AssertionError("background=true 不得占用沙箱信号量")

    monkeypatch.setattr(exec_tools, "_acquire_slot", _boom)


def test_background_disabled_by_switch(
    monkeypatch: pytest.MonkeyPatch, sandbox_on, tmp_path: Path
) -> None:
    monkeypatch.setattr(settings, "harness_jobs_enabled", False)
    _forbid_semaphore(monkeypatch)
    _with_context()

    result = asyncio.run(exec_tools.code_exec("python", "print(1)", background=True))

    assert result.ok is False
    assert result.error_code == "harness_jobs_disabled"
    assert "同步" in result.message


def test_background_context_missing(
    monkeypatch: pytest.MonkeyPatch, sandbox_on, harness_env: Path
) -> None:
    _forbid_semaphore(monkeypatch)

    called: list[dict] = []

    async def _create(**kwargs):
        called.append(kwargs)
        raise AssertionError("上下文缺失时不得创建 Job")

    client = FakeCreateClient()
    client.create_job = _create  # type: ignore[method-assign]
    monkeypatch.setattr(job_manager_module, "get_harness_job_client", lambda: client)

    result = asyncio.run(exec_tools.shell_exec("echo hi", background=True))

    assert result.ok is False
    assert result.error_code == "background_context_missing"
    assert called == []


def test_background_submit_skips_semaphore(
    monkeypatch: pytest.MonkeyPatch, sandbox_on, harness_env: Path
) -> None:
    _forbid_semaphore(monkeypatch)
    client = FakeCreateClient()
    monkeypatch.setattr(job_manager_module, "get_harness_job_client", lambda: client)
    _with_context()

    result = asyncio.run(exec_tools.code_exec("python", "print(1)", background=True))

    assert result.ok is True
    assert result.data == {
        "job_id": JOB_ID,
        "status": "queued",
        "message": "命令已提交后台执行",
    }
    assert result.message == "命令已提交后台执行"
    assert client.created and client.created[0]["tool"] == "code_exec"
    assert client.created[0]["timeout_seconds"] == 900
    paths = job_spool_paths(harness_env, user_id=USER_ID, task_id=TASK_ID, job_id=JOB_ID)
    document = read_request_document(paths.request)
    assert document is not None
    assert document["payload"]["source"] == "print(1)"
    assert document["run_id"] == RUN_ID


def test_shell_background_uses_wrapped_command(
    monkeypatch: pytest.MonkeyPatch, sandbox_on, harness_env: Path
) -> None:
    _forbid_semaphore(monkeypatch)
    client = FakeCreateClient()
    monkeypatch.setattr(job_manager_module, "get_harness_job_client", lambda: client)
    _with_context()

    result = asyncio.run(exec_tools.shell_exec("echo hi", background=True))

    assert result.ok is True
    paths = job_spool_paths(harness_env, user_id=USER_ID, task_id=TASK_ID, job_id=JOB_ID)
    document = read_request_document(paths.request)
    assert document is not None
    assert document["payload"]["command"].endswith("echo hi")
    assert document["payload"]["command"].startswith("cd /workspace")


def test_background_spool_unavailable(
    monkeypatch: pytest.MonkeyPatch, sandbox_on, tmp_path: Path
) -> None:
    monkeypatch.setattr(settings, "harness_jobs_enabled", True)
    monkeypatch.setattr(settings, "harness_spool_dir", str(tmp_path / "missing"))
    _forbid_semaphore(monkeypatch)
    client = FakeCreateClient()
    monkeypatch.setattr(job_manager_module, "get_harness_job_client", lambda: client)
    _with_context()

    result = asyncio.run(exec_tools.code_exec("python", "print(1)", background=True))

    assert result.ok is False
    assert result.error_code == "harness_spool_unavailable"
    assert client.created == []


def test_sync_path_unchanged(
    monkeypatch: pytest.MonkeyPatch, sandbox_on
) -> None:
    """background=false（缺省）仍走信号量 + 同步 runner，且返回形状不变。"""
    sem = _FakeSemaphore()
    acquired: list[str] = []

    async def _acquire(tool, start):
        acquired.append(tool)
        return sem, None

    async def _run_sandbox(tool, executor, name, run, run_kwargs, *, timeout_s):
        return (
            SandboxRunResult(
                ok=True,
                exit_code=0,
                stdout="ok\n",
                stderr="",
                elapsed_ms=12,
                timeout_s=timeout_s,
            ),
            "",
        )

    monkeypatch.setattr(exec_tools, "_acquire_slot", _acquire)
    monkeypatch.setattr(exec_tools, "_run_sandbox", _run_sandbox)
    monkeypatch.setattr(settings, "harness_jobs_enabled", False)

    result = asyncio.run(exec_tools.code_exec("python", "print('ok')"))

    assert acquired == ["code_exec"]
    assert sem.released == 1
    assert result.ok is True
    assert result.data["level"] == "L2"
    assert result.data["exit_code"] == 0
    assert result.data["stdout"] == "ok\n"
    assert result.message == "沙箱执行完成"


def test_schema_exposes_background_boolean(sandbox_on) -> None:
    specs = get_tool_registry().list_all()
    schemas = orchestrator._build_tool_schemas(specs)
    by_name = {schema["function"]["name"]: schema for schema in schemas}

    for tool in ("code_exec", "shell_exec"):
        parameters = by_name[tool]["function"]["parameters"]
        assert parameters["properties"]["background"]["type"] == "boolean"
        assert "background" not in parameters["required"]