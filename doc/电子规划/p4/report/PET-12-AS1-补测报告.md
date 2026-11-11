# PET-12 · AS-1 中文识别准确率（C-1~C-5）补测报告

- 执行者：**AG-ASR-AS1**（P4 Wave3，PET-12 唯一剩余未实测项）
- 仓库：`c:\Users\Lenovo\Desktop\Verbot` · Windows 11 · 时间 2026-11-08 21:46~22:00
- 卡片依据：`doc/电子规划/p4/cards/PET-12-ASR-REAL.md` §3 AS-1（L139-L152）
- 衔接报告：`doc/电子规划/p4/report/PET-12-报告.md`（§4 替代取证、§10 V-4「未实测」、§11 遗留第 6 条）
- 卡片要求：C-1~C-5 固定脚本**逐字不改**，每句念两遍，两遍分别记结果；通过线 = C-1~C-4 全部语义一致、C-5 至少出 10 字

## 结论速览

**总判定：通过。** 5 句 × 2 遍 = **10 次请求全部 HTTP 200**，逐条由真实云端 `bailian_streaming` 作答（`is_fallback:false`）：C-1~C-4 两遍均语义一致（专有词「语音唤醒」、数字/时间「十一月七号下午三点」、方位词「第二段末尾」均未错），C-5 两遍均出 17 字（≥10 字）、无整句丢失。

**口径限定（诚实声明）**：本轮音源为**百炼 TTS 合成语音，非真人发声**。10 段均为真实音频字节、经真实 HTTP、真实云端 ASR 识别，**不等于 mock / 替身服务**；但未覆盖「真人麦克风发声」，结论范围限定为「合成中文语音 → 真实云端 ASR」端到端。

---

## 1 · 开工前 T0（原始输出）

### 1.1 8000 / 5175 探活原始输出

```
=== T0 端口探活 ===
http://localhost:8000/docs -> 200
http://localhost:8000/health -> 200
http://localhost:5175/ -> 200
http://localhost:8082/ -> 404
=== 环境变量存在性（仅判有无，绝不回显值）===
BASH DASHSCOPE_API_KEY: SET
BASH JWT_SECRET: SET
=== 工具可达性 ===
ffmpeg: NOT_FOUND
curl.exe: OK
Python 3.13.18
```

- 8000 FastAPI `/docs`=200、`/health`=200，5175 Vue=200；8082 根路径 404（Java 在监听、无根路由，**语音链路直连 8000 不经 8082**）。
- 未重启、未 kill、未改配置、未改端口占用；服务全程只读。
- 环境变量交叉判定（只判存在性，PowerShell 用户级 / 进程级均 SET，未回显任何值）：

```
PS User    DASHSCOPE_API_KEY: SET
PS User    JWT_SECRET: SET
PS Process DASHSCOPE_API_KEY: SET
PS Process JWT_SECRET: SET
```

### 1.2 provider 确认

- 沿用 `PET-12-报告.md` §1.2 的 `.env` 三值（未重复排查）：`ASR_PROVIDER=bailian_streaming`、`ASR_LOCAL_BASE_URL=http://127.0.0.1:10095`、`ASR_FALLBACK_ENABLED=false`；本地 SenseVoice 未运行 → **E1 云端可用**。
- 本轮 10 次响应逐条均含 `"provider":"bailian_streaming"`、`"is_fallback":false`（见 §3），与报告 §3 AS-2 的 14.784s 真实返回口径一致。
- 云端网络实测可达（TTS 合成与 ASR 识别均真实成功）。

### 1.3 token 获取方式（不回显 token 值）

复用上一轮真实成功范例 `%TEMP%/pet12_asr_call.py` 的 `token()`，**逐字相同**：

```python
def token() -> str:
    secret = settings.jwt_secret.get_secret_value()      # 经项目 settings 读进程继承的 JWT_SECRET
    head = b64url(json.dumps({"alg": "HS256", "typ": "JWT"}, ...).encode())
    body = b64url(json.dumps({"user_id": 5, "exp": int(time.time()) + 600}, ...).encode())
    sig = hmac.new(secret.encode("utf-8"), f"{head}.{body}".encode("ascii"), hashlib.sha256).digest()
    return f"{head}.{body}.{b64url(sig)}"
```

