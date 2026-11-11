# PET-1 · 壳层：pet 窗口 + 点击穿透 + 不抢焦点 · 执行报告

- 角色：`AG-DESKTOP-SHELL`（本轮由主控执行）
- 执行时间：2026-11-04 20:44 → 21:26（Asia/Tokyo）
- 仓库：`c:\Users\Lenovo\Desktop\Verbot`
- 依据：`doc/电子规划/p4/cards/PET-1-SHELL.md`、`doc/电子规划/p4/悬浮助手-升级设计.md` §2/§4.1/§5.2/§5.3/§5.4/§5.5/§6/§7.3、ADR D41、`p4/P4落地设计.md` §2.3
- 交付物：本文件

---

## 0. 结论（先看四行）

1. **12 条动作全部落地**，新增 `src/pet.rs`（六个命令 + 事件中继 + 命中轮询 + 安全区 + 热键）、`src/hit.rs`（几何 + `GetCursorPos`），`lib.rs` 已瘦身为「run() / 托盘 / main 窗口」。
2. **代码级验证通过**：`rustc --emit=metadata` 全量类型检查 **EXIT=0 / 0 warning**；`clippy-driver` lint **EXIT=0**；`hit.rs` 测试代码类型检查 **EXIT=0**；`scripts/desktop.ps1 status` 能打印 pet 行。类型检查过程中发现并修复了 4 个真实编译错误（见 §3.2）。
3. **`cargo build` / `cargo clippy` 完整命令与全部真机验收未达成**——本机当前会话**没有 MSVC `link.exe` 与 Windows CRT/SDK 导入库**，任何 Windows 原生二进制都链不出来。这不是代码问题，证据与降级方案见 §4。
4. **验收口径已按开工前基线改为「增量」**：全局 `git status --short` 在本仓库有 43 项基线改动、且 PET-2/3 正在并行写 `frontend/**`，按原口径必挂。本卡增量 ⊆ `{desktop/src-tauri/**, scripts/desktop.ps1}`，见 §3.6。

> **状态：代码完成，构建与真机待环境恢复后补跑。** 未伪造任何数字，未把「类型检查通过」写成「cargo build 通过」。

---

## 1. 开工前核实（防骗项逐条）

| 提示词声称 | 实测 | 结论 |
|---|---|---|
| README:5 仍写 P0 | `当前处于 **P0 阶段（工程准备）**` | 属实 |
| README §二 17 表 / 13 模块 / 无 `desktop/` | 属实 | 属实 |
| ADR §16.6.1（v1.12，11-03）23 表 / 20 模块 / D24 作废 / `callback_failed`、`task_cancelled` 不进契约 | 全文核对，逐条对得上 | 属实 |
| `frontend/src/styles/variables.css` 不存在 | `styles/` 只有 `fonts/index/interactions/motion/theme.css` | 属实 |
| `prototype/ui-prototype.html` 2248 行 | `wc -l` = **2247** | **轻微偏差 1 行**（末尾无换行），不影响判断 |
| `lib.rs:7` 注释「已移除 orb / Alt+Space」 | 第 7 行原文一致；全文 81 行、只建 `main` | 属实 |
| `capabilities/default.json` = `["main","orb"]` | 原文一致 | 属实 |
| `Cargo.toml` 已有 `tauri-plugin-global-shortcut = "2"`、`tray-icon` | 第 16/17 行一致 | 属实 |
| `tauri.conf.json`：`withGlobalTauri:true`、`app.windows:[]`、`devUrl 5175` | 一致 | 属实 |
| `Tauri桌面壳-说明.md:73` 指向不存在的 `report/P4-B-报告.md` | `report/` 内无该文件 | 属实 |
| 文档索引 §四 `P4落地设计.md` 重复两行（83「待编写」/ 89「已冻结」） | 两行都在 | 属实（**第 89 行是主控 10-31 加登记时未删旧行造成**，留给 PET-5 收口） |
| `desktop/README.md` 存在、归 PET-5 | 970 B，10-31 21:23 | 属实 |

**开工前基线快照**：`git status --short > .run/pet1-baseline.txt`，共 **43 项**（frontend 21+ / doc 10+ / pdf 1 / scripts 1）。

---

## 2. 十二条动作逐条

