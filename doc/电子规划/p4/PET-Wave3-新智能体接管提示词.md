# PET Wave3 · 新智能体接管提示词包

> 生成于 2026-11-08 18:55，依据本机重装系统后的**实际检测**与 `doc/电子规划/p4/PET-Wave3-派发说明.md`。
> 用途：把 P4「悬浮助手」Wave 3 的开发交给一个全新的智能体会话，且需要多路 agent 并行。
> 本文件是主控文档，不属于 PET-7~PET-13 任何一张卡的改动面；PET-13 做 `git status` 静止核对时若出现本文件，属正常，不判越界。

---

## 0. 怎么用

1. 先开一个**主控会话**，把第 1 节的【提示词 0】整段发过去（它自包含，不依赖本对话历史）。
2. 主控跑完 T0 前置后，按第 2 节**同时开 4 个 agent**，每个粘一份【提示词 1~4】。四份各自自包含，互不通信，只向主控交报告。
3. T1 收齐 → 按第 3 节跑 T2 串行三张 → 最后 T3 收口。
4. 完整七份「逐字投递包裹」原文在 `PET-Wave3-派发说明.md` 第三节；本文件只写**增量**（环境现实、基线修正、阻塞项），两者冲突时以 cards/ 卡片为准，环境事实以本文件为准。

---

## 1. 提示词 0 · 主控 / 协调者（先发这一份）

