# Verbot Agent 系统审计总报告（2026-11-27）

> 审计对象：`C:\Users\Lenovo\Desktop\Verbot`（master `79575f4`，ahead origin 42）
> 审计方式：0号总控建基线 → A1~A6 六路并行 → 总控字段校验 + 高危抽查 + 冲突裁定 → 终审归总
> 纪律：只读审计，未修改任何项目代码；动态测试复用已在运行的服务，未重启；密钥明文未进入任何报告。
> 证据规则：每条结论带 `文件:行号` / 命令 / URL / 报告 ID；未实测项显式标注。
> 本报告不替代六份子报告原文（见文末附录）。

---

## 〇、审计结论一句话

**这是一套"骨架真实、底座扎实、但最后一米断链很多"的 Agent 系统：核心任务图、权限策略、事件账本、沙箱、Effect 队列都是真实现；但工具执行层的签名与异常隔离缺陷会让任务在常见路径上直接失败，计划确认与安全默认值又让"可监督、可干预"的产品承诺打折。当前综合 5.1/10——能跑、勉强及格，离"敢把真实工作交出去"还差一个 P0 修复波次。**

---

## 一、总评卡（0-10 分 × 7 维度）

| # | 维度 | 分数 | 判定 | 扣分主因（≥2 条证据） |
|---|---|---|---|---|
| 1 | 架构完整性 | **5.5** | 能跑，边界有洞 | ① 9 项清单 7 项存在但 5 项残缺；② 致命 A2-01：10 个工具签名与注入不匹配；③ 7296 行 `orchestrator.py` 单体、`comm/` 是默认放行+回显的壳 |
| 2 | 真实性与可跑性 | **4.5** | 真实现但链路脆 | ① 真产出成立：docx 35317B 可解析、txt 20B 逐字匹配、outputs/llm_usage 落库；② 3 个真任务仅 1 个成功（complex 127s error、ambiguous 被中止）；③ 10 个已注册工具一旦被选中必抛 TypeError |
| 3 | 安全性 | **5.5** | 底座强、默认弱 | ① SSRF/路径穿越/ticket 重放/内部接口无 key 全部实测拦截；② Redis 无认证监听 0.0.0.0:6380；③ 权限策略默认关、工具结果无 untrusted 边界、记忆抽取无敏感过滤 |
| 4 | 实用性与流畅性 | **5.5** | 界面可用，任务易翻车 | ① 三栏工作台、实时通道、停止 <1s、刷新恢复可用（截图+探针）；② 复杂任务 127s 后 error、许可超时被写成"用户拒绝"；③ 计划 2 步只执行 1 步却显示"1/1 100%" |
| 5 | 工程化/企业级 | **5.0** | 有量无门禁 | ① 1853 pytest + 99 Java 测试类 + 41 vitest；② 无 CI/CD、无 metrics/告警、三件应用无镜像；③ 依赖未锁、日志无轮转、无备份演练 |
| 6 | 文档与可维护性 | **4.5** | 治理设计好，执行漂移 | ① L1/L2 文档体系与效力等级表完整；② 索引称 17 表、实际 35 个 CREATE TABLE；③ README P4 而 `PROJECT_PHASE="P0"`，模块 README 仍写 P1 骨架/501 |
| 7 | 竞品对标/产品化 | **5.0** | 差异化在，能力边界窄 | ① 语音/桌宠/本地执行/steer/clarify 无直接竞品；② 无浏览器/电脑操作、无 Hooks、无 Spec/checklist 产物；③ 多 Agent 固定编排、记忆只写不读 |

**加权总评：5.1/10（口径 5-6：能跑，勉强及格，与成熟产品差距明显）。**

> 分数依据：A2 自评 5.5；A5 自评 6.0（成功 1/3，总控下调 0.5）；A6a 七项 5/6/7/4/6/4/5（均值 5.3）；A3/A4/A1 未自评，由总控按同一 rubric 打分。

---

## 二、与竞品对比雷达

> 外部能力取自 A1 报告（官方文档/官方仓库，2026-11-27 可访问；未真机试用）。"Verbot"列以本轮代码核查为准。

