r"""本文件用途
------------
T2（P1 Wave 1）ASR 双通道单测：云端通道（dashscope ``Recognition``）+ 本地通道
（SenseVoice-Small 独立 HTTP 服务，D40）+ 主通道自动切换 + voice.py 的 JWT 鉴权。

约定
----
- **全程 mock**：monkeypatch ``dashscope.audio.asr.Recognition`` / ``RecognitionCallback``
  与 ``httpx.AsyncClient``，**不发任何真实网络请求、不消耗百炼额度**。
- 用 ``asyncio.run`` 驱动协程，不依赖 pytest-asyncio。
- 断言覆盖 T2 卡【动作】第 9 步「云端 / 本地 / 切换」三类场景，并静态断言
  ``asr.py`` 未导入 faster-whisper / funasr / torch / modelscope / openai。

运行方式
--------
    & "...\micromamba.exe" run -p "C:\Users\Lenovo\.conda\envs\verbot" python -m pytest tests/test_voice_asr.py -v
"""

from __future__ import annotations

import ast
import asyncio
import base64
import hashlib
import hmac
import json
import sys
import time
from pathlib import Path
from typing import Any, Optional

import pytest
from pydantic import SecretStr

AI_PYTHON_DIR = Path(__file__).resolve().parents[1]
if str(AI_PYTHON_DIR) not in sys.path:
    sys.path.insert(0, str(AI_PYTHON_DIR))

import httpx  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402

from app.core.config import settings  # noqa: E402
from app.main import app  # noqa: E402
from app.schemas.common import ApiError, ErrorCode  # noqa: E402
from app.schemas.voice import VoiceAsrRequest  # noqa: E402
from app.services import asr  # noqa: E402
from app.routers.voice import require_jwt_user  # noqa: E402


# ---------------------------------------------------------------------------
# 云端通道假件（mock dashscope.audio.asr）
# ---------------------------------------------------------------------------

_CLOUD: dict[str, Any] = {}


class InvalidParameter(Exception):
    """模拟百炼的 InvalidParameter（类名即被 ``_translate_cloud_error`` 识别）。"""


class _FakeSentence:
    def __init__(self, sentence: dict) -> None:
        self._sentence = sentence

    def get_sentence(self) -> dict:
        return self._sentence


class _FakeRecognitionCallback:
    """``RecognitionCallback`` 的假基类（被测代码会子类化它）。"""

    def on_open(self) -> None:  # noqa: D401
        return None

    def on_complete(self) -> None:  # noqa: D401
        return None

    def on_close(self) -> None:  # noqa: D401
        return None

    def on_error(self, result: Any) -> None:  # noqa: D401
        return None

    def on_event(self, result: Any) -> None:  # noqa: D401
        return None


class _FakeRecognition:
    """``dashscope.audio.asr.Recognition`` 的假件。"""

    def __init__(self, **kwargs: Any) -> None:
        _CLOUD["init_kwargs"] = kwargs
        self._callback = kwargs.get("callback")
        self.frames: list[bytes] = []

    def start(self) -> None:
        error = _CLOUD.get("start_error")
        if error is not None:
            raise error

    def send_audio_frame(self, buffer: bytes) -> None:
        self.frames.append(buffer)
        _CLOUD["frames"] = self.frames
        sentence = _CLOUD.get("sentence")
        if sentence is not None and self._callback is not None:
            self._callback.on_event(_FakeSentence({"text": sentence, "end_time": 1000}))

    def stop(self) -> None:
        error = _CLOUD.get("stop_error")
        if error is not None:
            raise error


# ---------------------------------------------------------------------------
# httpx 假件（mock 本地通道）
# ---------------------------------------------------------------------------

_HTTP: dict[str, Any] = {}


class _FakeResponse:
    def __init__(
        self,
        status_code: int,
        payload: Any = None,
        content: bytes = b"",
        *,
        raise_json: bool = False,
    ) -> None:
        self.status_code = status_code
        self._payload = payload
        self.content = content
        self._raise_json = raise_json

    def json(self) -> Any:
        if self._raise_json:
            raise ValueError("not json")
        return self._payload


