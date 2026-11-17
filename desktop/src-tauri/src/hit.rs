// hit.rs —— 点击穿透的几何与 Win32 光标读取。
//
// 依据：doc/电子规划/p4/悬浮助手-升级设计.md §4.1（命中算法）、§5.4（坐标系）。
// 本文件只做纯几何与系统光标读取，不持有窗口、不碰业务逻辑（§2.3「壳只做壳」）。

use serde::{Deserialize, Serialize};

/// 矩形，单位 CSS 逻辑像素。字段与契约 §5.2 逐字对齐（x/y/w/h，snake_case 无歧义）。
/// 用于两种坐标系，含义由调用方给定：
///   - `regions`   → 浮窗客户区左上角为原点
///   - `forbidden` → 主窗口客户区左上角为原点
#[derive(Debug, Clone, Copy, Default, Serialize, Deserialize)]
pub struct Rect {
    pub x: f64,
    pub y: f64,
    pub w: f64,
    pub h: f64,
}

impl Rect {
    pub fn contains(&self, x: f64, y: f64) -> bool {
        self.w > 0.0
            && self.h > 0.0
            && x >= self.x
            && x <= self.x + self.w
            && y >= self.y
            && y <= self.y + self.h
    }

    pub fn intersects(&self, other: &Rect) -> bool {
        self.w > 0.0
            && self.h > 0.0
            && other.w > 0.0
            && other.h > 0.0
            && self.x < other.x + other.w
            && self.x + self.w > other.x
            && self.y < other.y + other.h
            && self.y + self.h > other.y
    }
}

/// 命中判定。**regions 为空时一律返回 false（全穿透）**——§4.1 的安全默认，
/// 防止前端还没上报命中区时整块窗口吃掉鼠标。
pub fn point_hits_any(local: (f64, f64), regions: &[Rect]) -> bool {
    if regions.is_empty() {
        return false;
    }
    regions.iter().any(|r| r.contains(local.0, local.1))
}

pub fn rect_intersects_any(rect: &Rect, forbidden: &[Rect]) -> bool {
    forbidden.iter().any(|r| rect.intersects(r))
}

/// 把「主窗口客户区 CSS 坐标」的禁区换算成屏幕物理坐标矩形。
/// 公式来自 §5.4：`screen = main.inner_position() + rect * scale`。
/// PET-3 固定上报 `origin = {x:0,y:0}`，此时以壳自己读到的 `main.inner_position()`
/// （客户区物理原点，见 pet.rs `main_origin`；不用 outer_position 以免带入 11/45 边框偏移）为准；
/// 若前端显式给了非零 origin，则以前端值为准（兼容跨屏场景）。
pub fn forbidden_to_screen(
    forbidden: &[Rect],
    main_origin: (f64, f64),
    reported_origin: (f64, f64),
    scale: f64,
) -> Vec<Rect> {
    let (ox, oy) = if reported_origin == (0.0, 0.0) {
        main_origin
    } else {
        reported_origin
    };
    let s = if scale > 0.0 { scale } else { 1.0 };
    forbidden
        .iter()
        .map(|r| Rect {
            x: ox + r.x * s,
            y: oy + r.y * s,
            w: r.w * s,
            h: r.h * s,
        })
        .collect()
}

/// 读取屏幕物理光标坐标。穿透状态下 Windows 仍返回真实坐标（V-3 的前提）。
#[cfg(windows)]
pub fn cursor_position() -> Option<(i32, i32)> {
    use windows::Win32::Foundation::POINT;
    use windows::Win32::UI::WindowsAndMessaging::GetCursorPos;

    let mut p = POINT::default();
    // SAFETY: p 是本栈帧内的合法 POINT，GetCursorPos 只写入它。
    if unsafe { GetCursorPos(&mut p) }.is_err() {
        return None;
    }
    Some((p.x, p.y))
}

#[cfg(not(windows))]
pub fn cursor_position() -> Option<(i32, i32)> {
    None
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn empty_regions_is_full_passthrough() {
        assert!(!point_hits_any((10.0, 10.0), &[]));
    }

    #[test]
    fn hit_and_miss() {
        let r = Rect {
            x: 10.0,
            y: 10.0,
            w: 20.0,
            h: 20.0,
        };
        assert!(point_hits_any((15.0, 15.0), &[r]));
        assert!(!point_hits_any((5.0, 15.0), &[r]));
    }

    #[test]
    fn intersect_is_strict_on_edges() {
        let a = Rect {
            x: 0.0,
            y: 0.0,
            w: 10.0,
            h: 10.0,
        };
        let touching = Rect {
            x: 10.0,
            y: 0.0,
            w: 5.0,
            h: 5.0,
        };
        let overlap = Rect {
            x: 9.0,
            y: 0.0,
            w: 5.0,
            h: 5.0,
        };
        assert!(!a.intersects(&touching));
        assert!(a.intersects(&overlap));
    }

    #[test]
    fn forbidden_scale_conversion() {
        let r = Rect {
            x: 10.0,
            y: 20.0,
            w: 30.0,
            h: 40.0,
        };
        let out = forbidden_to_screen(&[r], (100.0, 200.0), (0.0, 0.0), 2.0);
        assert_eq!(out[0].x, 120.0);
        assert_eq!(out[0].y, 240.0);
        assert_eq!(out[0].w, 60.0);
        let explicit = forbidden_to_screen(&[r], (100.0, 200.0), (500.0, 600.0), 2.0);
        assert_eq!(explicit[0].x, 520.0);
    }
}
