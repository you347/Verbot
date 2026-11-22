"""eval 命名空间记忆夹具（默认 dry-run；只清理 ``eval:`` 前缀行）。

为什么需要命名空间
------------------
``memory_hit`` 三条种子要求“已有记忆命中、不再追问”。直接往真实用户/真实
``agent_memories`` 写夹具会污染用户记忆（WB-1 卡 §6 停手条件）。本夹具只允许：
- 使用**评测专用** ``user_id`` / ``agent_id``（由调用方显式传入）；
- 每条记忆正文强制带 ``eval:{run_id}:`` 前缀；
- 清理时**只删除**匹配当前 ``eval:{run_id}:`` 前缀的行，其它行只计数不删除；
- 默认 ``dry_run=True``：只产出计划，不调用写/删端口。

端口（可注入，单测完全离线）
----------------------------
- ``write(SeedRow) -> int``：真实实现包 ``app.core.memory.write_agent_memory``；
- ``list_rows(user_id, agent_id) -> Sequence[Mapping]``：真实实现包
  ``list_agent_memories``（返回含 ``id`` / ``content`` 的行）；
- ``delete(user_id, agent_id, memory_id, hard=False) -> None``：真实实现包
  ``delete_agent_memory``（默认软删）。

边界：本模块**不 import** ``app.*``（真实接线在 CLI 的惰性导入），因此纯单测
不会连接 MySQL / Chroma。
"""

from __future__ import annotations

import argparse
import asyncio
import inspect
import json
import os
import re
import sys
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable, Mapping, Sequence

#: eval 命名空间固定前缀（清理判据，永远不能放宽）。
EVAL_PREFIX = "eval:"

#: run_id 只允许安全字符，避免前缀注入（如 ``eval:../``）。
_RUN_ID_PATTERN = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,63}$")


def _text(value: Any) -> str:
    return str(value).strip() if value is not None else ""


@dataclass(frozen=True)
class SeedRow:
    """一条待写入的 eval 记忆（正文已带命名空间前缀）。"""

    user_id: int
    agent_id: int
    category: str
    content: str
    source: str = "user_explicit"
    confidence: str = "high"
    expiry_type: str = "permanent"


@dataclass(frozen=True)
class MemorySeedPlan:
    """一次夹具注入计划（dry-run 也产出同样结构，便于报告贴真值）。"""

    namespace: str
    user_id: int
    agent_id: int
    rows: tuple[SeedRow, ...]

    def public(self) -> dict[str, Any]:
        return {
            "namespace": self.namespace,
            "user_id": self.user_id,
            "agent_id": self.agent_id,
            "prefix": f"{EVAL_PREFIX}{self.namespace}:",
            "rows": [
                {
                    "category": row.category,
                    "content_prefix_ok": is_eval_content(row.content, self.namespace),
                    "chars": len(row.content),
                }
                for row in self.rows
            ],
        }


def build_namespace(run_id: str) -> str:
    """校验并返回命名空间（run_id）。非法直接抛错，不静默降级。"""
    namespace = _text(run_id)
    if not _RUN_ID_PATTERN.match(namespace):
        raise ValueError(
            "run_id 非法：需为 1~64 位字母/数字/._-，且以字母或数字开头"
        )
    return namespace


def build_seed_rows(
    memories: Sequence[str],
    *,
    user_id: int,
    agent_id: int,
    run_id: str,
    category: str = "task_preference",
) -> tuple[SeedRow, ...]:
    """把用例 ``context.memory`` 文本转成带 ``eval:{run_id}:`` 前缀的行。"""
    if int(user_id) <= 0 or int(agent_id) <= 0:
        raise ValueError("必须显式传入评测专用 user_id / agent_id（>0），拒绝猜测真实账号")
    namespace = build_namespace(run_id)
    items = [_text(item) for item in memories if _text(item)]
    if not items:
        raise ValueError("memory 不能为空")
    return tuple(
        SeedRow(
            user_id=int(user_id),
            agent_id=int(agent_id),
            category=category,
            content=f"{EVAL_PREFIX}{namespace}:{item}",
        )
        for item in items
    )


