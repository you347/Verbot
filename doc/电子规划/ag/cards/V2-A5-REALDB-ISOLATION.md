# V2-A5 · RealDb 测试隔离（P0）— Stage V2 Phase A

- 依据：`AG-V2-PhaseA-派发说明.md` §1/§3；`output/verbot-agent-product-research-2026-11-24.md` §2.2/§9.5。
- 基线：D1-3 合并后的 master。
- 性质：**测试基础设施实现卡（test-only）**；不改生产代码、不碰 dev 库数据、不用 H2 冒充 MySQL。可与任意单写者卡并行。

## 1. 目标

1. **独立测试库**：所有 RealDb 测试连接专用库（默认 `verbot_test`，可用 `VERBOT_TEST_MYSQL_*` 覆盖），并**拒绝**在 `verbot` 等非测试库上运行；连不上时 skip 必须显式计数与报告。
2. **可重复引导**：测试库可由 `database/schema.sql` + 非 rollback 迁移稳定初始化；重复运行不依赖手工前置。
3. **确定性 fixture**：每个测试自建所需 user/agent/task/run/step/mandate/team 数据，使用唯一前缀；`@AfterEach`/`@AfterAll` 清理本测试数据，不 `TRUNCATE` 共享业务表。
4. **槽与并发隔离**：并发槽按测试边界重建；不残留孤儿 `task_slots`；不误删其它测试/真实行。
5. **串行与顺序无关**：默认 JUnit 串行（不启用 parallel）；测试类单独跑、乱序跑、全量跑结果一致。
6. **历史 flaky 类真实执行**：`AgentRunControlRealDbTest`、`TaskDecomposeRealDbCountTest`、`TaskSuperviseSlotTest`、`TaskSuperviseTxProxyTest` 在测试库上有确定性 fixture，**不得因缺 E2E 数据而 assume skip**；必须实际断言。
7. **连续 5 次全绿**：`mvn test` 连续 5 次 0 failure / 0 error；报告每次计数与 skip 清单。

## 2. 非目标

- 不修产品代码；发现生产缺陷 → 停并交主控（附最小复现）。
- 不引入 Testcontainers/H2/新依赖；不要求 Docker。
- 不做 CI 配置/远程流水线；只保证本地可重复。
- 不清空/修复 dev 库 `verbot`（只读校验行数用于证明未污染）。
- 不覆盖非 RealDb 的纯 mock 测试改造。

## 3. 可写白名单

- `backend-java/src/test/**`（所有测试类、fixture、support、test resources）
- `backend-java/pom.xml`（**仅**测试插件/属性，不改依赖版本或生产 profile；若无需改动则不动）
- `scripts/**`（新建测试库引导脚本，如 `scripts/test-db-init.ps1`/`.sh`；不得含明文密码）
- `doc/电子规划/ag/report/V2-A5-报告.md`

**不改**：`backend-java/src/main/**`、`database/schema.sql`、迁移、前端、Python、contracts。

## 4. 动作

### 4.1 测试库支持

- 新建 `RealDbTestSupport`（test-only）：
  - 读取 `VERBOT_TEST_MYSQL_HOST/PORT/USERNAME/PASSWORD/DATABASE`，缺省回落到 `MYSQL_*` 且 database 固定 `verbot_test`；
  - **guard**：database 名必须是 `verbot_test`（或以 `_test` 结尾且显式允许），否则 refuse；
  - 连接后校验关键表存在；缺失时提示运行引导脚本，不自动 DDL（避免误删）。
- 引导脚本：
  - 创建 `verbot_test`（若不存在）；按 `schema.sql` 初始化；按迁移文件名顺序应用非 `_rollback.sql`；可重复执行；
  - 密码从环境变量读，不落盘、不回显；不触碰 `verbot`。
- 报告记录实际库名/版本/表数；不打印密码。

### 4.2 迁移测试类

- 将 RealDb 测试的硬编码 `jdbc:mysql://.../verbot` 替换为 `RealDbTestSupport`；连接失败 skip 时输出原因。
- 四个 flaky 类：
  - `AgentRunControlRealDbTest`：用 fixture 建 user/agent/task/run（终态），按 run_id 反查/越权/404 全断言；不再依赖 E2E task `10714171343`。
  - `TaskDecomposeRealDbCountTest`：fixture 建父子任务/事件，计数前后基于本测试前缀；不依赖全库计数。
  - `TaskSuperviseSlotTest`：每例重建槽（只清本测试 task_id 的 slot/run），断言父占槽/子不占/失败回收；不残留孤儿 slot。
  - `TaskSuperviseTxProxyTest`：真实 Spring 代理 + 测试库；断言事务回滚后无残留。
- 其它 RealDb 类：至少切到测试库；若仍依赖历史 E2E 数据，报告标注 skip 原因，并评估是否补 fixture（不强制本卡全部补齐）。
- 清理：
  - 按测试前缀/ID 删除子表到父表（事件/步骤/输出/run/mandate/task/slot），避免外键失败；
  - 禁止 `TRUNCATE tasks` 等全表操作；禁止删除非本测试前缀数据；
  - 测试结束对比测试库行数，证明无新增残留（允许基线行）。

### 4.3 串行与稳定性

- 不启用 JUnit parallel；如已有全局配置，确保测试套件 `SAME_THREAD`。
- 测试类之间无顺序依赖；单独运行每个 flaky 类 5 次均通过。
- 全量运行 5 次；若失败，保存失败输出与残留行，修复后重新计数（不把前 4 次成功+第 5 次失败算通过）。

## 5. 验收（V-1 ~ V-6）

| # | 判据 | 证据 |
|---|---|---|
| V-1 | 所有 RealDb 连接指向 `verbot_test`；指向 `verbot` 时 guard 拒绝 | 单测/日志 + 配置 diff |
| V-2 | 引导脚本可从空库建出 schema；重复执行幂等 | 脚本原始输出 + 表清单 |
| V-3 | 四个 flaky 类真实执行（0 skip）且单类连续 5 次通过 | 原始测试输出（5 次） |
| V-4 | 全量 `mvn test` 连续 5 次 0 failure/0 error | 5 份汇总（tests/failures/errors/skips） |
| V-5 | 测试库无本测试残留行；dev 库行数前后不变 | 前后 COUNT 证据 |
| V-6 | 生产代码/迁移/前端/Python 零改动 | `git status --short` + `git diff --stat` |

## 6. 测试与停手

- 受控环境：MySQL 3307 可用；若测试库无法创建（权限/端口），停并交主控，不以 skip 冒充通过。
- 全量 5 次测试耗时较长，卡内可先跑定向与单类 5 次，全量由主控串行执行；报告必须明确哪些是卡内跑的、哪些留主控。
- 停手：需要改生产代码/迁移、需要新依赖/Docker、需要清 dev 库、需要真实密钥、发现产品缺陷 → 停并贴最小复现。
- 报告：测试库引导步骤、fixture/清理矩阵、5 次结果、skip 清单、未实测项（不同 MySQL 版本/时区/权限）。