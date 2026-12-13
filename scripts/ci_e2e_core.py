#!/usr/bin/env python3
"""核心 E2E（Linux CI 与本地可复用）：确定性 fake LLM 的任务全链路冒烟。

链路：
  Docker(MySQL/Redis) → Java(8082) → Python(8000) → Vite(5175)
  → scripts/smoke_compose_task.py（fake LLM，plan → approve → done → WS ticket）

设计边界：
  - 不构建/不启动 app profile 容器：CI 直接在 runner 上跑 Java/Python/前端进程，
    避免 Linux 上 C:/D:/E:/ 挂载与镜像构建时间；
  - 沙箱显式关闭（SANDBOX_ENABLED=false）：本冒烟只覆盖文件读取任务，不覆盖 exec；
  - 密钥只经环境变量传递，不打印、不落盘；失败时只输出日志尾部；
  - 默认不删除 MySQL/Redis 数据卷；CI 传 --reset-db/--cleanup 保证干净。

用法：
  python scripts/ci_e2e_core.py --skip-build --skip-frontend
  python scripts/ci_e2e_core.py --reset-db --cleanup
"""

from __future__ import annotations

import argparse
import json
import os
import secrets
import shutil
import socket
import subprocess
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path
from typing import Sequence

REPO = Path(__file__).resolve().parents[1]
AI_DIR = REPO / "ai-python"
SCRIPTS = REPO / "scripts"
COMPOSE_FILE = SCRIPTS / "docker-compose.yml"

SECRET_ENV_KEYS = {
    "MYSQL_PASSWORD",
    "REDIS_PASSWORD",
    "JWT_SECRET",
    "VERBOT_INTERNAL_KEY",
    "API_KEY_SECRET",
}
CONFLICT_PREFIXES = ("VERBOT_", "MYSQL_", "REDIS_", "JWT_", "DASHSCOPE_", "AG_", "SPRING_")


def log(message: str) -> None:
    print(f"[e2e] {message}", flush=True)


def build_command(executable: str, args: Sequence[str]) -> list[str]:
    """Windows 下 .cmd/.bat 需要经 cmd /c 执行。"""
    if os.name == "nt" and executable.lower().endswith((".cmd", ".bat")):
        return ["cmd", "/c", f'"{executable}"', *args]
    return [executable, *args]


def tool(name: str) -> str:
    found = shutil.which(name)
    if not found:
        raise RuntimeError(f"未找到命令：{name}")
    return found


def clean_env() -> dict[str, str]:
    env = os.environ.copy()
    for key in list(env):
        if key in SECRET_ENV_KEYS or key.startswith(CONFLICT_PREFIXES):
            env.pop(key, None)
    return env


def ensure_port_free(port: int, label: str) -> None:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        if sock.connect_ex(("127.0.0.1", port)) == 0:
            raise RuntimeError(f"{label} 端口 {port} 已被占用；请先停止本地同名服务")


def wait_http(url: str, timeout: float, process: subprocess.Popen[str] | None = None, label: str = "") -> None:
    deadline = time.monotonic() + timeout
    last_error: Exception | None = None
    while time.monotonic() < deadline:
        if process is not None and process.poll() is not None:
            raise RuntimeError(f"{label} 提前退出（exit={process.returncode}）")
        try:
            with urllib.request.urlopen(url, timeout=2) as response:
                if 200 <= response.status < 500:
                    return
        except (urllib.error.URLError, TimeoutError, ConnectionError) as exc:
            last_error = exc
        time.sleep(1)
    raise TimeoutError(f"等待 {label} 超时：{url}（{last_error}）")


def wait_container_healthy(name: str, timeout: float) -> None:
    deadline = time.monotonic() + timeout
    last_status = ""
    while time.monotonic() < deadline:
        result = subprocess.run(
            ["docker", "inspect", "--format", "{{.State.Health.Status}}", name],
            capture_output=True,
            text=True,
            check=False,
        )
        last_status = (result.stdout or result.stderr or "").strip()
        if result.returncode == 0 and last_status == "healthy":
            return
        if last_status == "unhealthy":
            raise RuntimeError(f"容器 {name} 状态 unhealthy")
        time.sleep(2)
    raise TimeoutError(f"等待容器 {name} healthy 超时（最后状态：{last_status}）")


