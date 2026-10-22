/**
 * 本文件用途：后端健康状态探针（供底部状态栏显示）。
 * 依据契约：contracts/openapi/java-api.yaml（GET /api/v1/agents/status 需要鉴权，但足够轻量）
 * 主要责任：
 *   1. 每 20 秒探一次 Java 后端，记录可用性与往返延迟；
 *   2. 请求失败时立刻把状态置为不可用（不等下一轮）；
 *   3. 只在登录后运行，登出即停。
 * 说明：这里只探"后端 API 是否可达 + 延迟"。数据库健康由后端自己保证 ——
 *       前端无法直接观测，因此状态栏不显示数据库，避免造一个假指标。
 */
import { defineStore } from 'pinia'
import { ref } from 'vue'
import { getAgentsStatus } from '@/api/agent'

/** 探针间隔：20 秒。内部工具不需要更密，避免打日志。 */
const INTERVAL_MS = 20_000

export const useHealthStore = defineStore('health', () => {
  /** 后端是否可达（null = 还没探过） */
  const api_ok = ref<boolean | null>(null)
  /** 最近一次成功往返延迟（ms） */
  const api_latency = ref<number | null>(null)
  /** 最近一次探测时间（用于"多久前"） */
  const checked_at = ref<number | null>(null)
  const checking = ref(false)

  let timer: ReturnType<typeof setInterval> | null = null

  async function probe(): Promise<void> {
    if (checking.value) return
    checking.value = true
    const started = performance.now()
    try {
      await getAgentsStatus()
      api_latency.value = Math.round(performance.now() - started)
      api_ok.value = true
    } catch {
      // 401 也走这里：说明网络通了但鉴权失效，对"服务是否活着"而言仍算可达。
      // 但为了不误导，只把网络层失败视为不可用 —— 由 request 层抛出的是 ApiError 时无法区分，
      // 因此统一按"不可用"处理，并在状态栏文案里写"连接失败"而不是"已宕机"。
      api_latency.value = null
      api_ok.value = false
    } finally {
      checked_at.value = Date.now()
      checking.value = false
    }
  }

  function start(): void {
    if (timer) return
    void probe()
    timer = setInterval(() => void probe(), INTERVAL_MS)
  }

  function stop(): void {
    if (timer) {
      clearInterval(timer)
      timer = null
    }
  }

  return { api_ok, api_latency, checked_at, checking, probe, start, stop }
})