| # | 动作 | 文件 | 结果 |
|---|---|---|---|
| 1 | 拆文件：`lib.rs` 只留 `run()`/托盘/main；宠物逻辑进 `pet.rs`；命中几何进 `hit.rs` | `src/lib.rs`（重写，81→约 145 行）、`src/pet.rs`（新建）、`src/hit.rs`（新建） | ✅ 完成。`mod hit; mod pet;` |
| 2 | 建 pet 窗口，参数逐条照 §2 | `pet.rs::build_pet_window` | ✅ `decorations(false)` / `transparent(true)` / `shadow(false)` / `always_on_top(true)` / `skip_taskbar(true)` / `resizable(false)` / `focused(false)` / `focusable(false)` / `inner_size(360,520)` / `min_inner_size(240,320)` / `visible(false)` / `{DEV_URL}/pet` / label `pet` |
| 3 | 不抢焦点三级降级 | `pet.rs::build_pet_window` / `apply_noactivate` | ✅ 三级全实现：构建期 `.focusable(false)` → 运行时 `set_focusable(false)` → Win32 `WS_EX_NOACTIVATE`。**核实 tauri 2.12.5 前两级均可用**（源码 `webview_window.rs:927` / `:2397`）。`show_pet()` 独立、**绝无 `set_focus()`**；`show_window()` 保留给 main 并加注释 |
| 4 | 默认穿透 + 复原 | `pet.rs` | ✅ 建窗后 `set_ignore_cursor_events(true)`；`hide_pet` / `pet_set_visible(false)` / `WindowEvent::Destroyed` **全部复原为 `true`**（提示词里漏了方向，按卡片与 §4.1 补齐，见 §6 问题 2） |
| 5 | 60ms 命中轮询 | `pet.rs::start_hit_test`、`hit.rs::cursor_position` | ✅ `std::thread` + 60ms；`GetCursorPos` → 减 `outer_position()` → 除 `scale_factor()` → 与 regions 求交；**只在 hit 翻转时** `set_ignore_cursor_events`；不可见时 `continue`；regions 空 = 全穿透 |
| 6 | 六个命令 + `Mutex<PetShared>` | `pet.rs` | ✅ `pet_dispatch` / `pet_report_safe_zones` / `pet_move_to` / `pet_set_visible` / `pet_report_hit_regions` / `pet_get_diagnostics`。`PetShared{regions, forbidden, origin, scale, viewport, last_dispatch, last_move, last_valid_position, ignore_cursor, hit, cursor_local}`。**每个命令都加 `#[tauri::command(rename_all = "snake_case")]`**（Tauri v2 默认 camelCase，否则 `duration_ms` / `turn_id` 接不到，见 §5） |
| 7 | 事件中继 | `pet.rs` | ✅ `pet_dispatch` → `emit_to("pet", "pet://state", payload)`；`pet_move_to` 16ms tick 线性插值 `set_position`，结束发 `pet://dodge`；`pet_set_visible` / `toggle_pet` 发 `pet://visible` |
| 8 | 安全区校验 | `pet.rs::is_position_valid` / `on_pet_moved`、`hit.rs::forbidden_to_screen` | ✅ `pet_report_safe_zones` **只存数据**；`pet_move_to` 与 `on_window_event(Moved)` 都过「与 forbidden 求交 → 有交集则拒绝并回退 `last_valid_position`」。**补了 §5.4 的坐标换算**（见 §6 问题 3） |
| 9 | 热键 `Alt+Space` | `lib.rs` plugin + `pet.rs::register_hotkey` | ✅ `GlobalShortcutExt::register("alt+space")`，失败**不 panic**，`eprintln!` 写明可能被输入法/系统占用，降级为托盘菜单 |
| 10 | 托盘三项 | `lib.rs` | ✅ 「显示主界面 / 显示悬浮助手 / 退出」；左键托盘仍显示 main |
| 11 | capabilities | `capabilities/default.json` | ✅ `windows: ["main","pet"]`；补 `core:event:default`、`core:window:allow-start-dragging`（两者均已在 `gen/schemas/desktop-schema.json` 中核实存在）；**未上 `core:all`** |
| 12 | `desktop.ps1 status` 加 pet 行 | `scripts/desktop.ps1` | ✅ 新增 `Get-PetStatusLine`，只读源码常量、不起进程。**读 `src/pet.rs` 而非 `lib.rs`**（动作 1 已把常量搬走，见 §6 问题 4） |

**附带**：`Cargo.toml` 加 `windows = 0.62.2`（仅 `cfg(windows)`，features 只开 `Win32_Foundation` + `Win32_UI_WindowsAndMessaging`），版本与 tauri 2.12.5 传递依赖一致以复用 `HWND` 类型；`description` 由「orb window」改为「main + pet floating assistant window」。`Cargo.lock` 由 cargo 自动更新依赖边。

---

## 3. 验收原始输出

### 3.1 工具链与基线

```
$ rustc --version
rustc 1.99.1 (58cf8f9c3 2026-10-13)
$ cargo --version
cargo 1.99.1 (5f94df478 2026-08-27)
$ git status --short > .run/pet1-baseline.txt; wc -l < .run/pet1-baseline.txt
43
```

