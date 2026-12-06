<script setup lang="ts">
/**
 * 本文件用途：登录 / 注册 / 找回密码 / 网页授权登录（设备码）页。
 * 设计基准：分屏结构沿用 VerbotPage/verbot-web/dist/verbot-login.html 的「SKYLINE · 晴空蓝」稿，
 * 外观与主题世界改为与工作台同源的「高指定制」（theme.css 全局令牌）。
 * 依据契约：
 *   - contracts/openapi/java-api.yaml 第二节 auth：登录 password/phone/email；注册 username+password+phone+phone_code；
 *     找回 phone+phone_code+new_password；验证码 6 位/5 分钟、同一 target 60s 不可重发
 *   - contracts/openapi/java-api.yaml 设备授权：/device/code 申请、/device/token 轮询
 * 主要责任：真实认证表单、设备码授权流程编排（申请码 → 网页端登录确认 → 轮询领取 Token）。
 * 注意事项：
 *   1. 本页不再自带设计令牌，颜色 / 圆角 / 字号 / 字体全部取自 theme.css 全局令牌；
 *   2. 深浅主题与工作台同源（stores/ui.ts 的 verbot-theme，写在 :root 的 data-theme 上），
 *      登录页切换主题后进入控制台仍是同一套世界；
 *   3. 页内提示使用设计稿自带 toast；后端错误仍由 request.ts 统一弹出。
 */
import { computed, onBeforeUnmount, onMounted, reactive, ref } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import { useAuthStore } from '@/stores/auth'
import { useUiStore } from '@/stores/ui'
import { getToken } from '@/api/request'
import type { DeviceCodeData, DeviceStatus, VerificationScene } from '@/api/auth'
import { pollDeviceToken, requestDeviceCode } from '@/api/auth'

const route = useRoute()
const router = useRouter()
const auth = useAuthStore()
/** 深浅主题与工作台同源：只读写全局 verbot-theme，登录页不再自成一套 */
const ui = useUiStore()

/* ------------------------------ PET-33 pet 登录态回收 ------------------------------ */
/** 与 PetWindow 同源 duck-typing（withGlobalTauri 的 window.__TAURI__）；浏览器直开恒 null */
interface LoginTauriApi {
  event?: { listen?: (event: string, handler: (e: { payload: unknown }) => void) => Promise<() => void> }
  window?: { getCurrentWindow?: () => { label?: string } }
}
function login_tauri(): LoginTauriApi | null {
  return (window as unknown as { __TAURI__?: LoginTauriApi }).__TAURI__ ?? null
}
/** 仅 Tauri pet 窗口为 true；浏览器 / 主窗口恒 false */
const is_pet = ref(false)
try {
  is_pet.value = login_tauri()?.window?.getCurrentWindow?.()?.label === 'pet'
} catch {
  is_pet.value = false
}
const token_present = ref(Boolean(getToken()))
/** pet 且未登录：渲染紧凑提示卡，不渲染整页登录 UI */
const pet_locked = computed(() => is_pet.value && !token_present.value)

let recover_timer = 0
let unlisten_visible: (() => void) | null = null
let recover_alive = true

function stop_recover_watch(): void {
  if (recover_timer) {
    clearInterval(recover_timer)
    recover_timer = 0
  }
  if (unlisten_visible) {
    unlisten_visible()
    unlisten_visible = null
  }
}

/** token 已存在（主界面登录写入共享 localStorage）→ 回 redirect（pet 为 /pet） */
function recover_if_authed(): void {
  if (!getToken()) return
  token_present.value = true
  stop_recover_watch()
  void redirect_after_auth()
}

/** 页面模式：登录 / 注册 / 找回密码 / 网页授权 */
type PageMode = 'login' | 'register' | 'reset' | 'device'
/** 登录方式 */
type LoginMethod = 'password' | 'phone' | 'email'

const tabs: { value: PageMode; label: string }[] = [
  { value: 'login', label: '登录' },
  { value: 'register', label: '注册' },
  { value: 'reset', label: '找回密码' },
  { value: 'device', label: '网页授权' }
]
const method_tabs: { value: LoginMethod; label: string }[] = [
  { value: 'password', label: '账号密码' },
  { value: 'phone', label: '手机验证码' },
  { value: 'email', label: '邮箱验证码' }
]

const mode = ref<PageMode>('login')
const method = ref<LoginMethod>('password')
const loading = ref(false)

const tab_index = computed(() => tabs.findIndex((t) => t.value === mode.value))

const title = computed(() => {
  switch (mode.value) {
    case 'register':
      return '创建你的 Verbot 账号'
    case 'reset':
      return '重置你的密码'
    case 'device':
      return '网页授权登录'
    default:
      return '欢迎回来'
  }
})
const subtitle = computed(() => {
  switch (mode.value) {
    case 'register':
      return '手机号必填，邮箱可选 —— 绑定后即刻指挥你的 Agent 集群'
    case 'reset':
      return '通过已注册的手机号 + 验证码，设置新密码'
    case 'device':
      return '在网页端登录并确认，授权同步到本机'
    default:
      return '登录你的账号，继续未完成的工作'
  }
})

/* --------------------------- 表单字段与本地状态 --------------------------- */
const login_form = reactive({ username: '', password: '', phone: '', phone_code: '', email: '', email_code: '' })
const register_form = reactive({ username: '', password: '', phone: '', phone_code: '', email: '' })
const reset_form = reactive({ phone: '', phone_code: '', new_password: '' })

const login_remember = ref(false)
const register_pwd2 = ref('')
const register_agree = ref(false)
const pwd_visible = ref(false)
const rg_pwd_visible = ref(false)

const PHONE_PATTERN = /^1[3-9]\d{9}$/
const EMAIL_PATTERN = /^[^\s@]+@[^\s@]+\.[^\s@]+$/

/* ------------------------------- 页内 toast ------------------------------- */
const toast_msg = ref('')
let toast_timer: ReturnType<typeof setTimeout> | null = null
function toast(msg: string): void {
  toast_msg.value = msg
  if (toast_timer) clearTimeout(toast_timer)
  toast_timer = setTimeout(() => {
    toast_msg.value = ''
  }, 2800)
}

