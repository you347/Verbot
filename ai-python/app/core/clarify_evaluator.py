"""本文件用途
------------
clarify 评估器（SE-6B 动作 1）：把「任务草稿」对照「验收判据」找出信息缺口（defects），
把缺陷归约到槽位（gaps），按四路优先级决定处置（routes），只对**必须问**的 blocking
槽位生成 **≤3** 个澄清问题（questions）。

依据契约
--------
- ``contracts/ws/events.md`` §5.3 SE 扩展字段（``metadata.clarify``，SE-0 冻结）：
  ``questions`` 元素结构固定为 ``{slot, question, options[], allowOther:true, defaultIfSkipped}``。
- ``contracts/openapi/java-api.yaml`` / ``contracts/openapi/python-internal.yaml``
  ``/api/v1/tasks/{task_id}/clarify``（request/response 只增不改）。
- ``doc/架构决策记录.md`` **D58**（§16.8）：clarify 是 evaluator 驱动的新挂起类型
  （与 plan 确认 / tool_permission 并列），复用 interrupt/resume。
- ``doc/电子规划/se/cards/SE-6B-CLARIFY-BE.md`` 动作 1 / 动作 4、V-1~V-4 / V-8 / V-10。

硬约束（逐条对应卡面「零 LLM 铁律」）
-------------------------------------
1. **纯函数：零 IO、零 LLM、零全局状态** —— 不查库、不调模型、不写 Redis、不打日志。
   真正的 IO（Redis / 记忆 / WS）在 ``app/core/clarify.py``；本文件只**返回**「该记什么日志」的
   文本（``route["log"]``），由节点负责落日志。
2. 输出结构严格为 ``{defects, routes, questions, needClarify}``（``evaluate``），可独立单测。
3. 四路优先级 **TOOL_RESOLVABLE > SAFE_DEFAULT > ASK_USER > UNRESOLVABLE**；
   记忆命中（复用既有事实）属于 **SAFE_DEFAULT** 的一种（``source=match_memory``），
   位置在「工具可解」之后、「安全默认」之前 —— 记住的事实比盲猜默认更可信，
   两者都**不追问**，故不改变冻结的四路优先级。

判据（criteria）元素结构
------------------------
``{"slot": 槽位名, ...}``，可选键：

===================  ==========================================================
``label``            人类可读名（缺省=slot）
``why``              为什么需要（→ gap.why_needed；缺省通用文案）
``blocks``           阻塞什么（→ gap.blocks_what；缺省 required 时 ``["plan"]``）
``required``         是否 blocking，缺省 True；False = 非阻塞（永不追问）
``askable``          是否可问人，缺省 True；False = 无解时记 UNRESOLVABLE
``kind``             值校验：``non_empty_text`` / ``absolute_path`` / ``file_path`` /
                     ``dir_path`` / ``int`` / ``enum`` / ``regex``（缺省不校验格式）
``min`` / ``max``    ``kind == "int"`` 的范围
``options``          ``kind == "enum"`` 的合法值；同时作为提问选项（非穷举）
``pattern``          ``kind == "regex"`` 的模式
``question``         定制提问文案（缺省用 label + why 拼）
``keywords``         ``normalizeOther`` 的「其他补充」关键词
``safe_default``    安全默认 → 直接 SAFE_DEFAULT 路由（**不追问**，记 defaultIfSkipped）
``default_if_skipped``  软默认 → 仍然追问，但用户「跳过」时按它降级（V-7）
``reusable``         升级判据：是否跨会话稳定（False = 永不升 knowledge 层）
``global_category``  knowledge 层的 ``global_memories.category``（缺省 preference）
``memory_category``  info 层的 ``agent_memories.category``（缺省 task_preference）
===================  ==========================================================
"""

from __future__ import annotations

import re
from collections.abc import Iterable, Mapping, Sequence
from typing import Any, Optional

__all__ = [
    "MAX_CLARIFY_QUESTIONS",
    "ROUTE_ASK_USER",
    "ROUTE_PRIORITY",
    "ROUTE_SAFE_DEFAULT",
    "ROUTE_TOOL_RESOLVABLE",
    "ROUTE_UNRESOLVABLE",
    "buildQuestions",
    "detectDefects",
    "evaluate",
    "needClarify",
    "normalizeOther",
    "routeGaps",
    "shouldEscalateToKnowledge",
    "toGaps",
]

