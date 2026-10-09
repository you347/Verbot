# P1 Wave 3 · 两份可直接投喂的任务提示词

| 项目 | 内容 |
|---|---|
| 版本 | v1.0 |
| 制定日期 | 2026-10-09 |
| 最近更新 | 2026-10-09（首版；**逐文件核对 Wave 1/Wave 2 真实产物与最新代码后编写**，不照抄 `多Agent执行计划.md` §3.3 的旧现状描述——见「使用说明」的偏差清单） |
| 效力等级 | **L2**（P1 阶段派工附件） |
| 覆盖范围 | **Wave 3 的 T10-T11**，共 2 张任务卡（**T10 必做、T11 可选**；T10 是 P1 达标的最终门禁） |
| 上游依据 | `架构决策记录.md` **v1.7**（D1-D40，重点 §9.4 双重标准、§5 三条边界铁律、D15/D32/D36、D40）、`电子规划/p1/P1落地设计.md` v1.1（重点 §1.2、§四、§八、§九）、`安全沙箱设计.md` v2.0 §九、`多Agent执行计划.md` v2.1 §3.3/§3.4、`contracts/**` |
| 前置条件 | **Wave 2 出口门禁 24 项全绿（已达成，见 `doc/电子规划/p1/wave2-报告/`）**；Wave 1 出口门禁 26 项全绿（已达成，见 `doc/电子规划/p1/wave1-报告/`）；Gate 0 全部完成（含 G0-3 契约补齐、G0-5 云端语音实测、G0-7 本地语音通道部署） |

---

## 使用说明

### 为什么是两张卡（而不是照抄计划）

《多 Agent 执行计划》§3.3 把 Wave 3 定义为 **T10 + T11 两张卡**（T10 必做、T11 标「可选」），本文件与之一致，不增不减。
但本文件在动笔前**逐文件核对了 Wave 2 的真实产物与最新代码**，发现旧文档若干描述已过期或与真实代码不符。
若照抄，会让执行智能体基于错误前提写验收（尤其是「`file_write` 落库 `outputs`」这一条——该链路**曾为缺口、现已补齐（2026-10-09，见偏差清单 #2）**）。
因此本文件以**真实代码为准**。

### 与 §3.3 / 旧文档「现状」栏的偏差清单（本文件据此编写，务必先读）

| # | 计划 / 旧描述 | 真实代码现状（已核实） | 对 T10/T11 的影响 |
|---|---|---|---|
| 1 | 「语音前端经 `ws/client.ts` 消费事件」 | 已修订为 **直连 Python:8000**：`frontend/src/api/voice.ts` 为独立 axios 客户端，`baseURL = VITE_PY_BASE_URL \|\| 'http://localhost:8000'`，注入 JWT、**裸响应**（不拆 `{code,message,data}`）（ADR §5 铁律 2「实时链路不绕 Java」、P1落地设计 §八 修订）；`Voice.vue` 已实现 push-to-talk / 波形 / ASR / TTS 播报 | T10 标准一的端到端路径按**直连 Python** 设计，**不**验证「经 Java 代理」 |
| 2 | 「`file_write` 写入 `output/` 并经回调登记 `outputs` 表」（§3.3 动作 / P1落地设计 §4.3） | **【已补齐】**原缺口**（已修复，2026-10-09）**：`file_tools.file_write`（259-310 行）只 `return ToolResult(data={path,size,bytes_written,mode})`，其 docstring 第 19-20 行明写「落库 `outputs` 表由 `services/java_callback.py` 负责，本层**不调用 java_callback**」；而 `orchestrator.py` **全链路无 `report_output` 调用点**（`report_output` 仅定义于 `java_callback.py` 第 201 行，无人调用）。**修复位置**：`ai-python/app/core/orchestrator.py` ReAct 工具循环——`file_write` 成功（`result.ok`）后调用新增 `_report_output(...)` → `app/services/java_callback.py` 的 `report_output` → 落 `outputs` 表（best-effort，失败仅记日志、不中断循环）；`_run_post_confirmation` 的 plan 确认链路同样处理。**字段映射**：`.md→md`、`.pdf→pdf`、`.doc/.docx→word`、`.xls/.xlsx→excel`、`.txt→txt`、`.csv→csv`、`.json→json`、图片→`image`。**新增单测**：`ai-python/tests/test_orchestrator.py::test_execute_reports_output_after_file_write`（断言 user_id/agent_id/file_name/file_type/file_path/file_size/task_id 均正确传达）；**验证**：单测通过，全量 `pytest` = **259 passed** | T10 标准二**可直接验收该链路**（落库与否用 SQL 证据判定），无需再据『未接通』上报 |
| 3 | 「`code_exec`/`shell_exec` 返回 40301」（D15/D36） | **【已核实】已冻结**：`sandbox_guard.py` 有 `PHASE_BLOCKED_TOOLS = frozenset({"shell_exec","code_exec"})`、`PHASE_BLOCKED_REASON` 两者映射到 `PHASE_GATE_MESSAGE`；`registry._BUILTIN_TOOLS` 共 **8 个** ToolSpec（P1 六工具 + `code_exec`/`shell_exec` 两个 P2） | T10 安全用例 S10 直接复用，**不得新增码值** |
| 4 | 「本地语音通道」 | **【已核实】环境**：SenseVoice 本地独立服务 `127.0.0.1:10095`，**按需启动**；`asr_provider` 默认值由 G0-7 决定，**不得自行改默认** | T10 标准一若走本地通道需先起该服务；走云端通道需 `DASHSCOPE_API_KEY` |
| 5 | 「伪造 JWT 被拒 = 401」 | **【已核实】WS 层为 `1008`**（WebSocket 原生 close code），HTTP 侧才是 401；`ws.py` 已 fail-closed（T7 交付，`jwt_secret` 缺失即拒绝） | T10 的 S11 需**按通道区分断言**（WS→1008；HTTP→401） |
| 6 | 「`redis` 可作 Redis 状态 E2E」 | **【已解决，非遗留】**：`redis` 包已由 **3.5.3 → 8.1.0**（含 `redis.asyncio`），`environment.yml`/`requirements.txt` 已写入约束 `redis>=4.2`；全量 `pytest` **258 passed** 复核通过 | T10 的 Redis 状态断言已可**直接运行**，无需再做依赖核查 |
| 7 | 「`file_read` 支持 `file_search` 命中项二次校验」 | **【已核实】**`file_search` 对每个命中项再 `resolve_safe_path`，越界的 junction/符号链接**跳过并记 warning**（非报错中断） | T10 断言「命中真实文件」时需理解「越界项被静默跳过」的语义 |

