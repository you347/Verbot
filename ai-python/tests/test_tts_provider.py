"""本文件用途
------------
T36（P3 Wave 2）TTS provider 可插拔单测：

1. 工厂按 ``settings.tts_provider`` 选择实现（bailian / edge 映射事实 / breeze）；
2. 未知 provider → 可读 ``ApiError``，不静默回退；
3. 两个假 provider 证明换 provider 不需要改 ``services/tts.synthesize()`` 调用方；
4. 百炼路径结果字段（audio/format/sample_rate/session_id）与配置一致，行为零变化；
5. Breeze 本地通道：JSON 请求字段、原生 MP3、409/404/空音频错误与不降级；
6. ``app`` 包不出现 ``import torch`` / ``import cosyvoice``（D40）。

约定
----
- 全程 mock：不产生真实 dashscope / 网络请求、不消耗额度。
- 用 ``asyncio.run`` 驱动协程。

运行方式
--------
    & 'C:\\Users\\Lenovo\\.conda\\envs\\verbot\\python.exe' -m pytest tests/test_tts_provider.py -v
"""

from __future__ import annotations

import asyncio
import base64
import json
import re
import sys
from pathlib import Path
from typing import Any

import pytest
from pydantic import SecretStr

AI_PYTHON_DIR = Path(__file__).resolve().parents[1]
if str(AI_PYTHON_DIR) not in sys.path:
    sys.path.insert(0, str(AI_PYTHON_DIR))

import httpx  # noqa: E402

from app.core.config import settings  # noqa: E402
from app.schemas.common import ApiError  # noqa: E402
from app.schemas.voice import VoiceTtsRequest  # noqa: E402
from app.services import tts  # noqa: E402
from app.services.tts_providers import (  # noqa: E402
    BailianTtsProvider,
    BreezeTtsProvider,
    TtsProvider,
    TtsResult,
)


# ---------------------------------------------------------------------------
# 假件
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
        return _HTTP["get_result"]


_HTTP: dict[str, Any] = {}


class _FakeBreezeResponse:
    def __init__(
        self,
        status_code: int,
        content: bytes = b"",
        headers: dict[str, str] | None = None,
        json_body: Any = None,
    ) -> None:
        self.status_code = status_code
        self.content = content
        self.headers = httpx.Headers(headers or {})
        self._json_body = json_body
        self.text = (
            json.dumps(json_body)
            if json_body is not None
            else content.decode("utf-8", "ignore")
        )

    def json(self) -> Any:
        if self._json_body is None:
            raise ValueError("no json")
        return json.loads(json.dumps(self._json_body))


class _FakeBreezeClient:
    """按 provider 的 ``httpx.AsyncClient`` 用法实现 async 上下文 + ``post``。"""

    calls: list[dict[str, Any]] = []
    response: Any = None

    def __init__(self, *args: Any, **kwargs: Any) -> None:
        self.client_kwargs = kwargs

    async def __aenter__(self) -> "_FakeBreezeClient":
        return self

    async def __aexit__(self, *exc: Any) -> bool:
        return False

    async def post(self, url: str, **kwargs: Any) -> Any:
        type(self).calls.append({"url": url, "client_kwargs": self.client_kwargs, **kwargs})
        item = type(self).response
        if isinstance(item, BaseException):
            raise item
        return item


class _FakeProvider:
    """实现 ``TtsProvider`` 的最小假通道。"""

    def __init__(self, audio: bytes, fmt: str, rate: int) -> None:
        self.name = "fake"
        self._audio = audio
        self._fmt = fmt
        self._rate = rate
        self.calls: list[dict[str, Any]] = []

    @property
    def audio_format(self) -> str:
        return self._fmt

    @property
    def sample_rate(self) -> int:
        return self._rate

    async def synthesize(
        self,
        text: str,
        *,
        instruction: str | None = None,
        session_id: str | None = None,
    ) -> TtsResult:
        self.calls.append({"text": text, "instruction": instruction, "session_id": session_id})
        return TtsResult(
            audio=self._audio,
            audio_format=self._fmt,
            sample_rate=self._rate,
            session_id=session_id,
        )


