"""本文件用途
------------
silero-VAD（语音活动检测）—— **torch-free 的 ONNX 路径**，用于流式音频的静音自动断句。

为什么不用 ``silero_vad`` 包的 Python API
------------------------------------------
``silero-vad`` 6.2.3 的 **base 依赖含 `torch>=1.12.0`（硬依赖）**，且
``silero_vad/utils_vad.py`` 第 1 行即 ``import torch`` —— 直接 ``import silero_vad`` 必然拉入 torch，
与 **ADR D40**「``environment.yml`` 不得含 ``funasr``/``torch``」冲突。

因此本模块**只取该 wheel 内附带的 ONNX 模型资产**（``silero_vad/data/silero_vad.onnx``，
约 2.3MB），用环境内**已有**的 ``onnxruntime`` 直接推理：

- 安装：``pip install --no-deps silero-vad``（**必须 --no-deps**，否则会拉 torch）
- 取模型：``importlib.util.find_spec("silero_vad")`` 只定位包目录、**不执行** ``__init__.py``
  （已实测：不会连带导入 torch）
- 推理：``onnxruntime.InferenceSession``，输入 ``input[1,512] float32`` / ``state[2,1,128] float32`` /
  ``sr`` int64，输出 ``output[1,1]``（语音概率）与 ``stateN``
  **注意**：silero v5 ONNX（16kHz）官方前处理要求把**上一帧末尾 64 个采样**拼在本帧 512 个采样
  前面（``input`` 实际形状 ``[1, 576]``），漏掉上下文会让模型输出恒 ~0.03、state 饱和、永远检不出语音。

依据
----
- ``doc/电子规划/p2/P2落地设计.md`` §3.3.2（VAD 触发 ``commit()``；**VAD 不可用时退回松键**）
- ``doc/架构决策记录.md`` **D31**（流式 WS 推 P2）/ **D40**（主环境不得含 torch）
- ``contracts/ws/events.md`` §5.7（``asr_partial`` / ``asr_final`` / ``asr_error``）

设计原则
--------
1. **fail-soft**：模型或 onnxruntime 缺失时 ``available()`` 返回 False，
   调用方（``routers/voice.py``）**退回 push-to-talk**，绝不因此阻塞主链路。
2. **判定逻辑与模型解耦**：``SpeechEndDetector`` 是纯逻辑、可单测；
   ``SileroVad`` 只负责「取概率」。
3. 16kHz 下单帧固定 **512 采样**（silero v5 要求），不足则右侧补零。
"""

from __future__ import annotations

import importlib.util
import logging
from dataclasses import dataclass
from pathlib import Path
from typing import Optional

import numpy as np

logger = logging.getLogger(__name__)

#: 16kHz 下单帧采样数（silero v5 ONNX 固定要求）
FRAME_SAMPLES = 512
#: 16kHz 下官方 OnnxWrapper 拼接的前文上下文采样数（8kHz 时为 32，本项目固定 16kHz）
CONTEXT_SAMPLES = 64
#: 采样率（与 P1 §3.2 音频参数一致：pcm_16bit_16khz_mono）
SAMPLING_RATE = 16000
#: 模型在 wheel 内的相对路径
_MODEL_RELATIVE = ("data", "silero_vad.onnx")


# ---------------------------------------------------------------------------
# 判定逻辑（纯函数式，可脱离模型单测）
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class VadEvent:
    """一帧的处理结果。"""

    probability: float
    is_speech: bool
    #: 本帧是否**刚刚**结束一段语音（连续静音已达 ``min_silence_ms``）
    speech_end: bool


