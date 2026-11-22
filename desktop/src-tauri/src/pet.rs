// pet.rs —— 悬浮助手窗口、点击穿透、不抢焦点、七个 IPC 命令、事件中继。
//
// 依据：doc/电子规划/p4/悬浮助手-升级设计.md
//   §2 窗口参数 / §4.1 命中算法 / §5.2 六命令（另加 pet_set_size_ratio）/ §5.3 三事件 / §5.4 坐标系 / §6 不抢焦点 / §7.3 吸附
// 边界：ADR D41（Tauri v2，不得 Electron）、P4落地设计 §2.3（壳只做壳，不复制前端代码）。
//
// 坐标系约定（给 PET-2 / PET-3 对齐用，详见 PET-1-报告.md「给下游的接口说明」）：
//   regions     相对【浮窗】客户区左上角，CSS 逻辑像素
//   forbidden   相对【主窗口】客户区左上角，CSS 逻辑像素
//   pet_move_to 的 x/y = 【屏幕物理像素】，直接对应 Tauri Position::Physical
//   两者互不混用；§5.4 的换算只在 forbidden_to_screen() 里做一次。

use std::sync::Mutex;
use std::thread;
use std::time::Duration;

use serde::{Deserialize, Serialize};
use tauri::{
    AppHandle, Emitter, EventTarget, Manager, PhysicalPosition, Position, WebviewUrl,
    WebviewWindow, WebviewWindowBuilder,
};

use crate::hit::{forbidden_to_screen, point_hits_any, rect_intersects_any, Rect};

// ── 常量（scripts/desktop.ps1 status 读取这里，不需要起进程）────────────────
pub const PET_LABEL: &str = "pet";
pub const PET_PATH: &str = "/pet";
pub const HOTKEY: &str = "Alt+Space";
pub const HOTKEY_SPEC: &str = "alt+space";
pub const PET_WIDTH: f64 = 360.0;
pub const PET_HEIGHT: f64 = 520.0;
/// 最小档 30% = 108 × 156：`resizable(false)` 下 min 只是防呆兜底，必须低于最小可设档位。
pub const PET_MIN_WIDTH: f64 = 108.0;
pub const PET_MIN_HEIGHT: f64 = 156.0;
pub const EDGE_GAP: i32 = 16;

const POLL_MS: u64 = 60;
const ANIM_TICK_MS: u64 = 16;

/// 主窗口客户区原点缓存。与 `PetShared` 的锁完全独立：
/// `main_origin()` 在 `is_position_valid()` 内被调用，而调用方已持有 `PetShared` 锁，
/// 这里再锁一次会造成自死锁。
static MAIN_ORIGIN: Mutex<Option<(f64, f64)>> = Mutex::new(None);

// ── 数据结构 ────────────────────────────────────────────────────────────────

#[derive(Debug, Clone, Copy, Default, Serialize, Deserialize)]
pub struct Point {
    pub x: f64,
    pub y: f64,
}

#[derive(Debug, Clone, Copy, Default, Serialize, Deserialize)]
pub struct Size {
    pub w: f64,
    pub h: f64,
}

/// 壳内共享状态。所有命令与命中线程共用同一把锁。
/// `pet_report_safe_zones` 的入参按 §5.2 拆成四个独立参数（origin/scale/viewport/forbidden），
/// 不额外包一层 struct，避免 Tauri 命令参数命名规则再引入 camelCase 转换。
#[derive(Debug, Clone)]
pub struct PetShared {
    pub regions: Vec<Rect>,
    pub forbidden: Vec<Rect>,
    pub origin: Point,
    pub scale: f64,
    pub viewport: Size,
    pub last_dispatch: Option<String>,
    pub last_move: Option<Point>,
    pub last_valid_position: Option<PhysicalPosition<i32>>,
    pub ignore_cursor: bool,
    pub hit: bool,
    pub cursor_local: Option<Point>,
    /// 动画移动过程中为 true：中间帧不参与禁区判定，避免被中途回退打断。
    pub animating: bool,
    /// 浮窗逻辑尺寸（宽, 高）。`pet_set_size_ratio` 改窗后同步更新，禁区判定必须按它算。
    pub size: (f64, f64),
}

