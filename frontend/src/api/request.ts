/**
 * 本文件用途：Axios 实例与统一请求封装（所有 HTTP 请求的唯一出口）。
 * 依据契约：
 *   - scaffold_spec.md 第 4 节  —— 统一响应体 { code, message, data }、分页 Page、错误码表
 *   - contracts/openapi/java-api.yaml —— 所有路径挂载于 Java :8082
 * 主要责任：
 *   1. 统一响应体拆包（code !== 200 抛 ApiError 并提示 message）；
 *   2. 凭据由 HttpOnly Cookie（verbot_access）自动携带（withCredentials），
 *      JS 不读取、不存储 JWT；写请求附带自定义头 `X-Verbot-CSRF: 1` 防 CSRF；
 *   3. 401（HTTP 状态）或 40101（业务码「未登录或 Token 失效」）先凭 Cookie 静默刷新并重放一次，
 *      失败才统一跳转登录页。
 */
import axios, {
  AxiosError,
  type AxiosInstance,
  type AxiosRequestConfig,
  type AxiosResponse
} from 'axios'

/** 统一响应体（scaffold_spec 第 4 节，字段一律 snake_case） */
export interface ApiResponse<T = unknown> {
  code: number
  message: string
  data: T | null
}

/** 分页响应 data（scaffold_spec 第 4 节） */
export interface PageResult<T> {
  records: T[]
  total: number
  page: number
  size: number
}

/** 分页查询通用入参 */
export interface PageQuery {
  page?: number
  size?: number
}

/**
 * 业务错误码（以 contracts/openapi/java-api.yaml「文档 1.5」为唯一真源）
 */
export const ErrorCode = {
  SUCCESS: 200,
  PARAM_INVALID: 40001,
  CODE_INVALID: 40002,
  PHONE_EMAIL_FORMAT_INVALID: 40003,
  UNAUTHORIZED: 40101,
  FORBIDDEN: 40301,
  NOT_FOUND: 40401,
  USER_NOT_FOUND: 40402,
  ACCOUNT_EXISTS: 40901,
  PHONE_REGISTERED: 40902,
  EMAIL_BOUND: 40903,
  TOO_MANY_REQUESTS: 42901,
  SERVER_ERROR: 50001
} as const

/** 业务异常：携带后端返回的 code 与 message */
export class ApiError extends Error {
  readonly code: number
  constructor(code: number, message: string) {
    super(message)
    this.name = 'ApiError'
    this.code = code
  }
}

/** 请求选项 */
export interface RequestOptions {
  /** true 时不弹出 ElMessage 错误提示（用于校验类探测请求，如 check-phone） */
  silent?: boolean
  /**
   * 响应体解析方式，默认 `json`（按统一响应体 { code, message, data } 拆包）。
   *
   * `blob` 用于文件下载：成功时原样返回二进制，不做 { code, message, data } 拆包；
   * 失败时后端仍可能返回 JSON 错误体（被打包成 Blob），由统一错误分支解析。
   */
  responseType?: 'json' | 'blob'
}

/* -------------------------------------------------------------------------- */
/* Cookie 鉴权辅助（2026-12-21：JWT 迁入 HttpOnly Cookie，JS 不再持有 token）   */
/* -------------------------------------------------------------------------- */

/** Cookie 认证写操作必须携带的自定义头（与 Java AuthCookieService / Python voice 一致） */
export const CSRF_HEADER = 'X-Verbot-CSRF'
export const CSRF_HEADER_VALUE = '1'

/**
 * 旧版 localStorage 中保存 JWT 的键名。
 *
 * 全量 HttpOnly Cookie 迁移后不再写入；仅用于启动时清理历史遗留值，
 * 避免旧安装升级后仍有可被 XSS 读取的 token 残留。
 */
export const LEGACY_AUTH_TOKEN_KEY = 'verbot_token'

export function purge_legacy_stored_token(): void {
  try {
    if (typeof localStorage !== 'undefined') {
      localStorage.removeItem(LEGACY_AUTH_TOKEN_KEY)
    }
  } catch {
    /* 隐私模式/存储不可用时忽略 */
  }
}

