<script setup lang="ts">
/**
 * 本文件用途：消息中心（统一收件箱：通知 + 各 Agent 会话）。
 * 依据契约：
 *   - scaffold_spec.md 第 9 节 Messages
 *   - contracts/openapi/java-api.yaml（第十节 notification / 第八节 conversation）
 *   - contracts/ws/events.md 5.3 / 5.4（实时消息与通知）
 *
 * 布局决定（2026-10-20 第二期 G）：
 *   原来是「左通知 + 右对话」两个并排区块，两边各自滚动、互不相关。
 *   改成「一个来源列表 + 一个消息流」：来源列表第一行是「通知」，其余是各 Agent 会话；
 *   右侧始终只有一个流，读起来像收件箱而不是两个面板。
 *
 * 同时修掉一个旧问题：气泡背景原写死 #f2f5fb（浅色值），深色主题下不可读。
 */
import { computed, onMounted, ref } from 'vue'
import { useRouter } from 'vue-router'
import { useAgentStore } from '@/stores/agent'
import EmptyState from '@/components/EmptyState.vue'
import Skeleton from '@/components/Skeleton.vue'
import { useTaskStore } from '@/stores/task'
import { useNotificationStore } from '@/stores/notification'
import { format_relative_time } from '@/utils/format'
import type { NotificationItem } from '@/api/notification'

const router = useRouter()
const agent_store = useAgentStore()
const task_store = useTaskStore()
const notification_store = useNotificationStore()

/** 当前来源：'notifications' 或 Agent id */
const source = ref<'notifications' | number>('notifications')
const stream_loading = ref(false)

const agent_options = computed(() => agent_store.agents)

const messages = computed(() => task_store.messages)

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
</script>

<template>
  <div class="verbot-page inbox">
    <div class="verbot-page__header">
      <div>
        <h2 class="verbot-page__title">消息</h2>
        <p class="verbot-page__subtitle">
          通知 {{ notification_store.notifications.length }} 条 · 未读
          {{ notification_store.unread_count }} 条 · 实时消息经 WebSocket 追加
        </p>
      </div>
      <div class="verbot-page__actions">
        <button
          type="button"
          class="btn btn-ghost btn-sm"
          :disabled="!notification_store.hasUnread"
          @click="handle_mark_all_read"
        >
          全部已读
        </button>
      </div>
    </div>

    <div class="inbox__body">
      <!-- 来源列表 -->
      <nav class="sources" aria-label="消息来源">
        <button
          type="button"
          class="source"
          :class="{ on: source === 'notifications' }"
          @click="select_source('notifications')"
        >
          <span class="source__mark mono">N</span>
          <span class="source__body">
            <span class="source__title">通知</span>
            <span class="source__sub mono">系统 / 任务事件</span>
          </span>
          <span v-if="notification_store.unread_count" class="source__badge mono">
            {{ notification_store.unread_count > 99 ? '99+' : notification_store.unread_count }}
          </span>
        </button>

        <div class="sources__head mono">Agent 会话</div>

        <button
          v-for="agent in agent_options"
          :key="agent.id"
          type="button"
          class="source"
          :class="{ on: source === agent.id }"
          @click="select_source(agent.id)"
        >
          <span class="source__mark mono">{{ agent.name.slice(0, 1).toUpperCase() }}</span>
          <span class="source__body">
            <span class="source__title">{{ agent.name }}</span>
            <span class="source__sub mono">{{ agent.role_description || '—' }}</span>
          </span>
        </button>

        <div v-if="!agent_options.length" class="sources__empty mono">暂无 Agent</div>
      </nav>

      <!-- 消息流 -->
      <section class="stream-wrap">
        <header class="stream-bar">
          <span class="stream-bar__title">{{ current_title }}</span>
          <span class="stream-bar__meta mono">
            <template v-if="source === 'notifications'">
              {{ notification_store.notifications.length }} 条
            </template>
            <template v-else>{{ messages.length }} 条消息</template>
          </span>
        </header>

        <!-- 通知流 -->
        <div v-if="source === 'notifications'" class="stream">
          <div v-if="!notification_store.notifications.length" class="stream__empty">
            <span class="stream__empty-mark" aria-hidden="true">◇</span>
            <p>暂无通知</p>
            <span class="mono">任务完成、等待输入、Agent 报错时会出现在这里</span>
          </div>

          <button
            v-for="item in notification_store.notifications"
            :key="item.id"
            type="button"
            class="notice"
            :class="{ 'is-unread': !item.is_read }"
            @click="handle_mark_read(item)"
          >
            <span class="notice__badge mono" :class="type_tone(item.type)">
              {{ type_badge(item.type) }}
            </span>
            <span class="notice__body">
              <span class="notice__title">{{ item.title }}</span>
              <span class="notice__content">{{ item.content }}</span>
              <span class="notice__meta mono">
                {{ format_relative_time(item.created_at) }}
                <template v-if="item.task_id">· 任务 № {{ item.task_id }}</template>
              </span>
            </span>
            <i v-if="!item.is_read" class="notice__dot" aria-label="未读" />
          </button>
        </div>

        <!-- 会话流 -->
        <div v-else class="stream">
          <Skeleton v-if="stream_loading" type="table" :rows="5" />
          <EmptyState
            v-else-if="!messages.length"
            mark="◇"
            title="该 Agent 还没有对话记录"
            desc="去工作台给它派一个任务，消息会实时出现在这里"
            action-label="去工作台"
            :on-action="() => router.push('/dashboard')"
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
              <span class="msg__time mono">{{ format_relative_time(message.created_at) }}</span>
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
      </section>
    </div>
  </div>