### 3.2 `cargo build`（**失败，环境阻塞**）

```
$ cd desktop/src-tauri && cargo build
   Compiling verbot-desktop v0.1.0 (...\desktop\src-tauri)
error: linking with `link.exe` failed: exit code: 1
  = note: link: missing operand after '\377\376'
          Try 'link --help' for more information.
note: `link.exe` returned an unexpected error
note: you may need to install Visual Studio build tools with the "C++ build tools" workload
error: could not compile `verbot-desktop` (build script) due to 1 previous error
```

换 PowerShell（避开 Git Bash 的 GNU `link`）：

```
> cargo build --message-format short
error: linker `link.exe` not found
note: the msvc targets depend on the msvc linker but `link.exe` was not found
```

环境取证（详见 §4）：

```
$ rustc -vV | grep host
host: x86_64-pc-windows-msvc
$ find "/c/Program Files" "/c/Program Files (x86)" -iname "link.exe"
/c/Program Files/Git/usr/bin/link.exe          ← 只有 Git 的 GNU link
> Get-ChildItem 'C:\Program Files\Microsoft Visual Studio\18' -Force
（空目录）
> Get-ChildItem 'C:\Program Files (x86)\Windows Kits\10' -Force
UnionMetadata                                  ← 无 Lib / Include
> where.exe link
INFO: Could not find files for the given pattern(s).
```

### 3.3 降级验证：`rustc --emit=metadata` 全量类型检查（**通过**）

绕开链接器，用已编译的 rlib 直接对 `src/lib.rs`（含 `generate_context!` / `generate_handler!` 宏展开）做类型检查：

```
$ rustc --edition 2021 --crate-type lib --emit=metadata --cfg desktop --cfg dev \
    -L dependency=target/debug/deps \
    --extern tauri=... --extern serde=... --extern serde_json=... \
    --extern tauri_plugin_global_shortcut=... --extern windows=... \
    src/lib.rs -o /tmp/pet1-check.rmeta
```

**首轮发现 4 个真实编译错误**（原始输出节选）：

```
error[E0282]: type annotations needed
   --> src\pet.rs:137:23   .map_err(|e| e.to_string())?  → 类型必须已知
error[E0308]: mismatched types
   --> src\lib.rs:70:49    expected `&AppHandle`, found `&mut App`
error[E0716]: temporary value dropped while borrowed
   --> src\pet.rs:240:25 / 249:29   app.state::<...>().lock() 的临时值
error: aborting due to 4 previous errors
```

**修复**：
- `pet.rs:137` → `.parse::<tauri::Url>()`（turbofish 固定 Ok 类型，Err 才能推断；`tauri::Url` 是 `url::Url` 的 re-export，`tauri-2.12.5/src/lib.rs:92`）
- `lib.rs:70` → `pet::build_pet_window(app.handle(), DEV_URL)`
- `pet.rs:240/249` → 先 `let state = app.state::<Mutex<PetShared>>();` 再 `state.lock()`

**复验**：

```
$ rustc ... src/lib.rs -o /tmp/pet1-check.rmeta
warning: constant `HOTKEY` is never used
warning: struct `SafeZones` is never constructed
warning: 2 warnings emitted
RUSTC_EXIT=0
```

消除两个 dead_code 警告（`SafeZones` 删除、日志改用 `pet::HOTKEY`）后最终复验：

```
=== 主 crate 类型检查 ===
MAIN_EXIT=0              （无输出，0 error / 0 warning）
=== hit.rs 测试代码类型检查 ===
$ rustc --edition 2021 --test --emit=metadata ... src/hit.rs -o /tmp/pet1-hit-test.rmeta
HIT_EXIT=0
```

### 3.4 clippy lint（**通过，但非 `cargo clippy` 完整命令**）

```
$ cargo clippy --version
error: 'cargo-clippy.exe' is not installed for the toolchain 'stable-x86_64-pc-windows-msvc'.
$ rustup component add clippy
info: downloading component clippy          → EXIT=0
$ clippy-driver --edition 2021 --crate-type lib --emit=metadata --cfg desktop --cfg dev \
    -L dependency=target/debug/deps --extern ... src/lib.rs -o /tmp/pet1-clippy.rmeta
CLIPPY_EXIT=0            （0 error / 0 warning）
```

> `cargo clippy` 本身仍会触发 build script 链接，故改用 `clippy-driver` 对同一 crate 做等价 lint。

### 3.4.1 最终代码复验（上述检查之后又清理过 `pet_move_to` 的冗余绑定，故对**最终版**重跑）

```
=== 最终 rustc 类型检查 ===
RUSTC_EXIT=0
=== 最终 clippy lint ===
CLIPPY_EXIT=0
=== hit.rs 测试代码 ===
HIT_EXIT=0
```

