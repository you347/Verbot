"""H3B-P 多实例容器对账 E2E（真实 Docker + 真实 Java Job + 两个独立 Python Manager）。

验证目标
--------
1. 无 Java Job 的 ``verbot.managed=true`` 孤儿容器：两个独立 Manager 各启动一次，
   只有第一次 kill（``killed=1``），第二次不再需要清理（``killed=0``）。
2. Java ``running`` Job 对应的受管容器：两次 Manager 启动都不误杀，容器保持 Running。
3. 两轮 Manager 日志无 ERROR/Traceback。

约束：不改业务代码；测试任务/Job/容器/事件在 finally 中清理。

用法（cwd=ai-python，PYTHONPATH=.）：
    py -3.14 ../doc/电子规划/ag/evidence/e2e-rem/reconcile_multi_instance_e2e.py
"""

from __future__ import annotations

import asyncio
import hashlib
import json
import os
import subprocess
import sys
import time
import uuid
from pathlib import Path

import httpx
from sqlalchemy import text

from app.core.config import settings
from app.core.memory import get_engine

REPO = Path(__file__).resolve().parents[5]
WS = (REPO / "demo-workspace").resolve()
JAVA = "http://127.0.0.1:8082"
IMAGE = "verbot-sandbox:py3.13-prebuilt"


def docker(*args: str) -> subprocess.CompletedProcess:
    return subprocess.run(
        ["docker", *args], capture_output=True, text=True, encoding="utf-8",
        errors="replace", timeout=60, check=False,
    )


def container_running(name: str) -> bool:
    proc = docker("inspect", "-f", "{{.State.Running}}", name)
    return proc.returncode == 0 and proc.stdout.strip() == "true"


async def manager_once() -> int:
    import logging

    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s %(levelname)s %(name)s %(message)s",
        stream=sys.stdout,
    )
    from app.jobs.manager import JobManager
    from app.jobs.reconciler import reconcile_once

    manager = JobManager(reconcile=reconcile_once)
    ok = await manager.start()
    print(f"MANAGER_STARTED={ok} worker_id={manager.worker_id}")
    await asyncio.sleep(0.5)
    await manager.stop()
    print("MANAGER_STOPPED")
    return 0 if ok else 2


