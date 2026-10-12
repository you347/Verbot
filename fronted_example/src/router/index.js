import { createRouter, createWebHashHistory } from 'vue-router'

const routes = [
  { path: '/login', name: 'login', component: () => import('../views/LoginView.vue'), meta: { bare: true } },
  {
    path: '/',
    component: () => import('../views/ShellView.vue'),
    children: [
      { path: '', redirect: '/workbench' },
      { path: 'workbench', name: 'workbench', component: () => import('../views/WorkbenchView.vue'), meta: { title: '任务' } },
      { path: 'agents', name: 'agents', component: () => import('../views/AgentsView.vue'), meta: { title: '智能体管理' } },
      { path: 'outputs', name: 'outputs', component: () => import('../views/OutputsView.vue'), meta: { title: '产出' } },
      { path: 'skills', name: 'skills', component: () => import('../views/SkillsView.vue'), meta: { title: 'Skill' } },
      { path: 'memory', name: 'memory', component: () => import('../views/MemoryView.vue'), meta: { title: '全局记忆' } },
      { path: 'profile', name: 'profile', component: () => import('../views/ProfileView.vue'), meta: { title: '个人中心' } },
      { path: 'help', name: 'help', component: () => import('../views/HelpView.vue'), meta: { title: '帮助' } }
    ]
  }
]

export default createRouter({
  history: createWebHashHistory(),
  routes
})
