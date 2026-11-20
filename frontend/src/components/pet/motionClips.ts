/**
 * 本文件用途：PET-30（Wave 7 Lane B）程序化动作 clips —— 冻结 schema 的纯关键帧数据 + 采样器。
 * 依据契约：
 *   - doc/电子规划/p4/PET-Wave7-派发说明.md §1.1（20 键参数白名单）/ §1.2（clip schema + 采样语义）
 *   - doc/电子规划/p4/cards/PET-30-MOTION-CLIPS.md 动作 1~3
 * 边界：
 *   - 零 IO、零 LLM、零组件依赖（不 import 任何 .vue / 运行时库），C（player）/ D（PetWindow）可直接 import；
 *   - tracks 只允许 §1.1 的 20 个键；物理输出（Param6/5/7/33/34/35/81-84/8-12/43 及任何 *2）禁入；
 *   - 模型无抬臂/挥手姿态参数，手/袖是物理输出，只能由头/身运动间接带动——这里的「带肢体动作」
 *     全部是头/身/呼吸/表情关键帧，物理自然带动手/袖/发/披风。
 * 采样约定（契约未钉死、本文件固定并由单测钉住）：
 *   - 帧间插值取**区间起点关键帧**的 ease（缺省 linear）；
 *   - 每轨关键帧按 t 严格升序，且末帧 t === clip.duration_ms；
 *   - 每个 clip 的每轨末帧 v === 0（基线），overlay 结束后无残值。
 */

export interface ClipKeyframe {
  t: number
  v: number
  ease?: 'linear' | 'in' | 'out' | 'inout'
}

export interface MotionClip {
  id: string
  duration_ms: number
  tracks: Record<string, ClipKeyframe[]>
}

type EaseName = NonNullable<ClipKeyframe['ease']>

/** 缓动曲线（u∈[0,1]）：in=二次加速，out=二次减速，in-out=二次对称；未声明按 linear */
function ease_ratio(u: number, ease: EaseName | undefined): number {
  switch (ease) {
    case 'in':
      return u * u
    case 'out':
      return u * (2 - u)
    case 'inout':
      return u < 0.5 ? 2 * u * u : 1 - ((-2 * u + 2) ** 2) / 2
    case 'linear':
    default:
      return u
  }
}

function sample_track(keys: ClipKeyframe[], t_ms: number): number {
  const first = keys[0]
  const last = keys[keys.length - 1]
  if (t_ms <= first.t) return first.v
  if (t_ms >= last.t) return last.v
  let i = 0
  while (i + 1 < keys.length && keys[i + 1].t <= t_ms) i += 1
  const a = keys[i]
  const b = keys[i + 1]
  const span = b.t - a.t
  // 重复时间戳的防御：区间长度为 0 时直接取终点值（CLIPS 数据不会出现）
  if (span <= 0) return b.v
  return a.v + (b.v - a.v) * ease_ratio((t_ms - a.t) / span, a.ease)
}

/**
 * 按时间采样一个 clip，返回该时刻各参数的目标值。
 * 纯函数：不读时钟、不写状态、不改入参；同输入恒同输出。
 * t_ms 小于首帧 → 首帧值；大于等于末帧（含 t ≥ duration_ms）→ 末帧值；帧间按起点帧 ease 插值。
 */
export function sample_clip(clip: MotionClip, t_ms: number): Record<string, number> {
  const out: Record<string, number> = {}
  for (const [name, keys] of Object.entries(clip.tracks)) {
    if (keys.length === 0) continue
    out[name] = sample_track(keys, t_ms)
  }
  return out
}

