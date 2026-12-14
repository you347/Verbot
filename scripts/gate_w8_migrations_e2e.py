#!/usr/bin/env python3
"""W8 迁移/升级门禁：真实 MySQL 上验证 registry/checksum/up/down/verify/baseline。

覆盖：
1. 空库 pending/head/manifest；
2. baseline（不执行 SQL）→ down 清空；
3. up（含 DELIMITER 存储过程迁移）→ 幂等二次 up；
4. 校验和 drift 阻断；
5. down --steps / --to / --all（成对 rollback）；
6. 仓库真实 migrations 的 baseline + manifest 对账；
7. upgrade.ps1 -DryRun 只打印计划、零变更。

运行::

    py -3.14 scripts/gate_w8_migrations_e2e.py
"""

from __future__ import annotations

import argparse
import json
import os
import secrets
import shutil
import subprocess
import sys
import tempfile
import uuid
from pathlib import Path
from typing import Sequence

SCRIPTS = Path(__file__).resolve().parent
REPO = SCRIPTS.parent
for path in (SCRIPTS,):
    if str(path) not in sys.path:
        sys.path.insert(0, str(path))

from gate_job_retry_e2e import (  # noqa: E402
    GateError,
    copy_fresh_schema,
    docker_port,
    docker_remove,
    docker_run,
    mysql_connect,
    wait_mysql_ready,
)

MARK = f"w8-{uuid.uuid4().hex[:8]}"


def parse_args(argv: Sequence[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="W8 迁移/升级门禁（隔离 MySQL）")
    parser.add_argument("--ready-timeout", type=float, default=180.0)
    return parser.parse_args(argv)


def run_cmd(args: Sequence[str], env: dict[str, str]) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        list(args), cwd=str(REPO), env=env, capture_output=True, text=True,
        encoding="utf-8", errors="replace", timeout=180,
    )


def migrate(env: dict[str, str], migrations_dir: Path, manifest: Path,
            *args: str, database: str = "verbot") -> subprocess.CompletedProcess[str]:
    return run_cmd([
        sys.executable, str(SCRIPTS / "db_migrate.py"), *args,
        "--migrations-dir", str(migrations_dir), "--manifest", str(manifest),
        "--host", "127.0.0.1", "--port", env["MYSQL_PORT"],
        "--database", database, "--user", "root",
    ], env)


def check(results: list[tuple[str, bool, str]], name: str, ok: bool,
          detail: str = "") -> None:
    results.append((name, bool(ok), detail))
    print(f"[{'PASS' if ok else 'FAIL'}] {name} {detail}".rstrip(), flush=True)


def write_migrations(root: Path) -> None:
    root.mkdir(parents=True, exist_ok=True)
    files = {
        "2026-01-01_chaos_a.sql": (
            "CREATE TABLE w8_a (id INT PRIMARY KEY, note VARCHAR(32));\n"
        ),
        "2026-01-01_chaos_a_rollback.sql": "DROP TABLE IF EXISTS w8_a;\n",
        "2026-01-02_chaos_b.sql": (
            "ALTER TABLE w8_a ADD COLUMN extra VARCHAR(16) NOT NULL DEFAULT '';\n"
        ),
        "2026-01-02_chaos_b_rollback.sql": "ALTER TABLE w8_a DROP COLUMN extra;\n",
        "2026-01-03_chaos_proc.sql": (
            "DELIMITER $$\n"
            "CREATE PROCEDURE w8_probe()\n"
            "BEGIN\n"
            "  SELECT 1;\n"
            "  SELECT 2;\n"
            "END$$\n"
            "DELIMITER ;\n"
        ),
        "2026-01-03_chaos_proc_rollback.sql": "DROP PROCEDURE IF EXISTS w8_probe;\n",
    }
    for name, content in files.items():
        (root / name).write_text(content, encoding="utf-8")
    (root / "manifest.json").write_text(json.dumps({
        "schema_version": "2026-01-03_chaos_proc",
    }), encoding="utf-8")


def table_exists(port: int, password: str, name: str,
                 database: str = "verbot") -> bool:
    conn = mysql_connect(port, password)
    try:
        with conn.cursor() as cur:
            cur.execute(
                "SELECT COUNT(*) AS cnt FROM information_schema.TABLES"
                " WHERE TABLE_SCHEMA=%s AND TABLE_NAME=%s", (database, name))
            return int(cur.fetchone()["cnt"]) > 0
    finally:
        conn.close()