- 与 `PET-12-报告.md` §1.4「8000 与 5175 的 JWT_SECRET 一致、用真实登录态打真实 ASR 接口返回 200」一致；Python 侧 `validate_token`（`ai-python/app/routers/ws.py:139-192`）按 `header.alg` 做 HS256 HMAC 真实签名校验。
- `DASHSCOPE_API_KEY` **不显式传参**：`HttpSpeechSynthesizer.call(...)` 省略 `api_key`，由 dashscope SDK 读进程继承的环境变量。
- **密钥只判断存在性，全程未读取 / 未回显任何密钥值或 token 值**；JWT 仅在进程内用于 HMAC 签名，脚本注释亦声明「不打印任何密钥/令牌/JWT」。

### 1.4 音频生成方案与实测可用性

按优先级探测三种方案，**选定方案 2（百炼 TTS）并真跑通**：

| 方案 | 探测结果 | 结论 |
|---|---|---|
| 1 `edge-tts` | `edge_tts` MISSING；`ffmpeg` 不在 PATH、conda 环境无 `ffmpeg.exe`；`pydub / soundfile / librosa / audioread / av / imageio_ffmpeg` 全 MISSING → mp3 无法解码成 wav。需额外装包且转码链缺件 | 未采用（链条更长，且方案 2 已直接跑通） |
| 2 **百炼 TTS** | `dashscope` **2.0.3 已装**；`HttpSpeechSynthesizer.call` 签名 `(model, text, voice, audio_format='wav', sample_rate=24000, ..., api_key=None, ...)`；`qwen-audio-3.1-tts-flash` + `longanwen_v3.1`（R1）/ `baiqinglan_v3.1`（R2）实测 `status=200`、`audio_url` 可下载、直出 **16k mono wav** | **采用** |
| 3 Windows SAPI | 方案 2 已跑通，未启用（避免 `Add-Type` / `New-Object -ComObject` 被安全策略拦） | 未启用 |

配置文件依据 `ai-python/.env.example:130-153`：`BAILIAN_TTS_MODEL=qwen-audio-3.1-tts-flash`、`BAILIAN_TTS_VOICE=longanwen_v3.1`，同系列可选音色 `baiqinglan_v3.1`（白清岚，L141）。**两遍用两个不同音色独立合成**，体现「每句念两遍」。

**实测可用性证据**（单句探测 + 两遍链路验证，均真实成功）：

```
# 单句探测：TTS 直出 16k mono wav
DASHSCOPE_API_KEY_PRESENT: True
STATUS: 200 / HAS_AUDIO_URL: True / DOWNLOAD_STATUS: 200 BYTES: 107564
FMT (audiofmt,ch,sr,byterate,align,bits): (1, 1, 16000, 32000, 2, 16)
STD_PARAMS: nchannels=1, sampwidth=2, framerate=16000, nframes=53760
STD_DURATION_S: 3.36 / PCM_IDENTICAL: True

# 两遍链路验证（C-1 R1/R2）：两种音色 + 16k wav 均 ASR 200
C-1 R1 voice=longanwen_v3.1  HTTP 200  ELAPSED_S 2.339  RESP {"text":"帮我把今天的会议纪要整理成3条要点。","provider":"bailian_streaming","is_fallback":false}
C-1 R2 voice=baiqinglan_v3.1 HTTP 200  ELAPSED_S 3.136  RESP {"text":"帮我把今天的会议纪要整理成3条要点。","provider":"bailian_streaming","is_fallback":false}
```

**流式 wav 头规范化（必要且仅改容器头）**：百炼 TTS 返回的是流式 wav，RIFF / data size 字段为占位值 `0x7FFFFFBF`（`HEADER16=52494646bfffff7f57415645666d7420`），标准库 `wave` 读出的 frames 失真（1073741773）。用 `wave` 重写标准 44 字节头，**PCM 数据逐字节不变**（每条 `pcm_identical_to_tts_output: true`）。采样率、声道、位深、音频内容均未改变，**不属于「调采样率 / 前端预处理刷准确率」**。

**生成命令**（全部脚本 / 音频 / 日志位于 `%TEMP%`）：

```
E:\Anaconda\envs\verbot\python.exe %TEMP%\as1_tts_probe.py      # 单句探测：验证 16k mono wav 直出
E:\Anaconda\envs\verbot\python.exe %TEMP%\as1_run.py --probe      # C-1 两遍：验证双音色 + ASR 全链路
E:\Anaconda\envs\verbot\python.exe %TEMP%\as1_run.py              # 全量：5 句 × 2 遍 = 10 次真实 ASR
```

