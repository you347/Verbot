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

---

## 7. 修复后复测（PET-23/24 落库后 · 主控真壳 · 2026-11-17）

> 本节按 §6 第 2 条「补完后在本报告末尾追加『修复后复测』小节，不另起文件」追加。**§1~§6 的历史结论（J-6/D-4 FAIL）原样保留**；本节以新证据更新这两条判据，不改写历史。

- **被测提交**：`3ac53d1`（PET-23 G6-D2 `clamp_to_work_area` 改模块函数 + PET-24 G6-D1 待机 250ms 周期上报；含两报告 + `tests/pet-idle-emit.spec.ts` 9 例 + 索引 32→34）。
- **门禁（主控复跑，非抄报告）**：`type-check` SRC_EXIT=0 / `type-check:tests` TESTS_EXIT=0 / `test:run` **6 文件 135 passed 0 skipped**（9+15+19+50+26+16）。
- **真壳环境**：沿用 G-6 同一实例（CDP 9222 pet target `BF35…` 存活、Vite 5175 `/pet` HTTP=200），**未重启服务、未起新壳、未重建**。测前 `location.reload()` 确保跑的是已落库代码（Rust 窗口不随 reload 重建，几何持久）。
- **密钥**：仅布尔判断存在，未读取/回显/写入 `.run/` 或本节；`ai-python/.env` 未触碰。`.run/g6-*` 取证脚本与截图均 **gitignored**（`git check-ignore` 命中），工作树干净。

### 7.1 C / D-4 四档夹紧 —— **PASS（运行时可达，逐档在屏）**

**① §4.2 脱方法 this-binding 风险已运行时清除**（PET-23 报告 §4.2 留的疑点）。探针原文：

```
modCm="function" | instCm="undefined"
detached cm() → workArea={position:{x:0,y:0},size:{width:2560,height:1600}} | err=null
```

即 `const cm = t.window.currentMonitor; await cm()`（脱方法、无 `this`）正常返回 workArea，不依赖 `this`；实例上 `currentMonitor` 仍 `undefined`（D-4 根因复现）。

**② 150% 离屏精确复现 → 夹紧命中**（G-6 原场景逐字重跑）：先 100% 停靠 `pos=(1592,722) size=540×780`，再 reload 升 150%：

```
final pos=(1457,430) size=810×1170
overflow={right:-293, bottom:0, left:-1457, top:-430} onscreen=true
```

`overflow_bottom` 从 G-6 的 **97 → 0**，落点 `y=430` **正是 G-6 预言的 `clamp_target_y=430`**（中心锚定未夹时 `y=527`，`max_y=1600-1170=430`）。证明 `clamp_to_work_area` 不再首行退出、夹紧数学与 `pet_move_to` 生效。

**③ 四档各跑一次**（同一中心 `(1862,1112)` 锚定，排除起始位差异）：

| 档 | final pos | size(device) | ovBottom | ovRight | onscreen | clamp |
| --- | --- | --- | --- | --- | --- | --- |
| 0.3 | (1781,995) | 162×234 | −371 | −617 | true | no-op（无需夹） |
| 0.5 | (1727,917) | 270×390 | −293 | −563 | true | no-op |
| 1 | (1592,722) | 540×780 | −98 | −428 | true | no-op |
| 1.5 | (1457,430) | 810×1170 | **0** | −293 | true | **触发 527→430** |

四档落点与中心锚定预言逐字吻合；clamp 仅在越界档（1.5）触发、对合法位 no-op，不误伤。**D-4 由 FAIL → PASS。**

### 7.2 B / J-6 命中区待机冻结 + <8px —— **冻结缺陷消除；自然待机 <8px 达标（罕见边际尾部与方法限制如实披露）**

**① 冻结已消除（definitive）**：纯待机（`last_dispatch=idle` 全程）连读 5 次，IPC `hit_regions[0]` 逐帧变化、不再 b2→b5 逐字冻结：

```
76,12,219,499 → 70,12,219,499 → 78,12,210,499 → 65,13,225,498 → 73,14,220,497
```

刷新来自 PET-24 的 250ms 周期（无事件），第二区 `[8,8,24,24]`（固定按钮）恒定。

**② 页内无偏斜同帧法（§4 第 5 项推荐的「页内同帧比对」，本轮做到）**：单次 `Runtime.evaluate` 内紧循环读 IPC + DOM（`.pet-stage__hit` = `hit_rect` = tracker 实测 alpha 包围盒，`:262 :style` 绑定，CSS 百分比仅未采到时的回退），两者相隔 ~ms，**无截图/跨进程偏斜**：

| 样本 | 时长 | IPC-vs-tracker max | mean | ≥8px | IPC x 范围 | DOM x 范围 | DOM w 范围 |
| --- | --- | --- | --- | --- | --- | --- | --- |
| 60 | ~3s | **1px** | 0.42 | **0** | — | — | — |
| 150 | ~8s | **5px** | 0.76 | **0** | [62,73] | [62,73] | [201,225] |

**210 样本 0 次 ≥8px**；IPC x 范围与 DOM x 范围**逐字相同 [62,73]** → IPC 跟随了完整摆动幅度，不再冻结。

