# PET-24 报告 · 修 G6-D1：权威命中区待机冻结（PetWindow 低频周期上报）

- 卡片：PET-24（主控直接派发）· 2026-11-17
- 依据：`doc/电子规划/p4/report/PET-Wave5-G6-真壳验收.md` §2 B/J-6（IPC b2→b5 逐字冻结、冷启动停 55%/90%）、§3 G6-D1；`PET-20-报告.md` §6.3（上报节奏明确留在卡外、点名 PetWindow）；G-5 §3 D-5 lineage
- 白名单：`frontend/src/views/PetWindow.vue` / `frontend/tests/pet-idle-emit.spec.ts`（新）/ 本报告（新）
- 真壳：**未起**（禁令）。本报告只声称**代码级修复完成**；J-6 <8px 稳健性留主控 G-6 同帧复测。

## 0. 结论速览

| 判据 | 结果 | 一句依据 |
| --- | --- | --- |
| V-1 只改白名单 | **通过（含并发说明，见 §6）** | `git diff --stat -- frontend/` 仅 `PetWindow.vue`；新 spec 为 untracked；`desktop/` diff 空 |
| V-2 周期+清理 | **通过** | `IDLE_EMIT_INTERVAL`（:265）、`setInterval`（:507）、`clearInterval`（:541）均有命中；`onBeforeUnmount` 含清理 |
| V-3 低频 | **通过** | `IDLE_EMIT_INTERVAL = 250`（≈4/s，≥200ms，远低于 100ms 节流上限的 10/s） |
| V-4 类型+测试 | **通过** | `type-check` SRC_EXIT=0；`type-check:tests` TESTS_EXIT=0；`test:run` 6 文件 **135 passed / 0 skipped**，TEST_EXIT=0 |
| V-5 采样未动 | **通过** | `git diff -- frontend/src/components/pet/` 为空（PetStage/silhouette/tracker 零改动） |
| V-6 真壳 J-6 <8px | **【待主控 G-6 同帧复测】** | **IPC 待机冻结已消除（代码级），<8px 稳健性留主控同帧裁定** |

## 1. 开工快照与前置

| 项 | 值 |
| --- | --- |
| 仓库 / 分支 / HEAD | `C:\Users\Lenovo\Desktop\Verbot` / `master` / `885238c` |
| 开工工作树 | `git status --short` **空**（干净） |
| 串行前置（PET-23） | 开工时仓库内**无 PET-23 的任何痕迹**（无提交、无分支、无报告、无暂存）；施工中途 PET-23 才以同文件并发落盘，见 §6 |
| npm / node | `D:/Nodejs/npm.cmd` / v26.13.0 |
| 基线用例 | 5 文件 126 例（G-6 §2 E 口径），本卡后 6 文件 135 例 |
| 真壳 / 服务 / 密钥 | 未起真壳、未重启/kill 服务、未读任何密钥、未写 `.run/` |

### 1.1 G-6 已钉死的事实（本卡不改口径）

- Rust `set_ignore_cursor_events` 用的是 **IPC 上报值**，不是 DOM `.pet-stage__hit`；DOM 实时跟随不能替代 IPC。
- IPC 只在 `PetWindow` 的事件触发 `schedule_emit()` 时被刷新 → 长待机无事件即冻结：冷启动停在 55%/90% 保守矩形 `81,26,198,468`（下沿恒越界 14.7px），dispatch 一次后冻结在 `73,12,212,499`（b2→b5 逐字不变），同期 DOM 在动。
- PET-20 的 alpha 实测源修复本身生效（FPS 164、`isFallback=false`、无采样失败告警）；缺的只是上报节奏。

## 2. 实现（动作 1~5，白名单内最小 diff）

`frontend/src/views/PetWindow.vue`：

```ts
// :264-265 —— 低频常量（≈4 次/秒）
const IDLE_EMIT_INTERVAL = 250

// :272 —— 与既有 timer lets 同族
let idle_emit_timer = 0

// :502-510 —— onMounted：setup_observer() + 首次 schedule_emit() 之后启动
idle_emit_timer = window.setInterval(() => {
  if (disposed || !visible.value) return
  schedule_emit()
}, IDLE_EMIT_INTERVAL)

// :540-543 —— onBeforeUnmount：与既有 timer 清理同族
if (idle_emit_timer) {
  window.clearInterval(idle_emit_timer)
  idle_emit_timer = 0
}
```

