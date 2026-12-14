/**
 * 部署站点标签（React 区域 · 步骤 3-2）。
 *
 * 行为与原 DeploySitesTab.vue 一致：把当前任务工作区发布为只读静态站点。
 * 真实口径：发布只登记「token → 工作区」映射，不复制文件；失败原因原样展示。
 */
import { useEffect, useState } from "react";
import { ElMessageBox } from "element-plus";
import { ElMessage } from "@/ui/message";
import { cn } from "@beui/lib/utils";
import { AnimatedQrCode } from "@beui/components/motion/qr-code";
import { use_verbot_theme } from "@/react/host/useTheme";
import {
  createSite,
  deleteSite,
  listSites,
  site_absolute_url,
  type SiteItem,
} from "@/api/site";

export interface DeploySitesZoneProps {
  task_id: number;
  task_title?: string;
  onOpenSite?: (url: string) => void;
  onExternalOpen?: (url: string) => void;
}

function fmt_time(value: string): string {
  if (!value) return "—";
  const date = new Date(value);
  if (Number.isNaN(date.getTime())) return value;
  return date.toLocaleString("zh-CN", { hour12: false });
}

export default function DeploySitesZone({
  task_id,
  task_title = "",
  onOpenSite,
  onExternalOpen,
}: DeploySitesZoneProps) {
  // beUI 主题令牌都收在 .vb-beui 下，区域根节点必须自己挂上作用域与深色类
  const theme = use_verbot_theme();
  const [sites, set_sites] = useState<SiteItem[]>([]);
  const [loading, set_loading] = useState(false);
  const [error, set_error] = useState("");
  const [name, set_name] = useState(task_title);
  const [entry, set_entry] = useState("index.html");
  const [publishing, set_publishing] = useState(false);
  /** 正在展示二维码的站点；null 表示关闭 */
  const [qr_site, set_qr_site] = useState<SiteItem | null>(null);

  async function load(): Promise<void> {
    set_loading(true);
    set_error("");
    try {
      set_sites(await listSites(task_id));
    } catch (e) {
      set_error(e instanceof Error ? e.message : "读取站点失败");
    } finally {
      set_loading(false);
    }
  }

  useEffect(() => {
    set_name(task_title);
    void load();
    // 只在任务切换时重载；task_title 跟随任务变化
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [task_id]);

  async function publish(): Promise<void> {
    if (publishing) return;
    set_publishing(true);
    try {
      const site = await createSite({
        task_id,
        name: name.trim() || undefined,
        entry_path: entry.trim() || undefined,
      });
      set_sites((prev) => [site, ...prev]);
      ElMessage.success("站点已发布");
    } catch (e) {
      ElMessage.error(e instanceof Error ? e.message : "发布失败");
    } finally {
      set_publishing(false);
    }
  }

  async function remove(site: SiteItem): Promise<void> {
    try {
      await ElMessageBox.confirm(
        `删除站点「${site.name}」后链接立即失效（不会删除工作区文件）。`,
        "删除站点",
        { type: "warning", confirmButtonText: "删除", cancelButtonText: "取消" },
      );
    } catch {
      return;
    }
    try {
      await deleteSite(site.id);
      set_sites((prev) => prev.filter((item) => item.id !== site.id));
      ElMessage.success("已删除");
    } catch (e) {
      ElMessage.error(e instanceof Error ? e.message : "删除失败");
    }
  }

  const button_class =
    "h-6 shrink-0 rounded-full border border-vb-border-strong px-2.5 text-[11px] text-vb-text-2 transition-colors hover:bg-vb-surface-hover hover:text-vb-text";

  return (
    <div
      className={cn(
        "vb-beui relative flex min-h-0 flex-1 flex-col bg-vb-bg",
        theme === "dark" && "dark",
      )}
    >
      <div className="flex shrink-0 items-center gap-2 border-b border-vb-border px-2.5 py-1.5">
        <span className="text-[12px] font-semibold text-vb-text">部署站点</span>
        <span className="min-w-0 flex-1 truncate text-[11px] text-vb-text-3">
          发布当前任务工作区（只读，不复制文件）
        </span>
        <button type="button" disabled={loading} onClick={() => void load()} className={button_class}>
          刷新
        </button>
      </div>

      <div className="flex shrink-0 items-end gap-1.5 border-b border-vb-border px-2.5 py-2">
        <label className="flex min-w-0 flex-1 flex-col gap-1 text-[10px] text-vb-text-3">
          <span>名称</span>
          <input
            value={name}
            type="text"
            maxLength={100}
            placeholder="站点名称"
            onChange={(e) => set_name(e.target.value)}
            className="h-[26px] rounded-vb-sm border border-vb-border bg-vb-surface-2 px-2 text-[12px] text-vb-text outline-none placeholder:text-vb-text-3 focus:border-vb-border-strong"
          />
        </label>
        <label className="flex min-w-0 flex-1 flex-col gap-1 text-[10px] text-vb-text-3">
          <span>入口</span>
          <input
            value={entry}
            type="text"
            maxLength={500}
            placeholder="index.html"
            onChange={(e) => set_entry(e.target.value)}
            className="h-[26px] rounded-vb-sm border border-vb-border bg-vb-surface-2 px-2 text-[12px] text-vb-text outline-none placeholder:text-vb-text-3 focus:border-vb-border-strong"
          />
        </label>
        <button
          type="button"
          disabled={publishing}
          onClick={() => void publish()}
          className="h-7 shrink-0 rounded-vb-sm bg-vb-text px-3 text-[12px] font-medium text-vb-bg transition-opacity hover:opacity-90 disabled:opacity-50"
        >
          {publishing ? "发布中…" : "发布"}
        </button>
      </div>

      <div className="min-h-0 flex-1 overflow-y-auto p-1.5">
        {error ? (
          <p className="m-0 px-3 py-3.5 text-center text-[12px] text-vb-error">{error}</p>
        ) : loading ? (
          <p className="m-0 px-3 py-5 text-center text-[12px] text-vb-text-3">加载中…</p>
        ) : !sites.length ? (
          <p className="m-0 px-3 py-5 text-center text-[12px] leading-relaxed text-vb-text-3">
            这个任务还没有发布站点。确认工作区里有 index.html 后点「发布」。
          </p>
        ) : (
          <ul className="m-0 flex list-none flex-col gap-1.5 p-0">
            {sites.map((site) => (
              <li
                key={site.id}
                className="rounded-vb-lg border border-vb-border bg-vb-surface-2 px-2.5 py-2"
              >
                <div className="flex min-w-0 items-center gap-1.5">
                  <b
                    className="min-w-0 flex-1 truncate text-[12px] font-medium text-vb-text"
                    title={site.name}
                  >
                    {site.name}
                  </b>
                  <span className="shrink-0 rounded-full bg-[color-mix(in_srgb,var(--st-running)_15%,transparent)] px-1.5 text-[10px] leading-[17px] text-vb-running">
                    {site.status}
                  </span>
                  <span className="shrink-0 text-[10px] text-vb-text-3">
                    {fmt_time(site.created_at)}
                  </span>
                </div>
                <div
                  className="mt-1 truncate font-vb-mono text-[10px] text-vb-text-3"
                  title={site.url}
                >
                  {site.url}
                </div>
                <div className="mt-1.5 flex gap-1.5">
                  <button
                    type="button"
                    onClick={() => onOpenSite?.(site_absolute_url(site))}
                    className={button_class}
                  >
                    预览
                  </button>
                  <button
                    type="button"
                    onClick={() => onExternalOpen?.(site_absolute_url(site))}
                    className={button_class}
                  >
                    外部打开
                  </button>
                  <button
                    type="button"
                    onClick={() => set_qr_site(site)}
                    className={button_class}
                  >
                    二维码
                  </button>
                  <button
                    type="button"
                    onClick={() => void remove(site)}
                    className={cn(button_class, "hover:border-vb-error hover:text-vb-error")}
                  >
                    删除
                  </button>
                </div>
              </li>
            ))}
          </ul>
        )}
      </div>

      {qr_site ? (
        <div
          className="absolute inset-0 z-30 grid place-items-center bg-black/45 p-4"
          role="dialog"
          aria-modal="true"
          aria-label="站点二维码"
          onClick={() => set_qr_site(null)}
        >
          <div
            className="flex flex-col items-center gap-2.5 rounded-vb-xl border border-vb-border bg-vb-surface p-4 shadow-lg"
            onClick={(event) => event.stopPropagation()}
          >
            <span className="text-[12px] font-medium text-vb-text">扫码在手机上打开</span>
            <AnimatedQrCode
              value={site_absolute_url(qr_site)}
              shown
              size={228}
              variant="swarm"
            />
            <span className="max-w-[228px] break-all text-center font-vb-mono text-[10px] leading-relaxed text-vb-text-3">
              {site_absolute_url(qr_site)}
            </span>
            <button type="button" className={button_class} onClick={() => set_qr_site(null)}>
              关闭
            </button>
          </div>
        </div>
      ) : null}
    </div>
  );
}