purge_legacy_stored_token()

/* -------------------------------------------------------------------------- */
/* 未授权回调（由 main.ts 注入跳转逻辑，避免 request <-> router 循环依赖）     */
/* -------------------------------------------------------------------------- */

let unauthorizedHandler: (() => void) | null = null

export function setUnauthorizedHandler(handler: () => void): void {
  unauthorizedHandler = handler
}

function handleUnauthorized(): void {
  purge_legacy_stored_token()
  unauthorizedHandler?.()
}

/** 供语音客户端等独立 axios 实例在 401 时复用统一未授权处理（清旧 token + 跳登录） */
export function notifyUnauthorized(): void {
  handleUnauthorized()
}

/* -------------------------------------------------------------------------- */
/* Axios 实例                                                                 */
/* -------------------------------------------------------------------------- */

// 开发期走 Vite 同源代理（见 vite.config.ts 的 /api），浏览器无需直连 8082；
// 安装版优先用桌面壳注入的运行时地址（端口冲突时启动器会自动换端口），
// 生产仍可由 VITE_API_BASE_URL 显式指定，未配置时保持旧默认。
const RUNTIME_CONFIG = typeof window !== 'undefined' ? window.__VERBOT_CONFIG__ : null
const BASE_URL =
  RUNTIME_CONFIG?.apiBase ||
  import.meta.env.VITE_API_BASE_URL ||
  (import.meta.env.DEV ? '' : 'http://localhost:8082')

/** 当前 Java API 基址（供崩溃上报等独立 fetch 复用同一运行时配置） */
export function apiBaseUrl(): string {
  return BASE_URL
}

const service: AxiosInstance = axios.create({
  baseURL: BASE_URL,
  timeout: 15000,
  // HttpOnly Cookie 自动随请求发送（Java CORS 已允许凭据且来源白名单显式）
  withCredentials: true,
  headers: { 'Content-Type': 'application/json' }
})

// 请求拦截：统一附带防 CSRF 的自定义头（跨站页面无法无预检附带该头）
service.interceptors.request.use((config) => {
  config.headers.set(CSRF_HEADER, CSRF_HEADER_VALUE)
  return config
})

/**
 * 静默探测当前是否已有有效会话（仅靠 HttpOnly Cookie，不触发刷新/跳转/提示）。
 * 供 pet 窗口恢复登录态等场景做轻量轮询；正式请求仍走统一拦截器。
 */
export async function probeAuthSession(): Promise<boolean> {
  try {
    const response = await axios.get<ApiResponse<unknown>>(`${BASE_URL}/api/v1/users/profile`, {
      withCredentials: true,
      headers: { [CSRF_HEADER]: CSRF_HEADER_VALUE },
      timeout: 8000
    })
    return response.status === 200 && response.data?.code === ErrorCode.SUCCESS
  } catch {
    return false
  }
}

/**
 * 凭 HttpOnly Cookie 静默刷新会话（仅返回到期/有效性结果，不触发全局 401 提示）。
 * 登录响应 Cookie 过期但刷新宽限期未过时，用于页面刷新后的会话恢复。
 */
export async function refreshCookieSession(): Promise<boolean> {
  try {
    const response = await axios.post<ApiResponse<{ token: string; expires_in: number }>>(
      `${BASE_URL}/api/v1/auth/refresh`,
      null,
      {
        withCredentials: true,
        headers: { [CSRF_HEADER]: CSRF_HEADER_VALUE },
        timeout: 15000
      }
    )
    return response.status === 200 && response.data?.code === ErrorCode.SUCCESS
  } catch {
    return false
  }
}

/* -------------------------------------------------------------------------- */
/* Token 静默续期（T34）                                                       */
/* -------------------------------------------------------------------------- */

/** 请求配置的内部标记：`_retried` 表示已经用刷新后的 Token 重放过一次 */
interface RetryableConfig extends AxiosRequestConfig {
  _retried?: boolean
}

