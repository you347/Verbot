/**
 * 本文件用途：G3 Wave3 集成接线源码门禁（readFileSync + regex，不 import .vue）。
 * 覆盖：Dashboard 的 clarify/outbox/steer 接线、ConversationPanel 的 clarify 最新卡与 steered 徽标、
 *       Python 内部路由（/clarify /steer）、orchestrator 的 clarify 节点 / steer 边界注入 / run 释放钩子。
 * 说明：真后端 E2E 与真壳验收由主控在 G3 跑；本文件只锁接线结构，不冒充运行时证据。
 */
import { existsSync, readFileSync } from 'node:fs'
import { describe, expect, it } from 'vitest'

const DASH = readFileSync(new URL('../src/views/Dashboard.vue', import.meta.url), 'utf8')
const PANEL = readFileSync(
  new URL('../src/components/workbench/ConversationPanel.vue', import.meta.url),
  'utf8'
)
// 2026-12-21：internal.py 物理拆分为路由包 app/routers/internal/*.py，门禁合并读取全部子模块。
const INTERNAL_PY = ['common.py', 'tasks.py', 'orchestration.py', 'memory.py', 'ops.py']
  .map((name) =>
    readFileSync(new URL(`../../ai-python/app/routers/internal/${name}`, import.meta.url), 'utf8')
  )
  .join('\n')
const SCHEMAS_PY = readFileSync(
  new URL('../../ai-python/app/schemas/internal.py', import.meta.url),
  'utf8'
)
// 图构建与条件路由已拆到 orch_graph.py，续跑/steer 边界已拆到 orch_recovery.py / orch_loop.py；
// 接线门禁同时读 facade 与拆分后的图/恢复/循环模块（拆分模块按存在性读取，兼容未拆分版本）。
const ORCH = ['orchestrator.py', 'orch_graph.py', 'orch_recovery.py', 'orch_loop.py']
  .map((name) => {
    const file = new URL(`../../ai-python/app/core/${name}`, import.meta.url)
    return existsSync(file) ? readFileSync(file, 'utf8') : ''
  })
  .join('\n')

describe('G3 接线 · Dashboard', () => {
  it('clarify：metadata.clarify 入 slice + 作废态灰禁 + 任务卡插槽转发', () => {
    expect(DASH).toContain('clarify_store.applyClarify(clarify, m.task_id)')
    expect(DASH).toContain('clarify_store.supersedeClarify(entry.cardId)')
    expect(DASH).toContain('<template #task-clarify="{ clarify, card, task }">')
    // 时间线只显示状态条（variant=status）；交互面板上移到输入框上方
    expect(DASH).toMatch(
      /<ClarifyCard :clarify="clarify" :card="card" :task="task" variant="status" \/>/
    )
  })

  it('outbox：运行中入队（不再拦截）+ 40001 兜底入队 + 队列挂载', () => {
    expect(DASH).toContain('enqueue_outbox(text)')
    expect(DASH).not.toContain(':send_blocked="composer_send_blocked"')
    expect(DASH).toContain(':run_active="queue_run_active"')
    expect(DASH).toContain('@restore-draft="on_queue_restore"')
    expect(DASH).toContain('@resume-flush="flush_outbox"')
    expect(DASH).toContain('发送将加入队列')
  })

  it('steer：composer 键盘 hookup + APPLIED 感知 + run 结束降级', () => {
    expect(DASH).toContain('@keydown.capture="on_composer_keydown"')
    expect(DASH).toContain('function on_composer_keydown')
    expect(DASH).toContain('steer_bridge.on_run_end(id)')
    expect(DASH).toContain('steer_bridge.on_conversation_message(meta)')
    expect(DASH).toContain('seen_steered')
  })

  it('运行中真源 = 当前任务实时状态（会话列表项滞后不作为唯一判据）', () => {
    expect(DASH).toContain(
      'const run_active = computed(() => SESSION_BLOCKING.includes(session_run_status.value))'
    )
    expect(DASH).toContain('const queue_run_active = computed(() => run_active.value)')
    expect(DASH).toContain('task_store.current_task?.id ?? session_latest.value?.id ?? null')
    expect(DASH).toContain('if (run_active.value) {')
  })

  it('flush / 撤回：CAS version 发送 + 全元数据合并回 composer', () => {
    expect(DASH).toContain('queue_store.mark_sent(item.queueId, item.version)')
    expect(DASH).toContain('queue_store.flush_plan()[0]')
    expect(DASH).toContain('mergeIntoComposer(current, [item])')
  })
})

