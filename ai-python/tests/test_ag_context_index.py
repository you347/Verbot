"""AG-2 §5 index 覆盖：忽略目录、敏感文件不读内容、符号链接不跟随、
数量/大小上限、Markdown/代码标题与 head、JSON 序列化、关键词检索。

全部使用 ``tmp_path`` 真实文件；不联网、不读真实 .env/密钥。
"""

from __future__ import annotations

import json
import os
import subprocess
from pathlib import Path

import pytest

from app.context.index import (
    WorkspaceIndex,
    build_index,
    read_path_entry,
    search_index,
)


def _write(path: Path, text: str) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")
    return path


IGNORED_FILES = [
    ".git/config",
    "node_modules/pkg/index.js",
    ".venv/lib.py",
    "venv/x.py",
    "dist/a.js",
    "build/b.js",
    "__pycache__/c.pyc",
    ".pytest_cache/p",
    "data/d.txt",
    "output/o.txt",
    ".run/r.txt",
    ".verbot/snapshots/s.json",
]

SENSITIVE_FILES = [
    ".env",
    ".env.local",
    "key.pem",
    "id.key",
    "cert.p12",
    "app.jks",
    "credentials.json",
    "secrets.yaml",
    "app.sqlite",
    "app.db",
]


def test_ignore_and_sensitive_policy(tmp_path: Path) -> None:
    root = tmp_path / "ws"
    _write(root / "keep.md", "# Keep\nhello")
    _write(root / "src" / "main.py", "# main\nprint(1)")
    _write(root / ".verbot" / "rules" / "a.md", "# project rule")
    for rel in IGNORED_FILES:
        _write(root / rel, "ignored")
    marker = "SENSITIVE_MARKER_123"
    for rel in SENSITIVE_FILES:
        _write(root / rel, marker)
    _write(root / ".ssh" / "id_rsa", marker)
    _write(root / "vendor" / "v.py", "# vendored")

    index = build_index(root, ignore=["vendor"])

    paths = [entry.path for entry in index.entries]
    assert paths == sorted(paths), "条目必须按路径确定性排序"
    assert "keep.md" in paths
    assert "src/main.py" in paths
    assert ".verbot/rules/a.md" in paths
    for rel in IGNORED_FILES:
        assert rel not in paths
    assert "vendor/v.py" not in paths
    # 敏感文件保留元数据路径，但绝不读内容
    for rel in SENSITIVE_FILES:
        entry = index.lookup(rel)
        assert entry is not None, rel
        assert entry.sensitive is True
        assert entry.head == ""
        assert entry.headings == []
    # .ssh 整个目录跳过（连元数据都不留）
    assert ".ssh/id_rsa" not in paths
    assert marker not in json.dumps(index.to_dict(), ensure_ascii=False)


def test_markdown_and_code_headings_and_head(tmp_path: Path) -> None:
    root = tmp_path / "ws"
    _write(root / "docs" / "guide.md", "# Guide\n\n## Install\ncontent")
    _write(root / "src" / "app.py", "# Entry point\nprint(1)")
    _write(root / "config.json", '{"key": "value"}')

    index = build_index(root)

    guide = index.lookup("docs/guide.md")
    assert guide is not None
    assert guide.headings == ["Guide", "Install"]
    assert guide.head.startswith("# Guide")

    app = index.lookup("src/app.py")
    assert app is not None
    assert "Entry point" in app.headings

    config = index.lookup("config.json")
    assert config is not None
    assert config.head.startswith('{"key"')


def test_file_count_and_per_file_limits(tmp_path: Path) -> None:
    root = tmp_path / "ws"
    for number in range(6):
        _write(root / f"f{number}.txt", "x" * 50)

    capped = build_index(root, max_files=3)
    assert [entry.path for entry in capped.entries] == ["f0.txt", "f1.txt", "f2.txt"]
    assert capped.truncated is True
    assert any("file count capped" in warning for warning in capped.warnings)

    big_root = tmp_path / "big"
    _write(big_root / "big.txt", "y" * 100)
    limited = build_index(big_root, max_file_bytes=10)
    entry = limited.lookup("big.txt")
    assert entry is not None
    assert entry.truncated is True
    assert len(entry.head) == 10


def _try_dir_link(link: Path, target: Path) -> bool:
    """优先建符号链接；Windows 无权限时退化为 junction（同样属于 reparse point）。"""
    try:
        link.symlink_to(target, target_is_directory=True)
        return True
    except (OSError, NotImplementedError):
        pass
    if os.name == "nt":
        result = subprocess.run(
            ["cmd", "/c", "mklink", "/J", str(link), str(target)],
            capture_output=True,
            text=True,
            check=False,
        )
        return result.returncode == 0
    return False


