/**
 * 本文件用途：Vue / React 边界机器门禁（2026-12）。
 * 规则：页面 / 布局 / 表单 / 认证一律 Vue；React 仅作为既有 beUI 视觉 / 聊天渲染岛的过渡例外，
 *       新增功能不得引入新的 ReactIsland 宿主或路由级 createReactPage 页面。
 * 做法：
 *   1. 扫描 src 下全部 .vue，出现 ReactIsland 引用（import / 动态 import / 模板标签）必须命中白名单；
 *   2. 白名单不得有重复或失效项；
 *   3. createReactPage 只允许 src/router/index.ts 维持现有 3 个路由级调用；
 *   4. 登录 / 认证路径（Login.vue + components/auth/*）保持纯 Vue，不出现任何 React 依赖。
 */
import { readdirSync, readFileSync, statSync } from 'node:fs'
import { join, relative, resolve } from 'node:path'
import { describe, expect, it } from 'vitest'

const FRONTEND_ROOT = resolve(__dirname, '..')
const SRC_ROOT = resolve(FRONTEND_ROOT, 'src')
const ROUTER_REL = 'router/index.ts'
const ISLAND_SELF_REL = 'components/react/ReactIsland.vue'
const REACT_PAGE_HOST_REL = 'react/host/createReactPage.ts'

/**
 * 当前仍允许挂 ReactIsland 的 Vue 宿主白名单。
 * 原 38 个消费者（不含 ReactIsland.vue 自身），5 个认证宿主迁回纯 Vue 后剩 33 个。
 * 只减不增：新增功能一律 Vue；确属迁移例外需先做设计评审，再同步本表与 DESIGN.md。
 */
const REACT_ISLAND_WHITELIST = [
  'components/ToolPermissionDialog.vue',
  'components/beui/BeUIContextMeter.vue',
  'components/beui/BeUIFileCode.vue',
  'components/beui/BeUIFileDiff.vue',
  'components/beui/BeUITodoList.vue',
  'components/beui/BrowserZoneHost.vue',
  'components/beui/SideChatZoneHost.vue',
  'components/effects/AgentAvatar.vue',
  'components/effects/BeamCard.vue',
  'components/effects/GeneratedImageFx.vue',
  'components/effects/GooeyDock.vue',
  'components/effects/MetalBadgeFx.vue',
  'components/effects/MetalSendButton.vue',
  'components/effects/OrbThinking.vue',
  'components/effects/VoiceComposerGlow.vue',
  'components/shell/ProjectSearchHost.vue',
  'components/ui/ExpandingCtaHost.vue',
  'components/ui/HoldActionHost.vue',
  'components/ui/SlideActionHost.vue',
  'components/ui/SwitchHost.vue',
  'components/workbench/ChatTurnRailHost.vue',
  'components/workbench/ClarifySheetHost.vue',
  'components/workbench/ClarifySkipConfirmHost.vue',
  'components/workbench/ContextRangeSliderHost.vue',
  'components/workbench/InlineToolApproval.vue',
  'components/workbench/InsightsZoneHost.vue',
  'components/workbench/MessageContentHost.vue',
  'components/workbench/MessageMetaHost.vue',
  'components/workbench/ModelArcPickerHost.vue',
  'components/workbench/TaskFailureNoticeHost.vue',
  'components/workbench/ThinkingLevelSliderHost.vue',
  'components/workbench/WorkspaceZoneHost.vue',
  'views/BeUIGallery.vue'
]

function walk(dir: string, predicate: (file: string) => boolean, out: string[] = []): string[] {
  for (const name of readdirSync(dir)) {
    const full = join(dir, name)
    if (statSync(full).isDirectory()) walk(full, predicate, out)
    else if (predicate(full)) out.push(full)
  }
  return out
}

const to_posix = (p: string): string => p.split('\\').join('/')
const to_src_rel = (p: string): string => to_posix(relative(SRC_ROOT, p))
const read_src = (rel: string): string => readFileSync(join(SRC_ROOT, rel), 'utf8')

/** 与白名单同一口径：源码里出现 import / 动态 import / 模板标签即视为挂载 */
const REACT_ISLAND_USE = new RegExp(
  [
    String.raw`from\s+['"][^'"]*ReactIsland(?:\.vue)?['"]`,
    String.raw`import\s*\(\s*['"][^'"]*ReactIsland(?:\.vue)?['"]\s*\)`,
    String.raw`<\s*ReactIsland\b`
  ].join('|')
)

