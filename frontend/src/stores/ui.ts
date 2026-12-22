/**
 * 本文件用途：全局 UI 状态（主题、弹层、用户菜单定位）。
 * 依据契约：
 *   - 本地Agent系统前端页面.pdf（深/浅双主题）
 *   - fronted_example/src/store.js（参考实现的 UI 状态形状）
 * 主要责任：
 *   1. 维护主题并在 <html data-theme> 上应用、持久化到 localStorage；
 *   2. 统一管理「新建任务弹窗 / Agent 抽屉 / 消息面板 / 用户菜单」开关；
 *   3. 记录用户菜单触发元素的位置，使弹层就近弹出（下方头像弹到其上方）。
 * 说明：业务数据仍走各业务 store（agent/task/notification/auth），本 store 只放 UI 态。
 */
import { defineStore } from 'pinia'
import { ref } from 'vue'
import type { PermissionMode } from '@/api/task'

const THEME_KEY = 'verbot-theme'
const FONTS_KEY = 'verbot-fonts'
const SIDEBAR_WIDTH_KEY = 'verbot-sidebar-width-v3'
const SIDEBAR_COLLAPSED_KEY = 'verbot.sidebar.collapsed'

export type Theme = 'dark' | 'light'

/** 字体设置：全局界面 / 对话正文 / 代码块 / 侧栏（P4） */
export interface FontSettings {
  ui_family: string
  ui_size: number
  chat_family: string
  chat_size: number
  code_family: string
  code_size: number
  sidebar_size: number
}

const UI_FAMILY_DEFAULT =
  "'Inter Variable', 'PingFang SC', 'Microsoft YaHei UI', 'Noto Sans SC', system-ui, sans-serif"
const CODE_FAMILY_DEFAULT =
  "'JetBrains Mono Variable', ui-monospace, 'Cascadia Mono', monospace"

/**
 * 旧版本持久化过 Barlow / 旧版 JetBrains Mono。
 * 读回时迁到 beUI 字体层（Inter / JetBrains Mono Variable），保证「全量换字」对老用户也生效；
 * 用户显式选过的系统中文字体会原样保留。
 */
function normalize_family(value: unknown, fallback: string): string {
  const next = typeof value === 'string' ? value.trim() : ''
  if (!next) return fallback
  if (next.includes('Barlow')) return fallback
  if (next.includes("'JetBrains Mono'") || next.includes('"JetBrains Mono"')) {
    return CODE_FAMILY_DEFAULT
  }
  return next
}

export const DEFAULT_FONTS: FontSettings = {
  ui_family: UI_FAMILY_DEFAULT,
  ui_size: 14,
  chat_family: UI_FAMILY_DEFAULT,
  chat_size: 15,
  code_family: CODE_FAMILY_DEFAULT,
  code_size: 13,
  sidebar_size: 13
}

function clamp_font_size(value: unknown, min: number, max: number, fallback: number): number {
  const numeric = Number(value)
  if (!Number.isFinite(numeric)) return fallback
  return Math.min(max, Math.max(min, Math.round(numeric)))
}

function read_fonts(): FontSettings {
  try {
    const raw = localStorage.getItem(FONTS_KEY)
    if (!raw) return { ...DEFAULT_FONTS }
    const parsed = JSON.parse(raw) as Partial<FontSettings>
    return {
      ui_family: normalize_family(parsed.ui_family, DEFAULT_FONTS.ui_family),
      ui_size: clamp_font_size(parsed.ui_size, 12, 18, DEFAULT_FONTS.ui_size),
      chat_family: normalize_family(parsed.chat_family, DEFAULT_FONTS.chat_family),
      chat_size: clamp_font_size(parsed.chat_size, 12, 20, DEFAULT_FONTS.chat_size),
      code_family: normalize_family(parsed.code_family, DEFAULT_FONTS.code_family),
      code_size: clamp_font_size(parsed.code_size, 11, 18, DEFAULT_FONTS.code_size),
      sidebar_size: clamp_font_size(parsed.sidebar_size, 11, 16, DEFAULT_FONTS.sidebar_size)
    }
  } catch {
    return { ...DEFAULT_FONTS }
  }
}

