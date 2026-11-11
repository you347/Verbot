# PET-2 报告：/pet 路由与浮窗页面层

- 卡片：`doc/电子规划/p4/cards/PET-2-PETWINDOW.md`
- 真源：`doc/电子规划/p4/悬浮助手-升级设计.md` §4.2 / §5.1-5.5 / §8.2-8.3 / §9 / §12
- 环境：Windows + PowerShell；`frontend/` Vue 3 + Vite；dev server `5175`；Java `8082`；Node v24.19.0
- 提交：`dde5507 feat(pet): 新增 PetState/Rect/Diagnostics 类型唯一定义处`（动作 1 的单文件提交）

---

## 一、13 条动作逐条结果

| # | 动作 | 结果 | 落点 / 证据 |
|---|---|---|---|
| 1 | 先建 `components/pet/types.ts`（≤10 行、零运行时代码）并单独提交 | ✅ | 8 行，仅 3 个 `type`/`interface`；提交 `dde5507` |
| 2 | `PetWindow.vue` 根 `.pet-window{position:fixed;inset:0}`，沿用 `:global` 透明兜底，不挂 AppLayout | ✅ | `PetWindow.vue:250-274`；实测 `html/body/#app/.pet-window` 背景均为 `rgba(0,0,0,0)` |
| 3 | 拆 `PetStage` / `SpeechBubble` / `DragHandle` | ✅ | `components/pet/` 三文件；对外统一 `defineExpose({ rect })` |
| 4 | VoiceAvatar 只加 `expression` / `scanning` / `paused` 三个可选 prop，签名冻结 | ✅ | 三个 prop 全有默认值（`neutral` / `false` / `false`）；`zoom: 0.55` 未动 |
| 5 | 9 行 PetState 映射表写在 PetWindow，不改 AvatarState 5 值 | ✅ | `PetWindow.vue:25-35`；实测 speak→speaking、scan→thinking、fail→error+sad |
| 6 | 浮窗 zoom 0.95 由 PetStage 传入 | ✅ | `PetStage.vue:36 const ZOOM = 0.95` → 模板 `:zoom="ZOOM"`；未改 VoiceAvatar 的 `zoom: 0.55` |
| 7 | 命中区：ResizeObserver + rAF ≤10 次/秒、值不变不发、角色收窄 55%/90%/居中、挂载先报 `[]` | ✅ | `PetWindow.vue:97-131`；首次调用实测 `{"regions":[]}`，随后 `[{x:230,y:33,w:563,h:583},{x:8,y:8,w:24,h:24}]` |
| 8 | 只有 24×24 手柄响应 `startDragging()`，抬手后 `pet_move_to` | ✅ | `DragHandle.vue:47-70`；实测手柄 `24×24`，`cursor: grab` |
| 9 | `pet://visible=false` 或 `document.hidden` → 卸载 canvas，只留 portrait.png | ✅ | 实测 `visible:false` 后 `canvas` 消失、`pet-stage__portrait` 去掉 `is-muted`；恢复后 canvas 回来 |
| 10 | 模型 error 或 8s 未 loaded → 停 portrait.png，只 `console.warn` | ✅（代码就位，未实机触发） | `PetStage.vue:52-82`；降级条件 = `.voice-avatar__hint` 出现 或 超 `LOAD_TIMEOUT=8000` |
| 11 | `prefers-reduced-motion` → `paused=true`，只留 200ms 淡入淡出 | ✅（本次修了一个缺口，见 §七） | `PetWindow.vue:76-77,187-189`；`VoiceAvatar.vue:504-515` 改为先 `stop_loop()` 再 `apply_pose()` |
| 12 | 加 `/pet`、删 `/orb`、删 `OrbWindow.vue` | ✅ | `router/index.ts:160-166`；`frontend/` 全量 Grep `OrbWindow` → **No matches found** |
| 13 | 无 Tauri 环境 invoke 走 no-op，页面照常渲染、不报错不 alert | ✅ | `PetWindow.vue:52-61`、`DragHandle.vue:33-41`；浏览器态 console 仅 5 条 `[info]`（PixiJS/Live2D 版本横幅），0 error 0 warn |

---

## 二、`frontend/src/components/pet/types.ts` 最终全文

