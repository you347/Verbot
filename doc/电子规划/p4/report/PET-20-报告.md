# PET-20 报告 · 修复 G-5 J-6 FAIL（D-5：命中区写死矩形 → 实测 alpha 包围盒）

- 卡片：PET-20（主控直接派发）· 2026-11-17 · Lane B
- 缺陷来源：`doc/电子规划/p4/report/PET-Wave4-G5-真壳验收.md` §2 J-6 / §3 D-5
  （`PetStage.vue:113-122` 的 `rect()` 写死 55% 宽 / 90% 高居中；多帧实测与轮廓恒偏 2~25 CSS px，阈值 8 px，下沿恒越界 14/21 px）
- 白名单（4 路径，实际交付）：`frontend/src/components/pet/PetStage.vue` / `frontend/src/components/pet/silhouette.ts`（新）/ `frontend/tests/silhouette.spec.ts`（新）/ 本报告（新）
- 真壳：**未起**（禁令）。本轮只交付 mock 级证据，真壳轮廓偏差复测留主控 G-6。

## 0. 结论速览

| 项 | 判据 | 判定 | 证据 |
| --- | --- | --- | --- |
| 命中区来源 | `rect()` 不再写死百分比，改为当前帧 alpha 包围盒 | **代码修复完成**；真壳偏差待 G-6 | `PetStage.vue:202-217` 优先 `tracker.current`；实测链路在 `silhouette.ts` |
| IPC 契约 | 仍只报 `Rect{x,y,w,h}` 列表，`pet_report_hit_regions` 形状不变 | **满足** | `rect()` 返回类型 `Rect \| null` 未变；Rust `hit.rs`、`PetWindow.vue`、`pet.ts` 零改动 |
| 节流 | 不逐帧扫 alpha；200ms 稳态 + 姿势变化提前重采（≥100ms） | **满足（mock 时钟钉桩）** | `silhouette.ts:48-53`、`221-283`；测试「60fps 跑 1 秒只采样 5 次」 |
| 新测试 | `tests/silhouette.spec.ts` 用 mock RGBA 帧钉纯逻辑，不挂 SFC、不拉 Live2D | **满足** | 19 例全绿 |
| 全量用例 | PET-18 81 例 + 新增 19 例 = 100 例 | **通过** | `Test Files 4 passed (4)` / `Tests 100 passed (100)` / `TEST_EXIT=0` |
| 类型检查 | `vue-tsc --noEmit` | **通过** | `TYPECHECK_EXIT=0` |
| 白名单 | 本卡改动只落 4 路径 | **满足（含并发说明，见 §5.3）** | `git status --short -- <本卡 3 个代码/test 路径>` 只有这 3 条 |
| 真壳 | 轮廓偏差 <8px / ≥30fps | **未闭合** | 未起真壳；见 §6「mock 级证据，真壳轮廓偏差待 G-6 复测」 |

## 1. 开工基线与环境

| 项 | 值 |
| --- | --- |
| 仓库 / 分支 / HEAD | `C:\Users\Lenovo\Desktop\Verbot` / `master` / `d0d2451` |
| 开工工作树 | `git status --short` **空**（干净） |
| node / npm | v26.13.0 / `D:/Nodejs/npm.cmd` |
| 基线用例 | PET-18 的 3 文件 = 15 + 50 + 16 = 81 例（PET-18 报告口径） |
| 真壳 / 服务 | 未起真壳；未重启/kill 任何服务；未读任何密钥 |

### 1.1 施工期并发 Lane 说明（与验收口径有关，必须先声明）

开工时工作树为空。施工中途同一工作树陆续出现 **非本卡** 的改动：
- `frontend/src/views/PetWindow.vue`（M）与 `doc/电子规划/p4/report/PET-21-报告.md`（??）：已核对 diff，属 **PET-21（D-2/D-4，Lane C）**，其报告 §1 明确写着「本卡未触碰 PET-20 的 PetStage.vue / silhouette.ts」；
- `ai-python/app/core/orchestrator.py`（M）与 `ai-python/tests/test_orchestrator_pet.py`（??）：出现在本卡两轮 test/type-check **之后** 的收尾自查里，属其它并发 Lane，内容与本卡无关（收尾时该 Lane 仍在落盘，工作区快照是移动靶）。

本卡**未读取后改写、未回滚、未暂存**上述任何文件；§5 的 test/type-check 是在包含 PET-21 并发改动的工作树上跑出的（两次都绿，PET-21 不在 `frontend` 测试面内）。`git status` 原文照贴，不做美化。因此「白名单外零 diff」的口径是：**归因于 PET-20 的改动只在 4 个白名单路径**；工作区其余条目均为并发 Lane 的独立改动。

