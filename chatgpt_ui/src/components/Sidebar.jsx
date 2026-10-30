import {
  CanvasBlob,
  Compass,
  DalleDots,
  Grid,
  Library,
  Logo,
  Moon,
  PanelLeft,
  Pencil,
  Search,
  Sparkle,
  Sun,
} from "./Icons";

const itemBase =
  "flex h-9 w-full items-center gap-2.5 rounded-lg px-2 text-left text-[14px] text-[#0d0d0d] transition-colors hover:bg-black/[0.06] dark:text-[#ececec] dark:hover:bg-white/10";

function NavItem({ icon, label, badge, onClick, active }) {
  return (
    <button
      type="button"
      onClick={onClick}
      className={`${itemBase} ${active ? "bg-black/[0.06] dark:bg-white/10" : ""}`}
    >
      <span className="text-[#0d0d0d] dark:text-[#ececec]">{icon}</span>
      <span className="truncate">{label}</span>
      {badge ? (
        <span className="ml-auto text-[12px] text-[#8f8f8f] dark:text-[#9b9b9b]">{badge}</span>
      ) : null}
    </button>
  );
}

export default function Sidebar({
  open,
  onClose,
  chats,
  activeId,
  onNewChat,
  onSelectChat,
  theme,
  onToggleTheme,
}) {
  if (!open) return null;

  return (
    <>
      <div
        className="fixed inset-0 z-30 bg-black/30 md:hidden"
        onClick={onClose}
        aria-hidden="true"
      />
      <aside className="fixed inset-y-0 left-0 z-40 flex w-[260px] shrink-0 flex-col border-r border-black/[0.06] bg-[#f9f9f9] dark:border-white/10 dark:bg-[#171717] md:static">
        <div className="flex h-[52px] items-center justify-between pl-3 pr-2">
          <span className="flex h-8 w-8 items-center justify-center text-[#0d0d0d] dark:text-white">
            <Logo size={20} />
          </span>
          <button
            type="button"
            onClick={onClose}
            aria-label="Close sidebar"
            className="flex h-8 w-8 items-center justify-center rounded-lg text-[#5d5d5d] hover:bg-black/[0.06] dark:text-[#b4b4b4] dark:hover:bg-white/10"
          >
            <PanelLeft size={18} />
          </button>
        </div>

        <div className="px-2">
          <NavItem icon={<Pencil size={18} />} label="New chat" onClick={onNewChat} />
          <NavItem icon={<Search size={18} />} label="Search chats" />
          <NavItem icon={<Library size={18} />} label="Library" badge="11" />
          <NavItem icon={<Compass size={18} />} label="Sora" />
          <NavItem icon={<Grid size={18} />} label="GPTs" />
        </div>

        <div className="px-2">
          <div className="px-2 pb-1 pt-5 text-[12px] font-medium text-[#8f8f8f] dark:text-[#9b9b9b]">
            Content
          </div>
          <NavItem icon={<DalleDots size={18} />} label="DALL·E" />
          <NavItem icon={<CanvasBlob size={16} />} label="Canvas" />
        </div>

        <div className="mt-1 min-h-0 flex-1 overflow-y-auto px-2 pb-2">
          <div className="px-2 pb-1 pt-4 text-[12px] font-medium text-[#8f8f8f] dark:text-[#9b9b9b]">
            Chats
          </div>
          <div className="space-y-0.5">
            {chats.map((chat) => (
              <button
                key={chat.id}
                type="button"
                onClick={() => onSelectChat(chat.id)}
                className={`${itemBase} ${activeId === chat.id ? "bg-black/[0.06] dark:bg-white/10" : ""} pl-2`}
              >
                <span className="truncate">{chat.title}</span>
              </button>
            ))}
          </div>
        </div>

        <div className="border-t border-black/[0.06] p-2 dark:border-white/10">
          <div className="flex items-center justify-between gap-1">
            <button
              type="button"
              className="flex flex-1 items-center gap-2.5 rounded-lg px-2 py-2 text-left hover:bg-black/[0.06] dark:hover:bg-white/10"
            >
              <Sparkle size={18} className="text-[#0d0d0d] dark:text-white" />
              <span className="min-w-0">
                <span className="block text-[14px] text-[#0d0d0d] dark:text-[#ececec]">
                  Upgrade plan
                </span>
                <span className="block truncate text-[12px] text-[#8f8f8f] dark:text-[#9b9b9b]">
                  More access to the best models
                </span>
              </span>
            </button>
            <button
              type="button"
              onClick={onToggleTheme}
              aria-label="Toggle theme"
              className="flex h-8 w-8 shrink-0 items-center justify-center rounded-lg text-[#5d5d5d] hover:bg-black/[0.06] dark:text-[#b4b4b4] dark:hover:bg-white/10"
            >
              {theme === "dark" ? <Sun size={18} /> : <Moon size={18} />}
            </button>
          </div>
        </div>
      </aside>
    </>
  );
}