class Harness:
    def __init__(self) -> None:
        self.headers = {"X-Internal-Key": settings.require_internal_key()}
        self.engine = get_engine()
        stamp = f"{int(time.time())}-{uuid.uuid4().hex[:6]}"
        self.marker = f"RECONCILE-E2E {stamp}"
        self.session_id = f"reconcile-e2e-{stamp}"
        self.task_id: int | None = None
        self.job_id: str | None = None
        self.fencing = ""
        self.worker_id = f"reconcile-e2e-{uuid.uuid4().hex[:8]}"
        self.active_name = f"verbot-active-{stamp}"
        self.orphan_name = f"verbot-orphan-{stamp}"
        self.cleanup_names = [self.active_name, self.orphan_name]

    async def create_task(self) -> None:
        with self.engine.begin() as conn:
            conn.execute(
                text(
                    "INSERT INTO sessions (session_id,user_id,agent_id,workspace_path,title,status,"
                    "last_message_at,created_at,updated_at) VALUES (:sid,1,1,:ws,:title,'active',NOW(),NOW(),NOW())"
                ),
                {"sid": self.session_id, "ws": str(WS), "title": self.marker},
            )
            res = conn.execute(
                text(
                    "INSERT INTO tasks (session_id,user_id,agent_id,title,input_text,input_type,origin,"
                    "command_mode,workspace_path,status,is_deleted,created_at,updated_at) VALUES ("
                    ":sid,1,1,:title,:input,'text','user','goal',:ws,'planning',0,NOW(),NOW())"
                ),
                {"sid": self.session_id, "title": self.marker, "input": self.marker, "ws": str(WS)},
            )
            self.task_id = int(res.lastrowid)
        print(f"TASK_CREATED task_id={self.task_id}")

    async def http(self, method: str, path: str, **kwargs) -> dict:
        async with httpx.AsyncClient(base_url=JAVA, timeout=20, trust_env=False) as client:
            r = await client.request(method, path, headers=self.headers, **kwargs)
        print(f"JAVA {method} {path} -> {r.status_code}")
        if r.status_code >= 300:
            raise RuntimeError(f"Java API failed: {r.status_code} {r.text[:500]}")
        return r.json()

    async def create_and_claim_job(self) -> None:
        """构造一个 Java 可见的 running Job。

        当前 Java 以 VERBOT_HARNESS_JOBS_ENABLED=false 运行（本任务约束不重启服务），
        内部 create API 返回 503 HARNESS_JOBS_DISABLED，无法走真实创建链路。
        因此直接写入受控的 harness_jobs running 行（测试数据，finally 删除），
        再用**真实 Java 内部 list API** 验证 running 视图确实包含该 Job —— 对账器
        读取的正是这个 API，活跃集合语义不变。
        """
        assert self.task_id
        self.job_id = str(uuid.uuid4())
        self.fencing = hashlib.sha256(f"{self.job_id}-fencing".encode()).hexdigest()
        idem = hashlib.sha256(f"{self.marker}-idem".encode()).hexdigest()
        args_hash = hashlib.sha256(b"reconcile-e2e-args").hexdigest()
        with self.engine.begin() as conn:
            conn.execute(
                text(
                    "INSERT INTO harness_jobs (job_id,idempotency_key,task_id,agent_id,user_id,tool,"
                    "args_hash,args_preview,state,attempt_no,timeout_seconds,worker_id,fencing_token,"
                    "lease_expires_at,created_at,started_at) VALUES ("
                    ":jid,:idem,:tid,1,1,'shell_exec',:ah,'reconcile e2e','running',1,600,"
                    ":worker,:fencing,DATE_ADD(NOW(3), INTERVAL 10 MINUTE),NOW(3),NOW(3))"
                ),
                {"jid": self.job_id, "idem": idem, "tid": self.task_id, "ah": args_hash,
                 "worker": self.worker_id, "fencing": self.fencing},
            )
        print(f"JOB_ROW_INSERTED job_id={self.job_id} state=running")
        data = await self.http("GET", "/api/v1/internal/harness/jobs?state=running&limit=100")
        ids = {str(j.get("job_id")) for j in data["data"]["jobs"]}
        print(f"JAVA_RUNNING_LIST size={len(ids)} contains_test_job={self.job_id in ids}")
        if self.job_id not in ids:
            raise RuntimeError("Java running list did not include test job")

    async def queued_jobs(self) -> list:
        # 防止 Manager claim 循环误领真实 queued Job。
        data = await self.http("GET", "/api/v1/internal/harness/jobs?state=queued&limit=10")
        return data["data"]["jobs"]

    def create_container(self, name: str, job_id: str) -> None:
        proc = docker(
            "run", "-d", "--rm", "--name", name,
            "--label", "verbot.managed=true",
            "--label", f"verbot.job_id={job_id}",
            "--entrypoint", "python", IMAGE,
            "-c", "import time; time.sleep(600)",
        )
        print(f"CONTAINER_CREATE name={name} rc={proc.returncode} id={proc.stdout.strip()[:12]}")
        if proc.returncode != 0:
            raise RuntimeError(f"docker run failed: {proc.stderr[:500]}")
        if not container_running(name):
            raise RuntimeError(f"container not running: {name}")

    def run_manager(self, label: str) -> tuple[int, str, Path]:
        log_path = Path(__file__).with_name(f"reconcile-manager-{label}.log")
        env = dict(os.environ)
        env.update({
            "PYTHONPATH": ".",
            "PYTHONIOENCODING": "utf-8",
            "PYTHONUTF8": "1",
            "HARNESS_JOBS_ENABLED": "true",
            "HARNESS_RECONCILE_ENABLED": "true",
        })
        proc = subprocess.run(
            [sys.executable, str(Path(__file__).resolve()), "--manager-once"],
            cwd=str(REPO / "ai-python"), env=env, capture_output=True,
            text=True, encoding="utf-8", errors="replace", timeout=90,
        )
        output = f"CMD={sys.executable} <self> --manager-once (cwd=ai-python)\n" \
                 f"EXIT={proc.returncode}\n--- STDOUT ---\n{proc.stdout}\n--- STDERR ---\n{proc.stderr}\n"
        log_path.write_text(output, encoding="utf-8")
        print(f"MANAGER_{label.upper()} exit={proc.returncode} log={log_path.name}")
        return proc.returncode, output, log_path

    async def job_heartbeat(self) -> None:
        if not self.job_id:
            return
        payload = {"worker_id": self.worker_id, "fencing_token": self.fencing,
                   "container_name": self.active_name}
        try:
            await self.http(
                "PUT", f"/api/v1/internal/harness/jobs/{self.job_id}/heartbeat", json=payload
            )
        except Exception as exc:  # noqa: BLE001
            print(f"HEARTBEAT_FAILED {type(exc).__name__}: {exc}")

    def cleanup(self) -> None:
        for name in self.cleanup_names:
            docker("kill", name)
        if self.task_id:
            try:
                with self.engine.begin() as conn:
                    conn.execute(text("DELETE FROM task_events WHERE task_id=:tid"), {"tid": self.task_id})
                    conn.execute(text("DELETE FROM task_event_streams WHERE stream_id=:sid"),
                                 {"sid": f"task:{self.task_id}"})
                    conn.execute(text("DELETE FROM harness_jobs WHERE task_id=:tid"), {"tid": self.task_id})
                    conn.execute(text("DELETE FROM tasks WHERE id=:tid AND title LIKE 'RECONCILE-E2E %'"),
                                 {"tid": self.task_id})
                    conn.execute(text("DELETE FROM sessions WHERE session_id=:sid"), {"sid": self.session_id})
                print(f"CLEANUP_DB task_id={self.task_id} done")
            except Exception as exc:  # noqa: BLE001
                print(f"CLEANUP_DB_FAILED {type(exc).__name__}: {exc}")
        self.engine.dispose()
        print("CLEANUP_DONE")


