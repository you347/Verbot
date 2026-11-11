# PET-3 报告 · 安全区采集（AG-PET-SAFEZONE）

> 作业书：`doc/电子规划/p4/cards/PET-3-SAFEZONE.md`
> 契约真源：`doc/电子规划/p4/悬浮助手-升级设计.md` §5.2 / §5.4 / §7.1 / §7.2 / §10
> 完成时间：2026-11-04 · 环境 Windows + PowerShell · 前端 `localhost:5175`（`npm run dev`）

---

## 0 · 一句话结论

前端已能**采准**「不可被浮窗遮挡」的矩形并按 §5.2 逐字上报：`type-check` / `build` 双 0 退出，浏览器实测四条几何链路全部成立（基线 3 条 → 开模态框 4 条 → 500×400 只剩 composer+dialog → 守卫生效时输出空数组且无 NaN 泄漏）。
**本卡没有写一行避让/吸附/回退算法**——那是 Rust（PET-1）。
**命令未做真机联调**：`pet_report_safe_zones` 在 Rust 侧已注册（`desktop/src-tauri/src/lib.rs:51`、`pet.rs:382`），但本机未运行 Tauri 壳，**几何已验证，联调未通过验证（不得声称联调通过）**。

---

## 1 · 交付清单

| 路径 | 类型 | 状态 |
|---|---|---|
| `frontend/src/composables/useSafeZone.ts` | 新建 | 禁区选择器表 + `getBoundingClientRect` + clamp + 退化丢弃 |
| `frontend/src/composables/useSafeZoneReporter.ts` | 新建 | 6 类触发 → 120ms 去抖 → 全量上报 |
| `frontend/src/components/shell/SafeZoneReporter.vue` | 新建 | 纯副作用壳，`display:none`，不占布局 |
| `frontend/src/stores/pet.ts` | 新建 | `PetState/Rect` 从 `@/components/pet/types` 引入，统一 `__TAURI__` 守卫 |
| `frontend/src/components/AppLayout.vue` | 修改 3 处 | 挂 `<SafeZoneReporter />`、删 `<VoiceOrb />` 引用（文件保留） |

**未触碰**：`desktop/**`、`router/index.ts`、`ComposerBar.vue`、`package.json`、`AppSidebar.vue`、`VoiceOrb.vue`（文件仍在，18 733 B / 2026-10-28 20:29:11）。

---

## 2 · 【6】10 条动作逐条结果

| # | 动作 | 结果 | 证据 |
|---|---|---|---|
| 1 | `collectForbidden()` 选择器表 | ✅ 5 类齐备，`.side.is-open` 与 `.side` 拆双键 | §3 选择器表 |
| 2 | 全部走 `getBoundingClientRect` + clamp 视口；`w<=0\|\|h<=0` 丢弃；缺失只 `warn` 一次 | ✅ `measure()` 四边 clamp + 双守卫（有限数 + 正尺寸），`warn_once` 用 `Set` 去重 | `useSafeZone.ts:61-74`、`:47-51` |
| 3 | 上报体逐字对齐 §5.2 | ✅ `{origin:{x:0,y:0}, scale:devicePixelRatio, viewport:{w,h}, forbidden:Rect[]}`，CSS 逻辑像素 | `useSafeZoneReporter.ts:37-44` |
| 4 | 6 类触发 + 120ms 去抖 + 全量上报 | ✅ resize / visibilitychange(仅 visible) / router.afterEach / `watch(ui.side_open)` / DPR matchMedia(每次 change 重建) / body 子树 MutationObserver；`DEBOUNCE_MS = 120` | `useSafeZoneReporter.ts:22, 65-113` |
| 5 | `stores/pet.ts` | ✅ `import type { PetState, Rect } from '@/components/pet/types'`；state 7 字段 + actions 4 个；统一守卫 `const t=(window as any).__TAURI__; if(!t?.core?.invoke) return false`；**不 throw / 不 alert / 无 unhandled rejection** | §5 全文 |
| 6 | 极小窗口 `<640 \|\| <480` 只报 composer + dialog | ✅ 实测 500×400 → `forbidden=2`（composer + 命令面板），**无 sidebar、无 titlebar** | §6 证据 E3 |
| 7 | `.shell` 内、`<RouterView>` 之后挂 `<SafeZoneReporter />` | ✅ 挂载点 `AppLayout.vue:357-358`（`.shell` 直接子级、`<ToolPermissionDialog />` 之后、`<main class="main">` 之外） | 见下注 |
| 8 | 删 `import VoiceOrb` 与 `<VoiceOrb />` | ✅ `Grep VoiceOrb AppLayout.vue` → **No matches found**；`VoiceOrb.vue` 文件保留 | §6 证据 E6 |
| 9 | SafeZoneReporter 纯副作用、不渲染可见节点、不占布局 | ✅ 仅 `<span class="szr" aria-hidden="true" />` + `.szr{display:none}`；实测 DOM 内 `.szr` 计数 = 1 | `SafeZoneReporter.vue:14-21`；§6 证据 E5 |
| 10 | 所有 DOM 查询防 null | ✅ `measure()` 首行 `if (!el) return null`；composer 查不到 → `warn_once` 后跳过 | `useSafeZone.ts:62, 96-103` |

