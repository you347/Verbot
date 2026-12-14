/**
 * 读取 Verbot 主题（`<html data-theme>`）。
 *
 * React 页面不经过 BeUISurface 时也要跟随深浅色：Verbot 的 theme.css 以
 * `:root, :root[data-theme='dark']` 为暗色，缺省即暗色。
 */
import { useEffect, useState } from "react";

function read(): "dark" | "light" {
  if (typeof document === "undefined") return "dark";
  return document.documentElement.dataset.theme === "light" ? "light" : "dark";
}

export function use_verbot_theme(): "dark" | "light" {
  const [theme, set_theme] = useState<"dark" | "light">(read);

  useEffect(() => {
    const root = document.documentElement;
    const observer = new MutationObserver(() =>
      set_theme(root.dataset.theme === "light" ? "light" : "dark"),
    );
    observer.observe(root, { attributes: true, attributeFilter: ["data-theme"] });
    return () => observer.disconnect();
  }, []);

  return theme;
}
