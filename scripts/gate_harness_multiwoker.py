"""H1-02 多 worker 门禁：并发 claim / fencing / 配额 / unknown 不重跑。

本脚本回答一个问题：**当多个执行者同时抢同一批后台 Job 时，Java 控制面是否仍然
只有单赢家、配额不突破、旧令牌写不进来、unknown 不被自动重跑。**

隔离口径（与 gate_job_retry_e2e / gate_r10_team_long_e2e 一致）
------------------------------------------------------------------
- 随机端口的一次性 MySQL 8.0 / Redis 容器，schema 从 ``database/schema.sql`` 拷入
  全新 init 目录；**不连 3307/6380/8082/8000 的宿主服务**。
- 随机测试用户 / Agent / task / run / workspace / spool 目录，全部落在临时目录内。
- 本次运行的全部口令与内部密钥在内存随机生成，只写临时 env 文件；输出统一脱敏。
- 结束即删容器、停进程；``--keep`` 保留现场供排查。

被验证的断言
------------
1. ``quota-*``：并发创建不突破单用户 queued 上限（M1 原子性的外部复核）。
2. ``claim-single-winner``：N 个 Job × 2 个 worker 并发 claim，每个 Job 恰好一个 200，
   另一个 409；库里 ``attempt_no == 1``、``fencing_token`` 非空。
3. ``fencing-*``：Job 被重新排队后由新 worker 领取，旧 ``fencing_token`` 的
   heartbeat / result 一律 409，新令牌可用。
4. ``unknown-*``：unknown 不出现在 queued/running 列表、claim 返回 409 JOB_UNKNOWN、
   等待窗口内不回退状态、不产生 retry 子 Job。
5. ``retry-*``：同一 failed Job 的并发人工 retry 只产生一条直接 retry 链
   （幂等），且 DB 唯一约束兜住重复来源。
6. ``mixed-*``：claim / heartbeat / cancel 并发混合下无 5xx、无死锁（全部在超时内完成）、
   终态不可逆。

运行
----
    py -3.14 scripts/gate_harness_multiwoker.py            # 需要 docker + 一个可运行的 jar
    py -3.14 scripts/gate_harness_multiwoker.py --jar backend-java/target/xxx.jar

**不在这里跑 mvn package**：多 Lane 并行时构建会互相争用；脚本只消费现成 jar，
没有 jar 就按「环境阻塞」退出（退出码 2），而不是偷偷自己编译。
"""

from __future__ import annotations

import argparse
import asyncio
import hashlib
import json
import os
import secrets
import shutil
import socket
import subprocess
import sys
import tempfile
import time
import uuid
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Iterable, Mapping, Sequence

REPO = Path(__file__).resolve().parents[1]
JAVA_TARGET = REPO / "backend-java" / "target"
DATABASE_DIR = REPO / "database"

SAFE_ENV_KEYS = (
    "SystemRoot", "WINDIR", "COMSPEC", "PATHEXT", "PATH", "HOME", "USERPROFILE",
    "LOCALAPPDATA", "APPDATA", "TEMP", "TMP", "LANG", "LC_ALL", "TZ",
)

SECRET_ENV_KEYS = (
    "DASHSCOPE_API_KEY", "KWEY_AGENT_TOKEN", "QQ_Mail", "VERBOT_MAIL_AUTH_CODE",
    "VERBOT_MAIL_PASSWORD", "JWT_SECRET", "VERBOT_INTERNAL_KEY", "INTERNAL_KEY",
    "API_KEY_SECRET", "VERBOT_API_KEY_AES_KEY", "MYSQL_PASSWORD", "REDIS_PASSWORD",
    "BREEZE_TTS_API_KEY",
)

#: 宿主既有服务端口：绝不复用。
FORBIDDEN_PORTS = frozenset({3307, 6380, 8000, 8082})
FORBIDDEN_PORTS_TEXT = "3307/6380/8000/8082"

INTERNAL_PREFIX = "/api/v1/internal/harness/jobs"

#: 单用户 queued 上限（本次运行显式注入，便于断言「不突破」）。
MAX_QUEUED_PER_USER = 8

#: 单用户并发上限：调高以隔离 claim 语义（配额另由 queued 上限验证）。
MAX_CONCURRENT_PER_USER = 20

MARK = f"MW-GATE-{uuid.uuid4().hex[:10]}"


class GateError(RuntimeError):
    """门禁失败/环境不可用。"""


@dataclass
class CheckLog:
    items: list[tuple[str, bool, str]] = field(default_factory=list)

    def check(self, name: str, condition: bool, detail: str = "") -> bool:
        ok = bool(condition)
        self.items.append((name, ok, detail))
        print(f"[{'PASS' if ok else 'FAIL'}] {name} {detail}".rstrip(), flush=True)
        return ok

    @property
    def failed(self) -> list[str]:
        return [name for name, ok, _ in self.items if not ok]

    def summary(self, duration: float) -> None:
        passed = sum(ok for _, ok, _ in self.items)
        failed = len(self.items) - passed
        print(f"HARNESS MULTIWORKER RESULT PASS={passed} FAIL={failed}", flush=True)
        print(f"DURATION={duration:.1f}s", flush=True)
        if self.failed:
            print("FAILED=" + ",".join(self.failed), flush=True)


# ---------------------------------------------------------------------------
# 通用工具
# ---------------------------------------------------------------------------


def redact(value: Any, secrets_to_hide: Iterable[str]) -> str:
    text = str(value)
    for secret in sorted({s for s in secrets_to_hide if s}, key=len, reverse=True):
        text = text.replace(secret, "<redacted>")
    return text


def safe_child_env(overrides: Mapping[str, str]) -> dict[str, str]:
    env = {key: os.environ[key] for key in SAFE_ENV_KEYS if key in os.environ}
    env.update({
        "NO_PROXY": "127.0.0.1,localhost", "no_proxy": "127.0.0.1,localhost",
        "PYTHONUTF8": "1", "PYTHONIOENCODING": "utf-8",
    })
    env.update({key: str(value) for key, value in overrides.items()})
    return env


