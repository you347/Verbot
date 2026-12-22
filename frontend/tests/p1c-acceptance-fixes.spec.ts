/**
 * P1-C 实机验收阻塞项回归门禁（2026-12-22）：
 *   - 断网时顶部不得继续显示「已同步」；恢复网络自动刷新事件流清降级横幅；
 *   - Plan 模式澄清卡提供「切回执行模式并继续」入口。
 */
import { readFileSync } from 'node:fs'
import { resolve } from 'node:path'
import { describe, expect, it } from 'vitest'

const ROOT = process.cwd()
const read = (p: string) => readFileSync(resolve(ROOT, p), 'utf8')
const CLIENT = read('src/ws/client.ts')
const TOPBAR = read('src/components/workbench/SessionTopBar.vue')
const DASHBOARD = read('src/views/Dashboard.vue')
const CLARIFY = read('src/components/workbench/ClarifyCard.vue')
const CONVERSATION = read('src/components/workbench/ConversationPanel.vue')
const TRACKER = read('src/react/tracker/TaskTrackerZone.tsx')
const CHANGE_MAPPING = read('src/react/chat/changeMapping.ts')
const VOICE_AVATAR = read('src/components/VoiceAvatar.vue')
const ROUTER = read('src/router/index.ts')
const PROJECT_FORM = read('src/components/shell/ProjectFormDialog.vue')
const AGENTS_PAGE = read('src/views/Agents.vue')
const TAURI_LIB = read('../desktop/src-tauri/src/lib.rs')

describe('P1-C 验收修复门禁', () => {
  it('断网：wsSyncState 暴露 browser_offline，监听 offline/online，离线时归零重连', () => {
    expect(CLIENT).toContain('browser_offline: boolean')
    expect(CLIENT).toContain("window.addEventListener('offline'")
    expect(CLIENT).toContain("window.addEventListener('online'")
    expect(CLIENT).toContain('wsSyncState.browser_offline = true')
    expect(CLIENT).toContain('this.clearReconnectTimer()')
  })

  it('顶部同步状态：离线优先显示「离线」，不显示「已同步」', () => {
    const offlineBlock = TOPBAR.indexOf('wsSyncState.browser_offline')
    const syncedBlock = TOPBAR.indexOf("label: '已同步'")
    expect(offlineBlock).toBeGreaterThan(0)
    expect(syncedBlock).toBeGreaterThan(offlineBlock)
    expect(TOPBAR).toContain("label: '离线'")
  })

  it('恢复网络：Dashboard 强制刷新事件流以清除降级横幅', () => {
    expect(DASHBOARD).toContain("window.addEventListener('online', on_network_online)")
    expect(DASHBOARD).toContain("window.removeEventListener('online', on_network_online)")
    expect(DASHBOARD).toContain('event_trace.load(selected_task_id.value, { force: true })')
  })

  it('Plan 模式澄清卡：提供切回执行模式并继续入口（提交带明确切换措辞）', () => {
    expect(CLARIFY).toContain('data-se-clarify-switch-plan')
    expect(CLARIFY).toContain('切回执行模式并继续')
    expect(CLARIFY).toContain('切回执行模式，继续按计划执行')
    expect(CLARIFY).toContain("props.task?.command_mode === 'plan'")
  })
it('终态变更证据竞态：有写步骤时失效缓存重试，避免把 no_write_steps 缓存成无变更', () => {
    expect(CHANGE_MAPPING).toContain('export function invalidate_task_change_overview')
    expect(CONVERSATION).toContain('invalidate_task_change_overview(task_id)')
    expect(CONVERSATION).toContain('has_write_steps')
    expect(CONVERSATION).toContain('office_docx_write')
    expect(CONVERSATION).toContain('const max_attempts = expect_changes ? 4 : 1')
  })

  it('右侧需要关注：已由后续写入修复的中间校验失败不计入未闭环失败', () => {
    expect(TRACKER).toContain('superseded_verification_orders')
    expect(TRACKER).toContain('fixed_by_same_path')
    expect(TRACKER).toContain('attention_failed_count')
    expect(TRACKER).toContain('已修复')
  })

  it('桌宠 Live2D：关闭 PIXI 性能告警门槛并启用 SwiftShader，软件 WebGL 下可加载', () => {
    expect(VOICE_AVATAR).toContain('FAIL_IF_MAJOR_PERFORMANCE_CAVEAT = false')
    expect(TAURI_LIB).toContain('--enable-unsafe-swiftshader')
    expect(TAURI_LIB).toContain('--disable-gpu --disable-gpu-compositing --enable-unsafe-swiftshader')
  })

  it('老用户不再被引导拦住：已有非 inbox 工作区时路由守卫自动补记引导完成', () => {
    expect(ROUTER).toContain('existing_workspace_id')
    expect(ROUTER).toContain('complete_onboarding({ default_permission: \'workspace_write\', project_id: existing_id })')
    expect(ROUTER).toContain('!p.is_inbox && !p.archived')
  })


  it('桌面端选择工作目录走系统原生文件夹选择器（资源管理器），浏览器才回退目录树', () => {
    expect(PROJECT_FORM).toContain("if (is_desktop())")
    expect(PROJECT_FORM).toContain("pick_directory_native('选择文件夹')")
    expect(AGENTS_PAGE).toContain('async function pick_agent_workspace')
    expect(AGENTS_PAGE).toContain("pick_directory_native('选择工作文件夹')")
    expect(AGENTS_PAGE).toContain('@click="pick_agent_workspace"')
  })
})
