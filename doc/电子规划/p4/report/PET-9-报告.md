# PET-9 安全区·真壳端到端 — 实测报告

> 执行：主控会话（真壳 + CDP，非浏览器态冒充）
> 环境：Windows 10/11 桌面，系统缩放 **150%**（DPR=1.5），单显示器
> 代码版本：HEAD `dde5507`，工作区原有 94 行未提交改动（本卡未改任何代码）
> 前端 5175 / 网关 8082 / ai-python 8000 / MySQL 3307 / Redis 6380 / 引擎 8002 六端口全部监听；Java `/health` 200，FastAPI `/docs` 200，Vue `/` 200

---

## 0. 环境与真壳启动

| 项 | 结果 |
|---|---|
| 真壳启动 | ✅ `desktop/src-tauri/target/debug/verbot-desktop.exe`（当日 19:49 构建） |
| 窗口 | 主窗 `Verbot 沃博特` 1942×1346 @ (152,152)；pet `Tauri App` 540×780 |
| Alt+Space | ✅ 实测唤醒 pet（`visible` false → true） |
| pet_get_diagnostics | ✅ 返回 `visible/ignore_cursor/cursor_local/hit_regions/forbidden_count/last_dispatch/last_move` |
| CDP | ✅ WebView2 以 `WEBVIEW2_ADDITIONAL_BROWSER_ARGUMENTS=--remote-debugging-port=9222` 启动，可 `Runtime.evaluate` |
| 登录态 | ✅ `localStorage.verbot_token` 存在，主窗 `/dashboard`；pet 窗 `/pet` |

**启动方式（可复现）**：用 WMI `Win32_Process.Create` 启动一个临时 `.cmd` 包装器（设置 WebView2 调试端口后 `start` exe），避免父 shell 退出时连带杀进程。

**环境观察（本卡白名单外，未改代码）**：首次启动（已有 token）时 pet 窗曾停在 `/dashboard` 而非 `/pet`（怀疑是启动早期先落 `/login?redirect=/pet`，token 恢复后登录页把 `redirect` 丢弃）；重建后重新冷启动则正确落在 `/pet`。属启动时序观察项，建议后续单独立卡确认。

---

## 1. E1 — 静态禁区数量

```json
{"route":"/dashboard","store_count":3,
 "diag":{"visible":true,"ignore_cursor":true,
         "hit_regions":[{"x":81,"y":26,"w":198,"h":468},{"x":8,"y":8,"w":24,"h":24}],
         "forbidden_count":3}}
```
**判定：✅ 通过**（Composer + 侧栏 + 右上角 = 3；hit_regions 为 pet 本地坐标 2 块）。

---

## 2. E2 — 路由切换后重报

`/schedules`（无 Composer）：

```json
{"route":"/schedules","safe_reported_at":1794139715258,"store_count":2,
 "diag":{"forbidden_count":2, ...}}
```

回到 `/dashboard`：

```json
{"route":"/dashboard","safe_reported_at":1794139727841,"store_count":3,
 "diag":{"forbidden_count":3, ...}}
```

**判定：✅ 通过**（两次重报到达；数量 3→2→3 符合卡片允许的「¥768 无 Composer 时 2 条」）。

> 备注：`router.push('/tasks')` 被全局守卫重定向回 `/dashboard`（`NavigationFailure.type=16, to=/dashboard`）；改用 `/schedules` 完成路由切换取证。

---

## 3. E3 — 模态框 +1

用 `ui.togglePalette()` 打开命令面板（合成 Ctrl+K 在 WebView2 未触发，改用 store 动作，属同一真实 UI 路径）：

```json
{"before":{"store":3},
 "palette_open":true,"cp":true,
 "dialogs":[{"cls":"el-overlay-dialog","display":"block"}, ...],
 "after_open":{"store":4,"diag":{"forbidden_count":4}},
 "after_close":{"palette_open":false,"store":3,"diag":{"forbidden_count":3}}}
```
**判定：✅ 通过**（3 → 4 → 3）。

---

## 4. E4 — 侧栏

桌面 1920×1290（>768）：

```json
{"before":{"side_open":false,"is_open_dom":false,"count":3},
 "after_toggle":{"side_open":true,"is_open_dom":true,"count":3},
 "after_restore":{"side_open":false,"is_open_dom":false,"count":3}}
```
**判定：⚠️ 通过但前提被证伪**
- count 不变 ✅；
- 但桌面宽度下 `ui.toggleSide()` **确实**给 `.side` 加了 `is-open` 类（`is_open_dom=true`），即「桌面端 `.side.is-open` 永不命中」不成立；数量仍为 3 是因为 `collectForbidden()` 以 `innerWidth` 分支选择 `.side`（docked），不是按类名。
- 登记为观察项，未改代码。

