/**
 * 本文件用途：工作台（三栏）组件共享类型。
 * 依据契约：
 *   - contracts/openapi/java-api.yaml（TaskDetail / AgentDetail / SkillList）
 *   - contracts/ws/events.md（task_progress / conversation_message 字段）
 * 说明：字段一律 snake_case，与后端统一响应体保持一致；本文件仅声明类型，不含任何造数。
 */
import type { StepTag } from './thinkingChain.types'
import type { TaskPlanStep, TaskStepVerification } from '@/api/task'

/** Agent 绑定的 Skill 引用（java-api.yaml AgentSkillRef） */
export interface WorkbenchSkillRef {
  id: number
  skill_code: string
  name: string
}

/** 中栏任务头信息（真实来源：TaskDetail + AgentDetail） */
export interface WorkbenchTaskHeader {
  id: number
  title: string
  status: string
  /** plan=计划优先 / goal=自主完成（TaskDetail.command_mode） */
  command_mode: string
  /** 工作区路径（TaskDetail.workspace_path） */
  workspace_path: string
  /** 执行 Agent 名称 */
  agent_name: string
  /** Agent 绑定模型（AgentDetail.model_name） */
  model_name: string
  /** Agent 绑定 Skill（AgentDetail.skills） */
  skills: WorkbenchSkillRef[]
  /** 任务开始时间（TaskDetail.started_at）；用于思考链「用时」兜底 */
  started_at?: string | null
  /** 任务完成时间（TaskDetail.completed_at） */
  completed_at?: string | null
  /** 错误根因（TaskDetail.error_message；外露，不折叠） */
  error_message?: string | null
  /** 收尾结论（TaskDetail.result_summary） */
  result_summary?: string | null
  /** 重启次数（TaskDetail.retry_count；retrying 时展示「第 N 次重试中」） */
  retry_count?: number
  /** token 预算（null = 不限制） */
  token_budget?: number | null
  /** 已消耗 token（llm_usage 汇总） */
  tokens_used?: number | null
  /** 是否因预算耗尽而停止（直接读字段，不猜摘要） */
  budget_exceeded?: boolean
  /** 已确认的计划步骤（planning 时用于编辑入口判断） */
  plan_steps?: TaskPlanStep[] | null
}

/** 会话消息附件的元数据（events.md 5.3 / ConversationMetadata） */
export interface WorkbenchMessageMetadata {
  tool_name?: string
  latency_ms?: number
  [key: string]: unknown
}

/**
 * 会话消息；真实来源：
 *   - 历史：GET /api/v1/sessions/{session_id}/messages（跨 task，升序）
 *   - 实时：WS conversation_message 增量追加（stores/session.messages）
 */
export interface WorkbenchMessage {
  id: number
  task_id: number | null
  /** 会话标识（P4.5；聊天页按它过滤实时消息、按 task_id 分段渲染任务卡片） */
  session_id?: string | null
  role: string
  content: string
  created_at: string
  /** 前端渲染状态：streaming 不写入 localStorage */
  status?: 'streaming' | 'complete'
  /** 服务端单调递增序号（多端同步用，不用客户端时钟） */
  seq?: number
  /** 毫秒时间戳（仅用于展示/排序键兜底，渲染顺序以数组为准） */
  createdAt?: number
  metadata?: WorkbenchMessageMetadata
}

/**
 * 会话流里的「任务卡片」；真实来源：GET /api/v1/tasks?session_id={id}
 * 消息跨 task 合并后，每个 task 的边界渲染一张卡片（轮次标题 + 状态 + 时间）。
 */
export interface WorkbenchTaskCard {
  id: number
  session_id?: string | null
  title: string
  status: string
  /** plan=计划优先 / goal=自主完成（TaskListItem.command_mode） */
  command_mode?: string | null
  /** 输入类型：text/file/…（TaskListItem.input_type） */
  input_type?: string | null
  created_at: string
  started_at?: string | null
  completed_at?: string | null
}

/** 任务步骤（TaskDetail.steps） */
export interface WorkbenchStep {
  id: number
  step_order: number
  /** 父步骤 ID（分层/嵌套；NULL 为顶层，P2.7） */
  parent_step_id?: number | null
  description: string
  /** 步骤类型：search/action/subaction/deadend/running/finish（P2.7） */
  step_type?: string | null
  tool_used: string
  /** 步骤标签（文件/来源；P2.7） */
  tags?: StepTag[] | null
  status: string
  duration_ms: number
  /**
   * 工具输入参数（task_steps.input_params；后端已反序列化为 JSON 对象）。
   * 直接渲染，不要再 JSON.parse；null 表示该步骤不是工具调用或老数据。
   */
  input_params?: Record<string, unknown> | null
  /**
   * 工具执行结果（成功为结果摘要，被拒绝/越界/失败为原因文本）。
   * 一个字段承担两种语义，按 status 决定标签写「结果」还是「错误」。
   */
  output_result?: string | null
  /** 写后校验（R-11；TaskStep.verification 透传；事件未加载时的真实兜底） */
  verification?: TaskStepVerification | null
}

/** 右栏「任务追踪」每行：Agent 名称 + 状态 + 当前任务 + 进度 */
export interface WorkbenchTrackerRow {
  agent_id: number
  name: string
  status: string
  task_id: number | null
  task_title: string
  /** 0-100 */
  progress: number
}

/** 四象限记忆（2×2）；count 为 null 表示当前契约未提供接口（占位，不造数） */
export interface WorkbenchMemoryQuadrant {
  key: string
  name: string
  desc: string
  count: number | null
}