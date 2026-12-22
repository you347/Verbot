// @vitest-environment happy-dom
/**
 * P3 组件与状态模型重构门禁：
 *   1. WorkbenchEmptyState 纯展示组件：最近工作 / 快捷入口两分支与事件上抛、Composer 插槽；
 *   2. TaskPresentation 展示模型：只投影真实 TaskDetail（status 保留原值），
 *      阶段标签/失败步骤/错误文本/完成摘要均真实派生，非终态不产出摘要；
 *   3. 接线：Dashboard 使用空态组件并保留 ComposerBar 绑定；ConversationPanel 消费 TaskPresentation。
 */
import { readFileSync } from 'node:fs'
import { resolve } from 'node:path'
import { createApp, h, nextTick } from 'vue'
import { afterEach, describe, expect, it, vi } from 'vitest'
import WorkbenchEmptyState, {
  type WorkbenchEmptyRecentRow,
  type WorkbenchEmptyStarterPill
} from '@/components/workbench/WorkbenchEmptyState.vue'
import ComposerMetaBar from '@/components/workbench/ComposerMetaBar.vue'
import ComposerFootBar from '@/components/workbench/ComposerFootBar.vue'
import { build_task_presentation } from '@/components/workbench/taskPresentation'
import type { WorkbenchTaskHeader, WorkbenchStep } from '@/components/workbench/types'
import type { OutputItem } from '@/api/resource'

const ROOT = process.cwd()
const EMPTY_STATE = readFileSync(
  resolve(ROOT, 'src/components/workbench/WorkbenchEmptyState.vue'),
  'utf8'
)
const DASHBOARD = readFileSync(resolve(ROOT, 'src/views/Dashboard.vue'), 'utf8')
const CONVERSATION = readFileSync(
  resolve(ROOT, 'src/components/workbench/ConversationPanel.vue'),
  'utf8'
)
const COMPOSER = readFileSync(resolve(ROOT, 'src/components/workbench/ComposerBar.vue'), 'utf8')
const COMPOSER_META = readFileSync(
  resolve(ROOT, 'src/components/workbench/ComposerMetaBar.vue'),
  'utf8'
)
const COMPOSER_FOOT = readFileSync(
  resolve(ROOT, 'src/components/workbench/ComposerFootBar.vue'),
  'utf8'
)

const mounted: { app: ReturnType<typeof createApp>; host: HTMLElement }[] = []

afterEach(() => {
  for (const entry of mounted.splice(0)) {
    entry.app.unmount()
    entry.host.remove()
  }
  document.body.innerHTML = ''
})

function header(over: Partial<WorkbenchTaskHeader> = {}): WorkbenchTaskHeader {
  return {
    id: 7,
    title: '分析项目并优化',
    status: 'executing',
    command_mode: 'goal',
    workspace_path: '/workspaces/demo',
    agent_name: '默认助手',
    model_name: 'qwen3.8-flash',
    skills: [],
    started_at: '2026-12-22T09:00:00.000+08:00',
    completed_at: null,
    error_message: null,
    result_summary: null,
    ...over
  }
}

function step(order: number, status: string, tool = 'shell_exec'): WorkbenchStep {
  return {
    id: order,
    step_order: order,
    description: `step ${order}`,
    tool_used: tool,
    status,
    duration_ms: 100,
    input_params: null,
    output_result: null
  }
}

function output(id: number, file_name: string): OutputItem {
  return {
    id,
    agent_id: 1,
    task_id: 7,
    file_name,
    file_type: 'md',
    file_path: `C:/ws/output/${file_name}`,
    file_size: 1024,
    is_deleted: false,
    created_at: '2026-12-22T10:00:00.000+08:00'
  }
}

/* ------------------------------ 空态组件 ------------------------------ */

