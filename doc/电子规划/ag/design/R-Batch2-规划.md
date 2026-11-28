# R-Batch2 自主执行规划（2026-11-28 · 3 小时窗口）

> 输入：`doc/audit_2026-11-27/10-remediation-upgrade-plan.md` v1.1（W2.5/W3.2/W4/W5/W2.4）、Batch1 验收总结、`doc/autoagent.md`（由另一 Agent 维护，20 分钟轮询；出现后按最新内容调整优先级）。
> 基线：master `79575f4` + Batch1 工作树（未 commit）；服务已迁移并运行新代码。
> 纪律：不 commit/push；每卡报告落 `doc/电子规划/ag/report/`；共享文件单写者；DB 迁移 additive + 备份；Gate B 需真实服务时先备份。

## 1. 范围与优先级（按 ROI）

| 序 | 卡 | 审计来源 | 价值 | 预算 |
|---|---|---|---|---|
| 1 | R-08 工具结果信任边界 | A2-03/A4-02/A4-05 | 阻断注入进指令面 | 10h |
| 2 | R-09 记忆治理（脱敏 + shared 审核） | A2-04/A4-06 | 防持久化注入/密钥 | 12h |
| 3 | R-10 团队/等待治理 | A2-05/A2-16/A6b-04 | 防误杀/永久挂起 | 8h |
| 4 | R-11 验证证据卡 + exec 探针 | A1-08/A2-19/A6b-06 | "做完"有证据 | 10h |
| 5 | R-12 mandate 复核 + file_write 敏感后缀 ask | A3-03/A4-03 | 纵深防御 | 10h |
| 6 | R-13 工具绑定自检（Office/DayMind） | A5-01/A2-09 | 能力可达 | 4h |
| 7 | R-14 最小可观测（结构化日志/correlation） | A6a-07/A6b-34 | 故障定位 | 8h |
| 8 | R-15 Gate B2 真 E2E | 验收 | 证据 | 4h |

> 不纳入本窗口：记忆召回检索（W3.1，需 embedding 成本/评测）、指标告警/容器化（W6/W7）、Harness Phase 1。

## 2. 泳道与顺序

```text
Lane P（orchestrator.py 单写者）：
  R-08 → R-10（Python 心跳/等待钩子）→ R-12（mandate 调用/文件后缀 ask）→ R-11（若需 execute 接线）

Lane M（memory.py）：
  R-09P（scrub/长度/shared pending）——可与 P 并行

Lane J（Java/契约/DB）：
  R-09J（global_memories review_status + 审批 API）→ R-10J（watchdog/agent status TTL）→ R-12J（mandate 查询端点）

DB Lane：
  R-09J 的 review_status 迁移（唯一，additive）

Lane F（前端）：
  R-09F（Memory 审核入口）→ R-11F（验证证据卡）

Lane S（seed/registry）：
  R-13（Office/DayMind binding + 启动自检）——独立

Lane L（日志）：
  R-14（Python JSON 日志 + Java logback/MDC）——独立

Gate：
  R-15（E2E）在 R-08/R-09/R-10/R-11/R-12 合并后执行
```

## 3. 三波执行（目标 3 小时）

| 波 | 并行单元 | 目标 |
|---|---|---|
| W1（~50min） | R-08（P）、R-09P（M）、R-13（S）、R-14（L）、R-09J（J，DB+Java）、R-11P（verify 模块，不碰 orchestrator） | 五条独立车道落地 |
| W2（~50min） | R-10P/J（等 R-08）、R-11F（前端证据卡）、R-09F（Memory 审核）、R-12J（mandate 端点，等 R-10J） | 主链治理与前端接线 |
| W3（~40min） | R-12P（等 R-10P）、R-11 接线（若需）、R-15 E2E | 收口与真实验证 |
| 尾（~20min） | 全量 CI、Gate B2、Batch2 验收总结 | 审查文件 |

## 4. 门禁

- G1 单卡定向测试；G2 受影响套件；G3 `scripts/ci.ps1 -Fast`（两段/隔离策略已固化）；G4 Gate B2 真 E2E。
- 每卡报告含：改动、测试原始输出、未实测、回滚方式。
- 发现新缺陷：按最优方案修复并登记报告；若跨卡/跨端超出预算，停并写 `R-Batch2-决策请求.md`。

## 5. 与 autoagent.md 的联动（2026-11-28 09:58 已读取）

`doc/autoagent.md` 是《AutoAgent 自主性升级总体报告》（L1+ → L2 → L3，AA-01~AA-22）。本 Batch2 与它的关系：

- **Phase 0（耐久执行：JobStore/Spool/Tool Ledger/fencing）**：已在 v1.1 的 Harness Track H 定义（H1~H3），不在本 3 小时窗口；本窗口的 R-12（mandate 复核）、R-10（心跳/租约）为其前置安全点。
- **Phase 1（Autonomy Kernel：goals/inbox/outbox/policies）**：是新增大工程，需先冻结 `agent_goals/agent_inbox/agent_outbox/agent_policies` 契约与表；3 小时窗口**不启动**，避免半成品。本窗口的 R-08（不可信数据）、R-09（记忆治理）、R-10（团队/等待）、R-11（验证证据）正是 Kernel 的前置底座。
- **Phase 2/3（目标循环/记忆分层/L3 灰度）**：更后；本窗口不涉及。
- 若 `doc/autoagent.md` 后续更新：按 §6 的轮询规则读取，优先插入"契约/安全/数据治理"类需求；不因新想法破坏单写者与已验收的 Batch1。

## 6. 与 autoagent.md 的联动

- 每 20 分钟检查 `doc/autoagent.md` 的存在与 mtime；如出现新需求：
  1. 先读全文，提取"必须/禁止/验收"；
  2. 在不破坏当前单写者的前提下插入或替换 Wave 任务；
  3. 在 `R-Batch2-验收总结.md` 记录采纳/不采纳理由。
- 若 3 小时内未出现，结束时不阻塞，按本规划交付。