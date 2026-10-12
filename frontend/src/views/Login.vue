<script setup lang="ts">
/**
 * 本文件用途：登录 / 注册 / 找回密码页 —— 三玻璃球「凝聚」转场（球 ↔ 居中玻璃卡片）。
 * 依据契约：
 *   - 用户提供的《玻璃拟态球体·三态切换》设计稿：hover 缩放≤1.08、上浮≤-4px；转场 0.35~0.45s ease-out；
 *     凝聚粒子 12~20 片、扩散 40~80px、寿命≤0.3s；无任何自动循环动画
 *   - contracts/openapi/java-api.yaml 第二节 auth：登录 password/phone/email；注册 username+password+phone+phone_code；
 *     找回密码 phone+phone_code+new_password；验证码 6 位/5 分钟、同一 target 60s 不可重发
 * 主要责任：三态转场编排（凝聚粒子 / 球↔卡片变形 / 次级球切换）、真实表单逻辑、可访问性与 reduced-motion 兜底。
 * 说明：认证请求体组装、校验、倒计时、回跳逻辑与原实现保持一致，仅重塑交互与视觉；颜色一律取自 theme.css 令牌。
 */
import { computed, onBeforeUnmount, reactive, ref } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import { ElMessage } from 'element-plus'
import ParticleField from '@/components/ParticleField.vue'
import { useAuthStore } from '@/stores/auth'
import type { VerificationScene } from '@/api/auth'

const route = useRoute()
const router = useRouter()
const auth = useAuthStore()

/** 页面模式：登录 / 注册 / 找回密码 */
type PageMode = 'login' | 'register' | 'reset'
/** 登录方式 */
type LoginMethod = 'password' | 'phone' | 'email'

interface ModeMeta {
  value: PageMode
  label: string
  /** 球下方副标题（信息密度） */
  sub: string
  /** 球内图标（24×24 path） */
  icon: string
}
const modes: ModeMeta[] = [
  {
    value: 'login',
    label: '登录',
    sub: '使用已有账户',
    icon: 'M12 11a3.5 3.5 0 1 0 0-7 3.5 3.5 0 0 0 0 7Zm0 2c-3 0-5.5 1.6-5.5 3.5V18h11v-1.5C17.5 14.6 15 13 12 13Z'
  },
  {
    value: 'register',
    label: '注册',
    sub: '创建新账户',
    icon: 'M10 11a3.5 3.5 0 1 0 0-7 3.5 3.5 0 0 0 0 7Zm0 2c-3 0-5.5 1.6-5.5 3.5V18h8v-1.5c0-1 .4-1.9 1.1-2.7A11 11 0 0 0 10 13Zm8-3V8h-2v2h-2v2h2v2h2v-2h2v-2h-2Z'
  },
  {
    value: 'reset',
    label: '找回密码',
    sub: '重置登录密码',
    icon: 'M14.5 5a4.5 4.5 0 1 0 3.2 7.7l-1 1 1 1-1 1 1 1-1.6 1.6-1.4-1.4-1 1 1.4 1.4-1.6 1.6L10 19.6 17.7 12A4.5 4.5 0 0 0 14.5 5Zm1.4 3.2a1.2 1.2 0 1 1 0-2.4 1.2 1.2 0 0 1 0 2.4Z'
  }
]
const method_tabs: { value: LoginMethod; label: string }[] = [
  { value: 'password', label: '账号密码' },
  { value: 'phone', label: '手机验证码' },
  { value: 'email', label: '邮箱验证码' }
]

/** 视图状态：三球横排（balls）/ 激活卡片（form） */
const stage = ref<'balls' | 'form'>('balls')
const mode = ref<PageMode>('login')
const method = ref<LoginMethod>('password')
const loading = ref(false)

const active_label = computed(() => modes.find((m) => m.value === mode.value)?.label ?? '')
/** 卡片下方次级球（除当前激活项外的另外两个选项） */
const other_modes = computed(() => modes.filter((m) => m.value !== mode.value))
/** 卡片入场起点横向偏移（从被点击球体位置凝聚而来） */
const form_from_x = ref(0)

/** 指针跟随：高光位移 ±6px + 球体 3D 倾斜 ±4°（克制不扰操作） */
const ball_off = reactive<Record<PageMode, { x: number; y: number; rx: number; ry: number }>>({
  login: { x: 0, y: 0, rx: 0, ry: 0 },
  register: { x: 0, y: 0, rx: 0, ry: 0 },
  reset: { x: 0, y: 0, rx: 0, ry: 0 }
})
const MAX_TILT = 6
const MAX_ROT = 4
function on_ball_move(target: PageMode, e: MouseEvent): void {
  const el = e.currentTarget as HTMLElement | null
  if (!el) return
  const r = el.getBoundingClientRect()
  const nx = (e.clientX - r.left - r.width / 2) / (r.width / 2)
  const ny = (e.clientY - r.top - r.height / 2) / (r.height / 2)
  ball_off[target] = {
    x: Math.round(nx * MAX_TILT),
    y: Math.round(ny * MAX_TILT),
    rx: Math.round(-ny * MAX_ROT),
    ry: Math.round(nx * MAX_ROT)
  }
}
function on_ball_leave(target: PageMode): void {
  ball_off[target] = { x: 0, y: 0, rx: 0, ry: 0 }
}

/** 克制的成功 / 失败反馈 */
type FeedbackState = '' | 'ok' | 'err'
const card_state = ref<FeedbackState>('')
let feedback_timer: ReturnType<typeof setTimeout> | null = null