@pytest.fixture(autouse=True)
def _reset_state():
    _FakeSynth.responses = []
    _FakeSynth.calls = []
    _FakeBreezeClient.calls = []
    _FakeBreezeClient.response = None
    _HTTP.clear()
    yield
    _FakeSynth.responses = []
    _FakeSynth.calls = []
    _FakeBreezeClient.calls = []
    _FakeBreezeClient.response = None
    _HTTP.clear()


@pytest.fixture
def fake_synth(monkeypatch: pytest.MonkeyPatch):
    import dashscope.audio.http_tts as tts_sdk

    monkeypatch.setattr(tts_sdk, "HttpSpeechSynthesizer", _FakeSynth)
    return _FakeSynth


@pytest.fixture
def fake_httpx(monkeypatch: pytest.MonkeyPatch):
    monkeypatch.setattr(httpx, "AsyncClient", _FakeAsyncClient)
    return _HTTP


@pytest.fixture
def fake_breeze(monkeypatch: pytest.MonkeyPatch):
    monkeypatch.setattr(httpx, "AsyncClient", _FakeBreezeClient)
    return _FakeBreezeClient


def _set(monkeypatch: pytest.MonkeyPatch, **kwargs: Any) -> None:
    for key, value in kwargs.items():
        if key in ("dashscope_api_key", "jwt_secret", "breeze_tts_api_key") and isinstance(
            value, str
        ):
            value = SecretStr(value)
        monkeypatch.setattr(settings, key, value)


# ---------------------------------------------------------------------------
# 一、工厂选择
# ---------------------------------------------------------------------------


def test_factory_selects_bailian_and_exposes_format(monkeypatch):
    _set(monkeypatch, tts_provider="bailian")
    provider = tts.get_tts_provider()

    assert isinstance(provider, BailianTtsProvider)
    assert isinstance(provider, TtsProvider)
    assert provider.name == "bailian"
    assert provider.audio_format == settings.bailian_tts_format
    assert provider.sample_rate == settings.bailian_tts_sample_rate


def test_edge_maps_to_bailian_without_fake_impl(monkeypatch):
    """ADR D19 后 edge 分支已废弃，代码事实一直走百炼；只映射，不新增实现。"""
    _set(monkeypatch, tts_provider="edge")
    provider = tts.get_tts_provider()

    assert isinstance(provider, BailianTtsProvider)
    assert provider.name == "bailian"


def test_unknown_provider_raises_readable_api_error(monkeypatch):
    _set(monkeypatch, tts_provider="cosyvoice")
    with pytest.raises(ApiError) as excinfo:
        tts.get_tts_provider()

    assert excinfo.value.http_status == 500
    assert "cosyvoice" in excinfo.value.message
    assert "不支持" in excinfo.value.message


def test_factory_selects_breeze_and_exposes_voice(monkeypatch):
    _set(monkeypatch, tts_provider="breeze", breeze_tts_voice_id="verbot")
    provider = tts.get_tts_provider()

    assert isinstance(provider, BreezeTtsProvider)
    assert isinstance(provider, TtsProvider)
    assert provider.name == "breeze"
    assert provider.audio_format == settings.breeze_tts_format
    assert provider.sample_rate == 24000


# ---------------------------------------------------------------------------
# 二、调用方无需随 provider 改动
# ---------------------------------------------------------------------------


def test_synthesize_delegates_to_provider_without_caller_change(monkeypatch):
    first = _FakeProvider(b"AAA", "mp3", 24000)
    second = _FakeProvider(b"BBB", "wav", 16000)

    for provider in (first, second):
        monkeypatch.setattr(tts, "get_tts_provider", lambda p=provider: p)
        response = asyncio.run(
            tts.synthesize(
                VoiceTtsRequest(text="你好", instruction="温柔一点", session_id="s-1")
            )
        )

        assert base64.b64decode(response.audio_base64) == provider._audio
        assert response.audio_format == provider.audio_format
        assert response.sample_rate == provider.sample_rate
        assert response.session_id == "s-1"
        assert provider.calls == [
            {"text": "你好", "instruction": "温柔一点", "session_id": "s-1"}
        ]