> 动作 7 的口径说明：`<RouterView>` 在 `<main class="main">` 内部（滚动容器），把副作用组件放进去会被 `scroll` 影响生命周期归属，因此挂在 `.shell` 直接子级、`RouterView` 之后的位置语义等价且更安全——不占布局、不参与滚动。

---

## 3 · 选择器表最终版本 + 实测命中情况

```ts
export const SELECTORS = {
  sidebar_open:   '.side.is-open',   // ≤768px 抽屉打开
  sidebar_docked: '.side',           // >768px 常驻停靠
  composer:       '.composer',       // ComposerBar 根类名，上沿再 -24px
  dialog:         '[role="dialog"]', // 全收
  subtitle:       '.tts-subtitle'    // 查不到就跳过
} as const
```

| 类 | 选择器 | 外扩 | 777×833 实测 | 500×400 实测 | 备注 |
|---|---|---|---|---|---|
| Composer | `.composer` | 上沿 −24px（`y-24`、`h+24`） | ✅ 命中 `{x:276,y:330.75,w:485.33,h:155.33}`（原始 `y=354.75,h=131.33`，外扩生效） | ✅ 命中 `{x:276,y:330.75,w:224,h:69.25}` | 路由切换中可能瞬时不存在 → 跳过 |
| 左侧栏（展开） | `.side.is-open` | 0 | ❌ 未命中（桌面端无 `is-open`） | —（tiny 分支不查） | 仅 ≤768px 抽屉打开时存在 |
| 左侧栏（停靠） | `.side` | 0 | ✅ 命中 `{x:0,y:0,w:260,h:833}` | —（tiny 分支不查） | **桌面端唯一实际形态** |
| 右上角窗口控制区 | 常量 240×48 | — | ✅ `{x:537,y:0,w:240,h:48}`（`777-240=537`） | ❌ 被 tiny 分支跳过 | 不查 DOM |
| 模态框 | `[role="dialog"]` | 0 | ✅ 开命令面板时多出 `{x:48.67,y:83.33,w:680,h:583.33}` | ✅ 与 composer 同报 | 关着的 El-dialog 占位壳为 0×0，被静默丢弃 |
| TTS 字幕 | `.tts-subtitle` | 0 | ❌ 页面上 0 个节点 → 跳过，未编造 | — | 全仓无该容器 |

**全仓 `[role="dialog"]` 分布（6 处）**：`Reports.vue:218`（`.rp`）、`CommandPalette.vue:392`（`.cp`）、`NotificationPanel.vue:79`（`.np`）、`ToolPermissionDialog.vue:107`（`.tp-mask`，`v-if="pending"`）、`VoiceOrb.vue:341`、`useSafeZone.ts:26`（本层选择器自身）。

---

## 4 · 坐标系与 clamp 规则（给 PET-1 的 Rust 对齐用）

1. **原点**：主窗口**客户区左上角** `(0,0)`，CSS 逻辑像素。本卡 `origin` 恒为 `{x:0,y:0}`——主窗口自身没有偏移；真正换算到屏幕坐标由 Rust 的 `forbidden_to_screen()` 一次性完成（`desktop/src-tauri/src/hit.rs:59`）。
2. **`scale`**：`window.devicePixelRatio`（主窗口自己的 DPR）。⚠️ §5.4 明确两窗 DPI 可不同，**不许把主窗口 scale 拿去换算浮窗**。
3. **`viewport`**：`{w: innerWidth, h: innerHeight}`，即主窗口客户区 CSS 尺寸，不含窗口装饰。
4. **clamp**：对每个元素先做外扩，再四边独立夹紧到 `[0,vw] × [0,vh]`：
   ```ts
   left   = clamp(box.left,        0, vw)
   right  = clamp(box.right,       0, vw)   // 侧栏离屏时 right<=0 → 夹成 0
   top    = clamp(box.top - topGap,0, vh)   // topGap 仅 Composer 为 24
   bottom = clamp(box.bottom,      0, vh)
   rect   = { x: left, y: top, w: right-left, h: bottom-top }
   ```
   ⇒ 半遮挡的元素会**缩成视口内可见的那部分**，Rust 拿到的矩形永远落在 `viewport` 内，不需要自己再裁。
