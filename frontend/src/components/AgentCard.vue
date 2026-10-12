<script setup lang="ts">
/**
 * 本文件用途：智能体管理页的 Agent 卡片（设计稿第 2 页布局）。
 * 依据契约：
 *   - contracts/openapi/java-api.yaml（AgentListItem / AgentDetail）
 *   - contracts/ws/events.md 5.1 / 5.2（实时状态与进度）
 * 主要责任：展示头像方块、名称、职能、状态徽章、当前/最近任务信息区与 API/记忆底栏。
 * 数据真实性：
 *   - name / role_description / memory_enabled / last_run_at 来自列表项真实字段；
 *   - 状态与「当前任务」来自父级传入的实时快照（WebSocket 增量或全量恢复）；
 *   - Skill 数量与 API 掩码来自详情 + API Key 映射，未取到时显示「—」，不本地造数。
 */
import { computed } from 'vue'
import StatusBadge from '@/components/StatusBadge.vue'
import type { AgentDetail, AgentListItem, AgentRealtimeStatus } from '@/api/agent'

const props = withDefaults(
  defineProps<{
    agent: AgentListItem
    /** 实时状态快照，缺省时回退到 agent.status */
    realtime?: AgentRealtimeStatus | null
    /** Agent 详情（用于 Skill 数量），未加载完成为 null */
    detail?: AgentDetail | null
    /** API Key 掩码（由详情 api_key_id 映射真实掩码），未取到为 null */
    api_key_mask?: string | null
  }>(),
  {
    realtime: null,
    detail: null,
    api_key_mask: null
  }
)

const emit = defineEmits<{
  (e: 'open', agent_id: number): void
}>()

/** 展示状态：优先实时快照 */
const status = computed(() => props.realtime?.status ?? props.agent.status)

/** 头像文字：取名称前 2 个字符（中文取字、英文取字母） */
const avatar_text = computed(() => {
  const name = props.agent.name.trim()
  if (!name) return '—'
  return Array.from(name).slice(0, 2).join('').toUpperCase()
})

/** 是否展示「当前任务」（实时快照带 task_id 视为进行中） */
const has_live_task = computed(() => (props.realtime?.task_id ?? null) !== null)

/** 信息区标题 */
const info_title = computed(() =>
  has_live_task.value ? `当前任务 #${props.realtime?.task_id}` : '最近任务'
)

/** 信息区次行描述 */
const info_desc = computed(() => {
  if (has_live_task.value) {
    const message = props.realtime?.message?.trim()
    const progress = props.realtime?.progress ?? 0
    return message ? `${message} · ${progress}%` : `进度 ${progress}%`
  }
  return format_time(props.agent.last_run_at)
})

/** Skill 文本：详情已加载则显示真实数量，否则占位「—」 */
const skill_text = computed(() => (props.detail ? `${props.detail.skills.length} Skill` : '— Skill'))

/**
 * 最近运行时间展示（真实字段 last_run_at）。
 * 空值 / 非法值统一显示占位「暂无运行记录」，不做本地造数。
 */
function format_time(value: string | null | undefined): string {
  if (!value) return '暂无运行记录'
  const date = new Date(value)
  if (Number.isNaN(date.getTime())) return value
  const pad = (n: number): string => String(n).padStart(2, '0')
  return `${date.getFullYear()}-${pad(date.getMonth() + 1)}-${pad(date.getDate())} ${pad(
    date.getHours()
  )}:${pad(date.getMinutes())}`
}
</script>

<template>
  <button class="card agent-card" type="button" @click="emit('open', agent.id)">
    <div class="agent-card__head">
      <span class="agent-card__avatar mono">{{ avatar_text }}</span>
      <div class="agent-card__who">
        <div class="agent-card__name">{{ agent.name }}</div>
        <div class="agent-card__role">{{ agent.role_description || '—' }}</div>
      </div>
      <StatusBadge :status="status" />
    </div>

    <div class="agent-card__current">
      <div class="agent-card__cur-title">{{ info_title }}</div>
      <div class="agent-card__cur-desc mono">{{ info_desc }}</div>
    </div>

    <div class="agent-card__foot mono">
      <span>API：{{ api_key_mask || '—' }}</span>
      <span>{{ skill_text }} · 记忆 {{ agent.memory_enabled ? 'ON' : 'OFF' }}</span>
    </div>
  </button>
</template>

<style scoped>
.agent-card {
  display: flex;
  flex-direction: column;
  gap: var(--verbot-space-sm);
  width: 100%;
  padding: var(--verbot-space-md);
  text-align: left;
  cursor: pointer;
  transition: border-color 0.15s;
}

.agent-card:hover {
  border-color: var(--accent);
}

.agent-card__head {
  display: flex;
  align-items: center;
  gap: var(--verbot-space-sm);
}

.agent-card__avatar {
  width: 34px;
  height: 34px;
  flex-shrink: 0;
  border-radius: var(--radius-sm);
  background: var(--accent-tint);
  color: var(--accent-text);
  display: inline-flex;
  align-items: center;
  justify-content: center;
  font-weight: 600;
  font-size: 12px;
}

.agent-card__who {
  flex: 1;
  min-width: 0;
}

.agent-card__name {
  font-weight: 600;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}

.agent-card__role {
  margin-top: 1px;
  font-size: 12px;
  color: var(--text-3);
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}

.agent-card__current {
  padding: 10px 12px;
  background: var(--surface-2);
  border-radius: var(--radius-sm);
}

.agent-card__cur-title {
  font-size: 12.5px;
}

.agent-card__cur-desc {
  margin-top: 4px;
  font-size: 11.5px;
  color: var(--text-3);
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}

.agent-card__foot {
  display: flex;
  justify-content: space-between;
  gap: var(--verbot-space-sm);
  font-size: 11px;
  color: var(--text-3);
}
</style>