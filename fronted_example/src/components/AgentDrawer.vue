<script setup>
import { computed } from 'vue'
import { useStore } from '../store'
import { agents, builtinSkills } from '../data/mock'
import StatusBadge from './StatusBadge.vue'

const store = useStore()

const agent = computed(() => agents.find(a => a.id === store.state.drawerAgentId))
const skillDesc = name => builtinSkills.find(s => s.name === name)?.desc || ''
</script>

<template>
  <Teleport to="body">
    <Transition name="fade">
      <div v-if="agent" class="veil" @click.self="store.closeDrawer" />
    </Transition>
    <Transition name="slide">
      <aside v-if="agent" class="drawer">
        <div class="d-head">
          <span class="avatar mono">{{ agent.avatar }}</span>
          <div class="who">
            <div class="name">{{ agent.name }} <StatusBadge :status="agent.status" /></div>
            <div class="role">{{ agent.role }} · 模型 {{ agent.model }}</div>
          </div>
          <button class="close" @click="store.closeDrawer">✕</button>
        </div>

        <section class="sec">
          <div class="sec-t">API 配置</div>
          <div class="kv mono"><span>API Key</span><span>{{ agent.apiKeyMasked }}（AES-256 加密存储）</span></div>
          <div class="kv mono"><span>并发上限</span><span>3（可后期调整）</span></div>
        </section>

        <section class="sec">
          <div class="sec-t">已绑定 Skill（{{ agent.skills.length }}）</div>
          <div v-for="s in agent.skills" :key="s" class="skill">
            <span class="mono sname">{{ s }}</span>
            <span class="sdesc">{{ skillDesc(s) }}</span>
          </div>
        </section>

        <section class="sec">
          <div class="sec-t">记忆</div>
          <div class="kv"><span>四象限记忆</span><span>{{ agent.memoryEnabled ? '已开启' : '已关闭' }}</span></div>
          <div class="kv"><span>私有长期</span><span>经验沉淀 · 自动写入</span></div>
          <div class="kv"><span>私有短期</span><span>会话上下文 · 会话结束清理</span></div>
        </section>

        <section class="sec">
          <div class="sec-t">统计</div>
          <div class="stats">
            <div class="stat"><b>{{ agent.stats.tasks }}</b><span>累计任务</span></div>
            <div class="stat"><b class="ok">{{ agent.stats.successRate }}%</b><span>成功率</span></div>
            <div class="stat"><b>{{ agent.stats.avgMinutes }}min</b><span>平均耗时</span></div>
            <div class="stat"><b>{{ agent.stats.outputs }}</b><span>产出文件</span></div>
          </div>
        </section>

        <div class="d-foot">
          <button class="btn btn-ghost">编辑配置</button>
          <button class="btn btn-primary">分配任务</button>
        </div>
      </aside>
    </Transition>
  </Teleport>
</template>

<style scoped>
.veil { position: fixed; inset: 0; background: rgba(0, 0, 0, 0.4); z-index: 90; }
.drawer {
  position: fixed;
  top: 0; right: 0; bottom: 0;
  width: 420px;
  background: var(--surface);
  border-left: 1px solid var(--border);
  box-shadow: var(--shadow-lg);
  z-index: 95;
  padding: 20px;
  overflow-y: auto;
  display: flex; flex-direction: column; gap: 18px;
}
.d-head { display: flex; align-items: center; gap: 12px; }
.avatar {
  width: 44px; height: 44px; border-radius: 10px;
  background: var(--accent-tint); color: var(--accent-text);
  display: inline-flex; align-items: center; justify-content: center;
  font-weight: 600;
}
.who { flex: 1; }
.name { font-size: 16px; font-weight: 700; display: flex; align-items: center; gap: 8px; }
.role { font-size: 12px; color: var(--text-3); margin-top: 3px; }
.close { color: var(--text-3); padding: 4px; }
.close:hover { color: var(--text); }
.sec { border-top: 1px solid var(--border); padding-top: 14px; }
.sec-t { font-weight: 600; font-size: 13px; margin-bottom: 10px; }
.kv { display: flex; justify-content: space-between; font-size: 12px; color: var(--text-2); padding: 4px 0; gap: 12px; }
.skill { display: flex; align-items: baseline; gap: 10px; padding: 5px 0; }
.sname { font-size: 12px; color: var(--accent-text); }
.sdesc { font-size: 12px; color: var(--text-3); }
.stats { display: grid; grid-template-columns: repeat(4, 1fr); gap: 8px; }
.stat {
  background: var(--surface-2);
  border-radius: var(--radius-sm);
  padding: 10px 8px;
  text-align: center;
}
.stat b { display: block; font-size: 17px; font-family: var(--font-latin); }
.stat b.ok { color: var(--st-running); }
.stat span { font-size: 10.5px; color: var(--text-3); }
.d-foot { margin-top: auto; display: flex; justify-content: flex-end; gap: 10px; }
</style>
