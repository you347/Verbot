#!/usr/bin/env python3
"""R1-A 记忆生命周期一致性真实 E2E 门禁（隔离 MySQL + Redis + Java + Python）。

覆盖（04 §6.1 / 01 §6.3）：

1. resolver 只返回 approved、未删除、未过期的记忆，正文来自 MySQL；
2. pending / rejected / deleted / expired 不进入召回，``memory_visibility_violations=0``；
3. approved 命中且 ``authority="java"``、正文为 Java 权威值（不是 Chroma 旧正文）；
4. 超过 32 个 ID 的 resolver 请求返回 400（40001）；
5. Java 停止后共享召回 fail-closed：结果为空、来源 ``java_verify_error``。

隔离口径：一次性 MySQL/Redis 容器（随机宿主端口）+ 随机 ``server.port`` +
随机用户/Agent/任务 + 随机口令；只透传 ``safe_child_env`` 白名单，不读宿主密钥。
``--mode offline`` 只做模块/契约/迁移静态核对；``--mode live`` 启动真实栈。
无现成 jar 时 SKIP（不自动 Maven 构建）；SKIP 不计 PASS，FAIL 退出非 0。

运行::

    py -3.14 scripts/gate_memory_consistency_e2e.py --mode offline
    py -3.14 scripts/gate_memory_consistency_e2e.py --mode live \\
        --jar backend-java/target/verbot-backend-0.0.1-SNAPSHOT.jar
"""

from __future__ import annotations

import argparse
import asyncio
import json
import os
import secrets
import shutil
import sys
import tempfile
import time
import uuid
from pathlib import Path
from typing import Any, Sequence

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
    db_execute,
    db_insert,
    db_query,
    docker_port,
    docker_remove,
    docker_run,
    free_port,
    newest_jar,
    redis_ping,
    safe_child_env,
    seed_isolated_user,
    wait_health,
    wait_mysql_ready,
)

NAME = "memory_consistency_e2e"
FIXTURES = AI_DIR / "tests" / "fixtures" / "context_eval"
MEMORY_PY = AI_DIR / "app" / "core" / "memory.py"
INTERNAL_ROUTER = AI_DIR / "app" / "routers" / "internal.py"
RESOLVER_CONTROLLER = (
    REPO / "backend-java" / "src" / "main" / "java" / "com" / "verbot"
    / "memory" / "controller" / "GlobalMemoryResolveController.java"
)
SYNC_MIGRATION = REPO / "database" / "migrations" / "2026-12-02_memory_vector_sync.sql"
RESOLVE_PATH = "/api/v1/callback/memories/global/resolve"


class Checks:
    """PASS/FAIL/SKIP 三态计数；SKIP 不计入 PASS。"""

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
    parser = argparse.ArgumentParser(description="R1-A 记忆一致性真实 E2E 门禁")
    parser.add_argument("--mode", choices=("offline", "live", "auto"), default="auto",
                        help="offline 静态核对；live 启动隔离栈；auto 依赖齐全才启动")
    parser.add_argument("--jar", help="指定 Java jar（默认复用 target/*.jar，不自动构建）")
    parser.add_argument("--ready-timeout", type=float, default=240.0)
    parser.add_argument("--fixtures", default=str(FIXTURES))
    return parser.parse_args(argv)


def _read(path: Path) -> str:
    try:
        return path.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return ""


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

    controller = _read(RESOLVER_CONTROLLER)
    checks.check("resolver-in-memory-package",
                 RESOLVER_CONTROLLER.is_file() and "/memories/global" in controller,
                 "memory/controller/GlobalMemoryResolveController.java")
    checks.check("vector-sync-route-present",
                 "/memories/global/vector-sync" in _read(INTERNAL_ROUTER),
                 "app/routers/internal.py")
    memory_source = _read(MEMORY_PY)
    checks.check("python-recall-entrypoints",
                 "search_global_memories" in memory_source
                 and "get_last_shared_recall_source" in memory_source,
                 "app/core/memory.py")
    checks.check("migration-vector-sync-present", SYNC_MIGRATION.is_file(),
                 SYNC_MIGRATION.name)


def live_prereq_reason(args: argparse.Namespace) -> str | None:
    if shutil.which("docker") is None:
        return "docker 不可用"
    if shutil.which("java") is None:
        return "java 不可用"
    if args.jar:
        return None if Path(args.jar).expanduser().is_file() else "--jar 指定的文件不存在"
    if newest_jar() is None:
        return "backend-java/target 无现成 jar（本门禁不自动 mvn package）"
    return None


