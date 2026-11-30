#!/usr/bin/env python3
"""Harness 容器对账真实 E2E（隔离 MySQL/Redis/Java + 真实 Docker 容器）。

场景
----
1. 在隔离 Java 创建并 claim 一个 running Job；
2. 启动三个容器：
   - 活跃 Job 的 ``verbot.managed=true`` 容器（必须保留）；
   - 失主 job_id 的受管容器（必须被 ``reconcile_once`` kill，``--rm`` 后消失）；
   - 无 label 的普通容器（不得被扫描/误杀）；
3. 调真实 ``reconcile_once``（默认 Docker lister/killer）；
4. 断言 killed=1、孤儿消失、活跃容器仍在、无 label 容器仍在。

运行::

    py -3.14 -u scripts/gate_harness_reconciler_e2e.py
    py -3.14 -u scripts/gate_harness_reconciler_e2e.py --skip-build
"""

from __future__ import annotations

import argparse
import asyncio
import os
import secrets
import shutil
import sys
import tempfile
import time
import uuid
from pathlib import Path
from typing import Any

import httpx

SCRIPTS = Path(__file__).resolve().parent
REPO = SCRIPTS.parent
AI_DIR = REPO / "ai-python"
for path in (SCRIPTS, AI_DIR):
    if str(path) not in sys.path:
        sys.path.insert(0, str(path))

from gate_job_retry_e2e import (  # noqa: E402
    FORBIDDEN_PORTS,
    GateError,
    ServiceProcess,
    copy_fresh_schema,
    create_task_run,
    docker_port,
    docker_remove,
    docker_run,
    free_port,
    issue_local_jwt,
    login_with_injected_code,
    probe_user_token,
    redis_ping,
    resolve_jar,
    safe_child_env,
    seed_isolated_user,
    wait_health,
    wait_mysql_ready,
)

MARK = f"RECON-{uuid.uuid4().hex[:10]}"


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Harness 容器对账隔离 E2E")
    parser.add_argument("--jar", help="使用指定 Java jar（默认现场 mvn package）")
    parser.add_argument("--skip-build", action="store_true", help="复用最新 target/*.jar")
    parser.add_argument("--ready-timeout", type=float, default=180.0)
    return parser.parse_args(argv)


def _check(results: list[tuple[str, bool, str]], name: str, ok: bool,
           detail: str = "") -> bool:
    results.append((name, bool(ok), detail))
    print(f"[{'PASS' if ok else 'FAIL'}] {name} {detail}".rstrip(), flush=True)
    return bool(ok)


def _docker(*args: str, timeout: float = 60) -> subprocess.CompletedProcess[str]:
    import subprocess

    return subprocess.run(
        ["docker", *args], capture_output=True, text=True,
        encoding="utf-8", errors="replace", timeout=timeout,
    )


def _container_running(name: str) -> bool:
    result = _docker("inspect", "-f", "{{.State.Running}}", name, timeout=30)
    return result.returncode == 0 and result.stdout.strip().lower() == "true"


def _container_exists(name: str) -> bool:
    return _docker("inspect", name, timeout=30).returncode == 0


def _wait_container_gone(name: str, timeout: float = 10.0) -> bool:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if not _container_exists(name):
            return True
        time.sleep(0.3)
    return not _container_exists(name)


def _start_managed(name: str, job_id: str, *, managed: bool) -> None:
    args = ["run", "-d", "--rm", "--name", name]
    if managed:
        args += ["--label", "verbot.managed=true", "--label", f"verbot.job_id={job_id}"]
    args += ["redis:7.2-alpine", "sleep", "300"]
    result = _docker(*args, timeout=120)
    if result.returncode != 0:
        raise GateError(f"启动测试容器失败：{name}")


