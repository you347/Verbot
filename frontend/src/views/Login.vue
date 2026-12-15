<script setup lang="ts">
/**
 * 本文件用途：登录 / 注册 / 找回密码 / 网页授权登录（设备码）页。
 * 设计基准：分屏结构沿用 VerbotPage/verbot-web/dist/verbot-login.html 的「SKYLINE · 晴空蓝」稿，
 * 外观与主题世界改为与工作台同源的「高指定制」（theme.css 全局令牌）。
 * 依据契约：
 *   - contracts/openapi/java-api.yaml 第二节 auth：登录 password/phone/email；注册 username+password +
 *     手机号/邮箱二选一验证（不强制绑定手机号）；找回 phone/email + 验证码 + new_password；
 *     验证码 6 位/5 分钟、同一 target 60s 不可重发
 *   - contracts/openapi/java-api.yaml 设备授权：/device/code 申请、/device/token 轮询
 * 主要责任：真实认证表单、设备码授权流程编排（申请码 → 网页端登录确认 → 轮询领取 Token）。
 * 注意事项：
 *   1. 本页不再自带设计令牌，颜色 / 圆角 / 字号 / 字体全部取自 theme.css 全局令牌；
 *   2. 深浅主题与工作台同源（stores/ui.ts 的 verbot-theme，写在 :root 的 data-theme 上），
 *      登录页切换主题后进入控制台仍是同一套世界；
 *   3. 成功/失败走全局右上角 beUI Alert；中性提示（如本地验证码）保留页内 toast。
 */
import { computed, onBeforeUnmount, onMounted, reactive, ref } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import { useAuthStore } from '@/stores/auth'
import { useUiStore } from '@/stores/ui'
import { alert_error, alert_success } from '@/ui/message'
import BirthdayPickerHost from '@/components/auth/BirthdayPickerHost.vue'
import AuthFieldHost from '@/components/auth/AuthFieldHost.vue'
import AuthSubmitHost from '@/components/auth/AuthSubmitHost.vue'
import AuthTitleHost from '@/components/auth/AuthTitleHost.vue'
import LoginHeroHost from '@/components/auth/LoginHeroHost.vue'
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
/** 验证码通道（注册 / 找回密码共用）：手机号或邮箱二选一 */
type CodeChannel = 'phone' | 'email'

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
const code_channel_tabs: { value: CodeChannel; label: string }[] = [
  { value: 'phone', label: '手机验证码' },
  { value: 'email', label: '邮箱验证码' }
]

const mode = ref<PageMode>('login')
const method = ref<LoginMethod>('password')
/** 注册 / 找回的验证方式：注册默认邮箱（不强制手机号），均可在两者间切换 */
const register_method = ref<CodeChannel>('email')
const reset_method = ref<CodeChannel>('phone')
/** 提交按钮四态：idle → loading → success / error（由 beUI StatefulButton 呈现） */
const submit_state = ref<'idle' | 'loading' | 'success' | 'error'>('idle')
let submit_timer: ReturnType<typeof setTimeout> | null = null

function set_submit_state(next: 'idle' | 'loading' | 'success' | 'error'): void {
  submit_state.value = next
  if (submit_timer) {
    clearTimeout(submit_timer)
    submit_timer = null
  }
  // success / error 停留一会儿再回到 idle，避免按钮一直停在结果态
  if (next === 'success' || next === 'error') {
    submit_timer = setTimeout(() => {
      submit_state.value = 'idle'
      submit_timer = null
    }, 1800)
  }
}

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
      return '手机号与邮箱二选一验证 —— 不强制绑定手机号'
    case 'reset':
      return '通过已注册的手机号或邮箱 + 验证码，设置新密码'
    case 'device':
      return '在网页端登录并确认，授权同步到本机'
    default:
      return '登录你的账号，继续未完成的工作'
  }
})

/* --------------------------- 表单字段与本地状态 --------------------------- */
const login_form = reactive({ username: '', password: '', phone: '', phone_code: '', email: '', email_code: '' })
const register_form = reactive({
  username: '',
  password: '',
  phone: '',
  phone_code: '',
  email: '',
  email_code: '',
  /** 生日 YYYY-MM-DD；空字符串表示未填写 */
  birthday: ''
})
const reset_form = reactive({
  phone: '',
  phone_code: '',
  email: '',
  email_code: '',
  new_password: ''
})

