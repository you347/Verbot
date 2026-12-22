/**
 * 任务变更证据 → 助手消息产物块 / 完成摘要映射。
 *
 * 数据来源（只读既有接口，不改后端协议）：
 *   - GET /api/v1/tasks/{task_id}/changes → TaskChangesSummary（checkpoint 列表 / touched_files 降级）
 *   - GET /api/v1/tasks/{task_id}/changes/{checkpoint_id} → TaskChangeSet.files[]
 *
 * files[] 的 additions / deletions 直接映射为 ArtifactFile.added / removed；
 * 快照不可用（steps 降级）时退回 touched_files（只有路径，增删计 0，不伪造数字）。
 * tasks 级缓存避免同一任务在多条消息 / 多次挂载里重复请求。
 *
 * P1-A 补强：新增 TaskChangeOverview（保留 source / counts / files_evidence / detail_error），
 * 供任务完成摘要展示真实的新增/修改/删除统计；读取失败按真实降级，不伪装成「没有变更」。
 */
import {
  getTaskChanges,
  getTaskChangeSet,
  type ChangeCheckpoint,
  type ChangeFile,
  type ChangeReasonCode,
  type ChangeSource,
  type TouchedFile
} from '@/api/changeEvidence'
import type { ArtifactFile, DiffLine } from './types'
import { parse_unified_diff_text } from './types'

/** 完成摘要/文件审查用的单文件变更视图（snapshot 携带真实增删数，step 仅触碰事实） */
export interface TaskChangeOverviewFile {
  path: string
  change_type: 'added' | 'modified' | 'deleted' | 'touched'
  /** snapshot 为真实行数；step 触碰无内容证据时为 null（不伪造 0） */
  additions: number | null
  deletions: number | null
  tool?: string | null
  step_order?: number | null
  status?: string | null
  evidence: 'snapshot' | 'step'
  /** snapshot 文件明细：二进制/可截断 unified diff（steps 降级时为 null） */
  binary?: boolean
  diff?: string | null
  diff_truncated?: boolean
}

export interface TaskChangeCounts {
  added: number
  modified: number
  deleted: number
}

/** 任务级变更概览（P1-A 摘要 + P1-B 文件审查的共用只读投影） */
export interface TaskChangeOverview {
  available: boolean
  source: ChangeSource
  files_evidence: 'snapshot' | 'step' | 'none'
  diff_available: boolean
  snapshot_enabled: boolean
  reason_code?: ChangeReasonCode | null
  /** snapshot 详情读取失败（只保留 checkpoint 统计或触碰降级） */
  detail_error: boolean
  checkpoint_status?: 'completed' | 'partial' | null
  checkpoint_id?: string | null
  /** snapshot 时的真实文件计数；steps 降级时为 null（不能把触碰当已修改） */
  counts: TaskChangeCounts | null
  files: TaskChangeOverviewFile[]
  total: number
  truncated: boolean
}

/** ChangeFile[] → 产物行（path + 增删行数） */
export function map_change_files_to_artifacts(files: readonly ChangeFile[]): ArtifactFile[] {
  const out: ArtifactFile[] = []
  const seen = new Set<string>()
  for (const file of files ?? []) {
    const path = String(file?.path ?? '').trim()
    if (!path || seen.has(path)) continue
    seen.add(path)
    out.push({
      path,
      added: Number.isFinite(file.additions) ? Math.max(0, file.additions) : 0,
      removed: Number.isFinite(file.deletions) ? Math.max(0, file.deletions) : 0
    })
  }
  return out
}

/** ChangeFile[] → Diff 行模型（用于右侧面板 Diff 标签；无 diff 文本的文件跳过） */
export function map_change_files_to_diffs(
  files: readonly ChangeFile[]
): { path: string; language: string; lines: DiffLine[] }[] {
  const out: { path: string; language: string; lines: DiffLine[] }[] = []
  for (const file of files ?? []) {
    const path = String(file?.path ?? '').trim()
    if (!path || !file.diff) continue
    const lines = parse_unified_diff_text(file.diff)
    if (lines.length) out.push({ path, language: 'diff', lines })
  }
  return out
}

/** 最新且可用的 checkpoint（created_at 降序；接口顺序不作假设） */
function pick_latest_checkpoint(checkpoints: readonly ChangeCheckpoint[]): ChangeCheckpoint | null {
  const list = (checkpoints ?? [])
    .filter((cp) => cp && cp.checkpoint_id && cp.diff_available && !cp.reverted_at)
    .slice()
    .sort((a, b) => (Date.parse(b.created_at) || 0) - (Date.parse(a.created_at) || 0))
  return list.find((cp) => cp.file_count > 0) ?? list[0] ?? null
}

function safe_count(value: unknown): number | null {
  const num = Number(value)
  return Number.isFinite(num) && num >= 0 ? Math.trunc(num) : null
}

