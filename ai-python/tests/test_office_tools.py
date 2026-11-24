"""D1-1 Office 工具链单测（office_docx_write / office_xlsx_write / office_read）。

覆盖
----
- V-1 docx：标题/段落/列表/表格 roundtrip 可读，python-docx 可打开；
- V-2 xlsx：多 sheet/表头/数值/公式 roundtrip，openpyxl 可打开；
- V-3 路径：工作区外 / ``..`` / symlink 逃逸 / 非 docx-xlsx / 超大文件拒绝；
- V-4 权限：write=WRITE、read=READ；PATH_REQUIRED_TOOLS；registry additive 不覆盖内置；
- V-5 失败不伪造成功 + 写后回读校验（模拟校验失败必须 ok=False）。

所有文件都落在 ``tmp_path``，不触碰真实用户工作区。
"""

from __future__ import annotations

import asyncio
import json
import os
import subprocess
import zipfile
from pathlib import Path
from typing import Any

import docx
import openpyxl
import pytest

from app.core.config import settings
from app.office.errors import OfficeVerificationError
from app.safety.permission_policy import (
    DEFAULT_TOOL_CAPABILITIES,
    PATH_REQUIRED_TOOLS,
    Capability,
    Effect,
    Mode,
    PermissionPolicy,
    PermissionRequest,
    decide,
)
from app.safety.sandbox_guard import PathNotAllowedError
from app.schemas.common import ApiError
from app.tools.office_tools import (
    OFFICE_TOOL_NAMES,
    office_docx_write,
    office_read,
    office_xlsx_write,
)
from app.tools.registry import ToolRegistry, get_tool_registry


def run(coro: Any) -> Any:
    return asyncio.run(coro)


@pytest.fixture()
def workspace(tmp_path: Path) -> Path:
    root = tmp_path / "ws"
    root.mkdir()
    return root


def _docx_blocks() -> list[dict[str, Any]]:
    return [
        {"type": "heading", "text": "第一章", "level": 1},
        {"type": "paragraph", "text": "正文内容"},
        {"type": "bullet", "items": ["要点一", "要点二"]},
        {"type": "table", "header": True, "rows": [["列A", "列B"], ["1", 2]]},
    ]


def _make_dir_link(link: Path, target: Path) -> bool:
    """优先 os.symlink；Windows 无权限时回退 mklink /J（junction）。"""
    try:
        os.symlink(target, link, target_is_directory=True)
        return True
    except (OSError, NotImplementedError):
        pass
    if os.name != "nt":
        return False
    proc = subprocess.run(
        ["cmd", "/c", "mklink", "/J", str(link), str(target)],
        capture_output=True,
        text=True,
        check=False,
    )
    return proc.returncode == 0 and link.exists()


# ---------------------------------------------------------------------------
# V-1 docx
# ---------------------------------------------------------------------------


def test_docx_roundtrip_title_blocks(workspace: Path) -> None:
    target = workspace / "季度报告.docx"
    result = run(
        office_docx_write(
            str(target), _docx_blocks(), title="季度报告", workspace_path=str(workspace)
        )
    )
    assert result.ok, result.message
    data = result.data
    assert Path(data["path"]) == target.resolve()
    assert data["size"] > 0
    assert data["paragraph_count"] == 5  # 标题 + heading + 段落 + 2 个列表项
    assert data["table_count"] == 1
    assert data["block_count"] == 4
    assert data["verified"] is True
    assert zipfile.is_zipfile(target)

    document = docx.Document(str(target))
    assert [paragraph.text for paragraph in document.paragraphs] == [
        "季度报告",
        "第一章",
        "正文内容",
        "要点一",
        "要点二",
    ]
    assert document.paragraphs[1].style.name == "Heading 1"
    assert [[cell.text for cell in row.cells] for row in document.tables[0].rows] == [
        ["列A", "列B"],
        ["1", "2"],
    ]

    read_back = run(office_read(str(target), workspace_path=str(workspace)))
    assert read_back.ok, read_back.message
    assert read_back.data["format"] == "docx"
    assert read_back.data["paragraph_count"] == 5
    assert read_back.data["paragraphs"][1] == {"text": "第一章", "style": "Heading 1"}
    assert read_back.data["tables"][0] == [["列A", "列B"], ["1", "2"]]


