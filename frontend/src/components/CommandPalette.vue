<script setup lang="ts">
/**
 * 本文件用途：全局命令面板（Ctrl/⌘ + K）—— 一处搜索并跳转到任意任务 / 智能体 / 产出 / 页面。
 * 依据契约：
 *   - contracts/openapi/java-api.yaml（GET /search、GET /tasks、GET /agents）
 * 主要责任：
 *   1. 全局快捷键唤起，Esc 关闭，↑↓ 选择，Enter 执行；
 *   2. 结果分组：动作 / 页面 / 任务 / 智能体 / 产出 / 技能 / 对话；
 *   3. 本地实体（任务、智能体）即时过滤，远端内容（产出、技能、对话）走 /search 防抖查询；
 *   4. 记录最近访问（localStorage），空输入时优先展示。
 * 真实性约束：全部结果来自真实接口或真实路由表，不构造假条目；查不到就显示空态。
 */
import { computed, nextTick, onMounted, onUnmounted, ref, watch } from 'vue'
import { useRouter } from 'vue-router'
import { useUiStore } from '@/stores/ui'
import { useImeEnter } from '@/composables/useImeEnter'
import { useAgentStore } from '@/stores/agent'
import { useTaskStore } from '@/stores/task'
import {
  searchGlobal,
  type SearchConversationItem,
  type SearchOutputItem,
  type SearchSkillItem
} from '@/api/resource'

interface Row {
  key: string
  group: string
  label: string
  meta?: string
  /** 左侧角标（等宽小字） */
  badge: string
  run: () => void
}

const router = useRouter()
const ui = useUiStore()
/** 中文选字安全：面板里打中文时 Enter/↑↓ 都归输入法 */
const ime = useImeEnter()
const agent_store = useAgentStore()
const task_store = useTaskStore()

/* ------------------------------ 基础状态 ------------------------------ */
const keyword = ref('')
const cursor = ref(0)
const input_ref = ref<HTMLInputElement | null>(null)
const list_ref = ref<HTMLElement | null>(null)

/** 远端搜索结果（产出 / 技能 / 对话）—— 直接用契约类型，避免二次定义漂移 */
const remote = ref<{
  outputs: SearchOutputItem[]
  skills: SearchSkillItem[]
  conversations: SearchConversationItem[]
}>({ outputs: [], skills: [], conversations: [] })

const searching = ref(false)
let search_timer: ReturnType<typeof setTimeout> | null = null

/* ------------------------------ 静态条目 ------------------------------ */
/** 页面跳转：与 router 保持一致，改路由时同步改这里 */
const PAGES: { label: string; to: string; keys: string }[] = [
  { label: '任务栏', to: '/dashboard', keys: 'renwulan gongzuotai workbench home dashboard' },
  { label: '智能体', to: '/agents', keys: 'zhinengti agent' },
  { label: '任务', to: '/tasks', keys: 'renwu task' },
  { label: '消息', to: '/messages', keys: 'xiaoxi message inbox' },
  { label: '产出', to: '/outputs', keys: 'chanchu output file' },
  { label: '技能', to: '/skills', keys: 'jineng skill' },
  { label: '记忆', to: '/memory', keys: 'jiyi memory' },
  { label: '搜索', to: '/search', keys: 'sousuo search' },
  { label: '个人中心', to: '/profile', keys: 'geren profile account' },
  { label: '帮助', to: '/help', keys: 'bangzhu help shortcut' }
]

/** 快捷动作 */
const ACTIONS: { label: string; hint: string; run: () => void }[] = [
  { label: '新建任务', hint: '打开新建任务弹窗', run: () => ui.openNewTask() },
  {
    label: '切换主题',
    hint: '科技黑 / 高级白',
    run: () => ui.toggleTheme()
  },
  { label: '刷新任务列表', hint: '重新拉取任务', run: () => void task_store.fetchTasks() }
]

/* ------------------------------ 最近访问 ------------------------------ */
const RECENT_KEY = 'verbot.palette.recent'
interface RecentItem {
  label: string
  meta: string
  to: string
  badge: string
}

function read_recent(): RecentItem[] {
  try {
    const raw = localStorage.getItem(RECENT_KEY)
    return raw ? (JSON.parse(raw) as RecentItem[]) : []
  } catch {
    return []
  }
}

