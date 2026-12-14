/**
 * 上下文用量适配器：beUI ContextMeter。
 *
 * 只用后端真实给出的 tokens_used / token_budget：
 * 没设预算时不渲染（没有 limit 就没有分母，不编造百分比）。
 */
import { ContextMeter, type ContextSegment } from "@beui/components/agents/context-meter";
import BeUISurface from "../BeUISurface";

export interface ContextMeterCardProps {
  used: number;
  limit: number;
  /** 可选分段（例如按步骤拆分）；缺省时用单段「已用」 */
  segments?: ContextSegment[];
  onCompact?: () => void;
}

const LABELS = {
  trigger: "上下文：已用 {percent}%，{used} / {limit} tokens",
  collapse: "收起上下文明细",
  tokens: "/ {limit} tokens",
  free: "剩余",
  warning: "接近上限，可压缩以释放空间。",
  danger: "即将占满，较早的消息可能被丢弃。",
  compact: "压缩",
  compacting: "压缩中",
  warningReached: "上下文已用 {percent}%",
};

function fmt_tokens(value: number): string {
  if (value >= 1_000_000) return `${(value / 1_000_000).toFixed(2)}M`;
  if (value >= 10_000) return `${(value / 1000).toFixed(1)}k`;
  return String(value);
}

export default function ContextMeterCard({
  used,
  limit,
  segments,
  onCompact,
}: ContextMeterCardProps) {
  if (!limit || limit <= 0) return null;
  const list: ContextSegment[] =
    segments && segments.length
      ? segments
      : [{ key: "used", label: "已用", tokens: Math.max(0, used) }];

  return (
    <BeUISurface className="h-auto w-full">
      <ContextMeter
        segments={list}
        limit={limit}
        formatTokens={fmt_tokens}
        onCompact={onCompact}
        labels={LABELS}
      />
    </BeUISurface>
  );
}
