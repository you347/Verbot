<script setup lang="ts">
/**
 * 本文件用途：登录 / 注册 / 找回密码页（三 Tab 三登录方式）。
 * 依据契约：scaffold_spec.md 第 5 节 + contracts/openapi/java-api.yaml 第二节 auth
 *   - 注册必填 username + password + phone + phone_code，email 可选
 *   - 三种登录：password / phone / email，由 method 区分
 *   - 找回密码走手机号 + 验证码
 *   - 验证码 6 位、5 分钟有效、同一 target 60 秒内不可重复发送
 * 主要责任：组装请求体、校验基础格式、驱动验证码倒计时、登录成功回跳。
 * 视觉：流光玻璃卡片 + 粒子星座背景 + 极光氛围，全部复用 theme.css 设计令牌。
 */
import { onBeforeUnmount, reactive, ref } from 'vue'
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

const mode = ref<PageMode>('login')
const method = ref<LoginMethod>('password')
const loading = ref(false)

/** 分段 Tab 元数据 */
const modes: { value: PageMode; label: string }[] = [
  { value: 'login', label: '登录' },
  { value: 'register', label: '注册' },
  { value: 'reset', label: '找回密码' }
]

/** 克制的成功 / 失败反馈 */
type FeedbackState = '' | 'ok' | 'err'
const card_state = ref<FeedbackState>('')
let feedback_timer: ReturnType<typeof setTimeout> | null = null