function normalize_counts(checkpoint: ChangeCheckpoint | null): TaskChangeCounts | null {
  const raw = checkpoint?.change_counts
  if (!raw) return null
  const added = safe_count(raw.added)
  const modified = safe_count(raw.modified)
  const deleted = safe_count(raw.deleted)
  if (added == null && modified == null && deleted == null) return null
  return { added: added ?? 0, modified: modified ?? 0, deleted: deleted ?? 0 }
}

function map_snapshot_overview_files(files: readonly ChangeFile[]): TaskChangeOverviewFile[] {
  const out: TaskChangeOverviewFile[] = []
  const by_path = new Map<string, TaskChangeOverviewFile>()
  for (const file of files ?? []) {
    const path = String(file?.path ?? '').trim()
    if (!path || by_path.has(path)) continue
    const change_type =
      file.change_type === 'added' || file.change_type === 'deleted' ? file.change_type : 'modified'
    const entry: TaskChangeOverviewFile = {
      path,
      change_type,
      additions: safe_count(file.additions) ?? 0,
      deletions: safe_count(file.deletions) ?? 0,
      evidence: 'snapshot',
      binary: Boolean(file.binary),
      diff: file.diff ?? '',
      diff_truncated: Boolean(file.diff_truncated)
    }
    by_path.set(path, entry)
    out.push(entry)
  }
  return out
}

function map_touched_overview_files(touched: readonly TouchedFile[]): TaskChangeOverviewFile[] {
  const by_path = new Map<string, TaskChangeOverviewFile>()
  for (const item of touched ?? []) {
    const path = String(item?.path ?? '').trim()
    if (!path) continue
    by_path.set(path, {
      path,
      change_type: 'touched',
      additions: null,
      deletions: null,
      tool: item.tool ?? null,
      step_order: item.step_order ?? null,
      status: item.status ?? null,
      evidence: 'step'
    })
  }
  return [...by_path.values()]
}

function empty_overview(source: ChangeSource = 'none'): TaskChangeOverview {
  return {
    available: false,
    source,
    files_evidence: 'none',
    diff_available: false,
    snapshot_enabled: false,
    reason_code: null,
    detail_error: false,
    checkpoint_status: null,
    checkpoint_id: null,
    counts: null,
    files: [],
    total: 0,
    truncated: false
  }
}

async function fetch_task_change_overview(task_id: number): Promise<TaskChangeOverview> {
  const summary = await getTaskChanges(task_id)
  if (!summary?.available) {
    return {
      ...empty_overview(summary?.source ?? 'none'),
      available: false,
      snapshot_enabled: Boolean(summary?.snapshot_enabled),
      reason_code: summary?.reason_code ?? null,
      truncated: Boolean(summary?.truncated)
    }
  }

  const latest = pick_latest_checkpoint(summary.checkpoints ?? [])
  const ordered = (summary.checkpoints ?? [])
    .filter(
      (cp) =>
        cp &&
        cp.checkpoint_id &&
        cp.diff_available &&
        !cp.reverted_at &&
        Number(cp.file_count) > 0
    )
    .slice()
    // 从旧到新合并：同一文件跨检查点多次修改时，后一次快照覆盖前一次（保留最终变更类型与 diff）
    .sort((a, b) => (Date.parse(a.created_at) || 0) - (Date.parse(b.created_at) || 0))

  let detail_error = false
  if (ordered.length) {
    const merged = new Map<string, TaskChangeOverviewFile>()
    const touched_by_path = new Map(
      map_touched_overview_files(summary.touched_files ?? []).map((t) => [t.path, t])
    )
    let any_success = false
    let truncated = Boolean(summary.truncated)
    let partial = false
    for (const cp of ordered) {
      if (cp.status === 'partial') partial = true
      try {
        const change_set = await getTaskChangeSet(task_id, cp.checkpoint_id)
        any_success = true
        if (change_set?.truncated) truncated = true
        for (const item of map_snapshot_overview_files(change_set?.files ?? [])) {
          const touched = touched_by_path.get(item.path)
          if (touched) {
            item.tool = touched.tool ?? null
            item.step_order = touched.step_order ?? null
            item.status = touched.status ?? null
          }
          merged.set(item.path, item)
        }
      } catch {
        detail_error = true
      }
    }
    if (merged.size) {
      const files = Array.from(merged.values())
      return {
        available: true,
        source: 'snapshot',
        files_evidence: 'snapshot',
        diff_available: Boolean(summary.diff_available),
        snapshot_enabled: Boolean(summary.snapshot_enabled),
        reason_code: summary.reason_code ?? null,
        detail_error,
        checkpoint_status: partial ? 'partial' : (latest?.status ?? null),
        checkpoint_id: latest?.checkpoint_id ?? null,
        counts: {
          added: files.filter((f) => f.change_type === 'added').length,
          modified: files.filter((f) => f.change_type === 'modified').length,
          deleted: files.filter((f) => f.change_type === 'deleted').length
        },
        files,
        total: files.length,
        truncated
      }
    }
    if (!any_success) detail_error = true
  }

  if (latest) {
    const counts = normalize_counts(latest)
    const touched_files = map_touched_overview_files(summary.touched_files ?? [])
    if (touched_files.length) {
      return {
        available: true,
        source: 'steps',
        files_evidence: 'step',
        diff_available: false,
        snapshot_enabled: Boolean(summary.snapshot_enabled),
        reason_code: summary.reason_code ?? null,
        detail_error,
        checkpoint_status: latest.status ?? null,
        checkpoint_id: latest.checkpoint_id,
        counts: null,
        files: touched_files,
        total: touched_files.length,
        truncated: false
      }
    }

    // 有 checkpoint（可能带计数）但详情为空/失败：保留真实计数，明确标记 detail_error
    return {
      available: true,
      source: 'snapshot',
      files_evidence: 'none',
      diff_available: false,
      snapshot_enabled: Boolean(summary.snapshot_enabled),
      reason_code: summary.reason_code ?? null,
      detail_error,
      checkpoint_status: latest.status ?? null,
      checkpoint_id: latest.checkpoint_id,
      counts,
      files: [],
      total: safe_count(latest.file_count) ?? 0,
      truncated: Boolean(summary.truncated)
    }
  }

  const touched_files = map_touched_overview_files(summary.touched_files ?? [])
  return {
    available: true,
    source: touched_files.length ? 'steps' : summary.source,
    files_evidence: touched_files.length ? 'step' : 'none',
    diff_available: false,
    snapshot_enabled: Boolean(summary.snapshot_enabled),
    reason_code: summary.reason_code ?? null,
    detail_error: false,
    checkpoint_status: null,
    checkpoint_id: null,
    counts: null,
    files: touched_files,
    total: touched_files.length,
    truncated: Boolean(summary.truncated)
  }
}

