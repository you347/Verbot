<script setup lang="ts">
/**
 * 本文件用途：登录 / 注册 / 找回密码 / 网页授权登录（设备码）页。
 * 设计基准：VerbotPage/verbot-web/dist/verbot-login.html 的「SKYLINE · 晴空蓝」分屏登录页（完全替换）。
 * 依据契约：
 *   - contracts/openapi/java-api.yaml 第二节 auth：登录 password/phone/email；注册 username+password+phone+phone_code；
 *     找回 phone+phone_code+new_password；验证码 6 位/5 分钟、同一 target 60s 不可重发
 *   - contracts/openapi/java-api.yaml 设备授权：/device/code 申请、/device/token 轮询
 * 主要责任：真实认证表单、设备码授权流程编排（申请码 → 网页端登录确认 → 轮询领取 Token）。
 * 注意事项：
 *   1. 本页设计令牌（--brand-* / --sky-* / --bg 等）隔离在 .login-page 作用域内，不污染全局主题；
 *   2. 本页深浅主题独立（localStorage 键 verbot-login-theme），与工作台全局主题互不影响；
 *   3. 页内提示使用设计稿自带 toast；后端错误仍由 request.ts 统一弹出。
 */
import { computed, onBeforeUnmount, onMounted, reactive, ref } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import { useAuthStore } from '@/stores/auth'
import type { DeviceCodeData, DeviceStatus, VerificationScene } from '@/api/auth'
import { pollDeviceToken, requestDeviceCode } from '@/api/auth'

const route = useRoute()
const router = useRouter()
const auth = useAuthStore()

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
const PWD_COLORS = ['#ef4444', '#f59e0b', '#84cc16', '#22c55e']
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
const pwd_color = computed(() => (pwd_score.value ? PWD_COLORS[pwd_score.value - 1] : 'var(--muted)'))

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
    await auth.sendCode({ target, type: scene, area_code: '+86' })
    toast('验证码已发送，5 分钟内有效')
    start_countdown()
  } catch {
    // 错误提示由 request.ts 统一处理（如 42901 请求过于频繁）
  }
}