| 能力维度 | WorkBuddy | Trae | ZCode | DeepSeek Harness | Claude Code | Codex | **Verbot** |
|---|---|---|---|---|---|---|---|
| 产品形态 | 办公桌面 Agent + 移动远程 | Agent Mode + IDE Mode 三端 | ADE 桌面工作台 | 插件化 Runtime | 终端 CLI + IDE + 桌面 | CLI/IDE/桌面/云 | 桌面工作台 + 语音 + 桌宠 |
| 规划与确认 | 自主规划 + 专家团拆解 | Plan/Spec/Goal 三工作流 | 四档模式 + 计划模式 | pre-step reject/rewrite | plan 模式 | 未公开 | plan/goal + plan_review（确认语义有缺陷） |
| 多 Agent | 用户可配置专家团 | 自定义 Agent + 子智能体 | Subagents + Worktree | Agent Teams + Jobs | 后台 subagent | 云并行 | 固定 supervisor（并发 4） |
| 工具体系 | Skill 文件夹 + Connector | 内置 + 自定义 + MCP | Skill/Plugin/MCP | 统一 ToolDefinition + output schema | 内置 + MCP | 内置 + MCP | ToolSpec + MCP（无强制 output schema） |
| 权限模型 | 两档 + 安全中心/审计中心 | Permission Approval | 四档 | ask/never + 四态 fail-closed | 6 档 deny>ask>allow | on-request/never | 四档 + allow/ask/deny（**默认关闭**、无上下文 fail-open） |
| 沙箱 | 命令安全沙箱 | 未找到 | 3.18.2 增强 | read-only/workspace-write/danger | Seatbelt/bubblewrap | 三模式 | Docker L2 + 路径白名单（默认关） |
| 记忆/上下文 | 画像+项目+会话，夜间抽取 | Rules + 代码索引 | 四类记忆 + compact | append-only log + projection | CLAUDE.md 四层 + auto-compact | AGENTS.md + compaction | 四象限 + 向量（**只写不读**、无 compaction） |
| 浏览器/电脑 | 内置浏览器 + Chrome 扩展 + 电脑操控 | Preview/Web search | 浏览器 + Computer Use | browser-use/computer-use 插件 | 无（CLI） | computer/browser（云） | **仅 web_search/web_scrape** |
| 定时任务 | 间隔/日/周/月/年 | 未找到 | Automations + 闲时任务 | Jobs + cron/rrule | 未找到 | 云任务 | **有**（Java `ScheduledTaskRunner` + `scheduled_tasks` 表；A1-03 曾误判为无） |
| Hooks | 未找到 | 未找到 | 7 类 | 事件瀑布 | 6+ 类 | 未公开 | **无** |
| 可观测 | 审计中心 | 未找到 | usage-stats | OTel + token meter | 未找到 | 未公开 | task_events + llm_usage（无 metrics/告警） |
| 交付物 | Word/Excel/PPT/PDF | 代码/Diff/部署 | 代码/Diff/提交 | office-kit 插件 | 代码改动 | 代码/PR | docx/xlsx/报告（Office 工具**未绑定 Agent**） |

**竞品结论（采纳 A1 §8）**：Verbot 的差异化资产是端到端语音、桌宠、本机文件执行、clarify/steer、Effect 租约与中文企业栈；真正落后的是 **浏览器/电脑操作（能力边界）**、**Spec/checklist/Hooks（可控性）**、**上下文压缩/KV-cache（可持续成本）**。不要为对标去做 Office 套件或 IDE。

---

## 三、致命问题 TOP5（不修就不能用）

