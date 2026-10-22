<script setup lang="ts">
/**
 * 本文件用途：工作台左栏（约 240px）—— 品牌 + 紧凑导航 + 新建任务 + 对话列表 + 后台任务列表 + 底部用户区。
 * 依据契约：本地Agent系统前端页面.pdf 第 1 页（三栏工作台左栏）
 * 参考实现：fronted_example/src/components/SideBar.vue（布局与视觉权威）
 * 数据来源：全部由父级（Dashboard）以真实接口数据传入，本组件不自行取数。
 * 视觉：复用 theme.css 令牌类（.btn/.badge/.chip），不硬编码色值。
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
  { to: '/skills', label: '技能' },
  { to: '/profile', label: '个人中心' }
]

const active_nav = computed(() => navs.find((n) => route.path.startsWith(n.to))?.to ?? '')

function go(path: string): void {
  void router.push(path)
}

/** 非终态：仍在进行中（与 stores/task 的 RUNNING_TASK_STATUSES 保持一致） */
const RUNNING = ['created', 'planning', 'executing', 'waiting_input', 'retrying']

/** 进行中的任务（置顶，带状态点） */
const running_convs = computed(() =>
  props.conversations.filter((c) => RUNNING.includes(c.status))
)

/** 已结束的任务（按最近活动时间倒序，列表接口本身已按创建时间倒序） */
const recent_convs = computed(() =>
  props.conversations
    .filter((c) => !RUNNING.includes(c.status))
    .slice(0, 20)
)

/** 状态点的颜色类（只表达「进行中 / 出错」两种需要被注意的状态，完成不额外标记） */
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
          v-for="(n, i) in navs"
          :key="n.to"
          class="nav__item"
          :class="{ on: active_nav === n.to }"
          @click="go(n.to)"
        >
          <span class="nav__no mono">{{ String(i + 1).padStart(2, '0') }}</span>
          {{ n.label }}
        </button>
      </nav>

      <button v-ripple class="btn btn-primary wb-side__new" @click="ui.openNewTask()">+ 新建任务</button>
    </div>

    <div class="wb-side__section">
      <div v-if="loading" class="wb-side__hint">加载中…</div>
      <div v-else-if="!conversations.length" class="wb-side__hint">暂无任务</div>

      <!-- 进行中：置顶，带状态点 -->
      <template v-if="running_convs.length">
        <div class="wb-side__title">
          进行中<span class="wb-side__count">{{ running_convs.length }}</span>
        </div>
        <button
          v-for="c in running_convs"
          :key="c.id"
          class="conv"
          :class="{ on: c.id === active_task_id }"
          @click="emit('select', c.id)"
          @contextmenu="open_menu($event, c)"
        >
          <i class="conv__dot" :class="dot_class(c.status)" aria-hidden="true" />
          <span class="conv__t">{{ clean_title(c.title) || `任务 #${c.id}` }}</span>
          <span class="conv__time">{{ format_relative_time(c.updated_at) }}</span>
        </button>
      </template>

      <!-- 最近：已结束的任务，标题 + 相对时间 -->
      <template v-if="recent_convs.length">
        <div class="wb-side__title">最近</div>
        <button
          v-for="c in recent_convs"
          :key="c.id"
          class="conv"
          :class="{ on: c.id === active_task_id }"
          @click="emit('select', c.id)"
          @contextmenu="open_menu($event, c)"
        >
          <span v-if="c.pinned" class="conv__pin" aria-label="已置顶">
            <svg viewBox="0 0 12 12" width="10" height="10" fill="none" stroke="currentColor" stroke-width="1.4" stroke-linecap="round">
              <path d="M7.2 1.2 10.8 4.8 8.6 5.4 6.6 7.4 6 10.2 1.8 6 4.6 5.4 6.6 3.4z" />
            </svg>
          </span>
          <span class="conv__t">{{ clean_title(c.title) || `任务 #${c.id}` }}</span>
          <span class="conv__time">{{ format_relative_time(c.updated_at) }}</span>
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
 * 左栏：导航带图号，任务条目是清单的一行。
 * 与中栏的分隔靠 --surface / --bg 色差，不画 border。
 */
.wb-side {
  width: 264px;
  flex-shrink: 0;
  display: flex;
  flex-direction: column;
  background: var(--surface);
  overflow-y: auto;
}

