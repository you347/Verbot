/**
 * beUI 组件廊（运行在 Verbot 内部）。
 *
 * 内容全部来自 beUI 官方预览文件（src/react/beui-host/previews/agents，原样复制，
 * 只改导入前缀），因此这里不写任何业务逻辑，只负责：分组导航 + 选中渲染。
 *
 * 主题不在这里切换：BeUISurface 已把 Verbot 的 data-theme 映射成 beUI 的 .dark。
 */
import { useState, type ComponentType } from "react";
import { cn } from "@beui/lib/utils";
import BeUISurface from "./BeUISurface";

import { AgentActivitySearchPreview } from "./previews/agents/agent-activity-search.preview";
import { AgentActivityStepsPreview } from "./previews/agents/agent-activity-steps.preview";
import { AgentActivityTextPreview } from "./previews/agents/agent-activity-text.preview";
import { AgentActivityToolsPreview } from "./previews/agents/agent-activity-tools.preview";
import { AgentActivityMixedPreview } from "./previews/agents/agent-activity.preview";
import { AgentProgressPreview } from "./previews/agents/agent-progress.preview";
import { AgentTracePreview } from "./previews/agents/agent-trace.preview";
import { AISidebarPreview } from "./previews/agents/ai-sidebar.preview";
import { ApprovalCardQuestionPreview } from "./previews/agents/approval-card-question.preview";
import { ApprovalCardReviewPreview } from "./previews/agents/approval-card-review.preview";
import { ChatAppPreview } from "./previews/agents/chat-app.preview";
import { CitationsPreview } from "./previews/agents/citations.preview";
import { CodeBlockPreview } from "./previews/agents/code-block.preview";
import { ContextMeterPreview } from "./previews/agents/context-meter.preview";
import { FileDiffPreview } from "./previews/agents/file-diff.preview";
import { ImageGenerationPreview } from "./previews/agents/image-generation.preview";
import { MessageBubblePreview } from "./previews/agents/message-bubble.preview";
import { MessageBubbleAvatarsPreview } from "./previews/agents/message-bubble-avatars.preview";
import { MessageBubbleCollapsiblePreview } from "./previews/agents/message-bubble-collapsible.preview";
import { MessageScrollerPreview } from "./previews/agents/message-scroller.preview";
import { MessagePreview } from "./previews/agents/message.preview";
import { PromptInputPreview } from "./previews/agents/prompt-input.preview";
import { ReasoningTextPreview } from "./previews/agents/reasoning-text.preview";
import { StreamingResponsePreview } from "./previews/agents/streaming-response.preview";
import { ThinkingShimmerPreview } from "./previews/agents/thinking-shimmer.preview";
import { TodoListPreview } from "./previews/agents/todo-list.preview";
import { ToolApprovalPreview } from "./previews/agents/tool-approval.preview";
import { ToolResultRequestPreview } from "./previews/agents/tool-result-request.preview";
import { ToolResultTerminalPreview } from "./previews/agents/tool-result-terminal.preview";
import { VoiceNotePreview } from "./previews/agents/voice-note.preview";
import { VoiceOrbPreview } from "./previews/agents/voice-orb.preview";

type Demo = {
  id: string;
  title: string;
  group: string;
  desc: string;
  Comp: ComponentType;
};

