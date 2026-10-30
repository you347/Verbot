<script setup lang="ts">
/**
 * 产出对比：同名文件的两个版本逐行 diff。
 *
 * <p>为什么做这件事：Verbot 的 Agent 在用户自己的文件系统上改文件。
 * "这次和上次差在哪"是本地 Agent 场景里最该回答的问题 —— 没有它，
 * 用户只能靠重跑或肉眼比对来确认 Agent 到底动了什么。</p>
 *
 * <p>形态选择：**合并视图**（unified），不是并排双栏。
 * 并排会把每行压到半宽，中文长行全被折行；合并视图的左右行号栏
 * 恰好是制图的"修订表"结构 —— 改了什么、改在第几行，一眼可读。</p>
 *
 * <p>流程：传入"当前版本"，组件自己去捞同名历史版本，
 * 默认拿紧邻的上一版做对照 —— 点一次就看到差异，不需要先选两次。</p>
 */
import { computed, ref, watch } from 'vue'
import { getOutputContent, listOutputs, type OutputItem } from '@/api/resource'
import { count_lines, diff_lines, type DiffRow } from '@/utils/diff'
import { format_datetime } from '@/utils/format'
import FileName from '@/components/FileName.vue'

interface Props {
  visible: boolean
  /** 当前版本（新的一侧） */
  target: OutputItem | null
}

const props = defineProps<Props>()
const emit = defineEmits<{ close: [] }>()

const loading = ref(false)
const error = ref('')
const left_text = ref('')
const right_text = ref('')
/** 对照侧内容的来源（snapshot = 历史快照；live = 磁盘当前内容） */
const left_source = ref<'snapshot' | 'live' | ''>('')
/** 当前侧内容的来源 */
const right_source = ref<'snapshot' | 'live' | ''>('')

/** 同名历史版本（不含当前版本），按时间倒序 */
const candidates = ref<OutputItem[]>([])
/** 当前选中的对照版本 */
const left = ref<OutputItem | null>(null)

/** 未改动区域的折叠半径（上下各保留几行） */
const CONTEXT = 3
/** 已展开的折叠块起始下标集合 */
const expanded = ref<Set<number>>(new Set())

const result = computed(() => diff_lines(left_text.value, right_text.value))

interface FoldRow {
  kind: 'fold'
  count: number
  from: number
}
type DisplayRow = DiffRow | FoldRow

const display_rows = computed<DisplayRow[]>(() => {
  const rows = result.value.rows
  const out: DisplayRow[] = []
  let i = 0
  while (i < rows.length) {
    if (rows[i].kind !== 'same') {
      out.push(rows[i])
      i += 1
      continue
    }
    let j = i
    while (j < rows.length && rows[j].kind === 'same') j += 1
    const run = j - i
    const keep_head = i === 0 ? CONTEXT * 2 : CONTEXT
    const keep_tail = j === rows.length ? CONTEXT * 2 : CONTEXT
    const foldable = run - keep_head - keep_tail

    if (foldable > 0 && !expanded.value.has(i)) {
      for (let k = 0; k < keep_head; k += 1) out.push(rows[i + k])
      out.push({ kind: 'fold', count: foldable, from: i + keep_head })
      for (let k = 0; k < keep_tail; k += 1) out.push(rows[j - keep_tail + k])
    } else {
      for (let k = i; k < j; k += 1) out.push(rows[k])
    }
    i = j
  }
  return out
})

function unfold(from: number): void {
  const next = new Set(expanded.value)
  next.add(from)
  expanded.value = next
}

/** 拉两份内容并计算 */
async function load_pair(): Promise<void> {
  if (!left.value || !props.target) return
  loading.value = true
  error.value = ''
  expanded.value = new Set()
  try {
    const [a, b] = await Promise.all([
      getOutputContent(left.value.id),
      getOutputContent(props.target.id)
    ])
    left_text.value = a.content
    right_text.value = b.content
    left_source.value = a.source
    right_source.value = b.source
    if (a.truncated || b.truncated) {
      error.value = '文件超过 512 KB，仅对比前 512 KB'
    }
  } catch (e) {
    const msg = e instanceof Error ? e.message : ''
    error.value = msg || '读取文件内容失败（二进制类型不支持文本对比）'
    left_text.value = ''
    right_text.value = ''
  } finally {
    loading.value = false
  }
}

