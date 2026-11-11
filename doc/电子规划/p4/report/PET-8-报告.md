# PET-8 浮窗几何缺陷 A/B 修复 — 实测报告

> 执行：主控会话 · 真壳验收（非浏览器态）
> 环境：150%（DPR=1.5），单屏 1920×1080；HEAD `dde5507` + 本卡改动
> 构建：`cargo build --manifest-path desktop/src-tauri/Cargo.toml` → Finished（无新增 warning）

---

## 1. 只读复核（开工基线）

`Select-String pet.rs` 基线：`main_origin()` 内命中 `outer_position()`；`on_pet_moved()` 内 `last_move` 零命中；`PetShared` 无 `animating`。
PET-6 反例（引用，不重测）：`outer=(2000,800)` 时 `last_move=(1751,950)` 2.5s 不变；`clientOrigin − outer = (11,45)`。
本机复核：主窗外框 `(152,152)`、客户区 `(163,197)`，差值 **(11,45)**，与 PET-6 一致。

---

## 2. 改动（仅 `desktop/src-tauri/src/pet.rs`，`hit.rs` 零改动）

### 2.1 缺陷 A：`main_origin()` 改客户区 + 独立锁缓存

```rust
static MAIN_ORIGIN: Mutex<Option<(f64, f64)>> = Mutex::new(None);

fn main_origin(app: &AppHandle) -> (f64, f64) {
    let fresh = app
        .get_webview_window(crate::MAIN_LABEL)
        .and_then(|w| w.inner_position().ok())
        .map(|p| (f64::from(p.x), f64::from(p.y)))
        .filter(|(x, y)| *x > -30000.0 && *y > -30000.0);
    if let Some(ok) = fresh {
        if let Ok(mut slot) = MAIN_ORIGIN.lock() { *slot = Some(ok); }
        return ok;
    }
    MAIN_ORIGIN.lock().ok().and_then(|s| *s).unwrap_or((0.0, 0.0))
}
```
- `inner_position()` 为客户区左上角（物理像素），与前端 `getBoundingClientRect` 口径一致；
- 缓存锁与 `PetShared` 完全独立，未在已持锁路径里二次加锁（无自死锁；W-5 全程浮窗可响应）；
- 最小化时 Win32 的 `-32000` 被过滤，回退上一次有效原点。

### 2.2 缺陷 B：`on_pet_moved` 写 `last_move` + `animating` 抑制中间帧回退

```rust
g.last_move = Some(Point { x: f64::from(pos.x), y: f64::from(pos.y) });
if g.animating || is_position_valid(app, &g, pos) {
    g.last_valid_position = Some(pos);
    None
} else {
    g.last_valid_position
}
```
`PetShared` 新增 `animating: bool`（默认 false）；`animate_move()` 入口 `set_animating(&app, true)`，两个出口（`duration_ms==0` 分支与动画正常结束）统一在收尾 `set_animating(&app, false)`。

---

## 3. 真机验收（150%，主窗 `(100,100)`，客户区原点 `(111,145)`）

Composer 逻辑矩形 `(276, 368.08, 628, 131.33)`，DPR 1.5 → 屏幕禁区 `x 525..1467, y 697..894`；右上角 `x 1670..2030, y 145..217`；侧栏 `x 111..501`。

### W-1 — 指向 Composer 正中（`pet_move_to(996,796,0)`）

```json
{"tag":"W-1-composer-center","last_move":{"x":1848,"y":1008}  (未变，=回退位置)}
窗口位置：1848,1008（未移动）
```
**✅ 被拒，窗口不动。**

### W-2 — 复跑 PET-6 被误拒的四个坐标

| 坐标 | 期望 | 实测 `last_move` | 判定 |
|---|---|---|---|
| (1700,300) | 合法→成功 | **1700,300** | ✅ |
| (2000,300) | 合法→成功 | **2000,300** | ✅ |
| (1700,100) | 与右上角禁区相交→拒 | 2000,300（未变） | ✅ |
| (1640,300) | 合法→成功 | **1640,300** | ✅ |

