# Wave C 验收汇总（2026-12-01）

- 基线：`aabc3ae`（已推送）
- 性质：三条子智能体 Lane + 主控集成修正；**未提交/未推送**
- 范围：H3-01 恢复地基、W7 部署镜像/全栈 compose/备份恢复、W3.3/W8.4 上下文压缩

## 1. 交付

### Lane A · H3-01 恢复记录与状态机

- 迁移 `2026-12-01_task_run_recoveries.sql` + rollback；schema 表数 44 → 45。
- `task_run_recoveries`：幂等 create（dedup_key 唯一）、单赢家 claim（CAS + 租约）、
  owner/租约守卫的状态机、终态不可回退、统计补零。
- 主控修正：`pending → failed/cancelled` 无 owner 旁路补 `abandonPending` + service 分支 + 单测。
- 证据：H3 定向 **33 tests / 0 failures / 0 errors**；RealDb 9/9（真实 `verbot_test`）。

### Lane B · W7 部署与备份

- 三服务 Dockerfile + `.dockerignore`；compose `profile: app`；`deploy/.env.example`；
  `scripts/backup.ps1` / `restore.ps1`；`deploy/README.md`。
- 主控修正：工作区卷从仓库根改为 `.run/verbot-workspace`，避免容器看到 `.env/.git`。
- 证据：`docker compose --profile app config` **exit 0**（5 服务）；
  三个 Dockerfile `docker buildx --check` 无告警；compose 默认 `up -d` 仍只起 mysql/redis。
- 已补：完整镜像构建、全栈健康端点、备份成功路径、restore 预演。
- 未验证：`restore -Confirm` 真实覆盖演练、30 分钟干净机器部署计时。

### Lane C · W3.3/W8.4 上下文压缩

- 新模块 `app/context/compression.py`；默认关闭；system/记忆/用户消息不改；
  最近 N 条与 tool 配对保留；确定性摘要；fail-open。
- 事件 `context_compacted`（payload 仅 4 个短字段），YAML/Java/Python 白名单同步。
- 证据：压缩与相关回归 **73 passed**；EventRegistryContractTest 2/2；Java 全量通过。

## 2. 主控集成修正

1. H3 `pending` 旁路（无 owner 的 failed/cancelled）补齐。
2. compose 工作区不再挂仓库根，改 `.run/verbot-workspace`。
3. `test_session_contract` 表数量 44 → 45，并把 `task_run_recoveries` 纳入清单。
4. `test_steer` 补 `semantic_events.emit` no-op fixture，修复无 Java 服务时全量挂起。

## 3. 门禁结果

| 项 | 结果 |
|---|---|
| Java 全量 | **1237 tests / 0 failures / 0 errors / 3 skipped** |
| Python 全量 | **2327 passed / 13 skipped / 0 failed**（`--timeout=180`，21m08s） |
| Python 隔离 16 文件 | 逐个 `--timeout=180` 全过（约 393 passed / 3 skipped） |
| Frontend | `type-check` ×2 通过；**780 passed / 1 skipped** |
| H3 定向 | 33/0/0（4 状态机 + 20 服务 + 9 RealDb） |
| EventRegistry | 2/2 |
| 压缩/相关回归 | 73 passed |
| 契约 | FAIL=0 WARN=8 |
| 迁移 | FAIL=0 WARN=15（新迁移成对 OK） |
| compose | `--profile app config` exit 0，5 服务；默认仍 mysql/redis |
| 备份成功路径 | exit 0；manifest.status=ok；135 文件/41.52MB；mysql+redis+data+spool |
| 恢复预演 | 不带 `-Confirm` exit 2，零修改 |
| 镜像构建 | 3 镜像成功（backend 346MB / ai-python 778MB / frontend 65.6MB） |
| 全栈健康 | Java `/health`+`/actuator/health`、Python `/health`、前端 `/healthz`/首页均 200 |
| `git diff --check` | clean |

说明：完整 `ci.ps1` 首轮在 Python 全量中因 schema 表数旧断言失败（已修）；
第二轮在 `test_steer` 挂起（已补 mock）。修复后 Java/Python 分项全量已通过，
未再重复跑完整 20+ 分钟 CI。

## 4. 残余风险 / 下一步

- W7：镜像构建/全栈健康/备份成功/restore 预演已做；`restore -Confirm` 覆盖演练与 30 分钟计时未做。
- H3：仅 H3-01 地基；H3-02 资格判定、H3-03 Effect resume、H3-04 chaos 未做。
- 压缩：默认关闭；摘要丢早期细节；provider prompt cache 联动未做。
- 部署：容器内工作区路径 `/workspace` 与桌面端 `C:\...` 需产品/前端适配；
  Spring 仍 dev profile；容器内沙箱关闭；requirements 未锁版本。