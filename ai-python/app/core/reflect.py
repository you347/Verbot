"""任务终态 Reflect 节点（LA-2 / LA-08 / LA-09）。

设计约束（docs/06-learning-adaptation-design.md §6.3 / §19.6 LA-2）：
- 开关 ``reflection_enabled=false`` → 零调用零事件；
- 每任务最多 1 次额外 LLM 调用（dedupe_key=``reflect:{task_id}:{run_id}``）；
- 输入严格裁剪（不含完整对话/工具正文）；输出 strict JSON，解析失败
  ``skipped_reason=schema_invalid``；
- lesson 证据必须指向本任务真实步骤/产出；过 ``scrub_memory_content`` 脱敏；
- 每任务 lesson ≤ ``reflection_max_lessons``（默认 3）；token 预算 ≥80% 跳过
  （``skipped_reason=budget``）；每用户每日调用上限 ``reflection_daily_cap``；
- 私有 lesson 直写 ``agent_memories``（category=experience / source=ai_reflect）；
  共享 lesson 走 Java ``POST /api/v1/callback/memories`` → ``pending``；
  memory_updates 只走 §5 反馈通道（不直接改正文）；
  skill_draft 经 Java 回调 ``POST /api/v1/callback/skill-drafts``；
  next_actions 默认丢弃；``reflection_autonomy_proposals_enabled=true`` 时经 Java 回调
  生成 Autonomy Inbox 待审批提案（LA-14，受 agent_policies 与超时按拒绝约束）；
- 外部网页/文件/工具返回文本只可作为 evidence 引用，不得成为指令来源；
- 任何失败 fail-soft，不阻断任务完成。
"""

from __future__ import annotations

import json
import logging
import re
from collections import OrderedDict
from datetime import datetime, timezone
from typing import Any, Mapping, Optional, Sequence

from app.context.security import scrub_secrets
from app.core import learning, learning_rules
from app.core.config import settings
from app.core.prompts.reflect import PROMPT_ID, PROMPT_VERSION, build_reflect_prompt

logger = logging.getLogger(__name__)

__all__ = [
    "MAX_CONSTRAINTS_CHARS",
    "MAX_LESSON_TEXT_CHARS",
    "MAX_SKILL_DESCRIPTION_CHARS",
    "MAX_SKILL_NAME_CHARS",
    "MAX_SKILL_WORKFLOW_CHARS",
    "MAX_NEXT_ACTION_TITLE_CHARS",
    "MAX_NEXT_ACTION_DESCRIPTION_CHARS",
    "MAX_RELATIONS",
    "PROMPT_ID",
    "PROMPT_VERSION",
    "ReflectSchemaError",
    "build_evidence_universe",
    "build_reflect_input_summary",
    "maybe_reflect_state",
    "normalize_autonomy_proposals",
    "parse_reflect_output",
    "reset_for_tests",
    "validate_reflect_evidence",
]

MAX_LESSON_TEXT_CHARS = 200
MAX_SKILL_NAME_CHARS = 40
MAX_SKILL_DESCRIPTION_CHARS = 200
MAX_SKILL_WORKFLOW_CHARS = 2000
MAX_SKILL_TRIGGER_CHARS = 500
MAX_CONSTRAINTS_CHARS = 2000
MAX_UPDATES = 10
MAX_EVIDENCE_ITEMS = 10
MAX_EVIDENCE_CHARS = 500
MAX_NEXT_ACTIONS = 20
MAX_NEXT_ACTION_TITLE_CHARS = 80
MAX_NEXT_ACTION_DESCRIPTION_CHARS = 200
MAX_RELATIONS = 10
MAX_RELATION_SUBJECT_CHARS = 120
MAX_RELATION_NAME_CHARS = 60
MAX_RELATION_OBJECT_CHARS = 120

_TOP_KEYS = frozenset({"lessons", "memory_updates", "skill_draft", "next_actions"})
#: LA-13 可选图谱：顶层 ``relations`` 为可选键（旧模型输出缺省视为空数组）
_OPTIONAL_TOP_KEYS = frozenset({"relations"})
_LESSON_KEYS = frozenset({"text", "scope", "confidence", "evidence"})
_UPDATE_KEYS = frozenset({"memory_type", "memory_id", "verdict", "evidence"})
_SKILL_KEYS = frozenset(
    {"name", "description", "trigger_text", "workflow", "required_tools", "constraints"}
)
_RELATION_KEYS = frozenset(
    {"subject", "relation", "object", "source_memory_type", "source_memory_id", "confidence"}
)

_SKIPPED_NONE = "none"
_SKIPPED_BUDGET = "budget"
_SKIPPED_SCHEMA_INVALID = "schema_invalid"
_SKIPPED_NO_EVIDENCE = "no_evidence"

#: Reflect memory_updates verdict → §5.1 反馈信号（confirm 正向 / contradict 负向）
VERDICT_SIGNAL_MAP: dict[str, str] = {
    "confirm": "explicit_positive",
    "contradict": "explicit_negative",
}

_STEP_REF_RE = re.compile(
    r"^(?:(step|plan_step|step_id|plan|tool_trace|tool_result)[:_-]?)?(\d+)$",
    re.IGNORECASE,
)

#: 进程内已处理 reflect 幂等键（每任务/run 最多 1 次 LLM；跨进程由事件/账本幂等兜底）
_PROCESSED_REFLECTS: "OrderedDict[str, None]" = OrderedDict()
_PROCESSED_MAX = 2048

#: 每用户每日 Reflect 计数（进程内；date=UTC）
_DAILY_COUNTS: dict[str, int] = {}


def reset_for_tests() -> None:
    """清空进程内幂等键与每日计数（测试隔离用）。"""
    _PROCESSED_REFLECTS.clear()
    _DAILY_COUNTS.clear()