/* ----------------------------- 注册密码强度 ----------------------------- */
const PWD_COLORS = ['var(--st-error)', 'var(--st-waiting)', 'var(--st-running)', 'var(--st-done)']
const PWD_TEXT = ['等待输入', '弱', '中', '强', '很强']
const pwd_score = computed(() => {
  const pw = register_form.password
  let s = 0
  if (pw.length >= 8) s++
  if (/[a-z]/.test(pw) && /[A-Z]/.test(pw)) s++
  if (/\d/.test(pw)) s++
  if (/[^A-Za-z0-9]/.test(pw)) s++
  return s
})
const pwd_label = computed(() => `强度：${PWD_TEXT[pwd_score.value] ?? '等待输入'}`)
const pwd_color = computed(() => (pwd_score.value ? PWD_COLORS[pwd_score.value - 1] : 'var(--text-3)'))

/* ------------------------------ 验证码倒计时 ------------------------------ */
const countdown = ref(0)
let countdown_timer: ReturnType<typeof setInterval> | null = null

function start_countdown(): void {
  countdown.value = 60
  if (countdown_timer) clearInterval(countdown_timer)
  countdown_timer = setInterval(() => {
    countdown.value -= 1
    if (countdown.value <= 0 && countdown_timer) {
      clearInterval(countdown_timer)
      countdown_timer = null
    }
  }, 1000)
}

/** 发送验证码（注册 / 登录 / 重置密码共用） */
async function handle_send_code(target: string, scene: VerificationScene): Promise<void> {
  if (countdown.value > 0) return
  if (!target) {
    toast('请先填写手机号或邮箱')
    return
  }
  const isEmail = target.includes('@')
  if (!isEmail && !PHONE_PATTERN.test(target)) {
    toast('手机号格式不正确')
    return
  }
  if (isEmail && !EMAIL_PATTERN.test(target)) {
    toast('邮箱格式不正确')
    return
  }
  try {
    const data = await auth.sendCode({ target, type: scene, area_code: '+86' })
    const localCode = (data?.local_code ?? '').trim()
    if (localCode) {
      if (scene === 'login') {
        if (isEmail) login_form.email_code = localCode
        else login_form.phone_code = localCode
      } else if (scene === 'register') {
        register_form.phone_code = localCode
      } else if (scene === 'reset_password') {
        reset_form.phone_code = localCode
      }
      toast(`本地验证码：${localCode}（已自动填入，5 分钟内有效）`)
    } else {
      toast('验证码已发送，5 分钟内有效')
    }
    start_countdown()
  } catch {
    // 错误提示由 request.ts 统一处理（如 42901 请求过于频繁）
  }
}

async function redirect_after_auth(): Promise<void> {
  const redirect = route.query.redirect as string | undefined
  const safe = redirect && redirect.startsWith('/') && !redirect.startsWith('//') ? redirect : null
  await router.replace(safe ?? { name: 'dashboard' })
}

/* --------------------------------- 登录 --------------------------------- */
async function handle_login(): Promise<void> {
  if (method.value === 'password' && (!login_form.username || !login_form.password)) {
    toast('请输入账号与密码')
    return
  }
  if (method.value === 'phone' && (!PHONE_PATTERN.test(login_form.phone) || !login_form.phone_code)) {
    toast('请填写正确的手机号与验证码')
    return
  }
  if (method.value === 'email' && (!EMAIL_PATTERN.test(login_form.email) || !login_form.email_code)) {
    toast('请填写邮箱与验证码')
    return
  }
  loading.value = true
  try {
    if (method.value === 'password') {
      await auth.login({ method: 'password', username: login_form.username, password: login_form.password })
    } else if (method.value === 'phone') {
      await auth.login({ method: 'phone', phone: login_form.phone, phone_code: login_form.phone_code })
    } else {
      await auth.login({ method: 'email', email: login_form.email, email_code: login_form.email_code })
    }
    toast('登录成功')
    await redirect_after_auth()
  } catch {
    // 统一错误提示已在 request.ts 处理
  } finally {
    loading.value = false
  }
}

/* --------------------------------- 注册 --------------------------------- */
async function handle_register(): Promise<void> {
  if (!PHONE_PATTERN.test(register_form.phone)) {
    toast('手机号格式不正确')
    return
  }
  if (!register_form.phone_code) {
    toast('请填写手机验证码')
    return
  }
  if (register_form.email && !EMAIL_PATTERN.test(register_form.email)) {
    toast('邮箱格式不正确')
    return
  }
  if (!register_form.username) {
    toast('请填写昵称')
    return
  }
  if (register_form.password.length < 8) {
    toast('密码至少 8 位')
    return
  }
  if (register_form.password !== register_pwd2.value) {
    toast('两次输入的密码不一致')
    return
  }
  if (!register_agree.value) {
    toast('请先阅读并同意服务条款')
    return
  }
  loading.value = true
  try {
    await auth.register({
      username: register_form.username,
      password: register_form.password,
      phone: register_form.phone,
      phone_code: register_form.phone_code,
      email: register_form.email || undefined
    })
    toast('注册成功，已自动登录')
    await redirect_after_auth()
  } catch {
    // 40901/40902/40903 等由 request.ts 统一提示
  } finally {
    loading.value = false
  }
}

/* ------------------------------- 找回密码 ------------------------------- */
async function handle_reset(): Promise<void> {
  if (!PHONE_PATTERN.test(reset_form.phone)) {
    toast('手机号格式不正确')
    return
  }
  if (!reset_form.phone_code || reset_form.new_password.length < 8) {
    toast('请填写验证码与新密码(≥8)')
    return
  }
  loading.value = true
  try {
    await auth.resetPassword({
      phone: reset_form.phone,
      phone_code: reset_form.phone_code,
      new_password: reset_form.new_password
    })
    toast('密码已重置，请重新登录')
    mode.value = 'login'
    method.value = 'password'
  } catch {
    // 统一错误提示
  } finally {
    loading.value = false
  }
}

