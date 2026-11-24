// @vitest-environment happy-dom
/**
 * 本文件用途：V2-B3 Outputs 统一入口与二进制预览（前端）门禁。
 * 依据卡片：doc/电子规划/ag/cards/V2-B3-OUTPUTS-UNIFIED.md（V-1 ~ V-6）。
 * 覆盖：
 *   1. 共用 helper（resource.ts）：blob 空内容可读错误、save_blob 的 `<a download>` + click + 移除 + revoke、
 *      错误文案不回显绝对路径；
 *   2. Dashboard 源码门禁：无「下载通道待后端确认」、不消费 file_path、调用同一 helper；
 *   3. OutputPreview 源码门禁：image/pdf 只用 binary_url（blob object URL），file_path 零消费，
 *      切换/关闭/卸载 revoke，失败原因 + 下载回退；文本/Office 分支零回归；
 *   4. Outputs 源码门禁：迁移到同一 helper，无第二套 blob 下载实现。
 * 说明：OutputPreview 渲染本身由 type-check + 主控真 DOM 验收；本文件是静态门禁 + helper 纯行为单测。
 */
import { readFileSync } from 'node:fs'
import { URL as NodeURL, fileURLToPath } from 'node:url'
import { afterEach, describe, expect, it, vi } from 'vitest'
import {
  download_blob,
  download_error_message,
  save_blob,
  type OutputItem
} from '@/api/resource'
import { ApiError, http } from '@/api/request'

/** happy-dom 会替换全局 URL；源码门禁固定用 node:url 解析文件路径 */
function read_source(relative: string): string {
  return readFileSync(fileURLToPath(new NodeURL(relative, import.meta.url)), 'utf8')
}

const DASH = read_source('../src/views/Dashboard.vue')
const OUTPUTS = read_source('../src/views/Outputs.vue')
const PREVIEW = read_source('../src/components/OutputPreview.vue')
const RESOURCE = read_source('../src/api/resource.ts')

const OUTPUT: OutputItem = {
  id: 42,
  agent_id: 1,
  task_id: 9,
  file_name: '报告.pdf',
  file_type: 'pdf',
  file_path: '/home/app/data/outputs/report.pdf',
  is_deleted: false,
  created_at: '2026-11-26T00:00:00'
}

afterEach(() => {
  vi.restoreAllMocks()
})

describe('resource.ts · 共用下载 helper（V2-B3）', () => {
  it('导出 download_blob / save_blob / download_error_message（Dashboard 与 Outputs 共用）', () => {
    expect(RESOURCE).toContain('export async function download_blob(output: OutputItem): Promise<Blob>')
    expect(RESOURCE).toContain('export function save_blob(blob: Blob, file_name: string): void')
    expect(RESOURCE).toContain('export function download_error_message(error: unknown): string')
    expect(RESOURCE).toContain('URL.createObjectURL')
    expect(RESOURCE).toContain('URL.revokeObjectURL')
    expect(RESOURCE).toContain('文件内容为空，已取消下载')
  })

  it('download_blob 走既有 GET /outputs/{id}/download（blob、silent）并返回原样 Blob', async () => {
    const blob = new Blob(['abc'])
    const spy = vi.spyOn(http, 'get').mockResolvedValue(blob)
    await expect(download_blob(OUTPUT)).resolves.toBe(blob)
    expect(spy).toHaveBeenCalledWith('/api/v1/outputs/42/download', undefined, {
      silent: true,
      responseType: 'blob'
    })
  })

  it('空 Blob → 可读错误（不生成 0 字节假文件）', async () => {
    vi.spyOn(http, 'get').mockResolvedValue(new Blob([]))
    await expect(download_blob(OUTPUT)).rejects.toThrow('文件内容为空，已取消下载')
  })

  it('接口失败 → 透传可读 message（silent 由调用方提示）', async () => {
    vi.spyOn(http, 'get').mockRejectedValue(new ApiError(40401, '产出文件不存在'))
    await expect(download_blob(OUTPUT)).rejects.toThrow('产出文件不存在')
  })
})