/** 验证码倒计时秒数（同一 target 60 秒内不可重发） */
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
      <section class="auth__card glass-panel" :class="{ 'is-ok': card_state === 'ok', 'is-err': card_state === 'err' }">
        <header class="auth__brand">
          <span class="auth__logo" aria-hidden="true">V</span>
          <div class="auth__brand-text">
            <h1 class="auth__title text-aurora">Verbot 沃博特</h1>
            <p class="auth__subtitle">多智能体桌面 AI 协作助手</p>
          </div>
        </header>

        <nav class="auth__seg" role="tablist" aria-label="账户操作">
          <span class="auth__seg-thumb" :data-mode="mode" aria-hidden="true" />
          <button
            v-for="item in modes"
            :key="item.value"
            type="button"
            role="tab"
            class="auth__seg-btn"
            :class="{ 'is-active': mode === item.value }"
            :aria-selected="mode === item.value"
            @click="mode = item.value"
          >
            {{ item.label }}
          </button>
        </nav>

        <!-- 登录：三种方式三 Tab -->
        <template v-if="mode === 'login'">
          <el-tabs v-model="method" class="auth__tabs">
            <el-tab-pane label="账号密码" name="password">
              <el-form label-position="top" @submit.prevent="handle_login">
                <el-form-item label="用户名">
                  <el-input v-model="login_form.username" placeholder="注册时填写的用户名" />
                </el-form-item>
                <el-form-item label="密码">
                  <el-input
                    v-model="login_form.password"
                    type="password"
                    show-password
                    placeholder="6-32 位密码"
                  />
                </el-form-item>
              </el-form>
            </el-tab-pane>

            <el-tab-pane label="手机验证码" name="phone">
              <el-form label-position="top" @submit.prevent="handle_login">
                <el-form-item label="手机号">
                  <el-input v-model="login_form.phone" placeholder="中国大陆 11 位手机号" />
                </el-form-item>
                <el-form-item label="验证码">
                  <div class="auth__code-row">
                    <el-input v-model="login_form.phone_code" maxlength="6" placeholder="6 位数字" />
                    <el-button
                      :disabled="countdown > 0"
                      @click="handle_send_code(login_form.phone, 'login')"
                    >
                      {{ countdown > 0 ? `${countdown}s` : '获取验证码' }}
                    </el-button>
                  </div>
                </el-form-item>
              </el-form>
            </el-tab-pane>

            <el-tab-pane label="邮箱验证码" name="email">
              <el-form label-position="top" @submit.prevent="handle_login">
                <el-form-item label="邮箱">
                  <el-input v-model="login_form.email" placeholder="已绑定的邮箱" />
                </el-form-item>
                <el-form-item label="验证码">
                  <div class="auth__code-row">
                    <el-input v-model="login_form.email_code" maxlength="6" placeholder="6 位数字" />
                    <el-button
                      :disabled="countdown > 0"
                      @click="handle_send_code(login_form.email, 'login')"
                    >
                      {{ countdown > 0 ? `${countdown}s` : '获取验证码' }}
                    </el-button>
                  </div>
                </el-form-item>
              </el-form>
            </el-tab-pane>
          </el-tabs>

          <el-button
            class="auth__submit"
            type="primary"
            :loading="loading"
            @click="handle_login"
          >
            登录
          </el-button>
        </template>

        <!-- 注册 -->
        <template v-else-if="mode === 'register'">
          <el-form label-position="top" @submit.prevent="handle_register">
            <el-form-item label="用户名">
              <el-input v-model="register_form.username" placeholder="3-50 字符，系统内唯一" />
            </el-form-item>
            <el-form-item label="密码">
              <el-input
                v-model="register_form.password"
                type="password"
                show-password
                placeholder="6-32 位密码"
              />
            </el-form-item>
            <el-form-item label="手机号">
              <el-input v-model="register_form.phone" placeholder="中国大陆 11 位手机号（必填）" />
            </el-form-item>
            <el-form-item label="短信验证码">
              <div class="auth__code-row">
                <el-input v-model="register_form.phone_code" maxlength="6" placeholder="6 位数字" />
                <el-button
                  :disabled="countdown > 0"
                  @click="handle_send_code(register_form.phone, 'register')"
                >
                  {{ countdown > 0 ? `${countdown}s` : '获取验证码' }}
                </el-button>
              </div>
            </el-form-item>
            <el-form-item label="邮箱（可选，推荐绑定）">
              <el-input v-model="register_form.email" placeholder="可跳过，后续在个人中心绑定" />
            </el-form-item>
          </el-form>
          <el-button
            class="auth__submit"
            type="primary"
            :loading="loading"
            @click="handle_register"
          >
            注册并登录
          </el-button>
        </template>

        <!-- 找回密码 -->
        <template v-else>
          <el-form label-position="top" @submit.prevent="handle_reset">
            <el-form-item label="已注册手机号">
              <el-input v-model="reset_form.phone" placeholder="中国大陆 11 位手机号" />
            </el-form-item>
            <el-form-item label="短信验证码">
              <div class="auth__code-row">
                <el-input v-model="reset_form.phone_code" maxlength="6" placeholder="6 位数字" />
                <el-button
                  :disabled="countdown > 0"
                  @click="handle_send_code(reset_form.phone, 'reset_password')"
                >
                  {{ countdown > 0 ? `${countdown}s` : '获取验证码' }}
                </el-button>
              </div>
            </el-form-item>
            <el-form-item label="新密码">
              <el-input
                v-model="reset_form.new_password"
                type="password"
                show-password
                placeholder="6-32 位新密码"
              />
            </el-form-item>
          </el-form>
          <el-button
            class="auth__submit"
            type="primary"
            :loading="loading"
            @click="handle_reset"
          >
            重置密码
          </el-button>
        </template>

        <!-- TODO(P1)：接入图形验证码/滑块与人机校验，降低短信轰炸风险 -->
        <p class="auth__note">
          多用户数据隔离 · 每个账户独立管理自己的 Agent 集群与全局记忆
        </p>
      </section>

      <footer class="auth__foot">
        Verbot v0.1.0 · Vue 3 · SpringBoot 3 · 仅支持 Windows / Chrome · Edge
      </footer>
    </main>
  </div>
</template>

