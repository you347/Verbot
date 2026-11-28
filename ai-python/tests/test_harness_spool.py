"""H3A-P1 单测：共享 spool 路径安全与 UTF-8 字节游标。

覆盖卡片 ``doc/电子规划/ag/cards/H3A-P1-RUNNER-SPOOL.md`` 的 spool 部分：

| 用例 | 证明 |
|---|---|
| ``TestJobSpoolPaths`` | 只接受数字 id + 规范 UUID；拒绝 ``..``/绝对路径/非 UUID |
| ``TestEnsureSpoolAvailable`` | 根不存在/不是目录/不可写/与沙箱输出重叠 → fail-closed |
| ``TestSafeRelativeRef`` | 只返回相对 ref，不泄漏宿主路径，拒绝越界 |
| ``TestReadChunk`` | 空文件、ASCII、中文、emoji（4 字节）、max_bytes、cursor 超 EOF |

**本文件不依赖 Docker**，只操作 ``tmp_path``。

运行：
    cd ai-python
    py -3.14 -m pytest tests/test_harness_spool.py -v
"""

from __future__ import annotations

import dataclasses
import os
import sys
import uuid
from pathlib import Path

import pytest

AI_PYTHON_DIR = Path(__file__).resolve().parents[1]
if str(AI_PYTHON_DIR) not in sys.path:
    sys.path.insert(0, str(AI_PYTHON_DIR))

from app.core.config import settings  # noqa: E402
from app.jobs import spool  # noqa: E402
from app.jobs.spool import (  # noqa: E402
    MAX_READ_BYTES,
    SpoolPaths,
    SpoolUnavailableError,
    ensure_spool_available,
    job_spool_paths,
    read_chunk,
    safe_relative_ref,
)


@pytest.fixture()
def job_id() -> str:
    return "123e4567-e89b-42d3-a456-426614174000"


@pytest.fixture()
def spool_root(tmp_path: Path) -> Path:
    root = tmp_path / "harness-spool"
    root.mkdir()
    return root


# ---------------------------------------------------------------------------
# 路径构造
# ---------------------------------------------------------------------------


class TestJobSpoolPaths:
    def test_layout(self, spool_root: Path, job_id: str) -> None:
        paths = job_spool_paths(spool_root, user_id=42, task_id=7, job_id=job_id)
        assert paths.root == spool_root.resolve()
        assert paths.job_dir == spool_root.resolve() / "42" / "7" / job_id
        assert paths.job_dir.name == job_id
        assert paths.stdout == paths.job_dir / "stdout.log"
        assert paths.stderr == paths.job_dir / "stderr.log"
        assert paths.meta == paths.job_dir / "meta.json"
        assert paths.request == paths.job_dir / "request.json"
        assert isinstance(paths, SpoolPaths)

    def test_job_id_is_normalized_lowercase(self, spool_root: Path) -> None:
        upper = str(uuid.uuid4()).upper()
        paths = job_spool_paths(spool_root, user_id=1, task_id=2, job_id=upper)
        assert paths.job_dir.name == upper.lower()

    @pytest.mark.parametrize("bad_user", [-1, 1.5, "1", True, None, 2**63])
    def test_rejects_bad_user_id(self, spool_root: Path, job_id: str, bad_user: object) -> None:
        with pytest.raises(ValueError):
            job_spool_paths(spool_root, user_id=bad_user, task_id=1, job_id=job_id)  # type: ignore[arg-type]

    @pytest.mark.parametrize("bad_task", [-1, 0.5, "1", False, 2**63])
    def test_rejects_bad_task_id(self, spool_root: Path, job_id: str, bad_task: object) -> None:
        with pytest.raises(ValueError):
            job_spool_paths(spool_root, user_id=1, task_id=bad_task, job_id=job_id)  # type: ignore[arg-type]

    @pytest.mark.parametrize(
        "bad_job",
        [
            "..",
            "../../etc",
            "../123e4567-e89b-42d3-a456-426614174000",
            "123e4567e89b42d3a456426614174000",          # 无连字符
            "{123e4567-e89b-42d3-a456-426614174000}",     # 花括号
            "123e4567-e89b-42d3-a456-426614174000/..",
            "not-a-uuid",
            "",
            " 123e4567-e89b-42d3-a456-426614174000 ",
            None,
            123,
        ],
    )
    def test_rejects_unsafe_job_id(self, spool_root: Path, bad_job: object) -> None:
        with pytest.raises(ValueError):
            job_spool_paths(spool_root, user_id=1, task_id=1, job_id=bad_job)  # type: ignore[arg-type]

    def test_job_dir_cannot_escape_root(self, spool_root: Path, job_id: str) -> None:
        paths = job_spool_paths(spool_root, user_id=1, task_id=2, job_id=job_id)
        assert spool_root.resolve() in paths.job_dir.parents
        assert ".." not in paths.job_dir.parts


