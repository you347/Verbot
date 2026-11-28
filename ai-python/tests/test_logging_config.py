"""本文件用途
------------
R-14 最小可观测：JSON 日志 formatter / 文件 handler / 凭据脱敏的单测。

覆盖点
------
1. JSON 字段集合：``time/level/logger/message/run_id/task_id/tool/event``；
2. 关联字段缺失时输出空串（不伪造 run_id/task_id）；
3. ``ticket=`` / ``token=`` 查询凭据脱敏后仍可解析为 JSON；
4. 带异常堆栈的日志不会让 formatter 抛出，行仍可 ``json.loads``；
5. ``configure_logging`` 安装 50MB × 5 的滚动 JSON 文件 handler，且可重复调用。

不启动服务、不访问网络；文件一律写 ``tmp_path``。
"""

from __future__ import annotations

import json
import logging
import logging.handlers
import re
import sys
from pathlib import Path
from typing import Iterator

import pytest

AI_PYTHON_DIR = Path(__file__).resolve().parents[1]
if str(AI_PYTHON_DIR) not in sys.path:
    sys.path.insert(0, str(AI_PYTHON_DIR))

from app.core.logging_config import (  # noqa: E402
    BACKUP_COUNT,
    MAX_BYTES,
    JsonLogFormatter,
    _WsCredentialRedactionFilter,
    configure_logging,
)

REQUIRED_FIELDS = {
    "time",
    "level",
    "logger",
    "message",
    "run_id",
    "task_id",
    "tool",
    "event",
}
#: 本地时区 ISO-8601（毫秒 + 偏移），如 2026-11-28T12:00:00.123+08:00
TIMESTAMP_PATTERN = re.compile(r"^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}\.\d{3}[+-]\d{2}:\d{2}$")


def _make_record(**extra: object) -> logging.LogRecord:
    record = logging.LogRecord(
        name="app.test.logging",
        level=logging.INFO,
        pathname=__file__,
        lineno=1,
        msg="hello %s",
        args=("world",),
        exc_info=None,
    )
    for key, value in extra.items():
        setattr(record, key, value)
    return record


def _format(record: logging.LogRecord) -> dict:
    return json.loads(JsonLogFormatter().format(record))


@pytest.fixture()
def restore_root_logging() -> Iterator[None]:
    """移除本用例通过 ``configure_logging`` 安装的 handler，避免跨用例污染。"""
    root = logging.getLogger()
    old_level = root.level
    yield
    root.setLevel(old_level)
    seen: set[int] = set()
    targets = (root, logging.getLogger("uvicorn"), logging.getLogger("uvicorn.access"))
    for logger in targets:
        for handler in list(logger.handlers):
            if not getattr(handler, "_verbot_logging_handler", False):
                continue
            logger.removeHandler(handler)
            if id(handler) in seen:
                continue
            seen.add(id(handler))
            handler.close()


# ---------------------------------------------------------------------------
# JSON formatter：字段与关联信息
# ---------------------------------------------------------------------------


def test_json_formatter_has_required_fields_and_correlation() -> None:
    payload = _format(
        _make_record(run_id="run-1", task_id=42, tool="file_read", event="tool_start")
    )

    assert REQUIRED_FIELDS <= set(payload)
    assert TIMESTAMP_PATTERN.match(payload["time"]), payload["time"]
    assert payload["level"] == "INFO"
    assert payload["logger"] == "app.test.logging"
    assert payload["message"] == "hello world"
    assert payload["run_id"] == "run-1"
    # 非字符串关联字段统一转字符串
    assert payload["task_id"] == "42"
    assert payload["tool"] == "file_read"
    assert payload["event"] == "tool_start"


def test_json_formatter_missing_correlation_fields_are_empty() -> None:
    payload = _format(_make_record(run_id=None))

    for field in ("run_id", "task_id", "tool", "event"):
        assert payload[field] == "", field


def test_json_formatter_never_raises_on_bad_args() -> None:
    """模板占位符与 args 数量不匹配时降级，不抛异常。"""
    record = logging.LogRecord(
        name="app.test.logging",
        level=logging.ERROR,
        pathname=__file__,
        lineno=1,
        msg="%s %s",
        args=("only-one",),
        exc_info=None,
    )
    payload = json.loads(JsonLogFormatter().format(record))
    assert REQUIRED_FIELDS <= set(payload)
    assert "%s %s" in payload["message"]


# ---------------------------------------------------------------------------
# 文件 handler：脱敏 + 异常不炸
# ---------------------------------------------------------------------------


