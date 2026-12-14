"""CLC-R1-C1：``app.context.handoff`` 纯模块测试（03 §4 / §5.2）。

覆盖：
- 契约字段齐全、序列化 ≤16KB、canonical JSON/hash 稳定；
- ``done`` 缺 ``evidence_ref`` 归一化为 ``undone``（证据为空/空白同样降级）；
- 敏感信息扫描命中即拒绝（异常信息只回字段名，不回密钥值）；
- ``handoff_hash`` 幂等：同 payload 重复计算 hash 相同，字段变化 hash 必变；
- 字段级上限/stage/时间/debt 校验、降级后超出 undone 上限明确拒绝；
- ``parse_contract`` 往返一致、未知字段拒绝（不接收原始 trace 形状的扩展字段）。

不写 DB、不调 Java、不联网；全部内存构造。
"""

from __future__ import annotations

import json

import pytest

from app.context.handoff import (
    DEFAULT_HANDOFF_MAX_BYTES,
    HANDOFF_CONTRACT_VERSION,
    HandoffContract,
    HandoffDebt,
    HandoffItem,
    HandoffRefutation,
    HandoffValidationError,
    handoff_hash,
    normalize_contract,
    parse_contract,
    prepare_contract,
    sensitive_findings,
    serialize_contract,
    validate_contract,
)

CREATED_AT = "2026-12-02T10:00:00Z"


def _contract(**overrides) -> HandoffContract:
    values: dict = {
        "task_id": 1001,
        "run_id": "11111111-1111-4111-8111-111111111111",
        "session_id": "sess-1",
        "stage": "waiting_input",
        "goal": "实现 CLC-R1-C1 纯模块",
        "acceptance": ["recipe hash 稳定", "handoff 有界"],
        "hard_constraints": ["不修改 orchestrator", "不写数据库"],
        "done": [
            HandoffItem(key="step1", summary="写 recipe.py", evidence_ref="task_step:1")
        ],
        "undone": [HandoffItem(key="step2", summary="写测试")],
        "refuted": [
            HandoffRefutation(
                claim="可以直接写库",
                reason="W0-B 尚未冻结，本轮只做纯模块",
                evidence_ref="report:CLC-R1-C1",
            )
        ],
        "debt": HandoffDebt(ratio=0.25, open_omissions=2, recipe_hash="a" * 64),
        "next_action": "运行定向 pytest",
        "source_refs": ["tool_result_events#12", "task_step:1", "output:3"],
        "created_at": CREATED_AT,
    }
    values.update(overrides)
    return HandoffContract(**values)


# 1) 结构与序列化 ----------------------------------------------------------


def test_contract_serialization_shape_and_budget():
    contract = _contract()
    payload = contract.to_dict()
    assert set(payload) == {
        "contract_version",
        "task_id",
        "run_id",
        "session_id",
        "stage",
        "goal",
        "acceptance",
        "hard_constraints",
        "done",
        "undone",
        "refuted",
        "debt",
        "next_action",
        "source_refs",
        "created_at",
    }
    assert payload["contract_version"] == HANDOFF_CONTRACT_VERSION == 1
    assert payload["debt"] == {"ratio": 0.25, "open_omissions": 2, "recipe_hash": "a" * 64}
    assert contract.size_bytes() <= DEFAULT_HANDOFF_MAX_BYTES
    assert contract.size_bytes() == len(contract.to_canonical_json().encode("utf-8"))

    canonical = contract.to_canonical_json()
    assert json.loads(canonical) == payload
    # sort_keys：acceptance 是首个键，且无多余空白。
    assert canonical.startswith('{"acceptance":')
    assert ": " not in canonical


def test_handoff_hash_is_sha256_of_canonical_json():
    contract = _contract()
    digest = handoff_hash(contract)
    assert len(digest) == 64
    import hashlib

    assert digest == hashlib.sha256(
        contract.to_canonical_json().encode("utf-8")
    ).hexdigest()


def test_handoff_hash_golden_sample():
    assert handoff_hash(_contract()) == (
        "53a1bbf8b848795d68f220fa7e31507d7555e2602746de3ffed4e11b2ede2f3b"
    )


# 2) done 证据降级 ---------------------------------------------------------


def test_done_without_evidence_is_downgraded_to_undone():
    contract = _contract(
        done=[
            HandoffItem(key="ok", summary="有证据", evidence_ref="task_step:2"),
            HandoffItem(key="no-evidence", summary="模型自述完成"),
            HandoffItem(key="blank-evidence", summary="空白证据", evidence_ref="   "),
        ],
        undone=[HandoffItem(key="pending", summary="待办")],
    )
    normalized = normalize_contract(contract)
    assert [item.key for item in normalized.done] == ["ok"]
    assert [item.key for item in normalized.undone] == [
        "pending",
        "no-evidence",
        "blank-evidence",
    ]
    assert normalized.undone[1].evidence_ref is None
    assert normalized.undone[2].evidence_ref is None

    prepared = prepare_contract(contract)
    assert prepared == normalized
    assert handoff_hash(prepared) == handoff_hash(normalize_contract(contract))


def test_validate_contract_rejects_done_without_evidence():
    contract = _contract(
        done=[HandoffItem(key="no-evidence", summary="模型自述完成")]
    )
    with pytest.raises(HandoffValidationError, match="requires evidence_ref"):
        validate_contract(contract)
    # prepare 先归一化，因此不抛错。
    prepared = prepare_contract(contract)
    assert prepared.done == []
    assert [item.key for item in prepared.undone] == ["step2", "no-evidence"]


