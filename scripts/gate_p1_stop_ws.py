#!/usr/bin/env python3
"""P1：Task stop + Harness Job 确认语义 + WS ticket 真实 E2E（完全隔离）。

隔离口径（与 ``scripts/gate_job_retry_e2e.py`` 一致）
--------------------------------------------------------
1. MySQL / Redis 各起**一次性容器**，宿主端口随机，结束 ``docker rm -f``；
   **绝不连接宿主 3307/6380/8000/8082**。
2. Java 用随机端口；Python 也用随机端口启动真实 ``app.main:app``（uvicorn），
   供 Java stop 内部调用与真实 WS ticket 握手。
3. 测试用户/workspace/spool 全在临时目录随机生成；不读取宿主 ``GATE_JWT``
   或 ``.env`` 中的任何真实密钥。
4. JobManager 在门禁进程内驱动真实后台 Job；停止语义按 Java 真实 HTTP 调用，
   不使用 mock。

断言口径
--------
- A：submit 后台 Job → running → stop → Job 在 8s 内 cancelled（Java 级联真实生效）。
  Python 侧没有运行上下文，``stop_error`` 会记录真实 404；``human_message`` 必须
  仍是可读文案（B1-CR-2 additive 字段端到端）。
- B：Job 被 dead worker 领取 → stop → 约 5s 后
  ``stop_error=harness_jobs_not_confirmed``，``human_message`` 为后台任务提示。
- C：Java 签发 ws-ticket → 真实 Python WS 握手两轮。

运行示例::

    py -3.14 scripts/gate_p1_stop_ws.py
    py -3.14 scripts/gate_p1_stop_ws.py --skip-build   # 复用最新 target/*.jar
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
import websockets

SCRIPTS = Path(__file__).resolve().parent
REPO = SCRIPTS.parent
AI_DIR = REPO / "ai-python"
for path in (SCRIPTS, AI_DIR):
    if str(path) not in sys.path:
        sys.path.insert(0, str(path))

# 复用 retry 门禁的隔离原语；该模块顶层不导入 app.*，不会提前绑定宿主配置。
from gate_job_retry_e2e import (  # noqa: E402
    FORBIDDEN_PORTS,
    GateError,
    ServiceProcess,
    copy_fresh_schema,
    create_task_run,
    db_execute,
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
    wait_job_state,
    wait_mysql_ready,
)

MARK = f"P1-STOP-{uuid.uuid4().hex[:10]}"
ORIGIN = "http://localhost:5175"
PYTHON_DIR = REPO / "ai-python"


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="P1 stop/WS 完全隔离 E2E（一次性 MySQL/Redis/Java/Python）",
    )
    parser.add_argument("--jar", help="使用指定 Java jar（默认现场 mvn package）")
    parser.add_argument("--skip-build", action="store_true", help="复用最新 target/*.jar")
    parser.add_argument("--ready-timeout", type=float, default=180.0,
                        help="Java/Python 健康检查超时秒数")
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
        env=safe_child_env(env),
        cwd=temp,
        log_path=temp / "python.log",
        secrets_to_hide=secrets_to_hide,
    )
    process.start()
    return process


async def _stop_task(base_url: str, token: str, task_id: int) -> tuple[int, dict[str, Any], float]:
    async with httpx.AsyncClient(base_url=base_url, timeout=30, trust_env=False) as client:
        started = time.monotonic()
        response = await client.post(
            f"/api/v1/tasks/{task_id}/stop",
            headers={"Authorization": f"Bearer {token}", "Content-Type": "application/json"},
        )
        elapsed = time.monotonic() - started
    try:
        body = response.json()
    except ValueError:
        body = {"raw": response.text[:200]}
    return response.status_code, body if isinstance(body, dict) else {}, elapsed


async def _ws_roundtrip(base_url: str, token: str, python_port: int, round_no: int) -> bool:
    async with httpx.AsyncClient(base_url=base_url, timeout=15, trust_env=False) as client:
        response = await client.post(
            "/api/v1/ws-ticket",
            headers={"Authorization": f"Bearer {token}", "Origin": ORIGIN},
        )
    if response.status_code != 200:
        print(f"WS{round_no} ticket_http={response.status_code}", flush=True)
        return False
    body = response.json()
    data = body.get("data") if isinstance(body, dict) else None
    ticket = str((data or {}).get("ticket") or "") if isinstance(data, dict) else ""
    if not ticket:
        print(f"WS{round_no} ticket_missing", flush=True)
        return False
    uri = f"ws://127.0.0.1:{python_port}/ws/agent_status?ticket={ticket}"
    try:
        async with websockets.connect(uri, origin=ORIGIN, open_timeout=8) as ws:
            try:
                message = await asyncio.wait_for(ws.recv(), timeout=3)
                print(f"WS{round_no} connected first_msg={str(message)[:80]}", flush=True)
            except asyncio.TimeoutError:
                print(f"WS{round_no} connected no_immediate_msg", flush=True)
            return True
    except Exception as exc:  # noqa: BLE001 - 门禁只关心是否连上
        print(f"WS{round_no} connect_error={type(exc).__name__}", flush=True)
        return False


async def run_e2e(args: argparse.Namespace, temp: Path,
                  containers: list[str], services: list[ServiceProcess]) -> int:
    results: list[tuple[str, bool, str]] = []
    secrets_to_hide: list[str] = []
    job_client = None
    manager = None
    health_client = None
    started_at = time.monotonic()

    # ---------------- 临时凭据 ----------------
    mysql_password = secrets.token_urlsafe(24)
    redis_password = secrets.token_urlsafe(24)
    internal_key = secrets.token_urlsafe(32)
    jwt_secret = secrets.token_hex(32)
    api_key_secret = secrets.token_hex(32)
    secrets_to_hide.extend(
        [mysql_password, redis_password, internal_key, jwt_secret, api_key_secret]
    )

    try:
        # ---------------- MySQL ----------------
        init_dir = temp / "mysql-init"
        copy_fresh_schema(init_dir)
        mysql_env = temp / "mysql.env"
        mysql_env.write_text(
            f"MYSQL_ROOT_PASSWORD={mysql_password}\nMYSQL_DATABASE=verbot\nTZ=Asia/Shanghai\n",
            encoding="utf-8",
        )
        mysql_name = f"verbot-p1-mysql-{uuid.uuid4().hex[:10]}"
        containers.append(mysql_name)
        docker_run(
            mysql_name, "mysql:8.0", mysql_env, str(init_dir),
            ["--character-set-server=utf8mb4", "--collation-server=utf8mb4_unicode_ci"],
        )
        mysql_port = docker_port(mysql_name, "3306/tcp")
        wait_mysql_ready(mysql_port, mysql_password)
        print(f"[INFO] mysql_ready isolated_port={mysql_port}", flush=True)

        # ---------------- Redis ----------------
        redis_env = temp / "redis.env"
        redis_env.write_text(
            f"REDIS_PASSWORD={redis_password}\nTZ=Asia/Shanghai\n", encoding="utf-8"
        )
        redis_name = f"verbot-p1-redis-{uuid.uuid4().hex[:10]}"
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
        print(f"[INFO] redis_ready isolated_port={redis_port}", flush=True)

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
        spool = temp / "spool"
        spool.mkdir(parents=True, exist_ok=True)
        (workspace / "p1-note.txt").write_text("isolated p1 stop fixture\n", encoding="utf-8")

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
            "HARNESS_JOBS_ENABLED": "true", "HARNESS_SPOOL_DIR": str(spool),
            "HARNESS_JOB_MAX_CONCURRENT": "1", "HARNESS_HEARTBEAT_SECONDS": "2",
            "SANDBOX_OUTPUT_DIR": str(temp / "output"),
            "PROACTIVE_ENABLED": "false", "PROACTIVE_USE_OUTBOX": "false",
            "AUTONOMY_ENABLED": "false", "DAYMIND_INBOX_ENABLED": "false",
            "LOG_LEVEL": "INFO", "TZ": "Asia/Shanghai",
        }
        os.environ.update(isolated_env)

        from app.core.config import settings  # noqa: PLC0415 - 必须在 env 注入之后
        from app.jobs.client import HarnessJobClient  # noqa: PLC0415
        from app.jobs.context import ToolCallContext  # noqa: PLC0415
        from app.jobs.manager import (  # noqa: PLC0415
            JobManager, harness_spool_root, submit_background_job,
        )

        spool_root = harness_spool_root()
        _check(results, "isolated-spool",
               spool_root.is_absolute() and str(spool_root).startswith(str(temp)))

        credentials = seed_isolated_user(mysql_port, mysql_password, workspace, MARK)
        user_id = int(credentials["user_id"])
        agent_id = int(credentials["agent_id"])
        _check(results, "isolated-test-user", user_id != 1,
               f"user_id={user_id} agent_id={agent_id}")

        # ---------------- Java ----------------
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
            "VERBOT_HARNESS_JOBS_STOP_WAIT_SECONDS": "5",
            "VERBOT_HARNESS_SPOOL_DIR": str(spool),
            "VERBOT_WORKSPACE_ALLOWED_ROOTS": str(temp),
            "VERBOT_OUTPUT_ALLOWED_ROOTS": str(temp / "output"),
            "VERBOT_FILE_UPLOAD_DIR": str(temp / "uploads"),
            "PYTHON_BASE_URL": python_url,
            "VERBOT_TEAM_ENABLED": "false", "VERBOT_AUTONOMY_ENABLED": "false",
            "VERBOT_AUTONOMY_SCHEDULER_ENABLED": "false",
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
        print("[INFO] java_ready", flush=True)

        # ---------------- Python ----------------
        python_env = dict(isolated_env)
        python_env.update({
            "SERVICE_HOST": "127.0.0.1", "SERVICE_PORT": str(python_port),
            "PYTHONPATH": str(AI_DIR),
            "EFFECTS_DB_PATH": str(temp / "effects.sqlite"),
            "PROACTIVE_STATE_PATH": str(temp / "proactive-state.json"),
            "DAYMIND_INBOX_STATE_PATH": str(temp / "daymind-inbox.json"),
            "HARNESS_JOBS_ENABLED": "false",
            "PROACTIVE_ENABLED": "false", "PROACTIVE_USE_OUTBOX": "false",
            "AUTONOMY_ENABLED": "false", "DAYMIND_INBOX_ENABLED": "false",
        })
        python_process = _start_python(python_port, python_env, temp, secrets_to_hide)
        services.append(python_process)
        wait_health(health_client, f"{python_url}/health", python_process, args.ready_timeout)
        print("[INFO] python_ready", flush=True)

        # ---------------- 认证（本地 JWT 优先，失败退回隔离验证码登录） ----------------
        local_token = issue_local_jwt(user_id, jwt_secret)
        token = local_token
        auth_path = "local-jwt"
        probe_status = probe_user_token(health_client, local_token)
        if probe_status != 200:
            auth_path = "login-fallback"
            token = login_with_injected_code(
                health_client, mysql_port, mysql_password, credentials["phone"], user_id,
            )
        secrets_to_hide.append(token)
        _check(results, "auth-established", bool(token), f"path={auth_path}")

        # ---------------- JobManager（进程内真实驱动） ----------------
        job_client = HarnessJobClient(base_url=java_url)
        manager = JobManager(
            client=job_client,
            ws_sender=lambda _user, _message: asyncio.sleep(0),
            heartbeat_seconds=2, claim_interval=0.5, shutdown_timeout=5,
        )
        started = await manager.start()
        _check(results, "job-manager-started", bool(started))

        # ---------- A. stop 级联 Job 取消 ----------
        task_a, run_a, sess_a = create_task_run(
            mysql_port, mysql_password, user_id=user_id, agent_id=agent_id,
            workspace=workspace.resolve(), marker=MARK,
        )
        context_a = ToolCallContext(
            user_id=user_id, task_id=task_a, run_id=run_a,
            tool_call_id=f"p1-stop-{uuid.uuid4().hex}", step_order=0,
        )
        submission = await submit_background_job(
            tool="shell_exec", payload={"command": "sleep 60"}, timeout_s=120,
            client=job_client, context=context_a, spool_root=spool_root,
        )
        _check(results, "submit-confirmed-job", submission.ok, f"job_id={submission.job_id}")
        state = await asyncio.to_thread(
            wait_job_state, mysql_port, mysql_password, submission.job_id, {"running"}, 20
        )
        _check(results, "job-running", state == "running", state)

        http_status, body, elapsed = await _stop_task(java_url, token, task_a)
        data = body.get("data") if isinstance(body.get("data"), dict) else {}
        final_state = await asyncio.to_thread(
            wait_job_state, mysql_port, mysql_password, submission.job_id,
            {"cancelled", "cancel_failed"}, 10,
        )
        _check(results, "stop-http-200", http_status == 200, f"http={http_status}")
        _check(results, "stop-task-cancelled", data.get("status") == "cancelled",
               str(data.get("status")))
        _check(results, "stop-job-cancelled", final_state == "cancelled",
               f"state={final_state}")
        _check(results, "stop-within-8s", elapsed < 8.0, f"{elapsed:.2f}s")
        if data.get("stop_error"):
            _check(results, "stop-human-message",
                   bool(str(data.get("human_message") or "").strip()),
                   f"human_message={data.get('human_message')!r}")
            print(
                "[INFO] python_stop_confirmed=false（隔离夹具无运行上下文，"
                f"stop_error={data.get('stop_error')!r}）",
                flush=True,
            )
        else:
            _check(results, "stop-human-message", data.get("human_message") is None)

        await manager.stop(timeout=8)
        manager = None

        # ---------- B. stop 未确认（dead worker 持有 running Job） ----------
        task_b, run_b, sess_b = create_task_run(
            mysql_port, mysql_password, user_id=user_id, agent_id=agent_id,
            workspace=workspace.resolve(), marker=MARK,
        )
        context_b = ToolCallContext(
            user_id=user_id, task_id=task_b, run_id=run_b,
            tool_call_id=f"p1-stop2-{uuid.uuid4().hex}", step_order=0,
        )
        submission_b = await submit_background_job(
            tool="shell_exec", payload={"command": "sleep 60"}, timeout_s=120,
            client=job_client, context=context_b, spool_root=spool_root,
        )
        _check(results, "submit-unconfirmed-job", submission_b.ok,
               f"job_id={submission_b.job_id}")
        claim = await job_client.claim_job(
            submission_b.job_id, worker_id="p1-dead-worker", max_attempts=1,
        )
        _check(results, "unconfirmed-job-claimed", bool(claim.get("fencing_token")))
        http_status_b, body_b, elapsed_b = await _stop_task(java_url, token, task_b)
        data_b = body_b.get("data") if isinstance(body_b.get("data"), dict) else {}
        _check(results, "stop-unconfirmed-http-200", http_status_b == 200,
               f"http={http_status_b}")
        _check(results, "stop-wait-about-5s", 4.0 <= elapsed_b <= 9.0,
               f"{elapsed_b:.2f}s")
        _check(results, "stop-error-unknown-jobs",
               "harness_jobs_not_confirmed" in str(data_b.get("stop_error") or ""),
               str(data_b.get("stop_error")))
        _check(results, "stop-human-message-unconfirmed",
               data_b.get("human_message") == "后台任务尚未确认停止，请稍后重试或查看任务详情",
               str(data_b.get("human_message")))

        # ---------- C. WS ticket 真实握手 ----------
        ws1 = await _ws_roundtrip(java_url, token, python_port, 1)
        ws2 = await _ws_roundtrip(java_url, token, python_port, 2)
        _check(results, "ws-ticket-roundtrip-1", ws1)
        _check(results, "ws-ticket-roundtrip-2", ws2)

        # 清理测试任务/会话（Job 行保留审计；未确认 Job 由租约清扫）
        db_execute(
            mysql_port, mysql_password,
            "UPDATE tasks SET is_deleted=1 WHERE id IN (%s,%s)",
            (task_a, task_b),
        )
        db_execute(
            mysql_port, mysql_password,
            "UPDATE sessions SET is_deleted=1 WHERE session_id IN (%s,%s)",
            (sess_a, sess_b),
        )

    finally:
        if manager is not None:
            try:
                await manager.stop(timeout=8)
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
    print(f"\nP1 RESULT PASS={passed} FAIL={failed}", flush=True)
    print(f"DURATION={time.monotonic() - started_at:.1f}s", flush=True)
    if failed:
        print("FAILED=" + ",".join(name for name, ok, _ in results if not ok), flush=True)
    return 0 if failed == 0 else 1


def main(argv: list[str] | None = None) -> int:
    args = parse_args(argv)
    temp = Path(tempfile.mkdtemp(prefix="verbot-p1-stop-"))
    containers: list[str] = []
    services: list[ServiceProcess] = []
    try:
        return asyncio.run(run_e2e(args, temp, containers, services))
    except GateError as exc:
        print(f"[ERROR] {exc}", flush=True)
        return 1
    except Exception as exc:  # noqa: BLE001 - 门禁顶层兜底，保留类型不吞细节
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