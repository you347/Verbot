# PET Wave 4 · 派发说明（宠物最后一米 + 四项治理欠账）

- 依据：`doc/电子规划/agent-system-audit-2026-11-11.md` §1.2 / §2 #20 #22 / §5、`doc/电子规划/p4/悬浮助手-升级设计.md` §5（跨卡契约，效力高于卡片正文）、`doc/电子规划/p4/cards/PET-14-EMOTION.md`
- 仓库：`C:\Users\Lenovo\Desktop\Verbot`（branch `master`）
- 编制：主控，2026-11-16
- 交付物：本文件 + `cards/PET-15-MENUCLOSE.md` + `cards/PET-16-AUDIO-DEDUP.md` + `cards/PET-17-DOCSYNC.md` + `PET-Wave4-新智能体接管提示词.md`

---

## 1. 这一波到底欠了什么（先对齐事实）

2026-11-16 对代码与 git 逐条复核（不看报告，看代码）后的结论：

| # | 欠账 | 类别 | 本波处置 |
|---|---|---|---|
| 1 | **PET-14 整卡未实现**，且其前提仍成立：`stores/pet.ts` 的 `dispatch/set_visible/move_to` **零调用方**，`pet://state` 唯一发射点在 `pet_dispatch` 内 → 浮窗能显示/拖拽/改大小/避让禁区，但**不随任务状态动**，9 态 8 个永不可达 | 功能 | **Lane A** |
| 2 | 审计 #22 宠物侧：`focusable(false)` 使真壳收不到键盘，`PetSizeMenu` 的 Esc 与「点窗口外关闭」在真壳里都不可达；卡建议的**显式关闭按钮未加** | 可达性 | **Lane B** |
| 3 | `待实现-桌面浮窗语音助手.md` §八 遗留待办：`Voice.vue` 未收敛到 `utils/audio.ts`（`Voice.vue:158,207` 仍自带 `encode_base64` / `blob_to_wav_16k_mono`） | 重复实现 | **Lane C** |
| 4 | 文档自相矛盾与过时条款：索引 L89 写「21 张含 PET-14」而 L92 仍写「13 张 PET-1~13」；PET-10 卡的 `:zoom="0.95*ratio"` 已被设计稿 §5.2 定案（11-08）实测证伪；PET-8 卡的 `set_animating 调用 ≥3` 是**形状字面判据**（实际两出口共用一次复位，语义成立） | 文档 | **Lane D** |
| 5 | Wave3 联合验收 **J-1~J-12 从未作为整体跑过** | 验收 | **主控门禁 G-5**（不派给子代理） |
| 6 | 宠物链路**零自动化测试**：`frontend/package.json` 只有 `dev/build/preview/type-check`，无 test 脚本、无 vitest；全仓无 `*.spec.ts`；Python/Java 无一例宠物用例 | 基建 | **缓议 §9**（引入新 devDependency，需主控批准） |

已闭合、**不要再派**的三项（本波主控自己跑出来的证据）：

- `desktop/src-tauri`：`cargo test --offline --lib` → **4 passed / 0 failed**（历史上没有任何报告跑过这 4 条 hit.rs 单测）。
- `cd frontend; npm run type-check` → **0 error**（销掉 Wave3 欠账 Q7）。
- `.run/cdp-token.txt`（明文 JWT）已不存在。

另需澄清一条会误导排期的事实：**PET-1~13 的代码与卡片/报告已全部在 `cdabb29 "p4 optimize"`（2026-11-11）落库**，尽管几乎每份 `report/PET-*.md` 自述「未 commit」。报告是时点快照，git 是真源。**任何人再提「宠物代码没提交」都是错的。**

---

## 2. PET-14 卡的前提修正表（卡内过时值，以本表为准）

卡 §0 写于 2026-11-11，以下 6 条已失效，Lane A 必须按本表执行：

