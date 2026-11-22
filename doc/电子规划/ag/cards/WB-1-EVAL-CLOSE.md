# WB-1 · 评测门槛闭环（G3 live 覆盖 + 阈值提案）

- 来源：Wave A 收尾后，36 条种子只跑通 13 条（`se/report/SE-VERIFY-EVAL-报告.md` §11），无冻结门槛。
- 依赖：W-D1（eval 环境启用 clarify）、WB-2a（沙箱镜像）；真壳类用例由主控执行。

## 1. 目标 / 非目标

### 目标

1. 把 13/36 的首轮 API 驱动扩展为 **36/36 可执行或明确豁免**，每条有原因与 task_id；
2. 运行器从 `.run` 临时脚本升级为 `ai-python/evals/**` 可复跑资产（API 驱动 + case 级 driver）；
3. 补齐 5 类未覆盖面：clarify 12、outbox/steer-pending 6、memory 3、budget-steps 2、exec allow 1；
4. 产出**门槛提案**（完成率/步数/返工/介入/假完成）与逐类真值，供用户裁决后冻结。

### 非目标

- 不改 `app/**` 业务代码、不改契约/DB/WS；不新增依赖/LLM；
- 不把“skip”算进分母，不把“一次采样”写成稳定指标；
- 不冻结门槛、不宣称 G3 通过（冻结需用户显式批准）。

## 2. 现状与差距

| 类别 | 条数 | 现状 | 本轮处理 |
|---|---:|---|---|
| normal / steer_boundary / steer_overflow / failure_deliverable / budget-token | 13 | 已跑（§11） | 复用 runner，补重跑入口 |
| clarify_* | 12 | clarify 默认关 | W-D1 批准后，仅 eval 进程启用 + clarify 驱动 |
| steer_pending_applied | 3 | 临界区时序 | 真壳 CDP 驱动（主控执行），运行器只提供契约 |
| outbox | 3 | 前端 IndexedDB | 真壳 CDP 驱动（主控执行） |
| memory_hit | 3 | 记忆夹具 | eval 命名空间夹具 + 清理 |
| budget_steps | 2 | Agent max_turns=20 | 临时 Agent 克隆（max_turns=3）+ 恢复 |
| failure-exec-blocked（allow 路径） | 1 | 沙箱缺镜像 | WB-2a 后重跑 |

## 3. 工作项

1. **运行器**：`ai-python/evals/run_live.py`（从 `.run/live_baseline.py` 迁入并泛化）；`--plan/--only/--case/--json`；结果 JSON + Markdown 摘要；不打印口令/token。
2. **clarify driver**：提交 goal → 检测 clarify 卡（`conversation_logs.metadata` 或 WS `clarify` 事件）→ 取 `resume_token` → 按用例 `context.clarify_answer/clarify_action` 调 `POST /api/v1/tasks/{id}/clarify`；幂等类同一 token 连提 3 次；核对副作用计数（task_steps/file/daymind/kwey）。
3. **真壳 driver（主控）**：`evals/ui_driver.md` 定义 outbox/steer-pending 的 CDP 操作与断言（QueueBar 零位移、pending→APPLIED、撤回/flush 幂等），由主控执行并回填结果。
4. **memory 夹具**：`ai-python/evals/fixtures/memory_seed.py` 仅写 eval 命名空间（独立 user/agent 或带 `eval:` 前缀的 memory），结束清理；禁止触碰真实用户记忆。
5. **budget-steps 夹具**：经 Java API 创建临时 Agent 克隆（max_turns=3），跑完恢复/删除；不新增产品字段。
6. **exec allow**：WB-2a 镜像就绪后，用 WS 回执 allow_once 重跑 exec 用例，核对 `unverified` → error。
7. **门槛提案**：按 `product_eval` 口径重算；建议门槛沿用 `min_completion_rate=0.8 / max_avg_steps=8 / max_rework_rate=0.5 / max_intervention_rate=0.6 / max_fake_completion=0`，**提案不冻结**。

## 4. 可写白名单

- `ai-python/evals/**`（新目录）
- `ai-python/tests/test_eval_cases.py`（仅 runner 纯函数/加载测试，如需要）
- `doc/电子规划/ag/report/WB-1-报告.md`
- 不改 `app/**`、`contracts/**`、`database/**`、前端、Java。

## 5. 验收

| # | 判据 | 证据 |
|---|---|---|
| V-1 | 36 条逐例状态可复跑，13 条旧结果可重放 | 运行器 + 结果 JSON |
| V-2 | clarify 12 条按 W-D1 决策执行；幂等类副作用各 1 次 | task_steps/DB 计数 |
| V-3 | 真壳 6 条有 CDP 操作记录与断言（主控） | 截图/事件/DB |
| V-4 | memory/budget 夹具可重复、可清理、不污染真实数据 | 夹具脚本 + 前后行数 |
| V-5 | exec allow 路径 unverified→error | task_id + 摘要 |
| V-6 | 门槛提案与逐类真值成文；未冻结 | 报告 |

## 6. 停手

- W-D1 未批准 → clarify 12 条保持 skip，不擅自开配置；
- 需要重启 Python / 起真壳 / 读 token → 停，交主控；
- 需要改 app 代码才能驱动 → 停，立小卡另议；
- 夹具可能污染真实记忆/真实用户数据 → 停。