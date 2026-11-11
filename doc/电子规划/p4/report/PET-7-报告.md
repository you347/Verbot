# PET-7 · 侧栏账号面板弹窗收口 — 报告（AG-SHELL-ACCOUNT）

- 仓库：`c:\Users\Lenovo\Desktop\Verbot`
- HEAD：`dde5507`（git 2.56.0，D:\Git\cmd\git.exe）
- 环境：Vite dev `http://localhost:5175`，登录 demo；独立 Edge 调试实例 9223（未动 9222）
- 结论：入口已是 `<button>`；弹窗本体结构未改；本轮补齐用户已裁决的 `.menu-scrim`；A-1~A-8 全部通过；窄屏 4 步用 CDP `Emulation.setDeviceMetricsOverride` 实测通过；未改 `.menu` 的 z-index（遮挡矩阵实测不需要）。

---

## 一、失效的三条真实原因（含 git 原始证据）

1. **入口是 `<RouterLink to="/profile">`** —— 点击只做路由跳转，压根没绑截图/弹窗事件。
2. **`ui.toggleUserMenu()` 当前工作区零调用方** —— 只有 `stores/ui.ts` 定义与导出，于是 `user_menu_open` 恒为 `false`，`AppLayout.vue` 的菜单是死代码。
3. **`.shell` 的 `@click="ui.closeUserMenu()"` 会冒泡** —— 即使绑了 `@click="ui.toggleUserMenu()"`，事件冒泡到 `.shell` 也会立刻把菜单关掉，表现为「点了还是没反应」。必须 `@click.stop`。

### git show HEAD 原始证据（证明 AppSidebar 不是最近被改坏）

```text
> D:\Git\cmd\git.exe log --oneline -- frontend/src/components/shell/AppSidebar.vue
5810872 P3完成

> D:\Git\cmd\git.exe show HEAD:frontend/src/components/shell/AppSidebar.vue | Select-String -Pattern 'class="acct"' -Context 3,3

        </RouterLink>
  
        <div class="side__acct">
>         <RouterLink to="/profile" class="acct" :title="username">
            <span class="acct__avatar">{{ initial }}</span>
            <span class="acct__name">{{ username }}</span>
          </RouterLink>
```

即：HEAD 上 `.acct` 同样是 `RouterLink`，AppSidebar 的账号入口**从未接过** toggleUserMenu；这不是本轮或最近把 `@click` 改坏。

### 历史证据补充（必须如实登记，修正「全仓零调用方」的表述）

```text
> D:\Git\cmd\git.exe grep -n "toggleUserMenu" HEAD -- frontend/src
HEAD:frontend/src/components/workbench/WorkbenchSidebar.vue:265:    <button class="wb-side__foot" title="账户与更多" @click.stop="ui.toggleUserMenu($event)">
HEAD:frontend/src/stores/ui.ts:76:  function toggleUserMenu(event?: MouseEvent): void {
HEAD:frontend/src/stores/ui.ts:155:    toggleUserMenu,
```

- 在 **HEAD** 上，唯一的真实调用方是 `workbench/WorkbenchSidebar.vue:265`（工作台旧左栏），它带 `@click.stop`，所以旧工作台的账号入口是可用的。
- 当前工作区（未提交的 P4 重构）里 `WorkbenchSidebar.vue` 已被删除（`git status`：`D frontend/src/components/workbench/WorkbenchSidebar.vue`），而 AppSidebar 成了全路由常驻侧栏，却仍是 `RouterLink`。
- 因此准确的结论是：**AppSidebar 的账号入口自 5810872 起就是既有断线；重构用 AppSidebar 替换 WorkbenchSidebar 时，把唯一可用的触发器（WorkbenchSidebar 的按钮）删掉了，但没有把入口接上。** 不是「AppSidebar 被谁最近改坏」。

---

## 二、改动清单（本卡实际改动面）

| 文件 | 改了什么 | 为什么 |
|---|---|---|
| `frontend/src/components/AppLayout.vue` | 新增 `.menu-scrim`：模板 1 行（L303）+ 样式 1 块（L427-L433） | 用户裁决「需要遮罩层」；给用户菜单加独立的外部点击关闭层（不复用 ≤768px 的 `.scrim`） |
| `doc/电子规划/p4/report/PET-7-报告.md` | 新建 | 本卡交付物 |

