"""Prompt 模板版本与回归样例门禁。

每个 ``app/core/prompts/<id>`` 模块声明 ``PROMPT_ID`` / ``PROMPT_VERSION``，并在
``app/core/prompts/samples/<id>.json`` 保存标准输入 → 完整输出快照（含 sha256）。
本测试同时校验：
1. registry 与各模块的版本号一致；
2. 每个 prompt_id 都有样例文件且版本号一致；
3. 当前渲染结果与快照逐字节一致（改动模板必须显式更新样例与版本）。
"""

from __future__ import annotations

import hashlib
import json
from pathlib import Path
from types import SimpleNamespace

import pytest

from app.core.prompts import (
    PROMPT_MODULES,
    PROMPT_VERSIONS,
    agent_define,
    intent,
    memory_extract,
    plan,
    react,
    reflect,
    supervisor,
)

SAMPLES_DIR = Path(__file__).resolve().parents[1] / "app" / "core" / "prompts" / "samples"


def _sample(prompt_id: str) -> dict:
    path = SAMPLES_DIR / f"{prompt_id}.json"
    assert path.is_file(), f"缺少 prompt 回归样例：{path.name}"
    return json.loads(path.read_text(encoding="utf-8"))


def test_registry_matches_modules_and_samples() -> None:
    assert set(PROMPT_VERSIONS) == set(PROMPT_MODULES)
    for prompt_id, module in PROMPT_MODULES.items():
        assert module.PROMPT_ID == prompt_id
        assert PROMPT_VERSIONS[prompt_id] == module.PROMPT_VERSION
        sample = _sample(prompt_id)
        assert sample["prompt_id"] == prompt_id
        assert sample["prompt_version"] == module.PROMPT_VERSION
        assert sample["cases"], f"{prompt_id} 样例为空"


def _render(prompt_id: str, inputs: dict, case_name: str) -> str:
    if prompt_id == intent.PROMPT_ID:
        return intent.build_intent_system_prompt(
            candidate_skills=inputs["candidate_skills"],
            agent_system_prompt=inputs.get("agent_system_prompt", ""),
            retry_hint=bool(inputs.get("retry_hint")),
        )
    if prompt_id == agent_define.PROMPT_ID:
        return agent_define.build_agent_define_system_prompt(
            inputs["description"],
            language=inputs.get("language"),
            retry_hint=bool(inputs.get("retry_hint")),
        )
    if prompt_id == plan.PROMPT_ID:
        agent = SimpleNamespace(**inputs["agent_config"])
        tools = [SimpleNamespace(**tool) for tool in inputs["tools"]]
        return plan.render_plan_system_prompt(
            agent,
            inputs["workspace_path"],
            tools,
            memory_context=inputs.get("memory_context", ""),
            workspace_paths=inputs.get("workspace_paths"),
        )
    if prompt_id == react.PROMPT_ID:
        return react.render_react_system_prompt(**inputs)
    if prompt_id == supervisor.PROMPT_ID:
        kind = inputs.get("kind")
        if kind == "approval_system":
            return supervisor.APPROVAL_SYSTEM_PROMPT
        if kind == "arbitrate_system":
            return supervisor.ARBITRATE_SYSTEM_PROMPT
        if kind == "aggregate_system":
            return supervisor.AGGREGATE_SYSTEM_PROMPT
        if case_name == "approval_user":
            return supervisor.render_approval_user_prompt(inputs)
        raise AssertionError(f"未知 manager 样例：{case_name}")
    if prompt_id == memory_extract.PROMPT_ID:
        return memory_extract.build_memory_extract_prompt(inputs["dialogue"])
    if prompt_id == reflect.PROMPT_ID:
        return reflect.build_reflect_prompt(inputs["task_summary_json"])
    raise AssertionError(f"未知 prompt_id：{prompt_id}")


@pytest.mark.parametrize("prompt_id", sorted(PROMPT_VERSIONS))
def test_samples_match_current_rendering(prompt_id: str) -> None:
    sample = _sample(prompt_id)
    for case in sample["cases"]:
        rendered = _render(prompt_id, case["input"], case["name"])
        assert hashlib.sha256(rendered.encode("utf-8")).hexdigest() == case["sha256"], (
            f"{prompt_id}/{case['name']} 输出哈希漂移：若为有意修改，请递增 "
            "PROMPT_VERSION 并更新 samples/*.json"
        )
        assert rendered == case["output"], f"{prompt_id}/{case['name']} 输出与快照不一致"
