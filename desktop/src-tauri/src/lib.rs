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

use std::sync::{Mutex, OnceLock};

use tauri::{
    menu::{Menu, MenuItem},
    tray::{MouseButton, MouseButtonState, TrayIconBuilder, TrayIconEvent},
    AppHandle, Manager, PhysicalPosition, Position, WebviewUrl, WebviewWindowBuilder, WindowEvent,
};
use tauri_plugin_global_shortcut::{Code, Modifiers, ShortcutState};

/// 默认页面端口；启动器可通过 VERBOT_WEB_PORT 指定（默认端口被占用时自动换端口）。
const DEFAULT_WEB_PORT: u16 = 5175;

/// 内嵌静态服务实际监听的端口（绑定成功后写入）。
static WEB_PORT: OnceLock<u16> = OnceLock::new();

fn desired_web_port() -> u16 {
    std::env::var("VERBOT_WEB_PORT")
        .ok()
        .and_then(|value| value.parse::<u16>().ok())
        .unwrap_or(DEFAULT_WEB_PORT)
}

/// 桌面壳页面基址（main / pet 两个窗口共用）。
pub fn web_base_url() -> String {
    let port = WEB_PORT.get().copied().unwrap_or_else(desired_web_port);
    format!("http://localhost:{port}")
}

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
/// 实例端口的身份握手行：只有 Verbot 本体监听端才会先发它。
/// 端口可能被任意本机程序占用（例如别的开发工具也监听了 47831），
/// 仅凭「连接成功」判定「已有实例」会让应用被静默吞掉、双击无反应。
const INSTANCE_GREETING: &str = "verbot-instance";

/// 探测 47831 上的监听端是否为 Verbot 本体；是则顺手唤起主窗。
fn probe_existing_instance() -> bool {
    use std::io::{BufRead, BufReader, Write};

    let timeout = std::time::Duration::from_millis(500);
    let mut stream = match std::net::TcpStream::connect(("127.0.0.1", INSTANCE_PORT)) {
        Ok(stream) => stream,
        Err(_) => return false,
    };
    let _ = stream.set_read_timeout(Some(timeout));
    let _ = stream.set_write_timeout(Some(timeout));
    let mut greeting = String::new();
    if BufReader::new(&stream).read_line(&mut greeting).is_err()
        || greeting.trim() != INSTANCE_GREETING
    {
        return false;
    }
    let _ = stream.write_all(b"show_main\n");
    let _ = stream.flush();
    true
}

fn claim_single_instance() -> Option<std::net::TcpListener> {
    match std::net::TcpListener::bind(("127.0.0.1", INSTANCE_PORT)) {
        Ok(listener) => Some(listener),
        Err(err) => {
            if probe_existing_instance() {
                eprintln!("[single-instance] 已有 Verbot 实例在运行（{err}），本进程退出");
                std::process::exit(0);
            }
            // 端口被第三方程序占用：放弃单实例保护继续启动，绝不静默退出。
            eprintln!(
                "[single-instance] 端口 {INSTANCE_PORT} 被其它程序占用（{err}），跳过单实例保护"
            );
            None
        }
    }
}

fn spawn_instance_server(app: AppHandle, listener: std::net::TcpListener) {
    std::thread::spawn(move || {
        use std::io::{BufRead, Write};
        for stream in listener.incoming().flatten() {
            // 先亮明身份，让探测方能区分「Verbot 实例」与「占用同一端口的其它程序」。
            let _ = (&stream).write_all(format!("{INSTANCE_GREETING}\n").as_bytes());
            let _ = (&stream).flush();
            let mut line = String::new();
            if std::io::BufReader::new(&stream).read_line(&mut line).is_err() {
                continue;
            }
            if line.trim() == "show_main" {
                show_window(&app, MAIN_LABEL);
            }
        }
    });
}

