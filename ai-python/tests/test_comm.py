"""本文件用途
------------
M1-D 单测：锁定「通信中心 + 快速放行规则引擎 + 最小通信守卫」的行为。

覆盖（对应 M1-D 验收）：
- 统一消息模型字段/枚举（``agent_messages`` §8.3）与去重键策略（含参数摘要）；
- 规则引擎：可判定请求**零 LLM** 直放；无目的/非法类型拦截；模糊请求转审批；
- 最小守卫：去重缓存、预算硬兜底（深度/次数/token，**先于图检测**）、
  分层循环检测（直接自环 + 间接环），且合法扇出**不误判**；
- 8 步流程：权限→共享记忆→去重→放行/审批→转发→Schema→日志→回写；
- 回调 ``report_message`` → ``POST /api/v1/callback/messages``。

依据
----
- ``doc/电子规划/p2/M1_最小闭环任务书.md`` M1-D（含对应测试 4、5、6）
- ``database/schema.sql`` §8.3；``contracts/openapi/java-api.yaml`` ``CallbackMessageRequest``

运行方式
--------
    python -m pytest tests/test_comm.py -v
"""

from __future__ import annotations

import ast
import asyncio
import sys
from pathlib import Path

import pytest
from pydantic import ValidationError

AI_PYTHON_DIR = Path(__file__).resolve().parents[1]
if str(AI_PYTHON_DIR) not in sys.path:
    sys.path.insert(0, str(AI_PYTHON_DIR))

from app.core.comm.guard import (  # noqa: E402
    CommGuard,
    DedupCache,
    GuardLimits,
    creates_cycle,
)
from app.core.comm.hub import (  # noqa: E402
    ApprovalResult,
    CommunicationHub,
    WorkspaceRegistry,
)
from app.core.comm.message import (  # noqa: E402
    AgentMessage,
    compute_dedup_key,
)
from app.core.comm.rule_engine import RuleAction, RuleEngine  # noqa: E402


def _run(coro):
    return asyncio.run(coro)


def _msg(**overrides):
    base = dict(
        workspace_id=1,
        sender_agent_id=10,
        recipient_agent_id=20,
        message_type="info_request",
        task_id=100,
        purpose="查询能力契约",
        body={"rule_key": "ping"},
    )
    base.update(overrides)
    return AgentMessage(**base)


# ---------------------------------------------------------------------------
# 测试替身
# ---------------------------------------------------------------------------


class _FakeReporter:
    def __init__(self) -> None:
        self.calls: list[AgentMessage] = []

    async def report(self, *, message: AgentMessage):
        self.calls.append(message)
        return {"code": 200}


class _BoomReporter:
    async def report(self, *, message: AgentMessage):
        raise RuntimeError("java down")


class _CountingDispatcher:
    def __init__(self) -> None:
        self.calls = 0

    async def dispatch(self, *, message: AgentMessage):
        self.calls += 1
        return {"handled": True, "recipient": message.recipient_agent_id}


class _DenyPermission:
    def is_allowed(self, *, sender_agent_id, recipient_agent_id, info_scope, message_type):
        return False, "信息范围越权"


class _MemoryHit:
    def __init__(self, body) -> None:
        self._body = body
        self.writes = 0

    async def lookup(self, *, message: AgentMessage):
        return {"body": self._body}

    async def write_back(self, *, message: AgentMessage, response: AgentMessage):
        self.writes += 1


class _Approver:
    def __init__(self, *, approved: bool, used_llm: bool = False) -> None:
        self._approved = approved
        self._used_llm = used_llm
        self.calls = 0

    async def approve(self, *, message: AgentMessage):
        self.calls += 1
        return ApprovalResult(approved=self._approved, reason="审批判定", used_llm=self._used_llm)


class _RejectingValidator:
    def validate(self, *, message: AgentMessage, response: AgentMessage):
        return False, "缺少必填字段"


# ---------------------------------------------------------------------------
# 一、统一消息模型 + 去重键
# ---------------------------------------------------------------------------


def test_dedup_key_is_sha256_hex_len_64() -> None:
    key = compute_dedup_key(
        workspace_id=1, task_id=100, sender_agent_id=10,
        recipient_agent_id=20, message_type="info_request", params={"q": "x"},
    )
    assert len(key) == 64
    int(key, 16)  # 合法十六进制