```text
你是【主控】，接管 Verbot 项目 P4「悬浮助手」Wave 3 的开发编排与联合验收。你不直接写业务代码，负责派发、核对文件所有权、收报告、跑 J-1~J-12。

仓库：C:\Users\Lenovo\Desktop\Verbot
系统：Windows / Windows PowerShell 5.1
项目构成：Vue3+Vite 前端 5175、Spring Boot 4.0.8 / Java 21 后端 8082、FastAPI Python 8000、MySQL 3307、Redis Stack 6380、RedisInsight 8002、Tauri 桌面壳 desktop/src-tauri。Web 登录 demo / VerbotDemo2026!。

【当前进度（2026-11-08 实测，别按旧文档推断）】
- Wave 1-2 的 PET-1~PET-6 已完成，报告在 doc/电子规划/p4/report/。
- Wave 3 共 7 张卡 PET-7~PET-13，report/ 下没有任何 PET-7~13 报告 → 本轮全部未开始。
- 起点：doc/电子规划/p4/cards/PET-7-ACCTMENU.md。主控的最小修复已落盘：frontend/src/components/shell/AppSidebar.vue L532-L536 已是 <button> + @click.stop + aria-haspopup=menu + :aria-expanded；frontend/src/components/AppLayout.vue 里 .menu-scrim 仍是 0 命中 → 唯一代码缺口是 PET-7 动作 6 的遮罩。

【开工前必读（全文，读完再动手）】
  doc/电子规划/p4/PET-Wave3-派发说明.md      ← 七份投递包裹、文件所有权互斥表、串并行编排、跨卡禁令、J-1~J-12
  doc/电子规划/p4/cards/PET-7-ACCTMENU.md   ← 本轮起点
  doc/电子规划/p4/report/PET-6-报告.md §6-5/§6-6、PET-3-报告.md §8/§9、PET-4-报告.md §5.0/§5.8

【编排，不许打乱】
  T0 环境前置
    └─ T1 并行四路：PET-7(账号弹窗/浏览器态) / PET-9(安全区 E2E/真壳) / PET-12(真实 ASR) / PET-11 前半(V-1、V-5 测量，零改动)
         └─ T2 串行：PET-8(pet.rs 缺陷 A/B) ──合入──▶ PET-10(尺寸预设) ──▶ PET-11 后半(R-1~R-3 回归)
              └─ T3 收口：PET-13(README / 索引 / Q-9 / .run 清理)
  三条硬串行：PET-8→PET-10；PET-8→PET-11 后半；PET-12→PET-13 的 .run 段。
  并行前提是文件所有权互斥，不是主题互斥；派发前逐行核对第二节矩阵。

【T0 前置：必须实测，不许假设】
  1. 3307/6380/8002/8082/8000/5175 六端口全监听、两个容器 healthy、demo 可登录。当前服务已由 stack.ps1 拉起；若被回收，在用户自己的 PowerShell 窗口跑 .\scripts\stack.ps1 start -WithAi（已监听端口会跳过）。
  2. git --version。已装**独立版 Git 2.56.0.windows.4**（MinGit，`D:\Git\cmd\git.exe`），User PATH 已切到 `D:\Git\cmd`，不再依赖 WorkBuddy 自带的 PortableGit；实测 status / diff / show 全可用。
  3. cd frontend; npm run type-check —— 2026-11-08 19:14 实测 **EXIT=0（0 error）**，欠账 Q7 已关闭；脚本在 package.json:11，开工时仍复跑一次并贴原始输出。
  4. 真壳可行性：Rust **stable 1.99.1**（rustc / cargo / clippy）+ VS 2022 C++ 生成工具 + Windows 11 SDK 10.0.26100.0 **全部已装**；19:46 实测普通 PowerShell 下 `rustc` 编译最小程序 EXIT=0 且能运行（rustc 自动定位 MSVC/SDK，无需 vcvars）→ `cargo build` 链接前置已通，项目本体 `desktop/src-tauri` 下已实跑 **EXIT=0 / 1m56s**（详见 4.1）。`desktop/src-tauri/target/debug/verbot-desktop.exe` 与 `target/release/verbot-desktop.exe` 是重装前留下的产物，先实测能否直接启动真壳（Alt+Space 唤 pet、pet_get_diagnostics 有返回）。起不来就把 PET-8/PET-9/PET-10/PET-11 标为「环境阻塞，未联调」，不许伪造数据，也不许用浏览器态截图冒充真机。
  5. 基线修正（最容易踩的坑）：工作区有大量未提交改动，HEAD=dde5507，40+ 文件 M/D/RM，其中就含 AppLayout.vue、AppSidebar.vue、stores/ui.ts。因此各卡写的「git diff 只允许 1~2 个 hunk」判据相对 HEAD 必然不成立。每张卡开工前必须先存一份基线快照（git diff -- <白名单文件> 存到 .run/ 或记录文件哈希），验收对比的是「本卡新增了什么」，不是「相对 HEAD 改了什么」。
  6. git status 里中文路径在 PowerShell 5.1 下会乱码（编码问题），ASCII 路径验收不受影响；需要看中文路径时先设 [Console]::OutputEncoding 与 $OutputEncoding 为 UTF-8。

【铁律（跨卡，详见派发说明第六节）】
  - p4/cards/** 禁改；每张卡只写自己的白名单路径；报告各自独占 report/PET-n-报告.md。
  - 密钥 / .env 只允许判断「有没有」，不允许读取或回显值（用户明确要求）。
  - 禁止 mock / stub / 假 8000 服务并据此声称联调通过；禁止改 MAX_RECORDING_MS / MAX_UPLOAD_BYTES 等口径常量让测试变容易。
  - 账号面板只修不重写；.menu-scrim 只能是新类名、z-index 只有 79、背景只能 transparent、不许 Teleport、不许复用或修改既有 .scrim。
  - 「点击说话，再按一次结束」是用户裁决的语义，禁止改成 pointerdown/up。
  - Tauri 方法名不确定时先打印真实可用列表，禁止凭报告造不存在的 API。

【交付与验收】
  每张卡一份 doc/电子规划/p4/report/PET-n-报告.md，贴原始输出；没测就写「未实测」，绝不写「通过」。
  七张合入后按派发说明第五节一次跑完 J-1~J-12，其中 J-8 的 git status 口径按上面第 5 条的基线快照执行。
```

---

## 2. T1 · 并行四路 agent 提示词（各开一个会话，逐份复制）

> 四份互不通信，各自只写自己的白名单文件；若发现必须碰别人的文件 → 停手上报主控，不要自行放宽。

### 提示词 1 · AG-SHELL-ACCOUNT（PET-7，本轮起点）