impl Default for PetShared {
    fn default() -> Self {
        Self {
            regions: Vec::new(),
            forbidden: Vec::new(),
            origin: Point::default(),
            scale: 1.0,
            viewport: Size::default(),
            last_dispatch: None,
            last_move: None,
            last_valid_position: None,
            // 建窗后立刻穿透，安全默认
            ignore_cursor: true,
            hit: false,
            cursor_local: None,
            animating: false,
            size: (PET_WIDTH, PET_HEIGHT),
        }
    }
}

/// §5.5 诊断结构（字段逐字对齐）。
#[derive(Debug, Clone, Serialize)]
pub struct Diagnostics {
    pub visible: bool,
    pub ignore_cursor: bool,
    pub cursor_local: Option<Point>,
    pub hit_regions: Vec<Rect>,
    pub forbidden_count: usize,
    pub last_dispatch: Option<String>,
    pub last_move: Option<Point>,
}

// ── 窗口构建与不抢焦点 ──────────────────────────────────────────────────────

/// 三级降级（§6）：构建期 focusable(false) → 运行时 set_focusable(false) → Win32 WS_EX_NOACTIVATE。
/// 当前 tauri 2.12.5 前两级均可用，第三级作为原生兜底仍会执行。
#[cfg(windows)]
fn apply_noactivate(win: &WebviewWindow) -> Result<(), String> {
    use windows::Win32::UI::WindowsAndMessaging::{
        GetWindowLongPtrW, SetWindowLongPtrW, GWL_EXSTYLE, WS_EX_NOACTIVATE, WS_EX_TOOLWINDOW,
    };

    let hwnd = win.hwnd().map_err(|e| e.to_string())?;
    // SAFETY: hwnd 来自 Tauri 自己的窗口，生命周期内有效；只读写 GWL_EXSTYLE。
    // WS_EX_TOOLWINDOW：不进入 Alt+Tab / 任务视图，避免桌宠被当成「又一个 Verbot 窗口」。
    unsafe {
        let ex = GetWindowLongPtrW(hwnd, GWL_EXSTYLE);
        SetWindowLongPtrW(
            hwnd,
            GWL_EXSTYLE,
            ex | WS_EX_NOACTIVATE.0 as isize | WS_EX_TOOLWINDOW.0 as isize,
        );
    }
    Ok(())
}

#[cfg(not(windows))]
fn apply_noactivate(_win: &WebviewWindow) -> Result<(), String> {
    Err("非 Windows 平台，无 WS_EX_NOACTIVATE 兜底".into())
}

pub fn build_pet_window(app: &AppHandle, dev_url: &str) -> Result<WebviewWindow, String> {
    // turbofish 固定 Ok 类型，Err 才能随之确定（tauri v2 re-export url::Url）。
    let parsed = format!("{dev_url}{PET_PATH}")
        .parse::<tauri::Url>()
        .map_err(|e| e.to_string())?;
    let url = WebviewUrl::External(parsed);

    let win = WebviewWindowBuilder::new(app, PET_LABEL, url)
        .decorations(false)
        .transparent(true)
        .shadow(false)
        .always_on_top(true)
        .skip_taskbar(true)
        .resizable(false)
        .focused(false)
        .focusable(false)
        .inner_size(PET_WIDTH, PET_HEIGHT)
        .min_inner_size(PET_MIN_WIDTH, PET_MIN_HEIGHT)
        .visible(false)
        .build()
        .map_err(|e| e.to_string())?;

    if let Err(e) = win.set_focusable(false) {
        eprintln!("[pet] 二级 set_focusable(false) 不可用：{e}；继续走原生兜底");
    }
    if let Err(e) = apply_noactivate(&win) {
        eprintln!("[pet] 三级 WS_EX_NOACTIVATE 未生效：{e}；以 focusable(false) 为准");
    }

    // 默认穿透。§4.1：隐藏/销毁/退出前同样必须复原为 true，否则留下点击死区。
    win.set_ignore_cursor_events(true)
        .map_err(|e| e.to_string())?;
    Ok(win)
}

