"""本文件用途
------------
V2-A3（事件补拉与重连恢复）Python 定向单测：锁定 WS 信封的 additive 可判漏字段。

覆盖：
1. 信封在 ``type/timestamp/data`` 之外带 ``event_id/seq/stream_id/run_id/task_id``，
   旧字段与 data 模型字段集合不变；
2. ``event_id`` 每次发送唯一（``evt-<32hex>``）；
3. ``seq`` 进程内按 ``stream_id`` 单调递增（1,2,3...），不同流互不影响；
4. stream 归属优先级：``task:{id}`` > ``session:{id}`` > ``global``；
5. ``run_id/task_id`` 只从 data 提取，缺失为 null（不伪造）；
6. 并发发送同一流不重号（``threading.Lock``）；
7. seq 分配失败时降级为 ``seq=null``，**不阻断发送、不伪造连续序号**；
8. ``stamp_user_stream`` 把 global 流按用户改写为 ``user:{id}`` 并重新编号；
9. 心跳 ping 控制帧保持旧格式（不注入新字段）。

运行方式
--------
    cd ai-python && python -m pytest tests/test_v2a3_ws_envelope.py -v
"""

from __future__ import annotations

import re
import sys
import threading
from pathlib import Path

import pytest

# 保证无论从哪个目录运行 pytest，都能 import app 包
AI_PYTHON_DIR = Path(__file__).resolve().parents[1]
if str(AI_PYTHON_DIR) not in sys.path:
    sys.path.insert(0, str(AI_PYTHON_DIR))

from app.schemas import ws_events  # noqa: E402
from app.schemas.ws_events import (  # noqa: E402
    GLOBAL_STREAM_ID,
    build_agent_status,
    build_conversation_message,
    build_notification,
    build_ping,
    build_task_progress,
    build_tool_permission_request,
    build_tts_request,
    reset_stream_sequencer,
    stamp_user_stream,
)

EVENT_ID_PATTERN = re.compile(r"^evt-[0-9a-f]{32}$")

ENVELOPE_KEYS = {
    "type",
    "timestamp",
    "data",
    "event_id",
    "seq",
    "stream_id",
    "run_id",
    "task_id",
}


@pytest.fixture(autouse=True)
def _fresh_sequencer() -> None:
    """每个用例从「进程刚启动」的序号状态开始（seq 从 1 起）。"""
    reset_stream_sequencer()


# ---------------------------------------------------------------------------
# 一、信封形状与旧字段兼容
# ---------------------------------------------------------------------------


def test_envelope_is_additive_and_keeps_legacy_fields() -> None:
    msg = build_agent_status(
        agent_id=1, agent_name="百炼助手", status="running", task_id=42, message="执行中"
    )
    assert set(msg.keys()) == ENVELOPE_KEYS
    assert msg["type"] == "agent_status"
    assert msg["timestamp"].endswith("Z")
    # 旧 data 字段集合不变（V2-A3 不向 data 注入任何字段）
    assert set(msg["data"].keys()) == {"agent_id", "agent_name", "status", "task_id", "message"}
    assert EVENT_ID_PATTERN.match(str(msg["event_id"])), msg["event_id"]
    assert msg["seq"] == 1
    assert msg["stream_id"] == "task:42"
    assert msg["run_id"] is None
    assert msg["task_id"] == 42


def test_event_id_is_unique_per_send() -> None:
    ids = set()
    for _ in range(200):
        msg = build_task_progress(
            task_id=7,
            agent_id=1,
            step_order=1,
            total_steps=2,
            progress=50,
            step_description="执行中",
            tool_used="file_read",
        )
        event_id = msg["event_id"]
        assert EVENT_ID_PATTERN.match(str(event_id))
        ids.add(event_id)
    assert len(ids) == 200


# ---------------------------------------------------------------------------
# 二、seq 单调与 stream 隔离
# ---------------------------------------------------------------------------


def _progress(task_id: int):
    return build_task_progress(
        task_id=task_id,
        agent_id=1,
        step_order=1,
        total_steps=2,
        progress=10,
        step_description="步骤",
        tool_used="file_read",
    )


def test_seq_is_monotonic_per_stream() -> None:
    assert [_progress(42)["seq"] for _ in range(3)] == [1, 2, 3]
    assert [_progress(7)["seq"] for _ in range(2)] == [1, 2]
    # 回到 task:42 的流：继续从 4 递增，不被其它流穿插影响
    assert _progress(42)["seq"] == 4


def test_stream_priority_task_over_session() -> None:
    msg = build_conversation_message(
        session_id="sess-9", task_id=42, agent_id=1, role="assistant", content="hi"
    )
    assert msg["stream_id"] == "task:42"
    assert msg["task_id"] == 42
    assert _progress(42)["seq"] == 2


def test_session_stream_when_no_task() -> None:
    msg = build_tts_request(agent_id=1, text="完成", session_id="sess-9", scene="done")
    assert msg["stream_id"] == "session:sess-9"
    assert msg["task_id"] is None
    assert msg["run_id"] is None
    assert msg["seq"] == 1


