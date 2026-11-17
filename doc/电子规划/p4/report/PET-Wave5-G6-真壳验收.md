# PET Wave 5 · G-6 真壳联合验收报告

- 门禁：**G-6（主控独占，不派子代理）** · 2026-11-17 19:15–20:00 · 真壳（非浏览器态）
- 被测构建：`desktop/src-tauri/target/debug/verbot-desktop.exe`，文件时间戳 `2026-11-17 19:15:33`、`13528576 bytes`，进程 pid=72580、启动 `19:15:36`，路径实测一致（D-3 注释级改动随本次重建编译，无功能差异）
- 被测提交：Wave 5 合入序列 `5af0b83`(PET-19 任务状态生产者) → `de2d5c8`(PET-20 silhouette 命中区/D-5) → `a04eab0`(PET-21 尺寸冷启动+夹紧/D-2·D-4) → `c815846`(PET-22 测试类型门禁扩面) → `7bf5d3e`(D-3 hit.rs 注释同步)
- 判据来源：Wave 5 四张卡为**聊天交付的派发提示词**（未落 `cards/`，与 P6 卡同模式，见索引 L93），其真壳验收项逐条写在各自报告的「未闭合」节，本门禁据此复核：
  - `PET-19-报告.md` §6.6 —— success/fail/idle 真后端 E2E、真实 JSON 事件原文、真壳 `pet://state` 预览、成功/告警端到端时序
  - `PET-20-报告.md` §6.1/6.2/6.3/6.5 —— J-6 轮廓偏差 <8px 多帧复测、读回时序与「是否长期停保守矩形」、上报节奏、FPS≥30
  - `PET-21-报告.md` §0 —— D-2 四档 reload 保持（含 100% 冷启动）、D-4 工作区夹紧
  - `PET-22-报告.md` —— `src`+`tests` 双类型门禁 0 error、索引份数一致
  - 沿用 G-5 §4 第 1 项 —— J-7 人工键盘 / 60s / IME（仍未闭合）
- 被测栈：`ai-python` 8000（pid 66552，**stale**，启动 11-16 22:01 早于 PET-19 提交，无 `--reload`）/ Java 8082（72320）/ Vite 5175（77340）/ MySQL 3307 / Redis 6380；本门禁**未重启任何服务**
- 取证通道：WebView2 CDP `127.0.0.1:9222`（`Runtime.evaluate` `awaitPromise=true` 直接取异步结果 + `Page.captureScreenshot` 取真实合成像素）；几何读数走 Tauri 全局 API 的**模块函数** `window.__TAURI__.window.currentMonitor()`（见 §1 第 3 条）；像素 alpha 包围盒用 PIL（`py -3.14`）实测，**不用合成 DOM 事件冒充真机**
- 复测脚本：`.run/g6-shot.ps1`（截图）、`.run/g6-alpha.py`（alpha 包围盒 + 逐边偏差）、`.run/cdp-eval.ps1`（求值）；截图 `.run/g6-b1..b5.png`

## 0. 结论速览