- **复用不重写**：`emit_regions`/`schedule_emit`/`collect_regions` 一行未动。周期只是让 `rect()` 在待机时也被读：`schedule_emit` 的 100ms 节流 + `last_key` 去重继续生效——轮廓稳态不发、摆动时约 4 次/秒刷新 IPC，事件门控全部保留（additive）。
- **门控**：`visible = !doc_hidden && !unloaded`（:228，与 canvas 挂载同一口径）；隐藏/卸载态直接 return，`unloaded`（hide 后 200ms）置位后停报；卸载时无论 timer 是否触发，`disposed` 也兜底。不产生空报。
- **注释口径**：代码注释写明「只消除待机冻结，不承诺 <8px 恒达标（同帧稳健性留 G-6 复测）」。

行为预期（代码级，非真壳实测）：

1. 冷启动：即使无任何事件，250ms 内也会读一次 `rect()`；tracker 未采到时先报保守矩形，采到后 `last_key` 变化 → IPC 自动从 `55%/90%` snap 到实测，不再「无事件就永远停在保守矩形」。
2. 待机：tracker 每 ~200ms 更新 `rect()`，周期上报每 250ms 读一次；摆动导致的矩形变化最多滞后 ~250ms + 采样相位，IPC 不再逐字冻结。
3. 隐藏：`doc_hidden` / `unloaded` 为真时回调直接返回；重新可见时既有 `visibilitychange` 事件会立即补一次上报。

## 3. 测试形态说明：为什么是源码级门禁而不是 fake timers

卡面动作 6 是「鼓励」项，期望 fake timers + mock invoke/tauri 挂载验证。实际底座有一条硬约束：

- `frontend/vitest.config.ts` 头注释明令「**测试不得 import 任何 `.vue`**」（不加载 `@vitejs/plugin-vue`）；
- `package.json` / `vitest.config.ts` / `tsconfig.json` 均在本卡**禁止**清单内，无法为挂载测试扩底座；
- 因此「fake timers 挂载 PetWindow」在本卡白名单内不可实现。

如实降级为 `tests/pet-idle-emit.spec.ts` 的**源码结构门禁**（node:fs 读 SFC 文本，9 例）：

1. `IDLE_EMIT_INTERVAL` 为整数且 ≥200、≤1000（低频、不逐帧）；
2. 全文件仅一个 `setInterval`，周期使用该常量；
3. 周期注册位于 `setup_observer() + 首次 schedule_emit()` 之后（挂载顺序）；
4. 回调先做 `disposed` / `visible.value` 门控，再 `schedule_emit()`；
5. 回调不直接 `emit_regions` / `invoke` / `requestAnimationFrame`（不绕过节流与 dedup）；
6. `MIN_INTERVAL = 100`、`last_key` 短路、`schedule_emit` 定义原样保留（未重写语义）；
7. 事件门控的 `schedule_emit()` 调用数 ≥5（additive 不替代）；
8. `onBeforeUnmount` 清理 `idle_emit_timer` 并清零；
9. 清理位于 `disposed = true` 之后。

**这不是运行时证据**：它不能证明 250ms 定时器在真壳里实际触发节奏，也不能证明 J-6 <8px。测试文件头与报告均按此口径标注。

## 4. 验收原文

### 4.1 V-1 / V-5（白名单与采样未动）

```
$ git status --short
 M frontend/src/views/PetWindow.vue
?? doc/电子规划/p4/report/PET-23-报告.md
?? frontend/tests/pet-idle-emit.spec.ts

$ git diff --stat -- frontend/
 frontend/src/views/PetWindow.vue | 31 ++++++++++++++++++++++++++++---
 1 file changed, 28 insertions(+), 3 deletions(-)

$ git diff --stat -- desktop/
（空）

$ git diff -- frontend/src/components/pet/
（空）
```

说明：`28 insertions / 3 deletions` 是 **PET-23（+12/−3）与本卡（+16/−0）合并后**的数字（hunk 不相邻，见 §6）；`PetStage.vue` / `silhouette.ts` / tracker 采样率 / `rect()` 契约均零改动。

### 4.2 V-2 / V-3（周期与清理命中）