/** 验证码倒计时秒数 */
const countdown = ref(0)
let countdown_timer: ReturnType<typeof setInterval> | null = null

const login_form = reactive({
  username: '',
  password: '',
  phone: '',
  phone_code: '',
  email: '',
  email_code: ''
})
const register_form = reactive({
  username: '',
  password: '',
  phone: '',
  phone_code: '',
  email: ''
})
const reset_form = reactive({
  phone: '',
  phone_code: '',
  new_password: ''
})

/** 中国大陆 11 位手机号基础校验 */
const PHONE_PATTERN = /^1[3-9]\d{9}$/

/** 注册 / 找回的步骤完成态（微状态，仅反映已填内容，不做假进度） */
const register_steps = computed(() => [
  { label: '手机号', done: PHONE_PATTERN.test(register_form.phone) },
  { label: '验证码', done: register_form.phone_code.length === 6 },
  { label: '账户', done: register_form.username.length > 0 && register_form.password.length >= 6 }
])
const reset_steps = computed(() => [
  { label: '手机号', done: PHONE_PATTERN.test(reset_form.phone) },
  { label: '验证码', done: reset_form.phone_code.length === 6 },
  { label: '新密码', done: reset_form.new_password.length >= 6 }
])
const active_steps = computed(() => (mode.value === 'register' ? register_steps.value : reset_steps.value))

/** reduced-motion：禁用破裂粒子与变形，改为即时切换 */
const reduced_motion = ref(false)
if (typeof window !== 'undefined' && typeof window.matchMedia === 'function') {
  reduced_motion.value = window.matchMedia('(prefers-reduced-motion: reduce)').matches
}

/** 凝聚粒子（从 40~80px 环向球心收拢，≤0.3s 淡出） */
interface Burst {
  x: number
  y: number
  n: number
}
const burst = ref<Burst | null>(null)
let burst_timer: ReturnType<typeof setTimeout> | null = null

function spawn_burst(offset_x: number): void {
  if (reduced_motion.value || typeof window === 'undefined') return
  burst.value = { x: window.innerWidth / 2 + offset_x, y: window.innerHeight / 2, n: 16 }
  if (burst_timer) clearTimeout(burst_timer)
  burst_timer = setTimeout(() => {
    burst.value = null
    burst_timer = null
  }, 320)
}

function burst_span_style(i: number): Record<string, string> {
  const angle = (360 / 16) * i + (i % 2) * 9
  const radius = 44 + (i % 5) * 9
  const size = 5 + (i % 3) * 2
  return {
    '--a': `${angle}deg`,
    '--r': `${radius}px`,
    '--s': `${size}px`,
    'animation-delay': `${(i % 4) * 12}ms`
  }
}

/** 三个球体的横向偏移（与球径+间距一致，用于卡片凝聚起点） */
function offset_for(m: PageMode): number {
  return m === 'login' ? -142 : m === 'register' ? 0 : 142
}

/** 选中某个选项：凝聚 → 变形为卡片 */
function enter_form(next: PageMode): void {
  form_from_x.value = offset_for(next)
  spawn_burst(form_from_x.value)
  mode.value = next
  if (next === 'login') method.value = 'password'
  stage.value = 'form'
}

/** 反向：凝聚收回 → 三球回到初始横排 */
function back_to_balls(): void {
  spawn_burst(form_from_x.value)
  stage.value = 'balls'
}

function start_countdown(): void {
  countdown.value = 60
  countdown_timer = setInterval(() => {
    countdown.value -= 1
    if (countdown.value <= 0 && countdown_timer) {
      clearInterval(countdown_timer)
      countdown_timer = null
    }
  }, 1000)
}

/** 反馈闪烁：成功脉冲 / 失败抖动，随后自动复位 */
function flash(state: Exclude<FeedbackState, ''>): void {
  card_state.value = state
  if (feedback_timer) clearTimeout(feedback_timer)
  feedback_timer = setTimeout(() => {
    card_state.value = ''
    feedback_timer = null
  }, 720)
}

onBeforeUnmount(() => {
  if (countdown_timer) clearInterval(countdown_timer)
  if (feedback_timer) clearTimeout(feedback_timer)
  if (burst_timer) clearTimeout(burst_timer)
})

/** 发送验证码（注册 / 登录 / 重置密码共用） */
async function handle_send_code(target: string, scene: VerificationScene): Promise<void> {
  if (countdown.value > 0) return
  if (!target) {
    ElMessage.warning('请先填写手机号或邮箱')
    return
  }
  if (scene !== 'bind_email' && target.includes('@') === false && !PHONE_PATTERN.test(target)) {
    ElMessage.warning('手机号格式不正确')
    return
  }
  try {
    await auth.sendCode({ target, type: scene, area_code: '+86' })
    ElMessage.success('验证码已发送，5 分钟内有效')
    start_countdown()
  } catch {
    // 错误提示由 request.ts 统一处理（如 42901 请求过于频繁）
  }
}

/** 登录成功后回跳 */
async function redirect_after_auth(): Promise<void> {
  const redirect = route.query.redirect as string | undefined
  await router.replace(redirect && redirect.startsWith('/') ? redirect : { name: 'dashboard' })
}