const task_changes_cache = new Map<number, Promise<TaskChangeOverview>>()

/**
 * 按 task_id 拉取并映射变更概览（带进程内缓存）。
 * 失败时清除缓存以便下次重试；调用方需自行 catch（证据不可用不影响正文渲染）。
 */
export function load_task_change_overview(task_id: number): Promise<TaskChangeOverview> {
  if (!Number.isInteger(task_id) || task_id <= 0) return Promise.resolve(empty_overview())
  const cached = task_changes_cache.get(task_id)
  if (cached) return cached
  const request = fetch_task_change_overview(task_id).catch((error: unknown) => {
    task_changes_cache.delete(task_id)
    throw error
  })
  task_changes_cache.set(task_id, request)
  return request
}

const task_artifacts_cache = new Map<number, Promise<ArtifactFile[]>>()

/**
 * 失效单个任务的变更概览缓存。
 * 终态瞬间后端任务步骤/检查点可能尚未落库，首次拉取会得到「无写工具记录」；
 * 调用方确认已有写步骤后可失效缓存重拉，避免把空结果永久缓存成「没有文件变更」。
 */
export function invalidate_task_change_overview(task_id: number): void {
  task_changes_cache.delete(task_id)
  task_artifacts_cache.delete(task_id)
}

/**
 * 按 task_id 拉取并映射文件变更（带进程内缓存）。
 * 失败时清除缓存以便下次重试；调用方需自行 catch（证据不可用不影响正文渲染）。
 */
export function load_task_change_artifacts(task_id: number): Promise<ArtifactFile[]> {
  if (!Number.isInteger(task_id) || task_id <= 0) return Promise.resolve([])
  const cached = task_artifacts_cache.get(task_id)
  if (cached) return cached
  const request = load_task_change_overview(task_id)
    .then((overview) => {
      if (!overview.available || overview.files_evidence === 'none') return []
      if (overview.files_evidence === 'snapshot') {
        return overview.files.map((file) => ({
          path: file.path,
          added: Math.max(0, file.additions ?? 0),
          removed: Math.max(0, file.deletions ?? 0)
        }))
      }
      // steps 降级：仅保留非失败触碰（与旧逻辑一致）
      return overview.files
        .filter((file) => {
          const status = String(file.status ?? '').toLowerCase()
          return status !== 'failed' && status !== 'error' && status !== 'cancelled'
        })
        .map((file) => ({ path: file.path, added: 0, removed: 0 }))
    })
    .catch((error: unknown) => {
      task_artifacts_cache.delete(task_id)
      throw error
    })
  task_artifacts_cache.set(task_id, request)
  return request
}

/** 清空任务变更映射缓存（重置会话 / 测试用） */
export function clear_task_change_artifacts_cache(): void {
  task_artifacts_cache.clear()
  task_changes_cache.clear()
}
