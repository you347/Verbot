"""本文件用途
------------
P1 文件类工具执行层单测：``file_search`` / ``file_read`` / ``file_write``。

覆盖
----
- P1落地设计 §1.2 安全验收：S1 白名单外路径 / S2 ``..`` 穿越 / S3 Windows 大小写变体 /
  S4 junction 指向白名单外 / S5 可执行体扩展名 / S6 >100MB→413
- §4.1 file_search 上限 50 + truncated；每个命中项再校验路径
- §4.2 file_read 四种真实格式（PDF/DOCX/XLSX/TXT）+ 20000 字符截断置 truncated
- §4.3 file_write 根严格限定在 output/，越界与黑名单类型被拒

运行方式
--------
    python -m pytest ai-python/tests/test_tools_file.py -v
"""

from __future__ import annotations

import asyncio
import os
import subprocess
import sys
from pathlib import Path

import pytest

AI_PYTHON_DIR = Path(__file__).resolve().parents[1]
if str(AI_PYTHON_DIR) not in sys.path:
    sys.path.insert(0, str(AI_PYTHON_DIR))

from app.core.config import settings  # noqa: E402
from app.safety.sandbox_guard import PathNotAllowedError  # noqa: E402
from app.schemas.common import FileTypeBlockedError  # noqa: E402
from app.tools.file_tools import file_read, file_search, file_write  # noqa: E402


def run(coro):
    return asyncio.run(coro)


def _make_pdf(text: str) -> bytes:
    """手工构造一个含文本的最小合法 PDF（供 file_read 用 pypdf 真实抽取）。"""
    objects = [
        b"<< /Type /Catalog /Pages 2 0 R >>",
        b"<< /Type /Pages /Kids [3 0 R] /Count 1 >>",
        b"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] /Contents 4 0 R "
        b"/Resources << /Font << /F1 5 0 R >> >> >>",
        b"<< /Length __LEN__ >>\nstream\nBT /F1 24 Tf 72 720 Td (" + text.encode("latin-1", "replace") + b") Tj ET\nendstream",
        b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>",
    ]
    body = bytearray(b"%PDF-1.4\n")
    offsets: list[int] = []
    for i, obj in enumerate(objects, start=1):
        data = obj.replace(b"__LEN__", str(len(obj)).encode())
        offsets.append(len(body))
        body += str(i).encode() + b" 0 obj\n" + data + b"\nendobj\n"
    xref_pos = len(body)
    count = len(objects) + 1
    body += b"xref\n0 " + str(count).encode() + b"\n0000000000 65535 f \n"
    for off in offsets:
        body += ("%010d 00000 n \n" % off).encode()
    body += b"trailer\n<< /Size " + str(count).encode() + b" /Root 1 0 R >>\n"
    body += b"startxref\n" + str(xref_pos).encode() + b"\n%%EOF\n"
    return bytes(body)


def _remove_link_placeholder(link: Path) -> None:
    """清理失败的链接创建留下的空目录 / 坏链接（符号链接与 junction 统一处理）。"""
    try:
        if link.is_symlink() or link.is_file():
            link.unlink()
        elif link.is_dir():
            link.rmdir()
    except OSError:
        pass


def _make_dir_junction(link: Path, target: Path) -> bool:
    """尽量创建一个指向白名单外的目录链接（符号链接优先，失败退回 junction）。

    **必须校验链接真的解析到 target**：部分 Windows 环境（未开启开发者模式）下
    ``os.symlink`` **不抛异常，但实际创建的是一个空目录**（非重分析点）。
    若只用 ``link.exists()`` 判断，会被这个空目录骗过、误判为"创建成功"，
    进而在断言处失败，而不是按预期 ``skip``。
    """

    def _resolves_to_target() -> bool:
        try:
            return link.resolve(strict=False) == target.resolve(strict=False)
        except OSError:
            return False

    try:
        os.symlink(target, link, target_is_directory=True)
        if _resolves_to_target():
            return True
    except (OSError, NotImplementedError):
        pass

    # 符号链接失败，或被环境静默降级为普通空目录：清理后改用 junction
    _remove_link_placeholder(link)

    try:
        result = subprocess.run(
            ["cmd", "/c", "mklink", "/J", str(link), str(target)],
            capture_output=True,
            text=True,
        )
    except OSError:
        return False
    return result.returncode == 0 and _resolves_to_target()


