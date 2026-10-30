<script setup lang="ts">
/**
 * 全局搜索（沉浸型：无标题区，大搜索框 48px + 分组结果）。
 * 依据契约：scaffold_spec.md 第 9 节 Search + contracts/openapi/java-api.yaml 第十四节 search
 *
 * 真实性约束：结果全部来自 /search（任务 / 产出 / 对话 / 技能四类，接口就这四类）；
 * 查不到就显示空态，不做模糊兜底，也不伪造「记忆」分组 —— 该接口没有返回记忆。
 */
import { computed, onMounted, ref } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import { searchGlobal, type SearchData, type SearchScope } from '@/api/resource'
import { format_relative_time } from '@/utils/format'
import { useImeEnter } from '@/composables/useImeEnter'
import EmptyState from '@/components/EmptyState.vue'
import Skeleton from '@/components/Skeleton.vue'

const route = useRoute()
const router = useRouter()

const keyword = ref('')
/** 中文选字安全：选字期间的回车不搜索 */
const ime = useImeEnter()
const scope = ref<SearchScope>('all')
const loading = ref(false)
const result = ref<SearchData | null>(null)
const searched = ref(false)
const input_ref = ref<HTMLInputElement | null>(null)

const SCOPES: { label: string; value: SearchScope }[] = [
  { label: '全部', value: 'all' },
  { label: '产出', value: 'outputs' },
  { label: '任务', value: 'tasks' },
  { label: '对话', value: 'conversations' },
  { label: '技能', value: 'skills' }
]

const kw = computed(() => keyword.value.trim())

/* ------------------------------ 最近搜索 ------------------------------ */
const RECENT_KEY = 'verbot.search.recent'

function read_recent(): string[] {
  try {
    return JSON.parse(localStorage.getItem(RECENT_KEY) ?? '[]') as string[]
  } catch {
    return []
  }
}
const recent = ref<string[]>(read_recent())

function push_recent(q: string): void {
  if (!q) return
  recent.value = [q, ...recent.value.filter((r) => r !== q)].slice(0, 6)
  try {
    localStorage.setItem(RECENT_KEY, JSON.stringify(recent.value))
  } catch {
    /* 隐私模式写入失败不影响搜索 */
  }
}

/* ------------------------------ 结果分组 ------------------------------ */
interface Row {
  key: string
  label: string
  meta: string
  go: () => void
}

/** 每组最多展示条数；超出时给「查看全部」（切换 scope 后不再截断） */
const PREVIEW = 5

function rows_of(kind: SearchScope): Row[] {
  const data = result.value
  if (!data) return []
  if (kind === 'outputs') {
    return (data.outputs ?? []).map((o) => ({
      key: `o-${o.id}`,
      label: o.file_name,
      meta: `№ ${o.id} · ${o.file_type} · ${format_relative_time(o.created_at)}`,
      go: () => void router.push('/outputs')
    }))
  }
  if (kind === 'tasks') {
    return (data.tasks ?? []).map((t) => ({
      key: `t-${t.id}`,
      label: t.title || `任务 #${t.id}`,
      meta: `№ ${t.id} · ${t.status} · ${format_relative_time(t.created_at)}`,
      go: () => void router.push(`/tasks/${t.id}`)
    }))
  }
  if (kind === 'conversations') {
    return (data.conversations ?? []).map((c) => ({
      key: `c-${c.id}`,
      label: c.content.replace(/\s+/g, ' ').trim().slice(0, 90) || `消息 #${c.id}`,
      meta: `${c.role} · ${format_relative_time(c.created_at)}`,
      go: () => void router.push('/messages')
    }))
  }
  return (data.skills ?? []).map((s) => ({
    key: `s-${s.id}`,
    label: s.name,
    meta: `${s.skill_code} · ${s.description || '—'}`,
    go: () => void router.push('/skills')
  }))
}

const groups = computed(() => {
  if (!result.value) return []
  const kinds: SearchScope[] = ['tasks', 'outputs', 'conversations', 'skills']
  return kinds
    .filter((k) => scope.value === 'all' || scope.value === k)
    .map((k) => {
      const all = rows_of(k)
      return {
        kind: k,
        name: SCOPES.find((s) => s.value === k)?.label ?? k,
        total: all.length,
        rows: all.slice(0, PREVIEW),
        truncated: all.length > PREVIEW
      }
    })
    .filter((g) => g.total > 0)
})

const total = computed(() => groups.value.reduce((sum, g) => sum + g.total, 0))

