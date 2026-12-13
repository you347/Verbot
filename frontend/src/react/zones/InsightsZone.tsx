/**
 * 洞察侧栏（React 区域）。
 *
 * 这是「React 区域化」的第一个区域：右二栏整体由 React 接管，内部组件用 beUI 原生组合，
 * 不再经过「Vue 包装 → ReactIsland → 适配器」的多层结构。
 *
 * 数据口径与原 RightInsightsPanel.vue 完全一致：
 *   - 健康与连接 / 生态派发 / 今日日程：@/api/integration 真实接口；
 *   - 待办与错误 / 关键指标 / 执行计划：由父级传入的任务与会话数据派生；
 *   - 无数据或不可达时明确显示，不伪造成功。
 *
 * 与 Vue 侧的契约只有一条：props 进、回调出。父级仍是 Vue（Dashboard.vue）。
 */
import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { motion, useReducedMotion } from "motion/react";
import { ContextMeter } from "@beui/components/agents/context-meter";
import { ThinkingShimmer } from "@beui/components/agents/loading-states/thinking-shimmer";
import { TodoList, type TodoItem } from "@beui/components/agents/todo-list";
import { cn } from "@beui/lib/utils";
import {
  dispatchIntegration,
  getIntegrationStatus,
  getKweyNote,
  listDayMindTasks,
  listDispatches,
  type DayMindTasksData,
  type DispatchItem,
  type DispatchTarget,
  type IntegrationStatusData,
} from "@/api/integration";
import type {
  WorkbenchStep,
  WorkbenchTaskCard,
  WorkbenchTaskHeader,
} from "@/components/workbench/types";
import { FeedbackHost, toast_error, toast_success, toast_warning } from "@/react/ui/feedback";
import { use_verbot_theme } from "@/react/host/useTheme";

const WIDTH_KEY = "verbot.insights.width";
const MIN_WIDTH = 260;
const MAX_WIDTH = 560;

const RUNNING = ["created", "planning", "executing", "retrying", "paused"];
const WAITING = ["planning", "waiting_input"];
const FAILED = ["error", "failed"];

export type InsightsTabKind =
  | "task"
  | "files"
  | "browser"
  | "sidechat"
  | "changes"
  | "terminal"
  | "sites";

export interface InsightsZoneProps {
  /** 整个右栏是否启用（右栏工作区收起时，洞察一起弹回 0 宽） */
  enabled?: boolean;
  visible: boolean;
  task?: WorkbenchTaskHeader | null;
  session_tasks?: WorkbenchTaskCard[];
  steps?: WorkbenchStep[];
  workspace_path?: string;
  agent_id?: number | null;
  outputs_count?: number;
  round_count?: number;
  onOpen?: () => void;
  onClose?: () => void;
  onNewTask?: () => void;
  onSelectTask?: (task_id: number) => void;
  onOpenTab?: (kind: InsightsTabKind) => void;
  onOpenWorkspace?: () => void;
}

interface TodoRow {
  key: string;
  label: string;
  count: number;
  tone: "waiting" | "error" | "running" | "done";
  task_id: number | null;
}

const TONE_CLASS: Record<TodoRow["tone"], string> = {
  waiting: "text-vb-waiting",
  error: "text-vb-error",
  running: "text-vb-running",
  done: "text-vb-text-3",
};

const DOT_CLASS: Record<string, string> = {
  ok: "bg-vb-done",
  warn: "bg-vb-waiting",
  down: "bg-vb-error",
  unknown: "bg-vb-text-3",
};

function read_width(): number {
  try {
    const raw = Number(localStorage.getItem(WIDTH_KEY));
    if (Number.isFinite(raw) && raw >= MIN_WIDTH && raw <= MAX_WIDTH) return raw;
  } catch {
    /* 隐私模式：用默认宽度 */
  }
  return 320;
}

function clamp_width(value: number): number {
  return Math.max(MIN_WIDTH, Math.min(MAX_WIDTH, value));
}

function fmt_tokens(value: number | null | undefined): string {
  const n = Number(value ?? 0);
  if (n >= 1_000_000) return `${(n / 1_000_000).toFixed(2)}M`;
  if (n >= 10_000) return `${(n / 1000).toFixed(1)}k`;
  return n.toLocaleString("zh-CN");
}

