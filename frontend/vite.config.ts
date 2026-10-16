/**
 * 本文件用途：Vite 构建与开发服务器配置。
 * 依据契约：
 *   - contracts/openapi/java-api.yaml   —— 前端 HTTP 只访问 Java :8080
 *   - contracts/ws/events.md            —— 前端 WebSocket 只连接 Python :8000
 *   - scaffold_spec.md 第 1 节          —— 前端端口固定 5173
 * 主要责任：锁定开发端口 5173、注册 Vue 插件、配置 @ -> src 别名。
 */
import { fileURLToPath, URL } from 'node:url'
import { defineConfig } from 'vite'
import vue from '@vitejs/plugin-vue'
import AutoImport from 'unplugin-auto-import/vite'
import Components from 'unplugin-vue-components/vite'
import { ElementPlusResolver } from 'unplugin-vue-components/resolvers'

export default defineConfig({
  plugins: [
    vue(),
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
      '@': fileURLToPath(new URL('./src', import.meta.url))
    }
  },
  server: {
    // 架构冻结：前端开发服务器固定 5173（scaffold_spec 第 1 节端口表）
    host: 'localhost',
    port: 5173,
    // 端口被占用时直接报错，避免静默切换端口导致后端 CORS 放行失效
    strictPort: true
  },
  build: {
    outDir: 'dist',
    sourcemap: false
  }
})