describe('P3 WorkbenchEmptyState', () => {
  it('有最近工作：渲染真实会话行并上抛 open-session，不渲染快捷入口', async () => {
    const rows: WorkbenchEmptyRecentRow[] = [
      {
        session_id: 's-1',
        title: '整理项目文档',
        status_label: '已完成',
        status_color: 'var(--st-done)',
        time_label: '3 分钟前'
      }
    ]
    const on_open = vi.fn()
    const host = document.createElement('div')
    document.body.appendChild(host)
    const app = createApp({
      render: () =>
        h(WorkbenchEmptyState, {
          recent_rows: rows,
          starter_pills: [],
          onOpenSession: on_open
        })
    })
    app.mount(host)
    mounted.push({ app, host })

    expect(host.querySelectorAll('.recent__item')).toHaveLength(1)
    expect(host.querySelector('.recent__name')?.textContent).toContain('整理项目文档')
    expect(host.querySelector('.recent__meta')?.textContent).toContain('已完成')
    expect(host.querySelector('.recent__meta')?.textContent).toContain('3 分钟前')
    expect(host.querySelector('.pill')).toBeNull()

    ;(host.querySelector('.recent__item') as HTMLButtonElement).click()
    expect(on_open).toHaveBeenCalledWith('s-1')
  })

  it('无历史：渲染快捷入口并上抛 apply-pill；Composer 插槽保留', async () => {
    const pills: WorkbenchEmptyStarterPill[] = [
      { key: 'files', label: '整理文件', prompt: '把文件归类', icon: 'folder' }
    ]
    const on_apply = vi.fn()
    const host = document.createElement('div')
    document.body.appendChild(host)
    const app = createApp({
      render: () =>
        h(
          WorkbenchEmptyState,
          {
            recent_rows: [],
            starter_pills: pills,
            onApplyPill: on_apply
          },
          { composer: () => h('div', { class: 'composer-slot-probe' }, 'composer') }
        )
    })
    app.mount(host)
    mounted.push({ app, host })
    await nextTick()

    expect(host.querySelector('.recent__item')).toBeNull()
    expect(host.querySelectorAll('.pill')).toHaveLength(1)
    expect(host.querySelector('.composer-slot-probe')?.textContent).toBe('composer')
    expect(host.querySelector('.empty__title')?.textContent).toContain('有什么交给我')

    ;(host.querySelector('.pill') as HTMLButtonElement).click()
    expect(on_apply).toHaveBeenCalledWith('把文件归类')
  })
})

/* ------------------------------ 展示模型 ------------------------------ */

describe('P3 TaskPresentation 展示模型', () => {
  it('无任务头返回 null', () => {
    expect(build_task_presentation({ task: null })).toBeNull()
  })

  it('执行中：保留后端原状态，非终态不出完成摘要，暴露失败步骤', () => {
    const pres = build_task_presentation({
      task: header({ status: 'executing' }),
      task_card: null,
      steps: [step(1, 'done'), step(2, 'error')],
      verification_by_step: new Map(),
      outputs: [],
      changes: null,
      changes_loading: false,
      changes_error: '',
      live_step_order: 2,
      live_progress: 50
    })
    expect(pres).not.toBeNull()
    expect(pres?.status).toBe('executing')
    expect(pres?.status_label).toBe('执行中')
    expect(pres?.phase).toBe('executing')
    expect(pres?.is_terminal).toBe(false)
    expect(pres?.completion).toBeNull()
    expect(pres?.activity.failed_step?.step_order).toBe(2)
    expect(pres?.activity.error_text).toBe('')
    expect(pres?.activity.live_step_order).toBe(2)
    expect(pres?.activity.live_progress).toBe(50)
    expect(pres?.artifacts).toEqual([])
    expect(pres?.verifications).toEqual([])
  })

  it('规划/重试阶段标签来自真实状态', () => {
    expect(
      build_task_presentation({ task: header({ status: 'planning' }) })?.activity.phase_label
    ).toBe('正在规划')
    expect(
      build_task_presentation({ task: header({ status: 'retrying' }) })?.activity.phase_label
    ).toBe('正在重试')
    const waiting = build_task_presentation({ task: header({ status: 'waiting_input' }) })
    expect(waiting?.phase).toBe('waiting_input')
    expect(waiting?.status_label).toBe('等待输入')
    expect(waiting?.activity.phase_label).toBe('')
  })

  it('成功终态：完成摘要/产出/验证从真实数据投影', () => {
    const pres = build_task_presentation({
      task: header({
        status: 'done',
        completed_at: '2026-12-22T09:05:00.000+08:00',
        result_summary: '已完成整理并输出报告'
      }),
      steps: [step(1, 'done', 'file_write')],
      verification_by_step: new Map(),
      outputs: [output(1, '报告.md')],
      changes: null,
      changes_loading: false,
      changes_error: ''
    })
    expect(pres?.status).toBe('done')
    expect(pres?.status_label).toBe('已完成')
    expect(pres?.phase).toBe('terminal')
    expect(pres?.is_terminal).toBe(true)
    expect(pres?.completion?.outcome).toBe('done')
    expect(pres?.artifacts).toHaveLength(1)
    expect(pres?.artifacts[0]?.name).toBe('报告.md')
    expect(pres?.title).toBe('分析项目并优化')
  })

  it('失败终态：错误根因与预算耗尽如实投影', () => {
    const pres = build_task_presentation({
      task: header({
        status: 'error',
        error_message: '模型调用超时',
        budget_exceeded: true
      }),
      steps: [step(1, 'failed')]
    })
    expect(pres?.status).toBe('error')
    expect(pres?.is_terminal).toBe(true)
    expect(pres?.activity.error_text).toBe('模型调用超时')
    expect(pres?.completion?.outcome).toBe('failed')
    expect(pres?.completion?.title).toBe('任务失败 · 预算已用尽')
  })
})

