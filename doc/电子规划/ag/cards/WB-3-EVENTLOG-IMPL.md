# WB-3 · AG-6 事件日志实现（Java canonical + 只读投影 + Python 语义事件）

- 设计真源：`ag/design/AG-6-事件日志与投影.md`（v1，待 L1 批准）。
- 依赖：W-D3（L1 变更批准：AG-6 D1-D9）。**未批准前本卡只允许 WB-3a 决策包，不得改 contracts/DB。**
- 目标：让「权限决定 / clarify Q&A / steer 生效 / 写后校验 / checkpoint 中断恢复」进入可回放证据链，而不是只活在 WS/进程内。

## 1. 目标 / 非目标

### 目标

1. **WB-3a 决策包**：把 AG-6 §10.1 的 D1-D9 变成签字版；补齐迁移影响面（`task_events` 同时是排队真源）。
2. **WB-3b Java canonical**：
   - `task_events` additive 升级（事件 ID/stream/seq/session/agent/correlation/schema_version/occurred_at）；**不改既有列类型/语义**；
   - `task_event_streams` 计数器（按 stream 分配单调 seq）；
   - `POST /api/v1/callback/events` 批量上报（幂等 event_id、单批事务、16KB 上限、关键事件 fail-closed）；
   - 业务事件与业务写入同事务落库（任务/消息/步骤/工具结果/产出/run/成本）；
   - D6：用户消息落库（`write-user-message=true` 或补业务写入）；D7：clarify Q&A 补 `conversation_logs`。
3. **WB-3c 投影**：只读 `GET /api/v1/sessions/{id}/events`、`GET /api/v1/tasks/{id}/events`（游标分页）；Java 导出 JSONL 给 `product_eval`（D3 建议）。
4. **WB-3d Python 语义事件**：permission request/decision、clarify Q/A、steer accepted/applied/rejected、verification result/blockers、checkpoint interrupt/resume 经既有 `java_callback` 上报；只存引用/短证据，不存全文。

### 非目标

- 不新增 WS 事件、不改 12 个既有事件字段/语义；
- 不把事件日志变成第二状态机；不做回写业务表的“投影修复”；
- 不做前端审计页（Wave C/UI 卡）；
- 不迁移历史数据（除非设计要求且单独批准）。

## 2. 关键风险与前置检查

1. `task_events` 现为**运营排队真源**（`task_id NOT NULL`, `event_type`, `payload`, `actor`，181 行）；升级前必须核对 `TaskDispatchQueueScanner` 的查询/索引，additive 列不得改变其语义与性能。
2. seq 行锁热点：按 stream 分散；批量上报按事件顺序单事务；冲突重试策略需明确。
3. 事件写失败：关键事件（权限决定/校验阻断/run 终态）fail-closed；非关键 best-effort（AG-6 D5）。
4. 大 payload：>16KB 拒绝；正文只在既有账本（tool_result_events/outputs）并以 `event_ref` 引用。
5. 权限：事件含 args 时按白名单裁剪（路径可留，命令原文需脱敏/截断）。

## 3. 工作项与顺序

```text
WB-3a 决策包（无代码）
  → 用户批准 W-D3
  → WB-3b Java schema + callback + 业务事件（串行，唯一写 database/contracts）
  → WB-3c 投影/导出（依赖 3b）
  → WB-3d Python 语义事件（依赖 3b endpoint；只改 java_callback + emit 点）
```

## 4. 可写白名单

- `database/**`（migration + schema）、`contracts/**`（events/回调契约，仅批准后）
- `backend-java/**/callback/**`、`backend-java/**/event/**`（新建 event 包）、对应测试
- `ai-python/app/services/java_callback.py`、明确列出的语义 emit 点、对应测试
- `doc/电子规划/ag/design/AG-6-事件日志与投影.md`（仅状态/决策记录更新）
- `doc/电子规划/ag/report/WB-3-报告.md`
- 不改前端、不改 SE-5/6/7 逻辑、不改 WS 事件。

## 5. 验收

| # | 判据 | 证据 |
|---|---|---|
| V-1 | D1-D9 决策记录；迁移影响面（排队扫描器）核对 | 决策段 + 代码检索 |
| V-2 | migration 在 3307 实库应用可回滚；表数量契约同步 | 应用日志 + 表清单 |
| V-3 | 批量上报：重复 event_id 幂等、seq 单调、16KB 拒绝、关键事件 fail-closed | Java 测试 + 原始输出 |
| V-4 | 一次真实任务的 session/task 事件可查询、顺序可回放 | task_id + 查询输出 |
| V-5 | Python 语义事件：permission/clarify/steer/verification/checkpoint 各至少 1 条 | 回调测试 + task_id |
| V-6 | 无新增 WS 事件；`contracts/ws/events.md` 零改动 | git diff |

## 6. 停手

- W-D3 未批准 → 只做 3a，不改 contracts/DB；
- 迁移会改变排队扫描器语义/性能或需改既有列 → 停；
- 需要新依赖/新服务/密钥 → 停；
- 与并行线 Java 文件冲突 → 停，贴冲突点；
- 事件正文超过 16KB 或需存敏感原文 → 停，改引用。