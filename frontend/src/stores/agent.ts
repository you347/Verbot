/**
 * 本文件用途：Agent 列表、实时状态面板与 Skill 目录的全局状态。
 * 依据契约：
 *   - contracts/ws/events.md          —— agent_status / task_progress 事件的消费方；第 6 节全量恢复
 *   - contracts/openapi/java-api.yaml —— 第五节 agent / 第六节 skill
 * 主要责任：
 *   1. 维护 Agent 持久列表与回收站；
 *   2. 维护「实时状态表」（agent_id -> AgentRealtimeStatus），作为桌面面板唯一数据源；
 *   3. 提供 WebSocket 重连后的全量恢复动作 fetchRealtimeStatus()。
 * 说明：增量事件（applyAgentStatus / applyTaskProgress）覆盖全量快照，全量快照来自 Java 直连 Redis（不经过 Python）。
 */
import { computed, ref } from 'vue'
import { defineStore } from 'pinia'
import * as agentApi from '@/api/agent'
import type {
  AgentCreateRequest,
  AgentDetail,
  AgentListItem,
  AgentListQuery,
  AgentRealtimeStatus,
  AgentUpdateRequest,
  SkillListItem,
  ToolListItem,
  TrashAgentItem
} from '@/api/agent'
import type { PageResult } from '@/api/request'
import type { AgentStatusEventData, TaskProgressEventData } from '@/ws/client'

