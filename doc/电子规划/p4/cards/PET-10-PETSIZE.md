# PET-10 · 浮窗形象尺寸预设（AG-PET-SIZE）

- 依据：用户在 2026-11-04 明确需求「我希望可以右键形象改大小添加 30%，50%，100%，150%。默认 100%」
- 仓库：`c:\Users\Lenovo\Desktop\Verbot`
- 前置事实：
  - 全仓 grep `zoom|scale|setSize|pet_set_` 只有两处尺寸相关：`components/VoiceAvatar.vue` 的 `zoom` prop（默认 `0.55`）与 `components/pet/PetStage.vue` 的 `const ZOOM = 0.95`（L36）；**没有任何窗口尺寸调整代码**，功能确实为空。
  - 浮窗**完全没有右键菜单**：`frontend/src` 里 `contextmenu` 仅存在于 `AppSidebar.vue`（会话菜单）与 `ComposerBar.vue`（麦克风），`pet/**` 零命中。
  - 窗口尺寸是 Rust 常量：`PET_WIDTH 360.0 / PET_HEIGHT 520.0`、`min_inner_size(240.0, 320.0)`、`resizable(false)`（`pet.rs` L30-L33、L139-L143）。
- **用户裁决（2026-11-05）：允许改 `pet.rs` / `lib.rs`**。授权范围与前置条件见动作 6
- 可写路径：
  - `frontend/src/components/pet/PetStage.vue`
  - `frontend/src/components/pet/PetSizeMenu.vue`（新建）
  - `frontend/src/views/PetWindow.vue`
  - `frontend/src/components/pet/types.ts`（新增类型）
  - `desktop/src-tauri/src/pet.rs` + `desktop/src-tauri/src/lib.rs`
    - **仅当动作 5 实测判定 150% 被裁切时**才动；已获授权，不必再等裁决
    - **必须 PET-8 合入之后串行**（同文件，见「禁止」段）
  - `doc/电子规划/p4/report/PET-10-报告.md`（新建）
- 禁止：
  - 改 `components/VoiceAvatar.vue`（只许**传参**，不许动它的既有行为）
  - 改命中区上报机制（`PetWindow.vue` 的 `collect_regions / emit_regions / schedule_emit` 结构保持原样，只允许追加数据源）
  - 改 `always_on_top / skip_taskbar / focusable / resizable` 一律不动
  - 与 PET-8 并发（两卡都碰 `pet.rs`）；**不许**覆盖 PET-8 已加的 `PetShared.animating`
- 交付物：`doc/电子规划/p4/report/PET-10-报告.md`

## 现状（先核实，别按文档写）

| 位置 | 当前事实 | 结论 |
|---|---|---|
| `PetStage.vue` L36 | `const ZOOM = 0.95`，写死传给 `VoiceAvatar :zoom="ZOOM"`（L141） | 唯一可调的视觉倍率 |
| `VoiceAvatar.vue` | `zoom` prop 默认 `0.55` | 只接参，不需改 |
| `PetStage.vue` L108-L121 `rect()` | `root.getBoundingClientRect()` × `0.55` 宽 / `0.9` 高、居中 | **命中区随 DOM 盒子走，不随 `zoom` 走** |
| `PetWindow.vue` L97-L104 `collect_regions()` | 只汇总 `stage_ref / bubble_ref / handle_ref` 三个 `rect()` | 新增菜单必须接进来，否则**点不到** |
| `PetWindow.vue` L117-L131 `schedule_emit()` | rAF + 100ms 最小间隔，值变才发 | 菜单开关要触发一次 |
| `PetWindow.vue` L261-L262 | `.pet-window { pointer-events: none }` | 子元素必须显式 `auto` 才收得到事件 |
| `DragHandle.vue` L109 | `pointer-events: auto` | 说明"显式 auto"是本仓既有做法 |
| `SpeechBubble.vue` L57 | `pointer-events: auto`；空态 L70 回 `none` | 同上 |
| `PetStage.vue` L187-L192 | `:deep(.voice-avatar){ pointer-events:none }` | 舞台上**没有**任何节点收鼠标事件 |
| `pet.rs` L277-L299 | `is_position_valid` 用 `PET_WIDTH * scale` 造矩形 | 窗口若变尺寸，这里必须跟着变，否则禁区判定失真 |

## 动作

### 1. 复核（只读）