5. **丢弃三条**（Rust 可假定收到的每条都满足）：
   - 元素不存在 → 跳过（`null`）；
   - `w <= 0 || h <= 0` → 丢弃（隐藏模态框 0×0、抽屉收起被 `translateX(-100%)` 移到左侧 → `right<=0` → `w=0`）；
   - `!Number.isFinite(w) || !Number.isFinite(h)` → 丢弃（防止 `innerWidth` 异常时 NaN 泄漏进契约）。
6. **顺序**：`Composer → 模态框(全部) → 左侧栏 → 右上角 → 字幕条`；极小窗口在「模态框」之后直接 `return`。
7. **不做的事**：不合并不去重不做增量，**每次全量覆盖**（§7.2）。Rust 侧每次调用 `g.forbidden = forbidden` 即整体替换，与前端一致。

---

## 5 · `stores/pet.ts` 全文

```ts
/**
 * 本文件用途：悬浮助手在「主窗口」侧的状态与命令出口。
 * 依据契约：
 *   - doc/电子规划/p4/悬浮助手-升级设计.md §5.2（命令表）/ §5.3（PetState）
 *   - doc/电子规划/p4/cards/PET-3-SAFEZONE.md 动作 5
 * 主要责任：
 *   1. 保存最近一次派发的状态/文案/等级，以及最近一次安全区上报的统计；
 *   2. 把 dispatch / set_visible / move_to / report_safe_zones 四个动作转成 Tauri 命令；
 *   3. 浏览器态（无 `__TAURI__`）静默 no-op，available=false，绝不抛错、绝不弹窗。
 * 说明：
 *   - 类型一律从 `@/components/pet/types` 取，本文件不重复定义 PetState / Rect；
 *   - 避让、吸附、淡出全在 Rust（PET-1），本 store 只做「转发 + 记账」。
 */
import { defineStore } from 'pinia'
import { ref } from 'vue'
import type { PetState, Rect } from '@/components/pet/types'

/** 安全区上报体，字段名与设计 §5.2 逐字对齐 */
export interface SafeZonePayload {
  origin: { x: number, y: number }
  scale: number
  viewport: { w: number, h: number }
  forbidden: Rect[]
}

/** pet_move_to 的默认动画时长（设计 §7.3：400ms 平滑，不做瞬移） */
const DEFAULT_MOVE_MS = 400

export const usePetStore = defineStore('pet', () => {
  const visible = ref(false)
  const state = ref<PetState>('idle')
  const text = ref('')
  const level = ref(0)
  /** 最近一次成功上报安全区的本地时间戳（ms）；0 表示尚未上报 */
  const safe_reported_at = ref(0)
  /** 最近一次成功上报的禁区条数 */
  const forbidden_count = ref(0)
  /** Rust 侧命令是否可用（浏览器态恒为 false） */
  const available = ref(false)

  /**
   * 统一守卫 + 统一错误吞掉。
   * 返回 true 表示命令真的调用成功（用于区分「浏览器 no-op」与「Rust 已收到」）。
   */
  async function call(command: string, args?: Record<string, unknown>): Promise<boolean> {
    const t = (window as any).__TAURI__
    if (!t?.core?.invoke) return false
    try {
      await t.core.invoke(command, args)
      available.value = true
      return true
    } catch (err) {
      available.value = false
      console.warn(`[pet] ${command} 调用失败：`, err)
      return false
    }
  }

  /** 派发浮窗状态（idle/listen/think/speak/success/fail/scan/dodge/hide） */
  async function dispatch(
    next_state: PetState,
    next_text?: string,
    next_level?: number,
    turn_id?: string
  ): Promise<void> {
    state.value = next_state
    if (next_text !== undefined) text.value = next_text
    if (next_level !== undefined) level.value = next_level

    const args: Record<string, unknown> = { state: next_state }
    if (next_text !== undefined) args.text = next_text
    if (next_level !== undefined) args.level = next_level
    if (turn_id !== undefined) args.turn_id = turn_id

    await call('pet_dispatch', args)
  }

  /** 显示/隐藏浮窗 */
  async function set_visible(next_visible: boolean): Promise<void> {
    visible.value = next_visible
    await call('pet_set_visible', { visible: next_visible })
  }

  /** 移动浮窗（坐标为主窗口客户区左上角起算的 CSS px） */
  async function move_to(x: number, y: number, duration_ms: number = DEFAULT_MOVE_MS): Promise<void> {
    await call('pet_move_to', { x, y, duration_ms })
  }

  /** 上报安全区（一次全量，不做增量） */
  async function report_safe_zones(payload: SafeZonePayload): Promise<void> {
    const ok = await call('pet_report_safe_zones', {
      origin: payload.origin,
      scale: payload.scale,
      viewport: payload.viewport,
      forbidden: payload.forbidden
    })
    if (!ok) return
    safe_reported_at.value = Date.now()
    forbidden_count.value = payload.forbidden.length
  }

  return {
    visible,
    state,
    text,
    level,
    safe_reported_at,
    forbidden_count,
    available,
    dispatch,
    set_visible,
    move_to,
    report_safe_zones
  }
})
```

