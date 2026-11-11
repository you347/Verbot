# 悬浮助手·派发说明（PET Wave 3）

| 项目 | 内容 |
|---|---|
| 编制日期 | 2026-11-05 |
| 依据 | `p4/report/PET-3-报告.md` §8/§9（安全区未联调）、`PET-4-报告.md` §5.0/§5.8（mock 与五项未实测）、`PET-6-报告.md` §6-5/§6-6（缺陷 A/B）＋用户裁决（右键改大小 30/50/100/150%，默认 100%；账号弹窗恢复原逻辑；DPI 由主控切 100%；**账号面板需要遮罩 / 允许改 `pet.rs` / 保持「点击说话，再按一次结束」**） |
| 卡数 | **7 张**（PET-7 ~ PET-13）：**4 张可真并行 + 2 张必须串行 + 1 张最后收口** |
| 建议并发 | **同时最多 4 个**：T1 起 PET-7 / PET-9 / PET-12 / PET-11(前半)；T2 再串 PET-8 → PET-10 → PET-11(后半)；T3 收口 PET-13 |

## 一、为什么这七张、为什么能并行

Wave 1-2（PET-1~PET-6）解决了「壳能起来、浮窗能显示、单位口径统一」。这一轮要解决的是**报告里挂着没做完的事**：

| 问题来源 | 具体未完成项 | 归到哪张卡 |
|---|---|---|
| PET-6 §6-5 | `main_origin()` 用外框坐标，禁区整体平移 (11,45) | PET-8 缺陷 A |
| PET-6 §6-6 | 拖拽回退路径不写 `last_move`，`last_move` 停在 2.5s 前 | PET-8 缺陷 B |
| PET-3 §9 | `__TAURI__` 缺失，安全区上报链路**从未真跑过** | PET-9 |
| PET-3 §8-4 | ≤768px 抽屉态 2→3→2 未实测 | PET-9 动作 4 |
| 用户需求 | 右键形象改大小 30/50/100/150%，默认 100% | PET-10 |
| 用户裁决 | 11-04「你切成 100%，我实测」→ V-1/V-5 未测；**11-08 22:13 新裁决「100% 这个不做」→ V-1 判环境不可达／豁免，不再补测、不再上报需决策**（旧裁决作废）；V-5 维持未实测（单屏不可达） | PET-11（见报告 §8） |
| PET-4 §5.8 | 五项未实测（准确率 / 60s / IME / 空结果 / 真后端） | PET-12 |
| 用户报障 | 侧栏账号入口点不出弹窗 | PET-7 |
| PET-5 §4/§6 | README 仍写 P0、索引仍写「5 张」、Q-9、`.run` 临时文件与明文 JWT | PET-13 |

**并行的前提是文件所有权互斥**，不是任务主题互斥。所以：
PET-7 只碰侧栏、`AppLayout.vue` 的 `.menu-scrim`（新增，模板 1 行 + 样式 1 块）与 `.menu` 的一个 z-index；
PET-12 只碰听写状态机 + `primary_label` 一行文案；PET-9 碰安全区 reporter 且**默认零改动**；
PET-11 零源码改动；PET-8 独占 `pet.rs`；PET-10 默认只碰 `pet/**` 前端组件（**仅在 150% 实测被裁切时**才串行接 `pet.rs`，见下方 T2）——六者互不越界，可并行。
PET-13 独占 `README.md` / `doc/文档索引与效力等级.md` / `.run/`，是唯一写这三处的卡。

## 二、文件所有权互斥表（**派发前必须逐行核对**）

