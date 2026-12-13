/**
 * 本文件用途：SE-7F outbox 队列纯函数单测（零 IO、不挂载组件、不 import .vue）。
 * 依据契约：SE-7F 卡动作 1 / SE-2 草稿状态模型 / ADR D58（steer 走 metadata）。
 * 覆盖：空队列 / 乱序 version 丢弃 / CAS 竞态 100× / 幂等 clientMessageId×3 / 终态不可逆 /
 *       run fail 保留 queued / 全元数据撤回 merge / 非空草稿 append / 删除 5s undo /
 *       IndexedDB 端口持久恢复（steering→queued）/ 拖拽暂停 flush / 200 项压测三实测值。
 * 说明：真后端边界注入与真壳零位移由主控 G3 跑；本文件只钉前端纯逻辑与可测数据。
 */
import { describe, expect, it } from 'vitest'
import type { Attachment } from '@/api/task'
import {
  compareAndSet,
  create_memory_persistence,
  empty_composer_draft,
  empty_queue_state,
  flushPlan,
  make_queue_item,
  mergeIntoComposer,
  purgeDropped,
  reduceQueueEvent,
  reorderQueue,
  restore_from_persisted,
  serialize_queue_state,
  undoDropped,
  type QueueItem,
  type QueuePayload,
  type QueueState
} from '@/stores/messageQueue'

/* ------------------------------ fixtures ------------------------------ */

function payload(over: Partial<QueuePayload> = {}): QueuePayload {
  return {
    text: '默认消息',
    attachments: [],
    mentions: [],
    workspace: '',
    model: '',
    mode: 'plan',
    permission: 'default',
    ...over
  }
}

function queued_item(index: number, over: Partial<QueuePayload> = {}): QueueItem {
  return make_queue_item(payload({ text: `消息 ${index}`, ...over }), {
    queueId: `q-${index}`,
    clientMessageId: `cm-${index}`,
    seq: index,
    version: 1,
    status: 'queued'
  })
}

function seed_queue(count: number): QueueState {
  let state = empty_queue_state()
  for (let i = 1; i <= count; i += 1) {
    state = reduceQueueEvent(state, { type: 'ENQUEUE', item: queued_item(i) })
  }
  return state
}

function item_of(state: QueueState, queueId: string): QueueItem {
  const item = state.items.get(queueId)
  if (!item) throw new Error(`missing ${queueId}`)
  return item
}

function statuses(state: QueueState): string[] {
  return [...state.items.values()]
    .sort((a, b) => a.seq - b.seq)
    .map((i) => i.status)
}

/* ------------------------------ V-1 / V-2 ------------------------------ */

describe('V-1 运行中连发 5 → 队列 5 项，按 seq flush；run 结束不清队列', () => {
  it('enqueue 5 项：seq 1..5、status=queued、稳定 queueId', () => {
    const state = seed_queue(5)
    expect(state.items.size).toBe(5)
    expect([...state.items.values()].map((i) => i.seq).sort((a, b) => a - b)).toEqual([
      1, 2, 3, 4, 5
    ])
    expect([...state.items.values()].map((i) => i.queueId).sort()).toEqual([
      'q-1',
      'q-2',
      'q-3',
      'q-4',
      'q-5'
    ])
    expect(statuses(state)).toEqual(['queued', 'queued', 'queued', 'queued', 'queued'])
  })

  it('flushPlan 按 seq 升序；run fail 后队列仍完整 queued（禁自动清/自动重发）', () => {
    let state = seed_queue(5)
    state = reduceQueueEvent(state, { type: 'RUN_END', status: 'error' })
    expect(statuses(state)).toEqual(['queued', 'queued', 'queued', 'queued', 'queued'])
    expect(flushPlan(state).map((i) => i.queueId)).toEqual(['q-1', 'q-2', 'q-3', 'q-4', 'q-5'])
  })
})

