"""WB-7A Stage A · 自动拆解（Python）单测。

约定
----
- **全程 fake LLM**：monkeypatch ``app.core.llm.build_chat_model``，不发真实请求、
  不读 ``.env``、不消耗额度（与 ``tests/test_agent_define.py`` 同一手法）。
- 不连 MySQL / Redis；decompose 本身零副作用（Q-D2），本文件同时用 AST 与运行时
  双重断言「不调 Java 回调 / 不碰编排器 / 不写业务表」。
- 覆盖：合法方案、未知 agent、依赖环/自环/越界、超上限、少于 2、坏 JSON、
  超时、LLM 失败、参数非法、一次调用不重试、prompt 不含密钥。

运行方式
--------
    py -3.14 -m pytest tests/test_wb7a_decompose.py -v
"""

from __future__ import annotations

import ast
import asyncio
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
from app.services import decompose as decompose_mod  # noqa: E402
from app.services.decompose import (  # noqa: E402
    AgentProfile,
    SubtaskPlan,
    decompose_task,
)

PATH = "/api/v1/tasks/decompose"
KEY = "wb7a-internal-key"
HEADERS = {"X-Internal-Key": KEY}

AGENTS = [
    AgentProfile(agent_id=1, name="reviewer", description="只读代码审查", skills=("file_read",)),
    AgentProfile(agent_id=2, name="writer", description="撰写文档", skills=("file_write",)),
    AgentProfile(agent_id=3, name="tester", description="运行测试", skills=("shell_exec",)),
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


def _plan_json(
    *,
    count: int = 3,
    agent_ids: list[int] | None = None,
    depends: list[list[int]] | None = None,
    description: str | None = None,
) -> str:
    ids = agent_ids or [1, 2, 3][:count]
    items = []
    for index in range(count):
        items.append(
            {
                "agent_id": ids[index],
                "description": description or f"子任务 {index}",
                "depends_on": (depends[index] if depends else []),
                "reason": f"理由 {index}",
            }
        )
    return json.dumps({"subtasks": items}, ensure_ascii=False)


def _run(coro: Any) -> Any:
    return asyncio.run(coro)


def _call(
    monkeypatch: pytest.MonkeyPatch,
    outcomes: list[Any],
    *,
    input_text: str = "把接口文档补齐并做一次代码审查",
    agents: list[AgentProfile] | None = None,
    max_subtasks: int = 3,
    instruction: str = "",
    timeout_seconds: float = 5.0,
) -> list[SubtaskPlan]:
    _install_fake_llm(monkeypatch, outcomes)
    return _run(
        decompose_task(
            input_text=input_text,
            agents=agents if agents is not None else AGENTS,
            max_subtasks=max_subtasks,
            instruction=instruction,
            timeout_seconds=timeout_seconds,
        )
    )


@pytest.fixture
def client(monkeypatch: pytest.MonkeyPatch):
    monkeypatch.setattr(settings, "internal_key", SecretStr(KEY))
    with TestClient(app) as test_client:
        yield test_client


# ---------------------------------------------------------------------------
# 合法方案
# ---------------------------------------------------------------------------


def test_valid_plan_returns_validated_subtasks(monkeypatch: pytest.MonkeyPatch) -> None:
    raw = _plan_json(count=3, depends=[[], [0], [0, 1]])
    plans = _call(monkeypatch, [raw])

    assert len(plans) == 3
    assert [plan.agent_id for plan in plans] == [1, 2, 3]
    assert plans[0].depends_on == ()
    assert plans[1].depends_on == (0,)
    assert plans[2].depends_on == (0, 1)
    assert plans[0].reason == "理由 0"
    assert all(plan.description for plan in plans)


def test_code_fenced_json_is_accepted(monkeypatch: pytest.MonkeyPatch) -> None:
    raw = "```json\n" + _plan_json(count=2) + "\n```"
    plans = _call(monkeypatch, [raw])
    assert len(plans) == 2


# ---------------------------------------------------------------------------
# 非法输出（422，不伪造）
# ---------------------------------------------------------------------------


def test_unknown_agent_is_rejected(monkeypatch: pytest.MonkeyPatch) -> None:
    raw = _plan_json(count=2, agent_ids=[1, 99])
    with pytest.raises(ApiError) as info:
        _call(monkeypatch, [raw])
    assert info.value.http_status == 422
    assert info.value.code == ErrorCode.PARAM_INVALID
    assert "不在可用 Agent 目录" in info.value.message


def test_self_dependency_is_rejected(monkeypatch: pytest.MonkeyPatch) -> None:
    raw = _plan_json(count=2, depends=[[0], []])
    with pytest.raises(ApiError) as info:
        _call(monkeypatch, [raw])
    assert info.value.http_status == 422
    assert "不能依赖自身" in info.value.message


def test_dependency_cycle_is_rejected(monkeypatch: pytest.MonkeyPatch) -> None:
    raw = _plan_json(count=3, depends=[[2], [0], [1]])
    with pytest.raises(ApiError) as info:
        _call(monkeypatch, [raw])
    assert info.value.http_status == 422
    assert "存在环" in info.value.message


def test_dependency_out_of_range_is_rejected(monkeypatch: pytest.MonkeyPatch) -> None:
    raw = _plan_json(count=2, depends=[[], [5]])
    with pytest.raises(ApiError) as info:
        _call(monkeypatch, [raw])
    assert info.value.http_status == 422
    assert "下标越界" in info.value.message


def test_dependency_duplicate_is_rejected(monkeypatch: pytest.MonkeyPatch) -> None:
    raw = _plan_json(count=2, depends=[[], [0, 0]])
    with pytest.raises(ApiError) as info:
        _call(monkeypatch, [raw])
    assert info.value.http_status == 422
    assert "下标重复" in info.value.message


def test_over_max_subtasks_is_rejected(monkeypatch: pytest.MonkeyPatch) -> None:
    raw = _plan_json(count=3)
    with pytest.raises(ApiError) as info:
        _call(monkeypatch, [raw], max_subtasks=2)
    assert info.value.http_status == 422
    assert "超过上限" in info.value.message


def test_fewer_than_two_is_rejected(monkeypatch: pytest.MonkeyPatch) -> None:
    raw = _plan_json(count=1, agent_ids=[1])
    with pytest.raises(ApiError) as info:
        _call(monkeypatch, [raw])
    assert info.value.http_status == 422
    assert "至少需要 2 个子任务" in info.value.message


def test_bad_json_is_rejected(monkeypatch: pytest.MonkeyPatch) -> None:
    with pytest.raises(ApiError) as info:
        _call(monkeypatch, ["这不是 JSON，只是一段解释"])
    assert info.value.http_status == 422
    assert "JSON" in info.value.message


def test_missing_subtasks_array_is_rejected(monkeypatch: pytest.MonkeyPatch) -> None:
    with pytest.raises(ApiError) as info:
        _call(monkeypatch, [json.dumps({"items": []})])
    assert info.value.http_status == 422
    assert "subtasks" in info.value.message


def test_blank_description_is_rejected(monkeypatch: pytest.MonkeyPatch) -> None:
    raw = _plan_json(count=2)
    payload = json.loads(raw)
    payload["subtasks"][1]["description"] = "   "
    with pytest.raises(ApiError) as info:
        _call(monkeypatch, [json.dumps(payload, ensure_ascii=False)])
    assert info.value.http_status == 422
    assert "description" in info.value.message


def test_overlong_description_is_rejected(monkeypatch: pytest.MonkeyPatch) -> None:
    raw = _plan_json(count=2, description="长" * 501)
    with pytest.raises(ApiError) as info:
        _call(monkeypatch, [raw])
    assert info.value.http_status == 422
    assert "500" in info.value.message


# ---------------------------------------------------------------------------
# LLM 失败 / 超时（502）
# ---------------------------------------------------------------------------


def test_llm_timeout_maps_to_502(monkeypatch: pytest.MonkeyPatch) -> None:
    async def _slow() -> Any:
        await asyncio.sleep(0.2)
        return SimpleNamespace(content=_plan_json(count=2))

    with pytest.raises(ApiError) as info:
        _call(monkeypatch, [_slow], timeout_seconds=0.01)
    assert info.value.http_status == 502
    assert info.value.code == ErrorCode.INTERNAL_ERROR
    assert "超时" in info.value.message


def test_llm_failure_maps_to_502(monkeypatch: pytest.MonkeyPatch) -> None:
    with pytest.raises(ApiError) as info:
        _call(monkeypatch, [RuntimeError("dashscope down")])
    assert info.value.http_status == 502
    assert info.value.code == ErrorCode.INTERNAL_ERROR
    assert "模型调用失败" in info.value.message


def test_no_retry_on_bad_json(monkeypatch: pytest.MonkeyPatch) -> None:
    """一次点击一次调用：坏 JSON 也不重试（队列里第二份合法方案不应被消费）。"""
    captured = _install_fake_llm(
        monkeypatch, ["不是 JSON", _plan_json(count=2)]
    )
    with pytest.raises(ApiError):
        _run(
            decompose_task(
                input_text="审查接口", agents=AGENTS, max_subtasks=3
            )
        )
    assert len(captured["invocations"]) == 1


# ---------------------------------------------------------------------------
# 请求参数（400）
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("max_subtasks", [1, 5, 0, -1])
def test_invalid_max_subtasks_is_rejected(
    monkeypatch: pytest.MonkeyPatch, max_subtasks: int
) -> None:
    _install_fake_llm(monkeypatch, [_plan_json(count=2)])
    with pytest.raises(ApiError) as info:
        _run(
            decompose_task(
                input_text="审查接口", agents=AGENTS, max_subtasks=max_subtasks
            )
        )
    assert info.value.http_status == 400
    assert "max_subtasks" in info.value.message


def test_overlong_instruction_is_rejected(monkeypatch: pytest.MonkeyPatch) -> None:
    _install_fake_llm(monkeypatch, [_plan_json(count=2)])
    with pytest.raises(ApiError) as info:
        _run(
            decompose_task(
                input_text="审查接口", agents=AGENTS, instruction="补" * 501
            )
        )
    assert info.value.http_status == 400
    assert "instruction" in info.value.message


def test_empty_input_is_rejected(monkeypatch: pytest.MonkeyPatch) -> None:
    _install_fake_llm(monkeypatch, [_plan_json(count=2)])
    with pytest.raises(ApiError) as info:
        _run(decompose_task(input_text="   ", agents=AGENTS))
    assert info.value.http_status == 400
    assert "父任务输入为空" in info.value.message


def test_empty_catalog_is_rejected(monkeypatch: pytest.MonkeyPatch) -> None:
    _install_fake_llm(monkeypatch, [_plan_json(count=2)])
    with pytest.raises(ApiError) as info:
        _run(decompose_task(input_text="审查接口", agents=[]))
    assert info.value.http_status == 400
    assert "Agent 目录为空" in info.value.message


def test_duplicate_catalog_agent_is_rejected(monkeypatch: pytest.MonkeyPatch) -> None:
    _install_fake_llm(monkeypatch, [_plan_json(count=2)])
    with pytest.raises(ApiError) as info:
        _run(
            decompose_task(
                input_text="审查接口",
                agents=[AGENTS[0], AGENTS[0]],
            )
        )
    assert info.value.http_status == 400
    assert "重复" in info.value.message


# ---------------------------------------------------------------------------
# Prompt / 调用参数 / 零副作用
# ---------------------------------------------------------------------------


def test_prompt_contains_input_and_catalog_without_secrets(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    captured = _install_fake_llm(monkeypatch, [_plan_json(count=2)])
    _run(
        decompose_task(
            input_text="把 README 补齐",
            agents=AGENTS,
            max_subtasks=3,
            instruction="优先只读操作",
        )
    )
    messages = captured["invocations"][0]
    system_text = messages[0].content
    user_text = messages[1].content

    assert "只输出一个 JSON" in system_text
    assert "不得调用任何工具" in system_text
    assert "把 README 补齐" in user_text
    assert "agent_id=1" in user_text and "reviewer" in user_text
    assert "skills=file_read" in user_text
    assert "优先只读操作" in user_text
    # 不包含密钥 / system_prompt / 文件正文
    combined = system_text + user_text
    assert "sk-" not in combined
    assert "api_key" not in combined
    assert "system_prompt" not in combined

    # 复用既有模型工厂：chat 档、低温度、超时随参数下发（不新增模型路由）
    assert captured["role"] == "chat"
    assert captured["temperature"] == decompose_mod.DECOMPOSE_TEMPERATURE
    assert captured["overrides"]["timeout"] == decompose_mod.DECOMPOSE_TIMEOUT_SECONDS


def test_service_source_has_no_business_side_effect_imports() -> None:
    """AST 门禁：decompose 服务不得 import 编排器/DB/回调等副作用模块。"""
    source = Path(decompose_mod.__file__).read_text(encoding="utf-8")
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
        ), f"decompose 不应 import {name}"


def test_runtime_does_not_touch_java_callback(monkeypatch: pytest.MonkeyPatch) -> None:
    """零副作用（运行时）：即使回调工厂被打桩成爆炸，decompose 仍应成功。"""
    from app.services import java_callback

    def _boom(*args: Any, **kwargs: Any) -> Any:
        raise AssertionError("decompose 不得回调 Java")

    monkeypatch.setattr(java_callback, "get_java_callback_client", _boom)
    plans = _call(monkeypatch, [_plan_json(count=2)])
    assert len(plans) == 2


# ---------------------------------------------------------------------------
# 内部端点（X-Internal-Key + 统一响应体）
# ---------------------------------------------------------------------------


def test_endpoint_requires_internal_key(client: TestClient) -> None:
    response = client.post(PATH, json={})
    assert response.status_code == 403
    assert response.json()["code"] == ErrorCode.FORBIDDEN


def test_endpoint_returns_validated_subtasks(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    _install_fake_llm(monkeypatch, [_plan_json(count=3, depends=[[], [0], []])])
    response = client.post(
        PATH,
        headers=HEADERS,
        json={
            "parent_task_id": 123,
            "user_id": 1,
            "input_text": "审查接口并补文档",
            "workspace_path": "C:/tmp/ws",
            "max_subtasks": 3,
            "instruction": "",
            "agents": [
                {"agent_id": 1, "name": "reviewer", "description": "审查", "skills": ["file_read"]},
                {"agent_id": 2, "name": "writer", "description": "写作", "skills": []},
                {"agent_id": 3, "name": "tester", "description": "测试", "skills": ["shell_exec"]},
            ],
        },
    )
    assert response.status_code == 200
    body = response.json()
    assert body["code"] == ErrorCode.SUCCESS
    subtasks = body["data"]["subtasks"]
    assert len(subtasks) == 3
    assert subtasks[1]["depends_on"] == [0]
    assert set(subtasks[0]) == {"agent_id", "description", "depends_on", "reason"}


def test_endpoint_invalid_max_returns_400(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    _install_fake_llm(monkeypatch, [_plan_json(count=2)])
    response = client.post(
        PATH,
        headers=HEADERS,
        json={
            "parent_task_id": 123,
            "user_id": 1,
            "input_text": "审查接口",
            "max_subtasks": 9,
            "agents": [{"agent_id": 1, "name": "reviewer"}],
        },
    )
    assert response.status_code == 400
    assert response.json()["code"] == ErrorCode.PARAM_INVALID


def test_endpoint_unknown_agent_returns_422(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    _install_fake_llm(monkeypatch, [_plan_json(count=2, agent_ids=[1, 99])])
    response = client.post(
        PATH,
        headers=HEADERS,
        json={
            "parent_task_id": 123,
            "user_id": 1,
            "input_text": "审查接口",
            "max_subtasks": 3,
            "agents": [
                {"agent_id": 1, "name": "reviewer"},
                {"agent_id": 2, "name": "writer"},
            ],
        },
    )
    assert response.status_code == 422
    assert response.json()["code"] == ErrorCode.PARAM_INVALID

def test_system_prompt_forces_two_subtasks_even_for_single_agent() -> None:
    """真实单 Agent 环境下，模型仍必须生成至少 2 个子任务（可复用同一 Agent）。"""
    from app.services.decompose import _build_system_prompt

    prompt = _build_system_prompt(3)
    assert "只有一个 Agent" in prompt
    assert "至少 2 个子任务" in prompt
    assert "同一个 agent_id 可以重复使用" in prompt
