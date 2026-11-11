# PET-2 · 浮窗页面层：PetWindow + Live2D 区域 + 命中区上报（AG-PET-UI）

- 依据：`doc/电子规划/p4/悬浮助手-升级设计.md` §4.2、§5（契约逐字对齐）、§8、§10
- 仓库：`c:\Users\Lenovo\Desktop\Verbot`
- 可写路径：
  - `frontend/src/views/PetWindow.vue`（新建）
  - `frontend/src/components/pet/**`（新建目录，含 `types.ts` —— **`PetState`/`Rect`/`Diagnostics` 的唯一定义处**）
  - `frontend/src/components/VoiceAvatar.vue`（**仅允许追加 props 与对应分支**）
  - `frontend/src/router/index.ts`（**仅** `/pet` 一条新增 + `/orb` 一条删除）
- 禁止：`desktop/**`、`frontend/src/components/AppLayout.vue`、`frontend/src/components/workbench/ComposerBar.vue`、
  `frontend/package.json`（**不得引入新 npm 依赖**）、`backend-java/**`、`ai-python/**`、
  改动 `VoiceAvatar` 既有 5 态的对外行为与签名、删除 `views/OrbWindow.vue` 之外的任何文件
- 交付物：`doc/电子规划/p4/report/PET-2-报告.md`

## 现状（先核实，别按文档写）

| 文件 | 当前事实 |
|---|---|
| `views/OrbWindow.vue` | 34 行，只渲染 `<VoiceOrb />`，`:global(html/body/#app)` 强制透明，`.orb-window{position:fixed;inset:0}` |
| `router/index.ts` | `/voice` 在 145–150；`/orb` 在 160–166（`meta:{requiresAuth:true}`，不挂 AppLayout）；169+ 是 404 兜底 |
| `components/VoiceAvatar.vue` | props 只有 `state/level/zoom`，`state` 是 `'idle'\|'listening'\|'thinking'\|'speaking'\|'error'`；`zoom` 默认 **0.55**；`ENGINE_BASE='/live2d/engine'`、`MODEL_URL='/live2d/hutao/hutao.model3.json'`、`PORTRAIT_URL='/live2d/hutao/portrait.png'` |
| `public/live2d/**` | 引擎与模型齐全（`engine/{pixi,live2dcubismcore,cubism4}.min.js`、`hutao/*.moc3/textures/physics3/cdi3`），**无需装包** |
| `components/VoiceOrb.vue` | 被 `AppLayout.vue:358` 与 `OrbWindow.vue` 引用；`AppLayout` 的引用由 PET-3 处理，**本卡不动** |

## 动作

1. **先建 `components/pet/types.ts`**（10 行以内，零运行时代码）：逐字照设计 §5.3 / §5.5 导出
   `PetState`、`Rect`、`Diagnostics`。这是**全仓唯一定义处**，PET-3 会 `import type` 复用。
   写完立刻提交这一个文件，好让 PET-3 不必等整张卡完成。
2. **新建 `views/PetWindow.vue`**：根节点 `.pet-window{position:fixed;inset:0;overflow:hidden}`，
   照抄 `OrbWindow.vue` 的 `:global(html),:global(body),:global(#app){background:transparent!important}` 兜底。
   **不挂 `AppLayout`**，不引 `AppSidebar`。
3. **拆子组件**到 `components/pet/`：
   - `PetStage.vue`：包 `VoiceAvatar`，负责 `zoom` 与状态映射（映射表见设计 §8.3，冻结版）；
   - `SpeechBubble.vue`：`props{ text:string; tone:'normal'|'warn' }`，`pointer-events:auto`（自身是命中区），
     最大宽 320，超出 `max-height:160px` 内部滚动；**不使用 `role="alert"`**，用 `aria-live="polite"`；
   - `DragHandle.vue`：24 × 24 独立手柄（左上角，`cursor:move`），**不要**给整窗加 `data-tauri-drag-region`。
4. **路由**：`router/index.ts` 追加 `/pet`（`name:'pet'`、`component: () => import('../views/PetWindow.vue')`、
   `meta:{ requiresAuth:true, title:'悬浮助手' }`）；删除 `/orb` 那条；删除后 `views/OrbWindow.vue` 无引用即可一并删除。
   **不要**动 `/voice`、不要动 404 兜底。
