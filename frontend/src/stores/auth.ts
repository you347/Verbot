/**
 * 本文件用途：登录态与用户资料 / 设置的全局状态（唯一真源）。
 * 依据契约：
 *   - scaffold_spec.md 第 5 节      —— 认证流程（注册/三种登录/找回密码/绑定邮箱）
 *   - contracts/openapi/java-api.yaml（第二节 auth / 第三节 user）
 * 主要责任：
 *   1. 维护登录态（JWT 由服务端下发 HttpOnly Cookie，JS 不持有 token）与登录后用户信息；
 *   2. 登录成功后建立 WebSocket 连接、登出时断开（实时链路不绕 Java，见 scaffold_spec 第 1 节）；
 *   3. 对外暴露注册 / 登录 / 刷新 / 找回密码 / 绑定邮箱等动作。
 * 注意：Cookie 不可被 JS 读取；日志与界面均不得打印凭证（scaffold_spec 第 10 节）。
 */
import { computed, ref } from 'vue'
import { defineStore } from 'pinia'
import * as authApi from '@/api/auth'
import type {
  BindEmailRequest,
  ChangePasswordRequest,
  LoginData,
  LoginRequest,
  RegisterData,
  RegisterRequest,
  ResetPasswordRequest,
  SendCodeData,
  SendCodeRequest,
  UserProfile,
  UserSettings,
  UserSettingsUpdateRequest
} from '@/api/auth'
import { probeAuthSession, refreshCookieSession } from '@/api/request'
import { wsClient } from '@/ws/client'

/** 登录后用户信息在 localStorage 的缓存键（仅存非敏感展示字段，不含 token） */
const PROFILE_CACHE_KEY = 'verbot_profile'

function readCachedProfile(): LoginData | null {
  try {
    const raw = localStorage.getItem(PROFILE_CACHE_KEY)
    if (!raw) return null
    const parsed = JSON.parse(raw) as Partial<LoginData> | null
    if (!parsed || typeof parsed !== 'object') return null
    // 旧版本曾把 token 一并缓存：迁移时移除并重写
    if ('token' in parsed) {
      delete parsed.token
      localStorage.setItem(PROFILE_CACHE_KEY, JSON.stringify(parsed))
    }
    return { ...parsed, token: '' } as LoginData
  } catch {
    try {
      localStorage.removeItem(PROFILE_CACHE_KEY)
    } catch {
      /* 存储不可用 */
    }
    return null
  }
}

