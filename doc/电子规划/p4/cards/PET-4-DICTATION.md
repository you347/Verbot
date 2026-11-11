# PET-4 · Composer 内联听写：按住说话 → 插入光标处（AG-PET-DICTATION）

- 依据：`doc/电子规划/agent-system-design-review.md` §9.1–§9.4、§10.5；`p4/悬浮助手-升级设计.md` §9
- 仓库：`c:\Users\Lenovo\Desktop\Verbot`
- 可写路径：
  - `frontend/src/composables/useDictation.ts`（新建）
  - `frontend/src/components/workbench/ComposerBar.vue`
  - `frontend/src/api/voice.ts`（**仅允许追加导出**，不得修改既有导出签名）
- 禁止：删除或改动 `/voice` 路由与 `views/Voice.vue`、`frontend/package.json`（**不得引入新 npm 依赖**）、
  `frontend/src/utils/audio.ts`（**复用，不改**）、`frontend/src/components/AppLayout.vue`（PET-3 独占）、
  `frontend/src/router/index.ts`（PET-2 独占）、`desktop/**`、自动发送消息、改 `MAX_HEIGHT_PX` / `DRAFT_KEY`
- 交付物：`doc/电子规划/p4/report/PET-4-报告.md`

## 现状（先核实，别按文档写）

| 位置 | 当前事实 |
|---|---|
| `ComposerBar.vue:494` | `function open_voice(){ void router.push('/voice') }` —— **就是要改的地方** |
| `ComposerBar.vue:470` | `primary_action()`：`can_stop` → 停；有字 → `submit()`；**无字 → `open_voice()`** |
| `ComposerBar.vue:483` | `primary_label`：无字时返回 `'语音助手'` |
| `ComposerBar.vue:705` | 麦克风按钮 `aria-label="语音助手"` → `@click="open_voice"` |
| `ComposerBar.vue:504/521` | `MAX_HEIGHT_PX = 200`、`DRAFT_KEY = 'verbot.composer.draft'` —— **不许改** |
| `ComposerBar.vue:91` | `const text = defineModel<string>('text', { default: '' })` —— 写入统一走 `text.value` |
| `utils/audio.ts` | **已有全套**：`blob_to_wav_16k_mono(blob)`、`encode_base64(blob)`、`TARGET_SAMPLE_RATE=16000`、`MAX_RECORDING_MS=60000`、`MAX_UPLOAD_BYTES=5MB`。**照用，不要重写采集链路** |
| `api/voice.ts` | 独立 `voiceClient`（`VITE_PY_BASE_URL \|\| http://localhost:8000`，裸响应）；`recognizeSpeech(payload: VoiceAsrRequest)`；`VoiceAsrRequest{ audio_base64, audio_format?, sample_rate?, language?, session_id? }` |

## 动作

1. **`useDictation.ts`**：导出 `useDictation(opts)`，内部状态
   `phase: 'idle'|'recording'|'uploading'|'error'`、`partial: string`、`error: string`，
   方法 `start()` / `stop()` / `cancel()`。不产生全局单例，**由组件持有一个实例**。
2. **采集**：`navigator.mediaDevices.getUserMedia({ audio:true })` → `MediaRecorder`；
   达到 `MAX_RECORDING_MS` 自动 `stop()`（沿用常量，**别再写个 60000**）。
   结束后 `blob_to_wav_16k_mono` → `encode_base64` → `recognizeSpeech({ audio_base64, audio_format:'wav', sample_rate:16000, language:'zh', session_id: <当前会话 id，若有> })`。
3. **不写新采样代码**：`utils/audio.ts` 已实现解码/下混/重采样/WAV 封装，**直接 import**。
   若发现它缺能力，先在报告里指出，**不要就地改它**。
4. **`ComposerBar.vue` 改造（最小侵入）**：
   - `open_voice()` 改为 `dictation.start()`；
   - 新增 `const dictation = useDictation({ on_final })`，`on_final(t)` 只做「插入文本 → `auto_resize()` → 恢复焦点到 textarea」；
   - **保留原跳转能力**：在麦克风按钮上加 `@contextmenu.prevent="router.push('/voice')"`（或 title 里写明「右键打开完整语音页」），
     **不要直接删掉 `/voice` 入口**；
   - `primary_action()` 保持不变（无字 → 开始听写）；`primary_label` 在 `dictation.phase==='recording'` 时返回
     `'停止并转写'`，`'uploading'` 时返回 `'识别中'`；`'idle'` 且无字时由 `'语音助手'` 改为 `'按住说话'`；
   - 麦克风按钮在 `recording` 时加 `is-recording` 类（红色可点停止），`aria-label` 同步改为「停止听写」。
