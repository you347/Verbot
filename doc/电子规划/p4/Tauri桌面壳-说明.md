# Tauri 桌面壳说明（P4 / B 卡 → PET 支线）

- 工程：`desktop/`（Tauri v2 + Rust）
- 依据：ADR **D41**（Tauri 壳只做壳）、`P4落地设计.md` §2.3、`悬浮助手-升级设计.md` §2 / §4 / §6
- 目标：桌面级悬浮助手（`pet` 窗口），脱离浏览器、系统置顶、全局热键唤起、默认点击穿透
- 状态：本节所述 `pet` 窗口由 PET 支线（`PET-1` ~ `PET-4`）落地，取代 B 卡原「加速球」形态

## 1. 结构

```
desktop/
  package.json                 # 只有 @tauri-apps/cli
  dist/index.html              # 占位（壳不使用；窗口加载 5175）
  src-tauri/
    Cargo.toml                 # tauri + tray-icon + global-shortcut + windows
    tauri.conf.json            # windows 由 Rust 创建；frontendDist=dist 仅占位
    capabilities/default.json  # main / pet 两个窗口
    src/lib.rs                 # 应用装配、托盘、Alt+Space、关闭隐藏
    src/pet.rs                 # main / pet 两个窗口的创建与显隐、60ms 命中轮询
    src/hit.rs                 # 命中区 / 安全区几何计算
scripts/desktop.ps1            # status / dev / build / install
```

**壳不复制前端代码**：两个窗口都加载 `http://localhost:5175`。

| 窗口 | URL | 说明 |
| --- | --- | --- |
| `main` | `/login` | 普通尺寸（1280×860），首次登录 + 完整 Web 应用；关闭只隐藏 |
| `pet` | `/pet` | 360×520（最小 240×320），无边框 / 透明 / 置顶 / 不占任务栏 / 不可聚焦 / 默认点击穿透，默认隐藏；拖拽走左上角 24×24 手柄 |

`/pet` 是 PET 支线新增的独立路由（`frontend/src/views/PetWindow.vue`，内部挂 `components/pet/PetStage.vue`
承接既有球体组件能力）。透明背景由 PetWindow 覆盖全局 body 背景实现。
旧页面 `OrbWindow.vue` 与旧 `/orb` 路由已废弃，由 PET-1 / PET-2 一并回收（见 `悬浮助手-升级设计.md` §1.2）。

## 2. 启动方式

```powershell
# 1) 先起 Web/Java/Python
.\scripts\stack.ps1 start -WithAi

# 2) 开发模式（常驻 GUI，Ctrl+C 退出）
.\scripts\desktop.ps1 dev

# 3) 打包 / 安装
.\scripts\desktop.ps1 build
.\scripts\desktop.ps1 install
```

Rust 工具链（MSVC）与 WebView2 是前置；本机通过 rustup（rsproxy 镜像）安装
`stable-x86_64-pc-windows-msvc`，并安装 VS 2022 Build Tools `VCTools` 工作负载。
`desktop/src-tauri/.cargo/config.toml` 使用 rsproxy 稀疏索引，仅用于依赖下载。

## 3. 行为

- **全局热键**：`Alt+Space` 唤起/收起悬浮助手。唤起时只调用 `show()`，绝不调用 `set_focus()`
  （`set_focus()` 只属于 `main`，`pet` 一旦抢焦点就会打断用户正在操作的窗口）。
  选择 `Alt+Space` 是因为 `Ctrl+Shift+Space` 在中文输入法下常被占用。
- **托盘菜单**：显示主界面 / 显示语音浮窗 / 退出；左键托盘图标打开主界面。
- **首次登录**：先看主窗口，登录后 token 存在 `verbot_token`（同源 localStorage）；
  浮窗与主窗口共享 WebView2 用户数据目录，随后热键唤起即可用。
- **未登录时唤出浮窗**：路由守卫会把 `/pet` 重定向到登录页（小窗口内不适宜登录）；
  此时请用托盘“显示主界面”完成登录。
- **拖拽**：只有左上角 24×24 手柄可拖动窗口，不把整窗设为拖拽区
  （整窗拖拽会让“点角色”变成“拖窗口”）。
