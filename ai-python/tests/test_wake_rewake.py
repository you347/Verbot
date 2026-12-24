"""真机「第一次唤醒成功、第二次唤醒失败」回归测试。

复刻根因：
  1. 第一句 ``你好沃博特打开记事本`` 收口后，用户紧接着说第二句
     ``你好沃博特列出文件``——两句共享短前缀 ``你好沃博特``（5 字），
     旧版 ``covered_ratio >= 0.8`` 把它当成上一句的重定稿整段吞掉；
  2. 收口后上游插入标点（``你好，沃博特。列出任务列表``）不能把增量切错位。
"""

from __future__ import annotations

import asyncio
import time

from app.services.wake import WakeConfig, WakeController, WakeDaemon


class _FakeRedis:
    def __init__(self) -> None:
        self.store: dict[str, str] = {}

    async def get(self, key: str):
        return self.store.get(key)

    async def set(self, key: str, value: str, **_kwargs) -> None:
        self.store[key] = value


class _CumulativeAsr:
    """复刻真机 ``StreamingAsrSession.current_text()``：返回会话内累积全文。"""

    def __init__(self, chunks: list[str]) -> None:
        self.chunks = list(chunks)
        self.text = ""
        self.pushed = 0
        self.closed = False

    async def open(self) -> None:
        return None

    async def push_audio_chunk(self, _chunk: bytes):
        self.pushed += 1
        nxt = self.chunks.pop(0) if self.chunks else None
        if nxt is not None:
            self.text = nxt
        return self.text

    async def commit(self) -> None:
        return None

    async def close(self) -> None:
        self.closed = True

    def current_text(self) -> str:
        return self.text


async def _wait_for(pred, timeout: float = 3.0) -> None:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if pred():
            return
        await asyncio.sleep(0.01)
    raise AssertionError("等待条件超时")


def test_second_wake_with_same_wake_prefix_is_not_swallowed() -> None:
    async def _run() -> None:
        session = _CumulativeAsr(["你好沃博特", "你好沃博特打开记事本"])
        daemon = WakeDaemon(
            config=WakeConfig(
                cooldown_s=0.0,
                confirm_hits=1,
                utterance_silence_s=0.08,
                utterance_max_s=0.6,
                ack_delay_s=0.0,
            ),
            controller=WakeController(redis_client=_FakeRedis()),
            speak=lambda _t: None,
            audio_source=lambda: None,
            asr_session_factory=lambda: session,
        )
        import queue

        audio: queue.Queue = queue.Queue()
        task = asyncio.create_task(daemon._listen_streaming(audio))
        audio.put(b"\x00\x00")
        audio.put(b"\x00\x00")
        await _wait_for(lambda: sum(1 for e in daemon.events if e["type"] == "utterance") == 1)

        # 用户第二次说唤醒词 + 指令：与第一句共享「你好沃博特」前缀
        session.chunks.extend(["你好沃博特列出文件", "你好沃博特列出文件"])
        audio.put(b"\x00\x00")
        await _wait_for(lambda: sum(1 for e in daemon.events if e["type"] == "utterance") == 2)
        daemon._stop.set()
        await asyncio.wait_for(task, timeout=2)

        texts = [e["text"] for e in daemon.events if e["type"] == "utterance"]
        assert texts == ["打开记事本", "列出文件"]
        assert [e["type"] for e in daemon.events].count("wake") == 2

    asyncio.run(_run())


def test_capture_telemetry_marks_active_window_and_returns_passive() -> None:
    async def _run() -> None:
        session = _CumulativeAsr(["你好沃博特", "你好沃博特提醒我喝水"])
        daemon = WakeDaemon(
            config=WakeConfig(
                cooldown_s=0.0,
                confirm_hits=1,
                utterance_silence_s=0.1,
                utterance_max_s=2.0,
                ack_delay_s=0.0,
            ),
            controller=WakeController(redis_client=_FakeRedis()),
            speak=lambda _t: None,
            audio_source=lambda: None,
            asr_session_factory=lambda: session,
        )
        import queue

        audio: queue.Queue = queue.Queue()
        task = asyncio.create_task(daemon._listen_streaming(audio))
        audio.put(b"\x00\x00")
        audio.put(b"\x00\x00")
        await _wait_for(lambda: bool(daemon.capture_info.get("active")))
        assert daemon.capture_info["max_s"] == 2.0
        assert daemon.stage in ("wake_confirmed", "command_capture")
        await _wait_for(lambda: sum(1 for e in daemon.events if e["type"] == "utterance") == 1)
        await _wait_for(lambda: not daemon.capture_info.get("active"))
        daemon._stop.set()
        await asyncio.wait_for(task, timeout=2)

    asyncio.run(_run())
