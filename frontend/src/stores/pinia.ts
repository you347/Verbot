/**
 * 全局唯一的 Pinia 实例。
 *
 * 主应用与 React 区域里的 Vue 岛必须共用同一份 store 状态（任务、事件 Trace、Job 等），
 * 所以从 main.ts 抽到这里，VueIsland 挂载时 `app.use(pinia)` 即可，不另建实例。
 */
import { createPinia } from 'pinia'

export const pinia = createPinia()
