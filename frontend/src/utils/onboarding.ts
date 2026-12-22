/**
 * 本文件用途：P2-A 首次使用引导的本地状态与默认偏好（纯函数，可单测）。
 *
 * 只保存个人使用偏好（默认权限 / 默认模型 / 默认工作区 / 是否完成引导），
 * 不保存任何密钥；完全访问永远不会作为默认值写入或读出。
 */
import type { PermissionMode } from '@/api/task'
import type { SafePermissionMode } from '@/utils/permission'

export const ONBOARDING_KEY = 'verbot.onboarding.v1'

export interface OnboardingState {
  completed: boolean
  default_permission?: SafePermissionMode
  model_id?: number | null
  project_id?: number | null
  completed_at?: string
}

function normalize_safe_permission(value: unknown): SafePermissionMode | null {
  if (value === 'workspace_write' || value === 'auto' || value === 'read_only') return value
  return null
}

export function read_onboarding(): OnboardingState | null {
  try {
    const raw = localStorage.getItem(ONBOARDING_KEY)
    if (!raw) return null
    const parsed = JSON.parse(raw) as Partial<OnboardingState>
    if (!parsed || typeof parsed !== 'object') return null
    const permission = normalize_safe_permission(parsed.default_permission)
    return {
      completed: parsed.completed === true,
      default_permission: permission ?? undefined,
      model_id: typeof parsed.model_id === 'number' ? parsed.model_id : null,
      project_id: typeof parsed.project_id === 'number' ? parsed.project_id : null,
      completed_at: typeof parsed.completed_at === 'string' ? parsed.completed_at : undefined
    }
  } catch {
    return null
  }
}

export function is_onboarding_completed(): boolean {
  return read_onboarding()?.completed === true
}

export function save_onboarding(state: OnboardingState): void {
  try {
    // 危险权限绝不落入本地偏好
    const safe: OnboardingState = {
      completed: state.completed === true,
      default_permission: normalize_safe_permission(state.default_permission) ?? undefined,
      model_id: typeof state.model_id === 'number' ? state.model_id : null,
      project_id: typeof state.project_id === 'number' ? state.project_id : null,
      completed_at: state.completed_at
    }
    localStorage.setItem(ONBOARDING_KEY, JSON.stringify(safe))
  } catch {
    // 隐私模式：引导只在本次会话内有效
  }
}

export function complete_onboarding(
  patch: Omit<OnboardingState, 'completed' | 'completed_at'> = {}
): OnboardingState {
  const state: OnboardingState = {
    ...patch,
    completed: true,
    completed_at: new Date().toISOString()
  }
  save_onboarding(state)
  return state
}

/** 下一次新建任务的默认权限：只接受安全权限，缺省 workspace_write */
export function read_default_new_task_permission(): PermissionMode {
  return normalize_safe_permission(read_onboarding()?.default_permission) ?? 'workspace_write'
}

/** 首次只读示例任务（引导用；不可写文件） */
export const FIRST_TASK_PROMPT = '分析当前工作区并生成项目概览'
