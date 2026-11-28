# R-Batch2.5 规划：Batch2 真 E2E 收尾与权限硬化

- 日期：2026-11-28
- 基线：master `afbf8ed`
- 输入：`doc/电子规划/ag/report/R-09*` ~ `R-14*` 的「未实测/残留」、`R-Batch2-验收总结.md`、`doc/audit_2026-11-27/10-remediation-upgrade-plan.md` W3/W4/W5
- 定位：不新增自主性能力；把 Batch2 已交付能力在真实服务/真实模型/真实 UI 上验证，并补 R-12 已知代码缺口
- 纪律：不 commit/push；只改必要文件；每卡报告落 `doc/电子规划/ag/report/`

## 1. 缺口清单（来自报告）

| 来源 | 缺口 | 本批处理 |
|---|---|---|
| R-09F/P/J | 真实后端审核、MySQL 迁移、LLM 抽取、Semantic search/reindex 未测 | 真实迁移 + 审核 API + LLM 抽取；语义检索未实现 → 标 N/A |
| R-10J/J2/P | 20min 长团队任务、waiting_input 24h、Redis TTL、Effect resume、槽收口 | 用 DB/Redis 时间加速验证 TTL/槽；团队长任务做短版真实 E2E；Effect resume 不在本批 |
| R-11P/F | Docker exec E2E、expected_path 提示词、Java 落库/前端卡 | 真实 exec 任务 + 证据事件/UI |
| R-12P | resume 实时 mandate 复核未接线；真实 HTTP 未联调 | **代码接线** + 真实 HTTP + 文件后缀 ask E2E |
| R-13 | 3307 迁移、health 未接线、Skills/运行时目录 | 真实迁移 + health + Skills 页 |
| R-14 | Java 启动、50MB 滚动、uvicorn | 写满滚动测试 + 启动检查 |
| R-03 | permission 默认仍 shadow、无前端权限面板 | enforce 能力覆盖检查 + 真实任务验证 + 决策；权限弹窗真实交互 |

## 2. 关键裁定

| 编号 | 裁定 |
|---|---|
| B1 | R-12 resume 复核只在**副作用执行前**做 Java 实时查询；查询失败 fail-closed，不吞异常 |
| B2 | waiting_input 24h 通过更新 DB 时间戳模拟，不等待真实 24h；记录模拟方法与真实 TTL 常量 |
| B3 | 团队长任务用 3 分钟版本验证父任务心跳与看门狗豁免，不跑 20 分钟 |
| B4 | 语义检索/重排（W3.1）未实现，不在本批伪装为"已验证"；只验证已有治理链路 |
| B5 | enforce 默认切换以真实任务证据为准：若能力覆盖缺口为 0 且只读/写任务均正常，则切默认 enforce；否则保留 shadow 并在报告写明阻塞项 |
| B6 | 前端不新建 Settings 页；"权限面板"指全局 `ToolPermissionDialog` 与计划审核的真实交互 |

## 3. 卡与波次

```text
Wave 1（与 3A 并行，互不抢文件）：
  B25-02 R-12 resume mandate（orchestrator.py 单写者，先于 H3A-P2）
  B25-03 权限 enforce 能力覆盖（permission_policy.py + 测试，不改 config 默认）

Wave 2（3A-P2 合并后）：
  B25-01 真 E2E：R-09/R-10/R-11/R-13/R-14
  B25-04 前端真实交互：权限弹窗/计划审核/证据卡

Wave 3：
  Gate B2.5 + 全量 CI + 验收总结
```

## 4. 门禁

- G1 每卡定向测试；G2 受影响套件；G3 `scripts/ci.ps1 -Fast`。
- G4 真实证据：迁移登记、health、DB 行、事件、WS/UI 截图或 DOM 断言、Java/Python 日志。
- G5 未实测项必须逐条标注；禁止用"单测通过"替代真实 E2E。

## 5. 风险

| 风险 | 缓解 |
|---|---|
| 改坏 resume 审批链路 | 只加实时复核，保留内存标记；审批/取消测试全覆盖 |
| enforce 拦截正常工具 | 先做能力覆盖检查；以真实只读/写任务验证；保留 env 回滚 shadow |
| 模拟 TTL 与真实行为不同 | 报告写明模拟边界；TTL 常量单测覆盖 |
| 团队长任务占用并发槽 | 用短任务 + 手动收尾；Gate 后清理 |
| 前端无 Settings 页 | 只验证现有弹窗，不扩张产品面 |