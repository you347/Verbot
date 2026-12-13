/**
 * 本文件用途：Vite 构建与开发服务器配置。
 * 依据契约：
 *   - contracts/openapi/java-api.yaml   —— 前端 HTTP 只访问 Java :8080
 *   - contracts/ws/events.md            —— 前端 WebSocket 只连接 Python :8000
 *   - scaffold_spec.md 第 1 节          —— 前端端口固定 5175（2026-10-23 由 5173 迁移，5173 被其他项目占用）
 * 主要责任：锁定开发端口 5175、注册 Vue 插件、配置 @ -> src 别名。
 */
import { fileURLToPath, URL } from 'node:url'
import { defineConfig } from 'vite'
import vue from '@vitejs/plugin-vue'
import react from '@vitejs/plugin-react'
import tailwindcss from '@tailwindcss/vite'
import AutoImport from 'unplugin-auto-import/vite'
import Components from 'unplugin-vue-components/vite'
import { ElementPlusResolver } from 'unplugin-vue-components/resolvers'

export default defineConfig({
  plugins: [
    vue(),
    // React 岛：只转译 src/react/**/*.tsx，Vue SFC 仍由 vue() 处理
    react(),
    // beUI 组件库用 Tailwind v4 工具类；入口 src/styles/beui.css 已跳过 preflight，
    // 不会重置 Element Plus / Verbot 既有样式。
    tailwindcss(),
    // Element Plus 按需自动引入（含 v-loading 等指令）与按需样式，替代全量引入
    AutoImport({
      // ElMessageBox 未被 ElementPlusResolver 覆盖，显式加入自动导入
      imports: [{ 'element-plus': ['ElMessageBox'] }],
      resolvers: [ElementPlusResolver()],
      dts: 'src/auto-imports.d.ts'
    }),
    Components({
      resolvers: [ElementPlusResolver()],
      dts: 'src/components.d.ts'
    })
  ],
  resolve: {
    alias: {
      '@': fileURLToPath(new URL('./src', import.meta.url)),
      // beUI 源码内置在 src/react/beui：独立前缀，避免与 Vue 侧 @/components 撞名
      '@beui': fileURLToPath(new URL('./src/react/beui', import.meta.url))
    },
    // 岛屿与宿主共用同一份 React，避免 Invalid hook call
    dedupe: ['react', 'react-dom']
  },
  optimizeDeps: {
    include: ['react', 'react-dom/client']
  },
  server: {
    // 架构冻结：前端开发服务器固定 5175（原 5173，因端口冲突迁移；后端 CORS / WS Origin 白名单已同步）
    // host 用 0.0.0.0：Tauri WebView2 把 localhost 解析成 IPv4，仅绑 ::1 会 ERR_CONNECTION_REFUSED；
    // 浏览器用 localhost 时仍会自动回退到 IPv4。
    host: '0.0.0.0',
    port: 5175,
    // 端口被占用时直接报错，避免静默切换端口导致后端 CORS 放行失效
    strictPort: true,
    // 开发期同源代理：浏览器只访问 5175，避免依赖 8082/8000 的直连可达性。
    // 目标用 127.0.0.1（Java/Tomcat 同时监听 IPv4/IPv6），Origin 保持 5175 以通过 Python WS 白名单。
    proxy: {
      '/api': {
        target: 'http://127.0.0.1:8082',
        changeOrigin: false
      },
      '/ws': {
        target: 'ws://127.0.0.1:8000',
        ws: true,
        changeOrigin: false
      }
    }
  },
  build: {
    outDir: 'dist',
    sourcemap: false,
    chunkSizeWarningLimit: 900,
    rollupOptions: {
      output: {
        manualChunks(id) {
          if (id.includes('node_modules/react') || id.includes('node_modules/scheduler')) {
            return 'vendor-react'
          }
          return undefined
        }
      }
    }
  }
})