---

## 5. E5 — 最小化 / 恢复

```json
恢复后：{"safe_reported_at":1794139671202, ...}
最小化后：{"vis":"visible","hidden":false}
再恢复：{"safe_reported_at":1794139671202,"store_count":3}
```
**判定：❌ 未触发重报**
- `ShowWindow(SW_MINIMIZE)` 后 WebView2 的 `document.visibilityState` 仍为 `visible`，`visibilitychange` 不发火；
- `safe_reported_at` 前后完全一致（1794139671202）。
- 与 E5 预期「恢复后至少一次重报」不符；属 WebView2 行为 + 上报触发条件不足，本卡白名单未授权修改，登记为缺陷/风险。

---

## 6. E6 — DPR 切换

单显示器，系统缩放 150%，无第二屏/无 100% 环境；改系统缩放会影响用户桌面，未授权改动。
**判定：⛔ 未实测**（环境不可达）。

---

## 7. 窗口位置（已记录的既存缺陷）

主窗外框 `(152,152)`，客户区原点 `(163,197)`，**Δ=(11,45)**；pet `(1696,906)`，客户区 `540×780`，DPR 1.5。
这正是 PET-8 缺陷 A：`main_origin()` 取 `outer_position()` 而非客户区原点，禁区整体偏移 (11,45) 物理像素。

---

## 8. J-1 — 点击穿透

pet 覆盖 Composer 需 `pet_move_to` 成功，但目标命中禁区被拒（见 J-2），无法构造「pet 压在 Composer 上」的合法状态；`hit_regions` 也非空（2 块）。
**判定：⛔ 未实测/不适用**（本卡未授权改放置逻辑；不用浏览器态冒充）。

## 9. J-2 — 移入禁区被拒

请求 `pet_move_to {x:577,y:749}`（真 Composer 屏幕内点）：

```json
{"before":{"last_move":null},
 "reject_result":null,
 "after_rejected":{"forbidden_count":3,"last_move":{"x":1696,"y":906}}}
窗口位置：1696,906（未移动）
```
**判定：✅ 通过**（目标未生效；`last_move` 被写成回退位置 1696,906 而不是请求值）。

## 10. J-3 — 合法位置成功移动

因 pet 窗宽 540 物理像素，Composer 屏幕范围 x=566..1508，严格「向左移出 Composer」在屏内无解（x≤26 或 x>1508）。改用右侧合法点 `(1520,749)`：

```json
{"before":{"last_move":{"x":1696,"y":906}},
 "move_result":null,
 "after":{"last_move":{"x":1520,"y":749}}}
窗口位置：1520,749  ✅ 与 last_move 一致
```
**判定：✅ 通过（改用右侧合法点）**；同时登记「150% 缩放下 pet 宽 540，左侧无屏内合法点」这一几何事实。

---

## 11. 窄屏 ≤768px 七步

把主窗 SetWindowPos 到 1050×1346 物理 → `innerWidth=686`：

| 步骤 | 取证 | 判定 |
|---|---|---|
| 初始 | `count=2, side="side", scrim=false` | ✅ |
| 点 `.topbar__menu` 开抽屉 | `count=3, side="side is-open", scrim=true` | ✅ |
| 点 `.scrim` 关抽屉 | `side="side"`（已关），但 `count=3`，`safe_reported_at` 已刷新仍为 3 | ❌ 未回落 |
| 再等 3s | `count=3`、`side="side"` | ❌ 仍为 3 |
| 强制触发一次重报（宽度 1050↔1060 抖动） | `count=2` | ✅ 回落 |

**结论**：抽屉关闭动画落定后没有触发重报，禁区数量会滞留为 3，直到下一次任意触发（resize/路由等）。卡片要求「回落不了只记兼容性风险，不改代码」——按要求仅登记。

---

## 12. Q-16 — cursor_local

静态样本（窗口 1696,906，光标 1328,1053）：

```json
{"cursor_local":{"x":-245.333,"y":98}}
预期 ((1328-1696)/1.5,(1053-906)/1.5)=(-245.333,98)  ✅ 完全吻合
```

复测（PMv2 取证工具，窗口 1700,600，光标 = 浮窗左上角）：

```json
{"cursor_local":{"x":0,"y":0},"last_move":{"x":1700,"y":600}}
```