```text
你是【AG-SHELL-ACCOUNT】，执行 PET-7「侧栏账号面板弹窗收口」，这是 Wave 3 的第一张卡。

仓库：C:\Users\Lenovo\Desktop\Verbot
环境：Windows / PowerShell 5.1；Web http://localhost:5175；登录 demo / VerbotDemo2026!
先读（全文，读完再动手）：
  doc/电子规划/p4/cards/PET-7-ACCTMENU.md        ← 本卡唯一权威，动作 1-7 逐条做
  frontend/src/components/AppLayout.vue          （L226 / L303-L339 / L425-L435）
  frontend/src/stores/ui.ts                      （L32 / L41 / L78-L93）
  frontend/src/components/shell/AppSidebar.vue   （L529-L540）
基线（2026-11-08 已复核，别重复排查）：AppSidebar L532-536 已是 <button> + @click.stop="ui.toggleUserMenu($event)" + aria-haspopup + :aria-expanded；AppLayout 里 .menu-scrim 命中 0 次；class="scrim" 命中 1 次（L238）；.menu 的 z-index:80 在 L430。主控最小修复已落盘，本卡不重写弹窗，只做收口验收 + 补遮罩缺口。

【可写】
  frontend/src/components/AppLayout.vue —— 仅两件事：新增 .menu-scrim（模板 1 行 + 样式 1 块，写法只有卡片动作 6 那一种）；以及仅当动作 5 判定被盖住时改 .menu 的 z-index 单值。其余一行不动。
  frontend/src/components/shell/AppSidebar.vue —— 仅在「修复被证伪」时回退 L529-L540 这一处。
  doc/电子规划/p4/report/PET-7-报告.md —— 新建，本卡交付物。
【禁止】
  重写菜单模板 / 菜单样式 / <Transition name="drop">；加 Teleport；改 ui.userMenuStyle()；改 stores/ui.ts；改侧栏其它菜单、.side__upgrade、主题与退出按钮。
  复用或修改既有 .scrim（那是 ≤768px 抽屉遮罩，z-index:55，绑 ui.closeSide()）。
  把 .menu-scrim 写成 transparent 以外的背景、或 z-index 取 79 以外的值；不许 tabindex / 抢焦点 / 焦点陷阱。
  删除 L226 .shell 上的 @click="ui.closeUserMenu()"（遮罩是多一条关闭路径，不是替换）。
  把「既有断线」说成「最近被改坏」——git show HEAD 证明 HEAD 也是 RouterLink。
【任务】按卡片动作 1-7 顺序：
  1. 只读复核落盘；2. cd frontend; npm run type-check 必须 0 error（package.json:11，贴原始输出）
  3. 浏览器态 A-1~A-8 逐项取证（点击后等 ≥300ms 让 Vue patch 完成，否则 .menu 查到 null 会误判）
  4. 窄屏 ≤768px 抽屉态 4 步必测，判据是「两步关闭」：面板先关、抽屉后关
  5. 遮挡矩阵只登记；只有实测证明 ToolPermissionDialog 压住面板且挡住正常操作，才允许把 .menu 的 z-index 由 80 改 90，并写明改前改后、复跑 A-1/A-3/A-7
  6. 用户已裁决「需要遮罩」→ 按动作 6 唯一写法加 .menu-scrim（作为 .menu 的兄弟节点，插在 L303 Transition 之前；inset:0 / z-index:79 / transparent）
  7. 写报告，必须含三条真实原因、A-1~A-8 与窄屏原始取证、遮罩模板 1 行与样式 1 块原文、getComputedStyle 的 zIndex/position/background 三值、「点侧栏需两次」的行为代价、type-check 原始输出
【验收（贴原始输出）】
  Select-String：toggleUserMenu 命中 1、aria-haspopup 命中 1、RouterLink to="/profile" 命中 0
  Select-String -Pattern 'menu-scrim' 命中 2；class="scrim" 仍为 1
  getComputedStyle：zIndex=79 / position=fixed / background 透明
  git status --short 只出现白名单路径
【基线修正，务必执行】工作区有 40+ 未提交改动（HEAD=dde5507），AppLayout.vue 相对 HEAD 本来就有既有改动。卡片里「git diff 只允许 .menu-scrim 两处 hunk」的判据必须改成相对本卡开工前的快照：动手前先存 git diff -- frontend/src/components/AppLayout.vue > .run/pet7-applayout-before.diff（或记录文件哈希），结束时对比「本卡新增了什么」，不要拿相对 HEAD 的 diff 判越界。
【环境提示】git 已是独立版 `D:\Git\cmd\git.exe`（2.56.0），User PATH 已配好，重开窗口直接可用；若报「找不到 git」，先重开窗口或显式用该完整路径，不要跳过 git 验收。`npm run type-check` 基线已实测 0 error。
【上报（停手，不要自作主张）】
  窄屏下面板被抽屉自身裁剪 → 只登记上报，不改 .scrim 绑定、不改 .side__scroll 的 overflow
  type-check 报错 → 贴原始报错停手，不许加 as any 抹平
  若判断「必须改 .scrim / 必须 Teleport / 必须把 .menu 提到 90 以上」才成立 → 停手给理由与候选
  发现「原本会弹窗」的其它历史证据 → 贴出来可修正结论，但不许编历史
```

