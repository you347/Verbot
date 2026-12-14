#!/usr/bin/env python3
"""R1-C 上下文配方与 Handoff 真实门禁（纯模块 + 隔离 Java handoff）。

覆盖（04 §6.3 / 03 §5）：

纯函数（真实 ``app.context.recipe`` / ``handoff``）：
1. 同输入两次构建 ``recipe_hash`` 相同；
2. 改 body section → ``recipe_hash`` 变化、``static_prefix_hash`` 不变；
3. 改 head section → 静态前缀 hash 变化；
4. manifest 序列化不含正文；
5. manifest >32KB 时只保留聚合值 + warning；
6. ``done`` 无 evidence 降级为 ``undone``；
7. handoff 序列化 >16KB 拒绝写入；
8. 敏感信息命中拒绝；
9. handoff hash 幂等（同 payload 两次相同）。

真实隔离栈（MySQL + Redis + Java）：
10. POST handoff → 200；同 payload 重放 ``duplicate=true`` 且同 id；
11. GET latest 返回同一 payload；
12. 越权 user / 不存在 task → 404；超限 / 敏感 → 400。

无现成 jar 或 docker/java 不可用时，仅把 Java 部分标 SKIP 并写明原因；
纯模块断言仍必须真实 PASS。SKIP 不计 PASS，FAIL 退出非 0。

运行::

    py -3.14 scripts/gate_context_recipe_e2e.py --mode offline
    py -3.14 scripts/gate_context_recipe_e2e.py --mode live \\
        --jar backend-java/target/verbot-backend-0.0.1-SNAPSHOT.jar
"""

from __future__ import annotations

import argparse
import hashlib
import json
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
    create_task_run,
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

NAME = "context_recipe_e2e"
FIXTURES = AI_DIR / "tests" / "fixtures" / "context_eval"
JAVA_API = REPO / "contracts" / "openapi" / "java-api.yaml"
HANDOFF_WRITE_PATH = "/api/v1/callback/tasks/{task_id}/handoffs"
HANDOFF_LATEST_PATH = "/api/v1/callback/tasks/{task_id}/handoffs/latest"
BODY_SENTINEL = "绝密正文片段-RECIPE-不可外泄"
CREATED_AT = "2026-12-02T12:00:00+08:00"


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
    parser = argparse.ArgumentParser(description="R1-C 上下文配方/Handoff 真实门禁")
    parser.add_argument("--mode", choices=("offline", "live", "auto"), default="auto")
    parser.add_argument("--jar", help="指定 Java jar（默认复用 target/*.jar，不自动构建）")
    parser.add_argument("--ready-timeout", type=float, default=240.0)
    parser.add_argument("--fixtures", default=str(FIXTURES))
    return parser.parse_args(argv)


def _read(path: Path) -> str:
    try:
        return path.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return ""


def _load_jsonl(path: Path) -> list[dict[str, Any]]:
    rows: list[dict[str, Any]] = []
    for line in _read(path).splitlines():
        line = line.strip()
        if line:
            rows.append(json.loads(line))
    return rows


def _sections() -> list[Any]:
    from app.context.recipe import build_section  # noqa: PLC0415

    return [
        build_section(section_id="policy.agent", position="head", source_kind="policy",
                      source_ref="agent:1", trust="policy", content="你是测试助手。"),
        build_section(section_id="policy.workspace", position="head",
                      source_kind="workspace_rule", source_ref="AGENTS.md",
                      trust="workspace_rule", content="工作区纪律：只读优先。"),
        build_section(section_id="memory.long_term", position="body", source_kind="memory",
                      source_ref="memory:1", trust="workspace_data",
                      content="用户偏好简洁回答。" + BODY_SENTINEL),
        build_section(section_id="task.current", position="tail", source_kind="task",
                      source_ref="task:1", trust="workspace_data",
                      content="当前任务：汇总结果。"),
    ]


def _build(manifest_sections: list[Any], max_bytes: int = 32768) -> Any:
    from app.context.recipe import build_manifest  # noqa: PLC0415

    return build_manifest(manifest_sections, model="gate-model", max_bytes=max_bytes)


