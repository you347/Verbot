# PET-6 · 统一 `pet_move_to` 单位口径为「屏幕物理像素」（AG-MOVEUNIT-FIX）

- 依据：`doc/电子规划/p4/report/PET-1-报告.md` §5.3 / §8 / §10 Q-6；`PET-2-报告.md` §3.2
- **裁决结论（2026-11-04）：方案 A** —— 契约与实现统一为「屏幕左上角起算的物理像素」，
  Rust 侧零改动，前端去掉 `÷ scale`，设计文档补齐单位定义
- 仓库：`c:\Users\Lenovo\Desktop\Verbot`
- 可写路径：`frontend/src/components/pet/DragHandle.vue`、`frontend/src/stores/pet.ts`、
  `doc/电子规划/p4/悬浮助手-升级设计.md`、`doc/电子规划/p4/report/PET-1-报告.md`（**仅 Q-6 行追加一行**）、
  `doc/电子规划/p4/report/PET-6-报告.md`（新建）
- 禁止：`desktop/src-tauri/**`（`pet.rs` / `hit.rs` 已符合本口径，本卡**零改动**）、
  `frontend/src/components/pet/types.ts`、改写 PET-2 / PET-3 / PET-5 报告的结论段、
  整篇重写 `悬浮助手-升级设计.md`、改 §7.3 的 `400ms` 平滑语义、方案 B/C 的任何乘法/加 origin 写法
- 交付物：`doc/电子规划/p4/report/PET-6-报告.md`

## 为什么是方案 A（执行前先读懂，别再翻案）

| 数据 | 原生来源 | 该用什么单位 |
|---|---|---|
| `set_position` / `outerPosition()` | Tauri `PhysicalPosition` | **物理像素** |
| `regions`（浮窗上报） | 前端 `getBoundingClientRect()` | CSS 逻辑像素 |
| `forbidden` / `origin` / `viewport` | 主窗口 DOM 几何 | CSS 逻辑像素 |

`pet_move_to` 的两端都是 `outerPosition()` / `set_position`，**没有任何 DOM 几何参与**，
因此物理像素是它的自然单位；`regions` / `forbidden` 需要 CSS px 是因为要和 DOM 对齐。
**两套口径并存是合理的，错的只是设计稿没写清哪套用在哪。**

> 100% DPI 下 `scale = 1`，改前改后数值完全相同 —— 本卡的修复在 100% 缩放屏上**不可观测**，
> 必须用 150% 及以上验证。

## 现状（先核实，别按文档写）

| 位置 | 当前事实 | 是否符合方案 A |
|---|---|---|
| 设计 §5.2 命令表（`pet_move_to` 行） | 只有 `x: number`、`y: number`、`duration_ms: number`，**无单位** | ❌ 缺定义（问题总源头） |
| 设计 §5.2 表下那句 | 「`Rect = {...}`，单位一律 CSS 逻辑像素」—— 作用域是 `Rect`，**不覆盖裸标量 `x/y`** | ⚠️ 极易被误读为「所有数值都是 CSS」，**不要改这句**，只能在 §5.4 显式补区分 |
| 设计 §5.4 坐标系 | 只有 `Rect` / `origin` / `viewport` / `regions` 四条，**没提 `pet_move_to`，也没提 `pet://dodge`** | ❌ 漏项 |
| `desktop/src-tauri/src/pet.rs` 文件头 | 已写明 `pet_move_to` 的 x/y = 屏幕物理像素 | ✅ 保留 |
| `pet.rs::pet_move_to` | `PhysicalPosition { x: x.round() as i32, y: y.round() as i32 }`，**无 `* scale`** | ✅ 符合，**不要动** |
| `pet.rs::is_position_valid` / `hit.rs::forbidden_to_screen` | 内部统一用物理坐标求交，换算只做一次 | ✅ 符合，**不要动** |
| `frontend/.../DragHandle.vue` 拖拽回调 | `x: Math.round(pos.x / scale)` —— 把 `outerPosition()` 的物理值主动折算成逻辑值 | ❌ 违规点 |
| `DragHandle.vue` 的 `TauriWindowLike.scaleFactor` | 全文件仅此处声明、仅被上面那行使用（全仓 grep 只有 4 行命中，均在本文件） | ❌ 删掉换算后成死接口 |
| `frontend/src/stores/pet.ts` 的 `move_to` JSDoc | 「坐标为主窗口客户区左上角起算的 CSS px」 —— **单位错 + 原点也错** | ❌ 双错 |
| `stores/pet.ts::move_to` 的调用者 | 全仓无调用者（唯一真正 `invoke('pet_move_to')` 在 `DragHandle.vue`） | ✅ 错误尚未扩散，但注释会误导 §7.3 吸附 |

