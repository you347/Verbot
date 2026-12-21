import { readFileSync } from 'node:fs'
import { resolve } from 'node:path'
import { describe, expect, it } from 'vitest'

/**
 * PET-33 源码门禁：守卫尊重 redirect + pet 登录态回收 + pet 未登录紧凑提示。
 * 不 import .vue（vitest 底座约定），只读源码断言契约落点。
 */
const router_src = readFileSync(resolve(__dirname, '../src/router/index.ts'), 'utf-8')
const login_src = readFileSync(resolve(__dirname, '../src/views/Login.vue'), 'utf-8')

describe('PET-33 F1 · 守卫尊重 redirect（pet 回 /pet 而非被塞主界面）', () => {
  it('login+token 分支读取 to.query.redirect', () => {
    expect(router_src).toMatch(/to\.name === 'login' && token/)
    expect(router_src).toMatch(/const redirect = to\.query\.redirect/)
  })
  it('仅接受同源路径：startsWith(\'/\') 且拒协议相对 \'//\'', () => {
    expect(router_src).toMatch(/redirect\.startsWith\('\/'\)/)
    expect(router_src).toMatch(/!redirect\.startsWith\('\/\/'\)/)
  })
  it('无合法 redirect 时 fallback dashboard', () => {
    expect(router_src).toMatch(/return \{ name: 'dashboard' \}/)
  })
  it('requiresAuth 未登录重定向分支不回归', () => {
    expect(router_src).toMatch(/requiresAuth && !token/)
    expect(router_src).toMatch(/return \{ name: 'login', query: \{ redirect: to\.fullPath \} \}/)
  })
  it('redirect_after_auth 同样拒 \'//\'（纵深防御）', () => {
    expect(login_src).toMatch(/redirect\.startsWith\('\/'\) && !redirect\.startsWith\('\/\/'\)/)
  })
})

describe('PET-33 F2 · pet 登录态自动回收（不 reload）', () => {
  it('登录态取自 auth store（HttpOnly Cookie 会话），不读 localStorage token', () => {
    expect(login_src).toMatch(/import \{ useAuthStore \} from '@\/stores\/auth'/)
    expect(login_src).toMatch(/const token_present = computed\(\(\) => auth\.isAuthenticated\)/)
    expect(login_src).not.toMatch(/getToken|verbot_token/)
  })
  it('onMounted 已登录直接回收', () => {
    expect(login_src).toMatch(/onMounted\(\(\) => \{[\s\S]*?recover_if_authed\(\)/)
  })
  it('pet-only 1000ms 安全网轮询存在（Cookie 轻量探测）', () => {
    expect(login_src).toMatch(/setInterval\(\(\) => \{\s*void recover_if_authed\(\)\s*\}, 1000\)/)
    expect(login_src).toMatch(/is_pet\.value && !token_present\.value/)
    expect(login_src).toMatch(/auth\.checkSession\(\)/)
  })
  it('pet://visible 快路径经 api/tauri 桥接（#3：发布版关闭 withGlobalTauri 后仍可用）', () => {
    expect(login_src).toMatch(
      /import \{ is_tauri_runtime, tauri_current_window_label, tauri_listen \} from '@\/api\/tauri'/
    )
    expect(login_src).toMatch(/if \(is_tauri_runtime\(\)\) \{[\s\S]*?tauri_listen\('pet:\/\/visible'/)
    expect(login_src).toMatch(/p && p\.visible/)
    expect(login_src).not.toMatch(/__TAURI__/)
  })
  it('跳转复用 redirect_after_auth，不另写跳转逻辑', () => {
    expect(login_src).toMatch(/async function recover_if_authed\(\): Promise<void> \{[\s\S]*?void redirect_after_auth\(\)/)
  })
  it('onBeforeUnmount 清轮询 + unlisten（无孤儿 timer/listener）', () => {
    expect(login_src).toMatch(/onBeforeUnmount\(\(\) => \{[\s\S]*?recover_alive = false[\s\S]*?stop_recover_watch\(\)/)
    expect(login_src).toMatch(/function stop_recover_watch\(\): void \{[\s\S]*?clearInterval\(recover_timer\)[\s\S]*?unlisten_visible\(\)/)
  })
  it('listen 异步 resolve 晚于 unmount 时立即 unlisten（防泄漏）', () => {
    expect(login_src).toMatch(/if \(!recover_alive\) \{\s*un\(\)\s*return\s*\}/)
  })
})

describe('PET-33 F3 · pet 未登录紧凑提示（不渲染整页登录 UI）', () => {
  it('is_pet 安全判定 label===\'pet\' 且 try/catch（浏览器恒 false）', () => {
    expect(login_src).toMatch(
      /try \{\s*is_pet\.value = tauri_current_window_label\(\) === 'pet'\s*\} catch \{\s*is_pet\.value = false\s*\}/
    )
  })
  it('pet_locked = is_pet && !token_present', () => {
    expect(login_src).toMatch(/const pet_locked = computed\(\(\) => is_pet\.value && !token_present\.value\)/)
  })
  it('整页登录 UI 受 v-if="!pet_locked" 门控，紧凑卡 v-else 互斥', () => {
    expect(login_src).toMatch(/<template v-if="!pet_locked">/)
    expect(login_src).toMatch(/<div v-else class="pet-gate"/)
  })
  it('紧凑卡文案到位（主界面登录 / 自动显示悬浮助手）', () => {
    expect(login_src).toContain('请先在主界面登录')
    expect(login_src).toContain('登录后此处自动显示悬浮助手')
  })
  it('非 pet 整页登录不回归（tabs / 三法 / 设备码仍在）', () => {
    expect(login_src).toMatch(/class="lp-tabs"/)
    expect(login_src).toMatch(/handle_login/)
    expect(login_src).toMatch(/pollDeviceToken/)
  })
})

describe('PET-33 边界 · 不扩scope / 不造 API / 不碰物理', () => {
  it('Login 不新增 invoke 命令（不造后端 API）', () => {
    expect(login_src).not.toMatch(/invoke\(/)
  })
  it('不引入物理输出参数', () => {
    expect(login_src).not.toMatch(/Param(6|5|7|33|34|35|81|82|83|84)\b/)
    expect(router_src).not.toMatch(/Param(6|5|7|33|34|35|81|82|83|84)\b/)
  })
  it('紧凑卡样式取全局令牌（不自成一套颜色）', () => {
    expect(login_src).toMatch(/\.pet-gate__title \{[\s\S]*?var\(--surface\)[\s\S]*?var\(--border\)/)
  })
})