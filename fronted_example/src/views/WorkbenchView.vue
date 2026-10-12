<script setup>
import { ref, computed, onMounted, onBeforeUnmount } from 'vue'
import SideBar from '../components/SideBar.vue'
import TaskTracker from '../components/TaskTracker.vue'
import ToolCallCard from '../components/ToolCallCard.vue'
import { activeTask, agents } from '../data/mock'
import { useStore } from '../store'

const store = useStore()
const input = ref('')
const mode = ref(activeTask.mode)
const interrupted = ref(false)

const agent = computed(() => agents.find(a => a.id === activeTask.agentId))

const send = () => {
  if (!input.value.trim()) return
  // TODO: POST /api/tasks/:id/messages（WebSocket 推送执行流）
  input.value = ''
}

const interrupt = () => { interrupted.value = true }

onMounted(() => window.addEventListener('verbot:interrupt', interrupt))
onBeforeUnmount(() => window.removeEventListener('verbot:interrupt', interrupt))
</script>

<template>
  <div class="workbench">
    <SideBar active-id="cv-1" />

    <!-- 中央会话区 -->
    <section class="center">
      <!-- 任务标题栏 -->
      <div class="task-bar">
        <span class="tt">{{ activeTask.title }}</span>
        <span class="mono tid">任务 #{{ activeTask.id }}</span>
        <span class="chip">● {{ agent?.name }} · {{ agent?.role.split(' ')[0] }}</span>
        <span v-for="s in activeTask.skills" :key="s" class="chip mono">{{ s }} ✓</span>
        <span class="kbd">Ctrl+K</span>
        <span class="ws mono">{{ activeTask.workspace }}</span>
        <span class="auto mono">Auto 分配</span>
      </div>

      <!-- 消息流 -->
      <div class="messages">
        <template v-for="m in activeTask.messages" :key="m.id">
          <div v-if="m.role === 'user'" class="msg user">
            <div class="m-head mono">你 <span class="time">{{ m.time }}</span></div>
            <div class="bubble">{{ m.text }}</div>
          </div>

          <div v-else-if="m.role === 'agent'" class="msg agent">
            <div class="m-head mono">
              <span class="a-badge">A</span> Agent <span class="who">{{ m.agentName }}</span>
              <span class="time">{{ m.time }}</span>
            </div>
            <div class="text">{{ m.text }}</div>
          </div>

          <ToolCallCard
            v-else
            :tool="m.tool"
            :title="m.title"
            :status="interrupted ? 'error' : m.status"
            :elapsed="m.elapsed"
            :lines="m.lines"
            :progress="m.progress"
          />
        </template>

        <div class="status-line mono">
          <template v-if="interrupted">
            <span class="err">■ 任务已中断 · 等待你的下一步指令</span>
          </template>
          <template v-else>
            <span class="dots">● ●</span> 正在生成归档清单并更新任务状态
            <span class="kbd">Ctrl+.</span><span class="stop">中断</span>
          </template>
        </div>
      </div>

      <!-- 上下文 + 输入区 -->
      <div class="composer">
        <div class="ctx mono">
          上下文
          <span class="tag">工作区: {{ activeTask.workspace }} ✕</span>
          <span class="tag">manifest.json ✕</span>
          <span class="add">+ 添加文件</span>
        </div>
        <div class="input-box">
          <textarea
            v-model="input"
            rows="2"
            placeholder="描述任务，或输入 /plan 规划模式、/goal 目标模式…"
            @keydown.enter.exact.prevent="send"
          />
          <div class="bar">
            <div class="modes">
              <button class="mode" :class="{ on: mode === 'plan' }" @click="mode = 'plan'">
                <span class="mono">plan</span> 规划优先
              </button>
              <button class="mode" :class="{ on: mode === 'goal' }" @click="mode = 'goal'">
                <span class="mono">goal</span> 自主完成 ✓
              </button>
            </div>
            <div class="acts">
              <button class="plus">+</button>
              <button class="send" @click="send">
                <svg width="15" height="15" viewBox="0 0 24 24" fill="currentColor"><path d="M3.4 20.4 21.9 12 3.4 3.6l-.01 6.53L14 12 3.39 13.87z"/></svg>
              </button>
            </div>
          </div>
        </div>
      </div>
    </section>

    <TaskTracker />
  </div>
</template>

<style scoped>
.workbench { display: flex; height: 100vh; overflow: hidden; }
.center {
  flex: 1;
  display: flex;
  flex-direction: column;
  min-width: 0;
  padding: 12px 16px 16px;
  gap: 12px;
}
.task-bar {
  display: flex;
  align-items: center;
  gap: 10px;
  flex-wrap: wrap;
  padding-bottom: 10px;
  border-bottom: 1px solid var(--border);
}
.tt { font-weight: 700; font-size: 15px; }
.tid { font-size: 11px; color: var(--st-running); }
.ws, .auto { font-size: 11px; color: var(--text-3); }
.auto { color: var(--accent-text); }
.messages { flex: 1; overflow-y: auto; display: flex; flex-direction: column; gap: 18px; padding: 6px 2px; }
.msg .m-head { font-size: 12px; color: var(--text-3); margin-bottom: 6px; display: flex; align-items: center; gap: 7px; }
.msg .time { color: var(--text-4); }
.a-badge {
  width: 18px; height: 18px; border-radius: 5px;
  background: var(--accent); color: #fff;
  display: inline-flex; align-items: center; justify-content: center;
  font-size: 10px; font-weight: 700;
}
.who { color: var(--text-2); }
.msg .bubble {
  display: inline-block;
  background: var(--surface-2);
  border-radius: var(--radius-md);
  padding: 10px 14px;
  line-height: 1.6;
}
.msg.agent .text { line-height: 1.75; white-space: pre-line; }
.status-line {
  display: flex; align-items: center; gap: 8px;
  font-size: 12px; color: var(--text-2);
}
.dots { color: var(--accent-text); letter-spacing: 2px; animation: blink 1.2s infinite; }
.err { color: var(--st-error); }
.stop { color: var(--text-2); border: 1px solid var(--border-strong); border-radius: 999px; padding: 3px 12px; }
@keyframes blink { 0%,100% { opacity: 1; } 50% { opacity: 0.25; } }
.composer { border-top: 1px solid var(--border); padding-top: 10px; }
.ctx { display: flex; align-items: center; gap: 10px; font-size: 11px; color: var(--text-3); margin-bottom: 8px; }
.tag { background: var(--accent-tint); color: var(--accent-text); border-radius: 999px; padding: 3px 10px; }
.add { color: var(--text-3); }
.input-box {
  background: var(--surface);
  border: 1px solid var(--border);
  border-radius: var(--radius-md);
  padding: 10px 12px;
}
.input-box textarea { width: 100%; background: none; border: none; padding: 2px 0; resize: none; }
.bar { display: flex; align-items: center; justify-content: space-between; margin-top: 6px; }
.modes { display: flex; gap: 6px; }
.mode {
  padding: 5px 12px; border-radius: 999px; font-size: 12px;
  color: var(--text-3); border: 1px solid transparent;
}
.mode.on { background: var(--accent-tint); color: var(--accent-text); }
.acts { display: flex; align-items: center; gap: 8px; }
.plus { width: 30px; height: 30px; border-radius: 8px; border: 1px solid var(--border-strong); color: var(--text-2); }
.send {
  width: 32px; height: 32px; border-radius: 8px;
  background: var(--accent); color: #fff;
  display: inline-flex; align-items: center; justify-content: center;
}
.send:hover { background: var(--accent-hover); }
</style>