def run(cmd: Sequence[str], *, cwd: Path | None = None, env: dict[str, str] | None = None,
        timeout: float | None = None, check: bool = True) -> subprocess.CompletedProcess[str]:
    rendered = " ".join(str(part) for part in cmd)
    log(f"$ {rendered}")
    result = subprocess.run(cmd, cwd=cwd, env=env, timeout=timeout, text=True)
    if check and result.returncode != 0:
        raise RuntimeError(f"命令失败（exit={result.returncode}）：{rendered}")
    return result


def compose(args: argparse.Namespace, *extra: str, env: dict[str, str]) -> list[str]:
    return [
        "docker",
        "compose",
        "-f",
        str(COMPOSE_FILE),
        *extra,
    ]


def start_dependencies(
    args: argparse.Namespace, *, jwt_secret: str, internal_key: str
) -> dict[str, str]:
    env = clean_env()
    env.update(
        {
            "MYSQL_DATABASE": "verbot",
            "MYSQL_PASSWORD": args.mysql_password,
            "REDIS_PASSWORD": args.redis_password,
            "VERBOT_MYSQL_PORT": str(args.mysql_port),
            "VERBOT_REDIS_PORT": str(args.redis_port),
            "VERBOT_REDISINSIGHT_PORT": str(args.redisinsight_port),
            # compose 用 ${VAR:?} 强制要求；clean_env 已清掉宿主真实密钥，
            # 这里显式注入本次运行生成（或 CI 传入）的同一组测试值。
            "JWT_SECRET": jwt_secret,
            "VERBOT_INTERNAL_KEY": internal_key,
        }
    )

    if args.reset_db:
        run(compose(args, "down", "-v", "--remove-orphans", env=env), cwd=REPO, env=env, check=False)

    run(compose(args, "up", "-d", "mysql", "redis", env=env), cwd=REPO, env=env, timeout=300)
    wait_container_healthy("verbot-mysql", args.startup_timeout)
    wait_container_healthy("verbot-redis", args.startup_timeout)
    log("MySQL / Redis healthy")
    return env


def apply_migrations(args: argparse.Namespace) -> None:
    """新库先按 manifest 基线登记，再 up 应用较新的迁移。

    schema.sql + seed.sql 已把结构/种子建到 ``deploy/version.json`` 的
    ``schema_version``；若直接 ``up``，会把历史数据迁移重放到已演进的
    schema 上（例如 skills.parameters 已被移除）而失败。
    """
    env = clean_env()
    env.update(
        {
            "MYSQL_HOST": "127.0.0.1",
            "MYSQL_PORT": str(args.mysql_port),
            "MYSQL_DATABASE": "verbot",
            "MYSQL_USER": "root",
            "MYSQL_PASSWORD": args.mysql_password,
        }
    )
    manifest = json.loads((REPO / "deploy" / "version.json").read_text(encoding="utf-8"))
    baseline = str(manifest.get("schema_version") or "").strip()
    if not baseline:
        raise RuntimeError("deploy/version.json 缺少 schema_version")
    steps = (
        ("baseline", ["baseline", "--to", baseline, "--yes"]),
        ("up", ["up", "--allow-use-rewrite"]),
    )
    # MySQL 容器 entrypoint 的临时实例通过 socket 响应 healthcheck，正式 TCP 实例稍后才就绪；
    # Docker 端口代理会先接受连接再断开（Lost connection），因此对迁移做有限重试。
    for attempt in range(1, 7):
        failed_step = ""
        for label, extra in steps:
            result = run(
                [sys.executable, str(SCRIPTS / "db_migrate.py"), *extra],
                cwd=REPO,
                env=env,
                timeout=300,
                check=False,
            )
            if result.returncode != 0:
                failed_step = label
                break
        if not failed_step:
            log(f"database migrations applied（baseline={baseline}）")
            return
        if attempt >= 6:
            raise RuntimeError(f"db_migrate {failed_step} 连续 6 次失败；MySQL 可能未就绪")
        log(f"db_migrate {failed_step} 第 {attempt} 次失败，3 秒后重试（等待 MySQL 正式实例）")
        time.sleep(3)


