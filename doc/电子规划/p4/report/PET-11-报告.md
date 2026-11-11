# PET-11 · DPI 补测与回归报告（AG-PET-DPI）

- 仓库：`c:\Users\Lenovo\Desktop\Verbot` · Windows / PowerShell 5.1 · 2026-11-08
- 卡片：`doc/电子规划/p4/cards/PET-11-DPI-RETEST.md`
- 本卡**零源码改动**（只新建本报告 + 在 `PET-6-报告.md` §4.2 追加一行）
- 结论速览：
  - **V-1（100% 缩放回归）：未实测** —— 需要把系统显示缩放从 150% 切到 100%，属整机级设置（通常要注销/重登），本次接管会话未获得用户再次确认，未擅自改系统。**→ 2026-11-08 22:13 用户裁决：本项不做**，判「环境不可达／豁免」，见 §8。
  - **V-5（双屏异缩放）：未实测** —— 本机 `monitor_count=1`，无第二块屏。
  - **R-1 / R-2 / R-3：全部通过（150% 环境，PET-8 + PET-10 合入后的构建）**。

---

## 1 · 环境取证（PMv2，先设再读）

工具进程一律先 `SetProcessDpiAwarenessContext([IntPtr](-4))`，再调 `GetDpiForWindow` / `GetWindowRect`。

```text
monitor rect=(0,0)-(2560,1600) size=2560x1600 dpi=144 x 144 pct=150
monitor_count=1
system_dpi=144 system_pct=150
screen_metrics=2560x1600 virtual=2560x1600
```

窗口（同一次采样；`dpi=144` ⇒ 150%）：

```text
hwnd=593178  vis=True dpi=144 outer=(1640,300) size=540x780  clientOrigin=(1640,300) clientSize=540x780  title='Tauri App'
hwnd=1772486 vis=True dpi=144 outer=(152,152)  size=1942x1346 clientOrigin=(163,197) clientSize=1920x1290 title='Verbot 沃博特'
```

Tauri 侧 `scaleFactor` / CSS 视口：

```json
{"label":"pet","scaleFactor":1.5,"outerPosition":{"x":1640,"y":300},
 "outerSize":{"w":540,"h":780},"inner":{"w":360,"h":520},"dpr":1.5}
{"label":"main","scaleFactor":1.5,"outerPosition":{"x":152,"y":152},
 "outerSize":{"w":1942,"h":1346},"inner":{"w":1280,"h":860},"dpr":1.5}
```

口径：
- 系统缩放 **150%**（`system_dpi=144`），单屏 **2560×1600**；
- 主窗口 `clientOrigin − outer = (11,45)`，客户区 `1920×1290` 物理 = `1280×860` CSS；
- pet 无边框，`clientOrigin − outer = (0,0)`；100% 档位下 `inner 360×520` CSS ⇒ `outer 540×780` 物理；
- 本轮所有坐标读数均为 PMv2 物理像素，**没有再出现「540×780 读成 360×520」的虚拟化**。

环境矩阵：

| 环境 | 本轮是否具备 | 结果 |
|---|---|---|
| 150% 单屏 | ✅（`system_dpi=144`、两窗 `scaleFactor=1.5`） | R-1/R-2/R-3 已实测 |
| 100% 单屏 | ❌（切 100% 属整机设置，见 §2） | V-1 未测 |
| 双屏异缩放 | ❌（`monitor_count=1`） | V-5 未测 |

---

## 2 · V-1：100% 缩放拖拽回归 —— **未实测（环境不可达，停手）**

| 编号 | 状态 | 说明 |
|---|---|---|
| V1-a 记起点 | 未实测 | 需 100% 环境 |
| V1-b 右下角松手 4 次读回 | 未实测 | 需 100% 环境 |
| V1-c 左上角松手 4 次读回 | 未实测 | 需 100% 环境 |
| V1-d 禁区松手回退且落点再判 | 未实测 | 需 100% 环境 |

**为什么没做（如实登记）**：

