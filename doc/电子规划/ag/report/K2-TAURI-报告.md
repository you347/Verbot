# K2-TAURI 系统通知与深链报告

- 日期：2026-11-29
- 结论：**最小闭环完成**。Tauri 壳新增系统通知命令、焦点二次校验、权限处理、2 秒防抖和点击深链；浏览器环境 no-op，默认关闭。
- 真源：`doc/电子规划/ag/cards/K2-TAURI.md`、`doc/电子规划/ag/design/R-Batch5-AA-Phase2-规划.md`。

## 1. 交付

### 1.1 Rust

- 新增 `tauri-plugin-notification = "2"` 和 `desktop/src-tauri/src/notify.rs`。
- 注册 `desktop_notify(title, body, task_id?)` 命令。
- 主窗聚焦时不发系统通知，只保留站内消息。
- 权限先查后请求，失败返回可读错误，不崩溃。
- 同一窗口 2 秒防抖，失败也进入防抖窗口，避免失败风暴。
- 点击通知后打开主窗并派发 `desktop://notify-activated`，合法 task_id 深链到 `/tasks/{id}`。
- task_id 只接受正整数，拒绝前导零、负数、路径和脚本。

### 1.2 前端

- 新增 `frontend/src/api/desktop.ts` 和 `frontend/src/composables/useDesktopNotify.ts`。
- 通过 `window.__TAURI__` 探测桌面环境，不新增前端 Tauri 依赖。
- 开关 `desktop.notifications.enabled` 默认 false。
- 只有 high 优先级、开关开启、桌面环境且主窗未聚焦时才调用 Rust。
- `main.ts` 绑定通知点击深链，router 增加 deeplink 入口。
- 通知 Store 只把 high 优先级镜像到系统通知。

## 2. 测试证据

```text
cargo check
Finished `dev` profile [unoptimized + debuginfo] target(s)

cargo test
5 passed; 0 failed

npm run type-check
通过

npm run build
通过（1969 modules，7.44s）

npm run test:run -- tests/k2-tauri-desktop.spec.ts
Test Files  1 passed (1)
Tests       33 passed (33)
```

覆盖：

- 浏览器 no-op、无 event API、开关默认值和持久化。
- 开关关闭不请求权限、优先级过滤、焦点过滤、invoke 入参。
- Rust Err/invoke 异常归一为可读错误。
- `/tasks/{id}`、`?task=`、`verbot://`、完整 URL 和 hash 深链解析。
- 非法 task_id、脚本和超长输入拒绝。
- 点击事件订阅、路由跳转和卸载无孤儿监听。
- router/main/notification store/API 接线静态门禁。

## 3. 修复记录

- `DesktopRouterLike` 改为 `Pick<Router, 'push'>`，解决 Vue Router 函数参数逆变导致的类型错误。
- happy-dom 下 `import.meta.url` 不是 file URL，静态测试改用 `process.cwd()`。
- Node 24 测试环境缺少 `localStorage`，补 Map 型 stub。
- 前导零 task_id 测试与 Rust 安全口径统一为拒绝。

## 4. 未验证与限制

- 未启动真实 Tauri 窗口验证 Windows toast 弹出、权限弹窗和点击深链；当前为 Rust 编译 + 前端模拟测试。
- Windows 通知进入 Action Center 后，点击回调可能不再返回；关键操作仍以应用内 Autonomy Center/通知中心为准。
- 当前没有设置页开关 UI，只能通过 localStorage 或后续用户设置接入。
- DND 和频率由后端 Outbox/策略层负责，Tauri 只做 2 秒防抖，不复制后端策略。
- 默认关闭，不影响浏览器和现有站内通知。
