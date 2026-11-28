"""Gate 3A 真实 E2E（Job 层；不依赖模型/前端）。

前置：
- Java :8082 已用新代码启动，且 VERBOT_HARNESS_JOBS_ENABLED=true；
- Python 侧仅本脚本进程启动 JobManager（不依赖 :8000）；
- Docker 可用；MySQL 容器 verbot-mysql 可用；任务夹具存在。

覆盖：
1) 提交 shell_exec background → succeeded + spool 内容 + 字节数；
2) running 时置 cancel_requested → Python kill → cancelled + 容器消失；
3) timeout=2s 的 sleep 30 → timed_out（kill 确认）；
4) 手动 claim 后不心跳 → 租约过期 unknown；旧 token 回写被拒。

边界：
- 公共用户取消/输出 API 依赖 JWT；本脚本不伪造登录，改由 Java 单元/契约测试覆盖，
  并在此明确标注。
- 取消场景通过 DB 置 cancel_requested，验证 Python 心跳→kill→回报链路，不冒充
  “用户取消 HTTP 已实测”。
"""

from __future__ import annotations

import argparse
import asyncio
import hashlib
import os
import subprocess
import sys
import time
import uuid
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
AI_DIR = REPO / "ai-python"
SPOOL = REPO / ".run" / "harness-spool"
MYSQL_PASSWORD = "verbot123"
MYSQL_CONTAINER = "verbot-mysql"
MYSQL_DB = "verbot"

os.environ.setdefault("HARNESS_JOBS_ENABLED", "true")
os.environ.setdefault("HARNESS_SPOOL_DIR", str(SPOOL))
sys.path.insert(0, str(AI_DIR))
# Settings 默认从当前目录读取 .env（项目约定在 ai-python/ 下启动）；脚本从仓库根运行，
# 这里切到 ai-python 以复用 INTERNAL_KEY/JAVA_API_BASE_URL 等真实配置。
os.chdir(AI_DIR)


def mysql(sql: str) -> str:
    proc = subprocess.run(
        [
            "docker", "exec", "--env", f"MYSQL_PWD={MYSQL_PASSWORD}",
            MYSQL_CONTAINER, "mysql", "-uroot", "-N", "-B", MYSQL_DB, "-e", sql,
        ],
        capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=30,
    )
    if proc.returncode != 0:
        raise RuntimeError(f"mysql 失败：{proc.stderr.strip()[:200]}")
    return proc.stdout.strip()


def job_row(job_id: str) -> dict[str, str]:
    row = mysql(
        "SELECT state,exit_code,timed_out,cancelled,truncated,stdout_bytes,"
        "stderr_bytes,spool_ref,error_code,container_name FROM harness_jobs "
        f"WHERE job_id='{job_id}';"
    )
    if not row:
        return {}
    keys = ["state", "exit_code", "timed_out", "cancelled", "truncated",
            "stdout_bytes", "stderr_bytes", "spool_ref", "error_code", "container_name"]
    values = row.split("\t")
    return dict(zip(keys, values + [""] * (len(keys) - len(values))))


async def wait_state(job_id: str, states: set[str], timeout_s: float) -> dict[str, str]:
    """异步轮询 DB；不能用同步轮询阻塞事件循环，否则 Manager 无法 claim 新 Job。"""
    deadline = time.monotonic() + timeout_s
    last: dict[str, str] = {}
    while time.monotonic() < deadline:
        last = await asyncio.to_thread(job_row, job_id)
        if last.get("state") in states:
            return last
        await asyncio.sleep(0.5)
    raise AssertionError(f"等待状态 {states} 超时：job_id={job_id} last={last}")


def docker_containers(job_id: str) -> str:
    proc = subprocess.run(
        ["docker", "ps", "-a", "--filter", f"label=verbot.job_id={job_id}", "--format", "{{.Names}}"],
        capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=30,
    )
    return proc.stdout.strip()


