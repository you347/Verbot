/**
 * 本文件用途：认证 + 用户资料 + 设置 + API Key 的 HTTP 接口封装。
 * 依据契约：
 *   - scaffold_spec.md 第 5 节  —— Auth 9 个接口与验证码规则
 *   - contracts/openapi/java-api.yaml（第二节 auth / 第三节 user / 第四节 apikey）
 * 主要责任：把前端表单模型映射为后端 snake_case 请求体，并声明各接口的响应 data 类型。
 * 注意：Path / 字段一律 snake_case（scaffold_spec 第 3 节命名规范）。
 */
import { http } from './request'

/* -------------------------------------------------------------------------- */
/* 类型定义（字段与 java-api.yaml schema 逐字对齐）                            */
/* -------------------------------------------------------------------------- */

/** 验证码用途：register / login / reset_password / bind_email / bind_phone / unbind_phone / unbind_email */
export type VerificationScene =
  | 'register'
  | 'login'
  | 'reset_password'
  | 'bind_email'
  | 'bind_phone'
  | 'unbind_phone'
  | 'unbind_email'

export type TargetType = 'phone' | 'email'

/** POST /api/v1/auth/send-code 请求体 */
export interface SendCodeRequest {
  /** 接收验证码的手机号或邮箱 */
  target: string
  /** 用途 */
  type: VerificationScene
  /** 手机号地区码，默认 +86 */
  area_code?: string
}

/** POST /api/v1/auth/register 请求体（手机号或邮箱二选一验证，均不强制绑定） */
export interface RegisterRequest {
  username: string
  password: string
  /** 手机号（可选；填写时需同时提供 phone_code） */
  phone?: string
  phone_code?: string
  /** 邮箱（可选；未填手机号时需同时提供 email_code） */
  email?: string
  email_code?: string
  /** 生日 YYYY-MM-DD（可选；填写时必须早于今天且年龄大于 8 岁） */
  birthday?: string
}

/** 注册成功响应 data */
export interface RegisterData {
  user_id: number
  username: string
  /** 未绑定手机号时为 null */
  phone: string | null
  token: string
  /** Token 有效期（秒） */
  expires_in: number
}

/** 登录方式一：账号 + 密码 */
export interface LoginRequestPassword {
  method: 'password'
  username: string
  password: string
}

/** 登录方式二：手机号 + 验证码 */
export interface LoginRequestPhone {
  method: 'phone'
  phone: string
  phone_code: string
}

/** 登录方式三：邮箱 + 验证码 */
export interface LoginRequestEmail {
  method: 'email'
  email: string
  email_code: string
}

/** 登录请求体（三选一，由 method 区分） */
export type LoginRequest = LoginRequestPassword | LoginRequestPhone | LoginRequestEmail

/** 登录成功响应 data（三种方式统一） */
export interface LoginData {
  user_id: number
  username: string
  phone?: string
  email?: string | null
  has_email?: boolean
  token: string
  expires_in: number
}

/** 刷新 Token 响应 data */
export interface TokenData {
  token: string
  expires_in: number
}

/** PUT /api/v1/auth/password 请求体 */
export interface ChangePasswordRequest {
  old_password: string
  new_password: string
}

/** POST /api/v1/auth/reset-password 请求体（手机号或邮箱二选一 + 对应验证码） */
export interface ResetPasswordRequest {
  phone?: string
  phone_code?: string
  email?: string
  email_code?: string
  new_password: string
}

/** POST /api/v1/auth/bind-email 请求体 */
export interface BindEmailRequest {
  email: string
  email_code: string
}

/** POST /api/v1/auth/bind-phone 请求体 */
export interface BindPhoneRequest {
  phone: string
  phone_code: string
  area_code?: string
}

/** POST /api/v1/auth/unbind-phone 请求体 */
export interface UnbindPhoneRequest {
  phone_code: string
}

/** POST /api/v1/auth/unbind-email 请求体 */
export interface UnbindEmailRequest {
  email_code: string
}

/** 登录会话条目（GET /api/v1/auth/sessions 的 data.sessions 元素） */
export interface LoginSession {
  session_id: string
  current: boolean
  created_at: string
  last_active_at: string
  expires_at: string
  ip: string
  user_agent: string
}

/** GET /api/v1/auth/sessions 响应 data */
export interface SessionListData {
  sessions: LoginSession[]
}

/** GET /api/v1/auth/check-phone 响应 data */
export interface CheckPhoneData {
  registered: boolean
}

/** GET /api/v1/users/profile 响应 data */
export interface UserProfile {
  user_id: number
  username: string
  phone: string
  email: string | null
  has_email: boolean
  avatar_url: string | null
  /** 生日 YYYY-MM-DD；未填写时后端不返回 */
  birthday?: string | null
}

