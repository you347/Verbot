# PET-4 报告 · Composer 内联听写（AG-PET-DICTATION）

> 作业书：`doc/电子规划/p4/cards/PET-4-DICTATION.md`
> 契约真源：`doc/电子规划/agent-system-design-review.md` §9.1–§9.4 / §10.5 / §11；`doc/电子规划/p4/悬浮助手-升级设计.md` §9
> 完成时间：2026-11-04 · 环境 Windows + PowerShell · 前端 `localhost:5175`（`npm run dev`）· `ai-python` 8000（验收期间用本地 mock ASR 替身，见 §5.0）

---

## 0 · 一句话结论

Composer 输入框已支持「点麦克风 → 说话 → 点停止 → 文字落到光标处」：**有选区替换选区、无选区插入光标处**，`text.value` 整体赋回后 `setSelectionRange` 定位光标，**不自动发送、不跳页、不清草稿**；`type-check` / `build` 双 0 退出，浏览器实测插入、替换、Esc 取消、三类失败复位、右键 `/voice` 无回归全部通过。

两条铁律的实证结论：

1. **输入框不死锁**：所有验收快照里 `textarea.disabled === false`，`phase` 任何失败路径都复位 `idle`（`useDictation.ts:149-154`），没有一次停在 `uploading`；识别请求另有 20s 本地超时兜底（`useDictation.ts:45`）。
2. **绝不自动发送**：插入前后消息条数 `msgs: 1 → 1`，URL 恒为 `/chat/f21d37e8-035f-4393-aab2-6ad079c3ccb9`，`submit()` 未被调用（`ComposerBar.vue:467-474` 全文未改动）。

**如实声明**：插入链路 / 选区替换 / `/voice` 录音三项是用**本地 mock ASR（固定返回「听写测试文本」）**验证的，**不是真实语音识别结果**；真实 ASR 的中文识别质量、60s 自动停、IME 组合期插入三项**未实测**（仅代码级确认，见 §5.8）。本机 8000 在验收前即为 DOWN，mock 用后已杀，环境已复原。

---

## 1 · 交付清单

| 路径 | 类型 | 状态 |
|---|---|---|
| `frontend/src/composables/useDictation.ts` | 新建（332 行） | 听写状态机：采集复用 `utils/audio.ts`、四类失败统一复位、20s 超时兜底、`run_id` 竞态防护、卸载自动释放麦克风 |
| `frontend/src/components/workbench/ComposerBar.vue` | 修改 | `open_voice()` 改调 `dictation.start()`；插入光标处 / 替换选区；ghost 灰字；IME 组合期排队；3s 错误提示；右键保留 `/voice` |
| `frontend/src/api/voice.ts` | **未改动** | `wav` 已在 `VoiceAudioFormat` 联合类型内、`session_id` 已可选，**无需追加 export**（动作 9 的 90% 情况命中） |

`git diff --stat` 本卡规模：

```
warning: in the working copy of 'frontend/src/components/workbench/ComposerBar.vue', LF will be replaced by CRLF the next time Git touches it
 frontend/src/components/workbench/ComposerBar.vue | 239 ++++++++++++++++++++--
 1 file changed, 223 insertions(+), 16 deletions(-)
```

**未触碰**：`frontend/src/api/voice.ts`、`frontend/src/utils/audio.ts`、`frontend/package.json`、`frontend/src/views/Voice.vue`、`frontend/src/router/index.ts`、`frontend/src/components/AppLayout.vue`、`desktop/**`、`MAX_HEIGHT_PX`（`ComposerBar.vue:618`）、`DRAFT_KEY`（`:635`）。

> ⚠️ `ComposerBar.vue` 的 `M` 状态里混有**别卡的改动**（P4.5 §8.3 的 `locked_agent` / `locked_workspace`，见 `:771-791`），不是本卡写的；本卡只对听写相关行负责。`git status --short` 中 `AppLayout.vue`（PET-3）、`router/index.ts`（PET-2）的 `M` 亦属前序他卡。

---

## 2 · 【动作】10 条逐条结果