```
$ grep -n "setInterval\|clearInterval\|IDLE_EMIT_INTERVAL" frontend/src/views/PetWindow.vue
265:const IDLE_EMIT_INTERVAL = 250
507:  idle_emit_timer = window.setInterval(() => {
510:  }, IDLE_EMIT_INTERVAL)
541:    window.clearInterval(idle_emit_timer)
```

`IDLE_EMIT_INTERVAL = 250 ≥ 200`，≈4 次/秒。

### 4.3 V-4（类型 + 测试，含 passed/skipped）

```
$ npm run type-check
> vue-tsc --noEmit
SRC_EXIT=0

$ npm run type-check:tests
> vue-tsc --noEmit -p tsconfig.test.json
TESTS_EXIT=0

$ npm run test:run
 ✓ tests/pet-idle-emit.spec.ts (9 tests) 6ms
 ✓ tests/emotion-wordlist-parity.spec.ts (15 tests) 8ms
 ✓ tests/silhouette.spec.ts (19 tests) 15ms
 ✓ tests/pet-task-state.spec.ts (26 tests) 16ms
 ✓ tests/pet-emotion-store.spec.ts (50 tests) 11ms
 ✓ tests/safe-zone.spec.ts (16 tests) 22ms

 Test Files  6 passed (6)
      Tests  135 passed (135)
   Duration  1.24s
TEST_EXIT=0
```

无 `skipped` 计数行 = **0 skipped**（vitest 仅在存在 skipped 时显示该列）。

## 5. 未闭合

1. **IPC 待机冻结已消除（代码级），<8px 稳健性留主控同帧裁定。** 250ms 周期能否把 G-6 的 5 帧 IPC 偏差压进 8px，仍取决于 tracker 采样相位 + 待机摆动 + 截图/读数偏斜；本卡未起真壳，不得声称 J-6 通过。
2. **周期触发节奏未运行时实测。** 本卡无法挂载 SFC（§3），250ms 定时器在 WebView 里的实际抖动、与事件 emit 的合并顺序，需 G-6 用 IPC 时间序列取证。
3. **低频代价未实测。** 理论增量 ≈4 次/秒的 `collect_regions + JSON.stringify`（值不变则连 `invoke` 都不发），远低于 100ms 节流上限；但「无掉帧 / 无 IPC spam」需真壳 FPS 与 IPC 计数佐证。
4. **PET-23 串行纪律被并发破坏（见 §6）**，提交排序需主控裁决。

## 6. 停手条件上报：与 PET-23 同文件并发落盘

- 开工时仓库无 PET-23 痕迹，工作树 clean；本卡按派单顺序先落地。
- 本卡完成编辑与首轮门禁后，**PET-23 在同一工作树并发落盘**：新增 `PET-23-报告.md`，并在 `PetWindow.vue` 写入 `clamp_to_work_area` 的 `currentMonitor` 修复（其报告自述「本卡先做」）。
- **判定：命中停手条件「与 PET-23 改动面冲突 → 停，报主控排序」中的排序冲突项。** 两处 hunk 位置不相邻（PET-23 :323-341；PET-24 :261-272 / :502-510 / :540-543），**无文本冲突、无相互覆盖**；两卡各自声明只改 PetWindow.vue，合并后语义互不依赖。
- 本卡的处理：**未回滚、未改写 PET-23 的任何内容**；在两卡合并后的工作树上重跑三套门禁（§4.3，全绿），并在本报告登记。**未 commit、未 stage**；若主控要求拆成两次提交，同一文件的分离 hunk 需要主控按 patch 处理。
- 建议主控：按 PET-23 → PET-24 顺序提交（两卡 hunk 独立），之后 G-6 复测把两张卡的修复一并验证（G6-D2 夹紧 + G6-D1 冻结）。

其余停手条件均未触发：周期未造成逐帧/spam（复用 100ms 节流 + dedup）；未改 `pet.ts` / Rust / 新增 IPC；采样域零改动。

## 7. 文件清单

| 路径 | 类型 | 说明 |
| --- | --- | --- |
| `frontend/src/views/PetWindow.vue` | 修改（本卡 +16/−0） | `IDLE_EMIT_INTERVAL=250`、`idle_emit_timer`、visible 门控周期 `schedule_emit()`、卸载清理 |
| `frontend/tests/pet-idle-emit.spec.ts` | 新增 | 9 例源码级门禁（非运行时/真壳证据） |
| `doc/电子规划/p4/report/PET-24-报告.md` | 新增 | 本报告 |