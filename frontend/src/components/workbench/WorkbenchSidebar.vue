<script setup lang="ts">
/**
 * 本文件用途：工作台左栏（约 240px）—— 品牌 + 紧凑导航 + 新建任务 + 对话列表 + 后台任务列表 + 底部用户区。
 * 依据契约：本地Agent系统前端页面.pdf 第 1 页（三栏工作台左栏）
 * 参考实现：fronted_example/src/components/SideBar.vue（布局与视觉权威）
 * 数据来源：全部由父级（Dashboard）以真实接口数据传入，本组件不自行取数。
 * 视觉：复用 theme.css 令牌类（.btn/.badge/.chip），不硬编码色值。
 */
import { computed } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import { useUiStore } from '@/stores/ui'
import type { WorkbenchBackgroundTask, WorkbenchConversationItem } from './types'

defineProps<{
  /** 对话列表（真实：任务列表） */
  conversations: WorkbenchConversationItem[]
  /** 后台任务（真实：Agent 实时状态中正在执行的任务） */
  background_tasks: WorkbenchBackgroundTask[]
  /** 当前选中任务 ID */
  active_task_id?: number | null
  /** 当前登录用户名 */
  username?: string
  /** 实时通道是否在线 */
  realtime_connected?: boolean
  /** 左栏数据加载态 */
  loading?: boolean
}>()

const emit = defineEmits<{ select: [task_id: number] }>()

const route = useRoute()
const router = useRouter()
const ui = useUiStore()

/** 紧凑导航（对齐设计稿） */
const navs = [
  { to: '/agents', label: '智能体管理' },
  { to: '/outputs', label: '产出' },
  { to: '/skills', label: '技能' },
  { to: '/profile', label: '个人中心' }
]

const active_nav = computed(() => navs.find((n) => route.path.startsWith(n.to))?.to ?? '')

function go(path: string): void {
  void router.push(path)
}

/** 进度条宽度（越界裁剪，避免异常值溢出） */
function bar_width(progress: number): string {
  const value = Number(progress)
  const safe = Number.isNaN(value) ? 0 : Math.min(100, Math.max(0, Math.round(value)))
  return `${safe}%`
}
</script>

<template>
  <aside class="wb-side">
    <div class="wb-side__head">
      <button class="brand" title="返回智能体管理" @click="go('/agents')">
        <span class="brand__logo">V</span>
        <span class="brand__name">Verbot</span>
      </button>

      <nav class="nav">
        <button
          v-for="n in navs"
          :key="n.to"
          class="nav__item"
          :class="{ on: active_nav === n.to }"
          @click="go(n.to)"
        >
          {{ n.label }}
        </button>
      </nav>

      <button class="btn btn-primary wb-side__new" @click="ui.openNewTask()">+ 新建任务</button>
    </div>

    <div class="wb-side__section">
      <div class="wb-side__title">对话</div>
      <div v-if="loading" class="wb-side__hint">加载中…</div>
      <div v-else-if="!conversations.length" class="wb-side__hint">暂无任务会话</div>
      <button
        v-for="c in conversations"
        :key="c.id"
        class="conv"
        :class="{ on: c.id === active_task_id }"
        @click="emit('select', c.id)"
      >
        <span class="conv__t">{{ c.title || `任务 #${c.id}` }}</span>
        <span class="conv__meta mono">{{ c.status }}</span>
      </button>
    </div>

    <div class="wb-side__section">
      <div class="wb-side__title">后台任务</div>
      <div v-if="!background_tasks.length" class="wb-side__hint">
        暂无执行中的后台任务（来源：Agent 实时状态）
      </div>
      <div v-for="t in background_tasks" :key="t.agent_id" class="bt">
        <div class="bt__row">
          <i class="bt__dot" :class="`s-${t.status}`" />
          <span class="bt__t">{{ t.task_title || `任务 #${t.task_id}` }}</span>
          <span class="bt__pct mono">{{ t.progress }}%</span>
        </div>
        <div class="bt__bar"><i :style="{ width: bar_width(t.progress) }" /></div>
      </div>
    </div>

    <button class="wb-side__foot" title="账户与更多" @click.stop="ui.toggleUserMenu($event)">
      <span class="wb-side__avatar">{{ (username || 'U').slice(0, 1).toUpperCase() }}</span>
      <span class="wb-side__user mono">{{ username || '未登录' }}</span>
      <span class="wb-side__rt mono" :class="{ on: realtime_connected }">
        <i class="rt__dot" />{{ realtime_connected ? '实时在线' : '实时离线' }}
      </span>
    </button>
  </aside>
