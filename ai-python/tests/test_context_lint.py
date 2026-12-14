"""CLC Context Lint 纯函数单测（只读、无网络、finding 不含正文、默认 shadow）。

覆盖 04 文档 §3 / §4：

- 首版 10 个诊断码的触发与不触发边界；
- ``off/shadow/warn/block`` 四模式；``block`` 只对白名单 P0/P1 生效，P2 永不阻断；
- finding 只含 code/severity/message/section_ids/details，且**不读取**分区 content；
- 畸形结构不抛异常（Lint 是旁路，不得阻断主链路）；
- 12 个场景夹具的 lint 期望与分层诚实性（L2 场景不得标成 pure）。

不 import ``ledger`` / ``recipe`` / ``handoff`` / ``memory``，全部输入用 dict 构造。
"""

from __future__ import annotations

import json
from dataclasses import asdict
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest

from app.context.lint import (
    CODE_SEVERITY,
    DEFERRED_CODES,
    IMPLEMENTED_CODES,
    ContextLintBlocked,
    LintConfig,
    LintFinding,
    LintReport,
    lint_context,
    raise_if_blocked,
)

FIXTURES = Path(__file__).resolve().parent / "fixtures" / "context_eval"

#: 正文哨兵：任何 finding 序列化后都不得出现。
BODY_SENTINEL = "绝密正文片段-Z9Q-不可外泄"


def _load(name: str) -> list[dict[str, Any]]:
    path = FIXTURES / name
    rows: list[dict[str, Any]] = []
    for line in path.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if line:
            rows.append(json.loads(line))
    return rows


SCENARIOS = _load("scenarios.jsonl")


class _SectionNoContent:
    """只暴露元数据的 section；一旦访问 ``content`` 立即失败。"""

    def __init__(self, **fields: Any) -> None:
        self.__dict__.update(fields)

    def __getattr__(self, name: str) -> Any:
        if name == "content":
            raise AssertionError("lint 不得读取分区正文")
        raise AttributeError(name)


def _codes(report: LintReport) -> list[str]:
    return list(report.codes)


# ---------------------------------------------------------------------------
# 模式
# ---------------------------------------------------------------------------


def test_off_mode_returns_empty_without_evaluation() -> None:
    report = lint_context(
        is_resume=True,
        handoff=None,
        tool_calls=[{"tool": "file_read", "args_hash": "x"}] * 3,
        config=LintConfig(mode="off"),
    )
    assert report.mode == "off"
    assert report.findings == ()
    assert report.blocked is False


def test_default_shadow_reports_but_never_blocks() -> None:
    report = lint_context(is_resume=True, handoff=None)
    assert report.mode == "shadow"
    assert _codes(report) == ["CLC-008"]
    assert report.blocked is False


def test_warn_mode_exposes_short_codes_only_in_warn() -> None:
    warn = lint_context(is_resume=True, handoff=None, config=LintConfig(mode="warn"))
    shadow = lint_context(is_resume=True, handoff=None, config=LintConfig(mode="shadow"))
    assert warn.warning_codes == ("CLC-008",)
    assert shadow.warning_codes == ()


def test_block_mode_blocks_listed_p0() -> None:
    report = lint_context(
        memory_sync={"dead_delete_count": 1, "deleted_memory_visible": True},
        config=LintConfig(mode="block", block_codes=frozenset({"CLC-016"})),
    )
    assert _codes(report) == ["CLC-016"]
    assert report.blocked is True
    with pytest.raises(ContextLintBlocked) as excinfo:
        raise_if_blocked(report)
    assert excinfo.value.report is report
    assert BODY_SENTINEL not in str(excinfo.value)


def test_block_mode_ignores_p2_even_when_listed() -> None:
    report = lint_context(
        tool_calls=[{"tool": "file_read", "args_hash": "x"}] * 3,
        config=LintConfig(mode="block", block_codes=frozenset({"CLC-011"})),
    )
    assert _codes(report) == ["CLC-011"]
    assert report.blocked is False
    raise_if_blocked(report)