/// pet 专用的显示入口：**绝不调用 set_focus()**（§6 行为约束）。
///
/// 显示前强制归位 ``/pet``：宠物窗口一旦被历史导航带到应用其他路由
/// （登录页 / 会话页等），Alt+Space 看起来就会像「唤出了另一个 Verbot」。
pub fn show_pet(app: &AppHandle) {
    if let Some(win) = app.get_webview_window(PET_LABEL) {
        if let Ok(current) = win.url() {
            if current.path() != PET_PATH {
                if let Ok(target) = format!("{}{}", crate::DEV_URL, PET_PATH).parse::<tauri::Url>() {
                    let _ = win.navigate(target);
                }
            }
        }
        let _ = win.set_ignore_cursor_events(true);
        let _ = win.show();
        // show()/WebView2 可能重置扩展样式：每次显示后重贴 NOACTIVATE + TOOLWINDOW，
        // 保证桌宠不进入 Alt+Tab、不被当成「第二个应用窗口」。
        let _ = win.set_focusable(false);
        let _ = apply_noactivate(&win);
    }
}

pub fn hide_pet(app: &AppHandle) {
    if let Some(win) = app.get_webview_window(PET_LABEL) {
        // 复原为穿透态再隐藏，避免隐藏后残留一块「点不动」的区域。
        let _ = win.set_ignore_cursor_events(true);
        let _ = win.hide();
        if let Ok(mut g) = app.state::<Mutex<PetShared>>().lock() {
            g.ignore_cursor = true;
            g.hit = false;
            g.cursor_local = None;
        }
    }
}

pub fn toggle_pet(app: &AppHandle) {
    let visible = app
        .get_webview_window(PET_LABEL)
        .map(|w| w.is_visible().unwrap_or(false))
        .unwrap_or(false);
    if visible {
        hide_pet(app);
    } else {
        show_pet(app);
    }
    let _ = app.emit_to(
        EventTarget::webview_window(PET_LABEL),
        "pet://visible",
        serde_json::json!({ "visible": !visible }),
    );
}

pub fn register_hotkey(app: &AppHandle) -> Result<(), String> {
    use tauri_plugin_global_shortcut::GlobalShortcutExt;
    app.global_shortcut()
        .register(HOTKEY_SPEC)
        .map_err(|e| e.to_string())
}

// ── 点击穿透：60ms 轮询 ─────────────────────────────────────────────────────

/// §4.1：GetCursorPos 屏幕物理坐标 → 减 pet.outer_position() → 除 pet.scale_factor()
/// → 与 regions 求交；**只在 hit 翻转时**调 set_ignore_cursor_events；不可见时 continue 不空转。
pub fn start_hit_test(app: AppHandle) {
    thread::spawn(move || loop {
        thread::sleep(Duration::from_millis(POLL_MS));

        let Some(win) = app.get_webview_window(PET_LABEL) else {
            continue;
        };
        if !win.is_visible().unwrap_or(false) {
            continue;
        }
        let Ok(origin) = win.outer_position() else {
            continue;
        };
        let scale = win.scale_factor().unwrap_or(1.0).max(0.01);
        let Some((cx, cy)) = crate::hit::cursor_position() else {
            continue;
        };
        let local = Point {
            x: (f64::from(cx) - f64::from(origin.x)) / scale,
            y: (f64::from(cy) - f64::from(origin.y)) / scale,
        };

        let (regions, last_hit) = {
            let state = app.state::<Mutex<PetShared>>();
            let Ok(g) = state.lock() else {
                continue;
            };
            (g.regions.clone(), g.hit)
        };
        // regions 为空 → 全穿透（安全默认）
        let hit = point_hits_any((local.x, local.y), &regions);

        {
            let state = app.state::<Mutex<PetShared>>();
            let Ok(mut g) = state.lock() else {
                continue;
            };
            g.cursor_local = Some(local);
            g.hit = hit;
            g.ignore_cursor = !hit;
        }
        if hit != last_hit {
            let _ = win.set_ignore_cursor_events(!hit);
        }
    });
}

