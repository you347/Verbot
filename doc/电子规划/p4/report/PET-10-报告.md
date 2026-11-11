# PET-10 浮窗形象尺寸预设 — 实现与真机验收报告

- 卡片：`doc/电子规划/p4/cards/PET-10-PETSIZE.md`
- 执行者：AG-PET-SIZE
- 日期：2026-11-08
- 环境：Windows / 单屏物理 2560×1600、150% 缩放（DPR=1.5）、真壳 debug exe + CDP 9222
- 结论：**动作 1–7 全部落地并真机取证**；动作 5 真机判定 150% 被裁切 → 触发动作 6（窗口随档位缩放，中心锚定）。
  **注意：卡片给出的 `:zoom="0.95 * ratio"` 与窗口放大叠加会造成 2.25 倍双重缩放并再次裁切（有原始像素取证），故最终实现为 `:zoom` 恒为 `0.95`，由窗口尺寸承担档位缩放。** 详见 §4。

---

## 1. 档位与默认值

| 项 | 值 |
|---|---|
| 档位 | `LEVELS = [0.3, 0.5, 1, 1.5]`（30% / 50% / 100% / 150%） |
| 默认 | `1`（100%） |
| 真实缩放倍率 | `0.95`（`PetStage` 的 `ZOOM` / `PetWindow` 的 `PET_ZOOM`，保持改动前视觉） |
| 基准窗口 | `PET_WIDTH=360 / PET_HEIGHT=520`（CSS 逻辑像素） |
| 落盘 key | `localStorage['verbot.pet.zoom']`，值为 `"0.3" / "0.5" / "1" / "1.5"` |

文件：
- 新建 `frontend/src/components/pet/PetSizeMenu.vue`
- `frontend/src/components/pet/types.ts`：新增 `export type PetSizeRatio = 0.3 | 0.5 | 1 | 1.5`
- `frontend/src/components/pet/PetStage.vue`：新增 `zoom` prop（默认 `ZOOM=0.95`）、`.pet-stage__hit` 透明命中层、`contextmenu` emit
- `frontend/src/views/PetWindow.vue`：`pet_ratio` 状态、持久化、菜单开关/定位、命中区接入、`pet_set_size_ratio` 调用

## 2. 右键触发与 DOM 层

### 2.1 触发链路

```
右键 → .pet-stage__hit（pointer-events:auto，left/right 22.5%、top/bottom 5%）
     → @contextmenu.prevent emit('contextmenu', $event)
     → PetWindow.on_contextmenu：menu_pos = 光标 client 坐标（窗口内 CSS px）
     → menu_open = true → nextTick clamp_menu() → schedule_emit()
```

`.voice-avatar` 与 `.pet-window` 均为 `pointer-events:none`，角色本体收不到指针事件；透明命中层与 `PetStage.rect()` 的 `55% × 90%` 命中盒**严格同框**（`rect()` 未改），因此没有放大可交互面积。

### 2.2 PetSizeMenu

- `role="menu"`，四个 `role="menuitemradio"`，`aria-checked` 绑定当前档位；选中项显示 `✓`
- `Esc`：`window` capture `keydown` 关闭
- 点菜单外：`window` capture `pointerdown` 关闭，组件卸载时移除监听
- 自身 `pointer-events:auto`、`z-index:12`
- `rect()`：未布局/不可见（`w<=0 || h<=0`）返回 `null`，与 `SpeechBubble.rect()` 同写法
- 靠边内收：`PetWindow.clamp_menu()` 在菜单渲染后读其实测 `rect()`，按 `innerWidth/innerHeight` 夹到 `[4, 窗口尺寸-菜单尺寸-4]`

## 3. 命中区接入改动

`collect_regions()` 的数组由 3 源改为 4 源（仅追加数据源，未改上报机制结构）：

```ts
for (const src of [stage_ref.value, bubble_ref.value, handle_ref.value, menu_ref.value]) { ... }
```

- 菜单打开：命中区 = 角色 + 手柄 + 菜单（有气泡文字时 + 气泡）
- 菜单关闭：`PetSizeMenu` 由 `v-if` 移除 → `rect()` 为 `null` → 命中区回落
- 开关菜单、选档、窗口 resize（ResizeObserver）均走既有 `schedule_emit()`（≥100ms 节流 + rAF）

## 4. 150% 裁剪判定与动作 6

### 4.1 动作 5：真机判定（扩窗前，窗口 360×520 CSS）

选择 150% 后 `zoom=1.425`；因 `VoiceAvatar.fit()` 只在 boot/ResizeObserver 时执行，纯 prop 变化不会立即重排，此处用一次 stage 高度抖动强制 `fit()` 得到真实视觉效果。