> 凡本文件「已核实的事实」均来自实际读取的源文件；凡依赖 Gate 0 / 契约结论而尚未二次核对的，均在卡内标注为「**待核对**」，**不得臆造**。

### 派发规则

1. **T10 必做**（P1 达标的最终门禁）；**T11 可选**，时间紧张可顺延 P2（ADR §10 提示 A 是关键路径，建议做掉）。
2. **T10 与 T11【可写路径】互不重叠（见附录 B），可并行**；T11 不依赖 T10 产物。
3. 每段提示词自包含，可整段复制投喂。
4. **【上报条件】是硬约束**：命中任一条必须停下，不得自行决定，更**不得下调验收标准**。
5. 每张卡完成后产出执行报告到 `doc/电子规划/p1/wave3-报告/`（该目录由各卡自行创建）。
6. **T10 全绿 = P1 达标**（ADR §9.4 双重标准两项都通过）；T10 不通过则**回退到对应卡整改**
   （标准一挂 → 回退 T2/T6/T8；标准二挂 → 回退 T1/T7/T9），**不得改标准迁就现状**。

### 两张卡的共同上下文（每张卡里都已重复，无需额外补充）

- 统一响应体 `{code, message, data}`；分页 `{records, total, page, size}`
- 错误码**已冻结且跨语言共用**（13 个），**不得新增码值**，新场景复用现有码 + 靠
  `http_status` 与 `message` 区分（完整映射见 `P1落地设计.md` §9.1-§9.2）
- 命名一律 snake_case（JSON 字段 / Redis 键 / 表列 / 路径单词段）；多词路径段用 kebab-case（D39）
- **不留假实现**：未实现的能力抛 `NotYetImplementedError` 或返回 501；
  验收中**禁止**用静音音频、空列表、伪造成功冒充结果
- 三条边界铁律（ADR §5）：业务表只有 Java 能写；Python 仅对 `agent_memories`、
  `memory_vectors` 直连；实时链路不绕 Java；Java 不做 AI 判断，Python 不做身份认证
- 双重验收标准（ADR §9.4）**两项都达标才算 P1 通过**，**不得只验其一**

---

## T10 · P1 双重验收标准端到端测试 + `scripts/verify-p1.ps1`

````markdown
【任务编号】T10
【智能体角色】AG-QA（测试与验收）
【驱动者】成员 C（ADR §10：C 负责「测试用例」）
【前置依赖】Wave 2 出口门禁 24 项全绿（已达成）；具体：
            T6 已完成（LangGraph 单 Agent + ReAct 工具循环，见 wave2-报告/T6-报告.md）；
            T7 已完成（回调可靠性 + WS fail-closed + Redis 状态 Hash，见 T7-报告.md）；
            T8 已完成（Voice.vue 接真实链路 + 直连 Python，见 T8-报告.md）；
            T9 已完成（callback 六入口落库，见 T9-报告.md）；
            **Wave 1 出口门禁 26 项全绿（已达成）**

【任务目标】
按 ADR §9.4 的**双重验收标准**为 P1 建两套端到端用例并给出可复跑的验收脚本，
作为 **P1 达标的最终门禁**：
  标准一 语音问答闭环：按键 → ASR → 单 Agent → TTS 播报；
  标准二 本地文件读写：file_search 搜到真实文件、file_read 读出
    PDF/DOCX/XLSX/TXT、file_write 写入 output/ 并经回调登记 outputs 表（链路已补齐，2026-10-09）；