| 项 | 判据 | 判定 | 一句话依据 |
| --- | --- | --- | --- |
| **B / J-6 轮廓偏差** | 命中区与视觉边界 <8px（真壳多帧） | **FAIL（未闭合）** | 权威 IPC 命中区**事件门控、待机冻结**：5 帧偏差 11.0~16.7px 全 >8；冷启动后停在 55%/90% 保守矩形（b1=14.7px，下沿恒越界）。D-5 源修复本身生效，但 PET-20 §6.3 上报节奏缺口未补 |
| B / FPS | ≥30fps | **PASS** | rAF 实测 `166 帧 / 1011ms ≈ 164fps` |
| B / 采样健康 | 无连续读回失败 | **PASS（采样成功）** | dispatch 后 IPC=实测 bbox、`isFallback=false`、DOM 逐帧跟随；未触发 `[pet] 轮廓采样连续失败` 告警 |
| B / 保守矩形滞留 | `hit_regions` 不长期停保守矩形（§6.2 预警） | **FAIL** | 冷启动→待机期间 IPC 长期停 `81,26,198,468`（=55%/90% 回退），正是 §6.2 点名要留意的现象 |
| **C / D-2** | 100% 冷启动也下发 + 四档 reload 保持 | **PASS** | 四档尺寸精确 `162×234 / 270×390 / 540×780 / 810×1170`；`stored=1@150%` reload→`540×780`；`stored=0.5` reload→`270×390` |
| **C / D-4** | 任意档中心锚定后夹回工作区 | **FAIL（未闭合）** | `clamp_to_work_area` 守卫读 `win.currentMonitor`（实例方法）=`undefined`→恒返回 null；150% 从底部停靠中心锚定→`overflow_bottom=97px` 离屏，`clamp_target_y=430` 未生效 |
| **E / 类型门禁** | `src`+`tests` `vue-tsc` 0 error | **PASS** | `SRC_EXIT=0`、`TESTS_EXIT=0` |
| E / 测试套件 | vitest 全绿无跳过 | **PASS** | `5 文件 126/126 passed，0 skipped`（1.02s） |
| E / 索引份数 | 与实测一致 | **PASS** | report 实测 **31**，索引 L93「现采 31 份」一致；cards 25 |
| **A / PET-19 E2E** | success/fail/idle 真触发 + 完整闲聊链路 | **未闭合（需授权重启 Python）** | stale 66552 早于 A 提交、无 `--reload`；DASHSCOPE/JWT 仅布尔判断**均存在**；破坏性 kill 待主控确认，**不 mock** |
| **J-7** | Composer 真输入 / 60s 自动停 / IME 组合期不写穿 | **未闭合（需人工）** | 需真人键盘与自然计时，脚本合成不可靠，不代跑 |
| D-3 | hit.rs 注释同步 `inner_position` 语义 | **PASS（已提交 7bf5d3e）** | 纯注释级，随真壳重建编译，零功能改动 |

**一句话总结**：Wave 5 的 **C/D-2、E、D-3 真壳通过**；**B/J-6 与 C/D-4 两条 G-5 遗留缺陷的修复在真壳上未生效/未闭合**（B 源修复对但上报节奏缺口仍在、C 夹紧代码因 API 误用运行时不可达）；**A 的真后端 E2E 与 J-7 人工项尚未跑**（分别需授权重启 Python、需用户在场）。

## 1. 测量口径（先钉死，否则数越算越离谱）

1. **两套单位**：浮窗 100% 档 = **360×520 CSS / 540×780 设备像素**（`devicePixelRatio=1.5`）。`Page.captureScreenshot` 的 PNG 是**设备像素**（实测 `g6-b*.png` = 540×780），`pet_get_diagnostics().hit_regions`、`getBoundingClientRect()`、`hit_rect`（`PetStage.vue:100` 注释「viewport CSS px」）全是 **CSS 像素**，比对必须先 `/1.5`。三者同坐标空间（`.pet-stage` 根实测 `STAGE=0,0,360,520`，viewport 原点=客户区原点）。
2. **显示器**：`currentMonitor()` 实测 `workArea=(0,0,2560,1600)`、`scaleFactor=1.5`（全屏无任务栏内缩）。`pet_move_to`/`outerPosition` 用**屏幕物理像素**。
3. **Tauri v2 全局 API 形状（D-4 根因，本轮实测钉死）**：`window.__TAURI__.window.getCurrentWindow()` 返回的 Window **实例**有 `outerPosition/innerSize/scaleFactor`（均 `function`），但 **`currentMonitor` 在实例上是 `undefined`**；显示器 getter 是**模块函数** `window.__TAURI__.window.currentMonitor()`（`function`）。探针原文：
   ```
   win=yes | inst.currentMonitor=undefined | mod.currentMonitor=function
           | inst.outerPosition=function | inst.innerSize=function | inst.scaleFactor=function
   ```
   `PetWindow.vue:326` 的守卫 `if (!win?.currentMonitor || ...) return null` 恰好测了实例上不存在的那个 → **夹紧恒不可达**。
