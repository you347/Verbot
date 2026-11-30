"""Isolated real WS reconnect + canonical catch-up E2E.

The script starts throw-away MySQL/Redis containers and real Java/FastAPI
processes on random loopback ports.  It creates one random test user, obtains
real JWTs and one-shot WS tickets, disconnects a real websockets client,
mutates the task through real Java callbacks while offline, reconnects with a
fresh ticket, and verifies HTTP catch-up.  Sanitised live snapshots/envelopes
are then replayed through the real frontend stores by
``frontend/tests/v2a6-ws-reconnect-live.spec.ts``.

No dev/prod database, demo password, model key, or persistent volume is used.
JWT/password/ticket values stay in memory and are never printed or written to
the fixture.  This is the non-browser fallback: real WS transport + Vitest
store/client orchestration, not a browser UI E2E.
"""

from __future__ import annotations

import asyncio
import base64
import copy
import json
import os
import re
import secrets
import shutil
import socket
import subprocess
import sys
import tempfile
import threading
import time
import uuid
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any

import bcrypt
import httpx
import pymysql
import websockets

REPO = Path(__file__).resolve().parents[1]
AI_DIR = REPO / "ai-python"
JAVA_DIR = REPO / "backend-java"
FRONTEND_DIR = REPO / "frontend"
DB_NAME = f"verbot_ws_{uuid.uuid4().hex[:10]}_test"
DUPLICATE_OBJECT_CODES = {"1050", "1060", "1061", "1062", "1091", "1826", "3822"}


class GateFailure(RuntimeError):
    pass


class _OriginHandler(BaseHTTPRequestHandler):
    """为浏览器探针提供一个真实的 http origin（WS Origin 校验不绕过）。"""

    def do_GET(self) -> None:  # noqa: N802 - BaseHTTPRequestHandler 约定
        body = b"<!doctype html><html><body>ws-origin</body></html>"
        self.send_response(200)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, *_args: Any) -> None:
        return


async def browser_ws_probe(origin: str, ws_uri: str, tickets: list[str]) -> list[str]:
    """系统 Edge（Playwright）原生 WebSocket 握手；每个 ticket 只连一次。"""
    from playwright.async_api import async_playwright  # noqa: PLC0415

    results: list[str] = []
    async with async_playwright() as playwright:
        browser = await playwright.chromium.launch(channel="msedge", headless=True)
        try:
            page = await browser.new_page()
            await page.goto(origin + "/", wait_until="domcontentloaded")
            script = """([uri, ticket]) => new Promise((resolve) => {
                const ws = new WebSocket(uri + ticket);
                const timer = setTimeout(() => {
                    try { ws.close(); } catch (e) {}
                    resolve("timeout");
                }, 8000);
                ws.onopen = () => {
                    clearTimeout(timer);
                    try { ws.close(); } catch (e) {}
                    resolve("open");
                };
                ws.onerror = () => { clearTimeout(timer); resolve("error"); };
            })"""
            for ticket in tickets:
                results.append(str(await page.evaluate(script, [ws_uri, ticket])))
        finally:
            await browser.close()
    return results


def free_port() -> int:
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        return int(sock.getsockname()[1])


def sanitise(value: str, secrets_to_hide: list[str]) -> str:
    for secret in secrets_to_hide:
        if secret:
            value = value.replace(secret, "***")
    return value


def mysql_file(
    container: str,
    password: str,
    database: str,
    sql: str,
    *,
    force: bool = False,
) -> str:
    env = os.environ.copy()
    env["MYSQL_PWD"] = password
    command = [
        "docker", "exec", "-i", "-e", "MYSQL_PWD", container,
        "mysql", "-uroot", "--default-character-set=utf8mb4",
        "--skip-column-names", "--batch",
    ]
    if force:
        command.append("--force")
    command.append(database)
    result = subprocess.run(
        command, input=sql, capture_output=True, text=True, encoding="utf-8",
        errors="replace", env=env, timeout=180,
    )
    output = f"{result.stdout}\n{result.stderr}"
    if result.returncode != 0 and not force:
        raise GateFailure(f"mysql exit={result.returncode}: {output[-500:]}")
    return output


