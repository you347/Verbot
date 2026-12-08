<script setup lang="ts">
/**
 * 本文件用途：右栏「变更」证据面板（Wave 2）——只读展示任务变更证据。
 * 依据契约：contracts/openapi/java-api.yaml（七·补充 任务变更证据，只读）：
 *   - GET /api/v1/tasks/{task_id}/changes            → TaskChangesSummary（snapshot / steps / none）
 *   - GET /api/v1/tasks/{task_id}/changes/{cp_id}    → TaskChangeSet（文件列表 + unified diff）
 * 四态：
 *   1. loading：读取摘要中；
 *   2. error：503（快照服务不可达）或网络失败——显示真实原因 + 重试，不伪装成「没有变更」；
 *   3. snapshot：AG-4 快照 checkpoint 列表（默认最新）→ 点选拉详情 → 点文件按 path 下钻单文件 Diff；
 *   4. steps：无快照时只有 task_steps 写工具触碰记录，明确标注「无内容 Diff」，绝不伪造 diff；
 *   另有 none：没有任何证据时给明确空态，reason_code 说明原因（snapshot_disabled/no_checkpoint/no_write_steps）。
 * 真实性约束：
 *   - 所有计数、时间、diff 文本都直接来自接口；缺失显示「—」，不推算、不编造；
 *   - outputs（产物）不属于变更，本面板不消费；
 *   - 二进制文件只显示后端摘要行，不渲染伪 diff；
 *   - truncated / diff_truncated 为真时显示截断提示。
 */
import { computed, ref, watch } from 'vue'
import { format_datetime } from '@/utils/format'
import { ApiError } from '@/api/request'
import {
  CHANGE_CONTEXT_LINES_DEFAULT,
  CHANGE_MAX_CHARS_DEFAULT,
  CHANGES_LIMIT_DEFAULT,
  CHANGE_EVIDENCE_UNAVAILABLE_CODE,
  getTaskChangeSet,
  getTaskChanges,
  is_valid_task_id,
  type ChangeCheckpoint,
  type ChangeFile,
  type ChangeReasonCode,
  type TaskChangeSet,
  type TaskChangesSummary
} from '@/api/changeEvidence'

const props = defineProps<{
  /** 当前任务 ID（正整数；非法时不发请求，直接给空态） */
  task_id: number
}>()

const emit = defineEmits<{
  /** 徽标计数（snapshot=checkpoint 数，steps=触碰文件数，其余 0） */
  count: [count: number]
}>()

/* ------------------------------ 状态 ------------------------------ */

type Phase = 'loading' | 'error' | 'snapshot' | 'steps' | 'none'

const phase = ref<Phase>('loading')
const summary = ref<TaskChangesSummary | null>(null)
const error_text = ref('')
const error_code = ref<number | null>(null)

const selected_id = ref('')
const detail = ref<TaskChangeSet | null>(null)
const detail_loading = ref(false)
const detail_error = ref('')
/** 当前下钻的单文件路径（空=聚合视图） */
const drill_path = ref('')

/** 过期响应守卫：任务切换后旧请求的结果直接丢弃 */
let summary_seq = 0
let detail_seq = 0

const checkpoints = computed<ChangeCheckpoint[]>(() => summary.value?.checkpoints ?? [])
const touched_files = computed(() => summary.value?.touched_files ?? [])

/** 默认选中最新 checkpoint（created_at 降序；接口顺序不作假设） */
const latest_id = computed(() => {
  const list = checkpoints.value.slice().sort((a, b) => {
    const ta = Date.parse(a.created_at) || 0
    const tb = Date.parse(b.created_at) || 0
    return tb - ta
  })
  return list[0]?.checkpoint_id ?? ''
})

const selected_checkpoint = computed<ChangeCheckpoint | null>(
  () => checkpoints.value.find((cp) => cp.checkpoint_id === selected_id.value) ?? null
)

