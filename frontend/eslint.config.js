/**
 * Verbot 前端 ESLint 基线（ESLint 9+ flat config）。
 *
 * 目标：先建立“能阻断真实错误”的基线，不引入格式化/风格类规则：
 *   - JS/TS：@eslint/js + typescript-eslint recommended；
 *   - Vue SFC：eslint-plugin-vue flat/essential（模板正确性）；
 *   - React 岛：react-hooks 的 rules-of-hooks / exhaustive-deps。
 *
 * 说明：
 *   - 自动生成的 src/auto-imports.d.ts、src/components.d.ts 不参与 lint；
 *   - Vue 模板使用 unplugin 自动导入的组件/函数，关闭 no-undef 与
 *     vue/no-undef-components，避免把 Element Plus/自动导入误报为未定义；
 *   - 测试文件允许使用 node 全局（readFileSync/path 等）。
 */
import js from '@eslint/js'
import pluginVue from 'eslint-plugin-vue'
import reactHooks from 'eslint-plugin-react-hooks'
import globals from 'globals'
import tseslint from 'typescript-eslint'

const tsFiles = ['**/*.ts', '**/*.tsx']

export default tseslint.config(
  {
    ignores: [
      'dist/**',
      'node_modules/**',
      'coverage/**',
      'public/**',
      'src/auto-imports.d.ts',
      'src/components.d.ts',
      // beUI 内置库与 preview 是随组件库同步的第三方/演示代码，不纳入本仓库 lint 基线
      'src/react/beui/**',
      'src/react/beui-host/previews/**',
      'typecheck-*.log'
    ]
  },
  {
    linterOptions: {
      // 允许保留跨版本兼容的 eslint-disable 注释，不把“未命中”当告警
      reportUnusedDisableDirectives: 'off'
    }
  },
  js.configs.recommended,
  ...tseslint.configs.recommended.map((config) => ({ ...config, files: tsFiles })),
  ...pluginVue.configs['flat/essential'],
  {
    files: ['**/*.{ts,tsx,vue}'],
    languageOptions: {
      ecmaVersion: 'latest',
      sourceType: 'module',
      globals: {
        ...globals.browser,
        ...globals.node
      }
    },
    rules: {
      'no-undef': 'off',
      'no-unused-vars': 'off',
      'no-useless-assignment': 'warn',
      'vue/multi-word-component-names': 'off',
      'vue/no-undef-components': 'off'
    }
  },
  {
    files: ['**/*.tsx'],
    plugins: {
      'react-hooks': reactHooks
    },
    rules: {
      'react-hooks/rules-of-hooks': 'error',
      'react-hooks/exhaustive-deps': 'warn'
    }
  },
  {
    files: tsFiles,
    rules: {
      '@typescript-eslint/no-unused-vars': [
        'warn',
        { argsIgnorePattern: '^_', varsIgnorePattern: '^_' }
      ],
      '@typescript-eslint/no-explicit-any': 'off',
      '@typescript-eslint/no-empty-object-type': 'off',
      '@typescript-eslint/no-unused-expressions': 'off'
    }
  },
  {
    files: ['**/*.vue'],
    languageOptions: {
      parserOptions: {
        parser: tseslint.parser
      }
    }
  },
  {
    files: ['tests/**/*.{ts,tsx}', 'scripts/**/*.{js,mjs,ts}', '*.config.{ts,js}'],
    languageOptions: {
      globals: {
        ...globals.node
      }
    }
  }
)
