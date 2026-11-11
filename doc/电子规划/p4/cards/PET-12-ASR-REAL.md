# PET-12 · 真实 ASR 端到端联调（补齐 PET-4 五项未实测）（AG-ASR-REAL）

- 依据：`doc/电子规划/p4/report/PET-4-报告.md` §5.0（mock 声明原文）、§5.8（五项未实测表）、
  §「按住说话」偏差段
- 仓库：`c:\Users\Lenovo\Desktop\Verbot`
- 前置事实（**先读，读错会白干一轮**）：
  1. **前端没有 mock**。`frontend/src` 与 `ai-python/app` 里 `mock|fake|dummy|stub` 均为 0 命中。
     PET-4 验收时那个 mock 是**临时在 8000 端口起的替身服务**，返回 `{"text":"听写测试文本","provider":"mock"}`，
     用后已杀。**本卡不允许再起任何替身服务**。
  2. 语音链路**直连 Python `:8000`，不经 Java 8082**（`api/voice.ts` L72-L78）。
  3. Composer 走的是**整段非流式**：`useDictation.ts` 只调 `POST /api/v1/voice/asr`；
     `Voice.vue` 里的 `ws://.../ws/voice_stream` 由 `streaming_enabled = ref(false)`（L73）默认关闭，
     **本卡不碰 `Voice.vue`，不复用 WS 通道**。
  4. `partial` 只是灰字提示，**不是真流式 ghost 文本**（`useDictation.ts` L14-L16 已自述）。
     本卡**不要求**实现流式，只要求把「整段」这条链路测实。
  5. **点击说话 = 目标语义（用户已裁决）**：麦克风键是 `@mousedown.prevent` + `@click="open_voice"`
     的**点击切换**（`ComposerBar.vue` L824-L833），点一下开始、再点一下结束并转写。
     用户裁决原话：「**点击说话，再按一次结束**」——即**保持现状语义**，**不是**要求改成按压。
     本卡唯一要动的是主键 `primary_label`（L503）在可听写状态下返回 `'按住说话'` 的**骗人文案**
     （点击实际是开始听写）。见动作 8。
- 可写路径：
  - `frontend/src/composables/useDictation.ts`
  - `frontend/src/components/workbench/ComposerBar.vue`
    - **动作 8**：仅 `primary_label` 的 `return '按住说话'` 一行改成 `'开始听写'`
    - **AS-4 实测失败时**：仅允许改组合期排队那两段
    - 除此之外一行不动
  - `doc/电子规划/p4/report/PET-12-报告.md`（新建）
- 禁止：
  - 改 `frontend/src/api/voice.ts`（PET-4 已确认无需改；401/超时口径都在这里，动了会牵连 `Voice.vue`）
  - 改 `frontend/src/utils/audio.ts`（采样率 / 上限 / 帧长是全仓共用常量）
  - 改 `ai-python/**`、`desktop/**`、`contracts/**`
  - 改 `frontend/src/views/Voice.vue`（那是 WS 流式链路，属另一张卡的边界）
  - 改任何 `cards/**` 与 `report/PET-1..PET-11` 报告的结论段
  - **起 mock / stub / 假 8000 服务，并据此声称「联调通过」**（本卡的全部意义就是替掉它）
  - 把 `MAX_UPLOAD_BYTES` / `MAX_RECORDING_MS` 调大或调小来「让测试通过」
  - **把麦克风键 / 主键改成 `pointerdown` 开始 + `pointerup` 结束的按压语义**（用户已裁决「点击说话，再按一次结束」，见动作 8）
  - 改 `primary_action()`（L476-L488）或 `open_voice()`（L598-L605）的分支逻辑（本卡只改返回文案，不动行为）
- 交付物：`doc/电子规划/p4/report/PET-12-报告.md`

## 现状（先核实，别按文档写）

