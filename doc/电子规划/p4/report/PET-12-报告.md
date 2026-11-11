# PET-12 · 真实 ASR 端到端联调报告（AG-ASR-REAL）

- 仓库：`c:\Users\Lenovo\Desktop\Verbot` · Windows / PowerShell 5.1 · 时间 2026-11-08
- HEAD：`dde5507`（本卡未 commit / 未 push）
- 卡片：`doc/电子规划/p4/cards/PET-12-ASR-REAL.md`
- 结论速览：**通道 E1（云端 `bailian_streaming`，真实音频真实 HTTP 通过）**；
  AS-2 PASS、AS-3 PASS、AS-4 PASS（构造法）、AS-5 EMPTY-b PASS / EMPTY-a 文案不符；
  AS-1 的 C-1~C-5 固定脚本**未实测**（无音频注入手段，已做替代取证）。
  动作 7 实测 >20s → `RECOGNIZE_TIMEOUT_MS` 20_000 → **65_000**。
  动作 8 只改 1 行文案 `'按住说话'` → `'开始听写'`；交互语义未改（仍是点击切换）。

---

## 1 · 动作 0：环境与通道（原始值）

### 1.1 8000 端口与探活

```
LocalAddress LocalPort OwningProcess
127.0.0.1         8000         25420

Id          : 25420
ProcessName : python
Path        : E:\Anaconda\envs\verbot\python.exe

DOCS_STATUS=200
```

> 8000 是真实 FastAPI（Anaconda `verbot` 环境），**不是** PET-4 遗留 mock；未杀任何进程。

### 1.2 `.env` 三值与密钥存在性（不回显值）

```
ASR_PROVIDER=bailian_streaming
ASR_LOCAL_BASE_URL=http://127.0.0.1:10095
ASR_FALLBACK_ENABLED=false
```

密钥只判存在/长度（不读取、不回显）：

```
DASHSCOPE_API_KEY line=20 comment=False valueLen=0   # .env 键名在，值为空
JWT_SECRET       line=92 comment=False valueLen=0    # .env 键名在，值为空
INTERNAL_KEY     line=85 comment=False valueLen>0
DASHSCOPE_API_KEY ProcessLen=116 UserLen=116
JWT_SECRET      ProcessLen=64  UserLen=64
```

**重要事实（供后续 agent）**：`ai-python/.env` 里 `DASHSCOPE_API_KEY=` 与 `JWT_SECRET=` 是**空值**，
实际生效值来自 Windows **用户环境变量**（进程继承，长度 116 / 64，未回显）。
因此「五个键都存在」成立（键名在 `.env`，值在 OS 环境变量），云端可用。

### 1.3 本地通道状态 / 通道判决

```
LOCAL10095_HEALTH_ERROR=无法连接到远程服务器
（8092 无监听）
```

本地 SenseVoice（10095 / 8092）均未运行；按卡片判定为 **E1 云端可用**，直接走云端，
未起任何本地/mock 替身服务。

### 1.4 登录态

Edge 9224 停在 `http://localhost:5175/dashboard`，`verbot_token` 存在（长度 183，未回显），
页面 `visibilityState=visible`，`getUserMedia` / `MediaRecorder` 均可用（假麦克风已授权）。
8000 与 5175 的 JWT_SECRET 一致（用真实登录态打真实 ASR 接口返回 200，未出现 401/掉登录）。

---

## 2 · 动作 1：无替身基线（原始输出）

```powershell
Get-ChildItem -Recurse -Include *.ts,*.vue -Path frontend\src |
  Select-String -Pattern 'mock|fake|dummy|stub'
# FRONTEND_HITS=0

Get-ChildItem -Recurse -Include *.py -Path ai-python\app |
  Select-String -Pattern 'mock|fake|dummy|stub'
# AIPYTHON_HITS=0
```

两条均为 **0 命中**。本卡全部识别结果来自真实 `POST http://127.0.0.1:8000/api/v1/voice/asr`。

---

## 3 · AS-2：真实 wav 端到端（先跑，PASS）

真实音频：`.run/breeze_json.wav`（Breeze TTS 真实中文语音，24k 单声道 16bit，3.84s；
脚本 `breeze_probe2.py` 的文本为 **「你好呀，我是沃博特。今天想和你聊点什么？」**）。

请求（真实 HTTP + 真实 JWT，令牌不打印）：