describe('V-2 第 3 条 steer：仅该项 steering，其余 4 条保持 queued', () => {
  it('CAS queued→steering 只动命中项，不重排其余项', () => {
    const state = seed_queue(5)
    const target = item_of(state, 'q-3')
    const result = compareAndSet(state, 'q-3', target.version, 'steering')
    expect(result.ok).toBe(true)
    expect(statuses(result.state)).toEqual([
      'queued',
      'queued',
      'steering',
      'queued',
      'queued'
    ])
    expect(result.state.items.size).toBe(5)
    expect(item_of(result.state, 'q-3').seq).toBe(3)
    expect(result.state.nextSeq).toBe(5)
  })
})

/* ------------------------------ V-5 幂等 ------------------------------ */

describe('V-5 clientMessageId 幂等', () => {
  it('同 clientMessageId ×3 → 队列 1 项，version/seq 不变', () => {
    let state = empty_queue_state()
    const first = queued_item(1)
    state = reduceQueueEvent(state, { type: 'ENQUEUE', item: first })
    const again = { ...first, queueId: 'q-dup-2', seq: 99, version: 9 }
    state = reduceQueueEvent(state, { type: 'ENQUEUE', item: again })
    state = reduceQueueEvent(state, { type: 'ENQUEUE', item: { ...again, queueId: 'q-dup-3' } })
    expect(state.items.size).toBe(1)
    expect(state.byClientId.size).toBe(1)
    const item = item_of(state, 'q-1')
    expect(item.version).toBe(1)
    expect(item.seq).toBe(1)
    expect(state.nextSeq).toBe(1)
  })
})

/* ------------------------------ 乱序 / 终态 ------------------------------ */

describe('reduceQueueEvent：乱序 version 丢弃 + 终态不可逆', () => {
  it('version<=current 的事件返回同一引用（乱序/重复丢弃）', () => {
    const state = seed_queue(1)
    const before = state
    expect(reduceQueueEvent(state, { type: 'STEER', queueId: 'q-1', version: 1 })).toBe(before)
    expect(reduceQueueEvent(state, { type: 'STEER', queueId: 'q-1', version: 0 })).toBe(before)
    const after = reduceQueueEvent(state, { type: 'STEER', queueId: 'q-1', version: 2 })
    expect(after).not.toBe(before)
    expect(item_of(after, 'q-1').status).toBe('steering')
    expect(item_of(after, 'q-1').version).toBe(2)
  })

  it('空队列收到任意转移事件 → 同一引用（不凭空造项）', () => {
    const state = empty_queue_state()
    expect(reduceQueueEvent(state, { type: 'SENT', queueId: 'q-x', version: 1 })).toBe(state)
    expect(reduceQueueEvent(state, { type: 'RUN_END', status: 'error' })).toBe(state)
    expect(reduceQueueEvent(state, { type: 'REORDER', queueIds: ['q-x'] })).toBe(state)
  })

  it('sent/injected/dropped 为终态：CAS 与事件均拒绝，reason 可读', () => {
    const state = seed_queue(1)
    const sent = compareAndSet(state, 'q-1', 1, 'sent')
    expect(sent.ok).toBe(true)
    const recall_after_sent = compareAndSet(sent.state, 'q-1', 2, 'recalled')
    expect(recall_after_sent.ok).toBe(false)
    expect(recall_after_sent.reason).toContain('不允许从「已发送」')
    expect(recall_after_sent.state).toBe(sent.state)
    expect(
      reduceQueueEvent(sent.state, { type: 'RECALL', queueId: 'q-1', version: 3 })
    ).toBe(sent.state)
  })

  it('状态机合法转移：draft→queued、queued→steering、steering→queued/injected', () => {
    const draft = make_queue_item(payload(), {
      queueId: 'q-draft',
      clientMessageId: 'cm-draft',
      seq: 1,
      status: 'draft'
    })
    const state = reduceQueueEvent(empty_queue_state(), { type: 'ENQUEUE', item: draft })
    const to_queued = compareAndSet(state, 'q-draft', 0, 'queued')
    expect(to_queued.ok).toBe(true)
    const to_steer = compareAndSet(to_queued.state, 'q-draft', 1, 'steering')
    expect(to_steer.ok).toBe(true)
    const cancel = compareAndSet(to_steer.state, 'q-draft', 2, 'queued')
    expect(cancel.ok).toBe(true)
    const steer_again = compareAndSet(cancel.state, 'q-draft', 3, 'steering')
    const injected = compareAndSet(steer_again.state, 'q-draft', 4, 'injected', 7)
    expect(injected.ok).toBe(true)
    expect(item_of(injected.state, 'q-draft').injectedAt).toBe(7)
  })

  it('只 queued 可 recall/drop：steering→dropped 被拒并给可读 reason', () => {
    const state = seed_queue(1)
    const steering = compareAndSet(state, 'q-1', 1, 'steering')
    const drop = compareAndSet(steering.state, 'q-1', 2, 'dropped')
    expect(drop.ok).toBe(false)
    expect(drop.reason).toContain('不允许从「插话中」变为「已删除」')
  })
})

