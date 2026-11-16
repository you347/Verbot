# PET-16 · Voice.vue 收敛到 utils/audio.ts（AG-PET-AUDIO-DEDUP）

- 依据：`doc/电子规划/p4/待实现-桌面浮窗语音助手.md` §八 未完成待办「关联重构：`Voice.vue` 收敛到 `utils/audio.ts`（消除重复音频编码实现）」；该文档正文已失效（见 `PET-5-报告.md` 与 `doc/文档索引与效力等级.md` L81），**只有这条待办仍然有效**
- 仓库：`C:\Users\Lenovo\Desktop\Verbot`（branch `master`）
- 交付物：`doc/电子规划/p4/report/PET-16-报告.md`（新建）
- Wave 4 · Lane C。与 Lane A/B/D 白名单互斥。

---

## 0. 前置事实（2026-11-16 实测）

1. `frontend/src/utils/audio.ts` 已导出同名同签名实现：`encode_base64`（`:26`）、`blob_to_wav_16k_mono`（`:75`）、`encode_wav_pcm16`（`:41`）、常量 `TARGET_SAMPLE_RATE=16000`（`:17`）/ `MAX_UPLOAD_BYTES=5MiB`（`:20`）/ `MAX_RECORDING_MS=60_000`（`:23`）、流式侧 `STREAM_FRAME_BYTES`（`:115`）与 `create_pcm_streamer`（`:137`）。
2. `frontend/src/views/Voice.vue` 仍自带**私有副本**：`encode_base64`（`:158`）、`blob_to_wav_16k_mono`（`:207`），调用点在 `:613` 与 `:622`。同时它已从 `@/utils/audio` 只 import 了 `create_pcm_streamer`（`:39`）——即同一个文件里**一半复用、一半复制**。
3. 两处实现的注释都描述同一套流程（decode → 下混单声道 → 线性插值重采样 16k → WAV PCM16），但 `Voice.vue:207` 版本带 `array_buffer.slice(0)` 与 `decode_context.close().catch(() => undefined)` 等**自有细节**。
4. 已正确复用 `utils/audio.ts` 的第三方：`components/VoiceOrb.vue:32`、`composables/useDictation.ts:28`。**这两个文件不在本卡范围内，一行都不许动。**
5. 前端**没有任何自动化测试运行器**（`frontend/package.json:7-12` 只有 `dev/build/preview/type-check`）→ 本卡的回归保障只有 `type-check` + 手工走一遍录音链路。不要声称「测试通过」。

## 1. 可写路径（白名单）

- `frontend/src/views/Voice.vue`
- `frontend/src/utils/audio.ts`（**仅当**需要把 `Voice.vue` 版本的行为差异补进公共实现时才允许改，且必须是**只增不改语义**）
- `doc/电子规划/p4/report/PET-16-报告.md`（新建）

## 2. 禁止

- 改 `composables/useDictation.ts`、`components/workbench/ComposerBar.vue`、`api/voice.ts`、`components/VoiceOrb.vue`、`components/VoiceAvatar.vue`
- 改 `TARGET_SAMPLE_RATE` / `MAX_RECORDING_MS` / `MAX_UPLOAD_BYTES` / `STREAM_FRAME_BYTES` 的**取值**（PET-4/PET-12 的验收项都钉在这些常量上）
- 改录音/识别的**行为**：采样率、时长上限、失败复位语义、`/api/v1/voice/asr` 请求体字段
- 改 `desktop/src-tauri/**`、`ai-python/**`
- 借重构之名引入新依赖、改 UI 结构、动 `<script setup>` 之外的模板布局
- `git commit` / `push` / `stash` / `checkout`

## 3. 动作

1. **先做差异比对，再动手**：把 `Voice.vue:158` ↔ `utils/audio.ts:26`、`Voice.vue:207` ↔ `utils/audio.ts:75` 两组实现逐行 diff，原文贴进报告。判定三种结果之一：
   - (a) **完全等价** → 删私有副本，改 `import { encode_base64, blob_to_wav_16k_mono } from '@/utils/audio'`，调用点 `:613/:622` 不动。
   - (b) **`Voice.vue` 版有公共版没有的必要行为**（如 `AudioContext` 释放、`slice(0)` 规避 `decodeAudioData` 转移语义）→ 把该行为以**向后兼容**方式并入 `utils/audio.ts`（只增不改现有签名与语义，`useDictation`/`VoiceOrb` 的调用不受影响），再删私有副本。
   - (c) **两版语义互斥**（合并会改变任一方的录音行为）→ **停手**，贴 diff 与冲突点上报主控，不许私自择一。
2. 删除后全文件 grep 自查：`Voice.vue` 内不得再出现 `function encode_base64` / `function blob_to_wav_16k_mono` 的**定义**（import 名允许）。
3. 若走 (b)，在 `utils/audio.ts` 顶部注释里补一句该增量的来处与理由（一行为限，别写小作文）。

## 4. 验收（贴原始输出）

| # | 判据 | 证据要求 |
|---|---|---|
| V-1 | 差异比对已做 | 两组函数的 diff 原文 + (a)/(b)/(c) 结论 |
| V-2 | 重复实现消失 | `Select-String 'function (encode_base64|blob_to_wav_16k_mono)' frontend/src/views/Voice.vue` → **0 命中** |
| V-3 | 全仓唯一定义 | `Select-String 'function (encode_base64|blob_to_wav_16k_mono)' -Path frontend/src -Recurse` → 只在 `utils/audio.ts` 各命中 1 |
| V-4 | 常量未被改动 | `git diff -- frontend/src/utils/audio.ts` 里 `TARGET_SAMPLE_RATE`/`MAX_RECORDING_MS`/`MAX_UPLOAD_BYTES` 三行**不在 diff 中**（走 (a) 时该文件应零 diff） |
| V-5 | 邻居未被波及 | `git diff --name-only` 只含白名单路径；`useDictation.ts`、`api/voice.ts`、`VoiceOrb.vue` **零 diff** |
| V-6 | 类型检查 | `cd frontend; npm run type-check` 0 error（门禁 G-1） |
| V-7 | 零 Rust 改动 | `git diff --stat -- desktop/` 为空（门禁 G-4） |
| V-8 | 录音链路可用 | 手工走一遍 `/voice`：录一段 → 出转写文本，贴网络响应原文（HTTP 状态 + body 前若干字符，**不得回显密钥**）。无法走通 → 如实写未实测 |

## 5. 上报主控（停手条件）

- 判定为 (c) 语义互斥 → 停。
- 发现 `Voice.vue` 与 `useDictation.ts` 需要**共同**改动才能收敛（会撞 Lane A/既有验证结论）→ 停。
- 发现必须加前端测试才能安全重构 → 停，交主控排 `PET-18-TESTBASE`（见派发说明 §9）。
