<script setup lang="ts">
/**
 * 本文件用途：Agent 状态标记（面板、卡片、列表通用）。
 * 依据契约：
 *   - contracts/ws/events.md 5.1（status 枚举：idle/running/waiting_input/error/done）
 *   - contracts/mqtt/topics.md 3.4（LED 状态对照表，颜色与语义保持一致）
 * 主要责任：按状态渲染标记 —— 带文字时是一枚"印章"（方框 + 全大写），
 *           不带文字时是一个方形色标（制图世界里没有圆角图标）。
 * 说明：中文标签与颜色统一取自 utils/status.ts（引用 theme.css 的 --st-* 令牌），组件内不硬编码色值。
 */
import { computed, nextTick, ref, watch } from 'vue'
import type { AgentStatus } from '@/api/agent'
import { status_meta } from '@/utils/status'

const props = withDefaults(
  defineProps<{
    /** Agent 状态（枚举见 events.md 5.1） */
    status?: AgentStatus | string
    /** 是否显示状态印章（而非仅色标） */
    show_text?: boolean
  }>(),
  {
    status: 'idle',
    show_text: false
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

const isRunning = computed(() => props.status === 'running')

/**
 * 状态变化时盖一次章。
 * 首次渲染不触发（watch 默认非 immediate）—— 一进页面满屏盖章是噪音，
 * 只有"状态真的变了"才值得一次动作。
 */
const stamping = ref(false)

watch(
  () => props.status,
  async () => {
    stamping.value = false
    await nextTick()
    // 下一帧再加类，确保动画能重新播放（同类名连续添加不会重启动画）
    requestAnimationFrame(() => {
      stamping.value = true
    })
  }
)

function on_stamp_end(): void {
  stamping.value = false
}
</script>

<template>
  <span
    v-if="show_text"
    class="stamp"
    :class="[tone_class, { 'is-stamping': stamping }]"
    :title="meta.label"
    @animationend="on_stamp_end"
  >
    <i class="stamp__mark" :class="{ 'stamp__mark--pulse': isRunning }" />
    {{ meta.label }}
  </span>
  <span v-else class="status-mark" :title="meta.label">
    <i class="status-mark__sq" :class="{ 'status-mark__sq--pulse': isRunning }" :style="{ backgroundColor: meta.color }" />
  </span>
</template>

<style scoped>
/* 印章：与 theme.css 的 .stamp 同构，此处只补内部色标 */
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

/* 无文字时：方形色标 */
.status-mark {
  display: inline-flex;
  align-items: center;
}
.status-mark__sq {
  width: 7px;
  height: 7px;
  flex: none;
  border-radius: 0;
}
.status-mark__sq--pulse {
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
