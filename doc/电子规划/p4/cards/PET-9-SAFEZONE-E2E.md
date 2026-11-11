# PET-9 · 安全区端到端联调（AG-PET-SAFEZONE-E2E）

- 依据：`doc/电子规划/p4/report/PET-3-报告.md` §9-1（≤768px 抽屉 2→3→2 未实测）、§9-2（真机联调未做）、§9-3（`forbidden_to_screen` 只做静态核对）；`report/PET-1-报告.md` §10 Q-16（穿透态 `GetCursorPos` 能否取真实坐标，未确认）
- 仓库：`c:\Users\Lenovo\Desktop\Verbot`
- 前置事实：PET-3 只跑过 Vite 浏览器态，`__TAURI__` 缺失 → `stores/pet.ts::call()` 全程 no-op，**上报链路一次都没真正执行过**。本卡是这条链路的第一次端到端验证。
- 可写路径：
  - `frontend/src/composables/useSafeZone.ts`（仅在动作 6 判定需要时）
  - `frontend/src/composables/useSafeZoneReporter.ts`（仅在动作 6 判定需要时）
  - `doc/电子规划/p4/report/PET-9-报告.md`（新建）
- 禁止：
  - 改 `desktop/src-tauri/**`（缺陷 A/B 归 PET-8；本卡只观测，不调参）
  - 改 `frontend/src/views/PetWindow.vue`、`components/pet/**`（命中区归 PET-2/PET-10）
  - 改 `AppLayout.vue`（除"确认 `<SafeZoneReporter />` 已挂载"这一条只读核对）
  - 在前端加 `+11` / `+45` 之类补偿量来"凑"对结果
- 交付物：`doc/电子规划/p4/report/PET-9-报告.md`

## 现状（先核实，别按文档写）

| 位置 | 当前事实 | 结论 |
|---|---|---|
| `components/shell/SafeZoneReporter.vue` | 两行逻辑 + `display:none` 的 `<span class="szr">` | 纯副作用组件 |
| `AppLayout.vue` L357-L358 | 已挂载 `<SafeZoneReporter />` | ✅ 入口在 |
| `useSafeZone.ts` L18-L29 `SELECTORS` | `sidebar_open:'.side.is-open'` / `sidebar_docked:'.side'` / `composer:'.composer'` / `dialog:'[role="dialog"]'` / `subtitle:'.tts-subtitle'` | 5 类，字幕类全仓 0 命中 |
| `useSafeZone.ts` L32-L37 | `COMPOSER_TOP_GAP=24`、`TITLEBAR_SLOT=240×48`、`MIN_VIEWPORT_W=640`、`MIN_VIEWPORT_H=480` | 极小窗口只报 composer + dialog |
| `useSafeZone.ts` L126-L149 `collectForbidden()` | 顺序 Composer → 模态框 → 左侧栏 → 右上角 → 字幕条 | >768px 时恒 **3 条** |
| `useSafeZoneReporter.ts` L22/L59-L63 | `DEBOUNCE_MS=120`，去抖后 `flush()` | |
| `useSafeZoneReporter.ts` L65-L112 | 触发：`resize` / `visibilitychange` / 路由 `afterEach` / `watch(ui.side_open)` / DPR `matchMedia` / `MutationObserver(childList+class+style)` / 首次挂载 | **无 `ResizeObserver`** |
| `stores/pet.ts` L94-L104 | `report_safe_zones()` 成功后写 `safe_reported_at` 与 `forbidden_count` | 可作为前端侧计数器 |
| `pet.rs` L380-L395 | `pet_report_safe_zones` **只存不校验** | 避让发生在 `pet_move_to` / `on_pet_moved` |
| `pet.rs` L469-L488 | `pet_get_diagnostics()` 返回 `forbidden_count` | 联调的唯一观测口 |
| `pet.rs` L210-L255 `start_hit_test` | 每 60ms `GetCursorPos` → 减 `outer_position` → 除 `scale_factor` | Q-16 的观测对象 |