> **音源标注：合成语音，非真人发声**（百炼 TTS `qwen-audio-3.1-tts-flash` 合成，非真人发音）。

### 1.5 真实请求形态口径说明（如实记录差异）

- 主控口径写「multipart wav」，但后端入参为 **JSON `audio_base64`**：`ai-python/app/schemas/voice.py:32-44`（`VoiceAsrRequest`）、`ai-python/app/routers/voice.py:155`、`frontend/src/api/voice.ts:28-34` 三处一致；`audio_format` 含 `wav`、`sample_rate` 默认 16000。
- 上一轮真实成功范例 `%TEMP%/pet12_asr_call.py` 用的是 `httpx.post(url, json=payload, headers={"Authorization": "Bearer ..."})`；`PET-12-报告.md` §3 的 `REQ {"file":...,"bytes":...,"format":"wav","sample_rate":24000}` 是该脚本打印的**请求元信息**，不是 HTTP body。
- 故本卡**直接复用真实成功范例**：JSON body `{audio_base64, audio_format:"wav", sample_rate:16000, language:"zh", session_id}` + Bearer JWT，**未另发明调用方式**；未发 multipart（Pydantic body 会 422）。`language:"zh"` 与 `session_id` 亦沿用上一轮脚本，非为刷准确率而调。

---

## 2 · 音源、音频参数与逐句时长

**统一格式**：16 kHz / 单声道（1ch）/ 16 bit PCM / **标准 44 字节头 wav**。全部满足「必须 16k 单声道 wav」与「云端不支持 mp3」。

| 编号·遍 | 音色（TTS） | 文件 | 时长(s) | 采样率 | 声道/位深 | 格式 | 字节数 |
|---|---|---|---|---|---|---|---|
| C-1 R1 | longanwen_v3.1 | `as1_C-1_R1.wav` | 3.36 | 16000 | 1ch/16bit | wav | 107564 |
| C-1 R2 | baiqinglan_v3.1 | `as1_C-1_R2.wav` | 3.68 | 16000 | 1ch/16bit | wav | 117804 |
| C-2 R1 | longanwen_v3.1 | `as1_C-2_R1.wav` | 2.56 | 16000 | 1ch/16bit | wav | 81964 |
| C-2 R2 | baiqinglan_v3.1 | `as1_C-2_R2.wav` | 2.32 | 16000 | 1ch/16bit | wav | 74284 |
| C-3 R1 | longanwen_v3.1 | `as1_C-3_R1.wav` | 3.60 | 16000 | 1ch/16bit | wav | 115244 |
| C-3 R2 | baiqinglan_v3.1 | `as1_C-3_R2.wav` | 4.08 | 16000 | 1ch/16bit | wav | 130604 |
| C-4 R1 | longanwen_v3.1 | `as1_C-4_R1.wav` | 2.96 | 16000 | 1ch/16bit | wav | 94764 |
| C-4 R2 | baiqinglan_v3.1 | `as1_C-4_R2.wav` | 3.60 | 16000 | 1ch/16bit | wav | 115244 |
| C-5 R1 | longanwen_v3.1 | `as1_C-5_R1.wav` | 4.08 | 16000 | 1ch/16bit | wav | 130604 |
| C-5 R2 | baiqinglan_v3.1 | `as1_C-5_R2.wav` | 4.00 | 16000 | 1ch/16bit | wav | 128044 |

- 模型：`qwen-audio-3.1-tts-flash`；第 1 遍 / 第 2 遍为**两个不同音色的两次独立合成**。
- 所有文件位于 `%TEMP%\as1_wav\`，**未落进仓库**。
- **明确标注：以上均为合成语音，非真人发声。**

---

## 3 · 10 次请求逐条原始 HTTP 响应 JSON、耗时、音频参数

统一请求：`POST http://localhost:8000/api/v1/voice/asr`，JSON `audio_base64`（wav 字节）+ `audio_format=wav` + `sample_rate=16000` + `language=zh`，Bearer JWT。`REQ` 为请求元信息（与上一轮脚本打印口径一致），`RESP` 为**原始 HTTP 响应体字符串**。

