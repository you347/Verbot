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
import { format_datetime } from '@/utils/format'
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
  return format_datetime(props.agent.last_run_at, '暂无运行记录')
})

/** Skill 文本：详情已加载则显示真实数量，否则占位「—」 */
const skill_text = computed(() => (props.detail ? `${props.detail.skills.length} Skill` : '— Skill'))
</script>

<template>
  <button
    v-ripple
    v-tilt="2"
    class="card card--hover agent-card"
    type="button"
    @click="emit('open', agent.id)"
  >
    <!-- 图幅头：图号 + 状态章，像一张图纸的角标 -->
    <div class="agent-card__strip">
      <span class="agent-card__no mono">№ {{ String(agent.id).padStart(3, '0') }}</span>
      <StatusBadge :status="status" />
    </div>

    <div class="agent-card__head">
      <span class="agent-card__avatar mono">{{ avatar_text }}</span>
      <div class="agent-card__who">
        <div class="agent-card__name">{{ agent.name }}</div>
        <div class="agent-card__role">{{ agent.role_description || '—' }}</div>
      </div>
    </div>

    <div class="agent-card__current">
      <div class="agent-card__cur-title">{{ info_title }}</div>
      <div class="agent-card__cur-desc mono">{{ info_desc }}</div>
    </div>

    <div class="agent-card__foot mono">
      <span>API {{ api_key_mask || '—' }}</span>
      <span>{{ skill_text }} · 记忆 {{ agent.memory_enabled ? 'ON' : 'OFF' }}</span>
    </div>
  </button>
</template>

<style scoped>
/*
 * Agent 卡片 = 一张图幅：顶部角标（图号 + 状态章）、中段身份、下段当前任务、底部字段栏。
 * 外框（圆角 / 阴影 / 上浮）交给全局 .card 与 .card--hover，这里只管内容与色阶分区。
 */
.agent-card {
  display: flex;
  flex-direction: column;
  width: 100%;
  padding: 0;
  text-align: left;
  cursor: pointer;
  overflow: hidden;
  transition: background var(--dur-mid) var(--ease-out);
}
.agent-card:hover {
  background: var(--surface-hover);
}

/* 角标条：靠色阶与主体分开，不画线 */
.agent-card__strip {
  display: flex;
  align-items: center;
  justify-content: space-between;
  padding: var(--sp-2) var(--sp-3);
  background: var(--surface-2);
}
.agent-card__no {
  font-size: var(--fs-nano);
  letter-spacing: 0.14em;
  color: var(--text-3);
}

.agent-card__head {
  display: flex;
  align-items: center;
  gap: var(--sp-3);
  padding: var(--sp-3);
}

/* 头像：方形小片 —— 高定制世界里同样不做圆形头像 */
.agent-card__avatar {
  width: 32px;
  height: 32px;
  flex-shrink: 0;
  border-radius: var(--radius-sm);
  border: 1px solid var(--border-strong);
  background: var(--surface-2);
  color: var(--text);
  display: inline-flex;
  align-items: center;
  justify-content: center;
  font-family: var(--font-cond);
  font-weight: var(--fw-bold);
  font-size: var(--fs-sm);
  letter-spacing: 0.04em;
}

.agent-card__who {
  flex: 1;
  min-width: 0;
}

.agent-card__name {
  font-size: var(--fs-md);
  font-weight: var(--fw-semibold);
  color: var(--text);
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}

.agent-card__role {
  margin-top: 2px;
  font-size: var(--fs-xs);
  color: var(--text-3);
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}

/* 当前任务：左侧 2px 引线，表示"这一条正在被标注" */
.agent-card__current {
  margin: 0 var(--sp-3) var(--sp-3);
  padding: var(--sp-2) var(--sp-3);
  border-left: 2px solid var(--border-accent);
  background: var(--accent-tint);
}
.agent-card__cur-title {
  font-size: var(--fs-xs);
  font-weight: var(--fw-medium);
  color: var(--text-2);
}
.agent-card__cur-desc {
  margin-top: var(--sp-1);
  /* 当前任务摘要决定"这个 agent 现在在干什么"，不许降到微读数档 */
  font-size: var(--fs-xs);
  letter-spacing: 0.02em;
  color: var(--text-3);
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}

/* 底部字段栏：色阶分区，不描线。字段是要拿来核对的，读得清优先于小 */
.agent-card__foot {
  display: flex;
  justify-content: space-between;
  gap: var(--sp-2);
  padding: var(--sp-2) var(--sp-3);
  background: var(--surface-2);
  font-size: var(--fs-xs);
  letter-spacing: 0.02em;
  color: var(--text-3);
}
</style>
