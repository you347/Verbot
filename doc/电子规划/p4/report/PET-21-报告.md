# PET-21 报告 · 修复 D-2（100% 冷启动跳过 apply_ratio）与 D-4（中心锚定不校验工作区）

- 卡片：PET-21（主控直接派发）· 2026-11-17
- 缺陷来源：`doc/电子规划/p4/report/PET-Wave4-G5-真壳验收.md` §3 D-2 / D-4（证据见该报告 §2 J-5、§3 表）
- 白名单：`frontend/src/views/PetWindow.vue`、本文件（新）。**未触碰** PetStage.vue、pet.ts、session.ts/composables、package.json、tsconfig.json、vite.config.ts、desktop/**、ai-python/** 及其它 frontend 文件。
- 真壳：**未起**（禁令）。四档 reload 保持与夹紧落点均为代码级预期，真壳验证留主控 G-6。

## 0. 结论速览

| 项 | 判据 | 判定 | 证据 |
| --- | --- | --- | --- |
| D-2 | 100% 冷启动也必须下发 `pet_set_size_ratio` | **代码修复完成**；真壳 reload 待 G-6 | `PetWindow.vue:471-478` 无条件下发；type-check 0 |
| D-4 | 任意档中心锚定后把窗口夹回工作区（屏幕边界减任务栏） | **代码修复完成**；真壳夹紧待 G-6 | `PetWindow.vue:324-351` 读 `currentMonitor().workArea` 后复用既有 `pet_move_to` |
| 不新增 IPC | 复用现有命令 | **满足** | 移动只调用既有 `pet_move_to`（物理像素，duration 0） |
| 不改 apply_ratio 签名 / pet.ts | 停手条件未触发 | **满足** | 签名仍为 `apply_ratio(v, old, seq)`；pet.ts 零 diff |
| SFC 挂载测试 | 按 PET-18 禁令不新增 | **满足** | 未新增/修改任何测试文件 |
| type-check | `vue-tsc --noEmit` EXIT=0 | **通过** | 基线 / 修改后各一次 |
| 既有用例 | `npm run test:run` 81 例不回归 | **通过** | 修改后 3 文件 15+50+16=81 全绿；收尾时 Lane B 新增 `tests/silhouette.spec.ts` 19 例，合计 4 文件 100 例全绿（本卡未改任何测试） |

## 1. 复跑环境与基线

| 项 | 值 |
| --- | --- |
| 仓库 | `C:\Users\Lenovo\Desktop\Verbot`，branch `master`，开工 HEAD `d0d2451` |
| 开工工作树 | `git status --short` 空（干净） |
| npm | `D:/Nodejs/npm.cmd`（Node v24.22.1） |
| 基线 type-check | `TYPE_CHECK_EXIT=0` |
| 基线测试 | `tests/emotion-wordlist-parity.spec.ts` 15 + `pet-emotion-store.spec.ts` 50 + `safe-zone.spec.ts` 16 = **81 passed**，`TEST_EXIT=0` |
| 修改后复跑 | type-check `TYPE_CHECK_EXIT=0`；测试先 81 passed（3 文件），收尾 100 passed（4 文件，含 Lane B 的 19 例），`TEST_EXIT=0` |
| 收尾竞态披露 | 18:18 复跑 type-check 曾出现**一条 Lane B 文件内**的 `TS2304`（`silhouette.ts:141 has_alpha`，Lane B 正在编辑）；Lane B 于 18:18:39 自行修复，最终 type-check `EXIT=0`。PetWindow.vue 自始至终零类型错误 |
| 真壳 | 未起；未重启/kill 任何服务 |

> 施工期间 Lane B（PET-20）在同一工作树并发修改 `frontend/src/components/pet/PetStage.vue` 并新增 `frontend/src/components/pet/silhouette.ts`（开工时不存在）。**本卡未触碰这两项**；上面的 type-check / 测试是在包含 Lane B 并发文件的工作树上跑的，两次都绿。最终 `git status --short` 原文见 §6。

## 2. D-2 · 100% 冷启动跳过 apply_ratio

### 2.1 根因

`onMounted` 的恢复条件 `if (pet_ratio.value !== 1)` 把 100% 档排除在外。页面 reload 不会重建 Rust 窗口：若 localStorage 已是 `"1"` 而窗口实际停在上次的其它档位（G-5 J-5 实测 150%），跳过 `apply_ratio` 就不会缩回 100%；同时 `pet_ratio` 值没变也不会触发 `watch`，用户在菜单里点 100% 也不生效，只能「先选别的档再选回来」。

### 2.2 修复前后 diff（`frontend/src/views/PetWindow.vue`）

修复前（`onMounted`）：

```ts
  // 冷启动恢复上次档位：窗口由 Rust 重建，非 100% 档需主动把窗口尺寸调回去；
  // 若当前布局放不下，同样回退 100% 并提示原因。
  if (pet_ratio.value !== 1) {
    const seq = ++ratio_seq
    void apply_ratio(pet_ratio.value, 1, seq)
  }
```

修复后：

```ts
  // 冷启动恢复上次档位：无条件下发一次，100% 档也必须调（D-2）。
  // 页面 reload 不会重建 Rust 窗口，若 stored=1 而窗口停在上次的其它档位，跳过 apply_ratio
  // 就不会缩回 100%；且 pet_ratio 值未变不触发 watch，用户只能「先选别的档再选回来」。
  // 非 100% 档若当前布局放不下，同样回退 100% 并提示原因。
  {
    const seq = ++ratio_seq
    void apply_ratio(pet_ratio.value, 1, seq)
  }
```

语义变化只在「是否下发」：`apply_ratio(v, old, seq)` 的签名、失败回退（`pet_ratio.value = old` + localStorage 写回 + `fail` 气泡）与 100% 兜底口径都未动。100% 档的 `pet_set_size_ratio(1)` 在尺寸上幂等（`dw=dh=0`，不产生位移）；只有窗口当前位置撞禁区时 Rust 才会按既有逻辑寻找最近合法落点。

未采用「比较目标 ratio 与当前实际 ratio」：读实际尺寸也依赖 Tauri window API，且多一次读数并不能省掉下发命令的分支复杂度；无条件下发与 G-5 报告的建议一致，且失败回退路径已被既有代码覆盖。

## 3. D-4 · 中心锚定后按工作区夹紧

### 3.1 缺口在 Rust 的哪条路径（只读证据）

- `pet_set_size_ratio` 的中心锚定主路径：`desktop/src-tauri/src/pet.rs:728-729` 只调用 `is_position_valid`。
- `is_position_valid`（`pet.rs:382-393`）只判断是否与禁区相交，**不看显示器工作区**。
- 工作区判定只存在于 `legal_on_any_monitor`（`pet.rs:397-427`，读取 `monitor_areas()` 的 `work_area()`），而它只被 `find_nearest_legal_position`（`pet.rs:432-485`，仅在中心点已撞禁区时进入）使用。
- `pet_move_to`（`pet.rs:598-634`）同样只调用 `is_position_valid`。

因此「中心锚定后没有撞禁区、但窗口被推出屏幕」这条路径在 Rust 侧确实没有夹紧——D-4 成立，且**不动 desktop/** 时只能在页面侧补夹紧。

### 3.2 页面侧修复（`frontend/src/views/PetWindow.vue`）

`apply_ratio` 在 `pet_set_size_ratio` 成功后无条件调用一次 `clamp_to_work_area()`（四档与冷启动都覆盖）：

```ts
  if (res.ok) {
    // D-4：中心锚定完成后无条件夹紧一次（四档都走这里，冷启动的 100% 档同样适用）
    await clamp_to_work_area()
    schedule_emit()
    return
  }
```

夹紧实现（`PetWindow.vue:324-351`）：

```ts
async function clamp_to_work_area(): Promise<PhysicalPoint | null> {
  const win = tauri()?.window?.getCurrentWindow?.()
  if (!win?.currentMonitor || !win.outerPosition || !win.innerSize) return null
  try {
    const [monitor, pos, size] = await Promise.all([
      win.currentMonitor(),
      win.outerPosition(),
      win.innerSize()
    ])
    const wa = monitor?.workArea
    if (!wa) return null
    const max_x = wa.position.x + wa.size.width - size.width
    const max_y = wa.position.y + wa.size.height - size.height
    // 窗口大于工作区时 max_* 会小于工作区原点，外层 Math.max 保证左上角不被推出
    const x = Math.max(wa.position.x, Math.min(pos.x, max_x))
    const y = Math.max(wa.position.y, Math.min(pos.y, max_y))
    if (x === pos.x && y === pos.y) return null
    invoke('pet_move_to', { x, y, duration_ms: 0 })
    return { x, y }
  } catch (err) {
    console.warn('[pet] 工作区夹紧读数失败，跳过', err)
    return null
  }
}
```

关键口径：

1. **不造新 IPC**：读取用 Tauri window 只读 API（`currentMonitor / outerPosition / innerSize`），移动复用既有 `pet_move_to`（参数是物理像素，与 `pet_move_to` 契约一致；`duration_ms: 0` 走 Rust `animate_move` 的瞬移分支）。
2. **单位**：三个 API 全部返回物理像素，与 `workArea`（`PhysicalRect`）同单位，不需要 DPR 换算；浮窗 `decorations(false)`，外框尺寸≈客户区尺寸。
3. **夹紧方向**：窗口比工作区还大时（超小屏 + 150%），`max_*` 会小于工作区原点，外层 `Math.max` 把左上角钉在工作区原点，保证左上角可见且不会算出更外的落点。
4. **失败静默**：浏览器直开（无 `__TAURI__.window`）、显示器枚举为空、读数抛错都只 `warn` 并跳过，不回退档位、不弹错。
5. **权限与暴露方式（静态证据）**：`desktop/src-tauri/tauri.conf.json:13` `withGlobalTauri: true`；`desktop/src-tauri/capabilities/default.json:7` 含 `core:default`；`gen/schemas/desktop-schema.json` 的 `core:window:default` 明列 `allow-current-monitor` / `allow-outer-position` / `allow-inner-size`。对已构建的 `target/debug/verbot-desktop.exe` 做字符串 grep：`currentMonitor` 命中、`workArea` 命中、`getCurrentWindow` 命中（二进制按行计数，仅作存在性证据）。**未在真壳里实际调用过**，见 §5。

## 4. 四档 reload 的预期行为（真壳验证留 G-6）

`onMounted` 现在对四档一律执行：`read_ratio()`（localStorage `verbot.pet.zoom`）→ `pet_set_size_ratio(ratio)`（Rust 中心锚定，撞禁区走最近合法点）→ `clamp_to_work_area()`（仅当超出工作区时收敛）。

| stored | 逻辑尺寸（CSS） | 物理尺寸 @dpr 1.5 | reload 后预期 | clamp 介入条件 |
| --- | --- | --- | --- | --- |
| `0.3` | 108×156 | 162×234 | `innerWidth/innerHeight = 108/156` | 仅当窗口部分出工作区 |
| `0.5` | 180×260 | 270×390 | `innerWidth/innerHeight = 180/260` | 同上 |
| `1` | 360×520 | 540×780 | **由错误档位缩回** `360/520`（D-2 修复点） | 同上 |
| `1.5` | 540×780 | 810×1170 | `innerWidth/innerHeight = 540/780` | 小屏上把越界窗口拉回工作区；正常屏不动 |

补充预期：

- 正常屏幕（工作区容得下当前档位、中心锚定也不越界）时，clamp 返回 `null`、不调 `pet_move_to`，J-5 的「中心恒为 (1908,838)」行为不变。
- 超小屏 150% 档：`max_y < workArea.y` 时窗口左上角钉在工作区原点，至少保证左上角与标题区域可见（这是「无法完整容纳」时的既定降级，不假装能完整显示）。
- 冷启动 `stored=1` 且窗口实际停在 150% 的场景：先缩回 360×520（中心锚定，`dw=dh=0` 不改位置），再做一次 clamp。

G-6 建议的最小复验（本卡不出脚本、不起壳）：

1. 真壳内依次 `localStorage.setItem('verbot.pet.zoom', r)` + `location.reload()`（r = 0.3/0.5/1/1.5），读 `innerWidth/innerHeight` 与 Win32 矩形，核对上表；重点复验 D-2 原始场景：先选 150% → 写 `"1"` → reload。
2. 在缩放 ≥150% 或把显示器工作区宽度压到小于 810 物理像素的条件下选 150%，核对 Win32 边界不越出 `workArea`（`GetWindowRect` 与显示器 `rcWork` 对比）。
3. 连续快速切四档，观察 `pet_move_to` 的夹紧与 `pet_set_size_ratio` 的中心锚定是否互相打架（预期：后到的档位为准，`ratio_seq` 已过滤过期回包）。

## 5. 未闭合（不粉饰）

1. **真壳未起**：四档 reload 保持与 clamp 的实际落点都是代码级预期；本卡没有真壳读数，任何「已实测」表述都不成立。留给 G-6。
2. **clamp 与禁区的二元冲突无法在现有 IPC 下彻底解决**：`pet_move_to` 的目标若与禁区相交，Rust 按既有语义静默回退到 `last_valid_position`——该位置可能仍是夹紧前的位置（即仍在屏幕外）。要同时满足「工作区内 + 避开禁区」需要 Rust 在 `find_nearest_legal_position` 路径之外也做工作区约束（`desktop/**`，本卡禁改）。按停手条件处置：**不新增 Rust IPC、不改 Rust**，现状交主控；常见路径（夹紧目标不撞禁区）已覆盖。
3. **夹紧附带一次 `pet://dodge`**：`pet_move_to` 的唯一实现 `animate_move` 在移动完成后必发该事件（`pet.rs:543-550`）。浮窗把它映射为 `dodge` 状态（视觉等同 idle/neutral），通常无感；冷启动时监听尚未注册，事件多半丢失。若主控要求夹紧零副作用，需要在 Rust 增加专用移动命令或给事件加来源标记——超出本卡白名单，未做。
4. **跨显示器异缩放未实测**：`currentMonitor()` 取窗口所在（或最近）显示器的工作区，夹紧按该屏统一换算；窗口横跨两屏异缩放时不会逐屏拆分。G-6 若用多屏环境，请单列一条。
5. **文档索引未更新**：`doc/文档索引与效力等级.md` 的份数（G-5 时已改为 26）加本报告应为 27；白名单不含索引，交主控。
6. **Lane B 并发改动**：`PetStage.vue`、`silhouette.ts`、`tests/silhouette.spec.ts` 出现在施工期间（开工时工作树干净），内容属 PET-20（轮廓实测），本卡未触碰；本报告的所有验证都是在含这些并发文件的工作树上得到的。收尾时观察到 Lane B 编辑中途的一次瞬时类型错误（见 §1），其自行修复后最终复跑全绿。

## 6. 文件清单与工作树原文

本卡产出（仅两个路径）：

```
 M frontend/src/views/PetWindow.vue      +62 / -3
?? doc/电子规划/p4/report/PET-21-报告.md  （本文件，新建）
```

施工结束时的 `git status --short` 原文（含 Lane B 并发项，非本卡产出）：

```
 M frontend/src/components/pet/PetStage.vue
 M frontend/src/views/PetWindow.vue
?? doc/电子规划/p4/report/PET-21-报告.md
?? frontend/src/components/pet/silhouette.ts
?? frontend/tests/silhouette.spec.ts
```

（`git diff --stat -- frontend/src/views/PetWindow.vue` = 1 file changed, 62 insertions(+), 3 deletions(-)。全量 `git diff --stat` 另含 `PetStage.vue` 的 120 行改动与两个未跟踪的 Lane B 文件，均属 PET-20，不列在本卡文件清单内。）

## 7. 停手检查

- 修 D-2 是否需要改 `apply_ratio` 签名或 `pet.ts`：**否**，未触发。
- D-4 夹紧是否需要新 Rust IPC：**否**（只读走 Tauri window API，移动复用 `pet_move_to`），未触发。
- 未执行 `git commit/push/stash/checkout/reset/clean`；未重启/kill 服务；未起真壳；未读写密钥；未动 `test_wake.py`；未 mock；未改口径。