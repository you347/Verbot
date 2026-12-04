#!/usr/bin/env bash
# 从 backup-secrets.sh 的 .enc/.meta 恢复 deploy/.env（Linux/macOS）。
#
# 用法：
#   VERBOT_SECRETS_PASSPHRASE='<离线口令>' ./scripts/restore-secrets.sh --backup-file <secrets-xxx.enc>
#   ./scripts/restore-secrets.sh --backup-file <...> --confirm   # 真正覆盖
#
# 默认 dry-run（只校验，不改文件）。--confirm 时先备份现有 env 为
#   .env.pre-restore-secrets-<UTC>，再原子替换；SHA-256 不匹配则拒绝。
set -euo pipefail

REPO_ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
ENV_FILE="$REPO_ROOT/deploy/.env"
BACKUP_FILE=""
CONFIRM=0

while [[ $# -gt 0 ]]; do
  case "$1" in
    --env-file) ENV_FILE="$2"; shift 2 ;;
    --backup-file) BACKUP_FILE="$2"; shift 2 ;;
    --confirm) CONFIRM=1; shift ;;
    -h|--help) sed -n '2,14p' "$0"; exit 0 ;;
    *) echo "未知参数：$1" >&2; exit 64 ;;
  esac
done

if [[ -z "$BACKUP_FILE" || ! -f "$BACKUP_FILE" ]]; then
  echo "需要 --backup-file 指向存在的 .enc" >&2
  exit 66
fi
META_FILE="${BACKUP_FILE%.enc}.meta"
if [[ ! -f "$META_FILE" ]]; then
  echo "缺少指纹文件：$META_FILE" >&2
  exit 66
fi
if [[ -z "${VERBOT_SECRETS_PASSPHRASE:-}" ]]; then
  echo "需要环境变量 VERBOT_SECRETS_PASSPHRASE（离线口令）" >&2
  exit 64
fi
if command -v sha256sum >/dev/null 2>&1; then
  HASH_CMD=(sha256sum)
else
  HASH_CMD=(shasum -a 256)
fi

EXPECTED="$(sed -n 's/^SHA256=//p' "$META_FILE" | head -n 1)"
if [[ -z "$EXPECTED" ]]; then
  echo "指纹文件缺少 SHA256" >&2
  exit 65
fi

TMP="$(mktemp)"
trap 'rm -f "$TMP"' EXIT
if ! openssl enc -d -aes-256-cbc -pbkdf2 -iter 600000 -salt \
  -in "$BACKUP_FILE" -out "$TMP" \
  -pass env:VERBOT_SECRETS_PASSPHRASE; then
  echo "解密失败：口令错误或备份损坏（拒绝恢复）" >&2
  exit 65
fi

ACTUAL="$("${HASH_CMD[@]}" "$TMP" | awk '{print $1}')"
if [[ "$ACTUAL" != "$EXPECTED" ]]; then
  echo "SHA-256 不匹配：口令错误或备份损坏（拒绝恢复）" >&2
  exit 65
fi

if [[ "$CONFIRM" -ne 1 ]]; then
  echo "校验通过（dry-run）。加 --confirm 才会覆盖 $ENV_FILE"
  exit 2
fi

umask 077
if [[ -f "$ENV_FILE" ]]; then
  PRE="$ENV_FILE.pre-restore-secrets-$(date -u +%Y%m%dT%H%M%SZ)"
  mv "$ENV_FILE" "$PRE"
  echo "现有 env 已移走：$PRE"
fi
install -m 600 "$TMP" "$ENV_FILE"
echo "已恢复：$ENV_FILE"