// ── 安全区（§5.4 / §7.3）────────────────────────────────────────────────────

fn pet_scale(app: &AppHandle) -> f64 {
    app.get_webview_window(PET_LABEL)
        .and_then(|w| w.scale_factor().ok())
        .unwrap_or(1.0)
        .max(0.01)
}

fn main_origin(app: &AppHandle) -> (f64, f64) {
    // 前端禁区矩形相对主窗口【客户区】左上角，必须用 inner_position（物理像素），
    // 不能用 outer_position（外框原点会带入 11/45 的边框与标题栏偏移）。
    let fresh = app
        .get_webview_window(crate::MAIN_LABEL)
        .and_then(|w| w.inner_position().ok())
        .map(|p| (f64::from(p.x), f64::from(p.y)))
        // 主窗口最小化/隐藏时 Win32 可能给 -32000，视为无效，退回上一次有效值。
        .filter(|(x, y)| *x > -30000.0 && *y > -30000.0);

    if let Some(ok) = fresh {
        if let Ok(mut slot) = MAIN_ORIGIN.lock() {
            *slot = Some(ok);
        }
        return ok;
    }
    MAIN_ORIGIN.lock().ok().and_then(|s| *s).unwrap_or((0.0, 0.0))
}

// ── 显示器枚举与安全区换算（C1 落点搜索 / V-5 跨屏共用同一入口）────────────

#[derive(Debug, Clone, Copy)]
struct MonitorArea {
    x: i32,
    y: i32,
    w: i32,
    h: i32,
    scale: f64,
}

/// 按显示器枚举「工作区 + 各自缩放」。跨屏异缩放时每屏的物理/逻辑换算比例不同，
/// 尺寸换算必须落到具体显示器，不能全局只取一个 scale。
fn monitor_areas(app: &AppHandle) -> Vec<MonitorArea> {
    app.available_monitors()
        .unwrap_or_default()
        .into_iter()
        .map(|m| {
            let work = m.work_area();
            MonitorArea {
                x: work.position.x,
                y: work.position.y,
                w: work.size.width as i32,
                h: work.size.height as i32,
                scale: m.scale_factor().max(0.01),
            }
        })
        .collect()
}

/// 落点处显示器的缩放；落在显示器间隙或枚举失败时回落到窗口当前缩放。
fn scale_at(app: &AppHandle, pos: PhysicalPosition<i32>) -> f64 {
    monitor_areas(app)
        .into_iter()
        .find(|a| {
            f64::from(pos.x) >= f64::from(a.x)
                && f64::from(pos.x) < f64::from(a.x + a.w)
                && f64::from(pos.y) >= f64::from(a.y)
                && f64::from(pos.y) < f64::from(a.y + a.h)
        })
        .map(|a| a.scale)
        .unwrap_or_else(|| pet_scale(app))
}

fn pet_logical_size(g: &PetShared) -> (f64, f64) {
    if g.size.0 > 0.0 && g.size.1 > 0.0 {
        g.size
    } else {
        (PET_WIDTH, PET_HEIGHT)
    }
}

/// 禁区 → 屏幕物理坐标的唯一换算入口。
/// 主窗口 scale 由壳实时读取：主窗口跨屏移动后即使前端上报尚未刷新，也不会用旧 DPR；
/// 前端显式给了非零 origin 时仍以上报的 scale 为准（既有契约）。
fn forbidden_screen(app: &AppHandle, g: &PetShared) -> Vec<Rect> {
    let reported = g.origin.x != 0.0 || g.origin.y != 0.0;
    let scale = if reported {
        g.scale
    } else {
        app.get_webview_window(crate::MAIN_LABEL)
            .and_then(|w| w.scale_factor().ok())
            .filter(|s| *s > 0.0)
            .unwrap_or(g.scale)
    };
    forbidden_to_screen(
        &g.forbidden,
        main_origin(app),
        (g.origin.x, g.origin.y),
        scale,
    )
}