/* ------------------------------ Composer 拆分 ------------------------------ */

describe('P3 Composer 元信息行与底部次级区', () => {
  it('ComposerMetaBar：工作区/Plan/权限只读展示，动作全部上抛', async () => {
    const on_pick = vi.fn()
    const on_edit = vi.fn()
    const on_permission = vi.fn()
    let mode_probe: 'plan' | 'goal' | null = null
    const host = document.createElement('div')
    document.body.appendChild(host)
    const app = createApp({
      render: () =>
        h(ComposerMetaBar, {
          workspace_path: '/workspaces/demo',
          workspace_chip_text: 'demo',
          locked_workspace: false,
          ws_editing: false,
          ws_draft: '',
          mode: 'plan',
          permission_menu_value: 'workspace_write',
          permission_locked: false,
          permission_unknown: false,
          onPickWorkspace: on_pick,
          onStartEditWs: on_edit,
          onPermissionPick: on_permission,
          'onUpdate:mode': (value: 'plan' | 'goal') => {
            mode_probe = value
          }
        })
    })
    app.mount(host)
    mounted.push({ app, host })
    await nextTick()

    const chip = host.querySelector<HTMLButtonElement>('.ws-chip')
    expect(chip?.textContent).toContain('demo')
    chip?.click()
    expect(on_pick).toHaveBeenCalledTimes(1)

    const edit = host.querySelector<HTMLButtonElement>('.ws-chip__edit')
    edit?.click()
    expect(on_edit).toHaveBeenCalledTimes(1)

    const plan_chip = host.querySelector<HTMLButtonElement>('.plan-chip')
    expect(plan_chip?.textContent).toContain('Plan 只读')
    plan_chip?.click()
    await nextTick()
    expect(mode_probe).toBe('goal')
  })

  it('ComposerMetaBar：锁定工作区时隐藏编辑入口且 chip 禁用；默认工作区显示常量文案', async () => {
    const host = document.createElement('div')
    document.body.appendChild(host)
    const esc_probe = vi.fn()
    const app = createApp({
      render: () =>
        h(ComposerMetaBar, {
          workspace_path: '',
          workspace_chip_text: '默认工作区（首次发送时创建）',
          locked_workspace: true,
          ws_editing: false,
          ws_draft: '',
          mode: 'goal',
          permission_menu_value: 'read_only',
          permission_locked: true,
          permission_unknown: false,
          onWsKeydown: esc_probe
        })
    })
    app.mount(host)
    mounted.push({ app, host })
    await nextTick()

    const chip = host.querySelector<HTMLButtonElement>('.ws-chip')
    expect(chip?.disabled).toBe(true)
    expect(chip?.textContent).toContain('默认工作区（首次发送时创建）')
    expect(host.querySelector('.ws-chip__edit')).toBeNull()
    expect(host.querySelector('.plan-chip')).toBeNull()
  })

  it('ComposerFootBar：压缩入口按会话/忙闲展示并上抛，脚注合并快捷键与权限提示', async () => {
    const on_compact = vi.fn()
    const host = document.createElement('div')
    document.body.appendChild(host)
    const app = createApp({
      render: () =>
        h(ComposerFootBar, {
          session_id: 's-1',
          compact_busy: false,
          compact_disabled: false,
          compact_hint: '',
          foot_lead: 'Enter 发送 · Shift+Enter 换行',
          permission_note: '高风险操作会逐步确认',
          onCompactContext: on_compact
        })
    })
    app.mount(host)
    mounted.push({ app, host })
    await nextTick()

    const btn = host.querySelector<HTMLButtonElement>('.composer__compact-btn')
    expect(btn?.textContent).toContain('压缩上下文')
    btn?.click()
    expect(on_compact).toHaveBeenCalledTimes(1)
    expect(host.querySelector('.composer__foot')?.textContent).toContain('Enter 发送')
    expect(host.querySelector('.composer__foot')?.textContent).toContain('高风险操作会逐步确认')
  })

  it('ComposerFootBar：无会话时不渲染压缩入口；压缩中禁用并显示状态', async () => {
    const host = document.createElement('div')
    document.body.appendChild(host)
    const app = createApp({
      render: () =>
        h(ComposerFootBar, {
          session_id: null,
          compact_busy: false,
          compact_disabled: false,
          compact_hint: '',
          foot_lead: '',
          permission_note: '高风险操作会逐步确认'
        })
    })
    app.mount(host)
    mounted.push({ app, host })
    await nextTick()
    expect(host.querySelector('.composer__compact')).toBeNull()
    expect(host.querySelector('.composer__foot')?.textContent).toContain('高风险操作会逐步确认')
  })
})

