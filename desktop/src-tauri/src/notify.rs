// notify.rs —— 系统通知 + 点击深链（K2-TAURI / AA-17）。
//
// 依据：doc/电子规划/ag/cards/K2-TAURI.md、doc/电子规划/ag/design/R-Batch5-AA-Phase2-规划.md
//   §2 裁定 6（仅应用未聚焦时用系统通知）、§3 配置（desktop.notifications.enabled 默认 false）。
// 边界：
//   - 开关由前端持有（localStorage），本文件不读也不写配置；
//   - 本文件只负责「已获调用 → 二次校验焦点 → 权限 → 发送 → 点击回到主窗并派发事件」，
//     不做站内消息、不重试、不补发；DND/频率由后端事件侧决定，这里只做 2s 防抖。
//
// 前端契约（frontend/src/api/desktop.ts 逐字对应）：
//   invoke('desktop_notify', { title, body, task_id? }) -> { delivered, reason, error? }
//   点击事件 'desktop://notify-activated' -> { task_id, deep_link }（无 task_id 时均为 null，
//   前端不跳转，只保留 Rust 已打开的主窗）。

use std::sync::Mutex;
use std::time::{Duration, Instant};

use serde::Serialize;
use tauri::{AppHandle, Emitter, EventTarget, Manager, State};
use tauri_plugin_notification::{NotificationExt, PermissionState};

use crate::{show_window, MAIN_LABEL};

/// 点击系统通知后派发给 main webview 的事件名（与前端 DESKTOP_NOTIFY_ACTIVATED_EVENT 一致）
pub const ACTIVATED_EVENT: &str = "desktop://notify-activated";

/// 同一窗口内两次系统通知的最小间隔：避免突发事件把系统托盘刷屏（卡 §1「不新增通道风暴」）
const DEBOUNCE: Duration = Duration::from_secs(2);

/// 通知附加数据里携带 task_id 的键名（点击时从 ActionPerformed 取回）
const TASK_ID_KEY: &str = "task_id";

/// 壳内共享状态：只记录最近一次成功进入发送流程的时间点。
#[derive(Default)]
pub struct NotifyShared {
    last_sent: Option<Instant>,
}

/// 命令返回值。`reason` 与前端 DesktopNotifyOutcome 的取值保持一致：
///   sent / focused / throttled；错误走 Err(String)，由前端归一化为 reason='error'。
#[derive(Debug, Clone, Serialize)]
pub struct NotifyOutcome {
    pub delivered: bool,
    pub reason: &'static str,
}

fn outcome(delivered: bool, reason: &'static str) -> NotifyOutcome {
    NotifyOutcome { delivered, reason }
}

/// 主窗口是否正在前台。隐藏到托盘 / 最小化 / 被其他窗口遮挡都算「未聚焦」，可以发通知。
fn main_focused(app: &AppHandle) -> bool {
    app.get_webview_window(MAIN_LABEL)
        .map(|w| w.is_focused().unwrap_or(false))
        .unwrap_or(false)
}

/// task_id 归一化：只接受正整数（与 DB tasks.id、前端 TASK_ID_RE 同口径）。
fn normalize_task_id(raw: &str) -> Option<String> {
    let text = raw.trim();
    if text.is_empty() || text.len() > 19 {
        return None;
    }
    if text.starts_with('0') || !text.bytes().all(|b| b.is_ascii_digit()) {
        return None;
    }
    Some(text.to_string())
}

/// 通知已经弹出后，前端把 main 窗口带到前台并发深链事件。
/// 顺序固定：先显示/取焦主窗，再 emit，前端 router.push 时页面已可见。
fn activate_main(app: &AppHandle, task_id: Option<String>) {
    show_window(app, MAIN_LABEL);
    let deep_link = task_id
        .as_ref()
        .map(|id| format!("/tasks/{id}"))
        .unwrap_or_default();
    let payload = serde_json::json!({
        "task_id": task_id,
        "deep_link": if deep_link.is_empty() { serde_json::Value::Null } else { serde_json::Value::String(deep_link) },
    });
    if let Err(e) = app.emit_to(
        EventTarget::webview_window(MAIN_LABEL),
        ACTIVATED_EVENT,
        payload,
    ) {
        eprintln!("[notify] 点击事件派发失败（主窗可能尚未加载）：{e}");
    }
}

