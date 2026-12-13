"""本文件用途
------------
silero-VAD（``app/services/vad.py``）单测：判定逻辑（纯逻辑）+ ONNX 封装 + 降级路径。

**不依赖 torch**（这正是本模块的设计目标，见 D40）；模型缺失/加载失败时必须 fail-soft。

依据
----
- ``doc/电子规划/p2/P2落地设计.md`` §3.3.2（VAD 触发 commit；**不可用时退回 push-to-talk**）
- ADR **D31** / **D40**
"""

from __future__ import annotations

import sys
from pathlib import Path

import numpy as np
import pytest

AI_PYTHON_DIR = Path(__file__).resolve().parents[1]
if str(AI_PYTHON_DIR) not in sys.path:
    sys.path.insert(0, str(AI_PYTHON_DIR))

from app.services import vad as vad_mod  # noqa: E402
from app.services.vad import (  # noqa: E402
    FRAME_SAMPLES,
    SileroVad,
    SpeechEndDetector,
    _to_frame,
    model_path,
)

_MODEL = model_path()


# ---------------------------------------------------------------------------
# 一、判定逻辑（纯逻辑，不需要模型）
# ---------------------------------------------------------------------------


class TestSpeechEndDetector:
    """frame_ms=32：min_silence_ms=500 → 16 帧；min_speech_ms=250 → 8 帧。"""

    def _det(self) -> SpeechEndDetector:
        return SpeechEndDetector(threshold=0.5, min_silence_ms=500, min_speech_ms=250, frame_ms=32.0)

    def test_silence_never_triggers(self) -> None:
        d = self._det()
        events = [d.push(0.01) for _ in range(60)]
        assert all(e.is_speech is False for e in events)
        assert all(e.speech_end is False for e in events)
        assert d.in_speech is False

    def test_speech_then_silence_ends_once(self) -> None:
        d = self._det()
        for _ in range(10):  # 10 帧语音（>8）→ 进入说话
            d.push(0.9)
        assert d.in_speech is True

        ends = [d.push(0.02) for _ in range(40)]  # 静音足够长
        assert sum(1 for e in ends if e.speech_end) == 1
        assert d.in_speech is False

    def test_short_noise_does_not_count_as_speech(self) -> None:
        """不足 min_speech 的瞬时噪声不进入说话态，也就不会有 speech_end。"""
        d = self._det()
        for _ in range(3):
            d.push(0.9)
        assert d.in_speech is False
        for _ in range(40):
            assert d.push(0.01).speech_end is False

    def test_brief_pause_does_not_end_speech(self) -> None:
        """静音不足 min_silence 时不应断句（防抖）。"""
        d = self._det()
        for _ in range(10):
            d.push(0.9)
        for _ in range(5):  # 5 帧静音 < 16
            assert d.push(0.02).speech_end is False
        assert d.in_speech is True
        d.push(0.9)  # 恢复说话
        assert d.in_speech is True

    def test_reset_clears_state(self) -> None:
        d = self._det()
        for _ in range(10):
            d.push(0.9)
        d.reset()
        assert d.in_speech is False
        assert d.push(0.01).speech_end is False

    def test_threshold_boundary(self) -> None:
        d = SpeechEndDetector(threshold=0.5, min_silence_ms=32, min_speech_ms=32, frame_ms=32.0)
        assert d.push(0.5).is_speech is True   # >= 阈值算语音
        assert d.push(0.499).is_speech is False


# ---------------------------------------------------------------------------
# 二、PCM 规整
# ---------------------------------------------------------------------------


class TestToFrame:
    def test_shape_always_1x512(self) -> None:
        for n in (0, 1, 100, FRAME_SAMPLES, FRAME_SAMPLES * 3):
            assert _to_frame(np.zeros(n, dtype=np.float32)).shape == (1, FRAME_SAMPLES)

    def test_int16_normalized_to_unit_range(self) -> None:
        frame = _to_frame(np.array([32767, -32768, 0], dtype=np.int16))
        assert frame.dtype == np.float32
        assert frame[0, 0] == pytest.approx(1.0, abs=1e-4)
        assert frame[0, 1] == pytest.approx(-1.0, abs=1e-4)
        assert frame[0, 2] == pytest.approx(0.0)

    def test_short_input_is_zero_padded(self) -> None:
        frame = _to_frame(np.ones(10, dtype=np.float32))
        assert frame[0, 9] == pytest.approx(1.0)
        assert frame[0, 10] == pytest.approx(0.0)
        assert frame[0, -1] == pytest.approx(0.0)

    def test_long_input_is_truncated(self) -> None:
        frame = _to_frame(np.arange(FRAME_SAMPLES * 2, dtype=np.float32))
        assert frame[0, -1] == pytest.approx(FRAME_SAMPLES - 1)