/** 每个范围的结果数（chips 上显示） */
const scope_counts = computed<Record<string, number>>(() => ({
  all: total.value,
  outputs: result.value?.outputs?.length ?? 0,
  tasks: result.value?.tasks?.length ?? 0,
  conversations: result.value?.conversations?.length ?? 0,
  skills: result.value?.skills?.length ?? 0
}))

/* ------------------------------ 高亮 ------------------------------ */
/** 把文本按关键词切成「命中 / 未命中」片段，避免用 v-html 拼接用户内容 */
function segments(text: string): { t: string; hit: boolean }[] {
  const q = kw.value
  if (!q) return [{ t: text, hit: false }]
  const lower = text.toLowerCase()
  const ql = q.toLowerCase()
  const out: { t: string; hit: boolean }[] = []
  let i = 0
  while (i < text.length) {
    const idx = lower.indexOf(ql, i)
    if (idx < 0) {
      out.push({ t: text.slice(i), hit: false })
      break
    }
    if (idx > i) out.push({ t: text.slice(i, idx), hit: false })
    out.push({ t: text.slice(idx, idx + q.length), hit: true })
    i = idx + q.length
  }
  return out
}

/* ------------------------------ 搜索 ------------------------------ */
/** 中文选字安全：选字中/刚选完字的 Enter 不算搜索 */
function on_search_keydown(event: KeyboardEvent): void {
  if (event.key !== 'Enter' || ime.is_ime_busy(event)) return
  void handle_search()
}

async function handle_search(): Promise<void> {
  const q = kw.value
  if (!q) return
  loading.value = true
  searched.value = true
  push_recent(q)
  try {
    result.value = await searchGlobal({ q, type: scope.value, page: 1, size: 50 })
  } catch {
    result.value = null
  } finally {
    loading.value = false
  }
}

function search_for(q: string): void {
  keyword.value = q
  void handle_search()
}

function switch_scope(next: SearchScope): void {
  scope.value = next
  if (searched.value && kw.value) void handle_search()
}

onMounted(() => {
  const q = typeof route.query.q === 'string' ? route.query.q : ''
  if (q) {
    keyword.value = q
    void handle_search()
  }
  input_ref.value?.focus()
})
</script>

<template>
  <div class="verbot-page sr">
    <div class="sr__inner">
      <!-- 大搜索框：48px / --radius-lg / 自动聚焦 -->
      <div class="sr-box">
        <span class="sr-box__glyph" aria-hidden="true">⌕</span>
        <input
          ref="input_ref"
          v-model="keyword"
          class="sr-box__input"
          type="search"
          placeholder="搜索任务、产出、对话、技能…"
          aria-label="全局搜索"
          @keydown="on_search_keydown"
          @compositionend="ime.on_composition_end"
        />
        <button
          v-if="keyword"
          type="button"
          class="sr-box__clear"
          aria-label="清空关键词"
          @click="keyword = ''"
        >
          ×
        </button>
        <button v-ripple type="button" class="sr-box__go" @click="handle_search">搜索</button>
      </div>

      <p class="sr-hint">回车搜索 · 选字时的回车不会触发 · 也可以按 Ctrl/⌘ + K 用命令面板</p>

      <!-- 范围 chips -->
      <div class="sr-scopes">
        <button
          v-for="s in SCOPES"
          :key="s.value"
          type="button"
          class="sr-scope"
          :class="{ 'is-on': scope === s.value }"
          @click="switch_scope(s.value)"
        >
          {{ s.label }}
          <span v-if="searched" class="sr-scope__count">{{ scope_counts[s.value] ?? 0 }}</span>
        </button>
      </div>

      <!-- 结果 -->
      <div class="sr-results">
        <Skeleton v-if="loading" type="list" :rows="5" />

        <!-- 未搜索：最近 + 快捷入口 -->
        <div v-else-if="!searched" class="sr-idle">
          <div v-if="recent.length" class="sr-idle__block">
            <div class="sr-idle__head">最近搜索</div>
            <div class="sr-idle__chips">
              <button
                v-for="r in recent"
                :key="r"
                type="button"
                class="sr-chip"
                @click="search_for(r)"
              >
                {{ r }}
              </button>
            </div>
          </div>
          <div class="sr-idle__block">
            <div class="sr-idle__head">试试这些</div>
            <div class="sr-idle__chips">
              <button type="button" class="sr-chip" @click="search_for('txt')">txt</button>
              <button type="button" class="sr-chip" @click="search_for('readme')">readme</button>
              <button type="button" class="sr-chip" @click="search_for('file')">file</button>
            </div>
          </div>
        </div>

        <!-- 已搜索但无结果：复用 01 的 EmptyState -->
        <EmptyState
          v-else-if="!total"
          mark="◇"
          title="没有匹配的结果"
          :desc="`换个关键词，或把范围切回「全部」——当前关键词「${kw}」`"
        />

        <!-- 分组结果 -->
        <div v-else class="sr-groups">
          <section v-for="g in groups" :key="g.kind" class="sr-group">
            <header class="sr-group__head">
              <span class="sr-group__name">{{ g.name }}</span>
              <span class="sr-group__count">{{ g.total }}</span>
              <button
                v-if="g.truncated"
                type="button"
                class="sr-group__more"
                @click="switch_scope(g.kind)"
              >
                查看全部 →
              </button>
            </header>
            <button
              v-for="row in g.rows"
              :key="row.key"
              type="button"
              class="sr-hit"
              @click="row.go()"
            >
              <span class="sr-hit__label">
                <template v-for="(seg, i) in segments(row.label)" :key="i">
                  <mark v-if="seg.hit" class="sr-hit__mark">{{ seg.t }}</mark>
                  <template v-else>{{ seg.t }}</template>
                </template>
              </span>
              <span class="sr-hit__meta">{{ row.meta }}</span>
            </button>
          </section>
        </div>
      </div>
    </div>
  </div>