| # | 问题 | 证据 | 影响 | 修复量 |
|---|---|---|---|---|
| 1 | **10 个工具签名不匹配，一旦调用必抛 `TypeError`**：`web_search/web_scrape/system_monitor` + 7 个 `daymind_*` 不接受 `workspace_path`，执行层无条件注入 | `orchestrator.py:2907-2912`、`:4504-4522`；`web_tools.py:162-200`；`system_tools.py:36`；`daymind_tools.py` 全文件无 `workspace_path`；运行时应答见 `.run/.../A3/probe_sig2.out.txt`；3 个已在 demo 绑定（`seed.sql:276-280`） | 模型选中即任务失败；A3-02 与 A2-01 同根因，A6b-15 的"不可复现"已被源码裁定推翻 | 2-4h：统一 `ToolContext`/按签名过滤注入 + registry 全 handler 签名契约测试 |
| 2 | **工具异常无隔离，单点失败终止整任务**：只捕获 `PathNotAllowedError`，其余异常原样 re-raise | `orchestrator.py:4528`（唯一 except）、`:2914-2924`（re-raise）；A3 run_3：读缺失文件 → 5.0s `status=error`、`error_message="ApiError: 资源不存在"`、0 产出 | 用户一个路径笔误 = 整条任务失败，模型没有自我纠正机会 | 6-10h：业务异常转 `ToolResult(ok=False)` 回灌；仅取消/撤销上抛 |
| 3 | **计划确认形同虚设**：任何用户回复都被硬编码 `confirmed=True`；计划 2 步只执行 1 步，UI 仍显示 100% | `orchestrator.py:2195,2256`；A5-04（simple 计划含 `file_read` 校验但未执行）；A2-10 | "改成只读"仍按原计划写盘；计划不是执行契约，可监督性受损 | 4-8h：解析确认/拒绝/修改；`execute` 读取 `plan_confirmed`；前端按计划步对账 |
| 4 | **出站 httpx 未 `trust_env=False`**：Java 回调/TTS/记忆回调共用宿主代理环境 | `java_callback.py:142-146`、`tts_providers.py:346` 未设；对照 `kwey_tools.py:59-61` 已正确；G6-D3 真机记录（A6b-01） | 宿主 `NO_PROXY` 含 IPv6 字面量时构造即抛 `InvalidURL`，全部回调断，出现"WS 说 done、DB 是 error" | 1-3h（本轮最高 ROI） |
| 5 | **安全默认值组合**：Redis 无认证暴露 + 权限策略默认关 + 工具结果无 untrusted 边界 | A4-01（`docker-compose.yml:42-57` 无 requirepass、`6380:6379` 全网卡）；A4-04（`config.py:269` 默认 False）；A4-02（`orchestrator.py:4887-4905` 纯文本回填）；A3-03（Python mandate 仅形状校验） | 同网段可直读会话/审批/限流键；默认无审批；网页/文件内容可进上下文 | 2h（Redis）+ 4h（默认开）+ 12h（untrusted 统一包裹） |

> 致命 #1/#2 同属工具执行层：只修签名不修异常隔离，仍会因其他工具错误整任务失败；两者应同一批次交付。

---

## 四、重要问题清单（按 ROI 排序的修复路线）

### P0 止血波次（约 34h，1 个工作周内）

| 序 | 修复 | 对应 ID | 工时 |
|---|---|---|---|
| 1 | `trust_env=False` 三处补齐（java_callback / tts_providers / 其余出站客户端） | A6b-01 | 2h |
| 2 | 工具注入统一（ToolContext 或按签名过滤）+ 注册表签名契约测试 | A2-01/A3-02 | 4h |
| 3 | 工具业务异常转软失败回灌 + 取消/撤销仍上抛 | A2-02/A3-01 | 10h |
| 4 | 计划确认分支（确认/拒绝/修改/超时）+ 计划步对账 | A2-10/A6b-03/A5-04 | 8h |
| 5 | Redis `requirepass` + `bind 127.0.0.1` + 端口改 `127.0.0.1:6380`；关/保护 8002 | A4-01 | 2h |
| 6 | 权限策略默认开启 + 无上下文 fail-closed（`allow_once` → `deny`） | A4-04/A4-08/A2-06 | 4h |
| 7 | 修 Help/README 冷启动硬错误（3306→3307、6379→6380、删 mvnw、补 demo 登录） | A5-07 | 4h |

### P1 可用性与可信交付（2-4 周）

- 每工具超时（120s 可配）+ Office/文件同步 IO 下沉线程：A2-17/A6b-05，12h
- Office 3 工具补 seed 绑定 + registry/skills 启动自检：A2-09/A5-01/A6b-20，8h
- 许可请求/超时/失败通知；超时与"用户拒绝"分语义：A5-02/A5-03，6h
- 工具结果统一 `VERBOT_UNTRUSTED_DATA` 包裹 + 注入检测审计：A2-03/A4-02/A4-05，12h
- 记忆抽取双层脱敏 + shared 审核 + 长度上限：A2-04/A4-06，8h
- 写后校验证据卡 + exec 可验证探针：A1-08/A2-19/A6b-06，12h
- 团队父任务心跳/看门狗口径对齐（1800s vs 15min/90s）：A2-05/A6b-09，8h
- 长期记忆召回接线（`memory_enabled` 去死配置）：A2-11/A6b-16，24-40h
- 前端 token refresh、X-Forwarded-For、WS ticket 多实例限流：A6b-08/10/11，12h

### P2 企业级底座（1-2 个月）