def _attach_json_file_handler(tmp_path: Path, logger_name: str) -> tuple[logging.Logger, Path]:
    log_file = tmp_path / "ai.jsonl"
    handler = logging.handlers.RotatingFileHandler(
        log_file,
        maxBytes=MAX_BYTES,
        backupCount=BACKUP_COUNT,
        encoding="utf-8",
    )
    handler.setFormatter(JsonLogFormatter())
    handler.addFilter(_WsCredentialRedactionFilter())
    logger = logging.getLogger(logger_name)
    logger.setLevel(logging.INFO)
    logger.propagate = False
    logger.addHandler(handler)
    return logger, log_file


def _detach(logger: logging.Logger) -> None:
    for handler in list(logger.handlers):
        logger.removeHandler(handler)
        handler.close()


def test_json_file_redacts_ticket_and_token(tmp_path: Path) -> None:
    logger, log_file = _attach_json_file_handler(tmp_path, "app.test.logging.redaction")
    try:
        logger.info(
            "WS 握手 /ws/agent_status?ticket=%s&token=%s",
            "secret-ticket-value",
            "secret-token-value",
            extra={"run_id": "run-redact", "task_id": 7, "event": "ws_connect"},
        )
    finally:
        _detach(logger)

    raw = log_file.read_text(encoding="utf-8")
    lines = raw.splitlines()
    assert len(lines) == 1
    payload = json.loads(lines[0])

    assert REQUIRED_FIELDS <= set(payload)
    assert "secret-ticket-value" not in raw
    assert "secret-token-value" not in raw
    assert "ticket=<redacted>" in payload["message"]
    assert "token=<redacted>" in payload["message"]
    assert payload["run_id"] == "run-redact"
    assert payload["task_id"] == "7"


def test_json_file_exception_record_is_still_parseable(tmp_path: Path) -> None:
    logger, log_file = _attach_json_file_handler(tmp_path, "app.test.logging.exception")
    try:
        try:
            raise RuntimeError("boom")
        except RuntimeError:
            logger.exception("任务失败", extra={"run_id": "run-err", "event": "task_failed"})
    finally:
        _detach(logger)

    payload = json.loads(log_file.read_text(encoding="utf-8").splitlines()[0])
    assert REQUIRED_FIELDS <= set(payload)
    assert payload["level"] == "ERROR"
    assert payload["run_id"] == "run-err"
    # 异常细节只进日志文件，且不影响 JSON 行可解析
    assert "RuntimeError" in payload.get("exc_info", "")


# ---------------------------------------------------------------------------
# configure_logging：滚动参数、幂等、默认文件 handler
# ---------------------------------------------------------------------------


def test_configure_logging_installs_rotating_json_file(
    tmp_path: Path, restore_root_logging: None
) -> None:
    log_file = tmp_path / "logs" / "ai.jsonl"
    configure_logging(level=logging.INFO, log_file=log_file)

    root = logging.getLogger()
    marked = [h for h in root.handlers if getattr(h, "_verbot_logging_handler", False)]
    file_handlers = [h for h in marked if isinstance(h, logging.handlers.RotatingFileHandler)]
    assert len(file_handlers) == 1

    handler = file_handlers[0]
    assert handler.maxBytes == MAX_BYTES == 50 * 1024 * 1024
    assert handler.backupCount == BACKUP_COUNT == 5
    assert isinstance(handler.formatter, JsonLogFormatter)
    assert (handler.encoding or "").lower().replace("-", "") == "utf8"
    assert any(isinstance(item, _WsCredentialRedactionFilter) for item in handler.filters)

    logging.getLogger("app.test.logging.configure").info(
        "configure ok", extra={"run_id": "run-cfg", "tool": "file_read"}
    )
    handler.flush()

    payload = json.loads(log_file.read_text(encoding="utf-8").splitlines()[-1])
    assert payload["message"] == "configure ok"
    assert payload["run_id"] == "run-cfg"
    assert payload["tool"] == "file_read"


def test_configure_logging_is_idempotent(tmp_path: Path, restore_root_logging: None) -> None:
    log_file = tmp_path / "ai.jsonl"
    configure_logging(level=logging.INFO, log_file=log_file)
    root = logging.getLogger()
    first = len([h for h in root.handlers if getattr(h, "_verbot_logging_handler", False)])

    configure_logging(level=logging.INFO, log_file=log_file)
    second = len([h for h in root.handlers if getattr(h, "_verbot_logging_handler", False)])

    # 控制台 + 文件各一个，重复调用不叠加
    assert first == second == 2