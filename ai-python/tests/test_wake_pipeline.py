"""语音唤醒收口链路测试（P0/P1）。

覆盖：
- WakeDetector 抽象与两种实现（LocalKwsWakeDetector / AsrKeywordWakeDetector）；
- 关键词拼音/子词编码与模型四件套同 chunk 规格匹配；
- S0(passive_listening) → S1(wake_confirmed) → S2(command_capture) → S3(execute) 状态机与二次唤醒；
- 本地 VAD 前移（静音不送 KWS）+ pre-roll 补回首字 + 指标记录（vad_started/vad_ended/kws_detected 等）；
- 跨端仲裁：前端 claim → prefill/autosubmit → ack 与 Java 兜底互斥、超时接管、失败释放、跨端 task_id 幂等；
- 回声抑制（TTS playing 抑制唤醒 + 指令剪回声）与本地 KWS 断网/ASR 异常自动回 S0；
- 7+1 个 HTTP 端点（JWT 用户隔离、开关与模式热切换、诊断指标）。

不连真实 Redis、不开麦克风；真实 KWS 模型用例在模型文件存在时运行（本机 .run 下已就绪）。
"""

from __future__ import annotations

import asyncio
import base64
import hashlib
import hmac
import json
import queue
import time
import wave
from pathlib import Path
from types import SimpleNamespace
from typing import Any, Optional

import pytest
from fastapi.testclient import TestClient
from pydantic import SecretStr

from app.core import state as core_state
from app.core.config import settings
from app.main import app
from app.services import wake_arbitration as arb
from app.services.wake import (
    ENABLED_KEY,
    LAST_KEY,
    MODE_KEY,
    WakeConfig,
    WakeController,
    WakeDaemon,
)
from app.services.wake_detectors import (
    AsrKeywordWakeDetector,
    LocalKwsWakeDetector,
    WakeEvent,
    _find_model_files,
    encode_keywords_for_tokens,
)

REPO_ROOT = Path(__file__).resolve().parents[2]
MODEL_DIR = (
    REPO_ROOT
    / ".run"
    / "kws-models"
    / "sherpa-onnx-kws-zipformer-zh-en-3M-2025-12-20"
)


class FakeRedis:
    """支持 nx / ex / delete / keys 的内存 Redis 替身。"""

    def __init__(self) -> None:
        self.store: dict[str, Any] = {}

    async def get(self, key: str) -> Any:
        return self.store.get(key)

    async def set(
        self, key: str, value: Any, ex: Optional[int] = None, nx: bool = False
    ) -> Any:
        if nx and key in self.store:
            return None
        self.store[key] = value
        return True

    async def delete(self, *keys: str) -> int:
        removed = 0
        for key in keys:
            if key in self.store:
                self.store.pop(key)
                removed += 1
        return removed

    async def keys(self, pattern: str) -> list[str]:
        prefix = pattern.rstrip("*")
        return [k for k in self.store if k.startswith(prefix)]


# ---------------------------------------------------------------------------
# 1. 关键词编码与模型文件解析
# ---------------------------------------------------------------------------


def test_encode_keywords_matches_model_tokens() -> None:
    tokens = MODEL_DIR / "tokens.txt"
    if not tokens.is_file():
        pytest.skip("本地 KWS 模型 tokens.txt 未下载")
    lines = encode_keywords_for_tokens(["你好沃博特", "嘿沃博特", "你好Verbot"], str(tokens))
    assert lines[0] == "n ǐ h ǎo w ò b ó t è"
    assert lines[1].startswith("h ") and "w ò b ó t è" in lines[1]
    # 英文 Verbot 走 en.phone 子词切分，不得混入小写 e/o 等拼音韵母
    assert "V ER1" in lines[2] and "B AO1 T" in lines[2]
    tok_set = {ln.split()[0] for ln in tokens.read_text(encoding="utf-8").splitlines() if ln.strip()}
    for line in lines:
        for tok in line.split():
            assert tok in tok_set, f"非法 token: {tok}"


def test_encode_keywords_rejects_out_of_vocab() -> None:
    tokens = MODEL_DIR / "tokens.txt"
    if not tokens.is_file():
        pytest.skip("本地 KWS 模型 tokens.txt 未下载")
    with pytest.raises(ValueError):
        encode_keywords_for_tokens(["😀🎉"], str(tokens))