- 当前系统缩放是 **150%**（`GetDpiForWindow=144`、`AppliedDPI=144`）。
- 切到 100% 需要改 `HKCU\Control Panel\Desktop\WindowMetrics`（`AppliedDPI=96` / `LogPixels=96`，本机当前无 `PerMonitorSettings` 子键）并广播设置变更；Windows 通常要求**注销/重新登录**才完全生效，会中断当前会话，也会打断正在运行的桌面壳/前端取证链路。
- 卡片 §5 的前置写「用户已裁决『你切成 100%，我实测』」，但本次接管会话中用户没有再次确认；按接管要求「依赖用户决策的不自行猜测」，本轮**不改系统缩放**，V-1 记未实测。
- 需要的最小环境与步骤（供下次直接执行）：用户手动把显示缩放切为 100%（或明确授权主控切换）→ 重新拉起壳 → 按 V1-a ~ V1-d 各做 4 次读回。

> 边界（照抄 PET-6 §4.3）：100% 下 `scale=1`，改前改后数值相同，**即使补测也只会是「回归」而不是「V-2 的证明」**；不能拿 100% 的通过反推「多 DPI 已修复」。

---

## 3 · V-5：双屏异缩放 —— **未实测**

```text
monitor_count=1
monitor rect=(0,0)-(2560,1600) size=2560x1600 dpi=144 x 144 pct=150
```

- 本机只有一块屏，`virtual screen = 2560x1600`（无扩展桌面）。
- 不做虚拟屏/临时改分辨率来凑结果（卡面明令禁止：结果不可信）。
- 需要的环境：第二块物理显示器，且与主屏**不同缩放**（例如主屏 150% + 副屏 100%），把浮窗从 A 屏拖到 B 屏后重复 V1-b 的 4 次读回。

---

## 4 · R-1 / R-2 / R-3 回归（PET-8 + PET-10 已合入）

> 说明：PET-10 在本轮中途合入并重启过壳（新增 `pet_set_size_ratio`、`PetShared.size`），因此下面全部是**最终构建**上的重跑结果；测试前已把档位恢复为 100%（`localStorage['verbot.pet.zoom']='1'`，`pet_set_size_ratio(1)`），使浮窗恢复 `inner 360×520 / outer 540×780`，避免尺寸档位干扰 DPI 回归。

### 4.1 R-1：150% 下复跑 PET-6 的 V-2 —— **通过**

起点先用 `pet_move_to(1754,922,0)` 落位（读回 `last_move=(1754,922)`、`outer=(1754,922)`），再用 PMv2 真实鼠标按住 `.pet-drag-handle` 拖到右下角 `(2000,800)`；光标起点 `(1784,952)`、终点 `(2030,830)`。

```text
SAMPLE tag=before  outer=(1754,922) size=540x780 cursor=(2030,830)
SAMPLE tag=hover   outer=(1754,922) size=540x780 cursor=(1784,952)
SAMPLE tag=down    outer=(1754,922) size=540x780 cursor=(1784,952)
SAMPLE tag=dragend outer=(2000,800) size=540x780 cursor=(2030,830)
SAMPLE tag=t0      outer=(2000,800) size=540x780 cursor=(2030,830)
SAMPLE tag=t300    outer=(2000,800) size=540x780 cursor=(2030,830)
SAMPLE tag=t1000   outer=(2000,800) size=540x780 cursor=(2030,830)
SAMPLE tag=t2500   outer=(2000,800) size=540x780 cursor=(2030,830)
```

判定：松手后 **t+0 / 300 / 1000 / 2500ms 四次读回全部等于 (2000,800)**，外框恒 `540×780`；与 PET-6 §4.2 的 V-2 数值**同量级、零回跳**。✅

### 4.2 R-2：拖拽被回退后 `last_move` 与 `outerPosition` 一致 —— **通过**

从 `(2000,800)` 真实拖向 Composer 禁区内的 `(996,596)`（起点光标 `(2030,830)`、终点 `(1026,626)`；本轮 Composer 禁区屏幕矩形约 `(501,637)-(1443,870)`，pet 落点矩形与之相交）：

```text
SAMPLE tag=before  outer=(2000,800) size=540x780
SAMPLE tag=dragend outer=(1749,749) size=540x780 cursor=(1026,626)
SAMPLE tag=t0      outer=(1749,749)
SAMPLE tag=t300    outer=(1749,749)
SAMPLE tag=t1000   outer=(1749,749)
SAMPLE tag=t2500   outer=(1749,749)
```