/* ------------------------------ V-4 CAS 竞态 ------------------------------ */

describe('V-4 CAS 竞态：flush(sent) vs recall/drop 100×', () => {
  it('同一 expectedVersion 并发两写 → 恰好 1 成功 1 失败；reject 计数=100；无既 sent 又 recalled', () => {
    let sent_wins = 0
    let recalled_wins = 0
    let reject_count = 0
    const reasons: string[] = []
    for (let i = 0; i < 100; i += 1) {
      const state = seed_queue(1)
      const version = item_of(state, 'q-1').version
      const first_status = i % 2 === 0 ? 'sent' : 'recalled'
      const second_status = first_status === 'sent' ? 'recalled' : 'sent'
      const first = compareAndSet(state, 'q-1', version, first_status)
      // 后到者用旧 expectedVersion 落在**已提交后的新 state** 上 → 版本冲突
      const second = compareAndSet(first.state, 'q-1', version, second_status)
      expect(first.ok).toBe(true)
      expect(second.ok).toBe(false)
      expect(second.state).toBe(first.state)
      reasons.push(second.reason ?? '')
      reject_count += 1
      const final_status = item_of(first.state, 'q-1').status
      // 单项只有一个 status 字段：结构上不可能同时 sent 与 recalled
      expect(['sent', 'recalled']).toContain(final_status)
      expect(item_of(first.state, 'q-1')).toBe(first.item)
      if (first_status === 'sent') sent_wins += 1
      else recalled_wins += 1
    }
    expect(sent_wins + recalled_wins).toBe(100)
    expect(reject_count).toBe(100)
    expect(reasons.every((r) => r.includes('版本冲突'))).toBe(true)
  })

  it('串行 CAS：flush 成功后 recall 以旧 expectedVersion 失败（后到者失败）', () => {
    const state = seed_queue(1)
    const flush = compareAndSet(state, 'q-1', 1, 'sent')
    const recall = compareAndSet(flush.state, 'q-1', 1, 'recalled')
    expect(flush.ok).toBe(true)
    expect(recall.ok).toBe(false)
    expect(recall.reason).toContain('期望 v1，当前 v2')
  })
})

/* ------------------------------ V-6 / V-7 merge ------------------------------ */

