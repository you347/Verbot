"""规则发现（AGENTS.md / 项目 .verbot/rules / 用户规则 / 显式 @rule）—— AG-2 §4.1。

优先级（高 → 低；冲突**不合并成一句话**，全部保留来源按优先级拼接）：

======  ========================================================  ==================
来源    路径（设计）                                                优先级
======  ========================================================  ==================
显式    调用方传入的 rule 文本或文件路径（@rule）                       400
AGENTS  工作区根 ``AGENTS.md`` + 目标路径祖先链上的 ``AGENTS.md``      300 + 目录深度
项目    ``<workspace>/.verbot/rules/*.md``                            200
用户    调用方传入的 ``user_rules_path``（不自动扫描 home）             100
======  ========================================================  ==================

约束
----
- 只读 UTF-8 文本；单文件字节上限（默认 64 KiB，可注入），超限截断并标记；
- 二进制 / 非 UTF-8 / 符号链接 / 敏感文件（``.env*``、``*.pem``、``credentials*`` …）
  一律跳过并写入 ``warnings``，**绝不读取内容**（显式路径同样拒绝）；
- 同层按文件路径排序（确定性）；规则只是文本，不解析、不执行其中的命令；
- 纯本地 IO（只读调用方给定路径），无网络、无 LLM、无第三方依赖。
"""

from __future__ import annotations

import os
from dataclasses import dataclass, field
from pathlib import Path
from typing import Iterable, Sequence

from .security import is_sensitive_filename, looks_binary

#: 规则文件名（Codex 约定）。
AGENTS_FILENAME = "AGENTS.md"
#: 项目规则目录（相对工作区根）。
PROJECT_RULES_REL = ".verbot/rules"
#: 单规则文件默认字节上限。
DEFAULT_MAX_RULE_BYTES = 64 * 1024

PRIORITY_EXPLICIT = 400
PRIORITY_AGENTS_BASE = 300
PRIORITY_PROJECT = 200
PRIORITY_USER = 100

#: 合法来源类型（``RuleSource.kind``）。
RULE_KINDS: tuple[str, ...] = ("explicit", "agents_md", "project", "user")


@dataclass(frozen=True)
class RuleSource:
    """一条已加载的规则来源（文本 + 元数据，按优先级参与组装）。"""

    kind: str
    path: str
    priority: int
    text: str
    truncated: bool = False

    def to_dict(self) -> dict[str, object]:
        return {
            "kind": self.kind,
            "path": self.path,
            "priority": self.priority,
            "text": self.text,
            "truncated": self.truncated,
        }


@dataclass
class RuleBundle:
    """规则发现结果。

    ``sources`` 已按 ``(-priority, kind, path)`` 排序（最高优先级在前），
    ``text_by_priority`` 直接对应拼接顺序；``warnings`` 记录缺失/截断/二进制/
    非 UTF-8/敏感文件跳过等非致命情况。
    """

    sources: list[RuleSource] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)

    @property
    def text_by_priority(self) -> list[str]:
        """按优先级从高到低排列的规则文本块。"""
        return [source.text for source in self.sources]

    @property
    def is_empty(self) -> bool:
        return not self.sources

    def to_dict(self) -> dict[str, object]:
        return {
            "sources": [source.to_dict() for source in self.sources],
            "text_by_priority": self.text_by_priority,
            "warnings": list(self.warnings),
        }


def _display(path: Path, root: Path | None) -> str:
    """用于 citation 的稳定展示路径（工作区内用相对 posix 路径）。"""
    if root is not None:
        try:
            return path.relative_to(root).as_posix()
        except ValueError:
            pass
    return path.as_posix()


def _read_rule_file(
    path: Path,
    *,
    display: str,
    max_bytes: int,
    warnings: list[str],
) -> tuple[str, bool] | None:
    """读取一个规则文件；失败时写 warning 并返回 ``None``。

    返回 ``(text, truncated)``。符号链接、敏感文件名、二进制、非 UTF-8 一律拒绝。
    """
    if is_sensitive_filename(path.name):
        warnings.append(f"rules: sensitive file refused: {display}")
        return None
    try:
        if path.is_symlink():
            warnings.append(f"rules: symlink skipped: {display}")
            return None
        with path.open("rb") as handle:
            raw = handle.read(max_bytes + 1)
    except OSError as exc:
        warnings.append(f"rules: unreadable file skipped: {display} ({type(exc).__name__})")
        return None

    truncated = len(raw) > max_bytes
    raw = raw[:max_bytes]
    if looks_binary(raw):
        warnings.append(f"rules: binary file skipped: {display}")
        return None
    try:
        text = raw.decode("utf-8-sig", errors="ignore" if truncated else "strict")
    except UnicodeDecodeError:
        warnings.append(f"rules: non-utf8 file skipped: {display}")
        return None
    if truncated:
        warnings.append(f"rules: truncated {display} at {max_bytes} bytes")
    if not text.strip():
        warnings.append(f"rules: empty file skipped: {display}")
        return None
    return text, truncated