| 卡内原文 | 2026-11-16 实况 | 影响 |
|---|---|---|
| 「工作区有 100+ 行既有未提交改动（HEAD `dde5507`）」 | 快照时点 HEAD=`8a9ed25`；**G-0 达成后 master 已前进到 `40c2bf4`（P6/A1 并档）**，且工作区里并行泳道的合法改动会陆续出现 | 开工前快照要**自己现采** `git status --short`，别照抄本文档，也别据别人的改动判自己失败 |
| 「`orchestrator.py` 仅 `_emit_conversation_message` 的 assistant 调用点（约 `:576`）」 | assistant 调用点在 **`orchestrator.py:730`**；函数定义在 `:1840`；C1/A1 之后行号整体后移 | 按**符号名**定位，不按行号 |
| 可写白名单**不含** `ai-python/tests/**` | V-2 又要求「12 条样本 + 贴 pytest 原始输出」→ **卡自相矛盾** | 本波主控裁决：`ai-python/tests/test_emotion.py`（新建）纳入 Lane A 白名单 |
| 「`contracts/ws/events.md`」 | 该文件在**仓库根** `contracts/ws/events.md`（不在 `doc/` 下） | 别去 `doc/` 找 |
| 前置事实 2「全项目无结构化 emotion 定义」 | 仍成立：`frontend/src`、`ai-python/app`、`backend-java/src/main`、`contracts/**` grep `emotion` **0 命中** | 前提有效，照做 |
| 前置事实 5「Rust 零改动即可」 | 仍成立：`pet.rs:559` `pet_dispatch(state: String, …)` 自由字符串透传，`PetWindow.vue` 的 `MAP` 只需扩条目 | 前提有效；若发现必须改 Rust → 停手上报 |

**冲突优先级**：`架构决策记录.md`（D41/D33）> `P4落地设计.md` > `悬浮助手-升级设计.md` §5 定案 > `cards/PET-*.md` > `report/**`。卡与设计稿定案冲突时**一律按定案**，并把冲突写进报告，不要按卡改坏已验证的代码。

---

## 3. 泳道编排

```
硬前置 G-0：A1（P6 工具结果账本）先提交并合入 master
      │            └─ Lane A 要改 ai-python/app/core/orchestrator.py，与 A1 同文件，必须串行错开
      ▼
 ┌─────────┬─────────┬─────────┬─────────┐  四路并行（同一检出，白名单互斥）
 │ Lane A  │ Lane B  │ Lane C  │ Lane D  │
 │ PET-14  │ PET-15  │ PET-16  │ PET-17  │
 │ 情绪+接线│ 关闭按钮 │ 音频去重 │ 文档同步 │
 └────┬────┴────┬────┴────┬────┴────┬────┘
      └─────────┴────┬────┴─────────┘
                     ▼
主控门禁 G-1~G-5：type-check / cargo test / pytest 全量 / 卡片 diff 审 / 真壳 J-1~J-12
                     ▼
主控统一提交（子代理一律禁止 commit / push）
```

- **Lane A 是这一波唯一的承重卡**：它同时完成「接通 `pet_dispatch` 生产者」与「情绪标签驱动动作」。B/C/D 与 A 无功能耦合，可先于 A 完成。
- **G-0 是硬门禁**：A1 目前仍是 `Verbot-worktrees/a1` 上**未提交**的改动，其 Python 侧改的就是 `orchestrator.py`（工具循环 ~`:2689`）。若 Lane A 先在主检出改同一文件，A1 合入时必冲突。所以顺序固定为：**A1 提交 → 并档 → Lane A 开工**。B/C/D 不受 G-0 阻塞，可立即并行。

---

## 4. 文件所有权矩阵（越界即判不合格）

