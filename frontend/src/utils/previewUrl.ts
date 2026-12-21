/**
 * 独立预览窗口 URL 白名单（安全加固 12.3）。
 *
 * 与 Rust `open_preview_window` 的命令白名单同口径：只允许 http/https；
 * 其它协议（javascript: / file: / data: 等）一律拒绝，返回空串（页面显示参数缺失）。
 */
export function sanitize_preview_url(raw: unknown): string {
  const text = String(raw ?? '').trim()
  if (!text) return ''
  try {
    const parsed = new URL(text)
    if (parsed.protocol !== 'http:' && parsed.protocol !== 'https:') return ''
    return parsed.toString()
  } catch {
    return ''
  }
}
