# R-03 · 安全默认值（Redis / 权限 / fail-closed）

- 依据：`doc/audit_2026-11-27/99-final-audit-report.md` TOP5；A4-01/A4-04/A4-08/A2-06/A5-02（语义部分）；`10-remediation-upgrade-plan.md` v1.1 W2.1/W2.3。
- 基线：master `79575f4`；Batch 1；**Python 热文件 Lane P 的第三个写者（R-01 之后）**。
- 角色：Python 安全 + Ops（Java 配置只加 password）。
- 依赖：R-01 已合并（orchestrator 异常/日志区段）；R-07 已合并（config 基础字段不冲突则不必等）。

## 1. 目标

1. **Redis 不再裸奔**：`requirepass` + 仅回环绑定；Java/Python/脚本全部带密码；无密码客户端被拒。
2. **权限默认开启**：`ag_permission_enabled=True`，先 `shadow` 模式（只记录不拦截），观察后切 `enforce`；无任务上下文一律 `deny(no_context)`。
3. **审批语义可区分**：用户拒绝 / 超时 / 不可用 / 无审批人 / 策略拒绝，落库与回灌文案分开；UI 不再把超时显示成"用户拒绝"。
4. **本地依赖端口收紧**：MySQL/Redis/RedisInsight 默认只绑 `127.0.0.1`。

### 非目标（硬边界）

- 不改权限策略 `permission_policy.py` 的规则模型/四模式语义（只改默认值与调用分支）。
- 不做 mandate 服务端复核接口（W2.4，Batch 2 另卡）；不做 file_write 后缀 ask 矩阵（W2.4）。
- 不改 untrusted 包裹（W2.5，Batch 2）。
- 不改 Java 认证/Sa-Token；不改 MySQL root 密码本身（只改端口绑定）。
- 除审批响应的 `reason_code` 字段外，不改其它接口形状。
- 不引入 Vault/KMS。

## 2. 现状与证据

- `scripts/docker-compose.yml:42-57`：`redis/redis-stack:latest`，`6380:6379`、`8002:8001`，无 `requirepass`。
- `ai-python/app/core/config.py:84-86`：`redis_host/port/db`，无 password；`state.py:130-140` 建客户端未带 password。
- `backend-java/src/main/resources/application-dev.yml:28`：`spring.data.redis` 无 password。
- `config.py:269`：`ag_permission_enabled=False`；`orchestrator.py:2982-2984`：无上下文 `return "allow_once"`。
- `orchestrator.py:3000/3124-3138`：超时 deny，但回灌文案在 `:4409-4447` 固定"用户拒绝"。
- `tool_permission_requests` 无 `reason_code` 列（schema.sql:1093-1123）。

## 3. 改动设计

### 3.1 Redis 认证与绑定

`scripts/docker-compose.yml`：

```yaml
redis:
  image: redis/redis-stack:latest
  command: ["redis-server", "--requirepass", "${REDIS_PASSWORD:?set REDIS_PASSWORD}", "--protected-mode", "yes"]
  ports:
    - "127.0.0.1:6380:6379"
    - "127.0.0.1:8002:8001"
mysql:
  ports:
    - "127.0.0.1:3307:3306"
```

- `ai-python/app/core/config.py` 增 `redis_password: SecretStr = SecretStr("")`；`state.py:create_redis` 传 `password=settings.redis_password.get_secret_value() or None`。
- Java `application.yml`/`application-dev.yml`：`spring.data.redis.password: ${REDIS_PASSWORD:}`。
- `scripts/dev.ps1` / `verify-redis.ps1`：healthcheck 在 `REDIS_PASSWORD` 存在时用 `redis-cli -a`（加 `--no-auth-warning`），否则回退无密码；启动打印"未设密码"警告。
- `.env.example`（若存在）与 `doc/环境恢复-重装系统.md` 增变量说明；**不写入真实值**。
- 启动自检：`redis_host` 非回环且密码为空 → 启动失败并给出修复指令（`settings` 校验或 lifespan 检查）。