const recent = ref<RecentItem[]>(read_recent())

function push_recent(item: RecentItem): void {
  const next = [item, ...recent.value.filter((r) => r.to !== item.to)].slice(0, 5)
  recent.value = next
  try {
    localStorage.setItem(RECENT_KEY, JSON.stringify(next))
  } catch {
    /* 隐私模式下写入失败不影响主流程 */
  }
}

/* ------------------------------ 过滤与分组 ------------------------------ */
const kw = computed(() => keyword.value.trim().toLowerCase())

function hit(text: string, extra = ''): boolean {
  if (!kw.value) return false
  return `${text} ${extra}`.toLowerCase().includes(kw.value)
}

/** 组装分组后的结果；空关键词时只给动作 / 页面 / 最近 */
const groups = computed<{ name: string; rows: Row[] }[]>(() => {
  const out: { name: string; rows: Row[] }[] = []
  const q = kw.value

  /* ---- 动作 ---- */
  const action_rows: Row[] = ACTIONS.filter((a) => !q || hit(a.label, a.hint)).map((a, i) => ({
    key: `act-${i}`,
    group: '动作',
    label: a.label,
    meta: a.hint,
    badge: 'ACT',
    run: () => {
      close()
      a.run()
    }
  }))
  if (action_rows.length) out.push({ name: '动作', rows: action_rows })

  /* ---- 页面 ---- */
  const page_rows: Row[] = PAGES.filter((p) => !q || hit(p.label, p.keys)).map((p) => ({
    key: `page-${p.to}`,
    group: '页面',
    label: p.label,
    meta: p.to,
    badge: 'GO',
    run: () => {
      push_recent({ label: p.label, meta: p.to, to: p.to, badge: 'GO' })
      close()
      void router.push(p.to)
    }
  }))
  if (page_rows.length) out.push({ name: '页面', rows: page_rows })

  /* ---- 最近（仅空关键词时） ---- */
  if (!q && recent.value.length) {
    out.push({
      name: '最近访问',
      rows: recent.value.map((r) => ({
        key: `recent-${r.to}`,
        group: '最近访问',
        label: r.label,
        meta: r.meta,
        badge: r.badge,
        run: () => {
          close()
          void router.push(r.to)
        }
      }))
    })
  }

  /* ---- 任务（本地） ---- */
  const task_rows: Row[] = task_store.tasks
    .filter((t) => hit(t.title || `任务 #${t.id}`, `#${t.id}`))
    .slice(0, 8)
    .map((t) => ({
      key: `task-${t.id}`,
      group: '任务',
      label: t.title || `任务 #${t.id}`,
      meta: `№ ${t.id} · ${t.status}`,
      badge: 'T',
      run: () => {
        push_recent({ label: t.title || `任务 #${t.id}`, meta: `№ ${t.id}`, to: `/tasks/${t.id}`, badge: 'T' })
        close()
        void router.push(`/tasks/${t.id}`)
      }
    }))
  if (task_rows.length) out.push({ name: '任务', rows: task_rows })

  /* ---- 智能体（本地） ---- */
  const agent_rows: Row[] = agent_store.agents
    .filter((a) => hit(a.name, a.role_description || ''))
    .slice(0, 6)
    .map((a) => ({
      key: `agent-${a.id}`,
      group: '智能体',
      label: a.name,
      meta: a.role_description || '—',
      badge: 'A',
      run: () => {
        push_recent({ label: a.name, meta: a.role_description || '—', to: `/agents/${a.id}`, badge: 'A' })
        close()
        void router.push(`/agents/${a.id}`)
      }
    }))
  if (agent_rows.length) out.push({ name: '智能体', rows: agent_rows })

  /* ---- 产出 / 技能 / 对话（远端） ---- */
  if (q) {
    if (remote.value.outputs.length) {
      out.push({
        name: '产出',
        rows: remote.value.outputs.slice(0, 6).map((o) => ({
          key: `out-${o.id}`,
          group: '产出',
          label: o.file_name,
          meta: `№ ${o.id} · ${o.file_type || 'FILE'}`,
          badge: 'O',
          run: () => {
            push_recent({ label: o.file_name, meta: `№ ${o.id}`, to: '/outputs', badge: 'O' })
            close()
            void router.push('/outputs')
          }
        }))
      })
    }
    if (remote.value.skills.length) {
      out.push({
        name: '技能',
        rows: remote.value.skills.slice(0, 6).map((s) => ({
          key: `skill-${s.id}`,
          group: '技能',
          label: s.name,
          meta: s.skill_code,
          badge: 'S',
          run: () => {
            push_recent({ label: s.name, meta: s.skill_code, to: '/skills', badge: 'S' })
            close()
            void router.push('/skills')
          }
        }))
      })
    }
    if (remote.value.conversations.length) {
      out.push({
        name: '对话',
        rows: remote.value.conversations.slice(0, 6).map((c) => {
          const label = c.content.replace(/\s+/g, ' ').trim().slice(0, 60) || `消息 #${c.id}`
          return {
            key: `conv-${c.id}`,
            group: '对话',
            label,
            meta: c.role,
            badge: 'C',
            run: () => {
              push_recent({ label, meta: c.role, to: '/messages', badge: 'C' })
              close()
              void router.push('/messages')
            }
          }
        })
      })
    }
  }

  return out
})