/** 详情文件：下钻时只留该 path（后端只返回单文件，这里再兜一层） */
const files = computed<ChangeFile[]>(() => {
  const list = detail.value?.files ?? []
  if (!drill_path.value) return list
  const hit = list.filter((file) => file.path === drill_path.value)
  return hit.length ? hit : list
})

/** 行增删合计（真实 additions/deletions 求和；二进制为 0 不算行） */
const line_totals = computed(() => {
  let additions = 0
  let deletions = 0
  for (const file of detail.value?.files ?? []) {
    if (file.binary) continue
    additions += Number(file.additions) || 0
    deletions += Number(file.deletions) || 0
  }
  return { additions, deletions }
})

/** 下钻的单文件（二进制时只显示摘要，不渲染 Diff） */
const drilled_file = computed<ChangeFile | null>(() => {
  if (!drill_path.value) return null
  return detail.value?.files.find((file) => file.path === drill_path.value) ?? null
})

/** 当前展示的 diff 文本：下钻时该文件优先，否则用聚合 diff */
const diff_text = computed(() => {
  const set = detail.value
  if (!set) return ''
  if (drill_path.value) {
    const file = set.files.find((item) => item.path === drill_path.value)
    // 二进制没有 unified diff：只显示后端摘要行，不拼造内容
    if (file) return file.binary ? '' : file.diff || ''
  }
  return set.diff || ''
})

/** diff 行（带高亮分类）；纯展示，不改变原文 */
interface DiffLine {
  text: string
  cls: string
}

const diff_lines = computed<DiffLine[]>(() => {
  const text = diff_text.value
  if (!text) return []
  return text.split('\n').map((line) => {
    let cls = 'ctx'
    if (line.startsWith('+++') || line.startsWith('---')) cls = 'meta'
    else if (line.startsWith('@@')) cls = 'hunk'
    else if (line.startsWith('+')) cls = 'add'
    else if (line.startsWith('-')) cls = 'del'
    else if (line.startsWith('diff --git') || line.startsWith('index ')) cls = 'meta'
    return { text: line, cls }
  })
})

/** 截断提示：聚合 diff 被 max_chars 截断 */
const diff_truncated = computed(
  () => detail.value?.truncated === true || files.value.some((file) => file.diff_truncated)
)

/* ------------------------------ 文案 ------------------------------ */

const ERROR_REASON_FALLBACK = '变更证据加载失败，可重试'

function reason_text(code?: ChangeReasonCode | null, snapshot_enabled = true): string {
  switch (code) {
    case 'snapshot_disabled':
      return '工作区快照未启用，也没有写工具触碰文件的记录。'
    case 'no_checkpoint':
      return '没有任何工作区快照 checkpoint，也没有写工具触碰文件的记录。'
    case 'no_write_steps':
      return '本次任务没有写入步骤，未产生变更。'
    default:
      return snapshot_enabled
        ? '本次任务没有变更证据。'
        : '工作区快照未启用，本次任务没有变更证据。'
  }
}

/** steps 降级的真实原因（解释为什么没有 Diff） */
const steps_reason = computed(() => {
  const code = summary.value?.reason_code
  if (code === 'snapshot_disabled') return '工作区快照未启用'
  if (code === 'no_checkpoint') return '没有可用的工作区快照 checkpoint'
  return ''
})

const is_unavailable = computed(
  () =>
    error_code.value === CHANGE_EVIDENCE_UNAVAILABLE_CODE ||
    error_code.value === 503 ||
    error_code.value === -1
)

function describe_error(error: unknown, fallback: string): string {
  if (error instanceof ApiError) {
    if (error.code === CHANGE_EVIDENCE_UNAVAILABLE_CODE || error.code === 503) {
      return '证据暂不可用，可重试（快照服务不可达）'
    }
    return error.message || fallback
  }
  if (error instanceof Error && error.message) return error.message
  return fallback
}

/* ------------------------------ 读取 ------------------------------ */

/** checkpoint 短码：保留 cp_ 前缀语义，取尾部 8 位做稳定短标识 */
function short_code(id: string): string {
  const tail = id.replace(/^cp_/, '')
  return tail.length > 8 ? tail.slice(-8) : tail
}