- **点击穿透**：`ignore_cursor_events` 初始为 `true`；Rust 每 60ms 轮询全局光标位置，
  光标进入命中区才关闭穿透，**命中区外全部透传**（点击直接落到下方窗口）。
  只在命中状态翻转时调用 `set_ignore_cursor_events`，不逐帧调用；窗口不可见时跳过轮询。
- **壳只做壳**：修改 `frontend/` 后刷新浮窗/主窗口即可同步生效，无需重打包（开发模式）。

## 4. 已知限制

| 限制 | 说明 |
| --- | --- |
| 安装包仍依赖本地 Web 服务 | 壳按 D41/B-4 直接加载 `http://localhost:5175`；打包产物不是离线独立应用，运行前需先起 Web |
| WebView2 依赖 | 部分 Win10 机器缺 WebView2 Runtime；安装包不内置，需系统已装（本机已有 156.x） |
| 透明 + 置顶 + 不占任务栏 | Windows 上可能偶发闪烁；若出现，优先检查显卡驱动与 WebView2 版本 |
| 输入法热键 | `Alt+Space` 仍可能与个别输入法/系统菜单冲突；冲突时改 `lib.rs` 中快捷键并重新编译 |
| 点击穿透的轮询开销 | 点击穿透依赖 60ms 光标轮询，低配机可能感知 CPU 占用；窗口不可见时不轮询、状态不变不调 API，可缓解但不能完全消除 |
| 不可聚焦的平台差异 | `focusable:false` 若当前 Tauri 版本不支持，则降级为 Win32 `WS_EX_NOACTIVATE` 扩展样式；仍不成立时如实登记为降级实现 |
| 麦克风 | 浏览器录音与唤醒守护共用系统麦克风，同一时刻建议只开一路 |

## 5. 验收记录

见 `doc/电子规划/p4/report/P4-B-报告.md`（B-1~B-5 的实测结果与未测项）。注：截至 2026-11-04，该文件**未落库**
（`report/` 下只有 P4-A / P4-C / S1 / S3 / S4 / T44 / T44-R1 / PET-1 / PET-2 / PET-3 / PET-4），本节所指实测记录缺失，不得视为已验收。

悬浮助手支线的实际验收记录见 `doc/电子规划/p4/report/PET-1-报告.md` ~ `PET-4-报告.md`；
其中 PET-1 因本机缺 MSVC 链接器，`cargo build` 未通过、真机验收未跑，相关结论以各报告的自述为准。

> **【现状补记 2026-11-16】**（追加，不改写上方 2026-11-04 的历史叙述；来源：PET-17 现采 + Wave 4 派发说明 §1）
>
> - **构建已通过**：PET-1 的 `cargo build` 未通过是 2026-11-04 的历史事实（当时本机缺 MSVC 链接器）；现况 `cargo test --offline --lib` → **4 passed / 0 failed**（`hit.rs` 的 4 条几何单测于 2026-11-16 **首次**跑通，历史上没有任何报告跑过它们）。
> - **`report/P4-B-报告.md` 仍未落库**（现采 `doc/电子规划/p4/report/` 无该文件），上方「未落库」的指称今日仍然成立；B-1~B-5 的正式实测记录依旧缺失。
> - **真机验收为「部分通过」**：V-1（100% DPI）为**用户裁决豁免**而非实测通过；V-5（双屏）**从未实测**；不得把豁免记作通过。
> - **J-1~J-12 联合验收从未作为整体跑过**，待 Wave 4 主控门禁 G-5 执行。
>
> **【防误判注记 2026-11-16】**几乎每份 `report/PET-*.md` 自述「未 commit / 未 push」（现采命中：`PET-12-报告.md`、`PET-12-AS1-补测报告.md`、`PET-13-报告.md` 等），但 PET-1~13 的代码与卡片/报告**已全部落在 `cdabb29 "p4 optimize"`（2026-11-11，含 `desktop/src-tauri/src/pet.rs +778`、`hit.rs +161`、`lib.rs +109`）**。报告是**时点快照**，git 是**真源**；「未 commit」只代表报告撰写那一刻，**再提「宠物代码没提交」都是错的**。