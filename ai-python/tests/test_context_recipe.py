"""CLC-R1-C1：``app.context.recipe`` 纯模块测试（03 §3 / §5.1）。

覆盖：
- 空分区不进入 sections、进入 omitted 且原因 ``empty``；
- 相同输入 hash 稳定；内容/顺序变化 hash 必变；config 变化 hash 必变；
- ``run_id``/``created_at`` 等动态值不参与 manifest/hash；
- 静态前缀：head 不变、body 变化时 ``static_prefix_hash`` 不变；
- manifest 序列化后不含任何 section 正文；
- ``total_chars``/``total_est_tokens`` 与 sections 逐项求和一致；
- 超 32KB 时只丢明细、保留聚合与可解释 warning；
- hash 与 03 §3.3 的公式逐字节一致（含独立复算 + golden）。

不读 config/文件/网络，全部在内存中构造。
"""

from __future__ import annotations

import hashlib
import json

import pytest

from app.context.recipe import (
    CONTEXT_RECIPE_VERSION,
    DEFAULT_MANIFEST_MAX_BYTES,
    DEFAULT_RECIPE_CONFIG,
    build_manifest,
    build_section,
    estimate_tokens,
    section_hash,
)

CONFIG: dict[str, int] = {
    "context_recipe_version": 1,
    "tool_context_max_chars": 4000,
    "react_context_max_chars": 60000,
    "memory_recall_max_chars": 1500,
}

MODEL = "gpt-test"


def _sec(
    section_id: str,
    position: str,
    content: str,
    *,
    trust: str = "workspace_data",
    source_kind: str = "workspace_data",
    source_ref: str | None = None,
    included: bool = True,
    omission_reason: str | None = None,
):
    return build_section(
        section_id=section_id,
        position=position,
        source_kind=source_kind,
        source_ref=source_ref or section_id,
        trust=trust,
        content=content,
        included=included,
        omission_reason=omission_reason,
    )


def _base_sections():
    return [
        _sec(
            "policy.agent",
            "head",
            "You are Verbot.",
            trust="policy",
            source_kind="policy",
            source_ref="agent:system_prompt",
        ),
        _sec(
            "policy.workspace",
            "head",
            "Workspace rule: never touch .env.",
            trust="workspace_rule",
            source_kind="workspace_rule",
            source_ref="AGENTS.md",
        ),
        _sec(
            "memory.long_term",
            "body",
            "memory snippet A",
            trust="external",
            source_kind="memory",
            source_ref="memory:1",
        ),
        _sec(
            "task.current",
            "tail",
            "Implement R1-C1.",
            source_kind="task",
            source_ref="task:1001",
        ),
    ]


def _documented_recipe_hash(sections, model: str, config: dict[str, int]) -> str:
    """独立按 03 §3.3 文字复算，避免只验证实现自身一致性。"""
    payload = {
        "model": model,
        "sections": [
            {"id": s.section_id, "position": s.position, "sha256": s.sha256}
            for s in sections
        ],
        "total_chars": sum(s.chars for s in sections),
        "config": dict(config),
    }
    raw = "clc-recipe-v1\n" + json.dumps(
        payload, ensure_ascii=False, sort_keys=True, separators=(",", ":")
    )
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()


# 1) 空分区 ---------------------------------------------------------------


def test_empty_section_goes_to_omitted_with_empty_reason():
    empty = _sec("memory.long_term", "body", "   \n\t ", trust="external")
    assert empty.included is False
    assert empty.omission_reason == "empty"
    assert empty.sha256 == section_hash("   \n\t ")

    manifest = build_manifest([empty], MODEL, CONFIG)
    assert manifest.sections == []
    assert [s.section_id for s in manifest.omitted] == ["memory.long_term"]
    assert manifest.omitted[0].omission_reason == "empty"
    assert manifest.total_chars == 0
    assert manifest.total_est_tokens == 0


# 2) 顺序稳定 -------------------------------------------------------------


def test_same_input_produces_same_hashes_and_json():
    first = build_manifest(_base_sections(), MODEL, CONFIG)
    second = build_manifest(_base_sections(), MODEL, CONFIG)
    assert first.recipe_hash == second.recipe_hash
    assert first.static_prefix_hash == second.static_prefix_hash
    assert first.to_json() == second.to_json()


# 3) 内容变化 -------------------------------------------------------------