```powershell
# 有尺寸/缩放代码吗（预期：只有 VoiceAvatar zoom 与 PetStage ZOOM）
Get-ChildItem frontend\src -Recurse -Include *.vue,*.ts | Select-String -Pattern 'setSize|set_size|zoom'
# 有右键菜单吗（预期：pet 目录零命中）
Get-ChildItem frontend\src\components\pet, frontend\src\views\PetWindow.vue -Recurse | Select-String -Pattern 'contextmenu'
```

### 2. 新建 `PetSizeMenu.vue`

- props：`modelValue: number`（档位值）、`open: boolean`
- emits：`update:modelValue`、`close`
- 档位常量：`const LEVELS = [0.3, 0.5, 1, 1.5] as const`，显示文案 `30% / 50% / 100% / 150%`
- 结构：`<div class="pet-size" role="menu">` + 四个 `<button role="menuitemradio" :aria-checked>`；当前档位打勾
- 交互：`Esc` 关闭；`pointerdown` 在菜单外关闭（用 `capture` 监听 `window`，卸载时移除）；点击档位 → `emit('update:modelValue')` + `emit('close')`
- **样式必须自带 `pointer-events: auto`**（父级 `.pet-window` 是 `none`）
- 暴露 `rect(): Rect | null`，用 `getBoundingClientRect()`，`w/h <= 0` 返回 `null`（照 `SpeechBubble.vue` 的写法）

### 3. `PetStage.vue`：让形象收得到右键

- 新增 prop `zoom?: number`（默认 `0.95`），把 L141 的 `:zoom="ZOOM"` 改成 `:zoom="zoom"`，**保留** `ZOOM` 作为默认值来源。
- 新增一层覆盖在角色命中区上的透明壳：

```vue
<div
  class="pet-stage__hit"
  @contextmenu.prevent="emit('contextmenu', $event)"
/>
```

```css
.pet-stage__hit {
  position: absolute;
  left: 22.5%; right: 22.5%;   /* 与 rect() 的 55% 宽对齐 */
  top: 5%; bottom: 5%;         /* 与 rect() 的 90% 高对齐 */
  pointer-events: auto;
  background: transparent;
}
```

- 为什么要这一层：`.pet-window` 是 `pointer-events:none`，`.voice-avatar` 也是 `none`，**不加这层，右键事件永远不会进到 DOM**（Rust 只负责把窗口从"穿透"切到"可交互"，不负责把事件送给某个 Vue 节点）。
- 该层与 `rect()` 输出的命中区严格同框，因此不会扩大可交互面积。

### 4. `PetWindow.vue`：集成菜单 + 命中区 + 持久化

1. `const pet_ratio = ref<number>(read_ratio())`，`read_ratio()`：读 `localStorage['verbot.pet.zoom']`，`Number.isFinite` 且属于 `[0.3,0.5,1,1.5]` 才采用，否则 `1`。
2. `watch(pet_ratio, v => { localStorage.setItem('verbot.pet.zoom', String(v)); schedule_emit() })`。
3. `const menu_open = ref(false)`、`const menu_pos = reactive({ x: 0, y: 0 })`；`on_contextmenu(e)` 记录 `e.clientX/e.clientY`（窗口内坐标）并置 `menu_open = true`，随后 `schedule_emit()`。
4. `menu_ref` 接入 `collect_regions()`：`for (const src of [stage_ref, bubble_ref, handle_ref, menu_ref])` —— **这是本卡最容易漏的一步**，漏了菜单在真机上完全点不动（表现为"菜单出来了但点不动/点了没反应"）。
5. 模板追加：

```vue
<PetSizeMenu
  ref="menu_ref"
  v-model="pet_ratio"
  :open="menu_open"
  :style="{ left: menu_pos.x + 'px', top: menu_pos.y + 'px' }"
  @close="menu_open = false; schedule_emit()"
/>
<PetStage ... :zoom="0.95 * pet_ratio" @contextmenu="on_contextmenu" />
```

> **【主控补记 2026-11-16】**
> 上方动作 4 模板里的 `:zoom="0.95 * pet_ratio"`、动作 6 末尾「同时保持 `:zoom="0.95 * ratio"`」、以及「上报」段「报告里写清 `zoom = 0.95 * ratio`」——**这三处均已被 `悬浮助手-升级设计.md` §5.2 的 2026-11-08 定案取代**：**档位只由窗口尺寸承担，`PetStage` 的 `:zoom` 恒 0.95，不许把 `ratio` 再乘进 `:zoom`**（实测乘算造成 150% 双重缩放、角色底部被裁约 30%）。
> 现采代码即按定案实现（**未**乘 ratio）：`frontend/src/components/pet/PetStage.vue:18` `const ZOOM = 0.95`、`frontend/src/views/PetWindow.vue:115` `const PET_ZOOM = 0.95`、`PetWindow.vue:362` 传 `:zoom="PET_ZOOM"`（恒值）。
> **本条为过时判据，勿据此改码**：若照此处原文写 `0.95 * ratio`，会重新引入已被证伪的双重缩放。窗口放大（尺寸承担档位）与视觉放大（`:zoom`）是两件事，本卡动作 6「扩窗口」方向仍有效，只是 `:zoom` 保持恒 0.95。

