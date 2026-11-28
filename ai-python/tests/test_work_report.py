"""工作简报与用量回调的单测（第八期）。

锁住两条不变式：
1. 简报只写事实 —— 交付物只收 ``file_write`` 成功项，失败的工具调用进证据但不进交付物；
2. 用量不伪装 —— 模型没返回 usage 时必须 ``is_estimated=True`` 且 token 为 ``None``。
"""

from __future__ import annotations

import asyncio
from types import SimpleNamespace
from typing import Any

import pytest

from app.core import orchestrator as orch
from app.schemas.internal import AgentConfig


def _state(**overrides: Any) -> dict[str, Any]:
    state: dict[str, Any] = {
        "task_id": 42,
        "agent_id": 7,
        "user_id": 1,
        "agent_config": AgentConfig(id=7, name="百炼助手", model_name="qwen-plus"),
        "final_output": "已完成：写入 report.txt。",
        "tool_trace": [],
    }
    state.update(overrides)
    return state


class TestBuildWorkReport:
    def test_deliverables_only_from_successful_file_write(self) -> None:
        state = _state(
            tool_trace=[
                {"tool": "file_read", "ok": True, "elapsed_ms": 3,
                 "args": {"path": "C:/ws/a.md"}, "message": "读取成功", "data": None},
                {"tool": "file_write", "ok": False, "elapsed_ms": 0,
                 "args": {"path": "demo-workspace/x.txt"}, "message": "路径不在工作区内", "data": None},
                {"tool": "file_write", "ok": True, "elapsed_ms": 9,
                 "args": {"path": "C:/ws/report.txt"},
                 "message": "写入成功，28 字节",
                 "data": {"path": "C:/ws/report.txt", "size": 28}},
            ]
        )

        report = orch._build_work_report(state)  # type: ignore[arg-type]

        assert report.task_id == 42
        assert report.status == "done"
        # 三条调用都要进证据链（失败的也要留痕）
        assert report.evidence is not None and len(report.evidence) == 3
        assert [e["ok"] for e in report.evidence] == [True, False, True]
        # 交付物只收成功的那一次
        assert report.deliverables is not None and len(report.deliverables) == 1
        assert report.deliverables[0]["name"] == "report.txt"
        assert report.deliverables[0]["size_bytes"] == 28
        # 结论留空：宁缺勿造
        assert report.conclusions is None

    def test_empty_trace_yields_no_fake_deliverables(self) -> None:
        report = orch._build_work_report(_state())  # type: ignore[arg-type]

        assert report.deliverables is None
        assert report.evidence is None
        assert report.summary == "已完成：写入 report.txt。"
        # 幂等键按任务固定，重复回调不会堆出多份简报
        assert report.request_id == "report-42"

    def test_summary_is_truncated_and_has_fallback(self) -> None:
        long_report = orch._build_work_report(_state(final_output="x" * 1500))  # type: ignore[arg-type]
        assert len(long_report.summary) == 1000

        empty_report = orch._build_work_report(_state(final_output="   "))  # type: ignore[arg-type]
        assert "未给出文字摘要" in empty_report.summary

    def test_trace_is_capped(self) -> None:
        trace = [
            {"tool": "file_read", "ok": True, "elapsed_ms": 1, "args": {}, "message": "", "data": None}
            for _ in range(80)
        ]
        report = orch._build_work_report(_state(tool_trace=trace))  # type: ignore[arg-type]
        assert report.evidence is not None and len(report.evidence) == 40


class TestUsageReporting:
    def test_missing_usage_marks_estimated(self, monkeypatch: pytest.MonkeyPatch) -> None:
        captured: list[Any] = []

        class _FakeClient:
            async def report_usage(self, payload: Any, **kwargs: Any) -> dict[str, Any]:
                captured.append(payload)
                return {}

        monkeypatch.setattr(
            "app.services.java_callback.get_java_callback_client", lambda: _FakeClient()
        )

        ai = SimpleNamespace(usage_metadata=None, response_metadata={"model_name": "qwen-plus"})
        asyncio.run(
            orch._report_llm_usage_from_message(ai, fallback_model="qwen-plus", task_id=42)
        )

        assert len(captured) == 1
        payload = captured[0]
        assert payload.model_name == "qwen-plus"
        assert payload.input_tokens is None and payload.output_tokens is None
        # 关键：未知必须标成估算，不能伪装成实测
        assert payload.is_estimated is True
        assert payload.llm_calls == 1

    def test_measured_usage_not_estimated(self, monkeypatch: pytest.MonkeyPatch) -> None:
        captured: list[Any] = []

        class _FakeClient:
            async def report_usage(self, payload: Any, **kwargs: Any) -> dict[str, Any]:
                captured.append(payload)
                return {}

        monkeypatch.setattr(
            "app.services.java_callback.get_java_callback_client", lambda: _FakeClient()
        )

        ai = SimpleNamespace(
            usage_metadata={"input_tokens": 120, "output_tokens": 30},
            response_metadata={"model_name": "qwen-plus"},
        )
        asyncio.run(
            orch._report_llm_usage_from_message(ai, fallback_model="qwen-plus", task_id=42)
        )

        payload = captured[0]
        assert payload.input_tokens == 120
        assert payload.output_tokens == 30
        assert payload.is_estimated is False


class TestBudgetFields:
    def test_partial_status_marks_budget_stop(self) -> None:
        """预算超限时简报必须是 partial —— 写成 done 等于把"被叫停"伪装成"做完了"。"""
        report = orch._build_work_report(_state(), status="partial")  # type: ignore[arg-type]
        assert report.status == "partial"

    def test_graph_state_declares_budget_and_trace(self) -> None:
        """字段必须声明在 TypedDict 里：未声明的键会被 LangGraph 丢弃（本轮踩过）。"""
        annotations = orch.TaskGraphState.__annotations__
        for key in ("token_budget", "tokens_used", "budget_warned", "budget_exceeded", "tool_trace"):
            assert key in annotations, f"{key} 未声明，图执行时会被丢掉"
