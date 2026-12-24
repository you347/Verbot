import '@fontsource/noto-sans-sc/400.css';
import '@fontsource/noto-sans-sc/500.css';
import '@fontsource/noto-sans-sc/700.css';
import '@fontsource/jetbrains-mono/400.css';
import '@fontsource/jetbrains-mono/500.css';

export const FONT_CN = '"Noto Sans SC", "Microsoft YaHei", sans-serif';
export const FONT_MONO = '"JetBrains Mono", monospace';

export const C = {
  bgDeep: '#07080C',
  bgMid: '#0F1018',
  cardBg1: '#1E1F2C',
  cardBg2: '#12131C',
  cardBg3: '#0C0D14',
  text1: '#F5F6FA',
  text2: '#B4B8C5',
  text3: '#7E8496',
  text4: '#555B6B',
  brand: '#9B91F7', // Verbot 品牌紫（theme.css --brand）
  brandLight: '#C9C2FF',
  brandDeep: '#6E5CE6',
  blue: '#5B9DFF',
  mint: '#52C9A0', // --st-done
  amber: '#EAB66B', // --st-waiting
  coral: '#F07878', // --st-error
  hairline: 'rgba(255,255,255,0.09)',
};

export const TIMING = {
  // 关键节拍（秒），与 scripts/make-audio.mjs 保持严格一致
  wakeChime1: 0.55,
  syllables: [0.58, 0.82, 1.1, 1.32, 1.54],
  scene2Start: 4.55,
  wakeConfirm: 5.4, // 唤醒确认，开始录音计时
  speechStart: 6.3, // 用户开始说指令
  speechEnd: 8.65, // 指令说完
  silenceSec: 0.9, // 0.9s 停顿收口
  closeTime: 9.55, // speechEnd + silenceSec
  dispatchDone: 10.35, // 任务创建完成
  maxUtteranceSec: 12.0,
};

export const COMMAND_TEXT = '整理本周产品例会纪要，并生成待办清单';