def _source_from_file(
    path: Path,
    *,
    kind: str,
    priority: int,
    display: str,
    max_bytes: int,
    warnings: list[str],
) -> RuleSource | None:
    read = _read_rule_file(path, display=display, max_bytes=max_bytes, warnings=warnings)
    if read is None:
        return None
    text, truncated = read
    return RuleSource(
        kind=kind,
        path=display,
        priority=priority,
        text=text,
        truncated=truncated,
    )


def _explicit_sources(
    items: Iterable[str | Path],
    *,
    max_bytes: int,
    warnings: list[str],
) -> list[RuleSource]:
    """显式规则：路径存在且像单行路径 → 读文件；否则按内联文本处理。"""
    sources: list[RuleSource] = []
    inline_count = 0
    for item in items:
        if isinstance(item, Path):
            raw_text = str(item)
            is_path_hint = True
        else:
            raw_text = str(item)
            is_path_hint = False

        path_candidate: Path | None = None
        if is_path_hint or ("\n" not in raw_text and len(raw_text) <= 512):
            try:
                candidate = Path(raw_text).expanduser()
                if candidate.is_file():
                    path_candidate = candidate
            except (OSError, ValueError):
                path_candidate = None

        if path_candidate is not None:
            display = path_candidate.as_posix()
            source = _source_from_file(
                path_candidate,
                kind="explicit",
                priority=PRIORITY_EXPLICIT,
                display=display,
                max_bytes=max_bytes,
                warnings=warnings,
            )
            if source is not None:
                sources.append(source)
            continue

        inline_count += 1
        if not raw_text.strip():
            warnings.append(f"rules: empty explicit rule ignored: inline:{inline_count}")
            continue
        encoded = raw_text.encode("utf-8")
        truncated = len(encoded) > max_bytes
        text = encoded[:max_bytes].decode("utf-8", errors="ignore") if truncated else raw_text
        if truncated:
            warnings.append(f"rules: explicit rule truncated: inline:{inline_count}")
        sources.append(
            RuleSource(
                kind="explicit",
                path=f"inline:{inline_count}",
                priority=PRIORITY_EXPLICIT,
                text=text,
                truncated=truncated,
            )
        )
    return sources


def _agents_sources(
    root: Path,
    target_paths: Iterable[str | Path],
    *,
    max_bytes: int,
    warnings: list[str],
) -> list[RuleSource]:
    """扫描根 AGENTS.md + 每个目标路径祖先链上的 AGENTS.md（越近优先级越高，去重）。"""
    found: dict[str, Path] = {}

    root_agents = root / AGENTS_FILENAME
    if root_agents.is_file():
        found[root_agents.relative_to(root).as_posix()] = root_agents

    for raw in target_paths:
        target = Path(str(raw))
        try:
            if target.is_absolute():
                rel_target = target.resolve().relative_to(root)
            else:
                rel_target = Path(os.path.normpath(str(raw)))
        except (OSError, ValueError):
            warnings.append(f"rules: target outside workspace ignored: {raw}")
            continue
        if rel_target.is_absolute() or ".." in rel_target.parts:
            warnings.append(f"rules: target outside workspace ignored: {raw}")
            continue

        absolute_target = root / rel_target
        try:
            start = absolute_target if absolute_target.is_dir() else absolute_target.parent
        except OSError:
            start = absolute_target.parent
        try:
            start = start.resolve()
            start.relative_to(root)
        except (OSError, ValueError):
            warnings.append(f"rules: target outside workspace ignored: {raw}")
            continue

        current = start
        while True:
            candidate = current / AGENTS_FILENAME
            if candidate.is_file():
                display = candidate.relative_to(root).as_posix()
                found.setdefault(display, candidate)
            if current == root:
                break
            current = current.parent

    sources: list[RuleSource] = []
    for display in sorted(found):
        path = found[display]
        try:
            depth = len(path.parent.relative_to(root).parts)
        except ValueError:
            depth = 0
        source = _source_from_file(
            path,
            kind="agents_md",
            priority=PRIORITY_AGENTS_BASE + depth,
            display=display,
            max_bytes=max_bytes,
            warnings=warnings,
        )
        if source is not None:
            sources.append(source)
    return sources


def _is_link_dir(path: Path) -> bool:
    """符号链接或 Windows junction 目录（两者都不进入）。"""
    try:
        if path.is_symlink():
            return True
        is_junction = getattr(path, "is_junction", None)
        return bool(is_junction()) if callable(is_junction) else False
    except OSError:
        return False