const login_remember = ref(false)
const register_pwd2 = ref('')
const register_agree = ref(false)
const pwd_visible = ref(false)
const rg_pwd_visible = ref(false)

/**
 * 字段级错误：键与 AuthFieldHost 一一对应。
 * 交给 beUI Input 画红框 + 抖动；输入后立即清除，不再只用 toast 兜底。
 */
const errors = reactive<Record<string, string>>({})

function clear_errors(): void {
  for (const key of Object.keys(errors)) delete errors[key]
}

/** 写字段 + 清掉该字段旧错误 */
function set_field(form: Record<string, string>, key: string, value: string): void {
  form[key] = value
  if (errors[key]) delete errors[key]
}

/** 确认密码是独立 ref，不在 register_form 里，单独同步 */
function set_confirm_password(value: string): void {
  register_pwd2.value = value
  if (errors.register_pwd2) delete errors.register_pwd2
}

const PHONE_PATTERN = /^1[3-9]\d{9}$/
const EMAIL_PATTERN = /^[^\s@]+@[^\s@]+\.[^\s@]+$/

/* ------------------------------- 页内 toast ------------------------------- */
const toast_msg = ref('')
let toast_timer: ReturnType<typeof setTimeout> | null = null
function toast(msg: string, kind: 'info' | 'error' | 'success' = 'info'): void {
  if (kind === 'error') {
    alert_error(msg)
    return
  }
  if (kind === 'success') {
    alert_success(msg)
    return
  }
  toast_msg.value = msg
  if (toast_timer) clearTimeout(toast_timer)
  toast_timer = setTimeout(() => {
    toast_msg.value = ''
  }, 2800)
}

/** 生日可选；填写时必须早于今天且年龄严格大于 8 岁 */
function birthday_valid(value: string): boolean {
  if (!/^\d{4}-\d{2}-\d{2}$/.test(value)) return false
  const date = new Date(`${value}T00:00:00`)
  if (Number.isNaN(date.getTime())) return false
  const now = new Date()
  const today = new Date(now.getFullYear(), now.getMonth(), now.getDate())
  const max = new Date(now.getFullYear() - 8, now.getMonth(), now.getDate() - 1)
  return date < today && date <= max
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
    toast('请先填写手机号或邮箱', 'error')
    return
  }
  const isEmail = target.includes('@')
  if (!isEmail && !PHONE_PATTERN.test(target)) {
    toast('手机号格式不正确', 'error')
    return
  }
  if (isEmail && !EMAIL_PATTERN.test(target)) {
    toast('邮箱格式不正确', 'error')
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
        if (isEmail) register_form.email_code = localCode
        else register_form.phone_code = localCode
      } else if (scene === 'reset_password') {
        if (isEmail) reset_form.email_code = localCode
        else reset_form.phone_code = localCode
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
  clear_errors()
  if (method.value === 'password') {
    if (!login_form.username) errors.username = '请输入账号'
    if (!login_form.password) errors.password = '请输入密码'
    if (errors.username || errors.password) return
  }
  if (method.value === 'phone') {
    if (!PHONE_PATTERN.test(login_form.phone)) errors.phone = '请输入正确的手机号'
    if (!login_form.phone_code) errors.phone_code = '请输入短信验证码'
    if (errors.phone || errors.phone_code) return
  }
  if (method.value === 'email') {
    if (!EMAIL_PATTERN.test(login_form.email)) errors.email = '请输入正确的邮箱'
    if (!login_form.email_code) errors.email_code = '请输入邮箱验证码'
    if (errors.email || errors.email_code) return
  }
  set_submit_state('loading')
  try {
    if (method.value === 'password') {
      await auth.login({ method: 'password', username: login_form.username, password: login_form.password })
    } else if (method.value === 'phone') {
      await auth.login({ method: 'phone', phone: login_form.phone, phone_code: login_form.phone_code })
    } else {
      await auth.login({ method: 'email', email: login_form.email, email_code: login_form.email_code })
    }
    set_submit_state('success')
    toast('登录成功', 'success')
    await redirect_after_auth()
  } catch {
    // 统一错误提示已在 request.ts 处理
    set_submit_state('error')
  }
}

