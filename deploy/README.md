# Verbot 部署指南（W7 · 2026-11-30）

> 范围：三个应用镜像（ai-python / backend-java / frontend）、`scripts/docker-compose.yml` 的 `app` profile、
> 配置分层（`deploy/.env.example`）、备份/恢复（`scripts/backup.ps1` / `scripts/restore.ps1`）。
> 目标：干净机器 30 分钟内跑起全栈；一条命令升级/回滚。
> 本文与 `doc/wavec/W7-部署报告.md` 配套，后者记录验证结果与未验证项。

---

## 1. 目录与镜像

| 组件 | Dockerfile | 构建上下文 | 基础镜像 | 容器端口 | 健康检查 |
|---|---|---|---|---|---|
| Python AI 服务 | `ai-python/Dockerfile` | `ai-python/` | `python:3.13-slim-bookworm` | 8000 | `GET /health` |
| Java 后端 | `backend-java/Dockerfile` | `backend-java/` | maven 构建 → `eclipse-temurin:21-jre-jammy` | 8082 | `GET /actuator/health` |
| 前端 | `frontend/Dockerfile` | `frontend/` | `node:20-alpine` 构建 → `nginx:1.27-alpine` | 80 | `GET /healthz` |

三个镜像均以非 root（uid 10001；nginx 保持官方默认）运行，均不包含 `.env` / `.env.*`（见各目录 `.dockerignore`）。

单独构建：

```powershell
docker build -t verbot/ai-python:local ai-python
docker build -t verbot/backend-java:local backend-java
docker build -t verbot/frontend:local frontend
```

---

## 2. compose 服务 / 卷 / 端口

`scripts/docker-compose.yml`：

- **默认（无 profile）**：只启动 `mysql` + `redis`，与升级前完全一致；`up -d` / `down` 语义不变。
- **`--profile app`**：在 mysql/redis 之上追加 `ai-python`、`java`、`frontend`。

| 服务 | 容器名 | 宿主端口（仅 127.0.0.1） | 依赖（healthy 才启动） | 说明 |
|---|---|---|---|---|
| mysql | verbot-mysql | `${VERBOT_MYSQL_PORT:-3307}` → 3306 | — | 数据卷 `mysql-data`；初始化脚本 `database/`（仅空卷时执行） |
| redis | verbot-redis | `${VERBOT_REDIS_PORT:-6380}` → 6379，`${VERBOT_REDISINSIGHT_PORT:-8002}` → 8001 | — | 数据卷 `redis-data`；requirepass 必填 |
| ai-python | verbot-ai-python | `${VERBOT_PYTHON_PORT:-8000}` → 8000 | mysql, redis | 卷：`ai-python/data`、`.run/verbot-workspace`(`/workspaces`)、`output`(`/workspaces/output`)、spool；挂 `docker.sock` |
| java | verbot-java | `${VERBOT_JAVA_PORT:-8082}` → 8082 | mysql, redis | 卷：`.run/verbot-workspace`(`/workspaces`)、`output`(`/workspaces/output`)、`.run/verbot-uploads`、`.run/harness-spool` |
| frontend | verbot-frontend | `${VERBOT_FRONTEND_PORT:-5175}` → 80 | java, ai-python | 静态站点 + `/healthz` |

容器内路径约定（Java/Python 必须一致，否则产出登记、Job spool 会互相看不见）：

| 宿主（相对 `scripts/`） | 容器内 | 用途 |
|---|---|---|
| `ai-python/data/` | `/app/data` | checkpointer / effect SQLite、chroma 向量库 |
| `../output/` | `/workspaces/output` | 产出文件（`SANDBOX_OUTPUT_DIR` / `VERBOT_OUTPUT_ALLOWED_ROOTS`） |
| `../.run/harness-spool/` | `/spool` | Harness 后台 Job 输出（`HARNESS_SPOOL_DIR` / `VERBOT_HARNESS_SPOOL_DIR`） |
| `../.run/verbot-uploads/` | `/app/uploads` | Java 上传附件（`VERBOT_FILE_UPLOAD_DIR`） |
| `../.run/verbot-workspace/` | `/workspaces` | 任务工作区根（`VERBOT_WORKSPACE_ALLOWED_ROOTS=/workspaces`；**不挂仓库根**，避免容器看到 `.env/.git`） |