| 位置 | 当前事实 | 与本卡的关系 |
|---|---|---|
| `api/voice.ts` L72-L78 | `PY_BASE_URL = VITE_PY_BASE_URL \|\| 'http://localhost:8000'`，独立 axios 客户端 | 通道口径，只读 |
| `api/voice.ts` L80-L85 | `timeout: 60000`（客户端级） | 与下一行的 20s 本地超时**不一致**，见动作 7 |
| `api/voice.ts` L87-L94 | 请求拦截器注入 `Bearer getToken()` | 未登录必 401，见动作 0 的登录前置 |
| `api/voice.ts` L96-L107 | 401 或业务码 `40101` → `clearToken()` | 出现 401 会把人踢下线，验收时注意别反复触发 |
| `api/voice.ts` L109-L113 | `recognizeSpeech` → `POST /api/v1/voice/asr` | 唯一被 `useDictation` 调用的接口 |
| `useDictation.ts` L45 | `RECOGNIZE_TIMEOUT_MS = 20_000` | **比 axios 的 60s 更早放弃**，是本卡重点疑点 |
| `useDictation.ts` L279-L289 | `with_timeout(recognizeSpeech(...), 20_000)` | 超时文案 = 「语音服务不可用」 |
| `useDictation.ts` L216-L220 | `auto_stop_timer = setTimeout(() => void stop(), MAX_RECORDING_MS)` | AS-3 要**真等 60s**，不许用改常量代替 |
| `useDictation.ts` L250-L253 | 空 Blob → `fail('没有录到声音，请再说一次')` | AS-6 的判据 |
| `useDictation.ts` L264-L267 | `wav.size > MAX_UPLOAD_BYTES` → 「超过上传上限」 | 60s × 16k × 16bit 单声道 ≈ **1.83 MiB < 5 MiB**，此分支**在满录时不可达**（静态结论，报告需写明） |
| `useDictation.ts` L291-L297 | 空文本静默 `return`（不插空串、不提示） | AS-5 的判据：**不许出现任何可见提示** |
| `utils/audio.ts` L17/L20/L23 | `TARGET_SAMPLE_RATE 16000` / `MAX_UPLOAD_BYTES 5MB` / `MAX_RECORDING_MS 60_000` | 常量口径，只读 |
| `ComposerBar.vue` L552-L561 | `insert_dictated()`：`is_composing` 为真时进 `pending_dictation` 队列 | AS-4 要真造组合态 |
| `ComposerBar.vue` L582-L595 | `compositionstart` 置位 / `compositionend` 先 `ime.on_composition_end()` 再落地队列 | 顺序不能反，反了会吞回车 |
| `ComposerBar.vue` L567-L580 | `apply_dictation()` 有选区替换、无选区插光标、`nextTick` 回填光标 | AS-7（插入位置）的判据 |
| `ComposerBar.vue` L824-L833 | 麦克风键：`@mousedown.prevent` + `@click="open_voice"` + `@contextmenu.prevent="open_voice_page"`；`mic_title`（L550）= 「听写：点一下开始，再点一下结束并转写」 | **已符合用户裁决**（点击说话），只读 |
| `ComposerBar.vue` L598-L605 | `open_voice()`：`recording → stop_dictation()` / `uploading → return` / `else start_dictation()` | **点击切换的实现本体**，不许动 |
| `ComposerBar.vue` L494-L504 | `primary_label` 末行 `return '按住说话'`（该键点击实际走 `open_voice()` 开始听写） | ⚠️ **唯一要改的骗人文案**，见动作 8 |
| `ai-python/app/services/asr.py` L12-L23 | 云端 = `dashscope.audio.asr.Recognition` + `qwen-audio-3.1-asr-flash-streaming`；本地 = SenseVoice 独立服务；`asr_provider` / `asr_fallback_enabled` 控切换 | 报告必须写清**谁答的** |
| `ai-python/app/core/config.py` L97 / L185 / L359-L367 | `asr_provider ∈ {"bailian_streaming","local"}`、`asr_local_base_url`、`require_dashscope_key()` 缺 key 直接抛可读错误 | 动作 0 的环境矩阵 |

## 动作

### 0. 起真服务（**没验完这步不许进 AS-x**）

```powershell
# 0-1 端口占用：谁占着 8000
Get-NetTCPConnection -LocalPort 8000 -State Listen -ErrorAction SilentlyContinue |
  Select-Object LocalAddress,LocalPort,OwningProcess
# 期望：要么空，要么是一条 python 进程；若是 PET-4 遗留的 mock 进程 → 立即 Stop-Process -Id <pid> -Force 并记录 pid
```

```powershell
# 0-2 起服务（在 ai-python 下；用已有 venv）
cd ai-python
Get-Content .env -ErrorAction SilentlyContinue | Select-String 'ASR_PROVIDER|ASR_LOCAL_BASE_URL|ASR_FALLBACK_ENABLED'
# 记下三值；.env 不存在则看 .env.example 的默认（provider 默认 bailian_streaming，local_base_url 默认空）
```

启动后**必须**在日志里确认通道：

```powershell
# 0-3 探活 + 确认 provider（voice.py L142-L155 是这三个路由）
curl.exe -s -o NUL -w "%{http_code}" http://localhost:8000/docs
# 期望 200
```

三档环境，**取决于实测，不许猜**：

