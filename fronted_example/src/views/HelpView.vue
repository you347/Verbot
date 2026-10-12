<script setup>
import { shortcuts } from '../data/mock'
</script>

<template>
  <div class="help-page">
    <h1>帮助与快捷键</h1>
    <p class="sub">P2 · 快速上手 Verbot</p>

    <div class="cols">
      <section class="card block">
        <div class="b-title">快捷键（Windows）</div>
        <div v-for="s in shortcuts" :key="s.desc" class="scut">
          <span class="keys">
            <span v-for="k in s.keys" :key="k" class="kbd">{{ k }}</span>
          </span>
          <span class="sdesc">{{ s.desc }}</span>
        </div>
      </section>

      <section class="card block">
        <div class="b-title">命令模式</div>
        <div class="cmd">
          <span class="mono cname">/plan</span>
          <span class="cdesc">规划优先 —— Agent 先输出执行计划，确认后再动手</span>
        </div>
        <div class="cmd">
          <span class="mono cname">/goal</span>
          <span class="cdesc">目标模式 —— 描述目标，Agent 自主规划并完成</span>
        </div>
      </section>

      <section class="card block">
        <div class="b-title">语音唤醒</div>
        <p class="dim">对桌面终端说「<b class="accent">你好 Verbot</b>」唤醒语音监听，任务进展将通过 edge-tts 边缘播报。</p>
      </section>

      <section class="card block">
        <div class="b-title">任务状态机</div>
        <div class="flow mono">
          created → planning → executing → done<br />
          &nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;↘ waiting_input（等待人工输入）<br />
          &nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;↘ error → retrying
        </div>
      </section>
    </div>
  </div>
</template>

<style scoped>
.help-page { max-width: 1120px; margin: 0 auto; }
h1 { font-size: 20px; }
.sub { color: var(--text-3); font-size: 13px; margin: 4px 0 18px; }
.cols { display: grid; grid-template-columns: 1fr 1fr; gap: 14px; }
.block { padding: 18px; display: flex; flex-direction: column; gap: 12px; }
.b-title { font-weight: 600; font-size: 14px; }
.scut { display: flex; align-items: center; gap: 14px; }
.keys { display: flex; gap: 4px; width: 110px; flex-shrink: 0; }
.sdesc { font-size: 13px; color: var(--text-2); }
.cmd { display: flex; align-items: baseline; gap: 12px; }
.cname { color: var(--accent-text); width: 64px; flex-shrink: 0; font-weight: 600; }
.cdesc { font-size: 13px; color: var(--text-2); }
.dim { color: var(--text-2); font-size: 13px; line-height: 1.7; }
.accent { color: var(--accent-text); }
.flow { font-size: 12px; line-height: 2; color: var(--text-2); }
</style>