def rewrite_test_database(sql: str) -> str:
    sql = re.sub(
        r"(?im)^(\s*CREATE\s+DATABASE\s+IF\s+NOT\s+EXISTS\s+)`?verbot`?",
        rf"\1`{DB_NAME}`", sql,
    )
    sql = re.sub(
        r"(?im)^(\s*USE\s+)`?verbot`?\s*;",
        rf"\1`{DB_NAME}`;", sql,
    )
    used = re.findall(r"(?im)^\s*USE\s+([^;\s]+)\s*;", sql)
    if any(name.strip("`") != DB_NAME for name in used):
        raise GateFailure("SQL contains a USE outside the isolated test database")
    if re.search(r"(?im)^\s*DROP\s+DATABASE\b", sql):
        raise GateFailure("SQL contains DROP DATABASE")
    return sql


def initialise_database(container: str, password: str, port: int) -> None:
    schema = rewrite_test_database((REPO / "database/schema.sql").read_text(encoding="utf-8"))
    output = mysql_file(container, password, DB_NAME, schema)
    if re.search(r"ERROR\s+\d+", output):
        raise GateFailure("schema.sql failed in the isolated database")

    # schema.sql is cumulative but not every latest additive column is folded
    # into it.  Apply the same non-rollback migration set as test-db-init.ps1;
    # duplicate-object errors are expected where schema.sql is already current.
    for path in sorted((REPO / "database/migrations").glob("*.sql")):
        if path.name.endswith("_rollback.sql"):
            continue
        sql = rewrite_test_database(path.read_text(encoding="utf-8"))
        output = mysql_file(container, password, DB_NAME, sql, force=True)
        codes = re.findall(r"ERROR\s+(\d+)", output)
        fatal = [code for code in codes if code not in DUPLICATE_OBJECT_CODES]
        if fatal:
            raise GateFailure(f"migration {path.name} failed: mysql_codes={','.join(fatal)}")

    # Prove the Java connection target is the isolated schema, not dev `verbot`.
    deadline = time.monotonic() + 10
    while True:
        try:
            connection = pymysql.connect(
                host="127.0.0.1", port=port, user="root", password=password,
                database=DB_NAME, connect_timeout=2, charset="utf8mb4",
            )
            break
        except pymysql.MySQLError:
            if time.monotonic() >= deadline:
                raise
            time.sleep(0.2)
    with connection:
        with connection.cursor() as cursor:
            cursor.execute("SELECT DATABASE()")
            if cursor.fetchone()[0] != DB_NAME:
                raise GateFailure("isolated database guard failed")


def seed_test_user(port: int, password: str, workspace: Path) -> tuple[int, int, int, str, str, str, str]:
    username = f"ws_e2e_{uuid.uuid4().hex[:12]}"
    plain_password = secrets.token_urlsafe(24)
    password_hash = bcrypt.hashpw(plain_password.encode(), bcrypt.gensalt(rounds=10)).decode()
    phone = "199" + f"{secrets.randbelow(100_000_000):08d}"
    session_id = f"ws-e2e-{uuid.uuid4().hex[:16]}"
    run_id = str(uuid.uuid4())

    connection = pymysql.connect(
        host="127.0.0.1", port=port, user="root", password=password,
        database=DB_NAME, autocommit=True, charset="utf8mb4",
    )
    try:
        with connection.cursor() as cursor:
            cursor.execute(
                "INSERT INTO users (username,password_hash,phone,phone_code,phone_verified_at,status,is_deleted) "
                "VALUES (%s,%s,%s,'+86',NOW(),1,0)",
                (username, password_hash, phone),
            )
            user_id = int(cursor.lastrowid)
            cursor.execute(
                "INSERT INTO api_keys (user_id,provider,alias,encrypted_key,key_mask,model_name,is_active) "
                "VALUES (%s,'bailian','ws-e2e-only','not-a-real-model-key','sk-***e2e','e2e-no-model',1)",
                (user_id,),
            )
            api_key_id = int(cursor.lastrowid)
            cursor.execute(
                "INSERT INTO agent_configs (user_id,name,role_description,system_prompt,api_key_id,max_turns,"
                "memory_enabled,temperature,workspace_path,status,is_deleted) "
                "VALUES (%s,%s,'isolated reconnect test','no model calls',%s,1,0,0.50,%s,'idle',0)",
                (user_id, "WS-E2E-Agent", api_key_id, str(workspace)),
            )
            agent_id = int(cursor.lastrowid)
            cursor.execute(
                "INSERT INTO tasks (session_id,user_id,agent_id,title,input_text,input_type,command_mode,"
                "workspace_path,status,current_run_id,is_deleted) "
                "VALUES (%s,%s,%s,%s,'isolated reconnect task','text','goal',%s,'executing',%s,0)",
                (session_id, user_id, agent_id, "WS reconnect E2E", str(workspace), run_id),
            )
            task_id = int(cursor.lastrowid)
            cursor.execute(
                "INSERT INTO task_runs (run_id,task_id,attempt_no,state,started_at,heartbeat_at) "
                "VALUES (%s,%s,1,'running',NOW(),NOW())",
                (run_id, task_id),
            )
            cursor.execute(
                "INSERT INTO sessions (session_id,user_id,agent_id,workspace_path,title,status,last_task_id,"
                "task_count,message_count,is_deleted) VALUES (%s,%s,%s,%s,%s,'active',%s,1,0,0)",
                (session_id, user_id, agent_id, str(workspace), "WS reconnect E2E", task_id),
            )
            cursor.execute(
                "INSERT INTO user_settings (user_id) VALUES (%s)", (user_id,),
            )
    finally:
        connection.close()
    return user_id, agent_id, task_id, session_id, plain_password, username, run_id


