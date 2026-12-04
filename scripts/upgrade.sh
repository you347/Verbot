#!/usr/bin/env bash
# W8 Linux 一键升级/回滚（与 scripts/upgrade.ps1 对齐的最小实现）。
#
# 升级：确保 mysql/redis 就绪 → 备份 → db_migrate up → compose build/up →
#       三服务健康 → db_migrate verify → 写 .run/upgrade/state.json。
# 回滚：回到 state.previous 的 schema head 与 image tag（不 build）。
set -euo pipefail

REPO_ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$REPO_ROOT"

ENV_FILE="$REPO_ROOT/deploy/.env"
COMPOSE_FILE="$REPO_ROOT/scripts/docker-compose.yml"
STATE_FILE="$REPO_ROOT/.run/upgrade/state.json"
MIGRATIONS_DIR="$REPO_ROOT/database/migrations"
MANIFEST="$REPO_ROOT/deploy/version.json"
MYSQL_CONTAINER="${MYSQL_CONTAINER:-verbot-mysql}"
REDIS_CONTAINER="${REDIS_CONTAINER:-verbot-redis}"
HEALTH_TIMEOUT=180

ROLLBACK=0
DRY_RUN=0
SKIP_BACKUP=0
SKIP_MIGRATIONS=0
SKIP_BUILD=0
SKIP_SMOKE=0
IMAGE_TAG=""

while [[ $# -gt 0 ]]; do
  case "$1" in
    --rollback) ROLLBACK=1; shift ;;
    --dry-run) DRY_RUN=1; shift ;;
    --image-tag) IMAGE_TAG="$2"; shift 2 ;;
    --skip-backup) SKIP_BACKUP=1; shift ;;
    --skip-migrations) SKIP_MIGRATIONS=1; shift ;;
    --skip-build) SKIP_BUILD=1; shift ;;
    --skip-smoke) SKIP_SMOKE=1; shift ;;
    --env-file) ENV_FILE="$2"; shift 2 ;;
    --compose-file) COMPOSE_FILE="$2"; shift 2 ;;
    -h|--help) sed -n '2,8p' "$0"; exit 0 ;;
    *) echo "未知参数：$1" >&2; exit 2 ;;
  esac
done

PYTHON_BIN="${PYTHON_BIN:-}"
if [[ -z "$PYTHON_BIN" ]]; then
  # Windows Git Bash 的 python3 可能是 Store 占位（exit 49），必须验证可执行。
  if command -v python3 >/dev/null 2>&1 && python3 -V >/dev/null 2>&1; then
    PYTHON_BIN=python3
  elif command -v py >/dev/null 2>&1 && py -3.14 -V >/dev/null 2>&1; then
    PYTHON_BIN="py -3.14"
  else
    PYTHON_BIN=python
  fi
fi

step() { echo "==> $*"; }
warn() { echo "[WARN] $*" >&2; }
die() { echo "[ERROR] $*" >&2; exit 1; }

