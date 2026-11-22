/**
 * 本文件用途：WB-7A Stage A 自动拆解前端门禁（readFileSync + regex，不 import .vue）。
 * 依据：WB-7A 卡 §5 —— 「自动拆解」按钮仅 can_supervise 显示；点击 loading 调 decompose；
 *       成功复用拆解弹窗预填 Agent/描述并展示 depends_on/理由；失败/超时明确提示并回退手工；
 *       只有「开始并行执行」才调 superviseTask（decompose 零副作用、不改任务状态）。
 * 说明：本文件是静态门禁 + 类型门禁，不是浏览器/真壳证据；真 LLM E2E 由主控执行。
 */
import { readFileSync } from 'node:fs'
import { describe, expect, it } from 'vitest'
import type {
  TaskDecomposeData,
  TaskDecomposeRequest,
  TaskDecomposeSubtask
} from '@/api/task'

const DRAWER = readFileSync(
  new URL('../src/components/workbench/TaskDrawer.vue', import.meta.url),
  'utf8'
)

const API = readFileSync(new URL('../src/api/task.ts', import.meta.url), 'utf8')

/** 截取两个锚点之间的源码，便于断言「某个函数体内调了什么」。 */
function between(start: string, end: string): string {
  const from = DRAWER.indexOf(start)
  const to = DRAWER.indexOf(end)
  expect(from).toBeGreaterThan(-1)
  expect(to).toBeGreaterThan(from)
  return DRAWER.slice(from, to)
}

const decompose_body = between('async function handle_decompose()', 'function go_usage()')
const supervise_body = between('async function handle_supervise()', '/* 自动拆解 · Stage A')
const open_supervise_body = between('function open_supervise()', 'function add_supervise_row()')
const handle_supervise_body = between('async function handle_supervise()', '/* 自动拆解 · Stage A')

describe('WB-7A api/task.ts · decomposeTask', () => {
  it('新增类型与调用：POST /api/v1/tasks/{id}/decompose，默认 silent + 40s 超时', () => {
    expect(API).toContain('export interface TaskDecomposeRequest')
    expect(API).toContain('export interface TaskDecomposeSubtask')
    expect(API).toContain('export interface TaskDecomposeData')
    expect(API).toContain('export function decomposeTask(')
    expect(API).toContain('`/api/v1/tasks/${task_id}/decompose`')
    expect(API).toContain('DECOMPOSE_TIMEOUT_MS = 40000')
    expect(API).toMatch(/options: RequestOptions = \{ silent: true \}/)
  })

  it('类型契约：max_subtasks/instruction、agent_id/description/depends_on/reason', () => {
    const request: TaskDecomposeRequest = { max_subtasks: 3, instruction: '优先只读' }
    const subtask: TaskDecomposeSubtask = {
      agent_id: 7,
      description: '审查接口命名',
      depends_on: [0],
      reason: '只读审查'
    }
    const data: TaskDecomposeData = { subtasks: [subtask] }
    expect(request.max_subtasks).toBe(3)
    expect(data.subtasks[0].depends_on).toEqual([0])
  })
})

