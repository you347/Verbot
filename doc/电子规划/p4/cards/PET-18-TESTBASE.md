# PET-18 · 前端测试底座（vitest）+ 情绪词表前后端一致性

- 依据：`doc/电子规划/p4/PET-Wave4-派发说明.md` §1 欠账 #6（宠物链路零自动化测试）+ §9 与 §9.1（主控 2026-11-16 批准后出卡）；`report/PET-14-报告.md` 的「前后端两套情绪词表手工移植、无测试钉住」未闭合项（该报告由 Wave 4 Lane A 交付，出本卡时尚**未落库**，此处为预期依据，报告到位后须核对措辞）
- 仓库：`C:\Users\Lenovo\Desktop\Verbot`（branch master）
- 交付物：`doc/电子规划/p4/report/PET-18-报告.md`（新建）
- 本卡只做**测试底座 + 两类可稳定断言的纯函数**，不给业务补功能；**禁止为了让测试好写而重构被测代码**。

---

## 0. 前置事实（2026-11-16 现采，读错会白干）

1. **前端当前零测试设施**。`frontend/package.json` 的 `scripts` 只有 `dev/build/preview/type-check`，无 `test`；`node_modules` 里没有 `vitest`/`jsdom`/`happy-dom`/`@vue/test-utils`（现采 `ls` 全部 No such file）。全仓唯一的自动化测试是 Python 侧 pytest（985 例量级）与 `desktop/src-tauri` 的 **4 个 Rust 几何测试**（`cargo test --offline --lib` → `hit.rs` 4 passed）。
2. **vitest 版本不能跟 latest**。现采 `npm view`：
   - `vitest@5.1.0` 的 `peerDependencies.vite` = `^6.4.0 || ^7.0.0 || ^8.0.0` → **与本仓 `vite: ^5.4.11` 冲突**，装上会把构建链推到 Vite 6/7，属改架构不属补测试；
   - `vitest@3.2.4` 的 `dependencies.vite` = `^5.0.0 || ^6.0.0 || ^7.0.0-0` → **兼容 Vite 5**；
   - ⇒ 本卡钉 **`vitest@^3.2.4`**。装完必须 `npm ls vite` 证明没被顶成第二份或更高版本。
3. **npm 源可达**（现采 `npm view vitest version` → `5.1.0`，EXIT=0），不是离线环境；npm 可执行文件在 `D:/Nodejs/npm.cmd`。
4. **`vue-tsc --noEmit` 是本仓门禁（G-1），新增测试文件必须不破坏它**。现采 `tsconfig` 的 include 覆盖 `src/**/*`。⇒ **禁用 vitest 全局 API**（不配 `globals: true`，不往 `types` 里塞 `vitest/globals`），每个测试文件显式 `import { describe, it, expect } from 'vitest'`。若必须放到 `src/` 之外（推荐 `frontend/tests/**`），要确认 `tsconfig` 是否覆盖到，覆盖不到就**明确写进报告的未闭合项**，不许偷偷改 `tsconfig.json` 扩大 include。
5. **vite 配置里有 `unplugin-auto-import` / `unplugin-vue-components`（Element Plus 按需）**，vitest 默认复用 `vite.config.ts` 的 plugins。纯 TS 测试不 import 任何 `.vue`，不受影响；一旦要挂载组件，这两个插件会参与编译——这是 stage 2 的主要不确定来源（见 §5 停手）。
6. **本卡开工时工作区已有并行泳道改动属正常**（Lane A 的 PET-14 代码可能尚未提交）。开工快照自己现采 `git status --short` 存 `.run/wave4-E.txt`；别人的文件一行不改。
7. `ai-python/.env` 的 `DASHSCOPE_API_KEY` / `JWT_SECRET` 真值在 Windows 用户环境变量：**只判断有无，禁止读取或回显，禁止把任何 token 写进 `.run/` 或报告**。
8. **开工硬前置：Lane A（PET-14）必须已经 commit。** V-4/V-5 要求**临时改坏再改回** `src/stores/pet.ts` 与词表，而该文件正是 Lane A 的产出；只要它还是未提交改动，就没有 git 安全网，一次手滑即不可恢复。开工先 `git log --oneline -3` 里能看到 `feat(pet14)`，且 `git status --short -- frontend/src/` 为空，再动手；不满足就**停手上报**，不要自己替 Lane A 提交。

---

## 1. 可写路径（白名单，除此之外一行不动）