def free_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        sock.bind(("127.0.0.1", 0))
        return int(sock.getsockname()[1])


def run_command(command: Sequence[str], *, env: Mapping[str, str] | None = None,
                cwd: Path | None = None, timeout: float = 120) -> subprocess.CompletedProcess[str]:
    try:
        return subprocess.run(
            list(command), cwd=str(cwd) if cwd else None, env=dict(env) if env else None,
            capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=timeout,
        )
    except subprocess.TimeoutExpired as exc:
        raise GateError(f"命令超时：{command[0]}（{timeout:.0f}s）") from exc
    except OSError as exc:
        raise GateError(f"命令不可用：{command[0]}（{type(exc).__name__}）") from exc


class ServiceProcess:
    """子进程服务：启动 / 停止 / 脱敏 tail。"""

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
            stdin=subprocess.DEVNULL, stdout=self._log, stderr=subprocess.STDOUT, **kwargs,
        )

    def stop(self) -> bool:
        process = self.process
        stopped = True
        if process is not None and process.poll() is None:
            process.terminate()
            try:
                process.wait(timeout=15)
            except subprocess.TimeoutExpired:
                stopped = False
                if os.name == "nt":
                    subprocess.run(["taskkill", "/PID", str(process.pid), "/T", "/F"],
                                   capture_output=True, timeout=20)
                else:
                    process.kill()
                try:
                    process.wait(timeout=10)
                    stopped = True
                except subprocess.TimeoutExpired:
                    pass
        if self._log is not None:
            self._log.close()
            self._log = None
        return stopped

    def tail(self, lines: int = 40) -> str:
        try:
            content = self.log_path.read_text(encoding="utf-8", errors="replace")
        except OSError:
            return ""
        return redact("\n".join(content.splitlines()[-lines:]), self.secrets_to_hide)


# ---------------------------------------------------------------------------
# Docker / MySQL
# ---------------------------------------------------------------------------


def docker_run(name: str, image: str, env_file: Path, mount: str | None = None,
               command: Sequence[str] = ()) -> None:
    args = ["docker", "run", "-d", "--name", name, "--env-file", str(env_file)]
    if mount:
        args += ["-v", f"{mount}:/docker-entrypoint-initdb.d:ro"]
    container_port = "3306" if image.startswith("mysql:") else "6379"
    args += ["-p", f"127.0.0.1::{container_port}", image, *command]
    result = run_command(args, timeout=240)
    if result.returncode != 0:
        raise GateError("隔离容器启动失败（Docker stderr 已省略）")


def docker_port(name: str, container_port: str) -> int:
    result = run_command(["docker", "port", name, container_port], timeout=30)
    if result.returncode != 0 or not result.stdout.strip():
        raise GateError(f"读取隔离容器端口失败：{name}")
    return int(result.stdout.strip().splitlines()[-1].rsplit(":", 1)[1])


def docker_remove(name: str) -> bool:
    return run_command(["docker", "rm", "-f", name], timeout=60).returncode == 0


def copy_fresh_schema(init_dir: Path) -> list[str]:
    """把 schema.sql（含 harness_jobs 的 retry 列与唯一约束）拷成一次性初始化脚本。"""
    init_dir.mkdir(parents=True, exist_ok=True)
    source = DATABASE_DIR / "schema.sql"
    if not source.is_file():
        raise GateError("缺少 database/schema.sql，无法初始化隔离库")
    shutil.copyfile(source, init_dir / "01-schema.sql")
    return ["01-schema.sql"]


def _pymysql():
    try:
        import pymysql  # noqa: PLC0415
    except ImportError as exc:  # pragma: no cover - 环境阻塞
        raise GateError("缺少 pymysql，无法直连隔离库") from exc
    return pymysql


def mysql_connect(port: int, password: str):
    pymysql = _pymysql()
    return pymysql.connect(
        host="127.0.0.1", port=port, user="root", password=password,
        database="verbot", charset="utf8mb4", autocommit=True,
    )


def db_query(port: int, password: str, sql: str, params: Sequence[Any] = ()) -> list[dict[str, Any]]:
    connection = mysql_connect(port, password)
    try:
        with connection.cursor() as cursor:
            cursor.execute(sql, tuple(params))
            columns = [item[0] for item in cursor.description or ()]
            return [dict(zip(columns, row)) for row in cursor.fetchall()]
    finally:
        connection.close()


def db_execute(port: int, password: str, sql: str, params: Sequence[Any] = ()) -> int:
    connection = mysql_connect(port, password)
    try:
        with connection.cursor() as cursor:
            affected = cursor.execute(sql, tuple(params))
            return int(affected)
    finally:
        connection.close()


def db_insert(port: int, password: str, sql: str, params: Sequence[Any] = ()) -> int:
    connection = mysql_connect(port, password)
    try:
        with connection.cursor() as cursor:
            cursor.execute(sql, tuple(params))
            return int(cursor.lastrowid)
    finally:
        connection.close()


def wait_mysql_ready(port: int, password: str, timeout: float = 180) -> None:
    deadline = time.monotonic() + timeout
    last = ""
    while time.monotonic() < deadline:
        try:
            db_query(port, password, "SELECT 1 AS ok")
            return
        except Exception as exc:  # noqa: BLE001 - 启动期间连接失败属正常
            last = type(exc).__name__
            time.sleep(1.0)
    raise GateError(f"隔离 MySQL 启动超时（last={last}）")


# ---------------------------------------------------------------------------
# Fixture：隔离用户 / task / run
# ---------------------------------------------------------------------------


