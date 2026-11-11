# PET-13 · 文档 / 生成物 / 临时文件收口（AG-DOC-CLOSEOUT2）

- 依据：`doc/电子规划/p4/report/PET-5-报告.md` §4（漂移 a/b/c「只登记不改」）、§6（Q-9 遗留）、
  `doc/电子规划/p4/report/PET-1-报告.md` §验收表（`cargo build` 未通过、真机未验收）
- 仓库：`c:\Users\Lenovo\Desktop\Verbot`
- **本卡不改任何源码**：`frontend/**`、`desktop/src-tauri/**`、`backend-java/**`、`ai-python/**`、`contracts/**` 全程只读
- 可写路径：
  - `README.md`（**仅** 顶部阶段行 + §一 本地兜底 ASR 那一行，见动作 2 / 动作 4）
  - `doc/文档索引与效力等级.md`（**仅** §四 的两行 + 新增两行，见动作 3）
  - `desktop/README.md`（**仅**「现状」块里关于构建/验收状态的一句，见动作 5）
  - `.run/`（**仅** 动作 6 白名单内的文件）
  - `doc/电子规划/p4/report/PET-13-报告.md`（新建）
- 禁止：
  - 改任何源码；改任何 `cards/**`；改 `report/PET-1..PET-12` 报告的正文与结论段
  - 改 `doc/电子规划/p4/P4落地设计.md`、`悬浮助手-升级设计.md`（已被取代的条款也不许删，只能由设计卡处理）
  - **跑 `cargo build` / 重写 `desktop/src-tauri/gen/schemas/capabilities.json`**：
    该文件**已经是 `["main","pet"]`**，Q-9 事实已关闭（见动作 5），再跑一次纯属浪费并可能引入无关 diff
  - 删 `.run/petwin.ps1`、`.run/cdp-eval.ps1`、`.run/*.pid`、`.run/pet1-baseline.txt`：
    前两个是运维工具，PET-11 正在用；pid 文件用于收尾杀进程；baseline 是 PET-11 的取证输入
  - 把任何「未验收」写成「已通过」（PET-1/2/6 的真机验收仍未全跑）
- 交付物：`doc/电子规划/p4/report/PET-13-报告.md`

## 现状（先核实，别按文档写）

| 位置 | 当前事实 | 结论 |
|---|---|---|
| `README.md` L5 | 「当前处于 **P0 阶段（工程准备）**，P1 起进入语音闭环开发。」 | ❌ 与实际（P4 已冻结、PET 支线 12 张卡）差 4 个阶段 |
| `README.md` L22-L23 | 本地兜底 LLM = llama.cpp + Gemma；本地兜底 ASR = **faster-whisper `base`** | ⚠️ 与 `asr.py` L452 的 `provider="sensevoice_local"` 口径不一致，**先核实再改一句** |
| `doc/文档索引与效力等级.md` L89 | `cards/**` 只写「P4-A~P4-G」 | ⚠️ 漏 PET-1~PET-12 共 12 张 |
| `doc/文档索引与效力等级.md` L92 | 「`PET-*.md` PET 支线任务卡（**5 张：PET-1~PET-5**）」 | ❌ 实际 `cards/` 共 **19** 个 md（P4-A~G 7 + PET-1~12 12） |
| `doc/文档索引与效力等级.md` §四 | 无 `p4/report/**` 行、无 `悬浮助手-派发说明.md` 行 | ❌ 13 份报告 + 1 份派发说明未入索引 |
| `desktop/src-tauri/gen/schemas/capabilities.json` L1 | `"windows":["main","pet"]` | ✅ **Q-9 已关闭**，与源文件 `capabilities/default.json` L5 一致 |
| `desktop/src-tauri/capabilities/default.json` | 同上，`permissions` 三条 | ✅ 无需改 |
| `desktop/README.md` | PET-5 已加「现状（2026-11-04）」块，写明「构建与真机验收尚未通过」 | ⚠️ 只有**实测证据**才能改这句 |
| `.run/` | 30 项（本卡编制时计数），含 `_tmp.pcm/_tmp.wav`、`breeze_*`（10 个）、`verbot_*.mp3`（6 个）、`rustup-init.exe`、`p4c_asr_local_check.py`、`tts_http_check.py`、`tts_stub.js`、`pet1-baseline.txt`、`*.pid`（3 个）、`cdp-token.txt` | ⚠️ 见动作 6 三分法（**以动作 1 实测计数为准**） |
| `.run/cdp-token.txt` | **明文 JWT**（调试期写入） | 🔴 安全项，必须处置 |

## 动作

### 1. 只读取证（先跑，所有结论以此为准）