/// 注册全局点击处理器（只注册一次；注册后插件才会把 toast 的 tap 回报上来）。
/// 必须在任何通知弹出之前调用，否则先弹出的通知点击不会被报告（插件限制）。
pub fn register_activation(app: &AppHandle) -> Result<(), String> {
    let handle = app.clone();
    app.notification()
        .on_action(move |performed| {
            // 只处理「点击通知本体」；显式按钮（当前未配置）与关闭动作不深链。
            if performed.action_id() != "tap" {
                return;
            }
            let task_id = performed
                .notification()
                .and_then(|n| n.extra().get(TASK_ID_KEY))
                .and_then(|value| match value {
                    serde_json::Value::String(text) => normalize_task_id(text),
                    other => normalize_task_id(&other.to_string()),
                });
            activate_main(&handle, task_id);
        })
        .map_err(|e| format!("系统通知点击处理器注册失败：{e}"))
}

/// 托盘气泡提示：壳内部调用，**不经过** `desktop_notify` 的「主窗聚焦就不发」与 2s 防抖。
/// Tauri v2 没有原生 balloon API，Windows 上系统通知就是右下角气泡，Linux/macOS 为通知中心。
/// 权限未授予 / 发送失败只记日志：提示是锦上添花，绝不能影响启动。
pub fn tray_balloon(app: &AppHandle, title: &str, body: &str) {
    match app.notification().permission_state() {
        Ok(PermissionState::Granted) => {}
        Ok(_) => {
            eprintln!("[notify] 托盘气泡跳过：系统通知权限未授予");
            return;
        }
        Err(e) => {
            eprintln!("[notify] 托盘气泡跳过：读取通知权限失败（{e}）");
            return;
        }
    }
    if let Err(e) = app.notification().builder().title(title).body(body).show() {
        eprintln!("[notify] 托盘气泡发送失败：{e}");
        return;
    }
    println!("[notify] 托盘气泡已发送");
}

/// `desktop_notify(title, body, task_id?)` —— 只有「主窗未聚焦」才真的弹系统通知。
/// 权限：桌面端插件恒为 Granted，仍按「先查后请求再复查」写，移动端/未来策略可直接复用。
#[tauri::command(rename_all = "snake_case")]
pub fn desktop_notify(
    app: AppHandle,
    shared: State<'_, Mutex<NotifyShared>>,
    title: String,
    body: String,
    task_id: Option<String>,
) -> Result<NotifyOutcome, String> {
    let title = title.trim();
    if title.is_empty() {
        return Err("通知标题不能为空".into());
    }
    let body = body.trim();

    // 防御性二次校验：前端已按可见性/焦点挡过一次，这里以壳的真实窗口状态为准。
    if main_focused(&app) {
        return Ok(outcome(false, "focused"));
    }

    // 2s 防抖：记录的是「进入发送流程」的时间点，失败也不立刻重试，避免失败风暴。
    {
        let mut g = shared.lock().map_err(|e| format!("通知状态不可用：{e}"))?;
        if let Some(last) = g.last_sent {
            if last.elapsed() < DEBOUNCE {
                return Ok(outcome(false, "throttled"));
            }
        }
        g.last_sent = Some(Instant::now());
    }

    let permission = app
        .notification()
        .permission_state()
        .map_err(|e| format!("读取系统通知权限失败：{e}"))?;
    if permission != PermissionState::Granted {
        let requested = app
            .notification()
            .request_permission()
            .map_err(|e| format!("请求系统通知权限失败：{e}"))?;
        if requested != PermissionState::Granted {
            return Err(
                "系统通知权限未授予：请在系统设置 → 通知中允许 Verbot Desktop 后重试".into(),
            );
        }
    }

    let mut builder = app.notification().builder().title(title).body(body);
    if let Some(id) = task_id.as_deref().and_then(normalize_task_id) {
        // 附加数据随 NotificationData 一起进入 ActionPerformed，点击时取回 task_id。
        builder = builder.extra(TASK_ID_KEY, id);
    }
    builder
        .show()
        .map_err(|e| format!("系统通知发送失败：{e}"))?;

    Ok(outcome(true, "sent"))
}

#[cfg(test)]
mod tests {
    use super::normalize_task_id;

    #[test]
    fn task_id_accepts_positive_integers_only() {
        assert_eq!(normalize_task_id("12").as_deref(), Some("12"));
        assert_eq!(normalize_task_id("  7 ").as_deref(), Some("7"));
        for bad in ["", "0", "007", "-1", "new", "1.2", "12a", "１２"] {
            assert_eq!(normalize_task_id(bad), None, "{bad} 不应被接受");
        }
        assert_eq!(normalize_task_id(&"9".repeat(20)), None);
    }
}