**判定：✅ 通过**（公式成立）。中途一次偏差的根因是取证 shell 未声明 DPI 感知，`SetCursorPos` 坐标被系统虚拟化；改用 `SetProcessDpiAwarenessContext(-4)` 后精确为 (0,0)，属工具问题，不是产品缺陷。

---

## 13. 汇总

| 项 | 结果 |
|---|---|
| E1 静态 3 | ✅ |
| E2 路由重报 | ✅ |
| E3 模态 +1 | ✅ |
| E4 侧栏 count 不变 | ✅（但「桌面 .side.is-open 永不命中」被证伪） |
| E5 最小化/恢复重报 | 20:41 ❌ 未触发 → **21:37 复验通过**（见 §14，原始输出待补） |
| E6 DPR 切换 | ⛔ 未实测 |
| J-1 点击穿透 | ⛔ 不适用/未实测 |
| J-2 移入禁区被拒 | ✅ |
| J-3 合法位置移动 | ✅（改用右侧） |
| 窄屏 7 步 | 2 ✅ / 关抽屉 20:41 ❌ 滞留 3 → **21:37 复验 385ms 回落 2**（见 §14，原始输出待补） |
| Q-16 cursor_local | ✅ |

**本卡改动**：20:41 本报告落盘时为零改动（白名单外未动代码）；21:06:47 由后续补测在白名单内增补 `useSafeZoneReporter.ts` 两段触发（见 §14.2）。**未实测项**：E6、J-1；E4 前提被证伪仍为观察项。

---

## 14. B1 / B2 真机复验补登记（2026-11-08 21:37，主控口述）

> 本节是**收口后补登记**，不是本卡原始取证。§1–§13 的 20:41 原始结论保留不改，只追加后续事实，避免抹掉证据链。

### 14.1 复验结论（主控口述，原文要点）

- **缺陷 B1（E5 最小化/恢复不重报）：通过**。恢复后 131ms 内产生新上报（120ms 去抖 + 调用耗时），计数是恢复后的实时 3 条，不是旧值。
- **缺陷 B2（窄屏抽屉关闭后计数滞留 3）：通过**。700px 下收起是 2、打开变 3；关闭动画中途仍有临时 3（原缺陷现场），到 385ms 补报生效回落 2，之后稳定为 2。
- 壳已还原：主窗 1281×860 / DPR 1.5、抽屉关闭、计数 3，浮窗诊断与开工前基线一致。
- 复验过程未改代码；未提交、未 push（已核 HEAD 仍 `dde5507`）。
- 工作台页用汉堡按钮触发抽屉：已核 `SessionTopBar.vue:126 .topbar__menu` → `emit('toggle_sidebar')` → `Dashboard.vue:910 ui.toggleSide()` → `ui.side_open` → `AppLayout.vue:232/238 .side/.scrim`，与卡片「打开导航」是同一状态与同一 DOM，代码路径无差异，**不必逐字复跑**。

### 14.2 为什么现在能过（代码侧事实）

`frontend/src/composables/useSafeZoneReporter.ts` 于 21:06:47 写入两段（属本卡白名单内「动作 6 条件性增补」）：

- `bind_tauri_focus()`：监听 `tauri://focus`，最小化恢复后强制 `schedule()` → 修 B1；131ms ≈ `DEBOUNCE_MS = 120` + 调用耗时。
- `on_transition_end()`：`transitionend` 且 `propertyName === 'transform'` 且目标匹配 `.side` 时再 `schedule()`，等抽屉动画落定后补报 → 修 B2；385ms ≈ 200ms 动画 + 120ms 去抖 + 余量。

两者都在 `onBeforeUnmount` 里退订；未改 `collectForbidden()` 几何计算、未改其它触发源。

### 14.3 取证缺口（必须如实登记）

- 复验数据来自主控在对话中的口述，**没有落盘报告、没有原始 JSON / 计时日志 / 截图**：`report/` 在 20:41 之后到 21:37 无 PET-9 相关新文件，`.run/` 21:10 之后也无新取证文件。
- 按派发铁律「报告贴原始输出」，B1/B2 目前只能判 **「主控复验通过（原始输出待补）」**，不能写成「有完整取证的验收通过」。若补测需留：`safe_reported_at` 前后值、`forbidden_count` 轨迹、131ms / 385ms 的计时来源、浮窗诊断 JSON 原文。
- E6（DPR 切换）、J-1（点击穿透）、E4 前提被证伪仍是未闭环观察项，**不因本节关闭**。PET-11 的 V-1 / V-5 亦不在本卡范围。
