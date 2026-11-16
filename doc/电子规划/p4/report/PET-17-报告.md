# PET-17 报告 · PET 支线文档一致性与过时条款标注（AG-PET-DOCSYNC）

- Wave 4 · Lane D · 2026-11-16 · 纯文档，零源码改动
- 依据：`doc/文档索引与效力等级.md` §四；`doc/电子规划/p4/悬浮助手-升级设计.md` §5（定案，效力高于卡正文）；`doc/电子规划/p4/PET-Wave4-派发说明.md` §1/§2
- 开工快照：`.run/wave4-D.txt`（开工时 `git status --short` 仅有 5 个未跟踪文档：`PET-Wave4-派发说明.md`、`PET-Wave4-新智能体接管提示词.md`、`cards/PET-15~17.md`，**无任何已跟踪改动**）
- 交付物：本报告（新建）+ 6 处文档改动（`文档索引与效力等级.md` / `cards/PET-8-PETGEOM.md` / `cards/PET-10-PETSIZE.md` / `cards/PET-14-EMOTION.md` / `Tauri桌面壳-说明.md` / `待实现-桌面浮窗语音助手.md` §八）

## 0. 纪律声明

- **只追加不删除**：三张卡（PET-8 / PET-10 / PET-14）过时判据原文全部保留，统一以 `> **【主控补记 2026-11-16】**` 引用块追加取代说明，注明「勿据此改码」。
- **冻结件零改动**：`P4落地设计.md`、`架构决策记录.md`（D41/D33）、`悬浮助手-升级设计.md` §5 均未被本卡触碰（见 V-5 原始输出）。
- **计数现采**：cards / report 份数全部列目录计数，未抄旧文档数字；缺号如实登记，未造占位卡。
- **不预测 Lane C**：`Voice.vue` 去重项保持未勾（详见 §5）。

## 1. 前置事实 7 条逐条现采复现（不照抄卡）

### 事实 1 · 索引自相矛盾 —— **复现**
```
$ sed -n '89p;92p' doc/文档索引与效力等级.md   # 改动前
89:| ...cards/**... P4-A~P4-G + PET-1~PET-14，共 **21 张**...
92:| ...cards/PET-*.md... PET 支线任务卡（13 张：PET-1~PET-13）...
```
L89 说 21 张（含 PET-14），L92 说 13 张（PET-1~13）——**同一段落两处张数互斥**。已在 §2 钉正。

### 事实 2 · Wave 4 三卡与两份派发文档未登记 —— **复现**
```
$ grep -n "PET-15\|PET-16\|PET-17\|Wave4\|Wave 4" doc/文档索引与效力等级.md   # 改动前
exit=1（0 命中）
$ ls doc/电子规划/p4/cards/ | grep -E 'PET-1[567]'
PET-15-MENUCLOSE.md
PET-16-AUDIO-DEDUP.md
PET-17-DOCSYNC.md
```
卡文件已存在但索引 0 登记。已在 §2 补齐。

### 事实 3 · PET-10 `:zoom="0.95*ratio"` 被 §5.2 定案取代 —— **复现**
定案原文（`悬浮助手-升级设计.md` §5.2 L175-176）：
> 档位只由窗口尺寸承担，**不要把 `ratio` 再乘进 `PetStage` 的 `:zoom`**（`zoom` 恒 0.95；实测乘算会造成 150% 双重缩放、角色底部被裁约 30%）。定案 2026-11-08（PET-10 取证）。

代码现采（按定案实现，**未**乘 ratio）：
```
$ grep -n "const ZOOM" frontend/src/components/pet/PetStage.vue
18:const ZOOM = 0.95
$ grep -n "PET_ZOOM\|:zoom=\"PET_ZOOM\"" frontend/src/views/PetWindow.vue
115:const PET_ZOOM = 0.95
362:        :zoom="PET_ZOOM"
```
卡 §3.5（L103）模板 `:zoom="0.95 * pet_ratio"` 与 §3.6（L136）「保持 `:zoom="0.95 * ratio"`」、§6 报告要求「`zoom = 0.95 * ratio`」**均与定案冲突**。已追加 PET-10 补记标注三处过时判据。