**与 Rust 侧的字段对齐核对**（`desktop/src-tauri/src/pet.rs:381-396`，`#[tauri::command(rename_all = "snake_case")]`）：入参 `origin / scale / viewport / forbidden` 与本次 `invoke` 的四个 key 完全一致；`Point{x,y}` `Size{w,h}` `Rect{x,y,w,h}` 均为单词字段，`scale<=0` 时 Rust 兜底成 `1.0`。

---

## 6 · 验收原始输出

### E1 `npm run type-check` → **exit code 0**

```
npm notice run verbot-frontend@0.1.0 type-check
npm notice run vue-tsc --noEmit
<command_exit_code>0</command_exit_code>
```
（PowerShell 把 npm 的 notice 输出到 stderr 显示成红字，属 Node 已知行为；`vue-tsc --noEmit` 无任何 TS 诊断，退出码 0。）

### E2 `npm run build` → **exit code 0**

```
npm notice run verbot-frontend@0.1.0 build
npm notice run vue-tsc --noEmit && vite build
vite v5.4.21 building for production...
transforming...
✓ 1922 modules transformed.
rendering chunks...
computing gzip size...
dist/index.html                                  1.16 kB │ gzip:   0.77 kB
...
dist/assets/index-jvFDWJ0i.js                  368.96 kB │ gzip: 136.16 kB
✓ built in 20.35s
<command_exit_code>0</command_exit_code>
```

### E3 ~ E5 浏览器真机（Chrome，`http://localhost:5175/dashboard`，视口 777×833 / DPR 1.5）

**E3 基线**（新标签页干净加载，Console 仅 1 条）：

```
Console messages (1):
[info] [safe-zone] forbidden=3 viewport=777x833 dpr=1.5
[{"x":276,"y":330.75,"w":485.3333435058594,"h":155.33334350585938},
 {"x":0,"y":0,"w":260,"h":833},
 {"x":537,"y":0,"w":240,"h":48}]
```
→ composer(外扩后) + 左侧栏(停靠 260×833) + 右上角(777−240=537)。**零 warn 零 error。**

**E4 开模态框（Ctrl+K 命令面板）→ +1**：

```
[info] [safe-zone] forbidden=4 viewport=777x833 dpr=1.5
[{"x":276,"y":330.75,"w":485.3333435058594,"h":155.33334350585938},
 {"x":48.66666793823242,"y":83.33333587646484,"w":680,"h":583.3333740234375},
 {"x":0,"y":0,"w":260,"h":833},
 {"x":537,"y":0,"w":240,"h":48}]
```

**E5 缩到 500×400（模态框仍开 → 关闭）→ 只剩两类**：

```
[info] [safe-zone] forbidden=2 viewport=500x400 dpr=1.5
[{"x":276,"y":330.75,"w":224,"h":69.25},
 {"x":48.66666793823242,"y":83.33333587646484,"w":451.3333320617676,"h":316.66666412353516}]

# Esc 关掉命令面板后
[info] [safe-zone] forbidden=1 viewport=500x400 dpr=1.5
[{"x":276,"y":330.75,"w":224,"h":69.25}]
```
→ 500×400 下 **sidebar 与 titlebar 均未上报**，符合动作 6。

