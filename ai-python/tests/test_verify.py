"""本文件用途：SE 写后校验纯核心（app/core/verify.py）单测。

覆盖：
- 只读工具跳过；写/外部动作缺探针 → unverified（工具自报成功不算完成）；
- 工具自报失败优先（不调探针，避免二次副作用）；
- 探针通过/未通过/抛异常三态；探针返回 bool/Mapping/ProbeResult 归一化；
- decide_completion 聚合：任一 failed/unverified 阻断「完成」；
- 策略注册表重复注册保护。

全是纯函数用例：零网络、零 LLM、零文件 IO；探针为注入的假函数。
"""

from __future__ import annotations

import pytest

from app.core.verify import (
    ProbeResult,
    ToolOutcome,
    VerificationResult,
    VerificationSpec,
    decide_completion,
    get_policy,
    outcome_from_mapping,
    register_policy,
    verify_side_effect,
)

READ_SPEC = VerificationSpec(tool="file_search", mode="read_only")
WRITE_SPEC = VerificationSpec(tool="file_write", mode="write", probe_label="file_read_back")
EXTERNAL_SPEC = VerificationSpec(tool="notify", mode="external", probe_label="send_record")


def test_read_only_is_skipped_and_does_not_block_completion() -> None:
    result = verify_side_effect(READ_SPEC, ToolOutcome(ok=True, data="hits"))
    assert result.status == "skipped"
    assert result.blocks_completion is False
    assert decide_completion([result]).completed is True


def test_write_success_without_probe_is_unverified_and_blocks_completion() -> None:
    result = verify_side_effect(WRITE_SPEC, ToolOutcome(ok=True))
    assert result.status == "unverified"
    assert result.blocks_completion is True
    decision = decide_completion([result])
    assert decision.completed is False
    assert decision.blockers == (result,)
    assert "file_write:unverified" in decision.summary


def test_tool_reported_failure_wins_and_probe_is_not_called() -> None:
    called = {"n": 0}

    def probe() -> bool:
        called["n"] += 1
        return True

    result = verify_side_effect(
        EXTERNAL_SPEC, ToolOutcome(ok=False, error="send rejected"), probe
    )
    assert result.status == "failed"
    assert "工具自报失败" in result.reason
    assert called["n"] == 0  # 失败结果不再触发探针（避免二次副作用）


def test_probe_true_verifies_write() -> None:
    result = verify_side_effect(WRITE_SPEC, ToolOutcome(ok=True), lambda: True)
    assert result.status == "verified"
    assert result.verified is True
    assert result.blocks_completion is False


def test_probe_false_marks_failed() -> None:
    result = verify_side_effect(WRITE_SPEC, ToolOutcome(ok=True), lambda: False)
    assert result.status == "failed"
    assert result.blocks_completion is True


def test_probe_mapping_and_probe_result_are_normalized() -> None:
    via_mapping = verify_side_effect(
        WRITE_SPEC,
        ToolOutcome(ok=True),
        lambda: {"ok": True, "evidence": {"read_back_bytes": 12}, "reason": "回读一致"},
    )
    assert via_mapping.status == "verified"
    assert via_mapping.evidence == {"read_back_bytes": 12}
    assert via_mapping.reason == "回读一致"

    via_dataclass = verify_side_effect(
        WRITE_SPEC,
        ToolOutcome(ok=True),
        lambda: ProbeResult(ok=True, evidence={"row": 1}),
    )
    assert via_dataclass.status == "verified"


def test_probe_exception_is_conservative_unverified() -> None:
    def probe() -> bool:
        raise RuntimeError("db unavailable")

    result = verify_side_effect(WRITE_SPEC, ToolOutcome(ok=True), probe)
    assert result.status == "unverified"
    assert "RuntimeError" in result.reason
    assert result.blocks_completion is True


def test_outcome_from_mapping_never_defaults_to_success() -> None:
    assert outcome_from_mapping({"success": True}).ok is True
    assert outcome_from_mapping({"ok": False, "error_msg": "boom"}).error == "boom"
    assert outcome_from_mapping({"message": "no boolean flag"}).ok is False
    assert outcome_from_mapping({"ok": "true"}).ok is False  # 宽松字符串不当成功


def test_decide_completion_requires_all_side_effects_verified() -> None:
    verified = VerificationResult("notify", "verified")
    unverified = VerificationResult("file_write", "unverified", "no probe")
    skipped = VerificationResult("file_read", "skipped")
    assert decide_completion([verified, skipped]).completed is True
    decision = decide_completion([verified, unverified])
    assert decision.completed is False
    assert decision.blockers == (unverified,)


def test_policy_registry_guards_duplicate_registration() -> None:
    registry: dict[str, VerificationSpec] = {}
    register_policy(registry, WRITE_SPEC)
    assert get_policy(registry, "file_write") is WRITE_SPEC
    with pytest.raises(ValueError):
        register_policy(registry, WRITE_SPEC)
    register_policy(registry, WRITE_SPEC, replace=True)
    assert get_policy(registry, "missing") is None

def test_async_probe_verified_and_failed() -> None:
    import asyncio

    from app.core.verify import verify_side_effect_async

    async def ok_probe() -> bool:
        return True

    async def bad_probe() -> bool:
        return False

    assert asyncio.run(verify_side_effect_async(WRITE_SPEC, ToolOutcome(ok=True), ok_probe)).status == "verified"
    assert asyncio.run(verify_side_effect_async(WRITE_SPEC, ToolOutcome(ok=True), bad_probe)).status == "failed"


def test_async_probe_timeout_is_unverified() -> None:
    import asyncio

    from app.core.verify import verify_side_effect_async

    async def slow_probe() -> bool:
        await asyncio.sleep(0.3)
        return True

    result = asyncio.run(
        verify_side_effect_async(WRITE_SPEC, ToolOutcome(ok=True), slow_probe, timeout_seconds=0.05)
    )
    assert result.status == "unverified"
    assert "超时" in result.reason