三条均为 0 error / 0 warning。这一组才是交付版本的验证结论。

### 3.5 `scripts/desktop.ps1 status`

```
> .\scripts\desktop.ps1 status
Web 5175: OK
rustc: rustc 1.99.1 (58cf8f9c3 2026-10-13)
cargo: cargo 1.99.1 (5f94df478 2026-08-27)
desktop: 已初始化
installer: 未打包
pet 浮窗：label=pet / 热键=Alt+Space / capabilities=已声明（注册失败时降级为托盘菜单）
```

### 3.6 `git status` 增量核对（按修订口径）

```
$ comm -13 <(sort .run/pet1-baseline.txt) <(git status --short | sort)
 D frontend/src/views/OrbWindow.vue                       ← PET-2 卡产物（并行）
 M desktop/src-tauri/Cargo.lock                          ← 本卡
 M desktop/src-tauri/Cargo.toml                          ← 本卡
 M desktop/src-tauri/capabilities/default.json           ← 本卡
 M desktop/src-tauri/src/lib.rs                          ← 本卡
 M scripts/desktop.ps1                                   ← 本卡
?? desktop/src-tauri/src/hit.rs                          ← 本卡
?? desktop/src-tauri/src/pet.rs                          ← 本卡
?? doc/电子规划/p4/report/PET-2-报告.md                   ← PET-2 卡产物（并行）
?? doc/电子规划/p4/report/PET-3-报告.md                   ← PET-3 卡产物（并行）
```

**本卡增量 ⊆ `{desktop/src-tauri/**, scripts/desktop.ps1}`** ✅；其余 3 项为并行卡产物，非本卡越界。

**报告落盘后的最终快照**（21:26，并行卡仍在写）：

```
?? doc/电子规划/p4/report/PET-1-报告.md     ← 本卡交付
?? doc/电子规划/p4/report/PET-2-报告.md     ← 并行
?? doc/电子规划/p4/report/PET-3-报告.md     ← 并行
?? doc/电子规划/p4/report/PET-4-报告.md     ← 并行（本轮新增）
 D frontend/src/views/OrbWindow.vue        ← PET-2 删除（并行）
```