describe('V-6 全元数据撤回（空草稿 fill）', () => {
  it('2 附件 + 1 @ref + workspace/model/mode/permission 全量恢复，光标末尾', () => {
    const attachments: Attachment[] = [
      { type: 'file', path: 'C:/ws/a.txt', name: 'a.txt' },
      { type: 'output', id: 9, path: 'C:/ws/out.md', name: 'out.md' }
    ]
    const item = make_queue_item(
      payload({
        text: '带上下文的排队消息',
        attachments,
        mentions: [{ type: 'skill', id: 3, name: '摘要' }],
        workspace: 'C:/ws',
        model: 'agent:7',
        mode: 'goal',
        permission: 'auto'
      }),
      { queueId: 'q-r1', clientMessageId: 'cm-r1', seq: 2, version: 1 }
    )
    const merged = mergeIntoComposer(empty_composer_draft(), [item])
    expect(merged.strategy).toBe('fill')
    expect(merged.text).toBe('带上下文的排队消息')
    expect(merged.meta.attachments).toHaveLength(2)
    expect(merged.meta.mentions).toEqual([{ type: 'skill', id: 3, name: '摘要' }])
    expect(merged.meta.workspace).toBe('C:/ws')
    expect(merged.meta.model).toBe('agent:7')
    expect(merged.meta.mode).toBe('goal')
    expect(merged.meta.permission).toBe('auto')
    expect(merged.meta.cursor).toEqual({
      start: '带上下文的排队消息'.length,
      end: '带上下文的排队消息'.length
    })
    expect(merged.mergedClientMessageIds).toEqual(['cm-r1'])
  })
})

describe('V-7 非空草稿 append（不覆盖）', () => {
  it("strategy='append'：原草稿正文与偏好保留，按 seq 用 \\n\\n 追加", () => {
    const draft = {
      ...empty_composer_draft(),
      text: '我正在写的草稿',
      attachments: [{ type: 'file', path: 'C:/keep.txt', name: 'keep.txt' }],
      workspace: 'C:/my-ws',
      model: 'agent:2',
      mode: 'plan' as const
    }
    const first = make_queue_item(payload({ text: '队列第一条' }), {
      queueId: 'q-a',
      clientMessageId: 'cm-a',
      seq: 1,
      version: 1
    })
    const second = make_queue_item(
      payload({
        text: '队列第二条',
        attachments: [
          { type: 'file', path: 'C:/keep.txt', name: 'keep.txt' },
          { type: 'skill', id: 5, name: '技能' }
        ]
      }),
      { queueId: 'q-b', clientMessageId: 'cm-b', seq: 2, version: 1 }
    )
    const merged = mergeIntoComposer(draft, [second, first])
    expect(merged.strategy).toBe('append')
    expect(merged.text).toBe('我正在写的草稿\n\n队列第一条\n\n队列第二条')
    expect(merged.text.startsWith('我正在写的草稿')).toBe(true)
    expect(merged.meta.workspace).toBe('C:/my-ws')
    expect(merged.meta.model).toBe('agent:2')
    expect(merged.meta.mode).toBe('plan')
    // 附件并集去重：原 keep + skill（keep 重复不新增）
    expect(merged.meta.attachments.map((a) => `${a.type}:${a.id ?? a.path}`)).toEqual([
      'file:C:/keep.txt',
      'skill:5'
    ])
  })

  it('clientMessageId 去重：同 id 撤回项只合并一次', () => {
    const item = make_queue_item(payload({ text: '只应出现一次' }), {
      queueId: 'q-one',
      clientMessageId: 'cm-one',
      seq: 1,
      version: 1
    })
    const merged = mergeIntoComposer(empty_composer_draft(), [item, { ...item, queueId: 'q-two' }])
    expect(merged.text).toBe('只应出现一次')
    expect(merged.mergedClientMessageIds).toEqual(['cm-one'])
  })

  it('无可撤回项 → noop（原草稿引用值不变）', () => {
    const draft = { ...empty_composer_draft(), text: '保持' }
    const merged = mergeIntoComposer(draft, [])
    expect(merged.strategy).toBe('noop')
    expect(merged.text).toBe('保持')
  })
})

/* ------------------------------ V-8 删除 undo ------------------------------ */