**R-03O 已完成 + 主控验收补口（R-03P 必须处理）**：
1. `ai-python/app/safety/rate_limit.py:121-134` 的同步 `redis.Redis(...)` 未传 password；启用 requirepass 后会 NOAUTH 并静默回退进程内限流。R-03P 补 `password=settings.redis_password.get_secret_value() or None`（与 `state.py` 一致）。
2. `scripts/docker-compose.yml` 当前 command 用 `redis-server`，会丢掉 redis-stack 的 search/timeseries 模块；改回 `redis-stack-server --requirepass ... --protected-mode yes`（已用临时容器实测：模块加载正常、requirepass 生效）。
3. `docker compose config` / `docker inspect Env` 会显示口令明文；报告/日志不得贴出，W7 起走 secret 注入。

### 3.2 权限默认值（shadow → enforce）

- `config.py`：`ag_permission_enabled=True`；新增 `ag_permission_enforce_mode: Literal["shadow","enforce"]="shadow"`；`ag_permission_mode` 保持 `workspace_write`。
- `_evaluate_permission_policy`：shadow 模式下计算 decision 并写审计/日志（`policy_shadow_deny`），但返回 None（不拦截）；enforce 才返回决策。
- 无上下文分支（`orchestrator.py:2982-2984`）：`return "deny"` + 原因 `no_context`；补测试。
- 审批超时：返回值仍 deny，但向调用方传 `decision_reason="timeout"`；回灌文案与 step 描述区分 timeout/user/no_approver/unavailable。
- 不改变 `tool_permission_enabled=True`（高风险工具仍然弹窗）。

### 3.3 审批 reason_code（DB additive）

- 迁移 `database/migrations/2026-11-27_tool_permission_reason.sql`：
  - `ALTER TABLE tool_permission_requests ADD COLUMN reason_code VARCHAR(32) DEFAULT NULL AFTER reason;`
  - rollback：drop column。
- Python 写入 `reason_code`（user/timeout/no_approver/unavailable/policy/no_context）；Java DTO/实体/查询返回该字段；前端工具卡显示对应文案。
- `status` 枚举不变（requested/approved/denied/failed/expired），避免扩状态机。

### 3.4 本地端口收紧

- compose 的 mysql/redis/redisinsight 端口全部加 `127.0.0.1:` 前缀；文档同步（R-05）。
- Java/Vue 的监听地址不在本卡改（部署 profile 归 W7）；dev 默认保持现状，卡内备注。

## 4. 可写白名单

- `scripts/docker-compose.yml`、`scripts/dev.ps1`、`scripts/verify-redis.ps1`（仅 healthcheck/变量）。
- `ai-python/app/core/config.py`（仅 redis_password、ag_permission_enabled、ag_permission_enforce_mode）。
- `ai-python/app/core/state.py`（仅 redis password）。
- `ai-python/app/safety/rate_limit.py`（仅同步客户端 password，一行；不改限流算法）。
- `ai-python/app/core/orchestrator.py`（仅 2978-2984 无上下文分支、`_evaluate_permission_policy` 的 shadow 分支与超时文案；**不碰** 4528/2901-2912/2195-2266/1387-1408）。
- `ai-python/app/safety/permission_policy.py`（**仅**新增 shadow helper，不改规则语义）。
- `backend-java/src/main/resources/application.yml`、`application-dev.yml`（仅 redis password）。
- `backend-java/src/main/java/com/verbot/**` 仅 `tool_permission_requests` DTO/entity/mapper/查询加 `reason_code`。
- `contracts/openapi/java-api.yaml`：仅审批响应 schema 增 `reason_code`（additive），同步契约测试。
- `database/migrations/2026-11-27_tool_permission_reason.sql` + rollback；`database/schema.sql` 同步该列（按派发说明 DB 顺序，在 R-07 之后）。
- 测试：`ai-python/tests/test_ag_permission_policy.py`、`test_orchestrator.py` 相关、Java 审批测试。
- 报告：`doc/电子规划/ag/report/R-03-报告.md`。
- **不改**：`frontend/**`（reason 文案由 R-02/后续 W4.2 接）、`contracts/**`（仅上述 java-api 审批 schema 的 additive 字段）、`app/tools/**`、`app/core/memory.py`。