### 提示词 2 · AG-ASR-REAL（PET-12）

```text
你是【AG-ASR-REAL】，执行 PET-12「真实 ASR 端到端联调」。

仓库：C:\Users\Lenovo\Desktop\Verbot
环境：Windows / PowerShell 5.1；Web http://localhost:5175；FastAPI 8000 必须真起；登录 demo / VerbotDemo2026!
先读（全文）：
  doc/电子规划/p4/cards/PET-12-ASR-REAL.md（本卡权威）
  doc/电子规划/p4/report/PET-4-报告.md §5.0 / §5.8
  frontend/src/composables/useDictation.ts、frontend/src/components/workbench/ComposerBar.vue、frontend/src/api/voice.ts、ai-python/app/services/asr.py
基线：PET-4 的跨端口 mock 已杀；前端与 ai-python 均无 mock；Composer 走整段非流式。本机 ai-python/.env 里 DASHSCOPE_API_KEY / ASR_PROVIDER / ASR_LOCAL_BASE_URL / INTERNAL_KEY / JWT_SECRET 五个键都存在（只允许判断有没有，禁止读取或回显值）；E:\model 下可能有本地模型。

【可写】frontend/src/composables/useDictation.ts；frontend/src/components/workbench/ComposerBar.vue（仅两处白名单：动作 8 的 primary_label 一行文案、仅 AS-4 实测失败时的 L552-L561 / L582-L595）；doc/电子规划/p4/report/PET-12-报告.md（新建）
【禁止】改 api/voice.ts / utils/audio.ts / ai-python/** / contracts/** / Voice.vue；起任何 mock/stub/假 8000 服务并据此声称通过；改 MAX_RECORDING_MS 或 MAX_UPLOAD_BYTES；把麦克风键改成 pointerdown 开始 + pointerup 结束（用户裁决保持「点击说话，再按一次结束」）；改 primary_action() / open_voice() 的分支逻辑。
【任务】按卡片动作 0-8：0 起真服务（查 8000 占用 → 探活 → 云端不可用则按 ASR_PROVIDER=local + ASR_LOCAL_BASE_URL 降级，两者都不可用就停手上报）→ 1 基线 grep 证明无替身 → 2 AS-2 真实 wav 端到端（先跑，最快暴露环境问题）→ 3 AS-1 五句中文准确率 → 4 AS-3 真等 60s 自动停 → 5 AS-4 IME 组合期 a/b → 6 AS-5 空结果 a/b → 7 超时口径判决（本地 20s vs axios 60s，实测 >20s 才改成 65000）→ 8 只取证 MIC-1~MIC-5，并把 primary_label 的「按住说话」改成「开始听写」（全卡唯一 1 行文案改动）。
【验收（贴原始输出）】provider 与探活原始值（不回显密钥）；两条 grep 为 0；AS-1~AS-5 逐项操作+结果+判定；AS-3 秒表读数；动作 7 判决数值；MIC-1~MIC-5；Select-String「按住」0 次、「开始听写」1 次；git diff -- ComposerBar.vue 只有 1 hunk；cd frontend; npm run type-check（若改过 useDictation.ts 必跑）；git status --short 只出现白名单路径（判据按本卡开工前的基线快照，工作区本来就有 40+ 未提交改动）。
【上报（停手）】云端与本地都不可用 → 写「五项仍未实测」，禁止 mock；401 且登录态被清 → 先查两侧 JWT_SECRET 是否一致，不许改 api/voice.ts 绕开；准确率不达标 → 只记录，不许调 prompt / 预处理刷分。
```

### 提示词 3 · AG-PET-SAFEZONE-E2E（PET-9）

