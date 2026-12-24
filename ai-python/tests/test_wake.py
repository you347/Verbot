"""唤醒守护的纯逻辑测试（不碰真麦克风 / 不连 Redis）。"""

from __future__ import annotations

import json
import os
import queue

from app.services.wake import (
    DEFAULT_VARIANTS,
    WakeConfig,
    WakeController,
    WakeDaemon,
    _chunk_rms,
    _describe_exception,
    find_wake_span,
    match_wake,
    normalize_text,
    strip_reply_echo,
    strip_wake,
)


def test_describe_exception_walks_the_cause_chain() -> None:
    """Java 停机时日志必须是可读的 connect refused，而不是「静默失败」。

    httpx 顶层只有 ``All connection attempts failed``，真正的原因（WinError
    10061 / 目标计算机积极拒绝）在更深的 ``__cause__`` 里。
    """
    try:
        try:
            try:
                raise ConnectionRefusedError(
                    "[WinError 10061] 由于目标计算机积极拒绝，无法连接。"
                )
            except ConnectionRefusedError as inner:
                raise OSError("connect failed") from inner
        except OSError as mid:
            raise RuntimeError("All connection attempts failed") from mid
    except RuntimeError as exc:
        detail = _describe_exception(exc)

    assert "All connection attempts failed" in detail
    assert "WinError 10061" in detail
    assert _describe_exception(RuntimeError("")) == ""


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
        config=WakeConfig(cooldown_s=0.0, confirm_hits=1),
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


def _replay_wake(monkeypatch, frames: list[tuple[float, str | None]]) -> list[dict]:
    """按相对秒数重放 ASR 全文；只替换 wake 模块的时钟，不影响 asyncio。"""
    import asyncio
    import time
    from types import SimpleNamespace
    from unittest.mock import AsyncMock

    from app.services import wake

    session = _FullTextSession([text for _, text in frames])
    daemon = WakeDaemon(
        config=WakeConfig(confirm_hits=1),
        controller=WakeController(redis_client=_FakeRedis()),
        speak=lambda _: None,
        audio_source=queue.Queue,
        asr_session_factory=lambda: session,
    )
    monkeypatch.setattr(daemon, "_deliver_fallback", AsyncMock())
    # The streaming loop asks for monotonic time both before and after each
    # audio chunk.  Drive the clock from the chunk currently being replayed,
    # rather than indexing ``frames`` from ``session.pushed`` (which already
    # points past the last frame after the final push).
    replay_time = [100.0]
    clock = SimpleNamespace(monotonic=lambda: replay_time[0], time=time.time)
    monkeypatch.setattr(wake, "time", clock)

    class _ReplayQueue(queue.Queue):
        def get_nowait(self):
            frame_index = min(session.pushed, len(frames) - 1)
            replay_time[0] = 100 + frames[frame_index][0]
            if session.pushed == len(frames) - 1:
                daemon._stop.set()  # 当前帧处理完毕后退出
            return b"\x00\x00"

    asyncio.run(daemon._listen_streaming(_ReplayQueue()))
    return list(daemon.events)


def test_wake_replay_timeout_consumes_only_old_wake(monkeypatch) -> None:
    events = _replay_wake(monkeypatch, [
        (0, "你好沃博特"), (1, None), (13, None), (14, None),
        (15, "你好沃博特。你好沃博特列出任务"), (16, None),
    ])
    assert [e["type"] for e in events] == ["wake", "reply", "wake", "utterance"]
    assert events[-1]["text"] == "列出任务"


def test_wake_replay_inline_command_needs_no_reply_or_echo_filter(monkeypatch) -> None:
    events = _replay_wake(monkeypatch, [
        (0, "你好沃博特我在哪里"), (0.7, None), (1, None),
    ])
    assert [e["type"] for e in events] == ["wake", "utterance"]
    assert events[-1]["text"] == "我在哪里"


