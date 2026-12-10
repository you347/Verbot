import { computed, type ComputedRef } from 'vue'

import { useUiStore } from '@/stores/ui'

/**
 * 六个 Libraries.dev effect 的主题桥。
 *
 * 项目用 `<html data-theme="dark|light">`，而包里的 `theme="auto"` 只跟随
 * `prefers-color-scheme`；因此所有岛屿必须显式传这里解析出的值。
 */
export function useEffectTheme(): ComputedRef<'dark' | 'light'> {
  const ui = useUiStore()
  return computed<'dark' | 'light'>(() => (ui.theme === 'light' ? 'light' : 'dark'))
}
