#!/usr/bin/env python3
"""R1-B 工具账本水合真实 E2E 门禁（隔离 MySQL + Redis + Java + Python）。

覆盖（04 §6.2 / 02 §7.3）：

1. Java GET 分片：content_slice / next_offset / total_chars / has_more / sha256；
2. 分片循环可无损拼回原文（无重复/丢失）；
3. 越权 user / 越权 task 一律 404；
4. Python ``read_tool_result`` 成功内容一致；越权抛 404；
5. ``tool_result_read`` 注入 task/user 后成功，且含 UNTRUSTED 边界；
6. 折叠 / 滑出 / 历史压缩保留 ``tool_result_events#id``，``ledger_pointer_loss=0``；无坐标时明说不可回溯。

隔离口径同其它 Gate：一次性 MySQL/Redis（随机宿主端口）、随机 Java 端口、
随机用户/任务、随机口令；无现成 jar 时 SKIP（不自动构建）。
SKIP 不计 PASS，FAIL 退出非 0。

运行::

    py -3.14 scripts/gate_context_ledger_e2e.py --mode offline
    py -3.14 scripts/gate_context_ledger_e2e.py --mode live \\
        --jar backend-java/target/verbot-backend-0.0.1-SNAPSHOT.jar
"""

from __future__ import annotations

import argparse
import asyncio
import hashlib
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
    create_task_run,
    db_insert,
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

NAME = "context_ledger_e2e"
FIXTURES = AI_DIR / "tests" / "fixtures" / "context_eval"
JAVA_API = REPO / "contracts" / "openapi" / "java-api.yaml"
JAVA_CONTROLLER = (
    REPO / "backend-java" / "src" / "main" / "java" / "com" / "verbot"
    / "callback" / "controller" / "CallbackController.java"
)
LEDGER_MODULE = AI_DIR / "app" / "context" / "ledger.py"
LEDGER_TOOL = AI_DIR / "app" / "tools" / "ledger_tools.py"
GET_PATH = "/api/v1/callback/tasks/{task_id}/tool-results/{result_id}"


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
    parser = argparse.ArgumentParser(description="R1-B 工具账本水合真实 E2E 门禁")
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


def offline_checks(checks: Checks, fixtures: Path) -> None:
    cases = {str(row.get("case")) for row in _load_jsonl(fixtures / "ledger_cases.jsonl")}
    checks.check("fixtures-ledger-cases",
                 {"long_tool_result_fold", "evict_stub", "history_compress", "hydrate_slice"}
                 <= cases,
                 "cases=" + ",".join(sorted(cases)))
    checks.check("ledger-module-present", LEDGER_MODULE.is_file(), LEDGER_MODULE.name)
    checks.check("ledger-tool-module-present", LEDGER_TOOL.is_file(), LEDGER_TOOL.name)
    checks.check("contract-ledger-get-route", GET_PATH in _read(JAVA_API),
                 "contracts/openapi/java-api.yaml")
    checks.check("java-ledger-get-route",
                 "/tool-results/{result_id}" in _read(JAVA_CONTROLLER),
                 JAVA_CONTROLLER.name)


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


def _insert_tool_result(port: int, password: str, *, task_id: int, content: str,
                        tool: str = "file_read") -> int:
    return db_insert(
        port, password,
        "INSERT INTO tool_result_events (task_id,run_id,step_order,tool,tool_call_id,status,"
        "message,content,char_count,ledger_truncated,source_truncated,duration_ms)"
        " VALUES (%s,'',1,%s,%s,'done','gate',%s,%s,0,0,1)",
        (task_id, tool, f"call-{uuid.uuid4().hex[:12]}", content, len(content)),
    )


def _get_java(client: Any, internal_key: str, task_id: int, result_id: int,
              user_id: int, offset: int = 0, max_chars: int = 8000) -> Any:
    return client.get(
        GET_PATH.format(task_id=task_id, result_id=result_id),
        params={"user_id": user_id, "offset": offset, "max_chars": max_chars},
        headers={"X-Internal-Key": internal_key},
    )


