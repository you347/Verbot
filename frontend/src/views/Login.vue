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
import type { DeviceCodeData, DeviceStatus, VerificationScene } from '@/api/auth'
import { pollDeviceToken, requestDeviceCode } from '@/api/auth'

const route = useRoute()
const router = useRouter()
const auth = useAuthStore()
/** 深浅主题与工作台同源：只读写全局 verbot-theme，登录页不再自成一套 */
const ui = useUiStore()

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

/* 品牌面板故事轮播 */
const active_story = ref(0)
let story_timer: ReturnType<typeof setInterval> | null = null

/* 自定义光标 */
const cur_dot = ref<HTMLElement | null>(null)
const cur_ring = ref<HTMLElement | null>(null)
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

  const reduce = window.matchMedia?.('(prefers-reduced-motion: reduce)').matches ?? false
  const fine = window.matchMedia?.('(hover:hover) and (pointer:fine)').matches ?? false

  if (!reduce) {
    story_timer = setInterval(() => {
      active_story.value = (active_story.value + 1) % 3
    }, 2600)
  }

  const ring = cur_ring.value
  const dot = cur_dot.value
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
  <div class="login-page">
    <!-- 背景：图纸方格 + 自定义光标（极光球 / 噪点 / 氛围光属弥散光，制图世界不用） -->
    <div class="lp-aurora" aria-hidden="true">
      <span class="lp-gridbg" />
    </div>
    <div ref="cur_dot" class="cur-dot" aria-hidden="true" />
    <div ref="cur_ring" class="cur-ring" aria-hidden="true"><b ref="cur_label">click</b></div>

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
          :aria-label="ui.theme === 'dark' ? '切换到浅色主题' : '切换到深色主题'"
          @click="ui.toggleTheme()"
        >
          <span class="ring" /><span class="dot" />
        </button>
        <a class="btn btn-ghost btn-sm" href="/verbot.html">← 返回 Verbot</a>
      </div>
    </header>

    <main class="lp-main">
      <!-- 左侧品牌面板 -->
      <section class="lp-brand">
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
              <span class="av av--brand" />
              <span class="tx"><b>整理助手</b><small>归档桌面文件 · running</small></span>
              <span class="pill run">运行</span>
            </div>
            <div class="agent-row">
              <span class="av av--sky" />
              <span class="tx"><b>检索助手</b><small>采集网页资料 · idle</small></span>
              <span class="pill idle">空闲</span>
            </div>
            <div class="agent-row">
              <span class="av av--peri" />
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
                  <label for="lp_email">邮箱</label><span class="ul" />
                  <button type="button" class="lp-send" :disabled="countdown > 0" @click="handle_send_code(login_form.email, 'login')">
                    {{ countdown > 0 ? `${countdown}s 后重试` : '发送验证码' }}
                  </button>
                </div>
                <div class="fld">
                  <input id="lp_email_code" v-model="login_form.email_code" maxlength="6" placeholder=" " inputmode="numeric" />
                  <label for="lp_email_code">6 位验证码</label><span class="ul" />
                </div>
                <p class="form-fine">验证码 5 分钟内有效</p>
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
              <p class="form-note">注册时<strong class="form-strong">手机号必填</strong>，邮箱为推荐但可选。昵称在同一系统内唯一。</p>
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
                    <i v-for="n in 4" :key="n" :style="{ background: n <= pwd_score ? pwd_color : 'var(--border)' }" />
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
              <p class="form-note">通过已注册的手机号 + 验证码重置密码。</p>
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
   登录页：结构沿用「SKYLINE · 晴空蓝」分屏稿（源自 VerbotPage/verbot-web/dist/
   verbot-login.html），视觉世界换成工作台同一套「高指定制」——本节不再声明任何
   颜色令牌，一律取自 theme.css。
   ========================================================================== */

/* ========================= 1 · 页内几何 ========================= */
/* 颜色、圆角、字号、字体全部取自 theme.css 全局令牌：
   登录页与工作台共用同一个「高指定制」世界，深浅主题由 :root 的 data-theme 一处决定。 */
.login-page {
  /* 顶栏实高 = 上下内边距 12+12 + 品牌块 38 + 描边 2 = 62，取 4px 网格上的 64 */
  --nav-h: 64px;
  /* 输入框左右内缩：图标、浮动 label、发送按钮三处咬合，只能一处定义 */
  --fld-inset-left: 42px;
  --fld-inset-right: 46px;
  /* 带「获取验证码」按钮的输入框：按钮浮在右端，正文要给它的 120px 让位 */
  --fld-inset-send: 120px;
  /* 品牌光晕：只用于投影着色，跟着强调色走 */
  --glow: color-mix(in srgb, var(--accent) 32%, transparent);
  position: relative;
  min-height: 100vh;
  min-height: 100dvh;
  overflow-x: hidden;
  font-family: var(--font-ui);
  background: var(--bg);
  color: var(--text);
  line-height: var(--lh-base);
  -webkit-font-smoothing: antialiased;
  transition:
    background var(--dur-slow) var(--ease-out),
    color var(--dur-slow) var(--ease-out);
}

