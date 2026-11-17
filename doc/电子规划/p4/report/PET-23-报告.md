# PET-23 报告 · D-4 工作区夹紧运行时不可达（currentMonitor 实例 → 模块函数）

- 卡片：PET-23（主控直接派发）· 2026-11-17
- 依据：`doc/电子规划/p4/report/PET-Wave5-G6-真壳验收.md` §1 第 3 条 / §2 C/D-4（:105-106）/ §3 G6-D2（:139）；`PET-21-报告.md` §0 D-4；G-5 §3 D-4 lineage
- 白名单：`frontend/src/views/PetWindow.vue`（仅 `clamp_to_work_area` 函数体及其函数注释）、本文件（新）。与 PET-24 同文件，本卡先做，未触碰其它文件。
- 真壳：**未起**（禁令）。本报告只声称**代码级修复完成**；150% 离屏复测留主控 G-6。

## 0. 结论速览

| 项 | 判据 | 结果 |
| --- | --- | --- |
| V-1 | 只改 PetWindow.vue；`-- desktop/` 为空 | **通过**（路径仅该文件；本卡 hunk +12/−3；收尾时 PET-24 并发追加 +16 行，见 §3/§6） |
| V-2 | `win.currentMonitor` 0 命中 | **通过**（grep 无输出，EXIT=1） |
| V-3 | `npm run type-check` 0 且 `npm run type-check:tests` 0 | **通过**（两项均 EXIT=0） |
| V-4 | 夹紧数学与契约逐字未改 | **通过**（max_x/max_y/Math.max/pet_move_to/返回类型均不在 diff 内） |
| V-5 | 真壳四档夹紧 | **【待主控 G-6 补测】**——代码级修复完成，150% 离屏复测留主控 |

## 1. 根因（G-6 已钉死，本卡不改口径）

Tauri v2 全局 API 中，`window.__TAURI__.window.getCurrentWindow()` 返回的 Window **实例**有 `outerPosition/innerSize`，但**没有** `currentMonitor`；显示器 getter 是**模块函数** `window.__TAURI__.window.currentMonitor()`。G-6 探针原文：

```
inst.currentMonitor=undefined | mod.currentMonitor=function
| inst.outerPosition=function | inst.innerSize=function
```

PET-21 在 `PetWindow.vue:326`（PET-21 提交时行号）的守卫 `if (!win?.currentMonitor || ...) return null` 测的正是实例上不存在的属性 → `clamp_to_work_area` 恒在首行退出，后面的 `win.currentMonitor()` 永远到不了。G-6 实测后果：100% 停靠 `(1592,722)` → 升 150% 中心锚定到 `(1457,527)`，`overflow_bottom=97px` 离屏，`clamp_target_y=430` 未生效（`onscreen=false`）。

## 2. 修改（白名单内最小 diff）

`frontend/src/views/PetWindow.vue`，仅 `clamp_to_work_area` 的守卫与取数姿势 + 函数注释：

```diff
 async function clamp_to_work_area(): Promise<PhysicalPoint | null> {
-  const win = tauri()?.window?.getCurrentWindow?.()
-  if (!win?.currentMonitor || !win.outerPosition || !win.innerSize) return null
+  const t = tauri()
+  const win = t?.window?.getCurrentWindow?.()
+  const currentMonitor = (
+    t?.window as { currentMonitor?: () => Promise<MonitorInfo | null> } | undefined
+  )?.currentMonitor
+  if (!currentMonitor || !win?.outerPosition || !win.innerSize) return null
   try {
     const [monitor, pos, size] = await Promise.all([
-      win.currentMonitor(),
+      currentMonitor(),
       win.outerPosition(),
       win.innerSize()
     ])
```

注释补充（防再踩）：

```
 * Tauri v2 全局 API：显示器 getter 是**模块函数** `window.__TAURI__.window.currentMonitor()`，
 * 不在 `getCurrentWindow()` 返回的 Window 实例上（实例只有 outerPosition/innerSize）。
 * PET-21 曾在实例上取它导致守卫恒真、运行时不可达（G-6 G6-D2），勿再踩。
```

