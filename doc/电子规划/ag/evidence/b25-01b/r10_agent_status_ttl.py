# -*- coding: utf-8 -*-
"""B25-01B R-10a：Python state.set_agent_status 写入 Redis Hash，核对 TTL≈90s。

运行：cd ai-python && PYTHONPATH=. py -3.14 <本文件>
"""
from __future__ import annotations

import asyncio
import time

from app.core import state


async def main() -> None:
    user_id, agent_id = 999999, 999999
    key = state.agent_status_key(user_id, agent_id)
    redis = state.get_redis()
    await redis.delete(key)

    snapshot = await state.set_agent_status(
        user_id=user_id,
        agent_id=agent_id,
        agent_name="B25-01B-TTL-Probe",
        status="running",
        task_id=None,
        message="b25-01b ttl probe",
        publish=False,
    )
    ttl = await redis.ttl(key)
    data = await redis.hgetall(key)
    print("key=", key)
    print("snapshot_status=", snapshot.status, "updated_at=", snapshot.updated_at)
    print("redis_type=", await redis.type(key))
    print("ttl_seconds=", ttl, "ttl_ok_80_100=", 80 <= ttl <= 100)
    print("hash_fields=", sorted(data.keys()))
    print("hash_status=", data.get("status"), "hash_task_id=", data.get("task_id"))

    got = await state.get_agent_status(user_id, agent_id)
    print("get_agent_status_ok=", bool(got) and got.get("status") == "running")

    await asyncio.sleep(2)
    ttl2 = await redis.ttl(key)
    print("ttl_after_2s=", ttl2, "decreasing=", ttl2 < ttl)

    await redis.delete(key)
    print("deleted=", await redis.exists(key) == 0)


if __name__ == "__main__":
    asyncio.run(main())