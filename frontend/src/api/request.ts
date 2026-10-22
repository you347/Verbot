/**
 * 本文件用途：Axios 实例与统一请求封装（所有 HTTP 请求的唯一出口）。
 * 依据契约：
 *   - scaffold_spec.md 第 4 节  —— 统一响应体 { code, message, data }、分页 Page、错误码表、Bearer 鉴权
 *   - contracts/openapi/java-api.yaml —— 所有路径挂载于 Java :8080
 * 主要责任：
 *   1. 统一响应体拆包（code !== 200 抛 ApiError 并提示 message）；
 *   2. 请求拦截注入 `Authorization: Bearer {JWT}`；
 *   3. 401（HTTP 状态）或 40101（业务码「未登录或 Token 失效」）统一清理 Token 并跳转登录页。
 */
import axios, { AxiosError, type AxiosInstance, type AxiosRequestConfig } from 'axios'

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
}

/* -------------------------------------------------------------------------- */
/* Token 存取（唯一入口，供请求拦截、路由守卫、WebSocket 复用）                */
/* -------------------------------------------------------------------------- */

/** localStorage 中 JWT 的键名 */
export const AUTH_TOKEN_KEY = 'verbot_token'

export function getToken(): string | null {
  return localStorage.getItem(AUTH_TOKEN_KEY)
}

export function setToken(token: string): void {
  localStorage.setItem(AUTH_TOKEN_KEY, token)
}

export function clearToken(): void {
  localStorage.removeItem(AUTH_TOKEN_KEY)
}

/* -------------------------------------------------------------------------- */
/* 未授权回调（由 main.ts 注入跳转逻辑，避免 request <-> router 循环依赖）     */
/* -------------------------------------------------------------------------- */

let unauthorizedHandler: (() => void) | null = null

export function setUnauthorizedHandler(handler: () => void): void {
  unauthorizedHandler = handler
}

function handleUnauthorized(): void {
  clearToken()
  unauthorizedHandler?.()
}

/* -------------------------------------------------------------------------- */
/* Axios 实例                                                                 */
/* -------------------------------------------------------------------------- */

const service: AxiosInstance = axios.create({
  baseURL: import.meta.env.VITE_API_BASE_URL || 'http://localhost:8080',
  timeout: 15000,
  headers: { 'Content-Type': 'application/json' }
})

// 请求拦截：注入 Bearer Token（用户侧唯一鉴权通道，scaffold_spec 第 4 节）
service.interceptors.request.use((config) => {
  const token = getToken()
  if (token) {
    config.headers.set('Authorization', `Bearer ${token}`)
  }
  return config
})

// 响应拦截：HTTP 层异常统一处理；401 / 40101 统一跳登录
service.interceptors.response.use(
  (response) => response,
  (error: AxiosError<ApiResponse>) => {
    const status = error.response?.status
    const code = error.response?.data?.code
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
 * 发起请求并按统一响应体拆包，成功时直接返回 data。
 * @throws ApiError 当 code !== 200
 */
export async function request<T>(
  config: AxiosRequestConfig,
  options: RequestOptions = {}
): Promise<T> {
  let response
  try {
    response = await service.request<ApiResponse<T>>(config)
  } catch (error) {
    const axiosError = error as AxiosError<ApiResponse>
    const body = axiosError.response?.data
    const code = body?.code ?? axiosError.response?.status ?? -1
    const message = body?.message || axiosError.message || '网络异常，请稍后重试'
    if (!options.silent) {
      ElMessage.error(message)
    }
    throw new ApiError(code, message)
  }

  const body = response.data
  if (body.code !== ErrorCode.SUCCESS) {
    if (body.code === ErrorCode.UNAUTHORIZED) {
      handleUnauthorized()
    }
    if (!options.silent) {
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