> **工作区注意**：容器模式下 Agent 使用的工作区路径是**容器路径**（`/workspaces/<子目录>`）。
> 桌面端（Tauri）原生选择器拿到的是宿主路径（如 `C:\work\proj`），前端会先调
> `POST /api/v1/workspaces/resolve`，由 Java 按 `VERBOT_WORKSPACE_HOST_ROOT` 相对映射到
> `/workspaces` 下并做白名单校验；不选工作区时，首次发送消息会在 `/workspaces` 下懒创建
> `yyyyMMdd-HHmmss-xxxx`。Linux 容器内的 Java 用字符串级路径归一化处理 Windows 盘符，
> 不依赖宿主文件系统。不要在仓库根放任务文件，也不要挂载仓库根。

### 端口与服务地址对齐

- Java ← `PYTHON_BASE_URL=http://ai-python:8000`（compose 内网），Python → `JAVA_API_BASE_URL=http://java:8082`。
- 前端构建期地址默认 `http://localhost:8082` / `ws://localhost:8000/ws/agent_status` / `http://localhost:8000`，
  因此宿主必须能访问 8082/8000（compose 已把它们绑到 127.0.0.1）。CORS 与 WS Origin 白名单默认放行 `http://localhost:5175`，与 nginx 宿主端口一致。
- 若改用反向代理/单端口方案，必须用 `--build-arg VITE_WS_URL=...` 重新构建前端（WebSocket 不能用相对路径），
  并同步 Java `verbot.cors.allowed-origins`（当前为硬编码默认值，W7 未改动业务配置）。

---

## 3. 干净机器启动（30 分钟清单）

### 前置

- Windows 10/11 + Docker Desktop（启用 WSL2 后端），或 Linux + Docker Engine 24+ / Compose v2.20+。
- 仓库已 clone；PowerShell 5.1+。
- 端口全部可配：`VERBOT_MYSQL_PORT` / `VERBOT_REDIS_PORT` / `VERBOT_PYTHON_PORT` /
  `VERBOT_JAVA_PORT` / `VERBOT_FRONTEND_PORT`（默认 3307/6380/8000/8082/5175）；
  若本机开发服务占用默认端口，改 `deploy/.env` 即可，不必停 dev。
- 工作区根：`VERBOT_HOST_WORKSPACE_ROOT`（挂载到容器 `/workspaces`，默认
  `../.run/verbot-workspace`）；桌面/Tauri 选目录后由 Java 映射到该根内的容器路径。
- 沙箱：默认 `SANDBOX_ENABLED=true`，会挂宿主 `/var/run/docker.sock`；仅适合可信单用户。
  Python 容器以非 root 运行，需与 socket 同组：Docker Desktop 默认 `VERBOT_DOCKER_GID=0`；
  Linux 用 `stat -c %g /var/run/docker.sock` 填。首次需
  `docker compose -f ai-python/sandbox/docker-compose.yml build` 预构建两个 sandbox 镜像。

### 步骤（预计 15–25 分钟，取决于镜像拉取/编译）

1. **准备环境文件**（约 1 分钟）

   ```powershell
   Copy-Item deploy\.env.example deploy\.env
   # 编辑 deploy\.env：把 <CHANGE_ME...> 全部替换为真实值
   ```

   必填：`JWT_SECRET`、`VERBOT_INTERNAL_KEY`、`REDIS_PASSWORD`；MySQL 默认口令 `verbot123` 仅限本机。

2. **启动依赖并初始化数据库**（约 2 分钟，首次拉取镜像更久）

   ```powershell
   docker compose --env-file deploy/.env -f scripts/docker-compose.yml up -d mysql redis
   docker compose -f scripts/docker-compose.yml ps
   ```

   首次空卷时 `database/schema.sql` + `database/seed.sql` 自动执行；已有数据卷不会重跑。
   历史增量迁移仍按原约定由 `scripts/dev.ps1` / `scripts/check_migrations.ps1` 应用（W7 未改变）。

3. **构建并启动全栈**（约 10–20 分钟，首次需下载 Maven/npm/PyPI 依赖）

   ```powershell
   $env:VERBOT_IMAGE_TAG = (git rev-parse --short HEAD)   # 发布 tag，用于回滚
   docker compose --env-file deploy/.env -f scripts/docker-compose.yml --profile app up -d --build
   ```

