import AgentAvatar from "./effects/AgentAvatar";
import BeamCard from "./effects/BeamCard";
import { ChevronDown, Clock, PanelLeft, Share, Sparkle, User } from "./Icons";

export default function ChatHeader({
  sidebarOpen,
  onToggleSidebar,
  isChat,
  busy,
  theme,
  onOpenLab,
}) {
  return (
    <header className="relative flex h-[52px] shrink-0 items-center justify-between gap-2 px-3">
      <div className="flex items-center gap-1">
        {!sidebarOpen ? (
          <button
            type="button"
            onClick={onToggleSidebar}
            aria-label="Open sidebar"
            className="mr-1 flex h-8 w-8 items-center justify-center rounded-lg text-[#5d5d5d] hover:bg-black/[0.06] dark:text-[#b4b4b4] dark:hover:bg-white/10"
          >
            <PanelLeft size={18} />
          </button>
        ) : null}
        <button
          type="button"
          className="flex items-center gap-1.5 rounded-lg py-1 pl-1 pr-2 text-[14px] font-medium text-[#0d0d0d] hover:bg-black/[0.06] dark:text-[#ececec] dark:hover:bg-white/10"
        >
          <AgentAvatar
            type="clover"
            size={26}
            state={busy ? "working" : "default"}
            theme={theme === "dark" ? "dark" : "light"}
          />
          ChatGPT
          <ChevronDown size={14} className="text-[#8f8f8f]" />
        </button>
      </div>

      <div className="absolute left-1/2 hidden -translate-x-1/2 sm:block">
        <BeamCard
          size="sm"
          colorVariant="ocean"
          strength={0.85}
          theme={theme === "dark" ? "dark" : "light"}
        >
          <button
            type="button"
            className="flex items-center gap-1.5 rounded-full bg-[#f0efff] px-3 py-1.5 text-[13px] font-medium text-[#4b47d6] hover:bg-[#e7e5ff] dark:bg-[#2d2b4a] dark:text-[#b9b5ff] dark:hover:bg-[#35325a]"
          >
            <Sparkle size={14} />
            Get Plus
          </button>
        </BeamCard>
      </div>

      <div className="flex items-center gap-1.5">
        <button
          type="button"
          onClick={onOpenLab}
          aria-label="Open effects lab"
          className="flex h-8 items-center justify-center gap-1.5 rounded-full border border-black/[0.08] px-2 text-[13px] text-[#0d0d0d] hover:bg-black/[0.04] sm:px-3 dark:border-white/15 dark:text-[#ececec] dark:hover:bg-white/10"
        >
          <Sparkle size={15} />
          <span className="hidden sm:inline">Effects</span>
        </button>
        {isChat ? (
          <button
            type="button"
            aria-label="Share chat"
            className="hidden h-8 w-8 items-center justify-center rounded-lg text-[#5d5d5d] hover:bg-black/[0.06] sm:flex dark:text-[#b4b4b4] dark:hover:bg-white/10"
          >
            <Share size={17} />
          </button>
        ) : null}
        <button
          type="button"
          className="flex h-8 items-center gap-1.5 rounded-full border border-black/[0.08] px-3 text-[13px] text-[#0d0d0d] hover:bg-black/[0.04] dark:border-white/15 dark:text-[#ececec] dark:hover:bg-white/10"
        >
          <Clock size={15} />
          <span className="hidden sm:inline">Temporary</span>
        </button>
        <button
          type="button"
          aria-label="Account"
          className="flex h-7 w-7 items-center justify-center rounded-full bg-[#1f1f1f] text-white dark:bg-[#ececec] dark:text-[#1f1f1f]"
        >
          <User size={16} />
        </button>
      </div>
    </header>
  );
}