/// 浮窗物理矩形：尺寸按落点所在显示器的 scale 换算，跨屏异缩放时不沿用固定 scale。
fn pet_rect_at(app: &AppHandle, logical: (f64, f64), pos: PhysicalPosition<i32>) -> Rect {
    let scale = scale_at(app, pos);
    Rect {
        x: f64::from(pos.x),
        y: f64::from(pos.y),
        w: logical.0 * scale,
        h: logical.1 * scale,
    }
}

/// 把主窗口客户区的禁区换算到屏幕物理坐标后，与浮窗矩形求交。
pub fn is_position_valid(
    app: &AppHandle,
    g: &PetShared,
    pos: PhysicalPosition<i32>,
) -> bool {
    if g.forbidden.is_empty() {
        return true;
    }
    let pet_rect = pet_rect_at(app, pet_logical_size(g), pos);
    let forbidden = forbidden_screen(app, g);
    !rect_intersects_any(&pet_rect, &forbidden)
}

/// 候选点是否合法：浮窗完整落在**某一块**显示器工作区内，且不与任何禁区相交。
/// 逐屏用该屏 scale 算物理尺寸，因此候选跨越不同缩放的显示器时判定仍然自洽。
fn legal_on_any_monitor(
    areas: &[MonitorArea],
    forbidden: &[Rect],
    pos: PhysicalPosition<i32>,
    logical: (f64, f64),
    fallback_scale: f64,
) -> bool {
    if areas.is_empty() {
        // 拿不到显示器信息时只校验禁区，避免把全部候选误杀。
        let rect = Rect {
            x: f64::from(pos.x),
            y: f64::from(pos.y),
            w: logical.0 * fallback_scale,
            h: logical.1 * fallback_scale,
        };
        return !rect_intersects_any(&rect, forbidden);
    }
    areas.iter().any(|a| {
        let rect = Rect {
            x: f64::from(pos.x),
            y: f64::from(pos.y),
            w: logical.0 * a.scale,
            h: logical.1 * a.scale,
        };
        rect.x >= f64::from(a.x) - 1.0
            && rect.y >= f64::from(a.y) - 1.0
            && rect.x + rect.w <= f64::from(a.x + a.w) + 1.0
            && rect.y + rect.h <= f64::from(a.y + a.h) + 1.0
            && !rect_intersects_any(&rect, forbidden)
    })
}

/// C1：中心锚定撞禁区时，按显示器工作区枚举候选落点，取离目标最近的合法点。
/// 候选 = 目标点 + 各屏工作区四角/5×5 等分网格 + 每条禁区四侧外扩；
/// 全部候选都非法（屏幕工作区放不下该尺寸，或所有空位都被禁区覆盖）才返回 None。
fn find_nearest_legal_position(
    app: &AppHandle,
    g: &PetShared,
    desired: PhysicalPosition<i32>,
    logical: (f64, f64),
) -> Option<PhysicalPosition<i32>> {
    let areas = monitor_areas(app);
    let forbidden = forbidden_screen(app, g);
    let fallback_scale = scale_at(app, desired);
    let mut candidates: Vec<PhysicalPosition<i32>> = vec![desired];

    for a in &areas {
        let pw = (logical.0 * a.scale).round() as i32;
        let ph = (logical.1 * a.scale).round() as i32;
        let max_x = a.x + a.w - pw;
        let max_y = a.y + a.h - ph;
        let mut xs = vec![a.x, max_x];
        let mut ys = vec![a.y, max_y];
        for r in &forbidden {
            let rx = r.x.round() as i32;
            let ry = r.y.round() as i32;
            let rw = r.w.round() as i32;
            let rh = r.h.round() as i32;
            // 禁区四侧留 EDGE_GAP（物理像素）
            xs.push(rx + rw + EDGE_GAP);
            xs.push(rx - pw - EDGE_GAP);
            ys.push(ry + rh + EDGE_GAP);
            ys.push(ry - ph - EDGE_GAP);
        }
        // 兜底网格：工作区内 5×5 等分落点，覆盖「两个禁区之间的空档」等非贴边位置
        for i in 0..=4 {
            xs.push(a.x + (a.w - pw).max(0) * i / 4);
            ys.push(a.y + (a.h - ph).max(0) * i / 4);
        }
        for &x in &xs {
            for &y in &ys {
                candidates.push(PhysicalPosition { x, y });
            }
        }
    }

    let mut best: Option<(i64, PhysicalPosition<i32>)> = None;
    for pos in candidates {
        let dx = i64::from(pos.x - desired.x);
        let dy = i64::from(pos.y - desired.y);
        let dist = dx * dx + dy * dy;
        if best.map_or(true, |(bd, _)| dist < bd)
            && legal_on_any_monitor(&areas, &forbidden, pos, logical, fallback_scale)
        {
            best = Some((dist, pos));
        }
    }
    best.map(|(_, pos)| pos)
}

