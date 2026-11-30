#!/usr/bin/env python3
"""attempt reaper 千万行压测（一次性 MySQL 8.0，SQL 与 Java mapper 同口径）。

只做容量/耗时观测，不进 CI：
- 生成 10,000,000 条「过期终态」attempt；
- 跑 reaper 的 COUNT 语句；
- 按默认 500/批 × 20 批执行 DELETE，逐批计时；
- 输出插入/计数/删除耗时与表大小。

运行::

    py -3.14 scripts/stress_tool_ledger_reaper.py
"""

from __future__ import annotations

import argparse
import secrets
import shutil
import sys
import tempfile
import time
import uuid
from pathlib import Path

SCRIPTS = Path(__file__).resolve().parent
REPO = SCRIPTS.parent
if str(SCRIPTS) not in sys.path:
    sys.path.insert(0, str(SCRIPTS))

from gate_job_retry_e2e import (  # noqa: E402
    GateError,
    copy_fresh_schema,
    docker_port,
    docker_remove,
    docker_run,
    wait_mysql_ready,
)

COUNT_SQL = (
    "SELECT COUNT(*) AS n FROM tool_execution_attempts"
    " WHERE state IN ('succeeded','failed','unknown')"
    " AND finished_at IS NOT NULL"
    " AND finished_at < DATE_SUB(NOW(3), INTERVAL 168 HOUR)"
)
DELETE_SQL = (
    "DELETE FROM tool_execution_attempts"
    " WHERE state IN ('succeeded','failed','unknown')"
    " AND finished_at IS NOT NULL"
    " AND finished_at < DATE_SUB(NOW(3), INTERVAL 168 HOUR)"
    " LIMIT %s"
)


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="attempt reaper 千万行压测")
    parser.add_argument("--batch-size", type=int, default=500)
    parser.add_argument("--batches", type=int, default=20)
    return parser.parse_args()


def connect(port: int, password: str):
    import pymysql
    import pymysql.cursors

    return pymysql.connect(
        host="127.0.0.1", port=port, user="root", password=password,
        database="verbot", charset="utf8mb4", autocommit=True,
        cursorclass=pymysql.cursors.DictCursor,
        connect_timeout=10, read_timeout=900, write_timeout=900,
    )


def main() -> int:
    args = parse_args()
    temp = Path(tempfile.mkdtemp(prefix="verbot-reaper-stress-"))
    container = f"verbot-reaper-stress-{uuid.uuid4().hex[:8]}"
    password = secrets.token_urlsafe(24)
    started = time.monotonic()
    try:
        init_dir = temp / "init"
        copy_fresh_schema(init_dir)
        env_file = temp / "mysql.env"
        env_file.write_text(
            f"MYSQL_ROOT_PASSWORD={password}\nMYSQL_DATABASE=verbot\nTZ=Asia/Shanghai\n",
            encoding="utf-8",
        )
        docker_run(
            container, "mysql:8.0", env_file, str(init_dir),
            ["--character-set-server=utf8mb4", "--collation-server=utf8mb4_unicode_ci"],
        )
        port = docker_port(container, "3306/tcp")
        wait_mysql_ready(port, password)
        conn = connect(port, password)
        with conn.cursor() as cur:
            cur.execute("SET GLOBAL innodb_flush_log_at_trx_commit=0")
            cur.execute("SET SESSION unique_checks=0")
            cur.execute("SET SESSION foreign_key_checks=0")
            cur.execute("CREATE TABLE digits (d INT PRIMARY KEY)")
            cur.executemany("INSERT INTO digits (d) VALUES (%s)", [(i,) for i in range(10)])
            cur.execute("CREATE TABLE n10k (n INT PRIMARY KEY)")
            cur.execute(
                "INSERT INTO n10k SELECT a.d*1000+b.d*100+c.d*10+d.d"
                " FROM digits a, digits b, digits c, digits d"
            )
            cur.execute("CREATE TABLE n1k (n INT PRIMARY KEY)")
            cur.execute(
                "INSERT INTO n1k SELECT a.d*100+b.d*10+c.d"
                " FROM digits a, digits b, digits c"
            )
            print("[INFO] generating 10,000,000 expired terminal attempts", flush=True)
            insert_start = time.monotonic()
            cur.execute(
                "INSERT INTO tool_execution_attempts"
                " (attempt_id, execution_id, attempt_no, state, started_at, finished_at)"
                " SELECT CONCAT('s', LPAD(n+1, 10, '0')), 'stress-exec', n+1, 'succeeded',"
                "        DATE_SUB(NOW(3), INTERVAL 200 HOUR),"
                "        DATE_SUB(NOW(3), INTERVAL 200 HOUR)"
                " FROM (SELECT a.n*1000+b.n AS n FROM n10k a CROSS JOIN n1k b) AS seq"
            )
            rows = cur.rowcount
            insert_s = time.monotonic() - insert_start
            print(f"[INFO] inserted={rows} insert_s={insert_s:.1f}", flush=True)

            count_start = time.monotonic()
            cur.execute(COUNT_SQL)
            candidates = int(cur.fetchone()["n"])
            count_s = time.monotonic() - count_start
            print(f"[INFO] candidates={candidates} count_s={count_s:.2f}", flush=True)

            batch_ms: list[float] = []
            deleted = 0
            delete_start = time.monotonic()
            for index in range(1, args.batches + 1):
                batch_start = time.monotonic()
                cur.execute(DELETE_SQL, (args.batch_size,))
                deleted += int(cur.rowcount)
                elapsed_ms = (time.monotonic() - batch_start) * 1000
                batch_ms.append(round(elapsed_ms, 1))
                print(f"[INFO] batch={index} deleted={cur.rowcount} ms={elapsed_ms:.1f}",
                      flush=True)
            delete_s = time.monotonic() - delete_start
            cur.execute(
                "SELECT ROUND(SUM(data_length+index_length)/1024/1024, 1) AS mb"
                " FROM information_schema.tables"
                " WHERE table_schema='verbot' AND table_name='tool_execution_attempts'"
            )
            mb = cur.fetchone()["mb"]
        conn.close()
        print(
            f"\nREAPER STRESS RESULT rows={rows} candidates={candidates} "
            f"insert_s={insert_s:.1f} count_s={count_s:.2f} "
            f"deleted={deleted} batches={args.batches} "
            f"max_batch_ms={max(batch_ms) if batch_ms else 0} "
            f"delete_s={delete_s:.2f} table_mb={mb} total_s={time.monotonic()-started:.1f}",
            flush=True,
        )
        return 0
    except GateError as exc:
        print(f"[ERROR] {exc}", flush=True)
        return 1
    except Exception as exc:  # noqa: BLE001
        print(f"[ERROR] {type(exc).__name__}: {exc}", flush=True)
        return 1
    finally:
        docker_remove(container)
        shutil.rmtree(temp, ignore_errors=True)


if __name__ == "__main__":
    raise SystemExit(main())