/**
 * 本文件用途：跨页面/标签页的 TTS 播报去重（同一浏览器同源）。
 * 背景：同一用户打开多个页面（或多窗口）时，每个页面都订阅 `tts_request`，
 *       同一条播报会在多个页面同时发声。这里用 localStorage 做「谁负责播」的认领。
 * 机制：
 *   1. 同一指纹（agent/session/scene/文本哈希）在 TTL 内只允许认领一次；
 *   2. 写入后短暂等待再回读，最后写入者的 token 胜出（localStorage 无跨页 CAS，
 *      用「写入-回读」裁决并发；同一时刻并发认领只会有一个 true）；
 *   3. localStorage 不可用（隐私模式等）时放行，不阻断播报。
 * 说明：这不是安全锁，只用于避免同一请求重复发声；不同指纹互不影响。
 */

const STORAGE_KEY = 'verbot.tts.claims'
/** 同类播报去重窗口：足够覆盖合成+起播延迟，又不会吞掉后续正常播报 */
const CLAIM_TTL_MS = 3000
/** 写入后回读等待：让并发写入的最后一笔先落盘 */
const CLAIM_SETTLE_MS = 40

interface ClaimRecord {
  token: string
  ts: number
}

/** 构造事件指纹：文本可能很长，用 djb2 哈希，避免把全文写进 localStorage */
export function tts_event_fingerprint(
  agent_id: number,
  session_id: string | null | undefined,
  scene: string | null | undefined,
  text: string
): string {
  let hash = 5381
  for (let index = 0; index < text.length; index += 1) {
    hash = ((hash << 5) + hash + text.charCodeAt(index)) | 0
  }
  return `${agent_id}|${session_id ?? ''}|${scene ?? ''}|${text.length}|${(hash >>> 0).toString(36)}`
}

function read_claims(storage: Storage): Record<string, ClaimRecord> {
  try {
    const raw = storage.getItem(STORAGE_KEY)
    if (!raw) return {}
    const parsed = JSON.parse(raw) as Record<string, ClaimRecord>
    return parsed && typeof parsed === 'object' ? parsed : {}
  } catch {
    return {}
  }
}

function write_claims(storage: Storage, claims: Record<string, ClaimRecord>): void {
  try {
    storage.setItem(STORAGE_KEY, JSON.stringify(claims))
  } catch {
    // 配额/隐私模式：认领失败按放行处理
  }
}

export interface ClaimOptions {
  /** 注入 storage 便于单测；null/缺省表示 localStorage 不可用 */
  storage?: Storage | null
  /** 注入时钟便于单测 */
  now?: () => number
  /** 写入后回读等待（毫秒）；单测可传 0 */
  wait_ms?: number
}

/**
 * 尝试认领一次播报。
 *
 * @returns true=本页面负责播放；false=其他页面已在 TTL 内认领同一指纹
 */
export async function claim_tts_playback(
  fingerprint: string,
  options: ClaimOptions = {}
): Promise<boolean> {
  const storage =
    options.storage === undefined
      ? typeof localStorage === 'undefined'
        ? null
        : localStorage
      : options.storage
  if (!storage) return true

  const now = options.now ?? Date.now
  const wait_ms = options.wait_ms ?? CLAIM_SETTLE_MS
  const ts = now()
  const claims = read_claims(storage)

  // 清理过期记录，避免 localStorage 长期膨胀
  for (const [key, record] of Object.entries(claims)) {
    if (!record || typeof record.ts !== 'number' || ts - record.ts > CLAIM_TTL_MS) {
      delete claims[key]
    }
  }

  const existing = claims[fingerprint]
  if (existing && ts - existing.ts <= CLAIM_TTL_MS) return false

  const token = `${ts}-${Math.random().toString(36).slice(2)}`
  claims[fingerprint] = { token, ts }
  write_claims(storage, claims)

  if (wait_ms > 0) {
    await new Promise((resolve) => setTimeout(resolve, wait_ms))
  }
  const settled = read_claims(storage)[fingerprint]
  return !!settled && settled.token === token
}
