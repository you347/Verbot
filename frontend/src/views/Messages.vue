<script setup lang="ts">
/**
 * 本文件用途：消息中心（统一收件箱：通知 + 各 Agent 会话）。
 * 依据契约：contracts/openapi/java-api.yaml（第十节 notification / 第八节 conversation）
 * 形态：列表型（时间线）—— 未读加粗 + 左侧状态圆点 + 已读/未读分组
 * 说明：通知列表与会话流都由 store 一次取全，服务端没有分页参数，因此本页不画分页条（不伪造分页）。
 */
import { computed, onMounted, ref } from 'vue'
import { useRouter } from 'vue-router'
import { useAgentStore } from '@/stores/agent'
import EmptyState from '@/components/EmptyState.vue'
import Skeleton from '@/components/Skeleton.vue'
import { useTaskStore } from '@/stores/task'
import { useNotificationStore } from '@/stores/notification'
import { format_relative_time } from '@/utils/format'
import { useStreamFollow } from '@/composables/useStreamFollow'
import PageHeader from '@/components/pages/PageHeader.vue'
import FilterBar from '@/components/pages/FilterBar.vue'
import type { NotificationItem } from '@/api/notification'

const router = useRouter()
const agent_store = useAgentStore()
const task_store = useTaskStore()
const notification_store = useNotificationStore()

/** 当前来源：'notifications' 或 Agent id */
const source = ref<'notifications' | number>('notifications')
const stream_loading = ref(false)
/** 通知的已读筛选：全部 / 仅未读 */
const read_filter = ref<'all' | 'unread'>('all')

const agent_options = computed(() => agent_store.agents)
const messages = computed(() => task_store.messages)

/**
 * 会话流容器与智能跟随。
 * 通知流不接：它是 newest-on-top 的收件箱，
 * 「贴底才跟」的语义在那儿会把人拽到底部去，反而干扰阅读。
 */
const stream_ref = ref<HTMLElement | null>(null)
const { show_jump, jump_to_latest } = useStreamFollow(stream_ref)

/** 通知类型 → 角标 */
const TYPE_BADGE: Record<string, string> = {
  agent_error: 'ERR',
  task_done: 'DONE',
  waiting_input: 'WAIT'
}
function type_badge(type: string): string {
  return TYPE_BADGE[type] ?? 'INFO'
}
function type_tone(type: string): string {
  if (type === 'agent_error') return 'is-error'
  if (type === 'task_done') return 'is-done'
  if (type === 'waiting_input') return 'is-waiting'
  return 'is-idle'
}

/** 会话角色 → 显示名 */
const ROLE_LABEL: Record<string, string> = {
  user: '我',
  assistant: 'Agent',
  system: '系统',
  tool: '工具'
}
function role_label(role: string): string {
  return ROLE_LABEL[role] ?? role
}

const current_title = computed(() => {
  if (source.value === 'notifications') return '通知'
  return agent_options.value.find((a) => a.id === source.value)?.name ?? '会话'
})

/** 已读 / 未读分组（数据全部来自 store，不做假条目） */
const unread_notices = computed(() => notification_store.notifications.filter((n) => !n.is_read))
const read_notices = computed(() => notification_store.notifications.filter((n) => n.is_read))
const unread_visible = computed(() => unread_notices.value)
const read_visible = computed(() => (read_filter.value === 'unread' ? [] : read_notices.value))

const source_options = computed(() => [
  { label: '通知', value: 'notifications' as const },
  ...agent_options.value.map((agent) => ({ label: `${agent.name} 的会话`, value: agent.id }))
])

onMounted(async () => {
  await Promise.all([
    notification_store.fetchNotifications().catch(() => undefined),
    notification_store.fetchUnreadCount().catch(() => undefined),
    agent_store.fetchAgents().catch(() => undefined)
  ])
})

async function select_source(next: 'notifications' | number): Promise<void> {
  source.value = next
  if (next === 'notifications') return
  stream_loading.value = true
  try {
    await task_store.fetchConversations(next)
  } catch {
    // 统一错误提示（request 层已弹）
  } finally {
    stream_loading.value = false
  }
}

