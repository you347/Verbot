// @vitest-environment node
/**
 * 安全加固 12.3：PreviewWindow iframe sandbox + URL 协议白名单。
 * 静态门禁确保模板不再裸渲染 iframe；纯函数测试覆盖 http/https 放行与危险协议拒绝。
 */
import { readFileSync } from 'node:fs'
import { fileURLToPath } from 'node:url'
import { describe, expect, it } from 'vitest'
import { sanitize_preview_url } from '@/utils/previewUrl'

describe('PreviewWindow 安全加固', () => {
  it('仅放行 http/https，拒绝 javascript/file/data', () => {
    expect(sanitize_preview_url('https://example.com/a?b=1')).toBe('https://example.com/a?b=1')
    expect(sanitize_preview_url('http://localhost:8082/x')).toBe('http://localhost:8082/x')
    expect(sanitize_preview_url('javascript:alert(1)')).toBe('')
    expect(sanitize_preview_url('file:///C:/Windows/win.ini')).toBe('')
    expect(sanitize_preview_url('data:text/html,<script>alert(1)</script>')).toBe('')
    expect(sanitize_preview_url('not a url')).toBe('')
    expect(sanitize_preview_url(null)).toBe('')
  })

  it('iframe 带 sandbox（不含 allow-same-origin）且只使用清洗后的 URL', () => {
    const path = fileURLToPath(new URL('../src/views/PreviewWindow.vue', import.meta.url))
    const source = readFileSync(path, 'utf8')
    expect(source).toContain('sandbox="allow-scripts allow-forms allow-popups"')
    expect(source).not.toContain('allow-same-origin')
    expect(source).toContain(':src="url"')
    expect(source).toContain('sanitize_preview_url(route.query.url)')
  })
})