class _FakeAsyncClient:
    def __init__(self, *args: Any, **kwargs: Any) -> None:
        _HTTP["client_kwargs"] = kwargs

    async def __aenter__(self) -> "_FakeAsyncClient":
        return self

    async def __aexit__(self, *exc: Any) -> bool:
        return False

    async def post(self, url: str, files: Any = None, data: Any = None, **kwargs: Any) -> _FakeResponse:
        _HTTP["url"] = url
        _HTTP["files"] = files
        _HTTP["data"] = data
        result = _HTTP.get("post_result")
        if isinstance(result, BaseException):
            raise result
        return result

    async def get(self, url: str, **kwargs: Any) -> _FakeResponse:
        _HTTP["get_url"] = url
        result = _HTTP.get("get_result")
        if isinstance(result, BaseException):
            raise result
        return result


# ---------------------------------------------------------------------------
# 夹具与工具
# ---------------------------------------------------------------------------


@pytest.fixture(autouse=True)
def _reset_state():
    _CLOUD.clear()
    _CLOUD["sentence"] = "你好，世界"
    _HTTP.clear()
    yield
    _CLOUD.clear()
    _HTTP.clear()


@pytest.fixture
def fake_cloud(monkeypatch: pytest.MonkeyPatch):
    import dashscope.audio.asr as asr_sdk

    monkeypatch.setattr(asr_sdk, "Recognition", _FakeRecognition)
    monkeypatch.setattr(asr_sdk, "RecognitionCallback", _FakeRecognitionCallback)
    return _CLOUD


@pytest.fixture
def fake_httpx(monkeypatch: pytest.MonkeyPatch):
    monkeypatch.setattr(httpx, "AsyncClient", _FakeAsyncClient)
    return _HTTP


def _set(monkeypatch: pytest.MonkeyPatch, **kwargs: Any) -> None:
    for key, value in kwargs.items():
        if key in ("dashscope_api_key", "jwt_secret") and isinstance(value, str):
            value = SecretStr(value)
        monkeypatch.setattr(settings, key, value)


def _b64url(raw: bytes) -> str:
    return base64.urlsafe_b64encode(raw).rstrip(b"=").decode("ascii")


def _sign_jwt(payload: dict, secret: str, alg: str = "HS256") -> str:
    header = {"alg": alg, "typ": "JWT"}
    head = _b64url(json.dumps(header, separators=(",", ":")).encode())
    body = _b64url(json.dumps(payload, separators=(",", ":")).encode())
    digest = {"HS256": hashlib.sha256, "HS384": hashlib.sha384, "HS512": hashlib.sha512}[alg]
    sig = hmac.new(secret.encode("utf-8"), f"{head}.{body}".encode("ascii"), digest).digest()
    return f"{head}.{body}.{_b64url(sig)}"


def _pcm_b64(nbytes: int = 640) -> str:
    return base64.b64encode(b"\x01" * nbytes).decode("ascii")


def _payload(nbytes: int = 640, **kwargs: Any) -> VoiceAsrRequest:
    return VoiceAsrRequest(audio_base64=_pcm_b64(nbytes), audio_format="pcm", sample_rate=16000, **kwargs)


# ---------------------------------------------------------------------------
# 一、云端通道
# ---------------------------------------------------------------------------


def test_cloud_success_returns_text(fake_cloud, monkeypatch):
    _set(
        monkeypatch,
        dashscope_api_key="sk-test",
        asr_provider="bailian_streaming",
        asr_fallback_enabled=False,
    )
    _CLOUD["sentence"] = "今天天气不错"

    result = asyncio.run(asr.transcribe(_payload()))

    assert result.text == "今天天气不错"
    assert result.provider == "bailian_streaming"
    assert result.is_fallback is False
    # 会话使用实测模型名，并以 3200 字节分帧
    assert _CLOUD["init_kwargs"]["model"] == settings.asr_model
    assert all(len(frame) <= asr.CHUNK_BYTES for frame in _CLOUD["frames"])


