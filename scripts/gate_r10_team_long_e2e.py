#!/usr/bin/env python3
"""R-10 团队长任务真实 E2E（隔离 MySQL/Redis/Java/Python）。

默认模式保持 Java run 看门狗 90s 阈值，真实跑超过 120s；用于暴露团队父任务
没有 run 心跳时，排队子任务被误收口的问题。另可用
``--run-watchdog-stale-seconds 600`` 做“仅放宽排队 run 阈值”的受控对照，明确标注。

脚本从不连接宿主 3307/6380/8000/8082，也不读取现有 .env 密钥；所有开关只注入
本次临时进程。MySQL/Redis 使用随机端口与一次性容器，测试用户、workspace、
checkpoint/effect 数据库均在临时目录，结束后删除容器、进程与目录。

模型侧使用本机 OpenAI 兼容受控 stub：慢成员连续 3 次 file_read（每次默认 42s），
因此是真实墙钟 >120s，不是伪造数据库时间。产品代码不修改；失败只汇总报告。
"""

from __future__ import annotations

import argparse
import base64
import bcrypt
import json
import os
import secrets
import shutil
import socket
import sqlite3
import subprocess
import sys
import tempfile
import threading
import time
import uuid
from dataclasses import dataclass, field
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any, Iterable, Mapping, Sequence

import httpx
import pymysql
import redis
from cryptography.hazmat.primitives.ciphers.aead import AESGCM

REPO = Path(__file__).resolve().parents[1]
AI_DIR = REPO / "ai-python"
JAVA_POM = REPO / "backend-java" / "pom.xml"
DATABASE_DIR = REPO / "database"
TERMINAL_TASK_STATES = frozenset({"done", "error", "cancelled", "timeout"})
SAFE_ENV_KEYS = (
    "SystemRoot", "WINDIR", "COMSPEC", "PATHEXT", "PATH", "HOME", "USERPROFILE",
    "LOCALAPPDATA", "APPDATA", "TEMP", "TMP", "LANG", "LC_ALL", "TZ",
)
SECRET_ENV_KEYS = (
    "DASHSCOPE_API_KEY", "KWEY_AGENT_TOKEN", "QQ_Mail", "VERBOT_MAIL_AUTH_CODE",
    "VERBOT_MAIL_PASSWORD", "JWT_SECRET", "VERBOT_INTERNAL_KEY", "INTERNAL_KEY",
    "API_KEY_SECRET", "VERBOT_API_KEY_AES_KEY", "MYSQL_PASSWORD", "REDIS_PASSWORD",
)


class GateError(RuntimeError):
    """门禁失败；文案由调用方脱敏后输出。"""


@dataclass
class CheckLog:
    items: list[tuple[str, bool, str]] = field(default_factory=list)

    def check(self, name: str, condition: bool, detail: str = "") -> bool:
        self.items.append((name, bool(condition), detail))
        print(f"[{'PASS' if condition else 'FAIL'}] {name} {detail}".rstrip(), flush=True)
        return bool(condition)

    @property
    def failed(self) -> list[str]:
        return [name for name, ok, _ in self.items if not ok]

    def summary(self, duration: float) -> None:
        passed = sum(ok for _, ok, _ in self.items)
        failed = len(self.items) - passed
        print(
            f"RESULT PASS={passed} FAIL={failed} DURATION={duration:.1f}s",
            flush=True,
        )
        if self.failed:
            print("FAILED=" + ",".join(self.failed), flush=True)


def redact(value: Any, secrets_to_hide: Iterable[str]) -> str:
    text = str(value)
    for secret in sorted({s for s in secrets_to_hide if s}, key=len, reverse=True):
        text = text.replace(secret, "<redacted>")
    return text


def safe_child_env(overrides: Mapping[str, str]) -> dict[str, str]:
    env = {key: os.environ[key] for key in SAFE_ENV_KEYS if key in os.environ}
    env.update({"NO_PROXY": "127.0.0.1,localhost", "no_proxy": "127.0.0.1,localhost",
                "PYTHONUTF8": "1", "PYTHONIOENCODING": "utf-8"})
    env.update({key: str(value) for key, value in overrides.items()})
    return env


def free_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        sock.bind(("127.0.0.1", 0))
        return int(sock.getsockname()[1])


def copy_fresh_schema(init_dir: Path) -> list[str]:
    """ consolidated schema 已含当前迁移；只复制 schema/seed，避免重放 ALTER。"""
    init_dir.mkdir(parents=True, exist_ok=True)
    copied: list[str] = []
    for index, name in enumerate(("schema.sql", "seed.sql"), start=1):
        source = DATABASE_DIR / name
        if not source.is_file():
            raise GateError(f"缺少数据库初始化文件：{source.name}")
        target = init_dir / f"{index:02d}-{name}"
        shutil.copyfile(source, target)
        copied.append(target.name)
    return copied


def build_team_plan(agent_id: int, marker: str) -> dict[str, Any]:
    return {
        "version": "team_plan_v1",
        "brief": f"{marker}：验证真实长团队任务、同 Agent 串行与终态治理。",
        "members": [
            {
                "key": "slow", "role": "slow_worker", "agent_id": agent_id,
                "description": f"{marker} R10LONGSLOW：读取 r10-input.txt 三次后给出慢成员结论。",
                "depends_on": [], "budget": 10000,
                "tool_allowlist": ["file_read"], "permission_mode": "read_only",
                "isolation": "shared", "critical": True,
            },
            {
                "key": "fast", "role": "fast_worker", "agent_id": agent_id,
                "description": f"{marker} R10LONGFAST：等待 slow 完成后给出快成员结论。",
                "depends_on": ["slow"], "budget": 10000,
                "tool_allowlist": ["file_read"], "permission_mode": "read_only",
                "isolation": "shared", "critical": True,
            },
        ],
    }


