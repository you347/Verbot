/**
 * 本文件用途：工作区路径解析接口（`POST /api/v1/workspaces/resolve`，additive）。
 * 依据契约：contracts/openapi/java-api.yaml（工作区接口 + 工作区选择卡口径）。
 * 主要责任：
 *   1. 把「原生文件夹选择器 / 浏览器目录树 / 手动输入」拿到的路径交给后端统一校验；
 *   2. 后端负责「宿主 → 容器」映射（宿主根内 → `/workspaces/<relative>`，越界 403），
 *      前端**不自行拼接**容器路径，也不放宽 `allowed-roots`；
 *   3. `normalized_path` 为空串 = 用户未选择 → 默认工作区（首次发送消息时由后端创建）。
 * 说明：本接口只读，不建目录、不落库；错误码 40001（非法/不存在）、40301（越界）。
 */
import { http } from './request'

/** `POST /api/v1/workspaces/resolve` 请求体 */
export interface WorkspaceResolveRequest {
  /** 绝对路径；空 / 缺省 = 未选择 */
  path?: string | null
}

/** `POST /api/v1/workspaces/resolve` 响应 data */
export interface WorkspaceResolveData {
  /** 调用方传入的原值（回显） */
  input_path: string
  /** 规范化后的最终工作区（后续 workspace_path 一律传它）；空串 = 默认工作区 */
  normalized_path: string
  /** UI 展示用路径 */
  display_path: string
  /**
   * 宿主机可打开的绝对路径（容器部署经 host-root 反向映射；开发机与 normalized_path 同值）。
   * 仅用于「打开资源管理器」，不参与 Agent 路径。
   */
  host_path?: string
}

/** 解析工作区路径（只读）。空输入也允许，返回 normalized_path='' */
export function resolveWorkspace(path?: string | null): Promise<WorkspaceResolveData> {
  return http.post<WorkspaceResolveData>(
    '/api/v1/workspaces/resolve',
    { path: path ?? '' },
    // 错误提示交给调用方（越界要回退目录树并给可读提示，不能只弹一次后端文案）
    { silent: true }
  )
}

/** 默认工作区的 UI 文案（工作区 chip 与提示共用，避免两处不一致） */
export const DEFAULT_WORKSPACE_LABEL = '默认工作区（首次发送时创建）'