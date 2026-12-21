// @vitest-environment happy-dom
/**
 * 本文件用途：登录 / 认证路径纯 Vue 渲染与交互门禁（2026-12）。
 * 覆盖：
 *   1. AuthFieldHost：label/for、aria-invalid/aria-describedby、错误文案、v-model、密码切换、倒计时发送按钮；
 *   2. AuthSubmitHost：submit 类型、loading 保持可读且 aria-busy、显式禁用仍可读；
 *   3. AuthTitleHost：标题文本与装饰性 aria-hidden；
 *   4. BirthdayPickerHost：最晚 8 年边界、禁用日不可选、选择/清除 emit；
 *   5. LoginHeroHost：真实产品事实文案与统计数字；
 *   6. Login.vue 整页挂载：纯 Vue 渲染，不出现 [data-react-island] / .vb-beui。
 */
import { createApp, defineComponent, h, nextTick, reactive, type App, type VNode } from 'vue'
import { createPinia } from 'pinia'
import { createMemoryHistory, createRouter, RouterView, type Router } from 'vue-router'
import { afterEach, describe, expect, it, vi } from 'vitest'

vi.mock('@/stores/auth', () => ({
  useAuthStore: () => ({
    isAuthenticated: false,
    checkSession: vi.fn(async () => false),
    login: vi.fn(),
    register: vi.fn(),
    resetPassword: vi.fn(),
    sendCode: vi.fn(),
    loginByDeviceToken: vi.fn()
  })
}))
vi.mock('@/api/request', () => ({
  CSRF_HEADER: 'X-Verbot-CSRF',
  CSRF_HEADER_VALUE: '1',
  notifyUnauthorized: vi.fn()
}))
vi.mock('@/api/auth', () => ({
  pollDeviceToken: vi.fn(),
  requestDeviceCode: vi.fn()
}))

import AuthFieldHost from '@/components/auth/AuthFieldHost.vue'
import AuthSubmitHost from '@/components/auth/AuthSubmitHost.vue'
import AuthTitleHost from '@/components/auth/AuthTitleHost.vue'
import BirthdayPickerHost from '@/components/auth/BirthdayPickerHost.vue'
import LoginHeroHost from '@/components/auth/LoginHeroHost.vue'
import Login from '@/views/Login.vue'
import { birthday_bounds } from '@/components/auth/birthday'

const mounted: { app: App; root: HTMLElement }[] = []

function mount_render(render: () => VNode): HTMLElement {
  const root = document.createElement('div')
  document.body.appendChild(root)
  const app = createApp(defineComponent({ setup: () => render }))
  app.mount(root)
  mounted.push({ app, root })
  return root
}

afterEach(() => {
  for (const { app, root } of mounted.splice(0)) {
    app.unmount()
    root.remove()
  }
  document.body.replaceChildren()
})

