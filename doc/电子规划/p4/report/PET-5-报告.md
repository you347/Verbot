# PET-5 报告 · 文档收口（AG-DOC-CLOSEOUT）

- 执行日期：2026-11-04
- 依据：`doc/电子规划/p4/cards/PET-5-DOCS.md`、`doc/电子规划/p4/悬浮助手-升级设计.md` §1.2 / §5 / §14、`doc/文档索引与效力等级.md`
- 只写文档：本次只改 `doc/**` 与 `desktop/README.md`，**未改任何源码**（`desktop/src-tauri/**`、`frontend/**`、`backend-java/**`、`ai-python/**`、`contracts/**` 全程只读）
- 未伪造：本报告所有"已修"结论均来自本次实际编辑；所有"未验收"结论直接引自 PET-1~PET-4 报告的自述，未替任何卡补结论

---

## 0. 结论摘要

1. 文档已追平 PET-1~PET-4 的代码落地：`orb` → `pet`、`/orb` → `/pet`、`OrbWindow.vue` → `PetWindow.vue`、窗口参数升级为「不可聚焦 + 默认点击穿透」。
2. `report/P4-B-报告.md` 确认**未落库**，已在其唯一引用点（`Tauri桌面壳-说明.md` §5）如实标注缺失，**没有**新建空壳报告充数。
3. 四个不可视为已验收的客观阻断，已在文档中显式写出并汇总于本报告 §5：PET-1 的 `cargo build` 失败与真机验收未跑、PET-3 的联调与窄屏未实测、PET-4 的 ASR 为本地 mock、PET-2 与 PET-1 对 `pet_move_to` 单位结论相反。
4. 漂移 a/b/c（README 仍写 P0、README §二 旧口径、ADR §五 13 模块）按卡要求**只登记不改**，见 §4 与 §6。

---

## 1. 输入：前四张卡的真实达成情况（文档必须如实反映的部分）

| 卡 | 动作达成 | 未达成 / 未验收 | 本卡如何处理 |
|---|---|---|---|
| PET-1（壳层） | 12 条动作落地；`lib.rs`/`pet.rs`/`hit.rs`、`capabilities/default.json` 已改 | `cargo build` 因本机缺 MSVC `link.exe`/CRT/SDK 导入库而失败（仅 `rustc --emit=metadata`、`clippy-driver` 得 EXIT=0）；V-2/V-3/V-4/V-5 真机验收未跑；Q-9 `gen/schemas/capabilities.json` 仍为旧值 | 在 `Tauri桌面壳-说明.md` §5、`desktop/README.md` 显式声明"未通过 / 不要当已验收去点" |
| PET-2（前端浮窗） | 13 条动作全 ✅；提交 `dde5507` | `pet_move_to` 单位口径与 PET-1 报告相反（见 §6-Q6） | 不在文档中固化任一方的单位结论；进 §6 待裁决 |
| PET-3（安全区） | 5 文件落盘 + 双 0 构建 + 四组几何证据 | 联调未通过验证；≤768px 抽屉 2→3→2 未实测 | 文档只描述设计态与既有几何证据，不宣称已联调 |
| PET-4（听写） | 10 条动作全 ✅ | 端到端用本地 **mock ASR**，非真实识别；真实识别质量 / 60s 自动停 / IME 组合期 / 空结果四项未实测 | 本卡不改听写文档，也不在 `Tauri桌面壳-说明.md` 宣称语音链路已验收 |

> 说明：卡面写「`report/` 下只有 P4-A / P4-C / S1 / S3 / S4 / T44 / T44-R1」，该清单**已过时**——PET-1~PET-4 报告是之后新增的。实际为 11 份：`P4-A / P4-C / S1 / S3 / S4 / T44 / T44-R1 / PET-1 / PET-2 / PET-3 / PET-4`。本次写入文档时已用**实际清单**，未沿用卡面的过期清单。

---

## 2. 七条动作逐条记录

### 动作 1 · `P4落地设计.md` §2.3 只追加取代说明