def test_dedup_key_stable_for_same_input() -> None:
    args = dict(
        workspace_id=1, task_id=100, sender_agent_id=10,
        recipient_agent_id=20, message_type="info_request", params={"a": 1, "b": 2},
    )
    assert compute_dedup_key(**args) == compute_dedup_key(**args)


def test_dedup_key_differs_by_params_no_over_dedup() -> None:
    """同两 Agent 的不同请求不得判为同一条（陷阱②）。"""
    common = dict(
        workspace_id=1, task_id=100, sender_agent_id=10,
        recipient_agent_id=20, message_type="info_request",
    )
    k1 = compute_dedup_key(**common, params={"q": "A"})
    k2 = compute_dedup_key(**common, params={"q": "B"})
    assert k1 != k2


def test_ensure_dedup_key_fills_and_is_params_sensitive() -> None:
    m1 = _msg(body={"rule_key": "ping"})
    m2 = _msg(body={"rule_key": "echo", "query": "hi"})
    assert m1.ensure_dedup_key() != m2.ensure_dedup_key()
    assert len(m1.dedup_key) == 64


def test_message_priority_validation() -> None:
    with pytest.raises(ValidationError):
        _msg(priority=2)


def test_to_callback_payload_matches_contract_types() -> None:
    """E-1（2026-10-15）：契约已对齐表结构，info_scope=object、priority=integer，不再转换。"""
    m = _msg(info_scope={"capability": "search"}, priority=1)
    m.ensure_dedup_key()
    payload = m.to_callback_payload()
    assert payload["message_type"] == "info_request"
    assert payload["priority"] == 1  # 契约已改为 integer（对齐 agent_messages.priority TINYINT）
    assert payload["info_scope"] == {"capability": "search"}  # 契约已改为 object（对齐 JSON 列）
    assert payload["dedup_key"] == m.dedup_key
    assert "created_at" not in payload  # 表默认值/非契约字段不回调


# ---------------------------------------------------------------------------
# 二、规则引擎（零 LLM）
# ---------------------------------------------------------------------------


def test_rule_engine_rejects_without_purpose() -> None:
    verdict = RuleEngine().evaluate(_msg(purpose="   "))
    assert verdict.action is RuleAction.REJECT


def test_rule_engine_passes_protocol_type() -> None:
    verdict = RuleEngine().evaluate(_msg(message_type="info_response", body={}))
    assert verdict.action is RuleAction.PASS
    assert verdict.rule == "protocol"


def test_rule_engine_passes_known_rule_and_handles() -> None:
    engine = RuleEngine()
    verdict = engine.evaluate(_msg(body={"rule_key": "ping"}))
    assert verdict.action is RuleAction.PASS
    assert engine.handle(_msg(body={"rule_key": "ping"}), verdict.rule) == {"pong": True}


def test_rule_engine_escalates_unknown_request() -> None:
    verdict = RuleEngine().evaluate(_msg(body={"query": "给我想法"}))
    assert verdict.action is RuleAction.ESCALATE


def test_rule_engine_module_does_not_import_llm() -> None:
    """静态证据：规则引擎在物理上无法触发 LLM 调用。"""
    source = (AI_PYTHON_DIR / "app" / "core" / "comm" / "rule_engine.py").read_text(encoding="utf-8")
    tree = ast.parse(source)
    modules: set[str] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            modules.update(alias.name for alias in node.names)
        elif isinstance(node, ast.ImportFrom) and node.module:
            modules.add(node.module)
    assert not any(mod.startswith("app.core.llm") for mod in modules)


def test_hub_rule_request_never_calls_llm(monkeypatch) -> None:
    """运行期证据：即便 llm 可达也不被调用（patch 为抛错哨兵）。"""
    import app.core.llm as llm_mod

    def _boom(*args, **kwargs):
        raise AssertionError("规则请求不得调用 LLM")

    monkeypatch.setattr(llm_mod, "build_chat_model", _boom)
    monkeypatch.setattr(llm_mod, "get_chat_model", _boom)

    reporter = _FakeReporter()
    hub = CommunicationHub(callback_reporter=reporter)
    result = _run(hub.send(_msg(body={"rule_key": "ping"})))

    assert result.outcome == "answered"
    assert result.used_llm is False
    assert result.response.body == {"pong": True}
    assert reporter.calls and reporter.calls[0].status == "answered"