function fmt_time(value: string | null | undefined): string {
  return format_datetime(value, '—')
}

const CHANGE_TYPE_LABEL: Record<string, string> = {
  added: '新增',
  modified: '修改',
  deleted: '删除'
}

function change_type_label(type: string): string {
  return CHANGE_TYPE_LABEL[type] ?? type ?? '—'
}

function size_text(file: ChangeFile): string {
  if (file.before_size === file.after_size) return `${file.after_size} B`
  return `${file.before_size} → ${file.after_size} B`
}

/** 读取摘要：决定四态；snapshot 时自动选中最新 checkpoint 并拉详情 */
async function load(): Promise<void> {
  const task_id = props.task_id
  clear_detail()
  if (!is_valid_task_id(task_id)) {
    summary.value = null
    phase.value = 'none'
    error_text.value = ''
    error_code.value = null
    emit('count', 0)
    return
  }

  phase.value = 'loading'
  summary.value = null
  error_text.value = ''
  error_code.value = null
  emit('count', 0)
  const seq = ++summary_seq

  try {
    const data = await getTaskChanges(task_id, { limit: CHANGES_LIMIT_DEFAULT })
    if (seq !== summary_seq) return
    summary.value = data
    if (!data.available) {
      phase.value = 'none'
      emit('count', 0)
      return
    }
    if (data.source === 'snapshot') {
      if (!data.checkpoints.length) {
        // source=snapshot 但列表为空（被 run_id/limit 过滤干净）——明确空态，不造 checkpoint
        phase.value = 'none'
        emit('count', 0)
        return
      }
      phase.value = 'snapshot'
      emit('count', data.checkpoints.length)
      const first = latest_id.value || data.checkpoints[0].checkpoint_id
      if (first) select_checkpoint(first)
      return
    }
    // steps 降级：只有触碰文件，没有 Diff
    phase.value = 'steps'
    emit('count', data.touched_files.length)
  } catch (error) {
    if (seq !== summary_seq) return
    phase.value = 'error'
    summary.value = null
    error_code.value = error instanceof ApiError ? error.code : -1
    error_text.value = describe_error(error, ERROR_REASON_FALLBACK)
    emit('count', 0)
  }
}

function clear_detail(): void {
  selected_id.value = ''
  detail.value = null
  detail_loading.value = false
  detail_error.value = ''
  drill_path.value = ''
  detail_seq += 1
}

/** 选中 checkpoint：先清空旧 Diff，再拉聚合详情 */
function select_checkpoint(checkpoint_id: string): void {
  if (!checkpoint_id) return
  selected_id.value = checkpoint_id
  detail.value = null
  detail_error.value = ''
  drill_path.value = ''
  void load_detail('')
}

async function load_detail(path: string): Promise<void> {
  const cp = selected_id.value
  if (!cp) return
  const seq = ++detail_seq
  detail_loading.value = true
  detail_error.value = ''
  try {
    const data = await getTaskChangeSet(props.task_id, cp, {
      contextLines: CHANGE_CONTEXT_LINES_DEFAULT,
      ...(path ? { path } : {})
    })
    if (seq !== detail_seq) return
    detail.value = data
    drill_path.value = path
  } catch (error) {
    if (seq !== detail_seq) return
    detail_error.value = describe_error(error, 'Diff 读取失败，可重试')
  } finally {
    if (seq === detail_seq) detail_loading.value = false
  }
}

/** 点文件：按 path 下钻单文件 diff（大 Diff） */
function drill(file: ChangeFile): void {
  if (!file.path) return
  void load_detail(file.path)
}

/** 返回聚合视图 */
function back_to_all(): void {
  if (!drill_path.value) return
  void load_detail('')
}

function retry_detail(): void {
  void load_detail(drill_path.value)
}

watch(
  () => props.task_id,
  () => {
    void load()
  },
  { immediate: true }
)
</script>

