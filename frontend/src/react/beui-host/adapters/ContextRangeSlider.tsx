/**
 * 最大上下文滑杆适配器：beUI RangeSlider。
 *
 * 刻度点 + 竖向胶囊拇指，落在每一档时回弹；拖动时由 Vue 侧同步
 * `update:modelValue` 与 `change`（父级已有防抖持久化与失败回滚）。
 */
import { RangeSlider } from "@beui/components/motion/range-slider";
import BeUISurface from "../BeUISurface";

export interface ContextRangeSliderProps {
  value: number;
  min: number;
  max: number;
  step: number;
  disabled?: boolean;
  aria_label?: string;
  format?: (value: number) => string;
  on_change?: (value: number) => void;
}

export default function ContextRangeSlider({
  value,
  min,
  max,
  step,
  disabled = false,
  aria_label,
  format,
  on_change
}: ContextRangeSliderProps) {
  return (
    <BeUISurface className="h-auto w-full">
      <RangeSlider
        value={value}
        min={min}
        max={max}
        step={step}
        disabled={disabled}
        onValueChange={(next) => on_change?.(next)}
        aria-label={aria_label}
        formatValueText={format ? (next) => format(next) : undefined}
        showTicks
        className="h-7 rounded-full bg-vb-surface-2"
      />
    </BeUISurface>
  );
}