class ControlledLLM:
    """本机 OpenAI 兼容 stub；只替代模型延迟，不替换 Java/Python/DB/Redis。"""

    def __init__(self, workspace: Path, slow_turn_seconds: float) -> None:
        self.workspace = workspace
        self.slow_turn_seconds = slow_turn_seconds
        self._lock = threading.Lock()
        self.events: list[dict[str, Any]] = []
        self.active: dict[str, int] = {}
        self.peak: dict[str, int] = {}

    @staticmethod
    def _tool_names(tools: Any) -> list[str]:
        names: list[str] = []
        for item in tools or []:
            if isinstance(item, Mapping):
                function = item.get("function") or item
                if isinstance(function, Mapping) and function.get("name"):
                    names.append(str(function["name"]))
        return names

    @staticmethod
    def _marker(messages: Any) -> str:
        for message in reversed(list(messages or [])):
            if not isinstance(message, Mapping):
                continue
            content = message.get("content")
            if isinstance(content, list):
                content = " ".join(str(part) for part in content)
            text = str(content or "")
            if "R10LONGSLOW" in text:
                return "slow"
            if "R10LONGFAST" in text:
                return "fast"
        return "unknown"

    def response_for(self, messages: Any, tools: Any) -> tuple[dict[str, Any], str, int, float]:
        names = self._tool_names(tools)
        marker = self._marker(messages)
        tool_messages = sum(
            1 for message in messages or []
            if isinstance(message, Mapping) and message.get("role") == "tool"
        )
        if any("IntentLLMOutput" in name for name in names):
            target = next(name for name in names if "IntentLLMOutput" in name)
            arguments = {
                "command_mode": "goal", "intent": "file_read", "confidence": 0.99,
                "suggested_skills": ["file_read"], "reasoning": "controlled e2e",
            }
            return self._tool_call(target, arguments), "intent", 0, 0.0
        if marker == "slow" and "file_read" in names and tool_messages < 3:
            arguments = {"path": str(self.workspace / "r10-input.txt")}
            return self._tool_call("file_read", arguments), marker, tool_messages, self.slow_turn_seconds
        content = "R10_SLOW_OK" if marker == "slow" else "R10_FAST_OK"
        return {"role": "assistant", "content": content}, marker, tool_messages, 0.0

    @staticmethod
    def _tool_call(name: str, arguments: Mapping[str, Any]) -> dict[str, Any]:
        return {
            "role": "assistant", "content": None,
            "tool_calls": [{
                "id": f"call_{uuid.uuid4().hex[:12]}", "type": "function",
                "function": {"name": name, "arguments": json.dumps(arguments, ensure_ascii=False)},
            }],
        }

    def begin(self, marker: str, phase: int) -> float:
        with self._lock:
            self.active[marker] = self.active.get(marker, 0) + 1
            self.peak[marker] = max(self.peak.get(marker, 0), self.active[marker])
            started = time.monotonic()
            self.events.append({"marker": marker, "phase": phase, "event": "start", "at": started})
            return started

    def end(self, marker: str, phase: int, started: float) -> None:
        with self._lock:
            self.active[marker] = max(0, self.active.get(marker, 1) - 1)
            self.events.append({"marker": marker, "phase": phase, "event": "end", "at": time.monotonic()})
        _ = started

    def handler(self) -> type[BaseHTTPRequestHandler]:
        stub = self

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, _format: str, *args: Any) -> None:
                return

            def do_POST(self) -> None:  # noqa: N802 - BaseHTTPRequestHandler API
                if self.path != "/v1/chat/completions":
                    self.send_error(404)
                    return
                try:
                    length = int(self.headers.get("Content-Length", "0"))
                    payload = json.loads(self.rfile.read(length) or b"{}")
                    message, marker, phase, delay = stub.response_for(
                        payload.get("messages"), payload.get("tools")
                    )
                    started = stub.begin(marker, phase)
                    if delay:
                        time.sleep(delay)
                    stub.end(marker, phase, started)
                    body = {
                        "id": f"chatcmpl-{uuid.uuid4().hex}", "object": "chat.completion",
                        "created": int(time.time()), "model": str(payload.get("model") or "r10-stub"),
                        "choices": [{"index": 0, "message": message,
                                     "finish_reason": "tool_calls" if message.get("tool_calls") else "stop"}],
                        "usage": {"prompt_tokens": 8, "completion_tokens": 8, "total_tokens": 16},
                    }
                    encoded = json.dumps(body, ensure_ascii=False).encode("utf-8")
                    self.send_response(200)
                    self.send_header("Content-Type", "application/json")
                    self.send_header("Content-Length", str(len(encoded)))
                    self.end_headers()
                    self.wfile.write(encoded)
                except (BrokenPipeError, ConnectionResetError):
                    return
                except Exception:  # noqa: BLE001 - stub 不向日志吐请求/密钥
                    self.send_error(500)

        return Handler

    def start(self) -> tuple[ThreadingHTTPServer, threading.Thread]:
        server = ThreadingHTTPServer(("127.0.0.1", 0), self.handler())
        thread = threading.Thread(target=server.serve_forever, name="r10-llm-stub", daemon=True)
        thread.start()
        return server, thread

    def marker_events(self, marker: str) -> list[dict[str, Any]]:
        with self._lock:
            return [dict(event) for event in self.events if event["marker"] == marker]


class ServiceProcess:
    def __init__(self, name: str, command: Sequence[str], *, env: Mapping[str, str],
                 cwd: Path, log_path: Path, secrets_to_hide: Iterable[str]) -> None:
        self.name = name
        self.command = list(command)
        self.env = dict(env)
        self.cwd = cwd
        self.log_path = log_path
        self.secrets_to_hide = tuple(secrets_to_hide)
        self.process: subprocess.Popen[bytes] | None = None
        self._log: Any = None

    def start(self) -> None:
        self._log = self.log_path.open("wb")
        kwargs: dict[str, Any] = {}
        if os.name == "nt":
            kwargs["creationflags"] = subprocess.CREATE_NEW_PROCESS_GROUP
        self.process = subprocess.Popen(
            self.command, cwd=str(self.cwd), env=self.env,
            stdout=self._log, stderr=subprocess.STDOUT, **kwargs,
        )

    def stop(self) -> None:
        process = self.process
        if process is not None and process.poll() is None:
            process.terminate()
            try:
                process.wait(timeout=12)
            except subprocess.TimeoutExpired:
                if os.name == "nt":
                    subprocess.run(
                        ["taskkill", "/PID", str(process.pid), "/T", "/F"],
                        capture_output=True, timeout=15,
                    )
                else:
                    process.kill()
                try:
                    process.wait(timeout=10)
                except subprocess.TimeoutExpired:
                    pass
        if self._log is not None:
            self._log.close()
            self._log = None

    def tail(self, lines: int = 35) -> str:
        try:
            content = self.log_path.read_text(encoding="utf-8", errors="replace")
        except OSError:
            return ""
        return redact("\n".join(content.splitlines()[-lines:]), self.secrets_to_hide)