## 动作

### 1. 起真实壳（前置，必须先完成）

```powershell
# 终端 A
cd frontend; npm run dev
# 终端 B（依赖 A 的 5175）
cd frontend; npm run tauri dev
# 期望：出现 main + pet 两个窗口；Console 无红字
```

- 若 `npm run tauri dev` 因权限/端口失败，先用 `scripts/desktop.ps1 status` 取证再排查，**不许**退回浏览器态并声称已联调（PET-3 的坑就在这）。
- 记录基线：`Get-Process verbot` / 窗口标题、`desktop/src-tauri/src/pet.rs` 的常量、当前系统缩放。

### 2. 上报链路 E1 ~ E6（每项都要贴 `pet_get_diagnostics` 的原始 JSON）

在**主窗口** DevTools / CDP 里执行：`await __TAURI__.core.invoke('pet_get_diagnostics')`。

| 编号 | 操作 | 通过标准 |
|---|---|---|
| E1 | 首次启动，等 1s | `forbidden_count == 3`（composer + `.side` + 右上角 240×48） |
| E2 | 路由切到 `/tasks` 再回 `/chat` | 两次上报都到达（`safe_reported_at` 刷新）；count 仍合理（切页瞬间 composer 缺失时可为 2，属正常） |
| E3 | 打开命令面板（`[role="dialog"]` 出现） | count **+1**；关闭后回落 |
| E4 | 收起/展开侧栏（>768px 为常驻，无变化） | count 不变；**同时登记**：桌面端 `sidebar_open` 永不命中，属预期（PET-3 §8-4） |
| E5 | 主窗口最小化再恢复 | 恢复后有至少一次重报（`visibilitychange` 路径）；count 正确 |
| E6 | 系统缩放在两档间切换（若可），或拖动主窗口到另一块不同 DPI 的屏 | `bind_dpr()` 重建 query 后仍能重报；`scale` 值等于当前 `devicePixelRatio` |

> 观测技巧：`forbidden_count` 只有条数没有内容。若要看矩形，在 DEV 下读 `console.info` 那条 `JSON.stringify` 输出（`useSafeZoneReporter.ts` L50-L55），或临时用 CDP 执行 `useSafeZone` 的 `collectForbidden()`（注意它未挂到 `window`，需通过 Vue 组件实例，成本高；优先用 console 证据）。

### 3. 避让端到端 J-1 ~ J-3

| 编号 | 步骤 | 通过标准 |
|---|---|---|
| J-1 | 读取 composer 的屏幕物理矩形（主窗口客户区原点 + 元素 `getBoundingClientRect()` × DPR） | 得到一个明确的 `(x,y)` |
| J-2 | `__TAURI__.core.invoke('pet_move_to', { x, y, duration_ms: 400 })` 指向 composer 内 | 被拒；日志 `[pet] pet_move_to 目标命中禁区，回退到上一个合法位置`；窗口不动 |
| J-3 | 再把 `x` 沿屏幕向左移出 composer 宽度 | 成功移动；`last_move` 等于目标 |

> 若 J-2 不拒 → 先判断是"上报没到"（E1 失败）还是"换算偏移"（PET-8 缺陷 A）。**不要在本卡调偏移**，把两条证据分别贴出来交给 PET-8/主控。

### 4. ≤768px 抽屉 2→3→2（PET-3 的环境阻断，本卡在真机可解）

真机下窗口宽度可自由调整，因此这是**必测项**，不再是"无法构造"：

1. 把主窗口宽度拖到 700px（<768），等 500ms；
2. 抽屉收起：`forbidden_count` 应为 **2**（composer + 右上角）；
3. 点 `.mbar__btn[aria-label="打开导航"]` 展开 `.side.is-open`：应为 **3**；
4. 点遮罩 `.scrim` 关闭：回到 **2**。

