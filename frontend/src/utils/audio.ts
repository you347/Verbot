/**
 * 本文件用途：浏览器侧音频采集与编码工具（前端共用）。
 * 依据契约：
 *   - doc/电子规划/p1/P1落地设计.md §3.2 —— 音频参数 pcm_16bit_16khz_mono / 16kHz，≤5MB、≤60s；
 *   - ADR D26（音频参数）、D31（音频采集在**浏览器**侧，不在 Python 侧）；
 *   - contracts/openapi/python-voice.yaml —— ASR 入参 audio_base64 / audio_format / sample_rate。
 * 主要责任：
 *   1. 提供 MediaRecorder 采集 → 解码 → 下混单声道 → 重采样 16kHz → WAV(PCM16) → base64 的完整链路；
 *   2. 供 views/Voice.vue（完整语音页）、composables/useDictation.ts（ComposerBar 内联听写）
 *      与 components/VoiceOrb.vue（加速球浮窗）共用。
 * 说明：
 *   历史上 Voice.vue 内另存一份**同源实现**（P1 已验收，当时为避免回归风险暂不改造）。
 *   该副本已由 PET-16 收敛删除（2026-11-16，判定为完全等价），本文件是这两条链路的唯一定义处。
 */

/** 目标采样率（16kHz，与 python-voice.yaml 默认值一致） */
export const TARGET_SAMPLE_RATE = 16000

/** 单次上传音频上限（5MB，P1落地设计 §3.2） */
export const MAX_UPLOAD_BYTES = 5 * 1024 * 1024

/** 单次录音时长上限（60s，P1落地设计 §3.2） */
export const MAX_RECORDING_MS = 60_000

/** Blob → base64（去掉 dataURL 前缀） */
export function encode_base64(blob: Blob): Promise<string> {
  return new Promise((resolve, reject) => {
    const reader = new FileReader()
    reader.onload = () => {
      const result = reader.result as string
      // data:audio/xxx;base64,xxxx → 取 base64 部分
      const base64 = result.includes(',') ? result.split(',')[1] : result
      resolve(base64)
    }
    reader.onerror = reject
    reader.readAsDataURL(blob)
  })
}

/** 把 Float32 采样编码为 16bit 单声道 WAV（PCM） */
export function encode_wav_pcm16(samples: Float32Array, sample_rate: number): Blob {
  const bytes_per_sample = 2
  const data_size = samples.length * bytes_per_sample
  const buffer = new ArrayBuffer(44 + data_size)
  const view = new DataView(buffer)
  const write_str = (offset: number, s: string) => {
    for (let i = 0; i < s.length; i++) view.setUint8(offset + i, s.charCodeAt(i))
  }
  write_str(0, 'RIFF')
  view.setUint32(4, 36 + data_size, true)
  write_str(8, 'WAVE')
  write_str(12, 'fmt ')
  view.setUint32(16, 16, true)
  view.setUint16(20, 1, true) // PCM
  view.setUint16(22, 1, true) // 单声道
  view.setUint32(24, sample_rate, true)
  view.setUint32(28, sample_rate * bytes_per_sample, true) // byte rate
  view.setUint16(32, bytes_per_sample, true) // block align
  view.setUint16(34, 16, true) // bits per sample
  write_str(36, 'data')
  view.setUint32(40, data_size, true)
  let offset = 44
  for (let i = 0; i < samples.length; i++) {
    const s = Math.max(-1, Math.min(1, samples[i]))
    view.setInt16(offset, s < 0 ? s * 0x8000 : s * 0x7fff, true)
    offset += 2
  }
  return new Blob([view], { type: 'audio/wav' })
}

/**
 * 把 MediaRecorder 录制的音频解码后重采样为 16kHz 单声道 16bit WAV。
 * 步骤：decodeAudioData → 下混为单声道 → 线性插值重采样到 16kHz → WAV PCM16。
 */
