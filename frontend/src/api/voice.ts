/**
 * 本文件用途：语音 ASR/TTS API 客户端（前端唯一语音出口）。
 * 依据契约：
 *   - ADR §5 铁律 2「实时链路不绕 Java」；
 *   - doc/电子规划/p1/P1落地设计.md §1.1 数据流图、§八（仅复用 401 处理逻辑）、
 *     §3.1（/api/v1/voice/asr、/tts 均为 JWT 鉴权）、§3.2（音频参数与 ≤5MB/≤60s 上限）
 *   - contracts/openapi/python-voice.yaml（servers=localhost:8000，明写「不经 Java 代理」，
 *     响应为裸 VoiceAsr/TtsResponse，不带 {code,message,data} 包装）
 *   - ai-python/app/schemas/voice.py（入参出参字段逐字对齐）
 * 主要责任：
 *   1. 声明 VoiceAsr/Tts 请求与响应类型；
 *   2. 用【独立的 Python 客户端】直连 FastAPI :8000（JWT、裸响应、不拆 {code,data}）。
 * 阶段说明：
 *   不复用 api/request.ts 的 axios 实例（其 baseURL 绑死 Java:8082 且强制拆包）；
 *   仅复用其 JWT 读取与 401 清理语义。错误由 Voice.vue 捕获并给出可见提示，不伪造结果。
 */
import axios, { type AxiosError, type AxiosInstance } from 'axios'

import {
  CSRF_HEADER,
  CSRF_HEADER_VALUE,
  ErrorCode,
  notifyUnauthorized
} from './request'

/** 音频格式（与 ai-python AudioFormat 对齐） */
export type VoiceAudioFormat = 'pcm' | 'mp3' | 'wav' | 'opus'

/**
 * 语音识别入参（与 ai-python VoiceAsrRequest 对齐）。
 * audio_format / sample_rate 在契约 python-voice.yaml 中为**可选且带默认值**（pcm / 16000），故此处可选。
 */
export interface VoiceAsrRequest {
  audio_base64: string
  audio_format?: VoiceAudioFormat
  sample_rate?: number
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

/**
 * 全局唤醒指令出参（GET /api/v1/voice/wake/last）。
 * 契约：200 返回该对象；无数据 / at <= since 时返回 `null`；未带 JWT 返回 401。
 */
export interface WakeUtterance {
  /** 唤醒后被识别出的指令文本 */
  text: string
  /** 命中类型（如 wake） */
  matched: string
  /** 命中时间，epoch 秒 */
  at: number
}

/**
 * Python 语音服务地址（直连 :8000）。
 *
 * 依据 ADR §5 铁律 2 与 python-voice.yaml：语音链路**不经 Java 代理**，
 * 故此处独立于 java-api 的 ``VITE_API_BASE_URL``。
 */
const PY_BASE_URL =
  (typeof window !== 'undefined' ? window.__VERBOT_CONFIG__?.pyBase : undefined) ||
  import.meta.env.VITE_PY_BASE_URL ||
  'http://localhost:8000'

/** 独立的 Python 语音客户端（裸响应，不拆 {code,message,data}） */
const voiceClient: AxiosInstance = axios.create({
  baseURL: PY_BASE_URL,
  timeout: 60000,
  // HttpOnly Cookie 鉴权：浏览器直连 Python :8000 时自动携带 verbot_access（同站 localhost）
  withCredentials: true,
  headers: { 'Content-Type': 'application/json' }
})

// 请求拦截：附带防 CSRF 自定义头（Python 对 Cookie 认证的写操作强校验）
voiceClient.interceptors.request.use((config) => {
  config.headers.set(CSRF_HEADER, CSRF_HEADER_VALUE)
  return config
})

// 响应拦截：仅处理 401（HTTP 状态或业务码 40101），语义对齐 api/request.ts
voiceClient.interceptors.response.use(
  (response) => response,
  (error: AxiosError) => {
    const status = error.response?.status
    const code = (error.response?.data as { code?: number } | undefined)?.code
    if (status === 401 || code === ErrorCode.UNAUTHORIZED) {
      notifyUnauthorized()
    }
    return Promise.reject(error)
  }
)

/** 提交录音进行 ASR 识别（错误由调用方捕获并给出可见提示） */
export async function recognizeSpeech(payload: VoiceAsrRequest): Promise<VoiceAsrResponse> {
  const response = await voiceClient.post<VoiceAsrResponse>('/api/v1/voice/asr', payload)
  return response.data
}

/** 提交文本进行 TTS 合成（错误由调用方捕获并给出可见提示） */
export async function synthesizeSpeech(payload: VoiceTtsRequest): Promise<VoiceTtsResponse> {
  const response = await voiceClient.post<VoiceTtsResponse>('/api/v1/voice/tts', payload)
  return response.data
}

/**
 * 拉取唤醒守护进程最近一条指令（页面轮询用）。
 *
 * `since` 为 epoch 秒，服务端只在 `at > since` 时返回指令，否则返回 `null`——
 * 因此调用方用上一次的 `at` 回填即可天然去重。
 * 走同一个 `voiceClient`，JWT 由请求拦截器统一注入（401 仍由响应拦截器清理 token）。
 * 轮询场景单独收紧超时：不让一次卡住的请求把后续 2 秒一轮的节奏拖死。
 */
export async function fetchWakeUtterance(since?: number): Promise<WakeUtterance | null> {
  const response = await voiceClient.get<WakeUtterance | null>('/api/v1/voice/wake/last', {
    params: since === undefined ? {} : { since },
    timeout: 8000
  })
  return response.data ?? null
}