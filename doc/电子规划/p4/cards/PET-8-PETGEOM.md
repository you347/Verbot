# PET-8 · 浮窗位置缺陷 A/B 修复（AG-PET-GEOM）

- 依据：`doc/电子规划/p4/report/PET-6-报告.md` §6-5（缺陷 A：`main_origin` 用 `outer_position()`）、§6-6（缺陷 B：`last_move` 停滞 + `animate_move` 每帧触发 `Moved`）
- 仓库：`c:\Users\Lenovo\Desktop\Verbot`
- 前置事实：两个缺陷已在 PET-6 真机实测中被复现并登记，但**当时明确不修**（PET-6 卡禁止写 Rust）。本卡是它们唯一的修复入口。
- 可写路径：
  - `desktop/src-tauri/src/pet.rs`（主战场）
  - `desktop/src-tauri/src/hit.rs`（**仅在**缺陷 A 的换算式必须调整时；优先零改动）
  - `doc/电子规划/p4/report/PET-8-报告.md`（新建）
- 禁止：
  - 改 `frontend/**` 任何文件（前端几何归 PET-9，尺寸预设归 PET-10）
  - 改 `PET_WIDTH / PET_HEIGHT / PET_MIN_WIDTH / PET_MIN_HEIGHT / EDGE_GAP`（PET-10 职责）
  - 改六个命令的名字、参数名、参数类型（`doc/电子规划/p4/悬浮助手-升级设计.md` §5.2 已冻结）
  - 手改 `desktop/src-tauri/gen/schemas/**`（构建产物，只能由 `cargo build` 重生成，见 PET-13）
  - **与 PET-10 并发**：PET-10 若确证 150% 需要扩窗口，会改同一个 `pet.rs`
- 交付物：`doc/电子规划/p4/report/PET-8-报告.md`

## 现状（先核实，别按文档写）

| 位置 | 当前事实（已核对源码） | 结论 |
|---|---|---|
| `pet.rs` L266-L274 `main_origin()` | `webview_window(MAIN_LABEL)` → `outer_position()` | 缺陷 A 根因：主窗口**外框**原点 |
| `frontend/src/composables/useSafeZone.ts` L10-L13 | 禁区矩形相对主窗口**客户区**左上角，`origin` 恒 `{x:0,y:0}` | 语义是客户区，与上面外框冲突 |
| `desktop/src-tauri/src/hit.rs` `forbidden_to_screen()` | `reported_origin == (0,0)` 时回落到 `main_origin()` | 缺陷 A 的实际生效点，改 `main_origin` 即可全局生效 |
| `pet.rs` L276-L299 `is_position_valid()` | 用 `PET_WIDTH * scale` 造浮窗矩形，与换算后的禁区求交 | 不允许在里面再锁一次状态（见动作 2 的死锁警告） |
| `pet.rs` L301-L321 `on_pet_moved()` | 合法 → 只写 `last_valid_position`；非法 → 回退到上一个合法点。**不写 `last_move`** | 缺陷 B 根因 |
| `pet.rs` L323-L354 `animate_move()` | 每 `ANIM_TICK_MS = 16` 调一次 `set_position`，无任何抑制标志 | 每帧一次 `Moved` → 每帧进 `on_pet_moved` |
| `pet.rs` L397-L434 `pet_move_to()` | 全仓**唯一**写 `last_move` 的地方 | 拖拽路径因此读数停滞 |
| `pet.rs` L55-L68 `PetShared` | 有 `last_move / last_valid_position`，**无** `animating`、**无** 原点缓存 | 动作 2/3 需要新增字段 |
| `desktop/src-tauri/src/lib.rs` L127-L141 | `Moved` 事件 → `pet::on_pet_moved` | 本卡不改这里 |
| PET-6 实测反例 | `outer = (2000,800)` 时 `pet_get_diagnostics().last_move = (1751,950)`，2.5s 不变；`clientOrigin − outer = (11,45)` | 两缺陷的原始证据，报告里引用，不要重测去"覆盖"它 |

## 动作

### 1. 复核（只读，先把现状跑成基线）

```powershell
Select-String -Path desktop\src-tauri\src\pet.rs -Pattern 'outer_position|inner_position|last_move|animating|fn main_origin|fn on_pet_moved|fn animate_move'
# 期望：main_origin 内命中 outer_position；on_pet_moved 内 last_move 零命中；无 animating 字段
cargo build --manifest-path desktop\src-tauri\Cargo.toml
# 期望：编译通过（本卡开工前必须有一次干净的基线）
```

### 2. 修缺陷 A：`main_origin()` 改客户区 + 缓存 + 防自死锁