```ts
export type PetState =
  | 'idle' | 'listen' | 'think' | 'speak' | 'success'
  | 'fail' | 'scan' | 'dodge' | 'hide'
export interface Rect { x: number; y: number; w: number; h: number }
export interface Diagnostics {
  visible: boolean; ignore_cursor: boolean; cursor_local: { x: number; y: number } | null
  hit_regions: Rect[]; forbidden_count: number; last_dispatch: string | null; last_move: { x: number; y: number } | null
}
```

与设计 §5.3 / §5.5 逐字一致（§5.5 的 `Diagnostics` 字段顺序、可空性一致）。零运行时代码、无 import、无注释。

---

## 三、我调用的 invoke 参数形状

### 3.1 `pet_report_hit_regions`（PetWindow.vue）

```ts
invoke('pet_report_hit_regions', { regions: Rect[] })
```

| 字段 | 类型 | 单位 / 口径 |
|---|---|---|
| `regions` | `Rect[]`（`{x,y,w,h}` 全 number） | **CSS 逻辑 px**，相对**浮窗客户区左上角**；`x/y` 为左上角，`w/h` 为宽高；全部 `Math.round` |

- 顺序固定：`[角色, 气泡, 手柄]`，空文字的气泡不进入数组（`SpeechBubble.rect()` 返回 `null`）。
- 挂载首帧先发 `regions: []`（全穿透 = 安全默认）；之后值不变不发（`JSON.stringify` 比对）。
- 实测值可自校验：视口 1023×648，角色区 `w=563 ≈ 1023×0.55`、`h=583 ≈ 648×0.90`、`x=230=(1023-563)/2`、`y=33≈(648-583)/2` —— 全部是 **CSS px**（同一窗口 `devicePixelRatio = 1.5`，若误用物理 px 会是 1534×972 那套数）。

### 3.2 `pet_move_to`（DragHandle.vue）

```ts
invoke('pet_move_to', { x: number, y: number, duration_ms: 0 })
```

| 字段 | 单位 / 口径 | 说明 |
|---|---|---|
| `x`, `y` | **CSS 逻辑 px** | `outerPosition() / scaleFactor()` 后 `Math.round`；原点 = 屏幕左上角（Tauri `outerPosition` 语义） |
| `duration_ms` | ms | 拖拽收尾固定 `0`（瞬移贴合鼠标，不做动画）；`stores/pet.ts` 的默认值是 `400`，两者不冲突 |

⚠ **需 PET-1 对齐**：§5.4 只规定了 `Rect` / `origin` / `viewport` 是 CSS px，**没写 `pet_move_to` 的 x/y 单位**。我按「CSS 逻辑 px、屏幕左上角原点」实现。若 Rust 侧期望物理像素，需要在 PET-1 明确后我改成乘 scale。

### 3.3 我订阅的事件（只读，不发）

| 事件 | payload 我只读这些字段 |
|---|---|
| `pet://state` | `{ state?, text?, level? }`（`turn_id` 忽略） |
| `pet://dodge` | 不读 payload，直接切 `dodge` |
| `pet://visible` | `{ visible: boolean }` |

不调用 `pet_set_visible` / `pet_dispatch`（那是主窗口侧 `stores/pet.ts` 的职责，属 PET-3）。

---

## 四、验收原始输出（本机实测）

### 4.1 `npm run type-check`

```
> verbot-frontend@0.1.0 type-check
> vue-tsc --noEmit
TYPECHECK_EXIT=0
```

### 4.2 `npm run build`

```
dist/assets/Voice-DjwiStCA.js         35.80 kB │ gzip:  14.36 kB
dist/assets/index-C5Ir6yNb.js        368.96 kB │ gzip: 136.15 kB
✓ built in 20.76s
BUILD_EXIT=0
```

`PetWindow` 独立成 chunk（懒加载生效）：

```
Name                   Length
----                   ------
PetWindow-BfZyPYqa.css   3308
PetWindow-CKIfEcrt.js    7454
```

### 4.3 浏览器直开 `http://localhost:5175/pet`（无 `__TAURI__`）