const DEMOS: Demo[] = [
  {
    id: "chat-app",
    title: "Chat App",
    group: "会话",
    desc: "完整对话工作台：导航 + 消息 + 流式回复 + 计划 + 审批 + 工具 + 代码 + 输入框",
    Comp: ChatAppPreview,
  },
  {
    id: "message",
    title: "Message",
    group: "会话",
    desc: "消息行 / 分组 / 头像 / 元信息 / 打字指示器",
    Comp: MessagePreview,
  },
  {
    id: "message-bubble",
    title: "Message Bubble · 基础",
    group: "会话",
    desc: "气泡默认样式",
    Comp: MessageBubblePreview,
  },
  {
    id: "message-bubble-avatars",
    title: "Message Bubble · 头像",
    group: "会话",
    desc: "带头像的独立气泡",
    Comp: MessageBubbleAvatarsPreview,
  },
  {
    id: "message-bubble-collapsible",
    title: "Message Bubble · 折叠",
    group: "会话",
    desc: "超长消息折叠展开",
    Comp: MessageBubbleCollapsiblePreview,
  },
  {
    id: "message-scroller",
    title: "Message Scroller",
    group: "会话",
    desc: "跟随流式输出，用户上滑即释放控制",
    Comp: MessageScrollerPreview,
  },
  {
    id: "prompt-input",
    title: "Prompt Input",
    group: "会话",
    desc: "自动增高输入框、模型选择、发送 / 停止动效",
    Comp: PromptInputPreview,
  },
  {
    id: "streaming-response",
    title: "Streaming Response",
    group: "回答",
    desc: "流式回答 + 完成操作 + 来源摘要",
    Comp: StreamingResponsePreview,
  },
  {
    id: "citations",
    title: "Citations",
    group: "回答",
    desc: "行内引用角标 + 可折叠来源集合",
    Comp: CitationsPreview,
  },
  {
    id: "image-generation",
    title: "Image Generation",
    group: "回答",
    desc: "排队 → 渐进细化 → 完成，全程不抖动",
    Comp: ImageGenerationPreview,
  },
  {
    id: "agent-activity",
    title: "Agent Activity · 混合",
    group: "进度",
    desc: "自适应活动流（推理 / 搜索 / 工具混合）",
    Comp: AgentActivityMixedPreview,
  },
  {
    id: "agent-activity-steps",
    title: "Agent Activity · 步骤",
    group: "进度",
    desc: "结构化步骤轨迹",
    Comp: AgentActivityStepsPreview,
  },
  {
    id: "agent-activity-tools",
    title: "Agent Activity · 工具",
    group: "进度",
    desc: "工具调用轨迹",
    Comp: AgentActivityToolsPreview,
  },
  {
    id: "agent-activity-search",
    title: "Agent Activity · 搜索",
    group: "进度",
    desc: "检索类轨迹",
    Comp: AgentActivitySearchPreview,
  },
  {
    id: "agent-activity-text",
    title: "Agent Activity · 文本",
    group: "进度",
    desc: "推理文本轨迹",
    Comp: AgentActivityTextPreview,
  },
  {
    id: "agent-trace",
    title: "Agent Trace",
    group: "进度",
    desc: "完整执行轨迹",
    Comp: AgentTracePreview,
  },
  {
    id: "todo-list",
    title: "Todo List",
    group: "进度",
    desc: "可折叠任务计划，状态标记形变",
    Comp: TodoListPreview,
  },
  {
    id: "agent-progress",
    title: "Agent Progress",
    group: "进度",
    desc: "活动图标 + 动词 + 实时计时",
    Comp: AgentProgressPreview,
  },
  {
    id: "reasoning-text",
    title: "Reasoning Text",
    group: "进度",
    desc: "推理文字级联 / 替换 / 打乱",
    Comp: ReasoningTextPreview,
  },
  {
    id: "thinking-shimmer",
    title: "Thinking Shimmer",
    group: "进度",
    desc: "状态文字微光",
    Comp: ThinkingShimmerPreview,
  },
  {
    id: "tool-result-terminal",
    title: "Tool Result · 终端",
    group: "工具",
    desc: "终端输出折叠为完成态",
    Comp: ToolResultTerminalPreview,
  },
  {
    id: "tool-result-request",
    title: "Tool Result · 请求",
    group: "工具",
    desc: "HTTP 请求 / 响应展示",
    Comp: ToolResultRequestPreview,
  },
  {
    id: "code-block",
    title: "Code Block",
    group: "工具",
    desc: "流式高亮、行号、聚焦行、复制反馈",
    Comp: CodeBlockPreview,
  },
  {
    id: "file-diff",
    title: "File Diff",
    group: "工具",
    desc: "文件变更披露、渐进行、变更计数",
    Comp: FileDiffPreview,
  },
  {
    id: "tool-approval",
    title: "Tool Approval",
    group: "审批",
    desc: "工具执行许可：允许一次 / 记住 / 拒绝",
    Comp: ToolApprovalPreview,
  },
  {
    id: "approval-card-question",
    title: "Approval Card · 提问",
    group: "审批",
    desc: "单选 / 多选问题卡",
    Comp: ApprovalCardQuestionPreview,
  },
  {
    id: "approval-card-review",
    title: "Approval Card · 复核",
    group: "审批",
    desc: "多步复核流程",
    Comp: ApprovalCardReviewPreview,
  },
  {
    id: "context-meter",
    title: "Context Meter",
    group: "周边",
    desc: "上下文窗口占用环 + 分段拆解",
    Comp: ContextMeterPreview,
  },
  {
    id: "voice-orb",
    title: "Voice Orb",
    group: "周边",
    desc: "液态语音可视化",
    Comp: VoiceOrbPreview,
  },
  {
    id: "voice-note",
    title: "Voice Note",
    group: "周边",
    desc: "麦克风展开录音条",
    Comp: VoiceNotePreview,
  },
  {
    id: "ai-sidebar",
    title: "AI Sidebar",
    group: "周边",
    desc: "AI 工作区侧边栏（文件夹 / 项目 / 文件）",
    Comp: AISidebarPreview,
  },
];