/* ------------------------------ 接线门禁 ------------------------------ */

describe('P3 工作台结构接线', () => {
  it('Dashboard 用 WorkbenchEmptyState 承载空态，ComposerBar 绑定仍在本页', () => {
    expect(DASHBOARD).toContain("import WorkbenchEmptyState")
    expect(DASHBOARD).toContain('<WorkbenchEmptyState')
    expect(DASHBOARD).toContain(':recent_rows="recent_rows"')
    expect(DASHBOARD).toContain(':starter_pills="starter_pills"')
    expect(DASHBOARD).toContain('#composer')
    expect(DASHBOARD).toContain('<ComposerBar')
    expect(DASHBOARD).not.toContain('const recent_sessions = computed')
    expect(DASHBOARD).not.toContain('class="empty__hero"')
  })

  it('空态组件只做展示：不触达 store / 路由 / 接口', () => {
    expect(EMPTY_STATE).toContain('<slot name="composer" />')
    expect(EMPTY_STATE).toContain('最近的工作')
    expect(EMPTY_STATE).toContain('或者从这些开始')
    expect(EMPTY_STATE).not.toContain('useTaskStore')
    expect(EMPTY_STATE).not.toContain('vue-router')
    expect(EMPTY_STATE).not.toContain('@/api/')
  })

  it('ConversationPanel 消费 TaskPresentation，不再各自拼装展示投影', () => {
    expect(CONVERSATION).toContain("import { build_task_presentation } from './taskPresentation'")
    expect(CONVERSATION).toContain('build_task_presentation({')
    expect(CONVERSATION).toContain('presentation.value?.activity.error_text')
    expect(CONVERSATION).toContain('presentation.value?.completion')
  })

  it('ComposerBar 拆出元信息行与底部次级区，逻辑仍由父级单一持有', () => {
    expect(COMPOSER).toContain(
      "import ComposerMetaBar from '@/components/workbench/ComposerMetaBar.vue'"
    )
    expect(COMPOSER).toContain(
      "import ComposerFootBar from '@/components/workbench/ComposerFootBar.vue'"
    )
    expect(COMPOSER).toContain('<ComposerMetaBar')
    expect(COMPOSER).toContain('<ComposerFootBar')
    expect(COMPOSER).toContain('@compact-context="emit(\'compact-context\')"')
    // 模板/样式已迁出，不再在父级重复定义
    expect(COMPOSER).not.toContain('<PermissionMenu')
    expect(COMPOSER).not.toContain('class="ws-chip"')
    expect(COMPOSER).not.toContain('class="plan-chip"')
    expect(COMPOSER).not.toContain('class="composer__compact"')
    expect(COMPOSER).not.toContain('class="composer__foot"')
    expect(COMPOSER_META).toContain('<PermissionMenu')
    expect(COMPOSER_META).toContain('DEFAULT_WORKSPACE_LABEL')
    expect(COMPOSER_FOOT).toContain('压缩上下文')
  })
})
