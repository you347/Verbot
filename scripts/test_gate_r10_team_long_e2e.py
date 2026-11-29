"""gate_r10_team_long_e2e 的离线回归；不启动 Docker/Java/Python/真实 Redis。"""

from __future__ import annotations

import base64
import importlib.util
import json
import sqlite3
import sys
from pathlib import Path
from types import SimpleNamespace

import httpx
import pytest
from cryptography.hazmat.primitives.ciphers.aead import AESGCM

SCRIPTS = Path(__file__).resolve().parent
SPEC = importlib.util.spec_from_file_location("gate_r10_team_long_e2e", SCRIPTS / "gate_r10_team_long_e2e.py")
assert SPEC and SPEC.loader
gate = importlib.util.module_from_spec(SPEC)
sys.modules[SPEC.name] = gate
SPEC.loader.exec_module(gate)


def test_team_plan_is_two_same_agent_serial_members() -> None:
    plan = gate.build_team_plan(77, "MARK")
    assert plan["version"] == "team_plan_v1"
    assert [item["key"] for item in plan["members"]] == ["slow", "fast"]
    assert {item["agent_id"] for item in plan["members"]} == {77}
    assert plan["members"][0]["depends_on"] == []
    assert plan["members"][1]["depends_on"] == ["slow"]
    assert all(item["isolation"] == "shared" for item in plan["members"])
    assert all(item["tool_allowlist"] == ["file_read"] for item in plan["members"])


def test_fresh_schema_copies_only_consolidated_schema_and_seed(tmp_path: Path) -> None:
    init = tmp_path / "init"
    assert gate.copy_fresh_schema(init) == ["01-schema.sql", "02-seed.sql"]
    assert sorted(path.name for path in init.iterdir()) == ["01-schema.sql", "02-seed.sql"]
    assert (init / "01-schema.sql").read_bytes() == (gate.DATABASE_DIR / "schema.sql").read_bytes()
    assert not any("rollback" in path.name for path in init.iterdir())


