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
import time
from pathlib import Path
from typing import Any, Mapping

import pytest
from pydantic import SecretStr


@pytest.fixture(autouse=True)
def _no_external_services(monkeypatch: pytest.MonkeyPatch) -> None:
    """续跑路径会上报 checkpoint_resumed / 重建插话缓冲；单测不依赖真实 Java/Redis。"""
    from app.core import steer
    from app.services import semantic_events

    async def _noop(**kwargs: Any) -> bool:
        return True

    async def _ensure_run(task_id: int, **kwargs: Any) -> None:
        return None

    monkeypatch.setattr(semantic_events, "emit", _noop)
    monkeypatch.setattr(steer, "ensure_run", _ensure_run)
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
    def __init__(
        self,
        mandate_response: Any = None,
        mandate_error: BaseException | None = None,
    ) -> None:
        self.calls: list[dict[str, Any]] = []
        self.mandate_calls: list[tuple[int, int]] = []
        self.mandate_response = mandate_response
        self.mandate_error = mandate_error

    async def report_task_status(self, task_id: int, **kwargs: Any) -> dict[str, Any]:
        self.calls.append({"task_id": task_id, **kwargs})
        return {"code": 200, "message": "成功", "data": None}

    async def get_task_mandate(self, task_id: int, mandate_id: int) -> dict[str, Any]:
        self.mandate_calls.append((int(task_id), int(mandate_id)))
        if self.mandate_error is not None:
            raise self.mandate_error
        data = self.mandate_response
        if callable(data):
            data = data(task_id, mandate_id)
        if isinstance(data, BaseException):
            raise data
        if isinstance(data, Mapping):
            return dict(data)
        if data is None:
            return {}
        # 非 Mapping：模拟「Java 响应非法」，由调用方 fail-closed（不得静默放行）。
        return data  # type: ignore[return-value]


def _java_mandate(
    workspace: str | Path,
    *,
    policy_version: str = "pv-test",
    tools: list[str] | None = None,
    active: bool = True,
    **overrides: Any,
) -> dict[str, Any]:
    """R-12J 冻结响应的测试夹具（``data`` 字段）。"""
    data: dict[str, Any] = {
        "active": active,
        "revoked": not active,
        "policy_version": policy_version,
        "scope": {
            "workspace_path": str(workspace),
            "allowed_tools": list(tools if tools is not None else ["file_read"]),
        },
        "revoked_at": None if active else "2026-11-28T00:00:00Z",
    }
    data.update(overrides)
    return data


@pytest.fixture(autouse=True)
def _cleanup() -> None:
    orch._mandate_java_cache.clear()
    yield
    orch._mandate_java_cache.clear()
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
    fake = _FakeCallback(_java_mandate(AI_PYTHON_DIR))
    monkeypatch.setattr(
        "app.services.java_callback.get_java_callback_client", lambda: fake
    )

    canonical = run(orch._validate_mandate(_payload()))

    assert fake.calls == [], "合法 mandate 不应触发 error 回调"
    assert fake.mandate_calls == [(_TASK_ID, 1)]
    assert canonical == str(AI_PYTHON_DIR)