4. **命中区两条路径要分开看**：`PetStage.vue` 的 rAF 循环每 ~200ms 把实测 bbox 写进 `hit_rect.value` → 驱动 DOM `.pet-stage__hit`（**实时跟随**）；而 `rect()`（`:202-217`，优先 `tracker.current`，未采到才回退 55%/90%）只被 `PetWindow.collect_regions()` 在**事件**（状态/resize/菜单/可见性）触发 `schedule_emit()` 时读取 → `pet_report_hit_regions` 上报（**事件门控**）。**Rust 的 `set_ignore_cursor_events` 用的是 IPC 上报值，不是 DOM 值**——所以判定 J-6 必须以 IPC 为准。
5. **alpha 地面真值**：`g6-alpha.py` 对截图取 `A>8` 掩码、排除左上 `[0:60,0:60]` 设备像素（菜单按钮），`getbbox` 后 `/1.5`→CSS，逐边 `max_edge<8` 为 PASS。
6. **测量偏斜（如实登记，见 §4 第 5 项）**：截图（瞬时合成帧）与 DOM/IPC 读数是**两次独立 CDP 调用**，间隔 ~300ms；tracker 自身又有 ~200ms 节流 + 保留上一次好值。角色待机有上身摆动（实测 alpha 底边恒 `508.7`、左右边秒级摆 ~13px/s），故「截图 vs 读数」存在 ~500ms 总偏斜。**IPC 冻结值不受偏斜影响（它根本不动），其 FAIL 是干净的；DOM 瞬时偏差含偏斜，是上界而非定论。**

## 2. 逐条证据

### B / J-6 · 命中区与视觉轮廓偏差 <8px —— **FAIL（权威 IPC 路径）**

**先证 D-5 源修复本身生效**（PET-20 把 `rect()` 从写死 55%/90% 改为 silhouette alpha 实测）：
- 强制一次事件 `pet_dispatch('idle')` → `schedule_emit` → `collect_regions` 读 `tracker.current`，IPC 立刻从保守矩形 snap 到实测：
  ```
  dispatch 前 IPC0=81,26,198,468（=55%/90% 回退）  DOM=71,14,222,497（实测）
  dispatch 后 IPC0=73,12,212,499（实测）           DOM=74,12,208,499（实测，两者同源相符）
  FPS=166/1011ms  isFallback=false
  ```
- 说明 tracker 确实在产实测 bbox、采样成功（无连续读回失败）、DOM 实时跟随、FPS 远高于 30。**§6.5 FPS 判据 PASS，§6.2「采样是否失败」PASS。**

**再证 J-6 仍 FAIL**：连拍 5 帧，每帧截图 + 紧接着读 IPC/DOM，alpha 地面真值逐边比对（单位 CSS px，`max_edge` 为四边最大偏差）：

```
帧   alpha地面真值(x,y,w,h)        IPC0(x,y,w,h)        IPC max_edge   DOM(x,y,w,h)         DOM max_edge
b1   78.7,16.0,202.0,492.7         81,26,198,468(回退)   14.7 FAIL      71,14,222,497        12.3 FAIL
b2   66.0,20.7,230.7,488.0         73,12,212,499(新)     11.7 FAIL      74,12,208,499        14.7 FAIL
b3   84.0,19.3,211.3,489.3         73,12,212,499(冻结)   11.0 FAIL      85,15,209,496         4.3 PASS
b4   89.3,16.0,192.0,492.7         73,12,212,499(冻结)   16.3 FAIL      81,12,208,499         8.3 FAIL
b5   86.7,18.7,205.3,490.0         73,12,212,499(冻结)   13.7 FAIL      77,14,220,497         9.7 FAIL
```

两条独立结论：

1. **IPC（权威 hit-test 源）5 帧全 FAIL（11.0~16.7px）**，且 **b2→b5 逐字冻结在 `73,12,212,499`**（b2 那次 dispatch 的值），同期 DOM 一直在动（x 74→85→81→77）——直接证明**事件门控、待机不刷新**。冻结持续 10+s（FPS 探针后复读 IPC 仍是该值）。
   - **冷启动态更糟**：b1 的 IPC = `81,26,198,468`，正是 `STAGE(360×520)` 的 55%/90% 回退（`w=round(360*.55)=198,h=round(520*.9)=468,x=81,y=26`）。其底边 `494` < alpha 底边 `508.7`，**下沿恒越界 14.7px**——与 G-5 J-6「下摆恒越界 14px、看得见点不到」**同一现象**。即：桌面宠物最常见的「冷启动后纯待机」态，权威命中区就是那个不准的保守矩形。