**为什么不直接改 `TauriApi.window` 的类型**：卡面白名单限定「仅 clamp_to_work_area 函数体」，而 `interface TauriApi` / `TauriWindowHandle` 在函数外。为让 `t?.window?.currentMonitor` 通过类型检查且不越界，在函数内就地收窄（只做类型断言，不新增运行时 API；模块函数已由 G-6 探针实测存在）。

**遗留披露**：`TauriWindowHandle.currentMonitor?:`（`:115`）这个**错误形状**的类型声明仍在——它现在已无使用方（V-2），但留着可能诱导下次误用。删除它超出本卡白名单，交主控在 PET-24（同文件）或后续卡清理；不影响本次运行时代码。

## 3. 验收原始输出

### V-1 · 只改 PetWindow.vue

本卡改完时（PET-24 写入前）：

```
$ git diff --stat -- frontend/
 frontend/src/views/PetWindow.vue | 15 ++++++++++++---
 1 file changed, 12 insertions(+), 3 deletions(-)

$ git diff --stat -- desktop/
（空）

$ git status --short
 M frontend/src/views/PetWindow.vue
```

收尾时（20:17:57 PET-24 向同一文件并发写入 idle-emit 代码后，路径口径不变）：

```
$ git diff --stat -- frontend/
 frontend/src/views/PetWindow.vue | 31 ++++++++++++++++++++++++++++---
 1 file changed, 28 insertions(+), 3 deletions(-)     ← 其中本卡 clamp hunk 仍为 +12/−3，其余 +16 行为 PET-24

$ git diff --stat -- desktop/
（空）
```

本卡 hunk 在合并 diff 中逐字未变（§2 的 diff 即当前文件里的实际内容）；PET-24 的追加只落在 `IDLE_EMIT_INTERVAL`、`onMounted` 的 `setInterval`、`onBeforeUnmount` 的 `clearInterval`，与本卡 `clamp_to_work_area` 无重叠。

### V-2 · 实例误用消除

```
$ grep -n "win.currentMonitor" frontend/src/views/PetWindow.vue
（无输出，EXIT=1）

$ grep -n "currentMonitor" frontend/src/views/PetWindow.vue
115:  currentMonitor?: () => Promise<MonitorInfo | null>      ← 旧的实例类型声明，已无使用方（见 §2 遗留披露）
323: * Tauri v2 全局 API：显示器 getter 是**模块函数** ...
332:  const currentMonitor = (
333:    t?.window as { currentMonitor?: () => Promise<MonitorInfo | null> } | undefined
334:  )?.currentMonitor
335:  if (!currentMonitor || !win?.outerPosition || !win.innerSize) return null
338:      currentMonitor(),
```

### V-3 · 类型门禁

```
$ cd frontend && npm run type-check
> vue-tsc --noEmit
TYPE_CHECK_EXIT=0

$ cd frontend && npm run type-check:tests
> vue-tsc --noEmit -p tsconfig.test.json
TYPE_CHECK_TESTS_EXIT=0
```

以上两次是**本卡改完、PET-24 写入前**的读数。PET-24 并发写入后（20:18）在合并树上复跑，结果一致：

```
$ cd frontend && npm run type-check
TYPE_CHECK_EXIT=0
$ cd frontend && npm run type-check:tests
TYPE_CHECK_TESTS_EXIT=0
$ cd frontend && npm run test:run
 Test Files  6 passed (6)
      Tests  135 passed (135)
TEST_EXIT=0
```

（测试数从 126 → 135 是 PET-24 新增 `tests/pet-idle-emit.spec.ts` 的 9 例，非本卡改动；本卡未新增/修改测试文件。）

### V-4 · 数学与契约未退化

diff 只有上述守卫/取数与注释；以下行**逐字未出现在 diff 中**（现采行号）：

```
347:    const max_x = wa.position.x + wa.size.width - size.width
348:    const max_y = wa.position.y + wa.size.height - size.height
350:    const x = Math.max(wa.position.x, Math.min(pos.x, max_x))
351:    const y = Math.max(wa.position.y, Math.min(pos.y, max_y))
353:    invoke('pet_move_to', { x, y, duration_ms: 0 })
354:    return { x, y }
330:async function clamp_to_work_area(): Promise<PhysicalPoint | null> {
```

