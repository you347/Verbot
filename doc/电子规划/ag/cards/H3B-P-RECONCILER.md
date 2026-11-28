# H3B-P Python 启动容器对账

## 目标

JobManager 启动时（及可选周期）清理**明确失主**的 `verbot.managed=true` 容器；绝不误杀活跃未过期 Job。

## 允许修改

- 新增 `ai-python/app/jobs/reconciler.py`、`ai-python/app/jobs/containers.py`
- `ai-python/app/jobs/manager.py`（仅在 start/stop 接线，不改状态机）
- `ai-python/app/core/config.py`（仅 reconciler 开关/间隔）
- `ai-python/tests/test_harness_reconciler.py`
- 报告 `doc/电子规划/ag/report/H3B-P-报告.md`

## 禁止修改

- `sandbox/runner.py`、`app/jobs/spool.py`、`exec_tools.py`、`orchestrator.py`
- 契约、Java、前端、数据库
- 不做 Job 重跑/自动恢复；不写 Java 状态（unknown 由租约清扫）

## 实现要求

1. `containers.py`：`list_managed_containers()` 用 `docker ps -a --filter label=verbot.managed=true --format ...` 解析 `container_id/name/job_id`；`kill_container(name)` 用 `docker kill`；命令超时/异常返回空/False（不崩）。
2. `reconciler.py`：
   - 读取 Java 内部 Job：`state in ('running','cancel_requested')`（复用 `HarnessJobClient.list_jobs`），建立 active job_id 集合；
   - 对每个 managed 容器：job_id 非法/为空 → 跳过（不猜）；在 active 集合 → 跳过；不在 active（终态/unknown/queued/不存在）→ kill；
   - Java 不可用/列表失败 → **跳过本轮**（fail-open 不杀，避免误杀）；记录 warning；
   - 返回统计 `scanned/killed/skipped/errors`，不打印命令/路径。
3. JobManager `start()`：开关开启时先 `await reconcile_once()` 再启动 claim loop；异常只 WARN，不阻断启动。可选 `harness_reconcile_interval_seconds`（默认 0=仅启动一次；>0 周期跑）。
4. 只处理带 label 的容器；不处理无 label/非 `verbot-` 名称容器。
5. 测试：fake lister/client/killer：
   - active 跳过；terminal/unknown/missing kill；非法 job_id 跳过；
   - Java 异常 → 0 kill；kill 失败 → error 但不抛；
   - start 时 reconcile 异常不阻断 claim。
6. 不重启 8000；不 commit/push；测试用 py -3.14。

## 报告

对账规则、测试输出、未实测（真实遗留容器/多 worker）、回滚（开关/删除调用）。