</template>

<style scoped>
.wb-side {
  width: 240px;
  flex-shrink: 0;
  display: flex;
  flex-direction: column;
  background: var(--surface);
  border-right: 1px solid var(--border);
  overflow-y: auto;
}

.wb-side__head {
  padding: 14px 12px 10px;
  display: flex;
  flex-direction: column;
  gap: 10px;
}

.brand {
  display: flex;
  align-items: center;
  gap: 8px;
}
.brand__logo {
  width: 26px;
  height: 26px;
  border-radius: 7px;
  background: var(--accent);
  color: #fff;
  display: inline-flex;
  align-items: center;
  justify-content: center;
  font-family: var(--font-latin);
  font-weight: 700;
  font-size: 14px;
}
.brand__name {
  font-weight: 700;
  font-size: 15px;
}

.nav {
  display: flex;
  flex-wrap: wrap;
  gap: 4px;
}
.nav__item {
  padding: 5px 10px;
  border-radius: var(--radius-sm);
  font-size: 12px;
  color: var(--text-2);
}
.nav__item:hover {
  color: var(--text);
  background: var(--surface-2);
}
.nav__item.on {
  color: var(--accent-text);
  background: var(--accent-tint);
}

.wb-side__new {
  width: 100%;
}

.wb-side__section {
  padding: 6px 8px;
}
.wb-side__title {
  font-size: 12px;
  color: var(--text-3);
  padding: 6px 8px;
}
.wb-side__hint {
  font-size: 12px;
  color: var(--text-3);
  padding: 4px 8px 8px;
  line-height: 1.5;
}

.conv {
  display: flex;
  flex-direction: column;
  gap: 3px;
  width: 100%;
  text-align: left;
  padding: 9px 10px;
  border-radius: var(--radius-sm);
  margin-bottom: 2px;
}
.conv:hover {
  background: var(--surface-2);
}
.conv.on {
  background: var(--surface-3);
}
.conv__t {
  font-size: 13px;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}
.conv__meta {
  font-size: 11px;
  color: var(--text-3);
}

.bt {
  padding: 8px 10px;
  border-radius: var(--radius-sm);
  background: var(--surface-2);
  margin: 0 4px 6px;
}
.bt__row {
  display: flex;
  align-items: center;
  gap: 7px;
  font-size: 12px;
}
.bt__t {
  flex: 1;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}
.bt__dot {
  width: 7px;
  height: 7px;
  border-radius: 50%;
  flex-shrink: 0;
  background: var(--st-idle);
}
.bt__dot.s-running,
.bt__dot.s-executing,
.bt__dot.s-planning,
.bt__dot.s-retrying {
  background: var(--st-running);
}
.bt__dot.s-waiting_input {
  background: var(--st-waiting);
}
.bt__dot.s-done {
  background: var(--st-done);
}
.bt__dot.s-error {
  background: var(--st-error);
}
.bt__pct {
  font-size: 11px;
  color: var(--text-3);
}
.bt__bar {
  height: 3px;
  border-radius: 2px;
  background: var(--border);
  margin-top: 7px;
  overflow: hidden;
}
.bt__bar i {
  display: block;
  height: 100%;
  background: var(--accent);
  border-radius: 2px;
}

.wb-side__foot {
  margin-top: auto;
  padding: 12px;
  border-top: 1px solid var(--border);
  display: flex;
  align-items: center;
  gap: 8px;
  width: 100%;
  font-size: 12px;
  color: var(--text-3);
}
.wb-side__foot:hover {
  background: var(--surface-2);
}
.wb-side__avatar {
  width: 26px;
  height: 26px;
  border-radius: 50%;
  background: var(--accent);
  color: #fff;
  font-size: 11px;
  font-weight: 600;
  display: inline-flex;
  align-items: center;
  justify-content: center;
  flex-shrink: 0;
}
.wb-side__user {
  flex: 1;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
  text-align: left;
}
.wb-side__rt {
  display: inline-flex;
  align-items: center;
  gap: 5px;
  flex-shrink: 0;
  color: var(--text-3);
}
.rt__dot {
  width: 7px;
  height: 7px;
  border-radius: 50%;
  background: var(--st-idle);
}
.wb-side__rt.on .rt__dot {
  background: var(--st-running);
  animation: pulse 1.4s ease-in-out infinite;
}
</style>