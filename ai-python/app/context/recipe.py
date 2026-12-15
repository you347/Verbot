"""上下文配方（Context Recipe）：分区 manifest 与可复现的 recipe hash。

依据 ``doc/电子规划/ag/design/CLC-R1-升级修复/03-上下文配方与交接契约.md`` §3。

边界
----
- 纯模块：不读 ``app.core.config``、不读文件、不调 LLM、不写 state/DB；
  分区内容与配置全部由调用方传入。
- manifest **只存元数据**：``section_id/position/source_kind/source_ref/trust/
  sha256/chars/est_tokens/included/omission_reason``；正文只在构建时参与
  ``section_hash`` 计算，不进入任何序列化结果。``est_tokens`` 由真实 Qwen tokenizer
  计量（``app.context.tokenizer``，缺词表回退 CJK 启发式）。
- hash 规范严格照 §3.3::

      section_hash = sha256(utf8(section_content))
      recipe_hash = sha256(utf8(
        "clc-recipe-v1\\n" +
        json.dumps(payload, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
      ))
      payload = {
        "model": model,
        "sections": [{"id": id, "position": position, "sha256": hash} ...],
        "total_chars": int,
        "config": {
          "context_recipe_version": 1,
          "tool_context_max_chars": int,
          "react_context_max_chars": int,
          "memory_recall_max_chars": int,
        },
      }

- ``run_id``/``created_at``/latency 等易变值不参与 hash；同一分区内容 + 同一顺序 +
  同一配置 = 同一 ``recipe_hash``。
- ``static_prefix_hash`` 只对 ``position=head`` 且 ``included=True`` 的连续前缀做
  同样的计算（在本模块中按 manifest 顺序从第一个 included 分区开始，遇到首个
  非 head 分区即停止）。
- 空分区不进入 ``sections``，进入 ``omitted`` 且 ``omission_reason="empty"``。
- 序列化后超过 32KB 时只保留聚合值 + warning（分区明细置空），不截断成不可解释
  的半份 manifest。manifest 不保存正文，因此该上限只约束元数据量。
"""

from __future__ import annotations

import hashlib
import json
import re
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field, replace
from typing import Any

from .compose import TRUST_LEVELS

#: recipe hash 前缀（§3.3 固定值；改动等于协议变更）。
RECIPE_HASH_PREFIX = "clc-recipe-v1\n"

#: 当前 recipe 协议版本（同时写入 manifest.version 与 hash 的 config）。
CONTEXT_RECIPE_VERSION = 1

#: 稳定分区位置（§3.2）。
SECTION_POSITIONS: tuple[str, ...] = ("head", "body", "tail")

#: manifest 序列化上限（§3.4：state 中只保留最近一次，≤32KB）。
DEFAULT_MANIFEST_MAX_BYTES = 32768

#: hash config 默认值；镜像 ``app.core.config`` 现有默认，但本模块**不读** config。
#: 集成层应显式传入真实配置；缺省值仅用于纯单测/未接线场景。
DEFAULT_RECIPE_CONFIG: dict[str, int] = {
    "context_recipe_version": CONTEXT_RECIPE_VERSION,
    "tool_context_max_chars": 4000,
    "react_context_max_chars": 60000,
    "memory_recall_max_chars": 1500,
}

_CONFIG_INT_KEYS: tuple[str, ...] = (
    "tool_context_max_chars",
    "react_context_max_chars",
    "memory_recall_max_chars",
)

_SHA256_RE = re.compile(r"^[0-9a-f]{64}$")


def estimate_tokens(text: str) -> int:
    """真实 token 数（Qwen tokenizer；``app.context.tokenizer``）。"""
    from app.context.tokenizer import count_text_tokens

    return count_text_tokens(text)


def section_hash(content: str) -> str:
    """``section_hash = sha256(utf8(section_content))``（§3.3）。"""
    return hashlib.sha256(str(content or "").encode("utf-8")).hexdigest()


@dataclass(frozen=True)
class ContextSection:
    """进入/未进入 prompt 的一个分区（只含元数据，不含正文）。"""

    section_id: str
    position: str
    source_kind: str
    source_ref: str
    trust: str
    sha256: str
    chars: int
    est_tokens: int
    included: bool
    omission_reason: str | None = None

    def to_dict(self) -> dict[str, Any]:
        return {
            "section_id": self.section_id,
            "position": self.position,
            "source_kind": self.source_kind,
            "source_ref": self.source_ref,
            "trust": self.trust,
            "sha256": self.sha256,
            "chars": self.chars,
            "est_tokens": self.est_tokens,
            "included": self.included,
            "omission_reason": self.omission_reason,
        }


