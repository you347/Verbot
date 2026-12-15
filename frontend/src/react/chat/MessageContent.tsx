/**
 * 助手消息内容渲染（React 区域）。
 *
 * 能力：
 *   - GFM：表格、有序/无序/嵌套列表、行内代码、加粗、代码围栏、链接（react-markdown + remark-gfm）
 *   - 行内文件路径 chip：点击回调交给右侧面板定位打开
 *   - 链接 / 裸 URL：拦截点击，交给右侧面板 Web 标签，不跳出当前页
 *   - terminal / diff 结构化块：出现在正文原始位置
 *   - 每条消息末尾的产物折叠栏（默认收起）
 *   - 流式阶段缓冲未闭合的围栏与表格，避免闪烁
 *
 * 不启用 rehype-raw，默认保持安全。
 */
import { useMemo, useState, type ReactElement, type ReactNode } from "react";
import ReactMarkdown from "react-markdown";
import remarkGfm from "remark-gfm";
import {
  ChevronDown,
  ChevronRight,
  ExternalLink,
  FileCode2,
  FileText,
} from "lucide-react";
import { CodeBlock } from "@beui/components/agents/code-block";
import type { AgentCodeLanguage } from "@beui/components/agents/agent-code";
import BeUISurface from "@/react/beui-host/BeUISurface";
import DiffView from "@/react/beui-host/adapters/DiffView";
import TerminalResult from "@/react/beui-host/adapters/TerminalResult";
import {
  match_file_path,
  parse_message_blocks,
  type ArtifactFile,
  type Block,
  type DiffLine,
} from "./types";
import "./message-content.css";

export interface TerminalOpenPayload {
  command: string;
  output: string;
  exitCode?: number;
}

export interface MessageContentProps {
  content: string;
  metadata?: Record<string, unknown>;
  streaming?: boolean;
  /** 按 task_id 从 changes 接口映射出的后端文件变更 */
  changes_artifacts?: ArtifactFile[];
  on_open_link?: (url: string) => void;
  on_open_file?: (path: string, line?: number) => void;
  on_open_diff?: (path: string, language: string, lines: DiffLine[]) => void;
  on_open_terminal?: (payload: TerminalOpenPayload) => void;
}

const CODE_LABELS = {
  writing: "写入中",
  ready: "已就绪",
  copy: "复制代码",
  copied: "已复制",
};

function map_language(raw: string): AgentCodeLanguage {
  const lang = raw.toLowerCase();
  if (lang === "ts" || lang === "typescript" || lang === "tsx" || lang === "jsx") {
    return lang === "ts" ? "typescript" : "tsx";
  }
  if (lang === "js" || lang === "javascript" || lang === "vue" || lang === "html" || lang === "css") {
    return "tsx";
  }
  if (lang === "json" || lang === "jsonc") return "json";
  if (lang === "sh" || lang === "bash" || lang === "zsh" || lang === "shell" || lang === "console") {
    return "bash";
  }
  if (lang === "diff" || lang === "patch") return "diff";
  return "text";
}

function extract_text(node: ReactNode): string {
  if (node == null || typeof node === "boolean") return "";
  if (typeof node === "string" || typeof node === "number") return String(node);
  if (Array.isArray(node)) return node.map(extract_text).join("");
  if (typeof node === "object" && "props" in node) {
    const el = node as ReactElement<{ children?: ReactNode }>;
    return extract_text(el.props?.children);
  }
  return "";
}

