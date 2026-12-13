#!/usr/bin/env python3
"""R-06 数据库迁移最小门禁（跨平台实现；原脚本为 check_migrations.ps1）。

校验 database/migrations/*.sql：
  1. 文件名日期前缀单调不减（yyyy-MM-dd，按文件名排序）；
  2. 2026-11-22 及之后的新迁移必须提供成对的 <name>_rollback.sql；
     更早的历史迁移缺少回滚文件时只 WARN（legacy 债务，不阻断 CI）；
  3. 每个 *_rollback.sql 必须有对应的基础迁移；
  4. database 根目录只允许 schema.sql 与 seed*.sql。

只读文件，不连接 MySQL、不执行任何 SQL、不读取 .env。
退出码：0 = 通过（允许 WARN）；1 = 存在 FAIL。
"""

from __future__ import annotations

import argparse
import re
import sys
from dataclasses import dataclass
from datetime import date, datetime
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]

NAME_RE = re.compile(r"^(\d{4}-\d{2}-\d{2})_([A-Za-z0-9][A-Za-z0-9_.-]*)\.sql$")
SEED_RE = re.compile(r"^seed(-[A-Za-z0-9_.-]+)?\.sql$")
INLINE_ROLLBACK_RE = re.compile(r"(?im)^\s*--[^\r\n]*(回滚|rollback)")


@dataclass(frozen=True)
class BaseMigration:
    name: str
    stem: str
    day: date
    path: Path


class Reporter:
    def __init__(self) -> None:
        self.fails = 0
        self.warns = 0

    def ok(self, message: str) -> None:
        print(f"[OK]   {message}")

    def warn(self, message: str) -> None:
        self.warns += 1
        print(f"[WARN] {message}")

    def fail(self, message: str) -> None:
        self.fails += 1
        print(f"[FAIL] {message}")


def parse_date_prefix(text: str) -> date | None:
    try:
        return datetime.strptime(text, "%Y-%m-%d").date()
    except ValueError:
        return None


def check_database_root(database_root: Path, reporter: Reporter) -> None:
    if not database_root.is_dir():
        reporter.fail(f"database 根目录不存在: {database_root}")
        return

    fail_before = reporter.fails
    if not (database_root / "schema.sql").is_file():
        reporter.fail("database/schema.sql 缺失")

    for path in sorted(database_root.glob("*.sql"), key=lambda item: item.name):
        name = path.name
        if name == "schema.sql" or SEED_RE.match(name):
            continue
        reporter.fail(f"database 根目录出现非 schema/seed SQL 文件: {name}")

    if reporter.fails == fail_before:
        reporter.ok("database 根目录仅含 schema.sql / seed*.sql")


def check_migrations(
    migrations_dir: Path,
    database_root: Path,
    legacy_cutoff: str,
) -> int:
    reporter = Reporter()

    print("=== 迁移检查 ===")
    print(f"repo       = {REPO_ROOT}")
    print(f"migrations = {migrations_dir}")
    print(f"database   = {database_root}")

    check_database_root(database_root, reporter)

    cutoff = parse_date_prefix(legacy_cutoff)
    if cutoff is None:
        reporter.fail(f"LegacyCutoff 格式非法（要求 yyyy-MM-dd）: {legacy_cutoff}")
        print(f"结果: FAIL={reporter.fails} WARN={reporter.warns}")
        return 1

    if not migrations_dir.is_dir():
        reporter.fail(f"迁移目录不存在: {migrations_dir}")
        print(f"结果: FAIL={reporter.fails} WARN={reporter.warns}")
        return 1

    migration_files = sorted(
        (path for path in migrations_dir.iterdir() if path.is_file() and path.suffix == ".sql"),
        key=lambda item: item.name,
    )
    if not migration_files:
        reporter.fail("迁移目录为空")

    base_entries: dict[str, BaseMigration] = {}
    base_count = 0
    rollback_count = 0
    previous_day: date | None = None
    previous_name = ""

    for path in migration_files:
        name = path.name
        match = NAME_RE.match(name)
        if not match:
            reporter.fail(f"文件名不符合 yyyy-MM-dd_<name>.sql: {name}")
            continue

        day = parse_date_prefix(match.group(1))
        if day is None:
            reporter.fail(f"文件名日期非法: {name}")
            continue

        if previous_day is not None and day < previous_day:
            reporter.fail(f"迁移日期回退: {name} 在 {previous_name} 之后")
        previous_day = day
        previous_name = name

        stem = name[: -len(".sql")]
        if stem.endswith("_rollback"):
            rollback_count += 1
            base_name = stem[: -len("_rollback")] + ".sql"
            if base_name not in base_entries:
                reporter.fail(f"孤立回滚文件（找不到基础迁移 {base_name}）: {name}")
        else:
            base_count += 1
            base_entries[name] = BaseMigration(name=name, stem=stem, day=day, path=path)

    for entry in sorted(base_entries.values(), key=lambda item: item.name):
        rollback_name = f"{entry.stem}_rollback.sql"
        rollback_path = migrations_dir / rollback_name
        is_legacy = entry.day < cutoff

        if rollback_path.is_file():
            reporter.ok(f"成对回滚: {entry.name} <-> {rollback_name}")
            continue

        content = entry.path.read_text(encoding="utf-8", errors="replace")
        has_inline_rollback = bool(INLINE_ROLLBACK_RE.search(content))

        if is_legacy:
            if has_inline_rollback:
                reporter.warn(
                    f"legacy 迁移仅有文件内回滚注释（建议补 {rollback_name}）: {entry.name}"
                )
            else:
                reporter.warn(f"legacy 迁移无回滚（历史债务，不阻断 CI）: {entry.name}")
        elif has_inline_rollback:
            reporter.fail(
                f"新迁移必须提供独立回滚文件 {rollback_name}"
                f"（文件内注释不算成对）: {entry.name}"
            )
        else:
            reporter.fail(f"新迁移缺少成对回滚文件 {rollback_name}: {entry.name}")

    print()
    print(
        f"迁移文件: 共 {len(migration_files)} 个"
        f"（基础 {base_count} / 回滚 {rollback_count}）；legacy 宽限截止 {legacy_cutoff}"
    )
    print(f"结果: FAIL={reporter.fails} WARN={reporter.warns}")
    return 1 if reporter.fails else 0


def main(argv: list[str] | None = None) -> int:
    try:
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
        sys.stderr.reconfigure(encoding="utf-8", errors="replace")
    except Exception:  # pragma: no cover - 非标准流
        pass

    parser = argparse.ArgumentParser(description="Verbot 数据库迁移只读门禁")
    parser.add_argument(
        "--migrations-dir",
        default=str(REPO_ROOT / "database" / "migrations"),
        help="迁移目录，默认 <repo>/database/migrations",
    )
    parser.add_argument(
        "--database-root",
        default=str(REPO_ROOT / "database"),
        help="database 根目录，默认 <repo>/database",
    )
    parser.add_argument(
        "--legacy-cutoff",
        default="2026-11-22",
        help="历史迁移宽限截止日（含当日之前只 WARN），默认 2026-11-22",
    )
    args = parser.parse_args(argv)

    return check_migrations(
        Path(args.migrations_dir),
        Path(args.database_root),
        args.legacy_cutoff,
    )


if __name__ == "__main__":
    raise SystemExit(main())
