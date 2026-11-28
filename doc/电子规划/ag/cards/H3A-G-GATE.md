# H3A-G Gate 3A 验收

## 前置

- H3A-C/J/P1/P2 全部合并；迁移已应用到 `verbot` 与 `verbot_test`
- 服务可重启：Java 8082、Python 8000、前端 5175
- 不 commit/push；重启前记录 PID 与日志位置；失败可回滚

## A. 契约

1. `EventRegistryContractTest` 通过（9 个 job 事件）。
2. OpenAPI 可解析；内部/公共 Job 路径存在；公共 DTO 无内部字段。
3. Python `WsMessageType` 含 job_status/job_output_available/task_status；builder 字段与 `contracts/ws/events.md` 一致。
4. `scripts/check_contracts.py` 通过。

## B. Java（定向 + RealDb）

1. 并发 claim 单赢家；同 worker 重复 claim 幂等。
2. 旧 fencing token heartbeat/result → 409；终态不可逆。
3. queued 取消→cancelled；running 取消→cancel_requested；unknown 取消→409。
4. 租约过期→unknown 且 token 清空；迟到 result 拒绝。
5. 配额：全局/单用户/单 run running、单用户 queued。
6. 输出游标：ASCII/中文/emoji 边界、max_bytes、cursor 超 EOF、410。
7. 跨用户/软删任务 404。

## C. Python

1. spool 不可写 → `ensure_spool_available` 抛错；后台提交 fail-closed。
2. 单流 10MB/单 Job 20MB 配额与 `truncated`；reader 内存有界（100MB 输出不随输出增长）。
3. `background=true` 开关关 → `harness_jobs_disabled`；开关开 → 返回 job_id。
4. 同步 `code_exec/shell_exec` 回归；超时/截断/取消不变。
5. 恢复点 mandate 复核与权限矩阵回归（B25-02/03）。

## D. 真实 E2E（Job 层，不依赖模型）

用独立 Python 脚本（`scripts/gate3a_e2e.py`，可新建）：
1. 启动一个 `HarnessJobClient` + `JobManager`（或直接调用 manager 的提交/领取路径），指向真实 Java 8082 与真实 Docker。
2. 用 DB 中一个有效任务 id 作为 `task_id`，提交：
   - `shell_exec background=true`: `printf 'a\nb\n'; sleep 2` → 轮询 Java Job 为 `succeeded`，spool stdout 为两行，字节数正确；
   - 长命令 `sleep 60` → 公共/内部取消 → `cancel_requested` → Python kill → `cancelled`，记录耗时与 `docker ps` 无容器；
   - 模拟 kill 失败（可注入 runner stub）→ `cancel_failed`，不得显示 cancelled；
   - 强杀 Python 进程 → 30-45s 后 Java 租约清扫为 `unknown`，token 清空，迟到结果被拒。
3. 用 Java 测试或真实 JWT 校验公共 `GET /jobs/{id}` 与 `/output`；若无法取得 JWT，明确标注"公共 HTTP 未真实执行"，不得写成 PASS。
4. WS：若生产 Python 服务在跑，观察 `job_status`/`job_output_available` 日志或前端；否则标注未实测。

## E. CI

- `scripts/ci.ps1 -Fast`；再跑受影响全量（Java 影响套件 + Python exec/runner/ws/tool 套件）。
- 记录原始输出、耗时、跳过项。

## 判定

- A-E 全绿为 PASS；任一失败给出根因、是否阻塞、回滚开关。
- 报告：`doc/电子规划/ag/report/H3A-G-报告.md`，含每项命令与原始输出摘要、真实/模拟边界。