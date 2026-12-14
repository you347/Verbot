/**
 * 工作区文件浏览器（React 区域 · 步骤 3-3）。
 *
 * 行为与原 WorkspaceFileBrowser.vue 一致：
 *   - 数据源 GET /api/v1/files/workspace/list（后端按 tasks.user_id 校验归属）；
 *   - 目录在前、名称升序；点击文件交给外层开新标签；
 *   - 不造文件、不隐藏真实条目；单层超限时显示截断提示。
 */
import { useEffect, useMemo, useRef, useState } from "react";
import {
  ArrowUp,
  File,
  FileCode,
  FileText,
  Folder,
  FolderOpen,
  Globe,
  Image as ImageIcon,
  RotateCw,
  type LucideIcon,
} from "lucide-react";
import { cn } from "@beui/lib/utils";
import { use_verbot_theme } from "@/react/host/useTheme";
import { listWorkspaceFiles, type WorkspaceFileEntry } from "@/api/workspaceFile";

export interface FilesZoneProps {
  task_id: number;
  onOpenFile?: (path: string) => void;
  onOpenWorkspace?: () => void;
}

type EntryKind = "dir" | "image" | "html" | "text" | "code" | "doc" | "file";

const KIND_ICON: Record<EntryKind, LucideIcon> = {
  dir: Folder,
  image: ImageIcon,
  html: Globe,
  text: FileText,
  code: FileCode,
  doc: FileText,
  file: File,
};

const KIND_CLASS: Record<EntryKind, string> = {
  dir: "text-vb-accent",
  image: "text-[#22b8a6]",
  html: "text-[#e3a72f]",
  code: "text-[#7a5af8]",
  text: "text-vb-text-3",
  doc: "text-vb-text-3",
  file: "text-vb-text-3",
};

function fmt_size(bytes: number | null | undefined): string {
  const value = Number(bytes ?? 0);
  if (value <= 0) return "";
  if (value >= 1024 * 1024) return `${(value / 1024 / 1024).toFixed(1)} MB`;
  if (value >= 1024) return `${(value / 1024).toFixed(1)} KB`;
  return `${value} B`;
}

function icon_of(entry: WorkspaceFileEntry): EntryKind {
  if (entry.is_dir) return "dir";
  const ext = entry.name.split(".").pop()?.toLowerCase() ?? "";
  if (["png", "jpg", "jpeg", "gif", "webp", "svg", "ico"].includes(ext)) return "image";
  if (["html", "htm"].includes(ext)) return "html";
  if (["md", "txt", "log"].includes(ext)) return "text";
  if (
    ["js", "ts", "vue", "py", "java", "go", "rs", "css", "json", "yaml", "yml"].includes(ext)
  ) {
    return "code";
  }
  if (["docx", "xlsx", "pdf"].includes(ext)) return "doc";
  return "file";
}

interface Crumb {
  label: string;
  path: string;
}