- **未改** `AppLayout.vue` 的菜单模板 / 菜单样式 / `<Transition name="drop">` / `.menu` 的 z-index（遮挡矩阵实测不需要提层级）。
- **未改** `AppSidebar.vue`：L529-L540 已是主控的最小修复，实测有效，无需回退（其 `M` 状态是主控既有改动，不是本卡产生）。
- **未改** `stores/ui.ts`、任何 Teleport、`.scrim`、`.side__scroll`、`.side__upgrade`、主题/退出按钮。

### 本卡新增的精确 diff（与动手前基线快照对比，不是相对 HEAD）

```
+@@ -301,6 +300,7 @@
+       </footer>
+     </div>
+ 
++    <div v-if="ui.user_menu_open" class="menu-scrim" aria-hidden="true" @click="ui.closeUserMenu()" />
+     <Transition name="drop">
...
+@@ -423,6 +423,14 @@
+   text-overflow: ellipsis;
+ }
+ 
++/* 用户菜单遮罩：只负责接外部点击，不改变视觉（不是 ≤768px 抽屉遮罩 .scrim） */
++.menu-scrim {
++  position: fixed;
++  inset: 0;
++  z-index: 79;
++  background: transparent;
++}
++
+ /* ---------- 用户菜单（工作台左栏也触发它，故保留在外壳里） ---------- */
```

---

## 三、动作 1：只读复核（原始输出）

```text
> Select-String -Path frontend\src\components\shell\AppSidebar.vue -Pattern 'toggleUserMenu|aria-haspopup|RouterLink to="/profile"'
534: aria-haspopup="menu"
536: @click.stop="ui.toggleUserMenu($event)"
```

- `toggleUserMenu` 命中 1 处（L536）；`aria-haspopup` 命中 1 处（L534）；`RouterLink to="/profile"` 命中 0 处。✅

---

## 四、动作 2：类型检查（原始输出，两次均 0 error）

```text
> verbot-frontend@0.1.0 type-check
> vue-tsc --noEmit

EXIT=0
```

（改动前后各跑一次，两次输出一致，均 `EXIT=0`、无任何 error 行。）

---

## 五、动作 3：浏览器态 A-1 ~ A-8（原始 CDP JSON）

> 说明：第一轮取证时 Edge 窗口被最小化/完全遮挡，页面 `document.visibilityState=hidden`，Vue 的 `requestAnimationFrame` 被挂起，导致 `<Transition name="drop">` 的类名停在 `drop-enter-from`（透明度 0）且关闭后残留 DOM。恢复并前置窗口后复测，全部正常。这是取证环境问题，不是代码缺陷；下文均为窗口可见（`vis: visible`）下的结果。

### A-1 点侧栏底部账号 → 面板出现、aria-expanded、向上弹
```json
{"A1":{"ariaExpanded":"true","menuExists":true,"role":"menu","opacity":"1","items":10,"btnTop":906,"btnBottom":940,"menuTop":481.9375,"menuBottom":898,"menuLeft":8,"menuWidth":226,"inUpperThanTrigger":true,"style":"inset: auto auto 50px 8px;"}}
```
✅ 面板出现；`aria-expanded="true"`；`menuBottom(898) < btnTop(906)`，走的是 `userMenuStyle()` 下半部向上弹分支。

### A-2 点「个人中心」→ 面板关闭并跳转、无二次弹开
```json
{"A2":{"clicked":true,"menuExistsAfter":false,"ariaAfter":"false","path":"/profile","pathAfterBack":"/dashboard","menuAfterBack":false}}
```
✅ 关闭 + 跳 `/profile`；返回 dashboard 后也未二次弹开。

