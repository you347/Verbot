# A5 实用性与流畅性审计报告（2026-11-27）

> 审计员：A5（实用性与流畅性）· 续跑分身整理
> 证据根目录：`C:\Users\Lenovo\Desktop\Verbot\.run\audit-2026-11-27\A5\`
> 纪律：只读项目代码；动态写操作仅落在上述 `.run` 目录；未重跑任何 LLM 任务（沿用原 A5 已产出的 3 个真任务记录）。

## 0. 本报告的证据来源与口径

- 原 A5 已完成：浏览器实测（Playwright + 本机 Chrome）、登录/WS 探测、3 个真任务（simple / complex / ambiguous）、任务详情/刷新/会话恢复检查、10 张截图。
  本轮续跑**不重做实测**，只回收 `.run/audit-2026-11-27/A5/` 下的 JSON、脚本与截图，并做轻量只读源码/文档核对。
- 已读取的原始证据：
  - `run-simple.json`、`run-complex.json`、`run-ambiguous.json`
  - `browser_report.json`、`login.json`、`skills_check.json`
  - `detail_check.json`、`reload_check.json`、`session_check.json`
  - `probe.py`、`runner.py`、`watch.py`、`browser_check.py`、`detail_check.py`、`reload_check.py`、`session_check.py`、`ws_check.py`、`ambig.py`
  - `shots/01-entry.png` ~ `shots/10-outputs.png`（逐张人工查看）
- 标注约定：**[实测]** = 有 JSON/截图/HTTP 记录；**[源码核对]** = 只读代码确认；**[文档对照]** = 仅引用文档，非实测；**[未实测]** = 明确未覆盖。

## 1. 场景实测记录

### 1.1 冷启动与首屏 [实测]

| 检查点 | 观察 | 证据 |
|---|---|---|
| 根路径 | 未登录访问 `/` 正确重定向到 `/login?redirect=/dashboard`，登录页完整渲染（账号密码/手机/邮箱三种方式） | `browser_report.json` steps[0]、`shots/01-entry.png` |
| 登录 | demo 账号登录成功并落到 `/dashboard`；token 有效期 7200s；凭据不入报告 | `login.json`、`shots/02-dashboard.png` |
| 工作台首屏 | 侧栏 30 个历史会话；工作区/执行 Agent/命令模式（计划优先/自主完成）/工作区路径均可选；底栏 `API 192ms`、`实时通道 已连接`、`执行中 2` | `shots/02-dashboard.png`、`browser_report.json` dashboard_text |
| 控制台 | 0 个 pageerror；8 条 warning（6 条 Element Plus `el-radio label→value` 弃用告警；2 条 `[safe-zone] 选择器 ".composer" 未命中`）；3 条导航期 `ERR_ABORTED`（sessions/skills/tasks） | `browser_report.json` console/pageerrors/failed_requests |
| 帮助页 | 5 步上手引导 + 5 个快捷键 + 6 条 FAQ，排版正常；但首启口径有错（见下） | `shots/03-help.png`、`browser_report.json` help_text |
| 技能中心 | 13 个业务技能，P1/P2 标记、启用态、只读目录；**无 Office 相关技能** | `shots/04-skills.png`、`GET /api/v1/skills`、`skills` 表 13 行 |
| 产出页 | 共 20 个产出，本轮 `simple-summary.md` 已出现（#28，含任务/运行/步骤血缘）；右侧操作列在 1440 宽被裁切，只露出“预” | `shots/10-outputs.png`、`detail_check.json` outputs_text |

**Help / README / 实际环境三方对照（冷启动关键差异）**

| 项 | Help 页写法 | README / 实际 | 影响 |
|---|---|---|---|
| MySQL 端口 | `MySQL(3306)` | README `3307`；`scripts/dev.ps1:29` 也是 3307 | 新用户按 Help 连错库 |
| Redis 端口 | `Redis(6379/8001)` | README `6380 / 8002`；dev.ps1 同 | 同上 |
| Java 启动 | `.\mvnw spring-boot:run` | README `mvn spring-boot:run`；仓库**无** `backend-java/mvnw*` | 按 Help 启动直接报“命令不存在” |
| 实时通道文案 | “显示「实时通道在线」” | 实际 UI 显示“实时通道 已连接” | 校验步骤对不上，用户不知道是否成功 |
| 登录入口 | 未说明 demo 账号/注册验证码来源 | README 全文无 demo 账号或登录步骤 | 服务全起后卡在登录页 |

证据：`frontend/src/views/Help.vue:20,28,36`、`README.md:18-19,81,195`、`scripts/dev.ps1:29`、`ls backend-java/mvnw*` 无文件、`shots/03-help.png` 与 `shots/02-dashboard.png` 对照；`Help.vue` 最后一次提交为 2026-10-31，端口口径自此未更新。

**冷启动结论**：严格照 README 可以启动；照应用内 Help 会踩 2 个硬错误（端口、mvnw），且 Help 不覆盖“怎么登录”。首屏本身流畅、无 JS 崩溃，但侧栏 30 条会话未分组，`执行中 2` 与右栏“尚未选择任务”并存（见 1.6）。

### 1.2 简单任务（plan 模式）[实测]

- 输入：在当前工作区创建 `simple-summary.md`，三条要点各一行，完成后只回复绝对路径。
- 执行链路：`created → dispatched → plan_requested(2 步) → checkpoint_saved(await_confirmation) → 人工确认 → checkpoint_resumed → file_write → verification(mode=write, verified) → artifact_created(#28) → completion_decided → done`。
- 关键耗时（相对 created）：dispatch 0.14s；**首个 LLM 事件 7.20s**（含 837ms 调用，前置约 6.2s 空窗）；plan 7.26s；人工确认 25.98s；工具 28.24s（48ms）；完成 29.54s；总 30s。
- 成本：3 次 LLM 调用（规划 689 in / 70 out；执行 2124/110；收尾 2324/34），合计 5351 tokens；一次工具调用。
- 产出：`C:\Users\Lenovo\Desktop\Verbot\.run\audit-2026-11-27\A5\ws\simple-summary.md`，165 字节，三行内容正确；Java 产出 #28 记录 run `36f580bc` / step 1。
- 体验缺口：
  1. 计划 2 步（写入 + 读取校验），实际只执行 1 步；UI 显示“已完成 1 步”“步骤 1/1”“已收口 1/1 步 · 100%”，计划中的 `file_read` 校验步骤无声消失。内部 `verification_result` 确实做了写后校验，但用户看到的计划与执行不一致。
  2. 会话气泡显示“已完成 30s”，其中约 26s 是等人工确认，真正执行只有 48ms；UI 未拆分等待/执行耗时。
- 证据：`run-simple.json`、`node GET /tasks/10758102666/events` 时间线、`detail_check.json`、`shots/09-task-detail.png`。

### 1.3 复杂任务（goal 模式，Word 交付）[实测]

- 输入：读取 `source-notes.txt`，提炼 3 条结论，生成 `complex-report.docx`（标题 + 三条结论 + 总结），最后汇报路径与结论。
- 实际步骤：`file_read`（2.89s，4ms，488 字符）→ LLM 决定用 `code_exec` 探测 `python-docx/openpyxl/reportlab` 是否可用 → `permission_requested`（4.95s，risk=exec，approval_required）→ **120s 无操作** → `permission_decided(decision=timeout)`（124.99s）→ `tool_call_blocked(approval_denied)`（125.02s）→ `verification_result(failed, blocks_completion=true)` → `completion_decided(completed=false)` → `error`（126.4s）。
- 结果：任务状态 `error`，127.2s，8925 tokens，`retry_count=0`；工作区**没有** `complex-report.docx`；用户收到一条 59 字失败摘要：“⚠️ 存在未闭环的写后校验：code_exec:failed / 补救建议：确认失败步骤后重试；或调整计划 / 新建任务。”
- 根因链（源码核对）：
  1. 执行工具集 = `agent_config.skills ∩ registry`（`orchestrator.py:4734,4752`）；`office_docx_write` 已在 registry 注册（`registry.py:136`，2026-11-24 D1-1 引入），但 Agent 1 的 13 个技能里没有它（`GET /api/v1/agents/1`、DB `skills` 表 13 行），所以 LLM **看不到** Word 工具，只能用 `code_exec` 走 python-docx。
  2. `code_exec` 属高危工具，必须人工许可；许可超时 120s（`orchestrator.py:3000,3123,3128`）后按 deny 处理。
  3. deny 分支把所有拒绝统一写成“用户拒绝执行”（`orchestrator.py:4409,4421,4439,4443`），并把 `ToolMessage` 设为“不要重试同一命令”，模型因此没有改走其它路径，任务直接收尾为 error。
- 通知：本轮通知中心只有计划等待（#58/#63）与简单任务完成（#59）；**复杂任务的许可请求与最终失败都没有通知**（`GET /api/v1/notifications`、complex 事件流无 `notification_sent`）。
- 公平性说明：这是“无人值守 + 高危工具”场景，若浏览器/许可面板在线，用户本可在 5s 时看到请求并批准；本条主要审“工具选择错误 + 超时无降级 + 文案失真 + 无通知”，不是否定许可机制本身。
- 证据：`run-complex.json`、`node GET /tasks/10758102667/events`、DB `tool_permission_requests`（status=`expired`，decision=NULL，decided_by=NULL，expires_at=20:44:04）、`shots/` 无 docx、`ls .run/.../A5/ws`。

### 1.4 模糊任务（plan 模式，澄清/计划确认行为）[实测]

- 输入：“帮我整理一下”。
- 行为：**没有澄清**。2.57s 完成一次规划 LLM 调用（646 in / 69 out），2.63s 发出 3 步计划：`file_search` 全量检索 → `file_read` 读取各文本文件 → `file_write` 写摘要；2.72s 保存 `await_confirmation` checkpoint，2.82s 状态 `waiting_input`，2.87s 发送“任务等待你的确认”通知。
- 确认/停止：A5 未确认，直接停止；`run_ended(cancelled)` 发生在 3.43s，任务实际耗时 3s，停止响应 <1s。
- 体验判断：计划本身合理，但“整理什么、范围多大、输出到哪、要什么格式”全部由模型猜测；系统只在“阻塞槽位缺参”时澄清（`clarify_evaluator.py:526` 只为 blocking 且路由 ASK_USER 的槽位建问题），对目标类歧义不提问。用户此时只有三条路：确认一个猜测的计划、编辑计划、停止。
- 证据：`run-ambiguous.json`、`node GET /tasks/10758102668/events`、`ai-python/app/core/clarify_evaluator.py:526`、`clarify.py:82`（最多 2 轮澄清）。

### 1.5 中断恢复（reload / session / checkpoint / stop）[实测]

| 场景 | 结果 | 证据 |
|---|---|---|
| 计划确认中断 | `checkpoint_saved(interrupted=true, node=await_confirmation)` 后在 25.98s `checkpoint_resumed(resume_kind=plan_confirmation)`，继续执行并成功；LangGraph 挂起/恢复链路可用 | simple 事件流 |
| 会话页刷新 | 10 轮历史在刷新前后内容一致，唯一差异是“已同步 20:45:55”→“20:45:59”；`same_after_reload=false` 是脚本做整串严格比较导致的假阴性，不是历史丢失 | `session_check.json`、`05-session.png`、`06-session-reload.png` |
| 工作台刷新 | 登录态保留（demo），无 404/失败请求，API 105ms→96ms，WS 仍“已连接”；但刷新后回到“新任务”空态，不恢复上次会话/任务 | `reload_check.json`、`07-after-login.png`、`08-after-reload.png` |
| 停止任务 | `waiting_input` 任务 stop 后 <1s 变 `cancelled`，stage=ended，无残留执行 | `run-ambiguous.json`、DB tasks.status |
| 任务详情路由 | 打开 `/dashboard?task=10758102666` 会跳到 `/chat/audit27-A5-simple?task=...`，随后 `GET /api/v1/sessions/audit27-A5-simple/messages?limit=50` 返回 **404**；页面靠 task detail 兜底，历史消息缺失 | 本轮只读复测（真实登录）、`detail_check.json` errors、`GET /api/v1/sessions/.../messages` |

结论：图状态与页面刷新恢复是可靠的；**任务/会话级恢复不完整**——刷新工作台不回到原任务，且非 Java 会话（API 创建的 session_id）的消息接口 404。

### 1.6 响应体验（首事件延迟 / 过程可见性 / 终态）

- **首响应**：创建任务 HTTP 0.11–0.19s，执行指令 HTTP 0.19s；0.2s 内出现占位步骤“任务已下发执行”。
- **首真实进度**：暖机任务 2.57–2.89s 出现首个 LLM/工具事件；本轮第一个计划任务冷启动 7.20s 才出现首个 LLM 事件（约 6.2s 空窗），属冷启动抖动，需更多样本确认。
- **过程可见性（REST 视角）**：复杂任务在 0.2s–124s 期间 `/tasks/{id}` 只有 1 个占位步骤、`tokens_used` 递增、`step_titles=[null]`；真实工具步骤直到结束前才出现在 `steps`。实时进度实际依赖 WS 事件（`tool_call_started@2.89s`、`permission_requested@4.95s`），刷新/断线后 REST 无法还原“正在做什么”。
- **许可等待**：请求在 4.95s 出现，超时在 124.99s；中间 120s 无提醒、无通知，用户离开页面即错过窗口。
- **终态**：简单任务 `done` + 产出 + “任务完成”通知；复杂任务 `error` + 失败摘要但**无通知**；模糊任务 `cancelled` + 无通知。终态字符串本身明确，但“为什么失败/等了多久”只在事件流里。
- 证据：`run-*.json`、三份事件流、`GET /api/v1/notifications`、`shots/09-task-detail.png`。

## 2. 评估维度

### 2.1 任务成功率

| 口径 | 结果 | 说明 |
|---|---|---|
| 严格（3 个真任务） | **1/3 = 33%** | simple=done；complex=error；ambiguous=cancelled（审计员主动停止） |
| 排除主动中止 | **1/2 = 50%** | 复杂任务失败 |
| 有可交付产出 | **1/3 = 33%** | 仅 simple 产出 `simple-summary.md` |
| 计划生成成功率 | 3/3 = 100% | 三个任务都生成了结构合理的计划/工具序列（复杂任务为 ReAct 序列） |
| 工具调用成功率 | 3/5 = 60% | file_read×1、file_write×1 成功；code_exec×1 许可超时；其余为未执行/占位 |

判断：简单闭环可用，**涉及 Office 交付 + 高危工具的任务基本不可用**；失败不是模型不会做，而是工具不可达/许可无人值守。

### 2.2 效率（步数冗余与成本）

| 任务 | 计划步 | 实际执行 | LLM 调用 | tokens | 墙钟 | 冗余点 |
|---|---|---|---|---|---|---|
| simple | 2（写+读校验） | 1（写 48ms） | 3 | 5351 | 30s（26s 等确认） | 计划校验步未执行；一句话任务仍走“规划→执行→收尾”三调用 |
| complex | 无显式计划（goal） | 2（读 4ms + 许可阻塞） | 3 | 8925 | 127s（120s 等许可） | 选错工具（code_exec 而非 office_docx_write）；先探测依赖再生成，探测步被拒后无替代 |
| ambiguous | 3 | 0（人工停止） | 1 | 715 | 3s | 无冗余；计划成本很低 |

- 工具时间占比极低：simple 48ms/30s（0.16%），complex 4ms/127s；绝大多数时间在 LLM 与人工等待。
- 简单任务每产出 1 字节成本约 32 tokens（5351/165），对“写 3 行文件”偏重，但属于计划模式的固有开销。
- 复杂任务的 120s 完全是许可超时；若许可在线，预计 10s 内可完成（file_read 4ms + 一次生成调用）。

### 2.3 过程透明度

**做得好的：**
- 任务详情有 canonical 事件 Trace（simple 20 条、complex 19 条），可展开时间线；步骤卡展示工具名、参数、结果、耗时（如 file_write 48ms、file_read 4ms）。
- 产出有 run/step/source_tool 血缘（#28、run `36f580bc`、step 1）；失败时有红色失败卡与补救建议。
- `verification_result` 会阻断“未闭环”完成（complex `blocks_completion=true`），没有虚假报成功。

**做得差的：**
- 规划阶段状态仍是 `executing` + 占位步骤“任务已下发执行”；首个计划任务 7.2s 内没有任何“正在规划”提示。
- REST 任务详情在复杂任务前 124s 只有占位步骤，真实步骤到收尾才落库；刷新/断线后看不到“正在执行哪个工具”。
- 许可超时被写成“用户拒绝执行”，且无许可/失败通知。
- 简单任务计划 2 步、执行 1 步，UI 归一到“1/1 步 100%”，计划与执行不一致被隐藏。
- 历史会话出现“已完成”与“4 失败 / 43%”同屏，未区分“失败后重试成功”和“最终失败”。

### 2.4 结果可用性

- simple：产出内容与指令完全一致（3 行、165B），绝对路径回复正确；产出页可见、可按任务/运行/步骤追溯；但操作列被裁切，预览/下载需横向滚动。
- complex：无产出；错误摘要可执行（重试/改计划/新建任务），且有“重试任务/改计划”按钮（未实测点击）；对用户而言是“诚实的失败”，不是“假成功”。
- ambiguous：无产出（主动停止）；计划可读、步骤具体，具备可审性。
- 结果呈现层：任务结论区直接显示路径/摘要；产出页文件名与扩展名分列、操作列截断，影响“拿到结果”的最后一步。

### 2.5 抗挫折力

| 能力 | 观察 | 评价 |
|---|---|---|
| 停止 | waiting_input → cancelled <1s | 好 |
| 计划中断恢复 | checkpoint 保存/恢复成功，确认后继续 | 好 |
| 写后校验 | simple verified；complex 失败阻断完成 | 好 |
| 失败后重试/降级 | 许可超时后无降级、无自动重试、retry_count=0，直接 error | 差 |
| 错误文案 | 超时被标“用户拒绝”，误导 | 差 |
| 失败通知 | 复杂任务失败无通知 | 差 |
| 历史多步受挫 | 2026-11-23 会话 7 步中 4 次 delegate 参数错误后仍完成（3 成功/4 失败，最终 done） | 好（但有修复时效 caveat，见 A5-11） |

### 2.6 综合评分（0–10，按基线第九节口径）

**6 / 10（勉强及格）**。理由（≥2 条证据）：
1. 简单任务端到端闭环、产出正确、血缘完整（`simple-summary.md` 165B + output #28 + run/step）。
2. 复杂交付任务 0 产出且 127s 失败（许可超时 + Office 工具不可达），成功率 1/3。
3. 过程透明度“底层很好、表层不够”：事件 Trace 完整，但规划态、许可等待、计划/执行差异在 UI 不可见。
4. 冷启动 Help 有两处硬错误，且无登录指引，新用户自助成本高。

分项：任务成功率 4、效率 5、过程透明度 6、结果可用性 6、抗挫折力 6。

## 3. 问题清单（findings A5-01 起）

> 格式：现象 → 根因猜测 → 严重度；后附 claim / evidence / suggestion。
> 约定：`【实测】` 有本轮 JSON/DB/事件/截图；`【源码】` 只读代码确认；`【推断】` 未直接验证。

### A5-01（高）Office 工具链已实现，但没有任何 Agent 能调用

**现象**：要求生成 Word 的复杂任务，模型去调 `code_exec` 探测 python-docx，而不是用现成的 `office_docx_write`；任务最终 0 产出。
**根因猜测**：执行工具集是 `agent_config.skills ∩ registry`；Office 工具 2026-11-24 才加入 registry，但 `skills` 表/`agent_skills`/Agent 详情仍是旧的 13 项，没有 `office_*`，模型 schema 里根本不存在该工具。Skills 页面也只读展示这 13 项，用户无法发现 Office 能力。
**claim**：Verbot 宣称/实现的 Office 能力对 Agent 不可达，属于“有代码、无入口”。
**evidence**：
- `ai-python/app/tools/registry.py:135-185`（office_docx_write / office_xlsx_write / office_read）；提交 `e2d1ab8 2026-11-24 feat(ag): D1-1 Office 工具链`。
- `ai-python/app/core/orchestrator.py:4734,4752`（工具集 = `agent_config.skills` 与 registry 的交集）。
- `GET /api/v1/agents/1`：skills 13 项，无 office_*；DB `skills` 表 13 行，无 office_*；`shots/04-skills.png` 同。
- `run-complex.json`：第 2 步为 `code_exec`（python 探测），无任何 office 工具调用。
**suggestion**：把 `office_*` 写入 seed/migration + `agent_skills`，或对具备工作区写权限的 Agent 自动注入；在系统提示/规划提示中加入“生成 docx/xlsx 优先用 office_*，不要用 code_exec”；Skills 页面同时展示执行层工具或提供“Agent 已绑定工具”视图。

### A5-02（高）许可超时被写成“用户拒绝”，且失败后无降级/无自动重试

**现象**：复杂任务 4.95s 弹出 `code_exec` 许可请求，无人操作 120s 后任务报错；步骤描述与工具结果都写“code_exec 被用户拒绝 / 用户拒绝执行”，但实际上没有任何用户做拒绝动作（DB：status=expired，decision=NULL，decided_by=NULL）。
**根因猜测**：`_request_tool_permission` 超时返回 `deny`（`orchestrator.py:3123-3129`），调用方只区分 allow/deny，所有 deny 分支硬编码“用户拒绝”文案（`4409,4421,4439,4443`），并给模型“不要重试同一命令”的提示，模型因此没有改走 Office/纯文本等替代路径。
**claim**：超时语义丢失 + 无降级策略，把一个“可恢复的等待”变成“不可恢复的失败”，并误导用户以为是自己拒绝的。
**evidence**：
- complex 事件：`permission_requested@4.95s` → `permission_decided{decision:timeout, reason:timeout}@124.99s` → `tool_call_blocked{approval_denied}@125.02s` → `verification_result{failed, blocks_completion:true}` → `error@126.4s`。
- DB `tool_permission_requests`：`status=expired, decision=NULL, decided_by=NULL, expires_at=20:44:04`。
- `run-complex.json` steps[1]：`description="code_exec 被用户拒绝"`、`output_result="用户拒绝执行"`。
- `orchestrator.py:3128-3129,4396-4443`。
**suggestion**：许可结果区分 `allow_once / allow_task / deny / timeout / no_approver / cancelled`；超时文案改为“等待审批超时”，并给模型/用户提供替代路径（改用 office_docx_write、仅输出 Markdown、或一键重试并保持许可面板）；无人值守场景可在任务创建时选择 `auto-deny-with-fallback` 策略。

### A5-03（中）许可请求与失败终态都没有通知

**现象**：计划等待有通知（#58/#63），但复杂任务的许可请求（5s）和最终失败（126s）在通知中心没有任何记录；用户不盯着任务页就会错过 120s 窗口，失败也不知道。
**根因猜测**：`notification_sent` 只在 `waiting_input(plan)` 与 `task_done` 路径发出；`permission_requested` 只走 WS 事件 + tool_permissions 表，失败收尾也没有 error 通知分支。
**claim**：高危许可与失败缺少“拉回用户”的通道，和人机协同的产品定位不匹配。
**evidence**：complex 事件流无 `notification_sent`；`GET /api/v1/notifications` 最新 3 条为 #63（ambiguous 计划）、#59（simple 完成）、#58（simple 计划），无 10758102667；simple 成功有 #59。
**suggestion**：许可请求发高优通知（含任务标题/工具/剩余时间/跳转按钮）；error/cancelled 终态发失败通知；支持桌面通知/托盘红点，而不只是应用内列表。

### A5-04（中）计划与执行不一致，UI 用“已执行步数”归一到 100% 掩盖差异

**现象**：simple 计划 2 步（写文件 + 读取校验），实际只执行 1 步；任务页显示“已完成 1 步 / 步骤 1/1 / 已收口 1/1 步 · 100%”，计划里的第 2 步消失且无“跳过/已由写后校验替代”的说明。
**根因猜测**：计划确认后的执行是 ReAct 工具循环，`plan_steps` 只作为上下文建议，不参与逐步执行/对账；UI 的步骤统计只基于 `task_steps`（工具调用），没有把 `plan_steps` 作为分母。
**claim**：用户批准的“计划”不是执行契约；界面让人以为 2 步都做了，实际是 1 步 + 内部写后校验。
**evidence**：`run-simple.json` final.plan_steps 2 条；`detail_check.json` 仅 1 条 `file_write`；`shots/09-task-detail.png`“步骤 1/1”“已完成 1 步”；simple 事件 `verification_result{mode:write,status:verified}`。
**suggestion**：计划卡与执行卡分栏对账（每步：已执行/已跳过/由内置校验替代/偏离计划）；百分比以计划步数为分母；若执行偏离计划，在结论区显式说明。

### A5-05（中）规划态不可见，REST 任务详情的过程数据严重滞后

**现象**：plan 模式下 0–7.2s 任务状态是 `executing`，只有占位步骤“任务已下发执行”，没有“正在规划”；复杂任务 0.2–124s 的 `/tasks/{id}` 始终只有 1 个占位步骤，`tokens_used` 在涨但看不到正在跑 `file_read` 或等许可，真实步骤到收尾才出现。
**根因猜测**：LangGraph 只在工具完成后回写 `task_steps`（或收尾时整体替换），规划节点没有独立状态；`task_stages` 只有 working/person 粗粒度，缺少 planning/awaiting_permission。
**claim**：实时过程依赖 WS 事件，REST/刷新/重连用户看不到“现在在做什么”，长任务尤其明显。
**evidence**：`run-simple.json` events 0.2–6.4s 均 `executing / n_steps=1 / step_titles=[null] / tokens=0`；simple 事件首个 LLM 事件在 7.20s；`run-complex.json` 0.2–124s `n_steps=1`，而事件流 `tool_call_started@2.89s`、`permission_requested@4.95s`。
**suggestion**：任务详情增加 `phase`（queued/planning/awaiting_plan/executing/awaiting_permission/verifying/finalizing）与 `current_tool/current_step/elapsed`；`tool_call_started` 时即落库 step（status=running），完成后更新；任务页显示分阶段耗时。

### A5-06（中）模糊请求不澄清，直接产出猜测性计划

**现象**：“帮我整理一下”在 2.63s 内直接给出 3 步计划（检索全部文件、读取全部文本、写摘要），没有询问整理对象/范围/输出格式/落盘位置。
**根因猜测**：澄清评估器只处理“blocking 且路由 ASK_USER 的槽位”，对目标级歧义（what/scope/format）没有槽位模型；plan 模式把“出计划”当作默认兜底。
**claim**：系统具备澄清卡能力，但对最常见的“目标不清”不触发，用户只能确认猜测、编辑或停止。
**evidence**：`run-ambiguous.json`（无 clarify 字段、plan_steps 3 条、checkpoint await_confirmation）；`clarify_evaluator.py:526`（只为 blocking + ASK_USER 建问题）；`clarify.py:82`（MAX_CLARIFY_ROUNDS=2）。
**suggestion**：在规划前增加目标槽位（对象/范围/格式/交付路径/时间），缺 2 个以上即澄清；或在计划卡顶部列“我假设了……”，一键修改；对“整理/优化/处理一下”这类空动词设专门规则。

### A5-07（中）Help 首启指引有硬错误，且完全没有登录指引

**现象**：按应用内 Help 启动会连错 MySQL/Redis 端口、执行不存在的 `mvnw`；Help 与 README 都不说明 demo 账号或注册验证码从哪来。
**根因猜测**：Help.vue 文案自 2026-10-31 未更新，端口与启动方式没有单一真源；登录/演示账号属于“口头知识”，未产品化。
**claim**：新用户按 Help 无法完成冷启动；按 README 能启动但会卡在登录页。
**evidence**：`Help.vue:20`（MySQL 3306 / Redis 6379/8001）、`Help.vue:28`（`.\mvnw`）、`Help.vue:36`（“实时通道在线”）；`README.md:18-19`（3307/6380/8002）、`README.md:81,195`（无 mvnw，用全局 mvn）、`README.md:153`；`ls backend-java/mvnw*` 无文件；README 无 demo/登录说明；`shots/03-help.png`。
**suggestion**：Help 从 `scripts/dev.ps1`/README 的单一配置生成，或直接链接 README 对应章节；修正端口与 `mvn`；增加“首次登录”步骤（demo 账号或注册+验证码获取方式）；把状态栏文案改成实际“实时通道 已连接”。

### A5-08（中）Agent 的“模型”字段是装饰性的，实际规划/执行模型对用户不可见

**现象**：Agent 详情显示 `model_name=qwen-plus`、`api_key_alias=deepseek-v4.1-flash-1017`；近 7 天用量却是 qwen3.8-flash 213 次、deepseek-v4.1-flash 2 次；本轮 simple 的规划调用记 deepseek-v4.1-flash、执行调用记 qwen3.8-flash。
**根因猜测**：执行端 `build_chat_model("chat")` 用 `settings.bailian_model`，规划端用 `build_chat_model("reasoning")`（`settings.bailian_model_reasoning`）；`agent_config.model_name` 只作为用量上报的 `fallback_model`，不参与模型选择。
**claim**：用户在 Agent 配置里看到的模型不是实际运行的模型；规划/执行双模型也没有在任务详情说明。
**evidence**：`orchestrator.py:3705`（reasoning 规划）、`orchestrator.py:3870`（chat 执行）、`llm.py:24-27,66`、`GET /api/v1/agents/1`、`GET /api/v1/usage/summary`、simple/complex 事件 `cost_summarized.model_name`。
**suggestion**：若 `model_name` 可配则真正生效；否则从 UI 移除或标注“仅展示”；每次 run 记录实际 `planner_model/executor_model` 并在任务详情展示；用量看板按 run 归属。

### A5-09（中低）产出页在 1440 宽下操作列被裁切，预览/下载不可见

**现象**：产出表右侧只剩半个“预”字，必须横向滚动才能点到预览/下载/删除；文件名与扩展名分列显示（`simple-summary` + `.md`），阅读割裂。
**根因猜测**：表格列宽总和超过内容区，操作列未固定/sticky，也没有响应式压缩。
**claim**：结果可用性的“最后一公里”被布局挡住。
**evidence**：`shots/10-outputs.png`（1440×900，右侧“预”被截断；`simple-summary` 与 `.md` 分列）。
**suggestion**：操作列 `position: sticky; right: 0`，或图标化并保证 1280 宽度可见；文件名合并为一列，hover 显示完整路径；为 1440/1280 加视觉回归。

### A5-10（中低）任务详情路由对“非 Java 会话”404，历史消息缺失

**现象**：打开 `/dashboard?task=10758102666` 会被重写到 `/chat/audit27-A5-simple?task=...`，随后消息接口 404，页面只能靠 task detail 拼出一轮内容。
**根因猜测**：任务由 Python/API 创建时 `session_id` 是自定义字符串，Java `sessions` 表没有对应行；任务详情路由复用了会话页，而会话页必须先有 Java session。
**claim**：任务详情与消息历史耦合在会话模型上，非 UI 创建的任务会缺历史并产生 404 噪音。
**evidence**：本轮真实登录复测：`GET /api/v1/sessions/audit27-A5-simple/messages?limit=50` → `404 {"code":40401}`；`detail_check.json` errors 含 404；URL 重写链。
**suggestion**：提供独立 `/tasks/:id` 详情路由，不依赖 session messages；或在任务创建时同步创建 Java session；会话不存在时展示明确空态而不是 404。

### A5-11（低）终态“已完成”与失败计数同屏，未区分“重试后成功”

**现象**：历史会话 341e758a 的状态是“已完成”，回复“两个子智能体任务均已完成 ✅”，右侧却是 3 成功 / 4 失败 / 已收口 3/7 步 43%，并保留红色 `delegate` 失败卡。
**根因猜测**：步骤统计按“尝试次数”计失败，最终状态按“任务是否达成”计 done；UI 没有“已恢复失败”这一档，也没有把重试链折叠。
**claim**：失败计数与最终成功并列，用户难以判断到底成功没有；对“部分失败但已恢复”的任务缺少专用表达。
**evidence**：`shots/05-session.png`、`shots/06-session-reload.png`；DB 父任务 10748654894 `status=done`；其 steps：2/3/4/6 为 delegate error，5/7 done；`retry_count=0`。
**caveat**：该会话发生在 2026-11-23，早于同日 `6dded4a fix(ag): delegate write_scope 绝对路径归一`，具体参数错误可能已修复；本条只取“UI 统计口径”证据，不主张 delegate 仍会报同类错。
**suggestion**：步骤统计增加“重试后成功/已恢复”分组；失败卡在恢复后折叠为“曾失败 2 次，已恢复”；最终状态与尝试统计分开呈现。

### A5-12（低）截图中的“未登录”是取证伪影；但 token-only 恢复确实不回填用户名

**现象**：`04/05/09/10` 截图左下角显示“未登录”，容易被误判为登录态丢失。
**根因猜测**：这些截图用 `token.txt` 注入 JWT，没有写入 `verbot_profile` 缓存；`AppSidebar` 读 `auth.profile`，`restoreSession()` 只拉 `user_profile`，不回填 `profile`。
**claim**：本轮“未登录”不是产品缺陷（真实登录复测 5 个路由均为 demo、0 次“未登录”）；但“有 token、无 profile 缓存”的恢复路径确实会显示未登录。
**evidence**：本轮只读复测（真实登录）dashboard/help/outputs/agents/skills 均 `verbot_profile` 存在且 0 次“未登录”；`stores/auth.ts:50`（profile 仅来自缓存）、`216-231`（restoreSession 只 fetchProfile→user_profile）、`AppSidebar.vue:59`；`skills_check.py` 注入 token；`session_check.py`/`detail_check.py` 同。
**suggestion**：报告与截图标注该伪影；产品侧在 `restoreSession` 成功后用 `/users/profile` 回填 `profile.username`，避免缓存被清后显示“未登录”。

### A5-13（低）工作台信息密度高、状态图例缺失、“执行中”口径漂移

**现象**：侧栏一次性铺 30 个会话，蓝/红竖条无图例；底栏“执行中 2”与右栏“尚未选择任务”并存，约 30s 后才变 0；“未读 3”无对应入口提示。
**根因猜测**：会话列表未分组/分页；状态条聚合的是 Agent/运行数而非当前任务；状态色没有 legend。
**claim**：冷启动首屏让人不知道先看哪里，也不知道“执行中”指什么。
**evidence**：`shots/02-dashboard.png`（执行中 2、30 会话）、`shots/07-after-login.png`、`shots/08-after-reload.png`、`shots/09-task-detail.png`（执行中 0）。
**suggestion**：会话按今天/近 7 天/更早分组并默认折叠；给状态色加图例；点击“执行中 N”跳到对应任务；统一“执行中”的定义。

### A5-14（低）计划确认没有超时回收，可无限期挂起

**现象**：plan 模式任务在计划生成后进入 `waiting_input`，若用户不确认也不取消，任务会一直挂着；本轮 simple 靠人工在 26s 时确认才继续。
**根因猜测**：计划确认依赖 LangGraph checkpoint + 人工 HTTP 回执，没有 TTL；Java 看门狗只扫描 `planning/executing/retrying`，不扫描正常（未撤销）的 `waiting_input`。
**claim**：无人值守/离开页面的计划任务没有自动收敛路径，会长期占用“未结束任务”并让用户以为还在跑。
**evidence**：`TaskWatchdog.java:46`（ACTIVE_STATUSES 不含 waiting_input）、`:128`（只处理已撤销 mandate）；simple 事件 7.4s waiting_input → 25.98s 人工 confirm；`task_stages` 将 waiting_input 标为 `person/answer`。
**suggestion**：计划确认加倒计时与到期提醒（已有通知可复用），到期自动取消或转为“待办”；任务列表标“等待你确认”并提供一键进入。

## 4. 与主流 Agent 产品的体验差距点

> **口径声明**：本节对标信息全部来自 `doc/电子规划/agent-systems-deep-dive-2026-11-22.md`（该文档自述外部能力按官方文档整理、未真机试用，见其第 44–46 行），属**文档对照，非本轮实测**；Verbot 侧为本轮实测/源码核对。

| # | 对标产品与文档口径 | Verbot 本轮现状 | 差距判断 |
|---|---|---|---|
| 1 | **WorkBuddy**：产品核心是“办公交付物”，本机文件夹 + Word/Excel/PPT/PDF/Markdown 输出，多 Agent 并行（deep-dive 第 14 行） | Office 工具已实现但无 Agent 绑定，Word 任务改走 `code_exec` 并失败（A5-01/A5-02） | **大**：交付物第一入口没打通，是“像不像办公 Agent”的分水岭 |
| 2 | **Trae**：SOLO 先生成可执行计划，确认后执行（第 74 行）；**Qoder**：Spec/计划 → 执行 → 验证，且支持每轮 Revert/Diff（第 89–93 行） | 有计划确认/编辑弹窗、checkpoint 恢复；无文件级 checkpoint/revert UI，只有“重试任务/改计划”；计划执行不逐步对账（A5-04） | **中**：计划环节有了，执行后的可回退/可对账还缺 |
| 3 | **DeepSeek Harness**：审批结果为 allowed-once/rejected/cancelled/unavailable，默认 fail-closed（第 124 行）；OTel/token meter/session telemetry（第 131 行） | 许可有 requested/approved/denied/expired，但 UI 把 timeout 说成“用户拒绝”；有事件 Trace 与 token 用量，但规划/执行模型不透明（A5-02/A5-08） | **中**：底层事件齐全，语义与展示没跟上 |
| 4 | **Codex/Qoder**：任务级验证/回滚、Cloud 长任务 + SSE/Artifact（第 16–17、101–109 行） | `verification_result` 已接线并能阻断未闭环完成（simple verified、complex blocked）；无 Artifact 版本/回滚 | **小-中**：验证比 deep-dive 第 146 行“verify 未接线”的描述更靠前，文档已过时；回滚仍缺 |
| 5 | **共同收敛点**：目标 → 澄清 → 计划/Spec → 工具执行 → 验证 → 交付 → 记忆/复盘（第 13 行） | simple 走完了全链路；ambiguous 跳过“澄清”；complex 卡在“执行→验证→交付” | **中**：链路形状对，环节质量不均 |
| 6 | **WorkBuddy/Codex**：高风险操作暂停等待确认（第 61、110 行） | 有许可面板与“允许一次/本任务允许/拒绝”设计；但无通知、120s 静默超时、无 unattended 策略（A5-03） | **中**：机制有，等待体验与无人值守策略不足 |

**结论**：Verbot 的“形状”已经接近主流（计划确认、事件流、权限、验证、产出血缘都有），差距集中在**可交付物入口（Office 绑定）**、**执行后可对账/可回退**、**许可与失败的语义/通知**三处；这三处恰好都是产品化细节，不需要重写底座。

另：deep-dive 第 142/146 行称 Verbot “验证待接线”，与本轮观测不符（simple `verification_result{mode:write,verified}`、complex `blocks_completion=true`），建议总控在终审时更新该文档口径。

## 5. 未实测清单

> 基线要求“每个未跑场景标明未实测及原因”。以下均**未实测**，不得据本报告推断其可用性。

| # | 未实测项 | 原因 / 边界 |
|---|---|---|
| 1 | Tauri 真壳：透明置顶浮窗、桌宠、点击穿透、托盘、Alt+Space | 本轮只测浏览器 5175，未启动桌面壳；冷启动控制台出现过 `[safe-zone] .composer 未命中`，但无法判断真壳避让是否受影响 |
| 2 | 语音链路：ASR/TTS/唤醒/VAD/播报/字幕 | 无音频设备与语音交互；仅静态看过 Help/路由，未发一次语音 |
| 3 | 计划确认弹窗（PlanReviewDialog）交互 | 计划确认只通过 HTTP `POST /tasks/{id}/confirm` 完成，未在浏览器点“确认执行/编辑步骤”；`plan_review` WS 帧未抓取 |
| 4 | 权限许可弹窗（ToolPermissionDialog）与 allow_once/allow_task | 复杂任务在无浏览器上下文跑，许可只走到超时；没有点过允许/拒绝，也没有截图 |
| 5 | 澄清卡（ClarifyCard）与多轮澄清 | ambiguous 任务未触发澄清；clarify 的 UI、续跑、2 轮上限均未实测 |
| 6 | 失败“重试任务”、改计划后重跑、retry_count 语义 | LLM 预算已用尽，未点重试；无法确认重试是否复用 mandate/许可 |
| 7 | 产出预览/下载/历史对比/删除 | 产出页只加载，操作列被裁切且未点击；未验证 Office 预览 |
| 8 | 多 Agent/团队并发、delegate 子任务 | 05/06 会话是 2026-11-23 的历史证据，非本轮实测；且早于 `6dded4a` 修复 |
| 9 | WS 断线重连与退避（Help 称 1s→2s→4s→8s→16s→30s，最多 10 次） | 全程显示“已连接”，未制造断网/杀 WS；Help 的退避口径未验证 |
| 10 | 移动端/窄屏、明暗主题、命令面板、通知中心、搜索/记忆/日程等页面 | 本轮只覆盖登录/工作台/帮助/技能/会话/任务详情/产出 7 个面 |
| 11 | Office 工具本体（office_docx_write 直接调用） | 只验证“未绑定、模型看不到”，未直接调用该工具验证生成质量 |
| 12 | 许可超时其他取值、无人值守策略 | 本机 120s 默认值只观测到一次，未改配置（禁止改代码/配置） |
| 13 | 非 Chrome 浏览器 / Tauri WebView 兼容 | 仅 Chrome headless 1440×900 |
| 14 | MySQL 全量数据核对 | 只读查了 3 个任务、最近 1 条许可、skills 13 行（`docker exec ... SELECT`），未做全库对账 |

**证据质量限制（会影响复现）：**
- 无 WS 帧抓取：过程可见性结论来自 REST 轮询（1s 粒度）与 canonical 事件流，不是 WS 原始帧。
- `04/05/09/10` 截图的“未登录”是 token 注入未写 `verbot_profile` 的取证伪影；本轮已用真实登录复测 5 个路由，均为 demo，0 次“未登录”。
- `05/06` 的 7 步/4 失败会话来自 2026-11-23，不能代表当前 master 的 delegate 行为。
- 简单任务的总耗时包含约 26s 人工确认等待，不代表系统执行慢。
- 基线要求 A5 LLM 真任务 ≤2，实际执行 3 个（simple/complex/ambiguous），**超 1 个**；已在此披露，未再追加任务。

## 6. 回传字段 1~8

### 1. reporter
A5（实用性与流畅性；原 A5 实测，续跑分身回收证据并成文）

### 2. audit_time
2026-11-27（实测 20:38–20:47；本轮回收与只读核对完成于同日）

### 3. methods_used
- **沿用原 A5 实测**：Playwright + 本机 Chrome（`browser_check.py`、`detail_check.py`、`reload_check.py`、`session_check.py`、`skills_check.py`）；Java REST 驱动任务（`probe.py`/`runner.py`/`ambig.py`/`watch.py`）；10 张截图；3 个真任务（≤2 预算已超 1，见上）。
- **本轮只读核对**：`Read`/`Grep` 核对 `Help.vue`、`README.md`、`registry.py`、`orchestrator.py`、`permission_policy.py`、`clarify*.py`、`auth.ts`、`AppSidebar.vue`、`TaskWatchdog.java`、`TaskServiceImpl.java`、`deep-dive` 文档。
- **只读 HTTP/DB**：`node fetch` 读取 `/api/v1/agents/1`、`/tasks/{id}`、`/tasks/{id}/events`、`/notifications`、`/usage/summary`、`/sessions/.../messages`；`docker exec verbot-mysql mysql` 只读 SELECT（tasks / tool_permission_requests / skills）。
- **真实登录复测**：Python314 + Playwright，登录后遍历 `/dashboard`、`/help`、`/outputs`、`/agents`、`/skills`、`/dashboard?task=...`，验证 `verbot_profile` 与“未登录”伪影。
- **未做**：未重跑任何 LLM 任务、未重启服务、未改代码/配置、未进 worktree、未打印任何密钥。

### 4. evidence_quality
**B**。理由：有 REST + DB + 事件流 + 截图 + 源码五层互证，关键结论可复现；但缺 WS 原始帧、缺计划/许可弹窗交互、4 张截图有“未登录”取证伪影、历史会话证据跨 4 天且有修复时效问题，且 LLM 任务超预算 1 个。

### 5. findings
| id | severity | claim（一句话） |
|---|---|---|
| A5-01 | 高 | Office 工具已实现但无 Agent 绑定，Word 任务只能用 code_exec，最终 0 产出 |
| A5-02 | 高 | 许可超时被写成“用户拒绝”，且无降级/自动重试，任务直接 error |
| A5-03 | 中 | 许可请求与失败终态都没有通知，用户错过 120s 窗口也不知失败 |
| A5-04 | 中 | 计划 2 步只执行 1 步，UI 按已执行步数归一到 100%，计划与执行不一致被隐藏 |
| A5-05 | 中 | 规划态不可见；复杂任务前 124s REST 只有占位步骤，过程只能靠 WS |
| A5-06 | 中 | “帮我整理一下”不澄清，2.6s 直接出猜测性 3 步计划 |
| A5-07 | 中 | Help 首启端口/`mvnw` 写错，且 Help/README 都无登录指引 |
| A5-08 | 中 | Agent 的 model_name 是装饰字段，实际规划/执行模型对用户不可见且口径不一 |
| A5-09 | 中低 | 产出页 1440 宽操作列被裁切，预览/下载不可见 |
| A5-10 | 中低 | 非 Java 会话的任务详情消息接口 404，历史缺失 |
| A5-11 | 低 | “已完成”与 4 失败/43% 同屏，未区分重试后成功 |
| A5-12 | 低 | 截图“未登录”是取证伪影；token-only 恢复确实不回填用户名 |
| A5-13 | 低 | 工作台 30 会话无分组、状态色无图例、“执行中”口径漂移 |
| A5-14 | 低 | 计划确认无超时回收，waiting_input 可无限期挂起 |

### 6. confidence
**中**。实测数字与事件链（延迟、tokens、状态、404、DB 行）置信度高；根因判断（Office 未绑定、计划非执行契约、模型字段失效）有源码直接证据，置信度高；对“真壳/语音/许可弹窗/计划弹窗”的体验推断置信度低，已列入未实测。未验证处：WS 原始帧、Tauri 真壳、许可面板交互、重试行为。

### 7. open_questions
1. `office_*` 未绑定 Agent 是 D1-1 的已知留口，还是 seed/迁移遗漏？若是有意，A5-01 应降级为“能力未暴露”，但仍需产品决策。
2. 许可超时在无人值守场景应算失败、自动降级，还是保留为“可恢复的待审批”？需要产品定策略。
3. API/外部创建的自定义 `session_id` 是否属于受支持路径？若是，消息 404 必须修；若不是，应在契约里禁止。
4. 05/06 的 7 步/4 失败会话发生在 `6dded4a` 修复前，是否允许作为“统计口径”证据？我仅用它证明 UI 表达问题，未主张 delegate 仍报错。
5. Agent 配置里的 `model_name` 是应当生效，还是应删除/标为只读？规划与执行双模型是否要在 UI 明示？
6. A5 实际跑了 3 个 LLM 任务（预算 2），是否按超预算处理；是否需要补一个“重试/许可允许”场景来平衡？

### 8. raw_report
`doc/audit_2026-11-27/A5-report.md`（本文件）。
摘要：3 个真任务成功率 1/3（排除主动中止 1/2）；简单任务 30s 完成、产出 165B 且血缘完整；复杂 Word 任务 127s 失败（`code_exec` 许可 120s 超时、Office 工具未绑定 Agent、0 产出、无通知）；模糊任务 2.6s 出 3 步计划但不澄清，停止 <1s；计划 checkpoint 恢复与页面刷新恢复可用；主要问题集中在 Office 能力入口、许可超时语义/通知、计划与执行对账、Help 冷启动口径；综合 6/10（勉强及格），证据质量 B。