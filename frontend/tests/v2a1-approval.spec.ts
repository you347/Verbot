/**
 * 本文件用途：V2-A1 审批状态机前端门禁（store 行为 + 组件源码接线）。
 * 依据：V2-A1 卡 §4.1 / §5（V-1 / V-2 / V-5）与 `contracts/ws/events.md` 5.10 additive 字段。
 * 覆盖：
 *   1. store 并发 Map：两个审批同时存在、独立响应、互不覆盖；
 *   2. 失败保留可重试；40401 标记 expired 不再重试；成功仅 2xx 后移除；
 *   3. 重复 WS 事件不重复插入、不把 submitting 打回 requested；
 *   4. 补拉合并：服务端字段覆盖、在途提交不被回退、已结束本地项按宽限期标 expired；
 *   5. 提交中防重复点击（只发一次 HTTP）；
 *   6. ToolPermissionDialog 不再引用旧单例 `pending`，且队列/状态/重试/禁用接线存在；
 *   7. ConversationPanel 工具卡审批徽标接线（只读；映射不到不影响弹窗）。
 * 说明：组件部分沿用仓库既有 vitest 静态门禁风格（readFileSync + 断言，不挂载 .vue）；
 *       store 部分真实 import 模块并桩掉 HTTP adapter（vi.mock），不是浏览器/真后端 E2E。
 */
import { readFileSync } from 'node:fs'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import { createPinia, setActivePinia } from 'pinia'
import { ApiError } from '@/api/request'
import type { ToolPermissionEventData } from '@/ws/client'
import type { PendingToolPermission } from '@/api/task'

vi.mock('@/api/task', async (importOriginal) => {
  const actual = await importOriginal<typeof import('@/api/task')>()
  return {
    ...actual,
    submitToolPermission: vi.fn(),
    getPendingToolPermissions: vi.fn()
  }
})

import { getPendingToolPermissions, submitToolPermission } from '@/api/task'
import { useTaskStore } from '@/stores/task'

const mocked_submit = vi.mocked(submitToolPermission)
const mocked_pending = vi.mocked(getPendingToolPermissions)

const DIALOG = readFileSync(
  new URL('../src/components/ToolPermissionDialog.vue', import.meta.url),
  'utf8'
)
const PANEL = readFileSync(
  new URL('../src/components/workbench/ConversationPanel.vue', import.meta.url),
  'utf8'
)
const EXECUTION_TREE = readFileSync(
  new URL('../src/components/workbench/ExecutionTree.vue', import.meta.url),
  'utf8'
)
const API = readFileSync(new URL('../src/api/task.ts', import.meta.url), 'utf8')

