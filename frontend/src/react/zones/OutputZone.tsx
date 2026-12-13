/**
 * 产出文件预览（React 区域 · 步骤 3-4）。
 *
 * 与原 OutputFileView.vue 同一数据口径：
 *   - 文本走 GET /outputs/{id}/content，交给 beUI CodeBlock；
 *   - Office 走 GET /outputs/{id}/preview（docx 段落/表格、xlsx 多工作表）；
 *   - 图片 / PDF 走 download blob → object URL，卸载与切换时 revoke；
 *   - HTML 产出下载后按文本解码，用 sandbox iframe srcdoc 渲染。
 * 不消费 file_path，不伪造内容；失败原因原样展示。
 */
import { useEffect, useMemo, useRef, useState } from "react";
import { useReducedMotion } from "motion/react";
import {
  Alert,
  AlertContent,
  AlertDescription,
  AlertIcon,
  AlertTitle,
} from "@beui/components/motion/alert";
import { Loader } from "@beui/components/motion/loader";
import { cn } from "@beui/lib/utils";
import FileCode from "@/react/beui-host/adapters/FileCode";
import { use_verbot_theme } from "@/react/host/useTheme";
import {
  download_blob,
  download_error_message,
  getOutputContent,
  getOutputPreview,
  output_preview_kind,
  type OutputDocxBlock,
  type OutputItem,
  type OutputPreviewData,
} from "@/api/resource";

export interface OutputZoneProps {
  output: OutputItem;
  onDownload?: (output: OutputItem) => void;
}

type CodeLanguage = "bash" | "diff" | "json" | "text" | "tsx" | "typescript";

function is_text(type: string | null | undefined): boolean {
  return ["txt", "md", "json", "csv", "log"].includes((type || "").toLowerCase());
}

function is_image(type: string | null | undefined): boolean {
  const t = (type || "").toLowerCase();
  return t === "image" || ["png", "jpg", "jpeg", "gif", "webp", "svg"].includes(t);
}

function is_pdf(type: string | null | undefined): boolean {
  return (type || "").toLowerCase() === "pdf";
}

function heading_level(style: string | null | undefined): number {
  if (!style) return 0;
  const s = style.trim().toLowerCase();
  if (s === "title") return 1;
  const match = s.match(/^(?:heading|标题)\s*([1-6])$/);
  return match ? Number(match[1]) : 0;
}

const PARAGRAPH_BASE =
  "m-0 mb-2 whitespace-pre-wrap break-words text-[13px] leading-[1.7] text-vb-text";
const HEADING_SIZE: Record<number, string> = {
  1: "text-[17px]",
  2: "text-[15px]",
  3: "text-[14px]",
  4: "text-[14px]",
  5: "text-[14px]",
  6: "text-[14px]",
};

function paragraph_class(style: string | null | undefined): string {
  const level = heading_level(style);
  if (!level) return PARAGRAPH_BASE;
  return cn(PARAGRAPH_BASE, "mt-3.5 font-semibold", HEADING_SIZE[level]);
}

function code_language_of(file_name: string): CodeLanguage {
  const name = (file_name || "").toLowerCase();
  const ext = name.includes(".") ? name.slice(name.lastIndexOf(".") + 1) : "";
  if (ext === "json") return "json";
  if (ext === "diff" || ext === "patch") return "diff";
  if (["sh", "bash", "zsh", "ps1", "bat", "cmd"].includes(ext)) return "bash";
  if (ext === "ts") return "typescript";
  if (["tsx", "jsx", "js", "mjs", "cjs", "vue"].includes(ext)) return "tsx";
  return "text";
}

function LoadingRow({ label = "加载中…" }: { label?: string }) {
  const reduce = useReducedMotion();
  return (
    <div className="flex flex-1 items-center justify-center gap-2 px-3 py-4 text-[12px] text-vb-text-3">
      {reduce ? null : <Loader variant="dots" size={12} label={label} />}
      <span>{label}</span>
    </div>
  );
}

function ErrorAlert({ text }: { text: string }) {
  return (
    <Alert variant="destructive" open className="m-2 p-3">
      <AlertIcon />
      <AlertContent>
        <AlertTitle className="text-[12px]">预览失败</AlertTitle>
        <AlertDescription className="text-[11px] leading-relaxed">{text}</AlertDescription>
      </AlertContent>
    </Alert>
  );
}

