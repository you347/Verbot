# Verbot Desktop（Tauri v2 壳）

壳只做壳：加载 `http://localhost:5175`，不复制前端代码。详细说明见
`doc/电子规划/p4/Tauri桌面壳-说明.md`。

- 主窗口：`/login`（登录后即完整 Web 应用），关闭只隐藏
- 悬浮助手：`/pet`（360×520，透明/无边框/置顶/不占任务栏/不可聚焦/默认点击穿透），默认隐藏
- 热键：`Alt+Space` 唤起/收起悬浮助手（只 `show()`，不抢焦点）
- 托盘：显示主界面 / 显示语音浮窗 / 退出

> 现状（2026-11-08）：壳的 `capabilities/default.json` 已声明 `main` + `pet` 两个窗口，
> 悬浮助手由 `PET-1` ~ `PET-4` 落地，设计见 `doc/电子规划/p4/悬浮助手-升级设计.md`。
> **构建已通过**（`cargo build` 成功，本机 MSVC 已可用），真机验收**部分通过**：
> `Alt+Space` 唤醒、安全区上报、`pet_move_to` 拒绝/回退已实测；
> `PET-11` 的 100% DPI 与双屏项仍未实测（见 `doc/电子规划/p4/report/PET-9-报告.md`、
> `PET-8-报告.md`、`PET-11-报告.md`）。其中 **100% DPI（V-1）已于 2026-11-08 22:13 由用户裁决「不做」**，
> 判环境不可达／豁免，不再补测；**豁免不等于通过**，双屏（V-5）维持未实测。
> 不要按本文把未实测项当作已验收能力。

## 开发

```powershell
# 先起 Web/Java/Python
..\scripts\stack.ps1 start -WithAi

# 启动壳（常驻 GUI）
..\scripts\desktop.ps1 dev
```

## 打包 / 安装

```powershell
..\scripts\desktop.ps1 build
..\scripts\desktop.ps1 install
```

产物：`src-tauri/target/release/bundle/nsis/*.exe`。

## 前置

- Rust `stable-x86_64-pc-windows-msvc`（rustup）
- VS 2022 Build Tools `VCTools` 工作负载
- WebView2 Runtime（本机已装 156.x）

`src-tauri/.cargo/config.toml` 使用 rsproxy 稀疏索引，仅用于依赖下载。