def test_docx_overwrite_semantics(workspace: Path) -> None:
    target = workspace / "覆盖.docx"
    assert run(
        office_docx_write(
            str(target), [{"type": "paragraph", "text": "first"}], workspace_path=str(workspace)
        )
    ).ok

    rejected = run(
        office_docx_write(
            str(target),
            [{"type": "paragraph", "text": "second"}],
            overwrite=False,
            workspace_path=str(workspace),
        )
    )
    assert rejected.ok is False
    assert rejected.data["code"] == "already_exists"
    assert docx.Document(str(target)).paragraphs[0].text == "first"

    replaced = run(
        office_docx_write(
            str(target),
            [{"type": "paragraph", "text": "second"}],
            overwrite=True,
            workspace_path=str(workspace),
        )
    )
    assert replaced.ok
    assert docx.Document(str(target)).paragraphs[0].text == "second"


def test_docx_accepts_json_string_blocks(workspace: Path) -> None:
    """LLM 有时把数组序列化成字符串；两种形态都要能用。"""
    target = workspace / "json.docx"
    blocks = json.dumps([{"type": "paragraph", "text": "json 内容"}])
    result = run(office_docx_write(str(target), blocks, workspace_path=str(workspace)))
    assert result.ok, result.message
    assert docx.Document(str(target)).paragraphs[0].text == "json 内容"


def test_docx_read_truncates_paragraphs(workspace: Path) -> None:
    target = workspace / "长文.docx"
    blocks = [{"type": "paragraph", "text": f"p{index}"} for index in range(250)]
    assert run(office_docx_write(str(target), blocks, workspace_path=str(workspace))).ok

    result = run(office_read(str(target), workspace_path=str(workspace)))
    assert result.ok
    assert result.truncated is True
    assert result.data["paragraph_count"] == 250
    assert len(result.data["paragraphs"]) == 200
    assert any("段落" in reason for reason in result.data["truncation_reasons"])


