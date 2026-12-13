// @vitest-environment happy-dom
/**
 * 本文件用途：VueIsland 桥门禁（React → Vue）。
 *
 * 右栏剩余的 Vue 重面板（WorkspaceFileView）经这座岛嵌回 React 壳，
 * 这里用最小 Vue 组件验证四件事：
 *   1. 动态 import 后能挂载，宿主与容器 `display: contents`；
 *   2. props 变化能同步进 Vue（父级重渲染不重建 app）；
 *   3. Vue emit 能透传给 React 回调；
 *   4. 岛内 `useXxxStore()` 可用 —— 说明共用全局 pinia，而不是另建实例。
 */
import { afterEach, describe, expect, it, vi } from 'vitest'
import { cleanup, fireEvent, render, waitFor } from '@testing-library/react'
import { defineComponent, h } from 'vue'
import { defineStore } from 'pinia'
import VueIsland from '@/react/host/VueIsland'
import ToolCallCard from '@/components/workbench/ToolCallCard.vue'

const use_probe_store = defineStore('vue-island-probe', {
  state: () => ({ count: 0 }),
  actions: {
    bump() {
      this.count += 1
    }
  }
})

const Probe = defineComponent({
  props: { label: { type: String, default: '' } },
  emits: ['ping'],
  setup(props, { emit }) {
    const store = use_probe_store()
    return () =>
      h('div', [
        h('span', { 'data-testid': 'label' }, props.label),
        h('span', { 'data-testid': 'count' }, String(store.count)),
        h(
          'button',
          {
            type: 'button',
            onClick: () => {
              store.bump()
              emit('ping', 'ok')
            }
          },
          'probe'
        )
      ])
  }
})

/** 与真实面板一致：loader 必须是稳定引用 */
const load_probe = () => Promise.resolve({ default: Probe })
const load_tool_card = () => Promise.resolve({ default: ToolCallCard })

afterEach(() => {
  cleanup()
  document.body.innerHTML = ''
})

describe('VueIsland · React → Vue 桥', () => {
  it('挂载 Vue 组件、同步 props、透传 emit，并共用全局 pinia', async () => {
    const on_ping = vi.fn()
    const view = render(<VueIsland component={load_probe} props={{ label: '甲' }} on={{ onPing: on_ping }} />)

    const label = await view.findByTestId('label')
    expect(label.textContent).toBe('甲')

    // 宿主两层的 display: contents，保证 Vue 根节点直接参与父级 flex 布局
    const host = view.container.querySelector('[data-vue-island]') as HTMLElement
    expect(host.style.display).toBe('contents')
    const inner = host.querySelector('.vb-vue-island') as HTMLElement
    expect(inner.style.display).toBe('contents')

    // 岛内 store 走的是全局 pinia：点击后真实自增，不是另建的孤立实例
    fireEvent.click(view.getByRole('button', { name: 'probe' }))
    await waitFor(() => expect(view.getByTestId('count').textContent).toBe('1'))
    expect(on_ping).toHaveBeenCalledWith('ok')

    // props 变化只更新，不重建 app（count 保留）
    view.rerender(<VueIsland component={load_probe} props={{ label: '乙' }} on={{ onPing: on_ping }} />)
    await waitFor(() => expect(view.getByTestId('label').textContent).toBe('乙'))
    expect(view.getByTestId('count').textContent).toBe('1')
  })
})

describe('VueIsland · 真实 SFC', () => {
  it('「工具调用卡」经岛挂载后渲染真实步骤字段（含 pinia store）', async () => {
    const view = render(
      <VueIsland
        component={load_tool_card}
        props={{ tool: 'shell', description: '列出文件', status: 'done', output_result: 'ok' }}
      />
    )
    expect(await view.findByText('shell')).toBeTruthy()
    expect(view.getByText('已完成')).toBeTruthy()
  })
})

describe('VueIsland · 卸载', () => {
  it('卸载时移除 Vue 渲染的 DOM', async () => {
    const view = render(<VueIsland component={load_probe} props={{ label: '丙' }} />)
    await view.findByTestId('label')
    cleanup()
    expect(document.body.querySelector('[data-testid="label"]')).toBeNull()
  })
})