/* ========================= 2 · 基础 ========================= */
.login-page a { color: inherit; text-decoration: none; }
.login-page button { font: inherit; color: inherit; background: none; border: 0; cursor: pointer; }
.login-page input { font: inherit; color: inherit; }
.login-page ::selection { background: var(--accent); color: var(--text-inverse); }
/* 焦点环用 box-shadow 双层（底色间隔 + 强调环），不用会撑布局的 outline */
.login-page :focus-visible {
  box-shadow: 0 0 0 2px var(--bg), 0 0 0 4px color-mix(in srgb, var(--accent) 55%, transparent);
  border-radius: var(--radius-sm);
}

/* ========================= 3 · 浮层（自定义光标） ========================= */
.cur-dot, .cur-ring { position: fixed; top: 0; left: 0; pointer-events: none; z-index: 9999; opacity: 0; will-change: transform; }
.cur-dot { width: 7px; height: 7px; border-radius: 50%; background: var(--accent); margin: -3.5px 0 0 -3.5px; }
.cur-ring { width: 38px; height: 38px; margin: -19px 0 0 -19px; border-radius: 50%; border: 1.5px solid color-mix(in srgb, var(--accent) 55%, transparent); display: flex; align-items: center; justify-content: center; transition: width .35s var(--ease-out), height .35s var(--ease-out), margin .35s var(--ease-out), background .35s var(--ease-out), border-color .35s var(--ease-out); }
.cur-ring b { font-size: var(--fs-micro); font-weight: var(--fw-bold); letter-spacing: .5px; color: var(--text-inverse); opacity: 0; transition: opacity .25s var(--ease-out); white-space: nowrap; }
body.lp-cur-on .cur-dot, body.lp-cur-on .cur-ring { opacity: 1; }
.cur-ring.is-hover { width: 64px; height: 64px; margin: -32px 0 0 -32px; background: color-mix(in srgb, var(--accent) 14%, transparent); border-color: var(--accent); }
.cur-ring.is-hover b { opacity: 1; }
.cur-ring.is-text { width: 4px; height: 34px; margin: -17px 0 0 -2px; border-radius: 3px; background: var(--accent); border-color: transparent; }
@media (hover: none), (pointer: coarse) { .cur-dot, .cur-ring { display: none; } }

/* ========================= 4 · 顶部标题栏 ========================= */
/* 顶栏是图纸的标题栏：贴边、方角、下缘略重，不做悬浮玻璃胶囊 */
.lp-nav { position: sticky; top: 0; z-index: 50; display: flex; align-items: center; justify-content: space-between; gap: var(--sp-4); width: 100%; padding: var(--sp-3) var(--sp-3) var(--sp-3) var(--sp-5); border-radius: var(--radius-md); background: var(--surface-elevated); border: 1px solid var(--border); border-bottom-color: var(--border-strong); }
.brand { display: flex; align-items: center; gap: var(--sp-3); flex: none; }
.brand-mark { width: 38px; height: 38px; border-radius: var(--radius-md); display: grid; place-items: center; flex: none; background: var(--accent); color: var(--text-inverse); }
.brand-mark svg { width: 21px; height: 21px; }
/* 真实品牌 mark：蓝底块内用 mask 填白，尺寸对齐原 SVG 占位 */
.brand-mark__glyph { width: 22px; height: 22px; background: var(--text-inverse); -webkit-mask: url('@/assets/brand/verbot-mark.png') center / contain no-repeat; mask: url('@/assets/brand/verbot-mark.png') center / contain no-repeat; }
.brand-name { font-size: var(--fs-lg); font-weight: 800; letter-spacing: -.4px; line-height: 1.15; color: var(--text); }
.brand-name small { display: block; font-size: var(--fs-nano); font-weight: var(--fw-semibold); letter-spacing: 1.6px; color: var(--text-3); text-transform: uppercase; }
.nav-right { display: flex; align-items: center; gap: var(--sp-3); flex: none; }
.icon-btn { width: 38px; height: 38px; border-radius: var(--radius-md); display: grid; place-items: center; background: transparent; border: 1px solid var(--border); color: var(--text-2); transition: all .35s var(--ease-out); }
.icon-btn:hover { color: var(--accent-text); border-color: var(--accent); }
.theme-btn { position: relative; }
.theme-btn .ring { position: absolute; width: 20px; height: 20px; border-radius: 50%; border: 2px solid currentColor; opacity: .55; clip-path: inset(0 50% 0 0); transition: clip-path .45s var(--ease-out); }
[data-theme="dark"] .theme-btn .ring { clip-path: inset(0 0 0 0); }
.theme-btn .dot { position: absolute; width: 8px; height: 8px; border-radius: 50%; background: currentColor; transform: translate(6px, -6px); transition: transform .45s var(--ease-out); }
[data-theme="dark"] .theme-btn .dot { transform: translate(-6px, 6px); }