/// 安装包内嵌前端：编译期把 `frontend/dist` 打进 exe，运行时在 5175 提供静态服务。
///
/// 设计取舍（安全修复 #3）：
/// - 桌面壳与 pet 窗口继续加载 `http://localhost:5175/...`，不改变既有 URL/路由/权限；
/// - **仅 debug 构建**允许 5175 被占用时复用已有服务（开发机 Vite 热更新）；
/// - **release 构建**固定监听 5175 且绝不回退复用其它本机进程的页面：端口被占用直接
///   返回错误并拒绝启动窗口，避免 WebView 加载攻击者页面后继承 Tauri IPC 能力。
fn start_embedded_web() -> Result<(), String> {
    use include_dir::{include_dir, Dir};

    static FRONTEND: Dir<'static> = include_dir!("$CARGO_MANIFEST_DIR/../../frontend/dist");

    // 发布版忽略 VERBOT_WEB_PORT：capabilities/default.json 只信任 5175，且必须由本进程独占
    let desired = if cfg!(debug_assertions) {
        desired_web_port()
    } else {
        DEFAULT_WEB_PORT
    };
    let server = match tiny_http::Server::http(format!("127.0.0.1:{desired}")) {
        Ok(server) => {
            let _ = WEB_PORT.set(desired);
            server
        }
        Err(err) => {
            eprintln!("[embedded-web] {desired} 已被占用：{err}");
            if cfg!(debug_assertions) {
                if desired != DEFAULT_WEB_PORT {
                    match tiny_http::Server::http(format!("127.0.0.1:{DEFAULT_WEB_PORT}")) {
                        Ok(server) => {
                            let _ = WEB_PORT.set(DEFAULT_WEB_PORT);
                            server
                        }
                        Err(inner) => {
                            eprintln!("[embedded-web] {DEFAULT_WEB_PORT} 也被占用（debug 复用现有前端服务）：{inner}");
                            let _ = WEB_PORT.set(DEFAULT_WEB_PORT);
                            return Ok(());
                        }
                    }
                } else {
                    // 开发机 Vite 已占用 5175：直接复用，不影响热更新。
                    return Ok(());
                }
            } else {
                return Err(format!(
                    "前端端口 {DEFAULT_WEB_PORT} 被其它本机进程占用，拒绝加载外部页面"
                ));
            }
        }
    };
    std::thread::spawn(move || {
        for request in server.incoming_requests() {
            let url = request.url().to_string();
            let path = url.split('?').next().unwrap_or("/").trim_start_matches('/');
            let requested = if path.is_empty() { "index.html" } else { path };
            // 运行时端口配置：安装版由启动器经环境变量指定 Java/Python 端口，
            // 前端启动时读取 window.__VERBOT_CONFIG__，避免把端口写死在构建产物里。
            if requested == "runtime-config.js" {
                let api_port = std::env::var("VERBOT_API_PORT").unwrap_or_else(|_| "8082".to_string());
                let py_port = std::env::var("VERBOT_PY_PORT").unwrap_or_else(|_| "8000".to_string());
                let body = format!(
                    "window.__VERBOT_CONFIG__={{apiBase:\"http://localhost:{api_port}\",pyBase:\"http://localhost:{py_port}\",wsUrl:\"ws://localhost:{py_port}/ws/agent_status\"}};"
                );
                let mut response = tiny_http::Response::from_string(body);
                for (name, value) in [
                    ("Content-Type", "text/javascript; charset=utf-8"),
                    ("Cache-Control", "no-cache, must-revalidate"),
                ] {
                    if let Ok(header) = tiny_http::Header::from_bytes(name.as_bytes(), value.as_bytes()) {
                        response.add_header(header);
                    }
                }
                apply_security_headers(&mut response);
                let _ = request.respond(response);
                continue;
            }
            // SPA history 路由回退：/login、/chat/...、/pet 等回 index.html；
            // 带扩展名的静态资源缺失时返回 404，避免把 HTML 当 JS/CSS 返回。
            let is_static = requested.starts_with("assets/")
                || requested
                    .rsplit('/')
                    .next()
                    .map(|name| name.contains('.'))
                    .unwrap_or(false);
            let file = FRONTEND.get_file(requested).or_else(|| {
                if is_static {
                    None
                } else {
                    FRONTEND.get_file("index.html")
                }
            });
            let response = match file {
                Some(file) => {
                    let mime = content_type(file.path().to_string_lossy().as_ref());
                    let cache = if requested.starts_with("assets/") {
                        "public, max-age=31536000, immutable"
                    } else {
                        "no-cache, must-revalidate"
                    };
                    let mut response = tiny_http::Response::from_data(file.contents().to_vec());
                    response.add_header(
                        tiny_http::Header::from_bytes(&b"Content-Type"[..], mime.as_bytes())
                            .expect("valid Content-Type header"),
                    );
                    response.add_header(
                        tiny_http::Header::from_bytes(&b"Cache-Control"[..], cache.as_bytes())
                            .expect("valid Cache-Control header"),
                    );
                    apply_security_headers(&mut response);
                    response
                }
                None => {
                    let mut response = tiny_http::Response::from_string("Not Found").with_status_code(404);
                    apply_security_headers(&mut response);
                    response
                }
            };
            let _ = request.respond(response);
        }
    });
    Ok(())
}