### 事实 4 · PET-8 `set_animating 调用 ≥3` 属形状字面判据 —— **复现**
```
$ grep -n "set_animating" desktop/src-tauri/src/pet.rs
514:fn set_animating(app: &AppHandle, on: bool) {      # 定义 1
521:    set_animating(&app, true);                     # 调用①（进入）
551:    set_animating(&app, false);                    # 调用②（两出口共用复位）
```
定义 1 + 调用 **2**（非卡要求的 ≥3）。原因：`duration_ms == 0` 分支（`:523`）不早退，与正常结束共用 `:551` 同一次复位 → 语义「两出口必复位」**成立**，字面 grep「调用 ≥3」**不过**。已追加 PET-8 补记，改用语义判据。

### 事实 5 · PET-14 §0 有 6 条过时前提 —— **复现**（修正表见派发说明 §2）
```
$ git log --oneline -1
8a9ed25 docs(p5): 并档 B8 与 B6 与 B9 验收记录        # 卡写 dde5507，已变
$ grep -n "role=\"assistant\"" ai-python/app/core/orchestrator.py
730:    await _emit_conversation_message(state, role="assistant", content=assistant_content)   # 卡写 :576
$ grep -n "_emit_conversation_message" ai-python/app/core/orchestrator.py | tail -1
1840:async def _emit_conversation_message(            # 函数定义行
$ ls contracts/ws/
events.md                                            # 在仓库根，非 doc/
```
卡白名单漏 `ai-python/tests/**` 却要求 V-2 pytest → 卡自相矛盾，已由主控裁决在补记中追加 `ai-python/tests/test_emotion.py`。6 条修正 + 白名单补记已整表搬进 PET-14 §0 末尾。

### 事实 6 · Tauri桌面壳-说明.md 停更 2026-11-04 —— **复现**
原 §5 仍写「P4-B 报告未落库、PET-1 `cargo build` 未通过」。现况复现：
```
$ ls doc/电子规划/p4/report/P4-B-报告.md
No such file or directory                            # P4-B 报告至今仍未落库（属实）
$ cargo test --offline --lib
running 4 tests
test hit::tests::empty_regions_is_full_passthrough ... ok
test hit::tests::intersect_is_strict_on_edges ... ok
test hit::tests::forbidden_scale_conversion ... ok
test hit::tests::hit_and_miss ... ok
test result: ok. 4 passed; 0 failed; 0 ignored; 0 measured; 0 filtered out
```
构建已通过、`hit.rs` 4 条单测 2026-11-16 首跑通过。已追加现状注记（真机=部分通过 / V-1=用户裁决豁免非通过 / V-5 双屏从未实测 / J-1~J-12 待 G-5）。

### 事实 7 · 报告「未 commit」vs git 真源 —— **复现**
```
$ git log --oneline -- desktop frontend/src/components/pet | head -1
cdabb29 p4 optimize                                   # 2026-11-11
$ git show --stat cdabb29 | grep -E "pet.rs|hit.rs|lib.rs"
 desktop/src-tauri/src/hit.rs        | 161 ++++
 desktop/src-tauri/src/lib.rs        | 109 ++-
 desktop/src-tauri/src/pet.rs        | 778 ++++++++++++++++
$ grep -rl "未 commit\|未commit" doc/电子规划/p4/report/PET-*.md
PET-12-报告.md / PET-12-AS1-补测报告.md / PET-13-报告.md（等，自述"未 commit / 未 push"）
```
几乎每份报告自述未提交，但 PET-1~13 代码 + 文档已全部在 `cdabb29`（2026-11-11）。防误判注记已写进 Tauri桌面壳-说明.md 与索引 L93。

## 2. 改动清单

| 文件 | 改动性质 | 内容 |
|---|---|---|
| `doc/文档索引与效力等级.md` | 钉正矛盾 + 登记 Wave 4 | L89（21→24 张：P4 7 + PET 17）；L92（13→17 张）；L93（21→现采 23 份 + 缺号登记）；新增 Wave4 派发说明行 + PET-15/16/17 各一行 |
| `cards/PET-8-PETGEOM.md` | **仅追加** | §4 前插入 `【主控补记】`：`调用≥3` 属形状字面判据，给出现采行号 514/521/551，改用语义判据 |
| `cards/PET-10-PETSIZE.md` | **仅追加** | 动作 4 后插入 `【主控补记】`：`:zoom=0.95*ratio` 已被 §5.2 定案取代，代码取恒 0.95 |
| `cards/PET-14-EMOTION.md` | **仅追加** | §0 末尾插入 `【主控补记】`：6 条过时前提修正表 + `test_emotion.py` 白名单补记 |
| `Tauri桌面壳-说明.md` | **仅追加** | §5 后追加现状注记（构建通过 / hit.rs 4 passed / 真机部分通过 / V-1 豁免 / V-5 未测 / J 待 G-5）+ 防误判注记（事实 7） |
| `待实现-桌面浮窗语音助手.md` | 仅 §八 | 「升级为正式任务卡」改写为「已由 cards/PET-*.md 承接，本文不再单独升级」；`Voice.vue` 项**保持未勾 = 待补** |

