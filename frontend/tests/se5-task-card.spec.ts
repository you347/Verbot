/**
 * 本文件用途：SE-5 TaskCard 源码门禁（vitest 禁 import .vue → readFileSync + regex）。
 * 依据：SE-5 卡动作 2 / 动作 6；D58（superseded 保留不删、内容可展开）。
 * 断言：折叠单行字段、展开步骤、superseded 灰显+按钮 disabled+可展开、标题用 buildTurnIndex 清洗标题、
 *       按 cardId 只读自己的 card（无全列表渲染）、clarify 插槽扩展点、open-drawer 事件。
 * 本文件是静态门禁，不是浏览器/真壳证据。
 */
import { readFileSync } from 'node:fs'
import { describe, expect, it } from 'vitest'

const SOURCE = readFileSync(
  new URL('../src/components/workbench/TaskCard.vue', import.meta.url),
  'utf8'
)

describe('SE-5 TaskCard · 折叠/展开', () => {
  it('折叠态单行：状态点 + 标题 + 进度 + 耗时 + 箭头，head 是按钮且 aria-expanded', () => {
    expect(SOURCE).toContain('class="se-task-card__head"')
    expect(SOURCE).toContain(':aria-expanded="expanded"')
    expect(SOURCE).toContain('se-task-card__dot')
    expect(SOURCE).toContain('se-task-card__title')
    expect(SOURCE).toContain('progress_label')
    expect(SOURCE).toContain('elapsed_label')
    expect(SOURCE).toContain('se-task-card__arrow')
  })

  it('展开态原地长高（v-show，不是跳转/换页）并渲染 steps', () => {
    expect(SOURCE).toContain('v-show="expanded"')
    expect(SOURCE).toContain('data-se-task-card-body')
    expect(SOURCE).toContain('v-for="step in steps"')
    expect(SOURCE).not.toContain('RouterLink')
    expect(SOURCE).not.toContain('router.push')
  })
})

describe('SE-5 TaskCard · superseded（D58：保留不删 / 内容可展开）', () => {
  it('灰显 + 已作废 badge + 按钮 disabled', () => {
    expect(SOURCE).toContain("'is-superseded': superseded")
    expect(SOURCE).toContain('data-se-superseded-badge')
    expect(SOURCE).toContain('已作废')
    expect(SOURCE).toContain(':disabled="superseded"')
  })

  it('superseded 不影响展开（body 仍是 v-show，不是 v-if）', () => {
    expect(SOURCE).toContain('v-show="expanded"')
    expect(SOURCE).not.toContain('v-if="expanded"')
  })

  it('superseded 判定复用 D58 派生（status 或 supersededBy）', () => {
    expect(SOURCE).toContain('is_superseded(card.value)')
    expect(SOURCE).toContain('is_superseded_status(props.task?.status)')
  })
})

describe('SE-5 TaskCard · 标题与局部重渲', () => {
  it('标题 = 第 N 轮 · turn_title(buildTurnIndex 清洗) · 卡 title，不读用户原始首句', () => {
    expect(SOURCE).toContain('`第 ${props.round} 轮`')
    expect(SOURCE).toContain('props.turn_title')
    expect(SOURCE).not.toContain('props.messages')
    expect(SOURCE).not.toContain('m.content')
    expect(SOURCE).not.toContain('content')
  })

  it('只读自己的 cardId（无全列表 v-for / 无整仓遍历）', () => {
    expect(SOURCE).toContain('cards_store.get_card_for_task(props.task_id)')
    expect(SOURCE).toContain('card_id_of(task_id)')
    expect(SOURCE).not.toContain('v-for="card in')
    expect(SOURCE).not.toContain('cards.values()')
  })
})

describe('SE-5 TaskCard · 扩展点与事件', () => {
  it('clarify 插槽：metadata.clarify 由父级传入 clarify prop 时渲染（SE-6F 即插）', () => {
    expect(SOURCE).toContain('clarify?: Record<string, unknown> | null')
    expect(SOURCE).toContain('v-if="clarify && $slots.clarify"')
    expect(SOURCE).toContain('name="clarify"')
    expect(SOURCE).toContain('data-se-slot="clarify"')
    expect(SOURCE).toContain(':clarify="clarify"')
  })

  it('查看详情/完整堆栈 → open-drawer 事件（由父级开 query 抽屉）', () => {
    expect(SOURCE).toContain("'open-drawer': [task_id: number]")
    expect(SOURCE).toContain("emit('open-drawer', props.task_id)")
    expect(SOURCE).toContain('查看任务详情')
    expect(SOURCE).toContain('查看完整堆栈')
  })
})