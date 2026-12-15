#!/usr/bin/env python3
"""W8 MySQL 迁移执行器：登记表 + 校验和 + 成对回滚 + dry-run。

为什么需要
----------
``dev.ps1`` 的迁移只记文件名、无可重复校验；升级/回滚缺少统一入口。
本脚本在不改变既有 ``schema_migrations`` 表的前提下补齐：

- ``checksum``：文件内容 SHA-256，检测「已应用文件被改」；
- ``status/verify``：pending / drifted / missing-file / manifest 对账；
- ``up/down``：按文件名顺序应用，按逆序回滚（必须成对 rollback）；
- ``baseline``：已有库首次接入登记表（不执行 SQL，只登记）；
- ``--dry-run``：只打印计划，不写库。

登记表兼容
----------
复用 ``schema_migrations(filename PRIMARY KEY, applied_at, skipped_object_errors)``，
按需 ALTER 追加 ``checksum/execution_ms/direction``；历史行 checksum 为 NULL 时
视为 legacy（不判 drift，``up`` 时回填）。

连接口径（与 Java/Python 一致）
------------------------------
``MYSQL_HOST/MYSQL_PORT/MYSQL_DATABASE/MYSQL_USER|MYSQL_USERNAME/MYSQL_PASSWORD``；
命令行参数优先。**不打印口令**。
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import sys
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Iterable, Optional

try:
    import pymysql
except Exception as exc:  # noqa: BLE001 - 缺依赖时给出可执行提示
    raise SystemExit(f"缺少 pymysql：{type(exc).__name__}（请用项目 Python 环境运行）") from exc

SCRIPTS = Path(__file__).resolve().parent
REPO = SCRIPTS.parent
DEFAULT_MIGRATIONS = REPO / "database" / "migrations"
DEFAULT_MANIFEST = REPO / "deploy" / "version.json"

#: dev.ps1 同口径：一次性 DDL 重跑时的「对象已存在」错误码（按已应用对齐）。
DEFAULT_TOLERATED_CODES = frozenset({1050, 1060, 1061, 1062, 1091, 1826, 3822})

#: 历史迁移兼容改写（2026-12-15）：仅给两处与新版 schema.sql 冲突的旧迁移加
#: fresh-schema 条件守卫（旧库行为逐句不变）；已登记旧校验和的库继续视为未漂移，
#: 并在下一次 up 时自动回填到新校验和，避免升级被误判为 drift。
LEGACY_CHECKSUM_ALIASES: dict[str, dict[str, str]] = {
    "2026-11-28_tool_bindings.sql": {
        "bbaa138034d26baccfba6353fe93d72a92539c9adc63a78b974be9f0612e526e":
            "16fce0ddf2813ea26fcaca93f19d0e0ee0034df7fc0c9ea41545450a00633bf4",
    },
    "2026-12-06_tools_skills_split.sql": {
        "a6d50497300b7d6fb15fecf67f95dc6682b182b7925b5d138dfd165ffdf7bdd8":
            "985450c41781a06676a6865b60c6c02645f483f64112b2d0bd85e8e7f3901260",
    },
}


def _legacy_alias_current(filename: str, recorded_checksum: str | None) -> str | None:
    if not recorded_checksum:
        return None
    return LEGACY_CHECKSUM_ALIASES.get(filename, {}).get(recorded_checksum)


def _checksum_drifted(migration: "Migration", recorded_checksum: str | None) -> bool:
    if not recorded_checksum or recorded_checksum == migration.checksum:
        return False
    return _legacy_alias_current(migration.filename, recorded_checksum) != migration.checksum

_NAME_RE = re.compile(r"^(\d{4}-\d{2}-\d{2})_([A-Za-z0-9][A-Za-z0-9_.-]*)\.sql$")
_DELIMITER_RE = re.compile(r"^\s*DELIMITER\s+(\S+)\s*$", re.IGNORECASE)
_USE_RE = re.compile(r"^\s*USE\s+`?([A-Za-z0-9_$-]+)`?\s*$", re.IGNORECASE)


@dataclass(frozen=True)
class Migration:
    filename: str
    stem: str
    path: Path
    rollback: Optional[Path]
    checksum: str


def _sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def discover(migrations_dir: Path) -> list[Migration]:
    """发现基础迁移（排除 *_rollback.sql），校验命名并配对回滚。"""
    if not migrations_dir.is_dir():
        raise SystemExit(f"迁移目录不存在：{migrations_dir}")
    bases: list[Migration] = []
    for path in sorted(migrations_dir.glob("*.sql")):
        if path.name.endswith("_rollback.sql"):
            continue
        if not _NAME_RE.match(path.name):
            raise SystemExit(f"迁移文件名非法（要求 yyyy-MM-dd_<name>.sql）：{path.name}")
        stem = path.name[:-4]
        rollback = migrations_dir / f"{stem}_rollback.sql"
        bases.append(Migration(path.name, stem, path,
                               rollback if rollback.is_file() else None,
                               _sha256(path)))
    if not bases:
        raise SystemExit(f"迁移目录为空：{migrations_dir}")
    return bases


def _line_comment_start(text: str, i: int) -> bool:
    if text[i] == "#":
        return True
    if text.startswith("--", i):
        return i + 2 >= len(text) or text[i + 2].isspace()
    return False


def split_sql(text: str) -> list[str]:
    """按 MySQL client 语义拆分语句：支持引号/注释与 ``DELIMITER`` 指令。"""
    statements: list[str] = []
    buffer: list[str] = []
    delimiter = ";"
    quote: Optional[str] = None
    in_line_comment = False
    in_block_comment = False

    def flush() -> None:
        statement = "".join(buffer).strip()
        buffer.clear()
        if statement:
            statements.append(statement)

    for raw_line in text.splitlines(keepends=True):
        if (not "".join(buffer).strip() and quote is None
                and not in_line_comment and not in_block_comment):
            match = _DELIMITER_RE.match(raw_line)
            if match:
                delimiter = match.group(1)
                continue
        i = 0
        while i < len(raw_line):
            ch = raw_line[i]
            if in_line_comment:
                if ch == "\n":
                    in_line_comment = False
                    buffer.append("\n")
                i += 1
                continue
            if in_block_comment:
                if raw_line.startswith("*/", i):
                    in_block_comment = False
                    i += 2
                else:
                    i += 1
                continue
            if quote is not None:
                buffer.append(ch)
                if ch == "\\" and i + 1 < len(raw_line):
                    buffer.append(raw_line[i + 1])
                    i += 2
                    continue
                if ch == quote:
                    if i + 1 < len(raw_line) and raw_line[i + 1] == quote:
                        buffer.append(raw_line[i + 1])
                        i += 2
                        continue
                    quote = None
                i += 1
                continue
            if raw_line.startswith("/*", i):
                in_block_comment = True
                i += 2
                continue
            if _line_comment_start(raw_line, i):
                in_line_comment = True
                i += 2 if raw_line.startswith("--", i) else 1
                continue
            if ch in ("'", '"', "`"):
                quote = ch
                buffer.append(ch)
                i += 1
                continue
            if raw_line.startswith(delimiter, i):
                flush()
                i += len(delimiter)
                continue
            buffer.append(ch)
            i += 1
        if in_line_comment:
            in_line_comment = False
            buffer.append("\n")
    flush()
    return statements


def database_name(args: argparse.Namespace) -> str:
    return args.database or os.getenv("MYSQL_DATABASE") or "verbot"


def connect(args: argparse.Namespace):
    host = args.host or os.getenv("MYSQL_HOST") or "127.0.0.1"
    port = int(args.port or os.getenv("MYSQL_PORT") or 3306)
    database = database_name(args)
    user = args.user or os.getenv("MYSQL_USER") or os.getenv("MYSQL_USERNAME") or "root"
    password = args.password if args.password is not None else (os.getenv("MYSQL_PASSWORD") or "")
    return pymysql.connect(
        host=host, port=port, user=user, password=password, database=database,
        charset="utf8mb4", autocommit=True, connect_timeout=10,
    )


def ensure_registry(conn: Any) -> None:
    with conn.cursor() as cur:
        cur.execute(
            "CREATE TABLE IF NOT EXISTS schema_migrations ("
            " filename VARCHAR(255) NOT NULL,"
            " applied_at DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP,"
            " skipped_object_errors INT NOT NULL DEFAULT 0,"
            " PRIMARY KEY (filename)"
            ") ENGINE=InnoDB DEFAULT CHARSET=utf8mb4"
        )
        cur.execute(
            "SELECT COLUMN_NAME FROM information_schema.COLUMNS"
            " WHERE TABLE_SCHEMA=DATABASE() AND TABLE_NAME='schema_migrations'"
        )
        columns = {str(row[0]).lower() for row in cur.fetchall()}
        if "checksum" not in columns:
            cur.execute("ALTER TABLE schema_migrations ADD COLUMN checksum CHAR(64) NULL")
        if "execution_ms" not in columns:
            cur.execute("ALTER TABLE schema_migrations ADD COLUMN execution_ms INT NULL")
        if "direction" not in columns:
            cur.execute(
                "ALTER TABLE schema_migrations ADD COLUMN direction VARCHAR(8)"
                " NOT NULL DEFAULT 'up'"
            )


def applied_rows(conn: Any) -> dict[str, dict[str, Any]]:
    with conn.cursor() as cur:
        cur.execute(
            "SELECT filename, checksum, direction, applied_at, skipped_object_errors"
            " FROM schema_migrations"
        )
        rows = cur.fetchall()
    return {
        str(row[0]): {
            "checksum": row[1],
            "direction": row[2],
            "applied_at": row[3].isoformat(sep=" ") if row[3] else None,
            "skipped": int(row[4] or 0),
        }
        for row in rows
    }


def execute_file(conn: Any, path: Path, *, tolerate_existing: bool,
                 database: str, allow_use_rewrite: bool = False) -> int:
    """执行迁移文件，返回「对象已存在」被对齐的语句数；其它错误原样抛出。

    ``USE`` 安全：历史迁移可能硬编码 ``USE verbot;``；同库直接跳过，
    跨库一律拒绝（否则后续语句与登记表会落到错误数据库）。
    """
    statements = split_sql(path.read_text(encoding="utf-8-sig", errors="replace"))
    skipped = 0
    with conn.cursor() as cur:
        for statement in statements:
            use_match = _USE_RE.match(statement)
            if use_match:
                if use_match.group(1).lower() != database.lower():
                    if not allow_use_rewrite:
                        raise RuntimeError(
                            f"{path.name} 内 USE {use_match.group(1)} 与目标库 "
                            f"{database} 不一致，拒绝执行"
                            "（测试库可显式加 --allow-use-rewrite）")
                    print(
                        f"[WARN] {path.name}: `USE {use_match.group(1)}` 已按目标库 "
                        f"{database} 重写（--allow-use-rewrite）")
                continue
            try:
                cur.execute(statement)
                while cur.nextset():
                    pass
            except pymysql.err.MySQLError as exc:
                code = int(exc.args[0]) if exc.args else 0
                if tolerate_existing and code in DEFAULT_TOLERATED_CODES:
                    skipped += 1
                    continue
                raise RuntimeError(
                    f"{path.name} 第 {statements.index(statement) + 1} 条语句失败"
                    f"（code={code}）：{str(exc.args[1] if len(exc.args) > 1 else exc)[:200]}"
                ) from exc
    return skipped


def _record(conn: Any, migration: Migration, *, elapsed_ms: int,
            skipped: int, direction: str) -> None:
    with conn.cursor() as cur:
        cur.execute(
            "INSERT INTO schema_migrations (filename, checksum, execution_ms, direction,"
            " skipped_object_errors) VALUES (%s,%s,%s,%s,%s)"
            " ON DUPLICATE KEY UPDATE checksum=VALUES(checksum),"
            " execution_ms=VALUES(execution_ms), direction=VALUES(direction),"
            " skipped_object_errors=VALUES(skipped_object_errors)",
            (migration.filename, migration.checksum, elapsed_ms, direction, skipped),
        )


def _drop_record(conn: Any, filename: str) -> None:
    with conn.cursor() as cur:
        cur.execute("DELETE FROM schema_migrations WHERE filename=%s", (filename,))


def _head(migrations: Iterable[Migration], applied: dict[str, dict[str, Any]]) -> str:
    """schema head 用「不含 .sql」的 stem，与 deploy/version.json 对齐。"""
    selected = [m for m in migrations if m.filename in applied]
    return selected[-1].stem if selected else ""


def _normalize_to(value: str, migrations: list[Migration]) -> str:
    """--to 同时接受 filename 与 stem，统一返回 filename。"""
    for migration in migrations:
        if value in (migration.filename, migration.stem):
            return migration.filename
    raise SystemExit(f"--to 不在迁移列表中：{value}")


def _manifest_expected(path: Optional[Path]) -> Optional[str]:
    if path is None or not path.is_file():
        return None
    data = json.loads(path.read_text(encoding="utf-8"))
    value = data.get("schema_version")
    return str(value) if value else None


def cmd_status(args: argparse.Namespace, conn: Any) -> int:
    migrations = discover(args.migrations_dir)
    ensure_registry(conn)
    applied = applied_rows(conn)
    pending = [m.filename for m in migrations if m.filename not in applied]
    drifted = [
        m.filename for m in migrations
        if m.filename in applied
        and _checksum_drifted(m, applied[m.filename]["checksum"])
    ]
    known = {m.filename for m in migrations}
    missing_files = sorted(set(applied) - known)
    head = _head(migrations, applied)
    expected = _manifest_expected(args.manifest)
    manifest_ok = expected is None or expected == head
    payload = {
        "database": args.database or os.getenv("MYSQL_DATABASE") or "verbot",
        "head": head,
        "count_applied": len(applied),
        "pending": pending,
        "drifted": drifted,
        "missing_files": missing_files,
        "legacy_unverified": sorted(
            name for name, row in applied.items() if row["checksum"] is None),
        "manifest_expected": expected,
        "manifest_ok": manifest_ok,
    }
    if args.json:
        print(json.dumps(payload, ensure_ascii=False, indent=2))
    else:
        print(f"数据库: {payload['database']}  head: {head or '<empty>'}")
        print(f"已应用: {len(applied)}  待应用: {len(pending)}")
        if pending:
            print("pending: " + ", ".join(pending))
        if drifted:
            print("DRIFT: " + ", ".join(drifted))
        if missing_files:
            print("MISSING-FILE: " + ", ".join(missing_files))
        if expected is not None and not manifest_ok:
            print(f"MANIFEST: 期望 {expected}，实际 {head or '<empty>'}")
    return 0


def cmd_up(args: argparse.Namespace, conn: Any) -> int:
    migrations = discover(args.migrations_dir)
    ensure_registry(conn)
    applied = applied_rows(conn)
    if args.to:
        target = _normalize_to(args.to, migrations)
        migrations = [m for m in migrations if m.filename <= target]

    drifted = [
        m.filename for m in migrations
        if m.filename in applied and applied[m.filename]["checksum"]
        and applied[m.filename]["checksum"] != m.checksum
    ]
    if drifted and not args.allow_drift:
        raise SystemExit("已应用迁移内容发生变化（drift），拒绝继续："
                         + ", ".join(drifted) + "；确认后加 --allow-drift")

    # 回填历史行 checksum（一次性；不改变「已应用」事实）。
    # 兼容改写过的迁移：旧校验和命中别名时同步升级为新校验和。
    for migration in migrations:
        row = applied.get(migration.filename)
        if not row or args.dry_run:
            continue
        recorded = row["checksum"]
        if recorded is None:
            with conn.cursor() as cur:
                cur.execute(
                    "UPDATE schema_migrations SET checksum=%s"
                    " WHERE filename=%s AND checksum IS NULL",
                    (migration.checksum, migration.filename),
                )
            row["checksum"] = migration.checksum
        elif (
            recorded != migration.checksum
            and _legacy_alias_current(migration.filename, recorded) == migration.checksum
        ):
            with conn.cursor() as cur:
                cur.execute(
                    "UPDATE schema_migrations SET checksum=%s"
                    " WHERE filename=%s AND checksum=%s",
                    (migration.checksum, migration.filename, recorded),
                )
            row["checksum"] = migration.checksum

    pending = [m for m in migrations if m.filename not in applied]
    if not pending:
        print("没有待应用迁移。")
        return 0
    for migration in pending:
        if args.dry_run:
            print(f"[DRY] up {migration.filename}")
            continue
        started = time.monotonic()
        skipped = execute_file(
            conn, migration.path, tolerate_existing=not args.strict,
            database=database_name(args),
            allow_use_rewrite=bool(getattr(args, "allow_use_rewrite", False)))
        elapsed = int((time.monotonic() - started) * 1000)
        _record(conn, migration, elapsed_ms=elapsed, skipped=skipped, direction="up")
        print(f"[UP] {migration.filename} ({elapsed}ms, aligned={skipped})")
    return 0


def cmd_down(args: argparse.Namespace, conn: Any) -> int:
    migrations = discover(args.migrations_dir)
    ensure_registry(conn)
    applied = applied_rows(conn)
    applied_order = [m for m in migrations if m.filename in applied]
    if args.to:
        target = _normalize_to(args.to, migrations)
        targets = [m for m in applied_order if m.filename > target]
    elif args.all:
        targets = applied_order
    else:
        steps = max(1, int(args.steps))
        targets = applied_order[-steps:]
    if not targets:
        print("没有可回滚迁移。")
        return 0
    missing = [m.filename for m in targets if m.rollback is None]
    if missing:
        raise SystemExit("以下迁移缺少 rollback，拒绝回滚：" + ", ".join(missing))

    for migration in reversed(targets):
        if args.dry_run:
            print(f"[DRY] down {migration.filename} <-> {migration.rollback.name}")
            continue
        started = time.monotonic()
        execute_file(conn, migration.rollback, tolerate_existing=not args.strict,
                     database=database_name(args),
                     allow_use_rewrite=bool(getattr(args, "allow_use_rewrite", False)))
        elapsed = int((time.monotonic() - started) * 1000)
        _drop_record(conn, migration.filename)
        print(f"[DOWN] {migration.filename} ({elapsed}ms)")
    return 0


def cmd_baseline(args: argparse.Namespace, conn: Any) -> int:
    if not args.yes and not args.dry_run:
        raise SystemExit("baseline 会标记既有库为已应用（不执行 SQL）；确认请加 --yes")
    migrations = discover(args.migrations_dir)
    if args.to:
        target = _normalize_to(args.to, migrations)
        migrations = [m for m in migrations if m.filename <= target]
    ensure_registry(conn)
    applied = applied_rows(conn)
    added = 0
    for migration in migrations:
        if migration.filename in applied:
            continue
        if args.dry_run:
            print(f"[DRY] baseline {migration.filename}")
            continue
        _record(conn, migration, elapsed_ms=0, skipped=0, direction="baseline")
        added += 1
        print(f"[BASELINE] {migration.filename}")
    print(f"baseline 完成：新增 {added} 条登记。")
    return 0


def cmd_verify(args: argparse.Namespace, conn: Any) -> int:
    migrations = discover(args.migrations_dir)
    ensure_registry(conn)
    applied = applied_rows(conn)
    known = {m.filename for m in migrations}
    problems: list[str] = []
    for migration in migrations:
        row = applied.get(migration.filename)
        if row is None:
            if args.require_no_pending:
                problems.append(f"pending: {migration.filename}")
            continue
        if row["checksum"] and _checksum_drifted(migration, row["checksum"]):
            problems.append(f"drift: {migration.filename}")
    for filename in sorted(set(applied) - known):
        problems.append(f"missing-file: {filename}")
    expected = _manifest_expected(args.manifest)
    head = _head(migrations, applied)
    if expected is not None and expected != head:
        problems.append(f"manifest: expected {expected}, actual {head or '<empty>'}")
    if problems:
        for problem in problems:
            print(f"[FAIL] {problem}")
        return 1
    print(f"[OK] 迁移一致：head={head or '<empty>'} applied={len(applied)}")
    return 0


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="W8 MySQL 迁移执行器")
    parser.add_argument("command", choices=[
        "status", "up", "down", "baseline", "verify"])
    parser.add_argument("--migrations-dir", type=Path, default=DEFAULT_MIGRATIONS)
    parser.add_argument("--manifest", type=Path, default=DEFAULT_MANIFEST)
    parser.add_argument("--host")
    parser.add_argument("--port", type=int)
    parser.add_argument("--database")
    parser.add_argument("--user")
    parser.add_argument("--password", default=None)
    parser.add_argument("--json", action="store_true", help="status 输出 JSON")
    parser.add_argument("--dry-run", action="store_true")
    parser.add_argument("--allow-drift", action="store_true")
    parser.add_argument("--strict", action="store_true",
                        help="不把「对象已存在」错误码按已应用对齐")
    parser.add_argument("--to", help="up 到该文件（含）/down 保留该文件")
    parser.add_argument("--steps", type=int, default=1)
    parser.add_argument("--all", action="store_true", help="down 全部")
    parser.add_argument("--yes", action="store_true", help="baseline 确认")
    parser.add_argument("--require-no-pending", action="store_true",
                        help="verify 时 pending 也算失败")
    parser.add_argument("--allow-use-rewrite", action="store_true",
                        help="测试库：把迁移内 `USE <other>` 按目标库处理（默认拒绝跨库）")
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    conn = connect(args)
    try:
        if args.command == "status":
            return cmd_status(args, conn)
        if args.command == "up":
            return cmd_up(args, conn)
        if args.command == "down":
            return cmd_down(args, conn)
        if args.command == "baseline":
            return cmd_baseline(args, conn)
        return cmd_verify(args, conn)
    except SystemExit:
        raise
    except Exception as exc:  # noqa: BLE001 - 统一非零退出，避免半途静默
        print(f"[ERROR] {type(exc).__name__}: {exc}", file=sys.stderr)
        return 1
    finally:
        conn.close()


if __name__ == "__main__":
    raise SystemExit(main())