#!/usr/bin/env python3
"""CLC Context Lint 12 场景评测门禁（真实模块执行，L2 真实栈缺失才 SKIP）。

执行分层（04 §4/§6.4）：

- 场景 1～4：真实调用 ``orchestrator._fold_tool_result`` /
  ``_evict_stale_tool_messages`` / ``app.context.compression.compress_messages``；
- 场景 9～10：真实调用 ``app.context.recipe.build_manifest``；
- 场景 11：真实 ``handoff.prepare_contract`` + Lint ``CLC-008``；
- 场景 12：Lint ``CLC-011``；
- 场景 5～8：需要隔离 MySQL+Java resolver 的真实召回，本脚本不启动栈 → SKIP，
  由 ``gate_memory_consistency_e2e.py --mode live`` 覆盖（不得伪造 PASS）。

指标：
- ``memory_visibility_violations``：本脚本 SKIP（内存栈不在本进程）；live 门禁实测。
- ``ledger_pointer_loss``：场景 2/3/4 的真实坐标保留断言，必须 0。
- ``handoff_schema_valid``：真实 handoff 模块对 4 个夹具用例的校验结果，必须 4/4。

输出：``GATE context_lint_eval PASS=n FAIL=n SKIP=n duration=s`` + ``FAILURES: ...``；
SKIP 不计 PASS，任一 FAIL（含 P0 影子/阻断失败）退出非 0。

运行::

    py -3.14 scripts/gate_context_lint_eval.py
"""

from __future__ import annotations

import argparse
import json
import sys
import time
from pathlib import Path
from typing import Any, Sequence

SCRIPTS = Path(__file__).resolve().parent
REPO = SCRIPTS.parent
AI_DIR = REPO / "ai-python"
for _path in (SCRIPTS, AI_DIR):
    if str(_path) not in sys.path:
        sys.path.insert(0, str(_path))

from app.context import handoff as handoff_module  # noqa: E402
from app.context import recipe as recipe_module  # noqa: E402
from app.context.compression import (  # noqa: E402
    COMPRESSED_MARKER,
    CompressionConfig,
    compress_messages,
)
from app.context.handoff import (  # noqa: E402
    HandoffValidationError,
    prepare_contract,
)
from app.context.lint import (  # noqa: E402
    CODE_SEVERITY,
    DEFERRED_CODES,
    LintConfig,
    lint_context,
)
from app.core import orchestrator  # noqa: E402
from app.core.config import settings  # noqa: E402
from app.tools.base import ToolResult  # noqa: E402
from langchain_core.messages import ToolMessage  # noqa: E402

NAME = "context_lint_eval"
DEFAULT_FIXTURES = AI_DIR / "tests" / "fixtures" / "context_eval"
FIXTURE_FILES = (
    "scenarios.jsonl",
    "memory_cases.jsonl",
    "ledger_cases.jsonl",
    "recipe_cases.jsonl",
    "handoff_cases.jsonl",
)
CREATED_AT = "2026-12-02T12:00:00+08:00"


class Checks:
    def __init__(self) -> None:
        self.items: list[tuple[str, str, str]] = []

    def check(self, name: str, ok: bool, detail: str = "") -> bool:
        status = "PASS" if ok else "FAIL"
        self.items.append((name, status, detail))
        print(f"[{status}] {name} {detail}".rstrip(), flush=True)
        return bool(ok)

    def skip(self, name: str, reason: str) -> None:
        self.items.append((name, "SKIP", reason))
        print(f"[SKIP] {name} {reason}".rstrip(), flush=True)

    @property
    def failed(self) -> int:
        return sum(1 for _, status, _ in self.items if status == "FAIL")

    @property
    def skipped(self) -> int:
        return sum(1 for _, status, _ in self.items if status == "SKIP")

    @property
    def failures(self) -> list[str]:
        return [name for name, status, _ in self.items if status == "FAIL"]

    def summary(self, duration: float) -> int:
        passed = sum(1 for _, status, _ in self.items if status == "PASS")
        print(
            f"GATE {NAME} PASS={passed} FAIL={self.failed} "
            f"SKIP={self.skipped} duration={duration:.2f}s",
            flush=True,
        )
        print("FAILURES: " + (",".join(self.failures) if self.failures else "-"), flush=True)
        return 0 if self.failed == 0 else 1