class ReflectSchemaError(ValueError):
    """Reflect 输出不符合 strict JSON schema / 长度限制 / 脱敏要求。"""


# ---------------------------------------------------------------------------
# strict JSON 解析（形状 + 长度 + 脱敏）
# ---------------------------------------------------------------------------


def _reject_json_constant(value: str) -> Any:
    raise ReflectSchemaError(f"非法 JSON 常量：{value}")


def _require_exact_keys(value: Any, expected: frozenset[str], where: str) -> Mapping[str, Any]:
    if not isinstance(value, Mapping):
        raise ReflectSchemaError(f"{where} 必须是 JSON 对象")
    keys = set(value.keys())
    missing = expected - keys
    extra = keys - expected
    if missing or extra:
        raise ReflectSchemaError(
            f"{where} 键集合非法（缺少={sorted(missing)} 多余={sorted(extra)}）"
        )
    return value


def _require_text(
    value: Any,
    where: str,
    *,
    max_chars: int,
    allow_empty: bool = False,
) -> str:
    if not isinstance(value, str):
        raise ReflectSchemaError(f"{where} 必须是字符串")
    text = value.strip()
    if not text and not allow_empty:
        raise ReflectSchemaError(f"{where} 不能为空")
    if len(text) > max_chars:
        raise ReflectSchemaError(f"{where} 超过 {max_chars} 字符")
    return text


def _parse_lesson(raw: Any, index: int) -> dict[str, Any]:
    where = f"lessons[{index}]"
    item = _require_exact_keys(raw, _LESSON_KEYS, where)
    text = _require_text(item.get("text"), f"{where}.text", max_chars=MAX_LESSON_TEXT_CHARS)
    # 脱敏：命中密钥/密码/token/身份证/银行卡等 → 整条严格拒绝（不落库）
    from app.core import memory as memory_module  # noqa: WPS433 - 避免循环导入

    cleaned, secret_kinds = memory_module.scrub_memory_content(text)
    if secret_kinds:
        raise ReflectSchemaError(f"{where}.text 命中敏感信息（{','.join(secret_kinds)}）")
    if cleaned != text:
        text = cleaned
    scope = item.get("scope")
    if scope not in ("agent", "global"):
        raise ReflectSchemaError(f"{where}.scope 必须是 agent/global")
    confidence = item.get("confidence")
    if confidence not in ("low", "medium", "high"):
        raise ReflectSchemaError(f"{where}.confidence 必须是 low/medium/high")
    evidence_raw = item.get("evidence")
    if not isinstance(evidence_raw, list) or not evidence_raw:
        raise ReflectSchemaError(f"{where}.evidence 必须是非空数组")
    if len(evidence_raw) > MAX_EVIDENCE_ITEMS:
        raise ReflectSchemaError(f"{where}.evidence 最多 {MAX_EVIDENCE_ITEMS} 项")
    evidence: list[str] = []
    for idx, entry in enumerate(evidence_raw):
        evidence.append(
            _require_text(
                entry,
                f"{where}.evidence[{idx}]",
                max_chars=MAX_EVIDENCE_CHARS,
            )
        )
    return {
        "text": text,
        "scope": scope,
        "confidence": confidence,
        "evidence": evidence,
    }


def _parse_memory_update(raw: Any, index: int) -> dict[str, Any]:
    where = f"memory_updates[{index}]"
    item = _require_exact_keys(raw, _UPDATE_KEYS, where)
    memory_type = item.get("memory_type")
    if memory_type not in ("agent_memory", "global_memory"):
        raise ReflectSchemaError(f"{where}.memory_type 必须是 agent_memory/global_memory")
    memory_id = item.get("memory_id")
    if isinstance(memory_id, bool) or not isinstance(memory_id, int) or memory_id <= 0:
        raise ReflectSchemaError(f"{where}.memory_id 必须是正整数")
    verdict = item.get("verdict")
    if verdict not in ("confirm", "contradict"):
        raise ReflectSchemaError(f"{where}.verdict 必须是 confirm/contradict")
    evidence = _require_text(
        item.get("evidence"),
        f"{where}.evidence",
        max_chars=MAX_EVIDENCE_CHARS,
    )
    return {
        "memory_type": memory_type,
        "memory_id": int(memory_id),
        "verdict": verdict,
        "evidence": evidence,
    }


def _parse_skill_draft(raw: Any) -> Optional[dict[str, Any]]:
    if raw is None:
        return None
    item = _require_exact_keys(raw, _SKILL_KEYS, "skill_draft")
    name = _require_text(item.get("name"), "skill_draft.name", max_chars=MAX_SKILL_NAME_CHARS)
    description = _require_text(
        item.get("description"),
        "skill_draft.description",
        max_chars=MAX_SKILL_DESCRIPTION_CHARS,
    )
    trigger_text = _require_text(
        item.get("trigger_text"),
        "skill_draft.trigger_text",
        max_chars=MAX_SKILL_TRIGGER_CHARS,
        allow_empty=True,
    )
    workflow = _require_text(
        item.get("workflow"),
        "skill_draft.workflow",
        max_chars=MAX_SKILL_WORKFLOW_CHARS,
    )
    constraints = _require_text(
        item.get("constraints"),
        "skill_draft.constraints",
        max_chars=MAX_CONSTRAINTS_CHARS,
        allow_empty=True,
    )
    tools_raw = item.get("required_tools")
    if not isinstance(tools_raw, list) or len(tools_raw) > 20:
        raise ReflectSchemaError("skill_draft.required_tools 必须是 ≤20 项数组")
    required_tools: list[str] = []
    seen: set[str] = set()
    for idx, tool in enumerate(tools_raw):
        code = _require_text(tool, f"skill_draft.required_tools[{idx}]", max_chars=64)
        if code in seen:
            continue
        seen.add(code)
        required_tools.append(code)
    return {
        "name": name,
        "description": description,
        "trigger_text": trigger_text,
        "workflow": workflow,
        "required_tools": required_tools,
        "constraints": constraints,
    }