describe('V-8 删除 5s undo（纯逻辑）', () => {
  it('drop → undo：恢复原 seq / queueId；5s 到期 purge 后不可恢复', () => {
    let state = seed_queue(3)
    const seq_before = item_of(state, 'q-2').seq
    const dropped = reduceQueueEvent(state, { type: 'DROP', queueId: 'q-2', version: 2 })
    expect(item_of(dropped, 'q-2').status).toBe('dropped')
    const undone = undoDropped(dropped, 'q-2')
    expect(undone.ok).toBe(true)
    state = undone.state
    expect(item_of(state, 'q-2').status).toBe('queued')
    expect(item_of(state, 'q-2').seq).toBe(seq_before)

    const dropped_again = reduceQueueEvent(state, {
      type: 'DROP',
      queueId: 'q-2',
      version: item_of(state, 'q-2').version + 1
    })
    const purged = purgeDropped(dropped_again, 'q-2')
    expect(purged.items.has('q-2')).toBe(false)
    const late_undo = undoDropped(purged, 'q-2')
    expect(late_undo.ok).toBe(false)
    expect(late_undo.reason).toContain('5 秒')
  })
})

/* ------------------------------ V-9 run fail 保留 ------------------------------ */

describe('V-9 run fail/cancel：队列保留 queued + steering 降级', () => {
  it('2 queued + 1 steering + run error → 3 条全部 queued，seq 不变', () => {
    let state = seed_queue(3)
    state = reduceQueueEvent(state, { type: 'STEER', queueId: 'q-2', version: 2 })
    expect(statuses(state)).toEqual(['queued', 'steering', 'queued'])
    state = reduceQueueEvent(state, { type: 'RUN_END', status: 'error' })
    expect(statuses(state)).toEqual(['queued', 'queued', 'queued'])
    expect([...state.items.values()].map((i) => i.seq).sort((a, b) => a - b)).toEqual([1, 2, 3])
    expect(flushPlan(state)).toHaveLength(3)
  })

  it('RUN_END 不改 queued 的 version/内容（只降级 steering）', () => {
    let state = seed_queue(2)
    state = reduceQueueEvent(state, { type: 'STEER', queueId: 'q-1', version: 2 })
    const q2_before = item_of(state, 'q-2')
    const after = reduceQueueEvent(state, { type: 'RUN_END', status: 'cancelled' })
    expect(item_of(after, 'q-2')).toBe(q2_before)
    expect(item_of(after, 'q-1').version).toBe(3)
  })
})

/* ------------------------------ V-10 持久恢复 ------------------------------ */