function read_sidebar_width(): number {
  const raw = Number(localStorage.getItem(SIDEBAR_WIDTH_KEY))
  if (Number.isFinite(raw) && raw >= 200 && raw <= 360) return raw
  // v3 默认 240px（232–248 区间）：品牌 + 项目树 + 导航有呼吸感，仍可拖拽调整。
  return 240
}

/** 桌面端左侧栏折叠偏好（>768px 生效；默认展开） */
function read_sidebar_collapsed(): boolean {
  try {
    return localStorage.getItem(SIDEBAR_COLLAPSED_KEY) === '1'
  } catch {
    return false
  }
}

/** 触发元素的视口矩形（用于弹层就近定位） */
export interface UserMenuAnchor {
  left: number
  top: number
  right: number
  bottom: number
}

export const useUiStore = defineStore('ui', () => {
  const theme = ref<Theme>((localStorage.getItem(THEME_KEY) as Theme) || 'dark')
  const new_task_open = ref(false)
  const drawer_agent_id = ref<string | null>(null)
  const message_open = ref(false)
  const user_menu_open = ref(false)
  /** 命令面板（Ctrl/⌘+K） */
  const palette_open = ref(false)
  /** 通知中心弹层 */
  const notification_open = ref(false)
  /** 全局左侧栏抽屉（≤768px 由抽屉承载，工作台顶栏的侧栏按钮也走这里） */
  const side_open = ref(false)
  /** 桌面端左侧栏折叠（>768px 生效；持久化，默认展开） */
  const side_collapsed = ref(read_sidebar_collapsed())
  /** 工作台输入条的预填文本（由技能页 / 首次引导写入，Dashboard 消费后清空） */
  const composer_prefill = ref('')
  /** 预填任务的一次性权限（仅安全权限；如首次引导只读示例任务；消费后清空） */
  const composer_prefill_permission = ref<PermissionMode | null>(null)
  const user_menu_anchor = ref<UserMenuAnchor | null>(null)
  /** 字体设置（P4） */
  const fonts = ref<FontSettings>(read_fonts())
  /** 左侧栏宽度（P3，可拖拽伸缩） */
  const sidebar_width = ref<number>(read_sidebar_width())

  /** 把字体设置写入 CSS 变量（全局/对话/代码/侧栏四作用域） */
  function applyFonts(): void {
    const f = fonts.value
    const root = document.documentElement
    const scale = f.ui_size / DEFAULT_FONTS.ui_size
    root.style.setProperty('--font-ui', f.ui_family)
    root.style.setProperty('--fs-base', `${f.ui_size}px`)
    root.style.setProperty('--fs-xs', `${Math.max(10, Math.round(12 * scale))}px`)
    root.style.setProperty('--fs-sm', `${Math.max(11, Math.round(13 * scale))}px`)
    root.style.setProperty('--fs-md', `${Math.round(16 * scale)}px`)
    root.style.setProperty('--vb-font-chat-family', f.chat_family)
    root.style.setProperty('--vb-font-chat-size', `${f.chat_size}px`)
    root.style.setProperty('--font-mono', f.code_family)
    root.style.setProperty('--vb-font-code-size', `${f.code_size}px`)
    root.style.setProperty('--vb-font-sidebar-size', `${f.sidebar_size}px`)
  }

  function persistFonts(): void {
    try {
      localStorage.setItem(FONTS_KEY, JSON.stringify(fonts.value))
    } catch {
      /* 隐私模式：只失去持久化 */
    }
  }

  /** 局部更新字体设置（设置页滑杆/字体族实时调用） */
  function updateFonts(patch: Partial<FontSettings>): void {
    fonts.value = { ...fonts.value, ...patch }
    applyFonts()
    persistFonts()
  }

  function resetFonts(): void {
    fonts.value = { ...DEFAULT_FONTS }
    applyFonts()
    persistFonts()
  }

  /** 左侧栏宽度（P3）：200–360，双击复位由调用方传 208 */
  function setSidebarWidth(value: number): void {
    const clamped = Math.min(360, Math.max(200, Math.round(value)))
    sidebar_width.value = clamped
    try {
      localStorage.setItem(SIDEBAR_WIDTH_KEY, String(clamped))
    } catch {
      /* 隐私模式：只失去持久化 */
    }
  }

  function applyTheme(next: Theme): void {
    theme.value = next
    localStorage.setItem(THEME_KEY, next)
    document.documentElement.dataset.theme = next
  }

  function toggleTheme(): void {
    applyTheme(theme.value === 'dark' ? 'light' : 'dark')
  }

  function openNewTask(): void {
    new_task_open.value = true
  }

  function closeNewTask(): void {
    new_task_open.value = false
  }

  function openDrawer(agent_id: string): void {
    drawer_agent_id.value = agent_id
  }

  function closeDrawer(): void {
    drawer_agent_id.value = null
  }

  function toggleMessages(): void {
    message_open.value = !message_open.value
  }

  function closeMessages(): void {
    message_open.value = false
  }

  /** 切换用户菜单；打开时记录触发元素位置（传入点击事件的 $event） */
  function toggleUserMenu(event?: MouseEvent): void {
    if (user_menu_open.value) {
      user_menu_open.value = false
      return
    }
    const el = (event?.currentTarget as HTMLElement | null) ?? null
    if (el) {
      const r = el.getBoundingClientRect()
      user_menu_anchor.value = { left: r.left, top: r.top, right: r.right, bottom: r.bottom }
    }
    user_menu_open.value = true
  }

  function closeUserMenu(): void {
    user_menu_open.value = false
  }

  /* ------------------------------ 命令面板 ------------------------------ */
  function openPalette(): void {
    // 面板与通知中心互斥，避免两层弹层叠在一起
    notification_open.value = false
    palette_open.value = true
  }

  function closePalette(): void {
    palette_open.value = false
  }

  function togglePalette(): void {
    if (palette_open.value) closePalette()
    else openPalette()
  }

  /* ------------------------------ 通知中心 ------------------------------ */
  function toggleNotification(): void {
    palette_open.value = false
    notification_open.value = !notification_open.value
  }

  function closeNotification(): void {
    notification_open.value = false
  }

  /* ------------------------------ 左侧栏抽屉 ------------------------------ */
  function openSide(): void {
    side_open.value = true
  }

  function closeSide(): void {
    side_open.value = false
  }

  function toggleSide(): void {
    side_open.value = !side_open.value
  }

  /** 桌面端折叠/展开左侧栏；持久化偏好，下次打开沿用 */
  function toggleSideCollapsed(): void {
    side_collapsed.value = !side_collapsed.value
    try {
      localStorage.setItem(SIDEBAR_COLLAPSED_KEY, side_collapsed.value ? '1' : '0')
    } catch {
      /* 隐私模式/禁用存储：只影响下次启动的偏好，不阻塞切换 */
    }
  }

  /** 弹层内联定位：触发元素在视口下半部时弹出到其上方，否则到其下方；水平对齐触发元素左缘 */
  function userMenuStyle(): Record<string, string> {
    const a = user_menu_anchor.value
    if (!a || typeof window === 'undefined') return { top: '56px', right: '18px' }
    const vh = window.innerHeight
    if (a.bottom > vh / 2) {
      return {
        left: `${Math.max(8, a.left)}px`,
        bottom: `${vh - a.top + 8}px`,
        top: 'auto',
        right: 'auto'
      }
    }
    return {
      top: `${a.bottom + 8}px`,
      right: `${Math.max(8, window.innerWidth - a.right)}px`,
      left: 'auto',
      bottom: 'auto'
    }
  }

  applyTheme(theme.value)
  applyFonts()

  return {
    theme,
    fonts,
    updateFonts,
    resetFonts,
    sidebar_width,
    setSidebarWidth,
    new_task_open,
    drawer_agent_id,
    message_open,
    user_menu_open,
    toggleTheme,
    openNewTask,
    closeNewTask,
    openDrawer,
    closeDrawer,
    toggleMessages,
    closeMessages,
    toggleUserMenu,
    closeUserMenu,
    palette_open,
    openPalette,
    closePalette,
    togglePalette,
    notification_open,
    toggleNotification,
    closeNotification,
    side_open,
    openSide,
    closeSide,
    toggleSide,
    side_collapsed,
    toggleSideCollapsed,
    composer_prefill,
    composer_prefill_permission,
    userMenuStyle
  }
})