- 最小 CI（pytest+mvn+vitest+vue-tsc+契约校验）：A6a-02/A6b-30，24-40h
- 指标与告警（任务成功率/时延/队列深度/token/工具失败率）：A6a-01/A6b-31，40-80h
- 三服务镜像 + compose/k8s + dev/prod 配置分层：A6a-04/A6b-32，60-120h
- 日志治理（JSON + trace_id/run_id MDC + 轮转）：A6a-07/A6b-34，16-32h
- 备份/恢复演练：A6a-08/A6b-35，16-24h
- SDK/开放 API、压测基线、i18n、桌面 updater、崩溃上报：A6b-33/36/37/38/39，156-200h

---

## 五、未完成项盘点（A6b：L1 15 / L2 14 / L3 11）

### L1 能跑但会翻车（15 条，59-105h）
代表：`trust_env`（致命，A6b-01）、工具异常终止整任务（A6b-02）、计划确认恒 true（A6b-03）、resume 不落 Effect 队列（A6b-04）、无每工具超时（A6b-05）、exec 恒 unverified（A6b-06）、无上下文 fail-open（A6b-07）、前端无 token refresh（A6b-08）、team 父任务 1800s vs 看门狗（A6b-09）、通知回调 400 未定位（A6b-12）、孤儿快照/输出归属（A6b-13）、symlink 逃逸 3 skip（A6b-14）。

### L2 半成品（14 条，189-324h）
代表：长期记忆只写不读 + `memory_enabled` 死配置（A6b-16）、流式 TTS 空壳（A6b-17）、`comm/` 默认放行+回显（A6b-18）、多 Agent 五件套+沙箱默认全关（A6b-19）、工具清单未冻结（A6b-20）、G3 P1-P8 全未实测（A6b-24）、短信通道未实现（A6b-21）、听写非流式（A6b-25）、桌宠 `move_to` 无调用方（A6b-26）。

### L3 完全没做（11 条，292-512h）
CI/CD、监控告警、应用容器化/多环境、开放 SDK、日志治理、备份容灾、压测/容量基线、i18n、桌面自动更新、崩溃上报；MQTT 按 P5 延后不计债务（A6b-40）。

### 最小补完路线（若只有一周）
① `trust_env` 三处（2h）→ ② 工具签名统一 + 异常隔离 + 120s 超时（16h）→ ③ 计划确认分支（8h）→ ④ 最小 CI（16h）→ ⑤ Redis 认证/绑定 + 权限默认开（6h）。合计约 **48h / 6 人日**，可把"随时翻车"降到"可交付试用"。

---

## 六、交叉验证、冲突裁定与抽查记录

- 完整抽查日志：`doc/audit_2026-11-27/90-crosscheck.md`（含每条"原断言→复核方式→结论"）。
- 抽查覆盖率：六路共 70+ 条 findings，总控复核 14 条高危/关键结论（约 20%），其中 **13 条成立、1 条不成立**。
- **冲突裁定 1（A2-01 vs A6b-15）**：A2 称 10 工具必抛 TypeError，A6b 称 9 个 handler 均接收 `workspace_path`。总控以 registry 实际登记为起点复核：A6b 的清单恰好漏掉 `web_*`/`system_monitor`，且 daymind 签名确无该参数 → **A2-01 成立，A6b-15 不成立**。
- **冲突裁定 2（A1-03 事实错误）**：A1 称"Verbot 无调度器，只有 `daymind_due_reminders`"。总控核实 `ScheduledTaskRunner.java:30-40`（`@Scheduled` 扫描 `dispatchDue()`）、`schema.sql:807-810`（`scheduled_tasks`）、`Schedules.vue`、`ScheduleController` → **A1-03 不成立**，其"Verbot 无 X"类断言整体降为 B 级证据；A1 外部产品断言（WorkBuddy 右栏浏览器、ZCode Goal 证据判定）经 WebFetch 复核成立。
- **A2-05 限定**：团队 runner 路径（`team_run.py:446-472` → `register_team_supervisor` 不建 run/心跳）成立；旧 supervisor 路径 `orchestrator.py:6419-6421` 有心跳，不构成全称缺陷。
- **A3-03 限定**：Python 侧 mandate 仅形状校验成立，但入口受 `X-Internal-Key` 保护，按"纵深防御缺口"而非"可直接越权"计。
- **A5 超预算披露**：原 A5 用了 3 个 LLM 任务（预算 2），已如实披露；4 张截图有"未登录"取证伪影，A5 已用真实登录复测 6 个路由。

---

## 七、正面证据（不要误删/误改）