```json
{
  "url": "http://localhost:5175/pet",
  "hasTauri": false,
  "petWindow": true,
  "htmlBg": "rgba(0, 0, 0, 0)",
  "bodyBg": "rgba(0, 0, 0, 0)",
  "appBg": "rgba(0, 0, 0, 0)",
  "petWindowBg": "rgba(0, 0, 0, 0)",
  "petWindowOpacity": "1",
  "petWindowClass": "pet-window",
  "canvas": true,
  "canvasBox": { "w": 1023, "h": 648 },
  "portrait": true,
  "portraitClass": "pet-stage__portrait is-muted",
  "bubbleClass": "pet-bubble is-empty pet-window__bubble",
  "bubbleBox": { "w": 25, "h": 17 },
  "bubbleText": "",
  "handleClass": "pet-drag-handle",
  "handleBox": { "w": 24, "h": 24 },
  "avatarRoot": true
}
```

角色可见性补充（同页二次采样）：

```json
{
  "dpr": 1.5,
  "viewport": [1023, 648],
  "avatarClass": "voice-avatar pet-stage__avatar is-ready",
  "avatarRect": { "x": 0, "y": 0, "w": 1023, "h": 648 },
  "avatarPeer": "none",
  "skeletonPresent": false,
  "portraitOpacity": "0",
  "portraitSrc": "/live2d/hutao/portrait.png",
  "handleRect": { "x": 8, "y": 8, "w": 24, "h": 24 },
  "handleCursor": "grab",
  "windowPointer": "none"
}
```

> 判读：`is-ready` = 骨架已消失且 canvas 已插入（模型真的加载完成），同时立绘 `opacity: 0` 让位给 canvas → **背景透明、角色由 Live2D canvas 呈现**。
> 说明：`canvas` 的 `readPixels` 全 0 是 Pixi 默认 `preserveDrawingBuffer: false` 的必然结果，不能作为画面为空的证据。

### 4.4 气泡可显示（用 `pet://state` 事件驱动，非伪造数据）

用 `window.__TAURI__` 桩记录调用 + `history.pushState` + `popstate` 触发路由重挂，让 PetWindow 在桩存在时重新 `onMounted`（**只用来驱动，不用来伪造 Regions**）：

```json
{
  "before":   { "bubbleClass": "pet-bubble is-empty pet-window__bubble", "bubbleText": "",             "bubbleVisibility": "hidden",  "bubblePointer": "none", "bubbleAria": "polite", "avatarState": "idle",     "avatarExpr": "neutral" },
  "speak":    { "bubbleClass": "pet-bubble pet-window__bubble",          "bubbleText": "我在，你说。",   "bubbleVisibility": "visible", "bubblePointer": "auto", "avatarState": "speaking", "avatarExpr": "neutral" },
  "scan":     { "bubbleClass": "pet-bubble is-empty pet-window__bubble", "bubbleText": "",             "bubbleVisibility": "hidden",  "avatarState": "thinking", "avatarExpr": "neutral" },
  "fail":     { "bubbleClass": "pet-bubble pet-window__bubble",          "bubbleText": "任务失败：网络超时", "bubbleVisibility": "visible", "avatarState": "error",    "avatarExpr": "sad" },
  "hidden":   { "hasCanvas": false, "portraitClass": "pet-stage__portrait",        "avatarState": null },
  "restored": { "hasCanvas": true,  "portraitClass": "pet-stage__portrait is-muted", "avatarState": "error" }
}
```

补测（同一气泡，等 1.5s 后复读，规避下面的帧节流）：

```json
{ "visibilityState": "visible", "hidden": false, "opacity": "1", "visibility": "visible",
  "transition": "opacity / 0.2s", "hasIsEmpty": false,
  "box": { "w": 168, "h": 37 }, "dataTone": "normal" }
```

> ⚠ 观测量偏差：这台验收浏览器的**渲染帧被节流到约 1 fps**（同一现象还导致 CSS `opacity` 过渡在 400ms 时仍读到 `0`）。所以上面 `speak/fail` 那次采样的 `opacity: "0"` 是采样太早，不是样式缺陷；1.5s 后为 `1`，且 `aria-live="polite"`、`pointer-events: auto`、`168×37` 盒子全部正确。

### 4.5 命中区上报（浏览器态桩捕获，值为组件真实计算）

```json
[
  { "name": "pet_report_hit_regions", "args": { "regions": [] } },
  { "name": "pet_report_hit_regions", "args": { "regions": [
      { "x": 230, "y": 33, "w": 563, "h": 583 },
      { "x": 8,   "y": 8,  "w": 24,  "h": 24  } ] } }
]
```