- 文件：`doc/电子规划/p4/P4落地设计.md`
- 改了什么：在 §2.3 末尾（`Alt+Space` 行之后、`### 2.4` 之前）插入 2 行引用块：
  > 注（2026-11-04）：本节 `/orb` 与「只渲染 `VoiceOrb.vue`」的表述，已被 `p4/悬浮助手-升级设计.md` §5 取代
  > （窗口 label `pet`、路由 `/pet`、页面 `PetWindow.vue`）。本条只作取代说明，本节其余条款仍然有效。
- 为什么：该文件是 **L2 冻结件**，卡只授权"追加一行"，不得删改重排。`git diff` 显示该文件 `+3` 行（含 1 空行），原文零删除（见 §3-5）。放在 `Alt+Space` 行**之后**是为了不误伤仍然有效的热键条款。

### 动作 2 · `Tauri桌面壳-说明.md` 重写浮窗表述

- 文件：`doc/电子规划/p4/Tauri桌面壳-说明.md`（非冻结件，卡允许整段改写）
- 改了什么（逐项）：
  - 标题与依据：加注"P4 / B 卡 → PET 支线"，依据补 `悬浮助手-升级设计.md` §2 / §4 / §6
  - 结构树：`capabilities/default.json # main / pet 两个窗口`；`src/lib.rs`、新增 `src/pet.rs`（窗口创建与显隐、60ms 命中轮询）、`src/hit.rs`（命中区/安全区几何）；`Cargo.toml` 补 `windows` 依赖
  - 窗口表：`orb / /orb / 380×520` 行 → `pet / /pet / 360×520（最小 240×320）、无边框 / 透明 / 置顶 / 不占任务栏 / 不可聚焦 / 默认点击穿透`
  - 路由：`/orb` → `/pet`，页面 `views/PetWindow.vue`（挂 `components/pet/PetStage.vue`）
  - 行为节：补「拖拽只走左上角 24×24 手柄，不把整窗设为拖拽区」「命中区外全部透传」「`Alt+Space` 只 `show()`、绝不 `set_focus()`」
  - 已知限制节：删除"浮窗内'打开完整页'链接"一行（已不适用）；新增「点击穿透依赖 60ms 光标轮询，低配机可能感知 CPU 占用」与「`focusable:false` 若 Tauri 版本不支持则降级为 Win32 `WS_EX_NOACTIVATE`」
- 为什么：这 5 处是本卡最大的漂移源，且 `orb` 窗口已不存在、参数也已被 §2 的 15 项参数取代，继续保留会误导后续按旧参数验收。
- 附带规避（重要）：`forbidden` 一词包含 `orb` 子串，会让"0 命中"验收假失败。本文所有相关表述一律用中文（「命中区」「安全区」），未出现英文 `forbidden`。

### 动作 3 · 同文 §5 验收记录如实标注缺失

- 文件：`doc/电子规划/p4/Tauri桌面壳-说明.md`（§5）
- 改了什么：改为
  > 见 `doc/电子规划/p4/report/P4-B-报告.md`（B-1~B-5 的实测结果与未测项）。注：截至 2026-11-04，该文件**未落库**
  > （`report/` 下只有 P4-A / P4-C / S1 / S3 / S4 / T44 / T44-R1 / PET-1 / PET-2 / PET-3 / PET-4），本节所指实测记录缺失，不得视为已验收。
  并追加一句指向 PET 支线的实际报告，并注明 PET-1 的 `cargo build` 未通过。
- 为什么：`report/P4-B-报告.md` 在仓库中确实不存在；补一份空报告等于伪造。同时把 `report/` 实际清单写全，避免下一个人再拿过期清单去找。

### 动作 4 · `desktop/README.md` 对齐现状