describe('resource.ts · save_blob 落盘与 object URL 生命周期', () => {
  const original_create = URL.createObjectURL
  const original_revoke = URL.revokeObjectURL
  let create_url: ReturnType<typeof vi.fn>
  let revoke_url: ReturnType<typeof vi.fn>

  afterEach(() => {
    URL.createObjectURL = original_create
    URL.revokeObjectURL = original_revoke
    document.body.innerHTML = ''
  })

  function stub_object_url(): void {
    create_url = vi.fn(() => 'blob:mock-url')
    revoke_url = vi.fn()
    URL.createObjectURL = create_url as unknown as typeof URL.createObjectURL
    URL.revokeObjectURL = revoke_url as unknown as typeof URL.revokeObjectURL
  }

  it('创建 <a download> → click → 移除 → revoke（文件名取入参）', () => {
    stub_object_url()
    let clicked: { href: string; download: string } | null = null
    const click_spy = vi.spyOn(HTMLAnchorElement.prototype, 'click').mockImplementation(() => {
      const link = document.querySelector('a')
      clicked = link
        ? {
            href: link.getAttribute('href') ?? '',
            download: link.getAttribute('download') ?? ''
          }
        : null
    })

    save_blob(new Blob(['abc']), OUTPUT.file_name)

    expect(create_url).toHaveBeenCalledTimes(1)
    expect(click_spy).toHaveBeenCalledTimes(1)
    expect(clicked).toEqual({ href: 'blob:mock-url', download: '报告.pdf' })
    expect(revoke_url).toHaveBeenCalledWith('blob:mock-url')
    // 临时 anchor 已移除，页面不残留节点
    expect(document.body.querySelector('a')).toBeNull()
  })

  it('空 Blob → 抛可读错误，不创建 URL / 不点击 / 不落假文件', () => {
    stub_object_url()
    const click_spy = vi.spyOn(HTMLAnchorElement.prototype, 'click').mockImplementation(() => {})

    expect(() => save_blob(new Blob([]), 'a.txt')).toThrow('文件内容为空，已取消下载')
    expect(create_url).not.toHaveBeenCalled()
    expect(click_spy).not.toHaveBeenCalled()
    expect(document.body.querySelector('a')).toBeNull()
  })
})

describe('resource.ts · download_error_message 不回显绝对路径', () => {
  it('普通可读 message 原样透出', () => {
    expect(download_error_message(new ApiError(40401, '产出文件不存在'))).toBe('产出文件不存在')
    expect(download_error_message(new Error('文件内容为空，已取消下载'))).toBe(
      '文件内容为空，已取消下载'
    )
  })

  it('Windows / POSIX / file:// 绝对路径 → 通用提示', () => {
    const fallback = '下载失败，请稍后重试'
    expect(download_error_message(new ApiError(50001, '读取失败：C:\\data\\a.pdf'))).toBe(fallback)
    expect(download_error_message(new ApiError(50001, '读取失败：/home/app/data/a.pdf'))).toBe(
      fallback
    )
    expect(download_error_message(new ApiError(50001, '读取失败：file:///C:/data/a.pdf'))).toBe(
      fallback
    )
  })

  it('非 Error / 空 message → 通用提示', () => {
    expect(download_error_message('oops')).toBe('下载失败，请稍后重试')
    expect(download_error_message(new Error('   '))).toBe('下载失败，请稍后重试')
  })
})

describe('Dashboard.vue · 下载真实可用（V-1）', () => {
  it('不再有 stub 文案与 file_path 插值', () => {
    expect(DASH).not.toContain('下载通道待后端确认')
    expect(DASH).not.toContain('file_path')
  })

  it('handle_download 为 async，复用共用 helper（与 Outputs 同一 API/错误语义）', () => {
    expect(DASH).toContain('async function handle_download(output: OutputItem): Promise<void>')
    expect(DASH).toContain('const blob = await download_blob(output)')
    expect(DASH).toContain('save_blob(blob, output.file_name)')
    expect(DASH).toContain('ElMessage.error(download_error_message(error))')
    // 成功提示在落盘之后（空内容/失败不会走到成功分支）
    const fn_start = DASH.indexOf('async function handle_download')
    const fn_block = DASH.slice(fn_start, DASH.indexOf('\n}', fn_start) + 2)
    expect(fn_block).toContain('ElMessage.success')
    expect(fn_block.indexOf('ElMessage.success')).toBeGreaterThan(
      fn_block.indexOf('save_blob(blob, output.file_name)')
    )
    // 不复制第二套 blob 下载实现
    expect(DASH).not.toContain('URL.createObjectURL')
    expect(DASH).not.toContain('document.createElement')
  })
})

