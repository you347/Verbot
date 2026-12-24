"""POC 评测：对采集好的 WAV 数据集跑本地 KWS，输出真实漏唤醒/误唤醒/延迟指标。

数据集约定（capture.py 生成）：
    <dataset_root>/<label>/manifest.json   —— [{"file": "xxx.wav", "expected_text": "..."}]
    <dataset_root>/<label>/*.wav           —— 16kHz 单声道 16-bit

判定规则（离线重放、无云端参与）：
  - 唤醒组（标签以 A / C / D / G 开头，或显式 --wake-labels 指定）：
    命中任一目标唤醒词 → 唤醒成功（TP）；整段未命中 → 漏唤醒（FN）。
  - 无关/噪声/回声组（其余标签，如 B_negative / E_tts_echo / F_noise）：
    命中唤醒词 → 误唤醒（FP）。
  - 每条音频后补 0.6s 静音尾包以冲刷 chunk 尾帧（对应实际 post-roll）。

诚实边界：只汇报实际喂入的音频统计，不合成假指标；真人 500 句无关话等规模由数据集大小决定。

示例：
    py -3.14 tools/kws_poc/evaluate.py --dataset tools/kws_poc/datasets --out results/eval.json
"""

from __future__ import annotations

import argparse
import asyncio
import json
import time
import wave
from pathlib import Path

from detector import build_poc_detector

DEFAULT_WAKE_PREFIXES = ("A", "C", "D", "G")


def read_wav_pcm(path: Path) -> tuple[int, bytes]:
    with wave.open(str(path), "rb") as wf:
        sr = wf.getframerate()
        ch = wf.getnchannels()
        sw = wf.getsampwidth()
        pcm = wf.readframes(wf.getnframes())
    if ch != 1 or sw != 2:
        raise ValueError(f"仅支持 16-bit 单声道 WAV：{path.name} ch={ch} sw={sw}")
    if sr != 16000:
        raise ValueError(f"仅支持 16kHz WAV（请用 capture.py 采集）：{path.name} sr={sr}")
    return sr, pcm


async def evaluate_dataset(
    dataset_root: Path,
    *,
    keywords: tuple[str, ...] = ("你好沃博特",),
    score: float = 1.5,
    threshold: float = 0.25,
    wake_prefixes: tuple[str, ...] = DEFAULT_WAKE_PREFIXES,
    max_false_per_500: int = 1,
) -> dict:
    det = build_poc_detector(keywords, score=score, threshold=threshold)
    ok, why = det.check_available()
    if not ok:
        raise RuntimeError(why)
    t_start = time.monotonic()
    await det.start()
    load_ms = (time.monotonic() - t_start) * 1000.0

    groups: dict[str, dict] = {}
    latencies: list[float] = []
    false_negatives: list[str] = []
    false_positives: list[str] = []
    try:
        for group_dir in sorted(p for p in dataset_root.iterdir() if p.is_dir()):
            manifest_path = group_dir / "manifest.json"
            wavs = sorted(group_dir.glob("*.wav"))
            if manifest_path.exists():
                items = [(group_dir / m["file"], m.get("expected_text", "")) for m in json.loads(manifest_path.read_text(encoding="utf-8"))]
            else:
                items = [(w, "") for w in wavs]
            is_wake_group = group_dir.name.upper().startswith(wake_prefixes)
            stat = groups.setdefault(group_dir.name, {"kind": "wake" if is_wake_group else "negative", "total": 0, "hits": 0, "events": 0})
            for wav_path, expected in items:
                if not wav_path.is_file():
                    continue
                _, pcm = read_wav_pcm(wav_path)
                pcm += b"\x00\x00" * int(16000 * 0.6)
                hits: list[str] = []
                for i in range(0, len(pcm), 1600):  # 50ms 实时步长
                    evs = await det.push_audio(pcm[i : i + 1600])
                    if evs:
                        for ev in evs:
                            hits.append(ev.keyword)
                            latencies.append(float(ev.latency_ms))
                        await det.reset()
                stat["total"] += 1
                if hits:
                    stat["hits"] += 1
                    stat["events"] += len(hits)
                    if not is_wake_group:
                        false_positives.append(f"{group_dir.name}/{wav_path.name}")
                elif is_wake_group:
                    false_negatives.append(f"{group_dir.name}/{wav_path.name} (expected={expected!r})")
    finally:
        await det.close()

    wake_total = sum(g["total"] for g in groups.values() if g["kind"] == "wake")
    wake_hit = sum(g["hits"] for g in groups.values() if g["kind"] == "wake")
    neg_total = sum(g["total"] for g in groups.values() if g["kind"] == "negative")
    neg_fp = sum(g["hits"] for g in groups.values() if g["kind"] == "negative")

    lat_sorted = sorted(latencies)
    p50 = lat_sorted[len(lat_sorted) // 2] if lat_sorted else None
    p95 = lat_sorted[int(len(lat_sorted) * 0.95)] if lat_sorted else None
    miss_rate = (wake_total - wake_hit) / wake_total if wake_total else None
    fp_rate = neg_fp / neg_total if neg_total else None

    targets = {
        "miss_rate_quiet_lt_5pct": (miss_rate is not None and miss_rate < 0.05),
        "fp_le_1_per_500_negatives": (neg_total > 0 and neg_fp <= max(1, round(neg_total / 500 * max_false_per_500)) if neg_total >= 100 else None),
    }

    return {
        "model": det.resolve_files(),
        "keywords": list(keywords),
        "score": score,
        "threshold": threshold,
        "load_ms": round(load_ms, 1),
        "groups": groups,
        "summary": {
            "wake_total": wake_total,
            "wake_hit": wake_hit,
            "miss_rate": round(miss_rate, 4) if miss_rate is not None else None,
            "negative_total": neg_total,
            "negative_false_wake_files": neg_fp,
            "negative_false_wake_rate": round(fp_rate, 4) if fp_rate is not None else None,
            "inference_latency_p50_ms": round(p50, 2) if p50 is not None else None,
            "inference_latency_p95_ms": round(p95, 2) if p95 is not None else None,
        },
        "targets_met": targets,
        "missed_files": false_negatives[:50],
        "false_wake_files": false_positives[:50],
        "note": "离线重放 WAV 指标；麦克风实时端到端延迟还需在守护状态指标 wake_latency_p50_ms 中观测。",
    }


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--dataset", default=str(Path(__file__).resolve().parent / "datasets"))
    ap.add_argument("--keywords", default="你好沃博特", help="逗号分隔关键词（默认只测主唤醒词）")
    ap.add_argument("--score", type=float, default=1.5)
    ap.add_argument("--threshold", type=float, default=0.25)
    ap.add_argument("--out", default="", help="可选：评测结果 JSON 输出路径")
    args = ap.parse_args()

    ds = Path(args.dataset)
    if not ds.is_dir():
        print(f"数据集目录不存在：{ds}\n请先用 capture.py 录制真人测试集（A/B/C/...）。")
        return 2
    kws = tuple(k.strip() for k in args.keywords.split(",") if k.strip())
    report = asyncio.run(
        evaluate_dataset(ds, keywords=kws, score=args.score, threshold=args.threshold)
    )
    text = json.dumps(report, ensure_ascii=False, indent=2)
    print(text)
    if args.out:
        out = Path(args.out)
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_text(text, encoding="utf-8")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