def test_content_change_changes_recipe_hash():
    baseline = build_manifest(_base_sections(), MODEL, CONFIG)
    changed = _base_sections()
    changed[2] = _sec(
        "memory.long_term",
        "body",
        "memory snippet B",
        trust="external",
        source_kind="memory",
        source_ref="memory:1",
    )
    manifest = build_manifest(changed, MODEL, CONFIG)
    assert manifest.recipe_hash != baseline.recipe_hash


# 4) 顺序变化 -------------------------------------------------------------


def test_order_change_changes_recipe_hash():
    sections = _base_sections()
    baseline = build_manifest(sections, MODEL, CONFIG)
    swapped = [sections[2], sections[0], sections[1], sections[3]]
    manifest = build_manifest(swapped, MODEL, CONFIG)
    assert manifest.recipe_hash != baseline.recipe_hash


# 5) 动态值隔离 -----------------------------------------------------------


def test_dynamic_values_do_not_affect_recipe_hash():
    sections = _base_sections()
    first = build_manifest(sections, MODEL, CONFIG)
    second = build_manifest(sections, MODEL, CONFIG)
    assert first.recipe_hash == second.recipe_hash

    payload = first.to_dict()
    assert set(payload) == {
        "version",
        "recipe_hash",
        "static_prefix_hash",
        "model",
        "sections",
        "omitted",
        "total_chars",
        "total_est_tokens",
        "warnings",
    }
    text = first.to_json()
    for volatile in ("run_id", "created_at", "latency", "timestamp"):
        assert volatile not in text


# 6) 静态前缀 -------------------------------------------------------------


def test_static_prefix_hash_stable_when_body_changes():
    baseline = build_manifest(_base_sections(), MODEL, CONFIG)
    changed = _base_sections()
    changed[2] = _sec(
        "memory.long_term",
        "body",
        "completely different memory content",
        trust="external",
        source_kind="memory",
        source_ref="memory:1",
    )
    manifest = build_manifest(changed, MODEL, CONFIG)
    assert manifest.static_prefix_hash == baseline.static_prefix_hash
    assert manifest.recipe_hash != baseline.recipe_hash


def test_static_prefix_is_only_head_sections():
    sections = _base_sections()
    manifest = build_manifest(sections, MODEL, CONFIG)
    head = [s for s in manifest.sections if s.position == "head"]
    assert manifest.static_prefix_hash == _documented_recipe_hash(head, MODEL, CONFIG)


# 7) 无正文 ---------------------------------------------------------------


def test_manifest_serialization_contains_no_section_body():
    marker_head = "HEAD_BODY_MARKER_71c1"
    marker_body = "BODY_BODY_MARKER_71c1"
    marker_tail = "TAIL_BODY_MARKER_71c1"
    marker_omitted = "OMITTED_BODY_MARKER_71c1"
    sections = [
        _sec("policy.agent", "head", f"You are Verbot. {marker_head}", trust="policy"),
        _sec("memory.long_term", "body", marker_body, trust="external"),
        _sec("task.current", "tail", marker_tail),
        _sec(
            "plan.confirmation",
            "body",
            marker_omitted,
            included=False,
            omission_reason="budget",
        ),
    ]
    manifest = build_manifest(sections, MODEL, CONFIG)
    text = manifest.to_json()
    for marker in (marker_head, marker_body, marker_tail, marker_omitted):
        assert marker not in text
    for section in manifest.sections + manifest.omitted:
        assert set(section.to_dict()) == {
            "section_id",
            "position",
            "source_kind",
            "source_ref",
            "trust",
            "sha256",
            "chars",
            "est_tokens",
            "included",
            "omission_reason",
        }


# 8) 预算聚合 -------------------------------------------------------------


def test_totals_match_section_sums():
    manifest = build_manifest(_base_sections(), MODEL, CONFIG)
    assert manifest.total_chars == sum(s.chars for s in manifest.sections)
    assert manifest.total_est_tokens == sum(s.est_tokens for s in manifest.sections)
    assert estimate_tokens("你好世界") == 2
    assert manifest.sections[0].est_tokens == estimate_tokens("You are Verbot.")
    assert all(section.est_tokens > 0 for section in manifest.sections)


# 9) config 参与 hash ------------------------------------------------------


def test_config_change_changes_recipe_hash():
    baseline = build_manifest(_base_sections(), MODEL, CONFIG)
    changed_config = dict(CONFIG)
    changed_config["memory_recall_max_chars"] = 1501
    manifest = build_manifest(_base_sections(), MODEL, changed_config)
    assert manifest.recipe_hash != baseline.recipe_hash


# 10) omitted 不参与 hash --------------------------------------------------


