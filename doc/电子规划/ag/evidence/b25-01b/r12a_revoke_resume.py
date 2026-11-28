# -*- coding: utf-8 -*-
"""B25-01B R-12a：真实 waiting_input 任务撤销 mandate 后 resume → fail-closed。

链路：DB 造 session/task/mandate/run → 内部 execute(plan) → 真实 LLM 计划 → interrupt
waiting_input（SQLite checkpoint 存在）→ DB 标记 task_mandates.revoked_at（模拟 Java
撤销事务，登录不可用）→ 内部 mandate/revoked 通知 → plan-decision(approve) →
核对不 resume、任务 error、checkpoint 清理。

运行：cd ai-python && PYTHONPATH=. py -3.14 <本文件>
"""
from __future__ import annotations

import asyncio
import json
import sqlite3
import time
import uuid

import httpx
from sqlalchemy import text

from app.core.config import settings
from app.core.memory import get_engine
from app.core.orchestrator import _checkpoint_db_path

WS = "C:/Users/Lenovo/Desktop/Verbot/demo-workspace"
MARKER = f"B25-01B-R12A {int(time.time())}"


def q(conn, sql: str, **params):
    return conn.execute(text(sql), params).mappings().all()


async def main() -> None:
    engine = get_engine()
    session_id = f"b25-01b-r12a-{int(time.time())}"
    run_id = str(uuid.uuid4())
    task_id = mandate_id = None

    print("===== R12A-1 造 DB 夹具 =====")
    with engine.begin() as conn:
        conn.execute(
            text(
                "INSERT INTO sessions (session_id,user_id,agent_id,workspace_path,title,status,"
                "last_message_at,created_at,updated_at) VALUES (:sid,1,1,:ws,:title,'active',NOW(),NOW(),NOW())"
            ),
            {"sid": session_id, "ws": WS, "title": MARKER},
        )
        res = conn.execute(
            text(
                "INSERT INTO tasks (session_id,user_id,agent_id,title,input_text,input_type,origin,"
                "command_mode,workspace_path,status,is_deleted,created_at,updated_at) VALUES ("
                ":sid,1,1,:title,:input,'text','user','plan',:ws,'planning',0,NOW(),NOW())"
            ),
            {"sid": session_id, "title": MARKER, "input": "请制定一个简单计划：读取 README 并总结。只做计划。", "ws": WS},
        )
        task_id = int(res.lastrowid)
        scope = {"workspace_path": WS, "allowed_tools": ["file_read", "file_search"]}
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
    print(f"task_id={task_id} mandate_id={mandate_id} run_id={run_id}")

    headers = {"X-Internal-Key": settings.require_internal_key()}
    payload = {
        "task_id": task_id,
        "agent_id": 1,
        "user_id": 1,
        "session_id": session_id,
        "run_id": run_id,
        "command_mode": "plan",
        "workspace_path": WS,
        "input_text": "请制定一个简单计划：读取 README 并总结。只做计划。",
        "agent_config": {
            "id": 1,
            "name": "百炼助手",
            "role_description": "测试",
            "system_prompt": "你是测试助手。",
            "model_name": "qwen-plus",
            "max_turns": 20,
            "memory_enabled": False,
            "temperature": 0.2,
            "workspace_path": WS,
        },
        "mandate": {
            "mandate_id": mandate_id,
            "scope": {"workspace_path": WS, "allowed_tools": ["file_read", "file_search"]},
            "policy_version": "b25-01b-v1",
        },
    }

    async with httpx.AsyncClient(base_url="http://127.0.0.1:8000", timeout=30, trust_env=False) as client:
        print("\n===== R12A-2 内部 execute(plan) 直到 waiting_input =====")
        r = await client.post("/api/v1/tasks/execute", json=payload, headers=headers)
        print("execute_http=", r.status_code, r.text[:200])
        deadline = time.time() + 120
        status = None
        while time.time() < deadline:
            with engine.connect() as conn:
                row = q(conn, "SELECT status FROM tasks WHERE id=:tid", tid=task_id)[0]
            status = row["status"]
            if status == "waiting_input":
                break
            await asyncio.sleep(3)
        print("status=", status)
        if status != "waiting_input":
            print("FAIL: 未进入 waiting_input")
            return

        thread_id = f"task:{task_id}"
        ckpt_path = _checkpoint_db_path()

        def ckpt_count() -> int:
            c = sqlite3.connect(f"file:{ckpt_path}?mode=ro", uri=True)
            try:
                return c.execute("SELECT COUNT(*) FROM checkpoints WHERE thread_id=?", (thread_id,)).fetchone()[0]
            finally:
                c.close()

        print("checkpoint_rows_before=", ckpt_count())

        print("\n===== R12A-3 模拟撤销：DB revoked_at + 内部 revoked 通知 =====")
        with engine.begin() as conn:
            conn.execute(
                text("UPDATE task_mandates SET revoked_at=NOW(), revoke_reason='b25-01b test revoke' WHERE id=:mid"),
                {"mid": mandate_id},
            )
        r = await client.post(
            f"/api/v1/tasks/{task_id}/mandate/revoked",
            json={"reason": "b25-01b test revoke"},
            headers=headers,
        )
        print("notify_revoked_http=", r.status_code, r.text[:200])

        print("\n===== R12A-4 resume：plan-decision approve =====")
        r = await client.post(
            f"/api/v1/tasks/{task_id}/plan-decision",
            json={"decision": "approve", "session_id": session_id},
            headers=headers,
        )
        print("plan_decision_http=", r.status_code, r.text[:400])

        deadline = time.time() + 60
        row = None
        while time.time() < deadline:
            with engine.connect() as conn:
                row = dict(q(conn, "SELECT status,error_message FROM tasks WHERE id=:tid", tid=task_id)[0])
            print("poll=", row["status"], row["error_message"])
            if row["status"] in ("error", "cancelled", "done"):
                break
            await asyncio.sleep(2)
        print("final_row=", row)
        print("fail_closed=", row["status"] == "error" and "撤销" in (row["error_message"] or ""))
        print("checkpoint_rows_after=", ckpt_count())

        print("\n===== R12A-5 清理 =====")
        with engine.begin() as conn:
            for table in ["notifications", "task_steps", "task_events", "task_plan_steps", "task_snapshots", "outputs", "tool_result_events", "tool_permission_requests"]:
                try:
                    conn.execute(text(f"DELETE FROM {table} WHERE task_id=:tid"), {"tid": task_id})
                except Exception as exc:  # noqa: BLE001
                    print("cleanup_skip", table, type(exc).__name__)
            conn.execute(text("DELETE FROM task_runs WHERE task_id=:tid"), {"tid": task_id})
            conn.execute(text("DELETE FROM task_mandates WHERE task_id=:tid"), {"tid": task_id})
            conn.execute(text("UPDATE tasks SET is_deleted=1 WHERE id=:tid"), {"tid": task_id})
            conn.execute(text("UPDATE sessions SET is_deleted=1 WHERE session_id=:sid"), {"sid": session_id})
        print("cleanup_done")


if __name__ == "__main__":
    asyncio.run(main())