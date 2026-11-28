# R-Batch3A + Batch2.5 验收总结（审查文件）

- 日期：2026-11-28
- 基线：master `afbf8ed`
- 性质：自主窗口产出；**未 commit / 未 push**，等待审查
- 规划：`doc/电子规划/ag/design/R-Batch3A-规划.md`、`R-Batch25-规划.md`、`R-Batch3B-规划.md`
- 下一阶段提案：`doc/电子规划/ag/design/AA-Kernel-契约冻结提案.md`（仅设计，未实现）

## 0. 结论（先看这里）

- **3A/3B/2.5 已交付并通过**：最终全量 CI PASS 503.3s；Job E2E 14/14；真实 Docker 清理/对账、真实浏览器 Job UI（列表/增量/取消/410）均 PASS。
- **关键修复**：Java 409 异常优先级、Gate 异步轮询、close 态 503 快速失败、`/output` 硬规则提示、Python 3.14 TestClient 原生崩溃隔离。
- **未实测**：WS 断线补拉、Task stop+运行中 Job 真实等待、R-10 团队长任务、R-12 `.env` 真实 enforce ask、多实例清理/对账。
- **决策**：permission 默认已切 `enforce`（真实 `.env` ask + 普通写 allow 验证）；下一阶段 3C/H2 开始，Kernel 提案保留。**未 commit/push**。

## 1. 交付概览

### 1.1 Harness 3A（Job 控制面地基）

- 契约：`harness_jobs` 表/索引、10 条公共/内部 API、9 个 canonical `job_*` 事件、`job_status/job_output_available/task_status` WS、Java/Python 配置键。
- Java：实体/Mapper/Service/公共与内部 Controller、claim 单赢家 + fencing + 租约 + 配额、取消状态机、输出游标（UTF-8/410）、事件投影、租约清扫、Task stop 级联、异常映射（409 修复）。
- Python：流式 Docker runner（label、Popen、64KB drain、10/20MB 配额、truncated、真实 kill）、共享 spool（request.json/UTF-8 游标）、JobManager（提交/claim/心跳/取消/超时/结果/WS）、`code_exec/shell_exec background=true`。
- 开关默认关闭；同步路径未变。

### 1.2 Batch2.5（真 E2E 与硬化）

- R-12 resume 实时 mandate 复核接线（B25-02）。
- 权限能力覆盖 24/24、矩阵 102 例、shadow/enforce 对照（B25-03）。
- UI 真实：计划审核、权限弹窗、file_write 证据卡、Memory pending 审核（B25-04）。
- 真实 HTTP mandate、exec 探针、50MB 轮转、迁移/health（B25-01）。
- 发现并修复/提示：沙箱 `/output` 路径规则（system prompt + 工具描述）；Java 409 异常优先级；Gate 脚本异步轮询。

## 2. 关键证据

```text
Gate 3A E2E: PASS=14 FAIL=0
  success / cancel / timeout / lease-unknown / stale-token(409)
Java: HarnessJob* 53 + EventRegistryContract 2 通过
Python: P2 合并回归 350 passed, 1 skipped
check_contracts.py: FAIL=0（WARN 8 既有）
B25-04: 计划审核/权限弹窗/证据卡/Memory 审核 PASS（16 张截图）
B25-01: mandate HTTP active=true；exec 探针 7 字段；50MB 轮转主文件+备份
```

CI：见 §4。

## 3. 未实测 / 残余

| 项 | 状态 |
|---|---|
| 公共 Job API 真实 JWT（取消/输出） | **PASS**（真浏览器 UI 取消/输出，走用户 JWT） |
| WS `job_status/job_output_available` 真实推送 | 未实测；builder/枚举测试覆盖 |
| kill 未确认真实 Docker 注入 | 单测覆盖 |
| 服务重启孤儿容器清理 | **PASS**（3B reconciler 真实 Docker） |
| Task stop 等待 Job 确认 | 3B 只做 5s 观测 + stop_error；确认后收口仍待 3C |
| Job retry / tool ledger / 自动恢复 | 3C/H2/H3 |
| R-09 真实 LLM 抽取 | **PASS**（B25-01B：pending/secret 丢弃/上限） |
| R-09 语义检索 | N/A（未实现） |
| R-10 agent TTL / waiting_input 24h | **PASS**（真实 Redis 90s；TTL 时间戳模拟） |
| R-10 团队长任务 | 未实测 |
| R-11 完整任务 expected_path | **PASS**（真实 goal 任务 verified + evidence） |
| R-12 撤销后 resume | **PASS（DB 模拟撤销 + 内部通知）** |
| R-12 `.env` ask 真实任务 | 未实测（shadow 不弹；策略函数 ASK） |
| permission 默认 enforce | **已切 enforce**（真实 `.env` policy ask + 普通写 allow） |
| Gate 超时 Job 一次 duplicate result 409 日志 | P3 待观察；最终状态/事件唯一 |

