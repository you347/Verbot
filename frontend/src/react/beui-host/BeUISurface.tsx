/**
 * BeUISurface · beUI 组件的宿主外壳。
 *
 * 只做两件事：
 *   1. 挂上 `.vb-beui` 作用域类 —— beUI 的主题令牌（--border / --background …）全部收在
 *      这个类下面，不会污染 Verbot 在 `:root` 上的既有令牌；
 *   2. 把 Verbot 的 `<html data-theme>` 同步成 `.dark` —— beUI 的 `dark:` 变体依赖
 *      `.dark` 祖先类，而不是 prefers-color-scheme。
 *
 * 约束：不引入 Pinia，避免 React 树反向依赖 Vue 状态。
 */
import { useEffect, useState, type HTMLAttributes, type ReactNode } from "react";
import { cn } from "@beui/lib/utils";
import "@/styles/beui.css";

function read_theme(): "dark" | "light" {
  // Verbot 的 theme.css 以 `:root, :root[data-theme='dark']` 为暗色，缺省即暗色。
  return document.documentElement.dataset.theme === "light" ? "light" : "dark";
}

export function useVerbotTheme(): "dark" | "light" {
  const [theme, setTheme] = useState<"dark" | "light">(() =>
    typeof document === "undefined" ? "dark" : read_theme(),
  );

  useEffect(() => {
    const root = document.documentElement;
    const observer = new MutationObserver(() => set_theme_from_attr(root, setTheme));
    observer.observe(root, { attributes: true, attributeFilter: ["data-theme"] });
    return () => observer.disconnect();
  }, []);

  return theme;
}

function set_theme_from_attr(
  root: HTMLElement,
  set: (value: "dark" | "light") => void,
): void {
  set(root.dataset.theme === "light" ? "light" : "dark");
}

export interface BeUISurfaceProps extends HTMLAttributes<HTMLDivElement> {
  children: ReactNode;
}

export default function BeUISurface({ children, className, ...rest }: BeUISurfaceProps) {
  const theme = useVerbotTheme();
  return (
    <div className={cn("vb-beui h-full w-full", theme === "dark" && "dark", className)} {...rest}>
      {children}
    </div>
  );
}