2. **DOM（实时实测）偏差 4.3~14.7px，5 帧仅 b3 <8px**。但如 §1 第 6 条，DOM 读数含 ~500ms 跨调用偏斜；alpha 底边恒 `508.7` 而 tracker 底边 `511`（+2.3px=外扩 pad），说明**稳定边测得准**，超阈主要来自**上身摆动 + 节流滞后 + 测量偏斜**，不能据此断言 tracker 本身恒偏 >8px（同帧认证未做，登记 §4 第 5 项）。

**根因与归属**：J-6 未闭合的主因是 **IPC 上报节奏**——`rect()` 只在事件时被读，长待机无事件 → IPC 冻结（冷启动停保守矩形、有事件后停该次实测值）。这**正是 PET-20 §6.3 明确预告并留在卡外的那条**（原文：「上报节奏在 PetWindow（Lane C，本卡不改）…若 G-6 发现长待机下偏差超阈值，后续应评估在 PetWindow 增加周期上报（不在本卡白名单，未做）」）。本轮真壳实测确认该缺口成立且用户可见。**本门禁不改码**，登记 G6-D1 交主控裁决立卡。

### C / D-2 · 100% 冷启动下发 + 四档 reload 保持 —— **PASS**

四档尺寸 sweep（`pet_set_size_ratio` 逐档下发后读 `innerSize`，设备像素）：
```
0.3:162x234 | 0.5:270x390 | 1:540x780 | 1.5:810x1170   （= 0.3/0.5/1/1.5 × 540×780，逐档精确）
```
reload 保持（写 `localStorage('verbot.pet.zoom')` 后 `location.reload()`，读回）：
```
critical：stored=1 而窗口停在 150% → reload → innerSize=540x780 pos=1592,722 innerWidth=360  ✓ 缩回 100%
对照  ：stored=0.5            → reload → innerSize=270x390 innerWidth=180 stored=0.5         ✓
恢复  ：stored=1              → reload → innerSize=540x780 pos=1592,722                       ✓
```
- **critical 条正是 G-5 D-2 缺陷**（旧代码 `if (pet_ratio.value !== 1)` 把 100% 排除在冷启动恢复外）。`PetWindow.vue:475-478` 改为挂载无条件 `apply_ratio` 一次后，`stored=1@150%` reload 真壳实测缩回 `540×780`，**D-2 闭合**。

### C / D-4 · 中心锚定后夹回工作区 —— **FAIL（运行时不可达）**

确定性复现（先 100% 停靠底部合法位，再升 150% 让中心锚定把它推出屏幕）：
```
at100 pos=1592,722 size=540,780                      （合法、在屏内）
pet_set_size_ratio(1.5) → 中心锚定
at150 pos=1457,527 size=810,1170 overflow_bottom=97 overflow_right=-293 clamp_target_y=430 onscreen=false
```
- 中心锚定算术核对：`1592-(810-540)/2=1457`、`722-(1170-780)/2=527` ✓；底边 `527+1170=1697 > 1600`，**离屏 97px**。
- 若夹紧生效应把 `y` 拉到 `clamp_target_y=1600-1170=430`；实测窗口仍停 `527`，**夹紧没跑**。
- 根因见 §1 第 3 条：`PetWindow.vue:326` 守卫测实例 `win.currentMonitor`（`undefined`）→ `return null`，`:329` 的 `win.currentMonitor()` 根本到不了。`apply_ratio:354` 确实调了 `clamp_to_work_area()`，但函数首行即退出。**PET-21 的 D-4 代码存在却运行时不可达**，登记 G6-D2（一行级修复：改用模块函数 `tauri().window.currentMonitor()`）。
- 对照：本轮所有几何读数都用**模块函数** `currentMonitor()` 取 `workArea`，正常返回——证明能力可用、只是 PetWindow 的访问姿势错了（G-5 D-4「能力静态证据」缺口本轮转为运行时证实）。

### E / PET-22 · 测试类型门禁扩面 + 索引一致 —— **PASS**

```
npm run type-check        → vue-tsc --noEmit                 SRC_EXIT=0
npm run type-check:tests  → vue-tsc --noEmit -p tsconfig.test.json  TESTS_EXIT=0
npm run test:run          → Test Files 5 passed (5) / Tests 126 passed (126) / 0 skipped / 1.02s
ls report/*.md | wc -l    → 31      ls cards/*.md | wc -l → 25
索引 L93                  → 「现采 31 份」一致（且已注明 PET-19~22 卡为聊天交付、未落 cards/）
```
- `type-check:tests`（`tsconfig.test.json`）是 PET-22 新增门禁面，本轮实测 0 error；vitest **126/126 全过、0 跳过**（`safe-zone.spec.ts` 的 stderr 是 mock DOM 选择器未命中的预期 `console.warn`，非失败）。索引份数与实测一致，**E 闭合**。

