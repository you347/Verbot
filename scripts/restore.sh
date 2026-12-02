#!/usr/bin/env bash
# =============================================================================
# Verbot 数据恢复（Linux/macOS/Git Bash，与 scripts/restore.ps1 语义对齐）
# -----------------------------------------------------------------------------
# 安全设计：
#   1. 默认只预演：未显式 --confirm 时打印计划并 exit 2，不做任何修改。
#   2. 只有 --confirm 才执行；执行前校验 manifest.json 与必要备份内容。
#   3. 默认先停止应用服务（frontend/java/ai-python），结束后只拉起原本在跑的；
#      --keep-services 可显式跳过停服（仅建议容器未启动时使用）。
#   4. 不删除旧数据（旧目录改名为 *.pre-restore-<时间戳> 保留）：
#        ai-python/data       ai-python/data.pre-restore-<时间戳>
#        .run/harness-spool   .run/harness-spool.pre-restore-<时间戳>
#        .run/verbot-uploads  .run/verbot-uploads.pre-restore-<时间戳>
#        output/              output.pre-restore-<时间戳>（若备份含 output）
#   5. MySQL：DROP/CREATE 目标库后导入 mysql-<db>.sql（整库覆盖）。
#   6. Redis：用备份 redis-data 替换容器 /data 卷内容（先停 redis，完成后拉起）。
#   7. 口令只从环境变量/参数读取；容器内用 MYSQL_PWD / REDISCLI_AUTH，不回显；
#      manifest 与备份内容不打印（只打印路径/时间/状态/统计）。
#   8. 任一步失败 -> 非零退出；已停止的应用服务不会自动拉起。
#
# 用法（仓库根目录）：
#   bash scripts/restore.sh --backup-dir database/backup/20261130-120000
#     ↑ 仅预演：打印计划后退出（exit 2）
#   bash scripts/restore.sh --backup-dir <dir> --confirm
#   bash scripts/restore.sh --backup-dir <dir> --confirm --verify-hashes
#
# 依赖：备份目录由 scripts/backup.sh 或 scripts/backup.ps1 生成（含 manifest.json）。
# =============================================================================
set -euo pipefail

REPO_ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"

BACKUP_DIR=""
CONFIRM=0
VERIFY_HASHES=0
KEEP_SERVICES=0
MYSQL_CONTAINER="${MYSQL_CONTAINER:-verbot-mysql}"
REDIS_CONTAINER="${REDIS_CONTAINER:-verbot-redis}"
PYTHON_CONTAINER="${PYTHON_CONTAINER:-verbot-ai-python}"
DATABASE="${MYSQL_DATABASE:-verbot}"
MYSQL_USER="${MYSQL_USER:-root}"
MYSQL_PASSWORD="${MYSQL_PASSWORD:-verbot123}"
REDIS_PASSWORD="${REDIS_PASSWORD:-}"

STARTED=0
TEMP_CONTAINER=""
TIMESTAMP=""

die() { echo "[restore] 错误：$*" >&2; exit 1; }
step() { echo "[restore] $*"; }
warn() { echo "[restore] WARN：$*" >&2; }
print_header() {
  awk 'NR > 1 && /^set -euo pipefail/ { exit } NR > 1 { print }' "$0"
}
usage() { print_header; exit 2; }

on_exit() {
  local rc=$?
  if (( rc != 0 && rc != 2 )); then
    if [[ -n "$TEMP_CONTAINER" ]]; then
      docker rm -f "$TEMP_CONTAINER" >/dev/null 2>&1 || true
    fi
    if (( STARTED == 1 )); then
      echo "[restore] 已停止的应用服务不会自动拉起，请修复后手动 docker start（或 compose up -d）。" >&2
    fi
  fi
}
trap on_exit EXIT