返回类型 `Promise<PhysicalPoint | null>`、`catch` 静默 `console.warn` 跳过、`duration_ms: 0` 均保留。

### V-5 · 真壳四档夹紧 —— 待主控 G-6，不声称通过

本卡未起真壳、未跑 `npm run tauri dev`、未重建。修复后的运行时行为仍只有**代码级**保证：

1. 模块函数 `currentMonitor()` 在 G-6 已实测可返回 `workArea=(0,0,2560,1600)`；
2. 本卡只是把 PetWindow 的访问姿势从实例改成模块函数，夹紧数学与 `pet_move_to` 调用一字未动；
3. 因此 G-6 的复测脚本应能走到此前到不了的夹紧分支——但这需要真壳读数确认，**本报告不替 G-6 下结论**。

## 4. 未闭合（交主控）

1. **真壳未复测**：G-6 原始场景（100% 停靠 `(1592,722)` → 150% 中心锚定 `(1457,527)`、`overflow_bottom=97px`）在修复后的 `onscreen` 与夹紧落点未实测。建议 G-6 补测：同一序列下读 `outerPosition/innerSize` 与 `currentMonitor().workArea`，期望夹紧后窗口矩形完整落在工作区内（或窗口大于工作区时左上角钉在工作区原点）；四档各跑一次。
2. **模块函数以「脱方法」方式调用**（`const currentMonitor = t?.window?.currentMonitor; currentMonitor()`）是卡面指定写法，G-6 探针只证明了 `mod.currentMonitor=function` 的存在性；若该实现依赖 `this` 会在真壳暴露。本卡按前提执行，未另行验证，G-6 复测时应能直接暴露。
3. **错误形状的实例类型声明残留**：`TauriWindowHandle.currentMonitor?:`（`:115`）已无使用方但仍在类型里，超出本卡白名单未删，建议 PET-24/后续清理，避免再次诱导误用。
4. **文档索引未更新**：新增本报告后索引份数需 +1（白名单不含索引，交主控）。
5. **PET-24 并发写入**：卡面要求 23 → 24 串行（禁止并行），但收尾时 20:17:57 PET-24 已向同一文件写入 idle-emit 改动，并新增 `frontend/tests/pet-idle-emit.spec.ts`。已核实：与本卡 `clamp_to_work_area` hunk **无文本重叠、未覆盖本卡修改**；合并树复跑 type-check / type-check:tests / 测试均绿（见 §3）。本卡未触碰 PET-24 代码；排序纪律问题在原样交主控。

## 5. 停手检查

- 模块函数 `currentMonitor` 取不到 / `workArea` 形状不符：**未触发**（G-6 已实测存在且形状匹配；本卡未新增 API）。
- 必须改 `apply_ratio` 签名 / `pet.ts` / 新增 IPC：**未触发**（均未动）。
- 与 PET-24 改动面冲突：**无文本冲突**——本卡开工时工作树干净；收尾时 PET-24 已并发写入同一文件的 idle-emit 部分（不同常量/生命周期钩子），本卡 hunk 完好且合并树门禁全绿。串行纪律被外部打破，按事实披露，排序交主控。

未执行：`git commit/push/stash/checkout/reset/clean`、cargo build、真壳、服务重启/kill、密钥读写、mock。未动 `desktop/**`、`capabilities/**`、`pet.ts`、`PetStage.vue`、`silhouette.ts`、`types.ts`、模板/样式。

## 6. 文件清单

本卡产出（仅白名单两个路径）：

```
 M frontend/src/views/PetWindow.vue        clamp hunk +12 / -3（仅守卫/取数 + 函数注释）
?? doc/电子规划/p4/report/PET-23-报告.md  （本文件，新建）
```

工作树 `git status --short` 原文（收回时快照；另两项为 PET-24 并发产出，非本卡）：

```
 M frontend/src/views/PetWindow.vue
?? doc/电子规划/p4/report/PET-23-报告.md
?? frontend/tests/pet-idle-emit.spec.ts
```

（`frontend/src/views/PetWindow.vue` 的全量 diff 现为 +28/−3：其中 +12/−3 属本卡，另 +16 行为 PET-24 的 idle-emit 并发写入。`git diff --stat -- desktop/` 全程为空。）