/* --------------------------------- 注册 --------------------------------- */
async function handle_register(): Promise<void> {
  clear_errors()
  if (register_method.value === 'phone') {
    if (!PHONE_PATTERN.test(register_form.phone)) errors.register_phone = '请输入正确的手机号'
    if (!register_form.phone_code) errors.register_code = '请输入手机验证码'
    if (register_form.email && !EMAIL_PATTERN.test(register_form.email)) {
      errors.register_email = '请输入正确的邮箱'
    }
  } else {
    if (!EMAIL_PATTERN.test(register_form.email)) errors.register_email = '请输入正确的邮箱'
    if (!register_form.email_code) errors.register_email_code = '请输入邮箱验证码'
  }
  if (!register_form.username) errors.register_name = '请填写昵称'
  if (register_form.password.length < 8) errors.register_password = '密码至少 8 位'
  if (register_form.password !== register_pwd2.value) {
    errors.register_pwd2 = '两次输入的密码不一致'
  }
  if (
    errors.register_phone ||
    errors.register_code ||
    errors.register_email ||
    errors.register_email_code ||
    errors.register_name ||
    errors.register_password ||
    errors.register_pwd2
  ) {
    return
  }
  if (register_form.birthday && !birthday_valid(register_form.birthday)) {
    toast('生日需早于今天且年龄大于 8 岁', 'error')
    return
  }
  if (!register_agree.value) {
    toast('请先阅读并同意服务条款', 'error')
    return
  }
  set_submit_state('loading')
  try {
    await auth.register({
      username: register_form.username,
      password: register_form.password,
      ...(register_method.value === 'phone'
        ? {
            phone: register_form.phone,
            phone_code: register_form.phone_code,
            email: register_form.email || undefined
          }
        : {
            email: register_form.email,
            email_code: register_form.email_code
          }),
      birthday: register_form.birthday || undefined
    })
    set_submit_state('success')
    toast('注册成功，已自动登录', 'success')
    await redirect_after_auth()
  } catch {
    // 40901/40902/40903 等由 request.ts 统一提示
    set_submit_state('error')
  }
}

/* ------------------------------- 找回密码 ------------------------------- */
async function handle_reset(): Promise<void> {
  clear_errors()
  if (reset_method.value === 'phone') {
    if (!PHONE_PATTERN.test(reset_form.phone)) errors.reset_phone = '请输入正确的手机号'
    if (!reset_form.phone_code) errors.reset_code = '请输入验证码'
  } else {
    if (!EMAIL_PATTERN.test(reset_form.email)) errors.reset_email = '请输入正确的邮箱'
    if (!reset_form.email_code) errors.reset_email_code = '请输入验证码'
  }
  if (reset_form.new_password.length < 8) errors.reset_password = '新密码至少 8 位'
  if (
    errors.reset_phone ||
    errors.reset_code ||
    errors.reset_email ||
    errors.reset_email_code ||
    errors.reset_password
  ) {
    return
  }
  set_submit_state('loading')
  try {
    await auth.resetPassword({
      ...(reset_method.value === 'phone'
        ? { phone: reset_form.phone, phone_code: reset_form.phone_code }
        : { email: reset_form.email, email_code: reset_form.email_code }),
      new_password: reset_form.new_password
    })
    set_submit_state('success')
    toast('密码已重置，请重新登录', 'success')
    mode.value = 'login'
    method.value = 'password'
  } catch {
    // 统一错误提示
    set_submit_state('error')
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
      toast('授权成功，已登录本机', 'success')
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
    toast('授权码已复制', 'success')
  } catch {
    toast('复制失败，请手动选择', 'error')
  }
}