def build_seed_plan(
    memories: Sequence[str],
    *,
    user_id: int,
    agent_id: int,
    run_id: str,
    category: str = "task_preference",
) -> MemorySeedPlan:
    rows = build_seed_rows(
        memories,
        user_id=user_id,
        agent_id=agent_id,
        run_id=run_id,
        category=category,
    )
    return MemorySeedPlan(
        namespace=run_id,
        user_id=int(user_id),
        agent_id=int(agent_id),
        rows=rows,
    )


def is_eval_content(content: Any, namespace: str | None = None) -> bool:
    """正文是否属于 eval 命名空间；给 namespace 时只认当前 run。"""
    text = _text(content)
    if not text.startswith(EVAL_PREFIX):
        return False
    if namespace is None:
        return True
    return text.startswith(f"{EVAL_PREFIX}{build_namespace(namespace)}:")


async def _invoke(fn: Callable[..., Any], *args: Any, **kwargs: Any) -> Any:
    result = fn(*args, **kwargs)
    if inspect.isawaitable(result):
        return await result
    return result


@dataclass
class MemorySeedFixture:
    """eval 记忆夹具（async 端口；sync 假件也可直接传）。"""

    write: Callable[[SeedRow], Any]
    list_rows: Callable[..., Any]
    delete: Callable[..., Any]
    _inserted: list[int] = field(default_factory=list)

    async def insert(self, plan: MemorySeedPlan, *, dry_run: bool = True) -> dict[str, Any]:
        """插入记忆；``dry_run=True`` 只返回计划，不调用 ``write``。"""
        for row in plan.rows:
            if not is_eval_content(row.content, plan.namespace):
                raise ValueError("拒绝写入非 eval 命名空间记忆")
        if dry_run:
            return {
                "dry_run": True,
                "namespace": plan.namespace,
                "planned": len(plan.rows),
                "inserted_ids": [],
                "rows": plan.public()["rows"],
            }
        inserted: list[int] = []
        for row in plan.rows:
            memory_id = int(await _invoke(self.write, row))
            inserted.append(memory_id)
            self._inserted.append(memory_id)
        return {
            "dry_run": False,
            "namespace": plan.namespace,
            "planned": len(plan.rows),
            "inserted_ids": inserted,
            "rows": plan.public()["rows"],
        }

    async def cleanup(
        self,
        *,
        user_id: int,
        agent_id: int,
        namespace: str,
        dry_run: bool = True,
    ) -> dict[str, Any]:
        """只清理当前 ``eval:{namespace}:`` 前缀的行；其它行只计数不删除。"""
        prefix = f"{EVAL_PREFIX}{build_namespace(namespace)}:"
        rows = await _invoke(self.list_rows, int(user_id), int(agent_id))
        matched: list[int] = []
        skipped = 0
        for row in rows or ():
            content = _text(row.get("content"))
            memory_id = row.get("id")
            if content.startswith(prefix) and memory_id is not None:
                matched.append(int(memory_id))
            else:
                skipped += 1
        if dry_run:
            return {
                "dry_run": True,
                "prefix": prefix,
                "matched_ids": matched,
                "deleted_ids": [],
                "skipped_rows": skipped,
            }
        deleted: list[int] = []
        for memory_id in matched:
            await _invoke(
                self.delete,
                user_id=int(user_id),
                agent_id=int(agent_id),
                memory_id=memory_id,
                hard=False,
            )
            deleted.append(memory_id)
        return {
            "dry_run": False,
            "prefix": prefix,
            "matched_ids": matched,
            "deleted_ids": deleted,
            "skipped_rows": skipped,
        }


# ---------------------------------------------------------------------------
# CLI（默认 dry-run；真实写库需显式 --apply + 环境变量授权）
# ---------------------------------------------------------------------------


