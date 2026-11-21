"""clarify 评估器纯函数单测（SE-6B 动作 1 / V-1~V-4 / V-8 / V-10）。

被测对象 ``app.core.clarify_evaluator`` 是**纯函数**（零 IO / 零 LLM / 零全局状态）：
这里不 mock 任何外部依赖，只喂草稿 + 判据 + 上下文，断真值与优先级。
"""

from __future__ import annotations

import pytest

from app.core import clarify_evaluator as ev


def _criteria() -> list[dict]:
    return [
        {
            "slot": "target_dir",
            "label": "目标目录",
            "why": "防止文件写到错误目录",
            "kind": "absolute_path",
            "keywords": ["目录"],
        },
        {
            "slot": "output_format",
            "label": "输出格式",
            "kind": "enum",
            "options": ["Markdown", "Word", "PDF"],
            "keywords": ["格式"],
        },
    ]


# ---------------------------------------------------------------------------
# V-1：全工具可解 / 有安全默认 → needClarify=false（不出卡）
# ---------------------------------------------------------------------------


def test_empty_criteria_needs_no_clarify() -> None:
    result = ev.evaluate({}, [], {})

    assert result == {"defects": [], "routes": [], "questions": [], "needClarify": False}


def test_all_resolvable_by_tools_needs_no_clarify() -> None:
    """所有 gap 都能被工具解析 → 一条 ASK_USER 都没有 → 不出澄清卡。"""
    result = ev.evaluate(
        {},
        _criteria(),
        {"tools": {"target_dir": "file_search", "output_format": ["doc_format_detect"]}},
    )

    assert [route["route"] for route in result["routes"]] == [
        ev.ROUTE_TOOL_RESOLVABLE,
        ev.ROUTE_TOOL_RESOLVABLE,
    ]
    assert result["needClarify"] is False
    assert result["questions"] == []
    assert result["routes"][0]["tool"] == "file_search"


def test_safe_default_needs_no_clarify_and_records_default() -> None:
    result = ev.evaluate(
        {},
        [
            {"slot": "output_format", "safe_default": "Markdown"},
            {"slot": "page_size", "safe_default": 10},
        ],
        {},
    )

    assert result["needClarify"] is False
    assert [route["route"] for route in result["routes"]] == [
        ev.ROUTE_SAFE_DEFAULT,
        ev.ROUTE_SAFE_DEFAULT,
    ]
    assert result["routes"][0]["default_if_skipped"] == "Markdown"
    assert result["routes"][1]["default_if_skipped"] == 10


# ---------------------------------------------------------------------------
# V-2：ASK_USER 前查记忆去重 —— 命中即复用既有事实，不重复问（带命中日志文本）
# ---------------------------------------------------------------------------


def test_memory_hit_reuses_fact_instead_of_asking() -> None:
    result = ev.evaluate(
        {},
        [{"slot": "target_dir", "label": "目标目录", "kind": "absolute_path"}],
        {
            "memory": {
                "target_dir": {
                    "value": "D:/work/reports",
                    "layer": "agent_memories",
                    "memory_id": 88,
                }
            }
        },
    )

    assert result["needClarify"] is False
    assert result["questions"] == []
    route = result["routes"][0]
    assert route["route"] == ev.ROUTE_SAFE_DEFAULT
    assert route["source"] == "match_memory"
    assert route["default_if_skipped"] == "D:/work/reports"
    # 命中日志文案由纯函数产出、由 clarify 节点落日志（本模块零 IO）
    assert route["log"] == (
        "clarify 记忆命中：slot=target_dir 层=agent_memories memory_id=88 → 复用既有事实，不再追问"
    )


def test_memory_hit_wins_over_soft_default() -> None:
    """记忆命中优先于「跳过默认」：记住的事实比盲猜更可信，且同样不追问。"""
    result = ev.evaluate(
        {},
        [{"slot": "output_format", "default_if_skipped": "PDF"}],
        {"memory": {"output_format": {"value": "Markdown", "layer": "global_memories"}}},
    )

    assert result["needClarify"] is False
    assert result["routes"][0]["source"] == "match_memory"
    assert result["routes"][0]["default_if_skipped"] == "Markdown"


# ---------------------------------------------------------------------------
# V-4：四路优先级 TOOL_RESOLVABLE > SAFE_DEFAULT > ASK_USER > UNRESOLVABLE
# ---------------------------------------------------------------------------