export const useAgentStore = defineStore('agent', () => {
  /* ---------------------------------- state --------------------------------- */
  /** Agent 列表（默认不含回收站） */
  const agents = ref<AgentListItem[]>([])
  /** 回收站 Agent 列表 */
  const trash_agents = ref<TrashAgentItem[]>([])
  /** 原子工具目录（只读，供 Agents 表单与 Tools 页共用） */
  const tools = ref<ToolListItem[]>([])
  /** 工作流技能目录（只读，供 Agents 表单与 Skills 页共用） */
  const skills = ref<SkillListItem[]>([])
  /** 实时状态表：agent_id -> 状态快照（面板唯一数据源） */
  const realtime_status = ref<Record<number, AgentRealtimeStatus>>({})
  /** 当前查看的 Agent 详情 */
  const current_agent = ref<AgentDetail | null>(null)
  /** 列表分页信息 */
  const pagination = ref({ page: 1, size: 20, total: 0 })
  /** 加载态 */
  const loading = ref(false)
  /** WebSocket 连接状态（true=实时增量通道在线） */
  const realtime_connected = ref(false)

  /* --------------------------------- getters -------------------------------- */
  /** 实时状态数组视图，便于面板直接遍历 */
  const realtimeList = computed(() => Object.values(realtime_status.value))
  /** agent_id -> 名称 映射，供任务/消息页反查展示 */
  const agentNameMap = computed<Record<number, string>>(() => {
    const map: Record<number, string> = {}
    for (const agent of agents.value) {
      map[agent.id] = agent.name
    }
    return map
  })

  /* --------------------------------- actions -------------------------------- */

  /** 拉取 Agent 列表 */
  async function fetchAgents(query: AgentListQuery = {}): Promise<void> {
    loading.value = true
    try {
      const result: PageResult<AgentListItem> = await agentApi.listAgents({
        ...query,
        page: query.page ?? pagination.value.page,
        size: query.size ?? pagination.value.size
      })
      agents.value = result.records
      pagination.value = { page: result.page, size: result.size, total: result.total }
    } finally {
      loading.value = false
    }
  }

  /** 拉取回收站列表 */
  async function fetchTrashAgents(page = 1, size = 20): Promise<void> {
    const result = await agentApi.listTrashAgents({ page, size })
    trash_agents.value = result.records
  }

  /** 拉取原子工具目录（只读） */
  async function fetchTools(): Promise<void> {
    tools.value = await agentApi.listTools()
  }

  /** 拉取工作流技能目录（只读） */
  async function fetchSkills(): Promise<void> {
    skills.value = await agentApi.listSkills()
  }

  /** 拉取 Agent 详情 */
  async function fetchAgentDetail(agent_id: number): Promise<void> {
    current_agent.value = await agentApi.getAgent(agent_id)
  }

  /**
   * 全量恢复：拉取 GET /api/v1/agents/status，重建实时状态表。
   * 触发时机：WebSocket 连接建立 / 断线重连成功后（events.md 第 6 节）。
   */
  async function fetchRealtimeStatus(): Promise<void> {
    const data = await agentApi.getAgentsStatus()
    const next: Record<number, AgentRealtimeStatus> = {}
    for (const item of data.agents) {
      next[item.agent_id] = item
      // 同步持久列表中的状态字段，保证列表与面板一致
      const target = agents.value.find((agent) => agent.id === item.agent_id)
      if (target) {
        target.status = item.status
      }
    }
    realtime_status.value = next
  }

  /** 创建 Agent */
  async function createAgent(payload: AgentCreateRequest): Promise<void> {
    await agentApi.createAgent(payload)
    await fetchAgents()
  }

  /** 更新 Agent 配置 */
  async function updateAgent(agent_id: number, payload: AgentUpdateRequest): Promise<void> {
    await agentApi.updateAgent(agent_id, payload)
    await fetchAgents()
    if (current_agent.value?.id === agent_id) {
      await fetchAgentDetail(agent_id)
    }
  }

  /** 删除 Agent（进入回收站） */
  async function deleteAgent(agent_id: number): Promise<void> {
    await agentApi.deleteAgent(agent_id)
    await fetchAgents()
  }

  /** 从回收站恢复 Agent */
  async function restoreAgent(agent_id: number): Promise<void> {
    await agentApi.restoreAgent(agent_id)
    await fetchTrashAgents()
    await fetchAgents()
  }

  /** 启动 Agent（乐观置为 running，最终状态由 WebSocket 增量校正） */
  async function startAgent(agent_id: number): Promise<void> {
    await agentApi.startAgent(agent_id)
  }

  /** 停止 Agent */
  async function stopAgent(agent_id: number): Promise<void> {
    await agentApi.stopAgent(agent_id)
  }

  /* --------------------------- WebSocket 事件消费 --------------------------- */

  /** 消费 agent_status 事件：更新实时状态表与列表状态（events.md 5.1） */
  function applyAgentStatus(data: AgentStatusEventData): void {
    const previous = realtime_status.value[data.agent_id]
    realtime_status.value[data.agent_id] = {
      agent_id: data.agent_id,
      name: data.agent_name,
      status: data.status,
      task_id: data.task_id,
      progress: previous?.progress ?? 0,
      message: data.message
    }
    const target = agents.value.find((agent) => agent.id === data.agent_id)
    if (target) {
      target.status = data.status
    }
  }

  /** 消费 task_progress 事件：刷新对应 Agent 的进度与当前步骤描述（events.md 5.2） */
  function applyTaskProgress(data: TaskProgressEventData): void {
    const previous = realtime_status.value[data.agent_id]
    realtime_status.value[data.agent_id] = {
      agent_id: data.agent_id,
      name: previous?.name ?? agentNameMap.value[data.agent_id] ?? '',
      status: previous?.status ?? 'running',
      task_id: data.task_id,
      progress: data.progress,
      message: data.step_description
    }
  }

  /** WebSocket 连接状态标记（供面板显示「实时通道在线/离线」） */
  function setRealtimeConnected(connected: boolean): void {
    realtime_connected.value = connected
  }

  return {
    // state
    agents,
    trash_agents,
    tools,
    skills,
    realtime_status,
    current_agent,
    pagination,
    loading,
    realtime_connected,
    // getters
    realtimeList,
    agentNameMap,
    // actions
    fetchAgents,
    fetchTrashAgents,
    fetchTools,
    fetchSkills,
    fetchAgentDetail,
    fetchRealtimeStatus,
    createAgent,
    updateAgent,
    deleteAgent,
    restoreAgent,
    startAgent,
    stopAgent,
    applyAgentStatus,
    applyTaskProgress,
    setRealtimeConnected
  }
})