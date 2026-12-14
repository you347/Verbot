#!/usr/bin/env python3
"""R1-C 上下文配方 / Handoff E2E 门禁（骨架）。

覆盖目标（04 §6.3，待 R1-C 与 W1 合入后补齐）：

1. 同一输入构建两次，``recipe_hash`` / ``static_prefix_hash`` 相同；
2. 改一个 section，``recipe_hash`` 改变、静态前缀 hash 不变；
3. 生产/读取 handoff：幂等、越权 404、缺失可见；
4. 恢复后注入 tail，不自动执行 ``next_action``。

本卡只交付**可运行骨架**：

- 静态核对夹具、契约与并行模块是否存在；
- ``app.context.recipe`` / ``handoff`` 缺失时 SKIP 并写明原因，不伪造 PASS；
- 真实 LangGraph checkpoint 需要 W1 接线，本骨架不启动，逐项 SKIP；
- SKIP 不计 PASS，FAIL 退出非 0。

运行::

    py -3.14 scripts/gate_context_recipe_e2e.py --mode offline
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

NAME = "context_recipe_e2e"
FIXTURES = AI_DIR / "tests" / "fixtures" / "context_eval"
JAVA_API = REPO / "contracts" / "openapi" / "java-api.yaml"
RECIPE_MODULE = AI_DIR / "app" / "context" / "recipe.py"
HANDOFF_MODULE = AI_DIR / "app" / "context" / "handoff.py"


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
    def failures(self) -> list[str]:
        return [name for name, status, _ in self.items if status == "FAIL"]

    def summary(self, duration: float) -> int:
        passed = sum(1 for _, status, _ in self.items if status == "PASS")
        skipped = sum(1 for _, status, _ in self.items if status == "SKIP")
        print(
            f"GATE {NAME} PASS={passed} FAIL={self.failed} "
            f"SKIP={skipped} duration={duration:.2f}s",
            flush=True,
        )
        print("FAILURES: " + (",".join(self.failures) if self.failures else "-"), flush=True)
        return 0 if self.failed == 0 else 1


def parse_args(argv: Sequence[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="R1-C 上下文配方/Handoff E2E 门禁（骨架）")
    parser.add_argument("--mode", choices=("offline", "live", "auto"), default="auto")
    parser.add_argument("--fixtures", default=str(FIXTURES))
    return parser.parse_args(argv)


def _read(path: Path) -> str:
    try:
        return path.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return ""


def _load_jsonl(path: Path) -> list[dict[str, Any]]:
    rows: list[dict[str, Any]] = []
    for line in _read(path).splitlines():
        line = line.strip()
        if line:
            rows.append(json.loads(line))
    return rows


def offline_checks(checks: Checks, fixtures: Path) -> None:
    scenarios = {int(row.get("id", 0)): row for row in _load_jsonl(fixtures / "scenarios.jsonl")}
    checks.check("fixtures-scenarios-9-10-present",
                 9 in scenarios and 10 in scenarios,
                 "recipe 稳定 / 变化")
    checks.check("scenarios-9-10-declare-skip",
                 all(str(scenarios.get(i, {}).get("layer")) == "l2"
                     and scenarios.get(i, {}).get("skip_reason")
                     for i in (9, 10)),
                 "L2 场景必须写明 SKIP 原因，不得冒充 pure PASS")

    recipe_cases = _load_jsonl(fixtures / "recipe_cases.jsonl")
    checks.check("fixtures-recipe-cases",
                 {row.get("case") for row in recipe_cases} == {"stable", "section_changed", "static_prefix_changed"},
                 f"count={len(recipe_cases)}")

    handoff_cases = _load_jsonl(fixtures / "handoff_cases.jsonl")
    checks.check("fixtures-handoff-cases",
                 {row.get("case") for row in handoff_cases}
                 == {"complete", "missing", "oversize", "sensitive"},
                 f"count={len(handoff_cases)}")

    if "handoffs" in _read(JAVA_API):
        checks.check("contract-handoff-endpoints", True, "contracts/openapi/java-api.yaml")
    else:
        checks.skip("contract-handoff-endpoints",
                    "W0-B handoff 契约未合入本 worktree（仅 W0-A 冻结项）")

    if not RECIPE_MODULE.is_file():
        checks.skip("recipe-module-present",
                    "app/context/recipe.py 由 R1-C1 并行提供；本 worktree 缺失")
    else:
        try:
            from app.context import recipe as recipe_module  # noqa: PLC0415
        except Exception as exc:  # noqa: BLE001
            checks.check("recipe-module-import", False, f"{type(exc).__name__}: {exc}")
        else:
            checks.check("recipe-module-import", True, RECIPE_MODULE.name)
            checks.check("recipe-build-manifest-callable",
                         callable(getattr(recipe_module, "build_manifest", None)),
                         "build_manifest")
            checks.skip("recipe-hash-stability-behavior",
                        "签名/配置接入由 W1 负责；骨架不猜测 ContextSection 构造，避免伪 PASS")

    if not HANDOFF_MODULE.is_file():
        checks.skip("handoff-module-present",
                    "app/context/handoff.py 由 R1-C1 并行提供；本 worktree 缺失")
    else:
        try:
            from app.context import handoff as handoff_module  # noqa: PLC0415
        except Exception as exc:  # noqa: BLE001
            checks.check("handoff-module-import", False, f"{type(exc).__name__}: {exc}")
        else:
            checks.check("handoff-module-import", True, HANDOFF_MODULE.name)
            checks.skip("handoff-behavior-e2e",
                        "幂等/越权/缺失消费需要 Java 契约与真实 checkpoint；待 W0-B/W1")


def live_checks(checks: Checks) -> None:
    checks.skip("live-langgraph-checkpoint",
                "真实 LangGraph checkpoint 需要 W1 接线与持久化配置；本骨架不启动")
    for name in (
        "recipe-hash-stable-twice",
        "recipe-hash-changes-on-section",
        "static-prefix-stable",
        "handoff-idempotent",
        "handoff-cross-user-404",
        "handoff-missing-visible",
        "resume-injects-tail-no-auto-next-action",
    ):
        checks.skip(f"live-{name}", "W1 集成未完成；骨架阶段不伪造 PASS")


def main(argv: Sequence[str] | None = None) -> int:
    try:
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    except Exception:  # noqa: BLE001
        pass

    args = parse_args(argv)
    started = time.monotonic()
    checks = Checks()
    try:
        offline_checks(checks, Path(args.fixtures).expanduser().resolve())
        if args.mode in ("live", "auto"):
            live_checks(checks)
        else:
            checks.skip("live-langgraph-checkpoint", "--mode offline")
        return checks.summary(time.monotonic() - started)
    except Exception as exc:  # noqa: BLE001
        print(f"[ERROR] {type(exc).__name__}: {exc}", flush=True)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
