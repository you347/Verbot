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

const THEME_KEY = 'verbot-theme'

export type Theme = 'dark' | 'light'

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
  const user_menu_anchor = ref<UserMenuAnchor | null>(null)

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

  return {
    theme,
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
    userMenuStyle
  }
})