async function handle_login(): Promise<void> {
  loading.value = true
  try {
    if (method.value === 'password') {
      if (!login_form.username || !login_form.password) {
        ElMessage.warning('请输入账号与密码')
        return
      }
      await auth.login({
        method: 'password',
        username: login_form.username,
        password: login_form.password
      })
    } else if (method.value === 'phone') {
      if (!PHONE_PATTERN.test(login_form.phone) || !login_form.phone_code) {
        ElMessage.warning('请填写正确的手机号与验证码')
        return
      }
      await auth.login({
        method: 'phone',
        phone: login_form.phone,
        phone_code: login_form.phone_code
      })
    } else {
      if (!login_form.email || !login_form.email_code) {
        ElMessage.warning('请填写邮箱与验证码')
        return
      }
      await auth.login({
        method: 'email',
        email: login_form.email,
        email_code: login_form.email_code
      })
    }
    ElMessage.success('登录成功')
    flash('ok')
    await redirect_after_auth()
  } catch {
    // 统一错误提示已在 request.ts 处理
    flash('err')
  } finally {
    loading.value = false
  }
}

async function handle_register(): Promise<void> {
  if (!PHONE_PATTERN.test(register_form.phone)) {
    ElMessage.warning('手机号格式不正确')
    return
  }
  loading.value = true
  try {
    await auth.register({
      username: register_form.username,
      password: register_form.password,
      phone: register_form.phone,
      phone_code: register_form.phone_code,
      // 邮箱为可选，留空不提交
      email: register_form.email || undefined
    })
    ElMessage.success('注册成功，已自动登录')
    flash('ok')
    await redirect_after_auth()
  } catch {
    // 40901/40902/40903 等错误由 request.ts 统一提示
    flash('err')
  } finally {
    loading.value = false
  }
}

async function handle_reset(): Promise<void> {
  if (!PHONE_PATTERN.test(reset_form.phone)) {
    ElMessage.warning('手机号格式不正确')
    return
  }
  loading.value = true
  try {
    await auth.resetPassword({
      phone: reset_form.phone,
      phone_code: reset_form.phone_code,
      new_password: reset_form.new_password
    })
    ElMessage.success('密码已重置，请重新登录')
    flash('ok')
    mode.value = 'login'
    method.value = 'password'
  } catch {
    // 统一错误提示
    flash('err')
  } finally {
    loading.value = false
  }
}
</script>

