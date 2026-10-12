<script setup>
import { notifications } from '../data/mock'
import { useStore } from '../store'

const store = useStore()

const typeLabel = {
  waiting_input: '等待输入',
  done: '已完成',
  error: '异常',
  system: '系统'
}
</script>

<template>
  <div class="panel card">
    <div class="panel-head">
      <span class="title">消息中心</span>
      <button class="btn btn-ghost btn-sm" @click="store.closeMessages">全部已读</button>
    </div>
    <div class="list">
      <div v-for="n in notifications" :key="n.id" class="item" :class="{ unread: n.unread }">
        <span class="badge" :class="`is-${n.type === 'system' ? 'idle' : n.type}`">
          <i class="dot" />{{ typeLabel[n.type] }}
        </span>
        <div class="body">
          <div class="text"><b class="mono">{{ n.agent }}</b> · {{ n.text }}</div>
          <div class="time">{{ n.time }}</div>
        </div>
      </div>
    </div>
  </div>
</template>

<style scoped>
.panel {
  position: absolute;
  top: calc(100% + 8px);
  right: 0;
  width: 380px;
  z-index: 60;
  box-shadow: var(--shadow-lg);
  overflow: hidden;
}
.panel-head {
  display: flex;
  align-items: center;
  justify-content: space-between;
  padding: 12px 16px;
  border-bottom: 1px solid var(--border);
}
.title { font-weight: 600; }
.list { max-height: 360px; overflow-y: auto; }
.item {
  display: flex;
  gap: 10px;
  padding: 12px 16px;
  border-bottom: 1px solid var(--border);
  align-items: flex-start;
}
.item:last-child { border-bottom: none; }
.item.unread { background: var(--accent-tint); }
.item .badge { flex-shrink: 0; margin-top: 1px; }
.text { font-size: 13px; line-height: 1.5; }
.time { font-size: 11px; color: var(--text-3); margin-top: 3px; }
</style>