async function handle_mark_read(item: NotificationItem): Promise<void> {
  if (item.is_read) return
  await notification_store.markRead(item.id).catch(() => undefined)
}

async function handle_mark_all_read(): Promise<void> {
  await notification_store.markAllRead().catch(() => undefined)
  ElMessage.success('已全部标记为已读')
}

function go_dashboard(): void {
  void router.push('/dashboard')
}
</script>

<template>
  <div class="verbot-page lp">
    <PageHeader
      title="消息"
      :desc="`通知 ${notification_store.notifications.length} 条 · 未读 ${notification_store.unread_count} 条 · 实时消息经 WebSocket 追加`"
    >
      <button
        type="button"
        class="btn btn-ghost"
        :disabled="!notification_store.hasUnread"
        @click="handle_mark_all_read"
      >
        全部已读
      </button>
    </PageHeader>

    <FilterBar>
      <el-select
        :model-value="source"
        class="lp__select"
        @update:model-value="(v: 'notifications' | number) => select_source(v)"
      >
        <el-option
          v-for="option in source_options"
          :key="option.value"
          :label="option.label"
          :value="option.value"
        />
      </el-select>
      <el-radio-group
        v-if="source === 'notifications'"
        v-model="read_filter"
        size="default"
      >
        <el-radio-button value="all">全部</el-radio-button>
        <el-radio-button value="unread">仅未读</el-radio-button>
      </el-radio-group>
      <template #end>
        <span class="lp__count num">
          <template v-if="source === 'notifications'">{{ notification_store.notifications.length }} 条</template>
          <template v-else>{{ messages.length }} 条消息</template>
        </span>
      </template>
    </FilterBar>

    <div class="lp__content">
      <!-- ============ 通知流：已读 / 未读分组 ============ -->
      <div v-if="source === 'notifications'" class="inbox">
        <EmptyState
          v-if="!notification_store.notifications.length"
          mark="◇"
          title="暂无通知"
          desc="任务完成、等待输入、Agent 报错时会出现在这里"
        />

        <template v-else>
          <section v-if="unread_visible.length" class="inbox__group">
            <div class="inbox__head">
              <span class="inbox__head-label">未读</span>
              <span class="inbox__head-count num">{{ unread_visible.length }}</span>
            </div>
            <button
              v-for="item in unread_visible"
              :key="item.id"
              type="button"
              class="notice is-unread"
              @click="handle_mark_read(item)"
            >
              <span class="notice__dot" :class="type_tone(item.type)" aria-hidden="true" />
              <span class="notice__body">
                <span class="notice__title">{{ item.title }}</span>
                <span class="notice__content">{{ item.content }}</span>
                <span class="notice__meta num">
                  {{ format_relative_time(item.created_at) }}
                  <template v-if="item.task_id">· 任务 № {{ item.task_id }}</template>
                </span>
              </span>
              <span class="notice__badge" :class="type_tone(item.type)">
                {{ type_badge(item.type) }}
              </span>
            </button>
          </section>

          <section v-if="read_visible.length" class="inbox__group">
            <div class="inbox__head">
              <span class="inbox__head-label">已读</span>
              <span class="inbox__head-count num">{{ read_visible.length }}</span>
            </div>
            <button
              v-for="item in read_visible"
              :key="item.id"
              type="button"
              class="notice"
              @click="handle_mark_read(item)"
            >
              <span class="notice__dot" :class="type_tone(item.type)" aria-hidden="true" />
              <span class="notice__body">
                <span class="notice__title">{{ item.title }}</span>
                <span class="notice__content">{{ item.content }}</span>
                <span class="notice__meta num">
                  {{ format_relative_time(item.created_at) }}
                  <template v-if="item.task_id">· 任务 № {{ item.task_id }}</template>
                </span>
              </span>
              <span class="notice__badge" :class="type_tone(item.type)">
                {{ type_badge(item.type) }}
              </span>
            </button>
          </section>

          <EmptyState
            v-if="read_filter === 'unread' && !unread_visible.length"
            mark="◇"
            :title="`「${current_title}」没有未读消息`"
            desc="切回「全部」可以看到历史通知"
            size="sm"
          />
        </template>
      </div>

      <!-- ============ 会话流：时间线 ============ -->
      <section v-else class="conv">
        <div ref="stream_ref" class="conv__stream">
          <Skeleton v-if="stream_loading" type="table" :rows="5" />
          <EmptyState
            v-else-if="!messages.length"
            mark="◇"
            title="该 Agent 还没有对话记录"
            desc="去工作台给它派一个任务，消息会实时出现在这里"
            action-label="去工作台"
            :on-action="go_dashboard"
          />
          <template v-else>
            <article
              v-for="(message, index) in messages"
              :key="message.id || `live-${index}`"
              class="msg"
              :class="`is-${message.role}`"
            >
              <header class="msg__head">
                <span class="msg__badge">{{ role_label(message.role) }}</span>
                <span class="msg__time num">{{ format_relative_time(message.created_at) }}</span>
              </header>
              <div class="msg__bubble">
                <div class="msg__text">{{ message.content }}</div>
                <div v-if="message.metadata?.tool_name" class="msg__tool mono">
                  工具 {{ message.metadata.tool_name }}
                </div>
              </div>
            </article>
          </template>
        </div>

        <!-- 离底超过 120px 才出现：新消息不再抢视线，但给人留一个回去的出口 -->
        <button v-if="show_jump" type="button" class="conv__jump" @click="jump_to_latest">
          <span class="conv__jump-mark" aria-hidden="true">↓</span>
          跳至最新
        </button>
      </section>
    </div>
  </div>
