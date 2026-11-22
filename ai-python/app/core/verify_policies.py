"""本文件用途：写后校验策略（第一批：``file_write`` 回读）。

定位
----
把 ``app/core/verify.py`` 的纯决策接到真实工具结果上：`file_write` 成功后**只读回读**
落盘文件（存在性 / 大小 / 内容哈希），回读一致才算 verified；否则降级为失败，禁止
“工具自报成功就当完成”。

边界
----
- 探针只读：不重写文件、不调用外部接口；
- 未知工具 / 未注册工具返回 ``None``（接线层不改变其行为；写工具应逐步注册）；
- 证据只放路径/大小/摘要前缀，不放正文与密钥；
- 本模块不依赖 orchestrator，便于单测与后续扩展（消息、任务创建、DB 写）。
"""

from __future__ import annotations

import hashlib
from pathlib import Path
from typing import Any, Mapping, Optional

from app.core.verify import (
    ProbeResult,
    ToolOutcome,
    VerificationResult,
    VerificationSpec,
    verify_side_effect,
)

FILE_WRITE_SPEC = VerificationSpec(
    tool="file_write",
    mode="write",
    probe_label="file_read_back",
    note="写后只读回读：路径存在、大小一致、mode=w 时内容哈希一致",
)

# 第一批只接 file_write；消息发送/任务创建/DB 写按设计逐步注册
POLICIES: dict[str, VerificationSpec] = {
    FILE_WRITE_SPEC.tool: FILE_WRITE_SPEC,
}


def _result_data(data: Any) -> Mapping[str, Any]:
    return data if isinstance(data, Mapping) else {}


def _expected_size(data: Mapping[str, Any]) -> Optional[int]:
    value = data.get("size")
    return value if isinstance(value, int) and value >= 0 else None


def _read_back(path: Path, content: str, mode: str, expected_size: Optional[int]) -> ProbeResult:
    """只读回读：存在性 → 大小 → (mode=w) 内容一致。"""
    if not path.is_file():
        return ProbeResult(False, {"path": str(path)}, "回读失败：文件不存在")

    actual_size = path.stat().st_size
    evidence: dict[str, Any] = {
        "path": str(path),
        "expected_size": expected_size,
        "actual_size": actual_size,
        "mode": mode,
    }
    if expected_size is not None and actual_size != expected_size:
        return ProbeResult(False, evidence, f"回读大小不一致（{actual_size} != {expected_size}）")

    if mode == "w":
        expected = content.encode("utf-8")
        actual = path.read_bytes()
        if actual != expected:
            return ProbeResult(False, evidence, "回读内容与写入内容不一致")
        evidence["sha256_prefix"] = hashlib.sha256(actual).hexdigest()[:16]
    elif mode == "a":
        # 追加模式没有写入前内容基线，只校验存在与回报大小；不猜内容
        evidence["append_checked"] = "size_only"
    else:
        return ProbeResult(False, evidence, f"未知写入模式：{mode}")

    return ProbeResult(True, evidence, "回读一致")


def verify_tool_result(
    tool: str,
    ok: bool,
    message: str,
    data: Any,
    call_args: Mapping[str, Any],
) -> Optional[VerificationResult]:
    """对一次工具结果做写后校验；未注册工具返回 None（调用方不改变行为）。"""
    spec = POLICIES.get(tool)
    if spec is None:
        return None

    outcome = ToolOutcome(ok=ok, error=None if ok else (message or None), data=data)
    if not ok:
        # 工具已失败：直接失败，且不调用探针（避免二次副作用）
        return verify_side_effect(spec, outcome, probe=None)

    payload = _result_data(data)
    path_value = payload.get("path")
    if not isinstance(path_value, str) or not path_value.strip():
        return VerificationResult(
            tool,
            "unverified",
            "file_write 未返回回读路径，无法确认落盘",
        )

    content = str(call_args.get("content") or "")
    mode = str(call_args.get("mode") or "w")
    expected_size = _expected_size(payload)
    path = Path(path_value)

    return verify_side_effect(
        spec,
        outcome,
        probe=lambda: _read_back(path, content, mode, expected_size),
    )