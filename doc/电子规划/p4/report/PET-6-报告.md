# PET-6 报告 · `pet_move_to` 单位口径统一为「屏幕物理像素」（方案 A）

- 任务卡：`doc/电子规划/p4/cards/PET-6-MOVEUNIT.md`
- 执行日期：2026-11-04
- 裁决依据：`report/PET-1-报告.md` §10 Q-6（原「待裁决」，归用户裁决）；本次按用户指示执行**方案 A**
- 结论：代码侧 3 个文件已按方案 A 对齐，Rust **零改动**；文本验收 6 组全通过、`vue-tsc` 零 error；
  **DPI 真机验收（V-1~V-5）全部未执行**，原因见 §4，不得视为已验收。

---

## 1. 改了什么（逐条：文件 / 变更 / 理由）

| # | 文件 | 变更 | 理由 |
|---|---|---|---|
| 1 | `frontend/src/components/pet/DragHandle.vue` | 删除 `const scale = (await win.scaleFactor?.()) \|\| 1`；`Math.round(pos.x / scale)` → `Math.round(pos.x)`（y 同理）；补两行本地注释 | 唯一实际违规点：`outerPosition()` 返回物理像素，再除 `scale` 等于把物理值折算成逻辑值，与 Rust 侧「按物理像素收」相反 |
| 2 | `frontend/src/components/pet/DragHandle.vue` | 删除 `TauriWindowLike.scaleFactor?: () => Promise<number>` | 删除换算后该字段零使用者（全仓 grep 仅 4 处命中且全在本文件），留着会诱导后续维护者再除一次 |
| 3 | `frontend/src/stores/pet.ts` | `move_to` 的 JSDoc：`坐标为主窗口客户区左上角起算的 CSS px` → 三行说明（屏幕左上角起算、物理像素、不要先除 `scale_factor`） | 原注释单位错 + 原点错；`move_to` 暂无调用者，但 §7.3 吸附接入时会直接照注释写，必须先堵住 |
| 4 | `doc/电子规划/p4/悬浮助手-升级设计.md` §5.2 | `pet_move_to` 参数列补「（物理 px）」；表下新增一行交叉引用 | 契约缺定义是矛盾的**总源头**，必须在派卡源头写死 |
| 5 | `doc/电子规划/p4/悬浮助手-升级设计.md` §5.4 | 追加第 5、6 条 bullet：`pet_move_to` 的 x/y 与 `pet://dodge` 的 from/to = 屏幕左上角物理像素；并明令**不得乘或除 scale** | §5.4 原本只覆盖 `Rect`/`origin`/`viewport`/`regions` 四项，`pet_move_to` 与 `pet://dodge` 完全漏项 |
| 6 | `doc/电子规划/p4/report/PET-1-报告.md` §5.3 | 原「⚠️ 待裁决」段落**保留原文**，其后追加一行裁决结论 | 关闭悬置项，同时保留历史判断依据 |
| 7 | `doc/电子规划/p4/report/PET-1-报告.md` §10 | Q-6 状态列 `待裁决` → `已裁决（方案 A，2026-11-04）` | 与 §5.3 一致，避免报告内自相矛盾 |

### 关键变更前后

`DragHandle.vue:56-64`（改后）：

```ts
const pos = await win.outerPosition?.()
if (!pos) return
// pet_move_to 的 x/y 是屏幕物理像素（见 悬浮助手-升级设计.md §5.4），
// outerPosition() 已是物理值，这里不得再除 scale_factor
invoke('pet_move_to', {
  x: Math.round(pos.x),
  y: Math.round(pos.y),
  duration_ms: 0
})
```

`stores/pet.ts:84-88`（改后）：

```ts
/**
 * 移动浮窗。
 * x / y 为屏幕左上角起算的物理像素（与 Tauri Position::Physical 一致），
 * 既不是 CSS px，原点也不在主窗口；调用方不要先除 scale_factor。
 */
```

### 明确**未**改动的部分

- `desktop/src-tauri/src/pet.rs`、`src/hit.rs`、`src/lib.rs`：**零改动**。`pet_move_to` 的 `PhysicalPosition { x: x.round() as i32, ... }` 与 `hit.rs::forbidden_to_screen` 本来就自洽，方案 A 是让前端服从壳，不是改壳。
- `前端 components/pet/types.ts`：未动。
- PET-2 / PET-3 / PET-5 报告结论段：未动（只在 PET-1 报告内关闭 Q-6）。
- `gen/schemas/capabilities.json`：未动（生成物，禁手改）。

---

## 2. 文本验收（原始命令 + 原始输出）

