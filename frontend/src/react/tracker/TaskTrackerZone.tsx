/**
 * 任务追踪面板（React 区域 · 步骤 3-6，B 方案）。
 *
 * 主体迁到 React：常驻任务头、三层 / 经典六标签导航、事件 Trace、验证证据、
 * 产出列表、上下文构成、常驻操作区。事件流仍复用 `stores/eventTrace.ts`
 * （游标、去重、降级、冷却都在 store 里，不在 React 重写一套）。
 *
 * 重子组件先用 Vue 岛嵌回：
 *   - ToolCallCard（工具卡，中栏 / 多 Agent 面板共用）
 *   - TaskUsageSection（成本明细）
 *   - ContextPie（上下文构成环形图）
 * 变更证据直接复用 React 的 ChangesZone（不再经过 Vue 包装）。
 *
 * 数据真实性：所有计数、进度、diff、用量均来自真实接口 / store；缺失显示空态。
 */
import {
  useEffect,
  useMemo,
  useRef,
  useState,
  type KeyboardEvent as ReactKeyboardEvent,
} from "react";
import { motion, useReducedMotion } from "motion/react";
import {
  AgentActivity,
  type AgentActivityItem,
  type AgentStepStatus,
} from "@beui/components/agents/agent-activity";
import { AgentProgress } from "@beui/components/agents/loading-states/agent-progress";
import { AnimatedBadge, type AnimatedBadgeStatus } from "@beui/components/motion/animated-badge";
import { ThinkingShimmer } from "@beui/components/agents/loading-states/thinking-shimmer";
import { format_datetime, format_time_hm } from "@/utils/format";
import { status_meta } from "@/utils/status";
import { cn } from "@beui/lib/utils";
import VueIsland from "@/react/host/VueIsland";
import { use_pinia_store } from "@/react/host/usePiniaStore";
import ChangesZone from "@/react/zones/ChangesZone";
import {
  event_key,
  project_trace,
  trace_attention_count,
  useEventTraceStore,
  type TraceItem,
} from "@/stores/eventTrace";
import type { TaskStepVerification } from "@/api/task";
import type { OutputItem } from "@/api/resource";
import {
  verification_from_event,
  verification_index_from_events,
  verification_view,
  type VerificationRef,
} from "@/components/workbench/verification";
import type { ContextSlice } from "@/components/workbench/ContextPie.vue";
import type {
  WorkbenchMessage,
  WorkbenchStep,
  WorkbenchTaskHeader,
} from "@/components/workbench/types";
import "@/styles/tracker.css";

/* ------------------------------ 常量 ------------------------------ */

const CLASSIC_MODE_STORAGE_KEY = "verbot.tracker.classic_mode";

type TabKey = "overview" | "run" | "changes" | "verify" | "outputs" | "context";
type LayerKey = "overview" | "process" | "evidence";

const TRACKER_TABS: { key: TabKey; label: string; badge: boolean }[] = [
  { key: "overview", label: "概览", badge: false },
  { key: "run", label: "运行", badge: true },
  { key: "changes", label: "变更", badge: true },
  { key: "verify", label: "验证", badge: true },
  { key: "outputs", label: "产物", badge: true },
  { key: "context", label: "上下文", badge: false },
];
const TAB_KEYS: TabKey[] = TRACKER_TABS.map((tab) => tab.key);

const TRACKER_LAYERS: { key: LayerKey; label: string }[] = [
  { key: "overview", label: "概览" },
  { key: "process", label: "过程" },
  { key: "evidence", label: "证据" },
];
const LAYER_KEYS: LayerKey[] = TRACKER_LAYERS.map((layer) => layer.key);

/** 稳定 loader：避免 VueIsland 重复 import / 重建 app */
const load_tool_card = () => import("@/components/workbench/ToolCallCard.vue");
const load_usage = () => import("@/components/workbench/TaskUsageSection.vue");
const load_context_pie = () => import("@/components/workbench/ContextPie.vue");

/* ------------------------------ 工具函数 ------------------------------ */

function tracker_storage(): Storage | null {
  try {
    return typeof window !== "undefined" ? window.localStorage : null;
  } catch {
    return null;
  }
}

function read_classic_mode(): boolean {
  try {
    return tracker_storage()?.getItem(CLASSIC_MODE_STORAGE_KEY) === "1";
  } catch {
    return false;
  }
}

function persist_classic_mode(value: boolean): void {
  try {
    tracker_storage()?.setItem(CLASSIC_MODE_STORAGE_KEY, value ? "1" : "0");
  } catch {
    /* 隐私模式/禁用存储：只影响下次启动的偏好，不阻塞切换 */
  }
}

/** 三层 tab 的 aria-controls：一个层可能对应多个既有 panel */
function layer_controls(key: LayerKey): string {
  if (key === "overview") return "tracker-panel-overview";
  if (key === "process") return "tracker-panel-run tracker-panel-context";
  return "tracker-panel-changes tracker-panel-verify tracker-panel-outputs";
}

/** panel 的 aria-labelledby：三层模式下归到所属层 tab */
function panel_label(key: TabKey, classic_mode: boolean): string {
  if (classic_mode) return `tracker-tab-${key}`;
  if (key === "overview") return "tracker-tab-overview";
  if (key === "run" || key === "context") return "tracker-tab-process";
  return "tracker-tab-evidence";
}

/** 任务状态 → beUI AnimatedBadge 语义（图标滚动/脉冲只用真实状态驱动） */
function tracker_badge_status(status: string): AnimatedBadgeStatus {
  if (status === "done") return "success";
  if (status === "error" || status === "failed") return "danger";
  if (status === "waiting_input" || status === "paused") return "warning";
  if (["created", "planning", "executing", "retrying", "running"].includes(status)) {
    return "loading";
  }
  return "neutral";
}

/** TraceItem → beUI AgentActivity 的只读投影（不改变证据卡本身） */
function activity_tool_action(tool: string | null): "read" | "edit" | "run" {
  const name = (tool || "").toLowerCase();
  if (/read|list|search|get|query|view/.test(name)) return "read";
  if (/write|edit|create|delete|remove|patch|update/.test(name)) return "edit";
  return "run";
}

function activity_step_status(status: string): AgentStepStatus {
  if (status === "running") return "active";
  if (status === "done") return "complete";
  return "pending";
}

function activity_trace_kind(kind: TraceItem["kind"]): string {
  if (kind === "permission" || kind === "tool") return "run";
  if (kind === "checkpoint") return "write";
  return "message";
}

/** 工具卡的 UI 状态（沿用 ToolCallCard 的既有状态口径；失败/拦截不折叠） */
function tool_ui_status(item: TraceItem): string {
  switch (item.status) {
    case "done":
      return "done";
    case "failed":
      return "error";
    case "denied":
      return "rejected";
    case "running":
      return "running";
    default:
      return "executing";
  }
}