def _project_sources(
    root: Path,
    *,
    max_bytes: int,
    warnings: list[str],
) -> list[RuleSource]:
    """读取 ``<workspace>/.verbot/rules/*.md``（同层按文件名排序）。"""
    rules_dir = root / PROJECT_RULES_REL
    if _is_link_dir(rules_dir):
        warnings.append(f"rules: project rules dir is a symlink, skipped: {PROJECT_RULES_REL}")
        return []
    if not rules_dir.is_dir():
        return []
    try:
        candidates = [
            path
            for path in rules_dir.iterdir()
            if path.is_file() and path.suffix.lower() == ".md"
        ]
    except OSError as exc:
        warnings.append(f"rules: project rules dir unreadable ({type(exc).__name__})")
        return []
    candidates.sort(key=lambda path: (path.name.lower(), path.name))

    sources: list[RuleSource] = []
    for path in candidates:
        display = path.relative_to(root).as_posix()
        source = _source_from_file(
            path,
            kind="project",
            priority=PRIORITY_PROJECT,
            display=display,
            max_bytes=max_bytes,
            warnings=warnings,
        )
        if source is not None:
            sources.append(source)
    return sources


def _user_sources(
    user_rules_path: str | Path | None,
    *,
    max_bytes: int,
    warnings: list[str],
) -> list[RuleSource]:
    """读取调用方显式传入的用户规则目录/文件（不自动扫描 home）。"""
    if user_rules_path is None:
        return []
    try:
        path = Path(str(user_rules_path)).expanduser()
    except (OSError, ValueError):
        warnings.append(f"rules: user_rules_path invalid: {user_rules_path}")
        return []

    sources: list[RuleSource] = []
    if path.is_dir():
        try:
            candidates = [
                item
                for item in path.iterdir()
                if item.is_file() and item.suffix.lower() == ".md"
            ]
        except OSError as exc:
            warnings.append(f"rules: user rules dir unreadable ({type(exc).__name__})")
            return []
        candidates.sort(key=lambda item: (item.name.lower(), item.name))
        for item in candidates:
            source = _source_from_file(
                item,
                kind="user",
                priority=PRIORITY_USER,
                display=item.as_posix(),
                max_bytes=max_bytes,
                warnings=warnings,
            )
            if source is not None:
                sources.append(source)
        return sources

    if path.is_file():
        source = _source_from_file(
            path,
            kind="user",
            priority=PRIORITY_USER,
            display=path.as_posix(),
            max_bytes=max_bytes,
            warnings=warnings,
        )
        if source is not None:
            sources.append(source)
        return sources

    warnings.append(f"rules: user_rules_path not found: {path.as_posix()}")
    return []


def discover_rules(
    workspace_root: str | Path,
    *,
    target_paths: Sequence[str | Path] = (),
    user_rules_path: str | Path | None = None,
    explicit_rules: Sequence[str | Path] = (),
    max_file_bytes: int = DEFAULT_MAX_RULE_BYTES,
) -> RuleBundle:
    """发现并加载一个工作区的全部适用规则（见模块 docstring 的优先级表）。

    参数
    ----
    workspace_root: 工作区根目录；不存在/不是目录时只记 warning，不抛异常。
    target_paths:   目标文件/目录（用于选择最近的 AGENTS.md），可空。
    user_rules_path: 调用方传入的用户规则目录或单个文件，``None`` 表示无用户规则。
    explicit_rules: 显式规则（内联文本或文件路径），优先级最高。
    max_file_bytes: 单规则文件字节上限（>0）。

    返回 ``RuleBundle``：``sources`` 按优先级降序、同层按路径排序；绝不抛 IO 异常。
    """
    if max_file_bytes <= 0:
        raise ValueError("max_file_bytes must be positive")

    warnings: list[str] = []
    root: Path | None = None
    try:
        candidate_root = Path(str(workspace_root)).expanduser()
        if candidate_root.is_dir():
            root = candidate_root.resolve()
        else:
            warnings.append(
                f"rules: workspace root missing or not a directory: {candidate_root.as_posix()}"
            )
    except (OSError, ValueError):
        warnings.append(f"rules: workspace root invalid: {workspace_root}")

    sources: list[RuleSource] = []
    sources.extend(
        _explicit_sources(explicit_rules, max_bytes=max_file_bytes, warnings=warnings)
    )
    if root is not None:
        sources.extend(
            _agents_sources(
                root,
                target_paths,
                max_bytes=max_file_bytes,
                warnings=warnings,
            )
        )
        sources.extend(
            _project_sources(root, max_bytes=max_file_bytes, warnings=warnings)
        )
    sources.extend(
        _user_sources(
            user_rules_path,
            max_bytes=max_file_bytes,
            warnings=warnings,
        )
    )

    sources.sort(key=lambda source: (-source.priority, source.kind, source.path))
    return RuleBundle(sources=sources, warnings=warnings)


__all__ = [
    "AGENTS_FILENAME",
    "DEFAULT_MAX_RULE_BYTES",
    "PRIORITY_AGENTS_BASE",
    "PRIORITY_EXPLICIT",
    "PRIORITY_PROJECT",
    "PRIORITY_USER",
    "PROJECT_RULES_REL",
    "RULE_KINDS",
    "RuleBundle",
    "RuleSource",
    "discover_rules",
]