def find_jar() -> Path:
    candidates = [
        path
        for path in (REPO / "backend-java" / "target").glob("verbot-backend-*.jar")
        if not path.name.endswith(".original")
    ]
    if not candidates:
        raise RuntimeError("未找到 backend-java/target/verbot-backend-*.jar；先执行 mvn package")
    return max(candidates, key=lambda item: item.stat().st_mtime)


def build_jar(args: argparse.Namespace) -> Path:
    if args.skip_build:
        jar = find_jar()
        log(f"复用 jar：{jar}")
        return jar
    mvn = tool("mvn")
    run(
        build_command(
            mvn,
            ["-B", "-ntp", "-q", "-f", str(REPO / "backend-java" / "pom.xml"), "-DskipTests", "package"],
        ),
        cwd=REPO,
        timeout=900,
    )
    jar = find_jar()
    log(f"构建完成：{jar}")
    return jar


def start_process(
    cmd: Sequence[str],
    *,
    cwd: Path,
    env: dict[str, str],
    log_path: Path,
) -> tuple[subprocess.Popen[str], object]:
    log_path.parent.mkdir(parents=True, exist_ok=True)
    handle = log_path.open("w", encoding="utf-8", errors="replace")
    process = subprocess.Popen(cmd, cwd=cwd, env=env, stdout=handle, stderr=subprocess.STDOUT, text=True)
    return process, handle


def tail(path: Path, lines: int = 80) -> str:
    if not path.is_file():
        return f"<missing: {path}>"
    content = path.read_text(encoding="utf-8", errors="replace").splitlines()
    return "\n".join(content[-lines:])


