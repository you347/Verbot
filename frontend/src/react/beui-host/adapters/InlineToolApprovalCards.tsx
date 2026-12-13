/**
 * 内联工具审批适配器：把 InlineToolApproval.vue 计算好的行投影为 beUI ToolApproval。
 *
 * Vue 侧继续持有倒计时、排序、本地过期降级、失败重试与回执状态机；
 * 这里只渲染，不取数、不写 store，避免出现第二套状态源。
 * `data-inline-*` 仅作为行为测试的稳定锚点，不参与样式。
 */
import {
  ToolApproval,
  type ToolApprovalParameter,
  type ToolApprovalMessages
} from "@beui/components/agents/tool-approval";
import BeUISurface from "../BeUISurface";
import { map_status, type VerbotApprovalStatus } from "./ToolApprovalCard";

export type InlineApprovalDecision = "deny" | "allow_task" | "allow_once";

export interface InlineApprovalRow {
  request_id: string;
  tool: string;
  /** 已合并本地过期降级后的状态 */
  status: VerbotApprovalStatus;
  args_text: string;
  workspace: string;
  /** 已格式化的风险文案，如「高（high）」 */
  risk: string;
  remaining_seconds: number;
  reason: string;
  error: string;
}

export interface InlineToolApprovalCardsProps {
  rows: InlineApprovalRow[];
  queue_count: number;
  expired_count: number;
  other_tasks_count: number;
  on_decide: (request_id: string, decision: InlineApprovalDecision) => void;
  on_retry: (request_id: string) => void;
}

const BASE_LABELS: Partial<ToolApprovalMessages> = {
  title: "Agent 请求在本机执行命令",
  viewDetails: "查看命令详情",
  allowOnce: "允许一次",
  alwaysAllow: "本任务内允许",
  deny: "拒绝",
  pending: "待审批",
  approving: "提交中",
  approved: "已允许",
  denied: "已拒绝",
  running: "执行中",
  complete: "已完成",
  error: "提交失败"
};

function status_label(status: VerbotApprovalStatus): string {
  switch (status) {
    case "submitting":
      return "提交中";
    case "approved":
      return "已允许";
    case "denied":
      return "已拒绝";
    case "failed":
      return "提交失败";
    case "expired":
      return "已过期";
    default:
      return "待审批";
  }
}

export default function InlineToolApprovalCards({
  rows,
  queue_count,
  expired_count,
  other_tasks_count,
  on_decide,
  on_retry
}: InlineToolApprovalCardsProps) {
  return (
    <BeUISurface className="h-auto w-full">
      <section
        data-inline-approval
        aria-label="本任务操作许可"
        className="flex flex-col gap-2 rounded-xl border border-amber-500/40 bg-amber-500/[0.08] p-3"
      >
        <header className="flex flex-wrap items-center gap-2">
          <span className="text-[13px] font-semibold text-foreground">操作许可 · 本任务</span>
          {queue_count > 1 ? (
            <span
              data-inline-count
              className="rounded-full border border-amber-500/40 px-2 py-0.5 text-[11px] leading-4 text-amber-600 dark:text-amber-400"
            >
              还有 {queue_count - 1} 个待审批
            </span>
          ) : null}
          {expired_count > 0 ? (
            <span
              data-inline-expired-count
              className="rounded-full border border-rose-500/40 px-2 py-0.5 text-[11px] leading-4 text-rose-600 dark:text-rose-400"
            >
              已过期 {expired_count} 个
            </span>
          ) : null}
        </header>

        {rows.map((row) => {
          const labels = {
            ...BASE_LABELS,
            // 过期与拒绝都映射到 beUI 的 denied 终态，文案按真实状态区分
            denied: row.status === "expired" ? "已过期" : "已拒绝"
          };
          const parameters: ToolApprovalParameter[] = [
            {
              id: "command",
              label: "命令",
              value: (
                <pre
                  data-inline-args
                  className="m-0 max-h-[148px] overflow-y-auto whitespace-pre-wrap break-words rounded-md border border-border/50 bg-muted/30 px-2.5 py-2 font-mono text-xs leading-relaxed text-foreground/85"
                >
                  {row.args_text}
                </pre>
              )
            },
            { id: "workspace", label: "工作区", value: row.workspace || "—" },
            { id: "risk", label: "风险", value: row.risk || "未标注" },
            { id: "remaining", label: "剩余", value: `${Math.max(0, row.remaining_seconds)}s` }
          ];

          return (
            <article
              key={row.request_id}
              data-request-id={row.request_id}
              data-inline-status={status_label(row.status)}
              className="flex flex-col gap-2 rounded-lg border border-border/60 bg-background/60 p-3"
            >
              <ToolApproval
                tool={row.tool || "tool"}
                className="vb-touch-actions"
                parameters={parameters}
                status={map_status(row.status)}
                defaultOpen
                onApprove={() => on_decide(row.request_id, "allow_once")}
                onAlwaysAllow={() => on_decide(row.request_id, "allow_task")}
                onDeny={() => on_decide(row.request_id, "deny")}
                labels={labels}
              />

              {row.status === "submitting" ? (
                <p data-inline-submitting className="m-0 text-xs text-muted-foreground">
                  正在提交，请勿重复点击…
                </p>
              ) : null}

              {row.reason ? (
                <p data-inline-reason className="m-0 text-xs text-muted-foreground">
                  服务端说明：{row.reason}
                </p>
              ) : null}

              {row.status === "failed" ? (
                <p
                  data-inline-error
                  className="m-0 text-xs text-rose-600 dark:text-rose-400"
                >
                  提交失败：{row.error || "未知错误"}
                  <button
                    type="button"
                    data-inline-retry
                    onClick={() => on_retry(row.request_id)}
                    className="ml-2 inline-flex min-h-11 items-center justify-center rounded-md border border-rose-500/45 px-2.5 py-0.5 text-xs text-rose-600 transition-colors hover:bg-rose-500/10 md:min-h-0 dark:text-rose-400"
                  >
                    重试
                  </button>
                </p>
              ) : null}

              {row.status === "expired" ? (
                <p data-inline-expired className="m-0 text-xs text-rose-600 dark:text-rose-400">
                  审批已过期（{row.error || "已超时"}），该命令不会执行。
                </p>
              ) : null}
            </article>
          );
        })}

        {other_tasks_count > 0 ? (
          <p data-inline-other-hint className="m-0 text-[11px] text-muted-foreground">
            其他任务的待审批见「需要我」（{other_tasks_count} 条）。
          </p>
        ) : null}
      </section>
    </BeUISurface>
  );
}