```text
你是【AG-PET-SAFEZONE-E2E】，执行 PET-9「安全区端到端联调」。

仓库：C:\Users\Lenovo\Desktop\Verbot
环境：Windows / PowerShell 5.1；必须用 Tauri 桌面真壳，禁止用浏览器态冒充联调；Web 5175 / Java 8082 / Python 8000 需齐活
先读（全文）：
  doc/电子规划/p4/cards/PET-9-SAFEZONE-E2E.md（本卡权威）
  doc/电子规划/p4/report/PET-3-报告.md §8 / §9
  frontend/src/composables/useSafeZone.ts、useSafeZoneReporter.ts、frontend/src/components/shell/SafeZoneReporter.vue、AppLayout.vue L357-L358
基线：PET-3 全程 __TAURI__ 缺失，上报链路 no-op，本条链路从未真跑过。

【开工前强制环境判定（2026-11-08 19:46 实测）】Rust stable 1.99.1、clippy、VS 2022 C++ 生成工具、Windows 11 SDK 10.0.26100.0 **全部就绪**，普通终端 `rustc` 最小链接 EXIT=0；`desktop/src-tauri` 下 `cargo build` 已实跑 EXIT=0（1m56s）。`desktop/src-tauri/target/debug/verbot-desktop.exe` 与 `release/verbot-desktop.exe` 是重装前产物，本卡只测量、不编译，可先试直接启动。先实测真壳能否启动、Alt+Space 能否唤出 pet、pet_get_diagnostics 能否返回。起不来就停在 T0，报告里如实写「本条链路仍未联调（环境阻塞）」，不许退回浏览器态、不许伪造 JSON。
【可写】frontend/src/composables/useSafeZone.ts / useSafeZoneReporter.ts（仅动作 6 条件性增补）；doc/电子规划/p4/report/PET-9-报告.md（新建）。默认零源码改动。
【禁止】改 pet.rs / hit.rs；改 stores/pet.ts 对外签名；改 AppLayout.vue；为了「让 forbidden_count 变 3」去改选择器或常量（COMPOSER_TOP_GAP / TITLEBAR_SLOT / MIN_VIEWPORT）；用浏览器态截图当证据。
【任务】按卡片动作 1-6：pet_get_diagnostics 确认 safe_reported_at 有值 → E1-E6（E1 forbidden_count==3；E3 dialog +1；E4 .side.is-open 桌面端永不命中；E5 最小化恢复重报；E6 改 DPR 触发重建）→ J-1~J-3（composer 屏幕物理矩形打进 pet_move_to 应被拒，左移出应成功）→ ≤768px 宽 1400→700→1400 记录条数变化（必须真机）→ Q-16 穿透态 cursor_local 三判据 → 仅当构造出「尺寸变但 class/style 不变」的漏报才加 ResizeObserver（复用 schedule() 去抖、卸载 disconnect）。
【验收】pet_get_diagnostics 前后 JSON 原文；E/J/窄屏/Q-16 逐项操作+数值+判定；600ms 内是否完成重报（DEBOUNCE_MS=120 实际表现）；git status --short 只出现白名单（按开工前基线快照判定）。
【上报（停手）】真壳起不来 → 停，不许退回浏览器态；forbidden_count 不是 3 → 贴 JSON 原文与 DOM 实测，别自己改选择器；发现必须改 Rust 才能让 J-x 成立 → 停，交主控。
【注意】PET-8 若先合入会改变 main_origin，进而改变禁区坐标；届时由主控通知你复跑一次 E1/E3，列进 J 表。
```

### 提示词 4 · AG-PET-DPI（PET-11 前半，纯测量、零源码改动）

