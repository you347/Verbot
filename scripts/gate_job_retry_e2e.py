#!/usr/bin/env python3
"""Harness Job 公共人工重试真实 E2E（完全隔离：一次性 MySQL/Redis/Java + 临时 spool）。

隔离口径（与 ``scripts/gate_r10_team_long_e2e.py`` 对齐）
--------------------------------------------------------
1. MySQL / Redis 各起一个**一次性容器**，宿主端口随机（``-p 127.0.0.1::3306``），
   结束后 ``docker rm -f``；**绝不连接宿主 3307/6380/8000/8082**。
2. 测试用户与 workspace 随机生成（username/phone/workspace 全在临时目录），
   不使用固定 ``user_id=1`` 与仓库内 ``demo-workspace``。
3. ``HARNESS_SPOOL_DIR`` 指向本次临时目录，``harness_spool_root()`` 随之生效，结束删除。
4. Java 用随机 ``server.port``，只透传 ``SAFE_ENV_KEYS`` 白名单变量 + 本次生成的
   MySQL/Redis/JWT/内部密钥；**不读取、不打印宿主 .env 里的任何真实密钥**。
5. Token：脚本内用注入给 Java 的同一 ``JWT_SECRET`` 本地签发 HS256 测试 token；
   若产品侧不接受该 token，则如实输出 ``[CONFLICT]`` 并退回“隔离用户手机验证码登录”
   （验证码由脚本直接写入临时库，不依赖任何宿主凭据），断言与输出格式不变。
6. 建库：``database/schema.sql`` + ``database/seed.sql`` 由 MySQL 容器初始化；
   ``harness_jobs.retry_*`` 列缺失时才补跑 ``2026-11-29_job_retry.sql``。
7. ``finally`` 停进程、删容器（含残留沙箱容器）、删临时目录，并输出
   ``isolated-cleanup`` 检查项。

保留的断言语义（不得削弱）：submit-original / original-failed / retry-created /
retry-lineage（retry_of_job_id + retry_depth=1）/ retry-idempotent / retry-executed /
retry-request-replayed（stdout 含 marker）/ unknown-not-retryable（409）。

前置依赖：Docker（镜像 ``mysql:8.0``、``redis/redis-stack:latest``、
``verbot-sandbox:py3.13-prebuilt``）、JDK、Maven（未用 ``--jar/--skip-build`` 时需要），
以及一个装好 ``httpx/pymysql`` 的 Python 解释器（即跑本仓库服务的环境）。

运行示例::

    python scripts/gate_job_retry_e2e.py                # 现场 mvn package 后跑
    python scripts/gate_job_retry_e2e.py --skip-build   # 复用最新 target/*.jar
    python scripts/gate_job_retry_e2e.py --jar backend-java/target/verbot-backend-x.jar
"""

from __future__ import annotations

import argparse
import asyncio
import base64
import hashlib
import hmac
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
AI_DIR = REPO / "ai-python"
JAVA_POM = REPO / "backend-java" / "pom.xml"
JAVA_TARGET = REPO / "backend-java" / "target"
DATABASE_DIR = REPO / "database"
RETRY_MIGRATION = DATABASE_DIR / "migrations" / "2026-11-29_job_retry.sql"

#: 子进程/本进程只透传这些「非密钥」宿主变量。
SAFE_ENV_KEYS = (
    "SystemRoot", "WINDIR", "COMSPEC", "PATHEXT", "PATH", "HOME", "USERPROFILE",
    "LOCALAPPDATA", "APPDATA", "TEMP", "TMP", "LANG", "LC_ALL", "TZ",
)

#: 这些变量的宿主值一律不得进入子进程，也不得作为本次配置来源。
SECRET_ENV_KEYS = (
    "DASHSCOPE_API_KEY", "KWEY_AGENT_TOKEN", "QQ_Mail", "VERBOT_MAIL_AUTH_CODE",
    "VERBOT_MAIL_PASSWORD", "JWT_SECRET", "VERBOT_INTERNAL_KEY", "INTERNAL_KEY",
    "API_KEY_SECRET", "VERBOT_API_KEY_AES_KEY", "MYSQL_PASSWORD", "REDIS_PASSWORD",
    "BREEZE_TTS_API_KEY",
)

#: 宿主既有服务的端口：本次运行绝不允许复用。
FORBIDDEN_PORTS = frozenset({3307, 6380, 8000, 8082})
FORBIDDEN_PORTS_TEXT = "3307/6380/8000/8082"

MARK = f"JOB-RETRY-E2E-{uuid.uuid4().hex[:10]}"


class GateError(RuntimeError):
    """门禁失败；文案由调用方脱敏后输出。"""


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
        # 保持既有输出格式：最后一行仍是 "JOB RETRY RESULT PASS=n FAIL=m"。
        print(f"JOB RETRY RESULT PASS={passed} FAIL={failed}", flush=True)
        print(f"DURATION={duration:.1f}s", flush=True)
        if self.failed:
            print("FAILED=" + ",".join(self.failed), flush=True)


# ---------------------------------------------------------------------------
# 通用工具（与 R-10 同口径）
# ---------------------------------------------------------------------------


def redact(value: Any, secrets_to_hide: Iterable[str]) -> str:
    text = str(value)
    for secret in sorted({s for s in secrets_to_hide if s}, key=len, reverse=True):
        text = text.replace(secret, "<redacted>")
    return text


def safe_child_env(overrides: Mapping[str, str]) -> dict[str, str]:
    """仅白名单宿主变量 + 本次显式注入；绝不继承宿主密钥。"""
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


