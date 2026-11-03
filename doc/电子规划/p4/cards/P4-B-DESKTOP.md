# P4-B · Tauri 桌面壳 + 加速球浮窗（AG-DESKTOP）

- 依据：`P4落地设计.md` §2.3；D41；`p4/待实现-桌面浮窗语音助手.md` §五（B-1~B-5）
- 仓库：`c:\Users\Lenovo\Desktop\Verbot`
- 可写路径：`desktop/**`（新增工程）、`frontend/src/views/OrbWindow.vue`（新增）、
  `frontend/src/router/index.ts`（**只加 `/orb` 路由**）、`scripts/desktop.ps1`（新增）、
  `doc/电子规划/p4/Tauri桌面壳-说明.md`（新增）
- 禁止：`frontend/src` 其它文件、`backend-java/**`、`ai-python/**`、`contracts/**`、
  `package.json` 既有依赖版本、复制前端代码
- 交付物：`doc/电子规划/p4/report/P4-B-报告.md`

## 动作

1. 先探工具链（Rust / cargo / Tauri CLI / WebView2）。装不上 → **停，上报**，不得换 Electron。
2. `desktop/` 初始化 Tauri v2；壳加载 `http://localhost:5175`，不复制 UI。
3. 主窗口：普通尺寸，用于首次登录；浮窗：无边框 + 透明 + `alwaysOnTop` + 不占任务栏 + 可拖拽。
4. 新增 `/orb` 路由与 `OrbWindow.vue`：透明背景，只渲染 `VoiceOrb.vue`，不复用 AppLayout；
   不修改 `VoiceOrb.vue` 本体。
5. 全局热键默认 `Alt+Space` 唤起/收起（可配置）；托盘菜单：显示主界面 / 显示浮窗 / 退出。
6. 首次登录说明：WebView2 与主窗口同源共享 localStorage；未登录时浮窗引导打开主窗口。
7. `scripts/desktop.ps1` 提供 dev / build / install 命令；打包出安装包。
8. 文档写清：WebView2 依赖、透明置顶闪烁、输入法热键冲突、壳与 Web 的同步关系。

## 验收（B-1~B-5）

- B-1 浮窗浮在任意桌面应用之上；浏览器最小化后仍可见。
- B-2 `Alt+Space` 可唤起/收起。
- B-3 浮窗内按住说话 → ASR → 建任务成功。
- B-4 修改 Web 端后壳内同步生效；`desktop/` 内无前端代码副本。
- B-5 安装包可安装/卸载，不影响 Web 开发流程。

## 上报

- Rust/Tauri 工具链缺失、WebView2 不可用、热键被系统占用 → 停，上报，不自行改架构。