/** 打开时：捞同名历史版本 → 默认选紧邻上一版 → 直接出差异 */
async function open(): Promise<void> {
  if (!props.target) return
  candidates.value = []
  left.value = null
  left_text.value = ''
  right_text.value = ''
  error.value = ''
  loading.value = true
  try {
    /*
     * 候选顺序：先同名（这才是"同一个文件的版本史"），再其他产出。
     * 允许跨文件对比是有意的 —— "这两个产出差在哪"同样是真实需求，
     * 而且同名只有一份时，把对比能力锁死等于什么都不给。
     */
    const page = await listOutputs({ size: 100 })
    const name = props.target.file_name
    const others = (page.records ?? []).filter((o) => o.id !== props.target?.id)
    const byTime = (x: OutputItem, y: OutputItem) =>
      new Date(y.created_at).getTime() - new Date(x.created_at).getTime()
    const same = others.filter((o) => o.file_name === name).sort(byTime)
    const rest = others.filter((o) => o.file_name !== name).sort(byTime)
    candidates.value = [...same, ...rest]
    // 默认：同名上一版；没有同名则用最近的其他产出
    left.value = same[0] ?? rest[0] ?? null
  } catch {
    error.value = '读取历史版本失败'
  } finally {
    loading.value = false
  }
  if (left.value) await load_pair()
}

watch(
  () => props.visible,
  (v) => {
    if (v) void open()
  }
)

function switch_version(item: OutputItem): void {
  if (left.value?.id === item.id) return
  left.value = item
  void load_pair()
}

const left_lines = computed(() => count_lines(left_text.value))
const right_lines = computed(() => count_lines(right_text.value))
const identical = computed(
  () => !loading.value && !error.value && !!left_text.value && left_text.value === right_text.value
)

/**
 * 旧版本已被就地覆盖：两条产出记录指向同一个文件路径，且对照侧没有快照。
 * 这时读到的是同一份"当前内容"，"完全一致"是假结论 —— 必须说清楚，不能给个绿勾了事。
 */
const overwritten = computed(
  () =>
    !!left.value &&
    !!props.target &&
    left.value.file_path === props.target.file_path &&
    (left_source.value === 'live' || right_source.value === 'live')
)
</script>

<template>
  <el-dialog
    :model-value="visible"
    width="900px"
    :close-on-click-modal="true"
    @update:model-value="(v: boolean) => { if (!v) emit('close') }"
  >
    <template #header>
      <div class="dh">
        <span class="dh__title">产出对比</span>
        <span v-if="left && !identical" class="dh__stat mono">
          <i class="dh__sq is-add" aria-hidden="true" />{{ result.added }}
          <i class="dh__sq is-del" aria-hidden="true" />{{ result.removed }}
        </span>
      </div>
    </template>

    <!-- 没有历史版本：说清楚为什么，并给出下一步 -->
    <div v-if="!loading && target && !candidates.length" class="none">
      <span class="none__mark" aria-hidden="true">◇</span>
      <p class="none__title">没有可对比的产出</p>
      <p class="none__desc mono">
        目前只有「{{ target.file_name }}」这一份产出。Agent 再次产出文件后，这里会出现差异。
      </p>
    </div>

    <template v-else>
      <!-- 版本栏：左旧右新，可切换对照版本 -->
      <div v-if="target" class="vers">
        <div class="vers__side">
          <span class="vers__tag mono">对照</span>
          <span
            v-if="left_source"
            class="vers__src mono"
            :class="left_source === 'live' ? 'is-live' : 'is-snap'"
            :title="left_source === 'live' ? '该产出没有快照，读到的是磁盘当前内容' : '登记产出时留存的快照'"
          >{{ left_source === 'live' ? '当前文件' : '快照' }}</span>
          <select
            v-if="candidates.length"
            class="vers__select mono"
            :value="left?.id ?? ''"
            @change="(e) => {
              const id = Number((e.target as HTMLSelectElement).value)
              const item = candidates.find((c) => c.id === id)
              if (item) switch_version(item)
            }"
          >
            <option v-for="c in candidates" :key="c.id" :value="c.id">
              {{ c.file_name }} · № {{ c.id }} · {{ format_datetime(c.created_at) }}
            </option>
          </select>
          <span v-else class="vers__meta mono">—</span>
        </div>
        <div class="vers__arrow mono" aria-hidden="true">→</div>
        <div class="vers__side">
          <span class="vers__tag mono is-new">当前</span>
          <span
            v-if="right_source"
            class="vers__src mono"
            :class="right_source === 'live' ? 'is-live' : 'is-snap'"
            :title="right_source === 'live' ? '该产出没有快照，读到的是磁盘当前内容' : '登记产出时留存的快照'"
          >{{ right_source === 'live' ? '当前文件' : '快照' }}</span>
          <span class="vers__name"><FileName :name="target.file_name" /></span>
          <span class="vers__meta mono">№ {{ target.id }} · {{ format_datetime(target.created_at) }}</span>
        </div>
      </div>

      <div class="body">
        <Skeleton v-if="loading" type="table" :rows="8" />

        <!-- 同一路径 + 无快照：历史字节已被覆盖，对比不成立 -->
        <EmptyState
          v-else-if="overwritten"
          size="sm"
          mark="▨"
          title="旧版本已被覆盖，无法对比"
          desc="这两条产出指向同一个文件路径，而较早那次没有留存快照 —— 磁盘上只剩当前内容。之后的产出会带版本快照，那时对比才成立。"
        />

        <div v-else-if="identical" class="body__state mono">两份内容完全一致</div>
        <div v-else-if="!result.rows.length" class="body__state mono">没有可对比的内容</div>

        <div v-else class="diff">
          <div class="diff__head mono">
            <span class="diff__col diff__col--no">旧</span>
            <span class="diff__col diff__col--no">新</span>
            <span class="diff__col diff__col--mark" />
            <span class="diff__col">内容</span>
          </div>

          <div class="diff__scroll">
            <template v-for="(row, idx) in display_rows" :key="idx">
              <button v-if="row.kind === 'fold'" type="button" class="fold" @click="unfold(row.from)">
                <span class="fold__rule" aria-hidden="true" />
                <span class="fold__text mono">展开 {{ row.count }} 行未改动</span>
                <span class="fold__rule" aria-hidden="true" />
              </button>

              <div v-else class="line" :class="`is-${row.kind}`">
                <span class="line__no mono">{{ row.left_no ?? '' }}</span>
                <span class="line__no mono">{{ row.right_no ?? '' }}</span>
                <span class="line__mark" aria-hidden="true" />
                <span class="line__text">{{ row.text || '\u00a0' }}</span>
              </div>
            </template>
          </div>
        </div>
      </div>

      <div v-if="error" class="note mono">{{ error }}</div>
      <div v-else-if="left && !loading && !overwritten" class="note mono">
        共 {{ left_lines }} → {{ right_lines }} 行
        <template v-if="result.truncated"> · 超出 3000 行，仅对比前 3000 行</template>
      </div>
    </template>

    <template #footer>
      <el-button @click="emit('close')">关闭</el-button>
    </template>
  </el-dialog>
