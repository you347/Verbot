<script setup lang="ts">
/**
 * 本文件用途：消息中心（对话记录 + 实时消息气泡 + 未读通知）。
 * 依据契约：
 *   - scaffold_spec.md 第 9 节 Messages
 *   - contracts/openapi/java-api.yaml（第十节 notification / 第八节 conversation）
 *   - contracts/ws/events.md 5.3 / 5.4（实时消息与通知）
 * 主要责任：
 *   1. 展示通知列表并支持单条/全部已读；
 *   2. 展示指定 Agent 的对话记录，并接住 WebSocket 实时追加的气泡。
 */
import { computed, onMounted, ref } from 'vue'
import { ElMessage } from 'element-plus'
import { useAgentStore } from '@/stores/agent'
import { useTaskStore } from '@/stores/task'
import { useNotificationStore } from '@/stores/notification'

const agent_store = useAgentStore()
const task_store = useTaskStore()
const notification_store = useNotificationStore()

/** 当前查看对话的 Agent */
const selected_agent_id = ref<number | null>(null)

const agent_options = computed(() =>
  agent_store.agents.map((agent) => ({ label: agent.name, value: agent.id }))
)
/** 对话气泡列表（历史 + 实时追加） */
const messages = computed(() => task_store.messages)

onMounted(async () => {
  await Promise.all([
    notification_store.fetchNotifications().catch(() => undefined),
    notification_store.fetchUnreadCount().catch(() => undefined),
    agent_store.fetchAgents().catch(() => undefined)
  ])
  if (agent_store.agents.length) {
    selected_agent_id.value = agent_store.agents[0].id
    await load_conversations()
  }
})

async function load_conversations(): Promise<void> {
  if (!selected_agent_id.value) return
  await task_store
    .fetchConversations(selected_agent_id.value)
    .catch(() => undefined)
}

async function handle_mark_read(id: number): Promise<void> {
  await notification_store.markRead(id).catch(() => undefined)
}

async function handle_mark_all_read(): Promise<void> {
  await notification_store.markAllRead().catch(() => undefined)
  ElMessage.success('已全部标记为已读')
}
</script>

<template>
  <div class="verbot-page">
    <div class="verbot-page__header">
      <div>
        <h2 class="verbot-page__title">消息中心</h2>
        <p class="verbot-page__subtitle">
          未读通知 {{ notification_store.unread_count }} 条；实时消息经 WebSocket 直接追加
        </p>
      </div>
      <div class="verbot-page__actions">
        <el-button :disabled="!notification_store.hasUnread" @click="handle_mark_all_read">
          全部已读
        </el-button>
      </div>
    </div>

    <div class="messages__body">
      <!-- 通知列表 -->
      <section class="verbot-card messages__notifications">
        <h3 class="messages__section-title">系统通知</h3>
        <div v-if="notification_store.notifications.length" class="messages__notice-list">
          <div
            v-for="item in notification_store.notifications"
            :key="item.id"
            class="messages__notice"
            :class="{ 'messages__notice--unread': !item.is_read }"
          >
            <div class="messages__notice-head">
              <span class="messages__notice-title">{{ item.title }}</span>
              <el-tag size="small" effect="plain">{{ item.notification_type }}</el-tag>
            </div>
            <p class="messages__notice-content">{{ item.content }}</p>
            <div class="messages__notice-foot">
              <span class="messages__notice-meta">
                {{ item.agent_name || '系统' }} · {{ item.created_at }}
              </span>
              <el-button
                v-if="!item.is_read"
                size="small"
                text
                type="primary"
                @click="handle_mark_read(item.id)"
              >
                标记已读
              </el-button>
            </div>
          </div>
        </div>
        <div v-else class="verbot-empty">暂无通知</div>
      </section>

      <!-- 对话记录 -->
      <section class="verbot-card messages__conversation">
        <div class="messages__conversation-head">
          <h3 class="messages__section-title">对话记录</h3>
          <el-select
            v-model="selected_agent_id"
            placeholder="选择 Agent"
            style="width: 200px"
            @change="load_conversations"
          >
            <el-option
              v-for="option in agent_options"
              :key="option.value"
              :label="option.label"
              :value="option.value"
            />
          </el-select>
        </div>

        <div v-if="messages.length" class="messages__bubbles">
          <div
            v-for="(message, index) in messages"
            :key="message.id || `live-${index}`"
            class="messages__bubble"
            :class="`messages__bubble--${message.role}`"
          >
            <div class="messages__bubble-meta">
              {{ message.role }} · {{ message.created_at }}
            </div>
            <div class="messages__bubble-content">{{ message.content }}</div>
            <div v-if="message.metadata?.tool_name" class="messages__bubble-tool">
              工具：{{ message.metadata.tool_name }}
            </div>
          </div>
        </div>
        <div v-else class="verbot-empty">选择 Agent 后加载历史对话；实时消息会自动追加在此处</div>
      </section>
    </div>
  </div>
</template>

<style scoped>
.messages__body {
  display: grid;
  grid-template-columns: 1fr 1.2fr;
  gap: var(--verbot-space-lg);
  align-items: start;
}

.messages__section-title {
  margin: 0 0 var(--verbot-space-md);
  font-size: 15px;
  font-weight: 600;
}

.messages__notice-list {
  display: flex;
  flex-direction: column;
  gap: var(--verbot-space-sm);
  max-height: 62vh;
  overflow-y: auto;
}

.messages__notice {
  border: 1px solid var(--verbot-color-border);
  border-radius: var(--verbot-radius-sm);
  padding: var(--verbot-space-sm) var(--verbot-space-md);
  background: var(--verbot-color-surface);
}

.messages__notice--unread {
  border-left: 3px solid var(--verbot-color-primary);
}

.messages__notice-head {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: var(--verbot-space-sm);
}

.messages__notice-title {
  font-weight: 600;
  font-size: 13px;
}

.messages__notice-content {
  margin: var(--verbot-space-xs) 0;
  font-size: 13px;
  color: var(--verbot-color-text-secondary);
}

.messages__notice-foot {
  display: flex;
  align-items: center;
  justify-content: space-between;
}

.messages__notice-meta {
  font-size: 12px;
  color: var(--verbot-color-text-secondary);
}

.messages__conversation-head {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: var(--verbot-space-md);
}

.messages__bubbles {
  display: flex;
  flex-direction: column;
  gap: var(--verbot-space-md);
  max-height: 62vh;
  overflow-y: auto;
  padding-right: var(--verbot-space-xs);
}

.messages__bubble {
  border-radius: var(--verbot-radius-md);
  padding: var(--verbot-space-sm) var(--verbot-space-md);
  background: #f2f5fb;
  max-width: 88%;
}

.messages__bubble--user {
  align-self: flex-end;
  background: var(--verbot-color-primary-soft);
}

.messages__bubble--tool {
  background: #f6f7f9;
  border: 1px dashed var(--verbot-color-border);
}

.messages__bubble-meta {
  font-size: 11px;
  color: var(--verbot-color-text-secondary);
  margin-bottom: 2px;
}

.messages__bubble-content {
  white-space: pre-wrap;
  word-break: break-word;
}

.messages__bubble-tool {
  margin-top: var(--verbot-space-xs);
  font-size: 12px;
  color: var(--verbot-color-primary-dark);
}

@media (max-width: 1080px) {
  .messages__body {
    grid-template-columns: 1fr;
  }
}
</style>