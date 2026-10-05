"""本文件用途
------------
桌面语音助手（Voice 页面）的语音识别 / 语音合成接口路由。

依据契约
--------
- ``scaffold_spec.md``
  - §8：ASR ``qwen-audio-3.1-asr-flash-streaming``、TTS ``qwen-audio-3.1-tts-flash``
    + 音色 ``longanwen_v3.1``；两者均走 **dashscope WebSocket**（不是 OpenAI 兼容客户端）
  - §9 Voice 页面：按键说话、波形、识别文本、播报开关、模式切换（机器监听 P5）
- ``app/schemas/voice.py``（本组接口的入参出参模型）

主要责任模块
------------
routers 层；实现委托 ``app/services/asr.py`` / ``app/services/tts.py``。

阶段说明（诚实标注，不写假实现）
--------------------------------
ASR/TTS 的真实实现（dashscope 实时流式 WebSocket）属 **TODO(P1)**；
本层只做参数校验与转发，services 抛 ``NotImplementedYetError``，由 app/main.py
统一转为 HTTP 501 + 统一响应体（scaffold_spec.md §11：不要写假实现或占位假数据）。

TODO(P1)：语音接口的 URL 路径与鉴权通道在 ``contracts/openapi/`` 中尚未定义，
          当前暂挂在 Python 内部通道（``X-Internal-Key``），联调前必须与 Java/前端确认。
"""

from __future__ import annotations

import logging

from fastapi import APIRouter, Depends

from app.routers.internal import require_internal_key
from app.schemas.common import InternalResponse
from app.schemas.voice import (
    VoiceAsrRequest,
    VoiceAsrResponse,
    VoiceTtsRequest,
    VoiceTtsResponse,
)
from app.services import asr, tts

logger = logging.getLogger(__name__)

router = APIRouter(
    prefix="/api/v1/voice",
    tags=["voice"],
    dependencies=[Depends(require_internal_key)],
)


@router.post(
    "/asr",
    response_model=InternalResponse,
    summary="语音识别（一次完整录音 → 文本）",
)
async def recognize_speech(payload: VoiceAsrRequest) -> InternalResponse:
    """把一段录音转写为文本。

    TODO(P1)：真实链路为 dashscope 实时流式 WebSocket（边说边出字），
              本接口为骨架期的「一次完整录音」形态；断网兜底走 faster-whisper。
    """
    logger.info(
        "收到语音识别请求：format=%s sample_rate=%s language=%s",
        payload.audio_format,
        payload.sample_rate,
        payload.language,
    )
    result: VoiceAsrResponse = await asr.transcribe(payload)
    return InternalResponse(data=result.model_dump())


@router.post(
    "/tts",
    response_model=InternalResponse,
    summary="语音合成（文本 → 音频）",
)
async def synthesize_speech(payload: VoiceTtsRequest) -> InternalResponse:
    """把文本合成为可播放音频。

    TODO(P1)：真实链路为 dashscope 实时合成 WebSocket，音频边合成边返回；
              模型与音色必须同系列配对（settings.bailian_tts_model / bailian_tts_voice）。
    """
    logger.info("收到语音合成请求：text_length=%d session_id=%s", len(payload.text), payload.session_id)
    result: VoiceTtsResponse = await tts.synthesize(payload)
    return InternalResponse(data=result.model_dump())


__all__ = ["router"]