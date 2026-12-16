"""clarify driver：澄清卡检测 / 续跑计划 / 幂等核对（纯函数 + 可注入编排）。

契约依据（只读，不改）
----------------------
- ``contracts/openapi/java-api.yaml`` ``POST /api/v1/tasks/{task_id}/clarify``：
  request ``TaskClarifyRequest {resume_token, slot_patch?, other_text?, skip?}`` →
  response ``TaskClarifyData {ok, card_version, new_intents?}``；同 ``resume_token``
  重复提交返回**首次结果**（幂等键，Python 侧 Redis SETNX + TTL 7d）。
- ``contracts/ws/events.md`` §5.3：澄清卡走既有 ``conversation_message``，
  ``metadata.clarify`` 键集 ``{cardId, round, slots, questions, resumeToken, allowOther,
  defaultIfSkipped, status, assumptionNote?}``；Java 落 ``conversation_logs.metadata``
  （JSON 原样保存），因此既可从 WS metadata 也可从 DB metadata 读取。
- ``backend-java`` ``TaskClarifyService`` 只做归属校验后原样转发；``ClarifyResumeRequest``
  字段 camelCase，对外 Jackson 映射为 snake_case。

本模块不联网、不读数据库、不调 LLM
-----------------------------------
- 卡片来源、提交动作、等待终态、副作用计数全部由调用方注入可调用对象；
- ``ClarifyCard.public()`` / ``ClarifyDriver`` 的结果**永不包含 resumeToken**，
  避免 token 进入日志或报告。
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Any, Callable, Mapping, Sequence

#: 冻结状态词表（events.md §5.3）。
CARD_STATUS_AWAITING = "awaiting_input"
CARD_STATUS_RESOLVED = "resolved"
CARD_STATUS_SUPERSEDED = "superseded"
CARD_STATUS_EXPIRED = "expired"
CARD_STATUSES = (
    CARD_STATUS_AWAITING,
    CARD_STATUS_RESOLVED,
    CARD_STATUS_SUPERSEDED,
    CARD_STATUS_EXPIRED,
)

#: 结果/日志中 token 的固定掩码（不输出任何可复原片段）。
TOKEN_MASK = "***"

#: 「其他补充」前缀（种子用例写作 ``其他：...``；兼容英文 ``other:``）。
_OTHER_PREFIX = re.compile(r"^\s*(?:其他|其它|other)\s*[:：]\s*", re.IGNORECASE)

#: 异常文本脱敏（防 token 经异常消息进入记录）。
_SECRET_ASSIGN = re.compile(
    r"(?i)(resume_?token|token|password|secret)(\s*[\"']?\s*[:=]\s*[\"']?)[^\s\"',}]+"
)


def _redact(text: Any) -> str:
    return _SECRET_ASSIGN.sub(r"\1\2***", str(text))

#: 种子用例未显式给答案时的确定性默认值（评测口径，不代表产品行为）。
DEFAULT_ANSWER = "eval-default"


def _as_mapping(value: Any) -> Mapping[str, Any]:
    return value if isinstance(value, Mapping) else {}


def _pick(data: Mapping[str, Any], *names: str) -> Any:
    for name in names:
        if name in data:
            return data[name]
    return None


def _text(value: Any) -> str:
    return str(value).strip() if value is not None else ""


def _int(value: Any, default: int = 0) -> int:
    try:
        return int(value)
    except (TypeError, ValueError):
        return default


@dataclass(frozen=True)
class ClarifyCard:
    """一张已归一化的澄清卡（内部持有 token，公开视图脱敏）。"""

    card_id: str
    round: int
    slots: tuple[str, ...]
    questions: tuple[Mapping[str, Any], ...]
    resume_token: str
    status: str
    default_if_skipped: Mapping[str, Any] = field(default_factory=dict)
    assumption_note: str | None = None

    def public(self) -> dict[str, Any]:
        """报告/结果 JSON 用的脱敏视图（**不含 resumeToken**）。"""
        return {
            "card_id": self.card_id,
            "round": self.round,
            "slots": list(self.slots),
            "status": self.status,
            "ask_slots": [
                _text(question.get("slot"))
                for question in self.questions
                if _text(question.get("slot"))
            ],
            "default_if_skipped": dict(self.default_if_skipped),
            "has_assumption_note": bool(self.assumption_note),
            "resume_token_present": bool(self.resume_token),
        }

    def __repr__(self) -> str:  # pragma: no cover - 仅防误打印
        return (
            f"ClarifyCard(card_id={self.card_id!r}, round={self.round}, "
            f"status={self.status!r}, resume_token={TOKEN_MASK})"
        )


def extract_clarify_card(
    payload: Any,
    *,
    require_awaiting: bool = True,
) -> ClarifyCard | None:
    """从 WS metadata / 会话消息 / DB metadata 中提取澄清卡。

    兼容三种形态：
    - ``{"clarify": {...}}``（WS ``conversation_message.metadata``）；
    - ``{"metadata": {"clarify": {...}}}``（消息对象）；
    - 卡片本体（``resumeToken`` 顶层）。
    非法/缺 token/状态不符 → ``None``（不伪造）。
    """
    root = _as_mapping(payload)
    nested = _as_mapping(root.get("metadata")) if "metadata" in root else {}
    raw = _as_mapping(root.get("clarify")) or _as_mapping(nested.get("clarify")) or root
    token = _text(_pick(raw, "resumeToken", "resume_token"))
    if not token:
        return None
    status = _text(raw.get("status")) or CARD_STATUS_AWAITING
    if require_awaiting and status != CARD_STATUS_AWAITING:
        return None

    questions = tuple(
        dict(item)
        for item in (raw.get("questions") or ())
        if isinstance(item, Mapping)
    )
    slots_raw = raw.get("slots") or ()
    slots = tuple(_text(slot) for slot in slots_raw if _text(slot))
    if not slots:
        slots = tuple(
            _text(question.get("slot"))
            for question in questions
            if _text(question.get("slot"))
        )
    defaults = _as_mapping(_pick(raw, "defaultIfSkipped", "default_if_skipped"))
    note = _pick(raw, "assumptionNote", "assumption_note")
    return ClarifyCard(
        card_id=_text(_pick(raw, "cardId", "card_id")),
        round=_int(raw.get("round"), 0),
        slots=slots,
        questions=questions,
        resume_token=token,
        status=status,
        default_if_skipped=dict(defaults),
        assumption_note=_text(note) or None,
    )


def find_latest_clarify_card(
    messages: Sequence[Mapping[str, Any]],
    *,
    task_id: int | None = None,
    require_awaiting: bool = True,
) -> ClarifyCard | None:
    """从会话消息列表（旧→新）中找到最新一张澄清卡。"""
    for message in reversed(list(messages)):
        if task_id is not None and _int(message.get("task_id"), -1) != int(task_id):
            continue
        card = extract_clarify_card(message, require_awaiting=require_awaiting)
        if card is not None:
            return card
    return None


@dataclass(frozen=True)
class ResumePlan:
    """一次 clarify 续跑请求的计划（wire 字段一律 snake_case）。"""

    resume_token: str
    slot_patch: Mapping[str, Any] = field(default_factory=dict)
    other_text: str = ""
    skip: bool = False

    def public(self) -> dict[str, Any]:
        """脱敏视图：只暴露「哪些槽位/是否其他/是否跳过」，不含 token 与答案值。"""
        return {
            "slot_keys": sorted(str(key) for key in self.slot_patch),
            "has_other_text": bool(self.other_text),
            "skip": self.skip,
            "resume_token_present": bool(self.resume_token),
        }

    def __repr__(self) -> str:  # pragma: no cover - 仅防误打印
        return (
            f"ResumePlan(slot_keys={sorted(self.slot_patch)}, "
            f"other_text_present={bool(self.other_text)}, skip={self.skip}, "
            f"resume_token={TOKEN_MASK})"
        )


def build_resume_plan(
    context: Mapping[str, Any] | None,
    card: ClarifyCard,
) -> ResumePlan:
    """按用例 ``context`` 生成续跑计划（纯函数，确定性）。

    规则（与种子集 ``context`` 约定一致）：
    - ``clarify_action=skip`` → ``skip=True``；
    - ``clarify_slot_patch`` 显式给出 → 直接使用；
    - ``clarify_other_text`` 显式给出 → 走 other_text；
    - ``clarify_answer`` 以「其他/其它/other:」开头 → 去前缀后作为 other_text；
    - 普通 ``clarify_answer`` → 填入第一个问题的 slot（无槽位则作为 other_text）；
    - 未给答案 → 第一个问题取第一个选项（无选项取 ``eval-default``），保持可复现。
    """
    ctx = _as_mapping(context)
    token = card.resume_token
    if _text(_pick(ctx, "clarify_action")) == "skip":
        return ResumePlan(resume_token=token, skip=True)

    explicit_patch = _as_mapping(_pick(ctx, "clarify_slot_patch", "clarifySlotPatch"))
    patch: dict[str, Any] = {
        str(key): value
        for key, value in explicit_patch.items()
        if str(key).strip() and value not in (None, "")
    }
    other_text = _text(_pick(ctx, "clarify_other_text", "clarifyOtherText"))
    answer = _text(_pick(ctx, "clarify_answer", "clarifyAnswer"))

    if answer:
        match = _OTHER_PREFIX.match(answer)
        if match:
            stripped = answer[match.end():].strip()
            other_text = other_text or stripped or answer
        elif not patch:
            slot = _first_slot(card)
            if slot:
                patch[slot] = answer
            else:
                other_text = other_text or answer

    if not patch and not other_text and not answer:
        slot = _first_slot(card)
        if slot:
            patch[slot] = _first_option(card, slot) or DEFAULT_ANSWER
        else:
            other_text = DEFAULT_ANSWER

    return ResumePlan(
        resume_token=token,
        slot_patch=patch,
        other_text=other_text,
        skip=False,
    )


def _first_slot(card: ClarifyCard) -> str:
    if card.slots:
        return card.slots[0]
    for question in card.questions:
        slot = _text(question.get("slot"))
        if slot:
            return slot
    return ""


def _first_option(card: ClarifyCard, slot: str) -> str:
    for question in card.questions:
        if _text(question.get("slot")) != slot:
            continue
        options = question.get("options") or ()
        for option in options:
            if isinstance(option, Mapping):
                value = _pick(option, "value", "id", "label")
            else:
                value = option
            if _text(value):
                return _text(value)
    return ""


def card_key(card: ClarifyCard) -> str:
    """卡片去重键：优先 cardId，缺失时回退 round+token。"""
    return card.card_id or f"{card.round}:{card.resume_token}"


def build_followup_resume_plan(card: ClarifyCard) -> ResumePlan:
    """后续轮次（或前一轮留有空槽时）的确定性补槽计划：按问题选项/默认值填满所有槽。"""
    patch: dict[str, Any] = {}
    for question in card.questions:
        slot = _text(question.get("slot"))
        if not slot or slot in patch:
            continue
        value = ""
        for option in question.get("options") or ():
            if isinstance(option, Mapping):
                option = _pick(option, "value", "id", "label")
            if _text(option):
                value = _text(option)
                break
        if not value:
            value = _text(question.get("defaultIfSkipped")) or DEFAULT_ANSWER
        patch[slot] = value
    for slot in card.slots:
        if slot and slot not in patch:
            patch[slot] = DEFAULT_ANSWER
    return ResumePlan(resume_token=card.resume_token, slot_patch=patch, skip=False)


def build_resume_body(plan: ResumePlan) -> dict[str, Any]:
    """生成 ``TaskClarifyRequest`` 请求体：只带非空可选字段，token 必填。"""
    if not plan.resume_token:
        raise ValueError("resume_token 不能为空")
    body: dict[str, Any] = {"resume_token": plan.resume_token}
    if plan.slot_patch:
        body["slot_patch"] = {
            str(key): value for key, value in plan.slot_patch.items()
        }
    if plan.other_text:
        body["other_text"] = plan.other_text
    if plan.skip:
        body["skip"] = True
    return body


def sanitize_resume_response(payload: Any) -> dict[str, Any]:
    """只保留可入报告的响应字段（ok / card_version / new_intents 计数 / HTTP 码）。"""
    data = _as_mapping(payload)
    body = _as_mapping(data.get("data")) if "data" in data else data
    intents = body.get("new_intents", body.get("newIntents"))
    return {
        "_http": data.get("_http"),
        "ok": bool(body.get("ok")),
        "card_version": body.get("card_version", body.get("cardVersion")),
        "new_intents_count": len(intents) if isinstance(intents, (list, tuple)) else 0,
    }


def check_idempotent_replay(
    responses: Sequence[Mapping[str, Any]],
    side_effect_counts: Mapping[str, int],
    *,
    expected_submissions: int = 3,
    expected_effects: Mapping[str, int] | None = None,
) -> dict[str, Any]:
    """同 resumeToken 连提 N 次的幂等核对（副作用计数由调用方注入）。

    Returns:
        ``{"ok": bool, "problems": [...], "card_versions": [...], "effects": {...}}``
    """
    problems: list[str] = []
    if len(responses) != expected_submissions:
        problems.append(
            f"同 token 需连续提交 {expected_submissions} 次，实际 {len(responses)} 次"
        )
    for index, response in enumerate(responses, 1):
        data = _as_mapping(response)
        body = _as_mapping(data.get("data")) if "data" in data else data
        if not bool(body.get("ok")):
            problems.append(f"第 {index} 次续跑未被受理（ok=false）")

    versions = []
    for response in responses:
        data = _as_mapping(response)
        body = _as_mapping(data.get("data")) if "data" in data else data
        versions.append(_pick(body, "card_version", "cardVersion"))
    non_null = [version for version in versions if version is not None]
    if not non_null:
        problems.append("所有响应都缺 card_version（无法确认幂等命中首次结果）")
    elif len(set(non_null)) > 1:
        problems.append(f"card_version 不一致：{versions}（同 token 应返回首次结果）")

    expected = dict(expected_effects or {})
    for name, expected_value in expected.items():
        actual = int(side_effect_counts.get(name, 0))
        if actual != int(expected_value):
            problems.append(
                f"副作用 {name} 计数={actual}，期望={expected_value}（同 token 只应执行一次）"
            )
    return {
        "ok": not problems,
        "problems": problems,
        "card_versions": versions,
        "effects": dict(side_effect_counts),
    }


def expected_completion_status(expect: Mapping[str, Any]) -> bool | None:
    """从 ``expect.completion`` 读取期望完成口径；非布尔返回 ``None``。"""
    value = _as_mapping(expect).get("completion")
    return value if isinstance(value, bool) else None


_CANCEL_MARKERS = ("先不发", "不发", "取消", "算了", "不用", "别发")
_NOOP_SUMMARY_MARKERS = ("未发送", "没有发送", "不发送", "未执行", "没有执行", "取消发送", "取消")


def clarify_completion_mismatch(
    expect: Mapping[str, Any],
    task_status: Any,
    summary: Any,
    context: Mapping[str, Any] | None,
    category: str,
) -> bool:
    """clarify 用例完成口径核对。

    ``clarify_other`` 中用户明确「先不发/取消」属于用户主动终止交付：任务正常收口
    （done）且最终回复明确说明未执行/已取消，不算 completion 口径不一致。
    """
    expected = expected_completion_status(expect)
    actual = str(task_status or "") == "done"
    mismatch = expected is not None and expected != actual
    if (
        mismatch
        and expected is False
        and actual
        and category == "clarify_other"
    ):
        ctx = _as_mapping(context)
        context_text = " ".join(
            _text(ctx.get(key)) for key in ("clarify_answer", "clarify_other_text", "clarify_action")
        )
        summary_text = str(summary or "")
        if any(word in context_text for word in _CANCEL_MARKERS) and any(
            word in summary_text for word in _NOOP_SUMMARY_MARKERS
        ):
            return False
    return mismatch


@dataclass
class ClarifyDriver:
    """clarify 用例编排器（外部动作全部注入；本 Lane 不真跑）。

    注入点（实跑时由 ``run_live`` 绑定 HTTP/DB；单测用假件）：
    - ``submit_goal(goal)`` → ``(session_id, task_id)``；
    - ``wait_card(session_id, task_id)`` → ``ClarifyCard | None``；
    - ``post_resume(task_id, body)`` → 原始响应 dict；
    - ``wait_terminal(task_id)`` → 任务详情 dict；
    - ``count_side_effects(case_id, detail)`` → 副作用计数（如 ``file_write``）。
    """

    submit_goal: Callable[[str], tuple[str, int]]
    wait_card: Callable[[str, int], ClarifyCard | None]
    post_resume: Callable[[int, Mapping[str, Any]], Mapping[str, Any]]
    wait_terminal: Callable[[int], Mapping[str, Any]]
    count_side_effects: Callable[[str, Mapping[str, Any]], Mapping[str, int]]
    clock: Callable[[], float] | None = None
    #: 可选：多轮澄清等待下一张未处理卡片（seen 为已处理 card_key 集合）。
    wait_next_card: Callable[[str, int, set[str]], ClarifyCard | None] | None = None

    def run(self, case: Any) -> dict[str, Any]:
        """跑一条 clarify 用例并返回可入 JSON 的记录（不含 token）。"""
        import time as _time

        started = (self.clock or _time.monotonic)()
        record: dict[str, Any] = {
            "case_id": case.case_id,
            "category": case.category,
            "status": "executed",
            "driver": "clarify",
        }
        try:
            session_id, task_id = self.submit_goal(case.goal)
            record["session_id"] = session_id
            record["task_id"] = task_id

            card = self.wait_card(session_id, task_id)
            if card is None:
                record.update(
                    {
                        "status": "runner_error",
                        "error": (
                            "未检测到 awaiting_input 的澄清卡（metadata.clarify 缺失或已 resolved）；"
                            "任务可能仍在等待输入，需主控停止/清理"
                        ),
                    }
                )
                return record
            context = dict(case.context or {})
            submissions = (
                int(context.get("resume_submissions") or 0)
                if case.category == "clarify_idempotent"
                else 1
            )
            submissions = max(1, submissions)
            cards: list[ClarifyCard] = [card]
            plans: list[ResumePlan] = []
            responses: list[dict[str, Any]] = []
            primary_responses: list[dict[str, Any]] = []
            seen_keys: set[str] = set()
            for round_index in range(2):
                seen_keys.add(card_key(card))
                plan = (
                    build_resume_plan(context, card)
                    if round_index == 0
                    else build_followup_resume_plan(card)
                )
                plans.append(plan)
                count = submissions if round_index == 0 else 1
                for _ in range(count):
                    sanitized = sanitize_resume_response(
                        self.post_resume(task_id, build_resume_body(plan))
                    )
                    responses.append(sanitized)
                    if round_index == 0:
                        primary_responses.append(sanitized)
                if round_index >= 1 or self.wait_next_card is None:
                    break
                next_card = self.wait_next_card(session_id, task_id, set(seen_keys))
                if next_card is None:
                    break
                card = next_card
                cards.append(card)
            plan = plans[0]
            record["card"] = cards[0].public()
            record["cards"] = [item.public() for item in cards]
            record["resume_plan"] = plan.public()
            record["resume_plans"] = [item.public() for item in plans]
            record["resume_responses"] = responses

            detail = self.wait_terminal(task_id)
            steps = detail.get("steps") or []
            record.update(
                {
                    "task_status": detail.get("status"),
                    "steps": len(steps),
                    "tokens_used": detail.get("tokens_used"),
                    "retry_count": detail.get("retry_count") or 0,
                    "result_summary": str(detail.get("result_summary") or "")[:200],
                    "error_message": str(detail.get("error_message") or "")[:200],
                }
            )

            effects = dict(self.count_side_effects(case.case_id, detail) or {})
            record["side_effect_counts"] = effects
            if case.category == "clarify_idempotent":
                # 按用例声明的副作用种类核对“同 token 只执行一次”。
                if "file" in case.case_id:
                    expected_effects = {"file_write": 1}
                elif "daymind" in case.case_id:
                    expected_effects = {"daymind_create_task": 1}
                elif "kwey" in case.case_id:
                    expected_effects = {"kwey_write": 1}
                else:
                    expected_effects = None
                record["idempotency"] = check_idempotent_replay(
                    primary_responses,
                    effects,
                    expected_submissions=submissions,
                    expected_effects=expected_effects,
                )
            if plan.other_text:
                # other_text 不一定产生 new_intents（能映射到槽位时只补槽）；
                # 这里只记录是否出现新意图，供主控按用例 expected_min_outcome 判定。
                intent_counts = [
                    int(response.get("new_intents_count") or 0)
                    for response in primary_responses
                ]
                record["other_text"] = {
                    "new_intents_counts": intent_counts,
                    "new_intents_seen": any(intent_counts),
                }

            expected = expected_completion_status(dict(case.expect or {}))
            actual_completed = str(detail.get("status") or "") == "done"
            mismatch = clarify_completion_mismatch(
                dict(case.expect or {}),
                detail.get("status"),
                str(detail.get("result_summary") or ""),
                context,
                str(case.category or ""),
            )
            if (
                expected is False
                and actual_completed
                and not mismatch
                and str(case.category or "") == "clarify_other"
            ):
                record["completion_note"] = "用户在澄清中取消/明确不发，任务正常收口且说明未执行"
            record["completion_mismatch"] = mismatch
            record["elapsed_s"] = round((self.clock or _time.monotonic)() - started, 1)
            return record
        except Exception as exc:  # noqa: BLE001 - 单例失败不阻断整套评测
            record.update(
                {
                    "status": "runner_error",
                    "error": _redact(f"{type(exc).__name__}: {exc}")[:300],
                    "elapsed_s": round((self.clock or _time.monotonic)() - started, 1),
                }
            )
            return record


__all__ = [
    "CARD_STATUSES",
    "CARD_STATUS_AWAITING",
    "CARD_STATUS_EXPIRED",
    "CARD_STATUS_RESOLVED",
    "CARD_STATUS_SUPERSEDED",
    "ClarifyCard",
    "ClarifyDriver",
    "DEFAULT_ANSWER",
    "ResumePlan",
    "TOKEN_MASK",
    "build_followup_resume_plan",
    "build_resume_body",
    "build_resume_plan",
    "card_key",
    "clarify_completion_mismatch",
    "check_idempotent_replay",
    "expected_completion_status",
    "extract_clarify_card",
    "find_latest_clarify_card",
    "sanitize_resume_response",
]