/* ------------------------------- 网页授权 ------------------------------- */
const device_info = ref<DeviceCodeData | null>(null)
const device_status = ref<DeviceStatus>('pending')
const device_busy = ref(false)
const device_remain = ref(0)
let device_poll_timer: ReturnType<typeof setInterval> | null = null
let device_expire_timer: ReturnType<typeof setInterval> | null = null

function stop_device_polling(): void {
  if (device_poll_timer) {
    clearInterval(device_poll_timer)
    device_poll_timer = null
  }
  if (device_expire_timer) {
    clearInterval(device_expire_timer)
    device_expire_timer = null
  }
}

async function start_device_flow(): Promise<void> {
  stop_device_polling()
  device_info.value = null
  device_status.value = 'pending'
  device_busy.value = true
  try {
    const data = await requestDeviceCode('Verbot 桌面端')
    device_info.value = data
    device_remain.value = data.expires_in
    device_expire_timer = setInterval(() => {
      device_remain.value -= 1
      if (device_remain.value <= 0) {
        device_status.value = 'expired'
        stop_device_polling()
      }
    }, 1000)
    open_web_login()
    device_poll_timer = setInterval(poll_once, Math.max(2, data.interval) * 1000)
  } catch {
    // 错误提示由 request.ts 统一处理
  } finally {
    device_busy.value = false
  }
}

function open_web_login(): void {
  if (!device_info.value) return
  window.open(device_info.value.verification_uri_complete, '_blank', 'noopener')
}

/** 在本站（Vue）确认授权：登录后回到 /device/authorize，避免只依赖后端静态页 */
function open_local_authorize(): void {
  if (!device_info.value) return
  const href = router.resolve({
    name: 'device_authorize',
    query: { user_code: device_info.value.user_code }
  }).href
  window.open(href, '_blank', 'noopener')
}

async function poll_once(): Promise<void> {
  if (!device_info.value || device_status.value !== 'pending') return
  try {
    const res = await pollDeviceToken(device_info.value.device_code)
    if (res.status === 'approved' && res.token && res.user_id != null) {
      device_status.value = 'approved'
      stop_device_polling()
      await auth.loginByDeviceToken({
        token: res.token,
        user_id: res.user_id,
        username: res.username ?? '',
        expires_in: res.expires_in
      })
      toast('授权成功，已登录本机')
      await redirect_after_auth()
    } else if (res.status === 'denied' || res.status === 'expired') {
      device_status.value = res.status
      stop_device_polling()
    }
  } catch {
    // 网络抖动：继续下一轮
  }
}

async function copy_code(): Promise<void> {
  if (!device_info.value) return
  try {
    await navigator.clipboard.writeText(device_info.value.user_code)
    toast('授权码已复制')
  } catch {
    toast('复制失败，请手动选择')
  }
}

/* --------------------------------- 交互 --------------------------------- */
function setMode(next: PageMode): void {
  mode.value = next
  if (next === 'login') method.value = 'password'
  if (next === 'device') {
    if (!device_info.value) void start_device_flow()
  } else {
    stop_device_polling()
  }
}

onMounted(() => {
  const qmode = route.query.mode
  if (qmode === 'login' || qmode === 'register' || qmode === 'reset' || qmode === 'device') {
    setMode(qmode)
  }
  // PET-33：已登录落到本页直接回收；pet 未登录时挂 visible 快路径 + 1s 安全网轮询
  recover_if_authed()
  if (is_pet.value && !getToken()) {
    recover_timer = window.setInterval(recover_if_authed, 1000)
    const t = login_tauri()
    if (t?.event?.listen) {
      t.event
        .listen('pet://visible', (e) => {
          const p = e.payload as { visible?: boolean } | null
          if (p && p.visible) recover_if_authed()
        })
        .then((un) => {
          if (!recover_alive) {
            un()
            return
          }
          unlisten_visible = un
        })
        .catch(() => {})
    }
  }
})

function ripple(e: MouseEvent): void {
  const btn = e.currentTarget as HTMLElement | null
  if (!btn) return
  const r = btn.getBoundingClientRect()
  const s = Math.max(r.width, r.height)
  const sp = document.createElement('span')
  // 动态节点没有 scoped 的 data-v 属性，不能用 scoped 类样式；全部内联，避免挤动按钮文字。
  Object.assign(sp.style, {
    position: 'absolute',
    left: `${e.clientX - r.left - s / 2}px`,
    top: `${e.clientY - r.top - s / 2}px`,
    width: `${s}px`,
    height: `${s}px`,
    borderRadius: '50%',
    pointerEvents: 'none',
    background: 'color-mix(in srgb, currentColor 18%, transparent)',
    transform: 'scale(0)',
    opacity: '1'
  })
  btn.appendChild(sp)
  sp.animate(
    [
      { transform: 'scale(0)', opacity: 1 },
      { transform: 'scale(2.6)', opacity: 0 }
    ],
    { duration: 600, easing: 'ease-out' }
  )
  setTimeout(() => sp.remove(), 650)
}

onBeforeUnmount(() => {
  if (countdown_timer) clearInterval(countdown_timer)
  if (toast_timer) clearTimeout(toast_timer)
  stop_device_polling()
  recover_alive = false
  stop_recover_watch()
})
</script>

