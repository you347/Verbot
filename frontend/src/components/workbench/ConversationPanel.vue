<script setup lang="ts">
/**
 * 本文件用途：工作台中栏 —— 任务头 + 会话流（用户气泡 / Agent 消息 / 工具调用卡）+ 执行步骤。
 * 依据契约：
 *   - contracts/openapi/java-api.yaml（TaskDetail：title/status/command_mode/workspace_path/steps）
 *   - contracts/ws/events.md 5.3（conversation_message：role/content/metadata）5.2（task_progress）
 * 参考实现：fronted_example/src/views/WorkbenchView.vue（布局与视觉权威）
 * 数据来源：全部由父级传入（真实接口 + WS 增量），本组件不取数、不造数。
 */
import { computed, onMounted, ref, watch } from 'vue'
import StatusBadge from '@/components/StatusBadge.vue'
import { format_time_hm } from '@/utils/format'
import ToolCallCard from './ToolCallCard.vue'
import ThinkingChain from './ThinkingChain.vue'
import { buildThinkingChain } from './thinkingChainMapper'
import type { ThinkingStep } from './thinkingChain.types'
import type { WorkbenchMessage, WorkbenchStep, WorkbenchTaskHeader } from './types'

const props = withDefaults(
  defineProps<{
    /** 任务头（null 表示当前无选中任务） */
    header?: WorkbenchTaskHeader | null
    /** 当前任务会话消息（已按 task_id 过滤） */
    messages?: WorkbenchMessage[]
    /** 当前任务执行步骤（TaskDetail.steps） */
    steps?: WorkbenchStep[]
    /** 实时进度所在步骤序号（WS task_progress.step_order），其余步骤不显示进度 */
    live_step_order?: number | null
    /** 实时进度 0-100 */
    live_progress?: number | null
    loading?: boolean
    error?: string
  }>(),
  {
    header: null,
    messages: () => [],
    steps: () => [],
    live_step_order: null,
    live_progress: null,
    loading: false,
    error: ''
  }
)

/**
 * 落笔只给"真正新到的那一条"。
 * 打开一个历史任务时整屏消息是同时挂载的 —— 那时全部播放会变成噪音；
 * 而 WS 增量到达时，只有最后一条是"刚画上去的"。
 */
const mounted_last_id = ref<number | string | null>(null)

onMounted(() => {
  mounted_last_id.value = props.messages.at(-1)?.id ?? null
})

// 切换任务时重置基准，否则新任务的最后一条会被误判为"新到"
watch(
  () => props.header?.id,
  () => {
    mounted_last_id.value = props.messages.at(-1)?.id ?? null
  }
)

/** 最后一条是否为新到（决定是否播放落笔） */
const last_is_new = computed(() => {
  const last = props.messages.at(-1)
  return !!last && last.id !== mounted_last_id.value
})

/**
 * 执行步骤 → 思考链视图（真实 TaskDetail.steps，含分层/类型/标签；P2.7）。
 * 若步骤未带 `duration_ms`，用任务的起止时间兜底，避免显示「用时 0 秒」。
 */
const thinking = computed(() => {
  const view = buildThinkingChain(props.steps)
  if (view.duration > 0) return view
  const started = props.header?.started_at
  if (!started) return view
  const start_ms = new Date(started).getTime()
  const end_ms = props.header?.completed_at
    ? new Date(props.header.completed_at).getTime()
    : Date.now()
  const seconds = Math.max(0, Math.round((end_ms - start_ms) / 1000))
  return seconds > 0 ? { ...view, duration: seconds } : view
})

/** 终态任务：思考过程一定已结束（兜底，避免后端漏更新某步状态导致计时器一直跑） */
const TERMINAL_STATUSES = ['done', 'error', 'cancelled', 'failed']

/**
 * 本轮（当前任务）第一条 assistant 消息的下标。
 * 注意必须限定 `task_id === header.id`：会话流可能含上一轮上文，
 * 否则思考链会错插到上一轮的回答上方。
 */