# ---------------------------------------------------------------------------
# 四路路由（名字与卡面 / D58 一致，冻结；不得改名）
# ---------------------------------------------------------------------------

ROUTE_TOOL_RESOLVABLE = "TOOL_RESOLVABLE"
ROUTE_SAFE_DEFAULT = "SAFE_DEFAULT"
ROUTE_ASK_USER = "ASK_USER"
ROUTE_UNRESOLVABLE = "UNRESOLVABLE"

#: 优先级（高 → 低）。``routeGaps`` 的判定顺序即此顺序。
ROUTE_PRIORITY: tuple[str, ...] = (
    ROUTE_TOOL_RESOLVABLE,
    ROUTE_SAFE_DEFAULT,
    ROUTE_ASK_USER,
    ROUTE_UNRESOLVABLE,
)

#: 单张澄清卡最多问题数（events.md §5.3 / D58：``questions`` ≤ 3）。
MAX_CLARIFY_QUESTIONS = 3

#: 「含糊到无法据此执行」的取值（小写比较）。命中即产出一条 ambiguous 缺陷。
_AMBIGUOUS_VALUES: frozenset[str] = frozenset(
    {
        "随便",
        "都行",
        "任意",
        "任何",
        "某个",
        "一些",
        "一点",
        "看着办",
        "不确定",
        "不知道",
        "待定",
        "any",
        "anything",
        "whatever",
        "unknown",
        "tbd",
    }
)

#: 一次性信号（出现即不升 knowledge 层：下次省不了问题）。
_ONE_OFF_MARKERS: tuple[str, ...] = ("本次", "这次", "临时", "今天", "本单", "当下", "仅此")

#: 绝对路径前缀：``C:\`` / ``C:/`` / UNC ``\\`` / POSIX ``/``（纯字符串判定，不碰文件系统）。
_ABS_PATH_RE = re.compile(r"^(?:[A-Za-z]:[\\/]|\\\\|/)")

#: 日期形（2026-11 / 2026年11）= 一次性取值，不升 knowledge。
_DATE_LIKE_RE = re.compile(r"\d{4}\s*[-/年]\s*\d{1,2}")

#: 「其他补充」分句分隔符（保留原句，不做任何丢弃）。
_CLAUSE_SPLIT_RE = re.compile(r"[;；\n]+|[，,。]+")

#: gap 未提供默认值时用的哨兵（``None`` 是合法的「显式无默认」语义之外的取值）。
_MISSING = object()

_SLOT_META_KEYS: tuple[str, ...] = (
    "label",
    "why",
    "blocks",
    "required",
    "askable",
    "min",
    "max",
    "options",
    "pattern",
    "question",
    "keywords",
    "safe_default",
    "default_if_skipped",
    "reusable",
    "global_category",
    "memory_category",
    "examples",
)


# ---------------------------------------------------------------------------
# 内部小工具（全部纯函数）
# ---------------------------------------------------------------------------


def _text(value: Any) -> str:
    """把任意草稿值归一成可判定的文本（零 IO；容器按分隔符摊平）。"""
    if value is None:
        return ""
    if isinstance(value, str):
        return value.strip()
    if isinstance(value, (list, tuple, set)):
        return ", ".join(str(item).strip() for item in value if str(item).strip())
    if isinstance(value, Mapping):
        return ", ".join(f"{k}={v}" for k, v in value.items() if str(v).strip())
    return str(value).strip()


def _is_blank(value: Any) -> bool:
    if value is None:
        return True
    if isinstance(value, str):
        return not value.strip()
    if isinstance(value, (list, tuple, set, Mapping)):
        return len(value) == 0
    return False


def _criteria_list(criteria: Optional[Iterable[Mapping[str, Any]]]) -> list[dict[str, Any]]:
    out: list[dict[str, Any]] = []
    for item in criteria or ():
        if not isinstance(item, Mapping):
            continue
        slot = str(item.get("slot") or "").strip()
        if not slot:
            continue
        crit = dict(item)
        crit["slot"] = slot
        out.append(crit)
    return out


def _label(crit: Mapping[str, Any]) -> str:
    return str(crit.get("label") or crit.get("slot") or "")


