/**
 * 本文件用途：前端应用入口（装配 Pinia / Router / Element Plus 与全局副作用）。
 * 依据契约：
 *   - scaffold_spec.md 第 1 节   —— 前端 :5175；HTTP 只访问 Java :8082、WebSocket 只连 Python :8000
 *   - contracts/ws/events.md    —— 第 6 节「重连后全量恢复」
 *   - scaffold_spec.md 第 4 节   —— 401 / 40101 统一跳登录
 * 主要责任：安装插件、注入未授权跳转回调、注入 WebSocket 全量恢复回调、恢复本地登录会话。
 */
import { createApp } from 'vue'

import App from './App.vue'
import { pinia } from './stores/pinia'
import router from './router'
import { registerInteractionDirectives } from './directives/interaction'
import { wsClient, recoverRealtimeState } from './ws/client'
import { setUnauthorizedHandler } from './api/request'
import { alert_session_expired, push_alert } from './ui/message'
import { check_desktop_update, install_desktop_update } from './api/updater'
import { is_tauri_runtime } from './api/tauri'
import { install_frontend_crash_reporter } from './utils/crashReporter'
import { bind_desktop_notify_activation } from './composables/useDesktopNotify'
import { useAgentStore } from './stores/agent'
import { useAuthStore } from './stores/auth'
import { useUiStore } from './stores/ui'
import './styles/fonts.css'
import './styles/index.css'
import './styles/theme.css'
import './styles/interactions.css'
import './styles/motion.css'
import './styles/effects.css'

/* Element Plus 按需样式：ElMessageBox 为函数式组件，需显式引入其样式
   （普通 <el-*> 组件与 ElMessage 由 unplugin 解析器按需注入样式） */
import 'element-plus/es/components/message-box/style/css'

const app = createApp(App)

/* 前端崩溃上报：window error / unhandledrejection / Vue errorHandler → Java 脱敏收集 */
install_frontend_crash_reporter(app)

app.use(pinia)
app.use(router)

/* 点击/指针反馈指令：v-ripple / v-magnetic / v-tilt / v-glow / v-press */
registerInteractionDirectives(app as unknown as Parameters<typeof registerInteractionDirectives>[0])

/* 401 / 40101（未登录或 Token 失效）统一跳登录页，并保留回跳地址 */
setUnauthorizedHandler(() => {
  const current = router.currentRoute.value
  if (current.name === 'login') return
  alert_session_expired()
  void router.replace({ name: 'login', query: { redirect: current.fullPath } })
})

/* 全局产品提示宿主：右上角 beUI Alert，覆盖登录页与所有业务路由 */
void import('./react/ui/mountAlertHost')

/* 智能体运行状态：右下角 beUI AnimatedToastStack，订阅真实 agent_status */
void import('./react/ui/mountAgentStatusToasts')

/* WebSocket 重连成功后的全量恢复：GET /api/v1/agents/status（events.md 第 6 节） */
wsClient.setFullRestoreHandler(async () => {
  await useAgentStore().fetchRealtimeStatus()
})

/*
 * K2-TAURI（AA-17）：系统通知点击 → 深链 /tasks/{task_id}。
 * 浏览器直开无 __TAURI__，订阅函数内部 no-op；无 task_id 的点击只由 Rust 打开主窗。
 */
bind_desktop_notify_activation(router)

/*
 * V2-A3：重连/可见性恢复/缺口/手动重试时的权威数据恢复。
 * 只读合并消息、步骤、计划确认、待审批与 run 终态；不调用任何写接口。
 * 失败由 wsClient 置「同步失败」并在顶栏状态条提供重试，不静默清空。
 */
wsClient.setRealtimeRecoveryHandler(recoverRealtimeState)

/* 会话恢复：本地存在 Token 时校验有效性并建立实时连接 */
void useAuthStore().restoreSession()

/* 主题：在挂载前把已持久化的主题应用到 <html data-theme>，避免首屏闪烁 */
useUiStore()

app.mount('#app')

/* 桌面端自动更新检查：仅在 Tauri 运行时、且发布构建注入了 updater 配置时生效；失败静默 */
if (is_tauri_runtime()) {
  void check_desktop_update().then((info) => {
    if (!info) return
    push_alert({
      kind: 'info',
      title: `发现新版本 ${info.version}`,
      description: '更新包已通过签名校验；点击下载并安装，完成后应用会自动重启。',
      duration: 0,
      action: {
        label: '下载并安装',
        run: () => {
          void install_desktop_update()
        }
      }
    })
  })
}