import { useState } from "react";
import { Liquid } from "liquid-gooey";
import { Pencil, Plus, Sparkle } from "../Icons";

/**
 * GooeyDock · 液态快捷坞（liquid-gooey）
 *
 * 右下角一颗主按钮，展开时两枚动作按钮像液滴一样向上分出、收回并与主体融合。
 * 三个按钮共用一个 fill，液态剪影才能和按钮表面无缝接上；
 * 收起时用 y 偏移把它们叠回主按钮，靠液体的融合把接缝吃掉。
 */
export default function GooeyDock({ onNewChat, onOpenLab, theme = "light" }) {
  const [open, setOpen] = useState(false);
  const dark = theme === "dark";
  const fill = dark ? "#303030" : "#ffffff";
  const shadow = dark
    ? "0 16px 38px rgba(0, 0, 0, 0.55)"
    : "0 16px 38px rgba(0, 0, 0, 0.14)";

  const buttonBase =
    "flex h-11 w-11 items-center justify-center rounded-full border border-black/[0.06] bg-white text-[#0d0d0d] transition-colors hover:bg-[#f6f6f6] dark:border-white/10 dark:bg-[#303030] dark:text-[#ececec] dark:hover:bg-[#383838]";

  return (
    <div className="fixed bottom-5 right-5 z-20 hidden md:block" data-gooey-dock>
      <div className="relative h-36 w-12">
        <Liquid
          blur={8}
          contrast={20}
          fill={fill}
          shadow={shadow}
          filterPadding={36}
          className="flex h-full w-full flex-col items-end justify-end gap-1.5"
        >
          <Liquid.Item x={0} y={open ? 0 : 100} transition="bouncy">
            <button
              type="button"
              aria-label="Open effects lab"
              title="Effects lab"
              tabIndex={open ? 0 : -1}
              onClick={() => {
                setOpen(false);
                onOpenLab?.();
              }}
              className={buttonBase}
            >
              <Sparkle size={17} />
            </button>
          </Liquid.Item>

          <Liquid.Item x={0} y={open ? 0 : 50} transition="bouncy" delay={40}>
            <button
              type="button"
              aria-label="New chat"
              title="New chat"
              tabIndex={open ? 0 : -1}
              onClick={() => {
                setOpen(false);
                onNewChat?.();
              }}
              className={buttonBase}
            >
              <Pencil size={17} />
            </button>
          </Liquid.Item>

          <Liquid.Item x={0} y={0} transition="bouncy">
            <button
              type="button"
              aria-label={open ? "Close quick actions" : "Open quick actions"}
              aria-expanded={open}
              onClick={() => setOpen((value) => !value)}
              className={buttonBase}
            >
              <Plus
                size={18}
                className={`transition-transform duration-300 ${open ? "rotate-45" : ""}`}
              />
            </button>
          </Liquid.Item>
        </Liquid>
      </div>
    </div>
  );
}
