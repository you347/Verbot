/**
 * 帮助（React 版）：上手引导 / 快捷键 / 常见问题。
 *
 * 文案与原 Help.vue 完全一致，不新增未核实内容。
 * 布局沿用设置型骨架：左侧 200px 分组锚点 + 右侧单列 max 720，滚动时高亮当前分组。
 */
import { useEffect, useState } from "react";
import BeamCardIsland from "@/react/effects/BeamCardIsland";
import { verbot_bridge } from "@/react/host/bridge";
import { use_verbot_theme } from "@/react/host/useTheme";
import { cn } from "@beui/lib/utils";

const GROUPS = [
  { id: "guide", label: "上手引导" },
  { id: "shortcuts", label: "快捷键" },
  { id: "faq", label: "常见问题" },
];

const STEPS = [
  {
    title: "启动依赖服务",
    detail:
      "在仓库根目录执行 .\\scripts\\dev.ps1 start，启动 MySQL(3307)、Redis(6380) 与 RedisInsight(8002)；以上为宿主机端口，容器内分别为 3306/6379/8001。",
  },
  {
    title: "启动 AI 服务（Python）",
    detail: "conda activate verbot 后进入 ai-python，执行 uvicorn app.main:app --reload --port 8000。",
  },
  {
    title: "启动 Java 后端",
    detail:
      "进入 backend-java，执行 mvn spring-boot:run（仓库不含 Maven Wrapper，需本机安装 Maven；也可用 IDE 运行 VerbotApplication），对外提供 HTTP REST(:8082)。",
  },
  {
    title: "启动前端",
    detail: "在前端目录执行 npm install 与 npm run dev，浏览器打开 http://localhost:5175。",
  },
  {
    title: "首次使用与登录",
    detail:
      "打开 http://localhost:5175 登录：支持账号密码 / 手机验证码 / 邮箱验证码。本地演示可用 seed.sql 的 demo 账号（邮箱 demo@example.com，需配置 SMTP 才能收邮箱验证码；口令出处见 doc/电子规划/p1/wave1-报告/T5-报告.md §九，本页不复述）。注册页要求手机验证码，但短信通道尚未接入（会返回明确的未实现提示）。演示 Agent 的工作区由 .\\scripts\\setup-demo.ps1 改写，不需要在页面填写任何预置口令。",
  },
  {
    title: "验证实时通道",
    detail:
      "登录后底部状态栏的「实时通道」显示在线，说明已连接 Python 的 WebSocket（ws://localhost:8000/ws/agent_status；建连前由前端向 Java 申请一次性 ticket）。",
  },
];

const SHORTCUTS = [
  { keys: "Ctrl / ⌘ + K", action: "唤起命令面板（全局搜索与跳转）" },
  { keys: "Esc", action: "关闭弹窗 / 命令面板 / 通知中心 / 任务详情抽屉" },
  { keys: "↑ / ↓", action: "在命令面板结果列表里移动选择；会话区未聚焦输入框时切换上一轮/下一轮" },
  { keys: "Ctrl / ⌘ + Enter", action: "发送输入框内容（工作台与记忆）" },
  { keys: "Enter", action: "提交搜索、确认弹窗、执行命令面板当前项" },
];

const FAQS = [
  {
    q: "为什么页面没有数据？",
    a: "工作台/列表页的数据全部来自后端真实接口（Java :8082）与实时事件（Python :8000）。若后端未启动、未登录或 Token 失效，页面会显示空态而不使用任何模拟数据。",
  },
  {
    q: "实时状态不更新怎么办？",
    a: "检查底部状态栏「实时通道」指示灯。断开后客户端会按 1s→2s→4s→8s→16s→30s 退避重连，最多 10 次；重连成功后会调用 GET /api/v1/agents/status 做全量恢复。",
  },
  {
    q: "前端什么时候直连 8000？",
    a: "架构边界：业务 REST（登录、任务、数据等）统一走 Java :8082；语音 ASR/TTS 与 WebSocket（/ws/agent_status、/ws/voice_stream）由前端直连 Python :8000，不经 Java 代理。WebSocket 建连前会先调用 Java 的 POST /api/v1/ws-ticket 换取一次性 ticket。",
  },
  {
    q: "验证码有什么限制？",
    a: "6 位数字、5 分钟有效；同一手机号/邮箱 60 秒内不可重复发送，失败 5 次作废。",
  },
  {
    q: "命令面板能搜到什么？",
    a: "空输入时显示动作、页面和最近访问；输入关键词后即时过滤任务、智能体、产出、技能和对话结果。",
  },
  {
    q: "机器监听模式在哪里？",
    a: "桌面语音助手页的「机器监听」属于 P5 硬件（ESP32）模式，P0-P4 使用电脑监听平替，接口与硬件均在 P5 启用。",
  },
];

