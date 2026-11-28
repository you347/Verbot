# B25-01 Batch2 真 E2E 补齐（R-09/10/11/13/14）

## 目标

在真实 Java/Python/MySQL/Redis/前端上补齐 Batch2 报告的未实测项；只产出证据与小修，不扩张功能。

## 允许修改

- `doc/电子规划/ag/report/B25-01-报告.md`
- `doc/电子规划/ag/evidence/b25-01/**`（命令输出、查询结果、截图路径清单）
- `scripts/verify_b25_01.py`（可选，只读/查询/构造测试数据，不写业务代码）
- 发现明确小缺陷时：只改非热文件并单独登记；热文件（orchestrator/config/exec_tools）不改，写决策请求

## 禁止修改

- `backend-java/**`（除必要测试数据？不，禁止）、`ai-python/**`、`frontend/**`
- 不删库、不 drop 表、不改 `.env`、不 commit/push
- 不把单测结果冒充真实 E2E

## 前置

- 服务运行：Java `:8082`、Python `:8000`、前端 `:5175`、MySQL `:3307`、Redis `:6380`
- 先做 DB 备份；迁移只读检查；不重启服务，除非报告写明并等待主智能体统一重启

## 任务与证据

### R-09 记忆治理

1. 检查 3307 上 `global_memories` 是否有 `review_status/approved_by/approved_at`；`schema_migrations` 是否登记 `2026-11-28_memory_review.sql`。
2. 真实调用 shared 记忆写入 → `pending`；Java owner-only 审核 API 批准/拒绝；DB 状态变化；非 owner 403/404。
3. 真实 LLM 抽取一次（若当前任务链路可触发）；记录抽取值与 scrub 结果；无法触发则标记"未实测"并说明门槛。
4. Memory 页能列出 pending 并审批（可交给 B25-04，但本卡至少给 API/DB 证据）。
5. 语义检索/重排未实现：明确写 N/A，不伪造。

### R-10 团队与等待

1. `agent:status` Redis Hash TTL=90s；刷新后 TTL 续期。
2. `waiting_input` 24h：通过更新 DB 时间戳模拟到过期（记录 SQL），触发 `TaskWatchdog`，验证任务收口 + checkpoint 清理；注明"模拟，未真实等待 24h"。
3. 团队父任务心跳：跑一个 3 分钟团队任务（或最短可行真实团队任务），观察父 run 心跳与看门狗豁免；记录 task_runs/日志。
4. 任务终态后 task_runs 槽释放、无永久占用。

### R-11 验证证据

1. 真实任务：`shell_exec` 创建文件并声明 `expected_path`；验证 verification 事件含 `reason/evidence`，Java 落库，前端证据卡可见（UI 可交 B25-04）。
2. 若模型不传 `expected_path`，记录工具 schema 是否暴露该参数与提示词缺口；只报告，不改 orchestrator。
3. `failed` 验证阻断、`unverified` 默认阻断的现有行为抽测。

### R-13 工具绑定

1. 检查 `2026-11-28_tool_bindings.sql` 是否已登记 3307；重复执行验证幂等（只读式）。
2. Java 重启后 `/health.tool_binding_gaps=[]`（若需重启，报告写明）。
3. Skills 页展示 Office/DayMind 技能与 demo 绑定；记录 API/DB/UI 证据。

### R-14 可观测

1. Python `RotatingFileHandler` 50MB×5：用临时路径写满触发滚动，校验文件数/大小；不污染生产日志。
2. Java 启动日志按 logback 产出；MDC 字段存在。
3. uvicorn 启动日志与 `.run/logs/ai.jsonl` 正常。

## 输出

- `B25-01-报告.md`：逐项 结论（PASS/FAIL/N/A/未实测）+ 命令 + 原始输出摘要 + 证据文件路径。
- 任何 FAIL 给出根因、影响、建议修复卡；不擅自扩大改动。

## 完成定义

- 每项都有证据或明确未实测原因；不把"代码存在"当"功能通过"。