"""AG-2 §5 compose 覆盖：预算截断、citations、规则优先、memory 仅调用方注入、
空工作区不抛错、目标文件/索引命中/敏感文件处理。

使用 ``tmp_path`` 真实文件构建索引；不联网、不调 LLM、不读真实 .env/密钥。
"""

from __future__ import annotations

import json
from pathlib import Path

from app.context.compose import (
    ContextBundle,
    MemorySnippet,
    collect_context,
    compose_context,
)
from app.context.index import WorkspaceIndex, build_index
from app.context.rules import RuleBundle, RuleSource


def _write(path: Path, text: str) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")
    return path


def _source(
    kind: str,
    path: str,
    priority: int,
    text: str,
    truncated: bool = False,
) -> RuleSource:
    return RuleSource(
        kind=kind, path=path, priority=priority, text=text, truncated=truncated
    )


def _rules(*sources: RuleSource, warnings: list[str] | None = None) -> RuleBundle:
    return RuleBundle(sources=list(sources), warnings=list(warnings or []))


def test_priority_order_citations_and_memory_last(tmp_path: Path) -> None:
    root = tmp_path / "ws"
    _write(root / "src" / "auth.py", "# Auth module\nlogin flow")
    _write(root / "src" / "other.py", "# Other\nunrelated")
    index = build_index(root)
    rules = _rules(
        _source("user", "user.md", 100, "USER RULE"),
        _source("project", ".verbot/rules/a.md", 200, "PROJECT RULE"),
        _source("agents_md", "AGENTS.md", 300, "AGENTS RULE"),
        _source("explicit", "inline:1", 400, "EXPLICIT RULE"),
    )

    bundle = compose_context(
        rules=rules,
        index=index,
        query="auth",
        target_paths=["src/auth.py"],
        memory_snippets=["MEMORY SNIPPET"],
        budget_chars=12000,
    )

    markers = [
        "EXPLICIT RULE",
        "AGENTS RULE",
        "PROJECT RULE",
        "USER RULE",
        "# Auth module",
        "MEMORY SNIPPET",
    ]
    positions = [bundle.text.index(marker) for marker in markers]
    assert positions == sorted(positions)
    assert bundle.truncated is False
    assert bundle.citations[0] == "inline:1"
    assert "src/auth.py" in bundle.citations
    # 目标文件与索引命中不得重复出现
    assert bundle.text.count("## 目标文件") == 1
    assert "## 索引命中" not in bundle.text


def test_budget_truncation_keeps_high_priority_rule(tmp_path: Path) -> None:
    rules = _rules(
        _source("project", ".verbot/rules/big.md", 200, "P" * 500),
        _source("explicit", "inline:1", 400, "E" * 50),
    )

    bundle = compose_context(rules=rules, budget_chars=150)

    assert bundle.truncated is True
    assert "E" * 50 in bundle.text
    assert len(bundle.text) <= 150
    assert any("char budget" in warning for warning in bundle.warnings)
    assert bundle.citations[0] == "inline:1"


def test_tiny_budget_returns_empty_text(tmp_path: Path) -> None:
    rules = _rules(_source("explicit", "inline:1", 400, "X" * 100))

    bundle = compose_context(rules=rules, budget_chars=10)

    assert bundle.text == ""
    assert bundle.citations == []
    assert bundle.truncated is True
    assert any("char budget" in warning for warning in bundle.warnings)


def test_empty_workspace_does_not_raise(tmp_path: Path) -> None:
    empty_root = tmp_path / "empty"
    empty_root.mkdir()
    index = build_index(empty_root)

    bundle = compose_context(rules=RuleBundle(), index=index, query="anything")

    assert bundle.text == ""
    assert bundle.citations == []
    assert bundle.truncated is False
    assert bundle.warnings == []

    assert compose_context().text == ""
    assert compose_context(rules=None, index=None).is_empty is True