describe('G3 接线 · ConversationPanel', () => {
  it('clarify 取该任务最新一条（同任务多轮澄清不显示旧卡）', () => {
    expect(PANEL).toContain('if (m.task_id != null && meta?.clarify != null) {')
    expect(PANEL).not.toContain('!map.has(m.task_id)')
  })

  it('steered user 消息渲染「已插话·第N步」徽标', () => {
    expect(PANEL).toContain('data-se-steered-badge')
    expect(PANEL).toContain('steered_badge_text(')
    expect(PANEL).toContain('v-if="m.metadata?.steered"')
  })
})

describe('G3 接线 · Python 内部接口', () => {
  it('schema 定义 TaskClarifyRequest / TaskSteerRequest（snake_case）', () => {
    expect(SCHEMAS_PY).toContain('class TaskClarifyRequest(BaseModel)')
    expect(SCHEMAS_PY).toContain('class TaskSteerRequest(BaseModel)')
    expect(SCHEMAS_PY).toContain('resume_token: str = Field(')
    expect(SCHEMAS_PY).toContain('client_message_id: str = Field(')
  })

  it('路由 /tasks/{id}/clarify 与 /tasks/{id}/steer', () => {
    expect(INTERNAL_PY).toContain('"/tasks/{task_id}/clarify"')
    expect(INTERNAL_PY).toContain('"/tasks/{task_id}/steer"')
    expect(INTERNAL_PY).toContain('clarify.resume_clarify(')
    expect(INTERNAL_PY).toContain('steer.submit_steer(')
    expect(INTERNAL_PY).toContain('schedule_resume=orchestrator.schedule_clarify_resume')
  })
})

describe('G3 接线 · orchestrator', () => {
  it('clarify 节点入图（plan/goal 都过评估；判据经部署配置注入，默认空=直通）', () => {
    expect(ORCH).toContain('from app.core.clarify import clarify_node')
    expect(ORCH).toContain('graph.add_node("clarify", clarify_node)')
    expect(ORCH).toContain('graph.add_edge("plan", "clarify")')
    expect(ORCH).toContain('"execute": "clarify"')
    expect(ORCH).toContain('def _load_clarify_criteria(')
    expect(ORCH).toMatch(/"clarify_criteria":\s*(?:_o\(\)\.)?_load_clarify_criteria\(\),/)
  })

  it('clarify 续跑复用 mandate 守卫 + run 心跳（方案 A）', () => {
    expect(ORCH).toContain('async def resume_task_graph_for_clarify(')
    expect(ORCH).toContain('def schedule_clarify_resume(')
    expect(ORCH).toContain('def _is_clarify_interrupt(')
  })

  it('steer 边界注入（非 mid-token）+ 临界区 + run 释放点 end_run + APPLIED 落库', () => {
    expect(ORCH).toContain('steer.inject_at_boundary(state, step_order=max(1, step_order))')
    expect(ORCH).toContain('async with steer.critical_section(int(task_id)):')
    expect(ORCH).toContain('await steer.ensure_run(ctx.task_id, run_id=ctx.run_id, session_id=ctx.session_id)')
    expect(ORCH).toContain('await steer.end_run(ctx.task_id)')
    expect(ORCH).toContain('steer.consume_replan_hint(int(task_id))')
    expect(ORCH).toContain('async def _persist_steered_messages(')
    expect(ORCH).toMatch(/await (?:_o\(\)\.)?_persist_steered_messages\(state, injected\)/)
    expect(ORCH).toContain('digest = hashlib.sha1(item.client_message_id.encode("utf-8")).hexdigest()[:16]')
    expect(ORCH).toContain('f"steer:{int(task_id)}:{digest}"[:36]')
    expect(ORCH).toContain('澄清挂起期间的会话输入按「其他补充」续跑')
    expect(ORCH).toContain('resume_clarify(')
  })
})