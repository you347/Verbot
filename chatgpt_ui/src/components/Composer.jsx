import { useEffect, useRef } from "react";
import { ArrowUp, Mic, Plus, Sliders, Waveform } from "./Icons";

export default function Composer({ value, onChange, onSend, busy }) {
  const textareaRef = useRef(null);

  useEffect(() => {
    const el = textareaRef.current;
    if (!el) return;
    el.style.height = "auto";
    el.style.height = `${Math.min(el.scrollHeight, 200)}px`;
  }, [value]);

  const canSend = value.trim().length > 0 && !busy;

  const handleKeyDown = (event) => {
    if (event.key === "Enter" && !event.shiftKey) {
      event.preventDefault();
      if (canSend) onSend();
    }
  };

  return (
    <div className="rounded-[26px] border border-black/[0.08] bg-white shadow-[0_1px_6px_rgba(0,0,0,0.05)] dark:border-white/10 dark:bg-[#303030] dark:shadow-none">
      <textarea
        ref={textareaRef}
        rows={1}
        value={value}
        placeholder="Ask anything"
        onChange={(event) => onChange(event.target.value)}
        onKeyDown={handleKeyDown}
        className="block max-h-[200px] w-full resize-none bg-transparent px-4 pb-1 pt-3.5 text-[16px] leading-6 text-[#0d0d0d] outline-none placeholder:text-[#9b9b9b] dark:text-[#ececec] dark:placeholder:text-[#9b9b9b]"
      />
      <div className="flex items-center justify-between gap-2 px-2.5 pb-2">
        <div className="flex items-center gap-0.5">
          <button
            type="button"
            aria-label="Add attachment"
            className="flex h-8 w-8 items-center justify-center rounded-full text-[#0d0d0d] hover:bg-black/[0.06] dark:text-[#ececec] dark:hover:bg-white/10"
          >
            <Plus size={18} />
          </button>
          <button
            type="button"
            className="flex h-8 items-center gap-1.5 rounded-full px-2.5 text-[13px] font-medium text-[#0d0d0d] hover:bg-black/[0.06] dark:text-[#ececec] dark:hover:bg-white/10"
          >
            <Sliders size={16} />
            Tools
          </button>
        </div>
        <div className="flex items-center gap-1">
          <button
            type="button"
            aria-label="Dictate"
            className="flex h-8 w-8 items-center justify-center rounded-full text-[#0d0d0d] hover:bg-black/[0.06] dark:text-[#ececec] dark:hover:bg-white/10"
          >
            <Mic size={18} />
          </button>
          {canSend ? (
            <button
              type="button"
              onClick={onSend}
              aria-label="Send message"
              className="flex h-8 w-8 items-center justify-center rounded-full bg-black text-white transition-opacity hover:opacity-80 dark:bg-white dark:text-black"
            >
              <ArrowUp size={17} />
            </button>
          ) : (
            <button
              type="button"
              aria-label="Voice mode"
              className="flex h-8 w-8 items-center justify-center rounded-full bg-black text-white hover:opacity-80 dark:bg-white dark:text-black"
            >
              <Waveform size={16} />
            </button>
          )}
        </div>
      </div>
    </div>
  );
}