| 文件 / 目录 | Lane A | Lane B | Lane C | Lane D |
|---|---|---|---|---|
| `ai-python/app/core/emotion.py`（新建） | **独占** | — | — | — |
| `ai-python/app/core/orchestrator.py` | **独占** | — | — | — |
| `ai-python/tests/test_emotion.py`（新建） | **独占** | — | — | — |
| `contracts/ws/events.md` | **独占** | — | — | — |
| `frontend/src/ws/client.ts` | **独占** | — | — | — |
| `frontend/src/stores/session.ts` | **独占** | — | — | — |
| `frontend/src/stores/pet.ts` | **独占** | — | — | — |
| `frontend/src/components/pet/types.ts` | **独占** | — | — | — |
| `frontend/src/views/PetWindow.vue` | **独占** | — | — | — |
| `frontend/src/components/VoiceAvatar.vue` | **独占** | — | — | — |
| `frontend/src/components/pet/PetSizeMenu.vue` | — | **独占** | — | — |
| `frontend/src/views/Voice.vue` | — | — | **独占** | — |
| `frontend/src/utils/audio.ts` | — | — | **独占** | — |
| `doc/文档索引与效力等级.md` | — | — | — | **独占** |
| `doc/电子规划/p4/cards/PET-{8,10,14}*.md` | — | — | — | **独占**（只追加主控补记，不改动作语义） |
| `doc/电子规划/p4/待实现-桌面浮窗语音助手.md` | — | — | — | **独占**（只勾 §八 已完成项） |
| `doc/电子规划/p4/report/PET-14-报告.md` | 新建 | — | — | — |
| `…/report/PET-15-报告.md` | — | 新建 | — | — |
| `…/report/PET-16-报告.md` | — | — | 新建 | — |
| `…/report/PET-17-报告.md` | — | — | — | 新建 |
| `desktop/src-tauri/**`（Rust） | **禁止** | **禁止** | **禁止** | **禁止** |

共享检出下的并发纪律：

1. 子代理**一律禁止** `git commit` / `git push` / `git stash` / `git checkout` / `git reset` / `git clean`；只允许 `git status` / `git diff` 类只读命令。提交由主控统一做。
2. 开工第一步各自采一次 `git status --short` 快照存进 `.run/wave4-<lane>.txt`，所有「diff 只允许 N 处」的判据**相对自己的快照**、且**只统计自己白名单内**的文件（同检出里会有别人的合法改动，不许据此判失败，也不许去"顺手修正"）。
3. 端口与单实例：8000/8082/5175/3307/6380 已由主控拉起，子代理**不得重启或 kill 任何服务**；`Alt+Space` 全局热键是单实例资源，真壳验收只由主控跑（G-5）。

---

## 5. 门禁（子代理自证 + 主控复跑）

子代理交付前必须自己跑并贴**原始输出**：

| 门禁 | 命令 | 归属 |
|---|---|---|
| G-1 类型 | `cd frontend && npm run type-check` → 0 error | A / B / C |
| G-2 后端单测 | `cd ai-python && py -3.14 -m pytest tests/test_emotion.py -q` → 全绿 | A |
| G-3 后端全量回归 | `py -3.14 -m pytest -q`（改过 `orchestrator.py` 就跑） | A |
| G-4 零 Rust 改动自证 | `git diff --stat -- desktop/` **必须为空** | A / B / C |

主控复跑（子代理不跑）：

- **G-5 真壳联合验收 J-1~J-12**：`npm run tauri dev`（或 `scripts/desktop.ps1 dev`）起真壳，逐条跑 Wave3 接管提示词里定义的 J 系列，重点补 PET-14 的 V-4/V-5/V-6（`pet://state` payload 原文、6 档参数读数、回落时间轴）。**这是本波第一次把 J 系列作为整体跑**，必须落 `report/PET-14-报告.md` 的 §真机段或独立 J 报告。
- 环境事实（2026-11-16 实测）：`cargo 1.99.1` 可用、`desktop/src-tauri/target` 已缓存（4.8G，增量 6s 完成）、`frontend/node_modules` 与 `desktop/node_modules` 都在、`py -3.14` 才是解释器（仓库 `.venv` 无 pytest）、`npm` 在 `D:/Nodejs/npm.cmd`。

---

## 6. 合并与提交顺序（主控执行）