**硬约束（会直接卡住实现）**：`main_origin()` 是在 `is_position_valid(app, &g, pos)` 内部被调用的，而调用方**已经持有** `Mutex<PetShared>` 的锁（`on_pet_moved` L304、`pet_move_to` L416 都是先 `lock()` 再传 `&g`）。因此：

> **绝不允许**在 `main_origin()` 里再写 `app.state::<Mutex<PetShared>>().lock()` —— 自死锁，表现为浮窗永久卡住。

原点缓存必须走**独立的锁**：

```rust
// 文件级静态：与 PetShared 的锁完全独立
static MAIN_ORIGIN: Mutex<Option<(f64, f64)>> = Mutex::new(None);

fn main_origin(app: &AppHandle) -> (f64, f64) {
    let fresh = app
        .get_webview_window(crate::MAIN_LABEL)
        .and_then(|w| w.inner_position().ok())
        .map(|p| (f64::from(p.x), f64::from(p.y)))
        // 主窗口隐藏/最小化时 Windows 可能给 -32000：视为无效
        .filter(|(x, y)| *x > -30000.0 && *y > -30000.0);

    if let Some(ok) = fresh {
        if let Ok(mut slot) = MAIN_ORIGIN.lock() {
            *slot = Some(ok);
        }
        return ok;
    }
    MAIN_ORIGIN.lock().ok().and_then(|s| *s).unwrap_or((0.0, 0.0))
}
```

- `inner_position()` 是"客户区左上角（物理像素）"，与前端 `getBoundingClientRect` 的客户区口径一致。
  **动手前先用 `cargo doc` / IDE 补全确认本仓库 tauri 版本（2.12.5）里该方法的真实名字**：PET-6 报告写的是 `client_area_position()`，若该 API 不存在，用 `inner_position()`，**不要为了对上文档去写不存在的函数**。
- `-30000` 是 Win32 把窗口挪到屏幕外时的典型值；`show_pet/hide_pet` 不改主窗口，但用户最小化主窗口后浮窗仍可能被移动，此时用上一次的有效原点。
- 若 `inner_position()` 实测仍与客户区差若干像素（例：自绘标题栏），**不许**直接在算式里加 `11` / `45` 这类魔法偏移；必须先贴 Win32 `GetClientRect` + `ClientToScreen` 的取证，再改。

### 3. 修缺陷 B：`on_pet_moved` 写 `last_move` + 动画期抑制禁区校验

`PetShared` 增加一个字段（默认 `false`）：

```rust
pub animating: bool,
```

`on_pet_moved` 改成：

```rust
pub fn on_pet_moved(app: &AppHandle, pos: PhysicalPosition<i32>) {
    let state = app.state::<Mutex<PetShared>>();
    let fallback = {
        let Ok(mut g) = state.lock() else { return; };
        g.last_move = Some(Point { x: f64::from(pos.x), y: f64::from(pos.y) });
        if g.animating {
            // 动画中间帧不参与禁区判定，否则会被中途回退打断
            g.last_valid_position = Some(pos);
            None
        } else if is_position_valid(app, &g, pos) {
            g.last_valid_position = Some(pos);
            None
        } else {
            g.last_valid_position
        }
    };
    // …以下 set_position 回退逻辑保持不变
}
```

`animate_move` 的首尾加标志（注意 `duration_ms == 0` 分支也要复位）：

```rust
fn set_animating(app: &AppHandle, on: bool) {
    if let Ok(mut g) = app.state::<Mutex<PetShared>>().lock() { g.animating = on; }
}
```

- 进入 `thread::spawn` 后**第一件事** `set_animating(&app, true)`，最后一件事 `set_animating(&app, false)`；`duration_ms == 0` 分支在 `set_position` 后立刻复位。
- 不复位会永久关闭禁区校验（比原缺陷更糟），因此**必须**在 `animate_move` 的两个出口都复位。
- 不要在 `on_pet_moved` 里判断"是不是同一坐标"来做去抖——每帧都写 `last_move` 才是本卡要的语义（`last_move` = 最后一次真实落点）。

### 4. 编译与静态断言

```powershell
cargo build --manifest-path desktop\src-tauri\Cargo.toml
# 期望：Finished，0 warning 新增
Select-String -Path desktop\src-tauri\src\pet.rs -Pattern 'outer_position'
# 期望：命中数比动作 1 的基线少 1（main_origin 内那处消失；pet_move_to / start_hit_test 里的正常用法保留）
Select-String -Path desktop\src-tauri\src\pet.rs -Pattern 'g\.animating'
# 期望：命中 ≥ 3（on_pet_moved 判定 1、设置 2 处以上）
```

