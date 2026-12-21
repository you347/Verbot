// @vitest-environment happy-dom
/**
 * LA-13 前端门禁：编辑分组弹窗（ProjectFormDialog）与项目树入口。
 *
 * 覆盖：
 *   1. 仅改名：PATCH 只带 name，不带 folders/apply_to；
 *   2. 改文件夹：必须二选一，默认 new_sessions_only，可切 active_sessions；
 *   3. 文件夹集合未变化时不出现迁移范围选择；
 *   4. ProjectTree 行右侧独立「编辑分组」按钮（键盘可达）且菜单「编辑项目」共用同一弹窗；
 *   5. 「未归档」不可编辑（不渲染行右侧编辑按钮）。
 */
import { readFileSync } from 'node:fs'
import { resolve } from 'node:path'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { createApp, defineComponent, h, inject, nextTick, provide, reactive, type App } from 'vue'
import { createPinia, setActivePinia } from 'pinia'
import ProjectFormDialog from '@/components/shell/ProjectFormDialog.vue'
import type { ProjectItem } from '@/api/projects'

const mocks = vi.hoisted(() => ({
  createProject: vi.fn(),
  updateProject: vi.fn(),
  listProjects: vi.fn(async () => []),
  deleteProject: vi.fn(async () => null),
  message_success: vi.fn(),
  message_error: vi.fn()
}))

vi.mock('@/api/projects', () => ({
  createProject: mocks.createProject,
  updateProject: mocks.updateProject,
  listProjects: mocks.listProjects,
  deleteProject: mocks.deleteProject
}))

vi.mock('@/ui/message', () => ({
  ElMessage: {
    success: mocks.message_success,
    error: mocks.message_error,
    warning: vi.fn()
  }
}))

vi.mock('@/components/WorkspacePicker.vue', async () => {
  const { defineComponent: define, h: render } = await import('vue')
  return {
    default: define({
      name: 'WorkspacePickerStub',
      props: { modelValue: Boolean, initialPath: String },
      emits: ['update:modelValue', 'select'],
      setup(_props, { emit }) {
        return () =>
          render(
            'button',
            {
              'data-test': 'picker-select',
              onClick: () => emit('select', 'C:/third')
            },
            'pick-third'
          )
      }
    })
  }
})

const ElDialogStub = defineComponent({
  name: 'ElDialog',
  props: { modelValue: Boolean, title: String },
  emits: ['update:modelValue'],
  setup(props, { slots }) {
    return () =>
      props.modelValue
        ? h('div', { class: 'el-dialog' }, [
            h('h2', { class: 'el-dialog__title' }, props.title ?? ''),
            slots.default?.(),
            slots.footer?.()
          ])
        : null
  }
})

const ElInputStub = defineComponent({
  name: 'ElInput',
  props: { modelValue: String },
  emits: ['update:modelValue'],
  setup(props, { emit, slots }) {
    return () =>
      h('div', [
        slots.prefix?.(),
        h('input', {
          value: props.modelValue ?? '',
          onInput: (event: Event) =>
            emit('update:modelValue', (event.target as HTMLInputElement).value)
        })
      ])
  }
})

const ElButtonStub = defineComponent({
  name: 'ElButton',
  props: { disabled: Boolean, loading: Boolean, type: String },
  emits: ['click'],
  setup(props, { emit, slots }) {
    return () =>
      h(
        'button',
        {
          disabled: props.disabled,
          onClick: () => emit('click')
        },
        slots.default?.()
      )
  }
})

const RadioKey = Symbol('radio-group')
const ElRadioGroupStub = defineComponent({
  name: 'ElRadioGroup',
  props: { modelValue: String, disabled: Boolean },
  emits: ['update:modelValue'],
  setup(props, { emit, slots }) {
    const group = reactive({
      get value() {
        return props.modelValue
      },
      set(value: string) {
        emit('update:modelValue', value)
      }
    })
    provide(RadioKey, group)
    return () => h('div', { class: 'el-radio-group' }, slots.default?.())
  }
})

const ElRadioStub = defineComponent({
  name: 'ElRadio',
  props: { label: String },
  setup(props, { slots }) {
    const group = inject<{ value?: string; set: (v: string) => void } | null>(RadioKey, null)
    return () =>
      h('label', { class: 'el-radio' }, [
        h('input', {
          type: 'radio',
          checked: group?.value === props.label,
          onChange: () => group?.set(props.label ?? '')
        }),
        slots.default?.()
      ])
  }
})

function project(overrides: Partial<ProjectItem> = {}): ProjectItem {
  return {
    id: 11,
    name: '旧名',
    workspace_path: 'C:/primary',
    folders: [
      { path: 'C:/primary', primary: true },
      { path: 'C:/extra', primary: false }
    ],
    folders_version: 1,
    pinned: false,
    archived: false,
    is_inbox: false,
    session_count: 0,
    last_message_at: null,
    created_at: '',
    updated_at: '',
    ...overrides
  }
}

const apps: App[] = []