```
REQ {"file": "breeze_json.wav", "bytes": 184364, "format": "wav", "sample_rate": 24000}
HTTP 200
ELAPSED_S 14.784
RESP {"text": "你好呀，我是沃伯特，今天想和你聊点什么？", "session_id": "pet12-real-http",
      "provider": "bailian_streaming", "is_fallback": false}
```

判定：**PASS**。语义与原文完全一致；仅专有词「沃博特」识别为「沃伯特」（1 字差，属正常声学歧义）。
本次由 **云端 `bailian_streaming`** 作答，`is_fallback=false`；14.78s 含云端冷启动。

补充：`verbot_2.mp3`（真实中文语音）以 `audio_format=mp3` 直打时被云端拒绝：

```
HTTP 502
RESP {"code":50001,"message":"dashscope ASR 参数或模型不可用（InvalidParameter）：Speech recognition has stopped。","data":null}
```

即云端当前型号不接受 mp3 容器；前端 Composer 提交的是 `blob_to_wav_16k_mono` 产出的 **wav**，
与可用的真实链路一致（本卡未改 `utils/audio.ts`）。

---

## 4 · AS-1：五句中文准确率（C-1~C-5）

**结论：未实测（需真实麦克风或 C-1~C-5 音频注入）。**
本机 Edge 的假麦克风只会产生测试音（非人声），无法说 C-1~C-5；仓库内也没有这 5 句的音频，
且本机无 ffmpeg、venv 无 mp3 解码库（`soundfile/librosa/torchaudio/pydub` 均未安装），
无法把已有 mp3 转成云端可接受的 wav。**因此不许对 C-1~C-5 编造准确率。**

已做的替代取证（真实音频 + 真实接口，非 mock）：

| 样本 | 真实原文（TTS 合成时已知） | 识别结果 | 判定 |
|---|---|---|---|
| `breeze_json.wav`（3.84s） | 你好呀，我是沃博特。今天想和你聊点什么？ | 你好呀，我是沃伯特，今天想和你聊点什么？ | 语义一致，1 字专有词偏差 |
| `pet12_60s.wav`（59.5s，同一音频重复至 59.5s） | 上述句子重复约 15.5 遍 | 基本逐句正确，个别处「今天想和你聊。」截断、结尾「你好呀。」 | 长音频可用；有少量截断 |

长音频请求：

```
REQ {"file": "pet12_60s.wav", "bytes": 2856044, "format": "wav", "sample_rate": 24000}
HTTP 200
ELAPSED_S 45.385
RESP {"text":"你好呀，我是沃伯特，今天想和你聊点什么？……","provider":"bailian_streaming","is_fallback":false}
```

（该长样本用于动作 7 的后端耗时判定，见 §7。）

---

## 5 · AS-3：60 秒自动停（PASS）

Edge 假麦克风连续测试音；点击麦克风后**不碰任何键**，页面内 250ms 轮询 DOM 文案/相位。

第一次：

```
CLICK                      0ms     rec=false  primary=按住说话  ghost=""
CHANGE                   253ms    rec=true   primary=停止并转写  ghost=正在听写… 说完再点一次麦克风结束，Esc 取消
CHANGE                 60347ms    rec=false  primary=识别中      ghost=识别中…
```

第二次（更细轮询）：

```
CLICK                      0ms     rec=false
CHANGE                   203ms    rec=true   ghost=正在听写…
CHANGE                 60345ms    rec=false  mic=正在识别语音 primary=识别中 ghost=识别中…
```

判定：**PASS**。自动停发生在点击后 **60.345s**（录音真正开始于 0.203s，录音时长 ≈60.142s），
落在 `60s ± 1s`。`auto_stop_timer` 生效，未被 `release()` 提前清掉。

---

## 6 · AS-4：IME 组合期 a/b（构造法 PASS，未改代码）

方法：使用 CDP `Input.imeSetComposition` + `Input.insertText` 在 Edge 里制造**真实渲染器组合态**
（不是手工 dispatch CompositionEvent）；识别回流用组件自身的 `insert_dictated()`（真实业务函数，
非 mock 服务）注入。字符经 PowerShell 5.1 控制台传输出现乱码，故以下用 **codepoint / 布尔**判定顺序。

IME-a（先上屏，识别后到）：

```
A_COMPOSING          domCp=[110,105,104,97,111]="nihao", modelCp=[], isComp=true, sel=[5,5]
A_COMMITTED          domCp/modelCp=上屏文字, sel=[3,3], isComp=false, pendingLen=0
A_AFTER_RECOGNITION  expect=true（= 上屏文字 + 听写文本 拼接）, sel=[12,12]
```

