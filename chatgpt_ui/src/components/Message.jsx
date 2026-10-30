import { Copy, More, Refresh, Speaker, ThumbDown, ThumbUp } from "./Icons";

function Inline({ text }) {
  const parts = text.split(/(\*\*[^*]+\*\*)/g);
  return parts.map((part, index) => {
    if (part.startsWith("**") && part.endsWith("**")) {
      return (
        <strong key={index} className="font-semibold">
          {part.slice(2, -2)}
        </strong>
      );
    }
    return (
      <span key={index} className="whitespace-pre-line">
        {part}
      </span>
    );
  });
}

function RichText({ content }) {
  const blocks = content.split(/\n{2,}/);
  return (
    <div className="space-y-4 text-[16px] leading-7 text-[#0d0d0d] dark:text-[#ececec]">
      {blocks.map((block, index) => (
        <p key={index}>
          <Inline text={block} />
        </p>
      ))}
    </div>
  );
}

function ActionButton({ label, onClick, children }) {
  return (
    <button
      type="button"
      aria-label={label}
      onClick={onClick}
      className="flex h-7 w-7 items-center justify-center rounded-md text-[#8f8f8f] transition-colors hover:bg-black/[0.05] hover:text-[#0d0d0d] dark:text-[#9b9b9b] dark:hover:bg-white/10 dark:hover:text-white"
    >
      {children}
    </button>
  );
}

function Thinking() {
  return (
    <div className="flex items-center gap-1.5 py-1" aria-label="ChatGPT is thinking">
      {[0, 1, 2].map((index) => (
        <span
          key={index}
          className="h-1.5 w-1.5 animate-bounce rounded-full bg-[#8f8f8f] dark:bg-[#9b9b9b]"
          style={{ animationDelay: `${index * 0.12}s` }}
        />
      ))}
    </div>
  );
}

export default function Message({ role, content }) {
  const copy = () => {
    if (typeof content === "string") {
      navigator.clipboard?.writeText(content).catch(() => {});
    }
  };

  if (role === "user") {
    return (
      <div className="flex flex-col items-end gap-1">
        <div className="max-w-[80%] rounded-[24px] bg-[#f4f4f4] px-4 py-2.5 text-[16px] leading-6 text-[#0d0d0d] dark:bg-[#303030] dark:text-[#ececec]">
          {content}
        </div>
        <div className="pr-1">
          <ActionButton label="Copy message" onClick={copy}>
            <Copy size={15} />
          </ActionButton>
        </div>
      </div>
    );
  }

  if (content === null) {
    return <Thinking />;
  }

  return (
    <div className="group">
      <RichText content={content} />
      <div className="-ml-1.5 mt-2 flex items-center gap-0.5">
        <ActionButton label="Copy" onClick={copy}>
          <Copy size={15} />
        </ActionButton>
        <ActionButton label="Good response">
          <ThumbUp size={15} />
        </ActionButton>
        <ActionButton label="Bad response">
          <ThumbDown size={15} />
        </ActionButton>
        <ActionButton label="Read aloud">
          <Speaker size={15} />
        </ActionButton>
        <ActionButton label="Regenerate">
          <Refresh size={15} />
        </ActionButton>
        <ActionButton label="More">
          <More size={15} />
        </ActionButton>
      </div>
    </div>
  );
}
