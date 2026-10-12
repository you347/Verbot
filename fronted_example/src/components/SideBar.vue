<script setup>
import { conversations, backgroundTasks } from '../data/mock'
import { useStore } from '../store'
import StatusBadge from './StatusBadge.vue'

const store = useStore()

defineProps({
  activeId: { type: String, default: 'cv-1' }
})
defineEmits(['select'])
</script>

<template>
  <aside class="sidebar">
    <div class="head">
      <div class="brand">
        <span class="logo">V</span>
        <span class="name">Verbot</span>
        <div class="search mono">⌕</div>
      </div>
      <button class="btn btn-primary new-task" @click="store.openNewTask">+ 新建任务</button>
      <div class="search-box mono">⌕ 搜索任务 / Agent / 产出…</div>
    </div>

    <div class="section">
      <div class="sec-title">对话</div>
      <button
        v-for="c in conversations"
        :key="c.id"
        class="conv"
        :class="{ active: c.id === activeId }"
        @click="$emit('select', c.id)"
      >
        <span class="t">{{ c.title }}</span>
        <span class="meta mono">{{ c.status }} · {{ c.time }}</span>
      </button>
    </div>

    <div class="section">
      <div class="sec-title">后台任务</div>
      <div v-for="t in backgroundTasks" :key="t.id" class="btask">
        <div class="row">
          <i class="dot" :class="t.status" />
          <span class="t">{{ t.title }} · <span class="mono st">{{ t.status }}</span></span>
          <span v-if="t.progress != null" class="mono pct">{{ t.progress }}%</span>
          <span v-else class="done">完成</span>
        </div>
        <div v-if="t.progress != null" class="bar"><i :style="{ width: t.progress + '%' }" /></div>
      </div>
    </div>

    <div class="foot">
      <span class="pc mono">xiaoming · Lenovo-PC ···</span>
    </div>
  </aside>
</template>

<style scoped>
.sidebar {
  width: 232px;
  flex-shrink: 0;
  display: flex;
  flex-direction: column;
  background: var(--surface);
  border-right: 1px solid var(--border);
}
.head { padding: 14px 12px 10px; display: flex; flex-direction: column; gap: 10px; }
.brand { display: flex; align-items: center; gap: 8px; }
.logo {
  width: 26px; height: 26px; border-radius: 7px;
  background: var(--accent); color: #fff;
  display: inline-flex; align-items: center; justify-content: center;
  font-weight: 700; font-size: 14px; font-family: var(--font-latin);
}
.name { font-weight: 700; font-size: 15px; flex: 1; }
.search {
  width: 26px; height: 26px;
  display: inline-flex; align-items: center; justify-content: center;
  background: var(--surface-2); border: 1px solid var(--border);
  border-radius: var(--radius-sm); color: var(--text-3);
}
.new-task { width: 100%; }
.search-box {
  padding: 8px 10px;
  font-size: 12px;
  color: var(--text-3);
  background: var(--surface-2);
  border: 1px solid var(--border);
  border-radius: var(--radius-sm);
}
.section { padding: 6px 8px; }
.sec-title { font-size: 12px; color: var(--text-3); padding: 6px 8px; }
.conv {
  display: flex; flex-direction: column; gap: 3px;
  width: 100%; text-align: left;
  padding: 9px 10px;
  border-radius: var(--radius-sm);
  margin-bottom: 2px;
}
.conv:hover { background: var(--surface-2); }
.conv.active { background: var(--surface-3); }
.conv .t { font-size: 13px; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
.conv .meta { font-size: 11px; color: var(--text-3); }
.btask { padding: 8px 10px; border-radius: var(--radius-sm); background: var(--surface-2); margin: 0 4px 6px; }
.btask .row { display: flex; align-items: center; gap: 7px; font-size: 12px; }
.btask .t { flex: 1; }
.dot { width: 7px; height: 7px; border-radius: 50%; }
.dot.executing { background: var(--st-running); animation: pulse 1.4s infinite; }
.dot.done { background: var(--st-done); }
.st { color: var(--st-waiting); }
.pct { color: var(--st-waiting); font-size: 11px; }
.done { color: var(--st-running); font-size: 11px; }
.bar { height: 3px; border-radius: 2px; background: var(--border); margin-top: 7px; overflow: hidden; }
.bar i { display: block; height: 100%; background: var(--accent); border-radius: 2px; }
.foot {
  margin-top: auto;
  padding: 12px;
  border-top: 1px solid var(--border);
  color: var(--text-3);
  font-size: 12px;
}
@keyframes pulse { 0%,100% { opacity: 1; } 50% { opacity: 0.3; } }
</style>