# ---------------------------------------------------------------------------
# 三、模型封装（依赖 wheel 内的 ONNX 资产）
# ---------------------------------------------------------------------------


@pytest.mark.skipif(_MODEL is None, reason="silero-vad 未安装（pip install --no-deps silero-vad）")
class TestSileroVadWithModel:
    def test_model_asset_found(self) -> None:
        assert _MODEL is not None and _MODEL.is_file()

    def test_find_spec_does_not_import_torch(self) -> None:
        """取模型路径**不得**连带导入 torch（否则违反 D40）。"""
        import importlib.util

        importlib.util.find_spec("silero_vad")
        assert "torch" not in sys.modules

    def test_available(self) -> None:
        assert SileroVad().available() is True

    def test_silence_probability_is_low(self) -> None:
        vad = SileroVad()
        probs = [vad.probability(np.zeros(FRAME_SAMPLES, dtype=np.float32)) for _ in range(8)]
        assert all(p < 0.5 for p in probs), probs

    def test_process_silence_never_ends(self) -> None:
        vad = SileroVad()
        for _ in range(40):
            event = vad.process(np.zeros(FRAME_SAMPLES, dtype=np.float32))
            assert event.speech_end is False
        assert vad.detector.in_speech is False

    def test_reset_restores_state_shape(self) -> None:
        vad = SileroVad()
        vad.process(np.zeros(FRAME_SAMPLES, dtype=np.float32))
        vad.reset()
        assert vad._state.shape == (2, 1, 128)


# ---------------------------------------------------------------------------
# 四、降级路径（模型缺失时必须 fail-soft）
# ---------------------------------------------------------------------------


class TestFallback:
    def test_missing_model_is_unavailable(self, monkeypatch: pytest.MonkeyPatch) -> None:
        monkeypatch.setattr(vad_mod, "model_path", lambda: None)
        vad = SileroVad()
        assert vad.available() is False

    def test_unavailable_never_ends_speech(self, monkeypatch: pytest.MonkeyPatch) -> None:
        """VAD 不可用时 ``process`` 必须安全返回，且**永不**触发断句（交回松键兜底）。"""
        monkeypatch.setattr(vad_mod, "model_path", lambda: None)
        vad = SileroVad()
        for _ in range(40):
            event = vad.process(np.zeros(FRAME_SAMPLES, dtype=np.float32))
            assert event.speech_end is False
            assert event.is_speech is False
        assert vad.probability(np.zeros(FRAME_SAMPLES, dtype=np.float32)) == 0.0

    def test_load_failure_is_cached(self, monkeypatch: pytest.MonkeyPatch) -> None:
        """加载失败后不再反复重试（避免每帧都抛异常拖垮主链路）。"""
        monkeypatch.setattr(vad_mod, "model_path", lambda: None)
        vad = SileroVad()
        assert vad.available() is False
        assert vad._load_failed is True
        assert vad.available() is False

    def test_get_vad_is_singleton(self) -> None:
        assert vad_mod.get_vad() is vad_mod.get_vad()


# ---------------------------------------------------------------------------
# 五、并发会话隔离（每个连接持有独立 VadStream）
# ---------------------------------------------------------------------------


class TestVadStreamIsolation:
    """进程内单例只共享 ONNX 会话；state/detector 必须按连接隔离。"""

    class _StubVad(SileroVad):
        def available(self) -> bool:  # noqa: D401 - 测试替身，不加载模型
            return True

        def probability_with_state(self, frame, state):  # noqa: ANN001, ARG002
            return 0.9, state

    def test_streams_do_not_share_state(self) -> None:
        vad = self._StubVad()
        first = vad.new_stream()
        second = vad.new_stream()
        frame = np.zeros(FRAME_SAMPLES, dtype=np.float32)
        for _ in range(10):  # > min_speech_frames(8)，第一路进入说话
            first.process(frame)
        assert first.detector.in_speech is True
        assert second.detector.in_speech is False, "第二路不得被第一路的 VAD 状态污染"

    def test_reset_is_per_stream(self) -> None:
        vad = self._StubVad()
        first = vad.new_stream()
        second = vad.new_stream()
        frame = np.zeros(FRAME_SAMPLES, dtype=np.float32)
        for _ in range(10):
            first.process(frame)
            second.process(frame)
        assert first.detector.in_speech and second.detector.in_speech
        second.reset()
        assert first.detector.in_speech is True, "reset 只作用于本连接"
        assert second.detector.in_speech is False