class SpeechEndDetector:
    """把逐帧语音概率转成「说话中 / 语音结束」判定（纯逻辑）。

    Args:
        threshold: 语音概率阈值，``>=`` 视为语音帧。
        min_silence_ms: 连续静音达到该时长才判「语音结束」（防抖）。
        min_speech_ms: 一段语音至少持续该时长才算有效（过滤瞬时噪声）。
        frame_ms: 单帧时长（毫秒），用于把帧数换算成毫秒。
    """

    def __init__(
        self,
        *,
        threshold: float = 0.5,
        min_silence_ms: int = 500,
        min_speech_ms: int = 250,
        frame_ms: float = 32.0,
    ) -> None:
        self.threshold = threshold
        self.min_silence_frames = max(1, int(round(min_silence_ms / frame_ms)))
        self.min_speech_frames = max(1, int(round(min_speech_ms / frame_ms)))
        self.reset()

    def reset(self) -> None:
        """清空状态（每次新会话调用）。"""
        self._silence_run = 0
        self._speech_run = 0
        self._in_speech = False
        self._speech_frames_total = 0

    @property
    def in_speech(self) -> bool:
        return self._in_speech

    def push(self, probability: float) -> VadEvent:
        """喂入一帧的语音概率，返回判定结果。"""
        is_speech = probability >= self.threshold
        speech_end = False

        if is_speech:
            self._speech_run += 1
            self._silence_run = 0
            if not self._in_speech and self._speech_run >= self.min_speech_frames:
                self._in_speech = True
                self._speech_frames_total = self._speech_run
        else:
            self._speech_run = 0
            if self._in_speech:
                self._silence_run += 1
                self._speech_frames_total += 1
                if self._silence_run >= self.min_silence_frames:
                    self._in_speech = False
                    speech_end = True
                    self._silence_run = 0

        return VadEvent(probability=probability, is_speech=is_speech, speech_end=speech_end)


# ---------------------------------------------------------------------------
# 模型封装
# ---------------------------------------------------------------------------


def model_path() -> Optional[Path]:
    """定位 ``silero_vad.onnx``；找不到返回 ``None``。

    用 ``importlib.util.find_spec`` **只定位包目录、不执行包**——
    否则 ``silero_vad/__init__.py`` 会链式 ``import torch``（已实测）。

    查找顺序：
      1. 环境变量 ``VERBOT_VAD_MODEL_PATH``（显式指定）；
      2. 仓库 ``.run/models/silero_vad.onnx``（``fetch-wake-assets.py --vad`` 落点，免 torch）；
      3. ``silero_vad`` wheel 内置模型。
    """
    import os

    override = os.getenv("VERBOT_VAD_MODEL_PATH", "").strip()
    if override:
        custom = Path(override)
        if custom.is_file():
            return custom
    here = Path(__file__).resolve()
    for parent in (here.parents[3], here.parents[2]):
        candidate = parent / ".run" / "models" / "silero_vad.onnx"
        if candidate.is_file():
            return candidate
    try:
        spec = importlib.util.find_spec("silero_vad")
    except (ImportError, ValueError, ModuleNotFoundError):
        return None
    locations = getattr(spec, "submodule_search_locations", None)
    if not locations:
        return None
    candidate = Path(list(locations)[0]).joinpath(*_MODEL_RELATIVE)
    return candidate if candidate.is_file() else None


