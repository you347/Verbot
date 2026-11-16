# PET Wave 4 · G-5 真壳联合验收报告（J-1~J-12）

- 门禁：**G-5（主控独占，不派子代理）** · 2026-11-16 22:03–23:59 · 真壳（非浏览器态）
- 被测构建：`desktop/src-tauri/target/debug/verbot-desktop.exe`，文件时间戳 `2026-11-16 22:03`，进程 pid=78240、启动 `22:03:38`，路径实测一致
- 被测提交：Wave 4 四张卡的合入序列 `e44b804`(Lane B/PET-15) → `4e31039`(Lane C/PET-16) → `44e9d02`(Lane D/PET-17) → `5f4e409`(Lane A/PET-14)
- 判据来源（逐字）：`doc/电子规划/p4/PET-Wave3-派发说明.md` §五 的 J-1~J-12 表（L435-446）；PET-14 的 V-4/V-5/V-6 补测项来自 `doc/电子规划/p4/PET-Wave4-派发说明.md` §1 第 120 行
- 被测栈：`ai-python` 8000 / Java 8082 / Vite 5175 / MySQL 3307 / Redis 6380 全部由主控先前拉起，本门禁**未重启任何服务**
- 取证通道：WebView2 CDP `127.0.0.1:9222`（只做同步 `Runtime.evaluate`，异步结果先挂 `window.__x` 再二次取回）+ Win32 `GetWindowRect`/`SetCursorPos`/`mouse_event`（真实指针与真实按键，不用合成 DOM 事件）
- 复测脚本：`.run/g5-*.ps1`（G-5 关闭前保留，便于逐条复现；本轮新增 `g5-j6c.ps1`、`g5-j1b.ps1`、`g5-j12.ps1`、`g5-j5d.ps1`、`g5-j3b` 探针、`g5-v4.ps1`、`g5-emo-run.ps1`）

## 0. 结论速览

| 项 | 判据（原文摘） | 判定 | 一句话依据 |
| --- | --- | --- | --- |
| J-1 | 菜单原位弹出、外点/Esc 关闭、视觉零变化 | **PASS** | 菜单恒为 `(8,394,226×416)`，`foot/acct/side` 三块矩形四步逐字段一致 |
| J-2 | `safe_reported_at` 有值、`forbidden_count == 3` | **PASS + 口径需修订** | store `safe_reported_at=1794842798027`；`forbidden_count` 实测在 **3 ↔ 2** 摆动，「==3」不是恒等判据 |
| J-3 | 拖进禁区被拒且回退后 `last_move` 与 `outerPosition` 一致 | **PASS** | 请求 `(1900,200)` 后 `last_move` 保持 `(1638,448)`，Win32 矩形未动，Rust 日志同步落一条回退 |
| J-4 | 允许区与视觉允许区一致，误差 < 2px | **PASS（0 px）** | 四个屏幕点反算出的 CSS 坐标与 `cursor_local` 逐位相等 |
| J-5 | 30/50/100/150 四档可切、刷新后保持 | **PASS** | 四次真点击后尺寸精确 `162×234 / 270×390 / 540×780 / 810×1170`，中心恒为 `(1908,838)` |
| J-6 | 150% 不裁切 + 命中区与视觉边界偏差 < 8px | **FAIL（偏差 2~25 px）** | 命中区是 `rect()` 里写死的 55%/90% 矩形，不是轮廓实测；下摆恒越界 14/21 px |
| J-7 | Composer 真输入 / 60s 自动停 / 组合期不写穿 | **未闭合（需人工）** | 需要真人键盘与 60s 计时，脚本化 IME 组合期不可靠，本门禁不代跑 |
| J-8 | porcelain 只出现白名单路径 | **PASS + 判据口径已过时** | 提交前 12 个路径：11 个属 Lane A 白名单、1 个是主控自己追加的 `cards/PET-18-TESTBASE.md` 一行；无子代理越权写。但 Wave 3 那句「无 `ai-python/**`、无 `contracts/**`」与 Lane A 的必需改动直接冲突 |
| J-9 | `npm run type-check` 0 error | **PASS** | 提交后复跑 `vue-tsc --noEmit`，退出码 0 |
| J-10 | `cargo build` 通过 | **未跑（以静态证据替代）** | 四张卡对 `desktop/**` 零 diff；重建禁令禁止为对齐文档跑 build；正在运行的 exe 即验收所依据产物 |
| J-11 | 索引数字与 `cards/`、`report/` 实测一致 | **FAIL → 本报告同批修复** | 实测 cards 25 / report 25，索引仍写「现采 24 份」；加本报告后应为 26 |
| J-12 | 点空白只关面板；点导航第一次只关、第二次才跳转 | **PASS** | 第一次点击后 `route=/dashboard scrim=False`，第二次 `route=/search` |
| V-4 | `pet://state` payload 原文 | **PASS** | `{level:2,state:"emo_excited",text:"…",turn_id:"g5-v4-turn-1"}`，Rust `last_dispatch="emo_excited"` |
| V-5 | 6 档参数读数 + 回落时间轴 | **PASS** | 六档参数指纹互不相同；1.8s 全部回基线，`sad→ParamAngleY -8→-0.047`、`shy→ParamAngleX -12→-0.071` 逐项归还 |
| V-6 | 尺寸菜单 ✕ 真壳可达 | **PASS（早前轮次实测）** | ✕ 的 OS 点击可开可关；桌面外点击仍穿透（既有行为，未变） |

