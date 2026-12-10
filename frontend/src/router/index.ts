/**
 * 本文件用途：Vue Router 路由表与登录守卫。
 * 依据契约：
 *   - scaffold_spec.md 第 9 节 —— 前端页面清单（登录 + 10 个功能页 + 桌面语音助手页）
 *   - scaffold_spec.md 第 3 节 —— API 路径段一律 snake_case（路由路径同步采用 snake_case）
 * 主要责任：
 *   1. 定义 AppLayout 下的业务路由与登录页独立路由；
 *   2. 未登录访问受保护页面时重定向至 /login，并在 query 中保留 redirect；
 *   3. 已登录访问 /login 时回退到工作台。
 * 说明：守卫直接读取 localStorage 中的 Token（经 api/request 的 getToken），
 *       不依赖 Pinia，避免 router 与 auth store 相互引用形成循环依赖。
 */
import { createRouter, createWebHistory, type RouteRecordRaw } from 'vue-router'
import { getToken } from '@/api/request'
import { parse_task_deep_link } from '@/api/desktop'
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
        path: 'agents',
        name: 'agents',
        component: () => import('@/views/Agents.vue'),
        meta: { title: '智能体管理' }
      },
      {
        // 模型管理（2026-12-10）：一把 Key 可挂多个模型，独立启停；供智能体与输入条选择。
        path: 'models',
        name: 'models',
        component: () => import('@/views/Models.vue'),
        meta: { title: '模型管理' }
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
        // 任务详情整页已下线：所有对话集中在会话页（/chat/:session_id）。
        // 旧链接 /tasks/:id 与 { name:'task_detail' } 一律重定向到工作台并带 ?task=，
        // 由 Dashboard 选中该任务所属会话后归一到 /chat/:session_id?task=（右侧抽屉打开）。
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
        component: () => import('@/views/Usage.vue'),
        meta: { title: '用量与成本' }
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
        component: () => import('@/views/Tools.vue'),
        meta: { title: '工具中心' }
      },
      {
        path: 'skills',
        name: 'skills',
        component: () => import('@/views/Skills.vue'),
        meta: { title: '技能中心' }
      },
      {
        path: 'memory',
        name: 'memory',
        component: () => import('@/views/Memory.vue'),
        meta: { title: '记忆管理' }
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
        component: () => import('@/views/Profile.vue'),
        meta: { title: '个人中心' }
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
        component: () => import('@/views/Help.vue'),
        meta: { title: '帮助' }
      },
      {
        path: 'voice',
        name: 'voice',
        component: () => import('@/views/Voice.vue'),
        meta: { title: '桌面语音助手' }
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
    // 兜底：未匹配路径回工作台
    path: '/:pathMatch(.*)*',
    redirect: '/dashboard'
  }
]

const router = createRouter({
  history: createWebHistory(import.meta.env.BASE_URL),
  routes
})

router.beforeEach((to) => {
  // meta.requiresAuth 缺省视为需要登录（子路由继承父级 meta）
  const requiresAuth = to.meta.requiresAuth !== false
  const token = getToken()

  if (requiresAuth && !token) {
    return { name: 'login', query: { redirect: to.fullPath } }
  }
  if (to.name === 'login' && token) {
    // 已登录不再展示登录页；尊重 redirect（pet webview 需回 /pet 而非被塞主界面），
    // 仅接受同源路径，拒协议相对 '//host' 防开放重定向。
    const redirect = to.query.redirect
    if (typeof redirect === 'string' && redirect.startsWith('/') && !redirect.startsWith('//')) {
      return redirect
    }
    return { name: 'dashboard' }
  }
  return true
})

router.afterEach((to) => {
  const title = to.meta.title as string | undefined
  document.title = title ? `${title} · ${APP_TITLE}` : APP_TITLE
})

export default router