def _parse_relation(raw: Any, index: int) -> dict[str, Any]:
    """解析单条关系（LA-13 可选图谱）；严格键集合、长度、脱敏、confidence∈[0,1]。"""
    where = f"relations[{index}]"
    item = _require_exact_keys(raw, _RELATION_KEYS, where)
    from app.core import memory as memory_module  # noqa: WPS433 - 避免循环导入

    cleaned_fields: dict[str, str] = {}
    for field_name, max_chars in (
        ("subject", MAX_RELATION_SUBJECT_CHARS),
        ("relation", MAX_RELATION_NAME_CHARS),
        ("object", MAX_RELATION_OBJECT_CHARS),
    ):
        value = _require_text(item.get(field_name), f"{where}.{field_name}", max_chars=max_chars)
        cleaned, secret_kinds = memory_module.scrub_memory_content(value)
        if secret_kinds:
            raise ReflectSchemaError(
                f"{where}.{field_name} 命中敏感信息（{','.join(secret_kinds)}）"
            )
        cleaned_fields[field_name] = cleaned if cleaned else value
    source_type = item.get("source_memory_type")
    if source_type not in ("agent_memory", "global_memory"):
        raise ReflectSchemaError(f"{where}.source_memory_type 必须是 agent_memory/global_memory")
    source_id = item.get("source_memory_id")
    if isinstance(source_id, bool) or not isinstance(source_id, int) or source_id <= 0:
        raise ReflectSchemaError(f"{where}.source_memory_id 必须是正整数")
    confidence = item.get("confidence")
    if isinstance(confidence, bool) or not isinstance(confidence, (int, float)):
        raise ReflectSchemaError(f"{where}.confidence 必须是 0 到 1 的小数")
    confidence_value = float(confidence)
    if not (0.0 <= confidence_value <= 1.0):
        raise ReflectSchemaError(f"{where}.confidence 必须在 0 到 1 之间")
    return {
        "subject": cleaned_fields["subject"],
        "relation": cleaned_fields["relation"],
        "object": cleaned_fields["object"],
        "source_memory_type": source_type,
        "source_memory_id": int(source_id),
        "confidence": round(confidence_value, 3),
    }


def parse_reflect_output(
    raw: str,
    *,
    max_lessons: Optional[int] = None,
) -> dict[str, Any]:
    """严格解析 Reflect LLM 输出；任何形状/长度/脱敏问题抛 ``ReflectSchemaError``。"""
    limit = int(max_lessons if max_lessons is not None else getattr(settings, "reflection_max_lessons", 3))
    limit = max(0, limit)
    if not isinstance(raw, str) or not raw.strip():
        raise ReflectSchemaError("Reflect 输出为空")
    text = raw.strip()
    try:
        parsed = json.loads(text, parse_constant=_reject_json_constant)
    except ReflectSchemaError:
        raise
    except ValueError as exc:
        raise ReflectSchemaError(f"Reflect 输出非合法 JSON：{type(exc).__name__}") from exc
    if not isinstance(parsed, Mapping):
        raise ReflectSchemaError("root 必须是 JSON 对象")
    root_keys = set(parsed.keys())
    missing_top = _TOP_KEYS - root_keys
    extra_top = root_keys - (_TOP_KEYS | _OPTIONAL_TOP_KEYS)
    if missing_top or extra_top:
        raise ReflectSchemaError(
            f"root 键集合非法（缺少={sorted(missing_top)} 多余={sorted(extra_top)}）"
        )
    root = parsed

    lessons_raw = root.get("lessons")
    if not isinstance(lessons_raw, list):
        raise ReflectSchemaError("lessons 必须是数组")
    if len(lessons_raw) > limit:
        raise ReflectSchemaError(f"lessons 超过上限 {limit} 条")
    lessons = [_parse_lesson(item, idx) for idx, item in enumerate(lessons_raw)]

    updates_raw = root.get("memory_updates")
    if not isinstance(updates_raw, list):
        raise ReflectSchemaError("memory_updates 必须是数组")
    if len(updates_raw) > MAX_UPDATES:
        raise ReflectSchemaError(f"memory_updates 最多 {MAX_UPDATES} 项")
    memory_updates = [_parse_memory_update(item, idx) for idx, item in enumerate(updates_raw)]

    skill_draft = _parse_skill_draft(root.get("skill_draft"))

    next_raw = root.get("next_actions")
    if not isinstance(next_raw, list) or len(next_raw) > MAX_NEXT_ACTIONS:
        raise ReflectSchemaError(f"next_actions 必须是 ≤{MAX_NEXT_ACTIONS} 项数组")
    try:
        json.dumps(next_raw, ensure_ascii=False)
    except (TypeError, ValueError) as exc:
        raise ReflectSchemaError("next_actions 必须可 JSON 序列化") from exc

    relations_raw = root.get("relations", [])
    if not isinstance(relations_raw, list):
        raise ReflectSchemaError("relations 必须是数组")
    if len(relations_raw) > MAX_RELATIONS:
        raise ReflectSchemaError(f"relations 最多 {MAX_RELATIONS} 条")
    relations = [_parse_relation(item, idx) for idx, item in enumerate(relations_raw)]

    return {
        "lessons": lessons,
        "memory_updates": memory_updates,
        "skill_draft": skill_draft,
        "next_actions": list(next_raw),
        "relations": relations,
    }