def test_memory_snippets_only_from_caller() -> None:
    without_memory = compose_context()
    assert "remember this" not in without_memory.text

    with_memory = compose_context(
        memory_snippets=[
            "remember this",
            {"text": "mapped snippet", "source": "agent_memory:7"},
            MemorySnippet(text="typed snippet", source="global_memory:3"),
        ]
    )

    assert "remember this" in with_memory.text
    assert "mapped snippet" in with_memory.text
    assert "typed snippet" in with_memory.text
    assert with_memory.citations == [
        "memory:1",
        "agent_memory:7",
        "global_memory:3",
    ]
    assert with_memory.text.index("remember this") < with_memory.text.index(
        "mapped snippet"
    )


def test_target_file_sensitive_and_missing(tmp_path: Path) -> None:
    root = tmp_path / "ws"
    _write(root / "src" / "a.py", "# A file\nbody")
    _write(root / ".env", "SECRET_MARKER=1")
    index = build_index(root)

    bundle = compose_context(
        index=index,
        target_paths=["src/a.py", root / "src" / "a.py", ".env", "missing.py"],
    )

    assert "# A file" in bundle.text
    assert "SECRET_MARKER" not in bundle.text
    assert bundle.citations.count("src/a.py") == 1
    assert any("sensitive target" in warning for warning in bundle.warnings)
    assert any("not readable" in warning for warning in bundle.warnings)


def test_targets_without_index_are_warned(tmp_path: Path) -> None:
    bundle = compose_context(target_paths=["a.py"])

    assert bundle.text == ""
    assert any("no workspace index" in warning for warning in bundle.warnings)


def test_index_hits_after_targets_and_deduped(tmp_path: Path) -> None:
    root = tmp_path / "ws"
    _write(root / "docs" / "auth.md", "# Auth guide\nlogin and auth")
    _write(root / "other.md", "# Misc\nnothing")
    index = build_index(root)

    bundle = compose_context(index=index, query="auth", target_paths=["docs/auth.md"])

    assert bundle.text.count("## 目标文件") == 1
    assert "## 索引命中" not in bundle.text
    assert bundle.citations == ["docs/auth.md"]


def test_rules_and_index_warnings_propagate(tmp_path: Path) -> None:
    root = tmp_path / "ws"
    root.mkdir()
    fake_index = WorkspaceIndex(root=str(root), warnings=["index: synthetic warning"])
    rules = RuleBundle(warnings=["rules: synthetic warning"])

    bundle = compose_context(rules=rules, index=fake_index)

    assert "rules: synthetic warning" in bundle.warnings
    assert "index: synthetic warning" in bundle.warnings


def test_truncated_source_propagates_flag() -> None:
    rules = _rules(_source("project", "p.md", 200, "partial", truncated=True))

    bundle = compose_context(rules=rules)

    assert bundle.truncated is True
    assert "partial" in bundle.text


def test_collect_context_end_to_end(tmp_path: Path) -> None:
    root = tmp_path / "ws"
    _write(root / "AGENTS.md", "project rule text")
    _write(root / ".verbot" / "rules" / "a.md", "extra project rule")
    _write(root / "src" / "auth.py", "# Auth module\nlogin")

    bundle = collect_context(
        workspace_root=root,
        input_text="auth",
        target_paths=["src/auth.py"],
        budget_chars=4000,
    )

    assert "project rule text" in bundle.text
    assert "extra project rule" in bundle.text
    assert "# Auth module" in bundle.text
    assert "AGENTS.md" in bundle.citations
    assert bundle.truncated is False


def test_collect_context_degrades_on_missing_workspace(tmp_path: Path) -> None:
    bundle = collect_context(workspace_root=tmp_path / "missing", input_text="x")

    assert bundle.text == ""
    assert bundle.citations == []
    assert any("workspace root" in warning for warning in bundle.warnings)
    assert any("index build failed" in warning for warning in bundle.warnings)


def test_bundle_to_dict_is_json_serializable() -> None:
    bundle = compose_context(memory_snippets=["x"])

    payload = json.dumps(bundle.to_dict(), ensure_ascii=False)
    restored = json.loads(payload)

    assert restored["text"] == bundle.text
    assert restored["citations"] == bundle.citations
    assert isinstance(ContextBundle().to_dict(), dict)