4. **健康检查**（约 2 分钟）

   ```powershell
   docker compose -f scripts/docker-compose.yml --profile app ps
   Invoke-RestMethod http://localhost:8000/health          # Python
   Invoke-RestMethod http://localhost:8082/actuator/health # Java（status=UP）
   Invoke-WebRequest http://localhost:5175/healthz         # 前端（ok）
   ```

   五个容器应全部 `healthy`（frontend 依赖 java/ai-python healthy 后才会启动，故首次会等待 1–2 分钟）。

5. **冒烟**（约 3 分钟）

   - 浏览器打开 `http://localhost:5175`，用 seed 的 demo 账号登录（见 `doc`/`README` 的 demo 登录说明）。
   - 发一个"写一个 md 文件"的简单任务，确认任务 done、产出可下载。
   - 语音/WS 需要 `JWT_SECRET` 两侧一致；若 WS 连不上，先查 `docker logs verbot-ai-python` 的 Origin/JWT 报错。

6. **备份一次**（约 1 分钟）

   ```powershell
   $env:MYSQL_PASSWORD='verbot123'; $env:REDIS_PASSWORD='<与 deploy/.env 一致>'
   .\scripts\backup.ps1
   ```

   产物在 `database/backup/<时间戳>/`（已 gitignore）。

### 缺失变量的行为

- `REDIS_PASSWORD` / `JWT_SECRET` / `VERBOT_INTERNAL_KEY` 缺失时，`docker compose` 直接报错退出（`${VAR:?}`）。
- `DASHSCOPE_API_KEY` 为空：服务可启动、健康检查通过，但对话类任务失败（Python 侧显式报"未配置密钥"）。
- `API_KEY_SECRET` 为空：Java 启动成功，但 API Key 加解密不可用（发起对话会提示未配置）。

---

## 4. 升级与回滚

### 推荐：一键升级/回滚（W8）

```powershell
# 计划（只打印 pending 迁移与镜像步骤，零变更）
.\scripts\upgrade.ps1 -DryRun

# 升级：备份 → db_migrate up → compose build → up -d → 健康/迁移核对
.\scripts\upgrade.ps1                       # tag = git short SHA
.\scripts\upgrade.ps1 -ImageTag 138792c
.\scripts\upgrade.ps1 -SkipBuild -ImageTag <已构建tag>

# 回滚到上一次成功升级（state.previous）
.\scripts\upgrade.ps1 -Rollback
.\scripts\upgrade.ps1 -Rollback -DryRun
```

- 自动先确保 MySQL/Redis 就绪（`compose up -d mysql redis` + 健康/端口等待）；
- 默认**先备份**（`scripts/backup.ps1`）；`-SkipBackup` 仅限本地/演练；
- Linux/macOS 等价：`bash scripts/upgrade.sh --dry-run`、`--image-tag <tag>`、`--rollback`
  （备份走 `scripts/backup.sh`）；
- 状态：`.run/upgrade/state.json` 记录 `current/previous` 的 `image_tag` 与 `schema_head`；
- 迁移登记：`scripts/db_migrate.py`（见下）；升级结束执行
  `db_migrate verify --require-no-pending`；
- 健康检查：Java `8082/health`、Python `8000/health`、前端 `5175/`；
- 任务级 golden smoke：可手动执行，或用 fake LLM 演练脚本（无真实 Key/费用）：

```powershell
# stack env 额外设置：
#   DASHSCOPE_API_KEY=fake
#   DASHSCOPE_BASE_URL=http://host.docker.internal:18099/v1
#   BAILIAN_MODEL=fake  BAILIAN_MODEL_REASONING=fake
py -3.14 scripts/smoke_compose_task.py --mysql-password <pwd> --api-key-secret <hex>
```

脚本会启动本地 fake OpenAI（18099）、登录、创建 plan 任务、approve、等待 done 并握手 WS。

### 迁移执行器（W8）

```powershell
py -3.14 scripts/db_migrate.py status --json
py -3.14 scripts/db_migrate.py up                  # 应用 pending（默认容忍对象已存在错误码）
py -3.14 scripts/db_migrate.py up --dry-run
py -3.14 scripts/db_migrate.py down --steps 1      # 或 --to <file> / --all
py -3.14 scripts/db_migrate.py verify --require-no-pending
py -3.14 scripts/db_migrate.py baseline --yes      # 既有库首次接登记表（不执行 SQL）
```

