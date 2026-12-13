/**
 * 终端标签（React 区域 · 步骤 3-1）。
 *
 * 与原 TerminalTab.vue 行为一致：在 Docker 只读沙箱内执行 shell 命令，
 * 输出 20k 字符上限、单次最长 30 秒；执行环境不可用时原样报错，不伪造成功。
 *
 * 视觉：beUI ToolResult 原生承载每条命令结果（状态 / 退出码 / 复制 / 折叠内建）。
 */
import { useEffect, useRef, useState } from "react";
import { cn } from "@beui/lib/utils";
import TerminalResult from "@/react/beui-host/adapters/TerminalResult";
import { use_verbot_theme } from "@/react/host/useTheme";
import { execTerminal, type TerminalExecResult } from "@/api/integration";

interface Entry {
  id: number;
  command: string;
  result: TerminalExecResult | null;
  error: string;
}

export interface TerminalZoneProps {
  task_id: number;
}

export default function TerminalZone({ task_id }: TerminalZoneProps) {
  // beUI 主题令牌都收在 .vb-beui 下，区域根节点必须自己挂上作用域与深色类
  const theme = use_verbot_theme();
  const [command, set_command] = useState("");
  const [entries, set_entries] = useState<Entry[]>([]);
  const [running, set_running] = useState(false);
  const stream_ref = useRef<HTMLDivElement | null>(null);
  const seq = useRef(0);

  // 新命令进入 / 完成后贴底（原实现是 nextTick 后滚动，行为等价）
  useEffect(() => {
    const el = stream_ref.current;
    if (el) el.scrollTop = el.scrollHeight;
  }, [entries, running]);

  async function run(): Promise<void> {
    const text = command.trim();
    if (!text || running) return;
    const id = ++seq.current;
    set_running(true);
    set_command("");
    set_entries((prev) => [...prev, { id, command: text, result: null, error: "" }]);
    try {
      const result = await execTerminal(task_id, text, 30);
      set_entries((prev) => prev.map((entry) => (entry.id === id ? { ...entry, result } : entry)));
    } catch (e) {
      const message = e instanceof Error ? e.message : "执行失败";
      set_entries((prev) =>
        prev.map((entry) => (entry.id === id ? { ...entry, error: message } : entry))
      );
    } finally {
      set_running(false);
    }
  }

  return (
    <div
      className={cn(
        "vb-beui flex min-h-0 flex-1 flex-col bg-vb-surface-2",
        theme === "dark" && "dark",
      )}
    >
      <div className="flex shrink-0 items-center gap-2 border-b border-vb-border px-2.5 py-1.5">
        <span className="text-[12px] font-semibold text-vb-text">终端</span>
        <span className="rounded-full bg-[color-mix(in_srgb,var(--st-waiting)_16%,transparent)] px-1.5 text-[10px] leading-[17px] text-vb-waiting">
          只读沙箱
        </span>
        <span className="min-w-0 flex-1 truncate text-[11px] text-vb-text-3">
          工作区只读 · 最长 30 秒
        </span>
        <button
          type="button"
          disabled={running}
          onClick={() => set_entries([])}
          className="h-[22px] shrink-0 rounded-full border border-vb-border px-2 text-[11px] text-vb-text-3 transition-colors hover:border-vb-border-strong hover:text-vb-text disabled:opacity-40"
        >
          清空
        </button>
      </div>

      <div
        ref={stream_ref}
        className="min-h-0 flex-1 overflow-y-auto px-2.5 py-2 font-vb-mono text-[12px] leading-relaxed"
      >
        {!entries.length ? (
          <p className="m-0 px-1 py-4 text-[12px] leading-relaxed text-vb-text-3">
            命令在 Docker 沙箱中执行，工作区以只读方式挂载（不能修改文件）。
          </p>
        ) : (
          entries.map((entry) => (
            <div key={entry.id} className="mb-2.5">
              <TerminalResult
                command={`$ ${entry.command}`}
                stdout={entry.result?.stdout ?? ""}
                stderr={entry.result?.stderr ?? ""}
                exit_code={entry.result?.exit_code ?? null}
                elapsed_ms={entry.result?.elapsed_ms ?? 0}
                timed_out={entry.result?.timed_out ?? false}
                truncated={entry.result?.truncated ?? false}
                running={running && !entry.result && !entry.error}
                error={entry.error}
              />
            </div>
          ))
        )}
      </div>

      <div className="flex shrink-0 items-center gap-1.5 border-t border-vb-border px-2.5 py-2">
        <span className="shrink-0 font-vb-mono text-vb-running">$</span>
        <input
          value={command}
          type="text"
          spellCheck={false}
          disabled={running}
          placeholder="输入命令后回车（如 ls -la）"
          onChange={(e) => set_command(e.target.value)}
          onKeyDown={(e) => {
            if (e.key === "Enter") {
              e.preventDefault();
              void run();
            }
          }}
          className="h-7 min-w-0 flex-1 rounded-vb-sm border border-vb-border bg-vb-bg px-2 font-vb-mono text-[12px] text-vb-text outline-none placeholder:text-vb-text-3 focus:border-vb-border-strong disabled:opacity-60"
        />
        <button
          type="button"
          disabled={running || !command.trim()}
          onClick={() => void run()}
          className="h-7 shrink-0 rounded-vb-sm border border-vb-border-strong px-2.5 text-[11px] text-vb-text-2 transition-colors hover:bg-vb-surface-hover hover:text-vb-text disabled:opacity-40"
        >
          {running ? "执行中…" : "运行"}
        </button>
      </div>
    </div>
  );
}
