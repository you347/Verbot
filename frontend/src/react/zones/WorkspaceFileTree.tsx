/**
 * 工作区文件树（beUI FileTree）。
 *
 * 右栏打开文件时，右侧给一棵可展开的目录树：点击文件复用外层 open_file 标签逻辑。
 * 目录按需加载（每展开一层请求一次 list），不在打开文件时递归扫全仓库；
 * 当前文件所在目录会自动展开并高亮。
 */
import { useCallback, useEffect, useRef, useState, type ReactNode } from "react";
import { FileTree, FileTreeFile, FileTreeFolder } from "@beui/components/motion/file-tree";
import { cn } from "@beui/lib/utils";
import { use_verbot_theme } from "@/react/host/useTheme";
import { listWorkspaceFiles, type WorkspaceFileEntry } from "@/api/workspaceFile";

const ROOT_ID = "dir:";

export interface WorkspaceFileTreeProps {
  task_id: number;
  /** 当前预览的文件相对路径，用于高亮与自动展开祖先目录。 */
  active_path: string;
  onOpenFile: (path: string) => void;
  className?: string;
}

export default function WorkspaceFileTree({
  task_id,
  active_path,
  onOpenFile,
  className
}: WorkspaceFileTreeProps) {
  const theme = use_verbot_theme();
  const [dirs, set_dirs] = useState<Record<string, WorkspaceFileEntry[]>>({});
  const [expanded, set_expanded] = useState<string[]>([ROOT_ID]);
  const [loading, set_loading] = useState(false);
  const [error, set_error] = useState("");
  const loaded = useRef(new Set<string>());
  const loading_paths = useRef(new Set<string>());

  const load_dir = useCallback(
    async (path: string): Promise<void> => {
      if (loaded.current.has(path) || loading_paths.current.has(path)) return;
      loading_paths.current.add(path);
      set_loading(true);
      try {
        const data = await listWorkspaceFiles(task_id, path);
        loaded.current.add(path);
        set_dirs((prev) => ({ ...prev, [path]: data.entries }));
        set_error("");
      } catch (e) {
        set_error(e instanceof Error ? e.message : "读取目录失败");
      } finally {
        loading_paths.current.delete(path);
        set_loading(loading_paths.current.size > 0);
      }
    },
    [task_id]
  );

  // 切换任务：清空缓存，重新读根目录
  useEffect(() => {
    loaded.current.clear();
    loading_paths.current.clear();
    set_dirs({});
    set_expanded([ROOT_ID]);
    set_error("");
    void load_dir("");
  }, [task_id, load_dir]);

  // 当前文件：展开其所有祖先目录并按需加载
  useEffect(() => {
    if (!active_path) return;
    const segments = active_path.split("/").filter(Boolean).slice(0, -1);
    const ids: string[] = [ROOT_ID];
    let acc = "";
    for (const segment of segments) {
      acc = acc ? `${acc}/${segment}` : segment;
      ids.push(`dir:${acc}`);
    }
    set_expanded((prev) => Array.from(new Set([...prev, ...ids])));
    for (const id of ids) void load_dir(id.slice("dir:".length));
  }, [active_path, load_dir]);

  const on_expanded_change = (next: string[]): void => {
    set_expanded(next);
    for (const id of next) {
      if (!id.startsWith("dir:")) continue;
      void load_dir(id.slice("dir:".length));
    }
  };

  const on_select = (value: string): void => {
    if (!value.startsWith("file:")) return;
    onOpenFile(value.slice("file:".length));
  };

  const render_entries = (path: string): ReactNode => {
    const entries = dirs[path] ?? [];
    return entries.map((entry) =>
      entry.is_dir ? (
        <FileTreeFolder key={`dir:${entry.path}`} value={`dir:${entry.path}`} name={entry.name}>
          {render_entries(entry.path)}
        </FileTreeFolder>
      ) : (
        <FileTreeFile key={`file:${entry.path}`} value={`file:${entry.path}`} name={entry.name} />
      )
    );
  };

  return (
    <div
      className={cn(
        "flex min-h-0 flex-1 flex-col",
        theme === "dark" && "dark",
        "vb-beui",
        className
      )}
      data-workspace-file-tree
    >
      <div className="min-h-0 flex-1 overflow-y-auto px-1 py-1">
        <FileTree
          value={active_path ? `file:${active_path}` : null}
          expandedIds={expanded}
          onExpandedChange={on_expanded_change}
          onValueChange={on_select}
          ariaLabel="工作区文件树"
          labels={{ label: "工作区文件树" }}
          classNames={{
            item: "min-h-7 rounded-vb-sm text-vb-text-2 hover:bg-vb-surface-hover",
            label: "text-xs",
            icon: "text-vb-text-3"
          }}
        >
          <FileTreeFolder value={ROOT_ID} name="工作区">
            {render_entries("")}
          </FileTreeFolder>
        </FileTree>

        {loading ? <p className="m-0 px-2 py-1 text-[11px] text-vb-text-3">加载中…</p> : null}
        {error ? <p className="m-0 px-2 py-1 text-[11px] text-vb-error">{error}</p> : null}
      </div>
    </div>
  );
}