- `schema_migrations` 在原 `filename` 基础上追加 `checksum/execution_ms/direction`；
- 已应用文件内容变化 → `drift`，`up/verify` 拒绝（确认后 `--allow-drift`）；
- `deploy/version.json#schema_version` 与库 head 对账；不一致 `verify` 失败；
- 回滚必须存在成对 `*_rollback.sql`，否则 preflight 直接拒绝；
- 历史迁移含硬编码 `USE verbot;`：同库跳过、跨库默认拒绝；测试库用
  `--allow-use-rewrite` 显式放行。

### 手工：升级（构建新 tag → 起新容器）

```powershell
$env:VERBOT_IMAGE_TAG = (git rev-parse --short HEAD)
docker compose --env-file deploy/.env -f scripts/docker-compose.yml --profile app build
docker compose --env-file deploy/.env -f scripts/docker-compose.yml --profile app up -d
```

- 镜像命名：`verbot/ai-python:<tag>`、`verbot/backend-java:<tag>`、`verbot/frontend:<tag>`。
- 数据库迁移：先备份，再按 `database/migrations/` 的 up/down 执行；本波未新增迁移。

### 回滚（上一镜像 tag）

```powershell
# 1) 查看现有 tag
docker images "verbot/*"

# 2) 指定上一 tag 重新拉起（不要加 --build，避免重编）
$env:VERBOT_IMAGE_TAG = '<上一 tag，如 821b13e>'
docker compose --env-file deploy/.env -f scripts/docker-compose.yml --profile app up -d

# 3) 如本次升级含数据库迁移，先执行对应 down 迁移，再用备份恢复（见下）
```

冒烟 5 项（每次升级/回滚后执行）：三个健康检查 + 一次简单任务 done + 一次 WS/语音连通。

---

## 5. 备份与恢复

### 备份 `scripts/backup.ps1`

```powershell
$env:MYSQL_PASSWORD='<口令>'; $env:REDIS_PASSWORD='<口令>'
.\scripts\backup.ps1                       # 输出到 database/backup/<yyyyMMdd-HHmmss>/
.\scripts\backup.ps1 -IncludeOutput        # 额外备份 output/（产出可能很大）
.\scripts\backup.ps1 -OutDir D:\verbot-backups\manual-1
```

覆盖：MySQL 整库 dump、Redis `BGSAVE` 后的 `/data`、`ai-python/data`（SQLite Online Backup API + chroma + proactive）、
`.run/harness-spool`、`.run/verbot-uploads`（`-SkipUploads` 可跳过）、可选 `output/`。
每份备份带 `manifest.json`（逐文件 sha256）。任一步失败 → 非零退出并标记 `status=failed`。

### 恢复 `scripts/restore.ps1`

```powershell
# 预演（不做任何修改，exit 2）
.\scripts\restore.ps1 -BackupDir database\backup\20261130-120000

# 真正执行（必须 -Confirm）
.\scripts\restore.ps1 -BackupDir database\backup\20261130-120000 -Confirm
```

安全语义：

- **必须显式 `-Confirm`**；否则只打印恢复计划。
- 默认先停止 `verbot-frontend` / `verbot-java` / `verbot-ai-python`，恢复后只拉起原本在运行的服务。
- **不直接删除旧数据**：`ai-python/data`、`.run/harness-spool`、`.run/verbot-uploads`、`output/`
  会被改名为 `*.pre-restore-<时间戳>` 保留，确认无误后自行清理。
- MySQL 会 `DROP DATABASE` + 重建 + 导入（整库覆盖）；Redis 用备份内容替换 `/data` 卷。
- `-VerifyHashes` 在恢复前逐文件校验 sha256。
- `-KeepServices` 跳过停服（仅建议在容器未启动时使用；运行中复制 SQLite 可能不一致）。

**恢复不是日常操作**：生产环境应先按 `doc/audit_2026-11-27` 的演练流程在测试库执行一次（每季度），
并确认真实密钥（`JWT_SECRET` / `API_KEY_SECRET`）与备份用途一致——数据备份**不包含**任何密钥。

### 密钥独立加密备份（W8）

```powershell
./scripts/backup-secrets.ps1        # DPAPI CurrentUser 加密 deploy/.env
./scripts/restore-secrets.ps1 -BackupFile "database/backup/secrets/secrets-xxx.dpapi" -Confirm
```