```powershell
Get-ChildItem doc\电子规划\p4\cards -Filter *.md | Measure-Object | Select-Object Count
# 期望：19（若本卡合入后新增卡，按实际写，不要抄这个数）

Get-ChildItem doc\电子规划\p4\report -Filter *.md | Measure-Object | Select-Object Count
# 期望：13（PET-13 报告落盘后为 14，报告里要写清"含本报告"）

Get-ChildItem .run -File | Measure-Object | Select-Object Count
# 编制时为 30；若与卡面数字不同，一律以这里的实测为准，并在报告注明

Select-String -Path README.md -Pattern 'P0 阶段|faster-whisper|sensevoice'
Select-String -Path 'doc\文档索引与效力等级.md' -Pattern 'PET-1~PET-5|P4-A~P4-G'
Get-Content desktop\src-tauri\gen\schemas\capabilities.json
```

> **PowerShell 5.1 陷阱**：`Select-String -Path 'x\**\*.ts'` 不递归且静默少扫；
> 需要递归一律 `Get-ChildItem -Recurse -Include | Select-String`。

### 2. `README.md` L5 —— 阶段行改写

只改这一行（**不许动上下文与 §一 表格的其他行**）：

```markdown
<!-- before -->
当前处于 **P0 阶段（工程准备）**，P1 起进入语音闭环开发。完整排期见 `doc/架构决策记录.md`。

<!-- after -->
当前处于 **P4 阶段（桌面悬浮助手）**：语音闭环（P1）、多 Agent（P2）、前端全量与记忆（P3）已落地，
P4 的桌面壳与悬浮助手正在收口中——**PET 支线的真机验收尚未全部通过**，不要按本文当成已验收能力去点。
排期与效力分级见 `doc/架构决策记录.md` 与 `doc/文档索引与效力等级.md`。
```

依据：`doc/文档索引与效力等级.md` §四（P4 已冻结）+ PET-5 报告 §4「漂移 a：README 仍写 P0（只登记不改）」。
**不许**顺手改 README 其他章节（PET-5 已处理过 `orb` 与托盘项）。

### 3. `doc/文档索引与效力等级.md` §四 —— 两行修正 + 两行新增

**修正 L89**：