def test_omitted_section_does_not_affect_recipe_hash():
    baseline = build_manifest(_base_sections(), MODEL, CONFIG)
    with_omitted = build_manifest(
        [
            *_base_sections(),
            _sec(
                "context.ag2",
                "body",
                "omitted ag2 body",
                included=False,
                omission_reason="budget",
            ),
        ],
        MODEL,
        CONFIG,
    )
    assert with_omitted.recipe_hash == baseline.recipe_hash
    assert with_omitted.total_chars == baseline.total_chars
    assert [s.section_id for s in with_omitted.omitted] == ["context.ag2"]


# 11) 与 03 §3.3 公式一致 --------------------------------------------------


def test_recipe_hash_matches_documented_formula():
    manifest = build_manifest(_base_sections(), MODEL, CONFIG)
    assert manifest.recipe_hash == _documented_recipe_hash(
        manifest.sections, MODEL, CONFIG
    )
    assert manifest.static_prefix_hash == _documented_recipe_hash(
        [s for s in manifest.sections if s.position == "head"], MODEL, CONFIG
    )


def test_recipe_hash_golden_sample():
    """固定样例的 golden hash；与 03 §3.3 公式逐字节一致（防实现漂移）。"""
    manifest = build_manifest(_base_sections(), MODEL, CONFIG)
    assert manifest.recipe_hash == (
        "522e48ece5b91c9b4d63a7a814c262fa33dff68559b626b5d16280f1931d947f"
    )
    assert manifest.static_prefix_hash == (
        "e33c3bb3ad599a6c2bd77124d4de53528a92f9c09a2c56102119ee52dda5a482"
    )


# 12) 参数校验 -------------------------------------------------------------


def test_build_section_rejects_unknown_position_and_trust():
    with pytest.raises(ValueError):
        _sec("x", "middle", "content")
    with pytest.raises(ValueError):
        _sec("x", "head", "content", trust="unknown")
    with pytest.raises(ValueError):
        _sec("", "head", "content")


def test_build_manifest_rejects_duplicate_ids_and_empty_model():
    sections = [_sec("dup", "body", "a"), _sec("dup", "body", "b")]
    with pytest.raises(ValueError):
        build_manifest(sections, MODEL, CONFIG)
    with pytest.raises(ValueError):
        build_manifest(_base_sections(), "", CONFIG)


def test_build_manifest_defensive_empty_included_section():
    # 手工构造 included=True 但 chars=0 的分区：进入 omitted，不参与 hash。
    bogus = build_section(
        section_id="bogus",
        position="body",
        source_kind="memory",
        source_ref="memory:x",
        trust="external",
        content="x",
    )
    bogus = type(bogus)(
        section_id=bogus.section_id,
        position=bogus.position,
        source_kind=bogus.source_kind,
        source_ref=bogus.source_ref,
        trust=bogus.trust,
        sha256=bogus.sha256,
        chars=0,
        est_tokens=0,
        included=True,
        omission_reason=None,
    )
    manifest = build_manifest([bogus], MODEL, CONFIG)
    assert manifest.sections == []
    assert manifest.omitted[0].omission_reason == "empty"
    assert "moved to omitted" in manifest.warnings[0]


# 13) 32KB 上限 ------------------------------------------------------------


def test_manifest_over_limit_drops_detail_keeps_aggregates():
    sections = [
        _sec(
            f"memory.item_{index:04d}",
            "body",
            f"content-{index}",
            trust="external",
            source_kind="memory",
            source_ref=f"memory:{index}",
        )
        for index in range(800)
    ]
    full = build_manifest(sections, MODEL, CONFIG, max_bytes=10_000_000)
    assert len(full.sections) == 800
    assert full.size_bytes() > DEFAULT_MANIFEST_MAX_BYTES

    bounded = build_manifest(sections, MODEL, CONFIG)
    assert bounded.size_bytes() <= DEFAULT_MANIFEST_MAX_BYTES
    assert bounded.sections == []
    assert bounded.omitted == []
    assert bounded.recipe_hash == full.recipe_hash
    assert bounded.static_prefix_hash == full.static_prefix_hash
    assert bounded.total_chars == full.total_chars
    assert bounded.total_est_tokens == full.total_est_tokens
    note = bounded.warnings[-1]
    assert "exceeds limit 32768" in note
    assert "section_count=800" in note


def test_manifest_version_defaults_to_current_recipe_version():
    manifest = build_manifest(_base_sections(), MODEL, CONFIG)
    assert manifest.version == CONTEXT_RECIPE_VERSION
    assert CONTEXT_RECIPE_VERSION == 1
    assert DEFAULT_RECIPE_CONFIG["context_recipe_version"] == 1
