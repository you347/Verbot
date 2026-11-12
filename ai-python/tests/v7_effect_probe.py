"""V7 fault-injection helper: enqueue/query a callback effect against the real queue.

Used by ``scripts/verify-runtime.ps1`` so the PowerShell host does not have to pass
multi-line Python source with embedded quotes through ``python -c`` (PowerShell 5
strips those quotes from native command lines).

This is not a fake Java endpoint: ``enqueue`` calls the real
``JavaCallbackClient.report_task_status`` while Java is down and exits before the
1/3/9 retry loop is exhausted, leaving the outbox row pending for the next Python
startup drain.

Usage:
    python tests/v7_effect_probe.py enqueue <task_id> <run_id>
    python tests/v7_effect_probe.py state <effects.sqlite>
"""

from __future__ import annotations

import asyncio
import os
import sqlite3
import sys
from pathlib import Path

AI_PYTHON_DIR = Path(__file__).resolve().parents[1]
if str(AI_PYTHON_DIR) not in sys.path:
    sys.path.insert(0, str(AI_PYTHON_DIR))

from app.core.effects import get_effect_queue  # noqa: E402
from app.services.java_callback import get_java_callback_client  # noqa: E402


async def enqueue(task_id: int, run_id: str) -> None:
    queue = get_effect_queue()
    await queue.ensure_ready()
    client = get_java_callback_client()
    client.attach_effect_queue(queue)
    asyncio.create_task(
        client.report_task_status(
            task_id,
            status="done",
            result_summary="v7 replay",
            run_id=run_id,
        )
    )
    # Java is down; the client is inside its 1/3/9 retry loop. Exit before the
    # retries are exhausted so the outbox row stays pending (not dead).
    await asyncio.sleep(1.5)
    print("EFFECT_PENDING=%d" % (await queue.pending_count(include_quiet=True)), flush=True)
    conn = sqlite3.connect(str(queue.path))
    row = conn.execute(
        "select key, state from effect where kind='callback' order by seq desc limit 1"
    ).fetchone()
    conn.close()
    if row:
        print("EFFECT_KEY=" + row[0], flush=True)
        print("EFFECT_STATE=" + row[1], flush=True)
    os._exit(0)


def state(db_path: str) -> None:
    conn = sqlite3.connect(db_path)
    row = conn.execute(
        "select state from effect where kind='callback' order by seq desc limit 1"
    ).fetchone()
    print(row[0] if row else "missing")
    conn.close()


if __name__ == "__main__":
    if len(sys.argv) >= 4 and sys.argv[1] == "enqueue":
        asyncio.run(enqueue(int(sys.argv[2]), sys.argv[3]))
    elif len(sys.argv) >= 3 and sys.argv[1] == "state":
        state(sys.argv[2])
    else:
        raise SystemExit("usage: enqueue <task_id> <run_id> | state <db>")
