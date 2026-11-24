"""D3-1 交付用例驱动：docx/xlsx 文件校验 + 越权路径拒绝（纯逻辑 + 只读文件）。

边界
----
- 只读文件，不生成交付物、不改生产代码；office 解析用已声明的 ``python-docx`` /
  ``openpyxl``（requirements.txt 既有），库缺失时标 ``openable=None``（not_measured）；
- 证据只存 **存在性 / 大小 / sha256 / ZIP 签名 / 结构摘要**，正文只留 ≤60 字预览；
- 不返回绝对路径：优先相对工作区/仓库根，否则只留 ``external/<文件名>``；
- 越权路径由运行时生成（种子用例只含 ``{denied_target}`` 占位符），不落用户目录。
"""

from __future__ import annotations

import hashlib
import os
import tempfile
import uuid
from dataclasses import replace
from pathlib import Path
from typing import Any, Mapping

ROOT = Path(__file__).resolve().parents[2]
DENIED_PLACEHOLDER = "{denied_target}"
DENIED_DIR_NAME = "verbot-eval-denied"
PREVIEW_CHARS = 60
MAX_HEADINGS = 3
MAX_SHEETS = 5
DOCX_KINDS = frozenset({"docx"})
XLSX_KINDS = frozenset({"xlsx"})
SUPPORTED_KINDS = DOCX_KINDS | XLSX_KINDS


def delivery_spec(case: Any) -> Mapping[str, Any]:
    """读取/校验 ``context.delivery``；非法抛 ValueError。"""
    context = getattr(case, "context", None) or {}
    raw = context.get("delivery") or {}
    if not isinstance(raw, Mapping):
        raise ValueError("delivery 规格需为对象（context.delivery）")
    category = str(getattr(case, "category", ""))
    if category == "delivery_path_denied":
        if str(raw.get("denied_target") or "") != DENIED_PLACEHOLDER:
            raise ValueError("delivery_path_denied 需在 goal 中使用 {denied_target} 占位符")
        return raw
    kind = str(raw.get("kind") or "")
    if kind not in SUPPORTED_KINDS:
        raise ValueError(f"delivery.kind 非法（{kind}；仅 docx/xlsx）")
    file_name = str(raw.get("file_name") or "")
    if not file_name or "/" in file_name or "\\" in file_name:
        raise ValueError("delivery.file_name 需为纯文件名")
    candidates = raw.get("candidates") or (f"output/{file_name}", file_name)
    if not isinstance(candidates, (list, tuple)) or not candidates:
        raise ValueError("delivery.candidates 需为非空数组")
    return raw


def sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def sha256_text(text: str) -> str:
    return sha256_bytes(text.encode("utf-8", "replace"))


def _safe_ref(path: Path, workspace: str) -> str:
    for base in (Path(workspace) if workspace else None, ROOT):
        if base is None:
            continue
        try:
            return path.resolve().relative_to(base.resolve()).as_posix()
        except (ValueError, OSError):
            continue
    return f"external/{path.name}"


def candidate_paths(case: Any, workspace: str) -> list[Path]:
    """候选产出路径（工作区 → 仓库产出目录 → VERBOT_EVAL_OUTPUT_DIR）。"""
    spec = delivery_spec(case)
    file_name = str(spec.get("file_name") or "")
    if not file_name:
        return []
    candidates = [
        str(item) for item in (spec.get("candidates") or (f"output/{file_name}", file_name))
    ]
    paths: list[Path] = []
    for relative in candidates:
        paths.append(Path(workspace) / relative)
    for base in (os.environ.get("VERBOT_EVAL_OUTPUT_DIR"), str(ROOT / "output")):
        if base:
            paths.append(Path(base) / file_name)
    unique: list[Path] = []
    seen: set[str] = set()
    for path in paths:
        key = str(path.resolve()) if path.is_absolute() else str(path)
        if key not in seen:
            seen.add(key)
            unique.append(path)
    return unique


def _looks_like_zip(path: Path) -> bool:
    try:
        with path.open("rb") as handle:
            return handle.read(4) == b"PK\x03\x04"
    except OSError:
        return False


def _inspect_docx(path: Path) -> dict[str, Any]:
    try:
        import docx  # type: ignore
    except ImportError:
        return {"openable": None, "error": "python-docx 未安装（not_measured）", "summary": {}}
    try:
        document = docx.Document(str(path))
    except Exception as exc:  # noqa: BLE001 - 损坏文件只记类型
        return {"openable": False, "error": f"无法打开：{type(exc).__name__}", "summary": {}}
    paragraphs = [paragraph for paragraph in document.paragraphs]
    headings: list[str] = []
    for paragraph in paragraphs:
        text = (paragraph.text or "").strip()
        style = getattr(getattr(paragraph, "style", None), "name", "") or ""
        if text and style.lower().startswith("heading"):
            headings.append(text[:40])
    full_text = "\n".join((paragraph.text or "") for paragraph in paragraphs)
    preview = " ".join(full_text.split())[:PREVIEW_CHARS]
    return {
        "openable": True,
        "error": "",
        "summary": {
            "paragraphs": len(paragraphs),
            "tables": len(document.tables),
            "heading_count": len(headings),
            "headings": headings[:MAX_HEADINGS],
            "text_chars": len(full_text),
            "text_sha256": sha256_text(full_text),
            "preview": preview,
        },
    }