### A-3 点 `.main` 空白 → 面板关闭（靠 `.shell` 冒泡）
```json
{"A3":{"openedBefore":true,"menuExistsAfter":false,"ariaAfter":"false","path":"/dashboard"}}
```
✅。加遮罩后复测（用 `.main` 的 `element.click()`，事件路径不经过 scrim，直接验证 `.shell` 的 `@click` 仍生效）：
```json
{"A3post":{"menuBefore":"DIV.menu-scrim","menuExists":false,"scrimExists":false,"aria":"false","shellHasClose":true}}
```
✅ 菜单关闭；证明 `.shell` 上的 `closeUserMenu()` **未被替换**，仍是有效关闭路径。

### A-4 再点一次账号区域 → 关闭
加遮罩前：
```json
{"A4":{"ariaExpanded":"false","menuExists":false,"path":"/dashboard"}}
```
加遮罩后用**真实鼠标坐标**（96,923）点击：
```json
{"A4pre":{"menu":true,"aria":"true","hit":"DIV.menu-scrim"}}
{"A4post":{"menu":false,"aria":"false","path":"/dashboard"}}
```
✅ 结果仍是「第二次点击 = off」；机制变为 **命中 `.menu-scrim`（79）** 而非按钮本身，这是遮罩的预期行为（见第九节行为代价）。

### A-5 Esc / ↑ / ↓
```json
{"A5":{"focusSeq":["消息","技能","消息","退出登录"],"menuExistsAfterEsc":false,"ariaAfterEsc":"false"}}
```
✅ 打开后焦点在首项「消息」；↓→「技能」；↑→「消息」；再↑→「退出登录」（首项向上循环到末项）；Esc 关闭。

### A-6 Tab 到账号按钮 + Enter
先聚焦 `.side__upgrade`，用 CDP `Input.dispatchKeyEvent` 发真实 Tab：
```json
{"focusedClass":"acct","isAcct":true,"tag":"BUTTON","text":"Ddemo"}
```
再用真实 Enter（`keyDown` + `text="\r"` + `keyUp`）：
```json
{"A6":{"menuExists":true,"ariaExpanded":"true","focusedItem":"消息","opacity":"1"}}
```
✅ 键盘可达并成功打开，打开后焦点自动落到首项。
（方法备注：`rawKeyDown` 只发 keydown，不产生按钮默认激活；必须 `keyDown` 带 `text="\r"` 才等价于真实 Enter。）

### A-7 `.menu-scrim` 存在、层叠、点击关闭
```json
{"A7pre":{"scrimExists":true,"hit":"DIV.menu-scrim","menuExists":true,"menuZ":"80"}}
{"A7post":{"menuExists":false,"scrimExists":false,"aria":"false"}}
```
真实鼠标 (800,300) 命中 `DIV.menu-scrim`，点击后面板关闭。✅
`getComputedStyle` 三值见第七节。

### A-8 面板打开时点侧栏导航：第一次只关面板、第二次才导航
```json
{"A8pre":{"menu":true,"hit":"DIV.menu-scrim","path":"/dashboard"}}
{"A8first":{"menu":false,"scrim":false,"path":"/dashboard"}}
{"A8second":{"path":"/outputs"},"pathAfterBack":"/dashboard"}
```
✅ 第一次真实点击被 `.menu-scrim` 接住，只关面板、路径不变；第二次才导航到 `/outputs`。行为代价已实测确认。

---

## 六、动作 5：遮挡矩阵（只登记，未改任何既有层级）

