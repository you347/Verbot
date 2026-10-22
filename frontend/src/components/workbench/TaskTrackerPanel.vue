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
import { onMounted, ref } from 'vue'
import StatusBadge from '@/components/StatusBadge.vue'
import { bar_width } from '@/utils/format'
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

/* ------------------------------ 折叠（右栏收纳） ----------------------------- */

const COLLAPSE_KEY = 'verbot-wb-tracker-collapsed'

/** 是否折叠（折叠后只留 44px 竖条，把横向空间还给中间工作区） */
const collapsed = ref(false)

function toggle(): void {
  collapsed.value = !collapsed.value
  try {
    localStorage.setItem(COLLAPSE_KEY, collapsed.value ? '1' : '0')
  } catch {
    // 隐私模式下 localStorage 不可写，忽略即可（仅失去持久化）
  }
}

/** 首访默认值：窄屏先收右栏，别把中栏挤成逐字竖排；用户手动展开后记住他的选择 */
function default_collapsed(): boolean {
  try {
    const stored = localStorage.getItem(COLLAPSE_KEY)
    if (stored === '1') return true
    if (stored === '0') return false
  } catch {
    // 隐私模式读不到，走视口判断
  }
  return window.innerWidth < 1180
}

onMounted(() => {
  collapsed.value = default_collapsed()
})
</script>

<template>
  <aside class="wb-tracker" :class="{ 'is-collapsed': collapsed }">
    <!-- 折叠态：只留一条竖边 + 展开按钮（把横向空间还给中间工作区） -->
    <button
      v-if="collapsed"
      type="button"
      class="wb-tracker__expand"
      title="展开右侧面板"
      @click="toggle"
    >
      «
    </button>

    <template v-else>
      <!-- 折叠按钮（贴右栏右上角） -->
      <button
        type="button"
        class="wb-tracker__collapse"
        title="收起右侧面板"
        @click="toggle"
      >
        »
      </button>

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
    </template>
  </aside>
</template>

<style scoped>
/*
 * 右栏：三块"图例"——追踪、技能、记忆，外加一块说明性的终端占位。
 * 栏身不铺底（它是页面留白），块靠色阶 + 阴影浮起来，标题走全大写窄体。
 */
.wb-tracker {
  width: 300px;
  flex-shrink: 0;
  overflow-y: auto;
  padding: var(--sp-3) var(--sp-4) var(--sp-4) 0;
  display: flex;
  flex-direction: column;
  gap: var(--sp-3);
  transition: width var(--dur-slow) var(--ease-out);
}
.wb-tracker.is-collapsed {
  width: 44px;
  padding: var(--sp-3) 0 var(--sp-3) 0;
  align-items: center;
}

/* 窄屏：右栏先瘦身，中栏（对话 + 输入条）才是主角，不能被挤成竖排 */
@media (max-width: 1280px) {
  .wb-tracker {
    width: 264px;
    padding-right: var(--sp-3);
  }
}
@media (max-width: 1080px) {
  .wb-tracker {
    width: 236px;
  }
}

.wb-tracker__collapse {
  align-self: flex-end;
  flex: 0 0 auto;
  width: 26px;
  height: 22px;
  display: flex;
  align-items: center;
  justify-content: center;
  border-radius: var(--radius-sm);
  border: 1px solid var(--border);
  background: var(--surface-2);
  color: var(--text-3);
  font-size: var(--fs-sm);
  line-height: 1;
  margin-bottom: calc(var(--sp-1) * -1);
  transition:
    background var(--dur-fast) var(--ease-out),
    color var(--dur-fast) var(--ease-out),
    border-color var(--dur-fast) var(--ease-out);
}
.wb-tracker__collapse:hover {
  background: var(--surface-3);
  border-color: var(--accent);
  color: var(--accent);
}
.wb-tracker__expand {
  position: sticky;
  top: 0;
  flex: 0 0 auto;
  width: 30px;
  height: 30px;
  display: flex;
  align-items: center;
  justify-content: center;
  border-radius: var(--radius-sm);
  background: var(--surface-2);
  border: 1px solid var(--border);
  color: var(--text-2);
  font-size: var(--fs-sm);
  line-height: 1;
  transition:
    background var(--dur-fast) var(--ease-out),
    border-color var(--dur-fast) var(--ease-out),
    color var(--dur-fast) var(--ease-out);
}
.wb-tracker__expand:hover {
  background: var(--surface-3);
  border-color: var(--accent);
  color: var(--accent);
}