def test_validate_mandate_accepts_canonical_equivalent(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """V2-A2：`..`/尾分隔符/大小写变体按 realpath+normcase 视为同一工作区。"""
    workspace = tmp_path / "ws"
    workspace.mkdir()
    fake = _FakeCallback(_java_mandate(tmp_path / "ws" / ".." / "ws"))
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
    assert fake.mandate_calls == [(_TASK_ID, 1)]


def test_validate_mandate_rejects_blank_workspace(monkeypatch: pytest.MonkeyPatch) -> None:
    fake = _FakeCallback(_java_mandate(AI_PYTHON_DIR))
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
    assert fake.mandate_calls == [], "形状校验失败不应调用 Java"


# ---------------------------------------------------------------------------
# 一·B、R-12P：Java 复核 / 缓存 / fail-closed
# ---------------------------------------------------------------------------


def test_cache_ttl_is_within_10s() -> None:
    assert 0 < orch.MANDATE_JAVA_CACHE_TTL_SECONDS <= 10.0


def test_validate_mandate_uses_cache_within_ttl(monkeypatch: pytest.MonkeyPatch) -> None:
    fake = _FakeCallback(_java_mandate(AI_PYTHON_DIR))
    monkeypatch.setattr(
        "app.services.java_callback.get_java_callback_client", lambda: fake
    )

    assert run(orch._validate_mandate(_payload())) == str(AI_PYTHON_DIR)
    assert run(orch._validate_mandate(_payload())) == str(AI_PYTHON_DIR)

    assert fake.mandate_calls == [(_TASK_ID, 1)], "TTL 内只应查询一次 Java"
    assert fake.calls == []


def test_validate_mandate_cache_is_keyed_by_task(monkeypatch: pytest.MonkeyPatch) -> None:
    """缓存键含 task_id：不同任务即使 mandate_id 相同也不得复用结果。"""
    fake = _FakeCallback(lambda task_id, mandate_id: _java_mandate(AI_PYTHON_DIR))
    monkeypatch.setattr(
        "app.services.java_callback.get_java_callback_client", lambda: fake
    )
    other = _payload().model_copy(update={"task_id": _TASK_ID + 1})

    assert run(orch._validate_mandate(_payload())) == str(AI_PYTHON_DIR)
    assert run(orch._validate_mandate(other)) == str(AI_PYTHON_DIR)

    assert fake.mandate_calls == [(_TASK_ID, 1), (_TASK_ID + 1, 1)]


def test_validate_mandate_cache_expires_after_ttl(monkeypatch: pytest.MonkeyPatch) -> None:
    fake = _FakeCallback(_java_mandate(AI_PYTHON_DIR))
    monkeypatch.setattr(
        "app.services.java_callback.get_java_callback_client", lambda: fake
    )
    run(orch._validate_mandate(_payload()))

    key = (_TASK_ID, 1)
    stored_at, data = orch._mandate_java_cache[key]
    orch._mandate_java_cache[key] = (
        stored_at - orch.MANDATE_JAVA_CACHE_TTL_SECONDS - 1.0,
        data,
    )

    assert run(orch._validate_mandate(_payload())) == str(AI_PYTHON_DIR)
    assert fake.mandate_calls == [(_TASK_ID, 1), (_TASK_ID, 1)]


def test_validate_mandate_use_cache_false_forces_recheck(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    fake = _FakeCallback(_java_mandate(AI_PYTHON_DIR))
    monkeypatch.setattr(
        "app.services.java_callback.get_java_callback_client", lambda: fake
    )

    run(orch._validate_mandate(_payload()))
    run(orch._validate_mandate(_payload(), use_cache=False))

    assert fake.mandate_calls == [(_TASK_ID, 1), (_TASK_ID, 1)]


def test_validate_mandate_safety_point_bypass_sees_revocation(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """缓存 ≤10s 可接受，但安全点（use_cache=False）必须实时看到撤销。"""
    fake = _FakeCallback(_java_mandate(AI_PYTHON_DIR))
    monkeypatch.setattr(
        "app.services.java_callback.get_java_callback_client", lambda: fake
    )
    run(orch._validate_mandate(_payload()))

    fake.mandate_response = _java_mandate(AI_PYTHON_DIR, active=False)
    # TTL 内普通调用仍可用缓存（卡面允许 ≤10s 生效延迟）
    assert run(orch._validate_mandate(_payload())) == str(AI_PYTHON_DIR)
    # 安全点强制重查 → 立即 fail-closed
    with pytest.raises(ApiError) as excinfo:
        run(orch._validate_mandate(_payload(), use_cache=False))
    assert excinfo.value.code == ErrorCode.FORBIDDEN
    assert excinfo.value.http_status == 403


def test_validate_mandate_failure_is_not_cached(monkeypatch: pytest.MonkeyPatch) -> None:
    fake = _FakeCallback(mandate_error=TimeoutError("timeout"))
    monkeypatch.setattr(
        "app.services.java_callback.get_java_callback_client", lambda: fake
    )

    with pytest.raises(ApiError):
        run(orch._validate_mandate(_payload()))
    assert (_TASK_ID, 1) not in orch._mandate_java_cache, "失败结果不得缓存"

    fake.mandate_error = None
    fake.mandate_response = _java_mandate(AI_PYTHON_DIR)
    assert run(orch._validate_mandate(_payload())) == str(AI_PYTHON_DIR)
    assert fake.mandate_calls == [(_TASK_ID, 1), (_TASK_ID, 1)]
    assert orch._mandate_java_cache[(_TASK_ID, 1)][1]["active"] is True


@pytest.mark.parametrize(
    "error_factory",
    [
        lambda: ApiError(ErrorCode.INTERNAL_ERROR, "服务器内部错误", http_status=502),
        lambda: TimeoutError("2s timeout"),
        lambda: ConnectionError("network down"),
        lambda: RuntimeError("unexpected"),
    ],
    ids=["404/401/5xx", "timeout", "network", "unexpected"],
)
def test_validate_mandate_fail_closed_on_java_failures(
    monkeypatch: pytest.MonkeyPatch, error_factory
) -> None:
    fake = _FakeCallback(mandate_error=error_factory())
    monkeypatch.setattr(
        "app.services.java_callback.get_java_callback_client", lambda: fake
    )

    with pytest.raises(ApiError) as excinfo:
        run(orch._validate_mandate(_payload()))

    assert excinfo.value.code == ErrorCode.FORBIDDEN
    assert excinfo.value.http_status == 403
    assert fake.calls and fake.calls[0]["status"] == "error"
    assert fake.calls[0]["error_message"] == "任务授权无效或缺失"


@pytest.mark.parametrize(
    "data_factory",
    [
        lambda: _java_mandate(AI_PYTHON_DIR, active=False),
        lambda: {**_java_mandate(AI_PYTHON_DIR), "revoked": True},
        lambda: {**_java_mandate(AI_PYTHON_DIR), "active": "true"},
        lambda: {**_java_mandate(AI_PYTHON_DIR), "scope": None},
    ],
    ids=["inactive", "revoked", "active-not-bool", "scope-missing"],
)
def test_validate_mandate_rejects_inactive_or_bad_shape(
    monkeypatch: pytest.MonkeyPatch, data_factory
) -> None:
    fake = _FakeCallback(data_factory())
    monkeypatch.setattr(
        "app.services.java_callback.get_java_callback_client", lambda: fake
    )

    with pytest.raises(ApiError) as excinfo:
        run(orch._validate_mandate(_payload()))

    assert excinfo.value.code == ErrorCode.FORBIDDEN
    assert fake.calls and fake.calls[0]["status"] == "error"


def test_validate_mandate_rejects_java_workspace_mismatch(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    other = tmp_path / "other"
    other.mkdir()
    fake = _FakeCallback(_java_mandate(other))
    monkeypatch.setattr(
        "app.services.java_callback.get_java_callback_client", lambda: fake
    )

    with pytest.raises(ApiError) as excinfo:
        run(orch._validate_mandate(_payload()))

    assert excinfo.value.code == ErrorCode.FORBIDDEN


def test_validate_mandate_rejects_policy_version_mismatch(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    fake = _FakeCallback(_java_mandate(AI_PYTHON_DIR, policy_version="pv-forged"))
    monkeypatch.setattr(
        "app.services.java_callback.get_java_callback_client", lambda: fake
    )

    with pytest.raises(ApiError) as excinfo:
        run(orch._validate_mandate(_payload()))

    assert excinfo.value.code == ErrorCode.FORBIDDEN


def test_validate_mandate_rejects_tools_not_covered_by_java(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """伪造更宽的 allowed_tools（Java 只授权 file_read）→ 403。"""
    payload = _payload(
        mandate=TaskMandate(
            mandate_id=1,
            scope={
                "workspace_path": str(AI_PYTHON_DIR),
                "allowed_tools": ["file_read", "file_write"],
            },
            policy_version="pv-test",
        )
    )
    fake = _FakeCallback(_java_mandate(AI_PYTHON_DIR, tools=["file_read"]))
    monkeypatch.setattr(
        "app.services.java_callback.get_java_callback_client", lambda: fake
    )

    with pytest.raises(ApiError) as excinfo:
        run(orch._validate_mandate(payload))

    assert excinfo.value.code == ErrorCode.FORBIDDEN


def test_validate_mandate_allows_java_without_policy_version(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """契约：Java 返回 policy_version 时才比对；缺省不因此拒绝。"""
    data = _java_mandate(AI_PYTHON_DIR)
    data.pop("policy_version")
    fake = _FakeCallback(data)
    monkeypatch.setattr(
        "app.services.java_callback.get_java_callback_client", lambda: fake
    )

    assert run(orch._validate_mandate(_payload())) == str(AI_PYTHON_DIR)


# ---------------------------------------------------------------------------
# 一·C、get_task_mandate：内部端点 / 鉴权 / 2s 超时（真实 client 代码）
# ---------------------------------------------------------------------------


class _LowLevelResp:
    def __init__(self, status_code: int, payload: Any) -> None:
        self.status_code = status_code
        self._payload = payload

    def json(self) -> Any:
        if isinstance(self._payload, BaseException):
            raise self._payload
        return self._payload


class _LowLevelClient:
    def __init__(self, action: Any) -> None:
        self.action = action
        self.calls: list[dict[str, Any]] = []

    async def request(self, method: str, path: str, **kwargs: Any) -> Any:
        self.calls.append({"method": method, "path": path, **kwargs})
        if isinstance(self.action, BaseException):
            raise self.action
        return self.action


def _install_low_level_client(
    monkeypatch: pytest.MonkeyPatch, action: Any
) -> tuple[Any, _LowLevelClient, dict[str, Any]]:
    from app.services import java_callback as jc

    captured: dict[str, Any] = {}
    low = _LowLevelClient(action)

    def _factory(**kwargs: Any):
        captured.update(kwargs)
        return low

    monkeypatch.setattr(settings, "internal_key", SecretStr("unit-internal-key"))
    monkeypatch.setattr("app.core.http.internal_async_client", _factory)
    client = jc.JavaCallbackClient(base_url="http://java.test")
    return client, low, captured


def test_get_task_mandate_calls_internal_endpoint(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from app.services import java_callback as jc

    response = _LowLevelResp(
        200,
        {
            "code": 200,
            "message": "成功",
            "data": {
                "active": True,
                "revoked": False,
                "scope": {"workspace_path": "C:\\ws", "allowed_tools": ["file_read"]},
            },
        },
    )
    client, low, captured = _install_low_level_client(monkeypatch, response)

    data = run(client.get_task_mandate(11, 22))

    assert data["active"] is True
    assert low.calls == [
        {
            "method": "GET",
            "path": "/api/v1/internal/tasks/11/mandates/22",
            "timeout": jc.MANDATE_LOOKUP_TIMEOUT,
        }
    ]
    assert jc.MANDATE_LOOKUP_TIMEOUT == 2.0
    assert captured["headers"]["X-Internal-Key"] == "unit-internal-key"
    assert captured["base_url"] == "http://java.test"


@pytest.mark.parametrize("status", [401, 404, 500, 503])
def test_get_task_mandate_raises_on_non_2xx(
    monkeypatch: pytest.MonkeyPatch, status: int
) -> None:
    client, low, _ = _install_low_level_client(
        monkeypatch, _LowLevelResp(status, {"code": status, "message": "x", "data": None})
    )

    with pytest.raises(ApiError):
        run(client.get_task_mandate(1, 2))
    assert len(low.calls) == 1, "只读复核不得重试"


def test_get_task_mandate_raises_on_timeout(monkeypatch: pytest.MonkeyPatch) -> None:
    client, low, _ = _install_low_level_client(
        monkeypatch, TimeoutError("read timeout")
    )

    with pytest.raises(ApiError):
        run(client.get_task_mandate(1, 2))
    assert len(low.calls) == 1


def test_get_task_mandate_raises_on_business_code_or_missing_data(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    for payload in (
        {"code": 40401, "message": "资源不存在", "data": None},
        {"code": 200, "message": "成功", "data": None},
        {"code": 200, "message": "成功", "data": ["not-a-dict"]},
    ):
        client, _, _ = _install_low_level_client(
            monkeypatch, _LowLevelResp(200, payload)
        )
        with pytest.raises(ApiError):
            run(client.get_task_mandate(1, 2))


# ---------------------------------------------------------------------------
# 一·D、B25-02：resume/continue 安全点实时复核（绕过 10s 缓存，fail-closed）
# ---------------------------------------------------------------------------


async def _async_noop(*args: Any, **kwargs: Any) -> None:
    return None


def _resume_ctx(
    *,
    mandate_id: int = 5,
    policy_version: str = "pv-test",
    tools: list[str] | None = None,
) -> "orch.TaskRunContext":
    """待续跑 ctx：带 mandate 快照 + 真实工作区（复用 submit 时的校验结果）。"""
    return orch.TaskRunContext(
        task_id=_TASK_ID,
        agent_id=1,
        user_id=7,
        command_mode="plan",  # type: ignore[arg-type]
        workspace_path=str(AI_PYTHON_DIR),
        input_text="帮我看看目录",
        agent_config=AgentConfig(id=1, name="测试Agent"),
        session_id="session-v3p",
        run_id=_RUN_ID,
        waiting_confirmation=True,
        mandate_policy_version=policy_version,
        mandate_id=mandate_id,
        mandate_allowed_tools=list(tools if tools is not None else ["file_read"]),
    )


def _patch_resume_deps(
    monkeypatch: pytest.MonkeyPatch,
    *,
    graph_calls: list[Any],
    handled: dict[str, Any] | None = None,
) -> None:
    """隔离续跑链的外部依赖：图、心跳、面包屑、steer、错误收口。"""

    class _ResumeGraph:
        async def ainvoke(self, command: Any, config: Any = None) -> dict[str, Any]:
            graph_calls.append(command)
            return {"final_output": "续跑完成"}

    monkeypatch.setattr(orch, "_get_task_graph", lambda: _ResumeGraph())
    monkeypatch.setattr(orch, "_emit_checkpoint_resumed", _async_noop)
    monkeypatch.setattr(orch, "_start_run_heartbeat_for", lambda *a, **k: None)
    monkeypatch.setattr(orch, "_stop_run_heartbeat", lambda *a, **k: None)
    monkeypatch.setattr(orch, "_clear_ctx_breadcrumb", _async_noop)
    monkeypatch.setattr(orch, "_delete_task_thread_checkpoints", _async_noop)
    from app.core import steer as steer_module  # noqa: WPS433

    monkeypatch.setattr(steer_module, "ensure_run", _async_noop)
    monkeypatch.setattr(steer_module, "end_run", _async_noop)

    if handled is not None:

        async def _fake_handle_error(ctx: Any, exc: Exception) -> None:
            handled["exc"] = exc
            handled["ctx"] = ctx
            orch._running_tasks.pop(ctx.task_id, None)
            orch._task_handles.pop(ctx.task_id, None)

        monkeypatch.setattr(orch, "_handle_task_error", _fake_handle_error)


def test_resume_revalidates_mandate_before_graph(monkeypatch: pytest.MonkeyPatch) -> None:
    """有效 mandate：恢复前向 Java 实时复核一次，通过后照常 resume。"""
    fake = _FakeCallback(_java_mandate(AI_PYTHON_DIR))
    monkeypatch.setattr(
        "app.services.java_callback.get_java_callback_client", lambda: fake
    )
    call_graph: list[Any] = []
    handled: dict[str, Any] = {}
    _patch_resume_deps(monkeypatch, graph_calls=call_graph, handled=handled)
    ctx = _resume_ctx()
    orch._running_tasks[_TASK_ID] = ctx

    run(orch._resume_task_graph(ctx, decision={"confirmed": True}))

    assert fake.mandate_calls == [(_TASK_ID, 5)]
    assert len(call_graph) == 1, "复核通过后必须续跑图"
    assert handled == {}
    assert ctx.final_output == "续跑完成"
    assert _TASK_ID not in orch._running_tasks


def test_resume_bypasses_mandate_cache(monkeypatch: pytest.MonkeyPatch) -> None:
    """恢复点不吃 10s 缓存：TTL 内缓存为 active，Java 已 revoked 也必须立即拦截。"""
    # 预置一条 TTL 内「有效」缓存（模拟正常循环刚查过）
    orch._mandate_java_cache[(_TASK_ID, 5)] = (
        time.monotonic(),
        _java_mandate(AI_PYTHON_DIR),
    )
    fake = _FakeCallback(_java_mandate(AI_PYTHON_DIR, active=False))
    monkeypatch.setattr(
        "app.services.java_callback.get_java_callback_client", lambda: fake
    )
    call_graph: list[Any] = []
    handled: dict[str, Any] = {}
    _patch_resume_deps(monkeypatch, graph_calls=call_graph, handled=handled)
    ctx = _resume_ctx()
    orch._running_tasks[_TASK_ID] = ctx

    run(orch._resume_task_graph(ctx, decision={"confirmed": True}))

    assert fake.mandate_calls == [(_TASK_ID, 5)], "恢复点必须实时重查 Java"
    assert call_graph == [], "revoked 时不得执行/续跑图"
    assert isinstance(handled.get("exc"), orch.MandateRevokedError)
    # 恢复点不写缓存：预置条目保持不变（不因复核结果改写正常循环缓存）
    assert orch._mandate_java_cache[(_TASK_ID, 5)][1]["active"] is True


def test_resume_revoked_fails_closed(monkeypatch: pytest.MonkeyPatch) -> None:
    fake = _FakeCallback({**_java_mandate(AI_PYTHON_DIR), "revoked": True})
    monkeypatch.setattr(
        "app.services.java_callback.get_java_callback_client", lambda: fake
    )
    call_graph: list[Any] = []
    handled: dict[str, Any] = {}
    _patch_resume_deps(monkeypatch, graph_calls=call_graph, handled=handled)
    ctx = _resume_ctx()
    orch._running_tasks[_TASK_ID] = ctx

    run(orch._resume_task_graph(ctx, decision={"confirmed": True}))

    assert call_graph == []
    assert isinstance(handled.get("exc"), orch.MandateRevokedError)
    assert "撤销" in str(handled["exc"])
    assert _TASK_ID not in orch._running_tasks


@pytest.mark.parametrize(
    "mandate_error",
    [
        TimeoutError("2s timeout"),
        ConnectionError("network down"),
        ApiError(ErrorCode.INTERNAL_ERROR, "服务器内部错误", http_status=502),
        ValueError("invalid json"),
        RuntimeError("unexpected"),
    ],
    ids=["timeout", "network", "5xx", "bad-json", "unexpected"],
)
def test_resume_java_unavailable_fails_closed(
    monkeypatch: pytest.MonkeyPatch, mandate_error: BaseException
) -> None:
    """Java 不可用/超时/5xx/非法 JSON：不续跑图，走既有任务错误收口（可读错误）。"""
    fake = _FakeCallback(mandate_error=mandate_error)
    monkeypatch.setattr(
        "app.services.java_callback.get_java_callback_client", lambda: fake
    )
    call_graph: list[Any] = []
    handled: dict[str, Any] = {}
    _patch_resume_deps(monkeypatch, graph_calls=call_graph, handled=handled)
    ctx = _resume_ctx()
    orch._running_tasks[_TASK_ID] = ctx

    run(orch._resume_task_graph(ctx, decision={"confirmed": True}))

    assert fake.mandate_calls == [(_TASK_ID, 5)]
    assert call_graph == [], "复核不可用时不得执行工具/续跑"
    exc = handled.get("exc")
    assert isinstance(exc, ApiError)
    assert exc.http_status == 502
    assert "复核不可用" in str(exc)


def test_resume_non_mapping_response_fails_closed(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Java 返回非对象（非法 JSON 结构）→ fail-closed。"""
    fake = _FakeCallback(["not-a-dict"])
    monkeypatch.setattr(
        "app.services.java_callback.get_java_callback_client", lambda: fake
    )
    call_graph: list[Any] = []
    handled: dict[str, Any] = {}
    _patch_resume_deps(monkeypatch, graph_calls=call_graph, handled=handled)
    ctx = _resume_ctx()
    orch._running_tasks[_TASK_ID] = ctx

    run(orch._resume_task_graph(ctx, decision={"confirmed": True}))

    assert call_graph == []
    assert isinstance(handled.get("exc"), ApiError)
    assert handled["exc"].http_status == 502


@pytest.mark.parametrize(
    "data_factory",
    [
        lambda: _java_mandate(AI_PYTHON_DIR, policy_version="pv-forged"),
        lambda: _java_mandate(AI_PYTHON_DIR, tools=["file_read"]),
        lambda: {**_java_mandate(AI_PYTHON_DIR), "scope": None},
    ],
    ids=["policy-version", "tools-narrower", "scope-missing"],
)
def test_resume_rejects_forged_or_mismatched_mandate(
    monkeypatch: pytest.MonkeyPatch, data_factory
) -> None:
    """伪造/不一致（策略版本、工具集、scope）→ MandateRevokedError，不续跑。"""
    fake = _FakeCallback(data_factory())
    monkeypatch.setattr(
        "app.services.java_callback.get_java_callback_client", lambda: fake
    )
    call_graph: list[Any] = []
    handled: dict[str, Any] = {}
    _patch_resume_deps(monkeypatch, graph_calls=call_graph, handled=handled)
    # payload 记有 file_read+file_write；Java 只授权 file_read → 视为伪造更宽 allowlist
    ctx = _resume_ctx(tools=["file_read", "file_write"])
    orch._running_tasks[_TASK_ID] = ctx

    run(orch._resume_task_graph(ctx, decision={"confirmed": True}))

    assert call_graph == []
    assert isinstance(handled.get("exc"), orch.MandateRevokedError)


def test_resume_without_mandate_keeps_old_behavior(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """无 mandate 任务（supervisor/旧 ctx）：不访问 Java，续跑行为不变。"""
    fake = _FakeCallback(_java_mandate(AI_PYTHON_DIR))
    monkeypatch.setattr(
        "app.services.java_callback.get_java_callback_client", lambda: fake
    )
    call_graph: list[Any] = []
    handled: dict[str, Any] = {}
    _patch_resume_deps(monkeypatch, graph_calls=call_graph, handled=handled)
    ctx = _resume_ctx(mandate_id=0, policy_version="")
    ctx.mandate_allowed_tools = []
    orch._running_tasks[_TASK_ID] = ctx

    run(orch._resume_task_graph(ctx, decision={"confirmed": True}))

    assert fake.mandate_calls == [], "无 mandate 任务不得新增 Java 依赖"
    assert len(call_graph) == 1
    assert handled == {}


def test_resume_snapshot_missing_fails_closed(monkeypatch: pytest.MonkeyPatch) -> None:
    """有策略版本但缺 mandate_id（升级前旧面包屑）：无法复核 → 不续跑。"""
    fake = _FakeCallback(_java_mandate(AI_PYTHON_DIR))
    monkeypatch.setattr(
        "app.services.java_callback.get_java_callback_client", lambda: fake
    )
    call_graph: list[Any] = []
    handled: dict[str, Any] = {}
    _patch_resume_deps(monkeypatch, graph_calls=call_graph, handled=handled)
    ctx = _resume_ctx(mandate_id=0, policy_version="pv-test")
    orch._running_tasks[_TASK_ID] = ctx

    run(orch._resume_task_graph(ctx, decision={"confirmed": True}))

    assert fake.mandate_calls == []
    assert call_graph == []
    assert isinstance(handled.get("exc"), ApiError)
    assert handled["exc"].http_status == 502


def test_submit_user_input_resume_calls_realtime_mandate(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """/input 续跑入口 → ``_resume_task_graph`` 安全点：实时复核后继续。"""
    fake = _FakeCallback(_java_mandate(AI_PYTHON_DIR))
    monkeypatch.setattr(
        "app.services.java_callback.get_java_callback_client", lambda: fake
    )
    call_graph: list[Any] = []
    handled: dict[str, Any] = {}
    _patch_resume_deps(monkeypatch, graph_calls=call_graph, handled=handled)
    ctx = _resume_ctx()
    orch._running_tasks[_TASK_ID] = ctx

    async def _scenario() -> dict[str, Any]:
        result = await orch.submit_user_input(
            task_id=_TASK_ID, content="确认", input_type="text"
        )
        handle = orch._task_handles.get(_TASK_ID)
        if handle is not None:
            await handle
        return result

    result = run(_scenario())

    assert result["status"] == "confirmed"
    assert fake.mandate_calls == [(_TASK_ID, 5)]
    assert len(call_graph) == 1
    assert handled == {}


def test_plan_decision_resume_revalidates_mandate(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """/plan-decision 续跑入口同样经 ``_resume_task_graph`` 实时复核（revoked → 错误收口）。"""
    fake = _FakeCallback(_java_mandate(AI_PYTHON_DIR, active=False))
    monkeypatch.setattr(
        "app.services.java_callback.get_java_callback_client", lambda: fake
    )
    call_graph: list[Any] = []
    handled: dict[str, Any] = {}
    _patch_resume_deps(monkeypatch, graph_calls=call_graph, handled=handled)

    async def _noop_claim(*args: Any, **kwargs: Any) -> None:
        return None

    monkeypatch.setattr(orch, "_claim_plan_decision", _noop_claim)
    monkeypatch.setattr(orch, "_store_plan_decision_result", _async_noop)
    monkeypatch.setattr(orch, "_release_plan_decision", _async_noop)

    ctx = _resume_ctx()
    ctx.confirmed_plan_steps = [{"order": 1, "description": "读取 test.txt", "tool": "file_read"}]
    ctx.plan_hash = "hash-b25"
    orch._running_tasks[_TASK_ID] = ctx

    async def _scenario() -> dict[str, Any]:
        result = await orch.submit_plan_decision(
            task_id=_TASK_ID, decision="approve", session_id="session-v3p"
        )
        handle = orch._task_handles.get(_TASK_ID)
        if handle is not None:
            await handle
        return result

    result = run(_scenario())

    assert result["status"] == "executing"
    assert fake.mandate_calls == [(_TASK_ID, 5)]
    assert call_graph == []
    assert isinstance(handled.get("exc"), orch.MandateRevokedError)


def test_clarify_resume_revalidates_mandate(monkeypatch: pytest.MonkeyPatch) -> None:
    """/clarify → ``resume_task_graph_for_clarify`` → 安全点实时复核（revoked → 不续跑）。"""
    fake = _FakeCallback(_java_mandate(AI_PYTHON_DIR, active=False))
    monkeypatch.setattr(
        "app.services.java_callback.get_java_callback_client", lambda: fake
    )
    call_graph: list[Any] = []
    handled: dict[str, Any] = {}
    _patch_resume_deps(monkeypatch, graph_calls=call_graph, handled=handled)
    ctx = _resume_ctx()
    ctx.waiting_confirmation = False
    ctx.waiting_clarify = True
    orch._running_tasks[_TASK_ID] = ctx

    run(
        orch.resume_task_graph_for_clarify(
            _TASK_ID,
            {"resumeToken": "clr-b25", "status": "awaiting_input"},
        )
    )

    assert fake.calls and fake.calls[0]["status"] == "executing"
    assert fake.mandate_calls == [(_TASK_ID, 5)]
    assert call_graph == []
    assert isinstance(handled.get("exc"), orch.MandateRevokedError)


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
