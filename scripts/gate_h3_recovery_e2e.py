#!/usr/bin/env python3
"""H3-02 真实全栈 E2E：任务挂起 → 崩溃收口 → 恢复重挂 → 用户回复续跑。

隔离口径（与 ``scripts/gate_p1_stop_ws.py`` 一致）
--------------------------------------------------
1. MySQL / Redis 各起一次性容器（随机端口），结束 ``docker rm -f``；不连宿主 3307/6380。
2. Java / Python 均用随机端口；Python 启动**真实** ``app.main:app``，仅把 LLM 层换成
   ``scripts/h3_recovery_fake_llm.py`` 的确定性假模型（真实 LangGraph 图/SQLite checkpoint/
   Redis 面包屑/Java 回调/恢复重挂全部走生产代码）。
3. 用户/Agent/workspace/checkpoint 全在临时目录；不读取宿主 ``.env`` 或真实密钥。

断言闭环
--------
A. plan 任务执行后进入 ``waiting_input``（真实 plan_review + interrupt）。
B. 杀掉 Python（模拟崩溃）→ Java run 看门狗把源 run 收口为 ended。
C. 重启 Python → ``POST /api/v1/internal/recovery/run`` 触发恢复：
   recovery succeeded、新 target run running、``run_recovery_requested`` 与
   ``run_recovered`` canonical 事件均落库、Python 日志出现重挂完成。
D. 用户确认计划（approve）→ Python 从同一 checkpoint 续跑 → 任务 done、
   target run ended(completed)（续跑回调归到新 attempt，不是旧 run）。

运行示例::

    py -3.14 scripts/gate_h3_recovery_e2e.py
    py -3.14 scripts/gate_h3_recovery_e2e.py --skip-build
"""

from __future__ import annotations

import argparse
import base64
import concurrent.futures
import json
import os
import secrets
import shutil
import sys
import tempfile
import time
import uuid
from pathlib import Path
from typing import Any, Callable, Sequence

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
    db_execute,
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

MARK = f"H3-RECOVERY-{uuid.uuid4().hex[:10]}"
ORIGIN = "http://localhost:5175"
CONFIRMABLE = ("waiting_input",)


