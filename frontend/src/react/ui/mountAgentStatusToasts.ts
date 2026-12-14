/**
 * 智能体状态 Toast 宿主：命令式挂到 body，登录后任意路由都能看到右下角状态岛。
 */
import { createElement } from "react";
import { createRoot } from "react-dom/client";
import AgentStatusToasts from "./AgentStatusToasts";

if (typeof document !== "undefined" && document.body) {
  const host = document.createElement("div");
  host.id = "vb-agent-status-host";
  document.body.appendChild(host);
  createRoot(host).render(createElement(AgentStatusToasts));
}