同批捕获里还有一条 `pet_report_safe_zones`：**不是我发的**，来自 `frontend/src/stores/pet.ts:91`（PET-3 的 store，由 AppLayout 挂载时触发），仅登记说明。

去重与节流实测（同一桩）：

```json
{ "dedupeEmits": 0, "dedupeRegionCounts": [] }
{ "emits": 2, "windowMs": 1637, "perSecond": 1.22, "timestamps": [22693, 23711] }
```

> 判读：同一句话连发 6 次 → **0 次上报**（值不变不发，成立）。
> 1.22 次/秒 不是节流上限的证据 —— 该标签页 rAF 本身被压到 ~1 fps，同时气泡 `max-width: 320px` 让宽度很快饱和、region 不再变化。≤10 次/秒由 `MIN_INTERVAL = 100` + 单飞守卫（`if (raf_id || timer_id) return`）保证，属代码级约束，需在 Tauri 实机复核。

### 4.6 隐藏后卸载 canvas

见 §4.4 `hidden`：`hasCanvas: false`、`portraitClass` 回到 `pet-stage__portrait`（去掉 `is-muted`，立绘显形）；`restored` 后 canvas 重新挂载。

### 4.7 `/orb` 不可达

```json
{ "requested": "/orb", "landed": "/dashboard", "petMount": false, "title": "任务栏 · Verbot 沃博特" }
```

（`/orb` 已不存在 → 落 `/:pathMatch(.*)*` 兜底 → `redirect` 到 `/dashboard`）

### 4.8 全仓 Grep `OrbWindow`（`frontend/`）

```
No matches found
```

（`doc/` 下仍有 19 处历史引用，属 PET-5 文档卡范围，本卡不动）

### 4.9 `/voice` 页面仍正常（VoiceAvatar 默认值未被破坏的证明）

```json
{
  "url": "http://localhost:5175/voice",
  "hasTauri": false,
  "avatar": true,
  "avatarClass": "voice-avatar",
  "avatarState": "idle",
  "avatarExpr": "neutral",
  "canvas": true,
  "canvasBox": { "w": 672, "h": 299 },
  "bodyBg": "rgb(33, 33, 33)"
}
```

配套 Grep（默认值原封未动）：

```
frontend/src/components/VoiceAvatar.vue:34:    zoom: 0.55,
```

### 4.10 reduced-motion 重挂（`matchMedia` 强制 reduce 后重挂 /pet）

```json
{ "path": "/pet", "canvas": true, "avatarState": "idle",
  "handlers": ["pet://state", "pet://dodge", "pet://visible"], "hitCalls": 2 }
```

> 说明：JS 侧的 `matchMedia` 覆写只能影响我的 `paused` 计算，**改不动 CSS `@media`**，所以 `petTransition` 仍读到 `0.2s cubic-bezier(...)`，这一条只能靠代码审阅确认（`PetWindow.vue:283-287` 的 reduce 分支是 `200ms linear`）。

### 4.11 无法采集的证据（如实说明）

`browser_take_screenshot` 连续两次 60s 超时（`IDE Command timeout: Elapsed(())`），WebGL canvas 页面截不到图。**本报告没有截图**，视觉结论全部由上面的 `getComputedStyle` + `getBoundingClientRect` + DOM 断言给出，未用任何示意图替代。

---

## 五、已知漂移表（只登记，本卡不动手）

| # | 位置 | 漂移内容 | 归属 |
|---|---|---|---|
| a | `README.md:5` | 仍写「当前处于 P0 阶段」 | 文档（PET-5） |
| b | `README.md` §二 | 目录树写 13 个业务模块 / 17 张表，且无 `desktop/`；真值见 ADR §16.6.1（23 表 / 20 模块） | 文档（PET-5） |
| c | `doc/架构决策记录.md` §五 | 13 模块 vs §16.6.1 的 20 个，两处自相矛盾 | 文档（PET-5） |
| d | `doc/Tauri桌面壳-说明.md` §5 | 指向 `report/P4-B-报告.md`，该文件不存在 | PET-1 + 文档 |
| e | `doc/文档索引与效力等级.md` §四 | `P4落地设计.md` 重复两行（83「待编写」/ 89「已冻结」） | 文档（PET-5） |
| f | `desktop/src-tauri/src/lib.rs:7` | 注释称已移除 orb，但 `capabilities` 仍声明 `["main","orb"]` | PET-1（在修） |
| g | `doc/文档索引与效力等级.md` §5.3 | 称原型与 `frontend/src/styles/variables.css`「同口径」，该文件不存在 | 文档（PET-5） |
| h | `frontend/src/router/index.ts` | 同文件内有其他卡并发改动（`dashboard` 标题改「任务栏」、新增 `chat/:session_id`、`tasks/*` 注释改写）；本卡只改了 `/pet` 那 6 行 | 本卡仅登记 |

