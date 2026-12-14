#!/usr/bin/env python3
"""R1-B 工具账本水合 E2E 门禁（骨架；隔离 MySQL + Java，缺依赖即 SKIP）。

覆盖目标（04 §6.2，待 R1-B 合入后补齐业务断言）：

1. 超长工具结果 → 折叠 → 模型侧拿到 ``tool_result_events#id`` 脚注；
2. ``tool_result_read`` 取回中段，内容 sha256/offset 与账本一致；
3. 滑出、历史压缩后仍保留坐标；
4. 越权 task/user 返回 404；
5. Java 503 / 断网时工具失败，不产生“成功”脚注。

本卡只交付**可运行骨架**：静态核对契约/迁移/模块；``--mode live`` 启动隔离栈并
探测 Java GET 路由，业务断言待 R1-B 合入后补齐；不自动 Maven 构建；SKIP 不计 PASS。

运行::

    py -3.14 scripts/gate_context_ledger_e2e.py --mode offline
    py -3.14 scripts/gate_context_ledger_e2e.py --mode live --jar backend-java/target/verbot.jar
"""

from __future__ import annotations

import argparse
import json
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
    docker_port,
    docker_remove,
    docker_run,
    free_port,
    newest_jar,
    safe_child_env,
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
    parser = argparse.ArgumentParser(description="R1-B 工具账本水合 E2E 门禁（骨架）")
    parser.add_argument("--mode", choices=("offline", "live", "auto"), default="auto")
    parser.add_argument("--jar", help="指定 Java jar（默认复用 target/*.jar，不自动构建）")
    parser.add_argument("--ready-timeout", type=float, default=180.0)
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


def _ref_id(ref: Any) -> int:
    if isinstance(ref, dict):
        return int(ref.get("result_id") or 0)
    return int(getattr(ref, "result_id", 0) or 0)


def offline_checks(checks: Checks, fixtures: Path) -> None:
    cases = {str(row.get("case")) for row in _load_jsonl(fixtures / "ledger_cases.jsonl")}
    checks.check("fixtures-ledger-cases",
                 {"long_tool_result_fold", "evict_stub", "history_compress", "hydrate_slice"}
                 <= cases,
                 "cases=" + ",".join(sorted(cases)))

    checks.check("contract-ledger-get-route",
                 "/api/v1/callback/tasks/{task_id}/tool-results/{result_id}" in _read(JAVA_API),
                 "contracts/openapi/java-api.yaml")

    controller = _read(JAVA_CONTROLLER)
    if "/tool-results/{result_id}" in controller or "readToolResult" in controller:
        checks.check("java-ledger-get-implemented", True, JAVA_CONTROLLER.name)
    else:
        checks.skip("java-ledger-get-implemented",
                    "R1-B Java GET 未合入本 worktree；契约已冻结，实现属并行 Lane")

    if LEDGER_TOOL.is_file():
        checks.check("ledger-tool-module-present", True, LEDGER_TOOL.name)
    else:
        checks.skip("ledger-tool-module-present",
                    "app/tools/ledger_tools.py 由 R1-B 并行提供；本 worktree 缺失")

    if not LEDGER_MODULE.is_file():
        checks.skip("ledger-parse-refs", "app/context/ledger.py 由 R1-B1 并行提供；本 worktree 缺失")
        return
    try:
        from app.context import ledger as ledger_module  # noqa: PLC0415
    except Exception as exc:  # noqa: BLE001
        checks.check("ledger-module-import", False, f"{type(exc).__name__}: {exc}")
        return
    checks.check("ledger-module-import", True, LEDGER_MODULE.name)
    parser = getattr(ledger_module, "parse_ledger_refs", None)
    checks.check("ledger-parse-refs-callable", callable(parser),
                 "parse_ledger_refs")
    if callable(parser):
        try:
            refs = list(parser("a tool_result_events#123 b tool_result_events#123"))
        except Exception as exc:  # noqa: BLE001
            checks.check("ledger-parse-refs-dedup", False,
                         f"{type(exc).__name__}: {exc}")
        else:
            checks.check("ledger-parse-refs-dedup",
                         [_ref_id(ref) for ref in refs] == [123],
                         f"refs={[_ref_id(ref) for ref in refs]}")


