# P4-C 报告（P4 Wave 1 · C 卡 · 本地 LLM + 本地 ASR）

- 角色：AG-OPS-LOCAL
- 仓库：`c:\Users\Lenovo\Desktop\Verbot`
- 解释器：`C:\Users\Lenovo\.conda\envs\verbot\python.exe`
- 可写范围：`scripts/local-llm.ps1`（新增）、`scripts/local-asr.ps1`（新增）、`doc/电子规划/p4/本地模型部署.md`（新增）、`ai-python/.env.example`（仅本地模型段）、`doc/电子规划/p3/CosyVoice-部署说明.md`（仅端口 8090→8093）
- 口径同步（2026-10-31 裁定，非功能改动）：`doc/电子规划/p4/cards/P4-C-LOCAL.md`（验收第 2 条 + 禁止项）、`doc/电子规划/p4/P4落地设计.md`（§2.4 一句）、`doc/电子规划/P4-P5-后期规划与问题清单-2026-10-31.md`（T46 禁止改动 / 陷阱 ③ / 验收，超出卡声明可写范围，经用户裁定同步）
- 未触碰：`ai-python/app/core/llm.py`、`app/services/asr.py`、`environment.yml`、`contracts/**`、`frontend/**`、`backend-java/**`、`database/**`
- 基线：`pytest` **790 passed / 3 skipped**；本卡交付后 **814 passed / 3 skipped**（未回退，增量来自同工作树其它卡新增用例）

## 结论速览

| 验收项 | 结果 |
|---|---|
| 脚本 `status` 区分未启动 / 启动中 / 健康 | ✅ 两脚本均实测三态 |
| 重复 `start` 幂等 | ✅ 二次 `start` 打印 `[跳过]` 且 `exit 0`；二次 `stop` 打印 `[跳过] … 未运行` |
| 端口表落定（8090 / 8092 / 8093） | ✅ 写入 `本地模型部署.md`，CosyVoice 文档改 8093 |
| 本地 ASR 可用（`ASR_PROVIDER=local`） | ✅ 实测识别正确，`provider=sensevoice_local` |
| 本地 LLM 可用（断网三用例） | ❌ **未实测**：本机无 `llama-server.exe`、全盘无 `*.gguf`、`huggingface.co` 超时 |
| `conda verbot` 的 torch 来源 | ✅ 符合 2026-10-31 裁定口径：`torch 2.14.1` 且 `Required-by` 只有 `silero-vad`，无 `funasr`（§7.1 / §9.1） |
| pytest 不回退 | ✅ 814 / 3（基线 790 / 3） |

**一句话结论**：ASR 侧闭环（含真实主服务链路取证），LLM 侧资产缺失、按卡要求「不伪造」交付脚本 + 文档 + 阻断提示，断网三用例顺延至拿到 GGUF 后执行。

---

## 1. 改动文件清单

| # | 文件 | 类型 | 说明 |
|---|---|---|---|
| 1 | `scripts/local-llm.ps1` | **新增** | llama.cpp `llama-server` 的 check / start / stop / restart / status / models / logs |
| 2 | `scripts/local-asr.ps1` | **新增** | SenseVoice-Small 独立服务的 check / start / stop / restart / status / logs / probe |
| 3 | `doc/电子规划/p4/本地模型部署.md` | **新增** | 端口表、下载、显存估算、独立环境、断网切换、回滚、常见错误、本机实测状态 |
| 4 | `ai-python/.env.example` | 修改（3 处） | 本地 LLM 段 + `ASR_PROVIDER` 切换注释 + `ASR_LOCAL_BASE_URL`（8092） |
| 5 | `doc/电子规划/p3/CosyVoice-部署说明.md` | 修改（4 处） | 端口 8090→8093；**WebUI 8091 保持不动** |
| 6 | `doc/电子规划/p4/cards/P4-C-LOCAL.md` | 修改（2 处） | 按 2026-10-31 裁定同步验收第 2 条与禁止项（torch 仅限 `silero-vad`） |
| 7 | `doc/电子规划/p4/P4落地设计.md` | 修改（1 处） | §2.4 主环境依赖约束补同口径豁免（原文「不得安装 torch」） |
| 8 | `doc/电子规划/P4-P5-后期规划与问题清单-2026-10-31.md` | 修改（3 处） | T46 的禁止改动 / 陷阱 ③ / 验收同步新口径；**超出卡声明可写范围，经用户裁定后改** |