function fmt_time(value: string | null | undefined): string {
  if (!value) return "";
  const date = new Date(value);
  return Number.isNaN(date.getTime())
    ? value
    : date.toLocaleTimeString("zh-CN", { hour12: false, hour: "2-digit", minute: "2-digit" });
}

function state_of(target?: { configured: boolean; reachable: boolean } | null): string {
  if (!target) return "unknown";
  if (!target.configured) return "warn";
  return target.reachable ? "ok" : "down";
}

function state_label(target?: { configured: boolean; reachable: boolean } | null): string {
  if (!target) return "未知";
  if (!target.configured) return "未配置";
  return target.reachable ? "正常" : "不可达";
}

function dispatch_tone(status: string): string {
  if (status === "completed") return "text-vb-done";
  if (status === "failed") return "text-vb-error";
  if (status === "pending") return "text-vb-waiting";
  return "text-vb-text-3";
}

export default function InsightsZone({
  enabled = true,
  visible,
  task = null,
  session_tasks = [],
  steps = [],
  outputs_count = 0,
  round_count = 0,
  onOpen,
  onClose,
  onNewTask,
  onSelectTask,
  onOpenTab,
  onOpenWorkspace,
}: InsightsZoneProps) {
  // beUI 主题令牌都收在 .vb-beui 下，区域根节点必须自己挂上作用域与深色类
  const theme = use_verbot_theme();
  const reduce_motion = useReducedMotion();
  /** 收起后的竖条宽度（与下方 w-9 保持一致） */
  const COLLAPSED_WIDTH = 36;

  /* ------------------------------ 宽度 / 拖拽 ------------------------------ */
  const [width, set_width] = useState<number>(read_width);
  const [dragging, set_dragging] = useState(false);
  const width_ref = useRef(width);
  width_ref.current = width;

  const on_drag_move = useCallback((event: MouseEvent) => {
    set_width(clamp_width(window.innerWidth - event.clientX));
  }, []);

  const stop_drag = useCallback(() => {
    set_dragging(false);
    document.removeEventListener("mousemove", on_drag_move);
    try {
      localStorage.setItem(WIDTH_KEY, String(width_ref.current));
    } catch {
      /* 只失去持久化 */
    }
  }, [on_drag_move]);

  const start_drag = (event: React.MouseEvent): void => {
    event.preventDefault();
    set_dragging(true);
    document.addEventListener("mousemove", on_drag_move);
    document.addEventListener("mouseup", stop_drag);
  };

  useEffect(
    () => () => {
      document.removeEventListener("mousemove", on_drag_move);
      document.removeEventListener("mouseup", stop_drag);
    },
    [on_drag_move, stop_drag],
  );

  /* ------------------------------ 健康与连接 ------------------------------ */
  const [status, set_status] = useState<IntegrationStatusData | null>(null);
  const [status_loading, set_status_loading] = useState(false);
  const [status_error, set_status_error] = useState("");

  const refresh_status = useCallback(async () => {
    set_status_loading(true);
    set_status_error("");
    try {
      set_status(await getIntegrationStatus());
    } catch (e) {
      set_status_error(e instanceof Error ? e.message : "状态读取失败");
    } finally {
      set_status_loading(false);
    }
  }, []);

  /* ------------------------------ 生态 / 派发 ------------------------------ */
  const [daymind, set_daymind] = useState<DayMindTasksData | null>(null);
  const [dispatches, set_dispatches] = useState<DispatchItem[]>([]);
  const [dispatch_error, set_dispatch_error] = useState("");
  const [target, set_target] = useState<DispatchTarget>("daymind");
  const [dispatch_title, set_dispatch_title] = useState(task?.title ?? "");
  const [dispatch_content, set_dispatch_content] = useState(task?.result_summary ?? "");
  const [dispatching, set_dispatching] = useState(false);
  const [note_open, set_note_open] = useState(false);
  const [note_loading, set_note_loading] = useState(false);
  const [note_path, set_note_path] = useState("");
  const [note_content, set_note_content] = useState("");
  const [note_error, set_note_error] = useState("");

  const task_id = task?.id ?? null;

  const refresh_ecosystem = useCallback(async () => {
    const [daymind_result, dispatch_result] = await Promise.allSettled([
      listDayMindTasks(),
      listDispatches(task_id),
    ]);
    if (daymind_result.status === "fulfilled") set_daymind(daymind_result.value);
    if (dispatch_result.status === "fulfilled") {
      set_dispatches(dispatch_result.value);
      set_dispatch_error("");
    } else {
      set_dispatch_error(
        dispatch_result.reason instanceof Error
          ? dispatch_result.reason.message
          : "派发记录读取失败",
      );
    }
  }, [task_id]);

  // 任务切换：回填派发表单并刷新记录
  useEffect(() => {
    set_dispatch_title(task?.title ?? "");
    set_dispatch_content(task?.result_summary ?? "");
    if (visible && enabled) void refresh_ecosystem();
  }, [task_id, task?.title, task?.result_summary, visible, enabled, refresh_ecosystem]);

  // 轮询：可见时 30s 状态 / 8s 生态；隐藏或整个右栏收起即停
  useEffect(() => {
    if (!visible || !enabled) return;
    void refresh_status();
    void refresh_ecosystem();
    const status_timer = window.setInterval(() => void refresh_status(), 30_000);
    const eco_timer = window.setInterval(() => void refresh_ecosystem(), 8000);
    return () => {
      window.clearInterval(status_timer);
      window.clearInterval(eco_timer);
    };
  }, [visible, enabled, refresh_status, refresh_ecosystem]);

  async function submit_dispatch(): Promise<void> {
    if (!task || dispatching) return;
    const title = dispatch_title.trim() || task.title || "未命名任务";
    set_dispatching(true);
    try {
      const item = await dispatchIntegration({
        task_id: task.id,
        target,
        title,
        content: dispatch_content.trim(),
      });
      set_dispatches((prev) => [item, ...prev]);
      if (item.status === "failed") toast_warning(item.detail || "派发失败");
      else toast_success(item.detail || "已派发");
    } catch (e) {
      toast_error(e instanceof Error ? e.message : "派发失败");
    } finally {
      set_dispatching(false);
    }
  }

  async function open_note(item: DispatchItem): Promise<void> {
    if (!item.external_ref) return;
    set_note_open(true);
    set_note_loading(true);
    set_note_error("");
    set_note_path(item.external_ref);
    set_note_content("");
    try {
      const data = await getKweyNote(item.external_ref);
      if (!data.ok) set_note_error(data.detail || "笔记读取失败");
      else set_note_content(data.note?.content ?? "");
    } catch (e) {
      set_note_error(e instanceof Error ? e.message : "笔记读取失败");
    } finally {
      set_note_loading(false);
    }
  }

  /* ------------------------------ 派生数据 ------------------------------ */
  const todo_rows = useMemo<TodoRow[]>(() => {
    const by_status = (list: string[]) =>
      session_tasks.filter((t) => list.includes(String(t.status)));
    const waiting = by_status(WAITING);
    const failed = by_status(FAILED);
    const running = by_status(RUNNING);
    const done = session_tasks.filter((t) => String(t.status) === "done");
    return [
      { key: "waiting", label: "等待你的确认", count: waiting.length, tone: "waiting", task_id: waiting[0]?.id ?? null },
      { key: "failed", label: "失败任务", count: failed.length, tone: "error", task_id: failed[0]?.id ?? null },
      { key: "running", label: "运行中", count: running.length, tone: "running", task_id: running[0]?.id ?? null },
      { key: "done", label: "已完成", count: done.length, tone: "done", task_id: done[0]?.id ?? null },
    ];
  }, [session_tasks]);

  const attention_count = todo_rows
    .filter((row) => row.tone !== "done")
    .reduce((sum, row) => sum + row.count, 0);

  const budget_limit = Number(task?.token_budget ?? 0);
  const tokens_used = Number(task?.tokens_used ?? 0);
  const budget_pct =
    budget_limit > 0 ? Math.min(100, Math.round((tokens_used / budget_limit) * 100)) : 0;
  const steps_done = steps.filter((s) => ["done", "skipped"].includes(String(s.status))).length;

  /** 执行计划：失败归到 cancelled，但 detail 写明「失败」，不伪装成待执行 */
  const todo_items = useMemo<TodoItem[]>(
    () =>
      [...steps]
        .sort((a, b) => a.step_order - b.step_order)
        .map((step) => {
          const raw = String(step.status ?? "").toLowerCase();
          const status: TodoItem["status"] =
            raw === "done" || raw === "completed" || raw === "skipped"
              ? "completed"
              : raw === "running" || raw === "active" || raw === "executing"
                ? "in-progress"
                : raw === "failed" || raw === "error" || raw === "blocked"
                  ? "cancelled"
                  : "pending";
          return {
            id: String(step.id),
            title: step.description || `步骤 ${step.step_order}`,
            status,
            detail:
              status === "cancelled"
                ? "失败"
                : step.tool_used && step.tool_used !== "none"
                  ? step.tool_used
                  : undefined,
          };
        }),
    [steps],
  );

  const task_dispatches = task
    ? dispatches.filter((item) => item.task_id === task.id)
    : dispatches;
  const today = new Date().toISOString().slice(0, 10);
  const today_tasks = (daymind?.tasks ?? []).filter((item) => item.date === today);
  const checked_label = status?.checked_at
    ? new Date(status.checked_at).toLocaleTimeString("zh-CN", { hour12: false })
    : "";

  const QUICK: { label: string; action: () => void }[] = [
    { label: "新建任务", action: () => onNewTask?.() },
    { label: "任务摘要", action: () => onOpenTab?.("task") },
    { label: "文件", action: () => onOpenTab?.("files") },
    { label: "代码变更", action: () => onOpenTab?.("changes") },
    { label: "终端", action: () => onOpenTab?.("terminal") },
    { label: "部署站点", action: () => onOpenTab?.("sites") },
    { label: "侧边对话", action: () => onOpenTab?.("sidechat") },
    { label: "资源管理器", action: () => onOpenWorkspace?.() },
  ];

  /* ------------------------------ 渲染 ------------------------------ */

  // 收起/展开：宽度走弹簧（Q弹）；拖拽时瞬跟手，不做过渡
  const target_width = !enabled ? 0 : visible ? width : COLLAPSED_WIDTH;
  const width_transition = dragging
    ? { duration: 0 }
    : reduce_motion
      ? { duration: 0 }
      : visible && enabled
        ? { type: "spring" as const, stiffness: 330, damping: 26, mass: 0.9 }
        : { duration: 0.24, ease: [0.4, 0, 0.2, 1] as const };

  return (
    <motion.aside
      initial={false}
      animate={{ width: target_width }}
      transition={width_transition}
      aria-hidden={!enabled ? true : undefined}
      inert={!enabled ? true : undefined}
      aria-label="洞察侧栏"
      className={cn(
        "vb-beui relative flex min-h-0 shrink-0 flex-col overflow-hidden border-l border-vb-border bg-vb-surface",
        !enabled && "border-l-0",
        theme === "dark" && "dark",
      )}
    >
      {!enabled ? null : !visible ? (
        <button
          type="button"
          title="打开洞察侧栏"
          onClick={() => onOpen?.()}
          className="ml-auto flex h-full w-9 shrink-0 flex-col items-center gap-1 py-3 text-vb-text-3 transition-colors hover:text-vb-text"
        >
          <span className="text-[12px] tracking-widest [writing-mode:vertical-rl]">洞察</span>
          {attention_count > 0 ? (
            <span className="size-1.5 rounded-full bg-vb-waiting" aria-hidden="true" />
          ) : null}
        </button>
      ) : (
        <div
          className="absolute inset-y-0 right-0 flex min-h-0 flex-col"
          style={{ width: `${width}px` }}
        >
          {/* 拖宽把手 */}
          <div
            role="separator"
            aria-label="拖动调整洞察侧栏宽度"
            onMouseDown={start_drag}
            className={cn(
              "absolute left-0 top-0 z-[5] h-full w-1.5 cursor-col-resize",
              dragging ? "bg-vb-accent opacity-55" : "hover:bg-vb-accent hover:opacity-55",
            )}
          />

          <header className="flex shrink-0 items-center gap-2 border-b border-vb-border px-3 py-2">
            <span className="text-[13px] font-semibold text-vb-text">洞察</span>
            {task && RUNNING.includes(String(task.status)) ? (
              <ThinkingShimmer className="shrink-0 text-[11px]">执行中</ThinkingShimmer>
            ) : null}
            {checked_label ? (
              <span className="font-vb-mono text-[11px] text-vb-text-3">{checked_label}</span>
        ) : null}
        <button
          type="button"
          title="刷新"
          disabled={status_loading}
          onClick={() => {
            void refresh_status();
            void refresh_ecosystem();
          }}
          className="ml-auto text-[14px] leading-none text-vb-text-3 hover:text-vb-text disabled:opacity-50"
        >
          ⟳
        </button>
        <button
          type="button"
          title="收起"
          onClick={() => onClose?.()}
          className="text-[15px] leading-none text-vb-text-3 hover:text-vb-text"
        >
          ×
        </button>
      </header>

      <div className="flex min-h-0 flex-1 flex-col gap-4 overflow-y-auto px-3 py-3">
        {/* 健康与连接 */}
        <section className="flex flex-col gap-2">
          <h3 className="border-b border-vb-border pb-1.5 text-[11px] font-medium tracking-wider text-vb-text-3">
            健康与连接
          </h3>
          {status_error ? <p className="text-[11.5px] text-vb-error">{status_error}</p> : null}
          <ul className="flex flex-col gap-1.5">
            {[
              { key: "python", label: "工作台服务", node: status?.python },
              { key: "kwey", label: "Kwey", node: status?.kwey },
              { key: "daymind", label: "DayMind", node: status?.daymind },
            ].map((row) => (
              <li key={row.key} className="flex items-center gap-2 text-[12px]">
                <i
                  className={cn("size-1.5 shrink-0 rounded-full", DOT_CLASS[state_of(row.node)])}
                  aria-hidden="true"
                />
                <span className="shrink-0 text-vb-text-2">{row.label}</span>
                <span className="shrink-0 text-vb-text-3">{state_label(row.node)}</span>
                <span
                  className="min-w-0 flex-1 truncate text-right text-[11px] text-vb-text-3"
                  title={row.node?.detail}
                >
                  {row.node?.detail}
                </span>
              </li>
            ))}
          </ul>
        </section>

        {/* 待办与错误 */}
        <section className="flex flex-col gap-2">
          <h3 className="border-b border-vb-border pb-1.5 text-[11px] font-medium tracking-wider text-vb-text-3">
            待办与错误
          </h3>
          <div className="grid grid-cols-2 gap-1.5">
            {todo_rows.map((row) => (
              <button
                key={row.key}
                type="button"
                disabled={row.task_id == null}
                onClick={() => row.task_id != null && onSelectTask?.(row.task_id)}
                className={cn(
                  "flex items-center gap-2 rounded-vb-sm border border-vb-border px-2 py-1.5 text-left transition-colors",
                  row.task_id == null
                    ? "opacity-55"
                    : "hover:border-vb-border-strong hover:bg-vb-surface-hover",
                )}
              >
                <span className={cn("font-vb-mono text-[15px] tabular-nums", TONE_CLASS[row.tone])}>
                  {row.count}
                </span>
                <span className="min-w-0 truncate text-[11.5px] text-vb-text-3">{row.label}</span>
              </button>
            ))}
          </div>
        </section>

        {/* 关键指标 */}
        <section className="flex flex-col gap-2">
          <h3 className="border-b border-vb-border pb-1.5 text-[11px] font-medium tracking-wider text-vb-text-3">
            关键指标
          </h3>
          {budget_limit > 0 ? (
            <ContextMeter
              segments={[{ key: "used", label: "已用", tokens: Math.max(0, tokens_used) }]}
              limit={budget_limit}
              formatTokens={fmt_tokens}
              labels={{
                trigger: "上下文：已用 {percent}%，{used} / {limit} tokens",
                collapse: "收起上下文明细",
                tokens: "/ {limit} tokens",
                free: "剩余",
                warning: "接近上限，可压缩以释放空间。",
                danger: "即将占满，较早的消息可能被丢弃。",
                compact: "压缩",
                compacting: "压缩中",
                warningReached: "上下文已用 {percent}%",
              }}
            />
          ) : null}
          <dl className="grid grid-cols-2 gap-x-3 gap-y-1.5 text-[12px]">
            <div className="flex items-baseline justify-between gap-2">
              <dt className="text-vb-text-3">Token</dt>
              <dd className="truncate text-vb-text">
                {fmt_tokens(tokens_used)}
                {budget_limit > 0 ? (
                  <span className="ml-1 text-[11px] text-vb-text-3">
                    / {fmt_tokens(budget_limit)}（{budget_pct}%）
                  </span>
                ) : (
                  <span className="ml-1 text-[11px] text-vb-text-3">未设预算</span>
                )}
              </dd>
            </div>
            <div className="flex items-baseline justify-between gap-2">
              <dt className="text-vb-text-3">步骤</dt>
              <dd className="text-vb-text">
                {steps_done} / {steps.length}
              </dd>
            </div>
            <div className="flex items-baseline justify-between gap-2">
              <dt className="text-vb-text-3">轮次</dt>
              <dd className="text-vb-text">{round_count}</dd>
            </div>
            <div className="flex items-baseline justify-between gap-2">
              <dt className="text-vb-text-3">产物</dt>
              <dd className="text-vb-text">{outputs_count}</dd>
            </div>
          </dl>
        </section>

        {/* 执行计划（beUI TodoList） */}
        {todo_items.length ? (
          <section className="flex flex-col gap-2">
            <TodoList
              items={todo_items}
              title="执行计划"
              maxHeight={220}
              labels={{
                title: "执行计划",
                label: "Agent 执行计划",
                progress: "已完成 {completed} / {total} 项",
                empty: "暂无步骤",
                pending: "待执行",
                inProgress: "执行中",
                completed: "已完成",
                cancelled: "未完成",
              }}
            />
          </section>
        ) : null}

        {/* 快捷操作 */}
        <section className="flex flex-col gap-2">
          <h3 className="border-b border-vb-border pb-1.5 text-[11px] font-medium tracking-wider text-vb-text-3">
            快捷操作
          </h3>
          <div className="grid grid-cols-2 gap-1.5">
            {QUICK.map((item) => (
              <button
                key={item.label}
                type="button"
                onClick={item.action}
                className="rounded-vb-sm border border-vb-border px-2 py-1.5 text-left text-[11.5px] text-vb-text-2 transition-colors hover:border-vb-border-strong hover:bg-vb-surface-hover hover:text-vb-text"
              >
                {item.label}
              </button>
            ))}
          </div>
        </section>

        {/* 生态派发 */}
        <section className="flex flex-col gap-2">
          <h3 className="flex items-baseline gap-2 border-b border-vb-border pb-1.5 text-[11px] font-medium tracking-wider text-vb-text-3">
            生态派发
            <span className="text-[10.5px] font-normal text-vb-text-3">Kwey / DayMind</span>
          </h3>

          {!task ? (
            <p className="text-[11.5px] text-vb-text-3">选择一个任务后可派发。</p>
          ) : (
            <>
              <div className="flex flex-col gap-2">
                <div role="radiogroup" aria-label="派发目标" className="flex gap-1">
                  {(
                    [
                      ["daymind", "DayMind 日程"],
                      ["kwey", "Kwey 笔记"],
                    ] as const
                  ).map(([value, label]) => (
                    <button
                      key={value}
                      type="button"
                      onClick={() => set_target(value)}
                      className={cn(
                        "rounded-vb-sm border px-2 py-1 text-[11.5px] transition-colors",
                        target === value
                          ? "border-vb-accent bg-vb-accent-tint text-vb-text"
                          : "border-vb-border text-vb-text-3 hover:text-vb-text",
                      )}
                    >
                      {label}
                    </button>
                  ))}
                </div>

                <input
                  value={dispatch_title}
                  maxLength={80}
                  placeholder="派发标题"
                  onChange={(e) => set_dispatch_title(e.target.value)}
                  className="h-7 rounded-vb-sm border border-vb-border bg-vb-bg px-2 text-[12px] text-vb-text outline-none placeholder:text-vb-text-3 focus:border-vb-border-strong"
                />
                <textarea
                  value={dispatch_content}
                  rows={3}
                  maxLength={4000}
                  placeholder="附加说明（默认填任务结论）"
                  onChange={(e) => set_dispatch_content(e.target.value)}
                  className="resize-y rounded-vb-sm border border-vb-border bg-vb-bg px-2 py-1.5 text-[12px] leading-relaxed text-vb-text outline-none placeholder:text-vb-text-3 focus:border-vb-border-strong"
                />
                <button
                  type="button"
                  disabled={dispatching}
                  onClick={() => void submit_dispatch()}
                  className="h-7 rounded-vb-sm bg-vb-accent text-[12px] font-medium text-[var(--accent-contrast,#0d0d0d)] hover:opacity-90 disabled:opacity-50"
                >
                  {dispatching ? "派发中…" : `派发到 ${target === "kwey" ? "Kwey" : "DayMind"}`}
                </button>
              </div>

              {dispatch_error ? (
                <p className="text-[11.5px] text-vb-error">{dispatch_error}</p>
              ) : null}

              {task_dispatches.length ? (
                <ul className="flex flex-col gap-2">
                  {task_dispatches.map((item) => (
                    <li key={item.id} className="rounded-vb-sm border border-vb-border p-2">
                      <div className="flex items-center gap-1.5 text-[11px]">
                        <span className="shrink-0 text-vb-text-2">
                          {item.target === "kwey" ? "Kwey" : "DayMind"}
                        </span>
                        <span className="min-w-0 flex-1 truncate text-vb-text" title={item.title}>
                          {item.title}
                        </span>
                        <span className={cn("shrink-0 font-vb-mono", dispatch_tone(item.status))}>
                          {item.status}
                        </span>
                        <span className="shrink-0 text-vb-text-3">{fmt_time(item.created_at)}</span>
                      </div>
                      {item.detail ? (
                        <p className="mt-1 text-[11px] leading-relaxed text-vb-text-3">
                          {item.detail}
                        </p>
                      ) : null}
                      {item.external_ref ? (
                        <div className="mt-1">
                          {item.target === "kwey" ? (
                            <button
                              type="button"
                              onClick={() => void open_note(item)}
                              className="text-[11px] text-vb-accent hover:underline"
                            >
                              查看笔记
                            </button>
                          ) : (
                            <span className="text-[11px] text-vb-text-3">
                              DayMind ID：{item.external_ref}
                            </span>
                          )}
                        </div>
                      ) : null}
                    </li>
                  ))}
                </ul>
              ) : (
                <p className="text-[11.5px] text-vb-text-3">本次会话还没有派发记录。</p>
              )}

              {note_open ? (
                <div className="rounded-vb-sm border border-vb-border p-2">
                  <div className="flex items-center gap-2">
                    <span className="min-w-0 flex-1 truncate font-vb-mono text-[11px] text-vb-text-3" title={note_path}>
                      {note_path}
                    </span>
                    <button
                      type="button"
                      onClick={() => set_note_open(false)}
                      className="shrink-0 text-[11px] text-vb-accent hover:underline"
                    >
                      收起
                    </button>
                  </div>
                  {note_loading ? (
                    <p className="mt-1 text-[11.5px] text-vb-text-3">读取中…</p>
                  ) : note_error ? (
                    <p className="mt-1 text-[11.5px] text-vb-error">{note_error}</p>
                  ) : (
                    <pre className="mt-1 max-h-[220px] overflow-auto whitespace-pre-wrap break-words font-vb-mono text-[11px] leading-relaxed text-vb-text-2">
                      {note_content}
                    </pre>
                  )}
                </div>
              ) : null}
            </>
          )}
        </section>

        {/* 今日日程 */}
        <section className="flex flex-col gap-2">
          <h3 className="flex items-baseline gap-2 border-b border-vb-border pb-1.5 text-[11px] font-medium tracking-wider text-vb-text-3">
            今日日程
            <span className="text-[10.5px] font-normal text-vb-text-3">DayMind</span>
          </h3>
          {!status?.daymind.configured ? (
            <p className="text-[11.5px] text-vb-text-3">未配置 DAYMIND_API_KEY。</p>
          ) : !today_tasks.length ? (
            <p className="text-[11.5px] text-vb-text-3">今天没有日程。</p>
          ) : (
            <ul className="flex flex-col gap-1.5">
              {today_tasks.map((item) => (
                <li key={item.id} className="flex items-center gap-2 text-[11.5px]">
                  <span className="shrink-0 font-vb-mono text-vb-text-3">{item.time}</span>
                  <span
                    className={cn("min-w-0 flex-1 truncate", item.completed ? "text-vb-text-3 line-through" : "text-vb-text-2")}
                  >
                    {item.title}
                  </span>
                  {item.completed ? (
                    <span className="shrink-0 rounded-full bg-vb-surface-2 px-1.5 text-[10.5px] text-vb-done">
                      完成
                    </span>
                  ) : null}
                </li>
              ))}
            </ul>
          )}
        </section>
      </div>

      <FeedbackHost />
        </div>
      )}
    </motion.aside>
  );
}
