/**
 * 空态主行动按钮适配器：beUI ExpandingArrowButton。
 *
 * 平时是一颗带点状箭头的方寸胶囊，hover / focus 时底胶囊横向展开、
 * 箭头拖出一串渐隐的点，把「点这里继续」做得比纯文字按钮更明确。
 */
import { ExpandingArrowButton } from "@beui/components/motion/expanding-arrow-button";
import BeUISurface from "../BeUISurface";

export interface ExpandingCtaProps {
  label: string;
  disabled?: boolean;
  on_click?: () => void;
}

export default function ExpandingCta({ label, disabled = false, on_click }: ExpandingCtaProps) {
  return (
    <BeUISurface className="h-auto w-auto">
      <ExpandingArrowButton
        disabled={disabled}
        onClick={on_click}
        className="h-10 min-w-0 bg-vb-text text-vb-bg"
        labelClassName="ml-[68px] mr-4 text-sm font-medium"
      >
        {label}
      </ExpandingArrowButton>
    </BeUISurface>
  );
}