def test_cloud_upstream_failure_maps_to_502(fake_cloud, monkeypatch):
    _set(monkeypatch, dashscope_api_key="sk-test", asr_provider="bailian_streaming")
    _CLOUD["start_error"] = RuntimeError("connection refused")

    with pytest.raises(asr.AsrUpstreamError) as excinfo:
        asyncio.run(asr.transcribe(_payload()))

    assert excinfo.value.http_status == 502
    assert excinfo.value.code == ErrorCode.INTERNAL_ERROR
    assert excinfo.value.switchable is True


def test_cloud_invalid_parameter_is_readable_and_not_switchable(fake_cloud, monkeypatch):
    _set(monkeypatch, dashscope_api_key="sk-test", asr_provider="bailian_streaming")
    _CLOUD["start_error"] = InvalidParameter("Model not exist")

    with pytest.raises(asr.AsrUpstreamError) as excinfo:
        asyncio.run(asr.transcribe(_payload()))

    assert "InvalidParameter" in excinfo.value.message
    assert excinfo.value.switchable is False


def test_over_limit_returns_413(fake_cloud, monkeypatch):
    _set(monkeypatch, dashscope_api_key="sk-test", asr_provider="bailian_streaming", voice_upload_max_mb=1)
    big = base64.b64encode(b"\x00" * 1_200_000).decode()

    with pytest.raises(ApiError) as excinfo:
        asyncio.run(asr.transcribe(VoiceAsrRequest(audio_base64=big)))

    assert excinfo.value.http_status == 413
    assert excinfo.value.code == ErrorCode.PARAM_INVALID


def test_illegal_base64_returns_400(fake_cloud, monkeypatch):
    _set(monkeypatch, dashscope_api_key="sk-test", asr_provider="bailian_streaming")

    with pytest.raises(ApiError) as excinfo:
        asyncio.run(asr.transcribe(VoiceAsrRequest(audio_base64="not-valid-base64!!")))

    assert excinfo.value.http_status == 400
    assert excinfo.value.code == ErrorCode.PARAM_INVALID


# ---------------------------------------------------------------------------
# 二、本地通道（D40，SenseVoice-Small 独立 HTTP 服务）
# ---------------------------------------------------------------------------


def test_local_provider_uses_local_channel_and_cleans_tags(fake_httpx, monkeypatch):
    _set(
        monkeypatch,
        asr_provider="local",
        asr_local_base_url="http://127.0.0.1:10095/",
        asr_fallback_enabled=False,
    )
    _HTTP["post_result"] = _FakeResponse(
        200, payload={"text": "<|zh|><|NEUTRAL|><|Speech|>今天天气不错"}
    )

    result = asyncio.run(asr.transcribe(_payload()))

    assert result.provider == "sensevoice_local"
    assert result.text == "今天天气不错"
    assert result.is_fallback is False
    # 路径正确拼接且无「双斜杠」
    assert _HTTP["url"] == "http://127.0.0.1:10095/v1/audio/transcriptions"
    assert "10095//" not in _HTTP["url"]
    # PCM 被封装为 WAV 容器（44 字节头 → 以 RIFF 开头）
    filename, container, content_type = _HTTP["files"]["file"]
    assert container[:4] == b"RIFF"
    assert content_type == "audio/wav"
    assert _HTTP["data"]["model"] == "sensevoice"
    assert _HTTP["data"]["language"] == "zh"


def test_local_base_already_containing_v1_does_not_double_v1(fake_httpx, monkeypatch):
    # G0-7 §九 建议值是 http://127.0.0.1:10095/v1；.env.example 是不含 /v1 的形态。
    # 两种写法都必须得到同一地址，绝不能出现 /v1/v1/audio/transcriptions。
    _set(
        monkeypatch,
        asr_provider="local",
        asr_local_base_url="http://127.0.0.1:10095/v1",
        asr_fallback_enabled=False,
    )
    _HTTP["post_result"] = _FakeResponse(200, payload={"text": "ok"})

    asyncio.run(asr.transcribe(_payload()))

    assert _HTTP["url"] == "http://127.0.0.1:10095/v1/audio/transcriptions"
    assert "/v1/v1/" not in _HTTP["url"]


