# PET-16 报告 · Voice.vue 收敛到 utils/audio.ts（AG-PET-AUDIO-DEDUP）

- Wave 4 · Lane C · 2026-11-16
- 结论分支：**(a) 完全等价** → 删私有副本、改 import，调用点不动，`utils/audio.ts` 零改动。
- 开工快照：`.run/wave4-C.txt`（开工时工作区仅有 Lane D 的 5 个未跟踪文档，无他人已跟踪改动）。

## 1. V-1 差异比对（diff 原文）

三组实现逐行 diff（`Voice.vue` 私有版 ↔ `utils/audio.ts` 公共版），原始输出存于 `.run/C_diff.txt`：

```
=== diff A: Voice.vue:158-170 encode_base64  vs  utils/audio.ts:26-38 ===
1c1
< function encode_base64(blob: Blob): Promise<string> {
---
> export function encode_base64(blob: Blob): Promise<string> {

=== diff B: Voice.vue:173-201 encode_wav_pcm16 vs utils/audio.ts:41-69 ===
1c1
< function encode_wav_pcm16(samples: Float32Array, sample_rate: number): Blob {
---
> export function encode_wav_pcm16(samples: Float32Array, sample_rate: number): Blob {

=== diff C: Voice.vue:207-240 blob_to_wav_16k_mono vs utils/audio.ts:75-108 ===
1c1
< async function blob_to_wav_16k_mono(blob: Blob): Promise<Blob> {
---
> export async function blob_to_wav_16k_mono(blob: Blob): Promise<Blob> {
```

**判定：(a) 完全等价。** 唯一差异是 `export` 关键字；函数体逐字符相同。任务书中担心
的两个「Voice.vue 自有细节」——`array_buffer.slice(0)`（规避 `decodeAudioData` 的
buffer 转移语义）与 `decode_context.close().catch(() => undefined)`（显式释放
AudioContext）——**公共版 `utils/audio.ts:80/:82` 早已包含**（卡 §0.3 的该前提已被证伪，
但不影响结论方向：等价即走 (a)，无需 (b) 增补、无需 (c) 停手）。

补充说明（行为零改变的等价性论证）：

- 私有版 `blob_to_wav_16k_mono` 内部引用的是 `Voice.vue:47` 的局部
  `TARGET_SAMPLE_RATE = 16000`；公共版引用 `utils/audio.ts:17` 的同值常量。取值一致，
  结果逐 bit 等价。
- 顺带删除了私有 `encode_wav_pcm16`（Voice.vue:173-201）：它与公共版同样逐字符等价，
  且删除 `blob_to_wav_16k_mono` 后在 Voice.vue 内成为死代码，一并收敛符合本卡
  「消除重复音频编码实现」的目标。`useDictation.ts` / `VoiceOrb.vue` 未受影响（零 diff，
  见 V-5）。

## 2. 改动内容

仅改 `frontend/src/views/Voice.vue` 一个文件：

1. `:39` import 扩为
  `import { create_pcm_streamer, encode_base64, blob_to_wav_16k_mono, type PcmStreamer } from '@/utils/audio'`
2. 删除私有副本 `encode_base64`（原 :158-170）、`encode_wav_pcm16`（原 :173-201）、
  `blob_to_wav_16k_mono`（原 :203-240）。
3. 调用点原 `:613` / `:622`（现前移至 `:529` / `:538` 附近，因删了 84 行）：**代码文本未动**，
  名字不变，仅由私有解析变为 import 解析。
4. 局部常量 `TARGET_SAMPLE_RATE/MAX_UPLOAD_BYTES/MAX_RECORDING_MS`（:47/:49/:51）**保留原样**：
  它们仍被录音参数（:272 附近）、超限判断（:534 附近）与请求体（:546 附近）引用；
  改成 import 会与本行局部定义重名冲突且触碰 PET-4/PET-12 验收钉点，故不动。
- `utils/audio.ts`：**零改动**（走 (a)，符合 V-4 要求）。

## 3. 验收矩阵（V-1 ~ V-8）

### V-1 差异比对已做 → **通过**
见本报告 §1，原文另存 `.run/C_diff.txt`。

### V-2 Voice.vue 内两函数定义 0 命中 → **通过**

```
$ grep -nE 'function (encode_base64|blob_to_wav_16k_mono|encode_wav_pcm16)' frontend/src/views/Voice.vue
（无输出，exit=1）
```

### V-3 全仓 frontend/src 唯一定义 → **通过**