export default function HelpPage() {
  const theme = use_verbot_theme();
  const [active, set_active] = useState(GROUPS[0].id);
  const [open_idx, set_open_idx] = useState(-1);

  useEffect(() => {
    if (typeof IntersectionObserver === "undefined") return;
    const targets = GROUPS.map((group) => document.getElementById(group.id)).filter(
      (el): el is HTMLElement => el !== null,
    );
    if (!targets.length) return;

    const observer = new IntersectionObserver(
      (entries) => {
        const visible = entries
          .filter((entry) => entry.isIntersecting)
          .sort((a, b) => a.boundingClientRect.top - b.boundingClientRect.top);
        if (visible.length) set_active(visible[0].target.id);
      },
      { root: null, rootMargin: "-64px 0px -52% 0px", threshold: 0 },
    );
    targets.forEach((el) => observer.observe(el));
    return () => observer.disconnect();
  }, []);

  function jump(id: string): void {
    set_active(id);
    document.getElementById(id)?.scrollIntoView({ behavior: "smooth", block: "start" });
  }

  return (
    <div className="flex h-full flex-col overflow-hidden bg-vb-bg text-vb-text">
      <header className="flex min-h-[52px] flex-none items-center justify-between gap-4 border-b border-vb-border px-6 py-2.5">
        <div className="flex min-w-0 flex-col gap-0.5">
          <h1 className="truncate text-[20px] font-semibold leading-tight tracking-[-0.01em]">帮助</h1>
          <p className="truncate text-[13px] leading-snug text-vb-text-3">上手引导、快捷键与常见问题</p>
        </div>
      </header>

      <div className="min-h-0 flex-1 overflow-y-auto">
        <div className="mx-auto grid w-full max-w-[952px] grid-cols-1 items-start gap-4 px-6 pb-16 pt-6 md:grid-cols-[200px_minmax(0,720px)] md:gap-8">
          {/* 分组锚点 */}
          <nav aria-label="页面分区" className="flex flex-wrap gap-1.5 md:sticky md:top-2 md:flex-col">
            {GROUPS.map((group) => (
              <a
                key={group.id}
                href={`#${group.id}`}
                onClick={(e) => {
                  e.preventDefault();
                  jump(group.id);
                }}
                className={cn(
                  "rounded-r-vb-md border-l-2 border-transparent px-3 py-2 text-[13px] leading-snug transition-colors",
                  active === group.id
                    ? "border-l-vb-accent bg-vb-accent-tint font-semibold text-vb-text"
                    : "text-vb-text-3 hover:bg-vb-surface-hover hover:text-vb-text",
                  "max-md:rounded-full max-md:border max-md:px-3 max-md:py-1",
                  active === group.id && "max-md:border-vb-accent",
                )}
              >
                {group.label}
              </a>
            ))}
          </nav>

          <div className="flex min-w-0 flex-col gap-10">
            {/* 上手引导 */}
            <section id="guide" className="flex scroll-mt-4 flex-col gap-3">
              <h2 className="border-b border-vb-border pb-2 text-[13px] font-semibold tracking-wider text-vb-text-3">
                上手引导
              </h2>
              <div className="mb-4 block">
                <BeamCardIsland
                  theme={theme}
                  size="line"
                  colorVariant="ocean"
                  title="三步上手 Verbot"
                  description="先起依赖服务与 Java/Python，再登录工作台；右下角液态坞可快速新建任务、进语音助手或回到本页。"
                  actionLabel="回到工作台"
                  onAction={() => verbot_bridge().navigate?.("/dashboard")}
                />
              </div>

              <div className="flex flex-col">
                {STEPS.map((step, i) => (
                  <div
                    key={step.title}
                    className="grid grid-cols-[24px_minmax(0,1fr)] items-start gap-3 border-b border-vb-border py-2.5 last:border-b-0"
                  >
                    <span className="inline-flex size-6 items-center justify-center rounded-full border border-vb-border-strong font-vb-mono text-[12px] tabular-nums text-vb-text-3">
                      {String(i + 1).padStart(2, "0")}
                    </span>
                    <div className="min-w-0">
                      <div className="text-[14px] font-medium text-vb-text">{step.title}</div>
                      <div className="mt-0.5 break-words text-[13px] leading-relaxed text-vb-text-2">
                        {step.detail}
                      </div>
                    </div>
                  </div>
                ))}
              </div>
            </section>

            {/* 快捷键 */}
            <section id="shortcuts" className="flex scroll-mt-4 flex-col gap-3">
              <h2 className="border-b border-vb-border pb-2 text-[13px] font-semibold tracking-wider text-vb-text-3">
                快捷键
              </h2>
              <div className="flex flex-col">
                {SHORTCUTS.map((sc) => (
                  <div
                    key={sc.keys}
                    className="flex flex-col items-start gap-1.5 border-b border-vb-border py-2.5 last:border-b-0 sm:flex-row sm:items-center sm:justify-between sm:gap-4"
                  >
                    <span className="flex shrink-0 flex-wrap gap-1">
                      {sc.keys.split(" / ").map((k) => (
                        <kbd
                          key={k}
                          className="inline-flex h-6 items-center justify-center rounded-vb-sm border border-vb-border-strong bg-vb-surface px-2 font-vb-mono text-[12px] text-vb-text"
                        >
                          {k.trim()}
                        </kbd>
                      ))}
                    </span>
                    <span className="min-w-0 text-[13px] leading-snug text-vb-text-2 sm:text-right">
                      {sc.action}
                    </span>
                  </div>
                ))}
              </div>
            </section>

            {/* 常见问题 */}
            <section id="faq" className="flex scroll-mt-4 flex-col gap-3">
              <h2 className="border-b border-vb-border pb-2 text-[13px] font-semibold tracking-wider text-vb-text-3">
                常见问题
              </h2>
              <div className="flex flex-col">
                {FAQS.map((item, i) => {
                  const open = open_idx === i;
                  return (
                    <div
                      key={item.q}
                      className={cn(
                        "border-b border-vb-border",
                        i === 0 && "border-t border-vb-border",
                      )}
                    >
                      <button
                        type="button"
                        aria-expanded={open}
                        onClick={() => set_open_idx(open ? -1 : i)}
                        className="flex w-full items-center justify-between gap-3 py-3 text-left text-vb-text transition-colors hover:opacity-85"
                      >
                        <span className="min-w-0 text-[14px] font-medium leading-snug">
                          {item.q}
                        </span>
                        <span
                          aria-hidden="true"
                          className={cn(
                            "shrink-0 font-vb-mono text-[16px] text-vb-text-3 transition-transform duration-200",
                            open && "rotate-45 text-vb-text",
                          )}
                        >
                          +
                        </span>
                      </button>
                      <div
                        className={cn(
                          "grid overflow-hidden transition-all duration-200",
                          open ? "grid-rows-[1fr] opacity-100" : "grid-rows-[0fr] opacity-0",
                        )}
                      >
                        <div className="min-h-0">
                          <p className="pb-3.5 text-[13px] leading-relaxed text-vb-text-2">
                            {item.a}
                          </p>
                        </div>
                      </div>
                    </div>
                  );
                })}
              </div>
            </section>
          </div>
        </div>
      </div>
    </div>
  );
}