def test_block_mode_ignores_codes_not_in_whitelist() -> None:
    report = lint_context(
        is_resume=True,
        handoff=None,
        config=LintConfig(mode="block", block_codes=frozenset({"CLC-016"})),
    )
    assert _codes(report) == ["CLC-008"]
    assert report.blocked is False


# ---------------------------------------------------------------------------
# 各诊断码边界
# ---------------------------------------------------------------------------


def test_clc_002_requires_two_consecutive_steps() -> None:
    cfg = LintConfig(warn_ratio=0.6)
    one = lint_context(debt_history=[0.7], config=cfg)
    assert "CLC-002" not in _codes(one)

    two = lint_context(debt_history=[0.7, 0.65], config=cfg)
    assert _codes(two) == ["CLC-002"]
    assert two.findings[0].severity == "P1"
    assert two.findings[0].details["consecutive_steps"] == 2

    reset = lint_context(debt_history=[0.7, 0.2, 0.7], config=cfg)
    assert "CLC-002" not in _codes(reset)

    explicit = lint_context(debt={"d": 0.9, "consecutive_over_ratio": 3}, config=cfg)
    assert _codes(explicit) == ["CLC-002"]


def test_clc_003_dead_and_stale_pending() -> None:
    assert "CLC-003" not in _codes(lint_context(memory_sync={"pending": 3, "oldest_pending_age_seconds": 60}))
    dead = lint_context(memory_sync={"dead": 1})
    assert _codes(dead) == ["CLC-003"]
    assert dead.findings[0].severity == "P2"
    stale = lint_context(memory_sync={"pending": 1, "inflight": 2, "oldest_pending_age_seconds": 601})
    assert _codes(stale) == ["CLC-003"]


def test_clc_005_over_budget_and_handled_by_eviction() -> None:
    over = lint_context(
        manifest={"total_chars": 70_000, "sections": []},
        config=LintConfig(react_context_max_chars=60_000),
    )
    assert _codes(over) == ["CLC-005"]
    assert over.findings[0].details["over_by"] == 10_000

    handled = lint_context(
        manifest={
            "total_chars": 70_000,
            "sections": [],
            "omitted": [{"section_id": "history.tool", "omission_reason": "evicted"}],
        },
        config=LintConfig(react_context_max_chars=60_000),
    )
    assert "CLC-005" not in _codes(handled)

    within = lint_context(
        manifest={"total_chars": 10, "sections": []},
        config=LintConfig(react_context_max_chars=60_000),
    )
    assert "CLC-005" not in _codes(within)


def test_clc_006_long_tool_without_ledger_ref() -> None:
    base = {
        "total_chars": 10_000,
        "sections": [
            {
                "section_id": "history.tool",
                "position": "tail",
                "source_kind": "tool",
                "chars": 9_000,
                "included": True,
            }
        ],
    }
    missing = lint_context(manifest=base, config=LintConfig(tool_context_max_chars=4_000))
    assert _codes(missing) == ["CLC-006"]
    assert missing.findings[0].details["largest_chars"] == 9_000
    assert missing.findings[0].section_ids == ("history.tool",)

    with_ref = lint_context(
        manifest={
            "total_chars": 10_000,
            "sections": [
                {
                    "section_id": "history.tool",
                    "position": "tail",
                    "source_kind": "tool",
                    "source_ref": "tool_result_events#123",
                    "chars": 9_000,
                    "included": True,
                }
            ],
        },
        config=LintConfig(tool_context_max_chars=4_000),
    )
    assert "CLC-006" not in _codes(with_ref)

    short = lint_context(
        manifest={
            "total_chars": 100,
            "sections": [
                {"section_id": "history.tool", "source_kind": "tool", "chars": 100}
            ],
        },
        config=LintConfig(tool_context_max_chars=4_000),
    )
    assert "CLC-006" not in _codes(short)


