import { defineConfig } from 'vite'
import vue from '@vitejs/plugin-vue'

export default defineConfig({
  plugins: [vue()],
  server: {
    port: 5173,
    proxy: {
      // SpringBoot 3 后端（按 API 接口文档调整）
      '/api': {
        target: 'http://localhost:8080',
        changeOrigin: true
      },
      // Python FastAPI Agent 调度服务
      '/agent': {
        target: 'http://localhost:8000',
        changeOrigin: true,
        rewrite: p => p.replace(/^\/agent/, '')
      }
    }
  }
})
