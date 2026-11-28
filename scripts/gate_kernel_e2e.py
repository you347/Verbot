"""Kernel AA-07/08/10 真实 API E2E（Java Autonomy 开启）。

前置：Java :8082 以 VERBOT_AUTONOMY_ENABLED=true 启动；GATE_JWT 为用户 JWT。
覆盖：goal CRUD/pause/resume；inbox 去重/claim/ack；proposal 决策；
outbox 入队去重/mark-sent；agent_events 用户隔离且 task_events task_id=0 零新增。
"""

from __future__ import annotations

import asyncio
import hashlib
import json
import os
import time
import uuid

import httpx
from sqlalchemy import text

from app.core.config import settings
from app.core.memory import get_engine

JAVA = "http://127.0.0.1:8082"
TOKEN = os.environ.get("GATE_JWT", "").strip()
MARK = f"KERNEL-E2E {int(time.time())}"


def q(conn, sql, **params):
    return conn.execute(text(sql), params).mappings().all()


def count(sql, **params) -> int:
    with get_engine().connect() as conn:
        return int(conn.execute(text(sql), params).scalar() or 0)


async def main() -> int:
    if not TOKEN:
        print("GATE_JWT missing")
        return 2
    user_headers = {"Authorization": f"Bearer {TOKEN}", "Content-Type": "application/json"}
    internal = {"X-Internal-Key": settings.require_internal_key(), "Content-Type": "application/json"}
    passed, failed = [], []

    def check(name: str, cond: bool, detail: str = "") -> None:
        (passed if cond else failed).append(name)
        print(f"[{'PASS' if cond else 'FAIL'}] {name} {detail}")

    async with httpx.AsyncClient(base_url=JAVA, timeout=20, trust_env=False) as c:
        # 1) goal CRUD/状态
        r = await c.post("/api/v1/autonomy/goals", headers=user_headers, json={
            "title": MARK, "objective": "gate", "success_criteria": "goal persisted",
            "autonomy_level": "L2", "budget_json": {"tool_calls": 10, "tokens": 10000},
        })
        check("goal-create", r.status_code == 200, f"http={r.status_code}")
        goal = ((r.json() or {}).get("data") or {}) if r.status_code == 200 else {}
        gid = int(goal.get("id") or 0)
        check("goal-id", gid > 0, str(goal.get("status")))
        r = await c.get("/api/v1/autonomy/goals", headers=user_headers)
        check("goal-list", r.status_code == 200 and any(int(x.get("id") or 0) == gid for x in ((r.json().get("data") or {}).get("items") or [])))
        r = await c.patch(f"/api/v1/autonomy/goals/{gid}", headers=user_headers, json={"status": "paused"})
        check("goal-pause", r.status_code == 200 and (r.json().get("data") or {}).get("status") == "paused", f"http={r.status_code}")
        r = await c.patch(f"/api/v1/autonomy/goals/{gid}", headers=user_headers, json={"status": "active"})
        check("goal-resume", r.status_code == 200 and (r.json().get("data") or {}).get("status") == "active", f"http={r.status_code}")

        # 2) inbox 去重/claim/ack
        source_id = f"gate-{uuid.uuid4().hex[:10]}"
        body = {"user_id": 1, "goal_id": gid, "event_type": "timer", "source": "gate",
                "source_id": source_id, "payload_json": {"risk": "low", "urgent": True}}
        r1 = await c.post("/api/v1/internal/inbox/events", headers=internal, json=body)
        r2 = await c.post("/api/v1/internal/inbox/events", headers=internal, json=body)
        d1 = (r1.json().get("data") or {}) if r1.status_code == 200 else {}
        d2 = (r2.json().get("data") or {}) if r2.status_code == 200 else {}
        e1 = d1.get("event") or d1
        e2 = d2.get("event") or d2
        d1 = {**e1, "deduplicated": d1.get("deduplicated")}
        d2 = {**e2, "deduplicated": d2.get("deduplicated")}
        check("inbox-dedupe", r1.status_code == 200 and r2.status_code == 200 and bool(d2.get("deduplicated")) and int(d1.get("id") or 0) == int(d2.get("id") or 0), f"{d1} {d2}")
        iid = int(d1.get("id") or 0)
        claim = {"claimed_by": "gate-worker", "lease_seconds": 60}
        r = await c.post(f"/api/v1/internal/inbox/{iid}/claim", headers=internal, json=claim)
        check("inbox-claim", r.status_code == 200, f"http={r.status_code}")
        r = await c.post(f"/api/v1/internal/inbox/{iid}/ack", headers=internal, json={"claimed_by": "gate-worker", "outcome": "done"})
        check("inbox-ack", r.status_code == 200 and (r.json().get("data") or {}).get("status") == "done", f"http={r.status_code}")

        # 3) proposal + decision
        pid_source = f"proposal-{uuid.uuid4().hex[:10]}"
        prop_body = {"user_id": 1, "goal_id": gid, "event_type": "proposal", "source": "gate",
                     "source_id": pid_source, "payload_json": {"goal_id": gid, "risk": "low",
                                                               "summary": "gate proposal"}}
        r = await c.post("/api/v1/internal/inbox/events", headers=internal, json=prop_body)
        pdata = (r.json().get("data") or {}) if r.status_code == 200 else {}
        pid = int(((pdata.get("event") or pdata).get("id") or 0))
        check("proposal-create", r.status_code == 200 and pid > 0, f"http={r.status_code}")
        r = await c.get("/api/v1/autonomy/inbox", headers=user_headers, params={"status": "pending", "event_type": "proposal"})
        items = ((r.json().get("data") or {}).get("items") or []) if r.status_code == 200 else []
        check("proposal-list", any(int(x.get("id") or 0) == pid for x in items), f"n={len(items)}")
        r = await c.post(f"/api/v1/autonomy/inbox/{pid}/decision", headers=user_headers, json={"decision": "approve", "reason": "gate"})
        check("proposal-approve", r.status_code == 200, f"http={r.status_code}")

        # 4) outbox 去重/mark-sent
        dedupe = hashlib.sha256(f"gate|{time.time()}".encode()).hexdigest()
        msg = {"user_id": 1, "channel": "inbox", "priority": "normal", "title": MARK,
               "body": "gate outbox", "dedupe_key": dedupe}
        o1 = await c.post("/api/v1/internal/outbox/messages", headers=internal, json=msg)
        o2 = await c.post("/api/v1/internal/outbox/messages", headers=internal, json=msg)
        od1 = (o1.json().get("data") or {}) if o1.status_code == 200 else {}
        od2 = (o2.json().get("data") or {}) if o2.status_code == 200 else {}
        m1 = od1.get("message") or od1
        m2 = od2.get("message") or od2
        od1 = {**m1, "deduplicated": od1.get("deduplicated")}
        od2 = {**m2, "deduplicated": od2.get("deduplicated")}
        check("outbox-dedupe", o1.status_code == 200 and o2.status_code == 200 and bool(od2.get("deduplicated")),
              f"{od1.get('id')} {od2.get('id')}")
        oid = int(od1.get("id") or 0)
        r = await c.post(f"/api/v1/internal/outbox/{oid}/mark-sent", headers=internal, json={})
        check("outbox-mark-sent", r.status_code == 200 and (r.json().get("data") or {}).get("status") == "sent", f"http={r.status_code}")
        r = await c.get("/api/v1/autonomy/outbox", headers=user_headers)
        check("outbox-user-list", r.status_code == 200 and any(int(x.get("id") or 0) == oid for x in ((r.json().get("data") or {}).get("items") or [])))

    # 5) 审计隔离
    try:
        goal_events = count("SELECT COUNT(*) FROM agent_events WHERE user_id=1 AND event_type LIKE 'goal_%'")
        inbox_events = count("SELECT COUNT(*) FROM agent_events WHERE user_id=1 AND event_type LIKE 'inbox_%'")
        outbox_events = count("SELECT COUNT(*) FROM agent_events WHERE user_id=1 AND event_type LIKE 'outbox_%'")
        sentinel = count("SELECT COUNT(*) FROM task_events WHERE task_id=0")
        check("agent-events-goal", goal_events > 0, str(goal_events))
        check("agent-events-inbox", inbox_events > 0, str(inbox_events))
        check("agent-events-outbox", outbox_events > 0, str(outbox_events))
        check("task-events-sentinel-zero", sentinel == 0, str(sentinel))
    except Exception as exc:  # noqa: BLE001
        check("agent-events-query", False, type(exc).__name__)

    # 清理测试行（保留 agent_events 审计？清理用户测试数据）
    with get_engine().begin() as conn:
        conn.execute(text("DELETE FROM agent_events WHERE user_id=1 AND (goal_id IN (SELECT id FROM agent_goals WHERE title=:m) OR outbox_id IN (SELECT id FROM agent_outbox WHERE title=:m))"), {"m": MARK})
        conn.execute(text("DELETE FROM agent_goals WHERE user_id=1 AND title=:m"), {"m": MARK})
        conn.execute(text("DELETE FROM agent_outbox WHERE user_id=1 AND title=:m"), {"m": MARK})
        conn.execute(text("DELETE FROM agent_inbox WHERE user_id=1 AND source='gate'"))
    print(f"\nKERNEL RESULT PASS={len(passed)} FAIL={len(failed)}")
    return 0 if not failed else 1


if __name__ == "__main__":
    raise SystemExit(asyncio.run(main()))