---

## 六、给 PET-3 的一句话接口声明

PET-3 从 `@/components/pet/types` `import type { PetState, Rect, Diagnostics }`，字段与本卡实现逐字一致（`PetState` 9 值、`Rect = {x,y,w,h}` 全 CSS px、`Diagnostics` 7 字段），`stores/pet.ts` 现有代码无需改动即可编译通过；`VoiceAvatar` 只新增了 `expression`（默认 `neutral`）/ `scanning`（默认 `false`）/ `paused`（默认 `false`）三个可选 prop，既有 `state` / `level` / `zoom`（默认 `0.55`）行为不变，`pet_report_hit_regions` 由本卡独占、只在 region 值变化时发送。

---

## 七、本卡在验收过程中修掉的一个缺口（需向评审说明）

`paused` 初版只做了「定格」没做「停 tick」：`watch` 里 `if (props.paused) apply_pose()`，但已在跑的 `requestAnimationFrame` 循环（呼吸 / 眨眼 / 注视都在 `frame()` 内）没有停，等于暂停无效。

已改为先停再定格：

```ts
watch(
  () => [props.state, props.expression, props.paused] as const,
  () => {
    if (props.paused) {
      // 先停 tick（呼吸/眨眼/注视都在 frame() 里），再把参数定格到当前状态
      stop_loop()
      apply_pose()
    } else if (model.value) {
      start_loop()
    }
  }
)
```

模型本身不销毁、不卸载，仅停帧并定格，符合「只暂停 tick 与定时器」的口径。

---

## 八、本卡实际触碰的文件

| 文件 | 动作 | 说明 |
|---|---|---|
| `frontend/src/components/pet/types.ts` | 新建 + 已提交 | `dde5507` |
| `frontend/src/components/pet/PetStage.vue` | 新建 | zoom 0.95 / 就绪探测 / 降级 / 角色 rect |
| `frontend/src/components/pet/SpeechBubble.vue` | 新建 | `aria-live="polite"` / 320×160 / 自身命中区 |
| `frontend/src/components/pet/DragHandle.vue` | 新建 | 24×24 / `startDragging()` / `pet_move_to` |
| `frontend/src/views/PetWindow.vue` | 新建 | 映射表 / 命中区上报 / 事件订阅 / 可见性 / no-op 守卫 |
| `frontend/src/components/VoiceAvatar.vue` | 追加 | 只加 3 个可选 prop + `expression_of` + `apply_pose` + paused watch + `scanning` 扫光分支 + `data-expression`；`zoom: 0.55` 未动 |
| `frontend/src/router/index.ts` | 改 1 处 | `/orb` → `/pet`（该文件另有他人并发改动，未触碰） |
| `frontend/src/views/OrbWindow.vue` | 删除 | 无引用后回收 |

未触碰：`desktop/**`、`AppLayout.vue`、`ComposerBar.vue`、`package.json`。

---

## 九、留给 Tauri 侧复核的三项（浏览器态测不了）

1. **`pet_report_hit_regions` 的生效链路**：需 Alt+Space 起浮窗后调 `pet_get_diagnostics`，确认 `hit_regions` 只含角色 / 气泡 / 手柄，不含画布四角，且鼠标进出时 `ignore_cursor` 翻转。
2. **`startDragging()` 权限**：若报 permission denied，请把确切 permission 名回给我，`capabilities` 归 PET-1 所有，我不改。
3. **`pet_move_to` 单位**：见 §3.2 的 ⚠，需 PET-1 确认 CSS px 还是物理 px。