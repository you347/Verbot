# R-Batch2 派发说明（2026-11-28）

> 规划：`doc/电子规划/ag/design/R-Batch2-规划.md`。基线：Batch1 工作树 + 已迁移 DB/Redis auth。
> 纪律：不 commit/push；单写者；每卡报告；Gate B2 前备份。

## 1. 卡与泳道

| 卡 | 内容 | 泳道 | 依赖 |
|---|---|---|---|
| R-08 | 工具结果 untrusted 边界 + 注入检测 | P（orchestrator） | 无 |
| R-09 | 记忆治理：scrub/shared pending/review API/UI | M（memory.py）+ J（Java/DB）+ F | R-09J 契约先冻结 |
| R-10 | 团队父心跳 + waiting_input TTL + checkpoint/status TTL | P（orchestrator）+ J | R-08 |
| R-11 | 验证证据卡 + office/exec 探针 | P（verify 接线）+ J/F | R-08 |
| R-12 | mandate 服务端复核 + file_write 敏感后缀 ask | P + J/契约 | R-10 |
| R-13 | Office/DayMind 绑定 + registry/skills 自检 | S（seed/registry） | 无 |
| R-14 | 最小可观测：结构化日志 + correlation | L | 无 |
| R-15 | Gate B2 真 E2E + 验收总结 | 验证 | R-08~R-12 |

## 2. 单写者顺序

```text
P: R-08 → R-10(Python) → R-12(Python) → R-11(execute 接线，若需)
J: R-09J → R-10J → R-12J → R-11J(如需)
DB: R-09J 的 review_status 迁移（唯一）
F: R-09F → R-11F
S: R-13 可并行
L: R-14 可并行（仅 main.py/logging/logback，不碰 orchestrator）
```

## 3. 波次

- W1：R-08、R-09P、R-09J、R-13、R-11P（仅 verify 模块）、R-14。
- W2：R-10P、R-10J、R-09F、R-11F、R-12J（等 R-10J）。
- W3：R-12P（等 R-10P）、R-15 E2E。
- 尾：CI 全量 + 验收总结。

## 4. 门禁

- G1 单卡定向；G2 受影响套件；G3 `scripts/ci.ps1 -Fast`；G4 Gate B2（真任务）。
- 发现跨卡缺陷：最优方案修复 + 报告登记；超预算则写 `R-Batch2-决策请求.md` 停手上报。
- 所有迁移先备份；不重启现有服务，除非 Gate B2 由主控执行。