```markdown
<!-- before -->
| `doc/电子规划/p4/cards/**` | P4 任务卡（P4-A~P4-G） | **L2 附件**（七段式任务书；A/B/C 为 Wave 1，D/E/F/G 为 Wave 2） |

<!-- after -->
| `doc/电子规划/p4/cards/**` | P4 任务卡（P4-A~P4-G + PET-1~PET-12） | **L2 附件**（七段式任务书；P4-A/B/C 为 Wave 1，P4-D/E/F/G 为 Wave 2；PET-1~6 为浮窗支线 Wave1-2，PET-7~12 为 Wave 3） |
```

**修正 L92**：

```markdown
<!-- before -->
| `doc/电子规划/p4/cards/PET-*.md` | PET 支线任务卡（5 张：PET-1~PET-5） | **L2 附件**（…） |

<!-- after -->
| `doc/电子规划/p4/cards/PET-*.md` | PET 支线任务卡（12 张：PET-1~PET-12） | **L2 附件**（…；PET-5/PET-13 为文档收口卡，只改 `doc/**` 与 `desktop/README.md`；PET-11 为纯测量卡，零源码改动） |
```

**新增两行**（接在 L92 之后）：

```markdown
| `doc/电子规划/p4/report/**` | PET / P4 执行报告（13 份） | **L2 附件 · 非真源**（每份对应一张卡或一次实测；报告结论只有在本表登记后才具效力；未在报告内出现的结论一律视为未验收） |
| `doc/电子规划/p4/悬浮助手-派发说明.md` | PET 支线 Wave 1-2 派发 | **派发说明，非 L2**（所有权互斥表 + 逐字投递包裹 + T0/T1/T2 编排 + 联合验收 J-x） |
```

> 报告份数若与动作 1 实测不一致，**以实测为准**，并在此行写明「N 份」。

### 4. `README.md` L23 —— 本地兜底 ASR 口径（**先证实再改**）

核实顺序：

```powershell
Select-String -Path ai-python\app\services\asr.py -Pattern 'provider="|asr_provider ==|本地通道'
Select-String -Path ai-python\.env -Pattern 'ASR_PROVIDER|ASR_LOCAL_BASE_URL' -ErrorAction SilentlyContinue
Select-String -Path ai-python\app\schemas\voice.py -Pattern 'faster-whisper|sensevoice'
```

- 若 `asr.py` 的本地通道返回 `provider="sensevoice_local"`、且 `.env` 或 `.env.example` 未出现 faster-whisper 配置
  → 把 README L23 改为：
  ```markdown
  | 本地兜底 ASR | SenseVoice-Small 独立服务 | 由 `ASR_PROVIDER=local` + `ASR_LOCAL_BASE_URL` 启用，`ASR_FALLBACK_ENABLED` 控制自动降级 | — |
  ```
- 若两侧都有真实依据（实现了两套）→ **不改**，在报告里列为「口径待主控裁决」，并贴两条原始命中。
- **禁止**为了"看起来一致"去改 `ai-python`（本卡零源码）。

### 5. Q-9 关闭登记（**不许跑 cargo build**）

```powershell
Get-Content desktop\src-tauri\gen\schemas\capabilities.json
Get-Content desktop\src-tauri\capabilities\default.json
# 期望：两处的 windows 都是 ["main","pet"]，description 都是 "Verbot desktop windows (main + pet)"
```

在报告里写一行：「Q-9 关闭：生成物已与源文件一致（贴两段原文），无需重建」。

`desktop/README.md` 的「构建/真机验收尚未通过」这句：**只有**你本人跑出 `cargo build` 成功输出
（或拿到 PET-8/9/11 的验收结论）才允许改；否则原样保留并在报告写「仍保持未通过声明」。

### 6. `.run/` 清理（**三分法，不许一把 `Remove-Item *`**）

**A 类 · 必删（无引用、纯临时产物，先 `Get-ChildItem` 列一遍再删）**

```powershell
# 先干跑（只列出，不删）
Get-ChildItem .run -File | Where-Object {
  $_.Name -like 'breeze_*' -or $_.Name -like 'verbot_*.mp3' -or
  $_.Name -in @('_tmp.pcm','_tmp.wav','rustup-init.exe')
} | Select-Object Name,Length,LastWriteTime
```

确认列表无误后再删；`rustup-init.exe` 若已安装过 Rust 工具链则删，否则保留并写进报告。

**B 类 · 保留（被其他卡或运维使用）**

| 文件 | 为什么保留 |
|---|---|
| `petwin.ps1` | PET-11 的窗口取证工具，**运行中** |
| `cdp-eval.ps1` | CDP 求值工具，多卡复用 |
| `*.pid`（ai/java/web） | 收尾杀进程依据，**等你确认进程已退出后**才可删 |
| `pet1-baseline.txt` | PET-11 的基线对照 |
| `p4c_asr_local_check.py` / `tts_http_check.py` | 联调探针，PET-12 可能复用 |
| `tts_stub.js` | 名带 stub，但是**历史探针**（不是运行期 mock）；登记后保留 |

**C 类 · 安全处置：`.run/cdp-token.txt`**

```powershell
# 只看长度与前 12 字符，不要整段回显（明文 JWT 进日志 = 二次泄露）
$t = Get-Content .run\cdp-token.txt -Raw
"len=$($t.Trim().Length) head=$($t.Trim().Substring(0,[Math]::Min(12,$t.Trim().Length)))…"
```

处置：**删除该文件**，并在报告写「已删除，未回显内容」。
若后续仍需 CDP 调试，改为**每次现取**（登录后从 DevTools 复制），不落盘。
**禁止**把它移进 `doc/` 或任何会被提交的目录。

删完核对：

```powershell
Get-ChildItem .run -File | Measure-Object | Select-Object Count
git status --porcelain .run
# .run 若未被 git 跟踪 → git status 无输出属正常；若被跟踪，需在报告登记「删除的每个文件」而不是提交删除
```

### 7. 静止核对（本卡最重要的自证）

```powershell
git status --porcelain
# 期望：只有 README.md、doc/文档索引与效力等级.md、desktop/README.md、doc/电子规划/p4/report/PET-13-报告.md
# 若出现 frontend/**、desktop/src-tauri/src/**、ai-python/**、contracts/** → 立即回滚，说明越界
```

## 验收（贴原始输出）

| # | 项 | 通过标准 |
|---|---|---|
| V-1 | 计数取证 | `cards` / `report` 两个 Count 原始输出已贴，且索引里写的数字与之一致 |
| V-2 | README L5 | 已改；`Select-String -Path README.md -Pattern 'P0 阶段'` → **0 命中** |
| V-3 | 索引 L92 | 已改；`Select-String -Path 'doc\文档索引与效力等级.md' -Pattern 'PET-1~PET-5'` → **0 命中** |
| V-4 | 索引新增两行 | `report/**` 与 `悬浮助手-派发说明.md` 两行存在，贴 grep |
| V-5 | ASR 口径 | 三条 grep 原文已贴，且给出「改 / 不改」的结论 |
| V-6 | Q-9 | 两段 `Get-Content` 原文已贴，写明「无需重建」 |
| V-7 | `.run` | 删除清单（逐文件名）+ 保留清单 + `cdp-token.txt` 处置说明 |
| V-8 | 静止 | `git status --porcelain` 输出只含上述 4 个路径 |

## 上报（停手，不要自作主张）

1. **确认本卡零源码改动**：贴 `git status --porcelain`，若有多余路径必须说明并回滚；
2. 报告份数 / 卡数与索引的最终取值（以实测为准）；
3. `README.md` L23 的判决（改 / 不改），不改则贴冲突的两条原文；
4. `desktop/README.md` 的构建状态**是否被你改动**（默认不动）；
5. `.run` 里**没删但看起来像临时文件**的项，逐条写「为什么不删」；
6. 遗留上报：`gen/schemas/desktop-schema.json` 与 `acl-manifests.json` 是否也需要随 `capabilities` 同步——
   **本卡只核实不修改**，交主控决定。