## 1. 测量口径（先钉死坐标，否则数越算越离谱）

本轮在这里踩过两次坑，写下来免得下一个智能体重踩：

1. **窗口尺寸有两套单位**：浮窗 100% 档 = **360×520 CSS / 540×780 设备像素**（`devicePixelRatio=1.5`）。CDP `Page.captureScreenshot` 返回的 PNG 是**设备像素**（实测 `g5-j6c-*.png` = 540×780），而 `pet_get_diagnostics().hit_regions`、`getBoundingClientRect()` 全是 **CSS 像素**，两者比对必须先 `/1.5`。
2. **`forbidden` 相对主窗口客户区，`regions` 相对浮窗客户区**；屏幕点 = 主窗口客户区原点 + rect × dpr。主窗口客户区原点实测 `(11,45)`（Rust 用 `inner_position()`，见 `desktop/src-tauri/src/pet.rs:279-283`），外框原点是 `(0,0)`——边框/标题栏差值恰好 11/45。
3. 「命中与否」在 Rust 侧没有独立字段：`Diagnostics`（`pet.rs:104-112`）只有 `visible / ignore_cursor / cursor_local / hit_regions / forbidden_count / last_dispatch / last_move`，**没有 `hit`**。因此判定一律用 `ignore_cursor` 取反作代理，并把 `cursor_local` 同时打出来做坐标自检。
4. PowerShell 5.1 侧的三个坑（都直接影响证据可信度）：`.run/*.ps1` 含中文注释时必须 **UTF-8 with BOM + CRLF**，否则按 GBK 解码，报出来的语法错误行号是假的；`[Uri]([string]$x)` 会把强制转换绑到整个对象上（用 `[Uri]::new()`）；函数里的 `Write-Output` 会被调用侧赋值吞掉（用 `Write-Host`）。

## 2. 逐条证据

### J-1 · 侧栏底栏点账号 → 菜单原位、外点/Esc 关闭、视觉零变化（PET-7）

操作：OS 级 `SetCursorPos` + `mouse_event` 真实左键点账号按钮中心（屏幕点 `(154,1298)`），再点空白 `(926,510)`，再开一次后按真实 Esc（`keybd_event 0x1B`）。全程未使用合成事件。

```
1_baseline             route=/dashboard scrim=False menu= focusCls= hasFocus=True items=[…10 项…]
                       clientOrigin=(11,45) dpr=1.5 foot=0,756,259,104 acct=8,818,175,34 side=0,0,260,860
  acct_click_screen=(154,1298)
2_after_1st_click      route=/dashboard scrim=True menu=8,394,226,416 focusCls=menu-item items=[…10 项…]
  blank_click_screen=(926,510)
4_outside_blank_closes route=/dashboard scrim=False menu= focusCls= foot=0,756,259,104 acct=8,818,175,34 side=0,0,260,860
5_reopened             route=/dashboard scrim=True menu=8,394,226,416 focusCls=menu-item
6_after_esc            route=/dashboard scrim=False menu= focusCls=
```