外加 D32 安全用例（系统目录/`..`穿越/Windows 大小写变体被拦、
  code_exec/shell_exec 返回 40301「P2 阶段开放」、伪造 JWT 被拒）。
本卡**只做测试与验收编排 + 产出脚本**，**不改业务实现**；发现实现缺陷按【上报条件】回退。

【权威依据】
1. doc/架构决策记录.md v1.7 —— §9.4（双重标准，两项都达标才算通过）、§5（三条边界铁律）、
   D32（L1 沙箱四维度）、D36（P1 六工具）、D15（code_exec/shell_exec 阶段禁用）、
   D40（本地语音通道）、§10（人员分工——C 负责测试用例）
2. doc/电子规划/p1/P1落地设计.md —— §1.2（双重标准 + S1-S12 安全用例表）、
   §一（P1 目标）、§二（P1 数据流）、§四（六工具规格 §4.1-§4.8，含 §4.3 file_write 落库要求）、
   §八（语音前端直连 Python 的修订）、§九（错误码冻结表与场景映射，含 40301「P2 阶段开放」）
3. doc/安全沙箱设计.md v2.0 —— §九（门禁与错误映射）、§3.1（三处白名单根）
4. doc/多Agent执行计划.md v2.1 —— §3.3（T10 定义）、§3.4（依赖图）、§1.2（所有权矩阵：
   `ai-python/tests/**`、`backend-java/src/test/**`、`scripts/verify-*.ps1` 归 AG-QA）
5. doc/电子规划/p1/wave2-报告/T6-报告.md ~ T9-报告.md 的「给 T10 的移交说明」章节
6. 真实代码（【先完整读一遍再动手】，均**只读不改**）：
   ai-python/app/safety/sandbox_guard.py、app/tools/registry.py、app/tools/file_tools.py、
   app/routers/voice.py、app/routers/ws.py、app/routers/internal.py、
   app/services/java_callback.py、app/core/orchestrator.py、app/main.py
7. 脚本体例样板：scripts/verify-p1-env.ps1（Add-Result/Test-Port/结果表/exit 0·1）、
   scripts/verify-db.ps1、scripts/verify-redis.ps1（0/1/2 三态）、scripts/dev.ps1

【已核实的事实（直接采用，不要臆造）】
A. 错误码与阶段门禁（已冻结，不得新增码值）
   - 13 个码值冻结；`40301 FORBIDDEN` 复用；`PHASE_GATE_MESSAGE` = 「P2 阶段开放」
   - `sandbox_guard.py`：`PHASE_BLOCKED_TOOLS = frozenset({"shell_exec","code_exec"})`；
     `PHASE_BLOCKED_REASON` 两工具均映射 `PHASE_GATE_MESSAGE`；`ToolBlockedError` 已存在
   - `registry._BUILTIN_TOOLS` 共 8 个 ToolSpec：file_search / file_read / file_write /
     system_monitor / web_search / web_scrape（P1 六工具）+ code_exec / shell_exec（P2，门禁拦截）
B. 工具能力（P1 六工具，file_tools.py 已实现）
   - `file_search`：root 需存在且为目录，命中项**二次校验**（junction/符号链接指向白名单外则
     跳过并记 warning），上限 50 条
   - `file_read`：类型黑名单（.exe/.bat/.ps1/.cmd/.com/.scr）→ 403；大小上限 100MB → 413；
     支持 PDF(pypdf) / DOCX(python-docx) / XLSX(openpyxl) / TXT·MD·CSV·JSON；
     文本 > `settings.file_read_max_chars` 截断且 `truncated=True`（**禁止静默截断**）；
     视频与 .doc/.xls 旧格式返回明确「不支持」
   - `file_write`：**根严格限定 `settings.sandbox_output_path`**（写 workspace 一律拒绝）；
     mode ∈ {"w","a"}；写前走 `resolve_safe_path` + `is_path_allowed([sandbox_output_path])`
   - **【已补齐】**`orchestrator.py` 工具循环现已在 `file_write` 成功后调用 `_report_output` →
     `java_callback.report_output` 落 `outputs` 表；有单测覆盖
C. 语音与鉴权通道
   - `voice.py`：`require_jwt_user`（fail-closed：先 `settings.require_jwt_secret()` 再 `validate_token`）；
     路由 POST `/api/v1/voice/asr`、`/api/v1/voice/tts`
   - `internal.py`：`require_internal_key`（X-Internal-Key）；路由 `/api/v1/tasks/execute`、
     `/tasks/{task_id}/stop`、`/agents/{agent_id}/start`、`/agents/{agent_id}/stop`、
     `/tasks/{task_id}/input`
   - `ws.py`：T7 已改为 fail-closed；伪造/过期/无签名 → **WS 关闭码 1008**（WS 原生，非 HTTP 401）
   - 前端 `api/voice.ts`：独立 axios，`baseURL = VITE_PY_BASE_URL || 'http://localhost:8000'`，
     JWT 注入、**裸响应**；`Voice.vue` 已实现按键/波形/ASR/TTS
