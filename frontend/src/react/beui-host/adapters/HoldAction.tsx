/**
 * 长按操作按钮适配器：beUI HoldActionButton。
 *
 * 用于「清空」这类不可撤销、但不值得再弹一层确认框的操作：
 * 按住 1.2 秒，液体从底部填满即执行；提前松手自动取消。
 */
import { HoldActionButton } from "@beui/components/motion/hold-action-button";
import BeUISurface from "../BeUISurface";

export interface HoldActionProps {
  label: string;
  /** 按住时显示的文案。 */
  holding_label?: string;
  /** 完成时显示的文案。 */
  complete_label?: string;
  /** 需要按住的毫秒数。 */
  hold_duration?: number;
  disabled?: boolean;
  on_complete?: () => void;
}

export default function HoldAction({
  label,
  holding_label = "继续按住…",
  complete_label = "已完成",
  hold_duration = 1200,
  disabled = false,
  on_complete
}: HoldActionProps) {
  return (
    <BeUISurface className="h-auto w-auto">
      <HoldActionButton
        disabled={disabled}
        holdDuration={hold_duration}
        holdingLabel={holding_label}
        completeLabel={complete_label}
        onHoldComplete={on_complete}
        className="h-9 min-w-0 px-5 text-xs"
        labelClassName="whitespace-nowrap"
      >
        {label}
      </HoldActionButton>
    </BeUISurface>
  );
}