/** 真实耗时读数（只来自 TaskStep 或事件 payload.duration_ms；没有就不显示） */
function fmt_trace_duration(ms: number | null): string {
  if (ms == null || !Number.isFinite(ms)) return "";
  if (ms < 1000) return `${Math.round(ms)} ms`;
  return `${(ms / 1000).toFixed(ms < 10_000 ? 1 : 0)} s`;
}

/** token 读数：过万折成 k */
function fmt_tokens(value: number | null | undefined): string {
  const n = Number(value ?? 0);
  if (n >= 1_000_000) return `${(n / 1_000_000).toFixed(2)}M`;
  if (n >= 10_000) return `${(n / 1000).toFixed(1)}k`;
  return n.toLocaleString("zh-CN");
}

/** 文件大小读数（真实 file_size；null 不显示） */
function fmt_size(bytes: number | null | undefined): string {
  if (bytes == null || !Number.isFinite(bytes)) return "";
  if (bytes >= 1024 * 1024) return `${(bytes / (1024 * 1024)).toFixed(1)} MB`;
  if (bytes >= 1024) return `${Math.round(bytes / 1024)} KB`;
  return `${bytes} B`;
}

/* ------------------------------ Props ------------------------------ */

export interface TaskTrackerZoneProps {
  task?: WorkbenchTaskHeader | null;
  steps?: WorkbenchStep[];
  outputs?: OutputItem[];
  outputs_error?: string;
  stop_phase?: "idle" | "requested" | "stopped" | "failed";
  can_stop?: boolean;
  can_retry?: boolean;
  loading?: boolean;
  messages?: WorkbenchMessage[];
  /** 嵌入右栏标签页（隐藏自带标题栏与固定宽度） */
  embedded?: boolean;
  /** 独立浮层形态 */
  overlay?: boolean;
  onStop?: () => void;
  onRetry?: () => void;
  onEdit_plan?: () => void;
  onPreview?: (output: OutputItem) => void;
  onClose?: () => void;
  onOpen_workspace?: () => void;
}