def column_exists(port: int, password: str, table: str, column: str,
                  database: str = "verbot") -> bool:
    conn = mysql_connect(port, password)
    try:
        with conn.cursor() as cur:
            cur.execute(
                "SELECT COUNT(*) AS cnt FROM information_schema.COLUMNS"
                " WHERE TABLE_SCHEMA=%s AND TABLE_NAME=%s AND COLUMN_NAME=%s",
                (database, table, column))
            return int(cur.fetchone()["cnt"]) > 0
    finally:
        conn.close()


def routine_exists(port: int, password: str, name: str,
                   database: str = "verbot") -> bool:
    conn = mysql_connect(port, password)
    try:
        with conn.cursor() as cur:
            cur.execute(
                "SELECT COUNT(*) AS cnt FROM information_schema.ROUTINES"
                " WHERE ROUTINE_SCHEMA=%s AND ROUTINE_NAME=%s", (database, name))
            return int(cur.fetchone()["cnt"]) > 0
    finally:
        conn.close()


def registry_count(port: int, password: str, database: str = "verbot") -> int:
    conn = mysql_connect(port, password)
    try:
        conn.select_db(database)
        with conn.cursor() as cur:
            cur.execute("SELECT COUNT(*) AS cnt FROM schema_migrations")
            return int(cur.fetchone()["cnt"])
    finally:
        conn.close()