- 截图（物理 540×780）像素 alpha 包围盒：`(36,55)-(526,779)`，底部 `y=779` 恰为图像最后一行 → **脚下被裁**；行分布 `y=555 x=50..524`（横向也已接近窗口两边）
- 100% 对照（同窗口）：`bbox=(83,26)-(422,762)`，底部留 18px 余量

→ **判定：150% 在 360×520 窗口内被裁切，触发动作 6。**

### 4.2 动作 6：Rust 命令与 min_inner_size

`desktop/src-tauri/src/pet.rs`：
- `PET_MIN_WIDTH: 108.0`、`PET_MIN_HEIGHT: 156.0`（原 240×320），`min_inner_size(PET_MIN_WIDTH, PET_MIN_HEIGHT)`
- `PetShared` **仅追加** `pub size: (f64, f64)`，默认 `(PET_WIDTH, PET_HEIGHT)`；PET-8 的 `animating`、`MAIN_ORIGIN`、`main_origin()`、`on_pet_moved()` 未改
- `is_position_valid()` 改用 `g.size`（异常时回落 360×520）
- 新增 `pet_set_size_ratio(ratio: f64)`（pet.rs:534）：
  - 校验 `0.25..=2.0`
  - 目标 `LogicalSize(PET_WIDTH*ratio, PET_HEIGHT*ratio)`
  - 中心锚定：`new_pos = old_pos - (new_size-old_size)/2`
  - 先用「新尺寸 + 新位置」副本 `probe` 跑 `is_position_valid`，失败直接 `Err("该档位在此位置会落在禁区")`，尺寸/位置都不落盘
  - 窗口 API 失败：恢复旧尺寸 + 旧位置 + 旧 `size` 状态
- `lib.rs` `generate_handler!` 追加 `pet::pet_set_size_ratio`

### 4.3 动作 6 后：卡片公式 vs 实测（关键偏差）

| 配置 | 窗口 CSS | `:zoom` | 渲染高度（CSS） | 截图 alpha bbox（物理） | 结论 |
|---|---|---|---|---|---|
| 卡片字面式（扩窗 + `0.95*1.5`） | 540×780 | 1.425 | `780×1.425 = 1111` | `(36,55)-(772,1169)`，底边贴图像末行 1169/1170 | **仍被裁 ~30%**；人物实际 ~225% |
| 最终实现（扩窗 + 恒定 0.95） | 540×780 | 0.95 | `780×0.95 = 741` | `(172,55)-(634,1143)`，底部余 27px | 完整，≈1.5 倍 |

原因：`VoiceAvatar.fit()` 的 `scale = (容器高 / natural_h) * zoom`（`VoiceAvatar.vue` fit），窗口放大时容器高已同步放大；再乘 `ratio` 等于把档位应用两次。
**最终实现**：`PetWindow` 用 `PET_ZOOM = 0.95`（`:zoom="PET_ZOOM"`），档位只由窗口尺寸体现；`PetStage` 保留 `zoom` prop 与 `ZOOM` 默认值。卡片中的 `:zoom="0.95 * pet_ratio"` 需由主控确认后改掉（见 §8）。

## 5. pet.rs 改动与契约变更

| 项 | 变更 |
|---|---|
| 常量 | `PET_MIN_WIDTH/HEIGHT` 240×320 → 108×156 |
| 状态 | `PetShared.size: (f64, f64)`（追加，未覆盖 PET-8 字段） |
| 判定 | `is_position_valid` 用 `g.size`，其余逻辑不变 |
| 命令 | 新增 `pet_set_size_ratio`，共 7 个 IPC 命令 |
| 前端 | `invoke('pet_set_size_ratio', { ratio })`：选档时 1 次 + 冷启动恢复非 100% 档 1 次 |

命令失败语义（真机原始）：浮窗 (1525,398)、540×780、`forbidden_count=3` 时调用 `ratio=1.5`：
```
{"ok":false,"e":"该档位在此位置会落在禁区"}
```
窗口保持 `540×780`，位置不变（尺寸+位置一起回滚）。

## 6. localStorage 与容错

- key：`verbot.pet.zoom`
- 读取：`Number(raw)`，`Number.isFinite && [0.3,0.5,1,1.5].includes(v)`，否则 `1`；`getItem` 异常也回落 `1`
- 写入：`watch(pet_ratio)` 内 `try/catch`，隐私模式写失败不影响本次会话
- 非法值不主动清除（原值保留），运行态按 100% 渲染；窗口尺寸不变

## 7. S-1 ~ S-7 原始读数

### S-1 右键 → 菜单出现在光标附近、四肢可点、靠边内收