- 原位弹出：菜单矩形两次都是 `(8,394,226×416)`，贴在账号 `(8,818,175×34)` 上方，不是屏幕居中；
- 自动聚焦：`focusCls=menu-item`（键盘可达的第一步命中第一项）；
- 外点关闭 **不改路由**（`route=/dashboard` 全程未变），Esc 关闭同样不改路由；
- 视觉零变化：`foot / acct / side` 三块矩形在四步里逐字段相同，说明面板的挂载/卸载没有引起侧栏回流。

**观察，未定论**：本轮第一次跑同样四个 OS 点击时菜单一次都没开（`scrim=False` 全程），当时主窗口不是前台窗口；把主窗口 raise 之后再跑才复现上面的序列。这符合「未激活窗口的第一次点击被激活吞掉」的 Windows/WebView2 常规行为，但**没有专门设对照组**（复现它需要把 IDE 设为前台，会打断本会话），所以只记为观察，不当缺陷登记。

### J-2 · `pet_get_diagnostics` 与 `safe_reported_at`（PET-9）—— 判据口径需修订

```
store 实测：{"safe_reported_at":1794842798027,"forbidden_count":3,"available":true,
             "state":"idle","emotion":"neutral","emotion_source":"","last_emotion_dropped_at":0,"visible":false}
Rust 实测（同一时刻）：{"forbidden_count":3,"hit_regions":[…2 块…],"last_move":{"x":1638,"y":448}}
```

1. **`safe_reported_at` 不在 `Diagnostics` 里**。它是前端 store 的字段（`frontend/src/stores/pet.ts:111`，只在 `report_safe_zones()` 里写，见 `:213-214`）。Wave 3 那句「`pet_get_diagnostics` 确认 `safe_reported_at` 有值」按字面执行不出来，正确通道是读 Pinia。判据本身成立（值确实有），但**表述要改**（见 §3 D-1）。
2. **`forbidden_count == 3` 不是恒等判据**。实测 3 与 2 都出现过：路由 `/search` 与 `/dashboard` 不同、主窗口位置改变后不同（本轮把主窗口从 `(120,120)` 移到 `(0,0)` 之后 Rust 侧立刻从 3 变 2）。合理判据是「>0 且随禁区上报刷新而变化」，而不是等于某个具体数。
3. 顺带暴露一个记账不一致：store 的 `visible=false` 而浮窗实际可见。原因是 `set_visible` 至今零调用方（审计 #20 的同一批欠账），store 的 `visible` 只是「没人告诉过我」的默认值，不代表真实可见性。

### J-3 · 拖进 composer 禁区被拒 + 回退后 `last_move` 与 `outerPosition` 一致（PET-8 缺陷 B）

命令式（本轮复测）：

```
before_last_move=(1638,448)  rust_forbidden_count=3
request=pet_move_to(1900,200) -> 未抛错（Rust 侧拒绝并回退，不是 Err）
after_last_move =(1638,448)   Win32 实测窗口 = 1638,448 540x780   ← 完全没动
Rust 日志：[pet] pet_move_to 目标命中禁区，回退到上一个合法位置
```

原生拖拽（早前轮次实测，脚本 `.run/g5-drag.ps1`）：`mouse_event` 按下 → 真实移动到 composer 禁区 → 松开，窗口停在 `(1627,320)` 未被拖入，Rust 日志同一件事记了 14 条：

```
[pet] 拖拽终点命中禁区，回退到上一个合法位置      ×14
[pet] pet_move_to 目标命中禁区，回退到上一个合法位置  ×9
[pet] 尺寸档位撞禁区，已自动落位到最近合法点 (1503, 253)
```

两条路径（拖拽 / `pet_move_to`）都验证了「拒收 + 回退到上一个合法位置 + `last_move` 与真实窗口原点一致」，PET-8 缺陷 B 在真壳里成立。

### J-4 · 允许区与视觉允许区误差 < 2px（PET-8 缺陷 A）

用 150% 档（窗口 `(1503,253) 810×1170`，dpr=1.5）把光标放到四个由「Win32 原点 + CSS rect × dpr」反算出的屏幕点，读 `cursor_local`：

```
A 屏幕(1938,1372) cursor_local=(290.0, 746.0)     ← 期望 CSS(290,746)
B 屏幕(1713, 343) cursor_local=(140.0,  60.0)     ← 期望 CSS(140, 60)
C 屏幕(1938, 853) cursor_local=(290.0, 400.0)     ← 期望 CSS(290,400)
D 屏幕(2283, 313) cursor_local=(520.0,  40.0)     ← 窗口外，仍按同一公式线性成立
```