</template>

<style scoped>
/* ---------- 弹窗标题 ---------- */
.dh {
  display: flex;
  align-items: center;
  gap: var(--sp-3);
}
.dh__title {
  font-family: var(--font-latin);
  font-size: var(--fs-lg);
  font-weight: var(--fw-semibold);
  color: var(--text);
}
.dh__stat {
  display: inline-flex;
  align-items: center;
  gap: var(--sp-1);
  /* 增删行数是要据此决定接不接受这次改动的读数，不许低于 12px */
  font-size: var(--fs-xs);
  letter-spacing: 0.04em;
  color: var(--text-3);
}
.dh__sq {
  width: 6px;
  height: 6px;
  display: inline-block;
  margin-left: var(--sp-2);
}
.dh__sq.is-add {
  background: var(--st-running);
}
.dh__sq.is-del {
  background: var(--st-error);
}

/* ---------- 无历史版本 ---------- */
.none {
  display: flex;
  flex-direction: column;
  align-items: center;
  gap: var(--sp-2);
  padding: var(--sp-8) var(--sp-4);
  text-align: center;
}
.none__mark {
  font-size: var(--fs-xl);
  color: var(--text-4);
}
.none__title {
  margin: 0;
  font-size: var(--fs-md);
  font-weight: var(--fw-semibold);
  color: var(--text-2);
}
.none__desc {
  margin: 0;
  max-width: 460px;
  font-size: var(--fs-xs);
  line-height: var(--lh-base);
  color: var(--text-3);
}

/* ---------- 版本栏 ---------- */
.vers {
  display: grid;
  grid-template-columns: minmax(0, 1fr) 18px minmax(0, 1fr);
  align-items: center;
  gap: var(--sp-2);
  margin-bottom: var(--sp-3);
  padding-bottom: var(--sp-2);
  border-bottom: 1px solid var(--border);
}
.vers__side {
  display: flex;
  align-items: center;
  gap: var(--sp-2);
  min-width: 0;
}
.vers__tag {
  flex: none;
  padding: 0 var(--sp-1);
  height: 16px;
  display: inline-flex;
  align-items: center;
  border: 1px solid var(--border-strong);
  border-radius: var(--radius-sm);
  font-family: var(--font-cond);
  font-size: var(--fs-xs);
  font-weight: var(--fw-bold);
  letter-spacing: 0.1em;
  color: var(--text-3);
}
.vers__tag.is-new {
  border-color: var(--border-accent);
  color: var(--accent-text);
}
/* 内容来源标记：快照=主色描边，当前文件=警示色描边（提醒"这不是历史版本"） */
.vers__src {
  flex: none;
  padding: 0 var(--sp-1);
  height: 16px;
  display: inline-flex;
  align-items: center;
  border: 1px solid var(--border);
  border-radius: var(--radius-sm);
  font-family: var(--font-cond);
  font-size: var(--fs-xs);
  font-weight: var(--fw-bold);
  letter-spacing: 0.08em;
}
.vers__src.is-snap {
  border-color: var(--border-accent);
  color: var(--accent-text);
}
.vers__src.is-live {
  border-color: color-mix(in srgb, var(--st-waiting) 46%, transparent);
  color: var(--st-waiting);
}

