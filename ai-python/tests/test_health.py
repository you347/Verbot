"""本文件用途
------------
Verbot Python 服务的基础健康检查与硬约束回归测试。

依据契约
--------
- ``doc/多Agent执行计划.md`` §1.4（每个工程「拿到就能跑」：健康检查接口齐全）、
  ``doc/电子规划/p1/P1落地设计.md`` §九（统一响应体与错误码）、``contracts/ws/events.md``（WS 事件字段）、
  ``contracts/ws/events.md`` §2（WebSocket 校验 Origin + JWT）、``doc/安全沙箱设计.md`` §3.4（P0/P1 禁用 shell_exec / code_exec，ADR D15）
- ``contracts/openapi/python-internal.yaml``（内部接口鉴权 X-Internal-Key）
- 根 ``README.md``：FastAPI 探活地址为 ``http://localhost:8000/health``

运行方式
--------
    conda activate verbot
    cd ai-python
    python -m pytest tests/test_health.py -v

依赖：``pytest`` 与 ``httpx``（TestClient 需要），见 ai-python/requirements.txt。
"""

from __future__ import annotations

import base64
import hashlib
import hmac
import json
import re
import sys
import time
from pathlib import Path
from typing import Callable

import pytest

# 保证无论从哪个目录运行 pytest，都能 import app 包
AI_PYTHON_DIR = Path(__file__).resolve().parents[1]
if str(AI_PYTHON_DIR) not in sys.path:
    sys.path.insert(0, str(AI_PYTHON_DIR))

from fastapi.testclient import TestClient  # noqa: E402

from app.core.config import settings  # noqa: E402
from app.main import app  # noqa: E402
from app.routers.ws import is_origin_allowed, validate_token, WsAuthError  # noqa: E402
from app.safety.sandbox_guard import (  # noqa: E402
    PHASE_GATE_MESSAGE,
    ToolBlockedError,
    guard_tool_call,
    is_path_allowed,
    is_tool_blocked,
    resolve_safe_path,
)
from app.schemas.ws_events import (  # noqa: E402
    HEARTBEAT_INTERVAL_SECONDS,
    build_agent_status,
    build_conversation_message,
    build_notification,
    build_plan_review,
    build_task_progress,
    build_tts_request,
)

TIMESTAMP_PATTERN = re.compile(r"^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}\.\d{3}Z$")


# ---------------------------------------------------------------------------
# HTTP：健康检查 + 统一响应体
# ---------------------------------------------------------------------------


class TestHealth:
    """``GET /health`` 与统一响应体。"""

    @pytest.fixture(autouse=True)
    def _stub_skill_binding_query(self, monkeypatch: pytest.MonkeyPatch) -> None:
        """R-13：``/health`` 会读 skills 表，单测统一 stub，避免连接真实 MySQL。"""
        import app.main as main_module
        from app.tools.registry import expected_skill_codes

        monkeypatch.setattr(
            main_module,
            "_load_skill_codes_sync",
            lambda: list(expected_skill_codes()),
        )

    def test_health_returns_unified_body(self) -> None:
        with TestClient(app) as client:
            response = client.get("/health")

        assert response.status_code == 200
        body = response.json()
        # 统一响应体：{ code, message, data }（doc/电子规划/p1/P1落地设计.md §九）
        assert set(body.keys()) == {"code", "message", "data"}
        assert body["code"] == 200
        # 2026-12-21 诊断面收敛：公开 /health 仅返回最小探活字段
        assert body["data"] == {"service": "verbot-ai-python", "status": "ok"}

    def test_health_diagnostics_loopback_keeps_details(self) -> None:
        with TestClient(app) as client:
            response = client.get("/health/diagnostics")

        assert response.status_code == 200
        data = response.json()["data"]
        assert data["status"] == "ok"
        assert data["websocket_endpoint"] == "/ws/agent_status"
        # R-13 additive：差集为 [] 表示 skills 与 registry 一致
        assert data["tool_binding_gaps"] == []

    def test_health_diagnostics_non_loopback_hidden(self) -> None:
        try:
            client = TestClient(app, client=("203.0.113.9", 12345))
        except TypeError:
            pytest.skip("当前 Starlette TestClient 不支持自定义 client 地址")
        with client:
            response = client.get("/health/diagnostics")
        assert response.status_code == 404

    def test_openapi_schema_is_served_when_explicitly_enabled(self, monkeypatch: pytest.MonkeyPatch) -> None:
        """P1（M-03）：文档端点默认关闭；显式打开时才对外提供 OpenAPI 契约。"""
        from app.main import create_app

        monkeypatch.setattr(settings, "api_docs_enabled", True)
        fresh_app = create_app()
        with TestClient(fresh_app) as client:
            response = client.get("/openapi.json")
        assert response.status_code == 200
        assert response.json()["info"]["title"] == "Verbot Python Internal API"

    def test_openapi_and_docs_are_hidden_by_default(self) -> None:
        """P1（M-03）：默认不暴露 /openapi.json、/docs、/redoc。"""
        with TestClient(app) as client:
            assert client.get("/openapi.json").status_code == 404
            assert client.get("/docs").status_code == 404
            assert client.get("/redoc").status_code == 404

    def test_unknown_path_uses_unified_error_body(self) -> None:
        with TestClient(app) as client:
            response = client.get("/no-such-endpoint")

        assert response.status_code == 404
        body = response.json()
        assert body["code"] == 40401
        assert set(body.keys()) == {"code", "message", "data"}