# ---------------------------------------------------------------------------
# 三、百炼路径行为零变化
# ---------------------------------------------------------------------------


def test_bailian_result_fields_match_settings(fake_synth, fake_httpx, monkeypatch):
    _set(
        monkeypatch,
        tts_provider="bailian",
        dashscope_api_key="sk-test",
        bailian_tts_format="wav",
        bailian_tts_sample_rate=16000,
    )
    fake_synth.responses.append(_FakeSynthResult(200, audio_url="http://oss.example.com/a.wav"))
    _HTTP["get_result"] = _FakeResponse(200, content=b"WAV-BYTES")

    response = asyncio.run(tts.synthesize(VoiceTtsRequest(text="hi", session_id="s-2")))

    assert base64.b64decode(response.audio_base64) == b"WAV-BYTES"
    assert response.audio_format == "wav"
    assert response.sample_rate == 16000
    assert response.session_id == "s-2"
    assert _HTTP["get_url"] == "http://oss.example.com/a.wav"


def test_bailian_provider_direct_call_keeps_instruction_retry(fake_synth, fake_httpx, monkeypatch):
    """直接调用 provider（绕过 tts.synthesize）也必须保留 instruction 重试语义。"""
    _set(monkeypatch, dashscope_api_key="sk-test")
    fake_synth.responses.append(_FakeSynthResult(400, code="InvalidParameter", message="bad"))
    fake_synth.responses.append(_FakeSynthResult(200, audio_url="http://oss.example.com/a.mp3"))
    _HTTP["get_result"] = _FakeResponse(200, content=b"OK")

    result = asyncio.run(
        BailianTtsProvider().synthesize("hi", instruction="用开心的语气", session_id="s-3")
    )

    assert result.audio == b"OK"
    assert result.session_id == "s-3"
    assert len(fake_synth.calls) == 2
    assert fake_synth.calls[0].get("instruction") == "用开心的语气"
    assert "instruction" not in fake_synth.calls[1]


# ---------------------------------------------------------------------------
# 三、Breeze 本地通道（OpenAI 兼容 JSON + 原生 MP3）
# ---------------------------------------------------------------------------


def _breeze_settings(monkeypatch: pytest.MonkeyPatch, **overrides: Any) -> None:
    base = dict(
        tts_provider="breeze",
        breeze_tts_base_url="http://127.0.0.1:8080",
        breeze_tts_voice_id="verbot",
        breeze_tts_format="mp3",
        breeze_tts_instruction="",
        breeze_tts_seed=42,
        breeze_tts_cfg_scale=1.0,
        breeze_tts_split_chars=500,
        breeze_tts_api_key="",
    )
    base.update(overrides)
    _set(monkeypatch, **base)


def test_breeze_sends_openai_json_and_returns_native_mp3(fake_breeze, monkeypatch):
    _breeze_settings(monkeypatch, breeze_tts_api_key="sk-local")
    fake_breeze.response = _FakeBreezeResponse(
        200,
        content=b"MP3-BYTES",
        headers={"content-type": "audio/mpeg", "x-sample-rate": "48000"},
    )

    provider = BreezeTtsProvider()
    result = asyncio.run(
        provider.synthesize("你好呀", instruction="活泼一点，不要播音腔", session_id="s-b1")
    )

    call = fake_breeze.calls[0]
    assert call["url"] == "http://127.0.0.1:8080/v1/audio/speech"
    assert call["json"] == {
        "model": "tts-1",
        "input": "你好呀",
        "voice": "verbot",
        "response_format": "mp3",
        "seed": 42,
        "cfg_scale": 1.0,
        "split_chars": 500,
        "instructions": "活泼一点，不要播音腔",
    }
    assert call["headers"]["Authorization"] == "Bearer sk-local"
    assert result.audio == b"MP3-BYTES"
    assert result.audio_format == "mp3"
    assert result.sample_rate == 48000
    assert result.session_id == "s-b1"