## 3. 验收矩阵（V-1 ~ V-7，贴原始输出）

### V-1 索引不再自相矛盾 → **通过**
```
三处计数（现采）：
  cards 实数：ls doc/电子规划/p4/cards/ | wc -l            = 24（P4-A~G 7 + PET-1~17 17）
  report 实数：ls doc/电子规划/p4/report/ | wc -l          = 22（本卡新建 PET-17-报告.md 后为 23）
  索引声明值：L89 "共 24 张" / L92 "17 张：PET-1~PET-17" / L93 "现采 23 份"
```
L89 与 L92 现同为 PET 17 张口径，总数 24 = 7+17 自洽；报告声明 23 含本卡新建的 `PET-17-报告.md`（写入本报告后即成立），缺号（P4-B/D/E/F/G、PET-14/PET-15）已如实登记而非计入凑数。

### V-2 Wave 4 文档已登记 → **通过**
```
$ grep -n "PET-15\|PET-16\|PET-17\|PET-Wave4" doc/文档索引与效力等级.md
89: ...11-16 Wave 4 新增 `PET-15-MENUCLOSE.md` / `PET-16-AUDIO-DEDUP.md` / `PET-17-DOCSYNC.md`... 【L2 附件】
92: ...17 张：PET-1~PET-17...新增 `PET-15`/`PET-16`/`PET-17`...                                【L2 附件】
95: | .../PET-Wave4-派发说明.md、PET-Wave4-新智能体接管提示词.md | P4 Wave 4... | 【派发说明，非 L2】
96: | .../cards/PET-15-MENUCLOSE.md | P4 Wave 4 · Lane B | 【L2 附件】
97: | .../cards/PET-16-AUDIO-DEDUP.md | P4 Wave 4 · Lane C | 【L2 附件】
98: | .../cards/PET-17-DOCSYNC.md | P4 Wave 4 · Lane D | 【L2 附件】
```
PET-15 / PET-16 / PET-17 / PET-Wave4 四关键词均可 grep 到，且各带效力等级。

### V-3 只追加不删除 → **通过**
```
$ git diff -- doc/电子规划/p4/cards/PET-8-PETGEOM.md doc/电子规划/p4/cards/PET-10-PETSIZE.md doc/电子规划/p4/cards/PET-14-EMOTION.md | grep '^-' | grep -v '^--- ' | wc -l
0
（同 diff 的 '+' 行数 = 22；除 `--- a/` 头外 `-` 行 0 命中）
```

### V-4 零源码改动（相对开工快照）→ **通过（Lane D 自身）**
```
$ git diff --name-only | grep -E 'frontend/|desktop/|ai-python/|backend-java/|contracts/'
frontend/src/components/pet/PetSizeMenu.vue   ← Lane B（PET-15）
frontend/src/utils/audio.ts                    ← Lane C（PET-16）
frontend/src/views/Voice.vue                   ← Lane C（PET-16）
```
上述三个源码改动**均属 Lane B/C**，非 Lane D。开工快照 `.run/wave4-D.txt` 显示 Lane D 开工时**无任何已跟踪改动**（仅 5 个未跟踪文档），故这三个 `M` 是并发泳道在本卡开工之后落地，**不由本卡负责、也不计入本卡 diff**。本卡自身改动全部落在 `doc/**` 六个文档文件；`git diff --stat -- ai-python/ backend-java/ contracts/ desktop/` 为空。Rust 零改动（G-4）由 `git diff --stat -- desktop/` 为空自证（Desktop 目录无改动，`utils/audio.ts`/`Voice.vue`/`PetSizeMenu.vue` 均为前端 B/C 文件）。

### V-5 冻结件未被触碰 → **通过**
```
$ git diff --stat -- doc/电子规划/p4/P4落地设计.md doc/架构决策记录.md doc/电子规划/p4/悬浮助手-升级设计.md
（空输出）
```

### V-6 补记可区分 → **通过**
```
$ grep -c '^> \*\*【主控补记 2026-11-16】\*\*$' cards/{PET-8-PETGEOM,PET-10-PETSIZE,PET-14-EMOTION}.md
PET-8-PETGEOM.md:1
PET-10-PETSIZE.md:1
PET-14-EMOTION.md:1
sum = 3
```
三张卡各 1 处补记，均以 `> **【主控补记 2026-11-16】**` 开头。（全 `doc/` 树 grep 该串命中 7 处，多出的 4 处来自 `cards/PET-17-DOCSYNC.md` 卡正文与 `PET-Wave4-新智能体接管提示词.md` 对本 marker 的**引用说明**，非新增补记。）