class TestHealthToolBindingGaps:
    """R-13：``/health`` additive ``tool_binding_gaps``（mock 查询，不连真库）。"""

    @staticmethod
    def _health_data(monkeypatch: pytest.MonkeyPatch, loader: Callable[[], list[str]]) -> dict:
        import app.main as main_module

        monkeypatch.setattr(main_module, "_load_skill_codes_sync", loader)
        with TestClient(app) as client:
            response = client.get("/health/diagnostics")
        assert response.status_code == 200
        return response.json()["data"]

    def test_gaps_empty_when_complete_and_listed_when_missing(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """查询返回全部 code → ``[]``；缺 2 条 → 升序差集（仅告警，不阻断）。"""
        from app.tools.registry import expected_skill_codes

        data = self._health_data(monkeypatch, lambda: list(expected_skill_codes()))
        assert data["tool_binding_gaps"] == []

        missing = ["office_docx_write", "daymind_query_schedule"]
        present = [code for code in expected_skill_codes() if code not in missing]
        data = self._health_data(monkeypatch, lambda: present)
        assert data["tool_binding_gaps"] == sorted(missing)
        assert data["status"] == "ok"

    def test_db_error_degrades_to_none_without_blocking_health(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """DB 异常 → 字段为 ``None``，``/health`` 仍 200 + status=ok。"""

        def _boom() -> list[str]:
            raise RuntimeError("db down")

        data = self._health_data(monkeypatch, _boom)
        assert data["tool_binding_gaps"] is None
        assert data["status"] == "ok"


# ---------------------------------------------------------------------------
# HTTP：内部接口 X-Internal-Key 鉴权
# ---------------------------------------------------------------------------


class TestInternalKeyGuard:
    """内部接口鉴权通道（doc/电子规划/p1/P1落地设计.md §九：与用户侧 JWT 通道彻底分离）。"""

    _EXECUTE_BODY = {
        "task_id": 42,
        "agent_id": 1,
        "user_id": 1,
        "session_id": "sess-42",
        "run_id": "run-health-test",
        "agent_config": {"id": 1, "name": "测试Agent"},
        "input_text": "帮我检索文件",
        "command_mode": "goal",
        "workspace_path": "C:/tmp/verbot-ws",
        "mandate": {
            "mandate_id": 1,
            "scope": {
                "workspace_path": "C:/tmp/verbot-ws",
                "allowed_tools": ["file_search"],
            },
            "policy_version": "pv-health-test",
        },
    }

    @pytest.fixture(autouse=True)
    def _reset_key_domains(self, monkeypatch: pytest.MonkeyPatch) -> None:
        """默认置空两把域钥匙：走 ``internal_key`` 回退（兼容旧部署语义）。"""
        from pydantic import SecretStr

        monkeypatch.setattr(settings, "internal_task_key", SecretStr(""))
        monkeypatch.setattr(settings, "internal_callback_key", SecretStr(""))

    def test_missing_internal_key_is_forbidden(self, monkeypatch: pytest.MonkeyPatch) -> None:
        from pydantic import SecretStr

        monkeypatch.setattr(settings, "internal_key", SecretStr("unit-test-key"))
        with TestClient(app) as client:
            response = client.post("/api/v1/tasks/execute", json=self._EXECUTE_BODY)

        assert response.status_code == 403
        assert response.json()["code"] == 40301

    def test_wrong_internal_key_is_forbidden(self, monkeypatch: pytest.MonkeyPatch) -> None:
        from pydantic import SecretStr

        monkeypatch.setattr(settings, "internal_key", SecretStr("unit-test-key"))
        with TestClient(app) as client:
            response = client.post(
                "/api/v1/tasks/execute",
                json=self._EXECUTE_BODY,
                headers={"X-Internal-Key": "wrong-key"},
            )

        assert response.status_code == 403
        assert response.json()["code"] == 40301

    def test_public_source_is_forbidden_even_with_valid_key(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """P1（M-04）：来源不是回环/私网时，密钥正确也不放行。"""
        from pydantic import SecretStr

        monkeypatch.setattr(settings, "internal_key", SecretStr("unit-test-key"))
        monkeypatch.setattr(settings, "internal_allow_private_network", True)
        with TestClient(app, client=("203.0.113.9", 40000)) as client:
            response = client.post(
                "/api/v1/tasks/execute",
                json=self._EXECUTE_BODY,
                headers={"X-Internal-Key": "unit-test-key"},
            )

        assert response.status_code == 403
        assert response.json()["code"] == 40301

    def _configure_domain_keys(self, monkeypatch: pytest.MonkeyPatch) -> None:
        from pydantic import SecretStr

        monkeypatch.setattr(settings, "internal_key", SecretStr("main-key"))
        monkeypatch.setattr(settings, "internal_task_key", SecretStr("task-key"))
        monkeypatch.setattr(settings, "internal_callback_key", SecretStr("callback-key"))

    def test_task_key_cannot_call_callback_channel(self, monkeypatch: pytest.MonkeyPatch) -> None:
        """M-04 密钥分域：任务钥匙不能调记忆检索等回调域端点，主钥也不再万能。"""
        self._configure_domain_keys(monkeypatch)
        with TestClient(app) as client:
            by_task = client.post(
                "/api/v1/memories/search",
                json={},
                headers={"X-Internal-Key": "task-key"},
            )
            by_main = client.post(
                "/api/v1/memories/search",
                json={},
                headers={"X-Internal-Key": "main-key"},
            )

        assert by_task.status_code == 403
        assert by_main.status_code == 403

    def test_callback_key_cannot_call_task_channel(self, monkeypatch: pytest.MonkeyPatch) -> None:
        """M-04 密钥分域：回调钥匙不能下发任务执行，主钥同样被拒。"""
        self._configure_domain_keys(monkeypatch)
        with TestClient(app) as client:
            by_callback = client.post(
                "/api/v1/tasks/execute",
                json=self._EXECUTE_BODY,
                headers={"X-Internal-Key": "callback-key"},
            )
            by_main = client.post(
                "/api/v1/tasks/execute",
                json=self._EXECUTE_BODY,
                headers={"X-Internal-Key": "main-key"},
            )

        assert by_callback.status_code == 403
        assert by_main.status_code == 403

    def test_callback_key_passes_callback_channel(self, monkeypatch: pytest.MonkeyPatch) -> None:
        """回调钥匙可进入回调域：空请求体触发 400（参数校验），说明鉴权已通过。"""
        self._configure_domain_keys(monkeypatch)
        with TestClient(app) as client:
            response = client.post(
                "/api/v1/memories/search",
                json={},
                headers={"X-Internal-Key": "callback-key"},
            )

        assert response.status_code == 400

    def test_domain_keys_fall_back_to_main_key(self, monkeypatch: pytest.MonkeyPatch) -> None:
        """未配置域钥匙时回退主钥：旧部署（只有 INTERNAL_KEY）行为不变。"""
        from pydantic import SecretStr

        monkeypatch.setattr(settings, "internal_key", SecretStr("unit-test-key"))
        with TestClient(app) as client:
            # 空请求体必然 400（统一响应体把参数校验映射为 400）：
            # 能走到参数校验，说明鉴权（回退主钥）已通过。
            task_resp = client.post(
                "/api/v1/tasks/execute",
                json={},
                headers={"X-Internal-Key": "unit-test-key"},
            )
            callback_resp = client.post(
                "/api/v1/memories/search",
                json={},
                headers={"X-Internal-Key": "unit-test-key"},
            )

        assert task_resp.status_code == 400
        assert callback_resp.status_code == 400

    def test_valid_key_reaches_orchestrator_and_returns_running(
        self, monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
        """鉴权通过后进入编排器：P1 已实现 submit_task → HTTP 200 + status=running。

        P1 编码（2026-10-06）：orchestrator.submit_task 已实现，不再抛 501。
        图执行（_run_task_graph）依赖 Redis/LLM/Java 回调，单测里 mock 为 no-op。

        V2-A2：mandate workspace 必须是真实存在的绝对目录，使用 pytest tmp_path。
        """
        from pydantic import SecretStr

        # noqa: E402 - mock 图执行，避免依赖 Redis/LLM/Java
        import app.core.orchestrator as orch_module

        async def _noop(_ctx):
            return None

        async def _noop_mandate(_payload) -> str:
            # R-12P：真实 Java 复核由 test_mandate_enforcement.py 覆盖；
            # 本用例只验证内部 key 鉴权 → 编排器 → HTTP 200 路由。
            return str(tmp_path)

        body = dict(self._EXECUTE_BODY)
        body["workspace_path"] = str(tmp_path)
        body["mandate"] = {
            **self._EXECUTE_BODY["mandate"],
            "scope": {
                **self._EXECUTE_BODY["mandate"]["scope"],
                "workspace_path": str(tmp_path),
            },
        }

        monkeypatch.setattr(orch_module, "_run_task_graph", _noop)
        monkeypatch.setattr(orch_module, "_validate_mandate", _noop_mandate)
        monkeypatch.setattr(settings, "internal_key", SecretStr("unit-test-key"))
        with TestClient(app) as client:
            response = client.post(
                "/api/v1/tasks/execute",
                json=body,
                headers={"X-Internal-Key": "unit-test-key"},
            )

        assert response.status_code == 200
        body = response.json()
        assert body["code"] == 200
        assert body["data"]["task_id"] == 42
        assert body["data"]["status"] == "running"
        # 清理进程内任务表
        orch_module._running_tasks.pop(42, None)


# ---------------------------------------------------------------------------
# WebSocket：token 查询参数校验 + Origin 校验（纯函数，确定性最高）
# ---------------------------------------------------------------------------


def _b64url(raw: bytes) -> str:
    return base64.urlsafe_b64encode(raw).rstrip(b"=").decode("ascii")


def _sign(header_segment: str, payload_segment: str) -> str:
    """用真实的 ``JWT_SECRET`` 对 HS256 载荷签名（对齐 ws.py 的 fail-closed 契约）。"""
    signing_input = f"{header_segment}.{payload_segment}".encode("ascii")
    digest = hmac.new(
        settings.require_jwt_secret().encode("utf-8"),
        signing_input,
        hashlib.sha256,
    ).digest()
    return _b64url(digest)


def _make_jwt(payload: dict, *, header: dict | None = None) -> str:
    head = _b64url(json.dumps(header or {"alg": "HS256", "typ": "JWT"}).encode())
    body = _b64url(json.dumps(payload).encode())
    return f"{head}.{body}.{_sign(head, body)}"


class TestWsTokenValidation:
    """token 查询参数校验（contracts/ws/events.md §2）。"""

    def test_missing_token_rejected(self) -> None:
        with pytest.raises(WsAuthError):
            validate_token(None)

    def test_blank_token_rejected(self) -> None:
        with pytest.raises(WsAuthError):
            validate_token("   ")

    def test_malformed_token_rejected(self) -> None:
        with pytest.raises(WsAuthError):
            validate_token("not-a-jwt")

    def test_expired_token_rejected(self) -> None:
        token = _make_jwt({"user_id": 7, "exp": int(time.time()) - 60})
        with pytest.raises(WsAuthError):
            validate_token(token)

    def test_token_without_identity_rejected(self) -> None:
        token = _make_jwt({"exp": int(time.time()) + 3600})
        with pytest.raises(WsAuthError):
            validate_token(token)

    def test_valid_token_yields_user_id(self) -> None:
        token = _make_jwt({"user_id": 88, "exp": int(time.time()) + 3600})
        identity = validate_token(token)
        assert identity.user_id == 88

    def test_alternate_identity_claims_supported(self) -> None:
        token = _make_jwt({"sub": "99", "exp": int(time.time()) + 3600})
        assert validate_token(token).user_id == 99

    def test_tampered_signature_rejected(self) -> None:
        """签名被篡改（或非真实签名）时必须拒绝——T7 起 ws.py 为 fail-closed。"""
        token = _make_jwt({"user_id": 88, "exp": int(time.time()) + 3600})
        head, body, _ = token.split(".")
        forged = f"{head}.{body}.{_b64url(b'forged-signature')}"
        with pytest.raises(WsAuthError):
            validate_token(forged)

    def test_unsigned_legacy_token_rejected(self) -> None:
        """T7 之前测试用的「未验签名」占位签名字段必须被拒。"""
        head = _b64url(json.dumps({"alg": "HS256", "typ": "JWT"}).encode())
        body = _b64url(json.dumps({"user_id": 88, "exp": int(time.time()) + 3600}).encode())
        legacy = f"{head}.{body}.{_b64url(b'signature-not-verified-in-p0')}"
        with pytest.raises(WsAuthError):
            validate_token(legacy)


class TestWsOriginValidation:
    """Origin 头校验（防 CSWSH，contracts/ws/events.md §2）。"""

    def test_allowed_origin_accepted(self) -> None:
        assert is_origin_allowed("http://localhost:5175") is True
        assert is_origin_allowed("http://127.0.0.1:5175") is True

    def test_disallowed_origin_rejected(self) -> None:
        assert is_origin_allowed("http://evil.example.com") is False

    def test_missing_origin_rejected_by_default(self) -> None:
        # 浏览器发起 WS 一定带 Origin，故默认不放行缺失 Origin 的连接
        assert is_origin_allowed(None) is False

    def test_missing_origin_can_be_opted_in(self, monkeypatch: pytest.MonkeyPatch) -> None:
        monkeypatch.setenv("WS_ALLOW_MISSING_ORIGIN", "true")
        assert is_origin_allowed(None) is True

    def test_custom_origin_allowlist(self, monkeypatch: pytest.MonkeyPatch) -> None:
        monkeypatch.setenv("WS_ALLOWED_ORIGINS", "http://localhost:4300")
        assert is_origin_allowed("http://localhost:4300") is True
        assert is_origin_allowed("http://localhost:5175") is False


class TestWsEndpointIntegration:
    """``/ws/agent_status`` 端点接线：合法连接可建立，非法连接被拒。"""

    def test_valid_token_and_origin_connects(self, monkeypatch: pytest.MonkeyPatch) -> None:
        # V2-A6：旧 ?token= 仅迁移开关显式打开时放行
        monkeypatch.setattr(settings, "ws_allow_jwt_query", True)
        token = _make_jwt({"user_id": 1, "exp": int(time.time()) + 3600})
        with TestClient(app) as client:
            with client.websocket_connect(
                f"/ws/agent_status?token={token}",
                headers={"Origin": "http://localhost:5175"},
            ) as websocket:
                # 连接已建立：回复一次 pong（契约要求客户端回 pong）
                websocket.send_json({"type": "pong"})

    def test_disallowed_origin_is_rejected(self) -> None:
        token = _make_jwt({"user_id": 1, "exp": int(time.time()) + 3600})
        with TestClient(app) as client:
            with pytest.raises(Exception):
                with client.websocket_connect(
                    f"/ws/agent_status?token={token}",
                    headers={"Origin": "http://evil.example.com"},
                ) as websocket:
                    websocket.receive_text()

    def test_missing_token_is_rejected(self) -> None:
        with TestClient(app) as client:
            with pytest.raises(Exception):
                with client.websocket_connect(
                    "/ws/agent_status",
                    headers={"Origin": "http://localhost:5175"},
                ) as websocket:
                    websocket.receive_text()


# ---------------------------------------------------------------------------
# WebSocket：事件字段严格对齐 contracts/ws/events.md
# ---------------------------------------------------------------------------


class TestWsEventShape:
    """6 个事件的字段集合必须与 contracts/ws/events.md §5 逐字一致。"""

    def _envelope(self, message: dict) -> dict:
        # V2-A3：信封 additive 增加 event_id/seq/stream_id/run_id/task_id，
        # 旧三字段 type/timestamp/data 仍必须存在且语义不变。
        assert {"type", "timestamp", "data"} <= set(message.keys())
        assert set(message.keys()) == {
            "type",
            "timestamp",
            "data",
            "event_id",
            "seq",
            "stream_id",
            "run_id",
            "task_id",
        }
        assert TIMESTAMP_PATTERN.match(message["timestamp"]), message["timestamp"]
        return message

    def test_agent_status_fields(self) -> None:
        msg = self._envelope(
            build_agent_status(
                agent_id=1, agent_name="百炼助手", status="running", task_id=42, message="执行中"
            )
        )
        assert msg["type"] == "agent_status"
        assert set(msg["data"].keys()) == {"agent_id", "agent_name", "status", "task_id", "message"}

    def test_task_progress_fields(self) -> None:
        msg = self._envelope(
            build_task_progress(
                task_id=42,
                agent_id=1,
                step_order=2,
                total_steps=5,
                progress=40,
                step_description="搜索中",
                tool_used="file_search",
            )
        )
        assert msg["type"] == "task_progress"
        assert set(msg["data"].keys()) == {
            "task_id",
            "agent_id",
            "step_order",
            "total_steps",
            "progress",
            "step_description",
            "tool_used",
            "step_type",
            "parent_step_id",
            "tags",
        }

    def test_conversation_message_fields(self) -> None:
        msg = self._envelope(
            build_conversation_message(
                session_id="sess-42",
                task_id=42,
                agent_id=1,
                role="assistant",
                content="done",
                metadata={"tool_name": "file_read"},
            )
        )
        assert msg["type"] == "conversation_message"
        assert set(msg["data"].keys()) == {
            "session_id",
            "task_id",
            "agent_id",
            "role",
            "content",
            "metadata",
        }

    def test_notification_fields(self) -> None:
        msg = self._envelope(
            build_notification(
                notification_type="agent_error",
                agent_id=1,
                agent_name="百炼助手",
                title="错误",
                content="权限不足",
                priority="high",
            )
        )
        assert msg["type"] == "notification"
        assert set(msg["data"].keys()) == {
            "notification_type",
            "agent_id",
            "agent_name",
            "title",
            "content",
            "priority",
        }

    def test_plan_review_fields(self) -> None:
        msg = self._envelope(
            build_plan_review(
                task_id=42,
                agent_id=1,
                steps=[{"order": 1, "description": "搜索文件", "tool": "file_search"}],
            )
        )
        assert msg["type"] == "plan_review"
        # R-02 additive：plan_hash/plan_version 缺省为 null（旧调用方结构不变）
        assert set(msg["data"].keys()) == {
            "task_id",
            "agent_id",
            "steps",
            "plan_hash",
            "plan_version",
            "readonly",
        }
        assert msg["data"]["readonly"] is False

    def test_plan_review_readonly_preview(self) -> None:
        msg = self._envelope(
            build_plan_review(
                task_id=42,
                agent_id=1,
                steps=[{"order": 1, "description": "只读调研", "tool": "file_read"}],
                readonly=True,
            )
        )
        assert msg["data"]["readonly"] is True
        assert msg["data"]["plan_hash"] is None
        assert msg["data"]["plan_version"] is None
        assert set(msg["data"]["steps"][0].keys()) == {"order", "description", "tool"}

    def test_tts_request_fields(self) -> None:
        msg = self._envelope(
            build_tts_request(
                agent_id=1, text="搜索完成", session_id="sess-42", scene="done"
            )
        )
        assert msg["type"] == "tts_request"
        assert set(msg["data"].keys()) == {"agent_id", "text", "session_id", "scene"}

    def test_heartbeat_interval_matches_contract(self) -> None:
        # contracts/ws/events.md §2：心跳 30 秒
        assert HEARTBEAT_INTERVAL_SECONDS == 30


# ---------------------------------------------------------------------------
# 安全基线：P0/P1 禁用 shell_exec / code_exec + 路径白名单
# ---------------------------------------------------------------------------


class TestSandboxGuard:
    """doc/安全沙箱设计.md §3.4（ADR D15）：P0/P1 禁用 shell_exec / code_exec，调用即返回「P2 阶段开放」。"""

    @pytest.mark.parametrize("tool", ["shell_exec", "code_exec"])
    def test_blocked_tools_are_flagged(self, tool: str) -> None:
        assert is_tool_blocked(tool) is True

    @pytest.mark.parametrize("tool", ["shell_exec", "code_exec"])
    def test_blocked_tools_raise_phase_gate_message(self, tool: str) -> None:
        with pytest.raises(ToolBlockedError) as exc_info:
            guard_tool_call(tool)
        assert exc_info.value.message == PHASE_GATE_MESSAGE
        assert exc_info.value.code == 40301

    def test_safe_tool_passes_guard(self) -> None:
        assert is_tool_blocked("file_read") is False
        guard_tool_call("file_read")  # 不抛异常即通过

    def test_path_outside_allowlist_rejected(self) -> None:
        assert is_path_allowed(str(AI_PYTHON_DIR.parent / "somewhere-else"), [AI_PYTHON_DIR]) is False

    def test_path_traversal_rejected(self) -> None:
        # 试图用 .. 逃出白名单根目录
        with pytest.raises(Exception):
            resolve_safe_path(AI_PYTHON_DIR / ".." / ".." / "Windows" / "System32", extra_roots=[AI_PYTHON_DIR])

    def test_path_inside_allowlist_accepted(self) -> None:
        target = AI_PYTHON_DIR / "requirements.txt"
        resolved = resolve_safe_path(target, extra_roots=[AI_PYTHON_DIR])
        assert resolved == target.resolve()


# ---------------------------------------------------------------------------
# 工具注册表：被禁工具不得出现在可用清单中
# ---------------------------------------------------------------------------


class TestToolRegistry:
    def test_blocked_tools_not_enabled(self) -> None:
        from app.tools.registry import get_tool_registry

        enabled_codes = {spec.code for spec in get_tool_registry().list_enabled()}
        assert "shell_exec" not in enabled_codes
        assert "code_exec" not in enabled_codes

    def test_assert_invokable_rejects_blocked_tool(self) -> None:
        from app.tools.registry import get_tool_registry

        with pytest.raises(ToolBlockedError):
            get_tool_registry().assert_invokable("code_exec")

    def test_catalog_is_snake_case(self) -> None:
        from app.tools.registry import get_tool_registry

        catalog = get_tool_registry().to_catalog()
        assert catalog, "内置工具清单不应为空"
        for item in catalog:
            assert "skill_code" in item and "requires_sandbox" in item