判定：**PASS**。组合期 `text` 模型未被写穿（保持空/拼音态），上屏后识别文本追加在**光标处（末尾）**。

IME-b（识别先到，组合态仍在）：

```
IME-b recognition while composing: domVal="nihao", model="", isComp=true, pending="听写测试文本"
IME-b after commit:               pending="", isComp=false, 结果=上屏文字+听写文本（顺序正确）
```

判定：**PASS**。识别文本进 `pending_dictation` 排队；`compositionend` 后**追加在上屏汉字之后**，
未插到拼音中间。

> 备注：若在渲染器没有真实组合态时**手工 dispatch `compositionend`**（非真实事件顺序），
> 会得到 `ni听写测试文本chao` 的错误顺序（Vue 组合守卫导致模型仍是拼音）。这是合成事件顺序问题，
> 不是真实输入法的事件顺序；以 `Input.imeSetComposition` 的真实组合事件为准 → PASS。
> 局限：无法人工验证微软拼音候选条视觉，候选条“不消失”以 `isComposing/事件与会话 DOM` 佐证。

**未触发 AS-4 修复**：`ComposerBar.vue` L552-L561 / L582-L595 未改。

---

## 7 · AS-5：空识别结果 a/b

### EMPTY-a：立刻再点（≤0.5s）

原始轨迹（在录音态确立后立刻停止，recAt=181ms，停止点击 182ms）：

```
STOP_CLICK   ms=182  rec=true   ghost=正在听写…
poll         ms=1322 rec=false  primary=识别中 ghost=识别中…
poll         ms=1387 rec=false  primary=按住说话 ghost=音频处理失败：无法解析录音，请重试
poll         ms=4387 rec=false  ghost=""  val=""
```

判定：**不通过（文案不符；但有提示、无文本插入）**。
预期的「没有录到声音，请再说一次」未出现；实际进入 `blob_to_wav_16k_mono` 解码失败分支，
提示「音频处理失败：无法解析录音，请重试」。

另发现一个边界事实：若两次点击间隔 **40ms**（第一次 `start()` 还在等 `getUserMedia`），
第二次点击时 `phase` 仍是 `idle`，会**重新起录**而不是停止：

```
click-start-then-stop@40ms  ms=45  mic=听写（右键打开语音页）
poll                        ms=197 rec=true mic=停止听写   # 仍在录音
...（持续到 9s 仍在 recording；随后人工点击才停止）
```

原因：`start()` 是异步的，`open_voice()` 在 `phase=idle` 时总是再次 `start_dictation()`，
`run_id` 递增使第一次的流作废。属「极快双击」边界，不属本卡允许的常规修复范围，登记上报。

### EMPTY-b：8 秒无语音（静默应无提示）

预置草稿 `草稿ABC`，光标 (4,4)；假麦克风录 8 秒后停止：

```
BEFORE   val="草稿ABC" sel=[4,4] ghost=""
CHANGE ms=8158   rec=false primary=识别中 ghost=识别中…
CHANGE ms=11622  rec=false mic=听写（右键打开语音页） ghost="" val="草稿ABC" sel=[4,4]
```

判定：**PASS**。回到 idle 且**无任何提示、无插入、光标未动、草稿未清**（`useDictation.ts` L291-L297 空文本静默分支）。

---

## 8 · 动作 7：超时口径判决（判 FAIL → 改 65_000）

实测 1：Edge 60s 录音，停止 → 界面行为：

```
CHANGE 60345ms  rec=false ghost=识别中…
CHANGE 80605ms  rec=false ghost=语音服务不可用   # 停止后 20.260s
CHANGE 83606ms  rec=false ghost=""               # 提示 3s 后自动清除
```

即前端在「停 → 20.26s」触发本地超时文案「语音服务不可用」，与 `RECOGNIZE_TIMEOUT_MS=20_000` 吻合。

实测 2：同一段 59.5s 真实中文 wav 直打后端（§4）：

```
HTTP 200   ELAPSED_S 45.385   provider=bailian_streaming
```

后端在 **45.385s** 才成功返回，远超前端 20s；说明 20s 会先放弃一个最终能成功的请求 → **判 FAIL**。

修法（按卡片动作 7，只改一个常量）：

```
改前 RECOGNIZE_TIMEOUT_MS = 20_000
改后 RECOGNIZE_TIMEOUT_MS = 65_000   （useDictation.ts L45）
```

未改 `with_timeout` 结构、未改 axios 60s（`api/voice.ts` L83）。65s 略大于 axios 60s，
让 axios 先超时、语义单一。