D. 脚本体例（`verify-p1-env.ps1`，391 行）
   - 关键函数：`Write-Head` / `Add-Result -Name -Status(通过|警告|失败) -Detail` /
     `Test-Port -Port` / `Get-DotEnvPresence` / `Test-EnvVarPresent` / `Get-Scalar`
   - 末尾汇总结果表；`exit 0`（全通过）/ `exit 1`（存在失败）；`verify-redis.ps1` 用 0/1/2 三态
   - 【约定】新脚本 `scripts/verify-p1.ps1` 沿用同体例，**只作编排**（调已有子验证 + 端到端断言）
E. 环境（执行前核对，同 `verify-p1-env.ps1`）
   - JDK21、Maven 3.9.16；conda 环境 `verbot`；MySQL80（`127.0.0.1:3306`，root/123456，
     库 `verbot`，17 表，skills 8 条）；Redis `127.0.0.1:6379`；`ai-python/.env` 已配
   - 本地语音独立服务 SenseVoice `127.0.0.1:10095`（**按需启动**）
   - **待核对**：`redis` 包版本（Wave 2 遗留 3.5.3 无 `redis.asyncio`，Redis 状态 E2E 前须升级/确认）
   - Wave 1/Wave 2 近期收口基线：`pytest` **258 passed**；`mvn test` **37 passed**；
     `vue-tsc` 与 `npm run build` 通过（本卡验收须不劣于此）