def test_clc_008_only_on_resume() -> None:
    assert "CLC-008" not in _codes(lint_context(handoff=None, is_resume=False))
    assert _codes(lint_context(handoff=None, is_resume=True)) == ["CLC-008"]
    assert _codes(lint_context(handoff={}, is_resume=True)) == ["CLC-008"]
    assert "CLC-008" not in _codes(
        lint_context(handoff={"contract_version": 1}, is_resume=True)
    )


def test_clc_009_dynamic_head_sections() -> None:
    report = lint_context(
        manifest={
            "total_chars": 100,
            "sections": [
                {"section_id": "policy.agent", "position": "head", "source_kind": "policy"},
                {"section_id": "memory.long_term", "position": "head", "source_kind": "memory"},
                {"section_id": "history.tool", "position": "head", "source_kind": "tool"},
                {"section_id": "task.current", "position": "tail", "source_kind": "task"},
            ],
        }
    )
    assert _codes(report) == ["CLC-009"]
    assert report.findings[0].details["count"] == 2
    assert report.findings[0].details["kinds"] == "memory,tool"


def test_clc_010_omission_without_ledger_ref() -> None:
    report = lint_context(
        debt={
            "open_omissions": [
                {"omission_id": "fold:a", "ledger_ref": None, "omitted_chars": 500},
                {"omission_id": "fold:b", "ledger_ref": 0, "omitted_chars": 300},
                {"omission_id": "fold:c", "ledger_ref": 7, "omitted_chars": 900},
            ]
        }
    )
    assert _codes(report) == ["CLC-010"]
    assert report.findings[0].details["count"] == 2
    assert report.findings[0].details["omitted_chars"] == 800

    with_refs = lint_context(
        debt={"open_omissions": [{"ledger_ref": 1, "omitted_chars": 500}]}
    )
    assert "CLC-010" not in _codes(with_refs)


def test_clc_011_third_repeat_only() -> None:
    twice = [{"tool": "file_read", "args_hash": "h"}] * 2
    assert "CLC-011" not in _codes(lint_context(tool_calls=twice))
    third = lint_context(tool_calls=[{"tool": "file_read", "args_hash": "h"}] * 3)
    assert _codes(third) == ["CLC-011"]
    assert third.findings[0].details["max_repeats"] == 3

    distinct = lint_context(
        tool_calls=[
            {"tool": "file_read", "args_hash": "a"},
            {"tool": "file_read", "args_hash": "b"},
            {"tool": "file_write", "args_hash": "a"},
        ]
    )
    assert "CLC-011" not in _codes(distinct)


def test_clc_013_requires_marker_and_recompression() -> None:
    assert "CLC-013" not in _codes(
        lint_context(compression={"marker_present": True, "recompressed": False})
    )
    assert "CLC-013" not in _codes(
        lint_context(compression={"marker_present": False, "recompressed": True})
    )
    report = lint_context(compression={"marker_present": True, "recompressed": True})
    assert _codes(report) == ["CLC-013"]
    assert report.findings[0].severity == "P2"


def test_clc_016_dead_delete_and_still_recalled() -> None:
    assert "CLC-016" not in _codes(lint_context(memory_sync={"dead_delete_count": 1}))
    assert "CLC-016" not in _codes(
        lint_context(memory_sync={"deleted_memory_visible": True})
    )
    report = lint_context(
        memory_sync={"dead_delete_count": 2, "deleted_memory_visible": True}
    )
    assert _codes(report) == ["CLC-016"]
    assert report.findings[0].severity == "P0"
    assert report.findings[0].details["dead_deletes"] == 2

    from_items = lint_context(
        memory_sync={
            "items": [
                {"action": "delete", "status": "dead"},
                {"action": "upsert", "status": "done"},
            ],
            "deleted_still_recalled": True,
        }
    )
    assert _codes(from_items) == ["CLC-016"]


# ---------------------------------------------------------------------------
# 只读与无正文
# ---------------------------------------------------------------------------


def test_lint_never_reads_section_content() -> None:
    section = _SectionNoContent(
        section_id="history.tool",
        position="head",
        source_kind="tool",
        chars=9_000,
        included=True,
        ledger_ref=None,
    )
    report = lint_context(
        manifest={"total_chars": 70_000, "sections": [section]},
        config=LintConfig(react_context_max_chars=60_000, tool_context_max_chars=4_000),
    )
    assert set(_codes(report)) == {"CLC-005", "CLC-006", "CLC-009"}


