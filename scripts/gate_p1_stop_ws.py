"""P1 真实验证：Task stop + Harness Job 等待；WS ticket 断开重连。

前置：
- Java :8082 以 VERBOT_HARNESS_JOBS_ENABLED=true 启动；
- Python :8000（WS/ticket 验签）在线；
- 环境变量 GATE_JWT 为用户 JWT（脚本不打印）；GATE_ORIGIN 默认 http://localhost:5175。

说明：stop 场景用 DB task/run 夹具 + 独立 JobManager 驱动真实后台 Job；
不在本脚本伪造 Python 任务运行态，因此 Python stop 确认可能为 best-effort。
"""

from __future__ import annotations

import asyncio
import json
import os
import time
import uuid
from pathlib import Path

import httpx
import websockets
from sqlalchemy import text

from app.core.config import settings
from app.core.memory import get_engine
from app.jobs.client import HarnessJobClient
from app.jobs.context import ToolCallContext
from app.jobs.manager import JobManager, submit_background_job

JAVA = "http://127.0.0.1:8082"
WS = (Path(__file__).resolve().parents[1] / "demo-workspace").resolve()
TOKEN = os.environ.get("GATE_JWT", "").strip()
ORIGIN = os.environ.get("GATE_ORIGIN", "http://localhost:5175").strip()
MARK = f"P1-STOP-WS {int(time.time())}"


def q(conn, sql: str, **params):
    return conn.execute(text(sql), params).mappings().all()


def create_task_run() -> tuple[int, str, str]:
    engine = get_engine()
    sid = f"p1-stop-{int(time.time())}-{uuid.uuid4().hex[:6]}"
    rid = str(uuid.uuid4())
    with engine.begin() as conn:
        conn.execute(
            text(
                "INSERT INTO sessions (session_id,user_id,agent_id,workspace_path,title,status,"
                "last_message_at,created_at,updated_at) VALUES (:sid,1,1,:ws,:title,'active',NOW(),NOW(),NOW())"
            ),
            {"sid": sid, "ws": str(WS), "title": MARK},
        )
        res = conn.execute(
            text(
                "INSERT INTO tasks (session_id,user_id,agent_id,title,input_text,input_type,origin,"
                "command_mode,workspace_path,status,is_deleted,created_at,updated_at) VALUES ("
                ":sid,1,1,:title,'p1 stop','text','user','goal',:ws,'executing',0,NOW(),NOW())"
            ),
            {"sid": sid, "title": MARK, "ws": str(WS)},
        )
        tid = int(res.lastrowid)
        conn.execute(
            text(
                "INSERT INTO task_runs (run_id,task_id,attempt_no,state,started_at,heartbeat_at,created_at,updated_at)"
                " VALUES (:rid,:tid,1,'running',NOW(),NOW(),NOW(),NOW())"
            ),
            {"rid": rid, "tid": tid},
        )
    return tid, rid, sid


def wait_job_state(job_id: str, states: set[str], timeout: float = 30) -> str:
    engine = get_engine()
    end = time.monotonic() + timeout
    last = ""
    while time.monotonic() < end:
        with engine.connect() as conn:
            last = str(conn.execute(text("SELECT state FROM harness_jobs WHERE job_id=:j"), {"j": job_id}).scalar() or "")
        if last in states:
            return last
        time.sleep(0.3)
    return last


def job_row(job_id: str) -> dict:
    with get_engine().connect() as conn:
        row = q(conn, "SELECT state,cancelled,container_name,error_code FROM harness_jobs WHERE job_id=:j", j=job_id)
    return dict(row[0]) if row else {}


async def stop_task(task_id: int) -> tuple[dict, float]:
    headers = {"Authorization": f"Bearer {TOKEN}", "Content-Type": "application/json"}
    start = time.monotonic()
    async with httpx.AsyncClient(base_url=JAVA, timeout=30, trust_env=False) as c:
        r = await c.post(f"/api/v1/tasks/{task_id}/stop", headers=headers)
    elapsed = time.monotonic() - start
    try:
        body = r.json()
    except ValueError:
        body = {"raw": r.text[:200]}
    return body, elapsed


async def ws_roundtrip(round_no: int) -> bool:
    headers = {"Authorization": f"Bearer {TOKEN}", "Origin": ORIGIN}
    async with httpx.AsyncClient(base_url=JAVA, timeout=10, trust_env=False) as c:
        r = await c.post("/api/v1/ws-ticket", headers=headers)
        if r.status_code != 200:
            print(f"WS{round_no} ticket_http={r.status_code}")
            return False
        ticket = (r.json().get("data") or {}).get("ticket")
    if not ticket:
        print(f"WS{round_no} ticket_missing")
        return False
    uri = f"ws://127.0.0.1:8000/ws/agent_status?ticket={ticket}"
    try:
        async with websockets.connect(uri, origin=ORIGIN, open_timeout=5) as ws:
            try:
                msg = await asyncio.wait_for(ws.recv(), timeout=3)
                print(f"WS{round_no} connected first_msg={str(msg)[:80]}")
            except asyncio.TimeoutError:
                print(f"WS{round_no} connected no_immediate_msg")
            return True
    except Exception as exc:  # noqa: BLE001
        print(f"WS{round_no} connect_error={type(exc).__name__}")
        return False


