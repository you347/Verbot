"""V3-P（P5/V3 后半）单测：执行前 Mandate 校验 + 撤销标记与安全点收尾。

覆盖
----
- ``_validate_mandate``：缺 mandate / ``mandate_id<=0`` / workspace 不一致 /
  ``allowed_tools`` 含 ``"*"`` → ``ApiError(FORBIDDEN, 403)``，且 best-effort 回调
  ``task_status(error)`` 被调用；合法 mandate 通过且不回调；
- ``notify_mandate_revoked``：运行中任务置 flag；未运行 no-op；
  ``_assert_mandate_active`` 命中时抛 ``MandateRevokedError``；
- ctx 释放后撤销标记被清除（不泄漏到后续任务）；
- 路由 ``POST /api/v1/tasks/{id}/mandate/revoked``：携带 ``X-Internal-Key`` → 200，
  运行中任务 flag 置位。

依赖说明
--------
Java / Redis / LLM 全部 monkeypatch，**不连接任何真实服务**；真实跨服务推送未在本文件内
伪造，其联调结论见验收记录（未实测会明确标注）。
"""

from __future__ import annotations

import asyncio
import os
import sys
from pathlib import Path
from typing import Any

import pytest
from pydantic import SecretStr
from fastapi.testclient import TestClient

AI_PYTHON_DIR = Path(__file__).resolve().parents[1]
if str(AI_PYTHON_DIR) not in sys.path:
    sys.path.insert(0, str(AI_PYTHON_DIR))

from app.core import orchestrator as orch  # noqa: E402
from app.core.config import settings  # noqa: E402
from app.main import app  # noqa: E402
from app.schemas.common import ApiError, ErrorCode  # noqa: E402
from app.schemas.internal import AgentConfig, TaskExecuteRequest, TaskMandate  # noqa: E402


_TASK_ID = 990201
_RUN_ID = "run-v3p-test"


def run(coro):
    return asyncio.run(coro)


class _Missing:
    """哨兵：区分「未传」与「显式传 None」。"""


_MISSING = _Missing()


def _payload(
    *,
    mandate: Any = _MISSING,
    workspace_path: str | None = None,
) -> TaskExecuteRequest:
    # V2-A2：workspace 必须是真实存在的绝对目录；默认用仓库内 ai-python 目录。
    workspace_path = workspace_path or str(AI_PYTHON_DIR)
    if mandate is _MISSING:
        mandate = TaskMandate(
            mandate_id=1,
            scope={"workspace_path": workspace_path, "allowed_tools": ["file_read"]},
            policy_version="pv-test",
        )
    return TaskExecuteRequest(
        task_id=_TASK_ID,
        agent_id=1,
        user_id=7,
        session_id="session-v3p",
        run_id=_RUN_ID,
        agent_config=AgentConfig(id=1, name="测试Agent"),
        input_text="帮我看看目录",
        command_mode="goal",
        workspace_path=workspace_path,
        mandate=mandate,
    )


class _FakeCallback:
    def __init__(self) -> None:
        self.calls: list[dict[str, Any]] = []

    async def report_task_status(self, task_id: int, **kwargs: Any) -> dict[str, Any]:
        self.calls.append({"task_id": task_id, **kwargs})
        return {"code": 200, "message": "成功", "data": None}


@pytest.fixture(autouse=True)
def _cleanup() -> None:
    yield
    orch._stop_run_heartbeat(_TASK_ID)
    orch._running_tasks.pop(_TASK_ID, None)
    orch._task_handles.pop(_TASK_ID, None)
    orch._revoked_mandates.pop(_TASK_ID, None)


def _ctx() -> "orch.TaskRunContext":
    return orch.TaskRunContext(
        task_id=_TASK_ID,
        agent_id=1,
        user_id=7,
        command_mode="goal",  # type: ignore[arg-type]
        workspace_path="ws",
        input_text="帮我看看目录",
        agent_config=AgentConfig(id=1, name="测试Agent"),
        session_id="session-v3p",
        run_id=_RUN_ID,
    )


