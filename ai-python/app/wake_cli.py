"""全局语音唤醒的启停入口（2026-10-28）。

用法（在 ai-python 目录下）：

    python -m app.wake_cli status     # 看开关与可用性
    python -m app.wake_cli enable     # 开启常听
    python -m app.wake_cli disable    # 关闭常听
    python -m app.wake_cli run        # 前台跑守护（Ctrl+C 退出）

设计：开关存在 Redis（``verbot:wake:enabled``），``run`` 每 2 秒同步一次，
所以「另开一个终端 disable」就能让前台守护自己停下——不需要杀进程。
"""

from __future__ import annotations

import asyncio
import json
import logging
import sys

from app.services.wake import (
    ENABLED_KEY,
    LAST_KEY,
    WakeController,
    build_default_daemon,
    fallback_status,
)


async def _status() -> int:
    controller = WakeController()
    enabled = await controller.is_enabled()
    last = await controller.last_utterance()
    _, reason = build_default_daemon()
    payload = {
        "enabled": enabled,
        "redis_key": ENABLED_KEY,
        "last_key": LAST_KEY,
        "last": last,
        "available": reason is None,
        "unavailable_reason": reason,
        "fallback": fallback_status(),
    }
    print(json.dumps(payload, ensure_ascii=False, indent=2))
    return 0


async def _set(enabled: bool) -> int:
    controller = WakeController()
    await controller.set_enabled(enabled)
    print(json.dumps({"enabled": enabled}, ensure_ascii=False))
    return 0


def main(argv: list[str]) -> int:
    logging.basicConfig(
        level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s"
    )
    action = argv[1] if len(argv) > 1 else "status"
    if action == "status":
        return asyncio.run(_status())
    if action == "enable":
        return asyncio.run(_set(True))
    if action == "disable":
        return asyncio.run(_set(False))
    if action == "run":
        daemon, reason = build_default_daemon()
        if reason:
            print(json.dumps({"started": False, "reason": reason}, ensure_ascii=False))
            return 2
        print(json.dumps(
            {"started": True, "pid": __import__("os").getpid(), "fallback": fallback_status()},
            ensure_ascii=False,
        ))
        daemon.asyncio_run()
        return 0
    print(__doc__)
    return 1


if __name__ == "__main__":
    sys.exit(main(sys.argv))