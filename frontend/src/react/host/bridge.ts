/**
 * Vue → React 能力桥。
 *
 * 迁移期 React 页面还在 Vue 外壳里跑，少数动作（新建任务、路由跳转、主题切换）
 * 归 Pinia / vue-router 管。与其让 React 反向依赖 Vue，不如在这里登记一份显式契约：
 *   - 由 Vue 侧（AppLayout）在启动时 install 一次；
 *   - React 侧只调用这里的函数，拿不到时明确降级，不静默吞掉。
 *
 * 外壳整体换成 React 后，删掉这个文件与它的 install 调用即可，页面代码不用动。
 */
export interface VerbotBridge {
  /** 带着预填文本新建任务并跳回工作台 */
  open_new_task_with_prefill?: (text: string) => void
  /** 应用内跳转（保留 SPA 行为，不做整页刷新） */
  navigate?: (path: string) => void
  /** 当前主题（dark / light），用于非 Tailwind 组件的内联判断 */
  theme?: () => 'dark' | 'light'
}

let current: VerbotBridge = {}

export function install_verbot_bridge(next: VerbotBridge): void {
  current = next
}

export function verbot_bridge(): VerbotBridge {
  return current
}
