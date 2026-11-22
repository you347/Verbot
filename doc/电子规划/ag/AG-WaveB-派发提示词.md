# AG Wave B 派发提示词（逐 Lane）

> 使用方式：主控按 `AG-WaveB-派发说明.md` §4 的阶段与 §5 的裁决结果，把对应段落**整段**投给一个智能体。
> 未裁决的 Lane 不得开跑。所有 Lane 共用 §0 纪律。
> worktree 例外（主控 2026-11-22）：**WB-1 与 WB-3a 只新增文件、互不共享**，已在主工作区按 disjoint 白名单派发；其余改动共享文件的 Lane 仍必须使用 worktree。

---

## §0 通用纪律（每个 Lane 必须逐字遵守）

- 你在 Verbot 仓库工作；基线见各 Lane。**只改本 Lane 白名单内文件**。
- **禁止** `git commit / push / stash / checkout / reset / clean`；提交由主控统一做。
- **禁止**重启/kill 任何服务、起真壳、`npm run tauri dev`、Docker build/run（镜像构建仅 WB-2a 且需主控执行）。
- **禁止**读取/回显 `DASHSCOPE_API_KEY` / `JWT_SECRET` / 任何 token；不要在任何报告/日志中写密钥。
- 不新增第三方依赖；不新增 LLM 调用；不改 `contracts/**` / `database/**`（除本卡明确批准）。
- 定位代码按符号名，不按行号；不重写既有模块，不造第二真源。
- 交付：代码/文档 + `doc/电子规划/ag/report/<卡号>-报告.md`（原始输出、文件清单、`git status --short`、未实测项）。**不 commit**。
- 遇到停手条件 → 停并贴证据给主控，不自行绕过。

---

## WB-1 · 评测门槛闭环

```
你是 Verbot Wave B 的 WB-1 执行者。先读：
- doc/电子规划/ag/cards/WB-1-EVAL-CLOSE.md
- doc/电子规划/ag/AG-WaveB-派发说明.md §5（W-D1/W-D4/W-D6 裁决）
- doc/电子规划/se/report/SE-VERIFY-EVAL-报告.md §11（13/36 基线）
- ai-python/evals/seed_cases.json、ai-python/app/core/eval_cases.py、product_eval.py

任务：
1) 把 .run/live_baseline.py 的可复用逻辑迁入 ai-python/evals/run_live.py（泛化 driver，--plan/--only/--case/--json；不打印口令/token）；
2) 实现 clarify driver（resumeToken、slotPatch/otherText/skip、同 token 3 连提幂等核对）；
3) 写 evals/fixtures/memory_seed.py（仅 eval 命名空间、结束清理）与 budget-steps 临时 Agent 克隆/恢复；
4) 写真壳 driver 说明 evals/ui_driver.md（outbox/steer-pending 的 CDP 操作与断言；执行仅主控）；
5) 门槛提案（只提案，不冻结）：完成率/平均步数/返工率/介入率/假完成；
6) 在 W-D1 允许的 eval 进程与 WB-2a 镜像就绪后，重跑可跑用例并出报告。

白名单：ai-python/evals/**、ai-python/tests/test_eval_cases.py（如需要）、你自己的 WB-1 报告。禁止改 app/**、Java、前端、契约、DB。
停手：W-D1 未批（clarify 保持 skip）；需要重启/真壳/读 token → 交主控；需要改业务代码 → 停。
报告：doc/电子规划/ag/report/WB-1-报告.md。
```

---

## WB-2a · 沙箱镜像（Infra）

```
你是 Wave B 的 WB-2a 执行者（镜像构建）。先读 cards/WB-2-RUNTIME-CLOSE.md §2。

任务：
1) 检查 ai-python/sandbox/Dockerfile.prebuilt 与 docker-compose.yml；
2) 在主控授权下构建 sandbox-exec 镜像（若你无权执行 Docker，停手交主控）；
3) 记录镜像名/digest、构建日志尾部；
4) 用现有 API/脚本跑 exec allow_once + deny 各 1 次（或交主控跑），记录 task_id、step 状态、摘要；
5) 不修改 runner 参数与镜像以外的代码。

白名单：ai-python/sandbox/**（仅文档/构建记录）、doc/电子规划/ag/report/WB-2a-报告.md。
停手：需要拉外网/改 Dockerfile 依赖/改隔离参数 → 停；需要重启服务 → 交主控。
```

---

## WB-2b · AG-5 MCP 运行时

```
你是 Wave B 的 WB-2b 执行者。先读：
- cards/WB-2-RUNTIME-CLOSE.md
- app/mcp/**（协议/传输/客户端，不动）
- app/core/config.py、app/tools/registry.py、app/core/orchestrator.py（G-A3 提交后才允许改）
- tests/test_ag_mcp_*（fake server 可复用）

任务：
1) config 新增 ag_mcp_servers_json（JSON 数组，无密钥；env 只允许引用变量名）；
2) 新增 app/mcp/runtime.py：懒连接/list_tools/命名空间/call/close；失败 WARN 不阻断；
3) registry 合并 MCP 工具（不覆盖内置；冲突告警）；orchestrator 工具循环接入；
4) 风险：MCP 工具按 external 处理（权限 ask）；readOnlyHint=true → read_only；否则 unverified 阻断；
5) 测试：flag=false 零差异、fake server list/call、断开降级、readOnly/unverified、同名冲突。

白名单：app/core/config.py、app/tools/registry.py、app/core/orchestrator.py、app/mcp/runtime.py、tests/**、.env.example（注释）、WB-2 报告。
停手：G-A3 未提交/共享文件有并行冲突 → 停；不接真实 server；不新增依赖；不改契约/DB。
```

