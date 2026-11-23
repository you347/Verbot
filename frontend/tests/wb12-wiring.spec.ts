/**
 * 本文件用途：WB-12 AgentRun UI 投影源码门禁（readFileSync + regex，不 import .vue）。
 * 依据：WB-12 卡 §1/§3 —— 读模型只作身份/状态；失败/404 回退任务轮询/实时状态并提示；
 *       Trace 下钻仍走 WB-5 事件投影；缺失显示「—」；不新增 WS；不做 send/stop/Worktree/raw CoT。
 * 说明：本文件是静态门禁，不是浏览器/真壳证据；真实 AgentRun E2E 由主控在 WB-7 后端重启后验收。
 */
import { readFileSync } from 'node:fs'
import { describe, expect, it } from 'vitest'

const API = readFileSync(new URL('../src/api/agentRun.ts', import.meta.url), 'utf8')
const PANEL = readFileSync(new URL('../src/components/MultiAgentPanel.vue', import.meta.url), 'utf8')

describe('WB-12 api/agentRun.ts · 只读端点/信封/真实性', () => {
  it('只走既有 http 封装调用 WB-7 GET /tasks/{id}/agent-runs；不新增 WS/写接口', () => {
    expect(API).toContain("import { ApiError, http, type RequestOptions } from './request'")
    expect(API).toContain('/api/v1/tasks/${Math.trunc(id)}/agent-runs')
    expect(API).toContain('silent: true')
    expect(API).toContain('.then(normalize_agent_run_list)')
    expect(API).not.toContain('http.post')
    expect(API).not.toContain('http.put')
    expect(API).not.toContain('http.patch')
    expect(API).not.toContain('http.delete')
    expect(API).not.toContain('WebSocket')
    expect(API).not.toContain('ws/client')
  })

  it('AgentRunItem 字段与 WB-7 契约一一对应（含父子/attempt/时间/摘要）', () => {
    for (const field of [
      'agent_run_id',
      'task_id',
      'parent_task_id',
      'parent_agent_id',
      'agent_id',
      'agent_name',
      'status',
      'run_state',
      'attempt_no',
      'started_at',
      'ended_at',
      'ended_reason',
      'workspace_path',
      'summary'
    ]) {
      expect(API).toContain(field)
    }
  })

  it('结构/必填校验失败即抛错（不静默空、不造 run_id/状态）；空数组合法', () => {
    expect(API).toContain('AgentRun 响应格式异常：data 不是对象')
    expect(API).toContain('AgentRun 响应格式异常：data.runs 不是数组')
    expect(API).toContain('行缺少 ${key}')
    expect(API).toContain("require_text(raw, 'agent_run_id', index)")
    expect(API).toContain("require_text(raw, 'run_state', index)")
    expect(API).toContain("require_positive_number(raw, 'attempt_no', index)")
    expect(API).toContain('return { runs: data.runs.map')
    expect(API).not.toContain('crypto.randomUUID')
    expect(API).not.toContain('Math.random')
  })

  it('缺失/未知展示：短码、未知 run_state 原样、缺失「—」；无 raw CoT 字段', () => {
    expect(API).toContain('export function short_agent_run_id')
    expect(API).toContain('export function run_state_label')
    expect(API).toContain("return '—'")
    expect(API).toContain('RUN_STATE_LABELS[text] ?? text')
    expect(API).not.toContain('chain_of_thought')
    expect(API).not.toContain('reasoning_content')
  })
})

