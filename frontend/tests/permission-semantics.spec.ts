// @vitest-environment happy-dom
/**
 * P0 权限语义收敛门禁：
 *   1. 纯函数：默认 workspace_write / danger 确认取消与确认 / 队列清洗；
 *   2. 队列快照：入队固化非危险权限、flush 不读草稿、撤回恢复非危险、旧数据降级；
 *   3. 组件：PermissionMenu 评审图格式与只读锁定；
 *   4. 接线：Dashboard 重置草稿/队列快照/只读展示、ComposerBar 菜单与脚注、后端默认来源。
 */
import { readFileSync } from 'node:fs'
import { resolve } from 'node:path'
import { createApp, nextTick } from 'vue'
import { afterEach, describe, expect, it, vi } from 'vitest'
import PermissionMenu from '@/components/workbench/PermissionMenu.vue'
import {
  apply_permission_choice,
  DEFAULT_NEW_TASK_PERMISSION,
  DANGER_CONFIRM_MESSAGE,
  DANGER_CONFIRM_TITLE,
  permission_label,
  sanitize_queue_permission
} from '@/utils/permission'
import {
  empty_composer_draft,
  make_queue_item,
  mergeIntoComposer,
  restore_from_persisted,
  serialize_queue_state,
  empty_queue_state,
  reduceQueueEvent,
  type QueuePayload
} from '@/stores/messageQueue'

const ROOT = process.cwd()
const DASHBOARD = readFileSync(resolve(ROOT, 'src/views/Dashboard.vue'), 'utf8')
const COMPOSER = readFileSync(resolve(ROOT, 'src/components/workbench/ComposerBar.vue'), 'utf8')
const COMPOSER_META = readFileSync(
  resolve(ROOT, 'src/components/workbench/ComposerMetaBar.vue'),
  'utf8'
)
const PERMISSION_MENU = readFileSync(
  resolve(ROOT, 'src/components/workbench/PermissionMenu.vue'),
  'utf8'
)
const QUEUE_BAR = readFileSync(resolve(ROOT, 'src/components/workbench/QueueBar.vue'), 'utf8')
const JAVA_SESSION = readFileSync(
  resolve(
    ROOT,
    '../backend-java/src/main/java/com/verbot/session/service/SessionMessageServiceImpl.java'
  ),
  'utf8'
)

function payload(over: Partial<QueuePayload> = {}): QueuePayload {
  return {
    text: '排队消息',
    attachments: [],
    mentions: [],
    workspace: '',
    model: 'agent:1',
    mode: 'goal',
    permission: 'default',
    ...over
  }
}

/* ------------------------------ 纯函数 ------------------------------ */

describe('权限语义纯函数', () => {
  it('新任务默认 workspace_write', () => {
    expect(DEFAULT_NEW_TASK_PERMISSION).toBe('workspace_write')
    expect(permission_label('workspace_write')).toBe('手动审批')
    expect(permission_label('auto')).toBe('自动审批')
    expect(permission_label('danger_full_access')).toBe('完全访问')
    expect(permission_label('read_only')).toBe('只读')
  })

  it('队列权限清洗：只保留非危险权限，danger/缺失一律降级 workspace_write', () => {
    expect(sanitize_queue_permission('auto')).toBe('auto')
    expect(sanitize_queue_permission('read_only')).toBe('read_only')
    expect(sanitize_queue_permission('workspace_write')).toBe('workspace_write')
    expect(sanitize_queue_permission('danger_full_access')).toBe('workspace_write')
    expect(sanitize_queue_permission(undefined)).toBe('workspace_write')
    expect(sanitize_queue_permission('root')).toBe('workspace_write')
  })

  it('完全访问确认：取消保持原权限；确认才切换到 danger；普通权限无需确认', async () => {
    const cancel = vi.fn().mockRejectedValue(new Error('cancel'))
    await expect(
      apply_permission_choice('workspace_write', 'danger_full_access', cancel)
    ).resolves.toBe('workspace_write')
    expect(cancel).toHaveBeenCalledWith(DANGER_CONFIRM_MESSAGE, DANGER_CONFIRM_TITLE)

    const confirm = vi.fn().mockResolvedValue('confirm')
    await expect(
      apply_permission_choice('workspace_write', 'danger_full_access', confirm)
    ).resolves.toBe('danger_full_access')

    const no_confirm = vi.fn()
    await expect(apply_permission_choice('workspace_write', 'auto', no_confirm)).resolves.toBe(
      'auto'
    )
    expect(no_confirm).not.toHaveBeenCalled()
  })
})

/* ------------------------------ 队列快照 ------------------------------ */