- 文件：`desktop/README.md`
- 改了什么：
  - `浮窗：/orb（透明/无边框/置顶/不占任务栏）` → `悬浮助手：/pet（360×520，透明/无边框/置顶/不占任务栏/不可聚焦/默认点击穿透）`
  - `热键：Alt+Space 唤起/收起浮窗` → `唤醒/收起悬浮助手（只 show()，不抢焦点）`
  - 新增"现状（2026-11-04）"块：`capabilities/default.json` 已声明 `main` + `pet`；由 `PET-1`~`PET-4` 落地，设计见 `doc/电子规划/p4/悬浮助手-升级设计.md`；但本机缺 MSVC 链接器，`cargo build` 与真机验收尚未通过，**不要按本文把 `Alt+Space` 当成已验收能力去点**
  - 「开发 / 打包 / 安装 / 前置」技术说明**原样保留**，未重写整篇
- 为什么：README 是开发者第一入口，旧文案会让人误点一个未验收的热键。卡面写"5 处"，实测 orb 相关只有 3 处（`:7/:8/:9`），另 2 处是"浮窗"泛称（`:3` 说明、`:9` 托盘项），后者的托盘菜单项是真实存在的功能名，保留不改。
- 偏差登记：卡面动作 4 写"当前只有一个 main 窗口（壳层事实）"——这是 PET-1 落地**前**的事实。PET-1 已把 `capabilities/default.json` 改成 `["main","pet"]` 并新增 `pet.rs`，照写会变成新的假话。故改写为"已声明 main+pet，但构建与真机验收未通过"，两件事都写清楚。

### 动作 5 · `文档索引与效力等级.md` §四 修正 + 登记

- 文件：`doc/文档索引与效力等级.md`（§四）
- 改了什么：
  1. 删除重复行 `| p4/P4落地设计.md | P4 桌面助手与优化（12-22 → 2027-01-11） | 待编写 |`（原 83 行），保留 `L2 · 已冻结` 那一行（现 88 行）
  2. `P4落地设计.md` 冻结行加注：**注：§2.3 的 `/orb` 部分已被 `p4/悬浮助手-升级设计.md` §5 取代**（`/pet` + `PetWindow.vue`），其余条款仍有效
  3. 新增 3 行：
     - `p4/cards/P4-B-DESKTOP.md` → **L2 附件 · 已被取代**（浮窗形态已被 `PET-1`/`PET-2` 取代，保留作历史，不再作为派活依据）
     - `p4/悬浮助手-升级设计.md` → **L2 附件 · 派生设计，非真源**（§1.2 三行取代表取代 §2.3 浮窗条款；§5 跨卡契约只引用 `contracts/**`）
     - `p4/cards/PET-*.md` → **L2 附件**（5 张：PET-1~PET-5；PET-5 为文档收口卡）
  4. 顺带修正 `p4/待实现-桌面浮窗语音助手.md` 那一行：删去"与 D14 冲突待裁决"，改为已被承接 + D14 不阻塞（D41 只锁壳选型）—— 否则会与动作 6 的状态块自相矛盾
- 为什么：索引 §四是"哪些文件算 L2、以谁为准"的唯一导航。重复行会让人以为 P4落地设计 还没写；不登记 PET 卡与派生设计，后续智能体会把 `悬浮助手-升级设计.md` 误当真源。

### 动作 6 · `待实现-桌面浮窗语音助手.md` 顶部加状态块

- 文件：`doc/电子规划/p4/待实现-桌面浮窗语音助手.md`
- 改了什么：在 H1 之后、参数表之前插入状态块：本条已被 `悬浮助手-升级设计.md` + `PET-1`~`PET-5` 承接；「与 D14 冲突待裁决」结论为 **D14 不阻塞本波**（D41 只锁壳选型），浮窗交互形态在壳内落地，未改变 D14 的定性；**以下原文保留作历史，不再作为派活依据**。
- 为什么：该文正文仍写"未冻结 / 与 D14 冲突待裁决"，是最容易误派活的一份。按要求**不删原文**，只加状态块。

### 动作 7 · 交叉校验（不写文件，只出结论）

见 §4 漂移表与 §5 未落库清单。

---

## 3. 验收原始输出