def run_command(command: Sequence[str], *, env: Mapping[str, str] | None = None,
                cwd: Path | None = None, timeout: float = 120) -> subprocess.CompletedProcess[str]:
    try:
        return subprocess.run(
            list(command), cwd=str(cwd) if cwd else None, env=dict(env) if env else None,
            capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=timeout,
        )
    except (OSError, subprocess.TimeoutExpired) as exc:
        raise GateError(f"命令不可用：{command[0]}（{type(exc).__name__}）") from exc


def docker_run(name: str, image: str, env_file: Path, mount: str | None = None,
               command: Sequence[str] = ()) -> str:
    args = ["docker", "run", "-d", "--name", name, "--env-file", str(env_file)]
    if mount:
        args += ["-v", f"{mount}:/docker-entrypoint-initdb.d:ro"]
    args += ["-p", "127.0.0.1::3306" if image.startswith("mysql:") else "127.0.0.1::6379",
             image, *command]
    result = run_command(args, timeout=180)
    if result.returncode != 0:
        # env-file 可能含临时口令；Docker stderr 原样回显存在泄漏风险，统一省略。
        raise GateError("隔离容器启动失败（Docker stderr 已省略）")
    return result.stdout.strip()


def docker_port(name: str, container_port: str) -> int:
    result = run_command(["docker", "port", name, container_port], timeout=30)
    if result.returncode != 0 or not result.stdout.strip():
        raise GateError(f"读取隔离容器端口失败：{name}")
    return int(result.stdout.strip().splitlines()[-1].rsplit(":", 1)[1])


def docker_remove(name: str) -> None:
    run_command(["docker", "rm", "-f", name], timeout=45)


def mysql_connection(port: int, password: str) -> pymysql.Connection:
    return pymysql.connect(
        host="127.0.0.1", port=port, user="root", password=password, database="verbot",
        charset="utf8mb4", autocommit=True, cursorclass=pymysql.cursors.DictCursor,
        connect_timeout=3, read_timeout=15, write_timeout=15,
    )


def db_query(port: int, password: str, sql: str, params: Sequence[Any] = ()) -> list[dict[str, Any]]:
    connection = mysql_connection(port, password)
    try:
        with connection.cursor() as cursor:
            cursor.execute(sql, params)
            return list(cursor.fetchall())
    finally:
        connection.close()


def db_execute(port: int, password: str, sql: str, params: Sequence[Any] = ()) -> int:
    connection = mysql_connection(port, password)
    try:
        with connection.cursor() as cursor:
            affected = cursor.execute(sql, params)
            connection.commit()
            return int(affected)
    finally:
        connection.close()


def wait_mysql(port: int, password: str, timeout: float = 150) -> None:
    deadline = time.monotonic() + timeout
    last_error = "未返回就绪行"
    while time.monotonic() < deadline:
        try:
            rows = db_query(
                port, password,
                "SELECT (SELECT COUNT(*) FROM users WHERE username='demo') AS demo_users,"
                " (SELECT COUNT(*) FROM information_schema.columns"
                "   WHERE table_schema='verbot' AND table_name='agent_goals'"
                "   AND column_name='loop_state_json') AS current_schema",
            )
            last_error = str(rows)
            if rows and int(rows[0]["demo_users"]) == 1 and int(rows[0]["current_schema"]) == 1:
                return
        except Exception as exc:  # noqa: BLE001 - 容器初始化期间连接拒绝/表未就绪
            last_error = type(exc).__name__
        time.sleep(1)
    raise GateError(f"隔离 MySQL 初始化超时：last={last_error}")


def encrypt_api_key(plaintext: str, key: bytes) -> str:
    iv = os.urandom(12)
    return base64.b64encode(iv + AESGCM(key).encrypt(iv, plaintext.encode("utf-8"), None)).decode("ascii")


def seed_test_user(port: int, mysql_password: str, workspace: Path,
                   aes_key: bytes, dummy_api_key: str, marker: str) -> dict[str, Any]:
    username = f"r10_{uuid.uuid4().hex[:12]}"
    password = secrets.token_urlsafe(24)
    password_hash = bcrypt.hashpw(password.encode("utf-8"), bcrypt.gensalt(rounds=4)).decode("ascii")
    phone = "199" + uuid.uuid4().hex[:8]
    email = f"{username}@example.invalid"
    encrypted = encrypt_api_key(dummy_api_key, aes_key)
    db_execute(
        port, mysql_password,
        "UPDATE users SET username=%s,password_hash=%s,phone=%s,email=%s,status=1,is_deleted=0"
        " WHERE username='demo'",
        (username, password_hash, phone, email),
    )
    user = db_query(port, mysql_password, "SELECT id FROM users WHERE username=%s", (username,))[0]
    user_id = int(user["id"])
    db_execute(
        port, mysql_password,
        "UPDATE api_keys SET encrypted_key=%s,alias=%s,key_mask='r10-****',model_name='r10-stub',"
        "is_active=1 WHERE user_id=%s",
        (encrypted, marker, user_id),
    )
    workspace_json = json.dumps([str(workspace)], ensure_ascii=False)
    db_execute(
        port, mysql_password,
        "UPDATE agent_configs SET name=%s,role_description='R10 isolated E2E agent',"
        "system_prompt='严格按任务要求调用 file_read；不要访问工作区之外。',"
        "model_name='r10-stub',max_turns=4,memory_enabled=0,workspace_path=%s,status='idle',"
        "is_deleted=0 WHERE user_id=%s",
        (marker, str(workspace), user_id),
    )
    agent = db_query(port, mysql_password, "SELECT id FROM agent_configs WHERE user_id=%s", (user_id,))[0]
    agent_id = int(agent["id"])
    db_execute(port, mysql_password, "DELETE FROM agent_skills WHERE agent_id=%s", (agent_id,))
    db_execute(
        port, mysql_password,
        "INSERT INTO agent_skills(agent_id,skill_id) SELECT %s,id FROM skills WHERE skill_code='file_read'",
        (agent_id,),
    )
    db_execute(
        port, mysql_password,
        "UPDATE user_settings SET tts_enabled=0,workspace_paths=%s WHERE user_id=%s",
        (workspace_json, user_id),
    )
    return {"username": username, "password": password, "user_id": user_id, "agent_id": agent_id}


