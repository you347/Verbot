# PET-7 · 侧栏账号面板弹窗收口（AG-SHELL-ACCOUNT）

- 依据：用户报障（2026-11-04）「侧边栏底部原本有账号入口，点击会弹出用户面板，现在点击没反应」
- 仓库：`c:\Users\Lenovo\Desktop\Verbot`
- **前置事实：主控已完成最小修复，本卡不重写弹窗，只做收口验收 + 缺口补齐**
  - 唯一改动：`frontend/src/components/shell/AppSidebar.vue` L529-L540，
    `<RouterLink to="/profile" class="acct">` → `<button type="button" class="acct" aria-haspopup="menu" :aria-expanded="ui.user_menu_open" @click.stop="ui.toggleUserMenu($event)">`
  - 弹窗本体 `frontend/src/components/AppLayout.vue` L303-L339、样式 `.menu`（L425-L435）、`stores/ui.ts` 在**主控那次最小修复里**一行未改（本卡会新增 `.menu-scrim`，见动作 6）
- **用户裁决（2026-11-05）：需要遮罩层**。本卡必须补 `.menu-scrim`，实现点见动作 6
- 可写路径：
  - `frontend/src/components/shell/AppSidebar.vue`（**仅在被证伪时**允许回退这一处）
  - `frontend/src/components/AppLayout.vue`
    - **新增** `.menu-scrim` 遮罩：模板 1 行 + 样式 1 块（动作 6 是唯一合法写法）
    - **改** `.menu` 的 `z-index` 单值（仅动作 5 判定被盖住时）
    - 其余一行不动
  - `doc/电子规划/p4/report/PET-7-报告.md`（新建）
- 禁止：
  - 重写 `AppLayout.vue` 的菜单模板 / 菜单样式 / `<Transition name="drop">`
  - 给 `.menu` 加 `Teleport`、改定位算法 `ui.userMenuStyle()`、改 `stores/ui.ts` 的对外导出
  - 改侧栏上方任何菜单（会话列表 / 任务栏 / 智能体 / 导航区），改 `.side__upgrade`、主题按钮、退出按钮
  - 复用或改 `.scrim`（那是 ≤768px 抽屉遮罩，`z-index:55`、绑定 `ui.closeSide()`）
- 交付物：`doc/电子规划/p4/report/PET-7-报告.md`

## 现状（先核实，别按文档写）

| 位置 | 当前事实 | 结论 |
|---|---|---|
| `AppSidebar.vue` L529-L540 | 已是 `<button>`，带 `@click.stop`、`aria-haspopup="menu"`、`:aria-expanded` | ✅ 修复已落盘 |
| `stores/ui.ts` L78-L93 | `toggleUserMenu(event?: MouseEvent)`：已开则关；否则记 `event.currentTarget` 的 `getBoundingClientRect()` 再开；`closeUserMenu()` 存在 | ✅ |
| `stores/ui.ts` L32 / L41 | `user_menu_open = ref(false)`、`user_menu_anchor` 均存在、未被注释 | ✅ 状态变量没丢 |
| `AppLayout.vue` L303-L339 | `v-if="ui.user_menu_open"` + `:style="ui.userMenuStyle()"` + `@click.stop` + `@keydown="on_menu_keydown"`，`role="menu"` | ✅ 弹窗结构保持原样 |
| `AppLayout.vue` L226 | `<div class="shell" @click="ui.closeUserMenu(); ui.closeNotification()">` | ⚠️ **冒泡陷阱**：入口不加 `.stop` 会当场关掉刚开的菜单 |
| `AppLayout.vue` L425-L435 | `.menu{position:fixed;width:226px;z-index:80}` | ⚠️ 与 `ToolPermissionDialog` 同为 80，且 dialog 在 body 末尾 |
| `AppLayout.vue` L238 / L382-L388 / L643-L645 | 已有 `.scrim`：`position:fixed;inset:0;z-index:55`，仅 ≤768px `display:block`，点击走 `ui.closeSide()` | ⚠️ **是抽屉遮罩，本卡不许复用**，新遮罩另起类名 |
| `AppLayout.vue` 全文 | **不存在**用户菜单遮罩，外部点击关闭完全依赖 L226 `.shell` 的冒泡 | ❌ 缺口，动作 6 补 |
| `theme.css` L411-L420 | 全局 `button` reset（`border:none;background:none;padding:0;color:inherit;cursor:pointer;font:inherit`） | ✅ 换标签零视觉差异 |
| git 历史 | `git show HEAD:frontend/src/components/shell/AppSidebar.vue` 里 `.acct` **同样是 `RouterLink`**；`git log -- AppSidebar.vue` 只有 `5810872` 一次提交 | ❗**不是最近改坏的**：`RouterLink` 只导航 `/profile`，账号面板从未被接上（既有断线） |