def test_global_fallback_when_no_task_or_session() -> None:
    msg = build_notification(
        notification_type="system",
        agent_id=1,
        agent_name="百炼助手",
        title="提示",
        content="hi",
    )
    assert msg["stream_id"] == GLOBAL_STREAM_ID
    assert msg["task_id"] is None
    idle = build_agent_status(
        agent_id=1, agent_name="百炼助手", status="idle", task_id=None, message="空闲"
    )
    assert idle["stream_id"] == GLOBAL_STREAM_ID
    assert idle["task_id"] is None
    assert idle["seq"] == 2  # 与上一条 notification 同属 global 流


# ---------------------------------------------------------------------------
# 三、run_id / task_id 提取
# ---------------------------------------------------------------------------


def test_tool_permission_extracts_run_and_task() -> None:
    msg = build_tool_permission_request(
        request_id="req-1",
        task_id=42,
        agent_id=3,
        tool="shell_exec",
        args={"command": "echo hi"},
        run_id="run-9",
    )
    assert msg["task_id"] == 42
    assert msg["run_id"] == "run-9"
    assert msg["stream_id"] == "task:42"
    # data 原样保留（additive 不搬移旧字段）
    assert msg["data"]["run_id"] == "run-9"


def test_missing_run_and_task_are_null_not_fabricated() -> None:
    msg = build_notification(
        notification_type="system",
        agent_id=1,
        agent_name="百炼助手",
        title="提示",
        content="hi",
    )
    assert msg["task_id"] is None
    assert msg["run_id"] is None


def test_task_id_zero_or_negative_is_null() -> None:
    assert ws_events.stream_id_for_data({"task_id": 0}) == GLOBAL_STREAM_ID
    assert ws_events.stream_id_for_data({"task_id": -3}) == GLOBAL_STREAM_ID
    assert ws_events.stream_id_for_data({"task_id": "12"}) == "task:12"
    assert ws_events.stream_id_for_data({"session_id": " s-1 "}) == "session:s-1"


# ---------------------------------------------------------------------------
# 四、并发不重号
# ---------------------------------------------------------------------------


def test_seq_is_thread_safe_per_stream() -> None:
    total_threads = 8
    per_thread = 200
    seqs: list[int] = []
    lock = threading.Lock()

    def worker() -> None:
        local: list[int] = []
        for _ in range(per_thread):
            local.append(int(_progress(42)["seq"]))
        with lock:
            seqs.extend(local)

    threads = [threading.Thread(target=worker) for _ in range(total_threads)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()

    assert len(seqs) == total_threads * per_thread
    assert sorted(seqs) == list(range(1, total_threads * per_thread + 1))
    assert len(set(seqs)) == len(seqs)


# ---------------------------------------------------------------------------
# 五、seq 失败降级
# ---------------------------------------------------------------------------


def test_seq_failure_degrades_without_blocking_send(monkeypatch: pytest.MonkeyPatch) -> None:
    def boom(_stream_id: str) -> int:
        raise RuntimeError("sequencer down")

    monkeypatch.setattr(ws_events, "next_stream_seq", boom)
    msg = _progress(42)
    # 业务字段照常发送；event_id/stream_id 仍可判漏；seq 为 null（不伪造连续）
    assert msg["type"] == "task_progress"
    assert msg["data"]["task_id"] == 42
    assert msg["event_id"]
    assert msg["stream_id"] == "task:42"
    assert msg["seq"] is None


# ---------------------------------------------------------------------------
# 六、用户流改写（global → user:{id}）
# ---------------------------------------------------------------------------


def test_stamp_user_stream_rewrites_global_and_reallocates_seq() -> None:
    msg = build_notification(
        notification_type="system",
        agent_id=1,
        agent_name="百炼助手",
        title="提示",
        content="hi",
    )
    assert msg["stream_id"] == GLOBAL_STREAM_ID
    first = stamp_user_stream(msg, 9)
    second = stamp_user_stream(msg, 9)
    other = stamp_user_stream(msg, 10)
    assert first["stream_id"] == "user:9"
    assert second["stream_id"] == "user:9"
    assert first["seq"] == 1
    assert second["seq"] == 2
    assert other["stream_id"] == "user:10"
    assert other["seq"] == 1
    # 不修改原信封（发送给多个用户时各自持有副本）
    assert msg["stream_id"] == GLOBAL_STREAM_ID


def test_stamp_user_stream_keeps_task_stream() -> None:
    msg = _progress(42)
    stamped = stamp_user_stream(msg, 9)
    assert stamped["stream_id"] == "task:42"
    assert stamped["seq"] == msg["seq"]


# ---------------------------------------------------------------------------
# 七、心跳控制帧保持旧格式
# ---------------------------------------------------------------------------


def test_ping_remains_legacy_control_frame() -> None:
    ping = build_ping()
    assert set(ping.keys()) == {"type", "timestamp", "data"}
    assert ping["type"] == "ping"