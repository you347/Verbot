/**
 * 思考强度滑杆适配器：beUI RangeSlider。
 *
 * 档位是离散的（关 / 低 / 中 / 高 / 极高），所以每档一个刻度点；
 * 拖动经过哪一档就发哪一档，父级乐观更新并持久化到 Agent 配置。
 */
import { RangeSlider } from "@beui/components/motion/range-slider";
import { cn } from "@beui/lib/utils";
import BeUISurface from "../BeUISurface";

export interface LevelRangeSliderProps {
  /** 档位文案（从低到高）。 */
  labels: string[];
  /** 当前档位下标。 */
  value: number;
  disabled?: boolean;
  on_change?: (value: number) => void;
}

export default function LevelRangeSlider({
  labels,
  value,
  disabled = false,
  on_change
}: LevelRangeSliderProps) {
  const max = Math.max(labels.length - 1, 0);
  return (
    <BeUISurface className="h-auto w-full">
      <div data-level-slider>
        <RangeSlider
          value={Math.min(Math.max(value, 0), max)}
          min={0}
          max={max}
          step={1}
          disabled={disabled || labels.length < 2}
          onValueChange={(next) => on_change?.(next)}
          aria-label="思考强度"
          formatValueText={(next) => labels[Math.round(next)] ?? String(next)}
          showTicks
          className="h-8 rounded-full bg-vb-surface-2"
        />
        <div className="mt-1 flex items-center justify-between gap-1 text-[11px] leading-4 text-muted-foreground">
          {labels.map((label, index) => (
            <span
              key={`${label}-${index}`}
              className={cn(
                "transition-colors",
                index === value && "font-medium text-foreground"
              )}
            >
              {label}
            </span>
          ))}
        </div>
      </div>
    </BeUISurface>
  );
}