/** 从 <pre> 的子元素提取代码正文与语言，避免把代码块误当行内代码 */
function extract_pre(children: ReactNode): { code: string; lang: string } {
  let lang = "text";
  const walk = (node: ReactNode): string => {
    if (node == null || typeof node === "boolean") return "";
    if (typeof node === "string" || typeof node === "number") return String(node);
    if (Array.isArray(node)) return node.map(walk).join("");
    if (typeof node === "object" && "props" in node) {
      const el = node as ReactElement<{ className?: string; children?: ReactNode }>;
      const cls = el.props?.className ?? "";
      const match = /language-([\w+#.-]+)/.exec(cls);
      if (match) lang = match[1];
      return walk(el.props?.children);
    }
    return "";
  };
  const code = walk(children).replace(/\n$/, "");
  return { code, lang };
}

function MarkdownBlock({
  text,
  on_open_link,
  on_open_file,
}: {
  text: string;
  on_open_link?: (url: string) => void;
  on_open_file?: (path: string, line?: number) => void;
}) {
  return (
    <div className="vb-md">
      <ReactMarkdown
        remarkPlugins={[remarkGfm]}
        components={{
          a({ href, children }) {
            const url = href ?? "";
            return (
              <a
                href={url || "#"}
                title={url}
                onClick={(event) => {
                  event.preventDefault();
                  event.stopPropagation();
                  if (url) on_open_link?.(url);
                }}
              >
                {children}
              </a>
            );
          },
          code({ className, children }) {
            const raw = extract_text(children);
            const file = match_file_path(raw);
            if (file && on_open_file) {
              return (
                <button
                  type="button"
                  className="vb-file-chip"
                  title={`在右侧面板打开 ${raw}`}
                  onClick={(event) => {
                    event.preventDefault();
                    event.stopPropagation();
                    on_open_file(file.path, file.line);
                  }}
                >
                  <FileCode2 size={12} className="vb-file-chip__icon" />
                  <span>{raw}</span>
                </button>
              );
            }
            return (
              <code className={className ? `${className} vb-inline-code` : "vb-inline-code"}>
                {children}
              </code>
            );
          },
          pre({ children }) {
            const { code, lang } = extract_pre(children);
            return (
              <CodeBlock
                code={code}
                language={map_language(lang)}
                filename={lang && lang !== "text" ? lang : undefined}
                status="complete"
                maxHeight={420}
                wrap
                labels={CODE_LABELS}
              />
            );
          },
          table({ children }) {
            return (
              <div className="vb-md-table-wrap">
                <table>{children}</table>
              </div>
            );
          },
        }}
      >
        {text}
      </ReactMarkdown>
    </div>
  );
}

function ArtifactsBar({
  files,
  on_open_file,
}: {
  files: ArtifactFile[];
  on_open_file?: (path: string, line?: number) => void;
}) {
  const [open, set_open] = useState(false);
  const added = files.reduce((sum, file) => sum + file.added, 0);
  const removed = files.reduce((sum, file) => sum + file.removed, 0);
  const first = files[0];

  return (
    <div className="vb-artifacts">
      <div className="vb-artifacts__bar">
        <button
          type="button"
          className="vb-artifacts__toggle"
          aria-expanded={open}
          onClick={() => set_open((value) => !value)}
        >
          <FileText size={14} />
          <span className="vb-artifacts__count">{files.length} 个文件已更改</span>
          {open ? <ChevronDown size={14} /> : <ChevronRight size={14} />}
          <span className="vb-artifacts__added">+{added}</span>
          <span className="vb-artifacts__removed">-{removed}</span>
        </button>
        <span className="vb-artifacts__divider" />
        <button
          type="button"
          className="vb-artifacts__open"
          title={first ? `在面板打开 ${first.path}` : "在面板查看变更"}
          onClick={() => {
            if (first) on_open_file?.(first.path, first.line);
            else set_open(true);
          }}
        >
          在面板打开
          <ExternalLink size={12} />
        </button>
      </div>
      {open ? (
        <div className="vb-artifacts__list">
          {files.length === 0 ? (
            <div className="vb-artifacts__empty">本次回复没有文件变更</div>
          ) : (
            files.map((file) => (
              <button
                key={file.path}
                type="button"
                className="vb-artifacts__row"
                title={`打开 ${file.path}`}
                onClick={() => on_open_file?.(file.path, file.line)}
              >
                <span className="vb-artifacts__path">{file.path}</span>
                <span className="vb-artifacts__added">+{file.added}</span>
                <span className="vb-artifacts__removed">-{file.removed}</span>
              </button>
            ))
          )}
        </div>
      ) : null}
    </div>
  );
}

function render_block(
  block: Block,
  index: number,
  props: MessageContentProps
) {
  if (block.kind === "markdown") {
    return (
      <MarkdownBlock
        key={`md-${index}`}
        text={block.text}
        on_open_link={props.on_open_link}
        on_open_file={props.on_open_file}
      />
    );
  }
  if (block.kind === "terminal") {
    return (
      <div key={`terminal-${index}`} className="vb-block">
        <TerminalResult
          command={block.command}
          stdout={block.output}
          exit_code={block.exitCode ?? null}
        />
        <div className="vb-block__actions">
          <button
            type="button"
            className="vb-block__open"
            onClick={() =>
              props.on_open_terminal?.({
                command: block.command,
                output: block.output,
                exitCode: block.exitCode,
              })
            }
          >
            在面板打开
            <ExternalLink size={12} />
          </button>
        </div>
      </div>
    );
  }
  if (block.kind === "diff") {
    return (
      <div key={`diff-${index}`} className="vb-block">
        <DiffView
          file={block.path}
          rows={block.lines.map((line) => ({
            kind: line.type === "add" ? "add" : line.type === "del" ? "del" : "same",
            left_no: line.oldLine ?? null,
            right_no: line.newLine ?? null,
            text: line.content,
          }))}
        />
        <div className="vb-block__actions">
          <button
            type="button"
            className="vb-block__open"
            onClick={() => props.on_open_diff?.(block.path, block.language, block.lines)}
          >
            在面板打开
            <ExternalLink size={12} />
          </button>
        </div>
      </div>
    );
  }
  return (
    <ArtifactsBar
      key={`artifacts-${index}`}
      files={block.files}
      on_open_file={props.on_open_file}
    />
  );
}

export default function MessageContent({
  content,
  metadata,
  streaming = false,
  changes_artifacts,
  ...rest
}: MessageContentProps) {
  const parsed = useMemo(
    () => parse_message_blocks(content ?? "", metadata, streaming, changes_artifacts),
    [content, metadata, streaming, changes_artifacts]
  );

  return (
    <BeUISurface className="h-auto w-full">
      <div className="flex flex-col">
        {parsed.blocks.map((block, index) => render_block(block, index, { content, metadata, streaming, ...rest }))}
      </div>
    </BeUISurface>
  );
}