### 失效的三条真实原因（报告里必须原样写清，不要编「被谁改坏」）

1. **入口是 `<RouterLink to="/profile">`** —— 点击只做路由跳转，压根没绑截图/弹窗事件；
2. **`ui.toggleUserMenu()` 全仓零调用方** —— 只有 `stores/ui.ts` 定义与导出，于是 `user_menu_open` 恒为 `false`，`AppLayout.vue` 的菜单是**死代码**；
3. **`.shell` 的 `@click="ui.closeUserMenu()"` 会冒泡** —— 即使绑了 `@click="ui.toggleUserMenu()"`，事件冒泡到 `.shell` 也会立刻把菜单关掉，表现为「点了还是没反应」。必须 `@click.stop`。

## 动作

### 1. 复核落盘（只读）

```powershell
Select-String -Path frontend\src\components\shell\AppSidebar.vue -Pattern 'toggleUserMenu|aria-haspopup|RouterLink to="/profile"'
# 期望：toggleUserMenu 命中 1 处；aria-haspopup 命中 1 处；RouterLink /profile 0 命中
```

### 2. 类型检查（主控未跑，本卡必须补）

```powershell
cd frontend; npm run type-check
# 期望：0 error（脚本见 package.json:11）
```

### 3. 浏览器态功能验收（Vite dev，`http://localhost:5175`，登录 demo / VerbotDemo2026!）

逐项取证，**每项都贴原始输出或截图路径**：

| 编号 | 步骤 | 通过标准 |
|---|---|---|
| A-1 | 点侧栏底部账号区域 | 面板出现；`aria-expanded="true"`；位置在触发点上方（`userMenuStyle()` 的「下半部向上弹」分支） |
| A-2 | 点面板内部任意菜单项（如「个人中心」） | 面板关闭并正常跳转；无二次弹开 |
| A-3 | 点面板外部空白（`.main` 区域） | 面板关闭（靠 `.shell` 的 click 冒泡，原设计如此） |
| A-4 | 再点一次账号区域（面板已开） | 面板关闭（第二次点击 = off） |
| A-5 | 面板聚焦后按 `Esc` / `↑` / `↓` | `Esc` 关闭；`↑/↓` 在菜单项间循环焦点（`on_menu_keydown` 已实现） |
| A-6 | 键盘 `Tab` 到账号按钮 + `Enter` | 面板打开（`<button>` 免费获得键盘可达性，这是换标签的附带收益） |
| A-7 | 面板打开时查 DOM 与层叠 | `.menu-scrim` 存在、`getComputedStyle(el).zIndex === '79'`、`position === 'fixed'`；点它面板关闭；`.shell` 上的 `closeUserMenu` 仍在（**不是替换关系**） |
| A-8 | 面板打开时点侧栏某个导航项 | 第一次点击**只关面板**、不导航；第二次点击才导航（scrim 的固有代价，属预期，不许为此提 `.side` 层级） |