四点到达坐标**逐位相等（误差 0 px < 2px）**，判据通过；同时 `ignore_cursor` 在 C=False（命中）、D=True（穿透），说明穿透判定与这套坐标是同一来源。

### J-5 · 右键出 30/50/100/150 菜单、四档可切、刷新后保持（PET-10）

真点击序列（每档都由 OS 右键开菜单 → OS 左击菜单项，`aria-checked` 同步）：

```
before_30   win=(1773,643) 270x390 center=(1908,838) zoom=0.5
  items=4 checked=[50%] target=30%  logical=(77,135,95x28) click=(1960,867)
after_pick_30   win=(1827,721) 162x234 center=(1908,838) zoom=0.3
  items=4 checked=[30%] target=150% logical=(9,127,95x28) click=(1912,933)
after_pick_150  win=(1503,253) 810x1170 center=(1908,838) zoom=1.5
  items=4 checked=[150%] target=100% logical=(275,483,95x28) click=(1987,999)
after_pick_100  win=(1638,448) 540x780 center=(1908,838) zoom=1
```

- 四档尺寸精确等于 `0.3/0.5/1/1.5 × 540×780`（设备像素），**中心恒为 (1908,838)** → 中心锚定无漂移；
- `aria-checked` 始终只标当前档，`localStorage('verbot.pet.zoom')` 与之一致；
- 刷新保持：`localStorage=0.5` → `location.reload()` → 窗口变 `270×390`、`innerWidth=180`（= 0.5 × 360 CSS）✓。

但同一条链路的**反面**本轮实测到了，见 §3 D-2（冷启动恢复条件把 100% 档排除在外）。

### J-6 · 150% 档不裁切 + 命中区与视觉边界偏差 < 8px —— **FAIL**

判据前半「角色不被窗口裁切」**PASS**（角色画在 `.pet-stage` 内，`overflow:hidden` 未切掉轮廓，截图 alpha 上界始终 ≤ 窗口内边界）。

判据后半 **FAIL**。角色是 Live2D，待机也有呼吸/微摆，所以连拍多帧、每帧与**同一帧**的 `hit_regions[0]` 对齐（已排除气泡与手柄像素）：

```
100% 档（region=(81,26)-(279,494)）
frame=1 silhouette=(61.3,15.3)-(292.0,508.0)  dL=19.7 dT=10.7 dR=13.0 dB=14
frame=2 silhouette=(74.7,14.0)-(271.3,508.0)  dL= 6.3 dT=12.0 dR=-7.7 dB=14
frame=3 silhouette=(68.7,16.7)-(275.3,508.0)  dL=12.3 dT= 9.3 dR=-3.7 dB=14
frame=4 silhouette=(70.7,13.3)-(272.7,508.0)  dL=10.3 dT=12.7 dR=-6.3 dB=14
frame=5 silhouette=(70.0,19.3)-(278.0,508.0)  dL=11.0 dT= 6.7 dR=-1.0 dB=14

150% 档（region=(122,39)-(419,741)）
frame=1 silhouette=(96.7,31.3)-(441.3,762.0)  dL=25.3 dT= 7.7 dR=22.3 dB=21
frame=2 silhouette=(106.0,26.7)-(432.0,762.0) dL=16.0 dT=12.3 dR=13.0 dB=21
frame=3 silhouette=(120.0,22.0)-(421.3,762.0) dL= 2.0 dT=17.0 dR= 2.3 dB=21
```

- 单位都是 CSS 像素；`dL/dT/dR/dB` 为「region 边 − 轮廓边」，正值 = 命中区比可见轮廓大（点空气也响应），负值 = 轮廓超出命中区（看得见但点不到）；
- 判据要 <8px，实测四条边最大 **25.3px**，且 **下边恒越界**（100% 差 14px、150% 差 21px）。这条不是巧合：`rect()` 取高 90% 居中，下沿留白本身就是 5%（100% 档 26px、150% 档 39px），实测越界 14/21px 全部落在这段留白里——即「留白留错了地方」，轮廓的下沿比启发式框更靠下。

用户可见后果（真壳实测，150% 档，OS 光标 + `ignore_cursor` 代理）：