describe('队列项权限快照', () => {
  it('入队固化非危险权限；danger 不进入队列快照', () => {
    const auto = make_queue_item(payload({ permission_mode: 'auto' }), {
      queueId: 'q-auto',
      clientMessageId: 'cm-auto',
      seq: 1
    })
    expect(auto.payload.permission_mode).toBe('auto')

    const danger = make_queue_item(
      payload({ permission_mode: 'danger_full_access' as never }),
      { queueId: 'q-danger', clientMessageId: 'cm-danger', seq: 2 }
    )
    expect(danger.payload.permission_mode).toBe('workspace_write')

    const legacy = make_queue_item(payload(), {
      queueId: 'q-legacy',
      clientMessageId: 'cm-legacy',
      seq: 3
    })
    expect(legacy.payload.permission_mode).toBe('workspace_write')
  })

  it('持久化往返保留快照；旧数据缺失权限快照恢复为 workspace_write', () => {
    let state = empty_queue_state()
    state = reduceQueueEvent(state, {
      type: 'ENQUEUE',
      item: make_queue_item(payload({ permission_mode: 'auto' }), {
        queueId: 'q-1',
        clientMessageId: 'cm-1',
        seq: 1
      })
    })
    const persisted = serialize_queue_state(state)
    expect(persisted.items[0]?.payload.permission_mode).toBe('auto')

    const restored = restore_from_persisted({
      schema: 1,
      nextSeq: 1,
      items: [
        {
          queueId: 'q-old',
          clientMessageId: 'cm-old',
          version: 1,
          seq: 1,
          status: 'queued',
          payload: { ...payload(), permission_mode: 'danger_full_access' }
        }
      ]
    })
    expect(restored.items.get('q-old')?.payload.permission_mode).toBe('workspace_write')
  })

  it('撤回恢复只恢复非危险权限快照，不恢复 danger', () => {
    const item = make_queue_item(payload({ permission_mode: 'auto' }), {
      queueId: 'q-r',
      clientMessageId: 'cm-r',
      seq: 1
    })
    const merged = mergeIntoComposer(empty_composer_draft(), [item])
    expect(merged.meta.permission_mode).toBe('auto')

    const legacy_danger = make_queue_item(
      payload({ permission_mode: 'danger_full_access' as never }),
      { queueId: 'q-d', clientMessageId: 'cm-d', seq: 1 }
    )
    const merged_danger = mergeIntoComposer(empty_composer_draft(), [legacy_danger])
    expect(merged_danger.meta.permission_mode).toBe('workspace_write')
  })
})

/* ------------------------------ PermissionMenu ------------------------------ */

const mounted: { app: ReturnType<typeof createApp>; host: HTMLElement }[] = []

afterEach(() => {
  for (const entry of mounted.splice(0)) {
    entry.app.unmount()
    entry.host.remove()
  }
  document.body.innerHTML = ''
})

function mount_menu(
  props: { modelValue?: string; locked?: boolean; unknown?: boolean } = {},
  onSelect?: (value: string) => void
): HTMLElement {
  const host = document.createElement('div')
  document.body.appendChild(host)
  const app = createApp(PermissionMenu, {
    modelValue: props.modelValue ?? 'workspace_write',
    locked: props.locked ?? false,
    unknown: props.unknown ?? false,
    onSelect
  })
  app.mount(host)
  mounted.push({ app, host })
  return host
}

describe('PermissionMenu（评审图格式）', () => {
  it('触发器显示「本次任务 · 手动审批」，展开后展示标题/了解更多/四项带说明的选项', async () => {
    const on_select = vi.fn()
    const host = mount_menu({}, on_select)
    const trigger = host.querySelector<HTMLButtonElement>('.perm-trigger')
    expect(trigger?.textContent).toContain('本次任务 · 手动审批')
    trigger?.click()
    await nextTick()

    // 浮层 Teleport 到 body：避免祖先动画/包含块让 fixed 定位偏移到右上角
    expect(host.querySelector('.perm-pop')).toBeNull()
    const pop = document.body.querySelector('.perm-pop')
    expect(pop).not.toBeNull()
    expect(pop?.textContent).toContain('如何批准 Agent 的操作？')
    expect(pop?.textContent).toContain('了解更多')
    const options = Array.from(document.body.querySelectorAll<HTMLButtonElement>('.perm-opt'))
    expect(options.map((el) => el.querySelector('.perm-opt__title')?.textContent)).toEqual([
      '手动审批',
      '自动审批',
      '完全访问',
      '只读'
    ])
    expect(options[0]?.textContent).toContain('重要操作由你确认')
    expect(options[1]?.textContent).toContain('由 AI 审核，必要时再询问你')
    expect(options[2]?.classList.contains('is-danger')).toBe(true)
    expect(options[2]?.textContent).toContain('不经审批，直接在本机运行')
    expect(options[0]?.getAttribute('aria-checked')).toBe('true')

    options[1]?.click()
    await nextTick()
    expect(on_select).toHaveBeenCalledWith('auto')
    expect(trigger?.getAttribute('aria-expanded')).toBe('false')
  })

  it('运行中 locked：只读展示「当前任务 · …」，禁用触发器且不弹菜单', async () => {
    const host = mount_menu({ modelValue: 'danger_full_access', locked: true })
    const trigger = host.querySelector<HTMLButtonElement>('.perm-trigger')
    expect(trigger?.disabled).toBe(true)
    expect(trigger?.textContent).toContain('当前任务 · 完全访问')
    expect(trigger?.getAttribute('title')).toContain('运行中不可修改')
    trigger?.click()
    await nextTick()
    expect(host.querySelector('.perm-pop')).toBeNull()
    expect(document.body.querySelector('.perm-pop')).toBeNull()
  })

  it('旧任务未记录权限：只读显示「当前任务 · 未记录」', () => {
    const host = mount_menu({ modelValue: 'workspace_write', locked: true, unknown: true })
    expect(host.querySelector('.perm-trigger')?.textContent).toContain('当前任务 · 未记录')
  })
})