## 动作（逐处 before / after，照抄即可）

### 1. `frontend/src/components/pet/DragHandle.vue` —— 删掉 `÷ scale`

`on_pointer_down()` 内，**删除** `const scale = ...` 这一行：

```ts
// 删掉这一行
const scale = (await win.scaleFactor?.()) || 1
```

`invoke` 的参数改为直传物理值：

```ts
// before
invoke('pet_move_to', {
  x: Math.round(pos.x / scale),
  y: Math.round(pos.y / scale),
  duration_ms: 0
})

// after
invoke('pet_move_to', {
  x: Math.round(pos.x),
  y: Math.round(pos.y),
  duration_ms: 0
})
```

并在此处补一行本地注释（**只加这一行**）：

```ts
// pet_move_to 的 x/y 是屏幕物理像素（见 悬浮助手-升级设计.md §5.4），
// outerPosition() 已是物理值，这里不得再除 scale_factor
```

### 2. `frontend/src/components/pet/DragHandle.vue` —— 删掉死接口

`TauriWindowLike` 中删除（`scaleFactor` 已无任何使用者，留着会诱导下一个人再除一次）：

```ts
// 删掉这一行
scaleFactor?: () => Promise<number>
```

`startDragging` / `outerPosition` 两个字段保留。

### 3. `frontend/src/stores/pet.ts` —— 改 `move_to` 的 JSDoc

```ts
// before
/** 移动浮窗（坐标为主窗口客户区左上角起算的 CSS px） */

// after
/**
 * 移动浮窗。
 * x / y 为**屏幕左上角起算的物理像素**（与 Tauri `Position::Physical` 一致），
 * 不是 CSS px、也不以主窗口客户区为原点；调用方**不要**先除 `scale_factor`。
 */
```

函数体 `await call('pet_move_to', { x, y, duration_ms })` **保持不变**。

### 4. `doc/电子规划/p4/悬浮助手-升级设计.md` —— 补齐单位定义（两处，只增不删）

**(a) §5.4 坐标系**：在现有 4 条 bullet 之后**追加第 5、6 条**：

```markdown
- `pet_move_to` 的 `x` / `y` 与 `pet://dodge` 的 `from` / `to`，相对**屏幕左上角**，单位**物理像素**
  （直接对应 Tauri `Position::Physical` / `outerPosition()`），**不是** CSS px。定案 2026-11-04（方案 A）。
- 上一条与本节前四条**互不混用**：`scale` 只在两侧 DOM 几何与屏幕物理之间换算，**不得对 `pet_move_to` 的参数乘或除 `scale`**。
```

**(b) §5.2 命令表**：在 `pet_move_to` 那一行的「参数」列补单位后缀，并在表下 `Rect` 那句**之前**插入一行交叉引用：

```markdown
| `pet_move_to` | 主窗口 | `x: number`（物理 px）、`y: number`（物理 px）、`duration_ms: number` | `null` |
```

```markdown
> `pet_move_to` 的 `x` / `y` 单位为**屏幕物理像素**，不适用下一行的 `Rect` 规则，详见 §5.4。
```

### 5. `doc/电子规划/p4/report/PET-1-报告.md` —— 只追加裁决结论

- §5.3 那段「⚠️ 待裁决」注释**保留原文**，在其后另起一行追加：
  `> **已裁决（2026-11-04）：方案 A** —— 契约与实现统一为「屏幕物理像素」，前端去掉 ÷ scale，见 cards/PET-6-MOVEUNIT.md。`
- §10 `Q-6` 行的状态列由 `待裁决` 改为 `已裁决（方案 A）`，并在行尾追加「`2026-11-04`，前端已对齐」。

除这两处外**一个字符都不要改**。

### 6. 写报告

`doc/电子规划/p4/report/PET-6-报告.md`，至少含：逐条动作（文件 / 改了什么 / 为什么）、
每条验收的**原始命令与原始输出**、DPI 实测记录（含未测项如实标注）、`git diff --stat`。

## 验收（贴原始输出，不许只写「已通过」）

```powershell
# 1. 前端不得再出现除法换算
Select-String -Path frontend\src\components\pet\DragHandle.vue -Pattern '/ scale|scaleFactor'
# 期望：NO MATCH

