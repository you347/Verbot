"""本文件用途
------------
``app/schemas/voice_stream.py`` 单测：上行控制帧解析 + 下行事件构造。

**契约一致性**是本文件的重点：字段名/信封必须与 ``contracts/ws/events.md`` §5.7 逐字对齐
（该节 2026-10-14 由 AG-ARCH 冻结，不得改动）。
"""

from __future__ import annotations

import sys
from pathlib import Path

import pytest

AI_PYTHON_DIR = Path(__file__).resolve().parents[1]
if str(AI_PYTHON_DIR) not in sys.path:
    sys.path.insert(0, str(AI_PYTHON_DIR))

from app.schemas.voice_stream import (  # noqa: E402
    ASR_ERROR,
    ASR_FINAL,
    ASR_PARTIAL,
    UPSTREAM_CLOSE,
    UPSTREAM_COMMIT,
    AsrErrorData,
    AsrFinalData,
    AsrPartialData,
    UpstreamFrameError,
    build_asr_error,
    build_asr_final,
    build_asr_partial,
    parse_upstream_frame,
)


class TestParseUpstreamFrame:
    @pytest.mark.parametrize("frame_type", [UPSTREAM_COMMIT, UPSTREAM_CLOSE])
    def test_accepts_contract_types(self, frame_type: str) -> None:
        frame = parse_upstream_frame(f'{{"type": "{frame_type}"}}')
        assert frame.type == frame_type

    def test_accepts_bytes(self) -> None:
        assert parse_upstream_frame(b'{"type":"commit"}').type == UPSTREAM_COMMIT

    def test_tolerates_extra_keys(self) -> None:
        """上行帧多带字段不应报错（与下游 SDK 演进解耦）。"""
        assert parse_upstream_frame('{"type":"close","reason":"user"}').type == UPSTREAM_CLOSE

    @pytest.mark.parametrize(
        "raw",
        [
            "not-json",
            "[1,2,3]",
            '"just a string"',
            '{"no_type": 1}',
            '{"type": "unknown"}',
            '{"type": null}',
        ],
    )
    def test_rejects_invalid(self, raw: str) -> None:
        with pytest.raises(UpstreamFrameError):
            parse_upstream_frame(raw)


class TestEnvelopeShape:
    """信封与 ``ws_events`` 同构：type / timestamp / data 三键。"""

    @pytest.mark.parametrize(
        "built,expected_type",
        [
            (lambda: build_asr_partial("s1", "你好", 1), ASR_PARTIAL),
            (lambda: build_asr_final("s1", "你好。"), ASR_FINAL),
            (lambda: build_asr_error("s1", 50001, "上游不可用"), ASR_ERROR),
        ],
    )
    def test_envelope(self, built, expected_type: str) -> None:  # noqa: ANN001
        event = built()
        assert set(event.keys()) == {"type", "timestamp", "data"}
        assert event["type"] == expected_type
        assert isinstance(event["timestamp"], str) and event["timestamp"].endswith("Z")
        assert isinstance(event["data"], dict)


class TestContractFields:
    """字段名逐字对齐契约 §5.7.2 的 data 字段表。"""

    def test_partial_fields(self) -> None:
        data = build_asr_partial("sess-1", "你好今天", 3)["data"]
        assert data == {"session_id": "sess-1", "text": "你好今天", "seq": 3}

    def test_final_fields(self) -> None:
        data = build_asr_final("sess-1", "你好，今天天气怎么样？")["data"]
        assert data == {"session_id": "sess-1", "text": "你好，今天天气怎么样？", "is_fallback": False}

    def test_final_is_fallback(self) -> None:
        assert build_asr_final("s", "x", is_fallback=True)["data"]["is_fallback"] is True

    def test_error_fields(self) -> None:
        data = build_asr_error("sess-1", 50001, "上游语音服务不可用")["data"]
        assert data == {"session_id": "sess-1", "code": 50001, "message": "上游语音服务不可用"}


class TestStrictModels:
    """契约未定义的字段必须被拒绝（防擅自扩展）。"""

    def test_partial_rejects_extra(self) -> None:
        with pytest.raises(Exception):
            AsrPartialData(session_id="s", text="t", seq=1, extra_field=1)  # type: ignore[call-arg]

    def test_final_rejects_extra(self) -> None:
        with pytest.raises(Exception):
            AsrFinalData(session_id="s", text="t", unknown=1)  # type: ignore[call-arg]

    def test_error_rejects_extra(self) -> None:
        with pytest.raises(Exception):
            AsrErrorData(session_id="s", code=1, message="m", detail="x")  # type: ignore[call-arg]

    def test_final_defaults_fallback_false(self) -> None:
        assert AsrFinalData(session_id="s", text="t").is_fallback is False