def test_local_not_configured_raises_explicit_error(fake_httpx, monkeypatch):
    _set(monkeypatch, asr_provider="local", asr_local_base_url="", asr_fallback_enabled=False)

    with pytest.raises(asr.AsrUpstreamError) as excinfo:
        asyncio.run(asr.transcribe(_payload()))

    assert "未配置" in excinfo.value.message
    assert excinfo.value.http_status == 502
    assert excinfo.value.code == ErrorCode.INTERNAL_ERROR
    assert excinfo.value.switchable is False
    # 未配置时绝不发起请求、绝不返回空文本
    assert "url" not in _HTTP


def test_local_non_200_raises_upstream_with_status(fake_httpx, monkeypatch):
    _set(
        monkeypatch,
        asr_provider="local",
        asr_local_base_url="http://127.0.0.1:10095",
        asr_fallback_enabled=False,
    )
    _HTTP["post_result"] = _FakeResponse(503)

    with pytest.raises(asr.AsrUpstreamError) as excinfo:
        asyncio.run(asr.transcribe(_payload()))

    assert "503" in excinfo.value.message
    assert excinfo.value.http_status == 502
    assert excinfo.value.switchable is True


def test_local_missing_text_field_raises(fake_httpx, monkeypatch):
    _set(
        monkeypatch,
        asr_provider="local",
        asr_local_base_url="http://127.0.0.1:10095",
        asr_fallback_enabled=False,
    )
    _HTTP["post_result"] = _FakeResponse(200, payload={"result": "no text field"})

    with pytest.raises(asr.AsrUpstreamError) as excinfo:
        asyncio.run(asr.transcribe(_payload()))

    assert "text" in excinfo.value.message


# ---------------------------------------------------------------------------
# 三、主通道自动切换（仅 ASR_FALLBACK_ENABLED=True 生效）
# ---------------------------------------------------------------------------


def test_no_switch_when_fallback_disabled(fake_cloud, fake_httpx, monkeypatch):
    _set(
        monkeypatch,
        dashscope_api_key="sk-test",
        asr_provider="bailian_streaming",
        asr_local_base_url="http://127.0.0.1:10095",
        asr_fallback_enabled=False,
    )
    _CLOUD["start_error"] = RuntimeError("boom")

    with pytest.raises(asr.AsrUpstreamError):
        asyncio.run(asr.transcribe(_payload()))

    assert "url" not in _HTTP  # 不切换，本地通道未被调用


def test_switch_cloud_to_local_when_enabled(fake_cloud, fake_httpx, monkeypatch):
    _set(
        monkeypatch,
        dashscope_api_key="sk-test",
        asr_provider="bailian_streaming",
        asr_local_base_url="http://127.0.0.1:10095",
        asr_fallback_enabled=True,
    )
    _CLOUD["start_error"] = RuntimeError("boom")
    _HTTP["post_result"] = _FakeResponse(200, payload={"text": "本地识别结果"})

    result = asyncio.run(asr.transcribe(_payload()))

    assert result.provider == "sensevoice_local"
    assert result.is_fallback is True
    assert result.text == "本地识别结果"


def test_switch_local_to_cloud_when_enabled(fake_cloud, fake_httpx, monkeypatch):
    _set(
        monkeypatch,
        dashscope_api_key="sk-test",
        asr_provider="local",
        asr_local_base_url="http://127.0.0.1:10095",
        asr_fallback_enabled=True,
    )
    _CLOUD["sentence"] = "云端识别结果"
    _HTTP["post_result"] = httpx.ConnectError("connection refused")

    result = asyncio.run(asr.transcribe(_payload()))

    assert result.provider == "bailian_streaming"
    assert result.is_fallback is True
    assert result.text == "云端识别结果"


