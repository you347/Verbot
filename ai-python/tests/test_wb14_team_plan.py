"""WB-14 Stage C1 · 团队方案（Python 内部端点）单测。

约定
----
- **全程 fake LLM**：monkeypatch ``app.core.llm.build_chat_model``，不发真实请求、
  不读 ``.env``、不消耗额度（与 ``tests/test_wb7a_decompose.py`` 同一手法）。
- 不连 MySQL / Redis；团队方案生成本身零副作用，本文件同时用 AST 与运行时
  双重断言「不调 Java 回调 / 不碰编排器 / 不写业务表」。
- 覆盖：flag 关闭 → team_disabled、合法 3 成员方案、成员数/未知 Agent/环/自环/
  重复 key/同 Agent 并行/预算非正/Σ超预算/工具/模式/隔离/写作用域非法、坏 JSON、
  超时、LLM 失败、剩余预算不足、prompt 不含密钥、一次调用不重试。

运行方式
--------
    py -3.14 -m pytest tests/test_wb14_team_plan.py -v
"""

from __future__ import annotations

import ast
import asyncio
import inspect
import json
import sys
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest
from fastapi.testclient import TestClient
from pydantic import SecretStr

AI_PYTHON_DIR = Path(__file__).resolve().parents[1]
if str(AI_PYTHON_DIR) not in sys.path:
    sys.path.insert(0, str(AI_PYTHON_DIR))

from app.core.config import settings  # noqa: E402
from app.main import app  # noqa: E402
from app.schemas.common import ApiError, ErrorCode  # noqa: E402
from app.services import team_plan as team_plan_mod  # noqa: E402
from app.services.team_plan import (  # noqa: E402
    AgentProfile,
    TeamPlan,
    generate_team_plan,
)

PATH = "/api/v1/internal/tasks/123/team-plan"
KEY = "wb14-internal-key"
HEADERS = {"X-Internal-Key": KEY}

AGENTS = [
    AgentProfile(agent_id=1, name="researcher", description="检索与调研", tools=("web_search",)),
    AgentProfile(agent_id=2, name="writer", description="撰写文档", tools=("file_write",)),
    AgentProfile(agent_id=3, name="reviewer", description="只读审查", tools=("file_read",)),
]


# ---------------------------------------------------------------------------
# 测试基础设施：假 LLM
# ---------------------------------------------------------------------------


class _FakeModel:
    """按队列返回预设 content / 抛异常 / 执行异步回调的假模型。"""

    def __init__(self, outcomes: list[Any], captured: dict[str, Any]) -> None:
        self._outcomes = outcomes
        self._captured = captured

    async def ainvoke(self, messages: list[Any]) -> Any:
        self._captured.setdefault("invocations", []).append(messages)
        item = self._outcomes.pop(0)
        if isinstance(item, BaseException):
            raise item
        if inspect.isawaitable(item):
            return await item
        if callable(item):
            return await item()
        return SimpleNamespace(content=item)


def _install_fake_llm(
    monkeypatch: pytest.MonkeyPatch, outcomes: list[Any]
) -> dict[str, Any]:
    queue = list(outcomes)
    captured: dict[str, Any] = {}

    def fake_build(role: str = "chat", *, temperature: float = 0.7, **overrides: Any):
        captured["role"] = role
        captured["temperature"] = temperature
        captured["overrides"] = overrides
        return _FakeModel(queue, captured)

    monkeypatch.setattr("app.core.llm.build_chat_model", fake_build)
    return captured


def _member(
    index: int,
    *,
    key: str | None = None,
    agent_id: int | None = None,
    depends_on: list[str] | None = None,
    budget: int | None = None,
    tool_allowlist: list[str] | None = None,
    permission_mode: str | None = "workspace_write",
    isolation: str | None = "shared",
    write_scope: dict[str, Any] | None = None,
    critical: bool = False,
    description: str | None = None,
    role: str | None = None,
) -> dict[str, Any]:
    return {
        "key": key if key is not None else f"m{index + 1}",
        "role": role if role is not None else f"角色{index}",
        "agent_id": agent_id if agent_id is not None else ((index % 3) + 1),
        "description": description if description is not None else f"成员任务 {index}",
        "depends_on": depends_on if depends_on is not None else [],
        "budget": budget if budget is not None else 20000,
        "tool_allowlist": tool_allowlist if tool_allowlist is not None else [],
        "permission_mode": permission_mode,
        "isolation": isolation,
        "write_scope": write_scope,
        "critical": critical,
    }


