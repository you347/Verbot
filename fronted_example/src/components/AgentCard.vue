<script setup>
import { useStore } from '../store'
import StatusBadge from './StatusBadge.vue'

const props = defineProps({
  agent: { type: Object, required: true }
})

const store = useStore()
</script>

<template>
  <div class="agent card" @click="store.openDrawer(agent.id)">
    <div class="head">
      <span class="avatar mono">{{ agent.avatar }}</span>
      <div class="who">
        <div class="name">{{ agent.name }}</div>
        <div class="role">{{ agent.role }}</div>
      </div>
      <StatusBadge :status="agent.status" />
    </div>

    <div class="current">
      <div class="ct">当前任务：{{ agent.currentTask.title }}</div>
      <div v-if="agent.currentTask.step" class="cs mono">
        {{ agent.currentTask.step }} · {{ agent.currentTask.progress }}% · {{ agent.currentTask.avgTime }}
      </div>
      <div v-else-if="agent.currentTask.waiting" class="cs waiting">等待输入：{{ agent.currentTask.waiting }}</div>
      <div v-else-if="agent.currentTask.done" class="cs mono">{{ agent.currentTask.done }}</div>
      <div v-else-if="agent.currentTask.idle" class="cs mono idle">{{ agent.currentTask.idle }}</div>
    </div>

    <div class="foot mono">
      <span>API：{{ agent.apiKeyMasked }}</span>
      <span>{{ agent.skills.length }} Skill · 记忆 {{ agent.memoryEnabled ? 'ON' : 'OFF' }}</span>
    </div>
  </div>
</template>

<style scoped>
.agent { padding: 16px; cursor: pointer; transition: border-color 0.15s; }
.agent:hover { border-color: var(--accent); }
.head { display: flex; align-items: center; gap: 10px; }
.avatar {
  width: 34px; height: 34px; border-radius: 8px;
  background: var(--accent-tint); color: var(--accent-text);
  display: inline-flex; align-items: center; justify-content: center;
  font-weight: 600; font-size: 12px;
}
.who { flex: 1; }
.name { font-weight: 600; }
.role { font-size: 12px; color: var(--text-3); margin-top: 1px; }
.current {
  margin: 12px 0;
  padding: 10px 12px;
  background: var(--surface-2);
  border-radius: var(--radius-sm);
}
.ct { font-size: 12.5px; }
.cs { font-size: 11.5px; color: var(--text-3); margin-top: 4px; }
.cs.waiting { color: var(--st-waiting); }
.cs.idle { color: var(--text-3); }
.foot {
  display: flex;
  justify-content: space-between;
  font-size: 11px;
  color: var(--text-3);
}
</style>
