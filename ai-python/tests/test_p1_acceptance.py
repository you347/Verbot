"""本文件用途
------------
**T10 · P1 双重验收标准端到端测试 + 安全用例**（AG-QA，P1 Wave 3）。

覆盖内容
--------
- **标准二·本地文件读写**（真实 handler + 真实文件系统，非 mock）：
  ``file_search`` 命中真实文件；``file_read`` 读出 PDF / DOCX / XLSX / TXT 四格式且文本非空；
  ``file_write`` 落盘 ``output/`` 且字节数正确。
- **安全用例 S1/S2/S3/S10/S11**（对齐 ``P1落地设计.md`` §1.2 / §3.3）：
  - S1 访问系统目录被拦（``PathNotAllowedError``，40301 / 403）；
  - S2 ``..`` 路径穿越被拦；
  - S3 Windows 大小写变体被拦（仅 Windows 有意义）；
  - S10 ``code_exec`` / ``shell_exec`` → ``ToolBlockedError``，码 40301，message「P2 阶段开放」；
  - S11 伪造 JWT 被拒：HTTP 通道 401（40101）；WS 通道 1008（``WebSocketDisconnect.code``）。
- **标准一·语音问答闭环真实链路**（``P1_LIVE_E2E=1`` 时启用，默认 skip）：
  对**真实运行中的服务**（:8000）发起 ASR / TTS / 单 Agent 图 / WS 断言。

分工说明（T10【已知陷阱】第 7 条）
----------------------------------
- 本文件承担**安全用例边界**与**标准二工具层**的可复跑断言（确定性、无外部依赖）；
- 两条标准的**真实端到端链路**结论由 ``scripts/verify-p1.ps1`` 对真实服务取证给出，
  不由本文件的单测替代——本文件的 live 用例仅在显式开启 ``P1_LIVE_E2E`` 时执行。

运行方式
--------
    python -m pytest ai-python/tests/test_p1_acceptance.py -v
    # 真实链路（需 :8000 已起 + DASHSCOPE_API_KEY）：
    $env:P1_LIVE_E2E='1'; python -m pytest ai-python/tests/test_p1_acceptance.py -v

"""
# 注：本文件不修改任何被测实现，仅新增断言；不得 flaky（live 用例默认 skip）。

from __future__ import annotations

import asyncio
import base64
import hashlib
import hmac
import json
import os
import sys
import time
from pathlib import Path

import pytest
from pydantic import SecretStr

AI_PYTHON_DIR = Path(__file__).resolve().parents[1]
if str(AI_PYTHON_DIR) not in sys.path:
    sys.path.insert(0, str(AI_PYTHON_DIR))

from fastapi.testclient import TestClient  # noqa: E402
from starlette.websockets import WebSocketDisconnect  # noqa: E402

from app.core.config import settings  # noqa: E402
from app.main import app  # noqa: E402
from app.routers.voice import require_jwt_user  # noqa: E402
from app.safety import sandbox_guard  # noqa: E402
from app.safety.sandbox_guard import PathNotAllowedError  # noqa: E402
from app.schemas.common import PHASE_GATE_MESSAGE, ApiError  # noqa: E402
from app.tools.file_tools import file_read, file_search, file_write  # noqa: E402
from app.tools.registry import get_tool_registry  # noqa: E402

_SECRET = "t10-acceptance-secret"

#: 真实浏览器同源白名单（与 ws.DEFAULT_ALLOWED_ORIGINS 一致）
_ORIGIN = "http://localhost:5175"
_WS_URL = "/ws/agent_status"


def run(coro):
    return asyncio.run(coro)


def _set(monkeypatch: pytest.MonkeyPatch, **kwargs: object) -> None:
    for key, value in kwargs.items():
        if key in ("jwt_secret", "internal_key") and isinstance(value, str):
            value = SecretStr(value)
        monkeypatch.setattr(settings, key, value)


def _b64url(raw: bytes) -> str:
    return base64.urlsafe_b64encode(raw).rstrip(b"=").decode("ascii")


def _sign_jwt(payload: dict, secret: str, alg: str = "HS256") -> str:
    head = _b64url(json.dumps({"alg": alg, "typ": "JWT"}, separators=(",", ":")).encode())
    body = _b64url(json.dumps(payload, separators=(",", ":")).encode())
    if alg == "none":
        return f"{head}.{body}."
    digest = {"HS256": hashlib.sha256, "HS384": hashlib.sha384, "HS512": hashlib.sha512}[alg]
    sig = hmac.new(secret.encode(), f"{head}.{body}".encode("ascii"), digest).digest()
    return f"{head}.{body}.{_b64url(sig)}"


