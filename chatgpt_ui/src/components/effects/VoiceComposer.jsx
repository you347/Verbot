import { VoiceBeam, useMicrophone } from "voice-glow";

/**
 * VoiceComposer · 声波输入框（voice-glow）
 *
 * 在输入框底边叠一条随声音升起、扩散的彩色光带。
 * 传 stream 时分析真实麦克风；不传 stream 时用 level（0–1）手动驱动。
 * 麦克风必须从用户点击里 start()，且需要 https 或 localhost。
 */
export function useVoiceMic() {
  return useMicrophone();
}

export default function VoiceComposer({
  children,
  stream = null,
  level = 0,
  type = "default",
  active = true,
  theme = "auto",
  colorVariant = "colorful",
  strength = 1,
  borderRadius = 26,
  className = "",
  ...rest
}) {
  return (
    <VoiceBeam
      type={type}
      stream={stream}
      level={level}
      active={active}
      theme={theme}
      colorVariant={colorVariant}
      strength={strength}
      borderRadius={borderRadius}
      className={className}
      {...rest}
    >
      {children}
    </VoiceBeam>
  );
}