| 环境 | 判据 | 处理 |
|---|---|---|
| E1 云端可用 | `asr_provider=bailian_streaming` 且 `DASHSCOPE_API_KEY` 非空 | 直接测，报告写 `provider=bailian_streaming` |
| E2 云端不可用、本地可用 | 缺 key 或云端 401/超时 → 先 `.\scripts\local-asr.ps1 status`（本地 SenseVoice 服务，端口 **8092**，契约 `POST /v1/audio/transcriptions`），`start` 起来后再切 `ASR_PROVIDER=local` + `ASR_LOCAL_BASE_URL=http://127.0.0.1:8092` | 改的是 `ai-python/.env`（**属配置不属源码**，允许），报告写 `provider=sensevoice_local` 并注明降级原因 |
| E3 两者皆不可用 | 本地服务也没起 | **如实写「环境不可达、五项仍未实测」**，停手上报，**禁止起 mock**

登录前置（否则 L96-L107 的 401 会清 token）：

```powershell
# 0-4 用 demo 账号登录，确认 localStorage 里有 token 后，再进 Composer 听写
#     登录：VerbotDemo2026! ；前端 http://localhost:5175
```

> 若 8000 与 5175 的 **JWT_SECRET 不一致**，表现是「识别必 401、且登录态被清」。
> 遇到就先去对齐 `JWT_SECRET`（两侧 .env），**不要**去改 `api/voice.ts` 绕开。

### 1. 基线取证（改造前，先留证据）

```powershell
Get-ChildItem -Recurse -Include *.ts,*.vue -Path frontend\src |
  Select-String -Pattern 'mock|fake|dummy|stub' | Select-Object -First 20
# 期望：0 行。若命中 → 报告如实列出，说明前端存在替身（与 PET-4 结论冲突，需上报）

Get-ChildItem -Recurse -Include *.py -Path ai-python\app |
  Select-String -Pattern 'mock|fake|dummy|stub' | Select-Object -First 20
# 期望：0 行
```

> **PowerShell 5.1 陷阱**：`Select-String -Path 'a\**\*.ts'` **不递归**且会静默少扫，
> 必须用上面 `Get-ChildItem -Recurse -Include | Select-String`。

### 2. AS-2 真实 wav 端到端（先跑这条，它最快暴露环境问题）

1. 打开一个会话，进入 Composer；
2. 点麦克风 → 正常音量说一句中文（3-6 秒）→ 再点麦克风；
3. 记录：`phase` 轨迹（`recording → uploading → idle`）、从点停到文字出现**秒表读数**、
   输入框最终文本、后端日志里那一次请求的 `provider` 字段与耗时。

```powershell
# 对照：直接对接口打一次（用同一段音频）以区分「前端问题」还是「后端问题」
# 音频可由 NAS/录音机准备 16k 单声道 wav；或从浏览器 DevTools Network 里把那次 asr 请求的 payload 导出
# 期望响应形如 {"text":"…","provider":"bailian_streaming|sensevoice_local","duration_ms":…}
```

**判定**：文字与所说内容语义一致（允许少量标点差异）→ PASS；空文本 / 乱码 / 报错 → FAIL 并贴原文。

### 3. AS-1 中文识别准确率（PET-4 §5.8 第 1 项）

固定 5 句**可核对脚本**，每句念两遍，逐句记「原文 / 识别结果 / 字错率感受」：

| 句号 | 脚本 | 通过线（自己定，写进报告） |
|---|---|---|
| C-1 | 帮我把今天的会议纪要整理成三条要点 | 语义完全一致 |
| C-2 | 打开设置里的语音唤醒开关 | 专有词「语音唤醒」不得错 |
| C-3 | 这个任务的截止时间是十一月七号下午三点 | 数字/时间不得错 |
| C-4 | 把光标移到第二段末尾再插入这句话 | 方位词不得错 |
| C-5 | 嗯…那个…我想想，然后再说一遍刚才的内容 | 允许口语词丢失，但不得整句丢 |

**通过线**：C-1~C-4 全部语义一致、C-5 至少出 10 字；
**不通过时**：报告只写事实（哪句错、错成什么），**不许**调 prompt / 采样率 / 前端预处理去「刷准确率」——那会污染后续基线。

### 4. AS-3 60 秒自动停（PET-4 §5.8 第 2 项）

**必须真等满 60s**，不许改常量缩短：

1. 点麦克风开始，持续说话/保持有声（避免静音被判空）；
2. 秒表起，**中途不碰任何键**；
3. 到 60s 时观察：是否**自动**离开 `recording`、是否自动转写、灰字是否从「正在听写…」变成「识别中…」。

