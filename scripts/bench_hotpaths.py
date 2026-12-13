"""本地热点基线（阶段 0）：检索、快照哈希、VAD、event-loop lag、峰值 RSS。

用法（在 ai-python 目录下，PYTHONPATH 指向 ai-python）：
    python ../scripts/bench_hotpaths.py --files 5000 --runs 5
    python ../scripts/bench_hotpaths.py --json

说明：
- 只读基线，不改任何生产数据；合成工作区建在系统临时目录，结束即删。
- ``code_search`` / ``grep`` 走真实工具入口（含路径守卫与结果截断）。
- VAD 模型缺失时跳过并打印原因（不把 onnxruntime 缺失当成失败）。
- 峰值 RSS 用 ``resource.getrusage``（Linux KiB / macOS bytes，自动归一为 MB）。
"""

from __future__ import annotations

import argparse
import asyncio
import json
import os
import random
import shutil
import statistics
import sys
import tempfile
import time
from pathlib import Path
from typing import Any, Callable, Sequence

AI_DIR = Path(__file__).resolve().parents[1] / "ai-python"
if str(AI_DIR) not in sys.path:
    sys.path.insert(0, str(AI_DIR))

NEEDLE = "verbot_bench_needle"


def _percentile(values: Sequence[float], pct: float) -> float:
    if not values:
        return 0.0
    ordered = sorted(values)
    index = min(len(ordered) - 1, max(0, int(round((pct / 100.0) * (len(ordered) - 1)))))
    return ordered[index]