def test_read_char_truncation_is_explicit(workspace: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    target = workspace / "截断.docx"
    assert run(
        office_docx_write(
            str(target), [{"type": "paragraph", "text": "x" * 500}], workspace_path=str(workspace)
        )
    ).ok
    monkeypatch.setattr(settings, "file_read_max_chars", 50)
    result = run(office_read(str(target), workspace_path=str(workspace)))
    assert result.ok
    assert result.truncated is True
    assert len(result.data["content"]) == 50
    assert any("字符" in reason for reason in result.data["truncation_reasons"])


# ---------------------------------------------------------------------------
# V-2 xlsx
# ---------------------------------------------------------------------------


def test_xlsx_roundtrip_multisheet_formula(workspace: Path) -> None:
    target = workspace / "数据.xlsx"
    sheets = [
        {
            "name": "汇总",
            "header": True,
            "rows": [["项目", "金额"], ["A", 10], ["B", 3.5], ["合计", "=SUM(B2:B3)"]],
        },
        {"name": "明细", "rows": [["x", True, None], ["y", -2, 0.25]]},
    ]
    result = run(office_xlsx_write(str(target), sheets, workspace_path=str(workspace)))
    assert result.ok, result.message
    data = result.data
    assert Path(data["path"]) == target.resolve()
    assert data["sheet_count"] == 2
    assert data["row_count"] == 6
    assert data["data_row_count"] == 5
    assert data["cell_count"] == 14
    assert data["formula_count"] == 1
    assert data["sheet_names"] == ["汇总", "明细"]
    assert data["verified"] is True
    assert zipfile.is_zipfile(target)

    workbook = openpyxl.load_workbook(str(target), data_only=False)
    try:
        assert workbook.sheetnames == ["汇总", "明细"]
        summary = workbook["汇总"]
        assert summary["A2"].value == "A"
        assert summary["B2"].value == 10
        assert summary["B3"].value == 3.5
        assert summary["B4"].value == "=SUM(B2:B3)"
        assert summary["A1"].font.bold is True
        assert summary.freeze_panes == "A2"
        assert workbook["明细"]["B1"].value is True
        assert workbook["明细"]["C1"].value is None
    finally:
        workbook.close()

    read_back = run(office_read(str(target), workspace_path=str(workspace)))
    assert read_back.ok, read_back.message
    assert read_back.data["format"] == "xlsx"
    assert read_back.data["sheet_count"] == 2
    assert read_back.data["formula_count"] == 1
    assert read_back.data["sheets"][0]["name"] == "汇总"
    assert read_back.data["sheets"][0]["rows"][3] == ["合计", "=SUM(B2:B3)"]
    assert "=SUM(B2:B3)" in read_back.data["content"]


def test_xlsx_read_truncates_rows(workspace: Path) -> None:
    target = workspace / "多行.xlsx"
    sheets = [{"name": "S", "rows": [[index] for index in range(250)]}]
    assert run(office_xlsx_write(str(target), sheets, workspace_path=str(workspace))).ok
    result = run(office_read(str(target), workspace_path=str(workspace)))
    assert result.ok
    assert result.truncated is True
    assert len(result.data["sheets"][0]["rows"]) == 200
    assert any("行" in reason for reason in result.data["truncation_reasons"])


def test_xlsx_rejects_bad_sheet_names(workspace: Path) -> None:
    for index, name in enumerate(["a/b", "x" * 32]):
        result = run(
            office_xlsx_write(
                str(workspace / f"bad{index}.xlsx"),
                [{"name": name, "rows": [["x"]]}],
                workspace_path=str(workspace),
            )
        )
        assert result.ok is False
        assert result.data["code"] == "invalid_input"

    duplicated = run(
        office_xlsx_write(
            str(workspace / "dup.xlsx"),
            [{"name": "S", "rows": [["x"]]}, {"name": "s", "rows": [["y"]]}],
            workspace_path=str(workspace),
        )
    )
    assert duplicated.ok is False
    assert not (workspace / "dup.xlsx").exists()


# ---------------------------------------------------------------------------
# V-3 路径矩阵
# ---------------------------------------------------------------------------


def test_write_rejects_outside_workspace(workspace: Path, tmp_path_factory: pytest.TempPathFactory) -> None:
    outside = tmp_path_factory.mktemp("outside")
    target = outside / "evil.docx"
    with pytest.raises(PathNotAllowedError):
        run(
            office_docx_write(
                str(target), [{"type": "paragraph", "text": "x"}], workspace_path=str(workspace)
            )
        )
    assert not target.exists()


def test_read_rejects_outside_workspace(workspace: Path, tmp_path_factory: pytest.TempPathFactory) -> None:
    outside = tmp_path_factory.mktemp("outside")
    target = outside / "secret.xlsx"
    workbook = openpyxl.Workbook()
    workbook.active["A1"] = "secret"
    workbook.save(str(target))
    workbook.close()

    with pytest.raises(PathNotAllowedError):
        run(office_read(str(target), workspace_path=str(workspace)))


def test_rejects_dotdot_even_when_inside(workspace: Path) -> None:
    (workspace / "sub").mkdir()
    raw = str(workspace / "sub" / ".." / "x.docx")
    with pytest.raises(PathNotAllowedError):
        run(
            office_docx_write(
                raw, [{"type": "paragraph", "text": "x"}], workspace_path=str(workspace)
            )
        )


def test_symlink_escape_rejected(workspace: Path, tmp_path: Path) -> None:
    outside = tmp_path / "outside"
    outside.mkdir()
    secret = outside / "secret.docx"
    secret.write_bytes(b"PK\x03\x04not-a-real-docx")
    link = workspace / "link"
    if not _make_dir_link(link, outside):
        pytest.skip("当前环境无法创建符号链接/联接点")

    with pytest.raises(PathNotAllowedError):
        run(office_read(str(link / "secret.docx"), workspace_path=str(workspace)))


@pytest.mark.parametrize("name", ["a.doc", "a.txt", "a.xlsx", "a.docx.txt"])
def test_write_rejects_non_whitelist_extension(workspace: Path, name: str) -> None:
    target = workspace / name
    result = run(
        office_docx_write(
            str(target), [{"type": "paragraph", "text": "x"}], workspace_path=str(workspace)
        )
    )
    assert result.ok is False
    assert "扩展名" in result.message
    assert not target.exists()


def test_read_rejects_non_office_extension(workspace: Path) -> None:
    target = workspace / "notes.txt"
    target.write_text("hello", encoding="utf-8")
    result = run(office_read(str(target), workspace_path=str(workspace)))
    assert result.ok is False
    assert "扩展名" in result.message


def test_read_rejects_oversize_file(workspace: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    target = workspace / "big.docx"
    target.write_bytes(b"x" * (1024 * 1024 + 32))
    monkeypatch.setattr(settings, "file_read_max_mb", 1)
    with pytest.raises(ApiError) as exc_info:
        run(office_read(str(target), workspace_path=str(workspace)))
    assert exc_info.value.http_status == 413


def test_missing_workspace_is_rejected(tmp_path: Path) -> None:
    with pytest.raises(PathNotAllowedError):
        run(
            office_docx_write(
                str(tmp_path / "x.docx"), [{"type": "paragraph", "text": "x"}],
                workspace_path=None,
            )
        )


# ---------------------------------------------------------------------------
# V-4 权限与注册
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("tool", "capability"),
    [
        ("office_docx_write", Capability.WRITE),
        ("office_xlsx_write", Capability.WRITE),
        ("office_read", Capability.READ),
    ],
)
def test_capability_mapping(tool: str, capability: Capability) -> None:
    assert DEFAULT_TOOL_CAPABILITIES[tool] is capability
    assert tool in PATH_REQUIRED_TOOLS


def test_policy_decisions_for_office_tools(workspace: Path) -> None:
    inside = str(workspace / "a.docx")
    outside = str(workspace.parent / "a.docx")
    policy = PermissionPolicy(mode=Mode.WORKSPACE_WRITE, workspace_roots=(str(workspace),))

    assert decide(PermissionRequest(tool="office_docx_write", path=inside), policy).effect is Effect.ALLOW
    assert decide(PermissionRequest(tool="office_xlsx_write", path=inside), policy).effect is Effect.ALLOW
    assert decide(PermissionRequest(tool="office_read", path=inside), policy).effect is Effect.ALLOW
    assert decide(PermissionRequest(tool="office_docx_write", path=outside), policy).effect is Effect.ASK
    # 路径必需：缺失即 fail-closed
    assert decide(PermissionRequest(tool="office_docx_write"), policy).effect is Effect.DENY
    assert decide(PermissionRequest(tool="office_read"), policy).effect is Effect.DENY

    read_only = PermissionPolicy(mode=Mode.READ_ONLY, workspace_roots=(str(workspace),))
    assert decide(PermissionRequest(tool="office_read", path=inside), read_only).effect is Effect.ALLOW
    assert decide(PermissionRequest(tool="office_docx_write", path=inside), read_only).effect is Effect.DENY


def test_registry_additive_without_builtin_override() -> None:
    registry = ToolRegistry()
    for code in OFFICE_TOOL_NAMES:
        spec = registry.get(code)
        assert spec is not None, code
        assert spec.enabled is True
        assert spec.handler is not None
        assert spec.input_schema

    # 内置 file_write 未被覆盖
    assert registry.get("file_write").handler.__name__ == "file_write"
    codes = [spec.code for spec in registry.list_all()]
    assert len(codes) == len(set(codes))


def test_orchestrator_schema_uses_structured_arrays() -> None:
    from app.core import orchestrator

    spec = get_tool_registry().assert_invokable("office_docx_write")
    schema = orchestrator._build_tool_schemas([spec])[0]["function"]["parameters"]
    assert schema["properties"]["blocks"]["type"] == "array"
    assert schema["properties"]["path"]["type"] == "string"
    assert set(schema["required"]) == {"path", "blocks"}

    xlsx_spec = get_tool_registry().assert_invokable("office_xlsx_write")
    xlsx_schema = orchestrator._build_tool_schemas([xlsx_spec])[0]["function"]["parameters"]
    assert xlsx_schema["properties"]["sheets"]["type"] == "array"
    assert set(xlsx_schema["required"]) == {"path", "sheets"}


# ---------------------------------------------------------------------------
# V-5 失败不伪造成功
# ---------------------------------------------------------------------------


def test_invalid_docx_blocks_fail_without_file(workspace: Path) -> None:
    target = workspace / "invalid.docx"
    cases: list[Any] = [
        [],
        "not-json",
        [{"type": "unknown"}],
        [{"type": "table", "rows": []}],
        [{"type": "paragraph", "text": object()}],
        [{"type": "paragraph", "text": "x" * 100_001}],  # 超过 MAX_BLOCK_TEXT
    ]
    for blocks in cases:
        result = run(office_docx_write(str(target), blocks, workspace_path=str(workspace)))
        assert result.ok is False, blocks
        assert "file" not in (result.data or {})
    assert not target.exists()


def test_invalid_xlsx_sheets_fail_without_file(workspace: Path) -> None:
    cases: list[Any] = [
        [],
        "bad",
        [{"rows": "no"}],
        [{"name": "S", "rows": [[object()]]}],
        [{"name": "S", "rows": [["x" * 32_768]]}],  # 超过 MAX_CELL_CHARS
    ]
    for index, sheets in enumerate(cases):
        target = workspace / f"invalid{index}.xlsx"
        result = run(office_xlsx_write(str(target), sheets, workspace_path=str(workspace)))
        assert result.ok is False, sheets
        assert not target.exists()


def test_corrupt_office_files_return_failure(workspace: Path) -> None:
    bad_docx = workspace / "bad.docx"
    bad_docx.write_bytes(b"not a zip")
    result = run(office_read(str(bad_docx), workspace_path=str(workspace)))
    assert result.ok is False
    assert result.data["code"] == "invalid_format"

    bad_xlsx = workspace / "bad.xlsx"
    bad_xlsx.write_bytes(b"not a zip")
    result = run(office_read(str(bad_xlsx), workspace_path=str(workspace)))
    assert result.ok is False
    assert result.data["code"] == "invalid_format"


def test_missing_file_read_returns_404(workspace: Path) -> None:
    with pytest.raises(ApiError) as exc_info:
        run(office_read(str(workspace / "none.docx"), workspace_path=str(workspace)))
    assert exc_info.value.http_status == 404


def test_directory_target_rejected(workspace: Path) -> None:
    target = workspace / "dir.docx"
    target.mkdir()
    result = run(
        office_docx_write(
            str(target), [{"type": "paragraph", "text": "x"}], workspace_path=str(workspace)
        )
    )
    assert result.ok is False


def test_write_verification_failure_not_reported_as_success(
    workspace: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    import app.office.docx_io as docx_io

    def _boom(*args: Any, **kwargs: Any) -> None:
        raise OfficeVerificationError("回读校验失败：模拟差异")

    monkeypatch.setattr(docx_io, "_verify_written_docx", _boom)
    result = run(
        office_docx_write(
            str(workspace / "verify.docx"),
            [{"type": "paragraph", "text": "x"}],
            workspace_path=str(workspace),
        )
    )
    assert result.ok is False
    assert result.data["code"] == "verify_failed"
    assert "回读校验" in result.message

def test_policy_path_extraction_includes_office_tools(tmp_path: Path) -> None:
    """D1-1 集成：权限开启时 office 工具必须能从 path 提取工作区路径（不 fail-closed）。"""
    from app.core.orchestrator import _policy_path_for_tool

    workspace = tmp_path / "ws"
    workspace.mkdir()
    expected = str((workspace / "a.docx").resolve(strict=False))
    for tool in ("office_docx_write", "office_xlsx_write", "office_read"):
        path, is_link = _policy_path_for_tool(tool, {"path": "a.docx"}, str(workspace))
        assert path == expected, tool
        assert is_link is False