def test_no_switch_on_non_switchable_error(fake_cloud, fake_httpx, monkeypatch):
    _set(
        monkeypatch,
        dashscope_api_key="sk-test",
        asr_provider="bailian_streaming",
        asr_local_base_url="http://127.0.0.1:10095",
        asr_fallback_enabled=True,
    )
    _CLOUD["start_error"] = InvalidParameter("bad model")

    with pytest.raises(asr.AsrUpstreamError):
        asyncio.run(asr.transcribe(_payload()))

    assert "url" not in _HTTP  # 参数错误不切换


def _auth_header(secret: str = "unit-secret", user_id: int = 5) -> dict[str, str]:
    token = _sign_jwt({"user_id": user_id, "exp": int(time.time()) + 3600}, secret)
    return {"Authorization": f"Bearer {token}"}


# ---------------------------------------------------------------------------
# 四、voice.py 的 JWT 鉴权（纠正项 C1：替代 X-Internal-Key）
# ---------------------------------------------------------------------------


def test_router_missing_authorization_returns_401(monkeypatch):
    _set(monkeypatch, jwt_secret="unit-secret")
    with TestClient(app) as client:
        response = client.post("/api/v1/voice/asr", json={"audio_base64": _pcm_b64()})

    assert response.status_code == 401
    assert response.json()["code"] == ErrorCode.UNAUTHORIZED


def test_router_wrong_signature_returns_401(monkeypatch):
    _set(monkeypatch, jwt_secret="unit-secret")
    bad = _sign_jwt({"user_id": 5, "exp": int(time.time()) + 3600}, "other-secret")
    with TestClient(app) as client:
        response = client.post(
            "/api/v1/voice/asr",
            json={"audio_base64": _pcm_b64()},
            headers={"Authorization": f"Bearer {bad}"},
        )

    assert response.status_code == 401
    assert response.json()["code"] == ErrorCode.UNAUTHORIZED


def test_router_token_without_exp_rejected_401(monkeypatch):
    """安全修复 #1：缺少 exp 的 token（旧 Sa-Token 载荷形态）必须拒绝。"""
    _set(monkeypatch, jwt_secret="unit-secret")
    token = _sign_jwt({"user_id": 5}, "unit-secret")
    with TestClient(app) as client:
        response = client.post(
            "/api/v1/voice/asr",
            json={"audio_base64": _pcm_b64()},
            headers={"Authorization": f"Bearer {token}"},
        )

    assert response.status_code == 401
    assert response.json()["code"] == ErrorCode.UNAUTHORIZED


def test_router_revoked_session_returns_401(monkeypatch):
    """安全修复 #1：Java 回查返回 active=false（已登出/改密/禁用）→ 401。"""
    from app.services import auth_session

    _set(monkeypatch, jwt_secret="unit-secret")

    async def _inactive(_user_id: int, _token: str) -> bool:
        return False

    monkeypatch.setattr(auth_session, "verify_active_session", _inactive)
    with TestClient(app) as client:
        response = client.post(
            "/api/v1/voice/asr",
            json={"audio_base64": _pcm_b64()},
            headers=_auth_header(),
        )

    assert response.status_code == 401
    assert response.json()["code"] == ErrorCode.UNAUTHORIZED


def test_router_introspection_unavailable_fails_closed_503(monkeypatch):
    """安全修复 #1：回查服务不可用时 fail-closed（503，不得当作有效放行）。"""
    from app.services import auth_session

    _set(monkeypatch, jwt_secret="unit-secret")

    async def _down(_user_id: int, _token: str) -> bool:
        raise auth_session.SessionCheckError("introspect down")

    monkeypatch.setattr(auth_session, "verify_active_session", _down)
    with TestClient(app) as client:
        response = client.post(
            "/api/v1/voice/asr",
            json={"audio_base64": _pcm_b64()},
            headers=_auth_header(),
        )

    assert response.status_code == 503


