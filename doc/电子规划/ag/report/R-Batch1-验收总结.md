# R-Batch1 验收总结（2026-11-28）

> 范围：审计修复方案 v1.1 Batch 1（R-01~R-07）+ Gate B 发现的两个修复（P1 计划 edit 严格门禁、P2 TTS 通知假失败）。
> 基线：master `79575f4` + 本工作树；**未 commit / 未 push**。
> 环境：Python 8000（P4）、Java 8082、Vite 5175、MySQL 3307、Redis 6380（requirepass 已启用）。

## 0. 结论

**Batch 1 代码与真 E2E 通过，可交付评审。**

- Gate A：契约 FAIL=0；Python 1978 passed / 14 skipped / 3 live-deselected；Java 全量（含 RealDb）通过；前端 660 passed + type-check。
- Gate B：Redis 认证、goal 文件、goal 工具异常、plan approve、plan reject、plan edit（严格只读）全部 PASS；Office/G 与 NO_PROXY 真任务未实测（见 §6）。
- CI：`scripts/ci.ps1 -Fast` **PASS，485.6s / 15min**（主套件 1632 + 16 个 TestClient 文件隔离 + Java + 前端 + 契约/密钥/迁移）。
- 发现并修复 2 个 Gate B 缺陷：**P1 计划 edit 不约束执行**（F 首跑失败 → strict 门禁 → F2 PASS）；**P2 TTS 通知误落库**（每个 done 任务假 400 → 修复后真任务通知全 200）。

## 1. 七卡状态

| 卡 | 状态 | 核心证据 | 已知未实测 |
|---|---|---|---|
| R-01 工具内核 | **完成** | 签名契约测试 10；tool kernel 19；244 定向；E2E B/C：文件真实落盘、工具异常任务 done 非 error | Office 大文件期间 WS 心跳计时未做；真 MCP/DayMind 超时未实测 |
| R-02 计划契约 | **完成** | Java 288 定向；Python 32+8+40；E2E D approve / E reject / **F2 edit**；hash 跨语言一致 `c6e6…c07f2` | F 首跑暴露 P1 已修；真 UI 弹窗交互未点 |
| R-03 安全默认值 | **完成（代码+配置）** | Redis 无密码 NOAUTH/带密码 PONG/6 模块；shadow/no_context/timeout reason 18+170 单测；reason_code 迁移+100 Java 测试 | V-5 真实 API/DB 断言（reason_code 路径）未跑；权限面板 UI 未点 |
| R-04 trust_env | **完成（代码）** | 7 恶意 NO_PROXY 用例；33 回调/信任回归；根因真实复现 `InvalidURL` | V-4 真实任务在恶意 NO_PROXY 下回调未跑（需重启带恶意环境） |
| R-05 文档/Help | **完成** | Help/README/模块 README/索引；type-check；表数 36 | 无 |
| R-06 CI | **完成** | `ci.ps1 -Fast` PASS 485.6s；契约/密钥/迁移/三端；TestClient 原生 flake 隔离 | 平台 Gitee Go 未实际触发（无权限）；gitleaks 未安装（正则回退） |
| R-07 Harness Phase 0 | **完成（核心）** | 迁移 up/down 临时库验证；thread_id/面包屑/mark_dead/usage/stop/output 单测；E2E B/D：task_steps/llm_usage run_id 非空、task_plan_steps 落库 | 同 session 双任务真并发未做；stop 确认 UI 未点；Output 过滤真实 API 未跑 |

## 2. Gate A（代码/单测/契约）

| 项 | 结果 |
|---|---|
| Python 主套件（排除 16 个 TestClient 文件 + live/e2e） | **1632 passed / 11 skipped** |
| 16 个 TestClient 文件逐文件 | **346 passed / 3 skipped**，0 失败 |
| 合计 | **1978 passed / 14 skipped / 3 deselected** |
| Java 全量（`verbot_test` 迁移后） | **通过**（含 RealDb；此前 7 个 `plan_hash` 错误为测试库未迁移，已消除） |
| 前端 | type-check + type-check:tests + **660 vitest passed** |
| 契约 | `check_contracts.py` **FAIL=0 WARN=8**（WARN 为既有 additive/未入契约路由） |
| 迁移 | `check_migrations.ps1` **FAIL=0 WARN=15** |
| 跨语言 plan hash | Java/Python 均 `c6e6e5b369a909ae5dbfbb2da87ba997789687a79e97371adbc2449b193c07f2`（含中文/缺 tool/空格/乱序） |

## 3. Gate B（真服务/真任务）