const first_assistant_index = computed(() =>
  props.messages.findIndex(
    (m) => m.role === 'assistant' && m.task_id === props.header?.id
  )
)

/**
 * 是否仍在思考。
 *
 * 三个信号按可靠性排序：
 *  1. 已收到本轮助手回复 → 必然结束（**最实时**：回答已产生，不必等任务状态回调落库）；
 *  2. 任务处于终态 → 必然结束；
 *  3. 否则看步骤里是否仍有执行中的（mapper 判定）。
 */
const is_thinking = computed(() => {
  if (first_assistant_index.value >= 0) return false
  if (TERMINAL_STATUSES.includes(String(props.header?.status ?? ''))) return false
  return thinking.value.is_thinking
})

/**
 * 展示用步骤：思考已结束时，把数据仍标为 `active` 的步骤按「已完成」渲染。
 * 纯视觉兜底 —— WS 增量可能只推过 running，没有对应的完成事件。
 */
const display_steps = computed(() => {
  if (is_thinking.value) return thinking.value.steps
  const finish = (step: ThinkingStep): ThinkingStep => {
    const children = step.children?.map(finish)
    if (step.status !== 'active') {
      return children ? { ...step, children } : step
    }
    return {
      ...step,
      status: 'completed',
      icon: 'check-circle',
      ...(children ? { children } : {})
    }
  }
  return thinking.value.steps.map(finish)
})

/** 有步骤可展示 */
const has_thinking = computed(() => thinking.value.steps.length > 0)

/**
 * 是否「本轮任务」的起点（用于在上文与当前轮之间插入分隔线）。
 * 条件：与上一条消息属于不同 task，且本条已属于当前任务。
 */
function is_round_start(index: number): boolean {
  if (index === 0) return false
  const prev = props.messages[index - 1]
  const cur = props.messages[index]
  return prev.task_id !== cur.task_id && cur.task_id === props.header?.id
}

/** 命令模式中文标签（契约枚举 plan / goal） */
const MODE_LABEL: Record<string, string> = {
  plan: '计划优先',
  goal: '自主完成'
}
</script>