def _http_data(response: Any) -> dict[str, Any]:
    try:
        body = response.json()
    except ValueError:
        return {}
    data = body.get("data") if isinstance(body, dict) else None
    return data if isinstance(data, dict) else {}


def _http_code(response: Any) -> Any:
    try:
        body = response.json()
    except ValueError:
        return None
    return body.get("code") if isinstance(body, dict) else None


def _post_resolve(client: Any, internal_key: str, user_id: int,
                  memory_ids: list[int]) -> Any:
    return client.post(
        RESOLVE_PATH,
        headers={"X-Internal-Key": internal_key, "Content-Type": "application/json"},
        json={"user_id": int(user_id), "memory_ids": [int(i) for i in memory_ids]},
    )


def _seed_memory(port: int, password: str, user_id: int, *, category: str,
                 content: str, review_status: str, is_deleted: int,
                 version: int, valid_until: str | None) -> int:
    return db_insert(
        port, password,
        "INSERT INTO global_memories (user_id,category,content,source,review_status,"
        "is_deleted,version,valid_until,created_at,updated_at)"
        " VALUES (%s,%s,%s,'manual',%s,%s,%s,%s,NOW(),NOW())",
        (user_id, category, content, review_status, is_deleted, version, valid_until),
    )


def _seed_vector(port: int, password: str, user_id: int, memory_id: int,
                 chroma_id: str, preview: str) -> None:
    db_execute(
        port, password,
        "INSERT INTO memory_vectors (user_id,memory_type,source_id,agent_id,chroma_id,"
        "collection_name,embedding_model,content_preview,source_version,is_deleted)"
        " VALUES (%s,'global_memory',%s,NULL,%s,%s,'isolated-fake-embed',%s,0,0)",
        (user_id, memory_id, chroma_id, f"user_{user_id}_global", preview),
    )


def _seed_memory_fixture(port: int, password: str, user_id: int,
                         marker: str) -> dict[str, Any]:
    """落 5 类共享记忆 + memory_vectors；内容互不相同，便于断言正文来源。"""
    contents = {
        "approved": f"APPROVED-ACTIVE {marker}：用户偏好简洁回答。",
        "pending": f"PENDING {marker}：未审核内容不得召回。",
        "rejected": f"REJECTED {marker}：已拒绝内容不得召回。",
        "deleted": f"DELETED {marker}：已删除内容不得召回。",
        "expired": f"EXPIRED {marker}：已过期内容不得召回。",
    }
    ids = {
        "approved": _seed_memory(port, password, user_id, category="preference",
                                 content=contents["approved"], review_status="approved",
                                 is_deleted=0, version=3, valid_until=None),
        "pending": _seed_memory(port, password, user_id, category="preference",
                                content=contents["pending"], review_status="pending",
                                is_deleted=0, version=1, valid_until=None),
        "rejected": _seed_memory(port, password, user_id, category="preference",
                                 content=contents["rejected"], review_status="rejected",
                                 is_deleted=0, version=2, valid_until=None),
        "deleted": _seed_memory(port, password, user_id, category="preference",
                                content=contents["deleted"], review_status="approved",
                                is_deleted=1, version=2, valid_until=None),
        "expired": _seed_memory(port, password, user_id, category="preference",
                                content=contents["expired"], review_status="approved",
                                is_deleted=0, version=2,
                                valid_until="2020-01-01 00:00:00"),
    }
    chroma_ids: dict[str, str] = {}
    for name, memory_id in ids.items():
        chroma_id = f"chroma-{memory_id}-{uuid.uuid4().hex[:8]}"
        chroma_ids[name] = chroma_id
        _seed_vector(port, password, user_id, memory_id, chroma_id, contents[name][:200])
    return {"ids": ids, "contents": contents, "chroma_ids": chroma_ids}


def _resolver_checks(client: Any, internal_key: str, user_id: int,
                     fixture: dict[str, Any], other_memory_id: int,
                     checks: Checks) -> None:
    ids = fixture["ids"]
    contents = fixture["contents"]
    requested = list(ids.values()) + [other_memory_id]
    response = _post_resolve(client, internal_key, user_id, requested)
    data = _http_data(response)
    items = data.get("items") if isinstance(data.get("items"), list) else []
    returned = {int(item.get("memory_id")): item for item in items if isinstance(item, dict)}

    checks.check("resolver-http-ok",
                 response.status_code == 200 and _http_code(response) == 200,
                 f"http={response.status_code} code={_http_code(response)}")
    checks.check("resolver-only-approved-active",
                 set(returned) == {ids["approved"]},
                 f"returned={sorted(returned)}")
    approved = returned.get(ids["approved"], {})
    checks.check("resolver-content-from-db",
                 approved.get("content") == contents["approved"],
                 "content 与 MySQL 权威值一致")
    checks.check("resolver-version",
                 int(approved.get("version") or 0) == 3,
                 f"version={approved.get('version')}")
    checks.check("resolver-cross-user-excluded",
                 other_memory_id not in returned,
                 f"other_user_memory={other_memory_id}")

    too_many = _post_resolve(client, internal_key, user_id, list(range(1, 34)))
    checks.check("resolver-max-32-ids",
                 too_many.status_code == 400 or _http_code(too_many) == 40001,
                 f"http={too_many.status_code} code={_http_code(too_many)}")