def seed_isolated_user(port: int, password: str, workspace: Path, marker: str) -> dict[str, Any]:
    username = f"mwgate_{uuid.uuid4().hex[:12]}"
    phone = "198" + "".join(secrets.choice("0123456789") for _ in range(8))
    user_id = db_insert(
        port, password,
        "INSERT INTO users (username,password_hash,phone,phone_code,phone_verified_at,email,"
        "status,is_deleted,created_at,updated_at)"
        " VALUES (%s,%s,%s,'+86',NOW(),%s,1,0,NOW(),NOW())",
        (username, "isolated-gate-not-a-real-password", phone, f"{username}@example.invalid"),
    )
    api_key_id = db_insert(
        port, password,
        "INSERT INTO api_keys (user_id,provider,alias,encrypted_key,key_mask,model_name,is_active)"
        " VALUES (%s,'bailian',%s,'isolated-gate-placeholder','iso-****','isolated-stub',1)",
        (user_id, marker),
    )
    agent_id = db_insert(
        port, password,
        "INSERT INTO agent_configs (user_id,name,role_description,system_prompt,api_key_id,"
        "model_name,max_turns,memory_enabled,workspace_path,status,is_deleted)"
        " VALUES (%s,%s,'多 worker 门禁 Agent','仅用于并发 claim/fencing 门禁；不调用模型。',"
        "%s,'isolated-stub',1,0,%s,'idle',0)",
        (user_id, marker, api_key_id, str(workspace)),
    )
    db_execute(
        port, password,
        "INSERT INTO user_settings (user_id,tts_enabled,workspace_paths) VALUES (%s,0,%s)",
        (user_id, json.dumps([str(workspace)], ensure_ascii=False)),
    )
    return {"username": username, "phone": phone, "user_id": user_id, "agent_id": agent_id}


def create_task_run(port: int, password: str, *, user_id: int, agent_id: int,
                    workspace: Path, marker: str) -> tuple[int, str]:
    session_id = f"mwgate-{uuid.uuid4().hex[:10]}"
    run_id = str(uuid.uuid4())
    db_execute(
        port, password,
        "INSERT INTO sessions (session_id,user_id,agent_id,workspace_path,title,status,"
        "last_message_at,created_at,updated_at)"
        " VALUES (%s,%s,%s,%s,%s,'active',NOW(),NOW(),NOW())",
        (session_id, user_id, agent_id, str(workspace), marker),
    )
    task_id = db_insert(
        port, password,
        "INSERT INTO tasks (session_id,user_id,agent_id,title,input_text,input_type,"
        "command_mode,workspace_path,status,is_deleted,created_at,updated_at)"
        " VALUES (%s,%s,%s,%s,'multiworker gate','text','goal',%s,'executing',0,NOW(),NOW())",
        (session_id, user_id, agent_id, marker, str(workspace)),
    )
    db_execute(
        port, password,
        "INSERT INTO task_runs (run_id,task_id,attempt_no,state,started_at,heartbeat_at,"
        "created_at,updated_at) VALUES (%s,%s,1,'running',NOW(),NOW(),NOW(),NOW())",
        (run_id, task_id),
    )
    return task_id, run_id


def login_with_injected_code(client: Any, port: int, password: str, phone: str,
                             user_id: int) -> str:
    """一次性验证码写入临时库，再走产品手机登录（不读宿主凭据）。

    安全修复 #6：入库摘要与 Java 一致：HMAC-SHA256(VERBOT_VERIFICATION_CODE_SECRET 或 JWT_SECRET, code)。
    """
    import hmac
    import os

    secret = (os.getenv("VERBOT_VERIFICATION_CODE_SECRET") or os.getenv("JWT_SECRET") or "").strip()
    if not secret:
        raise RuntimeError("验证码注入需要 VERBOT_VERIFICATION_CODE_SECRET 或 JWT_SECRET")
    code = f"{secrets.randbelow(1_000_000):06d}"
    digest = hmac.new(secret.encode("utf-8"), code.encode("utf-8"), hashlib.sha256).hexdigest()
    db_execute(
        port, password,
        "INSERT INTO verification_codes (user_id,target,target_type,scene,code_hash,"
        "expires_at,used,attempts,created_at,updated_at)"
        " VALUES (%s,%s,'phone','login',%s,DATE_ADD(NOW(),INTERVAL 5 MINUTE),0,0,NOW(),NOW())",
        (user_id, phone, digest),
    )
    response = client.post(
        "/api/v1/auth/login",
        json={"method": "phone", "phone": phone, "phone_code": code}, timeout=30,
    )
    if response.status_code != 200:
        raise GateError(f"隔离用户登录失败：http={response.status_code}")
    data = (response.json() or {}).get("data") or {}
    token = str(data.get("token") or "")
    if not token:
        raise GateError("登录响应缺少 token")
    return token


def newest_jar() -> Path | None:
    candidates = sorted(JAVA_TARGET.glob("*.jar"), key=lambda item: item.stat().st_mtime, reverse=True)
    for jar in candidates:
        if not jar.name.endswith("-sources.jar"):
            return jar
    return None


def resolve_jar(explicit: str | None) -> Path:
    if explicit:
        jar = Path(explicit)
        if not jar.is_absolute():
            jar = (REPO / jar).resolve()
        if not jar.is_file():
            raise GateError(f"--jar 不存在：{jar}")
        return jar
    jar = newest_jar()
    if jar is None:
        raise GateError(
            "backend-java/target 下没有可运行 jar（本脚本刻意不自行 mvn package，避免与其它 "
            "Lane 抢构建）。请先由构建方产出 jar，或用 --jar 指定路径。"
        )
    return jar


def wait_health(client: Any, url: str, process: ServiceProcess, timeout: float = 150) -> None:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if process.process is not None and process.process.poll() is not None:
            raise GateError(
                f"Java 进程提前退出（exit={process.process.returncode}）\n{process.tail(30)}"
            )
        try:
            response = client.get(url, timeout=3)
            if response.status_code == 200:
                return
        except Exception:  # noqa: BLE001 - 启动期间连接失败属正常
            pass
        time.sleep(0.5)
    raise GateError(f"Java 健康检查超时（{timeout:.0f}s）\n{process.tail(30)}")


# ---------------------------------------------------------------------------
# 内部 API 客户端
# ---------------------------------------------------------------------------