/** 扁平列表：键盘导航用 */
const flat = computed<Row[]>(() => groups.value.flatMap((g) => g.rows))

/** 当前光标所在行的分组，用于分组标题高亮 */
const active_row = computed<Row | null>(() => flat.value[cursor.value] ?? null)

/* ------------------------------ 远端搜索 ------------------------------ */
watch(kw, (q) => {
  if (search_timer) clearTimeout(search_timer)
  if (q.length < 1) {
    remote.value = { outputs: [], skills: [], conversations: [] }
    searching.value = false
    return
  }
  searching.value = true
  search_timer = setTimeout(async () => {
    try {
      const data = await searchGlobal({ q, page: 1, size: 6 })
      remote.value = {
        outputs: data.outputs ?? [],
        skills: data.skills ?? [],
        conversations: data.conversations ?? []
      }
    } catch {
      // 搜索失败不阻塞面板，本地结果仍然可用
      remote.value = { outputs: [], skills: [], conversations: [] }
    } finally {
      searching.value = false
    }
  }, 220)
})

/* 结果集变化时把光标收回到第一行，避免指向已消失的条目 */
watch(groups, () => {
  cursor.value = 0
})

/* ------------------------------ 交互 ------------------------------ */
function close(): void {
  ui.closePalette()
}

function move(delta: number): void {
  const n = flat.value.length
  if (!n) return
  cursor.value = (cursor.value + delta + n) % n
  void nextTick(() => {
    const el = list_ref.value?.querySelector<HTMLElement>('.cp-row.is-active')
    el?.scrollIntoView({ block: 'nearest' })
  })
}

function run_active(): void {
  active_row.value?.run()
}

function on_keydown(e: KeyboardEvent): void {
  // 选字期间：Enter 是「确认候选词」，↑↓ 是翻候选 —— 一个都不能抢
  if (e.key !== 'Escape' && ime.is_ime_busy(e)) return
  if (e.key === 'ArrowDown') {
    e.preventDefault()
    move(1)
    return
  }
  if (e.key === 'ArrowUp') {
    e.preventDefault()
    move(-1)
    return
  }
  if (e.key === 'Enter') {
    e.preventDefault()
    run_active()
    return
  }
  if (e.key === 'Escape') {
    e.preventDefault()
    close()
  }
}

/** 全局快捷键：Ctrl/⌘ + K 开关；Esc 关闭（面板未聚焦时也生效） */
function on_global_key(e: KeyboardEvent): void {
  const meta = e.ctrlKey || e.metaKey
  if (meta && !e.altKey && e.key.toLowerCase() === 'k') {
    // 浏览器级组合键先吃掉；长按重复与输入法组合期间不反复开关
    e.preventDefault()
    if (e.repeat || e.isComposing) return
    ui.togglePalette()
    return
  }
  if (e.key === 'Escape' && ui.palette_open) close()
}

onMounted(() => {
  window.addEventListener('keydown', on_global_key)
})

onUnmounted(() => {
  window.removeEventListener('keydown', on_global_key)
  if (search_timer) clearTimeout(search_timer)
})

