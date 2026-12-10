import { Code, Doc, Lightbulb, Shield } from "./Icons";
import Composer from "./Composer";

const suggestions = [
  { label: "Brainstorm", icon: Lightbulb, color: "text-[#e0a300]" },
  { label: "Code", icon: Code, color: "text-[#7a5af8]" },
  { label: "Summarize text", icon: Doc, color: "text-[#3b82f6]" },
  { label: "Get advice", icon: Shield, color: "text-[#22b8a6]" },
];

export default function EmptyState({ input, onInput, onSend, busy, theme, onPickSuggestion }) {
  return (
    <div className="flex min-h-0 flex-1 flex-col items-center justify-center overflow-y-auto px-4 pb-14 pt-6">
      <h1 className="mb-8 text-center text-[26px] font-normal tracking-[-0.01em] text-[#0d0d0d] dark:text-[#ececec] sm:text-[30px]">
        What can I help with ?
      </h1>

      <div className="w-full max-w-[720px]">
        <Composer value={input} onChange={onInput} onSend={onSend} busy={busy} theme={theme} />
        <div className="mt-5 flex flex-wrap items-center justify-center gap-2">
          {suggestions.map(({ label, icon: Icon, color }) => (
            <button
              key={label}
              type="button"
              onClick={() => onPickSuggestion(label)}
              className="flex h-9 items-center gap-2 rounded-full border border-black/[0.08] bg-white px-3.5 text-[13px] text-[#0d0d0d] shadow-[0_1px_2px_rgba(0,0,0,0.03)] transition-colors hover:bg-[#f7f7f7] dark:border-white/10 dark:bg-transparent dark:text-[#ececec] dark:hover:bg-white/10"
            >
              <Icon size={16} className={color} />
              {label}
            </button>
          ))}
          <button
            type="button"
            className="flex h-9 items-center rounded-full border border-black/[0.08] bg-white px-3.5 text-[13px] text-[#0d0d0d] shadow-[0_1px_2px_rgba(0,0,0,0.03)] transition-colors hover:bg-[#f7f7f7] dark:border-white/10 dark:bg-transparent dark:text-[#ececec] dark:hover:bg-white/10"
          >
            More
          </button>
        </div>
      </div>
    </div>
  );
}
