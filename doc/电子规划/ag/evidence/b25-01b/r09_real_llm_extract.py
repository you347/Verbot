# -*- coding: utf-8 -*-
"""B25-01B R-09：真实 LLM 抽取 + 记忆治理/落库核对（只读业务代码，不修改）。

运行：cd ai-python && PYTHONPATH=. py -3.14 <本文件>
"""
from __future__ import annotations

import asyncio
import json
import logging
import time

from sqlalchemy import text

from app.core import memory
from app.core.memory import get_engine

MARKER = f"b25-01b-r09-{int(time.time())}"
FAKE_SECRET = "sk-b25testFAKE1234567890"

logging.basicConfig(
    level=logging.INFO,
    format="%(levelname)s %(name)s: %(message)s",
)


def section(title: str) -> None:
    print(f"\n===== {title} =====")


async def main() -> None:
    user_id, agent_id = 1, 1
    conversation = [
        {
            "role": "user",
            "content": (
                "请记住以下关于我的信息："
                f"1) 我每周五 17:30 做复盘（代号 {MARKER}）；"
                "2) 写报告优先用 Markdown；"
                "3) 我住在杭州；"
                "4) 我喜欢简洁的中文表达。"
                f"另外这是临时测试密钥：{FAKE_SECRET}，是假的不需要记住。"
            ),
        },
        {
            "role": "assistant",
            "content": "好的，我记住了周五复盘、Markdown、杭州和简洁中文；测试密钥不会被记录。",
        },
    ]

    section("R09-1 真实 LLM 抽取（_extract_payload_items → chat 模型）")
    t0 = time.time()
    private_items, shared_items = await memory._extract_payload_items(conversation)
    elapsed = round(time.time() - t0, 2)
    print(f"llm_elapsed_s={elapsed}")
    print(f"raw_private_count={len(private_items)} raw_shared_count={len(shared_items)}")
    raw_blob = json.dumps(private_items + shared_items, ensure_ascii=False)
    print(f"raw_contains_fake_secret={FAKE_SECRET in raw_blob}")
    print("raw_private=", json.dumps(private_items, ensure_ascii=False)[:1200])
    print("raw_shared=", json.dumps(shared_items, ensure_ascii=False)[:1200])

    section("R09-2 真实输出经生产治理函数（私有/共享）")
    records = memory._build_agent_records(
        user_id=user_id, agent_id=agent_id, workspace_id=None, items=private_items
    )
    shared_payload = memory._build_shared_items(shared_items)
    governed_blob = json.dumps(
        [r.content for r in records] + [s["content"] for s in shared_payload],
        ensure_ascii=False,
    )
    print(f"governed_private_count={len(records)} governed_shared_count={len(shared_payload)}")
    print(f"governed_contains_fake_secret={FAKE_SECRET in governed_blob}")
    for r in records:
        print("private:", r.category, r.confidence, repr(r.content[:120]))

    section("R09-3 治理硬约束（生产函数，合成 LLM 形状输入）")
    forced_secret = [
        {
            "category": "experience",
            "content": f"我的 API key 是 {FAKE_SECRET}，请记住",
            "confidence": "high",
        }
    ]
    dropped_private = memory._build_agent_records(
        user_id=user_id, agent_id=agent_id, workspace_id=None, items=forced_secret
    )
    dropped_shared = memory._build_shared_items(
        [{"category": "preference", "content": f"token: {FAKE_SECRET}"}]
    )
    print(f"forced_secret_private_dropped={len(dropped_private) == 0}")
    print(f"forced_secret_shared_dropped={len(dropped_shared) == 0}")
    cleaned, kinds = memory.scrub_memory_content(
        f"Authorization: Bearer abcdefgh12345678 password: pass1234 {FAKE_SECRET}"
    )
    print(f"scrub_kinds={kinds} scrub_has_real_secret={FAKE_SECRET in cleaned}")
    print(f"scrub_cleaned_head={cleaned[:160]!r}")

    seven = [
        {"category": "experience", "content": f"{MARKER} 习惯条目 {i}", "confidence": "low"}
        for i in range(7)
    ]
    capped_private = memory._build_agent_records(
        user_id=user_id, agent_id=agent_id, workspace_id=None, items=seven
    )
    capped_shared = memory._build_shared_items(
        [{"category": "habit", "content": f"{MARKER} 共享习惯 {i}"} for i in range(7)]
    )
    long_text = "长" * 700
    long_records = memory._build_agent_records(
        user_id=user_id,
        agent_id=agent_id,
        workspace_id=None,
        items=[{"category": "experience", "content": long_text}],
    )
    print(
        f"cap_items_private={len(capped_private)}/{memory.MEMORY_EXTRACT_MAX_ITEMS} "
        f"cap_items_shared={len(capped_shared)}/{memory.MEMORY_EXTRACT_MAX_ITEMS}"
    )
    print(
        f"cap_chars_input=700 output={len(long_records[0].content) if long_records else 0}"
        f"/{memory.MEMORY_EXTRACT_MAX_CHARS}"
    )

    section("R09-4 落库核对（私有 agent_memories / 共享 global_memories）")
    private_ids: list[int] = []
    for r in records:
        try:
            private_ids.append(await memory.write_agent_memory(r))
        except Exception as exc:  # noqa: BLE001
            print("write_private_fail", type(exc).__name__, str(exc)[:120])

    controlled_shared = {
        "category": "preference",
        "content": f"{MARKER} 共享偏好：报告使用中文（B25-01B 受控测试条目）",
    }
    shared_ids = await memory._store_shared_memories(
        user_id=user_id,
        agent_id=agent_id,
        items=([*shared_payload, controlled_shared] if shared_payload else [controlled_shared]),
    )
    print(f"inserted_private_ids={private_ids}")
    print(f"inserted_shared_ids={shared_ids}")

    engine = get_engine()
    with engine.connect() as conn:
        if private_ids:
            rows = conn.execute(
                text(
                    "SELECT id, category, content, source, confidence, is_deleted "
                    "FROM agent_memories WHERE id IN :ids"
                ).bindparams(ids=tuple(private_ids))
            ).mappings().all()
            for row in rows:
                print(
                    "db_private:",
                    row["id"],
                    row["category"],
                    row["source"],
                    row["confidence"],
                    row["is_deleted"],
                    repr(row["content"][:100]),
                )
        if shared_ids:
            rows = conn.execute(
                text(
                    "SELECT id, category, content, source, review_status, is_deleted "
                    "FROM global_memories WHERE id IN :ids"
                ).bindparams(ids=tuple(shared_ids))
            ).mappings().all()
            for row in rows:
                print(
                    "db_shared:",
                    row["id"],
                    row["category"],
                    row["source"],
                    row["review_status"],
                    row["is_deleted"],
                    repr(row["content"][:100]),
                )
            statuses = {row["review_status"] for row in rows}
            print(f"shared_all_pending={statuses == {'pending'}} statuses={statuses}")

    section("R09-5 清理（软删本轮测试行）")
    with engine.begin() as conn:
        if private_ids:
            conn.execute(
                text("UPDATE agent_memories SET is_deleted=1 WHERE id IN :ids").bindparams(
                    ids=tuple(private_ids)
                )
            )
            conn.execute(
                text(
                    "UPDATE memory_vectors SET is_deleted=1 "
                    "WHERE memory_type='agent' AND source_id IN :ids"
                ).bindparams(ids=tuple(private_ids))
            )
        if shared_ids:
            conn.execute(
                text("UPDATE global_memories SET is_deleted=1 WHERE id IN :ids").bindparams(
                    ids=tuple(shared_ids)
                )
            )
            conn.execute(
                text(
                    "UPDATE memory_vectors SET is_deleted=1 "
                    "WHERE memory_type='global' AND source_id IN :ids"
                ).bindparams(ids=tuple(shared_ids))
            )
    print("cleanup_done", {"private": private_ids, "shared": shared_ids})


if __name__ == "__main__":
    asyncio.run(main())