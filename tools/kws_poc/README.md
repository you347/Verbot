# 本地中文 KWS POC（sherpa-onnx `zipformer-zh-en-3M`）

依据架构决策 **D96**（`doc/架构决策记录.md` §16.21）。本目录是独立的本地关键词唤醒 POC 与真人评测工具，**不修改主依赖清单引入 `sherpa-onnx`**（本体 vendor 在仓库 `.run/kws-vendor`，模型在 `.run/kws-models`，均不进 git）。

## 目录说明

| 文件 | 作用 |
|---|---|
| `detector.py` | 直接复用生产 `app.services.wake_detectors.LocalKwsWakeDetector`（避免 POC 与上线代码两套逻辑漂移） |
| `capture.py` | 实时麦克风采集 16kHz / 单声道 / 16-bit PCM WAV 并写 `manifest.json`，用于建立真人测试集 A–H |
| `evaluate.py` | 离线重放 WAV 数据集，计算漏唤醒率、误唤醒率、推理耗时 P50/P95 与目标达成标记 |
| `run_smoke.py` | 可复现的离线冒烟基线（模型官方测试音频 + Windows SAPI 合成语音），生成 `results/smoke_report.json` |
| `keywords_raw.txt` / `keywords.txt` | 默认主唤醒词与对应 ppinyin token 行（模型内 `keywords_verbot.txt` 同格式） |

## 模型与依赖

- 模型：`sherpa-onnx-kws-zipformer-zh-en-3M-2025-12-20`（约 12MB fp32 / 4.6MB int8 encoder；`ppinyin` tokens 263 个）。
- 自动选片规则：同组 chunk 匹配，CPU 优先 `chunk-8` + `encoder/joiner int8` + `decoder fp32`（官方延迟口径 chunk-8≈160ms、chunk-16≈320ms 为整帧链路参考，非纯计算耗时）。
- 运行环境：Python 3.14（`py -3.14`）+ `pypinyin`（已在 `ai-python/requirements.txt` 与 `environment.yml`）+ `numpy`。
- 若要在 Python 3.13 下启用，用该解释器补装一次 vendor：

```powershell
py -3.13 -m pip install --target .run\kws-vendor --no-deps sherpa-onnx==2.0.4
```

## 已实测结果（2026-12-23，本机 CPU 离线重放）

复现命令（在仓库根目录执行）：

```powershell
py -3.14 -X utf8 tools\kws_poc\run_smoke.py
```

原始 JSON 见 `results/smoke_report.json`。结果摘要：

### A. 模型官方 `test_wavs`（验证模型选片与推理链路正确）

- `zh_3.wav`：命中 `文森特卡索`（2.25s）、`法国`（5.30s）。
- `zh_4.wav`：命中 `蒋友伯`（1.65s）、`女儿`（3.60s）。
- `zh_5.wav`：命中 `周望军`（1.45s）。
- `zh_6.wav`：命中 `朱丽楠`（1.50s）。
- 单段 5–8s 音频纯推理总耗时 **102–178ms**，中位数约 **107ms**（实时率 RTF ≈ 0.02–0.03，CPU `num_threads=2`）。
- 英文 `en_0.wav` / `en_1.wav` 用中文唤醒词「你好沃博特」跑：**0 误唤醒**。

### B. Windows SAPI 离线合成中文冒烟（`Microsoft Huihui Desktop`，**合成语音，非真人录音**）

参数：`keywords=("你好沃博特",)`，`score=1.5`，`threshold=0.25`，`chunk-8` int8，50ms 实时步长重放。

- 目标 4/4 命中（100%）：`你好，沃博特`、`你好沃博特`、同音字 `你好，沃伯特`、同句连读 `你好沃博特列出任务列表`。
- 非目标 0/7 误唤醒（0%）：日常句 `今天天气很好`、近音陷阱 `你好，沃尔沃` / `博特机器人`、`帮我打开浏览器`、`你好大家`，以及未作为默认变体开启的 `嘿，沃博特`、`沃博特`。
- 纯推理耗时：单段约 3s 音频仅 **40–61ms**（中位 **48ms**），占满整段音频时长后命中点由音频本身长度决定（KWS 需在词说完后才能确认）。

