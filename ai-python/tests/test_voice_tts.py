r"""本文件用途
------------
T2（P1 Wave 1）TTS 单测：``dashscope.audio.http_tts.HttpSpeechSynthesizer`` 合成
（G0-5 实测入口，返回 ``audio_url`` 需下载）+ ``InvalidParameter``（model/voice 跨系列）
的可读转换 + voice.py 的 JWT 鉴权。

约定
----
- **全程 mock**：monkeypatch ``dashscope.audio.http_tts.HttpSpeechSynthesizer`` 与
  ``httpx.AsyncClient``，**不发真实网络请求、不消耗额度**。
- 用 ``asyncio.run`` 驱动协程。
- 断言绝不返回静音 / 空音频冒充成功。

运行方式
--------
    & "...\micromamba.exe" run -p "C:\Users\Lenovo\.conda\envs\verbot" python -m pytest tests/test_voice_tts.py -v
"""

from __future__ import annotations

import asyncio
import base64
import hashlib
import hmac
import json
import sys
import time
from pathlib import Path
from typing import Any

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
from app.schemas.voice import VoiceTtsRequest  # noqa: E402
from app.services import tts  # noqa: E402


# ---------------------------------------------------------------------------
# 假件：dashscope HttpSpeechSynthesizer
# ---------------------------------------------------------------------------


class _FakeSynthResult:
    def __init__(
        self,
        status_code: int = 200,
        code: str = "",
        message: str = "",
        audio_url: Any = None,
    ) -> None:
        self.status_code = status_code
        self.code = code
        self.message = message
        self.audio_url = audio_url


class _FakeSynth:
    responses: list[Any] = []
    calls: list[dict] = []

    @classmethod
    def call(cls, **kwargs: Any) -> _FakeSynthResult:
        cls.calls.append(kwargs)
        item = cls.responses.pop(0)
        if isinstance(item, BaseException):
            raise item
        return item


_HTTP: dict[str, Any] = {}


class _FakeResponse:
    def __init__(self, status_code: int, content: bytes = b"") -> None:
        self.status_code = status_code
        self.content = content


class _FakeAsyncClient:
    def __init__(self, *args: Any, **kwargs: Any) -> None:
        _HTTP["client_kwargs"] = kwargs

    async def __aenter__(self) -> "_FakeAsyncClient":
        return self

    async def __aexit__(self, *exc: Any) -> bool:
        return False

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
    _FakeSynth.responses = []
    _FakeSynth.calls = []
    _HTTP.clear()
    yield
    _FakeSynth.responses = []
    _FakeSynth.calls = []
    _HTTP.clear()


@pytest.fixture(autouse=True)
def _force_bailian_provider(monkeypatch: pytest.MonkeyPatch):
    """本文件只覆盖百炼链路。

    本地 ``ai-python/.env`` 可能把 ``TTS_PROVIDER`` 设成 ``breeze``，若不固定，
    这些用例会误入本地通道并因假件缺少 ``post`` 而假红。
    """
    monkeypatch.setattr(settings, "tts_provider", "bailian")


@pytest.fixture
def fake_synth(monkeypatch: pytest.MonkeyPatch):
    import dashscope.audio.http_tts as tts_sdk

    monkeypatch.setattr(tts_sdk, "HttpSpeechSynthesizer", _FakeSynth)
    return _FakeSynth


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


def _auth_header(secret: str = "unit-secret", user_id: int = 5) -> dict[str, str]:
    token = _sign_jwt({"user_id": user_id, "exp": int(time.time()) + 3600}, secret)
    return {"Authorization": f"Bearer {token}"}


# ---------------------------------------------------------------------------
# 一、合成成功路径
# ---------------------------------------------------------------------------


def test_synthesize_success_returns_real_audio(fake_synth, fake_httpx, monkeypatch):
    _set(monkeypatch, dashscope_api_key="sk-test")
    fake_synth.responses.append(_FakeSynthResult(200, audio_url="http://oss.example.com/a.mp3"))
    _HTTP["get_result"] = _FakeResponse(200, content=b"AUDIO-BYTES")

    response = asyncio.run(tts.synthesize(VoiceTtsRequest(text="你好，世界", session_id="s-1")))

    assert base64.b64decode(response.audio_base64) == b"AUDIO-BYTES"
    assert response.audio_format == settings.bailian_tts_format
    assert response.sample_rate == settings.bailian_tts_sample_rate
    assert response.session_id == "s-1"
    assert _HTTP["get_url"] == "http://oss.example.com/a.mp3"


def test_model_and_voice_come_from_settings_not_hardcoded(fake_synth, fake_httpx, monkeypatch):
    _set(
        monkeypatch,
        dashscope_api_key="sk-test",
        bailian_tts_model="qwen-audio-3.1-tts-flash-custom",
        bailian_tts_voice="longanwen_v3.1",
    )
    fake_synth.responses.append(_FakeSynthResult(200, audio_url="http://oss.example.com/a.mp3"))
    _HTTP["get_result"] = _FakeResponse(200, content=b"x")

    asyncio.run(tts.synthesize(VoiceTtsRequest(text="hi")))

    call = fake_synth.calls[0]
    assert call["model"] == "qwen-audio-3.1-tts-flash-custom"
    assert call["voice"] == "longanwen_v3.1"


# ---------------------------------------------------------------------------
# 二、错误处理与错误码映射
# ---------------------------------------------------------------------------