async def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--task-id", type=int, default=10758102666)
    parser.add_argument("--user-id", type=int, default=1)
    args = parser.parse_args()

    from app.core.config import settings  # noqa: WPS433
    from app.jobs.client import HarnessJobClient  # noqa: WPS433
    from app.jobs.context import ToolCallContext  # noqa: WPS433
    from app.jobs.manager import JobManager, submit_background_job  # noqa: WPS433
    from app.jobs.spool import job_spool_paths  # noqa: WPS433

    assert settings.harness_jobs_enabled, "HARNESS_JOBS_ENABLED=true 未生效"
    root = Path(settings.harness_spool_dir).resolve()
    print(f"[gate3a] spool={root} java={settings.java_api_base_url}")
    client = HarnessJobClient()

    async def noop_ws(_user_id: int, _message: dict) -> int:
        return 0

    manager = JobManager(client=client, ws_sender=noop_ws, spool_root=root,
                         heartbeat_seconds=2, claim_interval=0.5, shutdown_timeout=10)
    await manager.start()
    passed: list[str] = []
    failed: list[str] = []

    def check(name: str, cond: bool, detail: str = "") -> None:
        (passed if cond else failed).append(name)
        print(f"[{'PASS' if cond else 'FAIL'}] {name} {detail}")

    try:
        # 1) success
        ctx = ToolCallContext(user_id=args.user_id, task_id=args.task_id,
                              run_id=f"gate3a-{uuid.uuid4().hex[:8]}",
                              tool_call_id=f"gate3a-success-{uuid.uuid4().hex}", step_order=0)
        sub = await submit_background_job(
            tool="shell_exec",
            payload={"command": "printf 'gate-a\\ngate-b\\n'; sleep 1"},
            timeout_s=30, client=client, context=ctx, spool_root=root,
        )
        check("submit-success", sub.ok, f"job_id={sub.job_id} err={sub.error_code}")
        row = await wait_state(sub.job_id, {"succeeded", "failed", "timed_out", "cancelled",
                                           "cancel_failed", "unknown"}, 30)
        check("success-state", row.get("state") == "succeeded", str(row))
        paths = job_spool_paths(root, user_id=args.user_id, task_id=args.task_id,
                                job_id=sub.job_id)
        text = paths.stdout.read_text(encoding="utf-8", errors="replace")
        check("success-spool", "gate-a" in text and "gate-b" in text, repr(text[:80]))
        check("success-bytes", int(row.get("stdout_bytes") or 0) > 0, row.get("stdout_bytes", ""))
        containers = await asyncio.to_thread(docker_containers, sub.job_id)
        check("success-container-gone", containers == "", containers)

        # 2) cancel via DB cancel_requested → manager heartbeat kill
        ctx2 = ToolCallContext(user_id=args.user_id, task_id=args.task_id,
                               run_id=f"gate3a-{uuid.uuid4().hex[:8]}",
                               tool_call_id=f"gate3a-cancel-{uuid.uuid4().hex}", step_order=0)
        sub2 = await submit_background_job(
            tool="shell_exec", payload={"command": "sleep 60"}, timeout_s=120,
            client=client, context=ctx2, spool_root=root,
        )
        check("submit-cancel", sub2.ok, f"job_id={sub2.job_id} err={sub2.error_code}")
        await wait_state(sub2.job_id, {"running"}, 20)
        await asyncio.to_thread(
            mysql,
            "UPDATE harness_jobs SET state='cancel_requested', cancel_requested_at=NOW(3) "
            f"WHERE job_id='{sub2.job_id}' AND state='running';",
        )
        row2 = await wait_state(sub2.job_id, {"cancelled", "cancel_failed", "unknown"}, 25)
        check("cancel-state", row2.get("state") == "cancelled", str(row2))
        containers2 = await asyncio.to_thread(docker_containers, sub2.job_id)
        check("cancel-container-gone", containers2 == "", containers2)

        # 3) timeout
        ctx3 = ToolCallContext(user_id=args.user_id, task_id=args.task_id,
                               run_id=f"gate3a-{uuid.uuid4().hex[:8]}",
                               tool_call_id=f"gate3a-timeout-{uuid.uuid4().hex}", step_order=0)
        sub3 = await submit_background_job(
            tool="shell_exec", payload={"command": "sleep 30"}, timeout_s=2,
            client=client, context=ctx3, spool_root=root,
        )
        check("submit-timeout", sub3.ok, f"job_id={sub3.job_id} err={sub3.error_code}")
        row3 = await wait_state(sub3.job_id, {"timed_out", "failed", "unknown"}, 25)
        check("timeout-state", row3.get("state") == "timed_out", str(row3))
        check("timeout-flag", row3.get("timed_out") == "1", row3.get("timed_out", ""))
        containers3 = await asyncio.to_thread(docker_containers, sub3.job_id)
        check("timeout-container-gone", containers3 == "", containers3)
    finally:
        await manager.stop(timeout=10)

    # 4) lease unknown + stale token (no manager)
    raw = f"gate3a-unknown-{uuid.uuid4().hex}"
    key = hashlib.sha256(raw.encode()).hexdigest()
    hash_ = hashlib.sha256(b"gate3a-unknown").hexdigest()
    created = await client.create_job(
        task_id=args.task_id, run_id=f"gate3a-{uuid.uuid4().hex[:8]}",
        tool="shell_exec", idempotency_key=key, args_hash=hash_,
        args_preview="gate3a unknown", timeout_seconds=60,
    )
    job_id = str(created["job_id"])
    claim = await client.claim_job(job_id, worker_id="gate-dead-worker", max_attempts=1)
    token = str(claim["fencing_token"])
    print(f"[gate3a] unknown job claimed: {job_id}（等待租约过期）")
    row4 = await wait_state(job_id, {"unknown"}, 60)
    check("lease-unknown", row4.get("state") == "unknown", str(row4))
    try:
        await client.report_result(
            job_id, worker_id="gate-dead-worker", fencing_token=token, state="failed",
            exit_code=1, timed_out=False, cancelled=False, truncated=False,
            stdout_bytes=0, stderr_bytes=0, spool_ref="", max_attempts=1,
        )
        check("stale-token-rejected", False, "旧 token 写入未被拒绝")
    except Exception as exc:  # noqa: BLE001
        status = getattr(exc, "status_code", None)
        check("stale-token-rejected", status == 409, f"http={status}")

    print(f"\n[gate3a] PASS={len(passed)} FAIL={len(failed)}")
    if failed:
        print("[gate3a] FAILED=" + ",".join(failed))
        return 1
    print("[gate3a] 边界：公共用户取消/输出 HTTP 未在本脚本执行（需 JWT），由 Java 测试覆盖。")
    return 0


if __name__ == "__main__":
    raise SystemExit(asyncio.run(main()))