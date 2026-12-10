import { useEffect, useState } from "react";
import { Liquid } from "liquid-gooey";
import AgentAvatar from "./effects/AgentAvatar";
import BeamCard from "./effects/BeamCard";
import MetalButton from "./effects/MetalButton";
import OrbThinking from "./effects/OrbThinking";
import VoiceComposer from "./effects/VoiceComposer";
import { ArrowUp, Mic, Pencil, Plus, Sparkle } from "./Icons";

const ORB_STATES = [
  "working",
  "searching",
  "solving",
  "listening",
  "connecting",
  "weaving",
  "composing",
  "breathing",
  "shaping",
];

const BEAM_SIZES = ["md", "sm", "line", "pulse-outside", "pulse-inner"];
const BEAM_COLORS = ["colorful", "ocean", "sunset", "mono"];
const AVATAR_TYPES = ["clover", "star", "flower", "blob", "ghost", "cat"];
const AVATAR_STATES = ["default", "working", "sleeping"];
const METAL_PRESETS = ["chromatic", "silver", "gold"];

const COMPONENT_NAMES = [
  ["BeamCard", "流光卡片"],
  ["OrbThinking", "思考球"],
  ["GooeyDock", "液态坞"],
  ["VoiceComposer", "声波输入框"],
  ["AgentAvatar", "智能体头像"],
  ["MetalButton", "金属按钮"],
];

function Chip({ active, onClick, children }) {
  return (
    <button
      type="button"
      onClick={onClick}
      aria-pressed={active}
      className={`rounded-full px-2.5 py-1 text-[11px] font-medium transition-colors ${
        active
          ? "bg-[#0d0d0d] text-white dark:bg-[#ececec] dark:text-[#0d0d0d]"
          : "bg-black/[0.04] text-[#606060] hover:bg-black/[0.07] dark:bg-white/[0.06] dark:text-[#b4b4b4] dark:hover:bg-white/10"
      }`}
    >
      {children}
    </button>
  );
}

function LabCard({ index, name, cn, pkg, description, usage, controls, children }) {
  return (
    <section
      id={`effect-${name.toLowerCase()}`}
      className="rounded-2xl border border-black/[0.07] bg-white p-4 shadow-[0_1px_2px_rgba(0,0,0,0.03)] dark:border-white/[0.08] dark:bg-[#202020]"
    >
      <header className="flex items-start justify-between gap-3">
        <div className="min-w-0">
          <div className="flex flex-wrap items-baseline gap-x-2 gap-y-0.5">
            <span className="font-mono text-[11px] tabular-nums text-[#b0b0b0] dark:text-[#6f6f6f]">
              {index}
            </span>
            <h3 className="text-[15px] font-semibold tracking-[-0.01em] text-[#0d0d0d] dark:text-[#ececec]">
              {name}
            </h3>
            <span className="text-[12px] text-[#8f8f8f] dark:text-[#9b9b9b]">{cn}</span>
          </div>
          <p className="mt-1 text-[12px] leading-[18px] text-[#6f6f6f] dark:text-[#a3a3a3]">
            {description}
          </p>
        </div>
        <span className="shrink-0 rounded-full bg-black/[0.04] px-2 py-0.5 font-mono text-[10px] text-[#7a7a7a] dark:bg-white/[0.06] dark:text-[#a8a8a8]">
          {pkg}
        </span>
      </header>

      <div className="mt-3 flex min-h-[176px] items-center justify-center rounded-xl border border-dashed border-black/[0.08] bg-[#fbfbfb] px-4 py-5 dark:border-white/10 dark:bg-[#191919]">
        {children}
      </div>

      <div className="mt-3 flex flex-wrap items-center gap-1.5">{controls}</div>

      <p className="mt-2 flex items-center gap-1.5 text-[11px] text-[#8f8f8f] dark:text-[#8a8a8a]">
        <span className="h-1 w-1 rounded-full bg-[#22b8a6]" />
        已用于：{usage}
      </p>
    </section>
  );
}