describe('AuthFieldHost · 纯 Vue 字段', () => {
  it('label/for、v-model、错误态 aria、密码可见切换', async () => {
    const state = reactive({ value: '', error: '', revealed: false, right_clicks: 0 })
    const root = mount_render(() =>
      h(AuthFieldHost, {
        id: 'lp_pwd',
        label: '登录密码',
        icon: 'lock',
        modelValue: state.value,
        error: state.error,
        type: state.revealed ? 'text' : 'password',
        right: 'password',
        revealed: state.revealed,
        'onUpdate:modelValue': (value: string) => {
          state.value = value
        },
        'onRight-click': () => {
          state.right_clicks += 1
          state.revealed = !state.revealed
        }
      })
    )

    const label = root.querySelector('label[for="lp_pwd"]')
    expect(label?.textContent).toBe('登录密码')
    const input = root.querySelector('#lp_pwd') as HTMLInputElement
    expect(input.type).toBe('password')
    expect(input.getAttribute('aria-invalid')).toBeNull()

    input.value = 'secret-123'
    input.dispatchEvent(new Event('input'))
    await nextTick()
    expect(state.value).toBe('secret-123')

    state.error = '请输入密码'
    await nextTick()
    expect(input.getAttribute('aria-invalid')).toBe('true')
    expect(input.getAttribute('aria-describedby')).toBe('lp_pwd-error')
    const alert = root.querySelector('[role="alert"]')
    expect(alert?.textContent?.trim()).toBe('请输入密码')
    expect(alert?.id).toBe('lp_pwd-error')

    const eye = root.querySelector('.auth-field__eye') as HTMLButtonElement
    expect(eye.getAttribute('aria-label')).toBe('显示密码')
    expect(eye.getAttribute('aria-pressed')).toBe('false')
    eye.click()
    await nextTick()
    expect(state.right_clicks).toBe(1)
    expect(state.revealed).toBe(true)
    expect(input.type).toBe('text')
    expect(eye.getAttribute('aria-label')).toBe('隐藏密码')
    expect(eye.getAttribute('aria-pressed')).toBe('true')
  })

  it('发送验证码：倒计时禁用且成功勾与发送按钮并存', () => {
    const root = mount_render(() =>
      h(AuthFieldHost, {
        id: 'lp_phone',
        label: '手机号',
        icon: 'phone',
        type: 'tel',
        right: 'send',
        modelValue: '13800138000',
        success: true,
        send_seconds: 59,
        send_disabled: true
      })
    )
    const send = root.querySelector('.auth-field__send') as HTMLButtonElement
    expect(send.disabled).toBe(true)
    expect(send.textContent?.replace(/\s+/g, '')).toBe('59s')
    expect(root.querySelector('.auth-field__check')).not.toBeNull()
    expect((root.querySelector('#lp_phone') as HTMLInputElement).getAttribute('aria-invalid')).toBeNull()
  })
})

describe('AuthSubmitHost · 纯 Vue 提交按钮', () => {
  it('submit 类型、loading 语义、显式禁用仍可读', async () => {
    const state = reactive<{ state: 'idle' | 'loading' | 'success' | 'error'; disabled: boolean }>({
      state: 'idle',
      disabled: false
    })
    const root = mount_render(() =>
      h(AuthSubmitHost, {
        label: '登录控制台',
        state: state.state,
        loading_text: '登录中…',
        disabled: state.disabled
      })
    )
    const button = root.querySelector('button') as HTMLButtonElement
    expect(button.type).toBe('submit')
    expect(button.disabled).toBe(false)
    expect(button.textContent?.trim()).toBe('登录控制台')

    state.state = 'loading'
    await vi.waitFor(() => expect(button.textContent?.trim()).toBe('登录中…'))
    expect(button.disabled).toBe(true)
    expect(button.getAttribute('aria-busy')).toBe('true')

    state.state = 'idle'
    state.disabled = true
    await vi.waitFor(() => expect(button.textContent?.trim()).toBe('登录控制台'))
    expect(button.disabled).toBe(true)
    expect(button.getAttribute('aria-busy')).not.toBe('true')
  })
})

describe('AuthTitleHost · 纯 Vue 标题', () => {
  it('渲染标题文本且视觉层不参与读屏', () => {
    const root = mount_render(() => h(AuthTitleHost, { text: '欢迎回来' }))
    const visual = root.querySelector('.auth-title')
    expect(visual?.getAttribute('aria-hidden')).toBe('true')
    expect(visual?.textContent?.trim()).toBe('欢迎回来')
  })
})