def normalize_autonomy_proposals(
    next_actions: Sequence[Any],
    *,
    max_items: Optional[int] = None,
) -> list[dict[str, str]]:
    """把 Reflect ``next_actions`` 规整为 Autonomy Inbox 提案负载（LA-14）。

    - 接受字符串或 ``{title/action/text, description/reason}`` 对象；
    - 标题 ≤80 字、说明 ≤200 字（超长截断），命中敏感信息整条丢弃；
    - 默认最多取 ``reflection_autonomy_proposal_max_actions``（缺省 3）条；
    - 仅生成待审批提案，不代表自动执行。
    """
    limit = int(
        max_items
        if max_items is not None
        else getattr(settings, "reflection_autonomy_proposal_max_actions", 3) or 3
    )
    limit = max(1, min(limit, 10))
    from app.core import memory as memory_module  # noqa: WPS433 - 复用现有脱敏

    proposals: list[dict[str, str]] = []
    for raw in next_actions or ():
        if isinstance(raw, str):
            title_raw = raw.strip()
            description_raw = ""
        elif isinstance(raw, Mapping):
            title_raw = str(
                raw.get("title") or raw.get("action") or raw.get("text") or ""
            ).strip()
            description_raw = str(
                raw.get("description") or raw.get("reason") or ""
            ).strip()
        else:
            continue
        if not title_raw:
            continue
        title_clean, title_secret = memory_module.scrub_memory_content(
            title_raw[:MAX_NEXT_ACTION_TITLE_CHARS]
        )
        desc_clean, desc_secret = memory_module.scrub_memory_content(
            description_raw[:MAX_NEXT_ACTION_DESCRIPTION_CHARS]
        )
        if title_secret or desc_secret:
            continue
        title = title_clean.strip()
        if not title:
            continue
        proposals.append({"title": title, "description": desc_clean.strip()})
        if len(proposals) >= limit:
            break
    return proposals


# ---------------------------------------------------------------------------
# 证据校验：evidence 必须指向本任务真实步骤/产出
# ---------------------------------------------------------------------------


def _normalize_path_text(value: str) -> str:
    return value.strip().replace("\\", "/").lower()


def build_evidence_universe(state: Mapping[str, Any]) -> dict[str, Any]:
    """从任务状态提取可验证的 step / tool_trace / artifact 集合（不含正文）。"""
    step_numbers: set[int] = set()
    for key in ("plan_steps", "plan_progress"):
        for item in state.get(key) or []:
            if isinstance(item, Mapping):
                try:
                    order = int(item.get("order") or 0)
                except (TypeError, ValueError):
                    order = 0
                if order > 0:
                    step_numbers.add(order)
    tool_trace = [item for item in (state.get("tool_trace") or []) if isinstance(item, Mapping)]
    trace_len = len(tool_trace)
    for idx in range(1, trace_len + 1):
        step_numbers.add(idx)

    artifacts: set[str] = set()
    for item in tool_trace:
        data = item.get("data")
        if isinstance(data, Mapping):
            path = data.get("path")
            if isinstance(path, str) and path.strip():
                artifacts.add(_normalize_path_text(path))
    for extra in state.get("artifacts") or []:
        path = extra.get("path") if isinstance(extra, Mapping) else extra
        if isinstance(path, str) and path.strip():
            artifacts.add(_normalize_path_text(path))

    return {
        "step_numbers": step_numbers,
        "trace_len": trace_len,
        "artifacts": artifacts,
    }


def _evidence_exists(evidence: str, universe: Mapping[str, Any]) -> bool:
    text = str(evidence or "").strip()
    if not text:
        return False
    normalized_path = _normalize_path_text(text)
    artifacts = universe.get("artifacts") or set()
    if normalized_path in artifacts:
        return True
    if normalized_path.startswith("artifact:"):
        candidate = normalized_path[len("artifact:") :].strip()
        if candidate in artifacts:
            return True
    match = _STEP_REF_RE.match(text)
    if match:
        prefix = (match.group(1) or "").lower()
        try:
            number = int(match.group(2))
        except (TypeError, ValueError):
            return False
        step_numbers = universe.get("step_numbers") or set()
        if number in step_numbers:
            return True
        if prefix in ("tool_trace", "tool_result") and 1 <= number <= int(universe.get("trace_len") or 0):
            return True
    return False


def _valid_evidence_list(evidence: Sequence[str], universe: Mapping[str, Any]) -> list[str]:
    return [entry for entry in evidence if _evidence_exists(entry, universe)]


def validate_reflect_evidence(
    parsed: Mapping[str, Any],
    *,
    universe: Mapping[str, Any],
    recalled_ids: Sequence[Mapping[str, Any]],
) -> dict[str, Any]:
    """过滤无真实证据 / 不在本次召回集合内的条目，返回校验后的副本。

    返回值含 ``lessons`` / ``memory_updates`` / ``skill_draft`` / ``next_actions`` /
    ``relations`` 以及 ``dropped_lessons`` / ``dropped_updates`` / ``dropped_relations`` /
    ``had_candidates``。
    """
    recalled_set = {
        (str(item.get("memory_type")), int(item.get("memory_id")))
        for item in learning._normalize_recalled(recalled_ids)
    }
    lessons: list[dict[str, Any]] = []
    dropped_lessons = 0
    for lesson in parsed.get("lessons") or []:
        valid = _valid_evidence_list(list(lesson.get("evidence") or []), universe)
        if not valid:
            dropped_lessons += 1
            continue
        kept = dict(lesson)
        kept["evidence"] = valid
        lessons.append(kept)

    updates: list[dict[str, Any]] = []
    dropped_updates = 0
    for update in parsed.get("memory_updates") or []:
        key = (str(update.get("memory_type")), int(update.get("memory_id") or 0))
        if key not in recalled_set or not _evidence_exists(str(update.get("evidence") or ""), universe):
            dropped_updates += 1
            continue
        updates.append(dict(update))

    relations: list[dict[str, Any]] = []
    dropped_relations = 0
    for relation in parsed.get("relations") or []:
        key = (
            str(relation.get("source_memory_type")),
            int(relation.get("source_memory_id") or 0),
        )
        if key not in recalled_set:
            dropped_relations += 1
            continue
        relations.append(dict(relation))

    had_candidates = bool(
        parsed.get("lessons") or parsed.get("memory_updates") or relations
    )
    return {
        "lessons": lessons,
        "memory_updates": updates,
        "skill_draft": parsed.get("skill_draft"),
        "next_actions": list(parsed.get("next_actions") or []),
        "relations": relations,
        "dropped_lessons": dropped_lessons,
        "dropped_updates": dropped_updates,
        "dropped_relations": dropped_relations,
        "had_candidates": had_candidates,
    }