/* 打开时：重置输入、聚焦、按需补数据 */
watch(
  () => ui.palette_open,
  async (open) => {
    if (!open) return
    keyword.value = ''
    cursor.value = 0
    await nextTick()
    input_ref.value?.focus()
    // 面板要能搜到任务与智能体，先确保这两份列表在内存里
    if (!task_store.tasks.length) void task_store.fetchTasks().catch(() => undefined)
    if (!agent_store.agents.length) void agent_store.fetchAgents().catch(() => undefined)
  }
)
</script>

<template>
  <Teleport to="body">
    <Transition name="fade">
      <div v-if="ui.palette_open" class="cp-overlay" @click.self="close">
        <div class="cp" role="dialog" aria-modal="true" aria-label="命令面板" @click.stop>
          <div class="cp__input">
            <span class="cp__glyph mono" aria-hidden="true">⌕</span>
            <input
              ref="input_ref"
              v-model="keyword"
              class="cp__field"
              type="text"
              placeholder="搜索任务 / 智能体 / 产出 / 页面，或输入动作…"
              aria-label="搜索或输入命令"
              @keydown="on_keydown"
              @compositionend="ime.on_composition_end"
            />
            <span class="cp__esc mono">ESC</span>
          </div>

          <div ref="list_ref" class="cp__list">
            <div v-if="!flat.length" class="cp__empty">
              <span class="cp__empty-mark" aria-hidden="true">◇</span>
              <p>没有匹配结果</p>
              <span class="cp__empty-hint mono">试试「任务」「产出」或直接输入文件名</span>
            </div>

            <div v-for="g in groups" :key="g.name" class="cp__group">
              <div class="cp__group-head">
                <span>{{ g.name }}</span>
                <span class="mono">{{ g.rows.length }}</span>
              </div>
              <button
                v-for="row in g.rows"
                :key="row.key"
                type="button"
                class="cp-row"
                :class="{ 'is-active': active_row?.key === row.key }"
                @mouseenter="cursor = flat.findIndex((f) => f.key === row.key)"
                @click="row.run()"
              >
                <span class="cp-row__badge mono">{{ row.badge }}</span>
                <span class="cp-row__label">{{ row.label }}</span>
                <span v-if="row.meta" class="cp-row__meta mono">{{ row.meta }}</span>
              </button>
            </div>
          </div>

          <div class="cp__foot mono">
            <span><b>↑↓</b> 选择</span>
            <span><b>↵</b> 打开</span>
            <span><b>ESC</b> 关闭</span>
            <span class="cp__foot-right">
              {{ searching ? '搜索中…' : `${flat.length} 条结果` }}
            </span>
          </div>
        </div>
      </div>
    </Transition>
  </Teleport>
</template>

<style scoped>
/* 遮罩：压暗 + 轻度模糊（弹窗层允许玻璃，规范 §13.2） */
.cp-overlay {
  position: fixed;
  inset: 0;
  z-index: 900;
  display: flex;
  justify-content: center;
  align-items: flex-start;
  padding: 10vh var(--sp-6) var(--sp-6);
  background: rgba(2, 6, 10, 0.5);
  backdrop-filter: blur(6px);
  -webkit-backdrop-filter: blur(6px);
}
:global([data-theme='light']) .cp-overlay {
  background: rgba(16, 20, 26, 0.22);
}

.cp {
  width: min(680px, 100%);
  display: flex;
  flex-direction: column;
  max-height: 70vh;
  background: var(--glass-bg);
  backdrop-filter: blur(var(--glass-blur)) saturate(180%);
  -webkit-backdrop-filter: blur(var(--glass-blur)) saturate(180%);
  border: 1px solid var(--glass-border);
  border-radius: var(--radius-xl);
  box-shadow: var(--glass-shadow), var(--shadow-lg);
  overflow: hidden;
}

/* 输入行 */
.cp__input {
  display: flex;
  align-items: center;
  gap: var(--sp-2);
  padding: 0 var(--sp-3);
  height: 52px;
  border-bottom: 1px solid var(--border);
  flex: none;
}
.cp__glyph {
  font-size: var(--fs-md);
  color: var(--text-3);
}
.cp__field {
  flex: 1;
  min-width: 0;
  border: 0;
  background: transparent;
  padding: 0;
  font-size: var(--fs-md);
  color: var(--text);
}
.cp__field:focus {
  box-shadow: none;
  background: transparent;
}
.cp__esc {
  flex: none;
  padding: 1px var(--sp-1);
  border: 1px solid var(--border-strong);
  border-radius: var(--radius-sm);
  font-size: var(--fs-nano);
  letter-spacing: 0.1em;
  color: var(--text-3);
}

