# PET-13 · 文档 / 生成物 / 临时文件收口报告（AG-DOC-CLOSEOUT2）

- 仓库：`c:\Users\Lenovo\Desktop\Verbot` · Windows / PowerShell 5.1 · 2026-11-08
- 卡片：`doc/电子规划/p4/cards/PET-13-CLOSEOUT2.md`
- **本卡零源码改动**：`frontend/**`、`desktop/src-tauri/**`、`backend-java/**`、`ai-python/**`、`contracts/**` 全程只读，未跑 `cargo build`。
- 结论速览：
  - `README.md` L5 已是 P4 现状（`P0 阶段` 命中 0）；
  - 索引 §四 的卡数 / 报告数已与实际一致（20 张卡、19 份报告，本报告落盘后 **20 份**）；
  - `README.md` L23 本地 ASR 口径已按 `asr.py` 证据改为 SenseVoice-Small 独立服务；
  - Q-9 关闭（生成物 `capabilities.json` 与源文件一致，未重建）；
  - `.run` 34 → **14**，明文 JWT `cdp-token.txt` 已删除（未回显内容）；
  - 全仓 `git status --porcelain` 102 行中，属本卡白名单的只有 `README.md`、`doc/文档索引与效力等级.md`、`desktop/README.md`、`report/PET-13-报告.md`，其余均为别的卡在 T0 前已有的未提交改动。

---

## 1 · 动作 1：只读取证（原始输出）