class SileroVad:
    """silero-VAD 的 torch-free ONNX 封装（进程内单例，惰性加载）。

    用法::

        vad = get_vad()
        if vad.available():
            event = vad.process(pcm_frame_int16_or_float)
            if event.speech_end:
                await session.commit()
    """

    def __init__(
        self,
        *,
        threshold: float = 0.5,
        min_silence_ms: int = 500,
        min_speech_ms: int = 250,
    ) -> None:
        self._threshold = threshold
        self._min_silence_ms = min_silence_ms
        self._min_speech_ms = min_speech_ms
        self.detector = SpeechEndDetector(
            threshold=threshold,
            min_silence_ms=min_silence_ms,
            min_speech_ms=min_speech_ms,
            frame_ms=FRAME_SAMPLES / SAMPLING_RATE * 1000.0,  # 512/16000 = 32ms
        )
        self._session = None
        self._state: Optional[np.ndarray] = None
        self._context: Optional[np.ndarray] = None
        self._load_failed = False

    # -- 可用性 -------------------------------------------------------------

    def available(self) -> bool:
        """模型与 onnxruntime 是否都就绪（首次调用会尝试加载）。"""
        return self._ensure_session()

    def _ensure_session(self) -> bool:
        if self._session is not None:
            return True
        if self._load_failed:
            return False
        path = model_path()
        if path is None:
            logger.warning("未找到 silero-vad ONNX 模型，VAD 不可用（将退回 push-to-talk）")
            self._load_failed = True
            return False
        try:
            import onnxruntime as ort  # 延迟导入，避免拖慢启动

            # 守护进程常驻后台跑，限制单线程推理，避免 ONNX 默认多线程池空转吃满 CPU
            sess_opts = ort.SessionOptions()
            sess_opts.intra_op_num_threads = 1
            sess_opts.inter_op_num_threads = 1
            self._session = ort.InferenceSession(
                str(path), sess_options=sess_opts, providers=["CPUExecutionProvider"]
            )
        except Exception as exc:  # noqa: BLE001 - 任何加载失败都降级为不可用
            logger.warning("加载 silero-vad ONNX 失败：%s（将退回 push-to-talk）", type(exc).__name__)
            self._load_failed = True
            return False
        self.reset()
        logger.info("silero-vad（ONNX, torch-free）已就绪：%s", path)
        return True

    # -- 推理 ---------------------------------------------------------------

    def reset(self) -> None:
        """重置模型状态与判定器（每次新会话调用）。"""
        self._state = np.zeros((2, 1, 128), dtype=np.float32)
        self._context = np.zeros((1, CONTEXT_SAMPLES), dtype=np.float32)
        self.detector.reset()

    def probability(self, frame: np.ndarray) -> float:
        """对**单帧**（512 采样）返回语音概率；模型不可用时返回 0.0。"""
        probability, self._state, self._context = self.probability_with_context(
            frame, self._state, self._context
        )
        return probability

    def probability_with_state(
        self, frame: np.ndarray, state: Optional[np.ndarray]
    ) -> tuple[float, Optional[np.ndarray]]:
        """兼容接口：用内部上下文 + 外部 ``state`` 推理并返回 ``(probability, new_state)``。

        新代码请用 :meth:`probability_with_context` 同时隔离 context。
        """
        prob, new_state, new_ctx = self.probability_with_context(frame, state, self._context)
        self._context = new_ctx
        return prob, new_state

    def probability_with_context(
        self,
        frame: np.ndarray,
        state: Optional[np.ndarray],
        context: Optional[np.ndarray],
    ) -> tuple[float, Optional[np.ndarray], np.ndarray]:
        """官方 silero v5 语义推理：``concat([context(64), frame(512)]) → (1, 576)``。

        返回 ``(probability, new_state, new_context)``，context 与 state 全由调用方持有，
        供 :class:`VadStream` 实现「共享 ONNX 会话、按连接隔离全部状态」。
        """
        if not self._ensure_session():
            ctx_fallback = (
                context
                if context is not None and context.shape == (1, CONTEXT_SAMPLES)
                else np.zeros((1, CONTEXT_SAMPLES), dtype=np.float32)
            )
            return 0.0, state, ctx_fallback
        x = _to_frame(frame)
        ctx = (
            context.astype(np.float32, copy=False)
            if context is not None and context.shape == (1, CONTEXT_SAMPLES)
            else np.zeros((1, CONTEXT_SAMPLES), dtype=np.float32)
        )
        x_with_ctx = np.concatenate([ctx, x], axis=1)
        outputs = self._session.run(
            None,
            {
                "input": x_with_ctx,
                "state": state if state is not None else np.zeros((2, 1, 128), dtype=np.float32),
                "sr": np.array(SAMPLING_RATE, dtype=np.int64),
            },
        )
        return (
            float(np.asarray(outputs[0]).ravel()[0]),
            np.asarray(outputs[1], dtype=np.float32),
            x[:, -CONTEXT_SAMPLES:].copy(),
        )

    def new_stream(self) -> "VadStream":
        """创建单连接 VAD 状态（模型会话共享，state/detector 独立）。"""
        return VadStream(
            self,
            threshold=self._threshold,
            min_silence_ms=self._min_silence_ms,
            min_speech_ms=self._min_speech_ms,
        )

    def process(self, frame: np.ndarray) -> VadEvent:
        """处理一帧并返回判定结果；模型不可用时返回「非语音」且永不触发断句。"""
        if not self._ensure_session():
            return VadEvent(probability=0.0, is_speech=False, speech_end=False)
        return self.detector.push(self.probability(frame))