<template>
  <div class="login-page" :class="{ 'login-page--petgate': pet_locked }">
    <template v-if="!pet_locked">
    <header class="lp-top">
      <span class="lp-brand">
        <span class="lp-brand__mark" aria-hidden="true" />
        <span class="lp-brand__name">Verbot</span>
      </span>
      <div class="lp-top__right">
        <button
          type="button"
          class="lp-icon"
          :aria-label="ui.theme === 'dark' ? '切换到浅色主题' : '切换到深色主题'"
          :title="ui.theme === 'dark' ? '切换到浅色主题' : '切换到深色主题'"
          @click="ui.toggleTheme()"
        >
          <svg v-if="ui.theme === 'dark'" width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round">
            <circle cx="12" cy="12" r="4" />
            <path d="M12 2.5v2M12 19.5v2M2.5 12h2M19.5 12h2M5.2 5.2l1.4 1.4M17.4 17.4l1.4 1.4M18.8 5.2l-1.4 1.4M6.6 17.4l-1.4 1.4" />
          </svg>
          <svg v-else width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round">
            <path d="M20 14.5A8.5 8.5 0 0 1 9.5 4a8.5 8.5 0 1 0 10.5 10.5Z" />
          </svg>
        </button>
        <a class="lp-ghost" href="/verbot.html">返回官网</a>
      </div>
    </header>

    <main class="lp-main">
      <section class="lp-card">
        <h1 class="lp-title">{{ title }}</h1>
        <p class="lp-sub">{{ subtitle }}</p>

        <div class="lp-tabs">
          <span class="lp-tabs__ind" :style="{ transform: `translateX(${tab_index * 100}%)` }" />
          <button
            v-for="t in tabs"
            :key="t.value"
            type="button"
            class="lp-tab"
            :class="{ on: mode === t.value }"
            @click="setMode(t.value)"
          >
            {{ t.label }}
          </button>
        </div>

        <div class="lp-views">
          <!-- 登录 -->
          <div v-if="mode === 'login'" class="lp-view">
            <div class="lp-methods">
              <div
                v-for="t in method_tabs"
                :key="t.value"
                class="lp-method"
                :class="{ on: method === t.value }"
                @click="method = t.value"
              >
                {{ t.label }}
              </div>
            </div>

            <!-- 账号密码 -->
            <form v-if="method === 'password'" class="stg" @submit.prevent="handle_login">
              <div class="fld">
                <input id="lp_user" v-model="login_form.username" type="text" placeholder=" " autocomplete="username" />
                <label for="lp_user">用户名 / 手机号 / 邮箱</label>
              </div>
              <div class="fld">
                <input id="lp_pwd" v-model="login_form.password" :type="pwd_visible ? 'text' : 'password'" placeholder=" " autocomplete="current-password" />
                <label for="lp_pwd">登录密码</label>
                <button type="button" class="eye" :aria-label="pwd_visible ? '隐藏密码' : '显示密码'" @click="pwd_visible = !pwd_visible">
                  <svg v-if="!pwd_visible" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><path d="M2 12s3.5-7 10-7 10 7 10 7-3.5 7-10 7S2 12 2 12z" /><circle cx="12" cy="12" r="3" /></svg>
                  <svg v-else viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><path d="M17.94 17.94A10.07 10.07 0 0 1 12 20c-7 0-11-8-11-8a18.45 18.45 0 0 1 5.06-5.94M9.9 4.24A9.12 9.12 0 0 1 12 4c7 0 11 8 11 8a18.5 18.5 0 0 1-2.16 3.19m-6.72-1.07a3 3 0 1 1-4.24-4.24" /><line x1="1" y1="1" x2="23" y2="23" /></svg>
                </button>
              </div>
              <div class="row-between">
                <label class="chk"><input v-model="login_remember" type="checkbox" /><span class="bx"><svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="3" stroke-linecap="round" stroke-linejoin="round"><path d="M20 6 9 17l-5-5" /></svg></span> 7 天内自动登录</label>
                <a class="lnk" href="#" @click.prevent="setMode('reset')">忘记密码？</a>
              </div>
              <button type="submit" class="auth-submit" :class="{ 'is-loading': loading }" :disabled="loading" @click="ripple">
                <span class="lbl">登录控制台</span><span class="sp" />
                <span class="ck"><svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.5" stroke-linecap="round" stroke-linejoin="round"><path d="M20 6 9 17l-5-5" /></svg></span>
              </button>
            </form>

            <!-- 手机验证码 -->
            <form v-else-if="method === 'phone'" class="stg" @submit.prevent="handle_login">
              <div class="fld">
                <input id="lp_phone" v-model="login_form.phone" type="tel" placeholder=" " maxlength="11" inputmode="numeric" />
                <label for="lp_phone">手机号</label>
                <button type="button" class="lp-send" :disabled="countdown > 0" @click="handle_send_code(login_form.phone, 'login')">
                  {{ countdown > 0 ? `${countdown}s 后重试` : '发送验证码' }}
                </button>
              </div>
              <div class="fld">
                <input id="lp_phone_code" v-model="login_form.phone_code" maxlength="6" placeholder=" " inputmode="numeric" />
                <label for="lp_phone_code">6 位验证码</label>
              </div>
              <p class="form-fine">同一手机号每分钟 1 次、每天 10 次</p>
              <button type="submit" class="auth-submit" :class="{ 'is-loading': loading }" :disabled="loading" @click="ripple">
                <span class="lbl">登录控制台</span><span class="sp" />
                <span class="ck"><svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.5" stroke-linecap="round" stroke-linejoin="round"><path d="M20 6 9 17l-5-5" /></svg></span>
              </button>
            </form>

            <!-- 邮箱验证码 -->
            <form v-else class="stg" @submit.prevent="handle_login">
              <div class="fld">
                <input id="lp_email" v-model="login_form.email" type="email" placeholder=" " autocomplete="email" />
                <label for="lp_email">邮箱</label>
                <button type="button" class="lp-send" :disabled="countdown > 0" @click="handle_send_code(login_form.email, 'login')">
                  {{ countdown > 0 ? `${countdown}s 后重试` : '发送验证码' }}
                </button>
              </div>
              <div class="fld">
                <input id="lp_email_code" v-model="login_form.email_code" maxlength="6" placeholder=" " inputmode="numeric" />
                <label for="lp_email_code">6 位验证码</label>
              </div>
              <p class="form-fine">验证码 5 分钟内有效</p>
              <button type="submit" class="auth-submit" :class="{ 'is-loading': loading }" :disabled="loading" @click="ripple">
                <span class="lbl">登录控制台</span><span class="sp" />
                <span class="ck"><svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.5" stroke-linecap="round" stroke-linejoin="round"><path d="M20 6 9 17l-5-5" /></svg></span>
              </button>
            </form>

            <p class="auth-foot">还没有账号？ <button type="button" @click="setMode('register')">立即注册</button></p>
          </div>

          <!-- 注册 -->
          <div v-else-if="mode === 'register'" class="lp-view">
            <p class="form-note">注册时<strong class="form-strong">手机号必填</strong>，邮箱为推荐但可选。昵称在同一系统内唯一。</p>
            <form class="stg" @submit.prevent="handle_register">
              <div class="fld">
                <input id="rg_phone" v-model="register_form.phone" type="tel" placeholder=" " maxlength="11" inputmode="numeric" />
                <label for="rg_phone">手机号（必填）</label>
                <button type="button" class="lp-send" :disabled="countdown > 0" @click="handle_send_code(register_form.phone, 'register')">
                  {{ countdown > 0 ? `${countdown}s 后重试` : '发送验证码' }}
                </button>
              </div>
              <div class="fld">
                <input id="rg_phone_code" v-model="register_form.phone_code" maxlength="6" placeholder=" " inputmode="numeric" />
                <label for="rg_phone_code">手机验证码</label>
              </div>
              <div class="fld">
                <input id="rg_email" v-model="register_form.email" type="email" placeholder=" " autocomplete="email" />
                <label for="rg_email">邮箱（可选）</label>
              </div>
              <div class="fld">
                <input id="rg_name" v-model="register_form.username" type="text" placeholder=" " maxlength="50" />
                <label for="rg_name">昵称（系统内唯一）</label>
              </div>
              <div class="fld">
                <input id="rg_pwd" v-model="register_form.password" :type="rg_pwd_visible ? 'text' : 'password'" placeholder=" " autocomplete="new-password" />
                <label for="rg_pwd">设置密码（≥ 8 位）</label>
                <button type="button" class="eye" :aria-label="rg_pwd_visible ? '隐藏密码' : '显示密码'" @click="rg_pwd_visible = !rg_pwd_visible">
                  <svg v-if="!rg_pwd_visible" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><path d="M2 12s3.5-7 10-7 10 7 10 7-3.5 7-10 7S2 12 2 12z" /><circle cx="12" cy="12" r="3" /></svg>
                  <svg v-else viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><path d="M17.94 17.94A10.07 10.07 0 0 1 12 20c-7 0-11-8-11-8a18.45 18.45 0 0 1 5.06-5.94M9.9 4.24A9.12 9.12 0 0 1 12 4c7 0 11 8 11 8a18.5 18.5 0 0 1-2.16 3.19m-6.72-1.07a3 3 0 1 1-4.24-4.24" /><line x1="1" y1="1" x2="23" y2="23" /></svg>
                </button>
              </div>
              <div class="lp-strength">
                <div class="bars">
                  <i v-for="n in 4" :key="n" :style="{ background: n <= pwd_score ? pwd_color : 'var(--border)' }" />
                </div>
                <small :style="{ color: pwd_color }">{{ pwd_label }}</small>
              </div>
              <div class="fld">
                <input id="rg_pwd2" v-model="register_pwd2" type="password" placeholder=" " autocomplete="new-password" />
                <label for="rg_pwd2">再次输入密码</label>
              </div>
              <label class="chk">
                <input v-model="register_agree" type="checkbox" />
                <span class="bx"><svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="3" stroke-linecap="round" stroke-linejoin="round"><path d="M20 6 9 17l-5-5" /></svg></span>
                我已阅读并同意 <a href="#" @click.prevent>《服务条款》</a> 与 <a href="#" @click.prevent>《隐私协议》</a>
              </label>
              <button type="submit" class="auth-submit" :class="{ 'is-loading': loading }" :disabled="loading" @click="ripple">
                <span class="lbl">创建账号</span><span class="sp" />
                <span class="ck"><svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.5" stroke-linecap="round" stroke-linejoin="round"><path d="M20 6 9 17l-5-5" /></svg></span>
              </button>
            </form>
            <p class="auth-foot">已有账号？ <button type="button" @click="setMode('login')">直接登录</button></p>
          </div>

          <!-- 找回密码 -->
          <div v-else-if="mode === 'reset'" class="lp-view">
            <p class="form-note">通过已注册的手机号 + 验证码重置密码。</p>
            <form class="stg" @submit.prevent="handle_reset">
              <div class="fld">
                <input id="fp_phone" v-model="reset_form.phone" type="tel" placeholder=" " maxlength="11" inputmode="numeric" />
                <label for="fp_phone">已注册手机号</label>
                <button type="button" class="lp-send" :disabled="countdown > 0" @click="handle_send_code(reset_form.phone, 'reset_password')">
                  {{ countdown > 0 ? `${countdown}s 后重试` : '发送验证码' }}
                </button>
              </div>
              <div class="fld">
                <input id="fp_code" v-model="reset_form.phone_code" maxlength="6" placeholder=" " inputmode="numeric" />
                <label for="fp_code">6 位验证码</label>
              </div>
              <div class="fld">
                <input id="fp_pwd" v-model="reset_form.new_password" type="password" placeholder=" " autocomplete="new-password" />
                <label for="fp_pwd">新密码（≥ 8 位）</label>
              </div>
              <button type="submit" class="auth-submit" :class="{ 'is-loading': loading }" :disabled="loading" @click="ripple">
                <span class="lbl">重置密码</span><span class="sp" />
                <span class="ck"><svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.5" stroke-linecap="round" stroke-linejoin="round"><path d="M20 6 9 17l-5-5" /></svg></span>
              </button>
            </form>
            <p class="auth-foot">想起密码了？ <button type="button" @click="setMode('login')">返回登录</button></p>
          </div>

          <!-- 网页授权（设备码） -->
          <div v-else class="lp-view">
            <div class="lp-device-banner">
              <span class="ico"><svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><rect x="3" y="4" width="18" height="12" rx="2" /><path d="M8 20h8M12 16v4" /></svg></span>
              <div>在浏览器打开网页端登录并确认授权，本机将自动完成登录。</div>
            </div>

            <template v-if="device_info">
              <div class="lp-device-code" role="button" tabindex="0" @click="copy_code" @keydown.enter="copy_code">
                <span class="code">{{ device_info.user_code }}</span>
                <span class="cp">点击复制</span>
              </div>
              <p class="lp-device-status" :class="device_status">
                <template v-if="device_status === 'pending'">等待网页端确认授权…（{{ device_remain }}s）</template>
                <template v-else-if="device_status === 'approved'">已授权，正在登录…</template>
                <template v-else-if="device_status === 'expired'">授权码已过期，请重新生成</template>
                <template v-else>已拒绝授权</template>
              </p>
              <button type="button" class="auth-submit" :disabled="device_status === 'approved'" @click="open_web_login">
                <span class="lbl">打开网页端登录</span><span class="sp" />
              </button>
              <button type="button" class="link-btn" @click="open_local_authorize">
                在本站确认授权
              </button>
              <button type="button" class="link-btn" @click="start_device_flow">重新生成授权码</button>
            </template>
            <template v-else>
              <button type="button" class="auth-submit" :disabled="device_busy" @click="start_device_flow">
                <span class="lbl">{{ device_busy ? '生成中…' : '生成授权码' }}</span><span class="sp" />
              </button>
            </template>
            <p class="auth-foot">授权码 10 分钟内有效 · 一次性使用 · 领取后立即失效</p>
          </div>
        </div>
      </section>

      <p class="lp-legal">Verbot 沃博特 · 本地 Agent 工作台</p>
    </main>
    </template>

    <div v-else class="pet-gate" role="status">
      <span class="pet-gate__mark" aria-hidden="true" />
      <p class="pet-gate__title">请先在主界面登录</p>
      <p class="pet-gate__sub">登录后此处自动显示悬浮助手</p>
    </div>

    <div class="lp-toast" :class="{ show: !!toast_msg }">{{ toast_msg }}</div>
  </div>