| 点 | 位置 | 视觉 | region | `ignore_cursor` | 实际行为 |
| --- | --- | --- | --- | --- | --- |
| A | CSS (290,746) | **角色下摆上**（该行 alpha 实测 x 224..358） | 区外 | `True` | 点击穿透到后面的主窗口——看得见点不到 |
| B | CSS (140,60) | **空气**（该行 alpha 只有 x 206..319） | 区内 | `False` | 窗口拦住点击——空气可点 |
| C | CSS (290,400) | 角色身体 | 区内 | `False` | 正确 |
| D | CSS (520,40) | 窗外 | — | `True` | 正确穿透 |

根因是**实现口径**，不是参数没调好：`frontend/src/components/pet/PetStage.vue:113-122` 的 `rect()` 直接返回「舞台宽的 55%、高的 90%、居中」的固定矩形，与模型真实包围盒无关；而 Live2D 的轮廓每帧都在动，所以任何固定百分比都不可能稳定 <8px。修法只有一个方向——命中区改为按模型实测（canvas alpha 包围盒或 pixi sprite bounds）上报，或在 `.pet-stage__hit` 外层用与轮廓同源的缩放系数并把下沿留白对齐到实测值。**本门禁不改码**，登记为 D-5 交主控裁决。

（早前轮次曾报出 `29.3/10.3/9.0/20.3` 一组数，那是本轮 §1 第 1 条口径错误未纠正前算出来的，**作废**，以本节多帧实测为准。）

### J-7 · Composer 真输入 / 60s 自动停 / 组合期不写穿（PET-12）—— **未闭合，需人工**

三条都需要真人键盘：中文 IME 组合期（拼音未上屏）能否被自动写入路径打断，脚本合成 `compositionstart` 与真实 IME 不是同一件事；60s 自动停需要自然等待且期间不能有其他输入干扰。本门禁不代跑、不 mock，登记为人工项，执行人与步骤见 §4。

### J-8 · porcelain 只出现白名单路径 —— **PASS，但判据口径已过时**

Lane A 提交**之前**的实测：

```
 M ai-python/app/core/orchestrator.py
 M contracts/ws/events.md
 M doc/电子规划/p4/cards/PET-18-TESTBASE.md
 M frontend/src/components/VoiceAvatar.vue
 M frontend/src/components/pet/types.ts
 M frontend/src/stores/pet.ts
 M frontend/src/stores/session.ts
 M frontend/src/views/PetWindow.vue
 M frontend/src/ws/client.ts
?? ai-python/app/core/emotion.py
?? ai-python/tests/test_emotion.py
?? doc/电子规划/p4/report/PET-14-报告.md
```

12 个路径里 11 个属 Lane A（PET-14）卡面可写白名单，第 12 个 `cards/PET-18-TESTBASE.md` 是主控自己追加的一行 §8 硬前置（文档卡，Lane D 口径内），没有一个是子代理越权写的；`git diff --stat` = 9 files / +454 / −15；`ai-python/.env` 未被触碰、未入暂存（口径依据用户级规则：只允许判断键有无，禁止读取或回显值）。

但 Wave 3 的 J-8 原文写的是「**无 `ai-python/**`、无 `contracts/**`**」——那是七张卡时代的口径。Wave 4 Lane A 的卡面动作 1/2 **必须**同时改 `orchestrator.py` 与 `contracts/ws/events.md`，所以这条判据对本波天然不成立。正确判据应改为「只出现本波四张卡白名单之内的路径」。登记为 D-1 的第 2 项（文档补记，不改写历史结论）。

### J-9 · `npm run type-check` 0 error —— **PASS**

Lane A 提交之后复跑：

```
> verbot-frontend@0.1.0 type-check
> vue-tsc --noEmit
TYPE_CHECK_EXIT=0
```

### J-10 · `cargo build` 通过 —— **本门禁未跑，以静态证据替代**

```
$ git diff --stat e44b804~1..HEAD -- desktop/     # Wave 4 四张卡的全部 Rust 侧改动
（空输出 = desktop/** 零 diff）
$ ls desktop/src-tauri/target/debug/verbot-desktop.exe
2026-11-16 22:03   13528576 bytes
$ Get-Process verbot-desktop  → pid=78240 StartTime=22:03:38（就是上面这个 exe）
```

