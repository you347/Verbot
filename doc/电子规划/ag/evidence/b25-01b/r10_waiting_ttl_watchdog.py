# -*- coding: utf-8 -*-
"""B25-01B R-10b：waiting_input 25h 时间戳模拟 → TaskWatchdog 取消 + checkpoint 清理。

真实链路：DB 造 session/task/mandate/run → Python 内部 execute(plan) → 真实 LLM 计划
→ interrupt 挂起 waiting_input → 检查 SQLite checkpoint → 手工把 tasks.updated_at
改到 25 小时前（明确为时间戳模拟）→ 等 Java TaskWatchdog 扫描（默认 120s）
→ 核对 cancelled / error_message / 通知 / checkpoint 删除。

运行：cd ai-python && PYTHONPATH=. py -3.14 <本文件>
"""
from __future__ import annotations

import asyncio
import json
import sqlite3
import time
import uuid
from pathlib import Path

import httpx
from sqlalchemy import text

from app.core.config import settings
from app.core.memory import get_engine
from app.core.orchestrator import _checkpoint_db_path

WORKSPACE = "C:/Users/Lenovo/Desktop/Verbot/demo-workspace"
MARKER = f"B25-01B-R10 {int(time.time())}"
POLL_SECONDS = 240


def q(conn, sql: str, **params):
    return conn.execute(text(sql), params).mappings().all()