load_env() {
  [[ -f "$ENV_FILE" ]] || die "缺少环境文件: $ENV_FILE (参考 deploy/.env.example)"
  while IFS= read -r line || [[ -n "$line" ]]; do
    line="${line%$'\r'}"
    [[ -z "${line// }" || "$line" == \#* ]] && continue
    [[ "$line" == *=* ]] || continue
    key="${line%%=*}"; value="${line#*=}"
    value="${value%\"}"; value="${value#\"}"; value="${value%\'}"; value="${value#\'}"
    export "$key=$value"
  done < "$ENV_FILE"
  : "${MYSQL_HOST:=127.0.0.1}"; export MYSQL_HOST
  : "${MYSQL_PORT:=${VERBOT_MYSQL_PORT:-3307}}"; export MYSQL_PORT
  : "${MYSQL_USER:=root}"; export MYSQL_USER
  # 相对路径与 docker compose 同基准（compose 文件所在目录 = REPO_ROOT/scripts），
# 否则 ../output 会落到仓库上一级。
  case "$VERBOT_HOST_WORKSPACE_ROOT" in
    /*|[A-Za-z]:*) ;;
    *) VERBOT_HOST_WORKSPACE_ROOT="$REPO_ROOT/scripts/$VERBOT_HOST_WORKSPACE_ROOT" ;;
  esac
  mkdir -p "$VERBOT_HOST_WORKSPACE_ROOT"
  VERBOT_HOST_WORKSPACE_ROOT=$(cd "$VERBOT_HOST_WORKSPACE_ROOT" && (pwd -W 2>/dev/null || pwd))
  export VERBOT_HOST_WORKSPACE_ROOT
  VERBOT_HOST_WORKSPACE_ROOT_ABS=$VERBOT_HOST_WORKSPACE_ROOT
  export VERBOT_HOST_WORKSPACE_ROOT_ABS
  : "${VERBOT_HOST_OUTPUT_DIR:=$REPO_ROOT/output}"
  case "$VERBOT_HOST_OUTPUT_DIR" in
    /*|[A-Za-z]:*) ;;
    *) VERBOT_HOST_OUTPUT_DIR="$REPO_ROOT/scripts/$VERBOT_HOST_OUTPUT_DIR" ;;
  esac
  mkdir -p "$VERBOT_HOST_OUTPUT_DIR"
  VERBOT_HOST_OUTPUT_DIR=$(cd "$VERBOT_HOST_OUTPUT_DIR" && (pwd -W 2>/dev/null || pwd))
  export VERBOT_HOST_OUTPUT_DIR
  VERBOT_HOST_OUTPUT_DIR_ABS=$VERBOT_HOST_OUTPUT_DIR
  export VERBOT_HOST_OUTPUT_DIR_ABS
}

migrate() {
  echo "db_migrate $*"
  $PYTHON_BIN scripts/db_migrate.py "$@" \
    --migrations-dir "$MIGRATIONS_DIR" --manifest "$MANIFEST"
}

status_json() {
  $PYTHON_BIN scripts/db_migrate.py status --json \
    --migrations-dir "$MIGRATIONS_DIR" --manifest "$MANIFEST" 2>/dev/null || true
}

state_get() {  # section field
  [[ -f "$STATE_FILE" ]] || return 0
  $PYTHON_BIN - "$STATE_FILE" "$1" "$2" <<'PY'
import json, sys
try:
    data = json.load(open(sys.argv[1], encoding="utf-8"))
except Exception:
    sys.exit(0)
value = (data.get(sys.argv[2]) or {}).get(sys.argv[3])
print(value or "")
PY
}

state_write() {  # current_tag current_head prev_tag prev_head
  mkdir -p "$(dirname "$STATE_FILE")"
  $PYTHON_BIN - "$STATE_FILE" "$@" <<'PY'
import json, sys
from datetime import datetime
path, ctag, chead, ptag, phead = sys.argv[1:6]
def entry(tag, head):
    return {"image_tag": tag, "schema_head": head} if tag or head else None
data = {
    "current": entry(ctag, chead),
    "previous": entry(ptag, phead),
    "updated_at": datetime.now().astimezone().isoformat(timespec="seconds"),
}
json.dump(data, open(path, "w", encoding="utf-8"), ensure_ascii=False, indent=2)
PY
}

compose() {
  docker compose --env-file "$ENV_FILE" -f "$COMPOSE_FILE" --profile app "$@"
}

wait_container_health() {  # name
  local deadline=$((SECONDS + HEALTH_TIMEOUT))
  while (( SECONDS < deadline )); do
    local status
    status=$(docker inspect -f '{{if .State.Health}}{{.State.Health.Status}}{{else}}none{{end}}' "$1" 2>/dev/null || true)
    [[ "$status" == "healthy" ]] && return 0
    sleep 3
  done
  die "$1 未在 ${HEALTH_TIMEOUT}s 内 healthy"
}

wait_tcp() {  # host port
  $PYTHON_BIN - "$1" "$2" <<'PY'
import socket, sys, time
host, port = sys.argv[1], int(sys.argv[2])
end = time.time() + 120
while time.time() < end:
    s = socket.socket(); s.settimeout(1)
    try:
        if s.connect_ex((host, port)) == 0:
            sys.exit(0)
    finally:
        s.close()
    time.sleep(2)
sys.exit(1)
PY
}

ensure_dependencies() {
  step "确保 MySQL/Redis 就绪"
  compose up -d mysql redis
  wait_container_health "$MYSQL_CONTAINER"
  export MYSQL_PWD="${MYSQL_PASSWORD:-verbot123}"
  local deadline=$((SECONDS + HEALTH_TIMEOUT))
  while (( SECONDS < deadline )); do
    if docker exec -e MYSQL_PWD "$MYSQL_CONTAINER" \
        mysqladmin ping -h 127.0.0.1 -uroot --silent >/dev/null 2>&1; then
      break
    fi
    sleep 2
  done
  if ! docker exec -e MYSQL_PWD "$MYSQL_CONTAINER" \
      mysqladmin ping -h 127.0.0.1 -uroot --silent >/dev/null 2>&1; then
    unset MYSQL_PWD
    die "MySQL TCP ping 未就绪"
  fi
  unset MYSQL_PWD
  wait_tcp 127.0.0.1 "${VERBOT_REDIS_PORT:-6380}" || die "Redis 端口未就绪"
  echo "[OK] mysql tcp-ready / redis port ready"
}

wait_health() {  # url name
  local deadline=$((SECONDS + HEALTH_TIMEOUT))
  while (( SECONDS < deadline )); do
    if curl -fsS --max-time 5 "$1" >/dev/null 2>&1; then
      echo "[OK] $2 $1"
      return 0
    fi
    sleep 3
  done
  die "健康检查超时：$2 $1"
}

run_smoke() {
  step "冒烟：健康 + 迁移一致性"
  wait_health "http://127.0.0.1:${VERBOT_JAVA_PORT:-8082}/health" java
  wait_health "http://127.0.0.1:${VERBOT_PYTHON_PORT:-8000}/health" python
  wait_health "http://127.0.0.1:${VERBOT_FRONTEND_PORT:-5175}/" frontend
  migrate verify --require-no-pending
  warn "任务级 golden smoke 可用 scripts/smoke_compose_task.py（fake LLM）"
}

# ---------------------------------------------------------------------------
load_env
step "W8 upgrade/rollback (bash) repo=$REPO_ROOT"

if [[ "$ROLLBACK" -eq 1 ]]; then
  PREV_TAG=$(state_get previous image_tag)
  PREV_HEAD=$(state_get previous schema_head)
  CUR_TAG=$(state_get current image_tag)
  CUR_HEAD=$(state_get current schema_head)
  [[ -n "$PREV_TAG" || -n "$PREV_HEAD" ]] || die "没有可回滚的上一个版本（state.previous 为空）"
  [[ -n "$IMAGE_TAG" ]] && PREV_TAG="$IMAGE_TAG"
  step "回滚计划：$CUR_TAG/$CUR_HEAD -> $PREV_TAG/$PREV_HEAD"
  if [[ "$DRY_RUN" -eq 1 ]]; then
    if [[ -n "$PREV_HEAD" ]]; then
      echo "[DRY] db_migrate down --to $PREV_HEAD"
    else
      echo "[DRY] db_migrate down --all"
    fi
    echo "[DRY] VERBOT_IMAGE_TAG=$PREV_TAG docker compose up -d"
    echo "[DRY] 未执行任何变更"
    exit 0
  fi
  ensure_dependencies
  if [[ "$SKIP_MIGRATIONS" -eq 0 ]]; then
    if [[ -n "$PREV_HEAD" ]]; then migrate down --to "$PREV_HEAD"; else migrate down --all; fi
  fi
  export VERBOT_IMAGE_TAG="$PREV_TAG"
  compose up -d
  [[ "$SKIP_SMOKE" -eq 0 ]] && run_smoke
  state_write "$PREV_TAG" "$PREV_HEAD" "" ""
  step "回滚完成：$PREV_TAG"
  exit 0
fi

[[ -n "$IMAGE_TAG" ]] || IMAGE_TAG=$(git -C "$REPO_ROOT" rev-parse --short HEAD)
CUR_TAG=$(state_get current image_tag)
CUR_HEAD=$(state_get current schema_head)
STATUS_JSON=$(status_json)
if [[ -n "$STATUS_JSON" ]]; then
  HEAD=$(printf '%s' "$STATUS_JSON" | $PYTHON_BIN -c 'import json,sys;print(json.load(sys.stdin).get("head") or "")')
  PENDING=$(printf '%s' "$STATUS_JSON" | $PYTHON_BIN -c 'import json,sys;print(len(json.load(sys.stdin).get("pending") or []))')
  [[ -z "$CUR_HEAD" ]] && CUR_HEAD="$HEAD"
  echo "schema head=$HEAD pending=$PENDING"
fi

if [[ "$DRY_RUN" -eq 1 ]]; then
  step "升级计划：${CUR_TAG:-<unknown>} -> $IMAGE_TAG"
  [[ "$SKIP_BACKUP" -eq 0 ]] && echo "[DRY] 备份：scripts/backup.sh"
  if [[ "$SKIP_MIGRATIONS" -eq 0 ]]; then
    echo "[DRY] db_migrate up（pending ${PENDING:-?} 个）"
    printf '%s' "$STATUS_JSON" | $PYTHON_BIN -c 'import json,sys
for name in (json.load(sys.stdin).get("pending") or []): print("[DRY]   up", name)' 2>/dev/null || true
  fi
  [[ "$SKIP_BUILD" -eq 0 ]] && echo "[DRY] VERBOT_IMAGE_TAG=$IMAGE_TAG docker compose build"
  echo "[DRY] VERBOT_IMAGE_TAG=$IMAGE_TAG docker compose up -d"
  echo "[DRY] 未执行任何变更"
  exit 0
fi

ensure_dependencies

if [[ "$SKIP_BACKUP" -eq 0 ]]; then
  step "备份数据库/Redis/SQLite/spool"
  MYSQL_PASSWORD="${MYSQL_PASSWORD:-verbot123}" REDIS_PASSWORD="${REDIS_PASSWORD:-}" \
    "$REPO_ROOT/scripts/backup.sh" --mysql-container "$MYSQL_CONTAINER" \
    --redis-container "$REDIS_CONTAINER"
else
  warn "已跳过备份（--skip-backup）；生产升级不建议"
fi

if [[ "$SKIP_MIGRATIONS" -eq 0 ]]; then
  step "应用数据库迁移（up）"
  migrate up
else
  warn "已跳过迁移（--skip-migrations）"
fi

step "构建并拉起目标镜像"
export VERBOT_IMAGE_TAG="$IMAGE_TAG"
[[ "$SKIP_BUILD" -eq 0 ]] && compose build
compose up -d
[[ "$SKIP_SMOKE" -eq 0 ]] && run_smoke

NEW_JSON=$(status_json)
NEW_HEAD=$(printf '%s' "$NEW_JSON" | $PYTHON_BIN -c 'import json,sys;print(json.load(sys.stdin).get("head") or "")' 2>/dev/null || true)
PREV_TAG=""; PREV_HEAD=""
if [[ -n "$CUR_TAG" ]]; then PREV_TAG="$CUR_TAG"; PREV_HEAD="$CUR_HEAD"; fi
state_write "$IMAGE_TAG" "$NEW_HEAD" "$PREV_TAG" "$PREV_HEAD"
step "升级完成：$IMAGE_TAG（schema ${NEW_HEAD:-unknown}）"