const GROUPS = ["会话", "回答", "进度", "工具", "审批", "周边"];

export default function Gallery() {
  const [activeId, setActiveId] = useState(DEMOS[0].id);
  const active = DEMOS.find((d) => d.id === activeId) ?? DEMOS[0];
  const { Comp } = active;

  return (
    <BeUISurface className="flex">
      <aside className="flex w-[248px] shrink-0 flex-col overflow-y-auto border-r border-border bg-card/60 px-3 py-4">
        <div className="px-2 pb-3">
          <div className="text-[13px] font-semibold tracking-tight">beUI · AI Agent</div>
          <div className="mt-0.5 text-[11px] text-muted-foreground">
            {DEMOS.length} 个官方演示 · 内置在 Verbot
          </div>
          <a
            href="/dashboard"
            className="mt-2 inline-block text-[11px] text-muted-foreground underline-offset-2 hover:underline"
          >
            ← 返回工作台
          </a>
        </div>
        {GROUPS.map((group) => (
          <div key={group} className="mb-2">
            <div className="px-2 py-1 text-[10px] font-medium uppercase tracking-wider text-muted-foreground">
              {group}
            </div>
            {DEMOS.filter((d) => d.group === group).map((d) => (
              <button
                key={d.id}
                type="button"
                onClick={() => setActiveId(d.id)}
                className={cn(
                  "press w-full rounded-md px-2 py-1.5 text-left text-[12.5px] transition-colors",
                  d.id === activeId
                    ? "bg-foreground text-background"
                    : "text-foreground/75 hover:bg-border/60 hover:text-foreground",
                )}
              >
                {d.title}
              </button>
            ))}
          </div>
        ))}
      </aside>

      <main className="flex min-w-0 flex-1 flex-col">
        <header className="flex items-start justify-between gap-4 border-b border-border px-6 py-4">
          <div className="min-w-0">
            <h1 className="truncate text-[15px] font-semibold tracking-tight">{active.title}</h1>
            <p className="mt-1 text-[12px] leading-relaxed text-muted-foreground">{active.desc}</p>
          </div>
        </header>

        <div className="min-h-0 flex-1 overflow-auto p-6">
          <div className="mx-auto w-full max-w-[980px] overflow-hidden rounded-xl border border-border bg-card p-4">
            <Comp key={active.id} />
          </div>
        </div>
      </main>
    </BeUISurface>
  );
}