async def wait_http(url: str, timeout: float = 120) -> None:
    deadline = time.monotonic() + timeout
    async with httpx.AsyncClient(trust_env=False, timeout=2) as client:
        while time.monotonic() < deadline:
            try:
                response = await client.get(url)
                if response.status_code < 500:
                    return
            except httpx.HTTPError:
                pass
            await asyncio.sleep(0.25)
    raise GateFailure(f"service readiness timeout: {url}")


async def wait_manager_offline(manager: Any, user_id: int, timeout: float = 5) -> bool:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if not manager.is_user_online(user_id):
            return True
        await asyncio.sleep(0.05)
    return False


async def api_data(
    client: httpx.AsyncClient,
    method: str,
    path: str,
    *,
    token: str | None = None,
    internal_key: str | None = None,
    origin: str | None = None,
    body: Any = None,
    expected: int = 200,
) -> Any:
    headers: dict[str, str] = {}
    if token:
        headers["Authorization"] = f"Bearer {token}"
    if internal_key:
        headers["X-Internal-Key"] = internal_key
    if origin:
        headers["Origin"] = origin
    response = await client.request(method, path, headers=headers, json=body)
    if response.status_code != expected:
        raise GateFailure(f"{method} {path}: http={response.status_code}, expected={expected}")
    payload = response.json()
    if expected != 200:
        return payload
    if payload.get("code") != 200:
        raise GateFailure(f"{method} {path}: business_code={payload.get('code')}")
    return payload.get("data")


def ticket_claims(ticket: str) -> dict[str, Any]:
    segment = ticket.split(".")[1]
    segment += "=" * (-len(segment) % 4)
    return json.loads(base64.urlsafe_b64decode(segment.encode()))


async def recv_json(ws: Any, timeout: float = 5) -> dict[str, Any]:
    return json.loads(await asyncio.wait_for(ws.recv(), timeout))


def event_envelope(event: dict[str, Any], *, seq: int | None = None) -> dict[str, Any]:
    return {
        "type": event["type"],
        "timestamp": event.get("occurred_at") or "2026-11-29T00:00:00.000Z",
        "data": event.get("payload") or {},
        "event_id": event.get("event_id"),
        "seq": event["seq"] if seq is None else seq,
        "stream_id": event.get("stream_id"),
        "run_id": event.get("run_id"),
        "task_id": event.get("task_id"),
    }


