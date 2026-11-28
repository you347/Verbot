/**
 * 本文件用途：R-09 记忆治理前端门禁（审核区 API adapter + store 行为 + 页面接线静态检查）。
 * 依据：doc/电子规划/ag/cards/R-09-MEMORY-GOVERNANCE.md；contracts/openapi/java-api.yaml
 *   memoryListGlobal（仅 approved）/ memoryListPendingGlobal / memoryApproveGlobal / memoryRejectGlobal。
 * 边界：
 *   - 所有记录都是 FIXTURE，HTTP 出口（http.get/post）被 spy 拦截，**不发真实网络请求**；
 *   - 不挂载 .vue（vitest.config.ts 未加载 plugin-vue），页面部分沿用仓库既有 readFileSync 静态门禁；
 *   - 不证明真后端审核 E2E（owner-only 404/幂等由 R-09J 测试与联调覆盖）。
 */
import { readFileSync } from 'node:fs'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { createPinia, setActivePinia } from 'pinia'
import { http, ApiError, type PageResult } from '@/api/request'
import {
  approveGlobalMemory,
  filter_approved_memories,
  is_approved_global_memory,
  listPendingGlobalMemories,
  memory_review_error_text,
  rejectGlobalMemory,
  type GlobalMemoryItem
} from '@/api/resource'
import { useMemoryStore } from '@/stores/memory'

/** FIXTURE：一条全局记忆（默认 approved，AI 抽取来源） */
function mem(id: number, overrides: Partial<GlobalMemoryItem> = {}): GlobalMemoryItem {
  return {
    id,
    category: 'preference',
    content: `FIXTURE 记忆 ${id}`,
    source: 'ai_extracted',
    review_status: 'approved',
    created_at: '2026-11-28T10:00:00',
    ...overrides
  }
}

function page(records: GlobalMemoryItem[]): PageResult<GlobalMemoryItem> {
  return { records, total: records.length, page: 1, size: 100 }
}

/** 按 URL 分派 GET：/global → approved，/global/pending → pending */
function mock_lists(approved: GlobalMemoryItem[], pending: GlobalMemoryItem[]) {
  return vi.spyOn(http, 'get').mockImplementation(((url: string) => {
    const records = url.endsWith('/pending') ? pending : approved
    return Promise.resolve(page(records))
  }) as unknown as typeof http.get)
}

function deferred<T>() {
  let resolve!: (value: T) => void
  let reject!: (reason?: unknown) => void
  const promise = new Promise<T>((res, rej) => {
    resolve = res
    reject = rej
  })
  return { promise, resolve, reject }
}

const MEMORY_VIEW = readFileSync(
  new URL('../src/views/Memory.vue', import.meta.url),
  'utf8'
)
const MEMORY_STORE = readFileSync(new URL('../src/stores/memory.ts', import.meta.url), 'utf8')