回退后诊断：

```json
{"visible":true,"ignore_cursor":true,"cursor_local":{"x":-482,"y":-82},
 "hit_regions":[{"x":81,"y":26,"w":198,"h":468},{"x":8,"y":8,"w":24,"h":24}],
 "forbidden_count":3,"last_dispatch":null,"last_move":{"x":1749,"y":749}}
```

判定：窗口被回退到 `(1749,749)` 且 2.5s 内稳定；**`last_move == outerPosition == (1749,749)`**，缺陷 B 修复在真实拖拽路径成立。✅

### 4.3 R-3：复跑 PET-6 被误拒的四个坐标 —— **通过**

第一次尝试时主窗口在 `(342,254)`（客户区 `(353,299)`），此时四个坐标**全部合法越界**（右上角禁区 `x 1913..2273 / y 299..371` 与 `1700..2240` 的 pet 矩形横向相交），因此四次调用全部被拒、窗口停在 `(1749,749)`：

```json
[{"tag":"R3-1700,300","before_last_move":{"x":1749,"y":749},"after_last_move":{"x":1749,"y":749},"outer_after":{"x":1749,"y":749}},
 {"tag":"R3-2000,300","before_last_move":{"x":1749,"y":749},"after_last_move":{"x":1749,"y":749},"outer_after":{"x":1749,"y":749}},
 {"tag":"R3-1700,100","before_last_move":{"x":1749,"y":749},"after_last_move":{"x":1749,"y":749},"outer_after":{"x":1749,"y":749}},
 {"tag":"R3-1640,300","before_last_move":{"x":1749,"y":749},"after_last_move":{"x":1749,"y":749},"outer_after":{"x":1749,"y":749}}]
```

该位置下「全拒」是**几何正确**的（不是修复失效）。按 PET-6 的环境把主窗用 Win32 `SetWindowPos` 移到 `outer=(152,152)`（客户区 `(163,197)`，即 PET-6 报告 §4.1 的主窗口径）后重跑：

```text
hwnd=1772486 outer=(152,152) size=1942x1346 clientOrigin=(163,197) clientSize=1920x1290
```

```json
[{"tag":"R3-1700,300","before_last_move":{"x":1749,"y":749},"after_last_move":{"x":1700,"y":300},"outer_after":{"x":1700,"y":300}},
 {"tag":"R3-2000,300","before_last_move":{"x":1700,"y":300},"after_last_move":{"x":2000,"y":300},"outer_after":{"x":2000,"y":300}},
 {"tag":"R3-1700,100","before_last_move":{"x":2000,"y":300},"after_last_move":{"x":2000,"y":300},"outer_after":{"x":2000,"y":300}},
 {"tag":"R3-1640,300","before_last_move":{"x":2000,"y":300},"after_last_move":{"x":1640,"y":300},"outer_after":{"x":1640,"y":300}}]
final_last_move = (1640,300)   forbidden_count = 3
```

判定：原先被误拒的 3 个合法点 `(1700,300)` / `(2000,300)` / `(1640,300)` **全部成功**；与右上角禁区相交的 `(1700,100)` **仍被正确拒绝**（窗口停在上一合法点）。与 PET-8 §W-2 的判决完全一致，缺陷 A 修复在最终构建上仍成立。✅

> 备注：为复现 PET-6 的四个坐标语义，本轮移动过主窗口位置（Win32，纯测试布置，不是源码改动）。移动到 `(152,152)` 后未再改回，后续卡可直接使用该位置；如需还原，用同一工具移回即可。

---

## 5 · 零源码改动自证

本卡没有写任何 `frontend/**`、`desktop/**`、`contracts/**` 文件。`git status --short` 相关段（注意：仓库在 T0 时就有 P4 各卡的既有未提交改动，不能以「整体为空」判定本卡）：

```text
 M desktop/src-tauri/src/lib.rs        # PET-8 / PET-10 改动
?? desktop/src-tauri/src/pet.rs        # PET-8 起新建、PET-10 追加
?? frontend/src/components/pet/PetSizeMenu.vue   # PET-10
?? frontend/src/views/PetWindow.vue               # PET-2/PET-10
?? frontend/src/composables/useDictation.ts       # PET-12
...
?? doc/电子规划/p4/report/PET-11-报告.md          # 本卡唯一新增
```