# ---------------------------------------------------------------------------
# 一、_validate_mandate：执行前校验
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    "mandate",
    [
        None,
        TaskMandate(
            mandate_id=0,
            scope={"workspace_path": "ws", "allowed_tools": ["file_read"]},
            policy_version="pv",
        ),
        TaskMandate(
            mandate_id=1,
            scope={"workspace_path": "other-ws", "allowed_tools": ["file_read"]},
            policy_version="pv",
        ),
        TaskMandate(
            mandate_id=1,
            scope={"workspace_path": "ws", "allowed_tools": ["*"]},
            policy_version="pv",
        ),
    ],
)
def test_validate_mandate_rejects_invalid(
    monkeypatch: pytest.MonkeyPatch, mandate: TaskMandate | None
) -> None:
    fake = _FakeCallback()
    monkeypatch.setattr(
        "app.services.java_callback.get_java_callback_client", lambda: fake
    )

    with pytest.raises(ApiError) as excinfo:
        run(orch._validate_mandate(_payload(mandate=mandate)))

    assert excinfo.value.code == ErrorCode.FORBIDDEN
    assert excinfo.value.http_status == 403
    assert fake.calls, "失败路径应 best-effort 回调 task_status(error)"
    assert fake.calls[0]["status"] == "error"
    assert fake.calls[0]["error_message"] == "任务授权无效或缺失"
    assert fake.calls[0]["run_id"] == _RUN_ID


def test_validate_mandate_accepts_valid(monkeypatch: pytest.MonkeyPatch) -> None:
    fake = _FakeCallback()
    monkeypatch.setattr(
        "app.services.java_callback.get_java_callback_client", lambda: fake
    )

    canonical = run(orch._validate_mandate(_payload()))

    assert fake.calls == [], "合法 mandate 不应触发 error 回调"
    assert canonical == str(AI_PYTHON_DIR)