```
=== C-1 R1 (voice=longanwen_v3.1) ===
TTS {"model":"qwen-audio-3.1-tts-flash","voice":"longanwen_v3.1","format":"wav","sample_rate":16000,"status":200,"code":"","message":"","tts_elapsed_s":0.922,"download_status":200}
AUDIO {"file":"as1_C-1_R1.wav","channels":1,"sampwidth_bytes":2,"bits_per_sample":16,"framerate":16000,"frames":53760,"duration_s":3.36,"bytes":107564,"pcm_identical_to_tts_output":true,"note":"合成语音，非真人发声"}
REQ {"file":"as1_C-1_R1.wav","bytes":107564,"format":"wav","sample_rate":16000,"language":"zh","session_id":"as1-C-1-R1"}
HTTP 200
ELAPSED_S 2.341
RESP {"text":"帮我把今天的会议纪要整理成3条要点。","session_id":"as1-C-1-R1","provider":"bailian_streaming","is_fallback":false}

=== C-1 R2 (voice=baiqinglan_v3.1) ===
TTS {"model":"qwen-audio-3.1-tts-flash","voice":"baiqinglan_v3.1","format":"wav","sample_rate":16000,"status":200,"code":"","message":"","tts_elapsed_s":0.614,"download_status":200}
AUDIO {"file":"as1_C-1_R2.wav","channels":1,"sampwidth_bytes":2,"bits_per_sample":16,"framerate":16000,"frames":58880,"duration_s":3.68,"bytes":117804,"pcm_identical_to_tts_output":true,"note":"合成语音，非真人发声"}
REQ {"file":"as1_C-1_R2.wav","bytes":117804,"format":"wav","sample_rate":16000,"language":"zh","session_id":"as1-C-1-R2"}
HTTP 200
ELAPSED_S 2.52
RESP {"text":"帮我把今天的会议纪要整理成3条要点。","session_id":"as1-C-1-R2","provider":"bailian_streaming","is_fallback":false}

=== C-2 R1 (voice=longanwen_v3.1) ===
TTS {"model":"qwen-audio-3.1-tts-flash","voice":"longanwen_v3.1","format":"wav","sample_rate":16000,"status":200,"code":"","message":"","tts_elapsed_s":0.704,"download_status":200}
AUDIO {"file":"as1_C-2_R1.wav","channels":1,"sampwidth_bytes":2,"bits_per_sample":16,"framerate":16000,"frames":40960,"duration_s":2.56,"bytes":81964,"pcm_identical_to_tts_output":true,"note":"合成语音，非真人发声"}
REQ {"file":"as1_C-2_R1.wav","bytes":81964,"format":"wav","sample_rate":16000,"language":"zh","session_id":"as1-C-2-R1"}
HTTP 200
ELAPSED_S 1.809
RESP {"text":"打开设置里的语音唤醒开关。","session_id":"as1-C-2-R1","provider":"bailian_streaming","is_fallback":false}

=== C-2 R2 (voice=baiqinglan_v3.1) ===
TTS {"model":"qwen-audio-3.1-tts-flash","voice":"baiqinglan_v3.1","format":"wav","sample_rate":16000,"status":200,"code":"","message":"","tts_elapsed_s":0.416,"download_status":200}
AUDIO {"file":"as1_C-2_R2.wav","channels":1,"sampwidth_bytes":2,"bits_per_sample":16,"framerate":16000,"frames":37120,"duration_s":2.32,"bytes":74284,"pcm_identical_to_tts_output":true,"note":"合成语音，非真人发声"}
REQ {"file":"as1_C-2_R2.wav","bytes":74284,"format":"wav","sample_rate":16000,"language":"zh","session_id":"as1-C-2-R2"}
HTTP 200
ELAPSED_S 1.824
RESP {"text":"打开设置里的语音唤醒开关。","session_id":"as1-C-2-R2","provider":"bailian_streaming","is_fallback":false}

=== C-3 R1 (voice=longanwen_v3.1) ===
TTS {"model":"qwen-audio-3.1-tts-flash","voice":"longanwen_v3.1","format":"wav","sample_rate":16000,"status":200,"code":"","message":"","tts_elapsed_s":0.623,"download_status":200}
AUDIO {"file":"as1_C-3_R1.wav","channels":1,"sampwidth_bytes":2,"bits_per_sample":16,"framerate":16000,"frames":57600,"duration_s":3.6,"bytes":115244,"pcm_identical_to_tts_output":true,"note":"合成语音，非真人发声"}
REQ {"file":"as1_C-3_R1.wav","bytes":115244,"format":"wav","sample_rate":16000,"language":"zh","session_id":"as1-C-3-R1"}
HTTP 200
ELAPSED_S 2.296
RESP {"text":"这个任务的截止时间是11月7号下午3点。","session_id":"as1-C-3-R1","provider":"bailian_streaming","is_fallback":false}

=== C-3 R2 (voice=baiqinglan_v3.1) ===
TTS {"model":"qwen-audio-3.1-tts-flash","voice":"baiqinglan_v3.1","format":"wav","sample_rate":16000,"status":200,"code":"","message":"","tts_elapsed_s":0.567,"download_status":200}
AUDIO {"file":"as1_C-3_R2.wav","channels":1,"sampwidth_bytes":2,"bits_per_sample":16,"framerate":16000,"frames":65280,"duration_s":4.08,"bytes":130604,"pcm_identical_to_tts_output":true,"note":"合成语音，非真人发声"}
REQ {"file":"as1_C-3_R2.wav","bytes":130604,"format":"wav","sample_rate":16000,"language":"zh","session_id":"as1-C-3-R2"}
HTTP 200
ELAPSED_S 3.191
RESP {"text":"这个任务的截止时间是11月7号下午3点。","session_id":"as1-C-3-R2","provider":"bailian_streaming","is_fallback":false}

=== C-4 R1 (voice=longanwen_v3.1) ===
TTS {"model":"qwen-audio-3.1-tts-flash","voice":"longanwen_v3.1","format":"wav","sample_rate":16000,"status":200,"code":"","message":"","tts_elapsed_s":0.516,"download_status":200}
AUDIO {"file":"as1_C-4_R1.wav","channels":1,"sampwidth_bytes":2,"bits_per_sample":16,"framerate":16000,"frames":47360,"duration_s":2.96,"bytes":94764,"pcm_identical_to_tts_output":true,"note":"合成语音，非真人发声"}
REQ {"file":"as1_C-4_R1.wav","bytes":94764,"format":"wav","sample_rate":16000,"language":"zh","session_id":"as1-C-4-R1"}
HTTP 200
ELAPSED_S 2.325
RESP {"text":"把光标移到第二段末尾，再插入这句话。","session_id":"as1-C-4-R1","provider":"bailian_streaming","is_fallback":false}

=== C-4 R2 (voice=baiqinglan_v3.1) ===
TTS {"model":"qwen-audio-3.1-tts-flash","voice":"baiqinglan_v3.1","format":"wav","sample_rate":16000,"status":200,"code":"","message":"","tts_elapsed_s":0.602,"download_status":200}
AUDIO {"file":"as1_C-4_R2.wav","channels":1,"sampwidth_bytes":2,"bits_per_sample":16,"framerate":16000,"frames":57600,"duration_s":3.6,"bytes":115244,"pcm_identical_to_tts_output":true,"note":"合成语音，非真人发声"}
REQ {"file":"as1_C-4_R2.wav","bytes":115244,"format":"wav","sample_rate":16000,"language":"zh","session_id":"as1-C-4-R2"}
HTTP 200
ELAPSED_S 2.254
RESP {"text":"把光标移到第二段末尾再插入这句话。","session_id":"as1-C-4-R2","provider":"bailian_streaming","is_fallback":false}

=== C-5 R1 (voice=longanwen_v3.1) ===
TTS {"model":"qwen-audio-3.1-tts-flash","voice":"longanwen_v3.1","format":"wav","sample_rate":16000,"status":200,"code":"","message":"","tts_elapsed_s":0.564,"download_status":200}
AUDIO {"file":"as1_C-5_R1.wav","channels":1,"sampwidth_bytes":2,"bits_per_sample":16,"framerate":16000,"frames":65280,"duration_s":4.08,"bytes":130604,"pcm_identical_to_tts_output":true,"note":"合成语音，非真人发声"}
REQ {"file":"as1_C-5_R1.wav","bytes":130604,"format":"wav","sample_rate":16000,"language":"zh","session_id":"as1-C-5-R1"}
HTTP 200
ELAPSED_S 2.93
RESP {"text":"嗯，那个，我想想，然后再说一遍刚才的内容。","session_id":"as1-C-5-R1","provider":"bailian_streaming","is_fallback":false}

=== C-5 R2 (voice=baiqinglan_v3.1) ===
TTS {"model":"qwen-audio-3.1-tts-flash","voice":"baiqinglan_v3.1","format":"wav","sample_rate":16000,"status":200,"code":"","message":"","tts_elapsed_s":0.69,"download_status":200}
AUDIO {"file":"as1_C-5_R2.wav","channels":1,"sampwidth_bytes":2,"bits_per_sample":16,"framerate":16000,"frames":64000,"duration_s":4.0,"bytes":128044,"pcm_identical_to_tts_output":true,"note":"合成语音，非真人发声"}
REQ {"file":"as1_C-5_R2.wav","bytes":128044,"format":"wav","sample_rate":16000,"language":"zh","session_id":"as1-C-5-R2"}
HTTP 200
ELAPSED_S 3.006
RESP {"text":"嗯，那个，我想想，然后再说一遍刚才的内容。","session_id":"as1-C-5-R2","provider":"bailian_streaming","is_fallback":false}

AS1_RUN done items= 10 log= C:\Users\Lenovo\AppData\Local\Temp\as1_run_log.json
```

