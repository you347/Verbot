/**
 * 右栏工作区（React 区域）。
 *
 * 浏览器式标签容器，与迁移前 RightWorkspace.vue 行为一一对应：
 *   - 9 类标签：任务摘要 / 文件浏览 / 文件预览 / 产出预览 / 内嵌浏览器 / 侧边对话 /
 *     代码变更 / 终端 / 部署站点；
 *   - 标签可新增、关闭、关闭其他、关闭全部，右键可「在外部打开」；
 *   - 空态展示「从这里开始」的 7 个入口；
 *   - 标签内容全部挂载、只切显隐（保留终端与对话的实时状态，不做条件渲染）。
 *
 * 边界：浏览器、终端、站点、文件、产出、变更、任务追踪都已是 React 原生实现；
 * 仅代码文件预览（WorkspaceFileView）暂经 VueIsland 嵌回（含 Office / PDF / 图片多种分支）。
 * 数据真实性：所有路径、产出、站点与外部窗口都走既有真实接口，失败原因原样外露。
 */
import {
  useEffect,
  useReducer,
  useRef,
  useState,
  type KeyboardEvent as ReactKeyboardEvent,
  type MouseEvent as ReactMouseEvent,
  type PointerEvent as ReactPointerEvent,
} from "react";
import { createPortal } from "react-dom";
import {
  ExternalLink,
  FileText,
  FolderOpen,
  GitCompare,
  Globe,
  MessageSquare,
  PanelRight,
  PanelRightClose,
  Plus,
  Rocket,
  Terminal,
  type LucideIcon,
} from "lucide-react";
import { motion, useReducedMotion } from "motion/react";
import { ElMessage } from "@/ui/message";
import { cn } from "@beui/lib/utils";
import VueIsland from "@/react/host/VueIsland";
import TaskTrackerZone from "@/react/tracker/TaskTrackerZone";
import BrowserZone from "@/react/zones/BrowserZone";
import ChangesZone from "@/react/zones/ChangesZone";
import DeploySitesZone from "@/react/zones/DeploySitesZone";
import FilesZone from "@/react/zones/FilesZone";
import WorkspaceFileTree from "@/react/zones/WorkspaceFileTree";
import OutputZone from "@/react/zones/OutputZone";
import SideChatZone from "@/react/zones/SideChatZone";
import SpecZone from "@/react/zones/SpecZone";
import TerminalZone from "@/react/zones/TerminalZone";
import DiffView from "@/react/beui-host/adapters/DiffView";
import TerminalResult from "@/react/beui-host/adapters/TerminalResult";
import type { DiffLine } from "@/react/chat/types";
import {
  register_workspace_commands,
  type WorkspaceCommands,
} from "@/react/host/workspaceController";
import { downloadWorkspaceFile, file_basename } from "@/api/workspaceFile";
import { resolveWorkspace } from "@/api/workspace";
import {
  desktop_open_in_explorer,
  desktop_open_preview_window,
  is_desktop,
} from "@/api/desktop";
import {
  download_blob,
  download_error_message,
  save_blob,
  type OutputItem,
} from "@/api/resource";
import type {
  WorkbenchMessage,
  WorkbenchStep,
  WorkbenchTaskHeader,
} from "@/components/workbench/types";

/* ------------------------------ 标签模型 ------------------------------ */

export type TabKind =
  | "task"
  | "files"
  | "file"
  | "output"
  | "browser"
  | "sidechat"
  | "spec"
  | "changes"
  | "terminal"
  | "terminal-result"
  | "diff"
  | "sites";

export interface TerminalResultPayload {
  command: string;
  output: string;
  exitCode?: number;
}

interface WorkspaceTab {
  id: string;
  kind: TabKind;
  title: string;
  closable: boolean;
  file_task_id?: number;
  file_path?: string;
  /** 文件预览定位行（1-based） */
  file_line?: number;
  browser_url?: string;
  output?: OutputItem;
  /** 对话终端块在右侧面板的独立展示（命令 + 输出 + 退出码） */
  terminal_result?: TerminalResultPayload;
  /** 对话 Diff 块在右侧面板的独立展示 */
  diff_path?: string;
  diff_language?: string;
  diff_lines?: DiffLine[];
}

interface WorkspaceState {
  tabs: WorkspaceTab[];
  active_id: string;
}

type WorkspaceAction =
  | { type: "add"; tab: WorkspaceTab; activate: boolean }
  | { type: "activate"; id: string }
  | { type: "close"; id: string }
  | { type: "close_others"; id: string }
  | { type: "close_all" }
  | { type: "sync_task"; has_task: boolean };

const TASK_TAB: WorkspaceTab = {
  id: "task",
  kind: "task",
  title: "任务摘要",
  closable: true,
};

/** 关闭单个标签并给出相邻回退，与原实现的 index / index-1 规则一致。 */
function close_tab_in(state: WorkspaceState, id: string): WorkspaceState {
  const index = state.tabs.findIndex((tab) => tab.id === id);
  if (index < 0) return state;
  const tabs = state.tabs.filter((_, i) => i !== index);
  if (state.active_id !== id) return { ...state, tabs };
  const fallback = state.tabs[index + 1] ?? state.tabs[index - 1] ?? null;
  return { tabs, active_id: fallback?.id ?? "" };
}

