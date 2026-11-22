"""按字符预算组装上下文（规则/目标文件/索引命中/调用方记忆片段）—— AG-2 §4.3。

顺序（高 → 低优先级；与卡 §4.3 一致）
------------------------------------
1. 显式规则（``RuleSource.kind == "explicit"``）
2. 最近 AGENTS.md（含根；``agents_md``，优先级随目录深度递增）
3. 项目规则（``project``）
4. 用户规则（``user``）
5. 目标文件 head（``target_paths``，走与索引相同的安全策略）
6. 索引命中（``search_index(query)``，去重目标文件）
7. 调用方注入的 memory snippets（本模块**不**读写记忆存储）

预算
----
- 字符近似（不引入 tokenizer）：预算计入标题/来源行/正文/分隔空行；
- 按顺序填充；超预算时截断当前块并停止追加，``ContextBundle.truncated=True``，
  被完全跳过的段落写入 ``warnings``；
- 每条进入 text 的块都有一条 citation（规则路径/目标相对路径/记忆来源）；
- 规则文本按优先级进入，预算不足时**高优先级优先保留**。

边界
----
- 不调 LLM/embedding、不读外部服务、不写 memory；仅可能读取 ``index.root``
  下的目标文件（只读、受限 head、敏感文件不读内容）；
- 不直接扫描工作区：索引与规则由调用方先构建/注入；
- 空工作区/空规则/空查询返回空 bundle，不抛异常。
"""

from __future__ import annotations

import os
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from .index import (
    DEFAULT_HEAD_CHARS,
    DEFAULT_MAX_FILES,
    DEFAULT_MAX_FILE_BYTES,
    DEFAULT_MAX_HEADINGS,
    WorkspaceIndex,
    build_index,
    read_path_entry,
    search_index,
)
from .rules import RuleBundle, discover_rules

DEFAULT_BUDGET_CHARS = 12000
_TRUNC_MARK = "\n…[truncated]"

_SECTION_BY_KIND: dict[str, str] = {
    "explicit": "显式规则",
    "agents_md": "AGENTS.md 规则",
    "project": "项目规则",
    "user": "用户规则",
}


@dataclass(frozen=True)
class MemorySnippet:
    """调用方注入的记忆片段（本模块只消费，不生产）。"""

    text: str
    source: str = ""


@dataclass
class ContextBundle:
    """组装结果：``text`` 注入 system/developer 段，``citations`` 供追溯。"""

    text: str = ""
    citations: list[str] = field(default_factory=list)
    truncated: bool = False
    warnings: list[str] = field(default_factory=list)

    @property
    def is_empty(self) -> bool:
        return not self.text

    def to_dict(self) -> dict[str, Any]:
        return {
            "text": self.text,
            "citations": list(self.citations),
            "truncated": self.truncated,
            "warnings": list(self.warnings),
        }


@dataclass(frozen=True)
class _Block:
    section: str
    citation: str
    body: str
    source_truncated: bool = False


def _merge_warnings(*groups: Sequence[str]) -> list[str]:
    merged: list[str] = []
    seen: set[str] = set()
    for group in groups:
        for warning in group or ():
            if warning not in seen:
                seen.add(warning)
                merged.append(warning)
    return merged


def _relativize(root: str, target: str | Path) -> str | None:
    """把目标路径规整为工作区相对 posix 路径；逃逸/非法返回 ``None``。"""
    raw = Path(str(target))
    if raw.is_absolute():
        try:
            relative = raw.resolve().relative_to(Path(root).resolve())
        except (OSError, ValueError):
            return None
        return relative.as_posix()
    normalized = Path(os.path.normpath(str(raw)))
    if normalized.is_absolute() or ".." in normalized.parts or not normalized.parts:
        return None
    return normalized.as_posix()


def _normalize_memory(
    item: Any, position: int
) -> tuple[MemorySnippet | None, str | None]:
    """把调用方注入项规整为 ``MemorySnippet``；不支持的类型返回 warning。"""
    if isinstance(item, MemorySnippet):
        snippet = item
    elif isinstance(item, str):
        snippet = MemorySnippet(text=item)
    elif isinstance(item, Mapping):
        text = item.get("text", item.get("content", ""))
        source = item.get("source", item.get("citation", ""))
        snippet = MemorySnippet(text=str(text or ""), source=str(source or ""))
    else:
        return None, (
            f"compose: unsupported memory snippet type at #{position}: "
            f"{type(item).__name__}"
        )
    if not snippet.text.strip():
        return None, f"compose: empty memory snippet skipped at #{position}"
    if not snippet.source.strip():
        snippet = MemorySnippet(text=snippet.text, source=f"memory:{position}")
    return snippet, None


