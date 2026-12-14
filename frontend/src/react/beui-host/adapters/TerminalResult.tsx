/**
 * 终端输出适配器：把 Verbot 的一次命令执行结果交给 beUI 的 ToolResult。
 *
 * 只做数据整形，不做取数与状态机：命令、退出码、耗时、是否截断全部由 Vue 侧传入。
 */
import { ToolResult, ToolResultOutput } from "@beui/components/agents/tool-result";
import BeUISurface from "../BeUISurface";

export interface TerminalResultProps {
  command: string;
  stdout?: string;
  stderr?: string;
  exit_code?: number | null;
  elapsed_ms?: number;
  timed_out?: boolean;
  truncated?: boolean;
  running?: boolean;
  error?: string;
}

const LABELS = {
  running: "执行中",
  success: "已完成",
  error: "失败",
  cancelled: "已取消",
  copy: "复制输出",
  copied: "已复制",
  retry: "重新运行",
};

function fmt_duration(ms: number): string {
  return ms >= 1000 ? `${(ms / 1000).toFixed(1)}s` : `${ms}ms`;
}

export default function TerminalResult({
  command,
  stdout = "",
  stderr = "",
  exit_code = null,
  elapsed_ms = 0,
  timed_out = false,
  truncated = false,
  running = false,
  error = "",
}: TerminalResultProps) {
  const failed = !running && (!!error || timed_out || (exit_code ?? 0) !== 0);
  const status = running ? "running" : failed ? "error" : "success";

  const meta = running
    ? "执行中…"
    : [
        exit_code === null ? "" : `exit ${exit_code}`,
        elapsed_ms > 0 ? fmt_duration(elapsed_ms) : "",
        timed_out ? "超时" : "",
        truncated ? "输出已截断" : "",
      ]
        .filter(Boolean)
        .join(" · ");

  const output = [stdout, stderr].filter((part) => part && part.trim()).join("\n");

  return (
    <BeUISurface className="h-auto w-full">
      <ToolResult
        tool="shell"
        title={command}
        status={status}
        kind="terminal"
        meta={meta}
        copyText={output || command}
        labels={LABELS}
        defaultOpen
        /* 终端输出是主体内容，完成后不允许自动折叠 */
        collapseOnComplete={false}
        maxHeight={320}
      >
        <ToolResultOutput language="bash">{output || error || "（无输出）"}</ToolResultOutput>
      </ToolResult>
    </BeUISurface>
  );
}
