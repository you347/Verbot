/**
 * 本文件用途：AI 思考链可视化的数据类型定义。
 * 依据：thinking-chain-spec.md §12.2（数据结构 TypeScript）。
 * 说明：本组件当前为「纯前端表现层」——数据由外部传入（route A：先用样例数据驱动），
 *      不取数、不造真实业务数据；后端补出分层步骤数据后可零改动接入。
 */

/** 步骤语义类型（spec §6 steps[].type） */
export type ThinkingStepType =
  | 'search'
  | 'action'
  | 'subaction'
  | 'deadend'
  | 'running'
  | 'finish'

/** 节点图标类型（spec §3.2 类型 A–F） */
export type ThinkingStepIcon =
  | 'search'
  | 'dot'
  | 'hollow-dot'
  | 'check-circle'
  | 'x'
  | 'spinner'

/** 步骤状态 */
export type ThinkingStepStatus = 'pending' | 'active' | 'completed' | 'failed'

/** 文件/来源标签（spec §4.2 Pills） */
export interface StepTag {
  /** 前缀图标：ts / react / web 等 */
  icon: string
  label: string
  /** 可选自定义颜色（后端 StepTag.color 可空） */
  color?: string | null
}

/** 思考链步骤（spec §12.2 ThinkingStep） */
export interface ThinkingStep {
  id: string | number
  type: ThinkingStepType
  title: string
  subtitle?: string
  /** 该步骤调用的工具名（真实：TaskStep.tool_used；用于流式阶段标签） */
  tool_name?: string
  /** 可展开的详细内容（真实：TaskStep.output_result；思考/意图文本） */
  detail?: string
  icon: ThinkingStepIcon
  /** 已展示的标签 */
  tags?: StepTag[]
  /** 点击「+N more」后追加展示的标签（可选；未提供时按钮仅作提示） */
  extraTags?: StepTag[]
  /** 未展开标签数（「+N more」中的 N） */
  extraTagsCount?: number
  /** 子步骤（递归） */
  children?: ThinkingStep[]
  status: ThinkingStepStatus
  /** 相对起始的偏移（秒），用于潜在的时间对齐 */
  timestamp?: number
}