### A / PET-19 · success/fail/idle 真后端 E2E —— **未闭合（需授权重启 Python）**

- 前端绑定已走查确认：`usePetTaskState.ts` 读 `agent_status.data.metadata.pet_state ∈ {success,fail,idle}`，无 metadata 的事件（running/waiting_input/cancel）忽略，未知值返回 null（不猜）。
- 但**真后端 E2E 未跑**：在跑的 `ai-python` pid 66552 启动于 `2026-11-16 22:01`，早于 PET-19 提交 `5af0b83`（11-17 18:59），且无 `--reload` → **进程里没有 A 的 orchestrator 改动**。要真触发 success/fail/idle 必须重启该进程加载新码。
- 密钥仅布尔判断：`DASHSCOPE_API_KEY` User/Process **均存在**、`JWT_SECRET` User/Process **均存在**（未读取/未回显值，遵守用户级口径）。
- **破坏性点**：66552 未被 `stack.ps1` 跟踪（`ai.pid=25420` 是 stale），重启需主控 kill 该 untracked pid 再拉起 uvicorn。主控先前已承诺「Phase 2 破坏性动作先确认」，故**本轮不擅自重启**，登记 §4 第 1 项待授权。**严禁用合成 `agent_status` / mock 冒充真机触发**。

### J-7 · Composer 真输入 / 60s / IME —— **未闭合（需人工）**

沿用 G-5 §4 第 1 项：三条都需真人键盘与自然计时（中文 IME 组合期不写穿、60s 自动停），脚本合成 `compositionstart` 与真实 IME 不是一回事。pet 已就绪（`visible=true`、100% `540×780`、`pos=1592,722`、`overflow_bottom=-98` 在屏内、`route=/pet`），等用户在场执行，不代跑、不 mock。

### D-3 · hit.rs 注释同步 —— **PASS（已提交）**

`7bf5d3e` 把 `hit.rs:55-59` 注释从 `outer_position()` 改为 `inner_position()` 语义，与 `pet.rs` `main_origin()` 实现一致。纯注释级，随本次真壳重建（exe 19:15:33）编译，零功能改动，不单独触发 cargo build（遵守重建禁令）。

## 3. 新发现（本门禁产生，均**未**改码）

| 编号 | 发现 | 证据 | 建议动作（待主控裁决） |
| --- | --- | --- | --- |
| **G6-D1** | **B/J-6 权威 IPC 命中区事件门控、待机冻结**：冷启动停 55%/90% 保守矩形（下沿恒越界 14.7px），有事件后冻结在该次实测值，待机 10+s 不刷新；5 帧 IPC 偏差 11.0~16.7px 全 >8px。Rust hit-test 用 IPC 值 → 用户可见「下摆点不到 / 空气可点」仍在 | §2 B 五帧表 + b2→b5 IPC 逐字冻结 + b1=回退签名；`PetWindow.vue` 无待机周期上报 | 立卡：在 PetWindow 增加**低频待机周期上报**（如 500ms~1s 读 `rect()` 重报），让 IPC 跟随 tracker；属 PET-20 §6.3 明确遗留（不在其白名单）。补后再复测 <8px |
| **G6-D2** | **C/D-4 夹紧运行时不可达**：`clamp_to_work_area` 守卫读实例 `win.currentMonitor`（Tauri v2 全局 API 中 `undefined`）→ 恒 `return null`；150% 中心锚定可离屏 97px | §1 第 3 条 API 探针 + §2 C/D-4 `overflow_bottom=97 onscreen=false`；正确为模块函数 `currentMonitor()` | 立卡（或重开 D-4）：**一行级修复**——改用 `tauri()?.window?.currentMonitor()`（模块函数）取 `workArea`，守卫同步改测模块函数；补后复测四档夹紧 |