```text
> **【2026-11-08 22:13 用户裁决更新，优先于本文件下方所有 V-1 相关要求】**「100% 这个不做」→ V-1（系统缩放 150%→100%）判**环境不可达／豁免**，不补测、不列为待办、不上报「需用户决策」、不改系统缩放；11-04 的旧裁决「你切成 100%，我实测」作废。V-5（双屏异缩放）因本机 `monitor_count=1` 维持未实测，也不再补测。**豁免 ≠ 通过**，不得宣称多 DPI 已修复。PET-11 已结项，裁决登记见 `report/PET-11-报告.md` §8。

你是【AG-PET-DPI】，执行 PET-11 的 T1 前半：V-1 / V-5 补测。R-1~R-3 回归是 T2 后半，必须等 PET-8 合入，本轮不做。

仓库：C:\Users\Lenovo\Desktop\Verbot
环境：Windows / PowerShell 5.1；需要主窗口与 pet 窗口都拉起来
先读（全文）：
  doc/电子规划/p4/cards/PET-11-DPI-RETEST.md（本卡权威）
  doc/电子规划/p4/report/PET-6-报告.md §4.2 表 / §4.3 边界（必须原样复述）
  .run/petwin.ps1（注意：scripts/ 下没有这个脚本，别去找）
基线：V-1 / V-5 从未实测；V-2 已通过（含数值）；V-3/V-4 仅部分路径。

【可写】仅 doc/电子规划/p4/report/PET-11-报告.md（新建，唯一交付物）。本卡零源码改动。
【禁止】改任何源码；替 PET-8 修 bug；用非 PMv2 进程读数；把「100% 下 scale=1」当 V-2 证明（§4.3 边界原文必须保留）。
【任务】动作 1-2：先用 SetProcessDpiAwarenessContext([IntPtr](-4)) 再 GetDpiForWindow，96=100% / 144=150%，两个数都贴出来（不设 PMv2 读数会被 ÷1.5）；再跑 V1-a~V1-d + V-5（起点 / 右下角 4 次读回 / 左上角 / 禁区回退且落点再判一次）。
【验收】PMv2 与 DPI 读数原文；每个采样点坐标序列；V-1 / V-5 逐项判定；git status --porcelain 必须为空（零改动自证）。注意工作区本来就有 40+ 未提交改动，所以「为空」这条判据同样要按开工前的基线快照来判定，报告里写清对比方法。
【环境判定】2026-11-08 19:46 环境已全部就绪：Rust stable 1.99.1 + VS 2022 C++ 生成工具 + Windows 11 SDK 10.0.26100.0，`cargo build` 实跑 EXIT=0（1m56s）。本卡是纯测量，可用 `desktop/src-tauri/target/{debug,release}/verbot-desktop.exe` 旧产物或新构建产物直接起真壳。先实测能否启动；无法构造 150% DPI 或真壳起不来 → 如实写「环境不可达，V-1 仍未测」，不许用浏览器态代替。
【上报】读数与 PET-6 基线矛盾 → 贴两侧原文，别自行解释；PET-8 未合入 → R-1~R-3 写「待复跑」，不许自己改代码。
```

---

## 3. T2 / T3 串行提示词（不并行）

直接复制 `PET-Wave3-派发说明.md` 第三节里这三份原文，代号分别是：

| 顺序 | 代号 | 卡 | 附加约束（本文件增量） |
|---|---|---|---|
| T2-1 | AG-PET-GEOM | PET-8 | 环境已就绪：`cargo build` 实跑 EXIT=0（1m56s），`cargo clippy` 可用 → 本卡必须真跑 `cargo build / clippy` 并贴原始输出，不许用旧 exe 冒充「已构建通过」 |
| T2-2 | AG-PET-SIZE | PET-10 | 必须确认 PET-8 已合入再起；150% 裁剪判决必须在修好的几何上测；碰 pet.rs 时只追加 `PetShared.size`，不许覆盖 PET-8 的 `animating` |
| T2-3 | AG-PET-DPI 后半 | PET-11 R-1~R-3 | 依赖 PET-8 合入后的窗口行为 |
| T3 | AG-DOC-CLOSEOUT2 | PET-13 | 最后跑；前置是 PET-7~PET-12 各有报告、PET-11 已用完 `.run/petwin.ps1` 与 `pet1-baseline.txt`；`git status` 静止核对需按基线快照口径，且本提示词文件本身属主控文档、不算越界 |

---

## 4. 接管时必须知道的现实（2026-11-08 实测，别按旧文档推断）