describe('Outputs.vue · 迁移到共用 helper（行为不变）', () => {
  it('下载走 download_blob + save_blob，不再自带 object URL 实现', () => {
    expect(OUTPUTS).toContain('const blob = await download_blob(row)')
    expect(OUTPUTS).toContain('save_blob(blob, row.file_name)')
    expect(OUTPUTS).toContain('ElMessage.error(download_error_message(error))')
    expect(OUTPUTS).not.toContain('URL.createObjectURL')
    expect(OUTPUTS).not.toContain('document.createElement')
    expect(OUTPUTS).not.toContain('downloadOutput')
  })
})

describe('OutputPreview.vue · 图片/PDF blob 预览（V-2/V-3）', () => {
  it('image/pdf 只用 binary_url（来自 downloadOutput blob），file_path 零消费', () => {
    expect(PREVIEW).not.toContain('output.file_path')
    expect(PREVIEW).not.toContain(':src="output.file_path"')
    // 后端回调的通用图片类型是 image；必须与 png/jpg 等扩展名一样进入 blob 预览。
    expect(PREVIEW).toMatch(/t\s*===\s*'image'/)
    expect(PREVIEW).not.toContain('本地路径')
    expect(PREVIEW).toContain('const binary_url = ref(')
    expect(PREVIEW).toContain('const binary_loading = ref(false)')
    expect(PREVIEW).toContain('const binary_error = ref(')
    expect(PREVIEW).toContain('const blob = await download_blob(output)')
    expect(PREVIEW).toContain('URL.createObjectURL(blob)')
    const blob_srcs = PREVIEW.match(/:src="binary_url"/g) ?? []
    expect(blob_srcs.length).toBe(2) // <img> 与 <iframe> 各一处
  })

  it('revoke 覆盖打开/切换/关闭/卸载，且 revoke 后置空', () => {
    expect(PREVIEW).toContain('URL.revokeObjectURL(binary_url.value)')
    expect(PREVIEW).toContain('binary_url.value = \'\'')
    expect(PREVIEW).toContain('() => [props.visible, props.output?.id] as const')
    expect(PREVIEW).toContain('function invalidate_binary()')
    const release_fn = PREVIEW.slice(
      PREVIEW.indexOf('function release_binary()'),
      PREVIEW.indexOf('function invalidate_binary()')
    )
    expect(release_fn).toContain('URL.revokeObjectURL(binary_url.value)')
    expect(release_fn).toContain("binary_url.value = ''")
    const unmount_fn = PREVIEW.slice(
      PREVIEW.indexOf('onUnmounted('),
      PREVIEW.indexOf('</script>')
    )
    expect(unmount_fn).toContain('invalidate_binary()')
  })

  it('加载中骨架 + 失败原因 + 下载回退（不静默空白）', () => {
    expect(PREVIEW).toContain('<Skeleton v-if="binary_loading"')
    expect(PREVIEW).toContain('v-else-if="binary_error"')
    expect(PREVIEW).toContain('binary_error.value = download_error_message(error)')
    expect(PREVIEW).toContain('action-label="下载原文件"')
    expect(PREVIEW).toContain(':on-action="on_download"')
    expect(PREVIEW).toContain("emit('download', props.output)")
  })

  it('文本/Office/lineage 路由零回归，footer 下载不变', () => {
    expect(PREVIEW).toContain('getOutputContent(output_id)')
    expect(PREVIEW).toContain('getOutputPreview(output_id)')
    expect(PREVIEW).toContain('is_text(props.output.file_type)')
    expect(PREVIEW).toContain('output_preview_kind(props.output.file_type)')
    expect(PREVIEW).toContain('office_data')
    expect(PREVIEW).toContain('lineage_items')
    expect(PREVIEW).toContain("$emit('download', output)")
  })
})