```
$ grep -rnE 'function (encode_base64|blob_to_wav_16k_mono)' frontend/src
frontend/src/utils/audio.ts:26:export function encode_base64(blob: Blob): Promise<string> {
frontend/src/utils/audio.ts:75:export async function blob_to_wav_16k_mono(blob: Blob): Promise<Blob> {
```

（`encode_wav_pcm16` 现也仅剩 `utils/audio.ts:41` 一处定义。）

### V-4 常量未被改动 → **通过**
`git diff -- frontend/src/utils/audio.ts` 输出为空（零 diff）。Voice.vue 的 diff 中
`TARGET_SAMPLE_RATE = ` / `MAX_UPLOAD_BYTES = ` / `MAX_RECORDING_MS = ` 三个**定义行
0 命中**（grep exit=1；diff 里出现的 `TARGET_SAMPLE_RATE` 两处均为被删除的私有函数体内
引用行，非定义、非取值）。原始输出见 `.run/C_v2v4.txt`。

### V-5 邻居未被波及 → **通过**

```
$ git diff --name-only
frontend/src/components/pet/PetSizeMenu.vue   ← Lane B（PET-15）的合法改动，非本泳道
frontend/src/views/Voice.vue                   ← 本泳道唯一改动
$ git diff --numstat -- frontend/src/composables/useDictation.ts frontend/src/api/voice.ts \
    frontend/src/components/VoiceOrb.vue frontend/src/components/workbench/ComposerBar.vue \
    frontend/src/components/VoiceAvatar.vue
（空 = 全部零 diff）
```

### V-6 type-check（门禁 G-1）→ **通过，0 error**

```
$ cd frontend && npm run type-check
> verbot-frontend@0.1.0 type-check
> vue-tsc --noEmit
（无错误输出，exit 0）
```

### V-7 零 Rust 改动（门禁 G-4）→ **通过**

```
$ git diff --stat -- desktop/
（空）
```

### V-8 录音链路手工实测 → **未实测（环境阻塞），替代证据如下**

- 阻塞原因：本执行环境无浏览器自动化与麦克风，无法在 /voice 页登录态下真实录音；
  `POST http://localhost:8000/api/v1/voice/asr` 探针返回
  `HTTP 401 {"code":40101,"message":"未登录或 Token 失效","data":null}`（证明 AI 服务在跑、
  端点在，但取 token 需真实账号口令，不在本泳道权限内）。**不声称联调通过。**
- 替代证据（浏览器态·静态阅读之间）：Vite dev server（:5175，主控持有，未重启）对改动后
  `Voice.vue` 的转译产物正常返回 **HTTP 200**，且模块图正确指向公共实现、无本地定义：

```
$ curl -s -w "HTTP %{http_code}\n" "http://localhost:5175/src/views/Voice.vue"
HTTP 200
13:import { create_pcm_streamer, encode_base64, blob_to_wav_16k_mono } from "/src/utils/audio.ts";
（grep "function encode_base64" 于转译产物 → 0 命中）
```

- 真实录音回归请主控/人工在 /voice 录一段确认转写（本卡为纯等价收敛，回归面集中于
  import 解析，已被 V-3/V-6/转译产物三重覆盖）。

## 4. 未闭合项

| 项 | 状态 | 原因 |
|---|---|---|
| V-8 真人录音→转写端到端 | 未实测 | 无浏览器/麦克风自动化权限；401 探针证明服务在线，token 需真实登录 |

## 5. 备注（移交主控/Lane D）

- `utils/audio.ts` 头注释 :10-13「Voice.vue 内目前保留了同源实现…暂不改造」自本卡起**过时**；
  按 V-4 要求 (a) 分支下该文件零 diff，故泳道未顺手改。**主控已在同一波内代为勘正**（`utils/audio.ts:9-10` 补上 `useDictation.ts` 这条共用链路、`:12-13` 把「目前保留」改为「已由 PET-16 收敛删除，本文件是唯一定义处」），
  这是卡 §0 那条零 diff 规则的自相矛盾之处——判定等价后仍留着一段宣称「有副本」的注释会误导后来者，
  主控裁决**允许注释级 diff、不允许逻辑级 diff**。逻辑（函数体）仍逐字未动，见 §3 V-4 的字节级比对。
- 卡 §0.3「Voice.vue 版带自有细节」前提被证伪（公共版早已含 `slice(0)` 与 `close()`），
  诚实变体即本报告结论 (a)，不改变卡的收敛目标。