def test_links_are_not_followed(tmp_path: Path) -> None:
    root = tmp_path / "ws"
    root.mkdir()
    outside_dir = tmp_path / "outside"
    outside_file = _write(outside_dir / "secret.txt", "outside content")

    file_link = False
    try:
        (root / "link.txt").symlink_to(outside_file)
        file_link = True
    except (OSError, NotImplementedError):
        pass
    dir_link = _try_dir_link(root / "linkdir", outside_dir)
    if not file_link and not dir_link:
        pytest.skip("neither symlink nor junction could be created on this host")

    index = build_index(root)

    assert index.entries == []
    assert any("not followed" in warning for warning in index.warnings)
    if file_link:
        assert read_path_entry(root, "link.txt") is None
    if dir_link:
        assert read_path_entry(root, "linkdir/secret.txt") is None


def test_binary_file_metadata_only(tmp_path: Path) -> None:
    root = tmp_path / "ws"
    root.mkdir()
    (root / "bin.dat").write_bytes(b"\x00\x01\x02hello")

    index = build_index(root)

    entry = index.lookup("bin.dat")
    assert entry is not None
    assert entry.binary is True
    assert entry.head == ""
    assert entry.headings == []


def test_head_is_scrubbed_for_secrets(tmp_path: Path) -> None:
    root = tmp_path / "ws"
    _write(
        root / "cfg.py",
        'api_key = "sk-ABCDEFGHIJK123456"\npassword: hunter2secret\nnormal line\n',
    )

    index = build_index(root)

    entry = index.lookup("cfg.py")
    assert entry is not None
    assert "sk-ABCDEFGHIJK123456" not in entry.head
    assert "hunter2secret" not in entry.head
    assert "<redacted>" in entry.head
    assert "normal line" in entry.head


def test_json_serializable_and_roundtrip(tmp_path: Path) -> None:
    root = tmp_path / "ws"
    _write(root / "a.md", "# A\nbody")
    index = build_index(root)

    payload = json.dumps(index.to_dict(), ensure_ascii=False)
    restored = WorkspaceIndex.from_dict(json.loads(payload))

    assert restored.root == index.root
    assert restored.truncated == index.truncated
    assert [entry.to_dict() for entry in restored.entries] == [
        entry.to_dict() for entry in index.entries
    ]
    assert restored.lookup("a.md") is not None


def test_root_validation(tmp_path: Path) -> None:
    with pytest.raises(ValueError):
        build_index(tmp_path / "missing")

    file_path = _write(tmp_path / "not_a_dir.txt", "x")
    with pytest.raises(ValueError):
        build_index(file_path)

    with pytest.raises(ValueError):
        build_index(tmp_path, max_files=0)


def test_read_path_entry_guards(tmp_path: Path) -> None:
    root = tmp_path / "ws"
    _write(root / "src" / "a.py", "# A file\nbody")
    _write(root / ".env", "SECRET=1")

    assert read_path_entry(root, "../a.py") is None
    assert read_path_entry(root, str(root / "src" / "a.py")) is None
    assert read_path_entry(root, "missing.py") is None

    sensitive = read_path_entry(root, ".env")
    assert sensitive is not None
    assert sensitive.sensitive is True
    assert sensitive.head == ""

    normal = read_path_entry(root, "src/a.py")
    assert normal is not None
    assert normal.head.startswith("# A file")


def test_search_index_keyword_scoring_and_limits(tmp_path: Path) -> None:
    root = tmp_path / "ws"
    _write(root / "src" / "auth" / "login.py", "# Login handler\nauth token flow")
    _write(root / "docs" / "auth.md", "# Auth guide\nlogin and auth")
    _write(root / "src" / "util.py", "# helpers\ndef x(): pass")
    index = build_index(root)

    hits = search_index(index, "auth")
    hit_paths = [hit.path for hit in hits]
    assert "src/auth/login.py" in hit_paths
    assert "docs/auth.md" in hit_paths
    assert "src/util.py" not in hit_paths
    assert all(hit.citation == hit.path for hit in hits)
    assert [hit.score for hit in hits] == sorted(
        (hit.score for hit in hits), reverse=True
    )

    upper = search_index(index, "AUTH")
    assert [hit.path for hit in upper] == hit_paths
    assert len(search_index(index, "auth", limit=1)) == 1
    assert search_index(index, "auth", limit=0) == []
    assert search_index(index, "") == []
    assert search_index(None, "auth") == []


def test_deterministic_build_order(tmp_path: Path) -> None:
    root = tmp_path / "ws"
    _write(root / "z.txt", "z")
    _write(root / "a" / "m.txt", "m")
    _write(root / "b.txt", "b")

    first = [entry.path for entry in build_index(root).entries]
    second = [entry.path for entry in build_index(root).entries]

    assert first == second == ["a/m.txt", "b.txt", "z.txt"]