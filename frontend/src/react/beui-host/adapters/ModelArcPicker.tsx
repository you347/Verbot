/**
 * 弧形选择器适配器：beUI ArcPicker（side=right）。
 *
 * 模型、执行 Agent、权限模式共用同一套「弯曲列表 + 括号框」交互：
 * 滚动或拖拽经过哪一项就发哪一项，选中立即回调。
 */
import { ArcPicker, type ArcPickerOption } from "@beui/components/motion/arc-picker";
import BeUISurface from "../BeUISurface";

export interface ModelArcPickerProps {
  options: ArcPickerOption[];
  value?: string;
  onChange: (value: string) => void;
  /** 无障碍名称；不同用途（模型 / Agent / 权限）各自传自己的文案。 */
  aria_label?: string;
  /** 一屏可见项数；选项少时收窄面板高度。默认 7。 */
  visible_count?: number;
}

export default function ModelArcPicker({
  options,
  value,
  onChange,
  aria_label = "切换当前 Agent 的模型",
  visible_count = 7,
}: ModelArcPickerProps) {
  return (
    <BeUISurface className="h-auto w-full">
      <ArcPicker
        options={options}
        value={value}
        onValueChange={onChange}
        side="right"
        radius={200}
        itemHeight={38}
        visibleCount={Math.max(3, Math.min(Math.floor(visible_count), 7))}
        aria-label={aria_label}
        className="max-h-[266px]"
      />
    </BeUISurface>
  );
}