def test_router_missing_jwt_secret_fails_closed_500(monkeypatch):
    _set(monkeypatch, jwt_secret="")
    with TestClient(app) as client:
        response = client.post(
            "/api/v1/voice/asr",
            json={"audio_base64": _pcm_b64()},
            headers=_auth_header("whatever"),
        )

    assert response.status_code == 500
    assert response.json()["code"] == ErrorCode.INTERNAL_ERROR


def test_router_success_with_valid_jwt(fake_cloud, monkeypatch):
    _set(
        monkeypatch,
        jwt_secret="unit-secret",
        dashscope_api_key="sk-test",
        asr_provider="bailian_streaming",
        asr_fallback_enabled=False,
    )
    _CLOUD["sentence"] = "云端识别"
    with TestClient(app) as client:
        response = client.post(
            "/api/v1/voice/asr",
            json={"audio_base64": _pcm_b64(), "audio_format": "pcm", "sample_rate": 16000},
            headers=_auth_header(),
        )

    assert response.status_code == 200
    body = response.json()
    assert body["text"] == "云端识别"
    assert body["provider"] == "bailian_streaming"


def test_router_success_with_http_only_cookie_and_csrf(fake_cloud, monkeypatch):
    """全量 HttpOnly Cookie 迁移：verbot_access Cookie + X-Verbot-CSRF: 1 可通过写接口。"""
    _set(
        monkeypatch,
        jwt_secret="unit-secret",
        dashscope_api_key="sk-test",
        asr_provider="bailian_streaming",
        asr_fallback_enabled=False,
    )
    token = _sign_jwt({"user_id": 5, "exp": int(time.time()) + 3600}, "unit-secret")
    _CLOUD["sentence"] = "Cookie 识别"
    with TestClient(app) as client:
        response = client.post(
            "/api/v1/voice/asr",
            json={"audio_base64": _pcm_b64(), "audio_format": "pcm", "sample_rate": 16000},
            headers={"Cookie": f"verbot_access={token}", "X-Verbot-CSRF": "1"},
        )

    assert response.status_code == 200
    assert response.json()["text"] == "Cookie 识别"


def test_router_cookie_write_without_csrf_returns_403(monkeypatch):
    """Cookie 认证的写接口缺少 X-Verbot-CSRF 头 → 403 + 40301。"""
    _set(monkeypatch, jwt_secret="unit-secret")
    token = _sign_jwt({"user_id": 5, "exp": int(time.time()) + 3600}, "unit-secret")
    with TestClient(app) as client:
        response = client.post(
            "/api/v1/voice/asr",
            json={"audio_base64": _pcm_b64()},
            headers={"Cookie": f"verbot_access={token}"},
        )

    assert response.status_code == 403
    assert response.json()["code"] == ErrorCode.FORBIDDEN


def test_router_over_limit_returns_413(fake_cloud, monkeypatch):
    _set(monkeypatch, jwt_secret="unit-secret", dashscope_api_key="sk-test", voice_upload_max_mb=1)
    big = base64.b64encode(b"\x00" * 1_200_000).decode()
    with TestClient(app) as client:
        response = client.post(
            "/api/v1/voice/asr",
            json={"audio_base64": big},
            headers=_auth_header(),
        )

    assert response.status_code == 413
    assert response.json()["code"] == ErrorCode.PARAM_INVALID


def test_require_jwt_user_is_wired_on_router():
    from app.routers.voice import router

    dependency_calls = [d.dependency for d in router.dependencies]
    assert require_jwt_user in dependency_calls


# ---------------------------------------------------------------------------
# 五、静态与骨架断言
# ---------------------------------------------------------------------------


def test_no_heavy_ml_imports_in_asr():
    source = Path(asr.__file__).read_text(encoding="utf-8")
    tree = ast.parse(source)
    imported: set[str] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            imported.update(alias.name.split(".")[0] for alias in node.names)
        elif isinstance(node, ast.ImportFrom) and node.module:
            imported.add(node.module.split(".")[0])
    forbidden = {"faster_whisper", "funasr", "torch", "torchaudio", "modelscope", "openai"}
    assert not (imported & forbidden), imported & forbidden