1. Lane D（纯文档）先提，把索引/卡片过时条款钉正，避免后续按过时条款施工。
2. Lane B、Lane C（互不相干的小卡）分别提交，提交前各跑 G-1。
3. Lane A 最后提（改动面最大、要等 G-0）。G-3 全量必须与合入前基线一致（当前基线：Python **935 passed / 33 skipped**，Java **396 passed**；skipped 数必须逐条核对，只接受环境门控那 3 类，**数量变了就是回归**）。
4. 一次一提交，提交信息形如 `fix(p4): PET-14 接通 pet://state 生产者与情绪动作`；**不 push**，push 由人决定。
5. 不许把 A1（P6）与 PET（P4）的改动混进同一个提交。

---

## 7. 停手上报条件（四路通用）

- 必须改 Rust 才能成立 → 停，交主控裁决（本波四路前提都是 Rust 零改动）。
- 需要改 `desktop/src-tauri/capabilities/**` 或新增 IPC 命令 → 停。
- 需要新增 WS 事件类型、或改事件信封 `{type,timestamp,data}` → 停。
- 需要为情绪识别加 LLM 调用 → 停（成本边界，只做规则分类）。
- 真壳起不来 / `pet://state` 收不到 / 无法构造 150% 缩放或多屏 → **如实写「环境阻塞，未实测」**，禁止用浏览器态冒充真机，禁止把「豁免」写成「通过」。
- 发现卡的前提被证伪 → 停在该条，写「前提证伪 + 诚实变体」，不要擅自扩范围。

---

## 8. 证据纪律（写进每份报告）

- 每条验收都要贴**原始输出**（命令 + stdout），不许只写「通过」。
- 区分四级证据：`自动断言` > `真壳实测` > `浏览器态` > `静态阅读`。浏览器态不得表述为联调通过。
- 未实测项集中成一节「未闭合项」，注明阻塞原因。
- 合成音源、mock、替身、手动注入的假数据，**必须显式标注来源**（PET-12 的 AS-1 补测就因音源是 TTS 合成而非真人，不能算真人验收）。

---

## 9. 缓议项 · PET-18-TESTBASE（需主控批准，本波不派）

欠账 #6 的正解是给前端加测试运行器（vitest + `frontend/package.json` 加 `test` 脚本 + 一个 `vitest.config.ts`），把 `useSafeZone.collectForbidden()`、`PetWindow` 的 `MAP`/回落定时器、`VoiceAvatar.expression_of()` 参数表从「只能人工目测」升级为可自动回归。

代价与取舍：新增 devDependency 与构建配置属基建决策，会改动 `frontend/package.json` / `package-lock.json`（四路所有权之外），且首次接入要定 `happy-dom`/`jsdom` 选型。**建议排在 Wave 4 之后单独立卡**；在此之前，宠物链路唯一的自动化护栏是那 4 条 Rust 几何测试 + `type-check`。

### 9.1 【主控补记 2026-11-16 · 已批准并出卡】

上节的「建议排在 Wave 4 之后单独立卡」已被采纳：主控批准后出卡 `cards/PET-18-TESTBASE.md`，**不并入本波四泳道所有权矩阵**，作为 Wave 4 的第五张卡单独派发。原文照留，不改写。

出卡时新增的实测前提（本节效力高于卡内推导，也高于上节的泛泛取舍）：

- **`vitest` 必须钉 `^3.2.4`，不能取 latest。** 现采 `vitest@5.1.0` 的 `peerDependencies.vite` 为 `^6.4.0 || ^7.0.0 || ^8.0.0`，本项目 `vite@5.4.x`，装不上；`vitest@3.2.4` 的 `dependencies.vite` 为 `^5.0.0 || ^6.0.0 || ^7.0.0-0`，与 Vite 5 同源可复用。升级 Vite/Vue 不属本卡范围（卡内 §2 禁止项）。
- **禁止 `globals: true`。** 开了之后 `vue-tsc --noEmit` 这道既有门禁会因找不到 `describe/it/expect` 类型而报错，等于用新门禁换掉旧门禁。改由测试文件显式 `import { describe, it, expect } from "vitest"`。
- **本卡真正要守的是 `PET-14` 的两份手维护情绪词表。** 卡内把「前后端词表逐项一致」定成中心断言，并配一条**反向证明**：故意改坏一个词必须让测试变红，随后恢复零 diff——没有反向证明的一致性测试等于没有测试。