def _plan_json(
    *,
    members: list[dict[str, Any]] | None = None,
    brief: str = "团队目标：先调研再写作再审查",
    version: Any = "team_plan_v1",
) -> str:
    payload = {
        "version": version,
        "brief": brief,
        "members": members
        if members is not None
        else [_member(0), _member(1), _member(2)],
    }
    return json.dumps(payload, ensure_ascii=False)


def _run(coro: Any) -> Any:
    return asyncio.run(coro)


def _call(
    monkeypatch: pytest.MonkeyPatch,
    outcomes: list[Any],
    *,
    input_text: str = "调研竞品并输出一份评审报告",
    agents: list[AgentProfile] | None = None,
    remaining_budget: int | None = None,
    instruction: str = "",
    timeout_seconds: float = 5.0,
    enabled: bool = True,
) -> TeamPlan:
    monkeypatch.setattr(settings, "ag_team_enabled", enabled)
    _install_fake_llm(monkeypatch, outcomes)
    return _run(
        generate_team_plan(
            input_text=input_text,
            agents=agents if agents is not None else AGENTS,
            remaining_budget=remaining_budget,
            instruction=instruction,
            timeout_seconds=timeout_seconds,
        )
    )


@pytest.fixture(autouse=True)
def _enable_team_flag(monkeypatch: pytest.MonkeyPatch) -> None:
    """本文件默认开启团队 flag；关闭路径的用例显式覆盖为 False。"""
    monkeypatch.setattr(settings, "ag_team_enabled", True)


@pytest.fixture
def client(monkeypatch: pytest.MonkeyPatch):
    monkeypatch.setattr(settings, "internal_key", SecretStr(KEY))
    monkeypatch.setattr(settings, "ag_team_enabled", True)
    with TestClient(app) as test_client:
        yield test_client


# ---------------------------------------------------------------------------
# flag：关闭 → team_disabled
# ---------------------------------------------------------------------------


def test_flag_disabled_returns_team_disabled(monkeypatch: pytest.MonkeyPatch) -> None:
    with pytest.raises(ApiError) as info:
        _call(monkeypatch, [_plan_json()], enabled=False)
    assert info.value.http_status == 400
    assert info.value.code == ErrorCode.PARAM_INVALID
    assert info.value.message == "team_disabled"


