<script setup lang="ts">
/**
 * 本文件用途：通知中心侧栏 —— 顶栏铃铛点开后的通知列表。
 * 依据契约：contracts/openapi/java-api.yaml（GET /notifications、PUT /notifications/{id}/read、PUT /notifications/read-all）
 * 主要责任：
 *   1. 列出通知（未读在前，带类型角标与相对时间）；
 *   2. 点击条目：标记已读，若关联任务则跳转到任务详情；
 *   3. 全部已读 / 关闭。
 * 真实性约束：只渲染接口返回的通知，不构造演示数据；空态如实说明。
 */
import { computed, onMounted, onUnmounted, watch } from 'vue'
import { useRouter } from 'vue-router'
import { useUiStore } from '@/stores/ui'
import { useNotificationStore } from '@/stores/notification'
import { format_relative_time } from '@/utils/format'
import type { NotificationItem } from '@/api/notification'

const router = useRouter()
const ui = useUiStore()
const store = useNotificationStore()

/** 通知类型 → 角标文案与语气（DB 列 type：agent_error / task_done / waiting_input） */
const TYPE_META: Record<string, { badge: string; tone: string }> = {
  agent_error: { badge: 'ERR', tone: 'is-error' },
  task_done: { badge: 'DONE', tone: 'is-done' },
  waiting_input: { badge: 'WAIT', tone: 'is-waiting' }
}

function type_meta(item: NotificationItem): { badge: string; tone: string } {
  return TYPE_META[item.type] ?? { badge: 'INFO', tone: 'is-idle' }
}

/** 未读排在前面，其余保持接口顺序（接口已按时间倒序） */
const ordered = computed<NotificationItem[]>(() => {
  const list = store.notifications
  return [...list.filter((n) => !n.is_read), ...list.filter((n) => n.is_read)]
})

const unread = computed(() => store.unread_count)

/** 打开面板时拉一次最新列表 */
watch(
  () => ui.notification_open,
  (open) => {
    if (open) void store.fetchNotifications({ page: 1, size: 30 }).catch(() => undefined)
  }
)

async function open_item(item: NotificationItem): Promise<void> {
  if (!item.is_read) {
    await store.markRead(item.id).catch(() => undefined)
  }
  if (item.task_id) {
    ui.closeNotification()
    void router.push(`/tasks/${item.task_id}`)
  }
}

async function read_all(): Promise<void> {
  await store.markAllRead().catch(() => undefined)
}

/** Esc 关闭（与命令面板保持同一套键盘约定） */
function on_key(event: KeyboardEvent): void {
  if (event.key === 'Escape' && ui.notification_open) {
    event.preventDefault()
    ui.closeNotification()
  }
}

onMounted(() => window.addEventListener('keydown', on_key))
onUnmounted(() => window.removeEventListener('keydown', on_key))
</script>

<template>
  <Teleport to="body">
    <Transition name="slide">
      <div v-if="ui.notification_open" class="np-scrim" @click.self="ui.closeNotification()">
        <aside class="np" role="dialog" aria-label="通知中心">
          <header class="np__head">
            <div class="np__title">
              通知
              <span v-if="unread" class="np__count mono">{{ unread }}</span>
            </div>
            <div class="np__acts">
              <button v-if="unread" type="button" class="np__act" @click="read_all">全部已读</button>
              <button type="button" class="np__close" aria-label="关闭" @click="ui.closeNotification()">×</button>
            </div>
          </header>

          <div class="np__list">
            <div v-if="store.loading && !ordered.length" class="np__hint">加载中…</div>
            <div v-else-if="!ordered.length" class="np__empty">
              <span class="np__empty-mark" aria-hidden="true">◇</span>
              <p>暂无通知</p>
              <span class="np__empty-hint mono">任务完成、等待输入、Agent 报错时会出现在这里</span>
            </div>

            <button
              v-for="item in ordered"
              :key="item.id"
              type="button"
              class="np-row"
              :class="{ 'is-unread': !item.is_read }"
              @click="open_item(item)"
            >
              <span class="np-row__badge mono" :class="type_meta(item).tone">
                {{ type_meta(item).badge }}
              </span>
              <span class="np-row__body">
                <span class="np-row__title">{{ item.title }}</span>
                <span class="np-row__content">{{ item.content }}</span>
                <span class="np-row__meta mono">
                  {{ format_relative_time(item.created_at) }}
                  <template v-if="item.task_id">· 任务 № {{ item.task_id }}</template>
                </span>
              </span>
              <i v-if="!item.is_read" class="np-row__dot" aria-label="未读" />
            </button>
          </div>

          <footer class="np__foot mono">
            <span>共 {{ ordered.length }} 条</span>
            <span v-if="unread">{{ unread }} 条未读</span>
          </footer>
        </aside>
      </div>
    </Transition>
  </Teleport>
</template>

<style scoped>
.np-scrim {
  position: fixed;
  inset: 0;
  z-index: 880;
  background: rgba(2, 6, 10, 0.34);
}
:global([data-theme='light']) .np-scrim {
  background: rgba(16, 26, 38, 0.16);
}

