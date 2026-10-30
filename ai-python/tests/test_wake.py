"""唤醒守护的纯逻辑测试（不碰真麦克风 / 不连 Redis）。"""

from __future__ import annotations

import queue

from app.services.wake import (
    DEFAULT_VARIANTS,
    WakeConfig,
    WakeController,
    WakeDaemon,
    _chunk_rms,
    find_wake_span,
    match_wake,
    normalize_text,
    strip_wake,
)


def test_chunk_rms_measures_pcm_level() -> None:
    """心跳日志依赖它区分「麦克风没数据」和「识别没出字」。"""
    import array

    assert _chunk_rms(b"") == 0.0
    assert _chunk_rms(b"\x00\x00" * 10) == 0.0
    half_scale = array.array("h", [16384] * 10).tobytes()
    assert 0.4 < _chunk_rms(half_scale) < 0.6


def test_normalize_strips_punctuation_and_spaces() -> None:
    assert normalize_text("你好，沃博特！") == "你好沃博特"
    assert normalize_text("  Hey, Verbot.  ") == "heyverbot"
    assert normalize_text("") == ""


def test_match_wake_accepts_partial_and_variants() -> None:
    # 流式 ASR 的 partial 会把唤醒词切碎，前缀命中也要能唤醒
    assert match_wake("你好沃博") == "你好沃博特"
    assert match_wake("嗯，你好，沃博特，帮我列个文件") == "你好沃博特"
    assert match_wake("您好 沃博特") == "您好沃博特"
    # 太短的前缀不算，避免「沃」「博」误触
    assert match_wake("沃博") is None


def test_match_wake_ignores_unrelated_speech() -> None:
    assert match_wake("今天天气不错") is None
    assert match_wake("") is None


def test_match_wake_tolerates_homophone_after_greeting() -> None:
    """实测 DashScope 把「沃博特」识别成「霍伯特」，精确匹配会永远唤不醒。"""
    assert match_wake("你好，霍伯特") == "你好沃博特"
    assert match_wake("您好霍博特列出任务") == "您好沃博特"


def test_match_wake_rejects_homophone_inside_long_sentence() -> None:
    """长句里的近似片段不能当唤醒：「个博特」与核心词也只差一个字。"""
    assert match_wake("请帮我开发一个博特机器人项目") is None


def test_find_wake_span_points_past_the_wake_word() -> None:
    matched, cut = find_wake_span("你好，霍伯特列出任务列表")
    assert matched == "你好沃博特"
    assert cut == len("你好霍伯特")


def test_strip_wake_keeps_instruction_in_same_sentence() -> None:
    """唤醒词和指令说成一句时，必须剪掉唤醒词而不是丢掉整句。"""
    assert strip_wake("你好，霍伯特列出任务列表") == "列出任务列表"
    assert strip_wake("嗯，你好，沃博特，帮我列个文件") == "帮我列个文件"
    assert strip_wake("今天天气不错") == "今天天气不错"


def _daemon(**kwargs) -> WakeDaemon:
    return WakeDaemon(
        config=WakeConfig(cooldown_s=0.0),
        speak=lambda _text: None,
        **kwargs,
    )


def test_handle_chunk_speaks_once_per_wake() -> None:
    spoken: list[str] = []
    daemon = _daemon(transcriber=lambda _chunk: "你好，沃博特")
    daemon.speak = spoken.append

    daemon.handle_chunk(b"\x00\x01")

    assert spoken == ["我在，请说"]
    assert [e["type"] for e in daemon.events] == ["wake", "reply"]


def test_handle_chunk_respects_cooldown() -> None:
    """同一句话反复命中时只应播报一次（cooldown 防抖）。"""
    spoken: list[str] = []
    daemon = WakeDaemon(
        config=WakeConfig(cooldown_s=60.0),
        speak=spoken.append,
        transcriber=lambda _chunk: "沃博特",
    )

    daemon.handle_chunk(b"\x00")
    daemon.handle_chunk(b"\x00")

    assert spoken == ["我在，请说"]


def test_handle_chunk_swallows_transcriber_errors() -> None:
    """识别失败不能把守护带崩。"""

    def _boom(_chunk: bytes) -> str:
        raise RuntimeError("upstream down")

    daemon = _daemon(transcriber=_boom)
    daemon.handle_chunk(b"\x00")

    assert daemon.events == []


def test_run_stops_when_queue_drains_and_flag_set() -> None:
    """守护线程能被 stop() 干净地叫停（不依赖真实音频设备）。"""
    daemon = _daemon(audio_source=queue.Queue, transcriber=lambda _c: "")
    daemon.start()
    assert daemon.running
    daemon.stop()
    assert not daemon.running


def test_variants_cover_plain_name() -> None:
    assert "沃博特" in DEFAULT_VARIANTS


class _FakeRedis:
    def __init__(self) -> None:
        self.store: dict[str, str] = {}

    async def get(self, key: str):
        return self.store.get(key)

    async def set(self, key: str, value: str, **_kwargs) -> None:
        self.store[key] = value


class _FakeSession:
    """按脚本返回 partial；不连 dashscope。"""

    def __init__(self, script: list[str]) -> None:
        self.script = script
        self.commits = 0
        self.closed = False

    async def open(self) -> None:
        return None

    async def push_audio_chunk(self, _chunk: bytes):
        return self.script.pop(0) if self.script else None

    async def commit(self) -> None:
        self.commits += 1

    async def close(self) -> None:
        self.closed = True

    def current_text(self) -> str:
        return ""