def is_under(path: Path, parent: Path) -> bool:
    """Windows 大小写/短路径差异下更稳的“目录包含”判断。"""
    try:
        return path.resolve().is_relative_to(parent.resolve())
    except (OSError, ValueError):
        return False


def run_command(
    command: Sequence[str], *,
    env: Mapping[str, str] | None = None,
    cwd: Path | None = None,
    timeout: float = 120,
) -> subprocess.CompletedProcess[str]:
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
    """子进程服务：启动 / 抓日志 / tail（脱敏）/ 停止。"""

    def __init__(
        self, name: str, command: Sequence[str], *,
        env: Mapping[str, str], cwd: Path, log_path: Path,
        secrets_to_hide: Iterable[str],
    ) -> None:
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
                    subprocess.run(
                        ["taskkill", "/PID", str(process.pid), "/T", "/F"],
                        capture_output=True, timeout=20,
                    )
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
# Docker（随机端口 + 一次性容器）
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
        # env-file 含本次临时口令；Docker stderr 原样回显有泄漏风险，统一省略。
        raise GateError("隔离容器启动失败（Docker stderr 已省略）")


def docker_port(name: str, container_port: str) -> int:
    result = run_command(["docker", "port", name, container_port], timeout=30)
    if result.returncode != 0 or not result.stdout.strip():
        raise GateError(f"读取隔离容器端口失败：{name}")
    return int(result.stdout.strip().splitlines()[-1].rsplit(":", 1)[1])


def docker_remove(name: str) -> bool:
    result = run_command(["docker", "rm", "-f", name], timeout=60)
    return result.returncode == 0


def docker_remove_sandbox(job_ids: Sequence[str]) -> tuple[int, int]:
    """按 label 清理本次 Job 的沙箱容器（正常应已被 --rm 收口，属兜底）。

    返回 ``(发现数, 清理后残留数)``；只在仍有残留时判失败。
    """
    found = 0
    leftover = 0
    for job_id in job_ids:
        if not job_id:
            continue
        filter_arg = f"label=verbot.job_id={job_id}"
        listed = run_command(["docker", "ps", "-aq", "--filter", filter_arg], timeout=30)
        if listed.returncode != 0:
            continue
        container_ids = listed.stdout.split()
        found += len(container_ids)
        for container_id in container_ids:
            run_command(["docker", "rm", "-f", container_id], timeout=45)
        after = run_command(["docker", "ps", "-aq", "--filter", filter_arg], timeout=30)
        if after.returncode == 0:
            leftover += len(after.stdout.split())
    return found, leftover


def redis_ping(port: int, password: str, timeout: float = 2.0) -> bool:
    """最小 RESP 客户端：只做 AUTH + PING（不引入额外依赖）。"""
    def command(sock: socket.socket, *parts: str) -> bytes:
        payload = f"*{len(parts)}\r\n" + "".join(
            f"${len(part.encode('utf-8'))}\r\n{part}\r\n" for part in parts
        )
        sock.sendall(payload.encode("utf-8"))
        return sock.recv(256)

    try:
        with socket.create_connection(("127.0.0.1", port), timeout=timeout) as sock:
            sock.settimeout(timeout)
            if password and not command(sock, "AUTH", password).startswith(b"+OK"):
                return False
            return b"+PONG" in command(sock, "PING")
    except OSError:
        return False


# ---------------------------------------------------------------------------
# MySQL（临时库）
# ---------------------------------------------------------------------------


def _pymysql():
    try:
        import pymysql  # noqa: PLC0415 - 延迟导入：--help / py_compile 不依赖驱动
        import pymysql.cursors
    except ImportError as exc:  # pragma: no cover - 环境缺失时的可读报错
        raise GateError("缺少依赖 pymysql（请在项目 Python 环境中运行）") from exc
    return pymysql


def mysql_connect(port: int, password: str):
    pymysql = _pymysql()
    return pymysql.connect(
        host="127.0.0.1", port=port, user="root", password=password, database="verbot",
        charset="utf8mb4", autocommit=True, cursorclass=pymysql.cursors.DictCursor,
        connect_timeout=3, read_timeout=20, write_timeout=20,
    )


def db_query(port: int, password: str, sql: str, params: Sequence[Any] = ()) -> list[dict[str, Any]]:
    connection = mysql_connect(port, password)
    try:
        with connection.cursor() as cursor:
            cursor.execute(sql, params)
            return list(cursor.fetchall())
    finally:
        connection.close()


def db_execute(port: int, password: str, sql: str, params: Sequence[Any] = ()) -> int:
    connection = mysql_connect(port, password)
    try:
        with connection.cursor() as cursor:
            affected = cursor.execute(sql, params)
        connection.commit()
        return int(affected)
    finally:
        connection.close()


def db_insert(port: int, password: str, sql: str, params: Sequence[Any] = ()) -> int:
    connection = mysql_connect(port, password)
    try:
        with connection.cursor() as cursor:
            cursor.execute(sql, params)
            new_id = int(cursor.lastrowid)
        connection.commit()
        return new_id
    finally:
        connection.close()


def copy_fresh_schema(init_dir: Path) -> list[str]:
    """只复制 schema/seed；consolidated schema 已含当前迁移，避免重放 ALTER。"""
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


