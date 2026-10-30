<script setup lang="ts">
/**
 * 本文件用途：智能体管理页的 Agent 卡片（卡片墙单元）。
 * 依据契约：
 *   - contracts/openapi/java-api.yaml（AgentListItem）
 *   - contracts/ws/events.md 5.1 / 5.2（实时状态与进度）
 * 展示字段白名单（AgentListItem 只有这些，不多取）：
 *   id / name / role_description / status / last_run_at / is_deleted / memory_enabled / created_at
 *
 * 字段现实：列表项没有「技能数」，本卡不显示技能数，也不为了它逐条调详情接口。
 * 数据真实性：状态与「当前任务」来自父级传入的实时快照；没有快照就回退列表 status。
 */
import { computed } from 'vue'
import StatusBadge from '@/components/StatusBadge.vue'
import { format_datetime } from '@/utils/format'
import type { AgentListItem, AgentRealtimeStatus } from '@/api/agent'

const props = withDefaults(
  defineProps<{
    agent: AgentListItem
    /** 实时状态快照，缺省时回退到 agent.status */
    realtime?: AgentRealtimeStatus | null
  }>(),
  {
    realtime: null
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

/** 进行中任务摘要 */
const live_desc = computed(() => {
  const message = props.realtime?.message?.trim()
  const progress = props.realtime?.progress ?? 0
  return message ? `${message} · ${progress}%` : `进度 ${progress}%`
})

/** 最后运行时间（真实字段，无值显示占位文案） */
const last_run_text = computed(() => format_datetime(props.agent.last_run_at, '暂无运行记录'))
</script>

<template>
  <button v-ripple class="agent-card" type="button" @click="emit('open', agent.id)">
    <header class="agent-card__head">
      <span class="agent-card__avatar">{{ avatar_text }}</span>
      <span class="agent-card__who">
        <span class="agent-card__name">{{ agent.name }}</span>
        <span class="agent-card__role">{{ agent.role_description || '—' }}</span>
      </span>
      <StatusBadge :status="status" />
    </header>

    <div v-if="has_live_task" class="agent-card__live">
      <span class="agent-card__live-title">当前任务 #{{ realtime?.task_id }}</span>
      <span class="agent-card__live-desc">{{ live_desc }}</span>
    </div>

    <footer class="agent-card__foot">
      <span
        class="agent-card__mem"
        :class="{ 'is-on': agent.memory_enabled }"
        :title="agent.memory_enabled ? '记忆已开启（可在详情里修改）' : '记忆已关闭（可在详情里修改）'"
      >
        <i class="agent-card__mem-dot" aria-hidden="true" />
        记忆 {{ agent.memory_enabled ? 'ON' : 'OFF' }}
      </span>
      <span class="agent-card__last" :title="agent.last_run_at || ''">
        最后运行 {{ last_run_text }}
      </span>
    </footer>
  </button>
</template>

<style scoped>
/* 卡片：1px 边框 + 12px 圆角 + hover 只换背景（不位移、不加投影） */
.agent-card {
  display: flex;
  flex-direction: column;
  gap: 12px;
  width: 100%;
  padding: 16px;
  text-align: left;
  cursor: pointer;
  background: var(--surface, #262626);
  border: 1px solid var(--border, rgba(255, 255, 255, 0.1));
  border-radius: var(--radius-lg, 12px);
  transition: background var(--dur-fast, 110ms) var(--ease-out, ease);
}

.agent-card:hover {
  background: var(--surface-hover, #2f2f2f);
}

.agent-card:focus-visible {
  outline: 2px solid var(--accent, #ececec);
  outline-offset: 2px;
}

.agent-card__head {
  display: flex;
  align-items: center;
  gap: 12px;
}

/* 头像：方形小片，沿用页面既有的方块语言 */
.agent-card__avatar {
  width: 36px;
  height: 36px;
  flex: none;
  display: inline-flex;
  align-items: center;
  justify-content: center;
  border-radius: var(--radius-md, 8px);
  border: 1px solid var(--border-strong, rgba(255, 255, 255, 0.16));
  background: var(--surface-2, #2b2b2b);
  font-family: var(--font-cond);
  font-size: 13px;
  font-weight: 700;
  letter-spacing: 0.04em;
  color: var(--text, #ececec);
}

.agent-card__who {
  flex: 1;
  min-width: 0;
  display: flex;
  flex-direction: column;
  gap: 2px;
}

.agent-card__name {
  overflow: hidden;
  white-space: nowrap;
  text-overflow: ellipsis;
  font-size: 16px;
  font-weight: 600;
  color: var(--text, #ececec);
}

.agent-card__role {
  overflow: hidden;
  white-space: nowrap;
  text-overflow: ellipsis;
  font-size: 13px;
  color: var(--text-3, #9b9b9b);
}

/* 进行中任务：左侧引线 + 浅底，只在真正有 task_id 时出现 */
.agent-card__live {
  display: flex;
  flex-direction: column;
  gap: 2px;
  padding: 8px 10px;
  border-left: 2px solid var(--accent, #ececec);
  border-radius: 0 var(--radius-sm, 6px) var(--radius-sm, 6px) 0;
  background: var(--accent-tint);
}

.agent-card__live-title {
  font-size: 13px;
  font-weight: 500;
  color: var(--text, #ececec);
}

.agent-card__live-desc {
  overflow: hidden;
  white-space: nowrap;
  text-overflow: ellipsis;
  font-size: 13px;
  color: var(--text-2, #b4b4b4);
}

.agent-card__foot {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 8px;
  padding-top: 12px;
  border-top: 1px solid var(--border, rgba(255, 255, 255, 0.1));
  font-size: 13px;
  color: var(--text-3, #9b9b9b);
}

.agent-card__mem {
  display: inline-flex;
  align-items: center;
  gap: 6px;
  flex: none;
}

.agent-card__mem-dot {
  width: 6px;
  height: 6px;
  border-radius: var(--radius-pill, 999px);
  background: var(--text-4, #7a7a7a);
}

.agent-card__mem.is-on {
  color: var(--st-done);
}

.agent-card__mem.is-on .agent-card__mem-dot {
  background: var(--st-done);
}

.agent-card__last {
  overflow: hidden;
  white-space: nowrap;
  text-overflow: ellipsis;
  color: var(--text-4, #7a7a7a);
}

@media (prefers-reduced-motion: reduce) {
  .agent-card {
    transition: none;
  }
}
</style>