# ---------------------------------------------------------------------------
# 输入摘要（严格裁剪，不含完整对话/工具正文）
# ---------------------------------------------------------------------------


def _short(text: Any, limit: int = 160) -> str:
    value = scrub_secrets(str(text or ""))
    return value[:limit]


def _recall_summaries(state: Mapping[str, Any], recalled: Sequence[Mapping[str, Any]]) -> list[dict[str, Any]]:
    """从已注入的记忆段中提取 ID + ≤120 字摘要（避免把完整正文再送入 LLM）。"""
    context = str(state.get("memory_recall_context") or "")
    snippets: dict[tuple[str, int], str] = {}
    for line in context.splitlines():
        match = re.match(r"^- \[(private|shared)\|memory_id=(\d+)\]\s*(.*)$", line.strip())
        if not match:
            continue
        scope, raw_id, content = match.group(1), int(match.group(2)), match.group(3)
        memory_type = "agent_memory" if scope == "private" else "global_memory"
        snippets[(memory_type, raw_id)] = content[:120]
    result: list[dict[str, Any]] = []
    for item in learning._normalize_recalled(recalled):
        key = (item["memory_type"], item["memory_id"])
        result.append(
            {
                "memory_type": item["memory_type"],
                "memory_id": item["memory_id"],
                "summary": snippets.get(key, ""),
            }
        )
    return result


def build_reflect_input_summary(
    state: Mapping[str, Any],
    *,
    task_status: str,
    user_actions: Mapping[str, Any],
    recalled: Sequence[Mapping[str, Any]],
) -> dict[str, Any]:
    """构造严格裁剪的 Reflect 输入（只含目标/状态/校验/产出清单/用户动作/召回摘要）。"""
    verification: list[dict[str, Any]] = []
    for item in (state.get("verification_results") or []):
        if isinstance(item, Mapping):
            verification.append(
                {
                    "tool": _short(item.get("tool"), 60),
                    "status": _short(item.get("status"), 20),
                    "reason": _short(item.get("reason"), 120),
                }
            )
        if len(verification) >= 10:
            break
    if not verification:
        for item in (state.get("verification_blockers") or []):
            if isinstance(item, Mapping):
                verification.append(
                    {
                        "tool": _short(item.get("tool"), 60),
                        "status": _short(item.get("status"), 20),
                        "reason": _short(item.get("reason"), 120),
                    }
                )
            if len(verification) >= 10:
                break

    failed_steps: list[dict[str, Any]] = []
    for item in (state.get("plan_progress") or []):
        if isinstance(item, Mapping) and str(item.get("status") or "") in ("failed", "skipped"):
            failed_steps.append(
                {
                    "order": item.get("order"),
                    "status": _short(item.get("status"), 20),
                    "tool": _short(item.get("tool"), 60),
                    "description": _short(item.get("description"), 80),
                }
            )
        if len(failed_steps) >= 10:
            break

    artifacts: list[dict[str, Any]] = []
    for item in (state.get("tool_trace") or []):
        if not isinstance(item, Mapping):
            continue
        data = item.get("data")
        if isinstance(data, Mapping) and isinstance(data.get("path"), str) and data["path"].strip():
            artifacts.append(
                {
                    "path": _short(data["path"], 240),
                    "tool": _short(item.get("tool"), 60),
                }
            )
        if len(artifacts) >= 20:
            break

    return {
        "goal": _short(state.get("input_text"), 500),
        "final_status": str(task_status or ""),
        "verify": verification,
        "failed_steps": failed_steps,
        "artifacts": artifacts,
        "user_actions": {
            "stopped": bool(user_actions.get("user_stopped")),
            "retried": bool(user_actions.get("retried")),
            "corrected": bool(user_actions.get("user_corrected")),
        },
        "recalled_memories": _recall_summaries(state, recalled),
    }


def _step_count(state: Mapping[str, Any]) -> int:
    tool_trace_len = len([item for item in (state.get("tool_trace") or []) if isinstance(item, Mapping)])
    plan_progress_len = len([item for item in (state.get("plan_progress") or []) if isinstance(item, Mapping)])
    plan_steps_len = len([item for item in (state.get("plan_steps") or []) if isinstance(item, Mapping)])
    return max(tool_trace_len, plan_progress_len, plan_steps_len)


def _extract_llm_text(response: Any) -> str:
    content = getattr(response, "content", None)
    if isinstance(content, str):
        return content
    if isinstance(content, list):
        parts: list[str] = []
        for block in content:
            if isinstance(block, str):
                parts.append(block)
            elif isinstance(block, Mapping) and block.get("type") in (None, "text", "output_text"):
                text = block.get("text")
                if isinstance(text, str):
                    parts.append(text)
        return "".join(parts)
    return str(content or "")


