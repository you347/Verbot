/**
 * 本文件用途：SE-5 TaskDrawer 源码门禁（readFileSync + regex，不 import .vue）。
 * 依据：SE-5 卡动作 3 —— query ?task= 由 Dashboard 驱动；Esc 关闭；可 pin；
 *       steps/logs 懒加载（打开才拉，summary 态不预取）；overlay 不挤主布局宽度；层级 < scrim(79)。
 * 说明：query 路由本身在 Dashboard 接线（见 se5-wiring.spec.ts）；本文件钉抽屉自身契约。
 */
import { readFileSync } from 'node:fs'
import { describe, expect, it } from 'vitest'

const SOURCE = readFileSync(
  new URL('../src/components/workbench/TaskDrawer.vue', import.meta.url),
  'utf8'
)

describe('SE-5 TaskDrawer · 懒加载与关闭', () => {
  it('打开才拉：getTask 仅在 task_id watch 与动作后 refresh_detail 内调用（summary 态不预取）', () => {
    expect(SOURCE).toMatch(/import \{[\s\S]*?\bgetTask\b[\s\S]*?\} from '@\/api\/task'/)
    const watch_at = SOURCE.indexOf('watch(')
    expect(watch_at).toBeGreaterThan(-1)
    // 所有 getTask( 调用点都在 watch 之后（watch 内 + refresh_detail 内），setup 顶层无预取
    const call_sites = [...SOURCE.matchAll(/getTask\(/g)].map((m) => m.index ?? -1)
    expect(call_sites.length).toBeGreaterThanOrEqual(1)
    for (const at of call_sites) expect(at).toBeGreaterThan(watch_at)
    expect(SOURCE).toContain('{ immediate: true }')
    // 动作后刷新同样按 id 守卫：关闭态（id==null）不发请求
    expect(SOURCE).toContain('async function refresh_detail()')
  })

  it('task_id 为 null 时清空详情，不发请求', () => {
    expect(SOURCE).toContain('if (id == null) {')
    expect(SOURCE).toContain('detail.value = null')
  })

  it('Esc 关闭（且尊重 defaultPrevented）', () => {
    expect(SOURCE).toContain("event.key !== 'Escape'")
    expect(SOURCE).toContain('event.defaultPrevented')
    expect(SOURCE).toContain("emit('close')")
    expect(SOURCE).toContain("window.addEventListener('keydown', on_keydown)")
    expect(SOURCE).toContain("window.removeEventListener('keydown', on_keydown)")
  })

  it('可 pin（aria-pressed 切换）', () => {
    expect(SOURCE).toContain('const pinned = ref(false)')
    expect(SOURCE).toContain(':aria-pressed="pinned"')
    expect(SOURCE).toContain("'is-pinned': pinned")
  })
})

describe('SE-5 TaskDrawer · overlay 零位移与层级', () => {
  it('fixed overlay（右缘），不读写主布局宽度', () => {
    expect(SOURCE).toContain('position: fixed')
    expect(SOURCE).toContain('right: 0')
    expect(SOURCE).toContain('width: min(420px, 92vw)')
    expect(SOURCE).not.toContain('clientWidth')
    expect(SOURCE).not.toContain('scrollTop =')
    expect(SOURCE).not.toContain('.wb__center')
  })

  it('z-index < 79（不盖既有 scrim 与 PET 浮窗）', () => {
    const match = SOURCE.match(/z-index:\s*(\d+)/)
    expect(match).not.toBeNull()
    expect(Number(match?.[1])).toBeLessThan(79)
    expect(SOURCE).toContain('Teleport')
  })

  it('非模态：无全屏遮罩/backdrop', () => {
    expect(SOURCE).toContain('aria-modal="false"')
    expect(SOURCE).not.toContain('backdrop')
    expect(SOURCE).not.toContain('position: fixed;\n  inset: 0')
  })
})

describe('SE-5 TaskDrawer · 内容（真实字段，不造数据）', () => {
  it('steps 按 step_order 排序渲染，含 tool/status/duration；详情可展开参数/结果', () => {
    expect(SOURCE).toContain('sort((a, b) => a.step_order - b.step_order)')
    expect(SOURCE).toContain('v-for="step in steps"')
    expect(SOURCE).toContain('step.tool_used')
    expect(SOURCE).toContain('step.status')
    expect(SOURCE).toContain('fmt_duration(step.duration_ms)')
    expect(SOURCE).toContain('step.input_params')
    expect(SOURCE).toContain('step.output_result')
  })

  it('错误与结果只读接口字段（error_message / result_summary）', () => {
    expect(SOURCE).toContain('detail.error_message')
    expect(SOURCE).toContain('detail.result_summary')
  })
})

describe('SE-5 TaskDrawer · 能力保全（任务详情整页下线后独有动作迁入）', () => {
  it('拆解执行：superviseTask + 模态表单 + 至少 2 个完整子任务守卫', () => {
    expect(SOURCE).toMatch(/import \{[\s\S]*?\bsuperviseTask\b[\s\S]*?\} from '@\/api\/task'/)
    expect(SOURCE).toContain('async function handle_supervise()')
    expect(SOURCE).toContain('v-model="supervise_visible"')
    expect(SOURCE).toContain('v-if="can_supervise"')
    expect(SOURCE).toContain('至少填写 2 个完整的子任务')
    // 只有顶层任务可拆解（子任务不二次拆分）
    expect(SOURCE).toContain('detail.value.parent_task_id == null')
  })

  it('重试 / person/recovery 重新执行：复用 retryTask，按 stage 与终态判定', () => {
    expect(SOURCE).toMatch(/import \{[\s\S]*?\bretryTask\b[\s\S]*?\} from '@\/api\/task'/)
    expect(SOURCE).toContain('async function handle_rerun()')
    expect(SOURCE).toContain('v-if="can_retry || needs_recovery"')
    expect(SOURCE).toContain("task_stage.value === 'person/recovery'")
    expect(SOURCE).toContain("['error', 'cancelled', 'done'].includes(String(detail.value.status))")
  })

  it('等待输入 / person/answer 回复：submitTaskInput + 中文选字安全回车', () => {
    expect(SOURCE).toMatch(/import \{[\s\S]*?\bsubmitTaskInput\b[\s\S]*?\} from '@\/api\/task'/)
    expect(SOURCE).toContain('async function handle_reply()')
    expect(SOURCE).toContain('v-else-if="waiting_input || person_answer"')
    expect(SOURCE).toContain('@compositionend="ime.on_composition_end"')
    expect(SOURCE).toContain('ime.is_ime_busy(event)')
    expect(SOURCE).toContain("submitTaskInput(task.id, { content, input_type: 'text' }, { silent: true })")
  })

  it('token 预算 + 预算叫停下一步：直接读 budget_exceeded，不靠 status 推断', () => {
    expect(SOURCE).toContain('const budget_stopped = computed(() => detail.value?.budget_exceeded === true)')
    expect(SOURCE).toContain('v-if="detail.token_budget"')
    expect(SOURCE).toContain('v-if="budget_stopped"')
    expect(SOURCE).toContain("router.push('/usage')")
  })

  it('stage 徽标用既有 stageGroup/stageLabel（不新造口径）', () => {
    expect(SOURCE).toMatch(/import \{[\s\S]*?\bstageGroup\b[\s\S]*?\} from '@\/api\/task'/)
    expect(SOURCE).toContain('stageLabel(task_stage)')
    expect(SOURCE).toContain('se-drawer__stage--${stageGroup(task_stage)}')
  })
})