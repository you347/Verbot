// Verbot 桌面壳（Tauri v2）—— 只做壳：加载 http://localhost:5175，不复制前端代码。
//
// 依据：ADR D41、doc/电子规划/p4/P4落地设计.md §2.3、doc/电子规划/p4/悬浮助手-升级设计.md。
// 窗口（全部由 Rust 建，tauri.conf.json 的 app.windows 为空）：
//   main：普通尺寸，首次登录 + 完整 Web 应用；关闭只隐藏到托盘。
//   pet ：无边框透明置顶、不抢焦点、默认点击穿透，由 Alt+Space 唤起。
// 托盘菜单：显示主界面 / 显示悬浮助手 / 退出。
//
// 本文件只保留 run()、托盘与 main 窗口；pet 逻辑见 pet.rs，命中几何见 hit.rs（动作 1）。

mod hit;
mod notify;
mod pet;

use std::sync::Mutex;

use tauri::{
    menu::{Menu, MenuItem},
    tray::{MouseButton, MouseButtonState, TrayIconBuilder, TrayIconEvent},
    AppHandle, Manager, PhysicalPosition, Position, WebviewUrl, WebviewWindowBuilder, WindowEvent,
};
use tauri_plugin_global_shortcut::{Code, Modifiers, ShortcutState};

pub const DEV_URL: &str = "http://localhost:5175";
pub const MAIN_LABEL: &str = "main";

/// 只给 main 用：显示并取回键盘焦点。pet 必须走 pet::show_pet()，绝不带 set_focus（§6）。
/// 通知点击（notify.rs）也走这里：最小化状态必须先恢复，否则 show()+set_focus() 仍停在任务栏。
pub(crate) fn show_window(app: &AppHandle, label: &str) {
    if let Some(window) = app.get_webview_window(label) {
        let _ = window.show();
        let _ = window.unminimize();
        let _ = window.set_focus();
    }
}

/// 单实例守卫：绑定本机回环端口；第二个实例只唤醒已有主窗后退出。
/// 否则会出现两个 Verbot 进程，Alt+Space 还可能唤到另一个实例的宠物窗。
const INSTANCE_PORT: u16 = 47831;

fn claim_single_instance() -> Option<std::net::TcpListener> {
    match std::net::TcpListener::bind(("127.0.0.1", INSTANCE_PORT)) {
        Ok(listener) => Some(listener),
        Err(err) => {
            use std::io::Write;
            if let Ok(mut stream) = std::net::TcpStream::connect(("127.0.0.1", INSTANCE_PORT)) {
                let _ = stream.write_all(b"show_main\n");
                let _ = stream.flush();
            }
            eprintln!("[single-instance] 已有 Verbot 实例在运行（{err}），本进程退出");
            std::process::exit(0);
        }
    }
}

fn spawn_instance_server(app: AppHandle, listener: std::net::TcpListener) {
    std::thread::spawn(move || {
        use std::io::BufRead;
        for stream in listener.incoming().flatten() {
            let mut line = String::new();
            let mut reader = std::io::BufReader::new(stream);
            let _ = reader.read_line(&mut line);
            if line.trim() == "show_main" {
                show_window(&app, MAIN_LABEL);
            }
        }
    });
}

/// 在系统资源管理器打开一个绝对目录（右栏「打开工作区」）。
///
/// 只接受绝对路径且必须真实存在，避免把任意字符串交给 shell。
#[tauri::command]
fn open_in_explorer(path: String) -> Result<(), String> {
    let trimmed = path.trim();
    if trimmed.is_empty() {
        return Err("路径为空".into());
    }
    // 后端返回的是正斜杠路径（C:/Users/...）；explorer.exe 对正斜杠参数会
    // 忽略路径并退回到「文档」。Windows 下统一转成反斜杠再交给资源管理器。
    #[cfg(target_os = "windows")]
    let launch_path = trimmed.replace('/', "\\");
    #[cfg(not(target_os = "windows"))]
    let launch_path = trimmed.to_string();

    let target = std::path::Path::new(&launch_path);
    if !target.is_absolute() {
        return Err("路径必须是绝对路径".into());
    }
    if !target.exists() {
        return Err("目录不存在".into());
    }

    #[cfg(target_os = "windows")]
    let result = std::process::Command::new("explorer").arg(&launch_path).spawn();
    #[cfg(target_os = "macos")]
    let result = std::process::Command::new("open").arg(&launch_path).spawn();
    #[cfg(all(unix, not(target_os = "macos")))]
    let result = std::process::Command::new("xdg-open").arg(&launch_path).spawn();

    match result {
        Ok(_) => Ok(()),
        Err(err) => Err(format!("打开资源管理器失败：{err}")),
    }
}

/// 在独立窗口打开右栏里的文件/网页预览（可缩放、可全屏，不挤主界面）。
#[tauri::command]
async fn open_preview_window(
    app: AppHandle,
    url: String,
    title: Option<String>,
) -> Result<(), String> {
    let trimmed = url.trim();
    // 只允许 http/https：文件预览走本机 SPA 的 /preview；网页标签允许用户输入的外部站点。
    let allowed = trimmed.starts_with("http://") || trimmed.starts_with("https://");
    if !allowed {
        return Err("仅支持打开 http/https 预览地址".into());
    }
    let label = format!(
        "preview-{}",
        std::time::SystemTime::now()
            .duration_since(std::time::UNIX_EPOCH)
            .map(|d| d.as_millis())
            .unwrap_or(0)
    );
    let parsed = trimmed
        .parse()
        .map_err(|_| "预览地址格式非法".to_string())?;
    WebviewWindowBuilder::new(&app, label, WebviewUrl::External(parsed))
        .title(title.unwrap_or_else(|| "Verbot 预览".into()))
        .inner_size(1080.0, 760.0)
        .min_inner_size(480.0, 360.0)
        .resizable(true)
        .build()
        .map_err(|e| format!("创建预览窗口失败：{e}"))?;
    Ok(())
}

