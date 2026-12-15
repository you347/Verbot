/**
 * 工具中心（React 版，迁移样板页）。
 *
 * 与原 Tools.vue 的行为一致：只读目录 + 阶段/风险/关键词筛选 + 分页 + 详情抽屉。
 * 数据仍走同一份 `@/api/agent`（axios，无 Vue 依赖）；只有「用这个工具建任务」
 * 需要 Pinia/vue-router，走 host/bridge 的显式契约。
 */
import { useEffect, useMemo, useState } from "react";
import { getTool, listTools, type ToolDetail, type ToolListItem } from "@/api/agent";
import { verbot_bridge } from "@/react/host/bridge";
import { cn } from "@beui/lib/utils";

const PAGE_SIZE = 20;

function risk_tone(risk: string): string {
  if (risk === "high") return "text-vb-error";
  if (risk === "low") return "text-vb-done";
  return "text-vb-waiting";
}

function risk_bg(risk: string): string {
  if (risk === "high") return "color-mix(in srgb, var(--st-error) 14%, transparent)";
  if (risk === "low") return "color-mix(in srgb, var(--st-done) 14%, transparent)";
  return "color-mix(in srgb, var(--st-waiting) 14%, transparent)";
}

export default function ToolsPage() {
  const [tools, set_tools] = useState<ToolListItem[]>([]);
  const [loading, set_loading] = useState(true);
  const [error, set_error] = useState("");

  const [keyword, set_keyword] = useState("");
  const [phase, set_phase] = useState("");
  const [risk, set_risk] = useState("");
  const [page, set_page] = useState(1);

  const [drawer_open, set_drawer_open] = useState(false);
  const [detail_loading, set_detail_loading] = useState(false);
  const [selected, set_selected] = useState<ToolDetail | null>(null);

  useEffect(() => {
    let alive = true;
    set_loading(true);
    listTools()
      .then((list) => {
        if (alive) set_tools(list);
      })
      .catch((err: unknown) => {
        if (alive) set_error(err instanceof Error ? err.message : "工具列表加载失败");
      })
      .finally(() => {
        if (alive) set_loading(false);
      });
    return () => {
      alive = false;
    };
  }, []);

  const phases = useMemo(
    () => [...new Set(tools.map((t) => t.phase).filter(Boolean))].sort(),
    [tools],
  );
  const risks = useMemo(
    () => [...new Set(tools.map((t) => t.risk_level).filter(Boolean))].sort(),
    [tools],
  );

  const filtered = useMemo(() => {
    const kw = keyword.trim().toLowerCase();
    return tools.filter((t) => {
      if (phase && t.phase !== phase) return false;
      if (risk && t.risk_level !== risk) return false;
      if (!kw) return true;
      return [t.tool_code, t.name, t.description].some((v) =>
        String(v ?? "").toLowerCase().includes(kw),
      );
    });
  }, [tools, phase, risk, keyword]);

  const paged = useMemo(
    () => filtered.slice((page - 1) * PAGE_SIZE, page * PAGE_SIZE),
    [filtered, page],
  );
  const active_count = tools.filter((t) => t.is_active).length;
  const page_count = Math.max(1, Math.ceil(filtered.length / PAGE_SIZE));

  useEffect(() => {
    set_page(1);
  }, [phase, risk, keyword]);

  function reset_filters(): void {
    set_phase("");
    set_risk("");
    set_keyword("");
    set_page(1);
  }

  async function open_detail(tool: ToolListItem): Promise<void> {
    set_drawer_open(true);
    set_detail_loading(true);
    set_selected(null);
    try {
      set_selected(await getTool(tool.id));
    } catch {
      set_selected({ ...tool, parameters: {} });
    } finally {
      set_detail_loading(false);
    }
  }

  function use_in_task(): void {
    if (!selected) return;
    const bridge = verbot_bridge();
    const text = `请使用工具「${selected.tool_code}」完成任务：`;
    if (bridge.open_new_task_with_prefill) {
      bridge.open_new_task_with_prefill(text);
    } else if (bridge.navigate) {
      bridge.navigate("/dashboard");
    }
    set_drawer_open(false);
  }

  const parameter_entries = Object.entries(selected?.parameters ?? {});

  return (
    <div className="flex h-full flex-col overflow-hidden bg-vb-bg text-vb-text">
      {/* 页头 */}
      <header className="flex min-h-[52px] flex-none items-center justify-between gap-4 border-b border-vb-border px-6 py-2.5">
        <div className="flex min-w-0 flex-col gap-0.5">
          <h1 className="truncate text-[20px] font-semibold leading-tight tracking-[-0.01em]">工具</h1>
          <p className="truncate text-[13px] leading-snug text-vb-text-3">
            共 {tools.length} 个 · 启用 {active_count} 个 ·
            原子能力，所有新 Agent 默认绑定全部启用工具
          </p>
        </div>
      </header>

      {/* 筛选 */}
      <div className="mx-auto flex w-full max-w-[1080px] flex-wrap items-center gap-2 px-6 py-3">
        <div className="flex flex-wrap items-center gap-1 rounded-vb-md bg-vb-surface p-1">
          <button
            type="button"
            onClick={() => set_phase("")}
            className={cn(
              "rounded-vb-sm px-2.5 py-1 text-[12px] transition-colors",
              phase === "" ? "bg-vb-elevated text-vb-text" : "text-vb-text-3 hover:text-vb-text",
            )}
          >
            全部 {tools.length}
          </button>
          {phases.map((p) => (
            <button
              key={p}
              type="button"
              onClick={() => set_phase(p)}
              className={cn(
                "rounded-vb-sm px-2.5 py-1 text-[12px] transition-colors",
                phase === p ? "bg-vb-elevated text-vb-text" : "text-vb-text-3 hover:text-vb-text",
              )}
            >
              {p}
            </button>
          ))}
        </div>

        <select
          value={risk}
          onChange={(e) => set_risk(e.target.value)}
          className="h-8 rounded-vb-md border border-vb-border bg-vb-surface px-2 text-[12px] text-vb-text-2 outline-none focus:border-vb-border-strong"
        >
          <option value="">风险</option>
          {risks.map((r) => (
            <option key={r} value={r}>
              {r}
            </option>
          ))}
        </select>

        <input
          value={keyword}
          onChange={(e) => set_keyword(e.target.value)}
          placeholder="搜索工具代码 / 名称 / 说明"
          className="h-8 w-[260px] rounded-vb-md border border-vb-border bg-vb-surface px-2.5 text-[12px] text-vb-text outline-none placeholder:text-vb-text-3 focus:border-vb-border-strong"
        />

        <button
          type="button"
          onClick={reset_filters}
          className="h-8 rounded-vb-md border border-vb-border px-3 text-[12px] text-vb-text-2 transition-colors hover:bg-vb-surface-hover"
        >
          重置
        </button>

        <span className="ml-auto font-vb-mono text-[12px] tabular-nums text-vb-text-3">
          {filtered.length} 项
        </span>
      </div>

      {/* 表格 */}
      <div className="min-h-0 flex-1 overflow-auto px-6">
        <div className="mx-auto w-full max-w-[1080px]">
          {error ? (
            <div className="rounded-vb-lg border border-vb-border bg-vb-surface p-8 text-center text-[13px] text-vb-error">
              {error}
            </div>
          ) : loading ? (
            <div className="space-y-2">
              {Array.from({ length: 6 }).map((_, i) => (
                <div key={i} className="h-9 animate-pulse rounded-vb-sm bg-vb-surface" />
              ))}
            </div>
          ) : !filtered.length ? (
            <div className="rounded-vb-lg border border-vb-border bg-vb-surface p-10 text-center">
              <p className="text-[14px] text-vb-text">没有匹配的工具</p>
              <p className="mt-1 text-[12.5px] text-vb-text-3">换个阶段、风险或关键词再试</p>
              <button
                type="button"
                onClick={reset_filters}
                className="mt-4 rounded-vb-md border border-vb-border-strong px-3 py-1.5 text-[12.5px] text-vb-text-2 hover:bg-vb-surface-hover"
              >
                清除筛选
              </button>
            </div>
          ) : (
            <table className="w-full border-collapse text-[13px]">
              <thead>
                <tr className="border-b border-vb-border text-left text-[12px] text-vb-text-3">
                  <th className="w-[180px] py-2 pr-3 font-normal">工具代码</th>
                  <th className="w-[160px] py-2 pr-3 font-normal">名称</th>
                  <th className="py-2 pr-3 font-normal">说明</th>
                  <th className="w-[96px] py-2 pr-3 font-normal">风险</th>
                  <th className="w-[86px] py-2 pr-3 font-normal">阶段</th>
                  <th className="w-[100px] py-2 pr-3 font-normal">启用态</th>
                  <th className="w-[88px] py-2 text-right font-normal">操作</th>
                </tr>
              </thead>
              <tbody>
                {paged.map((row) => (
                  <tr key={row.id} className="border-b border-vb-border/60 hover:bg-vb-surface-hover">
                    <td className="py-2.5 pr-3 font-vb-mono text-[12.5px] text-vb-text-2">
                      {row.tool_code}
                    </td>
                    <td className="py-2.5 pr-3 text-vb-text">{row.name}</td>
                    <td className="py-2.5 pr-3 text-vb-text-2">
                      <span title={row.description} className="line-clamp-2">
                        {row.description || "—"}
                      </span>
                    </td>
                    <td className="py-2.5 pr-3">
                      <span
                        className={cn(
                          "inline-block rounded-full px-2 py-[1px] text-[11.5px]",
                          risk_tone(row.risk_level),
                        )}
                        style={{ background: risk_bg(row.risk_level) }}
                      >
                        {row.risk_level || "medium"}
                      </span>
                    </td>
                    <td className="py-2.5 pr-3 text-vb-text-2">{row.phase}</td>
                    <td className="py-2.5 pr-3 text-vb-text-2">
                      {row.is_active ? "已启用" : "未启用"}
                    </td>
                    <td className="py-2.5 text-right">
                      <button
                        type="button"
                        onClick={() => void open_detail(row)}
                        className="text-[12.5px] text-vb-accent hover:underline"
                      >
                        看参数
                      </button>
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          )}
        </div>
      </div>

      {/* 分页 */}
      {filtered.length > PAGE_SIZE ? (
        <div className="flex items-center justify-end gap-2 border-t border-vb-border px-6 py-3 text-[12px] text-vb-text-3">
          <span className="tabular-nums">
            共 {filtered.length} 项 · 第 {page} / {page_count} 页
          </span>
          <button
            type="button"
            disabled={page <= 1}
            onClick={() => set_page((p) => Math.max(1, p - 1))}
            className="rounded-vb-sm border border-vb-border px-2 py-1 disabled:opacity-40"
          >
            上一页
          </button>
          <button
            type="button"
            disabled={page >= page_count}
            onClick={() => set_page((p) => Math.min(page_count, p + 1))}
            className="rounded-vb-sm border border-vb-border px-2 py-1 disabled:opacity-40"
          >
            下一页
          </button>
        </div>
      ) : null}

      {/* 详情抽屉 */}
      {drawer_open ? (
        <div className="fixed inset-0 z-50 flex justify-end">
          <div
            className="absolute inset-0 bg-black/40"
            onClick={() => set_drawer_open(false)}
            aria-hidden="true"
          />
          <aside className="relative flex h-full w-[420px] flex-col overflow-y-auto border-l border-vb-border bg-vb-surface p-5">
            <div className="mb-3 flex items-center justify-between">
              <h2 className="text-[15px] font-semibold">工具详情</h2>
              <button
                type="button"
                onClick={() => set_drawer_open(false)}
                className="text-vb-text-3 hover:text-vb-text"
                aria-label="关闭"
              >
                ×
              </button>
            </div>

            {detail_loading ? (
              <p className="text-[13px] text-vb-text-3">加载中…</p>
            ) : selected ? (
              <div className="flex flex-col gap-3">
                <div className="font-vb-mono text-[12px] text-vb-text-3">{selected.tool_code}</div>
                <h3 className="text-[15px] font-medium text-vb-text">{selected.name}</h3>
                <p className="text-[13px] leading-relaxed text-vb-text-2">
                  {selected.description || "—"}
                </p>

                <div className="flex items-center gap-2.5 text-[12px] text-vb-text-3">
                  <span
                    className={cn(
                      "rounded-full px-2 py-[1px] text-[11.5px]",
                      risk_tone(selected.risk_level),
                    )}
                    style={{ background: risk_bg(selected.risk_level) }}
                  >
                    {selected.risk_level}
                  </span>
                  <span>{selected.phase}</span>
                  <span>{selected.is_active ? "已启用" : "未启用"}</span>
                </div>

                <h4 className="mt-2 text-[13px] font-medium text-vb-text">参数</h4>
                {parameter_entries.length ? (
                  <div className="flex flex-col gap-1.5">
                    {parameter_entries.map(([name, type]) => (
                      <div
                        key={name}
                        className="flex items-center justify-between rounded-vb-sm bg-vb-surface-2 px-2.5 py-1.5"
                      >
                        <code className="font-vb-mono text-[12px] text-vb-text">{name}</code>
                        <span className="text-[12px] text-vb-text-3">{String(type)}</span>
                      </div>
                    ))}
                  </div>
                ) : (
                  <p className="text-[12.5px] text-vb-text-3">该工具无参数</p>
                )}

                <p className="mt-2 border-l-2 border-vb-waiting pl-2.5 text-[12px] leading-relaxed text-vb-text-2">
                  工具只负责执行；是否允许执行仍由权限模式、审批与沙箱门禁决定。
                </p>

                <button
                  type="button"
                  onClick={use_in_task}
                  className="mt-1 h-9 rounded-vb-md bg-vb-accent text-[13px] font-medium text-[var(--accent-contrast,#0d0d0d)] transition-opacity hover:opacity-90"
                >
                  用这个工具建任务
                </button>
              </div>
            ) : null}
          </aside>
        </div>
      ) : null}
    </div>
  );
}
