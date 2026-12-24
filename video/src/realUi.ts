import manifest from './ui-manifest.json';

export interface TargetRect {
  x: number;
  y: number;
  w: number;
  h: number;
  label: string;
}

export interface ShotInfo {
  file: string;
  imageWidth: number;
  imageHeight: number;
  transparent: boolean;
  targets: Record<string, TargetRect>;
}

export const SHOTS: Record<string, ShotInfo> = (manifest as {shots: Record<string, ShotInfo>}).shots;

export const getTarget = (shot: string, key: string): TargetRect | undefined =>
  SHOTS[shot]?.targets?.[key];

/** 章节时间轴（60fps，共 2160 帧 = 36.0s） */
export const FPS = 60;
export const TOTAL_FRAMES = 2160;

export const CHAPTERS = {
  hook: {from: 0, dur: 200},
  brief: {from: 200, dur: 280},
  process: {from: 480, dur: 280},
  voice: {from: 760, dur: 340},
  control: {from: 1100, dur: 340},
  proactive: {from: 1440, dur: 300},
  memory: {from: 1740, dur: 240},
  finale: {from: 1980, dur: 180},
} as const;