def test_four_route_priority() -> None:
    gaps = ev.toGaps(
        [
            {"slot": "s_tool"},
            {"slot": "s_default"},
            {"slot": "s_ask"},
            {"slot": "s_unresolvable", "askable": False},
        ]
    )
    routes = ev.routeGaps(
        gaps,
        {
            # s_tool 同时具备「工具 + 默认」→ 必须走 TOOL（优先级最高）
            "tools": {"s_tool": "file_search"},
            "defaults": {"s_tool": "ignored", "s_default": "by-default"},
            "memory": {},
        },
    )

    assert [route["route"] for route in routes] == [
        ev.ROUTE_TOOL_RESOLVABLE,
        ev.ROUTE_SAFE_DEFAULT,
        ev.ROUTE_ASK_USER,
        ev.ROUTE_UNRESOLVABLE,
    ]
    assert ev.ROUTE_PRIORITY == (
        ev.ROUTE_TOOL_RESOLVABLE,
        ev.ROUTE_SAFE_DEFAULT,
        ev.ROUTE_ASK_USER,
        ev.ROUTE_UNRESOLVABLE,
    )
    assert routes[0]["tool"] == "file_search"
    assert routes[1]["default_if_skipped"] == "by-default"
    assert ev.needClarify(routes) is True


def test_tool_beats_task_permission_ask() -> None:
    """有工具可用时即使 askable=True 也不问用户（TOOL > ASK_USER）。"""
    gaps = ev.toGaps([{"slot": "qty", "askable": True}])
    routes = ev.routeGaps(gaps, {"tools": {"qty": "count_files"}, "defaults": {}})

    assert routes[0]["route"] == ev.ROUTE_TOOL_RESOLVABLE
    assert ev.needClarify(routes) is False


# ---------------------------------------------------------------------------
# V-3：questions ≤3、allowOther 全 true、只 blocking 槽位
# ---------------------------------------------------------------------------


def test_questions_capped_at_three_and_only_blocking() -> None:
    criteria = [
        {"slot": f"blocking_{index}", "required": True} for index in range(5)
    ] + [{"slot": "optional_slot", "required": False}]
    result = ev.evaluate({}, criteria, {})

    questions = result["questions"]
    assert len(questions) == ev.MAX_CLARIFY_QUESTIONS == 3
    assert [question["slot"] for question in questions] == [
        "blocking_0",
        "blocking_1",
        "blocking_2",
    ]
    assert all(question["allowOther"] is True for question in questions)
    assert all(set(question) == {"slot", "question", "options", "allowOther", "defaultIfSkipped"} for question in questions)
    assert result["needClarify"] is True


def test_non_blocking_and_unaskable_are_unresolvable_not_asked() -> None:
    result = ev.evaluate(
        {},
        [
            {"slot": "optional", "required": False},
            {"slot": "silent", "askable": False},
        ],
        {},
    )

    assert [route["route"] for route in result["routes"]] == [
        ev.ROUTE_UNRESOLVABLE,
        ev.ROUTE_UNRESOLVABLE,
    ]
    assert result["needClarify"] is False
    assert result["questions"] == []


def test_question_carries_soft_default_and_options() -> None:
    result = ev.evaluate(
        {},
        [
            {
                "slot": "output_format",
                "question": "要哪种格式？",
                "options": ["Markdown", "Word"],
                "default_if_skipped": "Markdown",
            }
        ],
        {},
    )

    question = result["questions"][0]
    assert question["question"] == "要哪种格式？"
    assert question["options"] == ["Markdown", "Word"]
    assert question["defaultIfSkipped"] == "Markdown"
    assert question["allowOther"] is True


# ---------------------------------------------------------------------------
# detectDefects / toGaps：缺陷种类与槽位归约
# ---------------------------------------------------------------------------


def test_detect_defects_kinds() -> None:
    criteria = [
        {"slot": "a", "kind": "non_empty_text"},
        {"slot": "b", "kind": "non_empty_text"},
        {"slot": "c", "kind": "non_empty_text"},
        {"slot": "d", "kind": "absolute_path"},
        {"slot": "e", "kind": "int", "min": 1, "max": 5},
        {"slot": "f", "kind": "enum", "options": ["x", "y"]},
        {"slot": "ok", "kind": "non_empty_text"},
    ]
    draft = {
        "a": None,
        "b": "   ",
        "c": "随便",
        "d": "relative/dir",
        "e": 9,
        "f": "z",
        "ok": "fine",
    }

    defects = ev.detectDefects(draft, criteria)
    by_slot = {defect["slot"]: defect["kind"] for defect in defects}

    assert by_slot == {
        "a": "missing",
        "b": "empty",
        "c": "ambiguous",
        "d": "invalid",
        "e": "invalid",
        "f": "invalid",
    }