三条理由叠加：① 四张卡对 Rust 零改动；② `PET-Wave3-派发说明.md:452` 的**重建禁令**明确禁止为「对齐文档」跑 `cargo build`（会重写 `gen/schemas/capabilities.json`）；③ 正在运行的产物就是这些 Rust 代码的编译结果，本门禁全部真壳证据都来自它。
所以 J-10 记为「不适用（以零 diff + 运行中产物替代）」。若主控要求一个绿色的 `cargo build` 输出，请在下一次**允许重建**的窗口里补跑，并同时确认 `capabilities.json` 仍是 `["main","pet"]`。

### J-11 · 索引数字与实测一致 —— **FAIL → 与本报告同批修复**

```
$ ls doc/电子规划/p4/cards/*.md  | wc -l   → 25
$ ls doc/电子规划/p4/report/*.md | wc -l   → 25（含 PET-14-报告.md，Lane A 交付）
$ grep 现采 doc/文档索引与效力等级.md      → 「现采 24 份」（旧值）
```

索引 L93 那句「现采 24 份」已经落后（PET-14 报告落地后就是 25），本报告的交付使其应为 **26**；同一行还把 `PET-14` 列为「暂无报告文件」，同样过时。已在本批直接改为实测值并保留缺号说明。另：Wave 3 J-11 的另两条（不再出现「P0 阶段」「PET-1~PET-5」）现采 0 命中，PASS。

### J-12 · 面板打开时点空白 / 点侧栏导航 —— **PASS**

```
1_baseline                route=/dashboard scrim=False drawer=False nav=/search
  acct_click=(154,1298)
2_panel_open              route=/dashboard scrim=True  drawer=False nav=/search
  nav_first_click=(205,225)
3_after_first_nav_click   route=/dashboard scrim=False drawer=False      ← 第一次只关面板，没跳转
4_after_second_nav_click  route=/search    scrim=False drawer=False      ← 第二次才导航
```

与 `frontend/src/components/AppLayout.vue:227`（`.shell` 点击先 `closeUserMenu()`）和 `.menu-scrim`(z-index 79) / `.menu`(z-index 80) 的层级设计一致：面板打开时第一次点击被遮罩接住。
「`.scrim` 抽屉态仍是两步关闭」这半条**未覆盖**——桌面宽度下 `drawer=False` 全程为假，抽屉态只在 ≤768px 视口才存在，属 §4 人工项。

### V-4 / V-5 / V-6 · PET-14 的三条真壳补测项

**V-4 payload 原文（PASS）**：主窗口发起 `pet_dispatch`，浮窗页 `listen('pet://state')` 抓到的原文：

```
pet_state_payloads=[{"level":2,"state":"emo_excited","text":"太棒了！这局真给你跑通了","turn_id":"g5-v4-turn-1"}]
rust_diagnostics: "last_dispatch":"emo_excited"
hit_regions 随文案出现第三块（气泡）：[…,{"x":90,"y":452,"w":180,"h":56},…]；清空文案后回到 2 块
```

四个字段齐（设计 §5.3），且**方向正确**（生产者=主窗口，消费者=浮窗）。附带证明气泡命中区随文案出现/消失。

**V-5 六档参数读数 + 回落时间轴（PASS）**：`.run/g5-emo-run.ps1` 走 `store.dispatch → Rust pet_dispatch → pet://state → PetWindow.try_emotion` 全链路，每档之间让开 10s 同情绪冷却，采样模型真实参数：

```
tag      at600 ParamAngleZ ParamBodyAngleZ MouthForm EyeLSmile BrowLForm Param37   Ay/Ax
happy      5.0     -0.972      0.8          0.9        0.3       0.3      Ay 0
excited   13.9      9.123      1.0          1.0        0.45      0.7      Ay 0
sad       -4.0     -0.768     -0.55         0         -0.75     -0.45     Ay=-8
worried  -10.0     -0.643     -0.5          0         -0.40     -0.20     Ay 0
shy        8.0     -0.508      0.35         1          0.15      0.1      Ax=-12
neutral    0.0     -0.365      0.3          0.25       0         0        Ay 0

1.8s 后（回落应已完成）：AngleZ 0.034/0.044/-0.024/-0.059/0.047/0，MouthForm ≈0.3，EyeLSmile ≈0.25，BrowLForm ≈0.002，Param37 ≈0.002
                         sad 的 ParamAngleY = -0.047、shy 的 ParamAngleX = -0.071；12.8s 全部为 0
```