async function redirect_after_auth(): Promise<void> {
  const redirect = route.query.redirect as string | undefined
  await router.replace(redirect && redirect.startsWith('/') ? redirect : { name: 'dashboard' })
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

/** 本页独立深浅主题（隔离，不写入全局 verbot-theme） */
const login_theme = ref<'light' | 'dark'>('light')
function toggle_theme(): void {
  login_theme.value = login_theme.value === 'dark' ? 'light' : 'dark'
  try {
    localStorage.setItem('verbot-login-theme', login_theme.value)
  } catch {
    /* 忽略存储异常 */
  }
}

/* 品牌面板故事轮播 */
const active_story = ref(0)
let story_timer: ReturnType<typeof setInterval> | null = null

/* 自定义光标 + 氛围光 */
const cur_dot = ref<HTMLElement | null>(null)
const cur_ring = ref<HTMLElement | null>(null)
const cursor_spot = ref<HTMLElement | null>(null)
const cur_label = ref<HTMLElement | null>(null)
let raf_id = 0
let on_mouseover: ((e: MouseEvent) => void) | null = null
let on_mouseenter: (() => void) | null = null
let on_mouseleave: (() => void) | null = null
let on_mousemove: ((e: MouseEvent) => void) | null = null

onMounted(() => {
  const qmode = route.query.mode
  if (qmode === 'login' || qmode === 'register' || qmode === 'reset' || qmode === 'device') {
    setMode(qmode)
  }

  try {
    const saved = localStorage.getItem('verbot-login-theme')
    if (saved === 'dark' || saved === 'light') login_theme.value = saved
  } catch {
    /* 忽略存储异常 */
  }

  const reduce = window.matchMedia?.('(prefers-reduced-motion: reduce)').matches ?? false
  const fine = window.matchMedia?.('(hover:hover) and (pointer:fine)').matches ?? false

  if (!reduce) {
    story_timer = setInterval(() => {
      active_story.value = (active_story.value + 1) % 3
    }, 2600)
  }

  const ring = cur_ring.value
  const dot = cur_dot.value
  const spot = cursor_spot.value
  if (fine && !reduce && ring && dot) {
    document.body.classList.add('lp-cur-on')
    let mx = window.innerWidth / 2
    let my = window.innerHeight / 2
    let rx = mx
    let ry = my
    let dx = mx
    let dy = my
    const move = (e: MouseEvent): void => {
      mx = e.clientX
      my = e.clientY
    }
    on_mousemove = move
    window.addEventListener('mousemove', move)
    const loop = (): void => {
      rx += (mx - rx) * 0.15
      ry += (my - ry) * 0.15
      dx += (mx - dx) * 0.42
      dy += (my - dy) * 0.42
      ring.style.transform = `translate(${rx}px,${ry}px)`
      dot.style.transform = `translate(${dx}px,${dy}px)`
      if (spot) spot.style.transform = `translate(${mx}px,${my}px)`
      raf_id = requestAnimationFrame(loop)
    }
    raf_id = requestAnimationFrame(loop)
    on_mouseover = (e: MouseEvent) => {
      const t = (e.target as HTMLElement)?.closest('[data-cursor],button,a,input,label')
      if (!t) {
        ring.classList.remove('is-hover', 'is-text')
        return
      }
      if (t.tagName === 'INPUT') {
        ring.classList.add('is-text')
        ring.classList.remove('is-hover')
        return
      }
      ring.classList.remove('is-text')
      ring.classList.add('is-hover')
      if (cur_label.value) cur_label.value.textContent = t.getAttribute('data-cursor') || 'click'
    }
    on_mouseleave = () => document.body.classList.remove('lp-cur-on')
    on_mouseenter = () => document.body.classList.add('lp-cur-on')
    document.addEventListener('mouseover', on_mouseover)
    document.addEventListener('mouseleave', on_mouseleave)
    document.addEventListener('mouseenter', on_mouseenter)
  }

  // 磁性按钮 + 水波纹（仅精确指针设备）
  if (fine && !reduce) {
    const magnetic = Array.from(document.querySelectorAll<HTMLElement>('.auth-submit, .auth-soc button'))
    magnetic.forEach((btn) => {
      btn.addEventListener('mousemove', (e) => {
        const r = btn.getBoundingClientRect()
        const x = e.clientX - r.left - r.width / 2
        const y = e.clientY - r.top - r.height / 2
        btn.style.transform = `translate(${(x * 0.16).toFixed(1)}px,${(y * 0.26).toFixed(1)}px)`
      })
      btn.addEventListener('mouseleave', () => {
        btn.style.transform = ''
      })
    })
  }
})

function ripple(e: MouseEvent): void {
  const btn = e.currentTarget as HTMLElement | null
  if (!btn) return
  const r = btn.getBoundingClientRect()
  const s = Math.max(r.width, r.height)
  const sp = document.createElement('span')
  sp.className = 'ripple'
  sp.style.width = `${s}px`
  sp.style.height = `${s}px`
  sp.style.left = `${e.clientX - r.left - s / 2}px`
  sp.style.top = `${e.clientY - r.top - s / 2}px`
  btn.appendChild(sp)
  setTimeout(() => sp.remove(), 720)
}

onBeforeUnmount(() => {
  if (countdown_timer) clearInterval(countdown_timer)
  if (toast_timer) clearTimeout(toast_timer)
  if (story_timer) clearInterval(story_timer)
  stop_device_polling()
  if (raf_id) cancelAnimationFrame(raf_id)
  if (on_mouseover) document.removeEventListener('mouseover', on_mouseover)
  if (on_mouseenter) document.removeEventListener('mouseenter', on_mouseenter)
  if (on_mouseleave) document.removeEventListener('mouseleave', on_mouseleave)
  if (on_mousemove) window.removeEventListener('mousemove', on_mousemove)
  document.body.classList.remove('lp-cur-on')
})
</script>

<template>
  <div class="login-page" :data-theme="login_theme">
    <!-- 背景：极光 + 网格 + 噪点 + 自定义光标 -->
    <div class="lp-aurora" aria-hidden="true">
      <span class="o o1" /><span class="o o2" /><span class="o o3" /><span class="lp-gridbg" />
    </div>
    <div ref="cur_dot" class="cur-dot" aria-hidden="true" />
    <div ref="cur_ring" class="cur-ring" aria-hidden="true"><b ref="cur_label">click</b></div>
    <div ref="cursor_spot" class="cursor-spot" aria-hidden="true" />
    <div class="grain" aria-hidden="true" />

    <header class="lp-nav">
      <span class="brand">
        <span class="brand-mark" aria-hidden="true">
          <span class="brand-mark__glyph" />
        </span>
        <span class="brand-name">Verbot<small>沃博特 Workspace</small></span>
      </span>
      <div class="nav-right">
        <button
          class="icon-btn theme-btn"
          type="button"
          :aria-label="login_theme === 'dark' ? '切换到浅色主题' : '切换到深色主题'"
          @click="toggle_theme"
        >
          <span class="ring" /><span class="dot" />
        </button>
        <a class="btn btn-ghost btn-sm" href="/verbot.html">← 返回 Verbot</a>
      </div>
    </header>

    <main class="lp-main">
      <!-- 左侧品牌面板 -->
      <section class="lp-brand">
        <div class="lp-blob a" /><div class="lp-blob b" />
        <div class="inner">
          <div>
            <h1 data-anim="1">不切屏，<em>指挥你的</em><br />AI Agent 集群</h1>
            <p data-anim="2">登录后即可创建专属智能体、绑定 API Key、配置工作区白名单、查看实时状态。Windows 11 桌面端，语音免切屏控制。</p>
            <div class="lp-stories" data-anim="3">
              <div class="lp-story" :class="{ 'is-on': active_story === 0 }">
                <span class="ic"><svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><path d="M13 2 3 14h7l-1 8 10-12h-7z" /></svg></span>
                <div><b>多 Agent 并行</b><small>DeepSeek / Claude / Browser 一起跑，一屏掌握状态。</small></div>
              </div>
              <div class="lp-story" :class="{ 'is-on': active_story === 1 }">
                <span class="ic"><svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><circle cx="12" cy="12" r="9" /><path d="M12 7v5l3.5 2" /></svg></span>
                <div><b>语音免切屏</b><small>说话就能调度，结果由 TTS 自动播报回来。</small></div>
              </div>
              <div class="lp-story" :class="{ 'is-on': active_story === 2 }">
                <span class="ic"><svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><path d="M12 3l8 4v5c0 4.5-3 7.5-8 9-5-1.5-8-4.5-8-9V7z" /><path d="M9 12l2 2 4-4" /></svg></span>
                <div><b>本地安全沙箱</b><small>工具调用先过白名单，代码隔离执行，安心托付。</small></div>
              </div>
            </div>
          </div>

          <div class="lp-float">
            <div class="lf-head"><span class="lf-dot" /> Verbot 桌面终端 · 运行中</div>
            <div class="agent-row on">
              <span class="av" style="background:linear-gradient(140deg,#5AA9FF,#1B6FE0)" />
              <span class="tx"><b>整理助手</b><small>归档桌面文件 · running</small></span>
              <span class="pill run">运行</span>
            </div>
            <div class="agent-row">
              <span class="av" style="background:linear-gradient(140deg,#38BDF8,#0EA5E9)" />
              <span class="tx"><b>检索助手</b><small>采集网页资料 · idle</small></span>
              <span class="pill idle">空闲</span>
            </div>
            <div class="agent-row">
              <span class="av" style="background:linear-gradient(140deg,#A9BFFF,#5AA9FF)" />
              <span class="tx"><b>开发助手</b><small>监控进程 · standby</small></span>
              <span class="pill wait">待命</span>
            </div>
            <div class="device-eq">
              <i style="animation-delay:0s" /><i style="animation-delay:.15s" /><i style="animation-delay:.3s" /><i style="animation-delay:.45s" />
              <i style="animation-delay:.6s" /><i style="animation-delay:.75s" /><i style="animation-delay:.9s" /><i style="animation-delay:1.05s" />
            </div>
          </div>

          <div class="lp-foot">
            <span>VERBOT · 沃博特</span>
            <span>v2.0 · 2026</span>
          </div>
        </div>
      </section>

      <!-- 右侧表单面板 -->
      <section class="lp-side">
        <div class="lp-mobile-hero" aria-hidden="true">
          <span class="mh-mark"><svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.1" stroke-linecap="round" stroke-linejoin="round"><path d="M12 3l3.2 5.6L21 11l-5.8 2.4L12 19l-3.2-5.6L3 11l5.8-2.4z" /></svg></span>
          <div><b>不切屏，指挥你的 AI Agent 集群</b><small>语音免切屏 · 多 Agent 并行 · 本地安全沙箱</small></div>
        </div>
        <div class="lp-card">
          <h3 id="lpTitle">{{ title }}</h3>
          <p id="lpSub">{{ subtitle }}</p>

          <div class="lp-tabs" :data-on="mode">
            <div class="lp-tabs-ind" :style="{ transform: `translateX(${tab_index * 100}%)` }" />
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
            <div v-if="mode === 'login'" class="lp-view in">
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
                  <label for="lp_user">用户名 / 手机号 / 邮箱</label><span class="ul" />
                </div>
                <div class="fld">
                  <input id="lp_pwd" v-model="login_form.password" :type="pwd_visible ? 'text' : 'password'" placeholder=" " autocomplete="current-password" />
                  <label for="lp_pwd">登录密码</label><span class="ul" />
                  <button type="button" class="eye" :aria-label="pwd_visible ? '隐藏密码' : '显示密码'" @click="pwd_visible = !pwd_visible">
                    <svg v-if="!pwd_visible" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><path d="M2 12s3.5-7 10-7 10 7 10 7-3.5 7-10 7S2 12 2 12z" /><circle cx="12" cy="12" r="3" /></svg>
                    <svg v-else viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><path d="M17.94 17.94A10.07 10.07 0 0 1 12 20c-7 0-11-8-11-8a18.45 18.45 0 0 1 5.06-5.94M9.9 4.24A9.12 9.12 0 0 1 12 4c7 0 11 8 11 8a18.5 18.5 0 0 1-2.16 3.19m-6.72-1.07a3 3 0 1 1-4.24-4.24" /><line x1="1" y1="1" x2="23" y2="23" /></svg>
                  </button>
                </div>
                <div style="display:flex;align-items:center;justify-content:space-between">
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
                  <label for="lp_phone">手机号</label><span class="ul" />
                  <button type="button" class="lp-send" :disabled="countdown > 0" @click="handle_send_code(login_form.phone, 'login')">
                    {{ countdown > 0 ? `${countdown}s 后重试` : '发送验证码' }}
                  </button>
                </div>
                <div class="fld">
                  <input id="lp_phone_code" v-model="login_form.phone_code" maxlength="6" placeholder=" " inputmode="numeric" />
                  <label for="lp_phone_code">6 位验证码</label><span class="ul" />
                </div>
                <p style="font-size:11.5px;color:var(--muted-2);font-family:var(--mono)">同一手机号每分钟 1 次、每天 10 次</p>
                <button type="submit" class="auth-submit" :class="{ 'is-loading': loading }" :disabled="loading" @click="ripple">
                  <span class="lbl">登录控制台</span><span class="sp" />
                  <span class="ck"><svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.5" stroke-linecap="round" stroke-linejoin="round"><path d="M20 6 9 17l-5-5" /></svg></span>
                </button>
              </form>

              <!-- 邮箱验证码 -->
              <form v-else class="stg" @submit.prevent="handle_login">
                <div class="fld">
                  <input id="lp_email" v-model="login_form.email" type="email" placeholder=" " autocomplete="email" />
                  <label for="lp_email">邮箱</label><span class="ul" />
                  <button type="button" class="lp-send" :disabled="countdown > 0" @click="handle_send_code(login_form.email, 'login')">
                    {{ countdown > 0 ? `${countdown}s 后重试` : '发送验证码' }}
                  </button>
                </div>
                <div class="fld">
                  <input id="lp_email_code" v-model="login_form.email_code" maxlength="6" placeholder=" " inputmode="numeric" />
                  <label for="lp_email_code">6 位验证码</label><span class="ul" />
                </div>
                <p style="font-size:11.5px;color:var(--muted-2);font-family:var(--mono)">验证码 5 分钟内有效</p>
                <button type="submit" class="auth-submit" :class="{ 'is-loading': loading }" :disabled="loading" @click="ripple">
                  <span class="lbl">登录控制台</span><span class="sp" />
                  <span class="ck"><svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.5" stroke-linecap="round" stroke-linejoin="round"><path d="M20 6 9 17l-5-5" /></svg></span>
                </button>
              </form>

              <div class="auth-div">其他方式</div>
              <div class="auth-soc">
                <button type="button" @click="toast('第三方登录为演示入口，未接入真实服务')">
                  <svg viewBox="0 0 24 24" fill="currentColor"><path d="M12 .5C5.7.5.5 5.7.5 12c0 5 3.3 9.4 7.8 10.9.6.1.8-.2.8-.6v-2.1c-3.2.7-3.9-1.5-3.9-1.5-.5-1.3-1.3-1.7-1.3-1.7-1-.7.1-.7.1-.7 1.2.1 1.8 1.2 1.8 1.2 1 1.8 2.7 1.3 3.4 1 .1-.8.4-1.3.7-1.6-2.6-.3-5.3-1.3-5.3-5.8 0-1.3.4-2.3 1.2-3.1-.1-.3-.5-1.5.1-3.1 0 0 1-.3 3.2 1.2.9-.3 1.9-.4 2.9-.4s2 .1 2.9.4c2.2-1.5 3.2-1.2 3.2-1.2.6 1.6.2 2.8.1 3.1.8.8 1.2 1.9 1.2 3.1 0 4.5-2.7 5.5-5.3 5.8.4.4.8 1.1.8 2.2v3.3c0 .3.2.7.8.6 4.5-1.5 7.8-5.9 7.8-10.9C23.5 5.7 18.3.5 12 .5z" /></svg>
                  GitHub
                </button>
                <button type="button" @click="toast('第三方登录为演示入口，未接入真实服务')">
                  <svg viewBox="0 0 24 24" fill="currentColor"><path d="M12 2C6.5 2 2 6.5 2 12s4.5 10 10 10 10-4.5 10-10S17.5 2 12 2zm-1 14H8v-7h3v7zm-1.5-8a1.7 1.7 0 1 1 0-3.4 1.7 1.7 0 0 1 0 3.4zM18 16h-3v-3.5c0-.9-.3-1.5-1.2-1.5-.6 0-1 .4-1.2.9-.1.2-.1.5-.1.8V16h-3v-7h3v1c.4-.7 1.1-1.5 2.5-1.5 1.8 0 3 1.2 3 3.7V16z" /></svg>
                  企业微信
                </button>
                <button type="button" @click="toast('第三方登录为演示入口，未接入真实服务')">
                  <svg viewBox="0 0 24 24" fill="currentColor"><circle cx="12" cy="12" r="10" /></svg>
                  飞书
                </button>
              </div>

              <p class="auth-foot">还没有账号？ <button type="button" @click="setMode('register')">立即注册</button></p>
            </div>

            <!-- 注册 -->
            <div v-else-if="mode === 'register'" class="lp-view in">
              <p style="font-size:12.5px;color:var(--muted);line-height:1.6">注册时<strong style="color:var(--brand-600)">手机号必填</strong>，邮箱为推荐但可选。昵称在同一系统内唯一。</p>
              <form class="stg" @submit.prevent="handle_register">
                <div class="fld">
                  <input id="rg_phone" v-model="register_form.phone" type="tel" placeholder=" " maxlength="11" inputmode="numeric" />
                  <label for="rg_phone">手机号（必填）</label><span class="ul" />
                  <button type="button" class="lp-send" :disabled="countdown > 0" @click="handle_send_code(register_form.phone, 'register')">
                    {{ countdown > 0 ? `${countdown}s 后重试` : '发送验证码' }}
                  </button>
                </div>
                <div class="fld">
                  <input id="rg_phone_code" v-model="register_form.phone_code" maxlength="6" placeholder=" " inputmode="numeric" />
                  <label for="rg_phone_code">手机验证码</label><span class="ul" />
                </div>
                <div class="fld">
                  <input id="rg_email" v-model="register_form.email" type="email" placeholder=" " autocomplete="email" />
                  <label for="rg_email">邮箱（可选）</label><span class="ul" />
                </div>
                <div class="fld">
                  <input id="rg_name" v-model="register_form.username" type="text" placeholder=" " maxlength="50" />
                  <label for="rg_name">昵称（系统内唯一）</label><span class="ul" />
                </div>
                <div class="fld">
                  <input id="rg_pwd" v-model="register_form.password" :type="rg_pwd_visible ? 'text' : 'password'" placeholder=" " autocomplete="new-password" />
                  <label for="rg_pwd">设置密码（≥ 8 位）</label><span class="ul" />
                  <button type="button" class="eye" :aria-label="rg_pwd_visible ? '隐藏密码' : '显示密码'" @click="rg_pwd_visible = !rg_pwd_visible">
                    <svg v-if="!rg_pwd_visible" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><path d="M2 12s3.5-7 10-7 10 7 10 7-3.5 7-10 7S2 12 2 12z" /><circle cx="12" cy="12" r="3" /></svg>
                    <svg v-else viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><path d="M17.94 17.94A10.07 10.07 0 0 1 12 20c-7 0-11-8-11-8a18.45 18.45 0 0 1 5.06-5.94M9.9 4.24A9.12 9.12 0 0 1 12 4c7 0 11 8 11 8a18.5 18.5 0 0 1-2.16 3.19m-6.72-1.07a3 3 0 1 1-4.24-4.24" /><line x1="1" y1="1" x2="23" y2="23" /></svg>
                  </button>
                </div>
                <div class="lp-strength">
                  <div class="bars">
                    <i v-for="n in 4" :key="n" :style="{ background: n <= pwd_score ? pwd_color : 'var(--line)' }" />
                  </div>
                  <small :style="{ color: pwd_color }">{{ pwd_label }}</small>
                </div>
                <div class="fld">
                  <input id="rg_pwd2" v-model="register_pwd2" type="password" placeholder=" " autocomplete="new-password" />
                  <label for="rg_pwd2">再次输入密码</label><span class="ul" />
                </div>
                <label class="chk" style="margin-top:2px">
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
            <div v-else-if="mode === 'reset'" class="lp-view in">
              <p style="font-size:12.5px;color:var(--muted);line-height:1.6">通过已注册的手机号 + 验证码重置密码。</p>
              <form class="stg" @submit.prevent="handle_reset">
                <div class="fld">
                  <input id="fp_phone" v-model="reset_form.phone" type="tel" placeholder=" " maxlength="11" inputmode="numeric" />
                  <label for="fp_phone">已注册手机号</label><span class="ul" />
                  <button type="button" class="lp-send" :disabled="countdown > 0" @click="handle_send_code(reset_form.phone, 'reset_password')">
                    {{ countdown > 0 ? `${countdown}s 后重试` : '发送验证码' }}
                  </button>
                </div>
                <div class="fld">
                  <input id="fp_code" v-model="reset_form.phone_code" maxlength="6" placeholder=" " inputmode="numeric" />
                  <label for="fp_code">6 位验证码</label><span class="ul" />
                </div>
                <div class="fld">
                  <input id="fp_pwd" v-model="reset_form.new_password" type="password" placeholder=" " autocomplete="new-password" />
                  <label for="fp_pwd">新密码（≥ 8 位）</label><span class="ul" />
                </div>
                <button type="submit" class="auth-submit" :class="{ 'is-loading': loading }" :disabled="loading" @click="ripple">
                  <span class="lbl">重置密码</span><span class="sp" />
                  <span class="ck"><svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.5" stroke-linecap="round" stroke-linejoin="round"><path d="M20 6 9 17l-5-5" /></svg></span>
                </button>
              </form>
              <p class="auth-foot">想起密码了？ <button type="button" @click="setMode('login')">返回登录</button></p>
            </div>

            <!-- 网页授权（设备码） -->
            <div v-else class="lp-view in">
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
        </div>
      </section>
    </main>

    <div class="lp-toast" :class="{ show: !!toast_msg }">{{ toast_msg }}</div>
  </div>
</template>

<style scoped>
/* ==========================================================================
   本页为「SKYLINE · 晴空蓝」登录页（源自 VerbotPage/verbot-web/dist/verbot-login.html）。
   设计令牌全部限定在 .login-page 作用域内，避免污染应用全局主题（theme.css）。
   ========================================================================== */

/* ========================= 1 · 令牌 ========================= */
.login-page {
  --brand-300: #8FC2FF; --brand-400: #5AA9FF; --brand-500: #2E8BF6; --brand-600: #1B6FE0;
  --sky-400: #38BDF8; --sky-500: #0EA5E9; --lake-500: #22D3EE;
  --acc-orange: #FF8A3C; --acc-orange-deep: #F97316; --acc-green: #34C759; --acc-green-deep: #22A45D;
  --peri: #A9BFFF; --peri-deep: #7C9CFF;
  --bg: #F2F7FE; --bg-2: #E6EFFC; --bg-3: #FFFFFF;
  --surface: rgba(255, 255, 255, .72); --surface-2: rgba(255, 255, 255, .88); --surface-solid: #FFFFFF;
  --stroke: rgba(255, 255, 255, .9); --line: rgba(14, 42, 77, .1); --line-2: rgba(14, 42, 77, .06);
  --text: #0E2A4D; --text-2: #274B73; --muted: #5A7392; --muted-2: #8496AE;
  --glow: rgba(46, 139, 246, .32);
  --shadow-lg: 0 40px 90px -44px rgba(14, 42, 77, .35);
  --shadow-md: 0 22px 50px -28px rgba(14, 42, 77, .28);
  --nav-bg: rgba(255, 255, 255, .78);
  --ease: cubic-bezier(.22, .61, .36, 1);
  --ease-out: cubic-bezier(.16, 1, .3, 1);
  --mono: ui-monospace, "SF Mono", "JetBrains Mono", Menlo, Consolas, monospace;
  --r-xs: 10px; --r-sm: 14px; --r-md: 20px; --r-lg: 26px; --r-xl: 34px; --r-pill: 999px;
  position: relative;
  min-height: 100vh;
  min-height: 100dvh;
  overflow-x: hidden;
  font-family: var(--font-ui);
  background: var(--bg-3);
  color: var(--text);
  line-height: 1.6;
  -webkit-font-smoothing: antialiased;
  transition: background .4s var(--ease), color .4s var(--ease);
}
.login-page[data-theme="dark"] {
  --bg: #0B1B33; --bg-2: #102342; --bg-3: #081426;
  --surface: rgba(148, 185, 255, .06); --surface-2: rgba(148, 185, 255, .09); --surface-solid: #0F2140;
  --stroke: rgba(148, 185, 255, .14); --line: rgba(148, 185, 255, .13); --line-2: rgba(148, 185, 255, .08);
  --text: #E8F2FF; --text-2: #C4D9F5; --muted: #8AA3C4; --muted-2: #5E7A9E;
  --glow: rgba(90, 169, 255, .38);
  --shadow-lg: 0 40px 90px -44px rgba(0, 0, 0, .7);
  --shadow-md: 0 22px 50px -28px rgba(0, 0, 0, .6);
  --nav-bg: rgba(10, 24, 48, .72);
  --peri: #5E7BB8; --peri-deep: #7C9CFF;
}

/* ========================= 2 · 基础 ========================= */
.login-page a { color: inherit; text-decoration: none; }
.login-page button { font: inherit; color: inherit; background: none; border: 0; cursor: pointer; }
.login-page input { font: inherit; color: inherit; }
.login-page ::selection { background: var(--brand-400); color: #fff; }
.login-page :focus-visible { outline: 2px solid var(--brand-500); outline-offset: 3px; border-radius: 6px; }

/* ========================= 3 · 浮层（光标 / 氛围光 / 噪点） ========================= */
.cur-dot, .cur-ring { position: fixed; top: 0; left: 0; pointer-events: none; z-index: 9999; opacity: 0; will-change: transform; }
.cur-dot { width: 7px; height: 7px; border-radius: 50%; background: var(--brand-500); margin: -3.5px 0 0 -3.5px; }
.cur-ring { width: 38px; height: 38px; margin: -19px 0 0 -19px; border-radius: 50%; border: 1.5px solid color-mix(in srgb, var(--brand-500) 55%, transparent); display: flex; align-items: center; justify-content: center; transition: width .35s var(--ease-out), height .35s var(--ease-out), margin .35s var(--ease-out), background .35s var(--ease), border-color .35s var(--ease); }
.cur-ring b { font-size: 10px; font-weight: var(--fw-bold); letter-spacing: .5px; color: #fff; opacity: 0; transition: opacity .25s var(--ease); white-space: nowrap; }
body.lp-cur-on .cur-dot, body.lp-cur-on .cur-ring { opacity: 1; }
.cur-ring.is-hover { width: 64px; height: 64px; margin: -32px 0 0 -32px; background: color-mix(in srgb, var(--brand-500) 14%, transparent); border-color: var(--brand-400); }
.cur-ring.is-hover b { opacity: 1; }
.cur-ring.is-text { width: 4px; height: 34px; margin: -17px 0 0 -2px; border-radius: 3px; background: var(--brand-500); border-color: transparent; }
@media (hover: none), (pointer: coarse) { .cur-dot, .cur-ring { display: none; } }
.cursor-spot { position: fixed; top: 0; left: 0; width: 360px; height: 360px; margin: -180px 0 0 -180px; border-radius: 50%; pointer-events: none; z-index: 0; opacity: .8; background: radial-gradient(circle, color-mix(in srgb, var(--brand-400) 16%, transparent) 0%, transparent 62%); transition: opacity .6s var(--ease); will-change: transform; }
.grain { position: fixed; inset: 0; z-index: 1200; pointer-events: none; opacity: .05; mix-blend-mode: multiply; background-image: url("data:image/svg+xml,%3Csvg xmlns='http://www.w3.org/2000/svg' width='120' height='120'%3E%3Cfilter id='n'%3E%3CfeTurbulence type='fractalNoise' baseFrequency='.85' numOctaves='2'/%3E%3C/filter%3E%3Crect width='120' height='120' filter='url(%23n)' opacity='.5'/%3E%3C/svg%3E"); }
.login-page[data-theme="dark"] .grain { mix-blend-mode: screen; opacity: .07; }

/* ========================= 4 · 顶部导航条 ========================= */
.lp-nav { position: sticky; top: 14px; z-index: 50; display: flex; align-items: center; justify-content: space-between; gap: 14px; padding: 10px 12px 10px 20px; width: calc(100% - 28px); max-width: 1240px; margin: 14px auto 0; border-radius: var(--r-pill); background: var(--nav-bg); backdrop-filter: blur(20px) saturate(160%); -webkit-backdrop-filter: blur(20px) saturate(160%); border: 1px solid var(--line-2); box-shadow: 0 18px 44px -22px rgba(14, 42, 77, .28); }
.brand { display: flex; align-items: center; gap: 11px; flex: none; }
.brand-mark { width: 38px; height: 38px; border-radius: 13px; display: grid; place-items: center; flex: none; background: linear-gradient(140deg, var(--brand-400), var(--brand-600)); color: #fff; box-shadow: 0 14px 28px -12px var(--glow); }
.brand-mark svg { width: 21px; height: 21px; }
/* 真实品牌 mark：蓝底块内用 mask 填白，尺寸对齐原 SVG 占位 */
.brand-mark__glyph { width: 22px; height: 22px; background: #fff; -webkit-mask: url('@/assets/brand/verbot-mark.png') center / contain no-repeat; mask: url('@/assets/brand/verbot-mark.png') center / contain no-repeat; }
.brand-name { font-size: 17px; font-weight: 800; letter-spacing: -.4px; line-height: 1.15; color: var(--text); }
.brand-name small { display: block; font-size: 9.5px; font-weight: var(--fw-semibold); letter-spacing: 1.6px; color: var(--muted); text-transform: uppercase; }
.nav-right { display: flex; align-items: center; gap: 10px; flex: none; }
.icon-btn { width: 38px; height: 38px; border-radius: 13px; display: grid; place-items: center; background: var(--surface); border: 1px solid var(--line-2); backdrop-filter: blur(12px); color: var(--text-2); transition: all .35s var(--ease); }
.icon-btn:hover { color: var(--brand-600); border-color: var(--brand-300); transform: translateY(-2px); }
.theme-btn { position: relative; }
.theme-btn .ring { position: absolute; width: 20px; height: 20px; border-radius: 50%; border: 2px solid currentColor; opacity: .55; clip-path: inset(0 50% 0 0); transition: clip-path .45s var(--ease); }
.login-page[data-theme="dark"] .theme-btn .ring { clip-path: inset(0 0 0 0); }
.theme-btn .dot { position: absolute; width: 8px; height: 8px; border-radius: 50%; background: currentColor; transform: translate(6px, -6px); transition: transform .45s var(--ease); }
.login-page[data-theme="dark"] .theme-btn .dot { transform: translate(-6px, 6px); }

/* ========================= 5 · 按钮 ========================= */
.btn { position: relative; display: inline-flex; align-items: center; justify-content: center; gap: 9px; height: 48px; padding: 0 26px; border-radius: var(--r-pill); font-size: 14.5px; font-weight: var(--fw-bold); letter-spacing: .2px; overflow: hidden; transition: transform .45s var(--ease-out), box-shadow .45s var(--ease), filter .35s var(--ease), background .3s var(--ease), color .3s var(--ease), border-color .3s var(--ease); }
.btn-ghost { color: var(--text); background: var(--surface); border: 1px solid var(--line); backdrop-filter: blur(14px); -webkit-backdrop-filter: blur(14px); }
.btn-ghost:hover { border-color: var(--brand-300); color: var(--brand-600); }
.btn-sm { height: 40px; padding: 0 19px; font-size: 13.5px; }
.ripple { position: absolute; border-radius: 50%; transform: scale(0); pointer-events: none; background: rgba(255, 255, 255, .5); animation: ripple .7s var(--ease-out) forwards; }
.btn-ghost .ripple, .auth-soc button .ripple, .lp-send .ripple { background: color-mix(in srgb, var(--brand-500) 24%, transparent); }
@keyframes ripple { to { transform: scale(2.6); opacity: 0; } }
@keyframes spin { to { transform: rotate(360deg); } }

/* ========================= 6 · 表单控件 ========================= */
.fld { position: relative; }
.fld input { width: 100%; height: 54px; padding: 16px 46px 4px 42px; border-radius: var(--r-sm); border: 1px solid var(--line); background: var(--bg-3); color: var(--text); font-size: 14.5px; transition: border-color .3s var(--ease), box-shadow .3s var(--ease), background .3s var(--ease); }
.fld label { position: absolute; left: 42px; top: 16px; font-size: 14px; color: var(--muted); pointer-events: none; transform-origin: left top; transition: all .3s var(--ease-out); }
.fld input:focus { outline: none; border-color: var(--brand-500); box-shadow: 0 0 0 4px color-mix(in srgb, var(--brand-500) 14%, transparent); background: var(--surface-solid); }
.fld input:focus ~ label, .fld input:not(:placeholder-shown) ~ label { top: 7px; font-size: 10.5px; font-weight: var(--fw-bold); letter-spacing: .4px; color: var(--brand-600); }
.fld .ul { position: absolute; left: 0; right: 0; bottom: 0; height: 2px; border-radius: 2px; background: var(--brand-500); transform: scaleX(0); transition: transform .35s var(--ease-out); }
.fld input:focus ~ .ul { transform: scaleX(1); }
.fld .eye { position: absolute; right: 8px; top: 50%; transform: translateY(-50%); width: 34px; height: 34px; border-radius: 10px; display: grid; place-items: center; color: var(--muted-2); background: transparent; border: 0; cursor: pointer; transition: color .3s; }
.fld .eye:hover { color: var(--brand-600); }
.fld .eye svg { width: 18px; height: 18px; }
.fld:has(> .lp-send) input { padding-right: 120px; }
.chk { display: inline-flex; align-items: center; gap: 9px; font-size: 13px; color: var(--muted); cursor: pointer; user-select: none; }
.chk input { position: absolute; opacity: 0; width: 0; height: 0; }
.chk .bx { width: 19px; height: 19px; border-radius: 6px; flex: none; border: 1.5px solid var(--line); background: var(--bg-3); display: grid; place-items: center; transition: all .3s var(--ease); }
.chk .bx svg { width: 12px; height: 12px; color: #fff; opacity: 0; transform: scale(.5); transition: all .25s var(--ease-out); }
.chk input:checked + .bx { background: var(--brand-500); border-color: var(--brand-500); }
.chk input:checked + .bx svg { opacity: 1; transform: none; }
.lnk { font-size: 13px; font-weight: var(--fw-semibold); color: var(--brand-600); }
.lnk:hover { text-decoration: underline; }

/* ========================= 7 · 提交 / 分隔 / 三方 / 页脚 ========================= */
.auth-submit { position: relative; width: 100%; height: 52px; border-radius: var(--r-pill); overflow: hidden; color: #fff; font-size: 15px; font-weight: 800; letter-spacing: .3px; background: linear-gradient(120deg, var(--brand-500), var(--sky-400)); box-shadow: 0 20px 42px -18px var(--glow); transition: transform .45s var(--ease-out), box-shadow .45s var(--ease), filter .35s var(--ease); }
.auth-submit:hover { filter: brightness(1.06); box-shadow: 0 26px 54px -18px var(--glow); }
.auth-submit .lbl { transition: opacity .3s var(--ease); }
.auth-submit .sp { position: absolute; inset: 0; margin: auto; width: 20px; height: 20px; border-radius: 50%; border: 2.5px solid rgba(255, 255, 255, .35); border-top-color: #fff; opacity: 0; animation: spin .8s linear infinite; }
.auth-submit .ck { position: absolute; inset: 0; display: grid; place-items: center; opacity: 0; }
.auth-submit .ck svg { width: 24px; height: 24px; }
.auth-submit.is-loading .lbl { opacity: 0; }
.auth-submit.is-loading .sp { opacity: 1; }
.auth-submit:disabled { cursor: default; }
.auth-div { display: flex; align-items: center; gap: 12px; font-size: 11.5px; color: var(--muted-2); font-family: var(--mono); letter-spacing: 1px; }
.auth-div::before, .auth-div::after { content: ""; flex: 1; height: 1px; background: var(--line); }
.auth-soc { display: grid; grid-template-columns: repeat(3, 1fr); gap: 9px; }
.auth-soc button { position: relative; display: flex; align-items: center; justify-content: center; gap: 8px; height: 46px; border-radius: var(--r-sm); overflow: hidden; background: var(--bg); border: 1px solid var(--line-2); font-size: 13px; font-weight: var(--fw-bold); color: var(--text-2); transition: all .35s var(--ease); }
.auth-soc button:hover { border-color: var(--brand-300); color: var(--brand-600); transform: translateY(-2px); }
.auth-soc svg { width: 17px; height: 17px; flex: none; }
.auth-foot { font-size: 13px; color: var(--muted); text-align: center; }
.auth-foot button { font-size: 13px; font-weight: var(--fw-bold); color: var(--brand-600); }
.auth-foot button:hover { text-decoration: underline; }
.link-btn { width: 100%; padding: 6px 0; font-size: 13px; font-weight: var(--fw-bold); color: var(--brand-600); text-align: center; }
.link-btn:hover { text-decoration: underline; }

/* ========================= 8 · 复用行（浮动状态卡） ========================= */
.agent-row { display: flex; align-items: center; gap: 12px; padding: 12px 14px; border-radius: 15px; background: #fff; border: 1px solid var(--line-2); }
.agent-row .av { width: 34px; height: 34px; border-radius: 11px; flex: none; box-shadow: 0 8px 16px -8px rgba(14, 42, 77, .35); }
.agent-row .tx { flex: 1; min-width: 0; }
.agent-row .tx b { font-size: 13.5px; display: block; color: var(--text); }
.agent-row .tx small { font-size: 11.5px; color: var(--muted); }
.agent-row .pill { margin-left: auto; flex: none; display: inline-flex; align-items: center; gap: 6px; font-family: var(--mono); font-size: 10px; font-weight: var(--fw-bold); padding: 4px 10px; border-radius: var(--r-pill); }
.agent-row .pill::before { content: ""; width: 6px; height: 6px; border-radius: 50%; flex: none; }
.agent-row .pill.run { color: var(--acc-green-deep); background: color-mix(in srgb, var(--acc-green) 12%, #fff); }
.agent-row .pill.run::before { background: var(--acc-green); box-shadow: 0 0 8px color-mix(in srgb, var(--acc-green) 80%, transparent); }
.agent-row .pill.wait { color: var(--brand-600); background: color-mix(in srgb, var(--brand-500) 10%, #fff); }
.agent-row .pill.wait::before { background: var(--brand-500); }
.agent-row .pill.idle { color: var(--muted); background: var(--bg); }
.agent-row .pill.idle::before { background: var(--muted-2); }
.agent-row.on { border-color: color-mix(in srgb, var(--brand-500) 32%, transparent); background: color-mix(in srgb, var(--brand-500) 5%, #fff); }
.device-eq { display: flex; align-items: flex-end; gap: 4px; height: 44px; margin-top: auto; padding-top: 10px; }
.device-eq i { flex: 1; border-radius: 4px 4px 0 0; background: linear-gradient(180deg, var(--brand-400), var(--sky-400)); opacity: .75; animation: eqWave 1.3s var(--ease) infinite alternate; }
@keyframes eqWave { from { height: 18%; } to { height: 100%; } }
@keyframes pulse { 0%, 100% { opacity: 1; } 50% { opacity: .3; } }

/* ========================= 9 · 极光背景 ========================= */
.lp-aurora { position: fixed; inset: 0; z-index: 0; overflow: hidden; pointer-events: none; }
.lp-aurora .o { position: absolute; border-radius: 50%; filter: blur(70px); opacity: .5; will-change: transform; }
.lp-aurora .o1 { width: 44vmax; height: 44vmax; left: -14vmax; top: -16vmax; background: radial-gradient(circle, #8FC2FF, transparent 62%); animation: lpDrift1 24s var(--ease) infinite alternate; }
.lp-aurora .o2 { width: 40vmax; height: 40vmax; right: -12vmax; top: 20vmax; background: radial-gradient(circle, #38BDF8, transparent 62%); opacity: .42; animation: lpDrift2 28s var(--ease) infinite alternate; }
.lp-aurora .o3 { width: 36vmax; height: 36vmax; left: 30vmax; bottom: -18vmax; background: radial-gradient(circle, #5AA9FF, transparent 62%); opacity: .38; animation: lpDrift3 32s var(--ease) infinite alternate; }
.login-page[data-theme="dark"] .lp-aurora .o { opacity: .4; }
.lp-aurora .lp-gridbg { position: absolute; inset: 0; opacity: .55; background-image: linear-gradient(var(--line-2) 1px, transparent 1px), linear-gradient(90deg, var(--line-2) 1px, transparent 1px); background-size: 46px 46px; mask-image: radial-gradient(72% 62% at 50% 40%, #000, transparent 82%); -webkit-mask-image: radial-gradient(72% 62% at 50% 40%, #000, transparent 82%); }
@keyframes lpDrift1 { to { transform: translate3d(9vmax, 7vmax, 0) scale(1.12); } }
@keyframes lpDrift2 { to { transform: translate3d(-10vmax, 6vmax, 0) scale(1.08); } }
@keyframes lpDrift3 { to { transform: translate3d(7vmax, -9vmax, 0) scale(1.16); } }

/* ========================= 10 · 主布局 ========================= */
.lp-main { position: relative; z-index: 1; min-height: calc(100dvh - 63px); display: grid; grid-template-columns: 1.02fr 1fr; }
.lp-brand { position: relative; overflow: hidden; padding: 56px clamp(36px, 5vw, 76px); color: #fff; display: flex; flex-direction: column; justify-content: space-between; background: linear-gradient(180deg, rgba(10, 36, 74, .32), rgba(10, 36, 74, .14)), url("/landscape.jpg") center/cover no-repeat; }
.login-page[data-theme="dark"] .lp-brand { background: linear-gradient(180deg, rgba(4, 12, 28, .64), rgba(4, 12, 28, .4)), url("/landscape.jpg") center/cover no-repeat; }
.lp-blob { position: absolute; border-radius: 50%; filter: blur(70px); opacity: .42; pointer-events: none; }
.lp-blob.a { width: 380px; height: 380px; top: -130px; left: -110px; background: radial-gradient(circle, #8FC2FF, transparent 65%); }
.lp-blob.b { width: 440px; height: 440px; bottom: -180px; right: -150px; background: radial-gradient(circle, #38BDF8, transparent 65%); }
.lp-brand .inner { position: relative; z-index: 2; display: flex; flex-direction: column; height: 100%; }
.lp-brand h1 { font-size: clamp(26px, 2.8vw, 38px); font-weight: 800; letter-spacing: -1px; line-height: 1.25; color: #fff; text-shadow: 0 3px 24px rgba(8, 28, 60, .35); }
.lp-brand h1 em { font-style: normal; font-weight: var(--fw-bold); color: #8fdcf7; }
.lp-brand p { color: rgba(255, 255, 255, .85); line-height: 1.8; font-size: 14.5px; margin-top: 14px; max-width: 420px; text-shadow: 0 2px 12px rgba(8, 28, 60, .35); }
.lp-stories { display: flex; flex-direction: column; gap: 12px; margin-top: 32px; }
.lp-story { display: flex; gap: 13px; align-items: flex-start; padding: 14px 16px; border-radius: 16px; background: rgba(255, 255, 255, .12); border: 1px solid rgba(255, 255, 255, .22); backdrop-filter: blur(12px); -webkit-backdrop-filter: blur(12px); transition: transform .5s var(--ease-out), background .5s var(--ease), border-color .5s var(--ease); }
.lp-story.is-on { transform: translateX(6px); border-color: rgba(143, 194, 255, .5); background: rgba(255, 255, 255, .16); }
.lp-story .ic { width: 36px; height: 36px; border-radius: 11px; display: grid; place-items: center; background: rgba(143, 194, 255, .24); color: #DCEBFF; flex: none; }
.lp-story .ic svg { width: 18px; height: 18px; }
.lp-story b { display: block; font-size: 14px; margin-bottom: 3px; color: #fff; }
.lp-story small { font-size: 12.5px; color: rgba(255, 255, 255, .78); line-height: 1.6; }
.lp-foot { position: relative; z-index: 2; display: flex; justify-content: space-between; align-items: center; gap: 14px; flex-wrap: wrap; margin-top: auto; padding-top: 18px; border-top: 1px solid rgba(255, 255, 255, .22); font-size: 12px; color: rgba(255, 255, 255, .6); font-family: var(--mono); }
.lp-side { display: grid; place-items: center; padding: 44px clamp(18px, 4vw, 46px); }

/* ========================= 11 · 玻璃卡片 / 标签页 ========================= */
.lp-card { position: relative; isolation: isolate; width: 100%; max-width: 440px; padding: 32px; border-radius: var(--r-lg); background: var(--surface-solid); border: 1px solid var(--line-2); backdrop-filter: blur(26px) saturate(160%); -webkit-backdrop-filter: blur(26px) saturate(160%); box-shadow: var(--shadow-lg); }
@supports not (backdrop-filter: blur(1px)) { .lp-card { background: var(--bg-3); box-shadow: var(--shadow-lg); } }
#lpTitle { text-align: center; width: 100%; font-size: 21px; font-weight: 800; letter-spacing: -.4px; color: var(--text); }
#lpSub { text-align: center; width: 100%; font-size: 13.5px; color: var(--muted); margin: 8px 0 4px; }

.lp-tabs { position: relative; display: grid; grid-template-columns: repeat(4, 1fr); padding: 5px; border-radius: var(--r-pill); background: var(--bg-2); border: 1px solid var(--line-2); margin: 16px 0 20px; overflow: hidden; }
.lp-tabs-ind { position: absolute; top: 5px; left: 5px; width: calc((100% - 10px) / 4); height: calc(100% - 10px); border-radius: 10px; background: var(--surface-solid); box-shadow: var(--shadow-md); transition: transform .44s var(--ease-out); }
.lp-tab { position: relative; z-index: 2; padding: 10px 0; border-radius: 10px; font-size: 13px; font-weight: var(--fw-bold); color: var(--muted-2); transition: color .3s var(--ease); text-align: center; }
.lp-tab.on { color: var(--brand-600); }
.login-page[data-theme="dark"] .lp-tab.on { color: var(--brand-300); }

.lp-views { position: relative; }
.lp-view { display: grid; gap: 13px; }
.lp-view .stg { display: grid; gap: 13px; }
.lp-methods { display: grid; grid-template-columns: repeat(3, 1fr); gap: 6px; padding: 4px; border-radius: var(--r-pill); background: var(--bg-2); border: 1px solid var(--line-2); margin-bottom: 10px; }
.lp-method { position: relative; padding: 8px 0; border-radius: 8px; font-size: 12.5px; font-weight: var(--fw-bold); color: var(--muted-2); transition: color .3s, background .3s; cursor: pointer; text-align: center; }
.lp-method.on { color: var(--brand-600); background: var(--surface-solid); box-shadow: 0 4px 12px -6px var(--glow); }
.login-page[data-theme="dark"] .lp-method.on { color: var(--brand-300); }

.lp-send { position: absolute; right: 6px; top: 50%; transform: translateY(-50%); height: 40px; padding: 0 12px; border-radius: 10px; font-size: 12px; font-weight: var(--fw-bold); color: var(--brand-600); background: var(--line-2); transition: background .25s, color .25s; border: 0; cursor: pointer; overflow: hidden; }
.lp-send:hover:not(:disabled) { background: color-mix(in srgb, var(--brand-500) 18%, transparent); }
.lp-send:disabled { color: var(--muted-2); cursor: not-allowed; background: transparent; }
.login-page[data-theme="dark"] .lp-send { color: var(--brand-300); }

.lp-strength { display: flex; align-items: center; gap: 9px; margin-top: -2px; padding: 0 4px; }
.lp-strength .bars { display: flex; gap: 4px; flex: 1; }
.lp-strength .bars i { flex: 1; height: 3px; border-radius: 3px; background: var(--line); transition: background .3s; }
.lp-strength small { font-size: 11px; color: var(--muted); font-family: var(--mono); }

/* 居中排版（与源登录页一致） */
.lp-view p { text-align: center; }
.login-page .fld input { padding: 23px 46px 9px; text-align: center; }
.login-page .fld label { left: 0; right: 0; text-align: center; transform-origin: center; }
.login-page .fld input:focus ~ label,
.login-page .fld input:not(:placeholder-shown) ~ label { left: 0; right: 0; text-align: center; transform-origin: center; }
.login-page .fld:has(> .lp-send) input { padding-right: 120px; }

/* ========================= 12 · 移动端品牌条 ========================= */
.lp-mobile-hero { display: none; }

/* ========================= 13 · 网页授权（设备码） ========================= */
.lp-device-banner { display: flex; gap: 10px; align-items: flex-start; padding: 13px 14px; border-radius: 14px; background: color-mix(in srgb, var(--brand-500) 8%, transparent); border: 1px solid color-mix(in srgb, var(--brand-500) 20%, transparent); font-size: 12.5px; color: var(--text-2); line-height: 1.65; }
.lp-device-banner .ico { width: 30px; height: 30px; border-radius: 9px; flex: none; display: grid; place-items: center; background: color-mix(in srgb, var(--brand-500) 14%, transparent); color: var(--brand-600); }
.lp-device-banner .ico svg { width: 16px; height: 16px; }
.lp-device-code { display: flex; align-items: center; justify-content: space-between; gap: 12px; padding: 16px 18px; border-radius: 16px; background: var(--bg-2); border: 1px dashed color-mix(in srgb, var(--brand-500) 40%, transparent); cursor: pointer; transition: border-color .3s var(--ease), background .3s var(--ease); }
.lp-device-code:hover { border-color: var(--brand-500); background: color-mix(in srgb, var(--brand-500) 6%, var(--bg-2)); }
.lp-device-code .code { font-family: var(--mono); font-size: 25px; font-weight: 800; letter-spacing: 5px; color: var(--brand-600); }
.lp-device-code .cp { font-size: 11.5px; font-weight: var(--fw-bold); color: var(--muted); }
.login-page[data-theme="dark"] .lp-device-code .code { color: var(--brand-300); }
.lp-device-status { font-size: 12.5px; text-align: center; font-family: var(--mono); letter-spacing: .4px; color: var(--muted); }
.lp-device-status.pending { color: var(--brand-600); }
.lp-device-status.approved { color: var(--acc-green-deep); }
.lp-device-status.expired, .lp-device-status.denied { color: #DE5B4A; }

/* ========================= 14 · Toast ========================= */
.lp-toast { position: fixed; left: 50%; bottom: 30px; transform: translate(-50%, 180%); z-index: 200; display: flex; align-items: center; gap: 9px; padding: 12px 20px; border-radius: var(--r-pill); font-size: 13.5px; font-weight: var(--fw-semibold); color: #fff; background: rgba(14, 42, 77, .95); border: 1px solid rgba(143, 194, 255, .35); backdrop-filter: blur(10px); -webkit-backdrop-filter: blur(10px); box-shadow: 0 20px 40px -16px rgba(8, 28, 60, .55); transition: transform .5s var(--ease-out); max-width: min(90vw, 460px); text-align: center; }
.lp-toast.show { transform: translate(-50%, 0); }

/* ========================= 15 · 入场动画 ========================= */
.lp-card { animation: cardIn .9s var(--ease-out) .05s both; }
@keyframes cardIn { from { opacity: 0; transform: translateY(34px) scale(.965); } to { opacity: 1; transform: none; } }
.login-page [data-anim] { opacity: 0; transform: translateY(16px); animation: lpIn .75s var(--ease-out) forwards; }
.login-page [data-anim="1"] { animation-delay: .10s; }
.login-page [data-anim="2"] { animation-delay: .20s; }
.login-page [data-anim="3"] { animation-delay: .32s; }
@keyframes lpIn { from { opacity: 0; transform: translateY(16px); } to { opacity: 1; transform: none; } }

.lp-float { position: relative; margin-top: 26px; padding: 16px; border-radius: 18px; max-width: 430px; background: rgba(255, 255, 255, .1); border: 1px solid rgba(255, 255, 255, .18); backdrop-filter: blur(14px); -webkit-backdrop-filter: blur(14px); box-shadow: 0 26px 60px -30px rgba(0, 0, 0, .55); display: flex; flex-direction: column; gap: 11px; will-change: transform; animation: lpFloatIn 1s var(--ease-out) both, lpFloat 6.5s var(--ease) 1s infinite; }
@keyframes lpFloatIn { from { opacity: 0; transform: translateY(22px); } to { opacity: 1; transform: translateY(0); } }
@keyframes lpFloat { 0%, 100% { transform: translateY(0); } 50% { transform: translateY(-11px); } }
.lp-float .lf-head { display: flex; align-items: center; gap: 9px; font-family: var(--mono); font-size: 10.5px; letter-spacing: 1px; text-transform: uppercase; color: rgba(234, 255, 247, .82); }
.lp-float .lf-head .lf-dot { width: 8px; height: 8px; border-radius: 50%; background: #4ade80; box-shadow: 0 0 10px #4ade80; animation: pulse 2.2s infinite; }
.lp-float .agent-row { background: rgba(255, 255, 255, .1); border-color: rgba(255, 255, 255, .18); color: #fff; }
.lp-float .agent-row.on { background: rgba(143, 194, 255, .18); border-color: rgba(143, 194, 255, .45); }
.lp-float .agent-row .tx b { color: #fff; }
.lp-float .agent-row .tx small { color: rgba(234, 255, 247, .72); }
.lp-float .agent-row .pill.run { color: #a7f3d0; background: rgba(74, 222, 128, .2); }
.lp-float .agent-row .pill.run::before { background: #4ade80; box-shadow: 0 0 8px #4ade80; }
.lp-float .agent-row .pill.wait { color: #a5f3fc; background: rgba(34, 211, 238, .18); }
.lp-float .agent-row .pill.wait::before { background: #22d3ee; }
.lp-float .agent-row .pill.idle { color: rgba(234, 255, 247, .78); background: rgba(255, 255, 255, .12); }
.lp-float .agent-row .pill.idle::before { background: rgba(234, 255, 247, .6); }
.lp-float .device-eq { height: 26px; margin-top: 2px; }
.lp-float .device-eq i { background: linear-gradient(180deg, #8FC2FF, #2E8BF6); opacity: .85; }

/* 玻璃卡片外圈转光 */
@property --ang { syntax: '<angle>'; initial-value: 0deg; inherits: false; }
.lp-card::before { content: ""; position: absolute; inset: -1.5px; border-radius: calc(var(--r-lg) + 1.5px); z-index: -1; padding: 1.5px; background: conic-gradient(from var(--ang), transparent 0 34%, color-mix(in srgb, var(--brand-500) 75%, transparent) 48%, transparent 64% 100%); -webkit-mask: linear-gradient(#000, #000) content-box, linear-gradient(#000, #000); -webkit-mask-composite: xor; mask: linear-gradient(#000, #000) content-box, linear-gradient(#000, #000); mask-composite: exclude; animation: lpAng 6.5s linear infinite; opacity: .5; transition: opacity .5s var(--ease); }
.lp-card:focus-within::before { opacity: .95; }
@keyframes lpAng { to { --ang: 360deg; } }

/* ========================= 16 · 响应式 / 无障碍 ========================= */
@media (max-width: 900px) {
  .lp-main { grid-template-columns: 1fr; }
  .lp-brand { display: none; }
  .lp-side { padding: 28px 16px; }
  .lp-card { padding: 26px 22px; }
  .lp-mobile-hero { display: flex; align-items: center; gap: 13px; margin: 4px auto 18px; padding: 13px 16px; border-radius: 16px; width: 100%; max-width: 440px; background: var(--surface); border: 1px solid var(--stroke); backdrop-filter: blur(16px); box-shadow: var(--shadow-md); }
  .lp-mobile-hero .mh-mark { width: 42px; height: 42px; border-radius: 13px; flex: none; display: grid; place-items: center; background: linear-gradient(150deg, var(--brand-400), var(--brand-600)); box-shadow: 0 14px 30px -14px var(--glow); color: #fff; }
  .lp-mobile-hero .mh-mark svg { width: 21px; height: 21px; }
  .lp-mobile-hero b { display: block; font-size: 15px; font-weight: 800; letter-spacing: -.3px; line-height: 1.25; }
  .lp-mobile-hero small { display: block; font-size: 11px; color: var(--muted); margin-top: 3px; letter-spacing: .2px; }
}
@media (prefers-reduced-motion: reduce) {
  .login-page [data-anim], .lp-card, .lp-float { animation: none !important; opacity: 1 !important; transform: none !important; }
  .lp-card::before { animation: none; opacity: .4; }
  .lp-aurora .o { animation: none; }
  .lf-dot { animation: none; }
}

/* ========================= 17 · 工程制图重绘 ========================= */
/*
 * 登录页原本是「SKYLINE · 晴空蓝」：山景照片 + 玻璃拟态 + 渐变大字。
 * 那是另一套视觉世界，与登录后的制图控制台不连戏。
 * 本节只覆盖外观令牌与关键元件，不动任何模板结构与交互逻辑。
 */
.login-page {
  --brand-300: #7fb3dd;
  --brand-400: #4c8fc7;
  --brand-500: #1b5fa8;
  --brand-600: #14497f;
  --sky-400: #4fc3e8;
  --sky-500: #2e9fc4;
  --lake-500: #38bdf8;
  --acc-orange: #c8372d;
  --acc-orange-deep: #a82a21;
  --acc-green: #0f8a5f;
  --acc-green-deep: #0b6e4b;
  --peri: #8fb3d9;
  --peri-deep: #5b87b5;
  --bg: #f5f6f7;
  --bg-2: #e9edf0;
  --bg-3: #ffffff;
  --surface: #ffffff;
  --surface-2: #f7f9fa;
  --surface-solid: #ffffff;
  --stroke: rgba(16, 26, 38, 0.14);
  --line: rgba(16, 26, 38, 0.12);
  --line-2: rgba(16, 26, 38, 0.08);
  --text: #10161d;
  --text-2: #33414d;
  --muted: #5c6874;
  --muted-2: #8a95a1;
  --glow: rgba(27, 95, 168, 0.18);
  --shadow-lg: 0 18px 48px -30px rgba(16, 26, 38, 0.26);
  --shadow-md: 0 8px 24px -16px rgba(16, 26, 38, 0.2);
  --nav-bg: #ffffff;
  --mono: 'JetBrains Mono', ui-monospace, monospace;
  --r-xs: 2px;
  --r-sm: 3px;
  --r-md: 5px;
  --r-lg: 7px;
  --r-xl: 9px;
  --r-pill: 3px;
  font-family: var(--font-ui);
}
.login-page[data-theme='dark'] {
  --bg: #060b12;
  --bg-2: #0e1721;
  --bg-3: #0a1119;
  --surface: #0a1119;
  --surface-2: #0e1721;
  --surface-solid: #0a1119;
  --stroke: rgba(110, 175, 215, 0.18);
  --line: rgba(110, 175, 215, 0.14);
  --line-2: rgba(110, 175, 215, 0.09);
  --text: #e6eff5;
  --text-2: #b6c6d2;
  --muted: #8b9dab;
  --muted-2: #5f7383;
  --brand-300: #8fdcf7;
  --brand-400: #6fd6f5;
  --brand-500: #4fc3e8;
  --brand-600: #8fdcf7;
  --glow: rgba(79, 195, 232, 0.2);
  --shadow-lg: 0 18px 48px -30px rgba(0, 0, 0, 0.7);
  --nav-bg: #0a1119;
}

/* 去掉极光球与噪点：制图世界没有弥散光 */
.lp-aurora .o,
.grain,
.cursor-spot {
  display: none !important;
}

/* 底图换成真正的图纸方格（8px 细格 / 40px 粗格） */
.lp-aurora .lp-gridbg {
  opacity: 1;
  background-image:
    linear-gradient(90deg, var(--line-2) 1px, transparent 1px),
    linear-gradient(0deg, var(--line-2) 1px, transparent 1px),
    linear-gradient(90deg, var(--line) 1px, transparent 1px),
    linear-gradient(0deg, var(--line) 1px, transparent 1px);
  background-size: 8px 8px, 8px 8px, 40px 40px, 40px 40px;
  mask-image: none;
  -webkit-mask-image: none;
}

/* 顶部导航：去掉悬浮胶囊，改成图纸的标题栏 */
.lp-nav {
  border-radius: var(--r-sm);
  background: var(--nav-bg);
  backdrop-filter: none;
  -webkit-backdrop-filter: none;
  border: 1px solid var(--line);
  border-bottom: 1px solid var(--border-strong);
  box-shadow: none;
  top: 0;
  margin-top: 0;
  width: 100%;
  max-width: none;
}
.brand-mark {
  border-radius: var(--r-sm);
  background: var(--brand-500);
  box-shadow: none;
}
.brand-name {
  font-family: var(--font-latin);
  font-weight: var(--fw-bold);
  letter-spacing: 0;
}
.brand-name small {
  font-family: var(--font-mono);
  letter-spacing: 0.2em;
}
.icon-btn {
  border-radius: var(--r-sm);
  background: transparent;
  backdrop-filter: none;
  -webkit-backdrop-filter: none;
}
.icon-btn:hover {
  transform: none;
  border-color: var(--brand-500);
}

/* 左侧品牌区：从山景照片改为蓝图 */
.lp-brand {
  background: #0d2b4d;
  color: #eaf4fb;
  border-right: 1px solid rgba(110, 175, 215, 0.2);
  background-image:
    linear-gradient(90deg, rgba(110, 175, 215, 0.055) 1px, transparent 1px),
    linear-gradient(0deg, rgba(110, 175, 215, 0.055) 1px, transparent 1px),
    linear-gradient(90deg, rgba(110, 175, 215, 0.12) 1px, transparent 1px),
    linear-gradient(0deg, rgba(110, 175, 215, 0.12) 1px, transparent 1px);
  background-size: 8px 8px, 8px 8px, 40px 40px, 40px 40px;
}
.login-page[data-theme='dark'] .lp-brand {
  background: #08131f;
  background-image:
    linear-gradient(90deg, rgba(110, 175, 215, 0.07) 1px, transparent 1px),
    linear-gradient(0deg, rgba(110, 175, 215, 0.07) 1px, transparent 1px),
    linear-gradient(90deg, rgba(110, 175, 215, 0.13) 1px, transparent 1px),
    linear-gradient(0deg, rgba(110, 175, 215, 0.13) 1px, transparent 1px);
  background-size: 8px 8px, 8px 8px, 40px 40px, 40px 40px;
}
.lp-blob {
  display: none;
}
.lp-brand h1 {
  font-family: var(--font-latin);
  font-weight: var(--fw-semibold);
  letter-spacing: -0.01em;
  text-shadow: none;
  color: #fff;
}
.lp-brand h1 em {
  background: none;
  -webkit-text-fill-color: currentColor;
  color: #8fdcf7;
}
.lp-brand p {
  color: rgba(234, 244, 251, 0.76);
  text-shadow: none;
  font-size: 14px;
}

/* 三条卖点：从玻璃块改为带编号的制图条目 */
.lp-stories {
  gap: 0;
  margin-top: 26px;
  border-top: 1px solid rgba(110, 175, 215, 0.24);
}
.lp-story {
  border-radius: 0;
  background: transparent;
  border: 0;
  border-bottom: 1px solid rgba(110, 175, 215, 0.24);
  border-left: 2px solid transparent;
  backdrop-filter: none;
  -webkit-backdrop-filter: none;
  padding: 13px 12px 13px 14px;
  transition: border-color 0.24s var(--ease-out), background 0.24s var(--ease-out);
}
.lp-story.is-on {
  transform: none;
  border-left-color: #4fc3e8;
  background: rgba(79, 195, 232, 0.07);
}
.lp-story .ic {
  border-radius: 50%;
  background: transparent;
  border: 1.3px solid rgba(143, 220, 247, 0.55);
  color: #8fdcf7;
  width: 28px;
  height: 28px;
}
.lp-story b {
  font-size: 13.5px;
  font-weight: var(--fw-semibold);
}
.lp-story small {
  font-size: 12.5px;
  color: rgba(234, 244, 251, 0.66);
}
.lp-foot {
  border-top-color: rgba(110, 175, 215, 0.24);
  color: rgba(234, 244, 251, 0.5);
}

/* 右侧卡片：纸面 + 发丝边，去掉旋转光边 */
.lp-card {
  border-radius: var(--r-md);
  background: var(--surface-solid);
  border: 1px solid var(--line);
  backdrop-filter: none;
  -webkit-backdrop-filter: none;
  box-shadow: none;
  border-top: 1px solid var(--border-strong);
  padding: 28px;
}
.lp-card::before {
  display: none;
}
#lpTitle {
  font-family: var(--font-latin);
  font-weight: var(--fw-semibold);
  font-size: 20px;
  letter-spacing: 0;
}
#lpSub {
  font-size: 13px;
}

/* 标签页：分段控件改成"下划线指示" */
.lp-tabs {
  border-radius: 0;
  background: transparent;
  border: 0;
  border-bottom: 1px solid var(--line);
  padding: 0;
  gap: 0;
  margin: 14px 0 18px;
}
.lp-tabs-ind {
  top: auto;
  bottom: -1px;
  left: 0;
  height: 2px;
  border-radius: 0;
  background: var(--brand-500);
  box-shadow: none;
  width: calc(100% / 4);
}
.lp-tab {
  border-radius: 0;
  padding: 9px 0;
  font-size: 13px;
  font-weight: var(--fw-medium);
  letter-spacing: 0.01em;
}
.lp-tab.on {
  font-weight: var(--fw-semibold);
}
.lp-methods {
  border-radius: 0;
  background: transparent;
  border: 0;
  border-bottom: 1px solid var(--line);
  padding: 0;
  gap: 0;
}
.lp-method {
  border-radius: 0;
  padding: 7px 0;
  font-weight: var(--fw-medium);
  position: relative;
}
.lp-method.on {
  background: transparent;
  box-shadow: none;
  font-weight: var(--fw-semibold);
}
.lp-method.on::after {
  content: '';
  position: absolute;
  left: 18%;
  right: 18%;
  bottom: -1px;
  height: 2px;
  background: var(--brand-500);
}

/* 输入框：直角、细线、聚焦加方框 */
.fld input {
  border-radius: var(--r-sm);
  border: 1px solid var(--line);
  background: var(--surface-solid);
}
.fld input:focus {
  border-color: var(--brand-500);
  box-shadow: 0 0 0 3px var(--glow);
}
.fld .ul {
  display: none;
}
.fld .eye {
  border-radius: var(--r-xs);
}
.chk .bx {
  border-radius: var(--r-xs);
}
.lp-send {
  border-radius: var(--r-xs);
}

/* 按钮：实底、直角、按下凹陷 */
.btn,
.auth-submit,
.auth-soc button {
  border-radius: var(--r-sm);
}
.btn-ghost {
  background: transparent;
  border: 1px solid var(--line);
  backdrop-filter: none;
  -webkit-backdrop-filter: none;
}
.btn-ghost:hover {
  border-color: var(--brand-500);
  color: var(--brand-500);
}
.btn:active,
.auth-submit:active,
.auth-soc button:active {
  transform: translateY(1px) scale(0.988);
}
/* 注意：`.login-page button` 的特异性是 0,1,1，高于 `.auth-submit` 的 0,1,0，
   所以必须写成 `.login-page .auth-submit` 才能压过它 —— 否则主按钮背景会被重置成透明。 */
.login-page .auth-submit {
  background: var(--brand-500);
  color: #fff;
  box-shadow: none;
  font-weight: var(--fw-semibold);
  letter-spacing: 0.02em;
}
.login-page .auth-submit:hover {
  filter: none;
  background: var(--brand-600);
  color: #fff;
  box-shadow: 0 0 0 1px var(--brand-500), 0 6px 20px -10px var(--glow);
}
.login-page .auth-submit .lbl,
.login-page .auth-submit .ck {
  color: #fff;
}
.auth-soc button {
  background: transparent;
  border: 1px solid var(--line);
}
.auth-soc button:hover {
  transform: none;
  border-color: var(--brand-500);
}
.auth-div {
  font-size: 10.5px;
  letter-spacing: 0.16em;
  text-transform: uppercase;
}

/* 浮动状态卡：从玻璃改为纸面面板 */
.lp-float {
  border-radius: var(--r-md);
  background: rgba(8, 24, 40, 0.72);
  border: 1px solid rgba(110, 175, 215, 0.28);
  backdrop-filter: none;
  -webkit-backdrop-filter: none;
  box-shadow: none;
  animation: lpFloatIn 0.9s var(--ease-out) both;
}
.lp-float .lf-head {
  font-size: 9.5px;
  letter-spacing: 0.18em;
}
.agent-row {
  border-radius: var(--r-xs);
  border: 1px solid rgba(110, 175, 215, 0.22);
  background: rgba(255, 255, 255, 0.04);
}
.agent-row .av {
  border-radius: var(--r-xs);
  box-shadow: none;
}
.agent-row .pill {
  border-radius: var(--r-xs);
  letter-spacing: 0.1em;
  text-transform: uppercase;
}
.lp-float .agent-row .pill {
  border: 1px solid currentColor;
  background: transparent;
}

/* Toast：直角深底 */
.lp-toast {
  border-radius: var(--r-sm);
  background: #0a1119;
  border: 1px solid var(--brand-500);
  backdrop-filter: none;
  -webkit-backdrop-filter: none;
}

/* 设备码：虚线框改成实线 */
.lp-device-banner,
.lp-device-code {
  border-radius: var(--r-sm);
}
.lp-device-code {
  border-style: solid;
}

/* 入场动画保持克制 */
@keyframes lpFloatIn {
  from {
    opacity: 0;
    transform: translateY(14px);
  }
  to {
    opacity: 1;
    transform: translateY(0);
  }
}
</style>