/// on_window_event(Moved) 的落点：压到禁区就回退到上一个合法点（§7.3）。
pub fn on_pet_moved(app: &AppHandle, pos: PhysicalPosition<i32>) {
    let state = app.state::<Mutex<PetShared>>();
    let fallback = {
        let Ok(mut g) = state.lock() else {
            return;
        };
        // last_move 语义 = 最后一次真实落点，拖拽/动画路径都必须写。
        g.last_move = Some(Point {
            x: f64::from(pos.x),
            y: f64::from(pos.y),
        });
        if g.animating || is_position_valid(app, &g, pos) {
            g.last_valid_position = Some(pos);
            None
        } else {
            g.last_valid_position
        }
    };
    if let Some(last) = fallback {
        if let Some(win) = app.get_webview_window(PET_LABEL) {
            let _ = win.set_position(Position::Physical(last));
        }
        eprintln!("[pet] 拖拽终点命中禁区，回退到上一个合法位置");
    }
}

fn set_animating(app: &AppHandle, on: bool) {
    if let Ok(mut g) = app.state::<Mutex<PetShared>>().lock() {
        g.animating = on;
    }
}

fn animate_move(app: AppHandle, from: PhysicalPosition<i32>, to: PhysicalPosition<i32>, duration_ms: u64) {
    set_animating(&app, true);
    thread::spawn(move || {
        if duration_ms == 0 {
            if let Some(win) = app.get_webview_window(PET_LABEL) {
                let _ = win.set_position(Position::Physical(to));
            }
        } else {
            let steps = (duration_ms / ANIM_TICK_MS).max(1);
            for i in 1..=steps {
                thread::sleep(Duration::from_millis(ANIM_TICK_MS));
                let t = i as f64 / steps as f64;
                let x = f64::from(from.x) + (f64::from(to.x) - f64::from(from.x)) * t;
                let y = f64::from(from.y) + (f64::from(to.y) - f64::from(from.y)) * t;
                let pos = PhysicalPosition {
                    x: x.round() as i32,
                    y: y.round() as i32,
                };
                if let Some(win) = app.get_webview_window(PET_LABEL) {
                    let _ = win.set_position(Position::Physical(pos));
                }
            }
        }
        let _ = app.emit_to(
            EventTarget::webview_window(PET_LABEL),
            "pet://dodge",
            serde_json::json!({
                "from": { "x": from.x, "y": from.y },
                "to":   { "x": to.x,   "y": to.y }
            }),
        );
        set_animating(&app, false);
    });
}

// ── 七个 IPC 命令（§5.2，字段名逐字对齐）─────────────────────────────────────
// Tauri v2 命令参数默认转 camelCase；契约是 snake_case，故每个命令都加 rename_all。