/**
 * 不触发静默续期的认证接口。
 *
 * 原因：这些接口本身就是「拿 Token 的地方」或「登录失败的正常路径」，
 * 对它们再发起 refresh 会递归（refresh 401 → 再 refresh）或把用户踢回登录页。
 */
const REFRESH_EXEMPT_PATHS = [
  '/api/v1/auth/login',
  '/api/v1/auth/refresh',
  '/api/v1/auth/send-code',
  '/api/v1/auth/register',
  '/api/v1/auth/password',
  '/api/v1/auth/reset-password',
  '/api/v1/auth/device/'
]

/** 是否值得尝试一次静默续期：未重放过、且不是认证接口（刷新时代凭 HttpOnly Cookie） */
function shouldTryRefresh(config?: AxiosRequestConfig): boolean {
  if (!config || (config as RetryableConfig)._retried) return false
  const url = config.url || ''
  if (REFRESH_EXEMPT_PATHS.some((path) => url.includes(path))) return false
  return true
}

/** 单飞刷新：并发 401 共用同一个 Promise，避免同时打多次 refresh */
let refreshPromise: Promise<void> | null = null

function refreshAccessToken(): Promise<void> {
  if (!refreshPromise) {
    refreshPromise = (async () => {
      // 走裸 axios，不经过本实例拦截器：否则刷新失败会再次触发刷新，形成递归。
      // 刷新凭据由 HttpOnly Cookie 自动携带；响应中的新 token 由服务端写入新 Cookie，
      // JS 不读取也不保存 token。
      const response = await axios.post<ApiResponse<{ token: string; expires_in: number }>>(
        `${BASE_URL}/api/v1/auth/refresh`,
        null,
        {
          withCredentials: true,
          headers: { [CSRF_HEADER]: CSRF_HEADER_VALUE },
          timeout: 15000
        }
      )
      const body = response.data
      if (body.code !== ErrorCode.SUCCESS) {
        throw new Error(body.message || 'Token 刷新失败')
      }
    })()
      .catch(() => {
        // 刷新失败只在单飞链里清一次会话 / 跳一次登录，等待中的请求直接失败即可
        handleUnauthorized()
        throw new Error('登录已过期，请重新登录')
      })
      .finally(() => {
        refreshPromise = null
      })
  }
  return refreshPromise
}

/** 用刷新后的 Token 重放原请求（最多一次） */
async function retryAfterRefresh(config: AxiosRequestConfig): Promise<AxiosResponse> {
  const retryConfig = config as RetryableConfig
  retryConfig._retried = true
  await refreshAccessToken()
  return service.request(retryConfig)
}

// 响应拦截：401 / 40101 先尝试静默续期；失败才统一跳登录
service.interceptors.response.use(
  (response) => {
    const body = response.data as ApiResponse | undefined
    if (body && body.code === ErrorCode.UNAUTHORIZED && shouldTryRefresh(response.config)) {
      return retryAfterRefresh(response.config)
    }
    return response
  },
  (error: AxiosError<ApiResponse>) => {
    const status = error.response?.status
    const code = error.response?.data?.code
    if ((status === 401 || code === ErrorCode.UNAUTHORIZED) && shouldTryRefresh(error.config)) {
      return retryAfterRefresh(error.config as AxiosRequestConfig)
    }
    if (status === 401 || code === ErrorCode.UNAUTHORIZED) {
      handleUnauthorized()
    }
    return Promise.reject(error)
  }
)

/* -------------------------------------------------------------------------- */
/* 请求方法                                                                   */
/* -------------------------------------------------------------------------- */

/**
 * 把 Blob 响应体还原成可读错误：后端下载接口出错时返回的是 JSON（responseType=blob 后被包装成 Blob），
 * 直接透传会显示成 `[object Blob]`，因此这里先读出文本再解析。
 */
async function readBlobError(payload: Blob, fallbackStatus: number, fallbackMessage: string) {
  try {
    const parsed = JSON.parse(await payload.text()) as { code?: number; message?: string }
    return {
      code: parsed.code ?? fallbackStatus,
      message: parsed.message || fallbackMessage
    }
  } catch {
    return { code: fallbackStatus, message: fallbackMessage }
  }
}