同时登记：宽度继续缩到 <640 或高度 <480 时走 `tiny` 分支，只报 composer + dialog。

### 5. Q-16：穿透态能否取到真实光标坐标（`pet.rs` L210-L255）

| 编号 | 步骤 | 通过标准 |
|---|---|---|
| Q16-1 | 把浮窗移到屏幕中央，先让它全穿透（`pet_report_hit_regions({regions: []})`） | `ignore_cursor == true` |
| Q16-2 | 真实移动鼠标到浮窗区域内（不是点，移动即可），等 ≥200ms | `cursor_local` 随光标变化且数值合理（落在 `0..360 / 0..520` 左右） |
| Q16-3 | 再把鼠标移到浮窗外的桌面 | `hit == false`，`ignore_cursor == true`，不发生"点不动"死区 |

> 结论必须明确写"能/不能"。若 `cursor_position()` 在穿透态返回 `None` 或旧值，属**已知实现风险**，只登记 + 上报，不在此卡改 Rust。

### 6. 尺寸变化盲区（判定是否需要补 `ResizeObserver`）

`useSafeZoneReporter` 只监听 `resize` / `MutationObserver(class|style)`。构造一个"元素尺寸变了但 class/style 没变、窗口也没 resize"的场景（例：命令面板内切换 tab 导致高度变化），观察是否漏报：

- 若漏报且会造成浮窗压住内容 → 允许在 `useSafeZoneReporter.ts` **新增一个** `ResizeObserver` 观察 `collectForbidden()` 用到的元素（`composer`、`[role="dialog"]`、`.side`），回调统一走 `schedule()`（120ms 去抖复用），并在 `onBeforeUnmount` 里 `disconnect()`。
- 若未构造出该场景 → 写"未构造"，**不要**为了好看提前加观察者（会引入额外重报噪音）。

### 7. 写报告

`doc/电子规划/p4/report/PET-9-报告.md`，必须含：

- 环境：`npm run tauri dev` 的进程/版本/系统缩放/窗口尺寸；
- E1~E6、J-1~J-3、Q16-1~Q16-3、≤768px 四步，每项贴原始输出或 JSON；
- 与 PET-3 §8 九条漂移的对账（哪些在本卡被证实、哪些被推翻）；
- 明确声明：`forbidden_to_screen` 的**换算正确性**归 PET-8，本卡只证明"数据能到、能起作用"。

## 验收（贴原始输出）

```powershell
# 1. 前端类型检查（本卡预期零改动或只加一个 observer）
cd frontend; npm run type-check

# 2. 改动面（预期：只有报告；若动作 6 触发，允许 useSafeZoneReporter.ts 一处）
git status --short
git diff --stat -- frontend/

# 3. 关键断言：上报调用存在且参数名与 Rust 一致
Select-String -Path frontend\src\stores\pet.ts -Pattern "pet_report_safe_zones" -Context 0,6
# 期望：origin/scale/viewport/forbidden 四个 key 逐字对上 pet.rs L380-L395

# 4. Rust 侧未被改动（本卡禁写）
git diff --stat -- desktop/
# 期望：空
```

## 上报（停手，不要自作主张）

- E1 失败（`forbidden_count` 恒 0）→ 先区分「`__TAURI__` 缺失 / 命令未注册 / 参数名不匹配」，三类证据分别贴；**不要**改成浏览器态 mock 冒充。
- J-2 误拒或漏拒 → 交给 PET-8，本卡只贴证据。
- ≤768px 下 2/3/2 与预期不符 → 只登记 + 上报，**不改选择器**（会破坏 PET-3 已验收的 >768px 三档）。
- Q-16 若证明"穿透态取不到真实坐标" → 这会影响 `ignore_cursor` 的整个设计前提，立即停手上报主控，不要自行改成"仅命中区窗口"之类的方案。
- 任何一项无法构造 → 写「未实测」，**不得**用静态阅读替代运行时结论。