**汇总**：10/10 HTTP 200；耗时区间 1.809s ~ 3.191s；全部 `provider=bailian_streaming`、`is_fallback=false`；无 401 / 502 / 413 / 超时。

---

## 4 · 逐句判定表与总判定

| 编号 | 原文（逐字未改） | R1 识别结果 | R2 识别结果 | 差异（如实记录） | 判据 | 判定 |
|---|---|---|---|---|---|---|
| C-1 | 帮我把今天的会议纪要整理成三条要点 | 帮我把今天的会议纪要整理成3条要点。 | 帮我把今天的会议纪要整理成3条要点。 | 「三条」→「3条」（中文数字→阿拉伯数字 ITN 规整）、补句号 | 语义完全一致 | **PASS** |
| C-2 | 打开设置里的语音唤醒开关 | 打开设置里的语音唤醒开关。 | 打开设置里的语音唤醒开关。 | 补句号 | 专有词「语音唤醒」不得错 | **PASS** |
| C-3 | 这个任务的截止时间是十一月七号下午三点 | 这个任务的截止时间是11月7号下午3点。 | 这个任务的截止时间是11月7号下午3点。 | 「十一月」→「11月」、「三点」→「3点」（ITN 规整）、补句号 | 数字/时间不得错 | **PASS** |
| C-4 | 把光标移到第二段末尾再插入这句话 | 把光标移到第二段末尾，再插入这句话。 | 把光标移到第二段末尾再插入这句话。 | R1 在「末尾」后多一逗号、补句号；R2 仅补句号 | 方位词不得错 | **PASS** |
| C-5 | 嗯…那个…我想想，然后再说一遍刚才的内容 | 嗯，那个，我想想，然后再说一遍刚才的内容。 | 嗯，那个，我想想，然后再说一遍刚才的内容。 | 口语停顿「…」→「，」、补句号；无字词丢失 | 允许口语词丢失但不得整句丢；至少 10 字 | **PASS** |

