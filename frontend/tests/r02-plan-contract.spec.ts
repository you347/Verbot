/**
 * 本文件用途：R-02 计划决策契约前端门禁（源码门禁 + Pinia store 行为）。
 * 依据：R-02 卡 §3.3 / V-6 / V-7；contracts/openapi/java-api.yaml#taskConfirmPlan；
 *       contracts/ws/events.md §5.5（plan_review + plan_hash/plan_version）与 §5.11（plan_updated）。
 * 说明：不 import .vue（沿用仓库既有 readFileSync 门禁风格）；store 用真实 Pinia 实例。
 */
import { readFileSync } from 'node:fs'
import { beforeEach, describe, expect, it } from 'vitest'
import { createPinia, setActivePinia } from 'pinia'
import { useTaskStore } from '@/stores/task'

const API_SOURCE = readFileSync(new URL('../src/api/task.ts', import.meta.url), 'utf8')
const WS_SOURCE = readFileSync(new URL('../src/ws/client.ts', import.meta.url), 'utf8')
const STORE_SOURCE = readFileSync(new URL('../src/stores/task.ts', import.meta.url), 'utf8')
const DIALOG_SOURCE = readFileSync(
  new URL('../src/components/PlanReviewDialog.vue', import.meta.url),
  'utf8'
)
const DRAWER_SOURCE = readFileSync(
  new URL('../src/components/workbench/TaskDrawer.vue', import.meta.url),
  'utf8'
)

describe('R-02 · api/task.ts 请求/详情字段', () => {
  it('TaskConfirmRequest 增加 decision/expected_plan_hash/instruction，保留 confirmed/modified_steps', () => {
    expect(API_SOURCE).toMatch(/export type TaskPlanDecision = 'approve' \| 'reject' \| 'edit'/)
    expect(API_SOURCE).toContain('decision?: TaskPlanDecision | null')
    expect(API_SOURCE).toContain('expected_plan_hash?: string | null')
    expect(API_SOURCE).toContain('instruction?: string | null')
    expect(API_SOURCE).toContain('confirmed: boolean')
    expect(API_SOURCE).toContain('modified_steps?: TaskPlanStep[] | null')
  })

  it('TaskDetail 返回 plan_hash/plan_version/plan_progress（progress 按实际状态）', () => {
    expect(API_SOURCE).toContain('plan_hash?: string | null')
    expect(API_SOURCE).toContain('plan_version?: number | null')
    expect(API_SOURCE).toContain('plan_progress?: TaskPlanProgress | null')
    expect(API_SOURCE).toContain("export type PlanStepProgressStatus = 'pending' | 'done' | 'skipped' | 'failed' | 'extra'")
    expect(API_SOURCE).toContain('percent: number')
  })

  it('PUT plan-steps 响应带 plan_hash/plan_version（保存后刷新 expected hash）', () => {
    expect(API_SOURCE).toContain('export interface TaskPlanStepsData')
    expect(API_SOURCE).toMatch(/plan_hash\?: string \| null[\s\S]*plan_version\?: number \| null/)
  })
})