/* ------------------------------ 源码门禁 ------------------------------ */

describe('P0 权限接线门禁', () => {
  it('Dashboard：草稿重置、打开会话/选任务不继承旧权限、删除 apply_task_composer_settings', () => {
    expect(DASHBOARD).toContain('function reset_permission_draft()')
    expect(DASHBOARD).toContain('composer_permission = ref<PermissionMode>(DEFAULT_NEW_TASK_PERMISSION)')
    expect(DASHBOARD).not.toContain('apply_task_composer_settings')
    const start_new = DASHBOARD.slice(
      DASHBOARD.indexOf('function start_new_task()'),
      DASHBOARD.indexOf('function start_new_task()') + 600
    )
    expect(start_new).toContain('reset_permission_draft()')
    const open_session = DASHBOARD.slice(
      DASHBOARD.indexOf('async function open_session_route('),
      DASHBOARD.indexOf('async function open_session_route(') + 400
    )
    expect(open_session).toContain('reset_permission_draft()')
    const select_task = DASHBOARD.slice(
      DASHBOARD.indexOf('async function select_task('),
      DASHBOARD.indexOf('async function select_task(') + 400
    )
    expect(select_task).toContain('reset_permission_draft()')
  })

  it('Dashboard：只读展示当前任务真实权限，输入条收到锁定与当前权限 prop', () => {
    expect(DASHBOARD).toContain('const active_task_permission = computed<PermissionMode | null>')
    expect(DASHBOARD).toContain('const permission_locked = computed(')
    expect(DASHBOARD).toContain(':current_permission_mode="active_task_permission"')
    expect(DASHBOARD).toContain(':permission_locked="permission_locked"')
    expect(DASHBOARD).toContain('waiting_input')
  })

  it('Dashboard：入队固化非危险快照、flush 只读快照、撤回不恢复 danger', () => {
    expect(DASHBOARD).toContain('permission_mode: sanitize_queue_permission(composer_permission.value)')
    expect(DASHBOARD).toContain('permission_mode: sanitize_queue_permission(payload.permission_mode)')
    expect(DASHBOARD).toContain('完全访问不随队列继承')
    expect(DASHBOARD).toContain(
      'composer_permission.value = sanitize_queue_permission(merged.meta.permission_mode)'
    )
  })

  it('ComposerBar：使用评审图菜单、确认走 apply_permission_choice、脚注随权限变化', () => {
    // P3 拆分：菜单模板位于 ComposerMetaBar，权限确认逻辑与脚注仍归 ComposerBar
    expect(COMPOSER).toContain(
      "import ComposerMetaBar from '@/components/workbench/ComposerMetaBar.vue'"
    )
    expect(COMPOSER).toContain('<ComposerMetaBar')
    expect(COMPOSER).toContain('@permission-pick="on_permission_pick"')
    expect(COMPOSER_META).toContain(
      "import PermissionMenu from '@/components/workbench/PermissionMenu.vue'"
    )
    expect(COMPOSER_META).toContain('<PermissionMenu')
    expect(COMPOSER_META).toContain('@select="on_permission_select"')
    // 浮层必须 Teleport 到 body，fixed 定位才以视口为基准（否则会受祖先动画包含块影响）
    expect(PERMISSION_MENU).toContain('<Teleport to="body">')
    expect(PERMISSION_MENU).toContain('pop_ref.value?.contains(event.target)')
    expect(COMPOSER).not.toContain('class="perm-pick"')
    expect(COMPOSER_META).not.toContain('class="perm-pick"')
    expect(COMPOSER).toContain('apply_permission_choice(')
    expect(COMPOSER).toContain('permission_note')
    expect(COMPOSER).toContain('当前任务权限运行中不可修改')
    expect(COMPOSER).toContain('完全访问仅本次任务生效')
    expect(PERMISSION_MENU).toContain('如何批准 Agent 的操作？')
    expect(PERMISSION_MENU).toContain('本次任务 ·')
    expect(PERMISSION_MENU).toContain('当前任务 ·')
  })

  it('QueueBar：每项展示固化的非危险权限标签', () => {
    expect(QUEUE_BAR).toContain('item_permission_label(item)')
    expect(QUEUE_BAR).toContain('se-queue-bar__perm')
    expect(QUEUE_BAR).toContain('完全访问不随队列继承')
  })

  it('Java SessionMessageService：新任务默认 workspace_write，等待输入忽略请求权限', () => {
    expect(JAVA_SESSION).toContain('DEFAULT_NEW_TASK_PERMISSION = "workspace_write"')
    expect(JAVA_SESSION).toContain('resolveNewTaskPermissionMode(request)')
    expect(JAVA_SESSION).toContain('请求里的 permission_mode 被忽略')
  })
})