@dataclass(frozen=True)
class ContextManifest:
    """一次上下文装配的元数据清单 + recipe hash（不含任何 prompt 正文）。"""

    version: int
    recipe_hash: str
    static_prefix_hash: str
    model: str
    sections: list[ContextSection]
    omitted: list[ContextSection]
    total_chars: int
    total_est_tokens: int
    warnings: list[str] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        return {
            "version": self.version,
            "recipe_hash": self.recipe_hash,
            "static_prefix_hash": self.static_prefix_hash,
            "model": self.model,
            "sections": [section.to_dict() for section in self.sections],
            "omitted": [section.to_dict() for section in self.omitted],
            "total_chars": self.total_chars,
            "total_est_tokens": self.total_est_tokens,
            "warnings": list(self.warnings),
        }

    def to_json(self) -> str:
        """稳定 JSON（排序键、紧凑分隔符；仅供存储/比较，不参与 recipe hash）。"""
        return json.dumps(
            self.to_dict(), ensure_ascii=False, sort_keys=True, separators=(",", ":")
        )

    def size_bytes(self) -> int:
        return len(self.to_json().encode("utf-8"))


def build_section(
    *,
    section_id: str,
    position: str,
    source_kind: str,
    source_ref: str,
    trust: str,
    content: str,
    included: bool = True,
    omission_reason: str | None = None,
) -> ContextSection:
    """由实际进入 prompt 的内容构建一个分区（唯一计算 ``sha256`` 的入口）。

    - 空/纯空白内容（``content.strip() == ""``）一律 ``included=False``，
      原因 ``empty``（§3.3：空 section 不进入 ``sections``）；
    - 预算裁剪掉的分区可传 ``included=False`` 与 ``omission_reason="budget"``，
      其 ``sha256`` 仍记录内容哈希，但不参与 recipe hash；
    - ``included=True`` 时忽略传入的 ``omission_reason``。
    """
    if not str(section_id or "").strip():
        raise ValueError("recipe: section_id must be non-empty")
    if position not in SECTION_POSITIONS:
        raise ValueError(f"recipe: unknown section position: {position!r}")
    if trust not in TRUST_LEVELS:
        raise ValueError(f"recipe: unknown context trust level: {trust!r}")

    text = str(content or "")
    chars = len(text)
    empty = not text.strip()
    if empty:
        included = False
        omission_reason = omission_reason or "empty"
    elif included:
        omission_reason = None
    elif not omission_reason:
        omission_reason = "omitted"

    return ContextSection(
        section_id=section_id,
        position=position,
        source_kind=source_kind,
        source_ref=source_ref,
        trust=trust,
        sha256=section_hash(text),
        chars=chars,
        est_tokens=estimate_tokens(text),
        included=included,
        omission_reason=omission_reason,
    )


def _normalize_config(config: Mapping[str, Any] | None) -> dict[str, int]:
    """只保留 §3.3 规定的四个 config 键，并做确定的 int 归一化。"""
    provided: Mapping[str, Any] = config or {}
    normalized: dict[str, int] = {}
    for key in _CONFIG_INT_KEYS:
        raw = provided.get(key, DEFAULT_RECIPE_CONFIG[key])
        if isinstance(raw, bool) or not isinstance(raw, int):
            try:
                raw = int(raw)
            except (TypeError, ValueError) as exc:
                raise ValueError(f"recipe: config {key} must be an int") from exc
        normalized[key] = int(raw)
    version_raw = provided.get(
        "context_recipe_version", DEFAULT_RECIPE_CONFIG["context_recipe_version"]
    )
    if isinstance(version_raw, bool) or not isinstance(version_raw, int):
        try:
            version_raw = int(version_raw)
        except (TypeError, ValueError) as exc:
            raise ValueError(
                "recipe: config context_recipe_version must be an int"
            ) from exc
    normalized["context_recipe_version"] = int(version_raw)
    return normalized


def _compute_recipe_hash(
    *,
    model: str,
    sections: Sequence[ContextSection],
    total_chars: int,
    config: Mapping[str, int],
) -> str:
    payload = {
        "model": model,
        "sections": [
            {
                "id": section.section_id,
                "position": section.position,
                "sha256": section.sha256,
            }
            for section in sections
        ],
        "total_chars": int(total_chars),
        "config": dict(config),
    }
    raw = RECIPE_HASH_PREFIX + json.dumps(
        payload, ensure_ascii=False, sort_keys=True, separators=(",", ":")
    )
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()


def _validate_section(section: ContextSection) -> None:
    if not str(section.section_id or "").strip():
        raise ValueError("recipe: section_id must be non-empty")
    if section.position not in SECTION_POSITIONS:
        raise ValueError(
            f"recipe: unknown section position: {section.position!r} "
            f"({section.section_id})"
        )
    if section.trust not in TRUST_LEVELS:
        raise ValueError(
            f"recipe: unknown context trust level: {section.trust!r} "
            f"({section.section_id})"
        )
    if int(section.chars) < 0:
        raise ValueError(f"recipe: negative chars for section {section.section_id}")
    if not _SHA256_RE.fullmatch(str(section.sha256 or "")):
        raise ValueError(
            f"recipe: invalid sha256 for section {section.section_id}"
        )