async def run_e2e(args: argparse.Namespace, temp: Path,
                  containers: list[str], services: list[ServiceProcess]) -> int:
    results: list[tuple[str, bool, str]] = []
    health_client = None
    job_client = None
    started_at = time.monotonic()
    managed_names: list[str] = []

    mysql_password = secrets.token_urlsafe(24)
    redis_password = secrets.token_urlsafe(24)
    internal_key = secrets.token_urlsafe(32)
    jwt_secret = secrets.token_hex(32)
    api_key_secret = secrets.token_hex(32)

    try:
        init_dir = temp / "mysql-init"
        copy_fresh_schema(init_dir)
        mysql_env = temp / "mysql.env"
        mysql_env.write_text(
            f"MYSQL_ROOT_PASSWORD={mysql_password}\nMYSQL_DATABASE=verbot\nTZ=Asia/Shanghai\n",
            encoding="utf-8",
        )
        mysql_name = f"verbot-recon-mysql-{uuid.uuid4().hex[:10]}"
        containers.append(mysql_name)
        docker_run(
            mysql_name, "mysql:8.0", mysql_env, str(init_dir),
            ["--character-set-server=utf8mb4", "--collation-server=utf8mb4_unicode_ci"],
        )
        mysql_port = docker_port(mysql_name, "3306/tcp")
        wait_mysql_ready(mysql_port, mysql_password)

        redis_env = temp / "redis.env"
        redis_env.write_text(
            f"REDIS_PASSWORD={redis_password}\nTZ=Asia/Shanghai\n", encoding="utf-8"
        )
        redis_name = f"verbot-recon-redis-{uuid.uuid4().hex[:10]}"
        containers.append(redis_name)
        docker_run(
            redis_name, "redis:7.2-alpine", redis_env,
            command=["sh", "-c", 'exec redis-server --requirepass "$REDIS_PASSWORD"'],
        )
        redis_port = docker_port(redis_name, "6379/tcp")
        deadline = time.monotonic() + 90
        while not redis_ping(redis_port, redis_password):
            if time.monotonic() >= deadline:
                raise GateError("隔离 Redis 启动超时")
            time.sleep(0.5)

        java_port = free_port()
        if java_port in FORBIDDEN_PORTS:
            raise GateError("隔离 Java 端口与宿主冲突")
        workspace = temp / "workspace"
        workspace.mkdir(parents=True, exist_ok=True)
        spool = temp / "spool"
        spool.mkdir(parents=True, exist_ok=True)
        java_url = f"http://127.0.0.1:{java_port}"

        isolated_env = {
            "MYSQL_HOST": "127.0.0.1", "MYSQL_PORT": str(mysql_port),
            "MYSQL_DATABASE": "verbot", "MYSQL_USER": "root", "MYSQL_USERNAME": "root",
            "MYSQL_PASSWORD": mysql_password,
            "REDIS_HOST": "127.0.0.1", "REDIS_PORT": str(redis_port),
            "REDIS_DB": "0", "REDIS_PASSWORD": redis_password,
            "JAVA_API_BASE_URL": java_url,
            "JWT_SECRET": jwt_secret, "VERBOT_INTERNAL_KEY": internal_key, "INTERNAL_KEY": "",
            "API_KEY_SECRET": api_key_secret,
            "HARNESS_JOBS_ENABLED": "true", "HARNESS_SPOOL_DIR": str(spool),
            "HARNESS_HEARTBEAT_SECONDS": "2",
            "PROACTIVE_ENABLED": "false", "AUTONOMY_ENABLED": "false",
            "DAYMIND_INBOX_ENABLED": "false",
            "EFFECTS_DB_PATH": str(temp / "effects.sqlite"),
            "TZ": "Asia/Shanghai",
        }
        os.environ.update(isolated_env)

        credentials = seed_isolated_user(mysql_port, mysql_password, workspace, MARK)
        user_id = int(credentials["user_id"])
        agent_id = int(credentials["agent_id"])

        jar = resolve_jar(args, temp)
        java_env = safe_child_env({
            "SERVER_PORT": str(java_port),
            "MYSQL_HOST": "127.0.0.1", "MYSQL_PORT": str(mysql_port),
            "MYSQL_DATABASE": "verbot", "MYSQL_USERNAME": "root",
            "MYSQL_PASSWORD": mysql_password,
            "REDIS_HOST": "127.0.0.1", "REDIS_PORT": str(redis_port),
            "REDIS_PASSWORD": redis_password,
            "JWT_SECRET": jwt_secret, "VERBOT_INTERNAL_KEY": internal_key,
            "API_KEY_SECRET": api_key_secret,
            "VERBOT_HARNESS_JOBS_ENABLED": "true",
            "VERBOT_HARNESS_SPOOL_DIR": str(spool),
            "VERBOT_WORKSPACE_ALLOWED_ROOTS": str(temp),
            "VERBOT_OUTPUT_ALLOWED_ROOTS": str(temp / "output"),
            "VERBOT_FILE_UPLOAD_DIR": str(temp / "uploads"),
            "PYTHON_BASE_URL": "http://127.0.0.1:9",
            "VERBOT_TEAM_ENABLED": "false", "VERBOT_AUTONOMY_ENABLED": "false",
            "VERBOT_AUTONOMY_SCHEDULER_ENABLED": "false",
            "VERBOT_TASK_DISPATCH_SCANNER_ENABLED": "false",
            "TOOL_EXEC_LEDGER_ENABLED": "false",
            "TZ": "Asia/Shanghai", "LOG_LEVEL": "WARN",
        })
        java_process = ServiceProcess(
            "java",
            ["java", "-jar", str(jar), f"--server.port={java_port}",
             "--spring.profiles.active=dev"],
            env=java_env, cwd=temp, log_path=temp / "java.log",
            secrets_to_hide=[mysql_password, redis_password, internal_key, jwt_secret,
                             api_key_secret],
        )
        services.append(java_process)
        java_process.start()
        health_client = httpx.Client(base_url=java_url, trust_env=False, timeout=10)
        wait_health(health_client, f"{java_url}/health", java_process, args.ready_timeout)

        local_token = issue_local_jwt(user_id, jwt_secret)
        token = local_token
        if probe_user_token(health_client, local_token) != 200:
            token = login_with_injected_code(
                health_client, mysql_port, mysql_password, credentials["phone"], user_id,
            )
        _check(results, "auth-established", bool(token))

        from app.jobs.client import HarnessJobClient  # noqa: PLC0415
        from app.jobs.context import ToolCallContext  # noqa: PLC0415
        from app.jobs.manager import submit_background_job  # noqa: PLC0415
        from app.jobs.reconciler import reconcile_once  # noqa: PLC0415

        job_client = HarnessJobClient(base_url=java_url)
        task_id, run_id, _session_id = create_task_run(
            mysql_port, mysql_password, user_id=user_id, agent_id=agent_id,
            workspace=workspace.resolve(), marker=MARK,
        )
        context = ToolCallContext(
            user_id=user_id, task_id=task_id, run_id=run_id,
            tool_call_id=f"recon-{uuid.uuid4().hex}", step_order=0,
        )
        submission = await submit_background_job(
            tool="shell_exec", payload={"command": "sleep 60"}, timeout_s=120,
            client=job_client, context=context, spool_root=spool,
        )
        _check(results, "active-job-created", submission.ok, f"job_id={submission.job_id}")
        claim = await job_client.claim_job(
            submission.job_id, worker_id="recon-active-worker", max_attempts=1,
        )
        _check(results, "active-job-running", bool(claim.get("fencing_token")))

        active_name = f"verbot-recon-active-{uuid.uuid4().hex[:8]}"
        orphan_name = f"verbot-recon-orphan-{uuid.uuid4().hex[:8]}"
        plain_name = f"recon-plain-{uuid.uuid4().hex[:8]}"
        managed_names.extend([active_name, orphan_name, plain_name])
        _start_managed(active_name, submission.job_id, managed=True)
        _start_managed(orphan_name, str(uuid.uuid4()), managed=True)
        _start_managed(plain_name, str(uuid.uuid4()), managed=False)
        _check(results, "containers-started", all(
            _container_running(name) for name in (active_name, orphan_name, plain_name)
        ))

        stats = await reconcile_once(client=job_client)
        _check(results, "reconcile-no-errors", stats.errors == 0,
               f"scanned={stats.scanned} killed={stats.killed} "
               f"skipped={stats.skipped} errors={stats.errors}")
        _check(results, "reconcile-killed-orphan", stats.killed == 1, str(stats.killed))
        _check(results, "orphan-removed", _wait_container_gone(orphan_name))
        _check(results, "active-container-kept", _container_running(active_name))
        _check(results, "unlabelled-container-kept", _container_running(plain_name))

        # ---- 多实例并发对账：两个 reconciler 同时处理同一批孤儿 ----
        orphan_a = f"verbot-recon-conc-a-{uuid.uuid4().hex[:8]}"
        orphan_b = f"verbot-recon-conc-b-{uuid.uuid4().hex[:8]}"
        managed_names.extend([orphan_a, orphan_b])
        _start_managed(orphan_a, str(uuid.uuid4()), managed=True)
        _start_managed(orphan_b, str(uuid.uuid4()), managed=True)
        stats_a, stats_b = await asyncio.gather(
            reconcile_once(client=job_client),
            reconcile_once(client=job_client),
        )
        _check(results, "concurrent-orphans-removed",
               _wait_container_gone(orphan_a) and _wait_container_gone(orphan_b),
               f"a:killed={stats_a.killed} err={stats_a.errors} "
               f"b:killed={stats_b.killed} err={stats_b.errors}")
        _check(results, "concurrent-active-kept", _container_running(active_name))
    finally:
        for name in managed_names:
            try:
                _docker("rm", "-f", name, timeout=45)
            except Exception:  # noqa: BLE001
                pass
        if job_client is not None:
            try:
                await job_client.aclose()
            except Exception:  # noqa: BLE001
                pass
        if health_client is not None:
            try:
                health_client.close()
            except Exception:  # noqa: BLE001
                pass

    passed = sum(1 for _, ok, _ in results if ok)
    failed = len(results) - passed
    print(f"\nRECONCILER RESULT PASS={passed} FAIL={failed}", flush=True)
    print(f"DURATION={time.monotonic() - started_at:.1f}s", flush=True)
    if failed:
        print("FAILED=" + ",".join(name for name, ok, _ in results if not ok), flush=True)
    return 0 if failed == 0 else 1


def main(argv: list[str] | None = None) -> int:
    args = parse_args(argv)
    temp = Path(tempfile.mkdtemp(prefix="verbot-recon-"))
    containers: list[str] = []
    services: list[ServiceProcess] = []
    try:
        return asyncio.run(run_e2e(args, temp, containers, services))
    except GateError as exc:
        print(f"[ERROR] {exc}", flush=True)
        return 1
    except Exception as exc:  # noqa: BLE001
        print(f"[ERROR] {type(exc).__name__}: {exc}", flush=True)
        return 1
    finally:
        for service in services:
            try:
                service.stop()
            except Exception:  # noqa: BLE001
                pass
        for name in containers:
            try:
                docker_remove(name)
            except Exception:  # noqa: BLE001
                pass
        shutil.rmtree(temp, ignore_errors=True)


if __name__ == "__main__":
    raise SystemExit(main())