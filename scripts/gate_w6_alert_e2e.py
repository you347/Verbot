#!/usr/bin/env python3
"""W6 告警真实 firing：真实 Java 指标 + 真实 Prometheus 规则。

与前一份 fixture 验证的区别：``verbot_harness_jobs{state="unknown"}`` 来自真实 Java
进程对真实 MySQL ``harness_jobs`` 表的计数（插入一条 state=unknown 的 Job 行），
不是临时指标服务。

流程：一次性 MySQL/Redis → Java（harness enabled + /actuator/prometheus）→
插入 unknown Job → Prometheus 容器抓取 Java 并加载仓库 ``deploy/monitoring/prometheus/alerts.yml``
→ 断言 ``VerbotHarnessJobUnknown`` 进入 firing。

运行::

    py -3.14 scripts/gate_w6_alert_e2e.py --skip-build
"""

from __future__ import annotations

import argparse
import json
import secrets
import shutil
import sys
import tempfile
import time
import uuid
from pathlib import Path
from typing import Any, Sequence

import httpx

SCRIPTS = Path(__file__).resolve().parent
REPO = SCRIPTS.parent
for path in (SCRIPTS,):
    if str(path) not in sys.path:
        sys.path.insert(0, str(path))

from gate_job_retry_e2e import (  # noqa: E402
    FORBIDDEN_PORTS,
    GateError,
    ServiceProcess,
    copy_fresh_schema,
    db_execute,
    docker_port,
    docker_remove,
    docker_run,
    free_port,
    redis_ping,
    resolve_jar,
    run_command,
    safe_child_env,
    wait_health,
    wait_mysql_ready,
)

ALERT_NAME = "VerbotHarnessJobUnknown"
RULES_FILE = REPO / "deploy" / "monitoring" / "prometheus" / "alerts.yml"