</template>

<style scoped>
.verbot-page.sr {
  padding: 40px var(--sp-6, 24px) 64px;
  gap: 0;
}
.sr__inner {
  width: 100%;
  max-width: 880px;
  margin: 0 auto;
  display: flex;
  flex-direction: column;
  gap: 12px;
}

/* ============ 大搜索框 48px ============ */
.sr-box {
  display: flex;
  align-items: center;
  gap: 8px;
  height: 48px;
  padding: 0 8px 0 14px;
  border: 1px solid var(--border-strong, rgba(255, 255, 255, 0.18));
  border-radius: var(--radius-lg, 12px);
  background: var(--surface, #262626);
  transition: border-color var(--dur-fast, 110ms) var(--ease-out, ease);
}
.sr-box:focus-within {
  border-color: var(--accent, #ececec);
}
.sr-box__glyph {
  flex: none;
  font-size: 18px;
  line-height: 1;
  color: var(--text-3, #9b9b9b);
}
.sr-box__input {
  flex: 1;
  min-width: 0;
  height: 100%;
  padding: 0;
  border: 0;
  background: transparent;
  font-size: 16px;
  color: var(--text, #ececec);
}
.sr-box__input:focus {
  outline: none;
  box-shadow: none;
  background: transparent;
}
.sr-box__input::placeholder {
  color: var(--text-3, #9b9b9b);
}
.sr-box__clear {
  flex: none;
  width: 24px;
  height: 24px;
  display: grid;
  place-items: center;
  border: none;
  border-radius: var(--radius-sm, 6px);
  background: transparent;
  font-size: 16px;
  line-height: 1;
  color: var(--text-3, #9b9b9b);
}
.sr-box__clear:hover {
  background: var(--surface-hover, #2f2f2f);
  color: var(--text, #ececec);
}
.sr-box__go {
  flex: none;
  height: 36px;
  padding: 0 18px;
  border: none;
  border-radius: var(--radius-md, 8px);
  background: var(--accent, #ececec);
  font-size: 13px;
  font-weight: 600;
  color: var(--accent-contrast, #0d0d0d);
  transition: opacity var(--dur-fast, 110ms) var(--ease-out, ease);
}
.sr-box__go:hover {
  opacity: 0.86;
}

.sr-hint {
  margin: 0;
  padding-left: 2px;
  font-size: 12px;
  color: var(--text-3, #9b9b9b);
}

/* ============ 范围 chips ============ */
.sr-scopes {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: 6px;
  margin-top: 4px;
}
.sr-scope {
  display: inline-flex;
  align-items: center;
  gap: 6px;
  height: 32px;
  padding: 0 12px;
  border: 1px solid var(--border, rgba(255, 255, 255, 0.1));
  border-radius: var(--radius-pill, 999px);
  background: transparent;
  font-size: 13px;
  color: var(--text-3, #9b9b9b);
  transition:
    border-color var(--dur-fast, 110ms) var(--ease-out, ease),
    color var(--dur-fast, 110ms) var(--ease-out, ease),
    background var(--dur-fast, 110ms) var(--ease-out, ease);
}
.sr-scope:hover {
  border-color: var(--border-strong, rgba(255, 255, 255, 0.18));
  color: var(--text, #ececec);
}
.sr-scope.is-on {
  border-color: var(--accent, #ececec);
  background: var(--accent-tint, rgba(255, 255, 255, 0.1));
  color: var(--text, #ececec);
}
.sr-scope__count {
  font-family: var(--font-mono, ui-monospace, monospace);
  font-size: 12px;
  color: var(--text-3, #9b9b9b);
  font-variant-numeric: tabular-nums;
}
.sr-scope.is-on .sr-scope__count {
  color: var(--text, #ececec);
}

/* ============ 结果区 ============ */
.sr-results {
  margin-top: 12px;
  min-height: 200px;
}

.sr-groups {
  display: flex;
  flex-direction: column;
  gap: 28px;
}

.sr-group__head {
  display: flex;
  align-items: baseline;
  gap: 8px;
  padding-bottom: 8px;
  border-bottom: 1px solid var(--border, rgba(255, 255, 255, 0.1));
}
.sr-group__name {
  font-size: 13px;
  font-weight: 600;
  color: var(--text-3, #9b9b9b);
}
.sr-group__count {
  font-family: var(--font-mono, ui-monospace, monospace);
  font-size: 12px;
  color: var(--text-3, #9b9b9b);
  font-variant-numeric: tabular-nums;
}
.sr-group__more {
  margin-left: auto;
  padding: 0;
  border: none;
  background: transparent;
  font-size: 12px;
  color: var(--text-2, #5d5d5d);
}
.sr-group__more:hover {
  color: var(--text, #ececec);
  text-decoration: underline;
  text-underline-offset: 2px;
}

/* 一条命中 */
.sr-hit {
  display: flex;
  align-items: baseline;
  justify-content: space-between;
  gap: 16px;
  width: 100%;
  padding: 10px 10px 10px 8px;
  border: none;
  border-left: 2px solid transparent;
  border-bottom: 1px solid var(--border, rgba(255, 255, 255, 0.1));
  background: transparent;
  text-align: left;
  transition:
    background var(--dur-fast, 110ms) var(--ease-out, ease),
    border-color var(--dur-fast, 110ms) var(--ease-out, ease);
}
.sr-hit:hover {
  background: var(--surface-hover, #2f2f2f);
  border-left-color: var(--accent, #ececec);
}
.sr-hit:focus-visible {
  outline: 2px solid var(--accent, #ececec);
  outline-offset: -2px;
}
.sr-hit__label {
  min-width: 0;
  font-size: 14px;
  color: var(--text, #ececec);
  overflow: hidden;
  white-space: nowrap;
  text-overflow: ellipsis;
}
.sr-hit__mark {
  padding: 0 2px;
  border-radius: 3px;
  background: var(--accent-tint, rgba(255, 255, 255, 0.1));
  color: var(--text, #ececec);
  font-weight: 600;
}
.sr-hit__meta {
  flex: none;
  max-width: 42%;
  font-family: var(--font-mono, ui-monospace, monospace);
  font-size: 12px;
  color: var(--text-3, #9b9b9b);
  overflow: hidden;
  white-space: nowrap;
  text-overflow: ellipsis;
}

/* ============ 未搜索 ============ */
.sr-idle {
  display: flex;
  flex-direction: column;
  gap: 24px;
  padding: 8px 0;
}
.sr-idle__block {
  display: flex;
  flex-direction: column;
  gap: 8px;
}
.sr-idle__head {
  font-size: 12px;
  font-weight: 600;
  letter-spacing: 0.04em;
  color: var(--text-3, #9b9b9b);
}
.sr-idle__chips {
  display: flex;
  flex-wrap: wrap;
  gap: 8px;
}
.sr-chip {
  height: 32px;
  padding: 0 12px;
  border: 1px solid var(--border, rgba(255, 255, 255, 0.1));
  border-radius: var(--radius-pill, 999px);
  background: transparent;
  font-family: var(--font-mono, ui-monospace, monospace);
  font-size: 12px;
  color: var(--text-2, #5d5d5d);
  transition:
    border-color var(--dur-fast, 110ms) var(--ease-out, ease),
    color var(--dur-fast, 110ms) var(--ease-out, ease),
    background var(--dur-fast, 110ms) var(--ease-out, ease);
}
.sr-chip:hover {
  border-color: var(--border-strong, rgba(255, 255, 255, 0.18));
  background: var(--surface-hover, #2f2f2f);
  color: var(--text, #ececec);
}

@media (max-width: 640px) {
  .verbot-page.sr {
    padding-top: 20px;
  }
  .sr-hit {
    flex-direction: column;
    align-items: flex-start;
    gap: 2px;
  }
  .sr-hit__meta {
    max-width: 100%;
  }
}

@media (prefers-reduced-motion: reduce) {
  .sr-box,
  .sr-box__go,
  .sr-scope,
  .sr-hit,
  .sr-chip {
    transition: none;
  }
}
</style>