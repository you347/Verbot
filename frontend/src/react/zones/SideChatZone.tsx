/**
 * 侧边对话（React 区域 · beUI 升级版）。
 *
 * 与原 SideChatTab.vue 的行为一致：独立会话，不写入主会话 store；
 * 首次发送时由后端自动建任务，本标签自己轮询该会话消息与任务状态。
 *
 * 界面换成 beUI 原生：Message / MessageBubble 承载消息，PromptInput 承载输入与发送/停止动效。
 */
import { useCallback, useEffect, useRef, useState } from "react";
import { Message, MessageContent } from "@beui/components/agents/message";
import { MessageBubble, MessageBubbleContent } from "@beui/components/agents/message-bubble";
import { MessageScroller } from "@beui/components/agents/message-scroller";
import { StreamingResponse } from "@beui/components/agents/streaming-response";
import { ThinkingShimmer } from "@beui/components/agents/loading-states/thinking-shimmer";
import { PromptInput } from "@beui/components/agents/prompt-input";
import { cn } from "@beui/lib/utils";
import { use_verbot_theme } from "@/react/host/useTheme";
import { getTask, sendSessionMessage, type ConversationMessage } from "@/api/task";
import { listSessionMessages } from "@/api/session";

const RUNNING_STATUSES = [
  "created",
  "planning",
  "executing",
  "retrying",
  "waiting_input",
  "paused",
];

export interface SideChatZoneProps {
  agent_id?: number | null;
  workspace_path?: string;
}

interface SideMessage {
  role: string;
  content: string;
  created_at: string;
}

function uuid(): string {
  const c = globalThis.crypto;
  if (c && typeof c.randomUUID === "function") return c.randomUUID();
  return `side-${Date.now()}-${Math.random().toString(36).slice(2, 10)}`;
}