三个判定点：① 六档参数指纹两两可分（AngleZ 5/13.9/−4/−10/8/0 一列就足以区分）；② `excited` 的「大幅 + 短促」真的生效了——`ParamBodyAngleZ=9.123`、`ParamAngleZ≈14`（改动前它被呼吸微摆的整帧赋值抹平，实测只有 −0.821，与 happy 同量级）；③ **1.6s 回落 + 情绪参数逐项归还基线**，特别是 `sad→AngleY` 与 `shy→AngleX` 不再残留（这正是 `EMOTION_KEYS` 并集表存在的理由，提交信息里的承诺在这里被实测兑现）。

一处如实说明：`pet.state`（store 记账）在 12.8s 后仍是 `emo_*`，而浮窗画面已回 `idle`。因为页面侧 `fall_back_to_idle()` 不会反向通知 store，Rust 也不回发事件。这与 store 头注释「保存**最近一次派发**的状态」一致，属设计而非缺陷；但它不参与忙态判定的反面要记住：`is_interruptible()` 只看 `speak/listen/think/hide`，`emo_*` 永远可打断，行为符合动作 5。

**V-6 尺寸菜单 ✕（PASS，沿用早前轮次实测）**：真壳 OS 点击 ✕ 可开可关，行为与 Lane B 报告一致；本轮未重复该实验，因为它会改动菜单开关态且与 J-1/J-5 的覆盖高度重叠。**桌面外点击仍穿透**（浮窗 `focusable(false)` + 无键盘焦点）是既有行为，未被本波改变。

## 3. 新发现（本门禁产生，均**未**改码）

| 编号 | 发现 | 证据 | 建议动作（待主控裁决） |
| --- | --- | --- | --- |
| **D-1** | J-2 与 J-8 两条判据的口径已过时：`safe_reported_at` 不在 `Diagnostics` 而是 store 字段；`forbidden_count` 实测 3↔2 摆动，不等于 3；J-8「无 `ai-python/**`、无 `contracts/**`」与 Lane A 必需改动冲突 | `pet.rs:104-112` 无该字段；本轮 store 与 Rust 同时刻读数；Lane A porcelain 12 路径 | 向 `PET-Wave3-派发说明.md` §五 的 J 表加**追加式补记**（只追加不改写历史结论，与 PET-17 纪律一致） |
| **D-2** | 冷启动恢复档位的条件是 `pet_ratio.value !== 1`，把 100% 档排除在外：若 stored=1 而窗口实际停在别的档位，reload 后**不会**缩回 100%，且此时在菜单里点 100% 因为值没变也不会触发 `watch` → 用户必须「先选别的档再选回来」 | `PetWindow.vue:410-418`（`if (pet_ratio.value !== 1)`）+ 本轮实测：stored='1' reload 后 `innerWidth` 仍是 540（1.5 档），必须显式 `pet_set_size_ratio(1)` 才回位；对照组 stored='0.5' reload 正确变 180 | 去掉 `!== 1` 条件，改为挂载时无条件 `apply_ratio` 一次（或把档位持久化到 Rust 侧做单一真源）。属新缺陷，建议立卡 |
| **D-3** | `hit.rs:56-57` 的文档注释仍写「以 `main.outer_position()` 为准」，而禁区换算实际用 `inner_position()`（`pet.rs:279-283` 还专门写了为什么不能用 outer） | 两处注释与实现现采 | 纯注释级修正，可与 D-1 并入同一张文档卡 |
| **D-4** | 150% 档的合法落点带极窄：中心锚定不校验工作区边界，实测有一次把窗口推到 `x` 越界 88px；同一时刻 titlebar 插槽禁区 + composer 禁区把可用区间压到 `x∈[1487,1750], y≥238`，脚本要试多个候选点才落得下去 | `find_nearest_legal_position`（`pet.rs:432`）只避开禁区、不看显示器工作区；本轮 `no legal park spot found` 记录 | 建议在 `find_nearest_legal_position` 之后再加一层工作区夹紧；是否立案由主控定 |
| **D-5** | 命中区与视觉轮廓结构性对不上（J-6 FAIL 的根因）：`PetStage.vue:113-122` 用固定 55%/90%，而 Live2D 轮廓每帧在动 | J-6 多帧实测 2~25px；A/B 两点的穿透差异 | 立卡改「按实测包围盒上报」；短期可先把下沿 5% 留白收掉，至少消除「下摆点不到」这条恒定偏差 |

## 4. 未闭合 / 需人工清单（按主控要求逐条呈现，不粉饰）