def parse_args(argv: Sequence[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="W6 真实 Java 指标告警 firing 门禁")
    parser.add_argument("--jar", help="使用指定 Java jar（默认现场 mvn package）")
    parser.add_argument("--skip-build", action="store_true", help="复用最新 target/*.jar")
    parser.add_argument("--ready-timeout", type=float, default=180.0)
    parser.add_argument("--fire-timeout", type=float, default=150.0,
                        help="等待 alert firing 的秒数（规则 for=1m）")
    return parser.parse_args(argv)


def run_e2e(args: argparse.Namespace, temp: Path, containers: list[str],
            services: list[ServiceProcess]) -> int:
    results: list[tuple[str, bool, str]] = []

    def check(name: str, ok: bool, detail: str = "") -> bool:
        results.append((name, bool(ok), detail))
        print(f"[{'PASS' if ok else 'FAIL'}] {name} {detail}".rstrip(), flush=True)
        return bool(ok)

    mysql_password = secrets.token_urlsafe(24)
    redis_password = secrets.token_urlsafe(24)
    internal_key = secrets.token_urlsafe(32)
    jwt_secret = secrets.token_hex(32)
    api_key_secret = secrets.token_hex(32)
    secrets_to_hide = [mysql_password, redis_password, internal_key, jwt_secret, api_key_secret]

    init_dir = temp / "mysql-init"
    copy_fresh_schema(init_dir)
    mysql_env = temp / "mysql.env"
    mysql_env.write_text(
        f"MYSQL_ROOT_PASSWORD={mysql_password}\nMYSQL_DATABASE=verbot\nTZ=Asia/Shanghai\n",
        encoding="utf-8",
    )
    mysql_name = f"verbot-w6-mysql-{uuid.uuid4().hex[:10]}"
    containers.append(mysql_name)
    docker_run(mysql_name, "mysql:8.0", mysql_env, str(init_dir),
               ["--character-set-server=utf8mb4", "--collation-server=utf8mb4_unicode_ci"])
    mysql_port = docker_port(mysql_name, "3306/tcp")
    wait_mysql_ready(mysql_port, mysql_password)
    print(f"[INFO] mysql_ready isolated_port={mysql_port}", flush=True)

    redis_env = temp / "redis.env"
    redis_env.write_text(f"REDIS_PASSWORD={redis_password}\nTZ=Asia/Shanghai\n",
                         encoding="utf-8")
    redis_name = f"verbot-w6-redis-{uuid.uuid4().hex[:10]}"
    containers.append(redis_name)
    docker_run(redis_name, "redis:7.2-alpine", redis_env,
               command=["sh", "-c", 'exec redis-server --requirepass "$REDIS_PASSWORD"'])
    redis_port = docker_port(redis_name, "6379/tcp")
    deadline = time.monotonic() + 90
    while not redis_ping(redis_port, redis_password):
        if time.monotonic() >= deadline:
            raise GateError("隔离 Redis 启动超时")
        time.sleep(0.5)
    print(f"[INFO] redis_ready isolated_port={redis_port}", flush=True)

    java_port = free_port()
    if java_port in FORBIDDEN_PORTS:
        raise GateError(f"隔离端口与宿主服务冲突：java={java_port}")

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
        "VERBOT_AUTONOMY_ENABLED": "false",
        "VERBOT_AUTONOMY_SCHEDULER_ENABLED": "false",
        "VERBOT_TASK_DISPATCH_SCANNER_ENABLED": "false",
        "TZ": "Asia/Shanghai", "LOG_LEVEL": "INFO",
    })
    java_process = ServiceProcess(
        "java",
        ["java", "-jar", str(jar), f"--server.port={java_port}",
         "--spring.profiles.active=dev",
         "--management.endpoints.web.exposure.include=health,prometheus",
         "--verbot.harness.jobs.enabled=true",
         "--verbot.harness.metrics.state-poll-interval-ms=2000"],
        env=java_env, cwd=temp, log_path=temp / "java.log",
        secrets_to_hide=secrets_to_hide,
    )
    services.append(java_process)
    java_process.start()
    client = httpx.Client(base_url=f"http://127.0.0.1:{java_port}", trust_env=False,
                          timeout=15)
    wait_health(client, f"http://127.0.0.1:{java_port}/health", java_process,
                args.ready_timeout)
    print("[INFO] java_ready", flush=True)

    # ---------------- 真实 unknown Job 行 ----------------
    job_id = str(uuid.uuid4())
    db_execute(
        mysql_port, mysql_password,
        "INSERT INTO harness_jobs (job_id,idempotency_key,task_id,user_id,tool,args_hash,"
        "args_preview,state,attempt_no,timeout_seconds) VALUES (%s,%s,1,1,'shell_exec',%s,'',"
        "'unknown',1,900)",
        (job_id, (uuid.uuid4().hex + uuid.uuid4().hex)[:64],
         (uuid.uuid4().hex + uuid.uuid4().hex)[:64]),
    )
    print(f"[INFO] unknown_job_inserted job_id={job_id}", flush=True)

    metric_ok = False
    deadline = time.monotonic() + 45
    while time.monotonic() < deadline:
        try:
            body = client.get("/actuator/prometheus").text
        except Exception:  # noqa: BLE001 - 启动期可重试
            body = ""
        if 'verbot_harness_jobs{' in body and 'state="unknown"' in body and "} 1.0" in body:
            metric_ok = True
            break
        time.sleep(1)
    check("java-metric-unknown-1", metric_ok, "verbot_harness_jobs{state=unknown}=1")
    if not metric_ok:
        raise GateError("Java /actuator/prometheus 未出现 unknown=1")

    # ---------------- Prometheus（真实规则文件） ----------------
    prom_config = temp / "prometheus.yml"
    prom_config.write_text(
        "global:\n"
        "  scrape_interval: 5s\n"
        "  evaluation_interval: 5s\n"
        "rule_files:\n"
        "  - /etc/prometheus/rules/alerts.yml\n"
        "scrape_configs:\n"
        "  - job_name: verbot-java\n"
        "    metrics_path: /actuator/prometheus\n"
        "    static_configs:\n"
        f"      - targets: ['host.docker.internal:{java_port}']\n",
        encoding="utf-8",
    )
    prom_name = f"verbot-w6-prom-{uuid.uuid4().hex[:10]}"
    containers.append(prom_name)
    run_command([
        "docker", "run", "-d", "--name", prom_name,
        "-p", "127.0.0.1::9090",
        "-v", f"{prom_config}:/etc/prometheus/prometheus.yml:ro",
        "-v", f"{RULES_FILE}:/etc/prometheus/rules/alerts.yml:ro",
        "prom/prometheus:latest",
        "--config.file=/etc/prometheus/prometheus.yml",
    ], timeout=240)
    prom_port = docker_port(prom_name, "9090/tcp")
    prom = httpx.Client(base_url=f"http://127.0.0.1:{prom_port}", trust_env=False,
                        timeout=10)
    deadline = time.monotonic() + 60
    while time.monotonic() < deadline:
        try:
            if prom.get("/-/ready").status_code == 200:
                break
        except Exception:  # noqa: BLE001
            pass
        time.sleep(1)
    else:
        raise GateError("Prometheus 未就绪")
    check("prometheus-ready", True, f"port={prom_port}")

    rules_test = run_command([
        "docker", "run", "--rm",
        "-v", f"{RULES_FILE.parent}:/rules",
        "--entrypoint", "promtool", "prom/prometheus:latest",
        "test", "rules", "/rules/alerts_test.yml",
    ], timeout=300)
    check("promtool-all-9-rules", rules_test.returncode == 0,
           f"rc={rules_test.returncode} {(rules_test.stderr or '')[:120]}")

    deadline = time.monotonic() + args.fire_timeout
    firing: dict[str, Any] | None = None
    while time.monotonic() < deadline:
        try:
            alerts = prom.get("/api/v1/alerts").json().get("data", {}).get("alerts", [])
        except Exception:  # noqa: BLE001
            alerts = []
        for alert in alerts:
            if alert.get("labels", {}).get("alertname") == ALERT_NAME \
                    and alert.get("state") == "firing":
                firing = alert
                break
        if firing:
            break
        time.sleep(2)
    check("alert-real-firing", firing is not None,
           f"state={None if firing is None else firing.get('state')}")
    if firing is None:
        raise GateError(f"{ALERT_NAME} 未进入 firing")

    evidence = {
        "alert": firing,
        "job_id": job_id,
        "java_metric_source": "real /actuator/prometheus (MySQL harness_jobs state=unknown)",
        "prometheus_port": prom_port,
    }
    evidence_path = REPO / ".run" / "wavec" / "w6-real-firing.json"
    evidence_path.parent.mkdir(parents=True, exist_ok=True)
    evidence_path.write_text(json.dumps(evidence, ensure_ascii=False, indent=2),
                             encoding="utf-8")
    print(f"[INFO] evidence={evidence_path}", flush=True)

    passed = sum(1 for _, ok, _ in results if ok)
    failed = len(results) - passed
    print(f"\nW6 ALERT RESULT PASS={passed} FAIL={failed}", flush=True)
    if failed:
        print("FAILED=" + ",".join(name for name, ok, _ in results if not ok), flush=True)
    prom.close()
    client.close()
    return 0 if failed == 0 else 1


def main(argv: Sequence[str] | None = None) -> int:
    args = parse_args(argv)
    temp = Path(tempfile.mkdtemp(prefix="verbot-w6-alert-"))
    containers: list[str] = []
    services: list[ServiceProcess] = []
    try:
        return run_e2e(args, temp, containers, services)
    except GateError as exc:
        print(f"[ERROR] {exc}", flush=True)
        for service in services:
            print(f"--- {service.name} tail ---", flush=True)
            print(service.tail(60), flush=True)
        return 1
    except Exception as exc:  # noqa: BLE001
        print(f"[ERROR] {type(exc).__name__}: {exc}", flush=True)
        for service in services:
            print(f"--- {service.name} tail ---", flush=True)
            print(service.tail(60), flush=True)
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