## 2. 实现

### 2.1 新模块 `frontend/src/components/pet/silhouette.ts`

四块，纯逻辑与 DOM 触点分离：

1. `alpha_bbox(frame, threshold=8)`（`silhouette.ts:62`）：从 RGBA 连续缓冲区找 `alpha > threshold` 的紧包围盒（left/top 含、right/bottom 不含）；无命中、尺寸非法、数据长度不足一律返回 `null`。
2. `bbox_to_css_rect(box, frame_w, frame_h, mapping, pad=2)`（`silhouette.ts:90`）：把帧像素 bbox 换算成 **viewport CSS 矩形**。`mapping` 只含 `origin_x/origin_y/css_width/css_height`，降采样比例与 DPR 合并成一个「CSS / 帧像素」比例；四边先换算再 `Math.round`，`w/h` 由两条已取整的边相减得到，避免 `x` 与 `w` 各自取整产生 1px 缝。输出仍只有 `x/y/w/h`。
3. `read_alpha_frame(canvas, max_side=480)`（`silhouette.ts:121`）：首选离屏 2D 画布 `drawImage` 降采样 + `getImageData`；结果全透明时再试 `readPixels`（pixi 默认 `preserveDrawingBuffer:false`，缓冲可能已被合成清除；两条路同一 rAF 回合内都失败才把空帧交回）。WebGL 路径读回后翻转 Y 轴，与 2D 路径同口径。
4. `create_silhouette_tracker({sample, ...})`（`silhouette.ts:221`）：节流门闩 + 失败保留策略，见 §3。

关键设计约束（为什么读 DOM canvas 而不是读 pixi 实例）：本卡白名单不含 `VoiceAvatar.vue`，拿不到 `PIXI.Application` / `Live2DModel`；`window.PIXI` 只有类没有实例注册表。因此在不动 Lane 边界的前提下，唯一可达的实测来源就是 VoiceAvatar 已经画进 DOM 的 canvas 像素。`PetStage` 只做 `root.querySelector('canvas')` + `getBoundingClientRect()` + 像素读回，不向模型注入任何东西。

### 2.2 `PetStage.vue`

- `rect()`（`PetStage.vue:202`）：**优先返回 `tracker.current`**（最近一次实测矩形）；仅在「模型未就绪 / 一次都没采到 / 降级到 portrait.png」时退回改造前的 55%×90% 保守矩形。该回退从「最终口径」降级为「过渡值」，J-6 的恒定偏差来源被移除。
- 采样循环（`PetStage.vue:129`）：`ready`（`canvas` 已插入且骨架消失）后启动 rAF 循环；每帧只做一次时间比较，真正采样由 tracker 门闩控制。`visible=false` / 卸载 / 降级时停循环。
- 姿势失效（`PetStage.vue:157-161`）：`state / expression / paused / zoom` 变化调 `tracker.invalidate()`，下一次采样提前到 ≥100ms，不会打成逐帧。
- 尺寸失效（`PetStage.vue:178-188`）：`ResizeObserver` 观察 `.pet-stage`，窗口尺寸/档位变化立即 `tracker.reset()` + 清 `hit_rect`，避免拿旧坐标报新窗口。
- 右键壳跟随（`PetStage.vue:220-234` + 模板 `:style="hit_style"`）：`.pet-stage__hit` 从固定 22.5%/5% 改为跟随实测矩形（CSS 默认框保留为未采样回退）。**只影响 webview 内的 `contextmenu` 壳**，OS 级穿透仍由 Rust 按上报矩形决定，`z-index` 未动、未新增遮罩。
- **未改** `VoiceAvatar.vue`、`PetWindow.vue`、`pet.ts`、`session.ts`、Rust、`ai-python`。`hit_regions` 仍由 PetWindow 的 `collect_regions()` 调 `stage_ref.rect()` 产出，payload 形状不变。

## 3. 节流策略与性能权衡