def live_prereq_reason(args: argparse.Namespace) -> str | None:
    if shutil.which("docker") is None:
        return "docker 不可用"
    if shutil.which("java") is None:
        return "java 不可用"
    if args.jar:
        return None if Path(args.jar).expanduser().is_file() else "--jar 指定的文件不存在"
    if newest_jar() is None:
        return "backend-java/target 无现成 jar；本骨架不自动 mvn package（成本需主控决定）"
    return None


def live_checks(args: argparse.Namespace, checks: Checks, temp: Path,
                containers: list[str], services: list[ServiceProcess]) -> None:
    reason = live_prereq_reason(args)
    if reason:
        checks.skip("live-isolated-stack", reason)
        return

    mysql_password = secrets.token_urlsafe(24)
    internal_key = secrets.token_urlsafe(32)
    jwt_secret = secrets.token_hex(32)
    secrets_to_hide = [mysql_password, internal_key, jwt_secret]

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
               ["--character-set-server=utf8mb4", "--collation-server=utf8mb4_unicode_ci"])
    mysql_port = docker_port(mysql_name, "3306/tcp")
    wait_mysql_ready(mysql_port, mysql_password, args.ready_timeout)
    print(f"[INFO] mysql_ready isolated_port={mysql_port}", flush=True)

    java_port = free_port()
    if java_port in FORBIDDEN_PORTS:
        raise GateError(f"隔离端口与宿主服务冲突：java={java_port}")
    jar = Path(args.jar).expanduser().resolve() if args.jar else newest_jar()
    if jar is None:
        raise GateError("未找到 Java jar")
    java_env = safe_child_env({
        "SERVER_PORT": str(java_port),
        "MYSQL_HOST": "127.0.0.1", "MYSQL_PORT": str(mysql_port),
        "MYSQL_DATABASE": "verbot", "MYSQL_USERNAME": "root",
        "MYSQL_PASSWORD": mysql_password,
        "JWT_SECRET": jwt_secret, "VERBOT_INTERNAL_KEY": internal_key,
        "VERBOT_AUTONOMY_ENABLED": "false",
        "VERBOT_TASK_DISPATCH_SCANNER_ENABLED": "false",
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

    import httpx  # noqa: PLC0415 - 仅 live 分支需要

    client = httpx.Client(base_url=f"http://127.0.0.1:{java_port}", trust_env=False, timeout=15)
    try:
        wait_health(client, f"http://127.0.0.1:{java_port}/health", java_process,
                    args.ready_timeout)
        checks.check("live-java-health", True, f"port={java_port}")
        response = client.get(
            "/api/v1/callback/tasks/0/tool-results/0",
            params={"user_id": 1, "offset": 0, "max_chars": 8000},
            headers={"X-Internal-Key": internal_key},
        )
        if response.status_code in (405, 501):
            checks.skip("live-ledger-get-endpoint",
                        f"http={response.status_code}；R1-B Java GET 未合入")
        else:
            checks.check("live-ledger-get-endpoint", True, f"http={response.status_code}")
        for name in (
            "fold-keeps-ledger-ref",
            "hydrate-slice-matches-ledger",
            "evict-keeps-ledger-ref",
            "compress-keeps-ledger-ref",
            "cross-task-404",
            "java-503-tool-fails",
        ):
            checks.skip(f"live-{name}",
                        "骨架阶段未实现业务断言；待 R1-B 合入后补齐（不以 fake 冒充 live）")
    finally:
        client.close()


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
            live_checks(args, checks, temp, containers, services)
        else:
            checks.skip("live-isolated-stack", "--mode offline")
        return checks.summary(time.monotonic() - started)
    except GateError as exc:
        print(f"[ERROR] {exc}", flush=True)
        for service in services:
            print(f"--- {service.name} tail ---", flush=True)
            print(service.tail(40), flush=True)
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
