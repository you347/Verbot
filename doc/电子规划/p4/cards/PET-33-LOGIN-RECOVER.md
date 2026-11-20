# PET-33 · 修复：pet 登录态回收 + 守卫尊重 redirect（Alt+Space 不再露登录页）

> 单卡单智能体（小修复，无需并行）。前置：Wave7（PET-29~32）已 verify、**尚未 commit**，不得碰其文件。
> 白名单：`frontend/src/router/index.ts`、`frontend/src/views/Login.vue`、`frontend/tests/pet-login-recover.spec.ts`(新)。
> 禁令：不 commit/push/stash/checkout/reset/clean；不重启/kill/起真壳/重建；不 mock/伪造真壳数据；不碰白名单外（尤其 PetWindow.vue / VoiceAvatar.vue / motionClips.ts / useMotionPlayer.ts）；不新增后端 API / invoke 命令；不新增 LLM；不读取或回显 .env / token 值（只判断有无）。

## 背景（根因，主控真壳取证）
- 现象：Alt+Space 唤起的不是桌宠而是整页登录 UI，被误认为「又开了一个 Verbot 线程」。实为**同一实例**的 pet 窗口：`pet.rs::toggle_pet` 仅 show/hide + emit `pet://visible`，不建窗、不起进程。
- R1 守卫丢 redirect：`router/index.ts:187-190` `to.name==='login' && token → {name:'dashboard'}`，忽略 `query.redirect`；pet webview 带 token 落到 /login 会被塞进主界面 UI 而非 /pet。
- R2 停留不回收：pet 启动加载 /pet 时无 token → `index.ts:184-185` 重定向 `/login?redirect=/pet` 并**停留**；主界面登录写入共享 localStorage（`verbot_token`）后，pet webview 无任何触发重新评估；Alt+Space 仅 show 不导航 → 露出登录页。
- R3 观感：360×520 透明 pet 窗里渲染主登录整页（tabs/表单），看起来像第二个应用。
- 既有可复用（不要重造）：`Login.vue::redirect_after_auth`(:159-161) 已尊重 redirect；`api/request.ts` 导出 `AUTH_TOKEN_KEY='verbot_token'` 与 `getToken()`；`Login.vue` 已有 `onMounted`(:375) / `onBeforeUnmount`(:397) 清理钩子。

## 动作（冻结契约）
1. **F1 守卫尊重 redirect**：`index.ts:187-190` 改为读 `to.query.redirect`；仅当 `typeof==='string' && startsWith('/') && !startsWith('//')` 时返回该 path，否则 `{name:'dashboard'}`。`requiresAuth` 分支(:184-185)逐字不动。同步给 `redirect_after_auth` 补 `'//'`-reject（纵深防御，非活漏洞）。
2. **F2 pet 登录态自动回收**（Login.vue）：
   a. `onMounted` 增：`if (getToken()) void redirect_after_auth()`。
   b. `pet://visible` 快路径：仅 Tauri 环境（`'__TAURI_INTERNALS__' in window` 判定或 try/catch）`listen('pet://visible')`；`payload.visible===true && getToken()` → `redirect_after_auth()`；`onBeforeUnmount` unlisten。
   c. pet-only 安全网轮询：`is_pet && !token` 时 `setInterval` 1000ms 重查 `getToken()`，命中 → `redirect_after_auth()` 并 `clearInterval`；`onBeforeUnmount` 必清（无孤儿 timer）。**非 pet 不启轮询**。
   d. 跳转一律复用 `redirect_after_auth`，不另写跳转逻辑。
3. **F3 pet 未登录轻量提示**：setup 内安全判定 `is_pet`（Tauri `getCurrentWindow().label==='pet'`，try/catch；浏览器恒 false）。`is_pet && !token` 时模板渲染**紧凑提示卡**（深色实底、居中、小尺寸：图标 + 「请先在主界面登录」 + 「登录后此处自动显示悬浮助手」），**不渲染**主登录 tabs/表单；token 出现经 F2 自动跳 /pet。非 pet 渲染原整页登录，逐字不改。提示卡样式自包含 scoped、透明窗上可读（实底 surface + 边框），不引入新依赖。
4. **F4 不回归**：主登录三法 / 注册 / 找回 / 设备码 / ripple / toast / countdown 全不动；既有 191 测试绿；`vue-tsc --noEmit` clean。
5. **源码门禁** `tests/pet-login-recover.spec.ts`（readFileSync + regex，**不 import .vue**）：
   - 守卫 login+token 分支读 `query.redirect`、含 `'//'`-reject、fallback dashboard；requiresAuth 分支仍在；
   - Login `onMounted` 含 `getToken()` → `redirect_after_auth`；
   - `pet://visible` listen + unlisten 且受 Tauri 存在性 guarding；
   - pet-only 1000ms 轮询存在且 `onBeforeUnmount` clearInterval；
   - `is_pet` 判定 `label==='pet'` 且 try/catch；紧凑提示分支与整页登录互斥（v-if/v-else）；
   - 复用 `redirect_after_auth`（无重复跳转实现）；无新增 invoke 命令名；无物理参数；不 import .vue。

## 验收
- V-1 门禁 + 全量(≥191) + vue-tsc 全绿。
- V-2 真壳冷启动未登录（**主控跑**）：pet 窗显示紧凑提示卡截图，**无**主登录 tabs/表单。
- V-3 真壳主界面登录后：pet webview **不 reload** 自动回 /pet（记录触发源：pet://visible 或轮询）；Alt+Space 唤起角色截图。
- V-4 真壳带 token 导航 `/login?redirect=/pet` → 落 /pet（非 /dashboard）。
- V-5 浏览器直开（无 `__TAURI__`）：/login 整页登录照常、三法可登录、Tauri guarding 不抛错、无轮询孤儿。
- V-6 反复 toggle / 登录登出循环无孤儿 timer / listener。

## 停手
- 需新增后端 API / invoke、需碰 Wave7 文件、需改 Rust、或 visible/轮询触发皆失效 → 停手回报主控，勿自扩。
- 「pet 窗内直接放登录表单」不在本卡（F3 明确不做），留未来卡。