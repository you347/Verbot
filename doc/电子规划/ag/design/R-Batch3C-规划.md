# R-Batch3C 规划：工具账本、只读重试与 stop 确认

- 日期：2026-11-28
- 基线：`afbf8ed` + Batch3A/3B/2.5 工作树（未 commit）
- 输入：`Agent-Harness-执行面设计.md` §7/§11.2-11.3、`R-Batch3A-规划.md` §1.2、`doc/autoagent.md` Phase 0（AA-03/AA-04/AA-05）
- 定位：补 H2（工具执行账本/重试）与 3C stop 确认；不启动 H3 自动恢复/L3
- 决策：用户已批准 permission 默认 enforce；3C 作为 Kernel 的安全前置先做

## 1. 范围

| 编号 | 交付 | 验收 |
|---|---|---|
| C3-C | `tool_executions`/`tool_execution_attempts` 契约 + additive 迁移 | 表/索引/API 契约冻结；旧表不动 |
| C3-J | Java 账本内部 API：create/attempt/finish/query，幂等键唯一 | 同键只落一行；并发安全；归属校验 |
| C3-P | Python 账本客户端 + orchestrator 接线（开始/成功/失败/unknown/重试） | 每次工具调用可追溯；Java 不可用时不阻断主链路（可配置 fail-soft） |
| C3-R | Retry policy：只读工具瞬态重试（429/503/连接失败/明确未执行超时）；exec/delegate/MCP 写不重试 | 只读最多 3 次；非幂等/unknown 0 自动重试 |
| C3-S | Task stop 确认语义：等待 Job 确认后再收口；未确认显式失败 | 不假成功；超时/不可用有状态与提示 |
| C3-G | Gate：单测/集成/真实 E2E/CI | 见 §4 |

## 2. 关键裁定

| 编号 | 裁定 | 理由 |
|---|---|---|
| C1 | 账本默认只记录、不改工具行为；`tool_ledger_enabled` 默认 true 但写失败 fail-soft | 先建立可观测真源，避免账本故障阻断主链路 |
| C2 | 重试仅对 `side_effect=none` 且 `retry_mode=transient` 的只读工具开启；默认灰度关 | 副作用工具超时≠未执行；未知结果绝不重试 |
| C3 | 幂等键 `sha256(task_id|run_id|step_order|tool_call_id|tool|args_hash)`，Java 唯一 | 同一次逻辑调用只落一行 |
| C4 | 账本只存 args_hash/脱敏 preview；正文不进 Java | 与 3A A7 一致 |
| C5 | stop 确认：Java 等待该 run 的 Job 全部终态后才 `cancelled`；超时转 `needs_attention`/error，不显示安全停止 | 设计 §6.3；3B 只做观测，3C 收紧 |
| C6 | 不做自动恢复/Effect resume（H3）；unknown 只进人工确认 | 证据不足前不重跑非幂等工具 |

## 3. 卡与泳道

```text
Wave 0（并行，互不抢文件）：
  C3-C 契约/迁移（database/** + contracts/**）
  C3-J Java 账本 API（backend-java/**）
  C3-P Python 账本客户端（app/jobs 或 app/core/ledger.py，不碰 orchestrator）
  C3-R Retry policy（app/tools/spec + safety，不碰 orchestrator）
  C3-S Java stop 确认（TaskServiceImpl/HarnessJobService，单写者）

Wave 1：
  C3-P2 orchestrator 接线（等 C3-P/C3-R）
  C3-G 契约/单元/集成/真实 E2E/CI
```

## 4. Gate 3C

- 账本：同键重复只一行；attempt 状态迁移；Java 不可用 fail-soft；跨用户 404。
- 重试：只读 429/503/连接失败重试≤3；exec/delegate/MCP 写/unknown 0 重试；取消/审批不被重试绕过。
- stop：Job 未终态 → 任务不显示安全停止；Job 终态 → 收口；超时路径可测。
- 真实：一个只读工具瞬时失败重试成功；一个 exec 超时不重试；Task stop + 后台 Job 确认真实链路。
- CI 全绿。

## 5. 明确不做

- H3 自动恢复/Effect resume。
- L3 自动外部写。
- Kernel AA-07+（本批只做前置；契约提案已单独落盘）。
- 第二套 Job/消息队列。