判据：`60s ± 1s` 内自动停 → PASS；>62s 仍显示「正在听写…」→ FAIL（`auto_stop_timer` 未生效或被 `release()` 提前清掉）。
附证：录屏 10 秒（跨 55s→65s 那一段）或两张带系统时间的截图。

### 5. AS-4 IME 组合期插入（PET-4 §5.8 第 3 项）

用**真实中文输入法**（微软拼音）制造组合态，两条路径都要测：

| 编号 | 步骤 | 通过标准 |
|---|---|---|
| IME-a | 先在输入框打 `nihao` 让候选条出现（**不按空格**）→ 此时点麦克风开始听写 → 说一句 → 停 → 在识别返回前按空格上屏 | 组合期**不被打断**：候选条不消失、`text` 不被写穿、上屏的仍是「你好」 |
| IME-b | 同上，但**识别先返回、组合态还在**（说完立刻停，趁识别中继续打拼音） | 识别文本进 `pending_dictation` 排队；`compositionend` 后**追加在**上屏汉字之后，不插到拼音中间 |

判据：两条都满足 → PASS；IME-a 出现拼音被吞 / IME-b 出现「汉字在识别文本前面被挤掉」→ FAIL，
**只允许改 `ComposerBar.vue` L552-L561 与 L582-L595 这两段**，改法限于「队列合并顺序」，
不许改 `ime.on_composition_end()` 的调用位置。

### 6. AS-5 空识别结果（PET-4 §5.8 第 4 项）

两条都要，判据不同：

| 编号 | 操作 | 通过标准 |
|---|---|---|
| EMPTY-a | 点麦克风 → 立刻（≤0.5s）再点 → 拿不到有效音频 | 出 inline 提示「没有录到声音，请再说一次」，**不插任何文本** |
| EMPTY-b | 静音环境录 8 秒（不说话）→ 停 | 后端返回空/空白文本 → **静默回到 idle**：无提示、无插入、光标不动、草稿不清 |

判据：EMPTY-a 必须有提示（静音被上传是用户的错，要给反馈）；EMPTY-b 必须**无提示**（`useDictation.ts` L291-L297）。
两者混淆（都提示 / 都不提示）→ FAIL，贴原始 `phase`、`error.value`、输入框内容。

### 7. 超时口径核对（本卡新发现的疑点，必须给出判决）

现状是两个超时打架：axios 允许 **60s**（`api/voice.ts` L83），本地 `with_timeout` 只给 **20s**（`useDictation.ts` L45）。
对 60s 长录音 + 冷启动的 DashScope，20s 很可能先触发，用户看到「语音服务不可用」而实际后端还在跑。

实测法：

1. 录满 60s（同 AS-3）→ 停 → 秒表记「停 → 文字出现」的实际耗时；
2. 若实测 >20s 且界面显示「语音服务不可用」而后端日志随后成功 → **判 FAIL**；
3. 判决与修法：
   - 改 `RECOGNIZE_TIMEOUT_MS` 至 **65_000**（略大于 axios 的 60s，让 axios 先超时，语义单一）；
   - **只改这一个常量**，不许改 `with_timeout` 结构、不许改 axios 超时；
   - 报告写「改前 20_000 / 改后 65_000 / 触发时的实测耗时」。
4. 若实测从未 >20s，**保持 20_000 不动**，并在报告写「当前链路 <20s，20s 余量充足，本项不改」。

### 8. 点击语义确认 + 主键文案修正（**用户已裁决，禁止改成按压**）

> 用户裁决原话：「**点击说话，再按一次结束**」。
> 即**现状语义就是目标语义**，本动作**不新增任何交互**，只做「取证 + 修一处骗人的 aria-label」。

**8.1 取证（不改代码，只贴原文与实测）**

| # | 取证点 | 期望 |
|---|---|---|
| MIC-1 | `mic_title`（L550）/ `mic_label`（L545-L549）原文 | 文案里写的是「点一下开始，再点一下结束并转写」——**与行为一致** |
| MIC-2 | 点一下麦克风 | `dictation_phase` 变 `recording`、按钮出现 `is-recording`、灰字「正在听写…」 |
| MIC-3 | 再点一下 | `recording → uploading → idle`，识别文本落进输入框，**不自动发送** |
| MIC-4 | 录音中把鼠标**移出按钮**再点 | 仍能停止（证明不依赖 `mouseup` 落点，即点击语义成立） |
| MIC-5 | 录音中按 `Esc`（L443-L448） | `cancel_dictation()`，**不写 `text`、不上传**，回到 `idle` |

**8.2 唯一允许的改动（1 行）**

`ComposerBar.vue` L503：

```ts
// 改前
return '按住说话'
// 改后
return '开始听写'
```

