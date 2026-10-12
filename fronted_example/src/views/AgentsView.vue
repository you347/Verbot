<script setup>
import { ref } from 'vue'
import { agents, builtinSkills, agentTemplates } from '../data/mock'
import AgentCard from '../components/AgentCard.vue'

const createOpen = ref(false)
const form = ref({ name: '', role: '', model: 'deepseek-chat', skills: [], memory: true })

const toggleSkill = s => {
  const i = form.value.skills.indexOf(s)
  i >= 0 ? form.value.skills.splice(i, 1) : form.value.skills.push(s)
}

const applyTemplate = t => {
  form.value.role = t.role
  form.value.skills = [...t.skills]
}

const totalStats = { tasks: 127, successRate: 94, avgMinutes: 2.8, outputs: 36 }
const runningCount = agents.filter(a => a.status === 'running' || a.status === 'waiting_input').length
</script>

<template>
  <div class="agents-page">
    <div class="page-head">
      <div>
        <h1>我的智能体</h1>
        <p class="sub">{{ agents.length }} 个 Agent · {{ runningCount }} 运行中</p>
      </div>
      <div class="acts">
        <button class="btn btn-primary" @click="createOpen = true">+ 创建 Agent</button>
        <button class="btn btn-ghost">从模板创建</button>
      </div>
    </div>

    <div class="grid">
      <AgentCard v-for="a in agents" :key="a.id" :agent="a" />
    </div>

    <div class="stats">
      <div class="stat card"><b>{{ totalStats.tasks }}</b><span>累计执行任务</span></div>
      <div class="stat card"><b class="ok">{{ totalStats.successRate }}%</b><span>任务成功率</span></div>
      <div class="stat card"><b>{{ totalStats.avgMinutes }}min</b><span>平均任务耗时</span></div>
      <div class="stat card"><b>{{ totalStats.outputs }}</b><span>产出文件</span></div>
    </div>

    <h3 class="sec-title">内置 Skill · 创建 Agent 时可绑定</h3>
    <div class="skills">
      <div v-for="s in builtinSkills.slice(0, 4)" :key="s.name" class="skill card">
        <div class="mono sname">{{ s.name }}</div>
        <div class="sdesc">{{ s.desc }}</div>
      </div>
    </div>

    <!-- 创建 Agent 弹窗 -->
    <Teleport to="body">
      <Transition name="fade">
        <div v-if="createOpen" class="veil" @click.self="createOpen = false">
          <div class="create card">
            <div class="c-head">
              <span class="t">创建 Agent</span>
              <button class="x" @click="createOpen = false">✕</button>
            </div>

            <div class="tpls">
              <button v-for="t in agentTemplates" :key="t.id" class="tpl" @click="applyTemplate(t)">
                <b>{{ t.name }}</b><span>{{ t.role }}</span>
              </button>
            </div>

            <div class="row"><label>名称</label><input v-model="form.name" placeholder="例如：DeepSeek" /></div>
            <div class="row"><label>职责</label><input v-model="form.role" placeholder="例如：资料检索 · 文档处理" /></div>
            <div class="row">
              <label>模型</label>
              <select v-model="form.model">
                <option value="deepseek-chat">deepseek-chat</option>
                <option value="claude-sonnet">claude-sonnet</option>
                <option value="gpt-4o-mini">gpt-4o-mini</option>
              </select>
            </div>
            <div class="row"><label>API Key</label><input type="password" placeholder="sk-…（AES-256 加密存储）" /></div>

            <div class="row top">
              <label>绑定 Skill</label>
              <div class="skill-picks">
                <button
                  v-for="s in builtinSkills"
                  :key="s.name"
                  class="pick mono"
                  :class="{ on: form.skills.includes(s.name) }"
                  @click="toggleSkill(s.name)"
                >{{ form.skills.includes(s.name) ? '[x]' : '[ ]' }} {{ s.name }}</button>
              </div>
            </div>

            <div class="row">
              <label>记忆</label>
              <button class="pick" :class="{ on: form.memory }" @click="form.memory = !form.memory">
                {{ form.memory ? '四象限记忆 ON' : '记忆 OFF' }}
              </button>
            </div>

            <div class="c-foot">
              <button class="btn btn-ghost" @click="createOpen = false">取消</button>
              <button class="btn btn-primary" @click="createOpen = false">创建</button>
            </div>
          </div>
        </div>
      </Transition>
    </Teleport>
  </div>
</template>

<style scoped>
.agents-page { max-width: 1120px; margin: 0 auto; }
.page-head { display: flex; align-items: flex-end; justify-content: space-between; margin-bottom: 20px; }
h1 { font-size: 20px; }
.sub { color: var(--text-3); font-size: 13px; margin-top: 4px; }
.acts { display: flex; gap: 10px; }
.grid { display: grid; grid-template-columns: repeat(3, 1fr); gap: 14px; }
.stats { display: grid; grid-template-columns: repeat(4, 1fr); gap: 14px; margin: 22px 0; }
.stat { padding: 18px; }
.stat b { display: block; font-size: 26px; font-family: var(--font-latin); }
.stat b.ok { color: var(--st-running); }
.stat span { font-size: 12px; color: var(--text-3); }
.sec-title { font-size: 14px; margin-bottom: 12px; }
.skills { display: grid; grid-template-columns: repeat(4, 1fr); gap: 14px; }
.skill { padding: 14px; }
.sname { color: var(--accent-text); font-size: 13px; }
.sdesc { font-size: 12px; color: var(--text-3); margin-top: 4px; }

.veil {
  position: fixed; inset: 0; z-index: 100;
  background: rgba(0, 0, 0, 0.55);
  display: flex; align-items: center; justify-content: center;
}
.create {
  width: 600px; max-height: 86vh; overflow-y: auto;
  padding: 20px; box-shadow: var(--shadow-lg);
  display: flex; flex-direction: column; gap: 14px;
}
.c-head { display: flex; justify-content: space-between; align-items: center; }
.c-head .t { font-size: 16px; font-weight: 700; }
.x { color: var(--text-3); padding: 4px; }
.tpls { display: grid; grid-template-columns: repeat(4, 1fr); gap: 8px; }
.tpl {
  border: 1px solid var(--border); border-radius: var(--radius-sm);
  padding: 10px; text-align: left;
  display: flex; flex-direction: column; gap: 3px;
}
.tpl:hover { border-color: var(--accent); }
.tpl b { font-size: 12.5px; }
.tpl span { font-size: 10.5px; color: var(--text-3); }
.row { display: flex; align-items: center; gap: 10px; }
.row.top { align-items: flex-start; }
.row label { width: 72px; flex-shrink: 0; font-size: 13px; color: var(--text-2); }
.row input, .row select { flex: 1; }
.skill-picks { flex: 1; display: flex; flex-wrap: wrap; gap: 6px; }
.pick {
  padding: 6px 12px; font-size: 12px;
  border: 1px solid var(--border-strong); border-radius: 999px;
  color: var(--text-2);
}
.pick.on { background: var(--accent-tint); color: var(--accent-text); border-color: transparent; }
.c-foot { display: flex; justify-content: flex-end; gap: 10px; }
</style>