describe('WB-12 MultiAgentPanel · 读模型接入', () => {
  it('导入 WB-12 API；每组只发一次只读请求，失败转为降级原因', () => {
    expect(PANEL).toContain('data-wb12-agentrun-panel')
    expect(PANEL).toContain("from '@/api/agentRun'")
    expect(PANEL).toContain('listTaskAgentRuns')
    expect(PANEL).toContain('describe_agent_run_error')
    expect(PANEL).toContain('latest_run_by_task')
    expect(PANEL).toContain('await listTaskAgentRuns(parent_task_id)')
    expect(PANEL.match(/listTaskAgentRuns\(/g)?.length).toBe(1)
    // 失败只写 degraded，不进入 load_structure 的 error_message
    expect(PANEL).toContain('degraded: describe_agent_run_error(error)')
    expect(PANEL).toContain("degraded: ''")
  })

  it('父任务分组仍按 parent_task_id；父/子 run 按 task_id 挂载', () => {
    expect(PANEL).toContain('parent_task_id')
    expect(PANEL).toContain('function parent_id_of')
    expect(PANEL).toContain('function run_of(parent_task_id: number, task_id: number)')
    expect(PANEL).toContain('parent_run: run_of(pid, pid)')
    expect(PANEL).toContain('to_worker(child, run_of(pid, child.id))')
  })

  it('每行补 agent_run_id（短码）/run_state/attempt/agent_name；缺失显示「—」', () => {
    expect(PANEL).toContain('agent_run_id: run?.agent_run_id ?? \'\'')
    expect(PANEL).toContain('run_state: run?.run_state ?? \'\'')
    expect(PANEL).toContain('attempt_no: run?.attempt_no ?? null')
    expect(PANEL).toContain('run?.agent_name || rt?.name')
    expect(PANEL).toContain('data-wb12-worker-agent-name')
    expect(PANEL).toContain('data-wb12-worker-run-id')
    expect(PANEL).toContain('data-wb12-worker-run-state')
    expect(PANEL).toContain('data-wb12-worker-attempt')
    expect(PANEL).toContain('data-wb12-parent-run')
    expect(PANEL).toContain("short_agent_run_id(row.agent_run_id) || '—'")
    expect(PANEL).toContain("short_agent_run_id(group.parent_run?.agent_run_id) || '—'")
    expect(PANEL).toContain('run_state_label(row.run_state)')
    expect(PANEL).toContain('attempt_label(row.attempt_no)')
  })

  it('读模型失败/404：显示降级提示，回退任务轮询与实时状态，不阻塞聊天', () => {
    expect(PANEL).toContain('data-wb12-agentrun-degraded')
    expect(PANEL).toContain('AgentRun 读模型不可用，已回退到任务轮询与实时状态')
    expect(PANEL).toContain('聊天与执行不受影响')
    expect(PANEL).toContain('data-wb12-agentrun-empty')
    expect(PANEL).toContain('暂无 AgentRun 记录')
    expect(PANEL).toContain('Run 身份来自 AgentRun 读模型（缺失显示「—」）')
  })
})

describe('WB-12 MultiAgentPanel · 刷新与边界', () => {
  it('任务状态/WS 重连只触发 refresh，不新增 WS', () => {
    expect(PANEL).toContain('() => agent_store.realtime_connected')
    expect(PANEL).toContain('void load_structure()')
    expect(PANEL).toContain('const worker_status_signature = computed')
    expect(PANEL).toContain('schedule_structure_refresh')
    expect(PANEL).toContain('clearTimeout(status_refresh_timer)')
    expect(PANEL).not.toContain('new WebSocket')
    expect(PANEL).not.toContain("from '@/ws/client'")
    expect(PANEL).not.toContain('.subscribe(')
  })

  it('Trace 下钻不回归：继续用 WB-5 canonical 事件投影', () => {
    expect(PANEL).toContain('data-wb5-worker-trace-toggle')
    expect(PANEL).toContain('data-wb5-worker-trace')
    expect(PANEL).toContain('event_trace.load(task_id)')
    expect(PANEL).toContain('filter_events_by_agent')
    expect(PANEL).toContain('project_trace')
    expect(PANEL).toContain('data-wb12-worker-trace-run')
  })

  it('不做 send/stop/Worktree/raw CoT；读模型不参与写操作', () => {
    for (const forbidden of [
      'sendSessionMessage',
      'stopTask(',
      'retryTask(',
      'superviseTask(',
      'createTask(',
      'createWorktree',
      'worktree_path',
      'chain_of_thought',
      'reasoning_content'
    ]) {
      expect(PANEL).not.toContain(forbidden)
    }
    expect(PANEL).not.toContain("method: 'POST'")
    expect(PANEL).not.toContain('Math.random')
  })
})