/**
 * 文本/代码文件预览适配器：beUI CodeBlock。
 *
 * 语言只从 beUI 支持的 6 种里挑（bash/diff/json/text/tsx/typescript），
 * 其余扩展名一律按 text 处理，避免 shiki 加载不存在的语法。
 */
import { useEffect, useRef } from "react";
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
  /** 需要着色的定位行（1-based） */
  highlightLine?: number;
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
  highlightLine,
}: FileCodeProps) {
  const hostRef = useRef<HTMLDivElement>(null);

  // 定位行尽量滚到可视区中间（beUI 内部不给行号加 data 属性，只按高亮样式找）
  useEffect(() => {
    if (!highlightLine || !Number.isFinite(highlightLine)) return;
    const host = hostRef.current;
    if (!host) return;
    const frame = requestAnimationFrame(() => {
      const line = host.querySelector<HTMLElement>('[class*="bg-blue-500"]');
      const viewport = line?.closest<HTMLElement>(".overflow-auto");
      if (!line || !viewport) return;
      const top = line.offsetTop - viewport.clientHeight / 2 + line.clientHeight / 2;
      viewport.scrollTop = Math.max(0, top);
    });
    return () => cancelAnimationFrame(frame);
  }, [highlightLine, code]);

  return (
    <div ref={hostRef}>
      <BeUISurface className="h-auto w-full">
        <CodeBlock
          code={code}
          language={language}
          filename={truncated ? `${filename}（仅前 512KB）` : filename}
          status="complete"
          maxHeight={1200}
          wrap
          highlightLines={highlightLine ? [highlightLine] : undefined}
          labels={LABELS}
        />
      </BeUISurface>
    </div>
  );
}