export default function FilesZone({ task_id, onOpenFile, onOpenWorkspace }: FilesZoneProps) {
  // beUI 主题令牌都收在 .vb-beui 下，区域根节点必须自己挂上作用域与深色类
  const theme = use_verbot_theme();
  const [path, set_path] = useState("");
  const [entries, set_entries] = useState<WorkspaceFileEntry[]>([]);
  const [loading, set_loading] = useState(false);
  const [error, set_error] = useState("");
  const [truncated, set_truncated] = useState(false);
  const load_seq = useRef(0);

  const breadcrumbs = useMemo<Crumb[]>(() => {
    const parts = path.split("/").filter(Boolean);
    const items: Crumb[] = [{ label: "工作区", path: "" }];
    let acc = "";
    for (const part of parts) {
      acc = acc ? `${acc}/${part}` : part;
      items.push({ label: part, path: acc });
    }
    return items;
  }, [path]);

  async function load(target: string = path): Promise<void> {
    const seq = ++load_seq.current;
    set_loading(true);
    set_error("");
    try {
      const data = await listWorkspaceFiles(task_id, target);
      if (seq !== load_seq.current) return;
      set_path(data.path);
      set_entries(data.entries ?? []);
      set_truncated(data.truncated === true);
    } catch (e) {
      if (seq !== load_seq.current) return;
      set_entries([]);
      set_error(e instanceof Error ? e.message : "读取目录失败");
    } finally {
      if (seq === load_seq.current) set_loading(false);
    }
  }

  useEffect(() => {
    set_path("");
    void load("");
    // 只在任务切换时重新从根目录加载
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [task_id]);

  function enter(entry: WorkspaceFileEntry): void {
    if (entry.is_dir) {
      void load(entry.path);
      return;
    }
    onOpenFile?.(entry.path);
  }

  function go_up(): void {
    if (!path) return;
    const index = path.lastIndexOf("/");
    void load(index < 0 ? "" : path.slice(0, index));
  }

  const icon_button =
    "flex size-[26px] shrink-0 items-center justify-center rounded-vb-sm text-vb-text-3 transition-colors hover:bg-vb-surface-hover hover:text-vb-text disabled:opacity-40 disabled:hover:bg-transparent";

  return (
    <div
      className={cn(
        "vb-beui flex min-h-0 flex-1 flex-col bg-vb-bg",
        theme === "dark" && "dark",
      )}
    >
      <div className="flex shrink-0 items-center gap-1 border-b border-vb-border px-2 py-1.5">
        <button
          type="button"
          title="上一级"
          aria-label="上一级"
          disabled={!path}
          onClick={go_up}
          className={icon_button}
        >
          <ArrowUp size={14} strokeWidth={1.8} />
        </button>

        <div
          role="navigation"
          aria-label="工作区路径"
          className="flex min-w-0 flex-1 items-center gap-0.5 overflow-x-auto whitespace-nowrap [scrollbar-width:none] [&::-webkit-scrollbar]:hidden"
        >
          {breadcrumbs.map((crumb, index) => (
            <span key={crumb.path} className="flex shrink-0 items-center gap-0.5">
              {index > 0 ? <span className="text-[11px] text-vb-text-3">/</span> : null}
              <button
                type="button"
                onClick={() => void load(crumb.path)}
                className={cn(
                  "rounded-[5px] px-1.5 py-0.5 text-[12px] transition-colors hover:bg-vb-surface-hover hover:text-vb-text",
                  index === breadcrumbs.length - 1
                    ? "font-medium text-vb-text"
                    : "text-vb-text-2",
                )}
              >
                {crumb.label}
              </button>
            </span>
          ))}
        </div>

        <button
          type="button"
          title="刷新"
          aria-label="刷新"
          disabled={loading}
          onClick={() => void load()}
          className={icon_button}
        >
          <RotateCw size={14} strokeWidth={1.8} />
        </button>
        <button
          type="button"
          title="在资源管理器打开"
          aria-label="在资源管理器打开"
          onClick={() => onOpenWorkspace?.()}
          className={icon_button}
        >
          <FolderOpen size={14} strokeWidth={1.8} />
        </button>
      </div>

      <div className="min-h-0 flex-1 overflow-y-auto p-1">
        {loading ? (
          <div className="px-2.5 py-3.5 text-center text-[12px] text-vb-text-3">加载中…</div>
        ) : error ? (
          <div className="flex flex-col items-center gap-2 px-2.5 py-4 text-center text-[12px] text-vb-error">
            <span>{error}</span>
            <button
              type="button"
              onClick={() => void load()}
              className="h-[26px] rounded-full border border-current px-2.5 text-[12px] text-vb-error transition-colors hover:bg-vb-surface-hover"
            >
              重试
            </button>
          </div>
        ) : !entries.length ? (
          <div className="px-2.5 py-3.5 text-center text-[12px] text-vb-text-3">空目录</div>
        ) : (
          <ul className="m-0 list-none p-0">
            {entries.map((entry) => {
              const kind = icon_of(entry);
              const Icon = KIND_ICON[kind];
              return (
                <li key={entry.path}>
                  <button
                    type="button"
                    onClick={() => enter(entry)}
                    className="flex min-h-8 w-full items-center gap-2 rounded-vb-sm px-2 py-1 text-left text-[12px] text-vb-text-2 transition-colors hover:bg-vb-surface-hover hover:text-vb-text"
                  >
                    <Icon
                      size={14}
                      strokeWidth={1.7}
                      className={cn("shrink-0", KIND_CLASS[kind])}
                    />
                    <span
                      className={cn(
                        "min-w-0 flex-1 truncate",
                        entry.is_dir && "text-vb-text",
                      )}
                      title={entry.name}
                    >
                      {entry.name}
                    </span>
                    {entry.size_bytes ? (
                      <span className="shrink-0 text-[11px] tabular-nums text-vb-text-3">
                        {fmt_size(entry.size_bytes)}
                      </span>
                    ) : null}
                  </button>
                </li>
              );
            })}
          </ul>
        )}
        {truncated ? (
          <p className="m-0 px-2.5 py-3.5 text-center text-[12px] text-vb-text-3">
            目录条目过多，仅显示前 1000 项。
          </p>
        ) : null}
      </div>
    </div>
  );
}
