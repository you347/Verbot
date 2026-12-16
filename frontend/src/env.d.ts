/**
 * 本文件用途：TypeScript 环境类型声明（.vue 模块与 Vite 环境变量）。
 * 依据契约：scaffold_spec.md 第 10 节（地址/密钥一律走环境变量）
 * 主要责任：让 TS 认识 *.vue 单文件组件与 import.meta.env 上的前端变量。
 */

/// <reference types="vite/client" />

declare module '*.vue' {
  import type { DefineComponent } from 'vue'
  const component: DefineComponent<Record<string, unknown>, Record<string, unknown>, unknown>
  export default component
}

interface ImportMetaEnv {
  /** Java 后端基础地址（HTTP REST，默认 http://localhost:8082） */
  readonly VITE_API_BASE_URL: string
  /** Python WebSocket 端点（默认 ws://localhost:8000/ws/agent_status） */
  readonly VITE_WS_URL: string
  /** Python 语音服务地址（默认 http://localhost:8000） */
  readonly VITE_PY_BASE_URL: string
}

interface ImportMeta {
  readonly env: ImportMetaEnv
}

/**
 * 桌面壳注入的运行时端口配置（/runtime-config.js）。
 * 开发环境为 null，此时回退 VITE_* 与默认地址。
 */
interface Window {
  __VERBOT_CONFIG__?:
    | {
        apiBase?: string
        pyBase?: string
        wsUrl?: string
      }
    | null
}