# Tauri 桌面壳说明（P4 / B 卡）

- 工程：`desktop/`（Tauri v2 + Rust）
- 依据：ADR **D41**（Tauri 壳只做壳）、`P4落地设计.md` §2.3
- 目标：桌面级“加速球”浮窗，脱离浏览器、系统置顶、全局热键唤起

## 1. 结构

```
desktop/
  package.json                 # 只有 @tauri-apps/cli
  dist/index.html              # 占位（壳不使用；窗口加载 5175）
  src-tauri/
    Cargo.toml                 # tauri + tray-icon + global-shortcut
    tauri.conf.json            # windows 由 Rust 创建；frontendDist=dist 仅占位
    capabilities/default.json  # main / orb 两个窗口
    src/lib.rs                 # 两个窗口、托盘、Alt+Space、关闭隐藏
scripts/desktop.ps1            # status / dev / build / install
```

**壳不复制前端代码**：两个窗口都加载 `http://localhost:5175`。

| 窗口 | URL | 说明 |
| --- | --- | --- |
| `main` | `/login` | 普通尺寸（1280×860），首次登录 + 完整 Web 应用；关闭只隐藏 |
| `orb` | `/orb` | 380×520，无边框/透明/置顶/不占任务栏，默认隐藏；拖拽空白区可移动 |

`/orb` 是 B 卡新增的独立路由（`frontend/src/views/OrbWindow.vue`，仅渲染既有
`VoiceOrb.vue`，不改其本体）。透明背景由 OrbWindow 覆盖全局 body 背景实现。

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

- **全局热键**：`Alt+Space` 唤起/收起浮窗。选择它是因为 `Ctrl+Shift+Space` 在中文
  输入法下常被占用。
- **托盘菜单**：显示主界面 / 显示语音浮窗 / 退出；左键托盘图标打开主界面。
- **首次登录**：先看主窗口，登录后 token 存在 `verbot_token`（同源 localStorage）；
  浮窗与主窗口共享 WebView2 用户数据目录，随后热键唤起即可用。
- **未登录时唤出浮窗**：路由守卫会把 `/orb` 重定向到登录页（小窗口内不适宜登录）；
  此时请用托盘“显示主界面”完成登录。
- **壳只做壳**：修改 `frontend/` 后刷新浮窗/主窗口即可同步生效，无需重打包（开发模式）。

## 4. 已知限制

| 限制 | 说明 |
| --- | --- |
| 安装包仍依赖本地 Web 服务 | 壳按 D41/B-4 直接加载 `http://localhost:5175`；打包产物不是离线独立应用，运行前需先起 Web |
| WebView2 依赖 | 部分 Win10 机器缺 WebView2 Runtime；安装包不内置，需系统已装（本机已有 156.x） |
| 透明 + 置顶 + 不占任务栏 | Windows 上可能偶发闪烁；若出现，优先检查显卡驱动与 WebView2 版本 |
| 输入法热键 | `Alt+Space` 仍可能与个别输入法/系统菜单冲突；冲突时改 `lib.rs` 中快捷键并重新编译 |
| 浮窗内“打开完整页”链接 | 会在浮窗小窗口内导航（VoiceOrb 本体未改）；后续可改为壳内转发到主窗口 |
| 麦克风 | 浏览器录音与唤醒守护共用系统麦克风，同一时刻建议只开一路 |

## 5. 验收记录

见 `doc/电子规划/p4/report/P4-B-报告.md`（B-1~B-5 的实测结果与未测项）。