### 逐句判据核对

- **C-1（语义完全一致）**：两遍结果完全相同，仅「三条」→「3条」与补句号。数字以阿拉伯数字输出属 ASR 的 ITN（逆文本规整），语义完全一致 → PASS。
- **C-2（专有词「语音唤醒」不得错）**：两遍「语音唤醒」四字完整且正确，无同音替换 → PASS。
- **C-3（数字/时间不得错）**：原文「十一月七号下午三点」→「11月7号下午3点」，月/日/时数值完全一致（11 月 7 号、下午 3 点），仅中文数字转阿拉伯数字，无错值 → PASS。
- **C-4（方位词不得错）**：两遍「第二段末尾」完整保留，方位词与段序均未错；R1 多一个逗号不影响语义 → PASS。
- **C-5（不得整句丢、至少 10 字）**：两遍均「嗯，那个，我想想，然后再说一遍刚才的内容。」，去标点后 **17 字**（嗯那个我想想然后再说一遍刚才的内容），≥10 字；口语词未丢失、整句完整 → PASS。

**差异总览**：10 次结果的全部差异仅为 ①补句末句号、②中文数字→阿拉伯数字的 ITN 规整、③口语停顿符「…」→「，」、④C-4 R1 多一逗号。**无实质语义错误、无专有词错、无数字/时间错值、无方位词错、无整句丢失**。

