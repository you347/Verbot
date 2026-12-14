"""Handoff Contract（交接契约）：有界、可校验、可幂等的纯数据结构。

依据 ``doc/电子规划/ag/design/CLC-R1-升级修复/03-上下文配方与交接契约.md`` §4。

边界
----
- 纯模块：不写数据库、不调 Java、不读 ``recovery``/``orchestrator``、不做 IO；
  只提供结构、归一化、校验、敏感扫描、序列化与 hash 计算。
- 只接状态与引用：不保存工具正文、完整对话、token、密钥、Authorization；
- 有界：序列化后 ≤16KB；字段级上限与 03 §4.1 一致；
- 不伪造完成：``done`` 项缺少 ``evidence_ref`` 时归一化为 ``undone``（降级，不丢弃）；
- ``handoff_hash = sha256(canonical contract)``：同一 payload 重复计算 hash 相同；
  Java 侧以 ``(task_id, run_id, handoff_hash)`` 做幂等去重（W0-B 冻结后接线）。
- ``next_action`` 只是建议，不是自动执行指令。
"""

from __future__ import annotations

import hashlib
import json
import math
import re
from collections.abc import Iterator, Mapping, Sequence
from dataclasses import dataclass, field, replace
from datetime import datetime
from typing import Any

from .security import scrub_secrets

#: 交接契约协议版本（§4.1）。
HANDOFF_CONTRACT_VERSION = 1

#: 序列化上限（§4.1/§6：context_handoff_max_bytes=16384）。
DEFAULT_HANDOFF_MAX_BYTES = 16384

#: 稳定 stage 枚举（§4.1/§4.2）。
HANDOFF_STAGES: tuple[str, ...] = (
    "planning",
    "executing",
    "waiting_input",
    "done",
    "failed",
    "stopped",
)

#: 字段级上限（§4.1）。
MAX_GOAL_CHARS = 1000
MAX_NEXT_ACTION_CHARS = 1000
MAX_ACCEPTANCE_ITEMS = 10
MAX_HARD_CONSTRAINT_ITEMS = 10
MAX_ITEM_TEXT_CHARS = 300
MAX_DONE_ITEMS = 20
MAX_UNDONE_ITEMS = 20
MAX_REFUTATION_ITEMS = 10

_SHA256_RE = re.compile(r"^[0-9a-f]{64}$")


class HandoffValidationError(ValueError):
    """交接契约不满足结构/上限/敏感信息约束（fail-closed，拒绝写入）。"""


@dataclass(frozen=True)
class HandoffDebt:
    """信息负债摘要（与 manifest/账本对齐，不含正文）。"""

    ratio: float = 0.0
    open_omissions: int = 0
    recipe_hash: str = ""

    def to_dict(self) -> dict[str, Any]:
        return {
            "ratio": self.ratio,
            "open_omissions": self.open_omissions,
            "recipe_hash": self.recipe_hash,
        }


@dataclass(frozen=True)
class HandoffItem:
    """已完成/未完成项；``evidence_ref`` 必须可定位（tool_result_events#id 等）。"""

    key: str
    summary: str
    evidence_ref: str | None = None

    def to_dict(self) -> dict[str, Any]:
        return {
            "key": self.key,
            "summary": self.summary,
            "evidence_ref": self.evidence_ref,
        }


@dataclass(frozen=True)
class HandoffRefutation:
    """被证伪的路径/结论（防止后续重复踩坑）。"""

    claim: str
    reason: str
    evidence_ref: str | None = None

    def to_dict(self) -> dict[str, Any]:
        return {
            "claim": self.claim,
            "reason": self.reason,
            "evidence_ref": self.evidence_ref,
        }


