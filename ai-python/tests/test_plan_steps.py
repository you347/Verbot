"""计划生成单测：JSON 提取与步骤规整。

为什么只测这两个函数：``_generate_plan_steps`` 的其余部分要打真实 LLM，
而这里要锁住的是"模型输出形态千奇百怪时，我们能不能稳定拿到步骤"——
这层纯函数是最容易悄悄坏掉、也最值得回归的部分。

覆盖的真实事故：早先 ``agent_config.system_prompt or 规划指令`` 让规划指令被整段丢弃，
模型回散文 → 正则找不到数组 → 永远降级成单步「直接执行用户请求」。
"""

from __future__ import annotations

import pytest

from app.core.orchestrator import (
    PLAN_FALLBACK_DESC,
    _build_plan_system_prompt,
    _extract_plan_json,
    _normalize_plan_steps,
)


class _FakeSpec:
    """最小 ToolSpec 替身（只用到 code / description）。"""

    def __init__(self, code: str, description: str) -> None:
        self.code = code
        self.description = description


class _FakeAgentConfig:
    """最小 AgentConfig 替身。"""

    def __init__(self, name="", role_description="", system_prompt="") -> None:
        self.name = name
        self.role_description = role_description
        self.system_prompt = system_prompt


# ---------------------------------------------------------------------------
# _extract_plan_json
# ---------------------------------------------------------------------------


def test_extract_plain_array():
    raw = '[{"order":1,"description":"读文件","tool":"file_read"}]'
    assert _extract_plan_json(raw) == [{"order": 1, "description": "读文件", "tool": "file_read"}]


def test_extract_fenced_json():
    """模型常把 JSON 包在 ```json 围栏里。"""
    raw = '```json\n[{"description":"读文件","tool":"file_read"}]\n```'
    assert _extract_plan_json(raw) == [{"description": "读文件", "tool": "file_read"}]


def test_extract_fenced_without_language():
    raw = '```\n[{"description":"读文件"}]\n```'
    assert _extract_plan_json(raw) == [{"description": "读文件"}]


def test_extract_wrapped_object():
    """有些模型会套一层 {"steps": [...]}。"""
    raw = '{"steps":[{"description":"读文件","tool":"file_read"}]}'
    assert _extract_plan_json(raw) == [{"description": "读文件", "tool": "file_read"}]


def test_extract_with_surrounding_prose():
    """数组前后带解释文字时截取第一个数组。"""
    raw = '好的，计划如下：\n[{"description":"读文件"}]\n以上。'
    assert _extract_plan_json(raw) == [{"description": "读文件"}]


def test_extract_raises_when_no_array():
    """纯散文必须抛错，交给调用方重试/降级 —— 不能在解析层静默兜底。"""
    with pytest.raises(ValueError):
        _extract_plan_json("我打算先读取文件，然后统计标题。")


# ---------------------------------------------------------------------------
# _normalize_plan_steps
# ---------------------------------------------------------------------------


def test_normalize_reorders_and_fills_tool():
    raw = [
        {"description": "  读文件  ", "tool": "FILE_READ"},
        {"description": "统计"},
        {"description": ""},  # 空描述丢弃
        "not-a-dict",  # 非 dict 丢弃
    ]
    steps = _normalize_plan_steps(raw, {"file_read"})
    assert [s["order"] for s in steps] == [1, 2]
    assert steps[0]["description"] == "读文件"
    assert steps[0]["tool"] == "file_read"  # 大写被归一
    assert steps[1]["tool"] == "none"  # 缺省补 none


def test_normalize_rejects_unknown_tool():
    """模型编出不存在的工具时退回 none —— 前端不能显示一个实际没有的工具。"""
    steps = _normalize_plan_steps([{"description": "写文件", "tool": "file_magic"}], {"file_write"})
    assert steps[0]["tool"] == "none"


def test_normalize_keeps_none():
    steps = _normalize_plan_steps([{"description": "思考一下", "tool": "none"}], set())
    assert steps[0]["tool"] == "none"


def test_normalize_empty_returns_empty():
    assert _normalize_plan_steps([], {"file_read"}) == []


# ---------------------------------------------------------------------------
# _build_plan_system_prompt
# ---------------------------------------------------------------------------


def test_prompt_keeps_plan_instruction_even_with_agent_persona():
    """核心回归：Agent 配了 system_prompt 时，规划约束必须仍然存在。"""
    cfg = _FakeAgentConfig(
        name="百炼助手",
        role_description="本地文件助手",
        system_prompt="你是一个温和的助手，用中文回答。",
    )
    prompt = _build_plan_system_prompt(cfg, r"C:\ws", [_FakeSpec("file_read", "读取文件")])

    # 人设作为背景保留
    assert "温和的助手" in prompt
    # 规划约束不能被顶掉
    assert "JSON" in prompt
    assert "可执行" in prompt
    # 工具清单来自真实 registry
    assert "file_read" in prompt and "读取文件" in prompt
    # 工作区路径进提示词，步骤才能写具体文件名
    assert r"C:\ws" in prompt


def test_prompt_without_tools_says_none():
    cfg = _FakeAgentConfig()
    prompt = _build_plan_system_prompt(cfg, "", [])
    assert "无（本次未绑定任何工具" in prompt
    assert "JSON" in prompt


def test_fallback_desc_is_honest():
    """降级文案必须说明"没生成出来"，不能伪装成一份合法计划。"""
    assert "未能生成分步计划" in PLAN_FALLBACK_DESC