def stop_process(process: subprocess.Popen[str] | None, label: str) -> None:
    if process is None or process.poll() is not None:
        return
    log(f"停止 {label} ...")
    if os.name == "nt":
        subprocess.run(
            ["taskkill", "/PID", str(process.pid), "/T", "/F"],
            capture_output=True,
            check=False,
        )
    else:
        process.terminate()
    try:
        process.wait(timeout=10)
    except subprocess.TimeoutExpired:
        process.kill()
        process.wait(timeout=5)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Verbot 核心 E2E（fake LLM + 真 Java/Python/前端）")
    parser.add_argument("--work-dir", default=str(REPO / ".run" / "ci-e2e"))
    parser.add_argument("--mysql-port", type=int, default=3307)
    parser.add_argument("--redis-port", type=int, default=6380)
    parser.add_argument("--redisinsight-port", type=int, default=18002)
    parser.add_argument("--java-port", type=int, default=8082)
    parser.add_argument("--python-port", type=int, default=8000)
    parser.add_argument("--frontend-port", type=int, default=5175)
    parser.add_argument("--fake-llm-port", type=int, default=18099)
    parser.add_argument("--startup-timeout", type=float, default=240)
    parser.add_argument("--smoke-timeout", type=float, default=180)
    parser.add_argument("--skip-build", action="store_true", help="复用已有 jar")
    parser.add_argument("--skip-frontend", action="store_true", help="跳过 Vite（此时 smoke 会失败，仅用于调试后端）")
    parser.add_argument("--reset-db", action="store_true", help="启动前清空 compose 数据卷（CI 用）")
    parser.add_argument("--cleanup", action="store_true", help="结束后停止 MySQL/Redis 并清空数据卷")
    parser.add_argument("--dry-run", action="store_true", help="只打印计划，不启动任何进程")
    args = parser.parse_args(argv)

    work_dir = Path(args.work_dir).resolve()
    workspace = work_dir / "workspace"
    # 产品语义：工作区必须是根目录下的具体项目文件夹，不能直接用根目录。
    workspace_project = workspace / "project"
    output = work_dir / "output"
    spool = work_dir / "spool"
    uploads = work_dir / "uploads"
    data_dir = work_dir / "data"
    logs = work_dir / "logs"
    for path in (workspace, workspace_project, output, spool, uploads, data_dir, logs):
        path.mkdir(parents=True, exist_ok=True)

    args.mysql_password = os.environ.get("MYSQL_PASSWORD") or f"ci-mysql-{secrets.token_hex(8)}"
    args.redis_password = os.environ.get("REDIS_PASSWORD") or secrets.token_hex(16)
    jwt_secret = os.environ.get("JWT_SECRET") or secrets.token_hex(32)
    internal_key = os.environ.get("VERBOT_INTERNAL_KEY") or secrets.token_hex(16)
    api_key_secret = os.environ.get("API_KEY_SECRET") or secrets.token_hex(32)

    log(f"work_dir = {work_dir}")
    log(f"java={args.java_port} python={args.python_port} frontend={args.frontend_port} fake_llm={args.fake_llm_port}")

    if args.dry_run:
        log("dry-run：将启动 Docker(MySQL/Redis)、Java、Python、Vite，然后运行 smoke_compose_task.py")
        return 0

    for port, label in (
        (args.java_port, "Java"),
        (args.python_port, "Python"),
        (args.frontend_port, "Vite"),
        (args.fake_llm_port, "fake LLM"),
    ):
        ensure_port_free(port, label)

    if not args.skip_frontend and not (REPO / "frontend" / "node_modules").is_dir():
        raise RuntimeError("frontend/node_modules 缺失；先执行 npm ci --prefix frontend")

    java_process: subprocess.Popen[str] | None = None
    python_process: subprocess.Popen[str] | None = None
    frontend_process: subprocess.Popen[str] | None = None
    java_log_handle = python_log_handle = frontend_log_handle = None
    failed = True

    try:
        start_dependencies(args, jwt_secret=jwt_secret, internal_key=internal_key)
        apply_migrations(args)

        jar = build_jar(args)

        java_env = clean_env()
        java_env.update(
            {
                "MYSQL_HOST": "127.0.0.1",
                "MYSQL_PORT": str(args.mysql_port),
                "MYSQL_USERNAME": "root",
                "MYSQL_PASSWORD": args.mysql_password,
                "REDIS_HOST": "127.0.0.1",
                "REDIS_PORT": str(args.redis_port),
                "REDIS_PASSWORD": args.redis_password,
                "JWT_SECRET": jwt_secret,
                "VERBOT_INTERNAL_KEY": internal_key,
                "API_KEY_SECRET": api_key_secret,
                "PYTHON_BASE_URL": f"http://127.0.0.1:{args.python_port}",
                "VERBOT_AUTH_LOCAL_CODE_ENABLED": "true",
                "VERBOT_WORKSPACE_ALLOWED_ROOTS": str(workspace),
                "VERBOT_WORKSPACE_HOST_ROOT": str(workspace),
                "VERBOT_WORKSPACE_CONTAINER_ROOT": str(workspace),
                "VERBOT_WORKSPACE_DEFAULT_DIR": str(workspace_project),
                "VERBOT_WORKSPACE_OUTPUT_HOST_ROOT": str(output),
                "VERBOT_WORKSPACE_OUTPUT_CONTAINER_ROOT": str(output),
                "VERBOT_OUTPUT_ALLOWED_ROOTS": str(output),
                "VERBOT_FILE_UPLOAD_DIR": str(uploads),
                "VERBOT_HARNESS_SPOOL_DIR": str(spool),
                "MANAGEMENT_ENDPOINTS_WEB_EXPOSURE_INCLUDE": "health",
            }
        )
        java_process, java_log_handle = start_process(
            build_command(tool("java"), ["-jar", str(jar)]),
            cwd=REPO,
            env=java_env,
            log_path=logs / "java.log",
        )
        wait_http(f"http://127.0.0.1:{args.java_port}/health", args.startup_timeout, java_process, "Java")
        log("Java healthy")

        python_env = clean_env()
        python_env.update(
            {
                "SERVICE_HOST": "127.0.0.1",
                "SERVICE_PORT": str(args.python_port),
                "MYSQL_HOST": "127.0.0.1",
                "MYSQL_PORT": str(args.mysql_port),
                "MYSQL_DATABASE": "verbot",
                "MYSQL_USER": "root",
                "MYSQL_PASSWORD": args.mysql_password,
                "REDIS_HOST": "127.0.0.1",
                "REDIS_PORT": str(args.redis_port),
                "REDIS_DB": "0",
                "REDIS_PASSWORD": args.redis_password,
                "JAVA_API_BASE_URL": f"http://127.0.0.1:{args.java_port}",
                "VERBOT_INTERNAL_KEY": internal_key,
                "JWT_SECRET": jwt_secret,
                "DASHSCOPE_API_KEY": "fake-ci-key",
                "DASHSCOPE_BASE_URL": f"http://127.0.0.1:{args.fake_llm_port}/v1",
                "SANDBOX_ENABLED": "false",
                "CHROMA_PERSIST_DIR": str(data_dir / "chroma"),
                "VERBOT_CHECKPOINT_DB": str(data_dir / "checkpoints.sqlite"),
                "VERBOT_EFFECTS_DB": str(data_dir / "effects.sqlite"),
                "SANDBOX_OUTPUT_DIR": str(output),
                "HARNESS_SPOOL_DIR": str(spool),
            }
        )
        python_process, python_log_handle = start_process(
            [sys.executable, "main.py", "--host", "127.0.0.1", "--port", str(args.python_port)],
            cwd=AI_DIR,
            env=python_env,
            log_path=logs / "python.log",
        )
        wait_http(f"http://127.0.0.1:{args.python_port}/health", args.startup_timeout, python_process, "Python")
        log("Python healthy")

        if not args.skip_frontend:
            frontend_env = clean_env()
            frontend_process, frontend_log_handle = start_process(
                build_command(
                    tool("npm"),
                    [
                        "--prefix",
                        "frontend",
                        "run",
                        "dev",
                        "--",
                        "--host",
                        "127.0.0.1",
                        "--port",
                        str(args.frontend_port),
                        "--strictPort",
                    ],
                ),
                cwd=REPO,
                env=frontend_env,
                log_path=logs / "frontend.log",
            )
            wait_http(
                f"http://127.0.0.1:{args.frontend_port}/",
                args.startup_timeout,
                frontend_process,
                "Vite",
            )
            log("Vite healthy")

        smoke_env = clean_env()
        smoke_env.update(
            {
                "MYSQL_PASSWORD": args.mysql_password,
                "API_KEY_SECRET": api_key_secret,
            }
        )
        smoke_cmd = [
            sys.executable,
            str(SCRIPTS / "smoke_compose_task.py"),
            "--java-url",
            f"http://127.0.0.1:{args.java_port}",
            "--python-url",
            f"http://127.0.0.1:{args.python_port}",
            "--frontend-url",
            f"http://127.0.0.1:{args.frontend_port}",
            "--mysql-host",
            "127.0.0.1",
            "--mysql-port",
            str(args.mysql_port),
            "--workspace",
            str(workspace_project),
            "--fake-llm-port",
            str(args.fake_llm_port),
            "--timeout",
            str(args.smoke_timeout),
        ]
        run(smoke_cmd, cwd=REPO, env=smoke_env, timeout=args.smoke_timeout + 60)
        failed = False
        return 0
    except Exception as exc:  # noqa: BLE001
        print(f"[e2e][FAIL] {type(exc).__name__}: {exc}", flush=True)
        for name in ("java", "python", "frontend"):
            print(f"\n----- {name}.log (tail) -----", flush=True)
            print(tail(logs / f"{name}.log"), flush=True)
        return 1
    finally:
        stop_process(frontend_process, "Vite")
        stop_process(python_process, "Python")
        stop_process(java_process, "Java")
        for handle in (frontend_log_handle, python_log_handle, java_log_handle):
            if handle is not None:
                handle.close()
        if args.cleanup:
            cleanup_env = clean_env()
            cleanup_env.update(
                {
                    "MYSQL_PASSWORD": args.mysql_password,
                    "REDIS_PASSWORD": args.redis_password,
                    "JWT_SECRET": jwt_secret,
                    "VERBOT_INTERNAL_KEY": internal_key,
                    "VERBOT_MYSQL_PORT": str(args.mysql_port),
                    "VERBOT_REDIS_PORT": str(args.redis_port),
                    "VERBOT_REDISINSIGHT_PORT": str(args.redisinsight_port),
                }
            )
            run(
                compose(args, "down", "-v", "--remove-orphans", env=cleanup_env),
                cwd=REPO,
                env=cleanup_env,
                check=False,
            )
        if failed:
            log("E2E 失败：日志已保留在上面的 work_dir/logs")


if __name__ == "__main__":
    raise SystemExit(main())
