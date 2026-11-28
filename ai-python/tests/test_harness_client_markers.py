"""H3B 收尾：Harness Job 客户端错误标识/不可重试集合。"""

from __future__ import annotations

import sys
from pathlib import Path

AI_DIR = Path(__file__).resolve().parents[1]
if str(AI_DIR) not in sys.path:
    sys.path.insert(0, str(AI_DIR))

from app.jobs.client import NON_RETRY_MARKERS, _extract_error_marker  # noqa: E402


def test_extract_reason_code_from_data() -> None:
    body = {"code": 503, "message": "后台任务未启用", "data": {"reason_code": "HARNESS_JOBS_DISABLED"}}
    assert _extract_error_marker(body) == "HARNESS_JOBS_DISABLED"


def test_non_retry_markers_are_disabled_and_spool() -> None:
    assert NON_RETRY_MARKERS == frozenset(
        {"HARNESS_JOBS_DISABLED", "HARNESS_SPOOL_UNAVAILABLE"}
    )