@dataclass(frozen=True, kw_only=True)
class HandoffContract:
    """任务中断/停止/完成时的有界交接状态（只含摘要与引用）。"""

    contract_version: int = HANDOFF_CONTRACT_VERSION
    task_id: int
    run_id: str
    session_id: str
    stage: str
    goal: str
    acceptance: list[str] = field(default_factory=list)
    hard_constraints: list[str] = field(default_factory=list)
    done: list[HandoffItem] = field(default_factory=list)
    undone: list[HandoffItem] = field(default_factory=list)
    refuted: list[HandoffRefutation] = field(default_factory=list)
    debt: HandoffDebt = field(default_factory=HandoffDebt)
    next_action: str = ""
    source_refs: list[str] = field(default_factory=list)
    created_at: str

    def to_dict(self) -> dict[str, Any]:
        return {
            "contract_version": self.contract_version,
            "task_id": self.task_id,
            "run_id": self.run_id,
            "session_id": self.session_id,
            "stage": self.stage,
            "goal": self.goal,
            "acceptance": list(self.acceptance),
            "hard_constraints": list(self.hard_constraints),
            "done": [item.to_dict() for item in self.done],
            "undone": [item.to_dict() for item in self.undone],
            "refuted": [item.to_dict() for item in self.refuted],
            "debt": self.debt.to_dict(),
            "next_action": self.next_action,
            "source_refs": list(self.source_refs),
            "created_at": self.created_at,
        }

    def to_canonical_json(self) -> str:
        """规范化 JSON：排序键、紧凑分隔符、保留非 ASCII（Java 侧须同算法）。"""
        return json.dumps(
            self.to_dict(), ensure_ascii=False, sort_keys=True, separators=(",", ":")
        )

    def size_bytes(self) -> int:
        return len(self.to_canonical_json().encode("utf-8"))


def _has_evidence(value: str | None) -> bool:
    return bool(str(value or "").strip())


def normalize_contract(contract: HandoffContract) -> HandoffContract:
    """归一化：``done`` 缺证据降级为 ``undone``；幂等（重复调用不再变化）。

    证据为 ``None``/空串/纯空白都视为缺失；缺失项保留顺序追加到 ``undone`` 末尾。
    """
    kept_done: list[HandoffItem] = []
    downgraded: list[HandoffItem] = []
    for item in contract.done:
        if _has_evidence(item.evidence_ref):
            kept_done.append(item)
        else:
            downgraded.append(replace(item, evidence_ref=None))
    if not downgraded:
        return contract
    return replace(
        contract,
        done=kept_done,
        undone=[*contract.undone, *downgraded],
    )


def _check_text(
    value: Any,
    name: str,
    limit: int,
    *,
    allow_empty: bool = True,
) -> None:
    if not isinstance(value, str):
        raise HandoffValidationError(f"handoff: {name} must be a string")
    if not allow_empty and not value.strip():
        raise HandoffValidationError(f"handoff: {name} must be non-empty")
    if len(value) > limit:
        raise HandoffValidationError(
            f"handoff: {name} exceeds {limit} chars ({len(value)})"
        )


def _check_items(
    items: Sequence[Any],
    name: str,
    limit: int,
    *,
    item_type: type,
) -> None:
    if not isinstance(items, (list, tuple)):
        raise HandoffValidationError(f"handoff: {name} must be a list")
    if len(items) > limit:
        raise HandoffValidationError(
            f"handoff: {name} exceeds {limit} items ({len(items)})"
        )
    for position, item in enumerate(items):
        if not isinstance(item, item_type):
            raise HandoffValidationError(
                f"handoff: {name}[{position}] must be {item_type.__name__}"
            )


def _check_evidence_ref(value: Any, name: str) -> None:
    if value is None:
        return
    _check_text(value, name, 512)


def _validate_created_at(value: str) -> None:
    _check_text(value, "created_at", 64, allow_empty=False)
    try:
        datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError as exc:
        raise HandoffValidationError(
            "handoff: created_at must be an ISO 8601 timestamp"
        ) from exc


