/**
 * 聊天区右侧轮次刻度：beUI Preview Rail。
 *
 * 只按「用户每轮发出的消息」打点，悬停出现该轮摘要，点击滚回那条消息。
 * 与洞察栏的 RoundTimelineRail 是两件事：那个按任务轮次导航，这个按消息定位。
 */
import { useMemo } from "react";
import { PreviewRail, type PreviewRailItem } from "@beui/components/motion/preview-rail";
import { cn } from "@beui/lib/utils";
import { use_verbot_theme } from "@/react/host/useTheme";

export interface ChatTurnItem {
  id: number;
  /** 从 1 开始的轮次序号。 */
  index: number;
  /** 用户消息原文（预览卡里截断展示）。 */
  excerpt: string;
  time?: string;
}

export interface ChatTurnRailProps {
  items: ChatTurnItem[];
  /** 当前高亮的用户消息 id。 */
  activeId?: number | null;
  onSelect: (message_id: number) => void;
}

export default function ChatTurnRail({ items, activeId = null, onSelect }: ChatTurnRailProps) {
  const theme = use_verbot_theme();

  const rail_items = useMemo<PreviewRailItem[]>(
    () =>
      items.map((item) => ({
        id: String(item.id),
        label: `第 ${item.index} 轮`,
        description: item.excerpt
      })),
    [items]
  );

  const by_id = useMemo(() => new Map(items.map((item) => [String(item.id), item])), [items]);

  if (!items.length) return null;

  const render_preview = (item: PreviewRailItem) => {
    const turn = by_id.get(item.id);
    if (!turn) return null;
    return (
      <div
        data-chat-turn-preview
        className="w-[240px] rounded-2xl border border-vb-border bg-vb-elevated p-3 shadow-xl"
      >
        <p className="m-0 text-xs font-medium text-vb-text">{item.label}</p>
        <p className="mt-1 mb-0 line-clamp-3 whitespace-pre-wrap text-xs leading-relaxed text-vb-text-2">
          {turn.excerpt}
        </p>
        {turn.time ? <p className="mt-1 mb-0 text-[11px] text-vb-text-3">{turn.time}</p> : null}
      </div>
    );
  };

  return (
    <div
      className={cn("flex h-full min-h-0 w-full flex-col items-end justify-center", theme === "dark" && "dark", "vb-beui")}
      data-chat-turn-rail
    >
      <PreviewRail
        items={rail_items}
        orientation="vertical"
        previewSide="before"
        itemSize={22}
        activeId={activeId != null ? String(activeId) : undefined}
        highlightActive
        renderPreview={render_preview}
        onItemSelect={(item) => onSelect(Number(item.id))}
        labels={{ label: "对话轮次" }}
        // 竖排导航贴右，预览层用 240px 定宽向左铺开：默认的 left-4 会让窄容器宽度为负，
        // 卡片反被推到右边、被会话区的 overflow:hidden 裁掉。
        className="max-h-full min-h-0"
        railClassName="ml-auto max-h-full overflow-y-auto"
        previewContainerClassName="left-auto w-[240px]"
      />
    </div>
  );
}