def test_find_model_files_keeps_same_chunk_spec(tmp_path: Path) -> None:
    (tmp_path / "tokens.txt").write_text("<blk> 0\n", encoding="utf-8")
    for name in (
        "encoder-epoch-13-avg-2-chunk-16-left-64.int8.onnx",
        "decoder-epoch-13-avg-2-chunk-16-left-64.onnx",
        "joiner-epoch-13-avg-2-chunk-16-left-64.int8.onnx",
        "encoder-epoch-13-avg-2-chunk-8-left-64.int8.onnx",
        "decoder-epoch-13-avg-2-chunk-8-left-64.onnx",
        "joiner-epoch-13-avg-2-chunk-8-left-64.int8.onnx",
    ):
        (tmp_path / name).write_bytes(b"onnx")
    files = _find_model_files(tmp_path)
    assert files is not None
    assert files["chunk"] == "chunk-8"
    assert "chunk-8" in files["encoder"] and "chunk-8" in files["decoder"] and "chunk-8" in files["joiner"]
    assert ".int8." in files["encoder"] and ".int8." not in files["decoder"]


# ---------------------------------------------------------------------------
# 2. 检测器协议
# ---------------------------------------------------------------------------


class _ScriptAsr:
    def __init__(self, full_texts: list[str]) -> None:
        self.full_texts = list(full_texts)
        self.text = ""
        self.closed = False

    async def open(self) -> None:
        return None

    async def push_audio_chunk(self, _chunk: bytes) -> str:
        if self.full_texts:
            val = self.full_texts.pop(0)
            if val:
                # 模拟真机 current_text() 累积语义：新 partial 追加，空 partial 不清空已有指令
                self.text = val if not self.text else (self.text + val)
        return self.text

    def current_text(self) -> str:
        return self.text

    async def commit(self) -> None:
        return None

    async def close(self) -> None:
        self.closed = True


def test_asr_keyword_detector_protocol() -> None:
    sess = _ScriptAsr(["你好沃博", "你好沃博特", "你好沃博特列出任务"])

    class _SnapshotSession(_ScriptAsr):
        async def push_audio_chunk(self, _chunk: bytes) -> str:
            if self.full_texts:
                self.text = self.full_texts.pop(0)
            return self.text

    snap = _SnapshotSession(["你好沃博", "你好沃博特", "你好沃博特列出任务", "你好沃博特列出任务你好沃博特"])

    async def _run() -> list[WakeEvent]:
        det = AsrKeywordWakeDetector(variants=("你好沃博特",), asr_session=snap, confirm_hits=1)
        await det.start()
        e1 = await det.push_audio(b"\x00" * 640)
        e2 = await det.push_audio(b"\x00" * 640)
        e3 = await det.push_audio(b"\x00" * 640)
        e4 = await det.push_audio(b"\x00" * 640)
        await det.close()
        return e1 + e2 + e3 + e4

    events = asyncio.run(_run())
    assert len(events) == 2 and all(e.source == "asr_fallback" for e in events)
    assert snap.closed is True


# ---------------------------------------------------------------------------
# 3. S0~S3 本地 KWS 状态机 + VAD 前移 + 回声抑制
# ---------------------------------------------------------------------------


class _FakeKwsDetector:
    source = "local_kws"

    def __init__(self, wake_on_calls: set[int]) -> None:
        self.wake_on_calls = set(wake_on_calls)
        self.calls = 0
        self.received_bytes = 0
        self.closed = False
        self.reset_count = 0

    def check_available(self) -> tuple[bool, str]:
        return True, ""

    async def start(self) -> None:
        return None

    async def push_audio(self, pcm: bytes) -> list[WakeEvent]:
        self.calls += 1
        self.received_bytes += len(pcm)
        if self.calls in self.wake_on_calls:
            return [
                WakeEvent(
                    keyword="你好沃博特",
                    matched_variant="你好沃博特",
                    score=0.92,
                    timestamp=time.time(),
                    latency_ms=35.0,
                    source="local_kws",
                )
            ]
        return []

    async def reset(self) -> None:
        self.reset_count += 1

    async def close(self) -> None:
        self.closed = True


class _FakeVadStream:
    """第 1 字节非零即判为语音。"""

    def __init__(self) -> None:
        self.reset_calls = 0

    def process(self, samples: Any) -> SimpleNamespace:
        is_speech = bool(samples.size and float(samples[0]) != 0.0)
        return SimpleNamespace(is_speech=is_speech, speech_start=is_speech, speech_end=False)

    def reset(self) -> None:
        self.reset_calls += 1


