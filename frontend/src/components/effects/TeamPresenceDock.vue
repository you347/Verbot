<script setup lang="ts">
/**
 * 团队在场坞 · AgentAvatar 第四处落点
 *
 * 只在有 Agent 处于 planning/executing/running/retrying/waiting_input/paused 时出现；
 * 最多 4 个头像，按 agent_id 稳定/配置体型；点击进入 Agents 页的多 Agent 面板。
 * 无运行任务时不渲染、不占位。
 */
import { computed } from 'vue'
import { useRouter } from 'vue-router'

import AgentAvatar from '@/components/effects/AgentAvatar.vue'
import {
  derive_agent_avatar_state,
  is_agent_avatar_type
} from '@/components/effects/agentAvatarTypes'
import { useAgentStore } from '@/stores/agent'

const ACTIVE_STATUSES = new Set([
  'planning',
  'executing',
  'running',
  'retrying',
  'waiting_input',
  'paused'
])

const agent_store = useAgentStore()
const router = useRouter()

const active_agents = computed(() =>
  agent_store.agents
    .map((agent) => ({
      ...agent,
      live_status: String(agent_store.realtime_status[agent.id]?.status ?? agent.status ?? '')
    }))
    .filter((agent) => ACTIVE_STATUSES.has(agent.live_status))
    .slice(0, 4)
)

function open_team(): void {
  void router.push('/agents')
}
</script>

<template>
  <div v-if="active_agents.length" class="team-presence" data-team-presence>
    <button
      type="button"
      class="team-presence__head"
      :title="`团队在场：${active_agents.length} 个 Agent 运行中；点击查看`"
      :aria-label="`团队在场：${active_agents.length} 个 Agent 运行中；点击查看`"
      @click="open_team"
    >
      <span v-for="agent in active_agents" :key="agent.id" class="team-presence__item">
        <AgentAvatar
          :agent-id="agent.id"
          :name="agent.name"
          :type="is_agent_avatar_type(agent.avatar_type) ? agent.avatar_type : null"
          :color="agent.avatar_color || null"
          :state="derive_agent_avatar_state(agent.live_status)"
          :size="28"
        />
      </span>
    </button>
    <span class="team-presence__count">{{ active_agents.length }}</span>
  </div>
</template>

<style scoped>
.team-presence {
  position: fixed;
  right: 20px;
  /* GooeyDock 占 42–186px；在场坞叠在它上方 */
  bottom: 198px;
  z-index: 19;
  display: flex;
  flex-direction: column;
  align-items: center;
  gap: 4px;
}

.team-presence__head {
  display: flex;
  flex-direction: column;
  gap: 4px;
  padding: 4px;
  border: 1px solid var(--border, rgba(255, 255, 255, 0.1));
  border-radius: 16px;
  background: var(--glass-bg, rgba(30, 30, 30, 0.82));
  backdrop-filter: blur(var(--glass-blur, 12px));
  -webkit-backdrop-filter: blur(var(--glass-blur, 12px));
  cursor: pointer;
}

.team-presence__head:hover {
  border-color: var(--border-strong, rgba(255, 255, 255, 0.18));
}

.team-presence__head:focus-visible {
  outline: 2px solid var(--accent, #ececec);
  outline-offset: 2px;
}

.team-presence__item {
  display: block;
  line-height: 0;
}

.team-presence__count {
  font-size: 10px;
  font-variant-numeric: tabular-nums;
  color: var(--text-3, #9b9b9b);
}

@media (max-width: 767px) {
  .team-presence {
    display: none;
  }
}
</style>
