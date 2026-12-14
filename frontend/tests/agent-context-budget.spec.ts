/**
 * Agent 上下文预算（2026-12-10）前端门禁。
 *
 * 覆盖：
 *   1. contextBudget 纯函数的钳制/标签/0 清除哨兵；
 *   2. ComposerBar 滑块接线、Dashboard 防抖持久化与回滚、api/agent 类型；
 *   3. useDictation 真实麦克风电平（AnalyserNode + 稳定 getter）。
 */
import { readFileSync } from 'node:fs'
import { describe, expect, it } from 'vitest'

import {
  CONTEXT_DEFAULT_TOKENS,
  CONTEXT_MAX_TOKENS,
  CONTEXT_MIN_TOKENS,
  clamp_context_tokens,
  context_slider_value,
  context_update_payload,
  context_value_label
} from '@/utils/contextBudget'

const COMPOSER_SRC = readFileSync(
  new URL('../src/components/workbench/ComposerBar.vue', import.meta.url),
  'utf8'
)
const SLIDER_SRC = readFileSync(
  new URL('../src/components/workbench/ContextBudgetSlider.vue', import.meta.url),
  'utf8'
)
const DASH_SRC = readFileSync(new URL('../src/views/Dashboard.vue', import.meta.url), 'utf8')
const AGENT_API_SRC = readFileSync(new URL('../src/api/agent.ts', import.meta.url), 'utf8')
const DICTATION_SRC = readFileSync(
  new URL('../src/composables/useDictation.ts', import.meta.url),
  'utf8'
)

describe('contextBudget 纯函数', () => {
  it('钳制到 8k–模型窗口并对齐步长（未声明窗口按 128K）', () => {
    expect(clamp_context_tokens(1)).toBe(CONTEXT_MIN_TOKENS)
    expect(clamp_context_tokens(999_999)).toBe(CONTEXT_DEFAULT_TOKENS)
    expect(clamp_context_tokens(65_000)).toBe(64_000)
    expect(clamp_context_tokens(1, CONTEXT_MAX_TOKENS)).toBe(CONTEXT_MIN_TOKENS)
  })

  it('null/0 在滑杆上显示模型最大窗口', () => {
    expect(context_slider_value(null)).toBe(CONTEXT_DEFAULT_TOKENS)
    expect(context_slider_value(0)).toBe(CONTEXT_DEFAULT_TOKENS)
    expect(context_value_label(null)).toBe('128K（模型上限）')
    expect(context_value_label(null, 1_000_000)).toBe('1M（模型上限）')
  })

  it('更新 payload：null → 0（清除），有值 → 钳制后的 token', () => {
    expect(context_update_payload(null)).toBe(0)
    expect(context_update_payload(0)).toBe(0)
    expect(context_update_payload(96_000)).toBe(96_000)
  })
})

describe('Vue 接线门禁', () => {
  it('ComposerBar 有滑块 v-model 与 context-change 事件', () => {
    expect(COMPOSER_SRC).toContain('max_context_tokens')
    expect(COMPOSER_SRC).toContain('ContextBudgetSlider')
    expect(COMPOSER_SRC).toContain("@change=\"emit('context-change', $event)\"")
  })

  it('滑杆改用 beUI RangeSlider，且保留跟随模型上限与保存态', () => {
    // 原生 input[type=range] 已替换为 beUI RangeSlider 适配器（刻度点 + 胶囊拇指）
    expect(SLIDER_SRC).toContain('ContextRangeSliderHost')
    expect(SLIDER_SRC).toContain(':min="CONTEXT_MIN_TOKENS"')
    expect(SLIDER_SRC).toContain(':max="slider_max"')
    expect(SLIDER_SRC).toContain(':step="slider_step"')
    expect(SLIDER_SRC).toContain('跟随模型上限')
    expect(SLIDER_SRC).toContain('下一轮任务生效')
    expect(SLIDER_SRC).toContain('context_slider_value')
  })

  it('Dashboard 防抖持久化、序号丢弃过期响应、失败回滚', () => {
    expect(DASH_SRC).toContain('persist_context')
    expect(DASH_SRC).toContain('context_update_payload')
    expect(DASH_SRC).toContain('context_seq')
    expect(DASH_SRC).toContain(
      'max_context_tokens: context_update_payload(value, current_context_window.value)'
    )
    expect(DASH_SRC).toContain('sync_composer_model(agent_id).catch')
  })

  it('api/agent 类型含 max_context_tokens 与 avatar 字段', () => {
    expect(AGENT_API_SRC).toContain('max_context_tokens')
    expect(AGENT_API_SRC).toContain('avatar_type')
    expect(AGENT_API_SRC).toContain('avatar_color')
  })

  it('useDictation 从同一路麦克风采样电平并暴露稳定 getter', () => {
    expect(DICTATION_SRC).toContain('AnalyserNode')
    expect(DICTATION_SRC).toContain('start_meter(media)')
    expect(DICTATION_SRC).toContain('level_getter')
    expect(DICTATION_SRC).toContain('ctx.close()')
  })
})