def build_java(repo_log: Path) -> Path:
    maven = shutil.which("mvn") or "mvn"
    result = run_command(
        [maven, "-q", "-f", str(JAVA_POM), "-DskipTests", "package"],
        cwd=REPO, timeout=600,
    )
    repo_log.write_text(result.stdout + result.stderr, encoding="utf-8", errors="replace")
    if result.returncode != 0:
        raise GateError("Java 构建失败（详见脱敏日志尾部）")
    candidates = [
        path for path in (JAVA_POM.parent / "target").glob("verbot-backend-*.jar")
        if not path.name.endswith(".original")
    ]
    if not candidates:
        raise GateError("Java 构建未产出可执行 jar")
    return max(candidates, key=lambda path: path.stat().st_mtime)


def wait_health(client: httpx.Client, url: str, process: ServiceProcess, timeout: float = 120) -> None:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if process.process is not None and process.process.poll() is not None:
            raise GateError(f"{process.name} 提前退出\n{process.tail()}")
        try:
            response = client.get(url, timeout=2)
            if response.status_code == 200:
                return
        except httpx.HTTPError:
            pass
        time.sleep(0.5)
    raise GateError(f"{process.name} 健康检查超时\n{process.tail()}")


def api_data(response: httpx.Response, operation: str) -> dict[str, Any]:
    if response.status_code != 200:
        raise GateError(f"{operation} HTTP={response.status_code} body={response.text[:500]}")
    try:
        body = response.json()
    except ValueError as exc:
        raise GateError(f"{operation} 响应不是 JSON") from exc
    if not isinstance(body, dict) or body.get("code") != 200 or not isinstance(body.get("data"), dict):
        raise GateError(f"{operation} 业务响应失败：{str(body)[:500]}")
    return body["data"]


def create_task(client: httpx.Client, headers: Mapping[str, str], agent_id: int,
                workspace: Path, marker: str, *, control: bool = False) -> int:
    payload = {
        "agent_id": agent_id,
        "input_text": f"{marker} R10CONTROL 普通超时对照任务" if control else f"{marker} 团队长任务",
        "input_type": "text", "command_mode": "goal", "workspace_path": str(workspace),
        "token_budget": 100000,
    }
    response = client.post("/api/v1/tasks", headers=headers, json=payload, timeout=30)
    return int(api_data(response, "create-task")["task_id"])


def redis_snapshot(client: redis.Redis, user_id: int, agent_id: int,
                   task_ids: Sequence[int]) -> dict[str, Any]:
    key = f"agent:status:{user_id}:{agent_id}"
    return {
        "hash": client.hgetall(key), "ttl": int(client.ttl(key)),
        "breadcrumbs": {task_id: int(client.exists(f"orchestrator:ctx:{task_id}")) for task_id in task_ids},
    }


def checkpoint_counts(path: Path, task_ids: Sequence[int]) -> dict[str, int]:
    if not path.exists():
        return {str(task_id): 0 for task_id in task_ids}
    thread_ids = [
        thread_id
        for task_id in task_ids
        for thread_id in (f"task:{task_id}", f"task:{task_id}:worker")
    ]
    try:
        # 注意：sqlite3.Connection 的上下文管理器只提交事务、不关闭连接。
        # 用 with 会在本进程留下句柄，Windows 上随后 rmtree 会因占用删除失败。
        connection = sqlite3.connect(str(path), timeout=2)
        try:
            rows = connection.execute(
                "SELECT thread_id,COUNT(*) FROM checkpoints WHERE thread_id IN (%s) GROUP BY thread_id"
                % ",".join("?" for _ in thread_ids),
                tuple(thread_ids),
            ).fetchall()
        finally:
            connection.close()
    except sqlite3.Error:
        return {str(task_id): -1 for task_id in task_ids}
    counts = {str(task_id): 0 for task_id in task_ids}
    for thread_id, count in rows:
        task_id = str(thread_id).removeprefix("task:").removesuffix(":worker")
        counts[task_id] = counts.get(task_id, 0) + int(count)
    return counts


def task_snapshot(port: int, password: str, parent_id: int,
                  child_ids: Sequence[int]) -> dict[str, Any]:
    placeholders = ",".join(["%s"] * (len(child_ids) + 1))
    tasks = db_query(
        port, password,
        f"SELECT id,status,updated_at,result_summary,error_message FROM tasks"
        f" WHERE id IN ({placeholders}) ORDER BY id",
        (parent_id, *child_ids),
    )
    runs = db_query(
        port, password,
        f"SELECT task_id,run_id,state,ended_reason,heartbeat_at,started_at FROM task_runs"
        f" WHERE task_id IN ({placeholders}) ORDER BY task_id,attempt_no",
        (parent_id, *child_ids),
    )
    return {"tasks": {int(row["id"]): row for row in tasks}, "runs": runs}