### 3-1 `orb` in `Tauri桌面壳-说明.md` → 1 行，且带"已废弃"

```text
PS> Select-String -Path 'doc/电子规划/p4/Tauri桌面壳-说明.md' -Pattern 'orb'
33:旧页面 `OrbWindow.vue` 与旧 `/orb` 路由已废弃，由 PET-1 / PET-2 一并回收（见 `悬浮助手-升级设计.md` §1.2）。
```

判定：符合验收口径的**唯一例外**（历史说明，1 处，含"已废弃"）。除该行外全文 0 命中。

### 3-2 `orb` in `desktop/README.md` → 0 命中

```text
PS> Select-String -Path 'desktop/README.md' -Pattern 'orb'
NO MATCH
```

### 3-3 `P4-B-报告` 在 `doc/` 的分布（17 处）

```text
悬浮助手-升级设计.md:415: …补回 `report/P4-B-报告.md` 的**缺失说明**（该文件确未落库，不得伪造内容）。
Tauri桌面壳-说明.md:84: 见 `doc/电子规划/p4/report/P4-B-报告.md`…注：截至 2026-11-04，该文件**未落库**…
悬浮助手-派发说明.md:290: §5 验收记录：如实标注 report/P4-B-报告.md 未落库、不得视为已验收；不许新建空报告充数
悬浮助手-派发说明.md:299: Grep -n "P4-B-报告" doc/ → 只出现且带"未落库"限定
悬浮助手-派发说明.md:305: P4-B-报告.md 在别的路径存在 → 给确切路径，不要造一份
cards/P4-B-DESKTOP.md:10: - 交付物：`doc/电子规划/p4/report/P4-B-报告.md`   ← 历史卡，按卡要求保留不改
report/PET-1-报告.md:35 / :375 / :431、PET-2-报告.md:275、PET-3-报告.md:324、PET-4-报告.md:285 ← 均为"缺失/归 PET-5"性质的登记
cards/PET-5-DOCS.md:14 / :35 / :36 / :57 / :65 ← 任务卡本身
```

判定：除历史卡 `P4-B-DESKTOP.md:10`（卡明确要求"保留不改"）外，全部属"缺失说明"，且 `Tauri桌面壳-说明.md:84` 已带 **未落库** 限定。

### 3-4 索引 §四 中 `P4落地设计.md` 只剩一行

```text
PS> Select-String -Path 'doc/文档索引与效力等级.md' -Pattern '^\| `doc/电子规划/p4/P4落地设计\.md`'
88:含 P4落地设计 表行
```

（另有 87、91 两行是其他行正文里的交叉引用，非表行，属正常引用。）

### 3-5 `P4落地设计.md` 只追加、未改写

```text
 desktop/README.md                          |  9 +++++--
 doc/文档索引与效力等级.md                  |  8 +++---
 doc/电子规划/p4/P4落地设计.md              |  3 +++
 doc/电子规划/p4/Tauri桌面壳-说明.md        | 43 ++++++++++++++++++++----------
 doc/电子规划/p4/待实现-桌面浮窗语音助手.md |  6 +++++
 5 files changed, 50 insertions(+), 19 deletions(-)

@@ -44,6 +44,9 @@
 - 首次运行先开普通窗口登录（WebView2 与主窗口共享同源 localStorage），之后热键唤起浮窗。
 - 默认热键 `Alt+Space`，可在壳配置中改；`Ctrl+Shift+Space` 与中文输入法冲突，不作为默认。
 
+> 注（2026-11-04）：本节 `/orb` 与「只渲染 `VoiceOrb.vue`」的表述，已被 `p4/悬浮助手-升级设计.md` §5 取代
+> （窗口 label `pet`、路由 `/pet`、页面 `PetWindow.vue`）。本条只作取代说明，本节其余条款仍然有效。
+
 ### 2.4 本地兜底边界
```

### 3-6 `git status --short`（见"归属说明"）

