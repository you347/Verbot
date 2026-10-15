"""P2 流式语音识别（``ws/voice_stream``）的上行帧与下行事件模型。

依据契约
--------
- ``contracts/ws/events.md`` **§5.7**（2026-10-14 由 `AG-ARCH` 冻结；**字段名不得改动**）
- ADR **D31**（流式音频 WS 从 P1 移入 P2）/ **D42**（WS 端点澄清）
- ``doc/电子规划/p2/P2落地设计.md`` §3.3 与 **T23**

边界
----
本文件是**新增独立 schema**；**不得**改动 ``app/schemas/voice.py``（**禁止改动区**）。
下行事件信封（``type`` / ``timestamp`` / ``data``）与 ``app/schemas/ws_events.py`` 保持一致。

语义要点（§5.7.3，不得混用）
--------------------------
1. 本组事件**只**出现在 ``ws/voice_stream``；出现在 ``ws/agent_status`` 上视为协议违规。
2. 流式链路**不替代** ``POST /api/v1/voice/asr``（整段上传仍是 push-to-talk 的兜底路径）。
3. 鉴权与 ``ws/agent_status`` **同一套** JWT 校验（含签名与 ``exp``）。
4. VAD 只影响**何时**触发 ``commit``，不改变本组事件的字段定义。
"""

from __future__ import annotations

from typing import Any, Optional

from pydantic import BaseModel, ConfigDict, Field

from app.schemas.ws_events import utc_now_iso8601_ms

# ---------------------------------------------------------------------------
# 类型常量（与契约 §5.7 逐字对齐）
# ---------------------------------------------------------------------------

ASR_PARTIAL = "asr_partial"
ASR_FINAL = "asr_final"
ASR_ERROR = "asr_error"

UPSTREAM_COMMIT = "commit"
UPSTREAM_CLOSE = "close"

_STRICT = ConfigDict(extra="forbid")


# ---------------------------------------------------------------------------
# 上行（Vue → Python）
# ---------------------------------------------------------------------------


class UpstreamFrame(BaseModel):
    """上行**文本控制帧**：``{"type":"commit"}`` / ``{"type":"close"}``。

    二进制帧（PCM 音频分片）不走本模型，由端点直接读 ``websocket.receive_bytes()``。
    """

    model_config = _STRICT

    type: str = Field(description="控制帧类型：commit / close")


class UpstreamFrameError(ValueError):
    """上行文本帧非法（不是 JSON / 缺 type / type 不认识）。"""


def parse_upstream_frame(raw: str | bytes) -> UpstreamFrame:
    """解析上行文本帧；非法时抛 ``UpstreamFrameError``。

    只接受契约 §5.7.1 的两个类型，**不**做宽容解析（未知类型一律拒绝）。
    """
    import json

    if isinstance(raw, bytes):
        raw = raw.decode("utf-8", errors="replace")
    try:
        payload = json.loads(raw)
    except (ValueError, TypeError) as exc:
        raise UpstreamFrameError("上行帧不是合法 JSON") from exc
    if not isinstance(payload, dict):
        raise UpstreamFrameError("上行帧必须是 JSON 对象")

    frame_type = payload.get("type")
    if frame_type not in (UPSTREAM_COMMIT, UPSTREAM_CLOSE):
        raise UpstreamFrameError(f"不支持的上行帧类型：{frame_type!r}")
    return UpstreamFrame(type=frame_type)


# ---------------------------------------------------------------------------
# 下行（Python → Vue）
# ---------------------------------------------------------------------------


class AsrPartialData(BaseModel):
    """事件 7 · ``asr_partial`` 的 ``data``（增量文本，按 ``seq`` 顺序拼接）。"""

    model_config = _STRICT

    session_id: str = Field(description="本次流式会话 ID")
    text: str = Field(description="增量文本")
    seq: int = Field(description="分片序号，从 1 递增；前端据此丢弃乱序包")


class AsrFinalData(BaseModel):
    """事件 8 · ``asr_final`` 的 ``data``（该句终稿）。"""

    model_config = _STRICT

    session_id: str = Field(description="本次流式会话 ID")
    text: str = Field(description="该句终稿文本")
    is_fallback: bool = Field(default=False, description="是否走了本地兜底通道")


class AsrErrorData(BaseModel):
    """事件 9 · ``asr_error`` 的 ``data``（复用 P1 冻结错误码，不得新增码值）。"""

    model_config = _STRICT

    session_id: str = Field(description="本次流式会话 ID")
    code: int = Field(description="冻结错误码（P1落地设计.md §9.1）")
    message: str = Field(description="可读错误信息（不得含堆栈/密钥）")


def _envelope(message_type: str, data: BaseModel) -> dict[str, Any]:
    """与 ``ws_events._envelope`` 同构的事件信封。"""
    return {
        "type": message_type,
        "timestamp": utc_now_iso8601_ms(),
        "data": data.model_dump(),
    }


def build_asr_partial(session_id: str, text: str, seq: int) -> dict[str, Any]:
    """构造 ``asr_partial``（契约 §5.7.2 事件 7）。"""
    return _envelope(ASR_PARTIAL, AsrPartialData(session_id=session_id, text=text, seq=seq))


def build_asr_final(session_id: str, text: str, *, is_fallback: bool = False) -> dict[str, Any]:
    """构造 ``asr_final``（契约 §5.7.2 事件 8）。"""
    return _envelope(
        ASR_FINAL,
        AsrFinalData(session_id=session_id, text=text, is_fallback=is_fallback),
    )


def build_asr_error(session_id: str, code: int, message: str) -> dict[str, Any]:
    """构造 ``asr_error``（契约 §5.7.2 事件 9）。"""
    return _envelope(ASR_ERROR, AsrErrorData(session_id=session_id, code=code, message=message))


__all__ = [
    "ASR_ERROR",
    "ASR_FINAL",
    "ASR_PARTIAL",
    "UPSTREAM_CLOSE",
    "UPSTREAM_COMMIT",
    "AsrErrorData",
    "AsrFinalData",
    "AsrPartialData",
    "UpstreamFrame",
    "UpstreamFrameError",
    "build_asr_error",
    "build_asr_final",
    "build_asr_partial",
    "parse_upstream_frame",
]