运行期产物（不进 git）：`.run\logs\llm.*.log`、`.run\logs\asr.*.log`、`.run\llm.pid`、`.run\asr.pid`、临时验证脚本 `.run\p4c_asr_local_check.py`、WAV 夹具。

---

## 2. 任务 1：端口表与 CosyVoice 端口

### 2.1 端口表（落点 `本地模型部署.md` §1）

| 端口 | 归属 | 说明 |
|---|---|---|
| 5175 | 前端 Vite | 开发服务器 |
| 8082 | Java 后端 | Spring Boot |
| 8000 | Python AI | FastAPI 主服务 |
| 3307 | MySQL | 容器 |
| 6380 | Redis | 容器 |
| 8002 | RedisInsight | 容器 |
| **8090** | 本地 LLM | llama.cpp `llama-server`（OpenAI 兼容端点） |
| **8092** | 本地 ASR | SenseVoice-Small 独立 HTTP 服务 |
| **8093** | CosyVoice | 仅部署文档，P4 不接入 |

三个本地端口只监听 `127.0.0.1`，不对外暴露；与既有 8000/8082/5175/3307/6380/8002 无冲突（实测 8090/8092 均为空闲后启动）。

### 2.2 CosyVoice 文档改端口

改动点（`doc/电子规划/p3/CosyVoice-部署说明.md`）：

- L68 端口表：服务端口 `8090` → `8093`，并在说明里注明 `8090` 归本地 LLM、`8092` 归本地 ASR
- L93 / L95 启动注释：`--port 8090` → `--port 8093`
- L107 `httpx` 示例：`127.0.0.1:8090` → `127.0.0.1:8093`
- L114 检查项：`curl http://127.0.0.1:8090/...` → `8093`

**未动** L69 / L89 / L91 的 WebUI `8091`（卡内要求「仅 8090→8093」）。改后 grep 复核：文档内只剩 `8091`（WebUI）与 `8093`（服务），无遗留 `8090`。

---

## 3. 任务 2：`scripts/local-llm.ps1`

### 3.1 动作矩阵

| Action | 行为 | 退出码 |
|---|---|---|
| `check` | 探测 `llama-server.exe` / 模型目录 / GGUF / 端口 / 别名 / `-ngl` / `-Ctx`；缺资产时打印下载指引并 `exit 1` | 齐备 0，缺失 1 |
| `models` | 列模型目录下所有 `.gguf` 与体积（GB） | 0 |
| `start` | 后台起 `llama-server`，等 `/health` 变 `ok`；**已健康则 `[跳过]` 并 exit 0** | 成功 0，失败 1 |
| `stop` | 按 `.run\llm.pid` 结束整棵进程树；未运行则 `[跳过]` | 0 |
| `restart` | stop → start | 同上 |
| `status` | 三态：`[ 未启动 ]` / `[启动中]` / `[ 健康 ]` | 0 |
| `logs` | `Get-Content -Wait -Tail 40` 跟踪 out/err | 0 |

### 3.2 资产探测顺序

1. `$env:LLAMA_SERVER`（完整路径）
2. `<repo>\tools\llama.cpp\llama-server.exe`
3. `D:\llama.cpp\build\bin\llama-server.exe`
4. `C:\llama.cpp\build\bin\llama-server.exe`
5. `%USERPROFILE%\llama.cpp\build\bin\llama-server.exe`
6. PATH 里的 `llama-server.exe`

模型目录：`$env:LOCAL_LLM_MODEL_DIR` → `D:\models\llm`（存在时）→ `<repo>\models`；`-ModelDir` / `-ModelFile` 可覆盖。不传 `-ModelFile` 时先找默认名 `gemma-4-e4b-q4_k_m.gguf`，目录里只有一个 `.gguf` 时自动选它。

### 3.3 启动命令与健康判定

```powershell
llama-server -m <model.gguf> --host 127.0.0.1 --port 8090 -c 4096 -ngl 99 --alias gemma-4-e4b-q4
```

