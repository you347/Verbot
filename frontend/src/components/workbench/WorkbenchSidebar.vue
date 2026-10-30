<script setup lang="ts">
/**
 * 本文件用途：工作台左栏（260px）—— 品牌 + 紧凑导航 + 新建任务 + 对话列表 + 后台任务列表 + 底部用户区。
 * 依据契约：本地Agent系统前端页面.pdf 第 1 页（三栏工作台左栏）
 * 参考实现：chatgpt_ui 的 Sidebar（260px 左栏 / 36px 导航项 / 底部账号区）
 * 数据来源：全部由父级（Dashboard）以真实接口数据传入，本组件不自行取数。
 * 说明：与 01 的新侧栏并存 —— 本组件只用于 /dashboard（01 的侧栏用于其余路由）。
 */
import { computed, onBeforeUnmount, onMounted, ref } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import { useUiStore } from '@/stores/ui'
import { bar_width, clean_title, format_relative_time } from '@/utils/format'
import type { WorkbenchBackgroundTask, WorkbenchConversationItem } from './types'

const props = defineProps<{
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

const emit = defineEmits<{
  select: [task_id: number]
  /** 置顶 / 取消置顶 */
  pin: [task_id: number, pinned: boolean]
  /** 重命名（父级弹窗并调接口） */
  rename: [task_id: number, current_title: string]
  /** 删除（父级二次确认并调接口） */
  remove: [task_id: number, title: string]
}>()

const route = useRoute()
const router = useRouter()
const ui = useUiStore()

/** 紧凑导航（对齐设计稿） */
const navs = [
  { to: '/agents', label: '智能体管理' },
  { to: '/outputs', label: '产出' },
  { to: '/skills', label: '技能中心' },
  { to: '/profile', label: '个人中心' }
]

const active_nav = computed(() => navs.find((n) => route.path.startsWith(n.to))?.to ?? '')

function go(path: string): void {
  void router.push(path)
}

/** 非终态：仍在进行中（与 stores/task 的 RUNNING_TASK_STATUSES 保持一致） */
const RUNNING = ['created', 'planning', 'executing', 'waiting_input', 'retrying']

/** 一行 = 一个聊天会话（key = session_id ?? id），多轮任务只占一行 */
interface SessionRow {
  key: string
  /** 用于导航 / 右键菜单 / 标题：该会话里最近的一条任务 */
  latest: WorkbenchConversationItem
  /** 用于状态点：优先展示仍在进行的轮次 */
  display: WorkbenchConversationItem
  count: number
  running: boolean
  /** 当前正在查看的任务是否属于这个会话（含更早的轮次） */
  contains_active: boolean
}

/** 排序用时间戳：解析不出就退化到 id（自增方向一致） */
function time_of(item: WorkbenchConversationItem): number {
  return Date.parse(item.updated_at ?? '') || item.id
}

const session_rows = computed<SessionRow[]>(() => {
  const map = new Map<string, SessionRow>()
  for (const c of props.conversations) {
    const key = c.session_id ?? String(c.id)
    const hit = map.get(key)
    if (!hit) {
      map.set(key, {
        key,
        latest: c,
        display: c,
        count: 1,
        running: RUNNING.includes(c.status),
        contains_active: props.active_task_id != null && props.active_task_id === c.id
      })
      continue
    }
    hit.count += 1
    if (props.active_task_id != null && props.active_task_id === c.id) {
      hit.contains_active = true
    }
    if (RUNNING.includes(c.status)) {
      hit.running = true
      if (time_of(c) > time_of(hit.display)) hit.display = c
    }
    if (time_of(c) > time_of(hit.latest)) hit.latest = c
  }
  return [...map.values()]
})

/** 进行中的会话（置顶，带状态点） */
const running_convs = computed(() => session_rows.value.filter((s) => s.running))

/** 已结束的会话（按最近活动时间倒序，列表接口本身已按创建时间倒序） */
const recent_convs = computed(() => session_rows.value.filter((s) => !s.running).slice(0, 20))

/** 状态点的颜色类（只表达「进行中 / 出错 / 等待」三种需要被注意的状态） */
function dot_class(status: string): string {
  if (status === 'error' || status === 'failed') return 's-error'
  if (status === 'waiting_input') return 's-waiting'
  return 's-running'
}

/* ------------------------------ 右键菜单 ------------------------------ */

/** 右键菜单状态（位置 + 目标任务） */
const menu = ref<{
  visible: boolean
  x: number
  y: number
  item: WorkbenchConversationItem | null
}>({ visible: false, x: 0, y: 0, item: null })

function open_menu(event: MouseEvent, item: WorkbenchConversationItem): void {
  event.preventDefault()
  // 菜单宽约 190px、高约 180px：靠近右/下边缘时向内收，避免被视口裁掉
  const width = 190
  const height = 190
  const x = Math.min(event.clientX, window.innerWidth - width - 8)
  const y = Math.min(event.clientY, window.innerHeight - height - 8)
  menu.value = { visible: true, x, y, item }
}

function close_menu(): void {
  menu.value.visible = false
}

function act_pin(): void {
  const item = menu.value.item
  if (!item) return
  emit('pin', item.id, !item.pinned)
  close_menu()
}

function act_rename(): void {
  const item = menu.value.item
  if (!item) return
  emit('rename', item.id, item.title)
  close_menu()
}

/** 在独立窗口中打开：新标签页直接定位到该任务 */
function act_open_window(): void {
  const item = menu.value.item
  if (!item) return
  window.open(`/dashboard?task=${item.id}`, '_blank', 'noopener')
  close_menu()
}

function act_remove(): void {
  const item = menu.value.item
  if (!item) return
  emit('remove', item.id, item.title)
  close_menu()
}

onMounted(() => document.addEventListener('click', close_menu))
onBeforeUnmount(() => document.removeEventListener('click', close_menu))
</script>

<template>
  <aside class="wb-side">
    <div class="wb-side__head">
      <button class="brand" title="返回智能体管理" @click="go('/agents')">
        <span class="brand__logo" aria-hidden="true" />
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

      <button v-ripple class="wb-side__new" @click="ui.openNewTask()">＋ 新建任务</button>
    </div>

    <div class="wb-side__body">
      <div class="wb-side__section">
        <div v-if="loading" class="wb-side__hint">加载中…</div>
        <div v-else-if="!conversations.length" class="wb-side__hint">暂无任务</div>

        <!-- 进行中：置顶，带状态点 -->
        <template v-if="running_convs.length">
          <div class="wb-side__title">
            进行中<span class="wb-side__count">{{ running_convs.length }}</span>
          </div>
          <button
          v-for="s in running_convs"
          :key="s.key"
          class="conv"
          :class="{ on: s.contains_active }"
          @click="emit('select', s.latest.id)"
          @contextmenu="open_menu($event, s.latest)"
        >
          <i class="conv__dot" :class="dot_class(s.display.status)" aria-hidden="true" />
          <span class="conv__t">{{ clean_title(s.latest.title) || `任务 #${s.latest.id}` }}</span>
          <span v-if="s.count > 1" class="conv__turns">{{ s.count }} 轮</span>
          <span class="conv__time">{{ format_relative_time(s.latest.updated_at) }}</span>
        </button>
      </template>

      <!-- 最近：已结束的会话，标题 + 轮次 + 相对时间 -->
      <template v-if="recent_convs.length">
        <div class="wb-side__title">最近</div>
        <button
          v-for="s in recent_convs"
          :key="s.key"
          class="conv"
          :class="{ on: s.contains_active }"
          @click="emit('select', s.latest.id)"
          @contextmenu="open_menu($event, s.latest)"
        >
          <span v-if="s.latest.pinned" class="conv__pin" aria-label="已置顶">
            <svg viewBox="0 0 12 12" width="10" height="10" fill="none" stroke="currentColor" stroke-width="1.4" stroke-linecap="round">
              <path d="M7.2 1.2 10.8 4.8 8.6 5.4 6.6 7.4 6 10.2 1.8 6 4.6 5.4 6.6 3.4z" />
            </svg>
          </span>
          <span class="conv__t">{{ clean_title(s.latest.title) || `任务 #${s.latest.id}` }}</span>
          <span v-if="s.count > 1" class="conv__turns">{{ s.count }} 轮</span>
          <span class="conv__time">{{ format_relative_time(s.latest.updated_at) }}</span>
        </button>
      </template>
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
            <span class="bt__pct">{{ t.progress }}%</span>
          </div>
          <div class="bt__bar"><i :style="{ width: bar_width(t.progress) }" /></div>
        </div>
      </div>
    </div>

    <button class="wb-side__foot" title="账户与更多" @click.stop="ui.toggleUserMenu($event)">
      <span class="wb-side__avatar">{{ (username || 'U').slice(0, 1).toUpperCase() }}</span>
      <span class="wb-side__user">{{ username || '未登录' }}</span>
      <span class="wb-side__rt" :class="{ on: realtime_connected }">
        <i class="rt__dot" />{{ realtime_connected ? '实时在线' : '实时离线' }}
      </span>
    </button>

    <!-- 任务右键菜单（Teleport 到 body，避免被 aside 的 overflow 裁剪） -->
    <Teleport to="body">
      <div
        v-if="menu.visible"
        class="ctx"
        :style="{ left: `${menu.x}px`, top: `${menu.y}px` }"
        role="menu"
        @click.stop
      >
        <button class="ctx__item" role="menuitem" @click="act_pin">
          <svg viewBox="0 0 16 16" width="15" height="15" fill="none" stroke="currentColor" stroke-width="1.4" stroke-linecap="round" stroke-linejoin="round">
            <path d="M9.5 1.5 14.5 6.5 11.6 7.3 9.2 9.7 8.4 13.2 2.8 7.6 6.3 6.8 8.7 4.4z" />
          </svg>
          {{ menu.item?.pinned ? '取消置顶' : '置顶' }}
        </button>
        <button class="ctx__item" role="menuitem" @click="act_rename">
          <svg viewBox="0 0 16 16" width="15" height="15" fill="none" stroke="currentColor" stroke-width="1.4" stroke-linecap="round" stroke-linejoin="round">
            <path d="M11.2 2.2 13.8 4.8 5.4 13.2 2 14 2.8 10.6z" />
          </svg>
          重命名
        </button>
        <div class="ctx__sep" />
        <button class="ctx__item" role="menuitem" @click="act_open_window">
          <svg viewBox="0 0 16 16" width="15" height="15" fill="none" stroke="currentColor" stroke-width="1.4" stroke-linecap="round" stroke-linejoin="round">
            <path d="M9 2h5v5M14 2 7.5 8.5M12 10v3.5H2.5V4H6" />
          </svg>
          在独立窗口中打开
        </button>
        <div class="ctx__sep" />
        <button class="ctx__item is-danger" role="menuitem" @click="act_remove">
          <svg viewBox="0 0 16 16" width="15" height="15" fill="none" stroke="currentColor" stroke-width="1.4" stroke-linecap="round" stroke-linejoin="round">
            <path d="M3 4.5h10M6.5 4.5V2.8h3v1.7M4.5 4.5 5.2 13h5.6l.7-8.5M6.8 7v3.5M9.2 7v3.5" />
          </svg>
          删除任务
        </button>
      </div>
    </Teleport>
  </aside>
</template>

<style scoped>
/*
 * 左栏（clone 形态）：260px、比主底更深一档、36px 导航行、13px 条目。
 * 令牌全部带兜底：01 的 --shell-bg / --shell-border 合并前先用近似值。
 */
.wb-side {
  width: var(--shell-w, 260px);
  flex-shrink: 0;
  display: flex;
  flex-direction: column;
  min-height: 0;
  background: var(--shell-bg, #171717);
  border-right: 1px solid var(--shell-border, rgba(255, 255, 255, 0.1));
}
/* 亮色下的兜底：即使 01 的 --shell-bg 还没落到 light 作用域，也不出现「亮底黑栏」 */
:root[data-theme='light'] .wb-side {
  background: var(--shell-bg, #f9f9f9);
  border-right-color: var(--shell-border, rgba(0, 0, 0, 0.06));
}

/* 宽屏才 260；中屏收窄，把空间给会话 */
@media (max-width: 1280px) {
  .wb-side {
    width: 232px;
  }
}
@media (max-width: 1080px) {
  .wb-side {
    width: 208px;
  }
}

.wb-side__head {
  flex: none;
  display: flex;
  flex-direction: column;
  gap: 6px;
  padding: 8px 8px 4px;
}

.brand {
  display: flex;
  align-items: center;
  gap: 8px;
  height: var(--topbar-h, 52px);
  padding: 0 8px;
  border: none;
  background: transparent;
  cursor: pointer;
}
.brand__logo {
  width: 22px;
  height: 22px;
  flex: none;
  background-color: var(--text, #ececec);
  -webkit-mask: url('@/assets/brand/verbot-mark.png') center / contain no-repeat;
  mask: url('@/assets/brand/verbot-mark.png') center / contain no-repeat;
}
.brand__name {
  font-family: var(--font-latin);
  font-weight: 600;
  font-size: 16px;
  letter-spacing: -0.01em;
  color: var(--text, #ececec);
}

/* 导航：36px 行高 / 圆角 8 */
.nav {
  display: flex;
  flex-direction: column;
  gap: 1px;
}
.nav__item {
  display: flex;
  align-items: center;
  height: 36px;
  padding: 0 8px;
  border: none;
  border-radius: var(--radius-md, 8px);
  background: transparent;
  font-family: inherit;
  font-size: 14px;
  color: var(--text-2, #b4b4b4);
  text-align: left;
  cursor: pointer;
  transition: background 120ms ease, color 120ms ease;
}
.nav__item:hover {
  background: var(--surface-hover, rgba(255, 255, 255, 0.1));
  color: var(--text, #ececec);
}
.nav__item.on {
  background: var(--surface-hover, rgba(255, 255, 255, 0.1));
  color: var(--text, #ececec);
  font-weight: 500;
}

/* 新建任务：实底主色，36px */
.wb-side__new {
  display: flex;
  align-items: center;
  justify-content: center;
  height: 36px;
  margin: 4px 0 2px;
  border: none;
  border-radius: var(--radius-md, 8px);
  background: var(--accent, #ececec);
  color: var(--accent-contrast, #0d0d0d);
  font-family: inherit;
  font-size: 13px;
  font-weight: 500;
  cursor: pointer;
  transition: background 120ms ease;
}
.wb-side__new:hover {
  background: var(--accent-hover, #ffffff);
}

/* 列表区：独立滚动 */
.wb-side__body {
  flex: 1;
  min-height: 0;
  overflow-y: auto;
  padding: 4px 8px 8px;
}

.wb-side__section {
  padding: 0;
}

.wb-side__title {
  display: flex;
  align-items: center;
  justify-content: space-between;
  padding: 16px 8px 6px;
  font-size: 12px;
  font-weight: 500;
  color: var(--text-3, #9b9b9b);
}
.wb-side__count {
  padding: 0 6px;
  border: 1px solid var(--border, rgba(255, 255, 255, 0.1));
  border-radius: var(--radius-pill, 999px);
  font-size: 12px;
  font-weight: 400;
  color: var(--text-3, #9b9b9b);
}
.wb-side__hint {
  padding: 6px 8px 8px;
  font-size: 13px;
  line-height: 1.5;
  color: var(--text-3, #9b9b9b);
}

/* 会话条目：34px 一行 */
.conv {
  position: relative;
  display: flex;
  align-items: center;
  gap: 8px;
  width: 100%;
  height: 34px;
  padding: 0 8px;
  border: none;
  border-radius: var(--radius-md, 8px);
  background: transparent;
  font-size: 13px;
  color: var(--text-2, #b4b4b4);
  text-align: left;
  cursor: pointer;
  transition: background 120ms ease, color 120ms ease;
}
.conv:hover {
  background: var(--surface-hover, rgba(255, 255, 255, 0.08));
  color: var(--text, #ececec);
}
.conv.on {
  background: var(--surface-hover, rgba(255, 255, 255, 0.1));
  color: var(--text, #ececec);
  font-weight: 500;
}
.conv__t {
  flex: 1;
  min-width: 0;
  overflow: hidden;
  white-space: nowrap;
  text-overflow: ellipsis;
}
.conv__time {
  flex: none;
  font-size: 12px;
  color: var(--text-3, #9b9b9b);
}
/* 会话轮次：同一聊天区的多轮任务只占一行，右侧标出轮数 */
.conv__turns {
  flex: none;
  padding: 0 6px;
  border: 1px solid var(--border, rgba(255, 255, 255, 0.1));
  border-radius: var(--radius-pill, 999px);
  font-size: 12px;
  line-height: 16px;
  color: var(--text-3, #9b9b9b);
}
.conv__dot {
  width: 6px;
  height: 6px;
  flex: none;
  border-radius: 50%;
  background: var(--st-idle, #667c8d);
}
.conv__dot.s-running {
  background: var(--st-running, #2fd08a);
}
.conv__dot.s-waiting {
  background: var(--st-waiting, #e3a72f);
}
.conv__dot.s-error {
  background: var(--st-error, #ff5a47);
}
.conv__pin {
  flex: none;
  color: var(--text-3, #9b9b9b);
  display: inline-flex;
  align-items: center;
}

/* 右键菜单 */
.ctx {
  position: fixed;
  z-index: 200;
  min-width: 172px;
  padding: 4px;
  background: var(--surface-elevated, #303030);
  border: 1px solid var(--border, rgba(255, 255, 255, 0.1));
  border-radius: var(--radius-lg, 12px);
  box-shadow: var(--shadow-lg, 0 8px 24px rgba(0, 0, 0, 0.35));
}
.ctx__item {
  display: flex;
  align-items: center;
  gap: 8px;
  width: 100%;
  padding: 8px;
  border: none;
  border-radius: var(--radius-md, 8px);
  background: transparent;
  font-family: inherit;
  font-size: 13px;
  color: var(--text-2, #b4b4b4);
  text-align: left;
  cursor: pointer;
  transition: background 120ms ease, color 120ms ease;
}
.ctx__item:hover {
  background: var(--surface-hover, rgba(255, 255, 255, 0.1));
  color: var(--text, #ececec);
}
.ctx__item svg {
  flex: none;
  opacity: 0.75;
}
.ctx__item.is-danger {
  color: var(--st-error, #ff5a47);
}
.ctx__sep {
  height: 1px;
  margin: 4px 0;
  background: var(--border, rgba(255, 255, 255, 0.1));
}

/* 后台任务：状态点 + 真实进度 */
.bt {
  padding: 2px 8px 8px;
}
.bt__row {
  display: flex;
  align-items: center;
  gap: 6px;
  font-size: 12px;
  color: var(--text-2, #b4b4b4);
}
.bt__dot {
  width: 6px;
  height: 6px;
  flex: none;
  border-radius: 50%;
  background: var(--st-idle, #667c8d);
}
.bt__dot.s-running {
  background: var(--st-running, #2fd08a);
}
.bt__dot.s-waiting {
  background: var(--st-waiting, #e3a72f);
}
.bt__dot.s-error {
  background: var(--st-error, #ff5a47);
}
.bt__t {
  flex: 1;
  min-width: 0;
  overflow: hidden;
  white-space: nowrap;
  text-overflow: ellipsis;
}
.bt__pct {
  flex: none;
  font-size: 12px;
  color: var(--text-3, #9b9b9b);
}
.bt__bar {
  margin-top: 4px;
  height: 3px;
  border-radius: var(--radius-pill, 999px);
  background: var(--surface-3, #303030);
  overflow: hidden;
}
.bt__bar i {
  display: block;
  height: 100%;
  border-radius: inherit;
  background: var(--st-running, #2fd08a);
}

/* 底部账户区 */
.wb-side__foot {
  flex: none;
  display: flex;
  align-items: center;
  gap: 8px;
  height: 52px;
  padding: 0 12px;
  border: none;
  border-top: 1px solid var(--border, rgba(255, 255, 255, 0.1));
  background: transparent;
  font-family: inherit;
  font-size: 12px;
  color: var(--text-2, #b4b4b4);
  cursor: pointer;
  transition: background 120ms ease;
}
.wb-side__foot:hover {
  background: var(--surface-hover, rgba(255, 255, 255, 0.08));
}
.wb-side__avatar {
  width: 22px;
  height: 22px;
  flex: none;
  display: grid;
  place-items: center;
  border-radius: 50%;
  background: var(--accent, #ececec);
  color: var(--accent-contrast, #0d0d0d);
  font-family: var(--font-latin);
  font-size: 12px;
  font-weight: 600;
}
.wb-side__user {
  flex: 1;
  min-width: 0;
  overflow: hidden;
  white-space: nowrap;
  text-overflow: ellipsis;
  text-align: left;
  font-size: 13px;
  color: var(--text, #ececec);
}
.wb-side__rt {
  display: inline-flex;
  align-items: center;
  gap: 4px;
  flex: none;
  font-size: 12px;
  color: var(--text-3, #9b9b9b);
}
.rt__dot {
  width: 6px;
  height: 6px;
  border-radius: 50%;
  background: var(--st-idle, #667c8d);
}
.wb-side__rt.on {
  color: var(--st-running, #2fd08a);
}
.wb-side__rt.on .rt__dot {
  background: var(--st-running, #2fd08a);
  animation: wb-pulse 1.4s ease-in-out infinite;
}
@keyframes wb-pulse {
  0%,
  100% {
    opacity: 1;
  }
  50% {
    opacity: 0.3;
  }
}
@media (prefers-reduced-motion: reduce) {
  .wb-side__rt.on .rt__dot {
    animation: none;
  }
}
</style>
