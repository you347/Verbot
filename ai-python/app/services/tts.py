"""本文件用途
------------
语音合成（TTS）服务封装。

依据契约
--------
- ``doc/架构决策记录.md`` D19（TTS 选型 ``qwen-audio-3.1-tts-flash`` + 音色 ``longanwen_v3.1``，
  **模型与音色必须同系列配对**）、D31（P1 传输形态见 ``doc/电子规划/p1/P1落地设计.md`` §3.4），
  走 dashscope **WebSocket 实时合成**；与 ASR 共用端点 ``/api-ws/v1/inference``。
- ``ai-python/.env.example``：TTS_* 全部配置项（provider、模型、音色、格式、采样率、指令控制）。
- ``ai-python/app/core/config.py``（已存在，禁止改写）：配置读取入口 ``settings``。
- ``contracts/ws/events.md`` §5.6：``tts_request`` 事件（Python → Vue，可选）约定 ``session_id``。

主要责任模块
------------
services 层；由 ``app/routers/voice.py`` 调用，并可能被 Agent 状态播报链路触发。

实现状态（诚实标注）
--------------------
TODO(P1)：本文件当前**只有骨架**。真实实现需要：
  1. 用 dashscope SDK 的实时合成协议建立 WebSocket 会话，音频边合成边返回；
  2. 模型（``settings.bailian_tts_model``）与音色（``settings.bailian_tts_voice``）成对使用，
     混用不同系列会返回 InvalidParameter；
  3. ``settings.bailian_tts_instruction`` 支持用自然语言控制语速与情绪。
在 P1 完成前，``synthesize`` 抛出 ``NotImplementedYetError``，不返回伪造音频。
"""

from __future__ import annotations

import logging
from dataclasses import dataclass
from typing import Any, Optional

from app.core.config import settings
from app.schemas.common import NotImplementedYetError
from app.schemas.voice import VoiceTtsRequest, VoiceTtsResponse

logger = logging.getLogger(__name__)

_PHASE_TODO = "TODO(P1)：TTS 实时合成尚未实现"


@dataclass
class TtsResult:
    """TTS 领域结果（与传输层解耦）。"""

    audio: bytes
    audio_format: str
    sample_rate: int
    session_id: Optional[str] = None


def tts_config_snapshot() -> dict[str, Any]:
    """导出 TTS 相关配置快照（不含任何密钥），用于日志与自检。"""
    return {
        "provider": settings.tts_provider,
        "model": settings.bailian_tts_model,
        "voice": settings.bailian_tts_voice,
        "audio_format": settings.bailian_tts_format,
        "sample_rate": settings.bailian_tts_sample_rate,
        "has_instruction": bool(settings.bailian_tts_instruction),
    }


class StreamingTtsSession:
    """dashscope 实时合成会话（骨架）。

    TODO(P1)：补齐与 dashscope WebSocket 的握手、文本分片上行、音频分片下行与中断处理。
    """

    def __init__(self, *, text: str, session_id: Optional[str] = None, instruction: Optional[str] = None) -> None:
        self.text = text
        self.session_id = session_id
        self.instruction = instruction

    async def open(self) -> None:
        """建立实时合成 WebSocket 会话。"""
        raise NotImplementedYetError(_PHASE_TODO)

    async def close(self) -> None:
        """关闭会话（幂等）。"""
        return None


async def synthesize(payload: VoiceTtsRequest) -> VoiceTtsResponse:
    """语音合成入口：文本 → 音频。

    Args:
        payload: 来自 ``POST /api/v1/voice/tts`` 的请求体。

    Returns:
        VoiceTtsResponse: Base64 音频与格式信息。

    Raises:
        NotImplementedYetError: P1 之前恒抛出（骨架阶段）。
    """
    logger.info(
        "TTS 请求：provider=%s model=%s voice=%s",
        settings.tts_provider,
        settings.bailian_tts_model,
        settings.bailian_tts_voice,
    )
    # TODO(P1)：调用 dashscope 实时合成，返回真实音频；禁止用静音/占位音频冒充结果。
    raise NotImplementedYetError(_PHASE_TODO)


__all__ = [
    "StreamingTtsSession",
    "TtsResult",
    "synthesize",
    "tts_config_snapshot",
]