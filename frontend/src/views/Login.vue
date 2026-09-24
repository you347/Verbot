<script setup lang="ts">
/**
 * 本文件用途：登录 / 注册 / 找回密码页（三 Tab 三登录方式）。
 * 依据契约：scaffold_spec.md 第 5 节 + contracts/openapi/java-api.yaml 第二节 auth
 *   - 注册必填 username + password + phone + phone_code，email 可选
 *   - 三种登录：password / phone / email，由 method 区分
 *   - 找回密码走手机号 + 验证码
 *   - 验证码 6 位、5 分钟有效、同一 target 60 秒内不可重复发送
 * 主要责任：组装请求体、校验基础格式、驱动验证码倒计时、登录成功回跳。
 */
import { onBeforeUnmount, reactive, ref } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import { ElMessage } from 'element-plus'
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

onBeforeUnmount(() => {
  if (countdown_timer) clearInterval(countdown_timer)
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
    await redirect_after_auth()
  } catch {
    // 统一错误提示已在 request.ts 处理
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
    await redirect_after_auth()
  } catch {
    // 40901/40902/40903 等错误由 request.ts 统一提示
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
    mode.value = 'login'
    method.value = 'password'
  } catch {
    // 统一错误提示
  } finally {
    loading.value = false
  }
}
</script>

<template>
  <div class="login-page">
    <div class="login-page__panel">
      <header class="login-page__brand">
        <h1>Verbot 沃博特</h1>
        <p>多智能体桌面 AI 协作助手</p>
      </header>

      <el-radio-group v-model="mode" class="login-page__mode">
        <el-radio-button value="login">登录</el-radio-button>
        <el-radio-button value="register">注册</el-radio-button>
        <el-radio-button value="reset">找回密码</el-radio-button>
      </el-radio-group>

      <!-- 登录：三种方式三 Tab -->
      <template v-if="mode === 'login'">
        <el-tabs v-model="method" class="login-page__tabs">
          <el-tab-pane label="账号密码" name="password">
            <el-form label-position="top" @submit.prevent="handle_login">
              <el-form-item label="账号">
                <el-input v-model="login_form.username" placeholder="注册时填写的账号" />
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
                <div class="login-page__code-row">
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
                <div class="login-page__code-row">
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
          class="login-page__submit"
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
          <el-form-item label="账号">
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
            <div class="login-page__code-row">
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
          class="login-page__submit"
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
            <div class="login-page__code-row">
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
          class="login-page__submit"
          type="primary"
          :loading="loading"
          @click="handle_reset"
        >
          重置密码
        </el-button>
      </template>

      <!-- TODO(P1)：接入图形验证码/滑块与人机校验，降低短信轰炸风险 -->
      <p class="login-page__footer">登录即表示同意使用条款；密钥与密码全程不落日志。</p>
    </div>
  </div>
</template>

<style scoped>
.login-page {
  display: flex;
  align-items: center;
  justify-content: center;
  min-height: 100vh;
  background: linear-gradient(135deg, #101a33 0%, #1d3a7a 100%);
  padding: var(--verbot-space-lg);
}

.login-page__panel {
  width: 420px;
  max-width: 100%;
  background: var(--verbot-color-surface);
  border-radius: var(--verbot-radius-lg);
  box-shadow: 0 20px 50px rgba(0, 0, 0, 0.25);
  padding: var(--verbot-space-xl);
}

.login-page__brand h1 {
  margin: 0;
  font-size: 22px;
}

.login-page__brand p {
  margin: var(--verbot-space-xs) 0 var(--verbot-space-lg);
  color: var(--verbot-color-text-secondary);
  font-size: 13px;
}

.login-page__mode {
  margin-bottom: var(--verbot-space-md);
}

.login-page__tabs {
  margin-bottom: var(--verbot-space-sm);
}

.login-page__code-row {
  display: flex;
  gap: var(--verbot-space-sm);
  width: 100%;
}

.login-page__submit {
  width: 100%;
}

.login-page__footer {
  margin: var(--verbot-space-md) 0 0;
  color: var(--verbot-color-text-secondary);
  font-size: 12px;
  text-align: center;
}
</style>