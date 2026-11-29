"""H3A-P2 单测：``job_status`` / ``job_output_available`` / ``task_status`` WS 契约。

覆盖 ``contracts/ws/events.md`` §5.12/§5.13/§5.14 与卡片 §5：

| 用例 | 证明 |
|---|---|
| ``test_message_types_registered`` | 三个事件名登记进 ``WsMessageType`` |
| ``test_job_status_fields`` | 字段逐字对齐（含 null 默认）；无输出正文/容器/worker/fencing/spool |
| ``test_job_status_rejects_unknown_state`` | 状态走契约词表（Literal 校验） |
| ``test_job_output_available_fields`` | 只含 ``{job_id,stream,offset,length,seq,final}`` |
| ``test_job_output_available_validation`` | ``length>0``、``seq>=1``、``stream`` 枚举 |
| ``test_task_status_is_registered_but_not_sent`` | 3A 只登记事件名，不提供发送 builder |

运行：
    cd ai-python
    py -3.14 -m pytest tests/test_ws_job_events.py -v
"""

from __future__ import annotations

import sys
from pathlib import Path

import pytest
from pydantic import ValidationError

AI_PYTHON_DIR = Path(__file__).resolve().parents[1]
if str(AI_PYTHON_DIR) not in sys.path:
    sys.path.insert(0, str(AI_PYTHON_DIR))

from app.schemas import ws_events  # noqa: E402
from app.schemas.ws_events import (  # noqa: E402
    JOB_OUTPUT_STREAMS,
    JOB_STATE_VALUES,
    JobOutputAvailableData,
    JobStatusData,
    WsMessageType,
    build_job_output_available,
    build_job_status,
)

JOB_ID = "3f2b8c1e-9d4a-4c6e-8b7a-1f0e2d3c4b5a"


def test_message_types_registered() -> None:
    values = {item.value for item in WsMessageType}
    assert {"job_status", "job_output_available", "task_status"} <= values


def test_job_status_fields() -> None:
    event = build_job_status(
        job_id=JOB_ID,
        task_id=42,
        state="running",
        exit_code=None,
        error_code=None,
        stdout_bytes=1234,
        stderr_bytes=0,
    )

    assert event["type"] == "job_status"
    assert event["data"] == {
        "job_id": JOB_ID,
        "task_id": 42,
        "state": "running",
        "exit_code": None,
        "error_code": None,
        "stdout_bytes": 1234,
        "stderr_bytes": 0,
        # H2-03 / L3（additive）：首跑固定 null / 0，字段始终存在（前端类型稳定）
        "retry_of_job_id": None,
        "retry_depth": 0,
    }
    # 信封：task 流（job_status 含 task_id）
    assert event["stream_id"] == "task:42"
    assert event["task_id"] == 42
    # 字段边界：不得出现正文/容器/worker/fencing/spool/lease
    forbidden = {
        "stdout", "stderr", "command", "source", "container_name",
        "worker_id", "fencing_token", "lease_expires_at", "spool_ref", "payload",
    }
    assert not (forbidden & set(event["data"]))
    assert all(key in ws_events.JOB_STATE_VALUES for key in [event["data"]["state"]])


def test_job_status_carries_retry_chain_metadata() -> None:
    """H2-03 / L3：job_status 必须能画出重试链（job → retry_of → 原 job）。"""
    original = "11111111-1111-1111-1111-111111111111"
    event = build_job_status(
        job_id=JOB_ID,
        task_id=42,
        state="running",
        retry_of_job_id=original,
        retry_depth=2,
    )

    assert event["data"]["retry_of_job_id"] == original
    assert event["data"]["retry_depth"] == 2
    # 仍不得夹带高基数字段
    assert "job_id" in event["data"]
    assert not ({"stdout", "stderr", "command", "worker_id", "fencing_token"}
                & set(event["data"]))


def test_job_status_retry_depth_rejects_out_of_contract_range() -> None:
    """契约 retry_depth 0..3：越界直接校验失败，不允许悄悄下发。"""
    with pytest.raises(ValidationError):
        JobStatusData(job_id=JOB_ID, task_id=42, state="running", retry_depth=4)
    with pytest.raises(ValidationError):
        JobStatusData(job_id=JOB_ID, task_id=42, state="running", retry_depth=-1)


def test_job_status_rejects_unknown_state() -> None:
    with pytest.raises(ValidationError):
        JobStatusData(job_id=JOB_ID, task_id=42, state="paused")  # type: ignore[arg-type]
    with pytest.raises(ValidationError):
        JobStatusData(  # extra="forbid"
            job_id=JOB_ID, task_id=42, state="running", command="rm -rf /"  # type: ignore[call-arg]
        )


def test_job_output_available_fields() -> None:
    event = build_job_output_available(
        job_id=JOB_ID, stream="stdout", offset=0, length=4096, seq=7, final=False
    )

    assert event["type"] == "job_output_available"
    assert event["data"] == {
        "job_id": JOB_ID,
        "stream": "stdout",
        "offset": 0,
        "length": 4096,
        "seq": 7,
        "final": False,
    }
    # 无 task_id → 兜底 global 流（ConnectionManager 发送时改写为 user:{id}）
    assert event["stream_id"] == ws_events.GLOBAL_STREAM_ID
    assert set(event["data"]) == {"job_id", "stream", "offset", "length", "seq", "final"}


def test_job_output_available_validation() -> None:
    with pytest.raises(ValidationError):
        JobOutputAvailableData(
            job_id=JOB_ID, stream="stdout", offset=0, length=0, seq=1, final=False
        )
    with pytest.raises(ValidationError):
        JobOutputAvailableData(
            job_id=JOB_ID, stream="stderr", offset=0, length=1, seq=0, final=False
        )
    with pytest.raises(ValidationError):
        JobOutputAvailableData(
            job_id=JOB_ID, stream="stdin", offset=0, length=1, seq=1, final=False  # type: ignore[arg-type]
        )
    assert JOB_OUTPUT_STREAMS == ("stdout", "stderr")


def test_task_status_is_registered_but_not_sent() -> None:
    assert WsMessageType.TASK_STATUS.value == "task_status"
    # 3A 不发送：不提供 builder（字段待 3B 冻结）
    assert not hasattr(ws_events, "build_task_status")
    assert all(value in JOB_STATE_VALUES for value in ("queued", "unknown", "cancel_failed"))