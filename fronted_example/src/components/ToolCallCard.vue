<script setup>
import StatusBadge from './StatusBadge.vue'

defineProps({
  tool: { type: String, required: true },
  title: { type: String, required: true },
  status: { type: String, default: 'executing' },
  elapsed: { type: String, default: '' },
  lines: { type: Array, default: () => [] },
  progress: { type: Number, default: null }
})
</script>

<template>
  <div class="tool card">
    <div class="tool-head">
      <span class="tool-name mono">⌁ {{ tool }}</span>
      <span class="tool-title">{{ title }}</span>
      <span class="right">
        <StatusBadge :status="status" />
        <span v-if="elapsed" class="mono elapsed">{{ elapsed }}</span>
      </span>
    </div>
    <div class="tool-body mono">
      <div v-for="(l, i) in lines" :key="i" class="line" :class="l.type">{{ l.text }}</div>
      <div v-if="progress != null" class="bar"><i :style="{ width: progress + '%' }" /></div>
    </div>
  </div>
</template>

<style scoped>
.tool { overflow: hidden; }
.tool-head {
  display: flex;
  align-items: center;
  gap: 10px;
  padding: 10px 14px;
  border-bottom: 1px solid var(--border);
}
.tool-name { color: var(--accent-text); font-size: 12px; }
.tool-title { flex: 1; font-size: 13px; color: var(--text-2); }
.right { display: flex; align-items: center; gap: 8px; }
.elapsed { font-size: 11px; color: var(--text-3); }
.tool-body { padding: 12px 14px; font-size: 12px; line-height: 1.8; }
.line.cmd { color: var(--st-running); }
.line.ok { color: var(--text-2); }
.line.info { color: var(--text-3); }
.bar { height: 4px; border-radius: 2px; background: var(--border); margin-top: 8px; overflow: hidden; }
.bar i { display: block; height: 100%; background: var(--accent); border-radius: 2px; }
</style>