> 取证建议：`document.querySelector('.menu')` 在 `v-if` 下可能为 `null`；点击后需等 Vue patch 完成（≥300ms）再查，否则会误判「没打开」。
> `.menu-scrim` 与 `.scrim` 是两个类，查的时候别混：前者始终存在（菜单开时），后者只在 ≤768px 且抽屉打开时 `display:block`。

### 4. 窄屏抽屉态（**本轮未测，必测**）

`@media (max-width:768px)` 下 `.side` 才带 `is-open` 且 `z-index:60`（`AppSidebar.vue` 样式段），`.menu` 为 80，理论上仍在上层。必须实测：

1. 视口宽 ≤768px → 点 `.mbar__btn[aria-label="打开导航"]` 打开抽屉；
2. 点抽屉底部账号 → 面板是否正常弹出、是否被抽屉自身裁剪（`.side__scroll` 有 `overflow`）；
3. 抽屉打开 + 账号面板打开 → 点空白：先由 `.menu-scrim`（79）接住，**只关面板**；再点一次才落到 `.scrim`（55）关抽屉；
4. 判据：**两步关闭**（面板先关、抽屉后关）、面板不残留；若一次点击同时关掉两者、或面板残留 → 记 FAIL，贴四层 `z-index` 实测（`.scrim` 55 / `.side` 60 / `.menu-scrim` 79 / `.menu` 80）。

### 5. 遮挡矩阵（只登记；除 `.menu` 的 `z-index` 外不许动既有样式）

打开面板的前提下，分别打开：

| 场景 | 期望 | 实测填写 |
|---|---|---|
| `ToolPermissionDialog`（Teleport 到 body 末尾，同为 `z-index:80`） | 面板应被盖住或盖住它——**结论必须明确**，不许写「大概」 | |
| 通知中心（880）/ 命令面板（900） | 面板被盖住属正常（层级设计如此） | |
| 会话右键菜单 `.ctx`（200） | 两者可共存，互不遮挡 | |
| `.menu-scrim`（79）与 `ToolPermissionDialog`（80） | 对话框**必须仍可点**（79 < 80，scrim 不许挡弹窗） | |

**若实测证明 `ToolPermissionDialog` 压住账号面板且这会挡住正常操作**：允许**只改** `AppLayout.vue` 里 `.menu` 的 `z-index: 80`（建议 90，仍低于 `.ctx` 200 与通知中心 880），改动后必须复跑动作 3 的 A-1/A-3/A-7。**其余既有样式一个字符都不改**，并在报告里写明改前改后值。

### 6. 遮罩层 `.menu-scrim`（**用户已裁决「需要」，本卡必须实现**）

**唯一合法实现点**：`AppLayout.vue` 里，作为 `.menu` 的**兄弟节点**，插在 L303 `<Transition name="drop">` **之前**：

```vue
<div v-if="ui.user_menu_open" class="menu-scrim" aria-hidden="true" @click="ui.closeUserMenu()" />
```

```css
.menu-scrim {
  position: fixed;
  inset: 0;
  z-index: 79;
  background: transparent;
}
```

硬约束（违反任一条即越界）：

- **类名必须是 `.menu-scrim`**，不许复用 `.scrim`：后者是 ≤768px 抽屉遮罩（L238 绑 `ui.closeSide()`、L386 `z-index:55`、L643 仅移动端 `display:block`），复用会把「关抽屉」和「关菜单」搅在一起。
- `z-index: 79` 是唯一合法值：必须**低于 `.menu` 的 80**（否则盖住菜单，表现为「菜单出来了但点不动」），**高于 `.side` 的 60 与 `.scrim` 的 55**。不许写成 80 / 200 / 880 / 900。
- 背景必须 `transparent`：用户要求「弹窗结构保持原样」，遮罩只负责接点击，**不许**加暗色、模糊、边框、圆角。
- **不许 `Teleport`**（菜单本体也没 Teleport，加了会引入新的层叠上下文，`.menu` 的 `position:fixed` 定位基准会变）。
- 不要 `tabindex`、不要抢焦点、不许做焦点陷阱：焦点管理仍归 L197-L205 的 `watch(() => ui.user_menu_open)`。
- **不许删** L226 `.shell` 上的 `@click="ui.closeUserMenu()"`：遮罩是**多一条**关闭路径，不是替换。