fn content_type(path: &str) -> &'static str {
    match path.rsplit('.').next() {
        Some("html") => "text/html; charset=utf-8",
        Some("js") | Some("mjs") => "text/javascript; charset=utf-8",
        Some("css") => "text/css; charset=utf-8",
        Some("json") | Some("map") => "application/json; charset=utf-8",
        Some("svg") => "image/svg+xml",
        Some("png") => "image/png",
        Some("jpg") | Some("jpeg") => "image/jpeg",
        Some("webp") => "image/webp",
        Some("ico") => "image/x-icon",
        Some("woff2") => "font/woff2",
        Some("woff") => "font/woff",
        Some("ttf") => "font/ttf",
        Some("wasm") => "application/wasm",
        Some("txt") => "text/plain; charset=utf-8",
        _ => "application/octet-stream",
    }
}

/// 内嵌静态服务的 CSP（与 frontend/Dockerfile 的 nginx 策略保持同一口径）。
///
/// 说明：
/// - `script-src 'self' 'wasm-unsafe-eval'`：禁止内联脚本与 JS `eval`（阻断「XSS → Tauri IPC」），
///   但必须放行 WebAssembly 编译：Live2D Cubism Core 是 WASM，缺失该指令时桌宠/语音页会静默
///   降级成静态 portrait.png（2026-12-22 实机问题）。`'wasm-unsafe-eval'` 仅允许 WASM，不放行 JS eval。
///   因此 index.html 的主题引导脚本已外置为 `/theme-boot.js`。
/// - `connect-src` 必须包含 `ipc:` 与 `http://ipc.localhost`，否则 Tauri v2 的 IPC 会被拦。
/// - `style-src` 放行 `'unsafe-inline'`：Vue / Element Plus 会注入行内样式。
/// - `media-src` 放行 `data: blob:`：TTS 音频以 base64 data URL 播放。
const EMBEDDED_WEB_CSP: &str = "default-src 'self'; \
script-src 'self' 'wasm-unsafe-eval'; \
style-src 'self' 'unsafe-inline'; \
img-src 'self' data: blob: http: https:; \
font-src 'self' data:; \
media-src 'self' data: blob:; \
connect-src 'self' ipc: http://ipc.localhost http: https: ws: wss:; \
frame-src 'self' data: blob: http: https:; \
worker-src 'self' blob:; \
object-src 'none'; \
base-uri 'self'; \
form-action 'self'; \
frame-ancestors 'none'";

