#!/usr/bin/env python3
"""空库全量迁移门禁（CI 必过）：真实 MySQL 上执行 schema.sql + 全部基础迁移。

为什么需要
----------
``scripts/check_migrations.py`` 只做文件名/回滚配对的静态检查；``e2e-core`` 走
``baseline --to`` 跳过历史迁移，都不覆盖「空库按顺序重放全部迁移」。
历史上有两处迁移与新版 schema.sql 冲突（1054），只有真实跑一遍才能发现。

验证步骤
--------
1. 重建目标库（CI 用一次性 MySQL；本地默认 ``verbot_fresh_check``）；
2. 在目标库上执行 ``database/schema.sql``（跳过库级 CREATE DATABASE / USE）；
3. ``db_migrate.py up --allow-use-rewrite`` 按文件名顺序应用全部基础迁移；
4. ``db_migrate.py verify --require-no-pending`` 对账 manifest/checksum；
5. 核对登记条数 == 迁移文件数。

退出码：0 = 通过；1 = 失败。
"""

from __future__ import annotations

import argparse
import os
import re
import sys
from pathlib import Path

try:
    import pymysql
except Exception as exc:  # noqa: BLE001
    raise SystemExit(f"缺少 pymysql：{type(exc).__name__}（pip install pymysql）") from exc

SCRIPTS = Path(__file__).resolve().parent
REPO = SCRIPTS.parent
SCHEMA = REPO / "database" / "schema.sql"
MIGRATIONS = REPO / "database" / "migrations"
_DB_NAME_RE = re.compile(r"^[A-Za-z0-9_]+$")
_SYSTEM_DBS = frozenset({"mysql", "information_schema", "performance_schema", "sys"})


def _skip_schema_statement(statement: str) -> bool:
    head = statement.lstrip().upper()
    return head.startswith("CREATE DATABASE") or head.startswith("USE ")


def _connect(host: str, port: int, user: str, password: str, database: str | None = None):
    return pymysql.connect(
        host=host,
        port=port,
        user=user,
        password=password,
        database=database,
        charset="utf8mb4",
        autocommit=True,
        connect_timeout=10,
    )


def _run_migrate(argv: list[str]) -> int:
    sys.path.insert(0, str(SCRIPTS))
    import db_migrate  # noqa: PLC0415 - scripts 目录在 sys.path 中

    return int(db_migrate.main(argv))


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="空库全量迁移门禁（真实 MySQL）")
    parser.add_argument("--host", default=os.getenv("MYSQL_HOST", "127.0.0.1"))
    parser.add_argument("--port", type=int, default=int(os.getenv("MYSQL_PORT", "3306")))
    parser.add_argument("--user", default=os.getenv("MYSQL_USER", "root"))
    parser.add_argument(
        "--password",
        default=os.getenv("MYSQL_PASSWORD", os.getenv("MYSQL_ROOT_PASSWORD", "")),
    )
    parser.add_argument(
        "--database",
        default=os.getenv("VERBOT_FRESH_DB", "verbot_fresh_check"),
        help="一次性验证库名（会被 DROP+CREATE；拒绝系统库）",
    )
    args = parser.parse_args(argv)

    if not _DB_NAME_RE.match(args.database) or args.database.lower() in _SYSTEM_DBS:
        print(f"[FAIL] 非法/受保护的库名：{args.database!r}")
        return 1
    if not SCHEMA.is_file():
        print(f"[FAIL] 缺少 {SCHEMA}")
        return 1

    sys.path.insert(0, str(SCRIPTS))
    from db_migrate import discover, split_sql  # noqa: PLC0415

    print(f"=== 空库全量迁移验证 ===")
    print(f"mysql    = {args.host}:{args.port} user={args.user}")
    print(f"database = {args.database}")

    try:
        admin = _connect(args.host, args.port, args.user, args.password)
        try:
            with admin.cursor() as cur:
                cur.execute(
                    f"DROP DATABASE IF EXISTS `{args.database}`"
                )
                cur.execute(
                    f"CREATE DATABASE `{args.database}` "
                    "CHARACTER SET utf8mb4 COLLATE utf8mb4_unicode_ci"
                )
        finally:
            admin.close()
        print("[OK]   目标库已重建（空库）")

        conn = _connect(args.host, args.port, args.user, args.password, args.database)
        try:
            with conn.cursor() as cur:
                cur.execute(f"USE `{args.database}`")
                statements = split_sql(SCHEMA.read_text(encoding="utf-8"))
                executed = 0
                for statement in statements:
                    if _skip_schema_statement(statement):
                        continue
                    cur.execute(statement)
                    while cur.nextset():
                        pass
                    executed += 1
            print(f"[OK]   schema.sql 已执行（{executed} 条语句）")
        finally:
            conn.close()
    except Exception as exc:  # noqa: BLE001
        print(f"[FAIL] 空库初始化失败：{type(exc).__name__}: {exc}")
        return 1

    # db_migrate 通过 MYSQL_PASSWORD 读取口令（避免出现在命令行/日志）
    old_pwd = os.environ.get("MYSQL_PASSWORD")
    os.environ["MYSQL_PASSWORD"] = args.password
    base_argv = [
        "--host", args.host,
        "--port", str(args.port),
        "--user", args.user,
        "--database", args.database,
    ]
    try:
        up_rc = _run_migrate(["up", "--allow-use-rewrite", *base_argv])
        if up_rc != 0:
            print("[FAIL] 空库全量迁移 up 失败")
            return 1
        verify_rc = _run_migrate(["verify", "--require-no-pending", *base_argv])
        if verify_rc != 0:
            print("[FAIL] 空库全量迁移 verify 失败")
            return 1
    finally:
        if old_pwd is None:
            os.environ.pop("MYSQL_PASSWORD", None)
        else:
            os.environ["MYSQL_PASSWORD"] = old_pwd

    expected = len(discover(MIGRATIONS))
    try:
        conn = _connect(args.host, args.port, args.user, args.password, args.database)
        try:
            with conn.cursor() as cur:
                cur.execute("SELECT COUNT(*) FROM schema_migrations")
                applied = int(cur.fetchone()[0])
        finally:
            conn.close()
    except Exception as exc:  # noqa: BLE001
        print(f"[FAIL] 登记表核对失败：{type(exc).__name__}: {exc}")
        return 1

    if applied != expected:
        print(f"[FAIL] 迁移登记数不一致：applied={applied} expected={expected}")
        return 1
    print(f"[PASS] 空库全量迁移通过：schema.sql + {applied}/{expected} 个迁移 + verify")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