describe('V-10 刷新恢复：队列项+序恢复，steering→queued', () => {
  it('serialize→restore：queued 保留、steering 降级、sent 丢弃、seq 单调', () => {
    let state = seed_queue(3)
    state = reduceQueueEvent(state, { type: 'STEER', queueId: 'q-3', version: 2 })
    state = reduceQueueEvent(state, { type: 'SENT', queueId: 'q-1', version: 2 })
    const persisted = serialize_queue_state(state)
    expect(persisted.items.map((i) => i.queueId)).toEqual(['q-2', 'q-3'])
    expect(persisted.items.every((i) => i.status === 'queued')).toBe(true)
    const restored = restore_from_persisted(persisted)
    expect([...restored.items.values()].map((i) => i.queueId).sort()).toEqual(['q-2', 'q-3'])
    expect(statuses(restored)).toEqual(['queued', 'queued'])
    expect([...restored.items.values()].map((i) => i.seq).sort((a, b) => a - b)).toEqual([2, 3])
    expect(restored.nextSeq).toBe(3)
  })

  it('损坏/空 payload → 空队列（不抛错、不造项）', () => {
    expect(restore_from_persisted(null).items.size).toBe(0)
    expect(restore_from_persisted({ items: 'oops' }).items.size).toBe(0)
    expect(restore_from_persisted({ schema: 1, items: [{ queueId: 'x' }] }).items.size).toBe(0)
  })

  it('IndexedDB 持久端口（fake factory 注入）：write→read→restore 等价', async () => {
    // 最小假 IDBFactory：只覆盖本模块用到的 open/transaction/get/put 契约
    const store = new Map<string, unknown>()
    const fake_factory = {
      open: (_name: string, _version?: number) => {
        const request: {
          result?: unknown
          error?: Error | null
          onupgradeneeded?: null | (() => void)
          onsuccess?: null | (() => void)
          onerror?: null | (() => void)
        } = {}
        const db = {
          objectStoreNames: { contains: () => true },
          transaction: () => ({
            objectStore: () => ({
              get: (key: string) => {
                const req = {
                  result: store.get(key),
                  error: null as Error | null,
                  onsuccess: null as null | (() => void),
                  onerror: null as null | (() => void)
                }
                setTimeout(() => req.onsuccess?.(), 0)
                return req
              },
              put: (value: unknown, key: string) => {
                store.set(key, JSON.parse(JSON.stringify(value)))
                return {}
              }
            }),
            set oncomplete(fn: () => void) {
              setTimeout(fn, 0)
            },
            onerror: null,
            onabort: null,
            error: null
          })
        }
        request.result = db
        setTimeout(() => request.onsuccess?.(), 0)
        return request
      }
    } as unknown as IDBFactory
    // 端口实现使用注入 factory
    const { create_idb_persistence } = await import('@/stores/messageQueue')
    const port = create_idb_persistence(fake_factory)
    let state = seed_queue(2)
    state = reduceQueueEvent(state, { type: 'STEER', queueId: 'q-2', version: 2 })
    await port.write(serialize_queue_state(state))
    const raw = await port.read()
    const restored = restore_from_persisted(raw)
    expect([...restored.items.values()].map((i) => i.status)).toEqual(['queued', 'queued'])
    expect([...restored.items.values()].map((i) => i.queueId).sort()).toEqual(['q-1', 'q-2'])

    // 内存端口同样可作降级/单测替代
    const memory = create_memory_persistence()
    await memory.write(serialize_queue_state(state))
    expect(restore_from_persisted(await memory.read()).items.size).toBe(2)
  })
})

/* ------------------------------ V-11 拖拽 / flush ------------------------------ */

describe('V-11 拖拽暂停 flush；release 按新序', () => {
  it('reordering=true → flushPlan=[]；false → 按新 seq', () => {
    let state = seed_queue(3)
    state = reorderQueue(state, ['q-3', 'q-1', 'q-2'])
    expect(item_of(state, 'q-3').seq).toBe(1)
    expect(item_of(state, 'q-1').seq).toBe(2)
    expect(item_of(state, 'q-2').seq).toBe(3)
    expect(flushPlan(state, true)).toEqual([])
    expect(flushPlan(state, false).map((i) => i.queueId)).toEqual(['q-3', 'q-1', 'q-2'])
  })

  it('reorder 只改 queued：steering 项 seq 不动，queueId 稳定（禁 index）', () => {
    let state = seed_queue(3)
    state = reduceQueueEvent(state, { type: 'STEER', queueId: 'q-2', version: 2 })
    const ids_before = [...state.items.keys()].sort()
    state = reorderQueue(state, ['q-3', 'q-1'])
    expect([...state.items.keys()].sort()).toEqual(ids_before)
    expect(item_of(state, 'q-2').seq).toBe(2)
    expect(item_of(state, 'q-2').status).toBe('steering')
    const queued = [...state.items.values()]
      .filter((i) => i.status === 'queued')
      .sort((a, b) => a.seq - b.seq)
      .map((i) => i.queueId)
    expect(queued).toEqual(['q-3', 'q-1'])
  })

  it('reorder 非法/重复 id 容错：未列出的 queued 按原序补尾', () => {
    const state = seed_queue(3)
    const reordered = reorderQueue(state, ['q-3', 'q-3', 'q-missing'])
    expect(flushPlan(reordered).map((i) => i.queueId)).toEqual(['q-3', 'q-1', 'q-2'])
  })
})

/* ------------------------------ V-14 200 项压测 ------------------------------ */