def test_wake_replay_echo_alone_keeps_window_open(monkeypatch) -> None:
    events = _replay_wake(monkeypatch, [
        (0, "你好沃博特"), (0.7, "你好沃博特。"),
        (1, "你好沃博特。我在，请说。"), (2, None),
        (3, "你好沃博特。我在，请说。列出任务"), (4, None),
    ])
    assert [e["type"] for e in events] == ["wake", "reply", "utterance"]
    assert events[-1]["text"] == "列出任务"


def test_wake_replay_accepts_corrected_repeat(monkeypatch) -> None:
    events = _replay_wake(monkeypatch, [
        (0, "你好沃博特列出列出任务"), (0.2, "你好沃博特列出任务"), (1.2, None),
    ])
    assert [e["type"] for e in events] == ["wake", "utterance"]
    assert events[-1]["text"] == "列出任务"


def test_wake_replay_preserves_unrevised_repetition(monkeypatch) -> None:
    events = _replay_wake(monkeypatch, [(0, "你好沃博特2020年发生了什么"), (1, None)])
    assert events[-1]["text"] == "2020年发生了什么"


def test_handle_chunk_respects_cooldown() -> None:
    """同一句话反复命中时只应播报一次（cooldown 防抖）。"""
    spoken: list[str] = []
    daemon = WakeDaemon(
        config=WakeConfig(cooldown_s=60.0, confirm_hits=1),
        speak=spoken.append,
        transcriber=lambda _chunk: "沃博特",
    )

    daemon.handle_chunk(b"\x00")
    daemon.handle_chunk(b"\x00")

    assert spoken == ["我在，请说"]


def test_handle_chunk_waits_for_consecutive_hits() -> None:
    """连续命中确认：单次孤立命中不播报，连续两次才播报（默认 2 次）。"""
    spoken: list[str] = []
    daemon = WakeDaemon(
        config=WakeConfig(cooldown_s=0.0),
        speak=spoken.append,
        transcriber=lambda _chunk: "你好沃博特",
    )

    daemon.handle_chunk(b"\x00")
    assert spoken == []
    assert daemon.events == []

    daemon.handle_chunk(b"\x00")
    assert spoken == ["我在，请说"]
    assert [e["type"] for e in daemon.events] == ["wake", "reply"]


def test_handle_chunk_confirm_counter_resets_on_miss() -> None:
    """必须「连续」命中：中间夹一句无关话就清零，不能攒成一次唤醒。"""
    spoken: list[str] = []
    script = ["你好沃博特", "今天天气不错", "你好沃博特"]
    daemon = WakeDaemon(
        config=WakeConfig(cooldown_s=0.0, confirm_hits=2),
        speak=spoken.append,
        transcriber=lambda _chunk: script.pop(0) if script else "",
    )

    for _ in range(3):
        daemon.handle_chunk(b"\x00")

    assert spoken == []
    assert daemon.events == []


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


def test_daemon_writes_mic_state_file(tmp_path) -> None:
    """status 三态靠这个文件：listening 落盘、stop() 收尾必须改回 stopped。"""
    state_file = tmp_path / "wake.state.json"
    daemon = _daemon(state_file=str(state_file))

    daemon._set_mic_state("listening")
    payload = json.loads(state_file.read_text(encoding="utf-8"))
    assert payload["state"] == "listening"
    assert payload["pid"] == os.getpid()
    # 兜底配置由守护自己落盘：status 另开 shell 看不到注入的环境变量，只能读它。
    assert "enabled" in payload["fallback"]

    daemon.stop()
    assert json.loads(state_file.read_text(encoding="utf-8"))["state"] == "stopped"