def test_to_gaps_reduces_by_slot_and_keeps_required_fields() -> None:
    defects = ev.detectDefects(
        {},
        [
            {"slot": "target_dir", "label": "目标目录", "why": "避免写错位置", "blocks": ["execute"]},
            {"slot": "target_dir", "kind": "absolute_path"},
        ],
    )
    gaps = ev.toGaps(defects)

    assert len(gaps) == 1
    gap = gaps[0]
    assert gap["slot"] == "target_dir"
    assert gap["why_needed"] == "避免写错位置"
    assert gap["blocks_what"] == ["execute"]
    assert gap["blocking"] is True
    assert len(gap["defects"]) == 2


# ---------------------------------------------------------------------------
# 契约输出结构（严格四键）
# ---------------------------------------------------------------------------


def test_evaluate_output_keys_are_frozen() -> None:
    result = ev.evaluate({"target_dir": "D:/a"}, _criteria(), {})

    assert set(result) == {"defects", "routes", "questions", "needClarify"}


# ---------------------------------------------------------------------------
# V-8（纯函数部分）：normalizeOther 可映射 → 补槽；不可映射 → newIntents，禁静默丢弃
# ---------------------------------------------------------------------------


def test_normalize_other_maps_slot_and_keeps_unmapped_intents() -> None:
    slots = [
        {"slot": "output_format", "label": "输出格式", "keywords": ["格式"]},
        {"slot": "target_dir", "label": "目标目录", "keywords": ["目录"]},
    ]
    result = ev.normalizeOther(
        "格式用 Markdown；目录：D:/work；另外帮我顺便检查依赖更新", slots
    )

    assert result["slot_patch"] == {"output_format": "Markdown", "target_dir": "D:/work"}
    assert result["new_intents"] == ["另外帮我顺便检查依赖更新"]
    # 分句总数 = 已映射 + 新意图（一个都不丢）
    assert result["clauses"] == 3
    assert len(result["slot_patch"]) + len(result["new_intents"]) == result["clauses"]


def test_normalize_other_blank_and_all_unmapped() -> None:
    assert ev.normalizeOther("", []) == {"slot_patch": {}, "new_intents": [], "clauses": 0}

    result = ev.normalizeOther("再补一份周报", [{"slot": "output_format", "keywords": ["格式"]}])
    assert result["slot_patch"] == {}
    assert result["new_intents"] == ["再补一份周报"]


# ---------------------------------------------------------------------------
# V-10（纯函数部分）：升级判据「下次能否省一个问题」
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("fact", "criterion", "expected"),
    [
        ({"slot": "output_format", "value": "Markdown", "source": "user"}, None, True),
        # 默认/跳过不是稳定知识（下次照样会问）
        ({"slot": "output_format", "value": "Markdown", "source": "default"}, None, False),
        ({"slot": "output_format", "value": "Markdown", "source": "skip"}, None, False),
        # 判据显式标不可复用
        ({"slot": "one_shot", "value": "D:/tmp", "source": "user"}, {"reusable": False}, False),
        # 含糊值
        ({"slot": "target_dir", "value": "随便", "source": "user"}, None, False),
        # 一次性信号
        ({"slot": "scope", "value": "本次先做 3 页", "source": "user"}, None, False),
        # 日期形 = 一次性
        ({"slot": "deadline", "value": "2026-12-01", "source": "user"}, None, False),
        # 空值
        ({"slot": "target_dir", "value": "   ", "source": "user"}, None, False),
    ],
)
def test_should_escalate_to_knowledge(fact: dict, criterion: dict | None, expected: bool) -> None:
    assert ev.shouldEscalateToKnowledge(fact, criterion) is expected

def test_normalize_other_prefers_enum_option_value() -> None:
    """枚举判据：分句里出现合法 option（含「用表格」这种口语）→ 精确补槽，不再算新意图。"""
    slots = [{"slot": "output_format", "label": "输出格式", "options": ["表格", "列表"], "keywords": ["格式"]}]
    result = ev.normalizeOther("输出格式用表格，并在汇总里包含每个文件的行数。", slots)
    assert result["slot_patch"] == {"output_format": "表格"}
    assert result["new_intents"] == ["并在汇总里包含每个文件的行数"]

    bare = ev.normalizeOther("表格", slots)
    assert bare["slot_patch"] == {"output_format": "表格"}
    assert bare["new_intents"] == []


def test_normalize_other_enum_options_accept_object_form() -> None:
    slots = [{"slot": "output_format", "options": [{"value": "markdown", "label": "Markdown"}]}]
    result = ev.normalizeOther("请用 markdown 输出", slots)
    assert result["slot_patch"] == {"output_format": "markdown"}