### V-7 待办勾选有据 → **通过（保持未勾 = 有据不预测）**
- §八「关联重构：`Voice.vue` 收敛到 `utils/audio.ts`」→ **保持未勾**，注记「待补」。理由：Lane D 为本波第一顺位合并，合并时点 Lane C 的 `report/PET-16-报告.md` 尚未并入 master；按纪律不得预测打勾。待 Lane C 并入后由其 **V-2**（`Voice.vue` 内 `encode_base64`/`blob_to_wav_16k_mono` 本地定义 0 命中）+ **V-6**（`npm run type-check` 0 error）为据勾选。
  - 观测：本卡运行期间 `report/PET-16-报告.md` 已作为 Lane C 的**未跟踪文件**出现，且 `Voice.vue:39` 已改为 `import { ... } from '@/utils/audio'`、本地定义消失——但因该卡尚未并入 master，本卡仍据实保持未勾，不抢跑。
- §八「升级为正式任务卡」→ 按事实改写为「已由 cards/PET-*.md 承接」，非新增勾选，无需证据勾（属状态订正）。

## 4. 冻结件 / 真源 零改动确认

- `doc/电子规划/p4/P4落地设计.md`（L2 已冻结）：**未改**。
- `doc/架构决策记录.md` D41/D33：**未改**。
- `doc/电子规划/p4/悬浮助手-升级设计.md` §5（真源）：**未改**，仅作引用出处。

## 5. 待补项

| # | 待补 | 触发条件 |
|---|---|---|
| P-1 | §八 `Voice.vue` 去重勾选 | 等 Lane C 的 `report/PET-16-报告.md` 并入 master，以其 V-2 + V-6 为据勾选 |
| P-2 | 索引 L93 报告份数 | Lane A/B/C 的 `PET-14/PET-15` 报告并入后，按实况再递增（当前声明 23，含本卡 PET-17-报告） |
| P-3 | `utils/audio.ts` 头注释 :10-13 过时说明 | Lane C 报告 §5 已移交；现采 `git diff` 显示 Lane C 已自行更新该注释（"已由 PET-16 收敛删除"），无需 Lane D 处理；如后续仍有残句，归 Lane C |

## 6. 判定为「未被定案取代、故未动」的条款清单

| 条款 | 原文位置 | 为何未动 |
|---|---|---|
| PET-10 §3.6「扩窗口」三级 `min_inner_size` 决策 | `cards/PET-10-PETSIZE.md` 动作 6 | §5.2 定案只取代「:zoom 乘 ratio」一条，**未**否定「扩窗口 + 锚定中心 + 禁区回滚」这条方向；补记中已明确「动作 6 扩窗口方向仍有效，只是 `:zoom` 保持恒 0.95」，不作过时标注 |
| PET-8 §3.2「`main_origin()` 用 `inner_position`」 | `cards/PET-8-PETGEOM.md` 动作 2 | 现采 `pet.rs:278-281` 注释确认代码已用 `inner_position` 且与 §5.4 定案一致，属**已落地正确判据**，非过时，未动 |
| PET-14 动作 1/4 情绪标签与映射表 | `cards/PET-14-EMOTION.md` §3 | 无任何定案或实测定案取代该设计（Lane A 尚未实现），仅 §0 前提层有过时值被修正；动作层**未动** |
| Tauri桌面壳-说明.md 原 §5「P4-B 报告未落库 / PET-1 cargo build 未通过」 | `Tauri桌面壳-说明.md` L84-88 | 保留原文（历史叙述）；仅追加现状注记，不改写——「P4-B 报告未落库」至今属实（现采该文件不存在），故原句并非纯过时 |

## 7. 上报主控

- **无停手项**。所有「过时」判定均有定案或实测/代码现采支撑（事实 3→§5.2 定案、事实 4→代码语义复现、事实 5→派发说明 §2 修正表），不存在「只是报告口径不一而无定案」的悬而未决冲突。
- 事实 4（`调用≥3`）严格说是**形状字面判据 vs 语义判据**之差，非「被定案取代」——已按卡要求补记改用语义判据，原字面判据保留为历史；若主控认为该 grep 应正式作废而非降级为语义判据，请裁决。
