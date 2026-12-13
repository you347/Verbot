"""阶段 2：ripgrep 只读 PoC（同 schema、黄金差分、性能对照）。

用法（容器内，需先安装 ripgrep）：
    python ../scripts/bench_rg_poc.py --files 5000 --runs 5

对照口径：
- Python 侧走真实 ``app.tools.code_tools.grep``（literal、大小写敏感、max_results=200）。
- rg 侧走 ``rg --json -F``，显式 ``--no-ignore --hidden``（复刻 os.walk 语义的近似）。
- 黄金差分：比较 ``(relative_path, line, column, match_text)`` 集合与截断行为；
  顺序差异单独报告（rg 遍历顺序与 Python 的目录/文件排序不同，不能直接当失败）。
- 本脚本不改生产路径，只用于决定是否值得把 rg 接进 ``grep``。
"""

from __future__ import annotations

import argparse
import asyncio
import json
import shutil
import statistics
import subprocess
import sys
import tempfile
import time
from pathlib import Path
from typing import Any, Sequence

sys.path.insert(0, str(Path(__file__).resolve().parent))
from bench_hotpaths import NEEDLE, _build_workspace, _percentile  # noqa: E402

AI_DIR = Path(__file__).resolve().parents[1] / "ai-python"
if str(AI_DIR) not in sys.path:
    sys.path.insert(0, str(AI_DIR))

MAX_RESULTS = 200


def _rg_available() -> str | None:
    found = shutil.which("rg")
    return found


def _rg_matches(root: Path, runs: int) -> tuple[list[dict[str, Any]], list[float]]:
    times: list[float] = []
    matches: list[dict[str, Any]] = []
    for _ in range(runs):
        started = time.perf_counter()
        result = subprocess.run(
            [
                "rg",
                "--json",
                "--no-ignore",
                "--hidden",
                "--no-messages",
                "--max-filesize",
                "1048576",
                "--glob",
                "!**/.git/**",
                "-F",
                NEEDLE,
                str(root),
            ],
            capture_output=True,
            text=True,
            timeout=120,
        )
        times.append((time.perf_counter() - started) * 1000.0)
        if result.returncode not in (0, 1):
            raise RuntimeError(f"rg 失败（exit={result.returncode}）：{result.stderr[:300]}")
        matches = _parse_rg_json(result.stdout, root)
    return matches, times


def _parse_rg_json(output: str, root: Path) -> list[dict[str, Any]]:
    matches: list[dict[str, Any]] = []
    for raw in output.splitlines():
        try:
            event = json.loads(raw)
        except json.JSONDecodeError:
            continue
        if event.get("type") != "match":
            continue
        data = event.get("data") or {}
        path_text = (data.get("path") or {}).get("text") or ""
        line_number = int(data.get("line_number") or 0)
        line_text = (data.get("lines") or {}).get("text") or ""
        submatches = data.get("submatches") or []
        if not path_text or not submatches:
            continue
        try:
            relative = Path(path_text).resolve().relative_to(root.resolve()).as_posix()
        except ValueError:
            relative = Path(path_text).name
        for submatch in submatches:
            start = int(submatch.get("start") or 0)
            end = int(submatch.get("end") or 0)
            matches.append(
                {
                    "relative_path": relative,
                    "line": line_number,
                    "column": start + 1,
                    "match": line_text[start:end][:200],
                }
            )
    return matches


async def _python_matches(root: Path, runs: int) -> tuple[list[dict[str, Any]], list[float]]:
    from app.tools.code_tools import grep

    times: list[float] = []
    matches: list[dict[str, Any]] = []
    for _ in range(runs):
        started = time.perf_counter()
        result = await grep(
            str(root),
            NEEDLE,
            regex=False,
            max_results=MAX_RESULTS,
            workspace_path=str(root),
        )
        times.append((time.perf_counter() - started) * 1000.0)
        data = result.data or {}
        matches = [
            {
                "relative_path": item.get("relative_path"),
                "line": item.get("line"),
                "column": item.get("column"),
                "match": item.get("match"),
            }
            for item in (data.get("matches") or [])
        ]
    return matches, times


def _key(item: dict[str, Any]) -> tuple[Any, ...]:
    return (
        item.get("relative_path"),
        item.get("line"),
        item.get("column"),
        item.get("match"),
    )


def _sequence_diff(python_items: list[dict[str, Any]], rg_items: list[dict[str, Any]]) -> int:
    for index, (left, right) in enumerate(zip(python_items, rg_items)):
        if _key(left) != _key(right):
            return index
    return -1


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="ripgrep 只读 PoC 对照")
    parser.add_argument("--files", type=int, default=5000)
    parser.add_argument("--runs", type=int, default=5)
    parser.add_argument("--json", action="store_true")
    args = parser.parse_args(argv)

    rg_path = _rg_available()
    if rg_path is None:
        print("[rg] 未安装 ripgrep；先 apt-get install ripgrep 或提供静态二进制", file=sys.stderr)
        return 2

    root = Path(tempfile.mkdtemp(prefix="verbot-rg-poc-"))
    try:
        total_mb = _build_workspace(root, args.files)
        python_items, python_times = asyncio.run(_python_matches(root, args.runs))
        rg_items, rg_times = _rg_matches(root, args.runs)
    finally:
        shutil.rmtree(root, ignore_errors=True)

    python_set = {_key(item) for item in python_items}
    rg_set = {_key(item) for item in rg_items}
    missing = sorted(python_set - rg_set)
    extra = sorted(rg_set - python_set)
    first_order_diff = _sequence_diff(python_items, rg_items)

    report = {
        "workspace": {"files": args.files, "total_mb": round(total_mb, 2), "runs": args.runs},
        "counts": {"python": len(python_items), "rg": len(rg_items)},
        "parity": {
            "set_equal": not missing and not extra,
            "missing_in_rg": len(missing),
            "extra_in_rg": len(extra),
            "first_order_diff_index": first_order_diff,
            "missing_sample": [list(item) for item in missing[:5]],
            "extra_sample": [list(item) for item in extra[:5]],
        },
        "timing_ms": {
            "python_p50": round(statistics.median(python_times), 2),
            "python_p95": round(_percentile(python_times, 95), 2),
            "rg_p50": round(statistics.median(rg_times), 2),
            "rg_p95": round(_percentile(rg_times, 95), 2),
            "speedup_p50": round(statistics.median(python_times) / max(statistics.median(rg_times), 0.001), 1),
        },
    }
    if args.json:
        print(json.dumps(report, ensure_ascii=False, indent=2))
        return 0

    print(f"[rg] {rg_path}")
    print(f"[bench] files={args.files} total={report['workspace']['total_mb']}MB runs={args.runs}")
    print(f"[count] python={len(python_items)} rg={len(rg_items)}")
    parity = report["parity"]
    print(
        f"[parity] set_equal={parity['set_equal']} missing={parity['missing_in_rg']} "
        f"extra={parity['extra_in_rg']} first_order_diff={parity['first_order_diff_index']}"
    )
    if not parity["set_equal"]:
        print(f"[parity] missing_sample={parity['missing_sample']}")
        print(f"[parity] extra_sample={parity['extra_sample']}")
    timing = report["timing_ms"]
    print(
        f"[timing] python p50={timing['python_p50']}ms p95={timing['python_p95']}ms | "
        f"rg p50={timing['rg_p50']}ms p95={timing['rg_p95']}ms | speedup={timing['speedup_p50']}x"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
