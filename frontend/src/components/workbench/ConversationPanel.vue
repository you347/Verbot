<script setup lang="ts">
/**
 * 本文件用途：工作台中栏 —— 任务头 + 会话流（用户气泡 / Agent 消息 / 工具调用卡）+ 执行步骤。
 * 依据契约：
 *   - contracts/openapi/java-api.yaml（TaskDetail：title/status/command_mode/workspace_path/steps）
 *   - contracts/ws/events.md 5.3（conversation_message：role/content/metadata）5.2（task_progress）
 * 参考实现：fronted_example/src/views/WorkbenchView.vue（布局与视觉权威）
 * 数据来源：全部由父级传入（真实接口 + WS 增量），本组件不取数、不造数。
 */
import { computed } from 'vue'
import StatusBadge from '@/components/StatusBadge.vue'
import { format_time_hm } from '@/utils/format'
import ToolCallCard from './ToolCallCard.vue'
import ThinkingChain from './ThinkingChain.vue'
import { buildThinkingChain } from './thinkingChainMapper'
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

/** 执行步骤 → 思考链视图（真实 TaskDetail.steps，含分层/类型/标签；P2.7） */
const thinking = computed(() => buildThinkingChain(props.steps))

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

      <template v-for="m in messages" :key="m.id">
        <div v-if="m.role === 'user'" class="msg user">
          <div class="msg__head mono">你 <span class="msg__time">{{ format_time_hm(m.created_at) }}</span></div>
          <div class="msg__bubble">{{ m.content }}</div>
        </div>

        <div v-else-if="m.role === 'tool'" class="msg agent">
          <div class="msg__head mono">
            <span class="agent-badge">A</span> 工具
            <span class="msg__time">{{ format_time_hm(m.created_at) }}</span>
          </div>
          <ToolCallCard :tool="String(m.metadata?.tool_name || 'tool')" :target="m.content" status="done" />
        </div>

        <div v-else class="msg agent">
          <div class="msg__head mono">
            <span class="agent-badge">A</span> Agent
            <span class="msg__time">{{ format_time_hm(m.created_at) }}</span>
          </div>
          <div class="msg__text">{{ m.content }}</div>
        </div>
      </template>

      <!-- 执行步骤（真实：TaskDetail.steps）→ 思考链时间线（分层/类型/标签；P2.7） -->
      <div v-if="header && thinking.steps.length" class="steps">
        <ThinkingChain
          :steps="thinking.steps"
          :is_thinking="thinking.is_thinking"
          :duration="thinking.duration"
        />
      </div>

      <div v-else-if="header" class="steps__empty mono">
        尚无执行步骤。plan 模式下将推送计划审核事件，取回后在此展示。
      </div>
    </div>
  </section>
</template>

<style scoped>
.wb-center {
  flex: 1;
  min-width: 0;
  display: flex;
  flex-direction: column;
  padding: 12px 16px 0;
  gap: 12px;
  overflow: hidden;
}

.wb-center__state {
  font-size: 13px;
  color: var(--text-3);
  padding: 6px 2px;
}
.wb-center__state.is-error {
  color: var(--st-error);
}
.wb-center__empty {
  font-size: 13px;
  color: var(--text-3);
  padding: 12px 2px;
  line-height: 1.7;
}

.task-bar {
  display: flex;
  align-items: center;
  gap: 10px;
  flex-wrap: wrap;
  padding-bottom: 10px;
  border-bottom: 1px solid var(--border);
  flex-shrink: 0;
}
.task-bar__title {
  font-weight: 700;
  font-size: 15px;
}
.task-bar__id {
  font-size: 11px;
  color: var(--st-running);
}
.task-bar__mode {
  display: inline-flex;
  gap: 4px;
  margin-left: auto;
}
.mode {
  padding: 4px 10px;
  border-radius: 999px;
  font-size: 12px;
  color: var(--text-3);
  border: 1px solid var(--border);
}
.mode.on {
  background: var(--accent-tint);
  color: var(--accent-text);
  border-color: transparent;
}

.stream {
  flex: 1;
  overflow-y: auto;
  display: flex;
  flex-direction: column;
  gap: 16px;
  padding: 4px 2px 12px;
}

.msg {
  display: flex;
  flex-direction: column;
}
.msg__head {
  font-size: 12px;
  color: var(--text-3);
  margin-bottom: 6px;
  display: flex;
  align-items: center;
  gap: 7px;
}
.msg__time {
  color: var(--text-4);
}
.agent-badge {
  width: 18px;
  height: 18px;
  border-radius: 5px;
  background: var(--accent);
  color: var(--text-inverse);
  display: inline-flex;
  align-items: center;
  justify-content: center;
  font-size: 10px;
  font-weight: 700;
}
.msg__bubble {
  display: inline-block;
  align-self: flex-start;
  background: var(--surface-2);
  border-radius: var(--radius-md);
  padding: 10px 14px;
  line-height: 1.6;
  max-width: 76ch;
}
.msg__text {
  line-height: 1.75;
  white-space: pre-line;
  color: var(--text);
}

.steps {
  display: flex;
  flex-direction: column;
  gap: 10px;
}
.steps__empty {
  font-size: 12px;
  color: var(--text-3);
}
</style>