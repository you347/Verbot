/**
 * 本文件用途：任务权限语义的唯一纯函数口径（P0 权限语义收敛）。
 *
 * 规则：
 *   1. 新任务默认 workspace_write（手动审批）；
 *   2. 非危险权限 = read_only / workspace_write / auto；
 *   3. danger_full_access 永不进入队列快照、草稿持久化或自动继承，每次新任务单独确认；
 *   4. 当前任务实际权限以后端任务记录为唯一权威，前端只做只读展示。
 */
import type { PermissionMode } from '@/api/task'

/** 允许进入队列快照/草稿恢复的非危险权限 */
export type SafePermissionMode = Exclude<PermissionMode, 'danger_full_access'>

export type PermissionTone = 'default' | 'danger'

export type PermissionIcon = 'hand' | 'bot' | 'alert' | 'eye'

export interface PermissionOption {
  value: PermissionMode
  label: string
  description: string
  tone: PermissionTone
  icon: PermissionIcon
}

export const DEFAULT_NEW_TASK_PERMISSION: PermissionMode = 'workspace_write'

export const PERMISSION_MODES: readonly PermissionMode[] = [
  'read_only',
  'workspace_write',
  'auto',
  'danger_full_access'
]

export const SAFE_PERMISSION_MODES: readonly SafePermissionMode[] = [
  'read_only',
  'workspace_write',
  'auto'
]

/** 权限菜单选项（顺序与文案对齐评审图；第四项用真实支持的「只读」） */
export const PERMISSION_OPTIONS: readonly PermissionOption[] = [
  {
    value: 'workspace_write',
    label: '手动审批',
    description: '重要操作由你确认',
    tone: 'default',
    icon: 'hand'
  },
  {
    value: 'auto',
    label: '自动审批',
    description: '由 AI 审核，必要时再询问你',
    tone: 'default',
    icon: 'bot'
  },
  {
    value: 'danger_full_access',
    label: '完全访问',
    description: '不经审批，直接在本机运行',
    tone: 'danger',
    icon: 'alert'
  },
  {
    value: 'read_only',
    label: '只读',
    description: '仅阅读与分析，不修改文件或执行命令',
    tone: 'default',
    icon: 'eye'
  }
]

export function is_permission_mode(value: unknown): value is PermissionMode {
  return typeof value === 'string' && (PERMISSION_MODES as readonly string[]).includes(value)
}

export function permission_label(mode: PermissionMode | string | null | undefined): string {
  return PERMISSION_OPTIONS.find((option) => option.value === mode)?.label ?? '未知权限'
}

/** 队列/草稿只允许非危险权限；danger 或缺失一律降级为 workspace_write */
export function sanitize_queue_permission(value: unknown): SafePermissionMode {
  if (value === 'read_only' || value === 'workspace_write' || value === 'auto') return value
  return 'workspace_write'
}

export const DANGER_CONFIRM_TITLE = '开启完全访问'

export const DANGER_CONFIRM_MESSAGE =
  '完全访问允许 Agent 在本机执行读写命令，受保护路径仍会拒绝。仅对本次新任务生效，不会继承到后续任务或排队消息。确定仅对本次新任务开启？'

/**
 * 权限选择确认：只有危险权限需要当次确认；取消则保持当前值。
 * 纯函数注入 confirm，便于单测且不耦合具体弹窗实现。
 */
export async function apply_permission_choice(
  current: PermissionMode,
  next: PermissionMode,
  confirm: (message: string, title: string) => Promise<unknown>
): Promise<PermissionMode> {
  if (next === 'danger_full_access' && current !== 'danger_full_access') {
    try {
      await confirm(DANGER_CONFIRM_MESSAGE, DANGER_CONFIRM_TITLE)
    } catch {
      return current
    }
  }
  return next
}