<style scoped>
/* ============================ 页面骨架 / 背景层 ============================ */
.auth {
  position: relative;
  display: flex;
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

/* ============================ 舞台 / 玻璃卡片 ============================ */
.auth__stage {
  position: relative;
  z-index: 1;
  width: 380px;
  max-width: 100%;
  margin: auto;
  display: flex;
  flex-direction: column;
  gap: 16px;
}

.auth__card {
  display: flex;
  flex-direction: column;
  gap: 18px;
  padding: 30px 28px;
  transition: box-shadow 0.3s ease;
}
.auth__card.is-ok {
  animation: card-ok 0.72s ease;
}
.auth__card.is-err {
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
  45% {
    transform: translateX(5px);
  }
  70% {
    transform: translateX(-3px);
  }
}

/* ============================ 品牌区 ============================ */
.auth__brand {
  display: flex;
  align-items: center;
  gap: 14px;
}
.auth__logo {
  display: inline-flex;
  align-items: center;
  justify-content: center;
  width: 48px;
  height: 48px;
  flex-shrink: 0;
  border-radius: 14px;
  font-family: var(--font-latin);
  font-size: 24px;
  font-weight: 700;
  color: var(--verbot-color-text-inverse);
  background: linear-gradient(140deg, var(--accent), var(--accent-hover));
  animation: logo-breathe 4.5s ease-in-out infinite;
}
@keyframes logo-breathe {
  0%,
  100% {
    box-shadow: 0 0 0 1px color-mix(in srgb, var(--accent) 30%, transparent),
      0 6px 18px color-mix(in srgb, var(--accent) 22%, transparent);
  }
  50% {
    box-shadow: 0 0 0 1px color-mix(in srgb, var(--accent) 55%, transparent),
      0 10px 30px color-mix(in srgb, var(--accent) 55%, transparent);
  }
}
.auth__brand-text {
  min-width: 0;
}
.auth__title {
  margin: 0;
  font-family: var(--font-latin);
  font-size: 20px;
  font-weight: 700;
  letter-spacing: 0.01em;
}
.auth__subtitle {
  margin: 3px 0 0;
  font-size: 12.5px;
  color: var(--text-3);
}

/* ============================ 分段 Tab ============================ */
.auth__seg {
  position: relative;
  display: grid;
  grid-template-columns: repeat(3, 1fr);
  gap: 4px;
  padding: 4px;
  border-radius: 999px;
  background: var(--surface-2);
  border: 1px solid var(--border);
}
.auth__seg-thumb {
  position: absolute;
  top: 4px;
  bottom: 4px;
  left: 4px;
  width: calc((100% - 8px) / 3);
  border-radius: 999px;
  background: linear-gradient(135deg, var(--accent), var(--accent-hover));
  box-shadow: 0 4px 14px color-mix(in srgb, var(--accent) 40%, transparent);
  transition: transform 0.28s cubic-bezier(0.22, 0.61, 0.36, 1);
}
.auth__seg-thumb[data-mode='login'] {
  transform: translateX(0);
}
.auth__seg-thumb[data-mode='register'] {
  transform: translateX(calc(100% + 4px));
}
.auth__seg-thumb[data-mode='reset'] {
  transform: translateX(calc(200% + 8px));
}
.auth__seg-btn {
  position: relative;
  z-index: 1;
  padding: 7px 6px;
  border-radius: 999px;
  font-size: 13px;
  color: var(--text-2);
  transition: color 0.2s ease;
}
.auth__seg-btn.is-active {
  color: var(--verbot-color-text-inverse);
}

/* ============================ 表单（Element Plus 深度定制） ============================ */
.auth__code-row {
  display: flex;
  gap: var(--verbot-space-sm);
  width: 100%;
}
.auth__code-row :deep(.el-input) {
  flex: 1;
}
.auth__code-row :deep(.el-button) {
  flex-shrink: 0;
  white-space: nowrap;
}

.auth__card :deep(.el-tabs__header) {
  margin: 0 0 14px;
}
.auth__card :deep(.el-tabs__nav-wrap::after) {
  height: 1px;
  background-color: var(--border);
}
.auth__card :deep(.el-tabs__active-bar) {
  height: 2px;
  border-radius: 2px;
  background-color: var(--accent);
}
.auth__card :deep(.el-tabs__item) {
  height: 34px;
  line-height: 34px;
  padding: 0 12px;
  font-size: 13px;
  color: var(--text-3);
}
.auth__card :deep(.el-tabs__item:hover) {
  color: var(--text);
}
.auth__card :deep(.el-tabs__item.is-active) {
  color: var(--accent-text);
}

.auth__card :deep(.el-form-item) {
  margin-bottom: 14px;
}
.auth__card :deep(.el-form-item__label) {
  padding-bottom: 4px;
  font-size: 12.5px;
  font-weight: 500;
  line-height: 1.4;
  color: var(--text-2);
}

.auth__card :deep(.el-input__wrapper) {
  padding: 4px 12px;
  border-radius: var(--radius-md);
  background-color: var(--glass-bg-2);
  box-shadow: 0 0 0 1px var(--border) inset;
  transition: box-shadow 0.22s ease, background-color 0.22s ease;
}
.auth__card :deep(.el-input__wrapper:hover) {
  box-shadow: 0 0 0 1px var(--border-strong) inset;
}
.auth__card :deep(.el-input__wrapper.is-focus) {
  background-color: var(--surface);
  box-shadow: 0 0 0 1px var(--accent) inset,
    0 0 0 4px color-mix(in srgb, var(--accent) 16%, transparent);
}
.auth__card :deep(.el-input__inner) {
  height: 34px;
  color: var(--text);
}
.auth__card :deep(.el-input__inner::placeholder) {
  color: var(--text-4);
}
.auth__card :deep(.el-input__password),
.auth__card :deep(.el-input__suffix) {
  color: var(--text-3);
}

/* 次级按钮（获取验证码） */
.auth__card :deep(.el-button:not(.auth__submit)) {
  border-radius: var(--radius-md);
  border-color: var(--border-strong);
  background-color: var(--surface-2);
  color: var(--text-2);
}
.auth__card :deep(.el-button:not(.auth__submit):hover),
.auth__card :deep(.el-button:not(.auth__submit):focus) {
  border-color: color-mix(in srgb, var(--accent) 50%, var(--border-strong));
  background-color: var(--accent-tint);
  color: var(--accent-text);
}

/* ============================ 主按钮 + shimmer 流光 ============================ */
.auth__submit {
  position: relative;
  overflow: hidden;
  width: 100%;
  height: 44px;
  margin-top: 4px;
  border: none;
  border-radius: var(--radius-md);
  font-size: 15px;
  font-weight: 600;
  letter-spacing: 0.04em;
  color: var(--verbot-color-text-inverse);
  background: linear-gradient(135deg, var(--accent), var(--accent-hover));
  box-shadow: 0 8px 22px color-mix(in srgb, var(--accent) 38%, transparent);
  transition: transform 0.16s ease, box-shadow 0.26s ease, filter 0.26s ease;
}
.auth__submit::before {
  content: '';
  position: absolute;
  inset: 0;
  background: linear-gradient(
    100deg,
    transparent 28%,
    color-mix(in srgb, var(--glass-highlight) 70%, transparent) 50%,
    transparent 72%
  );
  transform: translateX(-130%);
  transition: transform 0.75s ease;
  pointer-events: none;
}
.auth__submit:hover {
  transform: translateY(-1px);
  filter: brightness(1.06);
  box-shadow: 0 12px 28px color-mix(in srgb, var(--accent) 48%, transparent);
}
.auth__submit:hover::before {
  transform: translateX(130%);
}
.auth__submit:active {
  transform: translateY(0) scale(0.99);
}

/* ============================ 说明行 / 页脚 ============================ */
.auth__note {
  margin: 0;
  padding-top: 14px;
  border-top: 1px solid var(--border);
  font-size: 12px;
  line-height: 1.6;
  text-align: center;
  color: var(--text-3);
}

.auth__foot {
  font-family: var(--font-mono);
  font-size: 11.5px;
  letter-spacing: 0.01em;
  text-align: center;
  color: var(--text-4);
}

/* ============================ 无障碍：减弱动态 ============================ */
@media (prefers-reduced-motion: reduce) {
  .auth__logo,
  .auth__blob,
  .auth__card.is-ok,
  .auth__card.is-err {
    animation: none;
  }
  .auth__seg-thumb,
  .auth__submit,
  .auth__submit::before {
    transition: none;
  }
  .auth__card::after,
  .auth__title {
    animation: none;
  }
}
</style>