/// 给内嵌静态服务的响应补齐安全头（HTML/JS/图片/404 一律带上）。
fn apply_security_headers(response: &mut tiny_http::Response<std::io::Cursor<Vec<u8>>>) {
    for (name, value) in [
        ("Content-Security-Policy", EMBEDDED_WEB_CSP),
        ("X-Content-Type-Options", "nosniff"),
        ("Referrer-Policy", "no-referrer"),
    ] {
        if let Ok(header) = tiny_http::Header::from_bytes(name.as_bytes(), value.as_bytes()) {
            response.add_header(header);
        }
    }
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
    // WebView2 稳定性兜底（2026-12-22 实机验收：本机 EdgeWebView2 158 启动即崩溃/白窗）。
    // 允许外部显式覆盖；默认关闭 GPU 合成，规避部分显卡驱动/远程桌面下的 WebView2 崩溃。
    #[cfg(target_os = "windows")]
    {
        if std::env::var_os("WEBVIEW2_ADDITIONAL_BROWSER_ARGUMENTS").is_none() {
            std::env::set_var(
                "WEBVIEW2_ADDITIONAL_BROWSER_ARGUMENTS",
                "--disable-gpu --disable-gpu-compositing --enable-unsafe-swiftshader",
            );
        }
    }
    let instance_listener = claim_single_instance();
    if let Err(err) = start_embedded_web() {
        // #3 fail-closed：端口被未知本机进程占用时绝不加载其页面，直接退出并说明原因
        eprintln!("[embedded-web] 启动中止：{err}");
        std::process::exit(1);
    }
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
        // 自动更新：未注入 plugins.updater 配置（普通开发构建）时 check() 返回不可用，
        // 前端静默忽略；发布构建由 scripts/desktop-release.ps1 注入公钥与更新源。
        .plugin(tauri_plugin_updater::Builder::new().build())
        .plugin(tauri_plugin_process::init())
        .manage(Mutex::new(pet::PetShared::default()))
        .manage(Mutex::new(notify::NotifyShared::default()))
        .invoke_handler(tauri::generate_handler![
            pet::pet_dispatch,
            pet::pet_action,
            pet::pet_report_safe_zones,
            pet::pet_move_to,
            pet::pet_set_visible,
            pet::pet_report_hit_regions,
            pet::pet_get_diagnostics,
            pet::pet_set_size_ratio,
            pet::pet_set_dnd,
            pet::pet_set_snap,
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
                WebviewUrl::External(format!("{}/login", web_base_url()).parse()?),
            )
            .title("Verbot 沃博特")
            .inner_size(1280.0, 860.0)
            .min_inner_size(960.0, 640.0)
            .build()?;

            // ── pet 窗口（§2 参数逐条落在 pet::build_pet_window）─────────────
            // 2026-12-22：pet 是可选悬浮窗；创建失败只记录日志，不得让整个桌面壳 panic/白窗。
            let pet_win = match pet::build_pet_window(app.handle(), &web_base_url()) {
                Ok(win) => Some(win),
                Err(e) => {
                    eprintln!("[pet] 悬浮助手窗口创建失败（主界面继续可用）：{e}");
                    None
                }
            };
            if let (Some(pet_win), Ok(origin), Ok(size), Ok(scale)) = (
                pet_win.as_ref(),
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
                // 注意：这里**不写 last_valid_position**。建窗阶段主窗口还没上报禁区，
                // 此时任何坐标都"合法"；把它记成合法回退点会导致：前端上报禁区后，
                // 吸附线程发现当前位置非法 → 回退到这个同样非法的点 → 无限回退。
                // 合法的 last_valid_position 只由 Moved 事件（is_position_valid 通过时）写入。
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

            // ── P2：全屏免打扰 + 多屏边缘吸附（各自一条低频线程）──────────
            pet::start_fullscreen_watch(app.handle().clone());
            pet::start_snap_watch(app.handle().clone());

            // ── 通知点击（K2-TAURI / AA-17）：必须早于第一条通知注册，否则点击不被报告 ──
            if let Err(e) = notify::register_activation(app.handle()) {
                eprintln!("[notify] {e}；系统通知仅提示，点击不会深链");
            }

            // ── 托盘气泡（一次性）：让用户知道托盘图标与热键的存在 ─────────────
            // Tauri v2 没有原生 balloon API，Windows 上系统通知就是右下角气泡；
            // 延时 2.5s 等主窗与托盘图标落定，发送失败只记日志、不影响启动。
            {
                let handle = app.handle().clone();
                std::thread::spawn(move || {
                    std::thread::sleep(std::time::Duration::from_millis(2500));
                    notify::tray_balloon(
                        &handle,
                        "Verbot 沃博特已就绪",
                        "Alt+Space 唤出 / 收起桌宠；右键托盘图标可打开主界面。",
                    );
                });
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