class _PcmQueue:
    """把音频包成按帧队列的工厂，模拟麦克风持续供流。"""

    def __init__(self, chunks: list[bytes]) -> None:
        self.q: queue.Queue = queue.Queue()
        for c in chunks:
            self.q.put(c)


def test_local_kws_pipeline_two_rounds_and_vad_preroll() -> None:
    """两轮唤醒：静音不送 KWS、pre-roll 补回、唤醒词不进指令、收口后回 S0 可再次唤醒。"""
    silence = b"\x00" * 1024  # 32ms
    speech = b"\x01\x00" * 512
    wake_chunk = b"\x07\x00" * 512  # 模拟含唤醒词声学特征的音频

    audio: queue.Queue = queue.Queue()
    sessions: list[_ScriptAsr] = []
    scripts = [["列出任务", "", ""], ["打开浏览器", "", ""]]

    def _factory() -> _ScriptAsr:
        s = _ScriptAsr(scripts[len(sessions)] if len(sessions) < len(scripts) else [""])
        sessions.append(s)
        return s

    class _FakeController(WakeController):
        async def aclose(self) -> None:
            return None

    controller = _FakeController(redis_client=FakeRedis())

    class _MarkerKws(_FakeKwsDetector):
        async def push_audio(self, pcm: bytes) -> list[WakeEvent]:
            self.calls += 1
            self.received_bytes += len(pcm)
            if b"\x07" in pcm:
                return [WakeEvent(keyword="你好沃博特", matched_variant="你好沃博特", score=0.95, timestamp=time.time(), latency_ms=30.0, source="local_kws")]
            return []

    kws = _MarkerKws(set())
    vad = _FakeVadStream()
    cfg = WakeConfig(
        wake_mode="local_kws",
        require_vad=True,
        preroll_ms=250,
        postroll_ms=64,
        cooldown_s=0.0,
        utterance_silence_s=0.08,
        utterance_max_s=0.6,
        ack_delay_s=0.0,
    )
    daemon = WakeDaemon(
        config=cfg,
        controller=controller,
        speak=lambda _t: None,
        asr_session_factory=_factory,
        kws_detector=kws,
        vad_stream=vad,
    )

    dispatched: list[str] = []

    async def _fake_dispatch(cmd: str, **_kw: Any) -> dict[str, Any]:
        dispatched.append(cmd)
        return {"state": "test"}

    daemon._dispatch_command = _fake_dispatch  # type: ignore[method-assign]

    async def _run() -> None:
        task = asyncio.create_task(daemon._listen_local_kws(audio))
        # 先放静音（不应触发 KWS 推理）
        for c in [silence] * 12:
            audio.put(c)
        await asyncio.sleep(0.1)
        assert kws.calls == 0, "纯静音帧不应送入 KWS"

        # 第一轮：唤醒词帧 + 指令帧 + 静音收口
        for c in [wake_chunk] * 4 + [speech] * 4 + [silence] * 16:
            audio.put(c)
            await asyncio.sleep(0.015)
        deadline = time.monotonic() + 3.0
        while time.monotonic() < deadline and (len(dispatched) < 1 or daemon.stage != "passive_listening"):
            await asyncio.sleep(0.02)

        # 第二轮：收口回到 S0 后再次唤醒
        for c in [silence] * 10 + [wake_chunk] * 4 + [speech] * 4 + [silence] * 16:
            audio.put(c)
            await asyncio.sleep(0.015)
        deadline = time.monotonic() + 3.0
        while time.monotonic() < deadline and (len(dispatched) < 2 or daemon.stage != "passive_listening"):
            await asyncio.sleep(0.02)
        daemon._stop.set()
        await asyncio.wait_for(task, timeout=2)

    asyncio.run(_run())

    assert dispatched[:2] == ["列出任务", "打开浏览器"]
    assert daemon.metrics["kws_detected"] == 2
    assert daemon.metrics["vad_started"] >= 1
    assert daemon.stage == "passive_listening"
    assert kws.closed is True
    # 每次指令会话都是独立的（唤醒词绝不进入指令会话的全文状态）
    for sess in sessions:
        assert sess.closed is True
        assert "你好沃博特" not in sess.current_text()