def test_findings_never_contain_body_text() -> None:
    report = lint_context(
        manifest={
            "total_chars": 70_000,
            "sections": [
                {
                    "section_id": "history.tool",
                    "position": "head",
                    "source_kind": "tool",
                    "chars": 9_000,
                    "included": True,
                    "ledger_ref": None,
                    "content": BODY_SENTINEL,
                }
            ],
        },
        debt={
            "d": 0.9,
            "consecutive_over_ratio": 3,
            "open_omissions": [
                {
                    "omission_id": "fold:a",
                    "ledger_ref": None,
                    "omitted_chars": 500,
                    "text": BODY_SENTINEL,
                }
            ],
        },
        handoff=None,
        is_resume=True,
        compression={"marker_present": True, "recompressed": True},
        memory_sync={"dead_delete_count": 1, "deleted_memory_visible": True},
        tool_calls=[{"tool": "file_read", "args_hash": BODY_SENTINEL}] * 3,
        config=LintConfig(mode="warn"),
    )
    assert _codes(report) == ["CLC-016", "CLC-002", "CLC-005", "CLC-006", "CLC-008", "CLC-010", "CLC-009", "CLC-011", "CLC-013"]
    payload = json.dumps([asdict(finding) for finding in report.findings], ensure_ascii=False)
    assert BODY_SENTINEL not in payload
    for finding in report.findings:
        assert isinstance(finding, LintFinding)
        assert finding.message and len(finding.message) <= 160
        assert isinstance(finding.section_ids, tuple)
        for value in finding.details.values():
            assert isinstance(value, (int, str))


def test_malformed_inputs_do_not_raise() -> None:
    report = lint_context(
        manifest={"total_chars": "bad", "sections": [None, "x", 42], "omitted": "bad"},
        debt={"open_omissions": [None, "y", {"omitted_chars": "bad"}]},
        debt_history=["bad", None],
        handoff="bad",
        is_resume=True,
        memory_sync="bad",
        tool_calls=[None, "z", {"tool": None, "args_hash": None}],
        compression="bad",
        config=LintConfig(),
    )
    assert isinstance(report, LintReport)
    assert report.mode == "shadow"


def test_deterministic_ordering_and_severity() -> None:
    kwargs = {
        "manifest": {
            "total_chars": 70_000,
            "sections": [
                {"section_id": "history.tool", "position": "head", "source_kind": "tool", "chars": 9_000}
            ],
        },
        "is_resume": True,
        "handoff": None,
        "memory_sync": {"dead": 1, "dead_delete_count": 1, "deleted_memory_visible": True},
        "tool_calls": [{"tool": "file_read", "args_hash": "x"}] * 3,
        "config": LintConfig(react_context_max_chars=60_000, tool_context_max_chars=4_000),
    }
    first = lint_context(**kwargs)
    second = lint_context(**kwargs)
    assert first == second
    severities = [finding.severity for finding in first.findings]
    assert severities == sorted(severities, key={"P0": 0, "P1": 1, "P2": 2}.get)
    assert first.findings[0].code == "CLC-016"


# ---------------------------------------------------------------------------
# 配置
# ---------------------------------------------------------------------------


