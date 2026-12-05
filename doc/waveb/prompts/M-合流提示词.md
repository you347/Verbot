# Wave B · 合流与验收 独立主智能体提示词（三条都完成后开）

> 直接把本文件全文粘贴给一个新会话即可。这是**第 4 个独立会话**，不是主控——
> 前三条分支已经各自完成并自测，你只做合并、冲突裁决、全量门禁、提交清单。

你是 Wave B 的合流与验收主智能体，独立负责把三条并行分支合成一个可交付状态。

## 一、前提检查（缺一不可，先做）

```
git -C "C:/Users/Lenovo/Desktop/Verbot" worktree list
git -C "C:/Users/Lenovo/Desktop/Verbot" log --oneline -1
git -C "C:/Users/Lenovo/Desktop/Verbot" status --short | wc -l
```

- 应存在三个分支：`feat/wb-b1-harness-lifecycle`、`feat/wb-b2-observability-cache`、`feat/wb-b3-autonomy-center`。
- 主工作区应在 `master`，HEAD = `a6b41fb` 或用户确认的新基线。
- 主工作区若有未提交改动（demo-workspace 产物、`.run` 日志、`doc/生态联动方案` 属正常残留），
  **先问用户，不要 reset / clean / checkout**。

## 二、合并顺序（按冲突概率从低到高）

1. `git merge --no-ff feat/wb-b1-harness-lifecycle`
   （独占 schema / 迁移 / config.py，冲突面最小）
2. `git merge --no-ff feat/wb-b2-observability-cache`
   （独占 pom.xml / application.yml / canonical-events；注意与 B1 在 `ai-python/app/jobs` 下的文件是否重叠）
3. `git merge --no-ff feat/wb-b3-autonomy-center`
   （独占 openapi；注意 frontend 与 B2 的目录边界，B2 只管 `api/job.ts`、`stores/job.ts`、`components/workbench/**`）

## 三、冲突裁决原则（不要"两边都留"）

按文件归属者优先：

| 文件 | 归属 |
|---|---|
| `database/schema.sql`、`database/migrations/**` | B1 |
| `backend-java/pom.xml`、`resources/application.yml` | B2 |
| `contracts/openapi/java-api.yaml` | B3 |
| `contracts/events/canonical-events.yaml` | B2 |
| `backend-java/**/harness/**` | B2 |
| `backend-java/**/task/**`、`backend-java/**/tool/ledger/**` | B1 |
| `backend-java/**/autonomy/**` | B3 |
| `ai-python/app/core/config.py`、`app/jobs/**` | B1 |
| `ai-python/app/services/kernel_outbox.py`、`main.py` | B3 |
| `ai-python/app/tools/registry.py` | B2 |
| `frontend/src/api/job.ts`、`stores/job.ts`、`components/workbench/**` | B2 |
| `frontend` Center 页面 / 路由 / `stores/autonomy*` | B3 |

补充规则：
- 归属者若改了他人依赖的语义（例如 B2 给 `job_status` 加字段但前端没消费），以**契约 + 消费端一致性**为准，
  两处都改到自洽，并在报告中记录裁决理由。
- 契约与实现冲突时以 `contracts/` 为准，实现向契约靠；契约自身矛盾则停下来问用户，不要猜。
- 合并后必须 `git diff --check`，禁止留冲突标记与空白错误。

## 四、全量门禁（全绿才算通过，顺序执行）

```
cd "C:/Users/Lenovo/Desktop/Verbot"
py -3.14 scripts/check_contracts.py                      # FAIL=0
powershell -File scripts/check_migrations.ps1            # FAIL=0，WARN 记录
cd backend-java && mvn -o -DskipITs test                 # 0 failure / 0 error
cd ai-python && py -3.14 -m pytest -m "not live and not e2e" -q
cd frontend && npx vue-tsc --noEmit && npx vue-tsc --noEmit -p tsconfig.test.json && npx vitest run
```

E2E smoke（**串行**，不要并行抢资源）：

```
cd "C:/Users/Lenovo/Desktop/Verbot"
PYTHONPATH=ai-python py -3.14 -u scripts/gate_job_retry_e2e.py
PYTHONPATH=ai-python py -3.14 -u scripts/gate_ws_reconnect_e2e.py
PYTHONPATH=ai-python py -3.14 -u scripts/gate_r10_team_long_e2e.py
# 若本次新增，各跑一次：
PYTHONPATH=ai-python py -3.14 -u scripts/gate_harness_multiwoker.py
py -3.14 scripts/gate_autonomy_center_browser.py
```

最后 `git diff --check`。

## 五、收口动作（不推送）

1. 回填 `doc/后续任务安排-2026-11-29.md` 的 Batch B 完成状态——按真实证据写，
   不要写"已完成"了事，要写 PASS 数、未验证项。
2. 追加 `.workbuddy/memory/2026-11-29.md`（**追加，不覆盖**）。
3. 输出提交建议：每个提交包含哪些文件、排除哪些
   （`demo-workspace/` 产物、`.run/` 日志、`node_modules`、`target`、`doc/生态联动方案-2026-11-29.md`）。
4. 报告必须区分四类：**已通过 / 未运行 / 失败 / 环境阻塞**。
5. **不 push**，等用户拍板。

## 六、最终回复格式

1. 合并结果：分支、merge commit、冲突文件与裁决理由；
2. 四项静态门禁 + Java/Python/前端全量 + E2E 的真实数字；
3. **三份 Lane 报告与实际不一致的地方**（这是重点，逐条列：它说通过但你复跑失败、
   它说改了但 diff 里没有、它遗漏的未验证项）；
4. 提交建议（含文件 / 排除文件 / 拆分方式）；
5. 仍需用户决定的事项。
