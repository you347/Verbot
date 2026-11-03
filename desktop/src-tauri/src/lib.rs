// Verbot 桌面壳（Tauri v2）—— 只做壳：加载 http://localhost:5175，不复制前端代码。
//
// 依据：ADR D41、doc/电子规划/p4/P4落地设计.md §2.3。
// 单窗口：
//   main：普通尺寸，首次登录 + 完整 Web 应用；关闭只隐藏到托盘。
// 托盘菜单可显示主界面/退出。
// 已移除：orb 语音浮窗（无边框置顶小窗）、Alt+Space 全局热键。

use tauri::{
    menu::{Menu, MenuItem},
    tray::{MouseButton, MouseButtonState, TrayIconBuilder, TrayIconEvent},
    AppHandle, Manager, WebviewUrl, WebviewWindowBuilder, WindowEvent,
};

const DEV_URL: &str = "http://localhost:5175";
const MAIN_LABEL: &str = "main";

fn show_window(app: &AppHandle, label: &str) {
    if let Some(window) = app.get_webview_window(label) {
        let _ = window.show();
        let _ = window.set_focus();
    }
}

#[cfg_attr(mobile, tauri::mobile_entry_point)]
pub fn run() {
    tauri::Builder::default()
        .setup(|app| {
            // 主窗口：首次登录与完整 Web 应用
            let main = WebviewWindowBuilder::new(
                app,
                MAIN_LABEL,
                WebviewUrl::External(format!("{DEV_URL}/login").parse()?),
            )
            .title("Verbot 沃博特")
            .inner_size(1280.0, 860.0)
            .min_inner_size(960.0, 640.0)
            .build()?;

            // 关闭主窗口只隐藏，保留托盘
            let main_for_close = main.clone();
            main.on_window_event(move |event| {
                if let WindowEvent::CloseRequested { api, .. } = event {
                    api.prevent_close();
                    let _ = main_for_close.hide();
                }
            });

            // 托盘菜单
            let show_main = MenuItem::with_id(app, "show_main", "显示主界面", true, None::<&str>)?;
            let quit = MenuItem::with_id(app, "quit", "退出", true, None::<&str>)?;
            let menu = Menu::with_items(app, &[&show_main, &quit])?;

            let mut tray = TrayIconBuilder::new()
                .menu(&menu)
                .tooltip("Verbot 沃博特")
                .on_menu_event(|app, event| match event.id().as_ref() {
                    "show_main" => show_window(app, MAIN_LABEL),
                    "quit" => app.exit(0),
                    _ => {}
                })
                .on_tray_icon_event(|tray, event| {
                    if let TrayIconEvent::Click {
                        button: MouseButton::Left,
                        button_state: MouseButtonState::Up,
                        ..
                    } = event
                    {
                        show_window(tray.app_handle(), MAIN_LABEL);
                    }
                });
            if let Some(icon) = app.default_window_icon() {
                tray = tray.icon(icon.clone());
            }
            tray.build(app)?;

            Ok(())
        })
        .run(tauri::generate_context!())
        .expect("error while running Verbot desktop shell");
}