| # | 动作 | 结果 | 证据 |
|---|---|---|---|
| 1 | `useDictation.ts`：`phase/partial/error` + `start/stop/cancel`，不做全局单例 | ✅ 另附 `is_active` 计算属性；每次 `useDictation()` 独立持有 `run_id` / `stream` / `recorder` | `useDictation.ts:113-125`、`:331` |
| 2 | 复用 `utils/audio.ts` 采集链路 + `MAX_RECORDING_MS` 自动 stop | ✅ `getUserMedia({audio:{channelCount:1,echoCancellation,noiseSuppression}})` → `MediaRecorder` → `blob_to_wav_16k_mono` → `encode_base64`；到点 `setTimeout(() => void stop(), MAX_RECORDING_MS)`，未重写 60000 | `useDictation.ts:174-176`、`:218-221`、`:258`、`:272` |
| 3 | `open_voice()` 改调 `dictation.start()`；右键保留 `/voice` | ✅ 左键 recording→`stop()` / uploading→忽略 / idle→`start()`；右键 `@contextmenu.prevent="open_voice_page"` 仍 `router.push('/voice')` | `ComposerBar.vue:598-610`、`:824-832` |
| 4 | `primary_action()` 不动；`primary_label` 三态 | ✅ `primary_action()` 保持 `can_stop > 有字发送 > open_voice()`；`primary_label` 依次 `can_stop → recording '停止并转写' → uploading '识别中' → 有字发送 → 无字 '按住说话'` | `ComposerBar.vue:477-488`、`:494-504` |
| 5 | 有选区替换、无选区插光标处；`text.value` 赋回 + `setSelectionRange` | ✅ 见 §5.2 / §5.3 实测 | `ComposerBar.vue:567-580` |
| 6 | ghost text 只渲染 `partial`，绝不写 `text.value`；Esc 清空 | ✅ 模板独立 `<p class="composer__ghost">`，`pointer-events:none`；Esc 分支先于菜单处理，`cancel_dictation()` 清 `partial` | `ComposerBar.vue:444-448`、`:747-748`、`:1086-1099` |
| 7 | `compositionstart/end` 期间禁止写 `text.value`，结束后再插 | ✅ 组合期结果进 `pending_dictation`，`compositionend` 后 `apply_dictation()` 落地；`useImeEnter` 未改 | `ComposerBar.vue:514-516`、`:553-561`、`:583-595` |
| 8 | 四类失败一律回 `idle`、不停 `uploading`、`textarea.disabled` 全程 false | ✅ 失败统一走 `fail()`（写文案 → 置 `error` 相 → **立即** `idle`）；空结果 `if (!text) return` 静默；实测 `disabled:false` 恒成立 | `useDictation.ts:149-154`、`:251-254`、`:292-298`、`:299-302`；§5.5 |
| 9 | 插入后调一次 `auto_resize()` | ✅ 在 `nextTick` 内 `setSelectionRange` 之后调用，长文本高度即时更新 | `ComposerBar.vue:574-579`、`:624-630` |
| 10 | 不弹 `alert` / `confirm`，错误用轻量 inline 提示 | ✅ 全卡 0 处 `alert/confirm`；错误走 `dictation_error` → 红字 ghost，3s 自动消失 | `ComposerBar.vue:527-542`、`:748` |

补充说明：

- 错误提示的 **3s 自动消失**落在 `ComposerBar.vue:527-542`（`watch(dictation_error)` + `setTimeout(3000)`），composable 不驻留 `error` 相，因此卸载时只需清这一个定时器。
- 动作 2 的 `audio` 约束比卡里写的 `{audio:true}` 更严（单声道 + 回声消除 + 降噪），仍符合「16kHz 单声道」的最终产物要求（降混在 `blob_to_wav_16k_mono` 内完成）。

---

## 3 · `useDictation` 对外 API

```ts
export type DictationPhase = 'idle' | 'recording' | 'uploading' | 'error'

export interface DictationOptions {
  language?: string                 // 默认 'zh'
  on_final?: (text: string) => void // 手动停录与 60s 自动停录共用这一条出口
}

export function useDictation(options?: DictationOptions): {
  phase: Ref<DictationPhase>        // 'error' 只是瞬时相，失败终态一律回 'idle'
  partial: Ref<string>              // 灰字状态提示（不是流式转写文本）
  error: Ref<string>                // 轻量 inline 文案，由 ComposerBar 负责 3s 清空
  is_active: ComputedRef<boolean>   // recording || uploading
  start: () => Promise<void>        // 不抛异常：失败写 error 并回 idle
  stop: () => Promise<void>         // 停止并转写；任何失败都回 idle
  cancel: () => void                // 停表 + 放麦克风 + 清 partial/error，不产生文本
}
```

行为约束（与卡对齐）：