<template>
  <div class="auth">
    <div class="auth__bg" aria-hidden="true">
      <ParticleField />
      <span class="auth__blob auth__blob--a" />
      <span class="auth__blob auth__blob--b" />
      <span class="auth__blob auth__blob--c" />
    </div>

    <main class="auth__stage">
      <!-- 初始：三个玻璃球 -->
      <section class="balls-view" :class="{ out: stage === 'form' }" :aria-hidden="stage === 'form'">
        <header class="brand">
          <span class="brand__logo" aria-hidden="true">V</span>
          <h1 class="brand__name text-aurora">Verbot 沃博特</h1>
          <p class="brand__tag">多智能体桌面 AI 协作助手</p>
        </header>

        <div class="balls-stage">
          <span class="orbit" aria-hidden="true" />
          <svg class="constellation" viewBox="0 0 560 180" aria-hidden="true">
            <path class="arc" d="M104 70 Q280 8 456 70" />
            <path class="arc" d="M104 70 Q280 132 456 70" />
          </svg>
          <div class="balls">
            <div v-for="m in modes" :key="m.value" class="ball-item">
              <button
                type="button"
                class="ball"
                :class="`ball--${m.value}`"
                :style="{
                  '--mx': `${ball_off[m.value].x}px`,
                  '--my': `${ball_off[m.value].y}px`,
                  '--rx': `${ball_off[m.value].rx}deg`,
                  '--ry': `${ball_off[m.value].ry}deg`
                }"
                :tabindex="stage === 'form' ? -1 : 0"
                :aria-label="`${m.label}入口`"
                @click="enter_form(m.value)"
                @mousemove="on_ball_move(m.value, $event)"
                @mouseleave="on_ball_leave(m.value)"
              >
                <span class="ball__glow" aria-hidden="true" />
                <span class="ball__shine" aria-hidden="true" />
                <span class="ball__badge">
                  <svg class="ball__icon" viewBox="0 0 24 24" aria-hidden="true">
                    <path :d="m.icon" />
                  </svg>
                </span>
                <span class="ball__label">{{ m.label }}</span>
              </button>
              <span class="ball__ground" aria-hidden="true" />
              <span class="ball-cap">{{ m.sub }}</span>
            </div>
          </div>
        </div>

        <ul class="features">
          <li>本地优先</li>
          <li>多智能体协作</li>
          <li>多用户数据隔离</li>
        </ul>
      </section>

      <!-- 激活：居中玻璃卡片 + 卡片下方次级玻璃球 -->
      <section
        class="form-view"
        :class="{ in: stage === 'form', 'no-motion': reduced_motion }"
        :style="{ '--from-x': `${form_from_x}px` }"
        :aria-hidden="stage !== 'form'"
      >
        <div
          class="card glass-panel"
          :class="{ 'is-ok': card_state === 'ok', 'is-err': card_state === 'err' }"
        >
          <span class="card__bloodline" aria-hidden="true" />
          <h2 class="card__title">{{ active_label }}</h2>

          <ol v-if="mode !== 'login'" class="steps">
            <li v-for="(s, i) in active_steps" :key="s.label" class="steps__i" :class="{ done: s.done }">
              <span class="steps__n">{{ i + 1 }}</span>
              <span class="steps__t">{{ s.label }}</span>
            </li>
          </ol>

          <template v-if="mode === 'login'">
            <div class="seg" role="tablist" aria-label="登录方式">
              <button
                v-for="t in method_tabs"
                :key="t.value"
                type="button"
                role="tab"
                class="seg__btn"
                :class="{ on: method === t.value }"
                :aria-selected="method === t.value"
                :tabindex="stage === 'form' ? 0 : -1"
                @click="method = t.value"
              >
                {{ t.label }}
              </button>
            </div>

            <template v-if="method === 'password'">
              <label class="field">
                <span class="field__lb">用户名</span>
                <input
                  v-model="login_form.username"
                  class="field__in"
                  type="text"
                  autocomplete="username"
                  placeholder="注册时填写的用户名"
                />
              </label>
              <label class="field">
                <span class="field__lb">密码</span>
                <input
                  v-model="login_form.password"
                  class="field__in"
                  type="password"
                  autocomplete="current-password"
                  placeholder="6-32 位密码"
                />
              </label>
            </template>

            <template v-else-if="method === 'phone'">
              <label class="field">
                <span class="field__lb">手机号</span>
                <input v-model="login_form.phone" class="field__in" type="tel" placeholder="中国大陆 11 位手机号" />
              </label>
              <label class="field">
                <span class="field__lb">验证码</span>
                <span class="code-row">
                  <input v-model="login_form.phone_code" class="field__in" maxlength="6" placeholder="6 位数字" />
                  <button
                    type="button"
                    class="code-btn"
                    :disabled="countdown > 0"
                    @click="handle_send_code(login_form.phone, 'login')"
                  >
                    {{ countdown > 0 ? `${countdown}s` : '获取验证码' }}
                  </button>
                </span>
              </label>
            </template>

            <template v-else>
              <label class="field">
                <span class="field__lb">邮箱</span>
                <input v-model="login_form.email" class="field__in" type="email" placeholder="已绑定的邮箱" />
              </label>
              <label class="field">
                <span class="field__lb">验证码</span>
                <span class="code-row">
                  <input v-model="login_form.email_code" class="field__in" maxlength="6" placeholder="6 位数字" />
                  <button
                    type="button"
                    class="code-btn"
                    :disabled="countdown > 0"
                    @click="handle_send_code(login_form.email, 'login')"
                  >
                    {{ countdown > 0 ? `${countdown}s` : '获取验证码' }}
                  </button>
                </span>
              </label>
            </template>

            <button type="button" class="submit" :disabled="loading" @click="handle_login">
              {{ loading ? '处理中…' : '登录' }}
            </button>
          </template>

          <template v-else-if="mode === 'register'">
            <label class="field">
              <span class="field__lb">用户名</span>
              <input v-model="register_form.username" class="field__in" type="text" placeholder="3-50 字符，系统内唯一" />
            </label>
            <label class="field">
              <span class="field__lb">密码</span>
              <input v-model="register_form.password" class="field__in" type="password" placeholder="6-32 位密码" />
            </label>
            <label class="field">
              <span class="field__lb">手机号</span>
              <input v-model="register_form.phone" class="field__in" type="tel" placeholder="中国大陆 11 位手机号（必填）" />
            </label>
            <label class="field">
              <span class="field__lb">短信验证码</span>
              <span class="code-row">
                <input v-model="register_form.phone_code" class="field__in" maxlength="6" placeholder="6 位数字" />
                <button
                  type="button"
                  class="code-btn"
                  :disabled="countdown > 0"
                  @click="handle_send_code(register_form.phone, 'register')"
                >
                  {{ countdown > 0 ? `${countdown}s` : '获取验证码' }}
                </button>
              </span>
            </label>
            <label class="field">
              <span class="field__lb">邮箱（可选，推荐绑定）</span>
              <input v-model="register_form.email" class="field__in" type="email" placeholder="可跳过，后续在个人中心绑定" />
            </label>
            <button type="button" class="submit" :disabled="loading" @click="handle_register">
              {{ loading ? '处理中…' : '注册并登录' }}
            </button>
          </template>

          <template v-else>
            <label class="field">
              <span class="field__lb">已注册手机号</span>
              <input v-model="reset_form.phone" class="field__in" type="tel" placeholder="中国大陆 11 位手机号" />
            </label>
            <label class="field">
              <span class="field__lb">短信验证码</span>
              <span class="code-row">
                <input v-model="reset_form.phone_code" class="field__in" maxlength="6" placeholder="6 位数字" />
                <button
                  type="button"
                  class="code-btn"
                  :disabled="countdown > 0"
                  @click="handle_send_code(reset_form.phone, 'reset_password')"
                >
                  {{ countdown > 0 ? `${countdown}s` : '获取验证码' }}
                </button>
              </span>
            </label>
            <label class="field">
              <span class="field__lb">新密码</span>
              <input v-model="reset_form.new_password" class="field__in" type="password" placeholder="6-32 位新密码" />
            </label>
            <button type="button" class="submit" :disabled="loading" @click="handle_reset">
              {{ loading ? '处理中…' : '重置密码' }}
            </button>
          </template>

          <!-- TODO(P1)：接入图形验证码/滑块与人机校验，降低短信轰炸风险 -->
          <p class="card__note">多用户数据隔离 · 每个账户独立管理自己的 Agent 集群与全局记忆</p>
        </div>

        <div class="minis">
          <button
            v-for="m in other_modes"
            :key="m.value"
            type="button"
            class="mini"
            :class="`mini--${m.value}`"
            :tabindex="stage === 'form' ? 0 : -1"
            @click="enter_form(m.value)"
          >
            <svg class="mini__icon" viewBox="0 0 24 24" aria-hidden="true">
              <path :d="m.icon" />
            </svg>
            <span>{{ m.label }}</span>
          </button>
          <button type="button" class="mini mini--back" :tabindex="stage === 'form' ? 0 : -1" @click="back_to_balls">
            返回
          </button>
        </div>
      </section>
    </main>

    <footer class="auth__foot">
      <span class="auth__dot" aria-hidden="true" />
      Verbot v0.1.0 · Vue 3 · SpringBoot 3 · 仅支持 Windows / Chrome · Edge
    </footer>

    <!-- 破裂粒子：从球心向四周扩散 -->
    <div v-if="burst" class="burst" :style="{ left: `${burst.x}px`, top: `${burst.y}px` }" aria-hidden="true">
      <span v-for="i in burst.n" :key="i" class="burst__shard" :style="burst_span_style(i - 1)" />
    </div>
  </div>