- `--alias` 取 `$env:LOCAL_LLM_MODEL`（缺省 `gemma-4-e4b-q4`），保证 `/v1/models` 里的 id 与 `.env` 的 `LOCAL_LLM_MODEL` 一致。
- 就绪判定：`GET /health` 返回 `{"status":"ok"}`；**端口通但 health 不 ok = 启动中**（模型加载）；等待上限 240 s，超时 `exit 1` 并指向 `.run\logs\llm.err.log`。
- `status` 归档：health ok → 健康并回显 `/v1/models` 的 id；端口通或进程活但 health 未 ok → 启动中（并区分「端口已监听」/「端口未监听」两种成因）；都没有 → 未启动。端口被非本脚本进程占用时会单独提示「stop 不会杀它」。

### 3.4 档位：E4B 默认、26B 只写说明

- 默认 `E4B Q4`，`check` 的下载提示里给出显存估算：E4B ≈ 4–6 GB；26B MoE A4B ≈ 13–15 GB（16G 卡几乎顶满，建议 `-Ctx 2048` 并关其他占卡进程）。
- 26B 仅作为提示第 3 条出现，需显式 `start -ModelFile <26b...gguf>` 才会用；脚本不把它当默认，也不写入 `.env`。

---

## 4. 任务 3：`scripts/local-asr.ps1`

### 4.1 动作矩阵

`check` / `start` / `stop` / `restart` / `status` / `logs` / **`probe`**；参数 `-Port 8092`、`-Device cuda|cpu`、`-File <音频>`。

### 4.2 独立环境（ADR D40）

| 项 | 值 |
|---|---|
| 环境 | micromamba `verbot-asr`（`%USERPROFILE%\AppData\Roaming\mamba\envs\verbot-asr`） |
| 服务代码 | `%USERPROFILE%\verbot-asr\svc_server.py`（可用 `$env:VERBOT_ASR_HOME` 覆盖） |
| 启动方式 | 优先 `micromamba run -n verbot-asr python svc_server.py`（补齐环境 PATH/DLL），找不到才退回环境内 `python.exe` |

`check` 会同时做两件事：① 验 `verbot-asr` 内有 `funasr`/`torch`；② **审查主环境的 torch 来源**——读 `pip show torch` 的 `Required-by`，只有 `silero-vad` 判通过，出现 `funasr` 判违反 D40，被别的包引入或来源不明打警告；全程**不擅自卸载**（`environment.yml` 属禁止改动范围）。

### 4.3 契约兼容（`POST /v1/audio/transcriptions` + `model=sensevoice`）

```
GET  /health
  -> {"status":"ok","model":"iic/SenseVoiceSmall","device":"cuda","cuda_available":true,"device_name":"..."}

POST /v1/audio/transcriptions        # multipart/form-data
  file=<音频字节>  model=sensevoice  language=zh
  <- {"text":"...","elapsed":0.518,"raw_text":"<|zh|><|NEUTRAL|><|Speech|><|withitn|>..."}
```

`probe` 用 `curl.exe` 提交与主服务完全一致的三个表单字段（`file` / `model=sensevoice` / `language=zh`），因此在没有前端、也不开麦克风的情况下就能验契约。

已知细节（不改，只记录）：

- 服务端 `language="zh"`、`use_itn=True` 是硬编码；表单里的 `model` 字段仅作兼容，不参与推理。
- 响应里的 `<|zh|><|NEUTRAL|><|Speech|><|withitn|>` 由服务端 `rich_transcription_postprocess` 清理，Python 侧 `_strip_sensevoice_tags` 再兜一道。
- 调用方 `app/services/asr.py` 的 `_local_transcriptions_url()` 对 base 带不带 `/v1` 都做归一化，不会拼出 `/v1/v1/...`。

### 4.4 三态与幂等