def _contract(goal: str = "完成 Gate 3 收口", *, done_without_evidence: bool = False,
              large: bool = False, task_id: int = 321, run_id: str | None = None,
              session_id: str = "gate-session") -> Any:
    from app.context.handoff import (  # noqa: PLC0415
        HandoffContract,
        HandoffDebt,
        HandoffItem,
        HandoffRefutation,
    )

    repeats = 60 if large else 30
    done = [HandoffItem(key=f"step-{index}", summary="已完成步骤" * repeats,
                        evidence_ref=None if done_without_evidence else f"tool_result_events#{index}")
            for index in range(1, (21 if large else 3))]
    undone = [HandoffItem(key=f"todo-{index}", summary="未完成步骤" * repeats,
                          evidence_ref=None)
              for index in range(1, (21 if large else 3))]
    refuted = [HandoffRefutation(claim="证伪结论" * repeats, reason="证伪原因" * repeats,
                                 evidence_ref=f"tool_result_events#{100 + index}")
               for index in range(10 if large else 0)]
    return HandoffContract(
        task_id=task_id,
        run_id=run_id or str(uuid.uuid4()),
        session_id=session_id,
        stage="waiting_input",
        goal=goal,
        acceptance=["验收" * 100, "验收二" * 100],
        hard_constraints=["约束" * 100, "约束二" * 100],
        done=done,
        undone=undone,
        refuted=refuted,
        debt=HandoffDebt(ratio=0.0, open_omissions=2,
                         recipe_hash=hashlib.sha256(b"recipe").hexdigest()),
        next_action="等待用户确认计划。",
        source_refs=["task_step:1", "tool_result_events#1"],
        created_at=CREATED_AT,
    )


def pure_checks(checks: Checks, fixtures: Path) -> None:
    from app.context import handoff as handoff_module  # noqa: PLC0415
    from app.context import recipe as recipe_module  # noqa: PLC0415
    from app.context.handoff import (  # noqa: PLC0415
        HandoffValidationError,
        handoff_hash,
        normalize_contract,
        prepare_contract,
    )

    sections = _sections()
    first = _build(sections)
    second = _build(sections)
    checks.check("recipe-hash-stable-twice",
                 first.recipe_hash == second.recipe_hash
                 and first.static_prefix_hash == second.static_prefix_hash,
                 f"hash={first.recipe_hash[:12]}")

    changed_body = _sections()
    changed_body[2] = recipe_module.build_section(
        section_id="memory.long_term", position="body", source_kind="memory",
        source_ref="memory:1", trust="workspace_data", content="用户偏好详细回答。",
    )
    body_manifest = _build(changed_body)
    checks.check("recipe-hash-changes-on-body",
                 body_manifest.recipe_hash != first.recipe_hash,
                 "body 变化 → recipe hash 变化")
    checks.check("static-prefix-stable-on-body",
                 body_manifest.static_prefix_hash == first.static_prefix_hash,
                 "head 未变 → static prefix 不变")

    changed_head = _sections()
    changed_head[0] = recipe_module.build_section(
        section_id="policy.agent", position="head", source_kind="policy",
        source_ref="agent:1", trust="policy", content="你是另一个测试助手。",
    )
    head_manifest = _build(changed_head)
    checks.check("recipe-hash-changes-on-head",
                 head_manifest.recipe_hash != first.recipe_hash,
                 "head 变化 → recipe hash 变化")
    checks.check("static-prefix-changes-on-head",
                 head_manifest.static_prefix_hash != first.static_prefix_hash,
                 "head 变化 → static prefix 变化")

    serialized = first.to_json()
    checks.check("manifest-no-body-text", BODY_SENTINEL not in serialized,
                 f"bytes={len(serialized.encode('utf-8'))}")

    many = [
        recipe_module.build_section(
            section_id=f"section.{index:04d}", position="body",
            source_kind="workspace_data", source_ref=f"ref-{index}-" + "r" * 120,
            trust="workspace_data", content="x" * 40,
        )
        for index in range(300)
    ]
    degraded = _build(many, max_bytes=32768)
    checks.check("manifest-32kb-degrade",
                 degraded.sections == [] and degraded.omitted == []
                 and any("exceeds limit" in warning for warning in degraded.warnings)
                 and degraded.size_bytes() <= 32768
                 and int(degraded.total_chars) == 300 * 40,
                 f"bytes={degraded.size_bytes()} warnings={len(degraded.warnings)}")

    complete = _contract()
    prepared = prepare_contract(complete)
    checks.check("handoff-complete-valid", prepared.task_id == 321,
                 f"bytes={prepared.size_bytes()}")

    downgraded = normalize_contract(_contract(done_without_evidence=True))
    checks.check("handoff-done-without-evidence-downgraded",
                 len(downgraded.done) == 0 and len(downgraded.undone) == 4,
                 f"done={len(downgraded.done)} undone={len(downgraded.undone)}")

    try:
        prepare_contract(_contract(large=True))
    except HandoffValidationError as exc:
        checks.check("handoff-16kb-rejected", "exceeds" in str(exc) or "16384" in str(exc),
                     type(exc).__name__)
    else:
        checks.check("handoff-16kb-rejected", False, "未拒绝超 16KB 契约")

    try:
        prepare_contract(_contract(goal="token=supersecretvalue123"))
    except HandoffValidationError as exc:
        checks.check("handoff-sensitive-rejected", True, type(exc).__name__)
    else:
        checks.check("handoff-sensitive-rejected", False, "敏感 token 未被拒绝")

    checks.check("handoff-hash-idempotent",
                 handoff_hash(complete) == handoff_hash(complete),
                 f"hash={handoff_hash(complete)[:12]}")

    fixture_cases = {row.get("case"): row for row in _load_jsonl(fixtures / "handoff_cases.jsonl")}
    valid = 0
    if fixture_cases.get("complete", {}).get("expect", {}).get("schema_valid"):
        try:
            prepare_contract(_contract())
        except HandoffValidationError:
            pass
        else:
            valid += 1
    if fixture_cases.get("missing", {}).get("expect", {}).get("schema_valid") is False:
        try:
            handoff_module.parse_contract({})
        except HandoffValidationError:
            valid += 1
    if fixture_cases.get("oversize", {}).get("expect", {}).get("schema_valid") is False:
        try:
            prepare_contract(_contract(large=True))
        except HandoffValidationError:
            valid += 1
    if fixture_cases.get("sensitive", {}).get("expect", {}).get("schema_valid") is False:
        try:
            prepare_contract(_contract(goal="api_key=abcdefgh"))
        except HandoffValidationError:
            valid += 1
    checks.check("metric-handoff_schema_valid", valid == 4,
                 f"handoff_schema_valid={valid}/4")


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