</template>

<style scoped>
/* ============================ 页面骨架 / 背景层 ============================ */
.auth {
  position: relative;
  display: flex;
  flex-direction: column;
  align-items: center;
  justify-content: center;
  gap: 18px;
  min-height: 100vh;
  padding: 32px 20px;
  background: radial-gradient(
    120% 120% at 50% 0%,
    color-mix(in srgb, var(--accent) 12%, var(--bg)) 0%,
    var(--bg) 58%
  );
}

.auth__bg {
  --auth-aurora-a: var(--accent);
  --auth-aurora-b: var(--accent-text);
  --auth-aurora-c: color-mix(in srgb, var(--accent) 42%, var(--st-done));
  position: fixed;
  inset: 0;
  z-index: 0;
  overflow: hidden;
  pointer-events: none;
}

.auth__blob {
  position: absolute;
  width: 46vmax;
  height: 46vmax;
  border-radius: 50%;
  filter: blur(90px);
  opacity: 0.5;
  will-change: transform;
}
.auth__blob--a {
  top: -20vmax;
  left: -10vmax;
  background: radial-gradient(circle at 35% 35%, var(--auth-aurora-a), transparent 70%);
  animation: drift-a 24s ease-in-out infinite alternate;
}
.auth__blob--b {
  right: -14vmax;
  bottom: -18vmax;
  background: radial-gradient(circle at 50% 50%, var(--auth-aurora-b), transparent 70%);
  animation: drift-b 30s ease-in-out infinite alternate;
}
.auth__blob--c {
  left: 32%;
  bottom: -24vmax;
  width: 38vmax;
  height: 38vmax;
  opacity: 0.4;
  background: radial-gradient(circle at 50% 50%, var(--auth-aurora-c), transparent 72%);
  animation: drift-c 26s ease-in-out infinite alternate;
}

@keyframes drift-a {
  from {
    transform: translate3d(0, 0, 0) scale(1);
  }
  to {
    transform: translate3d(6vmax, 4vmax, 0) scale(1.12);
  }
}
@keyframes drift-b {
  from {
    transform: translate3d(0, 0, 0) scale(1.08);
  }
  to {
    transform: translate3d(-7vmax, -5vmax, 0) scale(1);
  }
}
@keyframes drift-c {
  from {
    transform: translate3d(-4vmax, 2vmax, 0) scale(1);
  }
  to {
    transform: translate3d(5vmax, -4vmax, 0) scale(1.15);
  }
}

/* ============================ 舞台（两视图叠放） ============================ */
.auth__stage {
  position: relative;
  z-index: 1;
  display: grid;
  place-items: center;
  width: 640px;
  max-width: 100%;
}

.balls-view,
.form-view {
  grid-area: 1 / 1;
  display: flex;
  flex-direction: column;
  align-items: center;
  justify-content: center;
  gap: 22px;
}

/* ============================ 品牌（三球视图上方） ============================ */
.brand {
  display: flex;
  flex-direction: column;
  align-items: center;
  gap: 6px;
  margin-bottom: 4px;
}
.brand__logo {
  display: inline-flex;
  align-items: center;
  justify-content: center;
  width: 40px;
  height: 40px;
  border-radius: 12px;
  font-weight: 700;
  font-size: 20px;
  color: #fff;
  background: linear-gradient(145deg, var(--accent), var(--accent-hover));
  box-shadow: 0 8px 22px color-mix(in srgb, var(--accent) 45%, transparent);
}
.brand__name {
  margin: 6px 0 0;
  font-size: 23px;
  font-weight: 600;
}
.brand__tag {
  margin: 0;
  font-size: 12.5px;
  color: rgba(255, 255, 255, 0.6);
}

/* ============================ 三玻璃球 ============================ */
/* 星座轨道：淡轨道环 + 细亮弧，承接负空间 */
.balls-stage {
  position: relative;
  display: flex;
  align-items: center;
  justify-content: center;
}
.orbit {
  position: absolute;
  top: 50%;
  left: 50%;
  width: 620px;
  height: 258px;
  transform: translate(-50%, -50%);
  border: 1px solid rgba(255, 255, 255, 0.07);
  border-radius: 50%;
  pointer-events: none;
}
.constellation {
  position: absolute;
  top: 50%;
  left: 50%;
  width: 560px;
  height: 180px;
  transform: translate(-50%, -50%);
  pointer-events: none;
  overflow: visible;
}
.arc {
  fill: none;
  stroke: rgba(var(--accent-rgb, 167, 139, 250), 0.5);
  stroke-width: 1;
  stroke-dasharray: 3 7;
  stroke-linecap: round;
}
.balls {
  position: relative;
  z-index: 1;
  display: flex;
  align-items: flex-start;
  gap: 36px;
}
.ball-item {
  display: flex;
  flex-direction: column;
  align-items: center;
  gap: 8px;
}

