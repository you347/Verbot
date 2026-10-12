<script setup>
import { outputs } from '../data/mock'

const icon = { json: '{ }', csv: '▦', md: 'M↓', docx: 'W' }
</script>

<template>
  <div class="outputs-page">
    <h1>产出管理</h1>
    <p class="sub">Agent 任务生成的全部文件 · 保存在本机工作区</p>

    <div class="list card">
      <div class="thead mono">
        <span>文件名</span><span>来源任务</span><span>Agent</span><span>大小</span><span>时间</span><span></span>
      </div>
      <div v-for="o in outputs" :key="o.id" class="row">
        <span class="fname">
          <i class="ficon mono">{{ icon[o.type] || '·' }}</i>{{ o.name }}
        </span>
        <span class="cell dim">{{ o.task }}</span>
        <span class="cell mono">{{ o.agent }}</span>
        <span class="cell mono dim">{{ o.size }}</span>
        <span class="cell dim">{{ o.time }}</span>
        <span class="ops">
          <button class="btn btn-ghost btn-sm">打开</button>
          <button class="btn btn-ghost btn-sm">所在目录</button>
        </span>
      </div>
    </div>
  </div>
</template>

<style scoped>
.outputs-page { max-width: 1120px; margin: 0 auto; }
h1 { font-size: 20px; }
.sub { color: var(--text-3); font-size: 13px; margin: 4px 0 18px; }
.list { overflow: hidden; }
.thead, .row {
  display: grid;
  grid-template-columns: 2.2fr 2fr 1fr 0.8fr 1fr 1.6fr;
  gap: 12px;
  align-items: center;
  padding: 12px 16px;
}
.thead {
  font-size: 11px; color: var(--text-3);
  border-bottom: 1px solid var(--border);
  background: var(--surface-2);
}
.row { border-bottom: 1px solid var(--border); font-size: 13px; }
.row:last-child { border-bottom: none; }
.fname { display: flex; align-items: center; gap: 10px; font-weight: 500; }
.ficon {
  width: 28px; height: 28px; border-radius: 7px;
  background: var(--accent-tint); color: var(--accent-text);
  display: inline-flex; align-items: center; justify-content: center;
  font-size: 11px; font-style: normal;
}
.dim { color: var(--text-3); }
.cell { overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
.ops { display: flex; gap: 6px; justify-content: flex-end; }
</style>