def _build_workspace(root: Path, files: int, seed: int = 7) -> float:
    """生成合成工作区，返回总字节数（MB）。"""
    rng = random.Random(seed)
    dirs = 40
    per_dir = max(1, files // dirs)
    total = 0
    exts = (".py", ".ts", ".md", ".java")
    for d in range(dirs):
        folder = root / f"pkg{d:02d}"
        folder.mkdir(parents=True, exist_ok=True)
        for i in range(per_dir):
            ext = exts[(d + i) % len(exts)]
            lines = [
                f"# module {d}-{i}",
                f"def helper_{d}_{i}(value):",
                "    return value + 1",
                "class Widget:",
                "    pass",
            ]
            if (d * per_dir + i) % 97 == 0:
                lines.append(f"CONST = '{NEEDLE}'")
            body = "\n".join(lines) + "\n"
            path = folder / f"file_{i:04d}{ext}"
            path.write_text(body, encoding="utf-8")
            total += len(body.encode("utf-8"))
    return total / (1024 * 1024)


async def _bench_search(root: Path, runs: int) -> dict[str, Any]:
    from app.tools.code_tools import code_search, grep

    grep_times: list[float] = []
    code_times: list[float] = []
    scanned = 0
    for _ in range(runs):
        started = time.perf_counter()
        result = await grep(
            str(root),
            NEEDLE,
            regex=False,
            max_results=200,
            workspace_path=str(root),
        )
        grep_times.append((time.perf_counter() - started) * 1000.0)
        scanned = int(((result.data or {}).get("scanned_files") or 0)) or scanned

        started = time.perf_counter()
        await code_search(
            "helper_0_0",
            str(root),
            language="python",
            max_results=200,
            workspace_path=str(root),
        )
        code_times.append((time.perf_counter() - started) * 1000.0)
    return {
        "grep_p50_ms": round(statistics.median(grep_times), 2),
        "grep_p95_ms": round(_percentile(grep_times, 95), 2),
        "code_search_p50_ms": round(statistics.median(code_times), 2),
        "code_search_p95_ms": round(_percentile(code_times, 95), 2),
        "scanned_files": scanned,
    }


def _bench_hash(size_mb: int) -> dict[str, Any]:
    from app.workspace.storage import BlobStore, sha256_bytes, sha256_file

    payload = os.urandom(size_mb * 1024 * 1024)
    tmp = Path(tempfile.mkdtemp(prefix="verbot-bench-hash-"))
    try:
        path = tmp / "blob.bin"
        path.write_bytes(payload)
        loops = 3

        started = time.perf_counter()
        for _ in range(loops):
            sha256_bytes(payload)
        bytes_rate = size_mb * loops / (time.perf_counter() - started)

        started = time.perf_counter()
        for _ in range(loops):
            sha256_file(path)
        file_rate = size_mb * loops / (time.perf_counter() - started)

        store = BlobStore(tmp / "store")
        started = time.perf_counter()
        for _ in range(loops):
            store.put(payload)
        put_rate = size_mb * loops / (time.perf_counter() - started)

        digest = sha256_bytes(payload)
        started = time.perf_counter()
        for _ in range(loops):
            store.put(payload, digest=digest)
        prehashed_rate = size_mb * loops / (time.perf_counter() - started)
        return {
            "size_mb": size_mb,
            "sha256_bytes_mb_s": round(bytes_rate, 1),
            "sha256_file_mb_s": round(file_rate, 1),
            "blob_put_mb_s": round(put_rate, 1),
            "blob_put_prehashed_mb_s": round(prehashed_rate, 1),
        }
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


def _bench_vad(frames: int) -> dict[str, Any]:
    try:
        import numpy as np

        from app.services.vad import FRAME_SAMPLES, get_vad
    except Exception as exc:  # noqa: BLE001
        return {"skipped": f"import 失败：{type(exc).__name__}"}
    vad = get_vad()
    if not vad.available():
        return {"skipped": "silero-vad ONNX 模型不可用"}
    rng = np.random.default_rng(7)
    samples = rng.integers(-3000, 3000, size=FRAME_SAMPLES, dtype=np.int16)
    vad.reset()
    started = time.perf_counter()
    for _ in range(frames):
        vad.process(samples)
    elapsed = time.perf_counter() - started
    return {
        "frames": frames,
        "per_frame_us": round(elapsed / frames * 1_000_000, 1),
        "frames_per_sec": round(frames / elapsed, 1),
    }


async def _bench_loop_lag(root: Path) -> dict[str, Any]:
    """检索在 to_thread 中执行时，事件循环的调度抖动。"""
    from app.tools.code_tools import grep

    lags: list[float] = []
    stop = asyncio.Event()

    async def monitor() -> None:
        while not stop.is_set():
            started = time.perf_counter()
            await asyncio.sleep(0.01)
            lags.append(max(0.0, (time.perf_counter() - started - 0.01) * 1000.0))

    task = asyncio.create_task(monitor())
    await asyncio.to_thread(
        lambda: asyncio.run(
            grep(str(root), NEEDLE, regex=False, max_results=50, workspace_path=str(root))
        )
    )
    stop.set()
    await task
    return {
        "lag_p50_ms": round(statistics.median(lags), 2) if lags else 0.0,
        "lag_p95_ms": round(_percentile(lags, 95), 2),
        "lag_max_ms": round(max(lags), 2) if lags else 0.0,
        "samples": len(lags),
    }


def _peak_rss_mb() -> float:
    try:
        import resource

        value = float(resource.getrusage(resource.RUSAGE_SELF).ru_maxrss)
        return round(value / 1024.0, 1) if sys.platform != "darwin" else round(value / (1024.0 * 1024.0), 1)
    except Exception:  # noqa: BLE001
        return 0.0


async def _run(args: argparse.Namespace) -> dict[str, Any]:
    root = Path(tempfile.mkdtemp(prefix="verbot-bench-ws-"))
    try:
        total_mb = _build_workspace(root, args.files)
        report: dict[str, Any] = {
            "workspace": {
                "files": args.files,
                "total_mb": round(total_mb, 2),
                "runs": args.runs,
            },
            "search": await _bench_search(root, args.runs),
            "hash": _bench_hash(args.hash_mb),
            "vad": _bench_vad(args.vad_frames),
            "loop_lag": await _bench_loop_lag(root),
            "peak_rss_mb": _peak_rss_mb(),
        }
        return report
    finally:
        shutil.rmtree(root, ignore_errors=True)


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Verbot 本地热点基线")
    parser.add_argument("--files", type=int, default=5000)
    parser.add_argument("--runs", type=int, default=5)
    parser.add_argument("--hash-mb", type=int, default=10)
    parser.add_argument("--vad-frames", type=int, default=200)
    parser.add_argument("--json", action="store_true")
    args = parser.parse_args(argv)

    report = asyncio.run(_run(args))
    if args.json:
        print(json.dumps(report, ensure_ascii=False, indent=2))
        return 0
    print(f"[bench] workspace files={args.files} total={report['workspace']['total_mb']}MB")
    search = report["search"]
    print(
        f"[search] grep p50={search['grep_p50_ms']}ms p95={search['grep_p95_ms']}ms | "
        f"code_search p50={search['code_search_p50_ms']}ms p95={search['code_search_p95_ms']}ms | "
        f"scanned={search['scanned_files']}"
    )
    hashed = report["hash"]
    print(
        f"[hash] {hashed['size_mb']}MB sha256_bytes={hashed['sha256_bytes_mb_s']}MB/s "
        f"sha256_file={hashed['sha256_file_mb_s']}MB/s blob_put={hashed['blob_put_mb_s']}MB/s "
        f"blob_put_prehashed={hashed['blob_put_prehashed_mb_s']}MB/s"
    )
    vad = report["vad"]
    if vad.get("skipped"):
        print(f"[vad] skipped: {vad['skipped']}")
    else:
        print(f"[vad] {vad['per_frame_us']}us/frame ({vad['frames_per_sec']} fps)")
    lag = report["loop_lag"]
    print(
        f"[loop] lag p50={lag['lag_p50_ms']}ms p95={lag['lag_p95_ms']}ms max={lag['lag_max_ms']}ms "
        f"samples={lag['samples']}"
    )
    print(f"[rss] peak={report['peak_rss_mb']}MB")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