/* 每个选项一个低饱和主色（虹彩细边 / 底部折射光斑 / hover 提亮取它） */
.ball--login {
  --ball-hue: 167, 139, 250;
}
.ball--register {
  --ball-hue: 103, 232, 249;
}
.ball--reset {
  --ball-hue: 252, 211, 153;
}

.ball {
  position: relative;
  width: 140px;
  height: 140px;
  border-radius: 50%;
  display: inline-flex;
  flex-direction: column;
  align-items: center;
  justify-content: center;
  gap: 4px;
  color: #fff;
  background:
    url("data:image/svg+xml,%3Csvg xmlns='http://www.w3.org/2000/svg' width='80' height='80'%3E%3Cfilter id='n'%3E%3CfeTurbulence type='fractalNoise' baseFrequency='0.85' numOctaves='2' stitchTiles='stitch'/%3E%3C/filter%3E%3Crect width='100%25' height='100%25' filter='url(%23n)' opacity='0.05'/%3E%3C/svg%3E"),
    rgba(255, 255, 255, 0.12);
  border: 1px solid rgba(255, 255, 255, 0.2);
  backdrop-filter: blur(14px) saturate(150%);
  -webkit-backdrop-filter: blur(14px) saturate(150%);
  overflow: hidden;
  transform: perspective(700px) rotateX(var(--rx, 0deg)) rotateY(var(--ry, 0deg));
  transform-style: preserve-3d;
  box-shadow:
    0 14px 34px rgba(0, 0, 0, 0.4),
    inset 0 1px 0 rgba(255, 255, 255, 0.28),
    inset 0 -14px 28px rgba(0, 0, 0, 0.18);
  transition:
    transform 0.2s ease-out,
    background 0.25s ease-out,
    border-color 0.25s ease-out,
    box-shadow 0.25s ease-out;
}
/* 静态体积：右下暗 + 底部色彩 caustic（内折射光斑） */
.ball::before {
  content: '';
  position: absolute;
  inset: 0;
  border-radius: 50%;
  background:
    radial-gradient(circle at 68% 82%, rgba(0, 0, 0, 0.34) 0%, rgba(0, 0, 0, 0) 62%),
    radial-gradient(circle at 50% 120%, rgba(var(--ball-hue, 167, 139, 250), 0.62) 0%, rgba(0, 0, 0, 0) 58%);
  pointer-events: none;
}
/* 虹彩细边（棱镜折射感） */
.ball::after {
  content: '';
  position: absolute;
  inset: 0;
  border-radius: 50%;
  padding: 1px;
  background: conic-gradient(
    from 210deg,
    rgba(255, 255, 255, 0.55),
    rgba(var(--ball-hue, 167, 139, 250), 0.4),
    rgba(255, 255, 255, 0.15),
    rgba(var(--ball-hue, 167, 139, 250), 0.45),
    rgba(255, 255, 255, 0.55)
  );
  -webkit-mask: linear-gradient(#000 0 0) content-box, linear-gradient(#000 0 0);
  -webkit-mask-composite: xor;
  mask: linear-gradient(#000 0 0) content-box, linear-gradient(#000 0 0);
  mask-composite: exclude;
  opacity: 0.6;
  transition: opacity 0.25s ease-out;
  pointer-events: none;
}
/* 指针跟随高光（±6px，克制） */
.ball__glow {
  position: absolute;
  inset: 0;
  border-radius: 50%;
  background: radial-gradient(circle at 32% 26%, rgba(255, 255, 255, 0.6) 0%, rgba(255, 255, 255, 0) 30%);
  transform: translate(var(--mx, 0), var(--my, 0));
  transition: transform 0.18s ease-out;
  pointer-events: none;
}
/* 窗口高光：球面弧形亮 streak（玻璃球最强识别特征） */
.ball__shine {
  position: absolute;
  top: 11%;
  left: 15%;
  width: 48%;
  height: 26%;
  border-radius: 50%;
  background: linear-gradient(120deg, rgba(255, 255, 255, 0.55), rgba(255, 255, 255, 0));
  transform: rotate(-22deg);
  filter: blur(5px);
  pointer-events: none;
}
/* 图标徽章：内层微玻璃圆盘，形成"壳 / 芯"层次 */
.ball__badge {
  position: relative;
  display: inline-flex;
  align-items: center;
  justify-content: center;
  width: 44px;
  height: 44px;
  border-radius: 50%;
  background: rgba(255, 255, 255, 0.1);
  border: 1px solid rgba(255, 255, 255, 0.22);
  box-shadow: inset 0 1px 0 rgba(255, 255, 255, 0.3);
}
.ball__icon {
  position: relative;
  width: 22px;
  height: 22px;
  fill: rgba(255, 255, 255, 0.95);
}
/* 地面投影：模糊椭圆，让球"悬浮"而非"贴纸" */
.ball__ground {
  width: 100px;
  height: 16px;
  margin-top: -4px;
  border-radius: 50%;
  background: radial-gradient(ellipse at center, rgba(0, 0, 0, 0.45) 0%, rgba(0, 0, 0, 0) 70%);
  filter: blur(4px);
  pointer-events: none;
}
.ball__label {
  position: relative;
  font-size: 14px;
  font-weight: 500;
  letter-spacing: 0.02em;
}
.ball:hover {
  transform: perspective(700px) rotateX(var(--rx, 0deg)) rotateY(var(--ry, 0deg)) translateY(-4px)
    scale(1.06);
  background-color: rgba(255, 255, 255, 0.18);
  border-color: rgba(var(--ball-hue, 180, 210, 255), 0.5);
  box-shadow:
    0 16px 36px rgba(0, 0, 0, 0.45),
    0 0 26px rgba(var(--ball-hue, 180, 210, 255), 0.3),
    inset 0 1px 0 rgba(255, 255, 255, 0.32);
}
.ball:hover::after {
  opacity: 0.95;
}
.ball:focus-visible {
  outline: 2px solid rgba(var(--ball-hue, 180, 210, 255), 0.95);
  outline-offset: 4px;
}
.ball-cap {
  font-size: 11px;
  color: rgba(255, 255, 255, 0.5);
}
.balls__hint {
  margin: 0;
  font-size: 12px;
  color: rgba(255, 255, 255, 0.55);
}
/* 特性条：承接下方负空间（均为项目真实主张） */
.features {
  display: flex;
  align-items: center;
  gap: 10px;
  margin: 4px 0 0;
  padding: 0;
  list-style: none;
}
.features li {
  padding: 5px 12px;
  border-radius: 999px;
  font-size: 12px;
  color: rgba(255, 255, 255, 0.72);
  background: rgba(255, 255, 255, 0.06);
  border: 1px solid rgba(255, 255, 255, 0.12);
}

/* ============================ 视图转场（只动 transform/opacity） ============================ */
.balls-view {
  transition: opacity 0.3s ease-out, transform 0.4s ease-out;
}
.balls-view.out {
  opacity: 0;
  transform: scale(1.12);
  pointer-events: none;
}

.form-view {
  opacity: 0;
  transform: translateX(var(--from-x, 0px)) scale(0.28);
  transition: opacity 0.3s ease-out, transform 0.4s ease-out;
  pointer-events: none;
}
.form-view.in {
  opacity: 1;
  transform: none;
  pointer-events: auto;
}
.form-view.no-motion {
  transition: none;
}

/* ============================ 玻璃卡片 ============================ */
.card {
  position: relative;
  width: 384px;
  max-width: 100%;
  display: flex;
  flex-direction: column;
  gap: 14px;
  padding: 30px 28px;
}
.card.is-ok {
  animation: card-ok 0.72s ease;
}
.card.is-err {
  animation: card-shake 0.42s ease;
}
@keyframes card-ok {
  0% {
    box-shadow: var(--shadow-lg), inset 0 1px 0 var(--glass-highlight), 0 0 0 0 color-mix(in srgb, var(--st-running) 60%, transparent);
  }
  60% {
    box-shadow: var(--shadow-lg), inset 0 1px 0 var(--glass-highlight), 0 0 0 6px color-mix(in srgb, var(--st-running) 0%, transparent);
  }
  100% {
    box-shadow: var(--shadow-lg), inset 0 1px 0 var(--glass-highlight);
  }
}
@keyframes card-shake {
  0%,
  100% {
    transform: translateX(0);
  }
  20% {
    transform: translateX(-6px);
  }
  40% {
    transform: translateX(5px);
  }
  60% {
    transform: translateX(-3px);
  }
  80% {
    transform: translateX(2px);
  }
}
.card__title {
  margin: 0 0 2px;
  text-align: center;
  font-size: 19px;
  font-weight: 500;
  color: #fff;
}
/* 卡片顶部血脉：一道从原球高光延伸进来的亮边 */
.card__bloodline {
  position: absolute;
  top: 0;
  left: 12%;
  right: 12%;
  height: 1px;
  background: linear-gradient(
    90deg,
    rgba(255, 255, 255, 0),
    rgba(var(--accent-rgb, 167, 139, 250), 0.75),
    rgba(255, 255, 255, 0)
  );
}
/* 步骤指示（注册 / 找回，仅反映已填内容） */
.steps {
  display: flex;
  justify-content: center;
  gap: 14px;
  margin: 0;
  padding: 0;
  list-style: none;
}
.steps__i {
  display: inline-flex;
  align-items: center;
  gap: 6px;
  font-size: 11.5px;
  color: rgba(255, 255, 255, 0.5);
  transition: color 0.2s ease;
}
.steps__i.done {
  color: rgba(255, 255, 255, 0.92);
}
.steps__n {
  display: inline-flex;
  align-items: center;
  justify-content: center;
  width: 16px;
  height: 16px;
  border-radius: 50%;
  font-size: 10px;
  background: rgba(255, 255, 255, 0.12);
  border: 1px solid rgba(255, 255, 255, 0.2);
  transition: background 0.2s ease, border-color 0.2s ease;
}
.steps__i.done .steps__n {
  background: var(--accent);
  border-color: transparent;
}

/* 登录方式分段 */
.seg {
  display: flex;
  gap: 4px;
  padding: 3px;
  border-radius: 10px;
  background: rgba(255, 255, 255, 0.06);
}
.seg__btn {
  flex: 1;
  padding: 6px 4px;
  border-radius: 8px;
  font-size: 12px;
  color: rgba(255, 255, 255, 0.7);
  transition: background 0.15s ease, color 0.15s ease;
}
.seg__btn:hover {
  color: #fff;
}
.seg__btn.on {
  background: rgba(255, 255, 255, 0.16);
  color: #fff;
}

/* 表单 */
.field {
  display: flex;
  flex-direction: column;
  gap: 6px;
}
.field__lb {
  font-size: 12px;
  color: rgba(255, 255, 255, 0.65);
}
.field__in {
  width: 100%;
  padding: 10px 12px;
  border-radius: 12px;
  background: rgba(255, 255, 255, 0.15);
  border: 1px solid rgba(255, 255, 255, 0.18);
  color: #fff;
  outline: none;
  transition: border-color 0.15s ease, background 0.15s ease;
}
.field__in::placeholder {
  color: rgba(255, 255, 255, 0.45);
}
.field__in:focus {
  border-color: rgba(180, 210, 255, 0.6);
  background: rgba(255, 255, 255, 0.19);
}
.code-row {
  display: flex;
  gap: 8px;
}
.code-row .field__in {
  flex: 1;
}
.code-btn {
  flex-shrink: 0;
  padding: 0 14px;
  border-radius: 12px;
  font-size: 12px;
  color: #fff;
  background: rgba(255, 255, 255, 0.14);
  border: 1px solid rgba(255, 255, 255, 0.2);
  transition: background 0.15s ease;
}
.code-btn:hover:not(:disabled) {
  background: rgba(255, 255, 255, 0.22);
}
.code-btn:disabled {
  opacity: 0.5;
  cursor: not-allowed;
}
.submit {
  width: 100%;
  margin-top: 4px;
  padding: 11px;
  border-radius: 12px;
  font-size: 14px;
  font-weight: 500;
  color: #fff;
  background: var(--accent);
  transition: background 0.15s ease, opacity 0.15s ease;
}
.submit:hover:not(:disabled) {
  background: var(--accent-hover);
}
.submit:disabled {
  opacity: 0.6;
  cursor: not-allowed;
}
.card__note {
  margin: 2px 0 0;
  text-align: center;
  font-size: 11px;
  line-height: 1.5;
  color: rgba(255, 255, 255, 0.5);
}

/* ============================ 卡片下方次级玻璃球 ============================ */
.minis {
  display: flex;
  align-items: center;
  gap: 24px;
}
.mini {
  width: 88px;
  height: 88px;
  border-radius: 50%;
  display: inline-flex;
  flex-direction: column;
  align-items: center;
  justify-content: center;
  gap: 4px;
  font-size: 12px;
  color: #fff;
  background: rgba(255, 255, 255, 0.12);
  border: 1px solid rgba(255, 255, 255, 0.2);
  backdrop-filter: blur(14px) saturate(150%);
  -webkit-backdrop-filter: blur(14px) saturate(150%);
  box-shadow:
    0 8px 22px rgba(0, 0, 0, 0.32),
    inset 0 1px 0 rgba(255, 255, 255, 0.25);
  transition: transform 0.25s ease-out, background 0.25s ease-out, border-color 0.25s ease-out;
}
.mini__icon {
  width: 16px;
  height: 16px;
  fill: rgba(255, 255, 255, 0.85);
}
.mini--login {
  --ball-hue: 167, 139, 250;
}
.mini--register {
  --ball-hue: 103, 232, 249;
}
.mini--reset {
  --ball-hue: 252, 211, 153;
}
.mini:hover {
  transform: translateY(-4px) scale(1.06);
  background: rgba(255, 255, 255, 0.18);
  border-color: rgba(var(--ball-hue, 180, 210, 255), 0.5);
}
.mini:focus-visible {
  outline: 2px solid rgba(180, 210, 255, 0.9);
  outline-offset: 4px;
}
.mini--back {
  background: rgba(255, 255, 255, 0.06);
  color: rgba(255, 255, 255, 0.7);
  font-size: 12px;
}

/* ============================ 凝聚粒子 ============================ */
.burst {
  position: fixed;
  z-index: 5;
  width: 0;
  height: 0;
  pointer-events: none;
}
.burst__shard {
  position: absolute;
  left: 0;
  top: 0;
  width: var(--s, 6px);
  height: var(--s, 6px);
  border-radius: var(--br, 2px);
  background: rgba(255, 255, 255, 0.5);
  transform: translate(-50%, -50%);
  animation: shatter 0.3s ease-out forwards;
}
@keyframes shatter {
  from {
    transform: translate(-50%, -50%) rotate(var(--a, 0deg)) translateX(0);
    opacity: 0.6;
  }
  to {
    transform: translate(-50%, -50%) rotate(var(--a, 0deg)) translateX(var(--r, 60px)) rotate(120deg);
    opacity: 0;
  }
}

/* ============================ 页脚 ============================ */
.auth__foot {
  position: relative;
  z-index: 1;
  display: inline-flex;
  align-items: center;
  gap: 8px;
  font-size: 12px;
  color: rgba(255, 255, 255, 0.42);
  text-align: center;
}
.auth__dot {
  width: 6px;
  height: 6px;
  border-radius: 50%;
  background: var(--accent);
  box-shadow: 0 0 8px color-mix(in srgb, var(--accent) 70%, transparent);
}

/* ============================ reduced-motion / 移动端 ============================ */
@media (prefers-reduced-motion: reduce) {
  .ball:hover,
  .mini:hover {
    transform: none;
  }
  .balls-view,
  .form-view {
    transition: none;
  }
  .burst {
    display: none;
  }
  .auth__blob {
    animation: none;
  }
}

@media (max-width: 420px) {
  .balls {
    gap: 16px;
  }
  .ball {
    width: 92px;
    height: 92px;
  }
  .ball__label {
    font-size: 13px;
  }
  .card {
    padding: 24px 20px;
  }
  .mini {
    width: 76px;
    height: 76px;
  }
}
</style>