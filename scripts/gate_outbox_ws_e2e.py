#!/usr/bin/env python3
"""Proactive outbox → Python dispatcher → 在线 WS 的真实 E2E（完全隔离）。

范围
----
1. 一次性 MySQL / Redis / Java / Python（uvicorn），全部随机端口。
2. 打开 ``PROACTIVE_USE_OUTBOX=true`` + ``AUTONOMY_ENABLED=true``，让 Python
   lifespan 启动真实 ``OutboxDispatcher``；Java 打开 autonomy outbox 内部端点。
3. 先建立真实 WS 连接，再向 Java ``agent_outbox`` 入队：
   - ``ws`` / ``tauri``：必须通过 WS 收到通知，Java 行变 ``sent``；
   - ``inbox``：无外部传输，Java 行变 ``sent``；
   - 未知渠道：永久失败转 ``dead``，不阻塞其它渠道。
4. DayMind 不在本门禁内伪造：没有真实 DayMind 服务时明确输出 ``daymind=not-run``。

运行::

    py -3.14 -u scripts/gate_outbox_ws_e2e.py
    py -3.14 -u scripts/gate_outbox_ws_e2e.py --skip-build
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
from typing import Any

import httpx
import websockets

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
    db_execute,
    db_insert,
    db_query,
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

MARK = f"OUTBOX-WS-{uuid.uuid4().hex[:10]}"
ORIGIN = "http://localhost:5175"
PYTHON_DIR = REPO / "ai-python"


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Outbox→WS 完全隔离 E2E")
    parser.add_argument("--jar", help="使用指定 Java jar（默认现场 mvn package）")
    parser.add_argument("--skip-build", action="store_true", help="复用最新 target/*.jar")
    parser.add_argument("--ready-timeout", type=float, default=180.0)
    return parser.parse_args(argv)


def _check(results: list[tuple[str, bool, str]], name: str, ok: bool,
           detail: str = "") -> bool:
    results.append((name, bool(ok), detail))
    print(f"[{'PASS' if ok else 'FAIL'}] {name} {detail}".rstrip(), flush=True)
    return bool(ok)


def _start_python(port: int, env: dict[str, str], temp: Path,
                  secrets_to_hide: list[str]) -> ServiceProcess:
    process = ServiceProcess(
        "python",
        [sys.executable, "-m", "uvicorn", "app.main:app",
         "--host", "127.0.0.1", "--port", str(port), "--log-level", "warning"],
        env=safe_child_env(env), cwd=temp,
        log_path=temp / "python.log", secrets_to_hide=secrets_to_hide,
    )
    process.start()
    return process


async def _enqueue(base_url: str, internal_key: str, *, user_id: int, channel: str,
                   title: str, body: str = "") -> tuple[int, dict[str, Any]]:
    payload = {
        "user_id": int(user_id),
        "channel": channel,
        "title": title,
        "body": body,
        "dedupe_key": secrets.token_hex(32),
        "priority": "normal",
        # 固定为过去时间，避免测试机时区差异导致 dispatcher 判 not_due
        "next_attempt_at": "1970-01-01T00:00:00",
    }
    async with httpx.AsyncClient(base_url=base_url, timeout=20, trust_env=False) as client:
        response = await client.post(
            "/api/v1/internal/outbox/messages",
            headers={"X-Internal-Key": internal_key, "Content-Type": "application/json"},
            json=payload,
        )
    try:
        parsed = response.json()
    except ValueError:
        parsed = {}
    return response.status_code, parsed if isinstance(parsed, dict) else {}


def _outbox_id(body: dict[str, Any]) -> int:
    data = body.get("data") if isinstance(body.get("data"), dict) else {}
    message = data.get("message") if isinstance(data.get("message"), dict) else {}
    try:
        return int(message.get("id") or 0)
    except (TypeError, ValueError):
        return 0


def _wait_outbox(port: int, password: str, outbox_id: int,
                 states: set[str], timeout: float = 30.0) -> str:
    deadline = time.monotonic() + timeout
    last = ""
    while time.monotonic() < deadline:
        rows = db_query(
            port, password, "SELECT status FROM agent_outbox WHERE id=%s", (outbox_id,),
        )
        last = str((rows[0]["status"] if rows else "") or "")
        if last in states:
            return last
        time.sleep(0.5)
    return last


async def _wait_ws_title(ws: Any, title: str, timeout: float = 25.0) -> bool:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        remaining = max(0.1, deadline - time.monotonic())
        try:
            message = await asyncio.wait_for(ws.recv(), timeout=remaining)
        except asyncio.TimeoutError:
            return False
        text = str(message)
        if title in text:
            print(f"[INFO] ws_received title={title!r} payload={text[:160]}", flush=True)
            return True
        if '"type":"ping"' in text.replace(" ", ""):
            await ws.send(json.dumps({"type": "pong"}))
        print(f"[INFO] ws_other_message={text[:120]}", flush=True)
    return False


async def _open_ws(base_url: str, token: str, python_port: int) -> Any:
    async with httpx.AsyncClient(base_url=base_url, timeout=15, trust_env=False) as client:
        response = await client.post(
            "/api/v1/ws-ticket",
            headers={"Authorization": f"Bearer {token}", "Origin": ORIGIN},
        )
    if response.status_code != 200:
        raise GateError(f"ws-ticket http={response.status_code}")
    data = response.json().get("data") or {}
    ticket = str(data.get("ticket") or "")
    if not ticket:
        raise GateError("ws-ticket 响应缺少 ticket")
    uri = f"ws://127.0.0.1:{python_port}/ws/agent_status?ticket={ticket}"
    return await websockets.connect(uri, origin=ORIGIN, open_timeout=10)


async def run_e2e(args: argparse.Namespace, temp: Path,
                  containers: list[str], services: list[ServiceProcess]) -> int:
    results: list[tuple[str, bool, str]] = []
    secrets_to_hide: list[str] = []
    health_client = None
    ws = None
    started_at = time.monotonic()

    mysql_password = secrets.token_urlsafe(24)
    redis_password = secrets.token_urlsafe(24)
    internal_key = secrets.token_urlsafe(32)
    jwt_secret = secrets.token_hex(32)
    api_key_secret = secrets.token_hex(32)
    secrets_to_hide.extend(
        [mysql_password, redis_password, internal_key, jwt_secret, api_key_secret]
    )

    try:
        init_dir = temp / "mysql-init"
        copy_fresh_schema(init_dir)
        mysql_env = temp / "mysql.env"
        mysql_env.write_text(
            f"MYSQL_ROOT_PASSWORD={mysql_password}\nMYSQL_DATABASE=verbot\nTZ=Asia/Shanghai\n",
            encoding="utf-8",
        )
        mysql_name = f"verbot-outbox-mysql-{uuid.uuid4().hex[:10]}"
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
        redis_name = f"verbot-outbox-redis-{uuid.uuid4().hex[:10]}"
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
        python_port = free_port()
        for name, port in (
            ("mysql", mysql_port), ("redis", redis_port),
            ("java", java_port), ("python", python_port),
        ):
            if port in FORBIDDEN_PORTS:
                raise GateError(f"隔离端口与宿主服务冲突：{name}={port}")

        workspace = temp / "workspace"
        workspace.mkdir(parents=True, exist_ok=True)
        java_url = f"http://127.0.0.1:{java_port}"
        python_url = f"http://127.0.0.1:{python_port}"

        isolated_env = {
            "MYSQL_HOST": "127.0.0.1", "MYSQL_PORT": str(mysql_port),
            "MYSQL_DATABASE": "verbot", "MYSQL_USER": "root", "MYSQL_USERNAME": "root",
            "MYSQL_PASSWORD": mysql_password,
            "REDIS_HOST": "127.0.0.1", "REDIS_PORT": str(redis_port),
            "REDIS_DB": "0", "REDIS_PASSWORD": redis_password,
            "JAVA_API_BASE_URL": java_url,
            "JWT_SECRET": jwt_secret, "VERBOT_INTERNAL_KEY": internal_key, "INTERNAL_KEY": "",
            "API_KEY_SECRET": api_key_secret, "VERBOT_API_KEY_AES_KEY": "",
            "DASHSCOPE_API_KEY": "", "KWEY_AGENT_TOKEN": "", "BREEZE_TTS_API_KEY": "",
            "QQ_Mail": "", "VERBOT_MAIL_AUTH_CODE": "", "VERBOT_MAIL_PASSWORD": "",
            "HARNESS_JOBS_ENABLED": "false",
            "PROACTIVE_ENABLED": "true", "PROACTIVE_USE_OUTBOX": "true",
            "PROACTIVE_POLL_SECONDS": "5", "AUTONOMY_ENABLED": "true",
            "DAYMIND_INBOX_ENABLED": "false",
            "LOG_LEVEL": "INFO", "TZ": "Asia/Shanghai",
        }
        os.environ.update(isolated_env)

        from app.core.config import settings  # noqa: PLC0415 - 必须在 env 注入之后

        _check(results, "dispatcher-flags",
               bool(settings.proactive_use_outbox and settings.autonomy_enabled),
               f"use_outbox={settings.proactive_use_outbox} "
               f"autonomy={settings.autonomy_enabled} java={settings.java_api_base_url}")

        credentials = seed_isolated_user(mysql_port, mysql_password, workspace, MARK)
        user_id = int(credentials["user_id"])
        agent_id = int(credentials["agent_id"])
        _check(results, "isolated-test-user", user_id != 1,
               f"user_id={user_id} agent_id={agent_id}")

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
            "VERBOT_HARNESS_JOBS_ENABLED": "false",
            "VERBOT_AUTONOMY_ENABLED": "true",
            "VERBOT_AUTONOMY_SCHEDULER_ENABLED": "false",
            "VERBOT_WORKSPACE_ALLOWED_ROOTS": str(temp),
            "VERBOT_OUTPUT_ALLOWED_ROOTS": str(temp / "output"),
            "VERBOT_FILE_UPLOAD_DIR": str(temp / "uploads"),
            "PYTHON_BASE_URL": python_url,
            "VERBOT_TEAM_ENABLED": "false",
            "VERBOT_TASK_DISPATCH_SCANNER_ENABLED": "false",
            "TOOL_EXEC_LEDGER_ENABLED": "false",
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
        health_client = httpx.Client(base_url=java_url, trust_env=False, timeout=10)
        wait_health(health_client, f"{java_url}/health", java_process, args.ready_timeout)

        python_env = dict(isolated_env)
        python_env.update({
            "SERVICE_HOST": "127.0.0.1", "SERVICE_PORT": str(python_port),
            "PYTHONPATH": str(AI_DIR),
            "EFFECTS_DB_PATH": str(temp / "effects.sqlite"),
            "PROACTIVE_STATE_PATH": str(temp / "proactive-state.json"),
            "DAYMIND_INBOX_STATE_PATH": str(temp / "daymind-inbox.json"),
            "HARNESS_JOBS_ENABLED": "false",
            "PROACTIVE_ENABLED": "true", "PROACTIVE_USE_OUTBOX": "true",
            "PROACTIVE_POLL_SECONDS": "5", "AUTONOMY_ENABLED": "true",
            "DAYMIND_INBOX_ENABLED": "false",
        })
        python_process = _start_python(python_port, python_env, temp, secrets_to_hide)
        services.append(python_process)
        wait_health(health_client, f"{python_url}/health", python_process, args.ready_timeout)

        local_token = issue_local_jwt(user_id, jwt_secret)
        token = local_token
        auth_path = "local-jwt"
        if probe_user_token(health_client, local_token) != 200:
            auth_path = "login-fallback"
            token = login_with_injected_code(
                health_client, mysql_port, mysql_password, credentials["phone"], user_id,
            )
        secrets_to_hide.append(token)
        _check(results, "auth-established", bool(token), f"path={auth_path}")

        ws = await _open_ws(java_url, token, python_port)
        _check(results, "ws-connected", True)
        await asyncio.sleep(0.8)  # 等连接注册进 ConnectionManager

        # ---- ws 渠道：Java outbox → Python dispatcher → 在线 WS ----
        title_ws = f"{MARK}-ws"
        status, body = await _enqueue(
            java_url, internal_key, user_id=user_id, channel="ws",
            title=title_ws, body="outbox ws real delivery",
        )
        oid_ws = _outbox_id(body)
        _check(results, "enqueue-ws", status == 200 and oid_ws > 0,
               f"http={status} outbox_id={oid_ws}")
        received_ws = await _wait_ws_title(ws, title_ws)
        state_ws = await asyncio.to_thread(
            _wait_outbox, mysql_port, mysql_password, oid_ws, {"sent"}, 30.0,
        ) if oid_ws else ""
        _check(results, "ws-delivered", received_ws)
        _check(results, "ws-marked-sent", state_ws == "sent", state_ws)

        # ---- tauri 渠道：独立 sender 复用 WS 传输 ----
        title_tauri = f"{MARK}-tauri"
        status, body = await _enqueue(
            java_url, internal_key, user_id=user_id, channel="tauri",
            title=title_tauri, body="outbox tauri transport",
        )
        oid_tauri = _outbox_id(body)
        received_tauri = await _wait_ws_title(ws, title_tauri)
        state_tauri = await asyncio.to_thread(
            _wait_outbox, mysql_port, mysql_password, oid_tauri, {"sent"}, 30.0,
        ) if oid_tauri else ""
        _check(results, "tauri-delivered", received_tauri)
        _check(results, "tauri-marked-sent", state_tauri == "sent", state_tauri)

        # ---- inbox 渠道：无外部传输，只回写 sent ----
        title_inbox = f"{MARK}-inbox"
        status, body = await _enqueue(
            java_url, internal_key, user_id=user_id, channel="inbox",
            title=title_inbox, body="inbox only",
        )
        oid_inbox = _outbox_id(body)
        state_inbox = await asyncio.to_thread(
            _wait_outbox, mysql_port, mysql_password, oid_inbox, {"sent"}, 30.0,
        ) if oid_inbox else ""
        _check(results, "inbox-marked-sent", state_inbox == "sent", state_inbox)

        # ---- 未知渠道：API 入队拒绝；DB 直插时 dispatcher 转 dead ----
        title_bogus = f"{MARK}-bogus"
        status, _body = await _enqueue(
            java_url, internal_key, user_id=user_id, channel="bogus",
            title=title_bogus, body="unknown channel",
        )
        _check(results, "unknown-channel-rejected", status == 400, f"http={status}")
        oid_bogus = db_insert(
            mysql_port, mysql_password,
            "INSERT INTO agent_outbox (user_id,channel,priority,title,body,dedupe_key,"
            "status,next_attempt_at,attempts) VALUES (%s,'bogus','normal',%s,'dbfixture',%s,"
            "'pending','1970-01-01 00:00:00',0)",
            (user_id, title_bogus, secrets.token_hex(32)),
        )
        state_bogus = await asyncio.to_thread(
            _wait_outbox, mysql_port, mysql_password, oid_bogus, {"dead"}, 30.0,
        ) if oid_bogus else ""
        _check(results, "unknown-channel-dead", state_bogus == "dead", state_bogus)

        # DayMind：不在本门禁伪造外部服务
        print("[SKIP] daymind=not-run（无真实 DayMind 服务，未伪造送达）", flush=True)

        db_execute(
            mysql_port, mysql_password,
            "DELETE FROM agent_outbox WHERE user_id=%s AND title LIKE %s",
            (user_id, f"{MARK}%"),
        )
    finally:
        if ws is not None:
            try:
                await ws.close()
            except Exception:  # noqa: BLE001
                pass
        if health_client is not None:
            try:
                health_client.close()
            except Exception:  # noqa: BLE001
                pass
        if any(not ok for _, ok, _ in results):
            for service in services:
                print(f"[DEBUG] {service.name} tail:\n{service.tail(80)}", flush=True)

    passed = sum(1 for _, ok, _ in results if ok)
    failed = len(results) - passed
    print(f"\nOUTBOX WS RESULT PASS={passed} FAIL={failed}", flush=True)
    print(f"DURATION={time.monotonic() - started_at:.1f}s", flush=True)
    if failed:
        print("FAILED=" + ",".join(name for name, ok, _ in results if not ok), flush=True)
    return 0 if failed == 0 else 1


def main(argv: list[str] | None = None) -> int:
    args = parse_args(argv)
    temp = Path(tempfile.mkdtemp(prefix="verbot-outbox-"))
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