6. 菜单打开期间，`pet://state` / 关闭菜单 / 选档 都要各触发一次 `schedule_emit()`（`ResizeObserver` 观察不到 `position` 变化之外的显隐切换时，靠显式调用兜底）。

### 5. 实测 150% 是否被窗口裁切（判决性一步）

窗口 `360×520` 且 `resizable(false)`，`overflow:hidden`：

1. 切 150%，截图（或截取浮窗区域像素）；
2. 检查头顶/脚下/两侧是否被切掉；
3. **同时**测量命中区与视觉的偏差：视觉轮廓内点一下 → `pet_get_diagnostics().hit` 应为 `true`；视觉轮廓外 8px 内点一下 → 应为 `false`。

| 结果 | 下一步 |
|---|---|
| 150% 不裁剪 | **本卡 `pet.rs` 零改动**，直接进验收 |
| 150% 被裁剪 | 走动作 6（**已获用户授权，不必再上报等裁决**） |

### 6. 扩窗口（动作 5 判定裁剪时执行；**已获授权，直接做**）

> 前置：PET-8 已合入（串行）。PET-8 已在 `PetShared` 加了 `animating`，本卡在其基础上**追加** `size`，不许覆盖或重写前者的字段。

- `pet.rs` 新增第 7 个命令 `pet_set_size_ratio(ratio: f64)`：
  - 目标尺寸：`LogicalSize::new(PET_WIDTH * ratio, PET_HEIGHT * ratio)`（**逻辑**尺寸，不要拿物理像素乘）;
  - **必须锚定中心**：`set_inner_size` 默认按左上角扩张，直接调会让形象整体往右下「跑」。先算 `dw = new_w - old_w`、`dh = new_h - old_h`，再 `set_position(LogicalPosition::new(x - dw / 2.0, y - dh / 2.0))`，使**窗口中心不动**；
  - 平移后必须再跑一次 `is_position_valid(app, &g, new_pos)`：失败 → **回滚到旧尺寸 + 旧位置**并返回 `Err("该档位在此位置会落在禁区")`，不许把窗口留在禁区里，也不许只回滚尺寸不回滚位置；
  - `PetShared` 追加 `pub size: (f64, f64)`（逻辑宽高，初始化 `(PET_WIDTH, PET_HEIGHT)`）。
- `is_position_valid` 里的 `PET_WIDTH * scale` 改为 `g.size.0 * scale`（未设置时回落常量）；高度同理。
- `lib.rs` 的 `generate_handler!` 追加 `pet::pet_set_size_ratio`。
- **`min_inner_size(240, 320)` 会挡住 30%（108×156）与 50%（180×260）**，按下面顺序决策，不许跳过：
  1. **首选**：把 `min_inner_size` 下调到最小档 `108×156`。理由：`resizable(false)`，用户不可能手拖到更小，min 只是防呆兜底；
  2. 若下调后出现异常（`inner_size()` 读回被钳、或首帧尺寸抖动）→ 改为「命令内判断：目标尺寸低于 min 时跳过 `set_inner_size` 但返回 `Ok`，只缩视觉」，并在报告写明；
  3. 两条都不可行 → **停手上报**，给实测读数，不许硬跳。
- 前端选档时必须 `invoke('pet_set_size_ratio', { ratio })`，**同时保持 `:zoom="0.95 * ratio"`**：窗口放大 + 视觉放大是两件事，缺一个都会出问题（只放大窗口 = 形象不变但命中区变大；只放大视觉 = 形象被裁）。
- 命令名/参数一旦确定，**必须**同步写进 `doc/电子规划/p4/悬浮助手-升级设计.md` §5.2（该文件不在本卡可写范围 → **上报主控补**，不要自己改设计稿）。
- 改完 `cargo build` + `cargo clippy` 必须通过，并**复跑 100% 档的 S-1/S-4**，确认「默认不变」与命中区未被破坏。