5. **状态桥**：`listen('pet://state', e => apply(e.payload))`；`apply()` 只做状态机赋值与气泡文案，
   不做业务请求。未知 `state` 一律落到 `idle` 并 `console.warn`。
6. **可见性**：`listen('pet://visible', e => visible = e.payload)`；`visible === false` 或 `document.hidden` 时
   `v-if` 卸载 `PetStage` 的 canvas（`VoiceAvatar` 整个不渲染），只留 `portrait.png` 静态立绘。
7. **命中区上报**（§4.2，本卡唯一的"必须精确"项）：
   - `ResizeObserver` 观察角色/气泡/手柄根元素；`scroll`/`transitionend` 亦触发；
   - `requestAnimationFrame` 合帧，节流 **≤ 10 次/秒**，值不变不发；
   - 角色矩形 = `canvas.getBoundingClientRect()` 再按 **55% 宽、90% 高、水平居中** 收窄；
   - 汇总为 `Rect[]`（`{x,y,w,h}`，相对浮窗客户区，CSS px，取整到 1px）；
   - `invoke('pet_report_hit_regions', { regions })`；**首次挂载先上报一次，内容为 `[]`**（空=全穿透）。
8. **拖拽手柄**：`pointerdown` → `window.__TAURI__.window.getCurrentWindow().startDragging()`；
   `pointerup` 后读 `outerPosition()`，换算成逻辑坐标，`invoke('pet_move_to', { x, y, duration_ms: 0 })`
   交给壳做安全区校验（**前端不做避让计算**）。
9. **`VoiceAvatar.vue` 只追加三个 props**（签名已冻结，见设计 §8.3）：
   `expression?: 'neutral'|'smile'|'sad'`、`scanning?: boolean`、`paused?: boolean`，全部给默认值。
   `paused` 只暂停呼吸/眨眼/注视的 tick 与定时器，**不销毁模型**；`scanning` 只切换气泡/高亮层，
   不改模型本体。**`AvatarState` 的 5 个值一个都不许加、不许改。**
10. **`zoom`**：浮窗舞台用 `0.95`（默认 0.55 是按 `/voice` 大舞台调的），由 `PetStage` 传入，**不改默认值**。
11. **降级**：模型 `error` 或 8s 未 `loaded` → 停在 `portrait.png` 立绘，气泡照常工作；
    不弹错误弹窗，只 `console.warn`。
12. **`prefers-reduced-motion`**：命中 `reduce` 时传 `paused=true`，只保留状态切换的 200ms 淡入淡出。
13. **无障碍**：浮窗 `focusable:false`（PET-1 负责），所以**不要**加 `tabindex`、不要加 `autofocus`、
    不要在 `mounted` 里调 `focus()`。气泡用 `aria-live="polite"`。

## 验收（贴原始输出）

- `npm run type-check` → **0 error**（贴完整尾部）。
- `npm run build` 通过。
- 浏览器直开 `http://localhost:5175/pet`：**背景透明无白块**、胡桃显示、气泡可显示 `idle` 文案。
- 在 Tauri 内 `Alt+Space` 唤起后，`await __TAURI__.core.invoke('pet_get_diagnostics')` 打印的
  `hit_regions` **只覆盖角色/气泡/手柄三块**，不含画布四角空白。
- 浮窗隐藏（`pet_set_visible(false)`）后 DevTools 中 `canvas` 节点消失；再显示后恢复。
- `/orb` 已不可达；`Grep OrbWindow` 全仓 0 命中。
- 语音页 `http://localhost:5175/voice` 仍正常（`VoiceAvatar` 默认值未被破坏的证明）。

## 上报

- 若 `window.__TAURI__` 不存在（纯浏览器）→ 只交付页面层，`invoke` 全部走 no-op 保护，
  **不要**伪造 `Regions` 或写假数据，报告里写"浏览器态仅验证视觉"。
- 若 `startDragging` 报 `permission denied` → 报告里贴出**缺失的确切 permission 名**，不要自己改 `capabilities`（PET-1 拥有该文件）。
- 若 `VoiceAvatar` 内部结构与"追加 props 不影响既有行为"无法同时成立 → 停，上报，**不要**重写渲染层。