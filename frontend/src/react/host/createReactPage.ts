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
      return () => h(ReactIsland, { module: loader, class: 'vbr-host' })
    }
  })
}