# ---------------------------------------------------------------------------
# 三、最小守卫：去重缓存 / 预算硬兜底 / 分层循环检测
# ---------------------------------------------------------------------------


def test_dedup_cache_ttl_expiry() -> None:
    clock = {"t": 0.0}
    cache = DedupCache(ttl_seconds=10.0, time_source=lambda: clock["t"])
    cache.put("k", {"v": 1})
    assert cache.get("k") == {"v": 1}
    clock["t"] = 11.0
    assert cache.get("k") is None


def test_guard_budget_depth_blocks() -> None:
    guard = CommGuard(limits=GuardLimits(max_depth=2))
    chain = [1, 2, 3]  # depth=3，+1>2
    decision = guard.precheck(task_id=100, chain=chain, sender_agent_id=3, recipient_agent_id=4)
    assert not decision.allowed
    assert "预算硬兜底" in decision.reason


def test_guard_budget_requests_per_task_blocks() -> None:
    guard = CommGuard(limits=GuardLimits(max_requests_per_task=1))
    guard.commit(task_id=100, sender_agent_id=1, recipient_agent_id=2)
    decision = guard.precheck(task_id=100, chain=[1], sender_agent_id=1, recipient_agent_id=3)
    assert not decision.allowed
    assert "请求数超限" in decision.reason


def test_guard_token_budget_blocks() -> None:
    guard = CommGuard(limits=GuardLimits(max_response_tokens=100))
    decision = guard.precheck(
        task_id=100, chain=[1], sender_agent_id=1, recipient_agent_id=2, token_budget=200
    )
    assert not decision.allowed
    assert "token 预算超限" in decision.reason


def test_budget_takes_precedence_over_cycle_detection() -> None:
    """陷阱③：预算硬兜底必须先于图检测（即使同时成环，也报预算原因）。"""
    guard = CommGuard(limits=GuardLimits(max_depth=1))
    # 先制造一条已成环的边 A→B，再让 B→A（既超深度又成环）
    guard.commit(task_id=100, sender_agent_id=1, recipient_agent_id=2)
    decision = guard.precheck(task_id=100, chain=[1, 2], sender_agent_id=2, recipient_agent_id=1)
    assert not decision.allowed
    assert "预算硬兜底" in decision.reason


def test_guard_direct_loop_blocks() -> None:
    guard = CommGuard()
    decision = guard.precheck(task_id=100, chain=[7], sender_agent_id=7, recipient_agent_id=7)
    assert not decision.allowed
    assert "循环检测" in decision.reason


def test_guard_indirect_loop_blocks() -> None:
    guard = CommGuard()
    guard.commit(task_id=100, sender_agent_id=1, recipient_agent_id=2)  # A→B
    guard.commit(task_id=100, sender_agent_id=2, recipient_agent_id=3)  # B→C
    decision = guard.precheck(task_id=100, chain=[1, 2, 3], sender_agent_id=3, recipient_agent_id=1)
    assert not decision.allowed
    assert "循环检测" in decision.reason


def test_guard_legit_fanout_not_blocked() -> None:
    """合法扇出（同一父向多个子）不得误判为环。"""
    guard = CommGuard()
    guard.commit(task_id=100, sender_agent_id=1, recipient_agent_id=2)  # P→A
    guard.commit(task_id=100, sender_agent_id=1, recipient_agent_id=3)  # P→B
    decision = guard.precheck(task_id=100, chain=[1], sender_agent_id=1, recipient_agent_id=4)
    assert decision.allowed


def test_creates_cycle_helper() -> None:
    edges = [(1, 2), (2, 3)]
    assert creates_cycle(edges, (3, 1)) is True  # 间接环
    assert creates_cycle(edges, (5, 5)) is True  # 自环
    assert creates_cycle(edges, (3, 4)) is False  # 正常延伸


# ---------------------------------------------------------------------------
# 四、8 步流程（Hub）
# ---------------------------------------------------------------------------


def test_hub_rule_request_steps_and_log() -> None:
    reporter = _FakeReporter()
    hub = CommunicationHub(callback_reporter=reporter)
    result = _run(hub.send(_msg()))

    assert result.outcome == "answered"
    assert result.reported is True
    for step in ("permission", "dedup", "guard", "rule_engine", "schema", "comm_log"):
        assert step in result.steps