def test_invalid_parameter_translated_to_readable_message(fake_synth, fake_httpx, monkeypatch):
    _set(monkeypatch, dashscope_api_key="sk-test")
    fake_synth.responses.append(
        _FakeSynthResult(400, code="InvalidParameter", message="Engine error [411]")
    )

    with pytest.raises(tts.TtsUpstreamError) as excinfo:
        asyncio.run(tts.synthesize(VoiceTtsRequest(text="hi")))

    assert "模型与音色不匹配" in excinfo.value.message
    assert excinfo.value.http_status == 502
    assert excinfo.value.code == ErrorCode.INTERNAL_ERROR


def test_upstream_500_maps_to_502(fake_synth, fake_httpx, monkeypatch):
    _set(monkeypatch, dashscope_api_key="sk-test")
    fake_synth.responses.append(_FakeSynthResult(500, code="InternalError", message="boom"))

    with pytest.raises(tts.TtsUpstreamError) as excinfo:
        asyncio.run(tts.synthesize(VoiceTtsRequest(text="hi")))

    assert excinfo.value.http_status == 502
    assert "500" in excinfo.value.message


def test_download_failure_maps_to_502(fake_synth, fake_httpx, monkeypatch):
    _set(monkeypatch, dashscope_api_key="sk-test")
    fake_synth.responses.append(_FakeSynthResult(200, audio_url="http://oss.example.com/a.mp3"))
    _HTTP["get_result"] = _FakeResponse(404, content=b"")

    with pytest.raises(tts.TtsUpstreamError) as excinfo:
        asyncio.run(tts.synthesize(VoiceTtsRequest(text="hi")))

    assert excinfo.value.http_status == 502


def test_empty_audio_never_returned_as_success(fake_synth, fake_httpx, monkeypatch):
    _set(monkeypatch, dashscope_api_key="sk-test")
    fake_synth.responses.append(_FakeSynthResult(200, audio_url="http://oss.example.com/a.mp3"))
    _HTTP["get_result"] = _FakeResponse(200, content=b"")

    with pytest.raises(tts.TtsUpstreamError):
        asyncio.run(tts.synthesize(VoiceTtsRequest(text="hi")))


def test_missing_audio_url_raises(fake_synth, fake_httpx, monkeypatch):
    _set(monkeypatch, dashscope_api_key="sk-test")
    fake_synth.responses.append(_FakeSynthResult(200, audio_url=None))

    with pytest.raises(tts.TtsUpstreamError):
        asyncio.run(tts.synthesize(VoiceTtsRequest(text="hi")))


def test_empty_text_returns_400():
    with pytest.raises(ApiError) as excinfo:
        asyncio.run(tts.synthesize(VoiceTtsRequest(text="   ")))

    assert excinfo.value.http_status == 400
    assert excinfo.value.code == ErrorCode.PARAM_INVALID


def test_instruction_retried_without_instruction(fake_synth, fake_httpx, monkeypatch):
    _set(monkeypatch, dashscope_api_key="sk-test")
    fake_synth.responses.append(_FakeSynthResult(400, code="InvalidParameter", message="bad instruction"))
    fake_synth.responses.append(_FakeSynthResult(200, audio_url="http://oss.example.com/a.mp3"))
    _HTTP["get_result"] = _FakeResponse(200, content=b"OK")

    response = asyncio.run(tts.synthesize(VoiceTtsRequest(text="hi", instruction="用开心的语气")))

    assert base64.b64decode(response.audio_base64) == b"OK"
    assert len(fake_synth.calls) == 2
    assert fake_synth.calls[0].get("instruction") == "用开心的语气"
    assert "instruction" not in fake_synth.calls[1]


def test_streaming_tts_session_is_p2_skeleton():
    from app.schemas.common import NotImplementedYetError

    session = tts.StreamingTtsSession(session_id="s-1", instruction="x")
    with pytest.raises(NotImplementedYetError):
        asyncio.run(session.open())
    with pytest.raises(NotImplementedYetError):
        asyncio.run(session.push_text("hi"))
    with pytest.raises(NotImplementedYetError):
        asyncio.run(session.finish())
    assert asyncio.run(session.close()) is None


# ---------------------------------------------------------------------------
# 三、voice.py 的 JWT 鉴权（/tts 端点）
# ---------------------------------------------------------------------------


def test_tts_router_missing_authorization_returns_401(monkeypatch):
    _set(monkeypatch, jwt_secret="unit-secret")
    with TestClient(app) as client:
        response = client.post("/api/v1/voice/tts", json={"text": "你好"})

    assert response.status_code == 401
    assert response.json()["code"] == ErrorCode.UNAUTHORIZED


def test_tts_router_success_with_valid_jwt(fake_synth, fake_httpx, monkeypatch):
    _set(monkeypatch, jwt_secret="unit-secret", dashscope_api_key="sk-test")
    fake_synth.responses.append(_FakeSynthResult(200, audio_url="http://oss.example.com/a.mp3"))
    _HTTP["get_result"] = _FakeResponse(200, content=b"REALAUDIO")

    with TestClient(app) as client:
        response = client.post(
            "/api/v1/voice/tts",
            json={"text": "你好，世界"},
            headers=_auth_header(),
        )

    assert response.status_code == 200
    body = response.json()
    assert base64.b64decode(body["audio_base64"]) == b"REALAUDIO"