def test_child_env_does_not_inherit_proxy_or_secret(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("HTTP_PROXY", "http://proxy.invalid")
    monkeypatch.setenv("DASHSCOPE_API_KEY", "must-not-leak")
    monkeypatch.setenv("PATH", "safe-path")
    env = gate.safe_child_env({"AG_TEAM_ENABLED": "true", "MYSQL_PASSWORD": "temporary"})
    assert env["PATH"] == "safe-path"
    assert env["AG_TEAM_ENABLED"] == "true"
    assert env["MYSQL_PASSWORD"] == "temporary"
    assert "HTTP_PROXY" not in env
    assert "DASHSCOPE_API_KEY" not in env
    assert env["NO_PROXY"] == "127.0.0.1,localhost"


def test_redaction_covers_all_temporary_secrets() -> None:
    text = "mysql=mysql-secret redis=redis-secret token=jwt-secret"
    assert gate.redact(text, ["mysql-secret", "redis-secret", "jwt-secret"]) == (
        "mysql=<redacted> redis=<redacted> token=<redacted>"
    )


def test_build_java_resolves_windows_maven_cmd(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    pom = tmp_path / "pom.xml"
    pom.write_text("<project/>", encoding="utf-8")
    target = tmp_path / "target"
    target.mkdir()
    jar = target / "verbot-backend-test.jar"
    jar.write_bytes(b"jar")
    captured: list[list[str]] = []

    def fake_run(command, **_kwargs):
        captured.append(list(command))
        return SimpleNamespace(returncode=0, stdout="", stderr="")

    monkeypatch.setattr(gate, "JAVA_POM", pom)
    monkeypatch.setattr(gate.shutil, "which", lambda _name: r"D:\apache-maven\bin\mvn.CMD")
    monkeypatch.setattr(gate, "run_command", fake_run)
    assert gate.build_java(tmp_path / "build.log") == jar
    assert captured[0][0] == r"D:\apache-maven\bin\mvn.CMD"


def test_mysql_connection_uses_real_dict_cursor(monkeypatch: pytest.MonkeyPatch) -> None:
    captured: dict[str, object] = {}
    connection = object()

    def fake_connect(**kwargs):
        captured.update(kwargs)
        return connection

    monkeypatch.setattr(gate.pymysql, "connect", fake_connect)
    assert gate.mysql_connection(43210, "temporary") is connection
    assert captured["cursorclass"] is gate.pymysql.cursors.DictCursor
    assert captured["host"] == "127.0.0.1"
    assert captured["port"] == 43210


def test_api_key_ciphertext_matches_java_aes_gcm_layout() -> None:
    key = b"k" * 32
    plaintext = "dummy-r10-key"
    encoded = gate.encrypt_api_key(plaintext, key)
    raw = base64.b64decode(encoded)
    assert len(raw) > 12 + 16
    assert AESGCM(key).decrypt(raw[:12], raw[12:], None).decode() == plaintext


def test_controlled_llm_intent_and_three_slow_turns(tmp_path: Path) -> None:
    stub = gate.ControlledLLM(tmp_path, slow_turn_seconds=0)
    intent_tools = [{"type": "function", "function": {"name": "_IntentLLMOutput"}}]
    message, marker, phase, delay = stub.response_for(
        [{"role": "user", "content": "R10LONGSLOW task"}], intent_tools,
    )
    assert marker == "intent" and phase == 0 and delay == 0
    assert message["tool_calls"][0]["function"]["name"] == "_IntentLLMOutput"
    assert json.loads(message["tool_calls"][0]["function"]["arguments"])["command_mode"] == "goal"

    tools = [{"type": "function", "function": {"name": "file_read"}}]
    messages = [{"role": "user", "content": "R10LONGSLOW task"}]
    for expected_phase in (0, 1):
        message, marker, phase, delay = stub.response_for(messages, tools)
        assert (marker, phase, delay) == ("slow", expected_phase, 0)
        assert message["tool_calls"][0]["function"]["name"] == "file_read"
        messages.append({"role": "tool", "content": "fixture"})
    message, marker, phase, delay = stub.response_for(messages, tools)
    assert (marker, phase, delay, message["content"]) == ("slow", 2, 0, "R10_SLOW_OK")


def test_controlled_llm_fast_member_never_calls_tools(tmp_path: Path) -> None:
    stub = gate.ControlledLLM(tmp_path, slow_turn_seconds=42)
    tools = [{"type": "function", "function": {"name": "file_read"}}]
    message, marker, phase, delay = stub.response_for(
        [{"role": "user", "content": "R10LONGFAST task"}], tools,
    )
    assert (marker, phase, delay, message["content"]) == ("fast", 0, 0, "R10_FAST_OK")
    assert "tool_calls" not in message


def test_stub_http_records_start_end_without_leaking_request(tmp_path: Path) -> None:
    stub = gate.ControlledLLM(tmp_path, slow_turn_seconds=0)
    server, thread = stub.start()
    try:
        with httpx.Client(trust_env=False, timeout=5) as client:
            response = client.post(
                f"http://127.0.0.1:{server.server_address[1]}/v1/chat/completions",
                json={"model": "r10-stub", "messages": [{"role": "user", "content": "R10LONGFAST"}]},
            )
        assert response.status_code == 200
        assert response.json()["choices"][0]["message"]["content"] == "R10_FAST_OK"
        events = stub.marker_events("fast")
        assert [event["event"] for event in events] == ["start", "end"]
        assert events[0]["at"] <= events[1]["at"]
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=5)


def test_checkpoint_counts_include_worker_thread(tmp_path: Path) -> None:
    path = tmp_path / "checkpoints.sqlite"
    with sqlite3.connect(path) as connection:
        connection.execute("CREATE TABLE checkpoints (thread_id TEXT)")
        connection.executemany(
            "INSERT INTO checkpoints(thread_id) VALUES (?)",
            [("task:11",), ("task:11",), ("task:11:worker",), ("task:12",)],
        )
    assert gate.checkpoint_counts(path, [11, 12]) == {"11": 3, "12": 1}


def test_docker_run_uses_ephemeral_loopback_port(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    captured: list[list[str]] = []

    def fake_run(command, **_kwargs):
        captured.append(list(command))
        return SimpleNamespace(returncode=0, stdout="container-id\n", stderr="")

    monkeypatch.setattr(gate, "run_command", fake_run)
    env_file = tmp_path / "service.env"
    env_file.write_text("SECRET=temporary\n", encoding="utf-8")
    assert gate.docker_run("unique-name", "mysql:8.0", env_file, str(tmp_path)) == "container-id"
    command = captured[0]
    assert "127.0.0.1::3306" in command
    assert not any("3307" in part for part in command)
    assert "--env-file" in command


def test_docker_failure_omits_stderr_that_may_contain_env_secret(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path,
) -> None:
    secret_name = "REDIS_" + "PASSWORD"
    secret_value = "super-" + "secret"
    monkeypatch.setattr(
        gate, "run_command",
        lambda *_args, **_kwargs: SimpleNamespace(
            returncode=1, stdout="", stderr=f"{secret_name}={secret_value}",
        ),
    )
    env_file = tmp_path / "service.env"
    env_file.write_text(f"{secret_name}={secret_value}\n", encoding="utf-8")
    with pytest.raises(gate.GateError) as info:
        gate.docker_run("unique-name", "redis/redis-stack:latest", env_file)
    assert secret_value not in str(info.value)
    assert "stderr" in str(info.value)


def test_default_args_are_real_120s_and_default_run_watchdog() -> None:
    args = gate.parse_args([])
    assert args.slow_turn_seconds * 3 == 126
    assert args.run_watchdog_stale_seconds == 90
    assert args.status_ttl_seconds == 35


@pytest.mark.parametrize(
    "arguments",
    [
        ["--slow-turn-seconds", "20"],
        ["--status-ttl-seconds", "20"],
        ["--run-watchdog-stale-seconds", "30"],
        ["--timeout-seconds", "60"],
    ],
)
def test_args_reject_modes_that_cannot_prove_real_long_run(arguments: list[str]) -> None:
    with pytest.raises(SystemExit):
        gate.parse_args(arguments)


def test_check_log_summary_counts_failures(capsys: pytest.CaptureFixture[str]) -> None:
    report = gate.CheckLog()
    report.check("pass", True, "ok")
    report.check("fail", False, "missing")
    report.summary(12.3)
    assert report.failed == ["fail"]
    output = capsys.readouterr().out
    assert "[PASS] pass ok" in output
    assert "[FAIL] fail missing" in output
    assert "RESULT PASS=1 FAIL=1 DURATION=12.3s" in output