function mount_dialog(
  props: { modelValue: boolean; project?: ProjectItem | null },
  handlers: { saved?: (value: ProjectItem) => void } = {}
): HTMLElement {
  const host = document.createElement('div')
  document.body.appendChild(host)
  const app = createApp(ProjectFormDialog, {
    ...props,
    onSaved: handlers.saved
  })
  app.use(createPinia())
  app.component('ElDialog', ElDialogStub)
  app.component('ElInput', ElInputStub)
  app.component('ElButton', ElButtonStub)
  app.component('ElRadioGroup', ElRadioGroupStub)
  app.component('ElRadio', ElRadioStub)
  app.mount(host)
  apps.push(app)
  return host
}

async function flush(): Promise<void> {
  await nextTick()
  await Promise.resolve()
  await nextTick()
}

function find_button(root: HTMLElement, text: string): HTMLButtonElement {
  const found = Array.from(root.querySelectorAll('button')).find(
    (button) => button.textContent?.trim() === text
  )
  if (!found) throw new Error(`未找到按钮：${text}`)
  return found as HTMLButtonElement
}

function set_input_value(input: HTMLInputElement, value: string): void {
  input.value = value
  input.dispatchEvent(new Event('input'))
}

beforeEach(() => {
  setActivePinia(createPinia())
  mocks.createProject.mockReset()
  mocks.updateProject.mockReset()
  mocks.message_success.mockReset()
  mocks.message_error.mockReset()
})

afterEach(() => {
  for (const app of apps.splice(0)) app.unmount()
  document.body.innerHTML = ''
})

describe('LA-13 编辑分组弹窗', () => {
  it('仅改名：PATCH 只带 name，不触发 apply_to', async () => {
    const current = project()
    mocks.updateProject.mockResolvedValue({ ...current, name: '新名' })
    const saved: ProjectItem[] = []
    const host = mount_dialog(
      { modelValue: true, project: current },
      { saved: (value) => saved.push(value) }
    )
    await flush()
    expect(host.querySelector('.el-dialog__title')?.textContent).toBe('编辑分组')
    // 未改文件夹时不显示迁移范围
    expect(host.textContent).not.toContain('变更生效范围')

    const input = host.querySelector('input') as HTMLInputElement
    expect(input.value).toBe('旧名')
    set_input_value(input, '新名')
    await flush()
    find_button(host, '保存').click()
    await flush()

    expect(mocks.updateProject).toHaveBeenCalledTimes(1)
    expect(mocks.updateProject).toHaveBeenCalledWith(11, { name: '新名' })
    expect(saved).toHaveLength(1)
    expect(saved[0].name).toBe('新名')
  })

  it('改文件夹：出现迁移范围二选一，默认仅新建会话，可切 active_sessions', async () => {
    const current = project()
    const next_folders = [
      { path: 'C:/primary', primary: true },
      { path: 'C:/extra', primary: false },
      { path: 'C:/third', primary: false }
    ]
    mocks.updateProject.mockResolvedValue({
      ...current,
      folders: next_folders,
      folders_version: 2
    })
    const host = mount_dialog({ modelValue: true, project: current })
    await flush()

    ;(host.querySelector('[data-test="picker-select"]') as HTMLButtonElement).click()
    await flush()
    expect(host.textContent).toContain('变更生效范围')
    expect(host.textContent).toContain('仅新建会话')
    expect(host.textContent).toContain('同时迁移进行中的会话')
    const radios = Array.from(
      host.querySelectorAll('.el-radio input[type="radio"]')
    ) as HTMLInputElement[]
    expect(radios).toHaveLength(2)
    expect(radios[0].checked).toBe(true)

    // 切到 active_sessions
    radios[1].dispatchEvent(new Event('change'))
    await flush()
    find_button(host, '保存').click()
    await flush()

    expect(mocks.updateProject).toHaveBeenCalledTimes(1)
    expect(mocks.updateProject).toHaveBeenCalledWith(11, {
      folders: next_folders,
      apply_to: 'active_sessions'
    })
  })

  it('新建模式：标题与提交按钮为创建项目', async () => {
    const host = mount_dialog({ modelValue: true, project: null })
    await flush()
    expect(host.querySelector('.el-dialog__title')?.textContent).toBe('创建本地项目')
    expect(find_button(host, '创建项目')).toBeTruthy()
  })
})

describe('LA-13 项目树编辑入口', () => {
  it('行右侧独立编辑按钮（pencil / 编辑分组 / 键盘可达）且菜单编辑共用弹窗', () => {
    const source = readFileSync(
      resolve(process.cwd(), 'src/components/shell/ProjectTree.vue'),
      'utf8'
    )
    expect(source).toContain('class="pt__edit"')
    expect(source).toContain('title="编辑分组"')
    expect(source).toContain('aria-label="编辑分组"')
    expect(source).toContain('v-if="!group.project.is_inbox"')
    expect(source).toContain('@click.stop="open_project_edit(group.project)"')
    expect(source).toContain("if (action === 'edit') open_project_edit(project)")
    expect(source).toContain('@click="menu_action(\'edit\')"')
    expect(source).toContain('<ProjectFormDialog')
    expect(source).toContain('.pt__edit:focus-visible')
    // 旧的独立管理文件夹入口已合并到编辑分组弹窗
    expect(source).not.toContain('ProjectFoldersDialog')
    expect(source).not.toContain("menu_action('folders')")
  })
})