export async function blob_to_wav_16k_mono(blob: Blob): Promise<Blob> {
  const array_buffer = await blob.arrayBuffer()
  const decode_context = new AudioContext()
  let decoded: AudioBuffer
  try {
    decoded = await decode_context.decodeAudioData(array_buffer.slice(0))
  } finally {
    decode_context.close().catch(() => undefined)
  }

  const channels = decoded.numberOfChannels
  const length = decoded.length
  const mono = new Float32Array(length)
  for (let c = 0; c < channels; c++) {
    const data = decoded.getChannelData(c)
    for (let i = 0; i < length; i++) mono[i] += data[i]
  }
  if (channels > 1) {
    for (let i = 0; i < length; i++) mono[i] /= channels
  }

  const src_rate = decoded.sampleRate
  const ratio = src_rate / TARGET_SAMPLE_RATE
  const out_len = Math.max(1, Math.round(length / ratio))
  const resampled = new Float32Array(out_len)
  for (let i = 0; i < out_len; i++) {
    const pos = i * ratio
    const i0 = Math.floor(pos)
    const i1 = Math.min(length - 1, i0 + 1)
    const frac = pos - i0
    resampled[i] = mono[i0] * (1 - frac) + mono[i1] * frac
  }
  return encode_wav_pcm16(resampled, TARGET_SAMPLE_RATE)
}

/* -------------------------------------------------------------------------- */
/* P2 流式采集（ws/voice_stream，契约 contracts/ws/events.md §5.7）              */
/* -------------------------------------------------------------------------- */

/** 流式单帧字节数：512 采样 × 2 字节 = 1024 字节（与后端 `asr.STREAM_FRAME_BYTES` 对齐） */
export const STREAM_FRAME_BYTES = 1024

/** 流式 PCM 采集句柄 */
export interface PcmStreamer {
  /** 实际输出采样率（固定 16kHz） */
  readonly sample_rate: number
  /** 停止采集并释放音频资源 */
  stop(): Promise<void>
}

/**
 * 把麦克风流**实时**转成 16kHz / 16bit / 单声道 PCM 分片（契约 §5.7.1）。
 *
 * 与 `blob_to_wav_16k_mono` 的区别：本函数是**边采边发**（每 1024 字节回调一次），
 * 用于 `ws/voice_stream` 的「边说边出字」；后者是录完整段再转换，用于 push-to-talk 兜底。
 *
 * 实现说明：
 * - 用 `ScriptProcessorNode`（已废弃但兼容性最好，无需额外 AudioWorklet 资源文件）；
 * - 重采样用**带相位延续的线性插值**，跨回调块边界不会产生咔哒声；
 * - 处理器接到零增益节点再进 destination —— ScriptProcessor 必须连到目的地才会触发，
 *   但直接连会把麦克风声音回放出来（啸叫），故插一个 `gain=0` 的汇点。
 */
export async function create_pcm_streamer(
  stream: MediaStream,
  on_frame: (frame: ArrayBuffer) => void,
  options: { frameBytes?: number } = {}
): Promise<PcmStreamer> {
  const frame_bytes = options.frameBytes ?? STREAM_FRAME_BYTES
  const ctx = new AudioContext()
  const source = ctx.createMediaStreamSource(stream)
  // eslint-disable-next-line deprecation/deprecation -- 见上方「实现说明」
  const processor = ctx.createScriptProcessor(4096, 1, 1)

  const ratio = ctx.sampleRate / TARGET_SAMPLE_RATE
  let pending = new Float32Array(0)
  let next_pos = 0
  let out = new Int16Array(Math.max(1, Math.floor(frame_bytes / 2)))
  let out_len = 0

  const emit = (sample: number): void => {
    const s = Math.max(-1, Math.min(1, sample))
    out[out_len++] = s < 0 ? s * 0x8000 : s * 0x7fff
    if (out_len >= out.length) {
      on_frame(out.buffer.slice(0, out_len * 2))
      out_len = 0
    }
  }

  processor.onaudioprocess = (event) => {
    const input = event.inputBuffer.getChannelData(0)
    const merged = new Float32Array(pending.length + input.length)
    merged.set(pending)
    merged.set(input, pending.length)

    let pos = next_pos
    while (pos + 1 < merged.length) {
      const i0 = Math.floor(pos)
      const frac = pos - i0
      emit(merged[i0] * (1 - frac) + merged[i0 + 1] * frac)
      pos += ratio
    }
    const consumed = Math.floor(pos)
    pending = merged.slice(consumed)
    next_pos = pos - consumed
  }

  const sink = ctx.createGain()
  sink.gain.value = 0
  source.connect(processor)
  processor.connect(sink)
  sink.connect(ctx.destination)

  return {
    sample_rate: TARGET_SAMPLE_RATE,
    async stop(): Promise<void> {
      processor.onaudioprocess = null
      try {
        source.disconnect()
        processor.disconnect()
        sink.disconnect()
      } catch {
        /* 已断开则忽略 */
      }
      await ctx.close().catch(() => undefined)
    }
  }
}