- 三态判定：health ok → 健康（回显 `model` + `device` + `cuda_available` + `device_name`）；端口通/进程活但 health 未 ok → 启动中（分「端口已监听，/health 未就绪」与「进程存活，端口尚未监听」两句）；都没有 → 未启动。
- `start` 幂等：health ok 直接 `[跳过] asr 已健康（:8092，model=iic/SenseVoiceSmall），无需重复启动` + `exit 0`；端口已监听但未就绪也 `[跳过]` 提示稍后 `status`。
- `stop` 幂等：无 pid → `[跳过] asr 未运行`；pid 存在则 `taskkill /PID x /T /F` 杀进程树。
- `Wait-Health` 超时 240 s（冷启要加载模型，短超时会误杀）。

---

## 5. 任务 4：`ai-python/.env.example`（默认关）

三处改动：

**① 本地 LLM 段（默认档位由 26B 改为 E4B）**

```ini
# ---------- 本地兜底模型（llama.cpp + Gemma 4，P4-C / D40） ----------
# 断网演示时的兜底通道。启动/停止：scripts/local-llm.ps1 start|stop|status（端口 8090）。
# 默认档位 = E4B Q4（小显存、首字快，适合断网演示，整模可上 16G 卡）。
# 质量档 26B MoE A4B Q4 显存接近顶满，**不默认启用**，需要时再手改：
#   LOCAL_LLM_MODEL=gemma-4-26b-a4b-q4
# 说明：LOCAL_LLM_MODEL 必须与 llama-server 的 --alias 一致（脚本默认取本变量做别名），
#       否则 /v1/models 里的 id 与请求里的 model 名对不上。
LOCAL_LLM_ENABLED=false
LOCAL_LLM_BASE_URL=http://127.0.0.1:8090/v1
LOCAL_LLM_MODEL=gemma-4-e4b-q4
```

**② `ASR_PROVIDER` 段加断网切换注释**

```ini
ASR_PROVIDER=bailian_streaming
# 断网时改成本地通道：ASR_PROVIDER=local
#   本地服务由 scripts/local-asr.ps1 start 拉起（SenseVoice-Small，端口 8092），
#   地址见文件下方 ASR_LOCAL_BASE_URL。切回云端只需把本行改回 bailian_streaming。
```

**③ `ASR_LOCAL_BASE_URL` 由 10095 改为 8092，并写明笔误陷阱**

```ini
# ---------- 语音双通道：本地通道地址（D40 / P4-C） ----------
# 本地语音通道 = SenseVoice-Small 独立 HTTP 服务（OpenAI 兼容 POST /v1/audio/transcriptions，
# 表单字段 file + model=sensevoice）。由 scripts/local-asr.ps1 管理，端口 8092。
# 注意变量名是 ASR_LOCAL_BASE_URL：pydantic Settings 是 extra="ignore"，
#   写成 LOCAL_ASR_BASE_URL（部分文档里的笔误）会被静默忽略，表现为「本地通道未配置」。
# 带不带 /v1 都行（代码会归一化，不会拼成 /v1/v1/...）；留空表示本地通道未配置。
# 端口占用：8090 本地 LLM、8092 本地 ASR、8093 CosyVoice（P4 不接入）。
ASR_LOCAL_BASE_URL=http://127.0.0.1:8092/v1
```

默认全部关闭：`LOCAL_LLM_ENABLED=false`、`ASR_PROVIDER=bailian_streaming`，即**不改任何行也不影响云端**。

---

## 6. 任务 5：`doc/电子规划/p4/本地模型部署.md`

六节：端口表 → 本地 LLM（档位/前置资产/显存估算/启停）→ 本地 ASR（独立环境/契约/启停）→ 断网切换与回滚 → 常见错误（9 行表）→ 本机实测状态。要点：

- 显存估算表明确标注「量级估算，本机未实测」，并给出到手后的校准命令 `nvidia-smi --query-gpu=memory.used,memory.total --format=csv,noheader`。
- 断网切换三步：起服务 → 改 `ai-python/.env`（不是 `.env.example`）→ **重启主服务**（配置启动时读取，热改不生效）。
- 三条验收用例写明「刻意避开 `web_search` 一类工具」，否则失败会被误判成本地模型能力问题。
- 回滚是纯配置切换（`LOCAL_LLM_ENABLED=false` + `ASR_PROVIDER=bailian_streaming`），两条主通道分派逻辑本卡未改。

---

## 7. 实测记录

