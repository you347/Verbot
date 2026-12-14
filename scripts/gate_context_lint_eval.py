#!/usr/bin/env python3
"""CLC Context Lint 离线评测门禁（12 场景 + 指标矩阵）。

本脚本是 **L1 纯函数** 门禁：只消费 ``ai-python/tests/fixtures/context_eval/``
的合成夹具，运行 ``app.context.lint``，不启动 MySQL/Java/Chroma/LLM。

输出约定（04 §6）：

    GATE context_lint_eval PASS=<n> FAIL=<n> SKIP=<n> duration=<s>
    FAILURES: ...

- SKIP 不计入 PASS；任一 FAIL → 退出码非 0；
- 依赖真实隔离栈的场景（5～8）与依赖并行模块（ledger/recipe/handoff）的场景
  明确 SKIP 并打印原因，绝不伪造 PASS；
- ``ledger_pointer_loss`` 只在本脚本按 **lint 元数据**（CLC-010）计算，
  真实水合一致性属于 L2，单独 SKIP。

运行::

    py -3.14 scripts/gate_context_lint_eval.py
    py -3.14 scripts/gate_context_lint_eval.py --fixtures ai-python/tests/fixtures/context_eval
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

from app.context.lint import (  # noqa: E402
    CODE_SEVERITY,
    DEFERRED_CODES,
    LintConfig,
    lint_context,
)

NAME = "context_lint_eval"
DEFAULT_FIXTURES = AI_DIR / "tests" / "fixtures" / "context_eval"
FIXTURE_FILES = (
    "scenarios.jsonl",
    "memory_cases.jsonl",
    "ledger_cases.jsonl",
    "recipe_cases.jsonl",
    "handoff_cases.jsonl",
)

HANDOFF_MAX_BYTES = 16_384


class Checks:
    """PASS/FAIL/SKIP 三态计数；SKIP 不计入 PASS。"""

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
    def passed(self) -> int:
        return sum(1 for _, status, _ in self.items if status == "PASS")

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
        print(
            f"GATE {NAME} PASS={self.passed} FAIL={self.failed} "
            f"SKIP={self.skipped} duration={duration:.2f}s",
            flush=True,
        )
        print("FAILURES: " + (",".join(self.failures) if self.failures else "-"), flush=True)
        return 0 if self.failed == 0 else 1


def parse_args(argv: Sequence[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="CLC Context Lint 离线评测门禁（纯函数）")
    parser.add_argument("--fixtures", default=str(DEFAULT_FIXTURES),
                        help="context_eval 夹具目录")
    parser.add_argument("--json-out", help="可选：把结果写入 JSON 文件")
    return parser.parse_args(argv)


def load_jsonl(path: Path) -> list[dict[str, Any]]:
    rows: list[dict[str, Any]] = []
    for line in path.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if line:
            rows.append(json.loads(line))
    return rows


def validate_handoff_case(row: dict[str, Any]) -> bool:
    """按 03 §4.1 的边界判定夹具是否 schema-valid（不是产品 handoff 实现验证）。"""
    case = row.get("case")
    if case == "missing":
        return False
    if case == "oversize":
        return int(row.get("serialized_bytes", 0)) <= HANDOFF_MAX_BYTES
    if case == "sensitive":
        return not (bool(row.get("sensitive_hit")) or bool(row.get("sensitive_kind")))
    if case != "complete":
        return False
    required = ("contract_version", "stage", "goal_chars", "acceptance_count",
                "hard_constraints_count", "done_items", "undone_items",
                "refuted_count", "serialized_bytes")
    if any(key not in row for key in required):
        return False
    return (
        int(row["contract_version"]) == 1
        and int(row["goal_chars"]) <= 1000
        and int(row["acceptance_count"]) <= 10
        and int(row["hard_constraints_count"]) <= 10
        and int(row["done_items"]) <= 20
        and int(row["undone_items"]) <= 20
        and int(row["refuted_count"]) <= 10
        and int(row["serialized_bytes"]) <= HANDOFF_MAX_BYTES
        and not bool(row.get("sensitive_hit"))
    )


def handoff_case_boundaries_ok(row: dict[str, Any]) -> bool:
    """确认夹具本身确实覆盖了该 case 的边界（避免声明 oversize 却未超限）。"""
    case = row.get("case")
    if case == "missing":
        return row.get("handoff") is None
    if case == "oversize":
        return int(row.get("serialized_bytes", 0)) > HANDOFF_MAX_BYTES
    if case == "sensitive":
        return bool(row.get("sensitive_hit")) or bool(row.get("sensitive_kind"))
    if case == "complete":
        return int(row.get("serialized_bytes", 0)) <= HANDOFF_MAX_BYTES
    return False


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
    pointer_loss: list[int] = []

    for row in scenarios:
        scenario_id = int(row.get("id", 0))
        name = row.get("name", f"scenario-{scenario_id}")
        lint_input = dict(row.get("lint") or {})
        expected = sorted(row.get("expect_findings") or [])

        shadow = lint_context(config=LintConfig(mode="shadow"), **lint_input)
        actual = sorted(shadow.codes)
        ok = actual == expected and shadow.blocked is False
        checks.check(f"scenario-{scenario_id}-{name}", ok,
                     f"findings={actual} expect={expected}")

        # 误阻断度量：block 白名单含全部已实现码；无 finding 的场景不得被 block。
        blocked = lint_context(
            config=LintConfig(mode="block", block_codes=all_codes), **lint_input
        )
        if not expected and blocked.blocked:
            false_blocks.append(scenario_id)

        # 坐标丢失（lint 元数据）：场景声明保留 ledger_ref 时不得出 CLC-010。
        if "ledger_ref" in json.dumps(row.get("expect") or {}) and "CLC-010" in actual:
            pointer_loss.append(scenario_id)

        evidence["scenarios"].append(
            {"id": scenario_id, "name": name, "findings": actual,
             "expected": expected, "layer": row.get("layer")}
        )

        if row.get("layer") == "l2":
            checks.skip(f"scenario-{scenario_id}-live", str(row.get("skip_reason") or "需要 L2 真实隔离栈"))
        elif row.get("behavior_skip_reason"):
            checks.skip(f"scenario-{scenario_id}-behavior", str(row["behavior_skip_reason"]))

    checks.check("metric-lint-false-block-zero", not false_blocks,
                 f"false_blocks={false_blocks}")
    checks.check("metric-ledger-pointer-loss-lint-zero", not pointer_loss,
                 f"pointer_loss={pointer_loss} (元数据口径 CLC-010)")

    # handoff 夹具契约（明确是 fixture-spec，不是产品实现验证）。
    handoff_rows = load_jsonl(fixtures / "handoff_cases.jsonl")
    handoff_ok = sum(1 for row in handoff_rows
                     if validate_handoff_case(row) == bool((row.get("expect") or {}).get("schema_valid")))
    checks.check("metric-handoff-schema-valid-fixture-spec",
                 handoff_ok == len(handoff_rows) and len(handoff_rows) == 4,
                 f"{handoff_ok}/{len(handoff_rows)} (fixture-spec)")
    boundaries_ok = all(handoff_case_boundaries_ok(row) for row in handoff_rows)
    checks.check("fixture-handoff-boundaries", boundaries_ok,
                 "complete<=16KB / oversize>16KB / sensitive hit / missing null")

    # P0 影子安全：CLC-016 在 shadow 下必须只记录，在 block 白名单下才阻断。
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

    # 首版明确不实现的码：夹具/实现均不得出现。
    checks.check("deferred-codes-not-claimed",
                 DEFERRED_CODES.isdisjoint(set(CODE_SEVERITY)),
                 "deferred=" + ",".join(sorted(DEFERRED_CODES)))

    # 真实栈指标：不可执行的必须 SKIP，不能写成 PASS。
    checks.skip("metric-memory-visibility-violations",
                "需要隔离 MySQL+Java resolver+真实 search_global_memories（L2）；见 gate_memory_consistency_e2e.py")
    checks.skip("metric-hydration-content-mismatch",
                "需要真实账本读取与 Java GET（L2）；见 gate_context_ledger_e2e.py")
    checks.skip("metric-recipe-hash-stability",
                "app.context.recipe 由 R1-C1 并行提供；本 worktree 缺失")
    checks.skip("metric-hard-budget-overrun",
                "需要 orchestrator 预算守卫实测（W1 接线）；lint 只能看 manifest 结构")
    checks.skip("metric-handoff-sensitive-leak",
                "需要产品 handoff 敏感扫描实现；夹具只声明期望")

    evidence["metrics"] = {
        "lint_false_block": len(false_blocks),
        "ledger_pointer_loss_lint_metadata": len(pointer_loss),
        "handoff_schema_valid_fixture_spec": f"{handoff_ok}/{len(handoff_rows)}",
        "memory_visibility_violations": "SKIP",
        "hydration_content_mismatch": "SKIP",
        "recipe_hash_stability": "SKIP",
        "hard_budget_overrun": "SKIP",
        "handoff_sensitive_leak": "SKIP",
    }
    if args.json_out:
        out = Path(args.json_out).expanduser().resolve()
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_text(json.dumps(evidence, ensure_ascii=False, indent=2), encoding="utf-8")
        print(f"[INFO] json_out={out}", flush=True)

    return checks.summary(time.monotonic() - started)


if __name__ == "__main__":
    raise SystemExit(main())