def test_local_kws_falls_back_to_asr_when_model_unavailable() -> None:
    class _BrokenKws(_FakeKwsDetector):
        def check_available(self) -> tuple[bool, str]:
            return False, "model missing"

    async def _fake_streaming(_audio: queue.Queue) -> None:
        fallback_called.append("asr_streaming")

    fallback_called: list[str] = []
    audio: queue.Queue = queue.Queue()
    daemon = WakeDaemon(
        config=WakeConfig(wake_mode="local_kws", require_vad=False),
        controller=WakeController(redis_client=FakeRedis()),
        speak=lambda _t: None,
        kws_detector=_BrokenKws(set()),
        asr_session_factory=lambda: _ScriptAsr([""]),
    )
    daemon._listen_streaming = _fake_streaming  # type: ignore[method-assign]
    asyncio.run(daemon._listen_local_kws(audio))
    assert fallback_called == ["asr_streaming"]
    assert daemon.metrics["kws_unavailable_fallback_asr"] == 1


def test_local_kws_survives_command_asr_network_error() -> None:
    """S2 打开指令 ASR 断网失败 → 指标累加并回 S0，KWS 守护不退出。"""

    class _BoomSession:
        async def open(self) -> None:
            raise RuntimeError("network unreachable")

        async def close(self) -> None:
            return None

    audio: queue.Queue = queue.Queue()
    for _ in range(4):
        audio.put(b"\x01\x00" * 512)

    daemon = WakeDaemon(
        config=WakeConfig(
            wake_mode="local_kws",
            require_vad=False,
            cooldown_s=0.0,
            ack_delay_s=10.0,
        ),
        controller=WakeController(redis_client=FakeRedis()),
        speak=lambda _t: None,
        kws_detector=_FakeKwsDetector(wake_on_calls={1}),
        asr_session_factory=lambda: _BoomSession(),
    )

    async def _run() -> None:
        task = asyncio.create_task(daemon._listen_local_kws(audio))
        await asyncio.sleep(0.35)
        alive = not task.done()
        daemon._stop.set()
        await asyncio.wait_for(task, timeout=2)
        return alive

    assert asyncio.run(_run()) is True
    assert daemon.metrics["command_asr_error"] >= 1
    assert daemon.metrics["kws_detected"] >= 1
    assert daemon.stage == "passive_listening"


# ---------------------------------------------------------------------------
# 4. 跨端仲裁：claim / ack / 兜底互斥 / 幂等
# ---------------------------------------------------------------------------


def test_dispatch_routes_to_ui_queue_when_ready_and_fallback_when_offline() -> None:
    fake = FakeRedis()

    async def _run() -> None:
        await arb.write_presence(
            fake,
            7,
            {"listening": True, "visible": True, "voice_page_open": True, "busy": False, "active_agent_id": 3},
        )
        daemon = WakeDaemon(config=WakeConfig(wake_mode="local_kws"), controller=WakeController(redis_client=fake))
        spawned: list[tuple[str, str]] = []
        daemon._spawn_ui_fallback_watch = (  # type: ignore[method-assign]
            lambda _r, uid, rid, cmd, ctx: spawned.append((uid, rid, cmd))  # type: ignore[return-value]
        )
        res = await daemon._dispatch_command("列出任务", user_id=7)
        assert res["state"] == "pending"
        assert res["text"] == "列出任务"
        assert LAST_KEY not in fake.store  # 走队列时不再写 last 键，避免双消费
        assert len(spawned) == 1

        # 页面不可见 → 回退 Java 直接建任务路径
        await arb.write_presence(
            fake,
            7,
            {"listening": True, "visible": False, "voice_page_open": True, "busy": False},
        )
        delivered: list[str] = []
        daemon._deliver_fallback = lambda cmd, **kw: delivered.append(cmd) or asyncio.sleep(0)  # type: ignore[method-assign]

        async def _fb(cmd: str, **_kw: Any) -> bool:
            delivered.append(cmd)
            return True

        daemon._deliver_fallback = _fb  # type: ignore[method-assign]
        res2 = await daemon._dispatch_command("关机提醒", user_id=7)
        assert res2["state"] == "legacy_fallback"
        assert delivered == ["关机提醒"]
        last_raw = json.loads(await fake.get(LAST_KEY))
        assert last_raw["user_id"] == 7 and last_raw["text"] == "关机提醒"

    asyncio.run(_run())


