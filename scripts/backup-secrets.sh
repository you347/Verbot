#!/usr/bin/env bash
# 独立加密备份 deploy/.env（Linux/macOS；Windows 用 backup-secrets.ps1）。
#
# 用法：
#   VERBOT_SECRETS_PASSPHRASE='<离线口令>' ./scripts/backup-secrets.sh
#   ./scripts/backup-secrets.sh --env-file deploy/.env --out-dir database/backup/secrets
#
# 产出：secrets-<UTC时间>.enc（AES-256-CBC/PBKDF2）+ .meta（SHA-256 指纹，不含密钥值）。
# 口令不落盘；请离线保管口令、.enc 与 .meta，三者缺一不可恢复。
set -euo pipefail

REPO_ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
ENV_FILE="$REPO_ROOT/deploy/.env"
OUT_DIR="$REPO_ROOT/database/backup/secrets"

while [[ $# -gt 0 ]]; do
  case "$1" in
    --env-file) ENV_FILE="$2"; shift 2 ;;
    --out-dir) OUT_DIR="$2"; shift 2 ;;
    -h|--help) sed -n '2,12p' "$0"; exit 0 ;;
    *) echo "未知参数：$1" >&2; exit 64 ;;
  esac
done

if [[ ! -f "$ENV_FILE" ]]; then
  echo "找不到 env 文件：$ENV_FILE" >&2
  exit 66
fi
if [[ -z "${VERBOT_SECRETS_PASSPHRASE:-}" ]]; then
  echo "需要环境变量 VERBOT_SECRETS_PASSPHRASE（离线口令，不会写入磁盘）" >&2
  exit 64
fi

command -v openssl >/dev/null 2>&1 || { echo "需要 openssl" >&2; exit 69; }
if command -v sha256sum >/dev/null 2>&1; then
  HASH_CMD=(sha256sum)
else
  HASH_CMD=(shasum -a 256)
fi

umask 077
mkdir -p "$OUT_DIR"
STAMP="$(date -u +%Y%m%dT%H%M%SZ)"
ENC_FILE="$OUT_DIR/secrets-$STAMP.enc"
META_FILE="$OUT_DIR/secrets-$STAMP.meta"

FINGERPRINT="$("${HASH_CMD[@]}" "$ENV_FILE" | awk '{print $1}')"

openssl enc -aes-256-cbc -pbkdf2 -iter 600000 -salt \
  -in "$ENV_FILE" -out "$ENC_FILE" \
  -pass env:VERBOT_SECRETS_PASSPHRASE

cat > "$META_FILE" <<EOF
FORMAT=1
ALGORITHM=AES-256-CBC-PBKDF2-600000
SHA256=$FINGERPRINT
CREATED_UTC=$STAMP
SOURCE=$(basename "$ENV_FILE")
EOF

chmod 600 "$ENC_FILE" "$META_FILE"
echo "已加密备份：$ENC_FILE"
echo "指纹文件：$META_FILE（SHA-256 仅用于恢复校验，不含密钥值）"