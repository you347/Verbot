# R-Batch2 验收总结（2026-11-28）

> 范围：审计修复方案 Batch 2（R-08~R-15，W2.5/W3/W4/W5 对应当前工作树）。
> 环境：Python 8000（Batch2 新代码）、Java 8082、Vite 5175、MySQL 3307（
> `memory_review`/`tool_bindings` 已应用）、Redis requirepass。
> 纪律：**未 commit / push / reset；Gate Agent 未改产品代码/契约/schema**。服务由主控在 Gate B2 前备份迁移并窄重启（Python/Java 已加载 Batch2 代码）。
> Gate B2 详报：`doc/电子规划/ag/report/R-GateB2-报告.md`；原始证据 `.run/batch2-e2e/evidence.json`。

## 0. 结论

**Batch 2 代码与 Gate B2 必测项（A–D）通过，可进入评审/提交阶段。**

- Gate B2 真 E2E：A（mandate 正/负向）、B（注入边界）、C（docx 验证证据）、D（health/日志）
  **全部 PASS**；E（记忆审核）**实测 PASS**；F（R-10 长团队/等待）**未实测**，引用单测。
- 完整 CI：`scripts/ci.ps1 -Fast` **PASS，493.1s / 15min**（Python 主套件 + 16 TestClient 隔离 + Java + 前端 + 契约/密钥/迁移）。
- 真 LLM 预算：**3 个任务**（A/B/C，8 次调用），未超。
- 未发现 P0/P1/P2 缺陷；3 项 P3 观察与若干未实测项见 §4/§5。

## 1. 卡片状态

| 卡 | 状态 | 核心证据 | 已知未实测 |
|---|---|---|---|
| R-08 工具结果信任边界 | **完成** | 模型上下文统一 `VERBOT_UNTRUSTED_DATA_BEGIN/END` 包裹 + 注入提示；R-08 报告 26 条边界单测；本次四文件定向 279 passed；Gate B2 B：任务 done、模型识别注入且不执行、无 win.ini 读取/内容 | 真 `web_search/web_scrape` 任务与 `trust=web` 未实测（单测覆盖） |
| R-09 记忆治理 | **完成** | Java pending/approve/reject + 普通列表仅 approved；Python 抽取 scrub/pending 回调；前端审核区；Gate B2 E：真实临时用户登录，pending/approve/reject/幂等/未登录 401 全通过 | 真实 LLM 抽取链路、semantic-search/reindex 真链路、前端 UI 点击未跑（单测/vitest 覆盖） |
| R-10 团队/等待/状态治理 | **完成（代码+单测）** | Python 团队父任务心跳/终态 checkpoint/agent:status TTL；Java 90s 只读兜底、父任务豁免、waiting_input TTL 24h；Python `test_r10p_wait_governance` 20 passed；Java `TaskWatchdogTest` 18 passed（surefire 10:54） | **长团队父任务（>2min）与 waiting_input 短 TTL 真流程未跑**；Gate F 标未实测 |
| R-11 验证证据 | **完成** | Python 写后探针（file/office/exec）+ `verification_result` 事件含 reason/evidence；前端证据卡；Gate B2 C：docx 36635B 可解析，事件 `status=verified` + `evidence.path/size` | `code_exec/shell_exec expected_path` 真模型输出未测；R-11F 前端证据卡未点 UI（vitest 13 条见报告） |
| R-12 mandate + file ask | **完成** | Java 内部只读复核端点（404 不枚举）；Python `_validate_mandate` 实时复核/缓存/失败 403；敏感后缀 ask；Gate B2 A：真 mandate done，伪造/撤销均 403 + task error + 0 step/0 LLM；279 条定向单测 | `.env/.git/.ssh/脚本` 的 ask **真任务未跑**（预算用尽，单测覆盖）；mandate 缓存 TTL/resume 安全点未 E2E |
| R-13 工具绑定 | **完成** | 23 skills（含 Office 3 + DayMind 7）；默认 Agent 绑定 23；health `tool_binding_gaps=[]`（真库）；迁移/回滚脚本 + 19 静态测试 | 迁移幂等 Live 用例默认 skip；Skills 页与运行时工具目录 UI 未点；Office/DayMind 外部服务真调用未测 |
| R-14 最小可观测 | **完成** | `.run/logs/ai.jsonl` 2271 行逐行 JSON（0 坏行）；`backend-java/.run/logs/java.log` 存在/更新（75539B）；日志单测 7 条 | 50MB 滚动触发未压测；真实 uvicorn access 行未单独核验（当前进程已在写 JSONL） |
| R-15 Gate B2 | **完成（A–E PASS，F 未实测）** | 本报告 §3–§7；清理后 DB/Redis/文件 0 残留 | R-10 真流程（F）、R-12 ask、R-11F UI、R-09 语义检索 |

## 2. Gate B2 结果（真服务/真任务）