| 路径 | PET-7 | PET-8 | PET-9 | PET-10 | PET-11 | PET-12 | PET-13 |
|---|:--:|:--:|:--:|:--:|:--:|:--:|:--:|
| `frontend/src/components/shell/AppSidebar.vue` | 写¹ | — | — | — | — | — | — |
| `frontend/src/components/AppLayout.vue` | 写² | — | — | — | — | — | — |
| `frontend/src/stores/ui.ts` | 禁 | — | — | — | — | — | — |
| `desktop/src-tauri/src/pet.rs` | — | **独占** | — | 条件³ | 只读 | — | — |
| `desktop/src-tauri/src/lib.rs` | — | — | — | 条件³ | 只读 | — | — |
| `desktop/src-tauri/src/hit.rs` | — | 只读 | 只读 | 只读 | 只读 | — | — |
| `desktop/src-tauri/capabilities/**` | — | 只读 | 只读 | 只读 | 只读 | — | 只读 |
| `desktop/src-tauri/gen/**` | — | 只读 | 只读 | 只读 | 只读 | — | 只读 |
| `frontend/src/composables/useSafeZone*.ts` | — | — | 写⁴ | — | — | — | — |
| `frontend/src/components/shell/SafeZoneReporter.vue` | — | — | 只读 | — | — | — | — |
| `frontend/src/stores/pet.ts` | — | — | 只读 | — | — | — | — |
| `frontend/src/views/PetWindow.vue` | — | — | 只读 | 写 | — | — | — |
| `frontend/src/components/pet/PetStage.vue` | — | — | — | 写 | — | — | — |
| `frontend/src/components/pet/PetSizeMenu.vue` | — | — | — | **新建** | — | — | — |
| `frontend/src/components/pet/DragHandle.vue` | — | — | — | 禁 | — | — | — |
| `frontend/src/components/pet/SpeechBubble.vue` | — | — | — | 禁 | — | — | — |
| `frontend/src/components/pet/types.ts` | — | — | — | 只读 | — | — | — |
| `frontend/src/composables/useDictation.ts` | — | — | — | — | — | 写 | — |
| `frontend/src/components/workbench/ComposerBar.vue` | — | — | — | — | — | 写⁵ | — |
| `frontend/src/api/voice.ts` | — | — | — | — | — | 禁 | — |
| `frontend/src/utils/audio.ts` | — | — | — | — | — | 禁 | — |
| `ai-python/**` | — | — | — | — | — | 禁 | — |
| `README.md` | — | — | — | — | — | — | 写 |
| `doc/文档索引与效力等级.md` | — | — | — | — | — | — | 写 |
| `desktop/README.md` | — | — | — | — | — | — | 写⁶ |
| `.run/**` | — | — | — | — | 只读⁷ | 只读 | 写⁸ |
| `p4/report/PET-n-报告.md` | 各自独占 | 各自独占 | 各自独占 | 各自独占 | 各自独占 | 各自独占 | 各自独占 |
| `p4/cards/**` | 禁 | 禁 | 禁 | 禁 | 禁 | 禁 | 禁 |

