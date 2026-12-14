/**
 * 全局 Alert 宿主的命令式挂载入口。
 *
 * 为什么不放进 App.vue：
 *   - 登录页、React 独立窗口、错误态页面也要能弹产品提示；
 *   - 挂到 body 后不受 Vue 路由切换与布局影响，也不会在页面底部留下占位节点。
 */
import { createElement } from "react";
import { createRoot } from "react-dom/client";
import AlertHost from "./AlertHost";

if (typeof document !== "undefined" && document.body) {
  const host = document.createElement("div");
  host.id = "vb-alert-host";
  document.body.appendChild(host);
  createRoot(host).render(createElement(AlertHost));
}
