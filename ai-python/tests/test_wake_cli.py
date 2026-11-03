"""``wake_cli`` 的纯函数测试：参数解析 + status 三态映射。

不连 Redis、不开麦克风：``status`` 的网络部分在 ``test_wake_endpoint.py`` 里用假件
覆盖，这里只钉住「开关 + 状态文件 → listening / stopped / busy / error」的判定，
这是运维排查时唯一能看的东西，错一次就会把人带沟里。
"""

from __future__ import annotations

import os

from app.wake_cli import (
    _config_echo,
    _daemon_state,
    _effective_fallback,
    _read_state,
    _take_option,
)


def test_take_option_supports_space_and_equals_forms() -> None:
    args = ["run", "--state-file", "a.json"]
    assert _take_option(args, "--state-file") == "a.json"
    assert args == ["run"]

    args = ["status", "--state-file=b.json"]
    assert _take_option(args, "--state-file") == "b.json"
    assert args == ["status"]


def test_take_option_returns_none_when_missing() -> None:
    args = ["status"]
    assert _take_option(args, "--state-file") is None
    assert args == ["status"]


def test_read_state_tolerates_missing_and_broken_file(tmp_path) -> None:
    assert _read_state(tmp_path / "nope.json") is None
    broken = tmp_path / "broken.json"
    broken.write_text("{not json", encoding="utf-8")
    assert _read_state(broken) is None


def test_status_stopped_when_switch_off() -> None:
    live = _daemon_state(False, None)
    assert live["state"] == "stopped"
    assert "默认不监听" in live["label"]


def test_status_stopped_when_switch_on_but_no_daemon() -> None:
    """开关开着、进程没跑：必须能看出来，不能显示「监听中」。"""
    live = _daemon_state(True, None)
    assert live["state"] == "stopped"
    assert "守护进程未运行" in live["label"]


def test_status_listening_when_pid_alive() -> None:
    live = _daemon_state(True, {"state": "listening", "pid": os.getpid()})
    assert live["state"] == "listening"
    assert live["label"] == "监听中"


def test_status_stopped_when_state_file_is_stale() -> None:
    """进程崩了会留下 listening 的旧状态文件，按 pid 存活判成已停止。"""
    live = _daemon_state(True, {"state": "listening", "pid": 0})
    assert live["state"] == "stopped"
    assert "残留" in live["label"]


def test_status_busy_keeps_reason() -> None:
    live = _daemon_state(True, {"state": "busy", "pid": os.getpid(), "error": "device busy"})
    assert live["state"] == "busy"
    assert "麦克风被占用" in live["label"]
    assert "device busy" in live["label"]


def test_status_error_keeps_reason() -> None:
    live = _daemon_state(True, {"state": "error", "error": "sounddevice 不可用"})
    assert live["state"] == "error"
    assert "sounddevice 不可用" in live["label"]


def test_effective_fallback_prefers_daemon_snapshot() -> None:
    """守护活着时用守护自报的兜底快照：另开 shell 跑 status 也看不到注入的环境变量。"""
    snapshot = {"enabled": True, "endpoint": "http://127.0.0.1:8082/api/v1/internal/wake/execute"}
    own = {"enabled": False, "endpoint": None, "reason": "缺少 VERBOT_WAKE_FALLBACK_URL"}
    raw = {"state": "listening", "pid": os.getpid(), "fallback": snapshot}
    assert _effective_fallback(raw, "listening", own) == snapshot


def test_effective_fallback_falls_back_to_own_when_stopped() -> None:
    """进程已停（状态文件残留）时不能用旧快照，否则会误报兜底仍然可用。"""
    raw = {"state": "listening", "pid": 0, "fallback": {"enabled": True}}
    own = {"enabled": False, "endpoint": None, "reason": "缺少 VERBOT_WAKE_USER_ID"}
    assert _effective_fallback(raw, "stopped", own) == own
    assert _effective_fallback(None, "stopped", own) == own


def test_config_echo_reflects_env_overrides(monkeypatch) -> None:
    monkeypatch.setenv("VERBOT_WAKE_COOLDOWN", "2.5")
    monkeypatch.setenv("VERBOT_WAKE_CONFIRM", "3")
    monkeypatch.setenv("VERBOT_WAKE_SILENCE", "0.6")

    echo = _config_echo()

    assert echo["cooldown_s"] == 2.5
    assert echo["confirm_hits"] == 3
    assert echo["utterance_silence_s"] == 0.6
    assert echo["env"]["VERBOT_WAKE_CONFIRM"] == "3"