while [[ $# -gt 0 ]]; do
  case "$1" in
    --backup-dir) [[ $# -ge 2 ]] || die "参数 --backup-dir 缺少取值"; BACKUP_DIR="$2"; shift 2 ;;
    --confirm) CONFIRM=1; shift ;;
    --verify-hashes) VERIFY_HASHES=1; shift ;;
    --keep-services) KEEP_SERVICES=1; shift ;;
    --mysql-container) [[ $# -ge 2 ]] || die "参数 --mysql-container 缺少取值"; MYSQL_CONTAINER="$2"; shift 2 ;;
    --redis-container) [[ $# -ge 2 ]] || die "参数 --redis-container 缺少取值"; REDIS_CONTAINER="$2"; shift 2 ;;
    --python-container) [[ $# -ge 2 ]] || die "参数 --python-container 缺少取值"; PYTHON_CONTAINER="$2"; shift 2 ;;
    --database) [[ $# -ge 2 ]] || die "参数 --database 缺少取值"; DATABASE="$2"; shift 2 ;;
    --mysql-user) [[ $# -ge 2 ]] || die "参数 --mysql-user 缺少取值"; MYSQL_USER="$2"; shift 2 ;;
    --mysql-password) [[ $# -ge 2 ]] || die "参数 --mysql-password 缺少取值"; MYSQL_PASSWORD="$2"; shift 2 ;;
    --redis-password) [[ $# -ge 2 ]] || die "参数 --redis-password 缺少取值"; REDIS_PASSWORD="$2"; shift 2 ;;
    -h|--help) print_header; exit 0 ;;
    *) echo "未知参数：$1" >&2; usage ;;
  esac
done

# Windows Git Bash 的 python3 可能是 Store 占位（exit 49），必须验证可执行。
PYTHON_BIN="${PYTHON_BIN:-}"
if [[ -z "$PYTHON_BIN" ]]; then
  if command -v python3 >/dev/null 2>&1 && python3 -V >/dev/null 2>&1; then
    PYTHON_BIN=python3
  elif command -v py >/dev/null 2>&1 && py -3.14 -V >/dev/null 2>&1; then
    PYTHON_BIN="py -3.14"
  else
    PYTHON_BIN=python
  fi
fi

# Windows 原生 Python 默认按控制台代码页写中文，强制 UTF-8 以兼容 Git Bash。
PY_RUN() { PYTHONIOENCODING=utf-8 PYTHONUTF8=1 $PYTHON_BIN "$@"; }

[[ -n "$BACKUP_DIR" ]] || die "缺少 --backup-dir（备份目录）"
[[ -d "$BACKUP_DIR" ]] || die "备份目录不存在：$BACKUP_DIR"
BACKUP_DIR="$(cd "$BACKUP_DIR" && pwd)"
MANIFEST="$BACKUP_DIR/manifest.json"
[[ -f "$MANIFEST" ]] || die "备份目录缺少 manifest.json：$BACKUP_DIR"

# ---------------------------------------------------------------------------
# manifest.json（只取 created_at / status / artifacts，不打印内容）
# ---------------------------------------------------------------------------
MANIFEST_RAW="$(
PY_RUN - "$MANIFEST" <<'PY'
import json, sys

try:
    with open(sys.argv[1], encoding="utf-8") as fh:
        data = json.load(fh)
except Exception as exc:  # noqa: BLE001 - 统一转为可读错误
    print("manifest.json 无法解析：%s" % exc, file=sys.stderr)
    sys.exit(3)

if not isinstance(data, dict):
    print("manifest.json 顶层必须是对象", file=sys.stderr)
    sys.exit(3)

print("created_at=" + str(data.get("created_at") or ""))
print("status=" + str(data.get("status") or ""))
for item in data.get("artifacts") or []:
    if isinstance(item, dict) and item.get("type"):
        print("artifact=" + str(item["type"]) + ":" + str(item.get("path") or ""))
PY
)" || die "manifest.json 解析失败：$MANIFEST"

CREATED_AT=""
STATUS=""
ARTIFACTS=()
while IFS= read -r line; do
  case "$line" in
    created_at=*) CREATED_AT="${line#created_at=}" ;;
    status=*) STATUS="${line#status=}" ;;
    artifact=*) ARTIFACTS+=("${line#artifact=}") ;;
  esac
done <<< "$MANIFEST_RAW"

[[ "$STATUS" == "ok" ]] || warn "备份 manifest.status = ${STATUS:-<空>}（可能不完整），继续前请确认。"

# ---------------------------------------------------------------------------
# 备份内容探测：兼容 backup.ps1（目录）与 backup.sh（tar.gz）两种产物
# ---------------------------------------------------------------------------
MYSQL_SQL="$BACKUP_DIR/mysql-$DATABASE.sql"
REDIS_DATA="$BACKUP_DIR/redis-data"
AI_DIR="$BACKUP_DIR/ai-python-data"
AI_TAR="$BACKUP_DIR/ai-python-data.tar.gz"
SPOOL_DIR="$BACKUP_DIR/harness-spool"
SPOOL_TAR="$BACKUP_DIR/harness-spool.tar.gz"
UPLOADS_DIR="$BACKUP_DIR/verbot-uploads"
UPLOADS_TAR="$BACKUP_DIR/uploads.tar.gz"
OUTPUT_DIR="$BACKUP_DIR/output"
OUTPUT_TAR="$BACKUP_DIR/output.tar.gz"

has_ai=0;  [[ -d "$AI_DIR" || -f "$AI_TAR" ]] && has_ai=1
has_spool=0;  [[ -d "$SPOOL_DIR" || -f "$SPOOL_TAR" ]] && has_spool=1
has_uploads=0; [[ -d "$UPLOADS_DIR" || -f "$UPLOADS_TAR" ]] && has_uploads=1
has_output=0; [[ -d "$OUTPUT_DIR" || -f "$OUTPUT_TAR" ]] && has_output=1
has_redis=0;  [[ -d "$REDIS_DATA" ]] && has_redis=1

# ---------------------------------------------------------------------------
# 恢复计划（预演与确认共用）
# ---------------------------------------------------------------------------
echo ''
echo '========== 恢复计划（请逐条确认） =========='
echo "备份目录 : $BACKUP_DIR"
echo "备份时间 : ${CREATED_AT:-<未知>}"
echo "备份状态 : ${STATUS:-<未知>}"
echo "MySQL    : DROP DATABASE IF EXISTS $DATABASE; CREATE DATABASE; 导入 mysql-$DATABASE.sql"
if (( has_redis == 1 )); then
  echo "Redis    : 替换 $REDIS_CONTAINER 的 /data 卷内容"
else
  echo "Redis    : 备份不含 redis-data，跳过"
fi
echo "SQLite   : 替换 ai-python/data（旧目录改名为 data.pre-restore-<时间戳>）"
if (( has_spool == 1 )); then
  echo "spool    : 替换 .run/harness-spool（旧目录改名保留）"
else
  echo "spool    : 备份不含 spool，跳过"
fi
if (( has_uploads == 1 )); then
  echo "uploads  : 替换 .run/verbot-uploads（旧目录改名保留）"
fi
if (( has_output == 1 )); then
  echo "output   : 替换 output/（旧目录改名保留）"
fi
if (( VERIFY_HASHES == 1 )); then
  echo "校验     : 执行前逐文件 sha256（--verify-hashes）"
fi
if (( KEEP_SERVICES == 1 )); then
  echo "服务     : --keep-services：不停应用服务（有数据不一致风险）"
else
  echo "服务     : 先停 frontend/java/$PYTHON_CONTAINER，完成后只拉起原本在跑的"
fi
if [[ ! -f "$MYSQL_SQL" ]]; then
  echo "!! 缺少必要内容：mysql-$DATABASE.sql"
fi
if (( has_ai == 0 )); then
  echo "!! 缺少必要内容：ai-python-data/ 或 ai-python-data.tar.gz"
fi
if (( ${#ARTIFACTS[@]} > 0 )); then
  for item in "${ARTIFACTS[@]}"; do
    rel="${item#*:}"
    rel="$(printf '%s' "$rel" | tr '\\' '/')"
    [[ -n "$rel" ]] || continue
    if [[ "$rel" == /* || "$rel" == *..* ]]; then
      echo "!! manifest 含非法路径：$rel"
    elif [[ ! -e "$BACKUP_DIR/$rel" ]]; then
      echo "!! manifest 声明但缺失：$rel"
    fi
  done
fi
echo '============================================'
echo ''

if (( CONFIRM == 0 )); then
  echo '[restore] 未传 --confirm：仅预演，未做任何修改。确认执行请加 --confirm。'
  exit 2
fi

# ---------------------------------------------------------------------------
# 确认阶段前置校验（任何失败都在改动前退出）
# ---------------------------------------------------------------------------
[[ -f "$MYSQL_SQL" ]] || die "备份缺少必要内容：$MYSQL_SQL"
(( has_ai == 1 )) || die "备份缺少必要内容：$AI_DIR 或 $AI_TAR"
[[ "$DATABASE" =~ ^[A-Za-z0-9_]+$ ]] || die "数据库名不合法：$DATABASE"
[[ -n "$REDIS_PASSWORD" ]] || die "未设置 REDIS_PASSWORD（与 docker-compose.yml 同一变量）"

if (( ${#ARTIFACTS[@]} > 0 )); then
  for item in "${ARTIFACTS[@]}"; do
    rel="${item#*:}"
    rel="$(printf '%s' "$rel" | tr '\\' '/')"
    [[ -n "$rel" ]] || continue
    [[ "$rel" != /* && "$rel" != *..* ]] || die "manifest 含非法路径：$rel"
    [[ -e "$BACKUP_DIR/$rel" ]] || die "manifest 声明但缺失：$rel"
  done
fi

docker version --format '{{.Server.Version}}' >/dev/null 2>&1 \
  || die 'docker 连接失败（daemon 未运行或无权限？）'

container_running() {
  local state
  state="$(docker inspect -f '{{.State.Running}}' "$1" 2>/dev/null || true)"
  [[ "$state" == "true" ]]
}

container_running "$MYSQL_CONTAINER" || die "MySQL 容器未运行：$MYSQL_CONTAINER"

verify_hashes() {
  PY_RUN - "$BACKUP_DIR" "$MANIFEST" <<'PY'
import hashlib
import json
import sys
from pathlib import Path

base = Path(sys.argv[1]).resolve()
try:
    manifest = json.loads(Path(sys.argv[2]).read_text(encoding="utf-8"))
except Exception as exc:  # noqa: BLE001
    print("[restore] manifest.json 无法解析：%s" % exc, file=sys.stderr)
    sys.exit(1)

files = manifest.get("files")
if not isinstance(files, list) or not files:
    print("[restore] WARN：manifest.files 为空，没有可校验的文件", file=sys.stderr)
    print("checked=0 missing=0 bad=0")
    sys.exit(0)

checked = missing = bad = 0
for entry in files:
    if not isinstance(entry, dict):
        continue
    rel = entry.get("path")
    want = str(entry.get("sha256") or "").lower()
    if not rel or not want:
        continue
    rel = str(rel).replace("\\", "/")
    target = (base / rel).resolve()
    try:
        target.relative_to(base)
    except ValueError:
        print("[restore] 非法路径（越界）：%s" % rel, file=sys.stderr)
        bad += 1
        continue
    if not target.is_file():
        print("[restore] 备份文件缺失：%s" % rel, file=sys.stderr)
        missing += 1
        continue
    digest = hashlib.sha256()
    with target.open("rb") as fh:
        for chunk in iter(lambda: fh.read(1024 * 1024), b""):
            digest.update(chunk)
    checked += 1
    if digest.hexdigest() != want:
        print("[restore] sha256 不匹配：%s" % rel, file=sys.stderr)
        bad += 1

print("checked=%d missing=%d bad=%d" % (checked, missing, bad))
sys.exit(0 if (bad == 0 and missing == 0) else 1)
PY
}

run_step() {  # 描述 命令...
  local desc="$1"; shift
  local rc=0
  "$@" || rc=$?
  if (( rc != 0 )); then
    die "$desc 失败（exit=$rc）"
  fi
}

if (( VERIFY_HASHES == 1 )); then
  step '校验 manifest 中全部文件 sha256 ...'
  verify_hashes || die 'sha256 校验失败（详见上方逐文件信息）'
  step '校验通过。'
fi

TIMESTAMP="$(date +%Y%m%d-%H%M%S)"

# ---------------------------------------------------------------------------
# 停止应用服务（幂等；记录原状态用于恢复后拉起）
# ---------------------------------------------------------------------------
FRONTEND_RUNNING=0
JAVA_RUNNING=0
PYTHON_RUNNING=0
container_running verbot-frontend && FRONTEND_RUNNING=1 || true
container_running verbot-java && JAVA_RUNNING=1 || true
container_running "$PYTHON_CONTAINER" && PYTHON_RUNNING=1 || true

STARTED=1
if (( KEEP_SERVICES == 1 )); then
  warn '--keep-services：应用仍在运行，SQLite/spool 复制可能不一致（仅建议在容器未启动时使用）。'
else
  if (( FRONTEND_RUNNING == 1 )); then
    step '停止 verbot-frontend ...'
    run_step '停止 verbot-frontend' docker stop verbot-frontend >/dev/null
  fi
  if (( JAVA_RUNNING == 1 )); then
    step '停止 verbot-java ...'
    run_step '停止 verbot-java' docker stop verbot-java >/dev/null
  fi
  if (( PYTHON_RUNNING == 1 )); then
    step "停止 $PYTHON_CONTAINER ..."
    run_step "停止 $PYTHON_CONTAINER" docker stop "$PYTHON_CONTAINER" >/dev/null
  fi
fi

# ---------------------------------------------------------------------------
# 1. MySQL（DROP/CREATE + 导入；口令走容器内 MYSQL_PWD，不打印）
# ---------------------------------------------------------------------------
step "1/5 恢复 MySQL 数据库 $DATABASE ..."
run_step 'docker cp mysql dump' \
  docker cp "$MYSQL_SQL" "$MYSQL_CONTAINER:/tmp/verbot-restore.sql" >/dev/null
run_step '重建数据库' \
  docker exec -e MYSQL_PWD="$MYSQL_PASSWORD" -e V_USER="$MYSQL_USER" -e V_DB="$DATABASE" \
  "$MYSQL_CONTAINER" sh -c \
  'mysql -u"$V_USER" -e "DROP DATABASE IF EXISTS $V_DB; CREATE DATABASE $V_DB CHARACTER SET utf8mb4 COLLATE utf8mb4_unicode_ci;"'
run_step '导入 mysqldump' \
  docker exec -e MYSQL_PWD="$MYSQL_PASSWORD" -e V_USER="$MYSQL_USER" -e V_DB="$DATABASE" \
  "$MYSQL_CONTAINER" sh -c \
  'mysql -u"$V_USER" --default-character-set=utf8mb4 "$V_DB" < /tmp/verbot-restore.sql'
docker exec "$MYSQL_CONTAINER" sh -c 'rm -f /tmp/verbot-restore.sql' >/dev/null 2>&1 || true
step 'MySQL 导入完成。'

# ---------------------------------------------------------------------------
# 2. Redis（停 redis -> 清空 /data 卷 -> docker cp 备份内容 -> 原状拉起）
# ---------------------------------------------------------------------------
if (( has_redis == 1 )); then
  step '2/5 恢复 Redis 数据卷 ...'
  REDIS_VOLUME="$(docker inspect -f '{{range .Mounts}}{{if eq .Destination "/data"}}{{.Name}}{{end}}{{end}}' "$REDIS_CONTAINER" 2>/dev/null || true)"
  [[ -n "$REDIS_VOLUME" ]] || die "无法解析 $REDIS_CONTAINER 的 /data 卷名"
  REDIS_IMAGE="$(docker inspect -f '{{.Config.Image}}' "$REDIS_CONTAINER" 2>/dev/null || true)"
  [[ -n "$REDIS_IMAGE" ]] || die "无法解析 $REDIS_CONTAINER 的镜像名"

  REDIS_WAS_RUNNING=0
  container_running "$REDIS_CONTAINER" && REDIS_WAS_RUNNING=1 || true
  if (( REDIS_WAS_RUNNING == 1 )); then
    step "停止 $REDIS_CONTAINER ..."
    run_step "停止 $REDIS_CONTAINER" docker stop "$REDIS_CONTAINER" >/dev/null
  fi
  run_step '清空 Redis /data 卷' \
    docker run --rm --entrypoint sh -v "$REDIS_VOLUME:/data" "$REDIS_IMAGE" \
    -c 'rm -rf /data/* /data/.[!.]* 2>/dev/null; true' >/dev/null
  TEMP_CONTAINER="verbot-redis-restore-$$"
  run_step '创建临时容器以写入卷' \
    docker create --name "$TEMP_CONTAINER" -v "$REDIS_VOLUME:/data" "$REDIS_IMAGE" >/dev/null
  run_step '复制 Redis 备份数据' \
    docker cp "$REDIS_DATA/." "$TEMP_CONTAINER:/data/"
  docker rm -f "$TEMP_CONTAINER" >/dev/null 2>&1 || true
  TEMP_CONTAINER=""
  step 'Redis 数据卷替换完成。'
  if (( REDIS_WAS_RUNNING == 1 )); then
    run_step "启动 $REDIS_CONTAINER" docker start "$REDIS_CONTAINER" >/dev/null
  fi
else
  warn '备份不含 redis-data，跳过 Redis 恢复。'
fi

# ---------------------------------------------------------------------------
# 目录类数据：旧目录改名为 *.pre-restore-<时间戳>，再从备份复制/解压
# restore_tree 标签 父目录 目录名 备份目录源 备份tar源
# ---------------------------------------------------------------------------
restore_tree() {
  local label="$1" parent="$2" name="$3" dirsrc="$4" tarsrc="$5"
  local dest="$parent/$name"
  local aside="$dest.pre-restore-$TIMESTAMP"

  if [[ -d "$dirsrc" ]]; then
    step "恢复 $label ..."
    if [[ -e "$dest" ]]; then
      run_step "改名旧 $label" mv "$dest" "$aside"
      step "旧数据已改名：$aside"
    fi
    mkdir -p "$dest"
    run_step "复制 $label" cp -a "$dirsrc/." "$dest/"
    step "$label 恢复完成。"
  elif [[ -f "$tarsrc" ]]; then
    step "恢复 $label ..."
    if [[ -e "$dest" ]]; then
      run_step "改名旧 $label" mv "$dest" "$aside"
      step "旧数据已改名：$aside"
    fi
    mkdir -p "$parent"
    run_step "解压 $label" tar -xzf "$tarsrc" -C "$parent"
    [[ -d "$dest" ]] || die "解压后未找到 $dest（归档内目录名与预期不符？旧数据如有已改名保留）"
    step "$label 恢复完成。"
  else
    step "备份不含 $label，跳过。"
  fi
}

# ---------------------------------------------------------------------------
# 3. ai-python/data
# ---------------------------------------------------------------------------
step '3/5 恢复 ai-python/data ...'
restore_tree 'ai-python/data' "$REPO_ROOT/ai-python" 'data' "$AI_DIR" "$AI_TAR"

# ---------------------------------------------------------------------------
# 4. spool / uploads / output
# ---------------------------------------------------------------------------
step '4/5 恢复 spool / uploads / output ...'
restore_tree '.run/harness-spool' "$REPO_ROOT/.run" 'harness-spool' "$SPOOL_DIR" "$SPOOL_TAR"
restore_tree '.run/verbot-uploads' "$REPO_ROOT/.run" 'verbot-uploads' "$UPLOADS_DIR" "$UPLOADS_TAR"
restore_tree 'output/' "$REPO_ROOT" 'output' "$OUTPUT_DIR" "$OUTPUT_TAR"

# ---------------------------------------------------------------------------
# 5. 校验 + 拉起应用
# ---------------------------------------------------------------------------
step '5/5 校验 ...'
TABLE_COUNT=""
if ! TABLE_COUNT="$(docker exec -e MYSQL_PWD="$MYSQL_PASSWORD" \
    -e V_USER="$MYSQL_USER" -e V_DB="$DATABASE" "$MYSQL_CONTAINER" sh -c \
    'mysql -u"$V_USER" -N -B "$V_DB" -e "SELECT COUNT(*) FROM information_schema.tables WHERE table_schema=DATABASE();"')"; then
  die 'MySQL 表数量校验失败'
fi
TABLE_COUNT="${TABLE_COUNT//$'\r'/}"
step "MySQL 表数量：$TABLE_COUNT"

if container_running "$REDIS_CONTAINER"; then
  PONG="$(docker exec -e REDISCLI_AUTH="$REDIS_PASSWORD" "$REDIS_CONTAINER" redis-cli PING 2>/dev/null || true)"
  PONG="${PONG//$'\r'/}"
  if [[ "$PONG" == "PONG" ]]; then
    step 'Redis PING 正常。'
  else
    warn 'Redis PING 异常，请检查口令/容器日志。'
  fi
else
  run_step "启动 $REDIS_CONTAINER" docker start "$REDIS_CONTAINER" >/dev/null
  step 'Redis 已重新启动（原处于停止状态）。'
fi

if (( KEEP_SERVICES == 0 )); then
  if (( FRONTEND_RUNNING == 1 )); then
    run_step '启动 verbot-frontend' docker start verbot-frontend >/dev/null
    step '已重新启动 verbot-frontend'
  fi
  if (( JAVA_RUNNING == 1 )); then
    run_step '启动 verbot-java' docker start verbot-java >/dev/null
    step '已重新启动 verbot-java'
  fi
  if (( PYTHON_RUNNING == 1 )); then
    run_step "启动 $PYTHON_CONTAINER" docker start "$PYTHON_CONTAINER" >/dev/null
    step "已重新启动 $PYTHON_CONTAINER"
  fi
fi

step '恢复完成。建议执行：docker compose -f scripts/docker-compose.yml --profile app ps 并做一次黄金任务冒烟。'
exit 0