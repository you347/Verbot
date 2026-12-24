"""KWS POC 冒烟基线（离线、可复现）。

两部分互不混淆：
  A. 模型官方 test_wavs（真官方关键词）→ 验证模型与 chunk-8 int8 选片正确、测推理延迟与英文语音误报。
  B. Windows SAPI（Microsoft Huihui Desktop）离线合成「你好沃博特」正负样本 → 验证自定义中文唤醒词的
     拼音 token 编码、同音字「沃伯特」容忍、同句指令命中与非目标短语零误唤醒。
     注意：SAPI 是合成语音，不等价于真人录音集 A–H 的正式验收指标；正式指标请用 capture.py + evaluate.py。

运行（仓库根目录）：
    py -3.14 -X utf8 tools/kws_poc/run_smoke.py
输出：tools/kws_poc/results/smoke_report.json
"""

from __future__ import annotations

import asyncio
import json
import subprocess
import sys
import time
import wave
from pathlib import Path

POC_DIR = Path(__file__).resolve().parent
sys.path.insert(0, str(POC_DIR))

from detector import build_poc_detector  # noqa: E402

REPO_ROOT = POC_DIR.parents[1]
MODEL_DIR = REPO_ROOT / ".run" / "kws-models" / "sherpa-onnx-kws-zipformer-zh-en-3M-2025-12-20"
SMOKE_WAV_DIR = REPO_ROOT / ".run" / "kws-poc-smoke"

PHRASES = {
    "pos1": "你好，沃博特",
    "pos2": "你好沃博特",
    "pos3": "你好，沃伯特",
    "pos4": "嘿，沃博特",
    "pos5": "沃博特",
    "pos_cmd": "你好沃博特列出任务列表",
    "neg1": "今天天气很好",
    "neg2": "你好，沃尔沃",
    "neg3": "帮我打开浏览器",
    "neg4": "博特机器人",
    "neg5": "你好大家",
}


def _percentile(vals: list[float], p: float) -> float | None:
    if not vals:
        return None
    ordered = sorted(vals)
    idx = min(len(ordered) - 1, max(0, int(round(p / 100.0 * (len(ordered) - 1)))))
    return round(ordered[idx], 2)


async def _eval_wavs(det, items: list[tuple[str, Path]], keywords) -> dict:
    rows = []
    chunk_lats: list[float] = []
    for label, wav in items:
        with wave.open(str(wav), "rb") as wf:
            sr = wf.getframerate()
            pcm = wf.readframes(wf.getnframes())
        if sr != 16000:
            continue
        pcm = pcm + b"\x00\x00" * int(16000 * 0.6)
        events = []
        for i in range(0, len(pcm), 1600):
            evs = await det.push_audio(pcm[i : i + 1600])
            if evs:
                for ev in evs:
                    events.append({"at_s": round(i / 32000.0, 3), "keyword": ev.keyword})
                await det.reset()
        rows.append({"label": label, "file": wav.name, "hits": events})
    # 重新单测纯推理耗时（不含 numpy 抖动外的 wall clock）
    pure_ms_per_5s = []
    for _label, wav in items[:6]:
        with wave.open(str(wav), "rb") as wf:
            pcm = wf.readframes(wf.getnframes())
        await det.reset()
        t1 = time.monotonic()
        for i in range(0, len(pcm), 3200):
            await det.push_audio(pcm[i : i + 3200])
        pure_ms_per_5s.append((time.monotonic() - t1) * 1000.0)
    return {
        "keywords": list(keywords),
        "rows": rows,
        "pure_decode_ms_per_clip": [round(x, 1) for x in pure_ms_per_5s],
        "pure_decode_median_ms_per_clip": _percentile(pure_ms_per_5s, 50),
        "files_with_hit": sum(1 for r in rows if r["hits"]),
        "total_files": len(rows),
    }


