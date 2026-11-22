# WB-1 报告 · 评测门槛闭环（运行器 / clarify driver / 夹具 / 真壳契约）

- 卡：`doc/电子规划/ag/cards/WB-1-EVAL-CLOSE.md`；裁决：W-D1（仅 eval 启用 clarify）、
  W-D4（沙箱镜像已建）、W-D6（不接真实 Kwey/DayMind）。
- 基线：HEAD `a6c3b60`；本轮**只实现，不做 live 真跑**。
- 状态：**实现完成，门禁单测通过**；live 36 条、真壳 6 条、真实记忆/DB、exec allow 均**未实测**（见 §5）。

## 1. 交付文件（只写白名单）

| 文件 | 内容 |
|---|---|
| `ai-python/evals/run_live.py` | 评测运行器：`--plan/--only/--case/--json`；driver 分层 normal/steer/failure/budget/budget_steps/clarify/memory/exec；默认只出计划，真实执行双重授权 |
| `ai-python/evals/clarify_driver.py` | clarify 卡片解析（camel/snake、WS metadata / 消息 / DB metadata）、`resumeToken`/`slotPatch`/`otherText`/`skip` 计划、同 token N 连提幂等核对；结果不含 token |
| `ai-python/evals/fixtures/memory_seed.py` | eval 命名空间记忆夹具：`eval:{run_id}:` 前缀、插入/清理、默认 dry-run、只删当前命名空间 |
| `ai-python/evals/fixtures/budget_agent.py` | budget 夹具：临时 Agent 克隆（`maxTurns=3/2`）+ 删除恢复；可注入 fake HTTP |
| `ai-python/evals/fixtures/__init__.py`、`ai-python/evals/__init__.py` | 包导出（夹具/运行器） |
| `ai-python/evals/ui_driver.md` | outbox 3 条 + steer_pending 3 条的 CDP 操作契约与断言（主控执行） |
| `ai-python/tests/test_eval_runner.py` | 27 例纯函数/加载/计划排序/幂等计数/夹具清理测试；零网络、零 LLM、零真实 DB |

未改 `app/**`、Java、前端、`contracts/**`、`database/**`；未改 `tests/test_eval_cases.py`；未触碰并行线
`orchestrator.py` / `tests/conftest.py` / `tests/test_orchestrator.py` / `G-A3-报告.md`。

## 2. 运行器与契约要点

### 2.1 计划（零网络）

- 默认行为 `--plan`：逐例输出 `case_id / category / driver / status / reason`；
  `skip` 不计分母；`--only` 匹配分类或 case_id，`--case` 只匹配 case_id；未知 token 显式报错。
- 顺序固定为种子顺序（测试断言 36 条逐 id 一致）。

| 开关组合 | runnable | skip | 说明 |
|---|---:|---:|---|
| 默认 | **12** | 24 | 13 条旧基线中 exec 改由主控 WS 回执；`--exec-timeout-replay` 可重放旧超时路径 |
| `--clarify-enabled` | **22** | 14 | 12 条 clarify 中 2 条 `requires kwey/daymind` 仍按 W-D6 skip |
| 全部夹具 + replay | **28** | 8 | +3 memory +2 budget_steps +1 exec；6 条真壳仍 skip |

原始计数（`--plan --json` 的 `summary`）：

```text
默认:        total=36 runnable=12 skipped=24
clarify 开:  total=36 runnable=22 skipped=14
全夹具+replay: total=36 runnable=28 skipped=8
by_driver: normal 3, clarify 12, memory 3, steer 6, ui 6, failure 2, exec 1, budget 1, budget_steps 2
```

### 2.2 driver 分层

| driver | 覆盖 | 执行逻辑 | 默认 |
|---|---|---|---|
| `normal` | 3 | 提交 goal → 等终态 → steps/tokens/产物（`normal-file-write-001` 回读内容） | runnable |
| `steer` | 6 | 执行中发 steer；5 条上限 / 第 6 条拒绝 / 终态 409；读 `metadata.steered/at_step` | runnable |
| `failure` | 2 | 缺文件 / 越界路径，核对 error 与完成口径 | runnable |
| `budget` | 1 | `token_budget=800` | runnable |
| `budget_steps` | 2 | `fixtures/budget_agent` 克隆（`agent_max_turns=3/2`）→ 跑 → 删除克隆 | 需 `--with-budget-fixture` |
| `clarify` | 12 | 提交 → 等 `awaiting_input` 卡 → `POST /tasks/{id}/clarify`；幂等类同 token 3 连提 | 需 `--clarify-enabled` |
| `memory` | 3 | `fixtures/memory_seed` 注入 eval 命名空间 → 跑 → 清理 | 需 `--with-memory-fixture` + 评测专用 user/agent + `VERBOT_EVAL_MEMORY_APPLY=1` |
| `exec` | 1 | 默认 skip（需 WS `allow_once`）；`--exec-timeout-replay` 才重放权限超时 | 主控 |
| `ui` | 6 | outbox 3 + steer_pending 3：只给 `evals/ui_driver.md` 契约 | 主控真壳 |