export default function EffectsLab({ open, onClose, theme = "light" }) {
  const [beamSize, setBeamSize] = useState("md");
  const [beamColor, setBeamColor] = useState("colorful");
  const [orbState, setOrbState] = useState("working");
  const [orbSize, setOrbSize] = useState(64);
  const [gooeyOpen, setGooeyOpen] = useState(false);
  const [voiceLevel, setVoiceLevel] = useState(0.3);
  const [avatarType, setAvatarType] = useState("clover");
  const [avatarState, setAvatarState] = useState("working");
  const [metalPreset, setMetalPreset] = useState("chromatic");

  useEffect(() => {
    if (!open) return undefined;
    const onKeyDown = (event) => {
      if (event.key === "Escape") onClose();
    };
    window.addEventListener("keydown", onKeyDown);
    return () => window.removeEventListener("keydown", onKeyDown);
  }, [open, onClose]);

  if (!open) return null;

  const resolvedTheme = theme === "dark" ? "dark" : "light";
  const isDark = resolvedTheme === "dark";

  const liquidFill = isDark ? "#242424" : "#ffffff";
  const liquidShadow = isDark
    ? "0 14px 34px rgba(0, 0, 0, 0.5)"
    : "0 14px 34px rgba(0, 0, 0, 0.12)";
  const liquidButton =
    "flex h-11 w-11 items-center justify-center rounded-full border border-black/[0.06] bg-white text-[#0d0d0d] dark:border-white/10 dark:bg-[#242424] dark:text-[#ececec]";

  return (
    <div
      className="fixed inset-0 z-50 flex items-center justify-center p-3 sm:p-5"
      role="dialog"
      aria-modal="true"
      aria-labelledby="effects-lab-title"
    >
      <div
        className="absolute inset-0 bg-black/45 backdrop-blur-[2px]"
        onClick={onClose}
        aria-hidden="true"
      />

      <div className="relative flex h-[92vh] w-full max-w-6xl flex-col overflow-hidden rounded-[24px] border border-black/[0.08] bg-[#f7f7f7] shadow-2xl dark:border-white/10 dark:bg-[#171717]">
        <header className="shrink-0 border-b border-black/[0.06] bg-white px-5 py-4 dark:border-white/10 dark:bg-[#1c1c1c] sm:px-6">
          <div className="flex items-start justify-between gap-4">
            <div className="min-w-0">
              <p className="text-[10px] font-medium uppercase tracking-[0.18em] text-[#a0a0a0] dark:text-[#7a7a7a]">
                Libraries.dev · Effects Lab
              </p>
              <h2
                id="effects-lab-title"
                className="mt-1 text-[19px] font-semibold tracking-[-0.02em] text-[#0d0d0d] dark:text-[#ececec]"
              >
                六个已命名的动效组件
              </h2>
              <p className="mt-1 text-[12px] leading-5 text-[#6f6f6f] dark:text-[#a3a3a3]">
                每个组件都有名称、可调参数和当前落点。选好「用哪个、用在哪」之后，我再按你的选择收敛到生产界面。
              </p>
            </div>
            <button
              type="button"
              onClick={onClose}
              aria-label="Close effects lab"
              className="flex h-8 w-8 shrink-0 items-center justify-center rounded-full border border-black/[0.08] text-[#5d5d5d] transition-colors hover:bg-black/[0.05] dark:border-white/10 dark:text-[#b4b4b4] dark:hover:bg-white/10"
            >
              <Plus size={16} className="rotate-45" />
            </button>
          </div>

          <div className="mt-3 flex flex-wrap gap-1.5">
            {COMPONENT_NAMES.map(([name, cn]) => (
              <span
                key={name}
                className="rounded-full border border-black/[0.06] bg-[#fafafa] px-2.5 py-1 font-mono text-[10px] text-[#606060] dark:border-white/10 dark:bg-white/[0.04] dark:text-[#b0b0b0]"
              >
                {name}
                <span className="ml-1.5 font-sans text-[#a0a0a0] dark:text-[#808080]">{cn}</span>
              </span>
            ))}
          </div>
        </header>

        <div className="min-h-0 flex-1 overflow-y-auto p-4 sm:p-5">
          <div className="grid grid-cols-1 gap-4 lg:grid-cols-2">
            <LabCard
              index="01"
              name="BeamCard"
              cn="流光卡片"
              pkg="border-beam"
              description="一条辉光沿圆角周长匀速游走，也可只走底边或做内/外呼吸。适合「正在运行」的卡片与促销位。"
              usage="顶栏 Get Plus 促销胶囊"
              controls={
                <>
                  {BEAM_SIZES.map((value) => (
                    <Chip key={value} active={beamSize === value} onClick={() => setBeamSize(value)}>
                      {value}
                    </Chip>
                  ))}
                  <span className="mx-1 h-4 w-px bg-black/[0.08] dark:bg-white/10" />
                  {BEAM_COLORS.map((value) => (
                    <Chip key={value} active={beamColor === value} onClick={() => setBeamColor(value)}>
                      {value}
                    </Chip>
                  ))}
                </>
              }
            >
              <BeamCard
                size={beamSize}
                colorVariant={beamColor}
                strength={0.8}
                theme={resolvedTheme}
                className="inline-block"
              >
                <div className="flex h-[86px] w-[240px] items-center justify-between gap-3 rounded-[18px] border border-black/[0.06] bg-white px-4 dark:border-white/10 dark:bg-[#262626]">
                  <div>
                    <p className="text-[13px] font-semibold text-[#0d0d0d] dark:text-[#ececec]">
                      Pro 工作流
                    </p>
                    <p className="mt-0.5 text-[11px] text-[#8f8f8f] dark:text-[#9b9b9b]">
                      长任务自动编排
                    </p>
                  </div>
                  <span className="rounded-full bg-black px-2.5 py-1 text-[11px] text-white dark:bg-[#ececec] dark:text-[#0d0d0d]">
                    升级
                  </span>
                </div>
              </BeamCard>
            </LabCard>

            <LabCard
              index="02"
              name="OrbThinking"
              cn="思考球"
              pkg="thinking-orbs"
              description="九种手调动画状态替代三点 spinner：搜索、求解、聆听、编织…… 20px 内联、64px 头像位各有一套调校。"
              usage="助手消息的思考态"
              controls={
                <>
                  {ORB_STATES.map((value) => (
                    <Chip key={value} active={orbState === value} onClick={() => setOrbState(value)}>
                      {value}
                    </Chip>
                  ))}
                  <span className="mx-1 h-4 w-px bg-black/[0.08] dark:bg-white/10" />
                  {[64, 32, 20].map((value) => (
                    <Chip key={value} active={orbSize === value} onClick={() => setOrbSize(value)}>
                      {value}px
                    </Chip>
                  ))}
                </>
              }
            >
              <div className="flex flex-col items-center gap-3">
                <OrbThinking state={orbState} size={orbSize} />
                <span className="rounded-full bg-white px-2.5 py-1 font-mono text-[11px] text-[#6f6f6f] shadow-sm dark:bg-[#262626] dark:text-[#b0b0b0]">
                  state=&quot;{orbState}&quot;
                </span>
              </div>
            </LabCard>

            <LabCard
              index="03"
              name="GooeyDock"
              cn="液态坞"
              pkg="liquid-gooey"
              description="按钮分开时像液滴一样拉丝、融合，文字与图标始终清晰。右下角快捷坞就用它承载展开/收回。"
              usage="右下角浮动快捷坞"
              controls={
                <Chip active={gooeyOpen} onClick={() => setGooeyOpen((value) => !value)}>
                  {gooeyOpen ? "收回" : "展开"}
                </Chip>
              }
            >
              <div className="flex h-[150px] w-full items-end justify-center pb-2">
                <Liquid
                  blur={7}
                  contrast={19}
                  fill={liquidFill}
                  shadow={liquidShadow}
                  filterPadding={30}
                  className="flex items-end"
                >
                  <Liquid.Item
                    x={gooeyOpen ? 0 : 44}
                    y={gooeyOpen ? -26 : 0}
                    transition="bouncy"
                  >
                    <button type="button" aria-label="Attach" className={liquidButton}>
                      <Plus size={18} />
                    </button>
                  </Liquid.Item>
                  <Liquid.Item
                    x={0}
                    y={gooeyOpen ? -52 : 0}
                    transition="bouncy"
                    delay={30}
                  >
                    <button type="button" aria-label="Spark" className={liquidButton}>
                      <Sparkle size={17} />
                    </button>
                  </Liquid.Item>
                  <Liquid.Item
                    x={gooeyOpen ? 0 : -44}
                    y={gooeyOpen ? -26 : 0}
                    transition="bouncy"
                  >
                    <button type="button" aria-label="Edit" className={liquidButton}>
                      <Pencil size={17} />
                    </button>
                  </Liquid.Item>
                </Liquid>
              </div>
            </LabCard>

            <LabCard
              index="04"
              name="VoiceComposer"
              cn="声波输入框"
              pkg="voice-glow"
              description="沿底边随声音升起、扩散的彩色光带。真实输入框用麦克风驱动；这里用滑杆手动推 0–1 音量。"
              usage="聊天输入框麦克风"
              controls={
                <>
                  <span className="text-[11px] text-[#8f8f8f] dark:text-[#8a8a8a]">手动音量</span>
                  <input
                    type="range"
                    min="0"
                    max="1"
                    step="0.01"
                    value={voiceLevel}
                    onChange={(event) => setVoiceLevel(Number(event.target.value))}
                    className="h-1 w-40 cursor-pointer accent-black dark:accent-white"
                    aria-label="Voice level"
                  />
                  <span className="font-mono text-[11px] tabular-nums text-[#6f6f6f] dark:text-[#b0b0b0]">
                    {voiceLevel.toFixed(2)}
                  </span>
                </>
              }
            >
              <VoiceComposer
                level={voiceLevel}
                active
                theme={resolvedTheme}
                borderRadius={22}
                className="w-full max-w-[320px]"
              >
                <div className="flex h-[64px] w-full items-center gap-2 rounded-[22px] border border-black/[0.08] bg-white px-3 shadow-[0_1px_6px_rgba(0,0,0,0.04)] dark:border-white/10 dark:bg-[#242424]">
                  <span className="flex-1 text-[13px] text-[#9b9b9b]">Ask anything…</span>
                  <button
                    type="button"
                    aria-label="Microphone"
                    className="flex h-8 w-8 items-center justify-center rounded-full bg-black text-white dark:bg-[#ececec] dark:text-[#0d0d0d]"
                  >
                    <Mic size={16} />
                  </button>
                </div>
              </VoiceComposer>
            </LabCard>

            <LabCard
              index="05"
              name="AgentAvatar"
              cn="智能体头像"
              pkg="bot-avatars"
              description="2D canvas 画的立体小机器人，会转头、眨眼、偶尔跳一下；三种状态、十八种体型，可戴帽子眼镜。"
              usage="顶栏品牌位（忙碌时切 working）"
              controls={
                <>
                  {AVATAR_TYPES.map((value) => (
                    <Chip key={value} active={avatarType === value} onClick={() => setAvatarType(value)}>
                      {value}
                    </Chip>
                  ))}
                  <span className="mx-1 h-4 w-px bg-black/[0.08] dark:bg-white/10" />
                  {AVATAR_STATES.map((value) => (
                    <Chip
                      key={value}
                      active={avatarState === value}
                      onClick={() => setAvatarState(value)}
                    >
                      {value}
                    </Chip>
                  ))}
                </>
              }
            >
              <div className="flex flex-col items-center gap-2">
                <AgentAvatar
                  type={avatarType}
                  state={avatarState}
                  size={92}
                  interactive
                  theme={resolvedTheme}
                />
                <span className="font-mono text-[11px] text-[#6f6f6f] dark:text-[#b0b0b0]">
                  {avatarType} · {avatarState}
                </span>
              </div>
            </LabCard>

            <LabCard
              index="06"
              name="MetalButton"
              cn="金属按钮"
              pkg="metal-fx"
              description="实时 WebGL 液态金属与游走光晕，套在按钮或图标外圈；WebGL2 不可用时自动降级为普通按钮。"
              usage="输入框发送按钮"
              controls={METAL_PRESETS.map((value) => (
                <Chip key={value} active={metalPreset === value} onClick={() => setMetalPreset(value)}>
                  {value}
                </Chip>
              ))}
            >
              <div className="flex flex-col items-center gap-4">
                <MetalButton
                  variant="button"
                  preset={metalPreset}
                  theme={resolvedTheme}
                  strength={1}
                >
                  <button
                    type="button"
                    className="flex h-11 items-center gap-2 rounded-full bg-[#141414] px-5 text-[13px] font-medium text-white dark:bg-[#ececec] dark:text-[#141414]"
                  >
                    <Sparkle size={15} />
                    Upgrade to Pro
                  </button>
                </MetalButton>

                <div className="flex items-center gap-3">
                  <MetalButton
                    variant="circle"
                    preset={metalPreset}
                    theme={resolvedTheme}
                    strength={0.9}
                    innerShadow
                  >
                    <button
                      type="button"
                      aria-label="Send"
                      className="flex h-9 w-9 items-center justify-center rounded-full bg-[#141414] text-white dark:bg-[#ececec] dark:text-[#141414]"
                    >
                      <ArrowUp size={16} />
                    </button>
                  </MetalButton>
                  <span className="text-[11px] text-[#8f8f8f] dark:text-[#8a8a8a]">
                    circle · 发送键
                  </span>
                </div>
              </div>
            </LabCard>
          </div>

          <p className="mt-4 pb-1 text-center text-[11px] text-[#a0a0a0] dark:text-[#7a7a7a]">
            这页只是选型面板；你确认后，我会把选中的组件落到对应位置，并把没选的撤掉。
          </p>
        </div>
      </div>
    </div>
  );
}