/** PUT /api/v1/users/profile 请求体（均可选；绑定邮箱走 bind-email 流程） */
export interface UserProfileUpdateRequest {
  username?: string
  email?: string
  avatar_url?: string
}

/** 播报场景开关 */
export interface TtsScenes {
  /** 出错时是否播报 */
  error?: boolean
  /** 等待用户输入时是否播报 */
  waiting_input?: boolean
  /** 任务完成时是否播报 */
  done?: boolean
  /** 状态变化时是否播报 */
  status_change?: boolean
}

/** GET /api/v1/users/settings 响应 data */
export interface UserSettings {
  tts_enabled: boolean
  /** 0-100 */
  tts_volume: number
  tts_scenes: TtsScenes
  /** dark / light */
  theme: string
  /** zh-CN */
  language: string
  workspace_paths: string[]
  /** 新建任务的默认 token 预算（null = 不限制） */
  default_token_budget: number | null
}

/** PUT /api/v1/users/settings 请求体（全部可选，部分更新） */
export interface UserSettingsUpdateRequest {
  tts_enabled?: boolean
  tts_volume?: number
  tts_scenes?: TtsScenes
  theme?: string
  workspace_paths?: string[]
  /** 0 表示清除限制；null/省略表示不修改 */
  default_token_budget?: number | null
}

/** API Key 列表项（后端仅返回掩码，不返回明文） */
export interface ApiKey {
  id: number
  provider: string
  alias: string
  key_mask: string
  model_name: string
  base_url: string | null
  is_active: boolean
  created_at: string
}

/** POST /api/v1/api_keys 请求体 */
export interface ApiKeyCreateRequest {
  provider: string
  alias: string
  /** 明文本地提交，Java 端 AES-256 加密后存储；日志不得打印 */
  api_key: string
  model_name: string
  base_url?: string
}

/** PUT /api/v1/api_keys/{id} 请求体（不支持更新 api_key） */
export interface ApiKeyUpdateRequest {
  alias?: string
  model_name?: string
  base_url?: string
  is_active?: boolean
}

/* -------------------------------------------------------------------------- */
/* Auth 接口（9 个）                                                          */
/* -------------------------------------------------------------------------- */

/** 发送验证码响应（个人单机部署可返回本地验证码） */
export interface SendCodeData {
  local_code?: string | null
}

/** 发送验证码（scaffold_spec 第 5 节 / java-api.yaml 2.1） */
export function sendCode(payload: SendCodeRequest): Promise<SendCodeData | null> {
  return http.post<SendCodeData | null>('/api/v1/auth/send-code', payload)
}

/** 注册 */
export function register(payload: RegisterRequest): Promise<RegisterData> {
  return http.post<RegisterData>('/api/v1/auth/register', payload)
}

/** 登录（method 三选一） */
export function login(payload: LoginRequest): Promise<LoginData> {
  return http.post<LoginData>('/api/v1/auth/login', payload)
}

/** 刷新 Token（请求头携带当前有效 Token） */
export function refreshToken(): Promise<TokenData> {
  return http.post<TokenData>('/api/v1/auth/refresh')
}

/** 退出当前设备登录（服务端吊销 Token 与刷新凭证） */
export function logout(): Promise<null> {
  return http.post<null>('/api/v1/auth/logout', undefined, { silent: true })
}

/** 修改密码（旧密码 + 新密码） */
export function changePassword(payload: ChangePasswordRequest): Promise<null> {
  return http.put<null>('/api/v1/auth/password', payload)
}

/** 通过手机号或邮箱验证码重置密码 */
export function resetPassword(payload: ResetPasswordRequest): Promise<null> {
  return http.post<null>('/api/v1/auth/reset-password', payload)
}

/** 绑定邮箱（email + email_code） */
export function bindEmail(payload: BindEmailRequest): Promise<null> {
  return http.post<null>('/api/v1/auth/bind-email', payload)
}

/** 绑定手机号（phone + phone_code，type=bind_phone） */
export function bindPhone(payload: BindPhoneRequest): Promise<null> {
  return http.post<null>('/api/v1/auth/bind-phone', payload)
}

/** 解绑手机号（当前手机验证码，type=unbind_phone；账号需已绑定邮箱） */
export function unbindPhone(payload: UnbindPhoneRequest): Promise<null> {
  return http.post<null>('/api/v1/auth/unbind-phone', payload)
}

/** 解绑邮箱（当前邮箱验证码，type=unbind_email；账号需已绑定手机号） */
export function unbindEmail(payload: UnbindEmailRequest): Promise<null> {
  return http.post<null>('/api/v1/auth/unbind-email', payload)
}

