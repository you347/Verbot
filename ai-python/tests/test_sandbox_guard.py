"""本文件用途
------------
L1 沙箱补齐维度单测：临时目录根 / 文件类型黑名单 / 文件大小上限 /
按 agent_id 分桶限流 / ``sandbox_config_snapshot`` 只增不删 / 门禁回归。

覆盖
----
- P1落地设计 §1.2：S9 每分钟第 61 次→429、S10 exec 类工具→40301
- 安全沙箱设计 §3.1（三处根）/ 维度 2、3、6
- P1落地设计 §9.2（错误码映射）

运行方式
--------
    python -m pytest ai-python/tests/test_sandbox_guard.py -v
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
from app.safety.rate_limit import check_rate_limit, reset_rate_limit_state  # noqa: E402
from app.safety.sandbox_guard import (  # noqa: E402
    assert_file_size_allowed,
    assert_file_type_allowed,
    default_allowed_roots,
    sandbox_config_snapshot,
)
from app.schemas.common import (  # noqa: E402
    FileTypeBlockedError,
    OutboundBlockedError,
    RateLimitedError,
    UpstreamError,
)


class TestAllowedRoots:
    def test_three_roots_without_workspace(self) -> None:
        roots = default_allowed_roots()
        assert len(roots) == 2
        assert settings.sandbox_output_path in roots
        assert settings.sandbox_temp_path in roots

    def test_three_roots_with_workspace(self, tmp_path: Path) -> None:
        roots = default_allowed_roots(str(tmp_path))
        assert len(roots) == 3
        assert settings.sandbox_output_path in roots
        assert settings.sandbox_temp_path in roots
        assert tmp_path.resolve() in [r.expanduser().resolve(strict=False) for r in roots]

    def test_temp_root_scoped_by_task_context(self) -> None:
        from app.jobs.context import (
            ToolCallContext,
            reset_tool_call_context,
            set_tool_call_context,
        )

        token = set_tool_call_context(
            ToolCallContext(user_id=1, task_id=42, run_id="r1", tool_call_id="c1")
        )
        try:
            roots = default_allowed_roots()
        finally:
            reset_tool_call_context(token)
        expected = (settings.sandbox_temp_path / "tasks" / "42").resolve(strict=False)
        assert expected in roots
        assert settings.sandbox_temp_path not in roots


class TestFileTypeGuard:
    @pytest.mark.parametrize("ext", [".exe", ".bat", ".ps1", ".cmd", ".com", ".scr"])
    def test_blocked_extensions(self, tmp_path: Path, ext: str) -> None:
        target = tmp_path / f"payload{ext}"
        with pytest.raises(FileTypeBlockedError) as exc:
            assert_file_type_allowed(target, mode="read")
        assert exc.value.code == 40301
        assert exc.value.http_status == 403

    def test_case_insensitive(self, tmp_path: Path) -> None:
        with pytest.raises(FileTypeBlockedError):
            assert_file_type_allowed(tmp_path / "A.EXE", mode="read")

    def test_safe_extension_passes(self, tmp_path: Path) -> None:
        assert_file_type_allowed(tmp_path / "a.txt", mode="read")  # 不抛异常


class TestFileSizeGuard:
    def test_oversize_returns_413(self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
        target = tmp_path / "a.bin"
        target.write_bytes(b"12345")
        monkeypatch.setattr(settings, "file_read_max_mb", 0)
        with pytest.raises(Exception) as exc:
            assert_file_size_allowed(target)
        assert exc.value.code == 40001
        assert exc.value.http_status == 413

    def test_within_limit_passes(self, tmp_path: Path) -> None:
        target = tmp_path / "a.txt"
        target.write_text("ok", encoding="utf-8")
        assert_file_size_allowed(target)  # 默认 100MB，不抛


class TestRateLimit:
    def setup_method(self) -> None:
        reset_rate_limit_state()

    def teardown_method(self) -> None:
        reset_rate_limit_state()

    def test_61st_call_returns_429(self) -> None:
        # 固定窗口：避免 60 次真实调用跨越分钟边界（或 Redis 回退耗时）导致计数清零。
        for _ in range(60):
            check_rate_limit(1, now=1000.0)
        with pytest.raises(RateLimitedError) as exc:
            check_rate_limit(1, now=1000.0)
        assert exc.value.code == 42901
        assert exc.value.http_status == 429

    def test_buckets_are_per_agent(self) -> None:
        for _ in range(60):
            check_rate_limit(1, now=1000.0)
        check_rate_limit(2, now=1000.0)  # 另一 Agent 不受影响

    def test_window_rollover_resets(self) -> None:
        for _ in range(60):
            check_rate_limit(1, now=1000.0)
        check_rate_limit(1, now=1060.0)  # 下一分钟窗口，计数清零

    def test_custom_limit(self) -> None:
        # 固定窗口：避免三次真实调用跨越分钟边界导致计数清零（时间相关 flake）。
        check_rate_limit(1, limit=2, now=1000.0)
        check_rate_limit(1, limit=2, now=1000.0)
        with pytest.raises(RateLimitedError):
            check_rate_limit(1, limit=2, now=1000.0)


class TestSnapshotOnlyAdds:
    def test_existing_keys_preserved(self) -> None:
        snapshot = sandbox_config_snapshot()
        for key in ("sandbox_enabled", "sandbox_output_dir", "blocked_tools"):
            assert key in snapshot

    def test_new_keys_present(self) -> None:
        snapshot = sandbox_config_snapshot()
        for key in (
            "sandbox_temp_dir",
            "file_type_blocklist",
            "file_read_max_mb",
            "file_read_max_chars",
            "tool_rate_limit_per_min",
            "web_scrape_allowed_domain_count",
            "web_scrape_allowed_ports",
        ):
            assert key in snapshot


class TestNewExceptionCodes:
    def test_frozen_codes_reused(self) -> None:
        assert FileTypeBlockedError(".exe").code == 40301
        assert OutboundBlockedError("x").code == 40301
        assert OutboundBlockedError("x").http_status == 403
        assert RateLimitedError().code == 42901
        assert RateLimitedError().http_status == 429
        assert UpstreamError().code == 50001
        assert UpstreamError().http_status == 502

    def test_outbound_message_hides_details(self) -> None:
        exc = OutboundBlockedError("解析到内网 10.0.0.5")
        assert exc.message == "目标地址不允许访问"
        assert "10.0.0.5" not in exc.message


class TestRateLimitIntegration:
    def test_tool_handler_enforces_rate_limit(self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
        from app.tools.file_tools import file_search

        workspace = tmp_path / "ws"
        workspace.mkdir()
        (workspace / "a.txt").write_text("x", encoding="utf-8")
        reset_rate_limit_state()
        monkeypatch.setattr(settings, "tool_rate_limit_per_min", 1)
        # 固定分钟窗口，避免第一次调用在 :59、第二次落到下一分钟导致“未超限”的时序 flake。
        from app.safety import rate_limit
        monkeypatch.setattr(rate_limit.time, "time", lambda: 1000.0)

        asyncio.run(file_search(str(workspace), "*.txt", workspace_path=str(workspace), agent_id=7))
        with pytest.raises(RateLimitedError):
            asyncio.run(file_search(str(workspace), "*.txt", workspace_path=str(workspace), agent_id=7))
        reset_rate_limit_state()