# ---------------------------------------------------------------------------
# 可用性 fail-closed
# ---------------------------------------------------------------------------


class TestEnsureSpoolAvailable:
    def test_existing_writable_root_ok(self, spool_root: Path) -> None:
        ensure_spool_available(spool_root)
        # 探针文件不得残留
        assert list(spool_root.iterdir()) == []

    def test_missing_root_raises(self, tmp_path: Path) -> None:
        with pytest.raises(SpoolUnavailableError):
            ensure_spool_available(tmp_path / "missing")

    def test_file_root_raises(self, tmp_path: Path) -> None:
        path = tmp_path / "not-a-dir"
        path.write_text("x", encoding="utf-8")
        with pytest.raises(SpoolUnavailableError):
            ensure_spool_available(path)

    def test_unwritable_root_raises(
        self, spool_root: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        def _deny(_: Path) -> None:
            raise PermissionError("denied")

        monkeypatch.setattr(spool, "_probe_writable", _deny)
        with pytest.raises(SpoolUnavailableError):
            ensure_spool_available(spool_root)

    @pytest.mark.skipif(
        os.name == "nt",
        reason="Windows 目录只读属性不阻止创建文件，改用 monkeypatch 用例覆盖",
    )
    def test_posix_readonly_root_raises(self, spool_root: Path) -> None:
        spool_root.chmod(0o500)
        try:
            with pytest.raises(SpoolUnavailableError):
                ensure_spool_available(spool_root)
        finally:
            spool_root.chmod(0o700)

    def test_overlap_with_sandbox_output_rejected(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        output = tmp_path / "output"
        output.mkdir()
        root = output / "spool"
        root.mkdir()
        monkeypatch.setattr(settings, "sandbox_output_dir", str(output))
        with pytest.raises(SpoolUnavailableError):
            ensure_spool_available(root)

    def test_spool_containing_sandbox_output_rejected(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        root = tmp_path / "spool"
        root.mkdir()
        output = root / "output"
        output.mkdir()
        monkeypatch.setattr(settings, "sandbox_output_dir", str(output))
        with pytest.raises(SpoolUnavailableError):
            ensure_spool_available(root)


# ---------------------------------------------------------------------------
# 相对 ref
# ---------------------------------------------------------------------------


class TestSafeRelativeRef:
    def test_relative_ref_only(self, spool_root: Path, job_id: str) -> None:
        paths = job_spool_paths(spool_root, user_id=42, task_id=7, job_id=job_id)
        ref = safe_relative_ref(paths, spool_root)
        assert ref == f"42/7/{job_id}"
        assert not Path(ref).is_absolute()
        assert ".." not in ref.split("/")
        assert "\\" not in ref
        assert str(spool_root) not in ref

    def test_mismatched_root_rejected(self, tmp_path: Path, spool_root: Path, job_id: str) -> None:
        paths = job_spool_paths(spool_root, user_id=1, task_id=2, job_id=job_id)
        with pytest.raises(ValueError):
            safe_relative_ref(paths, tmp_path / "other")

    def test_forged_outside_job_dir_rejected(
        self, tmp_path: Path, spool_root: Path, job_id: str
    ) -> None:
        paths = job_spool_paths(spool_root, user_id=1, task_id=2, job_id=job_id)
        outside = dataclasses.replace(paths, job_dir=tmp_path / "outside")
        with pytest.raises(ValueError):
            safe_relative_ref(outside, spool_root)


# ---------------------------------------------------------------------------
# 字节游标 + UTF-8 边界
# ---------------------------------------------------------------------------


def _write(path: Path, data: bytes) -> Path:
    path.write_bytes(data)
    return path


class TestReadChunk:
    def test_empty_file(self, tmp_path: Path) -> None:
        path = _write(tmp_path / "empty.log", b"")
        assert read_chunk(path, cursor=0, max_bytes=16) == ("", 0, 0, False)

    def test_ascii_progression(self, tmp_path: Path) -> None:
        path = _write(tmp_path / "ascii.log", b"hello")
        assert read_chunk(path, cursor=0, max_bytes=2) == ("he", 2, 5, False)
        assert read_chunk(path, cursor=2, max_bytes=2) == ("ll", 4, 5, False)
        assert read_chunk(path, cursor=4, max_bytes=2) == ("o", 5, 5, False)
        assert read_chunk(path, cursor=5, max_bytes=2) == ("", 5, 5, False)

    def test_cursor_beyond_eof_is_empty_and_clamped(self, tmp_path: Path) -> None:
        path = _write(tmp_path / "ascii.log", b"abc")
        assert read_chunk(path, cursor=99, max_bytes=8) == ("", 3, 3, False)
        assert read_chunk(path, cursor=3, max_bytes=8) == ("", 3, 3, False)

    def test_missing_file_returns_empty(self, tmp_path: Path) -> None:
        path = tmp_path / "not-created.log"
        assert read_chunk(path, cursor=7, max_bytes=16) == ("", 7, 0, False)

    def test_chinese_boundary_backoff(self, tmp_path: Path) -> None:
        path = _write(tmp_path / "zh.log", "你好世界".encode("utf-8"))  # 12 bytes
        chunk, cursor, total, cut = read_chunk(path, cursor=0, max_bytes=4)
        assert chunk == "你"
        assert cursor == 3
        assert total == 12
        assert cut is True

        chunk, cursor, total, cut = read_chunk(path, cursor=3, max_bytes=6)
        assert chunk == "好世"
        assert cursor == 9
        assert total == 12
        assert cut is False

    def test_emoji_four_byte_boundary(self, tmp_path: Path) -> None:
        path = _write(tmp_path / "emoji.log", "a😀b".encode("utf-8"))  # 1 + 4 + 1
        chunk, cursor, total, cut = read_chunk(path, cursor=0, max_bytes=2)
        assert chunk == "a"
        assert cursor == 1
        assert total == 6
        assert cut is True

        chunk, cursor, total, cut = read_chunk(path, cursor=1, max_bytes=4)
        assert chunk == "😀"
        assert cursor == 5
        assert cut is False

        chunk, cursor, total, cut = read_chunk(path, cursor=5, max_bytes=4)
        assert chunk == "b"
        assert cursor == 6
        assert cut is False

    def test_four_byte_char_at_eof_is_not_split(self, tmp_path: Path) -> None:
        path = _write(tmp_path / "tail.log", "x😀".encode("utf-8"))  # 5 bytes
        chunk, cursor, total, cut = read_chunk(path, cursor=0, max_bytes=2)
        assert chunk == "x"
        assert cursor == 1
        assert total == 5
        assert cut is True

        chunk, cursor, total, cut = read_chunk(path, cursor=1, max_bytes=4)
        assert chunk == "😀"
        assert cursor == 5
        assert cut is False

    def test_partial_character_at_eof_is_withheld(self, tmp_path: Path) -> None:
        # “中”的 3 字节只写入 2 字节：reader 尚未写完时不得返回半个字符。
        path = _write(tmp_path / "partial.log", b"a\xe4\xb8")
        assert read_chunk(path, cursor=0, max_bytes=16) == ("a", 1, 3, True)
        assert read_chunk(path, cursor=1, max_bytes=16) == ("", 1, 3, True)

    def test_invalid_bytes_are_replaced_not_raised(self, tmp_path: Path) -> None:
        path = _write(tmp_path / "bad.log", b"\xffok")
        chunk, cursor, total, cut = read_chunk(path, cursor=0, max_bytes=16)
        assert chunk == "\ufffdok"
        assert cursor == 3
        assert total == 3
        assert cut is False

    def test_multibyte_reconstruction_with_small_chunks(self, tmp_path: Path) -> None:
        text = "中文😀emoji✅结束"
        path = _write(tmp_path / "mixed.log", text.encode("utf-8"))
        cursor = 0
        pieces: list[str] = []
        for _ in range(100):
            chunk, cursor, total, _ = read_chunk(path, cursor=cursor, max_bytes=5)
            if not chunk:
                break
            pieces.append(chunk)
            if cursor >= total:
                break
        assert "".join(pieces) == text
        assert cursor == len(text.encode("utf-8"))

    def test_cursor_inside_character_does_not_crash(self, tmp_path: Path) -> None:
        path = _write(tmp_path / "mid.log", "你好".encode("utf-8"))
        chunk, cursor, total, _ = read_chunk(path, cursor=1, max_bytes=16)
        assert chunk.endswith("好")
        assert cursor == 6
        assert total == 6

    @pytest.mark.parametrize("bad_cursor", [-1, 1.5, True, "0", None])
    def test_bad_cursor_rejected(self, tmp_path: Path, bad_cursor: object) -> None:
        path = _write(tmp_path / "ascii.log", b"a")
        with pytest.raises(ValueError):
            read_chunk(path, cursor=bad_cursor, max_bytes=8)  # type: ignore[arg-type]

    @pytest.mark.parametrize("bad_max", [0, -1, 1.5, True, MAX_READ_BYTES + 1, "8", None])
    def test_bad_max_bytes_rejected(self, tmp_path: Path, bad_max: object) -> None:
        path = _write(tmp_path / "ascii.log", b"a")
        with pytest.raises(ValueError):
            read_chunk(path, cursor=0, max_bytes=bad_max)  # type: ignore[arg-type]