def test_config_from_settings_duck_typed_and_clamped() -> None:
    settings = SimpleNamespace(
        context_lint_mode="BLOCK",
        context_lint_block_codes="CLC-005, clc-016,CLC-999",
        context_lint_warn_ratio=0.7,
        react_context_max_chars=1_000,
        tool_context_max_chars=100,
        context_lint_memory_sync_stale_seconds=30,
        context_lint_repeated_tool_call_threshold=4,
        context_lint_debt_warn_consecutive_steps=3,
    )
    cfg = LintConfig.from_settings(settings)
    assert cfg.mode == "block"
    assert cfg.block_codes == frozenset({"CLC-005", "CLC-016"})
    assert cfg.warn_ratio == pytest.approx(0.7)
    assert cfg.react_context_max_chars == 1_000
    assert cfg.tool_context_max_chars == 100
    assert cfg.memory_sync_stale_seconds == 30
    assert cfg.repeated_tool_call_threshold == 4
    assert cfg.debt_warn_consecutive_steps == 3

    fallback = LintConfig.from_settings(SimpleNamespace(context_lint_mode="bogus", context_lint_warn_ratio=5))
    assert fallback.mode == "shadow"
    assert fallback.warn_ratio == pytest.approx(0.6)
    assert LintConfig.from_settings(None) == LintConfig()


def test_deferred_codes_are_not_implemented() -> None:
    assert DEFERRED_CODES == frozenset(
        {"CLC-001", "CLC-004", "CLC-007", "CLC-012", "CLC-014", "CLC-015"}
    )
    assert DEFERRED_CODES.isdisjoint(IMPLEMENTED_CODES)
    assert IMPLEMENTED_CODES == frozenset(CODE_SEVERITY)
    assert CODE_SEVERITY["CLC-016"] == "P0"


# ---------------------------------------------------------------------------
# 12 场景夹具
# ---------------------------------------------------------------------------


def test_scenarios_fixture_has_twelve_unique_rows() -> None:
    assert len(SCENARIOS) == 12
    ids = [row["id"] for row in SCENARIOS]
    assert ids == list(range(1, 13))
    names = {row["name"] for row in SCENARIOS}
    assert len(names) == 12


@pytest.mark.parametrize("scenario", SCENARIOS, ids=[f"{row['id']}-{row['name']}" for row in SCENARIOS])
def test_scenario_lint_expectations(scenario: dict[str, Any]) -> None:
    report = lint_context(config=LintConfig(mode="shadow"), **scenario["lint"])
    assert sorted(report.codes) == sorted(scenario["expect_findings"])
    assert report.blocked is False


def test_scenario_layers_are_honest() -> None:
    for row in SCENARIOS:
        assert row["layer"] in {"pure", "mixed", "l2"}
        assert isinstance(row["requires"], list)
        if row["layer"] != "pure":
            assert row["requires"], f"场景 {row['id']} 非 pure 却未声明依赖"
        if row["layer"] == "l2":
            assert row.get("skip_reason"), f"场景 {row['id']} 必须写明 SKIP 原因"


def test_l2_scenarios_are_not_claimed_as_pure() -> None:
    l2_ids = {row["id"] for row in SCENARIOS if row["layer"] == "l2"}
    assert l2_ids == {5, 6, 7, 8, 9, 10}
    for row in SCENARIOS:
        if row["id"] in l2_ids:
            assert row["layer"] != "pure"


def test_all_scenario_fixture_files_parse() -> None:
    for name in (
        "scenarios.jsonl",
        "memory_cases.jsonl",
        "ledger_cases.jsonl",
        "recipe_cases.jsonl",
        "handoff_cases.jsonl",
    ):
        rows = _load(name)
        assert rows, f"{name} 为空"
        assert all(isinstance(row, dict) for row in rows)


def test_memory_cases_cover_required_states() -> None:
    cases = {row["case"] for row in _load("memory_cases.jsonl")}
    assert {"pending", "rejected", "deleted", "expired", "resolve_error"} <= cases


def test_ledger_cases_cover_fold_evict_compress_hydrate() -> None:
    cases = {row["case"] for row in _load("ledger_cases.jsonl")}
    assert {"long_tool_result_fold", "evict_stub", "history_compress", "hydrate_slice"} <= cases


def test_handoff_cases_cover_complete_missing_oversize_sensitive() -> None:
    cases = {row["case"] for row in _load("handoff_cases.jsonl")}
    assert cases == {"complete", "missing", "oversize", "sensitive"}
    missing = next(row for row in _load("handoff_cases.jsonl") if row["case"] == "missing")
    assert missing["expect"]["lint_code"] == "CLC-008"