/* ========================= 5 · 按钮 ========================= */
.btn { position: relative; display: inline-flex; align-items: center; justify-content: center; gap: var(--sp-2); height: 48px; padding: 0 28px; border-radius: var(--radius-xl); font-size: var(--fs-base); font-weight: var(--fw-bold); letter-spacing: .2px; overflow: hidden; transition: transform .45s var(--ease-out), box-shadow .45s var(--ease-out), filter .35s var(--ease-out), background .3s var(--ease-out), color .3s var(--ease-out), border-color .3s var(--ease-out); }
.btn-ghost { color: var(--text); background: var(--surface); border: 1px solid var(--border); backdrop-filter: blur(14px); -webkit-backdrop-filter: blur(14px); }
.btn-ghost:hover { border-color: var(--accent-text); color: var(--accent-text); }
.btn-sm { height: 40px; padding: 0 var(--sp-5); font-size: var(--fs-base); }
.ripple { position: absolute; border-radius: 50%; transform: scale(0); pointer-events: none; background: var(--glass-highlight); animation: ripple .7s var(--ease-out) forwards; }
.btn-ghost .ripple, .auth-soc button .ripple, .lp-send .ripple { background: color-mix(in srgb, var(--accent) 24%, transparent); }
@keyframes ripple { to { transform: scale(2.6); opacity: 0; } }
@keyframes spin { to { transform: rotate(360deg); } }

/* ========================= 6 · 表单控件 ========================= */
.fld { position: relative; }
.fld input { width: 100%; height: 54px; padding: var(--sp-4) var(--fld-inset-right) var(--sp-1) var(--fld-inset-left); border-radius: var(--radius-md); border: 1px solid var(--border); background: var(--surface); color: var(--text); font-size: var(--fs-base); transition: border-color .3s var(--ease-out), box-shadow .3s var(--ease-out), background .3s var(--ease-out); }
.fld label { position: absolute; left: var(--fld-inset-left); top: var(--sp-4); font-size: var(--fs-base); color: var(--text-3); pointer-events: none; transform-origin: left top; transition: all .3s var(--ease-out); }
.fld input:focus { outline: none; border-color: var(--accent); box-shadow: 0 0 0 4px color-mix(in srgb, var(--accent) 14%, transparent); background: var(--surface-elevated); }
.fld input:focus ~ label, .fld input:not(:placeholder-shown) ~ label { top: 7px; font-size: 10.5px; font-weight: var(--fw-bold); letter-spacing: .4px; color: var(--accent-text); }
.fld .ul { position: absolute; left: 0; right: 0; bottom: 0; height: 2px; border-radius: 2px; background: var(--accent); transform: scaleX(0); transition: transform .35s var(--ease-out); }
.fld input:focus ~ .ul { transform: scaleX(1); }
.fld .eye { position: absolute; right: var(--sp-2); top: 50%; transform: translateY(-50%); width: 34px; height: 34px; border-radius: var(--radius-md); display: grid; place-items: center; color: var(--text-4); background: transparent; border: 0; cursor: pointer; transition: color .3s; }
.fld .eye:hover { color: var(--accent-text); }
.fld .eye svg { width: 18px; height: 18px; }
.fld:has(> .lp-send) input { padding-right: var(--fld-inset-send); }
.chk { display: inline-flex; align-items: center; gap: var(--sp-2); font-size: var(--fs-sm); color: var(--text-3); cursor: pointer; user-select: none; }
.chk input { position: absolute; opacity: 0; width: 0; height: 0; }
.chk .bx { width: 19px; height: 19px; border-radius: var(--radius-sm); flex: none; border: 1.5px solid var(--border); background: var(--surface); display: grid; place-items: center; transition: all .3s var(--ease-out); }
.chk .bx svg { width: 12px; height: 12px; color: var(--text-inverse); opacity: 0; transform: scale(.5); transition: all .25s var(--ease-out); }
.chk input:checked + .bx { background: var(--accent); border-color: var(--accent); }
.chk input:checked + .bx svg { opacity: 1; transform: none; }
.lnk { font-size: var(--fs-sm); font-weight: var(--fw-semibold); color: var(--accent-text); }
.lnk:hover { text-decoration: underline; }
/* 表单脚注：原先是模板里的 inline style，同类文本三处重复，收进类里 */
.form-fine { font-size: var(--fs-xs); color: var(--text-4); font-family: var(--font-mono); }
.form-note { font-size: var(--fs-sm); color: var(--text-3); line-height: var(--lh-base); }
.form-strong { color: var(--accent-text); }