#[tauri::command(rename_all = "snake_case")]
pub fn pet_dispatch(
    app: AppHandle,
    shared: tauri::State<'_, Mutex<PetShared>>,
    state: String,
    text: Option<String>,
    level: Option<f64>,
    turn_id: Option<String>,
) -> Result<(), String> {
    let payload = serde_json::json!({
        "state": state,
        "text": text,
        "level": level,
        "turn_id": turn_id,
    });
    app.emit_to(EventTarget::webview_window(PET_LABEL), "pet://state", payload)
        .map_err(|e| e.to_string())?;
    let mut g = shared.lock().map_err(|e| e.to_string())?;
    g.last_dispatch = Some(state);
    Ok(())
}

#[tauri::command(rename_all = "snake_case")]
pub fn pet_report_safe_zones(
    shared: tauri::State<'_, Mutex<PetShared>>,
    origin: Point,
    scale: f64,
    viewport: Size,
    forbidden: Vec<Rect>,
) -> Result<(), String> {
    let mut g = shared.lock().map_err(|e| e.to_string())?;
    // 只存数据，不在上报时做避让（§5.2 / 动作 8）
    g.origin = origin;
    g.scale = if scale > 0.0 { scale } else { 1.0 };
    g.viewport = viewport;
    g.forbidden = forbidden;
    Ok(())
}

#[tauri::command(rename_all = "snake_case")]
pub fn pet_move_to(
    app: AppHandle,
    shared: tauri::State<'_, Mutex<PetShared>>,
    x: f64,
    y: f64,
    duration_ms: u64,
) -> Result<(), String> {
    let from = app
        .get_webview_window(PET_LABEL)
        .and_then(|w| w.outer_position().ok())
        .unwrap_or(PhysicalPosition { x: 0, y: 0 });
    let requested = PhysicalPosition {
        x: x.round() as i32,
        y: y.round() as i32,
    };

    let to = {
        let mut g = shared.lock().map_err(|e| e.to_string())?;
        let valid = is_position_valid(&app, &g, requested);
        let target = if valid {
            requested
        } else {
            eprintln!("[pet] pet_move_to 目标命中禁区，回退到上一个合法位置");
            g.last_valid_position.unwrap_or(from)
        };
        if valid {
            g.last_valid_position = Some(target);
        }
        g.last_move = Some(Point {
            x: f64::from(target.x),
            y: f64::from(target.y),
        });
        target
    };
    animate_move(app, from, to, duration_ms);
    Ok(())
}

#[tauri::command(rename_all = "snake_case")]
pub fn pet_set_visible(
    app: AppHandle,
    shared: tauri::State<'_, Mutex<PetShared>>,
    visible: bool,
) -> Result<(), String> {
    if visible {
        show_pet(&app);
    } else {
        hide_pet(&app);
    }
    if let Ok(mut g) = shared.lock() {
        g.ignore_cursor = true;
        g.hit = false;
    }
    app.emit_to(
        EventTarget::webview_window(PET_LABEL),
        "pet://visible",
        serde_json::json!({ "visible": visible }),
    )
    .map_err(|e| e.to_string())
}

#[tauri::command(rename_all = "snake_case")]
pub fn pet_report_hit_regions(
    shared: tauri::State<'_, Mutex<PetShared>>,
    regions: Vec<Rect>,
) -> Result<(), String> {
    let mut g = shared.lock().map_err(|e| e.to_string())?;
    g.regions = regions;
    Ok(())
}

#[tauri::command(rename_all = "snake_case")]
pub fn pet_get_diagnostics(
    app: AppHandle,
    shared: tauri::State<'_, Mutex<PetShared>>,
) -> Result<Diagnostics, String> {
    let visible = app
        .get_webview_window(PET_LABEL)
        .map(|w| w.is_visible().unwrap_or(false))
        .unwrap_or(false);
    let g = shared.lock().map_err(|e| e.to_string())?;
    Ok(Diagnostics {
        visible,
        ignore_cursor: g.ignore_cursor,
        cursor_local: g.cursor_local,
        hit_regions: g.regions.clone(),
        forbidden_count: g.forbidden.len(),
        last_dispatch: g.last_dispatch.clone(),
        last_move: g.last_move,
    })
}