### C. 端到端守护链路（真实模型 + 模拟指令 ASR）

`LocalKwsWakeDetector` 喂 `pos_cmd.wav` 接入 `WakeDaemon._listen_local_kws`：正确产生 `wake` 事件与 `kws_detected` 指标，S2 独立指令会话收口后分发 `['列出任务']`、发出 `utterance` 事件、关闭会话并回到 `passive_listening`。

### 为什么不默认开「你好Verbot」与「嘿沃博特」

- 报告要求「不要一开始就支持太多变体，变体越多误唤醒概率越高」。拼音编码下 `你好Verbot` 编码为 `n ǐ h ǎo V ER1 B AO1 T`，在本机 SAPI 中文发音下未触发命中，贸然放进默认 KWS 既多误报面又不可靠；保留「你好Verbot」在 ASR fallback 文本匹配中处理即可。
- 「嘿沃博特」「沃博特」单独短语在只配 `你好沃博特` 时不触发，符合收敛预期；用户要改变体可用 `VERBOT_WAKE_KWS_KEYWORDS` 环境变量覆盖。

## 真人验收测试集 A–H 录制与评测（**尚未实测，必须补做**）

报告建议的目标指标（真人麦克风下）：

| 指标 | 目标 |
|---|---|
| 唤醒延迟（用户说完到唤醒回调） | P50 < 500ms，P95 < 1s |
| 安静环境漏唤醒率 | < 5% |
| 误唤醒率 | 500 句无关语音中 ≤ 1 次 |
| 同句指令成功率 | ≥ 95% |
| 播报回声误触发 | 0 次 |
| 二次唤醒成功率 | ≥ 95% |
| 断网唤醒 | 本地 KWS 正常工作（代码已具备，真机断网人工验收） |

建议的目录/标签与 `capture.py --label` 对应关系：

| 分组 | `--label` 建议 | 数量建议 | 距离/条件 |
|---|---|---|---|
| A 唤醒词 | `A_wake` | 100 | 0.5m / 1m / 2m 各一批，不同说话人 |
| B 日常无关话 | `B_negative` | 500 | 含「你好，沃尔沃」「博特」等近音句 |
| C 唤醒词+指令连读 | `C_wake_cmd` | 50 | 1m |
| D 唤醒后停顿 | `D_wake_pause` | 50 | 1m |
| E TTS 播报回声 | `E_tts_echo` | 50 | 播放既有 TTS 录音时录制（1m/2m） |
| F 背景噪声 | `F_noise` | 50+ | 风扇/音乐/键盘声环境 |
| G 距离覆盖 | `G_d0.5` / `G_d1` / `G_d2` | 各 50 | 距离标签会被 `evaluate.py` 自动归入唤醒组 |

> 注意：默认唤醒前缀规则把 `A / C / D / G` 归为**唤醒组**（漏报统计），其余标签（`B / E / F`）归为**负样本组**（误报统计）。录完一组后：

```powershell
py -3.14 tools\kws_poc\capture.py --label A_wake --speaker s01 --distance 1.0 --text "你好沃博特" --count 20 --seconds 2.5
py -3.14 tools\kws_poc\evaluate.py --dataset tools\kws_poc\datasets --out tools\kws_poc\results\human_eval.json
```

## 接入守护与回退

- 在 `/voice` 页面「全局唤醒」区直接选「本地 KWS（离线·低功耗）」（写 Redis `verbot:wake:mode=local_kws`，守护 2 秒内热切换）。
- 或在 `.env` / 启动环境设 `VERBOT_WAKE_MODE=local_kws` 后用 `scripts/wake-daemon.ps1 start` 启动守护。
- `local_kws` 启动失败（模型未下载、vendor 缺失等）会自动退回 `asr_fallback` 并打日志 `kws_unavailable_fallback_asr`，不会静默失聪。