- ¹ 仅允许在「修复被证伪」时回退 [AppSidebar.vue](file:///c:/Users/Lenovo/Desktop/Verbot/frontend/src/components/shell/AppSidebar.vue) L529-L540 这一处。
- ² 仅允许两件事：**新增 `.menu-scrim`**（模板 1 行 + 样式 1 块，写法只有 PET-7 动作 6 那一种）；`z-index` 只改 `.menu` 单值。菜单模板 / 样式 / `Transition` 其余一行不动。
- ³ **用户已裁决（2026-11-05）：允许改 `pet.rs` / `lib.rs`**。仅当 150% 档被窗口裁切时新增 `pet_set_size_ratio`，且**必须 PET-8 合入后串行**（同文件，只追加 `PetShared.size`，不许覆盖 PET-8 的 `animating`）。
- ⁴ 仅当构造出「尺寸变但 class/style 不变」的漏报时才加 `ResizeObserver`。
- ⁵ 两处白名单：① 动作 8 的 `primary_label` 一行文案（`'按住说话'`→`'开始听写'`）；② 仅当 AS-4（IME 组合期）实测失败时才允许改 L552-L561 / L582-L595 两段。
- ⁶ 仅「构建/真机验收」那一句，且必须有实测输出。
- ⁷ PET-11 会读 `.run/pet1-baseline.txt`、执行 `.run/petwin.ps1`。
- ⁸ 仅 PET-13 动作 6 的白名单；`petwin.ps1` / `cdp-eval.ps1` / `*.pid` / `pet1-baseline.txt` **禁删**。

## 三、七份投递包裹（**逐字复制，只改 agent 代号**）

### 【AG-SHELL-ACCOUNT】PET-7

```
你是【AG-SHELL-ACCOUNT】，执行 PET-7 账号面板弹窗收口卡。

仓库：c:\Users\Lenovo\Desktop\Verbot
环境：Windows / PowerShell；Web http://localhost:5175；登录 demo / VerbotDemo2026!
先读（全文，读完再动手）：
  doc/电子规划/p4/cards/PET-7-ACCTMENU.md
  frontend/src/components/AppLayout.vue          （L226 / L303-L339 / L425-L435）
  frontend/src/stores/ui.ts                      （L32 / L41 / L78-L93）
  frontend/src/components/shell/AppSidebar.vue   （L529-L540）
基线：主控已完成最小修复（RouterLink → button + @click.stop），本卡只做收口验收与缺口补齐

【可写】
  frontend/src/components/shell/AppSidebar.vue   （仅在被证伪时回退 L529-L540）
  frontend/src/components/AppLayout.vue          （新增 .menu-scrim：模板 1 行 + 样式 1 块；z-index 只改 .menu 单值）
  doc/电子规划/p4/report/PET-7-报告.md            （新建）
【禁止】
  重写菜单模板 / 样式 / <Transition name="drop">；加 Teleport；改 ui.userMenuStyle()
  改 stores/ui.ts、改侧栏其他菜单
  复用或修改既有 .scrim（那是 ≤768px 抽屉遮罩，z-index:55，绑定 ui.closeSide()）
  把 .menu-scrim 写成 transparent 以外的背景、或 z-index 取 79 以外的值
  删除 .shell 上的 @click="ui.closeUserMenu()"（遮罩是多一条关闭路径，不是替换）
  把「既有断线」说成「最近被改坏」（git show HEAD 证明 HEAD 也是 RouterLink）
【任务】按 PET-7-ACCTMENU.md 动作 1-7 顺序做，重点：
  1. 复核落盘；2. npm run type-check 必须 0 error
  3. 浏览器态六项功能验收：开/关、外点关闭、Esc 关闭、aria-expanded 翻转、键盘可达
  4. 取 .menu 与 .shell 的实际层叠关系；仅在真被盖住时改 z-index，并贴改前后截图
  5. 用户已裁决「需要遮罩」→ 按动作 6 唯一写法加 .menu-scrim（inset:0 / z-index:79 / transparent）
  6. 底栏账号区视觉零变化（对比截图）
【验收（贴原始输出）】
  Select-String 三处命中数；npm run type-check 输出
  Select-String -Pattern 'menu-scrim' 命中 2 次；class="scrim" 仍为 1 次（没被复用/改名）
  getComputedStyle 三值：zIndex=79 / position=fixed / background 透明
  六项功能验收逐项：操作 + 截图路径 + 判定
  A-8：菜单打开时点侧栏导航 → 第一次只关面板、第二次才导航（预期代价，不许为此提 .side 层级）
  git status --short 只出现白名单三路径
【交付】doc/电子规划/p4/report/PET-7-报告.md（动作逐条 + 原始输出 + 未达成项）
【上报（停手，不要自作主张）】
  必须改 .scrim 本身、必须 Teleport、或必须把 .menu 提到 90 以上才成立 → 停，写清为什么
  z-index 改动会牵连 ToolPermissionDialog（80）→ 停，给两个方案
```

### 【AG-PET-GEOM】PET-8

```
你是【AG-PET-GEOM】，执行 PET-8 浮窗几何缺陷修复卡（缺陷 A + 缺陷 B）。

仓库：c:\Users\Lenovo\Desktop\Verbot
环境：Windows / PowerShell；Web http://localhost:5175；真壳用桌面端启动（Alt+Space 唤 pet）
先读（全文，读完再动手）：
  doc/电子规划/p4/cards/PET-8-PETGEOM.md
  doc/电子规划/p4/report/PET-6-报告.md   （§4.2 表 / §4.3 边界 / §6-5 / §6-6）
  desktop/src-tauri/src/pet.rs           （L266-L274 / L276-L299 / L301-L321 / L323-L354 / L397-L434 / L55-L68）
  desktop/src-tauri/src/hit.rs           （forbidden_to_screen 的回落分支，只读）
基线：缺陷 A 实测 clientOrigin − outer = (11,45) 物理像素；缺陷 B 实测 outer=(2000,800) 而 last_move=(1751,950)

【可写】
  desktop/src-tauri/src/pet.rs
  doc/电子规划/p4/report/PET-8-报告.md   （新建）
【禁止】
  在 main_origin() 里 app.state::<Mutex<PetShared>>().lock()  ← 会自死锁，浮窗永久卡住
  原点缓存必须用独立的 static MAIN_ORIGIN: Mutex<Option<(f64,f64)>>
  改 PET-6 报告结论；动 hit.rs 的换算逻辑；动前端任何文件
  用 outer_position() 继续当原点；漏掉 -30000 过滤（主窗口最小化时 Win32 给 -32000）
【任务】按 PET-8-PETGEOM.md 动作 1-4 顺序做：
  1. 先只读取证（贴 hit.rs 里 reported_origin==(0,0) 的回落点）
  2. 缺陷 A：main_origin() 改为客户区原点（用 inner_position()；若该 API 在 tauri 2.12.5 不存在，
     先打印真实可用方法名再写，不许凭空造函数），加 -30000 过滤，加 static 缓存
  3. 缺陷 B：PetShared 加 pub animating: bool；on_pet_moved 先无条件写 last_move，
     animating 为真时跳过禁区校验；animate_move 在两个出口（正常结束 + duration_ms==0）复位；
     建议封装 set_animating(bool) 便于计数校验
  4. cargo build + cargo clippy 通过后，真机跑 W-1~W-5
【验收（贴原始输出）】
  cargo build / clippy 输出；git diff 逐处
  静态：outer_position 命中数比基线少 1；g.last_move = Some 命中 ≥2；set_animating 定义 1 + 调用 ≥3
  真机 W-1~W-5：贴 pet_get_diagnostics 前后数值与截图
  W-2 必须复跑 PET-6 被误拒的四个点 (1700,300)/(2000,300)/(1700,100)/(1640,300)
【交付】doc/电子规划/p4/report/PET-8-报告.md
【上报（停手，不要自作主张）】
  出现浮窗卡死 / CPU 空转 → 立即回滚动作 2，判定自死锁
  inner_position 语义与预期不符（返回的是别的东西）→ 停，贴文档原文
  真机被裁切（多屏 / 负坐标）→ 停，只记录不绕过
```

### 【AG-PET-SAFEZONE-E2E】PET-9

```
你是【AG-PET-SAFEZONE-E2E】，执行 PET-9 安全区端到端联调卡。

仓库：c:\Users\Lenovo\Desktop\Verbot
环境：Windows / PowerShell；Web http://localhost:5175；登录 demo / VerbotDemo2026!
      必须用桌面端真壳（Tauri），禁止用浏览器态冒充联调
先读（全文，读完再动手）：
  doc/电子规划/p4/cards/PET-9-SAFEZONE-E2E.md
  doc/电子规划/p4/report/PET-3-报告.md   （§8 九条漂移 / §9 三条环境阻断）
  frontend/src/composables/useSafeZone.ts / useSafeZoneReporter.ts
  frontend/src/components/shell/SafeZoneReporter.vue；frontend/src/components/AppLayout.vue L357-L358
基线：PET-3 全程 __TAURI__ 缺失，上报链路 no-op，本条链路从未真跑过

【可写】
  frontend/src/composables/useSafeZone.ts / useSafeZoneReporter.ts   （仅动作 6 条件性增补）
  doc/电子规划/p4/report/PET-9-报告.md   （新建）
【禁止】
  改 pet.rs / hit.rs；改 stores/pet.ts 的对外签名；改 AppLayout.vue
  为了「让 forbidden_count 变 3」去改选择器或改常量（COMPOSER_TOP_GAP / TITLEBAR_SLOT / MIN_VIEWPORT）
  用浏览器态截图当联调证据
【任务】按 PET-9-SAFEZONE-E2E.md 动作 1-6 顺序做：
  1. 真壳 + 后端齐活后，用 pet_get_diagnostics 确认 safe_reported_at 有值
  2. E1-E6：E1 forbidden_count==3；E3 dialog +1；E4 记录 .side.is-open 桌面端永不命中；
     E5 最小化恢复后重报；E6 改 DPR 触发重建
  3. J-1~J-3：算出 composer 的屏幕物理矩形 → pet_move_to 打进去应被拒 → 左移出后应成功
  4. ≤768px：宽 1400→700→1400，记录 3→2→3（或实际条数），必须真机测
  5. Q-16：穿透态 cursor_local 三判据
  6. 仅当构造出「尺寸变但 class/style 不变」的漏报，才加 ResizeObserver（复用 schedule() 去抖、卸载 disconnect）
【验收（贴原始输出）】
  pet_get_diagnostics 前后 JSON 原文
  E1-E6 / J-1~J-3 / ≤768px / Q-16 逐项：操作 + 数值 + 判定
  600ms 内是否完成重报（DEBOUNCE_MS=120 的实际表现）
  git status --short 只出现白名单
【交付】doc/电子规划/p4/report/PET-9-报告.md
【上报（停手，不要自作主张）】
  真壳起不来（cargo build 失败）→ 停，如实写「本条链路仍未联调」，不许退回浏览器态
  forbidden_count 不是 3 → 贴 JSON 原文与 DOM 实测，别自己改选择器
  发现必须改 Rust 才能让 J-x 成立 → 停，交主控
```

### 【AG-PET-SIZE】PET-10（**必须等 PET-8 合入后再起**）

```
你是【AG-PET-SIZE】，执行 PET-10 浮窗尺寸预设卡（用户需求：右键 30% / 50% / 100% / 150%，默认 100%）。

仓库：c:\Users\Lenovo\Desktop\Verbot
环境：Windows / PowerShell；Web http://localhost:5175；真壳（Alt+Space 唤 pet）
前置：PET-8 已合入（同窗口几何/动画被改过，先 git log 确认再动手）
先读（全文，读完再动手）：
  doc/电子规划/p4/cards/PET-10-PETSIZE.md
  frontend/src/components/pet/PetStage.vue   （L36 ZOOM=0.95 / L108-L121 rect() / L187-L192 pointer-events）
  frontend/src/views/PetWindow.vue           （L97-L104 collect_regions / L117-L131 schedule_emit / L261-L262）
  frontend/src/components/pet/DragHandle.vue L109；SpeechBubble.vue L57 / L70
基线：全仓无任何尺寸/缩放代码；浮窗无右键菜单；.pet-window 与 .voice-avatar 都是 pointer-events:none

【可写】
  frontend/src/components/pet/PetSizeMenu.vue    （新建）
  frontend/src/components/pet/PetStage.vue
  frontend/src/views/PetWindow.vue
  desktop/src-tauri/src/pet.rs + desktop/src-tauri/src/lib.rs
    （**仅当动作 5 判定 150% 被裁切时**；用户已裁决允许，不必再等授权；
      必须 PET-8 合入后串行；只**追加** PetShared.size，不许覆盖 PET-8 的 animating）
  doc/电子规划/p4/report/PET-10-报告.md           （新建）
【禁止】
  改 DragHandle.vue / SpeechBubble.vue / types.ts
  改 always_on_top / skip_taskbar / focusable / resizable（这四项一律不动）
  覆盖或重写 PET-8 已加的 PetShared.animating
  zoom 与 55% 命中区混谈：rect() 用 DOM 盒 ×55%/90%，不随 zoom 变
  只 set_inner_size 不平移（会让形象整体往右下跑）；只放大视觉不放大窗口（会被裁）
【任务】按 PET-10-PETSIZE.md 动作 2-6 顺序做：
  1. 新建 PetSizeMenu.vue：LEVELS=[0.3,0.5,1,1.5]，role=menuitemradio + aria-checked，
     Esc / 外点关闭，自带 pointer-events:auto，暴露 rect()
  2. PetStage.vue 加透明 hit 壳（left/right:22.5%、top/bottom:5%，与 rect() 严格同框）+ @contextmenu.prevent；
     新增 zoom prop 默认 0.95
  3. PetWindow.vue：localStorage['verbot.pet.zoom']（Number.isFinite 白名单容错）；
     menu_ref 必须加进 collect_regions() 数组，否则菜单看得见点不动；
     :zoom="0.95 * pet_ratio"，且选档同时 invoke('pet_set_size_ratio', { ratio })
  4. 150% 裁剪判决：视觉内点 hit=true、视觉外 8px 点 hit=false
  5. 若判定被裁切 → 按动作 6 直接改 pet.rs（中心锚定 + is_position_valid 复检 + 失败尺寸位置一起回滚；
     min_inner_size 三级决策：首选下调到 108×156）；改完 cargo build + clippy 必过，并复跑 100% 档 S-1/S-4
  6. S-1~S-7 真机表
【验收（贴原始输出）】
  右键出菜单截图；四档切换截图 + localStorage 值
  刷新后保持；Esc / 外点关闭
  collect_regions 里包含菜单 DOM 的证据（pet_get_diagnostics 的 regions 数组）
  150% 命中区与视觉边界偏差数值
  若触发动作 6：git diff --stat -- desktop/ 只出现 pet.rs + lib.rs；附 cargo build / clippy 全绿；
     S-7 三档实测尺寸（108×156 / 180×260 / 540×780）与「切档前后窗口中心不变 ±2px」
  git status --short 只出现白名单
【交付】doc/电子规划/p4/report/PET-10-报告.md
【上报（停手，不要自作主张）】
  150% 被裁切 → 已获授权，直接按动作 6 做，**不要停下来等裁决**
  动作 6 的 min_inner_size 三级决策全部走不通（附 inner_size() 实测读数）→ 停手上报
  与 PET-8 的 animating 冲突、或必须动 always_on_top / resizable 才成立 → 停手上报
  菜单点不动 → 先查 collect_regions，别改用 pointer-events:auto 硬开整个窗口
```

### 【AG-PET-DPI】PET-11（**纯测量卡，零源码改动**）

```
你是【AG-PET-DPI】，执行 PET-11 DPI 补测与回归卡。

仓库：c:\Users\Lenovo\Desktop\Verbot
环境：Windows / PowerShell；先把主窗口与 pet 窗口都拉起来
先读（全文，读完再动手）：
  doc/电子规划/p4/cards/PET-11-DPI-RETEST.md
  doc/电子规划/p4/report/PET-6-报告.md   （§4.2 表 / §4.3 边界，必须原样复述）
  .run/petwin.ps1（注意：scripts/ 下没有这个脚本，别去找）
基线：V-1 / V-5 从未实测；V-2 已通过（含数值）；V-3/V-4 仅部分路径

【可写】
  doc/电子规划/p4/report/PET-11-报告.md   （新建，唯一交付物）
【禁止】
  改任何源码（本卡零改动）；替 PET-8 修 bug；用非 PMv2 进程读数
  把「100% 下 scale=1」的读数当 V-2 证明（§4.3 边界原文必须保留）
【任务】按 PET-11-DPI-RETEST.md 动作 1-3 顺序做：
  1. 环境取证：SetProcessDpiAwarenessContext([IntPtr](-4)) 后再 GetDpiForWindow，
     96=100% / 144=150%，把两个数都贴出来（不设 PMv2 读数会被 ÷1.5）
  2. V1-a~V1-d + V-5：起点 / 右下角 4 次读回 / 左上角 / 禁区回退且落点再判一次
  3. R-1~R-3：PET-8 合入后复跑；若 PET-8 未合入 → 如实写「待复跑」，不许自己改代码
【验收（贴原始输出）】
  PMv2 与 DPI 读数原文；每个采样点的坐标序列
  V-1 / V-5 / R-1~R-3 逐项判定
  git status --porcelain 必须为空（零改动自证）
【交付】doc/电子规划/p4/report/PET-11-报告.md
【上报（停手，不要自作主张）】
  读数与 PET-6 基线矛盾 → 贴两侧原文，别自行解释
  无法切到 150% → 如实写「环境不可达，V-1 仍未测」
```

### 【AG-ASR-REAL】PET-12

```
你是【AG-ASR-REAL】，执行 PET-12 真实 ASR 端到端联调卡。

仓库：c:\Users\Lenovo\Desktop\Verbot
环境：Windows / PowerShell；Web http://localhost:5175；Python 8000 必须真起；登录 demo / VerbotDemo2026!
先读（全文，读完再动手）：
  doc/电子规划/p4/cards/PET-12-ASR-REAL.md
  doc/电子规划/p4/report/PET-4-报告.md   （§5.0 mock 声明 / §5.8 五项未实测）
  frontend/src/composables/useDictation.ts（L45 / L216-L220 / L250-L253 / L279-L297）
  frontend/src/components/workbench/ComposerBar.vue（L494-L504 primary_label / L598-L605 open_voice / L824-L833 麦克风键）
  frontend/src/api/voice.ts（L72-L113）
  ai-python/app/services/asr.py（L12-L23 / L714-L733）
基线：PET-4 的跨端口 mock 已杀；前端与 ai-python 均无 mock（grep 为 0）；Composer 走整段非流式

【可写】
  frontend/src/composables/useDictation.ts
  frontend/src/components/workbench/ComposerBar.vue   （两处白名单：① 动作 8 的 primary_label 一行文案；
                                                       ② 仅 AS-4 失败时，仅 L552-L561 / L582-L595）
  doc/电子规划/p4/report/PET-12-报告.md               （新建）
【禁止】
  改 api/voice.ts / utils/audio.ts / ai-python/** / contracts/** / Voice.vue
  起 mock / stub / 假 8000 服务并据此声称通过
  改 MAX_RECORDING_MS 或 MAX_UPLOAD_BYTES 让测试变容易
  把麦克风键/主键改成 pointerdown 开始 + pointerup 结束（用户已裁决：点击说话，再按一次结束）
  改 primary_action() / open_voice() 的分支逻辑（只改返回文案，不动行为）
【任务】按 PET-12-ASR-REAL.md 动作 0-8 顺序做：
  0. 起真服务：查 8000 占用 → 读 ai-python/.env 三值 → 探活 → 缺 DASHSCOPE_API_KEY 则按
     ASR_PROVIDER=local + ASR_LOCAL_BASE_URL 降级；两者都不可用则停手上报
  1. 基线 grep 证明无替身
  2. AS-2 真实 wav 端到端（先跑，最快暴露环境问题）
  3. AS-1 五句中文准确率（固定脚本，不刷参）
  4. AS-3 真等 60s 自动停
  5. AS-4 IME 组合期 a/b 两条
  6. AS-5 空结果 a/b 两条（一个必提示、一个必静默）
  7. 超时口径判决：本地 20s vs axios 60s，实测 >20s 才改成 65000，否则不动
  8. 点击语义确认（用户已裁决）：交互不改，只取证 MIC-1~MIC-5，并把 primary_label 的
     '按住说话' 改成 '开始听写'（全卡唯一 1 行文案改动）
【验收（贴原始输出）】
  环境三值 + provider 原始值；两条 grep 为 0
  AS-1~AS-5 逐项：操作 + 结果 + 判定；英文/中文原始识别文本
  AS-3 的秒表读数；动作 7 的判决与数值
  MIC-1~MIC-5 逐条结果；Select-String -Pattern '按住' 命中 0 次、'开始听写' 命中 1 次
  git diff -- ComposerBar.vue 只有 1 hunk（未触发 AS-4 修复时）
  cd frontend; npm run type-check 输出（若改过 useDictation.ts 必跑）
  git status --short 只出现白名单
【交付】doc/电子规划/p4/report/PET-12-报告.md
【上报（停手，不要自作主张）】
  云端与本地都不可用 → 停，写「五项仍未实测」，禁止 mock
  401 且登录态被清 → 先查两侧 JWT_SECRET 是否一致，不许改 api/voice.ts 绕开
  识别准确率不达标 → 只记录事实，不许调 prompt/预处理刷分
```

### 【AG-DOC-CLOSEOUT2】PET-13（**最后跑，依赖前六张的报告与 `.run` 用完**）

```
你是【AG-DOC-CLOSEOUT2】，执行 PET-13 文档 / 生成物 / 临时文件收口卡。

仓库：c:\Users\Lenovo\Desktop\Verbot
前置：PET-7 ~ PET-12 已合入并各有报告；PET-11 已用完 .run/petwin.ps1 与 pet1-baseline.txt
先读（全文，读完再动手）：
  doc/电子规划/p4/cards/PET-13-CLOSEOUT2.md
  doc/电子规划/p4/report/PET-5-报告.md   （§4 漂移 a/b/c 只登记不改 / §6 Q-9）
  doc/文档索引与效力等级.md §四（L89 / L92）
  README.md L5 / L22-L23
基线：gen/schemas/capabilities.json 已是 ["main","pet"]，Q-9 事实已关闭

【可写】
  README.md                          （仅 L5；L23 先证实再改）
  doc/文档索引与效力等级.md            （仅 §四 两行修正 + 两行新增）
  desktop/README.md                  （仅构建/验收状态一句）
  .run/                              （仅白名单：breeze_* / verbot_*.mp3 / _tmp.* / rustup-init.exe / cdp-token.txt）
  doc/电子规划/p4/report/PET-13-报告.md（新建）
【禁止】
  改任何源码；改 cards/**；改 PET-1..PET-12 报告正文
  跑 cargo build 重写 gen/schemas/capabilities.json（已经是正确值）
  删 .run/petwin.ps1、cdp-eval.ps1、*.pid、pet1-baseline.txt
  把「未验收」写成「已通过」
【任务】按 PET-13-CLOSEOUT2.md 动作 1-7 顺序做：
  1. 计数取证（cards / report 两个 Count）
  2. README L5 改写为 P4 现状
  3. 索引 §四：L89 / L92 修正 + report/** 与 悬浮助手-派发说明 两行新增
  4. README L23 的本地兜底 ASR 口径：先三条 grep 证实，再决定改不改
  5. Q-9 关闭登记（贴两段原文，不跑构建）
  6. .run 三分法清理；cdp-token.txt 只回显长度与前 12 字符后删除
  7. git status 静止核对
【验收（贴原始输出）】
  计数、四条 grep、两段 capabilities 原文、git status --porcelain
  删除清单逐文件名 + 保留清单 + 为什么不删
  cdp-token.txt 处置说明（不回显内容）
【交付】doc/电子规划/p4/report/PET-13-报告.md
【上报（停手，不要自作主张）】
  git status 出现源码路径 → 立即回滚并上报越界
  README L23 两侧都有依据 → 不改，列为「口径待裁决」
  gen/ 下 desktop-schema.json / acl-manifests.json 是否需同步 → 只核实不修改，交主控
```

## 四、串并行编排

```
T0 前置（主控，一次性）
  · 5175 / 8082 / 8000 / 3307 / 6380 起齐；demo 账号可登录
  · 桌面端可启动，Alt+Space 能唤出 pet（PET-3 §9 的环境阻断必须先解除）
  · 记下基线：git rev-parse --short HEAD、npm run type-check 当前是否 0 error
        │
        ├──────────────┬──────────────┬──────────────┐
        ▼              ▼              ▼              ▼
T1   PET-7          PET-9          PET-12         PET-11 前半
     账号弹窗        安全区 E2E      真实 ASR        V-1 / V-5 测量
     （浏览器态）     （真壳）        （8000 真起）   （零改动）
        │              │              │              │
        └──────────────┴──────────────┴──────────────┘
                       │
                       ▼
T2   PET-8 ──合入──▶ PET-10 ──▶ PET-11 后半（R-1~R-3 回归）
     pet.rs 缺陷      尺寸预设      依赖 PET-8 合入后的窗口行为
                       │
                       ▼
T3   PET-13 收口（README / 索引 / Q-9 / .run 清理）
```

**三条硬串行关系，不许擅自打乱**：

1. **PET-8 → PET-10**：两张都要真机改 `pet` 窗口行为，PET-8 动了 `on_pet_moved` / `animate_move`，
   PET-10 的 150% 裁剪判决必须在**修好的几何**上测；且 PET-10 **已获授权会碰 `pet.rs`**，同一文件不能并发写
   （只追加 `PetShared.size`，不许覆盖 PET-8 的 `animating`）。
2. **PET-8 → PET-11 后半**：R-1~R-3 是「缺陷修复后的回归」，没合入前跑毫无意义。
3. **PET-12 → PET-13 的 `.run` 段**：PET-13 清理前必须确认 `p4c_asr_local_check.py` / `tts_http_check.py` 不再被占用。

**可放心并行的理由**（逐对说明）：
- PET-7 × 其它：只碰 `AppSidebar.vue` / `AppLayout.vue` 的 `.menu-scrim` 与 `.menu` z-index，与 pet 窗口完全无关。
- PET-9 × PET-8：PET-9 **读** `pet.rs` 的诊断输出，但不写；PET-8 改了 `main_origin` 会**改变** PET-9 的禁区坐标——
  若 PET-8 先合入，PET-9 需重跑 E1；故建议 PET-8 合入后由主控通知 PET-9 复跑一次 E1/E3（列进 J 表）。
- PET-11 前半 × 任何：零改动、只读、只出报告。
- PET-12 × 任何：只碰听写状态机与 Composer，与浮窗/侧栏/文档无交集。

## 五、联合验收（七张全部合入后，由主控一次跑完）

| 编号 | 动作 | 通过标准 |
|---|---|---|
| J-1 | 侧栏底栏点账号 | 菜单在原位弹出，外点 / Esc 关闭，视觉零变化（PET-7） |
| J-2 | `pet_get_diagnostics` | `safe_reported_at` 有值、`forbidden_count == 3`（PET-9） |
| J-3 | 把 pet 拖进 composer 禁区 | 被拒且**回退后 `last_move` 与 `outerPosition` 一致**（PET-8 缺陷 B） |
| J-4 | 禁区整体不偏移 | 角色拖到侧栏边缘：允许区与视觉允许区一致，误差 < 2px（PET-8 缺陷 A） |
| J-5 | 右键角色 | 出 30/50/100/150 菜单；四档可切；刷新后保持（PET-10） |
| J-6 | 150% 档 | 角色不被窗口裁切；命中区与视觉边界偏差 < 8px |
| J-7 | Composer 说一句话 | 文字入光标处；真 60s 自动停；组合期不被写穿（PET-12） |
| J-8 | `git status --porcelain` | 只出现七张卡的白名单路径，无 `ai-python/**`、无 `contracts/**` |
| J-9 | `cd frontend; npm run type-check` | 0 error |
| J-10 | `cd desktop/src-tauri; cargo build` | 通过（PET-8 / PET-10 合入后必须复跑） |
| J-11 | `README.md` / `doc/文档索引与效力等级.md` | 不再出现「P0 阶段」「PET-1~PET-5」；索引数字与 `cards/`、`report/` 实测一致（PET-13） |
| J-12 | 账号面板打开时点空白 / 点侧栏导航 | 点空白**只关面板**（`.menu-scrim` 接住）；点侧栏导航**第一次只关面板**、第二次才导航；`.scrim` 抽屉态仍为「两步关闭」（PET-7 动作 6） |

## 六、跨卡禁令汇总（**任何一张卡都不得违反**）

1. **自死锁禁令**：`main_origin()` 在 `Mutex<PetShared>` 已持锁的调用栈内，**禁止**再次 `app.state::<Mutex<PetShared>>().lock()`。
2. **mock 禁令**：PET-12 起，不允许起任何替身服务并据此声称联调通过。
3. **重建禁令**：`gen/schemas/capabilities.json` 已是 `["main","pet"]`，禁止为「对齐文档」跑 `cargo build` 重写它。
4. **不重写禁令**：账号面板只修不重写；菜单模板 / 样式 / `Transition` 一行不动。
5. **不造 API 禁令**：不确定 Tauri 方法名时先打印真实可用列表，禁止写不存在的函数（如凭 PET-6 报告的 `client_area_position()` 直接落码）。
6. **不动口径禁令**：`MAX_RECORDING_MS` / `MAX_UPLOAD_BYTES` / `TARGET_SAMPLE_RATE` / `PET_*` 尺寸常量 / 安全区三个间隙常量，只因**实测证据**才可改，且必须写进报告。
7. **遮罩禁令**：`.menu-scrim` 是**新类名**，`z-index` 只有 **79** 一个合法值（>.side 60 / >.scrim 55 / <.menu 80），背景只能 `transparent`，不许 Teleport、不许抢焦点；**禁止复用或修改既有 `.scrim`**。
8. **点击语义禁令**：「点击说话，再按一次结束」是用户裁决的目标语义，**禁止**改成 `pointerdown` 开始 / `pointerup` 结束；PET-12 只改 `primary_label` 一行文案。
9. **覆盖禁令**：PET-10 碰 `pet.rs` 时只**追加** `PetShared.size`，禁止覆盖/重写 PET-8 已加的 `animating`。

## 七、欠账表（本 Wave 未覆盖，留待裁决）

| # | 欠账 | 现状 | 归属 |
|---|---|---|---|
| Q1 | 账号面板是否补独立 `scrim` 遮罩 | **已裁决 2026-11-05：需要** → 新起 `.menu-scrim`（79 / transparent），见 PET-7 动作 6 | 已关闭，落 PET-7 |
| Q2 | PET-10 若 150% 被裁切，是否接受改 `pet.rs` | **已裁决 2026-11-05：允许** → 按 PET-10 动作 6 直接做（中心锚定 + 禁区复检） | 已关闭，落 PET-10 |
| Q3 | 「按住说话」是否改成真按压语义 | **已裁决 2026-11-05：否，保持「点击说话，再按一次结束」** → 只修 `primary_label` 文案，见 PET-12 动作 8 | 已关闭，落 PET-12 |
| Q4 | `MAX_UPLOAD_BYTES` 413 分支在 60s 满录下不可达（≈1.83 MiB < 5 MiB） | 代码存在、路径不可达 | PET-13 定文档口径 |
| Q5 | README L23 本地兜底 ASR 是 faster-whisper 还是 SenseVoice | 两侧都有字样 | PET-13 核实 |
| Q6 | `gen/desktop-schema.json` / `acl-manifests.json` 是否需随 capabilities 同步 | 未核实 | PET-13 只核实不改 |
| Q7 | `npm run type-check` 全量基线 | 主控尚未跑过 | T0 前置 |
| Q8 | PET-1/2/6 的真机验收是否随本 Wave 一并关闭 | 仍挂「未通过」 | 主控决定 |