def _int_or_none(value: Any) -> Optional[int]:
    try:
        return int(value)
    except (TypeError, ValueError):
        return None


def _check_kind(kind: Optional[str], raw: Any, text: str, crit: Mapping[str, Any]) -> Optional[tuple[str, str]]:
    """按 ``kind`` 校验取值；返回 ``(缺陷类型, 细节)`` 或 ``None``（合法）。

    **只做字符串/数值判定，不触盘**：文件是否存在由执行期工具负责（这里只保证「可执行」的最小形状）。
    """
    kind = (kind or "").strip()
    if not kind or kind == "non_empty_text":
        return None
    if kind in ("absolute_path", "file_path", "dir_path"):
        if not _ABS_PATH_RE.match(text):
            return ("invalid", f"需要绝对路径（当前：{text}）")
        return None
    if kind == "int":
        number = _int_or_none(raw if isinstance(raw, (int, float)) else text)
        if number is None:
            return ("invalid", f"需要整数（当前：{text}）")
        low = _int_or_none(crit.get("min"))
        high = _int_or_none(crit.get("max"))
        if low is not None and number < low:
            return ("invalid", f"取值小于下限 {low}（当前：{number}）")
        if high is not None and number > high:
            return ("invalid", f"取值大于上限 {high}（当前：{number}）")
        return None
    if kind == "enum":
        options = [str(item) for item in (crit.get("options") or ())]
        if options and text not in options:
            return ("invalid", f"不在允许取值内（当前：{text}；允许：{'/'.join(options[:6])}）")
        return None
    if kind == "regex":
        pattern = crit.get("pattern")
        if not pattern:
            return None
        try:
            if re.fullmatch(str(pattern), text) is None:
                return ("invalid", "格式不匹配（pattern 不通过）")
        except re.error:  # 判据本身写错时 fail-open，不因判据配置错误卡住任务
            return None
        return None
    # 未知 kind：fail-open（不认识的判据不阻断执行），由调用方在 criteria 上自查。
    return None


def _defect(crit: Mapping[str, Any], kind: str, detail: str) -> dict[str, Any]:
    """一条缺陷（自带判据元数据，``toGaps(defects)`` 因此可以单参调用）。"""
    defect: dict[str, Any] = {
        "slot": crit["slot"],
        "kind": kind,
        "detail": detail,
        "label": _label(crit),
    }
    for key in _SLOT_META_KEYS:
        if key in crit:
            defect[key] = crit[key]
    return defect


# ---------------------------------------------------------------------------
# 动作 1-①：detectDefects —— 对照 criteria 检 draft 的信息缺口（纯规则）
# ---------------------------------------------------------------------------


def detectDefects(
    draft: Optional[Mapping[str, Any]],
    criteria: Optional[Iterable[Mapping[str, Any]]],
) -> list[dict[str, Any]]:
    """检出 ``draft`` 相对 ``criteria`` 的信息缺口。

    Args:
        draft: 任务草稿（``{slot: value}``），缺槽位即视为未提供。
        criteria: 判据列表（结构见模块 docstring）。

    Returns:
        缺陷列表，每项 ``{slot, kind, detail, label, ...判据元数据}``；
        ``kind`` ∈ ``missing`` / ``empty`` / ``ambiguous`` / ``invalid``。
        同一槽位可能有多条缺陷（如「空白」+「相对路径」不会同时出现，但外部可能叠加多条判据）。
    """
    draft_map: Mapping[str, Any] = draft or {}
    defects: list[dict[str, Any]] = []
    for crit in _criteria_list(criteria):
        slot = crit["slot"]
        raw = draft_map.get(slot)
        text = _text(raw)
        if _is_blank(raw):
            kind = "missing" if raw is None else "empty"
            detail = "草稿未提供该槽位" if raw is None else "槽位值为空白"
            defects.append(_defect(crit, kind, detail))
            continue
        if text.lower() in _AMBIGUOUS_VALUES:
            defects.append(_defect(crit, "ambiguous", f"取值过于含糊（{text}），无法据此执行"))
            continue
        problem = _check_kind(crit.get("kind"), raw, text, crit)
        if problem is not None:
            defects.append(_defect(crit, problem[0], problem[1]))
    return defects


