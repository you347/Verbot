/**
 * 本文件用途：WB-5 Trace UI 接线源码门禁（readFileSync + regex，不 import .vue）。
 * 依据：WB-5 卡动作 3/4/5；W-D9（纯前端消费事件 API；子 Agent 只做状态+子 trace 下钻；
 *       API 不可用回退旧行为并显示降级）。
 * 说明：本文件是静态门禁，不是浏览器/真壳证据；真实任务 V-1~V-4 由 G-B2 真后端验收。
 */
import { readFileSync } from 'node:fs'
import { describe, expect, it } from 'vitest'

const API = readFileSync(new URL('../src/api/events.ts', import.meta.url), 'utf8')
const STORE = readFileSync(new URL('../src/stores/eventTrace.ts', import.meta.url), 'utf8')
const TRACKER = readFileSync(
  new URL('../src/components/workbench/TaskTrackerPanel.vue', import.meta.url),
  'utf8'
)
const MULTI = readFileSync(new URL('../src/components/MultiAgentPanel.vue', import.meta.url), 'utf8')
const DASH = readFileSync(new URL('../src/views/Dashboard.vue', import.meta.url), 'utf8')

describe('WB-5 API client · 只读端点/信封/降级', () => {
  it('只走既有 http 封装（信封 {code,message,data} 由 request.ts 拆包），不新增 WS', () => {
    expect(API).toContain("import { http, type RequestOptions } from './request'")
    expect(API).toContain("/api/v1/tasks/${encodeURIComponent(String(task_id))}/events")
    expect(API).toContain("/api/v1/sessions/${encodeURIComponent(session_id)}/events")
    expect(API).not.toContain('WebSocket')
    expect(API).not.toContain("ws/client")
  })

  it('after/limit/types 参数 + 最小结构校验 + silent（不弹全局错误）', () => {
    expect(API).toContain('EVENT_PAGE_LIMIT_MAX = 500')
    expect(API).toContain("params.after = after")
    expect(API).toContain('params.types = types.join')
    expect(API).toContain('data.events 不是数组')
    expect(API).toContain('silent: true')
  })
})

describe('WB-5 eventTrace store · 游标/去重/降级', () => {
  it('cursor 续拉 + event_id 去重（null 用 stream+seq）+ 失败保留旧页', () => {
    expect(STORE).toContain('export function merge_events')
    expect(STORE).toContain('export function cursor_of_event')
    expect(STORE).toContain('export function next_request_cursor')
    expect(STORE).toContain('export function apply_event_error')
    expect(STORE).toContain('TRACE_RETRY_COOLDOWN_MS')
    expect(STORE).toContain('degraded: true')
    expect(STORE).toContain('event_id')
    expect(STORE).toContain('stream_id')
  })

  it('纯投影：工具/权限/校验/checkpoint/完成/错误/通用卡；TaskStep 关联；未知类型保留', () => {
    expect(STORE).toContain('export function project_trace')
    for (const kind of [
      "'step'",
      "'tool'",
      "'permission'",
      "'verification'",
      "'checkpoint'",
      "'completion'",
      "'error'",
      "'generic'"
    ]) {
      expect(STORE).toContain(kind)
    }
    expect(STORE).toContain("number_of(payload, 'duration_ms')")
    expect(STORE).toContain('step?.duration_ms')
    expect(STORE).toContain('未识别事件类型（原始事件已保留）')
    expect(STORE).toContain('filter_events_by_agent')
    // 不新增 WS/定时器演进度
    expect(STORE).not.toContain('WebSocket')
    expect(STORE).not.toContain('setInterval')
  })
})