def validate_contract(
    contract: HandoffContract,
    *,
    max_bytes: int = DEFAULT_HANDOFF_MAX_BYTES,
) -> None:
    """结构/上限/大小校验；失败抛 ``HandoffValidationError``。

    该函数不修改契约，也不做 ``done`` 降级（请先调用 :func:`normalize_contract`
    或 :func:`prepare_contract`）。
    """
    if not isinstance(contract, HandoffContract):
        raise HandoffValidationError("handoff: contract must be HandoffContract")
    if contract.contract_version != HANDOFF_CONTRACT_VERSION:
        raise HandoffValidationError(
            f"handoff: unsupported contract_version {contract.contract_version!r}"
        )
    if (
        not isinstance(contract.task_id, int)
        or isinstance(contract.task_id, bool)
        or contract.task_id <= 0
    ):
        raise HandoffValidationError("handoff: task_id must be a positive int")
    _check_text(contract.run_id, "run_id", 128)
    _check_text(contract.session_id, "session_id", 128)
    if contract.stage not in HANDOFF_STAGES:
        raise HandoffValidationError(f"handoff: unknown stage {contract.stage!r}")
    _check_text(contract.goal, "goal", MAX_GOAL_CHARS)
    _check_text(contract.next_action, "next_action", MAX_NEXT_ACTION_CHARS)

    _check_items(
        contract.acceptance, "acceptance", MAX_ACCEPTANCE_ITEMS, item_type=str
    )
    for position, text in enumerate(contract.acceptance):
        _check_text(text, f"acceptance[{position}]", MAX_ITEM_TEXT_CHARS)
    _check_items(
        contract.hard_constraints,
        "hard_constraints",
        MAX_HARD_CONSTRAINT_ITEMS,
        item_type=str,
    )
    for position, text in enumerate(contract.hard_constraints):
        _check_text(text, f"hard_constraints[{position}]", MAX_ITEM_TEXT_CHARS)

    _check_items(contract.done, "done", MAX_DONE_ITEMS, item_type=HandoffItem)
    for position, item in enumerate(contract.done):
        _check_text(item.key, f"done[{position}].key", MAX_ITEM_TEXT_CHARS)
        _check_text(
            item.summary,
            f"done[{position}].summary",
            MAX_ITEM_TEXT_CHARS,
            allow_empty=False,
        )
        _check_evidence_ref(item.evidence_ref, f"done[{position}].evidence_ref")
        if not _has_evidence(item.evidence_ref):
            raise HandoffValidationError(
                f"handoff: done[{position}] requires evidence_ref "
                "(normalize the contract first)"
            )
    _check_items(contract.undone, "undone", MAX_UNDONE_ITEMS, item_type=HandoffItem)
    for position, item in enumerate(contract.undone):
        _check_text(item.key, f"undone[{position}].key", MAX_ITEM_TEXT_CHARS)
        _check_text(
            item.summary,
            f"undone[{position}].summary",
            MAX_ITEM_TEXT_CHARS,
            allow_empty=False,
        )
        _check_evidence_ref(item.evidence_ref, f"undone[{position}].evidence_ref")

    _check_items(
        contract.refuted, "refuted", MAX_REFUTATION_ITEMS, item_type=HandoffRefutation
    )
    for position, item in enumerate(contract.refuted):
        _check_text(item.claim, f"refuted[{position}].claim", MAX_ITEM_TEXT_CHARS)
        _check_text(item.reason, f"refuted[{position}].reason", MAX_ITEM_TEXT_CHARS)
        _check_evidence_ref(item.evidence_ref, f"refuted[{position}].evidence_ref")

    if not isinstance(contract.debt, HandoffDebt):
        raise HandoffValidationError("handoff: debt must be HandoffDebt")
    ratio = contract.debt.ratio
    if (
        isinstance(ratio, bool)
        or not isinstance(ratio, (int, float))
        or not math.isfinite(float(ratio))
        or not 0.0 <= float(ratio) <= 1.0
    ):
        raise HandoffValidationError("handoff: debt.ratio must be within [0, 1]")
    if (
        not isinstance(contract.debt.open_omissions, int)
        or isinstance(contract.debt.open_omissions, bool)
        or contract.debt.open_omissions < 0
    ):
        raise HandoffValidationError(
            "handoff: debt.open_omissions must be a non-negative int"
        )
    recipe_hash = contract.debt.recipe_hash
    if not isinstance(recipe_hash, str):
        raise HandoffValidationError("handoff: debt.recipe_hash must be a string")
    if recipe_hash and not _SHA256_RE.fullmatch(recipe_hash):
        raise HandoffValidationError(
            "handoff: debt.recipe_hash must be a 64-char lowercase sha256 or empty"
        )

    if not isinstance(contract.source_refs, (list, tuple)):
        raise HandoffValidationError("handoff: source_refs must be a list")
    for position, ref in enumerate(contract.source_refs):
        _check_text(
            ref, f"source_refs[{position}]", 1000, allow_empty=False
        )

    _validate_created_at(contract.created_at)

    size = contract.size_bytes()
    if size > int(max_bytes):
        raise HandoffValidationError(
            f"handoff: serialized contract is {size} bytes, exceeds {int(max_bytes)}"
        )