/** 统一错误信息提取：兼容 JSON 统一响应体、Blob 二进制响应体与网络异常 */
async function resolveError(
  error: unknown
): Promise<{ code: number; message: string }> {
  const axiosError = error as AxiosError<ApiResponse | Blob>
  const payload = axiosError.response?.data
  const status = axiosError.response?.status ?? -1

  if (payload instanceof Blob) {
    const fallbackMessage =
      status > 0 ? `下载失败（HTTP ${status}），请稍后重试` : axiosError.message || '网络异常，请稍后重试'
    return readBlobError(payload, status, fallbackMessage)
  }

  const body = payload as ApiResponse | undefined
  return {
    code: body?.code ?? status,
    message: body?.message || axiosError.message || '网络异常，请稍后重试'
  }
}

/**
 * 发起请求并按统一响应体拆包，成功时直接返回 data。
 *
 * `options.responseType === 'blob'` 时返回的是原始二进制（`Blob`），
 * 由调用方决定文件名与落盘方式，不做 { code, message, data } 拆包。
 * @throws ApiError 当 code !== 200（blob 请求出错时同样抛 ApiError，message 已可读）
 */
export async function request<T>(
  config: AxiosRequestConfig,
  options: RequestOptions = {}
): Promise<T> {
  const response_type = options.responseType ?? 'json'
  const request_config: AxiosRequestConfig = { ...config, responseType: response_type }
  // 登录/注册/验证码本身就是“失败要告诉用户”的入口，401 也要显示具体原因；
  // 其他接口的 401 统一由 main.ts 的未授权回调提示“登录已过期”。
  const auth_entry = /\/api\/v1\/auth\/(login|register|reset-password|send-code)/.test(
    config.url ?? ''
  )
  // FormData 上传：实例默认 Content-Type 是 application/json，
  // axios 会把 FormData 转成 JSON 导致后端收不到文件；这里显式标为 multipart，
  // 浏览器 XHR 适配器会把该头置空并自动补 boundary。
  if (typeof FormData !== 'undefined' && config.data instanceof FormData) {
    request_config.headers = {
      ...(config.headers as Record<string, string | undefined> | undefined),
      'Content-Type': 'multipart/form-data'
    } as AxiosRequestConfig['headers']
  }
  let response
  try {
    response = await service.request<ApiResponse<T>>(request_config)
  } catch (error) {
    const { code, message } = await resolveError(error)
    if (
      !options.silent &&
      (auth_entry || (code !== 401 && code !== ErrorCode.UNAUTHORIZED))
    ) {
      ElMessage.error(message)
    }
    throw new ApiError(code, message)
  }

  if (response_type === 'blob') {
    return response.data as unknown as T
  }

  const body = response.data
  if (body.code !== ErrorCode.SUCCESS) {
    if (body.code === ErrorCode.UNAUTHORIZED) {
      handleUnauthorized()
    }
    if (!options.silent && (auth_entry || body.code !== ErrorCode.UNAUTHORIZED)) {
      ElMessage.error(body.message || '请求失败')
    }
    throw new ApiError(body.code, body.message)
  }
  // data 允许为 null（如注销账号），此处按 T 返回，调用方自行判空
  return body.data as T
}

export const http = {
  get: <T>(url: string, params?: Record<string, unknown>, options?: RequestOptions) =>
    request<T>({ url, method: 'GET', params }, options),
  post: <T>(url: string, data?: unknown, options?: RequestOptions) =>
    request<T>({ url, method: 'POST', data }, options),
  put: <T>(url: string, data?: unknown, options?: RequestOptions) =>
    request<T>({ url, method: 'PUT', data }, options),
  patch: <T>(url: string, data?: unknown, options?: RequestOptions) =>
    request<T>({ url, method: 'PATCH', data }, options),
  delete: <T>(url: string, params?: Record<string, unknown>, options?: RequestOptions) =>
    request<T>({ url, method: 'DELETE', params }, options)
}

export default service