/**
 * 版本对比适配器：beUI FileDiff。
 *
 * 行数据由 Vue 侧的 diff 算法产出（含折叠已展开的行），这里只做字段改名：
 *   add → added / del → removed / same → context。
 */
import { FileDiff, type FileDiffLine } from "@beui/components/agents/file-diff";
import type { AgentCodeLanguage } from "@beui/components/agents/agent-code";
import BeUISurface from "../BeUISurface";

export interface DiffRowInput {
  kind: "same" | "add" | "del";
  left_no: number | null;
  right_no: number | null;
  text: string;
}

export interface DiffViewProps {
  file: string;
  rows: DiffRowInput[];
  language?: AgentCodeLanguage;
  copyText?: string;
}

const LABELS = {
  applying: "应用中",
  applied: "已应用变更",
  changes: "文件变更",
  copy: "复制差异",
  copied: "已复制",
};

const KIND_MAP = {
  same: "context",
  add: "added",
  del: "removed",
} as const;

export default function DiffView({ file, rows, language = "text", copyText }: DiffViewProps) {
  const lines: FileDiffLine[] = rows.map((row, index) => ({
    id: `${index}-${row.kind}`,
    type: KIND_MAP[row.kind],
    oldLine: row.left_no ?? undefined,
    newLine: row.right_no ?? undefined,
    content: row.text,
  }));

  return (
    <BeUISurface className="h-auto w-full">
      <FileDiff
        file={file}
        lines={lines}
        status="complete"
        language={language}
        maxHeight={520}
        copyText={copyText}
        labels={LABELS}
      />
    </BeUISurface>
  );
}
