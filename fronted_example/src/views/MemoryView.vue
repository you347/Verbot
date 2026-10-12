<script setup>
import { ref, computed } from 'vue'
import { memoryQuadrants, memoryEntries } from '../data/mock'

const active = ref('global_long')
const list = computed(() => memoryEntries.filter(m => m.quadrant === active.value))
const descOf = key => memoryQuadrants.find(q => q.key === key)?.desc
</script>

<template>
  <div class="memory-page">
    <h1>全局记忆</h1>
    <p class="sub">四象限记忆模型 · 全局长期记忆由你手动管理，其余由系统自动维护</p>

    <div class="quads">
      <button
        v-for="q in memoryQuadrants"
        :key="q.key"
        class="quad card"
        :class="{ on: active === q.key }"
        @click="active = q.key"
      >
        <b>{{ q.name }}</b>
        <span class="cnt mono">{{ q.count }} 条</span>
        <span class="desc">{{ q.desc }}</span>
      </button>
    </div>

    <div class="entries card">
      <div v-for="m in list" :key="m.id" class="entry">
        <div class="e-text">{{ m.content }}</div>
        <div class="e-meta mono">
          <span v-if="m.agent" class="chip">{{ m.agent }}</span>
          <span class="dim">更新于 {{ m.updatedAt }}</span>
          <button v-if="active === 'global_long'" class="btn btn-ghost btn-sm">编辑</button>
        </div>
      </div>
      <div v-if="!list.length" class="empty dim">该象限暂无记忆条目</div>
    </div>

    <div class="note card">
      <b>写入策略</b>
      <ul>
        <li><span class="mono ok">私有长期</span> 任务完成后由 Agent 自动沉淀经验</li>
        <li><span class="mono ok">私有短期</span> 仅当前会话有效，会话结束自动清理</li>
        <li><span class="mono ok">全局短期</span> 跨 Agent 广播，如「等待人工输入」事件</li>
      </ul>
    </div>
  </div>
</template>

<style scoped>
.memory-page { max-width: 1120px; margin: 0 auto; }
h1 { font-size: 20px; }
.sub { color: var(--text-3); font-size: 13px; margin: 4px 0 18px; }
.quads { display: grid; grid-template-columns: repeat(4, 1fr); gap: 14px; margin-bottom: 18px; }
.quad { padding: 16px; text-align: left; display: flex; flex-direction: column; gap: 4px; }
.quad.on { border-color: var(--accent); background: var(--accent-tint); }
.quad b { font-size: 14px; }
.quad.on b, .quad.on .cnt { color: var(--accent-text); }
.cnt { font-size: 12px; color: var(--text-2); }
.desc { font-size: 11px; color: var(--text-3); }
.entries { overflow: hidden; margin-bottom: 16px; }
.entry { padding: 14px 16px; border-bottom: 1px solid var(--border); }
.entry:last-child { border-bottom: none; }
.e-text { font-size: 13.5px; line-height: 1.6; }
.e-meta { display: flex; align-items: center; gap: 10px; margin-top: 8px; font-size: 11px; }
.dim { color: var(--text-3); }
.empty { padding: 32px; text-align: center; }
.note { padding: 16px; font-size: 13px; }
.note b { display: block; margin-bottom: 8px; }
.note ul { list-style: none; display: flex; flex-direction: column; gap: 6px; color: var(--text-2); }
.ok { color: var(--st-running); }
</style>