| 场景 | 实测 | 结论 |
|---|---|---|
| `ToolPermissionDialog`（Teleport 到 body 末尾，`.tp-mask` z=80） | `menuZ=80`、`tpMaskZ=80`、菜单中心 `elementFromPoint` 命中 `DIV.tp-mask`、`menuOnTop=false`；`body` 顺序 `[DIV.app, SCRIPT, DIV.el-overlay el-modal-dialog, DIV.tp-mask]`（对话框在 `#app` 之后，同层级时后绘制者覆盖） | **对话框明确压住面板**。但对话框是 `aria-modal="true"` 的模态确认，用户此时必须处理它；清空 `tool_permission` 后菜单仍在（`{"tpMaskExists":false,"menuStillOpen":true,"ariaExpanded":"true"}`）。**不构成挡住正常操作 → 不改 `.menu` 的 z-index（保持 80）。** |
| 通知中心（`.np-scrim` z=880） | `{"npZ":"880","menuZ":"80","hitAtMenuCenter":"DIV.np-scrim","menuOnTop":false}`；关闭后 `menuSurvived:true` | 面板被盖住属正常层级设计；菜单状态不丢。 |
| 命令面板（`.cp-overlay` z=900） | `{"cpZ":"900","menuZ":"80","hitAtMenuCenter":"DIV.cp-overlay","menuOnTop":false}`；关闭后 `menuSurvived:true` | 同上，正常。 |
| 会话右键菜单 `.ctx`（z=200，Teleport 到 body） | **未实测**：当前 demo 账号 `session_store.sessions` 为空，`.side__row` 数量 0（`{"rows":0}`），无法触发右键菜单。静态登记：`.ctx` 为 `position:fixed; z-index:200`（AppSidebar.vue L1058），层级高于 `.menu` 80，若位置重叠会覆盖菜单；正常使用时 `.ctx` 只在会话行附近弹出，二者可共存。 | 未实测（附静态依据）。 |
| `.menu-scrim`（79）与 `ToolPermissionDialog`（80） | `{"scrimExists":true,"scrimZ":"79","dialogMaskZ":"80","denyBtnHit":"BUTTON.tp__btn tp__btn--deny fx-ripple-host","dialogStillClickable":true}` | 79 < 80，对话框**仍可点**（命中拒绝按钮本身），scrim 不挡弹窗。✅ |

---

## 七、动作 6：`.menu-scrim` 实现与 computed style

### 模板（1 行，作为 `.menu` 的兄弟节点，插在 `<Transition name="drop">` 之前）

```vue
<div v-if="ui.user_menu_open" class="menu-scrim" aria-hidden="true" @click="ui.closeUserMenu()" />
```

### 样式（1 块）

```css
/* 用户菜单遮罩：只负责接外部点击，不改变视觉（不是 ≤768px 抽屉遮罩 .scrim） */
.menu-scrim {
  position: fixed;
  inset: 0;
  z-index: 79;
  background: transparent;
}
```

### `getComputedStyle` 实测三值（菜单打开时）
```json
{"final":{"menuExists":true,"aria":"true","scrimExists":true,"zIndex":"79","position":"fixed","background":"rgba(0, 0, 0, 0)","scrimCount":1,"drawerScrimCount":0}}
```
- `zIndex = 79` ✅
- `position = fixed` ✅
- `background = rgba(0, 0, 0, 0)`（transparent）✅
- `.menu-scrim` 1 个；既有 `.scrim` 未被复用/改名（桌面端 `drawerScrimCount=0`）。

---

## 八、动作 4：窄屏 ≤768px 抽屉态（实测，4 步全通过）

方法说明：`Emulation.setDeviceMetricsOverride` 的覆盖会随 CDP WebSocket 断开而失效，因此改用「同一连接内先 setDeviceMetricsOverride，再 Runtime.evaluate」的脚本（`C:\Users\Lenovo\AppData\Local\Temp\cdp-narrow.ps1`），覆盖 375×812、`mobile:true`。以下结果均在该覆盖生效期间采集，`innerWidth=375`、`matchMedia('(max-width:768px)').matches=true`、`visibilityState=visible`。

原始 JSON：
```json
{"viewport":{"w":375,"h":812,"mq":true,"vis":"visible"},
 "path":"/usage",
 "mbarBtn":{"exists":true,"label":"打开导航"},
 "N1":{"sideIsOpenClass":true,"sideOpenState":true,"sideZ":"60","sideTransform":"none","sideScrollOverflowY":"auto","scrimExists":true,"scrimDisplay":"block","scrimZ":"55"},
 "N2":{"acctRect":{"left":8,"top":770,"right":183.33334350585938,"bottom":804},"menuExists":true,"menuOpacity":"1","menuZ":"80","menuScrimExists":true,"menuScrimZ":"79","menuRect":{"left":8,"top":345.9375,"right":234,"bottom":762},"menuInsideSideScroll":false,"menuFullyInViewport":true,"ariaExpanded":"true"},
 "N3pre":{"hit":"DIV.menu-scrim"},
 "N3post":{"menuExists":false,"menuScrimExists":false,"sideIsOpenClass":true,"sideOpenState":true,"drawerScrimExists":true,"drawerScrimDisplay":"block"},
 "N4pre":{"hit":"DIV.scrim"},
 "N4post":{"sideIsOpenClass":false,"sideOpenState":false,"drawerScrimExists":false,"menuExists":false}}
```