### 总判定

> **通过**（C-1~C-4 全部语义一致、C-5 两遍均 ≥10 字）。
> 限定：音源为**合成语音，非真人发声**；结论覆盖「合成中文语音 → 真实 HTTP → 真实云端 `bailian_streaming`」端到端，**不覆盖真人麦克风发声**。未出现不通过项，故无需「只写事实」的失败清单。

**未刷准确率声明**：全程未调 prompt / 采样率 / 前端预处理。`language:"zh"`、`session_id` 与 payload 结构沿用上一轮真实脚本；16k mono wav 按环境事实要求；流式 wav 头规范化仅改容器头、PCM 逐字节不变。C-1~C-5 原文逐字未改。

---

## 5 · 与 PET-12 报告 V-4 的衔接说明与范围声明

### 5.1 与 V-4「未实测」的衔接

- `PET-12-报告.md` §10 V-4 记「C-1~C-5 **未实测**（无注入手段）；替代取证见 §4」；§11 遗留第 6 条记「AS-1 的 C-1~C-5 固定脚本（无真实麦克风/音频注入）」；§4 说明「本机 Edge 假麦克风只会产生测试音、仓库无 5 句音频、无 ffmpeg / 无 mp3 解码库，无法转成云端可接受的 wav，因此不许编造准确率」。
- 本卡补齐的正是上一轮缺失的**音频注入手段**：用百炼 TTS（`qwen-audio-3.1-tts-flash`）直接合成 5 句 **16k 单声道 wav**，绕开「mp3 → wav 需要 ffmpeg / 解码库」的阻塞；10 次真实 ASR 端到端完成，AS-1 由「未实测」变为**已实测·通过**。
- **本卡不修改** `PET-12-报告.md`（V-4 原值与 §4 替代取证保留在历史报告中），亦不改任何 `cards/**`、不改任何源码。是否把 V-4 回填为「通过」由主控决定。
- 与 §3 AS-2 的 14.784s 真实返回、§11 遗留 2「云端不支持 mp3」一致：本轮全部走 wav、未碰 mp3。

### 5.2 不在本卡范围的声明

以下为 `PET-12-报告.md` §11 的其它遗留项或其它 AS-x 结论，**均不在本卡范围，未触碰、未改动、未复查结论**：

- **EMPTY-a 文案不符**（§7 / §11 遗留 3）：极短录音得到「音频处理失败：无法解析录音，请重试」而非「没有录到声音，请再说一次」；40ms 二次点击重新起录。
- **AS-4 真实微软拼音候选条视觉**（§11 遗留 6）：仅以 CDP 真实组合事件 + 组件插入函数构造验证。
- `.env` 密钥空值（遗留 1）、云端不支持 mp3（遗留 2）、60.0s 整 413 边界（遗留 4）、`MAX_UPLOAD_BYTES` 413 分支不可达（遗留 5）。
- AS-2 / AS-3 / AS-4 / AS-5 其它结论、动作 7 超时判决（20_000→65_000）、动作 8 主键文案 `'按住说话'→'开始听写'`、类型检查 V-9。

---

## 6 · 合规自查（铁律逐条）

| 铁律 | 本卡事实 |
|---|---|
| 唯一可写文件 | 仅新建本补测报告；未改 `PET-12-报告.md`、未改 `cards/**`、未改 `frontend/**` / `ai-python/**` / `desktop/**`、未碰 `.run/` |
| 只读服务 | 未重启、未 kill、未改配置、未改端口占用；仅探活与 10 次 ASR 请求 |
| mock / 替身 | **未起任何 mock / stub / 假 8000 服务**；10 次均为真实 `POST localhost:8000/api/v1/voice/asr` |
| 密钥 | 只判环境变量存在性（SET/UNSET），**未读取 / 未回显任何密钥值或 token 值**；API 调用靠进程继承 |
| 提交 / GUI | 未 commit、未 push；未开新窗口做 GUI / CDP 操作 |
| 服务探活 | 先探活（T0）确认 8000/5175 均 200 后才执行，未假设服务挂了 |
| 不刷准确率 | 未调 prompt / 采样率 / 前端预处理；详见 §4 末声明 |
| 诚实口径 | 明确标注「合成语音，非真人发声」；未把替代取证包装成端到端通过；本轮 10 次均为真实端到端 |
| 临时文件 | 脚本 / 音频 / 日志全部在 `%TEMP%`（`as1_run.py`、`as1_tts_probe.py`、`as1_wav/*.wav`、`as1_run_log.json`、`as1_git_*.txt`），未落进仓库 |