【可写路径】
- scripts/verify-p1.ps1（新建，**本卡独占**）
- ai-python/tests/test_p1_acceptance.py（新建；端到端/安全用例，**只新增本文件**）
- backend-java/src/test/**（如需 Java 侧回调落库断言，**只新增**，不改他人既有测试）
- doc/电子规划/p1/wave3-报告/T10-报告.md（新建）

【禁止改动】
- 【绝对禁止】修改任何 `ai-python/app/**`、`backend-java/src/main/**`、`contracts/**`、
  `database/**`、`frontend/**`（发现缺陷只上报，**不改实现**——AG-QA 无业务代码写权限）
- 不得修改 `scripts/verify-p1-env.ps1`、`verify-db.ps1`、`verify-redis.ps1`、`dev.ps1`
  （AG-INFRA 所有权；新脚本另起 `verify-p1.ps1`）
- 不得修改他人既有测试文件（`test_orchestrator.py`/`test_ws_auth.py`/`test_state.py`/
  `test_java_callback.py`/`test_tools_*.py` 等，仅可**新增**自己的测试文件）
- 不得新增 ErrorCode / ResultCode 码值（两侧冻结码表）
- 不得下调 ADR §9.4 双重标准的任一项；不得用 mock/桩**替代**端到端真链路
  （安全用例可用单测覆盖边界，但两条标准必须有一段真实链路证据）

【已知陷阱】
1. 【验收时若发现 `file_write` 未落 `outputs` 表（疑似回归）】见【已核实的事实 B】。先复核是否调用点失效，
   确为回归则上报 B/AG-ARCH，**不得伪造落库证据**；**绝不允许**在 `outputs` 表无数据时写「已登记」。
2. 【WS 1008 ≠ HTTP 401】S11（伪造 JWT）在 WS 通道断言 `1008`，在 HTTP 通道（如 `/voice/asr`）
   断言 `401`（40101）；**不要**用同一个断言套两条通道。
3. 【100MB / 20000 字符断言要防环境干扰】需构造**受控文件**；PDF/DOCX/XLSX 样本要放进白名单根内
   （workspace 或 `%TEMP%/verbot/`），不要在真实大目录上 random。
4. 【大小写变体是 Windows 专属】`c:\windows\system32` 类断言只在 Windows 有意义，
   脚本需判平台；非 Windows 应标「不适用」而非判失败。
5. 【不吞异常、不留假成功】本卡是「找真相」的验收卡：任何一步失败都要**原样保留失败证据**
   （退出码、stderr、HTTP 状态、WS close code），**禁止** catch 后写「通过」。
6. 【脚本可复跑】`verify-p1.ps1` 必须在**干净重跑**下结论一致（幂等）；临时文件写到
   `%TEMP%/verbot/` 并自行清理，不污染 `output/` 之外的白名单根。
7. 【真实链路 vs 单测分工】两条标准的「端到端」必须至少有真实服务参与的记录；
   单测可覆盖安全用例边界（S1-S5 等），但**不能**用单测替代端到端结论。
8. 【file_search 静默跳过越界项】命中项若指向白名单外会被跳过（记 warning），
   断言「搜到真实文件」前先确认样本在白名单根内。

【动作】
1. 【准备】完整读 Wave2 四份报告「给 T10 的移交说明」、P1落地设计 §1.2/§四/§八/§九、
   ADR §9.4/§5、`sandbox_guard.py`/`registry.py`/`file_tools.py`/`voice.py`/`ws.py`/`main.py`，
   与【已核实的事实】逐条比对，如有出入先记录（可能触发【上报条件】）。
2. 【环境基线】跑 `scripts/verify-p1-env.ps1` 存证；核对 `redis` 包版本（见 E）。
3. 【标准一·语音闭环】构造端到端用例并对真实服务取证：
   a) HTTP 通道：POST `/api/v1/voice/asr`（JWT，整段音频）→ 断言返回文本；
   b) 走意图 → 单 Agent 图（经 `submit_task` 或 `/api/v1/tasks/execute` 触发）→ 有汇总回复；
   c) POST `/api/v1/voice/tts` → 断言返回**真实音频**（非静音/非占位，校验字节数与格式）；
   d) WS 通道：连接 `/ws/agent_status?token=<JWT>`，断言收到 `agent_status`/`task_progress`。
   e) 本地通道先起 SenseVoice `127.0.0.1:10095`；云端通道确认 `DASHSCOPE_API_KEY`。
4. 【标准二·本地文件读写】对真实工具取证：
   a) `file_search` 搜到**真实文件**（在白名单根内预置样本）；
   b) `file_read` 分别读出 PDF / DOCX / XLSX / TXT 各一（断言抽取文本非空、char_count>0）；
   c) `file_write` 写入 `output/`（断言落盘成功、字节数正确）；
   d) **判定** `outputs` 表是否被回调登记：查 MySQL `outputs` 表；
      链路已补齐（2026-10-09），正常应**有数据**；若**无数据** → 疑似回归，记录证据并触发【上报条件】第 1 条；**不得**写「已登记」。
5. 【安全用例】逐条对齐 P1落地设计 §1.2 的 S1-S12，重点落实 §3.3 要求的四项：
   - 访问系统目录（`C:\Windows\*` / `/etc/*`）→ `PathNotAllowedError` / 403（40301）
   - `..` 穿越（`workspace/../secret.txt`）→ 403
   - Windows 大小写变体（`c:\windows\system32`）→ 403（仅 Windows 断言）
   - 调 `code_exec`/`shell_exec` → 403 / 40301，`message` = 「P2 阶段开放」
   - 伪造 JWT → HTTP 401（40101）/ WS `1008`（按通道区分）
   （其余 S4-S9 尽力覆盖，有单测即可；缺失项在报告中**列明**。）
6. 【产出脚本】新建 `scripts/verify-p1.ps1`：沿用 `verify-p1-env.ps1` 体例
   （Add-Result/Test-Port/结果表/exit 0·1），**编排**上述基线与断言，**可复跑、幂等**；
   脚本内注明每条断言对应的标准/用例编号与来源。
7. 【跑测取证】跑 `pytest`（含新增 `test_p1_acceptance.py`）、`scripts/verify-p1.ps1`，
   附输出末尾与退出码；Java 侧如有新增测试跑 `mvn test`。
8. 【写报告】产出 `wave3-报告/T10-报告.md`。

【验收标准】
- [ ] 标准一语音闭环端到端跑通：ASR 出文本 → 单 Agent 有回复 → TTS 返回**真实音频**（附证据）
- [ ] 标准二文件读写端到端跑通：`file_search` 命中真实文件、`file_read` 读出四种格式、
      `file_write` 写入 `output/`（附证据）
- [ ] `file_write` → `outputs` 表链路**已补齐（2026-10-09）**，有**明确判定**（须附 SQL 证据；不得伪造落库证据）
- [ ] 安全用例四项（系统目录 / `..` 穿越 / 大小写变体 / code_exec·shell_exec）逐条有证据
- [ ] code_exec/shell_exec 返回 **40301 +「P2 阶段开放」**（非其它码、非其它 message）
- [ ] 伪造 JWT 被拒：**按通道**给出 HTTP 401（40101）与 WS `1008` 的证据
- [ ] `scripts/verify-p1.ps1` 新建、可复跑、干净重跑结论一致，退出码语义正确（0 全绿 / 1 有失败）
- [ ] `pytest` 全绿（含新增用例，原有用例无回归；不低于 Wave 2 基线 258 passed）；
      Java 侧如改动则 `mvn test` 通过
- [ ] 未新增任何错误码；未修改【禁止改动】区任何文件（附 `git status`）
- [ ] 双标准**两项都通过**才判 P1 达标；任一不通过则报告中给出**回退到哪张卡**的结论

【交付物】
- `scripts/verify-p1.ps1`（可复跑验收脚本，本卡独占）
- `ai-python/tests/test_p1_acceptance.py`（端到端 / 安全用例）
- `doc/电子规划/p1/wave3-报告/T10-报告.md`（验收报告，含双标准结论与门禁逐条对照）
- 证据存证：MySQL `outputs` 等表查询结果、WS close code、TTS 音频样本、ASR 文本

【上报条件】
- `file_write` 产出**未**回调登记 `outputs` 表（该链路已补齐，出现即疑回归）——先复核调用点是否失效，确为回归则停下上报 B/AG-ARCH，
  **不得**自行修改 `app/**` 或 `backend-java/**` 去接通，也不得伪造落库证据
- 标准一 / 标准二任一环节在**真实链路**下不可复现（如 ASR/TTS 无返回、Agent 无回复）
- 伪造 JWT 未被拒（WS 未返回 1008 或 HTTP 未返回 401）——说明 T7 的 fail-closed 有回归
- `code_exec`/`shell_exec` 返回的码 / message 与冻结约定不符（非 40301 / 非「P2 阶段开放」）
- 需修改任何业务实现代码或受保护文件才能让验收通过（AG-QA 无此权限）
- 需新增错误码、或需要改契约才能断言
- `redis` 包版本仍为 3.5.3 导致 Redis 状态 E2E 不可用（需 infra 升级）
- 本地语音服务（10095）不可启动且无云端通道可用
- 环境中 `output/` 白名单根与 `settings.sandbox_output_path` 不一致

【执行报告格式】
# T10 执行报告
## 一、结论（双重标准是否两项都达标 + P1 总体判定）
## 二、环境基线与版本存证（verify-p1-env.ps1 输出、redis 包版本）
## 三、标准一 语音问答闭环：端到端路径、证据、结果
## 四、标准二 本地文件读写：file_search / file_read 四格式 / file_write 逐项证据
## 五、file_write → outputs 表链路的判定与证据（或上报）
## 六、安全用例逐条结果（S1-S12 对照表，重点四项 + 缺失项列明）
## 七、scripts/verify-p1.ps1 说明（结构、断言来源、可复跑自证、退出码语义）
## 八、pytest（+ mvn test）结果与新增用例清单
## 九、未新增错误码 / 未越界改动的自证（git status）
## 十、给主控（AG-ARCH）的移交说明：P1 是否达标、需回退的卡、遗留问题
## 十一、遗留问题与需人确认事项
````

---

## T11 · 前端三页接真实数据（可选）

````markdown
【任务编号】T11
【智能体角色】AG-WEB（前端）
【驱动者】成员 D（与 Wave 2 T8 同为 AG-WEB；Agents/Tasks 属 A 的核心页，
            如 A/D 分工有变以 ADR §10 为准）
【前置依赖】T4 已合并（Java task/agent 接口可调，见 wave1-报告/T4-报告.md）;
            **Wave 2 出口门禁 24 项全绿（已达成）**

【任务目标】（**可选卡**）把 `Agents.vue` / `Tasks.vue` / `Dashboard.vue` 三页从静态/占位
接上**真实数据**（调 Java 侧 task/agent 接口，经 `api/request.ts` 统一客户端）。
ADR §10 提示「A 的负载是唯一的关键路径」，**建议做掉**以给 P3 前端全量减压；
若 P1 时间紧张，可顺延 P2，**此时 T11 不作 P1 达标门槛**。

【权威依据】
1. doc/多Agent执行计划.md §3.3（T11 定义）、§1.2（`frontend/src/**` 归 AG-WEB）
2. doc/架构决策记录.md §10（人员分工与关键路径风险）、D39（kebab-case 路径段）、
   §7 统一响应体与分页格式
3. contracts/openapi/java-api.yaml（task/agent 接口与分页结构）
4. 真实代码：frontend/src/views/{Agents,Tasks,Dashboard}.vue、frontend/src/api/request.ts、
   frontend/src/stores/**、frontend/src/ws/client.ts

【已核实的事实（直接采用，不要臆造）】
- 【待核对】三页当前是否为占位（【先读三页源码确认现状】）；本卡只补「接真实数据」，
  **不重排**既有布局
- 统一客户端 `api/request.ts` 与 WS `ws/client.ts` 为**受保护文件**（§1.3），**只调用不改**
- 分页结构 `{records, total, page, size}`；统一响应体 `{code, message, data}`
- `frontend/package.json`：`build = vue-tsc --noEmit && vite build`；
  `type-check = vue-tsc --noEmit`；dev 端口 5173

【可写路径】
- frontend/src/views/Agents.vue
- frontend/src/views/Tasks.vue
- frontend/src/views/Dashboard.vue
- frontend/src/stores/**（如确需新增 store；【先读现有 store 再决定】）
- doc/电子规划/p1/wave3-报告/T11-报告.md（新建）

【禁止改动】
- 不得改 frontend/src/ws/client.ts、api/request.ts、vite.config.ts（§1.3 受保护）
- 不得改 frontend/src/api/voice.ts（T8 产出）、Voice.vue 及其它视图
- 不得改 contracts/**、backend-java/**、ai-python/**、database/**
- 不得把任何密钥写进前端代码；不得新增后端接口

【已知陷阱】
1. 【先读现状】三页可能已是部分实现，**不得整体重写**；本卡只接数据。
2. 【不绕统一客户端】必须经 `api/request.ts`（统一鉴权/错误处理），**不得**自己 new axios。
3. 【错误与空态】接口失败/空列表要有明确 UI 反馈，**不得**用假数据填充冒充成功。
4. 【构建门槛】改动后 `vue-tsc` 与 `npm run build` 必须通过。

【动作】
1. 读三页现状 + `api/request.ts` + 现有 store，确定缺口。
2. 接真实数据：Agents（列表/状态）、Tasks（列表/进度）、Dashboard（汇总指标）。
3. 处理加载 / 错误 / 空态。
4. 跑 `npm run type-check` 与 `npm run build`，附输出末尾。
5. 写 `wave3-报告/T11-报告.md`。

【验收标准】
- [ ] 三页展示**真实接口数据**（附截图 / 网络请求证据），无假数据
- [ ] 经 `api/request.ts`，未新增 axios 实例
- [ ] 加载 / 错误 / 空态明确
- [ ] `vue-tsc` 与 `npm run build` 通过
- [ ] 未修改【禁止改动】区文件（附 git status）

【交付物】
- 修改后的 Agents.vue / Tasks.vue / Dashboard.vue（+ 必要 store）
- doc/电子规划/p1/wave3-报告/T11-报告.md

【上报条件】
- 三页所需数据后端无对应接口（需 B 新增接口 → 停下上报，**不得**自造前端 mock 当交付）
- 必须修改 `api/request.ts` / `ws/client.ts` 才能接入（受保护）
- `vue-tsc` 报错源于受保护文件或他人代码

【执行报告格式】
# T11 执行报告
## 一、结论
## 二、三页改动明细（数据源、字段映射、附证据）
## 三、与 api/request.ts / ws/client.ts 的协作说明（未改动的自证）
## 四、加载 / 错误 / 空态处理说明
## 五、构建与类型检查结果
## 六、遗留问题与需人确认事项
````

---

## 附录 A：P1 达标出口门禁

T10（+ 可选 T11）完成后逐条核对。**全绿 = P1 达标（ADR §9.4 双重标准两项都通过）**；
任一失败 → 回退到「来源」所列的卡整改，**不得下调标准**。

| # | 出口条件 | 来源 |
|---|---|---|
| 1 | 标准一：ASR 出文本（`POST /api/v1/voice/asr` 真实返回） | T10；T2/T8；ADR §9.4 |
| 2 | 标准一：单 Agent 图执行并产生汇总回复 | T10；T6 |
| 3 | 标准一：TTS 返回**真实音频**（非静音/占位，校验格式与字节数） | T10；T2/T8 |
| 4 | 标准一：WS 推送 `agent_status`/`task_progress` 可被消费 | T10；T7/T8 |
| 5 | 标准二：`file_search` 搜到真实文件 | T10；T1 |
| 6 | 标准二：`file_read` 读出 PDF / DOCX / XLSX / TXT | T10；T1；§4.2 |
| 7 | 标准二：`file_write` 写入 `output/`（落盘成功、字节数正确） | T10；T1；§4.3 |
| 8 | 标准二：`file_write` 产出经回调登记 `outputs` 表（**须有明确判定**） | T10；T7/T9；§4.3 |
| 9 | 安全：访问系统目录被拦（`PathNotAllowedError` / 403 / 40301） | T10；T1；§1.2 S1 |
| 10 | 安全：`..` 穿越被拦（403） | T10；T1；S2 |
| 11 | 安全：Windows 大小写变体被拦（403，仅 Windows） | T10；T1；S3 |
| 12 | 安全：`code_exec` / `shell_exec` → 40301「P2 阶段开放」 | T10；T1；D15/S10 |
| 13 | 安全：伪造 JWT 被拒（HTTP 401 / WS `1008`，按通道区分） | T10；T7；S11 |
| 14 | 安全（尽力）：S4-S9（符号链接 / 类型黑名单 / 100MB→413 / SSRF / 限流 429）逐条 | T10；T1；§1.2 |
| 15 | `scripts/verify-p1.ps1` 新建、可复跑、幂等、退出码语义正确（0/1） | T10 |
| 16 | `pytest` 全绿（含新增用例，无回归；不低于 258 passed） | T10 |
| 17 | `mvn test` 通过（如 Java 侧有新增测试；不低于 37 passed） | T10 |
| 18 | `vue-tsc` 与 `npm run build` 通过（前端未被破坏） | T10（回归核对） |
| 19 | 未新增任何 ErrorCode / ResultCode 码值（两侧冻结码表） | T10 |
| 20 | T10 报告含双标准结论 + 门禁逐条对照 + 给主控（AG-ARCH）移交说明 | T10 |
| (21) | 【可选】T11 三页接真实数据，无假数据，`vue-tsc`/build 通过 | T11 |

> **第 8 项与第 13 项是本波次的两个"硬骨头"**：
> 第 8 项是 Wave 2 遗留的 `file_write → outputs` 链路，**已于 2026-10-09 补齐**（`orchestrator.py` 在 `file_write` 成功后调用 `_report_output` → `java_callback.report_output` 落 `outputs` 表；有单测覆盖，`pytest` 259 passed），
> 第 13 项是「通道决定拒绝码」（WS 1008 vs HTTP 401）。这两项最容易凭印象误判，
> 复核时**必须附 SQL 查询输出 / WS close code 实测**。

## 附录 B：Wave 3 文件所有权与冲突检查

| 智能体 | 独占写权限 | 与其他卡的边界 |
|---|---|---|
| `AG-QA`（T10） | `scripts/verify-p1.ps1`（新建）、`ai-python/tests/**`（**仅新增** `test_p1_acceptance.py`）、`backend-java/src/test/**`（仅新增）、`doc/电子规划/p1/wave3-报告/T10-报告.md` | **只读**全部业务实现；不得改 `ai-python/app/**`、`backend-java/src/main/**`、`contracts/**`、`frontend/**`、`database/**`；不得改既有他人测试文件与 `scripts/verify-*.ps1`（AG-INFRA） |
| `AG-WEB`（T11） | `frontend/src/views/Agents.vue`、`Tasks.vue`、`Dashboard.vue`、`frontend/src/stores/**`（如确需）、`doc/电子规划/p1/wave3-报告/T11-报告.md` | 不得改 `ws/client.ts`、`api/request.ts`、`vite.config.ts`（受保护）、`api/voice.ts`（T8 产出）、其它视图 |

**需要注意的重叠 / 交叉点**：

1. **`ai-python/tests/**` 归属**：§1.2 把 `ai-python/tests/**`、`backend-java/src/test/**`
   划给 `AG-QA`。Wave 1/Wave 2 沿用「各卡自建对应单测」的既有惯例（见 `wave1-报告/`、
   `wave2-报告/`）。本卡 T10 **只新增** `test_p1_acceptance.py`，**不改** T6/T7 等的测试文件；
   发现既有测试有误 → 走【上报条件】，不直接改。

2. **`scripts/**` 归属（关键裁决）**：§1.2 把 `scripts/**` 划给 `AG-INFRA`，**但同表 `AG-QA`
   一行明确写「`scripts/verify-*.ps1`」归 AG-QA**。故 T10 新建 `scripts/verify-p1.ps1` **属本卡权限**；
   但**不得改** `verify-p1-env.ps1` / `verify-db.ps1` / `verify-redis.ps1` / `dev.ps1`（AG-INFRA）。

3. **`file_write → outputs` 链路已于 2026-10-09 补齐**（修复点：`orchestrator.py` ReAct 工具循环 + `_run_post_confirmation`，落库经 `java_callback.report_output`）：业务代码属 T1（工具）/T7（回调）/T9（落库）。
   T10 只做**验收/回归判定 + 必要时上报**；若发现回归，由 `AG-ARCH` 裁决派回对应卡整改。**T10 不得改业务代码**。

4. **`doc/电子规划/p1/wave3-报告/` 目录**：两卡共同新建，**各写各的报告文件**，互不覆盖。
   该目录归 `AG-ARCH`（§1.2 的 `doc/电子规划/p*/`），各卡仅新增自己一份报告，不构成越界。

5. **`frontend/src/api/voice.ts`**：Wave 2 的 T8 产出，归 `AG-WEB`；T11 若同属 AG-WEB，
   **仍不得**在本波次改它（属 T8 交付物、与本卡无关），避免回归。

**推荐派发顺序**：

```
Wave 3 两张卡【T10 必做、T11 可选；二者【可写路径】互不重叠，可并行】：
第 1 步（并行）  T10(AG-QA)                       T11(AG-WEB，可选)
                   └─ 依赖均已满足：T10←T6+T7+T8+T9；T11←T4
                   └─ T11 不依赖 T10 产物；若 T11 不做，仅 T10 即可判 P1 达标
                   └─ T10 发现实现缺陷（如 outputs 未落库）→ 走【上报条件】，
                      由 AG-ARCH 裁决回退至 T1 / T6 / T7 / T9，再重跑 T10
