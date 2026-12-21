"""崩溃上报单测：脱敏、本地 JSON 崩溃包、数量上限、可选远程上报、指标计数。"""

from __future__ import annotations

import json
from pathlib import Path

import httpx

from app.core import crash_report
from app.core.config import settings


def test_sanitize_text_redacts_credentials():
    raw = (
        "Authorization: Bearer abc.def.ghi password=topsecret "
        "token=abc123 sk-1234567890abcdef "
        "eyJhbGciOiJIUzI1NiJ9.eyJ1c2VyX2lkIjo1fQ.signature123"
    )
    cleaned = crash_report.sanitize_text(raw)
    assert "topsecret" not in cleaned
    assert "abc123" not in cleaned
    assert "sk-1234567890abcdef" not in cleaned
    assert "eyJhbGciOiJIUzI1NiJ9" not in cleaned
    assert "<redacted>" in cleaned


def test_sanitize_text_redacts_path_tokens_and_ticket():
    raw = (
        "/api/v1/public-workspace/MToxMjM6MTc5.abcDEF123/index.html "
        "/api/v1/public-sites/deadbeef0123456789abcdef01234567 "
        "ws://localhost:8000/ws/agent_status?ticket=tkt-123456"
    )
    cleaned = crash_report.sanitize_text(raw)
    assert "MToxMjM6MTc5.abcDEF123" not in cleaned
    assert "deadbeef0123456789abcdef01234567" not in cleaned
    assert "tkt-123456" not in cleaned
    assert "/api/v1/public-workspace/<redacted-token>/index.html" in cleaned
    assert "/api/v1/public-sites/<redacted-token>" in cleaned


def test_record_crash_writes_sanitized_json_and_prunes(monkeypatch, tmp_path: Path):
    monkeypatch.setattr(settings, "crash_report_dir", str(tmp_path))
    monkeypatch.setattr(settings, "crash_report_url", "")
    monkeypatch.setattr(settings, "crash_report_max_files", 2)

    report_ids = []
    for index in range(3):
        report = crash_report.record_crash(
            source="python-http",
            kind="unhandled_exception",
            message=f"boom {index} token=secret-{index}",
            stack="Traceback ... password=hunter2",
            context={
                "method": "POST",
                "path": "/api/v1/echo",
                "body": "should-not-be-recorded",
                "authorization": "Bearer x",
            },
            upload=False,
        )
        report_ids.append(report["report_id"])

    files = sorted(tmp_path.glob("python-*.json"))
    assert len(files) == 2
    payload = json.loads(files[0].read_text(encoding="utf-8"))
    assert payload["source"] == "python-http"
    assert "secret-" not in payload["message"]
    assert "hunter2" not in payload["stack"]
    assert "body" not in payload["context"]
    assert "authorization" not in payload["context"]
    assert payload["report_id"] in report_ids


def test_remote_upload_posts_when_configured(monkeypatch, tmp_path: Path):
    monkeypatch.setattr(settings, "crash_report_dir", str(tmp_path))
    monkeypatch.setattr(settings, "crash_report_url", "https://crash.example.test/ingest")
    from pydantic import SecretStr

    monkeypatch.setattr(settings, "crash_report_token", SecretStr("crash-token"))
    calls = []

    def _fake_post(url, json=None, headers=None, timeout=None):
        calls.append({"url": url, "json": json, "headers": headers, "timeout": timeout})
        return httpx.Response(200)

    monkeypatch.setattr(httpx, "post", _fake_post)
    report = crash_report.record_crash(
        source="python-http",
        kind="unhandled_exception",
        message="boom",
        stack="stack",
        upload=False,
    )
    assert crash_report._post_remote_sync(report) is True
    assert calls and calls[0]["url"] == "https://crash.example.test/ingest"
    assert calls[0]["headers"]["Authorization"] == "Bearer crash-token"
    assert "password" not in json.dumps(calls[0]["json"])


def test_crash_metric_registered():
    from app.core.metrics import render_metrics

    text = render_metrics().decode("utf-8")
    assert "verbot_python_crashes_total" in text or "verbot_python_crashes" in text
