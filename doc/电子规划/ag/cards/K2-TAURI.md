# K2-TAURI 系统通知与深链（AA-17）

## 目标

应用后台/未聚焦时通过 Tauri 系统通知提醒紧急事件；点击通知打开对应任务（深链）。

## 允许修改

- `desktop/src-tauri/Cargo.toml`、`src/lib.rs`（注册 notification 插件/命令）
- 新增 `desktop/src-tauri/src/notify.rs`（可选）
- `frontend/src/api/desktop.ts`、`frontend/src/composables/useDesktopNotify.ts`（或等价）
- `frontend/src/router/index.ts`（深链解析）
- 测试；报告 `doc/电子规划/ag/report/K2-TAURI-报告.md`

## 禁止修改

- Python/Java/契约/DB；不改主窗口形态；不默认开启通知

## 实现

- 依赖 `tauri-plugin-notification = "2"`，Builder 注册；命令 `desktop_notify(title, body, task_id?)`：
  - 未聚焦/后台才发（前端可见时只站内）；
  - 请求权限；失败返回可读错误，不崩；
  - 点击/默认动作 → 前端深链 `/tasks/{task_id}`（或 `?task=`）；无 task_id 只打开主窗。
- 前端 `desktop` API 检测 Tauri 环境；浏览器环境 no-op。
- 开关 `desktop.notifications.enabled` 默认 false；非紧急遵守后端 DND/频率（不新增通道风暴）。
- 测试：前端 API/开关/深链解析；`cargo check`（若 Rust 可用）；不可用则报告。
- 不 commit/push。

## Gate

`cargo check`（如可用）+ `npm run type-check`/`test:run`；报告真实/模拟边界。