</template>

<style scoped>
/* 本页占满高度：左右各自滚动，而不是整页滚 */
.verbot-page.inbox {
  height: 100%;
  min-height: 0;
}

.inbox__body {
  flex: 1;
  min-height: 0;
  display: grid;
  grid-template-columns: 268px minmax(0, 1fr);
  gap: var(--sp-3);
}

/* ---------------- 来源列表 ---------------- */
.sources {
  display: flex;
  flex-direction: column;
  gap: 2px;
  min-height: 0;
  overflow-y: auto;
  scrollbar-gutter: stable;
  padding-right: 2px;
}

.sources__head {
  padding: var(--sp-3) var(--sp-2) var(--sp-1);
  font-family: var(--font-cond);
  /* 眉标是中文（Agent 会话），12px 是地板 */
  font-size: var(--fs-xs);
  font-weight: var(--fw-semibold);
  letter-spacing: 0.08em;
  text-transform: uppercase;
  color: var(--text-3);
}
.sources__empty {
  padding: var(--sp-2);
  font-size: var(--fs-xs);
  color: var(--text-4);
}

.source {
  display: grid;
  grid-template-columns: 24px minmax(0, 1fr) auto;
  align-items: center;
  gap: var(--sp-2);
  width: 100%;
  padding: var(--sp-2);
  text-align: left;
  border-left: 2px solid transparent;
  border-radius: var(--radius-sm);
  transition:
    background var(--dur-fast) var(--ease-out),
    border-color var(--dur-fast) var(--ease-out);
}
.source:hover {
  background: var(--surface-2);
}
.source.on {
  background: var(--accent-tint);
  border-left-color: var(--accent);
}

.source__mark {
  display: grid;
  place-items: center;
  width: 22px;
  height: 22px;
  border: 1px solid var(--border-strong);
  border-radius: var(--radius-sm);
  font-family: var(--font-cond);
  /* 头像里的字取自 Agent 中文名，10px 会糊成一团 */
  font-size: var(--fs-xs);
  font-weight: var(--fw-bold);
  color: var(--text-3);
}
.source.on .source__mark {
  border-color: var(--border-accent);
  color: var(--accent);
}

.source__body {
  min-width: 0;
  display: flex;
  flex-direction: column;
  gap: 1px;
}
.source__title {
  font-size: var(--fs-sm);
  color: var(--text);
  overflow: hidden;
  white-space: nowrap;
  text-overflow: ellipsis;
}
.source.on .source__title {
  font-weight: var(--fw-semibold);
}
.source__sub {
  font-size: var(--fs-xs);
  letter-spacing: 0.02em;
  color: var(--text-4);
  overflow: hidden;
  white-space: nowrap;
  text-overflow: ellipsis;
}
.source__badge {
  min-width: 15px;
  height: 15px;
  padding: 0 var(--sp-1);
  display: inline-flex;
  align-items: center;
  justify-content: center;
  border-radius: var(--radius-sm);
  background: var(--st-error);
  /* 实底色块上的字走 --accent-contrast（暗色深墨 / 亮色白）：
     写死 #fff 的话暗色主题下白字压亮红只有 2.5:1 */
  color: var(--accent-contrast);
  font-size: var(--fs-nano);
  line-height: 1;
}

/* ---------------- 消息流容器 ---------------- */
.stream-wrap {
  display: flex;
  flex-direction: column;
  min-height: 0;
  background: var(--surface);
  border-radius: var(--radius-lg);
  box-shadow: var(--shadow-card);
  overflow: hidden;
}

.stream-bar {
  flex: none;
  display: flex;
  align-items: baseline;
  justify-content: space-between;
  gap: var(--sp-3);
  padding: var(--sp-3) var(--sp-4) var(--sp-2);
  border-bottom: 1px solid var(--border-strong);
}
.stream-bar__title {
  font-family: var(--font-latin);
  font-size: var(--fs-md);
  font-weight: var(--fw-semibold);
  color: var(--text);
}
.stream-bar__meta {
  font-size: var(--fs-xs);
  letter-spacing: 0.04em;
  color: var(--text-4);
}