async def _emit_reflection_completed(
    *,
    task_id: int,
    run_id: str,
    lessons_count: int,
    updates_count: int,
    skill_draft: bool,
    skipped_reason: str,
) -> None:
    try:
        from app.services import semantic_events  # noqa: WPS433

        await semantic_events.emit(
            event_type="reflection_completed",
            task_id=int(task_id),
            run_id=str(run_id or ""),
            semantic_key=f"reflect:{int(task_id)}:{str(run_id or '') or 'no-run'}",
            payload={
                "lessons_count": int(lessons_count),
                "updates_count": int(updates_count),
                "skill_draft": bool(skill_draft),
                "skipped_reason": skipped_reason,
            },
        )
    except Exception as exc:  # noqa: BLE001 - 旁路事件失败不阻断任务
        logger.warning(
            "reflection_completed 事件上报失败（不影响任务）：task_id=%s error=%s",
            task_id,
            type(exc).__name__,
        )


async def _report_reflect_usage(
    *,
    task_id: int,
    run_id: str,
    user_id: int,
    agent_id: int,
    response: Any,
    fallback_model: str,
    duration_ms: int,
    success: bool,
) -> None:
    """Reflect 额外 LLM 调用计入 llm_usage（best-effort，缺 usage 标记估算）。"""
    try:
        from app.schemas.callback import CallbackUsageRequest
        from app.services.java_callback import get_java_callback_client

        usage = getattr(response, "usage_metadata", None) or {}
        meta = getattr(response, "response_metadata", None) or {}
        model_name = str(
            (meta.get("model_name") or meta.get("model") if isinstance(meta, Mapping) else None)
            or fallback_model
            or "unknown"
        )
        input_tokens = usage.get("input_tokens") if isinstance(usage, Mapping) else None
        output_tokens = usage.get("output_tokens") if isinstance(usage, Mapping) else None
        estimated = input_tokens is None or output_tokens is None
        payload = CallbackUsageRequest(
            request_id=None,
            user_id=user_id,
            agent_id=agent_id,
            task_id=task_id,
            run_id=str(run_id or "").strip() or None,
            model_name=model_name,
            input_tokens=input_tokens,
            output_tokens=output_tokens,
            llm_calls=1,
            success=success,
            is_estimated=estimated,
            duration_ms=duration_ms,
        )
        await get_java_callback_client().report_usage(payload)
    except Exception as exc:  # noqa: BLE001 - 用量上报 best-effort
        logger.debug("Reflect 用量上报失败：task_id=%s error=%s", task_id, type(exc).__name__)


def _daily_key(user_id: int) -> str:
    return f"{int(user_id)}:{datetime.now(timezone.utc).date().isoformat()}"


# ---------------------------------------------------------------------------
# 主入口：终态 Reflect（persist_node 调用；开关关闭零调用）
# ---------------------------------------------------------------------------