附带数值：60.0 秒整的 wav 会因后端时长校验 `60.0 秒 > 60 秒`（浮点边界）返回 **413**；
本次改用 59.5s 样本通过。`MAX_UPLOAD_BYTES(5MB)` 分支在 60s 满录下不可达
（16k×1ch×16bit×60s ≈ 1.83 MiB < 5 MiB；本卡未改常量）。

---

## 9 · 动作 8：点击语义确认 + 主键文案（唯一 1 行改动）

### 9.1 MIC-1~MIC-5（原始文案与轨迹）

| # | 取证 | 结果 |
|---|---|---|
| MIC-1 | `mic_title` / `mic_label` 原文 | `mic_title`=`听写：点一下开始，再点一下结束并转写；右键打开语音页`；`mic_label`：idle=`听写（右键打开语音页）`、recording=`停止听写`、uploading=`正在识别语音`。与行为一致 |
| MIC-2 | 点一下 | `rec=true`、`is-recording` 类生效、`primary=停止并转写`、ghost=`正在听写… 说完再点一次麦克风结束，Esc 取消` |
| MIC-3 | 再点一下 | `recording → uploading → idle`；**不自动发送**（文案回到主键态、URL 未变、无新消息）；假麦克风下识别为空故无文本，真实文本插入由 AS-2 直连 + IME 构造法覆盖 |
| MIC-4 | 录音中移出按钮再点 | `MIC4_CLICK_AFTER_MOUSEOUT` 后离开 recording 并回 idle —— 仍能停止，不依赖 mouseup 落点 |
| MIC-5 | 录音中按 Esc | Esc 后 **0ms** 即 `rec=false, mic=听写（右键打开语音页）, ghost=""`，`val=草稿XYZ`、`sel=[5,5]` 不变；未出现「识别中」，即 `cancel_dictation()`，不写 text、不上传 |

原始 MIC-4/5 片段：

```
MIC4_REC_2s:                    rec=true  mic=停止听写
MIC4_CLICK_AFTER_MOUSEOUT:      rec=true  (点击已产生，stop 异步)
MIC4_IDLE:                      rec=false mic=听写（右键打开语音页）
MIC5_REC_1.5s:                  rec=true  mic=停止听写
MIC5_ESC_IMMEDIATE(ms=0):       rec=false mic=听写（右键打开语音页） ghost=""
MIC5_ESC_2s:                    rec=false ghost="" val=草稿XYZ
```

### 9.2 唯一代码改动（1 行）

`frontend/src/components/workbench/ComposerBar.vue` L503：

```ts
// 改前
return '按住说话'
// 改后
return '开始听写'
```

`primary_label` 同时绑 `:aria-label` 与 `:title`，一处改动两处生效；模板未再单独改。
`primary_action()` / `open_voice()` 分支逻辑未动；**交互仍为「点击说话，再按一次结束」**，
未改成 pointerdown/pointerup 按压语义。

开工前快照 vs 改后快照的 diff（`git diff --no-index before.diff after.diff`）：

```
@@ -106,7 +106,7 @@
        : props.submit_label || '发送'
    }
 -  return '语音助手'
-+  return '按住说话'
++  return '开始听写'
 +})
```

即相对开工前工作区，**仅这一行字面量差异**（其余 396 行 diff 为开工前既有的未提交改动）。

### 9.3 文案校验（原始）

```
ANZHU_HITS=0              # Select-String -Pattern '按住' → 0
KAISHITINGXIE_HITS=1      # Select-String -Pattern '开始听写' → 1
TIMEOUT_VALUE=const RECOGNIZE_TIMEOUT_MS = 65_000
```

---

## 10 · 验收汇总

| # | 项 | 结果 |
|---|---|---|
| V-1 | 环境真实 | 8000=python(25420)、`/docs`=200、`ASR_PROVIDER=bailian_streaming`、响应 `provider=bailian_streaming` |
| V-2 | 无替身 | frontend 0 / ai-python 0 |
| V-3 | AS-2 | HTTP 200、14.784s、`你好呀，我是沃伯特，今天想和你聊点什么？`、`provider=bailian_streaming` |
| V-4 | AS-1 | C-1~C-5 **未实测**（无注入手段）；替代取证见 §4 |
| V-5 | AS-3 | 60.345s 自动停（录音时长 ≈60.142s）PASS |
| V-6 | AS-4 | IME-a / IME-b 构造法 PASS；未改 L552-L561 / L582-L595 |
| V-7 | AS-5 | EMPTY-a 有提示但文案不符（不通过）；EMPTY-b 静默 PASS |
| V-8 | 超时判决 | 实测 20.26s 超时 + 后端 45.385s → 改 65_000 |
| V-9 | 类型检查 | `npm run type-check` 退出码 0（vue-tsc --noEmit，无 error） |
| V-10 | 点击语义 | MIC-1~MIC-5 全 PASS（MIC-3 文本插入以直连+构造法佐证） |
| V-11 | 文案一处 | `'按住说话'→'开始听写'`，Select-String 0/1，diff-of-diffs 仅 1 行 |

