/**
 * 前端崩溃上报（2026-12-21）。
 *
 * - 捕获 window error / unhandledrejection / Vue errorHandler；
 * - 客户端先脱敏（JWT、Bearer、password/token/secret/api_key、sk-*）与截断，再 POST 到
 *   Java `POST /api/v1/telemetry/crash`（该端点会再脱敏、按 IP 限流并落本地崩溃包/可选远端）；
 * - 限流（每分钟最多 8 条）+ 10 秒内同消息去重，上报失败静默（绝不递归或阻断业务）；
 * - 只上报路径（不含 query）、UA、app 版本与错误信息，不读取/不上报业务数据或记忆正文。
 */
import type { App } from 'vue'
import { CSRF_HEADER, CSRF_HEADER_VALUE, apiBaseUrl } from '@/api/request'

const MAX_PER_MINUTE = 8
const DEDUPE_WINDOW_MS = 10_000

const JWT_RE = /eyJ[A-Za-z0-9_-]{6,}\.[A-Za-z0-9_-]{6,}\.[A-Za-z0-9_-]{6,}/g
const BEARER_RE = /Bearer\s+[A-Za-z0-9._~+/-]+=*/gi
const SECRET_KV_RE =
  /\b(password|passwd|pwd|token|secret|api[_-]?key|authorization|x-internal-key|verification[_ -]?code|ticket)\b(\s*[:=]\s*)("[^"]*"|'[^']*'|[^\s,;&]+)/gi
const SK_KEY_RE = /\bsk-[A-Za-z0-9_-]{8,}/g
/** 公开渲染入口路径里的 capability token（预览票据 / 站点 token）不进崩溃包 */
const PATH_TOKEN_RE = /(\/api\/v1\/(?:public-workspace|public-sites)\/)[A-Za-z0-9._~%-]+/g

let installed = false
let recent_timestamps: number[] = []
let last_seen = new Map<string, number>()

export function sanitize_crash_text(value: unknown, max_length = 3000): string {
  let text: string
  try {
    text = value == null ? '' : String(value)
  } catch {
    text = '<unprintable>'
  }
  try {
    text = text
      .replace(JWT_RE, '<redacted-jwt>')
      .replace(BEARER_RE, 'Bearer <redacted>')
      .replace(SECRET_KV_RE, (_m, key: string, sep: string) => `${key}${sep}<redacted>`)
      .replace(SK_KEY_RE, '<redacted-key>')
      .replace(PATH_TOKEN_RE, '$1<redacted-token>')
  } catch {
    text = '<sanitize-failed>'
  }
  return text.length > max_length ? `${text.slice(0, max_length)}…<truncated>` : text
}

export interface FrontendCrashPayload {
  source: string
  message: string
  stack: string
  route: string
  user_agent: string
  app_version: string
  occurred_at: string
}

export function build_crash_payload(
  source: string,
  message: unknown,
  stack: unknown
): FrontendCrashPayload {
  let route: string
  try {
    route = typeof location !== 'undefined' ? location.pathname.slice(0, 180) : ''
  } catch {
    route = ''
  }
  let user_agent: string
  try {
    user_agent = typeof navigator !== 'undefined' ? navigator.userAgent.slice(0, 280) : ''
  } catch {
    user_agent = ''
  }
  return {
    source: sanitize_crash_text(source, 30),
    message: sanitize_crash_text(message, 480),
    stack: sanitize_crash_text(stack, 3800),
    route,
    user_agent,
    app_version: '',
    occurred_at: new Date().toISOString()
  }
}

function allow_report(key: string): boolean {
  const now = Date.now()
  recent_timestamps = recent_timestamps.filter((t) => now - t < 60_000)
  if (recent_timestamps.length >= MAX_PER_MINUTE) return false
  const previous = last_seen.get(key)
  if (previous !== undefined && now - previous < DEDUPE_WINDOW_MS) return false
  recent_timestamps.push(now)
  if (last_seen.size > 100) last_seen.clear()
  last_seen.set(key, now)
  return true
}

/** 上报一条前端崩溃（静默失败；测试可注入 fetch 实现） */
export async function report_frontend_crash(
  source: string,
  error: unknown,
  extra_stack = '',
  fetch_impl: typeof fetch | undefined = typeof fetch === 'function' ? fetch : undefined
): Promise<boolean> {
  try {
    const payload = build_crash_payload(
      source,
      error instanceof Error ? error.message : typeof error === 'string' ? error : 'unknown error',
      error instanceof Error ? error.stack || extra_stack : extra_stack
    )
    if (!payload.message) return false
    if (!allow_report(`${payload.source}:${payload.message}`)) return false
    if (!fetch_impl) return false
    const url = `${apiBaseUrl()}/api/v1/telemetry/crash`
    const response = await fetch_impl(url, {
      method: 'POST',
      headers: {
        'Content-Type': 'application/json',
        [CSRF_HEADER]: CSRF_HEADER_VALUE
      },
      body: JSON.stringify(payload),
      credentials: 'omit',
      keepalive: true
    })
    return Boolean(response && response.ok)
  } catch {
    return false
  }
}

/** 安装全局错误捕获（幂等）；传入 Vue app 时同时接管 errorHandler。 */
export function install_frontend_crash_reporter(app?: App): void {
  if (typeof window !== 'undefined' && !installed) {
    installed = true
    window.addEventListener('error', (event) => {
      try {
        if (!event.error && !event.message) return
        const stack = event.error instanceof Error ? event.error.stack || '' : ''
        void report_frontend_crash(
          'window_onerror',
          event.error instanceof Error ? event.error.message : event.message,
          stack
        )
      } catch {
        /* 上报失败不影响页面 */
      }
    })
    window.addEventListener('unhandledrejection', (event) => {
      try {
        const reason = event.reason
        void report_frontend_crash(
          'unhandled_rejection',
          reason instanceof Error ? reason.message : String(reason),
          reason instanceof Error ? reason.stack || '' : ''
        )
      } catch {
        /* 上报失败不影响页面 */
      }
    })
  }
  if (app) {
    const previous = app.config.errorHandler
    app.config.errorHandler = (err, instance, info) => {
      void report_frontend_crash(`vue_error:${info || 'unknown'}`, err, '')
      if (previous) {
        previous(err, instance, info)
      } else {
        // 保持与默认行为一致：控制台可见，便于本地排查
        console.error(err)
      }
    }
  }
}

/** 仅测试用：重置限流/去重状态 */
export function __reset_crash_reporter_state_for_test(): void {
  recent_timestamps = []
  last_seen = new Map()
  installed = false
}
