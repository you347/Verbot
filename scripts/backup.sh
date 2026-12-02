#!/usr/bin/env bash
# W8 Linux 备份脚本（与 scripts/backup.ps1 对齐的最小实现）。
#
# 覆盖：MySQL 逻辑备份、Redis /data、ai-python/data、harness spool、uploads、
# 可选 output/；生成 manifest.json（逐文件 sha256）。
# 口令只从环境变量/参数读取，不写入 manifest，不回显。
set -euo pipefail

REPO_ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
OUT_DIR=""
MYSQL_CONTAINER="${MYSQL_CONTAINER:-verbot-mysql}"
REDIS_CONTAINER="${REDIS_CONTAINER:-verbot-redis}"
DATABASE="${MYSQL_DATABASE:-verbot}"
MYSQL_USER="${MYSQL_USER:-root}"
MYSQL_PASSWORD="${MYSQL_PASSWORD:-verbot123}"
REDIS_PASSWORD="${REDIS_PASSWORD:-}"
SKIP_UPLOADS=0
INCLUDE_OUTPUT=0

while [[ $# -gt 0 ]]; do
  case "$1" in
    --out-dir) OUT_DIR="$2"; shift 2 ;;
    --mysql-container) MYSQL_CONTAINER="$2"; shift 2 ;;
    --redis-container) REDIS_CONTAINER="$2"; shift 2 ;;
    --database) DATABASE="$2"; shift 2 ;;
    --mysql-user) MYSQL_USER="$2"; shift 2 ;;
    --mysql-password) MYSQL_PASSWORD="$2"; shift 2 ;;
    --redis-password) REDIS_PASSWORD="$2"; shift 2 ;;
    --skip-uploads) SKIP_UPLOADS=1; shift ;;
    --include-output) INCLUDE_OUTPUT=1; shift ;;
    -h|--help)
      sed -n '2,12p' "$0"; exit 0 ;;
    *) echo "未知参数：$1" >&2; exit 2 ;;
  esac
done

if [[ -z "$REDIS_PASSWORD" ]]; then
  echo "需要 REDIS_PASSWORD（与 compose 一致）" >&2
  exit 1
fi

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

TIMESTAMP="$(date +%Y%m%d-%H%M%S)"
if [[ -z "$OUT_DIR" ]]; then
  OUT_DIR="$REPO_ROOT/database/backup/$TIMESTAMP"
fi
mkdir -p "$OUT_DIR"
echo "[backup] 输出目录：$OUT_DIR"

step() { echo "[backup] $*"; }

step "1/6 MySQL 逻辑备份"
docker exec -e MYSQL_PWD="$MYSQL_PASSWORD" "$MYSQL_CONTAINER" \
  mysqldump -u"$MYSQL_USER" --single-transaction --routines --triggers \
  --databases "$DATABASE" > "$OUT_DIR/mysql-$DATABASE.sql"

step "2/6 Redis BGSAVE + /data"
docker exec -e REDISCLI_AUTH="$REDIS_PASSWORD" "$REDIS_CONTAINER" redis-cli BGSAVE >/dev/null
for _ in $(seq 1 60); do
  progress=$(docker exec -e REDISCLI_AUTH="$REDIS_PASSWORD" "$REDIS_CONTAINER" \
    redis-cli INFO persistence 2>/dev/null | tr -d '\r' | awk -F: '/rdb_bgsave_in_progress/{print $2}')
  [[ "$progress" == "0" ]] && break
  sleep 2
done
mkdir -p "$OUT_DIR/redis-data"
docker cp "$REDIS_CONTAINER:/data/." "$OUT_DIR/redis-data/" >/dev/null

step "3/6 ai-python/data"
if [[ -d "$REPO_ROOT/ai-python/data" ]]; then
  tar -czf "$OUT_DIR/ai-python-data.tar.gz" -C "$REPO_ROOT/ai-python" data
fi

step "4/6 harness spool"
if [[ -d "$REPO_ROOT/.run/harness-spool" ]]; then
  tar -czf "$OUT_DIR/harness-spool.tar.gz" -C "$REPO_ROOT/.run" harness-spool
fi

step "5/6 uploads"
if [[ "$SKIP_UPLOADS" -eq 0 && -d "$REPO_ROOT/.run/verbot-uploads" ]]; then
  tar -czf "$OUT_DIR/uploads.tar.gz" -C "$REPO_ROOT/.run" verbot-uploads
fi

step "6/6 output"
if [[ "$INCLUDE_OUTPUT" -eq 1 && -d "$REPO_ROOT/output" ]]; then
  tar -czf "$OUT_DIR/output.tar.gz" -C "$REPO_ROOT" output
fi

step "manifest"
$PYTHON_BIN - "$OUT_DIR" <<'PY'
import hashlib, json, sys
from datetime import datetime, timezone
from pathlib import Path

out = Path(sys.argv[1])
files = []
for path in sorted(out.rglob("*")):
    if path.is_file() and path.name != "manifest.json":
        digest = hashlib.sha256(path.read_bytes()).hexdigest()
        files.append({"path": str(path.relative_to(out)), "sha256": digest,
                      "bytes": path.stat().st_size})
manifest = {
    "created_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
    "status": "ok",
    "files": files,
}
(out / "manifest.json").write_text(json.dumps(manifest, ensure_ascii=False, indent=2),
                                   encoding="utf-8")
print(f"[backup] manifest: {len(files)} files")
PY

echo "[backup] 完成：$OUT_DIR"