| 项 | 取值 | 理由 |
| --- | --- | --- |
| 稳态采样间隔 | **200ms（5 次/秒）** | 读回是 CPU/GPU 同步点；待机呼吸/微摆是秒级周期，5Hz 足够把帧间位移压在几个 CSS px 内 |
| 姿势变化提前重采 | **≥100ms**（`min_gap_ms`） | 状态/表情/倍率变化是离散事件，不该等满 200ms；100ms 下限防止状态抖动把采样打成逐帧 |
| 无好值重试 | 每 200ms | 启动期读回空白时按稳态间隔重试，不放大到逐帧 |
| 采样循环本身 | 每 rAF，仅一次时间比较 | 不采样时零分配、零读回；循环成本可忽略 |
| 读回分辨率 | 最长边 **480 px** 降采样 | 100% 档 DPR2 时约 332×480 ≈ 16 万像素/次（RGBA ≈ 0.64MB），扫描 + 读回成本降到全分辨率约 1/10；量化误差约 1~2 CSS px |
| 失败保留 | 空帧/坏帧不覆盖上一次好值 | 模型瞬时全透明不把命中区清零；连续 5 次拒绝打一条 `console.warn` 供 G-6 取证 |
| 外扩 | 四边 **+2 CSS px**（`SAMPLE_PAD_CSS`） | 覆盖两次采样之间的轮廓增长 + 降采样取整；代价是「点空气」侧最多 +2px |

为什么不能逐帧：模型约 12MB，`drawImage`/`readPixels` 每次都是同步读回；逐帧会引入每帧 GPU 同步与内存拷贝，正是卡里点名的掉帧风险。200ms 稳态下读回面积与频率都低于「每 200ms 一次缩略图」的量级，**预期**远高于 30fps 门槛——但 FPS 是浏览器运行时指标，本轮未起真壳，**没有实测数据**，见 §6。

误差预算（设计值，待 G-6 实测确认）：降采样 + 取整 ≤ 2px；两次采样之间待机摆动按 G-5 多帧位移的秒级周期估算约 2~4px；外扩 2px 对消一部分增长方向误差。四条边合计预期 < 8px，但 **G-5 的数据帧间隔未记录，无法据此外推严格上界**，故不写成「已通过」。

## 4. bbox 提取在 node 测试环境如何 mock

- 不挂 SFC、不 import `.vue`（与 PET-18 的 `vitest.config.ts` 禁令一致）、不加载 Live2D/引擎脚本、不触碰 `document`。
- `make_frame(w, h, alpha_of)` 按 **RGBA8888 连续缓冲区** 构造「一张降采样后的 pixi 纹理帧」：默认全透明，按坐标写入 alpha；`texture_frame()` 在透明画布上铺一块不透明实心块，等价于真壳 `drawImage`/`readPixels` 拿到的 `ImageData`。
- canvas 几何用 `CanvasMapping{origin_x, origin_y, css_width, css_height}` 直接给定，等价于 `canvas.getBoundingClientRect()`。
- 时钟不依赖真实 rAF/计时器：`tick(now)` 显式注入毫秒时间戳，节流行为完全确定。
- 19 例覆盖：紧包围盒与不含边界口径、阈值边界（=8 不算、9 算）、全透明/非法尺寸、单像素、比例换算（降采样×DPR 合并）、pad 外扩、四舍五入闭合、tracker 首帧即采、200ms 内不重复、60fps 1 秒只采 5 次、invalidate 受 min_gap 约束、失败保留旧值、首次失败重试节奏、过小 bbox 丢弃、reset 立即重采、输出只含整数 `x/y/w/h`（IPC 契约）。
- **不在 node 验证**：`read_alpha_frame`（`document.createElement('canvas')`、`drawImage`、`readPixels` 在 node 不可达）与其真壳像素时序——这正是留 G-6 的部分。

## 5. 验收原文

### 5.1 `npm run test:run`

```
 ✓ tests/emotion-wordlist-parity.spec.ts (15 tests) 6ms
 ✓ tests/silhouette.spec.ts (19 tests) 7ms
 ✓ tests/pet-emotion-store.spec.ts (50 tests) 8ms
 ✓ tests/safe-zone.spec.ts (16 tests) 13ms

 Test Files  4 passed (4)
      Tests  100 passed (100)
   Duration  777ms
TEST_EXIT=0
```

### 5.2 `npm run type-check`

```
> vue-tsc --noEmit
TYPECHECK_EXIT=0
```

### 5.3 工作区自查（原始输出）

```
$ git status --short   # 收尾快照；并发 Lane 仍在落盘，整表会继续变化
 M ai-python/app/core/orchestrator.py
 M frontend/src/components/pet/PetStage.vue
 M frontend/src/views/PetWindow.vue
?? ai-python/tests/test_orchestrator_pet.py
?? doc/电子规划/p4/report/PET-20-报告.md
?? doc/电子规划/p4/report/PET-21-报告.md
?? frontend/src/components/pet/silhouette.ts
?? frontend/tests/silhouette.spec.ts

$ git diff --stat -- frontend/src/components/pet/PetStage.vue
 frontend/src/components/pet/PetStage.vue | 120 +++++++++++++++++++++++++++++--
 1 file changed, 116 insertions(+), 4 deletions(-)

$ git status --short -- frontend/src/components/pet/PetStage.vue frontend/src/components/pet/silhouette.ts frontend/tests/silhouette.spec.ts "doc/电子规划/p4/report/PET-20-报告.md"
 M frontend/src/components/pet/PetStage.vue
?? doc/电子规划/p4/report/PET-20-报告.md
?? frontend/src/components/pet/silhouette.ts
?? frontend/tests/silhouette.spec.ts
```