/// 形象尺寸档位：窗口按 `PET_WIDTH/HEIGHT * ratio` 逻辑尺寸缩放，**中心锚定**。
/// 先按「新尺寸 + 新位置」试算禁区，失败时尺寸与位置都不落盘；窗口 API 失败则双回滚。
#[tauri::command(rename_all = "snake_case")]
pub fn pet_set_size_ratio(
    app: AppHandle,
    shared: tauri::State<'_, Mutex<PetShared>>,
    ratio: f64,
) -> Result<(), String> {
    if !ratio.is_finite() || !(0.25..=2.0).contains(&ratio) {
        return Err("尺寸档位超出允许范围".into());
    }
    let win = app
        .get_webview_window(PET_LABEL)
        .ok_or_else(|| "浮窗不存在".to_string())?;
    let scale = win.scale_factor().map_err(|e| e.to_string())?.max(0.01);
    let old_pos = win.outer_position().map_err(|e| e.to_string())?;
    let old_physical = win.inner_size().map_err(|e| e.to_string())?;
    let old_w = f64::from(old_physical.width) / scale;
    let old_h = f64::from(old_physical.height) / scale;

    let new_w = PET_WIDTH * ratio;
    let new_h = PET_HEIGHT * ratio;
    // set_size 默认按左上角扩张；反向平移半个差值，保持窗口中心不动。
    let dw = (new_w - old_w) * scale;
    let dh = (new_h - old_h) * scale;
    let new_pos = PhysicalPosition {
        x: (f64::from(old_pos.x) - dw / 2.0).round() as i32,
        y: (f64::from(old_pos.y) - dh / 2.0).round() as i32,
    };

    // 试算用副本，失败时什么都不改：尺寸与位置一起不落盘。
    // C1：中心锚定撞禁区 → 按显示器枚举找最近合法落点；确实找不到才拒绝并给出下一步。
    let target = {
        let g = shared.lock().map_err(|e| e.to_string())?;
        let probe = PetShared {
            size: (new_w, new_h),
            ..g.clone()
        };
        if is_position_valid(&app, &probe, new_pos) {
            new_pos
        } else if let Some(found) =
            find_nearest_legal_position(&app, &probe, new_pos, (new_w, new_h))
        {
            eprintln!(
                "[pet] 尺寸档位撞禁区，已自动落位到最近合法点 ({}, {})",
                found.x, found.y
            );
            found
        } else {
            let pct = (ratio * 100.0).round() as i32;
            return Err(format!(
                "{pct}% 档位找不到合法落点：浮窗需要 {new_w:.0}×{new_h:.0}（逻辑像素），\
                 当前各显示器工作区内没有能避开安全区的空位。请先把主窗口或浮窗拖到屏幕上有空位的位置，\
                 或先选择更小的档位再试。"
            ));
        }
    };
    // 先写尺寸状态再动窗口：Moved 事件若先到，按新尺寸判定，避免旧尺寸误判合法。
    if let Ok(mut g) = shared.lock() {
        g.size = (new_w, new_h);
    }

    let applied: Result<(), String> = (|| {
        win.set_size(tauri::Size::Logical(tauri::LogicalSize::new(new_w, new_h)))
            .map_err(|e| e.to_string())?;
        win.set_position(Position::Physical(target))
            .map_err(|e| e.to_string())?;
        Ok(())
    })();

    if let Err(e) = applied {
        let _ = win.set_size(tauri::Size::Logical(tauri::LogicalSize::new(old_w, old_h)));
        let _ = win.set_position(Position::Physical(old_pos));
        if let Ok(mut g) = shared.lock() {
            g.size = (old_w, old_h);
        }
        return Err(e);
    }

    if let Ok(mut g) = shared.lock() {
        g.size = (new_w, new_h);
        g.last_valid_position = Some(target);
        g.last_move = Some(Point {
            x: f64::from(target.x),
            y: f64::from(target.y),
        });
    }
    Ok(())
}