async def main() -> None:
    engine = get_engine()
    session_id = f"b25-01b-r10-{int(time.time())}"
    run_id = str(uuid.uuid4())
    task_id = mandate_id = None

    print("===== R10-1 造 DB 夹具（测试数据） =====")
    with engine.begin() as conn:
        conn.execute(
            text(
                "INSERT INTO sessions (session_id,user_id,agent_id,workspace_path,title,status,"
                "last_message_at,created_at,updated_at) VALUES (:sid,1,1,:ws,:title,'active',NOW(),NOW(),NOW())"
            ),
            {"sid": session_id, "ws": WORKSPACE, "title": MARKER},
        )
        res = conn.execute(
            text(
                "INSERT INTO tasks (session_id,user_id,agent_id,title,input_text,input_type,origin,"
                "command_mode,workspace_path,status,is_deleted,created_at,updated_at) VALUES ("
                ":sid,1,1,:title,:input,'text','user','plan',:ws,'planning',0,NOW(),NOW())"
            ),
            {
                "sid": session_id,
                "title": MARKER,
                "input": "请为任务制定一个简单计划：读取 README 并总结要点。只做计划，不要执行。",
                "ws": WORKSPACE,
            },
        )
        task_id = int(res.lastrowid)
        scope = {
            "workspace_path": WORKSPACE,
            "allowed_tools": ["file_read", "file_search"],
        }
        res = conn.execute(
            text(
                "INSERT INTO task_mandates (task_id,user_id,agent_id,strength,origin,scope_json,"
                "policy_version,issued_at) VALUES (:tid,1,1,'explicit','user',:scope,'b25-01b-v1',NOW())"
            ),
            {"tid": task_id, "scope": json.dumps(scope, ensure_ascii=False)},
        )
        mandate_id = int(res.lastrowid)
        conn.execute(
            text(
                "INSERT INTO task_runs (run_id,task_id,attempt_no,state,started_at,heartbeat_at,created_at,updated_at)"
                " VALUES (:rid,:tid,1,'running',NOW(),NOW(),NOW(),NOW())"
            ),
            {"rid": run_id, "tid": task_id},
        )
        conn.execute(
            text("UPDATE tasks SET mandate_id=:mid,current_run_id=:rid WHERE id=:tid"),
            {"mid": mandate_id, "rid": run_id, "tid": task_id},
        )
    print(f"task_id={task_id} mandate_id={mandate_id} session_id={session_id} run_id={run_id}")

    payload = {
        "task_id": task_id,
        "agent_id": 1,
        "user_id": 1,
        "session_id": session_id,
        "run_id": run_id,
        "command_mode": "plan",
        "workspace_path": WORKSPACE,
        "input_text": "请为任务制定一个简单计划：读取 README 并总结要点。只做计划，不要执行。",
        "agent_config": {
            "id": 1,
            "name": "百炼助手",
            "role_description": "测试",
            "system_prompt": "你是测试助手。",
            "model_name": "qwen-plus",
            "max_turns": 20,
            "memory_enabled": False,
            "temperature": 0.2,
            "workspace_path": WORKSPACE,
        },
        "mandate": {
            "mandate_id": mandate_id,
            "scope": {"workspace_path": WORKSPACE, "allowed_tools": ["file_read", "file_search"]},
            "policy_version": "b25-01b-v1",
        },
    }

    print("\n===== R10-2 调 Python 内部 execute(plan)，真实 LLM 生成计划并挂起 =====")
    headers = {"X-Internal-Key": settings.require_internal_key()}
    async with httpx.AsyncClient(base_url="http://127.0.0.1:8000", timeout=30, trust_env=False) as client:
        r = await client.post("/api/v1/tasks/execute", json=payload, headers=headers)
        print("execute_http=", r.status_code, r.text[:300])

    status = None
    deadline = time.time() + 120
    while time.time() < deadline:
        with engine.connect() as conn:
            row = q(conn, "SELECT status,error_message,updated_at FROM tasks WHERE id=:tid", tid=task_id)[0]
        status = row["status"]
        print("poll_status=", status, "updated_at=", row["updated_at"])
        if status == "waiting_input":
            break
        await asyncio.sleep(5)
    if status != "waiting_input":
        print("FAIL: 未进入 waiting_input，终止（保留夹具供排查）")
        return

    thread_id = f"task:{task_id}"
    ckpt_path = _checkpoint_db_path()
    print("checkpoint_db=", ckpt_path, "thread_id=", thread_id)

    def checkpoint_count() -> int:
        sqlite_conn = sqlite3.connect(f"file:{ckpt_path}?mode=ro", uri=True)
        try:
            return sqlite_conn.execute(
                "SELECT COUNT(*) FROM checkpoints WHERE thread_id=?", (thread_id,)
            ).fetchone()[0]
        finally:
            sqlite_conn.close()

    before = checkpoint_count()
    print("checkpoint_rows_before=", before)

    print("\n===== R10-3 时间戳模拟：tasks.updated_at 改为 25h 前 =====")
    with engine.begin() as conn:
        conn.execute(
            text("UPDATE tasks SET updated_at = DATE_SUB(NOW(), INTERVAL 25 HOUR) WHERE id=:tid"),
            {"tid": task_id},
        )
        row = q(conn, "SELECT status,updated_at,TIMESTAMPDIFF(HOUR,updated_at,NOW()) AS age_h FROM tasks WHERE id=:tid", tid=task_id)[0]
    print("simulated_row=", dict(row))

    print(f"\n===== R10-4 等待 TaskWatchdog（实际扫描间隔默认 120s，最多 {POLL_SECONDS}s） =====")
    deadline = time.time() + POLL_SECONDS
    cancelled_row = None
    while time.time() < deadline:
        await asyncio.sleep(5)
        with engine.connect() as conn:
            row = q(conn, "SELECT status,error_message,completed_at,updated_at FROM tasks WHERE id=:tid", tid=task_id)[0]
        elapsed = int(time.time() - (deadline - POLL_SECONDS))
        print(f"t+{elapsed}s status={row['status']} error={row['error_message']}")
        if row["status"] == "cancelled":
            cancelled_row = dict(row)
            break
    print("cancelled_row=", cancelled_row)
    if cancelled_row:
        print("error_is_ttl=", cancelled_row["error_message"] == "waiting_input_ttl_expired")
        print("completed_at_set=", cancelled_row["completed_at"] is not None)
        after = checkpoint_count()
        print("checkpoint_rows_after=", after, "cleaned=", after == 0)
        with engine.connect() as conn:
            notes = q(
                conn,
                "SELECT id,type,title,content,is_read FROM notifications WHERE task_id=:tid ORDER BY id",
                tid=task_id,
            )
        print("notifications=", [dict(n) for n in notes])
    else:
        print("FAIL: 等待超时，看门狗未取消")

    print("\n===== R10-5 清理测试数据 =====")
    with engine.begin() as conn:
        for table in ["notifications", "task_steps", "task_events", "task_event_streams", "task_plan_steps", "task_snapshots", "outputs", "tool_result_events"]:
            try:
                conn.execute(text(f"DELETE FROM {table} WHERE task_id=:tid"), {"tid": task_id})
            except Exception as exc:  # noqa: BLE001
                print("cleanup_skip", table, type(exc).__name__)
        conn.execute(text("DELETE FROM task_runs WHERE task_id=:tid"), {"tid": task_id})
        conn.execute(text("DELETE FROM task_mandates WHERE task_id=:tid"), {"tid": task_id})
        conn.execute(text("UPDATE tasks SET is_deleted=1 WHERE id=:tid"), {"tid": task_id})
        conn.execute(text("UPDATE sessions SET is_deleted=1 WHERE session_id=:sid"), {"sid": session_id})
    print("cleanup_done task_id=", task_id)


if __name__ == "__main__":
    asyncio.run(main())