```

即：**T10 可立即投喂**；T11 按人力决定是否同批投喂（建议做掉，见 ADR §10）。

## 附录 C：Wave 3 完成后的下一步

1. **P1 达标判定**：附录 A 全绿（双标准两项 + 安全用例 + 工程项）→ P1 通过，
   进入 P2（按 `架构决策记录.md` §9.3 / `多Agent执行计划.md` §3.4）。
2. **P2 才开放的能力**（P1 明确不做，勿提前实现）：
   `shell_exec` / `code_exec`（Docker 沙箱，D15/D32）、流式音频 WS 端点（D31）、
   多 Agent 并行编排、ChromaDB 向量检索（D38）、Redis Stream 队列（D38）、
   阿里云短信通道（D38）、第 4 象限全局短期记忆（D33）、唤醒词（P4）。
3. **若 T11 顺延**：并入 P2 前端段（12 页全量）。
4. **Wave 3 之后的验收沿革**：沙箱安全测试（D34）已提前到本波次（即 T10 的安全用例）；
   P2 补 Docker 沙箱内的越权拦截测试。
5. 本波次报告归档到 `doc/电子规划/p1/wave3-报告/`（T10-报告.md、可选 T11-报告.md）。

| 卡 | 角色 | 内容 | 依赖 |
|---|---|---|---|
| T10 | `AG-QA` | 双重标准端到端 + 安全用例 + `scripts/verify-p1.ps1`（**必做**，P1 最终门禁） | T6+T7+T8+T9 |
| T11 | `AG-WEB` | `Agents.vue` / `Tasks.vue` / `Dashboard.vue` 接真实数据（**可选**，建议做掉） | T4 |

---

*Verbot 项目组 · 2026-10-09 · 本文档为 L2，随 Wave 3 执行结果更新*