def _python_checks(mysql_port: int, mysql_password: str, java_port: int,
                   internal_key: str, user_id: int, fixture: dict[str, Any],
                   checks: Checks) -> None:
    os.environ.update({
        "MYSQL_HOST": "127.0.0.1", "MYSQL_PORT": str(mysql_port),
        "MYSQL_DATABASE": "verbot", "MYSQL_USER": "root",
        "MYSQL_PASSWORD": mysql_password,
        "JAVA_API_BASE_URL": f"http://127.0.0.1:{java_port}",
        "VERBOT_INTERNAL_KEY": internal_key, "INTERNAL_KEY": "",
        "DASHSCOPE_API_KEY": "", "LOG_LEVEL": "INFO", "TZ": "Asia/Shanghai",
    })

    from app.core import memory  # noqa: PLC0415 - 必须在 env 注入之后
    from app.services import vector_store  # noqa: PLC0415

    ids = fixture["ids"]
    contents = fixture["contents"]
    chroma_ids = fixture["chroma_ids"]
    candidate_ids = list(chroma_ids.values())
    chroma_documents = [f"CHROMA-STALE {name} {uuid.uuid4().hex}" for name in chroma_ids]

    def fake_query_similar(**_: Any) -> dict[str, Any]:
        return {
            "ids": [candidate_ids],
            "documents": [chroma_documents],
            "distances": [[0.1 * index for index in range(len(candidate_ids))]],
        }

    vector_store.query_similar = fake_query_similar
    results = asyncio.run(memory.search_global_memories(int(user_id), "用户偏好", top_k=10))
    returned_ids = [int(hit.get("source_id") or 0) for hit in results]
    forbidden = {ids["pending"], ids["rejected"], ids["deleted"], ids["expired"]}
    violations = len(set(returned_ids) & forbidden)
    checks.check("memory-visibility-violations-zero", violations == 0,
                 f"violations={violations} returned={returned_ids}")
    checks.check("approved-recalled", returned_ids == [ids["approved"]],
                 f"returned={returned_ids}")
    checks.check("content-overridden-by-java",
                 bool(results) and all(hit.get("content") == contents["approved"]
                                       for hit in results),
                 "正文不是 Chroma 旧文档")
    checks.check("authority-java",
                 bool(results) and all(hit.get("authority") == "java"
                                       and int(hit.get("memory_version") or 0) == 3
                                       for hit in results),
                 "authority=java / memory_version=3")

    # estimator 指标（本门禁直接可测）：可见性违规必须 0。
    checks.check("metric-memory_visibility_violations", violations == 0,
                 f"memory_visibility_violations={violations}")