<template>
  <div class="ce" data-change-panel :data-change-state="phase">
    <!-- 1. loading -->
    <div v-if="phase === 'loading'" class="ce__hint" data-change-loading>正在读取变更证据…</div>

    <!-- 2. error：503（快照服务不可达）/ 网络失败，原因 + 重试 -->
    <div v-else-if="phase === 'error'" class="ce__error" data-change-error>
      <p class="ce__error-title">变更证据暂不可用</p>
      <p class="ce__error-msg">{{ error_text }}</p>
      <p v-if="is_unavailable" class="ce__error-sub">
        快照证据服务（Python）当前不可达；这不代表「没有变更」，可稍后重试。
      </p>
      <button type="button" class="ce__retry" data-change-retry @click="load">重试</button>
    </div>

    <!-- 3. none：明确空态（reason_code 说明原因，不伪装成有变更） -->
    <div v-else-if="phase === 'none'" class="ce__empty" data-change-none>
      <p class="ce__empty-title">本次任务没有变更证据</p>
      <p class="ce__empty-sub">
        {{ reason_text(summary?.reason_code, summary?.snapshot_enabled ?? true) }}
      </p>
      <p class="ce__empty-sub">
        产物文件（outputs）属于产物而非变更，不在此处展示。
      </p>
    </div>

    <!-- 4. steps：只有写工具触碰记录，无内容 Diff（不伪造 diff） -->
    <div v-else-if="phase === 'steps'" class="ce__steps" data-change-steps>
      <p class="ce__note" data-change-steps-note>
        仅记录触碰文件，未启用工作区快照，无法给出内容 Diff
      </p>
      <p v-if="steps_reason" class="ce__note ce__note--sub">原因：{{ steps_reason }}</p>
      <p class="ce__meta">
        {{ touched_files.length }} 个触碰文件<span v-if="summary?.truncated"> · 列表已截断</span>
      </p>

      <p v-if="!touched_files.length" class="ce__empty-sub">没有写工具触碰文件的记录。</p>
      <ul v-else class="ce__touched" data-change-touched>
        <li
          v-for="row in touched_files"
          :key="`touched-${row.step_order}-${row.path}-${row.tool}`"
          class="ce__touched-row"
          data-change-touched-file
        >
          <span class="ce__path" :title="row.path">{{ row.path }}</span>
          <span class="ce__tag">{{ row.tool || '—' }}</span>
          <span class="ce__tag">step {{ row.step_order }}</span>
          <span class="ce__tag ce__tag--status">{{ row.status || '—' }}</span>
        </li>
      </ul>
      <p class="ce__note ce__note--sub">
        未启用工作区快照（ag_snapshot_enabled），这里只证明「哪些文件被写工具触碰过」。
      </p>
    </div>

    <!-- 5. snapshot：checkpoint 列表 → 详情 → 单文件下钻 -->
    <div v-else class="ce__snapshot" data-change-snapshot>
      <p class="ce__meta">
        {{ checkpoints.length }} 个快照 checkpoint<span v-if="summary?.truncated"> · 仅显示最近部分</span>
      </p>

      <ul class="ce__cps" data-change-checkpoints>
        <li v-for="cp in checkpoints" :key="cp.checkpoint_id">
          <button
            type="button"
            class="ce__cp"
            :class="{ 'is-active': cp.checkpoint_id === selected_id }"
            :aria-pressed="cp.checkpoint_id === selected_id"
            :title="cp.checkpoint_id"
            :data-change-checkpoint="cp.checkpoint_id"
            @click="select_checkpoint(cp.checkpoint_id)"
          >
            <span class="ce__cp-code">cp_{{ short_code(cp.checkpoint_id) }}</span>
            <span class="ce__cp-time">{{ fmt_time(cp.created_at) }}</span>
            <span class="ce__cp-files">{{ cp.file_count }} 文件</span>
            <span class="ce__cp-counts">
              +{{ cp.change_counts?.added ?? 0 }} ~{{ cp.change_counts?.modified ?? 0 }} −{{
                cp.change_counts?.deleted ?? 0
              }}
            </span>
            <span class="ce__cp-status">{{ cp.status === 'partial' ? '部分' : '完整' }}</span>
            <span v-if="cp.reverted_at" class="ce__cp-status">已回滚</span>
          </button>
        </li>
      </ul>

      <div v-if="detail_loading" class="ce__hint" data-change-detail-loading>
        正在读取 Diff…
      </div>

      <div v-if="detail_error" class="ce__error" data-change-detail-error>
        <p class="ce__error-msg">{{ detail_error }}</p>
        <button type="button" class="ce__retry" data-change-detail-retry @click="retry_detail">
          重试
        </button>
      </div>

      <template v-if="detail">
        <div class="ce__detail-head" data-change-detail>
          <span class="ce__detail-time">{{ fmt_time(detail.created_at) }}</span>
          <span v-if="selected_checkpoint" class="ce__detail-files">
            {{ selected_checkpoint.file_count }} 文件
          </span>
          <span class="ce__detail-lines" data-change-line-totals>
            +{{ line_totals.additions }} −{{ line_totals.deletions }} 行
          </span>
          <span v-if="selected_checkpoint && !selected_checkpoint.diff_available" class="ce__tag">
            该快照无 Diff
          </span>
        </div>

        <!-- 文件列表：点文件按 path 下钻 -->
        <ul class="ce__files" data-change-files>
          <li v-for="file in files" :key="`file-${file.path}`">
            <button
              type="button"
              class="ce__file"
              :class="{ 'is-active': drill_path === file.path }"
              :data-change-file="file.path"
              :title="file.path"
              @click="drill(file)"
            >
              <span class="ce__file-type" :class="`is-${file.change_type}`">
                {{ change_type_label(file.change_type) }}
              </span>
              <span class="ce__path">{{ file.path }}</span>
              <span v-if="file.binary" class="ce__tag">二进制</span>
              <span v-else class="ce__file-lines">+{{ file.additions }} −{{ file.deletions }}</span>
              <span class="ce__file-size">{{ size_text(file) }}</span>
            </button>
          </li>
        </ul>
        <p v-if="!files.length" class="ce__empty-sub">该快照没有变更文件。</p>

        <div class="ce__diff-head">
          <span class="ce__diff-title">
            {{ drill_path ? '单文件 Diff' : '聚合 Diff' }}
            <code v-if="drill_path" class="ce__diff-path">{{ drill_path }}</code>
          </span>
          <button
            v-if="drill_path"
            type="button"
            class="ce__link"
            data-change-back
            @click="back_to_all"
          >
            返回全部
          </button>
        </div>

        <p v-if="diff_truncated" class="ce__truncated" data-change-truncated>
          Diff 已按上限截断（max_chars={{ CHANGE_MAX_CHARS_DEFAULT }}），仅显示上限以内的内容。
        </p>

        <!-- 二进制：只有后端摘要（大小/hash），不渲染伪 Diff -->
        <div v-if="drilled_file?.binary" class="ce__binary" data-change-binary>
          <p class="ce__binary-title">二进制文件，仅显示摘要</p>
          <p class="ce__binary-line">{{ drilled_file.path }} · {{ size_text(drilled_file) }}</p>
          <p v-if="drilled_file.diff" class="ce__binary-line">{{ drilled_file.diff }}</p>
        </div>

        <pre v-else-if="diff_lines.length" class="ce__diff" data-change-diff><code><span
          v-for="(line, index) in diff_lines"
          :key="`diff-${index}`"
          class="ce__diff-line"
          :class="`is-${line.cls}`"
        >{{ line.text }}