def main(argv: Sequence[str] | None = None) -> int:
    try:
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    except Exception:  # noqa: BLE001
        pass
    args = parse_args(argv)
    results: list[tuple[str, bool, str]] = []
    temp = Path(tempfile.mkdtemp(prefix="verbot-w8-"))
    containers: list[str] = []
    mysql_password = secrets.token_urlsafe(24)

    try:
        init_dir = temp / "mysql-init"
        copy_fresh_schema(init_dir)
        mysql_env = temp / "mysql.env"
        mysql_env.write_text(
            f"MYSQL_ROOT_PASSWORD={mysql_password}\nMYSQL_DATABASE=verbot\n"
            "TZ=Asia/Shanghai\n", encoding="utf-8")
        name = f"verbot-w8-mysql-{uuid.uuid4().hex[:10]}"
        containers.append(name)
        docker_run(name, "mysql:8.0", mysql_env, str(init_dir),
                   ["--character-set-server=utf8mb4",
                    "--collation-server=utf8mb4_unicode_ci"])
        port = docker_port(name, "3306/tcp")
        wait_mysql_ready(port, mysql_password, args.ready_timeout)
        print(f"[INFO] mysql_ready isolated_port={port}", flush=True)

        env = dict(os.environ)
        env.update({
            "MYSQL_HOST": "127.0.0.1", "MYSQL_PORT": str(port),
            "MYSQL_DATABASE": "verbot", "MYSQL_USER": "root",
            "MYSQL_PASSWORD": mysql_password,
            "PYTHONIOENCODING": "utf-8", "PYTHONUTF8": "1",
        })
        migrations = temp / "migrations"
        write_migrations(migrations)
        manifest = migrations / "manifest.json"

        # 1) 空库 status
        status = migrate(env, migrations, manifest, "status", "--json")
        payload = json.loads(status.stdout) if status.returncode == 0 else {}
        check(results, "status-empty-pending",
              status.returncode == 0 and len(payload.get("pending", [])) == 3
              and payload.get("head") == "",
              f"rc={status.returncode} pending={len(payload.get('pending', []))}")

        # 2) baseline 不执行 SQL；verify 通过 manifest；down --all 清登记
        baseline = migrate(env, migrations, manifest, "baseline", "--yes")
        check(results, "baseline-records-without-sql",
              baseline.returncode == 0 and registry_count(port, mysql_password) == 3
              and not table_exists(port, mysql_password, "w8_a"),
              f"rc={baseline.returncode}")
        verify = migrate(env, migrations, manifest, "verify")
        check(results, "baseline-verify-manifest", verify.returncode == 0,
              verify.stdout.strip()[:120])
        # baseline 只登记不建对象；直接清登记以进入真实 up（down 回滚在 §5 另测）
        conn = mysql_connect(port, mysql_password)
        try:
            with conn.cursor() as cur:
                cur.execute("DELETE FROM schema_migrations")
        finally:
            conn.close()
        check(results, "baseline-registry-reset",
              registry_count(port, mysql_password) == 0, "cleared")

        # 3) up（含 DELIMITER）→ 幂等
        up = migrate(env, migrations, manifest, "up")
        check(results, "up-all",
              up.returncode == 0 and table_exists(port, mysql_password, "w8_a")
              and column_exists(port, mysql_password, "w8_a", "extra")
              and routine_exists(port, mysql_password, "w8_probe")
              and registry_count(port, mysql_password) == 3,
              f"rc={up.returncode} {up.stderr.strip()[:120]}")
        again = migrate(env, migrations, manifest, "up")
        check(results, "up-idempotent",
              again.returncode == 0 and "没有待应用迁移" in again.stdout,
              again.stdout.strip()[:80])

        # 4) checksum drift 阻断
        target = migrations / "2026-01-01_chaos_a.sql"
        original = target.read_text(encoding="utf-8")
        target.write_text(original + "\n-- drift\n", encoding="utf-8")
        drift_verify = migrate(env, migrations, manifest, "verify")
        drift_up = migrate(env, migrations, manifest, "up")
        check(results, "drift-blocks-verify-and-up",
              drift_verify.returncode != 0
              and "drift" in (drift_verify.stdout + drift_verify.stderr)
              and drift_up.returncode != 0,
              f"verify_rc={drift_verify.returncode} up_rc={drift_up.returncode}")
        target.write_text(original, encoding="utf-8")
        restored = migrate(env, migrations, manifest, "verify")
        check(results, "drift-restore-verify", restored.returncode == 0)

        # 5) down 成对回滚
        down1 = migrate(env, migrations, manifest, "down", "--steps", "1")
        check(results, "down-steps-proc",
              down1.returncode == 0
              and not routine_exists(port, mysql_password, "w8_probe")
              and registry_count(port, mysql_password) == 2,
              f"rc={down1.returncode}")
        down_to = migrate(env, migrations, manifest, "down", "--to",
                          "2026-01-01_chaos_a.sql")
        check(results, "down-to-column",
              down_to.returncode == 0
              and not column_exists(port, mysql_password, "w8_a", "extra")
              and registry_count(port, mysql_password) == 1,
              f"rc={down_to.returncode}")
        down_all = migrate(env, migrations, manifest, "down", "--all")
        check(results, "down-all-table",
              down_all.returncode == 0
              and not table_exists(port, mysql_password, "w8_a")
              and registry_count(port, mysql_password) == 0,
              f"rc={down_all.returncode}")

        # 6) 仓库真实 migrations：schema.sql + baseline + manifest
        real_db = "verbot_w8_real"
        conn = mysql_connect(port, mysql_password)
        try:
            with conn.cursor() as cur:
                cur.execute(f"CREATE DATABASE `{real_db}` CHARACTER SET utf8mb4")
                cur.execute(f"USE `{real_db}`")
                schema_sql = (REPO / "database/schema.sql").read_text(encoding="utf-8")
                # 按语句拆分执行（schema.sql 无 DELIMITER）
                from db_migrate import split_sql  # noqa: PLC0415
                for statement in split_sql(schema_sql):
                    cur.execute(statement)
        finally:
            conn.close()
        real_baseline = migrate(env, REPO / "database/migrations",
                                REPO / "deploy/version.json", "baseline", "--yes",
                                database=real_db)
        real_verify = migrate(env, REPO / "database/migrations",
                              REPO / "deploy/version.json", "verify",
                              database=real_db)
        real_status = migrate(env, REPO / "database/migrations",
                              REPO / "deploy/version.json", "status", "--json",
                              database=real_db)
        real_payload = json.loads(real_status.stdout) if real_status.returncode == 0 else {}
        check(results, "repo-migrations-baseline-verify",
              real_baseline.returncode == 0 and real_verify.returncode == 0
              and real_payload.get("manifest_ok") is True,
              f"head={real_payload.get('head')}")

        # 真实迁移真实执行：丢弃/重建 verbot + schema.sql（旧文件硬编码 USE verbot，
        # 因此只能以 verbot 为目标），验证 DELIMITER/多语句/对象已存在对齐与登记。
        from db_migrate import discover  # noqa: PLC0415
        expected_count = len(discover(REPO / "database/migrations"))
        conn = mysql_connect(port, mysql_password)
        try:
            with conn.cursor() as cur:
                cur.execute("DROP DATABASE verbot")
                cur.execute("CREATE DATABASE verbot CHARACTER SET utf8mb4")
                cur.execute("USE verbot")
                for statement in split_sql(schema_sql):
                    cur.execute(statement)
        finally:
            conn.close()
        real_up = migrate(env, REPO / "database/migrations",
                          REPO / "deploy/version.json", "up", database="verbot")
        real_apply_verify = migrate(env, REPO / "database/migrations",
                                    REPO / "deploy/version.json", "verify",
                                    "--require-no-pending", database="verbot")
        applied_count = registry_count(port, mysql_password, "verbot")
        check(results, "repo-migrations-real-up",
              real_up.returncode == 0 and real_apply_verify.returncode == 0
              and applied_count == expected_count
              and real_up.stdout.count("[UP]") == expected_count,
              f"rc={real_up.returncode} applied={applied_count}/{expected_count} "
              f"err={(real_up.stderr or '')[:100]}")

        # 7) 旧 schema 增量升级：模拟 H3 之前的库，baseline 到 11-30，再 up 两个 H3 迁移
        old_db = "verbot_w8_old"
        conn = mysql_connect(port, mysql_password)
        try:
            with conn.cursor() as cur:
                cur.execute(f"CREATE DATABASE `{old_db}` CHARACTER SET utf8mb4")
                cur.execute(f"USE `{old_db}`")
                # schema.sql 是 verbot 的初始化脚本，内含硬编码 `USE verbot;`；
                # 若原样执行，表会建到 verbot 而 old_db 为空，新增的 memory 迁移
                # 因缺 memory_vectors 失败。旧 schema 模拟必须让表落在 old_db。
                old_schema_sql = schema_sql.replace("USE verbot;", "").replace("USE verbot", "")
                for statement in split_sql(old_schema_sql):
                    cur.execute(statement)
                cur.execute("DROP TABLE IF EXISTS task_run_recoveries")
        finally:
            conn.close()
        old_baseline = migrate(env, REPO / "database/migrations",
                               REPO / "deploy/version.json", "baseline", "--yes",
                               "--to", "2026-11-30_agent_goals_paused_by",
                               database=old_db)
        old_up = migrate(env, REPO / "database/migrations",
                         REPO / "deploy/version.json", "up", database=old_db)
        old_verify = migrate(env, REPO / "database/migrations",
                             REPO / "deploy/version.json", "verify",
                             "--require-no-pending", database=old_db)
        check(results, "old-schema-incremental-upgrade",
              old_baseline.returncode == 0 and old_up.returncode == 0
              and old_verify.returncode == 0
              and table_exists(port, mysql_password, "task_run_recoveries", old_db)
              and column_exists(port, mysql_password, "task_run_recoveries",
                                "policy", old_db),
              f"baseline={old_baseline.returncode} up={old_up.returncode} "
              f"verify={old_verify.returncode}")

        # 8) upgrade.ps1 -DryRun（零变更）
        upgrade_env = temp / "deploy.env"
        upgrade_env.write_text(
            "MYSQL_HOST=127.0.0.1\n"
            f"MYSQL_PORT={port}\n"
            "MYSQL_DATABASE=verbot\n"
            "MYSQL_USER=root\n"
            f"MYSQL_PASSWORD={mysql_password}\n"
            "REDIS_PASSWORD=w8-dry-run\n"
            "JWT_SECRET=w8-dry-run\n"
            "VERBOT_INTERNAL_KEY=w8-dry-run\n",
            encoding="utf-8",
        )
        dry = run_cmd([
            "powershell", "-NoProfile", "-ExecutionPolicy", "Bypass",
            "-File", str(SCRIPTS / "upgrade.ps1"),
            "-DryRun", "-EnvFile", str(upgrade_env), "-ImageTag", "w8-dry",
        ], env)
        check(results, "upgrade-dry-run",
              dry.returncode == 0 and "[DRY]" in dry.stdout
              and "db_migrate down" not in dry.stdout,
              f"rc={dry.returncode} {(dry.stderr or dry.stdout)[:120]}")

        passed = sum(1 for _, ok, _ in results if ok)
        failed = len(results) - passed
        print(f"\nW8 RESULT PASS={passed} FAIL={failed}", flush=True)
        if failed:
            print("FAILED=" + ",".join(name for name, ok, _ in results if not ok),
                  flush=True)
        return 0 if failed == 0 else 1
    except GateError as exc:
        print(f"[ERROR] {exc}", flush=True)
        return 1
    except Exception as exc:  # noqa: BLE001
        print(f"[ERROR] {type(exc).__name__}: {exc}", flush=True)
        return 1
    finally:
        for name in containers:
            try:
                docker_remove(name)
            except Exception:  # noqa: BLE001
                pass
        shutil.rmtree(temp, ignore_errors=True)


if __name__ == "__main__":
    raise SystemExit(main())