### 类型检查原始输出

```
> verbot-frontend@0.1.0 type-check
> vue-tsc --noEmit
（无 error，Shell EXIT=0）
```

### 工作区与文件口径

- 本卡新增：`doc/电子规划/p4/report/PET-12-报告.md`（本文件）。
- 本卡修改：`frontend/src/components/workbench/ComposerBar.vue`（1 行文案）、
  `frontend/src/composables/useDictation.ts`（1 个常量 20_000→65_000）。
- **注意**：`useDictation.ts` 在仓库里是**未跟踪新文件（`??`）**（PET-4 产物、尚未提交），
  故 `git diff -- useDictation.ts` 为空；改动以 `Select-String` 行值取证：
  `const RECOGNIZE_TIMEOUT_MS = 65_000`。
- `git status --short` 中，本卡相关路径只有上述两项（ComposerBar 为既有 `M`，useDictation 为既有 `??`）；
  其余大量 `M/??/D` 均为**开工前已存在**的工作区状态，本卡未新增/未触碰其他文件。
- 临时探针脚本均写在 `C:\Users\Lenovo\AppData\Local\Temp\`，不在仓库内。

---

## 11 · 上报主控 / 遗留

1. **`.env` 密钥空值**：`ai-python/.env` 的 `DASHSCOPE_API_KEY=`、`JWT_SECRET=` 为空，
   实际值在 Windows 用户环境变量（进程继承）。后续 agent 若用 `.env` 解析会误判「缺 key」。
2. **云端不支持 mp3**：`audio_format=mp3` 直打 → 502 `InvalidParameter: Speech recognition has stopped`；
   前端走 wav 才正常。本卡未改任何格式分支。
3. **EMPTY-a 文案不符**：极短录音（≈0.18s）得到的是「音频处理失败：无法解析录音，请重试」，
   不是卡面要求的「没有录到声音，请再说一次」；且 40ms 二次点击会重新起录而非停止。
   若 PET-13 需要严格对齐卡面文案，应单独决策（本卡未改 `useDictation.ts` 的失败分支语义）。
4. **60.0s 整 413 边界**：后端 `len/(sr*2)` 浮点比较，60.0s 被判 `>60` 返回 413；
   59.5s 正常。前端满录 60s 的 16k wav 实际略低于 60s（定时器精度亦可能略短），风险低但需知晓。
5. **`MAX_UPLOAD_BYTES` 413 分支不可达**：60s×16k×16bit 单声道 ≈1.83 MiB < 5 MiB；
   属文档口径问题，交 PET-13 决定是否注释说明（本卡未改常量）。
6. **未实测项**：AS-1 的 C-1~C-5 固定脚本（无真实麦克风/音频注入）；
   AS-4 的真实微软拼音候选条视觉（仅以 CDP 真实组合事件 + 组件插入函数构造验证）。
7. **AS-1 后续补测（2026-11-08 22:01，主控派 AG-ASR-AS1 完成）**：见 `report/PET-12-AS1-补测报告.md`。用百炼 TTS `qwen-audio-3.1-tts-flash` 直接合成 16k 单声道 wav，补齐上一轮缺失的音频注入手段；C-1~C-5 每句两遍共 10 次真实请求，**10/10 HTTP 200**，逐条 `provider=bailian_streaming` / `is_fallback=false`，C-1~C-4 语义一致、C-5 两遍均 17 字 → **总判定通过**。口径限定：① 音源为**合成语音、非真人发声**；② 请求为直接 HTTP 调 8000 的 JSON `audio_base64`（后端 `VoiceAsrRequest` 的真实入参，非 multipart），**不含前端麦克风采集与 UI 链路**；③ 未起 mock / 替身服务、未改源码、未调 prompt 或采样率。本节**不改写** §10 V-4 与本节第 6 条的历史「未实测」结论，只建立索引以保留证据链。EMPTY-a 文案不符、AS-4 候选条视觉、413 边界等其它遗留项**仍未闭环**。
