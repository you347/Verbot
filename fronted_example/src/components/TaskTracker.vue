<script setup>
import { trackedTasks, builtinSkills, memoryQuadrants, terminal } from '../data/mock'
import StatusBadge from './StatusBadge.vue'
</script>

<template>
  <aside class="tracker">
    <!-- 任务追踪 -->
    <section class="card block">
      <div class="block-head">
        <span class="bt">任务追踪</span>
        <span class="mono hint">{{ trackedTasks.length }} 并行</span>
      </div>
      <div class="task-list">
        <div v-for="t in trackedTasks" :key="t.id" class="task">
          <div class="row1">
            <span class="dot" :class="t.status" />
            <span class="name">{{ t.agent }} · {{ t.title }}</span>
            <span v-if="t.progress != null" class="mono pct">{{ t.progress }}%</span>
            <StatusBadge v-else :status="t.status" />
          </div>
          <div v-if="t.progress != null" class="bar"><i :style="{ width: t.progress + '%' }" /></div>
        </div>
      </div>
    </section>

    <!-- 已绑定 Skill -->
    <section class="card block">
      <div class="block-head"><span class="bt">已绑定 Skill</span></div>
      <div class="skill" v-for="s in builtinSkills.slice(0, 3)" :key="s.name">
        <span class="mono sname">{{ s.name }}</span>
        <span class="sdesc">{{ s.desc }}</span>
      </div>
    </section>

    <!-- 四象限记忆 -->
    <section class="card block">
      <div class="block-head"><span class="bt">四象限记忆</span></div>
      <div class="quads">
        <div v-for="q in memoryQuadrants.slice(0, 3)" :key="q.key" class="quad">
          <div class="qname">{{ q.name }}</div>
          <div class="qdesc">{{ q.desc }}</div>
        </div>
      </div>
    </section>

    <!-- 桌面终端 -->
    <section class="card block">
      <div class="block-head">
        <span class="bt"><i class="online-dot" />桌面终端 · 在线</span>
        <span class="mono hint">{{ terminal.protocol }}</span>
      </div>
      <div class="screen mono">
        <div class="scr-head">{{ terminal.screen.device }} · {{ terminal.screen.size }}</div>
        <div v-for="a in terminal.agents" :key="a.name" class="scr-line">
          <span class="dot" :class="a.status" />
          {{ a.name }} <span class="st">[{{ a.status }}{{ a.extra ? ' ' + a.extra : '' }}]</span>
        </div>
        <div class="scr-last">Last: {{ terminal.lastEvent }}</div>
      </div>
      <div class="voice mono">♪ {{ terminal.voice }}</div>
    </section>
  </aside>
</template>

<style scoped>
.tracker {
  width: 300px;
  flex-shrink: 0;
  overflow-y: auto;
  padding: 16px 16px 16px 0;
  display: flex;
  flex-direction: column;
  gap: 12px;
}
.block { padding: 14px; }
.block-head {
  display: flex;
  align-items: center;
  justify-content: space-between;
  margin-bottom: 10px;
}
.bt { font-weight: 600; font-size: 13px; display: flex; align-items: center; gap: 7px; }
.hint { font-size: 11px; color: var(--text-3); }
.task-list { display: flex; flex-direction: column; gap: 10px; }
.task .row1 { display: flex; align-items: center; gap: 8px; font-size: 12.5px; }
.task .name { flex: 1; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
.pct { font-size: 11px; color: var(--st-running); }
.dot { width: 7px; height: 7px; border-radius: 50%; flex-shrink: 0; }
.dot.running { background: var(--st-running); }
.dot.waiting_input { background: var(--st-waiting); }
.dot.done { background: var(--st-done); }
.bar { height: 4px; border-radius: 2px; background: var(--border); margin-top: 6px; overflow: hidden; }
.bar i { display: block; height: 100%; background: var(--st-running); border-radius: 2px; }
.skill { display: flex; align-items: baseline; gap: 10px; padding: 5px 0; }
.sname { font-size: 12px; color: var(--accent-text); flex-shrink: 0; }
.sdesc { font-size: 12px; color: var(--text-3); }
.quads { display: flex; gap: 8px; }
.quad {
  flex: 1;
  background: var(--accent-tint);
  border-radius: var(--radius-sm);
  padding: 8px;
  text-align: center;
}
.qname { font-size: 12px; font-weight: 600; color: var(--accent-text); }
.qdesc { font-size: 10.5px; color: var(--text-3); margin-top: 2px; }
.online-dot { width: 7px; height: 7px; border-radius: 50%; background: var(--st-running); }
.screen {
  background: var(--bg);
  border: 1px solid var(--border-strong);
  border-radius: var(--radius-sm);
  padding: 10px 12px;
  font-size: 11px;
  line-height: 1.9;
}
.scr-head { color: var(--text-3); margin-bottom: 4px; }
.scr-line { display: flex; align-items: center; gap: 6px; }
.scr-line .st { color: var(--st-running); }
.scr-line .dot { width: 6px; height: 6px; }
.scr-line .dot.running { background: var(--st-running); }
.scr-line .dot.waiting_input { background: var(--st-waiting); }
.scr-line .dot.done { background: var(--st-done); }
.scr-last { color: var(--text-3); margin-top: 4px; }
.voice { font-size: 10.5px; color: var(--text-3); margin-top: 8px; }
</style>