/* 窄屏：左栏瘦身，把宽度让给中栏 */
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
  padding: var(--sp-3) var(--sp-3) var(--sp-2);
  display: flex;
  flex-direction: column;
  gap: var(--sp-2);
  border-bottom: 1px solid var(--border-strong);
}

.brand {
  display: flex;
  align-items: baseline;
  gap: var(--sp-2);
  padding: 0 var(--sp-1);
}
.brand__logo {
  width: 22px;
  height: 22px;
  flex: none;
  align-self: center;
  background-color: var(--accent);
  -webkit-mask: url('@/assets/brand/verbot-mark.png') center / contain no-repeat;
  mask: url('@/assets/brand/verbot-mark.png') center / contain no-repeat;
}
.brand__name {
  font-family: var(--font-latin);
  font-weight: var(--fw-bold);
  font-size: var(--fs-lg);
  letter-spacing: 0.01em;
}

/* 导航：竖向清单 + 图号 */
.nav {
  display: flex;
  flex-direction: column;
  gap: 0;
}
.nav__item {
  display: flex;
  align-items: baseline;
  gap: var(--sp-2);
  padding: var(--sp-1) var(--sp-2);
  border-radius: 0;
  font-size: var(--fs-sm);
  color: var(--text-2);
  border-left: 2px solid transparent;
  border-bottom: 1px solid var(--border);
  transition:
    color var(--dur-mid) var(--ease-out),
    background var(--dur-mid) var(--ease-out),
    border-color var(--dur-mid) var(--ease-out);
}
.nav__no {
  font-size: var(--fs-nano);
  color: var(--text-4);
  letter-spacing: 0.04em;
  transition: color var(--dur-mid) var(--ease-out);
}
.nav__item:hover {
  color: var(--text);
  background: var(--surface-2);
}
.nav__item:hover .nav__no {
  color: var(--text-3);
}
.nav__item.on {
  color: var(--text);
  font-weight: var(--fw-semibold);
  border-left-color: var(--accent);
  background: var(--surface-2);
}
.nav__item.on .nav__no {
  color: var(--accent);
}

.wb-side__new {
  width: 100%;
  padding: var(--sp-2) var(--sp-3);
  border-radius: var(--radius-sm);
  font-size: var(--fs-sm);
  font-weight: var(--fw-semibold);
}

.wb-side__section {
  padding: var(--sp-2) var(--sp-2) var(--sp-1);
}

.wb-side__title {
  display: flex;
  align-items: center;
  justify-content: space-between;
  font-family: var(--font-cond);
  font-size: var(--fs-xs);
  font-weight: var(--fw-semibold);
  letter-spacing: 0.16em;
  text-transform: uppercase;
  color: var(--text-3);
  padding: var(--sp-1) var(--sp-1) var(--sp-2);
}
.wb-side__count {
  font-family: var(--font-mono);
  font-size: var(--fs-micro);
  letter-spacing: 0;
  color: var(--accent);
  padding: 0 var(--sp-1);
  border: 1px solid var(--border-accent);
  border-radius: var(--radius-sm);
}

.wb-side__hint {
  padding: var(--sp-1) var(--sp-2) var(--sp-2);
  font-size: var(--fs-sm);
  color: var(--text-3);
  line-height: 1.55;
}

/* 任务条目：一行清单 */
.conv {
  position: relative;
  display: flex;
  align-items: center;
  gap: var(--sp-2);
  width: 100%;
  padding: var(--sp-1) var(--sp-2) var(--sp-1) var(--sp-1);
  border-radius: 0;
  font-size: var(--fs-sm);
  color: var(--text-2);
  text-align: left;
  border-left: 2px solid transparent;
  transition:
    background var(--dur-fast) var(--ease-out),
    color var(--dur-fast) var(--ease-out),
    border-color var(--dur-fast) var(--ease-out);
}
.conv:hover {
  background: var(--surface-2);
  color: var(--text);
}
.conv.on {
  background: var(--accent-tint);
  border-left-color: var(--accent);
  color: var(--text);
}
.conv.on .conv__t {
  font-weight: var(--fw-semibold);
}
.conv__t {
  flex: 1;
  min-width: 0;
  overflow: hidden;
  white-space: nowrap;
  text-overflow: ellipsis;
  font-size: var(--fs-sm);
}
.conv__time {
  flex: none;
  font-family: var(--font-mono);
  font-size: var(--fs-xs);
  color: var(--text-4);
}
.conv__dot {
  width: 5px;
  height: 5px;
  flex: none;
  border-radius: 0;
  background: var(--st-idle);
}
.conv__dot.s-running {
  background: var(--st-running);
}
.conv__dot.s-waiting {
  background: var(--st-waiting);
}
.conv__dot.s-error {
  background: var(--st-error);
}
.conv__dot.s-done {
  background: var(--st-done);
}
.conv__pin {
  flex: none;
  color: var(--accent);
  display: inline-flex;
  align-items: center;
}

