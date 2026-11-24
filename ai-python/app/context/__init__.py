"""上下文工程内核（AG-2 CONTEXT）：规则发现 + 工作区轻量索引 + 有限预算组装。

公共 API
--------
- 规则：``discover_rules`` / ``RuleSource`` / ``RuleBundle``
  （AGENTS.md 根+最近祖先、``.verbot/rules/*.md``、调用方用户规则、显式 @rule；
  优先级 显式 400 > AGENTS 300+深度 > 项目 200 > 用户 100）
- 索引：``build_index`` / ``search_index`` / ``read_path_entry`` /
  ``WorkspaceIndex`` / ``IndexEntry`` / ``SearchHit``
  （忽略目录/敏感文件/符号链接策略、数量与大小上限、JSON 可序列化）
- 组装：``compose_context`` / ``ContextBundle`` / ``MemorySnippet`` / ``ContextSource``
  （字符预算、citations、truncated、warnings；V2-A4 信任分层 + 来源 provenance）
- 安全：``detect_prompt_injection`` / ``InjectionReport`` / ``scrub_secrets``
  （固定启发式；只用于告警/审计/提示标注，不参与工具放行）

本包纯本地、标准库实现；orchestrator/config/契约接线由主控 G-A2 完成。
"""

from __future__ import annotations

from .compose import (
    DEFAULT_BUDGET_CHARS,
    TRUST_EXTERNAL,
    TRUST_LEVELS,
    TRUST_POLICY,
    TRUST_WORKSPACE_DATA,
    TRUST_WORKSPACE_RULE,
    UNTRUSTED_BEGIN_PREFIX,
    UNTRUSTED_END,
    ContextBundle,
    ContextSource,
    InjectionFinding,
    MemorySnippet,
    collect_context,
    compose_context,
)
from .index import (
    DEFAULT_HEAD_CHARS,
    DEFAULT_IGNORE_DIRS,
    DEFAULT_MAX_FILES,
    DEFAULT_MAX_FILE_BYTES,
    IndexEntry,
    SearchHit,
    WorkspaceIndex,
    build_index,
    read_path_entry,
    search_index,
)
from .rules import (
    AGENTS_FILENAME,
    DEFAULT_MAX_RULE_BYTES,
    PRIORITY_AGENTS_BASE,
    PRIORITY_EXPLICIT,
    PRIORITY_PROJECT,
    PRIORITY_USER,
    PROJECT_RULES_REL,
    RuleBundle,
    RuleSource,
    discover_rules,
)
from .security import (
    INJECTION_RULE_IDS,
    SENSITIVE_DIR_NAMES,
    InjectionReport,
    detect_prompt_injection,
    is_sensitive_filename,
    is_sensitive_relpath,
    looks_binary,
    scrub_secrets,
)

__all__ = [
    "AGENTS_FILENAME",
    "DEFAULT_BUDGET_CHARS",
    "DEFAULT_HEAD_CHARS",
    "DEFAULT_IGNORE_DIRS",
    "DEFAULT_MAX_FILES",
    "DEFAULT_MAX_FILE_BYTES",
    "DEFAULT_MAX_RULE_BYTES",
    "INJECTION_RULE_IDS",
    "PRIORITY_AGENTS_BASE",
    "PRIORITY_EXPLICIT",
    "PRIORITY_PROJECT",
    "PRIORITY_USER",
    "PROJECT_RULES_REL",
    "SENSITIVE_DIR_NAMES",
    "TRUST_EXTERNAL",
    "TRUST_LEVELS",
    "TRUST_POLICY",
    "TRUST_WORKSPACE_DATA",
    "TRUST_WORKSPACE_RULE",
    "UNTRUSTED_BEGIN_PREFIX",
    "UNTRUSTED_END",
    "ContextBundle",
    "ContextSource",
    "IndexEntry",
    "InjectionFinding",
    "InjectionReport",
    "MemorySnippet",
    "RuleBundle",
    "RuleSource",
    "SearchHit",
    "WorkspaceIndex",
    "build_index",
    "collect_context",
    "compose_context",
    "detect_prompt_injection",
    "discover_rules",
    "is_sensitive_filename",
    "is_sensitive_relpath",
    "looks_binary",
    "read_path_entry",
    "scrub_secrets",
    "search_index",
]