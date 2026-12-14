#!/usr/bin/env python3
"""R1-A 记忆生命周期一致性 E2E 门禁（骨架；隔离 MySQL + Java，缺依赖即 SKIP）。

覆盖目标（04 §6.1，待 R1-A 合入后补齐业务断言）：

1. pending / rejected / deleted / expired 不进入召回；
2. approved 可召回；
3. Java resolver 503 时共享为空、私有保留、事件 ``java_verify_error``；
4. 删除同步最终传播；
5. 隔离栈使用随机端口/临时库/随机口令，绝不连接宿主 3307/8082。

本卡只交付**可运行骨架**：

- ``--mode offline``：只做夹具/契约/迁移的静态核对；
- ``--mode live`` / ``auto``：依赖齐全时启动隔离 MySQL + Java，健康检查后探测
  resolver 端点；产品端点未合入则逐项 SKIP 并写明原因；
- **不自动执行 Maven 构建**（真实 Java 启动成本需主控决定），无现成 jar 时 SKIP；
- SKIP 不计入 PASS，FAIL 退出非 0。

运行::

    py -3.14 scripts/gate_memory_consistency_e2e.py --mode offline
    py -3.14 scripts/gate_memory_consistency_e2e.py --mode live --jar backend-java/target/verbot.jar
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
from typing import Sequence

SCRIPTS = Path(__file__).resolve().parent
REPO = SCRIPTS.parent
AI_DIR = REPO / "ai-python"
for _path in (SCRIPTS, AI_DIR):
    if str(_path) not in sys.path:
        sys.path.insert(0, str(_path))

from gate_job_retry_e2e import (  # noqa: E402
    FORBIDDEN_PORTS,
    GateError,
    ServiceProcess,
    copy_fresh_schema,
    docker_port,
    docker_remove,
    docker_run,
    free_port,
    newest_jar,
    safe_child_env,
    wait_health,
    wait_mysql_ready,
)

NAME = "memory_consistency_e2e"
FIXTURES = AI_DIR / "tests" / "fixtures" / "context_eval"
JAVA_API = REPO / "contracts" / "openapi" / "java-api.yaml"
PY_INTERNAL_API = REPO / "contracts" / "openapi" / "python-internal.yaml"
JAVA_CONTROLLER = (
    REPO / "backend-java" / "src" / "main" / "java" / "com" / "verbot"
    / "callback" / "controller" / "CallbackController.java"
)
MEMORY_PY = AI_DIR / "app" / "core" / "memory.py"
INTERNAL_ROUTER = AI_DIR / "app" / "routers" / "internal.py"
SYNC_MIGRATION = REPO / "database" / "migrations" / "2026-12-02_memory_vector_sync.sql"


class Checks:
    def __init__(self) -> None:
        self.items: list[tuple[str, str, str]] = []

    def check(self, name: str, ok: bool, detail: str = "") -> bool:
        status = "PASS" if ok else "FAIL"
        self.items.append((name, status, detail))
        print(f"[{status}] {name} {detail}".rstrip(), flush=True)
        return bool(ok)

    def skip(self, name: str, reason: str) -> None:
        self.items.append((name, "SKIP", reason))
        print(f"[SKIP] {name} {reason}".rstrip(), flush=True)

    @property
    def failed(self) -> int:
        return sum(1 for _, status, _ in self.items if status == "FAIL")

    @property
    def failures(self) -> list[str]:
        return [name for name, status, _ in self.items if status == "FAIL"]

    def summary(self, duration: float) -> int:
        passed = sum(1 for _, status, _ in self.items if status == "PASS")
        skipped = sum(1 for _, status, _ in self.items if status == "SKIP")
        print(
            f"GATE {NAME} PASS={passed} FAIL={self.failed} "
            f"SKIP={skipped} duration={duration:.2f}s",
            flush=True,
        )
        print("FAILURES: " + (",".join(self.failures) if self.failures else "-"), flush=True)
        return 0 if self.failed == 0 else 1


def parse_args(argv: Sequence[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="R1-A 记忆一致性 E2E 门禁（骨架）")
    parser.add_argument("--mode", choices=("offline", "live", "auto"), default="auto",
                        help="offline 只做静态核对；live 启动隔离栈；auto 依赖齐全才启动")
    parser.add_argument("--jar", help="指定 Java jar（默认复用 target/*.jar，不自动构建）")
    parser.add_argument("--ready-timeout", type=float, default=180.0)
    parser.add_argument("--fixtures", default=str(FIXTURES))
    return parser.parse_args(argv)


def _read(path: Path) -> str:
    try:
        return path.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return ""


def _contains(needle: str, *paths: Path) -> bool:
    return any(needle in _read(path) for path in paths)


def _fixture_cases(path: Path) -> set[str]:
    try:
        rows = [json.loads(line) for line in _read(path).splitlines() if line.strip()]
    except json.JSONDecodeError:
        return set()
    return {str(row.get("case")) for row in rows if isinstance(row, dict)}


def offline_checks(checks: Checks, fixtures: Path) -> None:
    cases = _fixture_cases(fixtures / "memory_cases.jsonl")
    checks.check("fixtures-memory-cases",
                 {"pending", "rejected", "deleted", "expired", "resolve_error"} <= cases,
                 "cases=" + ",".join(sorted(cases)))

    memory_source = _read(MEMORY_PY)
    checks.check("python-recall-entrypoints",
                 "search_global_memories" in memory_source
                 and "search_agent_memories" in memory_source,
                 "app/core/memory.py")

    checks.check("contract-resolver-route",
                 "/api/v1/callback/memories/global/resolve" in _read(JAVA_API),
                 "contracts/openapi/java-api.yaml")
    checks.check("contract-vector-sync-route",
                 "/api/v1/memories/global/vector-sync" in _read(PY_INTERNAL_API),
                 "contracts/openapi/python-internal.yaml")
    checks.check("migration-vector-sync-present",
                 SYNC_MIGRATION.is_file(),
                 SYNC_MIGRATION.name)

    if _contains("memories/global/resolve", JAVA_CONTROLLER):
        checks.check("java-resolver-implemented", True, JAVA_CONTROLLER.name)
    else:
        checks.skip("java-resolver-implemented",
                    "R1-A Java 端点未合入本 worktree；契约已冻结，实现属并行 Lane")
    if _contains("vector-sync", INTERNAL_ROUTER):
        checks.check("python-vector-sync-route", True, "app/routers/internal.py")
    else:
        checks.skip("python-vector-sync-route",
                    "R1-A Python 内部端点未合入本 worktree；契约已冻结，实现属并行 Lane")


def live_prereq_reason(args: argparse.Namespace) -> str | None:
    if shutil.which("docker") is None:
        return "docker 不可用"
    if shutil.which("java") is None:
        return "java 不可用"
    if args.jar:
        if not Path(args.jar).expanduser().is_file():
            return "--jar 指定的文件不存在"
        return None
    if newest_jar() is None:
        return "backend-java/target 无现成 jar；本骨架不自动 mvn package（成本需主控决定）"
    return None


def live_checks(args: argparse.Namespace, checks: Checks, temp: Path,
                containers: list[str], services: list[ServiceProcess]) -> None:
    reason = live_prereq_reason(args)
    if reason:
        checks.skip("live-isolated-stack", reason)
        return

    mysql_password = secrets.token_urlsafe(24)
    internal_key = secrets.token_urlsafe(32)
    jwt_secret = secrets.token_hex(32)
    secrets_to_hide = [mysql_password, internal_key, jwt_secret]

    init_dir = temp / "mysql-init"
    copy_fresh_schema(init_dir)
    mysql_env = temp / "mysql.env"
    mysql_env.write_text(
        f"MYSQL_ROOT_PASSWORD={mysql_password}\nMYSQL_DATABASE=verbot\nTZ=Asia/Shanghai\n",
        encoding="utf-8",
    )
    mysql_name = f"verbot-mem-mysql-{uuid.uuid4().hex[:10]}"
    containers.append(mysql_name)
    docker_run(mysql_name, "mysql:8.0", mysql_env, str(init_dir),
               ["--character-set-server=utf8mb4", "--collation-server=utf8mb4_unicode_ci"])
    mysql_port = docker_port(mysql_name, "3306/tcp")
    wait_mysql_ready(mysql_port, mysql_password, args.ready_timeout)
    print(f"[INFO] mysql_ready isolated_port={mysql_port}", flush=True)

    java_port = free_port()
    if java_port in FORBIDDEN_PORTS:
        raise GateError(f"隔离端口与宿主服务冲突：java={java_port}")
    jar = Path(args.jar).expanduser().resolve() if args.jar else newest_jar()
    if jar is None:
        raise GateError("未找到 Java jar")
    java_env = safe_child_env({
        "SERVER_PORT": str(java_port),
        "MYSQL_HOST": "127.0.0.1", "MYSQL_PORT": str(mysql_port),
        "MYSQL_DATABASE": "verbot", "MYSQL_USERNAME": "root",
        "MYSQL_PASSWORD": mysql_password,
        "JWT_SECRET": jwt_secret, "VERBOT_INTERNAL_KEY": internal_key,
        "VERBOT_AUTONOMY_ENABLED": "false",
        "VERBOT_AUTONOMY_SCHEDULER_ENABLED": "false",
        "VERBOT_TASK_DISPATCH_SCANNER_ENABLED": "false",
        "TZ": "Asia/Shanghai", "LOG_LEVEL": "INFO",
    })
    java_process = ServiceProcess(
        "java",
        ["java", "-jar", str(jar), f"--server.port={java_port}",
         "--spring.profiles.active=dev"],
        env=java_env, cwd=temp, log_path=temp / "java.log",
        secrets_to_hide=secrets_to_hide,
    )
    services.append(java_process)
    java_process.start()

    import httpx  # noqa: PLC0415 - 仅 live 分支需要

    client = httpx.Client(base_url=f"http://127.0.0.1:{java_port}", trust_env=False, timeout=15)
    try:
        wait_health(client, f"http://127.0.0.1:{java_port}/health", java_process,
                    args.ready_timeout)
        checks.check("live-java-health", True, f"port={java_port}")

        response = client.post(
            "/api/v1/callback/memories/global/resolve",
            headers={"X-Internal-Key": internal_key},
            json={"user_id": 1, "memory_ids": [1]},
        )
        if response.status_code in (404, 405, 501):
            checks.skip("live-resolver-endpoint",
                        f"http={response.status_code}；R1-A resolver 未合入")
        else:
            checks.check("live-resolver-endpoint", True, f"http={response.status_code}")
        for name in (
            "pending-not-recalled",
            "approved-recalled",
            "rejected-not-recalled",
            "deleted-not-recalled",
            "expired-private-not-recalled",
            "resolver-503-fail-closed",
        ):
            checks.skip(f"live-{name}",
                        "骨架阶段未实现业务断言；待 R1-A/M2 合入后补齐（不以 fake 冒充 live）")
    finally:
        client.close()


def main(argv: Sequence[str] | None = None) -> int:
    try:
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    except Exception:  # noqa: BLE001
        pass

    args = parse_args(argv)
    started = time.monotonic()
    checks = Checks()
    temp = Path(tempfile.mkdtemp(prefix="verbot-mem-gate-"))
    containers: list[str] = []
    services: list[ServiceProcess] = []
    try:
        offline_checks(checks, Path(args.fixtures).expanduser().resolve())
        if args.mode in ("live", "auto"):
            live_checks(args, checks, temp, containers, services)
        else:
            checks.skip("live-isolated-stack", "--mode offline")
        return checks.summary(time.monotonic() - started)
    except GateError as exc:
        print(f"[ERROR] {exc}", flush=True)
        for service in services:
            print(f"--- {service.name} tail ---", flush=True)
            print(service.tail(40), flush=True)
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