.vers__name {
  min-width: 0;
  font-size: var(--fs-sm);
  font-weight: var(--fw-medium);
  color: var(--text);
}
.vers__meta {
  flex: none;
  font-size: var(--fs-xs);
  color: var(--text-3);
}
.vers__select {
  min-width: 0;
  flex: 1;
  height: 24px;
  padding: 0 var(--sp-2);
  border: 1px solid var(--border);
  border-radius: var(--radius-sm);
  background: var(--surface-2);
  /* 这是要点的下拉，不是角标读数：低于 12px 看不清版本号 */
  font-size: var(--fs-xs);
  color: var(--text-2);
}
.vers__arrow {
  text-align: center;
  font-size: var(--fs-xs);
  color: var(--text-4);
}

/* ---------- 正文 ---------- */
.body {
  min-height: 0;
}
.body__state {
  padding: var(--sp-6) 0;
  text-align: center;
  font-size: var(--fs-xs);
  color: var(--text-3);
}

.diff {
  /* 对话框本体是 --surface，diff 面板沿色阶走一档浮起：
     浅色主题下正文底最亮（代码要在上面读），头部band压深一档 */
  background: var(--surface-elevated);
  border-radius: var(--radius-lg);
  box-shadow: var(--shadow-sm);
  overflow: hidden;
}
.diff__head {
  display: grid;
  grid-template-columns: 42px 42px 14px minmax(0, 1fr);
  padding: var(--sp-1) 0;
  background: var(--surface-2);
  border-bottom: 1px solid var(--border);
  font-size: var(--fs-xs);
  letter-spacing: 0.06em;
  text-transform: uppercase;
  color: var(--text-3);
}
.diff__col {
  padding: 0 var(--sp-2);
}
.diff__col--no {
  text-align: right;
  padding: 0 var(--sp-2);
}
.diff__col--mark {
  padding: 0;
}

.diff__scroll {
  max-height: 420px;
  overflow: auto;
  scrollbar-gutter: stable;
  font-family: var(--font-mono);
  font-size: var(--fs-xs);
  line-height: var(--lh-base);
}

.line {
  display: grid;
  grid-template-columns: 42px 42px 14px minmax(0, 1fr);
  align-items: start;
}
.line__no {
  padding: 0 var(--sp-2);
  text-align: right;
  font-size: var(--fs-micro);
  color: var(--text-4);
  user-select: none;
}
.line__mark {
  width: 6px;
  height: 6px;
  margin: var(--sp-1) 0 0 var(--sp-1);
}
.line__text {
  padding: 0 var(--sp-2) 0 2px;
  white-space: pre-wrap;
  word-break: break-word;
  color: var(--text-2);
}

/* 新增 / 删除：浅底 + 方形标（不用 2px 色条，那是本项目反模式） */
.line.is-add {
  background: var(--st-running-tint);
}
.line.is-add .line__mark {
  background: var(--st-running);
}
.line.is-add .line__text {
  color: var(--text);
}
.line.is-del {
  background: var(--st-error-tint);
}
.line.is-del .line__mark {
  background: var(--st-error);
}

/* 折叠 */
.fold {
  display: flex;
  align-items: center;
  gap: var(--sp-2);
  width: 100%;
  padding: var(--sp-1) var(--sp-3);
  color: var(--text-3);
  transition: color var(--dur-fast) var(--ease-out);
}
.fold:hover {
  color: var(--accent);
}
.fold__rule {
  flex: 1;
  height: 1px;
  background: var(--border);
}
.fold__text {
  flex: none;
  font-size: var(--fs-xs);
  letter-spacing: 0.04em;
}

/* ---------- 脚注 ---------- */
.note {
  margin-top: var(--sp-2);
  /* 这一行要么是错误原文要么是对比范围（超出 3000 行的告警），都是要读的 */
  font-size: var(--fs-xs);
  letter-spacing: 0.02em;
  color: var(--text-3);
}

/* 弹窗操作区：与页面按钮同档 36px / --radius-md */
:deep(.el-dialog__footer .el-button) {
  height: 36px;
  padding: 0 16px;
  border-radius: var(--radius-md, 8px);
  font-size: 13px;
}

@media (prefers-reduced-motion: reduce) {
  .fold {
    transition: none;
  }
}
</style>