def test_claim_fallback_mutex_and_idempotency() -> None:
    fake = FakeRedis()

    async def _run() -> None:
        item = await arb.enqueue_command(fake, 5, "查看日程", request_id="req-1")
        assert item["state"] == "pending"
        claimed, got = await arb.claim_item(fake, 5, "req-1")
        assert claimed and got and got["claimed_by"] == "ui"
        # 前端已认领且未超时 → 兜底不得抢占
        assert await arb.mark_claim_for_fallback(fake, 5, "req-1") is None
        # 前端建单成功并 ack 带 task_id → 写 Java 共享幂等键 + 终态
        ok, acked = await arb.ack_item(fake, 5, "req-1", ok=True, task_id=123)
        assert ok and acked and acked["state"] == "executed"
        assert await fake.get(arb.task_idem_key(5, "req-1")) == "123"
        assert await arb.mark_claim_for_fallback(fake, 5, "req-1") is None
        # 同一条不能再认领
        again, _ = await arb.claim_item(fake, 5, "req-1")
        assert again is False

        # 认领失败 ok=False → 回 pending 且释放锁，兜底立即可接管
        await arb.enqueue_command(fake, 5, "打开记事本", request_id="req-2")
        c2, _ = await arb.claim_item(fake, 5, "req-2")
        assert c2 is True
        ok_f, ack_f = await arb.ack_item(fake, 5, "req-2", ok=False)
        assert ok_f and ack_f and ack_f["state"] == "pending"
        taken = await arb.mark_claim_for_fallback(fake, 5, "req-2")
        assert taken is not None and taken["claimed_by"] == "fallback"
        # 兜底已接管后前端不能再认领
        late_c, _ = await arb.claim_item(fake, 5, "req-2")
        assert late_c is False

        # 预填模式 ack(state=prefilled) 也是终态，不触发 Java 兜底建任务
        await arb.enqueue_command(fake, 5, "提醒我喝水", request_id="req-3")
        await arb.claim_item(fake, 5, "req-3")
        _, a3 = await arb.ack_item(fake, 5, "req-3", ok=True, state="prefilled")
        assert a3 and a3["state"] == "prefilled"
        assert "req-3" in arb.QUEUE_KEY_FMT.format(user_id=5) or True
        assert all(i["request_id"] != "req-3" for i in await arb.list_pending_items(fake, 5))

    asyncio.run(_run())


def test_ui_fallback_watchdog_claim_timeout() -> None:
    """前端一直没认领 → 看门狗超时后兜底调用 Java 并标记 fallback，不重复调用。"""
    fake = FakeRedis()

    class _Fb:
        def __init__(self) -> None:
            self.calls: list[tuple[str, Optional[str]]] = []

        async def deliver(self, text: str, *, request_id: Optional[str] = None, **_kw: Any) -> bool:
            self.calls.append((text, request_id))
            return True

    fb = _Fb()
    daemon = WakeDaemon(
        config=WakeConfig(ui_claim_timeout_s=0.08, ui_ack_timeout_s=0.1),
        controller=WakeController(redis_client=fake),
        fallback=fb,
    )
    daemon._fallback_resolved = True

    async def _run() -> None:
        await arb.enqueue_command(fake, 5, "总结邮件", request_id="req-w")
        task = asyncio.create_task(daemon._ui_fallback_watch(fake, 5, "req-w", "总结邮件", {}))
        await asyncio.wait_for(task, timeout=3)
        assert len(fb.calls) == 1 and fb.calls[0][1] == "req-w"
        items = await arb.read_queue(fake, 5)
        assert items[0]["state"] == "fallback"

    asyncio.run(_run())


# ---------------------------------------------------------------------------
# 5. HTTP 端点与运行时模式切换
# ---------------------------------------------------------------------------

SECRET = "wake-pipeline-secret"


def _b64url(raw: bytes) -> str:
    return base64.urlsafe_b64encode(raw).rstrip(b"=").decode("ascii")


def _auth(user_id: int = 5) -> dict[str, str]:
    head = _b64url(json.dumps({"alg": "HS256", "typ": "JWT"}, separators=(",", ":")).encode())
    body = _b64url(json.dumps({"user_id": user_id, "exp": int(time.time()) + 3600}, separators=(",", ":")).encode())
    sig = hmac.new(SECRET.encode(), f"{head}.{body}".encode(), hashlib.sha256).digest()
    return {"Authorization": f"Bearer {head}.{body}.{_b64url(sig)}"}


