/**
 * 本文件用途：Vue Router 路由表与登录守卫。
 * 依据契约：
 *   - scaffold_spec.md 第 9 节 —— 前端页面清单（登录 + 10 个功能页 + 桌面语音助手页）
 *   - scaffold_spec.md 第 3 节 —— API 路径段一律 snake_case（路由路径同步采用 snake_case）
 * 主要责任：
 *   1. 定义 AppLayout 下的业务路由与登录页独立路由；
 *   2. 未登录访问受保护页面时重定向至 /login，并在 query 中保留 redirect；
 *   3. 已登录访问 /login 时回退到工作台。
 * 说明：凭据在 HttpOnly Cookie 中，JS 无法同步读取；守卫在首次进入时等待
 *       auth store 完成一次会话恢复（GET /users/profile + 静默刷新），再决定放行或跳登录。
 */
import { createRouter, createWebHistory, type RouteRecordRaw } from 'vue-router'
import { pinia } from '@/stores/pinia'
import { useAuthStore } from '@/stores/auth'
import { parse_task_deep_link } from '@/api/desktop'
import { listProjects } from '@/api/projects'
import { complete_onboarding, is_onboarding_completed } from '@/utils/onboarding'
import AppLayout from '@/components/AppLayout.vue'

/** 应用标题后缀 */
const APP_TITLE = 'Verbot 沃博特'

