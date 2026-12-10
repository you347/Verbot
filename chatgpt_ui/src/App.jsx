import { useEffect, useRef, useState } from "react";
import ChatHeader from "./components/ChatHeader";
import Composer from "./components/Composer";
import EffectsLab from "./components/EffectsLab";
import EmptyState from "./components/EmptyState";
import Message from "./components/Message";
import Sidebar from "./components/Sidebar";
import GooeyDock from "./components/effects/GooeyDock";
import { demoReply, seedChats } from "./data";

const suggestionPrompts = {
  Brainstorm: "Brainstorm a few ideas for ",
  Code: "Help me write code for ",
  "Summarize text": "Summarize this text: ",
  "Get advice": "I need advice on ",
};

function makeTitle(text) {
  const clean = text.replace(/\s+/g, " ").trim();
  if (clean.length <= 42) return clean;
  return `${clean.slice(0, 42).trimEnd()}…`;
}

export default function App() {
  const [theme, setTheme] = useState(() => {
    const saved = localStorage.getItem("theme");
    if (saved === "light" || saved === "dark") return saved;
    return window.matchMedia("(prefers-color-scheme: dark)").matches ? "dark" : "light";
  });
  const [sidebarOpen, setSidebarOpen] = useState(() => window.innerWidth >= 768);
  const [chats, setChats] = useState(seedChats);
  const [activeId, setActiveId] = useState(null);
  const [input, setInput] = useState("");
  const [busyChatId, setBusyChatId] = useState(null);
  const [labOpen, setLabOpen] = useState(false);
  const timerRef = useRef(null);
  const scrollRef = useRef(null);

  useEffect(() => {
    document.documentElement.classList.toggle("dark", theme === "dark");
    localStorage.setItem("theme", theme);
  }, [theme]);

  useEffect(() => () => clearTimeout(timerRef.current), []);

  const activeChat = chats.find((chat) => chat.id === activeId) ?? null;
  const messages = activeChat?.messages ?? [];
  const busy = activeId !== null && busyChatId === activeId;

  useEffect(() => {
    const el = scrollRef.current;
    if (el) el.scrollTop = el.scrollHeight;
  }, [messages.length, busy]);

  const appendMessage = (chatId, message) => {
    setChats((prev) =>
      prev.map((chat) =>
        chat.id === chatId ? { ...chat, messages: [...chat.messages, message] } : chat,
      ),
    );
  };

  const handleSend = () => {
    const text = input.trim();
    if (!text || (activeId !== null && busyChatId === activeId)) return;

    let chatId = activeId;
    if (chatId === null) {
      chatId = `chat-${Date.now()}`;
      const newChat = {
        id: chatId,
        title: makeTitle(text),
        messages: [{ role: "user", content: text }],
      };
      setChats((prev) => [newChat, ...prev]);
      setActiveId(chatId);
    } else {
      appendMessage(chatId, { role: "user", content: text });
    }

    setInput("");
    setBusyChatId(chatId);
    timerRef.current = setTimeout(() => {
      appendMessage(chatId, { role: "assistant", content: demoReply(text) });
      setBusyChatId(null);
    }, 900);
  };

  const handleNewChat = () => {
    setActiveId(null);
    setInput("");
    setBusyChatId(null);
    if (window.innerWidth < 768) setSidebarOpen(false);
  };

  const handleSelectChat = (id) => {
    setActiveId(id);
    setInput("");
    if (window.innerWidth < 768) setSidebarOpen(false);
  };

  const handleSuggestion = (label) => {
    setInput(suggestionPrompts[label] ?? label);
  };

  const isChat = messages.length > 0;

  return (
    <div className="relative flex h-screen overflow-hidden bg-white text-[#0d0d0d] dark:bg-[#212121] dark:text-[#ececec]">
      <Sidebar
        open={sidebarOpen}
        onClose={() => setSidebarOpen(false)}
        chats={chats}
        activeId={activeId}
        onNewChat={handleNewChat}
        onSelectChat={handleSelectChat}
        theme={theme}
        onToggleTheme={() => setTheme((prev) => (prev === "dark" ? "light" : "dark"))}
      />

      <div className="flex min-w-0 flex-1 flex-col">
        <ChatHeader
          sidebarOpen={sidebarOpen}
          onToggleSidebar={() => setSidebarOpen(true)}
          isChat={isChat}
          busy={busy}
          theme={theme}
          onOpenLab={() => setLabOpen(true)}
        />

        {isChat ? (
          <div className="flex min-h-0 flex-1 flex-col">
            <div ref={scrollRef} className="min-h-0 flex-1 overflow-y-auto">
              <div className="mx-auto w-full max-w-[768px] space-y-7 px-4 pb-8 pt-2">
                {messages.map((message, index) => (
                  <Message key={index} role={message.role} content={message.content} />
                ))}
                {busy ? <Message role="assistant" content={null} /> : null}
              </div>
            </div>
            <div className="mx-auto w-full max-w-[768px] px-4">
              <Composer
                value={input}
                onChange={setInput}
                onSend={handleSend}
                busy={busy}
                theme={theme}
              />
              <p className="py-2 text-center text-[12px] text-[#8f8f8f] dark:text-[#9b9b9b]">
                ChatGPT can make mistakes. Check important info.
              </p>
            </div>
          </div>
        ) : (
          <>
            <EmptyState
              input={input}
              onInput={setInput}
              onSend={handleSend}
              busy={busy}
              theme={theme}
              onPickSuggestion={handleSuggestion}
            />
            <p className="pb-3 text-center text-[12px] text-[#8f8f8f] dark:text-[#9b9b9b]">
              By messaging ChatGPT, you agree to our{" "}
              <a href="#" className="underline underline-offset-2">
                Terms
              </a>{" "}
              and have read our{" "}
              <a href="#" className="underline underline-offset-2">
                Privacy Policy
              </a>
              .
            </p>
          </>
        )}
      </div>

      <GooeyDock
        theme={theme}
        onNewChat={handleNewChat}
        onOpenLab={() => setLabOpen(true)}
      />
      <EffectsLab open={labOpen} theme={theme} onClose={() => setLabOpen(false)} />
    </div>
  );
}