1. **任务图真实**：LangGraph 8 节点 + interrupt/Command 续跑 + SQLite checkpoint；clarify 卡与 steer/outbox 均接线。
2. **安全底座高于同类**：SSRF（127.0.0.1/169.254.169.254/localhost/file:// 全 BLOCKED）、路径穿越（`..`/`\\?\`/UNC/junction 全拒）、WS ticket 一次性（重放 403）、内部接口无 key 403、Java 无 token 401、API Key AES-256-GCM。
3. **产出链路真实**：docx 35317B 可解析（含标题/段落/表格）、txt 20B 逐字匹配、outputs/llm_usage/回读校验真实落库；简单任务 30s 完成且血缘完整。
4. **可靠性工程**：Effect 队列（1/3/9s 退避、dead/retry_dead）、run 心跳、任务看门狗、权限 120s 超时 deny。
5. **测试规模**：Python 1853 用例（收集无错）、Java 99 测试类、前端 41 个 vitest spec。

---

## 八、审计局限（如实披露）

- 未做真机 Tauri 浮窗/语音链路实测；A5 的计划弹窗、许可面板真实交互未点；PDF 内建查看器未目视确认。
- 未跑全量测试/构建：pytest 仅收集，Java 未跑 `mvn test`，前端未跑 `vitest run`；A6 全部为静态取证。
- A3/A4/A5 共用同一套在跑服务与数据库；A3 已清理其 83 行/13 键，A4 留有今日死信文件（总控已清理），A5 未清理其临时任务（已在报告登记）。
- 外部产品能力均为官方文档/仓库口径，未购买或真机试用；OpenAI security 页 403 等缺口已在 A1 §10 列明。
- A1/A3/A5/A6 原任务曾因平台中断失败，现报告由"原证据 + 续跑分身"合成；所有原始证据保留在 `.run/audit-2026-11-27/`。

---

## 九、各子报告原文附录（索引）

| 报告 | 路径 | 规模 | 备注 |
|---|---|---|---|
| 审计基线 | `doc/audit_2026-11-27/00-baseline.md` | 11.6KB | 模块清单、入口、纪律、回传格式 |
| A1 竞品能力基线 | `doc/audit_2026-11-27/A1-report.md` | 101.6KB / 1189 行 | 8 家产品 7 节 + 横向表 + 16 findings；A1-03 已被总控证伪 |
| A2 架构完整性 | `doc/audit_2026-11-27/A2-report.md` | 40.9KB | 9 项清单 + 实际架构图 + 旧 7 条复核 + 20 findings |
| A3 真实性核查 | `doc/audit_2026-11-27/A3-report.md` | 238 行 | 表1-4 + 3 真任务 + 6 探针 + 8 findings |
| A4 安全审计 | `doc/audit_2026-11-27/A4-report.md` | 39.8KB / 358 行 | 17 条（0/3/10/4）+ 6 张"已检查未发现"表 + 5 攻击样例 |
| A5 体验审计 | `doc/audit_2026-11-27/A5-report.md` | 389 行 | 场景实测 + 14 findings + 未实测清单 |
| A6a 企业级 | `doc/audit_2026-11-27/A6-enterprise.md` | 153 行 | 7 项雷达 + 11 findings + ROI |
| A6b 未完成项 | `doc/audit_2026-11-27/A6-inventory.md` | 203 行 | L1/L2/L3 40 条 + TODO 统计 + 缺口原文 |
| 总控抽查 | `doc/audit_2026-11-27/90-crosscheck.md` | — | 14 条抽查 + 2 条冲突裁定 |
| **修复升级方案** | `doc/audit_2026-11-27/10-remediation-upgrade-plan.md` | — | **全链路 W0-W9 详细设计 + 契约/数据变更 + 测试矩阵 + 排期/风险** |

---

## 十、终审建议（按顺序）

1. **先止血再谈对标**：P0 七项（约 34h）不修，任何新功能都会踩同一批工具执行层缺陷。
2. **把"计划"变成契约**：确认分支 + 计划步对账 + 验收 checklist，是"可监督"产品定位的最低成本落地。
3. **默认值即产品**：权限、沙箱、快照、上下文信任、记忆抽取全部默认关，等于把这些能力从产品中拿掉；要么默认开，要么在 UI 明示"未启用"。
4. **补企业门禁**：最小 CI + 指标 + 日志治理，是 1853 个测试从"资产"变"保障"的前提。
5. **差异化不要丢**：语音、桌宠、clarify/steer、Effect 租约是本项目相对七家竞品的真优势；对标补齐浏览器/Hooks/Spec 时，不要把这些挤掉。