describe('WB-7A TaskDrawer · 自动拆解按钮与 loading', () => {
  it('仅 can_supervise 显示，保留手工「拆解执行」', () => {
    const marker = DRAWER.indexOf('data-wb7a-decompose')
    const auto_start = DRAWER.lastIndexOf('<button', marker)
    const auto_button = DRAWER.slice(auto_start, DRAWER.indexOf('</button>', marker))
    expect(DRAWER).toContain('>拆解执行</button>')
    expect(auto_button).toContain('自动拆解中…')
    expect(auto_button).toContain("'自动拆解'")
    // 两个按钮同一个 can_supervise 守卫
    expect(DRAWER.match(/v-if="can_supervise"/g)?.length).toBe(2)
    expect(auto_button).toContain(':disabled="decompose_loading"')
  })

  it('点击 loading：一次点击一次 decompose 调用，调用参数为默认上限 3', () => {
    expect(DRAWER).toContain('const decompose_loading = ref(false)')
    expect(DRAWER).toContain('自动拆解中…')
    expect(decompose_body).toContain('decompose_loading.value = true')
    expect(decompose_body).toContain('await decomposeTask(task.id, { max_subtasks: 3 })')
    expect(decompose_body.match(/decomposeTask\(/g)?.length).toBe(1)
    expect(decompose_body).toContain('decompose_loading.value = false')
  })
})

describe('WB-7A TaskDrawer · 成功预填与失败回退', () => {
  it('成功：复用拆解弹窗，预填 Agent/描述，展示 depends_on/理由摘要', () => {
    expect(DRAWER).toContain('v-model="supervise_visible"')
    expect(decompose_body).toContain('supervise_rows.value = usable')
    expect(decompose_body).toContain('supervise_visible.value = true')
    expect(decompose_body).toContain('agent_id: typeof item.agent_id')
    expect(decompose_body).toContain('description: String(item.description')
    expect(decompose_body).toContain('depends_on: Array.isArray(item.depends_on)')
    expect(decompose_body).toContain('reason: String(item.reason')
    expect(DRAWER).toContain('function depends_label(row: SuperviseRow)')
    expect(DRAWER).toContain('依赖：{{ depends_label(row) }}')
    expect(DRAWER).toContain('理由：{{ row.reason }}')
  })

  it('失败/超时：明确提示并回退手工填写（弹窗保留可编辑）', () => {
    expect(decompose_body).toContain('decompose_error.value = message')
    expect(decompose_body).toContain('已回退手工填写')
    expect(decompose_body).toContain('fallback_to_manual()')
    expect(DRAWER).toContain('function fallback_to_manual()')
    expect(DRAWER).toContain('[blank_supervise_row(), blank_supervise_row()]')
    expect(DRAWER).toContain('data-wb7a-decompose-error')
  })

  it('decompose 零副作用：不改任务状态（不调 refresh_detail）', () => {
    expect(decompose_body).not.toContain('refresh_detail')
  })
})

describe('WB-7A TaskDrawer · 确认才执行 + 手工路径回归', () => {
  it('只有 handle_supervise 调 superviseTask；decompose 不调', () => {
    expect(DRAWER.match(/superviseTask\(/g)?.length).toBe(1)
    expect(supervise_body).toContain('await superviseTask(parent.id, { subtasks })')
    expect(handle_supervise_body).toContain('superviseTask(')
    expect(decompose_body).not.toContain('superviseTask')
  })

  it('手工路径零回归：open_supervise 初始化 2 空行、保留至少 2 个子任务守卫', () => {
    expect(open_supervise_body).toContain(
      'supervise_rows.value = [blank_supervise_row(), blank_supervise_row()]'
    )
    expect(DRAWER).toContain('至少保留 2 个子任务')
    expect(DRAWER).toContain('至少填写 2 个完整的子任务（执行 Agent + 描述）')
    expect(handle_supervise_body).toContain('agent_id: row.agent_id as number')
    expect(handle_supervise_body).toContain('description: row.description.trim()')
  })
})

describe('WB-7A TaskDrawer · 依赖编辑与下发', () => {
  it('每行可编辑依赖，选项仅限前序子任务', () => {
    expect(DRAWER).toContain('v-model="row.depends_on"')
    expect(DRAWER).toContain('data-wb7a-depends')
    expect(DRAWER).toContain('v-for="prev in index"')
    expect(DRAWER).toContain(':value="prev - 1"')
  })

  it('确认时重映射并下发 depends_on；删除行时重排依赖下标', () => {
    expect(handle_supervise_body).toContain('collect_valid_rows()')
    expect(handle_supervise_body).toContain('remap_dependencies(row, index, index_map)')
    expect(handle_supervise_body).toContain('spec.depends_on = depends_on')
    expect(DRAWER).toContain('dep > index ? dep - 1 : dep')
    expect(decompose_body).toContain('remap_dependencies(row, index, index_map)')
  })

  it('自动拆解与手工过滤都只保留前序依赖（无环）', () => {
    expect(DRAWER).toContain('function remap_dependencies(')
    expect(DRAWER).toContain('dep < row_index')
    expect(DRAWER).toContain('dep is number')
  })
})