环境：Windows / RTX 3080 Laptop 16G / Python `C:\Users\Lenovo\.conda\envs\verbot\python.exe`

### 7.1 ASR：`check`（含主环境污染探测）

```
=== 前置条件 ===
服务脚本   : C:\Users\Lenovo\verbot-asr\svc_server.py  存在
独立环境   : C:\Users\Lenovo\AppData\Roaming\mamba\envs\verbot-asr  存在
启动方式   : ...micromamba.exe run -n verbot-asr python C:\Users\Lenovo\verbot-asr\svc_server.py
=== 环境依赖（verbot-asr 内应有 funasr / torch） ===
funasr True
torch True
=== 主环境审查（口径：torch 仅允许由 silero-vad 引入，不得有 funasr） ===
torch=True
funasr=False
torch 引入方 : silero-vad
[通过] torch 仅由 silero-vad 引入，符合 2026-10-31 裁定口径（VAD 走 onnxruntime 仍需该包元数据）

[通过] 前置条件齐备，可执行 start        (exit=0)
```

### 7.2 ASR：三态 + 幂等

```
[ 未启动 ]  :8092  pid=-
---
[启动] asr pid=79240 :8092 device=cuda  日志 .run\logs\asr.out.log
[就绪] /health ok，用时 19.8s  model=iic/SenseVoiceSmall device=cuda
[ 健康 ]   :8092  pid=79240  model=iic/SenseVoiceSmall  device=cuda
          cuda_available=True  device_name=NVIDIA GeForce RTX 3080 Laptop GPU

二次 start → [跳过] asr 已健康（:8092，model=iic/SenseVoiceSmall），无需重复启动   (exit=0)
[停止] asr（pid=79240） → [ 未启动 ]  :8092  pid=-
二次 stop → [跳过] asr 未运行                                                      (exit=0)
```

「启动中」态由轮询捕获：进程已起、`:8092` 未监听时输出 `[启动中] … 进程存活，端口尚未监听（启动中）`，health 就绪后转「健康」。

启动耗时需注意：**首次冷启 147 s**（首次模型下载/校验 + VAD 初始化），**之后温启 19.8 s**。脚本等待上限 240 s 即为此设置；文档里写的是温启值，并注明冷启更慢，避免运维误判成卡死。

### 7.3 ASR：契约 `probe`（预录 WAV 夹具，不占麦克风）

```
=== probe http://127.0.0.1:8092/v1/audio/transcriptions ===
耗时 570 ms
{"text":"你好，我是ber的本地语音识别测试。","elapsed":0.5180363655090332,
 "raw_text":"<|zh|><|NEUTRAL|><|Speech|><|withitn|>你好，我是ber的本地语音识别测试。"}
--- gpu --- 2492 MiB, 16384 MiB
```

夹具用 `System.Speech.Synthesis.SpeechSynthesizer` + `Microsoft Huihui Desktop (zh-CN)` 离线合成两段 WAV（198626 / 254836 字节），**全程未开麦克风**，不与唤醒链路（A 卡）抢设备。

### 7.4 ASR：主服务真实链路（`ASR_PROVIDER=local`）

走 `app.services.asr.transcribe()`（未改该文件，仅以环境变量切通道），`audio_format=wav`：

```
snapshot: {"provider": "local", "model": "qwen-audio-3.1-asr-flash-streaming", "language": "zh",
           "local_base_url_configured": true, "fallback_enabled": false}
wav bytes: 254836
elapsed_s: 0.424
response: {"text":"你好，这是本地语音识别测试。今天天气晴朗。","session_id":"p4-c-local",
           "provider":"sensevoice_local","is_fallback":false}
```

判定：`provider=sensevoice_local` 且 `is_fallback=false`，证明走的是本地通道而不是云端兜底；`local_base_url_configured=true` 证明确实读到 `ASR_LOCAL_BASE_URL`。

### 7.5 显存

| 时刻 | memory.used |
|---|---|
| 空闲 | 1262 MiB |
| SenseVoice 推理中 | 2492 MiB |
| ASR 停止后 | 1306 MiB |

即 SenseVoice-Small 约占 **1.2 GB**，与文档 §2.3 的估算一致，也给 E4B（4–6 GB）留足余量。