/* ========================= 7 · 提交 / 分隔 / 三方 / 页脚 ========================= */
.auth-submit { position: relative; width: 100%; height: 52px; border-radius: var(--radius-xl); overflow: hidden; color: var(--text-inverse); font-size: var(--fs-md); font-weight: 800; letter-spacing: .3px; background: linear-gradient(120deg, var(--accent), var(--accent-3)); box-shadow: 0 20px 42px -18px var(--glow); transition: transform .45s var(--ease-out), box-shadow .45s var(--ease-out), filter .35s var(--ease-out); }
.auth-submit:hover { filter: brightness(1.06); box-shadow: 0 26px 54px -18px var(--glow); }
.auth-submit .lbl { transition: opacity .3s var(--ease-out); }
.auth-submit .sp { position: absolute; inset: 0; margin: auto; width: 20px; height: 20px; border-radius: 50%; border: 2.5px solid var(--glass-highlight); border-top-color: var(--text-inverse); opacity: 0; animation: spin .8s linear infinite; }
.auth-submit .ck { position: absolute; inset: 0; display: grid; place-items: center; opacity: 0; }
.auth-submit .ck svg { width: 24px; height: 24px; }
.auth-submit.is-loading .lbl { opacity: 0; }
.auth-submit.is-loading .sp { opacity: 1; }
.auth-submit:disabled { cursor: default; }
.auth-div { display: flex; align-items: center; gap: var(--sp-3); font-size: var(--fs-xs); color: var(--text-4); font-family: var(--font-mono); letter-spacing: 1px; }
.auth-div::before, .auth-div::after { content: ""; flex: 1; height: 1px; background: var(--border); }
.auth-soc { display: grid; grid-template-columns: repeat(3, 1fr); gap: var(--sp-2); }
.auth-soc button { position: relative; display: flex; align-items: center; justify-content: center; gap: var(--sp-2); height: 46px; border-radius: var(--radius-md); overflow: hidden; background: var(--bg); border: 1px solid var(--border); font-size: var(--fs-sm); font-weight: var(--fw-bold); color: var(--text-2); transition: all .35s var(--ease-out); }
.auth-soc button:hover { border-color: var(--accent-text); color: var(--accent-text); transform: translateY(-2px); }
.auth-soc svg { width: 17px; height: 17px; flex: none; }
.auth-foot { font-size: var(--fs-sm); color: var(--text-3); text-align: center; }
.auth-foot button { font-size: var(--fs-sm); font-weight: var(--fw-bold); color: var(--accent-text); }
.auth-foot button:hover { text-decoration: underline; }
.link-btn { width: 100%; padding: var(--sp-2) 0; font-size: var(--fs-sm); font-weight: var(--fw-bold); color: var(--accent-text); text-align: center; }
.link-btn:hover { text-decoration: underline; }

/* ========================= 8 · 复用行（浮动状态卡） ========================= */
.agent-row { display: flex; align-items: center; gap: var(--sp-3); padding: var(--sp-3) var(--sp-4); border-radius: var(--radius-lg); background: var(--surface-2); border: 1px solid var(--border); }
.agent-row .av { width: 34px; height: 34px; border-radius: var(--radius-md); flex: none; box-shadow: var(--shadow-sm); }
/* 三个示例头像的渐变：原先写在模板 inline style 里，收进类中 */
.av--brand { background: linear-gradient(140deg, var(--accent), var(--accent-hover)); }
.av--sky { background: linear-gradient(140deg, var(--accent-3), var(--accent)); }
.av--peri { background: linear-gradient(140deg, var(--text-3), var(--accent)); }
.agent-row .tx { flex: 1; min-width: 0; }
.agent-row .tx b { font-size: var(--fs-base); display: block; color: var(--text); }
.agent-row .tx small { font-size: var(--fs-xs); color: var(--text-3); }
.agent-row .pill { margin-left: auto; flex: none; display: inline-flex; align-items: center; gap: var(--sp-2); font-family: var(--font-mono); font-size: var(--fs-micro); font-weight: var(--fw-bold); padding: var(--sp-1) var(--sp-3); border-radius: var(--radius-xl); }
.agent-row .pill::before { content: ""; width: 6px; height: 6px; border-radius: 50%; flex: none; }
.agent-row .pill.run { color: var(--st-running); background: var(--st-running-tint); }
.agent-row .pill.run::before { background: var(--st-running); box-shadow: 0 0 8px color-mix(in srgb, var(--st-running) 80%, transparent); }
.agent-row .pill.wait { color: var(--accent-text); background: var(--accent-tint); }
.agent-row .pill.wait::before { background: var(--accent); }
.agent-row .pill.idle { color: var(--text-3); background: var(--bg); }
.agent-row .pill.idle::before { background: var(--text-4); }
.agent-row.on { border-color: color-mix(in srgb, var(--accent) 32%, transparent); background: var(--accent-tint); }
.device-eq { display: flex; align-items: flex-end; gap: var(--sp-1); height: 44px; margin-top: auto; padding-top: var(--sp-3); }
.device-eq i { flex: 1; border-radius: var(--radius-xs) var(--radius-xs) 0 0; background: linear-gradient(180deg, var(--accent), var(--accent-3)); opacity: .75; animation: eqWave 1.3s var(--ease-out) infinite alternate; }
@keyframes eqWave { from { height: 18%; } to { height: 100%; } }
@keyframes pulse { 0%, 100% { opacity: 1; } 50% { opacity: .3; } }