1. **J-7 全部三条**需真人键盘与真实计时（IM 组合期、60s 自动停、组合期不被写穿）。执行人：主控或人工验收者；步骤：真壳里在 composer 打中文拼音**不选词**，观察是否有自动写入打断；再输入一句发出去，静置 60s 看是否自动停止；全程不改码。
2. **J-10** 未跑 `cargo build`（理由见 §2 J-10），需要一个**允许重建**的窗口补跑，并复核 `gen/schemas/capabilities.json` 仍为 `["main","pet"]`。
3. **J-12 的抽屉态**半条未覆盖（桌面宽度 `drawer=False`），需要把主窗口拉到 ≤768px CSS 宽再跑一次两步关闭。
4. **V-6** 沿用早前轮次结论，本轮未复测（与 J-1/J-5 重叠度高）。
5. **J-6 的修复**未做：本门禁只取证不改码，D-5 立卡前，「命中区偏差 <8px」这条判据在真壳上**不成立**，任何「J-6 已过」的表述都是假的。
6. **PET-14 审计 #20 未整体闭合**：本波接通的是 `conversation_message → emo_*` 这一条生产者，9 个原 `PetState` 在 IPC 方向上仍是零生产者（`success/fail/scan/dodge` 无人派发），store 的 `set_visible`/`move_to` 也仍是零调用方（本轮副作用证据：store `visible=false` 而浮窗可见）。口径见 `doc/电子规划/p4/report/PET-14-报告.md:885-887`。
7. **E2E 闲聊链路未跑真后端**：V-4/V-5 是「主窗口发起 `pet_dispatch`」这一段的实测，`intent==chitchat → metadata.emotion → session.ts 派发` 的完整链路只由 `pytest tests/test_emotion.py`（49 passed）与代码走查覆盖，没有真壳里发一条真实闲聊消息端到端验证。另注：早前 `ai-python` 全量 `pytest` 有一个与 PET 无关的**段错误**（`test_ws_auth.py` 的 JWT 缺失分支），已单独登记为欠账，未修。
8. **未登录态**：本轮 SNAP 里 `acctText=未登录`——fresh demo 登录成功但 dashboard 仍渲染未登录，未深究（不属 PET 范围，登记不追）。

## 5. 环境与状态披露（谁被我动了）

- **OS 级光标被移动过多次**，每次探针结束都还原到进入前的 `GetCursorPos` 值；期间用户如果手动用鼠标会互相干扰。
- **主窗口位置被改过**：从 `(308,1260)`（会话开始时它在屏幕外）→ `(120,120)` → 本轮为做前台激活移到 `(0,0)`（`SetWindowPos`，NOSIZE）。**当前状态：`(0,0) 1942×1346`**。这是 J-2 `forbidden_count` 从 3 变 2 的直接原因。
- **浮窗最终状态**：100% 档 `540×780` 设备像素，位置 `(1649,307)`（被禁区避让/吸附挪过一次，属正常行为），`zoom=1`、菜单关闭、气泡文案已清空、`last_dispatch=idle`。
- **页面被 reload 过多次**（J-5 / J-1 序列），`:5175` 的 `localStorage` 里仍留有早前泳道写入的开发 JWT 副本——卫生项，**未清**（清理会打断会话，且它是 demo 口令换出来的本地态；真壳重启即失效）。
- **MySQL 容器**在更早的泳道里被 `stack.ps1` 重建过一次（本门禁未重启任何服务）。
- 本轮**没有** `git commit / push / stash / checkout / reset / clean` 之外的破坏性操作；`.run/g5-*` 为一次性取证脚本与截图，G-5 收尾后清理。

## 6. 收尾动作

1. 本报告与 `doc/文档索引与效力等级.md` 的份数修正（24 → 26，并把 `PET-14` 从「暂无报告」缺号里摘掉）同批提交，即 J-11 的闭环。
2. D-1 / D-3 建议并成一张文档卡（追加式补记，不改写历史结论）；D-2 / D-5 各立一张代码卡；D-4 由主控决定是否立案。
3. PET-18（前端测试底座）的实施派发以 `5f4e409` 已落地为硬前置——该条件现已满足（`cards/PET-18-TESTBASE.md` §8 那句前置在 Lane A 提交里一并入库）。
4. §4 第 1/2/3 项需要在下一次人工窗口里补，补完直接在本报告末尾追加「人工补测」小节，不另起文件。
