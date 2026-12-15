/**
 * 内嵌浏览器（React 区域 · beUI 地址栏）。
 *
 * 行为与原 BrowserTab.vue 一致：地址栏 + iframe + 历史前进/后退 + 快捷站点 + 外部打开。
 * 说明：目标站点若设置 X-Frame-Options / CSP frame-ancestors 会拒绝嵌入，
 * 此时页面留白属于站点策略，不改写、不伪造内容。
 */
import { useRef, useState } from "react";
import { cn } from "@beui/lib/utils";
import { use_verbot_theme } from "@/react/host/useTheme";

const QUICK_LINKS = [
  { label: "Bing", url: "https://www.bing.com" },
  { label: "Python 接口文档", url: "http://localhost:8000/docs" },
  { label: "本地前端", url: "http://localhost:5175" },
];

export interface BrowserZoneProps {
  initial_url?: string;
  onExternalOpen?: (url: string) => void;
}

function normalize(raw: string): string | null {
  const text = raw.trim();
  if (!text) return null;
  if (/^https?:\/\//i.test(text)) return text;
  if (/^[a-z][a-z0-9+.-]*:/i.test(text)) return null;
  if (/^(localhost|127\.0\.0\.1)(:\d+)?(\/|$)/i.test(text)) return `http://${text}`;
  return `https://${text}`;
}

export default function BrowserZone({ initial_url = "", onExternalOpen }: BrowserZoneProps) {
  // beUI 主题令牌都收在 .vb-beui 下，区域根节点必须自己挂上作用域与深色类
  const theme = use_verbot_theme();
  const [url, set_url] = useState(initial_url);
  const [input, set_input] = useState(initial_url);
  const [reload_key, set_reload_key] = useState(0);
  const history = useRef<string[]>(initial_url ? [initial_url] : []);
  const index = useRef(initial_url ? 0 : -1);

  function go(raw: string = input): void {
    const target = normalize(raw);
    if (!target) return;
    set_url(target);
    set_input(target);
    history.current = [...history.current.slice(0, index.current + 1), target];
    index.current = history.current.length - 1;
    set_reload_key((k) => k + 1);
  }

  function back(): void {
    if (index.current <= 0) return;
    index.current -= 1;
    const target = history.current[index.current];
    set_url(target);
    set_input(target);
    set_reload_key((k) => k + 1);
  }

  function forward(): void {
    if (index.current >= history.current.length - 1) return;
    index.current += 1;
    const target = history.current[index.current];
    set_url(target);
    set_input(target);
    set_reload_key((k) => k + 1);
  }

  /** 在新标签（或桌面独立窗口）打开，避免被拒绝内嵌的站点卡在空白 iframe */
  function open_in_new_tab(): void {
    if (!url) return;
    if (onExternalOpen) {
      onExternalOpen(url);
      return;
    }
    window.open(url, "_blank", "noopener,noreferrer");
  }


  const can_back = index.current > 0;
  const can_forward = index.current < history.current.length - 1;

  return (
    <div
      className={cn(
        "vb-beui flex min-h-0 flex-1 flex-col bg-vb-bg",
        theme === "dark" && "dark",
      )}
    >
      {/* 地址栏：玻璃质感 + 药丸输入，beUI 风格 */}
      <div className="flex shrink-0 items-center gap-1.5 border-b border-vb-border px-2 py-1.5">
        {[
          { label: "‹", title: "后退", disabled: !can_back, onClick: back },
          { label: "›", title: "前进", disabled: !can_forward, onClick: forward },
          {
            label: "⟳",
            title: "刷新",
            disabled: !url,
            onClick: () => set_reload_key((k) => k + 1),
          },
        ].map((btn) => (
          <button
            key={btn.title}
            type="button"
            title={btn.title}
            disabled={btn.disabled}
            onClick={btn.onClick}
            className="size-6 shrink-0 rounded-full text-[13px] leading-none text-vb-text-3 transition-colors hover:bg-vb-surface-hover hover:text-vb-text disabled:opacity-35"
          >
            {btn.label}
          </button>
        ))}

        <div className="flex min-w-0 flex-1 items-center gap-1 rounded-full border border-vb-border bg-vb-surface-2 px-2.5 focus-within:border-vb-border-strong">
          <input
            value={input}
            spellCheck={false}
            placeholder="输入网址，如 example.com"
            onChange={(e) => set_input(e.target.value)}
            onKeyDown={(e) => {
              if (e.key === "Enter") {
                e.preventDefault();
                go();
              }
            }}
            className="h-6 min-w-0 flex-1 bg-transparent text-[12px] text-vb-text outline-none placeholder:text-vb-text-3"
          />
          {input.trim() ? (
            <button
              type="button"
              title="打开"
              onClick={() => go()}
              className="shrink-0 text-[11px] text-vb-accent hover:underline"
            >
              打开
            </button>
          ) : null}
        </div>

        <button
          type="button"
          title="在新标签打开"
          disabled={!url}
          onClick={open_in_new_tab}
          className="h-6 shrink-0 rounded-full border border-vb-border px-2 text-[11px] leading-none text-vb-text-2 transition-colors hover:border-vb-border-strong hover:text-vb-text disabled:opacity-35"
        >
          在新标签打开 ↗
        </button>
      </div>

      {url ? (
        <div className="flex shrink-0 items-center justify-between gap-2 border-b border-vb-border bg-vb-surface-2/60 px-3 py-1.5 text-[11px] leading-relaxed text-vb-text-3">
          <span>
            若页面空白或拒绝连接，通常是目标站点设置了 X-Frame-Options / CSP，禁止被嵌入。
          </span>
          <button
            type="button"
            onClick={open_in_new_tab}
            className="shrink-0 font-medium text-vb-accent hover:underline"
          >
            在新标签打开
          </button>
        </div>
      ) : null}

      {!url ? (
        <div className="flex flex-1 flex-col items-center justify-center gap-2 p-6 text-center">
          <p className="m-0 text-[14px] font-semibold text-vb-text">从这里开始浏览</p>
          <p className="m-0 max-w-[300px] text-[12px] leading-relaxed text-vb-text-3">
            输入网址后回车；被站点策略拒绝嵌入时，可点右上角「在新标签打开」。
          </p>
          <div className="mt-1.5 flex flex-wrap justify-center gap-1.5">
            {QUICK_LINKS.map((link) => (
              <button
                key={link.url}
                type="button"
                onClick={() => go(link.url)}
                className={cn(
                  "h-6 rounded-full border border-vb-border px-2.5 text-[11px] text-vb-text-2",
                  "transition-colors hover:border-vb-border-strong hover:text-vb-text",
                )}
              >
                {link.label}
              </button>
            ))}
          </div>
        </div>
      ) : (
        <iframe
          key={reload_key}
          src={url}
          title="内嵌浏览器"
          className="min-h-0 w-full flex-1 border-0 bg-white"
        />
      )}
    </div>
  );
}
