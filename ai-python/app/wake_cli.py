"""全局语音唤醒的启停入口（2026-10-28）。

用法（在 ai-python 目录下）：

    python -m app.wake_cli status     # 看开关、守护状态与可用性
    python -m app.wake_cli enable     # 开启常听（不清屏、不启动进程）
    python -m app.wake_cli disable    # 关闭常听
    python -m app.wake_cli run        # 前台跑守护（Ctrl+C 退出）
    python -m app.wake_cli run --state-file .run/wake.state.json

设计：开关存在 Redis（``verbot:wake:enabled``），``run`` 每 2 秒同步一次，
所以「另开一个终端 disable」就能让前台守护自己停下——不需要杀进程。

两层状态别混：
  - ``enabled``：Redis 开关，决定守护**该不该**听（默认 0，即默认不监听）；
  - ``state``：守护**实际**在干什么（监听中 / 已停止 / 麦克风被占用 / 异常），
    由 ``run`` 落盘到状态文件，``status`` 读它。开关开着但进程没跑时要能看出来。
"""

from __future__ import annotations

import asyncio
import json
import logging
import os
import sys
from pathlib import Path
from typing import Any, Optional

from app.services.wake import (
    ENABLED_KEY,
    LAST_KEY,
    WakeConfig,
    WakeController,
    build_default_daemon,
    fallback_status,
)

#: 默认状态文件：仓库根的 ``.run/wake.state.json``（与守护脚本的 pid 目录一致）
DEFAULT_STATE_FILE = Path(__file__).resolve().parents[2] / ".run" / "wake.state.json"


def _take_option(argv: list[str], name: str) -> Optional[str]:
    """从 argv 里取走 ``--name value`` / ``--name=value``，其余参数顺序不变。"""
    for index, item in enumerate(argv):
        if item == name:
            if index + 1 < len(argv):
                value = argv[index + 1]
                del argv[index : index + 2]
                return value
            del argv[index]
            return None
        if item.startswith(f"{name}="):
            value = item.split("=", 1)[1]
            del argv[index]
            return value
    return None


