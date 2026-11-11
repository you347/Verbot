# PET-3 · 安全区上报与避让：SafeZoneReporter + stores/pet（AG-PET-SAFEZONE）

- 依据：`doc/电子规划/p4/悬浮助手-升级设计.md` §5.2、§5.4、§7、§10
- 仓库：`c:\Users\Lenovo\Desktop\Verbot`
- 可写路径：
  - `frontend/src/composables/useSafeZone.ts`（新建）
  - `frontend/src/composables/useSafeZoneReporter.ts`（新建）
  - `frontend/src/components/shell/SafeZoneReporter.vue`（新建）
  - `frontend/src/stores/pet.ts`（新建）
  - `frontend/src/components/AppLayout.vue`（**仅**挂载 `<SafeZoneReporter />` + 移除 `<VoiceOrb />`）
- 禁止：`desktop/**`、`frontend/src/components/shell/AppSidebar.vue`（**只读，不得改**）、
  `frontend/src/router/index.ts`（PET-2 独占）、`frontend/src/components/workbench/ComposerBar.vue`（PET-4 独占）、
  `frontend/package.json`、`frontend/src/components/VoiceOrb.vue`（**保留文件，只解除引用**）
- 交付物：`doc/电子规划/p4/report/PET-3-报告.md`

## 现状（先核实，别按文档写）

| 文件 | 当前事实 |
|---|---|
| `components/AppLayout.vue` | 227 行 `<div class="shell">`；231–233 行 `<AppSidebar :open="ui.side_open">`；238 行 `scrim`；265–269 `<RouterView>`；**358 行 `<VoiceOrb />`**；32 行 `import VoiceOrb` |
| `components/shell/AppSidebar.vue` | 根元素 328 行 `<aside class="side" :class="{ 'is-open': open }">`，根类名 **`.side`** |
| `components/workbench/ComposerBar.vue` | 根类名 **`.composer`**（547 行），`.composer__box` 548、`.composer__bar` 631 |
| `stores/ui.ts` | 已有 `side_open` 布尔（`AppLayout` 直接绑） |
| Tauri 侧 | 六个命令按设计 §5.2 由 PET-1 提供；**本卡不改 Rust**，只按契约调用 |

## 动作

1. **`useSafeZone.ts`**：导出 `collectForbidden(): Rect[]`。选择器常量集中一处（`SELECTORS`），逐条：
   | key | 选择器 | 处理 |
   |---|---|---|
   | `sidebar` | `.side.is-open` | 命中才算禁区；未展开**不报** |
   | `composer` | `.composer` | 取 rect 后 **上沿 -24px**（外扩不许小于 0，clamp 到 0） |
   | `titlebar` | 无（固定区域） | 主窗口右上角 **240 × 48** 的常量矩形 |
   | `dialog` | `[role="dialog"]` | 逐个取，全部计入 |
   | `subtitle` | `.tts-subtitle` | 查不到就**跳过**，不猜假矩形 |
   - 全部 `getBoundingClientRect()` 后 clamp 到 `(0,0,innerWidth,innerHeight)`；`w<=0||h<=0` 丢弃；
   - 选择器查不到 → `console.warn` 一次（用 `Set` 去重，别每帧刷屏）并跳过。
2. **DPI 与坐标**：`Rect` 一律 **CSS 逻辑像素**、相对主窗口客户区左上角（与设计 §5.4 一致）；
   同时把 `window.devicePixelRatio` 作为 `scale` 一起上报，**不要自己换算成物理像素**。
3. **`useSafeZoneReporter.ts`**：导出 `reportNow()` 与自动订阅。触发时机（全部去抖 120ms 后合并一次全量上报）：
   `resize`、`visibilitychange`、路由变化（`router.afterEach`）、`ui.side_open` 变化（`watch`）、
   `matchMedia('(resolution: Ndppx)')` 变化、以及 `MutationObserver` 观察 `document.body` 子树的
   `childList`（捕捉模态框出现/消失，只用来触发，不用来算几何）。
4. **上报体**（字段名逐字对齐 §5.2，不许改名）：
   ```ts
   invoke('pet_report_safe_zones', {
     origin: { x: 0, y: 0 },            // 客户区左上角，本卡固定 0,0
     scale: window.devicePixelRatio,
     viewport: { w: window.innerWidth, h: window.innerHeight },
     forbidden: collectForbidden()
   })
   ```