const routes: RouteRecordRaw[] = [
  {
    path: '/',
    component: AppLayout,
    // 根路径默认进入工作台
    redirect: '/dashboard',
    // 该分支下列所有页面均需登录（子路由 meta 会与父级合并）
    meta: { requiresAuth: true },
    children: [
      {
        path: 'dashboard',
        name: 'dashboard',
        component: () => import('@/views/Dashboard.vue'),
        meta: { title: '任务栏' }
      },
      {
        // Wave 1 Lane A「需要我」聚合页：待你回答 / 待恢复 / 计划确认 / 工具审批 / 澄清，
        // 数据全部来自任务列表与既有实时 slice，不造 fixture。
        path: 'needs-me',
        name: 'needs_me',
        component: () => import('@/views/NeedsMe.vue'),
        meta: { title: '需要我' }
      },
      {
        // 插件市场（2026-12-12）：插件 / 技能 / MCP 统一入口，侧栏位于「搜索」下方。
        path: 'marketplace',
        name: 'marketplace',
        component: () => import('@/views/Marketplace.vue'),
        meta: { title: '插件市场' }
      },
      {
        path: 'agents',
        name: 'agents',
        component: () => import('@/views/Agents.vue'),
        meta: { title: '智能体管理' }
      },
      {
        // 设置页（P3）：左侧分组导航 + 右侧内容；旧路由统一重定向到子路由。
        path: 'settings',
        component: () => import('@/components/settings/SettingsShell.vue'),
        redirect: { name: 'settings_account' },
        meta: { title: '设置' },
        children: [
          {
            path: 'account',
            name: 'settings_account',
            component: () => import('@/views/Profile.vue'),
            meta: { title: '账号与安全' }
          },
          {
            path: 'appearance',
            name: 'settings_appearance',
            component: () => import('@/views/settings/AppearanceSettings.vue'),
            meta: { title: '外观与字体' }
          },
          {
            path: 'models',
            name: 'settings_models',
            // React 重构页：src/react/pages/Models.tsx
            component: () =>
              import('@/react/host/createReactPage').then((m) =>
                m.createReactPage(() => import('@/react/pages/Models'))
              ),
            meta: { title: '模型与思考' }
          },
          {
            path: 'tools',
            name: 'settings_tools',
            // React 重构样板页：页面本体在 src/react/pages/Tools.tsx
            component: () =>
              import('@/react/host/createReactPage').then((m) =>
                m.createReactPage(() => import('@/react/pages/Tools'))
              ),
            meta: { title: '工具中心' }
          },
          {
            // MCP 与集成（2026-12-11）：全局服务器管理 + Agent 勾选绑定。
            path: 'mcp',
            name: 'settings_mcp',
            component: () => import('@/views/settings/McpSettings.vue'),
            meta: { title: 'MCP 与集成' }
          },
          {
            path: 'skills',
            name: 'settings_skills',
            component: () => import('@/views/Skills.vue'),
            meta: { title: '技能中心' }
          },
          {
            path: 'memory',
            name: 'settings_memory',
            component: () => import('@/views/Memory.vue'),
            meta: { title: '记忆管理' }
          },
          {
            path: 'usage',
            name: 'settings_usage',
            component: () => import('@/views/Usage.vue'),
            meta: { title: '用量与成本' }
          },
          {
            path: 'voice',
            name: 'settings_voice',
            component: () => import('@/views/Voice.vue'),
            meta: { title: '语音助手' }
          },
          {
            path: 'help',
            name: 'settings_help',
            // React 重构页：src/react/pages/Help.tsx
            component: () =>
              import('@/react/host/createReactPage').then((m) =>
                m.createReactPage(() => import('@/react/pages/Help'))
              ),
            meta: { title: '帮助与关于' }
          }
        ]
      },
      {
        // 模型管理已收进设置页（P3），旧入口保留重定向。
        path: 'models',
        name: 'models',
        redirect: { name: 'settings_models' }
      },
      {
        path: 'agents/:agent_id',
        name: 'agent_detail',
        component: () => import('@/views/Agents.vue'),
        meta: { title: '智能体详情' }
      },
      {
        // 会话聊天页（P4.5）：侧栏历史的唯一入口，一个 session = 一个聊天区。
        // 复用工作台三栏布局（Dashboard），由路由参数决定打开哪个会话。
        path: 'chat/:session_id',
        name: 'chat_session',
        component: () => import('@/views/Dashboard.vue'),
        meta: { title: '会话' }
      },
      {
        // 任务中心列表已下线：列表由侧栏按 session 聚合（AppSidebar）。
        // - /tasks?new=1（侧栏「新建任务」）→ 工作台新会话态
        // - /tasks（命令面板等旧入口）→ 工作台当前会话
        path: 'tasks',
        redirect: (to) =>
          to.query.new != null
            ? { name: 'dashboard', query: { new: '1' } }
            : { name: 'dashboard' }
      },
      {
        // 显式别名，避免把 "new" 当成 task_id；同样落到工作台新会话
        path: 'tasks/new',
        redirect: { name: 'dashboard', query: { new: '1' } }
      },
      {
        // 任务详情整页与右侧抽屉均已下线：所有对话集中在会话页（/chat/:session_id）。
        // 旧链接 /tasks/:id 与 { name:'task_detail' } 一律重定向到工作台并带 ?task=，
        // 由 Dashboard 选中该任务所属会话后归一到 /chat/:session_id（?task= 仅做任务定位）。
        // 保留 name 以兼容仍按命名路由跳转的入口（Voice / 命令面板等），不复活整页。
        path: 'tasks/:task_id',
        name: 'task_detail',
        redirect: (to) => ({ name: 'dashboard', query: { task: String(to.params.task_id) } })
      },
      {
        // K2-TAURI（AA-17）：系统通知/OS 深链统一入口。
        // 接受 ?url=/tasks/12、?url=verbot://tasks/12、?task=12、?task_id=12，
        // 解析成功复用 task_detail 的旧链接归一（→ 工作台 ?task=），失败回工作台。
        path: 'deeplink',
        name: 'deeplink',
        redirect: (to) => {
          const raw = to.query.url ?? to.query.task ?? to.query.task_id
          const parsed = parse_task_deep_link(raw)
          return parsed
            ? { name: 'task_detail', params: { task_id: parsed.task_id } }
            : { name: 'dashboard' }
        }
      },
      {
        path: 'messages',
        name: 'messages',
        component: () => import('@/views/Messages.vue'),
        meta: { title: '消息中心' }
      },
      {
        path: 'outputs',
        name: 'outputs',
        component: () => import('@/views/Outputs.vue'),
        meta: { title: '产出管理' }
      },
      {
        path: 'reports',
        name: 'reports',
        component: () => import('@/views/Reports.vue'),
        meta: { title: '工作简报' }
      },
      {
        path: 'usage',
        name: 'usage',
        redirect: { name: 'settings_usage' }
      },
      {
        path: 'schedules',
        name: 'schedules',
        component: () => import('@/views/Schedules.vue'),
        meta: { title: '定时任务' }
      },
      {
        // K-F：自主中心（目标 / 待审核提案 / Outbox / 策略与 DND / 暂停全部）
        path: 'autonomy',
        name: 'autonomy',
        component: () => import('@/views/Autonomy.vue'),
        meta: { title: '自主中心' }
      },
      {
        path: 'tools',
        name: 'tools',
        redirect: { name: 'settings_tools' }
      },
      {
        path: 'skills',
        name: 'skills',
        redirect: { name: 'settings_skills' }
      },
      {
        path: 'memory',
        name: 'memory',
        redirect: { name: 'settings_memory' }
      },
      {
        path: 'search',
        name: 'search',
        component: () => import('@/views/Search.vue'),
        meta: { title: '全局搜索' }
      },
      {
        path: 'profile',
        name: 'profile',
        redirect: { name: 'settings_account' }
      },
      {
        // 设备码登录闭环：网页端确认授权（需登录，未登录由守卫带 redirect 回来）
        path: 'device/authorize',
        name: 'device_authorize',
        component: () => import('@/views/DeviceAuthorize.vue'),
        meta: { title: '设备授权' }
      },
      {
        path: 'help',
        name: 'help',
        redirect: { name: 'settings_help' }
      },
      {
        path: 'voice',
        name: 'voice',
        redirect: { name: 'settings_voice' }
      }
    ]
  },
  {
    path: '/login',
    name: 'login',
    component: () => import('@/views/Login.vue'),
    // 登录页无需鉴权（登录 / 注册 / 找回密码三 Tab）
    meta: { requiresAuth: false, title: '登录' }
  },
  {
    // P2-A 首次使用引导：独立整页（不挂 AppLayout），完成后进入工作台
    path: '/welcome',
    name: 'welcome',
    component: () => import('@/views/Welcome.vue'),
    meta: { requiresAuth: true, title: '欢迎使用' }
  },
  {
    // 独立预览页（右栏「在外部打开」）：不挂 AppLayout，供 window.open / Tauri 独立窗口加载。
    path: '/preview',
    name: 'preview',
    component: () => import('@/views/PreviewWindow.vue'),
    meta: { requiresAuth: true, title: '预览' }
  },
  {
    // Tauri 桌面浮窗专用入口（P4 / PET-2）：不挂 AppLayout，透明背景
    path: '/pet',
    name: 'pet',
    component: () => import('@/views/PetWindow.vue'),
    meta: { requiresAuth: true, title: '悬浮助手' }
  },
  {
    // beUI 组件廊（React 岛）：验证内置组件在 Verbot 主题下可用。
    // 不挂 AppLayout，避免 Vue 全局样式干扰 React 组件测量。
    path: '/beui',
    name: 'beui',
    component: () => import('@/views/BeUIGallery.vue'),
    meta: { requiresAuth: false, title: 'beUI 组件库' }
  },
  {
    // 兜底：未匹配路径回工作台
    path: '/:pathMatch(.*)*',
    redirect: '/dashboard'
  }
]