</span></code></pre>
        <p v-else class="ce__empty-sub" data-change-diff-empty>该选择没有可展示的 Diff 文本。</p>
      </template>
    </div>
  </div>
</template>

<style scoped>
/* 420px 右栏内的证据段：沿用 tracker 的字号与发丝线口径 */
.ce {
  display: flex;
  flex-direction: column;
  gap: 10px;
  padding-top: 12px;
  font-size: 12px;
  color: var(--text-2, #b4b4b4);
}

.ce__hint {
  padding: 8px 0;
  color: var(--text-3, #9b9b9b);
}

.ce__meta {
  margin: 0;
  font-size: 12px;
  color: var(--text-3, #9b9b9b);
  font-variant-numeric: tabular-nums;
}

.ce__error {
  display: flex;
  flex-direction: column;
  gap: 6px;
  padding: 10px 12px;
  border: 1px solid var(--st-error-border, rgba(255, 99, 99, 0.4));
  border-radius: var(--radius-md, 8px);
  background: var(--st-error-tint, rgba(255, 99, 99, 0.08));
}
.ce__error-title {
  margin: 0;
  font-size: 12px;
  font-weight: 500;
  color: var(--st-error, #ff7b7b);
}
.ce__error-msg {
  margin: 0;
  line-height: 1.5;
  color: var(--text, #ececec);
}
.ce__error-sub {
  margin: 0;
  line-height: 1.5;
  color: var(--text-3, #9b9b9b);
}
.ce__retry {
  align-self: flex-start;
  padding: 4px 10px;
  border: 1px solid var(--border, rgba(255, 255, 255, 0.14));
  border-radius: var(--radius-sm, 6px);
  background: var(--surface-2, #2a2a2a);
  font-family: inherit;
  font-size: 12px;
  color: var(--text, #ececec);
  cursor: pointer;
}
.ce__retry:hover {
  background: var(--surface-hover, rgba(255, 255, 255, 0.1));
}

.ce__empty {
  padding: 16px 0;
}
.ce__empty-title {
  margin: 0 0 6px;
  font-size: 13px;
  color: var(--text-2, #b4b4b4);
}
.ce__empty-sub {
  margin: 0 0 4px;
  font-size: 12px;
  line-height: 1.6;
  color: var(--text-3, #9b9b9b);
}

.ce__note {
  margin: 0;
  padding: 8px 10px;
  border-left: 2px solid var(--st-warn, #e0b25a);
  border-radius: var(--radius-sm, 6px);
  background: var(--st-warn-tint, rgba(224, 178, 90, 0.1));
  line-height: 1.6;
  color: var(--text, #ececec);
}
.ce__note--sub {
  padding: 0;
  border-left: 0;
  background: transparent;
  font-size: 12px;
  color: var(--text-3, #9b9b9b);
}

/* checkpoint 列表 */
.ce__cps,
.ce__touched,
.ce__files {
  list-style: none;
  margin: 0;
  padding: 0;
  display: flex;
  flex-direction: column;
  gap: 4px;
}
.ce__cp,
.ce__file {
  display: flex;
  align-items: center;
  gap: 6px;
  width: 100%;
  padding: 6px 8px;
  border: 1px solid transparent;
  border-radius: var(--radius-sm, 6px);
  background: var(--surface-2, #2a2a2a);
  font-family: inherit;
  font-size: 12px;
  color: var(--text-2, #b4b4b4);
  text-align: left;
  cursor: pointer;
}
.ce__cp:hover,
.ce__file:hover {
  background: var(--surface-hover, rgba(255, 255, 255, 0.1));
}
.ce__cp.is-active,
.ce__file.is-active {
  border-color: var(--st-done, #5b9bff);
  background: var(--st-done-tint, rgba(91, 155, 255, 0.16));
  color: var(--text, #ececec);
}
.ce__cp-code {
  font-family: var(--font-mono, ui-monospace, SFMono-Regular, Menlo, monospace);
  color: var(--text, #ececec);
}
.ce__cp-time {
  color: var(--text-3, #9b9b9b);
  font-variant-numeric: tabular-nums;
}
.ce__cp-files,
.ce__cp-counts,
.ce__detail-lines,
.ce__file-lines {
  font-variant-numeric: tabular-nums;
  color: var(--text-3, #9b9b9b);
}
.ce__cp-status {
  margin-left: auto;
  padding: 0 5px;
  border-radius: var(--radius-pill, 999px);
  background: var(--surface-3, #303030);
  font-size: 11px;
  line-height: 15px;
  color: var(--text-3, #9b9b9b);
}

/* steps 降级列表 */
.ce__touched-row {
  display: flex;
  align-items: center;
  gap: 6px;
  padding: 6px 8px;
  border-radius: var(--radius-sm, 6px);
  background: var(--surface-2, #2a2a2a);
}
.ce__tag {
  flex: none;
  padding: 0 5px;
  border-radius: var(--radius-pill, 999px);
  background: var(--surface-3, #303030);
  font-size: 11px;
  line-height: 15px;
  color: var(--text-3, #9b9b9b);
}
.ce__tag--status {
  margin-left: auto;
}
.ce__path {
  min-width: 0;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
  font-family: var(--font-mono, ui-monospace, SFMono-Regular, Menlo, monospace);
  color: var(--text, #ececec);
}

/* snapshot 详情 */
.ce__detail-head,
.ce__diff-head {
  display: flex;
  align-items: center;
  gap: 8px;
}
.ce__detail-time {
  color: var(--text-3, #9b9b9b);
}
.ce__file-type {
  flex: none;
  padding: 0 5px;
  border-radius: var(--radius-sm, 6px);
  font-size: 11px;
  line-height: 15px;
  background: var(--surface-3, #303030);
  color: var(--text-3, #9b9b9b);
}
.ce__file-type.is-added {
  color: var(--st-done, #5b9bff);
}
.ce__file-type.is-deleted {
  color: var(--st-error, #ff7b7b);
}
.ce__file-size {
  margin-left: auto;
  flex: none;
  font-size: 11px;
  color: var(--text-3, #9b9b9b);
}

.ce__diff-head {
  justify-content: space-between;
}
.ce__diff-title {
  color: var(--text-3, #9b9b9b);
}
.ce__diff-path {
  font-family: var(--font-mono, ui-monospace, SFMono-Regular, Menlo, monospace);
  color: var(--text-2, #b4b4b4);
}
.ce__link {
  padding: 0;
  border: 0;
  background: transparent;
  font-family: inherit;
  font-size: 12px;
  color: var(--st-done, #5b9bff);
  cursor: pointer;
}

.ce__truncated {
  margin: 0;
  padding: 6px 8px;
  border-radius: var(--radius-sm, 6px);
  background: var(--st-warn-tint, rgba(224, 178, 90, 0.1));
  font-size: 11px;
  line-height: 1.5;
  color: var(--st-warn, #e0b25a);
}

/* Diff：等宽、可滚动、限高 */
.ce__diff {
  margin: 0;
  max-height: 320px;
  overflow: auto;
  padding: 8px 10px;
  border: 1px solid var(--border, rgba(255, 255, 255, 0.1));
  border-radius: var(--radius-md, 8px);
  background: var(--surface-1, #1b1b1b);
  font-family: var(--font-mono, ui-monospace, SFMono-Regular, Menlo, monospace);
  font-size: 11px;
  line-height: 1.55;
  white-space: pre;
  color: var(--text-2, #b4b4b4);
}
.ce__diff-line {
  display: block;
}
.ce__diff-line.is-add {
  color: var(--st-done, #5b9bff);
}
.ce__diff-line.is-del {
  color: var(--st-error, #ff7b7b);
}
.ce__diff-line.is-hunk {
  color: var(--st-warn, #e0b25a);
}
.ce__diff-line.is-meta {
  color: var(--text-3, #9b9b9b);
}

/* 二进制摘要：只给大小/hash 级信息，不画 Diff */
.ce__binary {
  padding: 8px 10px;
  border: 1px dashed var(--border, rgba(255, 255, 255, 0.14));
  border-radius: var(--radius-md, 8px);
}
.ce__binary-title {
  margin: 0 0 4px;
  font-size: 12px;
  color: var(--text-2, #b4b4b4);
}
.ce__binary-line {
  margin: 0;
  font-family: var(--font-mono, ui-monospace, SFMono-Regular, Menlo, monospace);
  font-size: 11px;
  line-height: 1.6;
  color: var(--text-3, #9b9b9b);
  word-break: break-all;
}
</style>