/* ========================= 9 · 图纸方格底纹 ========================= */
/* 制图世界没有弥散光：极光球、噪点、氛围光已整层删除，只留这层随主题走的结构底纹。 */
.lp-aurora { position: fixed; inset: 0; z-index: 0; overflow: hidden; pointer-events: none; }
.lp-aurora .lp-gridbg {
  position: absolute;
  inset: 0;
  background-image: var(--grid-bg);
  background-size: var(--grid-size);
}

/* ========================= 10 · 主布局 ========================= */
.lp-main { position: relative; z-index: 1; min-height: calc(100dvh - var(--nav-h)); display: grid; grid-template-columns: 1.02fr 1fr; }
.lp-brand {
  position: relative;
  overflow: hidden;
  display: flex;
  flex-direction: column;
  justify-content: space-between;
  padding: var(--sp-16) clamp(var(--sp-8), 5vw, var(--sp-16));
  color: var(--text);
  /* 品牌栏＝图纸：底纹取全局 --grid-*，深浅两套由 data-theme 决定 */
  background-color: var(--surface);
  background-image: var(--grid-bg);
  background-size: var(--grid-size);
  border-right: 1px solid var(--border);
}
.lp-brand .inner { position: relative; z-index: 2; display: flex; flex-direction: column; height: 100%; }
.lp-brand h1 { font-family: var(--font-latin); font-size: clamp(26px, 2.8vw, 38px); font-weight: var(--fw-semibold); letter-spacing: -0.01em; line-height: 1.25; color: var(--text); }
.lp-brand h1 em { font-style: normal; font-weight: var(--fw-bold); color: var(--accent-text); }
.lp-brand p { color: var(--text-2); line-height: var(--lh-loose); font-size: var(--fs-base); margin-top: var(--sp-4); max-width: 420px; }
/* 三条卖点：制图条目（编号圆 + 左侧引线），不是玻璃块 */
.lp-stories { display: flex; flex-direction: column; margin-top: var(--sp-8); border-top: var(--line-hair) solid var(--border); }
.lp-story { display: flex; gap: var(--sp-3); align-items: flex-start; padding: var(--sp-3) var(--sp-3) var(--sp-3) var(--sp-4); border-left: 2px solid transparent; border-bottom: var(--line-hair) solid var(--border); transition: border-color .24s var(--ease-out), background .24s var(--ease-out); }
.lp-story.is-on { border-left-color: var(--accent); background: var(--accent-tint); }
.lp-story .ic { width: 28px; height: 28px; border-radius: 50%; display: grid; place-items: center; flex: none; background: transparent; border: var(--line-hair) solid var(--border-accent); color: var(--accent-text); }
.lp-story .ic svg { width: 18px; height: 18px; }
.lp-story b { display: block; font-size: var(--fs-base); font-weight: var(--fw-semibold); margin-bottom: var(--sp-1); color: var(--text); }
.lp-story small { font-size: var(--fs-sm); color: var(--text-3); line-height: var(--lh-base); }
.lp-foot { position: relative; z-index: 2; display: flex; justify-content: space-between; align-items: center; gap: var(--sp-4); flex-wrap: wrap; margin-top: auto; padding-top: var(--sp-5); border-top: var(--line-hair) solid var(--border); font-size: var(--fs-xs); color: var(--text-4); font-family: var(--font-mono); }
.lp-side { display: grid; place-items: center; padding: var(--sp-12) clamp(var(--sp-4), 4vw, var(--sp-12)); }

/* ========================= 11 · 卡片 / 标签页 ========================= */
/* 卡片是纸面：发丝边、上缘略重，不悬浮不玻璃，也没有旋转光边 */
.lp-card { position: relative; width: 100%; max-width: 440px; padding: var(--sp-8); border-radius: var(--radius-lg); background: var(--surface-elevated); border: 1px solid var(--border); border-top-color: var(--border-strong); }
#lpTitle { text-align: center; width: 100%; font-family: var(--font-latin); font-size: var(--fs-xl); font-weight: var(--fw-semibold); letter-spacing: 0; color: var(--text); }
#lpSub { text-align: center; width: 100%; font-size: var(--fs-sm); color: var(--text-3); margin: var(--sp-2) 0 var(--sp-1); }

.lp-tabs { position: relative; display: grid; grid-template-columns: repeat(4, 1fr); padding: var(--sp-1); border-radius: var(--radius-xl); background: var(--surface-2); border: 1px solid var(--border); margin: var(--sp-4) 0 var(--sp-5); overflow: hidden; }
.lp-tabs-ind { position: absolute; top: 5px; left: 5px; width: calc((100% - 10px) / 4); height: calc(100% - 10px); border-radius: var(--radius-md); background: var(--surface-elevated); box-shadow: var(--shadow-md); transition: transform .44s var(--ease-out); }
.lp-tab { position: relative; z-index: 2; padding: var(--sp-3) 0; border-radius: var(--radius-md); font-size: var(--fs-sm); font-weight: var(--fw-bold); color: var(--text-4); transition: color .3s var(--ease-out); text-align: center; }
.lp-tab.on { color: var(--accent-text); }