def _iter_text_fields(contract: HandoffContract) -> Iterator[tuple[str, str]]:
    """枚举所有需要做敏感扫描的字符串字段（名称 → 值；不包含数字字段）。"""
    yield "run_id", contract.run_id
    yield "session_id", contract.session_id
    yield "stage", contract.stage
    yield "goal", contract.goal
    for position, text in enumerate(contract.acceptance):
        yield f"acceptance[{position}]", text
    for position, text in enumerate(contract.hard_constraints):
        yield f"hard_constraints[{position}]", text
    for position, item in enumerate(contract.done):
        yield f"done[{position}].key", item.key
        yield f"done[{position}].summary", item.summary
        yield f"done[{position}].evidence_ref", item.evidence_ref or ""
    for position, item in enumerate(contract.undone):
        yield f"undone[{position}].key", item.key
        yield f"undone[{position}].summary", item.summary
        yield f"undone[{position}].evidence_ref", item.evidence_ref or ""
    for position, item in enumerate(contract.refuted):
        yield f"refuted[{position}].claim", item.claim
        yield f"refuted[{position}].reason", item.reason
        yield f"refuted[{position}].evidence_ref", item.evidence_ref or ""
    yield "debt.recipe_hash", contract.debt.recipe_hash
    yield "next_action", contract.next_action
    for position, ref in enumerate(contract.source_refs):
        yield f"source_refs[{position}]", ref
    yield "created_at", contract.created_at


def sensitive_findings(contract: HandoffContract) -> list[str]:
    """返回命中敏感信息扫描的字段路径（只回字段名，**不回值**，避免日志泄漏）。"""
    findings: list[str] = []
    for name, value in _iter_text_fields(contract):
        if not value:
            continue
        if scrub_secrets(value) != value:
            findings.append(name)
    return findings


def prepare_contract(
    contract: HandoffContract,
    *,
    max_bytes: int = DEFAULT_HANDOFF_MAX_BYTES,
) -> HandoffContract:
    """生产侧唯一入口：归一化 → 校验 → 敏感扫描 → 返回可提交的契约。

    任何一步失败都抛 :class:`HandoffValidationError`（fail-closed，拒绝写入）；
    成功返回归一化后的契约，调用方用 :func:`handoff_hash` 计算幂等键。
    """
    normalized = normalize_contract(contract)
    if len(normalized.undone) > MAX_UNDONE_ITEMS:
        raise HandoffValidationError(
            "handoff: undone exceeds "
            f"{MAX_UNDONE_ITEMS} items after done-without-evidence downgrade "
            f"({len(normalized.undone)})"
        )
    validate_contract(normalized, max_bytes=max_bytes)
    findings = sensitive_findings(normalized)
    if findings:
        raise HandoffValidationError(
            "handoff: sensitive data detected in: " + ", ".join(findings[:10])
        )
    return normalized


def handoff_hash(contract: HandoffContract) -> str:
    """``handoff_hash = sha256(utf8(canonical contract))``（§4.3）。"""
    return hashlib.sha256(
        contract.to_canonical_json().encode("utf-8")
    ).hexdigest()