---

## WB-3a · AG-6 决策包（无代码）

```
你是 Wave B 的 WB-3a 执行者。先读 ag/design/AG-6-事件日志与投影.md §10.1 与 cards/WB-3-EVENTLOG-IMPL.md。

任务：把 AG-6 D1-D9 做成签字版决策记录；逐条给建议/影响/回滚；核对 task_events 现为运营排队真源的事实与迁移影响；标出需 AG-ARCH/SE-0 批准的 L1 项。
输出：doc/电子规划/ag/report/WB-3a-决策包.md（不改代码/契约/DB）。
停手：需要改 DB/契约才能评估 → 不做，只列风险。
```

---

## WB-3b · Java 事件日志 canonical

```
你是 Wave B 的 WB-3b 执行者。前置：W-D3 已批准、WB-3a 决策包已签字、你独占 database/** 与 contracts/**。
先读 designs/AG-6 与 cards/WB-3-EVENTLOG-IMPL.md。

任务（按卡 §3）：
1) task_events additive 升级 + task_event_streams（不改既有列语义/排队扫描器查询）；
2) POST /api/v1/callback/events 批量上报（幂等 event_id、seq 单调、16KB 上限、关键事件 fail-closed）；
3) 业务事件同事务落库；用户消息 AG-6 D6、clarify Q&A AG-6 D7；
4) migration 在 3307 实库应用并记录回滚方案；表数量契约同步；
5) Java 单测/realDb。

白名单：database/**、contracts/**（events 契约）、backend-java callback/event 包、测试、WB-3 报告。
停手：W-D3 未批；迁移影响排队扫描器；与 WB-4 的 schedule 文件冲突；需要新依赖。
```

---

## WB-3c · 事件投影与导出

> 细化任务书见 `cards/WB-3c-EVENT-PROJECTION.md` 与 `AG-WaveB2-派发提示词.md`；本段为简版。

```
你是 Wave B 的 WB-3c 执行者。前置：WB-3b 完成并验收。
任务：GET /api/v1/sessions/{id}/events、GET /api/v1/tasks/{id}/events（只读、游标分页）；Java 导出 JSONL 供 product_eval；权限校验归属；不新增 WS。
白名单：backend-java event 查询包、contracts/**（只读端点）、测试、WB-3 报告。
停手：需要写回业务表/新 WS/新状态机 → 停。
```

---

## WB-3d · Python 语义事件

> 细化任务书见 `cards/WB-3d-PY-SEMANTIC-EVENTS.md` 与 `AG-WaveB2-派发提示词.md`；本段为简版。

```
你是 Wave B 的 WB-3d 执行者。前置：WB-3b 回调端点已验收；你只改 java_callback 与列出的 emit 点。
任务：permission request/decision、clarify Q/A、steer accepted/applied/rejected、verification result/blockers、checkpoint interrupt/resume 上报事件；引用已有 message/step/verification，不存全文；>16KB 拒绝；失败策略按 AG-6 D5。
白名单：ai-python/app/services/java_callback.py、明确 emit 点、tests/**、WB-3 报告。
停手：需要第二真源/直连 MySQL/改 WS → 停；与 WB-2b 同文件冲突 → 停。
```

---

## WB-4 · Jobs 增强

```
你是 Wave B 的 WB-4 执行者。前置：W-D3/W-D5 已批准、WB-3b/c 完成。
先读 cards/WB-4-JOBS.md、backend-java schedule/**、frontend/src/views/Schedules.vue。

任务：
1) scheduled_tasks additive: last_status/last_error/last_attempt_at + migration；
2) 派发成功/失败写 last_*；失败可见 API/UI；
3) 补跑策略固定为“跳过错过点、从 now 计算下一次”并测试；
4) run-now 与自动派发同任务互斥；多实例 CAS 回归；
5) 事件：成功派发可入 task_events；失败无 task_id 的边界按 WB-3 决策，未闭合标注。

白名单：database/**（仅 3 列）、backend-java schedule/**、frontend Schedules.vue/api/schedule.ts、contracts/java-api.yaml（additive）、测试、WB-4 报告。
停手：需 cron/新调度依赖；需改执行器/通知/权限/WS；与 WB-3 冲突。
```

---

## 主控准备清单（派发前）

1. 等 G-A3 并行线提交 3 个 tracked 文件 + G-A3 报告；确认 `git status` 干净再开 WB-2b/WB-3b。
2. 按 §5 收齐 W-D1..W-D6 裁决并登记。
3. 建 worktree：`wb1`/`wb2b`/`wb3b`/`wb3c`/`wb3d`/`wb4`（各自分支，基线 `ebec53d` + G-A3 提交）；WB-2a 在主树执行或交主控。
4. WB-1 的 eval 环境：仅在该进程临时设 `CLARIFY_CRITERIA_JSON`（criteria 文件放 `ai-python/evals/clarify_criteria.json`），重启由主控做并记录。
5. 沙箱镜像构建与 exec 真跑由主控执行；WB-2a 可只出构建/验证脚本与记录。
6. 派发后每 Lane 只回报告；主控逐 Lane verify → G-B1 → G-B2 集成 → 统一 commit。