def wait_mysql_ready(port: int, password: str, timeout: float = 180) -> None:
    """等待 schema 初始化完成（以本次真正依赖的表为准，不依赖 seed 内容）。"""
    deadline = time.monotonic() + timeout
    last_error = "未返回就绪行"
    while time.monotonic() < deadline:
        try:
            rows = db_query(
                port, password,
                "SELECT"
                " (SELECT COUNT(*) FROM information_schema.tables"
                "   WHERE table_schema='verbot' AND table_name='harness_jobs') AS jobs_table,"
                " (SELECT COUNT(*) FROM information_schema.tables"
                "   WHERE table_schema='verbot' AND table_name='task_runs') AS runs_table,"
                " (SELECT COUNT(*) FROM information_schema.tables"
                "   WHERE table_schema='verbot' AND table_name='users') AS users_table",
            )
            last_error = str(rows)
            if rows and int(rows[0]["jobs_table"]) == 1 \
                    and int(rows[0]["runs_table"]) == 1 and int(rows[0]["users_table"]) == 1:
                return
        except Exception as exc:  # noqa: BLE001 - 容器初始化期间连接拒绝/表未就绪
            last_error = type(exc).__name__
        time.sleep(1)
    raise GateError(f"隔离 MySQL 初始化超时：last={last_error}")


def ensure_retry_columns(port: int, password: str) -> bool:
    """缺失时才补跑迁移；返回是否执行了迁移（schema.sql 通常已包含）。"""
    def column_count() -> int:
        rows = db_query(
            port, password,
            "SELECT COUNT(*) AS n FROM information_schema.columns"
            " WHERE table_schema='verbot' AND table_name='harness_jobs'"
            " AND column_name IN ('retry_of_job_id','retry_depth')",
        )
        return int(rows[0]["n"]) if rows else 0

    if column_count() == 2:
        return False
    if not RETRY_MIGRATION.is_file():
        raise GateError("harness_jobs 缺少 retry 列且找不到迁移脚本")
    statements = [
        part.strip() for part in RETRY_MIGRATION.read_text(encoding="utf-8").split(";")
        if part.strip() and not all(
            line.strip().startswith("--") or not line.strip() for line in part.splitlines()
        )
    ]
    for statement in statements:
        db_execute(port, password, statement)
    if column_count() != 2:
        raise GateError("补跑 job_retry 迁移后仍缺少 retry 列")
    return True


# ---------------------------------------------------------------------------
# 隔离夹具：随机用户 / workspace / spool
# ---------------------------------------------------------------------------


def seed_isolated_user(port: int, mysql_password: str, workspace: Path, marker: str) -> dict[str, Any]:
    """创建独立用户 + Agent + 设置（不修改任何既有行；user_id 通常 != 1）。"""
    username = f"jobretry_{uuid.uuid4().hex[:12]}"
    phone = "199" + "".join(secrets.choice("0123456789") for _ in range(8))
    email = f"{username}@example.invalid"
    user_id = db_insert(
        port, mysql_password,
        "INSERT INTO users (username,password_hash,phone,phone_code,phone_verified_at,email,"
        "status,is_deleted,created_at,updated_at)"
        " VALUES (%s,%s,%s,'+86',NOW(),%s,1,0,NOW(),NOW())",
        (username, "isolated-e2e-not-a-real-password", phone, email),
    )
    api_key_id = db_insert(
        port, mysql_password,
        "INSERT INTO api_keys (user_id,provider,alias,encrypted_key,key_mask,model_name,is_active)"
        " VALUES (%s,'bailian',%s,'isolated-e2e-placeholder','iso-****','isolated-stub',1)",
        (user_id, marker),
    )
    agent_id = db_insert(
        port, mysql_password,
        "INSERT INTO agent_configs (user_id,name,role_description,system_prompt,api_key_id,"
        "model_name,max_turns,memory_enabled,workspace_path,status,is_deleted)"
        " VALUES (%s,%s,'隔离 E2E 测试 Agent','仅用于 Job 人工重试门禁；不发起模型调用。',"
        "%s,'isolated-stub',1,0,%s,'idle',0)",
        (user_id, marker, api_key_id, str(workspace)),
    )
    db_execute(
        port, mysql_password,
        "INSERT INTO user_settings (user_id,tts_enabled,workspace_paths) VALUES (%s,0,%s)",
        (user_id, json.dumps([str(workspace)], ensure_ascii=False)),
    )
    return {
        "username": username, "phone": phone, "user_id": user_id,
        "agent_id": agent_id, "api_key_id": api_key_id,
    }


def create_task_run(port: int, password: str, *, user_id: int, agent_id: int,
                    workspace: Path, marker: str) -> tuple[int, str, str]:
    """直接落库构造 task/task_run（不经过 Java 任务创建，避免引入调度/模型链路）。"""
    session_id = f"job-retry-{uuid.uuid4().hex[:10]}"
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
        # 注意：现网 schema 的 tasks 没有 origin 列（早期 gate 脚本里的 origin 已失效），
        # 这里只写 schema.sql 实际存在的列，避免 1054 Unknown column。
        "INSERT INTO tasks (session_id,user_id,agent_id,title,input_text,input_type,"
        "command_mode,workspace_path,status,is_deleted,created_at,updated_at)"
        " VALUES (%s,%s,%s,%s,'job retry e2e','text','goal',%s,'executing',0,NOW(),NOW())",
        (session_id, user_id, agent_id, marker, str(workspace)),
    )
    db_execute(
        port, password,
        "INSERT INTO task_runs (run_id,task_id,attempt_no,state,started_at,heartbeat_at,"
        "created_at,updated_at) VALUES (%s,%s,1,'running',NOW(),NOW(),NOW(),NOW())",
        (run_id, task_id),
    )
    return task_id, run_id, session_id