- **不设全局单例**：模块作用域不缓存返回值，每个 Composer 实例各建一份（`useDictation.ts:108-113` 注释已写明原因：避免两个输入条抢麦克风与相位）。
- **竞态防护**：`run_id` 递增，旧轮次的 `getUserMedia` / 解码 / 识别回调落地时直接 `return`（`useDictation.ts:125`、`:178`、`:250`、`:291`、`:300`）。
- **卸载自动释放**：`onScopeDispose(() => cancel())`（`:327-329`），避免麦克风指示灯长亮。
- **`partial` 的语义限制**：`recognizeSpeech` 是整段非流式接口，`partial` 只承载「正在听写… / 识别中…」，**不是真正的流式 ghost 文本**（`:14-16` 已登记，需等后端流式 ASR）。

---

## 4 · `invoke` 与 `recognizeSpeech` 最终调用参数

### 4.1 `recognizeSpeech`（`frontend/src/api/voice.ts:…`，函数签名未改）

调用点：`useDictation.ts:281-290`

```ts
const response = await with_timeout(
  recognizeSpeech({
    audio_base64: base64,              // string，WAV 整段的 base64（无 data: 前缀）
    audio_format: 'wav',               // 'wav'，与 blob_to_wav_16k_mono 产物一致
    sample_rate: TARGET_SAMPLE_RATE,   // number，单位 Hz，值 16000
    language: options.language ?? 'zh',// string | null，默认 'zh'
    session_id: new_session_id()       // string | null，crypto.randomUUID()（非路由 session id）
  }),
  RECOGNIZE_TIMEOUT_MS                 // number，单位 ms，值 20000（本地超时兜底）
)
```

| 字段 | 类型 | 单位 / 取值 | 来源 |
|---|---|---|---|
| `audio_base64` | string | base64 编码的 WAV(PCM16) 整段字节 | `encode_base64(wav)`（`utils/audio.ts:26`） |
| `audio_format` | `'wav'` | — | 卡动作 2 指定 |
| `sample_rate` | number | **Hz**，`16000` | `TARGET_SAMPLE_RATE`（`utils/audio.ts:17`） |
| `language` | string | `'zh'` | `DictationOptions.language` 默认值 |
| `session_id` | string | `crypto.randomUUID()`，一次识别一个 | `useDictation.ts:73-76`、`:287` |
| 请求体上限 | — | **5 MiB**，超限提前失败不发出请求 | `MAX_UPLOAD_BYTES`（`utils/audio.ts:20`）、`useDictation.ts:265-268` |

> **与卡的一处偏差（登记）**：卡动作 2 写 `session_id: <当前会话 id，若有>`，实现用的是**每次识别新生成的 UUID**（与 `views/Voice.vue` 同口径），composable 不感知路由 `session_id`。若后续要求把听写与聊天会话关联，需要由 ComposerBar 注入当前会话 id —— 属后续卡，不在本卡范围。

### 4.2 `invoke`（Tauri 命令）

**本卡没有任何 `invoke` 调用。** 听写走浏览器直连 HTTP（`api/voice.ts` 里的独立 `voiceClient` → `VITE_PY_BASE_URL || http://localhost:8000`），不经过 Tauri 壳，也不经过 Java 8082（ADR §5 铁律 2「实时链路不绕 Java」）。

### 4.3 后端 `wav` 支持

本卡未改后端。前序已核查：`ai-python/app/services/asr.py:181-185` 对 `wav` 原样透传，`:224` 的 `if payload.audio_format in ("pcm","wav") and payload.sample_rate` 分支存在，故**「wav 支持存疑」的上报条件未触发**。本报告不据此声称端到端联调通过（本次端到端用的是 mock）。

---

## 5 · 验收原始输出

### 5.0 环境与验前状态

```
5175=True 8082=True   # 前端 5175 / Java 8082 在跑
8000: DOWN            # 本机真实 Python ASR 未起（「语音服务不可用」用例即在此状态下取证）
8000: mock            # 随后为插入链路临时起本地 mock，任取 POST 固定返回
                      # {"text":"听写测试文本","provider":"mock","is_fallback":false}
```

mock 验收结束后已 `Stop-Process -Id 125336 -Force` 杀掉并复核 `8000_AFTER_KILL=False`，环境复原为 8000 DOWN。
**因此 §5.2 / §5.3 / §5.6 的识别文本是 mock 固定值，不是真实识别结果。**

> 自动验收过程说明：浏览器标签页中途失去前台，导致 `viewport: 0x0`、`visibilityState:"hidden"`、所有 ref 变 `(offscreen)`；`browser_tabs activate` 无效，最终 `browser_navigate` 到同一 URL 恢复 `777x833 visible` 后重跑（ref 全部重置，麦克风从 `e175` 变为 `e14`）。另 `browser_evaluate` 偶发返回 `undefined`（4 次），换更小的脚本重试即可，snapshot 结果一致。