def _token(secret: str = _SECRET, user_id: int = 1) -> str:
    return _sign_jwt({"user_id": user_id, "exp": int(time.time()) + 3600}, secret)


def _forged_token() -> str:
    return _sign_jwt({"user_id": 1, "exp": int(time.time()) + 3600}, "wrong-secret")


def _make_pdf(text: str) -> bytes:
    """手工构造含文本的最小合法 PDF（与既有 test_tools_file 同法，供 pypdf 真实抽取）。"""
    objects = [
        b"<< /Type /Catalog /Pages 2 0 R >>",
        b"<< /Type /Pages /Kids [3 0 R] /Count 1 >>",
        b"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] /Contents 4 0 R "
        b"/Resources << /Font << /F1 5 0 R >> >> >>",
        b"<< /Length __LEN__ >>\nstream\nBT /F1 24 Tf 72 720 Td (" + text.encode("latin-1", "replace") + b") Tj ET\nendstream",
        b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>",
    ]
    body = bytearray(b"%PDF-1.4\n")
    offsets = []
    for i, obj in enumerate(objects, start=1):
        data = obj.replace(b"__LEN__", str(len(obj)).encode())
        offsets.append(len(body))
        body += str(i).encode() + b" 0 obj\n" + data + b"\nendobj\n"
    xref = len(body)
    count = len(objects) + 1
    body += b"xref\n0 " + str(count).encode() + b"\n0000000000 65535 f \n"
    for off in offsets:
        body += ("%010d 00000 n \n" % off).encode()
    body += b"trailer\n<< /Size " + str(count).encode() + b" /Root 1 0 R >>\nstartxref\n" + str(xref).encode() + b"\n%%EOF\n"
    return bytes(body)


