<script setup lang="ts">
/**
 * 本文件用途：工作台右栏（约 300px）—— 任务追踪 + 已绑定 Skill + 四象限记忆 + 桌面终端。
 * 依据契约：
 *   - contracts/openapi/java-api.yaml（AgentListItem / AgentRealtimeStatus / AgentSkillRef）
 *   - contracts/ws/events.md 5.1 / 5.2（agent_status / task_progress 实时更新）
 * 参考实现：fronted_example/src/components/TaskTracker.vue（布局与视觉权威）
 * 真实性约束：
 *   - 任务追踪 / 已绑定 Skill / 四象限计数均来自真实接口；
 *   - 桌面终端（ESP32 / MQTT）无 P1 后端，仅显示「P4 规划中」占位，绝不伪造在线或 MQTT 状态。
 */
import StatusBadge from '@/components/StatusBadge.vue'
import type { WorkbenchMemoryQuadrant, WorkbenchSkillRef, WorkbenchTrackerRow } from './types'

defineProps<{
  /** 任务追踪行（Agent 名称 + 状态 + 当前任务 + 进度） */
  trackers: WorkbenchTrackerRow[]
  /** 当前任务的执行 Agent 名称（用于 Skill 区块说明） */
  agent_name?: string
  /** 已绑定 Skill（真实：AgentDetail.skills） */
  skills: WorkbenchSkillRef[]
  /** 四象限记忆（2×2） */
  memory: WorkbenchMemoryQuadrant[]
  loading?: boolean
}>()

/** 进度条宽度（越界裁剪） */
function bar_width(progress: number): string {
  const value = Number(progress)
  const safe = Number.isNaN(value) ? 0 : Math.min(100, Math.max(0, Math.round(value)))
  return `${safe}%`
}
</script>

<template>
  <aside class="wb-tracker">
    <!-- 任务追踪 -->
    <section class="card block">
      <div class="block__head">
        <span class="block__title">任务追踪</span>
        <span class="block__hint mono">{{ trackers.length }} Agent</span>
      </div>
      <div v-if="loading" class="block__hint">加载中…</div>
      <div v-else-if="!trackers.length" class="block__hint">暂无 Agent 状态数据</div>
      <div class="tracker-list">
        <div v-for="t in trackers" :key="t.agent_id" class="tracker">
          <div class="tracker__row">
            <span class="tracker__name">{{ t.name || `Agent #${t.agent_id}` }}</span>
            <StatusBadge :status="t.status" />
          </div>
          <div class="tracker__task mono">
            {{ t.task_id != null ? (t.task_title || `任务 #${t.task_id}`) : '空闲' }}
          </div>
          <div v-if="t.task_id != null" class="tracker__bar">
            <i :style="{ width: bar_width(t.progress) }" />
          </div>
        </div>
      </div>
    </section>

    <!-- 已绑定 Skill -->
    <section class="card block">
      <div class="block__head">
        <span class="block__title">已绑定 Skill</span>
        <span v-if="agent_name" class="block__hint mono">{{ agent_name }}</span>
      </div>
      <div v-if="!skills.length" class="block__hint">当前任务未关联 Agent 或该 Agent 未绑定 Skill</div>
      <div v-for="s in skills" :key="s.id" class="skill">
        <span class="skill__code mono">{{ s.skill_code }}</span>
        <span class="skill__name">{{ s.name }}</span>
      </div>
    </section>

    <!-- 四象限记忆（2×2） -->
    <section class="card block">
      <div class="block__head">
        <span class="block__title">四象限记忆</span>
      </div>
      <div class="quads">
        <div v-for="q in memory" :key="q.key" class="quad">
          <div class="quad__name">{{ q.name }}</div>
          <div class="quad__desc">{{ q.desc }}</div>
          <div class="quad__count mono">
            {{ q.count != null ? `${q.count} 条` : '未提供' }}
          </div>
        </div>
      </div>
    </section>

    <!-- 桌面终端（无 P1 后端，占位，不伪造状态） -->
    <section class="card block">
      <div class="block__head">
        <span class="block__title">桌面终端</span>
        <span class="block__hint mono">P4 规划中</span>
      </div>
      <div class="terminal">
        <div class="terminal__line mono">ESP32 / MQTT 终端为 P4–P5 阶段能力，当前无后端接口。</div>
        <div class="terminal__line mono">不显示在线 / 离线或 MQTT 连接状态（避免伪造实时状态）。</div>
      </div>
    </section>
  </aside>
</template>

<style scoped>
.wb-tracker {
  width: 300px;
  flex-shrink: 0;
  overflow-y: auto;
  padding: 12px 16px 16px 0;
  display: flex;
  flex-direction: column;
  gap: 12px;
}
.block {
  padding: 14px;
}
.block__head {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 8px;
  margin-bottom: 10px;
}
.block__title {
  font-weight: 600;
  font-size: 13px;
}
.block__hint {
  font-size: 11px;
  color: var(--text-3);
}

.tracker-list {
  display: flex;
  flex-direction: column;
  gap: 12px;
}
.tracker__row {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 8px;
}
.tracker__name {
  font-size: 12.5px;
  font-weight: 500;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}
.tracker__task {
  font-size: 11px;
  color: var(--text-3);
  margin-top: 4px;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}
.tracker__bar {
  height: 4px;
  border-radius: 2px;
  background: var(--border);
  margin-top: 6px;
  overflow: hidden;
}
.tracker__bar i {
  display: block;
  height: 100%;
  background: var(--st-running);
  border-radius: 2px;
}

.skill {
  display: flex;
  align-items: baseline;
  gap: 10px;
  padding: 5px 0;
}
.skill__code {
  font-size: 12px;
  color: var(--accent-text);
  flex-shrink: 0;
}
.skill__name {
  font-size: 12px;
  color: var(--text-3);
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}

.quads {
  display: grid;
  grid-template-columns: 1fr 1fr;
  gap: 8px;
}
.quad {
  background: var(--accent-tint);
  border-radius: var(--radius-sm);
  padding: 8px;
}
.quad__name {
  font-size: 12px;
  font-weight: 600;
  color: var(--accent-text);
}
.quad__desc {
  font-size: 10.5px;
  color: var(--text-3);
  margin-top: 2px;
}
.quad__count {
  font-size: 10.5px;
  color: var(--text-2);
  margin-top: 6px;
}

.terminal {
  background: var(--bg);
  border: 1px solid var(--border-strong);
  border-radius: var(--radius-sm);
  padding: 10px 12px;
  display: flex;
  flex-direction: column;
  gap: 6px;
}
.terminal__line {
  font-size: 11px;
  color: var(--text-3);
  line-height: 1.6;
}
</style>