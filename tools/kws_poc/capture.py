"""POC 麦克风采集：16kHz / 单声道 / 16-bit PCM，落盘 WAV 并维护 manifest.json。

用途：建立报告要求的真人测试集（A 唤醒词 / B 日常无关话 / C 唤醒+指令连读 /
D 唤醒后停顿 / E TTS 回声 / F 背景噪声 / G 0.5m、1m、2m 距离 / H 音量与口音）。

示例：
    py -3.14 tools/kws_poc/capture.py --label A_wake --speaker u1 --distance 1.0 --text "你好沃博特" --count 20
    py -3.14 tools/kws_poc/capture.py --label B_negative --speaker u1 --text "今天天气怎么样" --count 50

落盘目录：tools/kws_poc/datasets/<label>/spk_<speaker>_d<distance>_NNN.wav
"""

from __future__ import annotations

import argparse
import json
import time
import wave
from pathlib import Path

SAMPLE_RATE = 16000
CHANNELS = 1
SAMP_WIDTH = 2


def record_seconds(seconds: float, device: int | None = None) -> bytes:
    import numpy as np
    import sounddevice as sd

    frames = int(SAMPLE_RATE * seconds)
    rec = sd.rec(frames, samplerate=SAMPLE_RATE, channels=CHANNELS, dtype="int16", device=device)
    sd.wait()
    return rec.tobytes()


def write_wav(path: Path, pcm: bytes) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with wave.open(str(path), "wb") as wf:
        wf.setnchannels(CHANNELS)
        wf.setsampwidth(SAMP_WIDTH)
        wf.setframerate(SAMPLE_RATE)
        wf.writeframes(pcm)


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--label", required=True, help="数据集分组名（如 A_wake / B_negative / G_d1m）")
    ap.add_argument("--speaker", default="u1", help="说话人标识（匿名代号，勿写真实姓名）")
    ap.add_argument("--distance", type=float, default=1.0, help="麦克风距离（米）：0.5 / 1 / 2")
    ap.add_argument("--text", required=True, help="预期朗读的句子（写入 manifest 供评测核对）")
    ap.add_argument("--count", type=int, default=10, help="连续录制条数")
    ap.add_argument("--seconds", type=float, default=3.0, help="每条录音时长（秒）")
    ap.add_argument("--device", type=int, default=None, help="sounddevice 输入设备索引（可选）")
    ap.add_argument("--out-root", default=str(Path(__file__).resolve().parent / "datasets"))
    args = ap.parse_args()

    root = Path(args.out_root) / args.label
    root.mkdir(parents=True, exist_ok=True)
    manifest_path = root / "manifest.json"
    entries = json.loads(manifest_path.read_text(encoding="utf-8")) if manifest_path.exists() else []

    print(f"准备录制 {args.count} 条（{args.seconds}s/条），标签={args.label} 距离={args.distance}m")
    print("提示：每条前有 1 秒准备时间，请自然语速朗读指定句子；Ctrl+C 安全中断并保留已录数据。")
    try:
        for idx in range(args.count):
            time.sleep(1.0)
            pcm = record_seconds(args.seconds, device=args.device)
            fname = f"spk_{args.speaker}_d{args.distance:g}_{len(entries) + 1:04d}.wav"
            fpath = root / fname
            write_wav(fpath, pcm)
            entries.append(
                {
                    "file": fname,
                    "label": args.label,
                    "speaker": args.speaker,
                    "distance_m": args.distance,
                    "expected_text": args.text,
                    "duration_s": round(len(pcm) / (SAMPLE_RATE * SAMP_WIDTH), 3),
                    "recorded_at": time.time(),
                }
            )
            manifest_path.write_text(json.dumps(entries, ensure_ascii=False, indent=2), encoding="utf-8")
            print(f"[{idx + 1}/{args.count}] 已保存 {fpath.name}")
    except KeyboardInterrupt:
        print(f"\n已中断，保留 {len(entries)} 条并更新 manifest.json。")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