## 5. 已知陷阱

1. 给 Redis 加密码会让 `dev.ps1`、`verify-redis.ps1`、Java、Python、测试、CI 全部需要变量；先做"空密码兼容"，再切 requirepass。
2. compose 的 `${REDIS_PASSWORD:?}` 在未设置时会让 `docker compose up` 直接失败——这是期望行为，但要在文档与脚本里给出可读提示。
3. `redis-cli -a` 会在 stderr 打印警告；加 `--no-auth-warning`，且不要把密码写进命令行历史/日志（脚本从环境读）。
4. 权限默认开启会让大量既有测试/夹具走到策略层；用 `AG_PERMISSION_ENFORCE_MODE=shadow` 与显式测试开关，不要改测试去"绕过"。
5. `_evaluate_permission_policy` 的 `require` 参数（delegate/团队）在 shadow 下仍应强制执行（团队安全不能 shadow）；只在全局自动策略上 shadow。
6. 无上下文 `deny` 会影响单元测试直调工具；测试应显式提供 task 上下文或断言 deny。
7. 超时文案改动不要改变 `verification_for_blocked_tool` 的 failed 语义；任务仍不得 done。
8. `reason_code` 迁移必须 additive；旧行 NULL 读取时前端显示通用"已拒绝"，不要回填。
9. MySQL 绑定 127.0.0.1 可能影响 WSL2/Docker 其他容器访问；在文档写清，若需要 LAN 用环境覆盖 compose override。
10. 不要在本卡改 Java `server.address`/Vite host，避免破坏真机/WSL 调试（W7 再做 profile）。

## 6. 验收（V-1..V-6）

| # | 判据 | 证据 |
|---|---|---|
| V-1 | 无密码 `redis-cli -p 6380 PING` 返回 NOAUTH；带密码成功 | 命令输出 |
| V-2 | Python `/health`、Java `/health`、一次真任务全链路正常（带密码） | 服务日志 + E2E |
| V-3 | 无任务上下文高风险工具 → deny(no_context)，不再 allow_once | 单测 |
| V-4 | shadow：策略本应 deny 的调用只记 `policy_shadow_deny`，任务不被拦截；enforce 后拦截 | 单测 + 日志 |
| V-5 | 超时/用户拒绝/无审批人三种文案与 `reason_code` 不同 | API/DB 断言 |
| V-6 | compose 端口只绑 127.0.0.1；`netstat` 无 0.0.0.0:6380/3307 | 命令输出 |
| V-7 | 容器内 `MODULE LIST` 仍含 search/timeseries（redis-stack-server 入口）；rate_limit 同步客户端带密码、限流走 Redis 不回退 | 容器命令 + 限流单测 |

## 7. 测试与停手

- 定向：`pytest tests/test_ag_permission_policy.py tests/test_orchestrator.py -k "permission or context"`；Java 审批相关测试；`docker compose config` 校验。
- 不重启现有服务做验证；需要真实验证时由主控在维护窗口执行（本卡允许改 compose，但 Lane 不启动/停止容器）。
- **停手**：需要改 `contracts/**` 接口形状；需要 mandate 复核（Batch 2）；需要前端改文案（交给后续）；密码必须写入代码/报告；发现 Redis 有外部依赖需要非回环绑定。
- 报告含：compose diff、迁移与回滚、shadow 日志样例（脱敏）、未实测项（真容器验证由主控执行）。