describe('WB-5 TaskTrackerPanel · 事件时间线/降级/折叠', () => {
  it('挂载事件 Trace，工具卡复用 ToolCallCard，按 TaskStep 取参数/结果', () => {
    expect(TRACKER).toContain("import ToolCallCard from './ToolCallCard.vue'")
    expect(TRACKER).toContain('useEventTraceStore')
    expect(TRACKER).toContain('data-wb5-trace')
    expect(TRACKER).toContain(':input_params="item.step?.input_params ?? null"')
    expect(TRACKER).toContain(':output_result="item.step?.output_result ?? null"')
    expect(TRACKER).toContain(':duration_ms="item.duration_ms"')
  })

  it('技术证据默认折叠，仅在出现需关注项时自动展开（用户手动切换后不再自动改）', () => {
    expect(TRACKER).toContain('const trace_open = ref(false)')
    expect(TRACKER).toContain('trace_open.value = attention > 0')
    expect(TRACKER).toContain('trace_user_toggled')
    expect(TRACKER).toContain('trace_attention')
  })

  it('事件 API 不可用：明确降级提示，回退 WS/TaskStep，不阻塞聊天', () => {
    expect(TRACKER).toContain('data-wb5-degraded')
    expect(TRACKER).toContain('事件接口不可用，已降级')
    expect(TRACKER).toContain('已回退到 WebSocket / 任务步骤')
    expect(TRACKER).toContain('聊天不阻塞')
  })

  it('分页：has_more + 加载更多（按游标续拉）', () => {
    expect(TRACKER).toContain('trace_state.has_more')
    expect(TRACKER).toContain('加载更多（按游标续拉）')
    expect(TRACKER).toContain('event_trace.load_more')
  })

  it('无假计时器/假数据', () => {
    expect(TRACKER).not.toContain('setInterval')
    expect(TRACKER).not.toContain('Math.random')
  })
})

describe('WB-5 MultiAgentPanel · worker 子 trace 下钻', () => {
  it('保留父任务分组/状态，选中 worker 按 task_id 加载事件', () => {
    expect(MULTI).toContain('parent_task_id')
    expect(MULTI).toContain('parent_id_of')
    expect(MULTI).toContain('data-wb5-worker-trace-toggle')
    expect(MULTI).toContain('data-wb5-worker-trace')
    expect(MULTI).toContain('event_trace.load(task_id)')
    expect(MULTI).toContain('filter_events_by_agent')
    expect(MULTI).toContain('project_trace')
  })

  it('事件不可用降级提示；不做发消息/停止/Worktree', () => {
    expect(MULTI).toContain('data-wb5-worker-degraded')
    expect(MULTI).toContain('事件接口不可用，已降级')
    expect(MULTI).toContain('聊天与执行不受影响')
    expect(MULTI).not.toContain('sendSessionMessage')
    expect(MULTI).not.toContain('stopTask(')
    expect(MULTI).not.toContain('createWorktree')
    expect(MULTI).not.toContain('worktree_path')
  })
})

describe('WB-5 Dashboard · 仅接线（切换/续拉/重连）', () => {
  it('任务切换 activate、终态/进度 force 续拉、WS 重连补拉', () => {
    expect(DASH).toContain("import { useEventTraceStore } from '@/stores/eventTrace'")
    expect(DASH).toContain('event_trace.activate(id)')
    expect(DASH).toContain('event_trace.deactivate()')
    expect(DASH).toContain('void event_trace.load(active, { force: terminal })')
    expect(DASH).toContain('void event_trace.load(selected_task_id.value, { force: true })')
    expect(DASH).toContain('agent_store.realtime_connected')
  })

  it('追踪面板隐藏时也有全局降级提示 + 重试', () => {
    expect(DASH).toContain('data-wb5-degraded-global')
    expect(DASH).toContain('事件 Trace 已降级')
    expect(DASH).toContain('已回退到 WebSocket /')
    expect(DASH).toContain('function retry_event_trace()')
  })

  it('不把事件字段塞进会话/任务真源，不改 WS 客户端', () => {
    expect(DASH).not.toContain("from '@/ws/client'")
    expect(DASH).not.toContain('listSessionEvents')
  })
})