```powershell
$a = Select-String -Path 'frontend\src\components\pet\DragHandle.vue' -Pattern '/ scale|scaleFactor'
```

```
NO MATCH
```

```powershell
Select-String -Path 'frontend\src\stores\pet.ts' -Pattern '主窗口客户区'
```

```
NO MATCH
```

> 说明：首轮该断言曾命中 1 行，因为我自己的新注释写的是「**也不以主窗口客户区为原点**」——语义正确但包含断言要排除的字面串。已改为「原点也不在主窗口」，使该断言保持零命中（见 §5 偏差 D-1）。

```powershell
Select-String -Path 'frontend\src\stores\pet.ts' -Pattern '物理像素'
```

```
86: * x / y 为屏幕左上角起算的物理像素（与 Tauri Position::Physical 一致），
```

```powershell
Select-String -Path 'doc\电子规划\p4\悬浮助手-升级设计.md' -Pattern '物理像素'
```

```
170: > `pet_move_to` 的 `x` / `y` 单位为**屏幕物理像素**，不适用下一行的 `Rect` 规则，详见 §5.4。
199: - `pet_move_to` 的 `x` / `y` 与 `pet://dodge` 的 `from` / `to`，相对**屏幕左上角**，单位**物理像素**
```

```powershell
Select-String -Path 'doc\电子规划\p4\report\PET-1-报告.md' -Pattern '已裁决'
```

```
354: > **已裁决（2026-11-04）：方案 A** —— 契约与实现统一为「屏幕物理像素」，前端去掉 ÷ scale，见 `cards/PET-6-MOVEUNIT.md`。
426: | Q-6 | `pet_move_to(x,y)` 单位未在 §5.2 明写（物理 vs 逻辑像素） | **已裁决（方案 A，2026-11-04）**；统一为屏幕物理像素，前端已对齐 | 用户裁决 | §5.3 / §8 |
```

设计文档改动上下文（`§5.2` 表后 + `§5.4` 尾部）：

```
169→ | `pet_get_diagnostics` | 任一方 | 无 | 见 §5.5 |
170→ > `pet_move_to` 的 `x` / `y` 单位为**屏幕物理像素**，不适用下一行的 `Rect` 规则，详见 §5.4。
172→ `Rect = { x: number, y: number, w: number, h: number }`，**单位一律 CSS 逻辑像素**。
...
199→ - `pet_move_to` 的 `x` / `y` 与 `pet://dodge` 的 `from` / `to`，相对**屏幕左上角**，单位**物理像素**
200→   （直接对应 Tauri `Position::Physical` / `outerPosition()`），**不是** CSS px。定案 2026-11-04（方案 A）。
201→ - 上一条与本节前四条**互不混用**：`scale` 只在两侧 DOM 几何与屏幕物理之间换算，**不得对 `pet_move_to` 的参数乘或除 `scale`**。
```

> 刻意**没有**修改 §5.2 表下那句「`Rect` … 单位一律 CSS 逻辑像素」——它的作用域是 `Rect`，本身正确；错的是没人补充「裸标量 x/y 不适用」。改它反而会把另外四个字段的单位搞混。

### 类型检查

```powershell
cd frontend; npm run type-check
```

```
> verbot-frontend@0.1.0 type-check
> vue-tsc --noEmit
（exit code 0，无任何诊断输出）
```

删除 `scaleFactor` 字段后 `vue-tsc` 零报错，反证该接口确无其他引用。

### 递归全扫（唯一可信的「还有没有别处」证据）

`Select-String -Path 'frontend\src\**\*.ts'` 在 PowerShell 5.1 下**不递归**，会漏掉 `components/**`。改用 `Get-ChildItem -Recurse` 扫描全部 100 个 `.ts` / `.vue` 文件：

```powershell
$files = Get-ChildItem -Path 'frontend\src' -Recurse -File -Include *.ts,*.vue | Select-Object -ExpandProperty FullName
Select-String -Path $files -Pattern 'pet_move_to'
Select-String -Path $files -Pattern '/ scale|scaleFactor'
```

```
扫描文件数: 100
=== A. 全仓 pet_move_to 命中 ===
frontend\src\components\pet\DragHandle.vue:58: // pet_move_to 的 x/y 是屏幕物理像素（见 悬浮助手-升级设计.md §5.4），
frontend\src\components\pet\DragHandle.vue:60: invoke('pet_move_to', {
frontend\src\stores\pet.ts:26: /** pet_move_to 的默认动画时长（设计 §7.3：400ms 平滑，不做瞬移） */
frontend\src\stores\pet.ts:90: await call('pet_move_to', { x, y, duration_ms })
=== B. 全仓是否还有 / scale 或 scaleFactor ===
NO MATCH
```

结论：前端只有两个落点（`DragHandle.vue` 直调 + `stores/pet.ts` 封装），**除法换算已归零**，无第三处需要改。

---

## 3. 改动面

`git diff --stat` 对本卡 4 个目标文件**为空**，因为它们在本次开工前就都是未跟踪文件（`??`），`git diff` 不显示未跟踪文件内容：

```powershell
git status --short | Select-String 'PET-6|DragHandle|stores/pet|悬浮助手-升级设计|PET-1-报告'
```

```
?? doc/电子规划/p4/cards/PET-6-MOVEUNIT.md
?? doc/电子规划/p4/report/PET-1-报告.md
?? doc/电子规划/p4/悬浮助手-升级设计.md
?? frontend/src/components/pet/DragHandle.vue
?? frontend/src/stores/pet.ts
```

四个目标文件的写入时间（本次会话，21:50~21:51）与「除这 4 个文件 + 新增报告/卡外无其他路径被触碰」一致：

```
21:50:56  frontend\src\components\pet\DragHandle.vue
21:51:49  frontend\src\stores\pet.ts
21:51:21  doc\电子规划\p4\悬浮助手-升级设计.md
21:51:33  doc\电子规划\p4\report\PET-1-报告.md
```

`git diff --stat` 里出现的 34 个已跟踪文件（`desktop/**`、`frontend/src/components/**`、`scripts/**` 等）**全部是 PET-1~PET-5 与 S4 遗留的未提交产物**，本次一行未动。

---

## 4. DPI 真机验收：**150% 实机，4/5 项已实测**

> 本节原先记为「全部未执行」，阻塞原因是「桌面壳起不来（MSVC `link.exe` 缺失）」。该阻塞已解除：桌面壳以调试端口方式常驻运行（`verbot-desktop`，`--remote-debugging-port=9222`），前端在 Tauri 容器内正常运行，因此本轮把可测项全部补测。原结论保留在 §4.3。

### 4.1 取证环境与口径

| 项 | 实测值 |
|---|---|
| 显示器 | 单屏 **2560×1600 @150%**（`screen.width=1707` CSS ×1.5） |
| 缩放 | `window.devicePixelRatio = 1.5`，`getCurrentWindow().scaleFactor() = 1.5` |
| pet 窗口 | `inner 360×520` CSS ⇒ `outer 540×780` 物理；`clientOrigin − outer = (0,0)` |
| 主窗口 | `outer (266,254) 1942×1346`；`clientOrigin (277,299)`、`clientSize 1920×1290`（=1280×860 CSS ×1.5）；`clientOrigin − outer = (11,45)` |
| 坐标读取 | 一律用 Win32 `GetWindowRect`，且进程先 `SetProcessDpiAwarenessContext(PER_MONITOR_AWARE_V2)`；否则返回值被 ÷1.5 虚拟化（`540×780` 会读成 `360×520`） |
| 能力限制 | `capabilities/default.json` 只有 `core:default` / `core:event:default` / `core:window:allow-start-dragging`，CDP 里 `unminimize` / `show` / `setFocus` 全部被拒；恢复主窗口必须走 Win32 `ShowWindow(h,9) + SetForegroundWindow` |

### 4.2 逐项结果

| 编号 | 项目 | 状态 | 实测证据 |
|---|---|---|---|
| V-1 | 100% 缩放拖拽回归（落点与抬手一致） | **未测** | 本轮全程 150%（多次轮询均 `dpr=1.5`），未构造出 100% 环境；按卡面 192 行「无法构造环境 → 如实写未实测，不得写已通过」处理 |
| V-2 | **150%** 拖到右下角松手不回跳 | **通过** | 起点 `(1754,922)`；松手于右下角 `(2000,800)`，t+0 / 300 / 1000 / 2500ms 四次读回**全部** `(2000,800)`，外框恒 `540×780`。按改前口径的预测落点为 `P×(1−1/s) ≈ (1333,533)`，实测零位移 |
| V-3 | 150% 禁区吸附 400ms 平滑 | **部分通过（拆两栏）** | 见下方 4.2.1：测 A / 测 B 通过，§7.3 锚点吸附**未实现**、无验收对象 |
| V-4 | 150% 松手后 `pet_get_diagnostics.last_move` 与实际一致 | **通过（限 `pet_move_to` 路径）** | `pet_move_to` 成功路径 5 组、被拒回退路径 3 组，`last_move` 与 `outerPosition` **全等**；但拖拽回退路径不成立，见 §6-6 |
| V-5 | 双屏不同缩放跨屏拖动 | **未测** | 当前只有一块屏，无第二块异缩放显示器可构造 |
| 后续补测 | 2026-11-08 · PET-11 | 见 `PET-11-报告.md` | 150% 环境（PET-8+PET-10 合入后）：R-1 `(1754,922)→(2000,800)` t+0/300/1000/2500ms 四次读回恒等；R-2 拖拽入 Composer 禁区回退后 `last_move == outer == (1749,749)`；R-3 四坐标在复现环境下 3 合法成功 / 1 越界正确拒绝。V-1（100% 缩放）与 V-5（双屏异缩放）仍**未实测** |

#### 4.2.1 V-3 拆栏说明

| 子项 | 结论 | 证据 |
|---|---|---|
| 测 A：拖到禁区 → 退回上一合法位置 | **通过** | 干净 A/B：`CONTROL` 置 `(1630,1100)` → 读回 `(1630,1100)`（合法点被接受）；`TEST` 置 `(1200,900)` → 调用成功但读回仍是 `(1630,1100)`（被 `on_pet_moved` 回退） |
| 测 B：400ms 平滑插值 | **通过** | `pet_move_to(1700,820 → 1900,600, 400ms)` 逐帧采样：`4ms(1700,820) → 60ms(1724,794) → 115ms(1748,767) → 169ms(1780,732) → 224ms(1804,706) → 278ms(1828,679) → 333ms(1860,644) → 387ms(1884,618) → 442ms(1900,600)`，单调线性、约 442ms 到位，之后 6 次采样静止；`last_move = (1900,600)` |
| §7.3 锚点吸附 | **未实现（不构成验收对象）** | `frontend/src/stores/pet.ts::move_to`（唯一的吸附入口，`DEFAULT_MOVE_MS=400`）**仍无任何调用者**；运行时触发吸附的路径不存在 |

### 4.3 原结论（保留，勿据此判定）

原 §4 记「没有任何一条 DPI 行为被实测」，并强调：100% 缩放下 `scale = 1`，改前改后数值完全相同，**即使有人手工点一遍 100% 环境，也仍不能据此判定 V-2 通过**。这条判据依然有效，也是 V-1 被单独列为「回归」而非「验收」的原因。

**本轮结论的边界（必须连着读）**：

- V-2 通过 = 「150% 下右下角松手不回跳」已实测；**不等于**「多 DPI 已全修复」（V-1、V-5 仍未测）。
- V-3 测 B 通过 = 「`animate_move` 线性插值确实生效」；**不等于**「§7.3 吸附已实现」。
- V-4 通过 = 「`pet_move_to` 写入的 `last_move` 可信」；**不等于**「任何移动之后 `last_move` 都可信」（§6-6 是反例）。

静态推论（可复核，但**不是**实测）：设松手时真实物理坐标为 `P`、缩放比 `s`，改前传给壳的是 `P/s`，壳按物理写入 ⇒ 实际落在 `P/s`，回跳量 `P×(1−1/s)`；改后传 `P`，回跳量为 0。

---

## 5. 与卡面的偏差登记

| # | 卡面要求 | 实际做法 | 原因 |
|---|---|---|---|
| D-1 | 验收 2a：`stores/pet.ts` 不得命中「主窗口客户区」 | 首轮命中 1 行（自写注释「也不以主窗口客户区为原点」），已改写措辞后复跑为 `NO MATCH` | 断言排除的是**错误口径的字面串**，我的新注释虽是否定式表达仍会触发；改措辞比放宽断言更干净 |
| D-2 | 验收 6：开工前 `git status --short > _before.txt`，收工后 `Compare-Object` | 未在仓库根创建 `_before.txt` / `_after.txt`，改用「`git status` 相关行筛选 + 4 文件写入时间 + `git diff --stat` 为空」三重证据 | 这 4 个文件本身是未跟踪文件，`git status` 只反映「存在与否」不反映内容差异，快照对比对本卡无效；且不应往仓库根丢临时文件 |
| D-3 | 卡面假定 `git diff` 能反映改动面 | 已在本报告中如实说明 `git diff` 对本卡目标文件为空 | 未跟踪文件不进 `git diff`，属仓库现状（PET-2/PET-3 产物尚未提交） |
| D-4 | 卡面验收命令写作 `Select-String -Path 'frontend\src\**\*.ts'` | 该写法在 PowerShell 5.1 下**不递归**，首轮漏扫 `components/**`（明明 `DragHandle.vue:60` 有 `invoke('pet_move_to')` 却未命中）；已改用 `Get-ChildItem -Recurse -Include *.ts,*.vue` 重扫并在 §2 记录 | 通配符 `**` 递归是 pwsh 7 特性；5.1 下会静默少扫，后续卡片验收命令应统一改为 `Get-ChildItem -Recurse` |

---

## 6. 上报与遗留

1. **最大缺口已从 V-2 转为 V-1 + V-5**。V-2（本修复核心项）已在 150% 实机实测通过（§4.2），不再缺运行时依据；仍未测的是 V-1（100% 回归，需临时把系统缩放切 100%）与 V-5（双屏异缩放，需第二块屏）。V-1 的价值在于「确认没有把 100% 环境改坏」，它不能反向证明 V-2。
2. 若将来 V-2 仍出现回跳，说明仓库里还有第二处换算，优先查 `pet.rs::on_window_event(Moved)` 与 `animate_move`，**不要**靠在前端加乘法去「凑」结果。本轮实测已确认壳侧没有二次换算：1700→1900 的 400ms 动画逐帧落点与目标线性一致（§4.2.1）。
3. `report/PET-2-报告.md` §3.2 的「按 CSS 逻辑 px 实现」表述**未修改**（不在本卡可写范围），现已被 PET-1 §5.3 的裁决行覆盖；PET-5 报告 §6-Q6 中「两报告相反、未裁决」的记录也保持原样（历史事实），如需同步状态请另开文档卡。
4. `frontend/src/stores/pet.ts::move_to` 目前仍无调用者；§7.3 吸附接入时必须传物理像素。这也直接导致 §4.2.1 的第三栏（§7.3 锚点吸附）**没有验收对象**——不是「测了不通过」，而是「代码路径不存在」。
5. **新缺陷 A（本轮发现，未修）**：`pet.rs::main_origin` 用主窗口 `outer_position()`，而前端上报的 `forbidden` 是**客户区 CSS 坐标**（`useSafeZone` 用 `getBoundingClientRect`，且 `origin` 恒为 `{0,0}` ⇒ 走「用 main_origin」分支）。实测 `clientOrigin − outer = (11,45)` 物理像素，等于**整个禁区被平移 (11,45)**，左边缘 11px / 上边缘 45px 附近会误判（真禁区判合法、合法区判非法）。本轮多次 `pet_move_to(1700,300)` / `(2000,300)` / `(1700,100)` / `(1640,300)` 被莫名拒绝即由此而来。建议改为 `client_area_position()`（或前端上报 `origin` 时统一改用屏幕客户区原点）。
6. **新缺陷 B（本轮发现，未修）**：`last_move` 只在 `pet_move_to` 内写入，`on_pet_moved`（拖拽回退路径）**不写**；因此「拖拽被回退」或「`animate_move` 中途帧触发 `Moved`」之后，`last_move` 会**停滞**为旧值。实测反例：窗口 `outer = (2000,800)`，而 `pet_get_diagnostics().last_move = (1751,950)`，持续 2.5s 不变（非采样时机问题）。连带问题：`animate_move` 每 16ms `set_position` ⇒ 每帧 `Moved` ⇒ 每帧 `on_pet_moved`，会不断覆盖 `last_valid_position`，且中间帧若落入禁区会触发**中途回退**。建议：`on_pet_moved` 同步写 `last_move`，并在动画期间用标志位抑制禁区校验。
7. **原阻塞已解除（附记）**：§4 原先的阻塞理由是 MSVC `link.exe` / CRT / SDK 导入库缺失，本轮桌面壳已可正常运行，故该理由对 §4 不再成立；PET-1 Q-7 的状态由 PET-1 报告侧单独结案，本报告不代改。

---

## 7. 边界声明

- 本卡**未**新增任何功能、**未**改 Rust、**未**改方案（严格执行方案 A，未混入 B/C 的乘法或加 origin 写法）。
- 本报告中的「通过」分两类，不得混用：§2 的**文本断言 / `vue-tsc`** 与 §4 的**运行时实测**。§4 中已实测的项逐条标了证据与边界（V-2、V-3 测 A/测 B、V-4）；V-1、V-5 与 §7.3 锚点吸附仍记为**未测**，不得因 §4 标题变成「已实测」而连带视为通过。
- 本卡**不**承诺「多 DPI 已修复」——只承诺「代码与契约已按物理像素对齐」。150% 单屏的 V-2/V-3/V-4 通过属该承诺的运行时佐证，不延伸为多屏/多 DPI 结论。
- §6-5、§6-6 是本轮实测**顺带发现的两个缺陷**，本卡只登记、**不修**；修复需另开卡，且会触及 `pet.rs`（本卡明确不写 Rust）。