def parse_args(argv: Sequence[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="H3-02 恢复真实全栈 E2E（一次 MySQL/Redis/Java/Python）",
    )
    parser.add_argument("--jar", help="使用指定 Java jar（默认现场 mvn package）")
    parser.add_argument("--skip-build", action="store_true", help="复用最新 target/*.jar")
    parser.add_argument("--ready-timeout", type=float, default=180.0,
                        help="Java/Python 健康检查超时秒数")
    parser.add_argument("--stale-seconds", type=int, default=35,
                        help="Java run 看门狗失联阈值（需大于 Python 心跳 30s）")
    parser.add_argument("--json-log", action="store_true",
                        help="用 logback-json.xml 启动 Java，并断言 9 字段 JSON 行")
    parser.add_argument("--effect-resume", action="store_true",
                        help="开启 H3-03 Effect resume，并断言 effect done/marker acked")
    parser.add_argument("--chaos", action="store_true",
                        help="H3-04：注入 unknown Job/tool、未消费审批、撤销 Mandate 并验证阻断；"
                             "并发双触发验证恰好一次")
    return parser.parse_args(argv)


def _check(results: list[tuple[str, bool, str]], name: str, ok: bool,
           detail: str = "") -> bool:
    results.append((name, bool(ok), detail))
    print(f"[{'PASS' if ok else 'FAIL'}] {name} {detail}".rstrip(), flush=True)
    return bool(ok)


def _encrypt_api_key(secret_hex: str, plaintext: str) -> str:
    """按 Java ``AesUtils`` 口径加密：Base64(IV(12) || ciphertext || tag(16))。"""
    from cryptography.hazmat.primitives.ciphers.aead import AESGCM

    key = bytes.fromhex(secret_hex)
    iv = os.urandom(12)
    ciphertext = AESGCM(key).encrypt(iv, plaintext.encode("utf-8"), None)
    return base64.b64encode(iv + ciphertext).decode("ascii")


def _start_python(port: int, env: dict[str, str], temp: Path,
                  secrets_to_hide: list[str], log_name: str = "python.log") -> ServiceProcess:
    py_path = os.pathsep.join([str(AI_DIR), str(SCRIPTS)])
    python_env = dict(env)
    existing = python_env.get("PYTHONPATH", "")
    python_env["PYTHONPATH"] = py_path + (os.pathsep + existing if existing else "")
    process = ServiceProcess(
        "python",
        [sys.executable, "-m", "uvicorn", "h3_recovery_fake_llm:app",
         "--app-dir", str(SCRIPTS), "--host", "127.0.0.1", "--port", str(port),
         "--log-level", "warning"],
        env=safe_child_env(python_env),
        cwd=temp,
        log_path=temp / log_name,
        secrets_to_hide=secrets_to_hide,
    )
    process.start()
    return process


def _wait_rows(port: int, password: str, sql: str, params: Sequence[Any],
               predicate: Callable[[list[dict[str, Any]]], bool],
               timeout: float, label: str) -> list[dict[str, Any]]:
    deadline = time.monotonic() + timeout
    last: list[dict[str, Any]] = []
    while time.monotonic() < deadline:
        last = db_query(port, password, sql, params)
        if predicate(last):
            return last
        time.sleep(0.5)
    raise GateError(f"{label} 超时（last={last}）")


def _task_detail(client: httpx.Client, task_id: int) -> dict[str, Any]:
    response = client.get(f"/api/v1/tasks/{task_id}")
    if response.status_code != 200:
        raise GateError(f"查询任务失败：http={response.status_code}")
    body = response.json()
    data = body.get("data") if isinstance(body, dict) else None
    return data if isinstance(data, dict) else {}


def _wait_task_status(client: httpx.Client, task_id: int, statuses: set[str],
                      timeout: float, label: str) -> dict[str, Any]:
    deadline = time.monotonic() + timeout
    last: dict[str, Any] = {}
    while time.monotonic() < deadline:
        last = _task_detail(client, task_id)
        if str(last.get("status")) in statuses:
            return last
        time.sleep(0.5)
    raise GateError(f"{label} 超时（last_status={last.get('status')}）")


def _recovery_call(java_url: str, internal_key: str, task_id: int,
                   source_run: str) -> tuple[int, dict[str, Any]]:
    response = httpx.post(
        f"{java_url}/api/v1/internal/recovery/run",
        headers={"X-Internal-Key": internal_key},
        json={"task_id": task_id, "source_run_id": source_run},
        timeout=60, trust_env=False,
    )
    try:
        body = response.json()
    except ValueError:
        body = {}
    return response.status_code, body if isinstance(body, dict) else {}


def run_e2e(args: argparse.Namespace, temp: Path, containers: list[str],
            services: list[ServiceProcess]) -> int:
    results: list[tuple[str, bool, str]] = []
    started_at = time.monotonic()

    mysql_password = secrets.token_urlsafe(24)
    redis_password = secrets.token_urlsafe(24)
    internal_key = secrets.token_urlsafe(32)
    jwt_secret = secrets.token_hex(32)
    api_key_secret = secrets.token_hex(32)
    secrets_to_hide = [mysql_password, redis_password, internal_key, jwt_secret, api_key_secret]

    # ---------------- MySQL ----------------
    init_dir = temp / "mysql-init"
    copy_fresh_schema(init_dir)
    mysql_env = temp / "mysql.env"
    mysql_env.write_text(
        f"MYSQL_ROOT_PASSWORD={mysql_password}\nMYSQL_DATABASE=verbot\nTZ=Asia/Shanghai\n",
        encoding="utf-8",
    )
    mysql_name = f"verbot-h3-mysql-{uuid.uuid4().hex[:10]}"
    containers.append(mysql_name)
    docker_run(mysql_name, "mysql:8.0", mysql_env, str(init_dir),
               ["--character-set-server=utf8mb4", "--collation-server=utf8mb4_unicode_ci"])
    mysql_port = docker_port(mysql_name, "3306/tcp")
    wait_mysql_ready(mysql_port, mysql_password)
    print(f"[INFO] mysql_ready isolated_port={mysql_port}", flush=True)

    # ---------------- Redis ----------------
    redis_env = temp / "redis.env"
    redis_env.write_text(f"REDIS_PASSWORD={redis_password}\nTZ=Asia/Shanghai\n",
                         encoding="utf-8")
    redis_name = f"verbot-h3-redis-{uuid.uuid4().hex[:10]}"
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
    python_port = free_port()
    for name, port in (("mysql", mysql_port), ("redis", redis_port),
                       ("java", java_port), ("python", python_port)):
        if port in FORBIDDEN_PORTS:
            raise GateError(f"隔离端口与宿主服务冲突：{name}={port}")

    workspace = temp / "workspace"
    workspace.mkdir(parents=True, exist_ok=True)
    spool = temp / "spool"
    spool.mkdir(parents=True, exist_ok=True)
    checkpoint_db = temp / "checkpoints.sqlite"
    (workspace / "h3-note.txt").write_text("h3 recovery e2e fixture\n", encoding="utf-8")

    java_url = f"http://127.0.0.1:{java_port}"
    python_url = f"http://127.0.0.1:{python_port}"

    # ---------------- 用户/Agent（可解密 API Key） ----------------
    credentials = seed_isolated_user(mysql_port, mysql_password, workspace, MARK)
    user_id = int(credentials["user_id"])
    agent_id = int(credentials["agent_id"])
    encrypted_key = _encrypt_api_key(api_key_secret, "h3-e2e-fake-key-not-a-real-secret")
    db_execute(mysql_port, mysql_password,
               "UPDATE api_keys SET encrypted_key=%s, model_name='h3-fake-llm' WHERE id=%s",
               (encrypted_key, int(credentials["api_key_id"])))
    _check(results, "isolated-user-agent", user_id != 1,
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
        "VERBOT_HARNESS_JOBS_ENABLED": "false",
        "VERBOT_HARNESS_RECOVERY_WATCHDOG_ENABLED": "false",
        "VERBOT_WORKSPACE_ALLOWED_ROOTS": str(temp),
        "VERBOT_OUTPUT_ALLOWED_ROOTS": str(temp / "output"),
        "VERBOT_FILE_UPLOAD_DIR": str(temp / "uploads"),
        "PYTHON_BASE_URL": python_url,
        "VERBOT_TEAM_ENABLED": "false", "VERBOT_AUTONOMY_ENABLED": "false",
        "VERBOT_AUTONOMY_SCHEDULER_ENABLED": "false",
        "VERBOT_TASK_DISPATCH_SCANNER_ENABLED": "false",
        "TOOL_EXEC_LEDGER_ENABLED": "true",
        "VERBOT_LOG_DIR": str(temp / "logs"),
        "TZ": "Asia/Shanghai", "LOG_LEVEL": "INFO",
    })
    java_args = ["java", "-jar", str(jar), f"--server.port={java_port}",
                 "--spring.profiles.active=dev",
                 f"--verbot.task.run-watchdog.stale-seconds={max(2, args.stale_seconds)}",
                 "--verbot.task.run-watchdog.scan-interval-ms=2000",
                 "--verbot.task.run-watchdog.initial-delay-ms=1000"]
    if args.json_log:
        java_args.append("--logging.config=classpath:logback-json.xml")
    java_process = ServiceProcess(
        "java", java_args,
        env=java_env, cwd=temp, log_path=temp / "java.log",
        secrets_to_hide=secrets_to_hide,
    )
    services.append(java_process)
    java_process.start()
    health_client = httpx.Client(base_url=java_url, trust_env=False, timeout=15)
    wait_health(health_client, f"{java_url}/health", java_process, args.ready_timeout)
    print("[INFO] java_ready", flush=True)

    if args.json_log:
        import json as _json

        java_log_path = temp / "java.log"
        deadline = time.monotonic() + 15
        parsed_fields: list[str] = []
        while time.monotonic() < deadline and not parsed_fields:
            try:
                lines = java_log_path.read_text(encoding="utf-8", errors="replace").splitlines()
            except OSError:
                lines = []
            for line in reversed(lines):
                line = line.strip()
                if not line.startswith("{"):
                    continue
                try:
                    parsed_fields = sorted(_json.loads(line).keys())
                except ValueError:
                    continue
                break
            if not parsed_fields:
                time.sleep(0.5)
        expected = sorted(["time", "level", "logger", "message", "run_id", "task_id",
                           "tool", "event", "exception"])
        _check(results, "json-log-9-fields", parsed_fields == expected,
               f"fields={parsed_fields}")

    python_env = {
        "MYSQL_HOST": "127.0.0.1", "MYSQL_PORT": str(mysql_port),
        "MYSQL_DATABASE": "verbot", "MYSQL_USER": "root", "MYSQL_USERNAME": "root",
        "MYSQL_PASSWORD": mysql_password,
        "REDIS_HOST": "127.0.0.1", "REDIS_PORT": str(redis_port),
        "REDIS_DB": "0", "REDIS_PASSWORD": redis_password,
        "JAVA_API_BASE_URL": java_url,
        "VERBOT_INTERNAL_KEY": internal_key, "INTERNAL_KEY": "",
        "JWT_SECRET": jwt_secret, "API_KEY_SECRET": api_key_secret,
        "VERBOT_API_KEY_AES_KEY": "",
        "DASHSCOPE_API_KEY": "", "KWEY_AGENT_TOKEN": "", "BREEZE_TTS_API_KEY": "",
        "QQ_Mail": "", "VERBOT_MAIL_AUTH_CODE": "", "VERBOT_MAIL_PASSWORD": "",
        "VERBOT_CHECKPOINT_DB": str(checkpoint_db),
        "SERVICE_HOST": "127.0.0.1", "SERVICE_PORT": str(python_port),
        "EFFECTS_DB_PATH": str(temp / "effects.sqlite"),
        "PROACTIVE_STATE_PATH": str(temp / "proactive-state.json"),
        "DAYMIND_INBOX_STATE_PATH": str(temp / "daymind-inbox.json"),
        "VERBOT_EFFECT_RESUME_ENABLED": "true" if args.effect_resume else "false",
        "HARNESS_JOBS_ENABLED": "false", "HARNESS_SPOOL_DIR": str(spool),
        "PROACTIVE_ENABLED": "false", "PROACTIVE_USE_OUTBOX": "false",
        "AUTONOMY_ENABLED": "false", "DAYMIND_INBOX_ENABLED": "false",
        "SANDBOX_OUTPUT_DIR": str(temp / "output"),
        "TZ": "Asia/Shanghai", "LOG_LEVEL": "INFO",
    }
    python_process = _start_python(python_port, python_env, temp, secrets_to_hide)
    services.append(python_process)
    wait_health(health_client, f"{python_url}/health", python_process, args.ready_timeout)
    print("[INFO] python_ready", flush=True)

    token = issue_local_jwt(user_id, jwt_secret)
    auth_path = "local-jwt"
    if probe_user_token(health_client, token) != 200:
        auth_path = "login-fallback"
        token = login_with_injected_code(
            health_client, mysql_port, mysql_password, credentials["phone"], user_id,
        )
    secrets_to_hide.append(token)
    _check(results, "auth-established", bool(token), f"path={auth_path}")
    if args.json_log:
        try:
            java_log_text = (temp / "java.log").read_text(encoding="utf-8", errors="replace")
        except OSError:
            java_log_text = ""
        leaked = [name for name, value in (
            ("internal_key", internal_key), ("mysql_password", mysql_password),
            ("jwt_secret", jwt_secret), ("api_key_secret", api_key_secret),
            ("token", token),
        ) if value and value in java_log_text]
        _check(results, "json-log-no-secret", not leaked, f"leaked={leaked}")
    client = httpx.Client(base_url=java_url, trust_env=False, timeout=30,
                          headers={"Authorization": f"Bearer {token}"})

    # ---------------- A. 真实 plan 任务 → waiting_input ----------------
    response = client.post("/api/v1/tasks", json={
        "agent_id": agent_id,
        "input_text": "请阅读 h3-note.txt 并给出一句结论",
        "input_type": "text",
        "command_mode": "plan",
        "workspace_path": str(workspace),
    })
    _check(results, "task-create-http-200", response.status_code == 200,
           f"http={response.status_code}")
    if response.status_code != 200:
        raise GateError(f"任务创建失败：{response.text[:200]}")
    task_id = int(((response.json().get("data") or {}).get("task_id")) or 0)
    if task_id <= 0:
        raise GateError("任务创建响应缺少 task_id")

    response = client.post(f"/api/v1/tasks/{task_id}/execute")
    _check(results, "task-execute-http-200", response.status_code == 200,
           f"http={response.status_code}")
    detail = _wait_task_status(client, task_id, set(CONFIRMABLE), 90, "等待 plan 挂起")
    _check(results, "task-waiting-input", detail.get("status") == "waiting_input",
           f"status={detail.get('status')}")
    plan_hash = str(detail.get("plan_hash") or "")
    _check(results, "plan-hash-present", bool(plan_hash), f"hash={plan_hash[:12]}")

    runs = db_query(mysql_port, mysql_password,
                    "SELECT run_id, state FROM task_runs WHERE task_id=%s ORDER BY id DESC LIMIT 1",
                    (task_id,))
    source_run = str(runs[0]["run_id"]) if runs else ""
    _check(results, "source-run-running", bool(source_run) and runs[0]["state"] == "running",
           f"run={source_run} state={runs[0]['state'] if runs else None}")

    # ---------------- B. 模拟 Python 崩溃 → Java 收口源 run ----------------
    python_process.stop()
    _check(results, "python-killed", python_process.process is None or
           python_process.process.poll() is not None, "已终止 Python 进程")

    ended = _wait_rows(
        mysql_port, mysql_password,
        "SELECT run_id, state, ended_reason FROM task_runs WHERE run_id=%s",
        (source_run,),
        lambda rows: bool(rows) and rows[0]["state"] == "ended",
        timeout=120,
        label="等待 Java run 看门狗收口源 run",
    )
    _check(results, "source-run-ended", ended[0]["state"] == "ended",
           f"reason={ended[0].get('ended_reason')}")
    task_after_crash = _task_detail(client, task_id)
    _check(results, "task-stays-waiting", task_after_crash.get("status") == "waiting_input",
           f"status={task_after_crash.get('status')}")

    # ---------------- 重启 Python（同一 checkpoint/Redis） ----------------
    python_process = _start_python(python_port, python_env, temp, secrets_to_hide,
                                   log_name="python-restart.log")
    services.append(python_process)
    wait_health(health_client, f"{python_url}/health", python_process, args.ready_timeout)
    _check(results, "python-restarted", True)

    # ---------------- C1. H3-04 chaos：副作用未收口一律阻断 ----------------
    if args.chaos:
        def _assert_blocked(name: str, expected: str, insert_sql: str,
                            insert_params: Sequence[Any], cleanup_sql: str,
                            cleanup_params: Sequence[Any]) -> None:
            db_execute(mysql_port, mysql_password, insert_sql, insert_params)
            try:
                status, blocked_body = _recovery_call(
                    java_url, internal_key, task_id, source_run)
                message = str((blocked_body or {}).get("message") or "")
                _check(results, f"chaos-{name}-blocked",
                       status == 409 and expected in message,
                       f"http={status} msg={message[:70]}")
            finally:
                db_execute(mysql_port, mysql_password, cleanup_sql, cleanup_params)
            rows = db_query(
                mysql_port, mysql_password,
                "SELECT COUNT(*) AS cnt FROM task_run_recoveries WHERE task_id=%s",
                (task_id,))
            _check(results, f"chaos-{name}-no-recovery",
                   int(rows[0]["cnt"]) == 0, f"count={rows[0]['cnt']}")

        job_id = str(uuid.uuid4())
        idem = uuid.uuid4().hex + uuid.uuid4().hex
        args_hash = uuid.uuid4().hex + uuid.uuid4().hex
        job_insert = (
            "INSERT INTO harness_jobs (job_id,idempotency_key,task_id,run_id,user_id,"
            "tool,args_hash,args_preview,state,attempt_no,timeout_seconds)"
            " VALUES (%s,%s,%s,%s,%s,'shell_exec',%s,'',%s,0,900)")
        job_params = (job_id, idem, task_id, source_run, user_id, args_hash)
        _assert_blocked(
            "unknown-job", "UNKNOWN_JOB", job_insert, job_params + ("unknown",),
            "DELETE FROM harness_jobs WHERE job_id=%s", (job_id,))
        _assert_blocked(
            "nonterminal-job", "JOB_NOT_TERMINAL", job_insert, job_params + ("running",),
            "DELETE FROM harness_jobs WHERE job_id=%s", (job_id,))

        execution_id = str(uuid.uuid4())
        tool_params = (execution_id, uuid.uuid4().hex + uuid.uuid4().hex, task_id,
                       source_run, f"chaos-{uuid.uuid4().hex[:24]}",
                       uuid.uuid4().hex + uuid.uuid4().hex)
        _assert_blocked(
            "unknown-tool", "TOOLS_NOT_TERMINAL",
            "INSERT INTO tool_executions (execution_id,idempotency_key,task_id,run_id,"
            "step_order,tool_call_id,tool,args_hash,state)"
            " VALUES (%s,%s,%s,%s,0,%s,'shell_exec',%s,'unknown')",
            tool_params,
            "DELETE FROM tool_executions WHERE execution_id=%s", (execution_id,))

        request_id = f"chaos-{uuid.uuid4().hex}"[:64]
        approval_params = (request_id, task_id, task_id, user_id, agent_id,
                           source_run, uuid.uuid4().hex + uuid.uuid4().hex)
        _assert_blocked(
            "pending-approval", "PENDING_APPROVAL",
            "INSERT INTO tool_permission_requests (request_id,task_id,approval_task_id,"
            "user_id,agent_id,run_id,tool,args_hash,policy_version,status,expires_at)"
            " VALUES (%s,%s,%s,%s,%s,%s,'shell_exec',%s,'v1','requested',"
            "DATE_ADD(NOW(), INTERVAL 10 MINUTE))",
            approval_params,
            "DELETE FROM tool_permission_requests WHERE request_id=%s",
            (request_id,))

        db_execute(mysql_port, mysql_password,
                   "UPDATE task_mandates SET revoked_at=NOW() WHERE task_id=%s",
                   (task_id,))
        try:
            status, blocked_body = _recovery_call(
                java_url, internal_key, task_id, source_run)
            message = str((blocked_body or {}).get("message") or "")
            _check(results, "chaos-revoked-mandate-blocked",
                   status == 409 and "MANDATE_REVOKED" in message,
                   f"http={status} msg={message[:70]}")
        finally:
            db_execute(mysql_port, mysql_password,
                       "UPDATE task_mandates SET revoked_at=NULL WHERE task_id=%s",
                       (task_id,))
        rows = db_query(
            mysql_port, mysql_password,
            "SELECT COUNT(*) AS cnt FROM task_run_recoveries WHERE task_id=%s",
            (task_id,))
        _check(results, "chaos-revoked-mandate-no-recovery",
               int(rows[0]["cnt"]) == 0, f"count={rows[0]['cnt']}")

        runs_after_chaos = db_query(
            mysql_port, mysql_password,
            "SELECT COUNT(*) AS cnt FROM task_runs WHERE task_id=%s", (task_id,))
        _check(results, "chaos-no-target-run-created",
               int(runs_after_chaos[0]["cnt"]) == 1,
               f"runs={runs_after_chaos[0]['cnt']}")

    # ---------------- C2. 触发恢复（chaos 下并发双触发，恰好一次） ----------------
    if args.chaos:
        with concurrent.futures.ThreadPoolExecutor(max_workers=2) as pool:
            futures = [
                pool.submit(_recovery_call, java_url, internal_key, task_id, source_run)
                for _ in range(2)
            ]
            outcomes = [future.result() for future in futures]
        statuses = sorted(status for status, _ in outcomes)
        _check(results, "chaos-concurrent-one-winner",
               statuses.count(200) == 1 and any(s != 200 for s in statuses),
               f"statuses={statuses}")
        winner_body = next(body for status, body in outcomes if status == 200)
        response_status = 200
        body = winner_body
    else:
        response = httpx.post(
            f"{java_url}/api/v1/internal/recovery/run",
            headers={"X-Internal-Key": internal_key},
            json={"task_id": task_id, "source_run_id": source_run},
            timeout=60, trust_env=False,
        )
        response_status = response.status_code
        try:
            body = response.json()
        except ValueError:
            body = {}
    data = body.get("data") if isinstance(body, dict) else None
    data = data if isinstance(data, dict) else {}
    _check(results, "recovery-http-200", response_status == 200,
           f"http={response_status} body={str(body)[:160]}")
    recovery_id = str(data.get("recovery_id") or "")
    target_run = str(data.get("target_run_id") or "")
    _check(results, "recovery-allowed",
           bool((data.get("decision") or {}).get("allowed")),
           f"reason={(data.get('decision') or {}).get('reason_code')}")
    _check(results, "recovery-ids-present", bool(recovery_id) and bool(target_run)
           and target_run != source_run,
           f"recovery={recovery_id} target={target_run}")

    recovery_rows = _wait_rows(
        mysql_port, mysql_password,
        "SELECT recovery_id, status, source_run_id, target_run_id"
        " FROM task_run_recoveries WHERE recovery_id=%s",
        (recovery_id,),
        lambda rows: bool(rows) and rows[0]["status"] == "succeeded",
        timeout=30,
        label="等待 recovery succeeded",
    )
    _check(results, "recovery-succeeded", recovery_rows[0]["status"] == "succeeded",
           f"status={recovery_rows[0]['status']}")

    target_rows = _wait_rows(
        mysql_port, mysql_password,
        "SELECT run_id, state FROM task_runs WHERE run_id=%s",
        (target_run,),
        lambda rows: bool(rows) and rows[0]["state"] == "running",
        timeout=30,
        label="等待 target run running",
    )
    _check(results, "target-run-running", target_rows[0]["state"] == "running",
           f"state={target_rows[0]['state']}")

    def _has_event(event_type: str) -> bool:
        rows = db_query(mysql_port, mysql_password,
                        "SELECT COUNT(*) AS cnt FROM task_events"
                        " WHERE task_id=%s AND event_type=%s", (task_id, event_type))
        return bool(rows) and int(rows[0]["cnt"]) > 0

    deadline = time.monotonic() + 30
    while time.monotonic() < deadline and not (
            _has_event("run_recovery_requested") and _has_event("run_recovered")):
        time.sleep(0.5)
    _check(results, "event-run-recovery-requested", _has_event("run_recovery_requested"))
    _check(results, "event-run-recovered", _has_event("run_recovered"))

    restart_log = ""
    try:
        restart_log = (temp / "python-restart.log").read_text(encoding="utf-8", errors="replace")
    except OSError:
        pass
    _check(results, "python-rehang-logged",
           f"恢复重挂完成" in restart_log and target_run in restart_log,
           "日志含「恢复重挂完成」且带 target run")

    if args.chaos:
        recoveries = db_query(
            mysql_port, mysql_password,
            "SELECT COUNT(*) AS cnt FROM task_run_recoveries"
            " WHERE task_id=%s AND source_run_id=%s",
            (task_id, source_run))
        _check(results, "chaos-single-recovery-row",
               int(recoveries[0]["cnt"]) == 1, f"count={recoveries[0]['cnt']}")
        runs = db_query(
            mysql_port, mysql_password,
            "SELECT COUNT(*) AS cnt FROM task_runs WHERE task_id=%s", (task_id,))
        _check(results, "chaos-single-target-run",
               int(runs[0]["cnt"]) == 2, f"runs={runs[0]['cnt']}")
        for event_type in ("run_recovery_requested", "run_recovered"):
            rows = db_query(
                mysql_port, mysql_password,
                "SELECT COUNT(*) AS cnt FROM task_events"
                " WHERE task_id=%s AND event_type=%s", (task_id, event_type))
            _check(results, f"chaos-single-{event_type}",
                   int(rows[0]["cnt"]) == 1, f"count={rows[0]['cnt']}")
        _check(results, "chaos-single-rehang",
               restart_log.count("恢复重挂完成") == 1,
               f"count={restart_log.count('恢复重挂完成')}")

    if args.effect_resume:
        import sqlite3

        effects_db = temp / "effects.sqlite"
        resume_key = f"resume:{recovery_id}"
        deadline = time.monotonic() + 20
        effect_state = ""
        marker_state = ""
        marker_started = None
        while time.monotonic() < deadline:
            try:
                with sqlite3.connect(str(effects_db)) as conn:
                    row = conn.execute(
                        "SELECT state FROM effect WHERE kind='resume' AND key=?",
                        (resume_key,),
                    ).fetchone()
                    marker = conn.execute(
                        "SELECT state, graph_started_at FROM resume_marker"
                        " WHERE resume_key=?",
                        (resume_key,),
                    ).fetchone()
                effect_state = str(row[0]) if row else ""
                marker_state = str(marker[0]) if marker else ""
                marker_started = marker[1] if marker else None
            except sqlite3.Error:
                pass
            if effect_state == "done" and marker_state == "acked":
                break
            time.sleep(0.5)
        _check(results, "effect-resume-done", effect_state == "done",
               f"state={effect_state} key={resume_key}")
        _check(results, "effect-resume-graph-started-acked",
               marker_state == "acked" and marker_started is not None,
               f"marker={marker_state} started_at={marker_started}")

    # ---------------- D. 用户回复（确认计划）→ 续跑至 done ----------------
    response = client.post(f"/api/v1/tasks/{task_id}/confirm", json={
        "confirmed": True,
        "decision": "approve",
        "expected_plan_hash": plan_hash,
    })
    confirm_body = response.json() if response.status_code == 200 else {}
    _check(results, "confirm-http-200", response.status_code == 200,
           f"http={response.status_code} body={str(confirm_body)[:160]}")

    final = _wait_task_status(client, task_id, {"done", "error", "cancelled"}, 90,
                              "等待续跑终态")
    _check(results, "task-resumed-done", final.get("status") == "done",
           f"status={final.get('status')} error={final.get('error_message')}")

    final_target = _wait_rows(
        mysql_port, mysql_password,
        "SELECT run_id, state, ended_reason FROM task_runs WHERE run_id=%s",
        (target_run,),
        lambda rows: bool(rows) and rows[0]["state"] == "ended",
        timeout=30,
        label="等待 target run ended",
    )
    _check(results, "target-run-ended-completed",
           final_target[0]["state"] == "ended"
           and final_target[0]["ended_reason"] == "completed",
           f"reason={final_target[0].get('ended_reason')}")

    if args.chaos:
        # H3-04「唯一 op_id 恰好一次」：用真实工具账本幂等键证明重复上报只落一行。
        op_id = uuid.uuid4().hex + uuid.uuid4().hex
        args_hash = uuid.uuid4().hex + uuid.uuid4().hex
        ledger_body = {
            "task_id": task_id,
            "run_id": source_run,
            "step_order": 1,
            "tool_call_id": f"chaos-{op_id[:16]}",
            "tool": "file_read",
            "idempotency_key": op_id,
            "args_hash": args_hash,
            "args_preview": "",
            "retry_mode": "never",
            "max_attempts": 1,
        }
        first = httpx.post(
            f"{java_url}/api/v1/internal/tool-executions",
            headers={"X-Internal-Key": internal_key}, json=ledger_body,
            timeout=30, trust_env=False)
        second = httpx.post(
            f"{java_url}/api/v1/internal/tool-executions",
            headers={"X-Internal-Key": internal_key}, json=ledger_body,
            timeout=30, trust_env=False)
        first_data = (first.json().get("data") or {}) if first.status_code == 200 else {}
        second_data = (second.json().get("data") or {}) if second.status_code == 200 else {}
        ledger_rows = db_query(
            mysql_port, mysql_password,
            "SELECT COUNT(*) AS cnt FROM tool_executions WHERE idempotency_key=%s",
            (op_id,))
        _check(results, "chaos-tool-ledger-op-id-once",
               first.status_code == 200 and second.status_code == 200
               and first_data.get("execution_id")
               and first_data.get("execution_id") == second_data.get("execution_id")
               and int(ledger_rows[0]["cnt"]) == 1,
               f"http={first.status_code}/{second.status_code} "
               f"rows={ledger_rows[0]['cnt']}")

    if args.chaos and args.effect_resume:
        import sqlite3

        # 外部 sink 故障注入：模拟「graph_started 后崩溃」。注入一条 pending resume
        # Effect + 已 started marker，重启 Python；drain 只能置 dead，绝不能再次重挂。
        effects_db = temp / "effects.sqlite"
        token = f"chaos-{uuid.uuid4().hex}"
        chaos_key = f"resume:{token}"
        compensated_recovery = str(uuid.uuid4())
        compensated_source = str(uuid.uuid4())
        compensated_target = str(uuid.uuid4())
        compensated_key = f"resume:{compensated_recovery}"
        now_ms = int(time.time() * 1000)
        # 模拟 Java 已补偿：recovery=failed，target run 不存在；pre-start Effect 不得重放。
        db_execute(
            mysql_port, mysql_password,
            "INSERT INTO task_run_recoveries (recovery_id,task_id,user_id,source_run_id,"
            "target_run_id,reason,policy,status,dedup_key,attempts,last_error)"
            " VALUES (%s,%s,%s,%s,%s,'chaos','waiting_input_rehang','failed',%s,0,"
            "'chaos_compensated')",
            (compensated_recovery, task_id, user_id, compensated_source,
             compensated_target, uuid.uuid4().hex + uuid.uuid4().hex),
        )
        python_process.stop()
        with sqlite3.connect(str(effects_db)) as conn:
            for key, token_value, src, tgt, started in (
                (chaos_key, token, source_run, target_run, True),
                (compensated_key, compensated_recovery, compensated_source,
                 compensated_target, False),
            ):
                seq = int(conn.execute(
                    "SELECT COALESCE(MAX(seq),0)+1 FROM effect").fetchone()[0])
                payload = json.dumps({
                    "task_id": task_id,
                    "source_run_id": src,
                    "target_run_id": tgt,
                    "resume_token": token_value,
                }, ensure_ascii=False)
                conn.execute(
                    "INSERT OR REPLACE INTO effect (kind,key,payload,state,attempts,"
                    "due_at,last_error,created_at,updated_at,seq,generation,quiet,"
                    "dead_replays) VALUES ('resume',?,?,'pending',0,?,NULL,?,?,?,1,0,0)",
                    (key, payload, now_ms, now_ms, now_ms, seq))
                conn.execute(
                    "INSERT OR REPLACE INTO resume_marker (resume_key,task_id,"
                    "source_run_id,target_run_id,state,graph_started_at,claimed_at,"
                    "acked_at,last_error,updated_at)"
                    " VALUES (?,?,?,?,?,?,?,NULL,NULL,?)",
                    (key, task_id, src, tgt,
                     "graph_started" if started else "claimed",
                     now_ms if started else None, now_ms, now_ms))
            conn.commit()
        python_process = _start_python(python_port, python_env, temp, secrets_to_hide,
                                       log_name="python-chaos-replay.log")
        services.append(python_process)
        wait_health(health_client, f"{python_url}/health", python_process, args.ready_timeout)
        deadline = time.monotonic() + 25
        effect_states: dict[str, str] = {}
        marker_states: dict[str, str] = {}
        while time.monotonic() < deadline:
            with sqlite3.connect(str(effects_db)) as conn:
                rows = conn.execute(
                    "SELECT key, state FROM effect WHERE kind='resume'"
                    " AND key IN (?,?)", (chaos_key, compensated_key)).fetchall()
                markers = conn.execute(
                    "SELECT resume_key, state FROM resume_marker"
                    " WHERE resume_key IN (?,?)", (chaos_key, compensated_key)).fetchall()
            effect_states = {str(k): str(v) for k, v in rows}
            marker_states = {str(k): str(v) for k, v in markers}
            if (effect_states.get(chaos_key) == "dead"
                    and effect_states.get(compensated_key) == "dead"):
                break
            time.sleep(0.5)
        try:
            replay_log = (temp / "python-chaos-replay.log").read_text(
                encoding="utf-8", errors="replace")
        except OSError:
            replay_log = ""
        rehang_count = replay_log.count("恢复重挂完成")
        _check(results, "chaos-after-started-no-replay",
               effect_states.get(chaos_key) == "dead"
               and marker_states.get(chaos_key) == "graph_started"
               and rehang_count == 0,
               f"effect={effect_states.get(chaos_key)} "
               f"marker={marker_states.get(chaos_key)} rehang={rehang_count}")
        _check(results, "chaos-pre-start-compensated-skipped",
               effect_states.get(compensated_key) == "dead"
               and marker_states.get(compensated_key) == "skipped"
               and rehang_count == 0,
               f"effect={effect_states.get(compensated_key)} "
               f"marker={marker_states.get(compensated_key)}")

    # 清理测试数据（保留 task_events/recovery 作为审计？门禁容器整体销毁，无需清理）
    passed = sum(1 for _, ok, _ in results if ok)
    failed = len(results) - passed
    print(f"\nH3 RESULT PASS={passed} FAIL={failed}", flush=True)
    print(f"DURATION={time.monotonic() - started_at:.1f}s", flush=True)
    if failed:
        print("FAILED=" + ",".join(name for name, ok, _ in results if not ok), flush=True)
        for service in services:
            print(f"--- {service.name} tail ---", flush=True)
            print(service.tail(50), flush=True)
    client.close()
    health_client.close()
    return 0 if failed == 0 else 1


def main(argv: Sequence[str] | None = None) -> int:
    try:
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    except Exception:  # noqa: BLE001 - 旧终端不支持时保持默认
        pass
    args = parse_args(argv)
    temp = Path(tempfile.mkdtemp(prefix="verbot-h3-recovery-"))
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
    except Exception as exc:  # noqa: BLE001 - 门禁顶层兜底，保留类型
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