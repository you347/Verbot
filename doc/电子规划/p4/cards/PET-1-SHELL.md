# PET-1 · 壳层：pet 窗口 + 点击穿透 + 不抢焦点（AG-DESKTOP-SHELL）

- 依据：`doc/电子规划/p4/悬浮助手-升级设计.md` §2、§4、§5、§6；ADR D41；`p4/P4落地设计.md` §2.3
- 仓库：`c:\Users\Lenovo\Desktop\Verbot`
- 可写路径：`desktop/src-tauri/**`、`scripts/desktop.ps1`
- 禁止：`frontend/**`、`backend-java/**`、`ai-python/**`、`contracts/**`、`desktop/README.md`（PET-5 的）、
  换 Electron、删除 `tauri-plugin-global-shortcut`（本卡要用它）、复制前端代码
- 交付物：`doc/电子规划/p4/report/PET-1-报告.md`

## 现状（先核实，别按文档写）

| 文件 | 当前事实 |
|---|---|
| `src/lib.rs` | 只建 `main` 一个窗口；第 7 行注释「已移除：orb 语音浮窗…Alt+Space 全局热键」 |
| `src-tauri/Cargo.toml` | 已有 `tauri-plugin-global-shortcut = "2"`、`tauri` 带 `tray-icon` |
| `src-tauri/tauri.conf.json` | `withGlobalTauri:true`、`app.windows: []`（窗口全由 Rust 建）、`devUrl` 5175 |
| `src-tauri/capabilities/default.json` | `windows:["main","orb"]` —— **label 要改成 `pet`** |

## 动作

1. **拆文件**：`lib.rs` 保留 `run()`、托盘、`main` 窗口；宠物相关全部搬进新 `src/pet.rs`；命中几何放 `src/hit.rs`。
2. **建 pet 窗口**（参数逐条照 §2 表）：`decorations(false)`、`transparent(true)`、`shadow(false)`、
   `always_on_top(true)`、`skip_taskbar(true)`、`resizable(false)`、`focused(false)`、
   `inner_size(360,520)`、`min_inner_size(240,320)`、`visible(false)`、URL `{DEV_URL}/pet`。
3. **不抢焦点**：按 §6 表顺序尝试 —— `.focusable(false)` → `set_focusable(false)` → Win32 `WS_EX_NOACTIVATE`。
   现成的 `show_window()` 里有 `set_focus()`，**pet 分支必须走不带 focus 的 `show_pet()`**。
4. **默认穿透**：建窗后立刻 `set_ignore_cursor_events(true)`；窗口隐藏/销毁前复原为 `true`。
5. **命中测试**（§4.1）：`std::thread` + 60ms 轮询；
   `GetCursorPos` 取屏幕物理坐标 → 减 `pet.outer_position()` → 除 `pet.scale_factor()` → 与 `regions` 求交；
   **只在 hit 翻转时**调 `set_ignore_cursor_events`；窗口不可见时 continue，不空转。
   加 `windows` 依赖（`Win32_Foundation`、`Win32_UI_WindowsAndMessaging`），仅此一处使用。
6. **命令**（§5.2，六个，字段名逐字对齐）：`pet_dispatch`、`pet_report_safe_zones`、`pet_move_to`、
   `pet_set_visible`、`pet_report_hit_regions`、`pet_get_diagnostics`。用 `tauri::State` 存
   `Mutex<PetShared>{ regions, forbidden, origin, scale, viewport, last_dispatch, last_move }`。
7. **事件中继**：`pet_dispatch` 收到后 `app.emit_to("pet", "pet://state", payload)`；
   `pet_move_to` 用 16ms tick 线性插值改 `set_position`，结束发 `pet://dodge`；
   `pet_set_visible` 调 `show/hide` 并发 `pet://visible`。
8. **安全区校验**：`pet_report_safe_zones` 只存数据；`pet_move_to` 与拖拽结束（`on_window_event` 的
   `Moved`）都要过一遍「与 forbidden 求交 → 有交集则拒绝并回退到上一个合法点」。
9. **热键**：注册 `Alt+Space`（`GlobalShortcutExt`），toggle pet 可见性；注册失败不得 panic，
   降级为托盘菜单 + 报告中写明被谁占用。
10. **托盘**：现有两项扩成三项「显示主界面 / 显示悬浮助手 / 退出」。
11. **capabilities**：`windows` 改 `["main","pet"]`；补 `core:event:default`、`core:window:allow-start-dragging`。
    前端报 `permission denied` 时按报错补具体 `allow-*`，**不许直接上 `core:all`**。
12. `scripts/desktop.ps1 status` 增加一行：pet 窗口与热键的可用性提示（读 `lib.rs` 常量即可，别起进程）。

## 验收（贴原始输出）

- `cargo build` 通过；`cargo clippy` 无 error（warn 可留）。
- 启动后**只有 `main` 可见**，任务栏 1 个图标（V-2）。
- `Alt+Space` 唤起/收起 pet，**主窗口输入框焦点不丢**（V-4/V-5）。
- 鼠标移到浮窗空白区点击 → 点击落到下方记事本；移到角色区域点击 → 落在浮窗（V-3）。
  用 `pet_get_diagnostics` 打印 `ignore_cursor` 翻转证明。
- 关闭 pet / 退出应用后，原位置点击恢复正常（无死区）。
- `git status --short` 只出现 `desktop/**` 与 `scripts/desktop.ps1`。

## 上报

- 当前 `tauri` 版本不支持 `focusable` 且 Win32 兜底也拿不到 HWND → 停，上报，给出降级方案，不自作主张改架构。
- `Alt+Space` 被系统/输入法占用 → 不换默认键，上报等待裁决。
- `cursor_position` / `GetCursorPos` 在穿透状态下取不到真实坐标 → 停，上报（这会让 V-3 无法成立）。