def _java_ledger_checks(client: Any, internal_key: str, main_task: int,
                        other_task: int, other_user_id: int, user_id: int,
                        result_id: int, content: str, checks: Checks) -> None:
    first = _get_java(client, internal_key, main_task, result_id, user_id, 0, 8000)
    data = _http_data(first)
    checks.check("java-read-http-ok",
                 first.status_code == 200 and _http_code(first) == 200,
                 f"http={first.status_code} code={_http_code(first)}")
    checks.check("java-slice-0-8000",
                 data.get("content_slice") == content[:8000]
                 and int(data.get("offset", -1)) == 0
                 and int(data.get("next_offset", -1)) == 8000
                 and int(data.get("total_chars", -1)) == len(content)
                 and data.get("has_more") is True,
                 f"next={data.get('next_offset')} total={data.get('total_chars')} "
                 f"offset={data.get('offset')} has_more={data.get('has_more')}")
    checks.check("java-sha256",
                 data.get("sha256") == hashlib.sha256(content.encode("utf-8")).hexdigest(),
                 "sha256(content)")

    # 分片循环：拼回全文必须逐字一致。
    pieces: list[str] = []
    offset = 0
    while True:
        response = _get_java(client, internal_key, main_task, result_id, user_id,
                             offset, 7000)
        chunk = _http_data(response)
        pieces.append(str(chunk.get("content_slice") or ""))
        if not chunk.get("has_more"):
            break
        next_offset = chunk.get("next_offset")
        if not isinstance(next_offset, int) or next_offset <= offset:
            break
        offset = next_offset
    checks.check("java-slice-roundtrip", "".join(pieces) == content,
                 f"pieces={len(pieces)} chars={sum(len(p) for p in pieces)}")

    cross_user = _get_java(client, internal_key, main_task, result_id, other_user_id)
    checks.check("java-cross-user-404", cross_user.status_code == 404,
                 f"http={cross_user.status_code}")
    cross_task = _get_java(client, internal_key, other_task, result_id, user_id)
    checks.check("java-cross-task-404", cross_task.status_code == 404,
                 f"http={cross_task.status_code}")


