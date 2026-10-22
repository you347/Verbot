<script setup lang="ts">
/**
 * 本文件用途：全局搜索（产出 / 任务 / 对话 / Skill 四类聚合）。
 * 依据契约：scaffold_spec.md 第 9 节 Search + contracts/openapi/java-api.yaml 第十四节 search
 *
 * 布局决定（2026-10-20 第二期 H）：
 *   原来是「一个输入框 + 一个 el-select + 一个扁平列表」，四类结果混在一起。
 *   改成：大输入框（自动聚焦）+ 范围 chips（带计数）+ 分组结果（每组最多 5 条 + 查看全部）
 *   + 关键词高亮 + 空输入时给「最近搜索」和「快捷入口」。
 *
 * 真实性约束：结果全部来自 /search；查不到就显示空态，不做模糊兜底造数据。
 */
import { computed, onMounted, ref } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import { searchGlobal, type SearchData, type SearchScope } from '@/api/resource'
import { format_relative_time } from '@/utils/format'

const route = useRoute()
const router = useRouter()

const keyword = ref('')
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
  <div class="verbot-page search-page">
    <div class="verbot-page__header">
      <div>
        <h2 class="verbot-page__title">搜索</h2>
        <p class="verbot-page__subtitle">
          聚合产出 / 任务 / 对话 / 技能 · 也可以直接用 Ctrl/⌘ + K 命令面板
        </p>
      </div>
    </div>

    <!-- 搜索框：整行，自动聚焦 -->
    <div class="sbox">
      <span class="sbox__glyph mono" aria-hidden="true">⌕</span>
      <input
        ref="input_ref"
        v-model="keyword"
        class="sbox__input"
        type="search"
        placeholder="输入关键词后回车搜索…"
        @keyup.enter="handle_search"
      />
      <button v-if="keyword" type="button" class="sbox__clear" aria-label="清空" @click="keyword = ''">
        ×
      </button>
      <button type="button" class="btn btn-primary sbox__go" @click="handle_search">搜索</button>
    </div>

    <!-- 范围 chips -->
    <div class="scopes">
      <button
        v-for="s in SCOPES"
        :key="s.value"
        type="button"
        class="scope"
        :class="{ on: scope === s.value }"
        @click="switch_scope(s.value)"
      >
        {{ s.label }}
        <span v-if="searched" class="mono">{{ scope_counts[s.value] ?? 0 }}</span>
      </button>
    </div>

    <!-- 结果 -->
    <div v-loading="loading" class="results">
      <!-- 未搜索：最近 + 快捷入口 -->
      <div v-if="!searched" class="idle">
        <div v-if="recent.length" class="idle__block">
          <div class="idle__head mono">最近搜索</div>
          <div class="idle__chips">
            <button
              v-for="r in recent"
              :key="r"
              type="button"
              class="idle__chip"
              @click="search_for(r)"
            >
              {{ r }}
            </button>
          </div>
        </div>
        <div class="idle__block">
          <div class="idle__head mono">试试这些</div>
          <div class="idle__chips">
            <button type="button" class="idle__chip" @click="search_for('txt')">txt</button>
            <button type="button" class="idle__chip" @click="search_for('readme')">readme</button>
            <button type="button" class="idle__chip" @click="search_for('file')">file</button>
          </div>
        </div>
      </div>

      <!-- 已搜索但无结果 -->
      <div v-else-if="searched && !loading && !total" class="idle">
        <span class="idle__mark" aria-hidden="true">◇</span>
        <p class="idle__title">没有匹配「{{ kw }}」的结果</p>
        <span class="idle__hint mono">换个关键词，或把范围切回「全部」</span>
      </div>

      <!-- 分组结果 -->
      <div v-else class="groups">
        <section v-for="g in groups" :key="g.kind" class="group">
          <header class="group__head">
            <span class="group__name">{{ g.name }}</span>
            <span class="group__count mono">{{ g.total }}</span>
            <button
              v-if="g.truncated"
              type="button"
              class="group__more"
              @click="switch_scope(g.kind)"
            >
              查看全部 →
            </button>
          </header>
          <button
            v-for="row in g.rows"
            :key="row.key"
            type="button"
            class="hit"
            @click="row.go()"
          >
            <span class="hit__label">
              <template v-for="(seg, i) in segments(row.label)" :key="i">
                <mark v-if="seg.hit" class="hit__mark">{{ seg.t }}</mark>
                <template v-else>{{ seg.t }}</template>
              </template>
            </span>
            <span class="hit__meta mono">{{ row.meta }}</span>
          </button>
        </section>
      </div>
    </div>
  </div>
</template>

<style scoped>
.verbot-page.search-page {
  height: 100%;
  min-height: 0;
}

/* 搜索框 */
.sbox {
  flex: none;
  display: flex;
  align-items: center;
  gap: var(--sp-2);
  height: 42px;
  padding: 0 var(--sp-2) 0 var(--sp-3);
  border: 1px solid var(--border-strong);
  border-radius: var(--radius-sm);
  background: var(--surface);
  transition:
    border-color var(--dur-mid) var(--ease-out),
    box-shadow var(--dur-mid) var(--ease-out);
}
.sbox:focus-within {
  border-color: var(--accent);
  box-shadow: 0 0 0 3px var(--ring);
}
.sbox__glyph {
  font-size: var(--fs-base);
  color: var(--text-3);
}
.sbox__input {
  flex: 1;
  min-width: 0;
  height: 100%;
  border: 0;
  padding: 0;
  background: transparent;
  font-size: var(--fs-md);
  color: var(--text);
}
.sbox__input:focus {
  box-shadow: none;
  background: transparent;
}
.sbox__clear {
  width: 22px;
  height: 22px;
  display: grid;
  place-items: center;
  border-radius: var(--radius-sm);
  color: var(--text-3);
  font-size: var(--fs-md);
  line-height: 1;
}
.sbox__clear:hover {
  background: var(--surface-2);
  color: var(--text);
}
.sbox__go {
  height: 30px;
  padding: 0 var(--sp-4);
  font-size: var(--fs-sm);
}