def run_e2e(args: argparse.Namespace, report: CheckLog, temp: Path,
            secrets_to_hide: list[str], services: list[ServiceProcess],
            containers: list[str], stub_holder: list[Any]) -> int:
    marker = f"R10-E2E-{uuid.uuid4().hex[:10]}"
    workspace = temp / "workspace"
    workspace.mkdir(parents=True, exist_ok=True)
    (workspace / "r10-input.txt").write_text("R10 isolated checkpoint fixture\n", encoding="utf-8")
    init_dir = temp / "mysql-init"
    copied = copy_fresh_schema(init_dir)
    print(f"[INFO] isolated_init={','.join(copied)} marker={marker}", flush=True)

    mysql_password = secrets.token_urlsafe(24)
    redis_password = secrets.token_urlsafe(24)
    internal_key = secrets.token_urlsafe(32)
    jwt_secret = secrets.token_hex(32)
    aes_key = os.urandom(32)
    dummy_api_key = f"r10-dummy-{uuid.uuid4().hex}"
    secrets_to_hide.extend([
        mysql_password, redis_password, internal_key, jwt_secret, aes_key.hex(), dummy_api_key,
    ])

    mysql_env = temp / "mysql.env"
    mysql_env.write_text(
        f"MYSQL_ROOT_PASSWORD={mysql_password}\nMYSQL_DATABASE=verbot\nTZ=Asia/Shanghai\n",
        encoding="utf-8",
    )
    mysql_name = f"verbot-r10-mysql-{uuid.uuid4().hex[:10]}"
    containers.append(mysql_name)
    docker_run(mysql_name, "mysql:8.0", mysql_env, str(init_dir),
               ["--character-set-server=utf8mb4", "--collation-server=utf8mb4_unicode_ci",
                "--default-authentication-plugin=mysql_native_password"])
    mysql_port = docker_port(mysql_name, "3306/tcp")
    wait_mysql(mysql_port, mysql_password)
    print(f"[INFO] mysql_ready isolated_port={mysql_port}", flush=True)

    redis_env = temp / "redis.env"
    redis_env.write_text(f"REDIS_PASSWORD={redis_password}\nTZ=Asia/Shanghai\n", encoding="utf-8")
    redis_name = f"verbot-r10-redis-{uuid.uuid4().hex[:10]}"
    containers.append(redis_name)
    docker_run(redis_name, "redis/redis-stack:latest", redis_env,
               command=["sh", "-c", 'exec redis-stack-server --requirepass "$REDIS_PASSWORD"'])
    redis_port = docker_port(redis_name, "6379/tcp")
    redis_client = redis.Redis(
        host="127.0.0.1", port=redis_port, password=redis_password,
        decode_responses=True, socket_timeout=3, socket_connect_timeout=3,
    )
    deadline = time.monotonic() + 60
    while True:
        try:
            if redis_client.ping():
                break
        except redis.RedisError:
            if time.monotonic() >= deadline:
                raise GateError("隔离 Redis 启动超时")
            time.sleep(0.5)
    print(f"[INFO] redis_ready isolated_port={redis_port}", flush=True)

    credentials = seed_test_user(
        mysql_port, mysql_password, workspace, aes_key, dummy_api_key, marker,
    )
    secrets_to_hide.append(credentials["password"])
    user_id = int(credentials["user_id"])
    agent_id = int(credentials["agent_id"])
    print(f"[INFO] test_user_ready user_id={user_id} agent_id={agent_id} workspace=temp", flush=True)

    stub = ControlledLLM(workspace, args.slow_turn_seconds)
    stub_server, stub_thread = stub.start()
    stub_holder[:] = [stub_server, stub_thread]
    stub_port = int(stub_server.server_address[1])
    java_port = free_port()
    python_port = free_port()

    java_env = safe_child_env({
        "SERVER_PORT": str(java_port), "MYSQL_HOST": "127.0.0.1", "MYSQL_PORT": str(mysql_port),
        "MYSQL_DATABASE": "verbot", "MYSQL_USERNAME": "root", "MYSQL_PASSWORD": mysql_password,
        "REDIS_HOST": "127.0.0.1", "REDIS_PORT": str(redis_port), "REDIS_PASSWORD": redis_password,
        "PYTHON_BASE_URL": f"http://127.0.0.1:{python_port}",
        "JWT_SECRET": jwt_secret, "VERBOT_INTERNAL_KEY": internal_key, "API_KEY_SECRET": aes_key.hex(),
        "VERBOT_TEAM_ENABLED": "true", "VERBOT_WORKSPACE_ALLOWED_ROOTS": str(temp),
        "VERBOT_FILE_UPLOAD_DIR": str(temp / "uploads"),
        "VERBOT_TASK_WATCHDOG_STALE_MINUTES": "1",
        "VERBOT_TASK_WATCHDOG_SCAN_INTERVAL_MS": "1000",
        "VERBOT_TASK_WATCHDOG_INITIAL_DELAY_MS": "1000",
        "VERBOT_TASK_RUN_WATCHDOG_STALE_SECONDS": str(args.run_watchdog_stale_seconds),
        "VERBOT_TASK_RUN_WATCHDOG_SCAN_INTERVAL_MS": "1000",
        "VERBOT_TASK_RUN_WATCHDOG_INITIAL_DELAY_MS": "1000",
        "VERBOT_TASK_DISPATCH_SCANNER_ENABLED": "false",
        "VERBOT_AUTONOMY_ENABLED": "false", "VERBOT_AUTONOMY_SCHEDULER_ENABLED": "false",
        "VERBOT_HARNESS_JOBS_ENABLED": "false", "TOOL_EXEC_LEDGER_ENABLED": "false",
        "VERBOT_TASK_MAX_CONCURRENT_RUNS": "4", "VERBOT_TASK_MAX_CONCURRENT_RUNS_PER_USER": "4",
    })
    jar = build_java(temp / "java-build.log")
    java_process = ServiceProcess(
        "java", ["java", "-jar", str(jar), f"--server.port={java_port}",
                 "--spring.profiles.active=dev"],
        env=java_env, cwd=temp, log_path=temp / "java.log", secrets_to_hide=secrets_to_hide,
    )
    services.append(java_process)
    java_process.start()

    python_env = safe_child_env({
        "SERVICE_HOST": "127.0.0.1", "SERVICE_PORT": str(python_port),
        "MYSQL_HOST": "127.0.0.1", "MYSQL_PORT": str(mysql_port), "MYSQL_DATABASE": "verbot",
        "MYSQL_USER": "root", "MYSQL_PASSWORD": mysql_password,
        "REDIS_HOST": "127.0.0.1", "REDIS_PORT": str(redis_port), "REDIS_DB": "0",
        "REDIS_PASSWORD": redis_password, "JAVA_API_BASE_URL": f"http://127.0.0.1:{java_port}",
        "VERBOT_INTERNAL_KEY": internal_key, "INTERNAL_KEY": "", "JWT_SECRET": jwt_secret,
        "DASHSCOPE_API_KEY": "r10-stub-key", "KWEY_AGENT_TOKEN": "", "BREEZE_TTS_API_KEY": "",
        "DASHSCOPE_BASE_URL": f"http://127.0.0.1:{stub_port}/v1",
        "LOCAL_LLM_ENABLED": "true",
        "LOCAL_LLM_BASE_URL": f"http://127.0.0.1:{stub_port}/v1", "LOCAL_LLM_MODEL": "r10-stub",
        "BAILIAN_MODEL": "r10-stub", "BAILIAN_MODEL_REASONING": "r10-stub",
        "AG_TEAM_ENABLED": "true", "AG_SUBAGENT_DELEGATE_ENABLED": "false",
        "VERBOT_AGENT_STATUS_TTL_SECONDS": str(args.status_ttl_seconds),
        "VERBOT_CHECKPOINT_DB": str(temp / "checkpoints.sqlite"),
        "EFFECTS_DB_PATH": str(temp / "effects.sqlite"),
        "PROACTIVE_ENABLED": "false", "PROACTIVE_STATE_PATH": str(temp / "proactive.json"),
        "DAYMIND_INBOX_ENABLED": "false", "AUTONOMY_ENABLED": "false",
        "MEMORY_RECALL_ENABLED": "false", "MEMORY_EXTRACTION_ENABLED": "false",
        "BAILIAN_EMBEDDING_ENABLED": "false", "CHROMA_PERSIST_DIR": str(temp / "chroma"),
        "HARNESS_JOBS_ENABLED": "false", "HARNESS_SPOOL_DIR": str(temp / "spool"),
        "SANDBOX_OUTPUT_DIR": str(temp / "output"), "TOOL_PERMISSION_ENABLED": "false",
        "TTS_ENABLED": "false", "LOG_LEVEL": "INFO",
    })
    python_process = ServiceProcess(
        "python", [sys.executable, "-m", "uvicorn", "app.main:app", "--host", "127.0.0.1",
                   "--port", str(python_port), "--log-level", "info"],
        env=python_env, cwd=AI_DIR, log_path=temp / "python.log", secrets_to_hide=secrets_to_hide,
    )
    services.append(python_process)
    python_process.start()

    with httpx.Client(base_url=f"http://127.0.0.1:{java_port}", trust_env=False, timeout=30) as java_client:
        wait_health(java_client, f"http://127.0.0.1:{java_port}/health", java_process)
        wait_health(java_client, f"http://127.0.0.1:{python_port}/health", python_process)
        print(f"[INFO] services_ready java={java_port} python={python_port} stub={stub_port}", flush=True)
        mode = "default-90s" if args.run_watchdog_stale_seconds == 90 else "controlled-wait-grace"
        print(
            f"[INFO] mode={mode} real_slow_turns=3x{args.slow_turn_seconds:.0f}s "
            f"task_stale_minutes=1(controlled) agent_status_ttl={args.status_ttl_seconds}s "
            f"run_watchdog_stale={args.run_watchdog_stale_seconds}s",
            flush=True,
        )
        login = java_client.post(
            "/api/v1/auth/login",
            json={"method": "password", "username": credentials["username"],
                  "password": credentials["password"]}, timeout=30,
        )
        token = str(api_data(login, "login").get("token") or "")
        if not token:
            raise GateError("登录响应缺少 token")
        secrets_to_hide.append(token)
        user_headers = {"Authorization": f"Bearer {token}"}
        parent_id = create_task(java_client, user_headers, agent_id, workspace, marker)
        control_id = create_task(java_client, user_headers, agent_id, workspace, marker, control=True)
        plan = build_team_plan(agent_id, marker)
        confirm = java_client.post(
            f"/api/v1/tasks/{parent_id}/team-plan/confirm",
            headers=user_headers, json={"team_plan": plan}, timeout=30,
        )
        confirmed = api_data(confirm, "team-plan-confirm")
        members = {str(item["key"]): item for item in confirmed.get("members", [])}
        if set(members) != {"slow", "fast"}:
            raise GateError(f"团队成员落地不符合夹具：{list(members)}")
        slow_id = int(members["slow"]["task_id"])
        fast_id = int(members["fast"]["task_id"])
        child_ids = [slow_id, fast_id]
        print(
            f"[INFO] team_confirmed parent={parent_id} slow={slow_id} fast={fast_id} "
            f"same_agent={agent_id} dependency=fast->slow",
            flush=True,
        )
        db_execute(
            mysql_port, mysql_password,
            "UPDATE tasks SET status='executing',started_at=DATE_SUB(NOW(),INTERVAL 10 MINUTE),"
            "updated_at=DATE_SUB(NOW(),INTERVAL 10 MINUTE),completed_at=NULL WHERE id=%s",
            (control_id,),
        )
        start_response = java_client.post(
            f"/api/v1/tasks/{parent_id}/team-run", headers=user_headers, timeout=30,
        )
        api_data(start_response, "team-run")
        started = time.monotonic()

        deadline = started + 30
        initial_redis: dict[str, Any] = {"hash": {}, "ttl": -2, "breadcrumbs": {}}
        initial_checkpoints: dict[str, int] = {}
        while time.monotonic() < deadline:
            initial = task_snapshot(mysql_port, mysql_password, parent_id, child_ids)
            initial_redis = redis_snapshot(redis_client, user_id, agent_id, [parent_id, *child_ids])
            initial_checkpoints = checkpoint_counts(temp / "checkpoints.sqlite", [slow_id])
            if (
                initial["tasks"].get(slow_id, {}).get("status") == "executing"
                and initial_redis["ttl"] > 0
                and initial_checkpoints.get(str(slow_id), 0) > 0
            ):
                break
            time.sleep(0.5)
        else:
            raise GateError(
                "慢子任务 30s 内未同时具备 executing/agent:status/checkpoint："
                f"status={initial['tasks'].get(slow_id, {}).get('status')} "
                f"ttl={initial_redis['ttl']} checkpoints={initial_checkpoints}"
            )
        initial_updated = str(initial_redis["hash"].get("updated_at") or "")
        initial_heartbeat = next(
            (row["heartbeat_at"] for row in initial["runs"] if int(row["task_id"]) == slow_id), None,
        )
        report.check("agent-status-ttl-set", 0 < initial_redis["ttl"] <= args.status_ttl_seconds,
                     f"ttl={initial_redis['ttl']} configured={args.status_ttl_seconds}")
        report.check("checkpoint-present-running", initial_checkpoints.get(str(slow_id), 0) > 0,
                     str(initial_checkpoints))

        parent_runs = [row for row in initial["runs"] if int(row["task_id"]) == parent_id]
        report.check("parent-run-heartbeat-source", bool(parent_runs),
                     f"parent_runs={len(parent_runs)}（团队通道未建父 run 时无法上报心跳）")

        checked: set[str] = set()
        snapshots: dict[str, Any] = {"initial": initial, "initial_redis": initial_redis}
        heartbeat_samples: list[Any] = [initial_heartbeat]
        renewed_samples: list[str] = [initial_updated]
        while True:
            elapsed = time.monotonic() - started
            snap = task_snapshot(mysql_port, mysql_password, parent_id, child_ids)
            redis_view = redis_snapshot(redis_client, user_id, agent_id, [parent_id, *child_ids])
            parent_status = str(snap["tasks"].get(parent_id, {}).get("status") or "missing")
            slow_run = next((row for row in snap["runs"] if int(row["task_id"]) == slow_id), {})
            fast_run = next((row for row in snap["runs"] if int(row["task_id"]) == fast_id), {})
            if slow_run.get("heartbeat_at") and slow_run["heartbeat_at"] not in heartbeat_samples:
                heartbeat_samples.append(slow_run["heartbeat_at"])
            updated = str(redis_view["hash"].get("updated_at") or "")
            if updated and updated not in renewed_samples:
                renewed_samples.append(updated)

            if elapsed >= 40 and "ttl-renew-40" not in checked:
                checked.add("ttl-renew-40")
                report.check("agent-status-renewed-40s",
                             bool(redis_view["hash"]) and redis_view["ttl"] > 0 and updated != initial_updated,
                             f"exists={bool(redis_view['hash'])} ttl={redis_view['ttl']} updated_changed={updated != initial_updated}")
            if elapsed >= 75 and "watchdog-75" not in checked:
                checked.add("watchdog-75")
                control = db_query(
                    mysql_port, mysql_password, "SELECT status,error_message FROM tasks WHERE id=%s", (control_id,),
                )[0]
                report.check("watchdog-control-fired", str(control["status"]) == "error",
                             f"control={control['status']}")
                report.check("parent-watchdog-exempt-75s", parent_status == "executing",
                             f"parent={parent_status} threshold=1min")
                report.check("child-waiting-at-75s",
                             str(snap["tasks"].get(fast_id, {}).get("status")) == "created"
                             and not stub.marker_events("fast"),
                             f"fast={snap['tasks'].get(fast_id, {}).get('status')} stub_fast={len(stub.marker_events('fast'))}")
            if elapsed >= 100 and "long-100" not in checked:
                checked.add("long-100")
                snapshots["at_100s"] = snap
                report.check("parent-watchdog-exempt-100s", parent_status == "executing",
                             f"parent={parent_status}")
                report.check("agent-status-renewed-100s",
                             bool(redis_view["hash"]) and redis_view["ttl"] > 0 and len(renewed_samples) >= 2,
                             f"ttl={redis_view['ttl']} updated_samples={len(renewed_samples)}")
                report.check("slow-run-heartbeat-renewed",
                             len(heartbeat_samples) >= 2 and str(slow_run.get("state")) == "running",
                             f"heartbeat_samples={len(heartbeat_samples)} state={slow_run.get('state')}")
                report.check("waiting-run-preserved-100s", str(fast_run.get("state")) == "pending",
                             f"fast_run={fast_run.get('state')} ended_reason={fast_run.get('ended_reason')}")
                report.check("child-not-started-before-slow-done", not stub.marker_events("fast"),
                             f"fast_stub_events={len(stub.marker_events('fast'))}")
            if parent_status in TERMINAL_TASK_STATES:
                snapshots["final"] = snap
                break
            if time.monotonic() > started + args.timeout_seconds:
                snapshots["final"] = snap
                report.check("parent-terminal-timeout", False, f"last={parent_status}")
                break
            time.sleep(1)

        duration = time.monotonic() - started
        report.check("real-runtime-over-120s", duration >= 120, f"duration={duration:.1f}s")
        final = task_snapshot(mysql_port, mysql_password, parent_id, child_ids)
        terminal_deadline = time.monotonic() + 20
        while time.monotonic() < terminal_deadline:
            if all(str(row["status"]) in TERMINAL_TASK_STATES for row in final["tasks"].values()):
                break
            time.sleep(1)
            final = task_snapshot(mysql_port, mysql_password, parent_id, child_ids)
        statuses = {task_id: str(row["status"]) for task_id, row in final["tasks"].items()}
        print(f"[RAW] final_tasks={statuses}", flush=True)
        errors = {
            task_id: redact(row.get("error_message") or "", secrets_to_hide)[:300]
            for task_id, row in final["tasks"].items()
        }
        print(f"[RAW] final_errors={errors}", flush=True)
        print(
            "[RAW] final_runs=" + str([
                {"task_id": int(row["task_id"]), "state": row["state"], "ended_reason": row["ended_reason"]}
                for row in final["runs"]
            ]),
            flush=True,
        )
        report.check("final-parent-terminal", statuses.get(parent_id) in TERMINAL_TASK_STATES,
                     f"parent={statuses.get(parent_id)}")
        report.check("final-children-terminal",
                     all(statuses.get(task_id) in TERMINAL_TASK_STATES for task_id in child_ids),
                     f"slow={statuses.get(slow_id)} fast={statuses.get(fast_id)}")
        report.check("final-success",
                     statuses.get(parent_id) == "done"
                     and all(statuses.get(task_id) == "done" for task_id in child_ids),
                     f"parent={statuses.get(parent_id)} slow={statuses.get(slow_id)} fast={statuses.get(fast_id)}")
        report.check("all-runs-ended-completed",
                     bool(final["runs"])
                     and all(str(row["state"]) == "ended" and row["ended_reason"] == "completed"
                             for row in final["runs"]),
                     str([(int(row["task_id"]), row["state"], row["ended_reason"]) for row in final["runs"]]))

        slow_events = stub.marker_events("slow")
        fast_events = stub.marker_events("fast")
        slow_end = max((event["at"] for event in slow_events if event["event"] == "end"), default=0)
        fast_start = min((event["at"] for event in fast_events if event["event"] == "start"), default=0)
        report.check("child-serial-execution",
                     bool(fast_events) and fast_start >= slow_end and stub.peak.get("slow", 0) <= 1,
                     f"fast_started={bool(fast_events)} fast_after_slow={bool(fast_events) and fast_start >= slow_end} peak={stub.peak}")
        report.check("parent-no-timeout-error",
                     "超时" not in str(final["tasks"].get(parent_id, {}).get("error_message") or ""),
                     str(final["tasks"].get(parent_id, {}).get("error_message") or ""))

        final_redis = redis_snapshot(redis_client, user_id, agent_id, [parent_id, *child_ids])
        cleanup_deadline = time.monotonic() + 15
        counts = checkpoint_counts(temp / "checkpoints.sqlite", [parent_id, *child_ids])
        while time.monotonic() < cleanup_deadline:
            final_redis = redis_snapshot(redis_client, user_id, agent_id, [parent_id, *child_ids])
            counts = checkpoint_counts(temp / "checkpoints.sqlite", [parent_id, *child_ids])
            if (
                all(count == 0 for count in final_redis["breadcrumbs"].values())
                and all(count == 0 for count in counts.values())
            ):
                break
            time.sleep(0.5)
        expiry_deadline = time.monotonic() + args.status_ttl_seconds + 10
        while time.monotonic() < expiry_deadline:
            final_redis = redis_snapshot(redis_client, user_id, agent_id, [parent_id, *child_ids])
            if not final_redis["hash"]:
                break
            time.sleep(1)
        report.check("agent-status-expires-after-terminal", not final_redis["hash"],
                     f"exists={bool(final_redis['hash'])} ttl={final_redis['ttl']}")
        report.check("redis-breadcrumbs-cleaned",
                     all(count == 0 for count in final_redis["breadcrumbs"].values()),
                     str(final_redis["breadcrumbs"]))
        report.check("checkpoints-cleaned-terminal", all(count == 0 for count in counts.values()), str(counts))

        done_ids = [task_id for task_id in child_ids if statuses.get(task_id) == "done"]
        if done_ids:
            placeholders = ",".join(["%s"] * len(done_ids))
            notifications = db_query(
                mysql_port, mysql_password,
                f"SELECT task_id,type,title FROM notifications WHERE task_id IN ({placeholders})"
                " AND type='task_done'",
                tuple(done_ids),
            )
            notification_counts = {task_id: 0 for task_id in done_ids}
            for row in notifications:
                notification_counts[int(row["task_id"])] += 1
            report.check("terminal-notifications", all(count == 1 for count in notification_counts.values()),
                         str(notification_counts))
        else:
            report.check("terminal-notifications", False, "没有 done 子任务可验证通知")
        parent_timeout_notices = db_query(
            mysql_port, mysql_password,
            "SELECT COUNT(*) AS n FROM notifications WHERE task_id=%s AND type='agent_error'",
            (parent_id,),
        )[0]["n"]
        report.check("parent-no-timeout-notification", int(parent_timeout_notices) == 0,
                     f"parent_agent_error={parent_timeout_notices}")
        reports = db_query(
            mysql_port, mysql_password,
            "SELECT status,summary,conclusions,evidence FROM work_reports WHERE task_id=%s"
            " AND status<>'team_plan' ORDER BY id DESC LIMIT 1",
            (parent_id,),
        )
        report.check("parent-work-report",
                     bool(reports) and reports[0]["status"] in ("done", "partial", "failed")
                     and bool(reports[0]["conclusions"]),
                     str([{"status": row["status"], "summary": row["summary"]} for row in reports]))
        print(
            f"[RAW] llm_events slow={len(slow_events)} fast={len(fast_events)} peak={stub.peak}",
            flush=True,
        )
    redis_client.close()
    return 0