def _read_state(state_file: Path) -> Optional[dict[str, Any]]:
    try:
        raw = json.loads(state_file.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    return raw if isinstance(raw, dict) else None


def _pid_alive(pid: int) -> bool:
    """进程还在不在。

    不能用 ``os.kill(pid, 0)``：Windows 上它走 ``TerminateProcess``，会把进程真杀掉。
    """
    if pid <= 0:
        return False
    if os.name == "nt":
        import ctypes

        kernel32 = ctypes.windll.kernel32
        handle = kernel32.OpenProcess(0x1000, False, pid)
        if not handle:
            return False
        try:
            exit_code = ctypes.c_ulong()
            if not kernel32.GetExitCodeProcess(handle, ctypes.byref(exit_code)):
                return False
            return exit_code.value == 259  # STILL_ACTIVE
        finally:
            kernel32.CloseHandle(handle)
    try:
        os.kill(pid, 0)
    except OSError:
        return False
    return True


def _daemon_state(enabled: bool, raw: Optional[dict[str, Any]]) -> dict[str, str]:
    """把「Redis 开关 + 状态文件」翻译成 status 的三态。

    ``state`` 取值固定为 listening / stopped / busy / error，脚本与文档都按它判断。
    """
    if raw is None:
        label = (
            "已停止（开关开着，但守护进程未运行）"
            if enabled
            else "已停止（开关关闭，默认不监听）"
        )
        return {"state": "stopped", "label": label, "error": ""}

    state = str(raw.get("state") or "unknown")
    error = str(raw.get("error") or "")
    pid = raw.get("pid")

    if state == "listening":
        if not _pid_alive(pid if isinstance(pid, int) else 0):
            return {"state": "stopped", "label": "已停止（状态文件残留，进程已退出）", "error": ""}
        label = "监听中" if enabled else "监听中（开关已关，守护 2 秒内自动退出）"
        return {"state": "listening", "label": label, "error": ""}
    if state == "busy":
        return {"state": "busy", "label": f"麦克风被占用：{error or '未知原因'}", "error": error}
    if state == "error":
        return {"state": "error", "label": f"异常：{error or '未知原因'}", "error": error}
    return {"state": "stopped", "label": "已停止", "error": error}


def _config_echo() -> dict[str, Any]:
    """把可调参数回显出来：最小触发间隔 / 连续命中确认 / 静音阈值。"""
    config = WakeConfig.from_env()
    return {
        "cooldown_s": config.cooldown_s,
        "confirm_hits": config.confirm_hits,
        "utterance_silence_s": config.utterance_silence_s,
        "utterance_max_s": config.utterance_max_s,
        "ack_delay_s": config.ack_delay_s,
        "reply_text": config.reply_text,
        "wake_mode": config.wake_mode,
        "require_vad": config.require_vad,
        "local_model": config.local_model,
        "preroll_ms": config.preroll_ms,
        "postroll_ms": config.postroll_ms,
        "ui_claim_timeout_s": config.ui_claim_timeout_s,
        "env": {
            "VERBOT_WAKE_COOLDOWN": os.getenv("VERBOT_WAKE_COOLDOWN", ""),
            "VERBOT_WAKE_CONFIRM": os.getenv("VERBOT_WAKE_CONFIRM", ""),
            "VERBOT_WAKE_SILENCE": os.getenv("VERBOT_WAKE_SILENCE", ""),
            "VERBOT_WAKE_MAX_UTTERANCE": os.getenv("VERBOT_WAKE_MAX_UTTERANCE", ""),
            "VERBOT_WAKE_ACK_DELAY": os.getenv("VERBOT_WAKE_ACK_DELAY", ""),
            "VERBOT_WAKE_REPLY": os.getenv("VERBOT_WAKE_REPLY", ""),
            "VERBOT_WAKE_MODE": os.getenv("VERBOT_WAKE_MODE", ""),
            "VERBOT_WAKE_REQUIRE_VAD": os.getenv("VERBOT_WAKE_REQUIRE_VAD", ""),
            "VERBOT_WAKE_LOCAL_MODEL": os.getenv("VERBOT_WAKE_LOCAL_MODEL", ""),
        },
    }


def _effective_fallback(
    raw: Optional[dict[str, Any]], live_state: str, own: dict[str, Any]
) -> dict[str, Any]:
    """守护活着时以守护自报的兜底配置为准。

    兜底三要件是 ``start`` 时注入子进程环境的，另开一个 shell 跑 ``status``
    看不到它们；用守护写在状态文件里的快照，才不会把 enabled 误报成 false。
    """
    if raw and live_state != "stopped":
        snapshot = raw.get("fallback")
        if isinstance(snapshot, dict):
            return snapshot
    return own


async def _status(state_file: Path) -> int:
    controller = WakeController()
    enabled = await controller.is_enabled()
    last = await controller.last_utterance()
    _, reason = build_default_daemon()
    raw = _read_state(state_file)
    live = _daemon_state(enabled, raw)
    payload: dict[str, Any] = {
        "enabled": enabled,
        "state": live["state"],
        "state_label": live["label"],
        "state_error": live["error"],
        "state_file": str(state_file),
        "redis_key": ENABLED_KEY,
        "last_key": LAST_KEY,
        "last": last,
        "available": reason is None,
        "unavailable_reason": reason,
        "config": _config_echo(),
        "fallback": _effective_fallback(raw, live["state"], fallback_status()),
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
    args = list(argv[1:])
    state_file = Path(
        _take_option(args, "--state-file")
        or os.getenv("VERBOT_WAKE_STATE_FILE")
        or str(DEFAULT_STATE_FILE)
    )
    action = args[0] if args else "status"
    if action == "status":
        return asyncio.run(_status(state_file))
    if action == "enable":
        return asyncio.run(_set(True))
    if action == "disable":
        return asyncio.run(_set(False))
    if action == "run":
        daemon, reason = build_default_daemon()
        if reason:
            print(
                json.dumps(
                    {"started": False, "reason": reason, "state_file": str(state_file)},
                    ensure_ascii=False,
                )
            )
            return 2
        daemon.state_file = str(state_file)
        print(
            json.dumps(
                {
                    "started": True,
                    "pid": os.getpid(),
                    "state_file": str(state_file),
                    "config": _config_echo(),
                    "fallback": fallback_status(),
                },
                ensure_ascii=False,
            )
        )
        daemon.asyncio_run()
        return 0
    print(__doc__)
    return 1


if __name__ == "__main__":
    sys.exit(main(sys.argv))