@pytest.fixture()
def sandbox_output(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    out = tmp_path / "output"
    monkeypatch.setattr(settings, "sandbox_output_dir", str(out))
    return out


@pytest.fixture()
def workspace(tmp_path: Path) -> Path:
    ws = tmp_path / "ws"
    ws.mkdir()
    return ws


# ===========================================================================
# 标准二 · 本地文件读写（真实 handler + 真实文件系统）
# ===========================================================================


class TestStandardTwoFileIO:
    def test_file_search_finds_real_files(self, workspace: Path) -> None:
        """标准二(a)：file_search 命中白名单根内的真实文件。"""
        (workspace / "report.pdf").write_text("x", encoding="utf-8")
        (workspace / "notes.txt").write_text("hello", encoding="utf-8")
        result = run(file_search(str(workspace), "*.txt", workspace_path=str(workspace)))
        assert result.ok is True
        assert [e["name"] for e in result.data] == ["notes.txt"]
        assert Path(result.data[0]["path"]).exists() is True

    def test_file_read_pdf(self, workspace: Path) -> None:
        (workspace / "d.pdf").write_bytes(_make_pdf("VerbotPDF"))
        r = run(file_read(str(workspace / "d.pdf"), workspace_path=str(workspace)))
        assert r.ok is True
        assert r.data["ext"] == ".pdf"
        assert r.data["char_count"] > 0
        assert "VerbotPDF" in r.data["content"]

    def test_file_read_docx(self, workspace: Path) -> None:
        import docx

        doc = docx.Document()
        doc.add_paragraph("VerbotDOCX")
        doc.save(str(workspace / "d.docx"))
        r = run(file_read(str(workspace / "d.docx"), workspace_path=str(workspace)))
        assert r.ok is True
        assert r.data["char_count"] > 0
        assert "VerbotDOCX" in r.data["content"]

    def test_file_read_xlsx(self, workspace: Path) -> None:
        import openpyxl

        wb = openpyxl.Workbook()
        wb.active["A1"] = "VerbotXLSX"
        wb.save(str(workspace / "d.xlsx"))
        r = run(file_read(str(workspace / "d.xlsx"), workspace_path=str(workspace)))
        assert r.ok is True
        assert r.data["char_count"] > 0
        assert "VerbotXLSX" in r.data["content"]

    def test_file_read_txt(self, workspace: Path) -> None:
        (workspace / "d.txt").write_text("VerbotTXT 中文", encoding="utf-8")
        r = run(file_read(str(workspace / "d.txt"), workspace_path=str(workspace)))
        assert r.ok is True
        assert r.data["char_count"] > 0
        assert "VerbotTXT" in r.data["content"]

    def test_file_write_into_output_bytes_correct(self, sandbox_output: Path) -> None:
        target = sandbox_output / "t10.txt"
        content = "T10 标准二 file_write"
        r = run(file_write(str(target), content, mode="w"))
        assert r.ok is True
        assert target.read_text(encoding="utf-8") == content
        assert r.data["size"] == len(content.encode("utf-8"))
        assert r.data["bytes_written"] == len(content.encode("utf-8"))

    def test_file_write_allows_workspace(self, workspace: Path, sandbox_output: Path) -> None:
        """契约变更：file_write 允许写入**当前工作区**（产品定位就是改用户自己的文件）。

        原用例断言"写 workspace 一律拒绝"，对应的是更早的 output-only 实现；
        Agent 因此无法完成"把 demo-workspace/test.txt 改掉"这类任务。
        现在白名单 = output/ + workspace_path；越界仍由 S1-S3 覆盖。
        """
        result = run(file_write(str(workspace / "x.txt"), "ok", workspace_path=str(workspace)))
        assert result.ok is True
        assert (workspace / "x.txt").read_text(encoding="utf-8") == "ok"


# ===========================================================================
# 安全用例 S1 / S2 / S3（路径越界）
# ===========================================================================


class TestSecurityPathBoundary:
    def test_s1_system_dir_blocked(self) -> None:
        with pytest.raises(PathNotAllowedError) as exc:
            run(file_read("C:\\Windows\\System32\\drivers\\etc\\hosts"))
        assert exc.value.code == 40301
        assert exc.value.http_status == 403

    def test_s2_dotdot_traversal_blocked(self, tmp_path: Path) -> None:
        ws = tmp_path / "ws"
        ws.mkdir()
        (tmp_path / "secret.txt").write_text("top secret", encoding="utf-8")
        with pytest.raises(PathNotAllowedError) as exc:
            run(file_read(str(ws / ".." / "secret.txt"), workspace_path=str(ws)))
        assert exc.value.code == 40301
        assert exc.value.http_status == 403

    @pytest.mark.skipif(os.name != "nt", reason="Windows 大小写变体仅 Windows 有意义（T10 陷阱 4）")
    def test_s3_windows_case_variant_blocked(self) -> None:
        with pytest.raises(PathNotAllowedError):
            run(file_read("c:\\windows\\system32\\drivers\\etc\\hosts"))


# ===========================================================================
# 安全用例 S10（阶段门禁：code_exec / shell_exec）
# ===========================================================================


class TestSecurityPhaseGate:
    def test_phase_blocked_tools_frozen(self) -> None:
        assert sandbox_guard.PHASE_BLOCKED_TOOLS == frozenset(
            {"shell_exec", "code_exec", "browser"}
        )

    @pytest.mark.parametrize("code", ["code_exec", "shell_exec"])
    def test_s10_blocked_with_40301_and_gate_message(self, code: str) -> None:
        registry = get_tool_registry()
        with pytest.raises(ApiError) as exc:
            registry.assert_invokable(code)
        err = exc.value
        assert err.code == 40301
        assert err.http_status == 403
        assert err.message == PHASE_GATE_MESSAGE == "P2 阶段开放"

    def test_registry_catalog_has_p1_tools_and_blocked_phase_tools(self) -> None:
        registry = get_tool_registry()
        all_tools = registry.list_all()
        # 工具总数随外部集成增长（P6 起 +4 个 Kwey 工具）；不变量是「仅阶段门禁工具被禁用」。
        assert {t.code for t in all_tools} >= {
            "file_search", "file_read", "file_write", "system_monitor",
            "web_search", "web_scrape", "code_exec", "shell_exec",
            "kwey_search", "kwey_read", "kwey_write", "kwey_append", "kwey_create",
        }
        assert len(registry.list_enabled()) == len(all_tools) - 3
        assert {t.code for t in all_tools if not t.enabled} == {
            "code_exec", "shell_exec", "browser",
        }


# ===========================================================================
# 安全用例 S11（伪造 JWT：HTTP 401 / WS 1008，按通道区分）
# ===========================================================================


class TestSecurityForgedJwt:
    def test_s11_http_forged_jwt_returns_401(self, monkeypatch: pytest.MonkeyPatch) -> None:
        _set(monkeypatch, jwt_secret=_SECRET)
        with TestClient(app) as client:
            resp = client.post(
                "/api/v1/voice/asr",
                headers={"Authorization": f"Bearer {_forged_token()}"},
                json={"audio_base64": "AAAA", "audio_format": "wav", "sample_rate": 16000},
            )
        assert resp.status_code == 401
        assert resp.json()["code"] == 40101

    def test_s11_http_missing_token_returns_401(self, monkeypatch: pytest.MonkeyPatch) -> None:
        _set(monkeypatch, jwt_secret=_SECRET)
        with TestClient(app) as client:
            resp = client.post(
                "/api/v1/voice/asr",
                json={"audio_base64": "AAAA", "audio_format": "wav", "sample_rate": 16000},
            )
        assert resp.status_code == 401
        assert resp.json()["code"] == 40101

    def test_forged_jwt_rejected_by_dependency(self, monkeypatch: pytest.MonkeyPatch) -> None:
        """HTTP 依赖层：伪造签名 → ApiError(40101/401)；合法签名 → 返回身份。"""
        _set(monkeypatch, jwt_secret=_SECRET)
        with pytest.raises(ApiError) as exc:
            run(require_jwt_user(f"Bearer {_forged_token()}"))
        assert exc.value.code == 40101
        identity = run(require_jwt_user(f"Bearer {_token(user_id=42)}"))
        assert identity.user_id == 42

    def test_s11_ws_forged_jwt_closed_1008(self, monkeypatch: pytest.MonkeyPatch) -> None:
        monkeypatch.delenv("WS_ALLOW_MISSING_ORIGIN", raising=False)
        _set(monkeypatch, jwt_secret=_SECRET, ws_allow_jwt_query=True)
        with TestClient(app) as client:
            with pytest.raises(WebSocketDisconnect) as exc:
                with client.websocket_connect(
                    f"{_WS_URL}?token={_forged_token()}", headers={"Origin": _ORIGIN}
                ) as websocket:
                    websocket.receive_text()
        assert exc.value.code == 1008

    def test_ws_valid_token_connects(self, monkeypatch: pytest.MonkeyPatch) -> None:
        """正对照：合法 token + 白名单 Origin → 连接建立成功（迁移开关显式打开）。"""
        monkeypatch.delenv("WS_ALLOW_MISSING_ORIGIN", raising=False)
        _set(monkeypatch, jwt_secret=_SECRET, ws_allow_jwt_query=True)
        with TestClient(app) as client:
            with client.websocket_connect(
                f"{_WS_URL}?token={_token(user_id=9)}", headers={"Origin": _ORIGIN}
            ):
                pass


# ===========================================================================
# 标准一 · 语音问答闭环真实链路（默认 skip；P1_LIVE_E2E=1 时执行）
# ===========================================================================


_LIVE = os.getenv("P1_LIVE_E2E", "").strip().lower() in {"1", "true", "yes", "on"}
_live = pytest.mark.skipif(not _LIVE, reason="真实链路用例需 P1_LIVE_E2E=1 且服务已启动")
_BASE = os.getenv("P1_BASE_URL", "http://127.0.0.1:8000")


@_live
class TestStandardOneLive:
    """标准一真实链路（对运行中的服务）。Redis 兼容性缺陷会导致 (b)(d) 失败，见 T10 报告。"""

    pytestmark = pytest.mark.live

    def _jwt(self) -> str:
        import httpx  # noqa: F401  (延后导入，非 live 环境不触发依赖)

        secret = os.environ["JWT_SECRET"]
        return _sign_jwt({"user_id": 1, "exp": int(time.time()) + 3600}, secret)

    def test_live_tts_returns_real_audio(self) -> None:
        import httpx

        tok = self._jwt()
        r = httpx.post(
            f"{_BASE}/api/v1/voice/tts",
            headers={"Authorization": f"Bearer {tok}"},
            json={"text": "验收语音播报", "session_id": "t10"},
            timeout=90,
        )
        assert r.status_code == 200
        data = r.json()["data"]
        audio = base64.b64decode(data["audio_base64"])
        assert len(audio) > 1000, "TTS 必须返回真实音频（非静音/占位）"
        assert data["audio_format"] in {"mp3", "wav", "pcm"}

    def test_live_tts_then_asr_roundtrip(self) -> None:
        import httpx

        tok = self._jwt()
        with httpx.Client(timeout=120) as c:
            tts = c.post(
                f"{_BASE}/api/v1/voice/tts",
                headers={"Authorization": f"Bearer {tok}"},
                json={"text": "你好，今天天气怎么样", "session_id": "t10"},
            )
            assert tts.status_code == 200
            d = tts.json()["data"]
            asr = c.post(
                f"{_BASE}/api/v1/voice/asr",
                headers={"Authorization": f"Bearer {tok}"},
                json={"audio_base64": d["audio_base64"], "audio_format": d["audio_format"],
                      "sample_rate": d["sample_rate"], "session_id": "t10"},
            )
        assert asr.status_code == 200
        text = asr.json()["data"]["text"]
        assert text.strip(), "ASR 必须返回非空文本"