def _python_ledger_checks(internal_key: str, user_id: int, other_user_id: int,
                          main_task: int, other_task: int, result_id: int,
                          content: str, checks: Checks) -> int:
    from app.context import ledger  # noqa: PLC0415 - 必须在 env 注入之后
    from app.context.compression import (  # noqa: PLC0415
        COMPRESSED_MARKER,
        CompressionConfig,
        compress_messages,
    )
    from app.core import orchestrator  # noqa: PLC0415
    from app.core.config import settings  # noqa: PLC0415
    from app.tools.base import ToolResult  # noqa: PLC0415
    from app.tools.ledger_tools import (  # noqa: PLC0415
        reset_read_budget,
        tool_result_read,
    )
    from langchain_core.messages import ToolMessage  # noqa: PLC0415

    slice_ = asyncio.run(ledger.read_tool_result(
        task_id=main_task, user_id=user_id, result_id=result_id,
        offset=0, max_chars=8000,
    ))
    checks.check("python-read-tool-result-success",
                 slice_.content == content[:8000]
                 and slice_.total_chars == len(content)
                 and slice_.next_offset == 8000,
                 f"chars={len(slice_.content)}")

    try:
        asyncio.run(ledger.read_tool_result(
            task_id=main_task, user_id=other_user_id, result_id=result_id,
        ))
    except ledger.ToolLedgerUnavailable as exc:
        checks.check("python-read-cross-user-404", exc.status_code == 404,
                     f"status={exc.status_code}")
    else:
        checks.check("python-read-cross-user-404", False, "未抛出 404")

    reset_read_budget()
    result = asyncio.run(tool_result_read(
        ledger_id=result_id, offset=4000, max_chars=2000,
        task_id=main_task, user_id=user_id, run_id="gate-run",
    ))
    payload = result.data if isinstance(result.data, dict) else {}
    checks.check("tool-result-read-untrusted",
                 result.ok and "UNTRUSTED" in str(payload.get("content", ""))
                 and content[4000:6000] in str(payload.get("content", "")),
                 f"ok={result.ok} returned={payload.get('returned_chars')}")

    missing_context = asyncio.run(tool_result_read(ledger_id=result_id))
    checks.check("tool-result-read-no-context",
                 missing_context.ok is False
                 and missing_context.error_code == "tool_result_read_no_context",
                 f"error={missing_context.error_code}")

    # ---- 折叠 / 滑出 / 压缩：坐标保留（纯函数，真实产品入口） ----
    pointer_loss = 0
    long_text = content
    folded = orchestrator._fold_tool_result(
        ToolResult(tool="file_read", ok=True, data={"content": long_text}, message="ok"),
        full_text=long_text, ledger_id=result_id,
    )
    fold_ok = f"tool_result_events#{result_id}" in folded and "tool_result_read" in folded
    pointer_loss += 0 if fold_ok else 1
    checks.check("fold-keeps-ledger-ref", fold_ok, "脚注含坐标与 tool_result_read")

    folded_without = orchestrator._fold_tool_result(
        ToolResult(tool="file_read", ok=True, data={"content": long_text}, message="ok"),
        full_text=long_text, ledger_id=None,
    )
    checks.check("fold-without-ledger-says-unretrievable",
                 f"tool_result_events#{result_id}" not in folded_without
                 and "不可回溯" in folded_without,
                 "无坐标时明确不可回溯")

    message = ToolMessage(
        content=f"tool_result_events#{result_id} 前缀\n" + long_text,
        tool_call_id=f"call-{uuid.uuid4().hex[:8]}", name="file_read",
    )
    old_limit = int(getattr(settings, "react_context_max_chars", 60000))
    old_hydration = bool(getattr(settings, "context_ledger_hydration_enabled", True))
    try:
        setattr(settings, "react_context_max_chars", 1000)
        setattr(settings, "context_ledger_hydration_enabled", True)
        debt_sink: list[dict[str, Any]] = []
        evicted = orchestrator._evict_stale_tool_messages([message], debt_sink)
    finally:
        setattr(settings, "react_context_max_chars", old_limit)
        setattr(settings, "context_ledger_hydration_enabled", old_hydration)
    evict_ok = (
        bool(evicted)
        and f"tool_result_events#{result_id}" in str(message.content)
        and "tool_result_read" in str(message.content)
        and any(item.get("ledger_ref") == result_id for item in debt_sink)
    )
    pointer_loss += 0 if evict_ok else 1
    checks.check("evict-keeps-ledger-ref", evict_ok,
                 f"evicted={evicted} sink_refs={[i.get('ledger_ref') for i in debt_sink]}")

    compression_messages = [ToolMessage(
        content=f"tool_result_events#{result_id} 历史正文\n" + long_text,
        tool_call_id=f"call-{uuid.uuid4().hex[:8]}", name="file_read",
    )]
    config = CompressionConfig(
        enabled=True, trigger_chars=8_000, target_chars=4_000, keep_recent=0,
        hydration_enabled=True,
    )
    compressed = compress_messages(compression_messages, config)
    stub = str(compression_messages[0].content)
    compress_ok = (
        compressed.applied
        and stub.startswith(COMPRESSED_MARKER)
        and f"tool_result_events#{result_id}" in stub
        and "tool_result_read" in stub
    )
    pointer_loss += 0 if compress_ok else 1
    checks.check("compress-keeps-ledger-ref", compress_ok,
                 f"applied={compressed.applied}")

    again = compress_messages(compression_messages, config)
    checks.check("compress-not-nested", again.applied is False,
                 "已压缩标记不得二次压缩")

    checks.check("metric-ledger_pointer_loss-zero", pointer_loss == 0,
                 f"ledger_pointer_loss={pointer_loss}")
    return pointer_loss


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
    mysql_name = f"verbot-ledger-mysql-{uuid.uuid4().hex[:10]}"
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
    redis_name = f"verbot-ledger-redis-{uuid.uuid4().hex[:10]}"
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
    main_user = seed_isolated_user(mysql_port, mysql_password, workspace, "ledger-gate-main")
    other_user = seed_isolated_user(mysql_port, mysql_password, workspace, "ledger-gate-other")
    main_task, run_id, session_id = create_task_run(
        mysql_port, mysql_password, user_id=main_user["user_id"],
        agent_id=main_user["agent_id"], workspace=workspace, marker="ledger-gate-main",
    )
    other_task, _, _ = create_task_run(
        mysql_port, mysql_password, user_id=main_user["user_id"],
        agent_id=main_user["agent_id"], workspace=workspace, marker="ledger-gate-second",
    )
    marker = f"LEDGER-{uuid.uuid4().hex[:8]}"
    content = (
        f"{marker}-HEAD-" + ("A" * 8000)
        + f"-{marker}-MID-" + ("B" * 8000)
        + f"-{marker}-TAIL-" + ("C" * 2000)
    )
    result_id = _insert_tool_result(mysql_port, mysql_password, task_id=main_task,
                                    content=content)
    print(f"[INFO] seeded user={main_user['user_id']} task={main_task} "
          f"run={run_id} result={result_id} chars={len(content)}", flush=True)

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
        _java_ledger_checks(client, internal_key, main_task, other_task,
                            other_user["user_id"], main_user["user_id"],
                            result_id, content, checks)
    finally:
        client.close()

    os.environ.update({
        "MYSQL_HOST": "127.0.0.1", "MYSQL_PORT": str(mysql_port),
        "MYSQL_DATABASE": "verbot", "MYSQL_USER": "root",
        "MYSQL_PASSWORD": mysql_password,
        "JAVA_API_BASE_URL": f"http://127.0.0.1:{java_port}",
        "VERBOT_INTERNAL_KEY": internal_key, "INTERNAL_KEY": "",
        "DASHSCOPE_API_KEY": "",
        "TOOL_CONTEXT_MAX_CHARS": "4000",
        "REACT_CONTEXT_MAX_CHARS": "60000",
        "TOOL_CONTEXT_FOLD_ENABLED": "true",
        "CONTEXT_LEDGER_HYDRATION_ENABLED": "true",
        "LOG_LEVEL": "INFO", "TZ": "Asia/Shanghai",
    })
    _python_ledger_checks(internal_key, main_user["user_id"], other_user["user_id"],
                          main_task, other_task, result_id, content, checks)


def main(argv: Sequence[str] | None = None) -> int:
    try:
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    except Exception:  # noqa: BLE001
        pass

    args = parse_args(argv)
    started = time.monotonic()
    checks = Checks()
    temp = Path(tempfile.mkdtemp(prefix="verbot-ledger-gate-"))
    containers: list[str] = []
    services: list[ServiceProcess] = []
    try:
        offline_checks(checks, Path(args.fixtures).expanduser().resolve())
        if args.mode in ("live", "auto"):
            run_live(args, checks, temp, containers, services)
        else:
            checks.skip("live-isolated-stack", "--mode offline")
            checks.skip("metric-ledger_pointer_loss",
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
