<script setup lang="ts">
/**
 * 本文件用途：Agent 卡片（智能体管理列表 + 工作台面板复用）。
 * 依据契约：
 *   - contracts/openapi/java-api.yaml（AgentListItem / AgentRealtimeStatus）
 *   - contracts/ws/events.md 5.1 / 5.2（实时状态与进度）
 * 主要责任：展示 Agent 名称、职能、状态灯与实时进度，并派发启停/编辑/删除事件。
 * 说明：实时进度来自父级传入的 realtime 快照（WebSocket 增量或全量恢复结果），本组件不自行请求。
 */
import { computed } from 'vue'
import StatusDot from '@/components/StatusDot.vue'
import ProgressBar from '@/components/ProgressBar.vue'
import type { AgentListItem, AgentRealtimeStatus } from '@/api/agent'

const props = withDefaults(
  defineProps<{
    agent: AgentListItem
    /** 实时状态快照，缺省时回退到 agent.status 且进度为 0 */
    realtime?: AgentRealtimeStatus | null
    /** 是否显示启停 / 编辑 / 删除操作按钮 */
    show_actions?: boolean
  }>(),
  {
    realtime: null,
    show_actions: true
  }
)

const emit = defineEmits<{
  (e: 'start', agent_id: number): void
  (e: 'stop', agent_id: number): void
  (e: 'edit', agent_id: number): void
  (e: 'remove', agent_id: number): void
}>()

/** 当前状态：优先取实时快照 */
const current_status = computed(() => props.realtime?.status ?? props.agent.status)
/** 当前进度：优先取实时快照，缺省 0 */
const current_progress = computed(() => props.realtime?.progress ?? 0)
/** 当前任务 ID（无则为 null） */
const current_task_id = computed(() => props.realtime?.task_id ?? null)
/** 状态提示文案 */
const status_message = computed(() => props.realtime?.message ?? '')
/** 最近运行时间展示 */
const last_run_text = computed(() => props.agent.last_run_at ?? '暂无运行记录')

/** 运行中（running/waiting_input）时禁用启动按钮 */
const can_start = computed(
  () => current_status.value !== 'running' && current_status.value !== 'waiting_input'
)
</script>

<template>
  <el-card class="agent-card" shadow="hover">
    <div class="agent-card__head">
      <div class="agent-card__title">
        <StatusDot :status="current_status" />
        <span class="agent-card__name">{{ agent.name }}</span>
        <el-tag v-if="agent.memory_enabled" size="small" type="info" effect="plain">记忆开启</el-tag>
      </div>
      <el-tag v-if="agent.is_deleted" size="small" type="danger" effect="plain">回收站</el-tag>
    </div>

    <p class="agent-card__role">{{ agent.role_description }}</p>

    <div class="agent-card__meta">
      <span>最近运行：{{ last_run_text }}</span>
      <span v-if="current_task_id">当前任务：#{{ current_task_id }}</span>
    </div>

    <ProgressBar :progress="current_progress" :status="current_status" />

    <p v-if="status_message" class="agent-card__message">{{ status_message }}</p>

    <div v-if="show_actions" class="agent-card__actions">
      <el-button
        v-if="can_start"
        size="small"
        type="primary"
        @click="emit('start', agent.id)"
      >
        启动
      </el-button>
      <el-button v-else size="small" @click="emit('stop', agent.id)">停止</el-button>
      <el-button size="small" @click="emit('edit', agent.id)">编辑</el-button>
      <el-button size="small" type="danger" plain @click="emit('remove', agent.id)">删除</el-button>
    </div>
  </el-card>
</template>

<style scoped>
.agent-card {
  border-radius: var(--verbot-radius-md);
}

.agent-card__head {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: var(--verbot-space-sm);
}

.agent-card__title {
  display: flex;
  align-items: center;
  gap: var(--verbot-space-sm);
  min-width: 0;
}

.agent-card__name {
  font-size: 15px;
  font-weight: 600;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}

.agent-card__role {
  margin: var(--verbot-space-sm) 0;
  color: var(--verbot-color-text-secondary);
  font-size: 13px;
  min-height: 20px;
}

.agent-card__meta {
  display: flex;
  justify-content: space-between;
  gap: var(--verbot-space-sm);
  margin-bottom: var(--verbot-space-sm);
  color: var(--verbot-color-text-secondary);
  font-size: 12px;
}

.agent-card__message {
  margin: var(--verbot-space-sm) 0 0;
  font-size: 12px;
  color: var(--verbot-color-text-secondary);
  min-height: 18px;
}

.agent-card__actions {
  display: flex;
  justify-content: flex-end;
  gap: var(--verbot-space-sm);
  margin-top: var(--verbot-space-md);
}
</style>