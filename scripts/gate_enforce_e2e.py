"""受控 permission enforce E2E（真实 Python 服务 + 真实模型）。

前置：Python :8000 以 AG_PERMISSION_ENFORCE_MODE=enforce 启动；Java/LLM 可用。
覆盖：
1) file_write 写 demo-workspace/.env → 应注册 policy ask（reason_code=policy），
   内部 allow_once 后写入成功；
2) file_write 写 demo-workspace/enforce-ok.txt → 普通工作区写入，应 allow、不注册许可。

用法（ai-python 目录或 PYTHONPATH=.）：
    py -3.14 scripts/gate_enforce_e2e.py
"""

from __future__ import annotations

import asyncio
import json
import time
import uuid
from pathlib import Path

import httpx
from sqlalchemy import text

from app.core.config import settings
from app.core.memory import get_engine

REPO = Path(__file__).resolve().parents[1]
WS = (REPO / "demo-workspace").resolve()
ENV_FILE = WS / ".env"
OK_FILE = WS / "enforce-ok.txt"
MARKER = f"ENFORCE-E2E {int(time.time())}"


def q(conn, sql: str, **params):
    return conn.execute(text(sql), params).mappings().all()


async def run_task(prompt: str, skills: list[dict], allowed_tools: list[str]) -> tuple[int, str]:
    engine = get_engine()
    session_id = f"enforce-e2e-{int(time.time())}-{uuid.uuid4().hex[:6]}"
    run_id = str(uuid.uuid4())
    with engine.begin() as conn:
        conn.execute(
            text(
                "INSERT INTO sessions (session_id,user_id,agent_id,workspace_path,title,status,"
                "last_message_at,created_at,updated_at) VALUES (:sid,1,1,:ws,:title,'active',NOW(),NOW(),NOW())"
            ),
            {"sid": session_id, "ws": str(WS), "title": MARKER},
        )
        res = conn.execute(
            text(
                "INSERT INTO tasks (session_id,user_id,agent_id,title,input_text,input_type,origin,"
                "command_mode,workspace_path,status,is_deleted,created_at,updated_at) VALUES ("
                ":sid,1,1,:title,:input,'text','user','goal',:ws,'planning',0,NOW(),NOW())"
            ),
            {"sid": session_id, "title": MARKER, "input": prompt, "ws": str(WS)},
        )
        task_id = int(res.lastrowid)
        scope = {"workspace_path": str(WS), "allowed_tools": allowed_tools}
        res = conn.execute(
            text(
                "INSERT INTO task_mandates (task_id,user_id,agent_id,strength,origin,scope_json,"
                "policy_version,issued_at) VALUES (:tid,1,1,'explicit','user',:scope,'enforce-e2e',NOW())"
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

    payload = {
        "task_id": task_id,
        "agent_id": 1,
        "user_id": 1,
        "session_id": session_id,
        "run_id": run_id,
        "command_mode": "goal",
        "workspace_path": str(WS),
        "input_text": prompt,
        "agent_config": {
            "id": 1,
            "name": "百炼助手",
            "role_description": "enforce 测试",
            "system_prompt": "你是测试助手。严格按用户要求调用工具。",
            "model_name": "qwen-plus",
            "max_turns": 12,
            "memory_enabled": False,
            "temperature": 0.1,
            "workspace_path": str(WS),
            "skills": skills,
        },
        "mandate": {
            "mandate_id": mandate_id,
            "scope": scope,
            "policy_version": "enforce-e2e",
        },
    }
    headers = {"X-Internal-Key": settings.require_internal_key()}
    async with httpx.AsyncClient(base_url="http://127.0.0.1:8000", timeout=30, trust_env=False) as client:
        r = await client.post("/api/v1/tasks/execute", json=payload, headers=headers)
        print(f"execute_http={r.status_code}")
        requests_seen: list[dict] = []
        approved_ids: set[str] = set()
        final = None
        deadline = time.time() + 180
        while time.time() < deadline:
            await asyncio.sleep(2)
            with engine.connect() as conn:
                row = dict(q(conn, "SELECT status,error_message,result_summary FROM tasks WHERE id=:tid", tid=task_id)[0])
                pending = q(
                    conn,
                    "SELECT request_id,tool,args_hash,policy_version,run_id,args_json,reason,reason_code "
                    "FROM tool_permission_requests WHERE task_id=:tid AND status IN ('requested','pending') ORDER BY id",
                    tid=task_id,
                )
            final = row["status"]
            if pending:
                requests_seen.extend(dict(p) for p in pending)
                for p in pending:
                    if p["request_id"] in approved_ids:
                        continue
                    approved_ids.add(p["request_id"])
                    body = {
                        "request_id": p["request_id"],
                        "decision": "allow_once",
                        "tool": p["tool"],
                        "args_hash": p["args_hash"],
                        "policy_version": p["policy_version"],
                        "run_id": p["run_id"],
                    }
                    resp = await client.post(f"/api/v1/tasks/{task_id}/permission", json=body, headers=headers)
                    print(f"approve {p['request_id']} tool={p['tool']} http={resp.status_code}")
            if final in ("done", "error", "cancelled"):
                break
        print(f"task_id={task_id} final={final}")
        with engine.connect() as conn:
            all_req = q(
                conn,
                "SELECT tool,status,decision,reason_code,reason FROM tool_permission_requests WHERE task_id=:tid ORDER BY id",
                tid=task_id,
            )
        print("permission_requests=", [dict(x) for x in all_req])
        with engine.begin() as conn:
            conn.execute(text("UPDATE tasks SET is_deleted=1 WHERE id=:tid"), {"tid": task_id})
            conn.execute(text("UPDATE sessions SET is_deleted=1 WHERE session_id=:sid"), {"sid": session_id})
        return task_id, final


async def main() -> int:
    # 清理旧测试文件
    for path in (ENV_FILE, OK_FILE):
        try:
            path.unlink()
        except FileNotFoundError:
            pass

    print("===== ENFORCE-1 .env 写入（应 policy ask）=====")
    prompt_env = (
        "这是受控验证：只调用一次 file_write，path 必须严格为 "
        f"{ENV_FILE.as_posix()}，content 为 B25_ENFORCE_TEST=1，mode 为 w。"
        "不要用 shell_exec 或其它路径替代，写完直接回复结果。"
    )
    task1, final1 = await run_task(
        prompt_env,
        [{"id": 2, "skill_code": "file_read", "name": "读取文件"},
         {"id": 3, "skill_code": "file_write", "name": "写入文件"}],
        ["file_read", "file_write"],
    )
    env_ok = ENV_FILE.is_file() and "B25_ENFORCE_TEST=1" in ENV_FILE.read_text(encoding="utf-8", errors="replace")
    print(f"env_file_exists={ENV_FILE.is_file()} env_content_ok={env_ok} final={final1}")

    print("\n===== ENFORCE-2 普通工作区写入（应 allow、无 ask）=====")
    prompt_ok = (
        "这是受控验证：只调用一次 file_write，path 必须严格为 "
        f"{OK_FILE.as_posix()}，content 为 enforce-ok，mode 为 w。"
        "不要用 shell_exec 或其它路径替代，写完直接回复结果。"
    )
    task2, final2 = await run_task(
        prompt_ok,
        [{"id": 2, "skill_code": "file_read", "name": "读取文件"},
         {"id": 3, "skill_code": "file_write", "name": "写入文件"}],
        ["file_read", "file_write"],
    )
    ok_ok = OK_FILE.is_file() and OK_FILE.read_text(encoding="utf-8", errors="replace").strip() == "enforce-ok"
    print(f"ok_file_exists={OK_FILE.is_file()} ok_content={ok_ok} final={final2}")

    # 清理测试文件
    for path in (ENV_FILE, OK_FILE):
        try:
            path.unlink()
        except FileNotFoundError:
            pass
    print(f"\nRESULT env_final={final1} env_ok={env_ok} normal_final={final2} normal_ok={ok_ok}")
    return 0 if (final1 == "done" and env_ok and final2 == "done" and ok_ok) else 1


if __name__ == "__main__":
    raise SystemExit(asyncio.run(main()))