- `frontend/package.json` —— 只加 `devDependencies.vitest`、`devDependencies.happy-dom` 与 `scripts.test` / `scripts.test:run`
- `frontend/package-lock.json` —— 由 npm 自动产生
- `frontend/vitest.config.ts`（新建）
- `frontend/tests/pet-emotion-store.spec.ts`（新建，stage 1）
- `frontend/tests/emotion-wordlist-parity.spec.ts`（新建，stage 1 的核心价值）
- `frontend/tests/safe-zone.spec.ts`（新建，**stage 2，允许放弃**）
- `doc/电子规划/p4/report/PET-18-报告.md`（新建）

## 2. 禁止

- **改任何被测源码**：`src/stores/pet.ts`、`src/views/PetWindow.vue`、`src/components/VoiceAvatar.vue`、`src/composables/useSafeZone.ts`、`ai-python/app/core/emotion.py` 全部零 diff。想「抽个纯函数出来好测」= 违令（那是重构，另立卡）。
- 改 `vite.config.ts`、`tsconfig*.json`、`src/auto-imports.d.ts`、`src/components.d.ts`。
- 升级 `vite` / `vue` / `typescript` / `element-plus` 等既有依赖版本。
- 引入 `jsdom`（本选用 `happy-dom`，二选一不许都要）；不引入 `@vitest/ui`、coverage provider、Playwright/Vitest-browser。
- 写任何需要网络、真实后端、真实 Tauri 窗口的测试（真壳由主控 G-5 跑）。
- `git commit` / `push` / `stash` / `checkout` / `reset` / `clean`；重启或 kill 任何服务。

## 3. 动作

### 动作 1 · 底座（stage 1，最小可用）

- `npm install -D vitest@^3.2.4`（+ 需要 DOM 时 `happy-dom`）。**装完必须跑 `npm ls vite vitest` 与 `npm run build`**（或至少 `npm run type-check`），证明没把构建链带偏。
- `frontend/vitest.config.ts`：`test: { environment: 'node', include: ['tests/**/*.spec.ts'] }`；`resolve.alias` 复用 `'@' → ./src`（**自己写，不要 import vite.config**，避免把 server/proxy 段一起带进来）。
- `package.json`：`"test": "vitest"`、`"test:run": "vitest run"`。

### 动作 2 · store 纯函数测试（stage 1）

只测 `stores/pet.ts` **已导出**的东西（`git diff` 不许为了让它导出别的东西而改动它）：

| 断言 | 钉住的行为（来自 PET-14 卡动作 4/5/6） |
|---|---|
| `EMOTION_LABELS` 恰好 6 项且顺序无关地等于 `neutral/happy/excited/sad/worried/shy` | 白名单不可扩 |
| `EMOTION_PET_STATE` 每个标签都映射到 `emo_<tag>`，且 6 个值互不相同 | 「6 档不是同一个表情」的最低机械保证 |
| `to_emotion('joy' / '' / null / 123 / 'HAPPY')` → `neutral`；`to_emotion('sad')` → `sad` | 非法取值回落，不抛异常 |
| `is_interruptible('speak'|'listen'|'think'|'hide')` = false；`is_interruptible('idle'|'emo_happy'|'success')` = true | 优先级 speaking > listening > thinking > 情绪 > idle |
| `classify_emotion_local`：6 档各 ≥2 条样本 + 空串/纯空格/无关键词 → `neutral` | 兜底分类器可用且回落安全 |

### 动作 3 · 前后端词表一致性（stage 1 的**主要价值**）

PET-14 的前端兜底分类器是后端 `emotion.py` 词表的**手工字面移植**，两处词表漂移会静默改变演出结果且无人报警。本动作把它变成测试：

- `tests/emotion-wordlist-parity.spec.ts` 用 `node:fs` 读 **两个源文件文本**：`../../ai-python/app/core/emotion.py` 与 `../src/stores/pet.ts`。
- 解析规则要**显式、可失败**：Python 侧抓 `_WORRIED/_SAD/_SHY/_EXCITED/_HAPPY` 五个 `Final[tuple]` 字面量里的引号串；TS 侧抓 `WORRIED_WORDS/SAD_WORDS/SHY_WORDS/EXCITED_WORDS/HAPPY_WORDS` 的数组字面量。**解析不出 5×2 组就 `expect().fail` 报错，不许静默跳过**（静默跳过等于没有这条测试）。
- 断言：同一档位的两个集合**相等**（差集两个方向都为空），另断言阈值 `EXCLAMATION_THRESHOLD` 与叠词正则的语义一致（能静态比就静态比；**只能人工确认的部分写成显式 TODO 注释 + 报告未闭合项，不许假装测过**）。
- 风险与边界：本测试依赖两侧源码的**书写形状**。谁把词表改成从 JSON 读，这条测试会红——**这是设计意图**（提醒同步改本测试），报告里必须写明，别当成 flaky 删掉。

