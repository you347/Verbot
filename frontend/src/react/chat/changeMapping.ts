/**
 * 任务变更证据 → 助手消息产物块映射。
 *
 * 数据来源（只读既有接口，不改后端协议）：
 *   - GET /api/v1/tasks/{task_id}/changes → TaskChangesSummary（checkpoint 列表 / touched_files 降级）
 *   - GET /api/v1/tasks/{task_id}/changes/{checkpoint_id} → TaskChangeSet.files[]
 *
 * files[] 的 additions / deletions 直接映射为 ArtifactFile.added / removed；
 * 快照不可用（steps 降级）时退回 touched_files（只有路径，增删计 0，不伪造数字）。
 * tasks 级缓存避免同一任务在多条消息 / 多次挂载里重复请求。
 */
import {
  getTaskChanges,
  getTaskChangeSet,
  type ChangeCheckpoint,
  type ChangeFile,
  type TouchedFile
} from '@/api/changeEvidence'
import type { ArtifactFile, DiffLine } from './types'
import { parse_unified_diff_text } from './types'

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

/** steps 降级证据 → 产物行（只有触碰事实，无增删数字） */
function map_touched_files_to_artifacts(touched: readonly TouchedFile[]): ArtifactFile[] {
  const out: ArtifactFile[] = []
  const seen = new Set<string>()
  for (const item of touched ?? []) {
    const path = String(item?.path ?? '').trim()
    if (!path || seen.has(path)) continue
    const status = String(item?.status ?? '').toLowerCase()
    if (status === 'failed' || status === 'error' || status === 'cancelled') continue
    seen.add(path)
    out.push({ path, added: 0, removed: 0 })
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

async function fetch_task_change_artifacts(task_id: number): Promise<ArtifactFile[]> {
  const summary = await getTaskChanges(task_id)
  if (!summary?.available) return []
  const checkpoint = pick_latest_checkpoint(summary.checkpoints ?? [])
  if (checkpoint) {
    try {
      const change_set = await getTaskChangeSet(task_id, checkpoint.checkpoint_id)
      const mapped = map_change_files_to_artifacts(change_set?.files ?? [])
      if (mapped.length) return mapped
    } catch {
      /* 单 checkpoint 读取失败时退回 touched_files，不阻塞消息渲染 */
    }
  }
  return map_touched_files_to_artifacts(summary.touched_files ?? [])
}

const task_artifacts_cache = new Map<number, Promise<ArtifactFile[]>>()

/**
 * 按 task_id 拉取并映射文件变更（带进程内缓存）。
 * 失败时清除缓存以便下次重试；调用方需自行 catch（证据不可用不影响正文渲染）。
 */
export function load_task_change_artifacts(task_id: number): Promise<ArtifactFile[]> {
  if (!Number.isInteger(task_id) || task_id <= 0) return Promise.resolve([])
  const cached = task_artifacts_cache.get(task_id)
  if (cached) return cached
  const request = fetch_task_change_artifacts(task_id).catch((error: unknown) => {
    task_artifacts_cache.delete(task_id)
    throw error
  })
  task_artifacts_cache.set(task_id, request)
  return request
}

/** 清空任务变更映射缓存（重置会话 / 测试用） */
export function clear_task_change_artifacts_cache(): void {
  task_artifacts_cache.clear()
}