</template>

<style scoped>
/* ---------- 列表型骨架 ---------- */
.lp {
  padding: 0;
  gap: 0;
}

.lp__content {
  flex: 1;
  width: 100%;
  max-width: 1080px;
  margin: 0 auto;
  padding: 24px;
  min-height: 200px;
}

.lp__select {
  width: 220px;
}

.lp__count {
  font-family: var(--font-mono);
  font-size: var(--fs-xs);
  color: var(--text-3, #9b9b9b);
  font-variant-numeric: tabular-nums;
}

/* ---------- 已读 / 未读分组 ---------- */
.inbox {
  display: flex;
  flex-direction: column;
  gap: 24px;
}

.inbox__group {
  display: flex;
  flex-direction: column;
}

.inbox__head {
  display: flex;
  align-items: center;
  gap: 8px;
  padding: 0 0 8px;
  border-bottom: 1px solid var(--border, rgba(255, 255, 255, 0.1));
}

.inbox__head-label {
  font-size: 13px;
  font-weight: 500;
  color: var(--text-3, #9b9b9b);
}

.inbox__head-count {
  font-family: var(--font-mono);
  font-size: var(--fs-xs);
  color: var(--text-4, #7a7a7a);
  font-variant-numeric: tabular-nums;
}

/* ---------- 通知条目 ---------- */
.notice {
  display: grid;
  grid-template-columns: 8px minmax(0, 1fr) auto;
  align-items: start;
  gap: 12px;
  width: 100%;
  padding: 12px 8px;
  text-align: left;
  border-bottom: 1px solid var(--border, rgba(255, 255, 255, 0.1));
  border-left: 2px solid transparent;
  transition: background var(--dur-fast, 110ms) var(--ease-out, ease);
}

.notice:hover {
  background: var(--surface-hover, #2f2f2f);
}

.notice.is-unread {
  border-left-color: var(--accent, #ececec);
}

/* 左侧状态圆点：颜色只承载通知语义（--st-* 保留） */
.notice__dot {
  width: 7px;
  height: 7px;
  margin-top: 7px;
  border-radius: var(--radius-pill, 999px);
  background: var(--st-idle);
}

.notice__dot.is-error {
  background: var(--st-error);
}
.notice__dot.is-done {
  background: var(--st-done);
}
.notice__dot.is-waiting {
  background: var(--st-waiting);
}

.notice__body {
  min-width: 0;
  display: flex;
  flex-direction: column;
  gap: 2px;
}

.notice__title {
  font-size: 14px;
  font-weight: 400;
  color: var(--text-2, #b4b4b4);
}

.notice.is-unread .notice__title {
  font-weight: 600;
  color: var(--text, #ececec);
}

.notice__content {
  font-size: 13px;
  line-height: 1.5;
  color: var(--text-3, #9b9b9b);
  overflow-wrap: anywhere;
}

.notice__meta {
  margin-top: 2px;
  font-family: var(--font-mono);
  font-size: var(--fs-xs);
  color: var(--text-4, #7a7a7a);
  font-variant-numeric: tabular-nums;
}

.notice__badge {
  display: inline-flex;
  align-items: center;
  justify-content: center;
  height: 20px;
  padding: 0 6px;
  margin-top: 1px;
  border: 1px solid currentColor;
  border-radius: var(--radius-sm, 6px);
  font-family: var(--font-mono);
  font-size: var(--fs-xs);
  letter-spacing: 0.04em;
  color: var(--text-3, #9b9b9b);
}

.notice__badge.is-error {
  color: var(--st-error);
}
.notice__badge.is-done {
  color: var(--st-done);
}
.notice__badge.is-waiting {
  color: var(--st-waiting);
}

/* ---------- 会话时间线 ---------- */
.conv {
  position: relative;
  display: flex;
  flex-direction: column;
  gap: 4px;
}

.conv__stream {
  display: flex;
  flex-direction: column;
}

.msg {
  display: flex;
  flex-direction: column;
  gap: 4px;
  padding: 8px 0 8px 12px;
  border-left: 2px solid var(--border, rgba(255, 255, 255, 0.1));
}

.msg.is-user {
  border-left-color: var(--accent, #ececec);
}

.msg.is-tool {
  border-left-style: dashed;
}

.msg__head {
  display: flex;
  align-items: center;
  gap: 8px;
}

.msg__badge {
  padding: 1px 8px;
  border: 1px solid var(--border-strong, rgba(255, 255, 255, 0.16));
  border-radius: var(--radius-sm, 6px);
  font-size: var(--fs-xs);
  font-weight: 500;
  color: var(--text-2, #b4b4b4);
}

.msg.is-user .msg__badge {
  border-color: var(--border-strong, rgba(255, 255, 255, 0.16));
  color: var(--text, #ececec);
}

.msg__time {
  font-family: var(--font-mono);
  font-size: var(--fs-xs);
  color: var(--text-4, #7a7a7a);
  font-variant-numeric: tabular-nums;
}

.msg__bubble {
  max-width: 78ch;
  padding: 10px 12px;
  background: var(--surface-2, #2b2b2b);
  border-radius: var(--radius-md, 8px);
}

.msg.is-user .msg__bubble {
  background: var(--accent-tint, rgba(255, 255, 255, 0.1));
}

.msg__text {
  font-size: 14px;
  line-height: 1.65;
  color: var(--text, #ececec);
  white-space: pre-wrap;
  word-break: break-word;
}

.msg__tool {
  margin-top: 8px;
  padding-top: 6px;
  border-top: 1px solid var(--border, rgba(255, 255, 255, 0.1));
  font-size: var(--fs-xs);
  color: var(--text-3, #9b9b9b);
}

/* ---------- 跳至最新 ---------- */
.conv__jump {
  position: sticky;
  bottom: 12px;
  align-self: center;
  height: 32px;
  padding: 0 14px;
  border: 1px solid var(--border-strong, rgba(255, 255, 255, 0.16));
  border-radius: var(--radius-pill, 999px);
  background: var(--surface, #262626);
  font-size: 13px;
  color: var(--text-2, #b4b4b4);
}

.conv__jump:hover {
  background: var(--surface-hover, #2f2f2f);
  color: var(--text, #ececec);
}

.conv__jump-mark {
  margin-right: 4px;
}

@media (prefers-reduced-motion: reduce) {
  .notice {
    transition: none;
  }
}
</style>