describe('BirthdayPickerHost · 纯 Vue 生日选择', () => {
  it('打开定位到最晚可选月，禁用边界外日期，选择/清除 emit 字符串', async () => {
    const state = reactive({ value: '' })
    const root = mount_render(() =>
      h(BirthdayPickerHost, {
        modelValue: state.value,
        'onUpdate:modelValue': (value: string) => {
          state.value = value
        }
      })
    )
    const trigger = root.querySelector('.birthday__trigger') as HTMLButtonElement
    expect(trigger.textContent?.trim()).toBe('选择生日（可选）')
    trigger.click()
    await nextTick()
    const panel = root.querySelector('[role="dialog"]')
    expect(panel).not.toBeNull()
    const bounds = birthday_bounds()
    const max_parts = bounds.max.split('-')
    const header = panel?.querySelector('.birthday__view')?.textContent?.replace(/\s+/g, ' ').trim()
    expect(header).toBe(`${Number(max_parts[0])} 年 ${Number(max_parts[1])} 月`)

    const day_buttons = Array.from(panel!.querySelectorAll('.birthday__day')) as HTMLButtonElement[]
    expect(day_buttons.length).toBe(42)
    expect(day_buttons.some((b) => b.disabled)).toBe(true)
    const pick = day_buttons.filter((b) => !b.disabled).pop()
    expect(pick?.getAttribute('aria-label')).toBe(bounds.max)
    pick!.click()
    await nextTick()
    expect(state.value).toBe(bounds.max)
    expect(root.querySelector('[role="dialog"]')).toBeNull()
    expect(trigger.textContent?.trim()).toBe(bounds.max)

    trigger.click()
    await nextTick()
    const clear = root.querySelector('.birthday__clear') as HTMLButtonElement
    expect(clear).not.toBeNull()
    clear.click()
    await nextTick()
    expect(state.value).toBe('')
    expect(root.querySelector('[role="dialog"]')).toBeNull()
  })
})

describe('LoginHeroHost · 纯 Vue 品牌侧栏', () => {
  it('展示真实产品事实与统计数字', () => {
    const root = mount_render(() => h(LoginHeroHost))
    const hero = root.querySelector('[data-login-hero]')
    expect(hero).not.toBeNull()
    expect(hero?.textContent).toContain('Verbot · 本地 Agent 工作台')
    expect(hero?.textContent).toContain('描述目标，拆解步骤，调用工具')
    expect(hero?.querySelectorAll('.auth-hero__stat').length).toBe(3)
    expect(hero?.textContent).toContain('验证码重发间隔')
  })
})

describe('Login.vue · 整页纯 Vue 渲染', () => {
  it('挂载后不出现 React 岛 / beUI 容器，可切到注册并打开生日面板', async () => {
    // happy-dom 环境下 Node 24 未提供 localStorage，这里给 useUiStore 一个内存桩
    const memory = new Map<string, string>()
    vi.stubGlobal('localStorage', {
      getItem: (key: string) => memory.get(key) ?? null,
      setItem: (key: string, value: string) => {
        memory.set(key, String(value))
      },
      removeItem: (key: string) => {
        memory.delete(key)
      },
      clear: () => memory.clear()
    })
    const pinia = createPinia()
    const router: Router = createRouter({
      history: createMemoryHistory(),
      routes: [
        { path: '/login', name: 'login', component: Login },
        { path: '/', name: 'dashboard', component: { template: '<div />' } }
      ]
    })
    await router.push('/login')
    await router.isReady()
    const root = document.createElement('div')
    document.body.appendChild(root)
    const app = createApp({ render: () => h(RouterView) })
    app.use(pinia)
    app.use(router)
    app.mount(root)
    mounted.push({ app, root })
    await vi.waitFor(() => expect(root.querySelector('.login-page')).not.toBeNull())

    expect(root.querySelector('[data-react-island]')).toBeNull()
    expect(root.querySelector('.vb-beui')).toBeNull()
    expect(root.querySelector('label[for="lp_user"]')?.textContent).toBe('用户名 / 手机号 / 邮箱')
    expect((root.querySelector('#lp_pwd') as HTMLInputElement).type).toBe('password')
    expect(root.querySelectorAll('.lp-tab').length).toBe(4)

    const register_tab = Array.from(root.querySelectorAll('.lp-tab')).find(
      (el) => el.textContent?.trim() === '注册'
    ) as HTMLButtonElement
    register_tab.click()
    await vi.waitFor(() => expect(root.querySelector('.birthday__trigger')).not.toBeNull())
    const trigger = root.querySelector('.birthday__trigger') as HTMLButtonElement
    trigger.click()
    await nextTick()
    expect(root.querySelector('.birthday__panel')).not.toBeNull()
    expect(root.querySelectorAll('.birthday__day').length).toBe(42)
  })
})