- 输出 `database/backup/secrets/secrets-<ts>.dpapi` + manifest（仅 sha256 指纹，不含值）；
- DPAPI 只能由当前 Windows 用户解密，换机/换用户不可恢复；请离线保管密文+manifest；
- **Linux/macOS**：`VERBOT_SECRETS_PASSPHRASE='<离线口令>' ./scripts/backup-secrets.sh`；
  恢复用 `./scripts/restore-secrets.sh --backup-file ...`（默认 dry-run，`--confirm` 才覆盖），
  AES-256-CBC/PBKDF2 + SHA-256 校验；口令离线保管，不要放进备份包；
- 数据备份默认不包含 `.env`，恢复后必须另外恢复密钥，否则历史 API Key 无法解密。

---

## 6. 已知限制 / 未验证项

1. **镜像构建**：三份应用镜像已在本机完整构建通过；`ai-python/requirements.txt` 未 pin 版本，
   重建结果仍可能随 PyPI 漂移。首次部署请预留网络与时间。
2. **Spring profile 仍为 dev**：数据源 URL 只定义在 `application-dev.yml`，容器通过环境变量覆盖主机名；
   dev profile 的 MyBatis SQL stdout 日志（A4-09）会留在 Java 容器日志里。补 `application-prod.yml` 超出本波允许改动范围。
3. **沙箱**：`SANDBOX_ENABLED` 默认 `true`，容器挂宿主 `/var/run/docker.sock`。这等价于把宿主 Docker
   控制面交给 Python 容器，**仅适合可信单机/单用户**；多租户或不可信环境必须关闭。需预构建
   `verbot-sandbox:py3.13-prebuilt`（`exec` 类工具）与 `verbot-sandbox:py3.13-net`（联网工具）。
4. **工作区映射**：宿主根通过 `VERBOT_WORKSPACE_HOST_ROOT` 配置；手工 compose 时必须填**绝对路径**
   （升级脚本会自动把相对路径解析为绝对路径）。未配置时只接受容器内 `/workspaces/...`。
5. **单机部署定位**：三个端口只绑 `127.0.0.1`；跨机访问需自建反代并调整 CORS / WS Origin / `VITE_*`。
6. **compose 项目名**：沿用目录名 `scripts`（未加 `name:`），避免改动已有数据卷（`scripts_mysql-data` 等）；
   不要随意重命名 compose 目录，否则旧卷不会被复用。
---

## 7. 7×24 进程守护与开机自启

Compose 服务已是 `restart: unless-stopped`；还需保证 Docker Desktop 与外部依赖开机启动。

```powershell
# 登录自启（默认 dry-run，-Confirm 才写计划任务）
.\scripts\ops\install-autostart.ps1 -EnvFile deploy/.env -Confirm
# 同时拉起 Kwey/DayMind（需两仓目录在 Verbot 同级）
.\scripts\ops\install-autostart.ps1 -EnvFile deploy/.env -StartKwey -StartDayMind `
  -KweyVault "C:/path/to/vault" -DayMindBuild -Confirm
# 卸载
.\scripts\ops\install-autostart.ps1 -Remove -Confirm
```

- `scripts/ops/start-all.ps1` 是统一入口：检查 Docker、`compose --profile app up -d`，可选启动
  Kwey/DayMind；端口/环境以 `deploy/.env` 为准。
- Kwey/DayMind 的数据库/API Key 仍由各自仓库配置；本脚本只负责拉起进程。
- Kwey 需传 `-KweyVault`（否则 `/api/health` 可能显示 `vault:null`）；DayMind 生产模式用
  `next start`，`-DayMindBuild` 会先构建。
- start-all 启动后会等待 Kwey `/api/health`、DayMind `/api/health`，失败即报错。
- 监控告警：Prometheus/Grafana 见第 5 节；Alertmanager 通知渠道需按实际 webhook/邮件
  接收端配置，仓库不内置真实凭据。
- 验证：`/actuator/health`、`/health`、`/healthz`；`docker compose ps` 全部 healthy。
- 监控抓取需要显式 `MANAGEMENT_ENDPOINTS_WEB_EXPOSURE_INCLUDE=health,prometheus`（compose 已透传）。
- 本次 shadow 栈：Java 29082 / Python 29000 / frontend 25175；保持 Compose `restart: unless-stopped`。