def _feed(audio: queue.Queue, count: int = 120, interval: float = 0.01) -> None:
    """持续送流：真实麦克风是连续补数据的，唤醒时的防自听会丢掉积压部分。"""
    import threading
    import time

    def _run() -> None:
        for _ in range(count):
            audio.put(b"\x00\x00")
            time.sleep(interval)

    threading.Thread(target=_run, daemon=True).start()


def test_streaming_loop_wakes_then_publishes_utterance() -> None:
    """流式链路：partial 命中唤醒 → 收一句 → 写 Redis（不需要麦克风与网络）。"""
    import asyncio

    session = _FakeSession(["你好沃博", "列一下文件", ""])
    spoken: list[str] = []
    controller = WakeController(redis_client=_FakeRedis())
    daemon = WakeDaemon(
        config=WakeConfig(cooldown_s=0.0, utterance_silence_s=0.05, utterance_max_s=0.5),
        controller=controller,
        speak=spoken.append,
        audio_source=queue.Queue,
        asr_session_factory=lambda: session,
    )
    audio: queue.Queue = queue.Queue()
    _feed(audio)

    async def _run() -> None:
        task = asyncio.create_task(daemon._listen_streaming(audio))
        await asyncio.sleep(0.5)
        daemon._stop.set()
        await asyncio.wait_for(task, timeout=2)

    asyncio.run(_run())

    assert spoken == ["我在，请说"]
    assert [e["type"] for e in daemon.events][:2] == ["wake", "reply"]
    assert session.closed is True
    last = asyncio.run(controller.last_utterance())
    assert last is not None and "列一下文件" in last["text"]


def test_streaming_loop_ignores_resent_sentence() -> None:
    """实测：commit 后上游把同一句从头重发，不能二次唤醒、也不能把唤醒词混进指令。"""
    import asyncio

    session = _FakeSession(["你好，霍伯特", "你好，霍伯特列出", "你好，霍伯特列出任务", ""])
    spoken: list[str] = []
    controller = WakeController(redis_client=_FakeRedis())
    daemon = WakeDaemon(
        config=WakeConfig(cooldown_s=0.0, utterance_silence_s=0.05, utterance_max_s=0.5),
        controller=controller,
        speak=spoken.append,
        audio_source=queue.Queue,
        asr_session_factory=lambda: session,
    )
    audio: queue.Queue = queue.Queue()
    _feed(audio)

    async def _run() -> None:
        task = asyncio.create_task(daemon._listen_streaming(audio))
        await asyncio.sleep(0.5)
        daemon._stop.set()
        await asyncio.wait_for(task, timeout=2)

    asyncio.run(_run())

    assert spoken == ["我在，请说"]
    assert [e["type"] for e in daemon.events] == ["wake", "reply", "utterance"]
    last = asyncio.run(controller.last_utterance())
    assert last is not None and last["text"] == "列出任务"


def test_streaming_loop_reopens_asr_session_after_wake() -> None:
    """防自听：唤醒后丢弃积压音频，但**不**重建识别会话。

    重建会话实测要 ~3 秒，那段死时间会把用户紧跟着说的前半句挤掉。
    """
    import asyncio

    session = _FakeSession(["你好沃博"])
    created: list[_FakeSession] = []

    def _factory() -> _FakeSession:
        created.append(session)
        return session

    daemon = WakeDaemon(
        config=WakeConfig(cooldown_s=0.0, utterance_silence_s=0.01, utterance_max_s=0.2),
        controller=WakeController(redis_client=_FakeRedis()),
        speak=lambda _text: None,
        audio_source=queue.Queue,
        asr_session_factory=_factory,
    )
    audio: queue.Queue = queue.Queue()
    _feed(audio)

    async def _run() -> None:
        task = asyncio.create_task(daemon._listen_streaming(audio))
        await asyncio.sleep(0.3)
        daemon._stop.set()
        await asyncio.wait_for(task, timeout=2)

    asyncio.run(_run())

    assert created == [session]
    assert session.closed is True


def test_streaming_loop_keeps_command_spoken_after_wake_word() -> None:
    """唤醒词和指令在同一句里：指令不能被剪掉，也不能被截断。"""
    import asyncio

    session = _FakeSession(["你好，沃博特列出", "你好，沃博特列出任务列表", ""])
    controller = WakeController(redis_client=_FakeRedis())
    daemon = WakeDaemon(
        config=WakeConfig(cooldown_s=0.0, utterance_silence_s=0.05, utterance_max_s=0.5),
        controller=controller,
        speak=lambda _text: None,
        audio_source=queue.Queue,
        asr_session_factory=lambda: session,
    )
    audio: queue.Queue = queue.Queue()
    _feed(audio)

    async def _run() -> None:
        task = asyncio.create_task(daemon._listen_streaming(audio))
        await asyncio.sleep(0.5)
        daemon._stop.set()
        await asyncio.wait_for(task, timeout=2)

    asyncio.run(_run())

    assert [e["type"] for e in daemon.events] == ["wake", "reply", "utterance"]
    last = asyncio.run(controller.last_utterance())
    assert last is not None and last["text"] == "列出任务列表"