/** 去掉注释后的代码（避免文件头注释里的反例文本误伤门禁） */
function code_of(source: string): string {
  return source.replace(/\/\*[\s\S]*?\*\//g, '').replace(/\/\/[^\n]*/g, '')
}
const DIALOG_CODE = code_of(DIALOG)

let event_seq = 0
let row_seq = 0

/** FIXTURE：一条 tool_permission_request（WS 事件，含 V2-A1 additive 字段） */
function evt(overrides: Partial<ToolPermissionEventData> = {}): ToolPermissionEventData {
  event_seq += 1
  return {
    request_id: `req-${event_seq}`,
    task_id: 7,
    agent_id: 3,
    tool: 'shell_exec',
    args: { command: 'echo hello' },
    workspace_path: 'C:/work',
    risk: 'high',
    expires_in: 120,
    reason: '高风险命令需确认',
    run_id: 'run-1',
    args_hash: 'hash-1',
    policy_version: 'policy-v1',
    step_order: 2,
    tool_call_id: 'call-1',
    expires_at: new Date(Date.now() + 120_000).toISOString(),
    ...overrides
  }
}

/** FIXTURE：Java pending 补拉行（GET /tasks/{id}/permissions?status=pending） */
function row(overrides: Partial<PendingToolPermission> = {}): PendingToolPermission {
  row_seq += 1
  return {
    request_id: `server-${row_seq}`,
    task_id: 7,
    approval_task_id: 7,
    run_id: 'run-1',
    tool: 'shell_exec',
    risk: 'high',
    args: { command: 'rm -rf /tmp/x' },
    args_hash: 'hash-x',
    policy_version: 'policy-v1',
    status: 'requested',
    decision: null,
    reason: null,
    last_error: null,
    workspace_path: 'C:/work',
    step_order: 3,
    tool_call_id: 'call-x',
    expires_at: new Date(Date.now() + 120_000).toISOString(),
    decided_at: null,
    ...overrides
  }
}

/** 可控 Promise：用于断言「提交中」状态与防重复点击 */
function deferred<T>(): {
  promise: Promise<T>
  resolve: (value: T) => void
  reject: (reason?: unknown) => void
} {
  let resolve!: (value: T) => void
  let reject!: (reason?: unknown) => void
  const promise = new Promise<T>((res, rej) => {
    resolve = res
    reject = rej
  })
  return { promise, resolve, reject }
}

beforeEach(() => {
  setActivePinia(createPinia())
  mocked_submit.mockReset()
  mocked_pending.mockReset()
  mocked_submit.mockResolvedValue(null)
})

describe('V2-A1 store · 并发审批互相隔离（V-1）', () => {
  it('两个请求按 `${task_id}:${request_id}` 入 Map；响应 A 只移除 A，B 原样保留', async () => {
    const store = useTaskStore()
    store.applyToolPermission(evt({ request_id: 'r-a', tool: 'shell_exec' }))
    store.applyToolPermission(evt({ request_id: 'r-b', tool: 'code_exec' }))

    expect([...store.tool_permissions.keys()]).toEqual(['7:r-a', '7:r-b'])
    expect(store.pendingPermissions.map((item) => item.request_id)).toEqual(['r-a', 'r-b'])

    await store.respondToolPermission('r-a', 'allow_once', 7)

    expect(mocked_submit).toHaveBeenCalledTimes(1)
    expect(mocked_submit).toHaveBeenCalledWith(7, 'r-a', 'allow_once')
    expect(store.tool_permissions.has('7:r-a')).toBe(false)
    expect(store.tool_permissions.has('7:r-b')).toBe(true)
    expect(store.pendingPermissions.map((item) => item.request_id)).toEqual(['r-b'])
  })

  it('不同任务的同名 request_id 不互相覆盖（key 含 task_id）', () => {
    const store = useTaskStore()
    store.applyToolPermission(evt({ request_id: 'same', task_id: 7 }))
    store.applyToolPermission(evt({ request_id: 'same', task_id: 8 }))
    expect(store.tool_permissions.size).toBe(2)
    expect([...store.tool_permissions.keys()]).toEqual(['7:same', '8:same'])
  })
})

describe('V2-A1 store · 重复事件幂等（同 key 更新不插入）', () => {
  it('重复 WS 事件只更新字段、不重复插入，且不重置到达时间', () => {
    const store = useTaskStore()
    store.applyToolPermission(evt({ request_id: 'dup', reason: '第一次' }))
    const first = store.tool_permissions.get('7:dup')!
    const received_at = first.received_at

    store.applyToolPermission(evt({ request_id: 'dup', reason: '第二次' }))

    expect(store.tool_permissions.size).toBe(1)
    const latest = store.tool_permissions.get('7:dup')!
    expect(latest.reason).toBe('第二次')
    expect(latest.status).toBe('requested')
    expect(latest.received_at).toBe(received_at)
  })

  it('提交中的重复事件不会把状态打回 requested', async () => {
    const store = useTaskStore()
    const gate = deferred<null>()
    mocked_submit.mockReturnValueOnce(gate.promise)

    store.applyToolPermission(evt({ request_id: 'dup-sub' }))
    const pending = store.respondToolPermission('dup-sub', 'allow_task', 7)
    expect(store.tool_permissions.get('7:dup-sub')!.status).toBe('submitting')

    store.applyToolPermission(evt({ request_id: 'dup-sub', reason: '重复推送' }))
    expect(store.tool_permissions.get('7:dup-sub')!.status).toBe('submitting')

    gate.resolve(null)
    await pending
    expect(store.tool_permissions.has('7:dup-sub')).toBe(false)
  })
})

describe('V2-A1 store · 失败保留 / 重试 / 过期（V-2）', () => {
  it('HTTP 失败 → failed，保留参数与原因，允许重试；重试成功后才移除', async () => {
    const store = useTaskStore()
    store.applyToolPermission(evt({ request_id: 'r-fail' }))

    mocked_submit.mockRejectedValueOnce(new ApiError(50001, '上游 500'))
    await store.respondToolPermission('r-fail', 'allow_task', 7)

    const failed = store.tool_permissions.get('7:r-fail')!
    expect(failed.status).toBe('failed')
    expect(failed.error).toContain('上游 500')
    expect(failed.last_decision).toBe('allow_task')
    expect(failed.args).toEqual({ command: 'echo hello' })
    expect(store.pendingPermissions.map((item) => item.request_id)).toContain('r-fail')

    mocked_submit.mockResolvedValueOnce(null)
    await store.retryToolPermission('r-fail', 7)

    expect(mocked_submit).toHaveBeenCalledTimes(2)
    expect(mocked_submit).toHaveBeenLastCalledWith(7, 'r-fail', 'allow_task')
    expect(store.tool_permissions.has('7:r-fail')).toBe(false)
  })

  it('40401（已超时/已结束）→ expired，不再重试，也不影响其它队列项', async () => {
    const store = useTaskStore()
    store.applyToolPermission(evt({ request_id: 'r-gone' }))
    store.applyToolPermission(evt({ request_id: 'r-other' }))

    mocked_submit.mockRejectedValueOnce(new ApiError(40401, '审批不存在或已过期'))
    await store.respondToolPermission('r-gone', 'deny', 7)

    expect(store.tool_permissions.get('7:r-gone')!.status).toBe('expired')
    expect(store.expiredPermissions.map((item) => item.request_id)).toEqual(['r-gone'])
    expect(store.pendingPermissions.map((item) => item.request_id)).toEqual(['r-other'])

    await store.retryToolPermission('r-gone', 7)
    expect(mocked_submit).toHaveBeenCalledTimes(1)
  })

  it('提交中防重复点击：两次 decide 只发一次 HTTP', async () => {
    const store = useTaskStore()
    const gate = deferred<null>()
    mocked_submit.mockReturnValueOnce(gate.promise)

    store.applyToolPermission(evt({ request_id: 'r-once' }))
    const first = store.respondToolPermission('r-once', 'allow_once', 7)
    const second = store.respondToolPermission('r-once', 'deny', 7)

    expect(store.pendingPermissions[0].status).toBe('submitting')
    expect(mocked_submit).toHaveBeenCalledTimes(1)
    expect(mocked_submit).toHaveBeenCalledWith(7, 'r-once', 'allow_once')

    gate.resolve(null)
    await Promise.all([first, second])
    expect(store.tool_permissions.size).toBe(0)
  })
})

describe('V2-A1 store · pending 补拉合并（V-5）', () => {
  it('服务端字段覆盖本地 requested；在途 submitting 不被回退；已结束本地项超宽限期标 expired', async () => {
    const store = useTaskStore()
    store.applyToolPermission(evt({ request_id: 'local-a', reason: '本地旧值' }))
    store.applyToolPermission(evt({ request_id: 'stale-d' }))
    store.applyToolPermission(evt({ request_id: 'in-flight-b' }))

    // 让 stale-d 早于补拉宽限期（模拟「服务端已结束/过期、本地仍 requested」）
    const stale = store.tool_permissions.get('7:stale-d')!
    stale.received_at = Date.now() - 10_000

    // in-flight-b 进入提交中（真实 store 状态机，不直接改字段）
    const gate = deferred<null>()
    mocked_submit.mockReturnValueOnce(gate.promise)
    const in_flight = store.respondToolPermission('in-flight-b', 'allow_once', 7)
    expect(store.tool_permissions.get('7:in-flight-b')!.status).toBe('submitting')

    mocked_pending.mockResolvedValueOnce([
      row({ request_id: 'local-a', reason: '服务端刷新' }),
      row({ request_id: 'in-flight-b', status: 'submitting' }),
      row({ request_id: 'server-c', status: 'requested' })
    ])
    await store.rehydratePendingApprovals(7)

    expect(mocked_pending).toHaveBeenCalledWith(7)
    expect(store.tool_permissions.get('7:local-a')!.reason).toBe('服务端刷新')
    expect(store.tool_permissions.get('7:local-a')!.status).toBe('requested')
    expect(store.tool_permissions.get('7:in-flight-b')!.status).toBe('submitting')
    expect(store.tool_permissions.get('7:stale-d')!.status).toBe('expired')
    expect(store.tool_permissions.get('7:stale-d')!.error).toContain('已结束或已超时')
    expect(store.tool_permissions.get('7:server-c')!.status).toBe('requested')
    expect(store.tool_permissions.get('7:server-c')!.args_hash).toBe('hash-x')

    gate.resolve(null)
    await in_flight
  })

  it('服务端 submitting 且本地无在途提交 → 恢复为 failed（允许重试），不直接批准', async () => {
    const store = useTaskStore()
    mocked_pending.mockResolvedValueOnce([
      row({ request_id: 'server-unknown', status: 'submitting', last_error: '上次提交结果未知' })
    ])
    await store.rehydratePendingApprovals(7)

    const recovered = store.tool_permissions.get('7:server-unknown')!
    expect(recovered.status).toBe('failed')
    expect(recovered.error).toContain('上次提交结果未知')
  })

  it('补拉失败不破坏本地队列', async () => {
    const store = useTaskStore()
    store.applyToolPermission(evt({ request_id: 'keep-me' }))
    mocked_pending.mockRejectedValueOnce(new Error('network down'))
    await store.rehydratePendingApprovals(7)
    expect(store.tool_permissions.get('7:keep-me')!.status).toBe('requested')
  })
})

describe('V2-A1 api/task.ts · pending 查询端点', () => {
  it('owner-only 补拉：GET /tasks/{task_id}/permissions?status=pending', () => {
    expect(API).toContain('export interface PendingToolPermission')
    expect(API).toContain('export function getPendingToolPermissions(')
    expect(API).toContain('`/api/v1/tasks/${task_id}/permissions`')
    expect(API).toContain("status: 'pending' = 'pending'")
  })
})

describe('V2-A1 ToolPermissionDialog · 模板改用 current + 队列/状态/重试', () => {
  it('不再引用旧单例 pending（\bpending\b 不含 pendingPermissions）', () => {
    expect(DIALOG_CODE).not.toMatch(/\bpending\b/)
    expect(DIALOG).toContain('v-if="current"')
    expect(DIALOG).toContain('current.task_id')
    expect(DIALOG).toContain('workspace: request.workspace_path')
    expect(DIALOG).toContain('current.expires_in')
  })

  it('倒计时按每条请求的 expires_at 计算（remaining(request)）', () => {
    expect(DIALOG).toContain('function remaining(request: ToolPermissionRequest): number')
    expect(DIALOG).toContain('remainingSeconds: remaining(request)')
    expect(DIALOG).not.toMatch(/remaining\s*<=\s*15/)
  })

  it('展示队列与每条状态，并提供切换入口（data-v2a1-queue）', () => {
    expect(DIALOG).toContain('data-v2a1-queue')
    expect(DIALOG).toContain('还有 {{ queue_count > 0 ? queue_count - 1 : 0 }} 个待审批')
    expect(DIALOG).toContain('v-for="item in queue"')
    expect(DIALOG).toContain('select_request(item)')
    expect(DIALOG).toContain('label_of(item.status)')
    expect(DIALOG).toContain('data-v2a1-status')
    expect(DIALOG).toContain('data-v2a1-expired-count')
  })

  it('失败显示原因 + 重试按钮；三按钮由 ToolApproval adapter 接管；Esc 仍为拒绝；不吞错', () => {
    expect(DIALOG).toContain('data-v2a1-error')
    expect(DIALOG).toContain('data-v2a1-retry')
    expect(DIALOG).toContain('retry_current()')
    // 三按钮视觉/禁用状态交给 beUI ToolApproval（status 驱动），Vue 只保留动作回调
    expect(DIALOG).toContain('ToolApprovalCard')
    expect(DIALOG).toContain('load_tool_approval')
    expect(DIALOG).toContain('ReactIsland')
    expect(DIALOG).toContain("onApprove: () => void decide('allow_once')")
    expect(DIALOG).toContain("onAllowTask: () => void decide('allow_task')")
    expect(DIALOG).toContain("onDeny: () => void decide('deny')")
    expect(DIALOG).toContain('status: request.status')
    expect(DIALOG).not.toContain(':disabled="actions_disabled"')
    expect(DIALOG).toContain("event.key === 'Escape'")
    expect(DIALOG).toContain("decide('deny')")
    expect(DIALOG).toContain('await task_store.respondToolPermission(')
    expect(DIALOG_CODE).not.toContain('.catch(')
  })
})

describe('V2-A1 ConversationPanel · 工具卡审批徽标接线', () => {
  it('审批请求按 tool_call_id / step_order 映射到工具卡（执行树统一渲染徽标）', () => {
    expect(PANEL).toContain("import { useTaskStore, type ToolPermissionRequest } from '@/stores/task'")
    expect(PANEL).toContain('approval_by_step_id')
    expect(PANEL).toContain('request.tool_call_id === call_id')
    expect(PANEL).toContain('request.step_order === step.step_order')
    // 工具卡与徽标收进执行树（L3 工具行）：父级只做映射与透传，两处过程位共用同一组件
    expect(PANEL).toContain(':cards="tool_cards"')
    expect(EXECUTION_TREE).toContain('data-v2a1-approval-badge')
    expect(EXECUTION_TREE.match(/data-v2a1-approval-badge/g)?.length).toBe(1)
    expect(EXECUTION_TREE).toContain('v-for="card in group.cards"')
    expect(EXECUTION_TREE).toContain('approval_label(card.approval.status)')
  })

  it('徽标只读：不写审批状态、不回执、不影响弹窗队列', () => {
    expect(PANEL).not.toContain('respondToolPermission')
    expect(PANEL).not.toContain('applyToolPermission')
    expect(PANEL).not.toContain('retryToolPermission')
    expect(PANEL).not.toContain('expireToolPermission')
    expect(PANEL).toContain('pendingPermissions')
    expect(PANEL).toContain('expiredPermissions')
  })
})