class InternalApi:
    """内部 Job 通道（X-Internal-Key）；字段名为 snake_case。"""

    def __init__(self, base_url: str, internal_key: str) -> None:
        self.base_url = base_url
        self.headers = {"X-Internal-Key": internal_key, "Content-Type": "application/json"}

    async def _request(self, method: str, path: str, json_body: Any = None) -> tuple[int, dict[str, Any]]:
        import httpx  # noqa: PLC0415

        async with httpx.AsyncClient(base_url=self.base_url, timeout=25, trust_env=False) as client:
            response = await client.request(method, path, headers=self.headers, json=json_body)
        try:
            body = response.json()
        except ValueError:
            body = {"raw": response.text[:200]}
        return int(response.status_code), body if isinstance(body, dict) else {}

    async def create(self, task_id: int, run_id: str, *, key: str,
                     tool: str = "shell_exec") -> tuple[int, dict[str, Any]]:
        payload = {
            "task_id": task_id,
            "run_id": run_id,
            "tool": tool,
            "idempotency_key": key,
            "args_hash": hashlib.sha256(key.encode("utf-8")).hexdigest(),
            "args_preview": "multiworker gate fixture",
            "timeout_seconds": 60,
        }
        return await self._request("POST", INTERNAL_PREFIX, payload)

    async def list_jobs(self, state: str, limit: int = 100) -> tuple[int, dict[str, Any]]:
        return await self._request("GET", f"{INTERNAL_PREFIX}?state={state}&limit={limit}")

    async def claim(self, job_id: str, worker_id: str) -> tuple[int, dict[str, Any]]:
        return await self._request("POST", f"{INTERNAL_PREFIX}/{job_id}/claim",
                                  {"worker_id": worker_id})

    async def heartbeat(self, job_id: str, worker_id: str, token: str) -> tuple[int, dict[str, Any]]:
        return await self._request("PUT", f"{INTERNAL_PREFIX}/{job_id}/heartbeat",
                                  {"worker_id": worker_id, "fencing_token": token})

    async def result(self, job_id: str, worker_id: str, token: str, state: str) -> tuple[int, dict[str, Any]]:
        return await self._request("PUT", f"{INTERNAL_PREFIX}/{job_id}/result",
                                  {"worker_id": worker_id, "fencing_token": token,
                                   "state": state, "exit_code": 0})

    async def cancel(self, job_id: str, worker_id: str, token: str,
                     confirmed: bool) -> tuple[int, dict[str, Any]]:
        return await self._request("POST", f"{INTERNAL_PREFIX}/{job_id}/cancel",
                                  {"worker_id": worker_id, "fencing_token": token,
                                   "confirmed": confirmed})


def data_of(body: Mapping[str, Any]) -> dict[str, Any]:
    data = body.get("data")
    return data if isinstance(data, dict) else {}


def reason_of(body: Mapping[str, Any]) -> str:
    return str(data_of(body).get("reason_code") or "")


# ---------------------------------------------------------------------------
# 门禁主体
# ---------------------------------------------------------------------------