## 4. CI

3A Gate CI：PASS 502.8s（Python 423.6s / Java 53.3s / Frontend 18.8s）。
3B Gate CI：PASS 503.5s（Python 424.9s / Java 52.8s / Frontend 18.6s）。
最终 CI（含 503 快速失败修复）：**PASS 503.3s**（Python 424.5s / Java 52.9s / Frontend 18.5s / Migrations 0.2s）。

## 5. 需要你决策

1. **permission 默认 enforce**：已完成真实 `.env` policy ask + 普通 file_write allow，默认已切 enforce；回滚 `AG_PERMISSION_ENFORCE_MODE=shadow`。
2. **下一步主线**：3C（H2 工具账本/重试/恢复、Task stop 确认）与 AutoAgent Kernel（AA-07~AA-12）二选一/并行；3A+3B 已提供 Job 控制面/spool/对账/UI，Kernel 耐久执行前置已具备；H2 是外部副作用安全前置。
3. **剩余未实测**：R-10 团队长任务、R-12 `.env` 真实 ask（shadow）、前端 WS 断线、Task stop+运行中 Job 真实等待、多实例清理/对账。

## 6. 回滚

- Java：`VERBOT_HARNESS_JOBS_ENABLED=false`（默认）；Python：`HARNESS_JOBS_ENABLED=false`（默认）；新表保留。
- 权限：默认 `enforce`；回滚设 `AG_PERMISSION_ENFORCE_MODE=shadow`。
- 3A 后台开关关闭时创建 Job 503，同步工具不受影响。

## 7. 工作树

- 未 commit/push；改动含契约、DB 迁移、Java/Python/前端（Batch1/2 已有）+ 本轮 3A/2.5 文件。
- 建议审查顺序：本文件 → `H3A-G-报告.md` → `B25-G-报告.md` → 各卡报告 → `git diff`。
## 8. 5 小时续跑（3B + B25 补口）进展

- **H3B-P 已完成**：`app/jobs/containers.py`、`reconciler.py`、Manager 启动/周期对账；26 定向 + 171 回归通过；真实 Docker 验证：创建无 Java Job 的 `verbot.managed=true` 容器 → 启动 Manager 后被清理（`docker ps` 为空）。
- **H3B-J 已完成**：spool 到期清理（仅终态+到期+ref 非空，删除目录/清 ref/保留行）、Task stop 最多等 5s 并写 `stop_error=harness_jobs_not_confirmed`；定向 150 项 0 失败；真实定时/真实 stop 未实测。
- **H3B-F 已完成**：`api/job.ts`、`stores/job.ts`、`JobOutput.vue`、WS 接线；712 前端测试 + 真浏览器列表/增量/取消/410 PASS。
- **B25-01B 已完成**：R-09 真实 LLM 抽取 PASS（secret 整条丢弃/上限/pending）；R-10 agent TTL=90s、waiting_input 25h 时间戳模拟 PASS（cancelled+通知+checkpoint 6→0）；R-11 完整 goal 任务 expected_path PASS（verified+evidence+19B 文件）；R-12 撤销后 resume PASS（approve 被拒/error/checkpoint 0）；`.env` 真实 ask 因 shadow 未实测。
- 服务已恢复正常（8082/5175/8000），Harness 默认关闭；demo 密码哈希已恢复；未 commit/push。

## 9. 3B（Job 交互面/清理/对账）结果

| 项 | 结果 |
|---|---|
| H3B-F 前端 Job UI | 完成；`type-check`/`type-check:tests`/`test:run` 全绿（45 文件 / 712 tests）；**真浏览器 PASS**：后台任务 20+、JobOutput 页签/自动滚动、清理后 410、运行中增量（24→48B）、真实取消（已安全停止）；证据 `evidence/h3b-03/`；demo 临时密码已恢复 |
| H3B-J Java 清理/stop | 定向 150 项 0 失败；真实 3s 周期清理：终态+到期 Job 文件删除、`spool_ref=''`、行保留；stop 等待/`stop_error` 单测覆盖 |
| H3B-P Python 对账 | 26 定向 + 171 回归；真实 Docker：无 Java Job 的受管容器在 Manager 启动后被清理；活跃 Job 不杀 |
| Job 回归 | `gate3a_e2e.py` 14/14 PASS；唯一 409 为脚本故意 stale-token 测试，非双报 |
| 全量 CI | **PASS 503.3s**（含 503 快速失败修复；Python 424.5s / Java 52.9s / Frontend 18.5s / Migrations 0.2s） |

### 3B 未实测