| 项 | 事实 |
|---|---|
| 服务 | 3307 / 6380 / 8002 / 8082 / 8000 / 5175 六端口全监听，两个容器 healthy；Java `/health` UP、FastAPI `/docs` 200、Vue 200。服务由工具会话拉起，父 shell 已退出，当前是孤儿进程；若被回收，在用户自己的 PowerShell 窗口重跑 `.\scripts\stack.ps1 start -WithAi` |
| 执行策略 | `CurrentUser = RemoteSigned`，`.ps1` 可直接用脚本名调用；重装时是 Restricted，别再当成故障 |
| Node | `D:\Nodejs`（Node 26 / npm 11）已加入 User PATH；`npm.cmd` 指向 `D:\Nodejs\npm.cmd`。工具会话里可能优先命中 `C:\Users\Lenovo\.workbuddy\binaries\node\versions\22.22.2-6\npm.cmd`，不是项目基线 |
| Git | **已装独立版** `D:\Git\cmd\git.exe` 2.56.0.windows.4（MinGit 绿色版，19:10 从 npmmirror 下载解压），User PATH 已切到 `D:\Git\cmd` 并移除 WorkBuddy 的 PortableGit 条目 → **不再依赖 WorkBuddy**。实测 `status`(94 行) / `diff` / `show` 全可用，HEAD=`dde5507` |
| Rust / MSVC | **全部已装**：stable 1.99.1（rustc / cargo / clippy，`%USERPROFILE%\.cargo\bin` 在 User PATH，rsproxy sparse 镜像）+ VS 2022 C++ 生成工具（MSVC 14.44.35207）+ Windows 11 SDK 10.0.26100.0。19:46 实测普通终端 `rustc` 最小链接 EXIT=0、`desktop/src-tauri` 下 `cargo build` **EXIT=0 / 1m56s / Finished dev profile**（唯一警告是删不掉增量编译锁文件，无害）。WebView2 Runtime 157.0.4341.42 已装。`target/{debug,release}/verbot-desktop.exe` 产物在，真壳能否直接启动仍须实测 |
| 前端基线 | `cd frontend; npm run type-check` 19:14 实测 **EXIT=0 / 0 error**，欠账 Q7 已关闭 |
| 工作区 | 40+ 文件 M/D/RM 未提交，含 `AppLayout.vue` / `AppSidebar.vue` / `stores/ui.ts` / `ComposerBar.vue` / `desktop/src-tauri/src/lib.rs`。所有卡的「git diff 只允许 N 个 hunk」必须改成相对**开工前快照** |
| 密钥 | `ai-python/.env` 里 DASHSCOPE_API_KEY / ASR_PROVIDER / ASR_LOCAL_BASE_URL / INTERNAL_KEY / JWT_SECRET 键都存在；**只允许判断有没有，禁止读取或回显值**（用户明确要求） |
| 中文输出 | PowerShell 5.1 下 git status 的中文路径、docker 表格中文会乱码，属编码问题，不影响 ASCII 路径验收 |
| 报告现状 | `report/` 已有 PET-1~PET-6 及 T44/S1/S3/S4 报告；**没有** PET-7~PET-13 报告 |

---

## 4.1 环境补齐进度（2026-11-08 19:46：全部就绪）

**已完成**（工具会话非管理员，能做的都做了；最后一步 MSVC 由用户以管理员身份执行）：

| 项 | 结果 |
|---|---|
| 独立 Git | 从 npmmirror 下 `MinGit-2.56.0.4-64-bit.zip`（38 MB）解压到 `D:\Git`；User PATH 切到 `D:\Git\cmd` 并移除 WorkBuddy 的 PortableGit 条目 → 不再依赖 WorkBuddy。`git --version` = 2.56.0.windows.4，仓库 `status` / `diff` / `show` 全可用 |
| Rust | 先设 User 级 `RUSTUP_DIST_SERVER=https://rsproxy.cn`、`RUSTUP_UPDATE_ROOT=https://rsproxy.cn/rustup`，再 `D:\Tools\rustup-init.exe -y --default-toolchain stable --profile default`（2 分 22 秒，EXIT=0）→ rustc / cargo 1.99.1、clippy 0.1.99，`%USERPROFILE%\.cargo\bin` 已进 User PATH |
| crates.io | `C:\Users\Lenovo\.cargo\config.toml` 已写 rsproxy sparse 镜像（`replace-with = 'rsproxy-sparse'`） |
| 前端基线 | `cd frontend; npm run type-check` → EXIT=0 / 0 error |
| VS 引导程序 | `D:\Tools\vs_BuildTools.exe`（4.3 MB，17.14.37827.9，微软签名 Valid）已下载并校验 |
| MSVC + SDK | **19:46 安装完成**：`bootstrap EXIT=0`、`vcvars64.bat : True`、`Windows SDK : True`、`link.exe : ...\VC\Tools\MSVC\14.44.35207\bin\Hostx64\x64\link.exe`、`[OK] MSVC toolchain ready`。`Windows Kits\10\Lib / Include / bin` 均有 `10.0.26100.0` |

**关键实测（19:46）**：在**普通 PowerShell**（不进 Developer Prompt、不跑 `vcvars64.bat`）下 `rustc` 编译最小程序 `EXIT=0`、生成 exe 且运行输出 `msvc-link-ok` → rustc 自己找到了 MSVC/SDK，`cargo build` 的链接前置已通，不需要额外环境变量。项目本体 `desktop/src-tauri` 下 `cargo build` 也已实跑：走 rsproxy 下载约 230 个 crate，编译 **1m56s**、`Finished dev profile`、EXIT=0（仅一条「删除增量编译锁文件被拒绝访问」的无害警告）。