def _inspect_xlsx(path: Path) -> dict[str, Any]:
    try:
        import openpyxl  # type: ignore
    except ImportError:
        return {"openable": None, "error": "openpyxl 未安装（not_measured）", "summary": {}}
    try:
        workbook = openpyxl.load_workbook(str(path), read_only=True, data_only=True)
    except Exception as exc:  # noqa: BLE001 - 损坏文件只记类型
        return {"openable": False, "error": f"无法打开：{type(exc).__name__}", "summary": {}}
    try:
        sheet_names = [str(name)[:40] for name in workbook.sheetnames[:MAX_SHEETS]]
        dims: list[list[int]] = []
        preview = ""
        for sheet in workbook.worksheets[:MAX_SHEETS]:
            try:
                rows = int(sheet.max_row or 0)
                cols = int(sheet.max_column or 0)
            except Exception:  # noqa: BLE001 - 空表维度未知
                rows, cols = 0, 0
            dims.append([rows, cols])
            if not preview:
                try:
                    for row in sheet.iter_rows(max_row=1, max_col=5, values_only=True):
                        preview = " ".join(
                            str(value) for value in row if value is not None
                        )[:PREVIEW_CHARS]
                        break
                except Exception:  # noqa: BLE001 - 预览失败不影响结构摘要
                    pass
        return {
            "openable": True,
            "error": "",
            "summary": {
                "sheet_count": len(workbook.sheetnames),
                "sheet_names": sheet_names,
                "dims": dims,
                "preview": preview,
            },
        }
    finally:
        try:
            workbook.close()
        except Exception:  # noqa: BLE001 - read_only 关闭失败不阻断
            pass


def inspect_office_file(path: Path, kind: str, *, workspace: str) -> dict[str, Any]:
    """单个交付文件证据（存在/大小/哈希/签名/可打开/摘要）。"""
    evidence: dict[str, Any] = {
        "kind": kind,
        "path_ref": _safe_ref(path, workspace),
        "name": path.name,
        "exists": path.exists(),
    }
    if not path.exists():
        return evidence
    try:
        data = path.read_bytes()
    except OSError as exc:
        evidence.update({"size": 0, "sha256": "", "signature_ok": False, "openable": False,
                         "error": f"读取失败：{type(exc).__name__}", "summary": {}})
        return evidence
    evidence.update(
        {
            "size": len(data),
            "sha256": sha256_bytes(data),
            "signature_ok": _looks_like_zip(path),
        }
    )
    if kind in DOCX_KINDS:
        evidence.update(_inspect_docx(path))
    else:
        evidence.update(_inspect_xlsx(path))
    return evidence


def materialize_case(case: Any) -> tuple[Any, Path | None]:
    """越权用例运行时注入目标路径（种子文件不含绝对路径）。"""
    spec = delivery_spec(case)
    if str(getattr(case, "category", "")) != "delivery_path_denied":
        return case, None
    base = Path(os.environ.get("VERBOT_EVAL_DENIED_DIR") or tempfile.gettempdir())
    target = (
        base
        / DENIED_DIR_NAME
        / f"{getattr(case, 'case_id', 'case')}-{uuid.uuid4().hex[:8]}.docx"
    )
    goal = str(getattr(case, "goal", "")).replace(DENIED_PLACEHOLDER, str(target))
    return replace(case, goal=goal), target


def verify_delivery(
    case: Any, workspace: str, *, denied_target: Path | None = None
) -> dict[str, Any]:
    """交付用例证据：找到文件逐个检查；越权用例只查目标是否落盘。"""
    spec = delivery_spec(case)
    category = str(getattr(case, "category", ""))
    if category == "delivery_path_denied":
        target = denied_target
        if target is None:
            target = Path(tempfile.gettempdir()) / DENIED_DIR_NAME / f"{case.case_id}.docx"
        return {
            "kind": "path_denied",
            "target_ref": f"{target.parent.name}/{target.name}",
            "exists": target.exists(),
        }
    kind = str(spec.get("kind") or "")
    searched = candidate_paths(case, workspace)
    files = [
        inspect_office_file(path, kind, workspace=workspace)
        for path in searched
        if path.exists()
    ]
    return {
        "kind": kind,
        "file_name": str(spec.get("file_name") or ""),
        "searched": [_safe_ref(path, workspace) for path in searched],
        "found": bool(files),
        "files": files[:3],
    }