# R-Batch3B 规划：Job 交互面、清理与对账

- 日期：2026-11-28
- 基线：`afbf8ed` + Batch3A/2.5 工作树（未 commit）
- 输入：`Agent-Harness-执行面设计.md` §5.3/§6.2/§10、`R-Batch3A-规划.md` §1.2 的 3B 预留
- 定位：把 3A 的 Job 控制面接到前端，并补 spool 清理、启动容器对账、stop 可观测；不启动 H2/H3（账本/自动恢复）

## 1. 范围

| 编号 | 交付 | 验收 |
|---|---|---|
| H3B-F | 前端 `api/job.ts`、`stores/job.ts`、`JobOutput.vue`、TaskDrawer 后台任务区、WS 事件接线 | 单飞轮询/退避/页面隐藏暂停/终态停止；输出游标补拉；取消状态机 |
| H3B-J | Java spool 到期清理；Task stop 等待 Job 终态并写 `stop_error`（观测，不改 Task 状态机） | 到期删除+410；stop 最多等 5s；未确认不声称安全停止 |
| H3B-P | Python 启动对账：扫描 `verbot.managed=true` 容器，只清理 Java 终态/unknown/缺失/租约过期 Job 的容器 | 活跃未过期 Job 绝不误杀；Java 不可用时跳过 |
| H3B-G | Gate 3B：契约/单元/真实 E2E | 见 §4 |

## 2. 关键裁定

| 编号 | 裁定 | 理由 |
|---|---|---|
| B3B-1 | 前端 Job 不塞进 TaskStore；独立 JobStore + `active_jobs` 引用 | 3A 规划 A10；避免任务轮询与 Job 轮询耦合 |
| B3B-2 | 输出正文只走 HTTP cursor；WS 只触发拉取 | 3A 契约；防丢序/断线 |
| B3B-3 | 前端取消状态 `idle→requesting→cancel_requested→cancelled/cancel_failed`；未确认不显示"已安全停止" | 设计 §10.4 |
| B3B-4 | spool 清理由 Java 执行（与输出 API 同侧），只删文件/清 `spool_ref`，不删 Job 行 | 数据审计保留；410 已实现 |
| B3B-5 | Task stop 3B **不改变**现有 best-effort 收口；新增最多 5s 等待 + `stop_error=harness_jobs_not_confirmed` | Task 状态机无 stopping 态；3C 再收紧为确认后收口 |
| B3B-6 | 启动对账只杀"Java 明确终态/unknown/不存在/租约过期"的容器；Java 不可用则跳过 | 多 worker 下防误杀活跃容器 |
| B3B-7 | 3B 不做 retry/tool ledger/自动恢复 | 参数真源与幂等账本未就绪（3C/H2/H3） |

## 3. 卡与泳道

```text
Wave 0（并行，互不抢文件）：
  H3B-F  frontend/**（Job UI/WS/测试）
  H3B-J  backend-java/**（清理/stop 等待/测试）
  H3B-P  ai-python/app/jobs/** + main.py（reconciler/测试）
  B25-01B 真实 E2E 补口（只写脚本/证据/报告，不改业务热文件）

Wave 1：
  服务重启（加载 3B 代码）→ H3B-G 契约/单元/真实 UI/Job E2E → 全量 CI

尾：
  3B 验收总结 + 未实测/决策写入报告
```

## 4. Gate 3B

- 前端：type-check、Vitest；真实浏览器（登录可用时）提交后台命令 → 侧栏出现 Job → stdout 增量 → 取消显示 requesting→cancelled；WS 断线后 HTTP 补拉。
- Java：spool 到期清理（临时文件）、410；stop 等待/`stop_error`；旧 token/租约回归。
- Python：reconciler 不杀活跃容器、杀终态/缺失容器；Java 不可用跳过。
- 全量 CI。
- 真实/模拟边界逐项标注；未实测不冒充 PASS。

## 5. 明确不做

- 公共 retry（需完整参数真源）。
- 工具账本/自动重试/自动恢复（H2/H3）。
- 多 worker 共享 checkpointer/自动恢复。
- 前端 Settings 新页/视觉改版。