/* 范围 chips */
.scopes {
  flex: none;
  display: flex;
  align-items: center;
  gap: var(--sp-1);
}
.scope {
  display: inline-flex;
  align-items: center;
  gap: var(--sp-1);
  padding: var(--sp-1) var(--sp-3);
  border: 1px solid var(--border);
  border-radius: var(--radius-sm);
  font-size: var(--fs-xs);
  color: var(--text-3);
  transition:
    border-color var(--dur-mid) var(--ease-out),
    color var(--dur-mid) var(--ease-out),
    background var(--dur-mid) var(--ease-out);
}
.scope span {
  font-size: var(--fs-nano);
  color: var(--text-4);
}
.scope:hover {
  border-color: var(--border-strong);
  color: var(--text);
}
.scope.on {
  border-color: var(--border-accent);
  background: var(--accent-tint);
  color: var(--accent-text);
}
.scope.on span {
  color: var(--accent);
}

/* 结果区 */
.results {
  flex: 1;
  min-height: 0;
  overflow-y: auto;
  scrollbar-gutter: stable;
}

.groups {
  display: flex;
  flex-direction: column;
  gap: var(--sp-4);
  padding-bottom: var(--sp-2);
}

.group__head {
  display: flex;
  align-items: center;
  gap: var(--sp-2);
  padding: 0 0 var(--sp-2);
  border-bottom: 1px solid var(--border-strong);
}
.group__name {
  font-family: var(--font-cond);
  font-size: var(--fs-micro);
  font-weight: var(--fw-semibold);
  letter-spacing: 0.16em;
  text-transform: uppercase;
  color: var(--text-2);
}
.group__count {
  font-size: var(--fs-micro);
  color: var(--accent);
}
.group__more {
  margin-left: auto;
  font-size: var(--fs-xs);
  color: var(--accent);
}
.group__more:hover {
  text-decoration: underline;
}

/* 一条命中 */
.hit {
  display: flex;
  align-items: baseline;
  justify-content: space-between;
  gap: var(--sp-4);
  width: 100%;
  /* 左侧少 2px：那 2px 被 border-left 的引线吃掉，视觉缩进仍是一档 sp-2 */
  padding: var(--sp-2) var(--sp-2) var(--sp-2) calc(var(--sp-2) - 2px);
  text-align: left;
  border-bottom: 1px solid var(--border);
  border-left: 2px solid transparent;
  transition: background var(--dur-fast) var(--ease-out);
}
.hit:hover {
  background: var(--surface-2);
  border-left-color: var(--accent);
}
.hit__label {
  font-size: var(--fs-sm);
  color: var(--text);
  overflow: hidden;
  white-space: nowrap;
  text-overflow: ellipsis;
  min-width: 0;
}
.hit__mark {
  background: var(--accent-tint);
  color: var(--accent-text);
  padding: 0 1px;
  border-radius: 2px;
}
.hit__meta {
  flex: none;
  font-size: var(--fs-xs);
  letter-spacing: 0.04em;
  color: var(--text-4);
  max-width: 40%;
  overflow: hidden;
  white-space: nowrap;
  text-overflow: ellipsis;
}

/* 空 / 未搜索 */
.idle {
  display: flex;
  flex-direction: column;
  align-items: center;
  gap: var(--sp-2);
  padding: var(--sp-10) var(--sp-4);
}
.idle__mark {
  font-size: var(--fs-xl);
  color: var(--text-4);
}
.idle__title {
  margin: 0;
  font-size: var(--fs-md);
  font-weight: var(--fw-semibold);
  color: var(--text-2);
}
.idle__hint {
  font-size: var(--fs-xs);
  color: var(--text-3);
}
.idle__block {
  width: 100%;
  max-width: 620px;
}
.idle__head {
  padding-bottom: var(--sp-2);
  font-family: var(--font-cond);
  /* 眉标是中文，12px 是地板；字号上来后字距收一档，免得散 */
  font-size: var(--fs-xs);
  font-weight: var(--fw-semibold);
  letter-spacing: 0.1em;
  text-transform: uppercase;
  color: var(--text-3);
}
.idle__chips {
  display: flex;
  flex-wrap: wrap;
  gap: var(--sp-2);
}
.idle__chip {
  padding: var(--sp-1) var(--sp-3);
  border: 1px solid var(--border);
  border-radius: var(--radius-sm);
  font-family: var(--font-mono);
  font-size: var(--fs-xs);
  color: var(--text-2);
  transition:
    border-color var(--dur-mid) var(--ease-out),
    color var(--dur-mid) var(--ease-out),
    background var(--dur-mid) var(--ease-out);
}
.idle__chip:hover {
  border-color: var(--accent);
  background: var(--accent-tint);
  color: var(--accent);
}
</style>