- 真浏览器 WS 断线重连/补拉（Job UI 列表/增量/取消/410 已真浏览器 PASS，但本轮 Manager 用 noop WS）。
- Task stop + 运行中 Job 的真实 5s 等待（单测/RealDb）。
- 多实例并发清理/对账。
- 公共 JWT 取消/输出 HTTP。
- 前端 >50 条 Job 分页。

### 决策点（写入报告供审查）

1. **permission 默认**：保持 `shadow`。覆盖缺口 0、真实任务在 shadow 下运行；`B25-01B` 真实 `.env` 写入未弹 ask（策略函数 ASK 有证据）。建议下一窗口用受控 enforce 进程跑只读/写/exec 三任务后再切默认。
2. **下一步**：3C（H2 工具账本/重试/恢复）与 AutoAgent Kernel（AA-07~AA-12）二选一/并行；3A+3B 已提供 Job 控制面、spool、对账与 UI，Kernel 的耐久执行前置已具备；H2 仍是副作用安全的前置。
3. 3B 真实 UI/stop 缺口可在同一环境用可用测试账号补齐，不需要改代码。

## 10. 用户批准后的续跑（2026-11-28）

- **permission 默认已切 enforce**：真实 E2E `.env` policy ask + 普通 file_write allow；`test_config` 默认断言更新；最终全量 CI **PASS 522.1s**（含 enforce 默认）。
- **C3/H2 已启动**（Kernel 前置）：
  - C3-R 只读重试策略完成：98 项测试，四类错误/策略/退避/取消回调；未接线。
  - C3-P 工具账本客户端完成：22 项 fake transport 测试；默认开关 false、fail-soft；未接线。
  - C3-C 契约/迁移、剩余 E2E 进行中；C3-J 待契约完成后派发。
- 下一步：C3-J Java 账本 API → C3-P2 orchestrator 接线 → 3C Gate；Kernel AA-07+ 待 C3/H2 稳定后启动。

## 11. 剩余 E2E 补测（E2E-REM）

| 项 | 结果 |
|---|---|
| R-12 `.env` enforce | **PASS**：policy ask（reason_code=policy）+ 普通写 allow；`gate_enforce_e2e.py` |
| 多实例对账 | **PASS**：两 Manager 各跑一次，孤儿仅清一次，活跃 Job 容器不误杀 |
| Task stop + Job | **PASS（单测 9/9）**；真实 HTTP stop 因无 JWT 未测 |
| WS 断线重连 | **PASS（前端编排单测 7/7）**；真实断线无合法 ticket 未测 |
| R-10 团队长任务 | **N/A**：`ag_team_enabled=false`，未开启团队功能 |

证据：`doc/电子规划/ag/evidence/e2e-rem/`；报告：`E2E-REM-报告.md`。
边界：内部许可接口（测试脚本）不回写 Java 许可行；生产 UI 经 Java 回执更新。

## 12. 3C/H2（工具账本/只读重试）进展

- C3-C 契约/迁移：tool_executions/attempts 已应用 verbot+verbot_test；5 内部端点/2 事件。
- C3-J Java：31 项测试全绿（RealDb 13）。
- C3-P/R/P2 Python：22 + 98 + 20 测试 + 317 回归；开关默认 false；真实 Java 联调与真实任务账本行 PASS。
- 修复：C3-P 原 16 位 args_hash 与 Java 64 位契约不符（400），已改完整 SHA-256。
- 残余：只读重试仅单测；stop 状态机未改；账本取消路径可能停留 running（fail-soft）。
- 3C/P1 最终 CI：**PASS 525.1s**（Python 427.9s / Java 69.8s / Frontend 19.8s / Migrations 0.2s）。

## 13. P1 缺口补测（2026-11-28）

- **Task stop + 运行中 Job（真实）**：`scripts/gate_p1_stop_ws.py` 8/8 PASS。
  - 已确认：Job running → Task stop → 2.45s 内 Job cancelled；
  - 未确认：无 Manager 的 running Job → 5.09s 等待 → `stop_error=harness_jobs_not_confirmed`；
  - Python stop 404 为夹具（无真实 Python 任务上下文）的预期边界；`stop_confirmed_at` 仍 null，不伪造安全停止。
- **WS 真实断开重连**：两次 `POST /api/v1/ws-ticket` + `ws://...?ticket=` 连接均成功（一次性 ticket、Origin 校验通过）；前端 store 重连逻辑由 7 项单测覆盖。
- **R-12 `.env` enforce**：策略 ask + 普通写 allow 复测 PASS。
- **团队长任务**：N/A（`ag_team_enabled=false`），未开启团队功能。
- **真实 429/503 网络重试**：仍未做真实网络注入；C3-R/P2 单测覆盖分类/退避/上限。
- **3C 硬化**：取消/撤权/越界路径新增 best-effort 账本收口（2s），新增测试通过。
- **开关状态**：permission 默认 enforce；Job/Harness、工具账本、只读重试默认关闭；测试时临时开启。