def _rule_blocks(rules: RuleBundle | None) -> list[_Block]:
    """规则 → 块（按优先级降序；同层按 kind/path，保持确定性）。"""
    if rules is None:
        return []
    ordered = sorted(
        rules.sources, key=lambda source: (-source.priority, source.kind, source.path)
    )
    blocks: list[_Block] = []
    for source in ordered:
        if not source.text.strip():
            continue
        section = _SECTION_BY_KIND.get(source.kind, source.kind)
        blocks.append(
            _Block(
                section=section,
                citation=source.path,
                body=source.text,
                source_truncated=source.truncated,
            )
        )
    return blocks


def _target_blocks(
    index: WorkspaceIndex | None,
    target_paths: Sequence[str | Path],
    warnings: list[str],
) -> tuple[list[_Block], set[str]]:
    """目标文件 head → 块；返回 ``(blocks, 已包含的相对路径集合)``。"""
    blocks: list[_Block] = []
    included: set[str] = set()
    if not target_paths:
        return blocks, included
    if index is None or not index.root:
        warnings.append(
            "compose: target files skipped (no workspace index supplied): "
            + ", ".join(str(item) for item in target_paths)
        )
        return blocks, included

    for raw in target_paths:
        relative = _relativize(index.root, raw)
        if relative is None:
            warnings.append(f"compose: target outside workspace skipped: {raw}")
            continue
        if relative in included:
            continue
        entry = index.lookup(relative)
        if entry is None:
            entry = read_path_entry(
                index.root,
                relative,
                max_file_bytes=DEFAULT_MAX_FILE_BYTES,
                head_chars=DEFAULT_HEAD_CHARS,
                max_headings=DEFAULT_MAX_HEADINGS,
            )
        if entry is None:
            warnings.append(f"compose: target not readable/skipped: {relative}")
            continue
        if entry.sensitive:
            warnings.append(f"compose: sensitive target not included: {relative}")
            continue
        if entry.binary:
            warnings.append(f"compose: binary target not included: {relative}")
            continue
        if not entry.head.strip():
            warnings.append(f"compose: empty target not included: {relative}")
            continue
        included.add(relative)
        blocks.append(
            _Block(
                section="目标文件",
                citation=relative,
                body=entry.head,
                source_truncated=entry.truncated,
            )
        )
    return blocks, included


def _hit_blocks(
    index: WorkspaceIndex | None,
    query: str,
    excluded: set[str],
    max_index_hits: int,
    warnings: list[str],
) -> list[_Block]:
    """索引命中 → 块（去重目标文件、敏感/二进制/空 head 跳过）。"""
    if index is None or not (query or "").strip() or max_index_hits <= 0:
        return []
    blocks: list[_Block] = []
    for hit in search_index(index, query, limit=max_index_hits):
        if hit.path in excluded:
            continue
        if not hit.head.strip():
            continue
        entry = index.lookup(hit.path)
        if entry is not None and entry.sensitive:
            continue
        blocks.append(
            _Block(
                section="索引命中",
                citation=hit.path,
                body=hit.head,
                source_truncated=bool(entry.truncated) if entry is not None else False,
            )
        )
    return blocks


def _memory_blocks(
    memory_snippets: Sequence[Any],
    warnings: list[str],
) -> list[_Block]:
    blocks: list[_Block] = []
    for position, item in enumerate(memory_snippets, start=1):
        snippet, warning = _normalize_memory(item, position)
        if warning:
            warnings.append(warning)
        if snippet is None:
            continue
        blocks.append(
            _Block(
                section="记忆片段",
                citation=snippet.source,
                body=snippet.text,
            )
        )
    return blocks


def _assemble(
    blocks: Sequence[_Block],
    budget_chars: int,
) -> tuple[str, list[str], bool, list[str]]:
    """按预算渲染块；返回 ``(text, citations, truncated, warnings)``。"""
    budget = max(0, int(budget_chars))
    parts: list[str] = []
    citations: list[str] = []
    compose_warnings: list[str] = []
    omitted: list[str] = []
    used = 0
    budget_truncated = False
    source_truncated = False

    for block in blocks:
        header = f"## {block.section}\n来源: {block.citation}\n"
        rendered = f"{header}{block.body}\n\n"
        remaining = budget - used

        if remaining <= 0:
            budget_truncated = True
            omitted.append(f"{block.section}:{block.citation}")
            continue

        if len(rendered) <= remaining:
            parts.append(rendered)
            used += len(rendered)
            citations.append(block.citation)
            source_truncated = source_truncated or block.source_truncated
            continue

        body_budget = remaining - len(header) - len(_TRUNC_MARK) - 2
        if body_budget <= 0:
            budget_truncated = True
            omitted.append(f"{block.section}:{block.citation}")
            continue

        parts.append(f"{header}{block.body[:body_budget]}{_TRUNC_MARK}\n\n")
        used += remaining
        citations.append(block.citation)
        source_truncated = source_truncated or block.source_truncated
        budget_truncated = True
        omitted.append(f"{block.section}:{block.citation} (partial)")

    if budget_truncated:
        detail = ", ".join(omitted[:5])
        if len(omitted) > 5:
            detail += f", …(+{len(omitted) - 5})"
        compose_warnings.append(
            f"compose: char budget {budget} reached; truncated/omitted: {detail}"
        )

    return "".join(parts), citations, budget_truncated or source_truncated, compose_warnings