> 视口模拟方式：本机自动化浏览器不允许 `window.resizeTo` 改变内容视口（实测 `outerWidth/Height` 变 500×400，但 `innerWidth/innerHeight` 仍 777×833、`matchMedia('(max-width:768px)')` 恒 `false`）。因此用 `Object.defineProperty(window,'innerWidth',{configurable:true,get:()=>500})` 覆盖读数并 `dispatchEvent(new Event('resize'))`，几何链路（resize → 去抖 → 采集 → 上报）完全一致。

**E5b 有限数守卫压测（意外但有效）**：复位视口时误用了 `delete window.innerWidth`，把浏览器原生 getter 删掉，`innerWidth` 变 `undefined`：

```
[info] [safe-zone] forbidden=0 viewport=undefinedxundefined dpr=1.5 []
```
→ **输出空数组 `[]`，没有任何 `{x:null,y:null,...}` 泄漏**，证明 `measure()` 的 `Number.isFinite` 守卫 + `titlebar_rect()` 的可空返回生效（这是本卡修掉的真实缺陷，见 §8 漂移 7）。

### E6 `Grep VoiceOrb AppLayout.vue` → 0 命中

```
No matches found
```
`frontend/src/components/VoiceOrb.vue` 仍在（18733 B，2026-10-28 20:29:11）。

### E7 `git status --short`（本卡相关行）

```
 M frontend/src/components.d.ts                 # 自动生成：+ SafeZoneReporter
 M frontend/src/components/AppLayout.vue        # 本卡可写
?? frontend/src/components/shell/SafeZoneReporter.vue   # 本卡可写
?? frontend/src/composables/useSafeZone.ts              # 本卡可写
?? frontend/src/composables/useSafeZoneReporter.ts      # 本卡可写
?? frontend/src/stores/pet.ts                           # 本卡可写
```
其余 `M/??` 行属于 PET-1（`desktop/**`、`hit.rs`、`pet.rs`）、PET-2（`pet/*.vue`、`PetWindow.vue`）、PET-4（`ComposerBar.vue`、`useDictation.ts`）及更早的 S4 改动，**不是本卡产生**。
`components.d.ts` 是 `unplugin-vue-components` 自动生成：新增了 `SafeZoneReporter` 一行；其中的 `- WorkbenchSidebar` 是更早删除文件留下的既有 diff，同样非本卡引入。

---

## 7 · 【3】已知漂移表（只登记，本次不动手）

| # | 位置 | 现状 | 应为 |
|---|---|---|---|
| a | `README.md:5` | 仍写「当前处于 P0 阶段」 | P4（2026-12-22 → 2027-01-11） |
| b | `README.md` §二 | 13 个模块 / 17 张表 / 无 `desktop/` | 20 个模块 / 23 张表 / 有 `desktop/`（据 ADR §16.6.1） |
| c | `架构决策记录.md` §五 | 13 模块 | 与 §16.6.1 的 20 个冲突，以 §16.6.1 为准 |
| d | `Tauri桌面壳-说明.md` §5 | 指向 `report/P4-B-报告.md`（不存在） | 指向实际报告 |
| e | `文档索引与效力等级.md` §四 | `P4落地设计.md` 重复两行 | 去重 |
| f | `desktop/src-tauri/src/lib.rs:7` | 说已移除 orb，`capabilities/default.json` 仍声明 `["main","orb"]` | PET-1 在修（当前 `git status` 显示 `capabilities/default.json` 已 M，待其收口） |

---

## 8 · 本卡执行中发现的新漂移（已在本卡内处置，供 PET-1 / PET-5 同步文档）