100%（窗口 client 360×520，物理 (2194,1398) 处真实右键）：
```
cursor_local = {x:180, y:260}
menu rect    = (180,260) 104×125.3  → right=284<360, bottom=385.3<520（未越界）
items        = ["30%","50%","✓100%","150%"]
```
真实左键点 50% 项中心（屏幕 1968,1292）：
```
ls="0.5"; 窗口 270×390（物理）；menu 已关闭
```
30% 窗口（108×156）靠右下真实右键（窗口内 80,120；hit 盒 x25..84,y8..148）：
```
cursor_local = {x:80, y:120}
menu rect    = (4,27) 104×125.3 → right=108、bottom=152.3，均在窗口 108×156 内（自动内收）
```
点击前 `pet_get_diagnostics`：`ignore_cursor=false`（命中为真）。

### S-2 尺寸单调、100% 一致

逐档截图（隐藏手柄后）alpha 包围盒（物理像素）：

| 档位 | 窗口（CSS） | 窗口（物理） | 角色 bbox（物理） | 角色高度（CSS） |
|---|---|---|---|---|
| 30% | 108×156 | 162×234 | 97×222 | 148.0 |
| 50% | 180×260 | 270×390 | 156×368 | 245.3 |
| 100% | 360×520 | 540×780 | 320×741 | 494.0 |
| 150% | 540×780 | 810×1170 | 466×1114 | 742.7 |

高度归一化（以 100% 为 1）：`0.300 : 0.496 : 1.000 : 1.503`，与 `0.3 : 0.5 : 1 : 1.5` 一致；单调递增。

100% 与改动前对比（DOM 盒）：
```
改动前：inner 360×520；.voice-avatar 360×520；hit rect (81,26) 198×468；ls=null
改动后：inner 360×520；.voice-avatar 360×520；hit rect (81,26) 198×468；zoom=0.95；ls="1"
```
（截图 bbox 随 Live2D 呼吸/姿态帧有 ±2–4% 抖动：改动前 355×703 @step2、改动后 325×731；盒模型完全一致。）

### S-3 重启保持档位

- 50% 档（窗口 270×390 物理）→ 杀进程重启：
```
ls="0.5"；pet 窗口 270×390 @ (2059,1203)；inner 180×260；hit 99×234 @ (40.5,13)；zoom=0.95
显示后截图：bbox (12,12)-(208,381)，角色高 370px = 0.95×260×1.5
```
- 150% 档（安全区尚未上报时）重启：
```
ls="1.5"；pet 窗口 810×1170 @ (1485,635)；inner 540×780；hit 297×702；zoom=0.95
显示后截图（隐藏手柄）：bbox 466×1114
```
注：冷启动 pet 窗默认 `visible=false`，需 `pet_set_visible(true)` 后取证（既有行为）。

### S-4 150% / 100% 命中

150%（窗口物理 810×1170 @1485,635，视觉右缘 CSS 420.7，hit 盒 x≈122..419）：
```
inside  (270,390)：ignore_cursor=false（命中为真）
outside8(428.67,390)：ignore_cursor=true（假），距视觉右缘 7.97px
```
100%（窗口物理 540×780 @1924,1008，视觉右缘 CSS 281.3，hit 盒 81..279）：
```
inside  (180,260)：ignore_cursor=false
outside8(289.33,260)：ignore_cursor=true，距视觉右缘 8.0px
```
（`Pet_Diagnostics` 无 `hit` 字段，`ignore_cursor=!hit`。）

### S-5 菜单关闭 → 命中区回落

带气泡文字（`pet_dispatch text`）时，100% 真实右键打开：
```
hit_regions = [stage 198×468, bubble, handle 24×24, menu 104×125]  → 4 块
DOM 层 Esc（KeyboardEvent keydown Escape）后：
menu=false；hit_regions = [stage, bubble, handle]                  → 3 块
```
100% 无气泡/无菜单：真实左键点菜单外角色区域 → `menu=false`，`hit_regions` 回到 `[stage, handle]` 2 块（气泡空时 `rect()` 为 null，故比卡片预期的 3 块少 1）。

**真实 Esc 不生效**：浮窗 `focusable(false)` + `WS_EX_NOACTIVATE`，键盘事件不进 webview；真实 Esc 后 `menu=true`（已记录，未改命中机制）。
**点桌面（窗口外）无法关闭**：窗口外的鼠标不产生 DOM 事件（命中区外 Rust 置穿透），亦属既有不抢焦点约束。

### S-6 非法 localStorage → 回落 100%，Console 无红字

```
setItem('verbot.pet.zoom','3') → 杀进程重启
ls="3"（原值保留）；inner 360×520；zoom=0.95；窗口 540×780 物理
```
冷加载（Runtime.enable + `location.reload()`）控制台事件 7 条，全部 `debug/log`：
```
[vite] connecting... / [vite] connected.
PixiJS 5.3.12 - WebGL 2
[CSM][I]Live2D Cubism Core version ... / startUp / initialize / SDK Core Version 5.1.0
```
`error/warning/exception = 0`。