# ---------------------------------------------------------------------------
# JWT（本地签发 + 本地自校验）
# ---------------------------------------------------------------------------


def _b64url(raw: bytes) -> str:
    return base64.urlsafe_b64encode(raw).rstrip(b"=").decode("ascii")


def issue_local_jwt(user_id: int, jwt_secret: str, ttl_seconds: int = 7200) -> str:
    """按 Sa-Token ``StpLogicJwtForSimple`` 的 payload 形态签发 HS256 token。

    payload 与 sa-token-jwt 1.46 ``SaJwtTemplate.createToken`` 一致：
    ``loginType/loginId/deviceType/eff(ms)/rnStr``。签名密钥即注入给 Java 的 ``JWT_SECRET``。
    """
    now_ms = int(time.time() * 1000)
    header = {"alg": "HS256", "typ": "JWT"}
    payload = {
        "loginType": "login",
        "loginId": str(user_id),
        "deviceType": "",
        "eff": now_ms + ttl_seconds * 1000,
        "rnStr": secrets.token_hex(16),
    }
    signing_input = (
        f"{_b64url(json.dumps(header, separators=(',', ':')).encode())}."
        f"{_b64url(json.dumps(payload, separators=(',', ':')).encode())}"
    )
    signature = hmac.new(
        jwt_secret.encode("utf-8"), signing_input.encode("ascii"), hashlib.sha256
    ).digest()
    return f"{signing_input}.{_b64url(signature)}"


def verify_local_jwt(token: str, jwt_secret: str, user_id: int) -> bool:
    """本地复核签名与 claims（证明“用同一 secret 签发”这件事成立）。"""
    try:
        head, body, signature = token.split(".")
    except ValueError:
        return False
    expected = hmac.new(
        jwt_secret.encode("utf-8"), f"{head}.{body}".encode("ascii"), hashlib.sha256
    ).digest()
    if not hmac.compare_digest(_b64url(expected), signature):
        return False
    try:
        padded = body + "=" * (-len(body) % 4)
        payload = json.loads(base64.urlsafe_b64decode(padded.encode("ascii")))
    except (ValueError, UnicodeDecodeError):
        return False
    return (
        payload.get("loginType") == "login"
        and str(payload.get("loginId")) == str(user_id)
        and int(payload.get("eff", 0)) > int(time.time() * 1000)
    )


# ---------------------------------------------------------------------------
# Java 构建 / 健康检查
# ---------------------------------------------------------------------------


def newest_jar() -> Path | None:
    if not JAVA_TARGET.is_dir():
        return None
    candidates = [
        path for path in JAVA_TARGET.glob("verbot-backend-*.jar")
        if not path.name.endswith(".original")
    ]
    return max(candidates, key=lambda path: path.stat().st_mtime) if candidates else None


def resolve_jar(args: argparse.Namespace, temp: Path) -> Path:
    if args.jar:
        jar = Path(args.jar).expanduser().resolve()
        if not jar.is_file():
            raise GateError("--jar 指定的文件不存在")
        return jar
    if args.skip_build:
        jar = newest_jar()
        if jar is None:
            raise GateError("--skip-build 但 backend-java/target 下没有可执行 jar")
        return jar
    maven = shutil.which("mvn") or "mvn"
    build_env = safe_child_env({})
    if os.environ.get("JAVA_HOME"):
        build_env["JAVA_HOME"] = os.environ["JAVA_HOME"]
    result = run_command(
        [maven, "-q", "-f", str(JAVA_POM), "-DskipTests", "package"],
        cwd=REPO, env=build_env, timeout=900,
    )
    (temp / "java-build.log").write_text(
        result.stdout + result.stderr, encoding="utf-8", errors="replace",
    )
    if result.returncode != 0:
        raise GateError("Java 构建失败（详见脱敏日志尾部）")
    jar = newest_jar()
    if jar is None:
        raise GateError("Java 构建未产出可执行 jar")
    return jar


def wait_health(client: Any, url: str, process: ServiceProcess, timeout: float = 150) -> None:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if process.process is not None and process.process.poll() is not None:
            raise GateError(f"{process.name} 提前退出\n{process.tail()}")
        try:
            if client.get(url, timeout=2).status_code == 200:
                return
        except Exception:  # noqa: BLE001 - 启动期连接拒绝
            pass
        time.sleep(0.5)
    raise GateError(f"{process.name} 健康检查超时\n{process.tail()}")


# ---------------------------------------------------------------------------
# 认证：本地 JWT 优先，产品不接受时退回隔离用户验证码登录
# ---------------------------------------------------------------------------


def probe_user_token(client: Any, token: str) -> int:
    """用最小公共接口探测 token 是否被产品接受；返回 HTTP 状态码。"""
    try:
        response = client.get(
            "/api/v1/jobs", params={"limit": 1},
            headers={"Authorization": f"Bearer {token}"}, timeout=15,
        )
        return int(response.status_code)
    except Exception:  # noqa: BLE001 - 视为不可用
        return -1