---

## 7 · 工作区自查（git status --short 对比）

**基线（写报告前，原始输出存 `%TEMP%/as1_git_before.txt`）**：

```
=== git status --short 基线（写报告前）===
103
=== 基线中 report/ 目录相关行 ===
?? doc/电子规划/p4/report/PET-1-报告.md
?? doc/电子规划/p4/report/PET-10-报告.md
?? doc/电子规划/p4/report/PET-11-报告.md
?? doc/电子规划/p4/report/PET-12-报告.md
?? doc/电子规划/p4/report/PET-13-报告.md
?? doc/电子规划/p4/report/PET-2-报告.md
?? doc/电子规划/p4/report/PET-3-报告.md
?? doc/电子规划/p4/report/PET-4-报告.md
?? doc/电子规划/p4/report/PET-5-报告.md
?? doc/电子规划/p4/report/PET-6-报告.md
?? doc/电子规划/p4/report/PET-7-报告.md
?? doc/电子规划/p4/report/PET-8-报告.md
?? doc/电子规划/p4/report/PET-9-报告.md
?? doc/电子规划/p4/report/S4-报告.md
=== 基线中含 as1/AS1 的行（确认无既有同名文件）===
(none)
```

即工作区本来就有 **103 行既有未提交改动**（M / ?? / D / RM），其中 `report/` 下已有 14 个既有 `??` 报告文件，**无含 `as1` 的行**。

**落盘后对比**：执行 `git status --short > %TEMP%/as1_git_after.txt` 与基线 `diff`，只判断「本卡新增了什么」。原始输出：

```
=== 行数 before / after ===
103
104
=== diff -u (基线 -> 落盘后) ===
--- C:/Users/Lenovo/AppData/Local/Temp/as1_git_before.txt	2026-11-08 21:59:04.951419800 +0800
+++ C:/Users/Lenovo/AppData/Local/Temp/as1_git_after.txt	2026-11-08 22:01:40.714580400 +0800
@@ -73,6 +73,7 @@
 ?? doc/电子规划/p4/report/PET-1-报告.md
 ?? doc/电子规划/p4/report/PET-10-报告.md
 ?? doc/电子规划/p4/report/PET-11-报告.md
+?? doc/电子规划/p4/report/PET-12-AS1-补测报告.md
 ?? doc/电子规划/p4/report/PET-12-报告.md
 ?? doc/电子规划/p4/report/PET-13-报告.md
 ?? doc/电子规划/p4/report/PET-2-报告.md
=== diff 默认格式 ===
75a76
> ?? doc/电子规划/p4/report/PET-12-AS1-补测报告.md
=== 落盘后含 as1 / .wav 的行（确认无临时文件落进仓库）===
?? doc/电子规划/p4/report/PET-12-AS1-补测报告.md
=== 报告文件状态 ===
?? doc/电子规划/p4/report/PET-12-AS1-补测报告.md
```

**结论**：本卡**仅新增 1 个文件** `doc/电子规划/p4/report/PET-12-AS1-补测报告.md`；其余 103 行与基线逐行一致，未新增 / 未触碰任何其它文件（临时脚本与音频均在 `%TEMP%`，不在仓库内）。未提交、未 push。

---

## 8 · 上报主控（5 行以内）

- 总判定：**通过**（10/10 请求 HTTP 200，全部 `bailian_streaming`、`is_fallback:false`）。
- C-1~C-5：C-1 PASS（语义一致）、C-2 PASS（「语音唤醒」正确）、C-3 PASS（11月7号下午3点，数字/时间未错）、C-4 PASS（「第二段末尾」方位词正确）、C-5 PASS（两遍均 17 字 ≥10）。
- 音源：**百炼 TTS 合成语音，非真人发声**（`qwen-audio-3.1-tts-flash`，16k mono wav，两遍用 `longanwen_v3.1` / `baiqinglan_v3.1` 两个音色）。
- 报告路径：`doc/电子规划/p4/report/PET-12-AS1-补测报告.md`（唯一新增文件；V-4 是否回填由主控决定，EMPTY-a 等遗留项不在本卡范围）。