/** 代表性 payload（长正文 + 2 附件 + 1 引用），用于 200 项内存/耗时压测 */
function heavy_item(index: number): QueueItem {
  return make_queue_item(
    payload({
      text: `第 ${index} 条排队消息：`.padEnd(24, '内容') + 'x'.repeat(180),
      attachments: [
        { type: 'file', path: `C:/ws/${index}.txt`, name: `${index}.txt` },
        { type: 'output', id: index, path: `C:/ws/out-${index}.md` }
      ],
      mentions: [{ type: 'skill', id: index, name: `技能 ${index}` }],
      workspace: 'C:/ws',
      model: 'agent:1'
    }),
    {
      queueId: `qh-${index}`,
      clientMessageId: `cmh-${index}`,
      seq: index,
      version: 1
    }
  )
}

function seed_heavy(count: number): QueueState {
  let state = empty_queue_state()
  for (let i = 1; i <= count; i += 1) {
    state = reduceQueueEvent(state, { type: 'ENQUEUE', item: heavy_item(i) })
  }
  return state
}

describe('V-14 200 项压测：reduceQueueEvent 单次 / 拖拽重排 / 内存增量', () => {
  it('200 项 queue 的三实测值（Node 计算值；真机 fps 归 G3）', () => {
    const state = seed_heavy(200)
    expect(state.items.size).toBe(200)

    // ① reduceQueueEvent 单次耗时：对 200 项 state 逐项 sent（每项一次 Map clone）
    const reduce_start = performance.now()
    let reduce_state = state
    for (const item of [...state.items.values()]) {
      reduce_state = reduceQueueEvent(reduce_state, {
        type: 'SENT',
        queueId: item.queueId,
        version: item.version + 1
      })
    }
    const reduce_total = performance.now() - reduce_start
    const reduce_avg = reduce_total / 200
    expect([...reduce_state.items.values()].every((i) => i.status === 'sent')).toBe(true)

    // ② 拖拽重排单次耗时（模拟一次 dragover 重排的纯计算）→ 折算 fps（计算值，非渲染 FPS）
    let drag_state = seed_heavy(200)
    const base_ids = flushPlan(drag_state).map((i) => i.queueId)
    const move_start = performance.now()
    for (let i = 0; i < 200; i += 1) {
      const rotated = [...base_ids.slice(i % 200), ...base_ids.slice(0, i % 200)]
      drag_state = reorderQueue(drag_state, rotated)
    }
    const move_total = performance.now() - move_start
    const move_avg = move_total / 200
    const derived_fps = move_avg > 0 ? 1000 / move_avg : Number.POSITIVE_INFINITY

    // ③ 内存增量：逐份持有 200 项 state，取单份 heapUsed 增量的最大值（规避 GC 抖动）
    const held: QueueState[] = []
    let heap_delta = 0
    for (let i = 0; i < 10; i += 1) {
      const heap_before = process.memoryUsage().heapUsed
      held.push(seed_heavy(200))
      heap_delta = Math.max(heap_delta, process.memoryUsage().heapUsed - heap_before)
    }
    expect(held[0].items.size).toBe(200)
    const serialized_bytes = JSON.stringify(serialize_queue_state(held[0])).length

    // 松阈值防 CI 抖动；真值打印到门禁原始输出
    expect(reduce_avg).toBeLessThan(5)
    expect(move_avg).toBeLessThan(16.7)
    expect(heap_delta).toBeLessThan(20 * 1024 * 1024)
    console.log(
      `[V-14] 200项: reduceQueueEvent avg=${reduce_avg.toFixed(4)}ms/次；` +
        `拖拽重排 avg=${move_avg.toFixed(4)}ms/move（折算≈${derived_fps.toFixed(0)}fps，计算值非渲染FPS）；` +
        `内存增量=${(heap_delta / 1024).toFixed(1)}KB（队列态序列化 ${(serialized_bytes / 1024).toFixed(1)}KB）`
    )
  })
})