**历史坑（换机器时留意）**：19:26 首次安装同时跑了两个 `vs_BuildTools.exe`（19:23:35 / 19:24:27）+ 两个 `setup.exe`，互相把 `C:\Program Files (x86)\Microsoft Visual Studio\Installer` 锁住 → 弹「无法将文件安装到目标位置…文件夹已被另一个程序锁定」。当时 vswhere 只注册半残实例（`state=13`、`complete` 空），`link.exe` / `vcvars64.bat` / `Windows Kits\10\Lib` 全缺。工具会话非管理员，杀不掉这些管理员进程（`Stop-Process` 拒绝访问）。修复方式 = 一键脚本先清残留、只起一个实例。

**复现命令备查**（管理员 PowerShell，**只跑一次**，别双击引导程序、别开第二个窗口）：

```powershell
powershell -ExecutionPolicy Bypass -File D:\Tools\install-vcbuildtools.ps1
```

脚本会：结束残留安装器进程 → 检测挂起重启（`PendingFileRenameOperations` 本机为 True，建议先重启）→ 只启动一个 `vs_BuildTools.exe --quiet --wait --norestart --add Microsoft.VisualStudio.Workload.VCTools --includeRecommended` → 校验 `vcvars64.bat` / `Windows SDK Lib` / `link.exe` 并打印结论。约 1~3 GB / 10~30 分钟；本机 19:32:53 启动、19:46 结束，其中 Windows 11 SDK 的 cab 下载占大头（159+ 个 / 470+ MB，约 0.9 MB/s，6 次 CDN 失败均自动重试成功）。

仍报锁定就依次升级（同样管理员、各跑一次）：

```powershell
powershell -ExecutionPolicy Bypass -File D:\Tools\install-vcbuildtools.ps1 -DeepClean       # 官方 InstallCleanup -full
powershell -ExecutionPolicy Bypass -File D:\Tools\install-vcbuildtools.ps1 -ResetInstaller   # 重命名 Installer 目录，让引导程序重建
```

`VCTools` 工作负载含 MSVC v143 + Windows 11 SDK。**别改走 `windows-gnu` 工具链**：项目旧产物是 MSVC，换 ABI 会引入新坑。

装完**重开终端**验证：

```powershell
rustc -V; cargo -V
cd C:\Users\Lenovo\Desktop\Verbot\desktop\src-tauri
cargo build
```

**环境已全部就绪，没有剩余阻塞**：PET-7 / PET-12 可开工（浏览器态，不需要 Rust）；PET-9 / PET-11 可先试 `target\release\verbot-desktop.exe` 旧产物、也可 `cargo build` 重建真壳；PET-8 / PET-10 不再有环境阻塞，但仍须贴 `cargo build` / `clippy` 原始输出。

**下载源备查（换机器时复用）**：Rust 入口 `https://rustup.rs`，rustup-init 直链 `https://static.rust-lang.org/rustup/dist/x86_64-pc-windows-msvc/rustup-init.exe`；备选镜像清华 `https://mirrors.tuna.tsinghua.edu.cn/rustup`、中科大 `https://mirrors.ustc.edu.cn/rust-static`、阿里云 `https://mirrors.aliyun.com/rustup`。Git 国内镜像 `https://registry.npmmirror.com/binary.html?path=git-for-windows/`、清华 `https://mirrors.tuna.tsinghua.edu.cn/github-release/git-for-windows/git/`，官方 `https://git-scm.com/download/win`。VS Build Tools `https://visualstudio.microsoft.com/visual-cpp-build-tools/`。

---

## 5. 并行铁律（发给每个 agent 前逐条核对）

1. **文件所有权互斥**是并行的唯一前提，逐行核对派发说明第二节矩阵；越界即停手上报。
2. `p4/cards/**` 任何卡都禁改；`report/PET-n-报告.md` 各自独占。
3. 三条硬串行不许打乱：PET-8→PET-10、PET-8→PET-11 后半、PET-12→PET-13 的 `.run` 段。
4. 跨卡九条禁令见派发说明第六节，尤其：自死锁禁令、mock 禁令、重建 `capabilities.json` 禁令、不重写账号菜单禁令、不造 Tauri API 禁令、`.menu-scrim` 遮罩禁令、点击语义禁令、PET-10 覆盖禁令。
5. 未实测写「未实测」，绝不写「通过」；所有验收贴原始输出。
6. 七张合入后由主控按派发说明第五节一次跑完 J-1~J-12。
