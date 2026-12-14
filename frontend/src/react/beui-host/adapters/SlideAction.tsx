/**
 * 滑动确认按钮适配器：beUI SlideActionButton。
 *
 * 注销账号这类不可逆操作不再用「点一下 + 确认框」，而是把滑块拖到终点；
 * 松手未过阈值会弹回，键盘 Enter / Space 也可完成。
 */
import { SlideActionButton } from "@beui/components/motion/slide-action-button";
import BeUISurface from "../BeUISurface";

export interface SlideActionProps {
  label: string;
  complete_label?: string;
  on_complete?: () => void;
}

export default function SlideAction({
  label,
  complete_label = "已提交",
  on_complete
}: SlideActionProps) {
  return (
    <BeUISurface className="h-auto w-auto">
      <SlideActionButton
        onComplete={on_complete}
        completeLabel={complete_label}
        className="h-12 w-56 bg-[color-mix(in_srgb,var(--st-error)_12%,var(--surface-2))]"
        thumbClassName="size-10 rounded-2xl"
      >
        {label}
      </SlideActionButton>
    </BeUISurface>
  );
}