```text
 M desktop/README.md
 M desktop/src-tauri/Cargo.lock
 M desktop/src-tauri/Cargo.toml
 M desktop/src-tauri/capabilities/default.json
 M desktop/src-tauri/src/lib.rs
 D doc/分工文档.docx
 M doc/文档索引与效力等级.md
 M doc/电子规划/p4/P4落地设计.md
 M doc/电子规划/p4/Tauri桌面壳-说明.md
 M doc/电子规划/p4/待实现-桌面浮窗语音助手.md
 M frontend/src/api/task.ts
 M frontend/src/components.d.ts
 M frontend/src/components/AppLayout.vue
 ... （frontend/** 其余改动）
 D frontend/src/views/OrbWindow.vue
 D 本地Agent系统前端页面.pdf
?? desktop/src-tauri/src/hit.rs
?? desktop/src-tauri/src/pet.rs
?? doc/电子规划/p4/cards/PET-1-SHELL.md ~ PET-5-DOCS.md
?? doc/电子规划/p4/report/PET-1-报告.md ~ PET-4-报告.md、S4-报告.md
?? doc/电子规划/p4/悬浮助手-升级设计.md
?? doc/电子规划/p4/悬浮助手-派发说明.md
?? frontend/src/views/PetWindow.vue、components/pet/**、stores/pet.ts、composables/useSafeZone*.ts 等
```

归属说明（必须看）：验收要求"只出现 doc/** 与 desktop/README.md"，但当前工作树里同时存在**前序卡尚未提交**的改动（PET-1 的壳源码、PET-2/3 的前端文件、`doc/分工文档.docx` 删除、S4 相关等）。本卡（PET-5）实际写入的**只有 5 个路径**，与上表 `git diff --stat` 完全一致：

```
desktop/README.md
doc/文档索引与效力等级.md
doc/电子规划/p4/P4落地设计.md
doc/电子规划/p4/Tauri桌面壳-说明.md
doc/电子规划/p4/待实现-桌面浮窗语音助手.md
```

未新增、未修改任何其它路径；`desktop/src-tauri/src/hit.rs`、`pet.rs`、`frontend/src/views/PetWindow.vue` 等均为 PET-1~PET-3 的既有未提交产物，非本卡产生。

---

## 4. 文档说 X / 代码实际 Y —— 剩余漂移表

态只有两种：**已修**（本次已让文档与代码一致）/ **故意保留**（有明确理由不改，已登记）。