</template>

<style scoped>
/* ==========================================================================
   登录页：复刻 chatgpt_ui 的干净形态 —— 52px 顶栏 + 居中单列 400px，
   44px 控件高、主按钮实底、胶囊圆角。取值全部来自 theme.css 全局令牌，
   本节不声明任何颜色。
   ========================================================================== */

/* ========================= 1 · 页内几何 ========================= */
.login-page {
  /* 控件高：输入框与主按钮同高，只在此一处定义 */
  --lp-ctl-h: 44px;
  /* 输入框右内缩：眼睛图标 / 获取验证码按钮咬合，只能一处定义 */
  --fld-inset-right: 44px;
  /* 带「获取验证码」的输入框要给按钮的 112px 让位 */
  --fld-inset-send: 112px;
  display: flex;
  flex-direction: column;
  min-height: 100vh;
  min-height: 100dvh;
  font-family: var(--font-ui);
  background: var(--bg);
  color: var(--text);
  line-height: var(--lh-base);
  -webkit-font-smoothing: antialiased;
  transition:
    background var(--dur-slow) ease,
    color var(--dur-slow) ease;
}

/* ========================= 2 · 基础 ========================= */
/* 重置用 :where() 把特异性压到 0，后面的组件类才压得住，
   不必像旧稿那样写 `.login-page .auth-submit` 这种补丁。 */