### 5.1 静态检查

```
npm run type-check  →  TYPECHECK_EXIT=0
npm run build       →  ✓ built in 19.14s  /  BUILD_EXIT=0
```

（`package.json:11` `"type-check": "vue-tsc --noEmit"`、`:9` `"build": "vue-tsc --noEmit && vite build"`）

### 5.2 光标中段插入（含「消息未发出」前后对比）

初始输入 `ABCX`，程序化把光标放到 1 号位（`textarea.focus(); setSelectionRange(1,1)`）：

```
BEFORE  {"value":"ABCX","sel":1,"selEnd":1,"active":"TEXTAREA","msgs":1,"url":"http://localhost:5175/chat/f21d37e8-035f-4393-aab2-6ad079c3ccb9"}
点击麦克风后  {"value":"ABCX","sel":1,"ghost":"正在听写…","disabled":false}
按钮文案      snapshot: "停止听写" / "停止并转写"
再次点击麦克风（停止）后
AFTER   {"value":"A听写测试文本BCX","sel":7,"selEnd":7,"active":"TEXTAREA","disabled":false,"ghost":null,"msgs":1,"url":"http://localhost:5175/chat/f21d37e8-035f-4393-aab2-6ad079c3ccb9"}
```

判定：

- 文字落在光标处（`ABCX` → `A|听写测试文本|BCX`），原有 `BCX` 未丢 ✅
- **消息条数 `msgs: 1 → 1`（消息未发出）** ✅
- **URL 不变** ✅
- 听写结束后 `document.activeElement` 仍是 `TEXTAREA`（`active` 字段） ✅
- `disabled: false` ✅

### 5.3 选区替换（不是追加）

先把选区设为 (0,2)（覆盖 `A听`）：

```
BEFORE_SEL  {"value":"A听写测试文本BCX","sel":0,"selEnd":2}
AFTER_SEL   {"value":"听写测试文本写测试文本BCX","sel":6,"selEnd":6,"ghost":null,"mic":"听写（右键打开语音页）","active":"TEXTAREA","disabled":false,"msgs":1,"url":".../chat/f21d37e8-..."}
```

判定：结果 = `听写测试文本` + 原串 `[2:] = "写测试文本BCX"` → **旧选区 `A听` 被替换，未追加** ✅；`msgs` 仍为 1 ✅。

### 5.4 Esc 取消（ghost 清空、值不脏）

```
ESC_BEFORE  {"value":"听写测试文本写测试文本BCX","ghost":"正在听写…","disabled":false,"active":"TEXTAREA"}
press_key Escape
ESC_AFTER   {"value":"听写测试文本写测试文本BCX","ghost":null,"mic":"听写（右键打开语音页）","disabled":false,"active":"TEXTAREA","msgs":1}
```

判定：值一字未变、ghost 清空、输入框仍可编辑 ✅（`partial` 从未写入 `text.value`）。

### 5.5 三类失败（页面内 `MutationObserver` 时间线，因文案 3s 自灭）

**(a) 后端不可用（8000 DOWN）** —— 前一阶段实测：

```
[[469997,"正在听写… 说完再点一次麦克风结束，Esc 取消"],
 [481811,"识别中…"],
 [484443,"语音服务不可用"],
 [487800,"<none>"]]
```

→ 文案正确；**3357ms 自动消失（≈3s）**；console 仅 `net::ERR_CONNECTION_REFUSED http://localhost:8000/api/v1/voice/asr`，**无 unhandled rejection**；失败后键入 `X`，`value` 由 `ABC` → `ABCX`，**输入框仍可打字** ✅

**(b) 拒绝权限（注入 `NotAllowedError`）**：

```
PATCHED
[[1793794878673,"<none>"],
 [1793794879289,"未获得麦克风权限"],
 [1793794882296,"<none>"]]
```

→ 文案正确；**3007ms 自动消失**；无异常抛出 ✅

**(c) 无设备（注入 `NotFoundError`）**：

```
[[1793794890431,"<none>"],
 [1793794891038,"未检测到麦克风"],
 [1793794894048,"<none>"]]
NODEV_STATE {"value":"听写测试文本写测试文本BCX","disabled":false,"active":"TEXTAREA","msgs":1}
```

→ 文案正确；**3010ms 自动消失**；监听器已 `delete navigator.mediaDevices.getUserMedia` 还原 ✅

**(d) 空结果**：代码级确认 `if (!text) return` 静默结束（`useDictation.ts:292-298`），不插空串、不提示；**未构造空结果实测**。

### 5.6 `/voice` 无回归

右键麦克风：