async def run_gate(args: argparse.Namespace, report: CheckLog, temp: Path,
                   secrets_to_hide: list[str], services: list[ServiceProcess],
                   containers: list[str]) -> None:
    import httpx  # noqa: PLC0415

    workspace = temp / "workspace"
    workspace.mkdir(parents=True, exist_ok=True)
    spool = temp / "spool"
    spool.mkdir(parents=True, exist_ok=True)
    (workspace / "mw-note.txt").write_text("multiworker gate fixture\n", encoding="utf-8")

    mysql_password = secrets.token_urlsafe(24)
    redis_password = secrets.token_urlsafe(24)
    internal_key = secrets.token_urlsafe(32)
    jwt_secret = secrets.token_hex(32)
    api_key_secret = secrets.token_hex(32)
    secrets_to_hide.extend([mysql_password, redis_password, internal_key, jwt_secret, api_key_secret])

    # ---------------- MySQL ----------------
    init_dir = temp / "mysql-init"
    copied = copy_fresh_schema(init_dir)
    mysql_env = temp / "mysql.env"
    mysql_env.write_text(
        f"MYSQL_ROOT_PASSWORD={mysql_password}\nMYSQL_DATABASE=verbot\nTZ=Asia/Shanghai\n",
        encoding="utf-8",
    )
    mysql_name = f"verbot-mw-mysql-{uuid.uuid4().hex[:10]}"
    containers.append(mysql_name)
    docker_run(
        mysql_name, "mysql:8.0", mysql_env, str(init_dir),
        ["--character-set-server=utf8mb4", "--collation-server=utf8mb4_unicode_ci",
         "--default-authentication-plugin=mysql_native_password"],
    )
    mysql_port = docker_port(mysql_name, "3306/tcp")
    mysql_env.unlink(missing_ok=True)
    wait_mysql_ready(mysql_port, mysql_password)
    print(f"[INFO] isolated_mysql port={mysql_port} init={','.join(copied)}", flush=True)

    # ---------------- Redis ----------------
    redis_env = temp / "redis.env"
    redis_env.write_text(f"REDIS_PASSWORD={redis_password}\nTZ=Asia/Shanghai\n", encoding="utf-8")
    redis_name = f"verbot-mw-redis-{uuid.uuid4().hex[:10]}"
    containers.append(redis_name)
    docker_run(
        redis_name, "redis/redis-stack:latest", redis_env,
        command=["sh", "-c", 'exec redis-stack-server --requirepass "$REDIS_PASSWORD"'],
    )
    redis_port = docker_port(redis_name, "6379/tcp")
    redis_env.unlink(missing_ok=True)
    deadline = time.monotonic() + 90
    redis_ready = False
    while time.monotonic() < deadline:
        probe = run_command(["docker", "exec", redis_name, "redis-cli", "-a", redis_password,
                             "--no-auth-warning", "ping"], timeout=15)
        if probe.returncode == 0 and "PONG" in probe.stdout:
            redis_ready = True
            break
        time.sleep(1.0)
    report.check("isolated-redis-ready", redis_ready, f"port={redis_port}")
    if not redis_ready:
        raise GateError("隔离 Redis 启动超时")
    print(f"[INFO] isolated_redis port={redis_port}", flush=True)

    # ---------------- 端口隔离 ----------------
    java_port = free_port()
    for name, port in (("mysql", mysql_port), ("redis", redis_port), ("java", java_port)):
        if port in FORBIDDEN_PORTS:
            raise GateError(f"隔离端口与宿主服务冲突：{name}={port}（{FORBIDDEN_PORTS_TEXT}）")
    report.check("isolated-endpoints", True,
                 f"mysql={mysql_port} redis={redis_port} java={java_port} forbidden={FORBIDDEN_PORTS_TEXT}")

    # ---------------- fixture ----------------
    credentials = seed_isolated_user(mysql_port, mysql_password, workspace, MARK)
    user_id = int(credentials["user_id"])
    agent_id = int(credentials["agent_id"])
    task_id, run_id = create_task_run(
        mysql_port, mysql_password, user_id=user_id, agent_id=agent_id,
        workspace=workspace.resolve(), marker=MARK,
    )
    report.check("isolated-test-user", credentials["username"].startswith("mwgate_"),
                 f"user_id={user_id} agent_id={agent_id} task_id={task_id}")
    report.check("isolated-workspace", workspace.is_dir() and workspace.resolve().is_relative_to(temp.resolve()),
                 "workspace_under_temp=True")

    # ---------------- Java ----------------
    jar = resolve_jar(args.jar)
    python_return_port = free_port()
    java_env = safe_child_env({
        "SERVER_PORT": str(java_port),
        "MYSQL_HOST": "127.0.0.1", "MYSQL_PORT": str(mysql_port), "MYSQL_DATABASE": "verbot",
        "MYSQL_USERNAME": "root", "MYSQL_PASSWORD": mysql_password,
        "REDIS_HOST": "127.0.0.1", "REDIS_PORT": str(redis_port), "REDIS_PASSWORD": redis_password,
        "JWT_SECRET": jwt_secret, "VERBOT_INTERNAL_KEY": internal_key, "API_KEY_SECRET": api_key_secret,
        "VERBOT_HARNESS_JOBS_ENABLED": "true",
        "VERBOT_HARNESS_SPOOL_DIR": str(spool),
        # 本次门禁显式设定配额，便于断言「不突破」
        "VERBOT_HARNESS_JOBS_MAX_QUEUED_PER_USER": str(MAX_QUEUED_PER_USER),
        "VERBOT_HARNESS_JOBS_MAX_CONCURRENT_PER_USER": str(MAX_CONCURRENT_PER_USER),
        "VERBOT_HARNESS_JOBS_MAX_CONCURRENT": "40",
        "VERBOT_HARNESS_JOBS_MAX_CONCURRENT_PER_RUN": "20",
        "VERBOT_WORKSPACE_ALLOWED_ROOTS": str(temp),
        "VERBOT_OUTPUT_ALLOWED_ROOTS": str(temp / "output"),
        "VERBOT_FILE_UPLOAD_DIR": str(temp / "uploads"),
        "PYTHON_BASE_URL": f"http://127.0.0.1:{python_return_port}",
        "VERBOT_TEAM_ENABLED": "false", "VERBOT_AUTONOMY_ENABLED": "false",
        "VERBOT_AUTONOMY_SCHEDULER_ENABLED": "false",
        "VERBOT_TASK_DISPATCH_SCANNER_ENABLED": "false",
        "TOOL_EXEC_LEDGER_ENABLED": "false",
        "TZ": "Asia/Shanghai", "LOG_LEVEL": "INFO",
    })
    injected = {"JWT_SECRET", "VERBOT_INTERNAL_KEY", "API_KEY_SECRET", "MYSQL_PASSWORD", "REDIS_PASSWORD"}
    unexpected = (set(SECRET_ENV_KEYS) & set(java_env)) - injected
    report.check("java-env-whitelisted", not unexpected, f"unexpected_secret_names={sorted(unexpected)}")

    java_process = ServiceProcess(
        "java",
        ["java", "-jar", str(jar), f"--server.port={java_port}", "--spring.profiles.active=dev"],
        env=java_env, cwd=temp, log_path=temp / "java.log", secrets_to_hide=secrets_to_hide,
    )
    services.append(java_process)
    java_process.start()
    print(f"[INFO] java_starting port={java_port} jar={jar.name}", flush=True)

    base_url = f"http://127.0.0.1:{java_port}"
    sync_client = httpx.Client(base_url=base_url, trust_env=False, timeout=30)
    try:
        wait_health(sync_client, f"{base_url}/health", java_process, timeout=args.ready_timeout)
        print("[INFO] java_ready", flush=True)
        api = InternalApi(base_url, internal_key)

        # 内部通道可用性 + schema 断言
        status, body = await api.create(task_id, run_id, key=hashlib.sha256(
            f"{MARK}-probe".encode()).hexdigest())
        schema_rows = db_query(
            mysql_port, mysql_password,
            "SELECT COUNT(*) AS n FROM information_schema.columns"
            " WHERE table_schema='verbot' AND table_name='harness_jobs'"
            " AND column_name IN ('retry_of_job_id','retry_depth')",
        )
        index_rows = db_query(
            mysql_port, mysql_password,
            "SELECT COUNT(*) AS n FROM information_schema.statistics"
            " WHERE table_schema='verbot' AND table_name='harness_jobs'"
            " AND index_name='uk_harness_jobs_retry_of'",
        )
        report.check("isolated-db-schema",
                     int(schema_rows[0]["n"]) == 2 and int(index_rows[0]["n"]) >= 1,
                     f"retry_columns={int(schema_rows[0]['n'])} "
                     f"retry_unique_index={int(index_rows[0]['n'])}")
        report.check("internal-create-works", status == 200 and data_of(body).get("state") == "queued",
                     f"http={status} state={data_of(body).get('state')}")

        # ---------------- 阶段 1：并发创建配额（M1 原子性外部复核） ----------------
        before_queued = int(db_query(
            mysql_port, mysql_password,
            "SELECT COUNT(*) AS n FROM harness_jobs WHERE user_id=%s AND state='queued'",
            (user_id,))[0]["n"])
        attempts = 24
        create_results = await asyncio.gather(*[
            api.create(task_id, run_id, key=hashlib.sha256(f"{MARK}-quota-{i}".encode()).hexdigest())
            for i in range(attempts)
        ])
        ok_creates = sum(1 for status, _ in create_results if status == 200)
        quota_rejects = sum(1 for status, _ in create_results if status == 429)
        server_errors = [status for status, _ in create_results if status >= 500]
        after_queued = int(db_query(
            mysql_port, mysql_password,
            "SELECT COUNT(*) AS n FROM harness_jobs WHERE user_id=%s AND state='queued'",
            (user_id,))[0]["n"])
        report.check("quota-not-breached", after_queued <= MAX_QUEUED_PER_USER,
                     f"queued_before={before_queued} queued_after={after_queued} "
                     f"limit={MAX_QUEUED_PER_USER} ok={ok_creates} reject429={quota_rejects}")
        report.check("quota-exact-fill", after_queued == MAX_QUEUED_PER_USER,
                     f"并发创建后 queued 恰好填满上限：{after_queued}/{MAX_QUEUED_PER_USER}")
        report.check("quota-no-5xx", not server_errors, f"5xx={server_errors[:5]}")

        # ---------------- 阶段 2：并发 claim 单赢家 ----------------
        queued_ids = [str(row["job_id"]) for row in db_query(
            mysql_port, mysql_password,
            "SELECT job_id FROM harness_jobs WHERE user_id=%s AND state='queued'"
            " ORDER BY created_at ASC", (user_id,))]
        workers = (f"mw-w1-{uuid.uuid4().hex[:8]}", f"mw-w2-{uuid.uuid4().hex[:8]}")
        pairs: list[tuple[str, str, int, dict[str, Any]]] = []
        for job_id in queued_ids:
            results = await asyncio.gather(
                api.claim(job_id, workers[0]), api.claim(job_id, workers[1]))
            for index, (status, body) in enumerate(results):
                pairs.append((job_id, workers[index], status, body))

        per_job: dict[str, list[int]] = {}
        for job_id, _worker, status, _body in pairs:
            per_job.setdefault(job_id, []).append(status)
        single_winner = all(sorted(statuses) == [200, 409] for statuses in per_job.values())
        report.check("claim-single-winner", bool(per_job) and single_winner,
                     f"jobs={len(per_job)} 每组状态={ {k: sorted(v) for k, v in list(per_job.items())[:3]} }")
        conflict_reasons = {reason_of(body) for _j, _w, status, body in pairs if status == 409}
        report.check("claim-loser-conflict-409", conflict_reasons <= {"JOB_NOT_CLAIMABLE"},
                     f"reason_codes={sorted(conflict_reasons)}")

        claim_rows = db_query(
            mysql_port, mysql_password,
            "SELECT job_id, worker_id, fencing_token, attempt_no, state FROM harness_jobs"
            " WHERE user_id=%s AND state IN ('running','cancel_requested')", (user_id,))
        report.check("claim-attempt-once",
                     all(int(row["attempt_no"]) == 1 for row in claim_rows) and bool(claim_rows),
                     f"running={len(claim_rows)} attempts={sorted({int(r['attempt_no']) for r in claim_rows})}")
        report.check("claim-fencing-token-distinct",
                     len({row["fencing_token"] for row in claim_rows}) == len(claim_rows)
                     and all(row["fencing_token"] for row in claim_rows),
                     "每个 running Job 的 fencing_token 非空且互不相同")

        # ---------------- 阶段 3：旧 token 被拒（重新排队后由新 worker 领取） ----------------
        victim = claim_rows[0]
        victim_id = str(victim["job_id"])
        old_worker = str(victim["worker_id"])
        old_token = str(victim["fencing_token"])
        new_worker = f"mw-w3-{uuid.uuid4().hex[:8]}"
        # 模拟租约回收后重新排队：清掉执行者凭据，等价于 Java 侧重新可领
        db_execute(
            mysql_port, mysql_password,
            "UPDATE harness_jobs SET state='queued', worker_id=NULL, fencing_token=NULL,"
            " lease_expires_at=NULL WHERE job_id=%s", (victim_id,))
        re_claim_status, re_claim_body = await api.claim(victim_id, new_worker)
        new_token = str(data_of(re_claim_body).get("fencing_token") or "")
        report.check("fencing-reclaim-new-token",
                     re_claim_status == 200 and bool(new_token) and new_token != old_token,
                     f"http={re_claim_status} token_rotated={new_token != old_token}")

        stale_hb_status, stale_hb_body = await api.heartbeat(victim_id, old_worker, old_token)
        stale_rs_status, stale_rs_body = await api.result(victim_id, old_worker, old_token, "succeeded")
        report.check("fencing-stale-heartbeat-rejected",
                     stale_hb_status == 409 and reason_of(stale_hb_body) == "FENCING_STALE",
                     f"http={stale_hb_status} reason={reason_of(stale_hb_body)}")
        report.check("fencing-stale-result-rejected",
                     stale_rs_status == 409 and reason_of(stale_rs_body) == "FENCING_STALE",
                     f"http={stale_rs_status} reason={reason_of(stale_rs_body)}")
        fresh_hb_status, fresh_hb_body = await api.heartbeat(victim_id, new_worker, new_token)
        report.check("fencing-new-token-accepted", fresh_hb_status == 200,
                     f"http={fresh_hb_status} state={data_of(fresh_hb_body).get('state')}")

        # ---------------- 认证（公共 cancel / retry 用；内部通道不需要） ----------------
        user_token = login_with_injected_code(
            sync_client, mysql_port, mysql_password, credentials["phone"], user_id)
        secrets_to_hide.append(user_token)
        report.check("user-auth-established", bool(user_token), "隔离用户手机验证码登录")

        async def public_cancel(job_id: str) -> tuple[int, dict[str, Any]]:
            async with httpx.AsyncClient(base_url=base_url, timeout=25, trust_env=False) as client:
                response = await client.post(
                    f"/api/v1/jobs/{job_id}/cancel",
                    headers={"Authorization": f"Bearer {user_token}"})
            try:
                body = response.json()
            except ValueError:
                body = {}
            return int(response.status_code), body if isinstance(body, dict) else {}

        # ---------------- 阶段 4：claim / cancel / heartbeat 并发混合 ----------------
        # 真实取消是两段式：公共 cancel（running→cancel_requested）→ 内部 cancel(confirmed)
        mixed_targets = [str(row["job_id"]) for row in claim_rows[1:5]]
        mixed_tokens: dict[str, tuple[str, str]] = {
            str(row["job_id"]): (str(row["worker_id"]), str(row["fencing_token"]))
            for row in claim_rows[1:5]
        }
        mixed_start = time.monotonic()
        pre_cancel = await asyncio.gather(*[public_cancel(job_id) for job_id in mixed_targets]) \
            if mixed_targets else []
        mixed_calls = []
        for job_id in mixed_targets:
            worker, token = mixed_tokens[job_id]
            mixed_calls.extend([
                api.cancel(job_id, worker, token, True),
                api.heartbeat(job_id, worker, token),
                api.claim(job_id, f"mw-w4-{uuid.uuid4().hex[:8]}"),
            ])
        mixed_results = await asyncio.gather(*mixed_calls, return_exceptions=True) if mixed_calls else []
        mixed_elapsed = time.monotonic() - mixed_start
        raised = [item for item in mixed_results if isinstance(item, BaseException)]
        mixed_statuses = [item[0] for item in mixed_results if isinstance(item, tuple)]
        mixed_5xx = [status for status in mixed_statuses if status >= 500]
        pre_cancel_codes = [status for status, _ in pre_cancel]
        report.check("mixed-pre-cancel-ok", all(code == 200 for code in pre_cancel_codes),
                     f"public_cancel={pre_cancel_codes}")
        report.check("mixed-no-exception", not raised,
                     f"calls={len(mixed_calls)} raised={[type(e).__name__ for e in raised][:5]}")
        report.check("mixed-no-5xx", not mixed_5xx, f"5xx={mixed_5xx[:5]} statuses={sorted(set(mixed_statuses))}")
        report.check("mixed-no-deadlock", mixed_elapsed < args.mixed_timeout,
                     f"elapsed={mixed_elapsed:.2f}s limit={args.mixed_timeout:.0f}s")
        # 终态不可逆：已 cancelled 的 Job 再用原令牌写结果必须被拒（不假成功、不复活）
        if mixed_targets:
            probe_job = mixed_targets[0]
            probe_worker, probe_token = mixed_tokens[probe_job]
            late_status, late_body = await api.result(probe_job, probe_worker, probe_token, "succeeded")
            final_state = str(db_query(
                mysql_port, mysql_password,
                "SELECT state FROM harness_jobs WHERE job_id=%s", (probe_job,))[0]["state"])
            report.check("mixed-terminal-irreversible",
                         final_state == "cancelled" and late_status == 409,
                         f"state={final_state} late_result_http={late_status} reason={reason_of(late_body)}")

        # ---------------- 阶段 5：unknown 不自动重跑 ----------------
        remaining_running = db_query(
            mysql_port, mysql_password,
            "SELECT job_id FROM harness_jobs WHERE user_id=%s AND state='running'"
            " AND fencing_token IS NOT NULL LIMIT 1", (user_id,))
        if not remaining_running:
            # 混合阶段可能已把 running 全部取消：补一个 running fixture，保证本阶段可判定
            probe_key = hashlib.sha256(f"{MARK}-unknown-fixture".encode()).hexdigest()
            status, body = await api.create(task_id, run_id, key=probe_key)
            if status != 200:
                raise GateError(f"unknown 阶段补 fixture 失败：http={status}")
            fixture_id = str(data_of(body).get("job_id") or "")
            claim_status, _ = await api.claim(fixture_id, f"mw-w6-{uuid.uuid4().hex[:6]}")
            if claim_status != 200:
                raise GateError(f"unknown 阶段补 fixture claim 失败：http={claim_status}")
            remaining_running = [{"job_id": fixture_id}]
        unknown_job = str(remaining_running[0]["job_id"])
        db_execute(
            mysql_port, mysql_password,
            "UPDATE harness_jobs SET state='unknown', worker_id=NULL, fencing_token=NULL,"
            " lease_expires_at=NULL WHERE job_id=%s", (unknown_job,))
        attempt_before = int(db_query(
            mysql_port, mysql_password,
            "SELECT attempt_no FROM harness_jobs WHERE job_id=%s", (unknown_job,))[0]["attempt_no"])

        queued_list_status, queued_list_body = await api.list_jobs("queued")
        running_list_status, running_list_body = await api.list_jobs("running")
        listed_ids = {
            str(item.get("job_id"))
            for payload in (data_of(queued_list_body), data_of(running_list_body))
            for item in (payload.get("jobs") or [])
        }
        report.check("unknown-not-listed",
                     queued_list_status == 200 and running_list_status == 200
                     and unknown_job not in listed_ids,
                     f"queued_http={queued_list_status} running_http={running_list_status} "
                     f"listed={len(listed_ids)}")

        unknown_claim_status, unknown_claim_body = await api.claim(unknown_job, f"mw-w5-{uuid.uuid4().hex[:6]}")
        report.check("unknown-claim-409",
                     unknown_claim_status == 409 and reason_of(unknown_claim_body) == "JOB_UNKNOWN",
                     f"http={unknown_claim_status} reason={reason_of(unknown_claim_body)}")

        await asyncio.sleep(2.0)
        unknown_after = db_query(
            mysql_port, mysql_password,
            "SELECT state, attempt_no FROM harness_jobs WHERE job_id=%s", (unknown_job,))[0]
        retry_children = int(db_query(
            mysql_port, mysql_password,
            "SELECT COUNT(*) AS n FROM harness_jobs WHERE retry_of_job_id=%s", (unknown_job,))[0]["n"])
        report.check("unknown-not-auto-rerun",
                     str(unknown_after["state"]) == "unknown"
                     and int(unknown_after["attempt_no"]) == attempt_before
                     and retry_children == 0,
                     f"state={unknown_after['state']} attempt_no={unknown_after['attempt_no']} "
                     f"retry_children={retry_children}")

        # ---------------- 阶段 6：并发人工 retry 只产生一条直接链 ----------------
        # 造一个确定性的 failed Job：新建 → claim → result(failed)，不依赖前序阶段的残留
        fail_key = hashlib.sha256(f"{MARK}-retry-fixture".encode()).hexdigest()
        fail_status, fail_body = await api.create(task_id, run_id, key=fail_key)
        if fail_status != 200:
            # 队列可能已被填满：先取消一个可取消 Job 腾出配额，再重试创建
            db_execute(
                mysql_port, mysql_password,
                "UPDATE harness_jobs SET state='cancelled', cancelled=1, finished_at=NOW()"
                " WHERE user_id=%s AND state='queued' ORDER BY created_at ASC LIMIT 1", (user_id,))
            fail_status, fail_body = await api.create(task_id, run_id, key=fail_key)
        if fail_status != 200:
            raise GateError(f"retry fixture 创建失败：http={fail_status}")
        failed_job = str(data_of(fail_body).get("job_id") or "")
        fail_worker = f"mw-w7-{uuid.uuid4().hex[:6]}"
        claim_status, claim_body = await api.claim(failed_job, fail_worker)
        if claim_status != 200:
            raise GateError(f"retry fixture claim 失败：http={claim_status}")
        fail_token = str(data_of(claim_body).get("fencing_token") or "")
        fail_result_status, _ = await api.result(failed_job, fail_worker, fail_token, "failed")
        report.check("retry-fixture-failed",
                     fail_result_status == 200
                     and str(db_query(mysql_port, mysql_password,
                                      "SELECT state FROM harness_jobs WHERE job_id=%s",
                                      (failed_job,))[0]["state"]) == "failed",
                     f"http={fail_result_status} job_id={failed_job[:8]}")

        async def retry_once() -> tuple[int, str]:
            async with httpx.AsyncClient(base_url=base_url, timeout=25, trust_env=False) as client:
                response = await client.post(
                    f"/api/v1/jobs/{failed_job}/retry",
                    headers={"Authorization": f"Bearer {user_token}"})
            payload = data_of(response.json() if response.content else {})
            job = payload.get("job") if isinstance(payload.get("job"), dict) else {}
            return int(response.status_code), str(job.get("job_id") or "")

        retry_results = await asyncio.gather(retry_once(), retry_once())
        retry_ids = {job_id for status, job_id in retry_results if status == 200 and job_id}
        retry_children = int(db_query(
            mysql_port, mysql_password,
            "SELECT COUNT(*) AS n FROM harness_jobs WHERE retry_of_job_id=%s", (failed_job,))[0]["n"])
        report.check("retry-idempotent",
                     [status for status, _ in retry_results].count(200) == 2
                     and len(retry_ids) == 1 and retry_children == 1,
                     f"statuses={[s for s, _ in retry_results]} distinct_job_ids={len(retry_ids)} "
                     f"children={retry_children}")

        duplicate_blocked = False
        try:
            db_execute(
                mysql_port, mysql_password,
                "INSERT INTO harness_jobs (job_id,idempotency_key,task_id,run_id,retry_of_job_id,"
                "retry_depth,agent_id,user_id,tool,args_hash,state,spool_ref)"
                " VALUES (%s,%s,%s,%s,%s,1,%s,%s,'shell_exec',%s,'queued','')",
                (str(uuid.uuid4()), hashlib.sha256(uuid.uuid4().hex.encode()).hexdigest(),
                 task_id, run_id, failed_job, agent_id, user_id, "0" * 64),
            )
        except Exception as exc:  # noqa: BLE001 - 期望唯一约束拒绝
            duplicate_blocked = "Duplicate" in type(exc).__name__ or "1062" in str(exc)
        report.check("retry-source-unique-db", duplicate_blocked,
                     "同一原 Job 的第二条直接 retry 被唯一约束拒绝")

        print("[INFO] all phases executed", flush=True)
    finally:
        sync_client.close()