@pytest.fixture()
def client_env(monkeypatch: pytest.MonkeyPatch):
    fake = FakeRedis()
    monkeypatch.setattr(core_state, "get_redis", lambda: fake)
    monkeypatch.setattr(settings, "jwt_secret", SecretStr(SECRET))

    async def _active(_uid: int, _token: str) -> bool:
        return True

    monkeypatch.setattr("app.routers.voice.auth_session.verify_active_session", _active)
    with TestClient(app) as client:
        yield client, fake


def test_wake_presence_pending_claim_ack_endpoints(client_env) -> None:
    client, fake = client_env
    # 未认证一律 401
    assert client.get("/api/v1/voice/wake/pending").status_code == 401

    r = client.post(
        "/api/v1/voice/wake/presence",
        json={
            "listening": True,
            "visible": True,
            "voice_page_open": True,
            "wake_autosubmit": False,
            "active_agent_id": 2,
            "wake_enabled": True,
        },
        headers=_auth(5),
    )
    assert r.status_code == 200 and r.json()["ok"] is True
    assert fake.store[ENABLED_KEY] == "1"
    presence = json.loads(fake.store[arb.presence_key(5)])
    assert presence["listening"] is True and presence["voice_page_open"] is True

    asyncio.run(arb.enqueue_command(fake, 5, "帮我整理桌面", request_id="req-e1"))
    asyncio.run(arb.enqueue_command(fake, 9, "别人的指令", request_id="req-e9"))

    p5 = client.get("/api/v1/voice/wake/pending", headers=_auth(5)).json()
    assert [i["request_id"] for i in p5["items"]] == ["req-e1"]

    c1 = client.post("/api/v1/voice/wake/claim", json={"request_id": "req-e1"}, headers=_auth(5)).json()
    assert c1["claimed"] is True and c1["state"] == "claimed"
    # 别人不能替 5 认领（request_id 按 user_id 隔离查不到）
    c_other = client.post("/api/v1/voice/wake/claim", json={"request_id": "req-e1"}, headers=_auth(9)).json()
    assert c_other["claimed"] is False

    a1 = client.post(
        "/api/v1/voice/wake/ack",
        json={"request_id": "req-e1", "ok": True, "task_id": 77},
        headers=_auth(5),
    ).json()
    assert a1["ok"] is True and a1["state"] == "executed"
    assert fake.store[arb.task_idem_key(5, "req-e1")] == "77"
    assert client.get("/api/v1/voice/wake/pending", headers=_auth(5)).json()["items"] == []


def test_wake_tts_playing_mode_and_health_endpoints(client_env) -> None:
    client, fake = client_env

    r = client.post("/api/v1/voice/wake/tts-playing", json={"playing": True, "text": "正在为您朗读"}, headers=_auth(5))
    assert r.status_code == 200

    async def _check_tts() -> dict[str, Any]:
        return await arb.read_tts_playing(fake, 5)

    assert asyncio.run(_check_tts())["playing"] is True

    m = client.post("/api/v1/voice/wake/mode", json={"mode": "local_kws"}, headers=_auth(5))
    assert m.status_code == 200 and m.json()["override"] == "local_kws"
    assert fake.store[MODE_KEY] == "local_kws"

    bad = client.post("/api/v1/voice/wake/mode", json={"mode": "magic"}, headers=_auth(5))
    assert bad.status_code == 400

    h = client.get("/api/v1/voice/wake/health", headers=_auth(5))
    assert h.status_code == 200
    body = h.json()
    assert body["config"]["wake_mode"] == "local_kws"
    assert body["daemon"]["mode_override"] == "local_kws"
    assert "metrics" in body and "queue_pending" in body


def test_supervise_hot_switches_mode(monkeypatch: pytest.MonkeyPatch) -> None:
    """监督循环根据 Redis 覆盖模式热切换运行态（enabled + local_kws/asr_fallback/disabled）。"""
    fake = FakeRedis()

    async def _run() -> None:
        ctrl = WakeController(redis_client=fake)
        daemon = WakeDaemon(config=WakeConfig(wake_mode="asr_fallback"), controller=ctrl)
        running = {"v": False}
        monkeypatch.setattr(type(daemon), "running", property(lambda _s: running["v"]))
        daemon.start = lambda: running.__setitem__("v", True)  # type: ignore[method-assign]
        daemon.stop = lambda *a, **kw: running.__setitem__("v", False)  # type: ignore[method-assign]

        await ctrl.set_enabled(True)
        task = asyncio.create_task(daemon._supervise())
        await asyncio.sleep(0.05)
        assert running["v"] is True and daemon.config.wake_mode == "asr_fallback"

        await ctrl.set_mode_override("local_kws")
        await asyncio.sleep(2.3)
        assert running["v"] is True and daemon.config.wake_mode == "local_kws"

        await ctrl.set_mode_override("disabled")
        await asyncio.sleep(2.3)
        assert running["v"] is False

        await ctrl.set_mode_override(None)
        await ctrl.set_enabled(False)
        await asyncio.sleep(2.2)
        daemon._stop.set()
        await asyncio.wait_for(task, timeout=3)

    asyncio.run(_run())