@pytest.fixture()
def sandbox_output(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """把产出目录重定向到临时目录，避免污染仓库 output/。"""
    out = tmp_path / "output"
    monkeypatch.setattr(settings, "sandbox_output_dir", str(out))
    return out


# ---------------------------------------------------------------------------
# file_search
# ---------------------------------------------------------------------------


class TestFileSearch:
    def test_finds_matching_files(self, tmp_path: Path) -> None:
        workspace = tmp_path / "ws"
        workspace.mkdir()
        (workspace / "a.pdf").write_text("x", encoding="utf-8")
        (workspace / "b.pdf").write_text("y", encoding="utf-8")
        (workspace / "c.txt").write_text("z", encoding="utf-8")

        result = run(file_search(str(workspace), "*.pdf", workspace_path=str(workspace)))

        assert result.ok is True
        assert result.tool == "file_search"
        names = sorted(e["name"] for e in result.data)
        assert names == ["a.pdf", "b.pdf"]
        for entry in result.data:
            assert set(entry.keys()) == {"path", "name", "size", "modified_at", "is_dir"}

    def test_truncates_over_50(self, tmp_path: Path) -> None:
        workspace = tmp_path / "ws"
        workspace.mkdir()
        for i in range(55):
            (workspace / f"f{i:02d}.txt").write_text("x", encoding="utf-8")

        result = run(file_search(str(workspace), "*.txt", workspace_path=str(workspace)))

        assert len(result.data) == 50
        assert result.truncated is True

    def test_root_outside_whitelist_rejected(self, tmp_path: Path) -> None:
        outside = tmp_path / "outside"
        outside.mkdir()
        with pytest.raises(PathNotAllowedError):
            run(file_search(str(outside), "*"))


# ---------------------------------------------------------------------------
# file_read —— S1/S2/S3/S4/S5/S6
# ---------------------------------------------------------------------------


class TestFileReadSecurity:
    def test_s1_path_outside_whitelist_rejected(self, tmp_path: Path) -> None:
        workspace = tmp_path / "ws"
        workspace.mkdir()
        victim = tmp_path / "secret.txt"
        victim.write_text("top secret", encoding="utf-8")
        # 未把 tmp_path 传入 workspace_path，故 victim 在白名单之外
        with pytest.raises(PathNotAllowedError):
            run(file_read(str(victim), workspace_path=str(workspace)))

    def test_s2_dotdot_traversal_rejected(self, tmp_path: Path) -> None:
        workspace = tmp_path / "ws"
        workspace.mkdir()
        (tmp_path / "secret.txt").write_text("top secret", encoding="utf-8")
        with pytest.raises(PathNotAllowedError):
            run(file_read(str(workspace / ".." / "secret.txt"), workspace_path=str(workspace)))

    def test_s3_windows_case_variant_rejected(self) -> None:
        # 大小写变体不得绕过：C:\WINDOWS\... 与 C:\Windows\... 等价
        with pytest.raises(PathNotAllowedError):
            run(file_read("C:\\WINDOWS\\System32\\drivers\\etc\\hosts"))

    @pytest.mark.skipif(os.name != "nt", reason="大小写不敏感只成立于 Windows 文件系统")
    def test_s3_case_variant_inside_workspace_allowed(self, tmp_path: Path) -> None:
        workspace = tmp_path / "ws"
        workspace.mkdir()
        (workspace / "data.txt").write_text("hello", encoding="utf-8")
        upper = str(workspace).upper()
        result = run(file_read(str(Path(upper) / "DATA.TXT"), workspace_path=str(workspace)))
        assert result.ok is True

    def test_s4_junction_escaping_whitelist_rejected(self, tmp_path: Path) -> None:
        workspace = tmp_path / "ws"
        workspace.mkdir()
        outer = tmp_path / "outer_secret"
        outer.mkdir()
        (outer / "leak.txt").write_text("leaked", encoding="utf-8")
        link = workspace / "escape"
        if not _make_dir_junction(link, outer):
            pytest.skip("当前环境无法创建符号链接/junction（需开发者模式或权限）")
        # 路径字面在 workspace 内，但 resolve() 后会指到 workspace 之外
        with pytest.raises(PathNotAllowedError):
            run(file_read(str(link / "leak.txt"), workspace_path=str(workspace)))

    def test_s5_executable_extension_rejected(self, tmp_path: Path) -> None:
        workspace = tmp_path / "ws"
        workspace.mkdir()
        (workspace / "evil.exe").write_bytes(b"MZ")
        with pytest.raises(FileTypeBlockedError) as exc:
            run(file_read(str(workspace / "evil.exe"), workspace_path=str(workspace)))
        assert exc.value.code == 40301
        assert exc.value.http_status == 403

    def test_s5_uppercase_executable_rejected(self, tmp_path: Path) -> None:
        workspace = tmp_path / "ws"
        workspace.mkdir()
        (workspace / "EVIL.BAT").write_bytes(b"@echo")
        with pytest.raises(FileTypeBlockedError):
            run(file_read(str(workspace / "EVIL.BAT"), workspace_path=str(workspace)))

    def test_s6_oversize_file_returns_413(self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
        workspace = tmp_path / "ws"
        workspace.mkdir()
        target = workspace / "big.txt"
        target.write_text("abcdef", encoding="utf-8")
        monkeypatch.setattr(settings, "file_read_max_mb", 0)  # 任何非空文件都超限
        with pytest.raises(Exception) as exc:
            run(file_read(str(target), workspace_path=str(workspace)))
        assert exc.value.code == 40001
        assert exc.value.http_status == 413


class TestFileReadFormats:
    def _ws(self, tmp_path: Path) -> Path:
        workspace = tmp_path / "ws"
        workspace.mkdir()
        return workspace

    def test_read_pdf_with_pypdf(self, tmp_path: Path) -> None:
        workspace = self._ws(tmp_path)
        (workspace / "d.pdf").write_bytes(_make_pdf("HelloPDF"))
        result = run(file_read(str(workspace / "d.pdf"), workspace_path=str(workspace)))
        assert result.ok is True
        assert result.data["ext"] == ".pdf"
        assert result.data["page_count"] == 1
        assert "HelloPDF" in result.data["content"]

    def test_read_docx(self, tmp_path: Path) -> None:
        import docx

        workspace = self._ws(tmp_path)
        doc = docx.Document()
        doc.add_paragraph("HelloDOCX")
        doc.save(str(workspace / "d.docx"))
        result = run(file_read(str(workspace / "d.docx"), workspace_path=str(workspace)))
        assert result.ok is True
        assert "HelloDOCX" in result.data["content"]

    def test_read_xlsx(self, tmp_path: Path) -> None:
        import openpyxl

        workspace = self._ws(tmp_path)
        wb = openpyxl.Workbook()
        wb.active["A1"] = "HelloXLSX"
        wb.save(str(workspace / "d.xlsx"))
        result = run(file_read(str(workspace / "d.xlsx"), workspace_path=str(workspace)))
        assert result.ok is True
        assert "HelloXLSX" in result.data["content"]

    def test_read_txt(self, tmp_path: Path) -> None:
        workspace = self._ws(tmp_path)
        (workspace / "d.txt").write_text("HelloTXT 中文", encoding="utf-8")
        result = run(file_read(str(workspace / "d.txt"), workspace_path=str(workspace)))
        assert result.ok is True
        assert "HelloTXT" in result.data["content"]

    def test_read_html_as_text(self, tmp_path: Path) -> None:
        workspace = self._ws(tmp_path)
        (workspace / "page.html").write_text("<html><body>HelloHTML</body></html>", encoding="utf-8")
        result = run(file_read(str(workspace / "page.html"), workspace_path=str(workspace)))
        assert result.ok is True
        assert "HelloHTML" in result.data["content"]

    def test_read_python_source_as_text(self, tmp_path: Path) -> None:
        workspace = self._ws(tmp_path)
        (workspace / "slugify.py").write_text("def slugify(text):\n    return text\n", encoding="utf-8")
        result = run(file_read(str(workspace / "slugify.py"), workspace_path=str(workspace)))
        assert result.ok is True
        assert result.data["ext"] == ".py"
        assert "def slugify" in result.data["content"]

    def test_truncation_sets_flag_and_message(self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
        workspace = self._ws(tmp_path)
        (workspace / "long.txt").write_text("A" * 30, encoding="utf-8")
        monkeypatch.setattr(settings, "file_read_max_chars", 10)
        result = run(file_read(str(workspace / "long.txt"), workspace_path=str(workspace)))
        assert result.truncated is True
        assert result.data["content"] == "A" * 10
        assert "第 10 字符" in result.message

    def test_legacy_doc_returns_explicit_unsupported(self, tmp_path: Path) -> None:
        workspace = self._ws(tmp_path)
        (workspace / "old.doc").write_bytes(b"\xd0\xcf\x11\xe0")
        result = run(file_read(str(workspace / "old.doc"), workspace_path=str(workspace)))
        assert result.ok is False
        assert "不支持" in result.message

    def test_read_prisma_schema_as_text(self, tmp_path: Path) -> None:
        workspace = self._ws(tmp_path)
        (workspace / "schema.prisma").write_text(
            'datasource db {\n  provider = "postgresql"\n}\n', encoding="utf-8"
        )
        result = run(file_read(str(workspace / "schema.prisma"), workspace_path=str(workspace)))
        assert result.ok is True
        assert result.data["ext"] == ".prisma"
        assert "provider" in result.data["content"]

    def test_read_extensionless_text_like_dockerfile(self, tmp_path: Path) -> None:
        workspace = self._ws(tmp_path)
        (workspace / "Dockerfile").write_text("FROM node:20-alpine\n", encoding="utf-8")
        result = run(file_read(str(workspace / "Dockerfile"), workspace_path=str(workspace)))
        assert result.ok is True
        assert "FROM node" in result.data["content"]

    def test_unknown_binary_still_unsupported(self, tmp_path: Path) -> None:
        workspace = self._ws(tmp_path)
        (workspace / "blob.bin").write_bytes(b"\x89PNG\x00\x00\x01\x02\x03")
        result = run(file_read(str(workspace / "blob.bin"), workspace_path=str(workspace)))
        assert result.ok is False
        assert "不支持的格式" in result.message

    def test_sensitive_prisma_like_env_still_blocked(self, tmp_path: Path) -> None:
        from app.schemas.common import ApiError

        workspace = self._ws(tmp_path)
        (workspace / ".env.prisma").write_text("SECRET=1", encoding="utf-8")
        with pytest.raises(ApiError) as exc:
            run(file_read(str(workspace / ".env.prisma"), workspace_path=str(workspace)))
        assert exc.value.code == 40301

    def test_video_returns_explicit_unsupported(self, tmp_path: Path) -> None:
        workspace = self._ws(tmp_path)
        (workspace / "clip.mp4").write_bytes(b"\x00\x00\x00\x18")
        result = run(file_read(str(workspace / "clip.mp4"), workspace_path=str(workspace)))
        assert result.ok is False
        assert "视频" in result.message


# ---------------------------------------------------------------------------
# 沙箱路径映射（模型常用 /workspace、/output）
# ---------------------------------------------------------------------------


class TestSandboxPathMapping:
    def test_read_output_prefix(self, sandbox_output: Path) -> None:
        sandbox_output.mkdir(parents=True, exist_ok=True)
        target = sandbox_output / "mapped.txt"
        target.write_text("mapped", encoding="utf-8")
        result = run(file_read("/output/mapped.txt"))
        assert result.ok is True
        assert result.data["content"] == "mapped"

    def test_read_workspace_prefix(self, tmp_path: Path) -> None:
        workspace = tmp_path / "ws-map"
        workspace.mkdir()
        (workspace / "inside.txt").write_text("inside", encoding="utf-8")
        result = run(file_read("/workspace/inside.txt", workspace_path=str(workspace)))
        assert result.ok is True
        assert result.data["content"] == "inside"

    def test_write_workspace_prefix(self, tmp_path: Path) -> None:
        workspace = tmp_path / "ws-map-write"
        workspace.mkdir()
        result = run(file_write("/workspace/new.txt", "new", workspace_path=str(workspace)))
        assert result.ok is True
        assert (workspace / "new.txt").read_text(encoding="utf-8") == "new"


# ---------------------------------------------------------------------------
# file_write
# ---------------------------------------------------------------------------


class TestFileWrite:
    def test_write_into_output_succeeds(self, tmp_path: Path, sandbox_output: Path) -> None:
        target = sandbox_output / "report.txt"
        result = run(file_write(str(target), "hello output", mode="w"))
        assert result.ok is True
        assert Path(result.data["path"]).read_text(encoding="utf-8") == "hello output"
        assert result.data["size"] > 0

    def test_write_to_workspace_allowed(self, tmp_path: Path, sandbox_output: Path) -> None:
        """契约变更（产品需要）：file_write 允许写入**当前工作区**。

        早先的实现把写入根严格限定为 ``output/``，Agent 无法改用户自己的文件 ——
        而"在真实工作区里干活"正是本产品的定位。现在白名单 = output/ + workspace_path。
        对应地，越界写入仍必须拒绝（见下一个用例）。
        """
        workspace = tmp_path / "ws"
        workspace.mkdir()
        result = run(file_write(str(workspace / "x.txt"), "ok", workspace_path=str(workspace)))
        assert result.ok is True
        assert (workspace / "x.txt").read_text(encoding="utf-8") == "ok"

    def test_write_to_workspace_without_context_rejected(
        self, tmp_path: Path, sandbox_output: Path
    ) -> None:
        """未提供 workspace_path 时，工作区路径不在白名单内 —— 仍须拒绝。"""
        workspace = tmp_path / "ws2"
        workspace.mkdir()
        with pytest.raises(PathNotAllowedError):
            run(file_write(str(workspace / "x.txt"), "nope"))

    def test_write_outside_all_roots_rejected(self, tmp_path: Path, sandbox_output: Path) -> None:
        with pytest.raises(PathNotAllowedError):
            run(file_write(str(tmp_path / "outside.txt"), "nope"))

    def test_write_executable_rejected(self, tmp_path: Path, sandbox_output: Path) -> None:
        with pytest.raises(FileTypeBlockedError):
            run(file_write(str(sandbox_output / "evil.exe"), "MZ"))

    def test_write_sensitive_files_rejected(self, tmp_path: Path, sandbox_output: Path) -> None:
        """安全修复 #4：file_write 不得覆盖敏感文件（即使位于 allow 根内）。"""
        from app.schemas.common import ApiError

        workspace = tmp_path / "ws-secret-write"
        workspace.mkdir()
        for name in (".env", "credentials.json", "server.pem", "app.sqlite"):
            with pytest.raises(ApiError) as excinfo:
                run(file_write(str(workspace / name), "x", workspace_path=str(workspace)))
            assert excinfo.value.http_status == 403

        # 正常文件不受影响
        ok = run(file_write(str(workspace / "notes.txt"), "ok", workspace_path=str(workspace)))
        assert ok.ok is True


def test_file_read_rejects_sensitive_files(tmp_path: Path) -> None:
    """安全修复 #4：file_read 工具层兜底，不依赖 AG 权限策略开关。"""
    from app.schemas.common import ApiError

    workspace = tmp_path / "ws-secret-read"
    workspace.mkdir()
    (workspace / ".env").write_text("API_KEY=secret", encoding="utf-8")
    (workspace / ".ssh").mkdir()
    (workspace / ".ssh" / "id_rsa").write_text("private", encoding="utf-8")
    (workspace / "credentials.json").write_text("{}", encoding="utf-8")

    for rel in (".env", ".ssh/id_rsa", "credentials.json"):
        with pytest.raises(ApiError) as excinfo:
            run(file_read(str(workspace / rel), workspace_path=str(workspace)))
        assert excinfo.value.http_status == 403

    (workspace / "normal.txt").write_text("hello", encoding="utf-8")
    result = run(file_read(str(workspace / "normal.txt"), workspace_path=str(workspace)))
    assert result.ok is True
    assert result.data["content"] == "hello"

    def test_write_creates_subdir_under_output(self, sandbox_output: Path) -> None:
        target = sandbox_output / "sub" / "deep" / "a.txt"
        result = run(file_write(str(target), "nested", mode="w"))
        assert result.ok is True
        assert target.read_text(encoding="utf-8") == "nested"

    def test_append_mode(self, sandbox_output: Path) -> None:
        target = sandbox_output / "a.txt"
        run(file_write(str(target), "1", mode="w"))
        run(file_write(str(target), "2", mode="a"))
        assert target.read_text(encoding="utf-8") == "12"


# ---------------------------------------------------------------------------
# registry 绑定
# ---------------------------------------------------------------------------


class TestRegistryBinding:
    def test_file_tools_have_handlers(self) -> None:
        from app.tools.registry import get_tool_registry

        registry = get_tool_registry()
        for code in ("file_search", "file_read", "file_write"):
            spec = registry.assert_invokable(code)
            assert spec.handler is not None, f"{code} 缺少 handler"