<script setup>
import { builtinSkills, agents } from '../data/mock'

const boundCount = name => agents.filter(a => a.skills.includes(name)).length
</script>

<template>
  <div class="skills-page">
    <h1>Skill 管理</h1>
    <p class="sub">内置 Skill 开箱即用 · 创建 Agent 时按需绑定</p>

    <div class="grid">
      <div v-for="s in builtinSkills" :key="s.name" class="skill card">
        <div class="s-head">
          <span class="mono sname">{{ s.name }}</span>
          <span class="chip">{{ boundCount(s.name) }} Agent 绑定</span>
        </div>
        <div class="sdesc">{{ s.desc }}</div>
        <div class="s-foot mono">
          <span class="ok">✓ 沙箱白名单内</span>
          <button class="btn btn-ghost btn-sm">查看文档</button>
        </div>
      </div>
    </div>

    <div class="safe card">
      <b>安全沙箱（SandboxGuard）</b>
      <ul>
        <li>命令白名单：仅放行 file_* / web_* / code_exec 声明的能力</li>
        <li>路径校验：读写限制在 Desktop / Documents 工作区内</li>
        <li>Python 代码经 Pyodide（WASM）隔离执行，不触达宿主环境</li>
      </ul>
    </div>
  </div>
</template>

<style scoped>
.skills-page { max-width: 1120px; margin: 0 auto; }
h1 { font-size: 20px; }
.sub { color: var(--text-3); font-size: 13px; margin: 4px 0 18px; }
.grid { display: grid; grid-template-columns: repeat(3, 1fr); gap: 14px; margin-bottom: 16px; }
.skill { padding: 16px; display: flex; flex-direction: column; gap: 8px; }
.s-head { display: flex; align-items: center; justify-content: space-between; }
.sname { font-size: 14px; color: var(--accent-text); font-weight: 600; }
.sdesc { font-size: 12.5px; color: var(--text-2); }
.s-foot { display: flex; align-items: center; justify-content: space-between; font-size: 11px; }
.ok { color: var(--st-running); }
.safe { padding: 16px; font-size: 13px; }
.safe b { display: block; margin-bottom: 8px; }
.safe ul { list-style: none; display: flex; flex-direction: column; gap: 6px; color: var(--text-2); }
</style>
