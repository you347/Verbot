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
        "TOOL_EXEC_LEDGER_ENABLED": "false",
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

    # ---------------- C. 触发恢复（真实 Java → Python 重挂） ----------------
    response = httpx.post(
        f"{java_url}/api/v1/internal/recovery/run",
        headers={"X-Internal-Key": internal_key},
        json={"task_id": task_id, "source_run_id": source_run},
        timeout=60, trust_env=False,
    )
    body = response.json() if response.headers.get("content-type", "").startswith(
        "application/json") else {}
    data = body.get("data") if isinstance(body, dict) else None
    data = data if isinstance(data, dict) else {}
    _check(results, "recovery-http-200", response.status_code == 200,
           f"http={response.status_code} body={str(body)[:160]}")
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