const router = createRouter({
  history: createWebHistory(import.meta.env.BASE_URL),
  routes
})

/**
 * 老用户已有非 inbox 工作区时补记引导完成并返回其项目 ID。
 * 引导完成标记只存 localStorage，WebView2 数据目录重置/清缓存会丢失；
 * 只要账号下已有工作区，就视为已配置过，避免重复进入首次引导。
 */
let workspace_probe: Promise<number | null> | null = null
async function existing_workspace_id(): Promise<number | null> {
  if (!workspace_probe) {
    workspace_probe = listProjects()
      .then((list) => list.find((p) => !p.is_inbox && !p.archived)?.id ?? null)
      .catch(() => null)
  }
  return workspace_probe
}

router.beforeEach(async (to) => {
  // meta.requiresAuth 缺省视为需要登录（子路由继承父级 meta）
  const requiresAuth = to.meta.requiresAuth !== false
  const auth = useAuthStore(pinia)
  if (!auth.session_restored) {
    await auth.restoreSession()
  }
  const token = auth.isAuthenticated

  if (requiresAuth && !token) {
    return { name: 'login', query: { redirect: to.fullPath } }
  }
  // 老用户自动补记引导完成：localStorage 丢失（清缓存/WebView2 数据重置）后不重复弹首次引导
  if (
    token &&
    !is_onboarding_completed() &&
    !to.path.startsWith('/settings') &&
    !['pet', 'preview', 'beui'].includes(String(to.name ?? ''))
  ) {
    const existing_id = await existing_workspace_id()
    if (existing_id != null) {
      complete_onboarding({ default_permission: 'workspace_write', project_id: existing_id })
    }
  }
  if (to.name === 'login' && token) {
    // 已登录不再展示登录页；尊重 redirect（pet webview 需回 /pet 而非被塞主界面），
    // 仅接受同源路径，拒协议相对 '//host' 防开放重定向。
    const redirect = to.query.redirect
    if (typeof redirect === 'string' && redirect.startsWith('/') && !redirect.startsWith('//')) {
      return redirect
    }
    if (!is_onboarding_completed()) return { name: 'welcome' }
    return { name: 'dashboard' }
  }
  // P2-A 首次使用引导：未完成时进入工作台前先走引导；模型设置等设置页与独立窗口放行
  if (
    requiresAuth &&
    token &&
    to.name !== 'welcome' &&
    !is_onboarding_completed() &&
    !to.path.startsWith('/settings') &&
    !['pet', 'preview', 'beui'].includes(String(to.name ?? ''))
  ) {
    return { name: 'welcome' }
  }
  return true
})

router.afterEach((to) => {
  const title = to.meta.title as string | undefined
  document.title = title ? `${title} · ${APP_TITLE}` : APP_TITLE
})

/**
 * 懒加载 chunk 失效兜底：前端每次重建都会换掉带哈希的资源文件，
 * 仍开着旧页面的客户端点击「设置 / 需要我」这类懒加载路由时，
 * 动态 import 会 404，表现为「按钮点了没反应」。
 * 检测到这类错误就整页重载一次，拿到新的 index.html 与资源清单。
 */
const CHUNK_RELOAD_KEY = 'verbot.chunk-reload'

router.onError((error, to) => {
  const message = error instanceof Error ? error.message : String(error)
  const chunk_failed =
    /dynamically imported module|Importing a module script failed|Failed to fetch/i.test(message)
  if (!chunk_failed) return
  try {
    // 同一路径只重载一次，避免资源真的缺失时无限刷新
    if (sessionStorage.getItem(CHUNK_RELOAD_KEY) === to.fullPath) return
    sessionStorage.setItem(CHUNK_RELOAD_KEY, to.fullPath)
  } catch {
    /* 隐私模式拿不到 sessionStorage：直接重载 */
  }
  window.location.assign(to.fullPath)
})

export default router