def test_hub_dedup_reuse_does_not_dispatch_twice() -> None:
    reporter = _FakeReporter()
    engine = RuleEngine()
    handled = {"n": 0}
    original = engine.handle

    def _counting_handle(message, rule):
        handled["n"] += 1
        return original(message, rule)

    engine.handle = _counting_handle  # type: ignore[assignment]
    hub = CommunicationHub(rule_engine=engine, callback_reporter=reporter)

    first = _run(hub.send(_msg()))
    second = _run(hub.send(_msg()))

    assert first.outcome == "answered"
    assert second.outcome == "reused"
    assert handled["n"] == 1  # 第二次命中去重缓存，未再执行规则


def test_hub_permission_denied_blocks() -> None:
    hub = CommunicationHub(permission_provider=_DenyPermission(), callback_reporter=_FakeReporter())
    result = _run(hub.send(_msg()))
    assert result.outcome == "blocked"
    assert "权限校验未通过" in result.reason


def test_hub_no_purpose_blocks() -> None:
    hub = CommunicationHub(callback_reporter=_FakeReporter())
    result = _run(hub.send(_msg(purpose="")))
    assert result.outcome == "blocked"
    assert "无明确目的" in result.reason


def test_hub_shared_memory_hit_reuses() -> None:
    memory = _MemoryHit({"cached": True})
    hub = CommunicationHub(shared_memory=memory, callback_reporter=_FakeReporter())
    result = _run(hub.send(_msg()))
    assert result.outcome == "reused"
    assert result.response.body == {"cached": True}


def test_hub_escalate_without_approver_pends() -> None:
    hub = CommunicationHub(callback_reporter=_FakeReporter())
    result = _run(hub.send(_msg(body={"query": "模糊请求"})))
    assert result.outcome == "pending"
    assert result.status == "pending"


def test_hub_escalate_approved_forwards_with_llm_flag() -> None:
    approver = _Approver(approved=True, used_llm=True)
    dispatcher = _CountingDispatcher()
    hub = CommunicationHub(
        approver=approver, dispatcher=dispatcher, callback_reporter=_FakeReporter()
    )
    result = _run(hub.send(_msg(body={"query": "模糊请求"})))
    assert result.outcome == "forwarded"
    assert result.used_llm is True
    assert approver.calls == 1
    assert dispatcher.calls == 1


def test_hub_escalate_denied_blocks() -> None:
    hub = CommunicationHub(
        approver=_Approver(approved=False), callback_reporter=_FakeReporter()
    )
    result = _run(hub.send(_msg(body={"query": "模糊请求"})))
    assert result.outcome == "blocked"
    assert "审批未通过" in result.reason


def test_hub_schema_rejection_blocks() -> None:
    hub = CommunicationHub(
        schema_validator=_RejectingValidator(), callback_reporter=_FakeReporter()
    )
    result = _run(hub.send(_msg()))
    assert result.outcome == "blocked"
    assert result.status == "error"
    assert "Schema" in result.reason


def test_hub_over_budget_blocked() -> None:
    guard = CommGuard(limits=GuardLimits(max_depth=1))
    hub = CommunicationHub(guard=guard, callback_reporter=_FakeReporter())
    result = _run(hub.send(_msg(), chain=(99, 98)))  # depth 已达 2
    assert result.outcome == "blocked"
    assert "预算硬兜底" in result.reason


def test_hub_loop_blocked_before_forward() -> None:
    guard = CommGuard()
    guard.commit(task_id=100, sender_agent_id=10, recipient_agent_id=30)
    hub = CommunicationHub(guard=guard, callback_reporter=_FakeReporter())
    # 30 回请 10 → 成环（10→30→10）
    result = _run(
        hub.send(_msg(sender_agent_id=30, recipient_agent_id=10), chain=(10, 30))
    )
    assert result.outcome == "blocked"
    assert "循环检测" in result.reason


def test_hub_callback_failure_does_not_break_loop() -> None:
    hub = CommunicationHub(callback_reporter=_BoomReporter())
    result = _run(hub.send(_msg()))
    assert result.outcome == "answered"  # 回调失败不阻断闭环
    assert result.reported is False


def test_hub_write_back_memory_when_enabled() -> None:
    memory = _MemoryHit({"cached": True})
    hub = CommunicationHub(
        shared_memory=memory, callback_reporter=_FakeReporter(), write_back_memory=True
    )
    _run(hub.send(_msg()))
    assert memory.writes == 1