def test_breeze_instruction_falls_back_to_settings(fake_breeze, monkeypatch):
    _breeze_settings(monkeypatch, breeze_tts_instruction="自然松弛")
    fake_breeze.response = _FakeBreezeResponse(
        200, content=b"X", headers={"content-type": "audio/mpeg", "x-sample-rate": "48000"}
    )

    asyncio.run(BreezeTtsProvider().synthesize("hi"))

    assert fake_breeze.calls[0]["json"]["instructions"] == "自然松弛"


def test_breeze_wav_fallback_is_reported_as_wav(fake_breeze, monkeypatch):
    """构建未启用 MP3 时服务端回 WAV；格式必须跟着实际 Content-Type 走。"""
    _breeze_settings(monkeypatch)
    fake_breeze.response = _FakeBreezeResponse(
        200, content=b"WAV", headers={"content-type": "audio/wav", "x-sample-rate": "24000"}
    )

    result = asyncio.run(BreezeTtsProvider().synthesize("hi"))

    assert result.audio_format == "wav"
    assert result.sample_rate == 24000


def test_breeze_busy_409_is_readable_and_never_retried(fake_breeze, monkeypatch):
    _breeze_settings(monkeypatch)
    fake_breeze.response = _FakeBreezeResponse(409, json_body={"error": "busy"})

    with pytest.raises(tts.TtsUpstreamError) as excinfo:
        asyncio.run(BreezeTtsProvider().synthesize("hi"))

    assert excinfo.value.http_status == 502
    assert "忙" in excinfo.value.message
    assert len(fake_breeze.calls) == 1


def test_breeze_unknown_voice_404_is_readable(fake_breeze, monkeypatch):
    _breeze_settings(monkeypatch)
    fake_breeze.response = _FakeBreezeResponse(
        404, json_body={"error": {"message": "voice 'verbot' is not a saved voice"}}
    )

    with pytest.raises(tts.TtsUpstreamError) as excinfo:
        asyncio.run(BreezeTtsProvider().synthesize("hi"))

    assert "音色不存在" in excinfo.value.message
    assert "verbot" in excinfo.value.message


def test_breeze_empty_audio_never_returned_as_success(fake_breeze, monkeypatch):
    _breeze_settings(monkeypatch)
    fake_breeze.response = _FakeBreezeResponse(
        200, content=b"", headers={"content-type": "audio/mpeg"}
    )

    with pytest.raises(tts.TtsUpstreamError):
        asyncio.run(BreezeTtsProvider().synthesize("hi"))


def test_breeze_timeout_maps_to_502(fake_breeze, monkeypatch):
    _breeze_settings(monkeypatch)
    fake_breeze.response = httpx.ConnectTimeout("timed out")

    with pytest.raises(tts.TtsUpstreamError) as excinfo:
        asyncio.run(BreezeTtsProvider().synthesize("hi"))

    assert excinfo.value.http_status == 502
    assert "超时" in excinfo.value.message or "连接失败" in excinfo.value.message


def test_breeze_empty_text_returns_400(fake_breeze, monkeypatch):
    _breeze_settings(monkeypatch)

    with pytest.raises(ApiError) as excinfo:
        asyncio.run(BreezeTtsProvider().synthesize("   "))

    assert excinfo.value.http_status == 400
    assert fake_breeze.calls == []


def test_tts_config_snapshot_is_provider_neutral_for_breeze(monkeypatch):
    _breeze_settings(monkeypatch, breeze_tts_instruction="自然松弛")

    snapshot = tts.tts_config_snapshot()

    assert snapshot["provider"] == "breeze"
    assert snapshot["voice"] == "verbot"
    assert snapshot["audio_format"] == "mp3"
    assert snapshot["has_instruction"] is True


# ---------------------------------------------------------------------------
# 四、主服务不得引入 torch / cosyvoice
# ---------------------------------------------------------------------------


_IMPORT_PATTERN = re.compile(r"^(?:from|import)\s+(torch|cosyvoice)(\b|\.)", re.MULTILINE | re.IGNORECASE)


def test_app_package_never_imports_torch_or_cosyvoice():
    offenders = [
        str(path.relative_to(AI_PYTHON_DIR))
        for path in (AI_PYTHON_DIR / "app").rglob("*.py")
        if _IMPORT_PATTERN.search(path.read_text(encoding="utf-8"))
    ]

    assert offenders == []