const vue_files = walk(SRC_ROOT, (file) => file.endsWith('.vue')).map(to_src_rel).sort()
const island_users = vue_files
  .filter((rel) => rel !== ISLAND_SELF_REL)
  .filter((rel) => REACT_ISLAND_USE.test(read_src(rel)))

describe('Vue / React 边界：ReactIsland 白名单', () => {
  it('新增 Vue 文件不得引入 ReactIsland（页面 / 布局 / 表单 / 认证一律 Vue）', () => {
    const unexpected = island_users.filter((rel) => !REACT_ISLAND_WHITELIST.includes(rel))
    expect(
      unexpected,
      `发现白名单之外的 ReactIsland 宿主：${unexpected.join(', ')}。` +
        '页面 / 布局 / 表单 / 认证一律 Vue；React 仅作既有 beUI 视觉 / 聊天渲染岛的过渡例外。' +
        '确属迁移例外须先做设计评审，再更新 frontend/tests/react-boundary.spec.ts 白名单与 DESIGN.md。'
    ).toEqual([])
  })

  it('白名单保持最新且无重复（失效项需移除）', () => {
    const duplicates = REACT_ISLAND_WHITELIST.filter(
      (rel, index) => REACT_ISLAND_WHITELIST.indexOf(rel) !== index
    )
    const stale = REACT_ISLAND_WHITELIST.filter((rel) => !island_users.includes(rel))
    expect(duplicates, `白名单存在重复项：${duplicates.join(', ')}`).toEqual([])
    expect(stale, `白名单存在失效项（文件已删除或不再使用 ReactIsland）：${stale.join(', ')}`).toEqual([])
  })

  it('登录 / 认证路径保持纯 Vue（不加载任何 React 岛或 React 依赖）', () => {
    const auth_files = vue_files.filter(
      (rel) => rel === 'views/Login.vue' || rel.startsWith('components/auth/')
    )
    expect(auth_files).toEqual(
      expect.arrayContaining([
        'views/Login.vue',
        'components/auth/AuthFieldHost.vue',
        'components/auth/AuthSubmitHost.vue',
        'components/auth/AuthTitleHost.vue',
        'components/auth/BirthdayPickerHost.vue',
        'components/auth/LoginHeroHost.vue'
      ])
    )

    const react_import = /(?:from\s+|import\s*\(\s*)['"](?:react(?:-dom)?|@\/react\/[^'"]*|@beui\/[^'"]*)['"]/
    for (const rel of auth_files) {
      const source = read_src(rel)
      expect(source, `${rel} 不应再引用 ReactIsland`).not.toMatch(/ReactIsland/)
      expect(source, `${rel} 不应再引用 createReactPage`).not.toMatch(/createReactPage/)
      expect(source, `${rel} 不应直接加载 React / beUI`).not.toMatch(react_import)
    }

    const auth_ts = walk(join(SRC_ROOT, 'components', 'auth'), (file) => file.endsWith('.ts')).map(
      to_src_rel
    )
    for (const rel of auth_ts) {
      expect(read_src(rel), `${rel} 不应依赖 React`).not.toMatch(react_import)
    }
  })
})

describe('Vue / React 边界：路由级 React 页面', () => {
  it('createReactPage 只允许 router/index.ts 维持现有 3 个调用', () => {
    const code_files = walk(SRC_ROOT, (file) => /\.(?:ts|tsx|vue)$/.test(file))
      .map(to_src_rel)
      .filter((rel) => rel !== REACT_PAGE_HOST_REL)

    const unexpected_files = code_files.filter((rel) => {
      if (rel === ROUTER_REL) return false
      return read_src(rel).includes('createReactPage')
    })
    expect(
      unexpected_files,
      `createReactPage 仅允许在 ${ROUTER_REL} 使用，禁止新增 React 页面：${unexpected_files.join(', ')}`
    ).toEqual([])

    const router_source = read_src(ROUTER_REL)
    const calls = router_source.match(/\.createReactPage\s*\(/g) ?? []
    expect(
      calls.length,
      `新增路由级 React 页面被禁止：${ROUTER_REL} 的 .createReactPage( 调用应从 3 个保持不增，当前 ${calls.length} 个。` +
        '页面 / 布局 / 表单 / 认证一律 Vue，React 仅保留既有 beUI 视觉 / 聊天渲染岛过渡例外。'
    ).toBe(3)
  })
})