行为代价（**必须写进报告，不许省**）：遮罩是 `inset:0` 全屏层，把 `.side`（60）整块盖住 → 菜单打开期间点侧栏导航，第一次只关菜单、第二次才生效。这是 scrim 的固有代价，属预期；**不要**为此去提 `.side` 的 `z-index`。

### 7. 写报告

`doc/电子规划/p4/report/PET-7-报告.md`，必须含：

- 三条真实原因（照抄上面的「失效的三条真实原因」，并附 `git show HEAD:...AppSidebar.vue` 的原始输出片段，证明不是最近改坏）
- 逐条动作：文件 / 改了什么 / 为什么（本卡预期改动面 = `AppLayout.vue` 的 `.menu-scrim` 两处 + 报告新增）
- A-1 ~ A-8、窄屏 4 步、遮挡矩阵的原始取证
- **`.menu-scrim` 的模板 1 行与样式 1 块的原文**，以及 `getComputedStyle` 的 `zIndex / position / background` 实测三值
- 遮罩的行为代价（点侧栏需两次）已实测确认并写明
- `npm run type-check` 原始输出
- 窄屏若因环境无法构造，写「未实测」而不是「通过」

## 验收（贴原始输出，不许只写「已通过」）

```powershell
# 1. 入口必须是 button 且带 .stop
Select-String -Path frontend\src\components\shell\AppSidebar.vue -Pattern '@click\.stop="ui\.toggleUserMenu'
# 期望：命中 1 次

# 2. 弹窗本体与遮罩：只允许两类差异
git diff -- frontend/src/components/AppLayout.vue
# 期望：A) 新增 .menu-scrim（模板 1 行 + 样式 1 块）
#       B) 可选：.menu 的 z-index 一行（仅动作 5 触发时）
#       除此之外必须零 hunk —— 菜单项 / 菜单模板 / <Transition name="drop"> 一个字都不许变

# 2b. 遮罩唯一实现点（模板 + 样式共 2 处）
Select-String -Path frontend\src\components\AppLayout.vue -Pattern 'menu-scrim'
# 期望：命中 2 次；且 Select-String -Pattern "class=\"scrim\"" 仍是 1 次（没被复用/改名）

# 3. 侧栏上方菜单未被改动
git diff -- frontend/src/components/shell/AppSidebar.vue
# 期望：只有 .acct 那一段（本次修复），无其它 hunk

# 4. 类型检查
cd frontend; npm run type-check
# 期望：0 error

# 5. 改动面
git status --short
# 期望：M frontend/src/components/AppLayout.vue（若触发动作 5 则一并含 AppSidebar.vue）
#       ?? doc/电子规划/p4/report/PET-7-报告.md
```

## 上报（停手，不要自作主张）

- 窄屏抽屉态下账号面板**被抽屉自身裁剪** → 只登记 + 上报，不改 `AppLayout.vue` 的 `.scrim` 绑定，也不去改 `.side__scroll` 的 `overflow`。
- `npm run type-check` 报错 → 贴原始报错停手；**不要**通过加 `as any` 抹平。
- 遮罩只能按动作 6 的唯一写法落。若你判断「必须改 `.scrim`」「必须 Teleport」「必须把 `.menu` 提到 90 以上才成立」→ **停手上报**，给理由与候选，不要自行放宽。
- 发现「原本会弹窗」的其它历史证据（如旧构建产物、旧截图）→ 贴出来，允许修正本卡「既有断线」的结论，但**不许为了自洽去编一段历史**。