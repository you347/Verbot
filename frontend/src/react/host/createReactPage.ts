/**
 * React 页面宿主工厂。
 *
 * 迁移期的路由写法：
 *   component: createReactPage(() => import('@/react/pages/Tools'))
 *
 * 返回的仍是一个 Vue 组件（包一层 ReactIsland），所以 vue-router / AppLayout
 * 完全感知不到差异；页面本体是纯 React。等外壳整体换成 React 时，
 * 把这类路由换成 React Router 的 element 即可，页面文件不用改。
 */
import type { ComponentType } from 'react'
import { defineComponent, h } from 'vue'
import ReactIsland from '@/components/react/ReactIsland.vue'
// React 页面不经过 BeUISurface，但同样依赖 Tailwind 工具类与 Verbot 令牌映射，
// 所以样式入口必须由宿主自己 import（Vite 会把它拆成按需加载的 CSS chunk）。
import '@/styles/beui.css'

export function createReactPage(loader: () => Promise<{ default: ComponentType }>) {
  return defineComponent({
    name: 'VerbotReactPage',
    setup() {
      // 页面根不套 .vb-beui：这些页面用的是 Verbot 令牌（--accent / --border），
      // beUI 的 .vb-beui 会覆盖同名变量。页面里若出现 beUI 组件（如 toast），
      // 由该组件自己的 BeUISurface 提供作用域。
      return () => h(ReactIsland, { module: loader, class: 'vbr-host' })
    }
  })
}