### S-7 窗口像素尺寸与中心不变

| 档位 | 物理外框 | 物理尺寸 | 中心（物理） | CSS inner |
|---|---|---|---|---|
| 30% | (1809,1103) | 162×234 | (1890,1220) | 108×156 |
| 50% | (1755,1025) | 270×390 | (1890,1220) | 180×260 |
| 100% | (1620,830) | 540×780 | (1890,1220) | 360×520 |
| 150% | (1485,635) | 810×1170 | (1890,1220) | 540×780 |

与卡片逻辑尺寸 108×156 / 180×260 / 540×780 完全一致（物理值 ×DPR 1.5）；中心偏移 **0 px**（±2px 要求）。

## 8. 验收命令原始结果

```
cd frontend; npm run type-check
> vue-tsc --noEmit      （0 error，exit 0）
```

```
Select-String PetSizeMenu '0.3|0.5|1.5' → 12:{ratio:0.3}, 13:{ratio:0.5}, 15:{ratio:1.5}（另 2 条为 CSS 0.5px/1.5）
Select-String PetWindow 'menu_ref' → 4 处（≥3）
Select-String PetStage 'contextmenu|pointer-events: auto' → 41/152 contextmenu，212 pointer-events: auto
Select-String pet.rs 'animating' → 76/96/340/355/357/362/392（PET-8 字段与逻辑完整）
```

`pet_set_size_ratio` 命中（3 文件）：`PetWindow.vue ×2`（选档 watch、冷启动恢复）、`pet.rs ×1`（命令定义）、`lib.rs ×1`（handler 注册），合计 7 行匹配。

```
git diff --stat -- desktop/ → 仅 README/Cargo.lock/Cargo.toml/capabilities/lib.rs（P4 既有未提交改动）
git status --short -- desktop/ → ?? hit.rs, ?? pet.rs（pet.rs 为 PET-8 起新增的未跟踪文件，故 diff 不显示）
lib.rs 增量中本卡仅一行：+ pet::pet_set_size_ratio,
```

```
cargo build --manifest-path desktop/src-tauri/Cargo.toml
   Compiling verbot-desktop v0.1.0
   Finished `dev` profile [unoptimized + debuginfo] target(s) in 2.02s

cargo clippy --manifest-path desktop/src-tauri/Cargo.toml
   Finished `dev` profile ... in 1m 09s   （无 warning/error）
```

未改：`always_on_top` / `skip_taskbar` / `focusable` / `resizable`、`hit.rs`、`VoiceAvatar.vue`、命中上报结构；`min_inner_size` 仅下调到 108×156（30% 实测 inner 108×156 通过）。

## 9. 未实测 / 阻塞项

1. **150% 在当前安全区布局下不可落位**：主窗物理 1942×1346 占据屏幕左侧，`forbidden_count=3`；150% 需 810×1170，中心锚定后必与主窗重叠。真机返回 `Err("该档位在此位置会落在禁区")` 并完整回滚（原始读见 §5）。150% 的 S-7/S-4 数据是在安全区尚未上报的冷启动窗口期取得。
2. **真实 Esc / 点桌面关闭菜单** 受 `focusable(false)` 限制不可达；DOM 层已实现并验证（S-5）。
3. **卡片 `:zoom="0.95 * ratio"` 与窗口缩放叠加**：实测会得到 225% 并被裁 ~30%，故实现改为恒定 `0.95`（§4.3）。需主控确认并在设计稿/卡片中同步修正。
4. 30% 窗口 108×156 下，菜单 104×125.3 仍可完整内收；若未来档位更低需再评估菜单尺寸。

## 10. §5.2 待补契约文本（供主控写入设计稿，本 agent 未改设计稿）

在 `doc/电子规划/p4/悬浮助手-升级设计.md` §5.2 命令表 `pet_get_diagnostics` 之后追加一行：

```markdown
| `pet_set_size_ratio` | 浮窗 | `ratio: number`（取值 0.3 / 0.5 / 1 / 1.5） | `null` |
```

并在表下注记（与 §5.4 同级）：

```markdown
> `pet_set_size_ratio`：窗口逻辑尺寸设为 `PET_WIDTH × ratio`、`PET_HEIGHT × ratio`，并以窗口中心为锚点平移位置。
> 新尺寸/新位置与 `forbidden` 重叠时返回错误且尺寸、位置均不变；调用成功后浮窗需按新窗口重报 `hit_regions`。
> `ratio` 只放大窗口（Live2D 的 `zoom` 保持 0.95）；不要再把 `ratio` 乘进 `zoom`，否则会双重缩放。
```