# ---------------------------------------------------------------------------
# 动作 1-②：toGaps —— 缺陷归约到槽位
# ---------------------------------------------------------------------------


def toGaps(
    defects: Sequence[Mapping[str, Any]],
    criteria: Optional[Iterable[Mapping[str, Any]]] = None,
) -> list[dict[str, Any]]:
    """把缺陷**按槽位归约**成 gap，每 gap 必带 ``{slot, why_needed, blocks_what}``。

    ``criteria`` 可选：给定时用最新判据元数据覆盖缺陷里携带的旧元数据（判据热更新场景）。
    """
    crit_index = {crit["slot"]: crit for crit in _criteria_list(criteria)}
    order: list[str] = []
    merged: dict[str, dict[str, Any]] = {}
    for defect in defects or ():
        if not isinstance(defect, Mapping):
            continue
        slot = str(defect.get("slot") or "").strip()
        if not slot:
            continue
        meta = {key: defect[key] for key in _SLOT_META_KEYS if key in defect}
        meta.update({key: value for key, value in (crit_index.get(slot) or {}).items() if key != "slot"})
        entry = merged.get(slot)
        if entry is None:
            order.append(slot)
            entry = {
                "slot": slot,
                "label": str(meta.get("label") or slot),
                "why_needed": str(
                    meta.get("why") or f"缺少「{meta.get('label') or slot}」时无法可靠地规划与执行"
                ),
                "blocks_what": list(
                    meta.get("blocks")
                    or (["plan", "execute"] if meta.get("required", True) else [])
                ),
                "blocking": bool(meta.get("required", True)),
                "askable": bool(meta.get("askable", True)),
                "options": list(meta.get("options") or ()),
                "examples": list(meta.get("examples") or ()),
                "question": str(meta.get("question") or ""),
                "keywords": [str(item) for item in (meta.get("keywords") or ())],
                "safe_default": meta.get("safe_default", _MISSING),
                "default_if_skipped": meta.get("default_if_skipped", _MISSING),
                "reusable": meta.get("reusable", _MISSING),
                "global_category": meta.get("global_category"),
                "memory_category": meta.get("memory_category"),
                "defects": [],
            }
            merged[slot] = entry
        elif not entry["keywords"] and meta.get("keywords"):
            entry["keywords"] = [str(item) for item in meta["keywords"]]
        entry["defects"].append(
            {"kind": defect.get("kind"), "detail": defect.get("detail")}
        )
    return [merged[slot] for slot in order]


# ---------------------------------------------------------------------------
# 动作 1-③：routeGaps —— 四路优先级 + ASK_USER 前查记忆去重
# ---------------------------------------------------------------------------


def _tool_name(entry: Any) -> Optional[str]:
    """归一 ``tools`` 映射的取值：``"file_search"`` / ``["a","b"]`` / ``{"tool": "a"}``。"""
    if entry is None:
        return None
    if isinstance(entry, str):
        return entry.strip() or None
    if isinstance(entry, Mapping):
        name = entry.get("tool") or entry.get("name")
        return str(name).strip() if name else None
    if isinstance(entry, (list, tuple)):
        for item in entry:
            name = _tool_name(item)
            if name:
                return name
    return None


def _memory_hit(entry: Any) -> Optional[dict[str, Any]]:
    """归一 ``memory`` 映射的取值：``{"value":…, "layer":…, "memory_id":…}`` 或裸值。"""
    if entry is None:
        return None
    if isinstance(entry, Mapping):
        value = entry.get("value")
        if _is_blank(value):
            return None
        return {
            "value": value,
            "layer": str(entry.get("layer") or "agent_memories"),
            "memory_id": entry.get("memory_id"),
            "confidence": entry.get("confidence"),
        }
    if _is_blank(entry):
        return None
    return {"value": entry, "layer": "agent_memories", "memory_id": None, "confidence": None}


def _memory_log(slot: str, hit: Mapping[str, Any]) -> str:
    """命中日志文案（**由纯函数产出文本、由节点落日志**，保持本模块零 IO）。"""
    return (
        f"clarify 记忆命中：slot={slot} 层={hit.get('layer')} "
        f"memory_id={hit.get('memory_id')} → 复用既有事实，不再追问"
    )