async def orchestrate() -> int:
    h = Harness()
    checks: list[tuple[str, bool, str]] = []
    try:
        queued = await h.queued_jobs()
        print(f"QUEUED_BEFORE={len(queued)}")
        if queued:
            print("ABORT: queued jobs exist; refusing to start Manager (would claim real jobs)")
            return 3

        await h.create_task()
        await h.create_and_claim_job()
        await h.job_heartbeat()

        h.create_container(h.orphan_name, str(uuid.uuid4()))
        h.create_container(h.active_name, h.job_id)
        checks.append(("orphan_before_running", container_running(h.orphan_name), ""))
        checks.append(("active_before_running", container_running(h.active_name), ""))

        # 第一实例
        rc1, out1, log1 = h.run_manager("run1")
        orphan_after1 = container_running(h.orphan_name)
        active_after1 = container_running(h.active_name)
        checks.append(("run1_exit0", rc1 == 0, f"exit={rc1}"))
        checks.append(("run1_killed_orphan", "killed=1" in out1, "log contains killed=1"))
        checks.append(("orphan_gone_after_run1", not orphan_after1, f"running={orphan_after1}"))
        checks.append(("active_alive_after_run1", active_after1, f"running={active_after1}"))
        checks.append(("run1_no_error", " ERROR " not in out1 and "Traceback" not in out1, ""))

        # 第二实例（独立进程）
        await h.job_heartbeat()
        rc2, out2, log2 = h.run_manager("run2")
        orphan_after2 = container_running(h.orphan_name)
        active_after2 = container_running(h.active_name)
        checks.append(("run2_exit0", rc2 == 0, f"exit={rc2}"))
        checks.append(("run2_killed_zero", "killed=0" in out2, "log contains killed=0"))
        checks.append(("orphan_still_gone", not orphan_after2, f"running={orphan_after2}"))
        checks.append(("active_alive_after_run2", active_after2, f"running={active_after2}"))
        checks.append(("run2_no_error", " ERROR " not in out2 and "Traceback" not in out2, ""))
    finally:
        h.cleanup()

    print("\n===== CHECKS =====")
    ok = True
    for name, passed, detail in checks:
        print(f"{'PASS' if passed else 'FAIL'} {name} {detail}")
        ok = ok and passed
    print(f"RESULT {'PASS' if ok else 'FAIL'}")
    return 0 if ok else 1


if __name__ == "__main__":
    if "--manager-once" in sys.argv:
        raise SystemExit(asyncio.run(manager_once()))
    raise SystemExit(asyncio.run(orchestrate()))