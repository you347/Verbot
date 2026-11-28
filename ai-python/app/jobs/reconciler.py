"""本文件用途
------------
H3B-P：启动/周期**容器对账**。只清理「Java 明确不活跃」的 ``verbot.managed=true``
容器，绝不误杀活跃未过期 Job，也不写 Java 状态、不重跑 Job。

依据
----
- ``doc/电子规划/ag/cards/H3B-P-RECONCILER.md``（规则与 fail-open 口径）
- ``doc/电子规划/ag/design/Agent-Harness-执行面设计.md`` §6.1/§6.2
- ``app/jobs/client.py``（``HarnessJobClient.list_jobs``，复用其重试/超时）
- ``app/jobs/containers.py``（label 清单 + 名称护栏 + kill 封装）

对账规则
--------
1. 先向 Java 取 ``running`` 与 ``cancel_requested`` 两个状态的 Job，建立 active 集合；
   任一状态列表失败/超时/达到返回上限（无法证明拿到全部活跃）→ **跳过本轮**，
   返回错误统计，不 kill 任何容器。
2. 扫描带 ``verbot.managed=true`` 的容器；名称不是 ``verbot-`` 安全格式 → 跳过。
3. ``job_id`` 为空/非法 UUID → 跳过（不猜）。
4. ``job_id`` 在 active 集合 → 跳过。
5. 其余（Java 终态/unknown/queued/不存在）→ ``docker kill``；失败只记 error 并计数，
   不抛出、不重试 Job。
"""

from __future__ import annotations

import asyncio
import logging
import uuid
from dataclasses import dataclass
from typing import Any, Callable, Mapping, Optional

from app.jobs.client import get_harness_job_client
from app.jobs.containers import (
    ManagedContainer,
    is_managed_container_name,
    kill_container,
    list_managed_containers,
)

logger = logging.getLogger(__name__)

#: 视为「活跃、绝不能杀」的 Java 状态（与卡 H3B-P 一致）。
ACTIVE_JOB_STATES: tuple[str, ...] = ("running", "cancel_requested")

#: 单状态列表上限（契约 maximum=100）；达到上限无法证明集齐 → 跳过本轮。
ACTIVE_LIST_LIMIT = 100


@dataclass
class ReconcileStats:
    """一轮对账的统计（只做观测，不参与状态机）。"""

    scanned: int = 0
    killed: int = 0
    skipped: int = 0
    errors: int = 0


def _valid_job_id(value: str) -> bool:
    """是否合法 UUID（runner 写入的 label 为小写标准格式）。"""
    try:
        parsed = uuid.UUID(value)
    except (ValueError, AttributeError, TypeError):
        return False
    return str(parsed) == value


def _container_field(container: Any, name: str) -> str:
    """兼容 dataclass 与 Mapping 的容器视图（fake 测试可传 dict）。"""
    if isinstance(container, Mapping):
        value = container.get(name)
    else:
        value = getattr(container, name, "")
    return str(value or "").strip()


async def _collect_active_job_ids(client: Any, stats: ReconcileStats) -> Optional[set[str]]:
    """取 active Job 集合；任一查询失败或不完整返回 ``None``（本轮跳过）。"""
    active: set[str] = set()
    for state in ACTIVE_JOB_STATES:
        try:
            jobs = await client.list_jobs(state=state, limit=ACTIVE_LIST_LIMIT)
        except Exception as exc:  # noqa: BLE001 - Java 不可用：fail-open 不杀
            logger.warning(
                "容器对账跳过本轮：Java Job 列表不可用 state=%s error=%s",
                state,
                type(exc).__name__,
            )
            stats.errors += 1
            return None
        if not isinstance(jobs, list):
            logger.warning(
                "容器对账跳过本轮：Java Job 列表响应非法 state=%s", state
            )
            stats.errors += 1
            return None
        if len(jobs) >= ACTIVE_LIST_LIMIT:
            # 达到契约上限：无法证明拿全活跃集合，宁可漏杀不可误杀。
            logger.warning(
                "容器对账跳过本轮：Java active 列表达到上限 state=%s limit=%s",
                state,
                ACTIVE_LIST_LIMIT,
            )
            stats.errors += 1
            return None
        for job in jobs:
            if not isinstance(job, Mapping):
                continue
            job_id = str(job.get("job_id") or "").strip().lower()
            if job_id:
                active.add(job_id)
    return active


async def reconcile_once(
    *,
    client: Any = None,
    container_lister: Optional[Callable[[], list[ManagedContainer]]] = None,
    container_killer: Optional[Callable[[str], bool]] = None,
) -> ReconcileStats:
    """执行一轮容器对账；返回 ``scanned/killed/skipped/errors``。

    依赖可注入（fake 只替换 Java/容器外部 I/O）。任何外部失败都只计数 + WARN，
    不向上抛：启动对账异常不得阻断 claim。
    """
    stats = ReconcileStats()
    job_client = client or get_harness_job_client()

    active = await _collect_active_job_ids(job_client, stats)
    if active is None:
        return stats

    lister = container_lister or list_managed_containers
    try:
        # docker CLI 是同步阻塞调用：放到线程池，避免拖住 claim loop / 事件循环。
        containers = await asyncio.to_thread(lister)
    except Exception as exc:  # noqa: BLE001 - 容器清单失败同样跳过
        logger.warning(
            "容器对账跳过本轮：容器列表失败 error=%s", type(exc).__name__
        )
        stats.errors += 1
        return stats

    killer = container_killer or kill_container
    seen_names: set[str] = set()
    for container in containers or []:
        stats.scanned += 1
        name = _container_field(container, "name")
        job_id = _container_field(container, "job_id").lower()

        if not is_managed_container_name(name):
            # 只处理带 label 且符合 runner 命名规则的容器。
            stats.skipped += 1
            continue
        if name in seen_names:
            stats.skipped += 1
            continue
        seen_names.add(name)
        if not _valid_job_id(job_id):
            stats.skipped += 1
            continue
        if job_id in active:
            stats.skipped += 1
            continue

        try:
            killed = bool(await asyncio.to_thread(killer, name))
        except Exception as exc:  # noqa: BLE001 - kill 失败只记 error
            logger.error(
                "容器对账终止异常（忽略）：job_id=%s error=%s",
                job_id,
                type(exc).__name__,
            )
            stats.errors += 1
            continue
        if killed:
            stats.killed += 1
            logger.info("容器对账已终止失主容器：job_id=%s", job_id)
        else:
            logger.error("容器对账终止失败（跳过）：job_id=%s", job_id)
            stats.errors += 1

    logger.info(
        "容器对账完成：scanned=%s killed=%s skipped=%s errors=%s",
        stats.scanned,
        stats.killed,
        stats.skipped,
        stats.errors,
    )
    return stats


__all__ = [
    "ACTIVE_JOB_STATES",
    "ACTIVE_LIST_LIMIT",
    "ReconcileStats",
    "reconcile_once",
]