<template>
  <section class="wb-center">
    <!-- 加载 / 失败 可见状态 -->
    <div v-if="loading" class="wb-center__state">加载任务详情中…</div>
    <div v-else-if="error" class="wb-center__state is-error">加载失败：{{ error }}</div>

    <!-- 任务头 -->
    <div v-if="header" class="task-bar">
      <span class="task-bar__title">{{ header.title || `任务 #${header.id}` }}</span>
      <span class="task-bar__id mono">任务 #{{ header.id }}</span>
      <StatusBadge :status="header.status" />
      <span v-if="header.model_name" class="chip mono">{{ header.model_name }}</span>
      <span v-for="s in header.skills" :key="s.id" class="chip mono">{{ s.skill_code }}</span>
      <span class="chip mono">{{ header.workspace_path || '未设置工作区' }}</span>
      <span class="task-bar__mode">
        <span class="mode" :class="{ on: header.command_mode === 'plan' }">
          <span class="mono">plan</span> 计划优先
        </span>
        <span class="mode" :class="{ on: header.command_mode === 'goal' }">
          <span class="mono">goal</span> 自主完成
        </span>
      </span>
    </div>

    <!-- 会话流 -->
    <div class="stream">
      <div v-if="!header && !loading" class="wb-center__empty">
        暂无选中任务。可在左栏「对话」中选择，或点击「+ 新建任务」创建。
      </div>

      <template v-for="(m, idx) in messages" :key="m.id">
        <!-- 轮次分隔：上一轮上文 → 本轮（会话延续可见，但边界清晰） -->
        <div v-if="is_round_start(idx)" class="round-divider">
          <span class="round-divider__line" aria-hidden="true" />
          <span class="round-divider__text mono">本轮 · 任务 #{{ m.task_id }}</span>
          <span class="round-divider__line" aria-hidden="true" />
        </div>

        <!-- 思考链：插在**第一条助手消息上方**（参考 DeepSeek：先思考、后回答） -->
        <ThinkingChain
          v-if="idx === first_assistant_index && has_thinking"
          :steps="display_steps"
          :is_thinking="is_thinking"
          :duration="thinking.duration"
          class="thinking-slot"
        />

        <div
          v-if="m.role === 'user'"
          class="msg user"
          :class="{ 'is-past': m.task_id !== header?.id, 'draw-in': last_is_new && idx === messages.length - 1 }"
        >
          <div class="msg__head mono">你 <span class="msg__time">{{ format_time_hm(m.created_at) }}</span></div>
          <div class="msg__bubble">{{ m.content }}</div>
        </div>

        <div
          v-else-if="m.role === 'tool'"
          class="msg agent"
          :class="{ 'is-past': m.task_id !== header?.id, 'draw-in': last_is_new && idx === messages.length - 1 }"
        >
          <div class="msg__head mono">
            <span class="agent-badge">A</span> 工具
            <span class="msg__time">{{ format_time_hm(m.created_at) }}</span>
          </div>
          <ToolCallCard :tool="String(m.metadata?.tool_name || 'tool')" :target="m.content" status="done" />
        </div>

        <div
          v-else
          class="msg agent"
          :class="{ 'is-past': m.task_id !== header?.id, 'draw-in': last_is_new && idx === messages.length - 1 }"
        >
          <div class="msg__head mono">
            <span class="agent-badge">A</span> Agent
            <span class="msg__time">{{ format_time_hm(m.created_at) }}</span>
          </div>
          <div class="msg__text">{{ m.content }}</div>
        </div>
      </template>

      <!-- 任务进行中（尚无助手消息）时，思考链落在流末尾 -->
      <ThinkingChain
        v-if="header && has_thinking && first_assistant_index === -1"
        :steps="display_steps"
        :is_thinking="is_thinking"
        :duration="thinking.duration"
        class="thinking-slot"
      />

      <div
        v-if="header && !has_thinking && !messages.length"
        class="steps__empty mono"
      >
        尚无执行步骤。plan 模式下将推送计划审核事件，取回后在此展示。
      </div>
    </div>
  </section>
</template>

<style scoped>
/*
 * 会话区（制图世界）：
 *   - 任务头用 2px 主线收口，标题 Barlow 600，元信息等宽全大写；
 *   - 消息不做"聊天气泡"，改成带左侧引线标记的记录块 —— 这是记录，不是对话；
 *   - 轮次分隔是一条带文字的细线，像图纸上的分页线。
 */
.wb-center {
  flex: 1;
  min-width: 0;
  display: flex;
  flex-direction: column;
  overflow: hidden;
}

.wb-center__state {
  padding: var(--sp-4) var(--sp-5);
  font-size: var(--fs-base);
  color: var(--text-3);
}
.wb-center__state.is-error {
  color: var(--st-error);
}
.wb-center__empty {
  flex: 1;
  display: grid;
  place-items: center;
  padding: var(--sp-6);
  font-size: var(--fs-base);
  color: var(--text-3);
}

/* 任务头：用色阶 + 投影和下方对话区分层，不再画一条 border-strong */
.task-bar {
  display: flex;
  align-items: flex-end;
  justify-content: space-between;
  gap: var(--sp-3);
  padding: var(--sp-3) var(--sp-5) var(--sp-3);
  background: var(--surface);
  box-shadow: var(--shadow-sm);
  flex-wrap: wrap;
}
.task-bar__title {
  font-family: var(--font-latin);
  font-weight: var(--fw-semibold);
  font-size: var(--fs-lg);
  letter-spacing: -0.005em;
  color: var(--text);
  line-height: 1.25;
}
.task-bar__id {
  font-family: var(--font-mono);
  /* 「任务 #」是中文，不是编号记号 */
  font-size: var(--fs-xs);
  letter-spacing: 0.04em;
  color: var(--text-3);
}
.task-bar__mode {
  display: flex;
  align-items: center;
  gap: var(--sp-1);
}

