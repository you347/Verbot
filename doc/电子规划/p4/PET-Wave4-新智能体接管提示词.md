# PET Wave 4 · 新智能体接管提示词（四路泳道，可直接粘贴）

配套：`PET-Wave4-派发说明.md`（编排/所有权/门禁）+ `cards/PET-14-EMOTION.md`、`cards/PET-15-MENUCLOSE.md`、`cards/PET-16-AUDIO-DEDUP.md`、`cards/PET-17-DOCSYNC.md`

使用方式：**一条泳道开一个新智能体**，把对应整段提示词原样粘进去。四路可在同一检出并行（白名单互斥）。主检出路径固定 `C:\Users\Lenovo\Desktop\Verbot`，branch `master`。

粘贴前主控需知：Lane A 有硬前置 **G-0**（A1 已提交并合入 master），B/C/D 无前置可立即开工。

---

## Lane A · PET-14（情绪标签 + 接通 `pet://state` 生产者）

```
你是本卡执行智能体。仓库：C:\Users\Lenovo\Desktop\Verbot（branch master）。本波是 PET Wave 4，你负责 Lane A。

开工前按顺序读完（不要跳）：
1. doc/电子规划/p4/PET-Wave4-派发说明.md（全文，尤其 §2 前提修正表、§4 所有权矩阵、§7 停手条件、§8 证据纪律）
2. doc/电子规划/p4/cards/PET-14-EMOTION.md（你的任务书）
3. doc/电子规划/p4/悬浮助手-升级设计.md 的 §5（跨卡契约与定案，效力高于卡正文）
4. doc/电子规划/agent-system-audit-2026-11-11.md §1.2 与 §2 #20（本卡要修的那条「做完了没接最后一米」）

你的目标只有一条链路：闲聊回复按规则分出情绪标签 → 经 conversation_message 的 metadata 下发 → 前端接住并调用 pet.dispatch → 浮窗演出对应表情/姿势，并在 1.2~2.0s 后自动回落。除此之外一行都不顺手改。

G-0 硬前置自检（第一步就做，不过就停手上报）：
  在 ai-python/app/core/orchestrator.py 里 grep `_report_tool_result`。
  - 命中：说明 P6/A1（工具结果入账）已合入，可以继续。
  - 未命中：说明 A1 还没进 master，而你即将修改同一文件 → 立刻停手，回报「G-0 未满足，未动任何文件」。不要为了绕过它而改用 worktree 或分支，也不要「先写着以后合」。

卡内 §0 的 6 条前提已过时，一律以派发说明 §2 的修正表为准，其中三条最容易踩：
  - 开工快照要现采：卡里写的 dde5507 + 100+ 行未提交改动已失效；**G-0 现已达成**（P6/A1 已并档，master HEAD=`40c2bf4`），工作区里另有并行泳道的合法改动，一律以你自己现采的 `git status --short` 为准。
  - orchestrator 的 assistant 发送点用符号定位：`_emit_conversation_message(state, role="assistant", ...)`（现约 :730），不要照卡的 :576 硬填行号。
  - 卡的可写白名单漏了测试目录，主控已裁决追加：`ai-python/tests/test_emotion.py`（新建）。契约文件在仓库根 `contracts/ws/events.md`，不在 doc/ 下。

纪律（违反即判不合格）：
  - 只动派发说明 §4 里标给你 Lane A 的文件。`desktop/src-tauri/**` 必须零改动（`git diff --stat -- desktop/` 为空）；`ws_events.py` 字段结构零改动；`utils/audio.ts`、`api/voice.ts`、`useDictation.ts`、`ComposerBar.vue`、`AppLayout.vue` 零改动。
  - 情绪标签只能 6 个：neutral/happy/excited/sad/worried/shy，未匹配一律 neutral，不许猜、不许扩。
  - 分类必须是纯规则 O(n)、无 IO、**绝对不许为情绪加任何 LLM 调用**。
  - 非闲聊消息不带 emotion 字段（不是带 neutral）。
  - 附加姿势只许复用 VoiceAvatar.vue 的 `current` 里已有的 20 个 Live2D 参数；不够区分 6 档就停手贴参数清单，不许凭空写模型没有的参数。
  - 优先级 speaking > listening > thinking > 情绪 > idle；播报/听写进行中不打断（排队或丢弃，二选一并写明理由）。
  - 浏览器态（无 __TAURI__）全链路 no-op，不抛错、不弹窗。
  - 前端兜底必须标 emotion_source:'frontend_fallback'，禁止把兜底写成后端已下发。
  - 同检出里还有其他泳道的合法改动：`git status` 里出现非你白名单的文件是正常现象，据此判失败或去"顺手修正"都不许。你的工作区自查只统计自己白名单内的文件，且相对你自己开工时存的 .run/wave4-A.txt 快照。
  - 禁止 git commit / push / stash / checkout / reset / clean。提交由主控统一做。
  - 禁止重启或 kill 任何服务（8000/8082/5175/3307/6379 由主控持有）。禁止起真壳（`npm run tauri dev` 与 Alt+Space 是单实例资源，真壳验收只由主控跑）。
  - ai-python/.env 里 DASHSCOPE_API_KEY / JWT_SECRET 的真实值在 Windows 用户环境变量：只允许判断"有没有"，禁止读取或回显。

环境事实：Python 解释器是 `py -3.14`（仓库 .venv 里没有 pytest）；跑 pytest 前设 `PYTHONIOENCODING=utf-8`；npm 在 `D:/Nodejs/npm.cmd`；Windows 下 Python 打不开 /tmp，临时文件写 `.run/`。

必做自证（贴原始输出到报告）：V-1 契约未破坏；V-2 `classify_emotion` 12 样本 + `py -3.14 -m pytest tests/test_emotion.py -q` 全绿；V-3 一条 chitchat + 一条 complex_task 的 metadata 原文（后者不得含 emotion）；V-4 **grep 证明 `pet.dispatch` 现在有调用方**（这是本卡的第一要务，历史上它零调用方）+ `py -3.14 -m pytest -q` 全量回归与基线一致（基线：935 passed / 33 skipped，**skipped 数变了就是回归**，且要读跳过原因而不是只看数字）；V-8 `cd frontend && npm run type-check` 0 error。
V-5/V-6/V-7 需要真壳的项：你**不要**自己起真壳，写「待主控 G-5 复跑」。不许用浏览器态冒充真机。

交付物：`doc/电子规划/p4/report/PET-14-报告.md`（新建），含七段式：结论 / 规则表全文与局限 / 每条 V 的原始输出 / 未闭合项 / 与卡或设计稿的冲突点及你的取舍依据。
最后回报主控：改动文件清单、V 通过矩阵、未闭合项、是否触发停手条件。
```

---

## Lane B · PET-15（形象尺寸菜单显式关闭按钮）

```
你是本卡执行智能体。仓库：C:\Users\Lenovo\Desktop\Verbot（branch master）。本波是 PET Wave 4，你负责 Lane B，无前置，可立即开工。

开工前读：
1. doc/电子规划/p4/PET-Wave4-派发说明.md §4（所有权矩阵）§7 §8
2. doc/电子规划/p4/cards/PET-15-MENUCLOSE.md（你的任务书）
3. frontend/src/components/pet/PetSizeMenu.vue（你要改的文件，158 行，通读）
4. doc/电子规划/agent-system-audit-2026-11-11.md §2 #22（本卡的来由）

一句话目标：浮窗不可获得键盘焦点（`pet.rs:153` focusable(false) 是 D41 的刻意设计），所以菜单的 Esc 与「点窗口外关闭」在真壳里都不可达，现在唯一的退出路径是「随便选一个档位」。给它加一个**只依赖指针点击**的显式关闭按钮。

纪律：
  - 唯一可改的源码文件是 `frontend/src/components/pet/PetSizeMenu.vue`。`PetWindow.vue`、`types.ts`、`stores/pet.ts`、`PetStage.vue` 属 Lane A 独占，一行都不许碰；`desktop/src-tauri/**` 零改动。
  - 不许为了让 Esc 生效而放开 focusable、不许加 IPC 命令、不许改 capabilities。
  - 不许改 LEVELS 四档取值、不许改 role="menu"/menuitemradio 语义、不许动 rect() 的返回契约、不许引入 Teleport/焦点陷阱/tabindex（与「不抢焦点」冲突）。
  - 关闭按钮必须放在 role="menu" 容器内、LEVELS 循环之外，且不参与 aria-checked（它不是 radio）。
  - Esc 与窗口外点击两条既有路径保留不删（浏览器态还要用），只在文件头注释里把真壳可达性写清。
  - 同检出会有其他泳道的合法改动，不要据此判失败，也不要去修正别人的文件；工作区自查只统计你自己白名单内的文件。
  - 禁止 git commit / push / stash / checkout / reset / clean；禁止重启服务；禁止起真壳（真壳复跑由主控 G-5 做）。
  - npm 在 `D:/Nodejs/npm.cmd`。

必做自证（贴原始输出）：V-1 `git diff --stat -- frontend/src/components/pet/` 只有 PetSizeMenu.vue；V-2 `git diff --stat -- desktop/` 为空；V-3 `npm run type-check` 0 error；V-4 `pet-size__close` 命中 ≥2、`aria-label="关闭尺寸菜单"` 命中 1；V-5 `0.3/0.5/1/1.5`、`role="menuitemradio"`、`:aria-checked`、`rect()` 函数体均未退化；V-6 浏览器态点 ✕ 能关（CDP 或手动，贴原始断言），真壳项写「待主控 G-5 复跑」，**不得声称真壳通过**。

停手上报：若发现 `WS_EX_NOACTIVATE` 下连指针 click 都收不到（即不加焦点就无法关闭）→ 停，贴现象，这时才需要动 Rust，超出本卡前提；若发现必须改 PetWindow.vue → 停。

交付物：`doc/电子规划/p4/report/PET-15-报告.md`（新建）。最后回报：改动清单、V 矩阵、未闭合项。
```

---

## Lane C · PET-16（Voice.vue 收敛到 utils/audio.ts）

```
你是本卡执行智能体。仓库：C:\Users\Lenovo\Desktop\Verbot（branch master）。本波是 PET Wave 4，你负责 Lane C，无前置，可立即开工。

开工前读：
1. doc/电子规划/p4/PET-Wave4-派发说明.md §4 §7 §8
2. doc/电子规划/p4/cards/PET-16-AUDIO-DEDUP.md（你的任务书，§3 的 (a)(b)(c) 三分支是核心）
3. frontend/src/utils/audio.ts 与 frontend/src/views/Voice.vue 的 :155-240、:600-640

一句话目标：Voice.vue 里私有复制了 `encode_base64`(:158) 和 `blob_to_wav_16k_mono`(:207)，而 utils/audio.ts 已有同名同签名实现（:26 / :75），且同一文件里 create_pcm_streamer 又是从 utils/audio 导入的（:39）——一半复用一半复制。收敛它，**行为零改变**。

必须先做的事：逐行 diff 两组实现并贴进报告，然后三选一：
  (a) 完全等价 → 删私有副本，改 import，调用点 :613/:622 不动；
  (b) Voice.vue 版带公共版没有的必要行为（例如 array_buffer.slice(0) 规避 decodeAudioData 的 buffer 转移语义、AudioContext 显式 close）→ 以只增不改语义的方式并入 utils/audio.ts，再删私有副本，并保证 useDictation.ts / VoiceOrb.vue 的调用不受影响；
  (c) 两版语义互斥，合并必然改变某一方录音行为 → **停手**，贴 diff 和冲突点上报主控，不许私自择一。

纪律：
  - 可改：`frontend/src/views/Voice.vue`；`frontend/src/utils/audio.ts`（仅走 (b) 时）。其余一律零改动，特别是 `useDictation.ts`、`ComposerBar.vue`、`api/voice.ts`、`VoiceOrb.vue`、`VoiceAvatar.vue`、`desktop/src-tauri/**`、`ai-python/**`。
  - 不许改 TARGET_SAMPLE_RATE / MAX_RECORDING_MS / MAX_UPLOAD_BYTES / STREAM_FRAME_BYTES 的取值（PET-4 与 PET-12 的验收项钉在这几个常量上）。
  - 不许顺手改 UI、加依赖、动采样率/时长上限/失败复位语义/`/api/v1/voice/asr` 请求体字段。
  - 前端没有任何测试运行器（package.json 只有 dev/build/preview/type-check）→ **不许声称「测试通过」**，你能给的自动化证据只有 type-check。
  - 同检出会有其他泳道的合法改动，工作区自查只统计你自己白名单内的文件。
  - 禁止 git commit / push / stash / checkout / reset / clean；禁止重启服务。
  - npm 在 `D:/Nodejs/npm.cmd`。

必做自证（贴原始输出）：V-1 diff 原文与 (a)/(b)/(c) 结论；V-2 `Voice.vue` 内两个 function 定义 0 命中；V-3 全仓 `frontend/src` 内这两个函数只在 utils/audio.ts 各定义 1 次；V-4 三个常量行不在 diff 里（走 (a) 时 utils/audio.ts 应零 diff）；V-5 `git diff --name-only` 只含白名单、邻居文件零 diff；V-6 `npm run type-check` 0 error；V-7 `git diff --stat -- desktop/` 为空；V-8 手工走一遍 `/voice`（服务已在跑：AI 8000、Web http://localhost:5175），录一段出转写，贴 HTTP 状态与响应片段，**不得回显密钥**；走不通就如实写未实测。

交付物：`doc/电子规划/p4/report/PET-16-报告.md`（新建）。最后回报：结论分支 (a)/(b)/(c)、改动清单、V 矩阵、未闭合项。
```

---

## Lane D · PET-17（文档一致性与过时条款标注）

```
你是本卡执行智能体。仓库：C:\Users\Lenovo\Desktop\Verbot（branch master）。本波是 PET Wave 4，你负责 Lane D（纯文档），无前置，且你是**第一个被主控合并**的泳道——先把过时条款钉正，别人才不会照过时判据施工。

开工前读：
1. doc/电子规划/p4/PET-Wave4-派发说明.md 全文
2. doc/电子规划/p4/cards/PET-17-DOCSYNC.md（你的任务书，§0 的 7 条事实必须逐条现采复现）
3. doc/文档索引与效力等级.md §四（L81-L94，重点 L89 与 L92 的矛盾）
4. doc/电子规划/p4/悬浮助手-升级设计.md §5（定案，效力高于卡正文）

核心纪律：**只追加，不删除，不改写历史**。三张卡（PET-8 / PET-10 / PET-14）的过时判据保留原文，用统一引用块 `> **【主控补记 2026-11-16】**` 追加取代说明并注明「勿据此改码」。原因：删掉旧判据就丢失「当时为什么这么写」的线索，而这个项目最值钱的就是判据的演化轨迹。

最容易被你改坏的四件事：
  - `P4落地设计.md`、`架构决策记录.md` D41/D33、`悬浮助手-升级设计.md` §5 是冻结件/真源，本卡零改动。
  - 不许新建空报告充数。
  - `待实现-桌面浮窗语音助手.md` §八 的勾选必须有已存在的原始证据（报告名 + 判据号）支撑；`Voice.vue` 去重项要等 Lane C 的 PET-16-报告 落地，晚于你就写「待补」，不许预测。
  - 计数一律现采（列 `cards/`、`report/` 目录数），不要抄旧文档里的数字；发现编号缺号就如实登记缺号，不要为凑数造占位卡。

可写：`doc/文档索引与效力等级.md`、`doc/电子规划/p4/cards/PET-{8,10,14}*.md`、`doc/电子规划/p4/Tauri桌面壳-说明.md`、`doc/电子规划/p4/待实现-桌面浮窗语音助手.md`（仅 §八）、`doc/电子规划/p4/report/PET-17-报告.md`（新建）。
源码零改动：`git diff --name-only` 必须全部落在 doc/ 下。

必须写进文档的一条防复发事实：几乎每份 report/PET-*.md 自述「未 commit」，但 PET-1~13 的代码与文档**已全部落在 `cdabb29 "p4 optimize"`（2026-11-11）**——报告是时点快照，git 是真源。

必做自证（贴原始输出）：V-1 索引不再自相矛盾（三处计数一致：cards 实数 / report 实数 / 索引声明值）；V-2 索引能 grep 到 PET-15 / PET-16 / PET-17 / PET-Wave4 且各带效力等级；V-3 `git diff -- doc/电子规划/p4/cards/` 只有 + 行（非 `--- a/` 的 `-` 行 0 命中）；V-4 冻结件与源码零 diff；V-5 三处补记均以 `> **【主控补记 2026-11-16】**` 开头（命中数 = 3）；V-6 每个新勾选项都指向一条已存在的证据。

停手上报：某条「过时」判定其实未被定案取代（只是报告口径不一）→ 停，把冲突双方原文贴出来交主控裁决，不许自己判谁对。

禁止 git commit / push / stash / checkout / reset / clean；同检出的其他泳道改动不要碰。
交付物：`doc/电子规划/p4/report/PET-17-报告.md`（新建）。最后回报：改动清单、V 矩阵、待补项。
```

---

## 主控自己跑的（不派给子代理）

1. **G-0**：A1（P6 工具结果账本）验收文档 + 提交 + 并档 master —— Lane A 的硬前置。
2. 四路回报后按 `PET-Wave4-派发说明.md` §6 顺序提交（D → B → C → A，一次一提交，不 push）。
3. **G-5 真壳 J-1~J-12 联合验收**：`cd frontend && npm run tauri dev`（或 `scripts/desktop.ps1 dev`），逐条跑并落报告；重点补 PET-14 的 V-4/V-5/V-6 与 PET-15 的 V-6。跑前先 `cargo test --offline --lib`（已 4 passed）与 `npm run type-check`（已 0 error）确认基线。
4. 全量回归：`py -3.14 -m pytest -q` 对齐 935 passed / 33 skipped，**逐条核对 skipped 原因**（本项目有过一次「7 条被静默跳过却报全绿」的假绿教训）。