### 动作 4 · `useSafeZone.collectForbidden()`（stage 2，**允许放弃**）

- 它内部用 `document.querySelectorAll` + `getBoundingClientRect` ⇒ 需要 DOM：`happy-dom` + 每个用例 `environment:'happy-dom'`（`vitest` 支持文件级 `// @vitest-environment happy-dom` 注释）。
- 至少钉三件事：① 空命中区 → 返回空数组；② 构造两个重叠矩形 → 交集只出一份且按边严格判定（与 `hit.rs` 的 4 个 Rust 测试同一口径，**引用它们的用例名**）；③ 不可见/零尺寸矩形被丢弃（`SpeechBubble.vue` 的 `rect()` 口径）。
- **如果 happy-dom 起不来、或插件链（auto-import/components）导致 `.ts` 之外还要编译 `.vue` 才能跑通**：不要重构去迁就测试，**放弃 stage 2**，在报告里写「未做 + 具体报错原文 + 建议的后续形态」，这不算本卡失败（判据见 V-6）。

### 动作 5 · 不做（明确排除）

- **不测 `PetWindow.vue` 的回落定时器与冷却**：那些是 SFC 内部私有函数，挂载 `PetWindow` 会连带拉起 `PetStage → VoiceAvatar → pixi/Live2D（12MB 模型）`，在 node/happy-dom 里跑既慢又脆。要覆盖它得先把纯逻辑抽成模块（= 改被测源码，违令）。**这条明确写进「不做」，并给出后续方案**（等 PET-14 稳定后立独立重构卡，把 `emotion_timing.ts` 抽出来再测）。
- 不做覆盖率统计、不配 CI（本仓无前端 CI 门禁）、不写快照测试、不测 `.vue` 组件渲染。
- 不给 Python 侧加测试（PET-14 已有 `test_emotion.py` 49 例）。

## 4. 验收（每条贴原始输出，不许只写「通过」）

| # | 判据 | 证据要求 |
|---|---|---|
| V-1 | 依赖没把构建链带偏 | `npm ls vite vitest` 原始输出（vite 仍是 5.x，无第二份）；`npm run type-check` EXIT=0 |
| V-2 | 测试真在跑 | `npm run test:run` 原始输出（含用例数与耗时），**不是** `no test files found` |
| V-3 | store 断言完整 | 动作 2 表格逐条对应用例名，全绿 |
| V-4 | **词表一致性有效** | 贴 parity 测试的原始输出；并做一次**反向证明**：临时把 `src/stores/pet.ts` 里任意一个词改成别的（例如删掉 `'谢谢'`）→ 测试必须**变红** → 贴红出来的 diff 与断言消息 → **然后立即改回去**，并在最后 `git diff --stat -- frontend/src/` 证明改动为零 |
| V-5 | 解析器不会静默放水 | 贴一次故意把 Python 侧某组词表名改坏（或用 `--reporter=verbose` 展示 5 组各自被解析到的条数）的原始输出，证明解析失败会报错而不是跳过；同样改回零 diff |
| V-6 | stage 2 有明确结论 | 做成功 → 贴 `collectForbidden` 用例原始输出；放弃 → 贴**具体报错原文** + 一句「放弃理由」 |
| V-7 | 未破坏既有门禁 | `npm run build`（或至少 type-check）+ 全量 pytest 与开工基线一致（skipped 数不变；**本卡不应触发任何 Python 改动**） |
| V-8 | 工作区自查 | 相对 `.run/wave4-E.txt` 快照，`git status --short` 只多出白名单文件；**`src/` 下零 diff** |

## 5. 上报主控（停手条件）

- `npm install` 失败 / 装完 `vite` 被顶到 6+ 且无法用 `overrides` 在不改 `package.json` 之外解决 → 停（本卡前提是不动构建链）。
- 发现「不重构就根本没法测」的目标 → **停手并记录**，不要顺手重构；这正是 §3 动作 4/5 的分寸。
- 发现词表两侧结构差异大到无法机械比对（例如后端改成正则、前端改成 Map）→ 停，贴两边现状，交主控裁决是否改判据。
- 任何需要改 `tsconfig` 才能让 `vue-tsc` 通过的 → 停（门禁配置由主控统一裁）。