def routeGaps(
    gaps: Sequence[Mapping[str, Any]],
    context: Optional[Mapping[str, Any]] = None,
) -> list[dict[str, Any]]:
    """按四路优先级给每个 gap 定处置。

    Args:
        gaps: ``toGaps`` 的输出。
        context: ``{tools, memory, defaults}``：
            ``tools``    ``{slot: 工具名 | [工具名…] | {"tool": 名}}``（可解即不追问）；
            ``memory``   ``{slot: {"value","layer","memory_id"}}``（**ASK_USER 前**命中去重）；
            ``defaults`` ``{slot: 安全默认值}``（不追问，记 ``defaultIfSkipped``）。

    Returns:
        route 列表，每项 ``{slot, route, blocking, reason, ...}``；
        记忆命中项额外带 ``source="match_memory"`` / ``matched_memory`` / ``log``。
    """
    ctx = context or {}
    tools = ctx.get("tools") or {}
    memory = ctx.get("memory") or {}
    defaults = ctx.get("defaults") or {}

    routes: list[dict[str, Any]] = []
    for gap in gaps or ():
        slot = str(gap.get("slot") or "").strip()
        if not slot:
            continue
        blocking = bool(gap.get("blocking", True))
        askable = bool(gap.get("askable", True))
        route: dict[str, Any] = {"slot": slot, "blocking": blocking, "askable": askable}

        tool = _tool_name(tools.get(slot)) if isinstance(tools, Mapping) else None
        hit = _memory_hit(memory.get(slot)) if isinstance(memory, Mapping) else None
        default = defaults.get(slot, _MISSING) if isinstance(defaults, Mapping) else _MISSING
        safe_default = gap.get("safe_default", _MISSING)
        if default is _MISSING:
            default = safe_default

        if tool:
            route.update(
                {
                    "route": ROUTE_TOOL_RESOLVABLE,
                    "tool": tool,
                    "reason": f"工具 {tool} 可自动解析，无需追问",
                }
            )
        elif hit is not None:
            route.update(
                {
                    "route": ROUTE_SAFE_DEFAULT,
                    "source": "match_memory",
                    "matched_memory": hit,
                    "default_if_skipped": hit["value"],
                    "reason": "记忆命中既有事实，复用且不重复追问",
                    "log": _memory_log(slot, hit),
                }
            )
        elif default is not _MISSING:
            route.update(
                {
                    "route": ROUTE_SAFE_DEFAULT,
                    "source": "default",
                    "default_if_skipped": default,
                    "reason": "存在安全默认，按默认继续且不追问",
                }
            )
        elif blocking and askable:
            soft_default = gap.get("default_if_skipped", _MISSING)
            route.update(
                {
                    "route": ROUTE_ASK_USER,
                    "reason": "无工具/记忆/默认可用，且阻塞执行 → 必须问用户（≤3 问）",
                    "default_if_skipped": None if soft_default is _MISSING else soft_default,
                    "options": list(gap.get("options") or ()),
                    "question": str(gap.get("question") or ""),
                    "label": gap.get("label"),
                    "why_needed": gap.get("why_needed"),
                    "keywords": list(gap.get("keywords") or ()),
                }
            )
        else:
            reason = (
                "非阻塞槽位（不追问，按假设继续）"
                if not blocking
                else "不可向用户追问（askable=false）且无自动解法"
            )
            route.update({"route": ROUTE_UNRESOLVABLE, "reason": reason})
        routes.append(route)
    return routes


# ---------------------------------------------------------------------------
# 动作 1-④：buildQuestions —— ≤3 问，只 blocking，allowOther 恒 true
# ---------------------------------------------------------------------------


def _question_text(route: Mapping[str, Any]) -> str:
    custom = str(route.get("question") or "").strip()
    if custom:
        return custom
    label = str(route.get("label") or route.get("slot") or "")
    why = str(route.get("why_needed") or "").strip()
    base = f"请补充「{label}」"
    return f"{base}：{why}" if why else base


def _question_options(route: Mapping[str, Any]) -> list[str]:
    """选项**非穷举**（前端恒有 allowOther）；这里只给「常见候选」，最多 6 个。"""
    options = [str(item) for item in (route.get("options") or ()) if str(item).strip()]
    if not options:
        options = [str(item) for item in (route.get("examples") or ()) if str(item).strip()]
    return options[:6]


