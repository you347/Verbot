"""P1 ReAct 同轮工具批处理门禁（纯函数，不执行工具）。"""

from app.core.orchestrator import READONLY_BATCH_TOOLS, _split_tool_batch


def _call(name: str, call_id: str) -> dict:
    return {"name": name, "id": call_id, "args": {}}


def test_readonly_batch_is_kept_together() -> None:
    calls = [_call("file_read", "a"), _call("grep", "b"), _call("web_search", "c")]
    allowed, skipped = _split_tool_batch(calls)
    assert allowed == calls
    assert skipped == []


def test_mixed_batch_keeps_only_first_and_reports_rest() -> None:
    calls = [_call("file_read", "a"), _call("file_edit", "b"), _call("shell_exec", "c")]
    allowed, skipped = _split_tool_batch(calls)
    assert allowed == [calls[0]]
    assert skipped == calls[1:]


def test_single_non_readonly_is_unchanged() -> None:
    calls = [_call("file_edit", "a")]
    allowed, skipped = _split_tool_batch(calls)
    assert allowed == calls
    assert skipped == []


def test_readonly_set_matches_p1_contract() -> None:
    assert {"file_read", "file_search", "grep", "code_search", "web_search"} == set(
        READONLY_BATCH_TOOLS
    )