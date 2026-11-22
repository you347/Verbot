# AG Wave B 派发说明 · 运行态收尾 + 评测闭环 + 证据底座 + Jobs 增强

> 后续批次：**Wave B2**（WB-3c 事件查询 / WB-3d Python 语义事件 / WB-5 Trace UI / WB-6 AgentRun 决策）见 `AG-WaveB2-派发说明.md`；本文件 WB-1..4 保持不变。

> 定位：跨卡编排文档，**非 L1 契约、非 L2 真源**。契约真源仍是 `contracts/**` + ADR + `database/schema.sql`。
> 依据：`AG-派发说明.md` §7/§13、`AG-6-事件日志与投影.md`、`se/report/SE-VERIFY-EVAL-报告.md` §10/§11、`ag/report/G-A2-集成报告.md`、`ag/report/G-A3-报告.md`。
> 基线：HEAD `ebec53d`；Wave A G-A3 真后端 **3/3 通过**（报告未提交）；并行线仍有 orchestrator/conftest/test_orchestrator 未提交改动（G-A3 修复）。
> 状态：**已起草，待用户裁决 §5 决策项后派发**。

---

## 1. 为什么是这四张卡

Wave A 已把「可信完成 / 上下文 / 权限 / 快照 / MCP 库 / 事件日志设计」做完并集成（默认关闭）。Wave B 不再铺新概念，只做四件**让 Wave A 真正可运行、可判定、可审计、可复用**的事：

| Lane | 卡 | 解决的现状缺口 |
|---|---|---|
| WB-1 | 评测门槛闭环 | 36 条种子只跑通 13 条；无冻结门槛；exec/澄清/真壳类无驱动 |
| WB-2 | 运行态收尾 | AG-5 只有库、运行态未接；沙箱镜像未构建（exec 无法真执行）；flags 默认值未裁决 |
| WB-3 | 事件日志实现 | AG-6 设计已批准；permission/clarify/steer/verification 仍只活在 WS/内存 |
| WB-4 | Jobs/Scheduler 增强 | 已有 schedule 基础能力；缺失败可见/补跑策略/取消恢复与事件接入 |

## 2. 范围（In / Out）

### In

- WB-1：`ai-python/evals/**` 运行器与夹具、评测执行、阈值**提案**、报告；不修改 app 业务代码。
- WB-2：沙箱镜像构建与 exec 真执行验收；AG-5 MCP 运行时接线（默认 false）；flags 默认值记录。
- WB-3：Java `task_events` canonical 实现 + 回调批量上报 + 只读投影 + Python 语义事件上报；**需 §5 W-D3 批准**。
- WB-4：Jobs 失败可见/补跑策略/取消恢复 + 事件接入 + 评测用例；不做 cron 表达式/复杂编排。

### Out（Wave C）

- Agent Teams/子 Agent、Browser/Computer、Office 交付、CLI/API/远程入口、SkillHub、云 Worker、多模型路由。
- 不改 PET/语音语义；不改 SE-5/6/7 的 WS 事件与 `metadata.clarify/steered`；不新增 LLM 调用。
- 不在本波做大规模 UI 重构；WB-4 仅改 `Schedules.vue` 与必要组件。

## 3. 文件所有权矩阵（Wave B）

| 文件/目录 | 唯一写者 | 说明 |
|---|---|---|
| `ai-python/evals/**`、`ai-python/tests/test_eval_cases.py` | WB-1 | 运行器、夹具、评测数据与测试；不得改 app |
| `ai-python/sandbox/**`（仅镜像构建/文档） | WB-2a | 不修改 runner 参数；镜像 digest 入报告 |
| `ai-python/app/core/orchestrator.py` | WB-2b（串行） | 仅 AG-5 运行时接线；**必须等 G-A3 并行线提交后** |
| `ai-python/app/core/config.py`、`app/tools/registry.py` | WB-2b | MCP 配置/注册；不改既有工具语义 |
| `ai-python/app/mcp/**` 新增 `runtime.py` | WB-2b | 只增运行时适配；不改协议实现 |
| `ai-python/app/services/java_callback.py`、语义事件 emit 点 | WB-3d | 只增事件上报；不改既有回调语义 |
| `database/**`、`contracts/**` | WB-3b/3c | **仅 §5 W-D3 批准后**；需 migration + 契约评审 |
| `backend-java/src/main/java/com/verbot/**` callback/event 包 | WB-3b/3c | Java 独占写事件；避免与 WB-4 同文件 |
| `backend-java/**/schedule/**`、`frontend/src/views/Schedules.vue`、`src/api/schedule.ts` | WB-4 | Jobs 增强；依赖 WB-3b/c |
| 评测报告/卡/派发文档 | 各 Lane 只写自己的 `report/WB-x-报告.md` | 不 commit、不 push |

**串行约束**：`orchestrator.py` 在 G-A3 提交前禁止其他 Lane 触碰；`java_callback.py` 与 Java callback 包在 WB-3b/3d 之间串行；`database/**`/`contracts/**` 仅 WB-3b 写。

## 4. 阶段与依赖