### 5. 真机验收（`npm run tauri dev`，150% 缩放，与 PET-6 同环境）

| 编号 | 步骤 | 通过标准 |
|---|---|---|
| W-1 | 主窗口贴在屏幕 `(100,100)`；`pet_move_to(x, y, 0)` 指向 Composer 正中 | 被拒，日志出现 `pet_move_to 目标命中禁区`；窗口位置不变 |
| W-2 | **复跑 PET-6 被误拒的坐标**：`(1700,300)` / `(2000,300)` / `(1700,100)` / `(1640,300)` | 落在合法区时**必须成功**（这是缺陷 A 的判决性证据）；仍被拒要贴出当时禁区矩形 |
| W-3 | 拖拽到禁区后松手 | 回退发生；随后 100ms 内 `pet_get_diagnostics().last_move` **等于** `outerPosition`（缺陷 B 的判决性证据） |
| W-4 | `pet_move_to` 400ms 动画期间逐帧采样（≥20 次） | 无中途回退；落点线性；`last_move` 等于目标 |
| W-5 | 最小化主窗口后再移动浮窗 | 不 panic、不出现 `-32000` 参与换算；`cursor_local` 仍合理 |

> 取证通道（PET-6 已验证）：主窗口 CDP target 里执行 `__TAURI__.core.invoke('pet_get_diagnostics')`；**`-Match` 必须带路径**（`localhost:5175` 会先命中 `/pet`），且 Vue/DOM patch 异步，操作后等 ≥300ms 再读。

## 验收（贴原始输出，不许只写「已通过」）

```powershell
# 1. 编译
cargo build --manifest-path desktop\src-tauri\Cargo.toml

# 2. main_origin 不再用外框
Select-String -Path desktop\src-tauri\src\pet.rs -Pattern 'fn main_origin' -Context 0,10
# 期望：函数体内 outer_position 零命中

# 3. 缺陷 B 落点
Select-String -Path desktop\src-tauri\src\pet.rs -Pattern 'g\.last_move = Some' -Context 0,1
# 期望：命中 ≥ 2（pet_move_to 与 on_pet_moved 各一）

# 4. 动画标志复位（两个出口）
Select-String -Path desktop\src-tauri\src\pet.rs -Pattern 'set_animating' -Context 0,0
# 期望：定义 1 + 调用 ≥ 3（进入 / 正常结束 / duration_ms==0）

# 5. 只改了 pet.rs（hit.rs 未动）
git status --short
git diff --stat -- desktop/
# 期望：desktop/src-tauri/src/pet.rs 一处；hit.rs 若改动必须在报告里给出「为什么非改不可」
```

> **【主控补记 2026-11-16】**
> 本卡验收第 4 项「`set_animating` **定义 1 + 调用 ≥ 3**（进入 / 正常结束 / duration_ms==0）」是**形状字面判据**，后续卡**不要再拿这条 grep 当否决条件**。
> 现采实况（`grep -n set_animating desktop/src-tauri/src/pet.rs`）：定义 1 处 `:514`；调用 2 处 `:521`（进入，置 `true`）、`:551`（退出，置 `false`）——「调用」实际只有 **2 次**，字面 grep「≥3 次调用」**不过**。
> 语义**成立**：`animate_move` 的 `duration_ms == 0` 分支（`:523`）**不早退**，与正常结束路径（`:528`~`:551`）**共用同一次 `set_animating(&app, false)` 复位**，所以「进入必置 true、两出口必复位 false」的语义由 `:521` + `:551` 两点即已满足，无需第三次调用。
> 请改用语义判据：**「`duration_ms == 0` 与正常结束两条路径都必须走到 `set_animating(false)`」**；核对时以 `:551` 的复位对两条分支都可达为准。

## 上报（停手，不要自作主张）

- `inner_position()` 语义与客户区不符、且必须改 `hit.rs` 才能对齐 → 贴取证后停手，等主控裁决，**不要**写入 `(11,45)` 之类的常量补偿。
- 出现**自死锁**（浮窗完全不再响应、CPU 空转）→ 立即回滚动作 2，检查是否在持有 `PetShared` 锁的路径里又锁了一次。
- W-2 仍有合法坐标被拒 → 不要降低禁区判定强度（不许把 `rect_intersects_any` 改成"中心点判定"），先查是否还有第二处 `outer_position` 参与换算。
- 需要新命令或改 `PET_WIDTH` → **不属本卡**，转 PET-10，并按下发说明串行。
- 环境无法构造（无法起壳、无 150%）→ 如实写「未实测」，**不得**把静态断言当运行时结论。