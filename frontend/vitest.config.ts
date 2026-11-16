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
 *     因此这里不加载 `@vitejs/plugin-vue`：**测试不得 import 任何 `.vue`**（卡 §3 动作 5 的「不做」）。
 *   - 不配 `globals: true`，也不往 tsconfig 的 types 里塞 `vitest/globals`（卡 §0.4）：
 *     每个用例文件显式 `import { describe, it, expect } from 'vitest'`。
 */
import { fileURLToPath, URL } from 'node:url'
import { defineConfig } from 'vitest/config'

export default defineConfig({
  resolve: {
    // 与 vite.config.ts:31-35 同一别名；手写而非复用，避免把 server/proxy/build 段一起带进来
    alias: {
      '@': fileURLToPath(new URL('./src', import.meta.url))
    }
  },
  test: {
    environment: 'node',
    include: ['tests/**/*.spec.ts']
  }
})