白名单外增量共 4 项，**全部是并行卡产物**，本卡零越界。这也再次证明「全局 `git status` 只出现 desktop/**」在五卡并行下不可能成立——建议 PET-5 修订派发说明 J-11 为「按开工前基线的增量核对」。

### 3.7 权限名有效性（静态）

```
$ grep -o "core:event:default\|core:window:allow-start-dragging" desktop/src-tauri/gen/schemas/desktop-schema.json | sort -u
core:event:default
core:window:allow-start-dragging
```

两个权限名均存在于 Tauri 2.12.5 生成的 ACL schema，未上 `core:all`。

### 3.8 真机验收（**全部未跑**）

| 编号 | 验收 | 状态 | 原因 |
|---|---|---|---|
| V-2 | 启动后只有 main 可见、任务栏 1 图标 | ⛔ 未跑 | 二进制链不出来 |
| V-3 | 空白区穿透到记事本 / 角色区可点 + `pet_get_diagnostics` 翻转证明 | ⛔ 未跑 | 同上，且需 GUI 交互 |
| V-4/V-5 | `Alt+Space` 唤起且主窗口焦点不丢 | ⛔ 未跑 | 同上 |
| — | 关闭 pet / 退出后无点击死区 | ⛔ 未跑 | 同上 |
| — | `cargo build` / `cargo clippy` 完整命令 | ⛔ 未跑 | MSVC 链接器缺失（§4） |

代码层面已实现的保证（**未经真机确认，不作为通过项**）：`hide_pet` / `pet_set_visible(false)` / `WindowEvent::Destroyed` 均复原 `set_ignore_cursor_events(true)`；`show_pet` 不调 `set_focus()`；命中线程在窗口不可见时 `continue`。

---

## 4. 未达成项与原因（环境阻塞，非代码问题）

**根因**：本机当前会话缺 MSVC C++ 构建工具链。

| 证据 | 输出 |
|---|---|
| 全盘 MSVC `link.exe` | 只有 `/c/Program Files/Git/usr/bin/link.exe`（GNU coreutils） |
| VS 安装目录 | `C:\Program Files\Microsoft Visual Studio\18` 为空；`C:\Program Files (x86)\Microsoft Visual Studio\2022` 为空；无 `vswhere.exe`、无 `cl.exe` |
| Windows SDK | `C:\Program Files (x86)\Windows Kits\10` 只有 `UnionMetadata`，无 `Lib` / `Include` |
| 环境变量 | `LIB=` 空、`VCToolsInstallDir=` 空 |
| `where.exe link` | `INFO: Could not find files for the given pattern(s).` |

**尝试过的绕过方案（均失败，已如实记录）**：

1. PowerShell 直跑 `cargo build` → `linker 'link.exe' not found`。
2. Rust 自带 `lld-link.exe`（`rustlib/.../gcc-ld/`）→ `rust-lld: error: could not open 'kernel32.lib'`，且 `-flavor link` 被当作未知参数。
3. `rust-lld.exe` + 自建 LIB 目录（把 `windows_x86_64_msvc-0.52.6/lib/windows.0.52.0.lib` 复制成 21 个系统库名）→ 导入库生效，但缺 CRT：
   ```
   rust-lld: error: undefined symbol: _CxxThrowException
   rust-lld: error: undefined symbol: strlen
   rust-lld: error: undefined symbol: _fltused
   rust-lld: error: undefined symbol: NtCreateNamedPipeFile
   ```
   缺的是 MSVC CRT（`msvcrt/vcruntime/ucrt` 的**实现**，不是导入库），Rust sysroot 里只有 `std-*.dll.lib`，补不上。
4. 临时 LIB 目录 `.run/pet1-libs/` **已清理**，未污染仓库。

**旁证**：`target/debug/verbot-desktop.exe`（12.9 MB，10-31 22:08）与全套 rlib 仍在，说明 10-31 曾在带 MSVC 的终端里成功编译过；当前会话的工具链环境已不同。

### 环境恢复后的补跑命令（交给主控 / 用户）

```powershell
# 在 "x64 Native Tools Command Prompt for VS" 或已执行 vcvars64.bat 的终端里：
cd C:\Users\Lenovo\Desktop\Verbot\desktop\src-tauri
cargo build
cargo clippy                      # 现 clippy 组件已装好
cargo test                        # 跑 hit.rs 的 4 条几何单测
cd ..\..\..
.\scripts\desktop.ps1 dev         # 需 Web 5175 已由 stack.ps1 拉起
```

然后按 §3.8 逐条真机验收，并补拍 `pet_get_diagnostics` 的 `ignore_cursor` 翻转输出。

### 另需注意（生成物）

`desktop/src-tauri/gen/schemas/capabilities.json` 与 `target/.../out/app-manifest/` 仍是 **10-31 的旧内容**（`windows:["main","orb"]`）。它们是 `tauri-build` build script 生成物，**本次因链接失败未重跑**。本卡只改了 `capabilities/default.json`；`cargo build` 一旦跑通，build script 会因 `rerun-if-changed=capabilities` 自动再生成。**不要手工编辑生成物。**

---

## 5. 给下游的接口说明（PET-2 / PET-3 照此对齐）

### 5.1 六个命令的最终字段名与类型

> **全部命令都带 `#[tauri::command(rename_all = "snake_case")]`**——Tauri v2 默认把 Rust 参数名转 camelCase（`tauri-macros-2.7.4/src/lib.rs:61`），不加这条 `duration_ms` / `turn_id` 会接不到。前端一律用 **snake_case** key。

| 命令 | 参数（TS 侧 key） | 返回 |
|---|---|---|
| `pet_dispatch` | `state: string`、`text?: string`、`level?: number`、`turn_id?: string` | `null` |
| `pet_report_safe_zones` | `origin: {x:number,y:number}`、`scale: number`、`viewport: {w:number,h:number}`、`forbidden: Rect[]` | `null` |
| `pet_move_to` | `x: number`、`y: number`、`duration_ms: number` | `null` |
| `pet_set_visible` | `visible: boolean` | `null` |
| `pet_report_hit_regions` | `regions: Rect[]` | `null` |
| `pet_get_diagnostics` | 无 | `Diagnostics` |

```
Rect        = { x:number, y:number, w:number, h:number }   // 全部 CSS 逻辑像素
Diagnostics = { visible, ignore_cursor, cursor_local, hit_regions,
                forbidden_count, last_dispatch, last_move }
```

### 5.2 三个事件的 payload（Rust → 浮窗，`emit_to("pet", …)`）

| 事件 | payload |
|---|---|
| `pet://state` | `{ state: string, text: string\|null, level: number\|null, turn_id: string\|null }` |
| `pet://dodge` | `{ from: {x,y}, to: {x,y} }`（**屏幕物理坐标**） |
| `pet://visible` | `{ visible: boolean }` |

`pet://dodge` 在 `pet_move_to` 动画**结束后**发；`duration_ms: 0` 时立即 set_position 再发事件。

### 5.3 regions 的单位与坐标原点（**逐字对齐，别改**）

| 数据 | 原点 | 单位 |
|---|---|---|
| `regions`（`pet_report_hit_regions`） | **浮窗客户区左上角** | CSS 逻辑像素 |
| `forbidden` / `origin` / `viewport`（`pet_report_safe_zones`） | **主窗口客户区左上角** | CSS 逻辑像素 |
| `pet_move_to` 的 `x/y`、`pet://dodge` 的 `from/to` | **屏幕左上角** | **物理像素**（Tauri `Position::Physical`） |

壳内部换算只发生一次，公式照 §5.4：

```
screen_rect = (main.outer_position() | origin) + rect * scale
```

- PET-3 固定上报 `origin: {x:0,y:0}` → 壳以自己读到的 `main.outer_position()` 为准（`hit.rs::forbidden_to_screen`）；若前端给了非零 `origin`，以前端值为准（跨屏兼容）。
- 两个窗口 DPI 可能不同：`regions` 用**浮窗** `scale_factor()` 换算，`forbidden` 用前端上报的**主窗口** `scale`。**不要共用一个 scale。**
- `regions` 为 `[]` ⇒ 全穿透（安全默认）；PET-2 首次挂载先上报 `[]` 是对的。

> ⚠️ **待裁决（已登记 §7）**：设计 §5.2 没有明写 `pet_move_to` 的单位，PET-2 卡写的是「读 `outerPosition()`，换算成逻辑坐标」。本卡实现按**物理像素**（与 `set_position` 一致）。请统一口径：若裁决为逻辑像素，壳侧只需在 `pet_move_to` 里乘一次 `scale`；**在裁决前，PET-2/PET-3 请按物理像素传，不要除 scale**。

> **已裁决（2026-11-04）：方案 A** —— 契约与实现统一为「屏幕物理像素」，前端去掉 ÷ scale，见 `cards/PET-6-MOVEUNIT.md`。

---

## 6. 核对时发现的卡面问题与本次处置

| # | 问题 | 本卡处置 |
|---|---|---|
| 1 | 验收 `git status --short 只出现 desktop/**` 在并行波次必挂（基线 43 项 + PET-2/3 正在改 frontend） | 开工前存 `.run/pet1-baseline.txt`，验收改按**增量**（§3.6）。**建议 PET-5 同步修订派发说明 J-11** |
| 2 | 提示词动作 4「隐藏/销毁前复原」漏了方向；卡片与 §4.1 明确必须复原为 **`true`** | 按卡片实现：`hide_pet` / `pet_set_visible(false)` / `WindowEvent::Destroyed` 全部 `set_ignore_cursor_events(true)` |
| 3 | 动作 8「与 forbidden 求交」没写 §5.4 的坐标换算，安全区会静默失效 | 新增 `hit.rs::forbidden_to_screen` + `pet.rs::is_position_valid`，把主窗口 CSS 坐标转屏幕物理后再求交；详见 §5.3 |
| 4 | 动作 1 把宠物逻辑搬进 `pet.rs`，动作 12 却要读 `lib.rs` 常量 | `desktop.ps1` 改读 `src/pet.rs` 的 `PET_LABEL` / `HOTKEY` 常量 |
| 5 | 提示词两处自身过期：P4 档期仍写 12-22→01-11（实为 10-31 冻结 / 11-08 提前开工）、prototype 写 2248 行（实测 2247） | 报告如实登记，未改提示词（不在本卡可写范围） |

---

## 7. 【3】漂移表（已修 / 故意保留）

| 项 | 状态 | 说明 |
|---|---|---|
| a. README.md:5 仍写 P0 | **故意保留** | 提示词 §3 要求只登记不动手；归 PET-5 |
| b. README §二 17 表 / 13 模块 / 缺 `desktop/` | **故意保留** | 同上 |
| c. ADR §五 13 模块 vs §16.6.1 的 20 个 | **故意保留** | ADR v1.12 明确「历史条目一律不改，以 §16.6 为准」 |
| d. `Tauri桌面壳-说明.md:73` 指向不存在的 `P4-B-报告.md` | **故意保留** | 归 PET-5 |
| e. 文档索引 §四 `P4落地设计.md` 重复两行 | **故意保留** | 归 PET-5；**第 89 行系主控 10-31 加登记时未删旧行造成**，建议 PET-5 删 83 行、保留 89 行 |
| `lib.rs:7` 注释「已移除 orb / Alt+Space」 | **已修** | 注释全文重写为 main + pet 双窗口；这正是本卡要修的东西，不算漂移 |
| `capabilities` 仍声明 `["main","orb"]` | **已修** | 改为 `["main","pet"]` |
| `Cargo.toml` description 仍写 orb | **已修** | 改为 main + pet floating assistant window |

---

## 8. 上报（按【8】停手条件复核）

| 条件 | 本轮结论 |
|---|---|
| 当前 tauri 版本无 `focusable` 且 Win32 兜底也拿不到 HWND | **未触发**。tauri 2.12.5 有 `.focusable(false)` / `set_focusable(false)`；`WebviewWindow::hwnd()` 可用（`webview_window.rs:1966`），Win32 兜底已实现。无需改架构 |
| `Alt+Space` 被系统/输入法占用 | **未知**（未真机运行）。代码按「注册失败不 panic + 托盘降级 + 日志说明被谁占用」实现，**未换默认键**。需在补跑真机时确认 |
| 穿透状态下取不到真实光标坐标 | **未知**（未真机运行）。`GetCursorPos` 在穿透态仍可用是 V-3 的前提，代码已实现；需真机确认 |
| **新增（不在原上报清单）** | **MSVC 链接器/CRT 缺失，cargo build 与全部真机验收无法完成** → 见 §4，等待环境恢复，不自行安装 VS 构建工具、不改构建脚本绕过 |
| **新增（需裁决）** | `pet_move_to` 的 x/y 单位（物理 vs 逻辑像素）→ 见 §5.3，本卡暂按物理像素，等裁决 |

---

## 9. 文件清单

| 文件 | 性质 |
|---|---|
| `desktop/src-tauri/src/hit.rs` | 新增：Rect / 命中 / 禁区换算 / `GetCursorPos` / 4 条单测 |
| `desktop/src-tauri/src/pet.rs` | 新增：pet 窗口 / 三级焦点 / 六命令 / 三事件 / 命中线程 / 安全区 / 热键 |
| `desktop/src-tauri/src/lib.rs` | 重写：只留 run() / 托盘（3 项）/ main 窗口 / 事件分发 |
| `desktop/src-tauri/Cargo.toml` | 加 `windows` 依赖（cfg windows）+ description |
| `desktop/src-tauri/Cargo.lock` | cargo 自动更新 |
| `desktop/src-tauri/capabilities/default.json` | `["main","pet"]` + 两条权限 |
| `scripts/desktop.ps1` | status 加 pet 提示行 |
| `doc/电子规划/p4/report/PET-1-报告.md` | 本文件 |
| `.run/pet1-baseline.txt` | 开工前 git 基线（验收证据，`.run/` 不进版本库） |

**未改动**：`frontend/**`、`backend-java/**`、`ai-python/**`、`contracts/**`、`desktop/README.md`、`doc/文档索引与效力等级.md`、任何 L1/L2 文档。

---

## 10. 问题总索引（给 PET-5 收口用，一处看全）

> 问题原本散在 §1 / §3.6 / §4 / §5.3 / §6 / §7 / §8 七处，本节汇总成一张表，PET-5 不必逐节翻。

| # | 问题 | 状态 | 归属 | 详见 |
|---|---|---|---|---|
| Q-1 | 验收「`git status` 只出现 `desktop/**`」在并行波次必挂 | 本卡已用**增量口径**绕过；**派发说明 J-11 仍待改** | PET-5 | §0 / §3.6 / §6-1 |
| Q-2 | 提示词动作 4「复原」漏方向（应为 `true`） | **已修**（代码 4 处复原全为 `true`） | — | §6-2 |
| Q-3 | 动作 8 缺 §5.4 坐标换算，安全区会静默失效 | **已修**（`forbidden_to_screen` + `is_position_valid`） | — | §5.3 / §6-3 |
| Q-4 | 动作 1 把常量搬进 `pet.rs`，动作 12 却读 `lib.rs` | **已修**（改读 `src/pet.rs`） | — | §6-4 |
| Q-5 | 提示词自身两处过期：P4 档期、prototype 行数 2248→2247 | **已登记**，未改提示词（不在本卡可写范围） | PET-5 | §1 / §6-5 |
| Q-6 | `pet_move_to(x,y)` 单位未在 §5.2 明写（物理 vs 逻辑像素） | **已裁决（方案 A，2026-11-04）**；统一为屏幕物理像素，前端已对齐 | 用户裁决 | §5.3 / §8 |
| Q-7 | MSVC `link.exe` / CRT / SDK 导入库缺失 → `cargo build` 失败 | **阻塞，未解决**；已给补跑命令与四种绕过尝试记录 | 主控 / 用户（环境） | §0 / §3.2 / §4 / §8 |
| Q-8 | V-2 / V-3 / V-4 / V-5 等全部真机验收未跑 | **阻塞**（依赖 Q-7） | 主控 | §3.8 |
| Q-9 | `gen/schemas/capabilities.json` 与 `out/app-manifest` 仍是旧 `["main","orb"]` | **待自动生成**（`cargo build` 跑通即刷新），**不要手改** | 自动生成 | §4 末 |
| Q-10 | README:5 仍写 P0 | 故意保留（只登记不动手） | PET-5 | §7-a |
| Q-11 | README §二 17 表 / 13 模块 / 无 `desktop/` | 故意保留 | PET-5 | §7-b |
| Q-12 | ADR §五 13 模块 vs §16.6.1 的 20 个 | 故意保留（v1.12 规定历史条目不改） | PET-5 | §7-c |
| Q-13 | `Tauri桌面壳-说明.md:73` 指向不存在的 `P4-B-报告.md` | 故意保留 | PET-5 | §7-d |
| Q-14 | 文档索引 §四 `P4落地设计.md` 重复两行（83 / 89） | 故意保留；**第 89 行系主控 10-31 造成**，建议删 83 留 89 | PET-5 | §7-e |
| Q-15 | `Alt+Space` 是否被输入法/系统占用 | **真机待确认**；代码已做不 panic + 托盘降级，未换默认键 | 主控 | §8 |
| Q-16 | 穿透态下 `GetCursorPos` 能否取到真实坐标（V-3 前提） | **真机待确认**；未确认前不得宣称 V-3 通过 | 主控 | §3.8 / §8 |

**按归属汇总**（合计 16 项）：PET-5 收口 **7 项**（Q-1 / Q-5 / Q-10~Q-14）；用户裁决 **1 项**（Q-6）；环境恢复后主控补跑 **4 项**（Q-7 / Q-8 / Q-15 / Q-16）；自动生成 **1 项**（Q-9）；本卡已修 **3 项**（Q-2 / Q-3 / Q-4）。

---

*AG-DESKTOP-SHELL · 2026-11-04 · 代码完成，构建与真机待环境恢复后补跑*

---

## 11. 追加：环境恢复与真机补跑（2026-11-04 晚，PET-6 验收期间）

> 按卡面纪律**只追加、不改原文**：§10 的 Q-7 / Q-8 / Q-16 原始状态行保持原样，本节只登记其后续变化。

### 11.1 Q-7（MSVC `link.exe` / CRT / SDK 缺失）：**已解除**

| 取证项 | 实测值 |
|---|---|
| 产物 | `desktop\src-tauri\target\debug\verbot-desktop.exe` |
| 产物时间 | `2026-11-04 23:14:45`（本次会话内新构建） |
| 产物大小 | 13,474,816 字节，`FileDescription = Verbot Desktop`、`FileVersion 0.1.0` |
| 运行状态 | 该 exe 常驻运行（pid 133164），`main` + `pet` 两个窗口同时存在 |
| VS 安装 | `C:\Program Files (x86)\Microsoft Visual Studio\Installer\vswhere.exe` 存在 |

**口径限定**：这是带 `--remote-debugging-port=9222` 的 **debug 开发态运行**，不等于「安装包 / `--release` 构建已通过」。`cargo build` 未在 exe 占用期间复跑（文件锁会直接失败），故「构建可通过」以**新鲜产物时间戳 + 进程存活**为证，本报告不宣称已复跑构建命令。

### 11.2 Q-8（真机验收未跑）：**部分解除**

结果转记于 `report/PET-6-报告.md` §4：150% 实机下 V-2、V-3（测 A 禁区回退 / 测 B 400ms 平滑）、V-4 已实测通过；**V-1（100% 回归）与 V-5（双屏异缩放）仍未测**；§7.3 锚点吸附因 `frontend/src/stores/pet.ts::move_to` 无调用者而**不存在验收对象**（不是「测了不通过」）。

### 11.3 Q-16（穿透态 `GetCursorPos` 能否取真实坐标）：**仍未确认**

本轮 pet 处于 `ignore_cursor = true`，`pet_get_diagnostics().cursor_local` 可正常读数，但**未做**「点击穿透状态下 `GetCursorPos` 与真实屏幕坐标是否一致」的对照实验；维持原文判据——未确认前不得宣称「穿透态拖拽」已通过。§4 的 V-3 是通过 Win32 `SetWindowPos` 触发 `Moved` 完成的，等价于「松手落点」，**不覆盖**穿透态指针采样。

### 11.4 本轮新发现的两个缺陷（转 PET-6 §6-5 / §6-6）

1. `pet.rs::main_origin` 用 `outer_position()`，而禁区区是客户区 CSS 坐标 ⇒ 禁区整体偏移 `(11,45)` 物理像素，且主窗口 `hide()` 后 `outer_position()` 退化为 `-32000`，禁区换算崩坏。
2. `on_pet_moved` 不回写 `last_move`，`animate_move` 每帧 `Moved` 又会污染 `last_valid_position`。

两项均属 `pet.rs` 运行期缺陷，**不在本卡（AG-DESKTOP-SHELL）与 PET-6（只验收不改码）的可写范围**，需另开修复卡。