```text
Phase 0（用户裁决 §5）───┬─ WB-1 可先行（仅 evals/**）
                          ├─ WB-2a 沙箱镜像（需 Docker 构建授权）
                          └─ WB-3a 决策包（AG-6 D1-D9，无代码）
Phase 1（并行）: WB-1 运行器/夹具 + WB-2a 镜像 + WB-3a 决策包
Phase 2: WB-2b AG-5 运行时（等 G-A3 提交） + WB-1 真跑（等镜像/澄清决策）
Phase 3: WB-3b Java canonical + WB-3c 投影（W-D3 批准后）
Phase 4: WB-3d Python 语义事件 + WB-4 Jobs 增强（依赖 WB-3b/c）
Phase 5: G-B1 主控验收 + G-B2 集成 + 统一 commit
```

**执行状态（2026-11-22）**：WB-2a 已完成并通过——`verbot-sandbox:py3.13-prebuilt` 构建成功（Image ID `sha256:16e7b9…`），隔离自检（uid 1000/工作区 ro/output rw/断网）通过；真后端 exec allow_once 任务 **10714171306** step「沙箱执行完成」，仍按 `shell_exec:unverified` 收口 error、无 task_done。详见 `report/WB-2a-报告.md`。WB-2b 仍等 G-A3 提交。

## 5. 必须先裁决（阻塞派发）

| # | 决策 | 建议 | 影响 |
|---|---|---|---|
| W-D1 | 评测环境是否启用 `CLARIFY_CRITERIA_JSON` | **只在 eval 进程启用**，仓库默认仍关；启停由主控记录 | 12 条 clarify 用例 |
| W-D2 | Wave A flags 默认值（context/permission/snapshot/mcp） | **仓库默认全 false**；本机 `.env` 按验证需要临时开 | 产品行为/安全 |
| W-D3 | AG-6 L1 变更（AG-6 D1-D9，见设计 §10.1） | **批准**：升级 `task_events`、保持 task_id NOT NULL、Java 导出 JSONL、关键事件 fail-closed、`write-user-message=true`、clarify Q&A 补 `conversation_logs` | contracts/DB/回调 |
| W-D4 | 沙箱镜像构建 | **批准**：按 `Dockerfile.prebuilt` 构建 `sandbox-exec`，记录 digest | exec 真执行 |
| W-D5 | WB-4 首批范围 | **失败可见 + 补跑策略 + 取消/恢复 + 事件接入**；不做 cron/月度表达式 | Java+前端工作量 |
| W-D6 | 真实 Kwey/DayMind 服务是否纳入 WB-1 | **不纳入**（继续 skip，不读 token） | live 覆盖上限 |

### 5.1 裁决记录（2026-11-22）

- **W-D1 已裁决**：仅 eval 进程临时启用 `CLARIFY_CRITERIA_JSON`，仓库默认仍关；启停由主控记录。
- **W-D3 已裁决**：批准 AG-6 事件日志 L1 实施（task_events additive 升级 + 回调/投影契约 + 关键事件 fail-closed）。
- **W-D4 已裁决**：批准构建并验收 sandbox-exec 镜像。
- **W-D2/W-D5/W-D6 provisional**：按建议执行（flags 默认全 false；WB-4 首批=失败可见+补跑+事件接入；不接真实 Kwey/DayMind）；派发前如用户改口径，以新指令为准。
- **2026-11-22 追加签字**：WB-3a 决策包 D3-D9 **按建议签**（离线 JSONL、180 天不分区不自动删、关键事件 fail-closed、单批事务、user 消息落库、clarify Q&A 补 conversation_logs、checkpoint 仅中断/恢复、contracts/events YAML、event_type 保持 32）；WB-3b 白名单**扩权**至 `task/service/**`、`session/service/**`、`application.yml`，并同步表数量断言 32→33。

## 6. 门禁与证据

- 每张卡：pytest/vitest 原始输出（passed/skipped/失败清单）、文件清单、`git status --short`、白名单 diff；真后端任务贴 task_id 与关键字段。
- WB-1：36 条逐例状态 + skip 原因；指标重算；**阈值只提案，不宣称冻结**。
- WB-2a：镜像 build 日志 + digest + exec allow/deny 两个 task 证据。
- WB-2b：MCP fake server 全链路；flag=false 时行为零差异；MCP 工具默认 ask/未注册→unverified。
- WB-3：migration 在 3307 实库应用；批量上报幂等；seq 单调；投影查询；不新增 WS 事件。
- WB-4：定时任务真跑（至少 daily/interval 各 1 条）、失败可见、补跑策略、无重复派发；事件可查。

## 7. 停手 / 上报（所有 Lane）

- 需要 git commit/push/stash/checkout/reset/clean → 停（主控统一提交）。
- 需要重启服务、起真壳、Docker 构建/拉镜像 → 停，交主控。
- 需要读取/回显密钥、真实 Kwey/DayMind token → 停。
- 需要改共享文件但不在本卡白名单 → 停，贴冲突点。
- 发现与 SE-5/6/7、G3、PET 语义冲突 → 停，贴证据。
- WB-3 未获 W-D3 批准就尝试改 contracts/DB → 停。

## 8. 与 Wave A 的交接

- G-A3 的 3 个 tracked 改动（orchestrator 快照根修复 + 2 测试）与 G-A3 报告由并行线提交；**WB-2b 不重复实现**。
- AG-3 权限已真后端通过（ask/deny），AG-7 已补 denied-tool 完成闸；WB-3d 只做事件落库，不改权限语义。
- AG-6 设计中的 AG-6 D6/D7（user message / clarify Q&A 落库）由 WB-3b 在 Java 侧补齐；Python 不再新增第二真源。