export default function OutputZone({ output, onDownload }: OutputZoneProps) {
  // beUI 主题令牌都收在 .vb-beui 下，区域根节点必须自己挂上作用域与深色类
  const theme = use_verbot_theme();
  const [content, set_content] = useState("");
  const [content_loading, set_content_loading] = useState(false);
  const [content_error, set_content_error] = useState("");

  const [office_data, set_office_data] = useState<OutputPreviewData | null>(null);
  const [office_loading, set_office_loading] = useState(false);
  const [office_error, set_office_error] = useState("");
  const [active_sheet, set_active_sheet] = useState(0);

  const [binary_url, set_binary_url_state] = useState("");
  const [binary_loading, set_binary_loading] = useState(false);
  const [binary_error, set_binary_error] = useState("");
  const binary_url_ref = useRef("");
  const binary_seq = useRef(0);
  /** 文本 / Office / HTML 共用切换序列：旧请求不得覆盖新产出 */
  const content_seq = useRef(0);

  const office_kind = output_preview_kind(output?.file_type);
  const code_language = useMemo(() => code_language_of(output?.file_name || ""), [output?.file_name]);
  const is_html = useMemo(() => {
    const name = (output?.file_name || "").toLowerCase();
    return name.endsWith(".html") || name.endsWith(".htm");
  }, [output?.file_name]);
  const active_sheet_data = office_data?.xlsx?.sheets?.[active_sheet] ?? null;

  function set_binary_url(next: string): void {
    binary_url_ref.current = next;
    set_binary_url_state(next);
  }

  function release_binary(): void {
    if (binary_url_ref.current) {
      URL.revokeObjectURL(binary_url_ref.current);
    }
    set_binary_url("");
  }

  function invalidate_binary(): void {
    binary_seq.current += 1;
    release_binary();
  }

  async function load_text(): Promise<void> {
    const seq = ++content_seq.current;
    set_content_loading(true);
    set_content_error("");
    set_content("");
    try {
      const data = await getOutputContent(output.id);
      if (seq !== content_seq.current) return;
      set_content(data.content);
      if (data.truncated) {
        set_content_error(`文件 ${Math.round(data.size_bytes / 1024)} KB，仅显示前 512 KB`);
      }
    } catch (e) {
      if (seq !== content_seq.current) return;
      set_content_error(
        e instanceof Error && e.message ? e.message : "该文件不支持文本预览"
      );
    } finally {
      if (seq === content_seq.current) set_content_loading(false);
    }
  }

  async function load_office(): Promise<void> {
    const seq = ++content_seq.current;
    set_office_loading(true);
    set_office_error("");
    set_office_data(null);
    set_active_sheet(0);
    try {
      const data = await getOutputPreview(output.id);
      if (seq !== content_seq.current) return;
      set_office_data(data);
      set_active_sheet(0);
    } catch (e) {
      if (seq !== content_seq.current) return;
      set_office_error(e instanceof Error && e.message ? e.message : "该文件无法预览");
    } finally {
      if (seq === content_seq.current) set_office_loading(false);
    }
  }

  async function load_binary(seq: number): Promise<void> {
    set_binary_loading(true);
    set_binary_error("");
    try {
      const blob = await download_blob(output);
      if (seq !== binary_seq.current) return;
      set_binary_url(URL.createObjectURL(blob));
    } catch (error) {
      if (seq !== binary_seq.current) return;
      set_binary_error(download_error_message(error));
    } finally {
      if (seq === binary_seq.current) set_binary_loading(false);
    }
  }

  async function load_html(): Promise<void> {
    const seq = ++content_seq.current;
    set_content_loading(true);
    set_content_error("");
    set_content("");
    try {
      // HTML 不在产出文本白名单内：走原始下载后按文本解码
      const blob = await download_blob(output);
      if (seq !== content_seq.current) return;
      set_content(await blob.text());
    } catch (e) {
      if (seq !== content_seq.current) return;
      set_content_error(download_error_message(e));
    } finally {
      if (seq === content_seq.current) set_content_loading(false);
    }
  }

  function load(): void {
    // 任何产出切换都先取消上一轮文本/Office/HTML 请求的写回
    content_seq.current += 1;
    invalidate_binary();
    set_binary_loading(false);
    set_binary_error("");
    if (!output) return;
    if (is_html) {
      void load_html();
    } else if (is_text(output.file_type)) {
      void load_text();
    } else if (office_kind) {
      void load_office();
    } else if (is_image(output.file_type) || is_pdf(output.file_type)) {
      void load_binary(binary_seq.current);
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }

  useEffect(() => {
    load();
    return () => invalidate_binary();
    // 产出切换时重新加载并释放旧的 object URL
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [output.id]);

  function on_binary_render_error(): void {
    release_binary();
    set_binary_error("图片无法预览（文件可能损坏）");
  }

  const button_class =
    "h-6 shrink-0 rounded-full border border-vb-border-strong px-2 text-[11px] text-vb-text-2 transition-colors hover:bg-vb-surface-hover hover:text-vb-text";

  function render_docx_block(block: OutputDocxBlock, index: number) {
    if (block.type === "paragraph") {
      return (
        <p key={index} className={paragraph_class(block.style)}>
          {block.text}
        </p>
      );
    }
    return (
      <div key={index} className="my-2 max-w-full overflow-auto rounded-vb-sm border border-vb-border">
        <table className="border-collapse text-[11px] text-vb-text">
          <tbody>
            {(block.rows || []).map((row, row_index) => (
              <tr key={row_index}>
                {row.map((cell, cell_index) => (
                  <td
                    key={cell_index}
                    className="max-w-[220px] whitespace-pre-wrap break-words border border-vb-border px-2 py-1 align-top"
                  >
                    {cell}
                  </td>
                ))}
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    );
  }

  return (
    <div
      className={cn(
        "vb-beui flex min-h-0 flex-1 flex-col bg-vb-bg",
        theme === "dark" && "dark",
      )}
    >
      <div className="flex shrink-0 items-center gap-2 border-b border-vb-border px-2.5 py-1.5">
        <span
          className="min-w-0 flex-1 truncate text-[12px] font-medium text-vb-text"
          title={output.file_name}
        >
          {output.file_name}
        </span>
        <span className="shrink-0 rounded-[4px] bg-vb-surface-2 px-1.5 text-[10px] uppercase leading-[18px] text-vb-text-3">
          {output.file_type || "file"}
        </span>
        <button type="button" onClick={load} className={button_class}>
          刷新
        </button>
        <button type="button" onClick={() => onDownload?.(output)} className={button_class}>
          下载
        </button>
      </div>

      <div className="flex min-h-0 flex-1 flex-col overflow-hidden">
        {is_html ? (
          <div className="flex min-h-0 flex-1 flex-col">
            {content_loading ? (
              <LoadingRow label="加载 HTML 预览中…" />
            ) : content_error && !content ? (
              <ErrorAlert text={content_error} />
            ) : !content ? (
              <div className="flex flex-1 items-center justify-center text-[12px] text-vb-text-3">
                HTML 内容为空
              </div>
            ) : (
              <>
                {content_error ? (
                  <p className="mx-2.5 mt-2 rounded-vb-sm bg-[color-mix(in_srgb,var(--st-waiting)_14%,transparent)] px-2.5 py-1.5 text-[11px] text-vb-text-2">
                    {content_error}
                  </p>
                ) : null}
                <iframe
                  className="min-h-0 w-full flex-1 border-0 bg-white"
                  srcDoc={content}
                  sandbox="allow-scripts allow-forms allow-modals allow-popups"
                  title="HTML 预览"
                />
              </>
            )}
          </div>
        ) : is_text(output.file_type) ? (
          <div className="flex min-h-0 flex-1 flex-col">
            {content_loading ? (
              <LoadingRow />
            ) : content_error && !content ? (
              <ErrorAlert text={content_error} />
            ) : (
              <>
                {content_error ? (
                  <p className="mx-2.5 mt-2 rounded-vb-sm bg-[color-mix(in_srgb,var(--st-waiting)_14%,transparent)] px-2.5 py-1.5 text-[11px] text-vb-text-2">
                    {content_error}
                  </p>
                ) : null}
                <FileCode code={content} filename={output.file_name} language={code_language} />
              </>
            )}
          </div>
        ) : office_kind ? (
          <div className="flex min-h-0 flex-1 flex-col overflow-hidden">
            {office_loading ? (
              <LoadingRow />
            ) : office_error ? (
              <ErrorAlert text={office_error} />
            ) : office_data ? (
              <>
                {office_data.truncated ? (
                  <p className="mx-2.5 mt-2 rounded-vb-sm bg-[color-mix(in_srgb,var(--st-waiting)_14%,transparent)] px-2.5 py-1.5 text-[11px] text-vb-text-2">
                    内容超过预览上限，已截断。
                  </p>
                ) : null}
                {office_data.kind === "docx" ? (
                  <div className="min-h-0 flex-1 overflow-auto px-3 py-2.5">
                    {!office_data.docx?.blocks.length ? (
                      <div className="px-3 py-4 text-center text-[12px] text-vb-text-3">
                        文档没有可预览的正文
                      </div>
                    ) : (
                      (office_data.docx?.blocks || []).map(render_docx_block)
                    )}
                  </div>
                ) : (
                  <div className="flex min-h-0 flex-1 flex-col">
                    <div
                      role="tablist"
                      className="flex shrink-0 gap-0.5 overflow-x-auto border-b border-vb-border px-2"
                    >
                      {(office_data.xlsx?.sheets || []).map((sheet, index) => (
                        <button
                          key={`${sheet.name}-${index}`}
                          type="button"
                          role="tab"
                          aria-selected={index === active_sheet}
                          onClick={() => set_active_sheet(index)}
                          className={cn(
                            "h-7 shrink-0 rounded-t-vb-sm border border-transparent px-2.5 text-[12px] transition-colors",
                            index === active_sheet
                              ? "border-vb-border bg-vb-surface-2 text-vb-text"
                              : "text-vb-text-3 hover:text-vb-text",
                          )}
                        >
                          {sheet.name}
                        </button>
                      ))}
                    </div>
                    {active_sheet_data ? (
                      <div className="min-h-0 flex-1 overflow-auto rounded-vb-sm border border-vb-border m-2">
                        {active_sheet_data.rows.length ? (
                          <table className="border-collapse text-[11px] text-vb-text">
                            <tbody>
                              {active_sheet_data.rows.map((row, row_index) => (
                                <tr key={row_index}>
                                  {row.map((cell, cell_index) => (
                                    <td
                                      key={cell_index}
                                      className="min-w-[68px] whitespace-pre border border-vb-border px-2 py-1 align-top font-vb-mono"
                                    >
                                      {cell}
                                    </td>
                                  ))}
                                </tr>
                              ))}
                            </tbody>
                          </table>
                        ) : (
                          <div className="px-3 py-4 text-center text-[12px] text-vb-text-3">
                            该工作表为空
                          </div>
                        )}
                      </div>
                    ) : null}
                  </div>
                )}
              </>
            ) : null}
          </div>
        ) : is_image(output.file_type) ? (
          <div className="flex min-h-0 flex-1 items-center justify-center overflow-auto p-3">
            {binary_loading ? (
              <LoadingRow />
            ) : binary_error ? (
              <ErrorAlert text={binary_error} />
            ) : binary_url ? (
              <img
                src={binary_url}
                alt={output.file_name}
                onError={on_binary_render_error}
                className="max-h-full max-w-full rounded-vb-sm"
              />
            ) : null}
          </div>
        ) : is_pdf(output.file_type) ? (
          <>
            {binary_loading ? (
              <LoadingRow />
            ) : binary_error ? (
              <ErrorAlert text={binary_error} />
            ) : binary_url ? (
              <iframe
                className="min-h-0 w-full flex-1 border-0 bg-white"
                src={binary_url}
                title="PDF 预览"
              />
            ) : null}
          </>
        ) : (
          <div className="px-3 py-4 text-center text-[12px] text-vb-text-3">
            <p className="m-0 mb-2">该类型暂不支持内嵌预览。</p>
            <button
              type="button"
              onClick={() => onDownload?.(output)}
              className={button_class}
            >
              下载查看
            </button>
          </div>
        )}
      </div>
    </div>
  );
}