def test_validate_mandate_accepts_canonical_equivalent(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """V2-A2：`..`/尾分隔符/大小写变体按 realpath+normcase 视为同一工作区。"""
    workspace = tmp_path / "ws"
    workspace.mkdir()
    fake = _FakeCallback()
    monkeypatch.setattr(
        "app.services.java_callback.get_java_callback_client", lambda: fake
    )
    payload = _payload(
        workspace_path=str(workspace) + os.sep,
        mandate=TaskMandate(
            mandate_id=1,
            scope={
                "workspace_path": str(tmp_path / "ws" / ".." / "ws"),
                "allowed_tools": ["file_read"],
            },
            policy_version="pv-test",
        ),
    )

    assert run(orch._validate_mandate(payload)) == os.path.realpath(str(workspace))
    assert fake.calls == []


def test_validate_mandate_rejects_blank_workspace(monkeypatch: pytest.MonkeyPatch) -> None:
    fake = _FakeCallback()
    monkeypatch.setattr(
        "app.services.java_callback.get_java_callback_client", lambda: fake
    )
    payload = _payload(
        workspace_path="   ",
        mandate=TaskMandate(
            mandate_id=1,
            scope={"workspace_path": "   ", "allowed_tools": ["file_read"]},
            policy_version="pv-test",
        ),
    )

    with pytest.raises(ApiError) as excinfo:
        run(orch._validate_mandate(payload))

    assert excinfo.value.code == ErrorCode.FORBIDDEN
    assert fake.calls and fake.calls[0]["status"] == "error"


# ---------------------------------------------------------------------------
# 二、撤销标记与安全点
# ---------------------------------------------------------------------------


def test_notify_marks_only_running_task() -> None:
    orch._running_tasks[_TASK_ID] = _ctx()

    assert orch.notify_mandate_revoked(_TASK_ID, "用户撤销") is True
    assert orch._revoked_mandates[_TASK_ID] == "用户撤销"

    orch._running_tasks.pop(_TASK_ID, None)
    orch._revoked_mandates.pop(_TASK_ID, None)

    assert orch.notify_mandate_revoked(_TASK_ID, "用户撤销") is False
    assert _TASK_ID not in orch._revoked_mandates


def test_assert_mandate_active_raises_with_reason() -> None:
    orch._revoked_mandates[_TASK_ID] = "安全策略"

    with pytest.raises(orch.MandateRevokedError) as excinfo:
        orch._assert_mandate_active(_TASK_ID)

    assert "安全策略" in str(excinfo.value)
    # 未撤销的任务/无 task_id 不抛
    orch._assert_mandate_active(None)


def test_request_tool_permission_blocks_when_revoked() -> None:
    orch._revoked_mandates[_TASK_ID] = "用户撤销"
    state = {"task_id": _TASK_ID, "agent_id": 1, "user_id": 7}

    with pytest.raises(orch.MandateRevokedError):
        run(
            orch._request_tool_permission(
                state=state,  # type: ignore[arg-type]
                task_id=_TASK_ID,
                tool="shell_exec",
                args={},
                workspace_path="ws",
            )
        )


def test_execute_node_stops_at_safety_point_when_revoked() -> None:
    orch._revoked_mandates[_TASK_ID] = "用户撤销"
    state = {
        "task_id": _TASK_ID,
        "agent_id": 1,
        "user_id": 7,
        "agent_config": AgentConfig(id=1, name="测试Agent"),
        "input_text": "帮我看看目录",
        "command_mode": "goal",
    }

    with pytest.raises(orch.MandateRevokedError):
        run(orch.execute_node(state))  # type: ignore[arg-type]


def test_submit_user_input_revoked_does_not_resume(monkeypatch: pytest.MonkeyPatch) -> None:
    ctx = _ctx()
    ctx.waiting_confirmation = True
    orch._running_tasks[_TASK_ID] = ctx
    orch._revoked_mandates[_TASK_ID] = "安全策略"
    handled: dict[str, Any] = {}

    async def _fake_handle_error(ctx_arg: Any, exc: Exception) -> None:
        handled["exc"] = exc
        orch._running_tasks.pop(_TASK_ID, None)
        orch._revoked_mandates.pop(_TASK_ID, None)

    monkeypatch.setattr(orch, "_handle_task_error", _fake_handle_error)

    result = run(
        orch.submit_user_input(
            task_id=_TASK_ID,
            content="确认",
            input_type="text",
            session_id="session-v3p",
        )
    )

    assert result["status"] == "error"
    assert isinstance(handled.get("exc"), orch.MandateRevokedError)
    assert _TASK_ID not in orch._revoked_mandates


def test_revoked_flag_cleared_after_ctx_release(monkeypatch: pytest.MonkeyPatch) -> None:
    class _Graph:
        async def ainvoke(self, state: dict[str, Any], config: Any = None) -> dict[str, Any]:
            return {}

    async def _noop_short_term(*args: Any, **kwargs: Any) -> list[dict[str, str]]:
        return []

    monkeypatch.setattr(orch, "_get_task_graph", lambda: _Graph())
    monkeypatch.setattr(orch, "_load_short_term_context", _noop_short_term)

    ctx = _ctx()
    orch._running_tasks[_TASK_ID] = ctx
    orch._revoked_mandates[_TASK_ID] = "用户撤销"

    run(orch._run_task_graph(ctx))

    assert orch.get_run_context(_TASK_ID) is None
    assert _TASK_ID not in orch._revoked_mandates


# ---------------------------------------------------------------------------
# 三、内部路由
# ---------------------------------------------------------------------------


def test_revoked_endpoint_marks_running_task(monkeypatch: pytest.MonkeyPatch) -> None:
    key = settings.internal_key.get_secret_value()
    if not key:
        monkeypatch.setattr(settings, "internal_key", SecretStr("unit-test-key"))
        key = "unit-test-key"

    orch._running_tasks[_TASK_ID] = _ctx()

    with TestClient(app) as client:
        response = client.post(
            f"/api/v1/tasks/{_TASK_ID}/mandate/revoked",
            json={"reason": "路由测试"},
            headers={"X-Internal-Key": key},
        )

    assert response.status_code == 200
    body = response.json()
    assert body["code"] == 200
    assert body["data"]["task_id"] == _TASK_ID
    assert body["data"]["notified"] is True
    assert orch._revoked_mandates.get(_TASK_ID) == "路由测试"


def test_revoked_endpoint_noop_when_not_running(monkeypatch: pytest.MonkeyPatch) -> None:
    key = settings.internal_key.get_secret_value()
    if not key:
        monkeypatch.setattr(settings, "internal_key", SecretStr("unit-test-key"))
        key = "unit-test-key"

    with TestClient(app) as client:
        response = client.post(
            f"/api/v1/tasks/{_TASK_ID}/mandate/revoked",
            headers={"X-Internal-Key": key},
        )

    assert response.status_code == 200
    assert orch._revoked_mandates == {}
