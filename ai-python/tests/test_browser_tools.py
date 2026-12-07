"""browser 工具宿主侧：结果解析、截图落盘与路径边界。"""

from __future__ import annotations

import asyncio
import base64
import json
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest

AI_PYTHON_DIR = Path(__file__).resolve().parents[1]
if str(AI_PYTHON_DIR) not in sys.path:
    sys.path.insert(0, str(AI_PYTHON_DIR))

from app.core.config import settings  # noqa: E402
from app.tools import browser_tools  # noqa: E402


def run(coro):
    return asyncio.run(coro)


class FakeExecutor:
    def __init__(self, payload: dict) -> None:
        self.payload = payload
        self.last_source = ""

    def run_net_python(self, source: str, *, name: str, timeout_s: int):
        self.last_source = source
        encoded = base64.b64encode(json.dumps(self.payload).encode("utf-8")).decode("ascii")
        return SimpleNamespace(
            ok=True,
            exit_code=0,
            stdout="__BROWSER_RESULT__" + encoded,
            stderr="",
            timed_out=False,
            truncated=False,
            elapsed_ms=12,
            timeout_s=timeout_s,
        )


@pytest.fixture()
def workspace(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    root = tmp_path / "ws"
    root.mkdir()
    monkeypatch.setattr(settings, "sandbox_enabled", True)
    monkeypatch.setattr(settings, "sandbox_output_dir", str(tmp_path / "output"))
    return root


def test_browser_parses_actions_and_saves_screenshot(
    workspace: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    screenshot = b"\xff\xd8fakejpeg"
    payload = {
        "actions": [{"index": 0, "type": "open", "ok": True}],
        "page": {"url": "https://example.com", "title": "Example", "text": "hello", "links": [], "forms": []},
        "screenshot": {
            "base64": base64.b64encode(screenshot).decode("ascii"),
            "mime": "image/jpeg",
            "quality": 35,
            "bytes": len(screenshot),
        },
        "console_errors": [],
    }
    executor = FakeExecutor(payload)
    monkeypatch.setattr("sandbox.runner.get_sandbox_executor", lambda: executor)
    monkeypatch.setattr(browser_tools, "assert_outbound_allowed", lambda *a, **k: [])

    target = workspace / "shot.jpg"
    result = run(
        browser_tools.browser(
            [{"type": "open", "url": "https://example.com"}, {"type": "screenshot", "path": str(target)}],
            workspace_path=str(workspace),
        )
    )
    assert result.ok is True
    assert target.read_bytes() == screenshot
    assert result.data["page"]["title"] == "Example"
    assert result.data["screenshot"]["bytes"] == len(screenshot)


def test_browser_rejects_screenshot_outside_roots(
    workspace: Path, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    payload = {
        "actions": [{"index": 0, "type": "screenshot", "ok": True}],
        "page": {"url": "https://example.com", "title": "", "text": "", "links": [], "forms": []},
        "screenshot": {
            "base64": base64.b64encode(b"x").decode("ascii"),
            "mime": "image/jpeg",
            "quality": 20,
            "bytes": 1,
        },
        "console_errors": [],
    }
    monkeypatch.setattr("sandbox.runner.get_sandbox_executor", lambda: FakeExecutor(payload))
    monkeypatch.setattr(browser_tools, "assert_outbound_allowed", lambda *a, **k: [])
    result = run(
        browser_tools.browser(
            [{"type": "screenshot", "path": str(tmp_path / "outside.jpg")}],
            workspace_path=str(workspace),
        )
    )
    assert result.ok is False
    assert "不在工作区" in result.message