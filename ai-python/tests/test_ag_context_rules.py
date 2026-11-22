"""AG-2 §5 rules 覆盖：AGENTS.md 根/嵌套优先级、项目/用户/显式顺序、截断、
缺失/非 UTF-8/二进制、敏感文件拒绝、确定性排序。

全部使用 ``tmp_path`` 真实文件；不联网、不读真实 .env/密钥。
"""

from __future__ import annotations

from pathlib import Path

import pytest

from app.context.rules import (
    PRIORITY_AGENTS_BASE,
    PRIORITY_EXPLICIT,
    PRIORITY_PROJECT,
    PRIORITY_USER,
    RuleBundle,
    RuleSource,
    discover_rules,
)


def _write(path: Path, text: str) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")
    return path


def test_agents_root_and_nearest_ancestor_priority(tmp_path: Path) -> None:
    root = tmp_path / "ws"
    _write(root / "AGENTS.md", "root rules")
    _write(root / "src" / "AGENTS.md", "src rules")
    _write(root / "src" / "deep" / "AGENTS.md", "deep rules")
    target = _write(root / "src" / "deep" / "file.py", "print('x')")

    bundle = discover_rules(root, target_paths=[target])

    agents = [source for source in bundle.sources if source.kind == "agents_md"]
    assert [source.path for source in agents] == [
        "src/deep/AGENTS.md",
        "src/AGENTS.md",
        "AGENTS.md",
    ]
    assert [source.priority for source in agents] == [
        PRIORITY_AGENTS_BASE + 2,
        PRIORITY_AGENTS_BASE + 1,
        PRIORITY_AGENTS_BASE,
    ]
    assert bundle.text_by_priority == ["deep rules", "src rules", "root rules"]


def test_two_targets_dedupe_same_agents_and_order_by_path(tmp_path: Path) -> None:
    root = tmp_path / "ws"
    _write(root / "AGENTS.md", "root")
    _write(root / "a" / "AGENTS.md", "a rules")
    _write(root / "b" / "AGENTS.md", "b rules")
    target_a = _write(root / "a" / "x.py", "")
    target_b = _write(root / "b" / "y.py", "")

    bundle = discover_rules(root, target_paths=[target_a, target_b, target_a])

    agents = [source.path for source in bundle.sources if source.kind == "agents_md"]
    assert agents == ["a/AGENTS.md", "b/AGENTS.md", "AGENTS.md"]
    assert [source.text for source in bundle.sources] == ["a rules", "b rules", "root"]


def test_explicit_project_user_priority_and_project_ordering(tmp_path: Path) -> None:
    root = tmp_path / "ws"
    _write(root / "AGENTS.md", "agents")
    _write(root / ".verbot" / "rules" / "b.md", "project b")
    _write(root / ".verbot" / "rules" / "a.md", "project a")
    user_dir = tmp_path / "user_rules"
    _write(user_dir / "u2.md", "user 2")
    _write(user_dir / "u1.md", "user 1")

    bundle = discover_rules(
        root, explicit_rules=["explicit inline"], user_rules_path=user_dir
    )

    assert [source.kind for source in bundle.sources] == [
        "explicit",
        "agents_md",
        "project",
        "project",
        "user",
        "user",
    ]
    assert [source.priority for source in bundle.sources] == [
        PRIORITY_EXPLICIT,
        PRIORITY_AGENTS_BASE,
        PRIORITY_PROJECT,
        PRIORITY_PROJECT,
        PRIORITY_USER,
        PRIORITY_USER,
    ]
    assert [source.path for source in bundle.sources if source.kind == "project"] == [
        ".verbot/rules/a.md",
        ".verbot/rules/b.md",
    ]
    assert [source.text for source in bundle.sources] == [
        "explicit inline",
        "agents",
        "project a",
        "project b",
        "user 1",
        "user 2",
    ]
    assert bundle.warnings == []


def test_explicit_rule_accepts_file_path_and_inline_text(tmp_path: Path) -> None:
    root = tmp_path / "ws"
    root.mkdir()
    rule_file = _write(tmp_path / "rules" / "extra.md", "from explicit file")

    bundle = discover_rules(root, explicit_rules=[rule_file, "inline text"])

    assert all(source.kind == "explicit" for source in bundle.sources)
    assert all(source.priority == PRIORITY_EXPLICIT for source in bundle.sources)
    assert {source.text for source in bundle.sources} == {
        "from explicit file",
        "inline text",
    }
    assert any(source.path.endswith("rules/extra.md") for source in bundle.sources)
    assert any(source.path == "inline:1" for source in bundle.sources)


def test_rule_file_truncated_at_byte_limit(tmp_path: Path) -> None:
    root = tmp_path / "ws"
    _write(root / "AGENTS.md", "A" * 100)

    bundle = discover_rules(root, max_file_bytes=16)

    assert len(bundle.sources) == 1
    source = bundle.sources[0]
    assert source.truncated is True
    assert len(source.text) <= 16
    assert any("truncated" in warning for warning in bundle.warnings)


