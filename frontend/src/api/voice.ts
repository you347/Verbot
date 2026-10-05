/**
 * 本文件用途：语音 ASR/TTS API 客户端（前端唯一出口）。
 * 依据契约：
 *   - scaffold_spec.md §1（拓扑铁律：Vue → Java(:8080, REST) → Python(:8000)）
 *   - scaffold_spec.md §8（ASR/TTS 走 dashscope；模型选型见 ai-python/app/core/config.py）
 *   - ai-python/app/schemas/voice.py（入参出参字段逐字对齐）
 * 主要责任：
 *   1. 声明 VoiceAsr/Tts 请求与响应类型；
 *   2. 通过 http（baseURL 默认 Java:8080）发起请求，由 Java 转发到 Python。
 * 阶段说明（诚实标注）：
 *   Java 端 voice 转发接口在 P1 阶段尚未补齐，调用会失败（404/501）；
 *   前端 Voice.vue 应在调用失败时优雅降级（提示「链路对接中」），不伪造结果。
 */
import { http } from './request'

/** 音频格式（与 ai-python AudioFormat 对齐） */
export type VoiceAudioFormat = 'pcm' | 'mp3' | 'wav' | 'opus'

/** 语音识别入参（与 ai-python VoiceAsrRequest 逐字对齐） */
export interface VoiceAsrRequest {
  audio_base64: string
  audio_format: VoiceAudioFormat
  sample_rate: number
  language?: string | null
  session_id?: string | null
}

/** 语音识别出参 */
export interface VoiceAsrResponse {
  text: string
  session_id?: string | null
  provider: string
  is_fallback: boolean
}

/** 语音合成入参 */
export interface VoiceTtsRequest {
  text: string
  session_id?: string | null
  instruction?: string | null
}

/** 语音合成出参 */
export interface VoiceTtsResponse {
  audio_base64: string
  audio_format: VoiceAudioFormat
  sample_rate: number
  session_id?: string | null
}

/** 提交录音进行 ASR 识别（Java 转发未补时调用会失败，调用方需捕获） */
export function recognizeSpeech(payload: VoiceAsrRequest): Promise<VoiceAsrResponse> {
  return http.post<VoiceAsrResponse>('/api/v1/voice/asr', payload, { silent: true })
}

/** 提交文本进行 TTS 合成（Java 转发未补时调用会失败，调用方需捕获） */
export function synthesizeSpeech(payload: VoiceTtsRequest): Promise<VoiceTtsResponse> {
  return http.post<VoiceTtsResponse>('/api/v1/voice/tts', payload, { silent: true })
}