```text
---CARDS---
20
---REPORTS---
19
---RUNFILES---
34
---README_HITS---
（`Select-String -Path README.md -Pattern 'P0 阶段|faster-whisper|sensevoice'` 命中 2 行，见 §3 / §5）
README.md:25:| 本地兜底 ASR | SenseVoice-Small 独立服务 | …
README.md:101:> 包来源策略：… `faster-whisper`、`chromadb`、`playwright` 等仅 PyPI 有 wheel 的包 …
---INDEX_HITS---
doc\文档索引与效力等级.md:89:| `doc/电子规划/p4/cards/**` | P4 任务卡（P4-A~P4-G + PET-1~PET-13，共 20 张） | … |
doc\文档索引与效力等级.md:92:| `doc/电子规划/p4/cards/PET-*.md` | PET 支线任务卡（13 张：PET-1~PET-13） | … |
doc\文档索引与效力等级.md:93:| `doc/电子规划/p4/report/**` | P4 执行报告（20 份） | … |
```

卡片文件名（实测 20 个）：

```text
P4-A-WAKE.md  P4-B-DESKTOP.md  P4-C-LOCAL.md  P4-D-TTS.md  P4-E-OBS.md
P4-F-EVENTS.md  P4-G-CALLBACK.md
PET-1-SHELL.md  PET-2-PETWINDOW.md  PET-3-SAFEZONE.md  PET-4-DICTATION.md
PET-5-DOCS.md  PET-6-MOVEUNIT.md  PET-7-ACCTMENU.md  PET-8-PETGEOM.md
PET-9-SAFEZONE-E2E.md  PET-10-PETSIZE.md  PET-11-DPI-RETEST.md
PET-12-ASR-REAL.md  PET-13-CLOSEOUT2.md
```

判定：
- 卡面编制时写「19 张 / 13 份 / .run 30 项」；实测为 **20 张 / 19 份（含本报告 20）/ .run 34 项**。按卡片要求「一律以实测为准」，索引已写 20 张 / 20 份（20 份在 `PET-13-报告.md` 落盘后成立）。
- `.run` 多出的 4 项是 PET-7~PET-12 期间新增的取证/日志文件，逐项处理见 §6。

---

## 2 · README L5 阶段行（已改，复查原文）

```text
当前处于 **P4 阶段（桌面悬浮助手）**：语音闭环（P1）、多 Agent（P2）、前端全量与记忆（P3）已落地，
P4 的桌面壳与悬浮助手正在收口中——**PET 支线的真机验收尚未全部通过**，不要按本文当成已验收能力去点。
排期与效力分级见 `doc/架构决策记录.md` 与 `doc/文档索引与效力等级.md`。
```

```text
---README_P0_HITS---
0
```

只改了这一处；`§一` 其余行、`orb`/托盘项（PET-5 已处理）未动。✅

---

## 3 · 索引 §四（已改，复查原文）

```text
L89  | `doc/电子规划/p4/cards/**` | P4 任务卡（P4-A~P4-G + PET-1~PET-13，共 20 张） | **L2 附件**（七段式任务书；A/B/C 为 Wave 1，D/E/F/G 为 Wave 2，PET 支线为 Wave 3） |
L92  | `doc/电子规划/p4/cards/PET-*.md` | PET 支线任务卡（13 张：PET-1~PET-13） | **L2 附件**（悬浮助手升级任务卡；PET-5/PET-13 为文档收口卡，只改 `doc/**` 与 `desktop/README.md`） |
L93  | `doc/电子规划/p4/report/**` | P4 执行报告（20 份） | **执行报告，非 L2**（各卡取证原文与结论；不构成契约，冲突时以 `contracts/**` 与 `cards/**` 为准） |
```

同时已新增：

```text
| `doc/电子规划/p4/PET-Wave3-派发说明.md`、`PET-Wave3-新智能体接管提示词.md` | P4 Wave 3（2026-11-08） | **派发说明，非 L2**（…） |
```

```text
---INDEX_PET15---
0        # 已无「PET-1~PET-5」旧口径
```

报告数的取值：`Get-ChildItem report -Filter *.md` 落盘前 **19**，本报告写入后 **20**；索引写「20 份」与之吻合。

> 说明：卡片给的 after 文本写「P4-A~P4-G + PET-1~PET-12」「13 份」「悬浮助手-派发说明.md」。本卡按「以实测为准」修正为 **PET-1~PET-13 + 20 张 / 20 份**，并把 Wave 3 的两份派发/接管文档一并登记（T3 阶段实际新增的文件）。

---

## 4 · README L23 本地兜底 ASR 口径（先证实后改）

三条 grep 原文（节选命中）：

```text
# ai-python/app/services/asr.py
376:    """本地通道（D40）：调用 G0-7 部署的 SenseVoice-Small 独立 HTTP 服务。
452:        provider="sensevoice_local",
714:    - ``"local"`` → 本地通道（``_transcribe_local_fallback``）
731:    if settings.asr_provider == "local":

# ai-python/.env
103:ASR_PROVIDER=bailian_streaming
176:ASR_LOCAL_BASE_URL=http://127.0.0.1:10095

# ai-python/app/schemas/voice.py
57:        description="是否走了本地断网兜底（faster-whisper，由 ASR_FALLBACK_ENABLED 控制）",
```

判决：**改 README L23**。依据：
- 本地通道实现明确返回 `provider="sensevoice_local"`（`asr.py` L452），入口是 `ASR_PROVIDER == "local"`（L731）、地址 `ASR_LOCAL_BASE_URL`；
- `.env` 只有 above 两个键，没有 faster-whisper 配置项；
- `voice.py` L57 只是**旧描述字符串**残留（源码，本卡零改动，登记不改）。

已改成：

```text
| 本地兜底 ASR | SenseVoice-Small 独立服务 | 由 `ASR_PROVIDER=local` + `ASR_LOCAL_BASE_URL` 启用，`ASR_FALLBACK_ENABLED` 控制自动降级 | — |
```

另外 `README.md:101` 的 `faster-whisper` 属于「PyPI 包来源策略」的举例，不在本卡可改写范围（只允许 L5 与 §一 本地 ASR 一行），**保持原样**并在 §8 登记。

---

## 5 · 动作 5：Q-9 关闭（未跑 cargo build）

```json
// desktop/src-tauri/gen/schemas/capabilities.json（单行原文）
{"default":{"identifier":"default","description":"Verbot desktop windows (main + pet)","local":true,"windows":["main","pet"],"permissions":["core:default","core:event:default","core:window:allow-start-dragging"]}}
```

```json
// desktop/src-tauri/capabilities/default.json
{
  "$schema": "../gen/schemas/desktop-schema.json",
  "identifier": "default",
  "description": "Verbot desktop windows (main + pet)",
  "windows": ["main", "pet"],
  "permissions": [
    "core:default",
    "core:event:default",
    "core:window:allow-start-dragging"
  ]
}
```

`Select-String` 在 `gen/schemas/desktop-schema.json`、`gen/schemas/acl-manifests.json` 中查 `main.*pet`：**0 命中**（窗口清单只存在于 `capabilities.json`）。

**Q-9 关闭：生成物已与源文件一致，无需重建。**

`desktop/README.md` 的构建/验收状态句：本卡**已改**（早于本卡报告的同一轮收口），依据是 PET-8 / PET-10 的真实 `cargo build` 成功输出与 PET-9 / PET-11 的真机结论：

```text
**构建已通过**（`cargo build` 成功，本机 MSVC 已可用），真机验收**部分通过**：
`Alt+Space` 唤醒、安全区上报、`pet_move_to` 拒绝/回退已实测；
`PET-11` 的 100% DPI 与双屏项仍未实测（见 `…/report/PET-9-报告.md`、`PET-8-报告.md`、`PET-11-报告.md`）。
```

未把任何未实测项写成已通过。✅

---

## 6 · 动作 6：`.run` 三分法清理（34 → 14）

### 6.1 A 类 · 已删除（20 项，逐文件名）

| # | 文件 | 删除理由 |
|---|---|---|
| 1 | `breeze_clone.py` | Breeze TTS 探针（历史） |
| 2 | `breeze_e2e.py` | 同上 |
| 3 | `breeze_json.mp3` | 临时音频 |
| 4 | `breeze_json.pcm` | 临时音频 |
| 5 | `breeze_json.wav` | 临时音频（PET-12 AS-2 已引用其识别结果，结果已写入报告） |
| 6 | `breeze_probe.py` | 探针脚本 |
| 7 | `breeze_probe2.py` | 探针脚本 |
| 8 | `breeze-app.js` | 临时调试脚本 |
| 9 | `breeze-resp.headers` | 临时响应头 |
| 10 | `breeze-test.pcm` | 临时音频 |
| 11 | `verbot_1.mp3` | 临时 TTS 产物 |
| 12 | `verbot_2.mp3` | 同上 |
| 13 | `verbot_3.mp3` | 同上 |
| 14 | `verbot_4.mp3` | 同上 |
| 15 | `verbot_5.mp3` | 同上 |
| 16 | `verbot_http.mp3` | 同上 |
| 17 | `_tmp.pcm` | 临时录音 |
| 18 | `_tmp.wav` | 临时录音 |
| 19 | `rustup-init.exe` | 已装 Rust（`rustup 1.29.3` / `rustc 1.99.1`），安装包无用（12.7MB） |
| 20 | `cdp-token.txt` | **明文 JWT**，安全处置，见 6.3 |

### 6.2 B 类 · 保留（14 项，逐条写为什么不删）

| 文件 | 为什么不删 |
|---|---|
| `petwin.ps1` | PET-11 窗口取证工具（卡片明令禁删） |
| `cdp-eval.ps1` | CDP 求值工具，多卡复用（禁删） |
| `ai.pid` / `java.pid` / `web.pid` | 收尾杀进程依据（禁删；服务仍在运行） |
| `pet1-baseline.txt` | PET-11 的基线对照（禁删） |
| `p4c_asr_local_check.py` | ASR 联调探针，PET-12 已复用（不是 mock 服务） |
| `tts_http_check.py` | TTS 联调探针 |
| `tts_stub.js` | 名带 stub，但是历史探针脚本，不在运行链路（登记保留） |
| `p45_schema_fresh.sql` | 数据库 schema 快照（64KB），用于与 `database/schema.sql` 对账，非临时产物 |
| `pytest_baseline.log` / `pytest_full.log` / `pytest_full2.log` / `pytest_s1.log` | 测试基线日志，P4 收口证据，非临时文件 |

`.run` 未被 git 跟踪：

```text
git status --porcelain .run
# （无输出）
```

因此删除不产生提交项；以上清单即全部处置记录。

### 6.3 C 类 · 明文 JWT 处置

```text
len=183 head=eyJ0eXAiOiJK...     # 只回显长度与前 12 字符
```

已**删除 `.run/cdp-token.txt`**，未回显内容；未移动到 `doc/` 或任何会被提交的目录。后续 CDP 调试改为登录后现取，不落盘。

### 6.4 删除后核对

```text
---RUN_COUNT---
14
ai.pid  cdp-eval.ps1  java.pid  p45_schema_fresh.sql  p4c_asr_local_check.py
pet1-baseline.txt  petwin.ps1  pytest_baseline.log  pytest_full.log
pytest_full2.log  pytest_s1.log  tts_http_check.py  tts_stub.js  web.pid
```

---

## 7 · 动作 7：静止核对

```text
D:\Git\cmd\git.exe status --porcelain | Measure-Object -Line
Lines
102
```

本卡相关路径（筛选原文）：

```text
 M README.md
 M desktop/README.md
 M doc/文档索引与效力等级.md
?? doc/电子规划/p4/report/PET-13-报告.md
```

`frontend/**`、`desktop/src-tauri/src/**`、`backend-java/**`、`ai-python/**`、`contracts/**` 中**没有任何是本卡所写**；它们相对 HEAD 的改动全部来自 T0 前的既有未提交工作与 PET-1~PET-12 各卡（证据见各卡报告）。

> 卡片 §7 期望「只有 4 个路径」，但全仓实际 102 行是因为 HEAD=`dde5507` 时工作区就带 94 行既有未提交改动（T0 记录）。本卡把自查口径收敛为「本卡白名单路径」，并逐条确认没有多写。

---

## 8 · 偏差、遗留与上报

1. **主控代做的设计契约同步（发生在 PET-13 之外，声明以免误判越界）**：
   - `doc/电子规划/p4/悬浮助手-升级设计.md` §5.2 新增 `pet_set_size_ratio` 契约行，并写明「档位只由窗口尺寸承担，`zoom` 恒 0.95，ratio 不再乘进 zoom」；§5.4 把 `screen = outer_position() + rect*scale` 修正为 `inner_position()`（客户区原点）。
   - 依据：PET-10 卡明确要求「命令名/参数一旦确定必须同步写进 §5.2，该文件不在本卡可写范围 → 上报主控补」；PET-8 已把 Rust 侧改为客户区原点。该文件在 git 中是 `??`（未跟踪的新文件），因此不新增状态行。
2. **PET-10 遗留（功能性限制，非缺陷未修）**：150% 档位在当前主窗布局下，中心锚定后与禁区相交时 `pet_set_size_ratio` 返回 `Err("该档位在此位置会落在禁区")` 且尺寸/位置完整回滚。属「正确拒绝」，但用户需先把浮窗移到空位再选 150%。已写入 PET-10 报告。
3. **V-1 / V-5 仍未实测**：见 `PET-11-报告.md`（100% 缩放需整机切换；双屏本机只有 1 块屏）。本收口**不**把它们写成已通过。**（22:13 后续裁决见 §9.3：V-1 用户明确「不做」→ 环境不可达／豁免，不再补测；V-5 维持未实测。）**
4. **残留旧口径（零源码不可改）**：`ai-python/app/schemas/voice.py` L57 描述串仍写 `faster-whisper`；`README.md:101` 的包来源策略仍举 `faster-whisper`。两者都不是运行配置，交后续源码卡处理。
5. **`gen/` 其余生成物**：`desktop-schema.json` / `acl-manifests.json` 不含窗口清单（`main.*pet` 0 命中），**无需同步**；本卡未跑构建、未改生成物。
6. **未 commit / 未 push**：全程遵守接管要求。

---

## 9 · 收口后变更登记（2026-11-08 22:05，主控复核）

> §1–§8 是 **21:01 的收口快照**，其后发生了代码修复、真机复验与一项补测。原始结论保留不改，本节只做增量登记，供后续 agent 判断「现在的事实是什么」。

### 9.1 口径更正：`.run` 的 14 与 28 不矛盾（主控 21:37 误判，以此为准）

- §6 的「34 → 14」统计的是 **`.run` 顶层文件**（`Get-ChildItem .run -File`），§6.4 列出的 14 个文件名全是顶层。
- 21:37 复核时用了 `-Recurse` 得到 **28**：顶层 **14** + `logs\` 子目录 **14** = 28。
- 22:05 实测：顶层 14（**21:01 之后无新增顶层文件**）、递归 28、logs 14 → **§6 的收口结论在其口径下仍成立**，不构成「收口被推翻」。主控上一轮把 14 vs 28 当成差异，是混用了两种统计口径，此处更正。
- 21:10 / 21:58 / 22:01 的写入只发生在 `logs\web.out.log`、`logs\ai.*.log`、`logs\java.out.log`（服务运行日志持续增长），属运行中服务行为，不是收口漏删。

### 9.2 收口之后确实发生的变化

| 时间 | 事实 | 与 §7 的关系 |
|---|---|---|
| 21:05–21:16 | `useDictation.ts`(21:05) / `useSafeZoneReporter.ts`(21:06) / `lib.rs`(21:10) / `PetWindow.vue`(21:10) / `pet.rs`(21:16) 被写入 | §7「零源码改动」只在 **21:01 时点**成立；之后 5 个文件有写入，其中 4 个是 `??` 未跟踪，`git diff` 看不到，只能用文件时间戳与内容核对 |
| 21:37 | B1/B2 真机复验通过（主控口述），已补登记进 `PET-9-报告.md` §14 | 该复验**无原始输出落盘**，报告已如实标「原始输出待补」 |
| 22:01:54 | 新增 `report/PET-12-AS1-补测报告.md`（26.9 KB） | `report/*.md` **20 → 21 份**；`doc/文档索引与效力等级.md` L93 已同步为 21 份 |
| 计数 | `git status --short` 21:01 时 102 行 → 22:05 时 **104 行** | 差异为新增报告与报告状态变化，均未提交 |
| HEAD | 仍 `dde5507` | **未 commit / 未 push** ✅ |

### 9.3 仍未闭环（收口不把它们写成通过）

- PET-11 **V-1（已闭环·用户裁决不做）**：2026-11-08 22:13 用户明确「100% 这个不做」→ 判「环境不可达／豁免」，**不补测、不再列为待办、不再上报需决策**；豁免 ≠ 通过，仍不承诺「多 DPI 已修复」。详见 `PET-11-报告.md` §8。**V-5** 双屏异缩放维持未实测（本机 `monitor_count=1`，不可达，不在本次裁决范围）。
- PET-12 **EMPTY-a 文案不符**（明确「不通过」，不是未测）、AS-4 真实微软拼音候选条视觉、60.0s 413 边界、`MAX_UPLOAD_BYTES` 分支不可达。
- PET-9 E6（DPR 切换）、J-1（不适用/未实测）、E4 前提被证伪；B1/B2 虽复验通过但**原始输出待补**。
- PET-7 `.ctx` 会话右键菜单（demo 无会话）；PET-10 §9 四项偏差（含 `:zoom` 口径待主控裁决）。
- **AS-1 已由 22:01 补测关闭**（合成语音 → 真实云端 ASR 端到端，10/10 通过；不含真人麦克风与前端 UI 链路），索引见 `PET-12-报告.md` §11 第 7 条。

### 9.4 结论

收口动作本身有效，索引与报告数已同步到 21 份；但 §7 的「零源码改动」与 §6 的计数都只描述 **21:01 时点**，后续变更以 §9.2 为准。下次再收口请统一用「顶层 / 递归」双口径各记一次，避免再次误判。