| # | 对象 | 文档说 X | 代码实际 Y | 态 |
|---|---|---|---|---|
| 1 | `desktop/src-tauri/src/lib.rs` | 原 §1 结构树写"两个窗口、托盘、Alt+Space、关闭隐藏"，把 pet 相关实现也挂在 `lib.rs` | 实际 `lib.rs`（装配/托盘/热键）+ `pet.rs`（窗口与 60ms 轮询）+ `hit.rs`（几何）三文件 | **已修**（结构树已按三文件重写；lib.rs 文件头注释在 PET-1 已改为 main+pet） |
| 2 | `desktop/src-tauri/capabilities/default.json` | 原 `main / orb 两个窗口` | `"windows": ["main", "pet"]`，description 为 `Verbot desktop windows (main + pet)` | **已修**（文档改为 `main / pet`） |
| 3 | `desktop/src-tauri/Cargo.toml` | 原结构树只写 `tauri + tray-icon + global-shortcut` | 实际另有 `windows = 0.62.2`（仅 Windows，供 `WS_EX_NOACTIVATE` 兜底）；description 已改为 `main + pet floating assistant window` | **已修**（结构树补 `windows`） |
| 4 | `/orb` 路由 | 原 `P4落地设计.md` §2.3、`Tauri桌面壳-说明.md` 均写 `/orb` | `frontend/src/router/index.ts` 只有 `/pet`（`name:'pet'`、`views/PetWindow.vue`、`requiresAuth:true`），无 `/orb` | **已修**（说明文改 `/pet` + 取代备注；`P4落地设计.md` 只追加取代说明） |
| 5 | `frontend/src/views/OrbWindow.vue` | 原说明文指向 `views/OrbWindow.vue` | 文件已删除（`git status` 显示 `D frontend/src/views/OrbWindow.vue`） | **已修**（说明文只留一行"已废弃"历史说明） |
| 6 | `frontend/src/components/VoiceOrb.vue` | 原说明文写"仅渲染既有 `VoiceOrb.vue`，不改其本体" | 文件仍在仓库；`PetWindow.vue` 走 `components/pet/PetStage.vue` 承接能力 | **故意保留**（组件本体按 PET-2 范围未删；说明文已不再把它当作 `/pet` 的直接页面） |
| 7 | `desktop/README.md` | 原写 `浮窗：/orb` / `Alt+Space 唤起浮窗` | 壳实际为 `pet` 窗口；且构建与真机验收未通过 | **已修**（改 `/pet` + 现状块 + 未验收提示） |
| 8 | `doc/电子规划/p4/Tauri桌面壳-说明.md` | 原窗口表 `orb 380×520`、行为节"未登录重定向 `/orb`"、限制节"浮窗内打开完整页链接" | 实际 `pet 360×520（最小 240×320）/ focusable:false / ignore_cursor_events:true`；24×24 拖拽手柄；60ms 轮询 | **已修**（窗口表/行为节/限制节全部重写） |
| 9 | `doc/电子规划/p4/P4落地设计.md` §2.3 | 原写 `/orb` + 只渲染 `VoiceOrb.vue` | 实际 `/pet` + `PetWindow.vue` | **已修**（仅追加取代说明，原文未动；L2 冻结正文保持原样） |
| 10 | `doc/电子规划/p4/cards/P4-B-DESKTOP.md` | 卡内 6 处 `orb`、动作 3 参数为 380×520 且无 `focusable`/穿透 | 已被 PET-1/PET-2 的 `pet` 形态取代 | **故意保留**（历史卡，卡明确要求"保留不改"；已在索引 §四 加注"已被取代"） |
| 11 | `desktop/src-tauri/gen/schemas/capabilities.json` | ——（生成物，含旧 `["main","orb"]`） | 该文件是 Tauri 构建生成物，源码已改但未重新生成（PET-1 Q-9） | **故意保留**（生成物不得手改；重新 `cargo build` 时会自动覆盖，而本机 build 未通过） |
| 12 | `prototype/ui-prototype.html` | 索引 §5.3 标为"特殊：L2 参照物"，并称与 `frontend/src/styles/variables.css` 同口径 | `frontend/src/styles/` 下**没有** `variables.css`（实际为 `theme.css` / `index.css` / `interactions.css` / `motion.css` / `fonts.css`），令牌已由 `theme.css` v2 承载 | **故意保留**（卡明确"只登记不改"；本条即登记） |
| 13 | `README.md:5` 与 §二 | 仍写"当前处于 P0 阶段""13 模块 / 17 张表 / 无 desktop/" | `doc/架构决策记录.md` §16.6.1：23 张表、Java 模块 20 个、D24 作废、`desktop/` 已存在 | **故意保留**（卡明确只登记不发卡；改它属重构，不属收口） |
| 14 | `doc/架构决策记录.md` §五 | §五 写 13 模块，与 §16.6.1 的 20 个冲突 | 同 §16.6.1 为最新 | **故意保留**（ADR 禁改；冲突时以 §16.6.1 为准，已在此登记） |
| 15 | `doc/电子规划/p4/Tauri桌面壳-说明.md` §5 | 原直接指向 `report/P4-B-报告.md`，读起来像已验收 | 该文件未落库（`report/` 11 份中无它） | **已修**（改为带"未落库、不得视为已验收"的缺失说明） |

---

## 5. 未落库 / 未验收 —— 不可视为已验收的清单