原始 JSON（同一轮顺序调用）：
```json
[{"tag":"W-2a-1700,300","before_last_move":{"x":1848,"y":1008},"after_last_move":{"x":1700,"y":300}},
 {"tag":"W-2b-2000,300","before_last_move":{"x":1700,"y":300},"after_last_move":{"x":2000,"y":300}},
 {"tag":"W-2c-1700,100","before_last_move":{"x":2000,"y":300},"after_last_move":{"x":2000,"y":300}},
 {"tag":"W-2d-1640,300","before_last_move":{"x":2000,"y":300},"after_last_move":{"x":1640,"y":300}}]
```
**✅ 缺陷 A 修复生效**（原先被误拒的 3 个合法点全部成功；与右上角相交的 (1700,100) 仍正确拒绝）。

### W-3 — 拖拽落入禁区后回退，`last_move` 必须等于 outerPosition

用 Win32 `SetWindowPos` 把浮窗移到 `(900,750)`（与 Composer 相交，走的是同一条 `WM_MOVE → on_pet_moved` 路径），250ms 后读：

```json
{"last_move":{"x":1640,"y":300},"forbidden":3}
窗口位置：1640,300（已回退到上一合法点）
```
**✅ 缺陷 B 修复生效**：回退发生，且 `last_move == outerPosition`（不再是 PET-6 里停滞的 `(1751,950)`）。

### W-4 — 400ms 动画逐帧采样（28 次）

目标 `(1700,300)`，起点 `(1640,300)`：

```json
[1642,1647,1652,1654,1659,1662,1666,1669,1674,1676,1681,1683,1688,1690,1695,1698,
 1700,1700,1700,1700,1700,1700,1700,1700,1700,1700,1700,1700]
final_last_move = 1700,300
```
**✅ 无中途回退、单调推进到目标、`last_move` 等于目标。**

### W-5 — 最小化主窗口后移动浮窗

```json
最小化主窗 → pet_move_to(996,796,0)：last_move 仍为 1700,300（被拒）
再 pet_move_to(1700,600,0)：last_move = 1700,600（成功）
进程存活：True
```
命中线程 `cursor_local` 复核（PMv2 工具把光标设到浮窗左上角 `(1700,600)`）：
```json
{"cursor_local":{"x":0,"y":0},"last_move":{"x":1700,"y":600}}
```
**✅ 不 panic、无 `-32000` 参与换算（缓存原点仍能正确拒绝 Composer 目标）、cursor_local 合理。**

> 说明：首次用 DPI-unaware 的 PowerShell 调 `SetCursorPos` 时读数会偏（坐标被系统虚拟化），改用 `SetProcessDpiAwarenessContext(-4)` 后即精确为 `(0,0)`；这是取证工具问题，不是产品缺陷。

---

## 4. 静态验收（原始输出）

```
outer_position 命中 3 处：
  L216 注释；L228 start_hit_test 正常用法；L438 pet_move_to 正常用法
  → main_origin 内已 0 处
g.last_move = Some 命中 2 处：L326(on_pet_moved)、L457(pet_move_to)
set_animating：L345 定义 + L352 进入 + L382 收尾（覆盖 duration_ms==0 与动画结束两个出口）
cargo build：Finished，无新增 warning
git diff --stat -- desktop/ ：仅 desktop/src-tauri/src/pet.rs
```

---

## 5. 附带发现（只登记，本卡不改）

- 150% 下浮窗物理尺寸 **540×780**，主窗 1920×1080 且 Composer/侧栏/右上角占位后，**屏内合法的落点极少**：`(1200,200)` 因与右上角禁区相交被拒（`last_move` 回退），属正确行为。
- `pet_move_to` 成功/失败都返回 `null`（`Result<(), String>`），调用方只能靠 `last_move` 判断；诊断结构无 `ok/err` 字段（契约冻结，未改）。

## 6. 结果

| 项 | 结果 |
|---|---|
| 缺陷 A（客户区原点） | ✅ 已修，W-2 判决通过 |
| 缺陷 B（`last_move` + 动画抑制） | ✅ 已修，W-3/W-4 通过 |
| hit.rs | 未改 |
| W-5 最小化 | ✅ |
| 编译 | ✅ 0 error / 0 新增 warning |