| 用例 | 结果 | 证据摘要 |
|---|---|---|
| A Redis 认证 | PASS | 无密码 `-NOAUTH`；AUTH+PING `+PONG`；MODULE 6 |
| B Goal 文件 | PASS | task 10758102669 done；文件 18B；outputs=1；llm_usage 3 行 run_id 非空、cache_report_status=not_reported；task_steps run_id 2/2 |
| C Goal 工具异常 | PASS | task 10758102670 **done 非 error**；缺失文件 40401 可读；3 steps（2 error + file_search done） |
| D Plan approve | PASS | waiting_input hash/version → Java confirm approve → done；task_plan_steps done(run_id)；文件 24B；outputs=1 |
| E Plan reject | PASS | cancelled、`user_rejected_plan`、outputs=0、无 tool_call_started、文件不存在 |
| F Plan edit（首跑） | **FAIL（已修）** | edit 为只读后仍 file_write 22B；根因：计划仅提示词、无执行前门禁 |
| F2 Plan edit（复测） | **PASS** | 目标文件不存在；task_steps=0；task_plan_steps=skipped(run_id)；plan_hash/version 1→2；done |
| G Office docx | 未实测 | 预算用尽；A5-01 Office 绑定缺口属 W5 批次 |
| V-4 恶意 NO_PROXY 真任务 | 未实测 | 代码+构造测试通过；需带恶意环境重启 Python |

## 4. 本轮修复的两个 Gate B 缺陷

1. **P1 计划 edit 不约束执行**（R-02 范围内）
   - 现象：edit 成 1 步 `file_read` 后仍执行 `file_write` 写盘，任务 done。
   - 修复：`plan_strict_tools` + `plan_instruction`；execute 工具循环在权限/审批前拦截计划外工具（回灌 ToolMessage、step skipped、不写盘、不加 failed 验证）；approve 未修改保持旧行为。
   - 证据：`test_r02p_plan_strict.py` 8 条 + F2 真任务 PASS。
2. **P2 TTS 通知假失败**（W4.2 提前止血）
   - 现象：每个 done 任务 1 条 `callback/notifications 400`，因 TTS 事件无 title/content 被 Java `@NotBlank` 拒绝。
   - 修复：`_notification_callback_payload` 仅对 `notification_type` 事件落库；TTS 只走 WS。
   - 证据：`test_notify_convergence` 8 条；F2 后真实日志 notifications 200（无 400）。

## 5. 数据库/环境变更

- 备份：`database/backup/pre-r-batch1-2026-11-27.sql`（1.1MB，gitignored）。
- `verbot` 应用：`2026-11-24_team_templates`、`2026-11-25_output_lineage`（对齐）、`2026-11-27_harness_phase0(+diag)`、`2026-11-27_plan_contract`、`2026-11-27_tool_permission_reason`；均登记 `schema_migrations`。
- `verbot_test`（RealDb 隔离库）应用 harness/reason/plan 三个迁移。
- Redis：`requirepass` 启用（redis-stack-server 入口，search/timeseries 等 6 模块保留）；口令写入本地 `ai-python/.env`（gitignored），Java 启动需 `$env:REDIS_PASSWORD`。
- 服务：Python/Java 已窄重启加载新代码；Vite 5175 正常。
- 注意：`ai-python/app/core/config.py` 还含**不属于 Batch 1** 的 proactive 字段改动（并行工作树），提交时不得误带。

## 6. 未实测/残留（如实披露）

1. 权限面板真实交互（批准/拒绝/超时 UI）未点；reason_code 的真实 API/DB 断言留 W4.2。
2. 恶意 `NO_PROXY` 下真实任务回调（R-04 V-4）未跑；代码与构造测试已过。
3. 同 session 双任务真并发 checkpoint 隔离、旧 checkpoint 续跑真演练未做（单测覆盖）。
4. Office docx 真任务未跑；Office 工具未绑定 Agent（A5-01）属 W5。
5. Plan edit 后模型若确实尝试计划外工具，F2 中模型未触发（strict 硬门禁由 8 条单测覆盖）。
6. Gitee Go 流水线未实际触发（无平台权限）；gitleaks 未安装，CI 用正则回退。
7. `test_ws_auth`/TestClient 与 Effect 队列在 Python 3.14 全量同跑会原生 access violation；CI 已按 16 文件隔离，属测试夹具 flake，非产品运行时故障。

## 7. 提交建议（未执行）

- **不要一次性 `git add -A`**：`ai-python/.env`、`database/backup/pre-r-batch1-*.sql`、`demo-workspace/**`、`.run/**` 均不得入库；`config.py` 的 proactive 字段需确认归属。
- 推荐按层提交（比按卡更干净，因多卡共用 `orchestrator.py`/`config.py`/`schema.sql`）：
  1. `feat(ag): Batch1 工具/计划/权限/信任边界`（Python+Java+contracts+DB+frontend+tests）
  2. `test(ag): Batch1 验收与 CI 隔离`（scripts/ci.ps1、pytest 配置、conftest、隔离测试）
  3. `docs(ag): Batch1 卡/报告/验收总结`
- 或按卡提交需 `git add -p` 拆分共享文件；不 push，等主控确认。

## 8. 产物索引

- 卡：`doc/电子规划/ag/cards/R-01~R-07`、`R-Batch1-派发说明.md`
- 报告：`doc/电子规划/ag/report/R-0*-报告.md`、`R-02J/J2/P/P-Strict/HashParity`、`R-Batch1-E2E-报告.md`
- 本总结：`doc/电子规划/ag/report/R-Batch1-验收总结.md`
- CI 证据：`/tmp/ci-final3.log`（本机临时）；`scripts/ci.ps1`