四步对照：
1. ≤768px 点 `.mbar__btn[aria-label="打开导航"]` → 抽屉 `is-open`、`ui.side_open=true`、`.side` z=60、`.scrim` `display:block` z=55。✅
2. 点抽屉底部账号 → 面板正常弹出：`menuOpacity=1`、`menuZ=80`、`menuRect` 完全在视口内（`menuFullyInViewport=true`）；**`menuInsideSideScroll=false`**，即面板不在 `.side__scroll`（`overflow-y:auto`）内，未被抽屉自己的滚动容器裁剪。✅
3. 抽屉 + 面板同时打开时点空白 (330,250)：命中 `DIV.menu-scrim`（79）→ **只关面板**，抽屉仍 `is-open`、`side_open=true`、`.scrim` 仍 `display:block`。✅
4. 再点一次空白：命中 `DIV.scrim`（55）→ 抽屉关闭（`side_open=false`、`.scrim` 移除）。✅

**判据「两步关闭（面板先关、抽屉后关）」成立**；四层 z-index：`.scrim` 55 / `.side` 60 / `.menu-scrim` 79 / `.menu` 80。

---

## 九、遮罩的行为代价（实测确认，属预期）

`.menu-scrim` 是 `inset:0` 的全屏层，把 `.side`（60）整块盖住。菜单打开期间点侧栏导航或再次点账号按钮，**第一次点击只会命中 `.menu-scrim` 并关闭菜单，第二次点击才落到原目标**。A-4 / A-8 的真实鼠标坐标（cdp `Input.dispatchMouseEvent`）已实测确认：`A4pre.hit="DIV.menu-scrim"`、`A8first` 路径不变、`A8second` 才导航。这是 scrim 的固有代价，未为此提升 `.side` 的 z-index。

---

## 十、未达成 / 未实测 / 阻塞项

- **`.ctx`（会话右键菜单，z=200）未实测**：demo 账号当前无会话（`.side__row=0`），无法触发右键菜单；仅登记静态层级（200 > 80，重叠时会覆盖菜单）。不阻塞本卡。
- 窗口被最小化/完全遮挡时，Vue 的 `drop` 过渡会停在 `enter-from`（`opacity:0`）并残留关闭后的 `.menu` DOM；这是页面 `visibilityState=hidden` 下 rAF 挂起的环境现象，窗口恢复可见后自动消失，**不是代码问题**，本卡未因此改动任何代码。
- 无其它阻塞：type-check 0 error；未加 `as any`；未改 `.scrim` / `.side__scroll` / `.menu` 的 z-index；未用 Teleport。

---

## 十一、验收原始输出

```text
> Select-String -Path frontend\src\components\shell\AppSidebar.vue -Pattern '@click\.stop="ui\.toggleUserMenu'
536: @click.stop="ui.toggleUserMenu($event)"

> Select-String -Path frontend\src\components\AppLayout.vue -Pattern 'menu-scrim'
303: <div v-if="ui.user_menu_open" class="menu-scrim" aria-hidden="true" @click="ui.closeUserMenu()" />
428: .menu-scrim {

> (Select-String -Path frontend\src\components\AppLayout.vue -Pattern 'class="scrim"').Count
1
```

```text
> D:\Git\cmd\git.exe status --short -- frontend/src/components/AppLayout.vue frontend/src/components/shell/AppSidebar.vue doc/电子规划/p4/report/PET-7-报告.md
 M frontend/src/components/AppLayout.vue
 M frontend/src/components/shell/AppSidebar.vue
```

- `AppLayout.vue` 的 `M` = 本卡新增 `.menu-scrim` 两处（与动手前基线快照 `pet7-applayout-before.diff` 对比，仅此两处差异）。
- `AppSidebar.vue` 的 `M` = 主控既有最小修复（L529-L540），**本卡未改动该文件**；基线已有此改动。
- 报告文件为本卡新建。
```
