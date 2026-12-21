#!/usr/bin/env python3
"""校验 pip-audit 忽略清单（``.github/security/pip-audit-ignores.json``）。

规则：
- 条目必须包含 ``id`` / ``package`` / ``reason`` / ``expires_at``（YYYY-MM-DD）；
- ``expires_at`` 早于今天（或非法日期）即失败，强制复核并移除/续期；
- 同一 id 不允许重复；
- 清单必须包含 ``reviewed_at`` 与 ``next_review_by``，且 ``next_review_by`` 不早于今天。

用途：CI 在运行 pip-audit 前先执行本脚本；本地可随时运行。
"""

from __future__ import annotations

import json
import re
import sys
from datetime import date
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
DEFAULT_PATH = ROOT / ".github" / "security" / "pip-audit-ignores.json"
ID_RE = re.compile(r"^[A-Z]+-[0-9]{4}-[0-9]+$")
DATE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")


def parse_date(raw: object, field: str, errors: list[str]) -> date | None:
    if not isinstance(raw, str) or not DATE_RE.match(raw):
        errors.append(f"{field} 必须是 YYYY-MM-DD：{raw!r}")
        return None
    try:
        return date.fromisoformat(raw)
    except ValueError:
        errors.append(f"{field} 日期非法：{raw!r}")
        return None


def validate(document: object, today: date | None = None) -> list[str]:
    today = today or date.today()
    errors: list[str] = []
    if not isinstance(document, dict):
        return ["清单顶层必须是 JSON 对象"]
    reviewed = parse_date(document.get("reviewed_at"), "reviewed_at", errors)
    next_review = parse_date(document.get("next_review_by"), "next_review_by", errors)
    if next_review is not None and next_review < today:
        errors.append(f"next_review_by 已过期（{next_review.isoformat()} < {today.isoformat()}），请复核忽略清单")
    if reviewed is not None and next_review is not None and next_review < reviewed:
        errors.append("next_review_by 不得早于 reviewed_at")
    items = document.get("ignores")
    if not isinstance(items, list):
        errors.append("ignores 必须是数组")
        return errors
    seen: set[str] = set()
    for index, item in enumerate(items):
        prefix = f"ignores[{index}]"
        if not isinstance(item, dict):
            errors.append(f"{prefix} 必须是对象")
            continue
        item_id = item.get("id")
        if not isinstance(item_id, str) or not ID_RE.match(item_id):
            errors.append(f"{prefix}.id 非法：{item_id!r}")
        elif item_id in seen:
            errors.append(f"{prefix}.id 重复：{item_id}")
        else:
            seen.add(item_id)
        for key in ("package", "reason"):
            value = item.get(key)
            if not isinstance(value, str) or not value.strip():
                errors.append(f"{prefix}.{key} 不能为空")
        expires = parse_date(item.get("expires_at"), f"{prefix}.expires_at", errors)
        if expires is not None and expires < today:
            errors.append(
                f"{prefix} {item_id} 忽略已到期（{expires.isoformat()} < {today.isoformat()}），"
                "请复核上游修复并移除或续期"
            )
    return errors


def main(argv: list[str]) -> int:
    path = Path(argv[1]) if len(argv) > 1 else DEFAULT_PATH
    try:
        document = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        print(f"[FAIL] 无法读取忽略清单 {path}: {exc}", file=sys.stderr)
        return 1
    errors = validate(document)
    if errors:
        for error in errors:
            print(f"[FAIL] {error}", file=sys.stderr)
        return 1
    count = len(document.get("ignores") or [])
    print(f"[OK] pip-audit 忽略清单有效：{count} 条，next_review_by={document.get('next_review_by')}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv))
