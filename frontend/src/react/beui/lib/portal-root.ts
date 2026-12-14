/**
 * beUI 浮层统一 portal 宿主。
 *
 * beUI 的 Tooltip / Popover / Menu 默认 portal 到 document.body；一旦离开
 * `.vb-beui` 容器，`bg-background` / `text-foreground` / `dark:` 都会丢失。
 * 这里提供一个常驻的 `.vb-beui` 宿主，并跟随 Verbot 的 data-theme 同步 `.dark`。
 */

let portal_root: HTMLDivElement | null = null;
let theme_observer: MutationObserver | null = null;

function sync_theme(root: HTMLElement): void {
  const is_dark = document.documentElement.dataset.theme !== "light";
  root.classList.toggle("dark", is_dark);
}

export function get_beui_portal_root(): HTMLElement {
  if (typeof document === "undefined" || !document.body) return document.body;

  if (portal_root?.isConnected) return portal_root;

  const root = document.createElement("div");
  root.id = "vb-beui-portal";
  root.className = "vb-beui";
  // 宿主本身不参与布局，只提供主题令牌与 portal 挂载点
  root.style.display = "contents";
  sync_theme(root);
  document.body.appendChild(root);

  theme_observer?.disconnect();
  if (typeof MutationObserver !== "undefined") {
    theme_observer = new MutationObserver(() => sync_theme(root));
    theme_observer.observe(document.documentElement, {
      attributes: true,
      attributeFilter: ["data-theme"]
    });
  }

  portal_root = root;
  return root;
}