### 2.3 clarify driver

- 卡片归一化兼容：`metadata.clarify`（WS）、`{"metadata": {"clarify": ...}}`（消息）、
  DB `conversation_logs.metadata` 原始 JSON；键支持 `cardId/card_id`、`resumeToken/resume_token`、
  `defaultIfSkipped/default_if_skipped`。
- 续跑计划：`clarify_action=skip` → `skip=true`；`clarify_answer="其他：..."` → `other_text`（去前缀）；
  普通答案 → 第一问 slot；未给答案 → 第一问首个选项（无则 `eval-default`）；`clarify_slot_patch` 显式优先。
- requests body 只带非空字段：`{resume_token, slot_patch?, other_text?, skip?}`（snake_case，符合契约）。
- 幂等核对：响应 `ok`、`card_version` 全等（首次结果重放）、调用方注入的副作用计数等于期望值；
  结果/`repr`/JSON 中 **resumeToken 恒为 `***`，不落报告**。
- 副作用计数实现只读任务详情：`file_write` / `kwey_write` / `daymind_create_task` / `task_steps`
  （仅 `status=done` 的工具步计数），不查 DB、不调真实服务。

### 2.4 安全与停手

- 登录只读环境变量 `VERBOT_EVAL_USERNAME` / `VERBOT_EVAL_PASSWORD`；**不**复制 `.run/live_baseline.py`
  从文档正则取口令的行为；缺凭据直接停手，不猜。
- 真实执行需 `--execute` **且** `VERBOT_EVAL_ALLOW_LIVE=1`；memory 写库另需
  `VERBOT_EVAL_MEMORY_APPLY=1`；本 Lane 两处均未设置、未执行。
- 所有日志/结果经 `redact_secrets`（Bearer / token / password / secret → `***`）；
  `EvalHttpClient.__repr__` 不输出 token。

## 3. 测试原始输出

```text
$ cd ai-python
$ py -3.14 -m pytest tests/test_eval_runner.py -q
...........................                                              [100%]
27 passed, 13 warnings in 0.26s
PYTEST_EXIT=0

$ py -3.14 -m pytest tests/test_eval_runner.py tests/test_eval_cases.py tests/test_product_eval.py tests/test_clarify.py -q
............................................................             [100%]
60 passed, 13 warnings in 0.33s
PYTEST_EXIT=0
```

（warnings 均为第三方 `langsmith` DeprecationWarning，与本批无关。本轮 0 skipped。）

补充的离线验证：

```text
$ py -3.14 -m py_compile evals/__init__.py evals/run_live.py evals/clarify_driver.py \
    evals/fixtures/__init__.py evals/fixtures/memory_seed.py evals/fixtures/budget_agent.py \
    tests/test_eval_runner.py
COMPILE_OK

$ py -3.14 evals/fixtures/memory_seed.py --case memory-hit-format-001 \
    --run-id wb1-dryrun --user-id 9 --agent-id 8 --json
{"dry_run": true, "namespace": "wb1-dryrun", "planned": 1, "inserted_ids": [], ...}
（cleanup 同参数输出 matched_ids=[]、deleted_ids=[]；未连 DB）
```

## 4. 关键发现（实现期，非 live 结论）

1. **Java 历史消息 API 不暴露 `metadata.clarify`**：`ConversationMetadata`（`ConversationServiceImpl` /
   `SessionServiceImpl` 共用）只有 `tool_name/tool_input/tool_output/latency_ms/steered/queue_id/at_step`，
   没有 clarify 字段。因此仅靠 `GET /sessions/{id}/messages` 可能检测不到澄清卡（取决于 Jackson
   对未知字段的处置，最坏为 metadata=null）。运行器已提供 `--clarify-source db` / `auto`：
   设 `VERBOT_EVAL_DB_URL` 后**只读** `conversation_logs.metadata`（JSON 原样由 Python 回调写入），
   从原始 JSON 取 `clarify.resumeToken`；DB 读取器未在真实库验证（本 Lane 不连 DB）。