def parse_args(argv: Sequence[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--slow-turn-seconds", type=float, default=42.0,
                        help="慢成员每次 LLM 调用延迟；3 次，默认 126s（须 40..50，避免 60s 上游超时）")
    parser.add_argument("--status-ttl-seconds", type=int, default=35,
                        help="隔离环境 agent:status TTL；须 31..89，大于 30s 心跳周期")
    parser.add_argument("--run-watchdog-stale-seconds", type=int, default=90,
                        help="默认保持产品 90s；设 600 可做仅放宽排队 run 的受控对照")
    parser.add_argument("--timeout-seconds", type=float, default=300,
                        help="等待父任务终态的总超时")
    args = parser.parse_args(argv)
    if not 40 <= args.slow_turn_seconds <= 50:
        parser.error("--slow-turn-seconds 必须在 40..50（真实 >120s 且低于单次模型超时）")
    if not 31 <= args.status_ttl_seconds <= 89:
        parser.error("--status-ttl-seconds 必须在 31..89（30s 心跳 < TTL < 默认 90s）")
    if args.run_watchdog_stale_seconds < 90:
        parser.error("--run-watchdog-stale-seconds 不得低于产品默认 90s")
    if args.timeout_seconds < 180:
        parser.error("--timeout-seconds 必须 >=180")
    return args


def main(argv: Sequence[str] | None = None) -> int:
    args = parse_args(argv)
    started = time.monotonic()
    report = CheckLog()
    temp = Path(tempfile.mkdtemp(prefix="verbot-r10-e2e-"))
    secrets_to_hide: list[str] = []
    services: list[ServiceProcess] = []
    containers: list[str] = []
    stub_holder: list[Any] = []
    try:
        result = run_e2e(
            args, report, temp, secrets_to_hide, services, containers, stub_holder,
        )
        if result:
            report.check("e2e-return-code", False, str(result))
        if {"e2e-execution", "real-runtime-over-120s"}.intersection(report.failed):
            for service in services:
                tail = service.tail(lines=60)
                if tail:
                    print(f"[LOG] {service.name}\n{tail}", flush=True)
    except Exception as exc:  # noqa: BLE001 - 失败也要清理并返回可审计结果
        report.check("e2e-execution", False, redact(f"{type(exc).__name__}: {exc}", secrets_to_hide)[:800])
        for service in services:
            tail = service.tail()
            if tail:
                print(f"[LOG] {service.name}\n{tail}", flush=True)
    finally:
        for service in reversed(services):
            try:
                service.stop()
            except Exception as exc:  # noqa: BLE001
                report.check(f"stop-{service.name}", False, type(exc).__name__)
        if stub_holder:
            stub_server, stub_thread = stub_holder[:2]
            stub_server.shutdown()
            stub_server.server_close()
            stub_thread.join(timeout=5)
        removed = 0
        for name in reversed(containers):
            try:
                docker_remove(name)
                removed += 1
            except Exception as exc:  # noqa: BLE001
                report.check(f"remove-{name}", False, type(exc).__name__)
        # Windows 下 JVM/uvicorn 退出后句柄释放有延迟（杀毒/索引也会短暂占用），
        # 10s 容易假失败；放宽到 30s，超时仍判失败，不掩盖真实残留。
        cleanup_deadline = time.monotonic() + 30
        while temp.exists() and time.monotonic() < cleanup_deadline:
            shutil.rmtree(temp, ignore_errors=True)
            if temp.exists():
                time.sleep(0.5)
        report.check("isolated-cleanup", removed == len(containers) and not temp.exists(),
                     f"containers={removed}/{len(containers)} temp_removed={not temp.exists()} "
                     f"temp={redact(temp, secrets_to_hide)} flags=process-scoped")
    report.summary(time.monotonic() - started)
    return 1 if report.failed else 0


if __name__ == "__main__":
    raise SystemExit(main())
