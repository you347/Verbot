/**
 * 智能体运行状态：beUI AnimatedToastStack（右下角）。
 *
 * 每个 Agent 一条会「原地变形」的提示：running 是旋转的 loading 岛，
 * 完成/失败/等待确认时同一个岛换成对应状态与文案，不堆一屏重复消息。
 * 数据只来自真实 WS `agent_status`，不轮询、不造状态。
 */
import { useEffect, useRef } from "react";
import {
  AnimatedToastStack,
  useAnimatedToastStack,
  type ToastInput,
  type ToastStatus
} from "@beui/components/motion/animated-toast-stack";
import BeUISurface from "../beui-host/BeUISurface";
import { wsClient, type AgentStatusEventData } from "@/ws/client";

interface StatusCopy {
  title: (name: string) => string;
  status: ToastStatus;
  /** 0 = 不自动消失（等下一次状态更新原地替换） */
  duration: number;
}

const COPY: Record<string, StatusCopy> = {
  running: {
    title: (name) => `${name} 开始执行`,
    status: "loading",
    duration: 0
  },
  waiting_input: {
    title: (name) => `${name} 等待你的确认`,
    status: "info",
    duration: 0
  },
  done: {
    title: (name) => `${name} 已完成本轮`,
    status: "success",
    duration: 4200
  },
  error: {
    title: (name) => `${name} 执行失败`,
    status: "error",
    duration: 6000
  }
};

export default function AgentStatusToasts() {
  const { toasts, showToast, dismissToast, pause, resume } = useAnimatedToastStack({
    defaultDuration: 4200,
    limit: 3
  });
  /** 每个 Agent 上一次展示过的状态，避免重复事件把岛反复重建 */
  const last_status = useRef(new Map<number, string>());

  useEffect(() => {
    const on_status = (data: AgentStatusEventData): void => {
      const agent_id = Number(data.agent_id);
      if (!Number.isFinite(agent_id)) return;
      const status = String(data.status);
      const toast_id = `agent-status-${agent_id}`;

      // idle 只用来收掉进行中的岛（真正的完成/失败已有对应状态）
      if (status === "idle") {
        if (last_status.current.has(agent_id)) {
          last_status.current.delete(agent_id);
          dismissToast(toast_id);
        }
        return;
      }

      if (last_status.current.get(agent_id) === status) return;
      last_status.current.set(agent_id, status);

      const copy = COPY[status];
      if (!copy) return;

      const input: ToastInput = {
        id: toast_id,
        title: copy.title(data.agent_name || `Agent #${agent_id}`),
        description: String(data.message || "").slice(0, 160) || undefined,
        status: copy.status,
        duration: copy.duration
      };
      showToast(input);
    };

    wsClient.on<AgentStatusEventData>("agent_status", on_status);
    return () => {
      wsClient.off<AgentStatusEventData>("agent_status", on_status);
    };
  }, [showToast, dismissToast]);

  return (
    <BeUISurface
      className="pointer-events-none fixed bottom-0 right-0 h-auto w-auto"
      style={{ zIndex: 2900 }}
    >
      <AnimatedToastStack
        toasts={toasts}
        onDismiss={dismissToast}
        position="bottom-right"
        fixed
        portal={false}
        maxVisible={3}
        onPause={pause}
        onResume={resume}
        labels={{ dismiss: "关闭状态提示", region: "智能体运行状态", more: "{count} 条更多" }}
      />
    </BeUISurface>
  );
}