/** 去掉注释后的代码（避免文件头注释里的反例文本误伤门禁） */
function code_of(source: string): string {
  return source.replace(/\/\*[\s\S]*?\*\//g, '').replace(/\/\/[^\n]*/g, '')
}

beforeEach(() => {
  setActivePinia(createPinia())
})

afterEach(() => {
  vi.restoreAllMocks()
})

describe('R-09 API · 审核接口 adapter（FIXTURE，非真后端）', () => {
  it('pending 列表：GET /api/v1/memories/global/pending + 分页参数原样透传', async () => {
    const get = vi.spyOn(http, 'get').mockResolvedValue(page([]))
    const data = await listPendingGlobalMemories({ page: 2, size: 5 })
    expect(get).toHaveBeenCalledTimes(1)
    expect(get.mock.calls[0]).toEqual(['/api/v1/memories/global/pending', { page: 2, size: 5 }])
    expect(data.records).toEqual([])
  })

  it('approve/reject：无请求体的 POST，路径按 id 拼接，返回更新后 item', async () => {
    const post = vi
      .spyOn(http, 'post')
      .mockResolvedValueOnce(mem(7, { review_status: 'approved' }))
      .mockResolvedValueOnce(mem(7, { review_status: 'rejected' }))

    await expect(approveGlobalMemory(7)).resolves.toMatchObject({
      id: 7,
      review_status: 'approved'
    })
    expect(post.mock.calls[0]).toEqual(['/api/v1/memories/global/7/approve'])

    await expect(rejectGlobalMemory(7)).resolves.toMatchObject({
      id: 7,
      review_status: 'rejected'
    })
    expect(post.mock.calls[1]).toEqual(['/api/v1/memories/global/7/reject'])
  })

  it('GlobalMemoryItem 增 review_status：approved/legacy 可见，pending/rejected 不在普通列表', () => {
    expect(is_approved_global_memory(mem(1))).toBe(true)
    expect(is_approved_global_memory(mem(2, { review_status: undefined }))).toBe(true)
    expect(is_approved_global_memory(mem(3, { review_status: 'pending' }))).toBe(false)
    expect(is_approved_global_memory(mem(4, { review_status: 'rejected' }))).toBe(false)
    expect(is_approved_global_memory(mem(5, { review_status: 'PENDING' }))).toBe(false)

    const visible = filter_approved_memories([
      mem(1),
      mem(2, { review_status: 'pending' }),
      mem(3, { review_status: 'rejected' }),
      mem(4, { review_status: undefined })
    ])
    expect(visible.map((item) => item.id)).toEqual([1, 4])
  })

  it('失败文案可读：404/400/401/500 与未知状态各自口径，不吞原因', () => {
    expect(memory_review_error_text(new ApiError(40401, '记忆不存在'), '批准')).toContain(
      '不存在或不属于当前用户'
    )
    expect(memory_review_error_text(new ApiError(40001, '记忆当前状态不接受审核操作'), '批准')).toContain(
      '记忆当前状态不接受审核操作'
    )
    expect(memory_review_error_text(new ApiError(40101, '未登录'), '拒绝')).toContain('登录已过期')
    expect(memory_review_error_text(new ApiError(50001, 'boom'), '加载待审核记忆')).toContain(
      '服务端暂时不可用'
    )
    expect(memory_review_error_text(new ApiError(42901, '慢点'), '批准')).toBe(
      '批准失败（42901）：慢点'
    )
    expect(memory_review_error_text(new Error('network down'), '拒绝')).toBe('拒绝失败：network down')
    expect(memory_review_error_text('oops', '批准')).toBe('批准失败：未知错误')
  })
})

describe('R-09 store · 列表只 approved + 审核后移出 pending', () => {
  it('load_approved 防御过滤：后端若混入 pending/rejected 也不进普通列表', async () => {
    mock_lists(
      [
        mem(1),
        mem(2, { review_status: 'pending' }),
        mem(3, { review_status: 'rejected' }),
        mem(4, { review_status: undefined })
      ],
      []
    )
    const store = useMemoryStore()
    await store.load_approved()
    expect(store.approved.map((item) => item.id)).toEqual([1, 4])
    expect(store.approved_loading).toBe(false)
    expect(store.approved_error).toBe('')
  })

  it('批准成功：POST 无 body → 移出 pending → 刷新 pending 与 approved', async () => {
    const approved_records = [mem(1)]
    const pending_records = [mem(9, { review_status: 'pending' })]
    const get = mock_lists(approved_records, pending_records)
    const post = vi.spyOn(http, 'post').mockImplementation((async () => {
      // 原地修改：mock_lists 闭包持有数组引用，服务端「刷新后」返回新真值
      pending_records.length = 0
      approved_records.push(mem(9, { review_status: 'approved' }))
      return mem(9, { review_status: 'approved' })
    }) as unknown as typeof http.post)

    const store = useMemoryStore()
    await store.load()
    expect(store.pending.map((item) => item.id)).toEqual([9])

    await expect(store.review(9, 'approve')).resolves.toBe(true)
    expect(post.mock.calls[0]).toEqual(['/api/v1/memories/global/9/approve'])
    expect(store.pending).toHaveLength(0)
    expect(store.approved.map((item) => item.id)).toEqual([1, 9])
    // 审核后两份列表都重新拉取（approved 2 次：首屏 + 审核后；pending 同为 2 次）
    expect(get.mock.calls.filter(([url]) => url === '/api/v1/memories/global')).toHaveLength(2)
    expect(get.mock.calls.filter(([url]) => url === '/api/v1/memories/global/pending')).toHaveLength(2)
    expect(store.review_error).toBe('')
  })

  it('拒绝成功：调用 reject，rejected 不进入 approved，pending 移出', async () => {
    const approved_records: GlobalMemoryItem[] = []
    const pending_records = [mem(8, { review_status: 'pending' })]
    mock_lists(approved_records, pending_records)
    const post = vi.spyOn(http, 'post').mockImplementation((async () => {
      pending_records.length = 0
      return mem(8, { review_status: 'rejected' })
    }) as unknown as typeof http.post)

    const store = useMemoryStore()
    await store.load()
    await expect(store.review(8, 'reject')).resolves.toBe(true)
    expect(post.mock.calls[0]).toEqual(['/api/v1/memories/global/8/reject'])
    expect(store.pending).toHaveLength(0)
    expect(store.approved).toHaveLength(0)
  })

  it('按钮 loading：审核在途时该行 reviewing=决策，重复点击不重复发请求；落地后复位', async () => {
    mock_lists([], [mem(9, { review_status: 'pending' })])
    const gate = deferred<GlobalMemoryItem>()
    const post = vi
      .spyOn(http, 'post')
      .mockImplementation((() => gate.promise) as unknown as typeof http.post)

    const store = useMemoryStore()
    await store.load_pending()
    const first = store.review(9, 'approve')
    expect(store.is_reviewing(9)).toBe(true)
    expect(store.review_action(9)).toBe('approve')

    // 双击：第二次直接返回 false，不产生第二个 POST
    await expect(store.review(9, 'approve')).resolves.toBe(false)
    expect(post).toHaveBeenCalledTimes(1)

    gate.resolve(mem(9, { review_status: 'approved' }))
    await expect(first).resolves.toBe(true)
    expect(store.is_reviewing(9)).toBe(false)
    expect(store.review_action(9)).toBeNull()
  })

  it('失败提示：POST 拒绝后保留 pending、清 loading、review_error 含可读原因', async () => {
    mock_lists([], [mem(9, { review_status: 'pending' })])
    vi.spyOn(http, 'post').mockRejectedValue(
      new ApiError(40001, '记忆当前状态不接受审核操作')
    )

    const store = useMemoryStore()
    await store.load_pending()
    await expect(store.review(9, 'approve')).resolves.toBe(false)
    expect(store.review_error).toContain('批准失败（40001）')
    expect(store.review_error).toContain('记忆当前状态不接受审核操作')
    expect(store.pending.map((item) => item.id)).toEqual([9])
    expect(store.is_reviewing(9)).toBe(false)
    expect(store.review_action(9)).toBeNull()
  })

  it('加载失败可见：pending/approved 各自保留错误态，不退化成「暂无数据」', async () => {
    const get = mock_lists([], [])
    const store = useMemoryStore()
    await store.load()
    expect(store.pending_error).toBe('')
    expect(store.approved_error).toBe('')

    get.mockRejectedValue(new ApiError(50001, 'boom'))
    await store.load()
    expect(store.pending_error).toContain('待审核记忆加载失败（50001）')
    expect(store.approved_error).toContain('共享记忆加载失败（50001）')
    expect(store.pending_loading).toBe(false)
    expect(store.approved_loading).toBe(false)
  })
})

describe('R-09 Memory.vue · 审核区接线静态门禁（不挂载组件）', () => {
  it('待审核区：pending 列表 + 批准/拒绝 + 空态/加载/错误态 + 操作后刷新', () => {
    const view = code_of(MEMORY_VIEW)
    for (const needle of [
      'useMemoryStore',
      '待审核',
      ':data="pending_memories"',
      'empty-title="没有待审核的记忆"',
      ':loading="pending_loading"',
      'v-if="pending_error"',
      'v-if="review_error"',
      'load_pending_memories',
      'handle_review(row as GlobalMemoryItem, \'approve\')',
      'handle_review(row as GlobalMemoryItem, \'reject\')',
      'memory_store.review_action(row.id) === \'approve\'',
      'memory_store.review_action(row.id) === \'reject\'',
      'memory_store.is_reviewing(row.id)'
    ]) {
      expect(view, `Memory.vue 缺少：${needle}`).toContain(needle)
    }
    // 普通列表仍由 approved 数据源驱动（store 过滤后的 paged）
    expect(view).toContain(':data="paged"')
    expect(view).not.toContain('listGlobalMemories')
  })

  it('store：只 approved 过滤 + 审核成功后 load() 两份列表 + 失败原因可读', () => {
    const store = code_of(MEMORY_STORE)
    expect(store).toContain('filter_approved_memories')
    expect(store).toContain('pending.value.filter((item) => item.id !== memory_id)')
    expect(store).toContain('await load()')
    expect(store).toContain('memory_review_error_text')
    expect(store).toContain('reviewing.value[memory_id] = decision')
  })
})