describe('R-02 · WS 事件（契约只写 + 前端类型/dispatch）', () => {
  it('WsEventType 含 plan_updated；PlanReviewEventData 追加 plan_hash/plan_version', () => {
    expect(WS_SOURCE).toContain("| 'plan_updated'")
    expect(WS_SOURCE).toContain('export interface PlanUpdatedEventData')
    expect(WS_SOURCE).toMatch(/export interface PlanReviewEventData \{[\s\S]*plan_hash\?: string \| null[\s\S]*plan_version\?: number \| null/)
  })

  it('dispatch：plan_updated → applyPlanUpdated（未知事件仍走 default 忽略）', () => {
    expect(WS_SOURCE).toContain("case 'plan_updated':")
    expect(WS_SOURCE).toContain('applyPlanUpdated(envelope.data as PlanUpdatedEventData)')
  })

  it('恢复计划时带权威 plan_hash/plan_version（否则确认必被 plan_stale 拒绝）', () => {
    expect(WS_SOURCE).toContain('if (task.plan_hash) restored.plan_hash = task.plan_hash')
    expect(WS_SOURCE).toContain('restored.plan_version = task.plan_version')
  })
})

describe('R-02 · stores/task.ts', () => {
  beforeEach(() => {
    setActivePinia(createPinia())
  })

  it('plan_updated 事件整体替换计划并置「已更新」；plan_review/clear 清除提示', () => {
    const store = useTaskStore()
    store.applyPlanUpdated({
      task_id: 42,
      agent_id: 1,
      plan_hash: 'hash-v2',
      plan_version: 2,
      steps: [{ order: 1, description: '只读搜索', tool: 'file_search' }]
    })
    expect(store.plan_review?.plan_hash).toBe('hash-v2')
    expect(store.plan_review?.plan_version).toBe(2)
    expect(store.plan_updated).toBe(true)

    // 新一轮 plan_review（首次生成/重连恢复）不应显示「已更新」
    store.applyPlanReview({
      task_id: 42,
      agent_id: 1,
      plan_hash: 'hash-v3',
      plan_version: 3,
      steps: [{ order: 1, description: '新计划', tool: 'none' }]
    })
    expect(store.plan_updated).toBe(false)

    store.applyPlanUpdated({
      task_id: 42,
      agent_id: 1,
      plan_hash: 'hash-v4',
      plan_version: 4,
      steps: []
    })
    store.clearPlanReview()
    expect(store.plan_review).toBeNull()
    expect(store.plan_updated).toBe(false)
  })

  it('源码钉住：plan_updated 是独立提示信号，确认成功后清理', () => {
    expect(STORE_SOURCE).toContain('const plan_updated = ref(false)')
    expect(STORE_SOURCE).toContain('function applyPlanUpdated')
    expect(STORE_SOURCE).toMatch(/confirmPlan[\s\S]*plan_updated\.value = false/)
  })
})

describe('R-02 · PlanReviewDialog（三决策 + hash/version + 已更新提示 + 保留编辑）', () => {
  it('展示 plan_hash/plan_version 与「计划已更新，请重新确认」', () => {
    expect(DIALOG_SOURCE).toContain('data-r02-plan-version')
    expect(DIALOG_SOURCE).toContain('data-r02-plan-updated')
    expect(DIALOG_SOURCE).toContain('计划已更新，请重新确认')
    expect(DIALOG_SOURCE).toContain('plan_hash_short')
  })

  it('三按钮 approve/edit/reject 均走 submit_decision，并携带 expected_plan_hash', () => {
    expect(DIALOG_SOURCE).toContain("submit_decision('approve')")
    expect(DIALOG_SOURCE).toContain("submit_decision('edit')")
    expect(DIALOG_SOURCE).toContain("submit_decision('reject')")
    expect(DIALOG_SOURCE).toContain('expected_plan_hash: pending.plan_hash ?? null')
    expect(DIALOG_SOURCE).toContain('instruction: instruction.value.trim() || null')
    expect(DIALOG_SOURCE).toContain('拒绝计划')
  })

  it('保留编辑能力：保存只更新计划并用响应 hash/version 刷新待确认计划', () => {
    expect(DIALOG_SOURCE).toContain('function start_edit')
    expect(DIALOG_SOURCE).toContain('保存并确认')
    expect(DIALOG_SOURCE).toContain('plan_hash: data.plan_hash ?? pending.plan_hash ?? null')
    expect(DIALOG_SOURCE).toContain('plan_version: data.plan_version ?? pending.plan_version ?? null')
  })

  it('plan_updated 刷新同一任务（hash 变化）时重置草稿/编辑态', () => {
    expect(DIALOG_SOURCE).toContain('() => [plan.value?.task_id, plan.value?.plan_hash]')
  })
})

describe('R-02 · TaskDrawer（计划 vs 实际，不塞 JobStore）', () => {
  it('渲染计划步骤状态 + 进度按实际 percent；extra 单列', () => {
    expect(DRAWER_SOURCE).toContain('data-r02-plan-vs-actual')
    expect(DRAWER_SOURCE).toContain('计划 vs 实际')
    expect(DRAWER_SOURCE).toContain('data-r02-plan-progress')
    expect(DRAWER_SOURCE).toContain('plan_progress.value?.percent')
    expect(DRAWER_SOURCE).toContain('data-r02-plan-extra')
    expect(DRAWER_SOURCE).toContain("filter((row) => row.status === 'extra')")
  })

  it('无对账行时明确「尚未对账」，不伪造状态', () => {
    expect(DRAWER_SOURCE).toContain('计划尚未对账')
    expect(DRAWER_SOURCE).toContain("progress?.status ?? 'pending'")
  })

  it('计划状态不塞进 JobStore（H3B-F 起抽屉可引用 JobStore 展示后台任务）', () => {
    expect(DIALOG_SOURCE).not.toContain('useJobStore')
    expect(STORE_SOURCE).not.toContain('useJobStore')
    // H3B-F：TaskDrawer 允许 useJobStore（后台任务区），但计划 vs 实际仍只读 detail/task store
    expect(DRAWER_SOURCE).toContain('useJobStore')
    expect(DRAWER_SOURCE).toContain('plan_progress.value?.percent')
    expect(DRAWER_SOURCE).not.toContain('job_store.plan')
  })
})