def compose_context(
    *,
    rules: RuleBundle | None = None,
    index: WorkspaceIndex | None = None,
    query: str = "",
    target_paths: Sequence[str | Path] = (),
    memory_snippets: Sequence[Any] = (),
    budget_chars: int = DEFAULT_BUDGET_CHARS,
    max_index_hits: int = 5,
) -> ContextBundle:
    """组装 ``ContextBundle``（顺序/预算见模块 docstring）。

    ``memory_snippets`` 只由调用方注入：``str``、``MemorySnippet`` 或
    ``{"text"/"content": ..., "source"/"citation": ...}`` 映射；空文本跳过并记 warning。
    ``rules``/``index`` 为空或 ``None`` 时返回空 bundle（附各自 warnings），不抛异常。
    """
    warnings: list[str] = []
    if rules is not None:
        warnings.extend(rules.warnings)
    if index is not None:
        warnings.extend(index.warnings)

    blocks: list[_Block] = []
    blocks.extend(_rule_blocks(rules))
    target_blocks, included_targets = _target_blocks(index, target_paths, warnings)
    blocks.extend(target_blocks)
    blocks.extend(
        _hit_blocks(index, query, included_targets, max_index_hits, warnings)
    )
    blocks.extend(_memory_blocks(memory_snippets, warnings))

    text, citations, truncated, compose_warnings = _assemble(blocks, budget_chars)
    return ContextBundle(
        text=text,
        citations=citations,
        truncated=truncated,
        warnings=_merge_warnings(warnings, compose_warnings),
    )


def collect_context(
    *,
    workspace_root: str | Path,
    input_text: str = "",
    target_paths: Sequence[str | Path] = (),
    user_rules_path: str | Path | None = None,
    memory_snippets: Sequence[Any] = (),
    budget_chars: int = DEFAULT_BUDGET_CHARS,
    max_files: int = DEFAULT_MAX_FILES,
    max_file_bytes: int = DEFAULT_MAX_FILE_BYTES,
    ignore: Iterable[str] | None = None,
) -> ContextBundle:
    """面向 orchestrator 的一站式入口：发现规则 → 建索引 → 组装。

    这是 G-A2 hook 建议直接调用的函数（见报告 §hook 规格）。任何一步失败都
    **只降级为 warning**（返回剩余可用内容或空 bundle），绝不阻断任务：
    工作区不存在时 ``discover_rules`` 自行 warning、``build_index`` 抛
    ``ValueError`` 在此被捕获。

    只在 ``index.root`` 内做只读访问；不调 LLM/embedding、不读外部服务。
    """
    degradation_warnings: list[str] = []
    rules: RuleBundle | None = None
    index: WorkspaceIndex | None = None

    try:
        rules = discover_rules(
            workspace_root,
            target_paths=target_paths,
            user_rules_path=user_rules_path,
        )
    except Exception as exc:  # noqa: BLE001 - 规则失败只降级，不阻断任务
        degradation_warnings.append(
            f"context: rule discovery failed ({type(exc).__name__})"
        )

    try:
        index = build_index(
            workspace_root,
            max_files=max_files,
            max_file_bytes=max_file_bytes,
            ignore=ignore,
        )
    except Exception as exc:  # noqa: BLE001 - 索引失败只降级，不阻断任务
        degradation_warnings.append(f"context: index build failed ({type(exc).__name__})")

    bundle = compose_context(
        rules=rules,
        index=index,
        query=input_text,
        target_paths=target_paths,
        memory_snippets=memory_snippets,
        budget_chars=budget_chars,
    )
    bundle.warnings = _merge_warnings(degradation_warnings, bundle.warnings)
    return bundle


__all__ = [
    "ContextBundle",
    "DEFAULT_BUDGET_CHARS",
    "MemorySnippet",
    "collect_context",
    "compose_context",
]