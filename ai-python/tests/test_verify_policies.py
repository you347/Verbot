"""本文件用途：file_write 写后回读策略（app/core/verify_policies.py）单测 + 接线门禁。

覆盖：
- 回读一致（mode=w 内容/大小）→ verified；
- 文件不存在 / 大小不符 / 内容不符 → failed；
- mode=a 只校验存在与大小（不猜追加前内容）→ verified；
- 工具自报失败 → failed 且不读文件；
- 未注册工具 → None（不改变行为）；缺回读路径 → unverified；
- orchestrator 已调用 verify_tool_result 并在 blocks_completion 时降级（源码门禁）。
"""

from __future__ import annotations

from pathlib import Path

from app.core.verify_policies import FILE_WRITE_SPEC, POLICIES, verify_tool_result

AI_PYTHON_DIR = Path(__file__).resolve().parents[1]


def _args(content: str, mode: str = "w") -> dict[str, str]:
    return {"path": "unused-in-probe", "content": content, "mode": mode}


def test_file_write_read_back_verified(tmp_path: Path) -> None:
    target = tmp_path / "out.txt"
    target.write_bytes(b"hello")
    result = verify_tool_result(
        "file_write",
        ok=True,
        message="写入成功，5 字节",
        data={"path": str(target), "size": 5},
        call_args=_args("hello"),
    )
    assert result is not None
    assert result.status == "verified"
    assert result.evidence is not None
    assert result.evidence["actual_size"] == 5
    assert "sha256_prefix" in result.evidence


def test_file_write_missing_file_fails(tmp_path: Path) -> None:
    result = verify_tool_result(
        "file_write",
        ok=True,
        message="写入成功",
        data={"path": str(tmp_path / "absent.txt"), "size": 5},
        call_args=_args("hello"),
    )
    assert result is not None
    assert result.status == "failed"
    assert "文件不存在" in result.reason


def test_file_write_size_mismatch_fails(tmp_path: Path) -> None:
    target = tmp_path / "out.txt"
    target.write_bytes(b"hello")
    result = verify_tool_result(
        "file_write",
        ok=True,
        message="写入成功",
        data={"path": str(target), "size": 99},
        call_args=_args("hello"),
    )
    assert result is not None
    assert result.status == "failed"
    assert "大小不一致" in result.reason


def test_file_write_content_mismatch_same_size_fails(tmp_path: Path) -> None:
    target = tmp_path / "out.txt"
    target.write_bytes(b"hellx")
    result = verify_tool_result(
        "file_write",
        ok=True,
        message="写入成功",
        data={"path": str(target), "size": 5},
        call_args=_args("hello"),
    )
    assert result is not None
    assert result.status == "failed"
    assert "内容" in result.reason


def test_file_write_append_checks_size_only(tmp_path: Path) -> None:
    target = tmp_path / "out.txt"
    target.write_bytes(b"oldnew")
    result = verify_tool_result(
        "file_write",
        ok=True,
        message="写入成功",
        data={"path": str(target), "size": 6},
        call_args=_args("new", mode="a"),
    )
    assert result is not None
    assert result.status == "verified"
    assert result.evidence is not None
    assert result.evidence["append_checked"] == "size_only"


def test_file_write_tool_failure_is_failed_without_probe(tmp_path: Path) -> None:
    result = verify_tool_result(
        "file_write",
        ok=False,
        message="磁盘已满",
        data=None,
        call_args=_args("hello"),
    )
    assert result is not None
    assert result.status == "failed"
    assert "工具自报失败" in result.reason


def test_unknown_tool_is_not_modified() -> None:
    assert "file_read" not in POLICIES
    result = verify_tool_result(
        "file_read", ok=True, message="ok", data={"path": "x"}, call_args={}
    )
    assert result is None


def test_missing_read_back_path_is_unverified() -> None:
    result = verify_tool_result(
        "file_write", ok=True, message="ok", data={"size": 5}, call_args=_args("hello")
    )
    assert result is not None
    assert result.status == "unverified"
    assert result.blocks_completion is True


def test_policy_spec_is_write_mode() -> None:
    assert FILE_WRITE_SPEC.mode == "write"
    assert FILE_WRITE_SPEC.probe_label == "file_read_back"


def test_orchestrator_wires_verification_before_step_commit() -> None:
    """源码门禁：工具结果后必须调用校验，且 blocks_completion 时把结果降级为失败。"""
    source = (AI_PYTHON_DIR / "app/core/orchestrator.py").read_text(encoding="utf-8")
    assert "from app.core.verify_policies import verify_tool_result" in source
    assert "verify_tool_result(" in source
    assert "blocks_completion" in source
    assert "写后校验未通过" in source
    # 降级使用 Pydantic model_copy，且发生在 outputs 回调 / step 上报之前
    assert "result.model_copy(" in source
    verify_at = source.index("verification = verify_tool_result(")
    assert "_report_output(" in source[verify_at:]
    assert "status=\"done\" if result.ok else \"error\"" in source