def test_streaming_asr_session_is_implemented_in_p2():
    """P2（ADR D31）：流式会话已实现，**不再是** P1 的骨架占位。"""
    session = asr.StreamingAsrSession(language="zh", session_id="s-1")
    assert session.session_id == "s-1"
    assert session.language == "zh"
    assert session.opened is False
    assert session.current_text() == ""

    # 未 open 前推流必须 fail-closed（而非静默丢弃）
    with pytest.raises(ApiError):
        asyncio.run(session.push_audio_chunk(b"\x00\x01"))

    # close 幂等且安全（未 open 也可调用）
    asyncio.run(session.close())
    asyncio.run(session.close())


def test_streaming_sentence_mapping_partial_and_final():
    """上游 sentence → ``asr_partial``（增量）/ ``asr_final``（该句终稿）。"""
    session = asr.StreamingAsrSession(session_id="s-2")
    for text in ("你好", "你好今天"):
        session._handle_sentence({"text": text, "end_time": None})
    session._handle_sentence({"text": "你好，今天天气怎么样？", "end_time": 1200})

    events = []
    while not session.events.empty():
        events.append(session.events.get_nowait())

    partials = [e for e in events if e["type"] == "asr_partial"]
    finals = [e for e in events if e["type"] == "asr_final"]
    # 契约 §5.7.2：partial 为**增量**文本（按 seq 拼接）
    assert [p["data"]["text"] for p in partials] == ["你好", "今天"]
    assert [p["data"]["seq"] for p in partials] == [1, 2]
    # 契约 §5.7.2：final 为**该句**终稿
    assert len(finals) == 1
    assert finals[0]["data"]["text"] == "你好，今天天气怎么样？"
    assert session.current_text() == "你好，今天天气怎么样？"


def test_streaming_non_prefix_revision_is_skipped():
    """上游改写（非前缀扩展）时跳过增量，避免前端按 seq 拼接出重复片段。"""
    session = asr.StreamingAsrSession(session_id="s-3")
    session._handle_sentence({"text": "嗯不对", "end_time": None})
    session._handle_sentence({"text": "嗯，不对", "end_time": None})  # 非前缀扩展 → 跳过

    partials = []
    while not session.events.empty():
        event = session.events.get_nowait()
        if event["type"] == "asr_partial":
            partials.append(event["data"]["text"])
    assert partials == ["嗯不对"]


def test_streaming_commit_is_logical_boundary():
    """契约 §5.7.3 第 4 条：``commit`` 是本协议的逻辑边界，不要求上游具备同名能力。"""
    session = asr.StreamingAsrSession(session_id="s-4")
    session._handle_sentence({"text": "测试一下", "end_time": None})
    while not session.events.empty():
        session.events.get_nowait()

    text = asyncio.run(session.commit())
    assert text == "测试一下"
    event = session.events.get_nowait()
    assert event["type"] == "asr_final"
    assert event["data"]["text"] == "测试一下"

    # 无进行中的句子时不再发空终稿
    asyncio.run(session.commit())
    assert session.events.empty()


def test_streaming_finish_returns_result():
    session = asr.StreamingAsrSession(session_id="s-5")
    session._handle_sentence({"text": "结束语", "end_time": 1})
    while not session.events.empty():
        session.events.get_nowait()

    result = asyncio.run(session.finish())
    assert result.text == "结束语"
    assert result.session_id == "s-5"
    assert result.provider == "bailian_streaming"
    assert result.is_fallback is False


def test_streaming_open_fails_closed_without_api_key(monkeypatch: pytest.MonkeyPatch):
    """未配置 ``DASHSCOPE_API_KEY`` 时 fail-closed，且抛统一 ``ApiError``（不是裸 RuntimeError）。"""
    from pydantic import SecretStr

    monkeypatch.setattr(settings, "dashscope_api_key", SecretStr(""))
    session = asr.StreamingAsrSession(session_id="s-6")
    with pytest.raises(ApiError):
        asyncio.run(session.open())