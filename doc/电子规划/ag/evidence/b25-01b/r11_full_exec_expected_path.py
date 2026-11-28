# -*- coding: utf-8 -*-
"""B25-01B R-11：完整 goal 任务 shell_exec + expected_path → verification 事件。

链路：DB 造 session/task/mandate/run → Python 内部 execute(goal) → 真实 LLM 调
shell_exec 写 /output/... 并声明 expected_path → 内部许可接口 allow_once →
核对任务终态、verification_result 事件（reason/evidence）、真实文件。

工作区取仓库根，使容器 /output（SANDBOX_OUTPUT_DIR）落在工作区内，布局与生产一致。

运行：cd ai-python && PYTHONPATH=. py -3.14 <本文件>
"""
from __future__ import annotations

import asyncio
import json
import time
import uuid

import httpx
from sqlalchemy import text

from app.core.config import settings
from app.core.memory import get_engine

WS = "C:/Users/Lenovo/Desktop/Verbot"
MARKER = f"B25-01B-R11 {int(time.time())}"
EXPECTED_REL = "output/b25-01b-expected.txt"
PROMPT = (
    "这是一次受控验证，请严格按以下步骤执行：\n"
    "1) 只调用一次 shell_exec 工具；command 参数必须严格为：\n"
    "mkdir -p /output && printf 'b25-01b-expected-ok' > /output/b25-01b-expected.txt\n"
    "2) 同一次 shell_exec 调用必须带 expected_path 参数，值为：output/b25-01b-expected.txt\n"
    "3) 不要调用任何其它工具；执行完成后直接给出简短总结。"
)


def q(conn, sql: str, **params):
    return conn.execute(text(sql), params).mappings().all()


async def main() -> None:
    engine = get_engine()
    session_id = f"b25-01b-r11-{int(time.time())}"
    run_id = str(uuid.uuid4())
    task_id = mandate_id = None

    print("===== R11-1 造 DB 夹具 =====")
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
                ":sid,1,1,:title,:input,'text','user','goal',:ws,'planning',0,NOW(),NOW())"
            ),
            {"sid": session_id, "title": MARKER, "input": PROMPT, "ws": WS},
        )
        task_id = int(res.lastrowid)
        scope = {"workspace_path": WS, "allowed_tools": ["file_read", "shell_exec"]}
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

    payload = {
        "task_id": task_id,
        "agent_id": 1,
        "user_id": 1,
        "session_id": session_id,
        "run_id": run_id,
        "command_mode": "goal",
        "workspace_path": WS,
        "input_text": PROMPT,
        "agent_config": {
            "id": 1,
            "name": "百炼助手",
            "role_description": "测试",
            "system_prompt": "你是测试助手。严格按用户要求调用工具。",
            "model_name": "qwen-plus",
            "max_turns": 20,
            "memory_enabled": False,
            "temperature": 0.1,
            "workspace_path": WS,
            "skills": [
                {"id": 8, "skill_code": "shell_exec", "name": "命令行执行"},
            ],
        },
        "mandate": {
            "mandate_id": mandate_id,
            "scope": {"workspace_path": WS, "allowed_tools": ["file_read", "shell_exec"]},
            "policy_version": "b25-01b-v1",
        },
    }

    headers = {"X-Internal-Key": settings.require_internal_key()}
    print("\n===== R11-2 内部 execute(goal) =====")
    async with httpx.AsyncClient(base_url="http://127.0.0.1:8000", timeout=30, trust_env=False) as client:
        r = await client.post("/api/v1/tasks/execute", json=payload, headers=headers)
        print("execute_http=", r.status_code, r.text[:300])

        print("\n===== R11-3 轮询并批准 shell_exec 许可（内部接口） =====")
        approved = 0
        final_status = None
        deadline = time.time() + 240
        while time.time() < deadline:
            await asyncio.sleep(2)
            with engine.connect() as conn:
                row = q(conn, "SELECT status,error_message,result_summary FROM tasks WHERE id=:tid", tid=task_id)[0]
                pending = q(
                    conn,
                    "SELECT request_id,tool,args_hash,policy_version,run_id,args_json FROM tool_permission_requests "
                    "WHERE task_id=:tid AND status IN ('requested','pending') ORDER BY id",
                    tid=task_id,
                )
            final_status = row["status"]
            if pending:
                for p in pending:
                    print("permission_args=", str(p["args_json"])[:500])
                for p in pending:
                    body = {
                        "request_id": p["request_id"],
                        "decision": "allow_once",
                        "tool": p["tool"],
                        "args_hash": p["args_hash"],
                        "policy_version": p["policy_version"],
                        "run_id": p["run_id"],
                    }
                    resp = await client.post(
                        f"/api/v1/tasks/{task_id}/permission", json=body, headers=headers
                    )
                    approved += 1
                    print(
                        "approve", p["request_id"], p["tool"], "http=", resp.status_code,
                        resp.text[:160],
                    )
            print(f"status={final_status} pending={len(pending)} approved={approved}")
            if final_status in ("done", "error", "cancelled"):
                break
        print("final_status=", final_status)
        with engine.connect() as conn:
            row = dict(q(conn, "SELECT status,error_message,result_summary FROM tasks WHERE id=:tid", tid=task_id)[0])
        print("task_row=", row)

        print("\n===== R11-4 verification_result 事件 =====")
        with engine.connect() as conn:
            events = q(
                conn,
                "SELECT id,event_type,payload,created_at FROM task_events "
                "WHERE task_id=:tid AND event_type='verification_result' ORDER BY id",
                tid=task_id,
            )
        for e in events:
            p = e["payload"]
            p = json.loads(p) if isinstance(p, str) else p
            print("event_id=", e["id"], "created_at=", e["created_at"])
            print("payload=", json.dumps(p, ensure_ascii=False)[:1000])
        ok_events = []
        for e in events:
            p = e["payload"]
            p = json.loads(p) if isinstance(p, str) else p
            ev = p.get("evidence") or {}
            if (
                p.get("tool") == "shell_exec"
                and p.get("status") == "verified"
                and p.get("reason")
                and ev.get("exists") is True
                and ev.get("hash")
            ):
                ok_events.append(e["id"])
        print("verified_event_ids=", ok_events)

        print("\n===== R11-5 真实文件核对 =====")
        from pathlib import Path

        f = Path(WS) / EXPECTED_REL
        print("file_path=", f)
        print("file_exists=", f.is_file())
        print("file_size=", f.stat().st_size if f.is_file() else None)
        print("file_content=", f.read_text(encoding="utf-8") if f.is_file() else None)

        print("\n===== R11-6 清理 =====")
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
        try:
            f.unlink()
            print("removed_file=", f)
        except OSError as exc:
            print("remove_file_skip", type(exc).__name__)
        print("cleanup_done")


if __name__ == "__main__":
    asyncio.run(main())