def _synth_sapi_wavs() -> bool:
    if sys.platform != "win32":
        return False
    SMOKE_WAV_DIR.mkdir(parents=True, exist_ok=True)
    ps_lines = [
        "Add-Type -AssemblyName System.Speech",
        "$fmt = New-Object System.Speech.AudioFormat.SpeechAudioFormatInfo(16000, [System.Speech.AudioFormat.AudioBitsPerSample]::Sixteen, [System.Speech.AudioFormat.AudioChannel]::Mono)",
        "$synth = New-Object System.Speech.Synthesis.SpeechSynthesizer",
        "$synth.SelectVoice('Microsoft Huihui Desktop')",
    ]
    for key, text in PHRASES.items():
        out = str(SMOKE_WAV_DIR / f"{key}.wav").replace("'", "''")
        txt = text.replace("'", "''")
        ps_lines.append(f"$synth.SetOutputToWaveFile('{out}', $fmt)")
        ps_lines.append(f"$synth.Speak('{txt}')")
        ps_lines.append("$synth.SetOutputToNull()")
    ps_lines.append("$synth.Dispose()")
    proc = subprocess.run(
        ["powershell", "-NoProfile", "-Command", "\n".join(ps_lines)],
        capture_output=True,
        text=True,
        timeout=60,
    )
    return proc.returncode == 0


async def _main() -> dict:
    mdir = MODEL_DIR
    if not (mdir / "tokens.txt").is_file():
        raise SystemExit(f"模型未就绪：{mdir}")

    report: dict = {
        "model_dir": str(mdir),
        "note": (
            "A 部分为模型官方 test_wavs（真关键词）；B 部分为 Windows SAPI 合成语音冒烟测试（非真人录音）。"
            "尚未采集真人 A–H 测试集与 0.5/1/2m 距离、麦克风实采延迟，不能用本报告替代真人验收指标。"
        ),
    }

    # A. 官方模型测试音频（官方关键词）
    official_kw_file = mdir / "test_wavs" / "keywords.txt"
    official_files = sorted((mdir / "test_wavs").glob("zh_*.wav"))
    # 用官方 keywords.txt 文件直接测（走 LocalKwsWakeDetector 的 keywords_file_arg 参数）
    from app.services.wake_detectors import LocalKwsWakeDetector  # type: ignore

    det_off = LocalKwsWakeDetector(mdir, keywords_file=mdir / "test_wavs" / "keywords.txt")
    await det_off.start()
    rep_a = await _eval_wavs(det_off, [(w.stem, w) for w in official_files], ["官方 keywords.txt 9 词"])
    report["A_official_model_wavs"] = rep_a
    await det_off.close()

    # A2. 英文语音送中文唤醒词 → 误报检查
    det_neg = build_poc_detector(keywords=("你好沃博特",), model_dir=str(mdir))
    await det_neg.start()
    en_wavs = sorted((mdir / "test_wavs").glob("en_*.wav"))
    rep_en = await _eval_wavs(det_neg, [(w.stem, w) for w in en_wavs], ("你好沃博特",))
    report["A2_english_speech_false_wake_check"] = rep_en
    await det_neg.close()

    # B. SAPI 合成中文唤醒词冒烟
    if _synth_sapi_wavs():
        pos_keys = ["pos1", "pos2", "pos3", "pos_cmd"]
        expected_neg_for_main = ["neg1", "neg2", "neg3", "neg4", "neg5", "pos4", "pos5"]
        det_b = build_poc_detector(keywords=("你好沃博特",), model_dir=str(mdir))
        await det_b.start()
        all_items = [(k, SMOKE_WAV_DIR / f"{k}.wav") for k in sorted(PHRASES.keys())]
        res_b = await _eval_wavs(det_b, all_items, ("你好沃博特",))
        row_map = {r["label"]: r for r in res_b["rows"]}
        hit_pos = [k for k in pos_keys if row_map[k]["hits"]]
        fp_main = [k for k in expected_neg_for_main if row_map[k]["hits"]]
        res_b["main_keyword_eval"] = {
            "target_pos_labels": pos_keys,
            "hit_pos_labels": hit_pos,
            "non_target_labels_for_primary_only": expected_neg_for_main,
            "false_wake_labels": fp_main,
            "pos_hit_rate": round(len(hit_pos) / len(pos_keys), 4),
            "note": "pos4=嘿沃博特、pos5=沃博特 按报告要求不计入主唤醒词目标（变体未全开防误唤醒）；pos3=你好，沃伯特 验证同音字容忍。",
        }
        await det_b.close()
        report["B_sapi_synthetic_custom_keyword"] = res_b
    else:
        report["B_sapi_synthetic_custom_keyword"] = {"skipped": "非 Windows 或 SAPI 不可用"}

    return report


if __name__ == "__main__":
    out = asyncio.run(_main())
    out_path = POC_DIR / "results" / "smoke_report.json"
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(json.dumps(out, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps(out, ensure_ascii=False, indent=2))
