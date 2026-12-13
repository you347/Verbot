/**
 * 本文件用途：Vitest 测试底座配置（PET-18 动作 1，stage 1）。
 * 依据契约：
 *   - doc/电子规划/p4/cards/PET-18-TESTBASE.md §0.2（vitest 钉 ^3.2.4，兼容 Vite 5）、
 *     §3 动作 1（配置形态）、§2（禁止引入 jsdom / coverage / @vitest/ui / Playwright）
 * 主要责任：
 *   1. 默认运行环境 node：stage 1 的两份用例都只跑纯 TS 函数与 node:fs 文本解析，不需要 DOM；
 *      需要 DOM 的 stage 2 用例用文件级 `// @vitest-environment happy-dom` 单独声明。
 *   2. include 只收 tests 目录下的 spec.ts，测试文件一律放在 `frontend/tests/` 下（不入 src/）。
 *   3. resolve.alias 的 `@` -> ./src 与 vite.config.ts 保持同一口径。
 * 说明：
 *   - 本文件**不 import vite.config.ts**（卡 §3 动作 1 明示）：那份配置里的 server/proxy 段绑死了
 *     8082/8000 端口与 5175 strictPort，插件链（unplugin-auto-import / unplugin-vue-components）
 *     还会去读写 src/auto-imports.d.ts、src/components.d.ts，测试进程里带上是纯风险。
 *     因此这里不加载 unplugin-* 插件链。
 *   - 2026-12 P2-03 修订：加载 `@vitejs/plugin-vue`，只为了让「点击通知 → router.push」
 *     这类交互能被真实挂载验证（用例：tests/p2-03-notification-panel.spec.ts）。
 *     默认环境仍是 node；需要 DOM 的文件自行 `// @vitest-environment happy-dom`。
 *     组件只允许用 SFC 里**显式 import** 的依赖，不依赖 unplugin-auto-import 的全局注入。
 *   - 不配 `globals: true`，也不往 tsconfig 的 types 里塞 `vitest/globals`（卡 §0.4）：
 *     每个用例文件显式 `import { describe, it, expect } from 'vitest'`。
 */
import { fileURLToPath, URL } from 'node:url'
import vue from '@vitejs/plugin-vue'
import { defineConfig } from 'vitest/config'

export default defineConfig({
  plugins: [vue()],
  resolve: {
    // 与 vite.config.ts 同一别名口径（含 beUI 内置库的 @beui）；
    // 手写而非复用，避免把 server/proxy/build 段一起带进来
    alias: {
      '@': fileURLToPath(new URL('./src', import.meta.url)),
      '@beui': fileURLToPath(new URL('./src/react/beui', import.meta.url))
    }
  },
  esbuild: {
    // .tsx 用例（React 区域）按自动运行时编译，与 tsconfig 的 jsx: react-jsx 一致
    jsx: 'automatic'
  },
  test: {
    environment: 'node',
    include: ['tests/**/*.spec.ts', 'tests/**/*.spec.tsx'],
    // 组件测试统一走 reduced-motion：happy-dom 取消 motion 动画会抛 AbortError
    setupFiles: ['tests/setup.ts']
  }
})