.login-page :where(a) { color: inherit; text-decoration: none; }
.login-page :where(button) { font: inherit; color: inherit; background: none; border: 0; cursor: pointer; }
.login-page :where(input) { font: inherit; color: inherit; }
.login-page ::selection { background: var(--accent); color: var(--accent-contrast); }
/* 统一焦点环：2px 实线 + 2px 外扩，不靠颜色区分 */
.login-page :focus-visible { outline: 2px solid var(--ring); outline-offset: 2px; }

/* ========================= 3 · 顶栏 ========================= */
/* PET-33：pet 窗未登录紧凑提示卡。实底 surface + 边框 + 投影，保证透明窗/任意壁纸上可读；
   尺寸收敛在 pet 逻辑窗（360×520）内，不溢出、不出现滚动条。 */
.login-page--petgate { background: transparent; }
.pet-gate {
  position: absolute;
  inset: 0;
  display: flex;
  flex-direction: column;
  align-items: center;
  justify-content: center;
  gap: var(--sp-2);
  padding: var(--sp-4);
  text-align: center;
}
.pet-gate__mark {
  width: 40px;
  height: 40px;
  flex: none;
  background: var(--accent);
  -webkit-mask: url('@/assets/brand/verbot-mark.png') center / contain no-repeat;
  mask: url('@/assets/brand/verbot-mark.png') center / contain no-repeat;
  filter: drop-shadow(0 2px 6px rgba(0, 0, 0, 0.35));
}
.pet-gate__title {
  margin: 0;
  padding: var(--sp-2) var(--sp-3);
  background: var(--surface);
  border: 1px solid var(--border);
  border-radius: 10px;
  box-shadow: var(--shadow-card);
  color: var(--text);
  font-size: var(--fs-md);
  font-weight: var(--fw-semibold);
}
.pet-gate__sub {
  margin: 0;
  padding: 2px var(--sp-2);
  background: var(--surface);
  border: 1px solid var(--border);
  border-radius: 8px;
  box-shadow: var(--shadow-sm);
  color: var(--text-3);
  font-size: var(--fs-sm);
}

.lp-top { display: flex; align-items: center; justify-content: space-between; gap: var(--sp-4); flex: none; height: var(--topbar-h); padding: 0 var(--sp-3); }
.lp-brand { display: flex; align-items: center; gap: var(--sp-2); }
/* 真实品牌 mark：底色当墨、PNG 当型，深浅主题自动反相 */
.lp-brand__mark { width: 24px; height: 24px; flex: none; background: var(--text); -webkit-mask: url('@/assets/brand/verbot-mark.png') center / contain no-repeat; mask: url('@/assets/brand/verbot-mark.png') center / contain no-repeat; }
.lp-brand__name { font-size: var(--fs-md); font-weight: var(--fw-semibold); letter-spacing: -.01em; }
.lp-top__right { display: flex; align-items: center; gap: var(--sp-1); }
.lp-icon { width: 32px; height: 32px; display: grid; place-items: center; border-radius: var(--radius-pill); color: var(--text-2); transition: background var(--dur-fast) ease, color var(--dur-fast) ease; }
.lp-icon:hover { background: var(--surface-hover); color: var(--text); }
.lp-ghost { display: inline-flex; align-items: center; height: 32px; padding: 0 var(--sp-3); border-radius: var(--radius-pill); font-size: var(--fs-sm); color: var(--text-2); transition: background var(--dur-fast) ease, color var(--dur-fast) ease; }
.lp-ghost:hover { background: var(--surface-hover); color: var(--text); }

