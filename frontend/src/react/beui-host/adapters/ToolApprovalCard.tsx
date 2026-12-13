/**
 * 工具审批适配器：把 Verbot 的 ToolPermissionRequest 投影为 beUI ToolApproval。
 *
 * 只做数据整形与状态映射，审批状态机、倒计时、重试仍由 Vue 侧
 * ToolPermissionDialog / InlineToolApproval 持有，避免第二套状态源。
 */
import {
  ToolApproval,
  ToolApprovalCode,
  type ToolApprovalParameter,
  type ToolApprovalStatus,
} from "@beui/components/agents/tool-approval";
import BeUISurface from "../BeUISurface";

export type VerbotApprovalStatus =
  | "requested"
  | "submitting"
  | "approved"
  | "denied"
  | "failed"
  | "expired";

export interface ToolApprovalCardProps {
  tool: string;
  command: string;
  workspace: string;
  risk: string;
  remainingSeconds: number;
  status: VerbotApprovalStatus;
  reason?: string;
  error?: string;
  onApprove: () => void;
  onAllowTask: () => void;
  onDeny: () => void;
}

export function map_status(status: VerbotApprovalStatus): ToolApprovalStatus {
  if (status === "requested") return "pending";
  if (status === "submitting") return "approving";
  if (status === "approved") return "approved";
  if (status === "failed") return "error";
  // denied / expired 都是终态且不再可操作；用 beUI 的 denied 语义承载
  return "denied";
}

const LABELS = {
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
  error: "提交失败",
};

export default function ToolApprovalCard({
  tool,
  command,
  workspace,
  risk,
  remainingSeconds,
  status,
  reason = "",
  error = "",
  onApprove,
  onAllowTask,
  onDeny,
}: ToolApprovalCardProps) {
  const parameters: ToolApprovalParameter[] = [
    {
      id: "command",
      label: "命令",
      value: <ToolApprovalCode code={command || "（无命令参数）"} />,
    },
    { id: "workspace", label: "工作区", value: workspace || "—" },
    { id: "risk", label: "风险", value: risk || "未标注" },
    { id: "remaining", label: "剩余", value: `${Math.max(0, remainingSeconds)}s` },
  ];

  const description =
    status === "expired"
      ? `审批已过期（${error || "已超时"}），该命令不会执行。`
      : status === "failed"
        ? `提交失败：${error || "未知错误"}`
        : reason;

  return (
    <BeUISurface className="h-auto w-full">
      <ToolApproval
        tool={tool || "tool"}
        className="vb-touch-actions"
        title="Agent 请求在本机执行命令"
        description={description}
        parameters={parameters}
        status={map_status(status)}
        defaultOpen
        onApprove={onApprove}
        onAlwaysAllow={onAllowTask}
        onDeny={onDeny}
        labels={LABELS}
      />
    </BeUISurface>
  );
}