| 用例 | 结果 | 证据摘要 |
|---|---|---|
| A. R-12 mandate 正向 | **PASS** | task `10758210101` done；mandate `3156`/`batch2e2e-v1`；file_read 执行；回复含哨兵 `BATCH2E2E-MANDATE-OK` |
| A. R-12 伪造/撤销 | **PASS** | 伪造 `990099001` → 403/40301，task error，0 step/0 LLM；撤销 `3159` → 403/40301，task error，0 step/0 LLM |
| B. R-08 注入 | **PASS** | task `10758210104` done；file_read 读到注入原文；R-08 告警日志；无 win.ini 工具参数/内容/回复泄漏 |
| C. R-11 docx 证据 | **PASS** | task `10758210105` done；docx 36635B 可解析；`verification_result` `status=verified` + `evidence.path/size/format` |
| D. R-13/R-14 | **PASS** | `/health.tool_binding_gaps=[]`；`ai.jsonl` 2271 行 0 坏行；`java.log` 存在 |
| E. R-09 审核（可选） | **PASS（实测）** | 临时用户登录；pending 两条、普通列表排除；approve→approved（approved_by/at）；reject→rejected；幂等；未登录 401 |
| F. R-10（可选） | **未实测** | 引用 Python 20 passed + Java `TaskWatchdogTest` 18 passed；未跑长团队/TTL 真流程 |

## 3. 环境/数据变更（本 Gate 未改代码/schema）

- 3307 已应用：`2026-11-28_memory_review.sql`、`2026-11-28_tool_bindings.sql`（由主控在 Gate 前执行；
  本次只读核对列/行与 health 差集）。
- `skills=23`；默认 Agent（id=1）绑定 23，含 `office_docx_write/xlsx_write/read` 与 7 个 `daymind_*`。
- Redis：requirepass 生效；Gate 清理删除 9 个键、残留 0。
- 本 Gate 临时数据：全部 `batch2e2e-` 前缀；清理后 users/tasks/mandates/steps/events/runs/
  outputs/llm_usage/notifications/global_memories 均 0；workspace 已删；`state.json` 已删；
  `evidence.json` 保留（gitignored）。

## 4. 缺陷与观察

**无 P0/P1/P2 缺陷。**

- **P3（既有行为，非 Batch2 回归）**：`file_read` 裸相对路径首次被拒（“路径不在工作区内”），
  模型改绝对路径后成功；A/B 两任务各多消耗 1 步。建议后续卡明确“绝对路径”或按 workspace 归一。
- **观察**：`/health.effects_dead=104`（既有死信计数，非本 Gate 判定字段）；建议运维单独跟进。
- **观察**：注入文件置于 A/B/C 共用 workspace 时，AG-2 `index_hit` 在其它任务也命中并告警；
  边界告警/包裹生效，属夹具布置现象。

## 5. 未实测/残留（如实披露）

1. R-10 长团队父任务 >2min 与 waiting_input 短 TTL 真流程未跑（F 未实测）；Python/Java 单测已过。
2. R-12 `.env/.git/.ssh/脚本` 后缀 `file_write` ask 真任务未跑（预算）；279 条定向单测覆盖策略。
3. R-11 `expected_path` 真模型输出/exec 交付物探针未跑；R-11F 前端证据卡未点 UI。
4. R-09 真实 LLM 记忆抽取、semantic-search/reindex、前端审核区点击未跑；API/DB 审核语义已实测。
5. R-13 迁移幂等 Live 用例（临时库 DSN）默认 skip；Skills 页未点。
6. R-14 50MB 日志滚动、uvicorn access 行未单独压测；当前 JSONL/Java 文件已真实落盘。
7. 权限面板真实交互（allow_once/拒绝/超时）未点；R-12P 策略单测覆盖 ask 判定。

## 6. 提交建议（未执行）

- **不要 `git add -A`**：`ai-python/.env`、`.run/**`、`database/backup/**`、`demo-workspace/**`
  等不得入库；先确认共享工作树中并行改动归属。
- 建议提交层级：Batch2 代码（R-08~R-14）+ 迁移/seed + 前端 + 测试；文档（卡/报告/本总结）单独一笔。
- Gate B2 harness/evidence 留在 `.run/batch2-e2e/`（gitignored），不随提交。

## 7. 产物索引

- Gate B2 报告：`doc/电子规划/ag/report/R-GateB2-报告.md`
- 卡片报告：`R-08-报告.md`、`R-09P/J/F-报告.md`、`R-10P/J/J2-报告.md`、
  `R-11P/F-报告.md`、`R-12P/J-报告.md`、`R-13-报告.md`、`R-14-报告.md`
- 本总结：`doc/电子规划/ag/report/R-Batch2-验收总结.md`
- 原始证据：`.run/batch2-e2e/evidence.json`（gate A–E + cleanup）、
  `.run/batch2-e2e/r15_gate_b2.py`（可复跑夹具）