```
AFTER_RCLICK {"url":"http://localhost:5175/voice","title":"桌面语音助手 · Verbot 沃博特","hasVoicePage":true}
```

`/voice` 页面内录音：

```
snapshot 93 nodes → 点击 "● 按住说话" (e303)
→ 状态 "聆听中 · 说完松开" / "正在采集音频…"
→ 再点停止
→ 页面 textarea = "听写测试文本"
```

→ 旧入口与录音能力完好 ✅

### 5.7 路由往返与草稿

```
BACK {"url":".../chat/f21d37e8-...","value":"听写测试文本写测试文本BCX","disabled":false,"msgs":1}
```

→ 插入结果在路由往返后保留，`DRAFT_KEY` 语义未被听写破坏 ✅

### 5.8 未实测 / 仅代码级确认

| 项 | 状态 | 原因 |
|---|---|---|
| 真实 ASR 的中文识别准确率 | **未实测** | 本机 8000 无真实服务，端到端用 mock；不得据此声称识别质量 |
| 60s 自动停 | **未实测**（代码级） | `MAX_RECORDING_MS → setTimeout(() => void stop())`（`useDictation.ts:218-221`），未真等 60s |
| IME 组合期插入 | **未实测**（代码级） | `pending_dictation` 队列（`ComposerBar.vue:553-561` / `:583-595`），未用真实输入法制造组合态 |
| 空识别结果 | **未实测**（代码级） | 见 §5.5(d) |
| 真实后端 `wav` 端到端 | **未实测** | 本卡不改后端；仅前序核查了 `asr.py` 的格式分支 |

---

## 6 · 【3】已知漂移表（只登记，本卡未动手）

| # | 漂移 | 位置 | 本卡处理 |
|---|---|---|---|
| a | 根 README 仍写「当前处于 P0 阶段」 | `README.md:5` | 只登记，不改 |
| b | README §二 写「13 模块 / 17 张表 / 无 desktop/」 | `README.md` §二 | 只登记，以 `架构决策记录.md` §16.6.1（20 模块 / 23 表 / 有 desktop）为准 |
| c | ADR §五 13 模块 vs §16.6.1 的 20 个 | `doc/架构决策记录.md` §五 / §16.6.1 | 只登记，冲突以 §16.6.1 为准 |
| d | Tauri 说明 §5 指向不存在的 `report/P4-B-报告.md` | `doc/电子规划/p4/Tauri桌面壳-说明.md` §5 | 只登记，不改 |
| e | 文档索引 §四 `P4落地设计.md` 重复两行 | `doc/文档索引与效力等级.md` §四 | 只登记，不改 |
| f | `lib.rs` 注释称已移除 orb，`capabilities` 仍声明 `["main","orb"]` | `desktop/src-tauri/src/lib.rs:7`、`capabilities/default.json` | 只登记（PET-1 在修），本卡不碰 `desktop/**` |

另登记两条**本卡实现与卡面措辞的偏差**（非文档漂移，供下一卡决策）：

1. **「按住说话」实为「点击开始 / 再点结束」**：麦克风按钮是 `@mousedown.prevent` + `@click` 切换（`ComposerBar.vue:824-832`），未做 `mousedown` 起录 / `mouseup` 停录。原因是主键与麦克风键共用 `mousedown.prevent` 保焦点策略，按住语义会与 `primary_action()` 的单击语义冲突；卡面验收口径本身写的是「点麦克风 → 说话」（`PET-4-DICTATION.md:72-73`），故按点击切换交付。
2. **`partial` 不是流式 ghost text**：整段非流式接口所致，已在 `useDictation.ts:14-16` 与 §3 登记。

---

## 7 · 优先级与边界声明

- **`can_stop` 优先于听写**（保持卡的上报口径，未改语义）：
  `primary_action()` 首行 `if (props.can_stop) { …emit('stop'); return }`（`ComposerBar.vue:477-482`）；
  `primary_label` 首分支 `if (props.can_stop) return stop_label.value`（`:494-495`）。
  ⇒ 任务执行中主键仍是「停止」，听写不得抢走；此时麦克风键仍可独立发起听写（二者互不阻塞）。
- **`submit()` 语义零改动**（`:467-474`），本卡未新增任何发送入口。
- **未越界**：未改 `utils/audio.ts`、`api/voice.ts`、`package.json`、`views/Voice.vue`、`router/index.ts`、`AppLayout.vue`、`desktop/**`；`MAX_HEIGHT_PX = 200`（`:618`）与 `DRAFT_KEY = 'verbot.composer.draft'`（`:635`）原样保留。