def buildQuestions(askUserGaps: Sequence[Mapping[str, Any]]) -> list[dict[str, Any]]:
    """只为 **blocking 且路由为 ASK_USER** 的槽位建问题，最多 ``MAX_CLARIFY_QUESTIONS`` 个。

    入参可以是 ``routeGaps`` 的输出（带 ``route`` 键），也可以是 gap 列表
    （缺 ``route`` 键时按「blocking + askable」视作 ASK_USER），便于单测直接喂 gap。

    Returns:
        ``[{slot, question, options[], allowOther:true, defaultIfSkipped}]``（events.md §5.3 冻结结构）。
    """
    questions: list[dict[str, Any]] = []
    seen: set[str] = set()
    for item in askUserGaps or ():
        if not isinstance(item, Mapping):
            continue
        slot = str(item.get("slot") or "").strip()
        if not slot or slot in seen:
            continue
        if not bool(item.get("blocking", True)):
            continue
        route = item.get("route")
        if route is not None and route != ROUTE_ASK_USER:
            continue
        if route is None and not bool(item.get("askable", True)):
            continue
        seen.add(slot)
        questions.append(
            {
                "slot": slot,
                "question": _question_text(item),
                "options": _question_options(item),
                "allowOther": True,
                "defaultIfSkipped": item.get("default_if_skipped"),
            }
        )
        if len(questions) >= MAX_CLARIFY_QUESTIONS:
            break
    return questions


# ---------------------------------------------------------------------------
# 动作 1-⑤：needClarify + 总入口
# ---------------------------------------------------------------------------


def needClarify(routes: Sequence[Mapping[str, Any]]) -> bool:
    """有 **blocking 的 ASK_USER** 才需要出澄清卡；其余（工具/默认/记忆/无解）都不出卡。"""
    for route in routes or ():
        if not isinstance(route, Mapping):
            continue
        if route.get("route") == ROUTE_ASK_USER and bool(route.get("blocking", True)):
            return True
    return False


def evaluate(
    draft: Optional[Mapping[str, Any]],
    criteria: Optional[Iterable[Mapping[str, Any]]],
    context: Optional[Mapping[str, Any]] = None,
) -> dict[str, Any]:
    """评估总入口（纯函数）：``{defects, routes, questions, needClarify}``（键集固定）。"""
    defects = detectDefects(draft, criteria)
    gaps = toGaps(defects, criteria)
    routes = routeGaps(gaps, context)
    questions = buildQuestions(routes)
    return {
        "defects": defects,
        "routes": routes,
        "questions": questions,
        "needClarify": needClarify(routes),
    }


# ---------------------------------------------------------------------------
# 动作 2 配套（纯规则）：normalizeOther —— 「其他补充」归一化，禁静默丢弃
# ---------------------------------------------------------------------------


def _slot_keywords(slot_spec: Mapping[str, Any]) -> list[str]:
    """槽位匹配关键词：slot 名 + 判据 keywords + label（去空、去重、保序）。"""
    words: list[str] = [str(slot_spec.get("slot") or "")]
    words.extend(str(item) for item in (slot_spec.get("keywords") or ()))
    words.append(str(slot_spec.get("label") or ""))
    out: list[str] = []
    for word in words:
        word = word.strip()
        if word and word not in out:
            out.append(word)
    return out


def _spec_options(slot_spec: Mapping[str, Any]) -> list[str]:
    """判据的合法选项值（兼容 ``["表格"]`` 与 ``[{"value": "表格"}]`` 两种写法）。"""
    out: list[str] = []
    for item in slot_spec.get("options") or ():
        if isinstance(item, Mapping):
            raw = item.get("value")
            if raw is None:
                raw = item.get("label")
        else:
            raw = item
        text = str(raw).strip() if raw is not None else ""
        if text and text not in out:
            out.append(text)
    return out