def test_inline_explicit_rule_truncated_at_byte_limit(tmp_path: Path) -> None:
    root = tmp_path / "ws"
    root.mkdir()

    bundle = discover_rules(root, explicit_rules=["B" * 40], max_file_bytes=10)

    assert len(bundle.sources) == 1
    assert bundle.sources[0].truncated is True
    assert len(bundle.sources[0].text) <= 10
    assert any("explicit rule truncated" in warning for warning in bundle.warnings)


def test_missing_user_rules_path_warns(tmp_path: Path) -> None:
    root = tmp_path / "ws"
    root.mkdir()

    bundle = discover_rules(root, user_rules_path=tmp_path / "nope")

    assert bundle.sources == []
    assert any(
        "user_rules_path not found" in warning for warning in bundle.warnings
    )


def test_non_utf8_binary_and_empty_files_skipped(tmp_path: Path) -> None:
    root = tmp_path / "ws"
    root.mkdir()

    (root / "AGENTS.md").write_bytes(b"caf\xe9")  # latin-1, 非 UTF-8 且无 NUL
    bundle = discover_rules(root)
    assert bundle.sources == []
    assert any("non-utf8" in warning for warning in bundle.warnings)

    (root / "AGENTS.md").write_bytes(b"\x00\x01binary")
    bundle = discover_rules(root)
    assert bundle.sources == []
    assert any("binary" in warning for warning in bundle.warnings)

    _write(root / "AGENTS.md", "   \n")
    bundle = discover_rules(root)
    assert bundle.sources == []
    assert any("empty" in warning for warning in bundle.warnings)


def test_sensitive_rule_files_are_never_read(tmp_path: Path) -> None:
    root = tmp_path / "ws"
    marker = "SUPER_SECRET_MARKER_42"
    _write(root / ".verbot" / "rules" / "secrets.md", marker)
    _write(root / ".verbot" / "rules" / "ok.md", "ok rule")
    user_dir = tmp_path / "user_rules"
    _write(user_dir / "credentials.md", marker)
    _write(user_dir / "u.md", "user rule")
    env_file = tmp_path / ".env"
    env_file.write_text(f"API_KEY={marker}", encoding="utf-8")

    bundle = discover_rules(
        root, user_rules_path=user_dir, explicit_rules=[env_file]
    )

    combined = " ".join(source.text for source in bundle.sources)
    assert marker not in combined
    assert [source.text for source in bundle.sources] == ["ok rule", "user rule"]
    assert sum(
        1 for warning in bundle.warnings if "sensitive file refused" in warning
    ) == 3


def test_agents_symlink_not_followed(tmp_path: Path) -> None:
    root = tmp_path / "ws"
    root.mkdir()
    outside = _write(tmp_path / "outside" / "AGENTS.md", "outside rules")
    link = root / "AGENTS.md"
    try:
        link.symlink_to(outside)
    except (OSError, NotImplementedError) as exc:  # Windows 无权限建链接
        pytest.skip(f"symlink not available: {exc}")

    bundle = discover_rules(root)

    assert bundle.sources == []
    assert any("symlink" in warning for warning in bundle.warnings)
    assert "outside rules" not in " ".join(bundle.text_by_priority)


def test_target_outside_workspace_is_ignored(tmp_path: Path) -> None:
    root = tmp_path / "ws"
    _write(root / "AGENTS.md", "root rules")
    outside_dir = tmp_path / "outside"
    _write(outside_dir / "AGENTS.md", "outside rules")
    target = _write(outside_dir / "x.py", "")

    bundle = discover_rules(root, target_paths=[target])

    assert [source.text for source in bundle.sources] == ["root rules"]
    assert any("outside workspace" in warning for warning in bundle.warnings)


def test_missing_workspace_root_warns_but_explicit_still_loaded(
    tmp_path: Path,
) -> None:
    bundle = discover_rules(tmp_path / "missing", explicit_rules=["inline"])

    assert [source.text for source in bundle.sources] == ["inline"]
    assert any("workspace root" in warning for warning in bundle.warnings)


def test_discovery_is_deterministic(tmp_path: Path) -> None:
    root = tmp_path / "ws"
    _write(root / "AGENTS.md", "root")
    _write(root / ".verbot" / "rules" / "c.md", "c")
    _write(root / ".verbot" / "rules" / "b.md", "b")
    _write(root / ".verbot" / "rules" / "a.md", "a")
    user_dir = tmp_path / "user_rules"
    _write(user_dir / "z.md", "z")
    _write(user_dir / "y.md", "y")

    kwargs = {
        "explicit_rules": ["inline"],
        "user_rules_path": user_dir,
    }
    first = discover_rules(root, **kwargs).to_dict()
    second = discover_rules(root, **kwargs).to_dict()

    assert first == second
    assert first["text_by_priority"] == ["inline", "root", "a", "b", "c", "y", "z"]


def test_invalid_max_bytes_rejected(tmp_path: Path) -> None:
    root = tmp_path / "ws"
    root.mkdir()

    with pytest.raises(ValueError):
        discover_rules(root, max_file_bytes=0)


def test_rule_bundle_helpers() -> None:
    bundle = RuleBundle(
        sources=[RuleSource(kind="project", path="a.md", priority=200, text="A")],
        warnings=["w"],
    )

    assert bundle.is_empty is False
    assert bundle.text_by_priority == ["A"]
    assert bundle.to_dict()["sources"][0]["path"] == "a.md"
    assert RuleBundle().is_empty is True