/* 结果列表 */
.cp__list {
  flex: 1;
  min-height: 0;
  overflow-y: auto;
  padding: var(--sp-1) 0 var(--sp-1);
}

.cp__group-head {
  display: flex;
  align-items: center;
  justify-content: space-between;
  padding: var(--sp-2) var(--sp-3) var(--sp-1);
  font-family: var(--font-cond);
  /* 分组名是中文（动作 / 页面 / 最近访问），最小 12px；字距随之收到 0.08em */
  font-size: var(--fs-xs);
  font-weight: var(--fw-semibold);
  letter-spacing: 0.08em;
  text-transform: uppercase;
  color: var(--text-3);
}
.cp__group-head span:last-child {
  font-family: var(--font-mono);
  letter-spacing: 0;
  color: var(--text-4);
}

/* 一行结果：角标 + 标签 + 右侧元信息 */
.cp-row {
  position: relative;
  display: grid;
  grid-template-columns: 24px minmax(0, 1fr) auto;
  align-items: center;
  gap: var(--sp-2);
  width: 100%;
  padding: var(--sp-2) var(--sp-3);
  text-align: left;
  border-left: 2px solid transparent;
  transition: background var(--dur-fast) var(--ease-out);
}
.cp-row:hover {
  background: var(--surface-2);
}
.cp-row.is-active {
  background: var(--accent-tint);
  border-left-color: var(--accent);
}
.cp-row__badge {
  display: inline-flex;
  align-items: center;
  justify-content: center;
  width: 22px;
  height: 20px;
  border: 1px solid var(--border-strong);
  border-radius: var(--radius-sm);
  font-size: var(--fs-nano);
  letter-spacing: 0.04em;
  color: var(--text-3);
}
.cp-row.is-active .cp-row__badge {
  border-color: var(--border-accent);
  color: var(--accent);
}
/* 触屏：结果行至少 44px 高，避免误触相邻条目 */
@media (max-width: 767px), (pointer: coarse) {
  .cp-row {
    min-height: 44px;
  }
}
.cp-row__label {
  font-size: var(--fs-sm);
  color: var(--text);
  overflow: hidden;
  white-space: nowrap;
  text-overflow: ellipsis;
}
.cp-row__meta {
  font-size: var(--fs-xs);
  letter-spacing: 0.02em;
  color: var(--text-4);
  max-width: 220px;
  overflow: hidden;
  white-space: nowrap;
  text-overflow: ellipsis;
}

/* 空态 */
.cp__empty {
  display: flex;
  flex-direction: column;
  align-items: center;
  gap: var(--sp-1);
  padding: var(--sp-10) var(--sp-4);
}
.cp__empty-mark {
  font-size: var(--fs-xl);
  color: var(--text-4);
}
.cp__empty p {
  margin: 0;
  font-size: var(--fs-sm);
  color: var(--text-2);
}
.cp__empty-hint {
  font-size: var(--fs-xs);
  color: var(--text-3);
}

/* 底栏 */
.cp__foot {
  display: flex;
  align-items: center;
  gap: var(--sp-3);
  padding: var(--sp-2) var(--sp-3);
  border-top: 1px solid var(--border);
  background: var(--surface-2);
  font-size: var(--fs-xs);
  letter-spacing: 0.06em;
  color: var(--text-3);
  flex: none;
}
.cp__foot b {
  font-weight: var(--fw-semibold);
  color: var(--text-2);
}
.cp__foot-right {
  margin-left: auto;
  color: var(--text-4);
}

/* 降低动效：系统开启「减少动态效果」时一律立即到位 */
@media (prefers-reduced-motion: reduce) {
  *,
  *::before,
  *::after {
    animation-duration: 0.001ms !important;
    animation-iteration-count: 1 !important;
    transition-duration: 0.001ms !important;
  }
}
</style>
