<script setup lang="ts">
/**
 * AgentAvatar · 智能体头像（bot-avatars 1:1）
 *
 * 用于：子智能体执行面板 / 会话顶栏 / Agent 身份卡 / 团队在场坞。
 * 体型/颜色优先取 Agent 配置，缺省按 id/name 稳定派生；状态由真实任务状态传入。
 */
import { computed, ref } from 'vue'

import ReactIsland from '@/components/react/ReactIsland.vue'
import { useEffectTheme } from '@/composables/useEffectTheme'
import {
  derive_agent_avatar_seed,
  derive_agent_avatar_type,
  type AgentAvatarState,
  type AgentAvatarType
} from './agentAvatarTypes'

const props = withDefaults(
  defineProps<{
    agentId?: number | null
    name?: string
    type?: AgentAvatarType | null
    color?: string | null
    state?: AgentAvatarState
    size?: number
    interactive?: boolean
    paused?: boolean
  }>(),
  {
    agentId: null,
    name: '',
    type: null,
    color: null,
    state: 'default',
    size: 40,
    interactive: false,
    paused: false
  }
)

const emit = defineEmits<{ error: [unknown] }>()
const theme = useEffectTheme()
const failed = ref(false)

/** module loader 必须稳定 */
const load_avatar = () => import('@/react/effects/AgentAvatarIsland')

const resolved_type = computed<AgentAvatarType>(
  () => props.type ?? derive_agent_avatar_type(props.agentId ?? props.name)
)

const island_props = computed(() => ({
  type: resolved_type.value,
  state: props.state,
  size: props.size,
  color: props.color || undefined,
  theme: theme.value,
  interactive: props.interactive,
  paused: props.paused,
  seed: derive_agent_avatar_seed(props.agentId ?? props.name)
}))

const fallback_text = computed(() => (props.name || 'A').trim().slice(0, 2).toUpperCase())

function on_error(error: unknown): void {
  failed.value = true
  emit('error', error)
}
</script>

<template>
  <ReactIsland
    v-if="!failed"
    :module="load_avatar"
    :component-props="island_props"
    class="agent-avatar-host"
    @error="on_error"
  />
  <span
    v-else
    class="agent-avatar-fallback"
    role="img"
    :aria-label="name || 'Agent'"
    :title="name || 'Agent'"
    :style="{
      width: `${size}px`,
      height: `${size}px`,
      fontSize: `${Math.max(10, Math.round(size * 0.32))}px`
    }"
  >
    {{ fallback_text }}
  </span>
</template>

<style scoped>
.agent-avatar-host {
  display: inline-flex;
  align-items: center;
  justify-content: center;
  flex: none;
  line-height: 0;
}

.agent-avatar-fallback {
  display: inline-flex;
  align-items: center;
  justify-content: center;
  flex: none;
  border-radius: 50%;
  background: var(--surface-3, #303030);
  color: var(--text, #ececec);
  font-weight: 600;
  letter-spacing: 0.02em;
  user-select: none;
}
</style>