def test_endpoint_flag_disabled_returns_team_disabled(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(settings, "ag_team_enabled", False)
    response = client.post(
        PATH,
        headers=HEADERS,
        json={
            "parent_task_id": 123,
            "user_id": 1,
            "input_text": "调研并写报告",
            "remaining_budget": 30000,
            "agents": [
                {"agent_id": 1, "name": "researcher", "skills": ["web_search"]}
            ],
        },
    )
    assert response.status_code == 400
    body = response.json()
    assert body["code"] == ErrorCode.PARAM_INVALID
    assert body["message"] == "team_disabled"


# ---------------------------------------------------------------------------
# 合法方案
# ---------------------------------------------------------------------------


def test_valid_three_member_plan(monkeypatch: pytest.MonkeyPatch) -> None:
    members = [
        _member(0, key="m1", agent_id=1, budget=20000),
        _member(1, key="m2", agent_id=2, depends_on=["m1"], budget=24000),
        _member(2, key="m3", agent_id=3, depends_on=["m1", "m2"], budget=20000),
    ]
    plan = _call(monkeypatch, [_plan_json(members=members)], remaining_budget=64000)

    assert plan.version == "team_plan_v1"
    assert plan.brief.startswith("团队目标")
    assert [m.key for m in plan.members] == ["m1", "m2", "m3"]
    assert plan.members[1].depends_on == ("m1",)
    assert plan.members[2].depends_on == ("m1", "m2")
    assert sum(m.budget for m in plan.members) == 64000
    # 卡 §2 冻结的成员键全部输出
    dumped = plan.to_dict()["members"][0]
    for key in (
        "key",
        "role",
        "agent_id",
        "description",
        "depends_on",
        "budget",
        "tool_allowlist",
        "permission_mode",
        "isolation",
        "write_scope",
        "critical",
    ):
        assert key in dumped


def test_code_fenced_json_is_accepted(monkeypatch: pytest.MonkeyPatch) -> None:
    raw = "```json\n" + _plan_json() + "\n```"
    plan = _call(monkeypatch, [raw])
    assert len(plan.members) == 3


def test_same_agent_serialized_is_allowed(monkeypatch: pytest.MonkeyPatch) -> None:
    members = [
        _member(0, key="m1", agent_id=2),
        _member(1, key="m2", agent_id=2, depends_on=["m1"]),
    ]
    plan = _call(monkeypatch, [_plan_json(members=members)])
    assert [m.agent_id for m in plan.members] == [2, 2]


def test_auto_permission_mode_normalized(monkeypatch: pytest.MonkeyPatch) -> None:
    members = [
        _member(0, key="m1", permission_mode="auto"),
        _member(1, key="m2", depends_on=["m1"], permission_mode=None),
    ]
    plan = _call(monkeypatch, [_plan_json(members=members)])
    assert plan.members[0].permission_mode == "workspace_write"
    assert plan.members[1].permission_mode is None


def test_brief_over_limit_is_truncated(monkeypatch: pytest.MonkeyPatch) -> None:
    plan = _call(monkeypatch, [_plan_json(brief="简报" * 800)])
    assert len(plan.brief) == team_plan_mod.BRIEF_MAX_CHARS


# ---------------------------------------------------------------------------
# 非法输出（422，不伪造）
# ---------------------------------------------------------------------------


def _expect_invalid(
    monkeypatch: pytest.MonkeyPatch,
    raw: str,
    *,
    remaining_budget: int | None = None,
    needle: str,
) -> None:
    with pytest.raises(ApiError) as info:
        # 非法输出重试一次后才 422（见 generate_team_plan 的 attempt 逻辑）。
        _call(monkeypatch, [raw, raw], remaining_budget=remaining_budget)
    assert info.value.http_status == 422
    assert info.value.code == ErrorCode.PARAM_INVALID
    assert needle in info.value.message


def test_invalid_json_retries_once_then_succeeds(monkeypatch: pytest.MonkeyPatch) -> None:
    """真 LLM 偶发非 JSON：第一次非法 → 用更严格提示重试一次 → 成功。"""
    monkeypatch.setattr(settings, "ag_team_enabled", True)
    captured = _install_fake_llm(monkeypatch, ["这不是 JSON", _plan_json()])
    plan = _run(
        generate_team_plan(
            input_text="调研并输出方案", agents=AGENTS, remaining_budget=None, timeout_seconds=5.0
        )
    )
    assert len(plan.members) == 3
    assert len(captured["invocations"]) == 2
    assert "严格合法的 JSON" in captured["invocations"][1][-1].content


def test_invalid_json_retries_then_raises_422(monkeypatch: pytest.MonkeyPatch) -> None:
    """两次都非法才 422，且只重试一次（不会无限循环）。"""
    monkeypatch.setattr(settings, "ag_team_enabled", True)
    captured = _install_fake_llm(monkeypatch, ["不是 JSON", "仍然不是 JSON"])
    with pytest.raises(ApiError) as info:
        _run(
            generate_team_plan(
                input_text="调研并输出方案",
                agents=AGENTS,
                remaining_budget=None,
                timeout_seconds=5.0,
            )
        )
    assert info.value.http_status == 422
    assert len(captured["invocations"]) == 2


def test_member_count_below_minimum_rejected(monkeypatch: pytest.MonkeyPatch) -> None:
    _expect_invalid(
        monkeypatch, _plan_json(members=[_member(0)]), needle="至少需要 2 名成员"
    )


def test_member_count_above_maximum_rejected(monkeypatch: pytest.MonkeyPatch) -> None:
    members = [_member(index) for index in range(5)]
    _expect_invalid(monkeypatch, _plan_json(members=members), needle="超过上限 4")


def test_unknown_agent_rejected(monkeypatch: pytest.MonkeyPatch) -> None:
    members = [_member(0), _member(1, agent_id=99)]
    _expect_invalid(
        monkeypatch, _plan_json(members=members), needle="不在可用 Agent 目录"
    )


def test_duplicate_key_rejected(monkeypatch: pytest.MonkeyPatch) -> None:
    members = [_member(0, key="m1"), _member(1, key="m1")]
    _expect_invalid(monkeypatch, _plan_json(members=members), needle="成员 key 重复")


def test_self_dependency_rejected(monkeypatch: pytest.MonkeyPatch) -> None:
    members = [_member(0, key="m1", depends_on=["m1"]), _member(1)]
    _expect_invalid(monkeypatch, _plan_json(members=members), needle="不能依赖自身")


def test_unknown_dependency_rejected(monkeypatch: pytest.MonkeyPatch) -> None:
    members = [_member(0, key="m1", depends_on=["m9"]), _member(1)]
    _expect_invalid(
        monkeypatch, _plan_json(members=members), needle="引用了不存在的 key"
    )


def test_dependency_cycle_rejected(monkeypatch: pytest.MonkeyPatch) -> None:
    members = [
        _member(0, key="m1", depends_on=["m2"]),
        _member(1, key="m2", depends_on=["m1"]),
    ]
    _expect_invalid(monkeypatch, _plan_json(members=members), needle="存在环")


def test_same_agent_parallel_rejected(monkeypatch: pytest.MonkeyPatch) -> None:
    members = [
        _member(0, key="m1", agent_id=2),
        _member(1, key="m2", agent_id=2),
    ]
    _expect_invalid(
        monkeypatch, _plan_json(members=members), needle="同一 Agent 的多名成员必须"
    )


def test_non_positive_budget_rejected(monkeypatch: pytest.MonkeyPatch) -> None:
    members = [_member(0, budget=0), _member(1)]
    _expect_invalid(monkeypatch, _plan_json(members=members), needle="必须为正整数")


def test_budget_sum_over_remaining_rejected(monkeypatch: pytest.MonkeyPatch) -> None:
    members = [_member(0, budget=30000), _member(1, budget=30000)]
    _expect_invalid(
        monkeypatch,
        _plan_json(members=members),
        remaining_budget=50000,
        needle="超过父任务剩余预算",
    )


def test_budget_sum_equals_remaining_accepted(monkeypatch: pytest.MonkeyPatch) -> None:
    """边界：Σ成员预算 == 父剩余 允许（仅超出才拒绝）。"""
    members = [_member(0, budget=20000), _member(1, budget=20000)]
    plan = _call(monkeypatch, [_plan_json(members=members)], remaining_budget=40000)
    assert sum(member.budget for member in plan.members) == 40000


def test_remaining_budget_none_allows_any_sum(monkeypatch: pytest.MonkeyPatch) -> None:
    """父任务无预算（remaining_budget=None）→ 不设 Σ 上限（由 Java 侧再校验）。"""
    members = [_member(0, budget=10**9), _member(1, budget=10**9)]
    plan = _call(monkeypatch, [_plan_json(members=members)], remaining_budget=None)
    assert sum(member.budget for member in plan.members) == 2 * 10**9


def test_invalid_tool_allowlist_rejected(monkeypatch: pytest.MonkeyPatch) -> None:
    members = [_member(0, tool_allowlist=["file_read", 7]), _member(1)]  # type: ignore[list-item]
    _expect_invalid(monkeypatch, _plan_json(members=members), needle="tool_allowlist")


def test_invalid_permission_mode_rejected(monkeypatch: pytest.MonkeyPatch) -> None:
    members = [_member(0, permission_mode="root"), _member(1)]
    _expect_invalid(
        monkeypatch, _plan_json(members=members), needle="permission_mode 非法"
    )


def test_worktree_isolation_rejected(monkeypatch: pytest.MonkeyPatch) -> None:
    """WB-15 口径（2026-11-23 用户拍板）：C1 团队通道只支持 shared，worktree 明确拒绝。"""
    members = [
        _member(0, permission_mode="read_only", isolation="worktree"),
        _member(1),
    ]
    _expect_invalid(
        monkeypatch, _plan_json(members=members), needle="team_isolation_unsupported"
    )
    members = [
        _member(0, permission_mode="workspace_write", isolation="worktree"),
        _member(1),
    ]
    _expect_invalid(
        monkeypatch, _plan_json(members=members), needle="team_isolation_unsupported"
    )


def test_invalid_write_scope_rejected(monkeypatch: pytest.MonkeyPatch) -> None:
    members = [
        _member(0, write_scope={"mode": "files", "paths": []}),
        _member(1),
    ]
    _expect_invalid(
        monkeypatch, _plan_json(members=members), needle="必须提供非空 paths"
    )


def test_bad_json_rejected(monkeypatch: pytest.MonkeyPatch) -> None:
    _expect_invalid(monkeypatch, "not a json", needle="不是 JSON 对象")


def test_wrong_version_rejected(monkeypatch: pytest.MonkeyPatch) -> None:
    _expect_invalid(
        monkeypatch, _plan_json(version="team_plan_v2"), needle="version 必须为"
    )


# ---------------------------------------------------------------------------
# 请求参数 / 上游失败
# ---------------------------------------------------------------------------


def test_empty_input_rejected(monkeypatch: pytest.MonkeyPatch) -> None:
    _install_fake_llm(monkeypatch, [_plan_json()])
    with pytest.raises(ApiError) as info:
        _run(generate_team_plan(input_text="  ", agents=AGENTS))
    assert info.value.http_status == 400


def test_non_positive_remaining_budget_rejected(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _install_fake_llm(monkeypatch, [_plan_json()])
    with pytest.raises(ApiError) as info:
        _run(
            generate_team_plan(
                input_text="做点事", agents=AGENTS, remaining_budget=0
            )
        )
    assert info.value.http_status == 400
    assert "剩余预算不足" in info.value.message


def test_llm_timeout_is_502(monkeypatch: pytest.MonkeyPatch) -> None:
    async def _slow() -> Any:
        await asyncio.sleep(1.0)
        return SimpleNamespace(content=_plan_json())

    _install_fake_llm(monkeypatch, [_slow()])
    with pytest.raises(ApiError) as info:
        _run(
            generate_team_plan(
                input_text="做点事", agents=AGENTS, timeout_seconds=0.01
            )
        )
    assert info.value.http_status == 502


def test_llm_failure_is_502(monkeypatch: pytest.MonkeyPatch) -> None:
    _install_fake_llm(monkeypatch, [RuntimeError("boom")])
    with pytest.raises(ApiError) as info:
        _run(generate_team_plan(input_text="做点事", agents=AGENTS))
    assert info.value.http_status == 502


# ---------------------------------------------------------------------------
# Prompt / 调用参数 / 零副作用
# ---------------------------------------------------------------------------


def test_prompt_contains_input_and_catalog_without_secrets(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    captured = _install_fake_llm(monkeypatch, [_plan_json()])
    _run(
        generate_team_plan(
            input_text="调研竞品",
            agents=AGENTS,
            remaining_budget=64000,
            instruction="优先只读",
        )
    )
    messages = captured["invocations"][0]
    system_text = messages[0].content
    user_text = messages[1].content

    assert "只输出一个 JSON" in system_text
    assert "不得调用任何工具" in system_text
    assert "调研竞品" in user_text
    assert "agent_id=1" in user_text and "researcher" in user_text
    assert "tools=web_search" in user_text
    assert "64000" in user_text
    assert "优先只读" in user_text
    combined = system_text + user_text
    assert "sk-" not in combined
    assert "api_key" not in combined
    assert "system_prompt" not in combined

    # 复用既有模型工厂：chat 档、低温度、超时随参数下发（不新增模型路由）
    assert captured["role"] == "chat"
    assert captured["temperature"] == team_plan_mod.TEAM_PLAN_TEMPERATURE
    assert captured["overrides"]["timeout"] == team_plan_mod.TEAM_PLAN_TIMEOUT_SECONDS


def test_service_source_has_no_business_side_effect_imports() -> None:
    """AST 门禁：team_plan 服务不得 import 编排器/DB/回调等副作用模块。"""
    source = Path(team_plan_mod.__file__).read_text(encoding="utf-8")
    tree = ast.parse(source)
    imported: set[str] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            imported.update(alias.name for alias in node.names)
        elif isinstance(node, ast.ImportFrom) and node.module:
            imported.add(node.module)

    forbidden = (
        "app.core.orchestrator",
        "app.core.state",
        "app.core.db",
        "app.core.memory",
        "app.services.java_callback",
        "sqlalchemy",
        "aiomysql",
        "redis",
    )
    for name in imported:
        assert not any(
            name == bad or name.startswith(bad + ".") for bad in forbidden
        ), f"team_plan 不应 import {name}"


def test_runtime_does_not_touch_java_callback(monkeypatch: pytest.MonkeyPatch) -> None:
    """零副作用（运行时）：即使回调工厂被打桩成爆炸，生成仍应成功。"""
    from app.services import java_callback

    def _boom(*args: Any, **kwargs: Any) -> Any:
        raise AssertionError("team_plan 不得回调 Java")

    monkeypatch.setattr(java_callback, "get_java_callback_client", _boom)
    plan = _call(monkeypatch, [_plan_json()])
    assert len(plan.members) == 3


# ---------------------------------------------------------------------------
# 内部端点（X-Internal-Key + 统一响应体）
# ---------------------------------------------------------------------------


def test_endpoint_requires_internal_key(client: TestClient) -> None:
    response = client.post(PATH, json={})
    assert response.status_code == 403
    assert response.json()["code"] == ErrorCode.FORBIDDEN


def test_endpoint_returns_validated_team_plan(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    _install_fake_llm(monkeypatch, [_plan_json()])
    response = client.post(
        PATH,
        headers=HEADERS,
        json={
            "parent_task_id": 123,
            "user_id": 1,
            "input_text": "调研竞品并输出评审报告",
            "workspace_path": "C:/tmp/ws",
            "remaining_budget": 64000,
            "instruction": "",
            "agents": [
                {"agent_id": 1, "name": "researcher", "skills": ["web_search"]},
                {"agent_id": 2, "name": "writer", "skills": ["file_write"]},
                {"agent_id": 3, "name": "reviewer", "skills": ["file_read"]},
            ],
        },
    )
    assert response.status_code == 200
    body = response.json()
    assert body["code"] == 200
    plan = body["data"]["team_plan"]
    assert plan["version"] == "team_plan_v1"
    assert len(plan["members"]) == 3
    assert plan["members"][0]["agent_id"] == 1


def test_endpoint_parent_id_mismatch_rejected(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    _install_fake_llm(monkeypatch, [_plan_json()])
    response = client.post(
        PATH,
        headers=HEADERS,
        json={
            "parent_task_id": 999,
            "user_id": 1,
            "input_text": "x",
            "agents": [{"agent_id": 1, "name": "a", "skills": []}],
        },
    )
    assert response.status_code == 400
    assert response.json()["code"] == ErrorCode.PARAM_INVALID


def test_endpoint_invalid_model_output_is_422(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    _install_fake_llm(
        monkeypatch, [_plan_json(members=[_member(0)]), _plan_json(members=[_member(0)])]
    )
    response = client.post(
        PATH,
        headers=HEADERS,
        json={
            "parent_task_id": 123,
            "user_id": 1,
            "input_text": "x",
            "agents": [{"agent_id": 1, "name": "a", "skills": []}],
        },
    )
    assert response.status_code == 422
    assert response.json()["code"] == ErrorCode.PARAM_INVALID