/* 右键菜单 */
.ctx {
  position: fixed;
  z-index: 200;
  min-width: 172px;
  padding: var(--sp-1);
  background: var(--surface-elevated);
  border: 1px solid var(--border-strong);
  border-radius: var(--radius-md);
  box-shadow: var(--shadow-lg);
}
.ctx__item {
  display: flex;
  align-items: center;
  gap: var(--sp-2);
  width: 100%;
  padding: var(--sp-2) var(--sp-2);
  border-radius: var(--radius-sm);
  font-size: var(--fs-sm);
  color: var(--text-2);
  text-align: left;
  transition: background var(--dur-fast) var(--ease-out), color var(--dur-fast) var(--ease-out);
}
.ctx__item:hover {
  background: var(--surface-2);
  color: var(--text);
}
.ctx__item svg {
  flex: none;
  opacity: 0.7;
}
.ctx__item.is-danger {
  color: var(--st-error);
}
.ctx__item.is-danger svg {
  opacity: 0.9;
}
.ctx__sep {
  height: 1px;
  margin: var(--sp-1) 0;
  background: var(--border);
}

/* 后台任务：进度用剖面线填充 */
.bt {
  padding: var(--sp-1) var(--sp-1) var(--sp-2);
}
.bt__row {
  display: flex;
  align-items: center;
  gap: var(--sp-1);
  font-size: var(--fs-xs);
  color: var(--text-2);
}
.bt__dot {
  width: 5px;
  height: 5px;
  flex: none;
  background: var(--st-idle);
}
.bt__dot.s-running {
  background: var(--st-running);
}
.bt__dot.s-waiting {
  background: var(--st-waiting);
}
.bt__dot.s-error {
  background: var(--st-error);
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
  font-size: var(--fs-xs);
  color: var(--text-3);
}
.bt__bar {
  margin-top: var(--sp-1);
  height: 4px;
  background: var(--surface-3);
  position: relative;
  overflow: hidden;
}
.bt__bar i {
  display: block;
  height: 100%;
  background: var(--st-running);
  background-image: repeating-linear-gradient(
    45deg,
    rgba(255, 255, 255, 0.28) 0 1px,
    transparent 1px 4px
  );
  transition: width var(--dur-slow) var(--ease-out);
}

/* 底部账户行 */
.wb-side__foot {
  margin-top: auto;
  display: flex;
  align-items: center;
  gap: var(--sp-2);
  padding: var(--sp-2) var(--sp-3);
  border-top: 1px solid var(--border);
  font-size: var(--fs-xs);
  color: var(--text-2);
  transition: background var(--dur-fast) var(--ease-out);
}
.wb-side__foot:hover {
  background: var(--surface-2);
}
.wb-side__avatar {
  width: 21px;
  height: 21px;
  flex: none;
  display: grid;
  place-items: center;
  border-radius: var(--radius-sm);
  background: var(--accent);
  color: var(--accent-contrast);
  font-family: var(--font-latin);
  font-size: var(--fs-xs);
  font-weight: var(--fw-semibold);
}
.wb-side__user {
  flex: 1;
  min-width: 0;
  overflow: hidden;
  white-space: nowrap;
  text-overflow: ellipsis;
  text-align: left;
  font-size: var(--fs-xs);
  color: var(--text-2);
}
.wb-side__rt {
  display: inline-flex;
  align-items: center;
  gap: var(--sp-1);
  flex: none;
  font-size: var(--fs-xs);
  letter-spacing: 0.06em;
  color: var(--text-4);
}
.rt__dot {
  width: 5px;
  height: 5px;
  border-radius: 0;
  background: var(--st-idle);
}
.wb-side__rt.on {
  color: var(--st-running);
}
.wb-side__rt.on .rt__dot {
  background: var(--st-running);
  animation: pulse 1.4s ease-in-out infinite;
}
</style>