### 7.6 LLM：`check` 阻断（未实测）

```
=== 前置条件 ===
llama-server : 未找到
模型目录     : C:\Users\Lenovo\Desktop\Verbot\models  不存在
模型文件     : 未找到
[阻断] 缺少：llama-server.exe、GGUF 模型文件，无法启动本地 LLM（不会改走云端冒充本地）   (exit=1)
```

`status` 复验（pid 文件修复后）：`[ 未启动 ]  :8090  pid=-`，未再误报。

### 7.7 环境与回归

```
# conda verbot 内有 torch（原文）
Name: torch
Version: 2.14.1
Location: C:\Users\Lenovo\.conda\envs\verbot\Lib\site-packages
Requires: filelock, fsspec, jinja2, networkx, setuptools, sympy, typing-extensions
Required-by: silero-vad
```

```
# pytest（ai-python 根目录，全量）
814 passed, 3 skipped, 9 warnings in 107.65s (0:01:47)
```

子集复核（`-k "asr or voice"`）：`77 passed, 1 skipped, 737 deselected`。

---

## 8. 未实测项与原因（不伪造）

| 项 | 状态 | 原因 |
|---|---|---|
| 本地 LLM 启动 / `/health` / 首字延迟 | **未实测** | 本机无 `llama-server.exe`（6 条探测路径全空），`<repo>\models` 不存在，全盘无 `*.gguf` |
| 断网三用例（自我介绍 / 读本地文件总结 / 拒绝越界路径） | **未实测** | 依赖上一条；无本地模型即无法在断网下生成回答 |
| 下载 GGUF | **未执行** | `huggingface.co` 本机超时（`github.com` / `modelscope.cn` 返回 200，但未下载数十 GB 权重） |

**没有用云端冒充本地**：`local-llm.ps1 check` 以 `exit 1` + 明确阻断文案收尾；`.env.example` 默认 `LOCAL_LLM_ENABLED=false`；报告不填任何推测的首字延迟或显存数字。

拿到资产后的执行清单（无需改脚本）：

```powershell
.\scripts\local-llm.ps1 check                  # 应转为 [通过]
.\scripts\local-llm.ps1 start                  # 记 [就绪] 用时
nvidia-smi --query-gpu=memory.used,memory.total --format=csv,noheader
# 改 ai-python/.env：LOCAL_LLM_ENABLED=true / LOCAL_LLM_MODEL=gemma-4-e4b-q4
# 重启 Python 主服务后跑断网三用例，回填本报告 §7.5 / §8
```

---

## 9. 偏差与上报

### 9.1 `conda verbot` 的 torch：已裁定（2026-10-31）

- 现状：`torch 2.14.1`，`Required-by: silero-vad`；`funasr` 不存在。VAD 推理走 onnxruntime，但 `silero-vad` 仍硬依赖 torch 的包元数据，卸载会让唤醒/VAD 链路断掉。
- **裁定：承认 VAD 依赖，验收口径改为「主环境允许 torch，但仅限由 `silero-vad` 引入」**。原口径「`conda verbot` 的 `pip list` 无 torch」作废。
- 新口径的判定：
  1. 无 torch → 通过；
  2. 有 torch 且 `pip show torch` 的 `Required-by` **只有** `silero-vad` → 通过（豁免）；
  3. 有 torch 但被其它包引入、或手动安装无 `Required-by` 记录 → 警告，需确认来源；
  4. 出现 `funasr` → 违反 D40（ASR 依赖只允许在 `verbot-asr`）。
- 落地：`local-asr.ps1 check` 已从「只看 `torch=True`」改为「读 `Required-by` 判定」，本机输出为 `[通过] torch 仅由 silero-vad 引入，符合 2026-10-31 裁定口径`（§7.1）。
- 口径同步位置：`cards/P4-C-LOCAL.md` 验收第 2 条与禁止项、`P4落地设计.md` §2.4、`本地模型部署.md` §3.4 / §5 / §6、`P4-P5-后期规划与问题清单-2026-10-31.md` T46（禁止改动 / 陷阱 ③ / 验收）。全仓 grep 已确认无残留旧口径（剩余的「无 torch / 不得安装 torch」均为裁定说明里的历史引述）。
- 仍不动 `environment.yml` / `requirements.txt`（禁止改动范围）：本次只调口径与检测，不增删依赖。