def test_daemon_reports_busy_mic() -> None:
    """录音设备被别的程序占用时，状态要是 busy 而不是 error（运维要区别对待）。"""

    def _busy() -> queue.Queue:
        raise RuntimeError("Unanticipated host error: device or resource busy")

    daemon = _daemon(audio_source=_busy)
    daemon._run()

    assert daemon.mic_state == "busy"
    assert "busy" in daemon.mic_error.lower()
    assert daemon.events == []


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
    """持续送流：真实麦克风是连续补数据的，播报应答期间也不能断。"""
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
        config=WakeConfig(
            cooldown_s=0.0,
            confirm_hits=1,
            utterance_silence_s=0.05,
            utterance_max_s=0.5,
            ack_delay_s=0.0,
        ),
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
        config=WakeConfig(
            cooldown_s=0.0, utterance_silence_s=0.05, utterance_max_s=0.5, ack_delay_s=0.0
        ),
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


class _AccumulatingSession(_FakeSession):
    """复刻真机 ``current_text()`` 语义：同一个会话里只累加、不清空。"""

    def __init__(self, script: list[str]) -> None:
        super().__init__(script)
        self.text = ""

    async def push_audio_chunk(self, chunk: bytes):
        partial = await super().push_audio_chunk(chunk)
        if partial:
            self.text = f"{self.text}{partial}"
        return partial

    def current_text(self) -> str:
        return self.text


def test_streaming_loop_can_wake_twice_in_one_asr_session() -> None:
    """同一 ASR 会话必须能连续唤醒多次。

    真机实测：流式 ASR 的全文只累加不清空，旧文本永远以唤醒词开头。若
    ``woken_prefix`` 只在「全文不再以它开头」时才清零，就等于「一个会话只能
    唤醒一次」——第二句唤醒词之后整份日志只剩心跳。
    """
    import asyncio

    session = _AccumulatingSession(
        [
            "你好沃博",
            "你好沃博特列出任务",
            "",
            "",
            "",
            "",
            "",
            "你好沃博特。列出任务列表",
            "",
            "",
            "",
            "",
            "",
        ]
    )
    spoken: list[str] = []
    controller = WakeController(redis_client=_FakeRedis())
    daemon = WakeDaemon(
        config=WakeConfig(
            cooldown_s=0.0,
            confirm_hits=1,
            utterance_silence_s=0.05,
            utterance_max_s=0.5,
            ack_delay_s=0.0,
        ),
        controller=controller,
        speak=spoken.append,
        audio_source=queue.Queue,
        asr_session_factory=lambda: session,
    )
    audio: queue.Queue = queue.Queue()
    _feed(audio, count=60)

    async def _run() -> None:
        import time

        task = asyncio.create_task(daemon._listen_streaming(audio))
        # 等待两次唤醒事件齐全再停，避免高负载下固定 sleep 不够导致时序 flake。
        deadline = time.monotonic() + 4.0
        while time.monotonic() < deadline and len(daemon.events) < 6:
            await asyncio.sleep(0.02)
        daemon._stop.set()
        await asyncio.wait_for(task, timeout=2)

    asyncio.run(_run())

    assert [e["type"] for e in daemon.events] == [
        "wake",
        "reply",
        "utterance",
        "wake",
        "reply",
        "utterance",
    ]
    assert spoken == ["我在，请说", "我在，请说"]


class _FullTextSession(_FakeSession):
    """按脚本直接给「全文」，``None`` 表示保持上一轮全文不变。

    专门用来复刻上游重新定稿：新全文不再以旧前缀逐字开头。
    ``pushed`` 记录已消费的音频块数：主循环是先 ``push`` 再判定，所以「下一块
    已被消费」就等于「上一块的唤醒判定已经跑完」，测试可以不靠 sleep 断言时序。
    """

    def __init__(self, script: list[str | None]) -> None:
        super().__init__([])  # type: ignore[arg-type]
        self.script: list[str | None] = script
        self.text = ""
        self.pushed = 0

    async def push_audio_chunk(self, _chunk: bytes):
        self.pushed += 1
        value = self.script.pop(0) if self.script else None
        if value is not None:
            self.text = value
        return value

    def current_text(self) -> str:
        return self.text