.lp-views { position: relative; }
.lp-view { display: grid; gap: var(--sp-3); }
.lp-view .stg { display: grid; gap: var(--sp-3); }
.lp-methods { display: grid; grid-template-columns: repeat(3, 1fr); gap: var(--sp-2); padding: var(--sp-1); border-radius: var(--radius-xl); background: var(--surface-2); border: 1px solid var(--border); margin-bottom: var(--sp-3); }
.lp-method { position: relative; padding: var(--sp-2) 0; border-radius: var(--radius-md); font-size: var(--fs-sm); font-weight: var(--fw-bold); color: var(--text-4); transition: color .3s, background .3s; cursor: pointer; text-align: center; }
.lp-method.on { color: var(--accent-text); background: var(--surface-elevated); box-shadow: 0 4px 12px -6px var(--glow); }

.lp-send { position: absolute; right: 6px; top: 50%; transform: translateY(-50%); height: 40px; padding: 0 var(--sp-3); border-radius: var(--radius-md); font-size: var(--fs-xs); font-weight: var(--fw-bold); color: var(--accent-text); background: var(--border); transition: background .25s, color .25s; border: 0; cursor: pointer; overflow: hidden; }
.lp-send:hover:not(:disabled) { background: color-mix(in srgb, var(--accent) 18%, transparent); }
.lp-send:disabled { color: var(--text-4); cursor: not-allowed; background: transparent; }

.lp-strength { display: flex; align-items: center; gap: var(--sp-2); margin-top: -2px; padding: 0 var(--sp-1); }
.lp-strength .bars { display: flex; gap: var(--sp-1); flex: 1; }
.lp-strength .bars i { flex: 1; height: 3px; border-radius: 3px; background: var(--border); transition: background .3s; }
.lp-strength small { font-size: var(--fs-xs); color: var(--text-3); font-family: var(--font-mono); }

/* 居中排版（与源登录页一致） */
.lp-view p { text-align: center; }
.login-page .fld input { padding: var(--sp-6) var(--fld-inset-right) var(--sp-2); text-align: center; }
.login-page .fld label { left: 0; right: 0; text-align: center; transform-origin: center; }
.login-page .fld input:focus ~ label,
.login-page .fld input:not(:placeholder-shown) ~ label { left: 0; right: 0; text-align: center; transform-origin: center; }

/* ========================= 12 · 移动端品牌条 ========================= */
.lp-mobile-hero { display: none; }

/* ========================= 13 · 网页授权（设备码） ========================= */
.lp-device-banner { display: flex; gap: var(--sp-3); align-items: flex-start; padding: var(--sp-3) var(--sp-4); border-radius: 14px; background: color-mix(in srgb, var(--accent) 8%, transparent); border: 1px solid color-mix(in srgb, var(--accent) 20%, transparent); font-size: var(--fs-sm); color: var(--text-2); line-height: 1.65; }
.lp-device-banner .ico { width: 30px; height: 30px; border-radius: 9px; flex: none; display: grid; place-items: center; background: color-mix(in srgb, var(--accent) 14%, transparent); color: var(--accent-text); }
.lp-device-banner .ico svg { width: 16px; height: 16px; }
.lp-device-code { display: flex; align-items: center; justify-content: space-between; gap: var(--sp-3); padding: var(--sp-4) var(--sp-5); border-radius: var(--radius-xl); background: var(--surface-2); border: 1px dashed color-mix(in srgb, var(--accent) 40%, transparent); cursor: pointer; transition: border-color .3s var(--ease-out), background .3s var(--ease-out); }
.lp-device-code:hover { border-color: var(--accent); background: color-mix(in srgb, var(--accent) 6%, var(--surface-2)); }
.lp-device-code .code { font-family: var(--font-mono); font-size: 25px; font-weight: 800; letter-spacing: 5px; color: var(--accent-text); }
.lp-device-code .cp { font-size: var(--fs-xs); font-weight: var(--fw-bold); color: var(--text-3); }
.lp-device-status { font-size: var(--fs-sm); text-align: center; font-family: var(--font-mono); letter-spacing: .4px; color: var(--text-3); }
.lp-device-status.pending { color: var(--accent-text); }
.lp-device-status.approved { color: var(--st-running); }
.lp-device-status.expired, .lp-device-status.denied { color: var(--st-error); }

/* ========================= 14 · Toast ========================= */
.lp-toast { position: fixed; left: 50%; bottom: 30px; transform: translate(-50%, 180%); z-index: 200; display: flex; align-items: center; gap: var(--sp-2); padding: var(--sp-3) var(--sp-5); border-radius: var(--radius-xl); font-size: var(--fs-base); font-weight: var(--fw-semibold); color: var(--text); background: var(--surface-elevated); border: 1px solid var(--border-accent); backdrop-filter: blur(10px); -webkit-backdrop-filter: blur(10px); box-shadow: var(--shadow-lg); transition: transform .5s var(--ease-out); max-width: min(90vw, 460px); text-align: center; }
.lp-toast.show { transform: translate(-50%, 0); }