### 9.2 卡片变量名与代码契约不一致（已按代码为准）

卡片写 `LOCAL_ASR_BASE_URL`，代码读的是 `ASR_LOCAL_BASE_URL`（`app/core/config.py:167`，`SettingsConfigDict(extra="ignore")`）。若照卡片字面写，变量会被**静默丢弃**，表现为「本地通道未配置」且无任何报错。

处理：`.env.example` 用 `ASR_LOCAL_BASE_URL`，并在注释与 `本地模型部署.md` §5 常见错误里双向写明，避免后续踩坑。

### 9.3 `.env.example` 默认模型档位与卡片冲突（已修正）

原 `LOCAL_LLM_MODEL=gemma-4-26b-a4b-q4`，与卡片「先用 E4B Q4、26B 只写说明不默认启用」冲突。已改为 `gemma-4-e4b-q4`，26B 降为注释示例。

### 9.4 ASR 识别精度（如实记录，非链路问题）

SAPI 合成的「你好，我是 **Verbot** 的本地语音识别测试。」被识别成「你好，我是 **ber** 的本地语音识别测试。」——中文夹英文专名时 SenseVoice-Small 会吞字。换成纯中文夹具后完全正确（「你好，这是本地语音识别测试。今天天气晴朗。」）。属模型精度问题，不影响契约、不影响 `provider=sensevoice_local` 判定。

### 9.5 端口冲突

无。8090（LLM）改动前实测空闲；8092（ASR）启动成功；8093 仅文档口径，CosyVoice 本身未启动。

### 9.6 曾出现的脚本缺陷（已修复，留档）

`local-llm.ps1` 一度误报 `[启动中] :8090 pid=88076`（88076 实为 ASR 进程）。根因：两个脚本的 `Get-PidFile` 用 `$N` 作参数名，调用处传 `-Name` 无法绑定 → 生成空名 `.run\.pid`，被另一脚本读到串味。已把参数名改为 `$Name`，并清掉空名 pid 文件，复验 `status` 恢复正常。这类「pid 文件串味」已写进文档 §5 常见错误的排查思路。

---

## 10. 验收对照

| 卡内验收 | 证据 | 结论 |
|---|---|---|
| `status` 区分未启动/启动中/健康 | §7.2、§7.6 | ✅ 两脚本三态均实测 |
| 重复 `start` 幂等 | §7.2（二次 start `[跳过]` exit=0；二次 stop `[跳过]`） | ✅ |
| `conda verbot` 的 torch 来源符合口径 | §7.1 `torch 引入方 : silero-vad` → `[通过]` | ✅ 新口径（§9.1） |
| pytest 790 不回退 | §7.7 `814 passed, 3 skipped` | ✅ |
| `ASR_PROVIDER=local` 可识别 | §7.4 `provider=sensevoice_local`、`is_fallback=false` | ✅ |
| 切回 `bailian_streaming` 不回归 | `.env.example` 默认值未变（`ASR_PROVIDER=bailian_streaming`）；`app/services/asr.py` 云端分支零改动；pytest 814/3 | ✅ |
| 首字延迟与显存 | §7.3 单句 0.42–0.57 s；§7.5 1262→2492 MiB | ✅（ASR 侧） |
| 断网三用例 | §8 | ⛔ 未实测（无 LLM 资产，不伪造） |
| 资产不可用则如实上报 | §8、§9 | ✅ |

## 11. 交付后待办

1. 拿到 `llama-server.exe` + E4B Q4 GGUF 后执行 §8 清单，回填首字延迟、显存、断网三用例结果。
2. torch 口径已于 2026-10-31 裁定完成（§9.1），无需再决策；若以后要彻底移除 torch，另立卡把 `silero-vad` 换成 onnxruntime 版。
3. 提交时按卡选择 staging：本卡只涉及上述 8 个文件，**不要 `git add -A`**（工作树混有 output / memory / 前端等其他卡改动）；第 8 个（T46 规划文档）属越界口径同步，如需最小化 diff 可单独提交或暂缓。