export const CLIPS: Record<string, MotionClip> = {
  /**
   * 启动问好（~2200ms）：微笑 + 鞠躬 + 身体正弦侧摆 + 呼吸起伏；450ms 到 -14° 鞠躬，
   * 750ms 开始回身，1150ms 一次 +2° 轻微回弹，之后回中。身体侧摆交给物理带动手/袖。
   */
  greet: {
    id: 'greet',
    duration_ms: 2200,
    tracks: {
      ParamMouthForm: [
        { t: 0, v: 0 },
        { t: 500, v: 0.7, ease: 'inout' },
        { t: 1600, v: 0.7 },
        { t: 2200, v: 0, ease: 'inout' }
      ],
      ParamEyeLSmile: [
        { t: 0, v: 0 },
        { t: 500, v: 0.8, ease: 'inout' },
        { t: 1600, v: 0.8 },
        { t: 2200, v: 0, ease: 'inout' }
      ],
      ParamEyeRSmile: [
        { t: 0, v: 0 },
        { t: 500, v: 0.8, ease: 'inout' },
        { t: 1600, v: 0.8 },
        { t: 2200, v: 0, ease: 'inout' }
      ],
      ParamBrowLForm: [
        { t: 0, v: 0 },
        { t: 500, v: 0.2, ease: 'inout' },
        { t: 1600, v: 0.2 },
        { t: 2200, v: 0, ease: 'inout' }
      ],
      ParamBrowRForm: [
        { t: 0, v: 0 },
        { t: 500, v: 0.2, ease: 'inout' },
        { t: 1600, v: 0.2 },
        { t: 2200, v: 0, ease: 'inout' }
      ],
      Param37: [
        { t: 0, v: 0 },
        { t: 500, v: 0.3, ease: 'inout' },
        { t: 1600, v: 0.3 },
        { t: 2200, v: 0, ease: 'inout' }
      ],
      ParamAngleY: [
        { t: 0, v: 0 },
        { t: 450, v: -14, ease: 'out' },
        { t: 750, v: -14 },
        { t: 1150, v: 2, ease: 'inout' },
        { t: 2200, v: 0, ease: 'inout' }
      ],
      ParamAngleZ: [
        { t: 0, v: 0 },
        { t: 600, v: -3, ease: 'inout' },
        { t: 1200, v: 3, ease: 'inout' },
        { t: 2200, v: 0, ease: 'inout' }
      ],
      ParamAngleX: [
        { t: 0, v: 0 },
        { t: 700, v: 3, ease: 'inout' },
        { t: 1400, v: -2, ease: 'inout' },
        { t: 2200, v: 0, ease: 'inout' }
      ],
      ParamBodyAngleZ: [
        { t: 0, v: 0 },
        { t: 350, v: 6, ease: 'inout' },
        { t: 700, v: 0, ease: 'inout' },
        { t: 1050, v: -6, ease: 'inout' },
        { t: 1400, v: 0, ease: 'inout' },
        { t: 1750, v: 4, ease: 'inout' },
        { t: 2200, v: 0, ease: 'inout' }
      ],
      ParamBodyAngleX: [
        { t: 0, v: 0 },
        { t: 500, v: 4, ease: 'inout' },
        { t: 1300, v: -3, ease: 'inout' },
        { t: 2200, v: 0, ease: 'inout' }
      ],
      ParamBreath: [
        { t: 0, v: 0 },
        { t: 550, v: 0.8, ease: 'inout' },
        { t: 1100, v: 0.2, ease: 'inout' },
        { t: 1550, v: 0.9, ease: 'inout' },
        { t: 2200, v: 0, ease: 'inout' }
      ]
    }
  },

  /** 点头（~900ms）：AngleY 两次小幅负向（-5°/-6°）振荡后回中，不带动身体。 */
  nod: {
    id: 'nod',
    duration_ms: 900,
    tracks: {
      ParamAngleY: [
        { t: 0, v: 0 },
        { t: 170, v: -5, ease: 'out' },
        { t: 340, v: 0, ease: 'inout' },
        { t: 540, v: -6, ease: 'out' },
        { t: 740, v: 0, ease: 'inout' },
        { t: 900, v: 0 }
      ]
    }
  },

  /** 鞠躬（~1400ms）：AngleY -16° + BodyAngleZ/BodyAngleX 微倾，350→850ms 保持，再回中。 */
  bow: {
    id: 'bow',
    duration_ms: 1400,
    tracks: {
      ParamAngleY: [
        { t: 0, v: 0 },
        { t: 350, v: -16, ease: 'out' },
        { t: 850, v: -16 },
        { t: 1400, v: 0, ease: 'inout' }
      ],
      ParamBodyAngleZ: [
        { t: 0, v: 0 },
        { t: 350, v: 5, ease: 'inout' },
        { t: 850, v: 5 },
        { t: 1400, v: 0, ease: 'inout' }
      ],
      ParamBodyAngleX: [
        { t: 0, v: 0 },
        { t: 350, v: 3, ease: 'inout' },
        { t: 850, v: 3 },
        { t: 1400, v: 0, ease: 'inout' }
      ],
      ParamBreath: [
        { t: 0, v: 0 },
        { t: 400, v: 0.7, ease: 'inout' },
        { t: 900, v: 0.7 },
        { t: 1400, v: 0, ease: 'inout' }
      ]
    }
  },

  /** 侧摆（~1600ms）：BodyAngleZ ±8° 与 AngleZ ∓5° 左右交替，物理带动手/袖侧摆。 */
  sway: {
    id: 'sway',
    duration_ms: 1600,
    tracks: {
      ParamBodyAngleZ: [
        { t: 0, v: 0 },
        { t: 350, v: 8, ease: 'inout' },
        { t: 800, v: -8, ease: 'inout' },
        { t: 1250, v: 8, ease: 'inout' },
        { t: 1600, v: 0, ease: 'inout' }
      ],
      ParamAngleZ: [
        { t: 0, v: 0 },
        { t: 350, v: -5, ease: 'inout' },
        { t: 800, v: 5, ease: 'inout' },
        { t: 1250, v: -5, ease: 'inout' },
        { t: 1600, v: 0, ease: 'inout' }
      ],
      ParamBreath: [
        { t: 0, v: 0 },
        { t: 400, v: 0.7, ease: 'inout' },
        { t: 900, v: 0.3, ease: 'inout' },
        { t: 1300, v: 0.7, ease: 'inout' },
        { t: 1600, v: 0, ease: 'inout' }
      ]
    }
  },

  /**
   * 轻跳感（~800ms，subtle）：白名单没有 BodyY，做不了真正的上下位移；
   * 只用头/呼吸的小幅起伏暗示弹跳，不承诺「跳起来」的视觉效果。
   */
  bob: {
    id: 'bob',
    duration_ms: 800,
    tracks: {
      ParamAngleY: [
        { t: 0, v: 0 },
        { t: 200, v: -4, ease: 'out' },
        { t: 400, v: 0, ease: 'inout' },
        { t: 600, v: -4, ease: 'out' },
        { t: 800, v: 0, ease: 'inout' }
      ],
      ParamBreath: [
        { t: 0, v: 0 },
        { t: 200, v: 0.8, ease: 'inout' },
        { t: 400, v: 0.2, ease: 'inout' },
        { t: 600, v: 0.8, ease: 'inout' },
        { t: 800, v: 0, ease: 'inout' }
      ]
    }
  }
}