/* ========================= 15 · 入场动画 ========================= */
.lp-card { animation: cardIn .9s var(--ease-out) .05s both; }
@keyframes cardIn { from { opacity: 0; transform: translateY(34px) scale(.965); } to { opacity: 1; transform: none; } }
.login-page [data-anim] { opacity: 0; transform: translateY(16px); animation: lpIn .75s var(--ease-out) forwards; }
.login-page [data-anim="1"] { animation-delay: .10s; }
.login-page [data-anim="2"] { animation-delay: .20s; }
.login-page [data-anim="3"] { animation-delay: .32s; }
@keyframes lpIn { from { opacity: 0; transform: translateY(16px); } to { opacity: 1; transform: none; } }

.lp-float { position: relative; margin-top: var(--sp-8); padding: var(--sp-4); border-radius: var(--radius-xl); max-width: 430px; background: var(--glass-bg); border: 1px solid var(--glass-border); backdrop-filter: blur(14px); -webkit-backdrop-filter: blur(14px); box-shadow: var(--shadow-lg); display: flex; flex-direction: column; gap: var(--sp-3); will-change: transform; animation: lpFloatIn 1s var(--ease-out) both, lpFloat 6.5s var(--ease-out) 1s infinite; }
@keyframes lpFloatIn { from { opacity: 0; transform: translateY(22px); } to { opacity: 1; transform: translateY(0); } }
@keyframes lpFloat { 0%, 100% { transform: translateY(0); } 50% { transform: translateY(-11px); } }
.lp-float .lf-head { display: flex; align-items: center; gap: var(--sp-2); font-family: var(--font-mono); font-size: var(--fs-micro); letter-spacing: 1px; text-transform: uppercase; color: var(--text-2); }
.lp-float .lf-head .lf-dot { width: 8px; height: 8px; border-radius: 50%; background: var(--st-running); box-shadow: 0 0 10px var(--st-running); animation: pulse 2.2s infinite; }
.lp-float .agent-row { background: var(--glass-bg); border-color: var(--glass-border); color: var(--text); }
.lp-float .agent-row.on { background: var(--accent-tint); border-color: var(--border-accent); }
.lp-float .agent-row .tx b { color: var(--text); }
.lp-float .agent-row .tx small { color: var(--text-3); }
.lp-float .agent-row .pill.run { color: var(--st-running); background: color-mix(in srgb, var(--st-running) 20%, transparent); }
.lp-float .agent-row .pill.run::before { background: var(--st-running); box-shadow: 0 0 8px var(--st-running); }
.lp-float .agent-row .pill.wait { color: var(--accent-3); background: color-mix(in srgb, var(--accent-3) 18%, transparent); }
.lp-float .agent-row .pill.wait::before { background: var(--accent-3); }
.lp-float .agent-row .pill.idle { color: var(--text-3); background: var(--glass-bg); }
.lp-float .agent-row .pill.idle::before { background: var(--text-4); }
.lp-float .device-eq { height: 26px; margin-top: 2px; }
.lp-float .device-eq i { background: linear-gradient(180deg, var(--accent-text), var(--accent)); opacity: .85; }

/* ========================= 16 · 响应式 / 无障碍 ========================= */
@media (max-width: 900px) {
  .lp-main { grid-template-columns: 1fr; }
  .lp-brand { display: none; }
  .lp-side { padding: var(--sp-6) var(--sp-4); }
  .lp-card { padding: var(--sp-6) var(--sp-8); }
  .lp-mobile-hero { display: flex; align-items: center; gap: var(--sp-3); margin: var(--sp-1) auto var(--sp-5); padding: var(--sp-3) var(--sp-4); border-radius: var(--radius-xl); width: 100%; max-width: 440px; background: var(--surface); border: 1px solid var(--border-strong); backdrop-filter: blur(16px); box-shadow: var(--shadow-md); }
  .lp-mobile-hero .mh-mark { width: 42px; height: 42px; border-radius: 13px; flex: none; display: grid; place-items: center; background: linear-gradient(150deg, var(--accent), var(--accent-text)); box-shadow: 0 14px 30px -14px var(--glow); color: var(--text-inverse); }
  .lp-mobile-hero .mh-mark svg { width: 21px; height: 21px; }
  .lp-mobile-hero b { display: block; font-size: var(--fs-md); font-weight: 800; letter-spacing: -.3px; line-height: 1.25; }
  .lp-mobile-hero small { display: block; font-size: var(--fs-xs); color: var(--text-3); margin-top: var(--sp-1); letter-spacing: .2px; }
}
@media (prefers-reduced-motion: reduce) {
  .login-page [data-anim], .lp-card, .lp-float { animation: none !important; opacity: 1 !important; transform: none !important; }
  .lf-dot { animation: none; }
}

