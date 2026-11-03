# Verbot Desktop（Tauri v2 壳）

壳只做壳：加载 `http://localhost:5175`，不复制前端代码。详细说明见
`doc/电子规划/p4/Tauri桌面壳-说明.md`。

- 主窗口：`/login`（登录后即完整 Web 应用），关闭只隐藏
- 浮窗：`/orb`（透明/无边框/置顶/不占任务栏），默认隐藏
- 热键：`Alt+Space` 唤起/收起浮窗
- 托盘：显示主界面 / 显示语音浮窗 / 退出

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
