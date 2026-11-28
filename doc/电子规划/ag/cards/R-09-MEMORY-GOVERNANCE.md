# R-09 · 记忆治理（scrub + shared 审核）

- 依据：A2-04/A4-06；方案 v1.1 W3.2。
- 泳道：R-09P（memory.py）、R-09J（Java/DB）、R-09F（前端 Memory 审核）。
- 依赖：R-09J 先冻结 API/迁移；P/F 按其接口实现。

## 目标
1. 记忆抽取前/落库前 `scrub_secrets`（密钥/密码/token/Authorization/银行卡/身份证模式），命中丢弃并审计；条数 ≤5、单条 ≤500 字。
2. `global_memories` 增加 `review_status(pending/approved/rejected)`、`approved_by/at`；AI 抽取写 pending，召回/展示只读 approved；手动添加默认 approved。
3. Java 提供 owner-only 审核 API（list pending/approve/reject）；前端 Memory 页可审核；旧行迁移为 approved（历史数据不丢）。
4. 不实现召回检索（W3.1 另卡）。

## 设计
- DB：`2026-11-28_memory_review.sql` + rollback + schema.sql；旧行 `approved`，AI 新行 pending。
- Python `memory.py`：`_build_extract_prompt` 明确禁止密钥；`extract_and_store_memories` 先 scrub；`_store_shared_memories` 写 pending；长度/条数截断；审计日志只记类别/长度。
- Java：`memory` 包 controller/service/mapper/DTO 加审核查询/决定；owner 校验；旧接口兼容。
- 前端：`Memory.vue` 增加 pending 审核区（批准/拒绝），只显示 approved 于现有列表；type-check/vitest。
- 契约：`contracts/openapi/java-api.yaml` additive。

## 可写
`ai-python/app/core/memory.py`、`ai-python/tests/test_memory_governance.py`；`backend-java/src/main/java/com/verbot/memory/**` 与测试；`database/schema.sql` + 迁移；`contracts/openapi/java-api.yaml`；`frontend/src/views/Memory.vue` + api/store + tests；报告 `R-09P/J/F-报告.md`。
**不改**：orchestrator（召回另卡）、tools、权限、计划、thread_id。

## 陷阱
- 不能把历史 shared 记忆全部 pending（用户看不到）；迁移默认 approved。
- scrub 不能误删正常中文文本；模式保守 + 测试。
- 审核 API 必须 owner-only；越权 404。
- 抽取失败 fail-soft，不影响任务。
- 迁移 additive；rollback 只删新列。
- 前端只读 approved，pending 在审核区。

## 验收
- 敏感样本（sk-、密码、Bearer、身份证）不落库；正常偏好落库；条数/长度上限。
- pending 不出现在普通列表；approve 后出现；reject 不出现。
- Java/前端定向测试；迁移 up/down 临时库通过；报告含证据。