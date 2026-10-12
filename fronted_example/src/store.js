import { reactive, readonly } from 'vue'

// 全局 UI 状态（主题、弹层）。接后端后业务数据走 pinia 或 api 层替换。
const state = reactive({
  theme: localStorage.getItem('verbot-theme') || 'dark',
  newTaskOpen: false,      // 新建任务弹窗（居中）
  drawerAgentId: null,     // Agent 详情抽屉（右侧滑出）
  messageOpen: false       // 消息中心（顶部下拉面板）
})

export function useStore() {
  const setTheme = t => {
    state.theme = t
    localStorage.setItem('verbot-theme', t)
    document.documentElement.dataset.theme = t
  }
  const toggleTheme = () => setTheme(state.theme === 'dark' ? 'light' : 'dark')

  const openNewTask = () => { state.newTaskOpen = true }
  const closeNewTask = () => { state.newTaskOpen = false }

  const openDrawer = agentId => { state.drawerAgentId = agentId }
  const closeDrawer = () => { state.drawerAgentId = null }

  const toggleMessages = () => { state.messageOpen = !state.messageOpen }
  const closeMessages = () => { state.messageOpen = false }

  return {
    state: readonly(state),
    setTheme, toggleTheme,
    openNewTask, closeNewTask,
    openDrawer, closeDrawer,
    toggleMessages, closeMessages
  }
}

// 初始化主题
document.documentElement.dataset.theme = state.theme