/** 列出当前用户有效登录会话 */
export function listSessions(): Promise<SessionListData> {
  return http.get<SessionListData>('/api/v1/auth/sessions')
}

/** 踢出指定登录会话 */
export function revokeSession(sessionId: string): Promise<null> {
  return http.delete<null>(`/api/v1/auth/sessions/${encodeURIComponent(sessionId)}`)
}

/** 下线当前用户全部会话 */
export function revokeAllSessions(): Promise<null> {
  return http.delete<null>('/api/v1/auth/sessions')
}

/** 检查手机号是否已注册（silent：探测类请求，不弹全局错误提示） */
export function checkPhone(phone: string): Promise<CheckPhoneData> {
  return http.get<CheckPhoneData>('/api/v1/auth/check-phone', { phone }, { silent: true })
}

/** 注销账号（软注销，保留 30 天） */
export function deleteAccount(): Promise<null> {
  return http.delete<null>('/api/v1/auth/account')
}

/* -------------------------------------------------------------------------- */
/* 设备授权（网页端登录 → 授权同步到本地，device flow）                        */
/* -------------------------------------------------------------------------- */

/** POST /api/v1/auth/device/code 响应 data */
export interface DeviceCodeData {
  device_code: string
  user_code: string
  verification_uri: string
  verification_uri_complete: string
  expires_in: number
  interval: number
}

/** 设备授权状态 */
export type DeviceStatus = 'pending' | 'approved' | 'denied' | 'expired'

/** POST /api/v1/auth/device/token 响应 data */
export interface DeviceTokenData {
  status: DeviceStatus
  token?: string
  user_id?: number
  username?: string
  expires_in?: number
}

/** GET /api/v1/auth/device/info 响应 data（网页端确认页展示） */
export interface DeviceInfoData {
  user_code: string
  status: DeviceStatus
  /** 客户端名称（展示在确认页，可选） */
  client_name?: string | null
  /** 剩余有效期（秒） */
  expires_in?: number
}

/** 申请设备授权码（本地客户端发起，免登录） */
export function requestDeviceCode(client_name?: string): Promise<DeviceCodeData> {
  return http.post<DeviceCodeData>('/api/v1/auth/device/code', client_name ? { client_name } : {})
}

/** 轮询领取授权 Token（silent：pending/expired 为正常状态流转，不弹错误） */
export function pollDeviceToken(device_code: string): Promise<DeviceTokenData> {
  return http.post<DeviceTokenData>('/api/v1/auth/device/token', { device_code }, { silent: true })
}

/** 查询授权码状态（网页端确认页；免登录，silent 由页面自行展示可读原因） */
export function getDeviceInfo(user_code: string): Promise<DeviceInfoData> {
  return http.get<DeviceInfoData>(
    '/api/v1/auth/device/info',
    { user_code },
    { silent: true }
  )
}

/** 网页端确认设备授权（需登录；成功后设备页轮询即可拿到 Token） */
export function approveDevice(user_code: string): Promise<null> {
  return http.post<null>('/api/v1/auth/device/approve', { user_code })
}

/* -------------------------------------------------------------------------- */
/* 用户资料 / 设置                                                            */
/* -------------------------------------------------------------------------- */

/** 获取当前用户信息 */
export function getProfile(): Promise<UserProfile> {
  return http.get<UserProfile>('/api/v1/users/profile')
}

/** 更新用户信息 */
export function updateProfile(payload: UserProfileUpdateRequest): Promise<null> {
  return http.put<null>('/api/v1/users/profile', payload)
}

/** 获取当前用户设置 */
export function getSettings(): Promise<UserSettings> {
  return http.get<UserSettings>('/api/v1/users/settings')
}

/** 更新用户设置（部分更新） */
export function updateSettings(payload: UserSettingsUpdateRequest): Promise<null> {
  return http.put<null>('/api/v1/users/settings', payload)
}

/* -------------------------------------------------------------------------- */
/* API Key 管理                                                               */
/* -------------------------------------------------------------------------- */

/** 获取当前用户所有 API Key（仅掩码） */
export function listApiKeys(): Promise<ApiKey[]> {
  return http.get<ApiKey[]>('/api/v1/api_keys')
}

/** 添加 API Key */
export function createApiKey(payload: ApiKeyCreateRequest): Promise<null> {
  return http.post<null>('/api/v1/api_keys', payload)
}

/** 更新 API Key（不支持更新 api_key 明文） */
export function updateApiKey(id: number, payload: ApiKeyUpdateRequest): Promise<null> {
  return http.put<null>(`/api/v1/api_keys/${id}`, payload)
}

/** 删除 API Key */
export function deleteApiKey(id: number): Promise<null> {
  return http.delete<null>(`/api/v1/api_keys/${id}`)
}