# ---------------------------------------------------------------------------
# 四·补、工作区隔离（第 0 步，代码强制）
# ---------------------------------------------------------------------------


def test_workspace_registry_register_lookup_unregister() -> None:
    registry = WorkspaceRegistry()
    assert registry.workspace_of(agent_id=10) is None
    registry.register(agent_id=10, workspace_id=1)
    assert registry.workspace_of(agent_id=10) == 1
    registry.register(agent_id=10, workspace_id=2)  # 覆盖更新
    assert registry.workspace_of(agent_id=10) == 2
    registry.unregister(agent_id=10)
    assert registry.workspace_of(agent_id=10) is None


def test_hub_cross_workspace_request_blocked() -> None:
    """不同工作区的 Agent 不能互相通信（代码强制拒绝）。"""
    registry = WorkspaceRegistry()
    registry.register(agent_id=10, workspace_id=1)
    registry.register(agent_id=20, workspace_id=2)
    hub = CommunicationHub(
        workspace_resolver=registry, callback_reporter=_FakeReporter()
    )

    result = _run(hub.send(_msg()))  # sender=10(ws1) → recipient=20(ws2)

    assert result.outcome == "blocked"
    assert "跨工作区请求已拒绝" in result.reason
    assert "workspace_isolation" in result.steps


def test_hub_same_workspace_request_allowed() -> None:
    registry = WorkspaceRegistry()
    registry.register(agent_id=10, workspace_id=1)
    registry.register(agent_id=20, workspace_id=1)
    hub = CommunicationHub(
        workspace_resolver=registry, callback_reporter=_FakeReporter()
    )

    result = _run(hub.send(_msg()))

    assert result.outcome == "answered"
    assert "workspace_isolation" in result.steps


def test_hub_message_workspace_mismatch_sender_blocked() -> None:
    """消息声明的 workspace_id 与发送方所属工作区不一致 → 拒绝（防越区/伪造）。"""
    registry = WorkspaceRegistry()
    registry.register(agent_id=10, workspace_id=2)
    hub = CommunicationHub(
        workspace_resolver=registry, callback_reporter=_FakeReporter()
    )

    result = _run(hub.send(_msg(workspace_id=1)))  # 消息声明 ws1，发送方实为 ws2

    assert result.outcome == "blocked"
    assert "不一致" in result.reason


def test_hub_unregistered_agents_not_blocked() -> None:
    """未登记工作区的 Agent 不参与判定（兼容 M1 单工作区）。"""
    hub = CommunicationHub(
        workspace_resolver=WorkspaceRegistry(), callback_reporter=_FakeReporter()
    )
    result = _run(hub.send(_msg()))
    assert result.outcome == "answered"


# ---------------------------------------------------------------------------
# 五、回调 report_message
# ---------------------------------------------------------------------------


_HTTP: dict[str, object] = {}


class _FakeResponse:
    def __init__(self, status_code: int, payload: object) -> None:
        self.status_code = status_code
        self._payload = payload

    def json(self) -> object:
        return self._payload


class _FakeAsyncClient:
    def __init__(self, **kwargs: object) -> None:
        _HTTP["client_kwargs"] = kwargs

    async def aclose(self) -> None:
        return None

    async def request(self, method: str, path: str, json: object = None) -> _FakeResponse:
        calls = _HTTP.setdefault("calls", [])
        assert isinstance(calls, list)
        calls.append({"method": method, "path": path, "json": json})
        return _FakeResponse(200, {"code": 200, "message": "ok"})


def test_report_message_hits_messages_endpoint(monkeypatch) -> None:
    import httpx

    from app.core.config import settings
    from app.services import java_callback as jc
    from pydantic import SecretStr

    _HTTP.clear()
    monkeypatch.setattr(httpx, "AsyncClient", _FakeAsyncClient)
    monkeypatch.setattr(settings, "internal_key", SecretStr("unit-internal-key"))

    client = jc.JavaCallbackClient(base_url="http://java.test", retry_base_delay=0.0)
    m = _msg(info_scope={"capability": "search"})
    m.ensure_dedup_key()
    _run(client.report_message(m.to_callback_payload()))

    calls = _HTTP.get("calls")
    assert isinstance(calls, list)
    assert len(calls) == 1
    assert calls[0]["method"] == "POST"
    assert calls[0]["path"] == "/api/v1/callback/messages"
    assert calls[0]["json"]["message_type"] == "info_request"