.stream {
  flex: 1;
  min-height: 0;
  overflow-y: auto;
  scrollbar-gutter: stable;
  padding: var(--sp-3) var(--sp-4) var(--sp-4);
}

/* ---------------- 通知条目 ---------------- */
.notice {
  display: grid;
  grid-template-columns: 38px minmax(0, 1fr) 8px;
  align-items: start;
  gap: var(--sp-3);
  width: 100%;
  padding: var(--sp-3) 0;
  text-align: left;
  border-bottom: 1px solid var(--border);
  border-left: 2px solid transparent;
  padding-left: var(--sp-2);
  transition: background var(--dur-fast) var(--ease-out);
}
.notice:hover {
  background: var(--surface-2);
}
.notice.is-unread {
  border-left-color: var(--accent);
}

.notice__badge {
  display: inline-flex;
  align-items: center;
  justify-content: center;
  height: 18px;
  margin-top: 1px;
  border: 1px solid currentColor;
  border-radius: var(--radius-sm);
  font-family: var(--font-cond);
  font-size: var(--fs-nano);
  font-weight: var(--fw-bold);
  letter-spacing: 0.08em;
  color: var(--text-3);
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

.notice__body {
  min-width: 0;
  display: flex;
  flex-direction: column;
  gap: var(--sp-1);
}
.notice__title {
  font-size: var(--fs-sm);
  font-weight: var(--fw-medium);
  color: var(--text);
}
.notice__content {
  font-size: var(--fs-xs);
  line-height: var(--lh-base);
  color: var(--text-3);
}
.notice__meta {
  font-size: var(--fs-nano);
  letter-spacing: 0.04em;
  color: var(--text-4);
}
.notice__dot {
  width: 5px;
  height: 5px;
  margin-top: var(--sp-2);
  border-radius: 50%;
  background: var(--accent);
}

/* ---------------- 会话气泡 ---------------- */
.msg {
  display: flex;
  flex-direction: column;
  gap: var(--sp-1);
  padding: var(--sp-2) 0 var(--sp-2) var(--sp-3);
  border-left: 2px solid var(--border);
}
.msg.is-user {
  border-left-color: var(--accent);
}
.msg.is-tool {
  border-left-style: dashed;
}

.msg__head {
  display: flex;
  align-items: center;
  gap: var(--sp-2);
}
.msg__badge {
  padding: 1px var(--sp-2);
  border: 1px solid var(--border-strong);
  border-radius: var(--radius-sm);
  font-family: var(--font-cond);
  font-size: var(--fs-nano);
  font-weight: var(--fw-bold);
  letter-spacing: 0.12em;
  text-transform: uppercase;
  color: var(--text-2);
}
.msg.is-user .msg__badge {
  border-color: var(--border-accent);
  color: var(--accent-text);
}
.msg__time {
  font-size: var(--fs-nano);
  letter-spacing: 0.04em;
  color: var(--text-4);
}

.msg__bubble {
  max-width: 78ch;
  padding: var(--sp-2) var(--sp-3);
  /* 消息流本体是 --surface，气泡沿色阶走一档，不再描边 */
  background: var(--surface-2);
  border-radius: var(--radius-sm);
}
.msg.is-user .msg__bubble {
  background: var(--accent-tint);
}
.msg__text {
  font-size: var(--fs-sm);
  line-height: var(--lh-base);
  color: var(--text);
  white-space: pre-wrap;
  word-break: break-word;
}
.msg__tool {
  margin-top: var(--sp-2);
  padding-top: var(--sp-1);
  border-top: 1px solid var(--border);
  font-size: var(--fs-xs);
  letter-spacing: 0.04em;
  color: var(--accent-text);
}

/* ---------------- 空态 ---------------- */
.stream__empty {
  display: flex;
  flex-direction: column;
  align-items: center;
  gap: var(--sp-1);
  padding: var(--sp-16) var(--sp-4);
  text-align: center;
}
.stream__empty-mark {
  font-size: var(--fs-xl);
  color: var(--text-4);
}
.stream__empty p {
  margin: 0;
  font-size: var(--fs-sm);
  color: var(--text-2);
}
.stream__empty span:last-child {
  font-size: var(--fs-xs);
  line-height: var(--lh-base);
  color: var(--text-3);
}

@media (max-width: 1080px) {
  .inbox__body {
    grid-template-columns: 1fr;
    grid-template-rows: auto minmax(0, 1fr);
  }
  .sources {
    max-height: 180px;
  }
}
</style>
