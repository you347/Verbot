"""V2-A2 定向测试：canonical workspace、工具参数不可覆盖、原子写/追加锁、Office staged_path。

运行：``python -m pytest ai-python/tests/test_v2a2_workspace_boundary.py -v``
"""

from __future__ import annotations

import asyncio
import os
import sys
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Any

import pytest

AI_PYTHON_DIR = Path(__file__).resolve().parents[1]
if str(AI_PYTHON_DIR) not in sys.path:
    sys.path.insert(0, str(AI_PYTHON_DIR))

from app.core import orchestrator as orch  # noqa: E402
from app.core.config import settings  # noqa: E402
from app.office._common import staged_path  # noqa: E402
from app.safety.sandbox_guard import (  # noqa: E402
    canonical_workspace_path,
    same_workspace,
)
from app.tools.file_tools import file_write  # noqa: E402


def run(coro):
    return asyncio.run(coro)


@pytest.fixture()
def sandbox_output(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    out = tmp_path / "output"
    monkeypatch.setattr(settings, "sandbox_output_dir", str(out))
    return out


# ---------------------------------------------------------------------------
# canonical workspace
# ---------------------------------------------------------------------------


class TestCanonicalWorkspace:
    def test_blank_relative_missing_rejected(self, tmp_path: Path) -> None:
        assert canonical_workspace_path(None) is None
        assert canonical_workspace_path("   ") is None
        assert canonical_workspace_path("relative/ws") is None
        assert canonical_workspace_path(str(tmp_path / "missing")) is None

    def test_directory_canonicalized(self, tmp_path: Path) -> None:
        ws = tmp_path / "ws"
        ws.mkdir()
        canonical = canonical_workspace_path(str(tmp_path / "ws" / ".." / "ws"))
        assert canonical == os.path.realpath(str(ws))

    def test_same_workspace_uses_realpath_not_string(self, tmp_path: Path) -> None:
        ws = tmp_path / "ws"
        ws.mkdir()
        assert same_workspace(str(ws), str(ws) + os.sep)
        assert same_workspace(str(ws), str(tmp_path / "ws" / "."))
        assert not same_workspace(str(ws), str(tmp_path / "other"))
        assert not same_workspace("", str(ws))


# ---------------------------------------------------------------------------
# 工具调用参数不能覆盖 ctx workspace
# ---------------------------------------------------------------------------


class TestToolWorkspaceInjection:
    def test_call_args_workspace_is_ignored(self, tmp_path: Path) -> None:
        captured: dict[str, Any] = {}

        async def handler(
            path: str, workspace_path: str | None = None, agent_id: int | None = None
        ) -> str:
            captured["path"] = path
            captured["workspace_path"] = workspace_path
            return "ok"

        run(
            orch._call_tool_handler_with_snapshot(
                handler,
                name="file_write",
                call_args={"path": "a.txt", "workspace_path": "/evil/override"},
                workspace_path=str(tmp_path),
                agent_id=1,
                task_id=None,
                step_order=1,
            )
        )

        assert captured["workspace_path"] == str(tmp_path)
        assert captured["path"] == "a.txt"

    def test_ctx_workspace_is_injected_when_absent(self, tmp_path: Path) -> None:
        captured: dict[str, Any] = {}

        async def handler(
            path: str, workspace_path: str | None = None, agent_id: int | None = None
        ) -> str:
            captured["workspace_path"] = workspace_path
            return "ok"

        run(
            orch._call_tool_handler_with_snapshot(
                handler,
                name="file_write",
                call_args={"path": "a.txt"},
                workspace_path=str(tmp_path),
                agent_id=1,
                task_id=None,
                step_order=1,
            )
        )

        assert captured["workspace_path"] == str(tmp_path)


# ---------------------------------------------------------------------------
# file_write 原子性
# ---------------------------------------------------------------------------


class TestAtomicFileWrite:
    def test_overwrite_replaces_whole_file_without_tmp(
        self, tmp_path: Path, sandbox_output: Path
    ) -> None:
        target = tmp_path / "a.txt"
        target.write_text("OLD", encoding="utf-8")
        payload = "N" * 20000
        result = run(file_write(str(target), payload, mode="w", workspace_path=str(tmp_path)))

        assert result.ok is True
        assert target.read_text(encoding="utf-8") == payload
        assert not list(tmp_path.glob(f".{target.name}.*.tmp"))

    def test_interruption_keeps_old_content_and_cleans_tmp(
        self, tmp_path: Path, sandbox_output: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        target = tmp_path / "a.txt"
        target.write_text("OLD", encoding="utf-8")

        def boom(src, dst):
            raise OSError("simulated crash before replace")

        monkeypatch.setattr("app.tools.file_tools.os.replace", boom)

        with pytest.raises(OSError):
            run(file_write(str(target), "NEW" * 10000, mode="w", workspace_path=str(tmp_path)))

        assert target.read_text(encoding="utf-8") == "OLD"
        assert not list(tmp_path.glob(f".{target.name}.*.tmp"))

    def test_concurrent_overwrite_yields_one_complete_version(
        self, tmp_path: Path, sandbox_output: Path
    ) -> None:
        target = tmp_path / "race.txt"
        a = "A" * 50000
        b = "B" * 50000

        def writer(text: str) -> None:
            run(file_write(str(target), text, mode="w", workspace_path=str(tmp_path)))

        with ThreadPoolExecutor(max_workers=2) as pool:
            list(pool.map(writer, [a, b]))

        final = target.read_text(encoding="utf-8")
        assert final in (a, b), "并发覆盖的最终内容必须是某个完整版本"
        assert len(final) == 50000

    def test_concurrent_append_does_not_lose_chunks(
        self, tmp_path: Path, sandbox_output: Path
    ) -> None:
        target = tmp_path / "append.txt"

        def writer(chunk: str) -> None:
            for _ in range(20):
                run(file_write(str(target), chunk, mode="a", workspace_path=str(tmp_path)))

        with ThreadPoolExecutor(max_workers=2) as pool:
            list(pool.map(writer, ["x", "y"]))

        final = target.read_text(encoding="utf-8")
        assert len(final) == 40
        assert final.count("x") == 20
        assert final.count("y") == 20


# ---------------------------------------------------------------------------
# Office staged_path
# ---------------------------------------------------------------------------


class TestOfficeStagedPath:
    def test_staged_write_readback_and_no_tmp(self, tmp_path: Path) -> None:
        target = tmp_path / "doc.bin"
        with staged_path(target) as tmp:
            tmp.write_bytes(b"OFFICE" * 1000)
        assert target.read_bytes() == b"OFFICE" * 1000
        assert not list(tmp_path.glob(f".{target.name}.*.tmp"))

    def test_staged_failure_keeps_old_and_cleans_tmp(self, tmp_path: Path) -> None:
        target = tmp_path / "doc.bin"
        target.write_bytes(b"OLD")
        with pytest.raises(RuntimeError):
            with staged_path(target) as tmp:
                tmp.write_bytes(b"NEW")
                raise RuntimeError("simulated failure")
        assert target.read_bytes() == b"OLD"
        assert not list(tmp_path.glob(f".{target.name}.*.tmp"))

    def test_concurrent_staged_write_is_complete(self, tmp_path: Path) -> None:
        target = tmp_path / "doc.bin"
        payloads = [b"A" * 30000, b"B" * 30000]

        def writer(data: bytes) -> None:
            with staged_path(target) as tmp:
                tmp.write_bytes(data)

        with ThreadPoolExecutor(max_workers=2) as pool:
            list(pool.map(writer, payloads))

        assert target.read_bytes() in payloads