function workspace_reducer(state: WorkspaceState, action: WorkspaceAction): WorkspaceState {
  switch (action.type) {
    case "add": {
      if (state.tabs.some((tab) => tab.id === action.tab.id)) {
        // 同一资源重复打开：复用标签，同时更新定位行等最新载荷
        return {
          ...state,
          tabs: state.tabs.map((tab) =>
            tab.id === action.tab.id ? { ...tab, ...action.tab } : tab
          ),
          active_id: action.activate ? action.tab.id : state.active_id,
        };
      }
      return {
        tabs: [...state.tabs, action.tab],
        active_id: action.activate ? action.tab.id : state.active_id,
      };
    }
    case "activate":
      return state.active_id === action.id ? state : { ...state, active_id: action.id };
    case "close":
      return close_tab_in(state, action.id);
    case "close_others": {
      if (!state.tabs.some((tab) => tab.id === action.id)) return state;
      return { tabs: state.tabs.filter((tab) => tab.id === action.id), active_id: action.id };
    }
    case "close_all":
      return state.tabs.length ? { tabs: [], active_id: "" } : state;
    case "sync_task": {
      const exists = state.tabs.some((tab) => tab.kind === "task");
      if (action.has_task) {
        if (exists) return state;
        return { tabs: [...state.tabs, TASK_TAB], active_id: TASK_TAB.id };
      }
      return exists ? close_tab_in(state, TASK_TAB.id) : state;
    }
    default:
      return state;
  }
}

function initial_state(task: WorkbenchTaskHeader | null): WorkspaceState {
  if (task?.id == null) return { tabs: [], active_id: "" };
  return { tabs: [TASK_TAB], active_id: TASK_TAB.id };
}

/* ------------------------------ 面板加载器 ------------------------------ */
/** 必须是稳定引用，否则 VueIsland 会重复 import / 重建 app */

const load_file_view = () => import("@/components/workbench/WorkspaceFileView.vue");

/* ------------------------------ 文件预览 + 文件树 ------------------------------ */

/** 文件预览右侧的文件树面板：可收起，收起后留一个悬浮展开按钮 */
function FileTreePanel({
  task_id,
  active_path,
  onOpenFile,
}: {
  task_id: number;
  active_path: string;
  onOpenFile: (path: string) => void;
}) {
  const [open, set_open] = useState(true);

  if (!open) {
    return (
      <button
        type="button"
        aria-label="展开文件树"
        title="展开文件树"
        onClick={() => set_open(true)}
        className="absolute right-2 top-2 z-10 grid size-8 place-items-center rounded-full border border-vb-border bg-vb-surface-2 text-vb-text-3 transition-colors hover:text-vb-text"
      >
        <PanelRight size={15} />
      </button>
    );
  }

  return (
    <aside className="flex w-[232px] shrink-0 flex-col border-l border-vb-border bg-vb-bg">
      <div className="flex h-9 shrink-0 items-center justify-between border-b border-vb-border pl-2.5 pr-1.5">
        <span className="text-[12px] font-medium text-vb-text-3">文件树</span>
        <button
          type="button"
          aria-label="收起文件树"
          title="收起文件树"
          onClick={() => set_open(false)}
          className="grid size-8 place-items-center rounded-full text-vb-text-3 transition-colors hover:bg-vb-surface-hover hover:text-vb-text"
        >
          <PanelRightClose size={15} />
        </button>
      </div>
      <WorkspaceFileTree task_id={task_id} active_path={active_path} onOpenFile={onOpenFile} />
    </aside>
  );
}

/* ------------------------------ Props ------------------------------ */

export interface WorkspaceZoneProps {
  task?: WorkbenchTaskHeader | null;
  steps?: WorkbenchStep[];
  outputs?: OutputItem[];
  outputs_error?: string;
  stop_phase?: "idle" | "requested" | "stopped" | "failed";
  can_stop?: boolean;
  can_retry?: boolean;
  loading?: boolean;
  messages?: WorkbenchMessage[];
  agent_id?: number | null;
  workspace_path?: string;
  /** 窄屏抽屉形态：宽度 100%、无左边框 */
  overlay?: boolean;
  /** 是否展开；收起时宽度弹回 0（内容保留，重新打开不丢标签状态） */
  visible?: boolean;
  onStop?: () => void;
  onRetry?: () => void;
  onEdit_plan?: () => void;
  onPreview?: (output: OutputItem) => void;
  onClose?: () => void;
  onOpenInsights?: () => void;
  /** 规格面板「用规格创建任务」：把结构化提示词交回父级填进输入条 */
  onUseSpec?: (text: string) => void;
}

interface StartItem {
  key: string;
  label: string;
  icon: LucideIcon;
  run: () => void;
}

