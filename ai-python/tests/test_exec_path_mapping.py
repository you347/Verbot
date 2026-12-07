"""exec 容器路径映射：宿主任务/产出路径 → /workspace、/output。"""

from __future__ import annotations

import sys
from pathlib import Path

AI_PYTHON_DIR = Path(__file__).resolve().parents[1]
if str(AI_PYTHON_DIR) not in sys.path:
    sys.path.insert(0, str(AI_PYTHON_DIR))

from app.core.config import settings  # noqa: E402
from app.tools.exec_tools import _map_host_paths_for_container  # noqa: E402


def test_maps_workspace_and_output(monkeypatch, tmp_path: Path) -> None:
    output = tmp_path / "output"
    monkeypatch.setattr(settings, "sandbox_output_dir", str(output))
    ws = "/workspaces/Desktop/verbottest/output"
    source = f"open('{ws}/a.html').read(); open('{output.as_posix()}/b.txt','w')"
    mapped = _map_host_paths_for_container(source, ws)
    assert "open('/workspace/a.html').read()" in mapped
    assert "/output" in mapped and "b.txt" in mapped


def test_keeps_unrelated_paths(monkeypatch, tmp_path: Path) -> None:
    monkeypatch.setattr(settings, "sandbox_output_dir", str(tmp_path / "out"))
    source = "print('/tmp/x')"
    assert _map_host_paths_for_container(source, "/workspaces/ws") == source