- 只改**返回值字面量**：不改 `primary_label` 的分支顺序、不加参数、不引入 i18n key；
- `primary_label` 同时绑 `:aria-label`（L852）与 `:title`（L853），改一处两处同时生效，**不要**再单独改模板；
- 其他 label（`'停止并转写'` / `'识别中'` / 发送相关）**一律不动**。

**8.3 为什么这是 bug 而不是「设计」**

`primary_action()`（L476-L488）在「无文字 + 非 `can_stop`」时走 `open_voice()` → 点一下是**开始**听写，
但 label 写「按住说话」→ 屏幕阅读器与悬浮提示都在描述一个**不存在的**交互（用户按住会以为没反应，实际已在录音）。

**8.4 为什么不改（写进报告，防止后续 agent「顺手优化」）**

- 现状是 `@mousedown.prevent`（保焦点，主键 L854 同样）+ `@click` 切换；
- 改按压必须处理 `pointercancel`、移出按钮松手、键鼠混用、触屏长按选中文本 —— 属**新功能**，不是修 bug；
- **用户已明确裁决为点击语义**，改成按压即违背需求。

## 验收（贴原始输出，不许只写「已通过」）

| # | 项 | 命令 / 操作 | 通过标准 |
|---|---|---|---|
| V-1 | 环境真实 | 动作 0 的三条命令输出 | 8000 是 python 进程、`/docs` 200、`.env` 三值已贴、**日志里 `provider` 明确** |
| V-2 | 无替身 | 动作 1 两条 grep | 均为 0 行（或如实列出命中） |
| V-3 | AS-2 | 一次真实录音 → 文字 | 语义一致；贴 `provider` 与耗时 |
| V-4 | AS-1 | C-1~C-5 表格 | 逐句「原文 / 结果」 |
| V-5 | AS-3 | 60s 实测 | `60s ± 1s` 自动停；贴时间证据 |
| V-6 | AS-4 | IME-a / IME-b | 两条均 PASS；贴前后输入框内容 |
| V-7 | AS-5 | EMPTY-a / EMPTY-b | 一个必提示、一个必静默 |
| V-8 | 超时判决 | AS-3 的耗时 + 动作 7 | 明确「改 / 不改」及数值 |
| V-9 | 类型检查 | `cd frontend; npm run type-check` | 0 error（若动过 `useDictation.ts` 必跑） |
| V-10 | 点击语义 | 动作 8 的 MIC-1~MIC-5 | 五条全 PASS；贴 `mic_title` / `mic_label` 原文与 `phase` 轨迹 |
| V-11 | 文案只改一处 | 见下方 V-10/V-11 补充命令 | `ComposerBar.vue` 只有 1 行差异，且是 `'按住说话'`→`'开始听写'` |

```powershell
# V-9 补充：若改过 useDictation.ts，确认只动了这一个数值
git diff --stat frontend/src/composables/useDictation.ts frontend/src/components/workbench/ComposerBar.vue

# V-10 补充：主键文案不再出现「按住」
Select-String -Path frontend\src\components\workbench\ComposerBar.vue -Pattern '按住'
# 期望：0 命中；同时 '开始听写' 命中 1 次

# V-11 补充：ComposerBar 只允许「动作 8 文案 1 行」与「AS-4 失败时的组合期排队段」两类差异
git diff -- frontend/src/components/workbench/ComposerBar.vue
# 期望：未触发 AS-4 修复时 → 恰好 1 hunk、1 行增 1 行删
```

## 上报（停手，不要自作主张）

必须写进 `report/PET-12-报告.md` 的收尾段：

1. **本次用的是哪个通道**（E1 云端 / E2 本地降级 / E3 不可达），以及 `provider` 原始值；
2. 五项未实测逐项结论：`通过` / `不通过（贴事实）` / `仍不可测（贴原因）`——
   **E3 情况必须写「五项仍未实测」，不许拿代码级推断冒充实测**；
3. 动作 7 的判决（改 65_000？不改？）与依据数值；
4. **点击语义确认**：用户已裁决「点击说话，再按一次结束」→ 交互**未改**（现状即目标）；只把 `primary_label` 的 `'按住说话'` 改为 `'开始听写'`，并贴 `git diff` 证明只有 1 行；MIC-1~MIC-5 逐条结果；
5. 若发现 `api/voice.ts` / `utils/audio.ts` 存在必须改的点 → **不要在卡内改**，写进「上报主控」；
6. 遗留：`MAX_UPLOAD_BYTES` 413 分支在 60s 满录下不可达（≈1.83 MiB < 5 MiB）——属**文档口径问题**，交 PET-13 决定是否在注释里注明，本卡不动常量。