/* --------------------------------- 交互 --------------------------------- */
function setMode(next: PageMode): void {
  mode.value = next
  // 切换页签时清掉上一页的字段错误与按钮结果态
  clear_errors()
  set_submit_state('idle')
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

onBeforeUnmount(() => {
  if (countdown_timer) clearInterval(countdown_timer)
  if (toast_timer) clearTimeout(toast_timer)
  if (submit_timer) clearTimeout(submit_timer)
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
      <div class="lp-stage">
      <aside class="lp-hero">
        <LoginHeroHost />
      </aside>
      <section class="lp-card">
        <h1 class="lp-title" :aria-label="title">
          <AuthTitleHost :text="title" />
        </h1>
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
              <AuthFieldHost
                id="lp_user"
                label="用户名 / 手机号 / 邮箱"
                icon="user"
                autocomplete="username"
                :model-value="login_form.username"
                :error="errors.username"
                @update:model-value="set_field(login_form, 'username', $event)"
              />
              <AuthFieldHost
                id="lp_pwd"
                label="登录密码"
                icon="lock"
                :type="pwd_visible ? 'text' : 'password'"
                autocomplete="current-password"
                right="password"
                :revealed="pwd_visible"
                :model-value="login_form.password"
                :error="errors.password"
                @update:model-value="set_field(login_form, 'password', $event)"
                @right-click="pwd_visible = !pwd_visible"
              />
              <div class="row-between">
                <label class="chk"><input v-model="login_remember" type="checkbox" /><span class="bx"><svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="3" stroke-linecap="round" stroke-linejoin="round"><path d="M20 6 9 17l-5-5" /></svg></span> 7 天内自动登录</label>
                <a class="lnk" href="#" @click.prevent="setMode('reset')">忘记密码？</a>
              </div>
              <AuthSubmitHost
                label="登录控制台"
                loading-text="登录中…"
                success-text="登录成功"
                error-text="登录失败"
                :state="submit_state"
              />
            </form>

            <!-- 手机验证码 -->
            <form v-else-if="method === 'phone'" class="stg" @submit.prevent="handle_login">
              <AuthFieldHost
                id="lp_phone"
                label="手机号"
                icon="phone"
                type="tel"
                inputmode="numeric"
                :maxlength="11"
                autocomplete="tel"
                right="send"
                :send-seconds="countdown"
                :send-disabled="countdown > 0"
                :success="PHONE_PATTERN.test(login_form.phone)"
                :model-value="login_form.phone"
                :error="errors.phone"
                @update:model-value="set_field(login_form, 'phone', $event)"
                @right-click="handle_send_code(login_form.phone, 'login')"
              />
              <AuthFieldHost
                id="lp_phone_code"
                label="6 位验证码"
                icon="shield"
                inputmode="numeric"
                :maxlength="6"
                autocomplete="one-time-code"
                :success="login_form.phone_code.length === 6"
                :model-value="login_form.phone_code"
                :error="errors.phone_code"
                @update:model-value="set_field(login_form, 'phone_code', $event)"
              />
              <p class="form-fine">同一手机号每分钟 1 次、每天 10 次</p>
              <AuthSubmitHost
                label="登录控制台"
                loading-text="登录中…"
                success-text="登录成功"
                error-text="登录失败"
                :state="submit_state"
              />
            </form>

            <!-- 邮箱验证码 -->
            <form v-else class="stg" @submit.prevent="handle_login">
              <AuthFieldHost
                id="lp_email"
                label="邮箱"
                icon="mail"
                type="email"
                autocomplete="email"
                right="send"
                :send-seconds="countdown"
                :send-disabled="countdown > 0"
                :success="EMAIL_PATTERN.test(login_form.email)"
                :model-value="login_form.email"
                :error="errors.email"
                @update:model-value="set_field(login_form, 'email', $event)"
                @right-click="handle_send_code(login_form.email, 'login')"
              />
              <AuthFieldHost
                id="lp_email_code"
                label="6 位验证码"
                icon="shield"
                inputmode="numeric"
                :maxlength="6"
                autocomplete="one-time-code"
                :success="login_form.email_code.length === 6"
                :model-value="login_form.email_code"
                :error="errors.email_code"
                @update:model-value="set_field(login_form, 'email_code', $event)"
              />
              <p class="form-fine">验证码 5 分钟内有效</p>
              <AuthSubmitHost
                label="登录控制台"
                loading-text="登录中…"
                success-text="登录成功"
                error-text="登录失败"
                :state="submit_state"
              />
            </form>

            <p class="auth-foot">还没有账号？ <button type="button" @click="setMode('register')">立即注册</button></p>
          </div>

          <!-- 注册 -->
          <div v-else-if="mode === 'register'" class="lp-view">
            <p class="form-note">手机号与邮箱<strong class="form-strong">均不强制绑定</strong>，任选一种完成验证即可注册。昵称在同一系统内唯一。</p>
            <form class="stg" @submit.prevent="handle_register">
              <div class="lp-methods">
                <div
                  v-for="t in code_channel_tabs"
                  :key="t.value"
                  class="lp-method"
                  :class="{ on: register_method === t.value }"
                  @click="register_method = t.value"
                >
                  {{ t.label }}
                </div>
              </div>
              <template v-if="register_method === 'phone'">
                <AuthFieldHost
                  id="rg_phone"
                  label="手机号"
                  icon="phone"
                  type="tel"
                  inputmode="numeric"
                  :maxlength="11"
                  autocomplete="tel"
                  right="send"
                  :send-seconds="countdown"
                  :send-disabled="countdown > 0"
                  :success="PHONE_PATTERN.test(register_form.phone)"
                  :model-value="register_form.phone"
                  :error="errors.register_phone"
                  @update:model-value="set_field(register_form, 'phone', $event)"
                  @right-click="handle_send_code(register_form.phone, 'register')"
                />
                <AuthFieldHost
                  id="rg_phone_code"
                  label="手机验证码"
                  icon="shield"
                  inputmode="numeric"
                  :maxlength="6"
                  autocomplete="one-time-code"
                  :success="register_form.phone_code.length === 6"
                  :model-value="register_form.phone_code"
                  :error="errors.register_code"
                  @update:model-value="set_field(register_form, 'phone_code', $event)"
                />
                <AuthFieldHost
                  id="rg_email"
                  label="邮箱（可选）"
                  icon="mail"
                  type="email"
                  autocomplete="email"
                  :success="!!register_form.email && EMAIL_PATTERN.test(register_form.email)"
                  :model-value="register_form.email"
                  :error="errors.register_email"
                  @update:model-value="set_field(register_form, 'email', $event)"
                />
              </template>
              <template v-else>
                <AuthFieldHost
                  id="rg_email"
                  label="邮箱"
                  icon="mail"
                  type="email"
                  autocomplete="email"
                  right="send"
                  :send-seconds="countdown"
                  :send-disabled="countdown > 0"
                  :success="EMAIL_PATTERN.test(register_form.email)"
                  :model-value="register_form.email"
                  :error="errors.register_email"
                  @update:model-value="set_field(register_form, 'email', $event)"
                  @right-click="handle_send_code(register_form.email, 'register')"
                />
                <AuthFieldHost
                  id="rg_email_code"
                  label="邮箱验证码"
                  icon="shield"
                  inputmode="numeric"
                  :maxlength="6"
                  autocomplete="one-time-code"
                  :success="register_form.email_code.length === 6"
                  :model-value="register_form.email_code"
                  :error="errors.register_email_code"
                  @update:model-value="set_field(register_form, 'email_code', $event)"
                />
              </template>
              <div class="fld fld--birthday">
                <span class="fld-label">生日（可选）</span>
                <BirthdayPickerHost v-model="register_form.birthday" />
                <small class="fld-hint">填写后需早于今天且年龄大于 8 岁</small>
              </div>
              <AuthFieldHost
                id="rg_name"
                label="昵称（系统内唯一）"
                icon="user"
                :maxlength="50"
                autocomplete="nickname"
                :model-value="register_form.username"
                :error="errors.register_name"
                @update:model-value="set_field(register_form, 'username', $event)"
              />
              <AuthFieldHost
                id="rg_pwd"
                label="设置密码（≥ 8 位）"
                icon="lock"
                :type="rg_pwd_visible ? 'text' : 'password'"
                autocomplete="new-password"
                right="password"
                :revealed="rg_pwd_visible"
                :model-value="register_form.password"
                :error="errors.register_password"
                @update:model-value="set_field(register_form, 'password', $event)"
                @right-click="rg_pwd_visible = !rg_pwd_visible"
              />
              <div class="lp-strength">
                <div class="bars">
                  <i v-for="n in 4" :key="n" :style="{ background: n <= pwd_score ? pwd_color : 'var(--border)' }" />
                </div>
                <small :style="{ color: pwd_color }">{{ pwd_label }}</small>
              </div>
              <AuthFieldHost
                id="rg_pwd2"
                label="再次输入密码"
                icon="lock"
                type="password"
                autocomplete="new-password"
                :success="!!register_pwd2 && register_pwd2 === register_form.password"
                :model-value="register_pwd2"
                :error="errors.register_pwd2"
                @update:model-value="set_confirm_password($event)"
              />
              <label class="chk">
                <input v-model="register_agree" type="checkbox" />
                <span class="bx"><svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="3" stroke-linecap="round" stroke-linejoin="round"><path d="M20 6 9 17l-5-5" /></svg></span>
                我已阅读并同意 <a href="#" @click.prevent>《服务条款》</a> 与 <a href="#" @click.prevent>《隐私协议》</a>
              </label>
              <AuthSubmitHost
                label="创建账号"
                loading-text="创建中…"
                success-text="注册成功"
                error-text="注册失败"
                :state="submit_state"
              />
            </form>
            <p class="auth-foot">已有账号？ <button type="button" @click="setMode('login')">直接登录</button></p>
          </div>

          <!-- 找回密码 -->
          <div v-else-if="mode === 'reset'" class="lp-view">
            <p class="form-note">通过已注册的手机号或邮箱 + 验证码重置密码。</p>
            <form class="stg" @submit.prevent="handle_reset">
              <div class="lp-methods">
                <div
                  v-for="t in code_channel_tabs"
                  :key="t.value"
                  class="lp-method"
                  :class="{ on: reset_method === t.value }"
                  @click="reset_method = t.value"
                >
                  {{ t.label }}
                </div>
              </div>
              <template v-if="reset_method === 'phone'">
                <AuthFieldHost
                  id="fp_phone"
                  label="已注册手机号"
                  icon="phone"
                  type="tel"
                  inputmode="numeric"
                  :maxlength="11"
                  autocomplete="tel"
                  right="send"
                  :send-seconds="countdown"
                  :send-disabled="countdown > 0"
                  :success="PHONE_PATTERN.test(reset_form.phone)"
                  :model-value="reset_form.phone"
                  :error="errors.reset_phone"
                  @update:model-value="set_field(reset_form, 'phone', $event)"
                  @right-click="handle_send_code(reset_form.phone, 'reset_password')"
                />
                <AuthFieldHost
                  id="fp_code"
                  label="6 位验证码"
                  icon="shield"
                  inputmode="numeric"
                  :maxlength="6"
                  autocomplete="one-time-code"
                  :success="reset_form.phone_code.length === 6"
                  :model-value="reset_form.phone_code"
                  :error="errors.reset_code"
                  @update:model-value="set_field(reset_form, 'phone_code', $event)"
                />
              </template>
              <template v-else>
                <AuthFieldHost
                  id="fp_email"
                  label="已注册邮箱"
                  icon="mail"
                  type="email"
                  autocomplete="email"
                  right="send"
                  :send-seconds="countdown"
                  :send-disabled="countdown > 0"
                  :success="EMAIL_PATTERN.test(reset_form.email)"
                  :model-value="reset_form.email"
                  :error="errors.reset_email"
                  @update:model-value="set_field(reset_form, 'email', $event)"
                  @right-click="handle_send_code(reset_form.email, 'reset_password')"
                />
                <AuthFieldHost
                  id="fp_email_code"
                  label="6 位验证码"
                  icon="shield"
                  inputmode="numeric"
                  :maxlength="6"
                  autocomplete="one-time-code"
                  :success="reset_form.email_code.length === 6"
                  :model-value="reset_form.email_code"
                  :error="errors.reset_email_code"
                  @update:model-value="set_field(reset_form, 'email_code', $event)"
                />
              </template>
              <AuthFieldHost
                id="fp_pwd"
                label="新密码（≥ 8 位）"
                icon="lock"
                type="password"
                autocomplete="new-password"
                :success="reset_form.new_password.length >= 8"
                :model-value="reset_form.new_password"
                :error="errors.reset_password"
                @update:model-value="set_field(reset_form, 'new_password', $event)"
              />
              <AuthSubmitHost
                label="重置密码"
                loading-text="重置中…"
                success-text="已重置"
                error-text="重置失败"
                :state="submit_state"
              />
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
      </div>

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
  /* 单色底 + 极淡青色环境光：只做氛围，不抢表单焦点 */
  background:
    radial-gradient(920px 520px at 82% -8%, color-mix(in srgb, var(--vb-cyan) 7%, transparent), transparent 62%),
    radial-gradient(720px 420px at -10% 108%, color-mix(in srgb, var(--vb-cyan) 5%, transparent), transparent 60%),
    var(--bg);
  color: var(--text);
  line-height: var(--lh-base);
  -webkit-font-smoothing: antialiased;
  transition:
    background var(--dur-slow) ease,
    color var(--dur-slow) ease;
}

/* ========================= 2 · 基础 ========================= */
/* 重置用 :where() 把特异性压到 0，后面的组件类才压得住，
   不必像旧稿那样写 `.login-page .auth-submit` 这种补丁。
   注意：必须放过 React 岛（[data-react-island] 内）——beUI 按钮/复选框的
   背景来自 Tailwind 工具类，页面级 `background: none` 会把它们一起抹掉。 */
.login-page :where(a) { color: inherit; text-decoration: none; }
.login-page :where(button, input):not(:where([data-react-island] *)) { font: inherit; color: inherit; }
.login-page :where(button):not(:where([data-react-island] *)) { background: none; border: 0; cursor: pointer; }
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
/* 宽屏下左叙事、右表单；窄屏只留表单，叙事区完全隐藏 */
.lp-stage { display: flex; align-items: center; justify-content: center; width: 100%; }
.lp-hero { display: none; }
.lp-card { width: 100%; max-width: 400px; animation: lpIn var(--dur-slow) var(--ease-out) both; }
.lp-title { font-size: var(--fs-2xl); font-weight: var(--fw-semibold); line-height: var(--lh-tight); letter-spacing: -.01em; text-align: center; color: var(--text); }
.lp-sub { margin-top: var(--sp-2); text-align: center; font-size: var(--fs-base); color: var(--text-2); }
.lp-legal { text-align: center; font-size: var(--fs-xs); color: var(--text-3); }

/* ========================= 5 · 标签页 / 分段控件 ========================= */
.lp-tabs { position: relative; display: grid; grid-template-columns: repeat(4, 1fr); margin: var(--sp-6) 0 var(--sp-4); padding: 2px; border-radius: var(--radius-md); background: var(--surface-2); overflow: hidden; }
.lp-tabs__ind { position: absolute; top: 2px; left: 2px; width: calc((100% - 4px) / 4); height: calc(100% - 4px); border-radius: var(--radius-sm); background: var(--surface); border: 1px solid color-mix(in srgb, var(--vb-cyan) 30%, transparent); box-shadow: var(--shadow-sm); transition: transform var(--dur-mid) var(--ease-out); }
.lp-tab { position: relative; z-index: 1; height: 32px; border-radius: var(--radius-sm); font-size: var(--fs-sm); font-weight: var(--fw-medium); color: var(--text-2); text-align: center; transition: color var(--dur-fast) ease; }
.lp-tab:hover { color: var(--text); }
.lp-tab.on { color: var(--text); font-weight: var(--fw-semibold); }

.lp-views { position: relative; }
.lp-view { display: grid; gap: var(--sp-3); animation: lpView var(--dur-mid) var(--ease-out) both; }
.lp-view > .stg { display: grid; gap: var(--sp-3); }
.lp-methods { display: grid; grid-template-columns: repeat(3, 1fr); gap: var(--sp-1); margin-bottom: var(--sp-4); }
.lp-method { display: grid; place-items: center; height: 32px; border-radius: var(--radius-sm); font-size: var(--fs-sm); font-weight: var(--fw-medium); color: var(--text-2); cursor: pointer; transition: background var(--dur-fast) ease, color var(--dur-fast) ease; }
.lp-method:hover { background: var(--surface-hover); color: var(--text); }
.lp-method.on { background: color-mix(in srgb, var(--vb-cyan) 12%, var(--surface-2)); color: var(--text); font-weight: var(--fw-semibold); box-shadow: inset 0 0 0 1px color-mix(in srgb, var(--vb-cyan) 28%, transparent); }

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
.fld--birthday { display: flex; flex-direction: column; gap: 6px; }
.fld--birthday .fld-label { font-size: var(--fs-xs); color: var(--text-2); }
.fld--birthday .fld-hint { font-size: var(--fs-xs); color: var(--text-3); }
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
.chk .bx svg { width: 11px; height: 11px; color: var(--vb-cyan-contrast); opacity: 0; transform: scale(.6); transition: opacity var(--dur-fast) ease, transform var(--dur-fast) ease; }
.chk input:checked + .bx { background: var(--vb-cyan); border-color: var(--vb-cyan); }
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
.lp-device-code:hover { border-color: color-mix(in srgb, var(--vb-cyan) 42%, transparent); background: var(--surface-3); }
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
/* 宽屏：左侧品牌叙事（彩色扫光标题 + 真实数字），右侧表单 */
@media (min-width: 1024px) {
  .lp-stage {
    display: grid;
    grid-template-columns: minmax(0, 440px) minmax(0, 400px);
    gap: clamp(48px, 7vw, 104px);
    max-width: 960px;
  }
  .lp-hero { position: relative; display: block; }
}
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