async def maybe_reflect_state(
    state: Mapping[str, Any],
    *,
    task_status: str,
    budget_exceeded: bool = False,
    user_corrected: bool = False,
    user_stopped: bool = False,
    retried: bool = False,
    recalled: Optional[Sequence[Mapping[str, Any]]] = None,
) -> Optional[dict[str, Any]]:
    """终态 Reflect：条件不满足/开关关闭时不调用 LLM；至多 1 次/任务。"""
    if not bool(getattr(settings, "reflection_enabled", False)):
        return None
    try:
        task_id = int(state.get("task_id") or 0)
        user_id = int(state.get("user_id") or 0)
        agent_id = int(state.get("agent_id") or 0)
    except (TypeError, ValueError):
        return None
    if task_id <= 0 or user_id <= 0 or agent_id <= 0:
        return None
    run_id = str(state.get("run_id") or "")

    dedupe_key = f"reflect:{task_id}:{run_id or 'no-run'}"
    if dedupe_key in _PROCESSED_REFLECTS:
        return None
    _PROCESSED_REFLECTS[dedupe_key] = None
    while len(_PROCESSED_REFLECTS) > _PROCESSED_MAX:
        _PROCESSED_REFLECTS.popitem(last=False)

    async def _skip(reason: str) -> dict[str, Any]:
        await _emit_reflection_completed(
            task_id=task_id,
            run_id=run_id,
            lessons_count=0,
            updates_count=0,
            skill_draft=False,
            skipped_reason=reason,
        )
        return {"skipped_reason": reason, "lessons_count": 0, "updates_count": 0, "skill_draft": False}

    # 预算闸：任务本身预算超限，或已消耗 ≥ 80% token 预算 → 跳过（不调用 LLM）
    token_budget = state.get("token_budget")
    tokens_used = int(state.get("tokens_used") or 0)
    if budget_exceeded:
        return await _skip(_SKIPPED_BUDGET)
    if token_budget and int(token_budget) > 0 and tokens_used >= int(token_budget) * 0.8:
        return await _skip(_SKIPPED_BUDGET)

    # 触发条件：步骤数 ≥ 2（否则证据不足，不调用 LLM）
    if _step_count(state) < 2:
        return await _skip(_SKIPPED_NO_EVIDENCE)

    # 每用户每日次数上限
    cap = int(getattr(settings, "reflection_daily_cap", 200) or 0)
    daily_key = _daily_key(user_id)
    if cap <= 0 or _DAILY_COUNTS.get(daily_key, 0) >= cap:
        return await _skip(_SKIPPED_BUDGET)

    universe = build_evidence_universe(state)
    if not universe["step_numbers"] and not universe["artifacts"]:
        return await _skip(_SKIPPED_NO_EVIDENCE)

    effective_recalled = list(recalled or state.get("memory_recall_ids") or [])
    if not effective_recalled:
        effective_recalled = learning.get_recall(task_id)
    summary = build_reflect_input_summary(
        state,
        task_status=task_status,
        user_actions={
            "user_stopped": user_stopped,
            "retried": retried,
            "user_corrected": user_corrected,
        },
        recalled=effective_recalled,
    )
    prompt = build_reflect_prompt(json.dumps(summary, ensure_ascii=False, separators=(",", ":")))

    _DAILY_COUNTS[daily_key] = _DAILY_COUNTS.get(daily_key, 0) + 1
    started = datetime.now(timezone.utc)
    try:
        from app.core import llm  # noqa: WPS433 - 开关关闭时零导入/零调用

        model = llm.build_chat_model("chat", temperature=0.2)
        response = await model.ainvoke(prompt)
    except Exception as exc:  # noqa: BLE001 - LLM 失败 fail-soft
        duration_ms = int((datetime.now(timezone.utc) - started).total_seconds() * 1000)
        await _report_reflect_usage(
            task_id=task_id,
            run_id=run_id,
            user_id=user_id,
            agent_id=agent_id,
            response=None,
            fallback_model=str(getattr(settings, "bailian_model", "") or ""),
            duration_ms=duration_ms,
            success=False,
        )
        logger.warning(
            "Reflect LLM 调用失败（不阻塞任务）：task_id=%s error=%s",
            task_id,
            type(exc).__name__,
        )
        return await _skip(_SKIPPED_SCHEMA_INVALID)
    duration_ms = int((datetime.now(timezone.utc) - started).total_seconds() * 1000)
    await _report_reflect_usage(
        task_id=task_id,
        run_id=run_id,
        user_id=user_id,
        agent_id=agent_id,
        response=response,
        fallback_model=str(getattr(settings, "bailian_model", "") or ""),
        duration_ms=duration_ms,
        success=True,
    )

    raw_output = _extract_llm_text(response)
    try:
        parsed = parse_reflect_output(raw_output)
    except ReflectSchemaError as exc:
        logger.warning(
            "Reflect 输出 schema 校验失败（skipped_reason=schema_invalid）：task_id=%s reason=%s",
            task_id,
            str(exc)[:120],
        )
        return await _skip(_SKIPPED_SCHEMA_INVALID)

    validated = validate_reflect_evidence(
        parsed, universe=universe, recalled_ids=effective_recalled
    )
    lessons = list(validated["lessons"])
    updates = list(validated["memory_updates"])
    skill_draft = validated["skill_draft"]

    # 共享/私有 lesson 去重（内容归一）
    seen_texts: set[str] = set()
    unique_lessons: list[dict[str, Any]] = []
    for lesson in lessons:
        key = re.sub(r"\s+", " ", str(lesson.get("text") or "")).strip().casefold()
        if not key or key in seen_texts:
            continue
        seen_texts.add(key)
        unique_lessons.append(lesson)
    lessons = unique_lessons[: int(getattr(settings, "reflection_max_lessons", 3) or 3)]

    has_skill = bool(skill_draft) and bool(getattr(settings, "skill_draft_enabled", False))
    has_proposal_candidate = bool(validated.get("next_actions")) and bool(
        getattr(settings, "reflection_autonomy_proposals_enabled", False)
    )
    has_relations = bool(validated.get("relations")) and bool(
        getattr(settings, "memory_relations_enabled", False)
    )
    if (
        not lessons
        and not updates
        and not has_skill
        and not has_proposal_candidate
        and not has_relations
    ):
        logger.info(
            "Reflect 无有效证据/产出（skipped_reason=no_evidence）：task_id=%s dropped_lessons=%s dropped_updates=%s dropped_relations=%s",
            task_id,
            validated["dropped_lessons"],
            validated["dropped_updates"],
            validated.get("dropped_relations", 0),
        )
        return await _skip(_SKIPPED_NO_EVIDENCE)

    # 路由：lessons（私有直写 / 共享 pending 回调）
    lessons_written = 0
    if lessons:
        from app.core import memory as memory_module  # noqa: WPS433
        from app.services.java_callback import get_java_callback_client  # noqa: WPS433

        agent_config = state.get("agent_config")
        workspace_id = getattr(agent_config, "workspace_id", None) if agent_config is not None else None
        for lesson in lessons:
            text = str(lesson.get("text") or "")
            scope = str(lesson.get("scope") or "agent")
            if scope == "global":
                try:
                    response = await get_java_callback_client().report_memory(
                        {
                            "user_id": user_id,
                            "agent_id": agent_id,
                            "category": "special_memory",
                            "content": text,
                        }
                    )
                    data = (response or {}).get("data") if isinstance(response, Mapping) else None
                    if data is not None:
                        lessons_written += 1
                except Exception as exc:  # noqa: BLE001 - 共享 lesson 失败 fail-soft
                    logger.warning(
                        "Reflect 共享 lesson 回调失败（fail-soft）：task_id=%s error=%s",
                        task_id,
                        type(exc).__name__,
                    )
                continue
            try:
                record = memory_module.AgentMemoryRecord(
                    user_id=user_id,
                    agent_id=agent_id,
                    category="experience",
                    content=text,
                    source="ai_reflect",
                    confidence=str(lesson.get("confidence") or "medium"),
                    workspace_id=workspace_id,
                )
                await memory_module.write_agent_memory(record)
                lessons_written += 1
            except Exception as exc:  # noqa: BLE001 - 私有 lesson 失败 fail-soft
                logger.warning(
                    "Reflect 私有 lesson 落库失败（fail-soft）：task_id=%s error=%s",
                    task_id,
                    type(exc).__name__,
                )

    # 路由：memory_updates（只走 §5 反馈通道，不改正文）
    updates_accepted = 0
    if updates:
        grouped: dict[str, list[dict[str, Any]]] = {"confirm": [], "contradict": []}
        for update in updates:
            grouped[str(update.get("verdict"))].append(
                {
                    "memory_type": update.get("memory_type"),
                    "memory_id": update.get("memory_id"),
                }
            )
        for verdict, items in grouped.items():
            if not items:
                continue
            signal = VERDICT_SIGNAL_MAP[verdict]
            try:
                await learning.apply_targeted_feedback(
                    task_id=task_id,
                    run_id=run_id,
                    user_id=user_id,
                    agent_id=agent_id,
                    signal=signal,
                    items=items,
                )
                updates_accepted += len(items)
            except Exception as exc:  # noqa: BLE001
                logger.warning(
                    "Reflect memory_updates 反馈失败（fail-soft）：task_id=%s verdict=%s error=%s",
                    task_id,
                    verdict,
                    type(exc).__name__,
                )

    # 路由：skill_draft（required_tools 必须属于 Agent 可用工具；开关默认 off）
    skill_sent = False
    if skill_draft and bool(getattr(settings, "skill_draft_enabled", False)):
        agent_config = state.get("agent_config")
        available_tools = {
            str(getattr(tool, "tool_code", "") or "")
            for tool in (getattr(agent_config, "tools", None) or [])
        }
        required_tools = list(skill_draft.get("required_tools") or [])
        if any(tool not in available_tools for tool in required_tools):
            logger.info(
                "Reflect skill_draft required_tools 越界，拒绝产出：task_id=%s tools_count=%s",
                task_id,
                len(required_tools),
            )
        else:
            try:
                from app.services.java_callback import get_java_callback_client  # noqa: WPS433

                payload = {
                    "task_id": task_id,
                    "run_id": run_id,
                    "user_id": user_id,
                    "agent_id": agent_id,
                    "name": skill_draft.get("name"),
                    "description": skill_draft.get("description"),
                    "trigger_text": skill_draft.get("trigger_text") or "",
                    "workflow": skill_draft.get("workflow"),
                    "constraints": skill_draft.get("constraints") or "",
                    "required_tools": required_tools,
                    "evidence_task_ids": [task_id],
                }
                await get_java_callback_client().report_skill_draft(payload)
                skill_sent = True
            except Exception as exc:  # noqa: BLE001 - 失败 fail-soft
                logger.warning(
                    "Reflect skill_draft 回调失败（fail-soft）：task_id=%s error=%s",
                    task_id,
                    type(exc).__name__,
                )

    # 路由：relations（LA-13 可选图谱，默认 off；经 Java 唯一写 memory_relations）
    relations_sent = 0
    if validated.get("relations") and bool(getattr(settings, "memory_relations_enabled", False)):
        try:
            from app.services.java_callback import get_java_callback_client  # noqa: WPS433

            response = await get_java_callback_client().report_memory_relations(
                {
                    "task_id": task_id,
                    "run_id": run_id,
                    "user_id": user_id,
                    "agent_id": agent_id,
                    "relations": [
                        {
                            "subject": relation["subject"],
                            "relation": relation["relation"],
                            "object": relation["object"],
                            "source_memory_type": relation["source_memory_type"],
                            "source_memory_id": relation["source_memory_id"],
                            "confidence": relation["confidence"],
                        }
                        for relation in validated["relations"]
                    ],
                }
            )
            data = (response or {}).get("data") if isinstance(response, Mapping) else None
            if isinstance(data, Mapping):
                relations_sent = int(data.get("applied") or 0)
        except Exception as exc:  # noqa: BLE001 - 关系回调失败 fail-soft
            logger.warning(
                "Reflect relations 回调失败（fail-soft）：task_id=%s error=%s",
                task_id,
                type(exc).__name__,
            )

    # next_actions：LA-14 默认 off（仅记录丢弃）；开启后经 Java 回调生成 Autonomy Inbox 待审批提案
    proposals_sent = 0
    if validated.get("next_actions"):
        if bool(getattr(settings, "reflection_autonomy_proposals_enabled", False)):
            proposals = normalize_autonomy_proposals(validated.get("next_actions"))
            if proposals:
                try:
                    from app.services.java_callback import get_java_callback_client  # noqa: WPS433

                    await get_java_callback_client().report_reflect_proposals(
                        {
                            "task_id": task_id,
                            "run_id": run_id,
                            "user_id": user_id,
                            "agent_id": agent_id,
                            "actions": proposals,
                        }
                    )
                    proposals_sent = len(proposals)
                except Exception as exc:  # noqa: BLE001 - 提案回调失败 fail-soft
                    logger.warning(
                        "Reflect next_actions 提案回调失败（fail-soft）：task_id=%s count=%s error=%s",
                        task_id,
                        len(proposals),
                        type(exc).__name__,
                    )
        if proposals_sent:
            logger.info(
                "Reflect next_actions 已提交 Autonomy Inbox 提案：task_id=%s count=%s",
                task_id,
                proposals_sent,
            )
        else:
            logger.info(
                "Reflect next_actions 未生成提案（开关关闭或回调失败）：task_id=%s count=%s",
                task_id,
                len(validated.get("next_actions") or []),
            )

    updates_count = updates_accepted if updates else 0
    await _emit_reflection_completed(
        task_id=task_id,
        run_id=run_id,
        lessons_count=lessons_written,
        updates_count=updates_count,
        skill_draft=skill_sent,
        skipped_reason=_SKIPPED_NONE,
    )
    logger.info(
        "Reflect 完成：task_id=%s lessons=%s updates=%s skill_draft=%s relations=%s",
        task_id,
        lessons_written,
        updates_count,
        skill_sent,
        relations_sent,
    )
    return {
        "skipped_reason": _SKIPPED_NONE,
        "lessons_count": lessons_written,
        "updates_count": updates_count,
        "skill_draft": skill_sent,
    }
