<script setup>
import { ref } from 'vue'
import { useStore } from '../store'
import { agents } from '../data/mock'

const store = useStore()

const text = ref('')
const mode = ref('goal') // plan 规划优先 | goal 自主完成
const agentId = ref('auto') // auto = Auto 分配
const workspace = ref('Desktop')

const submit = () => {
  if (!text.value.trim()) return
  // TODO: POST /api/tasks { text, mode, agentId, workspace }
  store.closeNewTask()
  text.value = ''
}
</script>

<template>
  <Teleport to="body">
    <Transition name="fade">
      <div v-if="store.state.newTaskOpen" class="veil" @click.self="store.closeNewTask">
        <div class="modal card" role="dialog" aria-label="新建任务">
          <div class="modal-head">
            <span class="title">新建任务</span>
            <button class="close" @click="store.closeNewTask">✕</button>
          </div>

          <textarea
            v-model="text"
            class="input"
            rows="4"
            placeholder="描述任务，或输入 /plan 规划模式、/goal 目标模式…"
            autofocus
          />

          <div class="modes">
            <button class="mode" :class="{ on: mode === 'plan' }" @click="mode = 'plan'">
              <span class="mono">plan</span> 规划优先
            </button>
            <button class="mode" :class="{ on: mode === 'goal' }" @click="mode = 'goal'">
              <span class="mono">goal</span> 自主完成 ✓
            </button>
          </div>

          <div class="row">
            <label class="lb">执行 Agent</label>
            <select v-model="agentId">
              <option value="auto">Auto 分配</option>
              <option v-for="a in agents" :key="a.id" :value="a.id">{{ a.name }} · {{ a.role }}</option>
            </select>
          </div>

          <div class="row">
            <label class="lb">工作区</label>
            <select v-model="workspace">
              <option>Desktop</option>
              <option>Documents</option>
            </select>
            <span class="safe mono">SandboxGuard 白名单内</span>
          </div>

          <div class="foot">
            <span class="hint"><span class="kbd">Ctrl</span> + <span class="kbd">L</span> 快速打开</span>
            <button class="btn btn-primary" @click="submit">创建并执行</button>
          </div>
        </div>
      </div>
    </Transition>
  </Teleport>
</template>

<style scoped>
.veil {
  position: fixed; inset: 0;
  background: rgba(0, 0, 0, 0.55);
  display: flex; align-items: center; justify-content: center;
  z-index: 100;
}
.modal {
  width: 560px;
  padding: 20px;
  box-shadow: var(--shadow-lg);
  display: flex; flex-direction: column; gap: 14px;
}
.modal-head { display: flex; align-items: center; justify-content: space-between; }
.title { font-size: 16px; font-weight: 700; }
.close { color: var(--text-3); font-size: 14px; padding: 4px; }
.close:hover { color: var(--text); }
.input { resize: vertical; min-height: 96px; }
.modes { display: flex; gap: 8px; }
.mode {
  padding: 7px 14px;
  border-radius: 999px;
  border: 1px solid var(--border-strong);
  color: var(--text-2);
  font-size: 12.5px;
}
.mode.on { background: var(--accent-tint); color: var(--accent-text); border-color: transparent; }
.mode .mono { font-weight: 600; }
.row { display: flex; align-items: center; gap: 10px; }
.lb { width: 72px; font-size: 13px; color: var(--text-2); flex-shrink: 0; }
.row select { flex: 1; }
.safe { font-size: 11px; color: var(--st-running); }
.foot { display: flex; align-items: center; justify-content: space-between; }
.hint { font-size: 12px; color: var(--text-3); }
</style>