# 2. 前端不得再出现错误 JSDoc
Select-String -Path frontend\src\stores\pet.ts -Pattern '主窗口客户区'
# 期望：NO MATCH
Select-String -Path frontend\src\stores\pet.ts -Pattern '物理像素'
# 期望：命中 1 次（新的 JSDoc）

# 3. 设计文档补齐单位
Select-String -Path doc\电子规划\p4\悬浮助手-升级设计.md -Pattern '物理像素'
# 期望：至少命中 §5.2 注 + §5.4 第 5/6 条

# 4. PET-1 报告只追加、未改原文
Select-String -Path doc\电子规划\p4\report\PET-1-报告.md -Pattern '已裁决'
# 期望：命中 §5.3 追加行 + Q-6 行，且原文段落仍在

# 5. 类型检查
cd frontend; npm run type-check
# 期望：无 error

# 6. 改动面（用增量口径，不要用 git diff --stat）
#    注意：DragHandle.vue / stores/pet.ts / 悬浮助手-升级设计.md / PET-1-报告.md 目前都还是未跟踪文件（??），
#    git diff 不会显示它们；且工作树里还混着 PET-1~PET-5 未提交产物，绝对差集必然对不上。
#    开工前先存快照，收工后做差集：
git status --short > _before.txt    # 开工前执行
git status --short > _after.txt     # 收工后执行
Compare-Object (Get-Content _before.txt) (Get-Content _after.txt)
# 期望：差异只落在本卡 4 个可写路径 + 新建的 PET-6-报告.md
```

### 真机验收（DPI 必须 ≥ 150%，100% 下本修复不可观测）

| 编号 | 步骤 | 通过标准 |
|---|---|---|
| V-1 | 系统缩放 100%，拖动手柄到任意位置松手 | 落点与抬手位置一致（回归，行为与改前相同） |
| V-2 | 系统缩放 **150%**，把浮窗拖到屏幕**右下角**松手 | **不得向左上回跳**；改前会回跳约 1/3 屏距 |
| V-3 | 150%，拖到禁区边缘触发 §7.3 吸附 | 400ms 平滑移动，不停在错误坐标 |
| V-4 | 150%，松手后调 `pet_get_diagnostics` 看 `last_move` | `last_move` 与窗口实际物理位置一致 |
| V-5 | 双屏不同缩放（有则测） | 跨屏拖动不偏移；无此环境则写「未测」，**不得写已通过** |

> 若 V-2 仍回跳：**停，上报**，说明仓库里还存在第二处换算（重点查 `on_window_event(Moved)` 与 `animate_move`），
> 不要在本卡里继续加乘法去「凑」结果。

## 上报

- `npm run type-check` 因删 `scaleFactor` 报「存在其他引用」→ 说明 grep 漏了，停并贴报错（预期不会发生）。
- 无法构造 150% 缩放环境 → 如实写「未实测」，不得把 V-2 写成已通过。
- PET-1 报告里除 Q-6 外还有别处提到单位（如 §8 表）→ 只追加、不改原文，并在报告里登记该处为「历史表述，已被 Q-6 裁决覆盖」。
- 本卡不处理 `gen/schemas/capabilities.json` 的 `["main","orb"]`（生成物，须重新构建刷新，禁手改）。