def parse_args(argv: Sequence[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="CLC Context Lint 12 场景评测门禁")
    parser.add_argument("--fixtures", default=str(DEFAULT_FIXTURES))
    parser.add_argument("--json-out", help="可选：写入结果 JSON")
    return parser.parse_args(argv)


def load_jsonl(path: Path) -> list[dict[str, Any]]:
    rows: list[dict[str, Any]] = []
    for line in path.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if line:
            rows.append(json.loads(line))
    return rows


def _long_text(prefix: str, size: int = 20_000) -> str:
    return f"{prefix}-HEAD-" + ("A" * size)


def _fold(result_id: int | None, text: str) -> str:
    return orchestrator._fold_tool_result(
        ToolResult(tool="file_read", ok=True, data={"content": text}, message="ok"),
        full_text=text, ledger_id=result_id,
    )


def _evict(result_id: int) -> tuple[str, list[dict[str, Any]], list[str]]:
    message = ToolMessage(
        content=f"tool_result_events#{result_id} 前缀\n" + _long_text("EVICT"),
        tool_call_id=f"call-{result_id}", name="file_read",
    )
    old_limit = int(getattr(settings, "react_context_max_chars", 60_000))
    old_hydration = bool(getattr(settings, "context_ledger_hydration_enabled", True))
    try:
        setattr(settings, "react_context_max_chars", 1_000)
        setattr(settings, "context_ledger_hydration_enabled", True)
        sink: list[dict[str, Any]] = []
        evicted = orchestrator._evict_stale_tool_messages([message], sink)
    finally:
        setattr(settings, "react_context_max_chars", old_limit)
        setattr(settings, "context_ledger_hydration_enabled", old_hydration)
    return str(message.content), sink, evicted


def _compress(result_id: int) -> tuple[str, bool, bool]:
    messages = [ToolMessage(
        content=f"tool_result_events#{result_id} 历史\n" + _long_text("COMPRESS"),
        tool_call_id=f"call-c-{result_id}", name="file_read",
    )]
    config = CompressionConfig(
        enabled=True, trigger_chars=8_000, target_chars=4_000, keep_recent=0,
        hydration_enabled=True,
    )
    first = compress_messages(messages, config)
    stub = str(messages[0].content)
    second = compress_messages(messages, config)
    return stub, first.applied, second.applied


def _recipe_manifests() -> tuple[Any, Any, Any]:
    def section(section_id: str, position: str, source_kind: str, content: str) -> Any:
        return recipe_module.build_section(
            section_id=section_id, position=position, source_kind=source_kind,
            source_ref=section_id, trust="policy" if position == "head" else "workspace_data",
            content=content,
        )

    base = [
        section("policy.agent", "head", "policy", "你是测试助手。"),
        section("memory.long_term", "body", "memory", "用户偏好简洁回答。"),
        section("task.current", "tail", "task", "当前任务：汇总结果。"),
    ]
    changed = list(base)
    changed[1] = section("memory.long_term", "body", "memory", "用户偏好详细回答。")
    return (
        recipe_module.build_manifest(base, model="gate-model"),
        recipe_module.build_manifest(base, model="gate-model"),
        recipe_module.build_manifest(changed, model="gate-model"),
    )


def _handoff_contract(goal: str = "评测交接") -> Any:
    from app.context.handoff import HandoffContract, HandoffDebt, HandoffItem  # noqa: PLC0415

    return HandoffContract(
        task_id=11, run_id="run-lint", session_id="sess-lint", stage="waiting_input",
        goal=goal, acceptance=["验收"], hard_constraints=["只读"],
        done=[HandoffItem(key="s1", summary="已完成", evidence_ref="tool_result_events#1")],
        undone=[HandoffItem(key="u1", summary="未完成")],
        debt=HandoffDebt(ratio=0.2, open_omissions=1), next_action="等待确认",
        source_refs=["task_step:1"], created_at=CREATED_AT,
    )


def _handoff_metric(fixtures: Path) -> int:
    cases = {row.get("case"): row for row in load_jsonl(fixtures / "handoff_cases.jsonl")}
    valid = 0
    if cases.get("complete", {}).get("expect", {}).get("schema_valid"):
        try:
            prepare_contract(_handoff_contract())
        except HandoffValidationError:
            pass
        else:
            valid += 1
    if cases.get("missing", {}).get("expect", {}).get("schema_valid") is False:
        try:
            handoff_module.parse_contract({})
        except HandoffValidationError:
            valid += 1
    if cases.get("oversize", {}).get("expect", {}).get("schema_valid") is False:
        try:
            prepare_contract(_handoff_contract(goal="x" * 20_000))
        except HandoffValidationError:
            valid += 1
    if cases.get("sensitive", {}).get("expect", {}).get("schema_valid") is False:
        try:
            prepare_contract(_handoff_contract(goal="token=supersecretvalue123"))
        except HandoffValidationError:
            valid += 1
    return valid


def _run_scenario(row: dict[str, Any], checks: Checks) -> bool | None:
    """返回坐标是否保留（None 表示该场景不涉及坐标）；失败计入 checks。"""
    scenario_id = int(row.get("id", 0))
    name = row.get("name", f"scenario-{scenario_id}")
    lint_input = dict(row.get("lint") or {})
    expected = sorted(row.get("expect_findings") or [])

    report = lint_context(config=LintConfig(mode="shadow"), **lint_input)
    actual = sorted(report.codes)
    checks.check(f"scenario-{scenario_id}-{name}-lint",
                 actual == expected and report.blocked is False,
                 f"findings={actual} expect={expected}")

    if scenario_id in (5, 6, 7, 8):
        checks.skip(f"scenario-{scenario_id}-{name}-live",
                    "需要隔离 MySQL + Java resolver 的真实召回；"
                    "见 gate_memory_consistency_e2e.py --mode live")
        return None

    pointer_ok: bool | None = None
    if scenario_id == 1:
        text = "短工具结果" * 10
        folded = _fold(None, text)
        same = folded == text
        checks.check("scenario-1-short-not-folded", same,
                     f"chars={len(text)}")
        checks.check("scenario-1-not-ledgered",
                     orchestrator._should_ledger_tool_result(text) is False,
                     "短结果不入账")
        checks.check("scenario-1-no-ledger-ref",
                     not orchestrator._TOOL_LEDGER_REF_PATTERN.search(folded),
                     "无坐标")
        pointer_ok = True
    elif scenario_id == 2:
        folded = _fold(123, _long_text("FOLD"))
        has_ref = "tool_result_events#123" in folded and "tool_result_read" in folded
        checks.check("scenario-2-long-folded-with-ref", has_ref, "含坐标与读取指引")
        checks.check("scenario-2-should-ledger",
                     orchestrator._should_ledger_tool_result(_long_text("FOLD")) is True,
                     "长结果达到入账门槛")
        pointer_ok = has_ref
    elif scenario_id == 3:
        stub, sink, evicted = _evict(123)
        has_ref = ("tool_result_events#123" in stub and "tool_result_read" in stub
                   and any(item.get("ledger_ref") == 123 for item in sink))
        checks.check("scenario-3-evict-keeps-ref", has_ref and bool(evicted),
                     f"evicted={len(evicted)}")
        pointer_ok = has_ref
    elif scenario_id == 4:
        stub, applied, nested = _compress(123)
        has_ref = ("tool_result_events#123" in stub and "tool_result_read" in stub
                   and stub.startswith(COMPRESSED_MARKER))
        checks.check("scenario-4-compress-keeps-ref", applied and has_ref, "stub 含坐标")
        checks.check("scenario-4-no-nested-compress", nested is False, "二次压缩无操作")
        pointer_ok = applied and has_ref
    elif scenario_id in (9, 10):
        first, second, changed = _recipe_manifests()
        if scenario_id == 9:
            checks.check("scenario-9-recipe-hash-stable",
                         first.recipe_hash == second.recipe_hash
                         and first.static_prefix_hash == second.static_prefix_hash,
                         f"hash={first.recipe_hash[:12]}")
        else:
            checks.check("scenario-10-recipe-hash-changed",
                         first.recipe_hash != changed.recipe_hash
                         and first.static_prefix_hash == changed.static_prefix_hash,
                         "hash 变、static prefix 稳定")
        pointer_ok = None
    elif scenario_id == 11:
        prepared = prepare_contract(_handoff_contract())
        checks.check("scenario-11-handoff-complete-consumable",
                     prepared.task_id == 11, f"bytes={prepared.size_bytes()}")
        pointer_ok = None
    elif scenario_id == 12:
        checks.check("scenario-12-no-side-effect-retry",
                     "CLC-011" in report.codes and report.blocked is False,
                     "第 3 次重复仅告警，不自动重试")
        pointer_ok = None
    return pointer_ok


def main(argv: Sequence[str] | None = None) -> int:
    try:
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    except Exception:  # noqa: BLE001
        pass

    args = parse_args(argv)
    started = time.monotonic()
    checks = Checks()
    fixtures = Path(args.fixtures).expanduser().resolve()
    evidence: dict[str, Any] = {"fixtures": str(fixtures), "scenarios": [], "metrics": {}}

    missing = [name for name in FIXTURE_FILES if not (fixtures / name).is_file()]
    if missing:
        checks.check("fixtures-present", False, "missing=" + ",".join(missing))
        return checks.summary(time.monotonic() - started)
    checks.check("fixtures-present", True, f"dir={fixtures}")

    scenarios = load_jsonl(fixtures / "scenarios.jsonl")
    ids = [int(row.get("id", 0)) for row in scenarios]
    checks.check("scenarios-12-unique", len(scenarios) == 12 and ids == list(range(1, 13)),
                 f"count={len(scenarios)} ids={ids}")

    all_codes = frozenset(CODE_SEVERITY)
    false_blocks: list[int] = []
    pointer_loss = 0
    pointer_checked = 0

    for row in scenarios:
        scenario_id = int(row.get("id", 0))
        expected = row.get("expect_findings") or []
        pointer_ok = _run_scenario(row, checks)
        if pointer_ok is not None:
            pointer_checked += 1
            if not pointer_ok:
                pointer_loss += 1
        lint_input = dict(row.get("lint") or {})
        if not expected:
            blocked = lint_context(
                config=LintConfig(mode="block", block_codes=all_codes), **lint_input
            )
            if blocked.blocked:
                false_blocks.append(scenario_id)
        evidence["scenarios"].append({
            "id": scenario_id, "name": row.get("name"),
            "layer": row.get("layer"), "expected_findings": expected,
        })

    checks.check("metric-lint-false-block-zero", not false_blocks,
                 f"false_blocks={false_blocks}")
    checks.check("metric-ledger_pointer_loss-zero",
                 pointer_checked > 0 and pointer_loss == 0,
                 f"ledger_pointer_loss={pointer_loss} checked={pointer_checked}")

    handoff_valid = _handoff_metric(fixtures)
    checks.check("metric-handoff_schema_valid", handoff_valid == 4,
                 f"handoff_schema_valid={handoff_valid}/4")

    # P0 影子安全 + 白名单阻断。
    p0_input = {"memory_sync": {"dead_delete_count": 1, "deleted_memory_visible": True}}
    p0_shadow = lint_context(config=LintConfig(mode="shadow"), **p0_input)
    p0_block = lint_context(
        config=LintConfig(mode="block", block_codes=frozenset({"CLC-016"})), **p0_input
    )
    checks.check("p0-clc016-shadow-records-only",
                 "CLC-016" in p0_shadow.codes and p0_shadow.blocked is False,
                 f"findings={list(p0_shadow.codes)}")
    checks.check("p0-clc016-block-when-whitelisted", p0_block.blocked is True,
                 f"blocked={p0_block.blocked}")
    checks.check("deferred-codes-not-claimed",
                 DEFERRED_CODES.isdisjoint(set(CODE_SEVERITY)),
                 "deferred=" + ",".join(sorted(DEFERRED_CODES)))

    checks.skip("metric-memory_visibility_violations",
                "需要隔离 MySQL+Java resolver；由 gate_memory_consistency_e2e.py --mode live 实测为 0")
    checks.skip("scenario-5-8-live",
                "pending/rejected/deleted/expired 真实召回需要 L2 栈；见 gate_memory_consistency_e2e.py")

    evidence["metrics"] = {
        "memory_visibility_violations": "SKIP (live gate)",
        "ledger_pointer_loss": pointer_loss,
        "handoff_schema_valid": f"{handoff_valid}/4",
        "lint_false_block": len(false_blocks),
    }
    if args.json_out:
        out = Path(args.json_out).expanduser().resolve()
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_text(json.dumps(evidence, ensure_ascii=False, indent=2), encoding="utf-8")
        print(f"[INFO] json_out={out}", flush=True)

    return checks.summary(time.monotonic() - started)


if __name__ == "__main__":
    raise SystemExit(main())