5. **插入策略（评审 §9.2，必须精确）**：
   - 取 `textarea_ref.value` 的 `selectionStart/selectionEnd`；
   - **有选区 → 替换选区**；无选区 → 插入光标处；
   - 用 `text.value.slice()` 拼接后整体赋回 `text.value`（`defineModel`），再 `el.setSelectionRange(pos, pos)` 把光标放到插入文本末尾；
   - **不自动发送**、**不触发 `submit()`**、**不 `router.push`**、**不滚动到底部以外的任何跳转**。
6. **ghost text**：录制/识别中把 `dictation.partial` 渲染成 textarea 下方的灰字浮层
   （`aria-hidden="true"`、`pointer-events:none`），**不写进 `text.value`**；用户取消（`Escape`）时直接清空。
7. **IME 安全**：监听 textarea 的 `compositionstart/compositionend`，组合期间**禁止**写入 `text.value`
   （把结果暂存，`compositionend` 后再插）。现有的 `useImeEnter` 不动。
8. **失败路径**（四类，都不许打断输入框）：
   | 场景 | 表现 |
   |---|---|
   | 用户拒绝麦克风权限 | 按钮旁一行红字「未获得麦克风权限」，3s 自动消失，**输入框照常可编辑** |
   | `NotFoundError`（无设备） | 同上，文案「未检测到麦克风」 |
   | 后端 8000 未起 / 网络错误 | 文案「语音服务不可用」，**不重试、不排队** |
   | 识别结果为空字符串 | 静默结束，不插空字符串、不提示 |
   失败一律 `phase='idle'` 复位，**绝不允许停在 `uploading`**（评审 §11.5）。
9. **`api/voice.ts`**：如需新增，只允许**追加**一个 `export`（例如 `recognizeSpeechRaw`），
   不得改 `recognizeSpeech` / `synthesizeSpeech` / `fetchWakeUtterance` 的签名与行为。
   90% 情况下本卡**不需要动这个文件**。
10. **不死锁自检**（评审 §11）：听写全程 `textarea` 的 `disabled` 属性必须始终为 `false`；
    `can_type` 相关的既有逻辑一行都不改；`auto_resize()` 在插入后必须调用一次（否则长文本高度不更新）。

## 验收（贴原始输出）

- `npm run type-check` → **0 error**。
- `npm run build` 通过。
- **手工链路**：进入 `/chat/:session_id` → 光标放在已有文字中间 → 点麦克风 → 说「帮我查一下今天的任务」→
  文字**插入光标处**，URL 仍是 `/chat/:session_id`，消息**没有发出**（贴提交前后 URL + 消息条数）。
- **选区替换**：选中一段文字 → 听写 → 旧文字被替换而非追加。
- **不抢焦点**：听写开始/结束后输入框光标仍在（`document.activeElement === textarea`）。
- **后端停掉**（`.\scripts\stack.ps1 stop` 或临时改 `VITE_PY_BASE_URL`）→ 点麦克风 → 出现「语音服务不可用」，
  输入框**仍可正常打字**（贴截图或描述 + console 无 unhandled rejection）。
- **权限拒绝**：浏览器站点设置里禁掉麦克风 → 提示正确、不抛异常。
- **无回归**：`/voice` 页面仍可打开、仍能录音（右键菜单入口可到达）。
- `git status --short` 只出现本卡可写路径。

## 上报

- 若 `recognizeSpeech` 对 `audio_format:'wav'` 的实际后端支持存疑 → 先按契约试，**失败就在报告里贴后端原始响应**，
  不要自行改成 mp3/webm 猜测。
- 若 `ComposerBar.vue` 的 `primary_action()` 与「无字时开始听写」在 `can_stop` 分支上冲突（例如任务执行中）→
  保持 `can_stop` 优先（停止 > 听写），在报告里写明这一优先级，**不要改 `can_stop` 语义**。
- 若听写必须改 `AppLayout.vue` 或 `router` 才能实现 → **停**，上报（那两个文件已被别的卡锁定）。