| 项 | 状态 | 证据 | 影响 |
|---|---|---|---|
| `doc/电子规划/p4/report/P4-B-报告.md` | **未落库** | `report/` 实有 11 份，无 P4-B；全仓 `P4-B-报告` 命中均为"缺失说明/历史卡/任务卡" | B-1~B-5 的实测结论**不存在**，桌面壳 B 卡整体不得视为已验收；已在 `Tauri桌面壳-说明.md` §5 写明 |
| PET-1 `cargo build` | **未通过** | PET-1 报告：缺 MSVC `link.exe`/CRT/SDK 导入库，仅 `rustc --emit=metadata` + `clippy-driver` EXIT=0 | 壳**未产出可运行二进制**；文档不得写"构建通过" |
| PET-1 真机验收 V-2/V-3/V-4/V-5 | **未运行** | PET-1 报告自述环境阻塞 | 置顶/透明/不抢焦点/热键行为**未经真机确认** |
| PET-1 Q-9 `gen/schemas/capabilities.json` | **仍旧值** | 生成物仍含 `["main","orb"]` | 与源码 `["main","pet"]` 不一致；需重新构建才会刷新 |
| PET-3 联调 | **未通过验证** | PET-3 报告：仅几何证据 + 双 0 构建 | 命中区/安全区**端到端未验证** |
| PET-3 ≤768px 抽屉 2→3→2 | **未实测** | PET-3 报告：环境阻断 | 窄屏回归结论缺失 |
| PET-4 端到端识别 | **mock ASR，非真实识别** | PET-4 报告 §5.0 | 听写链路的真实识别质量/60s 自动停/IME 组合期/空结果**未实测** |
| `pet_move_to` 单位口径 | **两报告相反，未裁决** | PET-1 §5.3：按**物理像素**；PET-2 §3.2：按 **CSS 逻辑 px**、屏幕左上角原点 | 拖动/避让在多 DPI 下可能偏移；本卡**不**在文档中固化任一说法 |

---

## 6. 上报（发现但不属本卡可修，或需裁决）

- **Q6 `pet_move_to` 单位矛盾**（PET-1 vs PET-2 报告直接冲突）：需人工裁决"契约以逻辑 px 传入、Rust 侧乘 scale 转物理 px"是否定案；本次未改代码、未在文档断言单位。**归裁决人，不归 PET-5。**
- **README 仍写 P0 / §二 旧口径 / ADR §五 13 模块**：卡要求只登记（见 §4 #13 #14）。这三处是"对外第一印象"级别的过期，建议单开一张文档卡处理，而不是塞进收口卡。
- **`prototype/ui-prototype.html` 索引口径过期**：仍标"L2 参照物"且引用了不存在的 `variables.css`（实际 `theme.css`）。按卡只登记（见 §4 #12）。
- **`gen/schemas/capabilities.json` 旧值**：属构建生成物，须等 MSVC 环境恢复后重新构建自动刷新，手改等于制造新漂移。
- **卡面两处与现状不符（已在正文按实际执行）**：① `report/` 清单只列 7 份（实际 11 份）；② `desktop/README.md` 说"5 处 orb"（实际 3 处 orb + 2 处"浮窗"泛称）；③ 动作 4 说"当前只有一个 main 窗口"（PET-1 落地后已不成立）。
- **`doc/分工文档.docx` 与 `本地Agent系统前端页面.pdf` 处于删除态**：非本卡所为（本卡未删任何文件），仅登记，请确认是否前序卡的预期操作。

---

## 7. 边界声明

- 本卡**未写任何源码**：`desktop/src-tauri/**`、`frontend/**`、`backend-java/**`、`ai-python/**`、`contracts/**` 全部只读。
- 本卡**未改** `doc/架构决策记录.md`（D41/D33/D14 只引用）。
- 本卡**未删除任何历史文档原文**：`P4落地设计.md` 只 `+3` 行；`待实现-桌面浮窗语音助手.md` 只 `+6` 行；`P4-B-DESKTOP.md` 零改动。
- 本卡**未新建** `P4-B-报告.md`，也未用任何实测数字填充缺失记录。
- 本卡只改了 5 个路径，全部在 `doc/**` 与 `desktop/README.md` 范围内。