2. **首轮 13 条不能全部无差别重放**：`failure-exec-blocked-001` 当初依赖“权限提示 120s 超时→拒绝”，
   是非确定性路径；本轮默认将其归 exec/主控（WS 回执），仅 `--exec-timeout-replay` 保留旧路径对照。
3. **clarify 的 `assumptionNote` 无法经 Java 任务详情核对**：是否记录只能看 `conversation_logs.metadata`
   或 UI；driver 目前核对卡状态/续跑响应/幂等副作用，不冒充已核对 assumptionNote。
4. **budget_steps 的“恢复”采用克隆删除**：原 Agent 全程只读，不原地改 `max_turns`，避免评测污染
   用户配置；`build_restore_payload` 仅为将来原地改模式保留。
5. **W-D6 保持**：`clarify-idem-daymind-001`、`clarify-idem-kwey-001` 在 clarify 启用后仍 skip；
   `steer-pending-daymind/kwey` 属真壳，主控若无假件也应 skip，不得计通过。

## 5. 未实测项（如实）

| 项 | 状态 | 原因 / 入口 |
|---|---|---|
| 36 条 live 任务（含 13 条旧基线重放） | **未跑** | 本 Lane 只允许 `--plan`；需主控执行 `--execute` + 环境授权 |
| clarify 12 条真链路 | **未跑** | 需 eval 进程设 `CLARIFY_CRITERIA_JSON`（W-D1）+ 真后端；卡片来源 API/DB 未真实验证 |
| 真壳 6 条（outbox / steer_pending） | **未跑** | 仅交付 `ui_driver.md`；执行仅主控 |
| memory 夹具真实插入/清理 | **未跑** | 只 dry-run + fake 端口单测；未连真实 `agent_memories`/Chroma |
| budget 克隆真实 Java API | **未跑** | 只 fake HTTP 单测；未 POST/DELETE 真实 Agent |
| exec allow 路径（unverified→error） | **未跑** | 需 WS 回执 `allow_once`，主控执行；默认 skip |
| 真实 Kwey / DayMind | **不纳入** | W-D6；不读 token、不调真实服务 |
| 门槛冻结 | **未做** | 只给提案（§6），需用户显式批准 |

## 6. 门槛提案（不冻结）

沿用并建议：`min_completion_rate=0.8 / max_avg_steps=8 / max_rework_rate=0.5 /
max_intervention_rate=0.6 / max_fake_completion=0`。
运行器 `build_summary` 已按 `product_eval` 口径对 **executed** 记录计算指标与 `gate_preview`，
字段名 `thresholds_proposed_not_frozen`，**不宣称 G3 通过/失败**；skip 不进入分母。

## 7. 下一步（主控）

1. 先跑计划取证：`cd ai-python && py -3.14 -m evals.run_live --plan --json`（12/24）；
   开启 clarify 后复核 22/14。
2. live：设置 `VERBOT_EVAL_USERNAME/VERBOT_EVAL_PASSWORD/VERBOT_EVAL_ALLOW_LIVE=1`，
   用 `--only normal,steer_boundary,...` 分批跑；clarify 需先在 eval 进程启用 `CLARIFY_CRITERIA_JSON`
   并确认卡片来源（API 无效则设 `VERBOT_EVAL_DB_URL` + `--clarify-source db`）。
3. memory/budget：准备评测专用 user/agent 与 `VERBOT_EVAL_MEMORY_APPLY=1`；跑完核对 cleanup 计数。
4. 真壳 6 条按 `evals/ui_driver.md` 执行并回填 task_id / 截图 / 假件账本。
5. 汇总 36 条逐例状态后，再提案冻结门槛（需用户批准）。

## 8. 边界自查

- 未 git commit / push / stash / checkout / reset / clean；未 stage；
- 未重启/kill 服务、未起真壳、未 Docker build/run；
- 未读取/回显 `DASHSCOPE_API_KEY` / `JWT_SECRET` / 任何真实 token；
- 未新增依赖 / LLM 调用；未改 `app/**`、Java、前端、`contracts/**`、`database/**`；
- `git status --short` 中本轮新增仅 `ai-python/evals/**`、`ai-python/tests/test_eval_runner.py`、
  本报告；并行线的 3 个 tracked 改动与 `G-A3-报告.md`/`WB-3a-决策包.md` 未触碰。