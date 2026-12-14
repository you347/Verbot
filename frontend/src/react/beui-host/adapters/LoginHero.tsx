/**
 * 登录页品牌侧栏适配器：beUI ChromaticTextReveal + TextReveal + AnimatedNumber。
 *
 * 宽屏时位于表单左侧，用「彩色扫光逐词揭示」讲清楚产品在做什么；
 * 文案与数字都是真实产品事实（登录方式、验证码节奏），不做假数据修饰。
 */
import { AnimatedNumber } from "@beui/components/motion/animated-number";
import { ChromaticTextReveal } from "@beui/components/motion/chromatic-text-reveal";
import { TextReveal } from "@beui/components/motion/text-reveal";
import BeUISurface from "../BeUISurface";

/** 彩色扫光会依次揭示的词，循环播放。 */
const SWEEP_WORDS = ["替你动手", "自己找答案", "把活干完"];

const STATS = [
  { value: 3, unit: "种", label: "登录方式" },
  { value: 60, unit: "秒", label: "验证码重发间隔" },
  { value: 5, unit: "分钟", label: "验证码有效期" }
];

export default function LoginHero() {
  return (
    <BeUISurface className="h-auto w-full">
      <div className="flex flex-col gap-7" data-login-hero>
        <p className="text-[11px] font-medium uppercase tracking-[0.3em] text-vb-text-3">
          Verbot · 本地 Agent 工作台
        </p>

        <h2 className="font-display text-[clamp(28px,3vw,40px)] font-semibold leading-[1.22] tracking-[-0.02em] text-vb-text">
          <ChromaticTextReveal
            prefix="让 Agent"
            words={SWEEP_WORDS}
            startOnView={false}
            foregroundColor="var(--vb-text)"
            colors={["#38bdf8", "#22d3ee", "#a78bfa", "#f472b6", "#fbbf24"]}
            duration={1.15}
            pauseDuration={1.9}
          />
        </h2>

        <TextReveal
          as="p"
          text={["描述目标，拆解步骤，调用工具，", "直到任务真正完成。"]}
          className="text-sm leading-7 text-vb-text-2"
          delay={0.32}
          stagger={0.05}
          blur={8}
          yOffset="30%"
        />

        <dl className="grid grid-cols-3 gap-4 border-t border-vb-border pt-5">
          {STATS.map((stat) => (
            <div key={stat.label} className="flex flex-col gap-1">
              <dt className="order-2 text-[11px] leading-4 text-vb-text-3">{stat.label}</dt>
              <dd className="order-1 flex items-baseline gap-1 text-xl font-semibold leading-7 text-vb-text">
                <AnimatedNumber value={stat.value} startOnView={false} duration={1.4} />
                <span className="text-xs font-medium text-vb-text-3">{stat.unit}</span>
              </dd>
            </div>
          ))}
        </dl>
      </div>
    </BeUISurface>
  );
}