async def main() -> int:
    if not TOKEN:
        print("GATE_JWT missing")
        return 2

    client = HarnessJobClient()
    manager = JobManager(client=client, ws_sender=lambda u, m: asyncio.sleep(0), heartbeat_seconds=2,
                         claim_interval=0.5, shutdown_timeout=5)
    passed = []
    failed = []

    def check(name: str, cond: bool, detail: str = "") -> None:
        (passed if cond else failed).append(name)
        print(f"[{'PASS' if cond else 'FAIL'}] {name} {detail}")

    # ---------- A. stop 已确认 ----------
    tid, rid, sid = create_task_run()
    ctx = ToolCallContext(user_id=1, task_id=tid, run_id=rid,
                          tool_call_id=f"p1-stop-{uuid.uuid4().hex}", step_order=0)
    sub = await submit_background_job(tool="shell_exec", payload={"command": "sleep 60"},
                                      timeout_s=120, client=client, context=ctx,
                                      spool_root=Path(settings.harness_spool_dir).resolve())
    check("submit-confirmed-job", sub.ok, f"job_id={sub.job_id}")
    await manager.start()
    st = await asyncio.to_thread(wait_job_state, sub.job_id, {"running"}, 20)
    check("job-running", st == "running", st)
    body, elapsed = await stop_task(tid)
    data = (body.get("data") or {}) if isinstance(body, dict) else {}
    print("stop_confirmed_response=", json.dumps({k: data.get(k) for k in
          ("task_id", "status", "message", "stop_error", "stop_confirmed_at")}, ensure_ascii=False))
    final = await asyncio.to_thread(wait_job_state, sub.job_id, {"cancelled", "cancel_failed"}, 10)
    check("stop-job-cancelled", final == "cancelled", f"elapsed={elapsed:.2f}s state={final}")
    check("stop-within-8s", elapsed < 8.0, f"{elapsed:.2f}s")
    await manager.stop(timeout=5)

    # ---------- B. stop 未确认（无 manager） ----------
    tid2, rid2, sid2 = create_task_run()
    ctx2 = ToolCallContext(user_id=1, task_id=tid2, run_id=rid2,
                           tool_call_id=f"p1-stop2-{uuid.uuid4().hex}", step_order=0)
    sub2 = await submit_background_job(tool="shell_exec", payload={"command": "sleep 60"},
                                       timeout_s=120, client=client, context=ctx2,
                                       spool_root=Path(settings.harness_spool_dir).resolve())
    claim = await client.claim_job(sub2.job_id, worker_id="p1-dead-worker", max_attempts=1)
    print("unconfirmed_claimed=", bool(claim.get("fencing_token")))
    body2, elapsed2 = await stop_task(tid2)
    data2 = (body2.get("data") or {}) if isinstance(body2, dict) else {}
    print("stop_unconfirmed_response=", json.dumps({k: data2.get(k) for k in
          ("task_id", "status", "message", "stop_error", "stop_confirmed_at")}, ensure_ascii=False))
    check("stop-wait-about-5s", 4.0 <= elapsed2 <= 9.0, f"{elapsed2:.2f}s")
    check("stop-error-unknown-jobs", "harness_jobs_not_confirmed" in str(data2.get("stop_error") or ""),
          str(data2.get("stop_error")))

    # ---------- C. WS 断开重连 ----------
    ws1 = await ws_roundtrip(1)
    ws2 = await ws_roundtrip(2)
    check("ws-ticket-roundtrip-1", ws1)
    check("ws-ticket-roundtrip-2", ws2)

    # 清理测试任务/会话（保留 Job 行审计；未确认 Job 由租约清扫）
    with get_engine().begin() as conn:
        conn.execute(text("UPDATE tasks SET is_deleted=1 WHERE id IN (:a,:b)"), {"a": tid, "b": tid2})
        conn.execute(text("UPDATE sessions SET is_deleted=1 WHERE session_id IN (:a,:b)"), {"a": sid, "b": sid2})

    await client.aclose()
    print(f"\nP1 RESULT PASS={len(passed)} FAIL={len(failed)}")
    return 0 if not failed else 1


if __name__ == "__main__":
    raise SystemExit(asyncio.run(main()))