- 归因于本卡的路径严格 4 个（`git status` 过滤结果逐条对应）。
- `PetWindow.vue` / `PET-21-报告.md` / `ai-python/.../orchestrator.py` 是并发 Lane 的改动（§1.1），**不是本卡 diff**；本卡未触碰其内容。
- 白名单外其余路径（`package.json`、`tsconfig.json`、`vite.config.ts`、`desktop/**`、`VoiceAvatar.vue`、`pet.ts`、`session.ts`）均无状态条目。
- 未执行任何 `git commit/push/stash/checkout/reset/clean`。

## 6. 未闭合

1. **mock 级证据，真壳轮廓偏差待 G-6 复测。** 本轮所有 bbox/节流断言都建立在 mock RGBA 帧与注入时钟上；真壳的 J-6 判据（四条边 < 8px、下沿不再恒越界）需要 G-6 用同样的多帧对齐方法复测。
2. **像素读回时序未真机验证。** pixi 默认 `preserveDrawingBuffer:false`，`read_alpha_frame` 依赖「采样 rAF 在 pixi 渲染的同一回合内、缓冲被合成清除之前」这一浏览器时序假设。失败时的降级路径已实现：空帧/坏帧保留上一次好值 → 一次都没采到则退回 55%/90%；连续 5 次拒绝会打 `[pet] 轮廓采样连续失败…`。G-6 请留意该告警与 `hit_regions` 是否长期停在保守矩形。
3. **上报节奏在 PetWindow（Lane C，本卡不改）。** `rect()` 只在 PetWindow 的事件（状态、resize、菜单、可见性）触发 `collect_regions()` 时被读取；长待机期间轮廓一直摆动，而上报值只在事件发生时刷新。若 G-6 发现长待机下偏差超阈值，后续应评估在 PetWindow 增加周期上报（不在本卡白名单，未做）。
4. **降级到 portrait.png 时仍是 55%/90% 回退。** 静态立绘未做 alpha 实测；G-5 J-6 测的是 Live2D 轮廓，该回退不劣于改造前。
5. **FPS ≥30 未实测。** 未起真壳（禁令），无法给出运行时帧率；按 §3 的成本模型预期无虞，但这是**设计推断不是实测**。
6. **测试文件不在 `vue-tsc` 的 include 内**（`tsconfig.json` 只含 `src/**`），与 PET-18 既有底座口径一致；测试的类型安全由 vitest 转译 + 运行结果保证。未改 `tsconfig.json`（白名单外）。

## 7. 停手条件对照

| 条件 | 是否触发 | 说明 |
| --- | --- | --- |
| silhouette 实测需改 Rust `hit.rs` / `hit_regions` IPC 形状 | **否** | 只改了矩形数值来源，`Rect{x,y,w,h}` 契约与 Rust 零改动 |
| 节流后仍低于 30fps | **未触发（未实测）** | 未起真壳，无测量数据；未把「推断」写成「实测」，见 §6.5 |
| pixi/Live2D 纹理 API 根本不可达 | **否（按卡允许的 mock 形态推进）** | 真壳侧走 DOM canvas 像素而非 pixi 实例 API；node 侧按卡只做 mock。若 G-6 证明读回恒空，后续形态建议：由 Lane 允许的改动把 `renderer.extract`（pixi 官方读回，内部用 RTT）暴露给 PetStage，仍可保持 `Rect` 契约不变 |

## 8. 文件清单

| 路径 | 类型 | 说明 |
| --- | --- | --- |
| `frontend/src/components/pet/silhouette.ts` | 新增 | alpha bbox 纯函数 + canvas 读回 + 节流 tracker |
| `frontend/src/components/pet/PetStage.vue` | 修改 | `rect()` 接实测；采样生命周期；右键壳跟随；保守回退仅作过渡 |
| `frontend/tests/silhouette.spec.ts` | 新增 | 19 例 mock 级纯逻辑钉桩 |
| `doc/电子规划/p4/report/PET-20-报告.md` | 新增 | 本报告 |