/* ========================= 4 · 主体 / 卡片 ========================= */
.lp-main { flex: 1; display: flex; flex-direction: column; align-items: center; justify-content: center; gap: var(--sp-6); padding: var(--sp-8) var(--sp-4) var(--sp-12); }
.lp-card { width: 100%; max-width: 400px; animation: lpIn var(--dur-slow) var(--ease-out) both; }
.lp-title { font-size: var(--fs-2xl); font-weight: var(--fw-semibold); line-height: var(--lh-tight); letter-spacing: -.01em; text-align: center; color: var(--text); }
.lp-sub { margin-top: var(--sp-2); text-align: center; font-size: var(--fs-base); color: var(--text-2); }
.lp-legal { text-align: center; font-size: var(--fs-xs); color: var(--text-3); }

/* ========================= 5 · 标签页 / 分段控件 ========================= */
.lp-tabs { position: relative; display: grid; grid-template-columns: repeat(4, 1fr); margin: var(--sp-6) 0 var(--sp-4); padding: 2px; border-radius: var(--radius-md); background: var(--surface-2); overflow: hidden; }
.lp-tabs__ind { position: absolute; top: 2px; left: 2px; width: calc((100% - 4px) / 4); height: calc(100% - 4px); border-radius: var(--radius-sm); background: var(--surface); box-shadow: var(--shadow-sm); transition: transform var(--dur-mid) var(--ease-out); }
.lp-tab { position: relative; z-index: 1; height: 32px; border-radius: var(--radius-sm); font-size: var(--fs-sm); font-weight: var(--fw-medium); color: var(--text-2); text-align: center; transition: color var(--dur-fast) ease; }
.lp-tab:hover { color: var(--text); }
.lp-tab.on { color: var(--text); font-weight: var(--fw-semibold); }

.lp-views { position: relative; }
.lp-view { display: grid; gap: var(--sp-3); animation: lpView var(--dur-mid) var(--ease-out) both; }
.lp-view > .stg { display: grid; gap: var(--sp-3); }
.lp-methods { display: grid; grid-template-columns: repeat(3, 1fr); gap: var(--sp-1); margin-bottom: var(--sp-4); }
.lp-method { display: grid; place-items: center; height: 32px; border-radius: var(--radius-sm); font-size: var(--fs-sm); font-weight: var(--fw-medium); color: var(--text-2); cursor: pointer; transition: background var(--dur-fast) ease, color var(--dur-fast) ease; }
.lp-method:hover { background: var(--surface-hover); color: var(--text); }
.lp-method.on { background: var(--surface-2); color: var(--text); font-weight: var(--fw-semibold); }

/* ========================= 6 · 表单控件 ========================= */
.fld { position: relative; }
.fld input {
  width: 100%;
  height: var(--lp-ctl-h);
  padding: 18px var(--fld-inset-right) 2px var(--sp-4);
  border-radius: var(--radius-md);
  border: 1px solid var(--border-strong);
  background: var(--surface);
  color: var(--text);
  font-size: var(--fs-md);
  line-height: 24px;
  transition: border-color var(--dur-fast) ease;
}
.fld input:hover { border-color: var(--text-4); }
.fld input:focus { border-color: var(--text-3); }
.fld label { position: absolute; left: var(--sp-4); top: 50%; transform: translateY(-50%); font-size: var(--fs-md); color: var(--text-3); pointer-events: none; transition: top var(--dur-fast) ease, transform var(--dur-fast) ease, font-size var(--dur-fast) ease, color var(--dur-fast) ease; }
.fld input:focus ~ label,
.fld input:not(:placeholder-shown) ~ label { top: 3px; transform: none; font-size: var(--fs-xs); color: var(--text-2); }
.fld:has(> .lp-send) input { padding-right: var(--fld-inset-send); }
.fld .eye { position: absolute; right: var(--sp-1); top: 50%; transform: translateY(-50%); width: 32px; height: 32px; display: grid; place-items: center; border-radius: var(--radius-pill); color: var(--text-3); transition: background var(--dur-fast) ease, color var(--dur-fast) ease; }
.fld .eye:hover { background: var(--surface-hover); color: var(--text); }
.fld .eye svg { width: 16px; height: 16px; }
.lp-send { position: absolute; right: 6px; top: 50%; transform: translateY(-50%); height: 32px; padding: 0 var(--sp-3); border-radius: var(--radius-sm); font-size: var(--fs-sm); font-weight: var(--fw-medium); color: var(--text); background: var(--surface-2); transition: background var(--dur-fast) ease, color var(--dur-fast) ease; }
.lp-send:hover:not(:disabled) { background: var(--surface-3); }
.lp-send:disabled { color: var(--text-4); background: transparent; cursor: not-allowed; }

.row-between { display: flex; align-items: center; justify-content: space-between; gap: var(--sp-3); }
.chk { display: inline-flex; align-items: center; gap: var(--sp-2); font-size: var(--fs-sm); color: var(--text-2); cursor: pointer; user-select: none; }
.chk input { position: absolute; width: 0; height: 0; opacity: 0; }
.chk .bx { width: 16px; height: 16px; flex: none; display: grid; place-items: center; border-radius: var(--radius-xs); border: 1px solid var(--border-strong); background: var(--surface); transition: background var(--dur-fast) ease, border-color var(--dur-fast) ease; }
.chk .bx svg { width: 11px; height: 11px; color: var(--accent-contrast); opacity: 0; transform: scale(.6); transition: opacity var(--dur-fast) ease, transform var(--dur-fast) ease; }
.chk input:checked + .bx { background: var(--accent); border-color: var(--accent); }
.chk input:checked + .bx svg { opacity: 1; transform: none; }
.chk input:focus-visible + .bx { outline: 2px solid var(--ring); outline-offset: 2px; }
.lnk { font-size: var(--fs-sm); font-weight: var(--fw-semibold); color: var(--text); }
.lnk:hover { text-decoration: underline; }
.form-note { font-size: var(--fs-sm); color: var(--text-2); line-height: var(--lh-base); text-align: left; }
.form-strong { font-weight: var(--fw-semibold); color: var(--text); }
.form-fine { font-size: var(--fs-xs); color: var(--text-3); text-align: left; }

