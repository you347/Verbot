"""budget_steps 夹具：临时 Agent 克隆（``max_turns=3`` / ``2``）与恢复/删除。

背景
----
``budget-steps-001`` / ``budget-steps-clarify-001`` 需要把 Agent 的 ``max_turns``
临时降到 3 / 2，但产品不新增“逐任务覆盖 max_turns”的字段（WB-1 卡 §3.5）。
本夹具用 Java API 的既有能力：

1. ``GET /api/v1/agents/{id}`` 取原 Agent 详情（只读，不改原 Agent）；
2. ``POST /api/v1/agents`` 建**临时克隆**：``name=eval-clone-...``、``maxTurns=3``，
   其余字段（apiKeyId / modelName / systemPrompt / workspace 等）从原详情复制；
3. 跑完 ``DELETE /api/v1/agents/{clone_id}``（软删）恢复现场；
4. 若调用方选择“原地改”（不推荐），提供 ``build_restore_payload`` 把 ``maxTurns``
   写回原值，且必须在 teardown 执行。

边界：本模块不 import ``app.*``、不发 HTTP；真实调用由调用方注入（单测用 fake HTTP）。
"""

from __future__ import annotations

import inspect
from dataclasses import dataclass, field
from typing import Any, Callable, Mapping, Sequence

#: budget-steps 默认步数上限（卡面：max_turns=3；clarify 变体用 2）。
DEFAULT_MAX_TURNS = 3
NAME_PREFIX = "eval-clone-"
NAME_MAX_LENGTH = 50


def _text(value: Any) -> str:
    return str(value).strip() if value is not None else ""


def _int(value: Any, default: int = 0) -> int:
    try:
        return int(value)
    except (TypeError, ValueError):
        return default


def _detail(payload: Any) -> Mapping[str, Any]:
    """兼容 ``{data: {...}}`` / ``{data: {id: ...}}`` / 裸对象。"""
    data = payload if isinstance(payload, Mapping) else {}
    nested = data.get("data")
    return nested if isinstance(nested, Mapping) else data


@dataclass(frozen=True)
class CloneSpec:
    """临时克隆计划（dry-run 也产出，便于报告贴真值）。"""

    source_agent_id: int
    name: str
    max_turns: int
    payload: Mapping[str, Any]

    def public(self) -> dict[str, Any]:
        safe_payload = {
            key: value
            for key, value in self.payload.items()
            if key not in ("apiKeyId", "api_key_id")
        }
        return {
            "source_agent_id": self.source_agent_id,
            "name": self.name,
            "max_turns": self.max_turns,
            "payload_fields": sorted(safe_payload),
        }


def build_clone_name(source_agent_id: int, *, suffix: str = "wb1") -> str:
    """克隆名（稳定、可检索、≤50 字符；不带任何密钥信息）。"""
    base = f"{NAME_PREFIX}{int(source_agent_id)}-{_text(suffix) or 'wb1'}"
    return base[:NAME_MAX_LENGTH]


def _ref_ids(raw: Any, *keys: str) -> list[int] | None:
    if not isinstance(raw, Sequence) or isinstance(raw, (str, bytes)):
        return None
    ids: list[int] = []
    for item in raw:
        if isinstance(item, Mapping):
            value = None
            for key in keys:
                if item.get(key) is not None:
                    value = item.get(key)
                    break
        else:
            value = item
        ref_id = _int(value, 0)
        if ref_id > 0:
            ids.append(ref_id)
    return ids or None


def _tool_ids(detail: Mapping[str, Any]) -> list[int] | None:
    return _ref_ids(
        detail.get("tools") or detail.get("toolIds") or detail.get("tool_ids"),
        "id", "toolId", "tool_id",
    )


def _skill_ids(detail: Mapping[str, Any]) -> list[int] | None:
    return _ref_ids(
        detail.get("skills") or detail.get("skillIds") or detail.get("skill_ids"),
        "id", "skillId", "skill_id",
    )


def build_clone_payload(
    detail: Mapping[str, Any],
    *,
    max_turns: int = DEFAULT_MAX_TURNS,
    suffix: str = "wb1",
) -> dict[str, Any]:
    """从原 Agent 详情生成 ``AgentCreateRequest`` 克隆请求体。

    必填字段（``name/roleDescription/systemPrompt/apiKeyId``）缺失即报错，
    避免把半成品请求发给 Java（错误更早、更可读）。
    """
    if not isinstance(detail, Mapping):
        raise ValueError("Agent 详情必须是对象")
    source_id = _int(detail.get("id"), 0)
    api_key_id = _int(detail.get("apiKeyId", detail.get("api_key_id")), 0)
    if source_id <= 0:
        raise ValueError("Agent 详情缺少 id，无法克隆")
    if api_key_id <= 0:
        raise ValueError("Agent 详情缺少 apiKeyId，无法克隆（密钥本身不会下发/打印）")
    turns = _int(max_turns, 0)
    if turns <= 0:
        raise ValueError("max_turns 必须为正整数")

    payload: dict[str, Any] = {
        "name": build_clone_name(source_id, suffix=suffix),
        "role_description": _text(
            detail.get("roleDescription", detail.get("role_description"))
        )
        or f"eval clone of agent {source_id}",
        "system_prompt": _text(
            detail.get("systemPrompt", detail.get("system_prompt"))
        )
        or "eval fixture",
        "api_key_id": api_key_id,
        "max_turns": turns,
    }
    optional = {
        "model_id": detail.get("modelId", detail.get("model_id")),
        "model_name": detail.get("modelName", detail.get("model_name")),
        "memory_enabled": detail.get("memoryEnabled", detail.get("memory_enabled")),
        "temperature": detail.get("temperature"),
        "workspace_path": detail.get("workspacePath", detail.get("workspace_path")),
        "workspace_id": detail.get("workspaceId", detail.get("workspace_id")),
    }
    for key, value in optional.items():
        if value is not None:
            payload[key] = value
    tool_ids = _tool_ids(detail)
    if tool_ids:
        payload["tool_ids"] = tool_ids
    skill_ids = _skill_ids(detail)
    if skill_ids:
        payload["skill_ids"] = skill_ids
    return payload