def test_streaming_loop_does_not_replay_consumed_text_after_rewrite() -> None:
    """收口后上游改写前缀 → 锚点失效，不能把已消费的文本再当成新指令。

    真机实测：一次成功建单后，ASR 把全文重新定稿（前缀不再逐字相同），旧实现
    把锚点清空 → 增量退回整段全文 → 3 秒内又建了一条 115 字的垃圾任务。

    时序必须由事件驱动：改写句只能在「确认已收口」之后才送下去。旧写法按 10ms
    间隔喂流，改写句恰好落在 ``utterance_silence_s=0.05`` 的边界上，机器一忙就
    先于静音判定被消费（``collected`` 被改写句覆盖），测到的是收口的另一种走法
    而不是本用例要验证的语义。
    """
    import asyncio
    import time

    session = _FullTextSession(["你好沃博", "你好沃博特列出任务"])
    controller = WakeController(redis_client=_FakeRedis())
    daemon = WakeDaemon(
        config=WakeConfig(
            cooldown_s=0.0,
            confirm_hits=1,
            utterance_silence_s=0.05,
            utterance_max_s=0.5,
            ack_delay_s=0.0,
        ),
        controller=controller,
        speak=lambda _text: None,
        audio_source=queue.Queue,
        asr_session_factory=lambda: session,
    )
    audio: queue.Queue = queue.Queue()

    async def _wait_for(predicate, *, timeout: float = 2.0) -> None:
        """等条件成立；超时即失败，不能用固定 sleep 掩盖「根本没跑到」。"""
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            if predicate():
                return
            await asyncio.sleep(0.005)
        raise AssertionError("等待条件超时")

    async def _run() -> None:
        task = asyncio.create_task(daemon._listen_streaming(audio))
        # 阶段一：唤醒 + 静音收口，等真实事件，不按墙钟猜
        audio.put(b"\x00\x00")
        audio.put(b"\x00\x00")
        await _wait_for(lambda: any(e["type"] == "utterance" for e in daemon.events))
        # 阶段二：收口之后上游才重新定稿（真机就是建单成功后才改写）
        session.script.append("你好，沃博特。列出任务列表，沃博特。")
        pushed = session.pushed
        audio.put(b"\x00\x00")
        audio.put(b"\x00\x00")
        # 多推一块：下一块被消费说明改写那一轮的唤醒判定已经跑完
        await _wait_for(lambda: session.pushed >= pushed + 2)
        daemon._stop.set()
        await asyncio.wait_for(task, timeout=2)

    asyncio.run(_run())

    assert [e["type"] for e in daemon.events] == ["wake", "reply", "utterance"]
    last = asyncio.run(controller.last_utterance())
    assert last is not None and last["text"] == "列出任务"


def test_streaming_loop_wakes_again_when_new_sentence_is_unrelated() -> None:
    """收口后全文换成「无关的新一句」→ 锚点必须清零放行，不能把新句子吞掉。

    与上一条互补：同一段话被重新定稿（整段仍在）才算已消费；完全换了一句
    （如 ``你好沃博特打开浏览器`` 相对 ``你好沃博特列出任务``）必须再次唤醒。
    两条合起来约束 ``anchor`` 的失效处理，防止「不重放」的修法把连续唤醒改坏。
    """
    import asyncio

    session = _FullTextSession(
        ["你好沃博特列出任务"] + [None] * 18 + ["你好沃博特打开浏览器"] + [None] * 40
    )
    controller = WakeController(redis_client=_FakeRedis())
    daemon = WakeDaemon(
        config=WakeConfig(
            cooldown_s=0.0,
            confirm_hits=1,
            utterance_silence_s=0.05,
            utterance_max_s=0.5,
            ack_delay_s=0.0,
        ),
        controller=controller,
        speak=lambda _text: None,
        audio_source=queue.Queue,
        asr_session_factory=lambda: session,
    )
    audio: queue.Queue = queue.Queue()
    _feed(audio, count=60)

    async def _run() -> None:
        task = asyncio.create_task(daemon._listen_streaming(audio))
        await asyncio.sleep(0.7)
        daemon._stop.set()
        await asyncio.wait_for(task, timeout=2)

    asyncio.run(_run())

    assert [e["type"] for e in daemon.events] == [
        "wake",
        "reply",
        "utterance",
        "wake",
        "reply",
        "utterance",
    ]
    last = asyncio.run(controller.last_utterance())
    assert last is not None and last["text"] == "打开浏览器"


