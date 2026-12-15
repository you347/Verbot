/**
 * 本文件用途：登录态与用户资料 / 设置的全局状态（唯一真源）。
 * 依据契约：
 *   - scaffold_spec.md 第 5 节      —— 认证流程（注册/三种登录/找回密码/绑定邮箱）
 *   - contracts/openapi/java-api.yaml（第二节 auth / 第三节 user）
 * 主要责任：
 *   1. 持有 JWT（localStorage）与登录后用户信息；
 *   2. 登录成功后建立 WebSocket 连接、登出时断开（实时链路不绕 Java，见 scaffold_spec 第 1 节）；
 *   3. 对外暴露注册 / 登录 / 刷新 / 找回密码 / 绑定邮箱等动作。
 * 注意：Token 仅存于 localStorage，日志与界面均不得打印明文（scaffold_spec 第 10 节）。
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
import { clearToken, getToken, setToken } from '@/api/request'
import { wsClient } from '@/ws/client'

/** 登录后用户信息在 localStorage 的缓存键（仅存非敏感字段，Token 单独存放） */
const PROFILE_CACHE_KEY = 'verbot_profile'

function readCachedProfile(): LoginData | null {
  const raw = localStorage.getItem(PROFILE_CACHE_KEY)
  if (!raw) return null
  try {
    return JSON.parse(raw) as LoginData
  } catch {
    localStorage.removeItem(PROFILE_CACHE_KEY)
    return null
  }
}

export const useAuthStore = defineStore('auth', () => {
  /* ---------------------------------- state --------------------------------- */
  /** 当前 JWT（初始化自 localStorage） */
  const token = ref<string | null>(getToken())
  /** 登录返回的用户基础信息（含 user_id / username / phone / email） */
  const profile = ref<LoginData | null>(readCachedProfile())
  /** 完整用户资料（GET /api/v1/users/profile） */
  const user_profile = ref<UserProfile | null>(null)
  /** 用户设置（播报 / 主题 / 工作区） */
  const settings = ref<UserSettings | null>(null)
  /** 是否已从服务端完成一次会话恢复 */
  const session_restored = ref(false)

  /* --------------------------------- getters -------------------------------- */
  const isAuthenticated = computed(() => Boolean(token.value))
  const uid = computed(() => profile.value?.user_id ?? null)
  const hasEmail = computed(() => profile.value?.has_email ?? false)

  /* --------------------------------- helpers -------------------------------- */
  function applyToken(accessToken: string): void {
    token.value = accessToken
    setToken(accessToken)
  }

  function applyProfile(data: LoginData | RegisterData): void {
    // RegisterData 与 LoginData 字段高度重叠，注册后按 LoginData 形状归一
    const normalized: LoginData = {
      user_id: data.user_id,
      username: data.username,
      phone: 'phone' in data ? (data.phone ?? undefined) : undefined,
      email: 'email' in data ? (data.email as string | null | undefined) : undefined,
      has_email: 'has_email' in data ? (data.has_email as boolean | undefined) : undefined,
      token: data.token,
      expires_in: data.expires_in
    }
    profile.value = normalized
    localStorage.setItem(PROFILE_CACHE_KEY, JSON.stringify(normalized))
  }

  function clearSession(): void {
    token.value = null
    profile.value = null
    user_profile.value = null
    settings.value = null
    session_restored.value = false
    clearToken()
    localStorage.removeItem(PROFILE_CACHE_KEY)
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
    applyToken(data.token)
    applyProfile(data)
    wsClient.connect()
  }

  /** 登录（method 三选一） */
  async function login(payload: LoginRequest): Promise<void> {
    const data = await authApi.login(payload)
    applyToken(data.token)
    applyProfile(data)
    wsClient.connect()
  }

  /**
   * 设备授权登录：用户在网页端确认授权后，本地凭 device flow 领取的 Token 建立会话。
   * 与 login 等价，仅来源不同（不经过本地密码表单）。
   */
  async function loginByDeviceToken(data: {
    token: string
    user_id: number
    username: string
    expires_in?: number
  }): Promise<void> {
    applyToken(data.token)
    applyProfile({
      user_id: data.user_id,
      username: data.username,
      token: data.token,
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

  /** 刷新 JWT */
  async function refresh(): Promise<void> {
    const data = await authApi.refreshToken()
    applyToken(data.token)
    if (profile.value) {
      profile.value = { ...profile.value, expires_in: data.expires_in }
      localStorage.setItem(PROFILE_CACHE_KEY, JSON.stringify(profile.value))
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
   * 会话恢复：应用启动时若本地存在 Token，拉取资料校验其有效性。
   * TODO(P1)：结合 expires_in / 401 处理自动 refresh，并区分网络异常与 Token 失效。
   */
  async function restoreSession(): Promise<void> {
    if (!getToken()) {
      session_restored.value = true
      return
    }
    token.value = getToken()
    try {
      await fetchProfile()
      wsClient.connect()
    } catch {
      // Token 失效或网络异常：清理本地会话，交由登录守卫跳转登录页
      clearSession()
    } finally {
      session_restored.value = true
    }
  }

  return {
    // state
    token,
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
    restoreSession
  }
})

/** 局部类型别名：避免与 api 层命名冲突 */
type UserSettingsUpdateParams = UserSettingsUpdateRequest