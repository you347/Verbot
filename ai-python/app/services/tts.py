"""本文件用途
------------
语音合成（TTS）服务入口 —— 按配置委托给具体 provider（P3 / T36 抽象）。

依据契约
--------
- ``doc/架构决策记录.md`` §2（D19 云端 TTS：model 与 voice 必须**同系列**）、
  D31（P1 文本 → 音频整段返回）、D40（主服务不引入 torch）
- ``doc/电子规划/p1/P1落地设计.md`` §3.4（TTS 实现要点）、§9.2（错误码映射）
- ``doc/电子规划/p3/P3落地设计.md`` §1.4 / T36（provider 可插拔，CosyVoice 只留接口与文档）
- ``contracts/openapi/python-voice.yaml``（接口契约唯一真源，本模块不改字段与错误码）

主要责任模块
------------
services 层；由 ``app/routers/voice.py`` 调用（用户侧 JWT 鉴权），
并可能被 Agent 状态播报链路触发。具体通道实现在 ``services/tts_providers.py``。

硬约束
------
- provider 由 ``settings.tts_provider`` 选择，未知值抛可读 ``ApiError``，不静默回退；
- model 与 voice 取自 ``settings``，**不硬编码**；
- **绝不**生成静音 / 占位音频冒充合成结果，失败就抛 ``ApiError(50001, http 502)``。

隐私约定
--------
日志只记录 model / voice / 文本长度 / 耗时，**绝不**记录待合成文本全文或密钥。
"""

from __future__ import annotations

import base64
import logging
from typing import Any, Optional

from app.core.config import settings
from app.schemas.common import ApiError, ErrorCode, NotImplementedYetError
from app.schemas.voice import VoiceTtsRequest, VoiceTtsResponse
from app.services.tts_providers import (
    TtsResult,
    TtsUpstreamError,
    get_tts_provider,
)

logger = logging.getLogger(__name__)


def tts_config_snapshot() -> dict[str, Any]:
    """导出 TTS 相关配置快照（不含任何密钥），用于日志与自检。"""
    if (settings.tts_provider or "").strip().lower() == "breeze":
        return {
            "provider": "breeze",
            "model": "breeze-tts-2",
            "voice": settings.breeze_tts_voice_id,
            "audio_format": settings.breeze_tts_format,
            "sample_rate": 24000,
            "has_instruction": bool(
                settings.breeze_tts_instruction and settings.breeze_tts_instruction.strip()
            ),
        }
    return {
        "provider": settings.tts_provider,
        "model": settings.bailian_tts_model,
        "voice": settings.bailian_tts_voice,
        "audio_format": settings.bailian_tts_format,
        "sample_rate": settings.bailian_tts_sample_rate,
        "has_instruction": bool(settings.bailian_tts_instruction),
    }


class StreamingTtsSession:
    """P2 实时流式合成会话（**骨架，本任务不实现**）。

    TODO(P2)：依据 ADR D31，P1 采用整段合成后一次性返回音频；
    「边合成边播」的流式形态推迟到 P2，本类仅保留接口占位。
    """

    def __init__(
        self,
        *,
        session_id: Optional[str] = None,
        instruction: Optional[str] = None,
    ) -> None:
        self.session_id = session_id
        self.instruction = instruction

    async def open(self) -> None:
        """TODO(P2)：建立流式合成会话（ADR D31，P1 不做）。"""
        raise NotImplementedYetError("TTS 流式会话属 P2（ADR D31）")

    async def push_text(self, text_chunk: str) -> None:  # noqa: ARG002
        """TODO(P2)：流式追加文本片段（ADR D31，P1 不做）。"""
        raise NotImplementedYetError("TTS 流式会话属 P2（ADR D31）")

    async def finish(self) -> TtsResult:
        """TODO(P2)：结束文本上行并返回音频（ADR D31，P1 不做）。"""
        raise NotImplementedYetError("TTS 流式会话属 P2（ADR D31）")

    async def close(self) -> None:
        """TODO(P2)：关闭会话（幂等，ADR D31，P1 不做）。"""
        return None


async def synthesize(payload: VoiceTtsRequest) -> VoiceTtsResponse:
    """语音合成入口：文本 → 音频（委托 ``get_tts_provider()``）。

    Args:
        payload: 来自 ``POST /api/v1/voice/tts`` 的请求体。

    Returns:
        VoiceTtsResponse: Base64 音频与格式信息。

    Raises:
        ApiError: 待合成文本为空（400）；provider 未知（500）；
            dashscope SDK 未安装（503）或合成失败（502）。
    """
    snapshot = tts_config_snapshot()
    logger.info(
        "TTS 请求：provider=%s model=%s voice=%s text_length=%d",
        snapshot["provider"],
        snapshot["model"],
        snapshot["voice"],
        len(payload.text or ""),
    )

    if not payload.text or not payload.text.strip():
        raise ApiError(ErrorCode.PARAM_INVALID, "待合成文本不能为空", http_status=400)

    provider = get_tts_provider()
    result = await provider.synthesize(
        payload.text,
        instruction=payload.instruction,
        session_id=payload.session_id,
    )

    audio_b64 = base64.b64encode(result.audio).decode("ascii")
    return VoiceTtsResponse(
        audio_base64=audio_b64,
        audio_format=result.audio_format,  # type: ignore[arg-type]
        sample_rate=result.sample_rate,
        session_id=result.session_id,
    )


__all__ = [
    "StreamingTtsSession",
    "TtsResult",
    "TtsUpstreamError",
    "synthesize",
    "tts_config_snapshot",
]