export const useAuthStore = defineStore('auth', () => {
  /* ---------------------------------- state --------------------------------- */
  /** 是否已登录（由 HttpOnly Cookie 会话探测/登录响应确定，不保存 JWT） */
  const authenticated = ref(false)
  /** 登录返回的用户基础信息（含 user_id / username / phone / email） */
  const profile = ref<LoginData | null>(readCachedProfile())
  /** 完整用户资料（GET /api/v1/users/profile） */
  const user_profile = ref<UserProfile | null>(null)
  /** 用户设置（播报 / 主题 / 工作区） */
  const settings = ref<UserSettings | null>(null)
  /** 是否已从服务端完成一次会话恢复 */
  const session_restored = ref(false)
  /** 会话恢复单飞 Promise，路由守卫与 main.ts 共用 */
  let restore_promise: Promise<void> | null = null

  /* --------------------------------- getters -------------------------------- */
  const isAuthenticated = computed(() => authenticated.value)
  const uid = computed(() => profile.value?.user_id ?? null)
  const hasEmail = computed(() => profile.value?.has_email ?? false)

  /* --------------------------------- helpers -------------------------------- */
  function applyProfile(data: LoginData | RegisterData): void {
    // RegisterData 与 LoginData 字段高度重叠，注册后按 LoginData 形状归一；
    // token 不进入前端状态与 localStorage（由 Java 写入 HttpOnly Cookie）
    const normalized: LoginData = {
      user_id: data.user_id,
      username: data.username,
      phone: 'phone' in data ? (data.phone ?? undefined) : undefined,
      email: 'email' in data ? (data.email as string | null | undefined) : undefined,
      has_email: 'has_email' in data ? (data.has_email as boolean | undefined) : undefined,
      token: '',
      expires_in: data.expires_in
    }
    profile.value = normalized
    try {
      const { token: _ignored, ...cacheable } = normalized
      localStorage.setItem(PROFILE_CACHE_KEY, JSON.stringify(cacheable))
    } catch {
      /* 存储不可用时只保留内存态 */
    }
  }

  function clearSession(): void {
    authenticated.value = false
    profile.value = null
    user_profile.value = null
    settings.value = null
    session_restored.value = false
    restore_promise = null
    try {
      localStorage.removeItem(PROFILE_CACHE_KEY)
    } catch {
      /* 存储不可用 */
    }
    wsClient.close()
  }

  /* --------------------------------- actions -------------------------------- */

  /** 发送验证码（注册 / 登录 / 重置密码 / 绑定邮箱共用） */
  async function sendCode(payload: SendCodeRequest): Promise<SendCodeData | null> {
    return authApi.sendCode(payload)
  }

  /** 检查手机号是否已注册（登录/注册前置探测） */
  async function checkPhone(phone: string): Promise<boolean> {
    const data = await authApi.checkPhone(phone)
    return data.registered
  }

  /** 注册（成功后视为已登录，直接建立 WebSocket 连接） */
  async function register(payload: RegisterRequest): Promise<void> {
    const data = await authApi.register(payload)
    authenticated.value = true
    session_restored.value = true
    applyProfile(data)
    wsClient.connect()
  }

  /** 登录（method 三选一） */
  async function login(payload: LoginRequest): Promise<void> {
    const data = await authApi.login(payload)
    authenticated.value = true
    session_restored.value = true
    applyProfile(data)
    wsClient.connect()
  }

  /**
   * 设备授权登录：用户在网页端确认授权后，本地凭 device flow 领取的 Cookie 会话。
   * 与 login 等价，仅来源不同（不经过本地密码表单）。
   */
  async function loginByDeviceToken(data: {
    token: string
    user_id: number
    username: string
    expires_in?: number
  }): Promise<void> {
    authenticated.value = true
    session_restored.value = true
    applyProfile({
      user_id: data.user_id,
      username: data.username,
      token: '',
      expires_in: data.expires_in ?? 7200
    })
    wsClient.connect()
    try {
      await fetchProfile()
      await fetchSettings()
    } catch {
      // 资料/设置拉取失败不阻断登录，后续页面会自行重试
    }
  }

  /** 刷新 Cookie 会话（服务端轮换 HttpOnly Cookie，JS 不接触 token） */
  async function refresh(): Promise<void> {
    const data = await authApi.refreshToken()
    if (profile.value) {
      profile.value = { ...profile.value, expires_in: data.expires_in }
      try {
        const { token: _ignored, ...cacheable } = profile.value
        localStorage.setItem(PROFILE_CACHE_KEY, JSON.stringify(cacheable))
      } catch {
        /* 存储不可用 */
      }
    }
  }

  /** 修改密码（旧密码 + 新密码） */
  async function changePassword(payload: ChangePasswordRequest): Promise<void> {
    await authApi.changePassword(payload)
  }

  /** 手机验证码重置密码（未登录场景，不改变当前会话） */
  async function resetPassword(payload: ResetPasswordRequest): Promise<void> {
    await authApi.resetPassword(payload)
  }

  /** 绑定邮箱 */
  async function bindEmail(payload: BindEmailRequest): Promise<void> {
    await authApi.bindEmail(payload)
    if (profile.value) {
      profile.value = { ...profile.value, email: payload.email, has_email: true }
      localStorage.setItem(PROFILE_CACHE_KEY, JSON.stringify(profile.value))
    }
  }

  /** 更新用户资料（username / avatar_url；邮箱走 bindEmail） */
  async function updateProfile(payload: authApi.UserProfileUpdateRequest): Promise<void> {
    await authApi.updateProfile(payload)
    await fetchProfile()
  }

  /** 注销账号（软注销，保留 30 天），成功后清空本地会话 */
  async function deleteAccount(): Promise<void> {
    await authApi.deleteAccount()
    clearSession()
  }

  /** 拉取完整用户资料 */
  async function fetchProfile(): Promise<void> {
    user_profile.value = await authApi.getProfile()
  }

  /** 拉取用户设置 */
  async function fetchSettings(): Promise<void> {
    settings.value = await authApi.getSettings()
  }

  /** 更新用户设置（部分更新） */
  async function updateSettings(payload: UserSettingsUpdateParams): Promise<void> {
    await authApi.updateSettings(payload)
    settings.value = { ...(settings.value as UserSettings), ...payload } as UserSettings
  }

  /** 登出：通知服务端吊销 Token 与刷新凭证，清空会话并断开实时连接 */
  async function logout(): Promise<void> {
    try {
      await authApi.logout()
    } catch {
      // 网络异常或 Token 已失效时仍完成本地登出
    } finally {
      clearSession()
    }
  }

  /**
   * 会话恢复：应用启动时凭 HttpOnly Cookie 拉取资料校验登录态。
   * 401 会由请求拦截器统一尝试 Cookie 静默刷新并重放一次；仍失败则清理会话交给路由守卫。
   * 幂等单飞：路由守卫与 main.ts 可同时调用。
   */
  async function restoreSession(): Promise<void> {
    if (session_restored.value) return
    if (restore_promise) return restore_promise
    restore_promise = (async () => {
      try {
        // 先静默探测 Cookie 是否直接有效；失效则用刷新 Cookie 轮换一次；全程不弹“登录已过期”
        let ok = await probeAuthSession()
        if (!ok && (await refreshCookieSession())) {
          ok = await probeAuthSession()
        }
        if (!ok) {
          // 未登录/凭证过期：清理内存会话，交由路由守卫跳转登录页（不触发全局 401 提示）
          clearSession()
          return
        }
        authenticated.value = true
        try {
          await fetchProfile()
        } catch {
          // 资料拉取失败不阻断已确认的登录态（后续页面可重试）
        }
        wsClient.connect()
      } catch {
        clearSession()
      } finally {
        session_restored.value = true
        restore_promise = null
      }
    })()
    return restore_promise
  }

  /**
   * 轻量探测 Cookie 会话（pet 窗口轮询用）：命中则标记已登录并建立实时连接。
   * 不触发拦截器刷新与未授权提示，避免未登录轮询产生噪音。
   */
  async function checkSession(): Promise<boolean> {
    if (authenticated.value) return true
    if (await probeAuthSession()) {
      authenticated.value = true
      session_restored.value = true
      wsClient.connect()
      return true
    }
    return false
  }

  return {
    // state
    authenticated,
    profile,
    user_profile,
    settings,
    session_restored,
    // getters
    isAuthenticated,
    uid,
    hasEmail,
    // actions
    sendCode,
    checkPhone,
    register,
    login,
    loginByDeviceToken,
    refresh,
    changePassword,
    resetPassword,
    bindEmail,
    updateProfile,
    deleteAccount,
    fetchProfile,
    fetchSettings,
    updateSettings,
    logout,
    restoreSession,
    checkSession
  }
})

/** 局部类型别名：避免与 api 层命名冲突 */
type UserSettingsUpdateParams = UserSettingsUpdateRequest