def test_streaming_loop_reopens_asr_session_after_wake() -> None:
    """唤醒后**不**重建识别会话，只在退出时关一次。

    重建会话实测要 ~3 秒，那段死时间会把用户紧跟着说的前半句挤掉；而唤醒后
    的音频一帧都不能丢，所以也没有「清空积压」这个动作了。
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


class _ShrinkingSession(_FakeSession):
    """模拟上游定稿回缩：``current_text()`` 跟着最近一次 partial 走。

    实测原文：``'你好，沃伯特列出任'`` → 定稿 ``'你好，沃伯特。'``，指令尾部整段消失。
    """

    def __init__(self, script: list[str]) -> None:
        super().__init__(script)
        self.text = ""

    async def push_audio_chunk(self, chunk: bytes):
        partial = await super().push_audio_chunk(chunk)
        if partial is not None:
            self.text = partial
        return partial

    def current_text(self) -> str:
        return self.text


def test_streaming_loop_keeps_command_when_final_text_shrinks() -> None:
    """定稿改写变短时不能让已说出的指令消失（真机丢指令的根因）。"""
    import asyncio

    session = _ShrinkingSession(["你好，沃伯特", "你好，沃伯特列出任", "你好，沃伯特。"])
    controller = WakeController(redis_client=_FakeRedis())
    daemon = WakeDaemon(
        config=WakeConfig(
            cooldown_s=0.0,
            confirm_hits=1,
            utterance_silence_s=0.05,
            utterance_max_s=0.5,
            ack_delay_s=0.0,
        ),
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
    assert last is not None and "列出" in last["text"]


def test_wake_does_not_drop_audio_while_acknowledging() -> None:
    """播报应答期间麦克风一帧都不能丢。

    真机实测：同步播报 4 秒 + 主动清空积压，用户跟着唤醒词说的「列出任务列表」
    到了 ASR 只剩「表」。现在应答走后台线程，主循环照常消费。
    """
    import asyncio
    import time

    fed: list[int] = []
    backlog_at_speak: list[int] = []
    audio: queue.Queue = queue.Queue()

    class _CountingSession(_FakeSession):
        async def push_audio_chunk(self, chunk: bytes):
            fed.append(1)
            return await super().push_audio_chunk(chunk)

    def _speak(_text: str) -> None:
        # 播报占住主循环的这 50ms 里，积压只能留在队列里等着被消费——不能清空，
        # 清空就会把用户紧跟唤醒词说的话一起丢掉（真机只剩「表」）。
        backlog_at_speak.append(audio.qsize())
        time.sleep(0.05)

    session = _CountingSession(["你好沃博特"])
    daemon = WakeDaemon(
        config=WakeConfig(
            cooldown_s=0.0,
            confirm_hits=1,
            utterance_silence_s=0.05,
            utterance_max_s=0.5,
            ack_delay_s=0.0,
        ),
        controller=WakeController(redis_client=_FakeRedis()),
        speak=_speak,
        audio_source=queue.Queue,
        asr_session_factory=lambda: session,
    )
    for _ in range(60):
        audio.put(b"\x00\x00")

    async def _run() -> None:
        task = asyncio.create_task(daemon._listen_streaming(audio))
        await asyncio.sleep(0.4)
        daemon._stop.set()
        await asyncio.wait_for(task, timeout=2)

    asyncio.run(_run())

    # 播报那一刻确实还有积压（不是被清空了），而事后这 60 块全部进了 ASR
    assert backlog_at_speak and backlog_at_speak[0] > 0
    assert len(fed) == 60


def test_streaming_loop_keeps_command_spoken_after_wake_word() -> None:
    """唤醒词和指令在同一句里：指令不能被剪掉，也不能被截断。"""
    import asyncio

    session = _FakeSession(["你好，沃博特列出", "你好，沃博特列出任务列表", ""])
    controller = WakeController(redis_client=_FakeRedis())
    daemon = WakeDaemon(
        config=WakeConfig(
            cooldown_s=0.0,
            utterance_silence_s=0.05,
            utterance_max_s=0.5,
            ack_delay_s=0.0,
        ),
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


def test_strip_reply_echo_removes_heard_reply() -> None:
    """应答被麦克风收回、再被 ASR 转写出来时，必须从指令里剪掉。"""
    assert strip_reply_echo("我在请说列出任务列表", "我在，请说") == "列出任务列表"
    # 「请说」被听成「行」时相似度掉到 0.57：宁可只剪掉「我在」，也不误剪指令
    assert strip_reply_echo("我在行列出任务列表", "我在，请说") == "行列出任务列表"


def test_strip_reply_echo_keeps_plain_command() -> None:
    """宁可多留几个字，也不能把用户真正的指令误剪掉。"""
    assert strip_reply_echo("列出任务列表", "我在，请说") == "列出任务列表"
    assert strip_reply_echo("", "我在，请说") == ""
    assert strip_reply_echo("列出任务列表", "") == "列出任务列表"


def test_streaming_loop_skips_ack_when_user_keeps_talking(caplog) -> None:
    """用户说完唤醒词接着说指令时**不播报**——否则应答回声会盖住指令。"""
    import asyncio
    import logging

    caplog.set_level(logging.INFO, logger="app.services.wake")
    session = _FakeSession(["你好沃博特", "你好沃博特列出任务列表"])
    spoken: list[str] = []
    controller = WakeController(redis_client=_FakeRedis())
    daemon = WakeDaemon(
        config=WakeConfig(
            cooldown_s=0.0,
            confirm_hits=1,
            utterance_silence_s=0.3,
            utterance_max_s=1.0,
            ack_delay_s=0.2,
        ),
        controller=controller,
        speak=spoken.append,
        audio_source=queue.Queue,
        asr_session_factory=lambda: session,
    )
    audio: queue.Queue = queue.Queue()
    _feed(audio, count=120, interval=0.01)

    async def _run() -> None:
        task = asyncio.create_task(daemon._listen_streaming(audio))
        await asyncio.sleep(0.8)
        daemon._stop.set()
        await asyncio.wait_for(task, timeout=2)

    asyncio.run(_run())

    assert spoken == []
    assert [e["type"] for e in daemon.events] == ["wake", "utterance"]
    assert "跳过应答播报" in caplog.text
    last = asyncio.run(controller.last_utterance())
    assert last is not None and last["text"] == "列出任务列表"


def test_streaming_loop_speaks_ack_after_pause() -> None:
    """用户停在唤醒词后（正常交互）→ 延时到点必须播报应答。"""
    import asyncio

    session = _FakeSession(["你好沃博特"])
    spoken: list[str] = []
    daemon = WakeDaemon(
        config=WakeConfig(
            cooldown_s=0.0,
            confirm_hits=1,
            utterance_silence_s=0.1,
            utterance_max_s=1.0,
            ack_delay_s=0.2,
        ),
        controller=WakeController(redis_client=_FakeRedis()),
        speak=spoken.append,
        audio_source=queue.Queue,
        asr_session_factory=lambda: session,
    )
    audio: queue.Queue = queue.Queue()
    _feed(audio, count=120, interval=0.01)

    async def _run() -> None:
        task = asyncio.create_task(daemon._listen_streaming(audio))
        await asyncio.sleep(0.6)
        daemon._stop.set()
        await asyncio.wait_for(task, timeout=2)

    asyncio.run(_run())

    assert spoken == ["我在，请说"]
    assert [e["type"] for e in daemon.events] == ["wake", "reply"]