> 说明：G6-D1 不是 PET-20 的「实现错误」——其源修复（alpha 实测）本轮证实生效；缺的是它**主动声明留在卡外**的上报节奏（§6.3）。G6-D2 是 PET-21 的 D-4 修复**因 API 误用未生效**，属未完成修复。两者都需独立 follow-up，不在本验收内改码。

## 4. 未闭合 / 需人工清单（逐条呈现，不粉饰）

1. **A / PET-19 真后端 E2E**：需主控授权重启 stale Python 66552（破坏性 kill untracked pid）加载 A 的 orchestrator，再真触发 success/fail/idle + 完整闲聊链路（`emotion.py→orchestrator→ws_emotion→pet_dispatch→Live2D`），取真实 JSON 事件原文与真壳 `pet://state` 预览。密钥已确认存在。**不 mock、不合成 agent_status。**
2. **J-7 全部三条**：需真人键盘与真实计时（IME 组合期不写穿、60s 自动停）。pet 已就绪在屏内，等用户在场。
3. **B / J-6 <8px**：未闭合。G6-D1 立卡补上报节奏前，权威命中区在真壳待机态**不达标**，任何「J-6 已过」表述都是假的。
4. **C / D-4 夹紧**：未闭合。G6-D2 一行修复前，150%（及超小屏其它档）中心锚定可离屏。
5. **B live-path <8px 的同帧认证**：本轮「截图 vs DOM/IPC 读数」有 ~500ms 跨调用偏斜（§1 第 6 条），DOM 瞬时偏差是上界。要干净认证 tracker 是否 <8px，需**冻结姿势**或**页内同帧 `canvas alpha` vs `tracker.current` 比对**（注意 `preserveDrawingBuffer:false`，须在渲染 rAF 同回合读回）；本轮未做，登记为测量方法限制，不当 PASS 也不当 tracker 恒 FAIL。
6. **PET-14 审计 #20 其余生产者**：本波 PET-19 补的是 success/fail/idle（待 A E2E 证实），`scan/dodge` 等其余状态在 IPC 方向的生产者缺口未在本门禁覆盖。

## 5. 环境与状态披露（谁被我动了）

- **浮窗被多次 resize / move / reload**：四档 sweep、150% 离屏复现（先 100% 停靠 `1592,722` 再升档）、D-2 三次 reload。**最终恢复**：100% `540×780`、`pos=1592,722`、`overflow_bottom=-98`（在屏内）、`visible=true`、`zoom=1`、`last_dispatch=idle`、`route=/pet`（J-7 就绪）。
- **本轮未移动 OS 光标、未移动主窗口**：几何读数走 CDP + 模块 `currentMonitor()`，非 Win32 指针/`SetWindowPos`（与 G-5 不同，本轮无指针副作用）。
- **未重启任何服务**：Python 仍 stale（A 未测）；Java/Vite/MySQL/Redis 沿用主控先前拉起的进程。
- **密钥**：`DASHSCOPE_API_KEY`/`JWT_SECRET` 仅布尔判断存在，**未读取/未回显/未写入 `.run/` 或本报告**；`ai-python/.env` 未触碰、未入暂存。
- **git**：本轮之前 D-3 已落 `7bf5d3e`，工作树干净；本报告为新文件，与索引份数修正（31→32）同批由主控提交。**无** push/stash/checkout/reset/clean。
- `.run/g6-*`（脚本 + `g6-b1..b5.png` 截图）为一次性取证产物，G-6 收尾后清理。

## 6. 收尾动作

1. 本报告与 `doc/文档索引与效力等级.md` 份数修正（**31→32**，把本报告计入「现采」）同批提交。
2. **G6-D1**（B 待机上报节奏）立一张代码卡（PetWindow 周期上报）；**G6-D2**（C `currentMonitor` 模块函数一行修复）立一张代码卡或重开 D-4。两者补完后在本报告末尾追加「修复后复测」小节，不另起文件。
3. **A E2E**（需授权重启 Python）与 **J-7**（需用户在场）在下一个授权/人工窗口补，补完同样追加「人工补测」小节。
4. 在 G6-D1/D2 闭合前，**J-6 与 D-4 两条判据在真壳上不成立**；Wave 5 可宣告闭合的是 **D-2 / E / D-3**，B 的源修复（alpha 实测 + FPS164 + 采样健康）生效但整条 J-6 未过。