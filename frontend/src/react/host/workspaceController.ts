/**
 * 右栏工作区命令总线。
 *
 * 背景：右栏标签壳迁到 React 后，Dashboard.vue 仍通过 ref 调用
 * `open_file / open_output / open_link …`。React 区域挂在独立的 root 里，
 * Vue 的 ref 拿不到它，于是：
 *   - React 的 WorkspaceZone 挂载时把「命令对象的取值器」登记进来；
 *   - Vue 的 WorkspaceZoneHost 用 defineExpose 转发成同名方法。
 *
 * 用取值器（而不是直接登记对象）是为了让 React 侧每次渲染都能换新闭包，
 * 同时只登记一次，避免命令调用读到首帧的旧 props。
 */
import type { OutputItem } from '@/api/resource'
import type { DiffLine } from '@/react/chat/types'

export interface TerminalResultPayload {
  command: string
  output: string
  exitCode?: number
}

export interface WorkspaceCommands {
  open_task_tab: () => void
  open_files_tab: () => void
  open_changes_tab: () => void
  open_terminal_tab: () => void
  open_sites_tab: () => void
  open_side_chat: () => void
  /** 打开规格文档；seed 会作为新建草稿的需求文本 */
  open_spec: (seed?: string) => void
  open_browser: (url?: string) => void
  open_file: (path: string, task_id?: number | null, line?: number) => void
  open_diff: (path: string, language: string, lines: DiffLine[]) => void
  open_terminal_result: (payload: TerminalResultPayload) => void
  open_output: (output: OutputItem) => void
  open_link: (url: string) => void
  open_workspace: () => void
}

let getter: (() => WorkspaceCommands | null) | null = null
/** React 区域尚未挂载时的待执行命令（窄屏抽屉首次打开的场景） */
let pending: ((commands: WorkspaceCommands) => void)[] = []

/** 登记命令取值器，返回注销函数（React 卸载时调用）。 */
export function register_workspace_commands(
  next: () => WorkspaceCommands | null
): () => void {
  getter = next
  // 抽屉/工作区首次挂载后，把等待中的命令补发一次
  const commands = workspace_commands()
  if (commands && pending.length) {
    const queue = pending
    pending = []
    for (const run of queue) run(commands)
  }
  return () => {
    if (getter === next) getter = null
  }
}

/** 取当前已挂载的右栏命令；React 区域尚未挂载时返回 null。 */
export function workspace_commands(): WorkspaceCommands | null {
  return getter?.() ?? null
}

/**
 * 执行一条右栏命令：已挂载立即执行；未挂载先排队，等 React 区域登记后补发。
 * 用于「输入条命令」这类可能发生在抽屉挂载之前的动作。
 */
export function run_workspace_command(
  run: (commands: WorkspaceCommands) => void
): void {
  const commands = workspace_commands()
  if (commands) {
    run(commands)
    return
  }
  pending.push(run)
}