def test_downgrade_overflowing_undone_is_rejected():
    contract = _contract(
        done=[HandoffItem(key="extra", summary="无证据完成")],
        undone=[
            HandoffItem(key=f"u{index}", summary=f"待办 {index}")
            for index in range(20)
        ],
    )
    with pytest.raises(HandoffValidationError, match="after done-without-evidence"):
        prepare_contract(contract)


# 3) 敏感信息 --------------------------------------------------------------


@pytest.mark.parametrize(
    ("overrides", "expected_field"),
    [
        (
            {"goal": "Authorization: Bearer abcdefghijklmnop"},
            "goal",
        ),
        (
            {
                "undone": [
                    HandoffItem(
                        key="leak",
                        summary="api_key: sk-abcdefgh12345678",
                    )
                ]
            },
            "undone[0].summary",
        ),
        (
            {
                "source_refs": [
                    "eyJhbGciOiJIUzI1NiJ9.eyJzdWIiOiIxIn0.abcdefghij"
                ]
            },
            "source_refs[0]",
        ),
        (
            {"next_action": "password=hunter2"},
            "next_action",
        ),
    ],
)
def test_sensitive_content_is_rejected(overrides, expected_field):
    contract = _contract(**overrides)
    assert expected_field in sensitive_findings(contract)
    with pytest.raises(HandoffValidationError) as excinfo:
        prepare_contract(contract)
    message = str(excinfo.value)
    assert "sensitive data detected" in message
    assert expected_field in message
    # 异常信息只含字段名，不回显密钥值。
    for secret_fragment in (
        "abcdefghijklmnop",
        "sk-abcdefgh12345678",
        "eyJhbGciOiJIUzI1NiJ9",
        "hunter2",
    ):
        assert secret_fragment not in message


def test_normal_contract_has_no_sensitive_findings():
    assert sensitive_findings(_contract()) == []


# 4) hash 幂等 -------------------------------------------------------------


def test_handoff_hash_is_idempotent_for_same_payload():
    first = _contract()
    second = _contract()
    assert handoff_hash(prepare_contract(first)) == handoff_hash(
        prepare_contract(second)
    )
    prepared = prepare_contract(first)
    assert prepare_contract(prepared) == prepared
    assert handoff_hash(prepare_contract(prepared)) == handoff_hash(prepared)


def test_handoff_hash_changes_when_content_changes():
    baseline = handoff_hash(_contract())
    changed = handoff_hash(_contract(goal="实现 CLC-R1-C1 纯模块（修订）"))
    assert changed != baseline


# 5) 上限与结构校验 --------------------------------------------------------


def test_serialized_contract_over_16kb_is_rejected():
    big_summary = "x" * 300
    contract = _contract(
        goal="g" * 1000,
        acceptance=[big_summary for _ in range(10)],
        hard_constraints=[big_summary for _ in range(10)],
        done=[
            HandoffItem(
                key=f"done-{index}",
                summary=big_summary,
                evidence_ref=f"task_step:{index}",
            )
            for index in range(20)
        ],
        undone=[
            HandoffItem(key=f"undone-{index}", summary=big_summary)
            for index in range(20)
        ],
        next_action="n" * 1000,
    )
    assert contract.size_bytes() > DEFAULT_HANDOFF_MAX_BYTES
    with pytest.raises(HandoffValidationError, match="exceeds 16384"):
        prepare_contract(contract)


@pytest.mark.parametrize(
    ("overrides", "match"),
    [
        ({"contract_version": 2}, "contract_version"),
        ({"task_id": 0}, "task_id"),
        ({"stage": "unknown"}, "stage"),
        ({"goal": "g" * 1001}, "goal"),
        ({"next_action": "n" * 1001}, "next_action"),
        (
            {"acceptance": ["a"] * 11},
            "acceptance",
        ),
        (
            {"hard_constraints": ["c"] * 11},
            "hard_constraints",
        ),
        (
            {
                "done": [
                    HandoffItem(
                        key=f"k{index}",
                        summary="s",
                        evidence_ref=f"task_step:{index}",
                    )
                    for index in range(21)
                ]
            },
            "done",
        ),
        (
            {"undone": [HandoffItem(key=f"u{index}", summary="s") for index in range(21)]},
            "undone",
        ),
        (
            {
                "refuted": [
                    HandoffRefutation(claim="c", reason="r") for _ in range(11)
                ]
            },
            "refuted",
        ),
        ({"created_at": "not-a-time"}, "created_at"),
        ({"debt": HandoffDebt(ratio=1.5)}, "debt.ratio"),
        ({"debt": HandoffDebt(open_omissions=-1)}, "open_omissions"),
        ({"debt": HandoffDebt(recipe_hash="not-a-hash")}, "recipe_hash"),
    ],
)
def test_contract_validation_limits(overrides, match):
    with pytest.raises(HandoffValidationError, match=match):
        prepare_contract(_contract(**overrides))


def test_contract_allows_empty_optional_debt_fields():
    contract = _contract(debt=HandoffDebt())
    prepared = prepare_contract(contract)
    assert prepared.debt.ratio == 0.0
    assert prepared.debt.recipe_hash == ""


# 6) 序列化/解析往返 -------------------------------------------------------


def test_parse_contract_roundtrip():
    prepared = prepare_contract(_contract())
    payload = json.loads(serialize_contract(prepared))
    parsed = parse_contract(payload)
    assert parsed == prepared
    assert handoff_hash(parsed) == handoff_hash(prepared)


def test_parse_contract_rejects_unknown_fields_and_missing_required():
    payload = json.loads(serialize_contract(_contract()))
    payload["raw_trace"] = "tool output body"
    with pytest.raises(HandoffValidationError, match="unknown fields"):
        parse_contract(payload)

    payload = json.loads(serialize_contract(_contract()))
    payload.pop("stage")
    with pytest.raises(HandoffValidationError):
        parse_contract(payload)