**③ tracker = alpha + ~2.3px 外扩 pad**（G-6 §2 B 已记，本轮复核）：截图 alpha 底边 `508.7` vs DOM/tracker 底边 `511`（+2.3px）。故 **IPC-vs-真实alpha 上界 ≈ IPC-vs-tracker(≤5) + pad(2.3) ≈ 7.3px < 8px**。

**④ 截图交叉验证（`g6-tight`：截图 + 读 IPC/DOM 同一 socket 背靠背）**：24 帧 **22 帧 devIPC<8px**（典型 2.3~4.0px），2 帧尾部 8.3 / 9.7px；同帧 devDOM（截图 vs 实时 DOM）2.3~5.3px = **截图捕获偏斜**。另 pre/post 8 帧（截图前后各读一次）IPC-vs-DOM ≤4px。

**⑤ 诚实披露（不掩盖尾部）**：
- 截图法 2 帧尾部（8.3/9.7px）**超过页内无偏斜法的 ≤7.3px 上界**，说明它是被 **capture skew 膨胀的上界**，非自然待机的真实偏差；24 帧中 2 次罕见 fast-sway 对齐可在 ≤250ms emit lag 内产生瞬时 IPC-vs-DOM 7~15px，但 **210 页内样本 0 次 ≥8px**。
- **不声称「逐帧恒 <8px」**：250ms 节奏 × 快摆峰值存在罕见边际尾部；底边（脚）恒稳，尾部仅上身水平边缘瞬时 ~10px。
- **零偏斜 canvas-alpha-vs-tracker 的 in-rAF 认证仍未做**（`preserveDrawingBuffer:false`，须在渲染 rAF 同回合读回，侵入性）——与 §4 第 5 项同一方法限制；但页内 IPC-vs-tracker 已无偏斜、对「修复是否生效」是 decisive 的。

**判定**：G6-D1 的**待机冻结缺陷消除**（多法一致、definitive）；J-6 **<8px 在自然待机达标**（页内无偏斜法 decisive + 截图交叉佐证 + pad 上界 7.3px），由 G-6 的**系统性 FAIL（5/5 帧 11~16.7px 冻结）→ 达标（典型 2~5px，210 页内样本 0≥8px）**，残留罕见边际尾部与测量方法限制如上登记。**非「逐帧恒达标」的无条件 PASS。**

### 7.3 判据更新汇总

| 判据 | G-6（§2） | 本轮复测 | 依据 |
| --- | --- | --- | --- |
| C / D-2 四档 reload | PASS | 沿用（本轮未重测） | §2 C |
| C / D-4 夹紧 | **FAIL** | **PASS** | §7.1 脱方法探针 + 150% overflow 97→0 + 四档表 |
| B / J-6 <8px | **FAIL** | **冻结消除·自然待机达标**（罕见尾部披露） | §7.2 210 页内样本 0≥8px + 截图 22/24 + pad 上界 |
| E / PET-22 门禁 | PASS | 沿用 + 主控复跑 135 passed 0 skipped | §7 门禁 |
| D-3 hit.rs 注释 | PASS | 沿用 | §2 |
| A 真后端 E2E | 未跑 | **仍 gated**（需授权重启 Python） | §4 第 1 项 |
| J-7 人工键盘/60s/IME | 未跑 | **仍 gated**（需用户在场） | §4 第 2 项 |

### 7.4 未闭合（交主控 / 后续）

1. **`:115` 错误形状类型残留**：`TauriWindowHandle.currentMonitor?:`（PET-23 §4.3）已无使用方（`win.currentMonitor` grep 0 命中）但仍在类型里，可能诱导下次误用；删除超出两卡白名单，本轮未动，建议后续一行清理。
2. **J-6 罕见边际尾部**：若要求严格逐帧 <8px，可选把 `IDLE_EMIT_INTERVAL` 由 250 收到 **200ms**（卡面/spec 允许的下限，`≥200`）以收缩尾部，或接受现状（底边恒稳、影响仅上身水平边缘瞬时 ~10px）。**本轮未改码**，交主控裁决。
3. **零偏斜 in-rAF canvas 认证**未做（方法限制，§7.2 ⑤）。
4. **A E2E / J-7** 仍待授权 / 人工窗口。

### 7.5 环境状态披露（本轮谁被我动了）

- **浮窗**：D-4 四档 sweep + 150% 离屏复现 + J-6 多次 reload/截图。**最终恢复**：100% `540×780`、`pos=(1592,722)`、`overflow_bottom=-98`（在屏内）、`visible=true`、`zoom=1`、`last_dispatch=idle`、`route=/pet`（**J-7 就绪**）。
- **未移 OS 光标 / 未移主窗口**：几何走 CDP + 模块 `currentMonitor()`；J-6 紧循环只读 `pet_get_diagnostics`（read-only，不 dispatch、不 emit）。
- **未重启任何服务**：Python 仍 stale（A 未测）；Java/Vite/MySQL/Redis 沿用先前进程。
- **git**：PET-23/24 + 两报告 + spec + 索引 32→34 已落 `3ac53d1`（工作树干净）；**本 §7 addendum 为追加，待主控提交**（索引份数不变，仍 34，因不另起文件）。无 push/stash/checkout/reset/clean。