def _load_case_memories(case_id: str) -> list[str]:
    from app.core.eval_cases import load_cases

    seed_path = Path(__file__).resolve().parents[1] / "seed_cases.json"
    for case in load_cases(seed_path):
        if case.case_id == case_id:
            return [str(item) for item in (case.context.get("memory") or ())]
    raise SystemExit(f"未知用例：{case_id}")


def _default_ports() -> tuple[Callable, Callable, Callable]:
    """真实端口（惰性导入 app.core.memory；仅在 --apply 分支使用）。"""
    from app.core import memory

    async def write(row: SeedRow) -> int:
        record = memory.AgentMemoryRecord(
            user_id=row.user_id,
            agent_id=row.agent_id,
            category=row.category,
            content=row.content,
            source=row.source,
            confidence=row.confidence,
            expiry_type=row.expiry_type,
        )
        return await memory.write_agent_memory(record)

    async def list_rows(user_id: int, agent_id: int) -> Sequence[Mapping[str, Any]]:
        return await memory.list_agent_memories(user_id=user_id, agent_id=agent_id)

    async def delete(
        *, user_id: int, agent_id: int, memory_id: int, hard: bool = False
    ) -> None:
        await memory.delete_agent_memory(
            user_id=user_id, agent_id=agent_id, memory_id=memory_id, hard=hard
        )

    return write, list_rows, delete


def main(argv: Sequence[str] | None = None) -> int:
    # 直接以脚本运行（``python evals/fixtures/memory_seed.py``）时补齐 import 根。
    ai_python_root = str(Path(__file__).resolve().parents[2])
    if ai_python_root not in sys.path:
        sys.path.insert(0, ai_python_root)
    parser = argparse.ArgumentParser(description="eval 命名空间记忆夹具（默认 dry-run）")
    parser.add_argument("--case", default="", help="种子用例 id（取 context.memory；cleanup 可省略）")
    parser.add_argument("--run-id", required=True, help="本次评测 run 标识（命名空间）")
    parser.add_argument("--user-id", type=int, required=True, help="评测专用 user_id")
    parser.add_argument("--agent-id", type=int, required=True, help="评测专用 agent_id")
    parser.add_argument("--apply", action="store_true", help="真实写库（需环境变量授权）")
    parser.add_argument("--cleanup", action="store_true", help="清理当前命名空间")
    parser.add_argument("--json", action="store_true", help="JSON 输出")
    args = parser.parse_args(argv)

    apply = bool(args.apply)
    if apply and os.environ.get("VERBOT_EVAL_MEMORY_APPLY") != "1":
        raise SystemExit(
            "拒绝真实写库：需显式设置 VERBOT_EVAL_MEMORY_APPLY=1（主控授权）"
        )
    write, list_rows, delete = _default_ports() if apply else (
        lambda row: -1,
        lambda user_id, agent_id: [],
        lambda **kwargs: None,
    )
    fixture = MemorySeedFixture(write=write, list_rows=list_rows, delete=delete)

    if args.cleanup:
        result = asyncio.run(
            fixture.cleanup(
                user_id=args.user_id,
                agent_id=args.agent_id,
                namespace=args.run_id,
                dry_run=not apply,
            )
        )
    else:
        if not args.case:
            raise SystemExit("非 cleanup 模式需 --case（取用例 context.memory）")
        memories = _load_case_memories(args.case)
        plan = build_seed_plan(
            memories,
            user_id=args.user_id,
            agent_id=args.agent_id,
            run_id=args.run_id,
        )
        result = asyncio.run(fixture.insert(plan, dry_run=not apply))

    if args.json:
        print(json.dumps(result, ensure_ascii=False, indent=2))
    else:
        mode = "APPLY" if apply else "DRY-RUN"
        print(f"[{mode}] {json.dumps(result, ensure_ascii=False)}")
    return 0


if __name__ == "__main__":  # pragma: no cover - 手工入口
    raise SystemExit(main())


__all__ = [
    "EVAL_PREFIX",
    "MemorySeedFixture",
    "MemorySeedPlan",
    "SeedRow",
    "build_namespace",
    "build_seed_plan",
    "build_seed_rows",
    "is_eval_content",
    "main",
]