/* 模式标记：方形、全大写、等宽 */
.mode {
  padding: var(--sp-1) var(--sp-2);
  border-radius: var(--radius-sm);
  font-family: var(--font-mono);
  /* 芯片里跟着 plan/goal 的是中文（计划优先 / 自主完成） */
  font-size: var(--fs-xs);
  letter-spacing: 0.04em;
  text-transform: uppercase;
  color: var(--text-3);
  border: 1px solid var(--border);
  transition:
    color var(--dur-mid) var(--ease-out),
    border-color var(--dur-mid) var(--ease-out),
    background var(--dur-mid) var(--ease-out);
}
.mode.on {
  color: var(--accent-text);
  border-color: var(--border-accent);
  background: var(--accent-tint);
}

/* 消息流 */
.stream {
  flex: 1;
  overflow-y: auto;
  padding: var(--sp-4) var(--sp-5) var(--sp-2);
  display: flex;
  flex-direction: column;
  gap: var(--sp-3);
}

.msg {
  position: relative;
  display: flex;
  flex-direction: column;
  gap: var(--sp-1);
  padding-left: var(--sp-3);
  border-left: 2px solid var(--border);
}
/* 用户消息：引线变主色，位置右移，与 Agent 记录区分 */
.msg.is-user {
  border-left-color: var(--accent);
}
.msg.is-past {
  opacity: 0.72;
}

.msg__head {
  display: flex;
  align-items: center;
  gap: var(--sp-2);
  font-size: var(--fs-sm);
  color: var(--text-3);
}
.msg__time {
  font-family: var(--font-mono);
  font-size: var(--fs-micro);
  letter-spacing: 0.04em;
  color: var(--text-4);
}

/* 说话者标记：方框 + 全大写，像图例里的符号 */
.agent-badge {
  display: inline-flex;
  align-items: center;
  padding: 1px var(--sp-1);
  border: 1px solid var(--border-strong);
  border-radius: var(--radius-sm);
  font-family: var(--font-cond);
  font-size: var(--fs-nano);
  font-weight: var(--fw-bold);
  letter-spacing: 0.14em;
  text-transform: uppercase;
  color: var(--text-2);
}
.msg.is-user .agent-badge {
  border-color: var(--border-accent);
  color: var(--accent-text);
}

.msg__bubble {
  align-self: flex-start;
  max-width: 78ch;
  background: var(--surface);
  border-radius: var(--radius-lg);
  box-shadow: var(--shadow-card);
  padding: var(--sp-2) var(--sp-3);
  font-size: var(--fs-md);
  line-height: var(--lh-base);
  color: var(--text);
}
.msg.is-user .msg__bubble {
  background: var(--accent-tint);
}
.msg__text {
  white-space: pre-wrap;
  word-break: break-word;
}

.thinking-slot {
  margin-top: 2px;
}

/* 轮次分隔：一条带文字的细线 */
.round-divider {
  display: flex;
  align-items: center;
  gap: var(--sp-2);
  margin: var(--sp-1) 0;
}
.round-divider__line {
  flex: 1;
  height: 1px;
  background: var(--border);
}
.round-divider__text {
  font-family: var(--font-mono);
  /* 「本轮 · 任务 #」是中文分节线，nano 留给拉丁记号 */
  font-size: var(--fs-xs);
  letter-spacing: 0.06em;
  text-transform: uppercase;
  color: var(--text-4);
  white-space: nowrap;
}

.steps__empty {
  padding: var(--sp-2) var(--sp-3);
  border: 1px dashed var(--border);
  border-radius: var(--radius-sm);
  font-size: var(--fs-sm);
  color: var(--text-3);
}
</style>