5. **`stores/pet.ts`**（Pinia，与既有 store 同风格）：
   ```ts
   import type { PetState, Rect } from '@/components/pet/types'   // 唯一定义处（PET-2 所有），不要重复定义
   state: { visible:false, state:'idle' as PetState, text:'', level:0,
            safe_reported_at:0, forbidden_count:0, available:boolean }
   actions: dispatch(state, text?, level?, turn_id?)  // → pet_dispatch
            set_visible(v)                            // → pet_set_visible
            move_to(x, y, duration_ms = 400)          // → pet_move_to
            report_safe_zones(payload)                // → pet_report_safe_zones + 记 safe_reported_at
   ```
   **统一 guard**：`const t = (window as any).__TAURI__; if (!t?.core?.invoke) return` —— 浏览器态静默 no-op，
   `available=false`。**任何 action 都不许 throw**，不许 `alert`。
   > 若 `@/components/pet/types` 尚不存在（PET-2 未落地），按设计 §5.3 / §5.5 **逐字创建该文件**（只放类型，10 行以内），
   > 内容必须与 PET-2 完全一致；两边都创建时保留任一即可，**不得各写一份不同的联合类型**。
6. **`SafeZoneReporter.vue`**：渲染 `<span class="szr" aria-hidden="true" />`（`display:none`），
   `onMounted` 启动、`onBeforeUnmount` 退订（`removeEventListener` + `observer.disconnect()`）。
   全部逻辑在 composable，组件只做生命周期壳——**便于以后挪位置不改逻辑**。
7. **挂载点**：`AppLayout.vue` 的 `.shell` 内、`<RouterView>` **之后**加一行 `<SafeZoneReporter />`。
   **只加这一处**，并补 `import`。
8. **移除页面内浮球**：删除 `AppLayout.vue` 的 `import VoiceOrb from '@/components/VoiceOrb.vue'` 与 358 行
   `<VoiceOrb />`。`components/VoiceOrb.vue` 文件**保留不删**（可能仍被 `/voice` 页或历史代码引用，PET-5 登记）。
9. **极小窗口**：`innerWidth < 640 || innerHeight < 480` 时只上报 `composer` 与 `dialog` 两类，
   避免禁区铺满导致"无合法位"误判。
10. **本卡不做避让计算**：吸附 / 淡出 / 8 个候选锚点全在 Rust（设计 §7.3，PET-1 实现）。
    前端只提供数据，**不要**在这里写"如果在禁区就往左挪 80px"这类逻辑。

## 验收（贴原始输出）

- `npm run type-check` → **0 error**。
- `npm run build` 通过。
- 纯浏览器打开 `http://localhost:5175/dashboard`：控制台**无红字、无 unhandled rejection**（`__TAURI__` 缺失时 no-op）。
- 在 Tauri 内 console 执行 `collectForbidden()`（临时挂 `window.__sz = collectForbidden` 便于验证，验证后删除）
  并贴出：收起侧栏 → 2 条（composer + titlebar）；展开侧栏 → 3 条（多出 `.side`）。
- 打开任一 `role="dialog"` 模态框 → 上报条数 +1（贴 `pet_get_diagnostics().forbidden_count` 前后对比）。
- 窗口缩到 500×400 → 只报 2 类（composer + dialog），贴 console 输出。
- `Grep VoiceOrb` 在 `AppLayout.vue` 中 0 命中；`VoiceOrb.vue` 文件仍在。
- `git status --short` 只出现本卡可写路径。

## 上报

- 若 `.composer` 或 `.side` 选择器在真实 DOM 里取不到（样式作用域改名等）→ **停**，贴出实际 DOM 片段，不要改用猜测的类名。
- 若 `pet_report_safe_zones` 在 PET-1 合并前尚不存在 → 允许先用 `console.info` 打印 payload 完成本卡验收，
  在报告里明确写"命令未联通，几何已验证"，**不得**声称联调通过。
- 若发现必须改 `AppSidebar.vue` 才能拿到几何 → 停，上报（该文件被锁定为只读）。