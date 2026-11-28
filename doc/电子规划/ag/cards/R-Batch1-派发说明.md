# R-Batch1 派发说明（v1.1 · 2026-11-27）

> 依据：`doc/audit_2026-11-27/10-remediation-upgrade-plan.md` v1.1 §0.3/§4/§11。
> 范围：Batch 1 七张卡 R-01~R-07；**不包含** Harness Phase 1（Job/有界输出）与 W3/W7/W8。
> 基线：master `79575f4`（audit 产物未提交，不影响代码）；实施前由主控打 `r-batch1` 标签。
> 纪律：每卡只写自己白名单；`orchestrator.py` / `config.py` / `contracts/**` / `database/**` 单写者串行；不 push、不重启服务、不读 `.env` 值。

## 1. 七张卡与工时

| 卡 | 名称 | 主责 | 工时 | 交付物 |
|---|---|---|---|---|
| R-01 | 工具执行内核（签名/异常/超时/日志） | Python 执行层 | 16h | 代码 + 契约测试 + 报告 |
| R-02 | 计划决策契约（approve/reject/edit + 对账） | 跨端（Java 主笔 + Python/前端） | 20h | 契约 + 三端代码 + E2E |
| R-03 | 安全默认值（Redis/权限/fail-closed） | Python 安全 + Ops | 10h | compose/config/迁移 + 测试 |
| R-04 | 出站客户端 `trust_env=False` | Python 基础设施 | 3h | 统一工厂 + 测试 |
| R-05 | 文档/Help 硬错误 | 文档 + 前端 | 5h | Help/README/索引 |
| R-06 | 最小 CI 门禁 | DevOps/测试 | 16h | `ci.ps1` + `.workflow/ci.yml` |
| R-07 | Harness Phase 0 地基 | Java 控制面 + Python 执行面 | 28h（净增） | 迁移 + 三端基础契约 + 报告 |

## 2. 单写者与串行顺序（核心约束）

`orchestrator.py`（7296 行）与 `config.py` 是热点。**同一时刻只允许一个 Agent 写**，按以下顺序合并：

```text
Python 热文件 Lane P：
  R-07 Python（thread_id/面包屑/usage/mark_dead/PROJECT_PHASE）
    → R-01（工具内核，execute 路径）
    → R-03 Python（权限 fail-closed，2978-2984）
    → R-02 Python（确认/计划状态，await_confirmation/execute/input）
    → R-04（独立文件，可与 P 并行，但不得改 orchestrator/config）

Java Lane J：
  R-07 Java（task_steps.run_id / tasks.stop_* / usage / EventRegistry）
    → R-02 Java（TaskConfirmRequest/Controller/ServiceImpl/WriteTx/callback plan）

契约 Lane C：
  R-07 事件/usage 字段 → R-02 confirm/plan-decision/WS plan_*

前端 Lane F：
  R-05 Help → R-02 PlanReviewDialog/TaskDrawer/Job 引用（仅计划对账）

DB Lane D（schema.sql 单写者）：
  R-07（task_steps/tasks/llm_usage/outputs 索引）→ R-03（tool_permission_requests.reason_code）
  → R-02（tasks.plan_hash/version + task_plan_steps）
  > 后卡只追加自己的迁移；`database/schema.sql` 同一时刻只有一个写者，必须按此顺序 rebase。

Ops Lane O：
  R-03 compose/Redis → R-04（`java_callback.py` 与 R-07 重叠：**R-04 的该文件修改必须在 R-07 合并后**；
  tts/team/wake/daymind 文件可先做）

CI Lane Q：
  R-06 独立，可最先落骨架（只读其余代码）
```

**禁止**：R-01/R-02/R-03/R-07 四个 Agent 同时改 `orchestrator.py`；R-02/R-07 同时改 `TaskServiceImpl.java`；R-03/R-07 同时改 `config.py`；R-04/R-07 同时改 `java_callback.py`；R-02/R-03/R-07 同时改 `database/schema.sql`。冲突时后卡 rebase 到前卡提交，不手工合并同文件的不同 hunk。

## 3. 建议日程（10 天版）

| 天 | Lane P | Lane J | Lane C/F/O/Q |
|---|---|---|---|
| D1 | R-07 Python | R-07 Java | C：R-07 事件；F：R-05；O：R-03；Q：R-06 骨架 |
| D2 | R-01 | R-07 Java 收尾 | O：R-04；Q：CI 收绿 |
| D3 | R-03 Python | R-02 Java 起 | C：R-02 契约冻结；F：R-02 UI 起 |
| D4 | R-02 Python | R-02 Java 收尾 | F：R-02 UI 收尾 |
| D5-6 | 联调 + 修复 | 联调 | 全家桶 E2E |
| D7-8 | E2E 10 例 + 安全回归 | 契约复测 | CI/文档收口 |
| D9-10 | 缓冲/发布演练 | — | 报告与回滚演练 |

> 单写者导致 Python 实际只有 1 条泳道；不要按 4 条 Python 泳道排期。

## 4. 合并门禁（每卡必过）

- **G1 契约**：OpenAPI/Pydantic/Java DTO/前端类型四方一致；`contracts/**` diff 为 additive。
- **G2 定向测试**：该卡白名单内测试全绿；不得靠改测试夹具掩盖签名/行为差异。
- **G3 回归**：受影响套件（Python orchestrator/tools、Java task、前端 type-check）全绿；不跑全量由主控串行。
- **G4 E2E**：Batch 出口 10 条黄金用例（见方案 §6.2）至少 8 条通过；失败项登记。

## 5. 停手条件（任一命中即停并上报）

- 需要改白名单外文件/契约形状/DB 列类型；需要新表（除 R-07 已列）；
- 需要重启 8000/8082/5175/3307/6380 或改 `.env` 值；
- 发现与 Harness 设计冲突（以方案 §11.2 裁定为先，不自行改设计）；
- 测试必须连接真实 LLM/支付/邮件等外部服务才能通过；
- 同一文件出现第二个写者。

## 6. 报告

每卡落 `doc/电子规划/ag/report/R-XX-报告.md`，含：改动清单、契约/迁移、测试原始输出、`git status --short`、未实测项、回滚方式。主控按 §4 门禁验收后统一提交；**不 push**。