def serialize_contract(
    contract: HandoffContract,
    *,
    prepare: bool = True,
    max_bytes: int = DEFAULT_HANDOFF_MAX_BYTES,
) -> str:
    """序列化为规范 JSON；``prepare=True`` 时先归一化/校验/敏感扫描。"""
    target = prepare_contract(contract, max_bytes=max_bytes) if prepare else contract
    return target.to_canonical_json()


def parse_contract(payload: Mapping[str, Any]) -> HandoffContract:
    """把 JSON 映射还原为契约（消费侧）；字段缺失/类型错误抛校验异常。

    只接受 03 §4.1 的已知字段；出现未知字段直接拒绝，避免把原始 trace 悄悄
    塞进 payload。数值/列表做浅层类型校验，最终仍应调用 :func:`prepare_contract`。
    """
    if not isinstance(payload, Mapping):
        raise HandoffValidationError("handoff: payload must be a mapping")
    known = set(HandoffContract.__dataclass_fields__)  # type: ignore[attr-defined]
    unknown = sorted(set(payload) - known)
    if unknown:
        raise HandoffValidationError(
            "handoff: unknown fields: " + ", ".join(unknown)
        )
    try:
        debt_payload = payload.get("debt") or {}
        if not isinstance(debt_payload, Mapping):
            raise HandoffValidationError("handoff: debt must be a mapping")
        contract = HandoffContract(
            contract_version=payload.get("contract_version", HANDOFF_CONTRACT_VERSION),
            task_id=payload["task_id"],
            run_id=payload.get("run_id", ""),
            session_id=payload.get("session_id", ""),
            stage=payload["stage"],
            goal=payload.get("goal", ""),
            acceptance=[str(item) for item in payload.get("acceptance") or []],
            hard_constraints=[
                str(item) for item in payload.get("hard_constraints") or []
            ],
            done=[
                HandoffItem(
                    key=str(item.get("key", "")),
                    summary=str(item.get("summary", "")),
                    evidence_ref=item.get("evidence_ref"),
                )
                for item in payload.get("done") or []
            ],
            undone=[
                HandoffItem(
                    key=str(item.get("key", "")),
                    summary=str(item.get("summary", "")),
                    evidence_ref=item.get("evidence_ref"),
                )
                for item in payload.get("undone") or []
            ],
            refuted=[
                HandoffRefutation(
                    claim=str(item.get("claim", "")),
                    reason=str(item.get("reason", "")),
                    evidence_ref=item.get("evidence_ref"),
                )
                for item in payload.get("refuted") or []
            ],
            debt=HandoffDebt(
                ratio=debt_payload.get("ratio", 0.0),
                open_omissions=debt_payload.get("open_omissions", 0),
                recipe_hash=str(debt_payload.get("recipe_hash", "")),
            ),
            next_action=payload.get("next_action", ""),
            source_refs=[str(item) for item in payload.get("source_refs") or []],
            created_at=payload.get("created_at", ""),
        )
    except (KeyError, TypeError, AttributeError) as exc:
        raise HandoffValidationError(
            f"handoff: malformed contract payload ({type(exc).__name__})"
        ) from exc
    validate_contract(contract)
    return contract


__all__ = [
    "DEFAULT_HANDOFF_MAX_BYTES",
    "HANDOFF_CONTRACT_VERSION",
    "HANDOFF_STAGES",
    "MAX_ACCEPTANCE_ITEMS",
    "MAX_DONE_ITEMS",
    "MAX_GOAL_CHARS",
    "MAX_HARD_CONSTRAINT_ITEMS",
    "MAX_ITEM_TEXT_CHARS",
    "MAX_NEXT_ACTION_CHARS",
    "MAX_REFUTATION_ITEMS",
    "MAX_UNDONE_ITEMS",
    "HandoffContract",
    "HandoffDebt",
    "HandoffItem",
    "HandoffRefutation",
    "HandoffValidationError",
    "handoff_hash",
    "normalize_contract",
    "parse_contract",
    "prepare_contract",
    "sensitive_findings",
    "serialize_contract",
    "validate_contract",
]