/* ========================= 7 · 主按钮 / 页脚 ========================= */
.auth-submit { position: relative; display: flex; align-items: center; justify-content: center; width: 100%; height: var(--lp-ctl-h); border-radius: var(--radius-pill); overflow: hidden; background: var(--accent); color: var(--accent-contrast); font-size: var(--fs-md); font-weight: var(--fw-semibold); transition: background var(--dur-fast) ease, transform var(--dur-fast) ease, opacity var(--dur-fast) ease; }
.auth-submit:hover:not(:disabled) { background: var(--accent-hover); }
.auth-submit:active:not(:disabled) { transform: scale(.985); }
.auth-submit:disabled { opacity: .5; cursor: default; }
.auth-submit .lbl { transition: opacity var(--dur-fast) ease; }
.auth-submit .sp { position: absolute; inset: 0; margin: auto; width: 16px; height: 16px; border-radius: 50%; border: 2px solid color-mix(in srgb, currentColor 30%, transparent); border-top-color: currentColor; opacity: 0; animation: spin .8s linear infinite; }
.auth-submit .ck { position: absolute; inset: 0; display: grid; place-items: center; opacity: 0; }
.auth-submit .ck svg { width: 18px; height: 18px; }
.auth-submit.is-loading .lbl { opacity: 0; }
.auth-submit.is-loading .sp { opacity: 1; }
.auth-foot { margin-top: var(--sp-2); text-align: center; font-size: var(--fs-sm); color: var(--text-2); }
.auth-foot button { font-size: var(--fs-sm); font-weight: var(--fw-semibold); color: var(--text); }
.auth-foot button:hover { text-decoration: underline; }
.link-btn { width: 100%; padding: var(--sp-2) 0; font-size: var(--fs-sm); font-weight: var(--fw-medium); color: var(--text-2); text-align: center; }
.link-btn:hover { color: var(--text); text-decoration: underline; }
@keyframes spin { to { transform: rotate(360deg); } }

/* ========================= 8 · 密码强度 ========================= */
.lp-strength { display: flex; align-items: center; gap: var(--sp-2); }
.lp-strength .bars { display: flex; gap: var(--sp-1); flex: 1; }
.lp-strength .bars i { flex: 1; height: 3px; border-radius: var(--radius-pill); background: var(--border); transition: background var(--dur-fast) ease; }
.lp-strength small { font-size: var(--fs-xs); font-variant-numeric: tabular-nums; }

/* ========================= 9 · 网页授权（设备码） ========================= */
.lp-device-banner { display: flex; align-items: flex-start; gap: var(--sp-3); padding: var(--sp-3) var(--sp-4); border-radius: var(--radius-md); background: var(--surface-2); font-size: var(--fs-sm); color: var(--text-2); line-height: var(--lh-base); }
.lp-device-banner .ico { width: 28px; height: 28px; flex: none; display: grid; place-items: center; border-radius: var(--radius-sm); background: var(--surface-3); color: var(--text-2); }
.lp-device-banner .ico svg { width: 16px; height: 16px; }
.lp-device-code { display: flex; align-items: center; justify-content: space-between; gap: var(--sp-3); padding: var(--sp-4) var(--sp-5); border-radius: var(--radius-md); border: 1px dashed var(--border-strong); background: var(--surface-2); cursor: pointer; transition: border-color var(--dur-fast) ease, background var(--dur-fast) ease; }
.lp-device-code:hover { border-color: var(--text-3); background: var(--surface-3); }
.lp-device-code .code { font-family: var(--font-mono); font-size: var(--fs-lg); font-weight: var(--fw-bold); letter-spacing: .2em; color: var(--text); }
.lp-device-code .cp { font-size: var(--fs-xs); color: var(--text-3); }
.lp-device-status { text-align: center; font-size: var(--fs-sm); color: var(--text-2); }
.lp-device-status.pending { color: var(--st-waiting); }
.lp-device-status.approved { color: var(--st-running); }
.lp-device-status.expired, .lp-device-status.denied { color: var(--st-error); }

/* ========================= 10 · Toast / 入场 ========================= */
.lp-toast { position: fixed; left: 50%; bottom: var(--sp-8); z-index: 200; max-width: min(90vw, 420px); padding: var(--sp-3) var(--sp-4); border-radius: var(--radius-md); border: 1px solid var(--border); background: var(--surface-elevated); box-shadow: var(--shadow-lg); color: var(--text); font-size: var(--fs-sm); text-align: center; opacity: 0; pointer-events: none; transform: translate(-50%, 160%); transition: transform var(--dur-slow) var(--ease-out), opacity var(--dur-slow) var(--ease-out); }
.lp-toast.show { opacity: 1; transform: translate(-50%, 0); }
@keyframes lpIn { from { opacity: 0; transform: translateY(8px); } to { opacity: 1; transform: none; } }
@keyframes lpView { from { opacity: 0; transform: translateY(6px); } to { opacity: 1; transform: none; } }

/* ========================= 11 · 响应式 / 降低动效 ========================= */
@media (max-width: 480px) {
  .lp-top { padding: 0 var(--sp-2); }
  .lp-main { padding: var(--sp-6) var(--sp-4) var(--sp-10); }
  .lp-title { font-size: var(--fs-xl); }
}
@media (prefers-reduced-motion: reduce) {
  .lp-card, .lp-view { animation: none; }
  .auth-submit .sp { animation: none; }
  .lp-toast { transition: none; }
  .lp-tabs__ind { transition: none; }
}
</style>