def _extract_value(clause: str, keyword: str) -> Optional[str]:
    """从分句里抽取值：优先取冒号/等号右侧，否则去掉关键词与连接词后的剩余部分。

    注意「盘符冒号」：``D:/work`` 里的 ``:`` 不是分隔符（其后紧跟 ``/`` 或 ``\\``），跳过。
    """
    for index, char in enumerate(clause):
        if char in "：=":
            return clause[index + 1 :].strip(" \t\"'「」『』。，,;；") or None
        if char == ":":
            next_char = clause[index + 1] if index + 1 < len(clause) else ""
            if next_char in ("/", "\\"):
                continue
            return clause[index + 1 :].strip(" \t\"'「」『』。，,;；") or None
    value = clause
    for word in (keyword, "设置为", "设为", "改成", "改为", "使用", "用", "是", "为"):
        if word and word in value:
            value = value.replace(word, " ", 1)
    value = value.strip(" \t\"'「」『』。，,;；")
    return value or None


def normalizeOther(
    otherText: Optional[str],
    slots: Optional[Iterable[Mapping[str, Any]]],
) -> dict[str, Any]:
    """把「其他补充」自由文本归一成 ``{slot_patch, new_intents}``（**不发散、不丢弃**）。

    规则（纯规则，零 LLM）：
      - 按 ``; ； ， , 。 换行`` 切分句；
      - 分句命中某槽位关键词且能抽出非空值 → ``slot_patch[slot] = 值``；
      - 其余分句 → ``new_intents``（由 Java 开新轮 + 时间线显式通知，**禁静默丢弃**）。

    Returns:
        ``{"slot_patch": {slot: value}, "new_intents": [分句…], "clauses": 分句总数}``，
        恒满足 ``len(slot_patch 的值来源) + len(new_intents) == clauses``（可单测断言）。
    """
    text = (otherText or "").strip()
    result: dict[str, Any] = {"slot_patch": {}, "new_intents": [], "clauses": 0}
    if not text:
        return result
    spec_list = [dict(item) for item in (slots or ()) if isinstance(item, Mapping)]
    clauses = [clause.strip() for clause in _CLAUSE_SPLIT_RE.split(text) if clause.strip()]
    result["clauses"] = len(clauses)
    for clause in clauses:
        mapped = False
        # ① 枚举合法选项优先：分句里直接出现某个 option（如「用表格」/只说「表格」）→ 精确补槽。
        for spec in spec_list:
            slot = str(spec.get("slot") or "").strip()
            if not slot:
                continue
            hit = next((opt for opt in _spec_options(spec) if opt.lower() in clause.lower()), None)
            if hit:
                result["slot_patch"][slot] = hit
                mapped = True
                break
        if mapped:
            continue
        # ② 关键词命中 → 抽值。
        for spec in spec_list:
            slot = str(spec.get("slot") or "").strip()
            if not slot:
                continue
            for keyword in _slot_keywords(spec):
                if keyword and keyword.lower() in clause.lower():
                    value = _extract_value(clause, keyword)
                    if value:
                        result["slot_patch"][slot] = value
                        mapped = True
                    break
            if mapped:
                break
        if not mapped:
            result["new_intents"].append(clause)
    return result


# ---------------------------------------------------------------------------
# 动作 4 配套（纯规则）：升级判据「下次能否省一个问题」
# ---------------------------------------------------------------------------


def shouldEscalateToKnowledge(
    fact: Mapping[str, Any],
    criterion: Optional[Mapping[str, Any]] = None,
) -> bool:
    """判断一条澄清事实该不该从 info 层升到 knowledge 层（共享长期记忆）。

    判据 = **下次能否省一个问题**：
      1. 值非空；
      2. 来源是用户明确回答（``source == "user"``）；默认/跳过不是稳定知识；
      3. 判据未显式标 ``reusable=False``；
      4. 不是含糊值，不含一次性信号（本次/临时/今天…），不是日期形。

    满足全部 → 升 knowledge 层（**经 Java 回调**写 ``global_memories``）；否则留 info 层
    （Python 直写 ``agent_memories``）。
    """
    merged: dict[str, Any] = dict(criterion or {})
    merged.update({key: value for key, value in (fact.get("criterion") or {}).items()})
    value = _text(fact.get("value"))
    if not value:
        return False
    if str(fact.get("source") or "user") not in ("user", "user_explicit"):
        return False
    reusable = fact.get("reusable", merged.get("reusable", _MISSING))
    if reusable is not _MISSING and not bool(reusable):
        return False
    if value.lower() in _AMBIGUOUS_VALUES:
        return False
    if any(marker in value for marker in _ONE_OFF_MARKERS):
        return False
    if _DATE_LIKE_RE.search(value):
        return False
    return True