def login_with_injected_code(client: Any, port: int, mysql_password: str,
                             phone: str, user_id: int) -> str:
    """向临时库存入一次性登录验证码，再走产品手机验证码登录（无宿主凭据）。

    安全修复 #6：Java 验证码已改为 HMAC-SHA256(server_secret, code) 入库；
    注入摘要必须使用 Java 同一密钥（VERBOT_VERIFICATION_CODE_SECRET 优先，否则 JWT_SECRET）。
    """
    import hmac
    import os

    secret = (os.getenv("VERBOT_VERIFICATION_CODE_SECRET") or os.getenv("JWT_SECRET") or "").strip()
    if not secret:
        raise GateError("验证码注入需要 VERBOT_VERIFICATION_CODE_SECRET 或 JWT_SECRET")
    code = f"{secrets.randbelow(1_000_000):06d}"
    digest = hmac.new(secret.encode("utf-8"), code.encode("utf-8"), hashlib.sha256).hexdigest()
    db_execute(
        port, mysql_password,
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
    body = response.json()
    data = body.get("data") if isinstance(body, dict) else None
    token = str((data or {}).get("token") or "") if isinstance(data, dict) else ""
    if not token:
        raise GateError("登录响应缺少 token")
    return token


# ---------------------------------------------------------------------------
# E2E
# ---------------------------------------------------------------------------


def wait_job_state(port: int, password: str, job_id: str, states: set[str],
                   timeout: float = 40) -> str:
    end = time.monotonic() + timeout
    last = ""
    while time.monotonic() < end:
        rows = db_query(
            port, password, "SELECT state FROM harness_jobs WHERE job_id=%s", (job_id,),
        )
        last = str((rows[0]["state"] if rows else "") or "")
        if last in states:
            return last
        time.sleep(0.2)
    return last


async def retry_job(base_url: str, token: str, job_id: str) -> tuple[int, dict[str, Any]]:
    import httpx  # noqa: PLC0415

    headers = {"Authorization": f"Bearer {token}", "Content-Type": "application/json"}
    async with httpx.AsyncClient(base_url=base_url, timeout=20, trust_env=False) as client:
        response = await client.post(f"/api/v1/jobs/{job_id}/retry", headers=headers)
    try:
        body = response.json()
    except ValueError:
        body = {"raw": response.text[:200]}
    return int(response.status_code), body if isinstance(body, dict) else {}


async def read_stdout(base_url: str, token: str, job_id: str) -> str:
    import httpx  # noqa: PLC0415

    headers = {"Authorization": f"Bearer {token}"}
    async with httpx.AsyncClient(base_url=base_url, timeout=20, trust_env=False) as client:
        response = await client.get(
            f"/api/v1/jobs/{job_id}/output",
            headers=headers, params={"stream": "stdout", "cursor": 0, "max_bytes": 65536},
        )
    if response.status_code != 200:
        raise GateError(f"读取 Job 输出失败：http={response.status_code}")
    data = response.json().get("data") or {}
    return str(data.get("chunk") or "")


async def run_e2e(
    args: argparse.Namespace, report: CheckLog, temp: Path,
    secrets_to_hide: list[str], services: list[ServiceProcess],
    containers: list[str], job_ids: list[str],
) -> None:
    import httpx  # noqa: PLC0415 - 延迟导入，保证 --help 不依赖第三方包

    marker = MARK
    # 遮蔽前先快照宿主密钥（仅用于断言“没有进入子进程”，绝不打印其值）。
    host_secret_values = [
        value for key, value in os.environ.items()
        if key.upper() in SECRET_ENV_KEYS and len(value) >= 6
    ]
    workspace = temp / "workspace"
    workspace.mkdir(parents=True, exist_ok=True)
    spool = temp / "spool"
    spool.mkdir(parents=True, exist_ok=True)
    (workspace / "e2e-note.txt").write_text("isolated job retry fixture\n", encoding="utf-8")

    # ---------------- 本次运行的全部临时凭据（仅内存/临时文件） ----------------
    mysql_password = secrets.token_urlsafe(24)
    redis_password = secrets.token_urlsafe(24)
    internal_key = secrets.token_urlsafe(32)
    jwt_secret = secrets.token_hex(32)
    api_key_secret = secrets.token_hex(32)
    secrets_to_hide.extend([mysql_password, redis_password, internal_key, jwt_secret, api_key_secret])

    # ---------------- MySQL ----------------
    init_dir = temp / "mysql-init"
    copied = copy_fresh_schema(init_dir)
    print(f"[INFO] isolated_init={','.join(copied)} marker={marker}", flush=True)

    mysql_env = temp / "mysql.env"
    mysql_env.write_text(
        f"MYSQL_ROOT_PASSWORD={mysql_password}\nMYSQL_DATABASE=verbot\nTZ=Asia/Shanghai\n",
        encoding="utf-8",
    )
    mysql_name = f"verbot-jobretry-mysql-{uuid.uuid4().hex[:10]}"
    containers.append(mysql_name)
    docker_run(
        mysql_name, "mysql:8.0", mysql_env, str(init_dir),
        ["--character-set-server=utf8mb4", "--collation-server=utf8mb4_unicode_ci",
         "--default-authentication-plugin=mysql_native_password"],
    )
    mysql_port = docker_port(mysql_name, "3306/tcp")
    wait_mysql_ready(mysql_port, mysql_password)
    migration_applied = ensure_retry_columns(mysql_port, mysql_password)
    retry_columns = db_query(
        mysql_port, mysql_password,
        "SELECT COUNT(*) AS n FROM information_schema.columns"
        " WHERE table_schema='verbot' AND table_name='harness_jobs'"
        " AND column_name IN ('retry_of_job_id','retry_depth')",
    )
    report.check(
        "isolated-db-schema",
        int(retry_columns[0]["n"]) == 2,
        f"harness_jobs.retry_columns={int(retry_columns[0]['n'])} "
        f"migration_applied={migration_applied}",
    )
    print(
        f"[INFO] mysql_ready isolated_port={mysql_port} retry_migration_applied={migration_applied}",
        flush=True,
    )

    # ---------------- Redis ----------------
    redis_env = temp / "redis.env"
    redis_env.write_text(f"REDIS_PASSWORD={redis_password}\nTZ=Asia/Shanghai\n", encoding="utf-8")
    redis_name = f"verbot-jobretry-redis-{uuid.uuid4().hex[:10]}"
    containers.append(redis_name)
    docker_run(
        redis_name, "redis/redis-stack:latest", redis_env,
        command=["sh", "-c", 'exec redis-stack-server --requirepass "$REDIS_PASSWORD"'],
    )
    redis_port = docker_port(redis_name, "6379/tcp")
    deadline = time.monotonic() + 90
    while not redis_ping(redis_port, redis_password):
        if time.monotonic() >= deadline:
            raise GateError("隔离 Redis 启动超时")
        time.sleep(0.5)
    print(f"[INFO] redis_ready isolated_port={redis_port}", flush=True)

    # ---------------- 进程级环境（先注入，再导入 app.*） ----------------
    java_port = free_port()
    java_return_port = free_port()
    for name, port in (("mysql", mysql_port), ("redis", redis_port), ("java", java_port)):
        if port in FORBIDDEN_PORTS:
            raise GateError(f"隔离端口与宿主服务冲突：{name}={port}（{FORBIDDEN_PORTS_TEXT}）")

    isolated_env = {
        # 遮蔽宿主同名密钥（进程内 settings 只认本次注入值）
        "MYSQL_HOST": "127.0.0.1", "MYSQL_PORT": str(mysql_port),
        "MYSQL_DATABASE": "verbot", "MYSQL_USER": "root", "MYSQL_PASSWORD": mysql_password,
        "REDIS_HOST": "127.0.0.1", "REDIS_PORT": str(redis_port), "REDIS_DB": "0",
        "REDIS_PASSWORD": redis_password,
        "JAVA_API_BASE_URL": f"http://127.0.0.1:{java_port}",
        "JWT_SECRET": jwt_secret, "VERBOT_INTERNAL_KEY": internal_key, "INTERNAL_KEY": "",
        "API_KEY_SECRET": api_key_secret, "VERBOT_API_KEY_AES_KEY": "",
        "DASHSCOPE_API_KEY": "", "KWEY_AGENT_TOKEN": "", "BREEZE_TTS_API_KEY": "",
        "QQ_Mail": "", "VERBOT_MAIL_AUTH_CODE": "", "VERBOT_MAIL_PASSWORD": "",
        # Harness 后台 Job（脚本进程内驱动 JobManager）
        "HARNESS_JOBS_ENABLED": "true", "HARNESS_SPOOL_DIR": str(spool),
        "HARNESS_JOB_MAX_CONCURRENT": "1", "HARNESS_HEARTBEAT_SECONDS": "2",
        "SANDBOX_OUTPUT_DIR": str(temp / "output"),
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
    report.check(
        "host-env-shadowed",
        settings.mysql_password.get_secret_value() == mysql_password
        and settings.redis_password.get_secret_value() == redis_password
        and settings.jwt_secret.get_secret_value() == jwt_secret
        and settings.internal_key.get_secret_value() == internal_key
        and int(settings.mysql_port) == mysql_port
        and settings.java_api_base_url.rstrip("/") == f"http://127.0.0.1:{java_port}"
        and str(settings.harness_spool_dir) == str(spool),
        "settings 的 mysql/redis/jwt/internal/java/spool 均为本次注入值",
    )
    report.check(
        "isolated-endpoints",
        mysql_port not in FORBIDDEN_PORTS and redis_port not in FORBIDDEN_PORTS
        and java_port not in FORBIDDEN_PORTS,
        f"mysql={mysql_port} redis={redis_port} java={java_port} forbidden={FORBIDDEN_PORTS_TEXT}",
    )
    report.check(
        "isolated-spool-configured",
        spool_root.is_absolute() and is_under(spool_root, temp),
        f"root_under_temp={is_under(spool_root, temp)}",
    )

    # ---------------- 随机用户 / workspace / task ----------------
    credentials = seed_isolated_user(mysql_port, mysql_password, workspace, marker)
    user_id = int(credentials["user_id"])
    agent_id = int(credentials["agent_id"])
    report.check(
        "isolated-test-user",
        user_id != 1 and credentials["username"].startswith("jobretry_"),
        f"user_id={user_id} agent_id={agent_id}",
    )
    report.check(
        "isolated-workspace",
        workspace.is_dir() and is_under(workspace, temp)
        and not is_under(workspace, REPO / "demo-workspace")
        and workspace.resolve() != (REPO / "demo-workspace").resolve(),
        "workspace_under_temp=True repo_demo_workspace=False",
    )
    task_id, run_id, _session_id = create_task_run(
        mysql_port, mysql_password, user_id=user_id, agent_id=agent_id,
        workspace=workspace.resolve(), marker=marker,
    )
    print(f"[INFO] fixture_ready task_id={task_id} run_id={run_id}", flush=True)

    # ---------------- Java ----------------
    jar = resolve_jar(args, temp)
    java_env = safe_child_env({
        "SERVER_PORT": str(java_port),
        "MYSQL_HOST": "127.0.0.1", "MYSQL_PORT": str(mysql_port), "MYSQL_DATABASE": "verbot",
        "MYSQL_USERNAME": "root", "MYSQL_PASSWORD": mysql_password,
        "REDIS_HOST": "127.0.0.1", "REDIS_PORT": str(redis_port), "REDIS_PASSWORD": redis_password,
        "JWT_SECRET": jwt_secret, "VERBOT_INTERNAL_KEY": internal_key, "API_KEY_SECRET": api_key_secret,
        "VERBOT_HARNESS_JOBS_ENABLED": "true",
        "VERBOT_HARNESS_SPOOL_DIR": str(spool),
        "VERBOT_WORKSPACE_ALLOWED_ROOTS": str(temp),
        "VERBOT_OUTPUT_ALLOWED_ROOTS": str(temp / "output"),
        "VERBOT_FILE_UPLOAD_DIR": str(temp / "uploads"),
        "PYTHON_BASE_URL": f"http://127.0.0.1:{java_return_port}",
        "VERBOT_TEAM_ENABLED": "false", "VERBOT_AUTONOMY_ENABLED": "false",
        "VERBOT_AUTONOMY_SCHEDULER_ENABLED": "false",
        "VERBOT_TASK_DISPATCH_SCANNER_ENABLED": "false",
        "TOOL_EXEC_LEDGER_ENABLED": "false",
        "TZ": "Asia/Shanghai", "LOG_LEVEL": "INFO",
    })
    injected_secret_names = {
        "JWT_SECRET", "VERBOT_INTERNAL_KEY", "API_KEY_SECRET",
        "MYSQL_PASSWORD", "REDIS_PASSWORD",
    }
    java_env_values = set(java_env.values())
    unexpected_secret_names = (set(SECRET_ENV_KEYS) & set(java_env)) - injected_secret_names
    leaked_host_values = [value for value in host_secret_values if value in java_env_values]
    report.check(
        "java-env-whitelisted",
        not unexpected_secret_names and not leaked_host_values,
        f"unexpected_secret_names={sorted(unexpected_secret_names)} "
        f"host_secret_values_leaked={len(leaked_host_values)}",
    )
    java_process = ServiceProcess(
        "java",
        ["java", "-jar", str(jar), f"--server.port={java_port}",
         "--spring.profiles.active=dev"],
        env=java_env, cwd=temp, log_path=temp / "java.log", secrets_to_hide=secrets_to_hide,
    )
    services.append(java_process)
    java_process.start()
    print(f"[INFO] java_starting port={java_port} jar={jar.name}", flush=True)

    base_url = f"http://127.0.0.1:{java_port}"
    async_client = httpx.Client(base_url=base_url, trust_env=False, timeout=30)
    try:
        wait_health(async_client, f"{base_url}/health", java_process, timeout=args.ready_timeout)
        print("[INFO] java_ready", flush=True)

        # ---------------- 认证：本地 JWT 优先 ----------------
        local_token = issue_local_jwt(user_id, jwt_secret)
        report.check(
            "jwt-local-signature",
            verify_local_jwt(local_token, jwt_secret, user_id),
            "HS256 + 注入 secret 本地自校验通过",
        )
        probe_status = probe_user_token(async_client, local_token)
        auth_path = "local-jwt"
        if probe_status != 200:
            auth_path = "login-fallback"
            print(
                "[CONFLICT] req5-local-jwt: 产品 Sa-Token 1.46 的 StpLogicJwtForSimple 仍要求"
                "服务端 token→loginId 映射（SaTokenDao，本项目为 JVM 内存实现），"
                f"仅本地签名 JWT 被拒（http={probe_status}）；"
                "已退回隔离用户手机验证码登录（验证码写入临时库，不读取宿主凭据）。",
                flush=True,
            )
            token = login_with_injected_code(
                async_client, mysql_port, mysql_password, credentials["phone"], user_id,
            )
        else:
            token = local_token
        secrets_to_hide.append(token)
        report.check("auth-established", bool(token), f"path={auth_path}")
        print(f"[INFO] jwt_local_accepted={probe_status == 200} auth_path={auth_path}", flush=True)

        # ---------------- JobManager（脚本进程内，spool 指向临时目录） ----------------
        client = HarnessJobClient(base_url=base_url)
        manager = JobManager(
            client=client,
            ws_sender=lambda _user, _message: asyncio.sleep(0),
            heartbeat_seconds=2,
            claim_interval=0.5,
            shutdown_timeout=5,
        )
        original_job_id = ""
        retry_job_id = ""
        try:
            started = await manager.start()
            report.check("job-manager-started", bool(started), f"enabled={settings.harness_jobs_enabled}")

            context = ToolCallContext(
                user_id=user_id,
                task_id=task_id,
                run_id=run_id,
                tool_call_id=f"retry-{uuid.uuid4().hex}",
                step_order=0,
            )
            submission = await submit_background_job(
                tool="shell_exec",
                payload={"command": "echo retry-run; exit 7"},
                timeout_s=30,
                client=client,
                context=context,
                spool_root=spool_root,
            )
            original_job_id = submission.job_id
            job_ids.append(original_job_id)
            request_path = spool_root / str(user_id) / str(task_id) / original_job_id / "request.json"
            report.check(
                "isolated-spool",
                submission.ok and request_path.is_file() and is_under(request_path, temp),
                f"request_json_in_temp={request_path.is_file()}",
            )
            report.check("submit-original", submission.ok, f"job_id={original_job_id}")

            original_state = await asyncio.to_thread(
                wait_job_state, mysql_port, mysql_password, original_job_id,
                {"failed", "timed_out"}, 45,
            ) if original_job_id else ""
            report.check("original-failed", original_state == "failed", original_state)

            status, body = await retry_job(base_url, token, original_job_id)
            data = body.get("data") if isinstance(body.get("data"), dict) else {}
            job = data.get("job") if isinstance(data.get("job"), dict) else {}
            retry_job_id = str(job.get("job_id") or "")
            job_ids.append(retry_job_id)
            report.check("retry-created", status == 200 and bool(retry_job_id), f"http={status}")
            report.check(
                "retry-lineage",
                job.get("retry_of_job_id") == original_job_id
                and int(job.get("retry_depth") or 0) == 1,
                json.dumps({
                    key: job.get(key)
                    for key in ("job_id", "retry_of_job_id", "retry_depth", "state")
                }),
            )

            status2, body2 = await retry_job(base_url, token, original_job_id)
            data2 = body2.get("data") if isinstance(body2.get("data"), dict) else {}
            job2 = data2.get("job") if isinstance(data2.get("job"), dict) else {}
            report.check(
                "retry-idempotent",
                status2 == 200 and job2.get("job_id") == retry_job_id,
                f"http={status2}",
            )

            retry_state = await asyncio.to_thread(
                wait_job_state, mysql_port, mysql_password, retry_job_id,
                {"failed", "timed_out", "succeeded"}, 60,
            ) if retry_job_id else ""
            report.check(
                "retry-executed",
                retry_state in {"failed", "timed_out", "succeeded"}, retry_state,
            )
            stdout = await read_stdout(base_url, token, retry_job_id) if retry_job_id else ""
            report.check("retry-request-replayed", "retry-run" in stdout, stdout.strip()[:200])

            db_execute(
                mysql_port, mysql_password,
                "UPDATE harness_jobs SET state='unknown', worker_id=NULL, fencing_token=NULL"
                " WHERE job_id=%s",
                (retry_job_id,),
            )
            status3, _ = await retry_job(base_url, token, retry_job_id)
            report.check("unknown-not-retryable", status3 == 409, f"http={status3}")
        finally:
            try:
                await manager.stop(timeout=8)
            except Exception as exc:  # noqa: BLE001 - 收尾不掩盖主断言
                print(f"[WARN] job-manager-stop {type(exc).__name__}", flush=True)
            try:
                await client.aclose()
            except Exception:  # noqa: BLE001
                pass
    finally:
        async_client.close()


def parse_args(argv: Sequence[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Harness Job 人工重试真实 E2E（一次性 MySQL/Redis/Java，不触达宿主服务）",
    )
    parser.add_argument("--jar", default="", help="复用指定可执行 jar（跳过 mvn package）")
    parser.add_argument("--skip-build", action="store_true",
                        help="复用 backend-java/target 下最新 jar，不执行 maven")
    parser.add_argument("--keep-temp", action="store_true",
                        help="失败排查时保留临时目录（默认删除；路径会打印）")
    parser.add_argument("--ready-timeout", type=float, default=150, help="Java 健康检查超时（秒）")
    args = parser.parse_args(argv)
    if args.jar and args.skip_build:
        parser.error("--jar 与 --skip-build 不能同时使用")
    return args


def main(argv: Sequence[str] | None = None) -> int:
    args = parse_args(argv)
    started = time.monotonic()
    report = CheckLog()
    temp = Path(tempfile.mkdtemp(prefix="verbot-jobretry-e2e-"))
    secrets_to_hide: list[str] = []
    services: list[ServiceProcess] = []
    containers: list[str] = []
    job_ids: list[str] = []
    try:
        asyncio.run(run_e2e(args, report, temp, secrets_to_hide, services, containers, job_ids))
    except GateError as exc:
        report.check("e2e-execution", False, redact(str(exc), secrets_to_hide)[:800])
        for service in services:
            tail = service.tail()
            if tail:
                print(f"[LOG] {service.name}\n{tail}", flush=True)
    except Exception as exc:  # noqa: BLE001 - 失败也要清理并返回可审计结果
        report.check(
            "e2e-execution", False, redact(f"{type(exc).__name__}: {exc}", secrets_to_hide)[:800],
        )
        for service in services:
            tail = service.tail()
            if tail:
                print(f"[LOG] {service.name}\n{tail}", flush=True)
    finally:
        stopped = 0
        for service in reversed(services):
            try:
                if service.stop():
                    stopped += 1
            except Exception as exc:  # noqa: BLE001
                report.check(f"stop-{service.name}", False, type(exc).__name__)

        removed = 0
        for name in reversed(containers):
            try:
                if docker_remove(name):
                    removed += 1
            except Exception as exc:  # noqa: BLE001
                report.check(f"remove-{name}", False, type(exc).__name__)

        sandbox_found, sandbox_leftover = 0, 0
        try:
            sandbox_found, sandbox_leftover = docker_remove_sandbox(job_ids)
        except Exception as exc:  # noqa: BLE001
            report.check("remove-sandbox", False, type(exc).__name__)

        if args.keep_temp:
            print(f"[INFO] keep-temp path={redact(temp, secrets_to_hide)}", flush=True)
        else:
            cleanup_deadline = time.monotonic() + 15
            while temp.exists() and time.monotonic() < cleanup_deadline:
                shutil.rmtree(temp, ignore_errors=True)
                if temp.exists():
                    time.sleep(0.5)

        temp_ok = args.keep_temp or not temp.exists()
        report.check(
            "isolated-cleanup",
            removed == len(containers) and temp_ok and sandbox_leftover == 0,
            f"containers={removed}/{len(containers)} "
            f"sandbox_found={sandbox_found} sandbox_leftover={sandbox_leftover} "
            f"processes_stopped={stopped}/{len(services)} temp_removed={temp_ok} "
            f"flags=process-scoped",
        )

    report.summary(time.monotonic() - started)
    return 1 if report.failed else 0


if __name__ == "__main__":
    raise SystemExit(main())