def _static_prefix(sections: Sequence[ContextSection]) -> list[ContextSection]:
    """included=head 的连续前缀（遇到首个非 head 分区停止）。"""
    prefix: list[ContextSection] = []
    for section in sections:
        if section.position != "head":
            break
        prefix.append(section)
    return prefix


def _dedupe(items: Sequence[str]) -> list[str]:
    merged: list[str] = []
    seen: set[str] = set()
    for item in items:
        if item not in seen:
            seen.add(item)
            merged.append(item)
    return merged


def build_manifest(
    sections: Sequence[ContextSection],
    model: str,
    config: Mapping[str, Any] | None = None,
    *,
    version: int = CONTEXT_RECIPE_VERSION,
    max_bytes: int = DEFAULT_MANIFEST_MAX_BYTES,
) -> ContextManifest:
    """构建 ``ContextManifest``；``sections`` 的顺序即实际 prompt 顺序（§3.3）。

    - 只对 ``included=True``（且 ``chars>0``）的分区计算 ``recipe_hash``；
      其余进入 ``omitted``（``included`` 却无内容的防御性分区以 ``empty`` 记录）；
    - ``total_chars`` / ``total_est_tokens`` 为 included 分区的逐项求和；
    - 序列化超过 ``max_bytes`` 时返回降级 manifest：``sections``/``omitted``
      置空、聚合值与 ``section_count``/``omitted_count`` 写入 warning；
    - 未做 include 判断的分区（如预算裁剪）不改变 ``recipe_hash``。
    """
    if not str(model or "").strip():
        raise ValueError("recipe: model must be non-empty")

    ordered = list(sections or ())
    seen_ids: set[str] = set()
    for section in ordered:
        _validate_section(section)
        if section.section_id in seen_ids:
            raise ValueError(f"recipe: duplicate section_id: {section.section_id}")
        seen_ids.add(section.section_id)

    warnings: list[str] = []
    included: list[ContextSection] = []
    omitted: list[ContextSection] = []
    for section in ordered:
        if section.included and int(section.chars) <= 0:
            warnings.append(
                f"recipe: section {section.section_id} marked included but empty; "
                "moved to omitted"
            )
            omitted.append(replace(section, included=False, omission_reason="empty"))
        elif section.included:
            included.append(section)
        else:
            omitted.append(section)

    normalized_config = _normalize_config(config)
    total_chars = sum(int(section.chars) for section in included)
    total_est_tokens = sum(int(section.est_tokens) for section in included)
    recipe_hash = _compute_recipe_hash(
        model=model,
        sections=included,
        total_chars=total_chars,
        config=normalized_config,
    )
    prefix = _static_prefix(included)
    static_prefix_hash = _compute_recipe_hash(
        model=model,
        sections=prefix,
        total_chars=sum(int(section.chars) for section in prefix),
        config=normalized_config,
    )

    manifest = ContextManifest(
        version=int(version),
        recipe_hash=recipe_hash,
        static_prefix_hash=static_prefix_hash,
        model=model,
        sections=included,
        omitted=omitted,
        total_chars=total_chars,
        total_est_tokens=total_est_tokens,
        warnings=_dedupe(warnings),
    )
    return _bounded(manifest, max_bytes=max_bytes)


def _bounded(manifest: ContextManifest, *, max_bytes: int) -> ContextManifest:
    """保证序列化 ≤ ``max_bytes``：超限只丢明细，保留聚合与可解释 warning。"""
    limit = int(max_bytes)
    if limit <= 0:
        raise ValueError("recipe: max_bytes must be positive")
    if manifest.size_bytes() <= limit:
        return manifest

    note = (
        f"manifest: serialized size {manifest.size_bytes()} bytes exceeds limit "
        f"{limit}; section detail dropped (section_count={len(manifest.sections)}, "
        f"omitted_count={len(manifest.omitted)}, total_chars={manifest.total_chars}, "
        f"total_est_tokens={manifest.total_est_tokens})"
    )
    degraded = replace(
        manifest,
        sections=[],
        omitted=[],
        warnings=_dedupe([*manifest.warnings, note]),
    )
    if degraded.size_bytes() <= limit:
        return degraded
    # warning 本身也可能超限：只保留聚合说明（仍然可解释，不是半份 manifest）。
    return replace(degraded, warnings=[note])


__all__ = [
    "CONTEXT_RECIPE_VERSION",
    "ContextManifest",
    "ContextSection",
    "DEFAULT_MANIFEST_MAX_BYTES",
    "DEFAULT_RECIPE_CONFIG",
    "RECIPE_HASH_PREFIX",
    "SECTION_POSITIONS",
    "build_manifest",
    "build_section",
    "estimate_tokens",
    "section_hash",
]
