import { ChevronDown, Clock, PanelLeft, Share, Sparkle, User } from "./Icons";

export default function ChatHeader({ sidebarOpen, onToggleSidebar, isChat }) {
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
          className="flex items-center gap-1 rounded-lg px-2 py-1.5 text-[14px] font-medium text-[#0d0d0d] hover:bg-black/[0.06] dark:text-[#ececec] dark:hover:bg-white/10"
        >
          ChatGPT
          <ChevronDown size={14} className="text-[#8f8f8f]" />
        </button>
      </div>

      <button
        type="button"
        className="absolute left-1/2 hidden -translate-x-1/2 items-center gap-1.5 rounded-full bg-[#f0efff] px-3 py-1.5 text-[13px] font-medium text-[#4b47d6] hover:bg-[#e7e5ff] sm:flex dark:bg-[#2d2b4a] dark:text-[#b9b5ff] dark:hover:bg-[#35325a]"
      >
        <Sparkle size={14} />
        Get Plus
      </button>

      <div className="flex items-center gap-1.5">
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