async def run_gate(workdir: Path, hide: list[str]) -> int:
    passed: list[str] = []
    failed: list[str] = []

    def check(name: str, condition: bool, detail: str = "") -> None:
        (passed if condition else failed).append(name)
        print(f"[{'PASS' if condition else 'FAIL'}] {name}" + (f" {detail}" if detail else ""), flush=True)

    mysql_port, redis_port, java_port, python_port, origin_port = [free_port() for _ in range(5)]
    origin = f"http://127.0.0.1:{origin_port}"
    origin_server = ThreadingHTTPServer(("127.0.0.1", origin_port), _OriginHandler)
    threading.Thread(target=origin_server.serve_forever, daemon=True).start()
    mysql_password = secrets.token_urlsafe(24)
    redis_password = secrets.token_urlsafe(24)
    jwt_secret = secrets.token_urlsafe(40)
    internal_key = secrets.token_urlsafe(32)
    hide.extend([mysql_password, redis_password, jwt_secret, internal_key])
    mysql_container = f"verbot-ws-e2e-mysql-{uuid.uuid4().hex[:8]}"
    redis_container = f"verbot-ws-e2e-redis-{uuid.uuid4().hex[:8]}"
    java_process: subprocess.Popen[str] | None = None
    python_task: asyncio.Task[None] | None = None
    uvicorn_server: Any = None
    java_log = workdir / "java.log"
    fixture_path = workdir / "ws-reconnect-fixture.json"

    print(
        f"[ISOLATED] mysql=127.0.0.1:{mysql_port} redis=127.0.0.1:{redis_port} "
        f"java=127.0.0.1:{java_port} python=127.0.0.1:{python_port} origin={origin} db={DB_NAME}",
        flush=True,
    )

    try:
        maven = shutil.which("mvn.cmd") or shutil.which("mvn")
        if not maven:
            raise GateFailure("Maven executable not found")
        print("[RUN] mvn -q -DskipTests package", flush=True)
        build = subprocess.run(
            [maven, "-q", "-DskipTests", "package"], cwd=JAVA_DIR,
            capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=300,
        )
        if build.returncode != 0:
            raise GateFailure(f"maven build exit={build.returncode}: {sanitise((build.stdout + build.stderr)[-800:], hide)}")
        jars = sorted(JAVA_DIR.glob("target/verbot-backend-*.jar"))
        jars = [path for path in jars if not path.name.endswith(".original")]
        if not jars:
            raise GateFailure("backend jar not produced")
        check("backend-build", True, jars[-1].name)

        container_env = os.environ.copy()
        container_env["MYSQL_ROOT_PASSWORD"] = mysql_password
        container_env["REDIS_PASSWORD"] = redis_password
        for command in (
            [
                "docker", "run", "--rm", "-d", "--name", mysql_container,
                "--env", "MYSQL_ROOT_PASSWORD", "--env", f"MYSQL_DATABASE={DB_NAME}",
                "-p", f"127.0.0.1:{mysql_port}:3306", "mysql:8.0",
                "--character-set-server=utf8mb4", "--collation-server=utf8mb4_unicode_ci",
                "--default-authentication-plugin=mysql_native_password",
            ],
            [
                "docker", "run", "--rm", "-d", "--name", redis_container,
                "--env", "REDIS_PASSWORD", "-p", f"127.0.0.1:{redis_port}:6379",
                "redis/redis-stack:latest", "sh", "-c",
                "exec redis-stack-server --requirepass \"$REDIS_PASSWORD\" --protected-mode yes",
            ],
        ):
            result = subprocess.run(command, capture_output=True, text=True, timeout=60, env=container_env)
            if result.returncode != 0:
                raise GateFailure(f"docker run exit={result.returncode}: {sanitise(result.stderr[-500:], hide)}")

        deadline = time.monotonic() + 120
        while True:
            try:
                probe = pymysql.connect(
                    host="127.0.0.1", port=mysql_port, user="root", password=mysql_password,
                    connect_timeout=1, charset="utf8mb4",
                )
                probe.close()
                break
            except pymysql.MySQLError:
                if time.monotonic() >= deadline:
                    raise GateFailure("isolated MySQL readiness timeout")
                time.sleep(0.3)
        check("isolated-mysql", True)
        initialise_database(mysql_container, mysql_password, mysql_port)
        check("isolated-schema-migrations", True)

        workspace = workdir / "workspace"
        workspace.mkdir()
        user_id, agent_id, task_id, session_id, plain_password, username, run_id = seed_test_user(
            mysql_port, mysql_password, workspace,
        )
        hide.append(plain_password)
        check("isolated-test-user", True, f"user_id={user_id} task_id={task_id}")

        java_env = os.environ.copy()
        java_env.update({
            "SPRING_PROFILES_ACTIVE": "dev",
            "SERVER_PORT": str(java_port),
            "SPRING_DATASOURCE_URL": (
                f"jdbc:mysql://127.0.0.1:{mysql_port}/{DB_NAME}?useUnicode=true&characterEncoding=UTF-8"
                "&useSSL=false&allowPublicKeyRetrieval=true&serverTimezone=Asia/Shanghai"
            ),
            "MYSQL_USERNAME": "root",
            "MYSQL_PASSWORD": mysql_password,
            "REDIS_HOST": "127.0.0.1",
            "REDIS_PORT": str(redis_port),
            "REDIS_PASSWORD": redis_password,
            "REDIS_DATABASE": "0",
            "JWT_SECRET": jwt_secret,
            "VERBOT_INTERNAL_KEY": internal_key,
            "PYTHON_BASE_URL": f"http://127.0.0.1:{python_port}",
            "VERBOT_CORS_ALLOWED_ORIGINS": origin,
            "VERBOT_FILE_UPLOAD_DIR": str(workdir / "uploads"),
            "VERBOT_WORKSPACE_ALLOWED_ROOTS": str(workdir),
            "VERBOT_TASK_WATCHDOG_ENABLED": "false",
            "VERBOT_TASK_DISPATCH_SCANNER_ENABLED": "false",
            "VERBOT_HARNESS_OUTPUT_CLEANUP_ENABLED": "false",
        })
        with java_log.open("w", encoding="utf-8") as log_stream:
            java_process = subprocess.Popen(
                ["java", "-jar", str(jars[-1]), "--logging.level.root=WARN"],
                cwd=JAVA_DIR, env=java_env, stdout=log_stream, stderr=subprocess.STDOUT,
            )
        await wait_http(f"http://127.0.0.1:{java_port}/api/v1/auth/check-phone?phone=19900000000")
        check("real-java-ready", True, f"port={java_port}")

        # Environment must be set before importing the real FastAPI application.
        os.environ.update({
            "SERVICE_HOST": "127.0.0.1",
            "SERVICE_PORT": str(python_port),
            "JAVA_API_BASE_URL": f"http://127.0.0.1:{java_port}",
            "MYSQL_HOST": "127.0.0.1",
            "MYSQL_PORT": str(mysql_port),
            "MYSQL_DATABASE": DB_NAME,
            "MYSQL_USER": "root",
            "MYSQL_PASSWORD": mysql_password,
            "REDIS_HOST": "127.0.0.1",
            "REDIS_PORT": str(redis_port),
            "REDIS_PASSWORD": redis_password,
            "REDIS_DB": "0",
            "JWT_SECRET": jwt_secret,
            "VERBOT_INTERNAL_KEY": internal_key,
            "WS_ALLOWED_ORIGINS": origin,
            "WS_ALLOW_JWT_QUERY": "false",
            "WS_ALLOW_MISSING_ORIGIN": "false",
            "PROACTIVE_ENABLED": "false",
            "AUTONOMY_ENABLED": "false",
            "HARNESS_JOBS_ENABLED": "false",
            "EFFECTS_DB_PATH": str(workdir / "effects.sqlite"),
            "CHROMA_PERSIST_DIR": str(workdir / "chroma"),
        })
        sys.path.insert(0, str(AI_DIR))
        import uvicorn  # noqa: PLC0415
        from app.main import app as fastapi_app  # noqa: PLC0415
        from app.routers.ws import get_connection_manager  # noqa: PLC0415

        uvicorn_server = uvicorn.Server(uvicorn.Config(
            fastapi_app, host="127.0.0.1", port=python_port, log_level="warning",
            access_log=False, ws_ping_interval=30, ws_ping_timeout=30,
        ))
        python_task = asyncio.create_task(uvicorn_server.serve())
        await wait_http(f"http://127.0.0.1:{python_port}/health")
        manager = get_connection_manager()
        check("real-fastapi-ws-ready", True, f"port={python_port}")

        java_base = f"http://127.0.0.1:{java_port}"
        async with httpx.AsyncClient(base_url=java_base, trust_env=False, timeout=20) as client:
            unauthenticated = await api_data(
                client, "POST", "/api/v1/ws-ticket", origin=origin, expected=401,
            )
            check("ticket-owner-only", unauthenticated.get("code") == 40101,
                  f"http=401 code={unauthenticated.get('code')}")

            login = await api_data(client, "POST", "/api/v1/auth/login", body={
                "method": "password", "username": username, "password": plain_password,
            })
            token = str(login["token"])
            hide.append(token)
            check("test-user-real-login", bool(token) and int(login["user_id"]) == user_id)

            # Real Java callbacks create the initial canonical stream and task step.
            await api_data(client, "POST", "/api/v1/callback/conversations", internal_key=internal_key, body={
                "request_id": str(uuid.uuid4()), "user_id": user_id, "agent_id": agent_id,
                "task_id": task_id, "session_id": session_id, "role": "user",
                "content": "isolated reconnect user message",
            })
            await api_data(client, "POST", f"/api/v1/callback/tasks/{task_id}/steps", internal_key=internal_key, body={
                "request_id": str(uuid.uuid4()), "run_id": run_id,
                "step_order": 1, "description": "initial step", "step_type": "action",
                "tool_used": "file_read", "status": "executing",
            })

            async def snapshot() -> dict[str, Any]:
                return {
                    "task": await api_data(client, "GET", f"/api/v1/tasks/{task_id}", token=token),
                    "events": await api_data(client, "GET", f"/api/v1/tasks/{task_id}/events", token=token),
                    "messages": await api_data(client, "GET", f"/api/v1/sessions/{session_id}/messages", token=token),
                    "tasks": await api_data(
                        client, "GET", f"/api/v1/tasks?session_id={session_id}&page=1&size=100", token=token,
                    ),
                }

            initial = await snapshot()
            check("initial-canonical-snapshot", len(initial["events"]["events"]) >= 2)

            ticket1 = str((await api_data(
                client, "POST", "/api/v1/ws-ticket", token=token, origin=origin,
            ))["ticket"])
            hide.append(ticket1)
            claims1 = ticket_claims(ticket1)
            check("ws-ticket-claims", (
                claims1.get("scope") == "ws" and int(claims1.get("user_id", 0)) == user_id
                and bool(claims1.get("jti")) and 0 < int(claims1["exp"]) - int(claims1["iat"]) <= 60
            ), f"expires_in<=60 user_id={user_id}")

            ws_uri = f"ws://127.0.0.1:{python_port}/ws/agent_status?ticket="
            live1 = {
                "type": "agent_status", "timestamp": "2026-11-29T00:00:00.000Z",
                "data": {"agent_id": agent_id, "agent_name": "WS-E2E-Agent", "status": "running",
                         "task_id": task_id, "message": "live before disconnect"},
                "event_id": f"evt-{uuid.uuid4().hex[:32]}", "seq": 1,
                "stream_id": f"user:{user_id}", "task_id": task_id,
            }
            async with websockets.connect(ws_uri + ticket1, origin=origin, open_timeout=5) as ws:
                sent = await manager.send_to_user(user_id, live1)
                received = await recv_json(ws)
                check("real-ws-connect-live-event", sent == 1 and received.get("event_id") == live1["event_id"])
                await ws.close()
            check("active-client-disconnect", await wait_manager_offline(manager, user_id))

            try:
                async with websockets.connect(ws_uri + ticket1, origin=origin, open_timeout=5) as ws:
                    await ws.recv()
                check("old-ticket-replay-rejected", False)
            except Exception as exc:  # noqa: BLE001 - inspect status without printing URI/ticket
                response = getattr(exc, "response", None)
                status = (
                    getattr(response, "status_code", None)
                    or getattr(exc, "status_code", None)
                    or getattr(exc, "code", None)
                )
                check("old-ticket-replay-rejected", status == 1008,
                      f"type={type(exc).__name__} actual={status} contract_close=1008")

            # All authoritative changes happen while the real WS client is offline.
            await api_data(client, "POST", f"/api/v1/callback/tasks/{task_id}/steps", internal_key=internal_key, body={
                "request_id": str(uuid.uuid4()), "run_id": run_id,
                "step_order": 2, "description": "offline step", "step_type": "action",
                "tool_used": "file_read", "status": "done", "duration_ms": 17,
                "output_result": "offline step completed",
            })
            await api_data(client, "PUT", f"/api/v1/callback/tasks/{task_id}/status", internal_key=internal_key, body={
                "request_id": str(uuid.uuid4()), "run_id": run_id, "status": "done",
                "result_summary": "reconnect catch-up complete",
            })
            await api_data(client, "POST", "/api/v1/callback/conversations", internal_key=internal_key, body={
                "request_id": str(uuid.uuid4()), "user_id": user_id, "agent_id": agent_id,
                "task_id": task_id, "session_id": session_id, "role": "assistant",
                "content": "authoritative offline assistant message",
            })
            check("offline-canonical-task-writes", True)

            ticket2 = str((await api_data(
                client, "POST", "/api/v1/ws-ticket", token=token, origin=origin,
            ))["ticket"])
            hide.append(ticket2)
            claims2 = ticket_claims(ticket2)
            check("fresh-ticket-on-reconnect", ticket2 != ticket1 and claims2.get("jti") != claims1.get("jti"))

            live2 = {
                "type": "agent_status", "timestamp": "2026-11-29T00:00:01.000Z",
                "data": {"agent_id": agent_id, "agent_name": "WS-E2E-Agent", "status": "done",
                         "task_id": task_id, "message": "live after reconnect"},
                "event_id": f"evt-{uuid.uuid4().hex[:32]}", "seq": 2,
                "stream_id": f"user:{user_id}", "task_id": task_id,
            }
            async with websockets.connect(ws_uri + ticket2, origin=origin, open_timeout=5) as ws:
                sent = await manager.send_to_user(user_id, live2)
                received = await recv_json(ws)
                check("real-ws-reconnect-live-event", sent == 1 and received.get("event_id") == live2["event_id"])

                recovered = await snapshot()
                recovered_events = recovered["events"]["events"]
                seqs = [int(event["seq"]) for event in recovered_events]
                check("canonical-event-catch-up", (
                    recovered["task"]["status"] == "done"
                    and len(recovered_events) >= 6
                    and seqs == list(range(1, len(recovered_events) + 1))
                    and any(event["type"] == "message_assistant_committed" for event in recovered_events)
                ), f"events={len(recovered_events)} seq=1..{len(recovered_events)}")
                check("task-detail-catch-up", (
                    recovered["task"]["status"] == "done"
                    and len(recovered["task"]["steps"]) == 2
                    and all(step["status"] == "done" for step in recovered["task"]["steps"])
                ), "status=done steps=2/done")
                check("session-message-catch-up", (
                    any(message["role"] == "assistant" for message in recovered["messages"]["items"])
                ), f"messages={len(recovered['messages']['items'])}")

                # Persist seq N+1/N+2, but push only N+2 (twice) plus a same-seq
                # different-id clone.  The frontend must fill N+1 by HTTP recovery.
                gap_items = [
                    {
                        "event_id": f"evt-{uuid.uuid4().hex[:32]}", "event_type": "message_ws_only",
                        "schema_version": 1, "task_id": task_id, "run_id": run_id, "actor": "python",
                        "payload": {"message_kind": "assistant", "content_chars": 7,
                                    "content_sha256": secrets.token_hex(32)},
                    },
                    {
                        "event_id": f"evt-{uuid.uuid4().hex[:32]}", "event_type": "cost_summarized",
                        "schema_version": 1, "task_id": task_id, "run_id": run_id, "actor": "python",
                        "payload": {"input_tokens": 3, "output_tokens": 5, "llm_calls": 1,
                                    "is_estimated": False},
                    },
                ]
                gap_result = await api_data(
                    client, "POST", "/api/v1/callback/events", internal_key=internal_key,
                    body={"mode": "best_effort", "events": gap_items},
                )
                check("gap-events-persisted", gap_result.get("rejected") == 0 and gap_result.get("accepted") == 2)
                final_events = (await api_data(
                    client, "GET", f"/api/v1/tasks/{task_id}/events", token=token,
                ))["events"]
                by_type = {event["type"]: event for event in final_events}
                duplicate_event = next(
                    event for event in recovered_events if event["type"] == "message_assistant_committed"
                )
                gap_event = by_type["cost_summarized"]
                replay_envelope = event_envelope(duplicate_event)
                duplicate_envelope = event_envelope(duplicate_event, seq=99)
                gap_envelope = event_envelope(gap_event)
                seq_duplicate_envelope = copy.deepcopy(gap_envelope)
                seq_duplicate_envelope["event_id"] = f"evt-{uuid.uuid4().hex[:32]}"

                for envelope in (replay_envelope, duplicate_envelope, gap_envelope, gap_envelope, seq_duplicate_envelope):
                    sent = await manager.send_to_user(user_id, envelope)
                    if sent != 1:
                        raise GateFailure("real WS fan-out failed during dedupe/gap scenario")
                transport_events = [await recv_json(ws) for _ in range(5)]
                check("real-ws-dedupe-gap-frames", (
                    [event.get("event_id") for event in transport_events] == [
                        replay_envelope["event_id"], duplicate_envelope["event_id"],
                        gap_envelope["event_id"], gap_envelope["event_id"],
                        seq_duplicate_envelope["event_id"],
                    ]
                ), "received=5 including event_id replay + seq gap + same-seq clone")
                await ws.close()

            # ---- 真浏览器（系统 Edge）原生 WS 握手 + 新 ticket 重连 ----
            browser_tickets = []
            for _ in range(2):
                ticket = str((await api_data(
                    client, "POST", "/api/v1/ws-ticket", token=token, origin=origin,
                ))["ticket"])
                hide.append(ticket)
                browser_tickets.append(ticket)
            try:
                browser_results = await browser_ws_probe(origin, ws_uri, browser_tickets)
                check("browser-ws-connect", browser_results[0] == "open", browser_results[0])
                check("browser-ws-reconnect", browser_results[1] == "open", browser_results[1])
            except Exception as exc:  # noqa: BLE001 - Playwright/Edge 不可用时如实失败
                check("browser-ws-runner", False, f"{type(exc).__name__}: {str(exc)[:160]}")

            fixture = {
                "task_id": task_id,
                "session_id": session_id,
                "initial": initial,
                "recovered": recovered,
                "gap_events": final_events[len(recovered_events):],
                "envelopes": {
                    "replay": replay_envelope,
                    "duplicate": duplicate_envelope,
                    "gap": gap_envelope,
                    "seq_duplicate": seq_duplicate_envelope,
                },
                "expected_seqs": [int(event["seq"]) for event in final_events],
            }
            fixture_path.write_text(json.dumps(fixture, ensure_ascii=False), encoding="utf-8")
            check("frontend-fixture-sanitised", all(secret not in fixture_path.read_text(encoding="utf-8") for secret in hide))

        print("[RUN] npm run test:run -- tests/v2a6-ws-reconnect-live.spec.ts", flush=True)
        frontend_env = os.environ.copy()
        frontend_env["VERBOT_WS_RECONNECT_FIXTURE"] = str(fixture_path)
        npm = shutil.which("npm.cmd") or shutil.which("npm")
        if not npm:
            raise GateFailure("npm executable not found")
        frontend = subprocess.run(
            [npm, "run", "test:run", "--", "tests/v2a6-ws-reconnect-live.spec.ts"],
            cwd=FRONTEND_DIR, env=frontend_env, capture_output=True, text=True,
            encoding="utf-8", errors="replace", timeout=180,
        )
        print(frontend.stdout, end="", flush=True)
        if frontend.stderr:
            print(frontend.stderr, end="", flush=True)
        check("frontend-store-recovery", frontend.returncode == 0, f"exit={frontend.returncode}")

    except Exception as exc:  # noqa: BLE001 - gate reports sanitized type/message
        message = sanitise(str(exc), hide)
        check("e2e-execution", False, f"{type(exc).__name__}: {message[:500]}")
        if java_log.exists():
            tail = sanitise(java_log.read_text(encoding="utf-8", errors="replace")[-1500:], hide)
            print("[SERVICE-LOG-TAIL]", flush=True)
            print(tail, flush=True)
    finally:
        origin_server.shutdown()
        origin_server.server_close()
        if uvicorn_server is not None:
            uvicorn_server.should_exit = True
        if python_task is not None:
            try:
                await asyncio.wait_for(python_task, timeout=10)
            except (asyncio.TimeoutError, asyncio.CancelledError):
                python_task.cancel()
                await asyncio.gather(python_task, return_exceptions=True)
        if java_process is not None and java_process.poll() is None:
            java_process.terminate()
            try:
                java_process.wait(timeout=10)
            except subprocess.TimeoutExpired:
                java_process.kill()
                java_process.wait(timeout=5)
        for container in (redis_container, mysql_container):
            subprocess.run(
                ["docker", "rm", "-f", container], capture_output=True, text=True, timeout=30,
            )

    print(f"\nWS RECONNECT RESULT PASS={len(passed)} FAIL={len(failed)}", flush=True)
    print(
        "[BOUNDARY] browser=edge-ws-probe (Playwright msedge, 2 fresh tickets); "
        "real_ws=websockets client against real FastAPI; "
        "frontend=Vitest real stores/client orchestration over captured live API snapshots.",
        flush=True,
    )
    return 0 if not failed else 1


def main() -> int:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    if hasattr(sys.stderr, "reconfigure"):
        sys.stderr.reconfigure(encoding="utf-8", errors="replace")
    hide: list[str] = []
    with tempfile.TemporaryDirectory(prefix="verbot-ws-reconnect-e2e-") as directory:
        try:
            return asyncio.run(run_gate(Path(directory), hide))
        except Exception as exc:  # noqa: BLE001
            print(f"[FAIL] setup {type(exc).__name__}: {sanitise(str(exc), hide)[:500]}", flush=True)
            return 1


if __name__ == "__main__":
    raise SystemExit(main())
