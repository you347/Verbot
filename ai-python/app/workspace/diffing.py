"""checkpoint 只读 diff（AG-4）。

- 文本：``difflib.unified_diff``，``a/`` / ``b/`` 路径 + ``/dev/null`` 语义；
- 二进制：只给一行摘要（不尝试逐行 diff）；
- 总文本超过 ``max_chars`` 时截断并置 ``truncated=True``（``files`` 元数据仍完整）；
- 只读快照存储中的 blob，**不读当前工作区文件**，不产生副作用。
"""

from __future__ import annotations

import difflib

from app.workspace.models import Checkpoint, DiffResult, FileDiff, FileSnapshot
from app.workspace.storage import BlobStore, decode_text

DEFAULT_MAX_DIFF_CHARS = 200_000


def _binary_summary(snapshot: FileSnapshot) -> str:
    if snapshot.change_type == "added":
        return f"Binary file {snapshot.path} added ({snapshot.after_size} bytes)\n"
    if snapshot.change_type == "deleted":
        return f"Binary file {snapshot.path} deleted ({snapshot.before_size} bytes)\n"
    return (
        f"Binary files a/{snapshot.path} and b/{snapshot.path} differ "
        f"({snapshot.before_size} -> {snapshot.after_size} bytes)\n"
    )


def _build_file_diff(
    snapshot: FileSnapshot,
    blobs: BlobStore,
    *,
    context_lines: int,
) -> FileDiff:
    before_data = blobs.get(snapshot.before_hash) if snapshot.existed_before else b""
    after_data = blobs.get(snapshot.after_hash) if snapshot.existed_after else b""
    before_text = decode_text(before_data) if snapshot.existed_before else ""
    after_text = decode_text(after_data) if snapshot.existed_after else ""
    binary = snapshot.binary or before_text is None or after_text is None

    if binary:
        return FileDiff(
            path=snapshot.path,
            change_type=snapshot.change_type,
            binary=True,
            before_size=snapshot.before_size,
            after_size=snapshot.after_size,
            before_hash=snapshot.before_hash,
            after_hash=snapshot.after_hash,
            text=_binary_summary(snapshot),
            additions=0,
            deletions=0,
        )

    lines = list(
        difflib.unified_diff(
            before_text.splitlines(),
            after_text.splitlines(),
            fromfile=f"a/{snapshot.path}" if snapshot.existed_before else "/dev/null",
            tofile=f"b/{snapshot.path}" if snapshot.existed_after else "/dev/null",
            lineterm="",
            n=context_lines,
        )
    )
    text = "\n".join(lines) + ("\n" if lines else "")
    additions = sum(1 for line in lines if line.startswith("+") and not line.startswith("+++"))
    deletions = sum(1 for line in lines if line.startswith("-") and not line.startswith("---"))
    return FileDiff(
        path=snapshot.path,
        change_type=snapshot.change_type,
        binary=False,
        before_size=snapshot.before_size,
        after_size=snapshot.after_size,
        before_hash=snapshot.before_hash,
        after_hash=snapshot.after_hash,
        text=text,
        additions=additions,
        deletions=deletions,
    )


def build_diff(
    checkpoint: Checkpoint,
    blobs: BlobStore,
    *,
    context_lines: int = 3,
    max_chars: int = DEFAULT_MAX_DIFF_CHARS,
) -> DiffResult:
    if context_lines < 0:
        raise ValueError("context_lines 不能为负")
    if max_chars <= 0:
        raise ValueError("max_chars 必须为正")

    file_diffs: list[FileDiff] = []
    for snapshot in checkpoint.files:
        if not snapshot.changed:
            continue
        file_diffs.append(_build_file_diff(snapshot, blobs, context_lines=context_lines))

    chunks: list[str] = []
    used = 0
    truncated = False
    for file_diff in file_diffs:
        piece = file_diff.text
        if not piece:
            continue
        if used + len(piece) > max_chars:
            remaining = max_chars - used
            if remaining > 0:
                chunks.append(piece[:remaining])
            chunks.append("\n[diff truncated]\n")
            truncated = True
            break
        chunks.append(piece)
        used += len(piece)

    return DiffResult(
        checkpoint_id=checkpoint.checkpoint_id,
        files=tuple(file_diffs),
        text="".join(chunks),
        truncated=truncated,
    )


__all__ = ["DEFAULT_MAX_DIFF_CHARS", "build_diff"]