/* ============================================================
 * 17 · 登录页收进「高指定制」世界
 *
 * 登录页原本是「SKYLINE · 晴空蓝」：山景照片 + 玻璃拟态 + 渐变大字，
 * 与登录后的控制台是两套世界。极光层、玻璃顶栏、渐变品牌块已直接改写成
 * 制图版本（见上文 §4/§9/§10），本节只剩还未并入基础规则的结构性覆盖。
 * =========================================================== */

.brand-name {
  font-family: var(--font-latin);
  font-weight: var(--fw-bold);
  letter-spacing: 0;
}
.brand-name small {
  font-family: var(--font-mono);
  letter-spacing: 0.2em;
}

/* 标签页：分段控件改成"下划线指示" */
.lp-tabs {
  border-radius: 0;
  background: transparent;
  border: 0;
  border-bottom: 1px solid var(--border);
  padding: 0;
  gap: 0;
  margin: var(--sp-4) 0 var(--sp-5);
}
.lp-tabs-ind {
  top: auto;
  bottom: -1px;
  left: 0;
  height: 2px;
  border-radius: 0;
  background: var(--accent);
  box-shadow: none;
  width: calc(100% / 4);
}
.lp-tab {
  border-radius: 0;
  padding: var(--sp-2) 0;
  font-size: var(--fs-sm);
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
  border-bottom: 1px solid var(--border);
  padding: 0;
  gap: 0;
}
.lp-method {
  border-radius: 0;
  padding: var(--sp-2) 0;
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
  background: var(--accent);
}

/* 输入框：直角、细线、聚焦加方框 */
.fld input {
  border-radius: var(--radius-md);
  border: 1px solid var(--border);
  background: var(--surface-elevated);
}
.fld input:focus {
  border-color: var(--accent);
  box-shadow: 0 0 0 3px var(--glow);
}
.fld .ul {
  display: none;
}
.fld .eye {
  border-radius: var(--radius-sm);
}
.chk .bx {
  border-radius: var(--radius-sm);
}
.lp-send {
  border-radius: var(--radius-sm);
}

/* 按钮：实底、直角、按下凹陷 */
.btn,
.auth-submit,
.auth-soc button {
  border-radius: var(--radius-md);
}
.btn-ghost {
  background: transparent;
  border: 1px solid var(--border);
  backdrop-filter: none;
  -webkit-backdrop-filter: none;
}
.btn-ghost:hover {
  border-color: var(--accent);
  color: var(--accent);
}
.btn:active,
.auth-submit:active,
.auth-soc button:active {
  transform: translateY(1px) scale(0.988);
}
/* 注意：`.login-page button` 的特异性是 0,1,1，高于 `.auth-submit` 的 0,1,0，
   所以必须写成 `.login-page .auth-submit` 才能压过它 —— 否则主按钮背景会被重置成透明。 */
.login-page .auth-submit {
  background: var(--accent);
  color: var(--text-inverse);
  box-shadow: none;
  font-weight: var(--fw-semibold);
  letter-spacing: 0.02em;
}
.login-page .auth-submit:hover {
  filter: none;
  background: var(--accent);
  color: var(--text-inverse);
  box-shadow: 0 0 0 1px var(--accent), 0 6px 20px -10px var(--glow);
}
.login-page .auth-submit .lbl,
.login-page .auth-submit .ck {
  color: var(--text-inverse);
}
.auth-soc button {
  background: transparent;
  border: 1px solid var(--border);
}
.auth-soc button:hover {
  transform: none;
  border-color: var(--accent);
}
.auth-div {
  /* 「其他方式」是中文分隔标签，不跟着这套变体降到微号 */
  font-size: var(--fs-xs);
  letter-spacing: 0.06em;
  text-transform: uppercase;
}

/* 浮动状态卡：从玻璃改为纸面面板 */
.lp-float {
  border-radius: var(--radius-lg);
  background: var(--surface-elevated);
  border: 1px solid var(--border-strong);
  backdrop-filter: none;
  -webkit-backdrop-filter: none;
  box-shadow: none;
  animation: lpFloatIn 0.9s var(--ease-out) both;
}
.lp-float .lf-head {
  font-size: var(--fs-nano);
  letter-spacing: 0.18em;
}
.agent-row {
  border-radius: var(--radius-sm);
  border: 1px solid var(--border);
  background: var(--glass-bg-2);
}
.agent-row .av {
  border-radius: var(--radius-sm);
  box-shadow: none;
}
.agent-row .pill {
  border-radius: var(--radius-sm);
  letter-spacing: 0.1em;
  text-transform: uppercase;
}
.lp-float .agent-row .pill {
  border: 1px solid currentColor;
  background: transparent;
}

/* Toast：直角深底 */
.lp-toast {
  border-radius: var(--radius-md);
  background: var(--surface-elevated);
  border: 1px solid var(--accent);
  backdrop-filter: none;
  -webkit-backdrop-filter: none;
}

/* 设备码：虚线框改成实线 */
.lp-device-banner,
.lp-device-code {
  border-radius: var(--radius-md);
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