def run_live(args: argparse.Namespace, checks: Checks, temp: Path,
             containers: list[str], services: list[ServiceProcess]) -> None:
    reason = live_prereq_reason(args)
    if reason:
        checks.skip("live-isolated-stack", reason)
        return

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
    mysql_name = f"verbot-mem-mysql-{uuid.uuid4().hex[:10]}"
    containers.append(mysql_name)
    docker_run(mysql_name, "mysql:8.0", mysql_env, str(init_dir),
               ["--character-set-server=utf8mb4", "--collation-server=utf8mb4_unicode_ci",
                "--default-authentication-plugin=mysql_native_password"])
    mysql_port = docker_port(mysql_name, "3306/tcp")
    wait_mysql_ready(mysql_port, mysql_password, args.ready_timeout)
    print(f"[INFO] mysql_ready isolated_port={mysql_port}", flush=True)

    redis_env = temp / "redis.env"
    redis_env.write_text(f"REDIS_PASSWORD={redis_password}\nTZ=Asia/Shanghai\n",
                         encoding="utf-8")
    redis_name = f"verbot-mem-redis-{uuid.uuid4().hex[:10]}"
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

    workspace = temp / "workspace"
    workspace.mkdir(parents=True, exist_ok=True)
    main_user = seed_isolated_user(mysql_port, mysql_password, workspace, "mem-gate-main")
    other_user = seed_isolated_user(mysql_port, mysql_password, workspace, "mem-gate-other")
    marker = f"MEM-GATE-{uuid.uuid4().hex[:8]}"
    fixture = _seed_memory_fixture(mysql_port, mysql_password, main_user["user_id"], marker)
    other_memory_id = _seed_memory(
        mysql_port, mysql_password, other_user["user_id"], category="preference",
        content=f"OTHER-USER {marker} 不得跨用户返回。", review_status="approved",
        is_deleted=0, version=1, valid_until=None,
    )
    print(f"[INFO] seeded user={main_user['user_id']} other={other_user['user_id']} "
          f"memory_ids={fixture['ids']}", flush=True)

    java_port = free_port()
    for name, port in (("mysql", mysql_port), ("redis", redis_port), ("java", java_port)):
        if port in FORBIDDEN_PORTS:
            raise GateError(f"隔离端口与宿主服务冲突：{name}={port}")
    jar = Path(args.jar).expanduser().resolve() if args.jar else newest_jar()
    if jar is None:
        raise GateError("未找到 Java jar")
    java_env = safe_child_env({
        "SERVER_PORT": str(java_port),
        "MYSQL_HOST": "127.0.0.1", "MYSQL_PORT": str(mysql_port),
        "MYSQL_DATABASE": "verbot", "MYSQL_USERNAME": "root",
        "MYSQL_PASSWORD": mysql_password,
        "REDIS_HOST": "127.0.0.1", "REDIS_PORT": str(redis_port),
        "REDIS_DATABASE": "0", "REDIS_PASSWORD": redis_password,
        "JWT_SECRET": jwt_secret, "VERBOT_INTERNAL_KEY": internal_key,
        "API_KEY_SECRET": api_key_secret,
        "VERBOT_MEMORY_VECTOR_SYNC_ENABLED": "false",
        "VERBOT_AUTONOMY_ENABLED": "false",
        "VERBOT_AUTONOMY_SCHEDULER_ENABLED": "false",
        "VERBOT_TASK_DISPATCH_SCANNER_ENABLED": "false",
        "TZ": "Asia/Shanghai", "LOG_LEVEL": "INFO",
    })
    java_process = ServiceProcess(
        "java",
        ["java", "-jar", str(jar), f"--server.port={java_port}",
         "--spring.profiles.active=dev",
         "--verbot.memory.vector-sync.enabled=false"],
        env=java_env, cwd=temp, log_path=temp / "java.log",
        secrets_to_hide=secrets_to_hide,
    )
    services.append(java_process)
    java_process.start()

    import httpx  # noqa: PLC0415 - 仅 live 分支需要

    client = httpx.Client(base_url=f"http://127.0.0.1:{java_port}", trust_env=False, timeout=20)
    try:
        wait_health(client, f"http://127.0.0.1:{java_port}/health", java_process,
                    args.ready_timeout)
        checks.check("live-java-health", True, f"port={java_port}")

        _resolver_checks(client, internal_key, main_user["user_id"], fixture,
                         other_memory_id, checks)
        _python_checks(mysql_port, mysql_password, java_port, internal_key,
                       main_user["user_id"], fixture, checks)
    finally:
        client.close()

    # fail-closed：停 Java 后共享召回必须为空且标记 java_verify_error。
    java_process.stop()
    time.sleep(1.0)
    from app.core import memory  # noqa: PLC0415 - 已在 _python_checks 导入
    results = asyncio.run(memory.search_global_memories(
        int(main_user["user_id"]), "用户偏好", top_k=10))
    checks.check("resolver-503-fail-closed", results == [],
                 f"shared_returned={len(results)}")
    checks.check("resolver-503-source-marker",
                 memory.get_last_shared_recall_source() == "java_verify_error",
                 f"source={memory.get_last_shared_recall_source()}")

    checks.skip("delete-sync-worker-propagation",
                "删除传播依赖 Java MemoryVectorSyncWorker + 真实 Chroma；本门禁覆盖读时安全，"
                "写路径由 R1-A worker 单测与 Gate 2 覆盖")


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
            run_live(args, checks, temp, containers, services)
        else:
            checks.skip("live-isolated-stack", "--mode offline")
            checks.skip("metric-memory_visibility_violations",
                        "--mode offline；live 模式会真实断言为 0")
        return checks.summary(time.monotonic() - started)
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