export default function WorkspaceZone({
  task = null,
  steps = [],
  outputs = [],
  outputs_error = "",
  stop_phase = "idle",
  can_stop = false,
  can_retry = false,
  loading = false,
  messages = [],
  agent_id = null,
  workspace_path = "",
  overlay = false,
  visible = true,
  onStop,
  onRetry,
  onEdit_plan,
  onPreview,
  onClose,
  onOpenInsights,
  onUseSpec,
}: WorkspaceZoneProps) {
  const [state, dispatch] = useReducer(workspace_reducer, task, initial_state);
  const [menu_open, set_menu_open] = useState(false);
  const [ctx, set_ctx] = useState<{ x: number; y: number; tab_id: string } | null>(null);
  const ctx_menu_ref = useRef<HTMLDivElement | null>(null);
  const long_press_timer = useRef<number | null>(null);
  const suppress_tab_click = useRef(false);
  const [spec_seed, set_spec_seed] = useState("");
  const reduce_motion = useReducedMotion();
  const [panel_width, set_panel_width] = useState(() => {
    try {
      const saved = Number(localStorage.getItem("verbot.workspace.width"));
      if (Number.isFinite(saved) && saved >= 320 && saved <= 760) return saved;
    } catch {
      /* ignore */
    }
    return 420;
  });
  const [resizing, set_resizing] = useState(false);

  // 拖拽左边缘调宽（320–760px），窄屏 overlay 时不参与
  function start_resize(event: ReactPointerEvent<HTMLDivElement>): void {
    if (overlay) return;
    event.preventDefault();
    event.stopPropagation();
    const start_x = event.clientX;
    const start_width = panel_width;
    let latest_width = start_width;
    set_resizing(true);
    const on_move = (move: PointerEvent): void => {
      const next = Math.min(760, Math.max(320, start_width + (start_x - move.clientX)));
      latest_width = next;
      set_panel_width(next);
    };
    const on_up = (): void => {
      set_resizing(false);
      window.removeEventListener("pointermove", on_move);
      window.removeEventListener("pointerup", on_up);
      window.removeEventListener("pointercancel", on_up);
      try {
        localStorage.setItem("verbot.workspace.width", String(latest_width));
      } catch {
        /* ignore */
      }
    };
    window.addEventListener("pointermove", on_move);
    window.addEventListener("pointerup", on_up);
    window.addEventListener("pointercancel", on_up);
  }

  // 展开：带轻微过冲的弹簧（Q弹）；收起：短促缓出，避免宽度回弹产生抖动
  const width_transition = reduce_motion || resizing
    ? { duration: 0 }
    : visible
      ? { type: "spring" as const, stiffness: 340, damping: 26, mass: 0.9 }
      : { duration: 0.22, ease: [0.4, 0, 0.2, 1] as const };
  const content_transition = reduce_motion
    ? { duration: 0 }
    : { type: "spring" as const, stiffness: 420, damping: 32, mass: 0.8 };

  const task_id = task?.id ?? null;

  // 任务出现 → 自动开任务摘要；回到空态 → 关掉任务摘要，恢复「从这里开始」
  useEffect(() => {
    dispatch({ type: "sync_task", has_task: task_id != null });
  }, [task_id]);

  /* ------------------------------ 打开入口 ------------------------------ */

  function add_tab(tab: WorkspaceTab, activate = true): void {
    dispatch({ type: "add", tab, activate });
  }

  function close_tab(id: string): void {
    dispatch({ type: "close", id });
  }

  function close_others(id: string): void {
    dispatch({ type: "close_others", id });
  }

  function close_all(): void {
    dispatch({ type: "close_all" });
  }

  function activate(id: string): void {
    dispatch({ type: "activate", id });
  }

  function open_task_tab(): void {
    if (!task) {
      ElMessage.info("选择或创建一个任务后再打开任务摘要");
      return;
    }
    add_tab(TASK_TAB);
  }

  function open_files_tab(): void {
    if (!task) {
      ElMessage.info("选择或创建一个任务后再浏览工作区文件");
      return;
    }
    add_tab({
      id: "files",
      kind: "files",
      title: "文件",
      closable: true,
      file_task_id: task.id,
    });
  }

  function open_changes_tab(): void {
    if (!task) {
      ElMessage.info("选择或创建一个任务后再查看代码变更");
      return;
    }
    add_tab({ id: "changes", kind: "changes", title: "代码变更", closable: true });
  }

  function open_terminal_tab(): void {
    if (!task) {
      ElMessage.info("选择或创建一个任务后再打开终端");
      return;
    }
    add_tab({ id: "terminal", kind: "terminal", title: "终端", closable: true });
  }

  function open_sites_tab(): void {
    if (!task) {
      ElMessage.info("选择或创建一个任务后再部署站点");
      return;
    }
    add_tab({ id: "sites", kind: "sites", title: "部署站点", closable: true });
  }

  function open_side_chat(): void {
    add_tab({ id: "sidechat", kind: "sidechat", title: "侧边对话", closable: true });
  }

  /** 打开规格文档；带种子文本时由 SpecZone 新建一份草稿并把文本放进「需求」 */
  function open_spec(seed?: string): void {
    if (seed) set_spec_seed(seed);
    add_tab({ id: "spec", kind: "spec", title: "规格文档", closable: true });
  }

  function open_browser(url?: string): void {
    if (url) {
      add_tab({
        id: `browser:${url}`,
        kind: "browser",
        title: "浏览器",
        closable: true,
        browser_url: url,
      });
      return;
    }
    add_tab({ id: "browser:new", kind: "browser", title: "浏览器", closable: true });
  }

  function open_file(
    path: string,
    target_task_id: number | null = task?.id ?? null,
    line?: number,
  ): void {
    if (target_task_id == null) {
      ElMessage.info("请先选择任务");
      return;
    }
    add_tab({
      id: `file:${target_task_id}:${path}`,
      kind: "file",
      title: file_basename(path),
      closable: true,
      file_task_id: target_task_id,
      file_path: path,
      file_line: typeof line === "number" && line > 0 ? line : undefined,
    });
  }

  function open_diff(
    path: string,
    language: string,
    lines: DiffLine[],
  ): void {
    add_tab({
      id: `diff:${path}`,
      kind: "diff",
      title: `Diff · ${file_basename(path)}`,
      closable: true,
      diff_path: path,
      diff_language: language,
      diff_lines: lines,
    });
  }

  function open_terminal_result(payload: TerminalResultPayload): void {
    const title = payload.command.trim().split(/\s+/)[0] || "终端";
    add_tab({
      id: `terminal-result:${payload.command}`,
      kind: "terminal-result",
      title: `终端 · ${title}`,
      closable: true,
      terminal_result: payload,
    });
  }

  function open_output(output: OutputItem): void {
    add_tab({
      id: `output:${output.id}`,
      kind: "output",
      title: output.file_name || `产出 #${output.id}`,
      closable: true,
      output,
    });
  }

  /** 会话文字里的链接：http(s) → 浏览器标签；路径 → 工作区文件标签 */
  function open_link(raw: string): void {
    const text = (raw || "").trim();
    if (!text) return;
    if (/^https?:\/\//i.test(text)) {
      open_browser(text);
      return;
    }
    const workspace = workspace_path || task?.workspace_path || "";
    let path = text.replace(/\\/g, "/");
    if (workspace) {
      const normalized_workspace = workspace.replace(/\\/g, "/").replace(/\/$/, "");
      if (path.startsWith(normalized_workspace + "/")) {
        path = path.slice(normalized_workspace.length + 1);
      }
    }
    while (path.startsWith("./")) path = path.slice(2);
    let line: number | undefined;
    const line_match = path.match(/:(\d+)(?::\d+)?$/);
    if (line_match) {
      line = Number(line_match[1]);
      path = path.slice(0, line_match.index);
    }
    if (path.startsWith("/")) {
      ElMessage.warning("该文件不在当前工作区内");
      return;
    }
    open_file(path, task?.id ?? null, line);
  }

  /* ------------------------------ 工作区 / 外部打开 ------------------------------ */

  async function host_path(): Promise<string> {
    const workspace = task?.workspace_path || workspace_path;
    if (!workspace) return "";
    try {
      const resolved = await resolveWorkspace(workspace);
      return resolved.host_path || resolved.normalized_path || workspace;
    } catch {
      return workspace;
    }
  }

  async function on_open_workspace(): Promise<void> {
    const path = await host_path();
    if (!path) {
      ElMessage.info("当前任务没有工作区路径");
      return;
    }
    if (is_desktop()) {
      const result = await desktop_open_in_explorer(path);
      if (result.ok) {
        ElMessage.success("已在资源管理器打开工作区");
      } else {
        ElMessage.error(result.error || "打开资源管理器失败");
      }
      return;
    }
    try {
      await navigator.clipboard.writeText(path);
      ElMessage.success(`浏览器模式无法打开资源管理器，路径已复制：${path}`);
    } catch {
      ElMessage.info(`工作区路径：${path}`);
    }
  }

  function origin(): string {
    return window.location.origin;
  }

  async function open_external(tab: WorkspaceTab): Promise<void> {
    set_menu_open(false);
    set_ctx(null);
    let url: string;
    if (tab.kind === "browser" && tab.browser_url) {
      url = tab.browser_url;
    } else if (tab.kind === "file" && tab.file_task_id != null && tab.file_path) {
      const query = new URLSearchParams({
        type: "file",
        task_id: String(tab.file_task_id),
        path: tab.file_path,
      });
      url = `${origin()}/preview?${query.toString()}`;
    } else if (tab.kind === "output" && tab.output) {
      const query = new URLSearchParams({
        type: "output",
        output_id: String(tab.output.id),
        file_name: tab.output.file_name || "",
        file_type: tab.output.file_type || "",
      });
      url = `${origin()}/preview?${query.toString()}`;
    } else {
      ElMessage.info("该标签没有可外部打开的地址");
      return;
    }
    await open_external_url(url, tab.title || "Verbot 预览");
  }

  async function open_external_url(url: string, title = "Verbot 预览"): Promise<void> {
    if (!is_desktop() && /^https?:\/\//i.test(url)) {
      const opened = window.open(url, "_blank", "noopener,noreferrer");
      if (!opened) ElMessage.warning("浏览器拦截了新标签，请允许弹出窗口");
      return;
    }
    const result = await desktop_open_preview_window(url, title);
    if (!result.ok) {
      ElMessage.error(result.error || "打开外部窗口失败");
    }
  }

  async function download_file(tab: WorkspaceTab): Promise<void> {
    if (tab.file_task_id == null || !tab.file_path) return;
    try {
      const blob = await downloadWorkspaceFile(tab.file_task_id, tab.file_path, true);
      save_blob(blob, file_basename(tab.file_path));
    } catch (e) {
      ElMessage.error(download_error_message(e));
    }
  }

  async function download_output(tab: WorkspaceTab): Promise<void> {
    if (!tab.output) return;
    try {
      const blob = await download_blob(tab.output);
      save_blob(blob, tab.output.file_name);
    } catch (e) {
      ElMessage.error(download_error_message(e));
    }
  }

  /* ------------------------------ 右键菜单 ------------------------------ */

  const ctx_tab = ctx ? (state.tabs.find((tab) => tab.id === ctx.tab_id) ?? null) : null;
  const ctx_can_external = ctx_tab
    ? ["browser", "file", "output"].includes(ctx_tab.kind)
    : false;

  function open_context(tab: WorkspaceTab, x: number, y: number): void {
    set_menu_open(false);
    set_ctx({ x, y, tab_id: tab.id });
  }

  function on_context(event: ReactMouseEvent, tab: WorkspaceTab): void {
    event.preventDefault();
    open_context(tab, event.clientX, event.clientY);
  }

  /** Shift+F10 / ContextMenu 键：键盘打开标签右键菜单 */
  function on_ctx_keydown(event: ReactKeyboardEvent<HTMLDivElement>): void {
    const menu = ctx_menu_ref.current;
    if (!menu) return;
    const items = Array.from(
      menu.querySelectorAll<HTMLElement>('[role="menuitem"]'),
    ).filter((item) => !item.hasAttribute("disabled"));
    if (!items.length) return;
    const active = document.activeElement as HTMLElement | null;
    const index = items.indexOf(active as HTMLElement);
    if (event.key === "Escape") {
      event.preventDefault();
      const tab_id = ctx?.tab_id;
      set_ctx(null);
      if (tab_id) {
        requestAnimationFrame(() => {
          document
            .querySelector<HTMLElement>(`[data-workspace-tab="${tab_id}"]`)
            ?.focus();
        });
      }
      return;
    }
    if (event.key === "ArrowDown") {
      event.preventDefault();
      items[(index + 1) % items.length]?.focus();
    } else if (event.key === "ArrowUp") {
      event.preventDefault();
      items[(index - 1 + items.length) % items.length]?.focus();
    } else if (event.key === "Home") {
      event.preventDefault();
      items[0]?.focus();
    } else if (event.key === "End") {
      event.preventDefault();
      items[items.length - 1]?.focus();
    }
  }

  /** 触屏长按标签：打开同一套右键菜单（鼠标不触发） */
  function on_tab_pointer_down(
    event: ReactPointerEvent<HTMLButtonElement>,
    tab: WorkspaceTab,
  ): void {
    if (event.pointerType === "mouse") return;
    if (long_press_timer.current != null) window.clearTimeout(long_press_timer.current);
    long_press_timer.current = window.setTimeout(() => {
      long_press_timer.current = null;
      suppress_tab_click.current = true;
      // 长按后抬手会补一个 click；压制它，避免刚打开的菜单被全局 click 立即关掉
      window.setTimeout(() => {
        suppress_tab_click.current = false;
      }, 1000);
      open_context(tab, event.clientX, event.clientY);
    }, 500);
  }

  function on_tab_pointer_end(): void {
    if (long_press_timer.current != null) {
      window.clearTimeout(long_press_timer.current);
      long_press_timer.current = null;
    }
  }

  function on_tab_click(event: ReactMouseEvent<HTMLButtonElement>, tab: WorkspaceTab): void {
    if (suppress_tab_click.current) {
      suppress_tab_click.current = false;
      event.preventDefault();
      event.stopPropagation();
      return;
    }
    activate(tab.id);
  }

  useEffect(() => {
    if (!ctx) return;
    const id = window.setTimeout(() => {
      ctx_menu_ref.current
        ?.querySelector<HTMLElement>('[role="menuitem"]')
        ?.focus();
    }, 0);
    return () => window.clearTimeout(id);
  }, [ctx]);

  useEffect(
    () => () => {
      if (long_press_timer.current != null) window.clearTimeout(long_press_timer.current);
    },
    [],
  );

  /* ------------------------------ 键盘漫游 ------------------------------ */
  /** ←/→ 循环、Home/End 首尾：切换激活并把焦点交给目标 tab（按 data-workspace-tab 查询） */
  function on_tab_keydown(
    event: ReactKeyboardEvent<HTMLButtonElement>,
    index: number,
  ): void {
    if ((event.key === "F10" && event.shiftKey) || event.key === "ContextMenu") {
      event.preventDefault();
      const tab = state.tabs[index];
      if (tab) {
        const rect = event.currentTarget.getBoundingClientRect();
        open_context(tab, rect.left + rect.width / 2, rect.bottom);
      }
      return;
    }
    const count = state.tabs.length;
    if (!count) return;
    let next: number;
    if (event.key === "ArrowLeft") next = (index - 1 + count) % count;
    else if (event.key === "ArrowRight") next = (index + 1) % count;
    else if (event.key === "Home") next = 0;
    else if (event.key === "End") next = count - 1;
    else return;
    event.preventDefault();
    const target = state.tabs[next];
    if (!target) return;
    activate(target.id);
    event.currentTarget
      .closest('[role="tablist"]')
      ?.querySelector<HTMLElement>(`[data-workspace-tab="${target.id}"]`)
      ?.focus();
  }

  /* ------------------------------ 命令总线 ------------------------------ */

  const commands_ref = useRef<WorkspaceCommands | null>(null);
  commands_ref.current = {
    open_task_tab,
    open_files_tab,
    open_changes_tab,
    open_terminal_tab,
    open_sites_tab,
    open_side_chat,
    open_spec,
    open_browser,
    open_file,
    open_diff,
    open_terminal_result,
    open_output,
    open_link,
    open_workspace: () => void on_open_workspace(),
  };

  useEffect(() => register_workspace_commands(() => commands_ref.current), []);

  /* ------------------------------ 全局点击 ------------------------------ */

  useEffect(() => {
    const on_global_click = (event: MouseEvent): void => {
      const target = event.target as HTMLElement | null;
      if (menu_open && !target?.closest("[data-ws-menu]")) set_menu_open(false);
      if (ctx) set_ctx(null);
    };
    window.addEventListener("click", on_global_click);
    return () => window.removeEventListener("click", on_global_click);
  }, [menu_open, ctx]);

  /* ------------------------------ 渲染 ------------------------------ */

  const start_items: StartItem[] = [
    { key: "task", label: "任务摘要", icon: FileText, run: open_task_tab },
    { key: "files", label: "文件", icon: FolderOpen, run: open_files_tab },
    { key: "browser", label: "浏览器", icon: Globe, run: () => open_browser() },
    { key: "sidechat", label: "侧边对话", icon: MessageSquare, run: open_side_chat },
    { key: "changes", label: "代码变更", icon: GitCompare, run: open_changes_tab },
    { key: "terminal", label: "终端", icon: Terminal, run: open_terminal_tab },
    { key: "sites", label: "部署站点", icon: Rocket, run: open_sites_tab },
  ];

  function render_pane(tab: WorkspaceTab) {
    if (tab.kind === "task") {
      return (
        <TaskTrackerZone
          embedded
          task={task}
          steps={steps}
          outputs={outputs}
          outputs_error={outputs_error}
          stop_phase={stop_phase}
          can_stop={can_stop}
          can_retry={can_retry}
          loading={loading}
          messages={messages}
          onStop={() => onStop?.()}
          onRetry={() => onRetry?.()}
          onEdit_plan={() => onEdit_plan?.()}
          onPreview={(output) => {
            if (onPreview) onPreview(output);
            else open_output(output);
          }}
        />
      );
    }
    if (tab.kind === "files" && tab.file_task_id != null) {
      return (
        <FilesZone
          task_id={tab.file_task_id}
          onOpenFile={(path) => open_file(path, tab.file_task_id)}
          onOpenWorkspace={() => void on_open_workspace()}
        />
      );
    }
    if (tab.kind === "file" && tab.file_task_id != null && tab.file_path) {
      const file_task_id = tab.file_task_id;
      const file_path = tab.file_path;
      return (
        <div className="relative flex min-h-0 flex-1">
          <div className="min-w-0 flex-1">
            <VueIsland
              component={load_file_view}
              props={{ task_id: file_task_id, path: file_path, line: tab.file_line }}
              on={{ onDownload: () => void download_file(tab) }}
            />
          </div>
          <FileTreePanel
            task_id={file_task_id}
            active_path={file_path}
            onOpenFile={(path) => open_file(path, file_task_id)}
          />
        </div>
      );
    }
    if (tab.kind === "output" && tab.output) {
      return (
        <OutputZone
          output={tab.output}
          onDownload={(output) => void download_output({ ...tab, output })}
        />
      );
    }
    if (tab.kind === "browser") {
      return (
        <BrowserZone
          initial_url={tab.browser_url ?? ""}
          onExternalOpen={(url) => void open_external({ ...tab, browser_url: url })}
        />
      );
    }
    if (tab.kind === "sidechat") {
      return (
        <SideChatZone
          agent_id={agent_id}
          workspace_path={workspace_path || task?.workspace_path || ""}
        />
      );
    }
    if (tab.kind === "spec") {
      return (
        <SpecZone
          seed={spec_seed}
          onConsumeSeed={() => set_spec_seed("")}
          onUseSpec={(text) => onUseSpec?.(text)}
        />
      );
    }
    if (tab.kind === "changes" && task) {
      return (
        <div className="min-h-0 flex-1 overflow-y-auto px-2.5">
          <ChangesZone task_id={task.id} />
        </div>
      );
    }
    if (tab.kind === "terminal" && task) {
      return <TerminalZone task_id={task.id} />;
    }
    if (tab.kind === "terminal-result" && tab.terminal_result) {
      return (
        <div className="min-h-0 flex-1 overflow-y-auto p-3">
          <TerminalResult
            command={tab.terminal_result.command}
            stdout={tab.terminal_result.output}
            exit_code={tab.terminal_result.exitCode ?? null}
          />
        </div>
      );
    }
    if (tab.kind === "diff" && tab.diff_lines) {
      return (
        <div className="min-h-0 flex-1 overflow-y-auto p-3">
          <DiffView
            file={tab.diff_path ?? ""}
            rows={tab.diff_lines.map((line) => ({
              kind: line.type === "add" ? "add" : line.type === "del" ? "del" : "same",
              left_no: line.oldLine ?? null,
              right_no: line.newLine ?? null,
              text: line.content,
            }))}
          />
        </div>
      );
    }
    if (tab.kind === "sites" && task) {
      return (
        <DeploySitesZone
          task_id={task.id}
          task_title={task.title}
          onOpenSite={(url) => open_browser(url)}
          onExternalOpen={(url) => void open_external_url(url, "站点预览")}
        />
      );
    }
    return null;
  }

  return (
    <motion.aside
      initial={false}
      animate={{
        width: overlay ? "100%" : visible ? panel_width : 0,
        borderLeftWidth: overlay || !visible ? 0 : 1,
      }}
      transition={width_transition}
      aria-hidden={!visible}
      inert={!visible ? true : undefined}
      className={cn(
        "relative flex min-h-0 flex-none flex-col overflow-hidden border-l border-vb-border bg-vb-bg",
        overlay && "h-full w-full",
      )}
    >
      {!overlay && visible ? (
        <div
          role="separator"
          aria-orientation="vertical"
          aria-label="拖动调整右侧面板宽度"
          title="拖动调整宽度（320–760px）"
          onPointerDown={start_resize}
          className="absolute inset-y-0 left-0 z-20 w-1.5 cursor-col-resize bg-transparent transition-colors hover:bg-vb-accent/40"
        />
      ) : null}
      <motion.div
        initial={false}
        animate={{ x: visible ? 0 : 32, opacity: visible ? 1 : 0 }}
        transition={content_transition}
        style={{ width: overlay ? "100%" : `${panel_width}px` }}
        className={cn(
          "flex h-full min-h-0 flex-none flex-col",
        )}
      >
      <div className="flex h-[var(--topbar-h,52px)] shrink-0 items-center gap-1.5 border-b border-vb-border py-0 pl-2.5 pr-2">
        <div
          role="tablist"
          aria-label="右侧栏标签"
          className="flex min-w-0 flex-1 items-center gap-1 overflow-x-auto [scrollbar-width:none] [&::-webkit-scrollbar]:hidden"
        >
          {state.tabs.map((tab, index) => {
            const active = tab.id === state.active_id;
            return (
              <div
                key={tab.id}
                role="presentation"
                className="group relative flex shrink-0 items-center"
              >
                <button
                  type="button"
                  role="tab"
                  id={`workspace-tab-${tab.id}`}
                  aria-selected={active}
                  aria-controls={`workspace-panel-${tab.id}`}
                  data-workspace-tab={tab.id}
                  tabIndex={active ? 0 : -1}
                  title={tab.title}
                  onClick={(event) => on_tab_click(event, tab)}
                  onContextMenu={(event) => on_context(event, tab)}
                  onKeyDown={(event) => on_tab_keydown(event, index)}
                  onPointerDown={(event) => on_tab_pointer_down(event, tab)}
                  onPointerUp={on_tab_pointer_end}
                  onPointerCancel={on_tab_pointer_end}
                  onPointerLeave={on_tab_pointer_end}
                  className={cn(
                    "relative inline-flex h-11 shrink-0 items-center rounded-full border text-[13px] transition-colors md:h-8",
                    tab.closable ? "pl-3 pr-11 md:pr-6" : "px-3",
                    active
                      ? "border-vb-border-strong text-vb-text"
                      : "border-transparent text-vb-text-3 hover:bg-vb-surface-hover hover:text-vb-text-2",
                  )}
                >
                  {active ? (
                    reduce_motion ? (
                      <span
                        className="absolute inset-0 rounded-full bg-vb-surface-2"
                        aria-hidden="true"
                      />
                    ) : (
                      <motion.span
                        layoutId="workspace-tab-active"
                        className="absolute inset-0 rounded-full bg-vb-surface-2"
                        transition={{ type: "spring", stiffness: 420, damping: 36 }}
                        aria-hidden="true"
                      />
                    )
                  ) : null}
                  <span className="relative z-10 max-w-[124px] truncate">{tab.title}</span>
                </button>
                {tab.closable ? (
                  <button
                    type="button"
                    aria-label="关闭标签"
                    title="关闭标签"
                    onClick={() => close_tab(tab.id)}
                    className={cn(
                      "absolute right-1 top-1/2 flex size-11 -translate-y-1/2 items-center justify-center rounded-full text-[15px] leading-none transition-colors md:size-5",
                      "opacity-55 group-hover:opacity-100 hover:bg-vb-surface-hover",
                    )}
                  >
                    ×
                  </button>
                ) : null}
              </div>
            );
          })}
        </div>

        <div className="relative flex shrink-0 items-center gap-0.5" data-ws-menu>
          <button
            type="button"
            title="打开工作区（资源管理器）"
            aria-label="打开工作区（资源管理器）"
            onClick={() => void on_open_workspace()}
            className="flex size-11 items-center justify-center rounded-full text-vb-text-3 transition-colors hover:bg-vb-surface-hover hover:text-vb-text md:size-8"
          >
            <FolderOpen size={16} strokeWidth={1.8} />
          </button>
          <button
            type="button"
            title="新增标签"
            aria-label="新增标签"
            aria-expanded={menu_open}
            onClick={(event) => {
              event.stopPropagation();
              set_menu_open((open) => !open);
            }}
            className={cn(
              "flex size-11 items-center justify-center rounded-full transition-colors md:size-8",
              menu_open
                ? "bg-vb-surface-hover text-vb-text"
                : "text-vb-text-3 hover:bg-vb-surface-hover hover:text-vb-text",
            )}
          >
            <Plus size={16} strokeWidth={2} />
          </button>
          <button
            type="button"
            title="打开第二侧栏"
            aria-label="打开第二侧栏"
            onClick={() => onOpenInsights?.()}
            className="flex size-11 items-center justify-center rounded-full text-vb-text-3 transition-colors hover:bg-vb-surface-hover hover:text-vb-text md:size-8"
          >
            <PanelRight size={16} strokeWidth={1.8} />
          </button>
          <button
            type="button"
            title="收起右侧栏"
            aria-label="收起右侧栏"
            onClick={() => onClose?.()}
            className="flex size-11 items-center justify-center rounded-full text-vb-text-3 transition-colors hover:bg-vb-surface-hover hover:text-vb-text md:size-8"
          >
            <PanelRightClose size={16} strokeWidth={1.8} />
          </button>

          {menu_open ? (
            <div
              role="menu"
              className="absolute right-0 top-8 z-30 min-w-[176px] rounded-vb-lg border border-vb-border bg-vb-elevated p-1 shadow-2xl"
              onClick={(event) => event.stopPropagation()}
            >
              {start_items.map((item) => (
                <button
                  key={item.key}
                  type="button"
                  role="menuitem"
                  onClick={() => {
                    set_menu_open(false);
                    item.run();
                  }}
                  className="flex min-h-11 w-full items-center gap-2 rounded-vb-sm px-2.5 py-2 text-left text-[13px] text-vb-text-2 transition-colors hover:bg-vb-surface-hover hover:text-vb-text md:min-h-8"
                >
                  <item.icon size={15} strokeWidth={1.8} className="shrink-0 text-vb-text-3" />
                  <span>{item.label}</span>
                </button>
              ))}
            </div>
          ) : null}
        </div>
      </div>

      {!state.tabs.length ? (
        <div className="flex min-h-0 flex-1 flex-col items-center justify-center gap-3 px-5 py-6">
          <p className="m-0 text-[14px] font-semibold text-vb-text">从这里开始</p>
          <p className="m-0 max-w-[300px] text-center text-[12px] leading-5 text-vb-text-3">
            正文中的文件路径、链接、终端输出与 Diff 都可以点击，在这里以标签页打开查看。
          </p>
          <div className="grid w-full max-w-[320px] grid-cols-3 gap-1.5">
            {start_items.map((item) => (
              <button
                key={item.key}
                type="button"
                data-ws-start-item
                onClick={item.run}
                className={cn(
                  "group flex flex-col items-center gap-1.5 rounded-vb-lg border border-vb-border bg-vb-surface/40 px-2 py-3",
                  "text-[12px] text-vb-text-2 transition-colors active:scale-[0.98]",
                  "hover:border-vb-border-strong hover:bg-vb-surface-hover hover:text-vb-text",
                )}
              >
                <item.icon
                  size={17}
                  strokeWidth={1.7}
                  className="text-vb-text-3 transition-colors group-hover:text-vb-accent"
                />
                <span>{item.label}</span>
              </button>
            ))}
          </div>
        </div>
      ) : (
        <div className="flex min-h-0 flex-1 overflow-hidden">
          {state.tabs.map((tab) => (
            <div
              key={tab.id}
              id={`workspace-panel-${tab.id}`}
              role="tabpanel"
              aria-labelledby={`workspace-tab-${tab.id}`}
              className="flex min-h-0 min-w-0 flex-1 flex-col"
              style={{ display: tab.id === state.active_id ? "flex" : "none" }}
            >
              {render_pane(tab)}
            </div>
          ))}
        </div>
      )}

      {ctx && ctx_tab
        ? createPortal(
            <div
              ref={ctx_menu_ref}
              role="menu"
              aria-label="标签操作"
              className="fixed z-[3000] min-w-[136px] rounded-vb-lg border border-vb-border bg-vb-elevated p-1 shadow-2xl"
              style={{ left: ctx.x, top: ctx.y }}
              onClick={(event) => event.stopPropagation()}
              onKeyDown={on_ctx_keydown}
            >
              {ctx_can_external ? (
                <button
                  type="button"
                  role="menuitem"
                  onClick={() => void open_external(ctx_tab)}
                  className="flex min-h-11 w-full items-center gap-2 rounded-vb-sm px-2.5 py-2 text-left text-[13px] text-vb-text-2 transition-colors hover:bg-vb-surface-hover hover:text-vb-text md:min-h-8"
                >
                  <ExternalLink size={15} strokeWidth={1.8} className="text-vb-text-3" />
                  <span>在外部打开</span>
                </button>
              ) : null}
              {[
                {
                  label: "关闭",
                  run: () => {
                    close_tab(ctx_tab.id);
                    set_ctx(null);
                  },
                },
                {
                  label: "关闭其他",
                  run: () => {
                    close_others(ctx_tab.id);
                    set_ctx(null);
                  },
                },
                {
                  label: "关闭全部",
                  run: () => {
                    close_all();
                    set_ctx(null);
                  },
                },
              ].map((item) => (
                <button
                  key={item.label}
                  type="button"
                  role="menuitem"
                  onClick={item.run}
                  className="block min-h-11 w-full rounded-vb-sm px-2.5 py-2 text-left text-[13px] text-vb-text-2 transition-colors hover:bg-vb-surface-hover hover:text-vb-text md:min-h-8"
                >
                  {item.label}
                </button>
              ))}
            </div>,
            document.body,
          )
        : null}
      </motion.div>
    </motion.aside>
  );
}