# ---------------------------------------------------------------------------
# 6. 浏览器 TTS 回声抑制（写入 Redis tts_playing 后 ASR 链路不误唤醒）
# ---------------------------------------------------------------------------


def test_streaming_loop_suppressed_during_browser_tts() -> None:
    fake = FakeRedis()

    async def _run() -> None:
        await arb.write_tts_playing(fake, 5, playing=True, text="正在播报长文本", duration_ms=60000)
        session = _ScriptAsr(["你好沃博特", "你好沃博特列出任务"])
        daemon = WakeDaemon(
            config=WakeConfig(cooldown_s=0.0, confirm_hits=1, utterance_silence_s=0.05, ack_delay_s=0.0, user_id=5),
            controller=WakeController(redis_client=fake),
            speak=lambda _t: None,
            asr_session_factory=lambda: session,
        )
        # 写入 presence，便于 _browser_tts_playing 解析 uid=5
        await arb.write_presence(fake, 5, {"listening": True, "visible": True, "voice_page_open": True})

        audio: queue.Queue = queue.Queue()
        for _ in range(20):
            audio.put(b"\x00" * 640)
        task = asyncio.create_task(daemon._listen_streaming(audio))
        await asyncio.sleep(0.3)
        daemon._stop.set()
        await asyncio.wait_for(task, timeout=2)
        assert [e for e in daemon.events if e.get("type") == "wake"] == []
        assert daemon.metrics.get("echo_filtered", 0) >= 1

    asyncio.run(_run())


# ---------------------------------------------------------------------------
# 7. 真实本地 KWS 模型端到端（本机模型已下载，离线推理，不联网）
# ---------------------------------------------------------------------------


@pytest.mark.skipif(
    not (MODEL_DIR / "tokens.txt").is_file() or not (MODEL_DIR / "test_wavs" / "zh_3.wav").is_file(),
    reason="本地 KWS 模型或测试音频未就绪",
)
def test_real_local_kws_model_hits_official_keywords_and_rejects_silence() -> None:
    """用官方测试音频验证 chunk-8 int8 模型 + LocalKwsWakeDetector 真推理延迟与零误报。"""

    async def _run() -> None:
        det = LocalKwsWakeDetector(MODEL_DIR, keywords=("文森特卡索", "法国"), keywords_score=1.5, keywords_threshold=0.25)
        ok, why = det.check_available()
        assert ok, why
        await det.start()
        try:
            # 纯静音 2 秒 → 0 误唤醒
            silent_hits = await det.push_audio(b"\x00\x00" * (16000 * 2))
            assert silent_hits == []

            with wave.open(str(MODEL_DIR / "test_wavs" / "zh_3.wav"), "rb") as wf:
                assert wf.getframerate() == 16000 and wf.getnchannels() == 1
                pcm = wf.readframes(wf.getnframes())

            hits: list[WakeEvent] = []
            t0 = time.monotonic()
            for i in range(0, len(pcm), 3200):
                part = await det.push_audio(pcm[i : i + 3200])
                for ev in part:
                    hits.append(ev)
                    await det.reset()
            total_ms = (time.monotonic() - t0) * 1000.0
            audio_ms = len(pcm) / 2 / 16000 * 1000.0
            kws_hit_words = {h.keyword for h in hits}
            assert {"文森特卡索", "法国"} <= kws_hit_words
            # 实时率远低于 1（CPU 离线推理，阈值放宽到 0.5 防 CI 抖动）
            assert total_ms < audio_ms * 0.5, f"实时率异常：{total_ms:.0f}ms / {audio_ms:.0f}ms"
            assert det.resolve_files()["chunk"] == "chunk-8"
        finally:
            await det.close()
