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
        meta: { title: '工作台' }
      },
      {
        path: 'agents',
        name: 'agents',
        component: () => import('@/views/Agents.vue'),
        meta: { title: '智能体管理' }
      },
      {
        path: 'agents/:agent_id',
        name: 'agent_detail',
        component: () => import('@/views/Agents.vue'),
        meta: { title: '智能体详情' }
      },
      {
        path: 'tasks',
        name: 'tasks',
        component: () => import('@/views/Tasks.vue'),
        meta: { title: '任务中心' }
      },
      {
        path: 'tasks/:task_id',
        name: 'task_detail',
        component: () => import('@/views/Tasks.vue'),
        meta: { title: '任务详情' }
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
    // 已登录不再展示登录页
    return { name: 'dashboard' }
  }
  return true
})

router.afterEach((to) => {
  const title = to.meta.title as string | undefined
  document.title = title ? `${title} · ${APP_TITLE}` : APP_TITLE
})

export default router