/* 区块分级靠色阶 + 阴影，不画描边（描边只留给输入控件和表格线） */
.block {
  background: var(--surface);
  border-radius: var(--radius-lg);
  box-shadow: var(--shadow-card);
  overflow: hidden;
}
.block__head {
  display: flex;
  align-items: center;
  justify-content: space-between;
  padding: var(--sp-2) var(--sp-2);
  background: var(--surface-2);
}
.block__title {
  font-family: var(--font-cond);
  font-size: var(--fs-xs);
  font-weight: var(--fw-semibold);
  letter-spacing: 0.06em;
  text-transform: uppercase;
  color: var(--text-2);
}
.block__hint {
  font-family: var(--font-mono);
  font-size: var(--fs-xs);
  letter-spacing: 0.04em;
  color: var(--text-3);
}

.tracker-list {
  display: flex;
  flex-direction: column;
}
.tracker__row {
  padding: var(--sp-2) var(--sp-2);
  border-bottom: 1px solid var(--border);
}
.tracker__row:last-child {
  border-bottom: 0;
}
.tracker__name {
  font-size: var(--fs-sm);
  font-weight: var(--fw-medium);
  color: var(--text);
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: var(--sp-2);
}
.tracker__task {
  margin-top: var(--sp-1);
  font-size: var(--fs-xs);
  color: var(--text-3);
  overflow: hidden;
  white-space: nowrap;
  text-overflow: ellipsis;
}
.tracker__bar {
  margin-top: var(--sp-1);
  height: 4px;
  border-radius: var(--radius-xs);
  background: var(--surface-3);
  overflow: hidden;
}
.tracker__bar i {
  display: block;
  height: 100%;
  border-radius: var(--radius-xs);
  background: var(--st-running);
  background-image: repeating-linear-gradient(
    45deg,
    rgba(255, 255, 255, 0.26) 0 1px,
    transparent 1px 4px
  );
  transition: width var(--dur-slow) var(--ease-out);
}

.skill {
  display: flex;
  align-items: baseline;
  gap: var(--sp-2);
  padding: var(--sp-2) var(--sp-2);
  border-bottom: 1px solid var(--border);
  font-size: var(--fs-xs);
}
.skill:last-child {
  border-bottom: 0;
}
.skill__code {
  font-family: var(--font-mono);
  font-size: var(--fs-xs);
  color: var(--accent-text);
  letter-spacing: 0.02em;
}
.skill__name {
  flex: 1;
  min-width: 0;
  overflow: hidden;
  white-space: nowrap;
  text-overflow: ellipsis;
  color: var(--text-3);
  font-size: var(--fs-xs);
}

/* 四象限：1px 网格分隔，像图例表 */
.quads {
  display: grid;
  grid-template-columns: 1fr 1fr;
  gap: 1px;
  background: var(--border);
}
.quad {
  background: var(--surface);
  padding: var(--sp-2) var(--sp-2);
}
.quad__name {
  font-family: var(--font-cond);
  font-size: var(--fs-nano);
  font-weight: var(--fw-semibold);
  letter-spacing: 0.12em;
  text-transform: uppercase;
  color: var(--text-3);
}
.quad__desc {
  margin-top: var(--sp-1);
  font-size: var(--fs-micro);
  color: var(--text-4);
  line-height: 1.45;
}
.quad__count {
  margin-top: var(--sp-1);
  font-family: var(--font-mono);
  font-size: var(--fs-sm);
  font-weight: var(--fw-medium);
  color: var(--text);
}

/* 终端占位：虚线框，明确"这里没有真实数据" */
.terminal {
  padding: var(--sp-2) var(--sp-2);
  border-top: 1px dashed var(--border);
  display: flex;
  flex-direction: column;
  gap: var(--sp-1);
}
.terminal__line {
  font-family: var(--font-mono);
  font-size: var(--fs-xs);
  line-height: 1.55;
  color: var(--text-4);
}
</style>
