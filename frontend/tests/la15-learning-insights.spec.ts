// @vitest-environment happy-dom
/**
 * LA-15 前端看板门禁：学习适应指标面板。
 *
 * 覆盖：
 *   1. 真实接口返回 metrics + trends 时渲染指标卡、趋势柱与降级原因/时间；
 *   2. 无样本指标显示「—」而不是伪造 0%；
 *   3. 请求失败展示错误 + 重试，重试成功后恢复正常渲染。
 */
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { createApp, nextTick, type App } from 'vue'
import LearningInsightsPanel from '@/components/learning/LearningInsightsPanel.vue'

const mocks = vi.hoisted(() => ({
  fetchLearningMetrics: vi.fn(),
  fetchLearningTrends: vi.fn()
}))

vi.mock('@/api/learning', () => ({
  fetchLearningMetrics: mocks.fetchLearningMetrics,
  fetchLearningTrends: mocks.fetchLearningTrends
}))

const apps: App[] = []

function mount_panel(): HTMLElement {
  const host = document.createElement('div')
  document.body.appendChild(host)
  const app = createApp(LearningInsightsPanel)
  app.mount(host)
  apps.push(app)
  return host
}

async function flush(): Promise<void> {
  await nextTick()
  await Promise.resolve()
  await new Promise((resolve) => setTimeout(resolve, 0))
  await nextTick()
}

const metrics_fixture = {
  window: '14d',
  since: '2026-12-08T00:00:00',
  generated_at: '2026-12-21T10:00:00',
  total_tasks: 4,
  completed_tasks: 3,
  completion_rate: 0.75,
  rework_rate: 0.25,
  intervention_rate: 0.5,
  fake_completion_count: 0,
  memory_feedback_count: 2,
  memory_recall_useful_rate: 0.5,
  memory_contradiction_rate: 0.5,
  skill_draft_total: 0,
  skill_draft_approved: 0,
  skill_draft_adoption_rate: 0,
  total_tokens: 1000,
  reflection_tokens: 100,
  reflection_cost_ratio: 0.1
}

const trends_fixture = {
  days: 14,
  since: '2026-12-08T00:00:00',
  generated_at: '2026-12-21T10:00:00',
  degraded: true,
  degrade_reason: 'rework_rate_rise',
  degraded_at: '2026-12-21T09:30:00',
  points: [
    {
      date: '2026-12-19',
      total_tasks: 0,
      completed_tasks: 0,
      completion_rate: 0,
      rework_rate: 0,
      intervention_rate: 0,
      feedback_total: 0,
      memory_recall_useful_rate: 0,
      memory_contradiction_rate: 0
    },
    {
      date: '2026-12-20',
      total_tasks: 2,
      completed_tasks: 1,
      completion_rate: 0.5,
      rework_rate: 0,
      intervention_rate: 0,
      feedback_total: 1,
      memory_recall_useful_rate: 1,
      memory_contradiction_rate: 0
    },
    {
      date: '2026-12-21',
      total_tasks: 2,
      completed_tasks: 2,
      completion_rate: 1,
      rework_rate: 0.5,
      intervention_rate: 1,
      feedback_total: 1,
      memory_recall_useful_rate: 0,
      memory_contradiction_rate: 1
    }
  ]
}

beforeEach(() => {
  mocks.fetchLearningMetrics.mockReset()
  mocks.fetchLearningTrends.mockReset()
})

afterEach(() => {
  for (const app of apps.splice(0)) app.unmount()
  document.body.innerHTML = ''
})

describe('LA-15 学习适应指标面板', () => {
  it('渲染指标卡、降级状态与趋势柱', async () => {
    mocks.fetchLearningMetrics.mockResolvedValue(metrics_fixture)
    mocks.fetchLearningTrends.mockResolvedValue(trends_fixture)

    const host = mount_panel()
    await flush()

    expect(mocks.fetchLearningMetrics).toHaveBeenCalledWith('14d')
    expect(mocks.fetchLearningTrends).toHaveBeenCalledWith(14)
    expect(host.querySelector('[data-se-learning-insights]')).not.toBeNull()
    expect(host.querySelectorAll('[data-se-tile]').length).toBe(7)
    expect(host.querySelector('[data-se-tile="completion"]')?.textContent).toContain('75.0%')
    expect(host.querySelector('[data-se-tile="recall_useful"]')?.textContent).toContain('50.0%')
    // skill_draft_total=0 → 无样本显示「—」，不伪造 0%
    expect(host.querySelector('[data-se-tile="skill_adoption"]')?.textContent).toContain('—')

    const degraded = host.querySelector('[data-se-learning-degraded]')
    expect(degraded).not.toBeNull()
    expect(degraded?.textContent).toContain('已自动降级')
    expect(degraded?.textContent).toContain('rework_rate_rise')
    expect(degraded?.textContent).toContain('2026-12-21T09:30:00')

    const bars = host.querySelectorAll('[data-se-learning-trend] .li__bar-col')
    expect(bars.length).toBe(3)
    expect(bars[0]?.getAttribute('data-date')).toBe('2026-12-19')

    // 点击刷新再次拉取真实接口
    ;(host.querySelector('.li__btn') as HTMLButtonElement).click()
    await flush()
    expect(mocks.fetchLearningMetrics).toHaveBeenCalledTimes(2)
    expect(mocks.fetchLearningTrends).toHaveBeenCalledTimes(2)
  })

  it('加载失败展示错误态，重试成功后恢复渲染', async () => {
    mocks.fetchLearningMetrics.mockRejectedValueOnce(new Error('network down'))
    mocks.fetchLearningTrends.mockResolvedValueOnce(trends_fixture)

    const host = mount_panel()
    await flush()

    const error = host.querySelector('[data-se-learning-error]')
    expect(error).not.toBeNull()
    expect(error?.textContent).toContain('学习指标加载失败')
    expect(host.querySelector('[data-se-learning-tiles]')).toBeNull()

    mocks.fetchLearningMetrics.mockResolvedValueOnce(metrics_fixture)
    mocks.fetchLearningTrends.mockResolvedValueOnce({ ...trends_fixture, degraded: false, degrade_reason: null, degraded_at: null })
    ;(error?.querySelector('.li__btn') as HTMLButtonElement).click()
    await flush()

    expect(host.querySelector('[data-se-learning-error]')).toBeNull()
    expect(host.querySelectorAll('[data-se-tile]').length).toBe(7)
    expect(host.querySelector('[data-se-learning-degraded]')).toBeNull()
  })
})
