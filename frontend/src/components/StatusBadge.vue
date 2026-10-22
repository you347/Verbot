<script setup lang="ts">
/**
 * 本文件用途：Agent 状态徽章（智能体管理页专用展示元件）。
 * 依据契约：contracts/ws/events.md 5.1 / contracts/openapi/java-api.yaml AgentListItem.status
 * 主要责任：把后端状态枚举渲染为一枚印章（与 StatusDot 同构），状态变化时盖一次章。
 * 说明：状态色与中文标签统一取自 utils/status.ts，组件内不硬编码任何色值或文案。
 */
import { computed, nextTick, ref, watch } from 'vue'
import { status_meta } from '@/utils/status'

const props = withDefaults(
  defineProps<{
    /** 后端状态枚举（idle / running / waiting_input / done / error 等） */
    status?: string
    /** 覆盖默认标签文案；缺省使用状态的中文名 */
    label?: string
  }>(),
  {
    status: 'idle',
    label: ''
  }
)

const meta = computed(() => status_meta(String(props.status)))

/** 状态 → 印章语义类（与 theme.css 的 .stamp.is-* 对应） */
const tone_class = computed(() => {
  const s = String(props.status)
  if (s === 'running' || s === 'planning' || s === 'executing' || s === 'retrying') {
    return 'is-running'
  }
  if (s === 'waiting_input' || s === 'waiting') {
    return 'is-waiting_input'
  }
  if (s === 'done') {
    return 'is-done'
  }
  if (s === 'error' || s === 'failed') {
    return 'is-error'
  }
  return 'is-idle'
})

const is_running = computed(() => props.status === 'running')

/** 状态变化时盖一次章（首次渲染不触发） */
const stamping = ref(false)

watch(
  () => props.status,
  async () => {
    stamping.value = false
    await nextTick()
    requestAnimationFrame(() => {
      stamping.value = true
    })
  }
)
</script>

<template>
  <span
    class="stamp"
    :class="[tone_class, { 'is-stamping': stamping }]"
    :title="meta.label"
    @animationend="stamping = false"
  >
    <i class="stamp__mark" :class="{ 'stamp__mark--pulse': is_running }" />
    {{ label || meta.label }}
  </span>
</template>

<style scoped>
.stamp {
  display: inline-flex;
  align-items: center;
  gap: 5px;
  padding: 2px 7px;
  border: 1.5px solid currentColor;
  border-radius: var(--radius-sm);
  font-family: var(--font-cond);
  font-size: 10.5px;
  font-weight: var(--fw-bold);
  letter-spacing: 0.14em;
  text-transform: uppercase;
  line-height: 1.5;
  white-space: nowrap;
  opacity: 0.94;
}
.stamp.is-idle {
  color: var(--st-idle);
}
.stamp.is-running {
  color: var(--st-running);
}
.stamp.is-waiting_input {
  color: var(--st-waiting);
}
.stamp.is-done {
  color: var(--st-done);
}
.stamp.is-error {
  color: var(--st-error);
}

.stamp__mark {
  width: 5px;
  height: 5px;
  flex: none;
  border-radius: 50%;
  background: currentColor;
}
.stamp__mark--pulse {
  animation: stamp-pulse 1.4s ease-in-out infinite;
}

/* 盖章：从大到小压下来，纯减速（不用弹性） */
@keyframes stamp-press {
  0% {
    transform: scale(1.45) rotate(-3deg);
    opacity: 0;
  }
  55% {
    opacity: 1;
  }
  100% {
    transform: scale(1) rotate(0deg);
    opacity: 0.94;
  }
}
.stamp.is-stamping {
  animation: stamp-press 300ms cubic-bezier(0.16, 1, 0.3, 1) both;
}

@keyframes stamp-pulse {
  0%,
  100% {
    opacity: 1;
  }
  50% {
    opacity: 0.3;
  }
}
</style>
