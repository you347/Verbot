/**
 * 全局开关适配器：beUI Switch。
 *
 * 替换 Element Plus 的 el-switch：弹簧驱动的滑块 + 按下压感。
 * 声音默认关闭，避免设置页批量渲染时此起彼伏。
 */
import { Switch } from "@beui/components/motion/switch";
import BeUISurface from "../BeUISurface";

export interface SwitchFieldProps {
  checked: boolean;
  disabled?: boolean;
  label?: string;
  aria_label?: string;
  on_checked_change?: (checked: boolean) => void;
}

export default function SwitchField({
  checked,
  disabled = false,
  label,
  aria_label,
  on_checked_change
}: SwitchFieldProps) {
  return (
    <BeUISurface className="h-auto w-auto">
      <Switch
        checked={checked}
        disabled={disabled}
        label={label}
        ariaLabel={aria_label}
        onCheckedChange={(next) => on_checked_change?.(next)}
      />
    </BeUISurface>
  );
}