export default function TaskTrackerZone({
  task = null,
  steps = [],
  outputs = [],
  outputs_error = "",
  stop_phase = "idle",
  can_stop = false,
  can_retry = false,
  loading = false,
  messages = [],
  embedded = false,
  overlay = false,
  onStop,
  onRetry,
  onEdit_plan,
  onPreview,
  onClose,
  onOpen_workspace,
}: TaskTrackerZoneProps) {
  const reduce_motion = useReducedMotion();

  /* ------------------------------ 事件 Trace ------------------------------ */

  const event_trace = use_pinia_store(useEventTraceStore);
  const trace_task_id = task?.id ?? null;
  const trace_state = event_trace.state_of(trace_task_id);
  const trace_items = useMemo(
    () => (trace_task_id == null ? [] : project_trace(trace_state.events, steps)),
    [trace_task_id, trace_state.events, steps],
  );
  const trace_attention = useMemo(() => trace_attention_count(trace_items), [trace_items]);

  /** beUI AgentActivity 的只读投影：详细证据仍由下方 trace-list 承载 */
  const activity_items = useMemo<AgentActivityItem[]>(
    () =>
      trace_items.map((item) => {
        if (item.kind === "tool") {
          return {
            id: item.key,
            type: "tool",
            action: activity_tool_action(item.tool),
            target: item.subtitle || item.title,
          };
        }
        if (item.kind === "step") {
          return {
            id: item.key,
            type: "step",
            label: item.title,
            status: activity_step_status(item.status),
            meta:
              item.duration_ms != null
                ? fmt_trace_duration(item.duration_ms)
                : undefined,
          };
        }
        return {
          id: item.key,
          type: "trace",
          kind: activity_trace_kind(item.kind),
          label: item.title,
          detail: item.subtitle || undefined,
        };
      }),
    [trace_items],
  );
  const activity_working = useMemo(
    () => trace_items.some((item) => item.status === "running"),
    [trace_items],
  );
  const activity_duration = useMemo(
    () =>
      Math.round(
        trace_items.reduce((total, item) => total + (item.duration_ms ?? 0), 0) / 1000,
      ),
    [trace_items],
  );

  const [trace_open, set_trace_open] = useState(false);
  const trace_user_toggled = useRef(false);
  const last_trace_task_id = useRef<number | null>(null);

  useEffect(() => {
    if (trace_task_id != null) void event_trace.load(trace_task_id);
    // 只在任务切换时发起一次；store 内部有 loading / 冷却守卫
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [trace_task_id]);

  useEffect(() => {
    if (trace_task_id !== last_trace_task_id.current) {
      last_trace_task_id.current = trace_task_id;
      trace_user_toggled.current = false;
    }
    if (trace_user_toggled.current) return;
    set_trace_open(trace_attention > 0);
  }, [trace_task_id, trace_attention]);

  function toggle_trace(): void {
    trace_user_toggled.current = true;
    set_trace_open((open) => !open);
  }

  function refresh_trace(): void {
    if (trace_task_id != null) void event_trace.refresh(trace_task_id);
  }

  function load_more_trace(): void {
    if (trace_task_id != null) void event_trace.load_more(trace_task_id);
  }

  /* ------------------------------ 校验证据 ------------------------------ */

  const verification_by_step = useMemo(
    () => verification_index_from_events(trace_state.events),
    [trace_state.events],
  );
  /**
   * 已被后续写入修复的中间校验失败（与结果卡完成摘要同口径）：
   * 工具自报失败后，后续同工具成功/跳过，或同路径被其它写工具校验通过 → 视为已修复，
   * 不再计入「需要关注」的未闭环失败（原始步骤与校验记录仍保留在审计明细里）。
   */
  const superseded_verification_orders = useMemo(() => {
    type Row = {
      order: number;
      tool: string;
      path: string;
      tone: string;
      reason: string;
    };
    const rows: Row[] = [];
    for (const [order, raw] of verification_by_step) {
      const view = verification_view(raw);
      if (!view) continue;
      const step = steps.find((s) => s.step_order === order);
      rows.push({
        order,
        tool: String(step?.tool_used ?? ""),
        path: String(raw?.evidence?.path ?? "").trim().replace(/\\/g, "/").toLowerCase(),
        tone: view.tone,
        reason: String(raw?.reason ?? ""),
      });
    }
    rows.sort((a, b) => a.order - b.order);
    const superseded = new Set<number>();
    rows.forEach((row, index) => {
      if (row.tone !== "failed" || !row.reason.startsWith("工具自报失败")) return;
      const later = rows.slice(index + 1);
      const fixed_by_same_tool = later.some(
        (next) => next.tool === row.tool && (next.tone === "verified" || next.tone === "skipped"),
      );
      const fixed_by_same_path =
        Boolean(row.path) &&
        later.some(
          (next) => next.tool !== row.tool && next.tone === "verified" && next.path === row.path,
        );
      if (fixed_by_same_tool || fixed_by_same_path) superseded.add(row.order);
    });
    return superseded;
  }, [steps, verification_by_step]);
  const verification_by_event = useMemo(() => {
    const map = new Map<string, TaskStepVerification>();
    for (const event of trace_state.events) {
      const raw = verification_from_event(event);
      if (raw) map.set(event_key(event), raw);
    }
    return map;
  }, [trace_state.events]);

  function tool_verification(item: TraceItem): TaskStepVerification | null {
    if (item.step_order == null) return null;
    return verification_by_step.get(item.step_order) ?? null;
  }

  function verification_refs_for(key: string): VerificationRef[] {
    const raw = verification_by_event.get(key);
    return raw ? (verification_view(raw)?.refs ?? []) : [];
  }

  function verification_reason_for(key: string): string {
    const raw = verification_by_event.get(key);
    return raw ? (verification_view(raw)?.reason ?? "") : "";
  }

  const verification_items = useMemo(
    () => trace_items.filter((item) => item.kind === "verification"),
    [trace_items],
  );

  const verification_steps = useMemo(
    () =>
      steps
        .filter((step) => verification_by_step.has(step.step_order))
        .slice()
        .sort((a, b) => a.step_order - b.step_order)
        .map((step) => {
          const view = verification_view(verification_by_step.get(step.step_order));
          return {
            step_order: step.step_order,
            description: step.description,
            label: view?.label ?? "—",
            tone: view?.tone ?? "neutral",
            reason: view?.reason ?? "",
            refs: view?.refs ?? [],
          };
        }),
    [steps, verification_by_step],
  );

  const verify_superseded_count = verification_steps.filter((row) =>
    superseded_verification_orders.has(row.step_order),
  ).length;
  const verify_passed_count = verification_steps.filter((row) => row.tone === "verified").length;
  const verify_failed_count = verification_steps.filter(
    (row) => row.tone === "failed" && !superseded_verification_orders.has(row.step_order),
  ).length;
  const verify_other_count =
    verification_steps.length - verify_passed_count - verify_failed_count - verify_superseded_count;

  /* ------------------------------ 导航 ------------------------------ */

  const [classic_mode, set_classic_mode] = useState<boolean>(read_classic_mode);
  const [active_layer, set_active_layer] = useState<LayerKey>("overview");
  const [active_tab, set_active_tab] = useState<TabKey>("overview");

  const show_overview = classic_mode ? active_tab === "overview" : active_layer === "overview";
  const show_run = classic_mode ? active_tab === "run" : active_layer === "process";
  const show_context = classic_mode ? active_tab === "context" : active_layer === "process";
  const show_changes = classic_mode ? active_tab === "changes" : active_layer === "evidence";
  const show_verify = classic_mode ? active_tab === "verify" : active_layer === "evidence";
  const show_outputs = classic_mode ? active_tab === "outputs" : active_layer === "evidence";

  const mode_toggle_text = classic_mode ? "三层" : "六标签";

  function toggle_mode(): void {
    const next = !classic_mode;
    set_classic_mode(next);
    set_active_layer("overview");
    set_active_tab("overview");
    persist_classic_mode(next);
  }

  function select_layer(key: LayerKey): void {
    set_active_layer(key);
  }

  function select_tab(key: TabKey): void {
    set_active_tab(key);
  }

  /** 三层 tab 键盘：左右/上下循环、Home/End 首尾；焦点跟随选中项 */
  function handle_layer_keydown(
    event: ReactKeyboardEvent<HTMLButtonElement>,
    key: LayerKey,
  ): void {
    const index = LAYER_KEYS.indexOf(key);
    const next =
      event.key === "ArrowRight" || event.key === "ArrowDown"
        ? (index + 1) % LAYER_KEYS.length
        : event.key === "ArrowLeft" || event.key === "ArrowUp"
          ? (index - 1 + LAYER_KEYS.length) % LAYER_KEYS.length
          : event.key === "Home"
            ? 0
            : event.key === "End"
              ? LAYER_KEYS.length - 1
              : null;
    if (next == null) return;
    event.preventDefault();
    const target = LAYER_KEYS[next];
    select_layer(target);
    event.currentTarget.parentElement
      ?.querySelector<HTMLButtonElement>(`[data-wb-layer="${target}"]`)
      ?.focus();
  }

  /** 经典六标签键盘：左右/上下循环、Home/End 首尾；焦点跟随选中的 tab */
  function handle_tab_keydown(
    event: ReactKeyboardEvent<HTMLButtonElement>,
    key: TabKey,
  ): void {
    const index = TAB_KEYS.indexOf(key);
    const next =
      event.key === "ArrowRight" || event.key === "ArrowDown"
        ? (index + 1) % TAB_KEYS.length
        : event.key === "ArrowLeft" || event.key === "ArrowUp"
          ? (index - 1 + TAB_KEYS.length) % TAB_KEYS.length
          : event.key === "Home"
            ? 0
            : event.key === "End"
              ? TAB_KEYS.length - 1
              : null;
    if (next == null) return;
    event.preventDefault();
    const target = TAB_KEYS[next];
    select_tab(target);
    event.currentTarget.parentElement
      ?.querySelector<HTMLButtonElement>(`[data-wb-tab="${target}"]`)
      ?.focus();
  }

  /* ------------------------------ 步骤 / 预算 ------------------------------ */

  const total = steps.length;
  const done_count = steps.filter((s) => String(s.status) === "done").length;
  const skipped_count = steps.filter((s) => String(s.status) === "skipped").length;
  const failed_count = steps.filter((s) =>
    ["error", "failed"].includes(String(s.status)),
  ).length;
  const active_count = steps.filter((s) =>
    ["executing", "running", "pending"].includes(String(s.status)),
  ).length;
  const settled = done_count + skipped_count;
  const settled_pct = total > 0 ? Math.round((settled / total) * 100) : 0;

  const budget_limit = Number(task?.token_budget ?? 0);
  const tokens_used = Number(task?.tokens_used ?? 0);
  const budget_pct =
    budget_limit > 0 ? Math.min(100, Math.round((tokens_used / budget_limit) * 100)) : 0;
  const budget_over =
    task?.budget_exceeded === true || (budget_limit > 0 && budget_pct >= 100);

  /* ------------------------------ 关注聚合 ------------------------------ */

  const verification_failed_count = useMemo(() => {
    let count = 0;
    for (const [order, raw] of verification_by_step) {
      if (superseded_verification_orders.has(order)) continue;
      if (verification_view(raw)?.tone === "failed") count += 1;
    }
    for (const item of verification_items) {
      if (item.status !== "failed") continue;
      // 带 step_order 的失败已由「每步最新校验」计入，避免同一事件重复计数
      const has_step = item.refs.some((ref) => ref.label === "step_order");
      if (!has_step) count += 1;
    }
    return count;
  }, [verification_by_step, verification_items, superseded_verification_orders]);

  /** 「需要关注」只计未闭环失败步骤；已被后续写入修复的历史失败在明细里保留 */
  const attention_failed_count = steps.filter(
    (s) =>
      ["error", "failed"].includes(String(s.status)) &&
      !superseded_verification_orders.has(s.step_order),
  ).length;

  const budget_attention = task?.budget_exceeded === true;
  const waiting_attention = ["planning", "waiting_input"].includes(String(task?.status ?? ""));
  const has_attention =
    attention_failed_count > 0 ||
    verification_failed_count > 0 ||
    budget_attention ||
    waiting_attention;

  const first_failed_order = useMemo(() => {
    const failed = steps
      .filter((step) => ["error", "failed"].includes(String(step.status)))
      .slice()
      .sort((a, b) => a.step_order - b.step_order);
    return failed.length ? failed[0].step_order : null;
  }, [steps]);

  /* ------------------------ 关注卡点击：切层 + 滚动 + 高亮 ------------------------ */

  const aside_ref = useRef<HTMLElement | null>(null);
  const [flash_order, set_flash_order] = useState<number | null>(null);
  const flash_timer = useRef<number | null>(null);

  function highlight_order(order: number | null): void {
    if (flash_timer.current != null) {
      window.clearTimeout(flash_timer.current);
      flash_timer.current = null;
    }
    set_flash_order(order);
    if (order == null) return;
    // 1.2s 高亮；只做视觉提示，不改变任何数据
    flash_timer.current = window.setTimeout(() => {
      set_flash_order(null);
      flash_timer.current = null;
    }, 1200);
  }

  /** 滚动目标可能不存在（事件未加载/步骤无工具卡）→ 静默不跳 */
  function scroll_to(selector: string): void {
    const el = aside_ref.current?.querySelector<HTMLElement>(selector);
    if (!el || typeof el.scrollIntoView !== "function") return;
    el.scrollIntoView({ block: "center", behavior: "smooth" });
  }

  /** 失败步骤：切到过程层，滚到对应 data-wb-step-order 并高亮 */
  function focus_failed_steps(): void {
    const order = first_failed_order;
    if (order == null) return;
    if (classic_mode) set_active_tab("run");
    else set_active_layer("process");
    // 等这一帧的显隐提交后再滚动（只影响滚动时机，不改数据）
    window.setTimeout(() => {
      highlight_order(order);
      scroll_to(`[data-wb-step-order="${order}"]`);
    }, 0);
  }

  /** 验证未通过：切到证据层，滚到验证区 */
  function focus_verification(): void {
    if (classic_mode) set_active_tab("verify");
    else set_active_layer("evidence");
    window.setTimeout(() => scroll_to("[data-wb-verify-section]"), 0);
  }

  useEffect(
    () => () => {
      if (flash_timer.current != null) {
        window.clearTimeout(flash_timer.current);
        flash_timer.current = null;
      }
    },
    [],
  );

  /* ------------------------------ 变更徽标 ------------------------------ */

  const [change_evidence_count, set_change_evidence_count] = useState(0);

  /** tab 徽标计数（0 也显示，不隐藏） */
  function tab_count(key: TabKey): number {
    if (key === "run") return trace_items.length;
    if (key === "changes") return change_evidence_count;
    if (key === "verify") return verification_items.length;
    if (key === "outputs") return outputs.length;
    return 0;
  }

  /* ------------------------------ 上下文 ------------------------------ */

  const skill_names = (task?.skills ?? [])
    .map((skill) => skill.name || skill.skill_code)
    .filter((name): name is string => Boolean(name));

  const context_slices = useMemo<ContextSlice[]>(() => {
    const conversation = messages.reduce(
      (sum, message) => sum + String(message.content ?? "").length,
      0,
    );
    const tool_result = steps.reduce(
      (sum, step) => sum + String(step.output_result ?? "").length,
      0,
    );
    const tool_params = steps.reduce((sum, step) => {
      if (!step.input_params) return sum;
      try {
        return sum + JSON.stringify(step.input_params).length;
      } catch {
        return sum;
      }
    }, 0);
    const skills = skill_names.reduce((sum, name) => sum + name.length, 0);
    return [
      { key: "conversation", label: "对话消息", chars: conversation, color: "var(--vb-cyan, #22d3ee)" },
      { key: "tool_result", label: "工具结果", chars: tool_result, color: "#2fd08a" },
      { key: "tool_params", label: "工具参数", chars: tool_params, color: "#e3a72f" },
      { key: "skills", label: "技能名称", chars: skills, color: "#a78bfa" },
    ];
    // skill_names 由 task.skills 派生，task 变化即重建
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [messages, steps, task?.skills]);

  const [verify_detail_open, set_verify_detail_open] = useState(false);
  const [usage_open, set_usage_open] = useState(false);
  const [context_detail_open, set_context_detail_open] = useState(false);

  /* ------------------------------ 任务头 / 操作 ------------------------------ */

  const task_status = String(task?.status ?? "");
  const activity_running = ["created", "planning", "executing", "retrying", "running"].includes(
    task_status,
  );
  const task_elapsed_seconds = useMemo(() => {
    const start = task?.started_at ? Date.parse(task.started_at) : Number.NaN;
    if (!Number.isFinite(start)) return 0;
    const end = task?.completed_at ? Date.parse(task.completed_at) : Date.now();
    if (!Number.isFinite(end)) return 0;
    return Math.max(0, Math.floor((end - start) / 1000));
  }, [task?.started_at, task?.completed_at]);
  const current_action = useMemo(() => {
    const running_item = trace_items.find((item) => item.status === "running");
    if (running_item) return running_item.subtitle || running_item.title || "执行中";
    const running_step = steps.find((step) =>
      ["executing", "running"].includes(String(step.status)),
    );
    return running_step?.description || "执行中";
  }, [trace_items, steps]);
  const header_status =
    task?.budget_exceeded === true
      ? {
          color: "var(--st-error, #ff5a47)",
          tint: "var(--st-error-tint, rgba(255, 90, 71, 0.14))",
          label: "预算已用尽",
        }
      : status_meta(task_status);
  const mode_label = task?.command_mode === "plan" ? "计划优先" : "自主完成";
  const plan_editable = task_status === "planning";
  const stop_text =
    stop_phase === "requested"
      ? "停止请求已发出…"
      : stop_phase === "failed"
        ? "停止失败，可重试"
        : "停止任务";

  const panel_style = (show: boolean) => ({ display: show ? undefined : "none" });

  /* ------------------------------ 渲染 ------------------------------ */

  return (
    <aside
      ref={aside_ref}
      className={cn(
        "tracker vb-tracker",
        overlay && "is-overlay",
        embedded && "is-embedded",
      )}
    >
      {!embedded ? (
        <header className="tracker__head">
          <span className="tracker__title">任务追踪</span>
          <div className="tracker__head-actions">
            <button
              type="button"
              className="tracker__close"
              title="在资源管理器打开工作区"
              aria-label="在资源管理器打开工作区"
              onClick={() => onOpen_workspace?.()}
            >
              <svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.8" strokeLinecap="round" strokeLinejoin="round">
                <path d="M3 7a2 2 0 0 1 2-2h4l2 2h8a2 2 0 0 1 2 2v8a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2z" />
              </svg>
            </button>
            {overlay ? (
              <button
                type="button"
                className="tracker__close"
                aria-label="关闭任务追踪"
                onClick={() => onClose?.()}
              >
                <svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round">
                  <path d="m6 6 12 12M18 6 6 18" />
                </svg>
              </button>
            ) : null}
          </div>
        </header>
      ) : null}

      {/* 常驻任务头（不可折叠）：标题 / 状态 / 模式 / 工作区 / 一行进度 */}
      {task && !loading ? (
        <section className="task-head" data-wb-task-header aria-label="当前任务">
          <div className="task-head__row">
            <span
              className="task-head__title"
              title={task.title || "未命名任务"}
              data-wb-task-title
            >
              {task.title || "未命名任务"}
            </span>
            <AnimatedBadge
              status={tracker_badge_status(String(task_status))}
              size="sm"
              className="task-head__badge"
              data-wb-task-status
              contentKey={`${task_status}:${header_status.label}`}
            >
              {header_status.label}
            </AnimatedBadge>
            <button
              type="button"
              className="task-head__mode-toggle"
              aria-pressed={classic_mode}
              aria-label={classic_mode ? "切换为三层模式" : "切换为经典六标签模式"}
              title={classic_mode ? "切换为三层模式" : "切换为经典六标签模式"}
              data-wb-mode-toggle
              onClick={toggle_mode}
            >
              {mode_toggle_text}
            </button>
          </div>
          <div className="task-head__meta">
            <span className="task-head__mode" data-wb-task-mode>
              {mode_label}
            </span>
            <span
              className="task-head__workspace mono"
              title={task.workspace_path || "未设置"}
              data-wb-task-workspace
            >
              {task.workspace_path || "未设置"}
            </span>
          </div>
          <div className="task-head__progress-line">
            <div
              className="progress task-head__progress"
              role="progressbar"
              aria-valuenow={settled_pct}
              aria-valuemin={0}
              aria-valuemax={100}
              aria-label={`已收口 ${settled_pct}%`}
              data-wb-task-progress
            >
              <i style={{ width: `${settled_pct}%` }} />
            </div>
            <span className="task-head__pct">{settled_pct}%</span>
          </div>
          {activity_running ? (
            <div className="mt-1 flex min-w-0 items-center" data-wb-agent-progress>
              {reduce_motion ? (
                <span className="min-w-0 truncate text-[11px] text-vb-text-3">
                  正在执行 · {current_action}
                  {task_elapsed_seconds > 0 ? ` · ${task_elapsed_seconds}s` : ""}
                </span>
              ) : (
                <AgentProgress
                  label={current_action}
                  initialSeconds={task_elapsed_seconds}
                  running
                  className="min-w-0 max-w-full text-[11px] [&>span:nth-child(2)]:max-w-[180px] [&>span:nth-child(2)]:truncate"
                />
              )}
            </div>
          ) : null}
        </section>
      ) : null}

      {/* 导航：默认三层；经典六标签作为兼容开关（计数只在六标签模式显示） */}
      {task && !loading ? (
        <div className="tabs" role="tablist" aria-label="任务追踪分区">
          {!classic_mode
            ? TRACKER_LAYERS.map((layer) => (
                <button
                  key={layer.key}
                  id={`tracker-tab-${layer.key}`}
                  type="button"
                  role="tab"
                  className="tab relative"
                  data-wb-layer={layer.key}
                  aria-controls={layer_controls(layer.key)}
                  aria-selected={active_layer === layer.key}
                  tabIndex={active_layer === layer.key ? 0 : -1}
                  onClick={() => select_layer(layer.key)}
                  onKeyDown={(event) => handle_layer_keydown(event, layer.key)}
                >
                  {active_layer === layer.key ? (
                    reduce_motion ? (
                      <span
                        className="absolute inset-x-1 inset-y-1 rounded-vb-sm bg-vb-surface-2"
                        aria-hidden="true"
                      />
                    ) : (
                      <motion.span
                        layoutId="tracker-layer-active"
                        className="absolute inset-x-1 inset-y-1 rounded-vb-sm bg-vb-surface-2"
                        transition={{ type: "spring", stiffness: 420, damping: 36 }}
                        aria-hidden="true"
                      />
                    )
                  ) : null}
                  <span className="tab__label relative z-10">{layer.label}</span>
                </button>
              ))
            : TRACKER_TABS.map((tab) => (
                <button
                  key={tab.key}
                  id={`tracker-tab-${tab.key}`}
                  type="button"
                  role="tab"
                  className="tab relative"
                  data-wb-tab={tab.key}
                  aria-controls={`tracker-panel-${tab.key}`}
                  aria-selected={active_tab === tab.key}
                  tabIndex={active_tab === tab.key ? 0 : -1}
                  onClick={() => select_tab(tab.key)}
                  onKeyDown={(event) => handle_tab_keydown(event, tab.key)}
                >
                  {active_tab === tab.key ? (
                    reduce_motion ? (
                      <span
                        className="absolute inset-x-1 inset-y-1 rounded-vb-sm bg-vb-surface-2"
                        aria-hidden="true"
                      />
                    ) : (
                      <motion.span
                        layoutId="tracker-tab-active"
                        className="absolute inset-x-1 inset-y-1 rounded-vb-sm bg-vb-surface-2"
                        transition={{ type: "spring", stiffness: 420, damping: 36 }}
                        aria-hidden="true"
                      />
                    )
                  ) : null}
                  <span className="tab__label relative z-10">{tab.label}</span>
                  {tab.badge ? (
                    <span className="tab__count relative z-10">{tab_count(tab.key)}</span>
                  ) : null}
                </button>
              ))}
        </div>
      ) : null}

      <div className="tracker__scroll">
        {loading ? (
          <div className="tracker__hint">
            <ThinkingShimmer>加载任务…</ThinkingShimmer>
          </div>
        ) : !task ? (
          <div className="tracker__empty">
            <p>尚未选择任务。</p>
            <p className="tracker__empty-sub">选择或创建一个任务后，这里显示步骤、产出与预算。</p>
          </div>
        ) : (
          <>
            {/* 概览 */}
            <div
              id="tracker-panel-overview"
              className="panel"
              role="tabpanel"
              aria-labelledby={panel_label("overview", classic_mode)}
              data-wb-panel="overview"
              style={panel_style(show_overview)}
            >
              {has_attention ? (
                <section className="sect" data-wb-attention>
                  <h3 className="sect__title">需要关注</h3>
                  <div className="attention">
                    {attention_failed_count > 0 ? (
                      <button
                        type="button"
                        className="attention__item is-error"
                        data-wb-attention-failed
                        onClick={focus_failed_steps}
                      >
                        <span className="attention__dot" aria-hidden="true" />
                        <span className="attention__label">失败步骤</span>
                        <span className="attention__count">{attention_failed_count}</span>
                        <span className="attention__go">查看</span>
                      </button>
                    ) : null}
                    {verification_failed_count > 0 ? (
                      <button
                        type="button"
                        className="attention__item is-error"
                        data-wb-attention-verify
                        onClick={focus_verification}
                      >
                        <span className="attention__dot" aria-hidden="true" />
                        <span className="attention__label">验证未通过</span>
                        <span className="attention__count">{verification_failed_count}</span>
                        <span className="attention__go">查看</span>
                      </button>
                    ) : null}
                    {budget_attention ? (
                      <div className="attention__item is-error" data-wb-attention-budget>
                        <span className="attention__dot" aria-hidden="true" />
                        <span className="attention__label">预算已用尽</span>
                      </div>
                    ) : null}
                    {waiting_attention ? (
                      <div className="attention__item is-waiting" data-wb-attention-waiting>
                        <span className="attention__dot" aria-hidden="true" />
                        <span className="attention__label">等待你的确认</span>
                      </div>
                    ) : null}
                  </div>
                </section>
              ) : null}

              <section className="sect">
                <h3 className="sect__title">
                  步骤统计
                  <span className="sect__hint">{total} 步</span>
                </h3>
                <div className="stats">
                  <div className="stat">
                    <b>{done_count}</b>
                    <span>成功</span>
                  </div>
                  <div className="stat">
                    <b>{skipped_count}</b>
                    <span>跳过</span>
                  </div>
                  <div className={cn("stat", failed_count > 0 && "is-error")}>
                    <b>{failed_count}</b>
                    <span>失败</span>
                  </div>
                  <div className="stat">
                    <b>{active_count}</b>
                    <span>进行中</span>
                  </div>
                </div>
                <p className="sect__note">
                  已收口 {settled} / {total} 步 · {settled_pct}%
                </p>
              </section>

              <section className="sect" data-wb-budget>
                <h3 className="sect__title">
                  预算
                  <span className="sect__hint">
                    {budget_limit > 0 ? `${budget_pct}%` : "未设置"}
                  </span>
                </h3>
                {budget_limit > 0 ? (
                  <>
                    <div className={cn("budget", budget_over && "is-over")}>
                      <i style={{ width: `${budget_pct}%` }} />
                    </div>
                    <p className="sect__note">
                      {fmt_tokens(tokens_used)} / {fmt_tokens(budget_limit)} tokens
                    </p>
                    {budget_over ? (
                      <p className="alert">
                        {task.budget_exceeded === true
                          ? "预算已用尽，无法在此续跑"
                          : "已触及预算上限（100%）"}
                      </p>
                    ) : budget_pct >= 80 ? (
                      <p className="warn">已用超过 80%，接近上限。</p>
                    ) : null}
                  </>
                ) : (
                  <p className="sect__note">该任务未设置 token 预算（null = 不限制）。</p>
                )}
              </section>

              <section className="sect" data-wb-cost>
                <button
                  type="button"
                  className="trace-fold"
                  aria-expanded={usage_open}
                  onClick={() => set_usage_open((open) => !open)}
                >
                  <span
                    className={cn("trace-fold__arrow", usage_open && "is-open")}
                    aria-hidden="true"
                  >
                    ▸
                  </span>
                  <span>{usage_open ? "收起用量与成本" : "展开用量与成本"}</span>
                  <span className="trace-fold__meta">Token / 调用统计</span>
                </button>
                <div style={{ display: usage_open ? "contents" : "none" }}>
                  <VueIsland
                    component={load_usage}
                    props={{ task_id: task.id, task_status: task.status }}
                  />
                </div>
              </section>
            </div>

            {/* 运行：事件 Trace（canonical 事件为证据源） */}
            <div
              id="tracker-panel-run"
              className="panel"
              role="tabpanel"
              aria-labelledby={panel_label("run", classic_mode)}
              data-wb-panel="run"
              style={panel_style(show_run)}
            >
              <section className="sect" data-wb5-trace>
                <h3 className="sect__title">
                  事件 Trace
                  <span className="sect__hint">
                    {trace_state.loaded_once ? (
                      <>{trace_items.length} 条</>
                    ) : trace_state.loading ? (
                      <>加载中…</>
                    ) : (
                      <>待加载</>
                    )}
                  </span>
                </h3>

                <div className="trace-bar">
                  <span className="trace-bar__src">任务事件流（只读）</span>
                  <button
                    type="button"
                    className="trace-bar__btn"
                    disabled={trace_state.loading}
                    onClick={refresh_trace}
                  >
                    {trace_state.loading ? "加载中…" : "刷新"}
                  </button>
                </div>

                {trace_state.degraded ? (
                  <div className="trace-degraded" data-wb5-degraded>
                    <b>事件接口不可用，已降级</b>
                    <span>
                      {trace_state.error || "无法读取 canonical 事件"}
                      。已回退到 WebSocket / 任务步骤 时间线（下方统计与中栏思考链不受影响，聊天不阻塞）。
                    </span>
                  </div>
                ) : null}

                {!trace_state.loaded_once && !trace_state.loading && !trace_state.degraded ? (
                  <p className="sect__note">尚未加载事件。</p>
                ) : null}
                {trace_state.loaded_once &&
                !trace_items.length &&
                !trace_state.degraded ? (
                  <p className="sect__note">
                    该任务暂无 canonical 事件（只展示后端已落库的事件，不生成占位事件）。
                  </p>
                ) : null}

                {trace_items.length ? (
                  <>
                    <div className="mt-2" data-wb-activity>
                      <div className="mb-1 text-[11px] font-medium tracking-wider text-vb-text-3">
                        Agent 活动
                      </div>
                      <AgentActivity
                        items={activity_items}
                        status={activity_working ? "working" : "complete"}
                        duration={activity_duration}
                        defaultOpen={false}
                        collapseOnComplete
                        maxHeight={208}
                        activeLabel="Agent 正在执行"
                        summary={`${trace_items.length} 条活动${
                          trace_attention > 0 ? ` · ${trace_attention} 条需注意` : ""
                        }`}
                        labels={{
                          thinking: "思考中…",
                          searching: "正在搜索…",
                          runningTools: "正在调用工具…",
                          workingTrace: "正在处理运行事件…",
                          workingMixed: "正在处理…",
                          thoughtFor: "思考了 {duration}",
                          seconds: "{seconds} 秒",
                          minutes: "{minutes} 分",
                          minutesSeconds: "{minutes} 分 {seconds} 秒",
                          searched: "已搜索",
                          ranToolsOne: "运行了 {count} 个工具",
                          ranToolsOther: "运行了 {count} 个工具",
                          traceSummary: "{toolCalls}，{messages}",
                          toolCallsOne: "{count} 次工具调用",
                          toolCallsOther: "{count} 次工具调用",
                          messagesOne: "{count} 条消息",
                          messagesOther: "{count} 条消息",
                          completedStepsOne: "完成 {count} 步",
                          completedStepsOther: "完成 {count} 步",
                          moreResults: "还有 {count} 条",
                          read: "读取",
                          edit: "编辑",
                          write: "写入",
                          run: "运行"
                        }}
                      />
                    </div>

                    <button
                      type="button"
                      className="trace-fold"
                      aria-expanded={trace_open}
                      onClick={toggle_trace}
                    >
                      <span
                        className={cn("trace-fold__arrow", trace_open && "is-open")}
                        aria-hidden="true"
                      >
                        ▸
                      </span>
                      <span>{trace_open ? "收起详细事件" : "展开详细事件"}</span>
                      <span className="trace-fold__meta">
                        {trace_items.length} 条
                        {trace_attention > 0 ? ` · ${trace_attention} 条需注意` : ""}
                      </span>
                    </button>

                    <div
                      className="trace-list"
                      style={{ display: trace_open ? undefined : "none" }}
                    >
                      {trace_items.map((item) => {
                        const is_flash =
                          flash_order != null && flash_order === item.step_order;
                        if (item.kind === "tool") {
                          return (
                            <div
                              key={item.key}
                              className={cn("trace-item", is_flash && "is-flash")}
                              data-wb-step-order={item.step_order ?? undefined}
                            >
                              <VueIsland
                                component={load_tool_card}
                                props={{
                                  tool: item.tool || "工具",
                                  description: item.subtitle,
                                  status: tool_ui_status(item),
                                  duration_ms: item.duration_ms,
                                  step_order: item.step_order,
                                  input_params: item.step?.input_params ?? null,
                                  output_result: item.step?.output_result ?? null,
                                  verification: tool_verification(item),
                                }}
                              />
                            </div>
                          );
                        }
                        return (
                          <article
                            key={item.key}
                            className={cn(
                              "trace-card",
                              `trace-card--${item.kind}`,
                              `is-${item.status}`,
                              is_flash && "is-flash",
                            )}
                            data-event-type={item.event_type}
                            data-wb-step-order={item.step_order ?? undefined}
                          >
                            <header className="trace-card__head">
                              <span className="trace-card__dot" aria-hidden="true" />
                              <span className="trace-card__title">{item.title}</span>
                              <span className="trace-card__badge">{item.status_label}</span>
                              {item.duration_ms != null ? (
                                <span className="trace-card__dur">
                                  {fmt_trace_duration(item.duration_ms)}
                                </span>
                              ) : null}
                              {item.occurred_at ? (
                                <span className="trace-card__time">
                                  {format_time_hm(item.occurred_at)}
                                </span>
                              ) : null}
                            </header>
                            {item.subtitle ? (
                              <p className="trace-card__sub">{item.subtitle}</p>
                            ) : null}
                            {item.kind === "verification" &&
                            verification_reason_for(item.key) ? (
                              <p
                                className="trace-card__sub trace-card__verify-reason"
                                data-r11-trace-reason
                              >
                                {verification_reason_for(item.key)}
                              </p>
                            ) : null}
                            {item.refs.length ? (
                              <dl className="trace-card__refs">
                                {item.refs.map((ref) => (
                                  <div key={`${item.key}-${ref.label}`}>
                                    <dt>{ref.label}</dt>
                                    <dd>
                                      <code>{ref.value}</code>
                                    </dd>
                                  </div>
                                ))}
                              </dl>
                            ) : null}
                            {item.kind === "verification" &&
                            verification_refs_for(item.key).length ? (
                              <dl
                                className="trace-card__refs trace-card__verify-refs"
                                data-r11-trace-evidence
                              >
                                {verification_refs_for(item.key).map((ref) => (
                                  <div key={`${item.key}-evidence-${ref.label}`}>
                                    <dt>{ref.label}</dt>
                                    <dd>
                                      <code>{ref.value}</code>
                                    </dd>
                                  </div>
                                ))}
                              </dl>
                            ) : null}
                          </article>
                        );
                      })}

                      {trace_state.has_more ? (
                        <button
                          type="button"
                          className="trace-more"
                          disabled={trace_state.loading}
                          onClick={load_more_trace}
                        >
                          {trace_state.loading ? "加载中…" : "加载更多（按游标续拉）"}
                        </button>
                      ) : null}
                    </div>
                  </>
                ) : null}
              </section>
            </div>

            {/* 变更：React ChangesZone（原 ChangeEvidencePanel 的同一口径） */}
            <div
              id="tracker-panel-changes"
              className="panel"
              role="tabpanel"
              aria-labelledby={panel_label("changes", classic_mode)}
              data-wb-panel="changes"
              style={panel_style(show_changes)}
            >
              <div data-wb-changes-panel style={{ display: "contents" }}>
                <ChangesZone task_id={task.id} onCount={set_change_evidence_count} />
              </div>
            </div>

            {/* 验证 */}
            <div
              id="tracker-panel-verify"
              className="panel"
              role="tabpanel"
              aria-labelledby={panel_label("verify", classic_mode)}
              data-wb-panel="verify"
              style={panel_style(show_verify)}
            >
              <section className="sect" data-wb-verify-section>
                <h3 className="sect__title">
                  校验结果
                  <span className="sect__hint">{verification_steps.length} 步</span>
                </h3>

                {!verification_items.length && !verification_steps.length ? (
                  <p className="sect__note" data-wb-verify-empty>
                    本次任务暂无校验证据
                  </p>
                ) : (
                  <>
                    <p className="sect__note">
                      通过 {verify_passed_count} · 未通过 {verify_failed_count}
                      {verify_superseded_count > 0 ? ` · 已修复 ${verify_superseded_count}` : ""}
                      {verify_other_count > 0 ? ` · 其它 ${verify_other_count}` : ""}
                    </p>
                    <button
                      type="button"
                      className="trace-fold"
                      aria-expanded={verify_detail_open}
                      onClick={() => set_verify_detail_open((open) => !open)}
                    >
                      <span
                        className={cn("trace-fold__arrow", verify_detail_open && "is-open")}
                        aria-hidden="true"
                      >
                        ▸
                      </span>
                      <span>{verify_detail_open ? "收起校验明细" : "展开校验明细"}</span>
                      <span className="trace-fold__meta">
                        {verification_items.length} 条事件
                      </span>
                    </button>
                  </>
                )}

                <div style={{ display: verify_detail_open ? undefined : "none" }}>
                  {verification_steps.length ? (
                    <div className="verify-steps" data-wb-verify-steps>
                      {verification_steps.map((row) => (
                        <div
                          key={`verify-step-${row.step_order}`}
                          className={`verify-step is-${row.tone}`}
                        >
                          <div className="verify-step__head">
                            <span className="verify-step__order">#{row.step_order}</span>
                            <span className="verify-step__desc">
                              {row.description || "（未命名步骤）"}
                            </span>
                            <span className="verify-step__badge">{row.label}</span>
                          </div>
                          {row.reason ? (
                            <p className="verify-step__reason">{row.reason}</p>
                          ) : null}
                          {row.refs.length ? (
                            <dl className="trace-card__refs">
                              {row.refs.map((ref) => (
                                <div key={`verify-step-${row.step_order}-${ref.label}`}>
                                  <dt>{ref.label}</dt>
                                  <dd>
                                    <code>{ref.value}</code>
                                  </dd>
                                </div>
                              ))}
                            </dl>
                          ) : null}
                        </div>
                      ))}
                    </div>
                  ) : null}

                  {verification_items.length ? (
                    <div className="trace-list" data-wb-verify-cards>
                      {verification_items.map((item) => (
                        <article
                          key={`verify-card-${item.key}`}
                          className={cn(
                            "trace-card",
                            `trace-card--${item.kind}`,
                            `is-${item.status}`,
                          )}
                          data-event-type={item.event_type}
                        >
                          <header className="trace-card__head">
                            <span className="trace-card__dot" aria-hidden="true" />
                            <span className="trace-card__title">{item.title}</span>
                            <span className="trace-card__badge">{item.status_label}</span>
                            {item.duration_ms != null ? (
                              <span className="trace-card__dur">
                                {fmt_trace_duration(item.duration_ms)}
                              </span>
                            ) : null}
                            {item.occurred_at ? (
                              <span className="trace-card__time">
                                {format_time_hm(item.occurred_at)}
                              </span>
                            ) : null}
                          </header>
                          {item.subtitle ? (
                            <p className="trace-card__sub">{item.subtitle}</p>
                          ) : null}
                          {verification_reason_for(item.key) ? (
                            <p className="trace-card__sub trace-card__verify-reason">
                              {verification_reason_for(item.key)}
                            </p>
                          ) : null}
                          {item.refs.length ? (
                            <dl className="trace-card__refs">
                              {item.refs.map((ref) => (
                                <div key={`verify-${item.key}-${ref.label}`}>
                                  <dt>{ref.label}</dt>
                                  <dd>
                                    <code>{ref.value}</code>
                                  </dd>
                                </div>
                              ))}
                            </dl>
                          ) : null}
                          {verification_refs_for(item.key).length ? (
                            <dl className="trace-card__refs trace-card__verify-refs">
                              {verification_refs_for(item.key).map((ref) => (
                                <div key={`verify-${item.key}-evidence-${ref.label}`}>
                                  <dt>{ref.label}</dt>
                                  <dd>
                                    <code>{ref.value}</code>
                                  </dd>
                                </div>
                              ))}
                            </dl>
                          ) : null}
                        </article>
                      ))}
                    </div>
                  ) : null}
                </div>
              </section>
            </div>

            {/* 产物 */}
            <div
              id="tracker-panel-outputs"
              className="panel"
              role="tabpanel"
              aria-labelledby={panel_label("outputs", classic_mode)}
              data-wb-panel="outputs"
              style={panel_style(show_outputs)}
            >
              <section className="sect">
                <h3 className="sect__title">
                  产出文件
                  <span className="sect__hint">{outputs.length} 个</span>
                </h3>
                {outputs_error ? (
                  <div className="alert">{outputs_error}</div>
                ) : !outputs.length ? (
                  <div className="sect__note">本次任务尚未产生文件。</div>
                ) : (
                  <ul className="files">
                    {outputs.map((o) => (
                      <li key={o.id}>
                        <button
                          type="button"
                          className="file"
                          title={o.file_name}
                          onClick={() => onPreview?.(o)}
                        >
                          <span className="file__type">{o.file_type || "file"}</span>
                          <span className="file__name">{o.file_name}</span>
                          {o.file_size ? (
                            <span className="file__size">{fmt_size(o.file_size)}</span>
                          ) : null}
                        </button>
                      </li>
                    ))}
                  </ul>
                )}
              </section>
            </div>

            {/* 上下文 */}
            <div
              id="tracker-panel-context"
              className="panel"
              role="tabpanel"
              aria-labelledby={panel_label("context", classic_mode)}
              data-wb-panel="context"
              style={panel_style(show_context)}
            >
              <section className="sect">
                <h3 className="sect__title">上下文构成</h3>
                <VueIsland component={load_context_pie} props={{ slices: context_slices }} />
                <button
                  type="button"
                  className="trace-fold"
                  aria-expanded={context_detail_open}
                  onClick={() => set_context_detail_open((open) => !open)}
                >
                  <span
                    className={cn("trace-fold__arrow", context_detail_open && "is-open")}
                    aria-hidden="true"
                  >
                    ▸
                  </span>
                  <span>{context_detail_open ? "收起上下文详情" : "展开上下文详情"}</span>
                </button>
                <dl
                  className="kv"
                  style={{ display: context_detail_open ? undefined : "none" }}
                >
                  <div>
                    <dt>Agent</dt>
                    <dd>{task.agent_name || "—"}</dd>
                  </div>
                  <div>
                    <dt>模型</dt>
                    <dd className="mono" title={task.model_name || "未设置"}>
                      {task.model_name || "—"}
                    </dd>
                  </div>
                  <div className="kv__wide">
                    <dt>技能</dt>
                    <dd className="skills">
                      {skill_names.length ? (
                        skill_names.map((name) => (
                          <span key={name} className="chip">
                            {name}
                          </span>
                        ))
                      ) : (
                        <>—</>
                      )}
                    </dd>
                  </div>
                  <div className="kv__wide">
                    <dt>工作区</dt>
                    <dd className="mono" title={task.workspace_path || "未设置"}>
                      {task.workspace_path || "—"}
                    </dd>
                  </div>
                  <div>
                    <dt>命令模式</dt>
                    <dd>{task.command_mode === "plan" ? "计划优先" : "自主完成"}</dd>
                  </div>
                  <div>
                    <dt>开始</dt>
                    <dd>{format_datetime(task.started_at, "—")}</dd>
                  </div>
                  <div>
                    <dt>完成</dt>
                    <dd>{format_datetime(task.completed_at, "—")}</dd>
                  </div>
                </dl>
              </section>
            </div>
          </>
        )}
      </div>

      {/* 操作区：常驻 tab 之外的底部，切 tab 不丢停止/重试/改计划 */}
      {task && !loading ? (
        <section className="sect sect--acts tracker__acts">
          <h3 className="sect__title">操作</h3>
          <div className="acts">
            {can_stop ? (
              <button
                type="button"
                className="act act--danger"
                disabled={stop_phase === "requested"}
                onClick={() => onStop?.()}
              >
                {stop_text}
              </button>
            ) : null}
            {can_retry ? (
              <button type="button" className="act" onClick={() => onRetry?.()}>
                重试任务
              </button>
            ) : null}
            <button
              type="button"
              className="act"
              disabled={!plan_editable}
              title={plan_editable ? "修改计划步骤" : "仅 planning 状态可改计划"}
              onClick={() => onEdit_plan?.()}
            >
              改计划
            </button>
          </div>
          <p className="sect__note">
            {plan_editable ? "计划尚未开始执行，可修改后再确认。" : "计划一旦开始执行即锁定。"}
          </p>
        </section>
      ) : null}
    </aside>
  );
}