def _http_message(response: Any) -> str:
    try:
        body = response.json()
    except ValueError:
        return ""
    return str(body.get("message") or "") if isinstance(body, dict) else ""


def _write_handoff(client: Any, internal_key: str, task_id: int, user_id: int,
                   payload: dict[str, Any], run_id: str, session_id: str,
                   declared_hash: str | None = None) -> Any:
    body: dict[str, Any] = {
        "user_id": int(user_id),
        "contract_version": 1,
        "payload_json": payload,
        "run_id": run_id,
        "session_id": session_id,
    }
    if declared_hash:
        body["handoff_hash"] = declared_hash
    return client.post(
        HANDOFF_WRITE_PATH.format(task_id=task_id),
        headers={"X-Internal-Key": internal_key, "Content-Type": "application/json"},
        json=body,
    )


def live_checks(args: argparse.Namespace, checks: Checks, temp: Path,
                containers: list[str], services: list[ServiceProcess]) -> None:
    from app.context.handoff import handoff_hash, prepare_contract  # noqa: PLC0415

    reason = live_prereq_reason(args)
    if reason:
        checks.skip("live-handoff-stack", reason)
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
    mysql_name = f"verbot-recipe-mysql-{uuid.uuid4().hex[:10]}"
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
    redis_name = f"verbot-recipe-redis-{uuid.uuid4().hex[:10]}"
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
    main_user = seed_isolated_user(mysql_port, mysql_password, workspace, "recipe-gate-main")
    other_user = seed_isolated_user(mysql_port, mysql_password, workspace, "recipe-gate-other")
    task_id, run_id, session_id = create_task_run(
        mysql_port, mysql_password, user_id=main_user["user_id"],
        agent_id=main_user["agent_id"], workspace=workspace, marker="recipe-gate",
    )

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

        contract = _contract(goal="Gate 3 handoff live", task_id=task_id,
                             run_id=run_id, session_id=session_id)
        prepared = prepare_contract(contract)
        payload = prepared.to_dict()
        declared = handoff_hash(prepared)

        first = _write_handoff(client, internal_key, task_id, main_user["user_id"],
                               payload, run_id, session_id, declared)
        first_data = _http_data(first)
        checks.check("handoff-write-http-ok",
                     first.status_code == 200 and _http_code(first) == 200,
                     f"http={first.status_code} code={_http_code(first)} "
                     f"message={_http_message(first)[:80]}")
        checks.check("handoff-write-duplicate-false",
                     first_data.get("duplicate") is False,
                     f"duplicate={first_data.get('duplicate')}")
        checks.check("handoff-hash-cross-language",
                     first_data.get("handoff_hash") == declared,
                     f"java={str(first_data.get('handoff_hash'))[:12]} "
                     f"python={declared[:12]}")

        second = _write_handoff(client, internal_key, task_id, main_user["user_id"],
                                payload, run_id, session_id, declared)
        second_data = _http_data(second)
        checks.check("handoff-write-idempotent",
                     second.status_code == 200 and second_data.get("duplicate") is True
                     and second_data.get("id") == first_data.get("id"),
                     f"id={second_data.get('id')} duplicate={second_data.get('duplicate')}")

        latest = client.get(
            HANDOFF_LATEST_PATH.format(task_id=task_id),
            params={"user_id": main_user["user_id"], "run_id": run_id},
            headers={"X-Internal-Key": internal_key},
        )
        latest_data = _http_data(latest)
        checks.check("handoff-latest-http-ok",
                     latest.status_code == 200 and _http_code(latest) == 200,
                     f"http={latest.status_code}")
        checks.check("handoff-latest-payload",
                     int((latest_data.get("payload_json") or {}).get("task_id") or 0) == task_id
                     and latest_data.get("run_id") == run_id,
                     "latest 返回同一契约")

        cross_user = client.get(
            HANDOFF_LATEST_PATH.format(task_id=task_id),
            params={"user_id": other_user["user_id"]},
            headers={"X-Internal-Key": internal_key},
        )
        checks.check("handoff-latest-cross-user-404", cross_user.status_code == 404,
                     f"http={cross_user.status_code}")

        missing = client.get(
            HANDOFF_LATEST_PATH.format(task_id=999_999_999),
            params={"user_id": main_user["user_id"]},
            headers={"X-Internal-Key": internal_key},
        )
        checks.check("handoff-latest-missing-task-404", missing.status_code == 404,
                     f"http={missing.status_code}")

        oversize_payload = {"contract_version": 1, "task_id": task_id,
                            "stage": "done", "goal": "x" * 20_000}
        oversize = _write_handoff(client, internal_key, task_id, main_user["user_id"],
                                  oversize_payload, run_id, session_id)
        checks.check("handoff-oversize-400", oversize.status_code == 400,
                     f"http={oversize.status_code} code={_http_code(oversize)}")

        sensitive_payload = {"contract_version": 1, "task_id": task_id,
                             "stage": "done", "goal": "Authorization: Bearer abcdefghijklmnop"}
        sensitive = _write_handoff(client, internal_key, task_id, main_user["user_id"],
                                   sensitive_payload, run_id, session_id)
        checks.check("handoff-sensitive-400", sensitive.status_code == 400,
                     f"http={sensitive.status_code} code={_http_code(sensitive)}")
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
    temp = Path(tempfile.mkdtemp(prefix="verbot-recipe-gate-"))
    containers: list[str] = []
    services: list[ServiceProcess] = []
    try:
        fixtures = Path(args.fixtures).expanduser().resolve()
        cases = {row.get("case") for row in _load_jsonl(fixtures / "recipe_cases.jsonl")}
        checks.check("fixtures-recipe-cases",
                     cases == {"stable", "section_changed", "static_prefix_changed"},
                     f"count={len(cases)}")
        pure_checks(checks, fixtures)
        if args.mode in ("live", "auto"):
            live_checks(args, checks, temp, containers, services)
        else:
            checks.skip("live-handoff-stack", "--mode offline")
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
