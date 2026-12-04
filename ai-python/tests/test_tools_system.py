"""本文件用途
------------
P1 系统监控工具单测：``system_monitor``（psutil 只读）。

覆盖
----
- P1落地设计 §4.4 返回字段
- process 明细**不含命令行**（只 name / pid）
- 未知 metric → 40001
- registry 与 seed.sql 的 8 条清单逐项一致

运行方式
--------
    python -m pytest ai-python/tests/test_tools_system.py -v
"""

from __future__ import annotations

import asyncio
import sys
from pathlib import Path

import pytest

AI_PYTHON_DIR = Path(__file__).resolve().parents[1]
if str(AI_PYTHON_DIR) not in sys.path:
    sys.path.insert(0, str(AI_PYTHON_DIR))

from app.core.config import settings  # noqa: E402
from app.safety.rate_limit import reset_rate_limit_state  # noqa: E402
from app.schemas.common import RateLimitedError  # noqa: E402
from app.tools.system_tools import system_monitor  # noqa: E402


def run(coro):
    return asyncio.run(coro)


class TestSystemMonitor:
    def test_all_metrics_fields(self) -> None:
        result = run(system_monitor("all"))
        assert result.ok is True
        for key in (
            "cpu_percent",
            "memory_total",
            "memory_used",
            "memory_percent",
            "disk_total",
            "disk_used",
            "process_count",
        ):
            assert key in result.data

    def test_process_details_exclude_cmdline(self) -> None:
        result = run(system_monitor("process"))
        assert "processes" in result.data
        for proc in result.data["processes"]:
            assert set(proc.keys()) == {"pid", "name"}
            assert "cmdline" not in proc

    def test_default_metric_is_all(self) -> None:
        result = run(system_monitor())
        assert "cpu_percent" in result.data

    def test_unknown_metric_rejected(self) -> None:
        with pytest.raises(Exception) as exc:
            run(system_monitor("network"))
        assert exc.value.code == 40001

    def test_rate_limit_integration(self, monkeypatch: pytest.MonkeyPatch) -> None:
        reset_rate_limit_state()
        monkeypatch.setattr(settings, "tool_rate_limit_per_min", 1)
        # 固定分钟窗口，避免跨 :59 边界导致第二次调用落入下一分钟。
        from app.safety import rate_limit
        monkeypatch.setattr(rate_limit.time, "time", lambda: 1000.0)
        run(system_monitor("cpu", agent_id=99))
        with pytest.raises(RateLimitedError):
            run(system_monitor("cpu", agent_id=99))
        reset_rate_limit_state()


class TestRegistryCatalogMatchesSeed:
    """registry.py 的清单与 database/seed.sql 的 8 条逐项一致。"""

    EXPECTED = [
        ("file_search", "P1", True),
        ("file_read", "P1", True),
        ("file_write", "P1", True),
        ("system_monitor", "P1", True),
        ("web_search", "P1", True),
        ("web_scrape", "P1", True),
        ("code_exec", "P2", False),
        ("shell_exec", "P2", False),
    ]

    def test_catalog_has_all_seed_tools(self) -> None:
        from app.tools.registry import get_tool_registry

        catalog = {item["skill_code"]: item for item in get_tool_registry().to_catalog()}
        # registry 还包含 seed 之外的外部集成工具（如 kwey_*）；本用例只钉 seed 的 8 个。
        assert set(catalog.keys()) >= {code for code, _, _ in self.EXPECTED}
        for code, phase, enabled in self.EXPECTED:
            assert catalog[code]["phase"] == phase
            assert catalog[code]["enabled"] is enabled

    def test_p1_tools_have_handlers(self) -> None:
        from app.tools.registry import get_tool_registry

        registry = get_tool_registry()
        for code in ("file_search", "file_read", "file_write", "system_monitor", "web_search", "web_scrape"):
            spec = registry.assert_invokable(code)
            assert spec.handler is not None, f"{code} 缺少 handler"

    def test_blocked_tools_have_no_phase_gate_regression(self) -> None:
        from app.safety.sandbox_guard import PHASE_GATE_MESSAGE, ToolBlockedError
        from app.tools.registry import get_tool_registry

        for code in ("code_exec", "shell_exec"):
            with pytest.raises(ToolBlockedError) as exc:
                get_tool_registry().assert_invokable(code)
            assert exc.value.message == PHASE_GATE_MESSAGE