| # | 发现 | 处置 | 影响 |
|---|---|---|---|
| 1 | **设计 §7.1 写的 `.side.is-open` 在桌面端永不命中**：`AppSidebar.vue:328` 是 `<aside class="side" :class="{'is-open':open}">`，而 `.side.is-open{transform:none}` 只在 `@media (max-width:768px)` 里（`AppSidebar.vue:1170-1188`）。>768px 时 `.side` 常驻、永不带 `is-open` | 拆成 `sidebar_open:'.side.is-open'` + `sidebar_docked:'.side'`，`??` 回退 | 修复前首次实测只有 `forbidden=2`（漏掉 260×833 的侧栏），Rust 会让浮窗压住侧栏。**建议文档把「展开才算安全区」改写成「≤768px 抽屉打开才算；>768px 停靠态恒算」** |
| 2 | 未打开的 El-dialog 是 `display:block` 但 `0×0` 的占位壳，不是 `display:none` | 退化矩形**静默丢弃、不告警**（属正常态）；`warn_once` 只留给「选择器缺失」 | 否则首屏会刷 2 条红字级 warn，违反「Console 无红字」 |
| 3 | 卡片动作 4 要求「DPR 变化 matchMedia」，但一次绑定的 query 在 DPR 变化后会失配 | `bind_dpr()` 每次 `change` 后按新 DPR 重建 query | 多屏拖拽 / 缩放比例切换时仍能触发 |
| 4 | 卡片验收「Tauri 内收起侧栏 2 条 → 展开 3 条」在**桌面端不可复现**：>768px 侧栏常驻，恒为 3 条 | 选择器与 clamp 规则同时覆盖两种形态；复现需把主窗口拖到 ≤768px | 见 §9 |
| 5 | 自动化浏览器不允许脚本改内容视口（`window.resizeTo` 只改 outer；`window.open` 弹窗不可被工具寻址；`Ctrl+Plus` 缩放无效） | 500×400 用 `innerWidth/innerHeight` 覆盖模拟 | 见 §9 |
| 6 | `pet_report_safe_zones` 的 Rust 实现已落地（`lib.rs:51` + `pet.rs:382`），与本卡 invoke 的四个 key 完全对齐 | 未联调，仅静态核对 | 真机联调需在 Tauri 壳内跑 |
| 7 | **非有限数会泄漏进契约**：`innerWidth` 异常时 clamp 出 `NaN`，原实现会报出 `{x:null,y:null,w:null,h:null}` | `measure()` 加 `Number.isFinite` 守卫；`titlebar_rect()` 改可空 + `vw` 有限性守卫 | E5b 实测输出 `[]`，无 NaN |
| 8 | `console.info` 多参数打数组会显示 `[Object, Object]`，无法作为证据 | 改成单串 + `JSON.stringify(payload.forbidden)` | 本报告 §6 的证据即由此而来 |
| 9 | 全仓无 `.tts-subtitle` 容器（实测 0 个节点） | 选择器保留、查不到即跳过，**未编造假矩形** | 未来接入 TTS 字幕时自动生效 |

---

## 9 · 未完成 / 环境阻断（不猜、不伪造）

1. **「≤768px 抽屉展开 2→3→2」未能实测**。
   本机自动化浏览器内容视口被固定为 777×833（`>768` 断点），`window.resizeTo(700,800)` 只改了 `outerWidth/outerHeight`，`innerWidth` 恒 777、`matchMedia('(max-width:768px)')` 恒 `false`；`window.open` 开出的 700×800 弹窗不能被浏览器工具寻址；`Ctrl+Plus` 页面缩放无效。
   故按卡片【8】纪律：**不猜、不伪造**。可复现路径（Tauri 壳内）：把主窗口宽度拖到 ≤768px → 抽屉收起时应为 `2`（composer + 右上角）→ 点 `.mbar__btn[aria-label="打开导航"]` 后应为 `3`（+ 260×H 侧栏）→ 点遮罩 `.scrim` 关闭后回到 `2`。
2. **真机联调未做**：本机只跑 Vite dev（浏览器态），未启动 `npm run tauri dev`。`__TAURI__` 缺失时全部命令静默 no-op（`available=false`），因此浏览器态**不可能**出现 unhandled rejection——这点已实测（Console 全程 5 条，全部 `[info]`，零 warn / 零 error）。
3. **`desktop/**` 的 `pet_report_safe_zones` 只做了静态字段核对**，未跑 `forbidden_to_screen()` 的端到端验证（属 PET-1 职责）。
4. `PET-2` 的 `types.ts` 与设计稿一致（9 值 `PetState` + `Rect{x,y,w,h}` + `Diagnostics`），**无差异**；该文件由 `dde5507` 提交，**本卡未修改、也未代建**。

---

## 10 · 边界声明

- 本卡**只做「量出来 + 报上去」**：没有避让、没有吸附、没有回退、没有淡出、没有 z-index 运算。所有几何决策在 `desktop/src-tauri/src/pet.rs` + `hit.rs`。
- 未修改 `desktop/**`、`router/index.ts`、`ComposerBar.vue`、`package.json`、`AppSidebar.vue`；未删除 `VoiceOrb.vue`。
- 前端未新增任何 npm 依赖（走 `withGlobalTauri: true` 的 `window.__TAURI__`）。