.np {
  position: absolute;
  top: 54px;
  right: 0;
  bottom: 26px;
  width: 380px;
  max-width: 92vw;
  display: flex;
  flex-direction: column;
  background: var(--surface-elevated);
  border-left: 1px solid var(--border);
  border-top-left-radius: var(--radius-xl);
  border-bottom-left-radius: var(--radius-xl);
  box-shadow: var(--shadow-lg);
}

/* 头部：发丝收口（2px 墨线版退役） */
.np__head {
  flex: none;
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: var(--sp-2);
  padding: var(--sp-3) var(--sp-3) var(--sp-2);
  border-bottom: 1px solid var(--border);
}
.np__title {
  display: flex;
  align-items: baseline;
  gap: var(--sp-2);
  font-family: var(--font-latin);
  font-size: var(--fs-md);
  font-weight: var(--fw-semibold);
  color: var(--text);
}
.np__count {
  padding: 0 var(--sp-1);
  border: 1px solid var(--st-error);
  border-radius: var(--radius-sm);
  font-size: var(--fs-nano);
  font-weight: var(--fw-semibold);
  color: var(--st-error);
}
.np__acts {
  display: flex;
  align-items: center;
  gap: var(--sp-1);
}
.np__act {
  padding: var(--sp-1) var(--sp-2);
  border: 1px solid var(--border);
  border-radius: var(--radius-sm);
  font-size: var(--fs-xs);
  color: var(--text-3);
  transition:
    border-color var(--dur-fast) var(--ease-out),
    color var(--dur-fast) var(--ease-out);
}
.np__act:hover {
  border-color: var(--accent);
  color: var(--accent);
}
.np__close {
  width: 22px;
  height: 22px;
  display: inline-flex;
  align-items: center;
  justify-content: center;
  border-radius: var(--radius-sm);
  color: var(--text-3);
  font-size: var(--fs-md);
  line-height: 1;
}
.np__close:hover {
  background: var(--surface-2);
  color: var(--text);
}

/* 列表 */
.np__list {
  flex: 1;
  min-height: 0;
  overflow-y: auto;
}
.np__hint {
  padding: var(--sp-5) var(--sp-3);
  font-size: var(--fs-sm);
  color: var(--text-3);
}

.np-row {
  display: grid;
  grid-template-columns: 34px minmax(0, 1fr) 8px;
  align-items: start;
  gap: var(--sp-2);
  width: 100%;
  padding: var(--sp-2) var(--sp-3);
  text-align: left;
  border-bottom: 1px solid var(--border);
  border-left: 2px solid transparent;
  transition: background var(--dur-fast) var(--ease-out);
}
.np-row:hover {
  background: var(--surface-2);
}
.np-row.is-unread {
  border-left-color: var(--accent);
  background: var(--surface-2);
}
.np-row.is-unread:hover {
  background: var(--surface-3);
}

/* 类型角标 */
.np-row__badge {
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
.np-row__badge.is-error {
  color: var(--st-error);
}
.np-row__badge.is-done {
  color: var(--st-done);
}
.np-row__badge.is-waiting {
  color: var(--st-waiting);
}

.np-row__body {
  min-width: 0;
  display: flex;
  flex-direction: column;
  gap: var(--sp-1);
}
.np-row__title {
  font-size: var(--fs-sm);
  font-weight: var(--fw-medium);
  color: var(--text);
  overflow: hidden;
  white-space: nowrap;
  text-overflow: ellipsis;
}
.np-row__content {
  font-size: var(--fs-xs);
  line-height: 1.5;
  color: var(--text-3);
  display: -webkit-box;
  -webkit-line-clamp: 2;
  -webkit-box-orient: vertical;
  overflow: hidden;
}
.np-row__meta {
  font-size: var(--fs-nano);
  letter-spacing: 0.04em;
  color: var(--text-4);
}
.np-row__dot {
  width: 5px;
  height: 5px;
  margin-top: var(--sp-1);
  border-radius: 50%;
  background: var(--accent);
}

/* 空态 */
.np__empty {
  display: flex;
  flex-direction: column;
  align-items: center;
  gap: var(--sp-1);
  padding: var(--sp-12) var(--sp-5);
}
.np__empty-mark {
  font-size: var(--fs-xl);
  color: var(--text-4);
}
.np__empty p {
  margin: 0;
  font-size: var(--fs-sm);
  color: var(--text-2);
}
.np__empty-hint {
  font-size: var(--fs-xs);
  color: var(--text-3);
  text-align: center;
  line-height: 1.6;
}

/* 底部计数 */
.np__foot {
  flex: none;
  display: flex;
  align-items: center;
  justify-content: space-between;
  padding: var(--sp-2) var(--sp-3);
  border-top: 1px solid var(--border);
  background: var(--surface-2);
  font-size: var(--fs-xs);
  letter-spacing: 0.04em;
  color: var(--text-4);
}

/* 降低动效：系统开启「减少动态效果」时一律立即到位 */
/* 触屏：关闭与「全部已读」补到 44px 热区 */
@media (max-width: 767px), (pointer: coarse) {
  .np__act,
  .np__close {
    min-height: 44px;
  }
  .np__close {
    width: 44px;
  }
}

@media (prefers-reduced-motion: reduce) {
  *,
  *::before,
  *::after {
    animation-duration: 0.001ms !important;
    animation-iteration-count: 1 !important;
    transition-duration: 0.001ms !important;
  }
}
</style>
