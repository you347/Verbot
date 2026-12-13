/**
 * 文本/代码文件预览适配器：beUI CodeBlock。
 *
 * 语言只从 beUI 支持的 6 种里挑（bash/diff/json/text/tsx/typescript），
 * 其余扩展名一律按 text 处理，避免 shiki 加载不存在的语法。
 */
import { CodeBlock } from "@beui/components/agents/code-block";
import type { AgentCodeLanguage } from "@beui/components/agents/agent-code";
import BeUISurface from "../BeUISurface";

export interface FileCodeProps {
  code: string;
  filename: string;
  /** 由 Vue 侧算好的语言（已收敛到 beUI 支持集合） */
  language?: AgentCodeLanguage;
  /** 内容是否被后端截断（512KB 上限） */
  truncated?: boolean;
}

const LABELS = {
  writing: "写入中",
  ready: "已就绪",
  copy: "复制代码",
  copied: "已复制",
};

export default function FileCode({
  code,
  filename,
  language = "text",
  truncated = false,
}: FileCodeProps) {
  return (
    <BeUISurface className="h-auto w-full">
      <CodeBlock
        code={code}
        language={language}
        filename={truncated ? `${filename}（仅前 512KB）` : filename}
        status="complete"
        maxHeight={1200}
        wrap
        labels={LABELS}
      />
    </BeUISurface>
  );
}