### 7. 写报告

必须含：档位定义与默认值、"右键触发点在哪一层 DOM"、命中区接入的改动、150% 裁剪判定与取证、是否改了 `pet.rs`（改了什么、为什么、契约是否变更）、`localStorage` key 与容错。

## 验收（贴原始输出）

```powershell
# 1. 类型检查
cd frontend; npm run type-check

# 2. 档位常量齐全
Select-String -Path frontend\src\components\pet\PetSizeMenu.vue -Pattern '0\.3|0\.5|1\.5' -Context 0,0
# 期望：117? 不要求行号；期望四个档位字面量都能命中

# 3. 菜单已接入命中区（漏了会点不动）
Select-String -Path frontend\src\views\PetWindow.vue -Pattern 'menu_ref' -Context 0,0
# 期望：命中 ≥ 3（模板 ref、collect_regions、触发 emit）

# 4. 事件真的能进 DOM
Select-String -Path frontend\src\components\pet\PetStage.vue -Pattern 'contextmenu|pointer-events: auto' -Context 0,1
# 期望：都命中

# 5. 窗口是否被改动
git diff --stat -- desktop/
# 期望（二选一）：
#   A) 动作 5 判定「150% 不裁剪」→ desktop/ 必须为空（零改动）
#   B) 动作 5 判定「150% 被裁剪」→ 只允许 desktop/src-tauri/src/pet.rs 与
#      desktop/src-tauri/src/lib.rs 两个文件；且必须附 cargo build / cargo clippy 全绿输出

# 6. 若触发动作 6：确认新命令与前端调用两端都在
Select-String -Path desktop\src-tauri\src\pet.rs -Pattern 'pub size: \(f64, f64\)|fn pet_set_size_ratio' -Context 0,0
Select-String -Path desktop\src-tauri\src\lib.rs -Pattern 'pet_set_size_ratio' -Context 0,0
Select-String -Path frontend\src\views\PetWindow.vue -Pattern "pet_set_size_ratio" -Context 0,0
# 期望：三处都命中；且 pet.rs 中 PET-8 的 animating 仍在（Select-String -Pattern 'animating'）
```

真机验收表（`npm run tauri dev`）：

| 编号 | 步骤 | 通过标准 |
|---|---|---|
| S-1 | 右键角色区域 | 菜单出现在光标附近，**四肢可点**；不被窗口边缘裁掉（靠边时自动内收） |
| S-2 | 依次选 30% / 50% / 100% / 150% | 形象尺寸单调变化；100% 与改动前**视觉一致**（这是"默认不变"的判据） |
| S-3 | 重启 Tauri 进程 | 档位保持（`localStorage` 生效） |
| S-4 | 150% 下点角色 / 点角色外 8px | `hit` 分别为 `true / false` |
| S-5 | 菜单打开时点浮窗外 / 按 `Esc` | 菜单关闭；命中区回落（`hit_regions` 只剩三块） |
| S-6 | 300% 档位文件被手改成非法值后重启 | 回落 100%，Console 无红字 |
| S-7 | 仅触发动作 6 时：依次选 30% / 50% / 150% 后量浮窗 | 30%=`108×156`、50%=`180×260`、150%=`540×780`（±1px 容差）；**窗口中心坐标在切档前后不变**（±2px），形象没有整体往右下跑 |

## 上报（停手，不要自作主张）

- 150% 裁剪**已获用户授权改 `pet.rs`**，不要再停下来等裁决，按动作 6 直接做；只有动作 6 的三级 `min_inner_size` 决策全部走不通时才停手上报（附 `inner_size()` 实测读数）。
- 改 `pet.rs` 时发现与 PET-8 的 `animating` 冲突、或无法在不覆盖它的前提下追加 `size` → 停手上报，**不许**覆盖 PET-8 的字段。
- 若判断必须改 `always_on_top / skip_taskbar / focusable / resizable` 才能成立（例如为 30% 档放开 `resizable`）→ 停手上报，这些参数一律不动。
- 菜单"出得来但点不动" → 先查 `collect_regions` 是否漏 `menu_ref`，再查 `pointer-events`；**不要**通过放大命中区来"绕过"。
- 需要新增命令 → 必须同步设计稿 §5.2（上报主控补），不能只改代码留下契约缺口。
- 不要把档位值和 `VoiceAvatar` 的 `zoom` 混为一谈：`zoom` 是绘制倍率，档位是相对 100% 的比例，报告里写清 `zoom = 0.95 * ratio`。