def build_restore_payload(original_detail: Mapping[str, Any]) -> dict[str, Any]:
    """“原地改”模式的恢复请求体：把 ``maxTurns`` 写回原值。

    克隆模式不使用本函数（原 Agent 从未被修改，删除克隆即恢复现场）。
    """
    original_turns = original_detail.get(
        "maxTurns", original_detail.get("max_turns")
    )
    if original_turns is None:
        raise ValueError("原 Agent 详情缺少 maxTurns，无法恢复")
    return {"max_turns": _int(original_turns, 0)}


def extract_agent_id(created: Any) -> int:
    """从创建响应中取克隆 id；取不到显式报错（不继续跑错误 Agent）。"""
    data = _detail(created)
    agent_id = _int(data.get("id"), 0)
    if agent_id <= 0:
        raise ValueError("创建 Agent 的响应缺少 id")
    return agent_id


async def _invoke(fn: Callable[..., Any], *args: Any, **kwargs: Any) -> Any:
    result = fn(*args, **kwargs)
    if inspect.isawaitable(result):
        return await result
    return result


@dataclass
class BudgetAgentFixture:
    """临时 Agent 克隆编排器（外部 HTTP 全部注入；默认 dry-run）。

    注入：
    - ``create_agent(payload) -> Mapping``：真实实现 ``POST /api/v1/agents``；
    - ``delete_agent(agent_id) -> Any``：真实实现 ``DELETE /api/v1/agents/{id}``；
    - ``get_agent(agent_id) -> Mapping``：可选，用于恢复后核对 / 取原详情。
    """

    create_agent: Callable[[Mapping[str, Any]], Any]
    delete_agent: Callable[[int], Any]
    get_agent: Callable[[int], Any] | None = None
    _created: list[int] = field(default_factory=list)
    _source_agent_id: int | None = None
    _max_turns: int = DEFAULT_MAX_TURNS

    async def setup(
        self,
        source_detail: Mapping[str, Any],
        *,
        max_turns: int = DEFAULT_MAX_TURNS,
        suffix: str = "wb1",
        dry_run: bool = True,
    ) -> dict[str, Any]:
        """创建临时克隆；``dry_run=True`` 只返回计划，不调用 create。"""
        payload = build_clone_payload(source_detail, max_turns=max_turns, suffix=suffix)
        spec = CloneSpec(
            source_agent_id=_int(source_detail.get("id"), 0),
            name=payload["name"],
            max_turns=max_turns,
            payload=payload,
        )
        if dry_run:
            return {"dry_run": True, "spec": spec.public(), "agent_id": None}
        if self._created:
            return {
                "dry_run": False,
                "spec": spec.public(),
                "agent_id": self._created[-1],
                "reused": True,
            }
        agent_id = extract_agent_id(await _invoke(self.create_agent, payload))
        self._created.append(agent_id)
        self._source_agent_id = spec.source_agent_id
        self._max_turns = max_turns
        return {
            "dry_run": False,
            "spec": spec.public(),
            "agent_id": agent_id,
            "reused": False,
        }

    async def teardown(self, *, dry_run: bool = True) -> dict[str, Any]:
        """删除克隆（逆序）；重复调用是 no-op（幂等）。"""
        if dry_run:
            return {"dry_run": True, "would_delete": list(self._created)}
        deleted: list[int] = []
        for agent_id in reversed(self._created):
            await _invoke(self.delete_agent, agent_id)
            deleted.append(agent_id)
        self._created.clear()
        self._source_agent_id = None
        return {"dry_run": False, "deleted": deleted}

    def restore_payload(self, original_detail: Mapping[str, Any]) -> dict[str, Any]:
        """原地改模式的恢复体（透传纯函数，便于调用方统一接线）。"""
        return build_restore_payload(original_detail)


__all__ = [
    "BudgetAgentFixture",
    "CloneSpec",
    "DEFAULT_MAX_TURNS",
    "NAME_PREFIX",
    "build_clone_name",
    "build_clone_payload",
    "build_restore_payload",
    "extract_agent_id",
]