def parse_args(argv: Sequence[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="H1-02 多 worker 并发 harness 门禁")
    parser.add_argument("--jar", default=None, help="现成 jar 路径（默认取 target 下最新）")
    parser.add_argument("--keep", action="store_true", help="保留临时目录与容器")
    parser.add_argument("--ready-timeout", type=float, default=180.0, help="Java 健康检查超时（秒）")
    parser.add_argument("--mixed-timeout", type=float, default=60.0, help="混合并发阶段超时（秒）")
    return parser.parse_args(argv)


def main(argv: Sequence[str] | None = None) -> int:
    args = parse_args(argv)
    report = CheckLog()
    secrets_to_hide: list[str] = []
    services: list[ServiceProcess] = []
    containers: list[str] = []
    started = time.monotonic()

    temp = Path(tempfile.mkdtemp(prefix="verbot-mwgate-"))
    print(f"[INFO] temp={temp} mark={MARK}", flush=True)
    exit_code = 0
    try:
        try:
            asyncio.run(run_gate(args, report, temp, secrets_to_hide, services, containers))
        except GateError as exc:
            print(f"[BLOCKED] {redact(exc, secrets_to_hide)}", flush=True)
            exit_code = 2
        except Exception as exc:  # noqa: BLE001 - 未预期异常也要给现场
            print(f"[ERROR] {type(exc).__name__}: {redact(exc, secrets_to_hide)}", flush=True)
            for service in services:
                tail = service.tail(40)
                if tail:
                    print(f"--- {service.name} tail ---\n{tail}", flush=True)
            exit_code = 1
    finally:
        for service in services:
            service.stop()
        if not args.keep:
            for name in containers:
                docker_remove(name)
            shutil.rmtree(temp, ignore_errors=True)
        else:
            print(f"[INFO] kept temp={temp} containers={containers}", flush=True)

    report.summary(time.monotonic() - started)
    if exit_code == 2:
        print("STATUS=ENV_BLOCKED", flush=True)
        return 2
    if report.failed:
        return 1
    return exit_code


if __name__ == "__main__":
    sys.exit(main())