#[cfg_attr(mobile, tauri::mobile_entry_point)]
pub fn run() {
    let instance_listener = claim_single_instance();
    tauri::Builder::default()
        .plugin(
            tauri_plugin_global_shortcut::Builder::new()
                .with_handler(|app, shortcut, event| {
                    if event.state == ShortcutState::Pressed
                        && shortcut.matches(Modifiers::ALT, Code::Space)
                    {
                        pet::toggle_pet(app);
                    }
                })
                .build(),
        )
        .plugin(tauri_plugin_notification::init())
        // 工作区选择卡：原生文件夹选择器（只做目录选择；权限见 capabilities/default.json）
        .plugin(tauri_plugin_dialog::init())
        .manage(Mutex::new(pet::PetShared::default()))
        .manage(Mutex::new(notify::NotifyShared::default()))
        .invoke_handler(tauri::generate_handler![
            pet::pet_dispatch,
            pet::pet_report_safe_zones,
            pet::pet_move_to,
            pet::pet_set_visible,
            pet::pet_report_hit_regions,
            pet::pet_get_diagnostics,
            pet::pet_set_size_ratio,
            notify::desktop_notify,
            open_in_explorer,
            open_preview_window,
        ])
        .setup(move |app| {
            if let Some(listener) = instance_listener {
                spawn_instance_server(app.handle().clone(), listener);
            }
            // ── 主窗口：首次登录与完整 Web 应用 ──────────────────────────────
            let main = WebviewWindowBuilder::new(
                app,
                MAIN_LABEL,
                WebviewUrl::External(format!("{DEV_URL}/login").parse()?),
            )
            .title("Verbot 沃博特")
            .inner_size(1280.0, 860.0)
            .min_inner_size(960.0, 640.0)
            .build()?;

            // ── pet 窗口（§2 参数逐条落在 pet::build_pet_window）─────────────
            let pet_win = pet::build_pet_window(app.handle(), DEV_URL)?;
            if let (Ok(origin), Ok(size), Ok(scale)) = (
                main.outer_position(),
                main.inner_size(),
                main.scale_factor(),
            ) {
                // 默认位置：主窗口右下角、留 EDGE_GAP；取「内侧」以保证一定在屏幕工作区内。
                // PET_WIDTH/HEIGHT 是逻辑尺寸，落位坐标是物理像素：必须按主窗口所在显示器的
                // scale 换算（跨屏异缩放下不能直接相减，否则会压进主窗口）。
                let s = scale.max(0.01);
                let pos = PhysicalPosition {
                    x: origin.x + size.width as i32
                        - (pet::PET_WIDTH * s).round() as i32
                        - pet::EDGE_GAP,
                    y: origin.y + size.height as i32
                        - (pet::PET_HEIGHT * s).round() as i32
                        - pet::EDGE_GAP,
                };
                let _ = pet_win.set_position(Position::Physical(pos));
                if let Ok(mut g) = app.state::<Mutex<pet::PetShared>>().lock() {
                    g.last_valid_position = Some(pos);
                }
            }

            // ── 托盘：三项（动作 10）────────────────────────────────────────
            let show_main = MenuItem::with_id(app, "show_main", "显示主界面", true, None::<&str>)?;
            let show_pet = MenuItem::with_id(app, "show_pet", "显示悬浮助手", true, None::<&str>)?;
            let quit = MenuItem::with_id(app, "quit", "退出", true, None::<&str>)?;
            let menu = Menu::with_items(app, &[&show_main, &show_pet, &quit])?;

            let mut tray = TrayIconBuilder::new()
                .menu(&menu)
                .tooltip("Verbot 沃博特")
                .on_menu_event(|app, event| match event.id().as_ref() {
                    "show_main" => show_window(app, MAIN_LABEL),
                    "show_pet" => pet::show_pet(app),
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

            // ── 热键（动作 9）：注册失败不得 panic，降级为托盘菜单 ──────────
            if let Err(e) = pet::register_hotkey(app.handle()) {
                eprintln!(
                    "[pet] Alt+Space 注册失败（可能被输入法或系统占用）：{e}；已降级为托盘菜单「显示悬浮助手」"
                );
            } else {
                println!("[pet] {} 已注册", pet::HOTKEY);
            }

            // ── 命中轮询（动作 5）─────────────────────────────────────────
            pet::start_hit_test(app.handle().clone());

            // ── 通知点击（K2-TAURI / AA-17）：必须早于第一条通知注册，否则点击不被报告 ──
            if let Err(e) = notify::register_activation(app.handle()) {
                eprintln!("[notify] {e}；系统通知仅提示，点击不会深链");
            }

            Ok(())
        })
        .on_window_event(|window, event| match event {
            WindowEvent::CloseRequested { api, .. } if window.label() == MAIN_LABEL => {
                api.prevent_close();
                let _ = window.hide();
            }
            // 拖拽结束：过一遍安全区，压到禁区就回退到上一个合法点（动作 8）
            WindowEvent::Moved(pos) if window.label() == pet::PET_LABEL => {
                pet::on_pet_moved(window.app_handle(), *pos);
            }
            // 销毁/退出前复原为穿透态，绝不留下点击死区（§4.1）
            WindowEvent::Destroyed if window.label() == pet::PET_LABEL => {
                let _ = window.set_ignore_cursor_events(true);
            }
            _ => {}
        })
        .run(tauri::generate_context!())
        .expect("error while running Verbot desktop shell");
}