- 本卡产出的文件只有：`doc/电子规划/p4/report/PET-11-报告.md`、以及 `PET-6-报告.md` §4.2 追加的一行。
- 其余 M/?? 均可追溯到对应卡的执行报告（PET-7/PET-8/PET-10/PET-12），非本卡所为。

---

## 6 · 在 PET-6 §4.2 表追加的行（原文）

```markdown
| 后续补测 | 2026-11-08 · PET-11 | 150% 环境（PET-8+PET-10 合入后）：R-1 `(1754,922)→(2000,800)` t+0/300/1000/2500ms 四次读回恒等；R-2 拖拽入 Composer 禁区回退后 `last_move == outer == (1749,749)`；R-3 四坐标在复现环境下 3 合法成功 / 1 越界正确拒绝。V-1（100% 缩放）与 V-5（双屏异缩放）仍**未实测**，见 `PET-11-报告.md` |
```

---

## 7 · 边界与遗留

1. **V-1 未测不等于通过**；本报告不承诺「多 DPI 已修复」。V-1 的环境构造方式（切系统 100%）见 §2。~~需用户决策/操作~~ → **用户已于 2026-11-08 22:13 裁决「不做」，判环境不可达／豁免，见 §8**。
2. **V-5 未测**：单屏，不得用 150% 单屏结果代替。用户裁决只覆盖 V-1，V-5 维持未实测。
3. R-1~R-3 的通过只覆盖 **150% 单屏 + 100% 尺寸档位 + 最终构建**；不延伸到 30%/50%/150% 档位下的拖拽（属 PET-10 的 S-*，本卡不重复）。
4. PET-10 的 `pet_set_size_ratio` 接入 `PetShared.size` 后，禁区判定已按实际逻辑尺寸计算；本卡 R-3 在 100% 档位下复测无回归。
5. 取证工具：本机 PowerShell 5.1 中，回调委托里直接写 Output 不会回到管道，窗口枚举必须用 `[System.Collections.ArrayList]` + `$script:` 作用域收集；读数前必须 PMv2。该坑已固化为临时脚本 `petpos.ps1` / `pidwins.ps1` / `pet11-r1.ps1`。

---

## 8 · 用户裁决登记（2026-11-08 22:13，主控补记）

> 本节是**裁决记录，不是实测结果**。§2 的 V-1「未实测」是 20:58 的事实，保留不改；以下只记后续决定，避免后续 agent 反复上报或自行切系统缩放。

| 项 | 内容 |
|---|---|
| 裁决原文 | 「行，100%这个不做」（用户，2026-11-08 22:13） |
| 覆盖范围 | **仅 V-1（系统缩放 150% → 100% 的拖拽回归）**；不覆盖 V-5、不覆盖 R-1~R-3、不覆盖其它 DPI 相关项 |
| 最终状态 | **环境不可达／豁免，不补测、不再列为待办、不再上报「需用户决策」** |
| 依据 | ① 切系统缩放属整机级设置，会中断桌面、通常要注销/重登，会打断正在运行的六端口服务；② 100% 下 `scale=1`，改前改后数值相同，**即使补测也只是「回归」，不能反推「多 DPI 已修复」**（PET-6 §4.3 边界）；③ 卡片 `PET-11-DPI-RETEST.md` 里 11-04 的旧裁决「你切成 100%，我实测」已被本次新裁决取代 |
| 判定口径 | **豁免 ≠ 通过**。V-1 仍是「未实测」，报告、README、收口登记均不得把它写成已通过，也不得据此宣称多 DPI 已修复 |
| 未改动 | 未改 `cards/**`（禁改）、未改系统缩放、未改任何源码、未提交未 push |

**同步位置**：`desktop/README.md` L13-16、`report/PET-13-报告.md` §8 第 3 条与 §9.3、`PET-Wave3-派发说明.md` §1 问题归属表、`.workbuddy/memory/2026-11-08.md`。V-5 仍为未实测（本机 `monitor_count=1`）。