export default function SideChatZone({ agent_id = null, workspace_path = "" }: SideChatZoneProps) {
  // beUI 主题令牌都收在 .vb-beui 下，区域根节点必须自己挂上作用域与深色类
  const theme = use_verbot_theme();
  const session_id = useRef(`side-${uuid()}`);
  const [task_id, set_task_id] = useState<number | null>(null);
  const [messages, set_messages] = useState<SideMessage[]>([]);
  const [input, set_input] = useState("");
  const [busy, set_busy] = useState(false);
  const [error, set_error] = useState("");
  const [run_status, set_run_status] = useState("");
  const [polling, set_polling] = useState(false);
  const [sync_error, set_sync_error] = useState("");
  const timer = useRef<number | null>(null);
  const deadline = useRef(0);
  const failures = useRef(0);

  const task_running = RUNNING_STATUSES.includes(run_status);
  // 只有“任务在跑 + 轮询在跑”才算运行态；停止刷新后不能继续显示思考中/loading
  const running = task_running && polling;

  const stop_poll = useCallback(() => {
    if (timer.current != null) {
      window.clearInterval(timer.current);
      timer.current = null;
    }
    set_polling(false);
  }, []);

  const pause_poll = useCallback(
    (reason: string) => {
      stop_poll();
      set_sync_error(reason);
    },
    [stop_poll],
  );

  const refresh = useCallback(async (): Promise<void> => {
    if (task_id == null) return;
    try {
      const [session, task] = await Promise.all([
        listSessionMessages(session_id.current, { limit: 100 }),
        getTask(task_id),
      ]);
      const items = (session.items ?? []) as ConversationMessage[];
      set_messages(
        items
          .filter((m) => ["user", "assistant", "system"].includes(String(m.role)))
          .map((m) => ({
            role: String(m.role),
            content: String(m.content ?? ""),
            created_at: m.created_at,
          })),
      );
      const status = String(task.status ?? "");
      set_run_status(status);
      failures.current = 0;
      set_sync_error("");
      if (["done", "error", "cancelled", "failed"].includes(status)) {
        stop_poll();
        return;
      }
    } catch (e) {
      failures.current += 1;
      set_sync_error(e instanceof Error && e.message ? e.message : "刷新失败，可重新同步");
      // 连续失败不再假装仍在运行；保留手动重新同步入口
      if (failures.current >= 3) {
        pause_poll("连续刷新失败，已暂停更新");
        return;
      }
    }
    if (Date.now() > deadline.current) {
      pause_poll("已暂停更新（超过 120 秒），可重新同步");
    }
  }, [task_id, stop_poll, pause_poll]);

  const start_poll = useCallback(() => {
    if (task_id == null) return;
    stop_poll();
    failures.current = 0;
    set_sync_error("");
    set_polling(true);
    deadline.current = Date.now() + 120_000;
    timer.current = window.setInterval(() => void refresh(), 1500);
    void refresh();
  }, [task_id, refresh, stop_poll]);

  useEffect(() => () => stop_poll(), [stop_poll]);

  async function send(text: string): Promise<void> {
    const value = text.trim();
    if (!value || agent_id == null) return;
    if (task_running) {
      set_error("侧边任务仍在执行，请稍候");
      return;
    }
    set_error("");
    set_input("");
    set_busy(true);
    set_messages((prev) => [
      ...prev,
      { role: "user", content: value, created_at: new Date().toISOString() },
    ]);
    try {
      const data = await sendSessionMessage(session_id.current, {
        content: value,
        input_type: "text",
        agent_id,
        command_mode: "goal",
        workspace_path: workspace_path || "",
        permission_mode: "workspace_write",
        attachments: null,
      });
      set_task_id(data.task_id);
      set_run_status(data.status);
      start_poll();
    } catch (e) {
      set_error(e instanceof Error ? e.message : "发送失败");
    } finally {
      set_busy(false);
    }
  }

  // 任务 id 变化后立刻开轮询（start_poll 内部依赖最新 task_id，用 effect 兜底）
  useEffect(() => {
    if (task_id != null) start_poll();
  }, [task_id, start_poll]);

  return (
    <div
      className={cn(
        "vb-beui flex min-h-0 flex-1 flex-col bg-vb-bg",
        theme === "dark" && "dark",
      )}
    >
      <div className="flex shrink-0 items-center gap-2 border-b border-vb-border px-3 py-1.5">
        <span className="text-[12px] font-semibold text-vb-text">侧边对话</span>
        <span className="min-w-0 flex-1 truncate text-[11px] text-vb-text-3">
          独立会话，不打断主任务
        </span>
        {run_status ? (
          <span
            className={cn(
              "shrink-0 rounded-full px-1.5 py-[1px] text-[10px]",
              running
                ? "bg-[color-mix(in_srgb,var(--st-running)_15%,transparent)] text-vb-running"
                : "bg-vb-surface-2 text-vb-text-3",
            )}
          >
            {task_running && !polling ? "已暂停" : run_status}
          </span>
        ) : null}
      </div>

      {!polling && task_id != null && task_running ? (
        <div className="flex shrink-0 items-center gap-2 border-b border-vb-border px-3 py-1.5 text-[11px] text-vb-text-3">
          <span className="min-w-0 flex-1 truncate">{sync_error || "已暂停更新"}</span>
          <button
            type="button"
            onClick={start_poll}
            className="shrink-0 rounded-full border border-vb-border px-2 py-0.5 text-[11px] text-vb-text-2 transition-colors hover:bg-vb-surface-hover hover:text-vb-text"
          >
            重新同步
          </button>
        </div>
      ) : null}

      <MessageScroller
        className="min-h-0 flex-1"
        viewportClassName="px-3 py-2.5"
        contentClassName="flex flex-col gap-2"
        busy={busy || running}
        label="侧边对话"
        jumpButton
        labels={{ jumpToLatest: "回到最新消息", label: "侧边对话" }}
      >
        {!messages.length ? (
          <p className="m-auto max-w-[280px] px-3 py-5 text-center text-[12px] leading-relaxed text-vb-text-3">
            问一些不影响主任务的问题；首次发送时会自动创建独立会话。
          </p>
        ) : (
          messages.map((message, index) => {
            const is_user = message.role === "user";
            const is_assistant = message.role === "assistant";
            return (
              <Message
                key={`${message.role}-${index}-${message.created_at}`}
                from={is_user ? "user" : "assistant"}
                animateIn
              >
                <MessageContent>
                  <MessageBubble
                    variant={is_user ? "solid" : "soft"}
                    align={is_user ? "end" : "start"}
                    className="max-w-[88%]"
                  >
                    <MessageBubbleContent className="whitespace-pre-wrap break-words text-[12.5px] leading-relaxed">
                      {is_assistant ? (
                        <StreamingResponse
                          status="complete"
                          copyText={message.content}
                          announce={false}
                          labels={{ copy: "复制回答", copied: "已复制" }}
                          className="text-[12.5px] leading-relaxed"
                          contentClassName="whitespace-pre-wrap break-words"
                        >
                          {message.content}
                        </StreamingResponse>
                      ) : (
                        message.content
                      )}
                    </MessageBubbleContent>
                  </MessageBubble>
                </MessageContent>
              </Message>
            );
          })
        )}
        {running ? (
          <div className="px-0.5">
            <ThinkingShimmer className="text-[11px]">思考中…</ThinkingShimmer>
          </div>
        ) : null}
      </MessageScroller>

      {error ? (
        <p className="m-0 px-3 py-1.5 text-[11px] text-vb-error">{error}</p>
      ) : null}

      <div className="shrink-0 border-t border-vb-border">
        <PromptInput
          value={input}
          onValueChange={set_input}
          onSubmit={(value) => void send(value)}
          loading={busy || running}
          onStop={() => pause_poll("已暂停更新，可重新同步")}
          minRows={2}
          maxRows={6}
          labels={{
            placeholder: "输入问题，Enter 发送，Shift+Enter 换行",
            label: "侧边对话输入",
            send: "发送",
            stop: "停止刷新",
            addToPrompt: "添加到输入",
            chooseModel: "选择模型",
            commands: "命令",
          }}
        />
      </div>

      {agent_id == null ? (
        <p className="m-0 px-3 py-1.5 text-[11px] text-vb-error">
          请先在主会话里选择执行 Agent。
        </p>
      ) : null}
    </div>
  );
}
