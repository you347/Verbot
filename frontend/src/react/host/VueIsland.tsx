/**
 * Vue 岛宿主（React → Vue 方向，与 ReactIsland.vue 互为镜像）。
 *
 * 用途：React 区域里嵌回「大而稳、不值得重写」的 Vue 组件
 * （例如右栏的 WorkspaceFileView：Office / PDF / 图片预览分支较多）。
 *
 * 契约：
 *   - `component`：动态 import 的 Vue 组件模块；
 *   - `props`：每次 React 渲染同步进 Vue 的响应式 props（浅层对象，变化即更新）；
 *   - `on`：Vue emit 监听，键名用 Vue 的 props 形态（`onStop` / `onEdit_plan`）。
 *
 * 边界：
 *   - 每个岛独立 createApp，但共用全局 pinia（Vue 面板里的 store 与主应用一致）；
 *   - 宿主与内部容器都 `display: contents`，让 Vue 组件根节点直接成为父级 flex 子项，
 *     与迁移前「组件直接写在 .rw__pane 里」的布局完全一致。
 */
import { useEffect, useRef } from "react";
import { createApp, h, reactive, type App, type Component } from "vue";
import { pinia } from "@/stores/pinia";

export interface VueIslandProps {
  component: () => Promise<{ default: Component }>;
  props?: Record<string, unknown>;
  on?: Record<string, (...args: unknown[]) => void>;
  className?: string;
}

export default function VueIsland({ component, props = {}, on = {}, className }: VueIslandProps) {
  const host = useRef<HTMLDivElement | null>(null);
  const app_ref = useRef<App | null>(null);
  const state_ref = useRef<Record<string, unknown> | null>(null);

  // 模块只加载一次；props / 事件每次渲染同步（Vue 侧是响应式对象，赋值即更新）
  useEffect(() => {
    let disposed = false;
    const host_el = host.current;
    if (!host_el) return;

    // 事件监听也放进响应式 props：父级重新渲染换了回调时，Vue 侧能拿到最新闭包
    const state = reactive<Record<string, unknown>>({ ...props, ...on });
    state_ref.current = state;

    void component().then((mod) => {
      if (disposed || !host.current) return;
      const app = createApp({
        render: () => h(mod.default, state),
      });
      app.use(pinia);
      const container = document.createElement("div");
      container.className = "vb-vue-island";
      container.style.display = "contents";
      app.mount(container);
      host.current.appendChild(container);
      app_ref.current = app;
    });

    return () => {
      disposed = true;
      state_ref.current = null;
      const app = app_ref.current;
      app_ref.current = null;
      // 与 Vue 侧一致的时序：让当前帧的 DOM 清理先完成
      if (app) queueMicrotask(() => app.unmount());
    };
    // 只在组件身份变化时重建；props 同步走下面的 effect
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [component]);

  useEffect(() => {
    const state = state_ref.current;
    if (!state) return;
    Object.assign(state, props, on);
  });

  return (
    <div
      ref={host}
      className={className}
      data-vue-island
      style={{ display: "contents" }}
    />
  );
}