class VadStream:
    """单连接 VAD：共享进程内 ONNX 会话，state 与断句判定按连接隔离。

    为什么需要：``SileroVad`` 是进程级单例，``_state`` 与 ``detector`` 可变；
    并发语音会话共用同一实例时，``reset()`` 会互相清空状态、断句判定串用。
    每个 WebSocket 连接持有一个 ``VadStream``，避免跨会话污染。
    """

    def __init__(
        self,
        vad: SileroVad,
        *,
        threshold: float = 0.5,
        min_silence_ms: int = 500,
        min_speech_ms: int = 250,
    ) -> None:
        self._vad = vad
        self.detector = SpeechEndDetector(
            threshold=threshold,
            min_silence_ms=min_silence_ms,
            min_speech_ms=min_speech_ms,
            frame_ms=FRAME_SAMPLES / SAMPLING_RATE * 1000.0,
        )
        self._state: Optional[np.ndarray] = None
        self._context: Optional[np.ndarray] = None
        self.reset()

    def available(self) -> bool:
        return self._vad.available()

    def reset(self) -> None:
        self._state = np.zeros((2, 1, 128), dtype=np.float32)
        self._context = np.zeros((1, CONTEXT_SAMPLES), dtype=np.float32)
        self.detector.reset()

    def process(self, frame: np.ndarray) -> VadEvent:
        if not self._vad.available():
            return VadEvent(probability=0.0, is_speech=False, speech_end=False)
        # 子类/测试桩若只覆写两参数 probability_with_state，保持兼容走原签名
        if type(self._vad).probability_with_state is not SileroVad.probability_with_state:
            probability, self._state = self._vad.probability_with_state(frame, self._state)
        else:
            probability, self._state, self._context = self._vad.probability_with_context(
                frame, self._state, self._context
            )
        return self.detector.push(probability)


def _to_frame(frame: np.ndarray) -> np.ndarray:
    """把任意长度/类型的 PCM 片段规整为 ``(1, 512) float32``（不足右侧补零）。

    - int16（``pcm_16bit``）按 32768 归一化到 ``[-1, 1]``；
    - 超长只取前 512；过短补零。
    """
    arr = np.asarray(frame)
    if arr.dtype == np.int16:
        arr = arr.astype(np.float32) / 32768.0
    else:
        arr = arr.astype(np.float32, copy=False)
    arr = arr.reshape(-1)
    if arr.size > FRAME_SAMPLES:
        arr = arr[:FRAME_SAMPLES]
    elif arr.size < FRAME_SAMPLES:
        arr = np.pad(arr, (0, FRAME_SAMPLES - arr.size))
    return arr.reshape(1, FRAME_SAMPLES)


_vad: Optional[SileroVad] = None


def get_vad() -> SileroVad:
    """获取进程内单例 VAD。"""
    global _vad
    if _vad is None:
        _vad = SileroVad()
    return _vad


__all__ = [
    "FRAME_SAMPLES",
    "CONTEXT_SAMPLES",
    "SAMPLING_RATE",
    "SileroVad",
    "SpeechEndDetector",
    "VadEvent",
    "VadStream",
    "get_vad",
    "model_path",
]
